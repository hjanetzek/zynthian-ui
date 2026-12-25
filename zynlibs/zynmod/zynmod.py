# ********************************************************************
# ZYNTHIAN PROJECT: zynmod Python Wrapper
#
# The native modulation renderer (docs/zynmod.md): a JACK client in
# zynthian's process applying modulation bindings per sample, to LV2 CV
# inputs (its CV outputs) and jalv controls (jalv's automation rings),
# rendering the ZM modulators (LFO, Random, MIDI CC, MIDI note, Envelope, Slew) with MIDI
# at its frames and the JACK transport, and the MPE expanders (a poly
# modulation chain's voices: notes and per-voice expression on MPE member
# channels to a synth). Python only configures it (slots,
# the binding table, base, depth, the modulators' parameters) and reads
# its monitor table; no modulation value passes through Python.
#
# Copyright (C) 2026 Hannes Janetzek
#
# ********************************************************************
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
# ********************************************************************

import ctypes
import logging

# zynmod.h
ZYNMOD_VERSION = 19
MAX_SOURCES = 128
MAX_CV_IN = 32
MAX_ZM = 32
MAX_MIDI_IN = 16
MAX_CV_OUT = 32
MAX_TARGETS = 128
MAX_BINDINGS = 256
MAX_TICKS = 64
MAX_AREAS = 32
TPI_SETTLE_MS = 50
TPI_STALL_MS = 100
# Ring targets (zynmod_target_tpi)
TPI_LOG = 1         # ramps geometric
TPI_DISCRETE = 2    # SETs at the frames of change, no ramps
TPI_MOD = 4         # TPI_MOD offsets from the base (a CLAP parameter marked modulatable: PARAM_MOD), not values
# MPE expanders (docs/zynmod.md "MPE expander")
MAX_EXPANDERS = 4
MPE_MAX_VOICES = 15
MPE_DIMS = 6
MAX_REDUCED = 32
MPE_PITCH, MPE_PRESSURE, MPE_CC, MPE_PARAM = range(4)
MPE_PARAMS = 8      # per-voice parameter targets of an expander (a CLAP plugin's per-note modulatable parameters)
NOTE_RING_SIZE = 1024   # records of a note ring (zynmod_note_ring_create)
REDUCE = {"last": 0, "max": 1, "sum": 2, "mean": 3}
# expander parameters (zynmod.h ZYNMOD_EP_*)
EXP_PARAMS = ("voices", "legato", "bend_range", "in_bend_range", "in_mpe_bend_range", "input", "step", "release_ms",
              "master_bend_range", "send_bend", "repeat", "tool_notes", "note_ends", "choke")
# a note end's kind (zynmod.h ZYNMOD_END_*): the synth ended the voice, none came in time, ends were lost
END_KINDS = {"plugin": 0, "timeout": 1, "lost": 2}
# with note_ends a releasing voice ends this long after its note off at the latest (ZYNMOD_END_CAP_MS)
END_CAP_MS = 5000
# a poly voice's state (zynmpe mpe_alloc.h ZM_VS_*)
VS_IDLE, VS_HELD, VS_SUSTAINED, VS_RELEASED, VS_ENDED = range(5)
EXP_INPUT = {"auto": 0, "plain": 1, "mpe": 2, "mpe_upper": 3, "mpe_both": 4}
# how an expander or a MIDI input reads a router output ring (zynmod.h ZYNMOD_RING_*)
RING_NONE, RING_INPUT, RING_PAIR = 0, 1, 2
# allocators (zynmpe mpe_alloc.h)
ALLOC_MONO, ALLOC_POLY = 0, 1
ALLOC_LEGATO, ALLOC_RETRIGGER = 1, 2
# note ids (zynmpe mpe_alloc.h ZM_ID_*): origin << 28 | counter
ID_ORIGIN_SHIFT = 28
ID_STANDIN = 3 << ID_ORIGIN_SHIFT
VEV_KINDS = {1: "on", 2: "off", 3: "keyup", 4: "pressure"}

# ZM modulators (zynmod.h ZYNMOD_ZM_*), their parameters (the controllers' symbols) and outputs
ZM_KINDS = {"LFO": 0, "Random": 1, "CC": 2, "Note": 3, "Envelope": 4, "Slew": 5, "Lanes": 6}
ZM_PARAMS = ("rate", "sync", "division", "polarity", "retrigger", "shape", "phase", "smoothing", "seed", "cc",
             "channel", "pitch_low", "pitch_high",
             # the Envelope's
             "mode", "attack", "hold", "decay", "sustain", "release", "attack_curve", "decay_curve",
             "release_curve", "vel_amount", "key_track", "key_center",
             # the MIDI CC's
             "smooth_time",
             # the MIDI note's (key tracking, note age)
             "key_span", "age_time",
             # the Slew's
             "input", "rise", "fall", "slew_mode")
ZM_OUTPUTS = {"out": 0, "gate": 0, "velocity": 1, "pitch": 2, "aftertouch": 3, "keytrack": 4, "release_vel": 5,
              "age": 6, "random": 7, "bend": 8, "timbre": 9, "pressure": 10,
              # the clip lanes' (ZM/Lanes)
              "lane1": 0, "lane2": 1, "lane3": 2, "lane4": 3}

# The clip lanes bridge (zynlibs/zynlanes.h): zynseq's ring of note-on and note-off records, read by the renderer; a
# zynring v2 (zynlibs/zynring.h: the header with reader cursors) of zynlanes_record
LANES_VERSION = 3
LANES = 4
LANES_MAX_POINTS = 64
LANES_RING_SIZE = 256
LANES_NOTE_ON, LANES_NOTE_OFF = 0, 1
RING_MAGIC, RING_VERSION, RING_READERS, RING_STALL_CYCLES = 0x474E525A, 2, 4, 256
# note ids (zynring.h ZYNRING_ID_*): origin << 28 | counter
ID_ZYNSEQ, ID_ROUTER, ID_EXPANDER, ID_ANTON = 1, 2, 3, 4


class RingHeader(ctypes.Structure):
    """zynring (v2, 128 bytes)"""
    _fields_ = [("magic", ctypes.c_uint32), ("version", ctypes.c_uint32), ("record_size", ctypes.c_uint32),
                ("capacity", ctypes.c_uint32), ("write", ctypes.c_uint32), ("pushed", ctypes.c_uint32),
                ("dropped", ctypes.c_uint32), ("evicted", ctypes.c_uint32), ("stall_cycles", ctypes.c_uint32),
                ("wd_read", ctypes.c_uint32 * RING_READERS), ("wd_count", ctypes.c_uint16 * RING_READERS),
                ("reserved_p", ctypes.c_uint32), ("claimed", ctypes.c_uint32), ("live", ctypes.c_uint32),
                ("read", ctypes.c_uint32 * RING_READERS), ("reserved_r", ctypes.c_uint32 * 10)]


class LanePoint(ctypes.Structure):
    """zynlanes_point (zynseq's NoteLanePoint)"""
    _fields_ = [("pos", ctypes.c_float), ("value", ctypes.c_uint16), ("shape", ctypes.c_uint8),
                ("curve", ctypes.c_int8)]


class LaneRecord(ctypes.Structure):
    """zynlanes_record: one note-on and its curves, or a note-off (kind, id)"""
    _fields_ = [("start_beat", ctypes.c_double), ("frame", ctypes.c_uint32), ("id", ctypes.c_uint32),
                ("steps_per_beat", ctypes.c_float), ("duration", ctypes.c_float),
                ("rest", ctypes.c_uint16 * LANES), ("channel", ctypes.c_uint8), ("note", ctypes.c_uint8),
                ("velocity", ctypes.c_uint8), ("stretch", ctypes.c_uint8), ("bipolar", ctypes.c_uint8),
                ("kind", ctypes.c_uint8), ("reserved", ctypes.c_uint8 * 2), ("n_points", ctypes.c_uint8 * LANES), ("reserved2", ctypes.c_uint32),
                ("points", (LanePoint * LANES_MAX_POINTS) * LANES)]

    def to_dict(self):
        """{"frame", "channel", "note", "velocity", "steps_per_beat", "duration", "bipolar", "stretch", "rest",
        "lanes": [[[pos, value, shape, curve], ...] x 4]} (LanesModel's record)"""
        return {"frame": self.frame, "id": self.id, "kind": self.kind, "channel": self.channel, "note": self.note,
                "velocity": self.velocity, "steps_per_beat": self.steps_per_beat, "duration": self.duration,
                "bipolar": self.bipolar, "stretch": self.stretch, "rest": list(self.rest),
                "start_beat": self.start_beat,
                "lanes": [[[p.pos, p.value, p.shape, p.curve] for p in self.points[i][:self.n_points[i]]]
                          for i in range(LANES)]}


