"""The lane recording worker (zynlibs/zynseq/lanerecord.py) without libzynseq: capture records in, curve sets out
through a fake ops object; the thinning; the worker's value sampling and listeners."""

import math

from zynlibs.zynseq import lanerecord as lr
from zynlibs.zynseq import notelanes


class FakeOps:
    def __init__(self, notes=()):
        self.defs = {}
        self.sets = {}          # (pattern, step, note): lanes
        self.notes = list(notes)
        self.snapshots = []

    def get_defs(self, pattern):
        import copy
        return copy.deepcopy(self.defs.get(pattern, {}))

    def set_defs(self, pattern, defs):
        import copy
        self.defs[pattern] = copy.deepcopy(defs)
        return True

    def note_set(self, pattern, step, note):
        return self.sets.get((pattern, step, note))

    def set_note_set(self, pattern, step, note, lanes):
        self.sets[(pattern, step, note)] = lanes
        return True

    def pattern_notes(self, pattern):
        return self.notes

    def snapshot(self, pattern):
        self.snapshots.append(pattern)


def rec(type, **kw):
    r = lr.LaneCapture()
    r.type = type
    for k, v in kw.items():
        setattr(r, k, v)
    return r


def note(id, n, samples, step=2, duration=4.0, mpe=False, pattern=1):
    out = [rec(lr.CAP_NOTE_ON, id=id, note=n, pattern=pattern, flags=lr.FLAG_MPE if mpe else 0)]
    out += [rec(lr.CAP_SAMPLE, id=id, lane=lane, value=v, pos=p) for lane, p, v in samples]
    out.append(rec(lr.CAP_NOTE_OFF, id=id, note=n, pattern=pattern, step=step, duration=duration))
    return out


def test_a_note_gets_its_curve_at_its_end():
    ops = FakeOps()
    r = lr.LaneRecorder(ops)
    r.feed(note(1, 60, [(0, 0.0, 0), (0, 1.0, 30000), (0, 2.0, 65535)]))
    lane = ops.sets[(1, 2, 60)]["lanes"][0]
    # samples a step apart hold their values (a knob left still between them)
    assert [round(notelanes.note_lane_value(lane, x, 4.0) * 65535) for x in (0.5, 1.5, 2.5)] == [0, 30000, 65535]


def test_no_movement_no_curve_but_an_mpe_note_away_from_rest_keeps_it():
    ops = FakeOps()
    r = lr.LaneRecorder(ops)
    r.feed(note(1, 60, [(1, 0.0, 5000)]))
    assert (1, 2, 60) not in ops.sets
    r.feed(note(2, 62, [(lr.KIND_FLAG | lr.KIND_PITCH, 0.0, 40000)], mpe=True))
    lanes = ops.sets[(1, 2, 62)]["lanes"]
    pitch = [i for i, d in enumerate(ops.defs[1]["lanes"]) if d["name"] == "Pitch"][0]
    assert lanes[pitch]["points"][0][1] == 40000
    r.feed(note(3, 64, [(lr.KIND_FLAG | lr.KIND_PITCH, 0.0, 32768)], mpe=True))
    assert (1, 2, 64) not in ops.sets      # at the rest value: nothing


def test_kind_lanes_use_a_named_lane_else_the_first_free_one():
    ops = FakeOps()
    ops.defs[1] = {"lanes": [{"name": "Pressure", "rest": 0}, {"name": "Lane 2", "source": {"type": "cc", "cc": 1}},
                             {"name": "Lane 3"}, {"name": "Lane 4"}]}
    r = lr.LaneRecorder(ops)
    assert r.kind_lane(1, lr.KIND_PRESSURE) == 0
    assert r.kind_lane(1, lr.KIND_PITCH) == 2               # lane 2 is armed: not free
    assert ops.defs[1]["lanes"][2]["bipolar"] and ops.defs[1]["lanes"][2]["range"] == 48
    assert r.kind_lane(1, lr.KIND_TIMBRE) == 3
    assert ops.defs[1]["lanes"][3]["rest"] == lr.REST_TIMBRE
    assert r.kind_lane(1, lr.KIND_PITCH) == 2               # found by its name now
    ops.defs[2] = {"lanes": [{"name": f"Taken {i}"} for i in range(4)]}
    r.defs = {}
    r.feed(note(9, 60, [(lr.KIND_FLAG | lr.KIND_TIMBRE, 0.0, 1000), (lr.KIND_FLAG | lr.KIND_TIMBRE, 1.0, 9000)],
                mpe=True, pattern=2))
    assert r.stats["dropped_kinds"] == 1


def test_cancelled_notes_leave_nothing():
    ops = FakeOps()
    r = lr.LaneRecorder(ops)
    r.feed([rec(lr.CAP_NOTE_ON, id=4, note=60, pattern=1), rec(lr.CAP_SAMPLE, id=4, lane=0, value=9, pos=0.5),
            rec(lr.CAP_CANCEL, id=4)])
    assert not r.notes and not ops.sets


def pos(p, pattern=1, flags=lr.FLAG_OVERDUB, mode=0):
    return rec(lr.CAP_POS, pattern=pattern, pos=p, step=16, flags=flags, value=mode)


