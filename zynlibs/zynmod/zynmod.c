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
 * ModulationManager's tick, in double precision like Python (tests/native/zynmod: parity).
 *
 * Ring targets (phase 2): jalv's timed automation areas (tpi.h). The renderer has its own mapping
 * of each area's memfd and is the one writer of its ring TPI_SLOT_RENDERER: the callback writes
 * all records (also a removed target's release, at the table swap); after zynmod_end() the
 * configuration side writes the last releases (the callback is gone). Records are stamped with
 * the cycle's frames (TPI_FRAMES): due in the same cycle while the jalv's order port is
 * connected to zynmod:order_out (the jalv runs after zynmod), else one period ahead.
 *
 * ZM modulators (M2b, zynmod_zm.c): the built-in LFO, Random, MIDI CC and MIDI note rendered per
 * sample. Their outputs are sources like the CV inputs, their parameters targets like the CV
 * outputs (a cascade: an LFO's rate modulated by another LFO); per chunk the modulators run in
 * dependency order (each after the modulators its parameters' bindings read), each first rendering
 * its parameter targets, then its outputs; then the other targets. MIDI comes from the renderer's
 * MIDI inputs at its frames (a modulation chain's zmop, MIDI CC devices), the synced position
 * from the JACK transport (zynseq is the timebase master), once per cycle. */

#define _GNU_SOURCE
#include "zynmod.h"

#include "../zyntpi/tpi.h"

#include "zynmod_zm.h"

#include <jack/jack.h>
#include <jack/metadata.h>
#include <jack/midiport.h>
#include <jack/transport.h>
#include <math.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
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

enum { SRC_CV = 0, SRC_ZM = 1 };

typedef struct {
    int used;               /* configured: in the next table */
    uint32_t zombie_gen;    /* removed: free once the callback runs this table (0: not removed) */
    int removed;            /* removed since the last commit (zombie_gen set at the commit) */
    int kind;               /* SRC_CV (a port), SRC_ZM (a ZM modulator's output) */
    jack_port_t* port;
    float* offline_buf;
    char name[128];
    zynmod_range range;
    int zm, output;         /* SRC_ZM */
} src_cfg;

enum { TGT_CV = 0, TGT_TPI = 1, TGT_ZM = 2 };

typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    int kind;               /* TGT_CV, TGT_TPI */
    jack_port_t* port;
    float* offline_buf;
    char name[128];
    zynmod_map map;
    int area;               /* TGT_TPI: the area slot, its control index, ZYNMOD_TPI_* flags */
    uint32_t control;
    uint32_t tflags;
    int zm, param;          /* TGT_ZM: a ZM modulator's parameter */
} tgt_cfg;

/* A ZM modulator */
typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    int kind;               /* ZYNMOD_ZM_* */
    int midi;               /* its MIDI input slot, -1 */
} zm_cfg;

/* A MIDI input port midi_in_N */
typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    jack_port_t* port;
    char name[128];
} midi_cfg;

/* A jalv automation area: the renderer's own mapping of its memfd, its ring TPI_SLOT_RENDERER */
typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    void* mem;
    size_t size;
    tpi_header* hdr;
    tpi_ring_view view;
    uint32_t claim_id;
    int order_mode;         /* -1: the edge from the JACK connections, 0/1 forced */
    char order_port[256];   /* the jalv's automation_in, "" without */
} area_cfg;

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
    int kind;               /* SRC_CV, SRC_ZM */
    int16_t zm, output;     /* SRC_ZM: index into table.zm, the output */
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
    int kind;               /* TGT_CV, TGT_TPI, TGT_ZM */
    uint32_t control;       /* TGT_TPI: the control index, ZYNMOD_TPI_* flags */
    uint32_t tflags;
} t_tgt;

/* A ZM modulator in the table, in dependency order */
typedef struct {
    uint16_t slot;
    uint32_t epoch;
    int kind;
    int16_t midi;                   /* index into table.midi, -1 */
    int16_t out_src[ZYNMOD_ZM_OUTPUTS];   /* its outputs' sources (table.src), -1: not configured */
    int16_t ptgt[ZYNMOD_ZP_COUNT];  /* its parameters' targets (table.tgt), -1: the plain parameter */
} t_zm;

typedef struct {
    uint16_t slot;
    jack_port_t* port;
} t_midi;

typedef struct {
    uint16_t slot;
    uint32_t epoch;
    tpi_header* hdr;
    tpi_ring_view view;
    uint16_t tg0, n_tg;     /* its targets in table.tgt (contiguous) */
} t_area;

typedef struct {
    uint16_t slot;          /* for its depth */
    uint16_t src;           /* index into table.src */
    int32_t curve;
    double lo, hi;
} t_bind;

typedef struct table {
    struct table* next;     /* the retired list */
    uint32_t gen;
    int n_src, n_tgt, n_bind, n_area, n_zm, n_midi;
    t_src src[ZYNMOD_MAX_SOURCES];
    t_tgt tgt[ZYNMOD_MAX_TARGETS];  /* the CV targets, then each area's ring targets, then ZM parameters */
    t_bind bind[ZYNMOD_MAX_BINDINGS];
    t_area area[ZYNMOD_MAX_AREAS];
    t_zm zm[ZYNMOD_MAX_ZM];         /* in dependency order */
    t_midi midi[ZYNMOD_MAX_MIDI_IN];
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
static area_cfg areas[ZYNMOD_MAX_AREAS];
static zm_cfg zms[ZYNMOD_MAX_ZM];
static midi_cfg midis[ZYNMOD_MAX_MIDI_IN];
static _Atomic uint32_t zm_epoch[ZYNMOD_MAX_ZM];
static _Atomic uint32_t src_epoch[ZYNMOD_MAX_SOURCES];
static _Atomic uint32_t tgt_epoch[ZYNMOD_MAX_TARGETS];
static _Atomic uint32_t area_epoch[ZYNMOD_MAX_AREAS];
static _Atomic int area_edge[ZYNMOD_MAX_AREAS];    /* the order edge exists (configuration side sets it) */
static jack_port_t* order_out = NULL;
static char order_out_name[128] = "";
static _Atomic uint32_t graph_seq = 0;             /* JACK connections changed (a notification) */
static uint32_t graph_seen = 0;                    /* the configuration side checked the edges at */
static uint32_t rt_rate = 48000;                   /* the callback's sample rate */

static _Atomic(table*) pending = NULL;
static _Atomic(table*) retired = NULL;     /* a list through table.next */
static table* current = NULL;              /* the callback's */
static _Atomic uint32_t committed_gen = 0;
static _Atomic uint32_t acked_gen = 0;
static uint32_t next_gen = 0;
static int dirty = 0;                      /* configuration changed since the last commit */

static adouble base_v[ZYNMOD_MAX_TARGETS];
static adouble depth_v[ZYNMOD_MAX_BINDINGS];
static adouble zm_par[ZYNMOD_MAX_ZM][ZYNMOD_ZP_COUNT];    /* ZM parameters (fast path) */
/* The tempo without a BBT position (zynseq's, set from Python), its factor, beats per bar */
static adouble tempo_bpm, tempo_factor;
static _Atomic int tempo_bpb = 4;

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
    /* ring targets: what the jalv has (held: the last record's end value), this cycle's values */
    double held;
    int held_valid;
    int64_t settle;           /* frames left with records every cycle (a new target) */
    double c_first, c_last, prev;
    uint32_t n_steps;
    uint32_t step_frame[ZYNMOD_TPI_MAX_STEPS];
    double step_val[ZYNMOD_TPI_MAX_STEPS];
} rt_tgt_state;

/* The callback's state per area */
typedef struct {
    uint32_t epoch;
    uint32_t last_alive;
    uint64_t still_frames;    /* frames since the reader's counter last moved */
    int stalled;
    int resend;               /* every target's records again (a stall ended, records lost) */
    int delay;
} rt_area_state;

static rt_src_state rt_src[ZYNMOD_MAX_SOURCES];
static rt_tgt_state rt_tgt[ZYNMOD_MAX_TARGETS];
static rt_area_state rt_area[ZYNMOD_MAX_AREAS];
static zm_state rt_zm[ZYNMOD_MAX_ZM];

