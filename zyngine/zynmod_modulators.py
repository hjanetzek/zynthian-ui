# ******************************************************************************
# ZYNTHIAN PROJECT: the ZM modulators' maths (zynmod_modulators)
#
# The built-in modulators of the ZM engine (zynthian_engine_zynmod_modulators,
# docs/modulation.md "ZM modulators"): LFO, Random / S&H, MIDI CC, MIDI note, Envelope. Plain
# Python, no zynthian imports: the state a native renderer (zynmod, docs/zynmod.md "M2b")
# mirrors in C, the same maths, the same hash.
#
# Voice-capable (design §4.3): a modulator's parameters are shared, its state lives per
# voice instance (an LFO's phase, the S&H's position, a note's gate, velocity, pitch,
# aftertouch). Note events reach the voices through a voice allocator (note on/off =>
# voice index; voice count; priority): mono last-note (M2) or poly (the MPE expander).
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

import math

# ------------------------------------------------------------------------------
# The hash (random values, seeded): splitmix64, as zynmod's C (uint64_t arithmetic)
# ------------------------------------------------------------------------------

M64 = (1 << 64) - 1
SEED_MAX = 0xFFFF       # the seed controllers' range (any uint32 works in the maths)


def splitmix64(x):
    """splitmix64's output for state x (one step): a well mixed uint64"""
    z = (x + 0x9E3779B97F4A7C15) & M64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & M64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & M64
    return z ^ (z >> 31)


def hash_unit(seed, n):
    """The value of cycle n for a seed: uniform in [0, 1), the same for the same (seed, n),
    whenever and however often it is read. C: (splitmix64(splitmix64(seed) ^ (uint64_t)n) >> 11)
    * 0x1.0p-53"""
    h = splitmix64(splitmix64(seed & M64) ^ (n & M64))
    return (h >> 11) * (1.0 / (1 << 53))


def voice_seed(seed, voice):
    """A voice's seed: voice 0 has the modulator's seed, others one derived from it (their own
    sequences, still recalled by the seed)"""
    if voice == 0:
        return seed & 0xFFFFFFFF
    return splitmix64((seed & 0xFFFFFFFF) + voice) & 0xFFFFFFFF


# ------------------------------------------------------------------------------
# Shapes, rates, divisions
# ------------------------------------------------------------------------------

SHAPES = ("sine", "triangle", "saw", "ramp", "square", "random")

# Tempo-synced rates: one cycle lasts (label, beats, bars); a bar = the time signature's beats
DIVISIONS = (
    ("8 bars", 0, 8), ("4 bars", 0, 4), ("2 bars", 0, 2), ("1 bar", 0, 1),
    ("1/2", 2.0, 0), ("1/4.", 1.5, 0), ("1/2T", 4.0 / 3.0, 0), ("1/4", 1.0, 0),
    ("1/8.", 0.75, 0), ("1/4T", 2.0 / 3.0, 0), ("1/8", 0.5, 0), ("1/16.", 0.375, 0),
    ("1/8T", 1.0 / 3.0, 0), ("1/16", 0.25, 0), ("1/16T", 1.0 / 6.0, 0), ("1/32", 0.125, 0),
)
DIVISION_LABELS = tuple(d[0] for d in DIVISIONS)
DEFAULT_DIVISION = DIVISION_LABELS.index("1/4")

RATE_MIN = 0.01         # Hz
RATE_MAX = 20.0         # Hz (the Python tick makes ~10 Hz the useful top until zynmod renders it)


def division_beats(division, beats_per_bar=4):
    """A division's cycle length in beats (division: index into DIVISIONS)"""
    _, beats, bars = DIVISIONS[max(0, min(len(DIVISIONS) - 1, int(division)))]
    return bars * max(1, beats_per_bar) if bars else beats


def shape_value(shape, x):
    """A periodic shape at x in [0, 1): -1..1 (random isn't periodic: RandomModel / LFOModel)"""
    if shape == "sine":
        return math.sin(2 * math.pi * x)
    if shape == "triangle":
        return 1.0 - 4.0 * abs(x - 0.5)
    if shape == "saw":
        return 1.0 - 2.0 * x
    if shape == "ramp":
        return 2.0 * x - 1.0
    if shape == "square":
        return 1.0 if x < 0.5 else -1.0
    raise ValueError(f"Unknown shape '{shape}'")


class Tempo:
    """Where synced modulators get the tempo: bpm() (the effective tempo: zynseq's with its
    factor) and beats_per_bar(). The engine gives one reading zynseq; tests a fixed one."""

    def __init__(self, bpm=120.0, beats_per_bar=4):
        self._bpm = bpm
        self._bpb = beats_per_bar

    def bpm(self):
        return self._bpm

    def beats_per_bar(self):
        return self._bpb


class Clock:
    """The rate of a clocked modulator (LFO, Random): free (Hz) or synced to the tempo (a
    division). Shared by the voices: cycles_per_second() at a moment."""

    def __init__(self, tempo=None):
        self.tempo = tempo or Tempo()
        self.sync = False
        self.rate = 1.0             # Hz, free
        self.division = DEFAULT_DIVISION

    def cycles_per_second(self):
        if not self.sync:
            return max(0.0, float(self.rate))
        try:
            bpm = float(self.tempo.bpm())
            bpb = int(self.tempo.beats_per_bar())
        except Exception:
            bpm, bpb = 120.0, 4
        beats = division_beats(self.division, bpb)
        return bpm / 60.0 / beats if beats > 0 and bpm > 0 else 0.0


class VoicePosition:
    """A voice's position (cycles) in its clock: anchored (t, cycles, cps). A new rate (a
    controller, a tempo change) re-anchors at the time it is first read with it, so the position
    goes on without a jump. One tuple, replaced whole: any thread may read (the tick, a UI)."""

    __slots__ = ("anchor",)

    def __init__(self, t=0.0, cycles=0.0, cps=0.0):
        self.anchor = (t, cycles, cps)

    def cycles(self, t, cps):
        t0, c0, cps0 = self.anchor
        c = c0 + (t - t0) * cps0
        if cps != cps0:
            self.anchor = (t, c, cps)
        return c

    def reset(self, t, cycles=0.0, cps=None):
        if cps is None:
            cps = self.anchor[2]
        self.anchor = (t, cycles, cps)


# ------------------------------------------------------------------------------
# Voice allocation
# ------------------------------------------------------------------------------

# A note off's release velocity without one (MIDI: a note on with velocity 0 means 64; steals, all
# notes off and a key's restart use it too)
RELEASE_VEL = 64

# The incoming expression a MIDI note voice keeps (VoiceEvent "expr": its dim): its channel's bend,
# pressure and timbre (CC74), then (+ XD_MASTER) an MPE input's master channel's (zynmod_voices.h ZM_XD_*)
XD_BEND, XD_PRESSURE, XD_TIMBRE, XD_MASTER = range(4)
TIMBRE_REST = 64.0 / 127.0      # CC74's resting value (MPE: the centre)


