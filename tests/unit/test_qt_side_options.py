"""The daw layout's options beside the preset and bank lists (docs/qt-daw-actions.md "Presets and
banks"): the selected entry's options (OPT's menu) in the info pane's place; the presets' without
the rescan (OPT's menu keeps it); a tap runs the option (the favourite toggle doesn't open the
menu); none in the keypad layout, and the banks' only when the bank has options"""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_gui_thread import app  # noqa: E402,F401
from tests.unit.test_qt_screen_signals import screen_ui  # noqa: E402
from zynqt.screens.base import entry  # noqa: E402
from zynqt.screens.chain_screens import Bank, Preset  # noqa: E402


class Engine:
    def __init__(self, user):
        self.user, self.favs, self.renamed = user, set(), []

    def is_preset_fav(self, p):
        return p[0] in self.favs

    def is_preset_user(self, p):
        return self.user

    def save_preset(self, *a):
        pass

    def rename_user_bank(self, bank, name):
        self.renamed.append(name)

    def delete_user_bank(self, bank):
        pass


def ui_for(mode="daw", user=True, eng_code="JV/x"):
    ui = screen_ui()
    ui.chain_manager = None
    ui._layout_mode = mode
    eng = Engine(user)
    proc = SimpleNamespace(engine=eng, eng_code=eng_code, bank_info=["b0", 0, "Bank 0"], preset_info=None,
                           get_bank_list=lambda: [["b0", 0, "Bank 0"]], get_basepath=lambda: "P")
    proc.load_preset_list = lambda: None

    def toggle(p):
        eng.favs.symmetric_difference_update({p[0]})
    proc.toggle_preset_fav = toggle
    ui.current_processor = proc
    ui.options = []
    ui.show_options = lambda title, options, *a: ui.options.append(title)
    ui.show_keyboard = lambda action, text, title: action("New name")
    return ui, eng


def presets(ui):
    preset = Preset(ui)
    preset.flat = False
    preset.fill = lambda keep=False: None
    preset.set_entries([entry("P1", data=["p1", 0, "P1"]), entry("P2", data=["p2", 1, "P2"])], 0)
    return preset


def test_the_preset_options_beside_the_list_without_the_rescan(app):
    ui, eng = ui_for()
    preset = presets(ui)
    titles = [e["title"] for e in preset.sideEntries]
    assert preset.sideTitle == "Options"
    assert titles[0] == "\u2610 Favourite" and "Save" in titles and "Save new preset" in titles
    assert "Scan for new presets" not in titles
    assert [e["header"] for e in preset.sideEntries if e["title"] == "Global"] == [True]
    # OPT's menu keeps it
    built = preset.preset_options()
    assert "Scan for new presets" in [o[0] for o in built[1]]
    # a tap: the favourite toggles, no menu opens
    preset.sideSelect(0)
    assert eng.favs == {"p1"} and ui.options == []
    assert preset.sideEntries[0]["title"] == "\u2612 Favourite"


def test_no_side_options_in_the_keypad_layout(app):
    ui, eng = ui_for(mode="keypad")
    preset = presets(ui)
    assert preset.sideEntries == [] and preset.sideTitle == ""


def test_the_bank_options_beside_the_list(app):
    ui, eng = ui_for()
    bank = Bank(ui)
    bank.set_entries([entry("Bank 0", data=["b0", 0, "Bank 0"])], 0)
    assert [e["title"] for e in bank.sideEntries] == ["Rename", "Delete"]
    bank.fill = lambda: None
    bank.sideSelect(0)
    assert eng.renamed == ["New name"]
    # a bank without options (not the user's): no side list, the menu says so
    ui, eng = ui_for(user=False)
    bank = Bank(ui)
    bank.set_entries([entry("Bank 0", data=["b0", 0, "Bank 0"])], 0)
    assert bank.sideEntries == [] and bank.sideTitle == ""
    bank.show_bank_options()
    assert ui.options == ["Bank options"]
