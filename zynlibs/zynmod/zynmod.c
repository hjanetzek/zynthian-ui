/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the native modulation renderer (see zynmod.h)
 *
 * Copyright (C) 2026 Hannes Janetzek
 *
 * ******************************************************************************
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License as
 * published by the Free Software Foundation; either version 2 of
 * the License, or any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * For a full copy of the GNU General Public License see the LICENSE.txt file.
 *
 * ******************************************************************************/

/* Threads:
 * - configuration (Python's threads): every zynmod_* call but the fast paths, under cfg_lock.
 *   It allocates, registers ports and builds tables; it never waits for the callback, except
 *   zynmod_commit(wait_ms > 0) polling acked_gen.
 * - the callback (JACK's process thread, or zynmod_offline_process): touches only memory that
 *   exists before it runs. No locks, no allocation, no system calls but clock_gettime.
 *
 * The configuration of a cycle is an immutable table (struct table). zynmod_commit() builds one
 * from the slots and stores it in `pending`; the callback takes it at the start of a cycle and
 * pushes the table it ran before onto the `retired` list, which the configuration side frees.
 * State that must survive a swap (a source's min/max, a target's last value) is kept per slot.
 * Removed slots are zombies until the callback runs a table without them (acked_gen), then their
 * ports are unregistered and the slots reused.
 *
 * The maths mirrors zynthian_controller.get_modulated_value / value2pos / pos2value and the
 * ModulationManager's tick, in double precision like Python (tests/native/zynmod: parity). */

#define _GNU_SOURCE
#include "zynmod.h"

#include <jack/jack.h>
#include <jack/metadata.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define SIGNAL_TYPE_KEY "http://jackaudio.org/metadata/signal-type"

/* ---------------------------------------------------------------------------------------------
 * Atomic doubles (bit patterns in 64-bit atomics: lock-free on x86-64, aarch64 and armv7)
 * ------------------------------------------------------------------------------------------- */

typedef struct {
    _Atomic uint64_t bits;
} adouble;

static inline double ad_load(adouble* a) {
    uint64_t b = atomic_load_explicit(&a->bits, memory_order_relaxed);
    double d;
    memcpy(&d, &b, sizeof d);
    return d;
}

static inline void ad_store(adouble* a, double d) {
    uint64_t b;
    memcpy(&b, &d, sizeof b);
    atomic_store_explicit(&a->bits, b, memory_order_relaxed);
}

/* ---------------------------------------------------------------------------------------------
 * Configuration slots (configuration side, under cfg_lock)
 * ------------------------------------------------------------------------------------------- */

typedef struct {
    int used;               /* configured: in the next table */
    uint32_t zombie_gen;    /* removed: free once the callback runs this table (0: not removed) */
    int removed;            /* removed since the last commit (zombie_gen set at the commit) */
    jack_port_t* port;
    float* offline_buf;
    char name[128];
    zynmod_range range;
} src_cfg;

typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    jack_port_t* port;
    float* offline_buf;
    char name[128];
    zynmod_map map;
} tgt_cfg;

typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    int src, tgt;
    int curve, mode;
    double lo, hi;
    int rank;
} bind_cfg;

/* ---------------------------------------------------------------------------------------------
 * The table (immutable once committed)
 * ------------------------------------------------------------------------------------------- */

typedef struct {
    uint16_t slot;
    uint32_t epoch;         /* the slot's epoch: a new one resets its callback state */
    zynmod_range r;
    jack_port_t* port;
    float* offline_buf;
} t_src;

typedef struct {
    uint16_t slot;
    uint32_t epoch;
    zynmod_map map;
    double range;           /* vmax - vmin */
    uint16_t b0;            /* its bindings: "set" ones first, then "modulate" ones, each by rank */
    uint16_t n_set, n_mod;
    double lim_lo, lim_hi;  /* the "modulate" bindings' limits (Python's mod_limits) */
    jack_port_t* port;
    float* offline_buf;
} t_tgt;

typedef struct {
    uint16_t slot;          /* for its depth */
    uint16_t src;           /* index into table.src */
    int32_t curve;
    double lo, hi;
} t_bind;

typedef struct table {
    struct table* next;     /* the retired list */
    uint32_t gen;
    int n_src, n_tgt, n_bind;
    t_src src[ZYNMOD_MAX_CV_IN];
    t_tgt tgt[ZYNMOD_MAX_CV_OUT];
    t_bind bind[ZYNMOD_MAX_BINDINGS];
} table;

/* ---------------------------------------------------------------------------------------------
 * Monitor entries (the callback writes, configuration side reads; a sequence counter each)
 * ------------------------------------------------------------------------------------------- */

typedef struct {
    _Atomic uint32_t seq;
    _Atomic uint32_t updates;
    _Atomic int32_t active;
    _Atomic uint64_t value, vmin, vmax, frame, mono_us;
} mon_src;

typedef struct {
    _Atomic uint32_t seq;
    _Atomic uint32_t updates;
    _Atomic int32_t active;
    _Atomic uint64_t value, pos, base, frame, mono_us;
} mon_tgt;

/* ---------------------------------------------------------------------------------------------
 * Globals
 * ------------------------------------------------------------------------------------------- */

static pthread_mutex_t cfg_lock = PTHREAD_MUTEX_INITIALIZER;
static jack_client_t* client = NULL;
static int offline = 0;
static int initialised = 0;
static uint32_t offline_rate = 48000;
static uint32_t offline_max_frames = 0;
static uint64_t offline_frame = 0;
static char client_name[64] = "";

static src_cfg srcs[ZYNMOD_MAX_SOURCES];
static tgt_cfg tgts[ZYNMOD_MAX_TARGETS];
static bind_cfg binds[ZYNMOD_MAX_BINDINGS];
static _Atomic uint32_t src_epoch[ZYNMOD_MAX_SOURCES];
static _Atomic uint32_t tgt_epoch[ZYNMOD_MAX_TARGETS];

static _Atomic(table*) pending = NULL;
static _Atomic(table*) retired = NULL;     /* a list through table.next */
static table* current = NULL;              /* the callback's */
static _Atomic uint32_t committed_gen = 0;
static _Atomic uint32_t acked_gen = 0;
static uint32_t next_gen = 0;
static int dirty = 0;                      /* configuration changed since the last commit */

