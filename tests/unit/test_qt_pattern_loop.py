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

    elapsed = 0

    def getSequenceElapsed(self, *seq):
        return self.elapsed

    def getSequenceLength(self, *seq):
        return ((self.end or self.steps) - self.start if self.on else self.steps) * 480

    record = False

    def isMidiRecord(self):
        return self.record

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
    seen = []
    editor.viewRequested.connect(lambda *a: seen.append(a))
    loop["hold"]()                            # held: the view fitted to the region
    assert seen and seen[-1][4] is True and editor.hasLoopRegion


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


# --- the view follows (docs/qt-pattern-loop.md "The view follows") ----------------------------------------------

def test_plan_view_scrolls_as_little_as_needed_or_zooms_out():
    plan = pated_mod.plan_view
    view = (0, 16, 60, 12)                    # steps 0..15, rows 60..71
    assert plan(view, [(4, 5, 62)], 64, 128) is None                         # in view: nothing
    assert plan(view, [(20, 21, 62)], 64, 128) == (6, 16, 60, 12)           # right: just enough (+1 margin)
    assert plan((30, 16, 60, 12), [(4, 6, 62)], 64, 128) == (3, 16, 60, 12)  # left
    assert plan(view, [(2, 40, 62)], 64, 128) == (1, 40, 60, 12)            # wider than the view: zoom out
    assert plan(view, [(4, 5, 80)], 64, 128) == (0, 16, 70, 12)             # above: rows up
    assert plan(view, [(4, 5, 50)], 64, 128) == (0, 16, 49, 12)             # below
    assert plan(view, [(4, 5, 40), (4, 5, 70)], 64, 128) == (0, 16, 39, 33)  # both: more rows
    assert plan(view, [(62, 64, None)], 64, 128) == (48, 16, 60, 12)        # the playhead: no row, clamped


class Event:
    def __init__(self, step, note, duration=1.0):
        self.position, self.offset, self.duration, self.val1_start = step, 0.0, duration, note

    def get_key(self):
        return self.val1_start * 10000 + self.position


@pytest.fixture
def following(editor, monkeypatch):
    seen = []
    editor.viewRequested.connect(lambda *a: seen.append(a))
    editor.keymap = [{"note": n} for n in range(128)]
    editor.setVisibleCells(0, 16, 60, 12)
    editor._touched = 0.0
    events = []
    monkeypatch.setattr(pated_mod, "note_events", lambda ls: list(events))
    monkeypatch.setattr(pated_mod, "FIT_CONTEXT_BARS", 0)     # (the covered range without the fit context)
    editor._events = []
    return editor, events, seen


def test_the_view_covers_the_loop_and_the_notes(following):
    """The covered range: the loop region (8..16) and the notes; a note added elsewhere outside it grows the
    view to include it (also above the rows shown)"""
    editor, events, seen = following
    editor.setLoop(8, 16)
    editor.setVisibleCells(8, 8, 60, 12)      # exactly the region
    editor.coverView()
    assert seen == []                         # covered: nothing moves
    events.append(Event(20, 64))              # a controller's note after the region
    editor.libseq.modified = True
    editor._poll()
    assert seen == [(7, 15, 60, 12, False)]   # zoomed out to 8..21 and a step either side
    events.append(Event(12, 90))              # above the rows shown
    editor.libseq.modified = True
    editor._poll()
    assert seen[-1] == (7, 15, 63, 29, False)   # the rows 64..90 and a row either side


def test_the_controllers_page_is_covered_without_jumps(following):
    """The controller's page (show_window) is a rectangle: inside the covered range the view stays, a page
    outside it grows the view"""
    editor, events, seen = following
    editor.setLoop(8, 16)
    events.append(Event(20, 64))
    editor.libseq.modified = True
    editor._poll()
    assert seen[-1] == (6, 16, 60, 12, False)  # the view (0..15) moved to the note at 20
    windows = []
    editor.windowChanged.connect(lambda: windows.append(editor.viewWindow))
    editor.show_window(3.0, 1.0, 62, 66)       # steps 12..15: inside
    assert windows == [[12, 4, 62, 66]] and len(seen) == 1
    editor.show_window(4.0, 1.0, 62, 66)       # a d-pad move, still inside: no jump
    assert len(seen) == 1
    editor.show_window(6.0, 1.0, 62, 66)       # steps 24..27: past the range
    assert seen[-1] == (7, 22, 60, 12, False)  # 8..28 and a step either side


def test_not_while_the_user_scrolls_or_zooms(following):
    editor, events, seen = following
    editor.viewTouched()
    events.append(Event(24, 64))
    editor.libseq.modified = True
    editor._poll()
    assert seen == []


