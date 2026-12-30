"""The daw bar's per-screen actions (zynqt/bar_actions.py, docs/qt-daw-actions.md):

- BarActions: the actions of the screen shown, only in the daw layout and not under a sheet or a
  dialog; a tap runs the action's CUIA (as the wiring configuration writes it) or its callable, a
  long press its hold; inactive actions do nothing; MORE's list (the options list) runs the
  actions and the bar's own buttons left out;
- zyn.barPress: the bar's buttons send the keypad keys' CUIAs (long press: BACK B, ALL_NOTES_OFF);
- the screens' lists: mixer, launcher (with the clipboard, shared with the pattern editor) and the
  pattern editor by edit mode, each sending what the kit's key or knob push sends;
- DawBar.qml offscreen: the actions declared are the buttons shown, at 1280x800 (100 %, 150 %,
  200 %) and 800x480; what doesn't fit goes under MORE with the bar's buttons left out; taps and
  long presses reach the right action.
"""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from zynqt import bar_actions, layout  # noqa: E402
from zynqt.bar_actions import BarActions  # noqa: E402

ZynUI = ui_mod.ZynUI
REPO = Path(__file__).resolve().parents[2]


# --- BarActions -----------------------------------------------------------------------------------

class Screen:
    def __init__(self, actions):
        self.actions = actions

    def bar_actions(self):
        return self.actions


def bar_ui(screen, mode="daw", sheet=None, overlay=False):
    ui = SimpleNamespace(_layout_mode=mode, current_screen="mixer", cuias=[], options=[], pressed=[])
    ui.sheet_base = lambda: sheet
    ui._overlay_shown = lambda: overlay
    ui._screen_obj = lambda: screen
    ui.run_cuia_text = ui.cuias.append
    ui.show_options = lambda title, options: ui.options.append((title, options))
    ui.barPress = lambda name, held: ui.pressed.append((name, held))
    return ui


def test_actions_are_normalized_and_given_to_qml_without_callables(app):
    calls = []
    screen = Screen([{"id": "a", "label": "A", "tap": "COPY 0", "hold": "COPY 1"},
                     {"id": "b", "glyph": "x", "title": "Bee", "tap": lambda: calls.append("b"), "lit": True},
                     {"id": "c", "label": "C", "tap": "X", "active": False},
                     {"label": "no id", "tap": "X"}, {"id": "d", "label": "no tap"}, "junk"])
    ba = BarActions(bar_ui(screen))
    ba.refresh()
    assert ba.items == [
        {"id": "a", "label": "A", "glyph": "", "title": "A", "lit": False, "toggle": False, "active": True,
         "hold": True, "press": False},
        {"id": "b", "label": "", "glyph": "x", "title": "Bee", "lit": True, "toggle": True, "active": True,
         "hold": False, "press": False},
        {"id": "c", "label": "C", "glyph": "", "title": "C", "lit": False, "toggle": False, "active": False,
         "hold": False, "press": False},
    ]


@pytest.mark.parametrize("kwargs", [{"mode": "keypad"}, {"sheet": "mixer"}, {"overlay": True}])
def test_no_actions_outside_the_daw_layout_or_under_a_sheet_or_dialog(app, kwargs):
    ba = BarActions(bar_ui(Screen([{"id": "a", "label": "A", "tap": "X"}]), **kwargs))
    ba.refresh()
    assert ba.items == []


def test_screens_without_actions_and_failing_ones_give_none(app):
    class Broken:
        def bar_actions(self):
            raise RuntimeError("no")
    for screen in (None, SimpleNamespace(), Broken()):
        ba = BarActions(bar_ui(screen))
        ba.refresh()
        assert ba.items == []


def test_tap_and_hold_run_the_cuia_or_callable(app):
    calls = []
    screen = Screen([{"id": "a", "label": "A", "tap": "V5_ZYNPOT_SWITCH 2,S", "hold": "V5_ZYNPOT_SWITCH 2,B"},
                     {"id": "b", "label": "B", "tap": lambda: calls.append("tap")},
                     {"id": "c", "label": "C", "tap": "BACK B", "active": False}])
    ui = bar_ui(screen)
    ba = BarActions(ui)
    ba.trigger("a", False)
    ba.trigger("a", True)
    ba.trigger("b", False)
    ba.trigger("b", True)            # no hold: the tap's
    ba.trigger("c", False)           # inactive: nothing
    ba.trigger("zz", False)          # unknown: nothing
    assert ui.cuias == ["V5_ZYNPOT_SWITCH 2,S", "V5_ZYNPOT_SWITCH 2,B"]
    assert calls == ["tap", "tap"]


def test_the_change_signal_fires_when_the_actions_change(app):
    screen = Screen([{"id": "a", "label": "A", "tap": "X", "lit": False}])
    ba = BarActions(bar_ui(screen))
    seen = []
    ba.changed.connect(lambda: seen.append(1))
    ba.refresh()
    ba.refresh()
    screen.actions[0]["lit"] = True
    ba.refresh()
    assert len(seen) == 2 and ba.items[0]["lit"] is True


def test_more_lists_the_rest_and_runs_it(app):
    calls = []
    screen = Screen([{"id": "a", "label": "A", "tap": "X"},
                     {"id": "b", "label": "B", "title": "Bee", "tap": lambda: calls.append("b"), "lit": True},
                     {"id": "c", "label": "C", "tap": "Y", "active": False}])
    ui = bar_ui(screen)
    ba = BarActions(ui)
    ba.overflow([{"id": "b", "bar": False}, {"id": "c", "bar": False},
                 {"id": "tempo", "bar": True, "title": "Tempo"}])
    title, options = ui.options[0]
    assert title == "More"
    assert [o[0] for o in options] == ["☒ Bee", "Tempo"]      # the inactive one left out
    for o in options:
        o[1]()
    assert calls == ["b"] and ui.pressed == [("tempo", False)]


# --- zyn.barPress -----------------------------------------------------------------------------------