class VoiceEvent:
    """What a voice allocator tells the voices: kind "on" (a voice takes a note: legato when
    its gate was open already), "off" (a voice's gate closes), "keyup" (poly: the note's key was
    released while the sustain pedal holds it: the gate stays open); "pressure" (the MPE expander:
    a voice's aftertouch, value 0..127; "expr": a voice's incoming expression, dim XD_* (+ XD_MASTER: an
    MPE master's), x its value: bend in bend ranges (the member channels' range: +-1), pressure and
    timbre 0..1). Poly events also carry the note's input channel (chan)
    and whether they are a steal's. "off" and "keyup" carry the release velocity (rvel: the note
    off's, RELEASE_VEL without one). "on", "off" and "keyup" carry the note's id (id: its own or the
    allocator's stand-in, ID_STANDIN | a counter; not part of key())."""

    __slots__ = ("kind", "voice", "note", "velocity", "legato", "chan", "steal", "value", "rvel", "dim", "x", "id")

    def __init__(self, kind, voice, note=None, velocity=None, legato=False, chan=0, steal=False, value=0,
                 rvel=RELEASE_VEL, dim=0, x=0.0, id=0):
        self.id = id
        self.kind = kind
        self.voice = voice
        self.note = note
        self.velocity = velocity
        self.legato = legato
        self.chan = chan
        self.steal = steal
        self.value = value
        self.rvel = rvel
        self.dim = dim
        self.x = x

    def key(self):
        return (self.kind, self.voice, self.note, self.velocity, self.legato, self.chan, self.steal, self.value,
                self.rvel if self.kind in ("off", "keyup") else None,
                (self.dim, self.x) if self.kind == "expr" else None)

    def __repr__(self):
        extra = f", chan={self.chan}" if self.chan else ""
        extra += ", steal" if self.steal else ""
        extra += f", value={self.value}" if self.kind == "pressure" else ""
        extra += f", rvel={self.rvel}" if self.kind in ("off", "keyup") else ""
        extra += f", dim={self.dim}, x={self.x}" if self.kind == "expr" else ""
        return f"VoiceEvent({self.kind}, v{self.voice}, note={self.note}, vel={self.velocity}, legato={self.legato}{extra})"

    def __eq__(self, other):
        return isinstance(other, VoiceEvent) and self.key() == other.key()


class VoiceAllocator:
    """The interface: notes in, voice events out. voice_count voices (0..n-1); priority the rule
    choosing the sounding note(s). MonoAllocator (one voice: a mono modulation chain),
    PolyAllocator (N voices: the MPE expander, design §4.2: an MPE channel per voice). The C
    allocators (zynlibs/zynmod/zynmod_voices.c) mirror both."""

    voice_count = 1
    priority = "last"

    def note_on(self, note, velocity, chan=0, id=0):
        """[VoiceEvent]; id: the note's (0: a stand-in)"""
        raise NotImplementedError

    def note_off(self, note, chan=0, rvel=RELEASE_VEL, id=0):
        """[VoiceEvent]; rvel: the note off's release velocity; id: the note's (0, or no note has it: the
        key's oldest note)"""
        raise NotImplementedError

    def _note_id(self, id):
        """A note on's id: its own, else the next stand-in (zynmod_voices.c note_id)"""
        if id:
            return id
        self.standin = (getattr(self, "standin", 0) + 1) & ID_COUNTER_MASK or 1
        return ID_STANDIN | self.standin

    def sustain(self, on):
        """[VoiceEvent]: the sustain pedal (poly; mono ignores it)"""
        return []

    def all_off(self):
        """[VoiceEvent]: every voice's gate closed, the held notes forgotten"""
        raise NotImplementedError

    def voice_of(self, note, chan=0):
        """The voice playing note now, None"""
        raise NotImplementedError


class MonoAllocator(VoiceAllocator):
    """One voice, last-note priority: the newest held note sounds. A note while another is held
    is legato (the gate stays open); releasing the sounding note returns to the newest note still
    held (legato), the last release closes the gate. Held notes by id (a note off without a known
    id: the key's oldest); retrigger (the default, a mono chain's): a key held again replaces its
    earlier note (one note off ends it), else the key is held twice (FIFO)."""

    voice_count = 1
    priority = "last"

    def __init__(self, retrigger=True):
        self.retrigger = bool(retrigger)
        self.standin = 0
        self.held = []          # [(note, velocity, id)], oldest first

    def note_on(self, note, velocity, chan=0, id=0):
        id = self._note_id(id)
        legato = bool(self.held)
        if self.retrigger:
            self.held = [h for h in self.held if h[0] != note]
        if len(self.held) == MONO_MAX_HELD:
            del self.held[0]
        self.held.append((note, velocity, id))
        return [VoiceEvent("on", 0, note, velocity, legato, id=id)]

    def _find(self, note, id):
        if id:
            for i, h in enumerate(self.held):
                if h[2] == id:
                    return i
        return next((i for i, h in enumerate(self.held) if h[0] == note), None)

    def note_off(self, note, chan=0, rvel=RELEASE_VEL, id=0):
        i = self._find(note, id)
        if i is None:
            return []
        sounding = i == len(self.held) - 1
        was = self.held.pop(i)[2]
        if not sounding:
            return []
        if self.held:
            note, velocity, nid = self.held[-1]
            return [VoiceEvent("on", 0, note, velocity, True, id=nid)]
        return [VoiceEvent("off", 0, rvel=rvel, id=was)]

    def all_off(self):
        was = self.held[-1][2] if self.held else 0
        self.held = []
        return [VoiceEvent("off", 0, id=was)] if was else []

    def voice_of(self, note, chan=0):
        return 0 if self.held and self.held[-1][0] == note else None


# Poly voice states (zynmod_voices.h ZM_VS_*)
VS_IDLE, VS_HELD, VS_SUSTAINED, VS_RELEASED = range(4)
POLY_MAX_VOICES = 16
POLY_MAX_STOLEN = 32
MONO_MAX_HELD = 128
# Note ids (zynmod_voices.h ZM_ID_*): origin << 28 | counter; the allocators' stand-ins: origin 3
ID_ORIGIN_SHIFT = 28
ID_COUNTER_MASK = 0x0FFFFFFF
ID_STANDIN = 3 << ID_ORIGIN_SHIFT


