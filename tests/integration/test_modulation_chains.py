"""Modulation chains (docs/modulation.md "Modulation chains") on the real state manager: the kind
comes from the modulation strip (MM, as a mixbus's from MR); modulators in mod_slots; no audio, no
zynmixer strip; an optional MIDI channel (a zmop only with one) routed to the modulators; mute =
hold; the order of chains; the state: snapshot round trip, ZS3 recall of amount and hold, chain
export and merge; older snapshots unaffected; the chain manager's graph columns."""

import json

import pytest

from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_controller import zynthian_controller

pytestmark = pytest.mark.integration


class FakeModulator(zynthian_engine):
    """A modulator without a process: one controller, a CV output (get_modulation_ports)"""

    def __init__(self, state_manager=None):
        super().__init__(state_manager)
        self.name = "Fake LFO"
        self.jackname = "FakeLFO-01"

    def get_controllers_dict(self, processor):
        if not processor.controllers_dict:
            processor.controllers_dict = {"rate": zynthian_controller(self, "rate", {
                "value_min": 0.0, "value_max": 10.0, "value": 1.0, "processor": processor})}
        return processor.controllers_dict

    def send_controller_value(self, zctrl):
        pass

    def get_bank_list(self, processor=None):
        return [("", None, "", None)]

    def get_preset_list(self, bank, processor=None):
        return [("", None, "", None)]

    def set_preset(self, processor, preset, preload=False):
        return True

    def get_modulation_ports(self):
        return {"cv_in": [], "ctl_out": [],
                "cv_out": [{"symbol": "out", "name": "Out", "min": -1.0, "max": 1.0, "default": None,
                            "port": f"{self.jackname}:out"}]}


@pytest.fixture
def cm(state_manager, monkeypatch):
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    cm.get_engine_info()
    # an LV2 plugin's entry: an "Audio Generator" by its class, a modulator by its ports
    monkeypatch.setitem(cm.engine_info, "XL", {"NAME": "Fake LFO", "TITLE": "Fake LFO", "TYPE": "Audio Generator",
                                               "CAT": "Oscillator", "ENABLED": True, "ENGINE": FakeModulator,
                                               "URL": "", "UI": "", "DESCR": "", "INDEX": 0, "QUALITY": 0,
                                               "COMPLEX": 0, "EDIT": 0})
    monkeypatch.setattr(state_manager.modulation, "_start", lambda: None)
    return cm


def mod_chain(cm, n=1, midi_chan=None):
    chain_id = cm.add_modulation_chain(midi_chan)
    assert chain_id is not None
    procs = [cm.add_processor(chain_id, "XL") for _ in range(n)]
    assert all(procs)
    return cm.get_chain(chain_id), procs


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------

def test_a_modulation_chain_is_one_with_a_modulation_strip(cm):
    chain, (lfo,) = mod_chain(cm)
    assert chain.is_modulation() and chain.modulation_proc.eng_code == "MM"
    assert chain.get_type() == "Modulation" and chain.get_name() == "Modulation"
    assert chain.mod_slots[0] == [chain.modulation_proc] and chain.mod_slots[1] == [lfo]
    assert chain.get_slots_by_type("Modulator") is chain.mod_slots
    assert chain.get_modulators() == [lfo] and lfo.type == "Modulator"
    # no audio, no mixer strip, no synth slots, no MIDI input without a channel
    assert chain.zynmixer_proc is None and not chain.is_audio()
    assert chain.synth_slots == [] and chain.audio_slots == [] and chain.midi_slots == []
    assert chain.audio_out == [] and chain.zmop_index is None and not chain.is_midi()
    assert not chain.is_midi_only() and not chain.is_mixbus()
    assert cm.get_chain_ids_filtered(["modulation"]) == [chain.chain_id]
    # the strip: amount 1, hold off, no JACK client
    mm = chain.modulation_proc
    assert mm.controllers_dict["amount"].value == 1.0 and mm.controllers_dict["hold"].value == 0
    assert mm.get_jackname() == "" and mm.strip_amount == 1.0 and mm.strip_hold is False
    # one strip per chain
    assert cm.add_processor(chain.chain_id, "MM") is None


def test_the_strip_isnt_user_listed(cm):
    assert cm.engine_info["MM"]["ENABLED"] is False
    for cat in cm.filtered_engines_by_cat("Modulator", all=True).values():
        assert "MM" not in cat


def test_modulators_keep_after_the_strip_and_move_among_themselves(cm):
    chain, (a, b) = mod_chain(cm, 2)
    assert chain.get_modulators() == [a, b]
    assert cm.can_move_processor(b) and not cm.can_move_processor(chain.modulation_proc)
    assert chain.nudge_processor(b, True)
    assert chain.get_modulators() == [b, a] and chain.mod_slots[0] == [chain.modulation_proc]
    assert not chain.nudge_processor(b, True)            # never before the strip
    assert not chain.nudge_processor(chain.modulation_proc, False)
    # inserted at a slot: still after the strip
    c = cm.add_processor(chain.chain_id, "XL", slot=0)
    assert chain.mod_slots[0] == [chain.modulation_proc] and chain.get_modulators()[0] is c


