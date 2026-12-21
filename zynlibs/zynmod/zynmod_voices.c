/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the voice allocators of the ZM modulators and the MPE expander
 * (see zynmod_voices.h)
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

void zm_alloc_init_poly(zm_allocator* a, int voices, int options) {
    memset(a, 0, sizeof *a);
    a->kind = ZM_ALLOC_POLY;
    a->voice_count = voices < 1 ? 1 : (voices > ZM_ALLOC_MAX_VOICES ? ZM_ALLOC_MAX_VOICES : voices);
    a->options = options;
}

int zm_alloc_voice_count(const zm_allocator* a) {
    return a->voice_count;
}

/* ---------------------------------------------------------------------------------------------
 * Mono: MonoAllocator
 * ------------------------------------------------------------------------------------------- */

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
    memset(out, 0, sizeof *out);
    out->kind = ZM_VEV_ON;
    out->voice = 0;
    out->note = note;
    out->velocity = velocity;
    out->legato = legato ? 1 : 0;
    return 1;
}

static int ev_off(zm_voice_event* out, uint8_t rvel) {
    memset(out, 0, sizeof *out);
    out->kind = ZM_VEV_OFF;
    out->rvel = rvel;
    return 1;
}

/* MonoAllocator.note_on: the newest note sounds; legato while another note was held */
static int mono_note_on(zm_allocator* a, uint8_t note, uint8_t velocity, zm_voice_event* out) {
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
static int mono_note_off(zm_allocator* a, uint8_t note, uint8_t rvel, zm_voice_event* out) {
    note &= 0x7F;
    if (!a->n_held)
        return 0;
    uint8_t sounding = a->held_note[a->n_held - 1];
    if (!unhold(a, note) || note != sounding)
        return 0;
    if (a->n_held)
        return ev_on(out, a->held_note[a->n_held - 1], a->held_vel[a->n_held - 1], 1);
    return ev_off(out, rvel);
}

/* ---------------------------------------------------------------------------------------------
 * Poly: PolyAllocator
 * ------------------------------------------------------------------------------------------- */

static inline uint16_t key_of(uint8_t chan, uint8_t note) {
    return (uint16_t)(((chan & 0x0F) << 7) | (note & 0x7F));
}

static int pev(zm_voice_event* out, int kind, int voice, uint16_t key, uint8_t velocity, int legato, int steal) {
    memset(out, 0, sizeof *out);
    out->rvel = ZM_RELEASE_VEL;
    out->kind = (uint8_t)kind;
    out->voice = (uint8_t)voice;
    out->note = (uint8_t)(key & 0x7F);
    out->chan = (uint8_t)(key >> 7);
    out->velocity = velocity;
    out->legato = legato ? 1 : 0;
    out->steal = steal ? 1 : 0;
    return 1;
}

/* The voice holding key (held or sustained), -1 */
static int poly_voice_of(const zm_allocator* a, uint16_t key) {
    for (int v = 0; v < a->voice_count; ++v)
        if ((a->v_state[v] == ZM_VS_HELD || a->v_state[v] == ZM_VS_SUSTAINED) && a->v_key[v] == key)
            return v;
    return -1;
}

static int unsteal(zm_allocator* a, uint16_t key) {
    for (int i = 0; i < a->n_stolen; ++i) {
        if (a->st_key[i] != key)
            continue;
        memmove(&a->st_key[i], &a->st_key[i + 1], (size_t)(a->n_stolen - i - 1) * sizeof a->st_key[0]);
        memmove(&a->st_vel[i], &a->st_vel[i + 1], (size_t)(a->n_stolen - i - 1));
        a->n_stolen--;
        return 1;
    }
    return 0;
}

static void push_stolen(zm_allocator* a, uint16_t key, uint8_t vel) {
    unsteal(a, key);
    if (a->n_stolen == ZM_ALLOC_MAX_STOLEN) {
        /* the oldest goes */
        memmove(&a->st_key[0], &a->st_key[1], (size_t)(a->n_stolen - 1) * sizeof a->st_key[0]);
        memmove(&a->st_vel[0], &a->st_vel[1], (size_t)(a->n_stolen - 1));
        a->n_stolen--;
    }
    a->st_key[a->n_stolen] = key;
    a->st_vel[a->n_stolen] = vel;
    a->n_stolen++;
}

static void take(zm_allocator* a, int v, uint16_t key, uint8_t vel, uint32_t id) {
    a->v_key[v] = key;
    a->v_id[v] = id;
    a->v_vel[v] = vel;
    a->v_state[v] = ZM_VS_HELD;
    a->v_on[v] = a->clock;
    a->last_voice = v;
}

/* A voice's gate closes (its key up, no pedal): with the legato option it takes the newest stolen
   note still held (legato) instead */
static int poly_release(zm_allocator* a, int v, zm_voice_event* out) {
    int n = pev(&out[0], ZM_VEV_OFF, v, a->v_key[v], a->v_vel[v], 0, 0);
    out[0].rvel = a->v_rvel[v];
    out[0].id = a->v_id[v];
    if ((a->options & ZM_ALLOC_LEGATO) && a->n_stolen) {
        uint16_t key = a->st_key[a->n_stolen - 1];
        uint8_t vel = a->st_vel[a->n_stolen - 1];
        a->n_stolen--;
        take(a, v, key, vel, 0);
        return n + pev(&out[n], ZM_VEV_ON, v, key, vel, 1, 0);
    }
    a->v_state[v] = ZM_VS_RELEASED;
    a->v_off[v] = a->clock;
    return n;
}

static int poly_note_on(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t velocity, uint32_t id,
                        zm_voice_event* out) {
    uint16_t key = key_of(chan, note);
    a->clock++;
    int v = id ? -1 : poly_voice_of(a, key);
    if (v >= 0) {
        /* the same key again (no note id): its voice restarts */
        int n = pev(&out[0], ZM_VEV_OFF, v, a->v_key[v], a->v_vel[v], 0, 0);
        out[0].id = a->v_id[v];
        take(a, v, key, velocity, 0);
        return n + pev(&out[n], ZM_VEV_ON, v, key, velocity, 0, 0);
    }
    unsteal(a, key);
    /* the oldest free voice: released longest ago (never used: 0, the lowest index first) */
    int best = -1;
    for (int i = 0; i < a->voice_count; ++i) {
        if (a->v_state[i] != ZM_VS_IDLE && a->v_state[i] != ZM_VS_RELEASED)
            continue;
        uint32_t t = a->v_state[i] == ZM_VS_IDLE ? 0 : a->v_off[i];
        if (best < 0 || t < (a->v_state[best] == ZM_VS_IDLE ? 0 : a->v_off[best]))
            best = i;
    }
    if (best >= 0) {
        take(a, best, key, velocity, id);
        pev(out, ZM_VEV_ON, best, key, velocity, 0, 0);
        out->id = id;
        return 1;
    }
    /* none free: steal the oldest note (held or sustained) */
    best = 0;
    for (int i = 1; i < a->voice_count; ++i)
        if (a->v_on[i] < a->v_on[best])
            best = i;
    int legato = (a->options & ZM_ALLOC_LEGATO) != 0;
    if (legato && a->v_state[best] == ZM_VS_HELD)
        push_stolen(a, a->v_key[best], a->v_vel[best]);
    int n = pev(&out[0], ZM_VEV_OFF, best, a->v_key[best], a->v_vel[best], 0, 1);
    out[0].id = a->v_id[best];
    take(a, best, key, velocity, id);
    n += pev(&out[n], ZM_VEV_ON, best, key, velocity, legato, 1);
    out[n - 1].id = id;
    return n;
}

static int poly_note_off(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t rvel, uint32_t id,
                         zm_voice_event* out) {
    uint16_t key = key_of(chan, note);
    a->clock++;
    if (unsteal(a, key))
        return 0;
    int v = -1;
    /* a note id: the voice of that note; else (or no voice has it) the key's first held voice */
    for (int i = 0; id && i < a->voice_count && v < 0; ++i)
        if (a->v_state[i] == ZM_VS_HELD && a->v_key[i] == key && a->v_id[i] == id)
            v = i;
    for (int i = 0; i < a->voice_count && v < 0; ++i)
        if (a->v_state[i] == ZM_VS_HELD && a->v_key[i] == key)
            v = i;
    if (v < 0)
        return 0;
    a->v_rvel[v] = rvel;
    if (a->sustain) {
        a->v_state[v] = ZM_VS_SUSTAINED;
        pev(out, ZM_VEV_KEYUP, v, key, a->v_vel[v], 0, 0);
        out->rvel = rvel;
        out->id = a->v_id[v];
        return 1;
    }
    return poly_release(a, v, out);
}

int zm_alloc_note_on_id(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t velocity, uint32_t id,
                        zm_voice_event* out) {
    if (a->kind == ZM_ALLOC_POLY)
        return poly_note_on(a, chan, note, velocity, id, out);
    return mono_note_on(a, note, velocity, out);
}

int zm_alloc_note_off_id(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t rvel, uint32_t id, zm_voice_event* out) {
    if (a->kind == ZM_ALLOC_POLY)
        return poly_note_off(a, chan, note, rvel, id, out);
    return mono_note_off(a, note, rvel, out);
}

int zm_alloc_note_on_ch(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t velocity, zm_voice_event* out) {
    return zm_alloc_note_on_id(a, chan, note, velocity, 0, out);
}

int zm_alloc_note_off_ch(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t rvel, zm_voice_event* out) {
    return zm_alloc_note_off_id(a, chan, note, rvel, 0, out);
}

int zm_alloc_note_on(zm_allocator* a, uint8_t note, uint8_t velocity, zm_voice_event* out) {
    return zm_alloc_note_on_ch(a, 0, note, velocity, out);
}

int zm_alloc_note_off(zm_allocator* a, uint8_t note, uint8_t rvel, zm_voice_event* out) {
    return zm_alloc_note_off_ch(a, 0, note, rvel, out);
}

int zm_alloc_sustain(zm_allocator* a, int on, zm_voice_event* out) {
    if (a->kind != ZM_ALLOC_POLY)
        return 0;
    on = on ? 1 : 0;
    if (on == a->sustain)
        return 0;
    a->sustain = on;
    if (on)
        return 0;
    /* lifted: the sustained voices' gates close (in voice order) */
    int n = 0;
    for (int v = 0; v < a->voice_count; ++v) {
        if (a->v_state[v] != ZM_VS_SUSTAINED)
            continue;
        a->clock++;
        n += poly_release(a, v, &out[n]);
    }
    return n;
}

int zm_alloc_all_off(zm_allocator* a, zm_voice_event* out) {
    if (a->kind != ZM_ALLOC_POLY) {
        int was = a->n_held > 0;
        a->n_held = 0;
        return was ? ev_off(out, ZM_RELEASE_VEL) : 0;
    }
    int n = 0;
    a->n_stolen = 0;
    for (int v = 0; v < a->voice_count; ++v) {
        if (a->v_state[v] != ZM_VS_HELD && a->v_state[v] != ZM_VS_SUSTAINED)
            continue;
        a->clock++;
        n += pev(&out[n], ZM_VEV_OFF, v, a->v_key[v], a->v_vel[v], 0, 0);
        out[n - 1].id = a->v_id[v];
        a->v_state[v] = ZM_VS_RELEASED;
        a->v_off[v] = a->clock;
    }
    return n;
}

int zm_alloc_voice_of_ch(const zm_allocator* a, uint8_t chan, uint8_t note) {
    if (a->kind == ZM_ALLOC_POLY)
        return poly_voice_of(a, key_of(chan, note));
    return a->n_held && a->held_note[a->n_held - 1] == (note & 0x7F) ? 0 : -1;
}

int zm_alloc_voice_of(const zm_allocator* a, uint8_t note) {
    return zm_alloc_voice_of_ch(a, 0, note);
}

int zm_alloc_voice_state(const zm_allocator* a, int voice) {
    if (a->kind != ZM_ALLOC_POLY)
        return a->n_held ? ZM_VS_HELD : ZM_VS_IDLE;
    if (voice < 0 || voice >= a->voice_count)
        return ZM_VS_IDLE;
    return a->v_state[voice];
}
