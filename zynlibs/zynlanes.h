/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynlanes, the clip lanes bridge between zynseq and zynmod
 *
 * Per-note clip lanes (zynseq's note lanes, notelanes.h) reach the modulation renderer (zynmod) as
 * curve records over a lock-free ring in zynthian's process: a zynring (zynring.h v2: the header, readers
 * with cursors of their own, the stalled-reader watchdog) of zynlanes_record
 * (design: zynthian-stuff research/2026-12-20-per-note-modulation-and-clip-lanes-design.md §3.3;
 * docs/zynmod.md "Clip lanes"):
 *
 * - zynseq's JACK callback (the producer) writes one record per note-on it sends, at the frame it
 *   sends it: the note (channel, number as sent, velocity), a COPY of the note's curve set (at most
 *   ZYNLANES_LANES x ZYNLANES_MAX_POINTS breakpoints), the pattern's steps per beat, the note's
 *   duration and the pattern's lane definitions (polarity, rest value). Notes without curves get a
 *   record too (no points): a chord's notes are paired by their order.
 * - Each note-on record carries the note's id (zynseq's, origin 1: zynring_id_make); the note's note-off gets a
 *   record of kind ZYNLANES_NOTE_OFF with the same id at the note-off's frame (no curves). So the
 *   consumer tells two overlapping notes of the same key apart (the MPE expander gives each its own
 *   voice and releases exactly the voice whose note ended).
 * - zynmod's JACK callback (the consumer) runs after zynseq in the same cycle (JACK orders the graph
 *   zynseq -> router -> zynmod): it claims a cursor (zynring_claim), matches each record to the note-on it
 *   receives at the same frame and evaluates the curves by the transport's beats. It keeps a cycle's records
 *   one more cycle (a note-on one period late) and then releases them on its cursor. zynseq writes while a
 *   cursor is live and runs the watchdog once a cycle (a reader that stopped is evicted, zynring.h).
 *
 * The curve is copied (2 KiB at most), so the consumer never reads zynseq's curve store: the sets'
 * lifetime stays zynseq's own (its epoch reclaim covers its callback only).
 *
 * Header only, C and C++ (zynseq is C++, zynmod C): the indexes use the GCC/Clang __atomic builtins.
 * Python only hands zynmod the ring's address (zynseq getLaneRing() -> zynmod_set_lane_ring()).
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

#ifndef ZYNLANES_H
#define ZYNLANES_H

#include <stdint.h>

#include "zynring.h"

#define ZYNLANES_VERSION 3          /* 3: on zynring v2 (the ring's header, cursors); records as in 2 */
#define ZYNLANES_LANES 4            /* lanes per curve set (zynseq NOTE_LANES) */
#define ZYNLANES_MAX_POINTS 64      /* breakpoints per lane (zynseq NOTE_LANE_MAX_POINTS) */
#define ZYNLANES_RING_SIZE 256      /* records in the ring (a power of 2): note-ons and note-offs of two periods at most */
#define ZYNLANES_VALUE_MAX 65535.0  /* a breakpoint's value 0..65535 = 0..1 */
#define ZYNLANES_CURVE_K 6.0        /* the bend of a curve segment (notelanes.cpp NOTE_LANE_CURVE_K) */
/* Record kinds */
enum { ZYNLANES_NOTE_ON = 0, ZYNLANES_NOTE_OFF = 1 };
/* Segment shapes (zynseq NOTE_LANE_SHAPE_*) */
enum { ZYNLANES_SHAPE_STEP = 0, ZYNLANES_SHAPE_LINEAR = 1, ZYNLANES_SHAPE_CURVE = 2 };

/* A breakpoint (zynseq NoteLanePoint, the same layout) */
typedef struct {
    float pos;          /* steps from the note's start (a stretched lane: a fraction of the duration) */
    uint16_t value;     /* 0..65535 */
    uint8_t shape;      /* ZYNLANES_SHAPE_* of the segment to the next breakpoint */
    int8_t curve;       /* a curve segment's bend, -127..127 */
} zynlanes_point;

/* One note-on, or a note-off (kind; only frame, id, channel and note) (2096 bytes) */
typedef struct {
    double start_beat;          /* zynseq's clock at the note-on (beats since it started; diagnostics: zynmod
                                   evaluates from its own transport beat at the matched note-on's frame) */
    uint32_t frame;             /* the JACK frame time of the note-on (jack_last_frame_time + offset, 32 bits) */
    uint32_t id;                /* the note's id (zynseq's, origin ZYNRING_ID_ZYNSEQ): its note-on's and note-off's */
    float steps_per_beat;       /* the pattern's */
    float duration;             /* the note's duration in steps (stretched lanes) */
    uint16_t rest[ZYNLANES_LANES];  /* the pattern's lane definitions: the value without a curve, 0..65535 */
    uint8_t channel, note, velocity;    /* as sent */
    uint8_t stretch;            /* a bit per lane: positions are fractions of the duration */
    uint8_t bipolar;            /* a bit per lane: the lane is bipolar (-1..1) */
    uint8_t kind;               /* ZYNLANES_NOTE_ON, ZYNLANES_NOTE_OFF */
    uint8_t reserved[2];
    uint8_t n_points[ZYNLANES_LANES];   /* breakpoints per lane (0: no curve, the rest value) */
    uint32_t reserved2;
    zynlanes_point points[ZYNLANES_LANES][ZYNLANES_MAX_POINTS];
} zynlanes_record;

/* The ring: a zynring (v2) of ZYNLANES_RING_SIZE zynlanes_record; the producer and the readers use zynring.h's
   functions on hdr (a reader checks it with zynlanes_check) */
typedef struct {
    zynring hdr;
    zynlanes_record rec[ZYNLANES_RING_SIZE];
} zynlanes_ring;

#if defined(__cplusplus)
static_assert(sizeof(zynlanes_point) == 8, "zynlanes_point layout");
static_assert(sizeof(zynlanes_record) == 48 + 8 * ZYNLANES_LANES * ZYNLANES_MAX_POINTS, "zynlanes_record layout");
static_assert(sizeof(zynlanes_ring) == sizeof(zynring) + ZYNLANES_RING_SIZE * sizeof(zynlanes_record), "zynlanes_ring layout");
#else
_Static_assert(sizeof(zynlanes_point) == 8, "zynlanes_point layout");
_Static_assert(sizeof(zynlanes_record) == 48 + 8 * ZYNLANES_LANES * ZYNLANES_MAX_POINTS, "zynlanes_record layout");
_Static_assert(sizeof(zynlanes_ring) == sizeof(zynring) + ZYNLANES_RING_SIZE * sizeof(zynlanes_record), "zynlanes_ring layout");
#endif

static inline void zynlanes_init(zynlanes_ring* r) {
    zynring_init(&r->hdr, ZYNLANES_RING_SIZE, sizeof(zynlanes_record));
}

/* 0 if r is a clip lanes ring (zynring v2 of zynlanes_record, ZYNLANES_RING_SIZE of them), else -1 */
static inline int zynlanes_check(const zynlanes_ring* r) {
    if (zynring_check(&r->hdr, ZYNRING_VERSION, sizeof(zynlanes_record)) || r->hdr.capacity != ZYNLANES_RING_SIZE)
        return -1;
    return 0;
}

/* A record by its index (a reader's: [its read index, zynring_written)) */
static inline const zynlanes_record* zynlanes_at(const zynlanes_ring* r, uint32_t index) {
    return &r->rec[index & (ZYNLANES_RING_SIZE - 1)];
}

#endif
