/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the voice allocator of the ZM modulators (see zynmod_voices.h)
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

#include "zynmod_voices.h"

#include <string.h>

void zm_alloc_init(zm_allocator* a, int kind) {
    memset(a, 0, sizeof *a);
    a->kind = kind;
    a->voice_count = 1;
}

int zm_alloc_voice_count(const zm_allocator* a) {
    return a->voice_count;
}

/* Remove note from the held notes: 1 if it was held */
static int unhold(zm_allocator* a, uint8_t note) {
    for (int i = 0; i < a->n_held; ++i) {
        if (a->held_note[i] != note)
            continue;
        memmove(&a->held_note[i], &a->held_note[i + 1], (size_t)(a->n_held - i - 1));
        memmove(&a->held_vel[i], &a->held_vel[i + 1], (size_t)(a->n_held - i - 1));
        a->n_held--;
        return 1;
    }
    return 0;
}

static int ev_on(zm_voice_event* out, uint8_t note, uint8_t velocity, int legato) {
    out->kind = ZM_VEV_ON;
    out->voice = 0;
    out->note = note;
    out->velocity = velocity;
    out->legato = legato ? 1 : 0;
    return 1;
}

static int ev_off(zm_voice_event* out) {
    memset(out, 0, sizeof *out);
    out->kind = ZM_VEV_OFF;
    return 1;
}

/* MonoAllocator.note_on: the newest note sounds; legato while another note was held */
int zm_alloc_note_on(zm_allocator* a, uint8_t note, uint8_t velocity, zm_voice_event* out) {
    note &= 0x7F;
    int legato = a->n_held > 0;
    unhold(a, note);
    a->held_note[a->n_held] = note;
    a->held_vel[a->n_held] = velocity;
    a->n_held++;
    return ev_on(out, note, velocity, legato);
}

/* MonoAllocator.note_off: releasing the sounding note returns to the newest held one (legato),
   the last release closes the gate; other notes only leave the held list */
int zm_alloc_note_off(zm_allocator* a, uint8_t note, zm_voice_event* out) {
    note &= 0x7F;
    if (!a->n_held)
        return 0;
    uint8_t sounding = a->held_note[a->n_held - 1];
    if (!unhold(a, note) || note != sounding)
        return 0;
    if (a->n_held)
        return ev_on(out, a->held_note[a->n_held - 1], a->held_vel[a->n_held - 1], 1);
    return ev_off(out);
}

int zm_alloc_all_off(zm_allocator* a, zm_voice_event* out) {
    int was = a->n_held > 0;
    a->n_held = 0;
    return was ? ev_off(out) : 0;
}

int zm_alloc_voice_of(const zm_allocator* a, uint8_t note) {
    return a->n_held && a->held_note[a->n_held - 1] == (note & 0x7F) ? 0 : -1;
}