static adouble base_v[ZYNMOD_MAX_TARGETS];
static adouble depth_v[ZYNMOD_MAX_BINDINGS];

/* The callback's state per slot (survives swaps) */
typedef struct {
    uint32_t epoch;
    double last;
    double win_min, win_max;  /* since the last publish */
    double acc_min, acc_max;  /* since the last reset */
    int have;
    uint32_t updates;
} rt_src_state;

typedef struct {
    uint32_t epoch;
    double value, pos, base;
    int have;
    uint32_t updates;
} rt_tgt_state;

static rt_src_state rt_src[ZYNMOD_MAX_SOURCES];
static rt_tgt_state rt_tgt[ZYNMOD_MAX_TARGETS];
static mon_src mon_s[ZYNMOD_MAX_SOURCES];
static mon_tgt mon_t[ZYNMOD_MAX_TARGETS];
static _Atomic uint32_t mon_reset_req = 0;
static uint32_t mon_reset_seen = 0;        /* the callback's */
static _Atomic uint32_t mon_interval = 480;
static uint32_t mon_countdown = 0;         /* the callback's */

/* The callback's scratch: the sources' normalised values of a chunk */
static double nbuf[ZYNMOD_MAX_CV_IN][ZYNMOD_CHUNK];

/* Stats (written by the callback; read without a lock: counters, not a snapshot) */
static _Atomic uint64_t st_cycles, st_frames, st_swaps, st_ns_sum, st_ns_max, st_ns_last;
static _Atomic uint32_t st_hist[32];

static _Atomic(zynmod_rt_probe_fn) rt_probe = NULL;

static int on_process(jack_nframes_t nframes, void* arg);
void zynmod_reset_stats(void);

/* ---------------------------------------------------------------------------------------------
 * The maths (zynthian_controller.py, zynthian_modulation.py)
 * ------------------------------------------------------------------------------------------- */

static inline double clampd(double v, double lo, double hi) {
    /* Python's min(hi, max(lo, v)) */
    v = v > lo ? v : lo;
    return v < hi ? v : hi;
}

double zynmod_normalise(const zynmod_range* r, double v) {
    double span = r->vmax - r->vmin;
    if (!(span > 0.0))
        return 0.0;
    if (r->bipolar)
        return clampd(2.0 * (v - r->vmin) / span - 1.0, -1.0, 1.0);
    return clampd((v - r->vmin) / span, 0.0, 1.0);
}

static inline double apply_curve(int curve, double v) {
    /* ModulationBinding.apply_curve */
    if (curve == ZYNMOD_CURVE_EXP)
        return copysign(v * v, v);
    if (curve == ZYNMOD_CURVE_LOG)
        return copysign(sqrt(fabs(v)), v);
    return v;
}

static double value2pos(const zynmod_map* m, double range, double val) {
    if (range == 0.0)
        return 0.0;
    switch (m->kind) {
    case ZYNMOD_MAP_TICKS: {
        if (m->n_ticks < 2)
            return 0.0;
        /* the nearest tick (the first of equally near ones), in value order */
        int best = 0;
        double best_d = fabs(m->ticks[0] - val);
        for (int i = 1; i < m->n_ticks; ++i) {
            double d = fabs(m->ticks[i] - val);
            if (d < best_d) {
                best_d = d;
                best = i;
            }
        }
        return (double)best / (double)(m->n_ticks - 1);
    }
    case ZYNMOD_MAP_TOGGLE:
        return val < m->vmid ? 0.0 : 1.0;
    case ZYNMOD_MAP_LOG: {
        double arg = (9 * val - (10 * m->vmin - m->vmax)) / range;
        if (!(arg > 0.0))
            return 0.0; /* Python: ValueError => 0.0 */
        return clampd(log10(arg), 0.0, 1.0);
    }
    default:
        return clampd((val - m->vmin) / range, 0.0, 1.0);
    }
}

static double pos2value(const zynmod_map* m, double range, double pos) {
    double val;
    switch (m->kind) {
    case ZYNMOD_MAP_TICKS: {
        if (m->n_ticks < 1)
            return m->vmin;
        /* Python's int(round(x)): halves to even, as rint() in the default rounding mode */
        long i = (long)rint(pos * (m->n_ticks - 1));
        if (i < 0)
            i = 0;
        if (i >= m->n_ticks)
            i = m->n_ticks - 1;
        return m->ticks[i];
    }
    case ZYNMOD_MAP_TOGGLE:
        return pos >= 0.5 ? m->vmax : m->vmin;
    case ZYNMOD_MAP_LOG:
        val = (pow(10, pos) * range + (10 * m->vmin - m->vmax)) / 9;
        break;
    default:
        val = m->vmin + pos * range;
        break;
    }
    if (m->integer)
        val = rint(val);
    return clampd(val, m->vmin, m->vmax);
}

double zynmod_value2pos(const zynmod_map* m, double value) {
    return value2pos(m, m->vmax - m->vmin, value);
}

double zynmod_pos2value(const zynmod_map* m, double pos) {
    return pos2value(m, m->vmax - m->vmin, pos);
}

/* zynthian_controller._set_value for a value from pos2value (in range already): integers are
   truncated (int(val)) */
static inline double set_value_of(const zynmod_map* m, double v) {
    if (m->kind == ZYNMOD_MAP_TOGGLE || m->kind == ZYNMOD_MAP_TICKS)
        return m->integer ? trunc(v) : v;
    if (m->integer)
        v = trunc(v);
    return clampd(v, m->vmin, m->vmax);
}

/* One target over n samples (vals[i], double): binds = its n_set "set" bindings, then its n_mod
   "modulate" ones, their sources' normalised values nb[b->src][i], their depths dep[]. Also the
   last sample's position and base. The loops are per binding and per mapping kind (the curve and
   the kind switched outside them), with the same operations in the same order as Python. */
