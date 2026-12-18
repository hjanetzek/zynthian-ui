/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the native modulation renderer
 *
 * A JACK client in zynthian's process that applies modulation bindings per sample:
 * it reads its sources (phase 1: LV2 CV outputs through its cv_in_N ports), applies
 * each binding's depth and curve, the target's limits and value mapping (the maths
 * of zynthian_controller.get_modulated_value and ModulationManager.tick), and writes
 * its targets (phase 1: LV2 CV inputs through its cv_out_N ports).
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
#define ZYNMOD_VERSION 1

/* Limits (all memory is allocated before the callback uses it) */
#define ZYNMOD_MAX_SOURCES 64   /* source slots; CV sources are at most ZYNMOD_MAX_CV_IN */
#define ZYNMOD_MAX_CV_IN 32
#define ZYNMOD_MAX_TARGETS 128  /* target slots; CV targets are at most ZYNMOD_MAX_CV_OUT */
#define ZYNMOD_MAX_CV_OUT 32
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
    uint32_t reserved;
    uint32_t cb_hist[32];           /* callback times: bucket i counts [2^i, 2^(i+1)) ns */
} zynmod_stats;

int zynmod_version(void);

/* Lifecycle. init opens and activates the JACK client (0 OK, < 0 error). init_offline runs
   without JACK: the caller fills the sources' buffers and runs cycles (tests, benchmarks) */
int zynmod_init(const char* client_name);
int zynmod_init_offline(uint32_t sample_rate, uint32_t max_frames);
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
const char* zynmod_target_port(int slot);   /* "<client>:cv_out_N" */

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

/* The maths alone, for the parity tests against Python: n bindings of one target, sources'
   raw values src[i] with their ranges. The value the callback would write. */
double zynmod_eval(const zynmod_map* map, double base, int n, const double* src, const zynmod_range* ranges,
                   const double* depth, const int32_t* curve, const int32_t* mode, const double* lo,
                   const double* hi);
double zynmod_value2pos(const zynmod_map* map, double value);
double zynmod_pos2value(const zynmod_map* map, double pos);
double zynmod_normalise(const zynmod_range* range, double value);

/* RT-safety probe for tests: a function the callback calls on entry (1) and exit (0), when set
   (a test's allocation counter marks the thread). NULL: none */
typedef void (*zynmod_rt_probe_fn)(int entering);
void zynmod_set_rt_probe(zynmod_rt_probe_fn fn);

#ifdef __cplusplus
}
#endif

#endif
