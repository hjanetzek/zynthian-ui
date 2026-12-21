"""Lane recording (clip lanes B5, libzynseq's lanerecord.h): the worker that turns what zynseq's process callback
captured into the notes' curve sets.

The callback keeps a tracker per held note while a pattern records and writes capture records (LaneCapture) into
a lock-free ring: a note's start, its samples (lane or MPE kind, value, steps from its start), its end (the note
was added to the pattern: step, note) or its cancel; overdub samples (the sequence position, lane, value); a
position record per cycle; a learned source. The worker (one thread, LaneRecordWorker) reads them at 100 Hz:

- at a note's end it thins each lane's samples (Ramer-Douglas-Peucker by the value error, 1/512 of the range)
  into breakpoints and gives the note one new curve set;
- MPE kinds (pitch, pressure, timbre of an MPE device's member channel) go to the lane named after the kind, else
  the first unused default lane, whose definition it creates ("Pitch" bipolar at the centre, 48 semitones;
  "Pressure"; "Timbre" at 64);
- overdub: a lane's samples go to the sounding note (the newest, or all of them: the pattern's record mode) and
  replace its curve from the first movement on, written when the note ends;
- one undo step per pass (the pattern's loop, or the end of recording / punching): a pattern snapshot;
- it samples the external values (the touch slider, encoders: set_value) at 100 Hz into the callback's value
  ring, which stamps them with the sequence position of their JACK frame.

LaneRecorder is the pure part (records in, library calls out through an ops object), tested without libzynseq."""

import ctypes
import logging
import threading
import time

from zynlibs.zynseq import notelanes

# Capture record types (lanerecord.h LANE_CAP_*)
CAP_NOTE_ON = 1
CAP_SAMPLE = 2
CAP_NOTE_OFF = 3
CAP_CANCEL = 4
CAP_OVERDUB = 5
CAP_POS = 6
CAP_LEARN = 7

FLAG_MPE = 0x01
FLAG_RECORDING = 0x02
FLAG_OVERDUB = 0x04

KIND_FLAG = 0x80
KIND_PITCH = 1
KIND_PRESSURE = 2
KIND_TIMBRE = 3

# Lane sources (notelanes.h NOTE_LANE_SRC_*) as the lane definitions' JSON names them
SRC_NONE, SRC_POLY, SRC_CHANPRESS, SRC_BEND, SRC_CC, SRC_VALUE = range(6)
SOURCE_NAMES = ("none", "poly", "chanpress", "bend", "cc", "value")

# External value slots (LANE_VALUE_*)
VALUE_TOUCH = 0
VALUE_ENCODER = 1       # 1..4: encoders 0..3
VALUE_ZM = 8

TOLERANCE = 1.0 / 512
HOLD_GAP = 0.25         # steps: samples further apart hold their value (a step), closer ones are joined by lines
HOLD_EDGE = 1.0 / 480   # steps: a held value ends a tick before the next sample
VALUE_MAX = notelanes.NOTE_LANE_VALUE_MAX
REST_TIMBRE = (64 * 65535 + 63) // 127     # CC74 64, as the callback converts 7-bit values

KIND_DEFS = {
    KIND_PITCH: {"name": "Pitch", "bipolar": True, "rest": 32768, "range": 48},
    KIND_PRESSURE: {"name": "Pressure", "bipolar": False, "rest": 0},
    KIND_TIMBRE: {"name": "Timbre", "bipolar": False, "rest": REST_TIMBRE},
}


class LaneCapture(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("type", ctypes.c_uint8), ("lane", ctypes.c_uint8), ("note", ctypes.c_uint8), ("flags", ctypes.c_uint8),
                ("zmip", ctypes.c_uint8), ("chan", ctypes.c_uint8), ("value", ctypes.c_uint16),
                ("id", ctypes.c_uint32), ("pattern", ctypes.c_uint32), ("step", ctypes.c_uint32),
                ("pos", ctypes.c_float), ("duration", ctypes.c_float), ("frame", ctypes.c_uint32)]


assert ctypes.sizeof(LaneCapture) == 32


