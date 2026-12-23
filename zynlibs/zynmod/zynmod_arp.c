/* ******************************************************************************
 * ZYNTHIAN PROJECT: zynmod, ZM Arp: the arpeggiator core (zynmod_arp.h)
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

#include <math.h>
#include <string.h>

#include "zynmod_arp.h"
#include "../zynring.h"

_Static_assert(sizeof(zm_arp) < 4096, "zm_arp: zynmod.py ArpCore.SIZE");

void zm_arp_init(zm_arp* a) {
    memset(a, 0, sizeof *a);
    a->mode = ZM_ARP_UP;
    a->rate = 4.0;
    a->octaves = 1;
    a->gate = 0.5;
    a->dir = 1;
    a->rnd = 0x9E3779B9u;
    a->rolling = 1;
}

static double arp_rate(const zm_arp* a) {
    return a->rate > 0.0 ? a->rate : 1.0;
}

/* The transport's next grid step after beat b, not one less than a quarter step after the last note played (that
   note's own: a key down a little before the step, the free grid's step just before the transport started) */
static double arp_grid_next(const zm_arp* a, double b) {
    double rate = arp_rate(a);
    double nb = (floor(b * rate + 1e-9) + 1.0) / rate;
    if (nb - a->last_beat < 0.25 / rate)
        nb += 1.0 / rate;
    return nb;
}

/* The step after one at beat b: on the transport's grid while it rolls, else a step later */
static double arp_after(const zm_arp* a, double b) {
    return a->rolling ? arp_grid_next(a, b) : b + 1.0 / arp_rate(a);
}

/* The pattern: (index into held, octave) per position. Up / down / random by key (ties: arrival), as played by
   arrival; octave-major (the notes, then the notes an octave up ...) */
typedef struct {
    uint8_t note[ZM_ARP_HELD * ZM_ARP_MAX_OCTAVES];
    uint8_t oct[ZM_ARP_HELD * ZM_ARP_MAX_OCTAVES];
    int n;
} arp_pattern;

static void arp_order(const zm_arp* a, int by_key, uint8_t* idx) {
    int n = a->n_held;
    for (int i = 0; i < n; ++i)
        idx[i] = (uint8_t)i;
    /* insertion sort (n <= 32) */
    for (int i = 1; i < n; ++i) {
        uint8_t v = idx[i];
        int j = i - 1;
        while (j >= 0) {
            const zm_arp_note *p = &a->held[idx[j]], *q = &a->held[v];
            int gt = by_key ? (p->key > q->key || (p->key == q->key && p->seq > q->seq)) : p->seq > q->seq;
            if (!gt)
                break;
            idx[j + 1] = idx[j];
            --j;
        }
        idx[j + 1] = v;
    }
}

static void arp_pattern_make(const zm_arp* a, arp_pattern* p) {
    uint8_t idx[ZM_ARP_HELD];
    int oct = a->octaves < 1 ? 1 : a->octaves > ZM_ARP_MAX_OCTAVES ? ZM_ARP_MAX_OCTAVES : a->octaves;
    arp_order(a, a->mode != ZM_ARP_PLAYED, idx);
    p->n = 0;
    for (int o = 0; o < oct; ++o)
        for (int i = 0; i < a->n_held; ++i) {
            if (a->held[idx[i]].key + 12 * o > 127)
                continue;
            p->note[p->n] = idx[i];
            p->oct[p->n] = (uint8_t)o;
            ++p->n;
        }
    if (a->mode == ZM_ARP_DOWN) {
        for (int i = 0, j = p->n - 1; i < j; ++i, --j) {
            uint8_t t = p->note[i];
            p->note[i] = p->note[j];
            p->note[j] = t;
            t = p->oct[i];
            p->oct[i] = p->oct[j];
            p->oct[j] = t;
        }
    } else if (a->mode == ZM_ARP_UPDOWN && p->n > 2) {
        /* up, then down without the ends: C E G E */
        int n = p->n;
        for (int i = n - 2; i >= 1; --i) {
            p->note[p->n] = p->note[i];
            p->oct[p->n] = p->oct[i];
            ++p->n;
        }
    }
}