/* The transport as the synced modulators see it (the callback's; published for zynmod_transport_info) */
typedef struct {
    int init;
    double beat;            /* at this cycle's first frame */
    double bpf;             /* beats per frame in this cycle */
    int bpb;
    int rolling, bbt;
    double bpm_bbt;         /* the BBT's tempo of the last rolling cycle (x factor) */
    uint32_t n;             /* this cycle's frames */
    uint32_t relocations;
    double last_error;
} rt_transport_state;
static rt_transport_state rt_tp;
static _Atomic uint64_t tp_pub_beat, tp_pub_bpm, tp_pub_err;
static _Atomic int tp_pub_rolling, tp_pub_bbt, tp_pub_bpb;
static _Atomic uint32_t tp_pub_reloc;
/* A relocation: the transport's position differs from the renderer's by more than this (beats);
   smaller differences are corrected by TP_GAIN per cycle (the BBT's tick is quantised) */
#define TP_JUMP 0.125
#define TP_SETTLE_S 0.1

/* The callback's 64-bit frame counter (JACK's frame time wraps at 32 bits) */
static uint64_t rt_frame64 = 0;
static uint32_t rt_last_frame32 = 0;
static int rt_have_frame = 0;

/* MIDI of a cycle per table MIDI input (read once per cycle) */
static zm_midi_ev rt_midi_ev[ZYNMOD_MAX_MIDI_IN][ZYNMOD_MIDI_EVENTS];
static int rt_midi_n[ZYNMOD_MAX_MIDI_IN];

/* Offline mode: MIDI queued for the next cycle per MIDI slot, the transport, captured values */
static zm_midi_ev off_midi[ZYNMOD_MAX_MIDI_IN][ZYNMOD_MIDI_EVENTS];
static int off_midi_n[ZYNMOD_MAX_MIDI_IN];
static struct {
    int state;              /* -1 none (no BBT), 0 stopped, 1 rolling */
    int32_t bar, beat;
    double tick, bpm, bpb, tpb;
} off_tp = {-1, 1, 1, 0.0, 120.0, 4.0, 1920.0};
static double* off_vals = NULL;     /* [ZYNMOD_MAX_SOURCES][offline_max_frames] */
/* Per area, written by the callback, read by zynmod_area_info */
static _Atomic uint64_t area_records[ZYNMOD_MAX_AREAS], area_lost[ZYNMOD_MAX_AREAS];
static _Atomic uint32_t area_stalls[ZYNMOD_MAX_AREAS];
static _Atomic int area_stalled[ZYNMOD_MAX_AREAS], area_delay[ZYNMOD_MAX_AREAS];
static _Atomic uint32_t area_seen[ZYNMOD_MAX_AREAS];   /* the epoch the callback last wrote */
static mon_src mon_s[ZYNMOD_MAX_SOURCES];
static mon_tgt mon_t[ZYNMOD_MAX_TARGETS];
static _Atomic uint32_t mon_reset_req = 0;
static uint32_t mon_reset_seen = 0;        /* the callback's */
static _Atomic uint32_t mon_interval = 480;
static uint32_t mon_countdown = 0;         /* the callback's */

/* The callback's scratch: the sources' normalised values of a chunk (and the first sample with a
   value: a MIDI CC before its first CC has none), a modulator's parameter values; an area's records */
static double nbuf[ZYNMOD_MAX_SOURCES][ZYNMOD_CHUNK];
static int nvalid[ZYNMOD_MAX_SOURCES];
static zynmod_range zm_ranges[ZYNMOD_MAX_SOURCES];
static double pbuf[ZYNMOD_ZP_COUNT][ZYNMOD_CHUNK];
#define REC_MAX (ZYNMOD_MAX_TARGETS * (ZYNMOD_TPI_MAX_STEPS + 2))
static tpi_event recbuf[REC_MAX];
static int32_t recoff[REC_MAX];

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
   the kind switched outside them), with the same operations in the same order as Python.
   fv (NULL: all have values): per source the first sample with a value; before it a "set" binding
   is skipped (as the tick skips a source without a value) and a "modulate" one adds 0; a target
   whose "modulate" bindings have no value in the chunk at all stays at its base (unlimited). */
