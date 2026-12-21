"""The mixer strip of a sound-making chain on the real state manager: a new processor in a chain's
synth slots (MIDI Synth, Audio Generator) gets the chain's "MI" strip from the chain manager
itself, so no code path (scripts, tools, drivers) leaves a synth chain without an audio path to
zynmixer and Main. The add-chain flow (Qt ChainEdit, which adds "MI" after the synth) is
unchanged: one strip. MIDI-only chains, modulation chains, local modulators, mixbuses (MR) and
Main keep theirs; snapshots load as saved (a strip-less chain from an old snapshot stays one)."""

import json

import pytest

from tests.integration.test_synth_audio_input import FakeSynth, info
from tests.integration.test_modulation_chains import FakeModulator

pytestmark = pytest.mark.integration


@pytest.fixture
def cm(state_manager, fake_autoconnect, monkeypatch):
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    cm.get_engine_info()
    monkeypatch.setitem(cm.engine_info, "XS", info("Fake Modal", FakeSynth))
    monkeypatch.setitem(cm.engine_info, "XG", dict(info("Fake Generator", FakeSynth), TYPE="Audio Generator"))
    monkeypatch.setitem(cm.engine_info, "XL", dict(info("Fake LFO", FakeModulator), TYPE="Audio Generator"))
    monkeypatch.setitem(cm.engine_info, "XM", dict(info("Fake Arp", FakeSynth), TYPE="MIDI Tool"))
    monkeypatch.setitem(cm.engine_info, "XF", dict(info("Fake Reverb", FakeSynth), TYPE="Audio Effect"))
    monkeypatch.setattr(state_manager.modulation, "_start", lambda: None)
    fake_autoconnect.acquire_lock.return_value = True
    return cm


def strips(chain):
    return [p for p in chain.get_processors() if p.eng_code in ("MI", "MR")]


@pytest.mark.parametrize("eng_code", ["XS", "XG"])
def test_a_synth_added_by_code_gets_the_mi_strip(cm, eng_code):
    assert cm.add_chain(1, midi_chan=0) == 1
    synth = cm.add_processor(1, eng_code)
    chain = cm.get_chain(1)
    assert synth is not None and chain.synth_slots == [[synth]]
    assert chain.zynmixer_proc is not None and chain.zynmixer_proc.eng_code == "MI"
    assert strips(chain) == [chain.zynmixer_proc]
    assert chain.is_audio() and not chain.is_midi_only()
    assert chain.audio_out == [0]                                     # to Main


def test_the_strip_routes_the_synth_to_zynmixer(cm):
    cm.add_chain(1, midi_chan=0)
    synth = cm.add_processor(1, "XS")
    chain = cm.get_chain(1)
    # the synth's audio goes to the strip's zynmixer input (the chain's audio graph)
    mixer_in = [dst for dst in chain.audio_routes if str(dst).startswith("zynmixer") and "input_" in str(dst)]
    assert mixer_in and all(chain.audio_routes[dst] == [synth.get_jackname()] for dst in mixer_in)


def test_the_ui_flow_still_makes_one_strip(cm, state_manager):
    from zynqt.chain_edit import ChainEdit
    ce = ChainEdit(state_manager)
    ce.start({"type": "MIDI Synth", "engine": "XS", "midi_chan": 2, "midi_thru": False, "audio_thru": False})
    step, (chain_id, synth) = ce.next_step()
    assert step == "done"
    chain = cm.get_chain(chain_id)
    assert len(strips(chain)) == 1 and chain.zynmixer_proc.eng_code == "MI"
    assert chain.synth_slots == [[synth]]


def test_adding_mi_again_returns_the_strip(cm):
    cm.add_chain(1, midi_chan=0)
    cm.add_processor(1, "XS")
    chain = cm.get_chain(1)
    strip = chain.zynmixer_proc
    assert cm.add_processor(1, "MI") is strip
    assert cm.add_processor(1, "MR") is None                          # one strip per chain
    assert strips(chain) == [strip]


def test_replacing_the_synth_keeps_the_strip(cm):
    cm.add_chain(1, midi_chan=0)
    old = cm.add_processor(1, "XS")
    strip = cm.get_chain(1).zynmixer_proc
    new = cm.add_processor(1, "XS", cm.get_chain(1).get_slot(old))      # a synth replaces the synth
    chain = cm.get_chain(1)
    assert chain.synth_slots == [[new]] and strips(chain) == [strip]


def test_an_empty_midi_chain_gets_the_strip_with_its_first_synth(cm):
    cm.add_chain(1, midi_chan=0)
    assert cm.get_chain(1).is_midi_only()
    cm.add_processor(1, "XS")
    assert cm.get_chain(1).zynmixer_proc.eng_code == "MI"


def test_midi_chains_stay_midi_only(cm):
    cm.add_chain(1, midi_chan=0)
    cm.add_processor(1, "XM")
    chain = cm.get_chain(1)
    assert chain.zynmixer_proc is None and chain.is_midi_only()


def test_audio_effects_alone_get_no_strip(cm):
    """An audio effect in a strip-less chain: what the chain is for is the caller's (as the UI)"""
    cm.add_chain(1, midi_chan=None, audio_thru=False)
    cm.add_processor(1, "XF")
    assert cm.get_chain(1).zynmixer_proc is None


def test_modulation_chains_and_local_modulators_get_no_strip(cm):
    mod_id = cm.add_modulation_chain()
    lfo = cm.add_processor(mod_id, "XL")
    assert lfo.type == "Modulator" and strips(cm.get_chain(mod_id)) == []
    cm.add_chain(1, midi_chan=0)
    local = cm.add_processor(1, "XL", as_modulator=True)
    assert local.type == "Modulator" and cm.get_chain(1).zynmixer_proc is None


def test_mixbus_and_main_unchanged(cm):
    bus = cm.add_chain(None, audio_thru=True)
    cm.add_processor(bus, "MR")
    assert cm.get_chain(bus).is_mixbus() and len(strips(cm.get_chain(bus))) == 1
    main = cm.get_chain(0)
    assert [p.eng_code for p in strips(main)] == ["MR"]


def test_snapshot_round_trip_keeps_one_strip(cm, state_manager):
    cm.add_chain(1, midi_chan=0)
    cm.add_processor(1, "XS")
    state = json.loads(json.dumps(cm.get_state()))
    cm.set_state(state, {})
    chain = cm.get_chain(1)
    assert len(strips(chain)) == 1 and chain.zynmixer_proc.eng_code == "MI"


def test_old_strip_less_chain_loads_as_saved(cm):
    """No load-time repair (no compat shims): a chain saved without its strip (made by a script
    before this) comes back without one; new chains are made right instead"""
    cm.add_chain(1, midi_chan=0)
    cm.add_processor(1, "XS")
    state = json.loads(json.dumps(cm.get_state()))
    strip_id = str(cm.get_chain(1).zynmixer_proc.id)
    state["1"]["slots"] = [s for s in state["1"]["slots"] if strip_id not in s]
    cm.set_state(state, {})
    chain = cm.get_chain(1)
    assert chain.synth_slots and chain.zynmixer_proc is None
