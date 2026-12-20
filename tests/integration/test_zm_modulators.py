"""The ZM modulators on the real state manager (docs/modulation.md "ZM modulators"): their engine
entries (type Modulator, the categories LFO, Random, MIDI; built in, never saved to the engine
config), modulation chains and instrument chains (local modulators), add_zm_modulator's choice of chain (the active modulation chain,
the one active last, the first, else a new one), the modulation UI's "new LFO" and MIDI CC learn
making them, chain control pages, the strip's amount and hold on their sources through the tick,
removal with the chain."""

import json
import pytest

from tests.integration.test_modulation_chains import cm  # noqa: F401 (fixture)

pytestmark = pytest.mark.integration


@pytest.fixture
def synth(cm, monkeypatch):
    """Chain 1 with a mixer strip whose engine records modulated sends (a modulation target)"""
    cm.add_chain(1, midi_chan=0, audio_thru=True)
    cm.add_processor(1, "MI")
    mixer = cm.get_chain(1).zynmixer_proc
    sent = []
    monkeypatch.setattr(mixer.engine, "supports_modulation", True)
    monkeypatch.setattr(mixer.engine, "send_controller_value",
                        lambda zctrl: sent.append((zctrl.symbol, zctrl.get_send_value())))
    mixer.sent = sent
    return mixer


def test_engine_entries_are_built_in_modulators(cm, monkeypatch, tmp_path):
    from zyngine import zynthian_lv2
    for kind, cat in (("LFO", "LFO"), ("Random", "Random"), ("CC", "MIDI"), ("Note", "MIDI")):
        info = cm.engine_info[f"ZM/{kind}"]
        assert info["TYPE"] == "Modulator" and info["CAT"] == cat and info["ENABLED"] and info["BUILTIN"]
        assert info["ENGINE"].__name__ == "zynthian_engine_zynmod_modulators"
    monkeypatch.setattr(zynthian_lv2, "engines", cm.engine_info)
    cats = cm.filtered_engines_by_cat("Modulator")
    assert "ZM/LFO" in cats["LFO"] and "ZM/Random" in cats["Random"]
    assert list(cats["MIDI"]) == ["ZM/CC", "ZM/Note"]
    assert list(cats).index("MIDI") > list(cats).index("Random")
    # not in other types' lists, not saved to the engine config
    assert not any(k.startswith("ZM/") for c in cm.filtered_engines_by_cat("MIDI Tool").values() for k in c)
    path = tmp_path / "engine_config.json"
    monkeypatch.setattr(zynthian_lv2, "ENGINE_CONFIG_FILE", str(path))
    zynthian_lv2.save_engines()
    assert not [k for k in json.loads(path.read_text()) if k.startswith("ZM/")]


def test_modulation_and_instrument_chains_only(cm, synth):
    # not chainless, not in Main; in an instrument chain a local modulator (test_local_modulators)
    assert cm.add_processor(None, "ZM/LFO") is None
    assert cm.add_processor(0, "ZM/LFO") is None
    assert not [p for p in cm.processors.values() if p.eng_code.startswith("ZM/")]
    chain_id = cm.add_modulation_chain()
    proc = cm.add_processor(chain_id, "ZM/LFO")
    assert proc is not None and proc.type == "Modulator" and proc in cm.get_chain(chain_id).get_modulators()
    # one engine per kind, shared
    other = cm.add_processor(chain_id, "ZM/LFO")
    assert other.engine is proc.engine and cm.zyngines["ZM/LFO"] is proc.engine
    assert (proc.name, other.name) == ("LFO 1", "LFO 2")