def test_recording_keeps_the_playhead_in_view(following):
    editor, events, seen = following
    editor.libseq.position = 20 * 480         # step 20: right of the view
    editor._poll()
    assert seen == []                         # not recording: the user's view stays
    editor.libseq.record = True
    editor._poll()
    assert seen == [(16, 16, 60, 12, False)]  # a page on (clamped to the 32 steps): the playhead in view


def test_fit_loop_and_following_a_region_set_elsewhere(following):
    editor, events, seen = following
    editor.setLoop(8, 16)
    editor.fitLoop()
    assert seen[-1] == (7, 10, 60, 12, True)  # the region and a step either side (no context here)
    editor.libseq.setPatternLoop(7, 20, 28)   # DrivenByMoss moves it: fitted, so the view follows
    editor.libseq.modified = True
    editor._poll()
    assert seen[-1] == (19, 10, 60, 12, True)
    editor.viewTouched()                      # the user scrolled: no longer fitted
    editor.setVisibleCells(40, 16, 60, 12)
    editor.libseq.setPatternLoop(7, 4, 8)
    editor.libseq.modified = True
    editor._poll()
    assert seen[-1] == (19, 10, 60, 12, True)


def test_a_length_changed_elsewhere_updates_the_grid(following):
    editor, events, seen = following
    shapes = []
    editor.shapeChanged.connect(lambda: shapes.append(editor.steps))
    editor._sync_shape()
    editor.libseq.steps = 64                  # DrivenByMoss grows the pattern
    editor.libseq.modified = True
    editor._poll()
    assert shapes[-1] == 64
    editor.cursor = [60, 60]
    editor.libseq.steps = 32
    editor.libseq.modified = True
    editor._poll()
    assert shapes[-1] == 32 and editor.cursor[0] == 31


def test_beyond_the_smallest_zoom_the_controllers_page_wins():
    plan = pated_mod.plan_view
    # notes on rows 36..72 and a page on rows 96..107: 73 rows, the grid shows at most 37
    view = (0, 45, 36, 37)
    targets = [(0, 40, 36), (0, 40, 72), (24, 32, 96), (24, 32, 107)]
    assert plan(view, targets, 48, 128, limits=(64, 37), prio=(24, 32, 96, 107)) == (0, 45, 72, 37)
    # without a page: the range's start
    assert plan(view, targets, 48, 128, limits=(64, 37)) is None
    # the page in view already: no jump
    assert plan((0, 45, 72, 37), targets, 48, 128, limits=(64, 37), prio=(24, 32, 98, 105)) is None


def test_fit_keeps_four_bars_of_context():
    span = pated_mod.context_span
    ctx = 64                                  # 4 bars of 4/4 at 4 steps per beat
    assert span(32, 48, 256, ctx) == (0, 64)        # bar 3: its 4-bar block (bars 1-4)
    assert span(80, 96, 256, ctx) == (64, 64)       # bar 6: bars 5-8
    assert span(56, 72, 256, ctx) == (32, 64)       # bars 4-5 straddle two blocks: centred
    assert span(8, 16, 256, 0) == (7, 10)           # no context (0): the region and a step of margin
    assert span(16, 112, 256, ctx) == (15, 98)      # longer than the context: the region and a step of margin
    assert span(8, 16, 32, ctx) == (0, 32)          # a pattern shorter than the context: all of it
    assert span(240, 256, 256, ctx) == (192, 64)    # the last bar: the last block


def test_the_ghost_playhead_is_the_unlooped_position(following):
    editor, events, seen = following
    editor.setLoop(8, 16)
    editor.libseq.position = 2 * 480          # 2 steps into the region: the playhead at step 10
    editor.libseq.elapsed = 21 * 480          # 21 steps since the start: unlooped at step 21
    editor._poll()
    assert editor.playPosition == 10 and editor.ghostElapsed == 21 and editor.ghostShown
    editor.toggleLoop()                       # loop off: no ghost (the real playhead is where it would be)
    assert not editor.ghostShown


def test_fit_and_cover_with_four_bars_of_context(editor):
    """4 bars (the default) of a 16-bar pattern: a one-bar loop fits to its 4-bar block, the covered range
    never shows less"""
    seen = []
    editor.viewRequested.connect(lambda *a: seen.append(a))
    editor.libseq.steps = 256
    editor.bpb = 4
    editor.keymap = [{"note": n} for n in range(128)]
    editor.setVisibleCells(32, 16, 60, 12)
    editor._touched = 0.0
    editor.setLoop(80, 96)                    # bar 6
    editor.fitLoop()
    assert seen[-1] == (64, 64, 60, 12, True)  # bars 5-8
    editor.viewTouched()
    editor._touched = 0.0
    editor.setVisibleCells(80, 16, 60, 12)    # zoomed in on the bar
    editor.coverView()
    assert seen[-1][:2] == (63, 66)           # grown to the 4-bar block (and its margin)