def declare(libseq):
    """ctypes declarations of libzynseq's lane recording API"""
    c = ctypes
    for name, res, args in (
            ("getPatternNoteLanesId", c.c_uint32, [c.c_uint32, c.c_uint32, c.c_uint8]),
            ("setPatternNoteLanesId", c.c_bool, [c.c_uint32, c.c_uint32, c.c_uint8, c.c_uint32]),
            ("setLaneOverdub", None, [c.c_bool]),
            ("isLaneOverdub", c.c_bool, []),
            ("setLaneLearn", None, [c.c_int]),
            ("getLaneLearn", c.c_int, []),
            ("setLaneBendRanges", None, [c.c_uint8, c.c_uint8]),
            ("getLaneHeld", c.c_uint32, []),
            ("setLaneCaptureReader", None, [c.c_bool]),
            ("readLaneCapture", c.c_uint32, [c.c_void_p, c.c_uint32]),
            ("getLaneCaptureInfo", None, [c.POINTER(c.c_uint32), c.POINTER(c.c_uint32)]),
            ("getLaneFrameTime", c.c_uint32, []),
            ("pushLaneValue", c.c_bool, [c.c_uint8, c.c_uint16])):
        f = getattr(libseq, name)
        f.restype, f.argtypes = res, args


def source_label(src):
    """A lane source (the definitions' "source" dict, or None) as text: "poly pressure", "CC 1 (ch 2)", ..."""
    if not src or src.get("type", "none") == "none":
        return "—"
    t = src["type"]
    where = []
    if t in ("cc", "chanpress", "bend"):
        if src.get("chan", -1) >= 0:
            where.append(f"ch {src['chan'] + 1}")
        if src.get("zmip", -1) >= 0:
            where.append(f"in {src['zmip']}")
    extra = f" ({', '.join(where)})" if where else ""
    if t == "poly":
        return "poly pressure"
    if t == "chanpress":
        return "channel pressure" + extra
    if t == "bend":
        return "pitch bend" + extra
    if t == "cc":
        return f"CC {src.get('cc', 0)}" + extra
    if t == "value":
        slot = src.get("slot", 0)
        if slot == VALUE_TOUCH:
            return "lane slider"
        if VALUE_ENCODER <= slot < VALUE_ENCODER + 4:
            return f"knob {slot - VALUE_ENCODER + 1}"
        return f"value {slot}"
    return t


def simplify_vertical(pts, tol=TOLERANCE, max_points=notelanes.NOTE_LANE_MAX_POINTS):
    """Ramer-Douglas-Peucker on [(pos, value 0..1)] (sorted, unique positions) by the VERTICAL distance (the value
    error of the linear curve at each sample): every sample within tol of the result. At most max_points (the
    tolerance doubles until they fit). Returns (points, the tolerance used)"""
    if len(pts) <= 2:
        return list(pts), tol

    def rdp(lo, hi, eps, keep):
        stack = [(lo, hi)]
        while stack:
            lo, hi = stack.pop()
            x1, y1 = pts[lo]
            x2, y2 = pts[hi]
            span = (x2 - x1) or 1e-12
            best, idx = -1.0, -1
            for i in range(lo + 1, hi):
                x, y = pts[i]
                d = abs(y - (y1 + (y2 - y1) * (x - x1) / span))
                if d > best:
                    best, idx = d, i
            if best > eps:
                keep.add(idx)
                stack.append((lo, idx))
                stack.append((idx, hi))

    eps = tol
    while True:
        keep = {0, len(pts) - 1}
        rdp(0, len(pts) - 1, eps, keep)
        if len(keep) <= max_points:
            return [pts[i] for i in sorted(keep)], eps
        eps *= 1.25