# zynring_midi (zynring.h v2): the router's output rings' records
MIDI_RING_SIZE = 512
RING_MIDI_MPE, RING_MIDI_MASTER, RING_MIDI_DERIVED, RING_MIDI_STANDIN = 0x01, 0x02, 0x04, 0x08
RING_MIDI_UMP, RING_MIDI_REPLAY, RING_MIDI_PARAM = 0x10, 0x20, 0x40
# N3's per-note expression records (zynring.h "Per-note expression"): UMP per-note pitch bend over +-48 semitones,
# poly pressure, registered per-note controller 74 (0..1)
UMP_BEND_SEMITONES = 48
EXPR_PITCH, EXPR_PRESSURE, EXPR_TIMBRE = 0, 1, 2


def ump_expr(kind, note, value):
    """zynring_ump_expr_encode: a note's expression (pitch in semitones from its key, pressure and timbre 0..1) as the
    record's 8 data bytes (two native little-endian words)"""
    import struct
    if kind == EXPR_PITCH:
        v = max(-1.0, min(1.0, value / UMP_BEND_SEMITONES))
        w0, w1 = 0x40600000 | (note & 0x7F) << 8, min(0xFFFFFFFF, int(2147483648.0 + v * 2147483648.0 + 0.5))
    else:
        u = max(0.0, min(1.0, value))
        w1 = min(0xFFFFFFFF, int(u * 4294967296.0 + 0.5))
        w0 = (0x40A00000 if kind == EXPR_PRESSURE else 0x40000000 | 74) | (note & 0x7F) << 8
    return struct.pack("<II", w0, w1)


def ump_expr_decode(data):
    """zynring_ump_expr_decode: (kind, note, value), kind None for another message"""
    import struct
    w0, w1 = struct.unpack("<II", bytes(data[:8]))
    if w0 >> 28 != 0x4:
        return None, None, None
    status, note, index = (w0 >> 20) & 0xF, (w0 >> 8) & 0x7F, w0 & 0xFF
    if status == 0x6:
        return EXPR_PITCH, note, (w1 - 2147483648.0) / 2147483648.0 * UMP_BEND_SEMITONES
    if status == 0xA:
        return EXPR_PRESSURE, note, w1 / 4294967296.0
    if status == 0x0 and index == 74:
        return EXPR_TIMBRE, note, w1 / 4294967296.0
    return None, None, None


def param_decode(data):
    """A PARAM record's data: (param id, amount)"""
    import struct
    return struct.unpack("<If", bytes(data[:8]))


class MidiRecord(ctypes.Structure):
    """zynring_midi (32 bytes)"""
    _fields_ = [("frame", ctypes.c_uint32), ("id", ctypes.c_uint32), ("parent", ctypes.c_uint32),
                ("zmip", ctypes.c_uint8), ("zmop", ctypes.c_uint8), ("flags", ctypes.c_uint8),
                ("size", ctypes.c_uint8), ("src_chan", ctypes.c_uint8), ("src_key", ctypes.c_uint8),
                ("reserved", ctypes.c_uint8 * 2), ("data", ctypes.c_uint8 * 8), ("reserved2", ctypes.c_uint32)]


class MidiRing(ctypes.Structure):
    """A zynring of zynring_midi records as the router's output rings are (tests write records as the router does:
    push; the producer's watchdog: watchdog)"""
    _fields_ = [("hdr", RingHeader), ("rec", MidiRecord * MIDI_RING_SIZE)]

    @classmethod
    def new(cls):
        r = cls()
        r.hdr.magic, r.hdr.version = RING_MAGIC, RING_VERSION
        r.hdr.record_size, r.hdr.capacity = ctypes.sizeof(MidiRecord), MIDI_RING_SIZE
        r.hdr.stall_cycles = RING_STALL_CYCLES
        return r

    def push(self, frame, data, id=0, flags=0, zmip=0, zmop=0):
        """A record (data: up to 8 bytes) at its JACK frame; False if full for the slowest live cursor"""
        used = max([(self.hdr.write - self.hdr.read[c]) & 0xFFFFFFFF for c in range(RING_READERS)
                    if self.hdr.live >> c & 1] or [0])
        if used >= MIDI_RING_SIZE:
            self.hdr.dropped += 1
            return False
        rec = self.rec[self.hdr.write % MIDI_RING_SIZE]
        ctypes.memset(ctypes.addressof(rec), 0, ctypes.sizeof(rec))
        rec.frame, rec.id, rec.flags, rec.zmip, rec.zmop = frame & 0xFFFFFFFF, id, flags, zmip, zmop
        rec.size = len(data)
        for i, b in enumerate(bytes(data)[:8]):
            rec.data[i] = b
        st = data[0]
        rec.src_chan = st & 0x0F if st < 0xF0 else 0xFF
        rec.src_key = data[1] if st & 0xF0 in (0x80, 0x90, 0xA0) and len(data) > 1 else 0xFF
        if flags & (RING_MIDI_UMP | RING_MIDI_PARAM):
            # (an expression or PARAM record: the sounding key, the UMP's note)
            rec.src_chan = 0
            rec.src_key = data[1] & 0x7F if flags & RING_MIDI_UMP else 0xFF
        self.hdr.pushed += 1
        self.hdr.write = (self.hdr.write + 1) & 0xFFFFFFFF
        return True

    def watchdog(self):
        """zynring_watchdog: evict live cursors that held records and released none for stall_cycles calls; the
        evicted ones' mask"""
        out = 0
        for c in range(RING_READERS):
            rd = self.hdr.read[c]
            if not self.hdr.live >> c & 1 or rd != self.hdr.wd_read[c] or rd == self.hdr.write:
                self.hdr.wd_read[c], self.hdr.wd_count[c] = rd, 0
                continue
            self.hdr.wd_count[c] = min(0xFFFF, self.hdr.wd_count[c] + 1)
            if self.hdr.stall_cycles and self.hdr.wd_count[c] >= self.hdr.stall_cycles:
                self.hdr.live &= ~(1 << c)
                self.hdr.evicted += 1
                self.hdr.wd_count[c] = 0
                out |= 1 << c
        return out


