"""The Qt MIDI input device options offer "SysEx to chains" (upstream 6f42cb24, Tk's
zynthian_gui_midi_config): a toggle of the input's zmip SysEx flag (zyncoder bb7271f), shown checked
while the flag is set; output devices don't have it."""

from types import SimpleNamespace

import pytest

routing = pytest.importorskip("zynqt.screens.routing")
zynautoconnect = pytest.importorskip("zynautoconnect")


class FakeUI:
    def __init__(self):
        self.options = None
        self.state_manager = SimpleNamespace(ctrldev_manager=None)

    def show_options(self, title, opts):
        self.options = (title, opts)

    def show_info(self, text):
        raise AssertionError(text)


class FakeZyncore:
    def __init__(self):
        self.sysex = {}

    def zmip_get_flag_sysex(self, iz):
        return self.sysex.get(iz, 0)

    def zmip_set_flag_sysex(self, iz, flag):
        self.sysex[iz] = int(bool(flag))
        return 1


@pytest.fixture
def device(monkeypatch):
    port = SimpleNamespace(aliases=["USB:1/Keys MIDI 1", "Keys"])
    monkeypatch.setattr(zynautoconnect, "devices_in", [None, None, port])
    monkeypatch.setattr(zynautoconnect, "devices_out", [None, None, port])
    for name, value in (("get_midi_in_dev_mode", 1), ("get_zynseq_exclude_ports", []), ("get_ext_clock_zmip", -1),
                        ("get_midi_clock_output_ports", [])):
        monkeypatch.setattr(zynautoconnect, name, lambda *a, v=value: v)
    monkeypatch.setattr(routing, "device_drivers", lambda sm, idev: [])
    zc = FakeZyncore()
    monkeypatch.setattr(routing, "lib_zyncore", zc)
    return zc


def _sysex_option(ui, midi_input=True):
    routing.show_device_options(ui, midi_input, 2, lambda: None)
    return [o for o in ui.options[1] if o[0].endswith("SysEx to chains")]


def test_sysex_to_chains_toggles_the_zmip_flag(device):
    ui = FakeUI()
    (opt,) = _sysex_option(ui)
    assert opt[0] == "☐ SysEx to chains" and opt[3] == "midi_input.png"
    opt[1]()
    assert device.sysex == {2: 1}
    (opt,) = _sysex_option(ui)
    assert opt[0] == "☒ SysEx to chains"
    opt[1]()
    assert device.sysex == {2: 0}


def test_output_devices_have_no_sysex_option(device):
    assert _sysex_option(FakeUI(), midi_input=False) == []
