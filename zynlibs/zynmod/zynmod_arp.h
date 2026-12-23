/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, ZM Arp: the arpeggiator core
 *
 * A native MIDI tool (docs/zynmod.md "ZM Arp"): the notes held at its input are played one after the other at a
 * tempo-synced rate. Unlike an LV2 MIDI tool it knows where each note comes from: every output note gets a new id
 * (origin ZYNRING_ID_ZYNMOD) whose parent is the id of the exact input note it plays (zynthian-stuff
 * research/2026-12-22-note-ids-design.md §5.1 rule 3, "Phase 3"), so the notes downstream can follow their parent's
 * clip lanes ("Notes from MIDI tools: follow the original note's lanes").
 *
 * - Modes: up, down, up-down (the ends once), random, as played; an octave range (each held note in 1..4 octaves).
 * - The rate: steps per beat (a tempo division). The first note plays at once when the first key goes down, the
 *   next ones on a grid: the transport's beat grid while it rolls; while it doesn't (stopped, or starting) a step
 *   after the first note (the key down's own grid: no transport to follow). A grid step less than a quarter step
 *   after the last note played (the key down's, or a step on the free grid just before the transport started or
 *   moved) is that note's own, not a second one: the sequencer's note a little early on the transport's quantised
 *   ticks, or the transport starting a few periods after the sequencer sent its first note.
 * - Gate: the step's fraction a note sounds (0.05..1).
 * - Latch: the notes stay after their keys go up; a new key after all were up starts a new set.
 * - Two notes of one key held at once (two ids) are two notes in the pattern, each its own parent. Notes an octave
 *   apart with an octave range: each output note's parent is the held note it was made from.
 * - Other channel messages pass through at their frames (no id).
 *
 * Plain C, no allocation, no locks: zm_arp_process runs a cycle's input into its output.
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

#ifndef ZYNMOD_ARP_H
#define ZYNMOD_ARP_H

#include <stdint.h>

#define ZM_ARP_HELD 32          /* notes held at most */
#define ZM_ARP_MAX_OCTAVES 4
#define ZM_ARP_EVENTS 256       /* events per cycle in or out at most */

enum { ZM_ARP_UP = 0, ZM_ARP_DOWN = 1, ZM_ARP_UPDOWN = 2, ZM_ARP_RANDOM = 3, ZM_ARP_PLAYED = 4, ZM_ARP_MODES };

/* An event in or out: its frame in the cycle, the bytes, the note's id and its parent (0 none) */
typedef struct {
    uint32_t frame;
    uint8_t size;
    uint8_t data[3];
    uint32_t id;
    uint32_t parent;
} zm_arp_ev;

typedef struct {
    uint8_t key, vel, chan;
    uint8_t down;               /* its key is down (latch keeps released ones) */
    uint32_t id;                /* the input note's id (0: it came without one) */
    uint32_t seq;               /* its order of arrival */
} zm_arp_note;

typedef struct {
    /* parameters (set any time; the callback reads them at a cycle's start) */
    int mode;
    double rate;                /* steps per beat (0.25 .. 16) */
    int octaves;                /* 1..ZM_ARP_MAX_OCTAVES */
    double gate;                /* 0.05..1 of a step */
    int latch;
    int rolling;                /* the transport rolls: the steps on its beat grid (else a step after the first) */
    /* state */
    zm_arp_note held[ZM_ARP_HELD];
    int n_held;
    uint32_t seq;
    int pos;                    /* the pattern's next index */
    int dir;                    /* up-down: +1, -1 */
    uint32_t rnd;
    int playing;                /* the pattern runs */
    double next_beat;           /* the next step's beat */
    double last_beat;           /* the last step's beat (a grid step a quarter step after it is its own) */
    int grid_rolling;           /* the steps are on the transport's grid (rolling when they were set) */
    /* the sounding output note */
    int out_on;
    uint8_t out_key, out_chan;
    uint32_t out_id;
    double out_off_beat;        /* its note off at this beat */
    uint32_t counter;           /* the output ids' counter */
    uint32_t steps;             /* notes played (diagnostics) */
} zm_arp;

void zm_arp_init(zm_arp* a);
/* The pattern's notes at a step: key, channel, velocity, the parent id (the held note it came from) */
int zm_arp_pattern_len(const zm_arp* a);
/* One cycle: in[] (frames ascending) at beat0 with bpf beats per frame (the transport's), nframes frames; writes
   out[] (max entries, frames ascending), returns the count. A new output id: zynring_id_next(origin, counter) */
int zm_arp_process(zm_arp* a, const zm_arp_ev* in, int n_in, double beat0, double bpf, uint32_t nframes,
                   zm_arp_ev* out, int max);
/* The transport jumped (a start, a locate: the new beat - the old one): the next step on the new beat's grid (rolling;
   not one a quarter step after the last note: that note's own), the sounding note's end moved with it */
void zm_arp_relocate(zm_arp* a, double beat, double jump);
/* All notes off: the held notes forgotten, the sounding note's off at frame into out (returns the count) */
int zm_arp_reset(zm_arp* a, uint32_t frame, zm_arp_ev* out, int max);

#endif