class PolyAllocator(VoiceAllocator):
    """N voices (the MPE expander: one member channel per voice), notes keyed by their id (a note on
    without one gets a stand-in; a note off whose id no note has: the oldest note of its key, input
    channel and note). A note takes the oldest free voice (released longest ago; never used counts as
    oldest, the lowest index first); with none free it steals the voice whose note started first (held
    or sustained alike): "oldest released, then oldest held", the order of synths such as AMYX, so the
    expander's voices and the synth's stay together at the same voice count. A key that sounds again:
    a voice of its own (its note offs end its notes oldest first), with retrigger its voice restarts
    (one key one note). The sustain pedal keeps released keys' voices (gates open, "keyup") until it
    lifts. legato: a steal is legato (no restart) and a voice whose note is released takes the newest
    stolen note still held (legato), as MonoAllocator returns to a held note.

    The same rules and order of events as zynmod_voices.c (ZM_ALLOC_POLY); the parity tests
    compare them event by event."""

    priority = "oldest-steal"

    def __init__(self, voices=4, legato=False, retrigger=False):
        self.voice_count = max(1, min(POLY_MAX_VOICES, int(voices)))
        self.legato = bool(legato)
        self.retrigger = bool(retrigger)
        self.standin = 0
        n = self.voice_count
        self.v_id = [0] * n
        self.v_key = [0] * n
        self.v_vel = [0] * n
        self.v_rvel = [RELEASE_VEL] * n
        self.v_state = [VS_IDLE] * n
        self.v_on = [0] * n
        self.v_off = [0] * n
        self.clock = 0
        self.sustained = False
        self.last_voice = 0
        self.stolen = []            # [(key, velocity, id)] oldest first (legato only)

    @staticmethod
    def _key(chan, note):
        return ((int(chan) & 0x0F) << 7) | (int(note) & 0x7F)

    def _ev(self, kind, voice, key, velocity, legato=False, steal=False, id=0):
        return VoiceEvent(kind, voice, key & 0x7F, velocity, bool(legato), key >> 7, bool(steal), id=id)

    def _sounds(self, v):
        return self.v_state[v] in (VS_HELD, VS_SUSTAINED)

    def _voice_of_key(self, key):
        """The voice of the key's newest note"""
        best = None
        for v in range(self.voice_count):
            if self._sounds(v) and self.v_key[v] == key and (best is None or self.v_on[v] > self.v_on[best]):
                best = v
        return best

    def _voice_of_id(self, id):
        return next((v for v in range(self.voice_count) if id and self._sounds(v) and self.v_id[v] == id), None)

    def _stolen_of_id(self, id):
        return next((i for i, s in enumerate(self.stolen) if id and s[2] == id), None)

    def _stolen_of_key(self, key):
        return next((i for i, s in enumerate(self.stolen) if s[0] == key), None)

    def _take(self, v, key, velocity, id):
        self.v_key[v] = key
        self.v_id[v] = id
        self.v_vel[v] = velocity
        self.v_state[v] = VS_HELD
        self.v_on[v] = self.clock
        self.last_voice = v

    def _release(self, v):
        out = [self._ev("off", v, self.v_key[v], self.v_vel[v], id=self.v_id[v])]
        out[0].rvel = self.v_rvel[v]
        if self.legato and self.stolen:
            key, vel, id = self.stolen.pop()
            self._take(v, key, vel, id)
            out.append(self._ev("on", v, key, vel, legato=True, id=id))
            return out
        self.v_state[v] = VS_RELEASED
        self.v_off[v] = self.clock
        return out

    def note_on(self, note, velocity, chan=0, id=0):
        key = self._key(chan, note)
        id = self._note_id(id)
        self.clock += 1
        if self.retrigger:
            v = self._voice_of_key(key)
            if v is not None:
                out = [self._ev("off", v, self.v_key[v], self.v_vel[v], id=self.v_id[v])]
                self._take(v, key, velocity, id)
                return out + [self._ev("on", v, key, velocity, id=id)]
            self.stolen = [s for s in self.stolen if s[0] != key]
        free = [i for i in range(self.voice_count) if self.v_state[i] in (VS_IDLE, VS_RELEASED)]
        if free:
            best = min(free, key=lambda i: (0 if self.v_state[i] == VS_IDLE else self.v_off[i], i))
            self._take(best, key, velocity, id)
            return [self._ev("on", best, key, velocity, id=id)]
        best = min(range(self.voice_count), key=lambda i: (self.v_on[i], i))
        if self.legato and self.v_state[best] == VS_HELD:
            i = self._stolen_of_id(self.v_id[best])
            if i is not None:
                del self.stolen[i]
            if len(self.stolen) == POLY_MAX_STOLEN:
                del self.stolen[0]
            self.stolen.append((self.v_key[best], self.v_vel[best], self.v_id[best]))
        out = [self._ev("off", best, self.v_key[best], self.v_vel[best], steal=True, id=self.v_id[best])]
        self._take(best, key, velocity, id)
        return out + [self._ev("on", best, key, velocity, legato=self.legato, steal=True, id=id)]

    def note_off(self, note, chan=0, rvel=RELEASE_VEL, id=0):
        key = self._key(chan, note)
        self.clock += 1
        v = None
        if id:
            for i in range(self.voice_count):
                if self.v_state[i] == VS_HELD and self.v_id[i] == id and (v is None or self.v_on[i] < self.v_on[v]):
                    v = i
            if v is None:
                s = self._stolen_of_id(id)
                if s is not None:
                    del self.stolen[s]
                    return []
                if self._voice_of_id(id) is not None:
                    return []
        if v is None:
            s = self._stolen_of_key(key)
            if s is not None:
                del self.stolen[s]
                return []
            for i in range(self.voice_count):
                if self.v_state[i] == VS_HELD and self.v_key[i] == key and (v is None or self.v_on[i] < self.v_on[v]):
                    v = i
        if v is None:
            return []
        self.v_rvel[v] = rvel
        if self.sustained:
            self.v_state[v] = VS_SUSTAINED
            ev = self._ev("keyup", v, key, self.v_vel[v], id=self.v_id[v])
            ev.rvel = rvel
            return [ev]
        return self._release(v)

    def sustain(self, on):
        on = bool(on)
        if on == self.sustained:
            return []
        self.sustained = on
        if on:
            return []
        out = []
        for v in range(self.voice_count):
            if self.v_state[v] == VS_SUSTAINED:
                self.clock += 1
                out += self._release(v)
        return out

    def all_off(self):
        out = []
        self.stolen = []
        for v in range(self.voice_count):
            if self._sounds(v):
                self.clock += 1
                out.append(self._ev("off", v, self.v_key[v], self.v_vel[v], id=self.v_id[v]))
                self.v_state[v] = VS_RELEASED
                self.v_off[v] = self.clock
        return out

    def voice_of(self, note, chan=0):
        return self._voice_of_key(self._key(chan, note))

    def voice_state(self, voice):
        return self.v_state[voice] if 0 <= voice < self.voice_count else VS_IDLE