class NoteRing(ctypes.Structure):
    """A note ring (zynmod_note_ring_create: NOTE_RING_SIZE records) mapped from its fd, read through a cursor as
    clapjack reads it (tests): claim / records / unclaim"""
    _fields_ = [("hdr", RingHeader), ("rec", MidiRecord * NOTE_RING_SIZE)]

    @classmethod
    def map(cls, fd):
        import mmap
        mem = mmap.mmap(fd, ctypes.sizeof(cls), mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        r = cls.from_buffer(mem)
        r._mem = mem
        return r

    def claim(self):
        """zynring_claim (not atomic: a test's reader while no cycle runs): the cursor"""
        for c in range(RING_READERS):
            if not self.hdr.claimed >> c & 1:
                self.hdr.claimed |= 1 << c
                self.hdr.read[c] = self.hdr.write
                self.hdr.live |= 1 << c
                return c
        return -1

    def unclaim(self, c):
        self.hdr.live &= ~(1 << c)
        self.hdr.claimed &= ~(1 << c)

    def records(self, c):
        """The records since cursor c's read index (released): [(frame, id, parent, flags, src_chan, src_key, bytes)]"""
        out = []
        while self.hdr.read[c] != self.hdr.write:
            r = self.rec[self.hdr.read[c] % NOTE_RING_SIZE]
            out.append((r.frame, r.id, r.parent, r.flags, r.src_chan, r.src_key, bytes(r.data[:r.size])))
            self.hdr.read[c] = (self.hdr.read[c] + 1) & 0xFFFFFFFF
        return out


class LaneRing(ctypes.Structure):
    """zynlanes_ring: the zynring header and the records (tests make their own and write records as zynseq does,
    or read zynseq's through a cursor: claim / records / unclaim)"""
    _fields_ = [("hdr", RingHeader), ("rec", LaneRecord * LANES_RING_SIZE)]

    @classmethod
    def new(cls):
        r = cls()
        r.hdr.magic, r.hdr.version = RING_MAGIC, RING_VERSION
        r.hdr.record_size, r.hdr.capacity = ctypes.sizeof(LaneRecord), LANES_RING_SIZE
        r.hdr.stall_cycles = RING_STALL_CYCLES
        return r

    def _room(self):
        """As zynring_reserve: the slowest live cursor's free records (the whole ring without a reader)"""
        used = max([(self.hdr.write - self.hdr.read[c]) & 0xFFFFFFFF for c in range(RING_READERS)
                    if self.hdr.live >> c & 1] or [0])
        return used < LANES_RING_SIZE

    def _next(self):
        if not self._room():
            self.hdr.dropped += 1
            return None
        rec = self.rec[self.hdr.write % LANES_RING_SIZE]
        ctypes.memset(ctypes.addressof(rec), 0, ctypes.sizeof(rec))
        return rec

    def _commit(self):
        self.hdr.pushed += 1
        self.hdr.write += 1

    def push(self, frame, channel, note, lanes=(), velocity=100, steps_per_beat=4.0, duration=1.0, bipolar=0,
             stretch=0, rest=(0, 0, 0, 0), start_beat=0.0, id=None):
        """A note-on record as zynseq writes it (lanes: up to 4 lists of [pos, value, shape, curve]; id: the
        note's, default zynseq's origin with the record count); False if full"""
        rec = self._next()
        if rec is None:
            return False
        rec.start_beat, rec.frame = start_beat, frame & 0xFFFFFFFF
        rec.id = ID_ZYNSEQ << 28 | (self.hdr.pushed + 1) if id is None else id
        rec.kind = LANES_NOTE_ON
        rec.steps_per_beat, rec.duration = steps_per_beat, duration
        rec.channel, rec.note, rec.velocity = channel, note, velocity
        rec.bipolar, rec.stretch = bipolar, stretch
        for i in range(LANES):
            rec.rest[i] = rest[i]
        for i, pts in enumerate(list(lanes)[:LANES]):
            pts = list(pts)[:LANES_MAX_POINTS]
            rec.n_points[i] = len(pts)
            for j, p in enumerate(pts):
                q = rec.points[i][j]
                q.pos, q.value = p[0], p[1]
                q.shape = p[2] if len(p) > 2 else 1
                q.curve = p[3] if len(p) > 3 else 0
        self._commit()
        return True

    def push_off(self, frame, channel, note, id):
        """A note-off record (the note's id) as zynseq writes it; False if full"""
        rec = self._next()
        if rec is None:
            return False
        rec.kind, rec.frame, rec.id, rec.channel, rec.note = LANES_NOTE_OFF, frame & 0xFFFFFFFF, id, channel, note
        self._commit()
        return True

    # A test's own reader (not RT: plain writes; fine while nothing else claims at the same moment)
    def claim(self):
        """A free cursor, live at the write index (zynring_claim), None if all are claimed"""
        for c in range(RING_READERS):
            if not self.hdr.claimed >> c & 1:
                self.hdr.claimed |= 1 << c
                self.hdr.read[c] = self.hdr.write
                self.hdr.live |= 1 << c
                return c
        return None

    def records(self, c):
        """Cursor c's records [its read index, written), released"""
        out = [LaneRecord.from_buffer_copy(self.rec[i % LANES_RING_SIZE]) for i in range(self.hdr.read[c], self.hdr.write)]
        self.hdr.read[c] = self.hdr.write
        return out

    def unclaim(self, c):
        self.hdr.live &= ~(1 << c)
        self.hdr.claimed &= ~(1 << c)


class LanesStats(ctypes.Structure):
    """zynmod_lanes_stats: a Lanes modulator's records found by note id"""
    _fields_ = [("slot", ctypes.c_int32), ("ring", ctypes.c_int32), ("matched", ctypes.c_uint64),
                ("unmatched", ctypes.c_uint64), ("misses", ctypes.c_uint64),
                ("ring_pushed", ctypes.c_uint32), ("ring_dropped", ctypes.c_uint32),
                ("bipolar", ctypes.c_int32), ("followed", ctypes.c_uint32), ("ring_evicted", ctypes.c_uint32),
                ("resumed", ctypes.c_uint32)]

CURVES = {"linear": 0, "exp": 1, "log": 2}
MODES = {"modulate": 0, "set": 1}
MAP_LINEAR, MAP_LOG, MAP_TOGGLE, MAP_TICKS, MAP_FIXED = range(5)


class Map(ctypes.Structure):
    """A target's value mapping (zynmod_map)"""
    _fields_ = [("vmin", ctypes.c_double), ("vmax", ctypes.c_double), ("vmid", ctypes.c_double),
                ("kind", ctypes.c_int32), ("integer", ctypes.c_int32), ("n_ticks", ctypes.c_int32),
                ("reserved", ctypes.c_int32), ("ticks", ctypes.c_double * MAX_TICKS)]

    def key(self):
        return (self.vmin, self.vmax, self.vmid, self.kind, self.integer, tuple(self.ticks[:self.n_ticks]))


class Range(ctypes.Structure):
    """A source's normalisation (zynmod_range)"""
    _fields_ = [("vmin", ctypes.c_double), ("vmax", ctypes.c_double), ("bipolar", ctypes.c_int32),
                ("reserved", ctypes.c_int32)]


class MonSource(ctypes.Structure):
    _fields_ = [("slot", ctypes.c_int32), ("active", ctypes.c_int32), ("updates", ctypes.c_uint32),
                ("reserved", ctypes.c_uint32), ("value", ctypes.c_double), ("vmin", ctypes.c_double),
                ("vmax", ctypes.c_double), ("frame", ctypes.c_uint64), ("mono_us", ctypes.c_uint64)]


class MonTarget(ctypes.Structure):
    _fields_ = [("slot", ctypes.c_int32), ("active", ctypes.c_int32), ("updates", ctypes.c_uint32),
                ("reserved", ctypes.c_uint32), ("value", ctypes.c_double), ("pos", ctypes.c_double),
                ("base", ctypes.c_double), ("frame", ctypes.c_uint64), ("mono_us", ctypes.c_uint64)]


class Stats(ctypes.Structure):
    _fields_ = [("cycles", ctypes.c_uint64), ("frames", ctypes.c_uint64), ("swaps", ctypes.c_uint64),
                ("cb_ns_sum", ctypes.c_uint64), ("cb_ns_max", ctypes.c_uint64), ("cb_ns_last", ctypes.c_uint64),
                ("gen", ctypes.c_uint32), ("acked_gen", ctypes.c_uint32), ("n_sources", ctypes.c_uint32),
                ("n_targets", ctypes.c_uint32), ("n_bindings", ctypes.c_uint32), ("sample_rate", ctypes.c_uint32),
                ("buffer_size", ctypes.c_uint32), ("n_areas", ctypes.c_uint32), ("cb_hist", ctypes.c_uint32 * 32)]


class AreaStats(ctypes.Structure):
    """A jalv automation area as the renderer writes it (zynmod_area_stats)"""
    _fields_ = [("slot", ctypes.c_int32), ("active", ctypes.c_int32), ("edge", ctypes.c_int32),
                ("delay", ctypes.c_int32), ("stalled", ctypes.c_int32), ("stalls", ctypes.c_uint32),
                ("n_targets", ctypes.c_uint32), ("reader_alive", ctypes.c_uint32), ("records", ctypes.c_uint64),
                ("lost", ctypes.c_uint64), ("written", ctypes.c_uint32), ("read", ctypes.c_uint32),
                ("dropped", ctypes.c_uint32), ("late", ctypes.c_uint32), ("applied", ctypes.c_uint32),
                ("reserved", ctypes.c_uint32)]


class Transport(ctypes.Structure):
    """The transport the synced modulators follow (zynmod_transport)"""
    _fields_ = [("rolling", ctypes.c_int32), ("bbt", ctypes.c_int32), ("beats", ctypes.c_double),
                ("bpm", ctypes.c_double), ("beats_per_bar", ctypes.c_int32), ("relocations", ctypes.c_uint32),
                ("last_error", ctypes.c_double)]


class ExpanderStats(ctypes.Structure):
    """An MPE expander as the callback runs it (zynmod_expander_stats)"""
    _fields_ = [("slot", ctypes.c_int32), ("active", ctypes.c_int32), ("voices", ctypes.c_int32),
                ("input_mpe", ctypes.c_int32), ("events_in", ctypes.c_uint64), ("notes_in", ctypes.c_uint64),
                ("events_out", ctypes.c_uint64), ("expression_out", ctypes.c_uint64), ("dropped", ctypes.c_uint64),
                ("steals", ctypes.c_uint64), ("mcm_sent", ctypes.c_uint32), ("connected", ctypes.c_uint32),
                ("voice_note", ctypes.c_int32 * 16), ("voice_state", ctypes.c_int32 * 16),
                ("ring_mode", ctypes.c_int32), ("ring_resumed", ctypes.c_uint32), ("ring_read", ctypes.c_uint64),
                ("ring_stale", ctypes.c_uint64), ("paired", ctypes.c_uint64), ("standins", ctypes.c_uint64),
                ("port_extra", ctypes.c_uint64), ("ends_in", ctypes.c_uint64), ("end_timeouts", ctypes.c_uint64),
                ("ends_unmatched", ctypes.c_uint64), ("ends_held", ctypes.c_uint64), ("ends_dropped", ctypes.c_uint64),
                ("ends_lost", ctypes.c_uint64), ("ended_by_time", ctypes.c_uint64), ("chokes", ctypes.c_uint64),
                ("releasing_taken", ctypes.c_uint64),
                # ABI 18: the voices' note ids, parents and record flags; note ons with a parent, with REPLAY
                ("voice_id", ctypes.c_uint32 * 16), ("voice_parent", ctypes.c_uint32 * 16),
                ("voice_flags", ctypes.c_uint8 * 16), ("parents_in", ctypes.c_uint64), ("replay_in", ctypes.c_uint64),
                # ABI 19 (N3): the note ring (the CLAP output mode), ring input's expression records
                ("note_ring", ctypes.c_int32), ("note_ring_live", ctypes.c_int32), ("ring_notes_out", ctypes.c_uint64),
                ("ring_expr_out", ctypes.c_uint64), ("ring_params_out", ctypes.c_uint64),
                ("ring_dropped", ctypes.c_uint64), ("ring_evicted", ctypes.c_uint32), ("reserved19", ctypes.c_uint32),
                ("expr_in", ctypes.c_uint64), ("expr_unknown", ctypes.c_uint64), ("params_in", ctypes.c_uint64),
                ("expr_clamped", ctypes.c_uint64)]


class VoiceEventC(ctypes.Structure):
    """zm_voice_event (11 bytes, the note id at 12, the double x at 16: 24)"""
    _fields_ = [("kind", ctypes.c_uint8), ("voice", ctypes.c_uint8), ("note", ctypes.c_uint8),
                ("velocity", ctypes.c_uint8), ("legato", ctypes.c_uint8), ("chan", ctypes.c_uint8),
                ("value", ctypes.c_uint8), ("steal", ctypes.c_uint8), ("rvel", ctypes.c_uint8),
                ("dim", ctypes.c_uint8), ("releasing", ctypes.c_uint8), ("id", ctypes.c_uint32), ("x", ctypes.c_double)]


RT_PROBE = ctypes.CFUNCTYPE(None, ctypes.c_int)

_lib = None
_lib_error = None


def bind_lib(lib):
    """Set a loaded libzynmod's signatures and check its version. Returns it"""
    i32, u32, dbl, vp = ctypes.c_int, ctypes.c_uint32, ctypes.c_double, ctypes.c_void_p
    sigs = {
        "zynmod_version": (i32, []),
        "zynmod_init": (i32, [ctypes.c_char_p]),
        "zynmod_init_offline": (i32, [u32, u32]),
        "zynmod_end": (None, []),
        "zynmod_running": (i32, []),
        "zynmod_client_name": (ctypes.c_char_p, []),
        "zynmod_sample_rate": (u32, []),
        "zynmod_buffer_size": (u32, []),
        "zynmod_source_cv": (i32, [ctypes.POINTER(Range)]),
        "zynmod_source_set_range": (i32, [i32, ctypes.POINTER(Range)]),
        "zynmod_source_remove": (i32, [i32]),
        "zynmod_source_port": (ctypes.c_char_p, [i32]),
        "zynmod_target_cv": (i32, [ctypes.POINTER(Map), dbl]),
        "zynmod_target_set_map": (i32, [i32, ctypes.POINTER(Map)]),
        "zynmod_target_remove": (i32, [i32]),
        "zynmod_target_port": (ctypes.c_char_p, [i32]),
        "zynmod_area_open": (i32, [i32, ctypes.c_char_p]),
        "zynmod_area_close": (i32, [i32]),
        "zynmod_area_set_order": (i32, [i32, i32]),
        "zynmod_area_info": (i32, [i32, ctypes.POINTER(AreaStats)]),
        "zynmod_order_port": (ctypes.c_char_p, []),
        "zynmod_target_tpi": (i32, [i32, u32, ctypes.POINTER(Map), dbl, u32]),
        "zynmod_zm_add": (i32, [i32]),
        "zynmod_zm_remove": (i32, [i32]),
        "zynmod_zm_set_midi": (i32, [i32, i32]),
        "zynmod_zm_set_param": (None, [i32, i32, dbl]),
        "zynmod_zm_get_param": (dbl, [i32, i32]),
        "zynmod_source_zm": (i32, [i32, i32]),
        "zynmod_target_zm": (i32, [i32, i32, ctypes.POINTER(Map), dbl]),
        "zynmod_expander_add": (i32, []),
        "zynmod_expander_remove": (i32, [i32]),
        "zynmod_expander_in_port": (ctypes.c_char_p, [i32]),
        "zynmod_expander_out_port": (ctypes.c_char_p, [i32]),
        "zynmod_expander_set_param": (None, [i32, i32, dbl]),
        "zynmod_expander_get_param": (dbl, [i32, i32]),
        "zynmod_expander_send_mcm": (None, [i32]),
        "zynmod_expander_info": (i32, [i32, ctypes.POINTER(ExpanderStats)]),
        "zynmod_expander_note_end": (i32, [i32, i32, i32, i32]),
        "zynmod_set_lane_ring": (i32, [ctypes.c_void_p]),
        "zynmod_expander_set_ring": (i32, [i32, ctypes.c_void_p, i32]),
        "zynmod_midi_in_set_ring": (i32, [i32, ctypes.c_void_p]),
        "zynmod_lanes_info": (i32, [i32, ctypes.POINTER(LanesStats)]),
        "zynmod_zm_set_expander": (i32, [i32, i32]),
        "zynmod_target_mpe": (i32, [i32, i32, i32, ctypes.POINTER(Map), dbl]),
        "zynmod_target_mpe_param": (i32, [i32, u32, ctypes.POINTER(Map), dbl]),
        "zynmod_note_ring_create": (i32, [ctypes.c_char_p]),
        "zynmod_note_ring_unlink": (i32, [ctypes.c_char_p]),
        "zynmod_expander_set_note_ring": (i32, [i32, i32]),
        "zynmod_binding_reduce": (i32, [i32, i32]),
        "zynmod_offline_expander_midi": (i32, [i32, u32, ctypes.POINTER(ctypes.c_uint8), u32]),
        "zynmod_offline_expander_event": (i32, [i32, u32, ctypes.POINTER(ctypes.c_uint8), u32, u32, u32]),
        "zynmod_offline_midi_id": (i32, [i32, u32, ctypes.POINTER(ctypes.c_uint8), u32, u32]),
        "zynmod_offline_expander_output": (i32, [i32, ctypes.POINTER(u32), ctypes.POINTER(ctypes.c_uint8), i32]),
        "zynmod_offline_capture_voices": (i32, [i32]),
        "zynmod_offline_source_voice_values": (i32, [i32, i32, ctypes.POINTER(dbl), i32]),
        "zynmod_alloc_run": (i32, [i32, i32, i32, ctypes.POINTER(ctypes.c_uint8), ctypes.POINTER(ctypes.c_uint32), i32,
                                   ctypes.POINTER(ctypes.c_uint8),
                                   i32]),
        "zynmod_midi_in": (i32, []),
        "zynmod_midi_in_remove": (i32, [i32]),
        "zynmod_midi_in_port": (ctypes.c_char_p, [i32]),
        "zynmod_set_tempo": (None, [dbl, dbl, i32]),
        "zynmod_transport_info": (i32, [ctypes.POINTER(Transport)]),
        "zynmod_binding": (i32, [i32, i32, dbl, i32, i32, dbl, dbl, i32]),
        "zynmod_binding_update": (i32, [i32, i32, i32, dbl, dbl, i32]),
        "zynmod_binding_remove": (i32, [i32]),
        "zynmod_commit": (i32, [i32]),
        "zynmod_gc": (None, []),
        "zynmod_set_base": (None, [i32, dbl]),
        "zynmod_get_base": (dbl, [i32]),
        "zynmod_set_depth": (None, [i32, dbl]),
        "zynmod_get_depth": (dbl, [i32]),
        "zynmod_monitor_sources": (i32, [ctypes.POINTER(MonSource), i32, i32]),
        "zynmod_monitor_targets": (i32, [ctypes.POINTER(MonTarget), i32]),
        "zynmod_set_monitor_interval": (None, [u32]),
        "zynmod_get_stats": (i32, [ctypes.POINTER(Stats)]),
        "zynmod_reset_stats": (None, []),
        "zynmod_offline_source_buffer": (ctypes.POINTER(ctypes.c_float), [i32]),
        "zynmod_offline_target_buffer": (ctypes.POINTER(ctypes.c_float), [i32]),
        "zynmod_offline_process": (i32, [u32]),
        "zynmod_offline_midi": (i32, [i32, u32, ctypes.POINTER(ctypes.c_uint8), u32]),
        "zynmod_offline_transport": (i32, [i32, ctypes.c_int32, ctypes.c_int32, dbl, dbl, dbl, dbl]),
        "zynmod_offline_source_values": (i32, [i32, ctypes.POINTER(dbl), i32]),
        "zynmod_eval": (dbl, [ctypes.POINTER(Map), dbl, i32, ctypes.POINTER(dbl), ctypes.POINTER(Range),
                              ctypes.POINTER(dbl), ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32),
                              ctypes.POINTER(dbl), ctypes.POINTER(dbl)]),
        "zynmod_value2pos": (dbl, [ctypes.POINTER(Map), dbl]),
        "zynmod_pos2value": (dbl, [ctypes.POINTER(Map), dbl]),
        "zynmod_normalise": (dbl, [ctypes.POINTER(Range), dbl]),
        "zynmod_splitmix64": (ctypes.c_uint64, [ctypes.c_uint64]),
        "zynmod_hash_unit": (dbl, [ctypes.c_uint64, ctypes.c_int64]),
        "zynmod_voice_seed": (u32, [u32, i32]),
        "zynmod_shape": (dbl, [i32, dbl]),
        "zynmod_env_shape": (dbl, [dbl, dbl]),
        "zynmod_set_rt_probe": (None, [vp]),
        "zynmod_offline_expander_event_parent": (i32, [i32, u32, ctypes.POINTER(ctypes.c_uint8), u32, u32, u32, u32]),
        "zynmod_offline_expander_event_src": (i32, [i32, u32, ctypes.POINTER(ctypes.c_uint8), u32, u32, u32, u32,
                                                     i32]),
        "zynmod_set_source_repeat": (None, [i32, i32]),
        "zynmod_get_source_repeat": (i32, [i32]),
        "zynmod_arp_add": (i32, []),
        "zynmod_arp_remove": (i32, [i32]),
        "zynmod_arp_set_param": (None, [i32, i32, dbl]),
        "zynmod_arp_set_input_ring": (i32, [i32, vp]),
        "zynmod_arp_get_ring": (vp, [i32]),
        "zynmod_arp_client_name": (ctypes.c_char_p, []),
        "zynmod_arp_info": (i32, [i32, ctypes.POINTER(u32), ctypes.POINTER(u32), ctypes.POINTER(u32)]),
        "zm_arp_init": (None, [vp]),
        "zm_arp_process": (i32, [vp, vp, i32, dbl, dbl, u32, vp, i32]),
        "zm_arp_reset": (i32, [vp, u32, vp, i32]),
        "zm_arp_relocate": (None, [vp, dbl, dbl]),
    }
    for name, (restype, argtypes) in sigs.items():
        func = getattr(lib, name)
        func.restype, func.argtypes = restype, argtypes
    version = lib.zynmod_version()
    if version != ZYNMOD_VERSION:
        raise RuntimeError(f"libzynmod has version {version}, this wrapper {ZYNMOD_VERSION}")
    return lib


