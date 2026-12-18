"""Phrase launchers and their children on the REAL libzynseq.so, on a dummy jackd in freewheel.

Starting a phrase launcher (sequence PHRASE_CHANNEL of a phrase) sets its child sequences (the pads of the chains
in that row) to STARTING at once, so the pads show them queued; they join the list of playing sequences only when
the phrase starts. When the phrase never starts (another phrase replaced it, it was toggled off or everything was
stopped while it waited for the bar), its children must not stay STARTING: they would never start, never be stopped
by the other pads of their group and show as queued for good (the launcher showed several clips of a chain as
playing at once).
"""

import pytest

from tests.native.zynseq.conftest import PLAYING, REPEAT_ENDLESS, STARTING, STOPPED
from tests.native.zynseq.test_sequence import rig  # noqa: F401 (the module's JACK rig)

pytestmark = [pytest.mark.native, pytest.mark.jack]

PHRASE_CHANNEL = 32
CHILD = 0              # the child sequence (channel 0) of each phrase: all of them in group 0


@pytest.fixture
def phrases(seq, rig):  # noqa: F811
    """Phrases 0..3 with an endless child on channel 0; phrase 0 plays (its child too)"""
    for phrase in range(4):
        seq.setSequenceRepeat(0, phrase, CHILD, REPEAT_ENDLESS)
        seq.setSequenceRepeat(0, phrase, PHRASE_CHANNEL, REPEAT_ENDLESS)
    seq.setPlayState(0, 0, PHRASE_CHANNEL, STARTING)
    rig.run(1.0)                                    # half a bar (4 beats at 120 BPM: 2 s)
    assert seq.getPlayState(0, 0, CHILD) == PLAYING
    return seq


@pytest.mark.xfail(strict=True, reason="the children of a phrase replaced before it started stay STARTING")
def test_children_of_a_phrase_replaced_before_it_started_stop(phrases, rig):  # noqa: F811
    phrases.setPlayState(0, 1, PHRASE_CHANNEL, STARTING)
    rig.run(0.2)
    assert phrases.getPlayState(0, 1, CHILD) == STARTING          # queued with its phrase
    phrases.setPlayState(0, 2, PHRASE_CHANNEL, STARTING)          # another phrase before the bar
    rig.run(3.0)                                                   # past the bar: phrase 2 plays
    assert phrases.getPlayState(0, 2, CHILD) == PLAYING
    assert phrases.getPlayState(0, 1, PHRASE_CHANNEL) == STOPPED
    assert phrases.getPlayState(0, 1, CHILD) == STOPPED
    assert phrases.getPlayState(0, 0, CHILD) == STOPPED


@pytest.mark.xfail(strict=True, reason="the children of a phrase toggled off before it started stay STARTING")
def test_children_of_a_phrase_toggled_off_before_it_started_stop(phrases, rig):  # noqa: F811
    phrases.togglePlayState(0, 3, PHRASE_CHANNEL)                  # start ...
    rig.run(0.2)
    assert phrases.getPlayState(0, 3, CHILD) == STARTING
    phrases.togglePlayState(0, 3, PHRASE_CHANNEL)                  # ... and cancel before the bar
    rig.run(3.0)
    assert phrases.getPlayState(0, 3, PHRASE_CHANNEL) == STOPPED
    assert phrases.getPlayState(0, 3, CHILD) == STOPPED
    assert phrases.getPlayState(0, 0, CHILD) == PLAYING            # the playing phrase goes on


@pytest.mark.xfail(strict=True, reason="stop() leaves the children of a waiting phrase STARTING")
def test_stop_stops_the_children_of_a_waiting_phrase(phrases, rig):  # noqa: F811
    phrases.setPlayState(0, 1, PHRASE_CHANNEL, STARTING)
    rig.run(0.2)
    phrases.stop()
    rig.run(0.2)
    assert [phrases.getPlayState(0, phrase, CHILD) for phrase in (0, 1)] == [STOPPED, STOPPED]
    assert phrases.getPlayingSequences() == 0
