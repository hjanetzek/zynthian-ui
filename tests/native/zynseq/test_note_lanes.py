"""zynseq note lanes (clip lanes, notelanes.h) on the REAL libzynseq.so: per-note curve sets, shared by id.

What they must guarantee:

* a set round-trips through the store (JSON in, JSON out; values clamped, breakpoints sorted, at most 64);
* the player's evaluation (evalNoteLanes) and the editors' (zynlibs/zynseq/notelanes.py) agree;
* pattern operations keep a note's curves: addNote over it (duration), transpose, copy / paste, pattern copy,
  undo / redo, setNoteData with the id Python read (and only with a live id);
* a group edit points several notes at one set;
* the pattern JSON (getState / setState / setPattern) carries them: event entry 15 and "noteLanes", sets shared
  within a pattern stay shared;
* unused sets are freed by the collection (after one collection of grace), used ones never.
"""

import ctypes
import importlib.util
import json
import random
import time
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native, pytest.mark.jack]

A, B = 980, 981
KEY = 256 * 12 * 96   # MAX_STEPS_PATTERN: event key = note * KEY + step

u8, u32, flt = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_float
SIGNATURES = {
    "getNoteLanesId": (u32, [u32, u8]),
    "setNoteLanesId": (ctypes.c_bool, [u32, u8, u32]),
    "setNoteLanesIdList": (u32, [u32, ctypes.POINTER(u32), u32]),
    "addNoteLanesJson": (ctypes.c_int64, [ctypes.c_char_p]),
    "getNoteLanesJson": (ctypes.c_void_p, [u32]),
    "evalNoteLanes": (flt, [u32, u8, flt, flt]),
    "getPatternLanesJson": (ctypes.c_void_p, [u32]),
    "setPatternLanesJson": (ctypes.c_bool, [u32, ctypes.c_char_p]),
    "patternHasNoteLanes": (ctypes.c_bool, [u32]),
    "collectNoteLanes": (None, []),
    "getNoteLanesCount": (u32, []),
    "getNoteLanesRetired": (u32, []),
    "getNoteLanesBytes": (u32, []),
    "freeState": (None, [ctypes.c_void_p]),
    "getNoteData": (ctypes.c_int32, [u32, u8, ctypes.c_void_p, ctypes.c_bool]),
    "setNoteData": (ctypes.c_int32, [u32, u8, ctypes.c_void_p]),
    "copyPatternBuffer": (u32, [u32, u32, u32, u8, u8, ctypes.c_bool]),
    "pastePatternBuffer": (None, [u32, ctypes.c_int32, flt, ctypes.c_int8, ctypes.c_bool]),
}


