/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the ZM modulators rendered natively (internal)
 *
 * The built-in modulators of the ZM engine (LFO, Random / S&H, MIDI CC, MIDI note, Envelope), the maths of
 * zyngine/zynmod_modulators.py (the reference: the same operations in the same order, double
 * precision; tests/native/zynmod/test_zm_parity.py compares them), per sample, with MIDI at its
 * frames and the tempo-synced position from the JACK transport (docs/zynmod.md "M2b").
 *
 * Parameters are shared by the voices, the state is per voice (design §4.3): positions, note
 * states. Voice events come from the voice allocator (zynmpe: mpe_alloc.h).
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

#ifndef ZYNMOD_ZM_H
#define ZYNMOD_ZM_H

#include "zynmod.h"
#include "mpe_alloc.h"
#include "../zynlanes.h"

#include <stdint.h>

#define ZM_RATE_MIN 0.01        /* zynmod_modulators.RATE_MIN */
#define ZM_N_SHAPES 6
#define ZM_PI 3.14159265358979323846   /* math.pi */
#define ZM_N_DIVISIONS 16

/* A voice's position in its clock (VoicePosition): free running, anchored (t0, c0, cps0) in
   seconds of the frame clock; synced, the transport's beats from b_off on */
typedef struct {
    double t0, c0, cps0;
    double b_off;
    int synced;                 /* the last sample's mode */
    double c;                   /* the last sample's position (cycles) */
} zm_pos;

/* A note voice (NoteVoice) */
typedef struct {
    int gate;
    int note;                   /* -1: none yet */
    int velocity;
    int pressure;
    int rvel;                   /* the last release's velocity, -1: none yet */
    double t_on;                /* the last note on's time (note age) */
    uint32_t count;             /* note ons so far (per-note random: the hash's cycle) */
    int rnd_have;               /* the random output's last value for (rnd_seed, rnd_count): a cache */
    int32_t rnd_seed;
    uint32_t rnd_count;
    double rnd_val;
    double xin[2 * ZM_XD_MASTER];   /* the incoming expression (ZM_XD_*): its channel's, the MPE master's */
} zm_note_voice;

/* A slew voice (SlewModel): the input it moves to (x), from y0 at t0 */
typedef struct {
    int have;
    double x, y0, t0;
} zm_slew_voice;

/* An envelope voice (EnvVoice): triggered at t_on from level_on, released at t_rel from level_rel */
typedef struct {
    int started, released;
    double t_on, level_on, t_rel, level_rel;
    int note, velocity;
} zm_env_voice;

/* A clip lanes voice (LanesModel's LaneVoice): the curves of its note, copied from the note-on's record
   (zynlanes.h), evaluated by the transport's beats from beat_on */
typedef struct {
    int have;                   /* a record was matched to its note (else the rest values) */
    double beat_on;             /* the renderer's beat at the note-on's frame */
    double hold_beat;           /* NAN, else the curves hold their values from this beat on (a parent's life ended) */
    double spb, duration;       /* the pattern's steps per beat, the note's duration (steps) */
    uint8_t n[ZYNLANES_LANES];  /* breakpoints per lane */
    uint8_t stretch;            /* a bit per lane */
    uint8_t cur[ZYNLANES_LANES];    /* the segment search's start (positions mostly grow) */
    zynlanes_point pts[ZYNLANES_LANES][ZYNLANES_MAX_POINTS];
} zm_lane_voice;

/* A modulator's state (the callback's, per slot; reset when the slot gets a new epoch) */
typedef struct {
    uint32_t epoch;
    zm_allocator alloc;
    zm_pos pos[ZYNMOD_ZM_MAX_VOICES];
    zm_note_voice nv[ZYNMOD_ZM_MAX_VOICES];
    zm_env_voice env[ZYNMOD_ZM_MAX_VOICES];
    zm_slew_voice slew[ZYNMOD_ZM_MAX_VOICES];
    uint32_t env_busy;          /* Envelope: the voices not idle at the last rendered sample (a bit each) */
    int cc_have;
    double cc_last;             /* MIDI CC: the latest CC's value (the target) */
    double cc_y0, cc_t0;        /* the value when it came and its time (smoothing: closed form from there) */
    /* Clip lanes: the voices, the lane definitions of the newest record (polarity, rest 0..1) */
    zm_lane_voice lane[ZYNMOD_ZM_MAX_VOICES];
    /* the chunk's first sample per voice and lane where its note has a curve (for "set" bindings), n: none */
    int lane_set_fv[ZYNMOD_ZM_MAX_VOICES][ZYNLANES_LANES];
    uint8_t lane_bip;
    double lane_rest[ZYNLANES_LANES];
} zm_state;