@pytest.mark.parametrize("name, held, sent", [
    ("back", False, "BACK S"), ("back", True, "BACK B"),
    ("alt", False, "TOGGLE_ALT_MODE"), ("tempo", False, "TEMPO"), ("record", False, "TOGGLE_RECORD"),
    ("stop", False, "STOP"), ("stop", True, "ALL_NOTES_OFF"), ("play", False, "TOGGLE_PLAY"),
    ("play", True, "TOGGLE_PLAY"), ("menu", False, "MAIN_MENU"), ("help", False, "HELP"),
])
def test_the_bar_buttons_send_the_keypad_keys_cuias(name, held, sent):
    ui = SimpleNamespace(sent=[], panels=[])
    ui.run_cuia_text = ui.sent.append
    ui.panelSwitch = ui.panels.append
    ZynUI.barPress(ui, name, held)
    assert ui.sent == [sent] and ui.panels == []


def test_the_panel_buttons_are_panel_switches():
    ui = SimpleNamespace(sent=[], panels=[])
    ui.run_cuia_text = ui.sent.append
    ui.panelSwitch = ui.panels.append
    for name in layout.PANEL_SWITCHES:
        ZynUI.barPress(ui, name, False)
    ZynUI.barPress(ui, "bogus", False)
    assert ui.panels == list(layout.PANEL_SWITCHES) and ui.sent == []


def opt_ui(screens, current):
    """A ZynUI stand-in for OPT: screens name -> has options (show_menu opens "option")"""
    ui = SimpleNamespace(screen_history=[], current_screen=current, _opt_stack=None, overlay=False,
                         emits=[], main_menu=[])
    ui.currentScreenChanged = SimpleNamespace(emit=lambda: ui.emits.append(1))

    def show_menu():
        ui.screen_history.append(ui.current_screen)
        ui.current_screen = "option"

    def back():
        ui.current_screen = ui.screen_history.pop()
    ui._screen_obj = lambda: SimpleNamespace(show_menu=show_menu) if screens.get(ui.current_screen) else SimpleNamespace()
    ui._overlay_shown = lambda: ui.overlay
    ui._opt_open = lambda: ZynUI._opt_open(ui)
    ui._has_options = lambda: ZynUI._has_options(ui)
    ui._opt_here = lambda: ZynUI._opt_here(ui)
    ui.back = back
    ui.optionsToggle = lambda: ZynUI.optionsToggle(ui)
    ui.panelSwitch = lambda name: None
    ui.run_cuia_text = ui.main_menu.append
    return ui


def test_opt_is_a_toggle_of_the_screens_options_never_the_main_menu():
    state = ZynUI.optionsState.fget
    screens = {"preset": True, "mixer": False}
    ui = opt_ui(screens, "mixer")
    # no options: inactive, a press does nothing (no main menu)
    assert state(ui) == "inactive"
    ZynUI.barPress(ui, "options")
    assert ui.current_screen == "mixer" and ui.main_menu == []
    # options: active; a press shows them (selected), the next one goes back
    ui.current_screen = "preset"
    assert state(ui) == "active"
    ZynUI.barPress(ui, "options")
    assert ui.current_screen == "option" and state(ui) == "selected"
    # a screen opened from the options: still selected; OPT goes back to where it was pressed
    ui.screen_history.append(ui.current_screen)
    ui.current_screen = "keyboard_like"
    assert state(ui) == "selected"
    ZynUI.barPress(ui, "options")
    assert ui.current_screen == "preset" and ui.screen_history == [] and state(ui) == "active"
    # options -> a screen with options of its own (a processor's options -> its presets): OPT
    # active there, opens those; back from them to the presets
    ZynUI.barPress(ui, "options")
    ui.screen_history.append(ui.current_screen)
    ui.current_screen = "preset_list"
    screens["preset_list"] = True
    assert state(ui) == "active"
    ZynUI.barPress(ui, "options")
    assert ui.current_screen == "option" and state(ui) == "selected"
    ZynUI.barPress(ui, "options")
    assert ui.current_screen == "preset_list" and state(ui) == "active"
    ui.current_screen, ui.screen_history = "preset", []
    # closed another way (BACK): no longer selected
    ZynUI.barPress(ui, "options")
    ui.back()
    assert state(ui) == "active" and ui._opt_stack is None
    # a dialog over the screen: inactive, nothing happens
    ui.overlay = True
    assert state(ui) == "inactive"
    ZynUI.barPress(ui, "options")
    assert ui.current_screen == "preset"


def test_run_cuia_text_parses_the_parameters():
    from zyngine.zynthian_state_manager import zynthian_state_manager
    ui = SimpleNamespace(ran=[], state_manager=SimpleNamespace())
    ui.state_manager.parse_cuia_params = lambda s: zynthian_state_manager.parse_cuia_params(None, s)
    ui._run_cuia = lambda name, params: ui.ran.append((name, params))
    ZynUI.run_cuia_text(ui, "V5_ZYNPOT_SWITCH 2,S")
    ZynUI.run_cuia_text(ui, "MENU")
    assert ui.ran == [("V5_ZYNPOT_SWITCH", [2, "S"]), ("MENU", [])]


# --- the screens' actions ---------------------------------------------------------------------------

def ids(actions):
    return [a["id"] for a in actions]


def by_id(actions):
    return {a["id"]: a for a in actions}


def test_mixer_actions():
    from zynqt.screens.mixer_nav import MixerNav
    chain = SimpleNamespace(chain_id=1)
    ui = SimpleNamespace(chain_manager=SimpleNamespace(get_active_chain=lambda: chain))
    a = MixerNav(ui).bar_actions()
    assert ids(a) == ["add", "move", "chains"]
    taps = {k: v["tap"] for k, v in by_id(a).items()}
    # what the kit sends: knob 3 push / bold, BACK bold
    assert taps == {"add": "V5_ZYNPOT_SWITCH 2,S", "move": "V5_ZYNPOT_SWITCH 2,B", "chains": "BACK B"}
    assert all(bar_actions.normalize(x) for x in a)