def overdub(mode):
    # two notes sounding together: 60 from 2 (4 steps), 64 from 3 (4 steps)
    ops = FakeOps(notes=[(2.0, 4.0, 2, 60), (3.0, 4.0, 3, 64)])
    ops.sets[(1, 2, 60)] = {"lanes": [{"stretch": False, "points": []},
                                      {"stretch": False, "points": [[0.0, 10000, 1, 0], [4.0, 10000, 1, 0]]},
                                      {"stretch": False, "points": []}, {"stretch": False, "points": []}]}
    r = lr.LaneRecorder(ops)
    recs = [pos(0.0, mode=mode)]
    for i in range(10):
        p = 3.5 + i * 0.2
        recs += [pos(p, mode=mode), rec(lr.CAP_OVERDUB, pattern=1, lane=1, value=int(65535 * i / 9), pos=p)]
    recs += [pos(8.0, mode=mode)]
    r.feed(recs, now=0.0)
    return ops, r


def test_overdub_newest_replaces_from_the_first_movement():
    ops, r = overdub(0)
    assert (1, 3, 64) in ops.sets and r.stats["punched"] == 1
    old = ops.sets[(1, 2, 60)]["lanes"][1]
    assert notelanes.note_lane_value(old, 3.0, 4.0) == 10000 / 65535      # 60 not touched (not the newest)
    new = ops.sets[(1, 3, 64)]["lanes"][1]
    assert abs(notelanes.note_lane_value(new, 0.5, 4.0) - 0.0) < 1e-3
    assert abs(notelanes.note_lane_value(new, 2.3, 4.0) - 1.0) < 1e-3
    r.feed([pos(1.0)], now=0.1)                     # the loop: one undo step for the pass
    assert ops.snapshots == [1]


def test_overdub_all_keeps_the_old_curve_before_the_first_movement():
    ops, r = overdub(1)
    lane = ops.sets[(1, 2, 60)]["lanes"][1]
    assert abs(notelanes.note_lane_value(lane, 1.0, 4.0) - 10000 / 65535) < 1e-4   # before 1.5: the old curve
    assert abs(notelanes.note_lane_value(lane, 1.49, 4.0) - 10000 / 65535) < 1e-3
    assert abs(notelanes.note_lane_value(lane, 3.5, 4.0) - 1.0) < 1e-3
    assert (1, 3, 64) in ops.sets


def test_a_pass_ends_when_the_position_records_stop():
    ops, r = overdub(0)
    r.idle(now=0.1)
    assert ops.snapshots == []
    r.idle(now=1.0)
    assert ops.snapshots == [1] and r.pass_pattern is None


def test_learn_arms_the_lane():
    ops = FakeOps()
    r = lr.LaneRecorder(ops)
    r.feed([rec(lr.CAP_LEARN, pattern=1, lane=2, flags=lr.SRC_CC, note=11, chan=3)])
    assert ops.defs[1]["lanes"][2]["source"] == {"type": "cc", "cc": 11, "chan": 3, "zmip": -1}
    assert lr.source_label(ops.defs[1]["lanes"][2]["source"]) == "CC 11 (ch 4)"
    assert lr.source_label({"type": "poly"}) == "poly pressure"
    assert lr.source_label({"type": "value", "slot": 2}) == "knob 2"
    assert lr.source_label(None) == "—"


def test_thinning_is_within_the_tolerance_of_every_sample():
    samples = [(i / 100, 0.5 + 0.4 * math.sin(i / 100 * math.pi)) for i in range(401)]
    pts = lr.thin(samples)
    assert len(pts) <= notelanes.NOTE_LANE_MAX_POINTS
    lane = {"stretch": False, "points": pts}
    err = max(abs(notelanes.note_lane_value(lane, p, 4.0) - v) for p, v in samples)
    assert err <= lr.TOLERANCE + 1e-4


def test_sparse_samples_hold_their_value():
    pts = lr.thin([(0.0, 0.2), (2.0, 0.8)])
    lane = {"stretch": False, "points": pts}
    assert abs(notelanes.note_lane_value(lane, 1.9, 4.0) - 0.2) < 1e-3
    assert abs(notelanes.note_lane_value(lane, 2.0, 4.0) - 0.8) < 1e-3


class FakeLib:
    def __init__(self, batches):
        self.batches = list(batches)
        self.pushed = []

    def pushLaneValue(self, slot, value):
        self.pushed.append((slot, value))
        return True

    def readLaneCapture(self, addr, n):
        import ctypes
        if not self.batches:
            return 0
        recs = self.batches.pop(0)
        buf = (lr.LaneCapture * n).from_address(addr)
        for i, r in enumerate(recs):
            ctypes.memmove(ctypes.addressof(buf[i]), ctypes.addressof(r), ctypes.sizeof(r))
        return len(recs)


def test_the_worker_samples_values_and_tells_listeners():
    lib = FakeLib([note(1, 60, [(0, 0.0, 0), (0, 1.0, 65535)])])
    w = lr.LaneRecordWorker(lib)
    w.recorder.ops = FakeOps()
    seen = []
    w.listeners.append(lambda rec: seen.append(rec.stats["sets"]))
    w.set_value(lr.VALUE_TOUCH, 0.5)
    assert w.tick(now=0.0)
    assert lib.pushed == [(lr.VALUE_TOUCH, 32768)] and seen == [1]
    w.tick(now=0.01)
    assert lib.pushed == [(lr.VALUE_TOUCH, 32768)]          # unchanged: not pushed again