def load_lib(path=None):
    """libzynmod (ctypes), or None if it can't be loaded (then there is no renderer: the fallback)"""
    global _lib, _lib_error
    if _lib is not None or (_lib_error is not None and path is None):
        return _lib
    try:
        if path is None:
            from zynconf import zynthian_paths
            path = zynthian_paths.native_lib("libzynmod.so", f"{zynthian_paths.ui_dir}/zynlibs/zynmod/build")
        _lib = bind_lib(ctypes.cdll.LoadLibrary(path))
    except Exception as e:
        _lib_error = e
        logging.info(f"No modulation renderer (libzynmod) => {e}")
    return _lib


def make_range(vmin=None, vmax=None, bipolar=None):
    """A source range: (vmin, vmax), None: -1..1; bipolar if vmin < 0 < vmax unless given"""
    if vmin is None or vmax is None or not vmax > vmin:
        vmin, vmax = -1.0, 1.0
    if bipolar is None:
        bipolar = vmin < 0 < vmax
    return Range(float(vmin), float(vmax), 1 if bipolar else 0, 0)


def tpi_flags_of(zctrl):
    """A ring target's flags, as the modulation tick's records have them (ModulationManager._ring_records):
    discrete (toggles, ticks, labels, integers: SETs only), logarithmic with min > 0 (geometric ramps)"""
    flags = 0
    # (a CLAP parameter the plugin marks modulatable, clapjack's "modulatable": its PARAM_MOD, TPI_MOD)
    if (getattr(zctrl, "clap_param", None) or {}).get("modulatable"):
        flags |= TPI_MOD
    if zctrl.is_toggle or zctrl.ticks or zctrl.labels or zctrl.is_integer:
        flags |= TPI_DISCRETE
    elif zctrl.is_logarithmic and zctrl.value_min is not None and zctrl.value_min > 0:
        flags |= TPI_LOG
    return flags


