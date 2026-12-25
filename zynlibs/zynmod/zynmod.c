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
 * from the JACK transport (zynseq is the timebase master), once per cycle.
 *
 * MPE expanders (docs/zynmod.md "MPE expander"): per cycle, an expander first reads its input
 * (an instrument chain's MIDI) and runs its allocator over the whole cycle: the note events for
 * its member channels, the voice events (frames) its poly modulators take, the voices' incoming
 * expression. Per chunk it then follows its voices' timeline (gates, the newest voice, which
 * voices sound), its poly modulators render per voice (their outputs' reductions for mono
 * targets), and after the mono targets it renders its per-voice targets per sounding voice and
 * adds the expression events (every ZYNMOD_EP_STEP frames when the value changed, at a note on,
 * at an incoming change). At the cycle's end the events go to its output in frame order, causal
 * per member channel (x_order: at one frame the note and passed events in the input's order, a
 * voice's expression right before its channel's last note on, other expression after them). */

#define _GNU_SOURCE
#include "zynmod.h"

#include "../zyntpi/tpi.h"

#include "zynmod_zm.h"
#include "zynmod_arp.h"
#include "mpe_decode.h"
#include "mpe_encode.h"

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

enum { SRC_CV = 0, SRC_ZM = 1, SRC_REDUCED = 2 /* (table only: a poly source's max, sum or mean) */ };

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

enum { TGT_CV = 0, TGT_TPI = 1, TGT_ZM = 2, TGT_MPE = 3 };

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
    int exp, dim, cc;       /* TGT_MPE: an expander's per-voice dimension */
    uint32_t param_id;      /* TGT_MPE, dim ZYNMOD_MPE_PARAM: the CLAP parameter's id */
} tgt_cfg;

/* A ZM modulator */
typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    int kind;               /* ZYNMOD_ZM_* */
    int midi;               /* its MIDI input slot, -1 */
    int exp;                /* the expander whose voices it follows (poly), -1: mono */
} zm_cfg;

/* A MIDI input port midi_in_N */
typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    jack_port_t* port;
    char name[128];
} midi_cfg;

/* An MPE expander: its input and output ports */
typedef struct {
    int used;
    uint32_t zombie_gen;
    int removed;
    jack_port_t* in_port;
    jack_port_t* out_port;
    char in_name[128], out_name[128];
    int connected;          /* the output's connections at the last check */
    uint32_t conn_gen_seen; /* exp_conn_gen at the last check */
} exp_cfg;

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
    int reduce;             /* ZYNMOD_REDUCE_*: a poly source to a mono target */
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
    int kind;               /* SRC_CV, SRC_ZM, SRC_REDUCED */
    int16_t zm, output;     /* SRC_ZM: index into table.zm, the output */
    int16_t poly;           /* SRC_ZM of a modulator following an expander: per-voice values (pvbuf) */
    int16_t pslot;          /* poly: its per-voice rows (slot - ZYNMOD_MAX_CV_IN) */
    int16_t exp;            /* poly: the expander (index into table.exp) */
    int16_t rbase;          /* SRC_REDUCED: the poly source (index into table.src), its reduction */
    int16_t reduce;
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
    int kind;               /* TGT_CV, TGT_TPI, TGT_ZM, TGT_MPE */
    uint32_t control;       /* TGT_TPI: the control index, ZYNMOD_TPI_* flags */
    uint32_t tflags;
    int16_t exp;            /* TGT_MPE: the expander (index into table.exp) */
} t_tgt;

/* A ZM modulator in the table, in dependency order */
typedef struct {
    uint16_t slot;
    uint32_t epoch;
    int kind;
    int16_t midi;                   /* index into table.midi, -1 */
    int16_t out_src[ZYNMOD_ZM_OUTPUTS];   /* its outputs' sources (table.src), -1: not configured */
    int16_t ptgt[ZYNMOD_ZP_COUNT];  /* its parameters' targets (table.tgt), -1: the plain parameter */
    int16_t exp;                    /* poly: the expander whose voices it follows (table.exp), -1 */
    int16_t red[ZYNMOD_ZM_OUTPUTS][3];    /* poly: its outputs' max, sum and mean rows (table.src), -1 */
} t_zm;

/* An MPE expander in the table: its ports, its per-voice dimensions (the fixed three, then CCs of
   its targets) and their targets */
typedef struct {
    uint16_t slot;
    uint32_t epoch;
    jack_port_t* in_port;
    jack_port_t* out_port;
    int n_dims;
    int8_t dim[ZYNMOD_MPE_DIMS];    /* ZYNMOD_MPE_* */
    uint8_t cc[ZYNMOD_MPE_DIMS];
    int16_t tgt[ZYNMOD_MPE_DIMS];   /* its target (table.tgt), -1: none (the incoming value alone) */
    int n_params;                   /* its per-voice parameter targets (the note ring's PARAM records) */
    uint32_t param_id[ZYNMOD_MPE_PARAMS];
    int16_t ptgt[ZYNMOD_MPE_PARAMS];    /* (table.tgt) */
} t_exp;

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

#define N_ROWS (ZYNMOD_MAX_SOURCES + ZYNMOD_MAX_REDUCED)

typedef struct table {
    struct table* next;     /* the retired list */
    uint32_t gen;
    int n_src, n_tgt, n_bind, n_area, n_zm, n_midi, n_exp;
    int n_red;              /* reduced rows, after the sources: src[n_src .. n_src + n_red - 1] */
    t_src src[N_ROWS];
    t_tgt tgt[ZYNMOD_MAX_TARGETS];  /* the CV targets, then each area's ring targets, then ZM parameters */
    t_bind bind[ZYNMOD_MAX_BINDINGS];
    t_area area[ZYNMOD_MAX_AREAS];
    t_zm zm[ZYNMOD_MAX_ZM];         /* in dependency order */
    t_midi midi[ZYNMOD_MAX_MIDI_IN];
    t_exp exp[ZYNMOD_MAX_EXPANDERS];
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
static exp_cfg exps[ZYNMOD_MAX_EXPANDERS];
static _Atomic uint32_t exp_epoch[ZYNMOD_MAX_EXPANDERS];
static _Atomic uint32_t exp_mcm_req[ZYNMOD_MAX_EXPANDERS];   /* bumped: send the MCM (configuration side) */
static _Atomic uint32_t zm_epoch[ZYNMOD_MAX_ZM];
static _Atomic uint32_t src_epoch[ZYNMOD_MAX_SOURCES];
static _Atomic uint32_t tgt_epoch[ZYNMOD_MAX_TARGETS];
static _Atomic uint32_t area_epoch[ZYNMOD_MAX_AREAS];
static _Atomic int area_edge[ZYNMOD_MAX_AREAS];    /* the order edge exists (configuration side sets it) */
static jack_port_t* order_out = NULL;
static char order_out_name[128] = "";
static _Atomic uint32_t graph_seq = 0;             /* JACK connections changed (a notification) */
static _Atomic uint64_t exp_out_uuid[ZYNMOD_MAX_EXPANDERS];  /* an expander's output port (0: none) */
static _Atomic uint32_t exp_conn_gen[ZYNMOD_MAX_EXPANDERS];  /* bumped: its output got connected (a notification) */
static uint32_t graph_seen = 0;                    /* the configuration side checked the edges at */
static uint32_t exp_graph_seen = 0;                /* ... and the expanders' output connections */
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
static adouble exp_par[ZYNMOD_MAX_EXPANDERS][ZYNMOD_EP_COUNT];    /* expander parameters (fast path) */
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
    double held_off;          /* ZYNMOD_TPI_MOD: the base the last offsets were taken from */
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

/* Clip lanes (zynlanes.h, docs/zynmod.md "Clip lanes"): zynseq's ring of note-on records. The callback keeps
   the records of this cycle and the last one ([lr_prev, lr_end)); a record is matched (per Lanes modulator:
   a bit per ZM slot) to the note-on the modulator sees at its frame, or a period later; the last cycle's are
   released at the next cycle's start (unmatched ones of a modulator's channel are its misses) */
/* An attachment: the ring and the cursor the configuration side claimed on it (zynring.h v2), a generation. The
   configuration side fills a fresh one of a small pool per change and publishes it; the callback copies it at once */
typedef struct {
    zynlanes_ring* ring;
    int cursor;
    uint32_t gen;
} lane_att;
#define LANE_ATT_POOL 8
static lane_att lane_att_pool[LANE_ATT_POOL];
static uint32_t lane_att_gen;                          /* the configuration side's (cfg_lock) */
static lane_att lane_cfg = {NULL, -1, 0};               /* the configuration side's current attachment */
static _Atomic(const lane_att*) lane_att_req = NULL;    /* the published one */
static _Atomic uint32_t lane_att_ack;                   /* the generation the callback took last */
static zynlanes_ring* lr_ring = NULL;                  /* the callback's */
static int lr_cursor = -1;                             /* its cursor */
static uint32_t lr_gen;                                /* its attachment's generation */
static atomic_uint offline_seq;                        /* odd while an offline cycle runs (on another thread
                                                          maybe), +2 per cycle */
static _Atomic uint32_t lr_resumed;                    /* the callback found its cursor evicted (records lost) */
static uint32_t lr_prev, lr_cur, lr_end;               /* the last cycle's records, this cycle's, the end */
static uint32_t lr_nframes_prev, lr_nframes;           /* the last cycle's period, this one's */
static uint32_t lr_matched[ZYNLANES_RING_SIZE];        /* a bit per ZM slot */
static _Atomic uint64_t ls_matched[ZYNMOD_MAX_ZM], ls_unmatched[ZYNMOD_MAX_ZM], ls_misses[ZYNMOD_MAX_ZM];
static _Atomic uint32_t ls_followed[ZYNMOD_MAX_ZM];
/* The parents' curves (ZYNMOD_EP_TOOL_NOTES): zynseq's note-on records copied while an expander follows them (a
   MIDI tool's note may start long after its parent's record left the ring), their note-on beats */
#define LANE_CACHE 16
static struct {
    uint32_t id;
    uint64_t frame;             /* the note-on's frame (64-bit) */
    double beat;                /* its beat (NAN until the cycle's transport is known) */
    zynlanes_record rec;
} lane_cache[LANE_CACHE];
static uint32_t lane_cache_n;
static int lanes_follow;        /* an expander of the table follows parents (this cycle) */
static _Atomic int32_t ls_bip[ZYNMOD_MAX_ZM];

/* The router's output rings (zyncore zmop_get_out_ring(), zynring.h v2 zynring_midi records: the events of a
   chain's zmop with their note ids), read by an expander (zynmod_expander_set_ring) or a MIDI input
   (zynmod_midi_in_set_ring). A link: the configuration side claims a cursor and publishes an attachment from a
   small pool (as the clip lanes ring's), the callback copies it at its cycle's start and acks; the old cursor is
   given back after the ack (offline: once no offline cycle runs) */
typedef struct {
    zynring* ring;
    int cursor;
    int mode;           /* ZYNMOD_RING_* */
    uint32_t gen;
} ring_att;
#define RING_ATT_POOL 4
typedef struct {
    /* the configuration side's (cfg_lock) */
    ring_att pool[RING_ATT_POOL];
    uint32_t gen;
    ring_att cfg;
    _Atomic(const ring_att*) req;
    _Atomic uint32_t ack;
    /* the callback's */
    zynring* ring;
    int cursor;
    int mode;
    uint32_t cgen;
    /* its counters (the callback's) */
    _Atomic uint32_t resumed;
    _Atomic uint64_t read, stale;
} ring_link;
static ring_link x_link[ZYNMOD_MAX_EXPANDERS];
static ring_link m_link[ZYNMOD_MAX_MIDI_IN];
/* The expanders' note rings (N3, the CLAP output mode; zynmod_expander_set_note_ring): the configuration side's own
   mapping of the shared memory, published to the callback by a generation; the callback takes it at each cycle's
   start (nrings_cycle: every slot, also one no table runs) and acks, so the old mapping goes once it is acked */
typedef struct {
    /* the configuration side's (cfg_lock) */
    void* mem;
    size_t size;
    uint32_t gen;
    _Atomic(zynring*) req;
    _Atomic uint32_t req_gen, ack;
    /* the callback's */
    zynring* ring;
    uint32_t cgen;
} note_ring;
static note_ring x_nring[ZYNMOD_MAX_EXPANDERS];
/* The cycle's first frame (64 bit), for the rings' records (their 32-bit frames) */
static uint64_t x_frame0;
static int link_set_locked(ring_link* lk, zynring* r, int mode);
static void nring_set_locked(int slot, void* mem, size_t size);

/* A ring link's records of this cycle (the router ran first): [read index, the first of a later cycle); a record of an
   earlier cycle is at frame 0 (counted stale). fn gets each; the records taken are released */
static uint32_t ring_cycle_end(const ring_link* lk, uint32_t nframes, uint32_t* begin) {
    uint32_t i = zynring_read_index(lk->ring, lk->cursor), end = zynring_written(lk->ring);
    *begin = i;
    for (; i != end; ++i) {
        const zynring_midi* r = (const zynring_midi*)zynring_at(lk->ring, i);
        if (zynring_frame_offset(r->frame, (uint32_t)x_frame0) >= (int32_t)nframes)
            break;
    }
    return i;
}

static inline uint32_t ring_rec_frame(ring_link* lk, const zynring_midi* r, uint32_t nframes) {
    int32_t o = zynring_frame_offset(r->frame, (uint32_t)x_frame0);
    if (o < 0) {
        atomic_fetch_add_explicit(&lk->stale, 1, memory_order_relaxed);
        return 0;
    }
    return o < (int32_t)nframes ? (uint32_t)o : nframes - 1;
}


/* An MPE expander's callback state (survives swaps; reset with a new epoch) */
#define XV ZYNMOD_ZM_MAX_VOICES
#define X_MAX_VEV 512           /* voice events per cycle */
#define X_MAX_XC 512            /* incoming expression changes per cycle */
#define X_OQ 8                  /* notes per voice awaiting their note end (more: the oldest forgotten) */
#define X_ENDQ 256              /* note ends queued per expander (zynmod_expander_note_end) */
enum { XD_PITCH = 0, XD_PRESSURE = 1, XD_TIMBRE = 2, XD_IN = 3 };   /* the incoming dimensions */
typedef struct {
    uint32_t frame;         /* in the cycle */
    uint8_t cls;            /* 0 note offs and passed events, 1 expression, 2 note ons, 3 a note ring's record only
                               (expression, PARAM: after its channel's note on at that frame) */
    uint8_t size;
    uint8_t data[3];        /* (cls 3: data[0] the member channel) */
    const uint8_t* ext;     /* a longer event passed on (the input buffer's, valid in the cycle) */
    uint32_t seq;           /* the order it was made in (note and passed events: the input's order) */
    uint32_t key;           /* its place at its frame (x_order) */
    /* the note ring (N3, the CLAP output mode): X_RING_* and the record's id, parent, flags, key and data */
    uint8_t ring;
    uint8_t rflags;
    uint8_t rkey;
    uint32_t id, parent;
    uint8_t rdata[8];
} x_out_ev;
enum { X_RING_NONE = 0,     /* the port only */
       X_RING_NOTE = 1,     /* the port, and a note record (its copy) */
       X_RING_ONLY = 2 };   /* a record only (cls 3) */
typedef struct {
    uint32_t frame;
    uint8_t voice, dim;
    double value;
} x_change_ev;
/* A ring record waiting for its port event (pair mode) */
#define X_PEND 128
typedef struct {
    uint64_t frame;
    uint32_t id;
    uint8_t on, chan, key;
} x_pend;
_Static_assert((int)XD_PITCH == (int)MPE_DIM_PITCH && (int)XD_PRESSURE == (int)MPE_DIM_PRESSURE &&
                   (int)XD_TIMBRE == (int)MPE_DIM_TIMBRE && (int)XD_IN == (int)MPE_DIMS,
               "the incoming dimensions: zynmpe's");
_Static_assert((int)XD_PITCH == (int)ZYNRING_EXPR_PITCH && (int)XD_PRESSURE == (int)ZYNRING_EXPR_PRESSURE &&
                   (int)XD_TIMBRE == (int)ZYNRING_EXPR_TIMBRE,
               "the incoming dimensions: zynring's expression kinds");
typedef struct {
    uint32_t epoch;
    int init;
    zm_allocator alloc;
    int voices, legato, retrigger;  /* the allocator's configuration */
    mpe_decoder dec;        /* the input (zynmpe): its zones (the mode's, an MCM's, the router's marks), its channels'
                               bend ranges, its channels' and zone masters' expression now (a new note's voice
                               starts with them: replayed) */
    mpe_encoder enc;        /* the output (zynmpe): the note sounding on each member channel, the setup served last
                               (exp_mcm_req's value), the bend setup last set */
    uint32_t v_parent[XV];  /* each voice's note's parent (a MIDI tool's note: ZM Arp's, Anton's), 0 none */
    uint8_t v_flags[XV];    /* each voice's note's record flags (ZYNRING_MIDI_*: REPLAY ...) */
    int8_t v_pvoice[XV];    /* the voice playing that parent in this expander when the note started (its life: until
                               the parent's voice ends), -1 none (a parent not played here: ZM Arp's held keys) */
    /* note ends (ZYNMOD_EP_NOTE_ENDS, zynmod_expander_note_end): per voice the keys of the notes sent on its member
       channel without an end yet, oldest first (the newest: the voice's own note while it plays) */
    uint8_t oq_key[XV][X_OQ];
    uint8_t oq_n[XV];
    uint8_t v_end_held[XV]; /* the voice's own note ended while its key was held: it ends at its note off */
    uint8_t v_ended[XV];    /* the timeline: a released voice ended (its modulation stops), until its next note on */
    uint8_t v_end_at_off[XV];   /* the timeline: the voice's next note off ends it (v_end_held at the off) */
    /* the voices' timeline (the chunks follow the cycle's voice events) */
    int vstate[XV], vchan[XV], last_voice;
    uint64_t vrel[XV];      /* the frame its gate closed */
    double in_val[XV][XD_IN];   /* each voice's incoming expression */
    int last_sent[XV][ZYNMOD_MPE_DIMS];   /* the last value sent per voice and dimension, -1: none */
    /* the CLAP output mode (N3: a note ring with a live reader): on this cycle; per voice the id of the note sounding on
       its member channel (its note off's record), the voices' note ids and keys at each frame of the chunk (the
       timeline's: expression records by id), the last UMP value (quantised) and PARAM offset sent */
    int clap;
    uint32_t v_out_id[XV];
    uint32_t vid_t[XV];
    uint8_t vkey_t[XV];
    uint32_t cid[XV][ZYNMOD_CHUNK];
    uint8_t ckey[XV][ZYNMOD_CHUNK];
    int64_t last_ump[XV][ZYNMOD_MPE_DIMS];       /* -1 none */
    double last_param[XV][ZYNMOD_MPE_PARAMS];    /* NAN none */
    uint64_t next_step;     /* the next update frame (a multiple of the step) */
    /* the cycle */
    zm_vev_at vev[X_MAX_VEV];
    int n_vev, vev_pos;
    x_change_ev xc[X_MAX_XC];
    int n_xc, xc_pos;
    x_out_ev out[ZYNMOD_MPE_EVENTS];
    int n_out;
    uint32_t seq;
    /* pair mode (ZYNMOD_RING_PAIR): the ring's note on / off records of this cycle and the last ones, not paired
       yet (their 64-bit frames) */
    x_pend pend[X_PEND];
    int n_pend;
    /* the chunk */
    zm_vev_at cvev[X_MAX_VEV];
    int n_cvev;
    uint8_t gate[XV][ZYNMOD_CHUNK], act[XV][ZYNMOD_CHUNK], force[XV][ZYNMOD_CHUNK], last_v[ZYNMOD_CHUNK];
    uint32_t active;        /* voices to render in the chunk (sounding, or the newest) */
    uint32_t sounding;      /* voices with expression in the chunk */
} rt_exp_state;
static rt_exp_state rt_exp[ZYNMOD_MAX_EXPANDERS];
/* Its counters (written by the callback) */
static _Atomic uint64_t xs_events_in[ZYNMOD_MAX_EXPANDERS], xs_notes_in[ZYNMOD_MAX_EXPANDERS],
    xs_events_out[ZYNMOD_MAX_EXPANDERS], xs_expr_out[ZYNMOD_MAX_EXPANDERS], xs_dropped[ZYNMOD_MAX_EXPANDERS],
    xs_steals[ZYNMOD_MAX_EXPANDERS];
static _Atomic uint32_t xs_mcm[ZYNMOD_MAX_EXPANDERS], xs_seen[ZYNMOD_MAX_EXPANDERS];
static _Atomic uint64_t xs_paired[ZYNMOD_MAX_EXPANDERS], xs_standins[ZYNMOD_MAX_EXPANDERS];
/* ring mode: port events that weren't the ring's (another source into the expander's port) */
static _Atomic uint64_t xs_port_extra[ZYNMOD_MAX_EXPANDERS];
/* note ends (zynmod_expander_note_end): the counters, the queue (multi-producer: a slot claimed by CAS on its write
   index, published by its sequence; the callback reads in order up to the first slot not published yet) */
static _Atomic uint64_t xs_ends_in[ZYNMOD_MAX_EXPANDERS], xs_end_timeouts[ZYNMOD_MAX_EXPANDERS],
    xs_ends_unmatched[ZYNMOD_MAX_EXPANDERS], xs_ends_held[ZYNMOD_MAX_EXPANDERS], xs_ends_dropped[ZYNMOD_MAX_EXPANDERS],
    xs_ends_lost[ZYNMOD_MAX_EXPANDERS], xs_ended_time[ZYNMOD_MAX_EXPANDERS], xs_chokes[ZYNMOD_MAX_EXPANDERS],
    xs_rel_taken[ZYNMOD_MAX_EXPANDERS];
typedef struct {
    _Atomic uint32_t seq;   /* its write index + 1 once written */
    uint8_t chan, key, kind;
} x_end_ev;
static x_end_ev x_endq[ZYNMOD_MAX_EXPANDERS][X_ENDQ];
static _Atomic uint32_t x_endq_w[ZYNMOD_MAX_EXPANDERS], x_endq_r[ZYNMOD_MAX_EXPANDERS];
/* The MCM request the callback served last (exp_mcm_req's value; != it: one pending) */
static _Atomic uint32_t xs_mcm_served[ZYNMOD_MAX_EXPANDERS];
static _Atomic int32_t xs_voices[ZYNMOD_MAX_EXPANDERS], xs_mpe[ZYNMOD_MAX_EXPANDERS];
static _Atomic int32_t xs_note[ZYNMOD_MAX_EXPANDERS][XV], xs_state[ZYNMOD_MAX_EXPANDERS][XV];
/* the voices' note ids, parents and record flags (zynmod_expander_info, ABI 18); note ons with a parent, with REPLAY */
static _Atomic uint32_t xs_vid[ZYNMOD_MAX_EXPANDERS][XV], xs_vparent[ZYNMOD_MAX_EXPANDERS][XV];
static _Atomic uint8_t xs_vflags[ZYNMOD_MAX_EXPANDERS][XV];
static _Atomic uint64_t xs_parents_in[ZYNMOD_MAX_EXPANDERS], xs_replay_in[ZYNMOD_MAX_EXPANDERS];
/* N3: the note ring's records written (notes, expression, PARAMs) and dropped; ring input's expression records read,
   for no voice, PARAM records read; expression values clamped (+-48 semitones, 0..1) */
static _Atomic uint64_t xs_rnotes[ZYNMOD_MAX_EXPANDERS], xs_rexpr[ZYNMOD_MAX_EXPANDERS],
    xs_rparams[ZYNMOD_MAX_EXPANDERS], xs_rdropped[ZYNMOD_MAX_EXPANDERS], xs_expr_in[ZYNMOD_MAX_EXPANDERS],
    xs_expr_unknown[ZYNMOD_MAX_EXPANDERS], xs_params_in[ZYNMOD_MAX_EXPANDERS], xs_expr_clamped[ZYNMOD_MAX_EXPANDERS];
static _Atomic int32_t xs_rlive[ZYNMOD_MAX_EXPANDERS];
/* Offline: an expander's input queued for the next cycle, its output of the last one */
typedef struct {
    uint32_t frame;
    uint8_t size;
    uint8_t data[3];
    uint8_t flags;          /* ZYNRING_MIDI_* (as a ring record's) */
    uint32_t id;            /* its note id, 0 none */
    uint32_t parent;        /* its parent's id (a MIDI tool's note), 0 none */
    int zmip;               /* its source input (a ring record's), -1 none */
} off_xev;
static off_xev off_xin[ZYNMOD_MAX_EXPANDERS][ZYNMOD_MPE_IN_EVENTS];
static int off_xin_n[ZYNMOD_MAX_EXPANDERS];
static off_xev off_xout[ZYNMOD_MAX_EXPANDERS][ZYNMOD_MPE_EVENTS];
static int off_xout_n[ZYNMOD_MAX_EXPANDERS];
#define OFF_CAPTURE 16         /* (a MIDI note's eleven outputs and more) */
static int off_cap_slot[OFF_CAPTURE] = {-1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1};
static double* off_cap[OFF_CAPTURE];        /* [XV][offline_max_frames] */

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
    double jump;            /* this cycle's relocation: the new beat - the predicted one (0: none) */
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
static double nbuf[N_ROWS][ZYNMOD_CHUNK];
static int nvalid[N_ROWS];
/* ... for bindings in "set" mode, if not the same (-1): a Lanes output without its note's curve (zm_state.lane_set_fv) */
static int nsvalid[N_ROWS];
static zynmod_range zm_ranges[N_ROWS];
static const double* rows[N_ROWS];         /* nbuf's rows (a voice's: rows_v) */
/* Poly sources (ZM outputs of modulators following an expander): their values per voice, the first
   sample with a value per voice */
#define N_PSLOTS (ZYNMOD_MAX_SOURCES - ZYNMOD_MAX_CV_IN)
static double pvbuf[N_PSLOTS][ZYNMOD_ZM_MAX_VOICES][ZYNMOD_CHUNK];
static int pvvalid[N_PSLOTS][ZYNMOD_ZM_MAX_VOICES];
static int pvsvalid[N_PSLOTS][ZYNMOD_ZM_MAX_VOICES];   /* as nsvalid, per voice */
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
                         const double* const* nb, const zynmod_range* const* ranges, const int* fv, const int* sfv,
                         uint32_t n, double* vals, double* pos_last, double* base_last) {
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
                if (sfv && sfv[b->src] >= 0 && (int)i < sfv[b->src])
                    continue;   /* (a Lanes output without its note's curve: the target's rest) */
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
    const double* nrows[ZYNMOD_MAX_CV_IN];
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
        nrows[j] = nb[j];
    }
    double pos, bv, v;
    render_chunk(&tg, bs, dep, base, value2pos(map, tg.range, base), nrows, rs, NULL, NULL, 1, &v, &pos, &bv);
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
            /* (a modulation target: its RELEASE ends the offset, the value was never changed) */
            double base = tg->n_set && st->have ? st->base : ad_load(&base_v[tg->slot]);
            if (!(tg->tflags & ZYNMOD_TPI_MOD))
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
        /* a modulation target (ZYNMOD_TPI_MOD: CLAP's PARAM_MOD): the offsets from the parameter's own value (the
           base), a MOD at the first frame and one ramped to the last (as SET and RAMP), the value left alone */
        int mod = (tg->tflags & ZYNMOD_TPI_MOD) != 0;
        uint16_t kset = mod ? TPI_MOD : TPI_SET;
        double off = mod ? ad_load(&base_v[tg->slot]) : 0.0;
        if (tg->tflags & ZYNMOD_TPI_DISCRETE) {
            if (force)
                rec_add(&n, f, 0, kset, 0, tg->control, (float)(st->c_first - off), 0);
            for (uint32_t i = 0; i < st->n_steps; ++i)
                if (!force || st->step_frame[i] > 0)
                    rec_add(&n, f, (int32_t)st->step_frame[i], kset, 0, tg->control, (float)(st->step_val[i] - off), 0);
        } else if (force || st->c_first != st->held || st->c_last != st->c_first || (mod && off != st->held_off)) {
            rec_add(&n, f, 0, kset, 0, tg->control, (float)(st->c_first - off), 0);
            if (st->c_last != st->c_first && dur_us)
                rec_add(&n, f, 0, mod ? TPI_MOD : TPI_RAMP, (!mod && (tg->tflags & ZYNMOD_TPI_LOG)) ? TPI_LOG : 0,
                        tg->control, (float)(st->c_last - off), dur_us);
        }
        st->held_off = off;
        st->held = st->c_last;
        st->held_valid = 1;
        if (st->settle > 0)
            st->settle -= nframes;
    }
    rec_flush(ar, n);
}