static void render_chunk(const t_tgt* tg, const t_bind* binds_, const double* dep, double base, double base_pos,
                         double nb[][ZYNMOD_CHUNK], const zynmod_range* const* ranges, const int* fv, uint32_t n,
                         double* vals, double* pos_last, double* base_last) {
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
                if (fv && (int)i < fv[b->src])
                    continue;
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
    int any = 1;
    if (fv && tg->n_mod) {
        any = 0;
        for (int k = 0; k < tg->n_mod && !any; ++k)
            any = fv[binds_[tg->n_set + k].src] < (int)n;
    }
    if (!tg->n_mod || !any || m->kind == ZYNMOD_MAP_FIXED || range == 0.0) {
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
    render_chunk(&tg, bs, dep, base, value2pos(map, tg.range, base), nb, rs, NULL, 1, &v, &pos, &bv);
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

/* ---------------------------------------------------------------------------------------------
 * Ring targets: records per area (the callback is the one writer of each area's renderer ring)
 * ------------------------------------------------------------------------------------------- */

static inline int area_delay_of(const t_area* a, uint32_t nframes) {
    return atomic_load_explicit(&area_edge[a->slot], memory_order_relaxed) ? 0 : (int)nframes;
}

static inline void rec_add(int* n, uint32_t f, int32_t off, uint16_t kind, uint16_t flags, uint32_t target,
                           float value, uint32_t dur_us) {
    if (*n >= REC_MAX)
        return;
    tpi_event* e = &recbuf[*n];
    recoff[*n] = off;
    e->t_us = 0;
    e->t_frames = f + (uint32_t)off;
    e->kind = kind;
    e->flags = (uint16_t)(TPI_FRAMES | flags);
    e->target = target;
    e->value = value;
    e->dur_us = dur_us;
    e->tag = f;
    ++*n;
}

/* Write an area's records of this cycle, in time order (a ring is read in order) */
static void rec_flush(const t_area* a, int n) {
    if (n <= 0)
        return;
    for (int i = 1; i < n; ++i) {
        /* stable insertion sort by frame: nearly sorted (the targets' first records at frame 0) */
        if (recoff[i - 1] <= recoff[i])
            continue;
        tpi_event e = recbuf[i];
        int32_t o = recoff[i];
        int j = i;
        for (; j > 0 && recoff[j - 1] > o; --j) {
            recbuf[j] = recbuf[j - 1];
            recoff[j] = recoff[j - 1];
        }
        recbuf[j] = e;
        recoff[j] = o;
    }
    uint32_t k = tpi_write(a->view, recbuf, (uint32_t)n);
    atomic_fetch_add_explicit(&area_records[a->slot], k, memory_order_relaxed);
    if (k < (uint32_t)n) {
        /* the ring is full: everything again next cycle */
        atomic_fetch_add_explicit(&area_lost[a->slot], (uint32_t)n - k, memory_order_relaxed);
        rt_area[a->slot].resend = 1;
    }
}

static inline int same_target(const t_tgt* a, const t_tgt* b) {
    return a->slot == b->slot && a->epoch == b->epoch;
}

/* The ring targets of the table the callback ran that the new one hasn't: a SET of the base
   and a RELEASE each (the hand-over to another writer, or the end of the modulation) */
static void release_removed(const table* old, const table* t, uint32_t f0, uint32_t nframes) {
    for (int a = 0; a < old->n_area; ++a) {
        const t_area* ar = &old->area[a];
        uint32_t f = f0 + (uint32_t)area_delay_of(ar, nframes);
        int n = 0;
        for (int k = ar->tg0; k < ar->tg0 + ar->n_tg; ++k) {
            const t_tgt* tg = &old->tgt[k];
            int kept = 0;
            for (int j = 0; j < t->n_tgt && !kept; ++j)
                kept = same_target(&t->tgt[j], tg);
            const rt_tgt_state* st = &rt_tgt[tg->slot];
            if (kept || st->epoch != tg->epoch)
                continue;
            double base = tg->n_set && st->have ? st->base : ad_load(&base_v[tg->slot]);
            rec_add(&n, f, 0, TPI_SET, 0, tg->control, (float)base, 0);
            rec_add(&n, f, 0, TPI_RELEASE, 0, tg->control, 0.0f, 0);
        }
        rec_flush(ar, n);
    }
}

/* An area's records of this cycle (after its targets' values): per continuous target a SET of
   the value at the first frame and a RAMP to the value at the last one, when it changed; per
   discrete target a SET at each frame it changed. Stamped f0 + delay: 0 with the order edge,
   the period without. Nothing while the reader stalls (it resends when it counts again). */
static void write_area(const table* t, const t_area* ar, uint32_t f0, uint32_t nframes) {
    rt_area_state* as = &rt_area[ar->slot];
    uint32_t alive = atomic_load_explicit(&ar->hdr->reader_alive, memory_order_relaxed);
    uint32_t ntg = atomic_load_explicit(&ar->hdr->n_targets, memory_order_relaxed);
    if (as->epoch != ar->epoch) {
        memset(as, 0, sizeof *as);
        as->epoch = ar->epoch;
        as->last_alive = alive;
        as->resend = 1;
    }
    if (alive != as->last_alive || !ntg) {
        as->last_alive = alive;
        as->still_frames = 0;
    } else {
        as->still_frames += nframes;
    }
    int stalled = !ntg || as->still_frames > (uint64_t)rt_rate * ZYNMOD_TPI_STALL_MS / 1000;
    if (stalled != as->stalled) {
        as->stalled = stalled;
        atomic_store_explicit(&area_stalled[ar->slot], stalled, memory_order_relaxed);
        if (stalled && ntg)
            atomic_fetch_add_explicit(&area_stalls[ar->slot], 1, memory_order_relaxed);
        else if (!stalled)
            as->resend = 1;
    }
    int d = area_delay_of(ar, nframes);
    as->delay = d;
    atomic_store_explicit(&area_delay[ar->slot], d, memory_order_relaxed);
    atomic_store_explicit(&area_seen[ar->slot], ar->epoch, memory_order_relaxed);
    if (stalled)
        return;
    uint32_t f = f0 + (uint32_t)d;
    uint32_t dur_us = nframes > 1 ? (uint32_t)((double)(nframes - 1) * 1e6 / rt_rate + 0.5) : 0;
    int resend = as->resend;
    as->resend = 0;
    int n = 0;
    for (int k = ar->tg0; k < ar->tg0 + ar->n_tg; ++k) {
        const t_tgt* tg = &t->tgt[k];
        rt_tgt_state* st = &rt_tgt[tg->slot];
        if (tg->control >= ntg)
            continue;   /* not a control of this reader */
        int force = resend || st->settle > 0 || !st->held_valid;
        if (tg->tflags & ZYNMOD_TPI_DISCRETE) {
            if (force)
                rec_add(&n, f, 0, TPI_SET, 0, tg->control, (float)st->c_first, 0);
            for (uint32_t i = 0; i < st->n_steps; ++i)
                if (!force || st->step_frame[i] > 0)
                    rec_add(&n, f, (int32_t)st->step_frame[i], TPI_SET, 0, tg->control, (float)st->step_val[i], 0);
        } else if (force || st->c_first != st->held || st->c_last != st->c_first) {
            rec_add(&n, f, 0, TPI_SET, 0, tg->control, (float)st->c_first, 0);
            if (st->c_last != st->c_first && dur_us)
                rec_add(&n, f, 0, TPI_RAMP, (tg->tflags & ZYNMOD_TPI_LOG) ? TPI_LOG : 0, tg->control,
                        (float)st->c_last, dur_us);
        }
        st->held = st->c_last;
        st->held_valid = 1;
        if (st->settle > 0)
            st->settle -= nframes;
    }
    rec_flush(ar, n);
}

static void take_pending(uint32_t f0, uint32_t nframes) {
    table* t = atomic_exchange_explicit(&pending, NULL, memory_order_acq_rel);
    if (!t)
        return;
    table* old = current;
    if (old)
        release_removed(old, t, f0, nframes);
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

/* A ring target's values of a chunk at frames o..o+n-1: the cycle's first and last value (as
   float: what a record carries), a discrete target's changes */
static void tpi_chunk(const t_tgt* tg, rt_tgt_state* st, const double* vals, uint32_t o, uint32_t n) {
    if (o == 0) {
        st->c_first = (float)vals[0];
        st->n_steps = 0;
        st->prev = st->held_valid ? st->held : NAN;
    }
    st->c_last = (float)vals[n - 1];
    if (!(tg->tflags & ZYNMOD_TPI_DISCRETE))
        return;
    double prev = st->prev;
    for (uint32_t i = 0; i < n; ++i) {
        double v = (float)vals[i];
        if (v != prev) {
            uint32_t j = st->n_steps < ZYNMOD_TPI_MAX_STEPS ? st->n_steps++ : ZYNMOD_TPI_MAX_STEPS - 1;
            st->step_frame[j] = o + i;
            st->step_val[j] = v;
            prev = v;
        }
    }
    st->prev = prev;
}

/* The transport once per cycle: the beat at the cycle's first frame and the beats per frame.
   Rolling with a BBT position (zynseq, the timebase master): the renderer's own position goes on
   with the tempo and is pulled towards the transport's (its tick is quantised), a larger difference
   (a start, a locate) is a relocation: the transport's position. Stopped or without BBT: it runs on
   from the last position at the tempo (zynseq's, from Python; the BBT's while it has one).
   A cycle in JackTransportStarting (a reposition: zynseq repositions at each tempo change, also
   while rolling; or the start itself) runs on and keeps the rolling state: only stopped => rolling
   is a start (a relocation), a reposition while rolling is corrected like any difference.
   A difference below TP_JUMP is absorbed by the rate (the cycle's beats per frame), over about
   TP_SETTLE_S, so the position stays continuous: zynseq's ticks run at a new tempo from the cycle
   before its BBT shows it (measured: a period at the tempo difference), which the renderer can only
   follow afterwards (its last cycle is rendered already): no jump, a short phase lag. */
static void transport_cycle(uint32_t nframes) {
    int rolling = 0, starting = 0, bbt = 0, bpb = atomic_load_explicit(&tempo_bpb, memory_order_relaxed);
    double T = 0.0, bpm_t = 0.0;
    double factor = ad_load(&tempo_factor), bpm_py = ad_load(&tempo_bpm);
    if (!(factor > 0.0))
        factor = 1.0;
    if (client) {
        jack_position_t pos;
        jack_transport_state_t state = jack_transport_query(client, &pos);
        rolling = state == JackTransportRolling;
        starting = state == JackTransportStarting;
        if ((pos.valid & JackPositionBBT) && pos.beats_per_bar > 0 && pos.ticks_per_beat > 0 &&
            pos.beats_per_minute > 0) {
            bbt = 1;
            bpm_t = pos.beats_per_minute;
            bpb = (int)pos.beats_per_bar;
            T = (pos.bar - 1) * (double)pos.beats_per_bar + (pos.beat - 1) + pos.tick / pos.ticks_per_beat;
            if (pos.valid & JackBBTFrameOffset)
                T -= (double)pos.bbt_offset * bpm_t * factor / 60.0 / rt_rate;
        }
    } else if (off_tp.state >= 0) {
        rolling = off_tp.state == 1;
        starting = off_tp.state == 2;
        bbt = off_tp.bpb > 0 && off_tp.tpb > 0 && off_tp.bpm > 0;
        if (bbt) {
            bpm_t = off_tp.bpm;
            bpb = (int)off_tp.bpb;
            T = (off_tp.bar - 1) * off_tp.bpb + (off_tp.beat - 1) + off_tp.tick / off_tp.tpb;
        }
    }
    double bpm;
    if ((rolling || (starting && rt_tp.rolling)) && bbt)
        bpm = bpm_t * factor;
    else if (bpm_py > 0.0)
        bpm = bpm_py * factor;
    else if (bbt)
        bpm = bpm_t * factor;
    else
        bpm = 120.0 * factor;
    if (bpb < 1)
        bpb = 1;
    double pred = rt_tp.init ? rt_tp.beat + rt_tp.n * rt_tp.bpf : 0.0;
    double beat = pred, corr = 0.0;
    if (rolling && bbt) {
        rt_tp.bpm_bbt = bpm_t * factor;
        double err = T - pred;
        if (!rt_tp.init || !(rt_tp.rolling && rt_tp.bbt) || fabs(err) > TP_JUMP) {
            beat = T;
            rt_tp.relocations++;
        } else {
            double gain = nframes / (TP_SETTLE_S * rt_rate);
            corr = (gain < 0.5 ? gain : 0.5) * err / (nframes ? nframes : 1);
        }
        rt_tp.last_error = err;
    }
    rt_tp.init = 1;
    rt_tp.beat = beat;
    rt_tp.bpf = bpm / 60.0 / rt_rate + corr;
    rt_tp.bpb = bpb;
    if (!starting)
        rt_tp.rolling = rolling;
    rt_tp.bbt = bbt;
    rt_tp.n = nframes;
    mon_store(&tp_pub_beat, beat);
    mon_store(&tp_pub_bpm, bpm);
    mon_store(&tp_pub_err, rt_tp.last_error);
    atomic_store_explicit(&tp_pub_rolling, rt_tp.rolling, memory_order_relaxed);
    atomic_store_explicit(&tp_pub_bbt, bbt, memory_order_relaxed);
    atomic_store_explicit(&tp_pub_bpb, bpb, memory_order_relaxed);
    atomic_store_explicit(&tp_pub_reloc, rt_tp.relocations, memory_order_relaxed);
}

/* A cycle's channel events of each MIDI input of the table (frames ascending) */
static void read_midi(const table* t, uint32_t nframes) {
    for (int k = 0; k < t->n_midi; ++k) {
        const t_midi* mi = &t->midi[k];
        int n = 0;
        if (mi->port) {
            void* buf = jack_port_get_buffer(mi->port, nframes);
            uint32_t count = jack_midi_get_event_count(buf);
            for (uint32_t j = 0; j < count && n < ZYNMOD_MIDI_EVENTS; ++j) {
                jack_midi_event_t ev;
                if (jack_midi_event_get(&ev, buf, j) || ev.size < 2)
                    continue;
                uint8_t st = ev.buffer[0];
                if (st < 0x80 || st >= 0xF0)
                    continue;
                zm_midi_ev* e = &rt_midi_ev[k][n++];
                e->frame = ev.time < nframes ? ev.time : nframes - 1;
                e->status = st;
                e->d1 = ev.buffer[1];
                e->d2 = ev.size > 2 ? ev.buffer[2] : 0;
            }
        } else if (offline) {
            int slot = mi->slot;
            for (int j = 0; j < off_midi_n[slot] && n < ZYNMOD_MIDI_EVENTS; ++j)
                if (off_midi[slot][j].frame < nframes)
                    rt_midi_ev[k][n++] = off_midi[slot][j];
        }
        rt_midi_n[k] = n;
    }
    if (offline)
        memset(off_midi_n, 0, sizeof off_midi_n);
}

/* A source's chunk statistics for the monitor (y: its values) */
static inline void src_stats(rt_src_state* st, const double* y, uint32_t n) {
    if (!n)
        return;
    double lo = st->have ? st->win_min : INFINITY, hi = st->have ? st->win_max : -INFINITY;
    for (uint32_t i = 0; i < n; ++i) {
        lo = y[i] < lo ? y[i] : lo;
        hi = y[i] > hi ? y[i] : hi;
    }
    st->last = y[n - 1];
    st->win_min = lo;
    st->win_max = hi;
    st->have = 1;
}

/* One target over a chunk: render, write (a CV port, a ring's values), its state */
static void target_chunk(const table* t, int k, uint32_t o, uint32_t n, const double* dep, const double* base,
                         const double* base_pos, const zynmod_range* const* ranges, float* outp, double* vals) {
    const t_tgt* tg = &t->tgt[k];
    rt_tgt_state* st = &rt_tgt[tg->slot];
    double pos = base_pos[k], bv = base[k];
    render_chunk(tg, &t->bind[tg->b0], &dep[tg->b0], base[k], base_pos[k], nbuf, ranges, nvalid, n, vals, &pos, &bv);
    if (outp) {
        float* y = outp + o;
        for (uint32_t i = 0; i < n; ++i)
            y[i] = (float)vals[i];
    } else if (tg->kind == TGT_TPI && n) {
        tpi_chunk(tg, st, vals, o, n);
    }
    if (n) {
        st->value = vals[n - 1];
        st->pos = pos;
        st->base = bv;     /* the base after the "set" bindings: Python mirrors it */
        st->have = 1;
    }
}

static void process_table(const table* t, uint32_t nframes, uint64_t frame) {
    float* in[ZYNMOD_MAX_SOURCES];
    float* out[ZYNMOD_MAX_TARGETS];
    const zynmod_range* ranges[ZYNMOD_MAX_SOURCES];
    double dep[ZYNMOD_MAX_BINDINGS];
    double base[ZYNMOD_MAX_TARGETS], base_pos[ZYNMOD_MAX_TARGETS];
    double zbase[ZYNMOD_MAX_ZM][ZYNMOD_ZP_COUNT];

    for (int s = 0; s < t->n_src; ++s) {
        const t_src* ts = &t->src[s];
        if (ts->kind == SRC_CV) {
            in[s] = ts->port ? (float*)jack_port_get_buffer(ts->port, nframes) : ts->offline_buf;
            ranges[s] = &ts->r;
        } else {
            in[s] = NULL;
            ranges[s] = &zm_ranges[s];
        }
        nvalid[s] = 0;
        rt_src_state* st = &rt_src[ts->slot];
        if (st->epoch != ts->epoch) {
            memset(st, 0, sizeof *st);
            st->epoch = ts->epoch;
        }
    }
    for (int k = 0; k < t->n_tgt; ++k) {
        const t_tgt* tg = &t->tgt[k];
        if (tg->kind == TGT_CV)
            out[k] = tg->port ? (float*)jack_port_get_buffer(tg->port, nframes) : tg->offline_buf;
        else
            out[k] = NULL;
        rt_tgt_state* st = &rt_tgt[tg->slot];
        if (st->epoch != tg->epoch) {
            memset(st, 0, sizeof *st);
            st->epoch = tg->epoch;
            /* a new ring target: its records every cycle for a while (another writer's records
               still due, e.g. the modulation tick's, end within that time) */
            st->settle = (int64_t)rt_rate * ZYNMOD_TPI_SETTLE_MS / 1000;
        }
        base[k] = ad_load(&base_v[tg->slot]);
        base_pos[k] = value2pos(&tg->map, tg->range, base[k]);
    }
    for (int b = 0; b < t->n_bind; ++b)
        dep[b] = ad_load(&depth_v[t->bind[b].slot]);
    for (int z = 0; z < t->n_zm; ++z) {
        const t_zm* tz = &t->zm[z];
        zm_state* zs = &rt_zm[tz->slot];
        if (zs->epoch != tz->epoch) {
            zs->epoch = tz->epoch;
            zm_state_init(zs);
        }
        for (int p = 0; p < ZYNMOD_ZP_COUNT; ++p)
            zbase[z][p] = ad_load(&zm_par[tz->slot][p]);
    }
    if (t->n_zm) {
        transport_cycle(nframes);
        read_midi(t, nframes);
    }

    double vals[ZYNMOD_CHUNK];
    for (uint32_t o = 0; o < nframes; o += ZYNMOD_CHUNK) {
        uint32_t n = nframes - o < ZYNMOD_CHUNK ? nframes - o : ZYNMOD_CHUNK;
        /* the CV sources' normalised values */
        for (int s = 0; s < t->n_src; ++s) {
            if (t->src[s].kind != SRC_CV)
                continue;
            const float* x = in[s] + o;
            double* y = nbuf[s];
            for (uint32_t i = 0; i < n; ++i)
                y[i] = zynmod_normalise(ranges[s], x[i]);
            src_stats(&rt_src[t->src[s].slot], y, n);
        }
        /* the ZM modulators in dependency order: their parameter targets, then their outputs */
        for (int z = 0; z < t->n_zm; ++z) {
            const t_zm* tz = &t->zm[z];
            zm_params prm;
            for (int p = 0; p < ZYNMOD_ZP_COUNT; ++p) {
                prm.base[p] = zbase[z][p];
                prm.pv[p] = NULL;
                int k = tz->ptgt[p];
                if (k >= 0) {
                    target_chunk(t, k, o, n, dep, base, base_pos, ranges, NULL, pbuf[p]);
                    prm.pv[p] = pbuf[p];
                }
            }
            zm_clock ck = {frame + o, (double)rt_rate, rt_tp.beat + (double)o * rt_tp.bpf, rt_tp.bpf, rt_tp.bpb};
            const zm_midi_ev* ev = NULL;
            int n_ev = 0, e0 = 0;
            if (tz->midi >= 0) {
                /* this chunk's events, their frames relative to the chunk */
                static zm_midi_ev cev[ZYNMOD_MIDI_EVENTS];
                const zm_midi_ev* all = rt_midi_ev[tz->midi];
                int na = rt_midi_n[tz->midi];
                while (e0 < na && all[e0].frame < o)
                    ++e0;
                for (int e = e0; e < na && all[e].frame < o + n; ++e) {
                    cev[n_ev] = all[e];
                    cev[n_ev].frame -= o;
                    ++n_ev;
                }
                ev = cev;
            }
            double* outs[ZYNMOD_ZM_OUTPUTS] = {NULL, NULL, NULL, NULL};
            int fv[ZYNMOD_ZM_OUTPUTS] = {0, 0, 0, 0};
            for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q)
                if (tz->out_src[q] >= 0)
                    outs[q] = nbuf[tz->out_src[q]];
            zm_render(tz->kind, &rt_zm[tz->slot], &prm, &ck, ev, n_ev, n, outs, fv);
            for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
                int s = tz->out_src[q];
                if (s < 0)
                    continue;
                int bip = zm_bipolar(tz->kind, q, &prm);
                zm_ranges[s].vmin = bip ? -1.0 : 0.0;
                zm_ranges[s].vmax = 1.0;
                zm_ranges[s].bipolar = bip;
                nvalid[s] = fv[q];
                if (fv[q] < (int)n)
                    src_stats(&rt_src[t->src[s].slot], nbuf[s] + fv[q], n - (uint32_t)fv[q]);
            }
        }
        if (off_vals) {
            for (int s = 0; s < t->n_src; ++s)
                memcpy(off_vals + (size_t)t->src[s].slot * offline_max_frames + o, nbuf[s], n * sizeof(double));
        }
        /* the targets (ZM parameters were rendered with their modulators) */
        for (int k = 0; k < t->n_tgt; ++k) {
            if (t->tgt[k].kind == TGT_ZM)
                continue;
            target_chunk(t, k, o, n, dep, base, base_pos, ranges, out[k], vals);
        }
    }
    for (int a = 0; a < t->n_area; ++a)
        write_area(t, &t->area[a], (uint32_t)frame, nframes);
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
    if (order_out)
        memset(jack_port_get_buffer(order_out, nframes), 0, nframes * sizeof(float));
    take_pending((uint32_t)frame, nframes);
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
    /* JACK's frame time, extended to 64 bits (its low 32 bits stamp the ring records) */
    uint32_t f32 = jack_last_frame_time(client);
    if (!rt_have_frame) {
        rt_frame64 = f32;
        rt_have_frame = 1;
    } else {
        rt_frame64 += (uint32_t)(f32 - rt_last_frame32);
    }
    rt_last_frame32 = f32;
    run_cycle(nframes, rt_frame64);
    return 0;
}

/* JACK's notification thread: connections changed (the order edges are checked on the
   configuration side, zynmod_gc: no JACK calls and no locks here) */
static void on_connect(jack_port_id_t a, jack_port_id_t b, int connect, void* arg) {
    (void)a;
    (void)b;
    (void)connect;
    (void)arg;
    atomic_fetch_add_explicit(&graph_seq, 1, memory_order_release);
}

static int on_srate(jack_nframes_t rate, void* arg) {
    (void)arg;
    rt_rate = rate;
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
    memset(areas, 0, sizeof areas);
    memset(zms, 0, sizeof zms);
    memset(midis, 0, sizeof midis);
    memset(rt_area, 0, sizeof rt_area);
    memset(rt_zm, 0, sizeof rt_zm);
    memset(&rt_tp, 0, sizeof rt_tp);
    memset(off_midi_n, 0, sizeof off_midi_n);
    off_tp.state = -1;
    off_tp.bar = off_tp.beat = 1;
    off_tp.tick = 0.0;
    off_tp.bpm = 120.0;
    off_tp.bpb = 4.0;
    off_tp.tpb = 1920.0;
    rt_have_frame = 0;
    rt_frame64 = 0;
    ad_store(&tempo_bpm, 0.0);
    ad_store(&tempo_factor, 1.0);
    atomic_store(&tempo_bpb, 4);
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i) {
        atomic_store(&area_edge[i], 0);
        atomic_store(&area_records[i], 0);
        atomic_store(&area_lost[i], 0);
        atomic_store(&area_stalls[i], 0);
        atomic_store(&area_stalled[i], 0);
        atomic_store(&area_delay[i], 0);
    }
    order_out = NULL;
    order_out_name[0] = 0;
    graph_seen = atomic_load(&graph_seq) - 1;   /* check the edges at the next gc */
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
    rt_rate = jack_get_sample_rate(client);
    atomic_store(&mon_interval, rt_rate / 100);
    jack_set_process_callback(client, on_process, NULL);
    jack_set_port_connect_callback(client, on_connect, NULL);
    jack_set_sample_rate_callback(client, on_srate, NULL);
    /* the order output: zeros, connected to the jalvs' order ports (automation_in) */
    order_out = jack_port_register(client, "order_out", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
    if (order_out) {
        jack_set_property(client, jack_port_uuid(order_out), SIGNAL_TYPE_KEY, "order", "text/plain");
        snprintf(order_out_name, sizeof order_out_name, "%s", jack_port_name(order_out));
    }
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
    rt_rate = offline_rate;
    off_vals = calloc((size_t)ZYNMOD_MAX_SOURCES * offline_max_frames, sizeof(double));
    snprintf(client_name, sizeof client_name, "zynmod-offline");
    atomic_store(&mon_interval, offline_rate / 100);
    initialised = 1;
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

static void unmap_area(area_cfg* a) {
    tpi_unclaim(a->hdr, TPI_SLOT_RENDERER, a->claim_id);
    munmap(a->mem, a->size);
    memset(a, 0, sizeof *a);
}

/* zynmod_end, after the callback stopped (the configuration side is the rings' writer now): the
   ring targets the callback ran get the base and a RELEASE, as soon as their jalvs read them */
static void release_all_locked(void) {
    table* t = current;
    if (!t)
        return;
    for (int a = 0; a < t->n_area; ++a) {
        const t_area* ar = &t->area[a];
        int n = 0;
        for (int k = ar->tg0; k < ar->tg0 + ar->n_tg; ++k) {
            const t_tgt* tg = &t->tgt[k];
            const rt_tgt_state* st = &rt_tgt[tg->slot];
            if (st->epoch != tg->epoch)
                continue;
            double base = tg->n_set && st->have ? st->base : ad_load(&base_v[tg->slot]);
            rec_add(&n, 0, 0, TPI_SET, 0, tg->control, (float)base, 0);
            rec_add(&n, 0, 0, TPI_RELEASE, 0, tg->control, 0.0f, 0);
        }
        for (int i = 0; i < n; ++i)
            recbuf[i].flags = TPI_ASAP;   /* no frames: the first cycle that reads them */
        if (n)
            tpi_write(ar->view, recbuf, (uint32_t)n);
    }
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
    release_all_locked();
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i)
        if (areas[i].mem)
            unmap_area(&areas[i]);
    free(atomic_exchange(&pending, NULL));
    free_retired();
    free(current);
    current = NULL;
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i)
        free(srcs[i].offline_buf);
    for (int i = 0; i < ZYNMOD_MAX_TARGETS; ++i)
        free(tgts[i].offline_buf);
    free(off_vals);
    off_vals = NULL;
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

/* The order edges: which areas' order ports zynmod:order_out is connected to (after a JACK
   connection changed, or always with force). Areas with a forced mode take it (cfg_lock held) */
static void update_edges_locked(int force) {
    uint32_t seq = atomic_load_explicit(&graph_seq, memory_order_acquire);
    if (!force && seq == graph_seen)
        return;
    graph_seen = seq;
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i) {
        area_cfg* a = &areas[i];
        if (!a->used)
            continue;
        int edge = 0;
        if (a->order_mode >= 0)
            edge = a->order_mode;
        else if (client && order_out && a->order_port[0])
            edge = jack_port_connected_to(order_out, a->order_port) ? 1 : 0;
        atomic_store_explicit(&area_edge[i], edge, memory_order_relaxed);
    }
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
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i) {
        area_cfg* a = &areas[i];
        if (a->zombie_gen && acked(a->zombie_gen))
            unmap_area(a);
    }
    for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
        if (zms[i].zombie_gen && acked(zms[i].zombie_gen))
            memset(&zms[i], 0, sizeof zms[i]);
    for (int i = 0; i < ZYNMOD_MAX_MIDI_IN; ++i) {
        midi_cfg* m = &midis[i];
        if (m->zombie_gen && acked(m->zombie_gen)) {
            if (m->port && client)
                jack_port_unregister(client, m->port);
            memset(m, 0, sizeof *m);
        }
    }
    update_edges_locked(0);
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
            s->kind = SRC_CV;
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
    if (slot < 0 || slot >= ZYNMOD_MAX_SOURCES || !srcs[slot].used || srcs[slot].kind != SRC_CV)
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