static void render_chunk(const t_tgt* tg, const t_bind* binds_, const double* dep, double base, double base_pos,
                         double nb[][ZYNMOD_CHUNK], const zynmod_range* const* ranges, uint32_t n, double* vals,
                         double* pos_last, double* base_last) {
    const zynmod_map* m = &tg->map;
    double range = tg->range;
    double bvs[ZYNMOD_CHUNK], bps[ZYNMOD_CHUNK], off[ZYNMOD_CHUNK];
    if (!n)
        return;
    if (tg->n_set) {
        for (uint32_t i = 0; i < n; ++i) {
            double bv = base;
            for (int k = 0; k < tg->n_set; ++k) {
                const t_bind* b = &binds_[k];
                /* ModulationManager.tick, mode "set" */
                double v = apply_curve(b->curve, nb[b->src][i]);
                if (ranges[b->src]->bipolar)
                    v = (v + 1) / 2;
                if (dep[k] < 0)
                    v = 1 - v;
                bv = set_value_of(m, pos2value(m, range, b->lo + (b->hi - b->lo) * clampd(v, 0.0, 1.0)));
            }
            bvs[i] = bv;
            bps[i] = value2pos(m, range, bv);
        }
    } else {
        for (uint32_t i = 0; i < n; ++i) {
            bvs[i] = base;
            bps[i] = base_pos;
        }
    }
    *base_last = bvs[n - 1];
    if (!tg->n_mod || m->kind == ZYNMOD_MAP_FIXED || range == 0.0) {
        memcpy(vals, bvs, n * sizeof *vals);
        *pos_last = bps[n - 1];
        return;
    }
    /* ModulationManager.tick: offset = sum of depth x curve(source), in the bindings' order */
    for (int k = 0; k < tg->n_mod; ++k) {
        const t_bind* b = &binds_[tg->n_set + k];
        const double* x = nb[b->src];
        double dk = dep[tg->n_set + k];
#define ACCUM(EXPR)                                                                                                    \
    do {                                                                                                               \
        if (k == 0)                                                                                                    \
            for (uint32_t i = 0; i < n; ++i) {                                                                         \
                double v = x[i];                                                                                       \
                off[i] = dk * (EXPR);                                                                                  \
            }                                                                                                          \
        else                                                                                                           \
            for (uint32_t i = 0; i < n; ++i) {                                                                         \
                double v = x[i];                                                                                       \
                off[i] += dk * (EXPR);                                                                                 \
            }                                                                                                          \
    } while (0)
        switch (b->curve) {
        case ZYNMOD_CURVE_EXP:
            ACCUM(copysign(v * v, v));
            break;
        case ZYNMOD_CURVE_LOG:
            ACCUM(copysign(sqrt(fabs(v)), v));
            break;
        default:
            ACCUM(v);
            break;
        }
#undef ACCUM
    }
    /* zynthian_controller.get_modulated_value */
    double lo = tg->lim_lo, hi = tg->lim_hi, pos = 0.0;
    if (m->kind == ZYNMOD_MAP_LINEAR) {
        double vmin = m->vmin, vmax = m->vmax;
        for (uint32_t i = 0; i < n; ++i) {
            pos = clampd(clampd(bps[i] + off[i], 0.0, 1.0), lo, hi);
            double v = vmin + pos * range;
            if (m->integer)
                v = rint(v);
            vals[i] = clampd(v, vmin, vmax);
        }
    } else {
        for (uint32_t i = 0; i < n; ++i) {
            pos = clampd(clampd(bps[i] + off[i], 0.0, 1.0), lo, hi);
            vals[i] = pos2value(m, range, pos);
        }
    }
    *pos_last = pos;
}

double zynmod_eval(const zynmod_map* map, double base, int n, const double* src, const zynmod_range* ranges,
                   const double* depth, const int32_t* curve, const int32_t* mode, const double* lo,
                   const double* hi) {
    if (n < 0 || n > ZYNMOD_MAX_CV_IN)
        return NAN;
    t_tgt tg;
    memset(&tg, 0, sizeof tg);
    tg.map = *map;
    tg.range = map->vmax - map->vmin;
    t_bind bs[ZYNMOD_MAX_CV_IN];
    double dep[ZYNMOD_MAX_CV_IN];
    const zynmod_range* rs[ZYNMOD_MAX_CV_IN];
    double(*nb)[ZYNMOD_CHUNK] = calloc(n ? n : 1, sizeof *nb);
    int k = 0;
    int first_mod = 1;
    for (int pass = 0; pass < 2; ++pass) {
        for (int j = 0; j < n; ++j) {
            if ((pass == 0) != (mode[j] == ZYNMOD_MODE_SET))
                continue;
            bs[k].src = j;
            bs[k].curve = curve[j];
            bs[k].lo = lo[j];
            bs[k].hi = hi[j];
            dep[k] = depth[j];
            if (pass == 0) {
                tg.n_set++;
            } else {
                /* Python: the first binding's limits, then max(lo) / min(hi); hi >= lo */
                if (first_mod) {
                    tg.lim_lo = lo[j];
                    tg.lim_hi = hi[j];
                    first_mod = 0;
                } else {
                    tg.lim_lo = tg.lim_lo > lo[j] ? tg.lim_lo : lo[j];
                    tg.lim_hi = tg.lim_hi < hi[j] ? tg.lim_hi : hi[j];
                }
                tg.n_mod++;
            }
            ++k;
        }
    }
    if (tg.lim_hi < tg.lim_lo)
        tg.lim_hi = tg.lim_lo;
    for (int j = 0; j < n; ++j) {
        rs[j] = &ranges[j];
        nb[j][0] = zynmod_normalise(&ranges[j], src[j]);
    }
    double pos, bv, v;
    render_chunk(&tg, bs, dep, base, value2pos(map, tg.range, base), nb, rs, 1, &v, &pos, &bv);
    free(nb);
    return v;
}

/* ---------------------------------------------------------------------------------------------
 * The callback
 * ------------------------------------------------------------------------------------------- */

static inline uint64_t now_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static inline void mon_store(_Atomic uint64_t* a, double d) {
    uint64_t b;
    memcpy(&b, &d, sizeof b);
    atomic_store_explicit(a, b, memory_order_relaxed);
}

static inline double mon_load(_Atomic uint64_t* a) {
    uint64_t b = atomic_load_explicit(a, memory_order_relaxed);
    double d;
    memcpy(&d, &b, sizeof d);
    return d;
}

