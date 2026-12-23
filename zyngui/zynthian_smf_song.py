# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# A Standard MIDI File as a zynseq song: one sequence, a track per MIDI track
# (and channel), one long pattern per track, the tempo and time signature map in
# the sequence's timebase. UI-independent (used by the Qt arranger, usable by Tk).
#
# Copyright (C) 2026 Hannes Janetzek
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************
"""MIDI file -> zynseq song.

Three steps, each usable alone:

* ``read_smf(path)`` parses the file (format 0 and 1, pure Python: zynsmf has no access to the
  meta events' data, i.e. time signatures and track names) into an ``SmfSong``.
* ``plan_song(song)`` converts it to zynseq's units (``SongPlan``): 1920 clocks per quarter note,
  bars of whole quarter notes, steps of a pattern with a fractional offset per note.
* ``write_song(libseq, plan)`` creates the song in libzynseq: a new scene with one phrase, the song
  in one sequence of it (see docs/qt-arranger.md for why a scene of its own).

``import_smf(libseq, path)`` does all three.
"""

import logging
import math
import os
import struct
from dataclasses import dataclass, field

PPQN = 1920                          # zynseq clocks per beat (quarter note), PPQN_INTERNAL
MAX_STEPS_PATTERN = 256 * 12 * 96    # zynseq's maximum steps in a pattern
STEPS_PER_BEAT = (24, 12, 8, 6, 4, 3, 2, 1)   # what Pattern::setStepsPerBeat accepts, finest first
SONG_GROUP = 40                      # a play group of its own: starting a song stops no launcher sequence
SONG_PHRASE = 0                      # the song's phrase in its scene
SEQ_MODE_SONG = 2                    # MODE_START_SYNC | MODE_END_IMMEDIATE
FOLLOW_ACTION_NONE = 0
TIMEBASE_TYPE_TEMPO = 1
TIMEBASE_TYPE_TIMESIG = 2
DEFAULT_TEMPO = 120.0
MIN_TEMPO, MAX_TEMPO = 10.0, 499.0  # what libzynseq's setTempo() accepts
MAX_BPB = 32                        # the timebase's clock within a bar is 16 bit (34 beats at most)


class SmfError(Exception):
    pass


@dataclass
class SmfNote:
    tick: int            # start, in file ticks
    length: int          # in file ticks (at least 1)
    note: int
    velocity: int


@dataclass
class SmfTrack:
    name: str
    channel: int                                     # 0..15
    notes: list = field(default_factory=list)        # [SmfNote] by start
    controls: list = field(default_factory=list)     # [(tick, cc, value)]
    program: int = None                              # the first program change, if any (not imported)


@dataclass
class SmfSong:
    name: str
    ppq: int
    tracks: list                                     # [SmfTrack] with notes, in file order
    tempos: list                                     # [(tick, bpm)], sorted
    timesigs: list                                   # [(tick, numerator, denominator)], sorted
    end_tick: int                                    # the last note's end or end of track


# -- reading ---------------------------------------------------------------------------------------

def _vlq(data, pos):
    value = 0
    while True:
        if pos >= len(data):
            raise SmfError("truncated variable length value")
        b = data[pos]
        pos += 1
        value = (value << 7) | (b & 0x7f)
        if not b & 0x80:
            return value, pos


def _read_track(data):
    """The events of one MTrk chunk: [(tick, kind, payload)], kind "midi" (status, d1, d2) or "meta"
    (type, bytes)"""
    events = []
    pos = tick = 0
    status = None
    while pos < len(data):
        delta, pos = _vlq(data, pos)
        tick += delta
        b = data[pos]
        if b == 0xff:
            mtype = data[pos + 1]
            length, pos = _vlq(data, pos + 2)
            events.append((tick, "meta", (mtype, bytes(data[pos:pos + length]))))
            pos += length
            if mtype == 0x2f:
                break
            continue
        if b in (0xf0, 0xf7):
            length, pos = _vlq(data, pos + 1)
            pos += length
            status = None
            continue
        if b & 0x80:
            status = b
            pos += 1
        elif status is None:
            raise SmfError("data byte without status")
        n = 1 if status & 0xf0 in (0xc0, 0xd0) else 2
        d = data[pos:pos + n]
        if len(d) < n:
            raise SmfError("truncated MIDI event")
        pos += n
        events.append((tick, "midi", (status, d[0], d[1] if n == 2 else 0)))
    return events