static void x_release_removed(const table* old, const table* t, uint32_t nframes);

static void take_pending(uint32_t f0, uint32_t nframes) {
    table* t = atomic_exchange_explicit(&pending, NULL, memory_order_acq_rel);
    if (!t)
        return;
    table* old = current;
    if (old) {
        release_removed(old, t, f0, nframes);
        x_release_removed(old, t, nframes);
    }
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
    rt_tp.jump = 0.0;
    if (rolling && bbt) {
        rt_tp.bpm_bbt = bpm_t * factor;
        double err = T - pred;
        if (!rt_tp.init || !(rt_tp.rolling && rt_tp.bbt) || fabs(err) > TP_JUMP) {
            beat = T;
            if (rt_tp.init)
                rt_tp.jump = T - pred;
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
        ring_link* lk = &m_link[mi->slot];
        if (lk->ring) {
            /* the router's output ring (this cycle's records, their ids); the port only orders the clients */
            uint32_t i, end = ring_cycle_end(lk, nframes, &i);
            for (; i != end; ++i) {
                const zynring_midi* r = (const zynring_midi*)zynring_at(lk->ring, i);
                atomic_fetch_add_explicit(&lk->read, 1, memory_order_relaxed);
                uint8_t st = r->data[0];
                if (n >= ZYNMOD_MIDI_EVENTS || r->size < 2 || st < 0x80 || st >= 0xF0 || (r->flags & ZYNRING_MIDI_DERIVED))
                    continue;
                zm_midi_ev* e = &rt_midi_ev[k][n++];
                e->frame = ring_rec_frame(lk, r, nframes);
                e->status = st;
                e->d1 = r->data[1];
                e->d2 = r->size > 2 ? r->data[2] : 0;
                e->flags = r->flags;
                e->id = r->id;
            }
            zynring_release(lk->ring, lk->cursor, i);
        } else if (mi->port) {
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
                e->flags = 0;
                e->id = 0;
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
    render_chunk(tg, &t->bind[tg->b0], &dep[tg->b0], base[k], base_pos[k], rows, ranges, nvalid, nsvalid, n, vals, &pos,
                 &bv);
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

/* ---------------------------------------------------------------------------------------------
 * MPE expanders: the callback (docs/zynmod.md "MPE expander")
 * ------------------------------------------------------------------------------------------- */

#define X_TIMBRE_CC 74
#define X_TIMBRE_REST (64.0 / 127.0)    /* CC74's resting value (MPE: 64) */
#define X_RELEASE_VEL 64                /* a note off's velocity without one (steals, all notes off) */

static inline double x_par(int slot, int p) {
    return ad_load(&exp_par[slot][p]);
}

/* The resting value of an incoming dimension: its deviation from it is added to the modulation */
static inline double x_rest(int in_dim) {
    return in_dim == XD_TIMBRE ? X_TIMBRE_REST : 0.0;
}

static x_out_ev* x_out(rt_exp_state* x, int slot, uint32_t f, int cls, const uint8_t* d, uint32_t size,
                       const uint8_t* ext) {
    if (x->n_out >= ZYNMOD_MPE_EVENTS) {
        atomic_fetch_add_explicit(&xs_dropped[slot], 1, memory_order_relaxed);
        return NULL;
    }
    x_out_ev* e = &x->out[x->n_out++];
    e->frame = f;
    e->cls = (uint8_t)cls;
    e->seq = x->seq++;
    e->ext = ext;
    e->ring = X_RING_NONE;
    e->size = (uint8_t)(size > 255 ? 255 : size);
    if (ext) {
        /* (a long event: its size in data, 24 bits) */
        e->size = 0;
        e->data[0] = (uint8_t)(size & 0xFF);
        e->data[1] = (uint8_t)((size >> 8) & 0xFF);
        e->data[2] = (uint8_t)((size >> 16) & 0xFF);
    } else {
        e->data[0] = size > 0 ? d[0] : 0;
        e->data[1] = size > 1 ? d[1] : 0;
        e->data[2] = size > 2 ? d[2] : 0;
    }
    return e;
}

static inline x_out_ev* x_out3(rt_exp_state* x, int slot, uint32_t f, int cls, uint8_t a, uint8_t b, uint8_t c,
                               int size) {
    uint8_t d[3] = {a, b, c};
    return x_out(x, slot, f, cls, d, (uint32_t)size, NULL);
}

/* The CLAP output mode: a note ring's record only (cls 3: expression or a PARAM, after its channel's note on at its
   frame), for the note id on member channel ch, the sounding key; flags ZYNRING_MIDI_UMP or _PARAM, 8 data bytes */
static x_out_ev* x_out_rec(rt_exp_state* x, int slot, uint32_t f, uint8_t ch, uint8_t key, uint32_t id, uint8_t flags,
                           const uint8_t* data) {
    uint8_t d[1] = {ch};
    x_out_ev* e = x_out(x, slot, f, 3, d, 0, NULL);
    if (!e)
        return NULL;
    e->data[0] = ch & 0x0F;
    e->ring = X_RING_ONLY;
    e->rflags = flags;
    e->rkey = key & 0x7F;
    e->id = id;
    e->parent = 0;
    memcpy(e->rdata, data, 8);
    return e;
}

static inline void x_vev(rt_exp_state* x, uint32_t f, const zm_voice_event* e) {
    if (x->n_vev >= X_MAX_VEV)
        return;
    x->vev[x->n_vev].frame = f;
    x->vev[x->n_vev].ev = *e;
    x->n_vev++;
}

static inline void x_vev_pressure(rt_exp_state* x, uint32_t f, int v, double p) {
    zm_voice_event e;
    memset(&e, 0, sizeof e);
    e.kind = ZM_VEV_PRESSURE;
    e.voice = (uint8_t)v;
    long q = lrint(p * 127.0);
    e.value = (uint8_t)(q < 0 ? 0 : (q > 127 ? 127 : q));
    x_vev(x, f, &e);
}

/* A voice's incoming expression for the MIDI note modulator's bend, pressure and timbre outputs: dim an
   XD_* (the same order as ZM_XD_*), master: an MPE input's master channel; bend in semitones over
   range (the member channels' bend range: +-1) */
static inline void x_vev_expr(rt_exp_state* x, uint32_t f, int v, int dim, int master, double value, double range) {
    zm_voice_event e;
    memset(&e, 0, sizeof e);
    e.kind = ZM_VEV_EXPR;
    e.voice = (uint8_t)v;
    e.dim = (uint8_t)(dim + (master ? ZM_XD_MASTER : 0));
    e.x = dim != XD_PITCH ? value : (range > 0.0 ? value / range : 0.0);
    x_vev(x, f, &e);
}

/* The zone of an MPE input channel (0 lower, 1 upper): its master's, a member's by the zones' member channels */
static inline int x_zone_of(const rt_exp_state* x, int c) {
    return mpe_zones_zone_of(&x->dec.zones, (uint8_t)c);
}

/* An MPE input's master channel expression (zone: 0 lower, 1 upper; kept by the decoder: a new note's voice starts
   with it): the master part of every voice whose last note is of the zone */
static void x_master_expr(rt_exp_state* x, int slot, uint32_t f, int zone, int dim, double value) {
    for (int v = 0; v < x->voices; ++v)
        if (x_zone_of(x, x->alloc.v_key[v] >> 7) == zone)
            x_vev_expr(x, f, v, dim, 1, value, x_par(slot, ZYNMOD_EP_IN_MPE_BEND_RANGE));
}

static inline void x_change(rt_exp_state* x, uint32_t f, int v, int dim, double value) {
    if (x->n_xc >= X_MAX_XC)
        return;
    x_change_ev* c = &x->xc[x->n_xc++];
    c->frame = f;
    c->voice = (uint8_t)v;
    c->dim = (uint8_t)dim;
    c->value = value;
}

/* A ring record's MPE marks (the router knows its device's zones, zmip_set_mpe_zones): a master channel's message
   makes its zone known; a member's message its channel a member (auto and MPE modes; plain mode ignores them) */
static void x_ring_roles(rt_exp_state* x, int slot, int c, uint32_t flags) {
    if (!(flags & ZYNRING_MIDI_MPE) || (int)x_par(slot, ZYNMOD_EP_INPUT) == 1)
        return;
    mpe_zones_mark(&x->dec.zones, (uint8_t)c, (flags & ZYNRING_MIDI_MASTER) != 0);
}

/* The input's zones of its mode (ZYNMOD_EP_INPUT 1..4: plain, lower, upper, both; 0 auto: as they are, an MCM sets
   them) */
static void x_input_mode(rt_exp_state* x, int mode) {
    if (mode >= 1 && mode <= 4)
        mpe_zones_set_mode(&x->dec.zones, mode - 1);
    x->dec.zones.learn = mode == 0;
}

static void x_configure(rt_exp_state* x, int slot) {
    double nv = x_par(slot, ZYNMOD_EP_VOICES);
    int voices = nv >= 1.0 ? (int)lrint(nv) : 1;
    if (voices > ZYNMOD_MPE_MAX_VOICES)
        voices = ZYNMOD_MPE_MAX_VOICES;
    x->voices = voices;
    mpe_encode_set_voices(&x->enc, voices);
    x->legato = x_par(slot, ZYNMOD_EP_LEGATO) != 0.0;
    x->retrigger = x_par(slot, ZYNMOD_EP_REPEAT) != 0.0;
    zm_alloc_init_poly(&x->alloc, x->voices,
                       (x->legato ? ZM_ALLOC_LEGATO : 0) | (x->retrigger ? ZM_ALLOC_RETRIGGER : 0));
    /* (the notes awaiting their ends are forgotten: the voices start over) */
    memset(x->oq_n, 0, sizeof x->oq_n);
    memset(x->v_end_held, 0, sizeof x->v_end_held);
    for (int v = 0; v < XV; ++v)
        x->v_pvoice[v] = -1;
}

static void x_reset(rt_exp_state* x, int slot) {
    memset(x, 0, sizeof *x);
    /* (the allocator gives stand-ins: the decoder none) */
    mpe_decode_init(&x->dec, 0, NULL, 0, x_par(slot, ZYNMOD_EP_IN_BEND_RANGE),
                    x_par(slot, ZYNMOD_EP_IN_MPE_BEND_RANGE));
    mpe_encode_init(&x->enc, 1);
    x_configure(x, slot);
    x_input_mode(x, (int)x_par(slot, ZYNMOD_EP_INPUT));
    for (int v = 0; v < XV; ++v) {
        x->v_pvoice[v] = -1;
        x->in_val[v][XD_TIMBRE] = X_TIMBRE_REST;
        for (int d = 0; d < ZYNMOD_MPE_DIMS; ++d) {
            x->last_sent[v][d] = -1;
            x->last_ump[v][d] = -1;
        }
        for (int p = 0; p < ZYNMOD_MPE_PARAMS; ++p)
            x->last_param[v][p] = NAN;
    }
    x->init = 1;
}

/* The allocator's voice events of an input event at frame f: the member channels' notes (a note
   off with its release velocity: the event's rvel, X_RELEASE_VEL for a steal), the voices' incoming
   expression at a note on (its channel's), the poly modulators' events */
/* A note sent on a voice's member channel awaits its end (note ends) */
static void x_oq_push(rt_exp_state* x, int v, uint8_t key) {
    if (x->oq_n[v] == X_OQ) {
        memmove(x->oq_key[v], x->oq_key[v] + 1, X_OQ - 1);
        x->oq_n[v]--;
    }
    x->oq_key[v][x->oq_n[v]++] = key & 0x7F;
}

static void x_note_events(rt_exp_state* x, int slot, uint32_t f, const zm_voice_event* ev, int k) {
    int choke = x_par(slot, ZYNMOD_EP_CHOKE) != 0.0;
    for (int j = 0; j < k; ++j) {
        const zm_voice_event* e = &ev[j];
        int v = e->voice;
        /* the member channel's messages (zynmpe: a note off, a legato return's, the choke, the note on) */
        mpe_msg m[MPE_ENC_MAX_VOICE_MSGS];
        int nm = mpe_encode_voice(&x->enc, e, choke, m);
        for (int i = 0; i < nm; ++i) {
            uint8_t type = m[i].data[0] & 0xF0;
            x_out_ev* o = x_out3(x, slot, f, type == 0x90 ? 2 : 0, m[i].data[0], m[i].data[1], m[i].data[2], m[i].size);
            if (v < XV && (type == 0x90 || type == 0x80)) {
                /* (the note ring: a note on with its note's id, a note off with the id of the note on its channel) */
                uint32_t id = type == 0x90 ? e->id : x->v_out_id[v];
                x->v_out_id[v] = type == 0x90 ? e->id : 0;
                if (o && id) {
                    o->ring = X_RING_NOTE;
                    o->id = id;
                    o->parent = type == 0x90 ? x->v_parent[v] : 0;
                    o->rflags = (uint8_t)((ZYNRING_ID_EXPANDER == (id >> ZYNRING_ID_ORIGIN_SHIFT & 7u) ? ZYNRING_MIDI_STANDIN
                                                                                                    : 0) |
                                          (type == 0x90 ? x->v_flags[v] & ZYNRING_MIDI_REPLAY : 0));
                    o->rkey = m[i].data[1] & 0x7F;
                }
            }
            if (type == 0xB0 && m[i].data[1] == 120)
                /* (all sound off: a NOTE_CHOKE of that voice for a port taking CLAP notes only, clapjack) */
                atomic_fetch_add_explicit(&xs_chokes[slot], 1, memory_order_relaxed);
        }
        if (e->kind == ZM_VEV_OFF || e->kind == ZM_VEV_KEYUP) {
            if (e->kind == ZM_VEV_OFF && e->steal)
                atomic_fetch_add_explicit(&xs_steals[slot], 1, memory_order_relaxed);
            if (e->kind == ZM_VEV_OFF && x->v_end_held[v]) {
                /* (its note ended while the key was held: the voice ends with its note off) */
                x->v_end_held[v] = 0;
                x->v_end_at_off[v] = 1;
                zm_alloc_end(&x->alloc, v);
            }
            x_vev(x, f, e);
        } else if (e->kind == ZM_VEV_ON) {
            int c = e->chan & 0x0F;
            double cv[XD_IN], mv[XD_IN];
            int zoned = mpe_decode_note_start(&x->dec, (uint8_t)c, cv, mv);
            for (int d = 0; d < XD_IN; ++d)
                x_change(x, f, v, d, cv[d]);
            if (e->releasing)
                atomic_fetch_add_explicit(&xs_rel_taken[slot], 1, memory_order_relaxed);
            x_oq_push(x, v, e->note);
            x->v_end_held[v] = 0;
            x_vev(x, f, e);
            /* the note model's aftertouch: its channel's pressure (a new note starts at 0) */
            if (e->legato || cv[XD_PRESSURE] > 0.0)
                x_vev_pressure(x, f, v, cv[XD_PRESSURE]);
            /* its bend, pressure and timbre outputs: its channel's, and its zone's master's now (replayed: the
               master's values apply to notes that start later too, as omx-clap's mpe_note_start) */
            for (int d = 0; d < XD_IN; ++d)
                x_vev_expr(x, f, v, d, 0, cv[d], x->dec.zones.bend_range[c]);
            for (int d = 0; zoned && d < XD_IN; ++d)
                x_vev_expr(x, f, v, d, 1, mv[d], x_par(slot, ZYNMOD_EP_IN_MPE_BEND_RANGE));
        }
    }
}

/* An input channel's expression (bend in semitones, pressure, CC74): kept for its next notes, and
   the voices playing its notes now follow it */
static void x_expression_in(rt_exp_state* x, uint32_t f, int c, int dim, double value) {
    for (int v = 0; v < x->voices; ++v) {
        int st = x->alloc.v_state[v];
        if ((st != ZM_VS_HELD && st != ZM_VS_SUSTAINED) || (x->alloc.v_key[v] >> 7) != c)
            continue;
        x_change(x, f, v, dim, value);
        if (dim == XD_PRESSURE)
            x_vev_pressure(x, f, v, value);
        x_vev_expr(x, f, v, dim, 0, value, x->dec.zones.bend_range[c]);
    }
}

_Static_assert(ZM_ID_STANDIN == ZYNRING_ID_EXPANDER << ZYNRING_ID_ORIGIN_SHIFT, "stand-ins: the expander's origin");

/* One input event at frame f, with its note id (0: none, the allocator gives a note on a stand-in and ends a note off's
   key's oldest note) and its ring flags (ZYNRING_MIDI_MPE / _MASTER: the router's zones). Plain input: every
   channel's notes get voices and every channel's bend, pressure and CC74 follow the voices of its notes. MPE input
   (the lower zone: channel 1 the master; the upper: channel 16): a master's messages go to the synth's master
   channel and to its zone's voices' master part (kept for later notes: replayed at their note on); the members' as
   plain. Other channel messages go to the output's master channel (1), system messages unchanged; the input's MCM
   is read (auto mode: channel 1 the lower zone, 16 the upper), its RPN/NRPN traffic kept (passed only from an MPE
   master) */
/* The per-source "Repeated key" overrides (zynmod_set_source_repeat), by zmip */
static _Atomic uint8_t src_repeat[ZYNMOD_REPEAT_SOURCES];

void zynmod_set_source_repeat(int zmip, int mode) {
    if (zmip < 0 || zmip >= ZYNMOD_REPEAT_SOURCES || mode < 0 || mode > ZYNMOD_REPEAT_RETRIGGER)
        return;
    atomic_store_explicit(&src_repeat[zmip], (uint8_t)mode, memory_order_relaxed);
}

int zynmod_get_source_repeat(int zmip) {
    if (zmip < 0 || zmip >= ZYNMOD_REPEAT_SOURCES)
        return -1;
    return atomic_load_explicit(&src_repeat[zmip], memory_order_relaxed);
}

static void x_input_event(rt_exp_state* x, int slot, uint32_t f, const uint8_t* d, uint32_t size, int may_ext,
                          uint32_t id, uint32_t parent, uint32_t flags, int zmip) {
    zm_voice_event ev[ZM_ALLOC_MAX_EVENTS];
    mpe_event de[MPE_DEC_MAX_EVENTS];
    atomic_fetch_add_explicit(&xs_events_in[slot], 1, memory_order_relaxed);
    if (!size)
        return;
    if (d[0] >= 0x80 && d[0] < 0xF0 && size >= 2)
        x_ring_roles(x, slot, d[0] & 0x0F, flags);
    /* zynmpe's decoder: notes (the ids as they came: the allocator gives stand-ins), the channels' and zone masters'
       expression, the zones' MCM and RPN 0, what to pass on */
    int pass;
    int n = mpe_decode(&x->dec, d, size, id, de, &pass);
    for (int i = 0; i < n; ++i) {
        const mpe_event* e = &de[i];
        uint8_t c = e->chan;
        int k;
        switch (e->kind) {
        case MPE_EV_NOTE_ON:
            atomic_fetch_add_explicit(&xs_notes_in[slot], 1, memory_order_relaxed);
            if (!id)
                atomic_fetch_add_explicit(&xs_standins[slot], 1, memory_order_relaxed);
            if (parent) {
                atomic_fetch_add_explicit(&xs_parents_in[slot], 1, memory_order_relaxed);
                if (flags & ZYNRING_MIDI_REPLAY)
                    atomic_fetch_add_explicit(&xs_replay_in[slot], 1, memory_order_relaxed);
            }
            {
                /* the source's "Repeated key" override (a ring record's zmip), else the chain's option */
                int rep = zmip >= 0 && zmip < ZYNMOD_REPEAT_SOURCES
                              ? atomic_load_explicit(&src_repeat[zmip], memory_order_relaxed) : ZYNMOD_REPEAT_CHAIN;
                int opts = x->alloc.options;
                if (rep == ZYNMOD_REPEAT_NEW_VOICE)
                    x->alloc.options &= ~ZM_ALLOC_RETRIGGER;
                else if (rep == ZYNMOD_REPEAT_RETRIGGER)
                    x->alloc.options |= ZM_ALLOC_RETRIGGER;
                k = zm_alloc_note_on_id(&x->alloc, c, e->note, e->velocity, id, ev);
                x->alloc.options = opts;
            }
            for (int j = 0; j < k; ++j)
                if (ev[j].kind == ZM_VEV_ON && ev[j].voice < XV) {
                    int v = ev[j].voice;
                    x->v_parent[v] = parent;
                    x->v_flags[v] = (uint8_t)flags;
                    /* the parent's voice here, if it plays in this expander (its life ends at its end) */
                    x->v_pvoice[v] = -1;
                    int follow = x_par(slot, ZYNMOD_EP_TOOL_NOTES) != 0.0;
                    for (int u = 0; parent && follow && u < x->voices; ++u) {
                        int su = x->alloc.v_state[u];
                        if (u != v && x->alloc.v_id[u] == parent && su != ZM_VS_IDLE && su != ZM_VS_ENDED)
                            x->v_pvoice[v] = (int8_t)u;
                    }
                }
            x_note_events(x, slot, f, ev, k);
            break;
        case MPE_EV_NOTE_OFF:
            k = zm_alloc_note_off_id(&x->alloc, c, e->note, e->velocity, id, ev);
            x_note_events(x, slot, f, ev, k);
            break;
        case MPE_EV_POLY_PRESSURE: {
            /* its note's voice by the id, else the key's newest note */
            int v = id ? zm_alloc_voice_of_id(&x->alloc, id) : -1;
            if (v < 0)
                v = zm_alloc_voice_of_key(&x->alloc, c, e->note);
            if (v >= 0) {
                x_change(x, f, v, XD_PRESSURE, e->value);
                x_vev_pressure(x, f, v, e->value);
            }
            break;
        }
        case MPE_EV_EXPR:
            x_expression_in(x, f, c, e->dim, e->value);
            break;
        case MPE_EV_MASTER:
            if (e->dim == XD_PRESSURE && !e->reset)
                /* (the note model's aftertouch of the zone's sounding voices) */
                for (int v = 0; v < x->voices; ++v)
                    if ((x->alloc.v_state[v] == ZM_VS_HELD || x->alloc.v_state[v] == ZM_VS_SUSTAINED) &&
                        x_zone_of(x, x->alloc.v_key[v] >> 7) == e->zone)
                        x_vev_pressure(x, f, v, e->value);
            x_master_expr(x, slot, f, e->zone, e->dim, e->value);
            break;
        case MPE_EV_SUSTAIN:
            k = zm_alloc_sustain(&x->alloc, e->on, ev);
            x_note_events(x, slot, f, ev, k);
            break;
        case MPE_EV_ALL_OFF:
            k = zm_alloc_all_off(&x->alloc, ev);
            x_note_events(x, slot, f, ev, k);
            break;
        }
    }
    if (pass == MPE_PASS_RAW) {
        if (size <= 3)
            x_out(x, slot, f, 0, d, size, NULL);
        else if (may_ext)
            x_out(x, slot, f, 0, NULL, size, d);
    } else if (pass == MPE_PASS_MASTER) {
        uint8_t m[3];
        int ms = mpe_pass_master(d, size, mpe_encode_master(&x->enc), m);
        x_out3(x, slot, f, 0, m[0], m[1], m[2], ms);
    }
}

/* Ring mode: the cycle's records are the expander's input, with their ids and MPE flags; merged by frame with the
   port's events that aren't the zmop's own (the ring has each event of the zmop's port: one of the same frame and
   bytes is that one, skipped): another source feeding the expander's port (a chain source processor such as Anton,
   a manual JACK connection) plays as before ring mode, its notes with stand-ins; and the port's SysEx (the ring has
   none). port: the port's events (frame, bytes), n_port of them */
typedef struct {
    uint32_t frame;
    const uint8_t* data;
    uint32_t size;
    const zynring_midi* rec;    /* a ring record, NULL: a port event */
} x_in_ev;

/* A note's expression record (N3: zynring.h "Per-note expression", flag ZYNRING_MIDI_UMP) at frame f: the voice
   playing its id (held or sustained) follows it as MPE input's member channel expression does (the voice's incoming
   bend in semitones from its key, pressure, timbre); a record for an id no voice plays is skipped and counted, one
   that isn't pitch, pressure or timbre (a reserved per-note controller) ignored */
static void x_expr_record(rt_exp_state* x, int slot, uint32_t f, const zynring_midi* r) {
    uint8_t note;
    double value;
    int kind = zynring_ump_expr_decode(r->data, &note, &value);
    atomic_fetch_add_explicit(&xs_expr_in[slot], 1, memory_order_relaxed);
    if (kind == ZYNRING_EXPR_NONE)
        return;
    int v = r->id ? zm_alloc_voice_of_id(&x->alloc, r->id) : -1;
    if (v < 0 || v >= XV) {
        atomic_fetch_add_explicit(&xs_expr_unknown[slot], 1, memory_order_relaxed);
        return;
    }
    x_change(x, f, v, kind, value);
    if (kind == XD_PRESSURE)
        x_vev_pressure(x, f, v, value);
    x_vev_expr(x, f, v, kind, 0, value, ZYNRING_UMP_BEND_SEMITONES);
}

static void x_ring_input(rt_exp_state* x, int slot, const ring_link* lk_, uint32_t nframes, const x_in_ev* port,
                         int n_port) {
    ring_link* lk = (ring_link*)lk_;
    static x_in_ev rr[ZYNMOD_MPE_IN_EVENTS];
    static uint8_t dup[ZYNMOD_MPE_IN_EVENTS];
    int n_rr = 0;
    uint32_t i, end = ring_cycle_end(lk, nframes, &i);
    for (; i != end && n_rr < ZYNMOD_MPE_IN_EVENTS; ++i) {
        const zynring_midi* r = (const zynring_midi*)zynring_at(lk->ring, i);
        atomic_fetch_add_explicit(&lk->read, 1, memory_order_relaxed);
        if (r->flags & ZYNRING_MIDI_PARAM) {
            /* (a CLAP plugin's per-note parameter modulation: not for the expander) */
            atomic_fetch_add_explicit(&xs_params_in[slot], 1, memory_order_relaxed);
            continue;
        }
        /* (a note's expression record: in ring order, after its note on, x_expr_record) */
        if (!r->size || (r->size > 3 && !(r->flags & ZYNRING_MIDI_UMP)) ||
            ((r->flags & ZYNRING_MIDI_UMP) && r->size != 8))
            continue;
        rr[n_rr].frame = ring_rec_frame(lk, r, nframes);
        rr[n_rr].data = r->data;
        rr[n_rr].size = r->size;
        rr[n_rr].rec = r;
        ++n_rr;
    }
    /* the port's events that are the ring's (the zmop's port): the same frame and bytes, each record once */
    static uint8_t taken[ZYNMOD_MPE_IN_EVENTS];
    memset(taken, 0, (size_t)n_rr);
    for (int j = 0; j < n_port; ++j) {
        dup[j] = 0;
        if (port[j].data[0] == 0xF0)
            continue;
        for (int k = 0; k < n_rr; ++k)
            if (!taken[k] && rr[k].frame == port[j].frame && rr[k].size == port[j].size &&
                !memcmp(rr[k].data, port[j].data, port[j].size)) {
                taken[k] = dup[j] = 1;
                break;
            }
        /* (N3: a note's pressure is a UMP record on the ring, its port copy MIDI 1.0 poly pressure: the one of the
           record's frame and key (the UMP's note), each record once; the values' resolutions differ) */
        if (!dup[j] && port[j].size == 3 && (port[j].data[0] & 0xF0) == 0xA0)
            for (int k = 0; k < n_rr; ++k)
                if (!taken[k] && (rr[k].rec->flags & ZYNRING_MIDI_UMP) && rr[k].frame == port[j].frame &&
                    rr[k].data[2] >> 4 == ZYNRING_UMP_POLY_PRESSURE && (rr[k].data[1] & 0x7F) == port[j].data[1]) {
                    taken[k] = dup[j] = 1;
                    break;
                }
    }
    /* both by frame (at one frame the ring's first) */
    int a = 0, b = 0;
    while (a < n_rr || b < n_port) {
        if (b < n_port && dup[b]) {
            ++b;
            continue;
        }
        if (a < n_rr && (b >= n_port || rr[a].frame <= port[b].frame)) {
            const x_in_ev* e = &rr[a++];
            const zynring_midi* r = e->rec;
            /* (its frame as taken above: ring_rec_frame counts a stale record) */
            if (r->flags & ZYNRING_MIDI_UMP)
                x_expr_record(x, slot, e->frame, r);
            else
                x_input_event(x, slot, e->frame, r->data, r->size, 0, r->id, r->parent, r->flags, r->zmip);
        } else {
            const x_in_ev* e = &port[b++];
            if (e->data[0] != 0xF0)
                atomic_fetch_add_explicit(&xs_port_extra[slot], 1, memory_order_relaxed);
            x_input_event(x, slot, e->frame, e->data, e->size, 1, 0, 0, 0, -1);
        }
    }
    zynring_release(lk->ring, lk->cursor, i);
}

/* Pair mode: the cycle's note on / off records wait for their port events (two periods at most: x_pair_expire) */
static void x_pair_take(rt_exp_state* x, int slot, const ring_link* lk_, uint32_t nframes) {
    (void)slot;
    ring_link* lk = (ring_link*)lk_;
    uint32_t i, end = ring_cycle_end(lk, nframes, &i);
    for (; i != end; ++i) {
        const zynring_midi* r = (const zynring_midi*)zynring_at(lk->ring, i);
        atomic_fetch_add_explicit(&lk->read, 1, memory_order_relaxed);
        uint8_t type = r->data[0] & 0xF0;
        if (r->size < 3 || !r->id || (type != 0x80 && type != 0x90) || (r->flags & ZYNRING_MIDI_DERIVED))
            continue;
        if (x->n_pend >= X_PEND) {
            memmove(x->pend, x->pend + 1, (X_PEND - 1) * sizeof x->pend[0]);
            --x->n_pend;
        }
        x_pend* p = &x->pend[x->n_pend++];
        p->frame = x_frame0 + ring_rec_frame(lk, r, nframes);
        p->id = r->id;
        p->on = type == 0x90 && (r->data[2] & 0x7F) > 0;
        p->chan = r->data[0] & 0x0F;
        p->key = r->data[1] & 0x7F;
    }
    zynring_release(lk->ring, lk->cursor, i);
}

/* Pair mode: a port note on / off's id (§5.1): the record of its kind, channel and key at its frame (a pass-through
   tool), else the oldest of them up to two periods earlier (a tool that delays); none: 0 (a stand-in: a note a tool
   made, another chain's) */
static uint32_t x_pair_id(rt_exp_state* x, int slot, uint32_t f, uint32_t nframes, const uint8_t* d, uint32_t size) {
    if (size < 3)
        return 0;
    uint8_t type = d[0] & 0xF0;
    if (type != 0x80 && type != 0x90)
        return 0;
    uint8_t on = type == 0x90 && (d[2] & 0x7F) > 0, c = d[0] & 0x0F, k = d[1] & 0x7F;
    uint64_t F = x_frame0 + f;
    int best = -1;
    for (int j = 0; j < x->n_pend; ++j) {
        const x_pend* p = &x->pend[j];
        if (p->on != on || p->chan != c || p->key != k || p->frame > F || F - p->frame > 2ull * nframes)
            continue;
        if (p->frame == F) {
            best = j;
            break;
        }
        if (best < 0)
            best = j;
    }
    if (best < 0)
        return 0;
    uint32_t id = x->pend[best].id;
    memmove(x->pend + best, x->pend + best + 1, (size_t)(x->n_pend - best - 1) * sizeof x->pend[0]);
    --x->n_pend;
    atomic_fetch_add_explicit(&xs_paired[slot], 1, memory_order_relaxed);
    return id;
}

/* Pair mode: records no port event took for two periods are forgotten */
static void x_pair_expire(rt_exp_state* x, uint32_t nframes) {
    int j = 0;
    for (int i = 0; i < x->n_pend; ++i)
        if (x_frame0 + nframes - x->pend[i].frame <= 2ull * nframes + nframes)
            x->pend[j++] = x->pend[i];
    x->n_pend = j;
}

/* The voices whose ZM Envelope (one following the expander) isn't idle, as of the last chunk */
static uint32_t x_env_busy(const table* t, int xi) {
    uint32_t busy = 0;
    for (int z = 0; z < t->n_zm; ++z)
        if (t->zm[z].exp == xi && t->zm[z].kind == ZYNMOD_ZM_ENV)
            busy |= rt_zm[t->zm[z].slot].env_busy;
    return busy;
}

/* A releasing voice ends: free for the allocator, its modulation stops (the timeline) */
static void x_end_voice(rt_exp_state* x, int v) {
    if (zm_alloc_end(&x->alloc, v))
        x->v_ended[v] = 1;
}

/* The release time and the cap in frames */
static inline uint64_t x_ms_frames(double ms) {
    return ms > 0.0 ? (uint64_t)(ms * rt_rate / 1000.0) : 0;
}

/* The cycle's note ends before its input (frame: the cycle's first): the ends the synth reported (the queue), then
   the releasing voices whose release time is over (without NOTE_ENDS; with it the cap) */
static void x_ends(const table* t, int xi, rt_exp_state* x, int slot, uint64_t frame) {
    uint32_t r = atomic_load_explicit(&x_endq_r[slot], memory_order_relaxed);
    for (;; ++r) {
        x_end_ev* q = &x_endq[slot][r % X_ENDQ];
        if (atomic_load_explicit(&q->seq, memory_order_acquire) != r + 1)
            break;
        int kind = q->kind, c = q->chan & 0x0F, key = q->key & 0x7F;
        if (kind == ZYNMOD_END_LOST) {
            atomic_fetch_add_explicit(&xs_ends_lost[slot], 1, memory_order_relaxed);
            for (int v = 0; v < x->voices; ++v) {
                x_end_voice(x, v);
                /* (the older notes' ends may be among the lost ones: only the voice's own note waits) */
                if (x->oq_n[v] > 1) {
                    x->oq_key[v][0] = x->oq_key[v][x->oq_n[v] - 1];
                    x->oq_n[v] = 1;
                }
                if (x->alloc.v_state[v] == ZM_VS_ENDED || x->alloc.v_state[v] == ZM_VS_IDLE)
                    x->oq_n[v] = 0;
            }
            continue;
        }
        atomic_fetch_add_explicit(kind == ZYNMOD_END_TIMEOUT ? &xs_end_timeouts[slot] : &xs_ends_in[slot], 1,
                                  memory_order_relaxed);
        /* the voice of the member channel, the oldest note of the key sent there without an end */
        int v = mpe_encode_voice_of(&x->enc, (uint8_t)c), i = -1;
        if (v >= 0 && v < x->voices)
            for (int j = 0; j < x->oq_n[v] && i < 0; ++j)
                if (x->oq_key[v][j] == key)
                    i = j;
        if (i < 0) {
            atomic_fetch_add_explicit(&xs_ends_unmatched[slot], 1, memory_order_relaxed);
            continue;
        }
        int own = i == x->oq_n[v] - 1;
        memmove(x->oq_key[v] + i, x->oq_key[v] + i + 1, (size_t)(x->oq_n[v] - i - 1));
        x->oq_n[v]--;
        if (!own)
            continue;
        int st = x->alloc.v_state[v];
        if (st == ZM_VS_RELEASED)
            x_end_voice(x, v);
        else if (st == ZM_VS_HELD || st == ZM_VS_SUSTAINED) {
            x->v_end_held[v] = 1;
            atomic_fetch_add_explicit(&xs_ends_held[slot], 1, memory_order_relaxed);
        }
    }
    atomic_store_explicit(&x_endq_r[slot], r, memory_order_release);
    /* the release time (without the synth's ends; with them the cap) */
    int ends = x_par(slot, ZYNMOD_EP_NOTE_ENDS) != 0.0;
    uint64_t rel = x_ms_frames(ends ? (double)ZYNMOD_END_CAP_MS : x_par(slot, ZYNMOD_EP_RELEASE_MS));
    uint32_t busy = ends ? 0 : x_env_busy(t, xi);
    for (int v = 0; v < x->voices; ++v)
        if (x->alloc.v_state[v] == ZM_VS_RELEASED && x->vstate[v] == ZM_VS_RELEASED && frame - x->vrel[v] >= rel &&
            !((busy >> v) & 1u)) {
            x_end_voice(x, v);
            atomic_fetch_add_explicit(&xs_ended_time[slot], 1, memory_order_relaxed);
        }
}

/* After the cycle's input: a note whose parent played in this expander follows the parent's curves during the
   parent's life (until its voice ends, or takes another note), then its lanes hold their values there */
static void x_parents(const table* t, int xi, rt_exp_state* x) {
    for (int v = 0; v < x->voices; ++v) {
        int u = x->v_pvoice[v];
        if (u < 0)
            continue;
        int su = x->alloc.v_state[u];
        if (x->alloc.v_id[u] == x->v_parent[v] && su != ZM_VS_IDLE && su != ZM_VS_ENDED)
            continue;
        x->v_pvoice[v] = -1;
        for (int z = 0; z < t->n_zm; ++z)
            if (t->zm[z].exp == xi && t->zm[z].kind == ZYNMOD_ZM_LANES) {
                zm_lane_voice* lv = &rt_zm[t->zm[z].slot].lane[v];
                if (isnan(lv->hold_beat))
                    lv->hold_beat = rt_tp.beat;
            }
    }
}

/* The cycle's start: configuration changes, the MCM, the input through the allocator (frame: the cycle's first) */
static void x_cycle_begin(const table* t, int xi, uint32_t nframes, uint64_t frame) {
    const t_exp* te = &t->exp[xi];
    int slot = te->slot;
    rt_exp_state* x = &rt_exp[slot];
    if (!x->init || x->epoch != te->epoch) {
        x_reset(x, slot);
        x->epoch = te->epoch;
        /* (a setup due) */
        x->enc.served = atomic_load_explicit(&exp_mcm_req[slot], memory_order_relaxed) - 1;
    }
    /* the input's bend ranges at its zones' next change */
    mpe_zones_set_ranges(&x->dec.zones, x_par(slot, ZYNMOD_EP_IN_BEND_RANGE), x_par(slot, ZYNMOD_EP_IN_MPE_BEND_RANGE));
    x->n_out = x->n_vev = x->vev_pos = x->n_xc = x->xc_pos = 0;
    x->seq = 0;
    /* the CLAP output mode while the note ring has a live reader (clapjack attached); a change sends every value
       again (the other way: as MPE on the port, or as records) */
    zynring* nr = x_nring[slot].ring;
    int clap = nr && zynring_has_reader(nr);
    if (clap != x->clap) {
        x->clap = clap;
        for (int v = 0; v < XV; ++v) {
            for (int d = 0; d < ZYNMOD_MPE_DIMS; ++d) {
                x->last_sent[v][d] = -1;
                x->last_ump[v][d] = -1;
            }
            for (int p = 0; p < ZYNMOD_MPE_PARAMS; ++p)
                x->last_param[v][p] = NAN;
        }
    }
    atomic_store_explicit(&xs_rlive[slot], clap, memory_order_relaxed);
    zm_voice_event ev[ZM_ALLOC_MAX_EVENTS];
    double nv = x_par(slot, ZYNMOD_EP_VOICES);
    int voices = nv >= 1.0 ? (int)lrint(nv) : 1;
    voices = voices > ZYNMOD_MPE_MAX_VOICES ? ZYNMOD_MPE_MAX_VOICES : voices;
    int legato = x_par(slot, ZYNMOD_EP_LEGATO) != 0.0;
    int retrigger = x_par(slot, ZYNMOD_EP_REPEAT) != 0.0;
    if (voices != x->voices || legato != x->legato || retrigger != x->retrigger) {
        /* a new voice count or mode: the notes end, the voices start over */
        int k = zm_alloc_all_off(&x->alloc, ev);
        x_note_events(x, slot, 0, ev, k);
        int was = x->voices;
        x_configure(x, slot);
        if (voices != was)
            atomic_fetch_add_explicit(&exp_mcm_req[slot], 1, memory_order_relaxed);
    }
    if (mpe_encode_set_bend(&x->enc, x_par(slot, ZYNMOD_EP_SEND_BEND) != 0.0, x_par(slot, ZYNMOD_EP_BEND_RANGE),
                            x_par(slot, ZYNMOD_EP_MASTER_BEND_RANGE)))
        /* the device's bend ranges changed (or are to be sent now): the setup again */
        atomic_fetch_add_explicit(&exp_mcm_req[slot], 1, memory_order_relaxed);
    uint32_t req = atomic_load_explicit(&exp_mcm_req[slot], memory_order_relaxed);
    if (mpe_encode_due(&x->enc, req)) {
        /* the MPE configuration message (the lower zone with a member channel per voice), the bend sensitivity if
           sent (zynmpe); the synth's channels start over */
        atomic_store_explicit(&xs_mcm_served[slot], req, memory_order_relaxed);
        mpe_msg sm[MPE_ENC_MAX_SETUP_MSGS];
        int ns = mpe_encode_setup(&x->enc, req, sm);
        for (int i = 0; i < ns; ++i)
            x_out3(x, slot, 0, 0, sm[i].data[0], sm[i].data[1], sm[i].data[2], sm[i].size);
        for (int v = 0; v < XV; ++v)
            for (int d = 0; d < ZYNMOD_MPE_DIMS; ++d)
                x->last_sent[v][d] = -1;
        atomic_fetch_add_explicit(&xs_mcm[slot], 1, memory_order_relaxed);
    }
    int mode = (int)x_par(slot, ZYNMOD_EP_INPUT);
    if (mode >= 1 && mode <= 4) {
        static const int zones[5] = {0, 0, MPE_ZONE_LOWER, MPE_ZONE_UPPER, MPE_ZONE_BOTH};
        if (zones[mode] != x->dec.zones.zones)
            x_input_mode(x, mode);
    }
    x->dec.zones.learn = mode == 0;
    x_ends(t, xi, x, slot, frame);
    const ring_link* lk = &x_link[slot];
    if (lk->ring && lk->mode == ZYNMOD_RING_INPUT) {
        /* the router's records (this cycle's, with their ids), merged with the port's events that aren't them (other
           sources: stand-ins; SysEx) */
        static x_in_ev pe[ZYNMOD_MPE_IN_EVENTS];
        int n_pe = 0;
        if (te->in_port) {
            void* buf = jack_port_get_buffer(te->in_port, nframes);
            uint32_t count = jack_midi_get_event_count(buf);
            for (uint32_t j = 0; j < count && n_pe < ZYNMOD_MPE_IN_EVENTS; ++j) {
                jack_midi_event_t e;
                if (jack_midi_event_get(&e, buf, j) || !e.size)
                    continue;
                pe[n_pe].frame = e.time < nframes ? e.time : nframes - 1;
                pe[n_pe].data = e.buffer;
                pe[n_pe].size = (uint32_t)e.size;
                pe[n_pe].rec = NULL;
                ++n_pe;
            }
        } else if (offline) {
            for (int j = 0; j < off_xin_n[slot] && n_pe < ZYNMOD_MPE_IN_EVENTS; ++j) {
                const off_xev* e = &off_xin[slot][j];
                if (e->frame >= nframes || !e->size)
                    continue;
                pe[n_pe].frame = e->frame;
                pe[n_pe].data = e->data;
                pe[n_pe].size = e->size;
                pe[n_pe].rec = NULL;
                ++n_pe;
            }
        }
        x_ring_input(x, slot, lk, nframes, pe, n_pe);
    } else {
        /* the port (pair mode: its notes take the ring records' ids) */
        int pair = lk->ring && lk->mode == ZYNMOD_RING_PAIR;
        if (pair)
            x_pair_take(x, slot, lk, nframes);
        if (te->in_port) {
            void* buf = jack_port_get_buffer(te->in_port, nframes);
            uint32_t count = jack_midi_get_event_count(buf);
            for (uint32_t j = 0; j < count && j < ZYNMOD_MPE_IN_EVENTS; ++j) {
                jack_midi_event_t e;
                if (jack_midi_event_get(&e, buf, j))
                    continue;
                uint32_t f = e.time < nframes ? e.time : nframes - 1;
                uint32_t id = pair ? x_pair_id(x, slot, f, nframes, e.buffer, (uint32_t)e.size) : 0;
                x_input_event(x, slot, f, e.buffer, (uint32_t)e.size, 1, id, 0, 0, -1);
            }
        } else if (offline) {
            for (int j = 0; j < off_xin_n[slot]; ++j) {
                const off_xev* e = &off_xin[slot][j];
                if (e->frame >= nframes)
                    continue;
                uint32_t id = e->id;
                if (pair && !id)
                    id = x_pair_id(x, slot, e->frame, nframes, e->data, e->size);
                x_input_event(x, slot, e->frame, e->data, e->size, 0, id, e->parent, e->flags, e->zmip);
            }
        }
        if (pair)
            x_pair_expire(x, nframes);
    }
    if (offline)
        off_xin_n[slot] = 0;
    x_parents(t, xi, x);
    atomic_store_explicit(&xs_voices[slot], x->voices, memory_order_relaxed);
    atomic_store_explicit(&xs_mpe[slot], x->dec.zones.zones, memory_order_relaxed);
    for (int v = 0; v < XV; ++v) {
        atomic_store_explicit(&xs_note[slot][v], v < x->voices ? x->enc.note[v] : -1, memory_order_relaxed);
        atomic_store_explicit(&xs_state[slot][v], v < x->voices ? x->alloc.v_state[v] : 0, memory_order_relaxed);
        atomic_store_explicit(&xs_vid[slot][v], v < x->voices ? x->alloc.v_id[v] : 0, memory_order_relaxed);
        atomic_store_explicit(&xs_vparent[slot][v], v < x->voices ? x->v_parent[v] : 0, memory_order_relaxed);
        atomic_store_explicit(&xs_vflags[slot][v], v < x->voices ? x->v_flags[v] : 0, memory_order_relaxed);
    }
    atomic_store_explicit(&xs_seen[slot], te->epoch, memory_order_relaxed);
}

/* A chunk's voice timeline: its voice events (frames relative to the chunk), per voice and sample
   the gate (held or sustained), whether it has expression (sounding, or its release tail) and a
   note on, per sample the newest voice; the voices to render */
static void x_chunk_begin(const table* t, int xi, uint32_t o, uint32_t n, uint64_t frame) {
    const t_exp* te = &t->exp[xi];
    rt_exp_state* x = &rt_exp[te->slot];
    /* a released voice's modulation goes on until it ends: the synth's note end (NOTE_ENDS: v_ended, the cap at the
       latest), else the release time and its ZM Envelopes */
    int ends = x_par(te->slot, ZYNMOD_EP_NOTE_ENDS) != 0.0;
    uint64_t tail = x_ms_frames(ends ? (double)ZYNMOD_END_CAP_MS : x_par(te->slot, ZYNMOD_EP_RELEASE_MS));
    int voices = x->voices;
    int e = x->vev_pos;
    uint32_t sounding = 0, active = 0, evv = 0;
    /* the voices whose envelope (a ZM Envelope following the expander) hasn't finished: their
       release goes on past the tail (as of the last chunk: an envelope finishing ends it) */
    uint32_t busy = ends ? 0 : x_env_busy(t, xi);
    x->n_cvev = 0;
    for (uint32_t i = 0; i < n; ++i) {
        uint32_t F = o + i;
        uint32_t on = 0;
        for (; e < x->n_vev && x->vev[e].frame <= F; ++e) {
            const zm_voice_event* ev = &x->vev[e].ev;
            int v = ev->voice;
            x->cvev[x->n_cvev].frame = i;
            x->cvev[x->n_cvev].ev = *ev;
            x->n_cvev++;
            if (v >= XV)
                continue;
            evv |= 1u << v;
            if (ev->kind == ZM_VEV_ON) {
                x->vstate[v] = ZM_VS_HELD;
                x->vchan[v] = ev->chan;
                x->vid_t[v] = ev->id;
                x->vkey_t[v] = ev->note;
                x->last_voice = v;
                x->v_ended[v] = 0;
                on |= 1u << v;
            } else if (ev->kind == ZM_VEV_OFF) {
                x->vstate[v] = ZM_VS_RELEASED;
                x->vrel[v] = frame + F;
                x->v_ended[v] = x->v_end_at_off[v];
                x->v_end_at_off[v] = 0;
            } else if (ev->kind == ZM_VEV_KEYUP) {
                x->vstate[v] = ZM_VS_SUSTAINED;
            }
        }
        for (int v = 0; v < voices; ++v) {
            int g = x->vstate[v] == ZM_VS_HELD || x->vstate[v] == ZM_VS_SUSTAINED;
            /* (a note on has its expression, also a note released at its own frame without a tail) */
            int a = g || ((on >> v) & 1u) ||
                    (x->vstate[v] == ZM_VS_RELEASED && !x->v_ended[v] &&
                     (frame + F - x->vrel[v] < tail || ((busy >> v) & 1u)));
            x->gate[v][i] = (uint8_t)g;
            x->act[v][i] = (uint8_t)a;
            x->force[v][i] = (uint8_t)((on >> v) & 1u);
            if (x->clap) {
                /* (the note sounding on the voice at this frame: its expression records' id and key) */
                x->cid[v][i] = x->vid_t[v];
                x->ckey[v][i] = x->vkey_t[v];
            }
            if (a)
                sounding |= 1u << v;
        }
        x->last_v[i] = (uint8_t)x->last_voice;
        active |= 1u << x->last_voice;
    }
    x->vev_pos = e;
    x->sounding = sounding;
    /* (a voice with an event is rendered: its modulators see the event, also without a tail) */
    x->active = sounding | active | evv;
}

/* A poly modulator's outputs for mono targets: the newest voice's (the source's own row, its
   monitor value), and the max, sum and mean rows its bindings use (over the voices with an open gate) */
static void x_reduce(const table* t, const t_zm* tz, const rt_exp_state* x, uint32_t n) {
    for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
        int s = tz->out_src[q];
        if (s < 0)
            continue;
        int ps = t->src[s].pslot;
        double* y = nbuf[s];
        int fv = (int)n;
        for (uint32_t i = 0; i < n; ++i) {
            int v = x->last_v[i];
            y[i] = pvbuf[ps][v][i];
            if (fv == (int)n && (int)i >= pvvalid[ps][v])
                fv = (int)i;
        }
        nvalid[s] = fv;
        /* (no open gate: 0; the timbre at its rest) */
        double rest = tz->kind == ZYNMOD_ZM_NOTE && q == ZYNMOD_ZO_TIMBRE ? ZM_TIMBRE_REST : 0.0;
        for (int r = 0; r < 3; ++r) {
            int rs = tz->red[q][r];
            if (rs < 0)
                continue;
            double* z = nbuf[rs];
            for (uint32_t i = 0; i < n; ++i) {
                double acc = 0.0;
                int any = 0;
                for (int v = 0; v < x->voices; ++v) {
                    if (!x->gate[v][i] || (int)i < pvvalid[ps][v])
                        continue;
                    double val = pvbuf[ps][v][i];
                    if (r == 0)
                        acc = any ? (val > acc ? val : acc) : val;
                    else
                        acc += val;
                    ++any;
                }
                z[i] = !any ? rest : r == 2 ? acc / any : acc;
            }
            nvalid[rs] = 0;
        }
    }
}

/* Quantise a voice's value of a dimension into its MIDI message (3 bytes, the size): pitch in
   semitones over the synth's bend range, pressure and CCs 0..1 (zynmpe) */
static inline int x_message(int dim, int cc, double value, double bend_range, uint8_t ch, uint8_t* m, int* q) {
    int kind = dim == ZYNMOD_MPE_PITCH ? MPE_ENC_PITCH : dim == ZYNMOD_MPE_PRESSURE ? MPE_ENC_PRESSURE : MPE_ENC_CC;
    return mpe_encode_expr(kind, cc, value, bend_range, ch, m, q);
}

/* A chunk's expression per sounding voice: its per-voice targets rendered with its rows (the
   expander's poly sources: the voice's values; other sources: their own), plus its incoming
   expression's deviation from rest; an event where it changed at the update frames (every
   ZYNMOD_EP_STEP frames), always at a note on, and where the incoming value changed */
/* A voice's view of the rows (the callback's): the expander xi's poly sources with that voice's values,
   the other sources as they are */
static const double* xv_rows[N_ROWS];
static int xv_fv[N_ROWS];
static int xv_sfv[N_ROWS];

static void x_voice_rows(const table* t, int xi, int v) {
    int nrows = t->n_src + t->n_red;
    for (int s = 0; s < nrows; ++s) {
        const t_src* ts = &t->src[s];
        if (ts->kind == SRC_ZM && ts->poly && ts->exp == xi) {
            xv_rows[s] = pvbuf[ts->pslot][v];
            xv_fv[s] = pvvalid[ts->pslot][v];
            xv_sfv[s] = pvsvalid[ts->pslot][v];
        } else {
            xv_rows[s] = rows[s];
            xv_fv[s] = nvalid[s];
            xv_sfv[s] = nsvalid[s];
        }
    }
}

static void x_chunk_output(const table* t, int xi, uint32_t o, uint32_t n, uint64_t frame, const double* dep,
                           const double* base, const double* base_pos, const zynmod_range* const* ranges) {
    static double xvals[ZYNMOD_MPE_DIMS][ZYNMOD_CHUNK];
    static double pvals[ZYNMOD_MPE_PARAMS][ZYNMOD_CHUNK];
    const t_exp* te = &t->exp[xi];
    int slot = te->slot;
    rt_exp_state* x = &rt_exp[slot];
    double sp = x_par(slot, ZYNMOD_EP_STEP);
    uint64_t step = sp >= 1.0 ? (uint64_t)sp : 1;
    double bend_range = x_par(slot, ZYNMOD_EP_BEND_RANGE);
    int xc0 = x->xc_pos;
    while (xc0 < x->n_xc && x->xc[xc0].frame < o)
        ++xc0;
    int newest = x->last_v[n - 1];
    for (int v = 0; v < x->voices; ++v) {
        int j = xc0;
        if (!(x->sounding & (1u << v))) {
            /* (no expression: only its incoming changes) */
            for (; j < x->n_xc && x->xc[j].frame < o + n; ++j)
                if (x->xc[j].voice == v)
                    x->in_val[v][x->xc[j].dim] = x->xc[j].value;
            continue;
        }
        x_voice_rows(t, xi, v);
        for (int d = 0; d < te->n_dims; ++d) {
            int k = te->tgt[d];
            if (k >= 0) {
                const t_tgt* tg = &t->tgt[k];
                double pos = base_pos[k], bv = base[k];
                render_chunk(tg, &t->bind[tg->b0], &dep[tg->b0], base[k], base_pos[k], xv_rows, ranges, xv_fv, xv_sfv, n,
                             xvals[d], &pos, &bv);
                if (v == newest) {
                    rt_tgt_state* st = &rt_tgt[tg->slot];
                    st->value = xvals[d][n - 1];
                    st->pos = pos;
                    st->base = bv;
                    st->have = 1;
                }
            } else {
                double rest = te->dim[d] == ZYNMOD_MPE_CC && te->cc[d] == X_TIMBRE_CC ? X_TIMBRE_REST : 0.0;
                for (uint32_t i = 0; i < n; ++i)
                    xvals[d][i] = rest;
            }
        }
        /* the per-voice parameter targets (the CLAP output mode only: PARAM records) */
        int n_params = x->clap ? te->n_params : 0;
        for (int p = 0; p < n_params; ++p) {
            const t_tgt* tg = &t->tgt[te->ptgt[p]];
            int k = te->ptgt[p];
            double pos = base_pos[k], bv = base[k];
            render_chunk(tg, &t->bind[tg->b0], &dep[tg->b0], base[k], base_pos[k], xv_rows, ranges, xv_fv, xv_sfv, n,
                         pvals[p], &pos, &bv);
            if (v == newest) {
                rt_tgt_state* st = &rt_tgt[tg->slot];
                st->value = pvals[p][n - 1];
                st->pos = pos;
                st->base = bv;
                st->have = 1;
            }
        }
        uint8_t ch = mpe_encode_chan(&x->enc, v);
        for (uint32_t i = 0; i < n; ++i) {
            uint32_t F = o + i;
            uint32_t chg = 0;
            for (; j < x->n_xc && x->xc[j].frame <= F; ++j) {
                if (x->xc[j].voice != v)
                    continue;
                x->in_val[v][x->xc[j].dim] = x->xc[j].value;
                chg |= 1u << x->xc[j].dim;
            }
            if (!x->act[v][i])
                continue;
            int force = x->force[v][i];
            int point = force || (frame + F) % step == 0;
            for (int d = 0; d < te->n_dims; ++d) {
                int in = te->dim[d] == ZYNMOD_MPE_PITCH ? XD_PITCH
                         : te->dim[d] == ZYNMOD_MPE_PRESSURE ? XD_PRESSURE
                         : te->cc[d] == X_TIMBRE_CC ? XD_TIMBRE : -1;
                if (!point && !(in >= 0 && (chg >> in) & 1u))
                    continue;
                double val = xvals[d][i];
                if (in >= 0)
                    val += x->in_val[v][in] - x_rest(in);
                if (x->clap && in >= 0) {
                    /* the CLAP output mode: the note ring's expression record by the voice's note id (pitch:
                       semitones from its key, +-48; pressure, timbre 0..1), compared at 16 bits */
                    uint32_t id = x->cid[v][i];
                    if (!id)
                        continue;
                    uint8_t rd[8];
                    int clamped = zynring_ump_expr_encode(in, x->ckey[v][i], val, rd);
                    uint32_t w1;
                    memcpy(&w1, rd + 4, 4);
                    int64_t q = w1 >> 16;
                    if (!force && q == x->last_ump[v][d])
                        continue;
                    x->last_ump[v][d] = q;
                    if (clamped > 0)
                        atomic_fetch_add_explicit(&xs_expr_clamped[slot], 1, memory_order_relaxed);
                    if (x_out_rec(x, slot, F, ch, x->ckey[v][i], id, ZYNRING_MIDI_UMP, rd))
                        atomic_fetch_add_explicit(&xs_expr_out[slot], 1, memory_order_relaxed);
                    continue;
                }
                uint8_t m[3];
                int q;
                int size = x_message(te->dim[d], te->cc[d], val, bend_range, ch, m, &q);
                if (!force && q == x->last_sent[v][d])
                    continue;
                x->last_sent[v][d] = q;
                x_out(x, slot, F, 1, m, (uint32_t)size, NULL);
                atomic_fetch_add_explicit(&xs_expr_out[slot], 1, memory_order_relaxed);
            }
            /* PARAM records: the offset from the parameter's value (the target's base), by the note id, at the update
               frames when it changed by more than 1e-5 of the range (always at a note on) */
            for (int p = 0; p < n_params && point; ++p) {
                uint32_t id = x->cid[v][i];
                if (!id)
                    continue;
                int k = te->ptgt[p];
                double amount = pvals[p][i] - base[k];
                double last = x->last_param[v][p];
                double eps = 1e-5 * (t->tgt[k].range > 0.0 ? t->tgt[k].range : 1.0);
                if (!force && !isnan(last) && fabs(amount - last) <= eps)
                    continue;
                x->last_param[v][p] = amount;
                uint8_t rd[8];
                zynring_param_encode(te->param_id[p], (float)amount, rd);
                if (x_out_rec(x, slot, F, ch, x->ckey[v][i], id, ZYNRING_MIDI_PARAM, rd))
                    atomic_fetch_add_explicit(&xs_expr_out[slot], 1, memory_order_relaxed);
            }
        }
    }
    while (xc0 < x->n_xc && x->xc[xc0].frame < o + n)
        ++xc0;
    x->xc_pos = xc0;
}

/* Sort a cycle's events by frame, then key, then the order they were made in (a bottom-up merge
   sort: no allocation) */
static inline int x_before(const x_out_ev* a, const x_out_ev* b) {
    if (a->frame != b->frame)
        return a->frame < b->frame;
    if (a->key != b->key)
        return a->key < b->key;
    return a->seq < b->seq;
}

static void x_sort(rt_exp_state* x) {
    static x_out_ev tmp[ZYNMOD_MPE_EVENTS];
    int n = x->n_out;
    x_out_ev* a = x->out;
    x_out_ev* b = tmp;
    for (int w = 1; w < n; w *= 2) {
        for (int lo = 0; lo < n; lo += 2 * w) {
            int mid = lo + w < n ? lo + w : n, hi = lo + 2 * w < n ? lo + 2 * w : n;
            int i = lo, j = mid, k = lo;
            while (i < mid && j < hi)
                b[k++] = x_before(&a[j], &a[i]) ? a[j++] : a[i++];
            while (i < mid)
                b[k++] = a[i++];
            while (j < hi)
                b[k++] = a[j++];
        }
        x_out_ev* sw = a;
        a = b;
        b = sw;
    }
    if (a != x->out)
        memcpy(x->out, a, (size_t)n * sizeof *a);
}

/* The cycle's order (causal per member channel): at one frame the note events and passed events
   keep the order they were made in (the input's: a stolen note's on before its steal's off, before
   the new note on), a voice's expression goes right before its channel's last note on at that frame
   (after the stolen note's off), other expression after the frame's note and passed events; a note
   ring's expression and PARAM records right after their channel's last note on (they address it by
   its id: zynring.h's rule, an id's records follow its note on). Sorted
   by frame first (the order they were made in), then each frame's keys, then sorted again */
static void x_order(rt_exp_state* x) {
    for (int i = 0; i < x->n_out; ++i)
        x->out[i].key = 0;
    x_sort(x);
    for (int lo = 0; lo < x->n_out;) {
        int hi = lo;
        uint32_t f = x->out[lo].frame;
        int64_t last_on[16];
        for (int c = 0; c < 16; ++c)
            last_on[c] = -1;
        for (; hi < x->n_out && x->out[hi].frame == f; ++hi)
            if (x->out[hi].cls == 2)
                last_on[x->out[hi].data[0] & 0x0F] = x->out[hi].seq;
        for (int i = lo; i < hi; ++i) {
            x_out_ev* e = &x->out[i];
            int64_t lo = last_on[e->data[0] & 0x0F];
            if (e->cls == 3)
                /* (a note ring's record: right after its channel's last note on, which it addresses by id) */
                e->key = lo >= 0 ? 2 * (uint32_t)lo + 1 : UINT32_MAX;
            else if (e->cls != 1)
                e->key = 2 * e->seq + 1;
            else
                e->key = lo >= 0 ? 2 * (uint32_t)lo : UINT32_MAX;
        }
        lo = hi;
    }
    x_sort(x);
}

/* The cycle's events to the output, in order */
static void x_cycle_end(const table* t, int xi, uint32_t nframes) {
    const t_exp* te = &t->exp[xi];
    int slot = te->slot;
    rt_exp_state* x = &rt_exp[slot];
    x_order(x);
    void* buf = NULL;
    if (te->out_port) {
        buf = jack_port_get_buffer(te->out_port, nframes);
        jack_midi_clear_buffer(buf);
    } else if (offline) {
        off_xout_n[slot] = 0;
    }
    uint64_t sent = 0;
    /* the CLAP output mode: the note ring's records, in the same order */
    zynring* nr = x->clap ? x_nring[slot].ring : NULL;
    for (int i = 0; i < x->n_out; ++i) {
        const x_out_ev* e = &x->out[i];
        uint32_t f = e->frame < nframes ? e->frame : nframes - 1;
        if (nr && e->ring != X_RING_NONE) {
            zynring_midi_meta meta = {(uint32_t)(x_frame0 + f), e->id, e->parent, ZYNRING_MIDI_NO_ZMIP,
                                      ZYNRING_MIDI_NO_ZMOP, e->rflags, 0, e->rkey};
            int ok;
            if (e->ring == X_RING_ONLY) {
                meta.src_chan = e->data[0] & 0x0F;
                ok = zynring_midi_push(nr, &meta, e->rdata, 8);
                if (ok)
                    atomic_fetch_add_explicit(e->rflags & ZYNRING_MIDI_PARAM ? &xs_rparams[slot] : &xs_rexpr[slot], 1,
                                              memory_order_relaxed);
            } else {
                meta.src_chan = e->data[0] & 0x0F;
                ok = zynring_midi_push(nr, &meta, e->data, e->size);
                if (ok)
                    atomic_fetch_add_explicit(&xs_rnotes[slot], 1, memory_order_relaxed);
            }
            if (!ok)
                atomic_fetch_add_explicit(&xs_rdropped[slot], 1, memory_order_relaxed);
        }
        if (e->ring == X_RING_ONLY)
            continue;
        const uint8_t* data = e->ext ? e->ext : e->data;
        uint32_t size = e->ext ? (uint32_t)e->data[0] | ((uint32_t)e->data[1] << 8) | ((uint32_t)e->data[2] << 16)
                               : e->size;
        if (buf) {
            if (jack_midi_event_write(buf, f, data, size)) {
                atomic_fetch_add_explicit(&xs_dropped[slot], 1, memory_order_relaxed);
                continue;
            }
        } else if (offline && off_xout_n[slot] < ZYNMOD_MPE_EVENTS) {
            off_xev* o = &off_xout[slot][off_xout_n[slot]++];
            o->frame = f;
            o->size = (uint8_t)(size > 3 ? 3 : size);
            memset(o->data, 0, sizeof o->data);
            memcpy(o->data, data, o->size);
        }
        ++sent;
    }
    atomic_fetch_add_explicit(&xs_events_out[slot], sent, memory_order_relaxed);
}

/* An expander the new table hasn't: its sounding notes end and its channels' bends go back to the
   centre, at the swap (its output is still registered: the port goes after the callback left it) */
static void x_release_removed(const table* old, const table* t, uint32_t nframes) {
    for (int i = 0; i < old->n_exp; ++i) {
        const t_exp* te = &old->exp[i];
        int kept = 0;
        for (int j = 0; j < t->n_exp && !kept; ++j)
            kept = t->exp[j].slot == te->slot && t->exp[j].epoch == te->epoch;
        rt_exp_state* x = &rt_exp[te->slot];
        if (kept || !x->init || x->epoch != te->epoch)
            continue;
        void* buf = te->out_port ? jack_port_get_buffer(te->out_port, nframes) : NULL;
        if (buf)
            jack_midi_clear_buffer(buf);
        if (offline)
            off_xout_n[te->slot] = 0;
        /* (zynmpe: each sounding note's off, each member channel's bend centred; the note ring's offs too, by the
           ids of the notes on the channels) */
        mpe_msg m[2 * MPE_ENC_MAX_VOICES];
        int nm = mpe_encode_end(&x->enc, m);
        zynring* nr = x_nring[te->slot].ring;
        for (int k = 0; k < nm; ++k) {
            int v = (m[k].data[0] & 0xF0) == 0x80 ? mpe_encode_voice_of(&x->enc, m[k].data[0] & 0x0F) : -1;
            if (nr && v >= 0 && v < XV && x->v_out_id[v] && zynring_has_reader(nr)) {
                zynring_midi_meta meta = {(uint32_t)x_frame0, x->v_out_id[v], 0, ZYNRING_MIDI_NO_ZMIP,
                                          ZYNRING_MIDI_NO_ZMOP, 0, (uint8_t)(m[k].data[0] & 0x0F), m[k].data[1] & 0x7F};
                if (zynring_midi_push(nr, &meta, m[k].data, m[k].size))
                    atomic_fetch_add_explicit(&xs_rnotes[te->slot], 1, memory_order_relaxed);
                else
                    atomic_fetch_add_explicit(&xs_rdropped[te->slot], 1, memory_order_relaxed);
                x->v_out_id[v] = 0;
            }
            if (buf)
                jack_midi_event_write(buf, 0, m[k].data, m[k].size);
            else if (offline && off_xout_n[te->slot] < ZYNMOD_MPE_EVENTS) {
                off_xev* o = &off_xout[te->slot][off_xout_n[te->slot]++];
                o->frame = 0;
                o->size = m[k].size;
                memcpy(o->data, m[k].data, 3);
            }
        }
        x->init = 0;
    }
}

/* ---- Clip lanes: the ring's records and their matching ---- */

/* A Lanes modulator's channel filter: its channel parameter (1..16, its chain's), 0: any (then a record
   matches note-ons of its own channel only) */
static inline int lanes_channel(const t_zm* tz) {
    double c = ad_load(&zm_par[tz->slot][ZYNMOD_ZP_CHANNEL]);
    return c >= 1.0 && c <= 16.0 ? (int)c : 0;
}

/* The cycle's start: the ring attached or detached, the last cycle's records released (their misses
   counted), this cycle's taken (the producer ran before us in this cycle) */
static void lanes_cycle(const table* t, uint32_t nframes) {
    const lane_att* att = atomic_load(&lane_att_req);
    uint32_t gen = att ? att->gen : 0;
    if (gen != lr_gen) {
        /* another attachment (its cursor claimed at the write index then: records before are stale) */
        lr_ring = att ? att->ring : NULL;
        lr_cursor = att ? att->cursor : -1;
        lr_gen = gen;
        if (lr_ring)
            lr_prev = lr_cur = lr_end = zynring_read_index(&lr_ring->hdr, lr_cursor);
        lr_nframes_prev = 0;
        atomic_store_explicit(&lane_att_ack, gen, memory_order_release);
        lr_nframes = nframes;
    }
    if (!lr_ring)
        return;
    if (zynring_resume(&lr_ring->hdr, lr_cursor)) {
        /* the producer's watchdog evicted the cursor (this callback stalled): live again from now on */
        atomic_fetch_add_explicit(&lr_resumed, 1, memory_order_relaxed);
        lr_prev = lr_cur = lr_end = zynring_read_index(&lr_ring->hdr, lr_cursor);
        lr_nframes_prev = 0;
    }
    for (uint32_t i = lr_prev; i != lr_cur; ++i) {
        const zynlanes_record* r = zynlanes_at(lr_ring, i);
        if (r->kind != ZYNLANES_NOTE_ON)
            continue;
        uint32_t m = lr_matched[i & (ZYNLANES_RING_SIZE - 1)];
        for (int z = 0; t && z < t->n_zm; ++z) {
            const t_zm* tz = &t->zm[z];
            if (tz->kind != ZYNMOD_ZM_LANES || ((m >> tz->slot) & 1u))
                continue;
            int c = lanes_channel(tz);
            if (c == 0 || c - 1 == r->channel)
                atomic_fetch_add_explicit(&ls_misses[tz->slot], 1, memory_order_relaxed);
        }
    }
    zynring_release(&lr_ring->hdr, lr_cursor, lr_cur);
    lr_prev = lr_cur;
    lr_cur = lr_end;
    lr_end = zynring_written(&lr_ring->hdr);
    if (lr_end - lr_prev > ZYNLANES_RING_SIZE)
        lr_end = lr_prev + ZYNLANES_RING_SIZE;     /* (can't be: the producer stops at the read index) */
    for (uint32_t i = lr_cur; i != lr_end; ++i)
        lr_matched[i & (ZYNLANES_RING_SIZE - 1)] = 0;
    lanes_follow = 0;
    for (int x = 0; t && x < t->n_exp; ++x)
        if (x_par(t->exp[x].slot, ZYNMOD_EP_TOOL_NOTES) != 0.0)
            lanes_follow = 1;
    if (lanes_follow)
        for (uint32_t i = lr_cur; i != lr_end; ++i) {
            const zynlanes_record* r = zynlanes_at(lr_ring, i);
            if (r->kind != ZYNLANES_NOTE_ON || !r->id)
                continue;
            int k = (int)(lane_cache_n++ % LANE_CACHE);
            lane_cache[k].id = r->id;
            lane_cache[k].frame = x_frame0 + (int64_t)zynring_frame_offset(r->frame, (uint32_t)x_frame0);
            lane_cache[k].beat = NAN;
            memcpy(&lane_cache[k].rec, r, sizeof *r);
        }
    lr_nframes_prev = lr_nframes;
    lr_nframes = nframes;
}

/* A Lanes modulator's record of a note on: by its id when zynseq gave it (origin ZYNRING_ID_ZYNSEQ: matched and
   marked as taken by it, or unmatched if zynseq dropped the record); the channel parameter filters the records (of
   its channel only; 0 any). Other notes (live input, a MIDI tool's, stand-ins) have no curves: NULL */
static const zynlanes_record* lanes_of_note(const t_zm* tz, uint32_t id) {
    if (!lr_ring || zynring_id_origin(id) != ZYNRING_ID_ZYNSEQ)
        return NULL;
    int chan = lanes_channel(tz);
    for (uint32_t i = lr_prev; i != lr_end; ++i) {
        const zynlanes_record* r = zynlanes_at(lr_ring, i);
        if (r->kind != ZYNLANES_NOTE_ON || r->id != id)
            continue;
        if (chan && r->channel != chan - 1)
            return NULL;
        lr_matched[i & (ZYNLANES_RING_SIZE - 1)] |= 1u << tz->slot;
        atomic_fetch_add_explicit(&ls_matched[tz->slot], 1, memory_order_relaxed);
        return r;
    }
    atomic_fetch_add_explicit(&ls_unmatched[tz->slot], 1, memory_order_relaxed);
    return NULL;
}

/* A parent's curves (ZYNMOD_EP_TOOL_NOTES): its cached record and its note-on beat, NULL if not known (a parent of
   another origin: live input has no curves) */
static const zynlanes_record* lanes_of_parent(uint32_t parent, double* beat) {
    if (!parent || zynring_id_origin(parent) != ZYNRING_ID_ZYNSEQ)
        return NULL;
    for (int k = 0; k < LANE_CACHE; ++k)
        if (lane_cache[k].id == parent && !isnan(lane_cache[k].beat)) {
            *beat = lane_cache[k].beat;
            return &lane_cache[k].rec;
        }
    return NULL;
}

static void process_table(const table* t, uint32_t nframes, uint64_t frame) {
    float* in[ZYNMOD_MAX_SOURCES];
    float* out[ZYNMOD_MAX_TARGETS];
    const zynmod_range* ranges[N_ROWS];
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
        nsvalid[s] = -1;
        rt_src_state* st = &rt_src[ts->slot];
        if (st->epoch != ts->epoch) {
            memset(st, 0, sizeof *st);
            st->epoch = ts->epoch;
        }
    }
    for (int s = 0; s < t->n_src + t->n_red; ++s)
        rows[s] = nbuf[s];
    for (int s = t->n_src; s < t->n_src + t->n_red; ++s) {
        ranges[s] = &zm_ranges[s];
        nvalid[s] = 0;
        nsvalid[s] = -1;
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
        /* the parents' curves: their note-on beats */
        for (int k = 0; k < LANE_CACHE; ++k)
            if (lane_cache[k].id && isnan(lane_cache[k].beat))
                lane_cache[k].beat = rt_tp.beat + (double)(int64_t)(lane_cache[k].frame - frame) * rt_tp.bpf;
        if (rt_tp.jump != 0.0) {
            for (int k = 0; k < LANE_CACHE; ++k)
                if (lane_cache[k].id && !isnan(lane_cache[k].beat))
                    lane_cache[k].beat += rt_tp.jump;
            /* clip lanes: a relocation (the transport started, a locate) moves the beat clock; the notes
               sounding keep their place in their curves (LanesModel.relocate) */
            for (int z = 0; z < t->n_zm; ++z)
                if (t->zm[z].kind == ZYNMOD_ZM_LANES)
                    for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v) {
                        rt_zm[t->zm[z].slot].lane[v].beat_on += rt_tp.jump;
                        rt_zm[t->zm[z].slot].lane[v].hold_beat += rt_tp.jump;   /* (NAN stays) */
                    }
        }
    }
    for (int x = 0; x < t->n_exp; ++x)
        x_cycle_begin(t, x, nframes, frame);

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
        /* the expanders' voices in this chunk */
        for (int x = 0; x < t->n_exp; ++x)
            x_chunk_begin(t, x, o, n, frame);
        /* the ZM modulators in dependency order: their parameter targets, then their outputs */
        for (int z = 0; z < t->n_zm; ++z) {
            const t_zm* tz = &t->zm[z];
            zm_params prm;
            prm.pv_in = NULL;
            prm.lane_rec = NULL;
            prm.lane_beat = NULL;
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
            if (tz->exp >= 0) {
                /* poly: every voice of its expander that sounds (or is the newest) */
                const rt_exp_state* x = &rt_exp[t->exp[tz->exp].slot];
                double* pouts[ZYNMOD_ZM_MAX_VOICES * ZYNMOD_ZM_OUTPUTS];
                int pfv[ZYNMOD_ZM_MAX_VOICES * ZYNMOD_ZM_OUTPUTS];
                for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v)
                    for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
                        int s = tz->out_src[q];
                        pouts[v * ZYNMOD_ZM_OUTPUTS + q] = s >= 0 ? pvbuf[t->src[s].pslot][v] : NULL;
                        pfv[v * ZYNMOD_ZM_OUTPUTS + q] = (int)n;
                    }
                if (tz->kind == ZYNMOD_ZM_SLEW && tz->ptgt[ZYNMOD_ZP_SLEW_IN] >= 0) {
                    /* a poly Slew: its input per voice, the binding with each voice's sources (the
                       expander's poly sources per voice, the others as they are), as an MPE target */
                    static double slew_in[ZYNMOD_ZM_MAX_VOICES][ZYNMOD_CHUNK];
                    static const double* slew_rows[ZYNMOD_ZM_MAX_VOICES];
                    int k = tz->ptgt[ZYNMOD_ZP_SLEW_IN];
                    const t_tgt* tg = &t->tgt[k];
                    for (int v = 0; v < x->voices && v < ZYNMOD_ZM_MAX_VOICES; ++v) {
                        slew_rows[v] = slew_in[v];
                        if (!((x->active >> v) & 1u))
                            continue;
                        x_voice_rows(t, tz->exp, v);
                        double pos = base_pos[k], bv = base[k];
                        render_chunk(tg, &t->bind[tg->b0], &dep[tg->b0], base[k], base_pos[k], xv_rows, ranges, xv_fv, xv_sfv,
                                     n, slew_in[v], &pos, &bv);
                    }
                    prm.pv_in = slew_rows;
                }
                if (tz->kind == ZYNMOD_ZM_LANES) {
                    /* clip lanes: a voice's note on finds its curves by its note id */
                    static const zynlanes_record* lrec[X_MAX_VEV];
                    static double lbeat[X_MAX_VEV];
                    int nl = x->n_cvev < X_MAX_VEV ? x->n_cvev : X_MAX_VEV;
                    int follow = x_par(t->exp[tz->exp].slot, ZYNMOD_EP_TOOL_NOTES) != 0.0;
                    for (int e = 0; e < nl; ++e) {
                        const zm_voice_event* ve = &x->cvev[e].ev;
                        lrec[e] = ve->kind == ZM_VEV_ON ? lanes_of_note(tz, ve->id) : NULL;
                        lbeat[e] = NAN;
                        if (!lrec[e] && follow && ve->kind == ZM_VEV_ON && ve->voice < XV) {
                            /* a MIDI tool's note (ZM Arp's: its parent known): the parent's curves from where they
                               are at its start */
                            lrec[e] = lanes_of_parent(x->v_parent[ve->voice], &lbeat[e]);
                            if (lrec[e])
                                atomic_fetch_add_explicit(&ls_followed[tz->slot], 1, memory_order_relaxed);
                        }
                    }
                    prm.lane_rec = lrec;
                    prm.lane_beat = lbeat;
                    zm_render_poly(tz->kind, &rt_zm[tz->slot], &prm, &ck, x->cvev, nl, x->voices, x->active, n,
                                   pouts, pfv);
                    atomic_store_explicit(&ls_bip[tz->slot], rt_zm[tz->slot].lane_bip, memory_order_relaxed);
                } else
                zm_render_poly(tz->kind, &rt_zm[tz->slot], &prm, &ck, x->cvev, x->n_cvev, x->voices, x->active, n,
                               pouts, pfv);
                for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
                    int s = tz->out_src[q];
                    if (s < 0)
                        continue;
                    int ps = t->src[s].pslot;
                    for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v) {
                        pvvalid[ps][v] = (x->active >> v) & 1u ? pfv[v * ZYNMOD_ZM_OUTPUTS + q] : (int)n;
                        pvsvalid[ps][v] = tz->kind == ZYNMOD_ZM_LANES && q < ZYNLANES_LANES && ((x->active >> v) & 1u)
                                              ? rt_zm[tz->slot].lane_set_fv[v][q] : -1;
                    }
                    int bip = tz->kind == ZYNMOD_ZM_LANES ? zm_lanes_bipolar(&rt_zm[tz->slot], q)
                                                           : zm_bipolar(tz->kind, q, &prm);
                    zm_ranges[s].vmin = bip ? -1.0 : 0.0;
                    zm_ranges[s].vmax = 1.0;
                    zm_ranges[s].bipolar = bip;
                    for (int r = 0; r < 3; ++r)
                        if (tz->red[q][r] >= 0)
                            zm_ranges[tz->red[q][r]] = zm_ranges[s];
                    if (off_vals)
                        for (int c = 0; c < OFF_CAPTURE; ++c)
                            if (off_cap_slot[c] == t->src[s].slot && off_cap[c])
                                for (int v = 0; v < ZYNMOD_ZM_MAX_VOICES; ++v)
                                    for (uint32_t i = 0; i < n; ++i)
                                        off_cap[c][(size_t)v * offline_max_frames + o + i] =
                                            (x->active >> v) & 1u ? pvbuf[ps][v][i] : NAN;
                }
                x_reduce(t, tz, x, n);
                for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
                    int s = tz->out_src[q];
                    if (s >= 0 && nvalid[s] < (int)n)
                        src_stats(&rt_src[t->src[s].slot], nbuf[s] + nvalid[s], n - (uint32_t)nvalid[s]);
                }
                continue;
            }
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
            if (tz->kind == ZYNMOD_ZM_LANES) {
                /* clip lanes, mono: a note on finds its curves by its id (the newest note's curves) */
                static const zynlanes_record* lrec[ZYNMOD_MIDI_EVENTS];
                for (int e = 0; e < n_ev; ++e) {
                    int on = (ev[e].status & 0xF0) == 0x90 && (ev[e].d2 & 0x7F) > 0;
                    lrec[e] = on ? lanes_of_note(tz, ev[e].id) : NULL;
                }
                prm.lane_rec = lrec;
            }
            zm_render(tz->kind, &rt_zm[tz->slot], &prm, &ck, ev, n_ev, n, outs, fv);
            if (tz->kind == ZYNMOD_ZM_LANES)
                atomic_store_explicit(&ls_bip[tz->slot], rt_zm[tz->slot].lane_bip, memory_order_relaxed);
            for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
                int s = tz->out_src[q];
                if (s < 0)
                    continue;
                int bip = tz->kind == ZYNMOD_ZM_LANES ? zm_lanes_bipolar(&rt_zm[tz->slot], q)
                                                       : zm_bipolar(tz->kind, q, &prm);
                zm_ranges[s].vmin = bip ? -1.0 : 0.0;
                zm_ranges[s].vmax = 1.0;
                zm_ranges[s].bipolar = bip;
                nvalid[s] = fv[q];
                nsvalid[s] = tz->kind == ZYNMOD_ZM_LANES && q < ZYNLANES_LANES ? rt_zm[tz->slot].lane_set_fv[0][q] : -1;
                if (fv[q] < (int)n)
                    src_stats(&rt_src[t->src[s].slot], nbuf[s] + fv[q], n - (uint32_t)fv[q]);
            }
        }
        if (off_vals) {
            for (int s = 0; s < t->n_src; ++s)
                memcpy(off_vals + (size_t)t->src[s].slot * offline_max_frames + o, nbuf[s], n * sizeof(double));
        }
        /* the targets (ZM parameters were rendered with their modulators, per-voice ones go with
           their expanders) */
        for (int k = 0; k < t->n_tgt; ++k) {
            if (t->tgt[k].kind == TGT_ZM || t->tgt[k].kind == TGT_MPE)
                continue;
            target_chunk(t, k, o, n, dep, base, base_pos, ranges, out[k], vals);
        }
        for (int x = 0; x < t->n_exp; ++x)
            x_chunk_output(t, x, o, n, frame, dep, base, base_pos, ranges);
    }
    for (int x = 0; x < t->n_exp; ++x)
        x_cycle_end(t, x, nframes);
    for (int a = 0; a < t->n_area; ++a)
        write_area(t, &t->area[a], (uint32_t)frame, nframes);
    if (mon_countdown <= nframes) {
        publish(t, frame);
        mon_countdown = atomic_load_explicit(&mon_interval, memory_order_relaxed);
    } else {
        mon_countdown -= nframes;
    }
}