static void take_pending(void) {
    table* t = atomic_exchange_explicit(&pending, NULL, memory_order_acq_rel);
    if (!t)
        return;
    table* old = current;
    current = t;
    if (old) {
        /* push onto the retired list (the configuration side takes the whole list) */
        table* head = atomic_load_explicit(&retired, memory_order_relaxed);
        do {
            old->next = head;
        } while (!atomic_compare_exchange_weak_explicit(&retired, &head, old, memory_order_release,
                                                        memory_order_relaxed));
    }
    atomic_store_explicit(&acked_gen, t->gen, memory_order_release);
    atomic_fetch_add_explicit(&st_swaps, 1, memory_order_relaxed);
}

static void publish(const table* t, uint64_t frame) {
    uint32_t req = atomic_load_explicit(&mon_reset_req, memory_order_acquire);
    int reset = req != mon_reset_seen;
    mon_reset_seen = req;
    uint64_t mono = now_ns() / 1000;
    for (int s = 0; s < t->n_src; ++s) {
        int slot = t->src[s].slot;
        rt_src_state* st = &rt_src[slot];
        if (!st->have)
            continue;
        if (reset || st->updates == 0) {
            st->acc_min = st->win_min;
            st->acc_max = st->win_max;
        } else {
            st->acc_min = st->acc_min < st->win_min ? st->acc_min : st->win_min;
            st->acc_max = st->acc_max > st->win_max ? st->acc_max : st->win_max;
        }
        st->win_min = st->win_max = st->last;
        st->updates++;
        mon_src* m = &mon_s[slot];
        uint32_t seq = atomic_load_explicit(&m->seq, memory_order_relaxed);
        atomic_store_explicit(&m->seq, seq + 1, memory_order_relaxed);
        atomic_thread_fence(memory_order_release);
        mon_store(&m->value, st->last);
        mon_store(&m->vmin, st->acc_min);
        mon_store(&m->vmax, st->acc_max);
        atomic_store_explicit(&m->frame, frame, memory_order_relaxed);
        atomic_store_explicit(&m->mono_us, mono, memory_order_relaxed);
        atomic_store_explicit(&m->updates, st->updates, memory_order_relaxed);
        atomic_store_explicit(&m->active, 1, memory_order_relaxed);
        atomic_store_explicit(&m->seq, seq + 2, memory_order_release);
    }
    for (int k = 0; k < t->n_tgt; ++k) {
        int slot = t->tgt[k].slot;
        rt_tgt_state* st = &rt_tgt[slot];
        if (!st->have)
            continue;
        st->updates++;
        mon_tgt* m = &mon_t[slot];
        uint32_t seq = atomic_load_explicit(&m->seq, memory_order_relaxed);
        atomic_store_explicit(&m->seq, seq + 1, memory_order_relaxed);
        atomic_thread_fence(memory_order_release);
        mon_store(&m->value, st->value);
        mon_store(&m->pos, st->pos);
        mon_store(&m->base, st->base);
        atomic_store_explicit(&m->frame, frame, memory_order_relaxed);
        atomic_store_explicit(&m->mono_us, mono, memory_order_relaxed);
        atomic_store_explicit(&m->updates, st->updates, memory_order_relaxed);
        atomic_store_explicit(&m->active, 1, memory_order_relaxed);
        atomic_store_explicit(&m->seq, seq + 2, memory_order_release);
    }
}

static void process_table(const table* t, uint32_t nframes, uint64_t frame) {
    float* in[ZYNMOD_MAX_CV_IN];
    float* out[ZYNMOD_MAX_CV_OUT];
    const zynmod_range* ranges[ZYNMOD_MAX_CV_IN];
    double dep[ZYNMOD_MAX_BINDINGS];
    double base[ZYNMOD_MAX_CV_OUT], base_pos[ZYNMOD_MAX_CV_OUT];

    for (int s = 0; s < t->n_src; ++s) {
        const t_src* ts = &t->src[s];
        in[s] = ts->port ? (float*)jack_port_get_buffer(ts->port, nframes) : ts->offline_buf;
        ranges[s] = &ts->r;
        rt_src_state* st = &rt_src[ts->slot];
        if (st->epoch != ts->epoch) {
            memset(st, 0, sizeof *st);
            st->epoch = ts->epoch;
        }
    }
    for (int k = 0; k < t->n_tgt; ++k) {
        const t_tgt* tg = &t->tgt[k];
        out[k] = tg->port ? (float*)jack_port_get_buffer(tg->port, nframes) : tg->offline_buf;
        rt_tgt_state* st = &rt_tgt[tg->slot];
        if (st->epoch != tg->epoch) {
            memset(st, 0, sizeof *st);
            st->epoch = tg->epoch;
        }
        base[k] = ad_load(&base_v[tg->slot]);
        base_pos[k] = value2pos(&tg->map, tg->range, base[k]);
    }
    for (int b = 0; b < t->n_bind; ++b)
        dep[b] = ad_load(&depth_v[t->bind[b].slot]);

    for (uint32_t o = 0; o < nframes; o += ZYNMOD_CHUNK) {
        uint32_t n = nframes - o < ZYNMOD_CHUNK ? nframes - o : ZYNMOD_CHUNK;
        /* the sources' normalised values */
        for (int s = 0; s < t->n_src; ++s) {
            const float* x = in[s] + o;
            double* y = nbuf[s];
            rt_src_state* st = &rt_src[t->src[s].slot];
            double lo = st->have ? st->win_min : INFINITY, hi = st->have ? st->win_max : -INFINITY;
            for (uint32_t i = 0; i < n; ++i) {
                double v = zynmod_normalise(ranges[s], x[i]);
                y[i] = v;
                lo = v < lo ? v : lo;
                hi = v > hi ? v : hi;
            }
            if (n) {
                st->last = y[n - 1];
                st->win_min = lo;
                st->win_max = hi;
                st->have = 1;
            }
        }
        /* the targets */
        for (int k = 0; k < t->n_tgt; ++k) {
            const t_tgt* tg = &t->tgt[k];
            float* y = out[k] + o;
            rt_tgt_state* st = &rt_tgt[tg->slot];
            double vals[ZYNMOD_CHUNK];
            double pos = base_pos[k], bv = base[k];
            render_chunk(tg, &t->bind[tg->b0], &dep[tg->b0], base[k], base_pos[k], nbuf, ranges, n, vals, &pos, &bv);
            for (uint32_t i = 0; i < n; ++i)
                y[i] = (float)vals[i];
            double v = n ? vals[n - 1] : base[k];
            if (n) {
                st->value = v;
                st->pos = pos;
                st->base = bv;     /* the base after the "set" bindings: Python mirrors it */
                st->have = 1;
            }
        }
    }
    if (mon_countdown <= nframes) {
        publish(t, frame);
        mon_countdown = atomic_load_explicit(&mon_interval, memory_order_relaxed);
    } else {
        mon_countdown -= nframes;
    }
}