class Libseq:
    def __init__(self, patterns, empty=()):
        self.patterns = patterns         # (phrase, chan) -> pattern
        self.empty = set(empty)
        self.copied = []

    def getPattern(self, scene, phrase, chan, track, pos):
        return self.patterns.get((phrase, chan), 0xFFFFFFFF)

    def isPatternEmpty(self, pattern):
        return pattern in self.empty

    def copyPattern(self, src, dst):
        self.copied.append((src, dst))

    beats = {}
    cleared = []

    def getBeatsInPattern(self, pattern):
        return self.beats.get(pattern, 16)

    def setBeatsInPattern(self, pattern, beats):
        self.beats = {**self.beats, pattern: beats}

    def clearPattern(self, pattern):
        self.cleared = self.cleared + [pattern]

    def getPlayState(self, scene, phrase, chan):
        return 0

    # the pattern options (zynqt.screens.pattern_menu) on the selected pattern
    selected = None
    snapshots = 0

    def selectPattern(self, pattern):
        self.selected = pattern

    def getStepsPerBeat(self):
        return 4

    def getLastStep(self):
        return -1

    def getProgramChange(self, step):
        return 0xFF

    def savePatternSnapshot(self):
        self.snapshots += 1

    def __getattr__(self, name):
        return lambda *args: 0


def launcher_ui(chains, active, patterns, empty=(), alt=False):
    """The launcher and the pattern editor (its clipboard) on stand-ins"""
    from zynqt.models.launcher import Launcher
    from zynqt.screens.pattern_editor import PatternEditor
    libseq = Libseq(patterns, empty)
    names = {}
    zs = SimpleNamespace(scene=0, phrase=0, phrases=4, libseq=libseq,
                         get_sequence_name=lambda scene, phrase, seq: f"seq{phrase}.{seq}",
                         set_sequence_param=lambda scene, phrase, seq, key, value: names.update({(phrase, seq): value}))
    cm = SimpleNamespace(chains=chains, active_chain=chains[active])
    cm.get_active_chain = lambda: cm.active_chain
    cm.set_active_chain_by_id = lambda chain_id: setattr(cm, "active_chain", chains[chain_id])
    zs.select_phrase = lambda phrase: setattr(zs, "phrase", phrase)
    infos, confirms, emitted = [], [], []
    bridge = SimpleNamespace(**{n: SimpleNamespace(connect=lambda f: None) for n in (
        "seqPlayStateChanged", "seqStateChanged", "snapshotLoaded", "chainsChanged", "seqPhraseSelected")})
    ui = SimpleNamespace(chain_manager=cm, state_manager=SimpleNamespace(zynseq=zs), bridge=bridge, alt_mode=alt,
                         infos=infos, confirms=confirms, _layout_mode="daw", menus=[], shown=[], keyboards=[])
    ui.show_options = lambda title, options, selected=0: ui.menus.append((title, options))
    ui.show_screen = lambda name, **kw: ui.shown.append(name)
    ui.show_keyboard = lambda action, text="", title="": ui.keyboards.append((action, text))
    ui.show_info = infos.append
    ui.confirm = lambda text, action: confirms.append((text, action))
    ui.launcher = Launcher(ui)
    ui.launcher.padsChanged.connect(lambda: emitted.append("pads"))
    pe = PatternEditor.__new__(PatternEditor)
    pe.clipboard = 4 * [None]
    pe.ui, pe.zynseq, pe.libseq, pe._shown, pe.pattern = ui, zs, libseq, False, None
    ui.pattern_editor = pe
    ui.names, ui.emitted = names, emitted
    return ui


def chain(chain_id, chan):
    return SimpleNamespace(chain_id=chain_id, midi_chan=chan, get_processors=lambda: [f"proc{chain_id}"])


def test_launcher_actions_and_the_kits_cuias(app):
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11})
    a = ui.launcher.bar_actions()
    assert ids(a) == ["copy", "paste", "add", "move", "chains"]
    d = by_id(a)
    # COPY / PASTE act while held / armed (press), the others send the kit's CUIAs
    assert callable(d["copy"]["press"]) and callable(d["paste"]["press"]) and not d["copy"].get("tap")
    assert (d["add"]["tap"], d["move"]["tap"], d["chains"]["tap"]) == \
        ("V5_ZYNPOT_SWITCH 2,S", "V5_ZYNPOT_SWITCH 2,B", "BACK B")
    assert d["copy"].get("active", True) is True and d["paste"]["active"] is False    # nothing copied yet
    assert d["copy"]["lit"] is False and ui.launcher.bar_hint() == ""


def test_launcher_copy_and_paste_patterns_shared_with_the_pattern_editor(app):
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11}, empty={11})
    lc = ui.launcher
    lc.cuia_copy([0])
    assert ui.pattern_editor.clipboard[0] == ("PAT", 0, 0, 10)
    assert lc.can_paste(0) is False                    # its own pad
    ui.chain_manager.active_chain = chains[2]
    assert lc.can_paste(0) is True and by_id(lc.bar_actions())["paste"]["active"]
    lc.cuia_paste([0])                                 # empty: at once
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11)]
    assert ui.names[(0, 1)] == "seq0.0" and "pads" in ui.emitted
    ui.state_manager.zynseq.libseq.empty.clear()
    lc.cuia_paste([0])                                 # not empty: asks first
    assert len(ui.confirms) == 1 and "seq0.0" in ui.confirms[0][0]
    ui.confirms[0][1]()
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11), (10, 11)]
    ui.chain_manager.active_chain = chains[0]          # the phrase launchers: nothing to copy or paste
    assert lc.can_paste(0) is None
    lc.cuia_copy([1])
    assert ui.pattern_editor.clipboard[1] is None and ui.infos[-1] == "This pad can't be copied"


def armed_ui(monkeypatch):
    """Three MIDI pads (chains 1-3, phrase 0) and the phrase launchers; toggles recorded"""
    import zynqt.models.launcher as lm
    toggled = []
    monkeypatch.setattr(lm, "toggle_pad", lambda zs, chain, phrase: toggled.append((chain.chain_id, phrase)))
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1), 3: chain(3, 2)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11, (0, 2): 12}, empty={11, 12})
    return ui, ui.launcher, toggled


def tap_button(lc, mode, pads=(), long=False):
    """COPY / PASTE pressed, pads tapped while it is held (another finger), released"""
    lc.bar_press(mode, True)
    if long:
        lc.bar_hold(mode)
    for chain_id in pads:
        lc.tapPad(chain_id, 0)
    lc.bar_press(mode, False)


