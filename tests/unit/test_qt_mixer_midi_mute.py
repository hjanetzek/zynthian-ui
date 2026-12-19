"""The Qt mixer's strips of MIDI-only chains (zynqt/models/mixer.py): mute, and solo when it is the
admin's toggle control, through the chain manager (the chain's MIDI input drops notes, zyngine); no
record toggle (recording is audio). Audio strips unchanged."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import QCoreApplication, QObject, Signal  # noqa: E402

from zyngui import zynthian_gui_config  # noqa: E402
from zynqt.models.mixer import MixerModel  # noqa: E402


class Bridge(QObject):
    chainsChanged = Signal()
    snapshotLoaded = Signal()
    mixerValueChanged = Signal(bool, int, str, float)
    modulationStripChanged = Signal(int, str, float)
    activeChainChanged = Signal()


class Ctrl:
    def __init__(self, name, value=0):
        self.name, self.value = name, value

    def set_value(self, v):
        self.value = v


class ChainManager:
    def __init__(self):
        strip = SimpleNamespace(eng_code="MI", controllers_dict={"mute": Ctrl("Mute"), "solo": Ctrl("Solo"),
                                                                 "record": Ctrl("Record")})
        self.chains = {1: self._chain(1, strip), 2: self._chain(2, None), 0: self._chain(0, strip)}
        self.mutes, self.solos = {}, {}
        self.active_chain = None

    @staticmethod
    def _chain(cid, strip):
        return SimpleNamespace(chain_id=cid, zynmixer_proc=strip, midi_chan=cid, is_midi_only=lambda: strip is None)

    def get_chain_mute(self, cid):
        return self.mutes.get(cid, False)

    def set_chain_mute(self, cid, v):
        self.mutes[cid] = v

    def get_chain_solo(self, cid):
        return self.solos.get(cid, False)

    def set_chain_solo(self, cid, v):
        self.solos[cid] = v


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def model(app, monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "mixer_toggle", "record", raising=False)
    cm = ChainManager()
    return MixerModel(cm, Bridge()), cm


def role(model, row, name):
    m = model
    r = next(k for k, v in m.roleNames().items() if v == name.encode())
    return m.data(m.index(row), r)


def test_a_midi_only_strip_has_mute_and_no_record(model):
    m, cm = model
    assert role(m, 1, "hasMute") is True and role(m, 1, "hasToggle") is False and role(m, 1, "hasMixer") is False
    assert role(m, 0, "hasMute") is True and role(m, 0, "hasToggle") is True
    m.toggleMute(1)
    assert cm.mutes == {2: True} and role(m, 1, "mute") is True
    m.toggleControl(1)                       # the toggle is record: nothing for a MIDI chain
    assert cm.solos == {}


def test_solo_when_it_is_the_toggle(model, monkeypatch):
    m, cm = model
    monkeypatch.setattr(zynthian_gui_config, "mixer_toggle", "solo", raising=False)
    assert role(m, 1, "hasToggle") is True and role(m, 1, "toggleLabel") == "Solo"
    m.toggleControl(1)
    assert cm.solos == {2: True} and role(m, 1, "toggle") is True


def test_audio_strips_use_their_controllers(model):
    m, cm = model
    m.toggleMute(0)
    assert cm.chains[1].zynmixer_proc.controllers_dict["mute"].value == 1 and cm.mutes == {}
