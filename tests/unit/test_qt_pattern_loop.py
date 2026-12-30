"""The pattern editor's loop region (zynqt/screens/pattern_editor.py, docs/qt-pattern-loop.md): set, toggled
(without a region: the cursor's bar), cleared through libzynseq's setPatternLoop / setPatternLoopOn, read back
(also when a controller changed it), the playhead in pattern steps from the region's start, LOOP on the daw bar
and the pattern menu's entry; PatternEditorView.qml's ruler: a drag draws a region, snapped to beats."""

from types import SimpleNamespace

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pated_mod = pytest.importorskip("zynqt.screens.pattern_editor")


class Libseq:
    """libzynseq's loop region of one pattern (Pattern::setLoop: end 0 = the pattern's end, clamped)"""

    def __init__(self, steps=32, spb=4):
        self.steps, self.spb = steps, spb
        self.start, self.end, self.on = 0, 0, True
        self.position, self.modified = 0, False

    def getSteps(self):
        return self.steps

    def getStepsPerBeat(self):
        return self.spb

    def setPatternLoop(self, pattern, start, end):
        self.start, self.end = (0, 0) if end <= start else (start, 0 if end >= self.steps else end)
        if self.start >= (self.end or self.steps):
            self.start, self.end = 0, 0

    def getPatternLoopStart(self, pattern):
        return self.start

    def getPatternLoopEnd(self, pattern):
        return self.end or self.steps

    def setPatternLoopOn(self, pattern, on):
        self.on = bool(on)

    def getPatternLoopOn(self, pattern):
        return self.on

    # the poll
    def getPlayState(self, *seq):
        return 1

    def getSequencePlayPosition(self, *seq):
        return self.position

    def getClocksPerStep(self, pattern):
        return 480

    def getTempo(self):
        return 120.0

    def getSequenceLength(self, *seq):
        return ((self.end or self.steps) - self.start if self.on else self.steps) * 480

    def isPatternModified(self):
        m, self.modified = self.modified, False
        return m


@pytest.fixture
def editor(monkeypatch):
    app = QtCore.QCoreApplication.instance() or QtCore.QCoreApplication([])
    libseq = Libseq()
    zs = SimpleNamespace(libseq=libseq, scene=0)
    ui = SimpleNamespace(state_manager=SimpleNamespace(zynseq=zs))
    pe = pated_mod.PatternEditor(ui)
    pe._shown = True
    pe.pattern = 7
    pe.bpb = 4
    pe.cursor = [0, 60]
    pe._app = app
    monkeypatch.setattr(pated_mod, "note_events", lambda ls: [])
    return pe


def test_set_toggle_and_clear(editor):
    ls = editor.libseq
    seen = []
    editor.loopChanged.connect(lambda: seen.append((editor.loopStart, editor.loopEnd, editor.loopOn)))
    assert not editor.looping and not editor.hasLoopRegion
    editor.setLoop(8, 16)
    assert (ls.start, ls.end, ls.on) == (8, 16, True) and editor.looping and editor.playStart == 8
    assert seen == [(8, 16, True)]
    editor.toggleLoop()                       # a region: off (kept)
    assert (editor.loopStart, editor.loopEnd, editor.loopOn) == (8, 16, False) and not editor.looping
    assert editor.playStart == 0
    editor.toggleLoop()
    assert editor.looping
    editor.clearLoop()
    assert (ls.start, ls.end, ls.on) == (0, 0, True) and not editor.hasLoopRegion
    editor.setLoop(0, 32)                     # the whole pattern: no region
    assert ls.end == 0 and not editor.hasLoopRegion


def test_loop_without_a_region_is_the_cursors_bar(editor):
    editor.cursor = [21, 60]                  # bar 2 of 4/4 at 4 steps per beat: steps 16..31
    editor.toggleLoop()
    assert (editor.loopStart, editor.loopEnd, editor.loopOn) == (16, 32, True) and editor.looping


def test_the_playhead_counts_from_the_regions_start(editor):
    editor.setLoop(8, 16)
    editor.libseq.position = 3 * 480 + 240    # the sequence's position: 3.5 steps into the region
    editor._poll()
    assert editor.playhead == 11 and editor.playPosition == 11.5 and editor.playLength == 8


def test_a_controllers_change_is_read_back(editor):
    editor._read_loop()
    editor.libseq.setPatternLoop(7, 4, 12)    # DrivenByMoss' clip loop
    editor.libseq.modified = True
    editor._poll()
    assert (editor.loopStart, editor.loopEnd) == (4, 12) and editor.looping


def test_loop_on_the_daw_bar_lit_while_looping(editor, monkeypatch):
    monkeypatch.setattr(pated_mod.multitouch, "current", lambda: True)
    editor._nedit = None
    loop = next(a for a in editor.bar_actions() if a["id"] == "loop")
    assert loop["label"] == "LOOP" and not loop["lit"]
    loop["tap"]()
    assert next(a for a in editor.bar_actions() if a["id"] == "loop")["lit"]
    loop["hold"]()
    assert not editor.hasLoopRegion


def test_the_pattern_menus_loop_entry(editor):
    from zynqt.screens.pattern_menu import PatternMenu
    editor.setLoop(8, 16)
    menu = PatternMenu.__new__(PatternMenu)
    menu.libseq, menu.pattern, menu.ed = editor.libseq, 7, editor
    editor.libseq.selectPattern = lambda p: None
    label, action, _, _ = menu.loop_entry()
    assert label == "\u2612 Loop region (beat 3 to 5)"
    action()
    assert not editor.loopOn
    assert menu.loop_entry()[0].startswith("\u2610")
