"""Admin "Auto MIDI channel" (ZYNTHIAN_UI_AUTO_MIDI_CHAN): a new chain that needs a MIDI channel
takes the lowest one no chain uses (not the master channel) instead of asking for it; when all
are used, or with the setting off, the MIDI channel screen asks as before. The Qt side:
test_qt_auto_midi_chan.py."""

from types import SimpleNamespace

import pytest

import zynconf
from zyngine.zynthian_chain_manager import zynthian_chain_manager
from zyngui import zynthian_admin_settings, zynthian_gui_config
from zyngui.zynthian_gui import zynthian_gui


def chain_manager(*chans):
    cm = zynthian_chain_manager.__new__(zynthian_chain_manager)
    cm.chains = {i: SimpleNamespace(midi_chan=chan) for i, chan in enumerate(chans)}
    return cm


@pytest.fixture
def no_master(monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "master_midi_channel", -1, raising=False)


def test_the_lowest_free_channel(no_master):
    assert chain_manager().get_auto_midi_chan() == 0
    assert chain_manager(0, 1, 3).get_auto_midi_chan() == 2
    # chains without a channel, on all channels or on internal ones (>15) don't take one
    assert chain_manager(None, 0xffff, 16, 0).get_auto_midi_chan() == 1


def test_the_master_channel_is_skipped(monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "master_midi_channel", 1, raising=False)
    assert chain_manager(0).get_auto_midi_chan() == 2


def test_none_when_all_are_used(no_master, monkeypatch):
    assert chain_manager(*range(16)).get_auto_midi_chan() is None
    monkeypatch.setattr(zynthian_gui_config, "master_midi_channel", 15, raising=False)
    assert chain_manager(*range(15)).get_auto_midi_chan() is None


# Tk: zynthian_gui.modify_chain (a bare instance, as tests/unit/test_screen_history_options.py)

def tk_modify_chain(monkeypatch, auto, chans):
    monkeypatch.setattr(zynthian_gui_config, "auto_midi_chan", auto)
    gui = zynthian_gui.__new__(zynthian_gui)
    gui.chain_manager = chain_manager(*chans)
    calls = []
    gui.modify_chain = lambda: calls.append(("create", gui.modify_chain_status["midi_chan"]))
    gui.show_screen = lambda name: calls.append(("show", name))
    gui.screens = {"midi_chan": SimpleNamespace(set_mode=lambda mode, chan_all=False: calls.append(("mode", mode)))}
    zynthian_gui.modify_chain(gui, {"type": "MIDI Synth", "engine": "SY", "midi_thru": False, "audio_thru": False})
    return calls


def test_tk_takes_the_free_channel(no_master, monkeypatch):
    assert tk_modify_chain(monkeypatch, True, [0]) == [("create", 1)]


@pytest.mark.parametrize("auto, chans", [(False, []), (True, range(16))])
def test_tk_asks(no_master, monkeypatch, auto, chans):
    assert tk_modify_chain(monkeypatch, auto, chans) == [("mode", "ADD"), ("show", "midi_chan")]


def test_the_toggle_is_saved(monkeypatch):
    saved = []
    monkeypatch.setattr(zynconf, "save_config", saved.append)
    monkeypatch.setattr(zynthian_gui_config, "auto_midi_chan", 0)
    zynthian_admin_settings.toggle_auto_midi_chan()
    assert zynthian_gui_config.auto_midi_chan
    zynthian_admin_settings.toggle_auto_midi_chan()
    assert not zynthian_gui_config.auto_midi_chan
    assert saved == [{"ZYNTHIAN_UI_AUTO_MIDI_CHAN": "1"}, {"ZYNTHIAN_UI_AUTO_MIDI_CHAN": "0"}]