/* The cycle's start: each ring link takes its published attachment (acked), a cursor the router's watchdog evicted
   is live again (counted: records were lost) */
static void link_cycle(ring_link* lk) {
    const ring_att* att = atomic_load(&lk->req);     /* (seq_cst: offline, against offline_seq) */
    uint32_t gen = att ? att->gen : 0;
    if (gen != lk->cgen) {
        lk->ring = att ? att->ring : NULL;
        lk->cursor = att ? att->cursor : -1;
        lk->mode = att ? att->mode : ZYNMOD_RING_NONE;
        lk->cgen = gen;
        atomic_store_explicit(&lk->ack, gen, memory_order_release);
    }
    if (lk->ring && zynring_resume(lk->ring, lk->cursor))
        atomic_fetch_add_explicit(&lk->resumed, 1, memory_order_relaxed);
}

static void links_cycle(void) {
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i)
        link_cycle(&x_link[i]);
    for (int i = 0; i < ZYNMOD_MAX_MIDI_IN; ++i)
        link_cycle(&m_link[i]);
}

/* The cycle's start: each expander's note ring as published (acked: the configuration side may unmap the old one), the
   producer's watchdog on each (a reader that stopped running is evicted: the expander plays MPE again until it
   resumes) */
static void nrings_cycle(void) {
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i) {
        note_ring* nr = &x_nring[i];
        uint32_t g = atomic_load_explicit(&nr->req_gen, memory_order_acquire);
        if (g != nr->cgen) {
            nr->ring = atomic_load_explicit(&nr->req, memory_order_acquire);
            nr->cgen = g;
            atomic_store_explicit(&nr->ack, g, memory_order_release);
        }
        if (nr->ring)
            zynring_watchdog(nr->ring);
    }
}