def test_removing_the_last_modulator_keeps_the_strip_current(cm):
    chain, (lfo,) = mod_chain(cm)
    cm.remove_processor(chain.chain_id, lfo)
    assert chain.current_processor is chain.modulation_proc and chain.is_modulation()


def test_order_after_instruments_before_mixbuses(cm):
    cm.add_chain(1, midi_chan=0)
    cm.add_chain(2, audio_thru=True)
    cm.add_processor(2, "MR")
    assert cm.get_chain(2).is_mixbus()
    cm.add_chain(3, midi_chan=1)          # an instrument added after the mixbus: before main
    a, _ = mod_chain(cm)
    b, _ = mod_chain(cm)
    ids = list(cm.chains)
    assert ids.index(a.chain_id) < ids.index(b.chain_id) < ids.index(2) < ids.index(0)
    assert ids.index(1) < ids.index(a.chain_id)


def test_mute_is_hold(cm):
    chain, _ = mod_chain(cm)
    from zyngine.zynthian_signal_manager import zynsigman
    seen = []

    def cb(**kw):
        seen.append(kw)
    zynsigman.register(zynsigman.S_MIXER, zynsigman.SS_MODULATION_STRIP_VALUE, cb)
    try:
        cm.set_chain_mute(chain.chain_id, True)
        chain.modulation_proc.controllers_dict["amount"].set_value(0.25)
    finally:
        zynsigman.unregister(zynsigman.S_MIXER, zynsigman.SS_MODULATION_STRIP_VALUE, cb)
    assert cm.get_chain_mute(chain.chain_id) and chain.modulation_proc.strip_hold
    assert chain.modulation_proc.strip_amount == 0.25
    assert {"chain_id": chain.chain_id, "symbol": "hold", "value": 1} in seen
    assert {"chain_id": chain.chain_id, "symbol": "amount", "value": 0.25} in seen
    cm.set_chain_mute(chain.chain_id, False)
    assert not chain.modulation_proc.strip_hold


def test_the_strip_scales_its_chains_bindings(state_manager, cm):
    """The manager finds a source's strip through the real chain (the processor's chain)"""
    chain, (lfo,) = mod_chain(cm)
    m = state_manager.modulation
    from zyngine.zynthian_modulation import ModulationSource
    s = ModulationSource("lane", owner=lfo)
    m.register_source(s)
    assert m.source_strip(s) is chain.modulation_proc
    chain.modulation_proc.controllers_dict["amount"].set_value(0.5)
    assert m.source_scale(s) == 0.5
    cm.set_chain_mute(chain.chain_id, True)
    assert m.source_scale(s) is None


# ---------------------------------------------------------------------------
# MIDI
# ---------------------------------------------------------------------------

def test_midi_channel_gives_a_zmop_none_frees_it(cm):
    chain, (a, b) = mod_chain(cm, 2)
    assert cm.set_modulation_midi_chan(chain.chain_id, 3)
    assert chain.midi_chan == 3 and chain.zmop_index is not None and chain.is_midi()
    assert not chain.is_midi_only()          # its mute is the strip's hold
    assert chain.midi_in == [f"ZynMidiRouter:ch{chain.zmop_index}_out"]
    assert cm.set_modulation_midi_chan(chain.chain_id, None)
    assert chain.midi_chan is None and chain.zmop_index is None and not chain.is_midi()
    # (not for other chains)
    cm.add_chain(10, midi_chan=0)
    assert not cm.set_modulation_midi_chan(10, 5)


def test_the_chains_midi_goes_to_all_its_modulators(cm):
    from zynautoconnect import zynthian_autoconnect as zac
    chain, (a, b) = mod_chain(cm, 2, midi_chan=2)
    assert chain.zmop_index is not None
    assert zac.chain_zmop_procs(chain) == [a, b]
    # an instrument chain: its first MIDI tool / synth, as before
    cm.add_chain(10, midi_chan=0)
    assert zac.chain_zmop_procs(cm.get_chain(10)) == []


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def test_chain_state_has_no_new_key(cm):
    chain, (lfo,) = mod_chain(cm, midi_chan=4)
    state = chain.get_state()
    mm = chain.modulation_proc
    assert state["slots"] == [{mm.id: "MM"}, {lfo.id: "XL"}]
    assert state["midi_chan"] == 4
    assert set(state) <= {"title", "midi_chan", "midi_thru", "audio_thru", "zmop_index", "cc_route", "slots",
                          "zctrls", "midi_mute", "midi_solo", "zctrl_pages", "zctrl_pages_current"}


