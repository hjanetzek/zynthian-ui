/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the native modulation renderer
 *
 * A JACK client in zynthian's process that applies modulation bindings per sample:
 * it reads its sources (LV2 CV outputs through its cv_in_N ports), applies each
 * binding's depth and curve, the target's limits and value mapping (the maths of
 * zynthian_controller.get_modulated_value and ModulationManager.tick), and writes
 * its targets: LV2 CV inputs through its cv_out_N ports (phase 1), and jalv's
 * control ports and LV2 parameters through jalv's timed automation rings (tpi.h,
 * the renderer's ring TPI_SLOT_RENDERER, frame-stamped records; phase 2).
 *
 * The MPE expander (docs/zynmod.md "MPE expander"): a poly modulation chain attached to an
 * instrument chain sits in that chain's MIDI path ahead of the synth: zynmod takes the chain's
 * MIDI (mpe_in_N), gives every note a voice and its MPE member channel, renders the chain's ZM
 * modulators per voice and sends the notes plus each voice's pitch bend, channel pressure and
 * CC74 (and per-channel CCs), frame-stamped, to the synth (mpe_out_N).
 *
 * Python (zynlibs/zynmod/zynmod.py, the ModulationManager) only configures it: slots
 * for sources, targets and bindings, a binding table swapped in lock-free at the
 * start of a cycle, atomic fast paths for a target's base and a binding's depth, and
 * a monitor table read at UI rate. No modulation value passes through Python.
 *
 * Design: zynthian-stuff research/2026-12-18-lv2-modulation-renderer-design.md;
 * docs/zynmod.md.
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

#ifndef ZYNMOD_H
#define ZYNMOD_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* The ABI version the Python wrapper checks (zynmod.py ZYNMOD_VERSION) */
#define ZYNMOD_VERSION 19

/* Limits (all memory is allocated before the callback uses it) */
#define ZYNMOD_MAX_SOURCES 128  /* source slots: 0..ZYNMOD_MAX_CV_IN-1 CV inputs, the others ZM outputs (96: eight
                                   MIDI notes with their eleven outputs, and more) */
#define ZYNMOD_MAX_CV_IN 32
#define ZYNMOD_MAX_ZM 32        /* ZM modulators (the built-in LFO, Random, MIDI CC, MIDI note, Envelope, Slew) */
#define ZYNMOD_ZM_OUTPUTS 11    /* outputs of a ZM modulator at most (MIDI note: gate, velocity, pitch, aftertouch,
                                   key tracking, release velocity, note age, per-note random, and the incoming
                                   bend, pressure, timbre) */
#define ZYNMOD_ZM_MAX_VOICES 16 /* per-voice state of a ZM modulator (voice 0: mono; an MPE expander's voices: poly) */
#define ZYNMOD_MAX_MIDI_IN 16   /* MIDI inputs midi_in_N (a modulation chain's zmop, MIDI CC devices) */
#define ZYNMOD_MIDI_EVENTS 256  /* channel events per MIDI input and cycle at most (the rest are ignored) */
#define ZYNMOD_MAX_TARGETS 128  /* target slots: 0..ZYNMOD_MAX_CV_OUT-1 CV, the others ring targets */
#define ZYNMOD_MAX_CV_OUT 32
#define ZYNMOD_MAX_AREAS 32     /* jalv automation areas (one per jalv with ring targets) */
#define ZYNMOD_TPI_MAX_STEPS 8  /* discrete ring targets: SETs per cycle at most (then the latest) */
#define ZYNMOD_TPI_SETTLE_MS 50 /* a new ring target's records go every cycle for this long (hand-over) */
#define ZYNMOD_TPI_STALL_MS 100 /* a reader that counts no cycle for this long isn't written to */
#define ZYNMOD_MAX_BINDINGS 256
#define ZYNMOD_MAX_TICKS 64     /* discrete targets: values of the positions */
#define ZYNMOD_CHUNK 256        /* frames processed at once (longer periods in chunks) */
#define ZYNMOD_MAX_OFFLINE_FRAMES 8192
#define ZYNMOD_MAX_EXPANDERS 4  /* MPE expanders (poly modulation chains attached to instrument chains) */
#define ZYNMOD_MPE_MAX_VOICES 15 /* an expander's voices at most: MPE's member channels */
#define ZYNMOD_MPE_DIMS 6       /* per-voice outputs of an expander: pitch, pressure, timbre (CC74), 3 more CCs */
#define ZYNMOD_MPE_PARAMS 8     /* per-voice parameter targets of an expander at most (a CLAP plugin's per-note
                                   modulatable parameters: the note ring's PARAM records) */
#define ZYNMOD_NOTE_RING_SIZE 1024  /* records of a note ring (zynmod_note_ring_create) */
#define ZYNMOD_MPE_EVENTS 1024  /* MIDI events an expander sends per cycle at most (the rest are counted, dropped) */
#define ZYNMOD_MPE_IN_EVENTS 512 /* MIDI events an expander reads per cycle at most */
#define ZYNMOD_MAX_REDUCED 32   /* a poly source's reductions (max, sum, mean) the bindings to mono targets use */

/* A binding's curve, on the normalised source value (ModulationBinding.apply_curve) */
enum { ZYNMOD_CURVE_LINEAR = 0, ZYNMOD_CURVE_EXP = 1, ZYNMOD_CURVE_LOG = 2 };
/* A binding's mode (ModulationBinding.mode) */
enum { ZYNMOD_MODE_MODULATE = 0, ZYNMOD_MODE_SET = 1 };
/* A target's value mapping (zynthian_controller.value2pos / pos2value) */
enum { ZYNMOD_MAP_LINEAR = 0, ZYNMOD_MAP_LOG = 1, ZYNMOD_MAP_TOGGLE = 2, ZYNMOD_MAP_TICKS = 3,
       ZYNMOD_MAP_FIXED = 4 /* no range (paths, triggers): the base, unmodulated */ };

