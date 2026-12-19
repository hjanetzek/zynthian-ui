/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the ZM modulators rendered natively (see zynmod_zm.h)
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

#include "zynmod_zm.h"

#include <math.h>
#include <string.h>

/* ---------------------------------------------------------------------------------------------
 * The hash, shapes, divisions (zynmod_modulators.py)
 * ------------------------------------------------------------------------------------------- */

uint64_t zynmod_splitmix64(uint64_t x) {
    uint64_t z = x + 0x9E3779B97F4A7C15ull;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
    return z ^ (z >> 31);
}

double zynmod_hash_unit(uint64_t seed, int64_t n) {
    uint64_t h = zynmod_splitmix64(zynmod_splitmix64(seed) ^ (uint64_t)n);
    return (double)(h >> 11) * (1.0 / 9007199254740992.0);   /* 2^-53 */
}

uint32_t zynmod_voice_seed(uint32_t seed, int voice) {
    if (voice == 0)
        return seed;
    return (uint32_t)(zynmod_splitmix64((uint64_t)seed + (uint64_t)voice) & 0xFFFFFFFFull);
}

double zynmod_shape(int shape, double x) {
    switch (shape) {
    case 0: /* sine */
        return sin(2 * ZM_PI * x);
    case 1: /* triangle */
        return 1.0 - 4.0 * fabs(x - 0.5);
    case 2: /* saw */
        return 1.0 - 2.0 * x;
    case 3: /* ramp */
        return 2.0 * x - 1.0;
    case 4: /* square */
        return x < 0.5 ? 1.0 : -1.0;
    default:
        return 0.0;
    }
}

/* DIVISIONS: (beats, bars) of a cycle */
static const double div_beats[ZM_N_DIVISIONS] = {0, 0, 0, 0, 2.0, 1.5, 4.0 / 3.0, 1.0,
                                                 0.75, 2.0 / 3.0, 0.5, 0.375, 1.0 / 3.0, 0.25, 1.0 / 6.0, 0.125};
static const int div_bars[ZM_N_DIVISIONS] = {8, 4, 2, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};

double zm_division_beats(int division, int beats_per_bar) {
    int i = division < 0 ? 0 : (division > ZM_N_DIVISIONS - 1 ? ZM_N_DIVISIONS - 1 : division);
    if (div_bars[i])
        return (double)(div_bars[i] * (beats_per_bar > 1 ? beats_per_bar : 1));
    return div_beats[i];
}

/* Python's x % m for m > 0 (the result has m's sign) */
static inline double pymod(double x, double m) {
    double r = fmod(x, m);
    if (r != 0.0 && r < 0.0)
        r += m;
    return r;
}

/* Python's int() of a float */
static inline int pyint(double v) {
    if (!(v == v))
        return 0;
    if (v > 2147483647.0)
        return 2147483647;
    if (v < -2147483648.0)
        return (-2147483647 - 1);
    return (int)v;
}

/* ---------------------------------------------------------------------------------------------
 * State
 * ------------------------------------------------------------------------------------------- */

void zm_state_init(zm_state* st) {
    uint32_t epoch = st->epoch;
    memset(st, 0, sizeof *st);
    st->epoch = epoch;
    zm_alloc_init(&st->alloc, ZM_ALLOC_MONO);
    for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v)
        st->nv[v].note = -1;
}

int zm_outputs(int kind) {
    return kind == ZYNMOD_ZM_NOTE ? 4 : 1;
}

static inline double par(const zm_params* p, int k, uint32_t i) {
    return p->pv[k] ? p->pv[k][i] : p->base[k];
}

int zm_bipolar(int kind, int output, const zm_params* p) {
    (void)output;
    if (kind == ZYNMOD_ZM_LFO || kind == ZYNMOD_ZM_RANDOM)
        return pyint(par(p, ZYNMOD_ZP_POLARITY, 0)) == 0;
    return 0;
}

/* VoicePosition.cycles: the position at t, re-anchored when the rate changed (no jump) */
static inline double pos_cycles(zm_pos* vp, double t, double cps) {
    double c = vp->c0 + (t - vp->t0) * vp->cps0;
    if (cps != vp->cps0) {
        vp->t0 = t;
        vp->c0 = c;
        vp->cps0 = cps;
    }
    return c;
}

/* A clocked modulator's settings at a sample */
typedef struct {
    double cps;                 /* free: cycles per second */
    int sync;
    double div;                 /* synced: beats per cycle */
} zm_clockset;

