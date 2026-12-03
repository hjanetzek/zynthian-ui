"""zyngui.zynthian_gui_main_menu: which buttons the 3-column (small screen) main menu has (bare instance)."""

from types import SimpleNamespace

import pytest

from zyngui import zynthian_gui_config
from zyngui.zynthian_gui_main_menu import zynthian_gui_main_menu

CUIAS = ("cuia_add_chain", "cuia_screen_chain_manager", "midi_in_config", "midi_out_config",
         "cuia_screen_admin", "cuia_power", "cuia_screen_snapshot", "cuia_screen_zs3", "cuia_tempo")


def titles(wiring_layout, monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "wiring_layout", wiring_layout)
    menu = zynthian_gui_main_menu.__new__(zynthian_gui_main_menu)
    menu.columns = 3
    menu.zyngui = SimpleNamespace(capture_log_fname=None, **{name: lambda: None for name in CUIAS})
    return [node["title"] for node in menu._get_config()]


@pytest.mark.parametrize("wiring_layout", ["MCP23017_ZynScreen", "DUMMIES", "EMULATOR"])
def test_kits_without_buttons_reach_snapshots_zs3_tempo(wiring_layout, monkeypatch):
    # V4 and other kits have no buttons for these screens: the menu is the way to them
    t = titles(wiring_layout, monkeypatch)
    assert t[:9] == ["Add\nChain", "Chain\nManager", "Clean", "MIDI\nInput", "MIDI\nOutput",
                     "Play &\nRecord", "Admin", "Capture\nWorkflow", "Power"]
    assert t[9:] == ["Snapshots", "ZS3s", "Tempo"]


@pytest.mark.parametrize("wiring_layout", ["V5", "Z2_V1"])
def test_v5_z2_keep_the_3x3_menu(wiring_layout, monkeypatch):
    # their buttons open snapshots, ZS3s and tempo
    assert len(titles(wiring_layout, monkeypatch)) == 9
