"""Mute and solo of every chain (zynthian_chain_manager.get/set_chain_mute, _solo): a chain with a mixer
strip mutes there; a MIDI-only chain (MIDI tools, an empty MIDI chain: no strip) drops notes at its MIDI
input (the zmop's drop-notes flag), sends note offs for what sounds, keeps it in its state. Solo among the
MIDI-only chains: the others drop notes while one is soloed."""

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def cm(state_manager):
    cm = state_manager.chain_manager
    for chain_id in [c for c in list(cm.chains) if c != 0]:
        cm.remove_chain(chain_id)
    return cm


def drops(zyncore):
    """{zmop: flag} of the drop-notes calls so far (the last one per zmop)"""
    out = {}
    for iz, flag in zyncore.calls_to("zmop_set_flag_dropnote"):
        out[iz] = flag
    return out


def midi_chain(cm, chain_id, chan):
    assert cm.add_chain(chain_id, midi_chan=chan, midi_thru=True) == chain_id
    chain = cm.chains[chain_id]
    assert chain.is_midi_only()
    return chain


def test_muting_a_midi_chain_drops_its_notes(cm, zyncore):
    a = midi_chain(cm, 1, 0)
    zyncore.reset_fake()
    cm.set_chain_mute(1, True)
    assert cm.get_chain_mute(1) is True
    assert drops(zyncore) == {a.zmop_index: 1}
    assert zyncore.calls_to("ui_send_all_notes_off_chain") == [(a.zmop_index,)]
    cm.set_chain_mute(1, False)
    assert drops(zyncore) == {a.zmop_index: 0} and cm.get_chain_mute(1) is False


def test_solo_among_midi_chains(cm, zyncore):
    a, b, c = midi_chain(cm, 1, 0), midi_chain(cm, 2, 1), midi_chain(cm, 3, 2)
    zyncore.reset_fake()
    cm.set_chain_solo(1, True)
    assert drops(zyncore) == {b.zmop_index: 1, c.zmop_index: 1}
    cm.set_chain_solo(2, True)
    assert drops(zyncore)[b.zmop_index] == 0
    cm.set_chain_mute(2, True)                       # mute wins over solo
    assert drops(zyncore)[b.zmop_index] == 1
    cm.remove_chain(1)
    cm.set_chain_mute(2, False)
    assert drops(zyncore)[b.zmop_index] == 0 and drops(zyncore)[c.zmop_index] == 1   # 2 is still soloed
    cm.set_chain_solo(2, False)
    assert drops(zyncore)[c.zmop_index] == 0


def test_a_removed_chain_frees_its_zmop_flag(cm, zyncore):
    a = midi_chain(cm, 1, 0)
    cm.set_chain_mute(1, True)
    iz = a.zmop_index
    zyncore.reset_fake()
    cm.remove_chain(1)
    assert drops(zyncore) == {iz: 0}


def test_mute_and_solo_are_in_the_chain_state(cm, zyncore):
    midi_chain(cm, 1, 0)
    midi_chain(cm, 2, 1)
    cm.set_chain_mute(1, True)
    cm.set_chain_solo(2, True)
    s1, s2 = cm.chains[1].get_state(), cm.chains[2].get_state()
    assert s1["midi_mute"] is True and "midi_solo" not in s1 and s2["midi_solo"] is True
    cm.remove_chain(1)
    cm.remove_chain(2)
    zyncore.reset_fake()
    cm.add_chain_from_state(1, s1)
    cm.add_chain_from_state(2, s2)
    assert cm.get_chain_mute(1) and cm.get_chain_solo(2)
    assert drops(zyncore)[cm.chains[1].zmop_index] == 1


def test_a_chain_with_a_mixer_strip_mutes_there(cm, zyncore):
    cm.add_chain(4, midi_chan=None, audio_thru=True)
    chain = cm.chains[4]
    if chain.zynmixer_proc is None:
        pytest.skip("no mixer strip with the faked mixer")
    zyncore.reset_fake()
    cm.set_chain_mute(4, True)
    assert cm.get_chain_mute(4) is True
    assert drops(zyncore) == {}
    cm.set_chain_mute(4, False)
    cm.set_chain_solo(4, True)
    assert cm.get_chain_solo(4) is True
    cm.set_chain_solo(4, False)


def test_unknown_chains_are_ignored(cm):
    cm.set_chain_mute(99, True)
    assert cm.get_chain_mute(99) is False and cm.get_chain_solo(99) is False
