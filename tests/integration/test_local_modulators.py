"""Local modulators (docs/modulation.md "Local modulators") on the real state manager: modulators
in an instrument chain's mod_slots (ZM modulators, LV2 modulators as_modulator), refused in Main,
mixbuses and without a chain; no strip (amount 1, never held); the chain's MIDI (its zmop) to
them, the ZM note retrigger by the chain's notes; "Add Modulator"'s destinations; moving between
an instrument chain and a modulation chain both ways with the processor, its id, state and
bindings kept, MIDI learn and the renderer's MIDI spec following; the chain graph and side pane;
the state: snapshot round trip, ZS3 recall, chain export with the local modulators' bindings,
merge remapping their ids."""

import json

import pytest

from tests.integration.test_modulation_chains import cm, mod_chain  # noqa: F401 (fixture)

pytestmark = pytest.mark.integration


@pytest.fixture
def synth(cm, monkeypatch):
    """Chain 1 on MIDI channel 1 with a mixer strip whose engine records modulated sends"""
    cm.add_chain(1, midi_chan=0, audio_thru=True)
    cm.add_processor(1, "MI")
    mixer = cm.get_chain(1).zynmixer_proc
    sent = []
    monkeypatch.setattr(mixer.engine, "supports_modulation", True)
    monkeypatch.setattr(mixer.engine, "send_controller_value",
                        lambda zctrl: sent.append((zctrl.symbol, zctrl.get_send_value())))
    mixer.sent = sent
    return mixer


@pytest.fixture
def m(state_manager, monkeypatch):
    m = state_manager.modulation
    monkeypatch.setattr(m, "_start", lambda: None)
    return m


# ---------------------------------------------------------------------------
# The chain
# ---------------------------------------------------------------------------

def test_modulators_go_into_instrument_chains(cm, synth):
    chain = cm.get_chain(1)
    lfo = cm.add_processor(1, "ZM/LFO")
    assert lfo is not None and lfo.type == "Modulator" and lfo.chain is chain
    assert chain.mod_slots == [[lfo]] and chain.get_modulators() == [lfo] == chain.get_local_modulators()
    # an LV2 modulator: as_modulator, else its engine type (an "Audio Generator")
    xl = cm.add_processor(1, "XL", as_modulator=True)
    assert xl.type == "Modulator" and chain.get_modulators() == [lfo, xl]
    assert not chain.is_modulation() and chain.get_type() != "Modulation"
    assert chain.takes_local_modulators() and chain.takes_modulators()
    # no audio routes: the chain's flow is unchanged
    assert chain.audio_out == [0] and xl.get_jackname() not in chain.audio_routes


def test_refused_in_main_mixbuses_and_without_a_chain(cm, synth):
    assert cm.add_processor(None, "ZM/LFO") is None
    assert cm.add_processor(0, "ZM/LFO") is None
    assert cm.add_processor(0, "XL", as_modulator=True) is None
    bus = cm.add_chain(None, None, audio_thru=True)
    cm.add_processor(bus, "MR")
    assert cm.get_chain(bus).is_mixbus()
    assert cm.add_processor(bus, "ZM/LFO") is None
    assert not [p for p in cm.processors.values() if p.eng_code.startswith("ZM/")]
    # a modulation chain stays as it is: no local modulators, its processors are its modulators
    mods, (a,) = mod_chain(cm)
    assert not mods.takes_local_modulators() and mods.takes_modulators()
    assert mods.get_local_modulators() == []
    # add_zm_modulator into an instrument chain
    proc = cm.add_zm_modulator("Random", chain_id=1)
    assert proc.chain_id == 1 and proc in cm.get_chain(1).get_local_modulators()


def test_no_strip_amount_one_never_held(state_manager, cm, synth, m):
    lfo = cm.add_zm_modulator("LFO", chain_id=1, params={"shape": "square"})
    z = synth.controllers_dict["level"]
    z.set_value(0.5)
    b = m.add_binding(lfo.zm_sources[0].id, z, depth=0.4)
    assert b is not None
    assert m.source_strip(lfo.zm_sources[0]) is None
    assert m.effective_depth(b) == pytest.approx(0.4) and not m.is_held(b)
    m.tick(1000.0)
    assert z.mod_offset == pytest.approx(0.4)
    # the chain's mute isn't a hold
    cm.set_chain_mute(1, True)
    m.tick(1000.1)
    assert z.mod_offset == pytest.approx(0.4)