static void run_cycle(uint32_t nframes, uint64_t frame) {
    zynmod_rt_probe_fn probe = atomic_load_explicit(&rt_probe, memory_order_acquire);
    if (probe)
        probe(1);
    uint64_t t0 = now_ns();
    take_pending();
    if (current)
        process_table(current, nframes, frame);
    uint64_t dt = now_ns() - t0;
    atomic_fetch_add_explicit(&st_cycles, 1, memory_order_relaxed);
    atomic_fetch_add_explicit(&st_frames, nframes, memory_order_relaxed);
    atomic_fetch_add_explicit(&st_ns_sum, dt, memory_order_relaxed);
    atomic_store_explicit(&st_ns_last, dt, memory_order_relaxed);
    if (dt > atomic_load_explicit(&st_ns_max, memory_order_relaxed))
        atomic_store_explicit(&st_ns_max, dt, memory_order_relaxed);
    int bucket = dt ? 63 - __builtin_clzll(dt) : 0;
    if (bucket > 31)
        bucket = 31;
    atomic_fetch_add_explicit(&st_hist[bucket], 1, memory_order_relaxed);
    if (probe)
        probe(0);
}

static int on_process(jack_nframes_t nframes, void* arg) {
    (void)arg;
    run_cycle(nframes, jack_last_frame_time(client));
    return 0;
}

/* ---------------------------------------------------------------------------------------------
 * Configuration
 * ------------------------------------------------------------------------------------------- */

int zynmod_version(void) {
    return ZYNMOD_VERSION;
}

static void reset_slots(void) {
    memset(srcs, 0, sizeof srcs);
    memset(tgts, 0, sizeof tgts);
    memset(binds, 0, sizeof binds);
    current = NULL;
    atomic_store(&pending, NULL);
    atomic_store(&retired, NULL);
    atomic_store(&committed_gen, 0);
    atomic_store(&acked_gen, 0);
    next_gen = 0;
    dirty = 0;
    mon_countdown = 0;
    memset(rt_src, 0, sizeof rt_src);
    memset(rt_tgt, 0, sizeof rt_tgt);
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i) {
        atomic_store(&mon_s[i].seq, 0);
        atomic_store(&mon_s[i].active, 0);
        atomic_store(&mon_s[i].updates, 0);
    }
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i) {
        atomic_store(&mon_t[i].seq, 0);
        atomic_store(&mon_t[i].active, 0);
        atomic_store(&mon_t[i].updates, 0);
    }
    zynmod_reset_stats();
}

int zynmod_init(const char* name) {
    pthread_mutex_lock(&cfg_lock);
    if (initialised) {
        pthread_mutex_unlock(&cfg_lock);
        return -2;
    }
    reset_slots();
    jack_status_t status;
    client = jack_client_open(name && *name ? name : "zynmod", JackNoStartServer, &status);
    if (!client) {
        pthread_mutex_unlock(&cfg_lock);
        return -1;
    }
    snprintf(client_name, sizeof client_name, "%s", jack_get_client_name(client));
    atomic_store(&mon_interval, jack_get_sample_rate(client) / 100);
    jack_set_process_callback(client, on_process, NULL);
    if (jack_activate(client)) {
        jack_client_close(client);
        client = NULL;
        pthread_mutex_unlock(&cfg_lock);
        return -3;
    }
    offline = 0;
    initialised = 1;
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

int zynmod_init_offline(uint32_t sample_rate, uint32_t max_frames) {
    pthread_mutex_lock(&cfg_lock);
    if (initialised) {
        pthread_mutex_unlock(&cfg_lock);
        return -2;
    }
    reset_slots();
    offline = 1;
    offline_rate = sample_rate ? sample_rate : 48000;
    offline_max_frames = max_frames && max_frames <= ZYNMOD_MAX_OFFLINE_FRAMES ? max_frames : ZYNMOD_MAX_OFFLINE_FRAMES;
    offline_frame = 0;
    snprintf(client_name, sizeof client_name, "zynmod-offline");
    atomic_store(&mon_interval, offline_rate / 100);
    initialised = 1;
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

static void free_retired(void) {
    table* t = atomic_exchange_explicit(&retired, NULL, memory_order_acquire);
    while (t) {
        table* next = t->next;
        free(t);
        t = next;
    }
}

void zynmod_end(void) {
    pthread_mutex_lock(&cfg_lock);
    if (!initialised) {
        pthread_mutex_unlock(&cfg_lock);
        return;
    }
    if (client) {
        jack_deactivate(client);
        jack_client_close(client); /* unregisters the ports */
        client = NULL;
    }
    free(atomic_exchange(&pending, NULL));
    free_retired();
    free(current);
    current = NULL;
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i)
        free(srcs[i].offline_buf);
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i)
        free(tgts[i].offline_buf);
    reset_slots();
    initialised = 0;
    offline = 0;
    client_name[0] = 0;
    pthread_mutex_unlock(&cfg_lock);
}

int zynmod_running(void) {
    return initialised;
}

const char* zynmod_client_name(void) {
    return client_name;
}

uint32_t zynmod_sample_rate(void) {
    if (client)
        return jack_get_sample_rate(client);
    return offline ? offline_rate : 0;
}

uint32_t zynmod_buffer_size(void) {
    if (client)
        return jack_get_buffer_size(client);
    return offline ? offline_max_frames : 0;
}

/* wrap-safe: the callback runs table gen or a later one */
static inline int acked(uint32_t gen) {
    return (int32_t)(atomic_load_explicit(&acked_gen, memory_order_acquire) - gen) >= 0;
}