def map_of(zctrl):
    """A controller's value mapping (value2pos / pos2value of zynthian_controller)"""
    m = Map()
    vmin = zctrl.value_min if zctrl.value_min is not None else 0.0
    vmax = zctrl.value_max if zctrl.value_max is not None else vmin
    m.vmin, m.vmax = float(vmin), float(vmax)
    m.vmid = float(zctrl.value_mid if zctrl.value_mid is not None else (vmin + vmax) / 2)
    m.integer = 1 if zctrl.is_integer else 0
    if getattr(zctrl, "is_path", False) or getattr(zctrl, "is_trigger", False) or not zctrl.value_range:
        m.kind = MAP_FIXED
    elif zctrl.ticks:
        ticks = sorted(zctrl.ticks)[:MAX_TICKS]
        m.kind = MAP_TICKS
        m.n_ticks = len(ticks)
        for i, t in enumerate(ticks):
            m.ticks[i] = float(t)
    elif zctrl.is_toggle:
        m.kind = MAP_TOGGLE
    elif zctrl.is_logarithmic:
        m.kind = MAP_LOG
    else:
        m.kind = MAP_LINEAR
    return m


# The per-source "Repeated key" override (zynmod_set_source_repeat)
REPEAT_MODES = {"chain": 0, "new_voice": 1, "retrigger": 2}

