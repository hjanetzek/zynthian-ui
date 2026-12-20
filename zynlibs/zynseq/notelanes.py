"""Note lanes (clip lanes, notelanes.h): the curve sets' constants and evaluation, as libzynseq's (notelanes.cpp).
No dependencies: shared by zynseq.py, the editors and the tests."""

import math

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
