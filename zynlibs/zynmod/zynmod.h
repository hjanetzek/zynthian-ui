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
#define ZYNMOD_VERSION 3

/* Limits (all memory is allocated before the callback uses it) */
#define ZYNMOD_MAX_SOURCES 64   /* source slots: 0..ZYNMOD_MAX_CV_IN-1 CV inputs, the others ZM outputs */
#define ZYNMOD_MAX_CV_IN 32
#define ZYNMOD_MAX_ZM 32        /* ZM modulators (M2b: the built-in LFO, Random, MIDI CC, MIDI note) */
#define ZYNMOD_ZM_OUTPUTS 4     /* outputs of a ZM modulator at most (MIDI note: gate, velocity, pitch, aftertouch) */
#define ZYNMOD_ZM_MAX_VOICES 16 /* per-voice state of a ZM modulator (voice 0 only so far: mono) */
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

/* A binding's curve, on the normalised source value (ModulationBinding.apply_curve) */
enum { ZYNMOD_CURVE_LINEAR = 0, ZYNMOD_CURVE_EXP = 1, ZYNMOD_CURVE_LOG = 2 };
/* A binding's mode (ModulationBinding.mode) */
enum { ZYNMOD_MODE_MODULATE = 0, ZYNMOD_MODE_SET = 1 };
/* A target's value mapping (zynthian_controller.value2pos / pos2value) */
enum { ZYNMOD_MAP_LINEAR = 0, ZYNMOD_MAP_LOG = 1, ZYNMOD_MAP_TOGGLE = 2, ZYNMOD_MAP_TICKS = 3,
       ZYNMOD_MAP_FIXED = 4 /* no range (paths, triggers): the base, unmodulated */ };

/* ZM modulators (zyngine/zynmod_modulators.py: the same maths, docs/zynmod.md "M2b") */
enum { ZYNMOD_ZM_LFO = 0, ZYNMOD_ZM_RANDOM = 1, ZYNMOD_ZM_CC = 2, ZYNMOD_ZM_NOTE = 3 };
/* Their parameters: the controllers' values (zctrl units: phase in degrees, list indexes...), as the
   ZM engine's send_controller_value gets them */
enum {
    ZYNMOD_ZP_RATE = 0,         /* Hz (free) */
    ZYNMOD_ZP_SYNC,             /* != 0: tempo synced (the JACK transport) */
    ZYNMOD_ZP_DIVISION,         /* index into the divisions (8 bars ... 1/32) */
    ZYNMOD_ZP_POLARITY,         /* 0 bipolar, 1 unipolar */
    ZYNMOD_ZP_RETRIGGER,        /* != 0: a starting voice restarts the cycle */
    ZYNMOD_ZP_SHAPE,            /* sine, triangle, saw, ramp, square, random */
    ZYNMOD_ZP_PHASE,            /* degrees */
    ZYNMOD_ZP_SMOOTHING,        /* 0..1 of a cycle */
    ZYNMOD_ZP_SEED,             /* the hash's seed */
    ZYNMOD_ZP_CC,               /* the CC number */
    ZYNMOD_ZP_CHANNEL,          /* 0 any, 1..16 */
    ZYNMOD_ZP_PITCH_LOW,        /* the notes the pitch output spans */
    ZYNMOD_ZP_PITCH_HIGH,
    ZYNMOD_ZP_COUNT
};
/* Outputs: LFO, Random, MIDI CC have one (0); MIDI note four */
enum { ZYNMOD_ZO_GATE = 0, ZYNMOD_ZO_VELOCITY = 1, ZYNMOD_ZO_PITCH = 2, ZYNMOD_ZO_AFTERTOUCH = 3 };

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
    ZYNMOD_TPI_DISCRETE = 2     /* SETs at the frames the value changes, no ramps (toggles, ticks, integers) */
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

/* MIDI inputs: a port midi_in_N (N = the slot), fed by autoconnect. Returns the slot, < 0 */
int zynmod_midi_in(void);
int zynmod_midi_in_remove(int slot);        /* its modulators lose it (the port after the commit) */
const char* zynmod_midi_in_port(int slot);  /* "<client>:midi_in_N" */

/* The tempo while the JACK transport has no BBT position or is stopped (zynseq's tempo, its tempo
   factor, its beats per bar); with a BBT position the transport's tempo x factor */
void zynmod_set_tempo(double bpm, double factor, int beats_per_bar);
int zynmod_transport_info(zynmod_transport* out);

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

/* The maths alone, for the parity tests against Python: n bindings of one target, sources'
   raw values src[i] with their ranges. The value the callback would write. */
double zynmod_eval(const zynmod_map* map, double base, int n, const double* src, const zynmod_range* ranges,
                   const double* depth, const int32_t* curve, const int32_t* mode, const double* lo,
                   const double* hi);
double zynmod_value2pos(const zynmod_map* map, double value);
double zynmod_pos2value(const zynmod_map* map, double pos);
double zynmod_normalise(const zynmod_range* range, double value);
/* The ZM maths alone (parity tests): splitmix64's step, the hash of (seed, n) in [0, 1), a voice's
   seed, a periodic shape at x in [0, 1) */
uint64_t zynmod_splitmix64(uint64_t x);
double zynmod_hash_unit(uint64_t seed, int64_t n);
uint32_t zynmod_voice_seed(uint32_t seed, int voice);
double zynmod_shape(int shape, double x);

/* RT-safety probe for tests: a function the callback calls on entry (1) and exit (0), when set
   (a test's allocation counter marks the thread). NULL: none */
typedef void (*zynmod_rt_probe_fn)(int entering);
void zynmod_set_rt_probe(zynmod_rt_probe_fn fn);

#ifdef __cplusplus
}
#endif

#endif