# ZM Arp (zynmod.h "ZM Arp", zynmod_arp.h)
ARP_PARAMS = ("mode", "rate", "octaves", "gate", "latch")
ARP_MODES = ("up", "down", "updown", "random", "played")
ARP_EVENTS = 256


class ArpEvent(ctypes.Structure):
    """zm_arp_ev: frame, size, 3 bytes, id, parent (16 bytes)"""
    _fields_ = [("frame", ctypes.c_uint32), ("size", ctypes.c_uint8), ("data", ctypes.c_uint8 * 3),
                ("id", ctypes.c_uint32), ("parent", ctypes.c_uint32)]


assert ctypes.sizeof(ArpEvent) == 16


class ArpCore:
    """The arpeggiator core alone (zm_arp_process), for tests and offline use: cycles of events in, events out"""

    SIZE = 4096     # (> sizeof(zm_arp))

    def __init__(self, lib=None, mode="up", rate=4.0, octaves=1, gate=0.5, latch=False, rolling=True):
        self.lib = lib or load_lib()
        self._buf = ctypes.create_string_buffer(self.SIZE)
        self.lib.zm_arp_init(ctypes.cast(self._buf, ctypes.c_void_p))
        self.set(mode=mode, rate=rate, octaves=octaves, gate=gate, latch=latch, rolling=rolling)

    def set(self, mode=None, rate=None, octaves=None, gate=None, latch=None, rolling=None):
        """The parameters: the first fields of zm_arp (int mode, double rate, int octaves, double gate, int latch,
        int rolling: the transport rolls, the steps on its grid; else a step after the first note)"""
        class Head(ctypes.Structure):
            _fields_ = [("mode", ctypes.c_int), ("rate", ctypes.c_double), ("octaves", ctypes.c_int),
                        ("gate", ctypes.c_double), ("latch", ctypes.c_int), ("rolling", ctypes.c_int)]
        h = Head.from_buffer(self._buf)
        if mode is not None:
            h.mode = ARP_MODES.index(mode) if isinstance(mode, str) else int(mode)
        if rate is not None:
            h.rate = float(rate)
        if octaves is not None:
            h.octaves = int(octaves)
        if gate is not None:
            h.gate = float(gate)
        if latch is not None:
            h.latch = 1 if latch else 0
        if rolling is not None:
            h.rolling = 1 if rolling else 0

    def relocate(self, beat, jump):
        """The transport jumped to beat (by jump beats): the steps go on on its grid"""
        self.lib.zm_arp_relocate(ctypes.cast(self._buf, ctypes.c_void_p), float(beat), float(jump))

    def process(self, events, beat0, bpf, nframes):
        """events: [(frame, bytes, id)] of a cycle; returns [(frame, bytes, id, parent)]"""
        inp = (ArpEvent * max(1, len(events)))()
        for i, (f, data, nid) in enumerate(events):
            inp[i].frame, inp[i].size, inp[i].id = int(f), len(data), int(nid)
            for j, b in enumerate(data[:3]):
                inp[i].data[j] = b
        out = (ArpEvent * ARP_EVENTS)()
        n = self.lib.zm_arp_process(ctypes.cast(self._buf, ctypes.c_void_p), ctypes.cast(inp, ctypes.c_void_p),
                                    len(events), float(beat0), float(bpf), int(nframes),
                                    ctypes.cast(out, ctypes.c_void_p), ARP_EVENTS)
        return [(out[i].frame, bytes(out[i].data[:out[i].size]), out[i].id, out[i].parent) for i in range(n)]


class Arp:
    """A ZM Arp in the arpeggiators' JACK client (zynmod_arp_add): its ports, parameters, rings"""

    def __init__(self, lib=None):
        self.lib = lib or load_lib()
        if self.lib is None:
            raise RuntimeError("libzynmod not available")
        self.slot = self.lib.zynmod_arp_add()
        if self.slot < 0:
            raise RuntimeError("No ZM Arp slot left (or no JACK)")

    def close(self):
        if self.slot >= 0:
            self.lib.zynmod_arp_remove(self.slot)
            self.slot = -1

    @property
    def client(self):
        return (self.lib.zynmod_arp_client_name() or b"").decode()

    @property
    def jackname(self):
        """The prefix of its ports (arp<slot>_in, arp<slot>_out)"""
        return f"{self.client}:arp{self.slot}"

    def set_param(self, name, value):
        if name == "mode" and isinstance(value, str):
            value = ARP_MODES.index(value)
        self.lib.zynmod_arp_set_param(self.slot, ARP_PARAMS.index(name), float(value))

    def set_input_ring(self, ring):
        return self.lib.zynmod_arp_set_input_ring(self.slot, ring or None)

    def ring(self):
        """Its output ring's address (for zmip_set_chain_ring, zynmod_expander_set_ring)"""
        return self.lib.zynmod_arp_get_ring(self.slot)

    def info(self):
        steps, held, read = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
        ok = self.lib.zynmod_arp_info(self.slot, ctypes.byref(steps), ctypes.byref(held), ctypes.byref(read))
        return {"used": ok, "steps": steps.value, "held": held.value, "ring_read": read.value}