def test_the_chains_midi_goes_to_its_local_modulators(cm, synth, m):
    from zynautoconnect import zynthian_autoconnect as zac
    chain = cm.get_chain(1)
    note = cm.add_zm_modulator("Note", chain_id=1)
    xl = cm.add_processor(1, "XL", as_modulator=True)
    # the chain's zmop feeds its first synth / MIDI tools as before, and its modulators
    assert zac.chain_zmop_procs(chain) == [note, xl]
    assert m.zm_midi_spec(note) == ("chain", 1)
    # the chain's notes (its channel) to the ZM note (the Python path), not other channels'
    m.midi_event(0, 0x9, 1, 60, 100)
    assert note.zm_model.value("gate", 0.0) == 0
    m.midi_event(0, 0x9, 0, 60, 100)
    assert note.zm_model.value("gate", 0.0) == 1
    m.midi_event(0, 0x8, 0, 60, 0)
    assert note.zm_model.value("gate", 0.0) == 0


def test_a_zm_lfo_retriggers_on_the_chains_notes(cm, synth, m, monkeypatch):
    import sys
    zme = sys.modules["zyngine.zynthian_engine_zynmod_modulators"]
    now = [10.3]
    monkeypatch.setattr(zme, "monotonic", lambda: now[0])
    lfo = cm.add_zm_modulator("LFO", chain_id=1, params={"shape": "ramp", "rate": 1.0, "phase": 90, "retrigger": 1})
    model = lfo.zm_model
    assert model.notes_wanted
    model.value("out", 10.3)                     # (anchored at its first read)
    now[0] = 10.6
    v0 = model.value("out", 10.6)
    m.midi_event(0, 0x9, 5, 60, 100)            # another channel: no restart
    assert model.value("out", 10.6) == pytest.approx(v0) and v0 != pytest.approx(-0.5)
    m.midi_event(0, 0x9, 0, 60, 100)            # the chain's channel: restarts at its phase
    assert model.value("out", 10.6) == pytest.approx(-0.5)


# ---------------------------------------------------------------------------
# "Add Modulator"'s destinations
# ---------------------------------------------------------------------------

def test_add_modulator_destinations(cm, synth):
    from zyngui import zynthian_modulation_ui as mui
    z = synth.controllers_dict["level"]
    # no modulation chain: this chain, no question
    assert mui.modulator_destinations(cm, z) == [("In this chain", 1)]
    mods, _ = mod_chain(cm)
    # modulation chains: this chain first (the default), then them, then a new one
    assert mui.modulator_destinations(cm, z) == [("In this chain", 1), ("Modulation", mods.chain_id),
                                                 ("New modulation chain...", None)]
    # a controller of Main: as before (the only modulation chain)
    main_level = cm.get_chain(0).zynmixer_proc.controllers_dict["level"]
    assert mui.modulator_destinations(cm, main_level) == [("Modulation", mods.chain_id)]
    # a modulator's controller in a modulation chain: that chain first
    lfo = cm.add_zm_modulator("LFO", chain_id=mods.chain_id)
    assert mui.modulator_destinations(cm, lfo.controllers_dict["rate"]) == [("In this chain", mods.chain_id)]


def test_a_new_lfo_goes_into_the_controllers_chain(state_manager, cm, synth, m):
    from zyngui import zynthian_modulation_ui as mui
    z = synth.controllers_dict["level"]
    sid, b = mui.ControllerModulation(m, z).new_lfo(rate=0.5)
    src = m.get_source(sid)
    assert b is not None and src.owner.chain_id == 1 and src.owner in cm.get_chain(1).get_local_modulators()


# ---------------------------------------------------------------------------
# Moving
# ---------------------------------------------------------------------------