def _load_notelanes():
    path = Path(__file__).resolve().parents[3] / "zynlibs" / "zynseq" / "notelanes.py"
    spec = importlib.util.spec_from_file_location("notelanes", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


nl = _load_notelanes()


class EventData(ctypes.Structure):
    """zynseq.py event_data (StepEvent, packed)"""
    _pack_ = 1
    _fields_ = [("position", ctypes.c_uint32), ("offset", ctypes.c_float), ("duration", ctypes.c_float),
                ("command", ctypes.c_uint8), ("val1_start", ctypes.c_uint8), ("val2_start", ctypes.c_uint8),
                ("val1_end", ctypes.c_uint8), ("val2_end", ctypes.c_uint8), ("stut_speed", ctypes.c_uint8),
                ("stut_velfx", ctypes.c_uint8), ("stut_ramp", ctypes.c_uint8), ("play_freq", ctypes.c_uint8),
                ("stut_freq", ctypes.c_uint8), ("play_chance", ctypes.c_float), ("stut_chance", ctypes.c_float),
                ("lanes", ctypes.c_uint32)]


@pytest.fixture
def lib(seq):
    for name, (restype, argtypes) in SIGNATURES.items():
        func = getattr(seq, name)
        func.restype = restype
        func.argtypes = argtypes
    seq.selectPattern(A)
    seq.clearNotes()
    return seq


def take(lib, ptr):
    try:
        return ctypes.string_at(ptr).decode()
    finally:
        lib.freeState(ptr)


def lanes(*per_lane, stretch=()):
    out = {"lanes": []}
    for i in range(4):
        pts = per_lane[i] if i < len(per_lane) else []
        out["lanes"].append({"stretch": i in stretch, "points": [list(p) for p in pts]})
    return out


RISE = lanes([(0.0, 0, 1, 0), (2.0, 65535, 1, 0)])
SWELL = lanes([(0.0, 0, 2, 60), (1.0, 65535, 2, -60), (2.0, 10000, 1, 0)], [(0.0, 30000, 0, 0)])


def add(lib, obj):
    return lib.addNoteLanesJson(json.dumps(obj).encode())


def get(lib, id):
    return json.loads(take(lib, lib.getNoteLanesJson(id)))


def patn(lib, pattern):
    return json.loads(lib.getState())["patns"][str(pattern)]


def keys(*notes):
    arr = (u32 * len(notes))(*(n * KEY + s for s, n in notes))
    return arr, len(notes)


# --- the store ------------------------------------------------------------------------------------------------
def test_set_round_trips_through_the_store(lib):
    id = add(lib, SWELL)
    assert id > 0
    got = get(lib, id)
    assert got["id"] == id
    assert got["lanes"] == SWELL["lanes"]


def test_set_is_cleaned_on_the_way_in(lib):
    raw = {"lanes": [{"points": [[2.0, 70000, 1], [0.0, -5, 9, 300], [1.0, 1000]]}, [[0.5, 7]]]}
    got = get(lib, add(lib, raw))
    assert got["lanes"][0]["points"] == [[0.0, 0, 1, 127], [1.0, 1000, 1, 0], [2.0, 65535, 1, 0]]
    assert got["lanes"][1]["points"] == [[0.5, 7, 1, 0]]   # a lane given as its points array


def test_at_most_64_breakpoints(lib):
    got = get(lib, add(lib, lanes([(i * 0.1, i, 1, 0) for i in range(100)])))
    assert len(got["lanes"][0]["points"]) == 64


def test_a_set_without_breakpoints_is_none(lib):
    assert add(lib, lanes()) == 0
    assert add(lib, None) == 0
    assert lib.addNoteLanesJson(b"{not json") == -1


def test_evaluation_matches_the_python_model(lib):
    rng = random.Random(3)
    for _ in range(40):
        pts = sorted({round(rng.uniform(0, 8), 2) for _ in range(rng.randint(1, 8))})
        lane = [(p, rng.randint(0, 65535), rng.randint(0, 2), rng.randint(-127, 127)) for p in pts]
        stretch = (0,) if rng.random() < 0.3 else ()
        obj = lanes(lane, stretch=stretch)
        id = add(lib, obj)
        dur = rng.uniform(0.5, 8)
        for _ in range(30):
            pos = rng.uniform(-1, 10)
            want = nl.note_lane_value(obj["lanes"][0], pos, dur)
            assert lib.evalNoteLanes(id, 0, pos, dur) == pytest.approx(want, abs=2e-4)
        assert lib.evalNoteLanes(id, 1, 1.0, dur) == -1.0   # an empty lane


def test_shapes(lib):
    id = add(lib, lanes([(0, 0, 0, 0), (1, 65535, 1, 0), (2, 0, 2, 100), (3, 65535, 1, 0)]))
    assert lib.evalNoteLanes(id, 0, 0.5, 4) == 0.0                         # step: holds
    assert lib.evalNoteLanes(id, 0, 1.5, 4) == pytest.approx(0.5, abs=1e-4)   # linear
    assert lib.evalNoteLanes(id, 0, 2.5, 4) > 0.5                          # curve +: fast start (rising seg)
    assert lib.evalNoteLanes(id, 0, 9.0, 4) == 1.0                         # after the last: holds


def test_stretched_lane_follows_the_duration(lib):
    id = add(lib, lanes([(0, 0, 1, 0), (1, 65535, 1, 0)], stretch=(0,)))
    assert lib.evalNoteLanes(id, 0, 1.0, 2.0) == pytest.approx(0.5, abs=1e-4)
    assert lib.evalNoteLanes(id, 0, 2.0, 4.0) == pytest.approx(0.5, abs=1e-4)


# --- notes and pattern operations -----------------------------------------------------------------------------
def test_note_gets_and_loses_its_set(lib):
    lib.addNote(0, 60, 100, 2.0, 0.0)
    id = add(lib, RISE)
    assert lib.setNoteLanesId(0, 60, id)
    assert lib.getNoteLanesId(0, 60) == id
    assert lib.patternHasNoteLanes(A)
    ev = EventData()
    assert lib.getNoteData(0, 60, ctypes.byref(ev), False) >= 0
    assert ev.lanes == id
    assert lib.setNoteLanesId(0, 60, 0)
    assert lib.getNoteLanesId(0, 60) == 0
    assert not lib.patternHasNoteLanes(A)


def test_invalid_id_or_missing_note_is_refused(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    assert not lib.setNoteLanesId(0, 60, 16000)    # never added
    assert not lib.setNoteLanesId(1, 60, add(lib, RISE))   # no note there


def test_group_edit_shares_one_set(lib):
    for s, n in ((0, 60), (2, 64), (4, 67)):
        lib.addNote(s, n, 100, 1.0, 0.0)
    id = add(lib, SWELL)
    arr, n = keys((0, 60), (4, 67), (9, 70))
    assert lib.setNoteLanesIdList(id, arr, n) == 2
    assert lib.getNoteLanesId(0, 60) == lib.getNoteLanesId(4, 67) == id
    assert lib.getNoteLanesId(2, 64) == 0


def test_duration_change_and_transpose_keep_the_curves(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    id = add(lib, RISE)
    lib.setNoteLanesId(0, 60, id)
    lib.addNote(0, 60, 100, 3.0, 0.0)      # addNote over the note: its settings stay (Pattern::addEvent)
    assert lib.getNoteLanesId(0, 60) == id
    lib.transpose(5)
    assert lib.getNoteLanesId(0, 65) == id


def test_copy_paste_and_pattern_copy_keep_the_curves(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    id = add(lib, RISE)
    lib.setNoteLanesId(0, 60, id)
    assert lib.copyPatternBuffer(A, 0, 0, 60, 60, False) == 1
    lib.pastePatternBuffer(A, 4, 0.0, 2, False)
    assert lib.getNoteLanesId(4, 62) == id
    lib.copyPattern(A, B)
    lib.selectPattern(B)
    assert lib.getNoteLanesId(0, 60) == id and lib.getNoteLanesId(4, 62) == id


def test_undo_redo_restore_the_curves(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    lib.savePatternSnapshot()
    id1 = add(lib, RISE)
    lib.setNoteLanesId(0, 60, id1)
    lib.savePatternSnapshot()
    id2 = add(lib, SWELL)
    lib.setNoteLanesId(0, 60, id2)
    lib.savePatternSnapshot()
    assert lib.undoPattern() and lib.getNoteLanesId(0, 60) == id1
    assert lib.undoPattern() and lib.getNoteLanesId(0, 60) == 0
    assert lib.redoPattern() and lib.redoPattern() and lib.getNoteLanesId(0, 60) == id2


def test_set_note_data_carries_a_live_id_only(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    id = add(lib, RISE)
    lib.setNoteLanesId(0, 60, id)
    ev = EventData()
    lib.getNoteData(0, 60, ctypes.byref(ev), False)
    # The editors' "put a note back": remove, add, set its data
    lib.removeNote(0, 60)
    lib.addNote(0, 60, 100, 1.0, 0.0)
    assert lib.setNoteData(0, 60, ctypes.byref(ev)) >= 0
    assert lib.getNoteLanesId(0, 60) == id
    ev.lanes = 16001                     # not a set
    lib.setNoteData(0, 60, ctypes.byref(ev))
    assert lib.getNoteLanesId(0, 60) == id


# --- pattern JSON ----------------------------------------------------------------------------------------------
def test_pattern_json_carries_the_curves(lib):
    for s, n in ((0, 60), (2, 64), (4, 67)):
        lib.addNote(s, n, 100, 1.0, 0.0)
    id1, id2 = add(lib, SWELL), add(lib, RISE)
    arr, n = keys((0, 60), (4, 67))
    lib.setNoteLanesIdList(id1, arr, n)
    lib.setNoteLanesId(2, 64, id2)
    p = patn(lib, A)
    ev = {e[4]: e for e in p["events"]}
    assert len(ev[60]) == len(ev[67]) == len(ev[64]) == 16
    assert ev[60][15] == ev[67][15] != ev[64][15]
    nlj = p["noteLanes"]
    assert nlj["version"] == 1 and nlj["polyPressure"] is True
    assert [d["name"] for d in nlj["lanes"]] == ["Pressure", "Lane 2", "Lane 3", "Lane 4"]
    assert nlj["sets"][str(ev[60][15])]["lanes"] == SWELL["lanes"]
    assert nlj["sets"][str(ev[64][15])]["lanes"] == RISE["lanes"]
    # setPattern / setState: the same JSON back, the group still shared
    lib.setPattern(B, json.dumps(p).encode())
    assert patn(lib, B) == p
    lib.selectPattern(B)
    assert lib.getNoteLanesId(0, 60) == lib.getNoteLanesId(4, 67) != lib.getNoteLanesId(2, 64)
    state = json.loads(lib.getState())
    assert lib.setState(json.dumps(state).encode())
    assert patn(lib, A) == p


def test_pattern_without_curves_writes_no_lanes(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    p = patn(lib, A)
    assert "noteLanes" not in p and len(p["events"][0]) == 15


def test_lane_definitions(lib):
    defs = json.loads(take(lib, lib.getPatternLanesJson(A)))
    assert defs["polyPressure"] is True and defs["lanes"][0] == {"name": "Pressure", "bipolar": False, "rest": 0}
    defs["polyPressure"] = False
    defs["lanes"][1] = {"name": "Bend", "bipolar": True, "rest": 32768}
    assert lib.setPatternLanesJson(A, json.dumps(defs).encode())
    assert json.loads(take(lib, lib.getPatternLanesJson(A))) == defs
    lib.addNote(0, 60, 100, 1.0, 0.0)
    p = patn(lib, A)   # defined lanes are written even without curves
    assert p["noteLanes"]["lanes"][1]["name"] == "Bend" and p["noteLanes"]["sets"] == {}
    lib.copyPattern(A, B)
    assert json.loads(take(lib, lib.getPatternLanesJson(B))) == defs


def test_unknown_set_id_in_a_file_loads_as_no_curves(lib):
    p = {"events": [[0, 0.0, 1.0, 0x90, 60, 60, 100, 0, 0, 0, 0, 100, 1, 100, 1, 7]],
         "noteLanes": {"version": 1, "sets": {}}}
    lib.setPattern(A, json.dumps(p).encode())
    assert lib.getNoteLanesId(0, 60) == 0


# --- collection ------------------------------------------------------------------------------------------------
def test_unused_sets_are_freed_used_ones_kept(lib):
    lib.collectNoteLanes()
    lib.collectNoteLanes()
    lib.collectNoteLanes()
    base = lib.getNoteLanesCount()
    lib.addNote(0, 60, 100, 1.0, 0.0)
    used = add(lib, RISE)
    lib.setNoteLanesId(0, 60, used)
    unused = [add(lib, SWELL) for _ in range(5)]
    assert lib.getNoteLanesCount() == base + 6
    lib.collectNoteLanes()                 # grace: found unused once
    assert lib.getNoteLanesCount() == base + 6
    assert get(lib, unused[0])["id"] == unused[0]
    lib.collectNoteLanes()                 # out of the table
    assert lib.getNoteLanesCount() == base + 1
    assert all(get(lib, u) is None for u in unused)
    assert get(lib, used)["lanes"] == RISE["lanes"]
    # jackd runs zynseq's callback: the epoch moves on, the next collection frees them
    time.sleep(0.05)
    lib.collectNoteLanes()
    assert lib.getNoteLanesRetired() == 0


def test_undo_history_keeps_sets_alive(lib):
    lib.addNote(0, 60, 100, 1.0, 0.0)
    lib.savePatternSnapshot()
    id = add(lib, RISE)
    lib.setNoteLanesId(0, 60, id)
    lib.savePatternSnapshot()
    lib.setNoteLanesId(0, 60, 0)
    lib.savePatternSnapshot()
    for _ in range(3):
        lib.collectNoteLanes()
    assert get(lib, id) is not None
    assert lib.undoPattern() and lib.getNoteLanesId(0, 60) == id


# --- steps per beat: the curves keep their time in beats ------------------------------------------------------
def _curve_in_beats(lib, id, spb, dur, beats=(0.0, 0.1, 0.25, 0.4, 0.5, 0.75, 1.0, 1.3, 2.0)):
    return [lib.evalNoteLanes(id, lane, b * spb, dur) for lane in range(2) for b in beats]


@pytest.mark.parametrize("spb_from, spb_to", [(4, 8), (8, 3)])
def test_steps_per_beat_change_scales_the_curves(lib, spb_from, spb_to):
    lib.setStepsPerBeat(spb_from)
    step = spb_from                                       # one beat in: an exact step after the change too
    lib.addNote(0, 60, 100, 2.0, 0.0)
    lib.addNote(step, 64, 100, 2.0, 0.0)
    lib.addNote(0, 67, 100, 2.0, 0.0)
    shared = add(lib, SWELL)
    arr, n = keys((0, 60), (step, 64))
    assert lib.setNoteLanesIdList(shared, arr, n) == 2
    mixed = add(lib, lanes([(0.0, 0, 1, 0), (1.5, 65535, 1, 0)], [(0.0, 0, 1, 0), (1.0, 65535, 1, 0)],
                           stretch=(1,)))
    lib.setNoteLanesId(0, 67, mixed)
    before = {i: _curve_in_beats(lib, i, spb_from, 2.0) for i in (shared, mixed)}

    lib.setStepsPerBeat(spb_to)
    scale = spb_to / spb_from
    new_step = int(step * scale)
    dur = 2.0 * scale
    new_shared = lib.getNoteLanesId(0, 60)
    assert new_shared not in (0, shared)
    assert lib.getNoteLanesId(new_step, 64) == new_shared          # shared sets stay shared
    new_mixed = lib.getNoteLanesId(0, 67)
    assert new_mixed not in (0, shared, mixed, new_shared)
    for old, new in ((shared, new_shared), (mixed, new_mixed)):
        assert _curve_in_beats(lib, new, spb_to, dur) == pytest.approx(before[old], abs=2e-4)
    # step-based positions scaled, the stretch lane as it was; the old sets unchanged (immutable)
    got = get(lib, new_mixed)["lanes"]
    assert [p[0] for p in got[0]["points"]] == pytest.approx([0.0, 1.5 * scale])
    assert got[1] == {"stretch": True, "points": [[0.0, 0, 1, 0], [1.0, 65535, 1, 0]]}
    assert get(lib, shared)["lanes"] == SWELL["lanes"]
    lib.setStepsPerBeat(4)


@pytest.mark.parametrize("spb_from, spb_to", [(4, 8), (8, 4)])
def test_paste_between_steps_per_beat_scales_the_curves(lib, spb_from, spb_to):
    """A note pasted into a pattern at other steps per beat (Pattern::pastePattern) gets its curves scaled as
    setStepsPerBeat() does (scaleNoteLanes): the same curve in beats; notes sharing a set share the new one"""
    lib.setStepsPerBeat(spb_from)
    lib.addNote(0, 60, 100, 2.0, 0.0)
    lib.addNote(spb_from, 64, 100, 2.0, 0.0)
    shared = add(lib, SWELL)
    arr, n = keys((0, 60), (spb_from, 64))
    assert lib.setNoteLanesIdList(shared, arr, n) == 2
    before = _curve_in_beats(lib, shared, spb_from, 2.0)
    assert lib.copyPatternBuffer(A, 0, lib.getSteps() - 1, 0, 127, False) == 2
    lib.selectPattern(B)
    lib.clearNotes()
    lib.setStepsPerBeat(spb_to)
    lib.pastePatternBuffer(B, 0, 0.0, 0, True)
    scale = spb_to / spb_from
    new = lib.getNoteLanesId(0, 60)
    assert new not in (0, shared)
    assert lib.getNoteLanesId(spb_to, 64) == new
    assert lib.getNoteDuration(0, 60) == pytest.approx(2.0 * scale)
    assert _curve_in_beats(lib, new, spb_to, 2.0 * scale) == pytest.approx(before, abs=2e-4)
    assert get(lib, shared)["lanes"] == SWELL["lanes"]          # the buffer's set unchanged
    lib.setStepsPerBeat(4)
    lib.selectPattern(A)
    lib.setStepsPerBeat(4)


def test_paste_at_the_same_steps_per_beat_keeps_the_set(lib):
    lib.addNote(0, 60, 100, 2.0, 0.0)
    id = add(lib, RISE)
    lib.setNoteLanesId(0, 60, id)
    assert lib.copyPatternBuffer(A, 0, 0, 60, 60, False) == 1
    lib.selectPattern(B)
    lib.clearNotes()
    lib.pastePatternBuffer(B, 2, 0.0, 0, True)
    assert lib.getNoteLanesId(2, 60) == id
    lib.selectPattern(A)


def test_steps_per_beat_change_keeps_stretch_only_sets(lib):
    lib.setStepsPerBeat(4)
    lib.addNote(0, 60, 100, 2.0, 0.0)
    id = add(lib, lanes([(0.0, 0, 1, 0), (1.0, 65535, 1, 0)], stretch=(0,)))
    lib.setNoteLanesId(0, 60, id)
    lib.setStepsPerBeat(8)
    assert lib.getNoteLanesId(0, 60) == id
    assert lib.evalNoteLanes(id, 0, 2.0, 4.0) == pytest.approx(0.5, abs=1e-4)   # half the (scaled) note
    lib.setStepsPerBeat(4)


def test_steps_per_beat_change_undo_and_collection(lib):
    lib.setStepsPerBeat(4)
    lib.addNote(0, 60, 100, 2.0, 0.0)
    old = add(lib, RISE)
    lib.setNoteLanesId(0, 60, old)
    assert lib.copyPatternBuffer(A, 0, 0, 60, 60, False) == 1    # the paste buffer holds the old set
    lib.setStepsPerBeat(8)
    lib.resetPatternSnapshots()                                  # as the editors do after the change
    new = lib.getNoteLanesId(0, 60)
    assert get(lib, new)["lanes"][0]["points"] == [[0.0, 0, 1, 0], [4.0, 65535, 1, 0]]
    lib.setNoteLanesId(0, 60, 0)
    lib.savePatternSnapshot()
    for _ in range(3):
        lib.collectNoteLanes()
    assert get(lib, new) is not None and get(lib, old) is not None   # undo history, paste buffer
    assert lib.undoPattern() and lib.getNoteLanesId(0, 60) == new
    assert lib.redoPattern() and lib.getNoteLanesId(0, 60) == 0
    lib.setStepsPerBeat(4)
