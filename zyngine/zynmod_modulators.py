# ******************************************************************************
# ZYNTHIAN PROJECT: the ZM modulators' maths (zynmod_modulators)
#
# The built-in modulators of the ZM engine (zynthian_engine_zynmod_modulators,
# docs/modulation.md "ZM modulators"): LFO, Random / S&H, MIDI CC, MIDI note. Plain
# Python, no zynthian imports: the state a native renderer (zynmod, docs/zynmod.md "M2b")
# mirrors in C, the same maths, the same hash.
#
# Voice-capable (design §4.3): a modulator's parameters are shared, its state lives per
# voice instance (an LFO's phase, the S&H's position, a note's gate, velocity, pitch,
# aftertouch). Note events reach the voices through a voice allocator (note on/off =>
# voice index; voice count; priority). M2 has one voice: the mono last-note allocator.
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

class VoiceEvent:
    """What a voice allocator tells the voices: kind "on" (a voice takes a note: legato when
    its gate was open already), "off" (a voice's gate closes)"""

    __slots__ = ("kind", "voice", "note", "velocity", "legato")

    def __init__(self, kind, voice, note=None, velocity=None, legato=False):
        self.kind = kind
        self.voice = voice
        self.note = note
        self.velocity = velocity
        self.legato = legato

    def __repr__(self):
        return f"VoiceEvent({self.kind}, v{self.voice}, note={self.note}, vel={self.velocity}, legato={self.legato})"

    def __eq__(self, other):
        return isinstance(other, VoiceEvent) and (self.kind, self.voice, self.note, self.velocity, self.legato) == \
            (other.kind, other.voice, other.note, other.velocity, other.legato)


class VoiceAllocator:
    """The interface: notes in, voice events out. voice_count voices (0..n-1); priority the rule
    choosing the sounding note(s). Subclasses: MonoAllocator (one voice); later a polyphonic one
    (design §4.2: an MPE channel per voice)."""

    voice_count = 1
    priority = "last"

    def note_on(self, note, velocity):
        """[VoiceEvent]"""
        raise NotImplementedError

    def note_off(self, note):
        """[VoiceEvent]"""
        raise NotImplementedError

    def all_off(self):
        """[VoiceEvent]: every voice's gate closed, the held notes forgotten"""
        raise NotImplementedError

    def voice_of(self, note):
        """The voice playing note now, None"""
        raise NotImplementedError


class MonoAllocator(VoiceAllocator):
    """One voice, last-note priority: the newest held note sounds. A note while another is held
    is legato (the gate stays open); releasing the sounding note returns to the newest note still
    held (legato), the last release closes the gate."""

    voice_count = 1
    priority = "last"

    def __init__(self):
        self.held = []          # [(note, velocity)], oldest first

    def note_on(self, note, velocity):
        legato = bool(self.held)
        self.held = [h for h in self.held if h[0] != note]
        self.held.append((note, velocity))
        return [VoiceEvent("on", 0, note, velocity, legato)]

    def note_off(self, note):
        if not self.held:
            return []
        sounding = self.held[-1][0]
        before = len(self.held)
        self.held = [h for h in self.held if h[0] != note]
        if len(self.held) == before or note != sounding:
            return []
        if self.held:
            note, velocity = self.held[-1]
            return [VoiceEvent("on", 0, note, velocity, True)]
        return [VoiceEvent("off", 0)]

    def all_off(self):
        was = bool(self.held)
        self.held = []
        return [VoiceEvent("off", 0)] if was else []

    def voice_of(self, note):
        return 0 if self.held and self.held[-1][0] == note else None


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

    def note_on(self, note, velocity, t):
        for ev in self.allocator.note_on(note, velocity):
            self.voice_event(ev, t)

    def note_off(self, note, t):
        for ev in self.allocator.note_off(note):
            self.voice_event(ev, t)

    def all_off(self, t):
        for ev in self.allocator.all_off():
            self.voice_event(ev, t)

    def pressure(self, value, t, note=None):
        """Aftertouch 0..127: channel pressure (note None) or a note's (poly)"""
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


class CCModel(Modulator):
    """A MIDI CC as a source (0..1): its number, channel (None: any), device (a MIDI input's uid,
    None: any). The value is the CC's last (None until one comes); shared by the voices (a CC is
    the channel's)."""

    kind = "cc"

    def __init__(self, allocator=None):
        self.cc = 1
        self.chan = None
        self.device = None
        self.last = None
        super().__init__(allocator)

    def is_bipolar(self, output="out"):
        return False

    def matches(self, chan, cc, device_uid=None):
        """device_uid: the event's (a callable giving it, asked only when needed)"""
        if cc != self.cc or (self.chan is not None and chan != self.chan):
            return False
        if self.device is not None:
            uid = device_uid() if callable(device_uid) else device_uid
            if uid != self.device:
                return False
        return True

    def control(self, val):
        self.last = max(0, min(127, int(val))) / 127.0

    def value(self, output, t, voice=0):
        return self.last


class NoteVoice:
    """A note voice's state: the gate (open while a note is held), the note's velocity and pitch
    (held after the gate closes), aftertouch"""

    __slots__ = ("gate", "note", "velocity", "pressure")

    def __init__(self):
        self.gate = False
        self.note = None
        self.velocity = 0
        self.pressure = 0


NOTE_OUTPUTS = ("gate", "velocity", "pitch", "aftertouch")


class NoteModel(Modulator):
    """MIDI notes as sources, through the voice allocator: gate (0/1), velocity (0..1), pitch
    (0..1 across pitch_low..pitch_high, clamped), aftertouch (0..1: channel pressure, or the
    sounding note's poly pressure). Legato keeps the gate open; velocity and pitch hold after the
    gate closes (None until the first note)."""

    kind = "note"
    outputs = NOTE_OUTPUTS

    def __init__(self, allocator=None):
        self.pitch_low = 0
        self.pitch_high = 127
        super().__init__(allocator)

    def new_voice(self):
        return NoteVoice()

    @property
    def notes_wanted(self):
        return True

    def is_bipolar(self, output="out"):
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
        elif ev.kind == "off":
            v.gate = False

    def pressure(self, value, t, note=None):
        value = max(0, min(127, int(value)))
        if note is None:
            for v in self.voices:
                v.pressure = value
            return
        voice = self.allocator.voice_of(note)
        if voice is not None and 0 <= voice < len(self.voices):
            self.voices[voice].pressure = value

    def pitch_value(self, note):
        lo, hi = self.pitch_low, self.pitch_high
        if hi == lo:
            return 1.0 if note >= hi else 0.0
        return max(0.0, min(1.0, (note - lo) / (hi - lo)))

    def value(self, output, t, voice=0):
        v = self.voices[voice]
        if output == "gate":
            return 1.0 if v.gate else 0.0
        if output == "aftertouch":
            return v.pressure / 127.0
        if output == "velocity":
            return None if v.note is None else v.velocity / 127.0
        if output == "pitch":
            return None if v.note is None else self.pitch_value(v.note)
        raise ValueError(f"Unknown output '{output}'")
