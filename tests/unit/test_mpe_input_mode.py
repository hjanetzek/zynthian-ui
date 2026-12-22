"""chain_manager.mpe_input_mode(): how a screen sending through the UI MIDI input (lib_zyncore.ui_send_*)
plays a chain (docs/modulation.md "Screens that send MPE"): MPE (lower zone, master 0, members 1..15
without the MIDI master channel) for an MPE synth on all channels or per-note modulation with MPE
controller input, else the chain's channel; the channels other chains also receive."""

import types

import pytest

from tests.unit.test_mpe_expander import amyx_chain
from zyngine.zynthian_chain_manager import zynthian_chain_manager as CM
from zyngui import zynthian_gui_config


def manager(*chains, active=None):
    cm = types.SimpleNamespace(chains={c.chain_id: c for c in chains}, active_chain=active or chains[0])
    cm.mpe_input_mode = types.MethodType(CM.mpe_input_mode, cm)
    cm._takes_mpe_input, cm._chain_receives = CM._takes_mpe_input, CM._chain_receives
    return cm


def chain(chain_id, midi_chan, mpe=True):
    c, proc = amyx_chain(midi_chan)
    c.chain_id = chain_id
    c.set_zmop_index(chain_id + 2)
    if not mpe:
        proc.eng_info["URL"] = "urn:other"
    return c


@pytest.fixture
def master(monkeypatch):
    def set_master(chan):
        monkeypatch.setattr(zynthian_gui_config, "master_midi_channel", chan, raising=False)
    set_master(-1)
    return set_master


def test_an_mpe_synth_on_all_channels_takes_the_lower_zone(zyncore, master):
    a = chain(1, 0xFFFF)
    mode = manager(a).mpe_input_mode(a)
    assert mode == {"mode": "mpe", "master": 0, "members": list(range(1, 16)), "channel": None, "shared": {}}
    # by id and as the active chain alike
    assert manager(a).mpe_input_mode(1) == mode and manager(a).mpe_input_mode() == mode


def test_the_midi_master_channel_is_left_out(zyncore, master):
    a = chain(1, 0xFFFF)
    master(15)
    mode = manager(a).mpe_input_mode(a)
    assert mode["master"] == 0 and mode["members"] == list(range(1, 15))
    master(4)
    assert 4 not in manager(a).mpe_input_mode(a)["members"]
    # on channel 0 it takes the zone's master: no master, all 15 members
    master(0)
    mode = manager(a).mpe_input_mode(a)
    assert mode["mode"] == "mpe" and mode["master"] is None and mode["members"] == list(range(1, 16))


def test_per_note_modulation_with_mpe_controller_input(zyncore, master):
    c = chain(1, 4)
    cm = manager(c)
    c.set_per_note_state({"voices": 4})
    assert cm.mpe_input_mode(c)["mode"] == "mpe"      # not running yet: the MPE synth on its channel takes MPE
    c.set_mpe_expander(0)
    assert cm.mpe_input_mode(c) == {"mode": "channel", "master": None, "members": [], "channel": 4, "shared": {}}
    c.set_per_note_state({"voices": 4, "mpe_input": True})
    mode = cm.mpe_input_mode(c)
    assert mode["mode"] == "mpe" and mode["master"] == 0 and mode["members"] == list(range(1, 16))
    # an expander on a chain on all channels without MPE input: plain notes (its input mode "plain")
    a = chain(2, 0xFFFF)
    a.set_mpe_expander(1)
    assert manager(a).mpe_input_mode(a) == {"mode": "channel", "master": None, "members": [], "channel": None,
                                            "shared": {}}


def test_plain_chains_get_their_channel(zyncore, master):
    b = chain(1, 3, mpe=False)
    assert manager(b).mpe_input_mode(b) == {"mode": "channel", "master": None, "members": [], "channel": 3,
                                            "shared": {}}
    # an MPE synth on one channel takes MPE (its zone; the UI input's and MPE devices' routes on all channels)
    assert manager(chain(2, 3)).mpe_input_mode()["mode"] == "mpe"
    # all channels without the MPE flag, no MIDI channel, the MIDI master channel: none (the UI keyboards')
    assert manager(chain(3, 0xFFFF, mpe=False)).mpe_input_mode()["channel"] is None
    assert manager(chain(4, None)).mpe_input_mode()["channel"] is None
    master(3)
    assert manager(b).mpe_input_mode(b)["channel"] is None
    # no zmop: no MPE
    nz = chain(6, 0xFFFF)
    nz.zmop_index = None
    assert manager(nz).mpe_input_mode(nz)["mode"] == "channel"


def test_channels_other_chains_receive(zyncore, master):
    a = chain(1, 0xFFFF)
    b = chain(2, 1, mpe=False)        # a plain chain on member 1
    d = chain(3, 0, mpe=False)        # on the zone's master channel
    e = chain(4, 7, mpe=False)
    e.zmop_index = None               # no MIDI input: not reached
    f = chain(5, 0xFFFF, mpe=False)   # all channels: every one
    cm = manager(a, b, d, e, f)
    shared = cm.mpe_input_mode(a)["shared"]
    assert shared[0] == [3, 5] and shared[1] == [2, 5] and shared[7] == [5] and set(shared) == set(range(16))
    cm = manager(a, b)
    assert cm.mpe_input_mode(a)["shared"] == {1: [2]}
    # another chain taking MPE controller input receives them all
    c = chain(6, 9)
    c.set_per_note_state({"voices": 2, "mpe_input": True})
    c.set_mpe_expander(0)
    assert manager(a, c).mpe_input_mode(a)["shared"] == {ch: [6] for ch in range(16)}
    assert manager(a, c).mpe_input_mode(c)["shared"] == {ch: [1] for ch in range(16)}