static void run_cycle(uint32_t nframes, uint64_t frame) {
    zynmod_rt_probe_fn probe = atomic_load_explicit(&rt_probe, memory_order_acquire);
    if (probe)
        probe(1);
    uint64_t t0 = now_ns();
    if (order_out)
        memset(jack_port_get_buffer(order_out, nframes), 0, nframes * sizeof(float));
    x_frame0 = frame;
    nrings_cycle();
    take_pending((uint32_t)frame, nframes);
    links_cycle();
    lanes_cycle(current, nframes);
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
   configuration side, zynmod_gc: no locks here). A connection to an expander's output is counted as
   it happens: a disconnect and a connect of the same port between two checks leave the same
   connections behind, so the configuration side can't tell a reconnect from its snapshots */
static void on_connect(jack_port_id_t a, jack_port_id_t b, int connect, void* arg) {
    (void)arg;
    jack_client_t* c = client;
    if (connect && c) {
        jack_port_id_t ids[2] = {a, b};
        for (int k = 0; k < 2; ++k) {
            jack_port_t* p = jack_port_by_id(c, ids[k]);
            uint64_t u = p ? (uint64_t)jack_port_uuid(p) : 0;
            if (!u)
                continue;
            for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i)
                if (atomic_load_explicit(&exp_out_uuid[i], memory_order_relaxed) == u)
                    atomic_fetch_add_explicit(&exp_conn_gen[i], 1, memory_order_relaxed);
        }
    }
    atomic_fetch_add_explicit(&graph_seq, 1, memory_order_release);
}