/* A channel event of a cycle, at its frame in the cycle; its note id (the router's output ring's record, 0 none: the
   allocator keys a note without one by its key) */
typedef struct {
    uint32_t frame;
    uint8_t status, d1, d2, flags;
    uint32_t id;
} zm_midi_ev;

/* A chunk's parameters: per sample values (a parameter target's) or the base */
typedef struct {
    const double* pv[ZYNMOD_ZP_COUNT];
    double base[ZYNMOD_ZP_COUNT];
    /* poly Slew: its input per voice (the binding rendered with each voice's sources), NULL: pv / base */
    const double* const* pv_in;
    /* Clip lanes: per event of the chunk, the record matched to its note-on (NULL: none), NULL: no records */
    const zynlanes_record* const* lane_rec;
    /* Clip lanes: per event, the beat its curves start at (a parent's note-on: a MIDI tool's note follows its parent's
       curves from where they are), NAN or NULL: the note's own */
    const double* lane_beat;
} zm_params;

/* A chunk's clock: its first frame (64-bit, the renderer's), the sample rate, the transport's beat
   at its first frame and beats per frame, beats per bar */
typedef struct {
    uint64_t frame;
    double rate;
    double beat0, bpf;
    int bpb;
} zm_clock;

void zm_state_init(zm_state* st);
int zm_outputs(int kind);
/* A ZM output's polarity now (from its parameter at the chunk's first sample) */
int zm_bipolar(int kind, int output, const zm_params* p);
/* Render n samples of a modulator: events (frames relative to the chunk, ascending) applied at
   their frame before its value; out[o] (NULL: not needed) the outputs' values; first_valid[o]
   the first sample with a value (n: none: a MIDI CC before its first CC, velocity and pitch
   before the first note) */
void zm_render(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_midi_ev* ev, int n_ev,
               uint32_t n, double* const* out, int* first_valid);

double zm_division_beats(int division, int beats_per_bar);

/* Clip lanes: a lane's value 0..1 at steps from the note's start (LanesModel.lane_value; notelanes.py
   note_lane_value in double precision), or the rest value without breakpoints */
double zm_lane_value(zm_lane_voice* v, int lane, double steps, double rest);
/* A lanes output's polarity: the newest record's lane definition */
int zm_lanes_bipolar(const zm_state* st, int output);

/* A voice event at its frame (relative to the chunk) */
typedef struct {
    uint32_t frame;
    zm_voice_event ev;
} zm_vev_at;

/* Render n samples of a modulator's voices (an MPE expander's: docs/zynmod.md "MPE expander"):
   the voice events (frames ascending) of all voices, each applied to its voice at its frame
   before that frame's value (on: retrigger, a note's gate, velocity, pitch, an envelope's trigger;
   off: an envelope's release; pressure); only the voices in active (a bit per voice) are rendered.
   out[voice * ZYNMOD_ZM_OUTPUTS + o], first_valid likewise. LFO, Random, MIDI note, Envelope, Slew
   (its input per voice: p->pv_in);
   parameters shared, a Random voice's seed zynmod_voice_seed(seed, voice). An Envelope's
   st->env_busy then has the voices whose envelope isn't idle (the expander's release tail) */
void zm_render_poly(int kind, zm_state* st, const zm_params* p, const zm_clock* ck, const zm_vev_at* ev, int n_ev,
                    int voices, uint32_t active, uint32_t n, double* const* out, int* first_valid);

#endif
