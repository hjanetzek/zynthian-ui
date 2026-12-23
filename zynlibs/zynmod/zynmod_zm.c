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
    /* (a mono chain: one key one note, as MIDI 1.0 reads it; the Q4 chain option is the expander's) */
    zm_alloc_init(&st->alloc, ZM_ALLOC_MONO, ZM_ALLOC_RETRIGGER);
    for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v) {
        st->nv[v].note = -1;
        st->nv[v].rvel = -1;
        st->nv[v].xin[ZM_XD_TIMBRE] = ZM_TIMBRE_REST;
        st->nv[v].xin[ZM_XD_MASTER + ZM_XD_TIMBRE] = ZM_TIMBRE_REST;
        st->lane[v].hold_beat = NAN;
    }
}

int zm_outputs(int kind) {
    return kind == ZYNMOD_ZM_NOTE ? 11 : (kind == ZYNMOD_ZM_LANES ? ZYNLANES_LANES : 1);
}

static inline double par(const zm_params* p, int k, uint32_t i) {
    return p->pv[k] ? p->pv[k][i] : p->base[k];
}

int zm_bipolar(int kind, int output, const zm_params* p) {
    if (kind == ZYNMOD_ZM_LFO || kind == ZYNMOD_ZM_RANDOM || kind == ZYNMOD_ZM_ENV || kind == ZYNMOD_ZM_SLEW)
        return pyint(par(p, ZYNMOD_ZP_POLARITY, 0)) == 0;
    if (kind == ZYNMOD_ZM_NOTE) {
        /* NoteModel.is_bipolar: key tracking always, the random output by its polarity */
        if (output == ZYNMOD_ZO_KEYTRACK || output == ZYNMOD_ZO_BEND)
            return 1;
        if (output == ZYNMOD_ZO_RANDOM)
            return pyint(par(p, ZYNMOD_ZP_POLARITY, 0)) == 0;
    }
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

static inline double clamp01(double v) {
    return v < 0.0 ? 0.0 : (v > 1.0 ? 1.0 : v);
}

static inline double clamp11(double v) {
    return v < -1.0 ? -1.0 : (v > 1.0 ? 1.0 : v);
}

/* A note event's voice events (note on, off, all notes off); pressure is applied directly.
   Returns the number of voice events in out */
static int note_input(zm_state* st, const zm_midi_ev* e, zm_voice_event* out, int is_note_model) {
    uint8_t type = e->status & 0xF0;
    uint8_t d1 = e->d1 & 0x7F, d2 = e->d2 & 0x7F;
    if (type == 0x90 && d2 > 0)
        return zm_alloc_note_on_id(&st->alloc, e->status & 0x0F, d1, d2, e->id, out);
    if (type == 0x80 || type == 0x90)
        return zm_alloc_note_off_id(&st->alloc, e->status & 0x0F, d1, type == 0x80 ? d2 : ZM_RELEASE_VEL, e->id, out);
    if (type == 0xB0 && (d1 == 120 || d1 == 123))
        return zm_alloc_all_off(&st->alloc, out);
    if (!is_note_model)
        return 0;
    if (type == 0xD0) {
        /* channel pressure: every voice (aftertouch and the pressure output) */
        for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v) {
            st->nv[v].pressure = d1;
            st->nv[v].xin[ZM_XD_PRESSURE] = d1 / 127.0;
        }
    } else if (type == 0xE0) {
        /* the channel's bend (+-1: its bend range) */
        double b = ((double)(d1 | (d2 << 7)) - 8192.0) / 8192.0;
        for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v)
            st->nv[v].xin[ZM_XD_BEND] = b;
    } else if (type == 0xB0 && d1 == 74) {
        for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v)
            st->nv[v].xin[ZM_XD_TIMBRE] = d2 / 127.0;
    } else if (type == 0xB0 && d1 == 121) {
        /* reset all controllers: bend, pressure, timbre at rest */
        for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v) {
            st->nv[v].xin[ZM_XD_BEND] = 0.0;
            st->nv[v].xin[ZM_XD_PRESSURE] = 0.0;
            st->nv[v].xin[ZM_XD_TIMBRE] = ZM_TIMBRE_REST;
        }
    } else if (type == 0xA0) {
        int v = zm_alloc_voice_of_key(&st->alloc, e->status & 0x0F, d1);
        if (v >= 0 && v < ZYNMOD_ZM_MAX_VOICES)
            st->nv[v].pressure = d2;
    }
    return 0;
}

/* NoteModel.voice_event: on: the gate, the note, its velocity, its time, a new note count (age and
   random restart; a legato note keeps the pressure); off: the gate closes, the release velocity
   (not a steal's); keyup (the pedal holds the gate): the release velocity; pressure (poly) */
static void note_apply(zm_note_voice* v, const zm_voice_event* x, double t) {
    if (x->kind == ZM_VEV_ON) {
        if (!x->legato)
            v->pressure = 0;
        v->gate = 1;
        v->note = x->note;
        v->velocity = x->velocity;
        v->t_on = t;
        v->count++;
    } else if (x->kind == ZM_VEV_OFF) {
        v->gate = 0;
        if (!x->steal)
            v->rvel = x->rvel;
    } else if (x->kind == ZM_VEV_KEYUP) {
        v->rvel = x->rvel;
    } else if (x->kind == ZM_VEV_PRESSURE) {
        v->pressure = x->value > 127 ? 127 : x->value;
    } else if (x->kind == ZM_VEV_EXPR) {
        if (x->dim < 2 * ZM_XD_MASTER)
            v->xin[x->dim] = x->x;
    }
}