class ExpanderInput:
    """The MPE expander's input as its poly modulators see it (zynmod.c x_input_event, the voice
    events): MIDI events through a PolyAllocator, plus "pressure" events (a voice's aftertouch: its
    note's channel pressure, also at a note on when the channel has some (a new note starts at 0),
    poly pressure of its key; an MPE input's master channel pressure to every voice with an open
    gate) and "expr" events (a voice's incoming bend, pressure and timbre: its channel's at its note on
    and when they change while it sounds; an MPE master's to every voice). mpe: the input's channel 0
    is an MPE master (lower zone; set, not read from an MCM); bend ranges: a plain channel's (and the
    master's) and an MPE member channel's, an RPN 0 sets its channel's. For the parity tests; the
    expander itself runs natively only."""

    def __init__(self, voices=4, legato=False, mpe=False, bend_range=2.0, mpe_bend_range=48.0, retrigger=False):
        self.allocator = PolyAllocator(voices, legato, retrigger)
        self.mpe = mpe
        self.mpe_bend_range = mpe_bend_range
        self.ch_pressure = [0.0] * 16
        self.ch_val = [[0.0, 0.0, TIMBRE_REST] for _ in range(16)]
        self.bend_range = [mpe_bend_range if mpe and c != 0 else bend_range for c in range(16)]
        self.rpn = [[127, 127] for _ in range(16)]

    def _pressure(self, voice, p):
        return VoiceEvent("pressure", voice, value=max(0, min(127, int(round(p * 127.0)))))

    @staticmethod
    def _expr(voice, dim, master, value, rng):
        x = value if dim != XD_BEND else (value / rng if rng > 0.0 else 0.0)
        return VoiceEvent("expr", voice, dim=dim + (XD_MASTER if master else 0), x=x)

    def _master(self, dim, value):
        return [self._expr(v, dim, True, value, self.mpe_bend_range) for v in range(self.allocator.voice_count)]

    def _notes(self, events):
        out = []
        for ev in events:
            out.append(ev)
            if ev.kind == "on":
                p = self.ch_val[ev.chan][XD_PRESSURE]
                if ev.legato or p > 0.0:
                    out.append(self._pressure(ev.voice, p))
                for d in range(XD_MASTER):
                    out.append(self._expr(ev.voice, d, False, self.ch_val[ev.chan][d], self.bend_range[ev.chan]))
        return out

    def _sounding(self, chan=None):
        a = self.allocator
        return [v for v in range(a.voice_count)
                if a.v_state[v] in (VS_HELD, VS_SUSTAINED) and (chan is None or a.v_key[v] >> 7 == chan)]

    def _expression_in(self, chan, dim, value):
        self.ch_val[chan][dim] = value
        if dim == XD_PRESSURE:
            self.ch_pressure[chan] = value
        out = []
        for v in self._sounding(chan):
            if dim == XD_PRESSURE:
                out.append(self._pressure(v, value))
            out.append(self._expr(v, dim, False, value, self.bend_range[chan]))
        return out

    def event(self, data):
        """[VoiceEvent] for one MIDI event (bytes)"""
        status = data[0]
        if status < 0x80 or status >= 0xF0 or len(data) < 2:
            return []
        kind, chan = status & 0xF0, status & 0x0F
        d1 = data[1] & 0x7F
        d2 = data[2] & 0x7F if len(data) > 2 else 0
        master = self.mpe and chan == 0
        a = self.allocator
        if kind == 0x90 and d2 > 0:
            return self._notes(a.note_on(d1, d2, chan))
        if kind in (0x80, 0x90):
            return self._notes(a.note_off(d1, chan, d2 if kind == 0x80 else RELEASE_VEL))
        if kind == 0xA0:
            v = a.voice_of(d1, chan)
            return [] if v is None else [self._pressure(v, d2 / 127.0)]
        if kind == 0xD0:
            if master:
                return [self._pressure(v, d1 / 127.0) for v in self._sounding()] + self._master(XD_PRESSURE,
                                                                                             d1 / 127.0)
            return self._expression_in(chan, XD_PRESSURE, d1 / 127.0)
        if kind == 0xE0:
            value = ((d1 | (d2 << 7)) - 8192.0) / 8192.0 * self.bend_range[chan]
            return self._master(XD_BEND, value) if master else self._expression_in(chan, XD_BEND, value)
        if kind == 0xB0:
            if d1 == 74:
                return self._master(XD_TIMBRE, d2 / 127.0) if master else self._expression_in(chan, XD_TIMBRE,
                                                                                               d2 / 127.0)
            if d1 == 64:
                return self._notes(a.sustain(d2 >= 64))
            if d1 in (120, 123):
                return self._notes(a.all_off())
            if d1 == 121:
                if master:
                    return self._master(XD_BEND, 0.0) + self._master(XD_PRESSURE, 0.0) + \
                        self._master(XD_TIMBRE, TIMBRE_REST)
                return self._expression_in(chan, XD_BEND, 0.0) + self._expression_in(chan, XD_PRESSURE, 0.0) + \
                    self._expression_in(chan, XD_TIMBRE, TIMBRE_REST)
            rpn = self.rpn[chan]
            if d1 == 101:
                rpn[0] = d2
            elif d1 == 100:
                rpn[1] = d2
            elif d1 in (98, 99):
                rpn[0] = rpn[1] = 127
            elif d1 == 6 and rpn == [0, 0]:
                self.bend_range[chan] = float(d2)
            elif d1 == 38 and rpn == [0, 0]:
                self.bend_range[chan] = math.floor(self.bend_range[chan]) + d2 / 100.0
        return []


# ------------------------------------------------------------------------------
# Modulators: parameters shared, state per voice
# ------------------------------------------------------------------------------

class Modulator:
    """A modulator's outputs (names; the first is the main one), polarity per output
    (is_bipolar), value(output, t, voice). Note input (notes_wanted): note_on / note_off /
    pressure / all_off through its voice allocator, at time t (CLOCK_MONOTONIC seconds)."""

    kind = ""
    outputs = ("out",)

    def __init__(self, allocator=None):
        self.allocator = allocator or MonoAllocator()
        self.voices = [self.new_voice() for _ in range(self.allocator.voice_count)]

    def new_voice(self):
        return None

    @property
    def notes_wanted(self):
        """True if notes change its values (the engine feeds it its chain's channel)"""
        return False

    def is_bipolar(self, output="out"):
        return True

    def value(self, output, t, voice=0):
        raise NotImplementedError

    # Note input

    def note_on(self, note, velocity, t, chan=0):
        # (the channel only where it matters: allocators of the first interface take none)
        evs = self.allocator.note_on(note, velocity, chan) if chan else self.allocator.note_on(note, velocity)
        for ev in evs:
            self.voice_event(ev, t)

    def note_off(self, note, t, chan=0, rvel=RELEASE_VEL):
        evs = self.allocator.note_off(note, chan, rvel)
        for ev in evs:
            self.voice_event(ev, t)

    def sustain(self, on, t):
        for ev in self.allocator.sustain(on):
            self.voice_event(ev, t)

    def all_off(self, t):
        for ev in self.allocator.all_off():
            self.voice_event(ev, t)

    def pressure(self, value, t, note=None):
        """Aftertouch 0..127: channel pressure (note None) or a note's (poly)"""
        pass

    def bend(self, value, t):
        """The channel's pitch bend (0..16383)"""
        pass

    def timbre(self, value, t):
        """The channel's CC74 (0..127)"""
        pass

    def reset_controllers(self, t):
        """CC 121: bend, pressure and timbre back at rest"""
        pass

    def voice_event(self, ev, t):
        pass


class ClockedModulator(Modulator):
    """A modulator moving on a clock (LFO, Random): its position per voice; retrigger: a voice
    that starts (a note on with the gate closed; legato notes don't) restarts its cycle"""

    def __init__(self, allocator=None, tempo=None):
        self.clock = Clock(tempo)
        self.bipolar = True
        self.retrigger = False
        self.seed = 0
        super().__init__(allocator)

    def new_voice(self):
        return VoicePosition()

    @property
    def notes_wanted(self):
        return self.retrigger

    def is_bipolar(self, output="out"):
        return self.bipolar

    def cycles(self, t, voice=0):
        return self.voices[voice].cycles(t, self.clock.cycles_per_second())

    def voice_event(self, ev, t):
        if ev.kind == "on" and not ev.legato and self.retrigger and 0 <= ev.voice < len(self.voices):
            self.restart(ev.voice, t)

    def restart(self, voice, t):
        raise NotImplementedError

    def _polar(self, v):
        return v if self.bipolar else (v + 1.0) * 0.5


