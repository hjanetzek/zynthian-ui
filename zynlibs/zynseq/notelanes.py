"""Note lanes (clip lanes, notelanes.h): the curve sets' constants and evaluation, as libzynseq's (notelanes.cpp).
No dependencies: shared by zynseq.py, the editors and the tests."""

import ctypes
import json
import math

# What zynseq.py re-exports (from zynlibs.zynseq.notelanes import *); the rest by notelanes.<name>
__all__ = ["NOTE_LANES", "NOTE_LANE_MAX_POINTS", "NOTE_LANE_VALUE_MAX", "NOTE_LANE_SHAPE_STEP", "NOTE_LANE_SHAPE_LINEAR",
           "NOTE_LANE_SHAPE_CURVE", "note_lane_segment", "note_lane_value", "empty_note_lanes"]

# Note lanes (clip lanes, notelanes.h): per-note curve sets. A set is a dict
#   {"lanes": [{"stretch": bool, "points": [[pos, value, shape, curve], ...]}, ...  (NOTE_LANES)]}
# pos: steps from the note's start (stretch: fraction of its duration), value 0..65535, shape NOTE_LANE_SHAPE_*,
# curve -127..127 (the bend of a curve segment, as the ZM Envelope's -1..1)
NOTE_LANES = 4
NOTE_LANE_MAX_POINTS = 64
NOTE_LANE_VALUE_MAX = 65535
NOTE_LANE_SHAPE_STEP = 0
NOTE_LANE_SHAPE_LINEAR = 1
NOTE_LANE_SHAPE_CURVE = 2
NOTE_LANE_CURVE_K = 6.0


def note_lane_segment(a, b, pos):
    """Value 0..1 of the segment from breakpoint a to b at pos (notelanes.cpp noteLaneSegment)"""
    va, vb = a[1] / NOTE_LANE_VALUE_MAX, b[1] / NOTE_LANE_VALUE_MAX
    span = b[0] - a[0]
    shape = a[2] if len(a) > 2 else NOTE_LANE_SHAPE_LINEAR
    if shape == NOTE_LANE_SHAPE_STEP or span <= 0:
        return vb if pos >= b[0] else va
    x = min(1.0, max(0.0, (pos - a[0]) / span))
    curve = a[3] if len(a) > 3 else 0
    if shape == NOTE_LANE_SHAPE_CURVE and curve:
        c = curve / 127.0
        k = NOTE_LANE_CURVE_K * abs(c)
        den = 1.0 - math.exp(-k)
        if c > 0:
            x = (1.0 - math.exp(-k * x)) / den
        else:
            x = 1.0 - (1.0 - math.exp(-k * (1.0 - x))) / den
    return va + (vb - va) * x


def note_lane_value(lane, steps, duration):
    """Value 0..1 of a lane ({"stretch", "points"}) at steps from the note's start, None without breakpoints
    (NoteLanes::value)"""
    points = lane.get("points") or []
    if not points:
        return None
    pos = steps
    if lane.get("stretch"):
        pos = steps / duration if duration > 0 else 0.0
    if pos <= points[0][0]:
        return points[0][1] / NOTE_LANE_VALUE_MAX
    if pos >= points[-1][0]:
        return points[-1][1] / NOTE_LANE_VALUE_MAX
    i = 1
    while i < len(points) and points[i][0] <= pos:
        i += 1
    return note_lane_segment(points[i - 1], points[i], pos)


def empty_note_lanes():
    return {"lanes": [{"stretch": False, "points": []} for _ in range(NOTE_LANES)]}


# ---- libzynseq's note lane API (zynseq.h), on a loaded library (zynseq.py's libseq or a test's CDLL) ----

