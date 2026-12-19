/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the voice allocator of the ZM modulators
 *
 * Notes in, voice events out (zyngine/zynmod_modulators.py VoiceAllocator, MonoAllocator):
 * a note on or off gives the voice events the modulators' voices take ("on": a voice takes a note,
 * legato when its gate was open already; "off": a voice's gate closes). The modulators keep their
 * state per voice (design: zynthian-stuff research/2026-12-19-modulation-chains-and-graph-design.md
 * §4.3); the allocator decides which voice plays which note. Today's is the one-voice allocator,
 * last-note priority (MonoAllocator); a polyphonic one (an MPE channel per voice, §4.2) comes later
 * behind the same functions.
 *
 * Plain C, no allocation, no locks: the callback runs it on the MIDI events of a cycle.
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

#ifndef ZYNMOD_VOICES_H
#define ZYNMOD_VOICES_H

#include <stdint.h>

/* Voice events per allocator call at most */
#define ZM_ALLOC_MAX_EVENTS 4

enum { ZM_ALLOC_MONO = 0 };              /* one voice, last-note priority, legato */
enum { ZM_VEV_ON = 1, ZM_VEV_OFF = 2 };

typedef struct {
    uint8_t kind;                        /* ZM_VEV_* */
    uint8_t voice;
    uint8_t note, velocity;              /* "on" */
    uint8_t legato;                      /* "on": the voice's gate was open (no restart) */
} zm_voice_event;

typedef struct {
    int kind;                            /* ZM_ALLOC_* */
    int voice_count;
    int n_held;                          /* the notes held, oldest first (each note once) */
    uint8_t held_note[128], held_vel[128];
} zm_allocator;

void zm_alloc_init(zm_allocator* a, int kind);
int zm_alloc_voice_count(const zm_allocator* a);
/* Each returns the number of events written to out (ZM_ALLOC_MAX_EVENTS at most) */
int zm_alloc_note_on(zm_allocator* a, uint8_t note, uint8_t velocity, zm_voice_event* out);
int zm_alloc_note_off(zm_allocator* a, uint8_t note, zm_voice_event* out);
int zm_alloc_all_off(zm_allocator* a, zm_voice_event* out);
/* The voice playing note now, -1 none */
int zm_alloc_voice_of(const zm_allocator* a, uint8_t note);

#endif
