"""Note ends in the MPE expander (docs/zynmod.md "Note ends"), on the REAL libzynmod.so offline:

- a voice released by its note off is releasing until its end: a note takes a free voice (idle or ended) first, a
  releasing one only when none is free (then the oldest released), a sounding one last (a steal);
- the ends a synth reports (zynmod_expander_note_end: clapjack's "#NOTE> end ... plugin|timeout", by member channel
  and key) end it; one of an older note of the channel and key ends nothing; one while the key is held ends the
  voice at its note off; "lost" ends every releasing voice;
- without the synth's ends (LV2, external devices) the release time ends it (release_ms; a following ZM Envelope's
  release too);
- the per-voice modulation runs until the end;
- choke: a voice taken while it sounds or releases gets CC 120 on its member channel before the new note on, only
  with the expander's choke option (a port taking CLAP notes only);
- a note whose parent plays in the same expander follows the parent's lanes during the parent's life: until the
  parent's end, not its note off;
- the C allocator with ends against the Python one (zyngine/zynmod_modulators.py PolyAllocator) event by event."""

import random

import pytest

from tests.native.zynmod.conftest import linear_map
from tests.native.zynmod.test_mpe import N, c_events, expander, lfo_setup, py_events, python_alloc, random_stream, run
from tests.native.zynmod.test_zm_lanes import lanes_setup, zid, LINEAR, V
from zyngine import zynmod_modulators as zm
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

RATE = 48000
ON, OFF = 0x90, 0x80


def notes_and_ccs(out, frame):
    """The note messages and all sound off (CC 120) sent at a frame (the voice's expression left out)"""
    return [d for f, d in out if f == frame and (d[0] & 0xF0 in (0x80, 0x90) or (d[0] & 0xF0 == 0xB0 and d[1] == 120))]


def note_ons(out):
    """[(frame, member channel, key)] of the note ons sent"""
    return [(f, d[0] & 0x0F, d[1]) for f, d in out if d[0] & 0xF0 == 0x90 and d[2]]


def three_released(r, x, frame=10):
    """Three voices used and released in order (60, 62, 64 on channels 2, 3, 4): all releasing (run's frames count from
    each call's first)"""
    events = {frame: [bytes([ON, 60, 100]), bytes([ON, 62, 100]), bytes([ON, 64, 100])],
              frame + 100: [bytes([OFF, 60, 0])], frame + 200: [bytes([OFF, 62, 0])],
              frame + 300: [bytes([OFF, 64, 0])]}
    out, _ = run(r, x, 1, events=events)
    assert note_ons(out) == [(frame, 1, 60), (frame, 2, 62), (frame, 3, 64)]
    assert r.expander_info(x)["voice_state"][:3] == [zynmod.VS_RELEASED] * 3


def test_an_ended_voice_is_taken_before_older_releasing_ones(offline):
    r = offline
    x = expander(r, voices=3, note_ends=1)
    r.commit()
    three_released(r, x)
    # the synth ended 62's voice (channel 2: the second voice), 60's still sounds
    assert r.expander_note_end(x, 2, 62)
    out, _ = run(r, x, 1, events={5: [bytes([ON, 70, 100])]})
    assert note_ons(out) == [(5, 2, 70)]
    info = r.expander_info(x)
    assert info["ends_in"] == 1 and info["releasing_taken"] == 0 and info["steals"] == 0


def test_releasing_voices_are_taken_oldest_released_first_when_none_is_free(offline):
    r = offline
    x = expander(r, voices=3, note_ends=1)
    r.commit()
    three_released(r, x)
    out, _ = run(r, x, 1, events={5: [bytes([ON, 70, 100])], 6: [bytes([ON, 72, 100])]})
    assert note_ons(out) == [(5, 1, 70), (6, 2, 72)]
    info = r.expander_info(x)
    assert info["releasing_taken"] == 2 and info["steals"] == 0
    # no choke without the option
    assert not [d for _, d in out if d[0] & 0xF0 == 0xB0 and d[1] == 120]


def test_a_timeout_ends_the_voice_as_an_end(offline):
    r = offline
    x = expander(r, voices=3, note_ends=1)
    r.commit()
    three_released(r, x)
    assert r.expander_note_end(x, 3, 64, "timeout")
    run(r, x, 1)
    info = r.expander_info(x)
    assert info["voice_state"] == [zynmod.VS_RELEASED, zynmod.VS_RELEASED, zynmod.VS_ENDED]
    assert info["end_timeouts"] == 1 and info["ends_in"] == 0