def declare(libseq):
    """ctypes declarations of the note lane functions"""
    c = ctypes
    for name, res, args in (
            ("getNoteLanesId", c.c_uint32, [c.c_uint32, c.c_uint8]),
            ("setNoteLanesId", c.c_bool, [c.c_uint32, c.c_uint8, c.c_uint32]),
            ("setNoteLanesIdList", c.c_uint32, [c.c_uint32, c.POINTER(c.c_uint32), c.c_uint32]),
            ("addNoteLanesJson", c.c_int64, [c.c_char_p]),
            ("getNoteLanesJson", c.c_void_p, [c.c_uint32]),
            ("evalNoteLanes", c.c_float, [c.c_uint32, c.c_uint8, c.c_float, c.c_float]),
            ("getPatternLanesJson", c.c_void_p, [c.c_uint32]),
            ("setPatternLanesJson", c.c_bool, [c.c_uint32, c.c_char_p]),
            ("patternHasNoteLanes", c.c_bool, [c.c_uint32]),
            ("collectNoteLanes", None, []),
            ("getNoteLanesCount", c.c_uint32, []),
            ("getNoteLanesRetired", c.c_uint32, []),
            ("getNoteLanesBytes", c.c_uint32, []),
            ("getLaneRing", c.c_void_p, []),
            ("getLaneStaged", c.c_uint32, []),
            ("freeState", None, [c.c_void_p])):
        f = getattr(libseq, name)
        f.restype, f.argtypes = res, args


def _take(libseq, ptr):
    if not ptr:
        return None
    try:
        return ctypes.string_at(ptr).decode("utf-8")
    finally:
        libseq.freeState(ptr)


def add_set(libseq, lanes):
    """Add a curve set (dict) to the store: its id, 0 for none (no breakpoint), None if refused"""
    if not lanes:
        return 0
    id = libseq.addNoteLanesJson(bytes(json.dumps(lanes), "utf-8"))
    return None if id < 0 else int(id)


def get_set(libseq, id):
    """The curve set of an id (a dict with "id"), None for 0 or an unknown id"""
    if not id:
        return None
    return json.loads(_take(libseq, libseq.getNoteLanesJson(id)) or "null")


def apply_set(libseq, keys, id):
    """Point the notes of the event keys (note * MAX_STEPS_PATTERN + step) of the selected pattern at a set
    (0: none). Returns the quantity of notes changed"""
    keys = sorted(keys)
    buf = (ctypes.c_uint32 * max(1, len(keys)))(*keys)
    return libseq.setNoteLanesIdList(id, buf, len(keys))


def get_defs(libseq, pattern):
    """A pattern's lane definitions: {"polyPressure": bool, "lanes": [{"name", "bipolar", "rest"}, ...]}"""
    return json.loads(_take(libseq, libseq.getPatternLanesJson(pattern)) or "{}")


def set_defs(libseq, pattern, defs):
    return bool(libseq.setPatternLanesJson(pattern, bytes(json.dumps(defs), "utf-8")))


# ---- Editing helpers (pure) ----

def copy_set(lanes):
    """A deep copy of a set (or an empty one for None), without "id", NOTE_LANES lanes"""
    out = empty_note_lanes()
    if lanes:
        for i, lane in enumerate((lanes.get("lanes") or [])[:NOTE_LANES]):
            out["lanes"][i] = {"stretch": bool(lane.get("stretch")), "points": [list(p) for p in lane.get("points") or []]}
    return out


def simplify(samples, tol=1.0 / 128, max_points=NOTE_LANE_MAX_POINTS, step_scale=0.25):
    """Ramer-Douglas-Peucker on [[pos, value 0..1], ...] (sorted by pos): the breakpoints of a freehand stroke.
    step_scale: how much a step weighs against the full value range in the distance. At most max_points
    (the tolerance doubles until they fit)."""
    pts = [(float(p), min(1.0, max(0.0, float(v)))) for p, v in samples]
    if len(pts) <= 2:
        return pts

    def rdp(lo, hi, eps, keep):
        x1, y1 = pts[lo][0] * step_scale, pts[lo][1]
        x2, y2 = pts[hi][0] * step_scale, pts[hi][1]
        dx, dy = x2 - x1, y2 - y1
        norm = math.hypot(dx, dy) or 1e-9
        best, idx = -1.0, -1
        for i in range(lo + 1, hi):
            x, y = pts[i][0] * step_scale, pts[i][1]
            d = abs(dy * (x - x1) - dx * (y - y1)) / norm
            if d > best:
                best, idx = d, i
        if best > eps:
            rdp(lo, idx, eps, keep)
            keep.add(idx)
            rdp(idx, hi, eps, keep)

    eps = tol
    while True:
        keep = {0, len(pts) - 1}
        rdp(0, len(pts) - 1, eps, keep)
        if len(keep) <= max_points:
            return [pts[i] for i in sorted(keep)]
        eps *= 2