/* JACK's notification thread: a port registered or gone (a client restarted: its connections are new) */
static void on_registration(jack_port_id_t port, int reg, void* arg) {
    (void)port;
    (void)reg;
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
    memset(exps, 0, sizeof exps);
    memset(rt_exp, 0, sizeof rt_exp);
    /* (the parents' curves of an earlier session: a renderer started again mustn't find them) */
    memset(lane_cache, 0, sizeof lane_cache);
    lane_cache_n = 0;
    memset(off_xin_n, 0, sizeof off_xin_n);
    memset(off_xout_n, 0, sizeof off_xout_n);
    for (int i = 0; i < OFF_CAPTURE; ++i) {
        free(off_cap[i]);
        off_cap[i] = NULL;
        off_cap_slot[i] = -1;
    }
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i) {
        atomic_store(&xs_events_in[i], 0);
        atomic_store(&xs_notes_in[i], 0);
        atomic_store(&xs_events_out[i], 0);
        atomic_store(&xs_expr_out[i], 0);
        atomic_store(&xs_dropped[i], 0);
        atomic_store(&xs_steals[i], 0);
        atomic_store(&xs_mcm[i], 0);
        atomic_store(&xs_seen[i], 0);
    }
    exp_graph_seen = atomic_load(&graph_seq) - 1;
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i)
        atomic_store(&exp_out_uuid[i], 0);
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
    jack_set_port_registration_callback(client, on_registration, NULL);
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
            if (!(tg->tflags & ZYNMOD_TPI_MOD))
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
    /* (the callback is gone: zynseq stops writing records) */
    atomic_store(&lane_att_req, NULL);
    if (lane_cfg.ring)
        zynring_unclaim(&lane_cfg.ring->hdr, lane_cfg.cursor);
    lane_cfg.ring = NULL;
    lane_cfg.cursor = -1;
    lr_ring = NULL;
    lr_cursor = -1;
    lr_gen = 0;
    atomic_store(&lane_att_ack, 0);
    /* the router rings' cursors back (the callback is gone; offline: no cycle may run during zynmod_end) */
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS + ZYNMOD_MAX_MIDI_IN; ++i) {
        ring_link* lk = i < ZYNMOD_MAX_EXPANDERS ? &x_link[i] : &m_link[i - ZYNMOD_MAX_EXPANDERS];
        atomic_store(&lk->req, NULL);
        if (lk->cfg.ring)
            zynring_unclaim(lk->cfg.ring, lk->cfg.cursor);
        memset(&lk->cfg, 0, sizeof lk->cfg);
        lk->cfg.cursor = -1;
        lk->ring = NULL;
        lk->cursor = -1;
        lk->cgen = 0;
        atomic_store(&lk->ack, 0);
    }
    for (int i = 0; i < ZYNMOD_MAX_AREAS; ++i)
        if (areas[i].mem)
            unmap_area(&areas[i]);
    /* the note rings (the callback is gone) */
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i) {
        note_ring* nr = &x_nring[i];
        atomic_store(&nr->req, NULL);
        if (nr->mem)
            munmap(nr->mem, nr->size);
        nr->mem = NULL;
        nr->size = 0;
        nr->ring = NULL;
        nr->cgen = 0;
        nr->gen = 0;
        atomic_store(&nr->req_gen, 0);
        atomic_store(&nr->ack, 0);
    }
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
    reset_slots();      /* (frees the offline captures) */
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
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i) {
        exp_cfg* x = &exps[i];
        if (x->zombie_gen && acked(x->zombie_gen)) {
            /* (its note ring: the callback ended its notes there at the swap) */
            nring_set_locked(i, NULL, 0);
            atomic_store(&exp_out_uuid[i], 0);
            if (client) {
                if (x->in_port)
                    jack_port_unregister(client, x->in_port);
                if (x->out_port)
                    jack_port_unregister(client, x->out_port);
            }
            memset(x, 0, sizeof *x);
        }
    }
    update_edges_locked(0);
    /* an expander's output newly connected (a synth (re)started): the MCM again */
    uint32_t seq = atomic_load_explicit(&graph_seq, memory_order_acquire);
    if (seq != exp_graph_seen) {
        exp_graph_seen = seq;
        for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i) {
            exp_cfg* x = &exps[i];
            if (!x->used || !x->out_port || !client)
                continue;
            /* by the connect notifications (exp_conn_gen), not by comparing the connections with the
               last check's: a disconnect and a connect between two checks (a quick replug, a patchbay
               reconnect, a notification arriving after the check) look unchanged, and a device's client
               gone and back (a USB replug, a synth restarted) may come without a disconnect
               notification (PipeWire). The generation is read first: a connect notified later is seen
               at the next check */
            uint32_t gen = atomic_load(&exp_conn_gen[i]);
            const char** conns = jack_port_get_connections(x->out_port);
            int c = 0;
            if (conns) {
                while (conns[c])
                    ++c;
                jack_free(conns);
            }
            /* (a setup still pending reaches the new connection anyway: not twice) */
            if (gen != x->conn_gen_seen && c > 0 && atomic_load(&xs_mcm_served[i]) == atomic_load(&exp_mcm_req[i]))
                atomic_fetch_add(&exp_mcm_req[i], 1);
            x->conn_gen_seen = gen;
            x->connected = c;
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
    [ZYNMOD_ZP_PITCH_HIGH] = 127.0,
    /* the Envelope's (zynmod_modulators.EnvModel; its polarity: unipolar, set at the add) */
    [ZYNMOD_ZP_ENV_MODE] = 0.0,   [ZYNMOD_ZP_ATTACK] = 0.01,   [ZYNMOD_ZP_HOLD] = 0.0,
    [ZYNMOD_ZP_DECAY] = 0.3,      [ZYNMOD_ZP_SUSTAIN] = 0.7,   [ZYNMOD_ZP_RELEASE] = 0.5,
    [ZYNMOD_ZP_ATTACK_CURVE] = 0.0, [ZYNMOD_ZP_DECAY_CURVE] = 0.5, [ZYNMOD_ZP_RELEASE_CURVE] = 0.5,
    [ZYNMOD_ZP_VEL_AMOUNT] = 0.5, [ZYNMOD_ZP_KEY_TRACK] = 0.0, [ZYNMOD_ZP_KEY_CENTER] = 60.0,
    /* the MIDI CC's, the MIDI note's (its polarity, the random output's: unipolar, set at the add) */
    [ZYNMOD_ZP_SMOOTH_TIME] = 0.0, [ZYNMOD_ZP_KEY_SPAN] = 60.0, [ZYNMOD_ZP_AGE_TIME] = 1.0,
    /* the Slew's (zynmod_modulators.SlewModel) */
    [ZYNMOD_ZP_SLEW_IN] = 0.0,    [ZYNMOD_ZP_RISE] = 0.1,      [ZYNMOD_ZP_FALL] = 0.1,
    [ZYNMOD_ZP_SLEW_MODE] = 1.0};