def test_lost_ends_end_every_releasing_voice(offline):
    r = offline
    x = expander(r, voices=4, note_ends=1)
    r.commit()
    three_released(r, x)
    run(r, x, 1, events={5: [bytes([ON, 72, 100])]})     # (the idle fourth voice: held)
    assert r.expander_note_end(x, 0, 0, "lost")
    run(r, x, 1)
    info = r.expander_info(x)
    assert info["voice_state"] == [zynmod.VS_ENDED] * 3 + [zynmod.VS_HELD] and info["ends_lost"] == 1


def test_an_end_of_an_older_note_of_the_key_ends_nothing(offline):
    """Voice 1 plays 60, is released, taken again by 60 (repeated fast): the first 60's end (it was choked or
    released) mustn't end the second, the second's end ends the voice"""
    r = offline
    x = expander(r, voices=1, note_ends=1)
    r.commit()
    run(r, x, 1, events={10: [bytes([ON, 60, 100])], 20: [bytes([OFF, 60, 0])], 30: [bytes([ON, 60, 100])],
                         40: [bytes([OFF, 60, 0])]})
    assert r.expander_note_end(x, 1, 60)
    run(r, x, 1)
    info = r.expander_info(x)
    assert info["voice_state"] == [zynmod.VS_RELEASED] and info["ends_in"] == 1 and info["ends_unmatched"] == 0
    assert r.expander_note_end(x, 1, 60)
    run(r, x, 1)
    assert r.expander_info(x)["voice_state"] == [zynmod.VS_ENDED]
    # a third end has no note: unmatched; another channel's or key's: unmatched
    assert r.expander_note_end(x, 1, 60) and r.expander_note_end(x, 5, 60) and r.expander_note_end(x, 1, 61)
    run(r, x, 1)
    assert r.expander_info(x)["ends_unmatched"] == 3


def test_an_end_while_the_key_is_held_ends_the_voice_at_its_note_off(offline):
    r = offline
    x = expander(r, voices=2, note_ends=1)
    r.commit()
    run(r, x, 1, events={10: [bytes([ON, 60, 100])]})
    assert r.expander_note_end(x, 1, 60)        # (a one-shot: the plugin ended its voice, the key is down)
    run(r, x, 1)
    info = r.expander_info(x)
    assert info["voice_state"][0] == zynmod.VS_HELD and info["ends_held"] == 1
    run(r, x, 1, events={10: [bytes([OFF, 60, 0])]})
    assert r.expander_info(x)["voice_state"][0] == zynmod.VS_ENDED


@pytest.mark.parametrize("choke", [0, 1])
def test_a_steal_chokes_only_with_the_option(offline, choke):
    r = offline
    x = expander(r, voices=2, choke=choke, note_ends=1)
    r.commit()
    out, _ = run(r, x, 1, events={10: [bytes([ON, 60, 100])], 11: [bytes([ON, 62, 100])],
                                  20: [bytes([ON, 64, 100])]})
    at20 = notes_and_ccs(out, 20)
    if choke:
        # the stolen note's off, all sound off on its member channel (clapjack: a NOTE_CHOKE of that voice), the note
        assert at20 == [b"\x81\x3c\x40", b"\xb1\x78\x00", b"\x91\x40\x64"]
    else:
        assert at20 == [b"\x81\x3c\x40", b"\x91\x40\x64"]
    info = r.expander_info(x)
    assert info["steals"] == 1 and info["chokes"] == choke


def test_a_releasing_voice_taken_is_choked_with_the_option(offline):
    r = offline
    x = expander(r, voices=3, choke=1, note_ends=1)
    r.commit()
    three_released(r, x)
    out, _ = run(r, x, 1, events={5: [bytes([ON, 70, 100])]})
    assert notes_and_ccs(out, 5) == [b"\xb1\x78\x00", b"\x91\x46\x64"]
    assert r.expander_info(x)["chokes"] == 1