def test_tapping_pads_without_a_mode_starts_and_stops_them(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    lc.tapPad(2, 0)
    assert toggled == [(2, 0)]


def test_armed_copy_copies_the_next_pad_without_toggling_it_then_ends(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    tap_button(lc, "copy")                         # a quick tap arms
    assert lc.pad_mode == "copy" and by_id(lc.bar_actions())["copy"]["lit"] is True
    assert lc.bar_hint() == "Tap the pad to copy (clipboard 1)"
    lc.tapPad(1, 0)
    assert ui.pattern_editor.clipboard[0] == ("PAT", 0, 0, 10) and toggled == [] and lc.pad_mode == ""
    lc.tapPad(1, 0)                                # off again: the pad plays
    assert toggled == [(1, 0)]


def test_armed_copy_stays_on_a_pad_that_cant_be_copied(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    tap_button(lc, "copy")
    lc.tapPad(0, 0)                                # a phrase launcher
    assert lc.pad_mode == "copy" and toggled == [] and ui.infos[-1] == "This pad can't be copied"


def test_armed_paste_fills_several_pads_and_stays_until_paste_again(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    lc.select(1, 0)
    lc.copy_pad(0)
    tap_button(lc, "paste")
    assert lc.pad_mode == "paste" and lc.bar_hint() == "Tap pads to paste clipboard 1"
    lc.tapPad(2, 0)
    lc.tapPad(3, 0)
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11), (10, 12)] and toggled == []
    assert lc.pad_mode == "paste"
    tap_button(lc, "paste")                        # PASTE again: off
    assert lc.pad_mode == ""


@pytest.mark.parametrize("how", ["back", "hide", "copy"])
def test_paste_ends_with_back_another_screen_or_copy(app, monkeypatch, how):
    ui, lc, toggled = armed_ui(monkeypatch)
    lc.copy_pad(0)
    tap_button(lc, "paste")
    if how == "back":
        assert lc.back() is True and ui.shown == []    # BACK ends the mode, stays on the launcher
    elif how == "hide":
        lc.hide()
    else:
        tap_button(lc, "copy")                         # only one of them at a time
        assert lc.pad_mode == "copy"
        return
    assert lc.pad_mode == ""


def test_hold_and_tap_is_one_shot(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    tap_button(lc, "copy", pads=[1])               # hold COPY, tap a pad, release: copied, off
    assert ui.pattern_editor.clipboard[0] == ("PAT", 0, 0, 10) and lc.pad_mode == ""
    tap_button(lc, "paste", pads=[2, 3])           # hold PASTE, tap two pads, release: off
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11), (10, 12)] and lc.pad_mode == ""
    assert toggled == []


def test_hold_and_tap_while_armed_ends_the_mode_too(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    lc.copy_pad(0)
    tap_button(lc, "paste")
    tap_button(lc, "paste", pads=[2])
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11)] and lc.pad_mode == ""