def test_snapshot_round_trip_and_zs3_recall(state_manager, cm, tmp_path):
    sm = state_manager
    chain, (a, b) = mod_chain(cm, 2, midi_chan=5)
    chain_id, mm_id = chain.chain_id, chain.modulation_proc.id
    mm = chain.modulation_proc
    mm.controllers_dict["amount"].set_value(0.3)
    sm.save_zs3("zs3-1", "Half")
    mm.controllers_dict["amount"].set_value(0.9)
    cm.set_chain_mute(chain_id, True)
    path = tmp_path / "mod.zss"
    sm.save_snapshot(str(path))
    # ZS3 recall: amount and hold back as saved (the strip's controllers)
    assert sm.load_zs3("zs3-1")
    assert mm.controllers_dict["amount"].value == pytest.approx(0.3) and mm.strip_amount == pytest.approx(0.3)
    assert mm.controllers_dict["hold"].value == 0 and not mm.strip_hold
    # snapshot round trip
    assert sm.load_snapshot(str(path))
    chain = cm.get_chain(chain_id)
    assert chain is not None and chain.is_modulation() and chain.modulation_proc.id == mm_id
    assert [p.eng_code for p in chain.get_modulators()] == ["XL", "XL"]
    assert all(p.type == "Modulator" for p in chain.get_modulators())
    assert chain.midi_chan == 5 and chain.zmop_index is not None
    mm = chain.modulation_proc
    assert mm.controllers_dict["amount"].value == pytest.approx(0.9) and mm.strip_hold


def test_export_and_merge(state_manager, cm, tmp_path):
    sm = state_manager
    chain, (lfo,) = mod_chain(cm)
    chain.modulation_proc.controllers_dict["amount"].set_value(0.4)
    path = tmp_path / "chain.zss"
    sm.export_chain(str(path), chain.chain_id)
    data = json.loads(path.read_text())
    assert [list(s.values()) for s in data["chains"][str(chain.chain_id)]["slots"]] == [["MM"], ["XL"]]
    before = set(cm.chains)
    assert sm.load_snapshot(str(path), merge=True)
    [new_id] = set(cm.chains) - before
    new = cm.get_chain(new_id)
    assert new.is_modulation() and len(new.get_modulators()) == 1
    assert new.modulation_proc is not chain.modulation_proc
    assert new.modulation_proc.controllers_dict["amount"].value == pytest.approx(0.4)


def test_export_leaves_the_running_zs3s_alone(state_manager, cm, tmp_path):
    """Exporting a chain filters a copy of the state: the running ZS3s (another ZS3, zs3-0's
    active_chain) stay, and loading a snapshot afterwards works"""
    sm = state_manager
    chain, (lfo,) = mod_chain(cm)
    sm.save_zs3("zs3-1", title="other")
    sm.export_chain(str(tmp_path / "chain.zss"), chain.chain_id)
    assert "zs3-1" in sm.zs3 and "active_chain" in sm.zs3["zs3-0"]
    path = tmp_path / "all.zss"
    sm.save_snapshot(str(path))
    assert sm.load_snapshot(str(path))


def test_an_older_snapshot_loads_unchanged(state_manager, cm, tmp_path):
    """A snapshot without modulation chains: no chain becomes one, slots as before"""
    sm = state_manager
    cm.add_chain(1, midi_chan=0, audio_thru=True)
    cm.add_processor(1, "MI")
    path = tmp_path / "old.zss"
    sm.save_snapshot(str(path))
    assert sm.load_snapshot(str(path))
    assert cm.get_modulation_chain_ids() == []
    assert cm.get_chain(1).zynmixer_proc is not None and cm.get_chain(1).mod_slots == []


# ---------------------------------------------------------------------------
# The chain manager's graph
# ---------------------------------------------------------------------------

def test_graph_columns(cm):
    from zyngui.zynthian_chain_graph import build_chain_graph, node_kind
    cm.add_chain(1, midi_chan=0)
    chain, (a, b) = mod_chain(cm, 2, midi_chan=1)
    nodes, rows = build_chain_graph(cm)
    col = nodes[list(cm.chains).index(chain.chain_id)]
    titles = [[n["title"] for n in row] for row in col]
    assert titles[0] == ["Modulation"] and titles[1] == ["MIDI Input"]
    assert [row[0]["proc"] for row in col[2:4]] == [a, b]
    assert col[-1][0]["proc"] is chain.modulation_proc and titles[-1] == ["Modulation Strip"]
    assert [node_kind(row[0]) for row in col[2:]] == ["modulation"] * 3
    assert not any(n["title"] in ("MIDI Output", "Audio Output") for row in col for n in row)