/* ---------------------------------------------------------------------------------------------
 * Automation areas and ring targets
 * ------------------------------------------------------------------------------------------- */

static int slot_free_area(int i) {
    return !areas[i].used && !areas[i].removed && !areas[i].zombie_gen && !areas[i].mem;
}

int zynmod_area_open(int fd, const char* order_port) {
    if (fd < 0)
        return -2;
    struct stat st;
    if (fstat(fd, &st) || st.st_size <= 0)
        return -2;
    size_t size = (size_t)st.st_size;
    void* mem = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (mem == MAP_FAILED)
        return -2;
    tpi_header* hdr = tpi_check(mem, size);
    if (!hdr) {
        munmap(mem, size);
        return -4;
    }
    /* our id in the ring: the process (the host's writer in the same process claims other rings) */
    uint32_t id = (uint32_t)getpid();
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i)
            if (slot_free_area(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        /* a free ring only (tpi_claim would take one this process holds: a second writer) */
        uint32_t expected = 0;
        if (!atomic_compare_exchange_strong(&hdr->rings[TPI_SLOT_RENDERER].claimed, &expected, id))
            slot = -5;
    }
    if (slot < 0) {
        pthread_mutex_unlock(&cfg_lock);
        munmap(mem, size);
        return slot;
    }
    area_cfg* a = &areas[slot];
    a->used = 1;
    a->mem = mem;
    a->size = size;
    a->hdr = hdr;
    a->view = tpi_view(hdr, TPI_SLOT_RENDERER);
    a->claim_id = id;
    a->order_mode = -1;
    snprintf(a->order_port, sizeof a->order_port, "%s", order_port ? order_port : "");
    atomic_fetch_add(&area_epoch[slot], 1);
    atomic_store(&area_records[slot], 0);
    atomic_store(&area_lost[slot], 0);
    atomic_store(&area_stalls[slot], 0);
    atomic_store(&area_stalled[slot], 0);
    update_edges_locked(1);
    dirty = 1;
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

static void remove_target_locked(int slot);

int zynmod_area_close(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_AREAS)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (areas[slot].used) {
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
            if (tgts[i].used && tgts[i].kind == TGT_TPI && tgts[i].area == slot)
                remove_target_locked(i);
        areas[slot].used = 0;
        areas[slot].removed = 1;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_area_set_order(int slot, int mode) {
    if (slot < 0 || slot >= ZYNMOD_MAX_AREAS || mode < -1 || mode > 1)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (areas[slot].used) {
        areas[slot].order_mode = mode;
        update_edges_locked(1);
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_area_info(int slot, zynmod_area_stats* out) {
    if (slot < 0 || slot >= ZYNMOD_MAX_AREAS || !out)
        return -1;
    memset(out, 0, sizeof *out);
    pthread_mutex_lock(&cfg_lock);
    area_cfg* a = &areas[slot];
    if (!a->used) {
        pthread_mutex_unlock(&cfg_lock);
        return -1;
    }
    update_edges_locked(0);
    out->slot = slot;
    out->active = atomic_load(&area_seen[slot]) == atomic_load(&area_epoch[slot]);
    out->edge = atomic_load(&area_edge[slot]);
    out->delay = atomic_load(&area_delay[slot]);
    out->stalled = atomic_load(&area_stalled[slot]);
    out->stalls = atomic_load(&area_stalls[slot]);
    out->n_targets = atomic_load(&a->hdr->n_targets);
    out->reader_alive = atomic_load(&a->hdr->reader_alive);
    out->records = atomic_load(&area_records[slot]);
    out->lost = atomic_load(&area_lost[slot]);
    tpi_ring* r = a->view.ring;
    out->written = atomic_load(&r->write_idx);
    out->read = atomic_load(&r->read_idx);
    out->dropped = atomic_load(&r->dropped);
    out->late = atomic_load(&r->late);
    out->applied = atomic_load(&r->applied);
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

const char* zynmod_order_port(void) {
    return order_out_name[0] ? order_out_name : NULL;
}

int zynmod_target_tpi(int area, uint32_t control, const zynmod_map* map, double base, uint32_t flags) {
    if (!valid_map(map) || area < 0 || area >= ZYNMOD_MAX_AREAS)
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised && areas[area].used) {
        gc_locked();
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
            if (slot_free_tgt(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        tgt_cfg* t = &tgts[slot];
        t->used = 1;
        t->kind = TGT_TPI;
        t->map = *map;
        t->area = area;
        t->control = control;
        t->tflags = flags;
        snprintf(t->name, sizeof t->name, "area %d control %u", area, control);
        ad_store(&base_v[slot], base);
        atomic_fetch_add(&tgt_epoch[slot], 1);
        atomic_store(&mon_t[slot].active, 0);
        atomic_store(&mon_t[slot].updates, 0);
        dirty = 1;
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

static void remove_target_locked(int slot) {
    for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i)
        if (binds[i].used && binds[i].tgt == slot)
            remove_binding_locked(i);
    tgts[slot].used = 0;
    tgts[slot].removed = 1;
    dirty = 1;
}

int zynmod_target_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_TARGETS)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (tgts[slot].used) {
        remove_target_locked(slot);
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

const char* zynmod_target_port(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_TARGETS || !tgts[slot].used || tgts[slot].kind != TGT_CV)
        return NULL;
    return tgts[slot].name;
}

/* ---------------------------------------------------------------------------------------------
 * ZM modulators, MIDI inputs, the tempo
 * ------------------------------------------------------------------------------------------- */

/* The parameters' defaults: the ZM engine's controllers' (zynthian_engine_zynmod_modulators) */
static const double zm_defaults[ZYNMOD_ZP_COUNT] = {
    [ZYNMOD_ZP_RATE] = 1.0,       [ZYNMOD_ZP_SYNC] = 0.0,      [ZYNMOD_ZP_DIVISION] = 7.0, /* 1/4 */
    [ZYNMOD_ZP_POLARITY] = 0.0,   [ZYNMOD_ZP_RETRIGGER] = 0.0, [ZYNMOD_ZP_SHAPE] = 0.0,
    [ZYNMOD_ZP_PHASE] = 0.0,      [ZYNMOD_ZP_SMOOTHING] = 0.0, [ZYNMOD_ZP_SEED] = 0.0,
    [ZYNMOD_ZP_CC] = 1.0,         [ZYNMOD_ZP_CHANNEL] = 0.0,   [ZYNMOD_ZP_PITCH_LOW] = 0.0,
    [ZYNMOD_ZP_PITCH_HIGH] = 127.0};

static int slot_free_zm(int i) {
    return !zms[i].used && !zms[i].removed && !zms[i].zombie_gen;
}

int zynmod_zm_add(int kind) {
    if (kind < ZYNMOD_ZM_LFO || kind > ZYNMOD_ZM_NOTE)
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
            if (slot_free_zm(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        zms[slot].used = 1;
        zms[slot].kind = kind;
        zms[slot].midi = -1;
        for (int p = 0; p < ZYNMOD_ZP_COUNT; ++p)
            ad_store(&zm_par[slot][p], zm_defaults[p]);
        atomic_fetch_add(&zm_epoch[slot], 1);
        dirty = 1;
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_zm_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ZM)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (zms[slot].used) {
        for (int i = ZYNMOD_MAX_CV_IN; i < ZYNMOD_MAX_SOURCES; ++i) {
            if (!srcs[i].used || srcs[i].kind != SRC_ZM || srcs[i].zm != slot)
                continue;
            for (int j = 0; j < ZYNMOD_MAX_BINDINGS; ++j)
                if (binds[j].used && binds[j].src == i)
                    remove_binding_locked(j);
            srcs[i].used = 0;
            srcs[i].removed = 1;
        }
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
            if (tgts[i].used && tgts[i].kind == TGT_ZM && tgts[i].zm == slot)
                remove_target_locked(i);
        zms[slot].used = 0;
        zms[slot].removed = 1;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_zm_set_midi(int slot, int midi_in) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ZM || midi_in < -1 || midi_in >= ZYNMOD_MAX_MIDI_IN)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (zms[slot].used && (midi_in < 0 || midis[midi_in].used)) {
        if (zms[slot].midi != midi_in) {
            zms[slot].midi = midi_in;
            dirty = 1;
        }
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

void zynmod_zm_set_param(int slot, int param, double value) {
    if (slot >= 0 && slot < ZYNMOD_MAX_ZM && param >= 0 && param < ZYNMOD_ZP_COUNT)
        ad_store(&zm_par[slot][param], value);
}

double zynmod_zm_get_param(int slot, int param) {
    if (slot >= 0 && slot < ZYNMOD_MAX_ZM && param >= 0 && param < ZYNMOD_ZP_COUNT)
        return ad_load(&zm_par[slot][param]);
    return NAN;
}

int zynmod_source_zm(int zm, int output) {
    if (zm < 0 || zm >= ZYNMOD_MAX_ZM || output < 0 || output >= ZYNMOD_ZM_OUTPUTS)
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised && zms[zm].used && output < zm_outputs(zms[zm].kind)) {
        gc_locked();
        for (int i = ZYNMOD_MAX_CV_IN; i < ZYNMOD_MAX_SOURCES; ++i)
            if (slot_free_src(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        src_cfg* s = &srcs[slot];
        s->used = 1;
        s->kind = SRC_ZM;
        s->zm = zm;
        s->output = output;
        s->range.vmin = -1.0;
        s->range.vmax = 1.0;
        s->range.bipolar = 1;
        snprintf(s->name, sizeof s->name, "zm %d:%d", zm, output);
        atomic_fetch_add(&src_epoch[slot], 1);
        atomic_store(&mon_s[slot].active, 0);
        atomic_store(&mon_s[slot].updates, 0);
        dirty = 1;
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_target_zm(int zm, int param, const zynmod_map* map, double base) {
    if (!valid_map(map) || zm < 0 || zm >= ZYNMOD_MAX_ZM || param < 0 || param >= ZYNMOD_ZP_COUNT)
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised && zms[zm].used) {
        gc_locked();
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS && slot < 0; ++i)
            if (tgts[i].used && tgts[i].kind == TGT_ZM && tgts[i].zm == zm && tgts[i].param == param)
                slot = -3;  /* one target per parameter */
        if (slot == -1)
            for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
                if (slot_free_tgt(i)) {
                    slot = i;
                    break;
                }
    }
    if (slot >= 0) {
        tgt_cfg* t = &tgts[slot];
        t->used = 1;
        t->kind = TGT_ZM;
        t->map = *map;
        t->zm = zm;
        t->param = param;
        snprintf(t->name, sizeof t->name, "zm %d param %d", zm, param);
        ad_store(&base_v[slot], base);
        atomic_fetch_add(&tgt_epoch[slot], 1);
        atomic_store(&mon_t[slot].active, 0);
        atomic_store(&mon_t[slot].updates, 0);
        dirty = 1;
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

static int slot_free_midi(int i) {
    return !midis[i].used && !midis[i].removed && !midis[i].zombie_gen;
}

int zynmod_midi_in(void) {
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_MIDI_IN; ++i)
            if (slot_free_midi(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        midi_cfg* m = &midis[slot];
        char short_name[32];
        snprintf(short_name, sizeof short_name, "midi_in_%d", slot);
        if (client) {
            m->port = jack_port_register(client, short_name, JACK_DEFAULT_MIDI_TYPE, JackPortIsInput, 0);
            if (!m->port)
                slot = -3;
            else
                snprintf(m->name, sizeof m->name, "%s", jack_port_name(m->port));
        } else {
            snprintf(m->name, sizeof m->name, "%s:%s", client_name, short_name);
        }
        if (slot >= 0) {
            m->used = 1;
            dirty = 1;
        }
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_midi_in_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_MIDI_IN)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (midis[slot].used) {
        for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
            if (zms[i].used && zms[i].midi == slot)
                zms[i].midi = -1;
        midis[slot].used = 0;
        midis[slot].removed = 1;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

const char* zynmod_midi_in_port(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_MIDI_IN || !midis[slot].used)
        return NULL;
    return midis[slot].name;
}

void zynmod_set_tempo(double bpm, double factor, int beats_per_bar) {
    ad_store(&tempo_bpm, bpm > 0.0 ? bpm : 0.0);
    ad_store(&tempo_factor, factor > 0.0 ? factor : 1.0);
    atomic_store(&tempo_bpb, beats_per_bar > 0 ? beats_per_bar : 4);
}

int zynmod_transport_info(zynmod_transport* out) {
    if (!out)
        return -1;
    memset(out, 0, sizeof *out);
    out->rolling = atomic_load(&tp_pub_rolling);
    out->bbt = atomic_load(&tp_pub_bbt);
    out->beats = mon_load(&tp_pub_beat);
    out->bpm = mon_load(&tp_pub_bpm);
    out->beats_per_bar = atomic_load(&tp_pub_bpb);
    out->relocations = atomic_load(&tp_pub_reloc);
    out->last_error = mon_load(&tp_pub_err);
    return 0;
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

/* Bindings of a target, "set" first, then "modulate", each by rank (insertion sort: few).
   src_index: the sources in the table (-1: not); zpos: the ZM modulators' positions in the
   dependency order: a ZM parameter takes ZM sources of modulators before its own only (a cycle,
   which Python refuses, leaves the binding out) */
static int collect_bindings(int tgt, int mode, int* out, const int* src_index, const int* zpos) {
    int n = 0;
    for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i) {
        bind_cfg* b = &binds[i];
        if (!b->used || b->tgt != tgt || b->mode != mode || !srcs[b->src].used || src_index[b->src] < 0)
            continue;
        if (tgts[tgt].kind == TGT_ZM && srcs[b->src].kind == SRC_ZM &&
            zpos[srcs[b->src].zm] >= zpos[tgts[tgt].zm])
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
    /* The ZM modulators in dependency order (Kahn): a modulator after those whose outputs its
       parameters' bindings read; ties by slot. A cycle (refused by Python) is appended by slot and
       its bindings against the order are left out (collect_bindings) */
    int zpos[ZYNMOD_MAX_ZM], zorder[ZYNMOD_MAX_ZM], n_z = 0;
    {
        int indeg[ZYNMOD_MAX_ZM] = {0};
        uint8_t dep_on[ZYNMOD_MAX_ZM][ZYNMOD_MAX_ZM];   /* dep_on[a][b]: a reads b */
        memset(dep_on, 0, sizeof dep_on);
        for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
            zpos[i] = ZYNMOD_MAX_ZM;
        for (int i = 0; i < ZYNMOD_MAX_BINDINGS; ++i) {
            bind_cfg* b = &binds[i];
            if (!b->used || !srcs[b->src].used || !tgts[b->tgt].used || srcs[b->src].kind != SRC_ZM ||
                tgts[b->tgt].kind != TGT_ZM)
                continue;
            int from = srcs[b->src].zm, to = tgts[b->tgt].zm;
            if (from != to && zms[from].used && zms[to].used && !dep_on[to][from]) {
                dep_on[to][from] = 1;
                indeg[to]++;
            }
        }
        int done[ZYNMOD_MAX_ZM] = {0};
        for (int progress = 1; progress;) {
            progress = 0;
            for (int i = 0; i < ZYNMOD_MAX_ZM; ++i) {
                if (!zms[i].used || done[i] || indeg[i])
                    continue;
                done[i] = 1;
                zpos[i] = n_z;
                zorder[n_z++] = i;
                for (int j = 0; j < ZYNMOD_MAX_ZM; ++j)
                    if (dep_on[j][i])
                        indeg[j]--;
                progress = 1;
                break;  /* the lowest slot first again */
            }
        }
        for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
            if (zms[i].used && !done[i]) {
                zpos[i] = n_z;
                zorder[n_z++] = i;
            }
    }
    int midi_index[ZYNMOD_MAX_MIDI_IN];
    for (int i = 0; i < ZYNMOD_MAX_MIDI_IN; ++i) {
        midi_index[i] = -1;
        if (!midis[i].used)
            continue;
        t->midi[t->n_midi].slot = i;
        t->midi[t->n_midi].port = midis[i].port;
        midi_index[i] = t->n_midi++;
    }
    for (int z = 0; z < n_z; ++z) {
        int i = zorder[z];
        t_zm* tz = &t->zm[t->n_zm++];
        tz->slot = i;
        tz->epoch = atomic_load(&zm_epoch[i]);
        tz->kind = zms[i].kind;
        tz->midi = zms[i].midi >= 0 ? midi_index[zms[i].midi] : -1;
        for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q)
            tz->out_src[q] = -1;
        for (int p = 0; p < ZYNMOD_ZP_COUNT; ++p)
            tz->ptgt[p] = -1;
    }
    int src_index[ZYNMOD_MAX_SOURCES];
    for (int i = 0; i < ZYNMOD_MAX_SOURCES; ++i) {
        src_index[i] = -1;
        if (!srcs[i].used)
            continue;
        if (srcs[i].kind == SRC_ZM && (!zms[srcs[i].zm].used || zpos[srcs[i].zm] >= n_z))
            continue;
        t_src* s = &t->src[t->n_src];
        s->slot = i;
        s->epoch = atomic_load(&src_epoch[i]);
        s->r = srcs[i].range;
        s->port = srcs[i].port;
        s->offline_buf = srcs[i].offline_buf;
        s->kind = srcs[i].kind;
        s->zm = -1;
        s->output = 0;
        if (s->kind == SRC_ZM) {
            s->zm = (int16_t)zpos[srcs[i].zm];
            s->output = (int16_t)srcs[i].output;
            t->zm[s->zm].out_src[s->output] = (int16_t)t->n_src;
        }
        src_index[i] = t->n_src++;
    }
    int idx[ZYNMOD_MAX_BINDINGS];
    /* the targets: the CV ones, then each area's ring targets (contiguous per area), then the ZM
       parameters (by their modulators' order) */
    int order[ZYNMOD_MAX_TARGETS], n_order = 0;
    for (int i = 0; i < ZYNMOD_MAX_CV_OUT; ++i)
        if (tgts[i].used && tgts[i].kind == TGT_CV)
            order[n_order++] = i;
    for (int a = 0; a < ZYNMOD_MAX_AREAS; ++a) {
        if (!areas[a].used)
            continue;
        t_area* ta = &t->area[t->n_area];
        ta->slot = a;
        ta->epoch = atomic_load(&area_epoch[a]);
        ta->hdr = areas[a].hdr;
        ta->view = areas[a].view;
        ta->tg0 = n_order;
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
            if (tgts[i].used && tgts[i].kind == TGT_TPI && tgts[i].area == a)
                order[n_order++] = i;
        ta->n_tg = n_order - ta->tg0;
        if (ta->n_tg)
            t->n_area++;
    }
    for (int z = 0; z < n_z; ++z)
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
            if (tgts[i].used && tgts[i].kind == TGT_ZM && tgts[i].zm == zorder[z])
                order[n_order++] = i;
    for (int oi = 0; oi < n_order; ++oi) {
        int i = order[oi];
        t_tgt* tg = &t->tgt[t->n_tgt++];
        tg->slot = i;
        tg->epoch = atomic_load(&tgt_epoch[i]);
        tg->map = tgts[i].map;
        tg->range = tg->map.vmax - tg->map.vmin;
        tg->port = tgts[i].port;
        tg->offline_buf = tgts[i].offline_buf;
        tg->kind = tgts[i].kind;
        tg->control = tgts[i].control;
        tg->tflags = tgts[i].tflags;
        if (tg->kind == TGT_ZM && zpos[tgts[i].zm] < n_z)
            t->zm[zpos[tgts[i].zm]].ptgt[tgts[i].param] = (int16_t)(t->n_tgt - 1);
        tg->b0 = t->n_bind;
        tg->lim_lo = 0.0;
        tg->lim_hi = 1.0;
        for (int mode = ZYNMOD_MODE_SET; mode >= ZYNMOD_MODE_MODULATE; --mode) {
            int n = collect_bindings(i, mode, idx, src_index, zpos);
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
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i)
        if (areas[i].removed) {
            areas[i].removed = 0;
            areas[i].zombie_gen = t->gen;
        }
    for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
        if (zms[i].removed) {
            zms[i].removed = 0;
            zms[i].zombie_gen = t->gen;
        }
    for (int i = 0; i < ZYNMOD_MAX_MIDI_IN; ++i)
        if (midis[i].removed) {
            midis[i].removed = 0;
            midis[i].zombie_gen = t->gen;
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
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i)
        out->n_areas += areas[i].used;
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

int zynmod_offline_midi(int slot, uint32_t frame, const uint8_t* data, uint32_t size) {
    if (!offline || slot < 0 || slot >= ZYNMOD_MAX_MIDI_IN || !data || size < 2 ||
        off_midi_n[slot] >= ZYNMOD_MIDI_EVENTS)
        return -1;
    zm_midi_ev* e = &off_midi[slot][off_midi_n[slot]++];
    e->frame = frame;
    e->status = data[0];
    e->d1 = data[1];
    e->d2 = size > 2 ? data[2] : 0;
    return 0;
}

int zynmod_offline_transport(int state, int32_t bar, int32_t beat, double tick, double bpm, double beats_per_bar,
                             double ticks_per_beat) {
    if (!offline)
        return -1;
    off_tp.state = state < 0 ? -1 : (state > 2 ? 2 : state);
    off_tp.bar = bar;
    off_tp.beat = beat;
    off_tp.tick = tick;
    off_tp.bpm = bpm;
    off_tp.bpb = beats_per_bar;
    off_tp.tpb = ticks_per_beat;
    return 0;
}

int zynmod_offline_source_values(int slot, double* out, int n) {
    if (!offline || !off_vals || !out || slot < 0 || slot >= ZYNMOD_MAX_SOURCES)
        return -1;
    if (n > (int)offline_max_frames)
        n = (int)offline_max_frames;
    memcpy(out, off_vals + (size_t)slot * offline_max_frames, (size_t)n * sizeof(double));
    return n;
}

void zynmod_set_rt_probe(zynmod_rt_probe_fn fn) {
    atomic_store_explicit(&rt_probe, fn, memory_order_release);
}
