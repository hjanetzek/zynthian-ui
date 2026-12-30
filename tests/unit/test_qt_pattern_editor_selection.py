"""The pattern editor's selection (a set of notes built from rectangles, taps and the kit's block)
and its note edit overlay (live apply to all notes, mixed values, per-opening undo snapshot, long
press): docs/qt-daw-actions.md "Selecting notes", "Editing notes". On a fake libseq with libzynseq's
note, buffer and snapshot semantics."""

import ctypes
from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pem = pytest.importorskip("zynqt.screens.pattern_editor")
from zynlibs.zynseq import zynseq  # noqa: E402

MAX = zynseq.MAX_STEPS_PATTERN
SETTERS = {"setNoteOffset": "offset", "setNoteStutterSpeed": "stut_speed", "setNoteStutterVelfx": "stut_velfx",
           "setNoteStutterRamp": "stut_ramp", "setNotePlayFreq": "play_freq", "setNotePlayChance": "play_chance",
           "setNoteStutterFreq": "stut_freq", "setNoteStutterChance": "stut_chance"}


def ev_copy(e):
    return zynseq.event_data.from_buffer_copy(e)


def put(dst, src):
    ctypes.memmove(ctypes.addressof(dst), ctypes.addressof(src), ctypes.sizeof(src))