int zm_arp_pattern_len(const zm_arp* a) {
    arp_pattern p;
    arp_pattern_make(a, &p);
    return p.n;
}

static int arp_emit(zm_arp_ev* out, int n, int max, uint32_t frame, uint8_t b0, uint8_t b1, uint8_t b2, uint32_t id,
                    uint32_t parent) {
    if (n >= max)
        return n;
    zm_arp_ev* e = &out[n];
    e->frame = frame;
    e->size = 3;
    e->data[0] = b0;
    e->data[1] = b1;
    e->data[2] = b2;
    e->id = id;
    e->parent = parent;
    return n + 1;
}

static int arp_note_off(zm_arp* a, uint32_t frame, zm_arp_ev* out, int n, int max) {
    if (!a->out_on)
        return n;
    a->out_on = 0;
    return arp_emit(out, n, max, frame, (uint8_t)(0x80 | a->out_chan), a->out_key, 0, a->out_id, 0);
}

static uint32_t arp_rand(zm_arp* a) {
    uint32_t x = a->rnd ? a->rnd : 0x9E3779B9u;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    a->rnd = x;
    return x;
}

/* A step at frame (beat b): the pattern's next note */
static int arp_step(zm_arp* a, uint32_t frame, double b, zm_arp_ev* out, int n, int max) {
    arp_pattern p;
    arp_pattern_make(a, &p);
    if (!p.n) {
        a->playing = 0;
        return n;
    }
    int i;
    if (a->mode == ZM_ARP_RANDOM)
        i = (int)(arp_rand(a) % (uint32_t)p.n);
    else
        i = a->pos % p.n;
    a->pos = i + 1;
    const zm_arp_note* h = &a->held[p.note[i]];
    n = arp_note_off(a, frame, out, n, max);
    a->counter = zynring_id_next(ZYNRING_ID_ZYNMOD, a->counter);
    a->out_on = 1;
    a->out_key = (uint8_t)(h->key + 12 * p.oct[i]);
    a->out_chan = h->chan;
    a->out_id = a->counter;
    a->last_beat = b;
    double rate = arp_rate(a);
    double gate = a->gate < 0.05 ? 0.05 : a->gate > 1.0 ? 1.0 : a->gate;
    /* (a full gate ends just before the next step's note on) */
    a->out_off_beat = b + gate / rate - (gate >= 1.0 ? 1e-9 : 0.0);
    ++a->steps;
    return arp_emit(out, n, max, frame, (uint8_t)(0x90 | h->chan), a->out_key, h->vel ? h->vel : 1, a->out_id, h->id);
}

static void arp_remove(zm_arp* a, int i) {
    memmove(a->held + i, a->held + i + 1, (size_t)(a->n_held - i - 1) * sizeof a->held[0]);
    --a->n_held;
    /* (the position stays, so the pattern goes on near where it was) */
}

static int arp_any_down(const zm_arp* a) {
    for (int i = 0; i < a->n_held; ++i)
        if (a->held[i].down)
            return 1;
    return 0;
}

void zm_arp_relocate(zm_arp* a, double beat, double jump) {
    a->last_beat += jump;
    if (a->playing) {
        if (a->rolling)
            a->next_beat = arp_grid_next(a, beat);
        else
            a->next_beat += jump;
        a->grid_rolling = a->rolling;
    }
    if (a->out_on)
        a->out_off_beat += jump;
}

int zm_arp_reset(zm_arp* a, uint32_t frame, zm_arp_ev* out, int max) {
    a->n_held = 0;
    a->playing = 0;
    a->pos = 0;
    return arp_note_off(a, frame, out, 0, max);
}

/* The frame (>= from) a beat falls on in the cycle, nframes (or more) if not in it */
static uint32_t arp_frame_of(double beat, double beat0, double bpf, uint32_t nframes) {
    if (!(bpf > 0.0))
        return nframes;
    double f = ceil((beat - beat0) / bpf - 1e-9);
    if (f < 0.0)
        return 0;
    if (f >= (double)nframes)
        return nframes;
    return (uint32_t)f;
}