def thin(samples, tol=TOLERANCE):
    """Samples [(steps, value 0..1)] (in order) -> breakpoints [[pos, value 0..65535, linear, 0]]: one value per
    position (the last), thinned within tol of the samples (simplify_vertical)"""
    by_pos = {}
    for p, v in samples:
        by_pos[round(float(p), 5)] = min(1.0, max(0.0, v))
    pts = sorted(by_pos.items())
    # A sample is the value from its position on: after a gap (a knob left still, the worker's sparse values)
    # the previous value holds until just before it, instead of a ramp across the gap
    held = []
    for i, (p, v) in enumerate(pts):
        if i and p - pts[i - 1][0] > HOLD_GAP and v != pts[i - 1][1]:
            held.append((p - HOLD_EDGE, pts[i - 1][1]))
        held.append((p, v))
    simple, _ = simplify_vertical(held, tol)
    return [[round(p, 4), int(round(v * VALUE_MAX)), notelanes.NOTE_LANE_SHAPE_LINEAR, 0] for p, v in simple]


class LibOps:
    """The library calls LaneRecorder makes (libzynseq, declared by notelanes.declare and declare)"""

    def __init__(self, libseq):
        self.lib = libseq

    def get_defs(self, pattern):
        return notelanes.get_defs(self.lib, pattern)

    def set_defs(self, pattern, defs):
        return notelanes.set_defs(self.lib, pattern, defs)

    def note_set(self, pattern, step, note):
        return notelanes.get_set(self.lib, self.lib.getPatternNoteLanesId(pattern, step, note))

    def set_note_set(self, pattern, step, note, lanes):
        id = notelanes.add_set(self.lib, lanes)
        if id is None:
            logging.warning("lane recording: the curve store is full")
            return False
        return bool(self.lib.setPatternNoteLanesId(pattern, step, note, id))

    def pattern_notes(self, pattern):
        """[(start in steps incl. offset, duration, step, note)] of a pattern's notes"""
        import json
        ptr = self.lib.getPatternState(pattern)
        if not ptr:
            return []
        try:
            # (zynseq.py declares it c_void_p: freed here; a c_char_p declaration gives bytes)
            raw = notelanes._take(self.lib, ptr) if isinstance(ptr, int) else ptr
            state = json.loads(raw)
        except Exception:
            return []
        return [(e[0] + e[1], e[2], e[0], e[4]) for e in state.get("events", []) if e[3] == 0x90]

    def snapshot(self, pattern):
        if self.lib.getPatternIndex() == pattern:
            self.lib.savePatternSnapshot()


