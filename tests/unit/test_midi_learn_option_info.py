"""The control options' info texts and help pages, shared by the Tk and Qt UIs
(zyngui.zynthian_midi_learn_data, upstream #1819)"""

from pathlib import Path

from zyngui.zynthian_midi_learn_data import CC_MODE_HELP, CONTROL_OPTION_INFO, CONTROL_OPTIONS_HELP

ICONS = Path(__file__).resolve().parents[2] / "icons"


def test_every_option_has_a_text_and_an_icon_that_exists():
    for key, (text, icon) in CONTROL_OPTION_INFO.items():
        assert text and isinstance(text, str), key
        assert icon is None or (ICONS / icon).is_file(), (key, icon)


def test_the_options_zynthian_gui_control_shows():
    assert {"chain_ctrl", "clear", "touchpad", "x_axis", "y_axis", "automate", "latch", "debounce", "cc_mode",
            "cc_range", "chain_learn", "global_learn", "learned_inputs", "unlearn",
            "unlearn_all"} <= set(CONTROL_OPTION_INFO)


def test_help_pages():
    assert CONTROL_OPTIONS_HELP == "control_options.html"
    assert CC_MODE_HELP == "midi_cc_relative_learn.html"
