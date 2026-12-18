"""The Qt pattern editor's selection and note edit overlay on the REAL libzynseq.so: copying a set of
notes that isn't a rectangle (copyPatternBuffer takes rectangles: the other notes are taken out and
put back with their settings), and the overlay's per-opening undo snapshot (Cancel: snapshot +
undo back to where it opened; OK: one undo step). tests/unit/test_qt_pattern_editor_selection.py
has the rest on a fake."""

import ctypes
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pem = pytest.importorskip("zynqt.screens.pattern_editor")
from zynlibs.zynseq import zynseq as zs  # noqa: E402

pytestmark = [pytest.mark.native, pytest.mark.jack]

u8, u32, i8, i32, flt, boolean = (ctypes.c_uint8, ctypes.c_uint32, ctypes.c_int8, ctypes.c_int32, ctypes.c_float,
                                  ctypes.c_bool)
EV = ctypes.POINTER(zs.event_data)
SIGNATURES = {
    "getEventDataAt": (i32, [u32, EV]),
    "getBufferEventDataAt": (i32, [u32, EV]),
    "setNoteData": (i32, [u32, u8, EV]),
    "copyPatternBuffer": (u32, [u32, u32, u32, u8, u8, boolean]),
    "pastePatternBuffer": (None, [u32, i32, flt, i8, boolean]),
    "setNoteStutterSpeed": (None, [u32, u8, u8]),
    "setNotePlayChance": (None, [u32, u8, flt]),
    "redoPattern": (boolean, []),
    "resetPatternSnapshots": (None, []),
}
PATTERN = 990


@pytest.fixture
def pe(seq):
    for name, (res, args) in SIGNATURES.items():
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args
    QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    seq.setPattern(PATTERN, b'{"beats": 4, "events": []}')
    seq.selectPattern(PATTERN)
    for step, note, vel in ((0, 60, 100), (2, 62, 80), (4, 64, 60)):
        seq.addNote(step, note, vel, 1.0, 0.0)
    seq.setNoteStutterSpeed(2, 62, 3)
    seq.setNotePlayChance(2, 62, 0.5)
    seq.resetPatternSnapshots()
    infos = []
    ui = SimpleNamespace(state_manager=SimpleNamespace(zynseq=SimpleNamespace(libseq=seq, scene=0)),
                         show_info=infos.append, _layout_mode="daw")
    p = pem.PatternEditor(ui)
    p._shown = True
    p.pattern = PATTERN
    p.keymap = [{"note": n} for n in range(128)]
    p._reload_events()
    return p


def notes(p):
    p._reload_events()
    return {(e.position, e.val1_start): e for e in p._events}


def test_copy_skips_the_unselected_note_in_between(pe):
    pe.toggleSelectMode()
    pe.toggleSelected(0, 60)
    pe.toggleSelected(4, 64)
    pe.copyBlock(False)
    assert sorted((e["step"], e["row"]) for e in pe.copyEvents) == [(0, 60), (4, 64)]
    n = notes(pe)
    assert set(n) == {(0, 60), (2, 62), (4, 64)}
    assert n[(2, 62)].stut_speed == 3 and abs(n[(2, 62)].play_chance - 0.5) < 1e-6 and n[(2, 62)].val2_start == 80
    pe.pasteAt(8, 70)
    assert {(8, 70), (12, 74)} <= set(notes(pe)) and (10, 72) not in notes(pe)


def test_cut_takes_only_the_selected_notes(pe):
    pe.toggleSelectMode()
    pe.toggleSelected(0, 60)
    pe.toggleSelected(4, 64)
    pe.copyBlock(True)
    assert set(notes(pe)) == {(2, 62)} and notes(pe)[(2, 62)].stut_speed == 3
    pe.undo()
    assert set(notes(pe)) == {(0, 60), (2, 62), (4, 64)}


def test_overlay_cancel_and_ok(pe):
    pe.selectRect(0, 60, 2, 62, False)
    pe.editSelection()
    pe.noteEditSet("velocity", 30)
    pe.noteEditNudge("transpose", 1)
    pe.noteEditSet("duration", 2.0)
    assert set(notes(pe)) == {(0, 61), (2, 63), (4, 64)}
    pe.noteEditClose(False)
    n = notes(pe)
    assert set(n) == {(0, 60), (2, 62), (4, 64)} and n[(0, 60)].val2_start == 100 and n[(2, 62)].duration == 1.0
    assert n[(2, 62)].stut_speed == 3
    pe.editSelection()
    pe.noteEditSet("velocity", 30)
    pe.noteEditSet("duration", 2.0)
    pe.noteEditClose(True)
    n = notes(pe)
    assert n[(0, 60)].val2_start == 30 and n[(2, 62)].duration == 2.0 and n[(2, 62)].stut_speed == 3
    pe.undo()                                          # one step: before the overlay
    n = notes(pe)
    assert n[(0, 60)].val2_start == 100 and n[(2, 62)].duration == 1.0