def test_move_to_a_modulation_chain_and_back(state_manager, cm, synth, m):
    from zyngui import zynthian_modulation_ui as mui
    chain = cm.get_chain(1)
    lfo = cm.add_zm_modulator("LFO", chain_id=1, params={"rate": 3.0, "shape": "triangle"})
    pid, sid = lfo.id, lfo.zm_sources[0].id
    z = synth.controllers_dict["level"]
    b = m.add_binding(sid, z, depth=0.3)
    other = cm.add_zm_modulator("Random", chain_id=1)
    rb = m.add_binding(other.zm_sources[0].id, lfo.controllers_dict["rate"], depth=0.2)   # a binding to it
    gen = m.generation
    # its destinations: the modulation chains (none yet) and a new one
    assert mui.move_destinations(cm, lfo) == [("New modulation chain...", None)]
    dst = cm.move_modulator(lfo, None)
    mods = cm.get_chain(dst)
    assert mods.is_modulation() and lfo.chain is mods and lfo.chain_id == dst
    assert mods.get_modulators() == [lfo] and chain.get_local_modulators() == [other]
    # the same processor, id, state, sources and bindings
    assert cm.processors[pid] is lfo and m.get_source(sid) is lfo.zm_sources[0]
    assert lfo.controllers_dict["rate"].value == pytest.approx(3.0) and lfo.zm_model.shape == "triangle"
    assert b in m.bindings and rb in m.bindings and m.generation > gen
    # its strip applies now
    mods.modulation_proc.controllers_dict["amount"].set_value(0.5)
    assert m.effective_depth(b) == pytest.approx(0.15)
    assert m.zm_midi_spec(lfo) is None           # the modulation chain has no MIDI channel
    # a modulation chain's modulator: the instrument chains
    assert mui.move_destinations(cm, lfo) == [(chain.get_title(), 1)]
    # back: local again, never held, its MIDI the chain's
    assert cm.move_modulator(lfo, 1) == 1
    assert lfo.chain is chain and chain.get_local_modulators() == [other, lfo]
    assert m.effective_depth(b) == pytest.approx(0.3) and m.zm_midi_spec(lfo) == ("chain", 1)
    # the emptied modulation chain stays
    assert cm.get_chain(dst) is mods and mods.get_modulators() == []
    # the strip and non-modulators don't move
    assert cm.move_modulator(mods.modulation_proc, 1) is None
    assert cm.move_modulator(synth, dst) is None
    assert cm.move_modulator(lfo, 0) is None


def test_move_keeps_chain_midi_learn(cm, synth):
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    mods, _ = mod_chain(cm)
    rate = lfo.controllers_dict["rate"]
    cm.add_midi_binding(rate, 21, 0, 0, chain_id=1)
    assert any((k >> 24) == 1 and rate in v for k, v in cm.midi_cc_binding.items())
    cm.move_modulator(lfo, mods.chain_id)
    assert not any((k >> 24) == 1 and rate in v for k, v in cm.midi_cc_binding.items())
    assert any((k >> 24) == mods.chain_id and rate in v for k, v in cm.midi_cc_binding.items())


def test_nudging_moves_between_chains_that_take_modulators(cm, synth):
    from zyngine.zynthian_chain_manager import NUDGE_RIGHT
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    mods, _ = mod_chain(cm)
    assert cm.can_move_processor(lfo)
    assert cm.nudge_processor(1, lfo, NUDGE_RIGHT)
    assert lfo.chain is mods and lfo.zm_sources and cm.processors[lfo.id] is lfo


# ---------------------------------------------------------------------------
# Display
# ---------------------------------------------------------------------------

