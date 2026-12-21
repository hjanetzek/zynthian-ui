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


# Restore paths (regression of the one-strip guard: 007-DronX7 lost its saved MI): a strip
# restored with its id loads as saved, nothing restored gets an automatic strip


def test_restored_synth_before_its_mi_keeps_the_saved_strip(cm):
    """A chain lists its synth before its MI (as every saved instrument chain, 007-DronX7): the
    synth is restored with its id (no automatic strip), then the saved MI with its id"""
    before = set(cm.processors)
    cm.set_state({"1": {"midi_chan": 0, "slots": [{"11": "XS"}, {"15": "MI"}]}}, {})
    chain = cm.get_chain(1)
    assert [p.id for p in chain.synth_slots[0]] == [11]
    assert strips(chain) == [cm.processors[15]] and chain.zynmixer_proc is cm.processors[15]
    assert set(cm.processors) - before == {11, 15}


def test_a_saved_mi_in_main_loads_beside_mains_mr(cm):
    """007-DronX7's Main: [Shiroverb], [8 MI], [-1 MR]. Main's own MR (-1) is kept, the saved MI
    loads with its id (refused as a double strip by the guard before)"""
    before = set(cm.processors)
    state = {"0": {"midi_chan": None, "audio_thru": True, "slots": [{"8": "MI"}, {"-1": "MR"}]},
             "1": {"midi_chan": 0, "slots": [{"1": "XS"}, {"5": "MI"}]}}
    cm.set_state(state, {})
    assert 8 in cm.processors and cm.processors[8].eng_code == "MI"
    assert cm.processors[8] in cm.get_chain(0).get_processors()
    assert strips(cm.get_chain(1)) == [cm.processors[5]]
    assert set(cm.processors) - before == {1, 5, 8}                  # no automatic strip anywhere


def test_no_automatic_strip_while_a_state_loads(cm, monkeypatch):
    """A synth added without an id inside a restore (an engine replacement or a fallback while
    set_state runs) gets no strip: the chain's saved MI, with its id, comes after it"""
    add_chain_from_state = cm.add_chain_from_state

    def with_fallback(chain_id, chain_state):
        chain_id = add_chain_from_state(chain_id, chain_state)
        if chain_id == 1:
            cm.add_processor(chain_id, "XG")                          # a new add, no id
        return chain_id

    monkeypatch.setattr(cm, "add_chain_from_state", with_fallback)
    cm.set_state({"1": {"midi_chan": 0, "slots": [{"11": "XS"}, {"15": "MI"}]}}, {})
    chain = cm.get_chain(1)
    assert strips(chain) == [cm.processors[15]] and chain.zynmixer_proc.id == 15


def test_round_trip_keeps_the_strip_id(cm):
    cm.add_chain(1, midi_chan=0)
    cm.add_processor(1, "XS")
    strip_id = cm.get_chain(1).zynmixer_proc.id
    state = json.loads(json.dumps(cm.get_state()))
    cm.set_state(state, {})
    assert [p.id for p in strips(cm.get_chain(1))] == [strip_id]


def test_reloading_the_synth_keeps_one_strip(cm):
    cm.add_chain(1, midi_chan=0)
    synth = cm.add_processor(1, "XS")
    strip = cm.get_chain(1).zynmixer_proc
    new = cm.reload_processor(synth)
    chain = cm.get_chain(1)
    assert new is not None and new.id == synth.id
    assert strips(chain) == [strip]