class LFOModel(ClockedModulator):
    """An LFO: shape, rate (clock), phase (0..1 offset), bipolar (-1..1) or unipolar (0..1);
    retrigger: a starting voice restarts at its phase. The random shape is a sample and hold
    from the hash (seed)."""

    kind = "lfo"

    def __init__(self, allocator=None, tempo=None):
        self.shape = "sine"
        self.phase = 0.0
        super().__init__(allocator, tempo)

    def value(self, output, t, voice=0):
        c = self.cycles(t, voice) + self.phase
        if self.shape == "random":
            v = hash_unit(voice_seed(self.seed, voice), math.floor(c)) * 2.0 - 1.0
        else:
            v = shape_value(self.shape, c % 1.0)
        return self._polar(v)

    def restart(self, voice, t):
        self.voices[voice].reset(t, 0.0)


class RandomModel(ClockedModulator):
    """Random / sample and hold: a new value each cycle, from the hash of (seed, cycle): a
    stored seed recalls the same sequence. smoothing (0..1): the part of a cycle over which the
    value glides from the last one (0: steps). Retrigger: a starting voice takes the next value
    at once (the sequence goes on)."""

    kind = "random"

    def __init__(self, allocator=None, tempo=None):
        self.smoothing = 0.0
        super().__init__(allocator, tempo)

    def raw(self, n, voice=0):
        """Cycle n's value, -1..1"""
        return hash_unit(voice_seed(self.seed, voice), n) * 2.0 - 1.0

    def value(self, output, t, voice=0):
        c = self.cycles(t, voice)
        n = math.floor(c)
        v = self.raw(n, voice)
        s = self.smoothing
        if s > 0.0:
            f = c - n
            if f < s:
                v0 = self.raw(n - 1, voice)
                k = f / s
                k = k * k * (3.0 - 2.0 * k)     # smoothstep: no corner at either end
                v = v0 + (v - v0) * k
        return self._polar(v)

    def restart(self, voice, t):
        pos = self.voices[voice]
        pos.reset(t, math.floor(pos.cycles(t, self.clock.cycles_per_second())) + 1.0)


# A MIDI CC modulator's input "the chain": its own chain's MIDI (the chain's zmop, as the note
# modulators hear it), instead of a device's uid or any device (None)
CC_DEVICE_CHAIN = ":chain"


def smooth_value(x, y0, t0, tau, t):
    """An exponential approach (a one-pole lag) from y0 at t0 towards x, time constant tau (s), at t.
    tau 0: x at once. The order of operations is zynmod_zm.c's (smooth_value)."""
    if tau <= 0.0:
        return x
    return x + (y0 - x) * math.exp(-(t - t0) / tau)


class CCModel(Modulator):
    """A MIDI CC as a source (0..1): its number, channel (None: any), device (a MIDI input's uid,
    None: any, CC_DEVICE_CHAIN: its chain's MIDI). The value is the CC's last (None until one
    comes); shared by the voices (a CC is the channel's). smooth (seconds, 0: off): the value glides
    to each new CC exponentially with that time constant (a one-pole lag: 7-bit steps softened),
    closed form from the last CC's time, so it can be read for any time."""

    kind = "cc"

    def __init__(self, allocator=None):
        self.cc = 1
        self.chan = None
        self.device = None
        self.smooth = 0.0
        self.last = None        # the latest CC's value (the target)
        self.y0 = 0.0           # the value when it came,
        self.t0 = None          # and its time (None: no glide)
        super().__init__(allocator)

    def is_bipolar(self, output="out"):
        return False

    def matches(self, chan, cc, device_uid=None):
        """device_uid: the event's (a callable giving it, asked only when needed). The chain input
        matches any device here (the engine checks the chain's channel first)"""
        if cc != self.cc or (self.chan is not None and chan != self.chan):
            return False
        if self.device is not None and self.device != CC_DEVICE_CHAIN:
            uid = device_uid() if callable(device_uid) else device_uid
            if uid != self.device:
                return False
        return True

    def control(self, val, t=None):
        """A CC's value at time t (None: no glide, the value at once)"""
        x = max(0, min(127, int(val))) / 127.0
        if self.last is None or t is None:
            self.y0 = x
        else:
            self.y0 = self.value("out", t)
        self.t0 = t
        self.last = x

    def value(self, output, t, voice=0):
        if self.last is None or self.t0 is None:
            return self.last
        return smooth_value(self.last, self.y0, self.t0, self.smooth, t)


class NoteVoice:
    """A note voice's state: the gate (open while a note is held), the note's velocity and pitch
    (held after the gate closes), aftertouch, the last release's velocity (None before), the note
    on's time (note age) and the note ons so far (per-note random)"""

    __slots__ = ("gate", "note", "velocity", "pressure", "rvel", "t_on", "count", "xin")

    def __init__(self):
        self.gate = False
        self.note = None
        self.velocity = 0
        self.pressure = 0
        self.rvel = None
        self.t_on = 0.0
        self.count = 0
        # the incoming expression (XD_*): its channel's, an MPE master's
        self.xin = [0.0, 0.0, TIMBRE_REST, 0.0, 0.0, TIMBRE_REST]


NOTE_OUTPUTS = ("gate", "velocity", "pitch", "aftertouch", "keytrack", "release_vel", "age", "random",
                "bend", "timbre", "pressure")
# The incoming expression's outputs (for targets outside the synth: docs/modulation.md "MIDI note")
NOTE_EXPRESSION_OUTPUTS = ("bend", "timbre", "pressure")
# Display names of the outputs whose ids aren't words
NOTE_OUTPUT_LABELS = {"keytrack": "key tracking", "release_vel": "release velocity", "age": "note age",
                      "random": "note random", "bend": "pitch bend", "timbre": "timbre (CC74)"}