def merge_stroke(points, stroke):
    """A lane's breakpoints with a stroke's (simplified, [[pos, value 0..1]]) drawn over them: the old ones
    between the stroke's first and last position replaced. Returns the new breakpoints (value 0..65535, linear)"""
    if not stroke:
        return [list(p) for p in points]
    lo, hi = stroke[0][0], stroke[-1][0]
    out = [list(p) for p in points if p[0] < lo or p[0] > hi]
    out += [[round(p, 4), int(round(v * NOTE_LANE_VALUE_MAX)), NOTE_LANE_SHAPE_LINEAR, 0] for p, v in stroke]
    out.sort(key=lambda p: p[0])
    return out[:NOTE_LANE_MAX_POINTS]


def preset_points(name, duration):
    """A shape preset's breakpoints over a note of duration steps: rise, fall, swell, vibrato, flat"""
    d = max(0.25, float(duration))
    v = NOTE_LANE_VALUE_MAX
    if name == "rise":
        return [[0.0, 0, NOTE_LANE_SHAPE_CURVE, 50], [d, v, NOTE_LANE_SHAPE_LINEAR, 0]]
    if name == "fall":
        return [[0.0, v, NOTE_LANE_SHAPE_CURVE, -50], [d, 0, NOTE_LANE_SHAPE_LINEAR, 0]]
    if name == "swell":
        return [[0.0, 0, NOTE_LANE_SHAPE_CURVE, -50], [d / 2, v, NOTE_LANE_SHAPE_CURVE, 50],
                [d, 0, NOTE_LANE_SHAPE_LINEAR, 0]]
    if name == "vibrato":
        # a swing around the middle, a period of 0.5..1 step (about 4-8 Hz at 120 BPM in 16ths), at most 64 points
        half = max(0.25, min(0.5, d / 8))
        # (straight segments: a triangle; the exponential curves can't make a sine's round tops and bottoms both)
        pts, pos, up = [[0.0, v // 2, NOTE_LANE_SHAPE_LINEAR, 0]], half / 2, True
        while pos < d and len(pts) < NOTE_LANE_MAX_POINTS - 1:
            pts.append([round(pos, 4), int(v * (0.8 if up else 0.2)), NOTE_LANE_SHAPE_LINEAR, 0])
            pos += half
            up = not up
        pts.append([d, v // 2, NOTE_LANE_SHAPE_LINEAR, 0])
        return pts
    if name == "flat":
        return [[0.0, v // 2, NOTE_LANE_SHAPE_STEP, 0]]
    raise ValueError(name)


PRESETS = (("rise", "Rise"), ("fall", "Fall"), ("swell", "Swell"), ("vibrato", "Vibrato"), ("flat", "Flat"))


def sample(lane, duration, per_step=16, start=0.0, end=None):
    """[[steps from the note start, value 0..1], ...] of a lane for drawing: from start to end (default: the
    note's end or the last breakpoint, whichever is later); [] without breakpoints"""
    points = lane.get("points") or []
    if not points:
        return []
    k = duration if lane.get("stretch") else 1.0
    last = points[-1][0] * k
    if end is None:
        end = max(duration, last)
    xs = {start, end}
    n = max(2, min(1024, int((end - start) * per_step) + 1))
    xs.update(start + (end - start) * i / (n - 1) for i in range(n))
    for i, p in enumerate(points):
        x = p[0] * k
        if start <= x <= end:
            xs.add(x)
            # the jump at the end of a step (hold) segment
            if i and (points[i - 1][2] if len(points[i - 1]) > 2 else 1) == NOTE_LANE_SHAPE_STEP:
                xs.add(max(start, x - 1e-4))
    out = []
    for x in sorted(xs):
        val = note_lane_value(lane, x, duration)
        out.append([x, val])
    return out