def read_smf(path):
    """The file at path as an SmfSong; SmfError if it isn't a (supported) MIDI file"""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"MThd":
        raise SmfError("not a MIDI file")
    hlen = struct.unpack(">I", data[4:8])[0]
    fmt, ntrks, division = struct.unpack(">HHH", data[8:14])
    if division & 0x8000:
        raise SmfError("SMPTE time division is not supported")
    if fmt > 1:
        raise SmfError(f"MIDI file format {fmt} is not supported")
    pos = 8 + hlen
    chunks = []
    while pos + 8 <= len(data) and len(chunks) < ntrks:
        cid, clen = data[pos:pos + 4], struct.unpack(">I", data[pos + 4:pos + 8])[0]
        if cid == b"MTrk":
            chunks.append(data[pos + 8:pos + 8 + clen])
        pos += 8 + clen

    tempos, timesigs, tracks = [], [], []
    end_tick = 0
    for mtrk, chunk in enumerate(chunks):
        events = _read_track(chunk)
        name = None
        by_chan = {}          # channel -> SmfTrack
        open_notes = {}       # (channel, note) -> [(tick, velocity)], oldest first (a key may sound twice)

        def track_for(chan):
            if chan not in by_chan:
                by_chan[chan] = SmfTrack(name=None, channel=chan)
            return by_chan[chan]

        def close(chan, note, tick):
            # the key's oldest sounding note ends (FIFO: the note-ids design Q4)
            ons = open_notes.get((chan, note))
            if ons:
                on = ons.pop(0)
                if not ons:
                    del open_notes[(chan, note)]
                track_for(chan).notes.append(SmfNote(on[0], max(1, tick - on[0]), note, on[1]))

        last = 0
        for tick, kind, payload in events:
            last = tick
            if kind == "meta":
                mtype, mdata = payload
                if mtype == 0x51 and len(mdata) == 3:
                    us = (mdata[0] << 16) | (mdata[1] << 8) | mdata[2]
                    if us:
                        tempos.append((tick, 60000000.0 / us))
                elif mtype == 0x58 and len(mdata) >= 2:
                    timesigs.append((tick, mdata[0], 1 << mdata[1]))
                elif mtype == 0x03 and name is None:
                    name = mdata.decode("latin-1").strip()
                continue
            status, d1, d2 = payload
            code, chan = status & 0xf0, status & 0x0f
            if code == 0x90 and d2:
                # a note on while the key sounds: a second note (both kept, the pattern holds both)
                open_notes.setdefault((chan, d1), []).append((tick, d2))
            elif code in (0x80, 0x90):
                close(chan, d1, tick)
            elif code == 0xb0:
                track_for(chan).controls.append((tick, d1, d2))
            elif code == 0xc0:
                t = track_for(chan)
                if t.program is None:
                    t.program = d1
        for chan, note in list(open_notes):
            while (chan, note) in open_notes:
                close(chan, note, last)
        end_tick = max(end_tick, last)
        for chan in sorted(by_chan):
            t = by_chan[chan]
            if not t.notes:
                continue
            t.notes.sort(key=lambda n: (n.tick, n.note))
            if name:
                t.name = name if len(by_chan) == 1 else f"{name} {chan + 1}"
            else:
                t.name = f"Track {mtrk + 1}" if fmt == 1 and len(by_chan) == 1 else f"Channel {chan + 1}"
            tracks.append(t)
            end_tick = max(end_tick, max(n.tick + n.length for n in t.notes))
    tempos.sort(key=lambda e: e[0])
    timesigs.sort(key=lambda e: e[0])
    song_name = os.path.splitext(os.path.basename(path))[0]
    return SmfSong(song_name, division, tracks, tempos, timesigs, end_tick)


# -- converting ------------------------------------------------------------------------------------

@dataclass
class PlanTrack:
    name: str
    channel: int
    notes: list          # [(step, note, velocity, duration in steps, offset in steps 0..1)]
    controls: list       # [(step, cc, value, offset)]


@dataclass
class SongPlan:
    name: str
    beats: int                 # pattern (and song) length in beats, whole bars
    steps_per_beat: int
    bars: list                 # [(first bar (1-based), start clock, beats per bar)]: the bar grid
    tempos: list               # [(bar, clock in bar, bpm)]
    timesigs: list             # [(bar, beats per bar)]
    tracks: list               # [PlanTrack]
    info: list = field(default_factory=list)   # what wasn't imported exactly, for the log / the user

    @property
    def length(self):
        """Song length in clocks"""
        return self.beats * PPQN


