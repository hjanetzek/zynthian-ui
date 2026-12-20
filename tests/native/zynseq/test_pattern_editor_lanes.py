"""The Qt pattern editor's note lanes (PatternLanes, zynqt/screens/pattern_lanes.py) on the REAL libzynseq.so:
drawing on the focused note, group edits (one shared set), breakpoints by touch and encoders, presets, stretch,
undo, the editor's own note operations (transpose in the overlay, copy / paste) keeping the curves."""

import ctypes
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pem = pytest.importorskip("zynqt.screens.pattern_editor")
from zynlibs.zynseq import notelanes as nl  # noqa: E402
from zynlibs.zynseq import zynseq as zs  # noqa: E402

pytestmark = [pytest.mark.native, pytest.mark.jack]

u8, u32, i8, i32, flt, boolean = (ctypes.c_uint8, ctypes.c_uint32, ctypes.c_int8, ctypes.c_int32, ctypes.c_float,
                                  ctypes.c_bool)
EV = ctypes.POINTER(zs.event_data)
SIGNATURES = {
    "getEventDataAt": (i32, [u32, EV]),
    "getBufferEventDataAt": (i32, [u32, EV]),
    "getNoteData": (i32, [u32, u8, EV, boolean]),
    "setNoteData": (i32, [u32, u8, EV]),
    "copyPatternBuffer": (u32, [u32, u32, u32, u8, u8, boolean]),
    "pastePatternBuffer": (None, [u32, i32, flt, i8, boolean]),
    "redoPattern": (boolean, []),
    "resetPatternSnapshots": (None, []),
}
PATTERN = 985


@pytest.fixture
def pe(seq):
    for name, (res, args) in SIGNATURES.items():
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args
    nl.declare(seq)
    QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    seq.setPattern(PATTERN, b'{"beats": 4, "events": []}')
    seq.selectPattern(PATTERN)
    for step, note, dur in ((0, 60, 2.0), (4, 64, 2.0), (8, 67, 4.0)):
        seq.addNote(step, note, 100, dur, 0.0)
    seq.resetPatternSnapshots()
    infos, menus = [], []
    ui = SimpleNamespace(state_manager=SimpleNamespace(zynseq=SimpleNamespace(libseq=seq, scene=0)),
                         show_info=infos.append, _layout_mode="daw", alt_mode=False,
                         show_options=lambda title, opts, sel=0: menus.append(opts), infos=infos, menus=menus)
    p = pem.PatternEditor(ui)
    p._shown = True
    p.pattern = PATTERN
    p.keymap = [{"note": n} for n in range(128)]
    p._ctrl = lambda n: n
    p._reload_events()
    p.set_lanes_mode(True)
    return p


def lanes_of(p, step, note):
    return nl.get_set(p.libseq, p.libseq.getNoteLanesId(step, note))


def focus(p, step, note):
    p.setCursor(step, note)


def test_draw_on_the_focused_note(pe):
    focus(pe, 0, 60)
    assert pe.note_lanes.anchor == 0.0 and pe.note_lanes.focusDuration == 2.0
    stroke = [[i / 10, i / 20] for i in range(21)]          # a straight ramp 0 -> 1 over 2 steps
    pe.note_lanes.draw(stroke)
    s = lanes_of(pe, 0, 60)
    pts = s["lanes"][0]["points"]
    assert len(pts) == 2                                     # simplified to its ends
    assert pts[0][:2] == [0.0, 0] and pts[-1][:2] == [2.0, 65535]
    assert lanes_of(pe, 4, 64) is None                       # only the focused note
    ev = {e["row"]: e for e in pe.events}
    assert ev[60]["lanes"] and not ev[64]["lanes"]
    (curve,) = pe.note_lanes.curves
    assert curve["focus"] and curve["points"][0] == [0.0, 0.0] and curve["points"][-1][1] == 1.0


def test_stroke_replaces_only_its_range(pe):
    focus(pe, 0, 60)
    pe.note_lanes.preset("rise")
    pe.note_lanes.draw([[0.5, 0.2], [1.0, 0.2]])
    pts = lanes_of(pe, 0, 60)["lanes"][0]["points"]
    assert [p[0] for p in pts] == [0.0, 0.5, 1.0, 2.0]


def test_group_edit_shares_one_set(pe):
    pe.selectRect(0, 60, 4, 64, False)
    assert pe.note_lanes.targetCount == 2
    pe.note_lanes.preset("swell")
    a, b = pe.libseq.getNoteLanesId(0, 60), pe.libseq.getNoteLanesId(4, 64)
    assert a == b != 0
    assert pe.libseq.getNoteLanesId(8, 67) == 0
    assert len(pe.note_lanes.curves) == 2
    # one edit later, still one set
    pe.note_lanes.addPoint(1.5, 0.25)
    assert pe.libseq.getNoteLanesId(0, 60) == pe.libseq.getNoteLanesId(4, 64) not in (0, a)