/* ZM modulators (zyngine/zynmod_modulators.py: the same maths, docs/zynmod.md "M2b") */
enum { ZYNMOD_ZM_LFO = 0, ZYNMOD_ZM_RANDOM = 1, ZYNMOD_ZM_CC = 2, ZYNMOD_ZM_NOTE = 3, ZYNMOD_ZM_ENV = 4,
       ZYNMOD_ZM_SLEW = 5,
       ZYNMOD_ZM_LANES = 6      /* clip lanes: zynseq's per-note curves (zynlanes.h), outputs 0..3 = lanes 1..4 */
};
/* Their parameters: the controllers' values (zctrl units: phase in degrees, list indexes...), as the
   ZM engine's send_controller_value gets them */
enum {
    ZYNMOD_ZP_RATE = 0,         /* Hz (free) */
    ZYNMOD_ZP_SYNC,             /* != 0: tempo synced (the JACK transport) */
    ZYNMOD_ZP_DIVISION,         /* index into the divisions (8 bars ... 1/32) */
    ZYNMOD_ZP_POLARITY,         /* 0 bipolar, 1 unipolar */
    ZYNMOD_ZP_RETRIGGER,        /* != 0: a starting voice restarts the cycle; Envelope: 0 from current, 1 reset, 2 legato */
    ZYNMOD_ZP_SHAPE,            /* sine, triangle, saw, ramp, square, random */
    ZYNMOD_ZP_PHASE,            /* degrees */
    ZYNMOD_ZP_SMOOTHING,        /* 0..1 of a cycle */
    ZYNMOD_ZP_SEED,             /* the hash's seed */
    ZYNMOD_ZP_CC,               /* the CC number */
    ZYNMOD_ZP_CHANNEL,          /* 0 any, 1..16 */
    ZYNMOD_ZP_PITCH_LOW,        /* the notes the pitch output spans */
    ZYNMOD_ZP_PITCH_HIGH,
    /* Envelope (zynmod_modulators.EnvModel) */
    ZYNMOD_ZP_ENV_MODE,         /* 0 AHDSR, 1 AD one-shot, 2 AR */
    ZYNMOD_ZP_ATTACK,           /* seconds (0: instant) */
    ZYNMOD_ZP_HOLD,
    ZYNMOD_ZP_DECAY,
    ZYNMOD_ZP_SUSTAIN,          /* 0..1 of the peak */
    ZYNMOD_ZP_RELEASE,          /* seconds, from the current level */
    ZYNMOD_ZP_ATTACK_CURVE,     /* -1..1: 0 linear, > 0 fast start, < 0 slow start */
    ZYNMOD_ZP_DECAY_CURVE,
    ZYNMOD_ZP_RELEASE_CURVE,
    ZYNMOD_ZP_VEL_AMOUNT,       /* 0..1: the peak is 1 - v + v * velocity / 127 */
    ZYNMOD_ZP_KEY_TRACK,        /* -1..1: times x 2^(-k * (note - centre) / 12) */
    ZYNMOD_ZP_KEY_CENTER,       /* the note of unscaled times; MIDI note: key tracking's centre */
    /* MIDI CC */
    ZYNMOD_ZP_SMOOTH_TIME,      /* seconds, 0 off: each new CC approached with this time constant */
    /* MIDI note's outputs (zynmod_modulators.NoteModel; its random output: ZP_SEED, ZP_POLARITY) */
    ZYNMOD_ZP_KEY_SPAN,         /* semitones: key tracking = (note - centre) / span, clamped to -1..1 */
    ZYNMOD_ZP_AGE_TIME,         /* seconds: note age = time since the note on / this, capped at 1 (0: 1) */
    /* Slew (zynmod_modulators.SlewModel) */
    ZYNMOD_ZP_SLEW_IN,          /* the input (-1..1): a binding target, any source drives it (a cascade) */
    ZYNMOD_ZP_RISE,             /* seconds: upwards (linear: a change of 1; exponential: the time constant) */
    ZYNMOD_ZP_FALL,             /* seconds: downwards */
    ZYNMOD_ZP_SLEW_MODE,        /* 0 linear, 1 exponential */
    ZYNMOD_ZP_COUNT
};
/* Outputs: LFO, Random, MIDI CC, Envelope, Slew have one (0); MIDI note eleven */
enum { ZYNMOD_ZO_GATE = 0, ZYNMOD_ZO_VELOCITY = 1, ZYNMOD_ZO_PITCH = 2, ZYNMOD_ZO_AFTERTOUCH = 3,
       ZYNMOD_ZO_KEYTRACK = 4, ZYNMOD_ZO_RELEASE_VEL = 5, ZYNMOD_ZO_AGE = 6, ZYNMOD_ZO_RANDOM = 7,
       ZYNMOD_ZO_BEND = 8,      /* the incoming pitch bend, bipolar: +-1 = +-the bend range (MPE: the member
                                   channel's, the master's added) */
       ZYNMOD_ZO_TIMBRE = 9,    /* the incoming CC74, 0..1 (MPE: the master's deviation from 64 added) */
       ZYNMOD_ZO_PRESSURE = 10  /* the incoming channel pressure, 0..1 (MPE: the member's + the master's) */
};

/* Clip lanes (docs/zynmod.md "Clip lanes"): zynseq's note-on records looked up by a Lanes modulator's note-ons'
   ids (zynmod_lanes_info) */