/* Zombie slots the callback left: free them (cfg_lock held) */
static void gc_locked(void) {
    if (!initialised)
        return;
    free_retired();
    for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
        if (binds[i].zombie_gen && acked(binds[i].zombie_gen))
            memset(&binds[i], 0, sizeof binds[i]);
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i) {
        src_cfg* s = &srcs[i];
        if (s->zombie_gen && acked(s->zombie_gen)) {
            if (s->port && client)
                jack_port_unregister(client, s->port);
            free(s->offline_buf);
            memset(s, 0, sizeof *s);
        }
    }
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i) {
        tgt_cfg* t = &tgts[i];
        if (t->zombie_gen && acked(t->zombie_gen)) {
            if (t->port && client)
                jack_port_unregister(client, t->port);
            free(t->offline_buf);
            memset(t, 0, sizeof *t);
        }
    }
}

void zynmod_gc(void) {
    pthread_mutex_lock(&cfg_lock);
    gc_locked();
    pthread_mutex_unlock(&cfg_lock);
}

static int slot_free_src(int i) {
    return !srcs[i].used && !srcs[i].removed && !srcs[i].zombie_gen;
}

static int slot_free_tgt(int i) {
    return !tgts[i].used && !tgts[i].removed && !tgts[i].zombie_gen;
}

static int slot_free_bind(int i) {
    return !binds[i].used && !binds[i].removed && !binds[i].zombie_gen;
}

static jack_port_t* register_cv_port(const char* short_name, unsigned long flags, char* full, size_t full_size) {
    jack_port_t* port = jack_port_register(client, short_name, JACK_DEFAULT_AUDIO_TYPE, flags, 0);
    if (!port)
        return NULL;
    jack_uuid_t uuid = jack_port_uuid(port);
    jack_set_property(client, uuid, SIGNAL_TYPE_KEY, "CV", "text/plain");
    snprintf(full, full_size, "%s", jack_port_name(port));
    return port;
}

static int valid_range(const zynmod_range* r) {
    return r && r->vmax > r->vmin;
}

