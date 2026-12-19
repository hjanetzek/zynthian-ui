"""The Qt mixer's strip of a modulation chain (zynqt/models/mixer.py, docs/modulation.md "Modulation
chains"): no zynmixer channel; the fader is the strip's amount, the mute its hold, the meter the
chain's activity (ModulationManager.chain_activity, at most MODULATION_METER_HZ); no balance, solo
or record; values follow SS_MODULATION_STRIP_VALUE (the bridge's modulationStripChanged)."""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import QCoreApplication  # noqa: E402

from zyngui import zynthian_gui_config  # noqa: E402
from zynqt.models import mixer as mixer_mod  # noqa: E402
from zynqt.models.mixer import MixerModel, MixerMeters  # noqa: E402
from tests.unit.test_qt_mixer_midi_mute import Bridge, Ctrl  # noqa: E402


class ChainManager:
    def __init__(self):
        audio = SimpleNamespace(eng_code="MI", mixer_chan=0,
                                controllers_dict={"level": Ctrl("Level", 0.8), "mute": Ctrl("Mute"),
                                                  "balance": Ctrl("Balance"), "record": Ctrl("Record")})
        self.mm = SimpleNamespace(eng_code="MM", controllers_dict={"amount": Ctrl("amount", 1.0),
                                                                   "hold": Ctrl("hold", 0)})
        self.chains = {
            1: SimpleNamespace(chain_id=1, zynmixer_proc=audio, modulation_proc=None, midi_chan=0,
                               is_midi_only=lambda: False),
            2: SimpleNamespace(chain_id=2, zynmixer_proc=None, modulation_proc=self.mm, midi_chan=None,
                               is_midi_only=lambda: False, zmop_index=None),
            0: SimpleNamespace(chain_id=0, zynmixer_proc=audio, modulation_proc=None, midi_chan=None,
                               is_midi_only=lambda: False),
        }
        self.active_chain = None


@pytest.fixture(scope="module")
def app():
    return QCoreApplication.instance() or QCoreApplication([])


@pytest.fixture
def model(app, monkeypatch):
    monkeypatch.setattr(zynthian_gui_config, "mixer_toggle", "record", raising=False)
    cm = ChainManager()
    return MixerModel(cm, Bridge()), cm


def role(m, row, name):
    r = next(k for k, v in m.roleNames().items() if v == name.encode())
    return m.data(m.index(row), r)


def test_the_strip_roles(model):
    m, cm = model
    assert role(m, 1, "isModulation") is True and role(m, 0, "isModulation") is False
    assert role(m, 1, "hasMixer") is True and role(m, 1, "hasMute") is True
    assert role(m, 1, "hasToggle") is False and role(m, 1, "toggleLabel") == ""
    assert role(m, 1, "level") == 1.0 and role(m, 1, "mute") is False and role(m, 1, "balance") == 0.0
    assert role(m, 1, "legend") == ""
    cm.chains[2].midi_chan = 3
    assert role(m, 1, "legend") == " 4"


def test_fader_is_amount_mute_is_hold(model):
    m, cm = model
    m.setLevel(1, 0.25)
    assert cm.mm.controllers_dict["amount"].value == 0.25 and role(m, 1, "level") == 0.25
    m.toggleMute(1)
    assert cm.mm.controllers_dict["hold"].value == 1 and role(m, 1, "mute") is True
    m.setBalance(1, 0.5)            # nothing to set
    m.toggleControl(1)              # no record, no solo
    assert set(cm.mm.controllers_dict) == {"amount", "hold"}


def test_values_follow_the_signal(model):
    m, cm = model
    seen = []
    m.dataChanged.connect(lambda a, b, roles: seen.append((a.row(), list(roles))))
    m._modulation_value(2, "amount", 0.5)
    m._modulation_value(2, "hold", 1.0)
    m._modulation_value(99, "amount", 0.5)
    assert seen == [(1, [m.LevelRole]), (1, [m.MuteRole])]


def test_the_meter_is_the_chains_activity(model, monkeypatch):
    m, cm = model
    calls = []
    modulation = SimpleNamespace(chain_activity=lambda chain: calls.append(chain.chain_id) or 0.6,
                                 poll_renderer=lambda now=None: False)
    dpm = SimpleNamespace(a=0.0, b=0.0, a_hold=0.0, b_hold=0.0)
    mixer = SimpleNamespace(update_dpm_states=lambda: None, enable_dpm=lambda on: None, dpm=[dpm])
    for c in cm.chains.values():
        if c.zynmixer_proc:
            c.zynmixer_proc.zynmixer = mixer
    sm = SimpleNamespace(modulation=modulation, zynmixer_chan=mixer, zynmixer_bus=mixer, status_midi_zmop=0)
    monkeypatch.setattr(zynthian_gui_config, "enable_dpm", True, raising=False)
    meters = MixerMeters(sm, m)
    t = [100.0]
    monkeypatch.setattr(mixer_mod, "monotonic", lambda: t[0])
    meters.update()
    assert meters.levels[4:8] == [0.6, 0.6, 0.0, 0.0]
    # at most MODULATION_METER_HZ: the meters' timer is faster
    meters.update()
    assert calls == [2]
    t[0] += 1.01 / mixer_mod.MODULATION_METER_HZ
    meters.update()
    assert calls == [2, 2]
