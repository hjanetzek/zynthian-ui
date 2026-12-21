/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, the voice allocators of the ZM modulators and the MPE expander
 *
 * Notes in, voice events out (zyngine/zynmod_modulators.py MonoAllocator, PolyAllocator): a note
 * on or off gives the voice events the modulators' voices take ("on": a voice takes a note,
 * legato when its gate was open already; "off": a voice's gate closes; "keyup": the key of a
 * voice's note was released while the sustain pedal holds it, the gate stays open). The
 * modulators keep their state per voice (design: zynthian-stuff
 * research/2026-12-19-modulation-chains-and-graph-design.md §4.3); the allocator decides which
 * voice plays which note.
 *
 * - ZM_ALLOC_MONO: one voice, last-note priority, legato (a mono modulation chain).
 * - ZM_ALLOC_POLY: N voices (the MPE expander, design §4.2: one MPE member channel per voice).
 *   A note takes the oldest free voice (released longest ago; never used counts as oldest); with
 *   none free it steals the voice whose note started first (held or sustained alike). This is the
 *   order of synths that allocate "oldest released, then oldest held" (AMYX), so with the same
 *   voice count the expander's voices and the synth's stay together. A note already held (the same
 *   key: input channel and note) restarts its voice. The sustain pedal keeps released keys'
 *   voices busy (their gates open) until it lifts. Option ZM_ALLOC_LEGATO: a steal is legato (the
 *   modulators don't restart) and a voice whose note is released takes the newest stolen note
 *   still held (legato), as the mono allocator returns to a held note. docs/zynmod.md "MPE
 *   expander".
 *   Note ids (zm_alloc_note_on_id, _off_id: the clip lanes ring's, zynlanes.h): a note with an id
 *   is a note of its own, also on a key that sounds (a new voice, no restart), and its note off
 *   releases the voice of that id; without an id (0) a key is a note (as above).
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

/* Voices of an allocator at most (ZYNMOD_ZM_MAX_VOICES; MPE has 15 member channels) */
#define ZM_ALLOC_MAX_VOICES 16
/* Voice events per allocator call at most (the pedal lifted with the legato return: two per voice) */
#define ZM_ALLOC_MAX_EVENTS (2 * ZM_ALLOC_MAX_VOICES + 2)
/* Stolen notes kept for the legato return (the newest) */
#define ZM_ALLOC_MAX_STOLEN 32

enum { ZM_ALLOC_MONO = 0, ZM_ALLOC_POLY = 1 };
/* Options (poly) */
enum { ZM_ALLOC_LEGATO = 1 };
/* Voice events; ZM_VEV_PRESSURE (a voice's aftertouch) and ZM_VEV_EXPR (its incoming expression) come
   from the expander, not the allocator */
enum { ZM_VEV_ON = 1, ZM_VEV_OFF = 2, ZM_VEV_KEYUP = 3, ZM_VEV_PRESSURE = 4, ZM_VEV_EXPR = 5 };
/* ZM_VEV_EXPR's dimension: the voice's member (or plain) channel's, or an MPE input's master channel's */
enum { ZM_XD_BEND = 0, ZM_XD_PRESSURE = 1, ZM_XD_TIMBRE = 2, ZM_XD_MASTER = 3 };   /* + ZM_XD_MASTER: master */
/* CC74's resting value (timbre: the centre) */
#define ZM_TIMBRE_REST (64.0 / 127.0)
/* A poly voice's state */
enum { ZM_VS_IDLE = 0, ZM_VS_HELD = 1, ZM_VS_SUSTAINED = 2, ZM_VS_RELEASED = 3 };

typedef struct {
    uint8_t kind;                        /* ZM_VEV_* */
    uint8_t voice;
    uint8_t note, velocity;              /* ON; OFF, KEYUP (poly): the note */
    uint8_t legato;                      /* ON: the voice's gate was open (no restart) */
    uint8_t chan;                        /* poly: the note's input channel */
    uint8_t value;                       /* PRESSURE: 0..127 */
    uint8_t steal;                       /* poly ON/OFF: a steal (OFF: the stolen note's) */
    uint8_t rvel;                        /* OFF, KEYUP: the release velocity (the note off's; 64 without one:
                                            a note on with velocity 0, steals, all notes off, a restart) */
    uint8_t dim;                         /* EXPR: ZM_XD_* (+ ZM_XD_MASTER) */
    uint32_t id;                         /* poly ON, OFF, KEYUP: the voice's note id (0: none) */
    double x;                            /* EXPR: bend in bend ranges (-1..1: the member channel's range),
                                            pressure 0..1, timbre (CC74) 0..1 */
} zm_voice_event;

_Static_assert(sizeof(zm_voice_event) == 24, "zm_voice_event layout (zynmod.py VoiceEventC)");

/* A note off's release velocity without one (MIDI: a note on with velocity 0 means 64) */
#define ZM_RELEASE_VEL 64

typedef struct {
    int kind;                            /* ZM_ALLOC_* */
    int voice_count;
    int options;                         /* ZM_ALLOC_LEGATO */
    /* mono: the notes held, oldest first (each note once) */
    int n_held;
    uint8_t held_note[128], held_vel[128];
    /* poly: per voice its key (chan << 7 | note), velocity, state, start and release time */
    uint16_t v_key[ZM_ALLOC_MAX_VOICES];
    uint32_t v_id[ZM_ALLOC_MAX_VOICES];   /* its note's id (0: none) */
    uint8_t v_vel[ZM_ALLOC_MAX_VOICES];
    uint8_t v_rvel[ZM_ALLOC_MAX_VOICES];   /* a sustained voice's key's release velocity (for its OFF) */
    uint8_t v_state[ZM_ALLOC_MAX_VOICES];
    uint32_t v_on[ZM_ALLOC_MAX_VOICES], v_off[ZM_ALLOC_MAX_VOICES];
    uint32_t clock;                      /* counts the allocator's events (the times above) */
    int sustain;
    int last_voice;                      /* the voice of the newest "on" (0 before any) */
    /* poly, legato: keys whose voice was stolen while they were held, oldest first */
    int n_stolen;
    uint16_t st_key[ZM_ALLOC_MAX_STOLEN];
    uint8_t st_vel[ZM_ALLOC_MAX_STOLEN];
} zm_allocator;

void zm_alloc_init(zm_allocator* a, int kind);
/* A poly allocator of voices (1..ZM_ALLOC_MAX_VOICES) with options; every voice idle */
void zm_alloc_init_poly(zm_allocator* a, int voices, int options);
int zm_alloc_voice_count(const zm_allocator* a);
/* Each returns the number of events written to out (ZM_ALLOC_MAX_EVENTS at most). chan: the
   note's input channel (poly: a key is channel and note; mono ignores it); rvel: the note off's
   release velocity (ZM_RELEASE_VEL for a note on with velocity 0), carried by its OFF / KEYUP */
int zm_alloc_note_on(zm_allocator* a, uint8_t note, uint8_t velocity, zm_voice_event* out);
int zm_alloc_note_off(zm_allocator* a, uint8_t note, uint8_t rvel, zm_voice_event* out);
int zm_alloc_note_on_ch(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t velocity, zm_voice_event* out);
int zm_alloc_note_off_ch(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t rvel, zm_voice_event* out);
/* With a note id (0: as without one): poly, a note of its own (see above); mono ignores it */
int zm_alloc_note_on_id(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t velocity, uint32_t id,
                        zm_voice_event* out);
int zm_alloc_note_off_id(zm_allocator* a, uint8_t chan, uint8_t note, uint8_t rvel, uint32_t id, zm_voice_event* out);
/* The sustain pedal (poly; mono ignores it) */
int zm_alloc_sustain(zm_allocator* a, int on, zm_voice_event* out);
int zm_alloc_all_off(zm_allocator* a, zm_voice_event* out);
/* The voice playing note now (held or sustained), -1 none */
int zm_alloc_voice_of(const zm_allocator* a, uint8_t note);
int zm_alloc_voice_of_ch(const zm_allocator* a, uint8_t chan, uint8_t note);
/* Poly: a voice's state (ZM_VS_*) */
int zm_alloc_voice_state(const zm_allocator* a, int voice);

#endif