static inline void clockset(zm_clockset* cs, const zm_params* p, uint32_t i, int bpb) {
    double rate = par(p, ZYNMOD_ZP_RATE, i);
    rate = rate > ZM_RATE_MIN ? rate : ZM_RATE_MIN;     /* max(RATE_MIN, value) */
    cs->cps = rate > 0.0 ? rate : 0.0;                  /* Clock.cycles_per_second, free */
    cs->sync = par(p, ZYNMOD_ZP_SYNC, i) != 0.0;
    cs->div = zm_division_beats(pyint(par(p, ZYNMOD_ZP_DIVISION, i)), bpb);
}

/* The voice's position at a sample: free (anchored, as Python) or synced (the transport's beat B
   from the voice's offset: aligned, two modulators at a division in phase). sync => free goes on
   from the last position (no jump); free => sync aligns to the transport */
static inline double position(zm_pos* vp, const zm_clockset* cs, double t, double B) {
    double c;
    if (cs->sync) {
        vp->synced = 1;
        c = cs->div > 0.0 ? (B - vp->b_off) / cs->div : vp->c;
    } else {
        if (vp->synced) {
            vp->t0 = t;
            vp->c0 = vp->c;
            vp->cps0 = cs->cps;
            vp->synced = 0;
        }
        c = pos_cycles(vp, t, cs->cps);
    }
    vp->c = c;
    return c;
}

/* LFOModel.restart: the cycle starts over at the note */
static void lfo_restart(zm_pos* vp, const zm_clockset* cs, double t, double B) {
    if (cs->sync) {
        vp->b_off = B;
    } else {
        vp->t0 = t;
        vp->c0 = 0.0;
    }
}

/* RandomModel.restart: the next value at once (the sequence goes on) */
static void random_restart(zm_pos* vp, const zm_clockset* cs, double t, double B) {
    if (cs->sync) {
        if (cs->div > 0.0) {
            double c = (B - vp->b_off) / cs->div;
            vp->b_off = B - (floor(c) + 1.0) * cs->div;
        }
    } else {
        double c = pos_cycles(vp, t, cs->cps);
        vp->t0 = t;
        vp->c0 = floor(c) + 1.0;
    }
}

/* ---------------------------------------------------------------------------------------------
 * MIDI: through the allocator to the voices
 * ------------------------------------------------------------------------------------------- */

/* A note event's voice events (note on, off, all notes off); pressure is applied directly.
   Returns the number of voice events in out */
static int note_input(zm_state* st, const zm_midi_ev* e, zm_voice_event* out, int is_note_model) {
    uint8_t type = e->status & 0xF0;
    uint8_t d1 = e->d1 & 0x7F, d2 = e->d2 & 0x7F;
    if (type == 0x90 && d2 > 0)
        return zm_alloc_note_on(&st->alloc, d1, d2, out);
    if (type == 0x80 || type == 0x90)
        return zm_alloc_note_off(&st->alloc, d1, out);
    if (type == 0xB0 && (d1 == 120 || d1 == 123))
        return zm_alloc_all_off(&st->alloc, out);
    if (!is_note_model)
        return 0;
    if (type == 0xD0) {
        /* channel pressure: every voice */
        for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v)
            st->nv[v].pressure = d1;
    } else if (type == 0xA0) {
        int v = zm_alloc_voice_of(&st->alloc, d1);
        if (v >= 0 && v < ZYNMOD_ZM_MAX_VOICES)
            st->nv[v].pressure = d2;
    }
    return 0;
}

/* NoteModel.voice_event */
static void note_voice_event(zm_state* st, const zm_voice_event* ev) {
    if (ev->voice >= zm_alloc_voice_count(&st->alloc) || ev->voice >= ZYNMOD_ZM_MAX_VOICES)
        return;
    zm_note_voice* v = &st->nv[ev->voice];
    if (ev->kind == ZM_VEV_ON) {
        if (!ev->legato)
            v->pressure = 0;
        v->gate = 1;
        v->note = ev->note;
        v->velocity = ev->velocity;
    } else if (ev->kind == ZM_VEV_OFF) {
        v->gate = 0;
    }
}

/* NoteModel.pitch_value */
static inline double pitch_value(int note, int lo, int hi) {
    if (hi == lo)
        return note >= hi ? 1.0 : 0.0;
    double v = (double)(note - lo) / (double)(hi - lo);
    return v < 0.0 ? 0.0 : (v > 1.0 ? 1.0 : v);
}

/* ---------------------------------------------------------------------------------------------
 * Rendering a chunk
 * ------------------------------------------------------------------------------------------- */