class LaneRecorder:
    """Capture records in (feed), curve sets out (through ops)"""

    def __init__(self, ops, tol=TOLERANCE):
        self.ops = ops
        self.tol = tol
        self.notes = {}         # id: {"note", "mpe", "samples": {lane code: [(pos, v)]}}
        self.punches = {}       # (pattern, step, note): {"start", "duration", "lanes": {lane: [(steps, v)]}}
        self.defs = {}          # pattern: definitions (cache)
        self.pattern_cache = {}  # pattern: its notes (overdub, read once per pass)
        self.pass_pattern = None
        self.last_pos = None
        self.last_flags = 0
        self.mode = 0           # 0 newest, 1 all (the POS record's)
        self.wrote = set()      # patterns written in this pass
        self.last_pos_time = 0.0
        self.learned = None     # (lane, source) of the last learn, for the UI
        self.stats = {"notes": 0, "sets": 0, "punched": 0, "dropped_kinds": 0, "passes": 0}

    # ---- definitions ----

    def _defs(self, pattern):
        if pattern not in self.defs:
            d = self.ops.get_defs(pattern) or {}
            lanes = d.get("lanes") or []
            while len(lanes) < notelanes.NOTE_LANES:
                lanes.append({"name": f"Lane {len(lanes) + 1}", "bipolar": False, "rest": 0})
            d["lanes"] = lanes
            self.defs[pattern] = d
        return self.defs[pattern]

    def kind_lane(self, pattern, kind):
        """The lane of an MPE kind: the lane named after it, else the first unused default lane (its definition
        created), None if there is none"""
        d = self._defs(pattern)
        want = KIND_DEFS[kind]
        for i, ld in enumerate(d["lanes"]):
            if ld.get("name") == want["name"]:
                return i
        for i, ld in enumerate(d["lanes"]):
            src = ld.get("source") or {}
            if ld.get("name") == f"Lane {i + 1}" and src.get("type", "none") == "none" and not ld.get("rest"):
                ld.update({k: v for k, v in want.items()})
                self.ops.set_defs(pattern, d)
                return i
        return None

    # ---- records ----

    def feed(self, records, now=None):
        for r in records:
            t = r.type
            if t == CAP_NOTE_ON:
                self.notes[r.id] = {"note": r.note, "mpe": bool(r.flags & FLAG_MPE), "samples": {}}
            elif t == CAP_SAMPLE:
                n = self.notes.get(r.id)
                if n is not None:
                    n["samples"].setdefault(r.lane, []).append((r.pos, r.value / VALUE_MAX))
            elif t == CAP_CANCEL:
                self.notes.pop(r.id, None)
            elif t == CAP_NOTE_OFF:
                n = self.notes.pop(r.id, None)
                if n is not None:
                    self._note_done(r.pattern, r.step, r.note, r.duration, n)
            elif t == CAP_OVERDUB:
                self._overdub(r.pattern, r.lane, r.pos, r.value / VALUE_MAX)
            elif t == CAP_POS:
                self._pos(r.pattern, r.pos, r.step, r.flags, r.value)
                self.last_pos_time = time.monotonic() if now is None else now
            elif t == CAP_LEARN:
                self._learn(r)

    def idle(self, now=None, timeout=0.3):
        """No position record for a while (recording or punching stopped): the pass ends"""
        now = time.monotonic() if now is None else now
        if self.pass_pattern is not None and now - self.last_pos_time > timeout:
            self.end_pass()

    def end_pass(self):
        for key in list(self.punches):
            self._punch_done(key)
        for pattern in self.wrote:
            self.ops.snapshot(pattern)
        if self.wrote:
            self.stats["passes"] += 1
        self.wrote = set()
        self.pattern_cache = {}
        self.defs = {}
        self.pass_pattern = None
        self.last_pos = None
        self.last_flags = 0

    def _pos(self, pattern, pos, steps, flags, mode):
        if self.pass_pattern is not None and (pattern != self.pass_pattern or flags != self.last_flags
                                              or (self.last_pos is not None and pos < self.last_pos - 1e-3)):
            self.end_pass()
        self.pass_pattern = pattern
        self.last_flags = flags
        self.last_pos = pos
        self.mode = mode
        # Punched notes that ended
        for key in [k for k, p in self.punches.items() if k[0] == pattern and p["start"] + p["duration"] <= pos]:
            self._punch_done(key)

    def _learn(self, r):
        lane = r.lane
        if not 0 <= lane < notelanes.NOTE_LANES:
            return
        src = {"type": SOURCE_NAMES[r.flags] if r.flags < len(SOURCE_NAMES) else "none"}
        if r.flags == SRC_CC:
            src["cc"] = r.note
        src["chan"] = r.chan
        src["zmip"] = -1
        d = self._defs(r.pattern)
        d["lanes"][lane]["source"] = src
        self.ops.set_defs(r.pattern, d)
        self.learned = (r.pattern, lane, src)

    def _note_done(self, pattern, step, note, duration, n):
        self.stats["notes"] += 1
        lanes = None
        d = self._defs(pattern)
        for code, samples in n["samples"].items():
            if code & KIND_FLAG:
                lane = self.kind_lane(pattern, code & 3)
                if lane is None:
                    self.stats["dropped_kinds"] += 1
                    continue
            else:
                lane = code
            values = {round(v * VALUE_MAX) for _, v in samples}
            rest = d["lanes"][lane].get("rest", 0)
            # No movement: no curve (an MPE note held away from the rest value keeps it)
            if len(values) == 1 and (not n["mpe"] or next(iter(values)) == rest):
                continue
            if lanes is None:
                lanes = notelanes.copy_set(self.ops.note_set(pattern, step, note))
            lanes["lanes"][lane] = {"stretch": False, "points": thin(samples, self.tol)}
        if lanes is not None and self.ops.set_note_set(pattern, step, note, lanes):
            self.stats["sets"] += 1
            self.wrote.add(pattern)

    # ---- overdub ----

    def _overdub(self, pattern, lane, pos, value):
        if pattern not in self.pattern_cache:
            self.pattern_cache[pattern] = self.ops.pattern_notes(pattern)
        sounding = [n for n in self.pattern_cache[pattern] if n[0] <= pos < n[0] + n[1]]
        if not sounding:
            return
        if self.mode == 0:
            sounding = [max(sounding, key=lambda n: (n[0], n[3]))]
        for start, duration, step, note in sounding:
            p = self.punches.setdefault((pattern, step, note), {"start": start, "duration": duration, "lanes": {}})
            p["lanes"].setdefault(lane, []).append((pos - start, value))

    def _punch_done(self, key):
        p = self.punches.pop(key)
        pattern, step, note = key
        lanes = notelanes.copy_set(self.ops.note_set(pattern, step, note))
        for lane, samples in p["lanes"].items():
            old = lanes["lanes"][lane]
            stretch = old["stretch"]
            dur = p["duration"] or 1.0
            p0 = samples[0][0]
            new = thin(samples, self.tol)
            keep = []
            if old["points"]:
                k = dur if stretch else 1.0
                keep = [list(q) for q in old["points"] if q[0] * k < p0 - 1e-3]
                before = notelanes.note_lane_value(old, p0 - 1e-3, dur)
                if before is not None and p0 > 1e-3:
                    keep.append([round((p0 - 1e-3) / k, 4), int(round(before * VALUE_MAX)), notelanes.NOTE_LANE_SHAPE_LINEAR, 0])
                if stretch:
                    new = [[round(q[0] / dur, 4)] + q[1:] for q in new]
            points = keep + new
            if len(points) > notelanes.NOTE_LANE_MAX_POINTS:
                points = points[-notelanes.NOTE_LANE_MAX_POINTS:]
            lanes["lanes"][lane] = {"stretch": stretch, "points": points}
        if self.ops.set_note_set(pattern, step, note, lanes):
            self.stats["punched"] += 1
            self.wrote.add(pattern)