class FakeLibseq:
    """Notes {(step, note): event_data}, the pattern buffer, the snapshots (Pattern's)"""

    def __init__(self, steps=16):
        self.steps = steps
        self.notes = {}
        self.buffer = []
        self.modified = False
        self.snaps, self.pos = [], -1
        self.savePatternSnapshot()

    def __getattr__(self, name):
        if name in SETTERS:
            field = SETTERS[name]
            return lambda step, note, v: setattr(self.notes[(step, note)], field, v)
        return lambda *a: 0

    # snapshots (Pattern::saveSnapshot / undo / redo)
    def savePatternSnapshot(self):
        del self.snaps[self.pos + 1:]
        self.snaps.append({k: ev_copy(v) for k, v in self.notes.items()})
        self.pos = len(self.snaps) - 1

    def _restore(self):
        self.notes = {k: ev_copy(v) for k, v in self.snaps[self.pos].items()}
        self.modified = True
        return True

    def undoPattern(self):
        if self.pos > 0:
            self.pos -= 1
            return self._restore()
        return False

    def redoPattern(self):
        if self.pos < len(self.snaps) - 1:
            self.pos += 1
            return self._restore()
        return False

    def isPatternModified(self):
        m, self.modified = self.modified, False
        return m

    def getSteps(self):
        return self.steps

    def getEventDataAt(self, i, ev):
        items = sorted(self.notes.items())
        if i >= len(items):
            return -1
        put(ev, items[i][1])
        return i

    def getBufferEventDataAt(self, i, ev):
        if i >= len(self.buffer):
            return -1
        put(ev, self.buffer[i])
        return i

    def addNote(self, step, note, vel, dur, offset):
        e = self.notes.get((step, note))
        if e is None:
            e = zynseq.event_data()
            e.set_values(step, offset, dur, zynseq.MIDI_NOTE_ON, note, vel, 0, 0, 0, 0, 0, 1, 1, 1.0, 1.0)
            self.notes[(step, note)] = e
        else:
            e.val2_start, e.duration, e.offset = vel, dur, offset
        self.modified = True
        return True

    def setNoteData(self, step, note, data):
        e = self.notes[(step, note)]
        keep = (e.position, e.offset, e.duration, e.command, e.val1_start)
        put(e, data)
        e.position, e.offset, e.duration, e.command, e.val1_start = keep

    def removeNote(self, step, note):
        self.notes.pop((step, note), None)
        self.modified = True

    def getNoteStart(self, step, note):
        for (p, n), e in self.notes.items():
            if n == note and p <= step < p + max(1, -(-e.duration // 1)):
                return p
        return -1

    def setNoteVelocity(self, step, note, v):
        self.notes[(step, note)].val2_start = v

    def copyPatternBuffer(self, pattern, s1, s2, n1, n2, cut):
        keys = [k for k in sorted(self.notes) if s1 <= k[0] <= s2 and n1 <= k[1] <= n2]
        self.buffer = [ev_copy(self.notes[k]) for k in keys]
        if cut:
            for k in keys:
                del self.notes[k]
        return len(keys)

    def pastePatternBuffer(self, pattern, dstep, doffset, dnote, truncate):
        for e in self.buffer:
            step, note = (e.position + dstep) % self.steps, e.val1_start + dnote
            self.addNote(step, note, e.val2_start, e.duration, e.offset)
            self.setNoteData(step, note, e)


@pytest.fixture
def pe():
    QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    lib = FakeLibseq()
    infos, options = [], []
    ui = SimpleNamespace(state_manager=SimpleNamespace(zynseq=SimpleNamespace(libseq=lib, scene=0)),
                         show_info=infos.append, show_options=lambda t, o, s=0: options.append(t),
                         _layout_mode="daw")
    p = pem.PatternEditor(ui)
    p._shown = True
    p.keymap = [{"note": n} for n in range(128)]
    p.lib, p.infos, p.options = lib, infos, options
    # C4 (60) at 0, D4 (62) at 2, E4 (64) at 4 (velocity 100, 80, 60); a long note G4 (67) at 6 (4 steps)
    for step, note, vel, dur in ((0, 60, 100, 1.0), (2, 62, 80, 1.0), (4, 64, 60, 1.0), (6, 67, 90, 4.0)):
        lib.addNote(step, note, vel, dur, 0.0)
    lib.notes[(2, 62)].stut_speed = 3
    lib.savePatternSnapshot()
    p._reload_events()
    return p


def key(step, note):
    return note * MAX + step


def selected(p):
    return {(e["step"], e["row"]) for e in p.events if e["selected"]}


# --- selection ---------------------------------------------------------------------------------

def test_rectangles_add_and_remove_notes(pe):
    pe.toggleSelectMode()
    assert pe.selectMode and pe.block == []           # touch: no block at the cursor
    pe.selectRect(0, 59, 2, 63, False)                # C4, D4
    assert pe.selected_events == {key(0, 60), key(2, 62)}
    pe.selectRect(4, 64, 4, 64, False)                # + E4
    assert pe.selectedCount == 3
    pe.selectRect(1, 61, 3, 62, True)                 # − D4
    assert pe.selected_events == {key(0, 60), key(4, 64)}
    assert selected(pe) == {(0, 60), (4, 64)}


def test_a_rectangle_takes_notes_it_overlaps(pe):
    pe.selectRect(8, 67, 9, 67, False)                # the long G4 from step 6 covers 8, 9
    assert pe.selected_events == {key(6, 67)}


def test_a_tap_toggles_a_note_and_clear_empties(pe):
    pe.toggleSelectMode()
    assert pe.toggleSelected(7, 67) is True           # inside the long note: its start
    assert pe.selected_events == {key(6, 67)}
    assert pe.toggleSelected(5, 50) is False          # no note
    pe.toggleSelected(0, 60)
    pe.toggleSelected(6, 67)
    assert pe.selected_events == {key(0, 60)}
    pe.clearSelection()
    assert pe.selected_events == set() and pe.selectedCount == 0


def test_the_selection_stays_through_select_mode_and_back_clears_it(pe):
    pe.toggleSelectMode()
    pe.selectRect(0, 60, 0, 60, False)
    pe.toggleSelectMode()                             # off: kept (shown, EDIT)
    assert pe.selected_events == {key(0, 60)}
    pe.toggleSelectMode()                             # on again: add to it
    pe.selectRect(2, 62, 2, 62, False)
    assert pe.selectedCount == 2
    assert pe.back() is True and pe.edit_mode == pem.EDIT_MODE_NONE and pe.selectedCount == 2
    assert pe.back() is True and pe.selectedCount == 0


def test_the_kits_block_mode_keeps_tks_behaviour(pe):
    pe.selectRect(0, 60, 0, 60, False)
    pe.cursor = [2, 62]
    pe.set_edit_mode(pem.EDIT_MODE_BLOCK)             # knob 2 push: a block at the cursor, no selection
    assert pe.block == [2, 62, 2, 62] and pe.selected_events == set()
    pe.select_block(2, 2)
    assert pe.block == [2, 62, 4, 64]
    pe.copyBlock(False)                               # without a selection: the block's notes
    assert [(e.position, e.val1_start) for e in pe.lib.buffer] == [(2, 62), (4, 64)]


def test_removed_notes_leave_the_selection(pe):
    pe.selectRect(0, 60, 2, 62, False)
    pe.toggleNote(0, 60)                              # outside select mode a tap removes the note
    assert pe.selected_events == {key(2, 62)}


def test_copy_takes_only_the_selected_notes(pe):
    pe.toggleSelectMode()
    pe.toggleSelected(0, 60)
    pe.toggleSelected(4, 64)                          # D4 between them not selected
    before = dict(pe.lib.notes)
    pe.copyBlock(False)
    assert sorted((e.position, e.val1_start) for e in pe.lib.buffer) == [(0, 60), (4, 64)]
    assert pe.lib.notes.keys() == before.keys()       # the pattern unchanged, D4 with its settings
    assert pe.lib.notes[(2, 62)].stut_speed == 3 and pe.lib.notes[(2, 62)].val2_start == 80
    assert pe.hasCopy and pe.copied == [0, 60, 4, 64]
    # the copy moved: a tap pastes it with its first step and lowest row there
    pe.pasteAt(8, 70)
    assert (8, 70) in pe.lib.notes and (12, 74) in pe.lib.notes and (10, 72) not in pe.lib.notes


def test_cut_and_delete_the_selected_notes(pe):
    pe.toggleSelectMode()
    pe.toggleSelected(0, 60)
    pe.toggleSelected(4, 64)
    pe.copyBlock(True)
    assert set(pe.lib.notes) == {(2, 62), (6, 67)}
    pe.undo()
    assert set(pe.lib.notes) == {(0, 60), (2, 62), (4, 64), (6, 67)}
    pe.selectRect(2, 62, 9, 67, False)
    pe.deleteBlock()
    assert set(pe.lib.notes) == {(0, 60)} and pe.selectedCount == 0


def test_nothing_selected(pe):
    pe.toggleSelectMode()
    pe.copyBlock(False)
    assert pe.infos[-1] == "No notes selected" and not pe.hasCopy
    pe.editSelection()
    assert not pe.noteEditOpen


# --- the note edit overlay ---------------------------------------------------------------------

def rows(p):
    return {r["key"]: r for r in p.noteEditRows}


def test_mixed_values_and_absolute_set(pe):
    pe.selectRect(0, 60, 2, 62, False)                # velocity 100 / 80
    pe.editSelection()
    assert pe.noteEditOpen and pe.noteEditTitle == "2 notes"
    v = rows(pe)["velocity"]
    assert v["mixed"] and v["text"] == "mixed 80–100" and (v["lo"], v["hi"]) == (80, 100)
    assert rows(pe)["duration"]["text"] == "1" and not rows(pe)["duration"]["mixed"]
    assert rows(pe)["stut_speed"]["text"] == "mixed 0–3"
    assert rows(pe)["play_freq"]["text"] == "ALWAYS" and rows(pe)["transpose"]["text"] == "0"
    pe.noteEditSet("velocity", 64)
    assert pe.lib.notes[(0, 60)].val2_start == 64 and pe.lib.notes[(2, 62)].val2_start == 64
    assert rows(pe)["velocity"]["text"] == "64" and not rows(pe)["velocity"]["mixed"]


def test_relative_nudges(pe):
    pe.selectRect(0, 60, 2, 62, False)
    pe.editSelection()
    pe.noteEditNudge("velocity", 1)                   # each note: 101, 81
    assert (pe.lib.notes[(0, 60)].val2_start, pe.lib.notes[(2, 62)].val2_start) == (101, 81)
    pe.noteEditNudge("offset", 1)                     # +5 %
    assert round(pe.lib.notes[(0, 60)].offset, 2) == 0.05 and rows(pe)["offset"]["text"] == "5%"
    pe.noteEditNudge("play_freq", 1)                  # options: all from the lowest
    assert rows(pe)["play_freq"]["text"] == "PLAY/2"
    pe.noteEditSet("duration", 2.5)
    assert pe.lib.notes[(2, 62)].duration == 2.5 and pe.lib.notes[(2, 62)].stut_speed == 3


def test_ok_keeps_the_changes_as_one_undo_step(pe):
    pe.selectRect(0, 60, 2, 62, False)
    snaps = len(pe.lib.snaps)
    pe.editSelection()
    pe.noteEditSet("velocity", 50)
    pe.noteEditNudge("stut_speed", 1)
    pe.noteEditClose(True)
    assert not pe.noteEditOpen and len(pe.lib.snaps) == snaps + 1
    assert pe.lib.notes[(0, 60)].val2_start == 50
    pe.undo()                                         # one step back: before the overlay
    assert pe.lib.notes[(0, 60)].val2_start == 100 and pe.lib.notes[(2, 62)].stut_speed == 3


def test_cancel_and_back_revert_everything_since_opening(pe):
    pe.selectRect(0, 60, 2, 62, False)
    pe.editSelection()
    pe.noteEditSet("velocity", 50)
    pe.noteEditNudge("transpose", 1)
    assert (0, 61) in pe.lib.notes
    pe.noteEditClose(False)
    assert pe.lib.notes[(0, 60)].val2_start == 100 and pe.lib.notes[(2, 62)].val2_start == 80
    assert pe.selected_events == {key(0, 60), key(2, 62)}
    pe.editSelection()
    pe.noteEditSet("velocity", 30)
    assert pe.back() is True and not pe.noteEditOpen   # BACK: Cancel
    assert pe.lib.notes[(0, 60)].val2_start == 100
    pe.editSelection()
    pe.noteEditClose(False)                            # no change: no snapshot, nothing undone
    assert pe.lib.notes[(0, 60)].val2_start == 100


def test_transpose_moves_the_notes_and_the_selection(pe):
    pe.selectRect(0, 60, 2, 62, False)
    pe.editSelection()
    pe.noteEditNudge("transpose", 1)
    pe.noteEditNudge("transpose", 1)
    assert set(pe.lib.notes) == {(0, 62), (2, 64), (4, 64), (6, 67)}
    assert pe.lib.notes[(2, 64)].stut_speed == 3      # its settings moved with it
    assert rows(pe)["transpose"]["text"] == "+2"
    assert pe.selected_events == {key(0, 62), key(2, 64)}


def test_transpose_refused_onto_other_notes(pe):
    pe.lib.addNote(0, 61, 90, 1.0, 0.0)
    pe._reload_events()
    pe.selectRect(0, 60, 0, 60, False)
    pe.editSelection()
    pe.noteEditNudge("transpose", 1)
    assert (0, 60) in pe.lib.notes and pe.infos[-1] == "Can't transpose onto other notes"


def test_long_press_opens_the_overlay_in_the_daw_layout(pe):
    pe.touchBold(7, 67)                               # inside the long note
    assert pe.noteEditOpen and pe.noteEditTitle == "Note G4 at step 7"
    pe.noteEditClose(True)
    pe.touchBold(10, 50)                              # an empty cell: the new notes' values
    assert pe.noteEditOpen and pe.noteEditTitle == "New notes"
    pe.noteEditClose(True)
    # select mode: a long press on a selected note edits the selection, on another only that note
    pe.toggleSelectMode()
    pe.selectRect(0, 60, 2, 62, False)
    pe.touchBold(0, 60)
    assert pe.noteEditTitle == "2 notes"
    pe.noteEditClose(True)
    pe.touchBold(4, 64)
    assert pe.noteEditTitle.startswith("Note E4")


def test_long_press_in_the_keypad_layout_keeps_the_knobs_mode(pe):
    pe.ui._layout_mode = "keypad"
    pe.touchBold(0, 60)
    assert not pe.noteEditOpen and pe.edit_mode == pem.EDIT_MODE_SINGLE


def test_the_knobs_on_the_overlay(pe):
    pe._ctrl = lambda n: n
    pe.selectRect(0, 60, 0, 60, False)
    pe.editSelection()
    pe.zynpot(2, 3)                                   # row 0 velocity: +3
    assert pe.lib.notes[(0, 60)].val2_start == 103
    pe.zynpot(3, 1)                                   # the duration's row, fine steps
    pe.zynpot(2, 2)
    assert round(pe.lib.notes[(0, 60)].duration, 2) == 1.2
    pe.navigate("select")                             # SELECT: OK
    assert not pe.noteEditOpen and pe.lib.notes[(0, 60)].val2_start == 103


def test_the_bar_leaves_the_toolbars_tools_out(pe, monkeypatch):
    monkeypatch.setattr(pem.multitouch, "current", lambda: True)
    assert [a["id"] for a in pe.bar_actions()] == ["loop", "undo", "redo"]
    monkeypatch.setattr(pem.multitouch, "current", lambda: False)
    assert [a["id"] for a in pe.bar_actions()] == ["loop", "undo", "redo", "zoom_out", "zoom_in"]
    undo = pe.bar_actions()[1]
    assert undo["glyph"] == "\uf0e2" and undo["hold"] == pe.undo_all
    pe.selectRect(0, 60, 0, 60, False)
    pe.editSelection()
    assert pe.bar_actions() == []                     # the overlay has its own buttons


# --- the new notes' values in the overlay ------------------------------------------------------

def test_the_entry_values_in_the_overlay(pe):
    snaps = len(pe.lib.snaps)
    pe.entryOptions()                                 # daw: the overlay, not the options list
    assert pe.noteEditOpen and pe.noteEditTitle == "New notes" and pe.options == []
    r = rows(pe)
    assert "transpose" not in r and r["velocity"]["text"] == "100" and not r["velocity"]["mixed"]
    assert r["duration"]["max"] == 64.0
    pe.noteEditSet("velocity", 70)
    pe.noteEditNudge("duration", 1)                   # +0.5
    pe.noteEditNudge("play_freq", 1)
    pe.noteEditSet("offset", 25)
    assert (pe.velocity, pe.duration) == (70, 1.5)
    assert pe.entry_params["play_freq"] == 2 and pe.entry_params["offset"] == 0.25
    pe.noteEditClose(True)
    assert len(pe.lib.snaps) == snaps                 # no pattern change, no undo step
    assert pe.velocity == 70 and "Vel 70" in pe.entryText
    pe.entryOptions()
    pe.noteEditSet("velocity", 20)
    pe.noteEditNudge("stut_speed", 1)
    pe.noteEditClose(False)                           # Cancel: the values it opened with
    assert pe.velocity == 70 and pe.entry_params["stut_speed"] == 0 and pe.entry_params["play_freq"] == 2
    pe.toggleNote(12, 70)                             # new notes take the values
    assert pe.lib.notes[(12, 70)].val2_start == 70


def test_the_entry_values_in_the_keypad_layout_stay_a_list(pe):
    pe.ui._layout_mode = "keypad"
    pe.entryOptions()
    assert not pe.noteEditOpen and pe.options[-1] == "New notes"


def test_the_knobs_on_the_entry_overlay(pe):
    pe._ctrl = lambda n: n
    pe.entryOptions()
    for _ in range(20):
        pe.zynpot(3, 1)                               # the last row: no transpose row
    assert pe.noteEditRow == len(pe.noteEditRows) - 1 == 9
    pe.zynpot(3, -9)
    pe.zynpot(2, -5)
    assert pe.velocity == 95


# --- the pattern menu (shared with the launcher's pad sheet) -------------------------------------

def test_the_editors_menu_keeps_its_own_entries(pe, monkeypatch):
    from zynqt.screens import pattern_menu
    monkeypatch.setattr(pattern_menu, "scale_names", lambda cm, chan: ["Custom - None", "Chromatic"])
    pe.ui.chain_manager = None
    pe.lib.getStepsPerBeat = lambda: 4
    pe.lib.getProgramChange = lambda step: 0xFF
    pe.lib.getBeatsInPattern = lambda pattern: 16
    labels = [o[0] for o in pe.pattern_menu().options()]
    assert labels[:6] == ["Edit CC", "Note lanes (per-note curves)", "Length (4 bars)", "Steps/Beat (4)",
                          "\u2610 Loop region (whole pattern)", "Quantization (DISABLED)"]
    for entry in ("Scale (Custom - None)", "Transpose pattern", "Grid zoom", "Clear pattern ALL", "Load pattern",
                  "Export to SMF", "New note values", "Undo all"):
        assert entry in labels
    assert any(x.startswith("Chord mode") for x in labels)
    pe.cc_mode = True
    labels = [o[0] for o in pe.pattern_menu().options()]
    assert labels[0] == "Edit Notes" and "Transpose pattern" not in labels and "Load pattern" not in labels