/* A clocked modulator's parameters at a sample (from the parameters as the ZM engine converts them) */
typedef struct {
    zm_clockset cs;
    int retrigger;
    double phase;               /* LFO: 0..1 */
    int shape;                  /* LFO */
    uint32_t seed;              /* voice 0's */
    double smoothing;           /* Random: 0..1 */
    int unipolar;
} zm_cset;

static inline void cset_eval(zm_cset* s, const zm_params* p, uint32_t i, int bpb) {
    clockset(&s->cs, p, i, bpb);
    s->retrigger = par(p, ZYNMOD_ZP_RETRIGGER, i) != 0.0;
    s->phase = pymod(par(p, ZYNMOD_ZP_PHASE, i), 360.0) / 360.0;
    int shape = pyint(par(p, ZYNMOD_ZP_SHAPE, i));
    s->shape = shape < 0 ? 0 : (shape >= ZM_N_SHAPES ? ZM_N_SHAPES - 1 : shape);
    s->seed = zynmod_voice_seed((uint32_t)pyint(par(p, ZYNMOD_ZP_SEED, i)), 0);
    double sm = par(p, ZYNMOD_ZP_SMOOTHING, i);
    s->smoothing = sm < 0.0 ? 0.0 : (sm > 1.0 ? 1.0 : sm);
    s->unipolar = pyint(par(p, ZYNMOD_ZP_POLARITY, i)) != 0;
}

static const int clocked_params[] = {ZYNMOD_ZP_RATE, ZYNMOD_ZP_SYNC, ZYNMOD_ZP_DIVISION, ZYNMOD_ZP_RETRIGGER,
                                     ZYNMOD_ZP_PHASE, ZYNMOD_ZP_SHAPE, ZYNMOD_ZP_SEED, ZYNMOD_ZP_SMOOTHING,
                                     ZYNMOD_ZP_POLARITY};

/* Python's x % 1.0: the fraction x - floor(x) (exact in binary floating point: the same value) */
static inline double frac1(double x) {
    return x - floor(x);
}

static void render_clocked(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev,
                           int n_ev, uint32_t n, double* out) {
    zm_pos* vp = &st->pos[0];
    zm_voice_event vev[ZM_ALLOC_MAX_EVENTS];
    int e = 0;
    /* the parameters once per chunk, per sample only while one of them is a target (a cascade) */
    int dynamic = 0;
    for (unsigned k = 0; k < sizeof clocked_params / sizeof clocked_params[0]; ++k)
        dynamic |= p->pv[clocked_params[k]] != NULL;
    zm_cset s;
    cset_eval(&s, p, 0, ck->bpb);
    /* the hash of the last cycle numbers (the same value while the cycle and the seed are) */
    int64_t h_n = INT64_MIN, h0_n = INT64_MIN;
    uint32_t h_seed = 0, h0_seed = 0;
    double h_v = 0.0, h0_v = 0.0;
#define HASH(SEED, N, CN, CSEED, CV)                                                                                   \
    ((CN) == (N) && (CSEED) == (SEED) ? (CV) : ((CN) = (N), (CSEED) = (SEED), (CV) = zynmod_hash_unit((SEED), (N))))
    for (uint32_t i = 0; i < n; ++i) {
        double t = (double)(ck->frame + i) / ck->rate;
        double B = ck->beat0 + (double)i * ck->bpf;
        if (dynamic && i)
            cset_eval(&s, p, i, ck->bpb);
        for (; e < n_ev && ev[e].frame <= i; ++e) {
            /* notes only while retrigger is on (notes_wanted) */
            if (!s.retrigger)
                continue;
            int k = note_input(st, &ev[e], vev, 0);
            for (int j = 0; j < k; ++j) {
                if (vev[j].kind != ZM_VEV_ON || vev[j].legato || vev[j].voice != 0)
                    continue;
                if (kind == ZYNMOD_ZM_LFO)
                    lfo_restart(vp, &s.cs, t, B);
                else
                    random_restart(vp, &s.cs, t, B);
            }
        }
        double c = position(vp, &s.cs, t, B);
        double v;
        if (kind == ZYNMOD_ZM_LFO) {
            double x = c + s.phase;
            if (s.shape == ZM_N_SHAPES - 1) {
                int64_t nn = (int64_t)floor(x);
                v = HASH(s.seed, nn, h_n, h_seed, h_v) * 2.0 - 1.0;
            }
            else
                v = zynmod_shape(s.shape, frac1(x));
        } else {
            double nf = floor(c);
            int64_t nn = (int64_t)nf;
            v = HASH(s.seed, nn, h_n, h_seed, h_v) * 2.0 - 1.0;
            if (s.smoothing > 0.0) {
                double f = c - nf;
                if (f < s.smoothing) {
                    double v0 = HASH(s.seed, nn - 1, h0_n, h0_seed, h0_v) * 2.0 - 1.0;
                    double k = f / s.smoothing;
                    k = k * k * (3.0 - 2.0 * k);
                    v = v0 + (v - v0) * k;
                }
            }
        }
        if (s.unipolar)
            v = (v + 1.0) * 0.5;
        if (out)
            out[i] = v;
    }
#undef HASH
}