def bar_grid(bars, clock):
    """(bar, clock in bar) of an absolute clock on a bar grid [(first bar, start clock, bpb)]"""
    first, start, bpb = bars[0]
    for seg in bars:
        if seg[1] > clock:
            break
        first, start, bpb = seg
    blen = bpb * PPQN
    n = (clock - start) // blen
    return first + n, clock - start - n * blen


def plan_song(song, steps_per_beat=None):
    """song (SmfSong) in zynseq's units as a SongPlan"""
    info = []
    scale = PPQN / song.ppq

    def clk(tick):
        return int(round(tick * scale))

    # Bar grid. zynseq's bars are whole beats (quarter notes): 6/8 is 3 beats, 3/8 is rounded.
    sigs = [(0, 4, 4)] if not song.timesigs or song.timesigs[0][0] > 0 else []
    sigs += song.timesigs
    bars = []            # [(first bar, start clock, bpb)]
    timesigs = []
    bar, bar_start, bpb = 1, 0, None
    for tick, num, den in sigs:
        quarters = num * 4 / den
        new_bpb = min(MAX_BPB, max(1, int(round(quarters))))
        if new_bpb != quarters:
            info.append(f"time signature {num}/{den} at tick {tick} played as {new_bpb}/4")
        c = clk(tick)
        if bpb is not None:
            blen = bpb * PPQN
            n = (c - bar_start) // blen
            bar += n
            bar_start += n * blen
            if c > bar_start:
                info.append(f"time signature {num}/{den} at tick {tick} moved to the next bar")
                bar += 1
                bar_start += blen
        if new_bpb == bpb:
            continue
        bpb = new_bpb
        if bars and bars[-1][1] == bar_start:
            bars[-1] = (bar, bar_start, bpb)
            timesigs[-1] = (bar, bpb)
        else:
            bars.append((bar, bar_start, bpb))
            timesigs.append((bar, bpb))

    # Tempo map (the file's default is 120 BPM)
    tempos = []
    events = song.tempos if song.tempos and song.tempos[0][0] == 0 else [(0, DEFAULT_TEMPO)] + song.tempos
    last_bpm = None
    for tick, bpm in events:
        bpm = round(min(MAX_TEMPO, max(MIN_TEMPO, bpm)), 2)   # the timebase keeps BPM x 100
        if bpm == last_bpm:
            continue
        b, c = bar_grid(bars, clk(tick))
        if tempos and tempos[-1][:2] == (b, c):
            tempos[-1] = (b, c, bpm)
        else:
            tempos.append((b, c, bpm))
        last_bpm = bpm

    # Length: whole bars up to the end of the last note
    end = clk(song.end_tick)
    b, c = bar_grid(bars, max(0, end - 1))
    seg = [s for s in bars if s[0] <= b][-1]
    end_clock = seg[1] + (b - seg[0] + 1) * seg[2] * PPQN
    beats = max(1, end_clock // PPQN)

    if steps_per_beat is None:
        steps_per_beat = next((s for s in STEPS_PER_BEAT if beats * s <= MAX_STEPS_PATTERN), 1)
    if beats * steps_per_beat > MAX_STEPS_PATTERN:
        raise SmfError(f"song too long: {beats} beats")
    cps = PPQN // steps_per_beat     # clocks per step

    tracks = []
    for t in song.tracks:
        notes = []
        merged = clipped = 0
        by_pitch = {}
        for n in t.notes:
            by_pitch.setdefault(n.note, []).append(n)
        for pitch, pnotes in by_pitch.items():
            for i, n in enumerate(pnotes):
                on = clk(n.tick)
                dur = max(1, clk(n.tick + n.length) - on)
                step, rem = divmod(on, cps)
                max_steps = math.inf
                if i + 1 < len(pnotes):
                    nxt = clk(pnotes[i + 1].tick)
                    nstep = nxt // cps
                    if nstep == step:
                        merged += 1      # the same pitch twice in one step: zynseq keeps one
                        continue
                    # Its note off mustn't cut the next note of this pitch, and Pattern::addEvent drops
                    # a note whose step + duration reaches into the step of the next one
                    dur = min(dur, nxt - on)
                    max_steps = nstep - step
                # Half a clock more: libzynseq truncates offset and duration x clocks per step to
                # whole clocks
                steps = (dur + 0.5) / cps
                if steps > max_steps:
                    clipped += dur / cps > max_steps     # not just by the half clock
                    steps = max_steps
                notes.append((step, pitch, n.velocity, steps, (rem + 0.5) / cps))
        notes.sort(key=lambda e: (e[0], e[1]))
        controls = {}
        for tick, cc, value in t.controls:
            if cc in (0, 32) or cc >= 120:
                continue
            on = clk(tick)
            step, rem = divmod(on, cps)
            controls[(step, cc)] = (step, cc, value, (rem + 0.5) / cps)
        if merged:
            info.append(f"{t.name}: {merged} notes repeated within a step merged")
        if clipped:
            info.append(f"{t.name}: {clipped} notes shortened before a repeat of their pitch")
        if t.program is not None:
            info.append(f"{t.name}: program change {t.program} not imported")
        tracks.append(PlanTrack(t.name, t.channel, notes, sorted(controls.values())))
    if not tracks:
        raise SmfError("no notes in the file")
    return SongPlan(song.name, beats, steps_per_beat, bars, tempos, timesigs, tracks, info)


# -- writing ---------------------------------------------------------------------------------------

@dataclass
class SongRef:
    scene: int
    phrase: int
    sequence: int


def write_song(libseq, plan, scene=None):
    """Create plan as a song in libzynseq: a new scene (or scene, if given) with one phrase, the song
    in the sequence of its first track's channel. Returns its SongRef. Leaves the selected pattern
    as it was."""
    if scene is None:
        scene = libseq.getNumScenes()
    libseq.insertPhrase(scene, SONG_PHRASE)       # creates the scene: one phrase, 32 sequences
    seq = plan.tracks[0].channel
    phrase = SONG_PHRASE
    prev_pattern = libseq.getPatternIndex()
    libseq.clearSequence(scene, phrase, seq)       # one track, no pattern
    try:
        for i, t in enumerate(plan.tracks):
            if i:
                libseq.addTrackToSequence(scene, phrase, seq, i - 1)
            libseq.setChannel(scene, phrase, seq, i, t.channel)
            pattern = libseq.createPattern()
            libseq.selectPattern(pattern)
            libseq.setStepsPerBeat(plan.steps_per_beat)
            libseq.setBeatsInPattern(pattern, plan.beats)
            for step, note, velocity, duration, offset in t.notes:
                # (overlapping notes of a key: both, also on one step)
                libseq.addNoteKeep(step, note, velocity, duration, offset)
            for step, cc, value, offset in t.controls:
                libseq.addControl(step, cc, value, value, 1.0, offset)
            libseq.addPattern(scene, phrase, seq, i, 0, pattern, True)
    finally:
        libseq.selectPattern(prev_pattern)
    for bar, bpb in plan.timesigs:
        libseq.addTimeSigEvent(scene, phrase, seq, bar, bpb)
    for bar, clock, bpm in plan.tempos:
        libseq.addTempoEvent(scene, phrase, seq, bpm, bar, clock)
    libseq.setSequenceName(scene, phrase, seq, plan.name[:16].encode("utf-8"))
    libseq.setSequenceGroup(scene, phrase, seq, SONG_GROUP)
    libseq.setSequenceMode(scene, phrase, seq, SEQ_MODE_SONG)
    libseq.setSequenceFollowAction(scene, phrase, seq, FOLLOW_ACTION_NONE)
    libseq.setSequenceRepeat(scene, phrase, seq, 1)
    for line in plan.info:
        logging.info(f"SMF import '{plan.name}': {line}")
    return SongRef(scene, phrase, seq)


def song_info(plan, path=None):
    """What libzynseq doesn't keep of a song (zynseq.set_song_info): title, file, the tracks' names
    and channels"""
    return {"title": plan.name, "file": path or "",
            "tracks": [{"name": t.name, "channel": t.channel} for t in plan.tracks]}


def import_smf(libseq, path, scene=None):
    """The MIDI file at path as a new song (SongRef, SongPlan); SmfError if it can't be imported"""
    plan = plan_song(read_smf(path))
    return write_song(libseq, plan, scene), plan