class NoteModel(Modulator):
    """MIDI notes as sources, through the voice allocator: gate (0/1), velocity (0..1), pitch
    (0..1 across pitch_low..pitch_high, clamped), aftertouch (0..1: channel pressure, or the
    sounding note's poly pressure); key tracking ((note - key_center) / key_span, bipolar,
    clamped to -1..1); release velocity (the last note off's, 0..1, held until the next release;
    none before the first; a steal's off doesn't count); note age (the time since the note on /
    age_time, capped at 1; a time of 0: 1); per-note random (a new value at each note on:
    hash_unit(voice_seed(seed, voice), the voice's note count), unipolar or bipolar). Every "on" is
    a new note for age and random (legato notes too: per note, not per gate). Legato keeps the gate
    open; velocity, pitch, key tracking, age and random hold after the gate closes (None until the
    first note). The incoming expression (2026-12-21, for targets outside the synth): bend (bipolar,
    +-1 = +-the bend range), timbre (CC74, 0..1, rest 64/127) and pressure (channel pressure, 0..1; not
    poly pressure: that is aftertouch's); mono the channel's, per voice (the MPE expander's "expr"
    events) its channel's with an MPE input's master channel added; always a value (rest at first)."""

    kind = "note"
    outputs = NOTE_OUTPUTS

    def __init__(self, allocator=None):
        self.pitch_low = 0
        self.pitch_high = 127
        self.key_center = 60
        self.key_span = 60.0
        self.age_time = 1.0
        self.seed = 0
        self.bipolar = False        # the random output's polarity
        super().__init__(allocator)

    def new_voice(self):
        return NoteVoice()

    @property
    def notes_wanted(self):
        return True

    def is_bipolar(self, output="out"):
        if output in ("keytrack", "bend"):
            return True
        if output == "random":
            return self.bipolar
        return False

    def voice_event(self, ev, t):
        if not 0 <= ev.voice < len(self.voices):
            return
        v = self.voices[ev.voice]
        if ev.kind == "on":
            if not ev.legato:
                v.pressure = 0
            v.gate = True
            v.note = ev.note
            v.velocity = ev.velocity
            v.t_on = t
            v.count += 1
        elif ev.kind == "off":
            v.gate = False
            if not ev.steal:
                v.rvel = ev.rvel
        elif ev.kind == "keyup":
            v.rvel = ev.rvel
        elif ev.kind == "pressure":
            # the MPE expander: the voice's aftertouch (its note's channel or poly pressure)
            v.pressure = max(0, min(127, int(ev.value)))
        elif ev.kind == "expr":
            # the MPE expander: the voice's incoming bend, pressure, timbre (its channel's, the master's)
            if 0 <= ev.dim < 2 * XD_MASTER:
                v.xin[ev.dim] = ev.x

    def pressure(self, value, t, note=None):
        value = max(0, min(127, int(value)))
        if note is None:
            for v in self.voices:
                v.pressure = value
                v.xin[XD_PRESSURE] = value / 127.0
            return
        voice = self.allocator.voice_of(note)
        if voice is not None and 0 <= voice < len(self.voices):
            self.voices[voice].pressure = value

    def bend(self, value, t):
        b = (max(0, min(16383, int(value))) - 8192.0) / 8192.0
        for v in self.voices:
            v.xin[XD_BEND] = b

    def timbre(self, value, t):
        for v in self.voices:
            v.xin[XD_TIMBRE] = max(0, min(127, int(value))) / 127.0

    def reset_controllers(self, t):
        for v in self.voices:
            v.xin[XD_BEND] = 0.0
            v.xin[XD_PRESSURE] = 0.0
            v.xin[XD_TIMBRE] = TIMBRE_REST

    def pitch_value(self, note):
        lo, hi = self.pitch_low, self.pitch_high
        if hi == lo:
            return 1.0 if note >= hi else 0.0
        return max(0.0, min(1.0, (note - lo) / (hi - lo)))

    def value(self, output, t, voice=0):
        if output not in NOTE_OUTPUTS:
            raise ValueError(f"Unknown output '{output}'")
        v = self.voices[voice]
        if output == "gate":
            return 1.0 if v.gate else 0.0
        if output == "aftertouch":
            return v.pressure / 127.0
        if output == "release_vel":
            return None if v.rvel is None else v.rvel / 127.0
        x = v.xin
        if output == "bend":
            y = x[XD_BEND] + x[XD_MASTER + XD_BEND]
            return -1.0 if y < -1.0 else (1.0 if y > 1.0 else y)
        if output == "timbre":
            y = x[XD_TIMBRE] + (x[XD_MASTER + XD_TIMBRE] - TIMBRE_REST)
            return 0.0 if y < 0.0 else (1.0 if y > 1.0 else y)
        if output == "pressure":
            y = x[XD_PRESSURE] + x[XD_MASTER + XD_PRESSURE]
            return 0.0 if y < 0.0 else (1.0 if y > 1.0 else y)
        if v.note is None:
            return None
        if output == "velocity":
            return v.velocity / 127.0
        if output == "pitch":
            return self.pitch_value(v.note)
        if output == "keytrack":
            span = float(self.key_span) if self.key_span > 0 else 1.0
            y = (v.note - self.key_center) / span
            return -1.0 if y < -1.0 else (1.0 if y > 1.0 else y)
        if output == "age":
            T = self.age_time
            if T > 0.0:
                y = (t - v.t_on) / T
                return 1.0 if y >= 1.0 else y
            return 1.0
        y = hash_unit(voice_seed(self.seed, voice), v.count)
        return y * 2.0 - 1.0 if self.bipolar else y


# ------------------------------------------------------------------------------
# Envelope (AHDSR): the first of the native set (zynthian-stuff research/2026-12-20-per-note-
# modulation-and-clip-lanes-design.md §2.4). Closed form per stage: value(t) for any t from the
# voice's last event (a trigger or a release), no stepping, so the tick may read ahead and zynmod's
# C (zynmod_zm.c) computes the same values per sample.
# ------------------------------------------------------------------------------

ENV_MODES = ("AHDSR", "AD", "AR")       # AD: one-shot (attack, hold, decay to 0; the release ignored)
ENV_MODE_LABELS = ("AHDSR", "AD one-shot", "AR")    # AR: sustain at the peak (no decay)
ENV_AHDSR, ENV_AD, ENV_AR = range(3)
ENV_RETRIGGERS = ("from current", "reset", "legato")
ENV_FROM_CURRENT, ENV_RESET, ENV_LEGATO = range(3)
ENV_CURVE_K = 6.0                       # a curve of 1: (1 - e^-6x) / (1 - e^-6)

# The time controllers' values (seconds): 0 (instant: one sample) and 1 ms ... 30 s in steps a
# controller's list can step through (zynthian's log mapping is too coarse for ms at 30 s)
ENV_TIMES = (0.0, 0.001, 0.002, 0.003, 0.005, 0.007, 0.01, 0.015, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08,
             0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0,
             4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 15.0, 20.0, 25.0, 30.0)


def env_time_label(seconds):
    if seconds <= 0.0:
        return "0"
    if seconds < 1.0:
        ms = seconds * 1000.0
        return f"{ms:.0f} ms"
    return f"{seconds:g} s"


ENV_TIME_LABELS = tuple(env_time_label(t) for t in ENV_TIMES)


def env_shape(x, c):
    """A stage's shape at x in [0, 1]: 0..1. c (-1..1): 0 linear; > 0 starts fast (an RC charge,
    "exponential"), < 0 starts slow (mirrored). The order of operations is zynmod_zm.c's."""
    if c == 0.0:
        return x
    if c > 0.0:
        k = ENV_CURVE_K * c
        return (1.0 - math.exp(-k * x)) / (1.0 - math.exp(-k))
    k = -ENV_CURVE_K * c
    return 1.0 - (1.0 - math.exp(-k * (1.0 - x))) / (1.0 - math.exp(-k))


class EnvVoice:
    """An envelope voice: triggered at t_on from level_on (the attack's start), released at t_rel
    from level_rel; the note and velocity of its trigger"""

    __slots__ = ("started", "released", "t_on", "level_on", "t_rel", "level_rel", "note", "velocity")

    def __init__(self):
        self.started = False
        self.released = False
        self.t_on = self.level_on = 0.0
        self.t_rel = self.level_rel = 0.0
        self.note = 60
        self.velocity = 127