class LaneRecordWorker(threading.Thread):
    """The worker thread: reads the capture ring, samples the external values, at 100 Hz (20 Hz while idle)"""

    BATCH = 512

    def __init__(self, libseq, period=0.01):
        super().__init__(name="zynseq lane recording", daemon=True)
        self.lib = libseq
        self.period = period
        self.recorder = LaneRecorder(LibOps(libseq))
        self.values = {}            # slot: value 0..1 (set by the UI)
        self._sent = {}             # slot: value pushed last
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._buf = (LaneCapture * self.BATCH)()
        self.listeners = []         # callables(recorder): after records changed something (UI refresh)

    def set_value(self, slot, value):
        """An external value (0..1) of a slot (VALUE_*): sampled at the next tick"""
        with self._lock:
            self.values[slot] = min(1.0, max(0.0, float(value)))

    def stop(self):
        self._stop.set()

    def tick(self, now=None):
        """One worker step (the thread's loop; tests call it directly): True if anything was read"""
        with self._lock:
            changed = [(s, v) for s, v in self.values.items() if self._sent.get(s) != v]
        for slot, v in changed:
            if self.lib.pushLaneValue(slot, int(round(v * VALUE_MAX))):
                self._sent[slot] = v
        got = False
        while True:
            n = self.lib.readLaneCapture(ctypes.addressof(self._buf), self.BATCH)
            if not n:
                break
            got = True
            self.recorder.feed(self._buf[:n], now)
            if n < self.BATCH:
                break
        before = (self.recorder.stats["sets"], self.recorder.stats["punched"], self.recorder.learned)
        self.recorder.idle(now)
        if got or before != (self.recorder.stats["sets"], self.recorder.stats["punched"], self.recorder.learned):
            for cb in list(self.listeners):
                try:
                    cb(self.recorder)
                except Exception as e:
                    logging.warning(f"lane recording listener: {e}")
        return got

    def run(self):
        self.lib.setLaneCaptureReader(True)
        try:
            while not self._stop.is_set():
                active = False
                try:
                    active = self.tick() or self.recorder.pass_pattern is not None or bool(self.values)
                except Exception as e:
                    logging.exception(f"lane recording: {e}")
                self._stop.wait(self.period if active else 5 * self.period)
        finally:
            self.lib.setLaneCaptureReader(False)