def test_new_modulators_go_to_the_current_modulation_chain(cm, synth):
    cm.set_active_chain_by_id(1)
    lfo = cm.add_zm_modulator("LFO", params={"rate": 2.0, "shape": "triangle"})
    mods = lfo.chain
    assert mods.is_modulation() and mods.chain_id != 1          # none yet: a new one
    assert lfo.zm_model.clock.rate == 2.0 and lfo.zm_model.shape == "triangle"
    assert cm.add_zm_modulator("Random").chain is mods           # the only one
    second = cm.add_modulation_chain()
    cm.set_active_chain_by_id(second)
    assert cm.add_zm_modulator("CC").chain_id == second         # the active one
    cm.set_active_chain_by_id(1)
    assert cm.get_current_modulation_chain_id() == second       # the one active last
    cm.set_active_chain_by_id(mods.chain_id)
    cm.set_active_chain_by_id(1)
    assert cm.add_zm_modulator("Note").chain is mods
    assert cm.add_zm_modulator("Wobble") is None
    # into a given chain: a modulation chain, or an instrument chain (a local modulator), not Main
    assert cm.add_zm_modulator("LFO", chain_id=second).chain_id == second
    assert cm.add_zm_modulator("LFO", chain_id=1).chain_id == 1
    assert cm.add_zm_modulator("LFO", chain_id=0) is None


def test_new_lfo_and_midi_cc_learn_make_zm_modulators(state_manager, cm, synth, monkeypatch):
    from zyngui import zynthian_modulation_ui as mui
    m = state_manager.modulation
    monkeypatch.setattr(m, "_start", lambda: None)
    z = synth.controllers_dict["level"]
    sid, b = mui.ControllerModulation(m, z).new_lfo(rate=0.5)
    src = m.get_source(sid)
    # (in the controller's instrument chain: a local modulator, docs/modulation.md "Local modulators")
    assert b is not None and src.kind == "zm_lfo" and src.owner.chain_id == 1
    assert src.owner.controllers_dict["rate"].value == 0.5
    # MIDI CC learn: in the current modulation chain (a new one)
    learn = mui.LearnModulation(m)
    learn.start(target=synth.controllers_dict["balance"])
    b = learn.midi_cc(3, 21, 100)
    cc = m.get_source(b.source_id)
    mods = cc.owner.chain
    assert cc.kind == "zm_cc" and mods.is_modulation()
    assert (cc.owner.controllers_dict["cc"].value, cc.model.chan) == (21, 3)
    assert cc.get_value(0) == pytest.approx(100 / 127)
    # the same CC again: the same modulator
    learn.start(target=synth.controllers_dict["level"])
    assert learn.midi_cc(3, 21, 0).source_id == cc.id
    assert len([p for p in mods.get_modulators() if p.eng_code == "ZM/CC"]) == 1


def test_amount_and_hold_through_the_tick(state_manager, cm, synth, monkeypatch):
    m = state_manager.modulation
    monkeypatch.setattr(m, "_start", lambda: None)
    lfo = cm.add_zm_modulator("LFO", params={"shape": "square"})
    strip = lfo.chain.modulation_proc
    z = synth.controllers_dict["level"]
    z.set_value(0.5)
    assert m.add_binding(lfo.zm_sources[0].id, z, depth=0.4) is not None
    m.tick(1000.0)         # the square's first half: +1
    assert z.mod_offset == pytest.approx(0.4)
    strip.controllers_dict["amount"].set_value(0.25)
    m.tick(1000.1)
    assert z.mod_offset == pytest.approx(0.1)
    strip.controllers_dict["hold"].set_value(1)
    m.tick(1000.2)
    assert z.mod_offset is None and synth.sent[-1] == ("level", 0.5)


def test_chain_control_pages_and_removal(state_manager, cm, synth):
    m = state_manager.modulation
    note = cm.add_zm_modulator("Note")
    assert list(note.get_ctrl_screens()) == ["MIDI Note", "Note age & random"]
    rnd = cm.add_zm_modulator("Random")
    assert list(rnd.get_ctrl_screens()) == ["Random", "Random options"]
    assert [z.symbol for z in rnd.get_ctrl_screen("Random options")] == ["polarity", "seed", "retrigger"]
    m.add_binding(rnd.zm_sources[0].id, synth.controllers_dict["level"], depth=0.2)
    chain_id = rnd.chain_id
    cm.remove_chain(chain_id)
    assert m.get_bindings() == [] and not [s for s in m.sources if s.startswith("zm:")]
    assert m.midi_listeners == ()