class EnvModel(Modulator):
    """An AHDSR envelope per voice, gated by its notes (the voice allocator: mono, last-note
    priority, or the MPE expander's voices). Times in seconds (attack, hold, decay, release: 0 is
    instant), sustain 0..1 of the peak; per-segment curves (attack, decay, release: -1..1, 0
    linear). The release starts at the current level and lasts its time (fixed time, not rate).
    Peak = 1 - v + v * velocity / 127 (v: velocity amount). Key tracking: every time scaled by
    2^(-k * (note - key_center) / 12) (k = 1: an octave up halves them). Modes: AHDSR, AD one-shot
    (attack, hold, decay to 0; the note off ignored), AR (the peak held until the note off).
    Retrigger: from current (a new note's attack starts at the current level: no click), reset
    (from 0), legato (a note while the gate is open doesn't restart). Unipolar 0..1 (bipolar:
    -1..1). Zero before the first note."""

    kind = "envelope"

    def __init__(self, allocator=None):
        self.mode = ENV_AHDSR
        self.attack = 0.01
        self.hold = 0.0
        self.decay = 0.3
        self.sustain = 0.7
        self.release = 0.5
        self.attack_curve = 0.0
        self.decay_curve = 0.5
        self.release_curve = 0.5
        self.vel_amount = 0.5
        self.key_track = 0.0
        self.key_center = 60
        self.retrigger = ENV_FROM_CURRENT
        self.bipolar = False
        super().__init__(allocator)

    def new_voice(self):
        return EnvVoice()

    @property
    def notes_wanted(self):
        return True

    def is_bipolar(self, output="out"):
        return self.bipolar

    def _scale(self, v):
        """The voice's time scale (key tracking)"""
        return 2.0 ** (-self.key_track * (v.note - self.key_center) / 12.0)

    def _peak(self, v):
        va = self.vel_amount
        return 1.0 - va + va * v.velocity / 127.0

    def level(self, t, voice=0):
        """The unipolar level 0..1 at t (C: env_level)"""
        v = self.voices[voice]
        if not v.started:
            return 0.0
        kt = self._scale(v)
        peak = self._peak(v)
        if v.released:
            r = self.release * kt
            x = t - v.t_rel
            if x < 0.0:
                x = 0.0
            if r > 0.0 and x < r:
                return v.level_rel - v.level_rel * env_shape(x / r, self.release_curve)
            return 0.0
        a = self.attack * kt
        x = t - v.t_on
        if x < 0.0:
            x = 0.0
        if a > 0.0 and x < a:
            return v.level_on + (peak - v.level_on) * env_shape(x / a, self.attack_curve)
        x = x - a
        h = self.hold * kt
        if x < h:
            return peak
        if self.mode == ENV_AR:
            return peak
        x = x - h
        target = 0.0 if self.mode == ENV_AD else self.sustain * peak
        d = self.decay * kt
        if d > 0.0 and x < d:
            return peak + (target - peak) * env_shape(x / d, self.decay_curve)
        return target

    def busy(self, t, voice=0):
        """True while the voice's envelope moves or sustains (not idle at t): a released voice's
        expression goes on until it is idle (the MPE expander's tail)"""
        v = self.voices[voice]
        if not v.started:
            return False
        kt = self._scale(v)
        if v.released:
            x = t - v.t_rel
            return x < self.release * kt
        if self.mode != ENV_AD:
            return True
        x = t - v.t_on
        return x < self.attack * kt + self.hold * kt + self.decay * kt

    def value(self, output, t, voice=0):
        y = self.level(t, voice)
        return y * 2.0 - 1.0 if self.bipolar else y

    def _trigger(self, v, voice, ev, t):
        level = self.level(t, voice) if self.retrigger != ENV_RESET else 0.0
        v.started = True
        v.released = False
        v.t_on = t
        v.level_on = level
        v.note = ev.note
        v.velocity = ev.velocity

    def voice_event(self, ev, t):
        if not 0 <= ev.voice < len(self.voices):
            return
        v = self.voices[ev.voice]
        if ev.kind == "on":
            # legato: no restart while the gate is open (a legato steal follows its "off": it starts)
            if self.retrigger == ENV_LEGATO and ev.legato and v.started and not v.released:
                return
            self._trigger(v, ev.voice, ev, t)
        elif ev.kind == "off":
            if v.started and not v.released and self.mode != ENV_AD:
                v.level_rel = self.level(t, ev.voice)
                v.t_rel = t
                v.released = True


# ------------------------------------------------------------------------------
# Slew (lag): the native set's smoothing block (design §2.5). Its input is a controller ("input",
# -1..1) that any source drives through a binding (a cascade in the renderer); the output moves to
# the input at the rise / fall time, linear (a change of 1 takes the time) or exponential (the time
# constant). Closed form from the last input change, as the CC's smoothing.
# ------------------------------------------------------------------------------

SLEW_MODES = ("linear", "exponential")
SLEW_LINEAR, SLEW_EXP = range(2)


def slew_value(x, y0, t0, rise, fall, mode, t):
    """The slewed value at t moving from y0 (at t0) to x (zynmod_zm.c slew_value)"""
    d = x - y0
    if d == 0.0:
        return x
    T = rise if d > 0.0 else fall
    if not T > 0.0:
        return x
    if mode == SLEW_LINEAR:
        step = (t - t0) / T
        if d > 0.0:
            y = y0 + step
            return y if y < x else x
        y = y0 - step
        return y if y > x else x
    return x + (y0 - x) * math.exp(-(t - t0) / T)


class SlewVoice:
    """A slew voice: its input (x), the value y0 when it came, at t0 (have: an input came)"""

    __slots__ = ("have", "x", "y0", "t0")

    def __init__(self):
        self.have = False
        self.x = self.y0 = self.t0 = 0.0


class SlewModel(Modulator):
    """A slew limiter / lag: set_input(x, t) per voice (x clamped to -1..1; a new input continues
    from the current value, the first one is taken at once), value(t) the output: bipolar -1..1,
    or unipolar (clamped to 0..1). rise, fall: seconds (0: at once); mode linear or exponential.
    Per voice when its input is per voice (a poly source of the MPE expander)."""

    kind = "slew"

    def __init__(self, allocator=None):
        self.rise = 0.1
        self.fall = 0.1
        self.mode = SLEW_EXP
        self.bipolar = True
        self.input = 0.0
        super().__init__(allocator)

    def new_voice(self):
        return SlewVoice()

    def is_bipolar(self, output="out"):
        return self.bipolar

    def _raw(self, v, t):
        return slew_value(v.x, v.y0, v.t0, max(0.0, self.rise), max(0.0, self.fall), self.mode, t)

    def set_input(self, x, t, voice=0):
        x = -1.0 if x < -1.0 else (1.0 if x > 1.0 else float(x))
        if voice == 0:
            self.input = x
        v = self.voices[voice]
        if not v.have:
            v.have = True
            v.x = v.y0 = x
            v.t0 = t
            return
        if x != v.x:
            v.y0 = self._raw(v, t)
            v.t0 = t
            v.x = x

    def value(self, output, t, voice=0):
        v = self.voices[voice]
        if not v.have:
            self.set_input(self.input, t, voice)
        y = self._raw(v, t)
        if not self.bipolar:
            y = 0.0 if y < 0.0 else (1.0 if y > 1.0 else y)
        return y


# ---- Clip lanes (zynlibs/zynlanes.h, docs/zynmod.md "Clip lanes") ----