typedef struct {
    int32_t slot;
    int32_t ring;                   /* a ring is attached (zynmod_set_lane_ring) */
    uint64_t matched;               /* note-ons with zynseq's id that found their record */
    uint64_t unmatched;             /* note-ons with zynseq's id without a record (zynseq dropped it: the ring was
                                       full); other note-ons (live input, a MIDI tool's) have no curves: rest values */
    uint64_t misses;                /* records of its channel no note-on took (a MIDI tool or note filter dropped
                                       or changed the note, the graph order broke) */
    uint32_t ring_pushed;           /* the ring's records so far (zynseq's) */
    uint32_t ring_dropped;          /* note-ons zynseq couldn't write (the ring full: no reader cycles) */
    int32_t bipolar;                /* the lanes' polarity now (a bit per lane: the newest record's) */
    uint32_t followed;              /* notes a MIDI tool made that played their parent's curves (ZYNMOD_EP_TOOL_NOTES) */
    uint32_t ring_evicted;          /* cursors zynseq's watchdog evicted (a reader stalled; zynring.h v2) */
    uint32_t resumed;               /* the renderer found its cursor evicted and took it up again (records lost) */
} zynmod_lanes_stats;

/* MPE expanders (docs/zynmod.md "MPE expander"): a per-voice target's dimension */
enum { ZYNMOD_MPE_PITCH = 0,    /* the member channel's pitch bend: the target's value in semitones */
       ZYNMOD_MPE_PRESSURE = 1, /* channel pressure: 0..1 */
       ZYNMOD_MPE_CC = 2,       /* a CC per channel (74: timbre): 0..1 */
       ZYNMOD_MPE_PARAM = 3 };  /* a CLAP parameter per note (zynmod_target_mpe_param): the note ring's PARAM records, the
                                   value's offset from the base (the parameter's own value) */
/* How a binding from a poly source (an expander's ZM modulator) to a mono target reads the voices */
enum { ZYNMOD_REDUCE_LAST = 0,  /* the voice of the newest note (the source's own value, the monitor's) */
       ZYNMOD_REDUCE_MAX = 1,   /* the largest value of the voices with an open gate (none: 0) */
       ZYNMOD_REDUCE_SUM = 2,   /* their sum (none: 0; may leave the range: the target's limits clamp) */
       ZYNMOD_REDUCE_MEAN = 3 };/* their mean (none: 0) */
/* An expander's parameters (zynmod_expander_set_param; fast path, any thread) */
enum {
    ZYNMOD_EP_VOICES = 0,       /* 1..ZYNMOD_MPE_MAX_VOICES (the synth's polyphony); a change ends the notes */
    ZYNMOD_EP_LEGATO,           /* != 0: steals are legato, released voices return to stolen notes held */
    ZYNMOD_EP_BEND_RANGE,       /* the synth's member-channel pitch bend range in semitones (MPE: 48) */
    ZYNMOD_EP_IN_BEND_RANGE,    /* a plain input's pitch bend range (2; an input RPN 0 sets its channel's) */
    ZYNMOD_EP_IN_MPE_BEND_RANGE,/* an MPE input's member channels' range (48) */
    ZYNMOD_EP_INPUT,            /* 0 auto (plain until the input sends an MCM: on channel 1 its lower zone, on 16 its
                                   upper; or until a ring record is marked MPE, its MASTER flag the master channel),
                                   1 plain, 2 MPE (lower zone), 3 MPE (upper zone), 4 MPE (both zones, 7 members
                                   each until an MCM says otherwise) */
    ZYNMOD_EP_STEP,             /* frames between a voice's expression updates (64): sent when it changed */
    ZYNMOD_EP_RELEASE_MS,       /* the release time (500): a voice released by its note off is "releasing" (its
                                   modulation goes on, a note takes it only when no voice is free) until this long
                                   after its note off and until the ZM Envelopes following the expander are idle
                                   for it; then it ended. With NOTE_ENDS the synth's note ends end it instead */
    ZYNMOD_EP_MASTER_BEND_RANGE,/* the synth's master-channel pitch bend range in semitones (MPE: 2) */
    ZYNMOD_EP_SEND_BEND,        /* != 0: the MCM is followed by RPN 0 (pitch bend sensitivity) on the master
                                   channel (MASTER_BEND_RANGE) and each member (BEND_RANGE): an external
                                   device (a MIDI-out chain) is told the ranges the expander uses; a range
                                   change sends the setup again */
    ZYNMOD_EP_REPEAT,           /* a second note on of a key that sounds (the Q4 chain option): 0 a new voice,
                                   the key's note offs end its notes oldest first; != 0 the key's voice
                                   restarts (retrigger: one key one note); a change ends the notes */
    ZYNMOD_EP_TOOL_NOTES,       /* notes a MIDI tool made (their note-on has a parent: ZM Arp's): 0 their lanes' rest
                                   values; != 0 the parent's clip lanes, from the curve position at the note's start
                                   (the Q5 chain option "Notes from MIDI tools: follow the original note's lanes") */
    ZYNMOD_EP_NOTE_ENDS,        /* != 0: the synth reports its voices' ends (a CLAP plugin's NOTE_END, through
                                   zynmod_expander_note_end): a releasing voice ends at its note end (or
                                   ZYNMOD_END_CAP_MS after its note off at the latest), not after RELEASE_MS */
    ZYNMOD_EP_CHOKE,            /* != 0: a voice taken while it still sounds or is releasing (a steal) gets all sound
                                   off (CC 120) on its member channel before the new note on: the synth's port takes
                                   CLAP notes only, clapjack makes it a NOTE_CHOKE of that voice. 0: a steal's note
                                   off only (CC 120 would cut more than the voice on a synth reading MIDI) */
    ZYNMOD_EP_COUNT
};

