"""The engine list ("Add instrument") ends each category with "Disabled (N)": the category's
disabled engines, reachable without the long press (knob 4 / SELECT bold), which the touch / DAW
layout lacks. Picking one enables it, saves the engine config and returns to the enabled list
with it selected."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")

from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from zynqt.screens.chain_screens import Engine  # noqa: E402

CATS = ["Synth", "Sampler", "Other"]


class FakeChainManager:
    def __init__(self, engines):
        # engines: {code: (category, enabled)}
        self.engine_info = {code: {"TITLE": f"Engine {code}", "CAT": cat, "ENABLED": enabled, "EDIT": 0,
                                   "DESCR": "", "QUALITY": 3, "COMPLEX": 1}
                            for code, (cat, enabled) in engines.items()}
        self.saved = 0

    def get_engine_info(self):
        pass

    def save_engine_info(self):
        self.saved += 1

    def filtered_engines_by_cat(self, etype, all=False):
        result = {cat: {} for cat in CATS}
        for code, info in self.engine_info.items():
            if info["ENABLED"] or all:
                result[info["CAT"]][code] = info
        return {cat: engines for cat, engines in result.items() if engines}


def engine_screen(engines, proc_type="MIDI Synth"):
    cm = FakeChainManager(engines)
    ui = SimpleNamespace(state_manager=None, chain_manager=cm, infos=[], modified=[],
                         chain_edit=SimpleNamespace(status={"type": proc_type}))
    ui.show_info = lambda text, ms=2500: ui.infos.append(text)
    ui.modify_chain = lambda: ui.modified.append(dict(ui.chain_edit.status))
    screen = Engine(ui)
    screen.build()
    return screen, cm, ui


def titles(screen):
    return [e["title"] for e in screen.entries]


def test_disabled_entry_with_count_at_the_end_of_the_category(app):
    screen, _, _ = engine_screen({"A": ("Synth", True), "B": ("Synth", False), "C": ("Synth", False),
                                  "D": ("Sampler", True)})
    assert screen.categories == ["Synth", "Sampler"]
    assert titles(screen) == ["Engine A", "Disabled (2)"]
    screen.setCategory(1)
    assert titles(screen) == ["Engine D"]          # nothing disabled there: no entry


def test_category_with_only_disabled_engines_is_listed(app):
    screen, _, _ = engine_screen({"A": ("Synth", True), "S": ("Sampler", False)})
    assert screen.categories == ["Synth", "Sampler"]
    screen.setCategory(1)
    assert titles(screen) == ["Disabled (1)"]


def test_enabling_via_the_disabled_entry(app):
    screen, cm, ui = engine_screen({"A": ("Synth", True), "B": ("Synth", False), "C": ("Synth", False)})
    screen.activate(1)                            # "Disabled (2)"
    assert screen.disabled_cat == "Synth"
    assert titles(screen) == ["Engine B", "Engine C"]
    assert screen.title.endswith("/Disabled")
    assert not ui.modified
    screen.activate(1)                            # Engine C: enabled, saved, back to the list
    assert cm.engine_info["C"]["ENABLED"] and cm.engine_info["C"]["EDIT"] == 1
    assert cm.saved == 1
    assert screen.disabled_cat is None
    assert titles(screen) == ["Engine A", "Engine C", "Disabled (1)"]
    assert screen.entries[screen.index]["data"] == "C"
    assert not ui.modified                        # as Tk: enabling doesn't add it yet
    screen.activate(screen.index)                 # then it's added as usual
    assert ui.modified[-1]["engine"] == "C"


def test_last_disabled_engine_enabled_removes_the_entry(app):
    screen, cm, _ = engine_screen({"A": ("Synth", True), "B": ("Synth", False)})
    screen.activate(1)
    screen.activate(0)
    assert titles(screen) == ["Engine A", "Engine B"]


def test_back_from_the_disabled_list(app):
    screen, cm, _ = engine_screen({"A": ("Synth", True), "B": ("Synth", False)})
    screen.activate(1)
    assert screen.back() is True
    assert screen.disabled_cat is None
    assert titles(screen) == ["Engine A", "Disabled (1)"]
    assert cm.saved == 0
    assert screen.back() is False                 # then BACK leaves the screen


def test_category_change_leaves_the_disabled_list(app):
    screen, _, _ = engine_screen({"A": ("Synth", True), "B": ("Synth", False), "D": ("Sampler", True)})
    screen.activate(1)
    screen.setCategory(1)
    assert screen.disabled_cat is None
    assert titles(screen) == ["Engine D"]


def test_none_entry_and_disabled_entry_for_effects(app):
    screen, _, _ = engine_screen({"A": ("Other", True), "B": ("Other", False)}, proc_type="Audio Effect")
    assert titles(screen) == ["None", "Engine A", "Disabled (1)"]


def test_long_press_list_unchanged(app):
    screen, cm, _ = engine_screen({"A": ("Synth", True), "B": ("Synth", False)})
    screen.activate(0, "B")
    assert screen.show_all
    assert titles(screen) == ["☒ Engine A", "☐ Engine B"]
    screen.activate(1)
    assert cm.engine_info["B"]["ENABLED"] and cm.saved == 0
    assert screen.back() is True
    assert cm.saved == 1
    assert titles(screen) == ["Engine A", "Engine B"]