/* NoteModel.pitch_value */
static inline double pitch_value(int note, int lo, int hi) {
    if (hi == lo)
        return note >= hi ? 1.0 : 0.0;
    double v = (double)(note - lo) / (double)(hi - lo);
    return v < 0.0 ? 0.0 : (v > 1.0 ? 1.0 : v);
}

static inline int clampi(int v, int lo, int hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

/* NoteModel.value: voice vo's outputs at sample i (time t) into o[] (NULL: not needed) */
static inline void note_write(zm_note_voice* v, int vo, const zm_params* p, uint32_t i, double t,
                              double* const* o) {
    int have = v->note >= 0;
    if (o[ZYNMOD_ZO_GATE])
        o[ZYNMOD_ZO_GATE][i] = v->gate ? 1.0 : 0.0;
    if (o[ZYNMOD_ZO_VELOCITY])
        o[ZYNMOD_ZO_VELOCITY][i] = have ? v->velocity / 127.0 : 0.0;
    if (o[ZYNMOD_ZO_PITCH])
        o[ZYNMOD_ZO_PITCH][i] = have ? pitch_value(v->note, pyint(par(p, ZYNMOD_ZP_PITCH_LOW, i)),
                                                   pyint(par(p, ZYNMOD_ZP_PITCH_HIGH, i)))
                                     : 0.0;
    if (o[ZYNMOD_ZO_AFTERTOUCH])
        o[ZYNMOD_ZO_AFTERTOUCH][i] = v->pressure / 127.0;
    if (o[ZYNMOD_ZO_KEYTRACK]) {
        double y = 0.0;
        if (have) {
            int center = clampi(pyint(par(p, ZYNMOD_ZP_KEY_CENTER, i)), 0, 127);
            double span = par(p, ZYNMOD_ZP_KEY_SPAN, i);
            if (!(span > 0.0))
                span = 1.0;
            y = (double)(v->note - center) / span;
            y = y < -1.0 ? -1.0 : (y > 1.0 ? 1.0 : y);
        }
        o[ZYNMOD_ZO_KEYTRACK][i] = y;
    }
    if (o[ZYNMOD_ZO_RELEASE_VEL])
        o[ZYNMOD_ZO_RELEASE_VEL][i] = v->rvel >= 0 ? v->rvel / 127.0 : 0.0;
    if (o[ZYNMOD_ZO_AGE]) {
        double y = 0.0;
        if (have) {
            double T = par(p, ZYNMOD_ZP_AGE_TIME, i);
            if (T > 0.0) {
                y = (t - v->t_on) / T;
                y = y >= 1.0 ? 1.0 : y;
            } else
                y = 1.0;
        }
        o[ZYNMOD_ZO_AGE][i] = y;
    }
    if (o[ZYNMOD_ZO_RANDOM]) {
        double y = 0.0;
        if (have) {
            /* (the hash only when the note or the seed changed: the same value as computing it) */
            int32_t raw = pyint(par(p, ZYNMOD_ZP_SEED, i));
            if (!v->rnd_have || raw != v->rnd_seed || v->count != v->rnd_count) {
                v->rnd_val = zynmod_hash_unit(zynmod_voice_seed((uint32_t)raw, vo), (int64_t)v->count);
                v->rnd_seed = raw;
                v->rnd_count = v->count;
                v->rnd_have = 1;
            }
            y = v->rnd_val;
            if (pyint(par(p, ZYNMOD_ZP_POLARITY, i)) == 0)
                y = y * 2.0 - 1.0;
        }
        o[ZYNMOD_ZO_RANDOM][i] = y;
    }
    /* the incoming expression: the channel's (a plain input's or an MPE member's) with the MPE master's */
    if (o[ZYNMOD_ZO_BEND])
        o[ZYNMOD_ZO_BEND][i] = clamp11(v->xin[ZM_XD_BEND] + v->xin[ZM_XD_MASTER + ZM_XD_BEND]);
    if (o[ZYNMOD_ZO_TIMBRE])
        o[ZYNMOD_ZO_TIMBRE][i] =
            clamp01(v->xin[ZM_XD_TIMBRE] + (v->xin[ZM_XD_MASTER + ZM_XD_TIMBRE] - ZM_TIMBRE_REST));
    if (o[ZYNMOD_ZO_PRESSURE])
        o[ZYNMOD_ZO_PRESSURE][i] = clamp01(v->xin[ZM_XD_PRESSURE] + v->xin[ZM_XD_MASTER + ZM_XD_PRESSURE]);
}

/* The first samples with a value: gate and aftertouch always; release velocity after the first
   release; the others after the first note */
static inline void note_first_valid(int* f, int fv, int fr) {
    f[ZYNMOD_ZO_GATE] = 0;
    f[ZYNMOD_ZO_VELOCITY] = fv;
    f[ZYNMOD_ZO_PITCH] = fv;
    f[ZYNMOD_ZO_AFTERTOUCH] = 0;
    f[ZYNMOD_ZO_KEYTRACK] = fv;
    f[ZYNMOD_ZO_RELEASE_VEL] = fr;
    f[ZYNMOD_ZO_AGE] = fv;
    f[ZYNMOD_ZO_RANDOM] = fv;
    f[ZYNMOD_ZO_BEND] = 0;
    f[ZYNMOD_ZO_TIMBRE] = 0;
    f[ZYNMOD_ZO_PRESSURE] = 0;
}

/* ---------------------------------------------------------------------------------------------
 * Envelope (zynmod_modulators.EnvModel): closed form per stage from the voice's last event
 * ------------------------------------------------------------------------------------------- */

#define ZM_ENV_K 6.0            /* ENV_CURVE_K */
enum { ZM_ENV_AHDSR = 0, ZM_ENV_AD = 1, ZM_ENV_AR = 2 };
enum { ZM_ENV_FROM_CURRENT = 0, ZM_ENV_RESET = 1, ZM_ENV_LEGATO = 2 };

/* A curve's constants: k and the denominator 1 - e^-k (env_shape's, computed once) */
typedef struct {
    double c, k, den;
} zm_curve;

static inline void curve_set(zm_curve* cv, double c) {
    cv->c = c;
    cv->k = c > 0.0 ? ZM_ENV_K * c : -ZM_ENV_K * c;
    cv->den = c != 0.0 ? 1.0 - exp(-cv->k) : 1.0;
}

static inline double curve_shape(const zm_curve* cv, double x) {
    if (cv->c == 0.0)
        return x;
    if (cv->c > 0.0)
        return (1.0 - exp(-cv->k * x)) / cv->den;
    return 1.0 - (1.0 - exp(-cv->k * (1.0 - x))) / cv->den;
}

double zynmod_env_shape(double x, double c) {
    zm_curve cv;
    curve_set(&cv, c);
    return curve_shape(&cv, x);
}

static inline double nonneg(double v) {
    return v > 0.0 ? v : 0.0;
}

/* The Envelope's parameters at a sample (as the ZM engine converts the controllers) */
typedef struct {
    int mode, retrigger, unipolar, center;
    double attack, hold, decay, sustain, release, vel_amount, key_track;
    zm_curve ac, dc, rc;
} zm_eset;

static const int env_params[] = {ZYNMOD_ZP_ENV_MODE, ZYNMOD_ZP_ATTACK, ZYNMOD_ZP_HOLD, ZYNMOD_ZP_DECAY,
                                 ZYNMOD_ZP_SUSTAIN, ZYNMOD_ZP_RELEASE, ZYNMOD_ZP_ATTACK_CURVE,
                                 ZYNMOD_ZP_DECAY_CURVE, ZYNMOD_ZP_RELEASE_CURVE, ZYNMOD_ZP_VEL_AMOUNT,
                                 ZYNMOD_ZP_KEY_TRACK, ZYNMOD_ZP_KEY_CENTER, ZYNMOD_ZP_RETRIGGER,
                                 ZYNMOD_ZP_POLARITY};

static void eset_eval(zm_eset* s, const zm_params* p, uint32_t i) {
    s->mode = clampi(pyint(par(p, ZYNMOD_ZP_ENV_MODE, i)), 0, 2);
    s->retrigger = clampi(pyint(par(p, ZYNMOD_ZP_RETRIGGER, i)), 0, 2);
    s->unipolar = pyint(par(p, ZYNMOD_ZP_POLARITY, i)) != 0;
    s->center = clampi(pyint(par(p, ZYNMOD_ZP_KEY_CENTER, i)), 0, 127);
    s->attack = nonneg(par(p, ZYNMOD_ZP_ATTACK, i));
    s->hold = nonneg(par(p, ZYNMOD_ZP_HOLD, i));
    s->decay = nonneg(par(p, ZYNMOD_ZP_DECAY, i));
    s->release = nonneg(par(p, ZYNMOD_ZP_RELEASE, i));
    s->sustain = clamp01(par(p, ZYNMOD_ZP_SUSTAIN, i));
    s->vel_amount = clamp01(par(p, ZYNMOD_ZP_VEL_AMOUNT, i));
    s->key_track = clamp11(par(p, ZYNMOD_ZP_KEY_TRACK, i));
    double c;
    c = clamp11(par(p, ZYNMOD_ZP_ATTACK_CURVE, i));
    if (c != s->ac.c || s->ac.den == 0.0)
        curve_set(&s->ac, c);
    c = clamp11(par(p, ZYNMOD_ZP_DECAY_CURVE, i));
    if (c != s->dc.c || s->dc.den == 0.0)
        curve_set(&s->dc, c);
    c = clamp11(par(p, ZYNMOD_ZP_RELEASE_CURVE, i));
    if (c != s->rc.c || s->rc.den == 0.0)
        curve_set(&s->rc, c);
}

static int env_dynamic(const zm_params* p) {
    int dynamic = 0;
    for (unsigned k = 0; k < sizeof env_params / sizeof env_params[0]; ++k)
        dynamic |= p->pv[env_params[k]] != NULL;
    return dynamic;
}

/* A voice's time scale (key tracking) and peak (velocity): EnvModel._scale, _peak */
typedef struct {
    double kt, peak;
} zm_evc;

static inline void evc_eval(zm_evc* c, const zm_eset* s, const zm_env_voice* v) {
    c->kt = pow(2.0, -s->key_track * (double)(v->note - s->center) / 12.0);
    double va = s->vel_amount;
    c->peak = 1.0 - va + va * (double)v->velocity / 127.0;
}

/* EnvModel.level: the unipolar level at t */
static double env_level(const zm_eset* s, const zm_env_voice* v, const zm_evc* c, double t) {
    if (!v->started)
        return 0.0;
    double kt = c->kt, peak = c->peak;
    if (v->released) {
        double r = s->release * kt;
        double x = t - v->t_rel;
        if (x < 0.0)
            x = 0.0;
        if (r > 0.0 && x < r)
            return v->level_rel - v->level_rel * curve_shape(&s->rc, x / r);
        return 0.0;
    }
    double a = s->attack * kt;
    double x = t - v->t_on;
    if (x < 0.0)
        x = 0.0;
    if (a > 0.0 && x < a)
        return v->level_on + (peak - v->level_on) * curve_shape(&s->ac, x / a);
    x = x - a;
    double h = s->hold * kt;
    if (x < h)
        return peak;
    if (s->mode == ZM_ENV_AR)
        return peak;
    x = x - h;
    double target = s->mode == ZM_ENV_AD ? 0.0 : s->sustain * peak;
    double d = s->decay * kt;
    if (d > 0.0 && x < d)
        return peak + (target - peak) * curve_shape(&s->dc, x / d);
    return target;
}

/* EnvModel.busy: not idle at t */
static int env_busy(const zm_eset* s, const zm_env_voice* v, const zm_evc* c, double t) {
    if (!v->started)
        return 0;
    if (v->released)
        return t - v->t_rel < s->release * c->kt;
    if (s->mode != ZM_ENV_AD)
        return 1;
    return t - v->t_on < s->attack * c->kt + s->hold * c->kt + s->decay * c->kt;
}

/* EnvModel.voice_event (on: a trigger; off: the release) */
static void env_voice_event(const zm_eset* s, zm_env_voice* v, zm_evc* c, const zm_voice_event* e, double t) {
    if (e->kind == ZM_VEV_ON) {
        if (s->retrigger == ZM_ENV_LEGATO && e->legato && v->started && !v->released)
            return;
        double level = s->retrigger != ZM_ENV_RESET ? env_level(s, v, c, t) : 0.0;
        v->started = 1;
        v->released = 0;
        v->t_on = t;
        v->level_on = level;
        v->note = e->note;
        v->velocity = e->velocity;
        evc_eval(c, s, v);
    } else if (e->kind == ZM_VEV_OFF) {
        if (v->started && !v->released && s->mode != ZM_ENV_AD) {
            v->level_rel = env_level(s, v, c, t);
            v->t_rel = t;
            v->released = 1;
        }
    }
}

static inline double env_out(const zm_eset* s, double y) {
    return s->unipolar ? y : y * 2.0 - 1.0;
}

static void render_env(zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
                       uint32_t n, double* out) {
    zm_voice_event vev[ZM_ALLOC_MAX_EVENTS];
    zm_env_voice* v = &st->env[0];
    int dynamic = env_dynamic(p);
    zm_eset s;
    memset(&s, 0, sizeof s);
    eset_eval(&s, p, 0);
    zm_evc c;
    evc_eval(&c, &s, v);
    int e = 0;
    double t = 0.0;
    for (uint32_t i = 0; i < n; ++i) {
        t = (double)(ck->frame + i) / ck->rate;
        if (dynamic && i) {
            eset_eval(&s, p, i);
            evc_eval(&c, &s, v);
        }
        for (; e < n_ev && ev[e].frame <= i; ++e) {
            int k = note_input(st, &ev[e], vev, 0);
            for (int j = 0; j < k; ++j)
                if (vev[j].voice == 0)
                    env_voice_event(&s, v, &c, &vev[j], t);
        }
        if (out)
            out[i] = env_out(&s, env_level(&s, v, &c, t));
    }
    st->env_busy = n && env_busy(&s, v, &c, t) ? 1u : 0u;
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

/* The hash of the last cycle numbers (the same value while the cycle and the seed are) */
typedef struct {
    int64_t n, n0;
    uint32_t seed, seed0;
    double v, v0;
} zm_hcache;

static inline void hcache_init(zm_hcache* h) {
    h->n = h->n0 = INT64_MIN;
    h->seed = h->seed0 = 0;
    h->v = h->v0 = 0.0;
}

static inline double hash_c(uint32_t seed, int64_t n, int64_t* cn, uint32_t* cseed, double* cv) {
    if (*cn == n && *cseed == seed)
        return *cv;
    *cn = n;
    *cseed = seed;
    *cv = zynmod_hash_unit(seed, n);
    return *cv;
}

/* A clocked modulator's value at position c (cycles), its voice's seed (LFOModel.value,
   RandomModel.value) */
static inline double clocked_sample(int kind, const zm_cset* s, uint32_t seed, double c, zm_hcache* h) {
    double v;
    if (kind == ZYNMOD_ZM_LFO) {
        double x = c + s->phase;
        if (s->shape == ZM_N_SHAPES - 1) {
            int64_t nn = (int64_t)floor(x);
            v = hash_c(seed, nn, &h->n, &h->seed, &h->v) * 2.0 - 1.0;
        } else
            v = zynmod_shape(s->shape, frac1(x));
    } else {
        double nf = floor(c);
        int64_t nn = (int64_t)nf;
        v = hash_c(seed, nn, &h->n, &h->seed, &h->v) * 2.0 - 1.0;
        if (s->smoothing > 0.0) {
            double f = c - nf;
            if (f < s->smoothing) {
                double v0 = hash_c(seed, nn - 1, &h->n0, &h->seed0, &h->v0) * 2.0 - 1.0;
                double k = f / s->smoothing;
                k = k * k * (3.0 - 2.0 * k);
                v = v0 + (v - v0) * k;
            }
        }
    }
    if (s->unipolar)
        v = (v + 1.0) * 0.5;
    return v;
}

static int clocked_dynamic(const zm_params* p) {
    int dynamic = 0;
    for (unsigned k = 0; k < sizeof clocked_params / sizeof clocked_params[0]; ++k)
        dynamic |= p->pv[clocked_params[k]] != NULL;
    return dynamic;
}

static void render_clocked(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev,
                           int n_ev, uint32_t n, double* out) {
    zm_pos* vp = &st->pos[0];
    zm_voice_event vev[ZM_ALLOC_MAX_EVENTS];
    int e = 0;
    /* the parameters once per chunk, per sample only while one of them is a target (a cascade) */
    int dynamic = clocked_dynamic(p);
    zm_cset s;
    cset_eval(&s, p, 0, ck->bpb);
    zm_hcache h;
    hcache_init(&h);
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
        double v = clocked_sample(kind, &s, s.seed, c, &h);
        if (out)
            out[i] = v;
    }
}

/* zynmod_modulators.smooth_value: an exponential approach from y0 at t0 towards x, time constant
   tau (0: x at once) */
static inline double smooth_value(double x, double y0, double t0, double tau, double t) {
    if (tau <= 0.0)
        return x;
    return x + (y0 - x) * exp(-(t - t0) / tau);
}

static void render_cc(zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
                      uint32_t n, double* out, int* first_valid) {
    int e = 0;
    int fv = st->cc_have ? 0 : (int)n;
    for (uint32_t i = 0; i < n; ++i) {
        double t = (double)(ck->frame + i) / ck->rate;
        double tau = par(p, ZYNMOD_ZP_SMOOTH_TIME, i);
        for (; e < n_ev && ev[e].frame <= i; ++e) {
            if ((ev[e].status & 0xF0) != 0xB0)
                continue;
            int chan = pyint(par(p, ZYNMOD_ZP_CHANNEL, i));
            if ((ev[e].d1 & 0x7F) != pyint(par(p, ZYNMOD_ZP_CC, i)) ||
                (chan != 0 && (ev[e].status & 0x0F) != chan - 1))
                continue;
            /* CCModel.control */
            double x = (double)(ev[e].d2 & 0x7F) / 127.0;
            st->cc_y0 = st->cc_have ? smooth_value(st->cc_last, st->cc_y0, st->cc_t0, tau, t) : x;
            st->cc_t0 = t;
            st->cc_last = x;
            if (!st->cc_have) {
                st->cc_have = 1;
                fv = (int)i;
            }
        }
        if (out)
            out[i] = st->cc_have ? smooth_value(st->cc_last, st->cc_y0, st->cc_t0, tau, t) : 0.0;
    }
    first_valid[0] = fv;
}

static void render_note(zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
                        uint32_t n, double* const* out, int* first_valid) {
    zm_voice_event vev[ZM_ALLOC_MAX_EVENTS];
    zm_note_voice* v = &st->nv[0];
    int e = 0;
    int fv = v->note >= 0 ? 0 : (int)n, fr = v->rvel >= 0 ? 0 : (int)n;
    for (uint32_t i = 0; i < n; ++i) {
        double t = (double)(ck->frame + i) / ck->rate;
        for (; e < n_ev && ev[e].frame <= i; ++e) {
            int k = note_input(st, &ev[e], vev, 1);
            for (int j = 0; j < k; ++j)
                if (vev[j].voice == 0)
                    note_apply(v, &vev[j], t);
        }
        if (v->note >= 0 && fv == (int)n)
            fv = (int)i;
        if (v->rvel >= 0 && fr == (int)n)
            fr = (int)i;
        note_write(v, 0, p, i, t, out);
    }
    note_first_valid(first_valid, fv, fr);
}

/* ---------------------------------------------------------------------------------------------
 * Slew (zynmod_modulators.SlewModel): the output moves to its input at the rise / fall time,
 * linear or exponential; closed form from the last input change (x, y0, t0)
 * ------------------------------------------------------------------------------------------- */

static inline double slew_value(const zm_slew_voice* v, double rise, double fall, int expo, double t) {
    double d = v->x - v->y0;
    if (d == 0.0)
        return v->x;
    double T = d > 0.0 ? rise : fall;
    if (!(T > 0.0))
        return v->x;
    if (!expo) {
        double step = (t - v->t0) / T;
        if (d > 0.0) {
            double y = v->y0 + step;
            return y < v->x ? y : v->x;
        }
        double y = v->y0 - step;
        return y > v->x ? y : v->x;
    }
    return v->x + (v->y0 - v->x) * exp(-(t - v->t0) / T);
}

/* SlewModel.set_input: a new input re-anchors at the current value (no jump); the first one is
   taken at once */
static inline void slew_input(zm_slew_voice* v, double x, double rise, double fall, int expo, double t) {
    if (!v->have) {
        v->have = 1;
        v->x = v->y0 = x;
        v->t0 = t;
        return;
    }
    if (x != v->x) {
        v->y0 = slew_value(v, rise, fall, expo, t);
        v->t0 = t;
        v->x = x;
    }
}

/* One slew voice over n samples (its input: in, NULL: the parameter). Its settings once per chunk,
   per sample while one of them is a target (a cascade) */
static void render_slew_voice(zm_slew_voice* v, const zm_params* p, const zm_clock* ck, const double* in,
                              uint32_t n, double* out) {
    int dynamic = p->pv[ZYNMOD_ZP_RISE] || p->pv[ZYNMOD_ZP_FALL] || p->pv[ZYNMOD_ZP_SLEW_MODE] ||
                  p->pv[ZYNMOD_ZP_POLARITY];
    double rise = nonneg(par(p, ZYNMOD_ZP_RISE, 0)), fall = nonneg(par(p, ZYNMOD_ZP_FALL, 0));
    int expo = pyint(par(p, ZYNMOD_ZP_SLEW_MODE, 0)) != 0;
    int uni = pyint(par(p, ZYNMOD_ZP_POLARITY, 0)) != 0;
    const double* pin = in ? in : p->pv[ZYNMOD_ZP_SLEW_IN];
    double base_in = p->base[ZYNMOD_ZP_SLEW_IN];
    for (uint32_t i = 0; i < n; ++i) {
        double t = (double)(ck->frame + i) / ck->rate;
        if (dynamic && i) {
            rise = nonneg(par(p, ZYNMOD_ZP_RISE, i));
            fall = nonneg(par(p, ZYNMOD_ZP_FALL, i));
            expo = pyint(par(p, ZYNMOD_ZP_SLEW_MODE, i)) != 0;
            uni = pyint(par(p, ZYNMOD_ZP_POLARITY, i)) != 0;
        }
        double x = clamp11(pin ? pin[i] : base_in);
        slew_input(v, x, rise, fall, expo, t);
        double y = slew_value(v, rise, fall, expo, t);
        if (uni)
            y = clamp01(y);
        if (out)
            out[i] = y;
    }
}

/* ---------------------------------------------------------------------------------------------
 * Clip lanes (zynmod_modulators.LanesModel): a note's curves from zynseq (zynlanes.h), evaluated by the
 * transport's beats since its note-on: steps = (beat - beat_on) x steps per beat. Mono: the newest note;
 * per voice in an expander. Without a curve (no record matched, a lane without breakpoints): the lane's
 * rest value. The polarity and rest values: the newest record's lane definitions
 * ------------------------------------------------------------------------------------------- */

/* notelanes.py note_lane_segment */
static inline double lane_segment(const zynlanes_point* a, const zynlanes_point* b, double pos) {
    double va = a->value / ZYNLANES_VALUE_MAX, vb = b->value / ZYNLANES_VALUE_MAX;
    double span = (double)b->pos - (double)a->pos;
    if (a->shape == ZYNLANES_SHAPE_STEP || span <= 0.0)
        return pos >= (double)b->pos ? vb : va;
    double x = (pos - (double)a->pos) / span;
    x = x < 0.0 ? 0.0 : (x > 1.0 ? 1.0 : x);
    if (a->shape == ZYNLANES_SHAPE_CURVE && a->curve != 0) {
        double c = a->curve / 127.0;
        double k = ZYNLANES_CURVE_K * fabs(c);
        double den = 1.0 - exp(-k);
        if (c > 0.0)
            x = (1.0 - exp(-k * x)) / den;
        else
            x = 1.0 - (1.0 - exp(-k * (1.0 - x))) / den;
    }
    return va + (vb - va) * x;
}

double zm_lane_value(zm_lane_voice* v, int lane, double steps, double rest) {
    int n = v->have ? v->n[lane] : 0;
    if (n <= 0)
        return rest;
    const zynlanes_point* p = v->pts[lane];
    double pos = steps;
    if ((v->stretch >> lane) & 1u)
        pos = v->duration > 0.0 ? steps / v->duration : 0.0;
    if (pos <= (double)p[0].pos)
        return p[0].value / ZYNLANES_VALUE_MAX;
    if (pos >= (double)p[n - 1].pos)
        return p[n - 1].value / ZYNLANES_VALUE_MAX;
    /* the first breakpoint after pos (the search goes on from the last one: positions mostly grow) */
    int i = v->cur[lane];
    if (i < 1 || i >= n || (double)p[i - 1].pos > pos)
        i = 1;
    while (i < n && (double)p[i].pos <= pos)
        ++i;
    v->cur[lane] = (uint8_t)i;
    return lane_segment(&p[i - 1], &p[i], pos);
}

int zm_lanes_bipolar(const zm_state* st, int output) {
    return output >= 0 && output < ZYNLANES_LANES && ((st->lane_bip >> output) & 1u);
}

/* LanesModel.start: a note-on's record (NULL: none, the rest values) at beat B; its curves from beat_on (NAN: B; a
   parent's note-on beat: a MIDI tool's note plays its parent's curves from where they are at B) */
static void lanes_start(zm_state* st, zm_lane_voice* v, const zynlanes_record* r, double B, double beat_on) {
    v->hold_beat = NAN;
    if (!r) {
        v->have = 0;
        return;
    }
    v->have = 1;
    v->beat_on = isnan(beat_on) ? B : beat_on;
    v->spb = r->steps_per_beat;
    v->duration = r->duration;
    v->stretch = r->stretch;
    for (int l = 0; l < ZYNLANES_LANES; ++l) {
        int k = r->n_points[l] > ZYNLANES_MAX_POINTS ? ZYNLANES_MAX_POINTS : r->n_points[l];
        v->n[l] = (uint8_t)k;
        v->cur[l] = 1;
        if (k)
            memcpy(v->pts[l], r->points[l], (size_t)k * sizeof(zynlanes_point));
        st->lane_rest[l] = r->rest[l] / ZYNLANES_VALUE_MAX;
    }
    st->lane_bip = r->bipolar & ((1u << ZYNLANES_LANES) - 1);
}

/* LanesModel.value: a voice's lanes at sample i (beat B) into o[] (NULL: not needed) */
static inline void lanes_write(zm_state* st, zm_lane_voice* v, double B, uint32_t i, double* const* o) {
    if (!isnan(v->hold_beat) && B > v->hold_beat)
        B = v->hold_beat;     /* (its parent's life ended: the values there) */
    double steps = v->have ? (B - v->beat_on) * v->spb : 0.0;
    if (steps < 0.0)
        steps = 0.0;
    for (int l = 0; l < ZYNLANES_LANES; ++l) {
        if (!o[l])
            continue;
        double x = zm_lane_value(v, l, steps, st->lane_rest[l]);
        o[l][i] = (st->lane_bip >> l) & 1u ? 2.0 * x - 1.0 : x;
    }
}

/* A lane of a voice has a curve now (its note's record has breakpoints in it). Without one (no record, an empty lane)
   the output is the lane's rest value, and for a binding in "set" mode not valid (zm_state.lane_set_fv): it leaves its
   target at the target's own rest value (MPE timbre 64, pressure 0, no bend; a parameter's base) instead of setting
   it to the lane's rest; "modulate" bindings add the rest value as before */
static inline int lanes_has_curve(const zm_lane_voice* v, int lane) {
    return v->have && v->n[lane] > 0;
}

static void render_lanes(zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
                         uint32_t n, double* const* out, int* first_valid) {
    zm_lane_voice* v = &st->lane[0];
    int e = 0;
    int* sfv = st->lane_set_fv[0];
    for (int l = 0; l < ZYNLANES_LANES; ++l) {
        first_valid[l] = 0;
        sfv[l] = (int)n;
    }
    for (uint32_t i = 0; i < n; ++i) {
        double B = ck->beat0 + (double)i * ck->bpf;
        for (; e < n_ev && ev[e].frame <= i; ++e)
            if ((ev[e].status & 0xF0) == 0x90 && (ev[e].d2 & 0x7F) > 0)
                lanes_start(st, v, p->lane_rec ? p->lane_rec[e] : NULL, B, p->lane_beat ? p->lane_beat[e] : NAN);
        lanes_write(st, v, B, i, out);
        for (int l = 0; l < ZYNLANES_LANES; ++l)
            if (sfv[l] == (int)n && lanes_has_curve(v, l))
                sfv[l] = (int)i;
    }
}

void zm_render(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
               uint32_t n, double* const* out, int* first_valid) {
    switch (kind) {
    case ZYNMOD_ZM_LANES:
        render_lanes(st, p, ck, ev, n_ev, n, out, first_valid);
        break;
    case ZYNMOD_ZM_LFO:
    case ZYNMOD_ZM_RANDOM:
        first_valid[0] = 0;
        render_clocked(kind, st, p, ck, ev, n_ev, n, out[0]);
        break;
    case ZYNMOD_ZM_CC:
        render_cc(st, p, ck, ev, n_ev, n, out[0], first_valid);
        break;
    case ZYNMOD_ZM_NOTE:
        render_note(st, p, ck, ev, n_ev, n, out, first_valid);
        break;
    case ZYNMOD_ZM_ENV:
        first_valid[0] = 0;
        render_env(st, p, ck, ev, n_ev, n, out[0]);
        break;
    case ZYNMOD_ZM_SLEW:
        first_valid[0] = 0;
        render_slew_voice(&st->slew[0], p, ck, NULL, n, out[0]);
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

/* ---------------------------------------------------------------------------------------------
 * Poly: the voices of an MPE expander (docs/zynmod.md "MPE expander")
 * ------------------------------------------------------------------------------------------- */

void zm_render_poly(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_vev_at* ev, int n_ev,
                    int voices, uint32_t active, uint32_t n, double* const* out, int* first_valid) {
    if (voices > ZYNMOD_ZM_MAX_VOICES)
        voices = ZYNMOD_ZM_MAX_VOICES;
    if (kind == ZYNMOD_ZM_NOTE) {
        for (int vo = 0; vo < voices; ++vo) {
            if (!(active & (1u << vo)))
                continue;
            zm_note_voice* v = &st->nv[vo];
            double* const* o = &out[vo * ZYNMOD_ZM_OUTPUTS];
            int fv = v->note >= 0 ? 0 : (int)n, fr = v->rvel >= 0 ? 0 : (int)n;
            int e = 0;
            for (uint32_t i = 0; i < n; ++i) {
                double t = (double)(ck->frame + i) / ck->rate;
                for (; e < n_ev && ev[e].frame <= i; ++e)
                    if (ev[e].ev.voice == vo)
                        note_apply(v, &ev[e].ev, t);
                if (v->note >= 0 && fv == (int)n)
                    fv = (int)i;
                if (v->rvel >= 0 && fr == (int)n)
                    fr = (int)i;
                note_write(v, vo, p, i, t, o);
            }
            note_first_valid(&first_valid[vo * ZYNMOD_ZM_OUTPUTS], fv, fr);
        }
        return;
    }
    if (kind == ZYNMOD_ZM_LANES) {
        for (int vo = 0; vo < voices; ++vo) {
            if (!(active & (1u << vo)))
                continue;
            zm_lane_voice* v = &st->lane[vo];
            double* const* o = &out[vo * ZYNMOD_ZM_OUTPUTS];
            int* sfv = st->lane_set_fv[vo];
            for (int l = 0; l < ZYNLANES_LANES; ++l) {
                first_valid[vo * ZYNMOD_ZM_OUTPUTS + l] = 0;
                sfv[l] = (int)n;
            }
            int e = 0;
            for (uint32_t i = 0; i < n; ++i) {
                double B = ck->beat0 + (double)i * ck->bpf;
                for (; e < n_ev && ev[e].frame <= i; ++e)
                    if (ev[e].ev.voice == vo && ev[e].ev.kind == ZM_VEV_ON)
                        lanes_start(st, v, p->lane_rec ? p->lane_rec[e] : NULL, B, p->lane_beat ? p->lane_beat[e] : NAN);
                lanes_write(st, v, B, i, o);
                /* (no curve: not valid for "set" bindings, they leave the target at its rest: lanes_has_curve) */
                for (int l = 0; l < ZYNLANES_LANES; ++l)
                    if (sfv[l] == (int)n && lanes_has_curve(v, l))
                        sfv[l] = (int)i;
            }
        }
        return;
    }
    if (kind == ZYNMOD_ZM_SLEW) {
        for (int vo = 0; vo < voices; ++vo) {
            if (!(active & (1u << vo)))
                continue;
            first_valid[vo * ZYNMOD_ZM_OUTPUTS] = 0;
            render_slew_voice(&st->slew[vo], p, ck, p->pv_in ? p->pv_in[vo] : NULL, n, out[vo * ZYNMOD_ZM_OUTPUTS]);
        }
        return;
    }
    if (kind == ZYNMOD_ZM_ENV) {
        int dynamic = env_dynamic(p);
        zm_eset s;
        memset(&s, 0, sizeof s);
        eset_eval(&s, p, 0);
        uint32_t busy = 0;
        for (int vo = 0; vo < voices; ++vo) {
            if (!(active & (1u << vo)))
                continue;
            zm_env_voice* v = &st->env[vo];
            double* y = out[vo * ZYNMOD_ZM_OUTPUTS];
            first_valid[vo * ZYNMOD_ZM_OUTPUTS] = 0;
            zm_evc c;
            if (dynamic)
                eset_eval(&s, p, 0);
            evc_eval(&c, &s, v);
            int e = 0;
            double t = 0.0;
            for (uint32_t i = 0; i < n; ++i) {
                t = (double)(ck->frame + i) / ck->rate;
                if (dynamic && i) {
                    eset_eval(&s, p, i);
                    evc_eval(&c, &s, v);
                }
                for (; e < n_ev && ev[e].frame <= i; ++e)
                    if (ev[e].ev.voice == vo)
                        env_voice_event(&s, v, &c, &ev[e].ev, t);
                if (y)
                    y[i] = env_out(&s, env_level(&s, v, &c, t));
            }
            if (n && env_busy(&s, v, &c, t))
                busy |= 1u << vo;
        }
        st->env_busy = busy;
        return;
    }
    if (kind != ZYNMOD_ZM_LFO && kind != ZYNMOD_ZM_RANDOM)
        return;     /* (MIDI CC isn't per voice: the manager keeps it mono) */
    int dynamic = clocked_dynamic(p);
    for (int vo = 0; vo < voices; ++vo) {
        if (!(active & (1u << vo))) {
            /* not rendered, its position kept as Python's model reads it (anchored at its first
               read, re-anchored at a new rate): at the chunk's start, per sample in a cascade */
            zm_pos* vp = &st->pos[vo];
            zm_cset s;
            for (uint32_t i = 0; i < (dynamic ? n : 1); ++i) {
                cset_eval(&s, p, i, ck->bpb);
                position(vp, &s.cs, (double)(ck->frame + i) / ck->rate, ck->beat0 + (double)i * ck->bpf);
            }
            continue;
        }
        zm_pos* vp = &st->pos[vo];
        double* y = out[vo * ZYNMOD_ZM_OUTPUTS];
        first_valid[vo * ZYNMOD_ZM_OUTPUTS] = 0;
        zm_cset s;
        cset_eval(&s, p, 0, ck->bpb);
        uint32_t seed = zynmod_voice_seed((uint32_t)pyint(par(p, ZYNMOD_ZP_SEED, 0)), vo);
        zm_hcache h;
        hcache_init(&h);
        int e = 0;
        for (uint32_t i = 0; i < n; ++i) {
            double t = (double)(ck->frame + i) / ck->rate;
            double B = ck->beat0 + (double)i * ck->bpf;
            if (dynamic && i) {
                cset_eval(&s, p, i, ck->bpb);
                seed = zynmod_voice_seed((uint32_t)pyint(par(p, ZYNMOD_ZP_SEED, i)), vo);
            }
            for (; e < n_ev && ev[e].frame <= i; ++e) {
                const zm_voice_event* x = &ev[e].ev;
                /* ClockedModulator.voice_event: a starting voice restarts (retrigger) */
                if (x->voice != vo || x->kind != ZM_VEV_ON || x->legato || !s.retrigger)
                    continue;
                if (kind == ZYNMOD_ZM_LFO)
                    lfo_restart(vp, &s.cs, t, B);
                else
                    random_restart(vp, &s.cs, t, B);
            }
            double c = position(vp, &s.cs, t, B);
            double v = clocked_sample(kind, &s, seed, c, &h);
            if (y)
                y[i] = v;
        }
    }
}