/* An expander as the callback runs it (zynmod_expander_info) */
typedef struct {
    int32_t slot;
    int32_t active;                 /* in the table the callback runs */
    int32_t voices;                 /* the allocator's */
    int32_t input_mpe;              /* the input is read as MPE: bit 0 its lower zone (master channel 1), bit 1 its
                                       upper zone (master channel 16) */
    uint64_t events_in;             /* MIDI events read */
    uint64_t notes_in;              /* note ons read */
    uint64_t events_out;            /* MIDI events sent */
    uint64_t expression_out;        /* of which per-voice expression (bend, pressure, CCs) */
    uint64_t dropped;               /* events that didn't fit (the cycle's list or the port's buffer) */
    uint64_t steals;
    uint32_t mcm_sent;              /* MPE configuration messages sent */
    uint32_t connected;             /* the output's connections (configuration side's last check) */
    int32_t voice_note[16];         /* the note sounding on each voice's channel (-1 none) */
    int32_t voice_state[16];        /* ZM_VS_*: 0 idle, 1 held, 2 sustained, 3 releasing, 4 ended */
    int32_t ring_mode;              /* its input: ZYNMOD_RING_NONE (the JACK port), _INPUT or _PAIR */
    uint32_t ring_resumed;          /* the router's watchdog had evicted its cursor (records lost), taken up again */
    uint64_t ring_read;             /* records read from the ring */
    uint64_t ring_stale;            /* of which from an earlier cycle (applied at frame 0) */
    uint64_t paired;                /* pair mode: port notes that got their ring record's id */
    uint64_t standins;              /* notes without an id (a stand-in: a MIDI tool's own, chain-to-chain MIDI) */
    uint64_t port_extra;            /* ring mode: port events that weren't the ring's (another source feeding the
                                       expander's port, e.g. a chain source processor): played, notes with stand-ins */
    uint64_t ends_in;               /* note ends taken from zynmod_expander_note_end (ZYNMOD_END_PLUGIN) */
    uint64_t end_timeouts;          /* of which ZYNMOD_END_TIMEOUT (the synth sent none in time) */
    uint64_t ends_unmatched;        /* ends of no note sent on that channel and key (an older one's, a stray) */
    uint64_t ends_held;             /* ends of a note whose key was still held (it ends at its note off) */
    uint64_t ends_dropped;          /* ends that didn't fit the queue (zynmod_expander_note_end returned -1) */
    uint64_t ends_lost;             /* ZYNMOD_END_LOST posts (the synth's ends were lost: its releasing voices ended) */
    uint64_t ended_by_time;         /* releasing voices ended by the release time (or ZYNMOD_END_CAP_MS) */
    uint64_t chokes;                /* CC 120 sent for a steal (ZYNMOD_EP_CHOKE) */
    uint64_t releasing_taken;       /* notes that took a releasing voice (none was free) */
    /* ABI 18: the voices' notes as the expander keys them (their ring records': Anton's own, ZM Arp's, the
       router's; else the allocator's stand-ins), each note's parent (0 none) and its record's flags (ZYNRING_MIDI_*:
       REPLAY, STANDIN, ...); the note ons read with a parent, and of them with REPLAY */
    uint32_t voice_id[16];
    uint32_t voice_parent[16];
    uint8_t voice_flags[16];
    uint64_t parents_in;
    uint64_t replay_in;
    /* ABI 19 (N3): the note ring (the CLAP output mode, zynmod_expander_set_note_ring): mapped, a reader live on it
       (clapjack: then the per-voice expression and PARAMs go there, not to the port), the records written (notes,
       expression, PARAMs), the ones that didn't fit (dropped), the reader's evictions (the producer's watchdog);
       ring input: the expression records read (UMP), those for a note id no voice plays (skipped), the PARAM
       records read (skipped: not for the expander), the expression values clamped on the way out */
    int32_t note_ring;
    int32_t note_ring_live;
    uint64_t ring_notes_out;
    uint64_t ring_expr_out;
    uint64_t ring_params_out;
    uint64_t ring_dropped;
    uint32_t ring_evicted;
    uint32_t reserved19;
    uint64_t expr_in;
    uint64_t expr_unknown;
    uint64_t params_in;
    uint64_t expr_clamped;
} zynmod_expander_stats;

/* A note end's kind (zynmod_expander_note_end) */
enum { ZYNMOD_END_PLUGIN = 0,   /* the synth ended the voice (CLAP NOTE_END) */
       ZYNMOD_END_TIMEOUT = 1,  /* no note end came in time (clapjack: 2 s after the note off); the voice ends too */
       ZYNMOD_END_LOST = 2 };   /* ends were lost (clapjack's "lost N"): every releasing voice ends */
/* With ZYNMOD_EP_NOTE_ENDS a releasing voice ends this long after its note off at the latest (an end lost) */
#define ZYNMOD_END_CAP_MS 5000

/* How an expander or a MIDI input reads a router output ring (zynmod_expander_set_ring, zynmod_midi_in_set_ring) */
enum { ZYNMOD_RING_NONE = 0,    /* not: the JACK port's events (no ids: stand-ins) */
       ZYNMOD_RING_INPUT = 1,   /* the ring is the input (the events with their ids); the JACK port only orders the
                                   clients, its SysEx is still read (the ring has none) */
       ZYNMOD_RING_PAIR = 2 };  /* the JACK port is the input (MIDI tools or other chains between): each note on / off
                                   takes the id of the ring's record of the same channel and key at its frame, else
                                   within two periods (a delaying tool), else a stand-in (the note-ids design §5.1) */

/* The transport the synced modulators follow (zynmod_transport_info) */
typedef struct {
    int32_t rolling;                /* the JACK transport rolls */
    int32_t bbt;                    /* it has a BBT position (a timebase master: zynseq) */
    double beats;                   /* the renderer's beat position at the last cycle's start */
    double bpm;                     /* the effective tempo it advanced with (x the tempo factor) */
    int32_t beats_per_bar;
    uint32_t relocations;           /* jumps to the transport's position (starts, locates) */
    double last_error;              /* the transport's position - the renderer's, last rolling cycle (beats) */
} zynmod_transport;