def test_the_release_time_ends_voices_without_note_ends(offline):
    """release_ms 18 (864 frames): releasing until then, ended after; with the synth's ends (note_ends) the release
    time doesn't apply"""
    r = offline
    x = expander(r, voices=3, release_ms=18)
    r.commit()
    three_released(r, x)            # (released at 110, 210, 310)
    run(r, x, 1)                    # (cycle 2 starts at 512: none ended yet)
    assert r.expander_info(x)["voice_state"] == [zynmod.VS_RELEASED] * 3
    run(r, x, 1)                    # (1024 - 110 >= 864: the first ended, 1024 - 210 not)
    assert r.expander_info(x)["voice_state"] == [zynmod.VS_ENDED, zynmod.VS_RELEASED, zynmod.VS_RELEASED]
    run(r, x, 1)
    info = r.expander_info(x)
    assert info["voice_state"] == [zynmod.VS_ENDED] * 3 and info["ended_by_time"] == 3
    y = expander(r, voices=3, release_ms=18, note_ends=1)
    r.commit()
    three_released(r, y)
    run(r, y, 4)
    assert r.expander_info(y)["voice_state"] == [zynmod.VS_RELEASED] * 3


def test_a_following_envelope_keeps_the_voice_releasing_until_it_is_idle(offline):
    r = offline
    x = expander(r, voices=2, release_ms=0)
    z = r.add_zm("Envelope")
    for k, v in (("attack", 0.001), ("decay", 0.001), ("sustain", 1.0), ("release", 0.05)):
        r.set_zm_param(z, k, v)
    r.set_zm_expander(z, x)
    r.add_zm_source(z)
    r.commit()
    run(r, x, 1, events={10: [bytes([ON, 60, 100])], 100: [bytes([OFF, 60, 0])]})
    run(r, x, 2)                    # (50 ms = 2400 frames: still releasing at 1536)
    assert r.expander_info(x)["voice_state"][0] == zynmod.VS_RELEASED
    run(r, x, 4)
    assert r.expander_info(x)["voice_state"][0] == zynmod.VS_ENDED


def test_the_voices_modulation_runs_until_its_end(offline):
    """An LFO per voice to MPE pitch: its bends go on after the note off until the synth's end, none after"""
    r = offline
    x = expander(r, voices=2, step=64, note_ends=1)
    z, s = lfo_setup(r, x, rate=20.0)
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    r.add_binding(s, t, 0.2)
    r.commit()
    out, _ = run(r, x, 6, events={10: [b"\x90\x3c\x64"], 600: [b"\x80\x3c\x00"]})
    bends = [f for f, d in out if d[0] == 0xE1]
    assert max(bends) >= 6 * N - 64, "still modulated 2500 frames after the note off (no end yet)"
    assert r.expander_note_end(x, 1, 60)
    out, _ = run(r, x, 4)
    assert not [f for f, d in out if d[0] == 0xE1], "the end stops it"


def test_the_release_time_bounds_the_modulation_without_note_ends(offline):
    r = offline
    x = expander(r, voices=2, step=64, release_ms=10)
    z, s = lfo_setup(r, x, rate=20.0)
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    r.add_binding(s, t, 0.2)
    r.commit()
    out, _ = run(r, x, 6, events={10: [b"\x90\x3c\x64"], 600: [b"\x80\x3c\x00"]})
    bends = [f for f, d in out if d[0] == 0xE1]
    assert 600 + 480 - 64 <= max(bends) < 600 + 480 + 64


def test_fast_repeated_notes_take_no_sounding_voice_while_one_is_free(offline):
    """A note a period, 4 voices, the synth's ends 300 to 2500 frames after their note offs (more notes sounding than
    voices at times): no note takes a releasing voice while an ended one exists, none steals, the ends arrive"""
    r = offline
    rng = random.Random(5)
    x = expander(r, voices=4, note_ends=1, choke=1)
    r.commit()
    pending = []        # (frame of the end, channel, key)
    taken_while_free = 0
    for c in range(40):
        f0 = c * N
        for end in [p for p in pending if p[0] < f0]:
            assert r.expander_note_end(x, end[1], end[2])
            pending.remove(end)
        info = r.expander_info(x)
        free = sum(s in (zynmod.VS_IDLE, zynmod.VS_ENDED) for s in info["voice_state"])
        before = info["releasing_taken"]
        key = 60 + c % 5
        out, _ = run(r, x, 1, events={10: [bytes([ON, key, 100])], 200: [bytes([OFF, key, 0])]})
        ch = [d[0] & 0x0F for f, d in out if d[0] & 0xF0 == 0x90]
        pending.append((f0 + 200 + rng.randint(300, 2500), ch[0], key))
        if free and r.expander_info(x)["releasing_taken"] > before:
            taken_while_free += 1
    info = r.expander_info(x)
    assert taken_while_free == 0 and info["steals"] == 0 and info["ends_in"] >= 30