static void render_cc(zm_state* st, const zm_params* p, const zm_midi_ev* ev, int n_ev, uint32_t n, double* out,
                      int* first_valid) {
    int e = 0;
    int fv = st->cc_have ? 0 : (int)n;
    for (uint32_t i = 0; i < n; ++i) {
        for (; e < n_ev && ev[e].frame <= i; ++e) {
            if ((ev[e].status & 0xF0) != 0xB0)
                continue;
            int chan = pyint(par(p, ZYNMOD_ZP_CHANNEL, i));
            if ((ev[e].d1 & 0x7F) != pyint(par(p, ZYNMOD_ZP_CC, i)) ||
                (chan != 0 && (ev[e].status & 0x0F) != chan - 1))
                continue;
            st->cc_last = (double)(ev[e].d2 & 0x7F) / 127.0;
            if (!st->cc_have) {
                st->cc_have = 1;
                fv = (int)i;
            }
        }
        if (out)
            out[i] = st->cc_have ? st->cc_last : 0.0;
    }
    first_valid[0] = fv;
}

static void render_note(zm_state* st, const zm_params* p, const zm_midi_ev* ev, int n_ev, uint32_t n,
                        double* const* out, int* first_valid) {
    zm_voice_event vev[ZM_ALLOC_MAX_EVENTS];
    zm_note_voice* v = &st->nv[0];
    int e = 0;
    int fv = v->note >= 0 ? 0 : (int)n;
    for (uint32_t i = 0; i < n; ++i) {
        for (; e < n_ev && ev[e].frame <= i; ++e) {
            int k = note_input(st, &ev[e], vev, 1);
            for (int j = 0; j < k; ++j)
                note_voice_event(st, &vev[j]);
        }
        if (v->note >= 0 && fv == (int)n)
            fv = (int)i;
        if (out[ZYNMOD_ZO_GATE])
            out[ZYNMOD_ZO_GATE][i] = v->gate ? 1.0 : 0.0;
        if (out[ZYNMOD_ZO_VELOCITY])
            out[ZYNMOD_ZO_VELOCITY][i] = v->note >= 0 ? v->velocity / 127.0 : 0.0;
        if (out[ZYNMOD_ZO_PITCH])
            out[ZYNMOD_ZO_PITCH][i] =
                v->note >= 0 ? pitch_value(v->note, pyint(par(p, ZYNMOD_ZP_PITCH_LOW, i)),
                                           pyint(par(p, ZYNMOD_ZP_PITCH_HIGH, i)))
                             : 0.0;
        if (out[ZYNMOD_ZO_AFTERTOUCH])
            out[ZYNMOD_ZO_AFTERTOUCH][i] = v->pressure / 127.0;
    }
    first_valid[ZYNMOD_ZO_GATE] = 0;
    first_valid[ZYNMOD_ZO_VELOCITY] = fv;
    first_valid[ZYNMOD_ZO_PITCH] = fv;
    first_valid[ZYNMOD_ZO_AFTERTOUCH] = 0;
}

void zm_render(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
               uint32_t n, double* const* out, int* first_valid) {
    switch (kind) {
    case ZYNMOD_ZM_LFO:
    case ZYNMOD_ZM_RANDOM:
        first_valid[0] = 0;
        render_clocked(kind, st, p, ck, ev, n_ev, n, out[0]);
        break;
    case ZYNMOD_ZM_CC:
        render_cc(st, p, ev, n_ev, n, out[0], first_valid);
        break;
    case ZYNMOD_ZM_NOTE:
        render_note(st, p, ev, n_ev, n, out, first_valid);
        break;
    default:
        for (int o = 0; o < ZYNMOD_ZM_OUTPUTS; ++o) {
            first_valid[o] = (int)n;
            if (out[o])
                memset(out[o], 0, n * sizeof(double));
        }
        break;
    }
}
