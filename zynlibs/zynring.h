/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynring, a lock-free single-producer / single-consumer record ring
 *
 * A ring of fixed-size records between two JACK clients in one process (or any two threads): the
 * producer writes records, the consumer reads them in its own callback. One blob (a header and the
 * records right after it), so a library can hand out the ring by one address and Python passes it on.
 *
 * - The header says what is in the ring (magic, version, record size, capacity): the consumer checks
 *   it before it attaches (zynring_check).
 * - The producer writes only while a consumer has set the reader flag: without a reader nothing is
 *   written (and nothing is lost when a reader attaches: it releases what was left and sets the flag).
 * - Full: the producer drops the NEWEST record and counts it (dropped).
 * - The indexes are 32-bit counters (wrapping), the position in the ring is index & (capacity - 1).
 * - The consumer reads [read, written) and releases the records it is done with; it may keep some
 *   for a later cycle (zynring_at / zynring_release).
 *
 * Header only, C and C++: the indexes use the GCC/Clang __atomic builtins (no C11 _Atomic, which C++
 * can't use before C++23). No locks, no allocation, no system calls.
 *
 * zynring_midi: a frame-stamped MIDI record (16 bytes): the JACK frame time, the source input (zmip),
 * flags and up to 8 data bytes (a MIDI 1.0 message without SysEx, or a MIDI 2.0 UMP message of up
 * to 64 bits). The users: ZynMidiRouter's step_out tap for zynseq (zmop_get_step_ring()) and its chain
 * zmops' output rings for zynsmf's recording (zmop_get_out_ring()).
 *
 * The master copy is zyncoder's zynring.h; zynthian-ui keeps an identical copy in zynlibs/zynring.h
 * (a test compares them): keep the two the same, a layout change bumps ZYNRING_VERSION.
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

#ifndef ZYNRING_H
#define ZYNRING_H

#include <stdint.h>
#include <string.h>

#define ZYNRING_MAGIC 0x474E525Au   /* "ZRNG" in memory (little endian) */
#define ZYNRING_VERSION 1u

/* The header (48 bytes); the records follow it (zynring_records) */
typedef struct {
    uint32_t magic;             /* ZYNRING_MAGIC */
    uint32_t version;           /* ZYNRING_VERSION */
    uint32_t record_size;       /* bytes per record */
    uint32_t capacity;          /* records (a power of 2) */
    uint32_t write;             /* producer: records written (wraps) */
    uint32_t read;              /* consumer: records released (wraps) */
    uint32_t reader;            /* consumer: != 0 while it takes records; the producer writes only then */
    uint32_t pushed;            /* producer: records written so far */
    uint32_t dropped;           /* producer: records dropped, the ring was full */
    uint32_t reserved[3];
} zynring;

/* A frame-stamped MIDI record (16 bytes) */
typedef struct {
    uint32_t frame;             /* JACK frame time: jack_last_frame_time() of the producer's cycle + the event's offset (wraps) */
    uint8_t zmip;               /* the source: ZynMidiRouter's input (zmip) index, ZYNRING_MIDI_NO_ZMIP if none */
    uint8_t flags;              /* ZYNRING_MIDI_* */
    uint8_t size;               /* data bytes, 1..8 */
    uint8_t reserved;
    uint8_t data[8];            /* the message */
} zynring_midi;

#define ZYNRING_MIDI_NO_ZMIP 0xFF   /* not from an input (e.g. a direct send) */
#define ZYNRING_MIDI_MPE 0x01       /* the source is an MPE device (one member channel per note) */
#define ZYNRING_MIDI_MASTER 0x02    /* an MPE device's event on a zone's master channel (it applies to all its notes) */

#if defined(__cplusplus)
static_assert(sizeof(zynring) == 48, "zynring layout");
static_assert(sizeof(zynring_midi) == 16, "zynring_midi layout");
#else
_Static_assert(sizeof(zynring) == 48, "zynring layout");
_Static_assert(sizeof(zynring_midi) == 16, "zynring_midi layout");
#endif

/* The records, right after the header */
static inline void* zynring_records(zynring* r) {
    return (void*)(r + 1);
}

/* Initialise a ring (before either side runs). capacity: a power of 2; the storage for the records
   must follow the header (e.g. struct { zynring hdr; record rec[capacity]; }) */
static inline void zynring_init(zynring* r, uint32_t capacity, uint32_t record_size) {
    r->magic = ZYNRING_MAGIC;
    r->version = ZYNRING_VERSION;
    r->record_size = record_size;
    r->capacity = capacity;
    __atomic_store_n(&r->write, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&r->read, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&r->reader, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&r->pushed, 0, __ATOMIC_RELAXED);
    __atomic_store_n(&r->dropped, 0, __ATOMIC_RELAXED);
    r->reserved[0] = r->reserved[1] = r->reserved[2] = 0;
}

/* 0 if r is a ring of this version and record size (and a usable capacity), else -1 */
static inline int zynring_check(const zynring* r, uint32_t version, uint32_t record_size) {
    if (!r || r->magic != ZYNRING_MAGIC || r->version != version || r->record_size != record_size)
        return -1;
    if (r->capacity == 0 || (r->capacity & (r->capacity - 1)))
        return -1;
    return 0;
}

/* ---- The producer ---- */

/* True while a consumer takes records */
static inline int zynring_has_reader(const zynring* r) {
    return __atomic_load_n(&r->reader, __ATOMIC_ACQUIRE) != 0;
}

/* The next record to fill, NULL if the ring is full (counted as dropped). Fill it, then zynring_commit */
static inline void* zynring_reserve(zynring* r) {
    uint32_t w = __atomic_load_n(&r->write, __ATOMIC_RELAXED);
    uint32_t rd = __atomic_load_n(&r->read, __ATOMIC_ACQUIRE);
    if (w - rd >= r->capacity) {
        __atomic_store_n(&r->dropped, __atomic_load_n(&r->dropped, __ATOMIC_RELAXED) + 1, __ATOMIC_RELAXED);
        return 0;
    }
    return (uint8_t*)zynring_records(r) + (size_t)(w & (r->capacity - 1)) * r->record_size;
}

static inline void zynring_commit(zynring* r) {
    __atomic_store_n(&r->pushed, __atomic_load_n(&r->pushed, __ATOMIC_RELAXED) + 1, __ATOMIC_RELAXED);
    __atomic_store_n(&r->write, __atomic_load_n(&r->write, __ATOMIC_RELAXED) + 1, __ATOMIC_RELEASE);
}

/* Reserve, copy, commit: 1 if written, 0 if dropped */
static inline int zynring_push(zynring* r, const void* rec) {
    void* p = zynring_reserve(r);
    if (!p)
        return 0;
    memcpy(p, rec, r->record_size);
    zynring_commit(r);
    return 1;
}

/* ---- The consumer ---- */

/* Records written so far (the end of the readable range [read, written)) */
static inline uint32_t zynring_written(const zynring* r) {
    return __atomic_load_n(&r->write, __ATOMIC_ACQUIRE);
}

/* The first record not released yet (the consumer's own index) */
static inline uint32_t zynring_read_index(const zynring* r) {
    return __atomic_load_n(&r->read, __ATOMIC_RELAXED);
}

static inline const void* zynring_at(const zynring* r, uint32_t index) {
    return (const uint8_t*)(r + 1) + (size_t)(index & (r->capacity - 1)) * r->record_size;
}

/* Release the records before index (the producer may write there again) */
static inline void zynring_release(zynring* r, uint32_t index) {
    __atomic_store_n(&r->read, index, __ATOMIC_RELEASE);
}

static inline void zynring_set_reader(zynring* r, int on) {
    __atomic_store_n(&r->reader, on ? 1u : 0u, __ATOMIC_RELEASE);
}

/* Attach from the consumer's own thread: drop what an earlier reader left, then take records */
static inline void zynring_attach(zynring* r) {
    zynring_release(r, zynring_written(r));
    zynring_set_reader(r, 1);
}

/* ---- Frame-stamped MIDI records ---- */

/* Write a MIDI message (1..8 bytes; longer ones are cut, it is meant for short messages): 1 if
   written, 0 if dropped (full) */
static inline int zynring_midi_push(zynring* r, uint32_t frame, uint8_t zmip, uint8_t flags,
                                    const uint8_t* data, uint32_t size) {
    zynring_midi* m = (zynring_midi*)zynring_reserve(r);
    if (!m)
        return 0;
    if (size > sizeof(m->data))
        size = sizeof(m->data);
    m->frame = frame;
    m->zmip = zmip;
    m->flags = flags;
    m->size = (uint8_t)size;
    m->reserved = 0;
    memset(m->data, 0, sizeof(m->data));
    memcpy(m->data, data, size);
    zynring_commit(r);
    return 1;
}

/* A frame relative to a cycle's start (signed: < 0 is before it; the 32-bit frame time wraps) */
static inline int32_t zynring_frame_offset(uint32_t frame, uint32_t cycle_start) {
    return (int32_t)(frame - cycle_start);
}

#endif