/* A ring target's flags (zynmod_target_tpi) */
enum {
    ZYNMOD_TPI_LOG = 1,         /* ramps geometric (TPI_LOG: a logarithmic controller with min > 0) */
    ZYNMOD_TPI_DISCRETE = 2,    /* SETs at the frames the value changes, no ramps (toggles, ticks, integers) */
    ZYNMOD_TPI_MOD = 4          /* TPI_MOD records: the offset of the value from the base (a CLAP parameter marked
                                   modulatable: PARAM_MOD around its own value, which stays), not SET / RAMP values;
                                   a removed target gets a RELEASE only (the offset back to 0) */
};

/* A target's value mapping: the controller's range and kind (Python's zynmod.map_of) */
typedef struct {
    double vmin, vmax, vmid;        /* value_min, value_max, value_mid (toggles) */
    int32_t kind;                   /* ZYNMOD_MAP_* */
    int32_t integer;                /* round the mapped value (is_integer) */
    int32_t n_ticks;                /* TICKS: n values, ascending (sorted(zctrl.ticks)) */
    int32_t reserved;
    double ticks[ZYNMOD_MAX_TICKS];
} zynmod_map;

/* A source's normalisation from its range (PortSource.normalise) */
typedef struct {
    double vmin, vmax;
    int32_t bipolar;                /* -1..1 (else 0..1) */
    int32_t reserved;
} zynmod_range;

/* Monitor entries (zynmod_monitor_*): decimated values for the UI and learn */
typedef struct {
    int32_t slot;
    int32_t active;                 /* the slot is in the current table */
    uint32_t updates;               /* publishes since the slot's start */
    uint32_t reserved;
    double value;                   /* the latest normalised value */
    double vmin, vmax;              /* normalised min/max since the last read with reset */
    uint64_t frame;                 /* JACK frame of the publish */
    uint64_t mono_us;               /* CLOCK_MONOTONIC of the publish */
} zynmod_mon_source;

typedef struct {
    int32_t slot;
    int32_t active;
    uint32_t updates;
    uint32_t reserved;
    double value;                   /* the effective value (the last frame of the cycle) */
    double pos;                     /* its normalised position */
    double base;                    /* the base (after "set" bindings) */
    uint64_t frame;
    uint64_t mono_us;
} zynmod_mon_target;

typedef struct {
    uint64_t cycles;                /* process callbacks */
    uint64_t frames;
    uint64_t swaps;                 /* tables taken over */
    uint64_t cb_ns_sum;             /* the callback's time (clock_gettime pair) */
    uint64_t cb_ns_max;
    uint64_t cb_ns_last;
    uint32_t gen;                   /* the last committed table */
    uint32_t acked_gen;             /* the table the callback runs */
    uint32_t n_sources, n_targets, n_bindings;   /* in the current table */
    uint32_t sample_rate, buffer_size;
    uint32_t n_areas;               /* automation areas configured */
    uint32_t cb_hist[32];           /* callback times: bucket i counts [2^i, 2^(i+1)) ns */
} zynmod_stats;

/* A jalv automation area as the renderer writes it (zynmod_area_info) */
typedef struct {
    int32_t slot;
    int32_t active;                 /* in the table the callback runs */
    int32_t edge;                   /* the order edge exists: records due in the same cycle */
    int32_t delay;                  /* frames the last cycle's records were stamped ahead (0 or the period) */
    int32_t stalled;                /* the reader counted no cycle for ZYNMOD_TPI_STALL_MS: not written */
    uint32_t stalls;                /* times it stalled */
    uint32_t n_targets;             /* the reader's (0: no reader attached) */
    uint32_t reader_alive;          /* the reader's cycle counter */
    uint64_t records;               /* records the renderer wrote */
    uint64_t lost;                  /* records that didn't fit (the ring full): resent */
    uint32_t written, read;         /* the renderer's ring: write and read index */
    uint32_t dropped, late, applied; /* its counters (dropped by the writer, late/applied by the reader) */
    uint32_t reserved;
} zynmod_area_stats;

int zynmod_version(void);

/* Lifecycle. init opens and activates the JACK client (0 OK, < 0 error). init_offline runs
   without JACK: the caller fills the sources' buffers and runs cycles (tests, benchmarks) */
int zynmod_init(const char* client_name);
int zynmod_init_offline(uint32_t sample_rate, uint32_t max_frames);
/* Close the client. The ring targets get their base and a RELEASE (ASAP) in their rings, the
   areas are unmapped */
void zynmod_end(void);
int zynmod_running(void);
const char* zynmod_client_name(void);
uint32_t zynmod_sample_rate(void);
uint32_t zynmod_buffer_size(void);

/* Sources: a CV input port cv_in_N (registered now, N = the slot) with its range.
   Returns the slot, < 0 when none is free. Changes take effect with the next commit. */
int zynmod_source_cv(const zynmod_range* range);
int zynmod_source_set_range(int slot, const zynmod_range* range);
int zynmod_source_remove(int slot);         /* its bindings go too; the port after the commit */
const char* zynmod_source_port(int slot);   /* "<client>:cv_in_N" */

/* Targets: a CV output port cv_out_N with its value mapping and base */
int zynmod_target_cv(const zynmod_map* map, double base);
int zynmod_target_set_map(int slot, const zynmod_map* map);
int zynmod_target_remove(int slot);         /* its bindings go too */
const char* zynmod_target_port(int slot);   /* "<client>:cv_out_N", NULL for a ring target */

/* jalv automation areas (tpi.h): the memfd zynthian made for a jalv (--automation-fd). The
   renderer maps it (its own mapping, kept until the callback left it), claims the ring
   TPI_SLOT_RENDERER and writes frame-stamped records there. order_port: the jalv's order
   port (its automation_in, --automation-order) or NULL: with a connection zynmod:order_out =>
   order_port the records are stamped with the cycle's frames (the jalv runs after zynmod),
   without it one period ahead (constant either way). Returns the slot, < 0 on errors. */