static int slot_free_zm(int i) {
    return !zms[i].used && !zms[i].removed && !zms[i].zombie_gen;
}

int zynmod_zm_add(int kind) {
    if (kind < ZYNMOD_ZM_LFO || kind > ZYNMOD_ZM_LANES)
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
        zms[slot].exp = -1;
        for (int p = 0; p < ZYNMOD_ZP_COUNT; ++p)
            ad_store(&zm_par[slot][p], zm_defaults[p]);
        if (kind == ZYNMOD_ZM_ENV || kind == ZYNMOD_ZM_NOTE)
            ad_store(&zm_par[slot][ZYNMOD_ZP_POLARITY], 1.0);
        atomic_store(&ls_matched[slot], 0);
        atomic_store(&ls_unmatched[slot], 0);
        atomic_store(&ls_misses[slot], 0);
        atomic_store(&ls_followed[slot], 0);
        atomic_store(&ls_bip[slot], 0);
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
        link_set_locked(&m_link[slot], NULL, ZYNMOD_RING_NONE);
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

/* ---------------------------------------------------------------------------------------------
 * MPE expanders
 * ------------------------------------------------------------------------------------------- */

/* The expanders' parameters' defaults */
static const double exp_defaults[ZYNMOD_EP_COUNT] = {
    [ZYNMOD_EP_VOICES] = 4.0,    [ZYNMOD_EP_LEGATO] = 0.0,  [ZYNMOD_EP_BEND_RANGE] = 48.0,
    [ZYNMOD_EP_IN_BEND_RANGE] = 2.0, [ZYNMOD_EP_IN_MPE_BEND_RANGE] = 48.0, [ZYNMOD_EP_INPUT] = 0.0,
    [ZYNMOD_EP_STEP] = 64.0,     [ZYNMOD_EP_RELEASE_MS] = 500.0, [ZYNMOD_EP_MASTER_BEND_RANGE] = 2.0,
    [ZYNMOD_EP_SEND_BEND] = 0.0, [ZYNMOD_EP_REPEAT] = 0.0, [ZYNMOD_EP_TOOL_NOTES] = 0.0,
    [ZYNMOD_EP_NOTE_ENDS] = 0.0, [ZYNMOD_EP_CHOKE] = 0.0};

static int slot_free_exp(int i) {
    return !exps[i].used && !exps[i].removed && !exps[i].zombie_gen;
}

int zynmod_expander_add(void) {
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised) {
        gc_locked();
        for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i)
            if (slot_free_exp(i)) {
                slot = i;
                break;
            }
    }
    if (slot >= 0) {
        exp_cfg* x = &exps[slot];
        char in_name[32], out_name[32];
        snprintf(in_name, sizeof in_name, "mpe_in_%d", slot);
        snprintf(out_name, sizeof out_name, "mpe_out_%d", slot);
        if (client) {
            x->in_port = jack_port_register(client, in_name, JACK_DEFAULT_MIDI_TYPE, JackPortIsInput, 0);
            x->out_port = jack_port_register(client, out_name, JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0);
            if (!x->in_port || !x->out_port) {
                if (x->in_port)
                    jack_port_unregister(client, x->in_port);
                if (x->out_port)
                    jack_port_unregister(client, x->out_port);
                x->in_port = x->out_port = NULL;
                slot = -3;
            } else {
                snprintf(x->in_name, sizeof x->in_name, "%s", jack_port_name(x->in_port));
                snprintf(x->out_name, sizeof x->out_name, "%s", jack_port_name(x->out_port));
            }
        } else {
            snprintf(x->in_name, sizeof x->in_name, "%s:%s", client_name, in_name);
            snprintf(x->out_name, sizeof x->out_name, "%s:%s", client_name, out_name);
        }
        if (slot >= 0) {
            x->used = 1;
            x->connected = 0;
            /* its connections from now on (a notification from before the port has none of it) */
            x->conn_gen_seen = atomic_load(&exp_conn_gen[slot]);
            atomic_store(&exp_out_uuid[slot], client && x->out_port ? (uint64_t)jack_port_uuid(x->out_port) : 0);
            for (int p = 0; p < ZYNMOD_EP_COUNT; ++p)
                ad_store(&exp_par[slot][p], exp_defaults[p]);
            /* (its first setup is pending: the callback sends it at its first cycle) */
            atomic_store(&xs_mcm_served[slot], atomic_load(&exp_mcm_req[slot]) - 1);
            /* its note id counters start over */
            atomic_store(&xs_paired[slot], 0);
            atomic_store(&xs_standins[slot], 0);
            atomic_store(&xs_port_extra[slot], 0);
            atomic_store(&xs_ends_in[slot], 0);
            atomic_store(&xs_end_timeouts[slot], 0);
            atomic_store(&xs_ends_unmatched[slot], 0);
            atomic_store(&xs_ends_held[slot], 0);
            atomic_store(&xs_ends_dropped[slot], 0);
            atomic_store(&xs_ends_lost[slot], 0);
            atomic_store(&xs_ended_time[slot], 0);
            atomic_store(&xs_chokes[slot], 0);
            atomic_store(&xs_rel_taken[slot], 0);
            atomic_store(&xs_parents_in[slot], 0);
            atomic_store(&xs_replay_in[slot], 0);
            atomic_store(&xs_rnotes[slot], 0);
            atomic_store(&xs_rexpr[slot], 0);
            atomic_store(&xs_rparams[slot], 0);
            atomic_store(&xs_rdropped[slot], 0);
            atomic_store(&xs_expr_in[slot], 0);
            atomic_store(&xs_expr_unknown[slot], 0);
            atomic_store(&xs_params_in[slot], 0);
            atomic_store(&xs_expr_clamped[slot], 0);
            atomic_store(&xs_rlive[slot], 0);
            /* (no note ring yet: an old one left by the slot's last expander goes) */
            nring_set_locked(slot, NULL, 0);
            /* (ends posted before are dropped: the callback's reader starts at the writer's index) */
            atomic_store(&x_endq_r[slot], atomic_load(&x_endq_w[slot]));
            atomic_store(&x_link[slot].resumed, 0);
            atomic_store(&x_link[slot].read, 0);
            atomic_store(&x_link[slot].stale, 0);
            atomic_fetch_add(&exp_epoch[slot], 1);
            dirty = 1;
        }
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_expander_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (exps[slot].used) {
        for (int i = 0; i < ZYNMOD_MAX_ZM; ++i)
            if (zms[i].used && zms[i].exp == slot)
                zms[i].exp = -1;
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
            if (tgts[i].used && tgts[i].kind == TGT_MPE && tgts[i].exp == slot)
                remove_target_locked(i);
        link_set_locked(&x_link[slot], NULL, ZYNMOD_RING_NONE);
        exps[slot].used = 0;
        exps[slot].removed = 1;
        dirty = 1;
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

const char* zynmod_expander_in_port(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || !exps[slot].used)
        return NULL;
    return exps[slot].in_name;
}

const char* zynmod_expander_out_port(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || !exps[slot].used)
        return NULL;
    return exps[slot].out_name;
}

