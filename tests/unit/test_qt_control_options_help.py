"""The Qt control options (a long press on a controller) show zynthian_gui_control's info texts
and icons and open its help pages (upstream #1819): control_options.html for the options,
midi_cc_relative_learn.html for the CC mode choice; other menus keep the generic page."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
ui_mod = pytest.importorskip("zynqt.ui")

from zyngui.zynthian_midi_learn_data import CC_MODE_HELP, CONTROL_OPTION_INFO, CONTROL_OPTIONS_HELP  # noqa: E402
from zynqt.screens import controller_options as co  # noqa: E402
from zynqt.screens.snapshots import Options  # noqa: E402


class UI:
    def __init__(self):
        self.menus = []
        self.state_manager = SimpleNamespace(zctrl_x=None, zctrl_y=None)

    def show_options(self, title, options, selected=0, help_fpath=None):
        self.menus.append((title, options, help_fpath))


class ChainManager:
    def get_midi_binding_from_zctrl(self, zctrl, *args, filter_automate=True):
        # bound globally to CC 21, not automated
        return [] if args else [(0x15, "global")]

    def unpack_midi_bind_key(self, key):
        return 21, 0, 0, 0


def cc_with(zctrl):
    return SimpleNamespace(controllers=[SimpleNamespace(zctrl=zctrl)], ui=UI(), chain_manager=ChainManager(),
                           special_processor=object(), exit_midi_learn=lambda: None, _is_key_range=lambda: False,
                           midi_learn=lambda *a: None, midi_unlearn_action=lambda: None, refresh_bindings=lambda: None,
                           midi_restore_defaults_action=lambda: None)


def zctrl(**kw):
    z = dict(name="Cutoff", is_path=False, is_toggle=False, midi_cc_mode=0, range_reversed=False,
             processor=SimpleNamespace(), midi_cc_momentary_switch=0, midi_cc_debounce=0, midi_cc=None,
             midi_autolearn=True)
    z.update(kw)
    return SimpleNamespace(**z)


def entries(menu):
    return {label: (info, icon) for label, action, info, icon in menu[1] if action}


def test_control_options_info_and_help():
    cc = cc_with(zctrl())
    co.show_controller_options(cc, 0)
    title, _, help_fpath = cc.ui.menus[-1]
    assert title == "Control options: Cutoff" and help_fpath == CONTROL_OPTIONS_HELP
    e = entries(cc.ui.menus[-1])
    assert e["☐ X-axis"] == tuple(CONTROL_OPTION_INFO["x_axis"])
    assert e["☐ Y-axis"] == tuple(CONTROL_OPTION_INFO["y_axis"])
    assert e["☐ Automate"] == tuple(CONTROL_OPTION_INFO["automate"])
    assert e["Absolute Mode"] == tuple(CONTROL_OPTION_INFO["cc_mode"])
    assert e["CC Value Range"] == tuple(CONTROL_OPTION_INFO["cc_range"])
    assert e["Chain learn..."] == tuple(CONTROL_OPTION_INFO["chain_learn"])
    assert e["Global learn..."] == tuple(CONTROL_OPTION_INFO["global_learn"])
    assert e["Learned MIDI Inputs"] == tuple(CONTROL_OPTION_INFO["learned_inputs"])
    assert e["Unlearn [CH1, CC21]"] == tuple(CONTROL_OPTION_INFO["unlearn"])
    assert e["Unlearn all controls"] == tuple(CONTROL_OPTION_INFO["unlearn_all"])
    assert e["Restore all default bindings"] == tuple(CONTROL_OPTION_INFO["restore_all_defaults"])
    assert all(info for info, icon in e.values())


def test_toggle_options_info():
    cc = cc_with(zctrl(is_toggle=True))
    co.show_controller_options(cc, 0)
    e = entries(cc.ui.menus[-1])
    assert e["☐ Momentary => Latch"] == tuple(CONTROL_OPTION_INFO["latch"])
    assert e["☐ Debounce"] == tuple(CONTROL_OPTION_INFO["debounce"])


def test_path_options_info_and_help():
    cc = cc_with(zctrl(is_path=True))
    co.show_controller_options(cc, 0)
    assert cc.ui.menus[-1][2] == CONTROL_OPTIONS_HELP
    assert entries(cc.ui.menus[-1])["Clear"] == tuple(CONTROL_OPTION_INFO["clear"])


def test_cc_mode_choice_opens_the_relative_learn_page():
    cc = cc_with(zctrl())
    co.show_controller_options(cc, 0)
    pick = next(action for label, action, info, icon in cc.ui.menus[-1][1] if label == "Absolute Mode")
    pick()
    title, options, help_fpath = cc.ui.menus[-1]
    assert title == "CC mode" and help_fpath == CC_MODE_HELP
    assert options[0][2] == "Controller sends absolute value:\n0—127"


def test_option_screen_help_page_first():
    """ZynUI._help_topic on the option screen: the menu's page first, then the generic ones; a
    menu configured without one has the generic ones only (zynthian_gui_option.get_help_fpath)"""
    screen = SimpleNamespace(kind="list")
    Options.config(screen, "Control options: Cutoff", [], 0, CONTROL_OPTIONS_HELP)
    ui = SimpleNamespace(current_screen="option", list_screens={"option": screen})
    assert ui_mod.ZynUI._help_topic(ui) == [CONTROL_OPTIONS_HELP, "option.html", "selector.html"]
    Options.config(screen, "Other menu", [])
    assert ui_mod.ZynUI._help_topic(ui) == ["option.html", "selector.html"]
