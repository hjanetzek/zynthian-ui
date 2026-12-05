"""zyngine.zynthian_chain.rebuild_midi_graph() with a processor whose engine isn't there (bare chain, autoconnect stubbed)."""

from types import SimpleNamespace

import pytest

import zynautoconnect
from zyngine.zynthian_chain import zynthian_chain


@pytest.fixture
def lock(monkeypatch):
    state = SimpleNamespace(held=0)

    def acquire():
        state.held += 1
        return True

    def release():
        state.held -= 1

    monkeypatch.setattr(zynautoconnect, "acquire_lock", acquire)
    monkeypatch.setattr(zynautoconnect, "release_lock", release)
    monkeypatch.setattr(zynautoconnect, "request_midi_connect", lambda fast=False: None)
    return state


def make_chain(synth_engine):
    chain = zynthian_chain.__new__(zynthian_chain)
    chain.midi_slots = []
    chain.synth_slots = [[SimpleNamespace(engine=synth_engine, type="MIDI Synth")]]
    chain.audio_slots = [[SimpleNamespace(engine=None, eng_code="JV")]]
    chain.midi_thru = False
    chain.midi_in = []
    chain.midi_out = ["out"]
    return chain


def test_processors_without_engine_are_skipped(lock):
    chain = make_chain(None)
    chain.rebuild_midi_graph()
    assert chain.midi_routes == {"out": []}
    assert lock.held == 0


def test_the_autoconnect_lock_is_released_when_building_fails(lock):
    chain = make_chain(SimpleNamespace())  # an engine without get_jackname()
    with pytest.raises(AttributeError):
        chain.rebuild_midi_graph()
    assert lock.held == 0


# Audio effects with a MIDI input get what the synth gets (vocoders, pitch-tracking effects, ...)

def fx_chain(midi_slots=()):
    chain = zynthian_chain.__new__(zynthian_chain)
    chain.midi_slots = [list(s) for s in midi_slots]
    synth = SimpleNamespace(type="MIDI Synth", engine=SimpleNamespace(get_jackname=lambda: "synth"))
    chain.synth_slots = [[synth]]
    chain.audio_slots = [[SimpleNamespace(eng_code="JV", engine=SimpleNamespace(jackname="fx"))],
                         [SimpleNamespace(eng_code="MR", engine=SimpleNamespace(jackname="mixer"))]]
    chain.midi_thru = False
    chain.midi_in = ["ZynMidiRouter:ch1_out"]
    chain.midi_out = ["out"]
    return chain


def test_audio_fx_get_the_chain_midi_input_without_midi_tools(lock):
    chain = fx_chain()
    chain.rebuild_midi_graph()
    assert chain.midi_routes["fx"] == ["ZynMidiRouter:ch1_out"]
    assert "mixer" not in chain.midi_routes          # MI / MR processors get no MIDI
    assert chain.midi_routes["out"] == []            # the chain's MIDI output is unchanged


def test_audio_fx_get_the_last_midi_tool_output(lock):
    tool = SimpleNamespace(get_jackname=lambda: "arp")
    chain = fx_chain(midi_slots=[[tool]])
    chain.rebuild_midi_graph()
    assert chain.midi_routes["fx"] == ["arp"]
    assert chain.midi_routes["synth"] == ["arp"]
