"""CC74 for MPE chains (docs/modulation.md "Screens that send MPE"): a chain that takes MPE input
(mpe_input_mode "mpe": an MPE synth on all channels, per-note modulation running with MPE controller
input) gets 74 in its zmop's MIDI CC list, so the timbre (slide) of an MPE controller such as the
keygrid reaches the synth and the expander: added when the chain becomes MPE (channel, the MPE
flag with init_MPE, the expander with MPE controller input), kept when it stops, the others
untouched, in the chain's state. The router stand-in keeps routes and CC lists (also for
test_mpe_input_select.py)."""

import types

import pytest

import zynautoconnect
from zynautoconnect import zynthian_autoconnect as zac
from tests.unit.test_mpe_expander import AMYX, amyx_chain
from zyngui import zynthian_gui_config

KEYGRID = 2     # the keygrid's zmip
KEYBOARD = 0    # another device's


class Port:
    def __init__(self, name, friendly=None):
        self.name = name
        self.aliases = [name, friendly or name]


@pytest.fixture
def router(zyncore, monkeypatch):
    """The router's routes and CC lists as lib_zyncore keeps them, a keygrid on zmip 2 and a
    keyboard on zmip 0"""
    routes, cc = {}, {}
    zyncore.set_return("zmop_set_route_from", lambda zmop, zmip, v: routes.__setitem__((zmop, zmip), int(bool(v))))
    zyncore.set_return("zmop_get_route_from", lambda zmop, zmip: routes.get((zmop, zmip), 1))

    def get_cc(iz, ct):
        for i, v in enumerate(cc.get(iz, [0] * 128)):
            ct[i] = v
    zyncore.set_return("zmop_get_cc_route", get_cc)
    zyncore.set_return("zmop_set_cc_route", lambda iz, ct: cc.__setitem__(iz, list(ct)))
    zyncore.set_return("zmop_reset_cc_route", lambda iz: cc.__setitem__(iz, [0] * 128))
    devices = [None] * 16
    devices[KEYBOARD] = Port("a2j:Keyboard [20] (capture): MIDI 1")
    devices[KEYGRID] = Port("ease-mpe:mpe_out", "MPE keygrid")
    monkeypatch.setattr(zac, "devices_in", devices)
    monkeypatch.setattr(zac, "mpe_device_uids", {})
    monkeypatch.setattr(zynautoconnect, "devices_in", devices)
    monkeypatch.setattr(zynthian_gui_config, "master_midi_channel", -1, raising=False)
    return types.SimpleNamespace(routes=routes, cc=cc, devices=devices)


def ccs(router, chain):
    return [i for i, v in enumerate(router.cc.get(chain.zmop_index, [])) if v]


def chain(chain_id, midi_chan, mpe=True):
    c, proc = amyx_chain(midi_chan)
    c.chain_id = chain_id
    c.set_zmop_index(chain_id + 2)
    if not mpe:
        proc.eng_info["URL"] = "urn:other"
    return c


# ---------------------------------------------------------------------------
# CC74 for MPE chains
# ---------------------------------------------------------------------------

def test_cc74_is_added_when_the_chain_takes_mpe_and_kept(router):
    c = chain(1, 4)
    router.cc[c.zmop_index] = [1 if i in (64, 66, 67, 69) else 0 for i in range(128)]
    c.init_MPE()
    assert ccs(router, c) == [64, 66, 67, 69, 74]      # an MPE synth on its channel takes MPE
    c.set_midi_chan(0xFFFF)
    assert ccs(router, c) == [64, 66, 67, 69, 74]      # all channels: MPE
    c.synth_slots[0][0].eng_info["URL"] = "urn:other"
    c.set_midi_chan(4)
    assert 74 in ccs(router, c)                        # kept when it stops
    # per-note modulation with MPE controller input
    # (a synth without the MPE flag: an MPE synth takes MPE on its channel without the expander already)
    p = chain(2, 4, mpe=False)
    router.cc[p.zmop_index] = [0] * 128
    p.set_per_note_state({"voices": 4, "mpe_input": True})
    assert ccs(router, p) == []                        # not running yet
    p.set_mpe_expander(0)
    assert ccs(router, p) == [74]
    # the flag set later: init_MPE
    f = chain(3, 0xFFFF, mpe=False)
    router.cc[f.zmop_index] = [0] * 128
    f.init_MPE()
    assert ccs(router, f) == []
    f.synth_slots[0][0].eng_info["URL"] = AMYX
    f.init_MPE()
    assert ccs(router, f) == [74]
    # in the chain's state
    assert 74 in f.get_state()["cc_route"]


def test_no_cc_route_write_when_74_is_there(router, zyncore):
    c = chain(1, 0xFFFF)
    router.cc[c.zmop_index] = [1 if i == 74 else 0 for i in range(128)]
    zyncore.log.clear()
    c.init_MPE()
    assert zyncore.calls_to("zmop_set_cc_route") == []