int zynmod_area_open(int fd, const char* order_port);
int zynmod_area_close(int slot);            /* its targets (and their bindings) go too */
/* The order edge: -1 from the JACK connections (default), 0 none, 1 there (tests, offline) */
int zynmod_area_set_order(int slot, int mode);
int zynmod_area_info(int slot, zynmod_area_stats* out);
/* "<client>:order_out" (an output carrying zeros, connected to the jalvs' order ports), NULL offline */
const char* zynmod_order_port(void);

/* A ring target: the control index (jalv's "set N") in an area, its value mapping, base and
   flags (ZYNMOD_TPI_*). Per cycle the renderer writes a SET of the value at the cycle's first
   frame and a RAMP to the value at its last frame (when it changed), or SETs at the frames a
   discrete value changes; a target removed gets a SET of its base and a RELEASE. */
int zynmod_target_tpi(int area, uint32_t control, const zynmod_map* map, double base, uint32_t flags);

/* ZM modulators: a modulator of a kind (ZYNMOD_ZM_*) with its per-voice state, its parameters
   (defaults: the controllers'; zynmod_zm_set_param, a fast path), its MIDI input (a slot of
   zynmod_midi_in, -1 none: note events for MIDI note and for retrigger, CCs for MIDI CC, at their
   frames). Removing it removes its sources and parameter targets (and their bindings). */
int zynmod_zm_add(int kind);
int zynmod_zm_remove(int slot);
int zynmod_zm_set_midi(int slot, int midi_in);
void zynmod_zm_set_param(int slot, int param, double value);
double zynmod_zm_get_param(int slot, int param);
/* A ZM modulator's output as a source (no port): the slot, < 0 when none is free */
int zynmod_source_zm(int zm, int output);
/* A ZM modulator's parameter as a target (a cascade: a modulator modulated by others in the same
   callback, in dependency order): its value mapping (the controller's) and base */
int zynmod_target_zm(int zm, int param, const zynmod_map* map, double base);

/* MPE expanders (docs/zynmod.md "MPE expander"): a MIDI input mpe_in_N (an instrument chain's MIDI,
   fed by autoconnect) and output mpe_out_N (to the synth). Returns the slot, < 0. The MPE
   configuration message (RPN 6 on channel 1: the lower zone with "voices" members) goes out at
   the start, at a voice count change, whenever the output gets connected (a synth restarted) and
   on request (zynmod_expander_send_mcm). Removed: the notes sounding get their note offs. */
int zynmod_expander_add(void);
int zynmod_expander_remove(int slot);
const char* zynmod_expander_in_port(int slot);   /* "<client>:mpe_in_N" */
const char* zynmod_expander_out_port(int slot);  /* "<client>:mpe_out_N" */
void zynmod_expander_set_param(int slot, int param, double value);
double zynmod_expander_get_param(int slot, int param);
void zynmod_expander_send_mcm(int slot);
int zynmod_expander_info(int slot, zynmod_expander_stats* out);
/* A voice's end as the synth reports it (any thread, lock-free; a CLAP engine's reader thread with clapjack's
   "#NOTE> end ID KEY CHAN plugin|timeout"): chan the MIDI channel the expander played it on (its member channel,
   0..15), key its key; kind ZYNMOD_END_* (LOST: chan and key ignored). The callback takes it at its next cycle's
   start: the oldest note sent on that channel and key without an end gets it; the voice's own note: a releasing
   voice ends (free, its modulation stops), a held one ends at its note off. 0, -1 the queue is full or a bad slot */
int zynmod_expander_note_end(int slot, int chan, int key, int kind);
/* A ZM modulator's voices follow an expander (poly: per voice, its notes from the expander), -1:
   mono (its own MIDI input and mono allocator). MIDI CC modulators stay mono */
int zynmod_zm_set_expander(int zm, int expander);
/* A per-voice target of an expander: a dimension (ZYNMOD_MPE_*; cc for ZYNMOD_MPE_CC), its value
   mapping and base. Bindings from the expander's poly sources apply per voice, other sources the
   same to every voice. One target per dimension (and CC) */
int zynmod_target_mpe(int expander, int dim, int cc, const zynmod_map* map, double base);
/* A per-voice parameter target of an expander (N3): a CLAP plugin's parameter modulatable per note (param_id: its
   CLAP id), its value mapping and base (the parameter's value). In the CLAP output mode (a note ring with a live
   reader) each sounding voice's value goes to the note ring as PARAM records (the offset from the base, by the
   voice's note id); without one it renders nothing. One target per parameter, ZYNMOD_MPE_PARAMS per expander */
int zynmod_target_mpe_param(int expander, uint32_t param_id, const zynmod_map* map, double base);
/* Note rings (N3, the CLAP output mode): a zynring v2 of zynring_midi records (ZYNMOD_NOTE_RING_SIZE) in shared
   memory for an out-of-process reader (clapjack's --notes-fd / "notes attach NAME"). Made: name NULL or "" a
   memfd, else a POSIX shared memory object of that name ("/...", created new, mode 0600; unlink it once the
   reader has it open). Returns its fd (the caller's: close it when done; mappings stay), < 0 on errors */
int zynmod_note_ring_create(const char* name);
int zynmod_note_ring_unlink(const char* name);
/* An expander's note ring (fd: zynmod_note_ring_create's, mapped here: the fd may be closed after; < 0 none). While
   a reader is live on it the expander writes its notes (copies: the port still gets them), its voices' expression
   (UMP records: pitch, pressure, timbre) and its per-voice parameter targets (PARAM records) there, by note id,
   and its port gets no per-voice expression but extra CCs; without a reader it plays MPE on its port as before.
   The ring goes with the expander (once the callback has ended its notes in it). 0, -1 bad slot or ring */