class Renderer:
    """The renderer's JACK client and its slots (one per process: the library is a singleton)"""

    def __init__(self, lib=None):
        self.lib = lib or load_lib()
        if self.lib is None:
            raise RuntimeError("libzynmod not available")
        self._probe = None

    # Lifecycle

    def start(self, name="zynmod"):
        res = self.lib.zynmod_init(name.encode())
        if res < 0:
            logging.warning(f"Can't start the modulation renderer's JACK client ({res})")
        return res == 0

    def start_offline(self, rate=48000, max_frames=4096):
        return self.lib.zynmod_init_offline(rate, max_frames) == 0

    def stop(self):
        self.lib.zynmod_end()

    def running(self):
        return bool(self.lib.zynmod_running())

    def client_name(self):
        name = self.lib.zynmod_client_name()
        return name.decode() if name else ""

    def sample_rate(self):
        return self.lib.zynmod_sample_rate()

    # Slots

    def add_cv_source(self, rng):
        """A CV input port for a source with its Range: the slot, or < 0"""
        return self.lib.zynmod_source_cv(ctypes.byref(rng))

    def set_source_range(self, slot, rng):
        return self.lib.zynmod_source_set_range(slot, ctypes.byref(rng))

    def remove_source(self, slot):
        return self.lib.zynmod_source_remove(slot)

    def source_port(self, slot):
        name = self.lib.zynmod_source_port(slot)
        return name.decode() if name else None

    def add_cv_target(self, zmap, base):
        return self.lib.zynmod_target_cv(ctypes.byref(zmap), float(base))

    def set_target_map(self, slot, zmap):
        return self.lib.zynmod_target_set_map(slot, ctypes.byref(zmap))

    def remove_target(self, slot):
        return self.lib.zynmod_target_remove(slot)

    def target_port(self, slot):
        name = self.lib.zynmod_target_port(slot)
        return name.decode() if name else None

    # jalv automation areas and ring targets

    def open_area(self, fd, order_port=None):
        """Map a jalv's automation area (its memfd) and claim the renderer's ring: the slot, or < 0.
        order_port: the jalv's automation_in (the order edge's destination), None without"""
        return self.lib.zynmod_area_open(int(fd), order_port.encode() if order_port else None)

    def close_area(self, slot):
        return self.lib.zynmod_area_close(slot)

    def set_area_order(self, slot, mode):
        """The order edge: -1 from the JACK connections, 0 none (+1 period), 1 there (tests)"""
        return self.lib.zynmod_area_set_order(slot, int(mode))

    def area_info(self, slot):
        st = AreaStats()
        if self.lib.zynmod_area_info(slot, ctypes.byref(st)):
            return None
        return {name: getattr(st, name) for name, _ in AreaStats._fields_ if name != "reserved"}

    def order_port(self):
        name = self.lib.zynmod_order_port()
        return name.decode() if name else None

    def add_tpi_target(self, area, control, zmap, base, flags=0):
        """A ring target: a control index of an area's jalv, its mapping, base and TPI_* flags"""
        return self.lib.zynmod_target_tpi(area, int(control), ctypes.byref(zmap), float(base), int(flags))

    def add_binding(self, src, tgt, depth, curve="linear", mode="modulate", lo=0.0, hi=1.0, rank=0):
        return self.lib.zynmod_binding(src, tgt, float(depth), CURVES[curve], MODES[mode], float(lo), float(hi),
                                       int(rank))

    def update_binding(self, slot, curve="linear", mode="modulate", lo=0.0, hi=1.0, rank=0):
        return self.lib.zynmod_binding_update(slot, CURVES[curve], MODES[mode], float(lo), float(hi), int(rank))

    def remove_binding(self, slot):
        return self.lib.zynmod_binding_remove(slot)

    def commit(self, wait_ms=0):
        """Swap in the configuration: 0 taken by the callback, 1 pending, < 0 error"""
        return self.lib.zynmod_commit(int(wait_ms))

    def gc(self):
        self.lib.zynmod_gc()

    # ZM modulators (docs/zynmod.md "M2b")

    def add_zm(self, kind):
        """A ZM modulator of kind ("LFO", "Random", "CC", "Note", "Envelope", "Slew", "Lanes"): the slot, or < 0"""
        return self.lib.zynmod_zm_add(ZM_KINDS[kind])

    def remove_zm(self, slot):
        return self.lib.zynmod_zm_remove(slot)

    def set_zm_midi(self, slot, midi_in):
        """A ZM modulator's MIDI input (a slot of add_midi_in, -1 none)"""
        return self.lib.zynmod_zm_set_midi(slot, int(midi_in))

    def set_zm_param(self, slot, symbol, value):
        """A ZM modulator's parameter (a controller's symbol, its value): from the next cycle on"""
        self.lib.zynmod_zm_set_param(slot, ZM_PARAMS.index(symbol), float(value))

    def get_zm_param(self, slot, symbol):
        return self.lib.zynmod_zm_get_param(slot, ZM_PARAMS.index(symbol))

    def add_zm_source(self, zm, output="out"):
        """A ZM modulator's output as a source: the slot, or < 0"""
        return self.lib.zynmod_source_zm(zm, ZM_OUTPUTS[output])

    def add_zm_target(self, zm, symbol, zmap, base):
        """A ZM modulator's parameter as a target (a cascade inside the renderer): the slot, or < 0"""
        return self.lib.zynmod_target_zm(zm, ZM_PARAMS.index(symbol), ctypes.byref(zmap), float(base))

    # MPE expanders (docs/zynmod.md "MPE expander")

    def add_expander(self):
        """An MPE expander (ports mpe_in_N, mpe_out_N): the slot, or < 0"""
        return self.lib.zynmod_expander_add()

    def remove_expander(self, slot):
        return self.lib.zynmod_expander_remove(slot)

    def expander_ports(self, slot):
        """(input port, output port) of an expander"""
        a, b = self.lib.zynmod_expander_in_port(slot), self.lib.zynmod_expander_out_port(slot)
        return (a.decode() if a else None, b.decode() if b else None)

    def set_expander_param(self, slot, name, value):
        """An expander's parameter (EXP_PARAMS; "input": EXP_INPUT's names or values)"""
        if name == "input" and isinstance(value, str):
            value = EXP_INPUT[value]
        self.lib.zynmod_expander_set_param(slot, EXP_PARAMS.index(name), float(value))

    def get_expander_param(self, slot, name):
        return self.lib.zynmod_expander_get_param(slot, EXP_PARAMS.index(name))

    def expander_send_mcm(self, slot):
        self.lib.zynmod_expander_send_mcm(slot)

    def expander_info(self, slot):
        st = ExpanderStats()
        if self.lib.zynmod_expander_info(slot, ctypes.byref(st)):
            return None
        per_voice = ("voice_note", "voice_state", "voice_id", "voice_parent", "voice_flags")
        res = {name: getattr(st, name) for name, _ in ExpanderStats._fields_ if name not in per_voice}
        for name in per_voice:
            res[name] = list(getattr(st, name))[:st.voices]
        return res

    def expander_note_end(self, slot, chan, key, kind="plugin"):
        """A voice's end as the synth reports it (any thread, lock-free): the MIDI channel the expander played it on (its
        member channel) and key; kind END_KINDS' ("lost": every releasing voice ends). True if queued"""
        return self.lib.zynmod_expander_note_end(int(slot), int(chan), int(key), END_KINDS.get(kind, kind)) == 0

    def set_lane_ring(self, ring):
        """The clip lanes ring (zynseq's getLaneRing() address, a LaneRing; None detaches): 0, -1 another version"""
        if isinstance(ring, ctypes.Structure):
            ring = ctypes.addressof(ring)
        return self.lib.zynmod_set_lane_ring(ring or None)

    def set_expander_ring(self, slot, ring, mode=RING_INPUT):
        """An expander's input from a router output ring (zyncore zmop_get_out_ring() address, None detaches): RING_INPUT
        (the ring is the input, the port orders), RING_PAIR (the port is, its notes take the records' ids). 0, -1 another
        version or slot, -2 no free cursor"""
        if isinstance(ring, ctypes.Structure):
            ring = ctypes.addressof(ring)
        return self.lib.zynmod_expander_set_ring(slot, ring or None, int(mode))

    def set_midi_in_ring(self, slot, ring):
        """A MIDI input's events (with their ids) from a router output ring instead of its port; None detaches"""
        if isinstance(ring, ctypes.Structure):
            ring = ctypes.addressof(ring)
        return self.lib.zynmod_midi_in_set_ring(slot, ring or None)

    def lanes_info(self, zm):
        """A Lanes modulator's counters (zynmod_lanes_stats as a dict), None if it isn't one"""
        st = LanesStats()
        if self.lib.zynmod_lanes_info(zm, ctypes.byref(st)):
            return None
        return {name: getattr(st, name) for name, _ in LanesStats._fields_ if name != "reserved"}

    def set_zm_expander(self, zm, expander):
        """A ZM modulator's voices follow an expander (poly), -1: mono"""
        return self.lib.zynmod_zm_set_expander(zm, int(expander))

    def add_mpe_target(self, expander, dim, cc, zmap, base):
        """A per-voice target of an expander (MPE_PITCH, MPE_PRESSURE, MPE_CC with cc): the slot, or < 0"""
        return self.lib.zynmod_target_mpe(expander, int(dim), int(cc), ctypes.byref(zmap), float(base))

    def add_mpe_param_target(self, expander, param_id, zmap, base):
        """A per-voice parameter target of an expander (N3: a CLAP plugin's per-note modulatable parameter, its CLAP id;
        PARAM records in the CLAP output mode): the slot, or < 0"""
        return self.lib.zynmod_target_mpe_param(expander, int(param_id) & 0xFFFFFFFF, ctypes.byref(zmap), float(base))

    def note_ring_create(self, name=None):
        """A note ring in shared memory (N3): a memfd (name None), else a POSIX shared memory object ("/..."). Its fd
        (the caller's), < 0 on errors"""
        return self.lib.zynmod_note_ring_create(name.encode() if name else None)

    def note_ring_unlink(self, name):
        return self.lib.zynmod_note_ring_unlink(name.encode())

    def set_expander_note_ring(self, slot, fd):
        """An expander's note ring (the CLAP output mode; fd: note_ring_create's, mapped here, < 0 none): 0, -1"""
        return self.lib.zynmod_expander_set_note_ring(int(slot), int(fd))

    def set_binding_reduce(self, slot, reduce):
        """A binding's reduction of a poly source for a mono target ("last", "max", "sum", "mean")"""
        return self.lib.zynmod_binding_reduce(slot, REDUCE[reduce] if isinstance(reduce, str) else int(reduce))

    def offline_expander_midi(self, slot, frame, data, id=0, flags=0, parent=0, zmip=None):
        """An expander input event for the next offline cycle; with a note id, its parent (a MIDI tool's note), ring
        flags (ZYNRING_MIDI_MPE, _MASTER) and its source input (zmip) as a ring record brings them"""
        buf = (ctypes.c_uint8 * len(data))(*data)
        if zmip is not None:
            return self.lib.zynmod_offline_expander_event_src(slot, int(frame), buf, len(data), int(id), int(parent),
                                                              int(flags), int(zmip))
        if parent:
            return self.lib.zynmod_offline_expander_event_parent(slot, int(frame), buf, len(data), int(id),
                                                                 int(parent), int(flags))
        if id or flags:
            return self.lib.zynmod_offline_expander_event(slot, int(frame), buf, len(data), int(id), int(flags))
        return self.lib.zynmod_offline_expander_midi(slot, int(frame), buf, len(data))

    def set_source_repeat(self, zmip, mode):
        """A source input's "Repeated key" override: "chain" (the chain's option), "new_voice" or "retrigger"."""
        self.lib.zynmod_set_source_repeat(int(zmip), REPEAT_MODES[mode] if isinstance(mode, str) else int(mode))

    def get_source_repeat(self, zmip):
        return self.lib.zynmod_get_source_repeat(int(zmip))

    def offline_expander_output(self, slot, n=4096):
        """[(frame, bytes)] an expander sent in the last offline cycle (3 bytes each, padded)"""
        frames = (ctypes.c_uint32 * n)()
        data = (ctypes.c_uint8 * (3 * n))()
        k = self.lib.zynmod_offline_expander_output(slot, frames, data, n)
        return [(frames[i], bytes(data[3 * i:3 * i + 3])) for i in range(max(0, k))]

    def offline_capture_voices(self, slot):
        return self.lib.zynmod_offline_capture_voices(slot)

    def offline_voice_values(self, slot, voice, n):
        buf = (ctypes.c_double * n)()
        k = self.lib.zynmod_offline_source_voice_values(slot, voice, buf, n)
        return list(buf[:max(0, k)])

    def add_midi_in(self):
        """A MIDI input port midi_in_N: the slot, or < 0"""
        return self.lib.zynmod_midi_in()

    def remove_midi_in(self, slot):
        return self.lib.zynmod_midi_in_remove(slot)

    def midi_in_port(self, slot):
        name = self.lib.zynmod_midi_in_port(slot)
        return name.decode() if name else None

    def set_tempo(self, bpm, factor=1.0, beats_per_bar=4):
        """The tempo while the transport has no BBT position or is stopped (zynseq's), its factor"""
        self.lib.zynmod_set_tempo(float(bpm), float(factor), int(beats_per_bar))

    def transport(self):
        tp = Transport()
        self.lib.zynmod_transport_info(ctypes.byref(tp))
        return {name: getattr(tp, name) for name, _ in Transport._fields_}

    # Fast paths

    def set_base(self, tgt, value):
        self.lib.zynmod_set_base(tgt, float(value))

    def get_base(self, tgt):
        return self.lib.zynmod_get_base(tgt)

    def set_depth(self, binding, depth):
        self.lib.zynmod_set_depth(binding, float(depth))

    def get_depth(self, binding):
        return self.lib.zynmod_get_depth(binding)

    # Monitor, stats

    def monitor_sources(self, reset=True):
        """{slot: MonSource} of the sources (min/max since the last read with reset)"""
        buf = (MonSource * MAX_SOURCES)()
        n = self.lib.zynmod_monitor_sources(buf, MAX_SOURCES, 1 if reset else 0)
        return {buf[i].slot: buf[i] for i in range(n)}

    def monitor_targets(self):
        buf = (MonTarget * MAX_TARGETS)()
        n = self.lib.zynmod_monitor_targets(buf, MAX_TARGETS)
        return {buf[i].slot: buf[i] for i in range(n)}

    def set_monitor_interval(self, frames):
        self.lib.zynmod_set_monitor_interval(int(frames))

    def stats(self):
        st = Stats()
        self.lib.zynmod_get_stats(ctypes.byref(st))
        res = {name: getattr(st, name) for name, _ in Stats._fields_ if name not in ("reserved", "cb_hist")}
        res["cb_hist"] = list(st.cb_hist)
        return res

    def reset_stats(self):
        self.lib.zynmod_reset_stats()

    # Offline mode (tests)

    def offline_source(self, slot, n):
        return self.lib.zynmod_offline_source_buffer(slot), n

    def offline_process(self, nframes):
        return self.lib.zynmod_offline_process(nframes)

    def offline_midi(self, slot, frame, data, id=0):
        """A MIDI event (bytes) at a frame of the next offline cycle (with its note id)"""
        buf = (ctypes.c_uint8 * len(data))(*data)
        if id:
            return self.lib.zynmod_offline_midi_id(slot, int(frame), buf, len(data), int(id))
        return self.lib.zynmod_offline_midi(slot, int(frame), buf, len(data))

    def offline_transport(self, state, bar=1, beat=1, tick=0.0, bpm=120.0, beats_per_bar=4, ticks_per_beat=1920):
        """The transport the next offline cycles see (state: 1 rolling, 0 stopped, -1 none)"""
        return self.lib.zynmod_offline_transport(int(state), int(bar), int(beat), float(tick), float(bpm),
                                                 float(beats_per_bar), float(ticks_per_beat))

    def offline_values(self, slot, n):
        """A source's normalised values of the last offline cycle (a list)"""
        buf = (ctypes.c_double * n)()
        k = self.lib.zynmod_offline_source_values(slot, buf, n)
        return list(buf[:max(0, k)])