def test_graph_column_and_mod_graph(cm, synth, m):
    from zyngui.zynthian_chain_graph import build_chain_graph, node_kind
    from zyngui import zynthian_mod_graph as mg
    from zyngui import zynthian_mod_layer as ml
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    m.add_binding(lfo.zm_sources[0].id, synth.controllers_dict["level"], depth=0.3)
    nodes, rows = build_chain_graph(cm)
    col = nodes[list(cm.chains).index(1)]
    titles = [[n["title"] for n in row] for row in col]
    # below the audio output, in the modulation colour, no line into it
    out = titles.index(["Audio Output"])
    assert col[out + 1][0]["proc"] is lfo and node_kind(col[out + 1][0]) == "modulation"
    assert not col[out + 1][0]["is_dst"] and not col[out + 1][0]["is_src"]
    # the binding model: an instrument chain's source, an edge from its node, the modulation colour
    g = mg.build_mod_graph(m, cm)
    node = g.source(lfo.zm_sources[0].id)
    assert node.group == mg.GROUP_INSTRUMENT and node.chain_id == 1 and node.proc is lfo
    [bundle] = ml.bundle_edges(g)
    assert bundle.color_key == "modulation"
    assert ml.involved_nodes([bundle], nodes)
    # the matrix by source: under the instrument chain
    rows = mg.matrix_rows(g, mg.BY_SOURCE)
    chain_rows = [r for r in rows if r["kind"] == "chain"]
    assert chain_rows[0]["chainId"] == 1 and not chain_rows[0]["modulation"]


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def test_snapshot_round_trip_and_zs3(state_manager, cm, synth, m, tmp_path):
    sm = state_manager
    lfo = cm.add_zm_modulator("LFO", chain_id=1, params={"rate": 2.0})
    xl = cm.add_processor(1, "XL", as_modulator=True)
    z = synth.controllers_dict["level"]
    m.add_binding(lfo.zm_sources[0].id, z, depth=0.25)
    state = cm.get_chain(1).get_state()
    assert state["modulators"] == [lfo.id, xl.id]
    sm.save_zs3("zs3-1", "Slow")
    lfo.controllers_dict["rate"].set_value(5.0)
    path = tmp_path / "local.zss"
    sm.save_snapshot(str(path))
    assert sm.load_zs3("zs3-1")
    assert lfo.controllers_dict["rate"].value == pytest.approx(2.0)
    assert sm.load_snapshot(str(path))
    chain = cm.get_chain(1)
    mods = chain.get_local_modulators()
    assert [(p.eng_code, p.type, p.id) for p in mods] == [("ZM/LFO", "Modulator", lfo.id), ("XL", "Modulator", xl.id)]
    assert not chain.synth_slots and mods[0].controllers_dict["rate"].value == pytest.approx(5.0)
    assert [(b.source_id, b.proc_id, b.symbol, b.depth) for b in m.bindings] == \
        [(f"zm:{lfo.id}:out", synth.id, "level", 0.25)]
    # an instrument chain without local modulators: no key
    cm.add_chain(5, midi_chan=4)
    assert "modulators" not in cm.get_chain(5).get_state()


def test_export_carries_local_modulators_and_merge_remaps(state_manager, cm, synth, m, tmp_path):
    sm = state_manager
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    xl = cm.add_processor(1, "XL", as_modulator=True)
    mods, (shared,) = mod_chain(cm)
    level = synth.controllers_dict["level"]
    m.add_binding(lfo.zm_sources[0].id, level, depth=0.3)
    m.add_binding(f"proc:{shared.id}:out", synth.controllers_dict["balance"], depth=0.2)   # from another chain
    path = tmp_path / "chain.zss"
    sm.export_chain(str(path), 1)
    data = json.loads(path.read_text())
    assert data["chains"]["1"]["modulators"] == [lfo.id, xl.id]
    bindings = data["zs3"]["zs3-0"]["modulation"]["bindings"]
    # the local modulator's binding, not the one from the other chain's modulator
    assert [b["source"] for b in bindings] == [f"zm:{lfo.id}:out"]
    before_chains, before_procs = set(cm.chains), set(cm.processors)
    assert sm.load_snapshot(str(path), merge=True)
    [new_id] = set(cm.chains) - before_chains
    new = cm.get_chain(new_id)
    new_mods = new.get_local_modulators()
    assert [p.eng_code for p in new_mods] == ["ZM/LFO", "XL"] and all(p.id not in before_procs for p in new_mods)
    new_level = new.zynmixer_proc.controllers_dict["level"]
    assert any(b.source_id == f"zm:{new_mods[0].id}:out" and b.proc_id == new_level.processor.id
               for b in m.bindings)