@pytest.mark.parametrize("end_at", [13000, None])
def test_a_child_follows_its_parents_lanes_until_the_parents_end(offline, end_at):
    """The parent (zynseq's note, a rise over 4 steps = 24000 frames from frame 1000) plays in the expander; a child
    (a MIDI tool's, its parent known) starts at 7000 following the parent's lanes. The parent's note off at 9000; with
    the synth's ends the child keeps following until the parent's end (posted at 13000), then holds there; without
    one it follows on"""
    r = offline
    r.set_tempo(120.0)
    ring = zynmod.LaneRing.new()
    assert r.set_lane_ring(ring) == 0
    x = expander(r, voices=4, tool_notes=1, note_ends=1)
    z, _, srcs = lanes_setup(r, x=x)
    assert r.offline_capture_voices(srcs[0]) == 0
    r.commit()
    parent = zid(7)
    child = []
    for c in range(100):
        f0 = c * N
        if f0 <= 1000 < f0 + N:
            assert ring.push(1000, channel=0, note=48, lanes=[[[0.0, 0, LINEAR, 0], [4.0, V, LINEAR, 0]]],
                             steps_per_beat=4.0, duration=8.0, id=parent)
            assert r.offline_expander_midi(x, 1000 - f0, bytes([ON, 48, 100]), id=parent) == 0
        if f0 <= 7000 < f0 + N:
            assert r.offline_expander_midi(x, 7000 - f0, bytes([ON, 60, 100]), id=0x50000001, parent=parent) == 0
        if f0 <= 9000 < f0 + N:
            assert r.offline_expander_midi(x, 9000 - f0, bytes([OFF, 48, 0]), id=parent) == 0
        if end_at is not None and f0 <= end_at < f0 + N:
            assert r.expander_note_end(x, 1, 48)
        assert r.offline_process(N) == 0
        child += r.offline_voice_values(srcs[0], 1, N)      # (the child: voice 2)
    r.set_lane_ring(None)
    # following: the parent's rise at 7000 = 6000/24000
    assert child[7000] == pytest.approx(0.25, abs=1e-3)
    assert child[12000] == pytest.approx(11000 / 24000, abs=1e-3), "past the parent's note off: still following"
    if end_at is None:
        assert child[20000] == pytest.approx(19000 / 24000, abs=1e-3)
    else:
        # the end is taken at the start of the cycle it was posted in: held from there
        held = (end_at // N * N - 1000) / 24000
        assert child[14000] == pytest.approx(held, abs=1e-3) and child[20000] == pytest.approx(held, abs=1e-3)


@pytest.mark.parametrize("voices", [1, 3, 4, 7])
def test_poly_allocator_parity_with_ends(zmlib, voices):
    """Random ends (the pseudo event 0xF4 VOICE: zm_alloc_end) among the notes: the C allocator's events, also which
    note took a releasing voice, equal the Python one's"""
    rng = random.Random(voices)
    for run_ in range(20):
        stream = []
        for e in random_stream(rng, 300, chans=(0, 1)):
            stream.append(e)
            if rng.random() < 0.3:
                stream.append((0xF4, rng.randrange(voices), 0))
        c = c_events(zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, voices, 0, stream, max_out=4096), rvel=True)
        a = zm.PolyAllocator(voices)
        p = []
        for st, d1, d2 in stream:
            if st == 0xF4:
                a.end(d1)
            else:
                p += python_alloc(a, [(st, d1, d2)])
        assert c == py_events(p, rvel=True), (voices, run_)
        c_rel = [e["releasing"] for e in zynmod.alloc_run(zmlib, zynmod.ALLOC_POLY, voices, 0, stream, max_out=4096)]
        assert c_rel == [int(e.releasing) for e in p], (voices, run_)
