"""Admin "Auto MIDI channel" in the Qt UI (zynqt.chain_edit.ChainEdit.next_step): a new chain
takes the lowest free MIDI channel instead of the MIDI channel screen; with none free or the
setting off it asks. The channel rule: test_auto_midi_chan.py."""

from types import SimpleNamespace

import pytest

from zyngui import zynthian_gui_config
from zynqt import chain_edit
from tests.unit.test_auto_midi_chan import chain_manager, no_master  # noqa: F401 (fixture)


def qt_next_step(monkeypatch, auto, chans):
    monkeypatch.setattr(zynthian_gui_config, "auto_midi_chan", auto)
    ce = chain_edit.ChainEdit(SimpleNamespace(chain_manager=chain_manager(*chans)))
    monkeypatch.setattr(ce, "_add_chain", lambda: ("done", ce.status["midi_chan"]))
    ce.start({"type": "MIDI Synth", "engine": "SY", "midi_thru": False, "audio_thru": False})
    return ce.next_step()


def test_qt_takes_the_free_channel(no_master, monkeypatch):
    assert qt_next_step(monkeypatch, True, [0, 2]) == ("done", 1)


@pytest.mark.parametrize("auto, chans", [(False, []), (True, range(16))])
def test_qt_asks(no_master, monkeypatch, auto, chans):
    assert qt_next_step(monkeypatch, auto, chans) == ("midi_chan", None)


def test_qt_a_modulation_chain_stays_without_a_channel(no_master, monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "auto_midi_chan", True)
    ce = chain_edit.ChainEdit(SimpleNamespace(chain_manager=chain_manager()))
    monkeypatch.setattr(ce, "_add_chain", lambda: ("done", ce.status["midi_chan"]))
    ce.start({"type": "Modulator", "modulation": True, "engine": "LFO", "midi_chan": None})
    assert ce.next_step() == ("done", None)