def test_breakpoints_by_touch(pe):
    focus(pe, 8, 67)
    lanes = pe.note_lanes
    lanes.addPoint(0.0, 0.0)
    lanes.addPoint(2.0, 1.0)
    assert [b[:2] for b in lanes.breakpoints] == [[0.0, 0.0], [2.0, 1.0]]
    assert lanes.pointIndex == 1
    lanes.movePoint(1, 3.0, 0.5)                              # a drag: live, one undo step at the end
    lanes.movePoint(1, 3.5, 0.75)
    lanes.pointDone()
    assert lanes.breakpoints[1][0] == 3.5 and abs(lanes.breakpoints[1][1] - 0.75) < 1e-4
    lanes.removePoint(0)
    assert len(lanes.breakpoints) == 1
    pe.undo()
    assert len(lanes.breakpoints) == 2 and lanes.breakpoints[1][0] == 3.5
    pe.undo()                                                 # the whole drag in one step
    assert lanes.breakpoints[1][0] == 2.0


def test_encoders(pe):
    focus(pe, 0, 60)
    lanes = pe.note_lanes
    pe.zynpot(0, 1)                                           # knob 0: lane 2
    assert lanes.laneIndex == 1
    pe.switch_select("S")                                     # SELECT: a breakpoint (at 0, the middle)
    assert [b[0] for b in lanes.breakpoints] == [0.0] and lanes.breakpoints[0][1] == pytest.approx(0.5, abs=1e-4)
    pe.switch_select("S")                                     # the next one a step later
    assert [b[0] for b in lanes.breakpoints] == [0.0, 1.0] and lanes.pointIndex == 1
    pe.zynpot(1, 2)                                           # knob 1: time, quarter steps
    pe.zynpot(2, 16)                                          # knob 2: value
    b = lanes.breakpoints[1]
    assert b[0] == 1.5 and abs(b[1] - (0.5 + 16 / 128)) < 1e-3
    pe.switch_select("B")                                     # bold: the segment's shape linear -> curve
    assert lanes.breakpoints[1][2] == nl.NOTE_LANE_SHAPE_CURVE
    pe.zynpot(3, -1)                                          # knob 3: the previous breakpoint
    assert lanes.pointIndex == 0
    pe.zynpot(3, -1)                                          # ... past the first: no previous note
    pe.zynpot(3, 1)
    pe.zynpot(3, 1)                                           # past the last: the next note
    assert pe.note_lanes.anchor == 4.0 and lanes.pointIndex == -1   # (it has no breakpoint on lane 2)
    assert lanes_of(pe, 0, 60)["lanes"][1]["points"][1][0] == 1.5
    assert pe.knobHints(0, False) == ["lane", "time", "value", "point"]


def test_stretch_keeps_the_curve(pe):
    focus(pe, 8, 67)
    pe.note_lanes.preset("rise")
    before = pe.note_lanes.curves[-1]["points"]
    pe.note_lanes.toggle_stretch()
    s = lanes_of(pe, 8, 67)
    assert s["lanes"][0]["stretch"] and s["lanes"][0]["points"][-1][0] == 1.0
    after = pe.note_lanes.curves[-1]["points"]
    assert [round(v, 4) for _, v in before] == [round(v, 4) for _, v in after]
    # the note made longer: the stretched curve follows
    pe.libseq.addNote(8, 67, 100, 8.0, 0.0)
    assert abs(pe.libseq.evalNoteLanes(pe.libseq.getNoteLanesId(8, 67), 0, 8.0, 8.0) - 1.0) < 1e-4


def test_clear_lane_and_all(pe):
    focus(pe, 0, 60)
    pe.note_lanes.preset("rise")
    pe.note_lanes.setLane(1)
    pe.note_lanes.preset("fall")
    pe.note_lanes.clear_lane()
    s = lanes_of(pe, 0, 60)
    assert s["lanes"][0]["points"] and not s["lanes"][1]["points"]
    pe.note_lanes.clear_all()
    assert pe.libseq.getNoteLanesId(0, 60) == 0


def test_note_operations_keep_the_curves(pe):
    focus(pe, 0, 60)
    pe.note_lanes.preset("swell")
    id = pe.libseq.getNoteLanesId(0, 60)
    # the note edit overlay's transpose
    pe.selectRect(0, 60, 0, 60, False)
    pe.editSelection()
    pe.noteEditNudge("transpose", 1)
    pe.noteEditNudge("transpose", 1)
    pe.noteEditClose(True)
    assert pe.libseq.getNoteLanesId(0, 62) == id
    # copy and paste
    pe.clearSelection()
    pe.selectRect(0, 62, 0, 62, False)
    pe.copyBlock(False)
    pe.pasteAt(12, 70)
    assert pe.libseq.getNoteLanesId(12, 70) == id


def test_menu_and_lane_settings(pe):
    focus(pe, 0, 60)
    pe.lanesMenu()
    opts = pe.ui.menus[-1]
    labels = [o[0] for o in opts]
    assert labels[1:6] == ["Rise", "Fall", "Swell", "Vibrato", "Flat"]
    next(o for o in opts if o[0] == "Vibrato")[1]()
    assert len(lanes_of(pe, 0, 60)["lanes"][0]["points"]) > 4
    next(o for o in pe.ui.menus[-1] if "poly pressure" in o[0])[1]()
    assert nl.get_defs(pe.libseq, PATTERN)["polyPressure"] is False
    assert "poly pressure" not in pe.note_lanes.laneTitle


def test_lanes_and_cc_mode_exclude_each_other(pe):
    pe.ui.notify_screen = lambda: None
    pe.toggleCcMode()
    assert pe.cc_mode and not pe.lanes_mode
    pe.toggleLanesMode()
    assert pe.lanes_mode and not pe.cc_mode