LANES = 4
LANE_OUTPUTS = ("lane1", "lane2", "lane3", "lane4")
LANE_VALUE_MAX = 65535.0
LANE_CURVE_K = 6.0
LANE_SHAPE_STEP, LANE_SHAPE_LINEAR, LANE_SHAPE_CURVE = 0, 1, 2


def lane_segment(a, b, pos):
    """A segment's value 0..1 from breakpoint a to b ([pos, value, shape, curve]) at pos: zynseq notelanes.py
    note_lane_segment, as zynmod_zm.c lane_segment computes it"""
    va, vb = a[1] / LANE_VALUE_MAX, b[1] / LANE_VALUE_MAX
    span = b[0] - a[0]
    if a[2] == LANE_SHAPE_STEP or span <= 0.0:
        return vb if pos >= b[0] else va
    x = (pos - a[0]) / span
    x = 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)
    if a[2] == LANE_SHAPE_CURVE and a[3] != 0:
        c = a[3] / 127.0
        k = LANE_CURVE_K * abs(c)
        den = 1.0 - math.exp(-k)
        if c > 0.0:
            x = (1.0 - math.exp(-k * x)) / den
        else:
            x = 1.0 - (1.0 - math.exp(-k * (1.0 - x))) / den
    return va + (vb - va) * x


def lane_value(points, steps, duration, stretch, rest):
    """A lane's value 0..1 at steps from the note's start (zm_lane_value): rest without breakpoints"""
    if not points:
        return rest
    pos = steps
    if stretch:
        pos = steps / duration if duration > 0.0 else 0.0
    if pos <= points[0][0]:
        return points[0][1] / LANE_VALUE_MAX
    if pos >= points[-1][0]:
        return points[-1][1] / LANE_VALUE_MAX
    i = 1
    while i < len(points) and points[i][0] <= pos:
        i += 1
    return lane_segment(points[i - 1], points[i], pos)


class LaneVoice:
    """A voice's note curves (zm_lane_voice): its record (None: the rest values) and the beat of its note-on"""

    __slots__ = ("record", "beat_on")

    def __init__(self):
        self.record = None
        self.beat_on = 0.0


class LanesModel(Modulator):
    """Clip lanes: the step sequencer's per-note curves (zynseq note lanes) as sources "lane1".."lane4". zynseq
    writes a record per note-on it plays (the curves, the pattern's steps per beat and lane definitions); the
    renderer matches it to the note-on at its frame (lanes_match) and evaluates the curves by the transport's
    beats since that note-on: steps = (beat - beat_on) x steps per beat (exact under tempo changes; a relocation of
    the beat clock, e.g. the transport starting after the note-on, moves beat_on along: relocate), the value
    held after the last breakpoint, through the release, until the voice's next note. Mono the newest note's
    (its record, or the rest values for a note without one), per voice in an MPE expander (each voice its own
    note's). A lane without breakpoints and a note without a record give the lane's rest value; the polarity
    (bipolar: -1..1) and the rest values are the newest record's (the pattern's lane definitions).

    Only the renderer sees zynseq's records: without it (Python's fallback) the outputs are the rest values.
    The model is the parity reference of zynmod_zm.c (records are dicts: LaneRecord.to_dict())."""

    kind = "lanes"
    outputs = LANE_OUTPUTS

    def __init__(self, allocator=None):
        self.bip = 0                    # a bit per lane (the newest record's)
        self.rest = [0.0] * LANES       # 0..1
        super().__init__(allocator)

    def new_voice(self):
        return LaneVoice()

    @property
    def notes_wanted(self):
        return False    # (its notes come with records from the renderer)

    def is_bipolar(self, output="lane1"):
        i = LANE_OUTPUTS.index(output) if output in LANE_OUTPUTS else 0
        return bool((self.bip >> i) & 1)

    def start(self, voice, record, beat):
        """A note-on of voice at beat with its record (None: unmatched, the rest values)"""
        v = self.voices[voice]
        v.record = record
        if record is None:
            return
        v.beat_on = beat
        self.bip = int(record["bipolar"]) & 0xF
        self.rest = [r / LANE_VALUE_MAX for r in record["rest"]]

    def relocate(self, delta):
        """The renderer's beat clock jumped by delta (the transport started, a locate): the notes sounding keep
        their place in their curves"""
        for v in self.voices:
            v.beat_on += delta

    def value_at(self, output, beat, voice=0):
        """The output's value at a transport beat"""
        lane = LANE_OUTPUTS.index(output)
        v = self.voices[voice]
        r = v.record
        steps = (beat - v.beat_on) * r["steps_per_beat"] if r is not None else 0.0
        if steps < 0.0:
            steps = 0.0
        x = self.rest[lane]
        if r is not None:
            x = lane_value(r["lanes"][lane], steps, r["duration"], (r["stretch"] >> lane) & 1, self.rest[lane])
        return 2.0 * x - 1.0 if (self.bip >> lane) & 1 else x

    def value(self, output, t, voice=0):
        """(Python without the renderer: no records, the rest values)"""
        lane = LANE_OUTPUTS.index(output) if output in LANE_OUTPUTS else 0
        x = self.rest[lane]
        return 2.0 * x - 1.0 if (self.bip >> lane) & 1 else x


def lanes_match(records, note_ons, chan=0, period=0):
    """The renderer's matching (zynmod.c lanes_match) of a chunk's note-ons to the live records. records: dicts
    ("frame", "channel", "note", "id", "kind": 0 a note-on, 1 a note-off: never matched here); note_ons: [(frame, channel, note)] (absolute frames, in event order);
    chan: the modulator's channel 1..16 (records of that channel pair with any note-on it sees), 0 any (a
    record pairs with note-ons of its own channel); period: the last cycle's frames (a note-on that late still
    pairs). Returns ([record index or None per note-on], {"matched", "late", "unmatched", "mismatches"}).

    The note-ons at one frame pair with the records at that frame by note order (a transposition keeps the
    order); with more or fewer records than note-ons, by note number (a mismatch: a chord or arpeggiator tool, a
    keyboard note at the same frame)."""
    taken = set()
    out = []
    stats = {"matched": 0, "late": 0, "unmatched": 0, "mismatches": 0}
    for e, (frame, ch, note) in enumerate(note_ons):
        group = [(n, g) for g, (f, c, n) in enumerate(note_ons) if f == frame and (chan or c == ch)]
        rank = sum(1 for n, g in group if n < note or (n == note and g < e))
        rc = chan - 1 if chan else ch
        pick = None
        for late in (False, True):
            if late and not period:
                break
            target = (frame - period if late else frame) & 0xFFFFFFFF
            cands = sorted((i for i, r in enumerate(records)
                            if r.get("kind", 0) == 0 and r["frame"] == target and r["channel"] == rc),
                           key=lambda i: (records[i]["note"], records[i]["id"]))
            if not cands:
                continue
            if len(cands) == len(group):
                pick = cands[rank]
            else:
                stats["mismatches"] += 1
                pick = next((i for i in cands if records[i]["note"] == note and i not in taken), None)
            if pick is None:
                continue
            taken.add(pick)
            stats["matched"] += 1
            if late:
                stats["late"] += 1
            break
        if pick is None:
            stats["unmatched"] += 1
        out.append(pick)
    return out, stats