int zynmod_expander_set_note_ring(int slot, int fd);
/* A binding's reduction (ZYNMOD_REDUCE_*) when its source is poly and its target is not per voice */
int zynmod_binding_reduce(int binding, int reduce);

/* MIDI inputs: a port midi_in_N (N = the slot), fed by autoconnect. Returns the slot, < 0 */
int zynmod_midi_in(void);
int zynmod_midi_in_remove(int slot);        /* its modulators lose it (the port after the commit) */
const char* zynmod_midi_in_port(int slot);  /* "<client>:midi_in_N" */

/* The tempo while the JACK transport has no BBT position or is stopped (zynseq's tempo, its tempo
   factor, its beats per bar); with a BBT position the transport's tempo x factor */
void zynmod_set_tempo(double bpm, double factor, int beats_per_bar);
int zynmod_transport_info(zynmod_transport* out);

/* Clip lanes: zynseq's ring (getLaneRing(), zynlanes.h: a zynring v2; NULL detaches). A cursor is claimed on
   it here (live: zynseq writes while one is), the callback takes its records from the next cycle on, the old
   ring's cursor is given back (with JACK after the callback took the new one, waited for up to 1 s). Returns 0,
   -1 for a ring of another version, record size or capacity, -2 if all its cursors are claimed */
int zynmod_set_lane_ring(void* ring);
/* A Lanes modulator's counters and the ring's (0, -1 not a Lanes modulator) */
int zynmod_lanes_info(int zm, zynmod_lanes_stats* out);

/* An expander's input from ZynMidiRouter's output ring of its chain's zmop (zyncore zmop_get_out_ring(): a zynring v2
   of zynring_midi records; NULL detaches) and how it is read (ZYNMOD_RING_INPUT, _PAIR). A cursor is claimed here
   (the router writes while one is live), the callback takes it from its next cycle on (with JACK this waits for it,
   up to 1 s), the old one is given back; a cursor the router's watchdog evicted is taken up again (counted). The JACK
   edge zmop -> mpe_in_N stays: the router runs first, the expander reads the cycle's records in that cycle.
   Returns 0, -1 for another ring version or a bad slot, -2 if all the ring's cursors are claimed */
int zynmod_expander_set_ring(int slot, void* ring, int mode);
/* A MIDI input's (zynmod_midi_in) events from a router output ring instead of its JACK port (the "chain" input of
   ZM modulators: the chain's zmop), with their ids (the mono allocator keys notes by them, a Lanes modulator finds
   its curves by them); NULL detaches. Returns as zynmod_expander_set_ring */
int zynmod_midi_in_set_ring(int slot, void* ring);

/* Bindings. rank: the order of the bindings of a target (the manager's order: the offsets
   sum in it, the last "set" binding wins). Returns the slot. */
int zynmod_binding(int src, int tgt, double depth, int curve, int mode, double lo, double hi, int rank);
int zynmod_binding_update(int slot, int curve, int mode, double lo, double hi, int rank);
int zynmod_binding_remove(int slot);

/* Swap in the configuration built since the last commit. wait_ms > 0: wait up to that long for
   the callback to take it. 0: taken (or nothing to take), 1: still pending, < 0 error */
int zynmod_commit(int wait_ms);
/* Free retired tables and unregister removed ports once the callback left them (non-RT) */
void zynmod_gc(void);

/* Fast paths, any thread, from the next cycle on */
void zynmod_set_base(int tgt, double base);
double zynmod_get_base(int tgt);
void zynmod_set_depth(int binding, double depth);
double zynmod_get_depth(int binding);

/* Monitor: copies the entries of the used slots (n at most), returns their number.
   reset: the next min/max start again (the reader keeps what it read) */
int zynmod_monitor_sources(zynmod_mon_source* out, int n, int reset);
int zynmod_monitor_targets(zynmod_mon_target* out, int n);
/* Publish interval of the monitor in frames (default: sample_rate / 100) */
void zynmod_set_monitor_interval(uint32_t frames);

int zynmod_get_stats(zynmod_stats* out);
void zynmod_reset_stats(void);

/* Offline mode (zynmod_init_offline): the buffers of a slot's port, and one cycle */
float* zynmod_offline_source_buffer(int slot);
float* zynmod_offline_target_buffer(int slot);
int zynmod_offline_process(uint32_t nframes);
/* A MIDI event for the next offline cycle at its frame (in time order), on a MIDI input slot */
int zynmod_offline_midi(int slot, uint32_t frame, const uint8_t* data, uint32_t size);
/* The transport the next offline cycles see: state (0 stopped, 1 rolling, 2 starting, -1 none: no BBT), the BBT
   position at the cycle's start (bar and beat from 1, tick), tempo, beats per bar, ticks per beat */
int zynmod_offline_transport(int state, int32_t bar, int32_t beat, double tick, double bpm, double beats_per_bar,
                             double ticks_per_beat);
/* A source's normalised values in the last offline cycle (n at most): the number copied */
int zynmod_offline_source_values(int slot, double* out, int n);
/* A MIDI event for an expander's input in the next offline cycle (in time order); _event: with its note id and its
   ring flags (zynring.h ZYNRING_MIDI_*: MPE, MASTER), as a ring record would bring them */
int zynmod_offline_expander_midi(int slot, uint32_t frame, const uint8_t* data, uint32_t size);
int zynmod_offline_expander_event(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id,
                                  uint32_t flags);
/* A MIDI input's event with its note id for the next offline cycle */
int zynmod_offline_midi_id(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id);
/* An expander's input event with its id and the id of its parent (a note a MIDI tool made: ZM Arp's) */
int zynmod_offline_expander_event_parent(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id,
                                         uint32_t parent, uint32_t flags);