int zm_arp_process(zm_arp* a, const zm_arp_ev* in, int n_in, double beat0, double bpf, uint32_t nframes,
                   zm_arp_ev* out, int max) {
    int n = 0, k = 0;
    if (a->playing && a->rolling != a->grid_rolling) {
        /* the transport started without a jump (a start, the arp's beat already the transport's): its grid from here;
           stopped: the steps go on a step apart */
        if (a->rolling)
            a->next_beat = arp_grid_next(a, beat0);
        a->grid_rolling = a->rolling;
    }
    while (1) {
        uint32_t fi = k < n_in ? in[k].frame : nframes;
        if (fi >= nframes && k < n_in)
            fi = nframes - 1;   /* (late input: at the cycle's end) */
        uint32_t fo = a->out_on ? arp_frame_of(a->out_off_beat, beat0, bpf, nframes) : nframes;
        uint32_t fs = a->playing ? arp_frame_of(a->next_beat, beat0, bpf, nframes) : nframes;
        uint32_t t = fo < fi ? fo : fi;
        t = fs < t ? fs : t;
        if (t >= nframes && k >= n_in)
            break;
        double b = beat0 + (double)t * bpf;
        if (a->out_on && fo == t) {
            n = arp_note_off(a, t, out, n, max);
            continue;
        }
        if (k < n_in && fi == t) {
            const zm_arp_ev* e = &in[k++];
            if (e->size < 1)
                continue;
            uint8_t st = e->data[0], type = st & 0xF0, chan = st & 0x0F;
            uint8_t d1 = e->size > 1 ? e->data[1] & 0x7F : 0, d2 = e->size > 2 ? e->data[2] & 0x7F : 0;
            if (type == 0x90 && d2) {
                if (a->latch && !arp_any_down(a))
                    a->n_held = 0;     /* a new set */
                if (a->n_held >= ZM_ARP_HELD)
                    arp_remove(a, 0);
                zm_arp_note* h = &a->held[a->n_held++];
                h->key = d1;
                h->vel = d2;
                h->chan = chan;
                h->down = 1;
                h->id = e->id;
                h->seq = ++a->seq;
                if (!a->playing) {
                    a->playing = 1;
                    a->pos = 0;
                    n = arp_step(a, t, b, out, n, max);
                    /* (a key down just before a grid step, e.g. the sequencer's note on the grid a little early
                       on the transport's quantised ticks: that step is this one, not a second note) */
                    a->next_beat = arp_after(a, b);
                    a->grid_rolling = a->rolling;
                }
            } else if (type == 0x80 || type == 0x90) {
                int found = -1;
                for (int i = 0; i < a->n_held; ++i) {
                    const zm_arp_note* h = &a->held[i];
                    if (!h->down)
                        continue;
                    if (e->id ? h->id == e->id : (h->key == d1 && h->chan == chan)) {
                        found = i;
                        break;
                    }
                }
                if (found < 0 && e->id)
                    for (int i = 0; i < a->n_held; ++i)
                        if (a->held[i].down && a->held[i].key == d1 && a->held[i].chan == chan) {
                            found = i;
                            break;
                        }
                if (found >= 0) {
                    if (a->latch)
                        a->held[found].down = 0;
                    else
                        arp_remove(a, found);
                }
                if (!a->n_held)
                    a->playing = 0;
            } else if (type == 0xB0 && (d1 == 120 || d1 == 123)) {
                a->n_held = 0;
                a->playing = 0;
                n = arp_note_off(a, t, out, n, max);
                if (n < max)
                    out[n++] = *e;
            } else if (type == 0xB0 && d1 == 64) {
                /* (the sustain pedal: the arp's notes are short; held keys are the pattern) */
            } else if (n < max) {
                zm_arp_ev o = *e;
                o.frame = t;
                o.id = o.parent = 0;
                out[n++] = o;
            }
            continue;
        }
        if (a->playing && fs == t) {
            double sb = a->next_beat;
            n = arp_step(a, t, b, out, n, max);
            a->next_beat = arp_after(a, sb);   /* (from the step's own beat: no drift by the frames' rounding) */
            /* (a stalled transport: no catching up on the steps missed) */
            if (a->next_beat <= b)
                a->next_beat = arp_after(a, b);
            continue;
        }
        break;
    }
    return n;
}