def alloc_run(lib, kind, voices, options, events, max_out=4096, ids=None):
    """The C allocator alone: events [(status, d1, d2)], their note ids (ids: a list, 0 none; None: none has
    one) => [dict(kind, voice, note, velocity, legato, chan, value, steal, rvel, dim, id, x)]"""
    n = len(events)
    buf = (ctypes.c_uint8 * max(1, 3 * n))(*[b for e in events for b in e])
    idbuf = (ctypes.c_uint32 * max(1, n))(*ids) if ids is not None else None
    out = (VoiceEventC * max_out)()
    k = lib.zynmod_alloc_run(int(kind), int(voices), int(options), buf, idbuf, n,
                             ctypes.cast(out, ctypes.POINTER(ctypes.c_uint8)), max_out)
    return [{name: getattr(out[i], name) for name, _ in VoiceEventC._fields_} for i in range(k)]


def evaluate(lib, zmap, base, bindings):
    """The C maths for one target: bindings [(raw source value, Range, depth, curve, mode, lo, hi)]"""
    n = len(bindings)
    dbl_n = ctypes.c_double * max(n, 1)
    int_n = ctypes.c_int32 * max(n, 1)
    src = dbl_n(*[b[0] for b in bindings])
    ranges = (Range * max(n, 1))(*[b[1] for b in bindings])
    depth = dbl_n(*[b[2] for b in bindings])
    curve = int_n(*[CURVES[b[3]] for b in bindings])
    mode = int_n(*[MODES[b[4]] for b in bindings])
    lo = dbl_n(*[b[5] for b in bindings])
    hi = dbl_n(*[b[6] for b in bindings])
    return lib.zynmod_eval(ctypes.byref(zmap), float(base), n, src, ranges, depth, curve, mode, lo, hi)