/* ... and its source input (zmip: the per-source "Repeated key", zynmod_set_source_repeat) */
int zynmod_offline_expander_event_src(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id,
                                      uint32_t parent, uint32_t flags, int zmip);

/* A per-source override of the expanders' "Repeated key" (ZYNMOD_EP_REPEAT) by the router input (zmip) a note comes
   from (its ring record's): ZYNMOD_REPEAT_CHAIN the chain's option, _NEW_VOICE, _RETRIGGER. Any thread */
enum { ZYNMOD_REPEAT_CHAIN = 0, ZYNMOD_REPEAT_NEW_VOICE = 1, ZYNMOD_REPEAT_RETRIGGER = 2 };
#define ZYNMOD_REPEAT_SOURCES 256
void zynmod_set_source_repeat(int zmip, int mode);
int zynmod_get_source_repeat(int zmip);

/* ZM Arp (docs/zynmod.md "ZM Arp", zynmod_arp.h): native arpeggiators, MIDI tools in a JACK client of their own
   ("zynmod_arp", opened with the first one), so they run before the router's return stages and the expanders in
   the cycle: ZynMidiRouter -> zynmod_arp -> ZynMidiReturn<n> / zynmod. Each has a MIDI input (arp<slot>_in) and output
   (arp<slot>_out) and an output ring (zynring v2 of zynring_midi records: its notes' ids, origin ZYNRING_ID_ZYNMOD,
   each with its parent, the input note it plays) for the next stage: the router's chain return
   (zmip_set_chain_ring: a MIDI chain feeding other chains) or an expander (zynmod_expander_set_ring, ring input:
   in front of the expander in an instrument chain). Its input: the JACK port, or a router output ring (the
   chain's zmop's: its notes' ids; the port then only orders). The tempo: the JACK transport's (zynseq), else
   zynmod_set_tempo's */
#define ZYNMOD_MAX_ARPS 8
#define ZYNMOD_ARP_RING_SIZE 1024
enum { ZYNMOD_ARP_MODE = 0,     /* zynmod_arp.h ZM_ARP_UP, _DOWN, _UPDOWN, _RANDOM, _PLAYED */
       ZYNMOD_ARP_RATE,         /* steps per beat (4: sixteenths) */
       ZYNMOD_ARP_OCTAVES,      /* 1..4 */
       ZYNMOD_ARP_GATE,         /* 0.05..1 of a step */
       ZYNMOD_ARP_LATCH,        /* != 0: notes stay after their keys go up */
       ZYNMOD_ARP_COUNT };
/* A new arpeggiator: its slot, -1 none free or no JACK */
int zynmod_arp_add(void);
int zynmod_arp_remove(int slot);
void zynmod_arp_set_param(int slot, int param, double value);
/* Its input from a router output ring (zyncore zmop_get_out_ring()), NULL: its JACK port. 0, -1 bad */
int zynmod_arp_set_input_ring(int slot, void* ring);
/* Its output ring (a zynring*), NULL for a bad slot */
void* zynmod_arp_get_ring(int slot);
/* The arpeggiators' JACK client name ("" before the first) */
const char* zynmod_arp_client_name(void);
/* Its counters: notes played, notes held now; 1 while it exists */
int zynmod_arp_info(int slot, uint32_t* steps, uint32_t* held, uint32_t* ring_read);
/* The events an expander sent in the last offline cycle (n at most): frames and 3 bytes each
   (shorter events padded with 0), the number copied */
int zynmod_offline_expander_output(int slot, uint32_t* frames, uint8_t* data, int n);
/* Capture a poly source's values per voice in the offline cycles (up to 8 sources), and read them */
int zynmod_offline_capture_voices(int slot);
int zynmod_offline_source_voice_values(int slot, int voice, double* out, int n);
/* The allocators alone (parity tests): n MIDI events of 3 bytes (note on/off of any channel, CC64,
   CC120/123) through a fresh allocator (ZM_ALLOC_MONO: voices ignored; ZM_ALLOC_POLY) with options
   (ZM_ALLOC_*), each note with its id (ids: n, 0 none; NULL: none has one), the voice events into out
   (24 bytes each: zm_voice_event), max_out at most. Returns their number */
int zynmod_alloc_run(int kind, int voices, int options, const uint8_t* events, const uint32_t* ids, int n,
                     uint8_t* out, int max_out);

/* The maths alone, for the parity tests against Python: n bindings of one target, sources'
   raw values src[i] with their ranges. The value the callback would write. */
double zynmod_eval(const zynmod_map* map, double base, int n, const double* src, const zynmod_range* ranges,
                   const double* depth, const int32_t* curve, const int32_t* mode, const double* lo,
                   const double* hi);
double zynmod_value2pos(const zynmod_map* map, double value);
double zynmod_pos2value(const zynmod_map* map, double pos);
double zynmod_normalise(const zynmod_range* range, double value);
/* The ZM maths alone (parity tests): splitmix64's step, the hash of (seed, n) in [0, 1), a voice's
   seed, a periodic shape at x in [0, 1), an envelope stage's shape at x in [0, 1] for a curve c */
uint64_t zynmod_splitmix64(uint64_t x);
double zynmod_hash_unit(uint64_t seed, int64_t n);
uint32_t zynmod_voice_seed(uint32_t seed, int voice);
double zynmod_shape(int shape, double x);
double zynmod_env_shape(double x, double c);

/* RT-safety probe for tests: a function the callback calls on entry (1) and exit (0), when set
   (a test's allocation counter marks the thread). NULL: none */
typedef void (*zynmod_rt_probe_fn)(int entering);
void zynmod_set_rt_probe(zynmod_rt_probe_fn fn);

#ifdef __cplusplus
}
#endif

#endif