void zynmod_expander_set_param(int slot, int param, double value) {
    if (slot >= 0 && slot < ZYNMOD_MAX_EXPANDERS && param >= 0 && param < ZYNMOD_EP_COUNT)
        ad_store(&exp_par[slot][param], value);
}

double zynmod_expander_get_param(int slot, int param) {
    if (slot >= 0 && slot < ZYNMOD_MAX_EXPANDERS && param >= 0 && param < ZYNMOD_EP_COUNT)
        return ad_load(&exp_par[slot][param]);
    return NAN;
}

void zynmod_expander_send_mcm(int slot) {
    if (slot >= 0 && slot < ZYNMOD_MAX_EXPANDERS)
        atomic_fetch_add(&exp_mcm_req[slot], 1);
}

int zynmod_expander_info(int slot, zynmod_expander_stats* out) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || !out)
        return -1;
    memset(out, 0, sizeof *out);
    pthread_mutex_lock(&cfg_lock);
    if (!exps[slot].used) {
        pthread_mutex_unlock(&cfg_lock);
        return -1;
    }
    out->slot = slot;
    out->active = atomic_load(&xs_seen[slot]) == atomic_load(&exp_epoch[slot]);
    out->voices = atomic_load(&xs_voices[slot]);
    out->input_mpe = atomic_load(&xs_mpe[slot]);
    out->events_in = atomic_load(&xs_events_in[slot]);
    out->notes_in = atomic_load(&xs_notes_in[slot]);
    out->events_out = atomic_load(&xs_events_out[slot]);
    out->expression_out = atomic_load(&xs_expr_out[slot]);
    out->dropped = atomic_load(&xs_dropped[slot]);
    out->steals = atomic_load(&xs_steals[slot]);
    out->mcm_sent = atomic_load(&xs_mcm[slot]);
    out->connected = (uint32_t)exps[slot].connected;
    for (int v = 0; v < 16; ++v) {
        out->voice_note[v] = atomic_load(&xs_note[slot][v]);
        out->voice_state[v] = atomic_load(&xs_state[slot][v]);
        out->voice_id[v] = atomic_load(&xs_vid[slot][v]);
        out->voice_parent[v] = atomic_load(&xs_vparent[slot][v]);
        out->voice_flags[v] = atomic_load(&xs_vflags[slot][v]);
    }
    out->ring_mode = x_link[slot].cfg.ring ? x_link[slot].cfg.mode : ZYNMOD_RING_NONE;
    out->ring_resumed = atomic_load(&x_link[slot].resumed);
    out->ring_read = atomic_load(&x_link[slot].read);
    out->ring_stale = atomic_load(&x_link[slot].stale);
    out->paired = atomic_load(&xs_paired[slot]);
    out->standins = atomic_load(&xs_standins[slot]);
    out->port_extra = atomic_load(&xs_port_extra[slot]);
    out->ends_in = atomic_load(&xs_ends_in[slot]);
    out->end_timeouts = atomic_load(&xs_end_timeouts[slot]);
    out->ends_unmatched = atomic_load(&xs_ends_unmatched[slot]);
    out->ends_held = atomic_load(&xs_ends_held[slot]);
    out->ends_dropped = atomic_load(&xs_ends_dropped[slot]);
    out->ends_lost = atomic_load(&xs_ends_lost[slot]);
    out->ended_by_time = atomic_load(&xs_ended_time[slot]);
    out->chokes = atomic_load(&xs_chokes[slot]);
    out->releasing_taken = atomic_load(&xs_rel_taken[slot]);
    out->parents_in = atomic_load(&xs_parents_in[slot]);
    out->replay_in = atomic_load(&xs_replay_in[slot]);
    const zynring* nr = (const zynring*)x_nring[slot].mem;
    out->note_ring = nr != NULL;
    out->note_ring_live = nr && atomic_load(&xs_rlive[slot]);
    out->ring_notes_out = atomic_load(&xs_rnotes[slot]);
    out->ring_expr_out = atomic_load(&xs_rexpr[slot]);
    out->ring_params_out = atomic_load(&xs_rparams[slot]);
    out->ring_dropped = atomic_load(&xs_rdropped[slot]);
    out->ring_evicted = nr ? __atomic_load_n(&nr->evicted, __ATOMIC_RELAXED) : 0;
    out->expr_in = atomic_load(&xs_expr_in[slot]);
    out->expr_unknown = atomic_load(&xs_expr_unknown[slot]);
    out->params_in = atomic_load(&xs_params_in[slot]);
    out->expr_clamped = atomic_load(&xs_expr_clamped[slot]);
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

int zynmod_expander_note_end(int slot, int chan, int key, int kind) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || kind < ZYNMOD_END_PLUGIN || kind > ZYNMOD_END_LOST)
        return -1;
    if (kind != ZYNMOD_END_LOST && (chan < 0 || chan > 15 || key < 0 || key > 127))
        return -1;
    uint32_t w = atomic_load_explicit(&x_endq_w[slot], memory_order_relaxed);
    do {
        if (w - atomic_load_explicit(&x_endq_r[slot], memory_order_acquire) >= X_ENDQ) {
            atomic_fetch_add_explicit(&xs_ends_dropped[slot], 1, memory_order_relaxed);
            return -1;
        }
    } while (!atomic_compare_exchange_weak_explicit(&x_endq_w[slot], &w, w + 1, memory_order_acq_rel,
                                                    memory_order_relaxed));
    x_end_ev* q = &x_endq[slot][w % X_ENDQ];
    q->chan = (uint8_t)chan;
    q->key = (uint8_t)key;
    q->kind = (uint8_t)kind;
    atomic_store_explicit(&q->seq, w + 1, memory_order_release);
    return 0;
}

/* ---- Note rings (N3, the CLAP output mode) ---- */

static size_t note_ring_bytes(void) {
    return sizeof(zynring) + (size_t)ZYNMOD_NOTE_RING_SIZE * sizeof(zynring_midi);
}

int zynmod_note_ring_create(void) {
    int fd = memfd_create("zynmod-notes", MFD_CLOEXEC);
    if (fd < 0)
        return -1;
    size_t size = note_ring_bytes();
    void* mem = MAP_FAILED;
    if (!ftruncate(fd, (off_t)size))
        mem = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (mem == MAP_FAILED) {
        close(fd);
        return -2;
    }
    zynring_init((zynring*)mem, ZYNMOD_NOTE_RING_SIZE, sizeof(zynring_midi));
    munmap(mem, size);
    return fd;
}

static void offline_wait_cycle(void);

/* An expander's note ring (cfg_lock held): mem (a mapping of size bytes, NULL none) published, the callback's ack
   awaited (offline: no cycle running; the next one takes it at its start), the old mapping unmapped */
static void nring_set_locked(int slot, void* mem, size_t size) {
    note_ring* nr = &x_nring[slot];
    void* old = nr->mem;
    size_t old_size = nr->size;
    if (mem == old)
        return;
    nr->mem = mem;
    nr->size = size;
    uint32_t g = ++nr->gen ? nr->gen : ++nr->gen;
    atomic_store(&nr->req, (zynring*)mem);
    atomic_store(&nr->req_gen, g);
    if (client) {
        for (int i = 0; i < 1000 && atomic_load(&nr->ack) != g; ++i) {
            struct timespec ts = {0, 1000000};
            nanosleep(&ts, NULL);
        }
        if (atomic_load(&nr->ack) != g)
            fprintf(stderr, "zynmod: the callback didn't take a note ring within 1 s\n");
    } else {
        offline_wait_cycle();
    }
    if (old)
        munmap(old, old_size);
}