int zynmod_source_cv(const zynmod_range* range) {
    if (!valid_range(range))
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_CV_IN; ++i)
            if (slot_free_src(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        src_cfg* s = &srcs[slot];
        char short_name[32];
        snprintf(short_name, sizeof short_name, "cv_in_%d", slot);
        if (client) {
            s->port = register_cv_port(short_name, JackPortIsInput, s->name, sizeof s->name);
            if (!s->port)
                slot = -3;
        } else {
            s->offline_buf = calloc(offline_max_frames, sizeof(float));
            snprintf(s->name, sizeof s->name, "%s:%s", client_name, short_name);
        }
        if (slot >= 0) {
            s->used = 1;
            s->range = *range;
            atomic_fetch_add(&src_epoch[slot], 1);
            /* (the callback runs no table with this slot yet: its monitor entry starts over) */
            atomic_store(&mon_s[slot].active, 0);
            atomic_store(&mon_s[slot].updates, 0);
            dirty = 1;
        }
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_source_set_range(int slot, const zynmod_range* range) {
    if (slot < 0 || slot >= ZYNMOD_MAX_SOURCES || !valid_range(range))
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (srcs[slot].used) {
        srcs[slot].range = *range;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

static void remove_binding_locked(int i) {
    if (binds[i].used) {
        binds[i].used = 0;
        binds[i].removed = 1;
        dirty = 1;
    }
}

int zynmod_source_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_SOURCES)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (srcs[slot].used) {
        for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
            if (binds[i].used && binds[i].src == slot)
                remove_binding_locked(i);
        srcs[slot].used = 0;
        srcs[slot].removed = 1;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

const char* zynmod_source_port(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_SOURCES || !srcs[slot].used)
        return NULL;
    return srcs[slot].name;
}

static int valid_map(const zynmod_map* m) {
    return m && m->kind >= ZYNMOD_MAP_LINEAR && m->kind <= ZYNMOD_MAP_FIXED && m->n_ticks >= 0 &&
           m->n_ticks <= ZYNMOD_MAX_TICKS && m->vmax >= m->vmin;
}

int zynmod_target_cv(const zynmod_map* map, double base) {
    if (!valid_map(map))
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_CV_OUT; ++i)
            if (slot_free_tgt(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        tgt_cfg* t = &tgts[slot];
        char short_name[32];
        snprintf(short_name, sizeof short_name, "cv_out_%d", slot);
        if (client) {
            t->port = register_cv_port(short_name, JackPortIsOutput, t->name, sizeof t->name);
            if (!t->port)
                slot = -3;
        } else {
            t->offline_buf = calloc(offline_max_frames, sizeof(float));
            snprintf(t->name, sizeof t->name, "%s:%s", client_name, short_name);
        }
        if (slot >= 0) {
            t->used = 1;
            t->map = *map;
            ad_store(&base_v[slot], base);
            atomic_fetch_add(&tgt_epoch[slot], 1);
            atomic_store(&mon_t[slot].active, 0);
            atomic_store(&mon_t[slot].updates, 0);
            dirty = 1;
        }
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_target_set_map(int slot, const zynmod_map* map) {
    if (slot < 0 || slot >= ZYNMOD_MAX_TARGETS || !valid_map(map))
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (tgts[slot].used) {
        tgts[slot].map = *map;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_target_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_TARGETS)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (tgts[slot].used) {
        for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
            if (binds[i].used && binds[i].tgt == slot)
                remove_binding_locked(i);
        tgts[slot].used = 0;
        tgts[slot].removed = 1;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

const char* zynmod_target_port(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_TARGETS || !tgts[slot].used)
        return NULL;
    return tgts[slot].name;
}

static int valid_binding(int curve, int mode, double lo, double hi) {
    return curve >= ZYNMOD_CURVE_LINEAR && curve <= ZYNMOD_CURVE_LOG && (mode == ZYNMOD_MODE_MODULATE ||
           mode == ZYNMOD_MODE_SET) && lo >= 0.0 && hi <= 1.0 && hi >= lo;
}

int zynmod_binding(int src, int tgt, double depth, int curve, int mode, double lo, double hi, int rank) {
    if (src < 0 || src >= ZYNMOD_MAX_SOURCES || tgt < 0 || tgt >= ZYNMOD_MAX_TARGETS ||
        !valid_binding(curve, mode, lo, hi))
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised && srcs[src].used && tgts[tgt].used) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
            if (slot_free_bind(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        bind_cfg* b = &binds[slot];
        b->used = 1;
        b->src = src;
        b->tgt = tgt;
        b->curve = curve;
        b->mode = mode;
        b->lo = lo;
        b->hi = hi;
        b->rank = rank;
        ad_store(&depth_v[slot], depth);
        dirty = 1;
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_binding_update(int slot, int curve, int mode, double lo, double hi, int rank) {
    if (slot < 0 || slot >= ZYNMOD_MAX_BINDINGS || !valid_binding(curve, mode, lo, hi))
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    bind_cfg* b = &binds[slot];
    if (b->used) {
        if (b->curve != curve || b->mode != mode || b->lo != lo || b->hi != hi || b->rank != rank) {
            b->curve = curve;
            b->mode = mode;
            b->lo = lo;
            b->hi = hi;
            b->rank = rank;
            dirty = 1;
        }
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_binding_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_BINDINGS)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = binds[slot].used ? 0 : -1;
    remove_binding_locked(slot);
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

/* Bindings of a target, "set" first, then "modulate", each by rank (insertion sort: few) */
static int collect_bindings(int tgt, int mode, int* out) {
    int n = 0;
    for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i) {
        bind_cfg* b = &binds[i];
        if (!b->used || b->tgt != tgt || b->mode != mode || !srcs[b->src].used)
            continue;
        int j = n++;
        while (j > 0 && binds[out[j - 1]].rank > b->rank) {
            out[j] = out[j - 1];
            --j;
        }
        out[j] = i;
    }
    return n;
}

/* Wait up to wait_ms for the callback to run table gen, then free what it left. 0: it does, 1: not yet */
static int wait_acked(uint32_t gen, int wait_ms) {
    for (int waited = 0; wait_ms > 0 && waited < wait_ms * 10 && !acked(gen); ++waited)
        usleep(100);
    pthread_mutex_lock(&cfg_lock);
    gc_locked();
    pthread_mutex_unlock(&cfg_lock);
    return acked(gen) ? 0 : 1;
}

int zynmod_commit(int wait_ms) {
    pthread_mutex_lock(&cfg_lock);
    if (!initialised) {
        pthread_mutex_unlock(&cfg_lock);
        return -1;
    }
    gc_locked();
    if (!dirty) {
        /* nothing new: wait for the last commit (if any) */
        uint32_t gen = atomic_load(&committed_gen);
        pthread_mutex_unlock(&cfg_lock);
        if (gen == 0)
            return 0;
        return wait_acked(gen, wait_ms);
    }
    table* t = calloc(1, sizeof *t);
    if (!t) {
        pthread_mutex_unlock(&cfg_lock);
        return -2;
    }
    t->gen = ++next_gen;
    if (t->gen == 0)
        t->gen = ++next_gen; /* 0 means "none" */
    int src_index[ZYNMOD_MAX_SOURCES];
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i) {
        src_index[i] = -1;
        if (!srcs[i].used || t->n_src >= ZYNMOD_MAX_CV_IN)
            continue;
        t_src* s = &t->src[t->n_src];
        s->slot = i;
        s->epoch = atomic_load(&src_epoch[i]);
        s->r = srcs[i].range;
        s->port = srcs[i].port;
        s->offline_buf = srcs[i].offline_buf;
        src_index[i] = t->n_src++;
    }
    int idx[ZYNMOD_MAX_BINDINGS];
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i) {
        if (!tgts[i].used || t->n_tgt >= ZYNMOD_MAX_CV_OUT)
            continue;
        t_tgt* tg = &t->tgt[t->n_tgt++];
        tg->slot = i;
        tg->epoch = atomic_load(&tgt_epoch[i]);
        tg->map = tgts[i].map;
        tg->range = tg->map.vmax - tg->map.vmin;
        tg->port = tgts[i].port;
        tg->offline_buf = tgts[i].offline_buf;
        tg->b0 = t->n_bind;
        tg->lim_lo = 0.0;
        tg->lim_hi = 1.0;
        for (int mode = ZYNMOD_MODE_SET; mode >= ZYNMOD_MODE_MODULATE; --mode) {
            int n = collect_bindings(i, mode, idx);
            for (int j = 0; j < n; ++j) {
                bind_cfg* b = &binds[idx[j]];
                t_bind* tb = &t->bind[t->n_bind++];
                tb->slot = idx[j];
                tb->src = src_index[b->src];
                tb->curve = b->curve;
                tb->lo = b->lo;
                tb->hi = b->hi;
                if (mode == ZYNMOD_MODE_SET) {
                    tg->n_set++;
                } else {
                    if (tg->n_mod == 0) {
                        tg->lim_lo = b->lo;
                        tg->lim_hi = b->hi;
                    } else {
                        tg->lim_lo = tg->lim_lo > b->lo ? tg->lim_lo : b->lo;
                        tg->lim_hi = tg->lim_hi < b->hi ? tg->lim_hi : b->hi;
                    }
                    tg->n_mod++;
                }
            }
        }
        if (tg->lim_hi < tg->lim_lo)
            tg->lim_hi = tg->lim_lo;
    }
    /* Slots removed since the last commit: zombies until the callback runs this table */
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i)
        if (srcs[i].removed) {
            srcs[i].removed = 0;
            srcs[i].zombie_gen = t->gen;
        }
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i)
        if (tgts[i].removed) {
            tgts[i].removed = 0;
            tgts[i].zombie_gen = t->gen;
        }
    for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
        if (binds[i].removed) {
            binds[i].removed = 0;
            binds[i].zombie_gen = t->gen;
        }
    dirty = 0;
    /* A table the callback never took is replaced (it never touched it) */
    free(atomic_exchange_explicit(&pending, t, memory_order_acq_rel));
    atomic_store(&committed_gen, t->gen);
    uint32_t gen = t->gen;
    pthread_mutex_unlock(&cfg_lock);
    return wait_acked(gen, wait_ms);
}

void zynmod_set_base(int tgt, double base) {
    if (tgt >= 0 && tgt < ZYNMOD_MAX_TARGETS)
        ad_store(&base_v[tgt], base);
}

double zynmod_get_base(int tgt) {
    if (tgt >= 0 && tgt < ZYNMOD_MAX_TARGETS)
        return ad_load(&base_v[tgt]);
    return NAN;
}

void zynmod_set_depth(int binding, double depth) {
    if (binding >= 0 && binding < ZYNMOD_MAX_BINDINGS)
        ad_store(&depth_v[binding], depth);
}

double zynmod_get_depth(int binding) {
    if (binding >= 0 && binding < ZYNMOD_MAX_BINDINGS)
        return ad_load(&depth_v[binding]);
    return NAN;
}

/* ---------------------------------------------------------------------------------------------
 * Monitor, stats
 * ------------------------------------------------------------------------------------------- */

int zynmod_monitor_sources(zynmod_mon_source* out, int n, int reset) {
    pthread_mutex_lock(&cfg_lock);
    int k = 0;
    for (int i = 0; i < ZYNMOD_MAX_SOURCES && k < n; ++i) {
        if (!srcs[i].used)
            continue;
        mon_src* m = &mon_s[i];
        zynmod_mon_source* o = &out[k++];
        for (int tries = 0; tries < 1000; ++tries) {
            uint32_t s1 = atomic_load_explicit(&m->seq, memory_order_acquire);
            if (s1 & 1)
                continue;
            o->slot = i;
            o->active = atomic_load_explicit(&m->active, memory_order_relaxed);
            o->updates = atomic_load_explicit(&m->updates, memory_order_relaxed);
            o->reserved = 0;
            o->value = mon_load(&m->value);
            o->vmin = mon_load(&m->vmin);
            o->vmax = mon_load(&m->vmax);
            o->frame = atomic_load_explicit(&m->frame, memory_order_relaxed);
            o->mono_us = atomic_load_explicit(&m->mono_us, memory_order_relaxed);
            atomic_thread_fence(memory_order_acquire);
            if (atomic_load_explicit(&m->seq, memory_order_relaxed) == s1)
                break;
        }
        if (o->updates == 0)
            o->active = 0;
    }
    if (reset)
        atomic_fetch_add_explicit(&mon_reset_req, 1, memory_order_release);
    pthread_mutex_unlock(&cfg_lock);
    return k;
}

int zynmod_monitor_targets(zynmod_mon_target* out, int n) {
    pthread_mutex_lock(&cfg_lock);
    int k = 0;
    for (int i = 0; i < ZYNMOD_MAX_TARGETS && k < n; ++i) {
        if (!tgts[i].used)
            continue;
        mon_tgt* m = &mon_t[i];
        zynmod_mon_target* o = &out[k++];
        for (int tries = 0; tries < 1000; ++tries) {
            uint32_t s1 = atomic_load_explicit(&m->seq, memory_order_acquire);
            if (s1 & 1)
                continue;
            o->slot = i;
            o->active = atomic_load_explicit(&m->active, memory_order_relaxed);
            o->updates = atomic_load_explicit(&m->updates, memory_order_relaxed);
            o->reserved = 0;
            o->value = mon_load(&m->value);
            o->pos = mon_load(&m->pos);
            o->base = mon_load(&m->base);
            o->frame = atomic_load_explicit(&m->frame, memory_order_relaxed);
            o->mono_us = atomic_load_explicit(&m->mono_us, memory_order_relaxed);
            atomic_thread_fence(memory_order_acquire);
            if (atomic_load_explicit(&m->seq, memory_order_relaxed) == s1)
                break;
        }
        if (o->updates == 0)
            o->active = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return k;
}

void zynmod_set_monitor_interval(uint32_t frames) {
    atomic_store(&mon_interval, frames ? frames : 1);
}

int zynmod_get_stats(zynmod_stats* out) {
    if (!out)
        return -1;
    memset(out, 0, sizeof *out);
    out->cycles = atomic_load(&st_cycles);
    out->frames = atomic_load(&st_frames);
    out->swaps = atomic_load(&st_swaps);
    out->cb_ns_sum = atomic_load(&st_ns_sum);
    out->cb_ns_max = atomic_load(&st_ns_max);
    out->cb_ns_last = atomic_load(&st_ns_last);
    for (int i = 0; i < 32; ++i)
        out->cb_hist[i] = atomic_load(&st_hist[i]);
    pthread_mutex_lock(&cfg_lock);
    out->gen = atomic_load(&committed_gen);
    out->acked_gen = atomic_load(&acked_gen);
    /* the counts of the last committed configuration */
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i)
        out->n_sources += srcs[i].used;
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i)
        out->n_targets += tgts[i].used;
    for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
        out->n_bindings += binds[i].used;
    out->sample_rate = zynmod_sample_rate();
    out->buffer_size = zynmod_buffer_size();
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

void zynmod_reset_stats(void) {
    atomic_store(&st_cycles, 0);
    atomic_store(&st_frames, 0);
    atomic_store(&st_swaps, 0);
    atomic_store(&st_ns_sum, 0);
    atomic_store(&st_ns_max, 0);
    atomic_store(&st_ns_last, 0);
    for (int i = 0; i < 32; ++i)
        atomic_store(&st_hist[i], 0);
}

/* ---------------------------------------------------------------------------------------------
 * Offline mode, test hooks
 * ------------------------------------------------------------------------------------------- */

float* zynmod_offline_source_buffer(int slot) {
    if (!offline || slot < 0 || slot >= ZYNMOD_MAX_SOURCES)
        return NULL;
    return srcs[slot].offline_buf;
}

float* zynmod_offline_target_buffer(int slot) {
    if (!offline || slot < 0 || slot >= ZYNMOD_MAX_TARGETS)
        return NULL;
    return tgts[slot].offline_buf;
}

int zynmod_offline_process(uint32_t nframes) {
    if (!offline || !initialised || nframes > offline_max_frames)
        return -1;
    run_cycle(nframes, offline_frame);
    offline_frame += nframes;
    return 0;
}

void zynmod_set_rt_probe(zynmod_rt_probe_fn fn) {
    atomic_store_explicit(&rt_probe, fn, memory_order_release);
}