def test_a_long_press_arms_clipboard_2(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    tap_button(lc, "copy", long=True)
    assert (lc.pad_mode, lc.pad_slot) == ("copy", 1) and by_id(lc.bar_actions())["copy"]["label"] == "COPY 2"
    lc.tapPad(1, 0)
    assert ui.pattern_editor.clipboard[1] == ("PAT", 0, 0, 10) and ui.pattern_editor.clipboard[0] is None


def test_the_bar_drives_the_armed_mode_through_bar_actions(app, monkeypatch):
    """BarActions.pressed: down / up of COPY; a tap from MORE's list arms it"""
    ui, lc, toggled = armed_ui(monkeypatch)
    ui._screen_obj = lambda: lc
    ui.sheet_base = lambda: None
    ui._overlay_shown = lambda: False
    ba = BarActions(ui)
    ba.refresh()
    ba.pressed("copy", True)
    ba.pressed("copy", False)
    assert lc.pad_mode == "copy" and ba.hint == "Tap the pad to copy (clipboard 1)"
    assert ba.items[0]["lit"] is True and ba.items[0]["press"] is True
    lc.disarm()
    ba.run(ba.find("copy"))                        # MORE's list: a quick press and release
    assert lc.pad_mode == "copy"
    ba.trigger("copy", True)                       # a long press: clipboard 2 (while held)
    lc.bar_press("copy", True)
    ba.trigger("copy", True)
    assert lc.pad_slot == 1


def test_the_kits_alt_keys_still_act_on_the_selected_pad(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    ui.alt_mode = True
    ui.qml_screen_objects = {"mixer": SimpleNamespace(switch=lambda i, t: False)}
    lc.select(1, 0)
    assert lc.switch(11, "B") is True and ui.pattern_editor.clipboard[0] == ("PAT", 0, 0, 10)
    assert lc.pad_mode == ""


@pytest.fixture(autouse=True)
def _scales(monkeypatch):
    from zynqt.screens import pattern_menu
    monkeypatch.setattr(pattern_menu, "scale_names", lambda cm, chan: ["Custom - None", "Chromatic", "Major"])


def test_a_long_press_opens_the_pads_sheet_in_the_daw_layout(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    edited = []
    monkeypatch.setattr(lc, "edit_pad", lambda: edited.append(1))
    lc.longPressPad(2, 0)
    assert toggled == [] and edited == [] and ui.chain_manager.active_chain.chain_id == 2
    title, options = ui.menus[-1]
    labels = [o[0] for o in options]
    assert title == "Pad: seq0.1"
    assert labels == ["Edit pattern", "Copy to clipboard 1", "Copy to clipboard 2", "Clear pattern",
                      "Rename (seq0.1)", "Sequence options", "Show in arranger", "Show as notes",
                      # the pattern's options (shared with the pattern editor's menu)
                      "> PATTERN", "Program Change (None)", "Length (4 bars)", "Steps/Beat (4)",
                      "\u2610 Loop region (whole pattern)", "Quantization (DISABLED)", "Swing Amount (0%)", "Swing Divisor (0)", "Time Humanization (0)",
                      "Velocity Humanization (0)", "Note Play Chance (0%)", "Scale (Custom - None)", "Tonic (C)",
                      "Transpose pattern", "> FILES", "Load pattern", "Save pattern", "Import from SMF",
                      "Export to SMF"]
    assert ui.state_manager.zynseq.libseq.selected == 11          # read from the pad's pattern
    ui._layout_mode = "keypad"                     # the keypad layout: edit at once, as Tk's bold press
    lc.longPressPad(2, 0)
    assert edited == [1]


def test_the_pads_sheet_actions(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    phrase_menus = []
    monkeypatch.setattr(lc, "phrase_menu", lambda chan=None: phrase_menus.append(chan))
    lc.select(1, 0)
    lc.copy_pad(0)
    lc.longPressPad(2, 0)
    opts = dict((o[0], o[1]) for o in ui.menus[-1][1])
    assert "Paste seq0.0 from clipboard 1" in opts
    opts["Paste seq0.0 from clipboard 1"]()
    assert ui.state_manager.zynseq.libseq.copied == [(10, 11)]
    opts["Copy to clipboard 2"]()
    assert ui.pattern_editor.clipboard[1] == ("PAT", 0, 1, 11)
    opts["Clear pattern"]()
    ui.confirms[-1][1]()
    assert ui.state_manager.zynseq.libseq.cleared == [11]
    opts["Length (4 bars)"]()
    title, lengths = ui.menus[-1]
    assert title == "Length" and lengths[7][0] == "2 bars"
    lengths[7][1]()                                # shorter, but the pattern is empty: at once
    assert ui.state_manager.zynseq.libseq.getBeatsInPattern(11) == 8
    opts["Rename (seq0.1)"]()
    ui.keyboards[-1][0]("A long name")
    assert ui.names[(0, 1)] == "A long n"
    opts["Sequence options"]()
    assert phrase_menus == [1]
    lc.longPressPad(0, 0)                          # the phrase launchers: their phrase options
    assert phrase_menus == [1, None]


def test_the_pads_sheet_pattern_options(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    libseq = ui.state_manager.zynseq.libseq
    lc.longPressPad(2, 0)
    opts = dict((o[0], o[1]) for o in ui.menus[-1][1])
    # none of the editor's own entries
    assert not {"Grid zoom", "Edit CC", "Undo all", "New note values", "\u2610 Record MIDI", "Clear pattern ALL"} & set(opts)
    assert not any(k.startswith(("Chord mode", "Rest-step", "Play mode", "Copy this")) for k in opts)
    emitted = len(ui.emitted)
    opts["Length (4 bars)"]()
    title, lengths = ui.menus[-1]
    assert title == "Length" and lengths[7][0] == "2 bars"
    libseq.selected = None
    lengths[7][1]()                                # not shorter than the notes: at once
    assert libseq.getBeatsInPattern(11) == 8 and libseq.selected == 11 and len(ui.emitted) > emitted
    opts["Transpose pattern"]()
    ui.menus[-1][1][1][1]()                        # up: an undo step of the pad's pattern
    assert libseq.snapshots == 1


def test_opt_on_the_launcher(app, monkeypatch):
    ui, lc, toggled = armed_ui(monkeypatch)
    phrase_menus = []
    monkeypatch.setattr(lc, "phrase_menu", lambda chan=None: phrase_menus.append(chan))
    ui._layout_mode = "keypad"
    assert lc.show_menu is None                    # the keypad's MENU: Tk's main menu
    ui._layout_mode = "daw"
    assert callable(lc.show_menu)
    lc.select(2, 0)
    lc.show_menu()                                 # a pad: its sheet, as its long press
    assert ui.menus[-1][0] == "Pad: seq0.1" and phrase_menus == []
    lc.select(0, 0)
    lc.show_menu()                                 # the main column: the phrase's options
    assert phrase_menus == [None]
    ui.chain_manager.chains[3] = chain(3, None)    # an audio chain: no pattern, no clip
    lc.select(3, 0)
    lc.show_menu()
    assert phrase_menus == [None, None]


def test_launcher_alt_f_keys_as_tk(app, monkeypatch):
    chains = {0: chain(0, 256), 1: chain(1, 0)}
    ui = launcher_ui(chains, 1, {(0, 0): 10}, alt=True)
    lc = ui.launcher
    sent = []
    mixer = SimpleNamespace(switch=lambda i, t: False, cuia_v5_zynpot_switch=lambda p: sent.append(p) or True)
    ui.qml_screen_objects = {"mixer": mixer}
    assert lc.fkey_labels() == {11: "CLIP 1", 15: "CLIP 2", 19: "ADD"}
    assert lc.switch(15, "B") is True and ui.pattern_editor.clipboard[1] == ("PAT", 0, 0, 10)
    assert lc.switch(19, "S") is True and sent == [[2, "S"]]
    ui.alt_mode = False
    assert lc.switch(15, "B") is False and lc.fkey_labels() == {}


def test_launcher_clipboard_leds_as_tk(app):
    """ALT on the launcher: F1 / F2 orange while empty, else blinking green (can paste), orange (its
    own pad), red (the pad doesn't take it); F3 orange"""
    from zynqt.screens.mixer_nav import MixerNav
    chains = {0: chain(0, 256), 1: chain(1, 0), 2: chain(2, 1)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (0, 1): 11}, alt=True)
    ui.current_screen = "launcher"
    set_leds = {}
    ui.keypad_leds = SimpleNamespace(wscolor_active="G", wscolor_active2="O", wscolor_red="R",
                                     set_led=lambda i, c: set_leds.update({i: c}),
                                     blink=lambda i, c: set_leds.update({i: "*" + c}))
    leds = list(range(16))
    MixerNav(ui).update_wsleds(leds)
    assert (set_leds[10], set_leds[11], set_leds[12]) == ("O", "O", "O")
    ui.launcher.cuia_copy([0])
    MixerNav(ui).update_wsleds(leds)
    assert set_leds[10] == "*O"                         # its own pad
    ui.chain_manager.active_chain = chains[2]
    MixerNav(ui).update_wsleds(leds)
    assert set_leds[10] == "*G"
    ui.chain_manager.active_chain = chains[0]
    MixerNav(ui).update_wsleds(leds)
    assert set_leds[10] == "*R"


def pattern_editor(mode, cc=False, copied=None, block=None):
    from zynqt.screens import pattern_editor as pem
    pe = pem.PatternEditor.__new__(pem.PatternEditor)
    pe.edit_mode, pe.cc_mode, pe.copied, pe._block, pe.cc_num = mode, cc, copied, block, 7
    pe.ui = SimpleNamespace()
    pe.knobs = []
    pe.zynpot = lambda i, d: pe.knobs.append((i, d))
    pe._ctrl = lambda n: n
    pe._loop, pe._shown = (0, 0, True), False      # no loop region
    return pe, pem


def test_pattern_editor_actions_by_mode(monkeypatch):
    """The toolbar (PatternTools.qml) has SELECT and the selection's tools, the new notes / CC#,
    CC / NOTES and PATTERN: the bar has LOOP (the loop region), undo / redo, the edit modes' knobs and,
    without multitouch, the zoom"""
    pe, pem = pattern_editor(0)
    pe._nedit = None
    monkeypatch.setattr(pem.multitouch, "current", lambda: True)
    for mode, cc, copied, block in ((0, False, None, None), (0, True, None, None),
                                    (pem.EDIT_MODE_BLOCK, False, None, [0, 0, 3, 2]),
                                    (pem.EDIT_MODE_BLOCK, False, [0, 0, 1, 1], None)):
        pe.edit_mode, pe.cc_mode, pe.copied, pe._block = mode, cc, copied, block
        assert ids(pe.bar_actions()) == ["loop", "undo", "redo"]
        assert all(a["hold"] is not None for a in pe.bar_actions())      # held: all
    monkeypatch.setattr(pem.multitouch, "current", lambda: False)
    pe.edit_mode = 0
    assert ids(pe.bar_actions()) == ["loop", "undo", "redo", "zoom_out", "zoom_in"]
    for mode in (pem.EDIT_MODE_SINGLE, pem.EDIT_MODE_MULTI):
        pe, _ = pattern_editor(mode)
        pe._nedit = None
        a = pe.bar_actions()
        assert ids(a) == ["param_prev", "param_next", "dec", "inc", "undo", "redo"]
        for x in a[:4]:
            x["tap"]()
        # the parameter editor's knobs: 3 the parameter, 2 its value
        assert pe.knobs == [(3, -1), (3, 1), (2, -1), (2, 1)]


def test_pattern_editor_paste_keeps_tks_clipboard_format(app):
    chains = {1: chain(1, 0)}
    ui = launcher_ui(chains, 1, {(0, 0): 10, (1, 0): 12}, empty={12})
    pe = ui.pattern_editor
    pe.phrase, pe.sequence, pe.pattern = 1, 0, 12
    ui.launcher.cuia_copy([0])                        # from the launcher (phrase 0)
    pe.cuia_paste([0])
    assert ui.state_manager.zynseq.libseq.copied == [(10, 12)] and ui.names[(1, 0)] == "seq0.0"
    pe.clipboard[1] = ("CLP", 0, 16, "proc")          # an audio clip: not for a pattern
    pe.cuia_paste([1])
    assert ui.infos[-1] == "Nothing to paste"


# --- DawBar.qml ---------------------------------------------------------------------------------------

DAWBAR = r"""
import sys, time, json
from PySide6.QtCore import (Q_ARG, Q_RETURN_ARG, QCoreApplication, QEvent, QEventLoop, QMetaObject, QObject, Property,
                            QPointF, Qt, QUrl, Signal, Slot)
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
app = QGuiApplication([])
qml_dir = sys.argv[1]

class Leds(QObject):
    changed = Signal()
    @Property("QVariantList", notify=changed)
    def colors(self): return []
    @Property("QVariantList", notify=changed)
    def lit(self): return []

class Actions(QObject):
    changed = Signal()
    def __init__(self, parent):
        super().__init__(parent)
        self._items = []
        self.log = []
    @Property("QVariantList", notify=changed)
    def items(self): return self._items
    def set(self, n, inactive=(), press=()):
        self._items = [{"id": f"a{i}", "label": f"A{i}", "glyph": "", "title": f"A{i}", "lit": i == 0,
                        "toggle": i == 0, "active": i not in inactive, "hold": True, "press": i in press}
                       for i in range(n)]
        self.changed.emit()
    @Slot(str, bool)
    def pressed(self, i, down): self.log.append(f"pressed:{i}:{int(down)}")
    @Slot(str, bool)
    def trigger(self, i, held): self.log.append(f"trigger:{i}:{int(held)}")
    @Slot("QVariantList")
    def overflow(self, entries):
        self.log.append("more:" + ",".join(("bar." if e["bar"] else "") + e["id"] for e in entries))

class Zyn(QObject):
    changed = Signal()
    def __init__(self):
        super().__init__()
        self._leds = Leds(self)
        self._actions = Actions(self)
    @Property(QObject, constant=True)
    def keypadLeds(self): return self._leds
    @Property(QObject, constant=True)
    def barActions(self): return self._actions
    @Property(bool, notify=changed)
    def canGoBack(self): return True
    @Property(bool, notify=changed)
    def altMode(self): return False
    @Property(str, notify=changed)
    def baseScreen(self): return "mixer"
    @Property(str, notify=changed)
    def layoutPanel(self): return "mixer"
    @Property("QVariantMap", notify=changed)
    def status(self): return {"tempo": 120.0}
    @Slot(str, bool)
    def barPress(self, name, held): self._actions.log.append(f"press:{name}:{int(held)}")

engine = QQmlEngine()
zyn = Zyn()
engine.rootContext().setContextProperty("zyn", zyn)

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

keep = []   # components and their windows (else collected)

def make(w, h, scale):
    c = QQmlComponent(engine)
    c.setData((('import QtQuick\nimport "file://' + qml_dir + '"\n'
               'Window { id: win; width: %d; height: 200; visible: true\n'
               '  Component.onCompleted: { Theme.screenWidth = %d; Theme.screenHeight = %d; Theme.uiScale = %f }\n'
               '  property alias bar: bar\n'
               '  DawBar { id: bar; width: parent.width; height: Theme.barHeight }\n'
               '  function shown() { const out = []; for (const b of bar.buttons) {\n'
               '      if (b.spacer || b.group || b.prio > bar.maxPrio) continue\n'
               '      if (b.ctx !== undefined) { const it = bar.ctxItem(b.ctx); out.push("[" + (it ? it.id : "") + "]") }\n'
               '      else out.push(b.id) }\n'
               '    return out.join(" ") + " @" + bar.buttonWidth }\n'
               '  function slotX(id) { let x = 0; for (const b of bar.buttons) {\n'
               '      if (b.prio > bar.maxPrio) continue\n'
               '      const w = b.spacer ? bar.spacerWidth : b.group ? bar.groupGap : bar.buttonWidth\n'
               '      if (b.id === id) return x + w / 2\n'
               '      x += w }\n'
               '    return -1 } }') % (w, w, h, scale)).encode(), QUrl())
    win = c.create()
    if win is None:
        sys.exit(c.errorString())
    keep.append((c, win))
    spin(100)
    return win

clock = [1000]
def send(win, kind, x, y, buttons, dt):
    clock[0] += dt
    p = QPointF(x, y)
    button = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
    ev = QMouseEvent(kind, p, p, win.mapToGlobal(p), button, buttons, Qt.NoModifier)
    ev.setTimestamp(clock[0])
    QCoreApplication.sendEvent(win, ev)
    spin(5)

def call(win, name, *args):
    # a function of the QML window
    return QMetaObject.invokeMethod(win, name, Qt.DirectConnection, Q_RETURN_ARG("QVariant"),
                                    *[Q_ARG("QVariant", x) for x in args])

out = {}
cases = [("1280x800@1", 1280, 800, 1.0), ("1280x800@1.5", 853, 533, 1.5), ("1280x800@2", 640, 400, 2.0),
         ("800x480", 800, 480, 1.0)]
for name, w, h, scale in cases:
    win = make(w, h, scale)
    for n in (0, 2, 4, 6):
        zyn._actions.set(n)
        spin(30)
        out[f"{name}/{n}"] = call(win, "shown")
    win.close()
    spin(30)

# Taps on 1280x800@1 with 6 actions: an action, its long press, MORE, an inactive one, a bar button
win = make(1280, 800, 1.0)
zyn._actions.set(6, inactive=(1,))
spin(30)
def tap_slot(slot, hold=False):
    sx = call(win, "slotX", slot)
    send(win, QEvent.MouseButtonPress, sx, 20, Qt.LeftButton, 400)
    spin(1100 if hold else 30)
    send(win, QEvent.MouseButtonRelease, sx, 20, Qt.NoButton, 1100 if hold else 50)
    spin(50)
tap_slot("ctx0")
tap_slot("ctx0", hold=True)
tap_slot("ctx1")
tap_slot("ctx3")
tap_slot("stop", hold=True)
tap_slot("tempo")
out["log"] = " ".join(zyn._actions.log)
zyn._actions.log.clear()
win.close()
# MORE at 150 %: the actions and the bar's buttons left out
win = make(853, 533, 1.5)
zyn._actions.set(4)
spin(30)
tap_slot("ctx2")
out["log150"] = " ".join(zyn._actions.log)
zyn._actions.log.clear()
win.close()
# A hold-to-act action (the launcher's COPY): down / up, a tap is no trigger, a long press is
win = make(1280, 800, 1.0)
zyn._actions.set(2, press=(1,))
spin(30)
tap_slot("ctx1")
tap_slot("ctx1", hold=True)
out["logpress"] = " ".join(zyn._actions.log)
print("RESULT " + json.dumps(out))
"""


def test_the_bar_shows_the_screens_actions_and_overflows(tmp_path):
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "dawbar.py"
    script.write_text(DAWBAR)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml")], capture_output=True,
                         text=True, env=env, timeout=120)
    assert out.returncode == 0, out.stderr[-3000:]
    import json
    line = next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))
    r = json.loads(line[len("RESULT "):])
    left = "menu mixer pads chain step"
    right = "stop record play tempo alt options zs3 help"
    # 1280x800 at 100 %: every button, four slots for the screen's actions (73 px each; the groups'
    # gaps between them)
    assert r["1280x800@1/0"] == f"{left} [] [] [] [] {right} @73"
    assert r["1280x800@1/2"] == f"{left} [a0] [a1] [] [] {right} @73"
    assert r["1280x800@1/4"] == f"{left} [a0] [a1] [a2] [a3] {right} @73"
    assert r["1280x800@1/6"] == f"{left} [a0] [a1] [a2] [more] {right} @73"
    # 150 %: ALT, TEMPO and ⓘ left out: they take the free slots, else go under MORE
    right150 = "stop record play options zs3"
    assert r["1280x800@1.5/0"] == f"{left} [tempo] [alt] [help] {right150} @62"
    assert r["1280x800@1.5/2"] == f"{left} [a0] [a1] [more] {right150} @62"
    assert r["1280x800@1.5/6"] == f"{left} [a0] [a1] [more] {right150} @62"
    # 200 % (640x400): one slot, MORE
    assert r["1280x800@2/0"] == "menu mixer chain step [more] stop play options zs3 @67"
    assert r["1280x800@2/4"] == "menu mixer chain step [more] stop play options zs3 @67"
    # 800x480: all of them, narrower
    assert r["800x480/4"] == f"{left} [a0] [a1] [a2] [a3] {right} @45"
    # taps: the action, its long press, the inactive one (nothing), MORE (the rest), STOP held, TEMPO
    assert r["log"] == "trigger:a0:0 trigger:a0:1 more:a3,a4,a5 press:stop:1 press:tempo:0"
    assert r["log150"] == "more:a2,a3,bar.tempo,bar.alt,bar.help"
    assert r["logpress"] == "pressed:a1:1 pressed:a1:0 pressed:a1:1 trigger:a1:1 pressed:a1:0"


# --- LauncherPad.qml: the long press ------------------------------------------------------------------

PAD = r"""
import sys, time, json
from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QObject, Property, QPointF, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickItem
app = QGuiApplication([])
qml_dir, theme = sys.argv[1], sys.argv[2]

class Launcher(QObject):
    padChanged = Signal(int, int)
    padsChanged = Signal()
    def __init__(self):
        super().__init__()
        self.log = []
    @Slot(int, int, result="QVariantMap")
    def padInfo(self, c, p): return {"title": "Kick", "hasSequence": True, "loops": []}
    @Slot(int, int)
    def tapPad(self, c, p): self.log.append("tap")
    @Slot(int, int)
    def longPressPad(self, c, p): self.log.append("long")

engine = QQmlEngine()
if theme:
    from PySide6.QtQml import QQmlFileSelector
    selector = QQmlFileSelector(engine)
    selector.setExtraSelectors([theme])
launcher = Launcher()
engine.rootContext().setContextProperty("zyn", None)
engine.rootContext().setContextProperty("testLauncher", launcher)
c = QQmlComponent(engine)
c.setData(('import QtQuick\nimport "file://' + qml_dir + '"\n'
           'Window { id: win; width: 300; height: 200; visible: true\n'
           '  LauncherPad { id: pad; objectName: "pad"; launcher: testLauncher; width: 120; height: 80; chainId: 1; phrase: 0 } }').encode(), QUrl())
w = c.create()
if w is None:
    sys.exit(c.errorString())

def spin(ms):
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        app.processEvents(QEventLoop.AllEvents, 5)

clock = [1000]
def send(kind, buttons, dt):
    clock[0] += dt
    p = QPointF(60, 40)
    ev = QMouseEvent(kind, p, p, w.mapToGlobal(p), Qt.LeftButton, buttons, Qt.NoModifier)
    ev.setTimestamp(clock[0])
    QCoreApplication.sendEvent(w, ev)

def ring():
    pad = w.findChild(QQuickItem, "pad")
    rings = [i for i in pad.findChildren(QQuickItem) if "PadHoldRing" in i.metaObject().className()]
    return rings[0].property("visible") if rings else None

spin(200)
out = {}
send(QEvent.MouseButtonPress, Qt.LeftButton, 400)
spin(300)
out["ring"] = ring()
out["before"] = list(launcher.log)
spin(400)                     # past 0.5 s, still held
out["held"] = list(launcher.log)
send(QEvent.MouseButtonRelease, Qt.NoButton, 700)
spin(100)
out["released"] = list(launcher.log)
out["ringAfter"] = ring()
launcher.log.clear()
send(QEvent.MouseButtonPress, Qt.LeftButton, 400)
spin(60)
send(QEvent.MouseButtonRelease, Qt.NoButton, 60)
spin(100)
out["tap"] = list(launcher.log)
print("RESULT " + json.dumps(out))
"""


@pytest.mark.parametrize("theme", ["", "slate", "classic"])
def test_a_long_press_on_a_pad_fires_at_the_threshold_with_feedback(tmp_path, theme):
    """The ring shows while held; the long press fires at 0.5 s while still held, and the release
    after it is no tap; a quick tap is"""
    pytest.importorskip("PySide6.QtQuick")
    script = tmp_path / "pad.py"
    script.write_text(PAD)
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    out = subprocess.run([sys.executable, str(script), str(REPO / "zynqt" / "qml"), theme], capture_output=True,
                         text=True, env=env, timeout=60)
    assert out.returncode == 0, out.stderr[-3000:]
    import json
    r = json.loads(next(x for x in out.stdout.splitlines() if x.startswith("RESULT "))[len("RESULT "):])
    assert r["ring"] is True and r["before"] == []
    assert r["held"] == ["long"] and r["released"] == ["long"] and r["ringAfter"] is False
    assert r["tap"] == ["tap"]


# --- the control pane's breadcrumbs ----------------------------------------------------------------

def crumb_ui(history, current, banks=3):
    ui = SimpleNamespace(screen_history=list(history), current_screen=current, switched=[])
    ui.current_processor = SimpleNamespace(get_bank_list=lambda: [[f"b{i}", i, f"Bank {i}"] for i in range(banks)])
    ui.presented = lambda: ("chain_control", ui.current_screen, None) if "chain_control" in ui.screen_history \
        else (ui.current_screen, None, None)
    ui._many_banks = lambda: ZynUI._many_banks(ui)
    ui.pane_stack = lambda: ZynUI.pane_stack(ui)
    ui.paneJump = lambda k: ZynUI.paneJump(ui, k)
    ui.PANE_CRUMB_LABELS = ZynUI.PANE_CRUMB_LABELS

    def back():
        ui.current_screen = ui.screen_history.pop()
    ui.back = back
    ui.zynswitch = lambda i, t: ui.switched.append((i, t))
    return ui


def test_the_panes_crumbs_and_jumps():
    crumbs = ZynUI.paneCrumbs.fget
    ui = crumb_ui(["mixer", "chain_control", "processor_options"], "preset")
    # the presets opened from the options: the bank list before them (more than one bank)
    assert [(c["label"], c["current"]) for c in crumbs(ui)] == \
        [("Options", False), ("Bank", False), ("Preset", True)]
    ZynUI.paneJump(ui, 1)                    # the bank crumb: the presets' switch rule
    assert ui.switched == [(1, "S")] and ui.current_screen == "preset"
    ZynUI.paneJump(ui, 0)                    # back to the options
    assert ui.current_screen == "processor_options" and ui.screen_history == ["mixer", "chain_control"]
    # through the bank list: no extra crumb; one bank: none
    ui = crumb_ui(["mixer", "chain_control", "processor_options", "bank"], "preset")
    assert [c["label"] for c in crumbs(ui)] == ["Options", "Bank", "Preset"]
    ZynUI.paneJump(ui, 1)
    assert ui.current_screen == "bank" and ui.switched == []
    ui = crumb_ui(["mixer", "chain_control", "processor_options"], "preset", banks=1)
    assert [c["label"] for c in crumbs(ui)] == ["Options", "Preset"]
    # no pane: no crumbs
    assert crumbs(crumb_ui(["mixer"], "preset")) == []