int zynmod_expander_set_note_ring(int slot, int fd) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS)
        return -1;
    void* mem = NULL;
    size_t size = 0;
    if (fd >= 0) {
        struct stat st;
        if (fstat(fd, &st) || st.st_size < (off_t)sizeof(zynring))
            return -1;
        size = (size_t)st.st_size;
        mem = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (mem == MAP_FAILED)
            return -1;
        const zynring* r = (const zynring*)mem;
        if (zynring_check(r, ZYNRING_VERSION, sizeof(zynring_midi)) ||
            (size - sizeof(zynring)) / sizeof(zynring_midi) < r->capacity) {
            munmap(mem, size);
            return -1;
        }
    }
    pthread_mutex_lock(&cfg_lock);
    int res = 0;
    if (mem && (!initialised || !exps[slot].used)) {
        munmap(mem, size);
        res = -1;
    } else {
        nring_set_locked(slot, mem, size);
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

/* Offline, after an attachment was published (seq_cst): the end of the offline cycle that runs now, if one does (it
   may still read the old attachment; a cycle starting later reads the new one: its seq_cst increment of offline_seq
   comes after this load, its load of the attachment after that). Only that one cycle: waiting for a moment without
   a cycle instead never ends while another thread runs them back to back (the stress test: each change then took
   the wait's whole bound and gave the old cursor back under a running cycle anyway) */
static void offline_wait_cycle(void) {
    unsigned s = atomic_load(&offline_seq);
    if (!(s & 1))
        return;
    for (int i = 0; i < 20000 && atomic_load(&offline_seq) == s; ++i) {
        struct timespec ts = {0, 50000};
        nanosleep(&ts, NULL);
    }
    if (atomic_load(&offline_seq) == s)
        fprintf(stderr, "zynmod: an offline cycle didn't end within 1 s\n");
}

int zynmod_set_lane_ring(void* ring) {
    zynlanes_ring* r = (zynlanes_ring*)ring;
    if (r && zynlanes_check(r))
        return -1;
    pthread_mutex_lock(&cfg_lock);
    if (r == lane_cfg.ring) {
        pthread_mutex_unlock(&cfg_lock);
        return 0;
    }
    /* the new ring's cursor (claimed here: live at the write index), published to the callback */
    int c = -1;
    if (r && (c = zynring_claim(&r->hdr)) < 0) {
        pthread_mutex_unlock(&cfg_lock);
        return -2;
    }
    lane_att* att = &lane_att_pool[lane_att_gen % LANE_ATT_POOL];
    att->ring = r;
    att->cursor = c;
    att->gen = ++lane_att_gen ? lane_att_gen : ++lane_att_gen;
    lane_att old = lane_cfg;
    lane_cfg = *att;
    atomic_store(&lane_att_req, att);       /* (seq_cst: against offline_seq, offline_wait_cycle) */
    if (client) {
        /* the callback takes it: then the old ring isn't read any more and may go once this returns */
        for (int i = 0; i < 1000 && atomic_load(&lane_att_ack) != att->gen; ++i) {
            struct timespec ts = {0, 1000000};
            nanosleep(&ts, NULL);
        }
        if (atomic_load(&lane_att_ack) != att->gen)
            fprintf(stderr, "zynmod: the callback didn't take the clip lanes ring within 1 s\n");
    } else {
        /* offline the callback runs in zynmod_offline_process (the caller's thread, or another one: the stress
           test): a cycle that runs now may still read the old ring; the next one takes the new attachment */
        offline_wait_cycle();
    }
    if (old.ring)
        zynring_unclaim(&old.ring->hdr, old.cursor);
    pthread_mutex_unlock(&cfg_lock);
    return 0;
}

/* A ring link's new attachment (cfg_lock held): a cursor claimed on ring (NULL: none), published, the callback's ack
   awaited (offline: no cycle running), the old cursor given back. 0, -1 another version, -2 no free cursor */
static int link_set_locked(ring_link* lk, zynring* r, int mode) {
    if (r && zynring_check(r, ZYNRING_VERSION, sizeof(zynring_midi)))
        return -1;
    if (!r)
        mode = ZYNMOD_RING_NONE;
    if (r == lk->cfg.ring && mode == lk->cfg.mode)
        return 0;
    int c = lk->cfg.cursor;
    if (r != lk->cfg.ring) {
        c = -1;
        if (r && (c = zynring_claim(r)) < 0)
            return -2;
    }
    ring_att* att = &lk->pool[lk->gen % RING_ATT_POOL];
    att->ring = r;
    att->cursor = c;
    att->mode = mode;
    att->gen = ++lk->gen ? lk->gen : ++lk->gen;
    ring_att old = lk->cfg;
    lk->cfg = *att;
    atomic_store(&lk->req, att);
    if (client) {
        for (int i = 0; i < 1000 && atomic_load(&lk->ack) != att->gen; ++i) {
            struct timespec ts = {0, 1000000};
            nanosleep(&ts, NULL);
        }
        if (atomic_load(&lk->ack) != att->gen)
            fprintf(stderr, "zynmod: the callback didn't take a router ring within 1 s\n");
    } else {
        offline_wait_cycle();
    }
    if (old.ring && old.ring != r)
        zynring_unclaim(old.ring, old.cursor);
    return 0;
}

int zynmod_expander_set_ring(int slot, void* ring, int mode) {
    if (slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || (ring && mode != ZYNMOD_RING_INPUT && mode != ZYNMOD_RING_PAIR))
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = (ring && !exps[slot].used) ? -1 : link_set_locked(&x_link[slot], (zynring*)ring, mode);
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_midi_in_set_ring(int slot, void* ring) {
    if (slot < 0 || slot >= ZYNMOD_MAX_MIDI_IN)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = (ring && !midis[slot].used) ? -1 : link_set_locked(&m_link[slot], (zynring*)ring, ZYNMOD_RING_INPUT);
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_lanes_info(int zm, zynmod_lanes_stats* out) {
    if (zm < 0 || zm >= ZYNMOD_MAX_ZM || !out)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int ok = zms[zm].used && zms[zm].kind == ZYNMOD_ZM_LANES;
    pthread_mutex_unlock(&cfg_lock);
    if (!ok)
        return -1;
    memset(out, 0, sizeof *out);
    pthread_mutex_lock(&cfg_lock);
    zynlanes_ring* r = lane_cfg.ring;
    pthread_mutex_unlock(&cfg_lock);
    out->slot = zm;
    out->ring = r != NULL;
    out->matched = atomic_load(&ls_matched[zm]);
    out->unmatched = atomic_load(&ls_unmatched[zm]);
    out->misses = atomic_load(&ls_misses[zm]);
    out->bipolar = atomic_load(&ls_bip[zm]);
    out->followed = atomic_load(&ls_followed[zm]);
    if (r) {
        out->ring_pushed = __atomic_load_n(&r->hdr.pushed, __ATOMIC_RELAXED);
        out->ring_dropped = __atomic_load_n(&r->hdr.dropped, __ATOMIC_RELAXED);
        out->ring_evicted = __atomic_load_n(&r->hdr.evicted, __ATOMIC_RELAXED);
        out->resumed = atomic_load(&lr_resumed);
    }
    return 0;
}

int zynmod_zm_set_expander(int zm, int expander) {
    if (zm < 0 || zm >= ZYNMOD_MAX_ZM || expander < -1 || expander >= ZYNMOD_MAX_EXPANDERS)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (zms[zm].used && (expander < 0 || exps[expander].used)) {
        if (zms[zm].exp != expander) {
            zms[zm].exp = expander;
            dirty = 1;
        }
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_target_mpe(int expander, int dim, int cc, const zynmod_map* map, double base) {
    if (!valid_map(map) || expander < 0 || expander >= ZYNMOD_MAX_EXPANDERS || dim < ZYNMOD_MPE_PITCH ||
        dim > ZYNMOD_MPE_CC || cc < 0 || cc > 127)
        return -2;
    if (dim != ZYNMOD_MPE_CC)
        cc = 0;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised && exps[expander].used) {
        gc_locked();
        int extra = 0;
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS && slot == -1; ++i) {
            if (!tgts[i].used || tgts[i].kind != TGT_MPE || tgts[i].exp != expander)
                continue;
            if (tgts[i].dim == dim && tgts[i].cc == cc)
                slot = -3;      /* one target per dimension */
            else if (tgts[i].dim == ZYNMOD_MPE_CC && tgts[i].cc != X_TIMBRE_CC)
                ++extra;
        }
        if (slot == -1 && dim == ZYNMOD_MPE_CC && cc != X_TIMBRE_CC && extra >= ZYNMOD_MPE_DIMS - 3)
            slot = -4;          /* no dimension left */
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
        t->kind = TGT_MPE;
        t->map = *map;
        t->exp = expander;
        t->dim = dim;
        t->cc = cc;
        snprintf(t->name, sizeof t->name, "mpe %d dim %d cc %d", expander, dim, cc);
        ad_store(&base_v[slot], base);
        atomic_fetch_add(&tgt_epoch[slot], 1);
        atomic_store(&mon_t[slot].active, 0);
        atomic_store(&mon_t[slot].updates, 0);
        dirty = 1;
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_target_mpe_param(int expander, uint32_t param_id, const zynmod_map* map, double base) {
    if (!valid_map(map) || expander < 0 || expander >= ZYNMOD_MAX_EXPANDERS)
        return -2;
    pthread_mutex_lock(&cfg_lock);
    int slot = -1;
    if (initialised && exps[expander].used) {
        gc_locked();
        int n = 0;
        for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS && slot == -1; ++i) {
            if (!tgts[i].used || tgts[i].kind != TGT_MPE || tgts[i].exp != expander || tgts[i].dim != ZYNMOD_MPE_PARAM)
                continue;
            if (tgts[i].param_id == param_id)
                slot = -3;      /* one target per parameter */
            ++n;
        }
        if (slot == -1 && n >= ZYNMOD_MPE_PARAMS)
            slot = -4;          /* none left */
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
        t->kind = TGT_MPE;
        t->map = *map;
        t->exp = expander;
        t->dim = ZYNMOD_MPE_PARAM;
        t->cc = 0;
        t->param_id = param_id;
        snprintf(t->name, sizeof t->name, "mpe %d param %u", expander, param_id);
        ad_store(&base_v[slot], base);
        atomic_fetch_add(&tgt_epoch[slot], 1);
        atomic_store(&mon_t[slot].active, 0);
        atomic_store(&mon_t[slot].updates, 0);
        dirty = 1;
    }
    pthread_mutex_unlock(&cfg_lock);
    return slot;
}

int zynmod_binding_reduce(int slot, int reduce) {
    if (slot < 0 || slot >= ZYNMOD_MAX_BINDINGS || reduce < ZYNMOD_REDUCE_LAST || reduce > ZYNMOD_REDUCE_MEAN)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    if (binds[slot].used) {
        if (binds[slot].reduce != reduce) {
            binds[slot].reduce = reduce;
            dirty = 1;
        }
        res = 0;
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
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
        b->reduce = ZYNMOD_REDUCE_LAST;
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
    /* the expanders: the fixed dimensions (pitch, pressure, timbre), then their targets' other CCs */
    int exp_index[ZYNMOD_MAX_EXPANDERS];
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i) {
        exp_index[i] = -1;
        if (!exps[i].used)
            continue;
        t_exp* te = &t->exp[t->n_exp];
        te->slot = i;
        te->epoch = atomic_load(&exp_epoch[i]);
        te->in_port = exps[i].in_port;
        te->out_port = exps[i].out_port;
        te->n_dims = 3;
        te->dim[0] = ZYNMOD_MPE_PITCH;
        te->dim[1] = ZYNMOD_MPE_PRESSURE;
        te->dim[2] = ZYNMOD_MPE_CC;
        te->cc[0] = te->cc[1] = 0;
        te->cc[2] = X_TIMBRE_CC;
        for (int d = 0; d < ZYNMOD_MPE_DIMS; ++d)
            te->tgt[d] = -1;
        te->n_params = 0;
        for (int k = ZYNMOD_MAX_CV_OUT; k < ZYNMOD_MAX_TARGETS && te->n_dims < ZYNMOD_MPE_DIMS; ++k)
            if (tgts[k].used && tgts[k].kind == TGT_MPE && tgts[k].exp == i && tgts[k].dim == ZYNMOD_MPE_CC &&
                tgts[k].cc != X_TIMBRE_CC) {
                te->dim[te->n_dims] = ZYNMOD_MPE_CC;
                te->cc[te->n_dims] = (uint8_t)tgts[k].cc;
                te->n_dims++;
            }
        exp_index[i] = t->n_exp++;
    }
    for (int z = 0; z < n_z; ++z) {
        int i = zorder[z];
        t_zm* tz = &t->zm[t->n_zm++];
        tz->slot = i;
        tz->epoch = atomic_load(&zm_epoch[i]);
        tz->kind = zms[i].kind;
        tz->midi = zms[i].midi >= 0 ? midi_index[zms[i].midi] : -1;
        /* poly: an expander's voices (MIDI CC stays mono: a CC is the channel's) */
        tz->exp = zms[i].exp >= 0 && zms[i].kind != ZYNMOD_ZM_CC ? (int16_t)exp_index[zms[i].exp] : -1;
        for (int q = 0; q < ZYNMOD_ZM_OUTPUTS; ++q) {
            tz->out_src[q] = -1;
            tz->red[q][0] = tz->red[q][1] = tz->red[q][2] = -1;
        }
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
        s->poly = 0;
        s->pslot = 0;
        s->exp = -1;
        s->rbase = -1;
        s->reduce = 0;
        if (s->kind == SRC_ZM) {
            s->zm = (int16_t)zpos[srcs[i].zm];
            s->output = (int16_t)srcs[i].output;
            t->zm[s->zm].out_src[s->output] = (int16_t)t->n_src;
            if (t->zm[s->zm].exp >= 0) {
                s->poly = 1;
                s->pslot = (int16_t)(i - ZYNMOD_MAX_CV_IN);
                s->exp = t->zm[s->zm].exp;
            }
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
    /* the expanders' per-voice targets */
    for (int i = ZYNMOD_MAX_CV_OUT; i < ZYNMOD_MAX_TARGETS; ++i)
        if (tgts[i].used && tgts[i].kind == TGT_MPE && exp_index[tgts[i].exp] >= 0)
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
        tg->exp = -1;
        if (tg->kind == TGT_MPE) {
            t_exp* te = &t->exp[exp_index[tgts[i].exp]];
            tg->exp = (int16_t)exp_index[tgts[i].exp];
            for (int d = 0; d < te->n_dims; ++d)
                if (te->dim[d] == tgts[i].dim && (tgts[i].dim != ZYNMOD_MPE_CC || te->cc[d] == tgts[i].cc))
                    te->tgt[d] = (int16_t)(t->n_tgt - 1);
            if (tgts[i].dim == ZYNMOD_MPE_PARAM && te->n_params < ZYNMOD_MPE_PARAMS) {
                te->param_id[te->n_params] = tgts[i].param_id;
                te->ptgt[te->n_params++] = (int16_t)(t->n_tgt - 1);
            }
        }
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
                const t_src* ts = &t->src[tb->src];
                int per_voice = tg->kind == TGT_MPE && ts->exp == tg->exp;
                if (ts->poly && !per_voice && b->reduce != ZYNMOD_REDUCE_LAST) {
                    /* a poly source to a mono target: its max, sum or mean row */
                    int16_t* red = &t->zm[ts->zm].red[ts->output][b->reduce - 1];
                    if (*red < 0 && t->n_red < ZYNMOD_MAX_REDUCED) {
                        int r = t->n_src + t->n_red++;
                        t_src* rs = &t->src[r];
                        memset(rs, 0, sizeof *rs);
                        rs->kind = SRC_REDUCED;
                        rs->zm = -1;
                        rs->exp = -1;
                        rs->rbase = (int16_t)tb->src;
                        rs->reduce = (int16_t)b->reduce;
                        *red = (int16_t)r;
                    }
                    if (*red >= 0)
                        tb->src = (uint16_t)*red;
                }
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
    for (int i = 0; i < ZYNMOD_MAX_EXPANDERS; ++i)
        if (exps[i].removed) {
            exps[i].removed = 0;
            exps[i].zombie_gen = t->gen;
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
    atomic_fetch_add(&offline_seq, 1);      /* (seq_cst, odd: against the attachments' stores, offline_wait_cycle) */
    run_cycle(nframes, offline_frame);
    atomic_fetch_add(&offline_seq, 1);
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
    e->flags = 0;
    e->id = 0;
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

int zynmod_offline_expander_midi(int slot, uint32_t frame, const uint8_t* data, uint32_t size) {
    if (!offline || slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || !data || size < 1 || size > 3 ||
        off_xin_n[slot] >= ZYNMOD_MPE_IN_EVENTS)
        return -1;
    off_xev* e = &off_xin[slot][off_xin_n[slot]++];
    e->frame = frame;
    e->size = (uint8_t)size;
    memset(e->data, 0, sizeof e->data);
    memcpy(e->data, data, size);
    e->id = e->parent = 0;
    e->flags = 0;
    e->zmip = -1;
    return 0;
}

int zynmod_offline_expander_event(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id,
                                  uint32_t flags) {
    if (zynmod_offline_expander_midi(slot, frame, data, size))
        return -1;
    off_xev* e = &off_xin[slot][off_xin_n[slot] - 1];
    e->id = id;
    e->parent = 0;
    e->flags = (uint8_t)flags;
    return 0;
}

int zynmod_offline_expander_event_parent(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id,
                                         uint32_t parent, uint32_t flags) {
    if (zynmod_offline_expander_event(slot, frame, data, size, id, flags))
        return -1;
    off_xin[slot][off_xin_n[slot] - 1].parent = parent;
    return 0;
}

int zynmod_offline_expander_event_src(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id,
                                      uint32_t parent, uint32_t flags, int zmip) {
    if (zynmod_offline_expander_event_parent(slot, frame, data, size, id, parent, flags))
        return -1;
    off_xin[slot][off_xin_n[slot] - 1].zmip = zmip;
    return 0;
}

int zynmod_offline_midi_id(int slot, uint32_t frame, const uint8_t* data, uint32_t size, uint32_t id) {
    if (zynmod_offline_midi(slot, frame, data, size))
        return -1;
    off_midi[slot][off_midi_n[slot] - 1].id = id;
    return 0;
}

int zynmod_offline_expander_output(int slot, uint32_t* frames, uint8_t* data, int n) {
    if (!offline || slot < 0 || slot >= ZYNMOD_MAX_EXPANDERS || !frames || !data)
        return -1;
    int k = off_xout_n[slot] < n ? off_xout_n[slot] : n;
    for (int i = 0; i < k; ++i) {
        frames[i] = off_xout[slot][i].frame;
        memcpy(&data[3 * i], off_xout[slot][i].data, 3);
    }
    return k;
}

int zynmod_offline_capture_voices(int slot) {
    if (!offline || slot < 0 || slot >= ZYNMOD_MAX_SOURCES)
        return -1;
    pthread_mutex_lock(&cfg_lock);
    int res = -1;
    for (int c = 0; c < OFF_CAPTURE && res < 0; ++c)
        if (off_cap_slot[c] == slot)
            res = 0;
    for (int c = 0; c < OFF_CAPTURE && res < 0; ++c) {
        if (off_cap_slot[c] >= 0)
            continue;
        off_cap[c] = calloc((size_t)ZYNMOD_ZM_MAX_VOICES * offline_max_frames, sizeof(double));
        if (off_cap[c]) {
            off_cap_slot[c] = slot;
            res = 0;
        }
    }
    pthread_mutex_unlock(&cfg_lock);
    return res;
}

int zynmod_offline_source_voice_values(int slot, int voice, double* out, int n) {
    if (!offline || !out || voice < 0 || voice >= ZYNMOD_ZM_MAX_VOICES)
        return -1;
    for (int c = 0; c < OFF_CAPTURE; ++c) {
        if (off_cap_slot[c] != slot || !off_cap[c])
            continue;
        if (n > (int)offline_max_frames)
            n = (int)offline_max_frames;
        memcpy(out, off_cap[c] + (size_t)voice * offline_max_frames, (size_t)n * sizeof(double));
        return n;
    }
    return -1;
}

int zynmod_alloc_run(int kind, int voices, int options, const uint8_t* events, const uint32_t* ids, int n,
                     uint8_t* out, int max_out) {
    zm_allocator a;
    if (kind == ZM_ALLOC_POLY)
        zm_alloc_init_poly(&a, voices, options);
    else
        zm_alloc_init(&a, ZM_ALLOC_MONO, options);
    zm_voice_event ev[ZM_ALLOC_MAX_EVENTS];
    int total = 0;
    for (int i = 0; i < n; ++i) {
        uint8_t st = events[3 * i], d1 = events[3 * i + 1] & 0x7F, d2 = events[3 * i + 2] & 0x7F;
        uint8_t type = st & 0xF0, c = st & 0x0F;
        int k = 0;
        if (type == 0x90 && d2 > 0)
            k = zm_alloc_note_on_id(&a, c, d1, d2, ids ? ids[i] : 0, ev);
        else if (type == 0x80 || type == 0x90)
            k = zm_alloc_note_off_id(&a, c, d1, type == 0x80 ? d2 : ZM_RELEASE_VEL, ids ? ids[i] : 0, ev);
        else if (type == 0xB0 && d1 == 64)
            k = zm_alloc_sustain(&a, d2 >= 64, ev);
        else if (type == 0xB0 && (d1 == 120 || d1 == 123))
            k = zm_alloc_all_off(&a, ev);
        else if (st == 0xF4)
            /* (not MIDI: voice d1's note end) */
            zm_alloc_end(&a, d1);
        for (int j = 0; j < k && total < max_out; ++j)
            memcpy(&out[sizeof(zm_voice_event) * total++], &ev[j], sizeof(zm_voice_event));
    }
    return total;
}

/* ---------------------------------------------------------------------------------------------
 * ZM Arp: the arpeggiators' JACK client (zynmod.h "ZM Arp", zynmod_arp.h the core)
 * ------------------------------------------------------------------------------------------- */

typedef struct {
    zynring hdr;
    zynring_midi ev[ZYNMOD_ARP_RING_SIZE];
} arp_ring_t;
typedef struct {
    _Atomic int used;
    jack_port_t* in;
    jack_port_t* out;
    adouble par[ZYNMOD_ARP_COUNT];
    _Atomic(zynring*) in_req;   /* the input ring asked for */
    _Atomic uint32_t reset_req;
    /* the callback's */
    zynring* in_ring;
    int in_cursor;
    uint32_t reset_seen;
    int live;                   /* the callback runs it (reset at add) */
    zm_arp core;
    _Atomic uint32_t st_steps, st_held, st_read;
} arp_slot_t;
static arp_slot_t arps[ZYNMOD_MAX_ARPS];
static arp_ring_t arp_rings[ZYNMOD_MAX_ARPS];
static jack_client_t* arp_client = NULL;
static char arp_client_name[64];
static pthread_mutex_t arp_lock = PTHREAD_MUTEX_INITIALIZER;
/* the arp client's transport: the beat at the cycle's start, beats per frame */
static struct {
    int init, rolling;
    double beat, bpf;
    double jump;            /* this cycle's relocation (the new beat - the predicted one), 0 none */
    uint32_t n;
} arp_tp;

static void arp_transport(uint32_t nframes, uint32_t rate) {
    jack_position_t pos;
    jack_transport_state_t state = jack_transport_query(arp_client, &pos);
    int rolling = state == JackTransportRolling;
    double factor = ad_load(&tempo_factor), bpm_py = ad_load(&tempo_bpm);
    if (!(factor > 0.0))
        factor = 1.0;
    double bpm = 0.0, T = 0.0;
    int bbt = (pos.valid & JackPositionBBT) && pos.beats_per_bar > 0 && pos.ticks_per_beat > 0 && pos.beats_per_minute > 0;
    if (bbt) {
        bpm = pos.beats_per_minute * factor;
        T = (pos.bar - 1) * (double)pos.beats_per_bar + (pos.beat - 1) + pos.tick / pos.ticks_per_beat;
    }
    if (!(rolling && bbt))
        bpm = bpm_py > 0.0 ? bpm_py * factor : (bbt ? bpm : 120.0 * factor);
    double pred = arp_tp.init ? arp_tp.beat + arp_tp.n * arp_tp.bpf : 0.0;
    /* rolling: the transport's beat (a start or a locate jumps there), else on from the last at the tempo */
    arp_tp.jump = 0.0;
    if (rolling && bbt && (!arp_tp.rolling || fabs(T - pred) > TP_JUMP)) {
        if (arp_tp.init)
            arp_tp.jump = T - pred;
        arp_tp.beat = T;
    } else {
        arp_tp.beat = pred;
    }
    arp_tp.rolling = rolling && bbt;
    arp_tp.bpf = bpm / 60.0 / (rate ? rate : 48000);
    arp_tp.n = nframes;
    arp_tp.init = 1;
}

static int arp_process(jack_nframes_t nframes, void* arg) {
    (void)arg;
    jack_nframes_t frame0 = jack_last_frame_time(arp_client);
    arp_transport(nframes, jack_get_sample_rate(arp_client));
    for (int s = 0; s < ZYNMOD_MAX_ARPS; ++s) {
        arp_slot_t* a = &arps[s];
        int used = atomic_load_explicit(&a->used, memory_order_acquire);
        zynring* req = used ? atomic_load_explicit(&a->in_req, memory_order_acquire) : NULL;
        if (req != a->in_ring) {
            if (a->in_ring)
                zynring_unclaim(a->in_ring, a->in_cursor);
            a->in_cursor = req ? zynring_claim(req) : -1;
            a->in_ring = a->in_cursor >= 0 ? req : NULL;
        } else if (a->in_ring) {
            zynring_resume(a->in_ring, a->in_cursor);
        }
        if (!used || !a->in || !a->out)
            continue;
        if (used == 2) {
            /* removed: its sounding note ends, the slot is free */
            void* obuf = jack_port_get_buffer(a->out, nframes);
            jack_midi_clear_buffer(obuf);
            zm_arp_ev off[2];
            int n = a->live ? zm_arp_reset(&a->core, 0, off, 2) : 0;
            for (int i = 0; i < n; ++i)
                jack_midi_event_write(obuf, 0, off[i].data, off[i].size);
            if (a->in_ring)
                zynring_unclaim(a->in_ring, a->in_cursor);
            a->in_ring = NULL;
            a->in_cursor = -1;
            a->live = 0;
            atomic_store_explicit(&a->used, 0, memory_order_release);
            continue;
        }
        if (!a->live) {
            zm_arp_init(&a->core);
            a->reset_seen = atomic_load(&a->reset_req);
            a->live = 1;
        }
        void* obuf = jack_port_get_buffer(a->out, nframes);
        jack_midi_clear_buffer(obuf);
        a->core.mode = (int)ad_load(&a->par[ZYNMOD_ARP_MODE]);
        a->core.rate = ad_load(&a->par[ZYNMOD_ARP_RATE]);
        a->core.octaves = (int)ad_load(&a->par[ZYNMOD_ARP_OCTAVES]);
        a->core.gate = ad_load(&a->par[ZYNMOD_ARP_GATE]);
        a->core.latch = ad_load(&a->par[ZYNMOD_ARP_LATCH]) != 0.0;
        a->core.rolling = arp_tp.rolling;
        if (arp_tp.jump != 0.0)
            /* (the transport started or moved: the steps on its grid from here) */
            zm_arp_relocate(&a->core, arp_tp.beat, arp_tp.jump);
        static zm_arp_ev in[ZM_ARP_EVENTS], out[ZM_ARP_EVENTS];
        int n_in = 0, n_out = 0;
        uint32_t reset = atomic_load_explicit(&a->reset_req, memory_order_relaxed);
        if (reset != a->reset_seen) {
            a->reset_seen = reset;
            n_out = zm_arp_reset(&a->core, 0, out, ZM_ARP_EVENTS);
        }
        if (a->in_ring) {
            uint32_t i = zynring_read_index(a->in_ring, a->in_cursor), end = zynring_written(a->in_ring);
            for (; i != end && n_in < ZM_ARP_EVENTS; ++i) {
                const zynring_midi* r = (const zynring_midi*)zynring_at(a->in_ring, i);
                int32_t off = zynring_frame_offset(r->frame, frame0);
                if (off >= (int32_t)nframes)
                    break;
                atomic_fetch_add_explicit(&a->st_read, 1, memory_order_relaxed);
                if (!r->size || r->size > 3 || (r->flags & (ZYNRING_MIDI_UMP | ZYNRING_MIDI_DERIVED)))
                    continue;
                zm_arp_ev* e = &in[n_in++];
                e->frame = off < 0 ? 0 : (uint32_t)off;
                e->size = r->size;
                memcpy(e->data, r->data, 3);
                e->id = r->id;
                e->parent = 0;
            }
            zynring_release(a->in_ring, a->in_cursor, i);
        } else {
            void* ibuf = jack_port_get_buffer(a->in, nframes);
            uint32_t count = jack_midi_get_event_count(ibuf);
            for (uint32_t j = 0; j < count && n_in < ZM_ARP_EVENTS; ++j) {
                jack_midi_event_t ev;
                if (jack_midi_event_get(&ev, ibuf, j) || !ev.size || ev.size > 3)
                    continue;
                zm_arp_ev* e = &in[n_in++];
                e->frame = ev.time;
                e->size = (uint8_t)ev.size;
                memset(e->data, 0, 3);
                memcpy(e->data, ev.buffer, ev.size);
                e->id = e->parent = 0;
            }
        }
        n_out += zm_arp_process(&a->core, in, n_in, arp_tp.beat, arp_tp.bpf, nframes, out + n_out, ZM_ARP_EVENTS - n_out);
        zynring* ring = &arp_rings[s].hdr;
        int tap = 0;
        if (zynring_has_reader(ring)) {
            zynring_watchdog(ring);
            tap = zynring_has_reader(ring);
        }
        for (int i = 0; i < n_out; ++i) {
            const zm_arp_ev* e = &out[i];
            jack_midi_event_write(obuf, e->frame < nframes ? e->frame : nframes - 1, e->data, e->size);
            if (tap) {
                zynring_midi_meta meta = {frame0 + e->frame, e->id, e->parent, ZYNRING_MIDI_NO_ZMIP, ZYNRING_MIDI_NO_ZMOP,
                                          0, (uint8_t)(e->data[0] < 0xF0 ? e->data[0] & 0x0F : ZYNRING_MIDI_NONE),
                                          (uint8_t)(e->size > 1 && (e->data[0] & 0xE0) == 0x80 ? e->data[1] : ZYNRING_MIDI_NONE)};
                zynring_midi_push(ring, &meta, e->data, e->size);
            }
        }
        atomic_store_explicit(&a->st_steps, a->core.steps, memory_order_relaxed);
        atomic_store_explicit(&a->st_held, (uint32_t)a->core.n_held, memory_order_relaxed);
    }
    return 0;
}

static int arp_client_open_locked(void) {
    if (arp_client)
        return 0;
    jack_status_t status;
    arp_client = jack_client_open("zynmod_arp", JackNoStartServer, &status);
    if (!arp_client)
        return -1;
    snprintf(arp_client_name, sizeof arp_client_name, "%s", jack_get_client_name(arp_client));
    for (int s = 0; s < ZYNMOD_MAX_ARPS; ++s)
        if (arp_rings[s].hdr.magic != ZYNRING_MAGIC)
            zynring_init(&arp_rings[s].hdr, ZYNMOD_ARP_RING_SIZE, sizeof(zynring_midi));
    jack_set_process_callback(arp_client, arp_process, NULL);
    if (jack_activate(arp_client)) {
        jack_client_close(arp_client);
        arp_client = NULL;
        arp_client_name[0] = 0;
        return -1;
    }
    return 0;
}

int zynmod_arp_add(void) {
    pthread_mutex_lock(&arp_lock);
    int slot = -1;
    if (arp_client_open_locked() == 0) {
        for (int s = 0; s < ZYNMOD_MAX_ARPS; ++s) {
            arp_slot_t* a = &arps[s];
            if (atomic_load(&a->used))
                continue;
            char name[32];
            if (!a->in) {
                snprintf(name, sizeof name, "arp%d_in", s);
                a->in = jack_port_register(arp_client, name, JACK_DEFAULT_MIDI_TYPE, JackPortIsInput, 0);
            }
            if (!a->out) {
                snprintf(name, sizeof name, "arp%d_out", s);
                a->out = jack_port_register(arp_client, name, JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0);
            }
            if (!a->in || !a->out)
                break;
            ad_store(&a->par[ZYNMOD_ARP_MODE], ZM_ARP_UP);
            ad_store(&a->par[ZYNMOD_ARP_RATE], 4.0);
            ad_store(&a->par[ZYNMOD_ARP_OCTAVES], 1.0);
            ad_store(&a->par[ZYNMOD_ARP_GATE], 0.5);
            ad_store(&a->par[ZYNMOD_ARP_LATCH], 0.0);
            atomic_store(&a->in_req, NULL);
            atomic_store(&a->st_steps, 0);
            atomic_store(&a->st_held, 0);
            atomic_store(&a->st_read, 0);
            a->live = 0;
            atomic_store_explicit(&a->used, 1, memory_order_release);
            slot = s;
            break;
        }
    }
    pthread_mutex_unlock(&arp_lock);
    return slot;
}

int zynmod_arp_remove(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ARPS)
        return -1;
    pthread_mutex_lock(&arp_lock);
    arp_slot_t* a = &arps[slot];
    atomic_store(&a->in_req, NULL);
    /* the callback ends its note and frees the slot (the ports stay for the next one of the slot) */
    if (atomic_load(&a->used) == 1)
        atomic_store_explicit(&a->used, 2, memory_order_release);
    pthread_mutex_unlock(&arp_lock);
    return 0;
}

void zynmod_arp_set_param(int slot, int param, double value) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ARPS || param < 0 || param >= ZYNMOD_ARP_COUNT)
        return;
    ad_store(&arps[slot].par[param], value);
}

int zynmod_arp_set_input_ring(int slot, void* ring) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ARPS)
        return -1;
    zynring* r = (zynring*)ring;
    if (r && zynring_check(r, ZYNRING_VERSION, sizeof(zynring_midi)))
        return -1;
    atomic_store_explicit(&arps[slot].in_req, r, memory_order_release);
    return 0;
}

void* zynmod_arp_get_ring(int slot) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ARPS || arp_rings[slot].hdr.magic != ZYNRING_MAGIC)
        return NULL;
    return &arp_rings[slot].hdr;
}

const char* zynmod_arp_client_name(void) {
    return arp_client_name;
}

int zynmod_arp_info(int slot, uint32_t* steps, uint32_t* held, uint32_t* ring_read) {
    if (slot < 0 || slot >= ZYNMOD_MAX_ARPS)
        return 0;
    arp_slot_t* a = &arps[slot];
    if (steps)
        *steps = atomic_load(&a->st_steps);
    if (held)
        *held = atomic_load(&a->st_held);
    if (ring_read)
        *ring_read = atomic_load(&a->st_read);
    return atomic_load(&a->used);
}
