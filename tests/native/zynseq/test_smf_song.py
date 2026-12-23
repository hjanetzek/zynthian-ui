"""A MIDI file imported as a zynseq song (zyngui/zynthian_smf_song.py) on the REAL libzynseq.so.

The song (tests/data/smf/two_hands.mid, ~3 minutes, two hands on two channels, 3/4 -> 4/4 -> 6/8, tempo
changes at a bar line and inside a bar) is imported into a scene of its own, played in freewheel and every
note on/off zynseq sends is compared with the file's timing (its ticks through its tempo map).
Also: save/load of the state with the song, locating into the middle of the long patterns, the tempo and
time signature the timebase sets while playing.
"""

import json
import logging
import os
import time
from collections import defaultdict

import pytest

from tests.jacktest import Recorder
from tests.native.zynseq.conftest import PLAYING, STARTING, STOPPED
from tests.native.zynseq.test_sequence import Rig
from zyngui import zynthian_smf_song as smfsong

pytestmark = [pytest.mark.native, pytest.mark.jack]

log = logging.getLogger(__name__)
DATA = os.path.join(os.path.dirname(__file__), "..", "..", "data", "smf")
SONG = os.path.join(DATA, "two_hands.mid")
RATE = 48000
PPQN = 1920
# Tolerances in frames (48 kHz): a zynseq clock is 12.5 frames at 120 BPM; a tempo change takes effect
# for the ticks of the next JACK period (256 frames), the ticks left in its own period keep the old tempo.
TOL_ON = 40
TOL_OFF = 60


@pytest.fixture(scope="module")
def rig(jack_server, zynseq):
    rig = Rig(jack_server)
    yield rig
    rig.close()


@pytest.fixture
def song(seq, rig):
    """two_hands.mid imported into a new scene; the rig's recording cleared. Stops the transport
    afterwards"""
    ref, plan = smfsong.import_smf(seq, SONG)
    rig.run(0.2)
    rig.rec.clear()
    yield seq, ref, plan
    # the transport stops at a bar line once nothing plays: stopped here, so that the next tests
    # (zynsmf's player follows the transport) start with it stopped
    seq.stop()
    seq.transportStop(255)
    rig.run(0.5)


def seconds_of(smf):
    """tick -> seconds of the file, with its tempo map (BPM rounded as the timebase keeps it)"""
    tempos = [(t, round(b, 2)) for t, b in smf.tempos] or [(0, 120.0)]
    if tempos[0][0] > 0:
        tempos.insert(0, (0, 120.0))

    def sec(tick):
        s, last_t, bpm = 0.0, 0, tempos[0][1]
        for t, b in tempos[1:]:
            if t >= tick:
                break
            s += (t - last_t) / smf.ppq * 60.0 / bpm
            last_t, bpm = t, b
        return s + (tick - last_t) / smf.ppq * 60.0 / bpm
    return sec


def expected_events(smf):
    """{(status, note): [seconds]} of the file's notes, note offs as 0x80"""
    sec = seconds_of(smf)
    exp = defaultdict(list)
    for t in smf.tracks:
        for n in t.notes:
            exp[(0x90 | t.channel, n.note)].append(sec(n.tick))
            exp[(0x80 | t.channel, n.note)].append(sec(n.tick + n.length))
    return {k: sorted(v) for k, v in exp.items()}


def recorded_events(rig):
    got = defaultdict(list)
    for frame, data in rig.rec.midi["out"]:
        if len(data) == 3 and data[0] & 0xe0 == 0x80:
            status = data[0] if data[0] & 0xf0 == 0x80 or data[2] else 0x80 | (data[0] & 0x0f)
            got[(status, data[1])].append(frame)
    return got


def play(rig, lib, ref, seconds):
    lib.setPlayState(ref.scene, ref.phrase, ref.sequence, STARTING)
    rig.runner.run_seconds(seconds, timeout=300)


def timing_errors(exp, got, origin_frame, origin_sec):
    """[(error in frames, key, i)] per expected event; KeyError/IndexError if events are missing"""
    errors = []
    for key, times in exp.items():
        frames = got.get(key, [])
        assert len(frames) == len(times), f"{key}: {len(frames)} events played, {len(times)} expected"
        for i, (t, f) in enumerate(zip(times, sorted(frames))):
            errors.append((f - origin_frame - (t - origin_sec) * RATE, key, i))
    return errors


def diff(a, b, path=""):
    """The paths where two decoded JSON values differ"""
    if isinstance(a, dict) and isinstance(b, dict):
        return [p for k in sorted(set(a) | set(b)) for p in diff(a.get(k), b.get(k), f"{path}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [p for i, (x, y) in enumerate(zip(a, b)) for p in diff(x, y, f"{path}[{i}]")]
    return [] if a == b else [f"{path}: {str(a)[:60]} != {str(b)[:60]}"]


# --- structure ------------------------------------------------------------------------------------------------
def test_import_makes_a_scene_with_one_song_sequence(song):
    lib, ref, plan = song
    assert ref.scene == lib.getNumScenes() - 1 and ref.scene >= 1
    s = (ref.scene, ref.phrase, ref.sequence)
    assert ref.sequence == 0                                       # the first track's channel
    assert lib.getTracksInSequence(*s) == 2
    assert [lib.getChannel(*s, t) for t in range(2)] == [0, 1]
    assert lib.getSequenceLength(*s) == plan.beats * PPQN
    assert lib.getSequenceName(*s) == b"two_hands"
    assert lib.getSequenceRepeat(*s) == 1
    assert lib.getSequenceGroup(*s) == smfsong.SONG_GROUP
    assert lib.getSequenceFollowAction(*s) == smfsong.FOLLOW_ACTION_NONE
    # timebase: 3/4 at 90, 4/4 at 120 from bar 9, 132 at bar 40 beat 3, 120 from bar 60, 6/8 (3 beats) from bar 80
    assert [lib.getTimeSigAt(*s, b) for b in (1, 8, 9, 79, 80, 92)] == [3, 3, 4, 4, 3, 3]
    assert lib.getTempoAt(*s, 1, 0) == pytest.approx(90.0)
    assert lib.getTempoAt(*s, 40, 0) == pytest.approx(120.0)
    assert lib.getTempoAt(*s, 40, 2 * PPQN) == pytest.approx(132.0)
    assert lib.getTempoAt(*s, 61, 0) == pytest.approx(120.0)
    # 8 bars of 3 + 71 of 4 + 13 of 3 beats
    assert plan.beats == 8 * 3 + 71 * 4 + 13 * 3


def test_import_leaves_scene_0_and_the_selected_pattern_alone(seq):
    seq.selectPattern(77)
    before = json.loads(seq.getState())["scenes"][0]
    smfsong.import_smf(seq, SONG)
    assert seq.getPatternIndex() == 77
    assert json.loads(seq.getState())["scenes"][0] == before


# --- playback -------------------------------------------------------------------------------------------------
def test_song_plays_every_note_in_time(song, rig):
    lib, ref, plan = song
    smf = smfsong.read_smf(SONG)
    exp = expected_events(smf)
    play(rig, lib, ref, 182.0)
    assert lib.getPlayState(ref.scene, ref.phrase, ref.sequence) == STOPPED    # played once, to the end
    got = recorded_events(rig)
    first = min(f for frames in got.values() for f in frames)
    errors = timing_errors(exp, got, first, 0.0)
    on = [abs(e) for e, k, _ in errors if k[0] & 0xf0 == 0x90]
    off = [abs(e) for e, k, _ in errors if k[0] & 0xf0 == 0x80]
    log.warning(f"song timing: {len(on)} notes, note on error max {max(on):.1f} mean {sum(on) / len(on):.1f} "
                f"frames; note off max {max(off):.1f} mean {sum(off) / len(off):.1f}")
    worst = sorted(errors, key=lambda e: -abs(e[0]))[:5]
    if os.environ.get("ZYNTEST_SMF_DUMP"):
        with open(os.environ["ZYNTEST_SMF_DUMP"], "w") as f:
            for e, k, i in errors:
                f.write(f"{exp[k][i]:.4f} {e:.1f} {k[0]:x} {k[1]}\n")
    assert max(on) <= TOL_ON, worst
    assert max(off) <= TOL_OFF, worst
    # the sustain pedal of the left hand
    pedal = [d for _, d in rig.rec.midi["out"] if d[0] == 0xb1 and d[1] == 64]
    assert pedal == [bytes([0xb1, 64, 127]), bytes([0xb1, 64, 0])]


def test_timebase_sets_tempo_and_time_signature_while_playing(song, rig):
    lib, ref, plan = song
    samples = []

    def probe(frame, nframes):
        samples.append((frame, round(lib.getTempo(), 2), lib.getBpb()))
    rig.rec.hooks.append(probe)
    try:
        play(rig, lib, ref, 182.0)
    finally:
        rig.rec.hooks.remove(probe)
    changes = []
    for frame, tempo, bpb in samples:
        if not changes or changes[-1][1:] != (tempo, bpb):
            changes.append((frame, tempo, bpb))
    seq_ = [c[1:] for c in changes]
    assert (90.0, 3) in seq_ and (120.0, 4) in seq_ and (132.0, 4) in seq_
    assert seq_.index((90.0, 3)) < seq_.index((120.0, 4)) < seq_.index((132.0, 4))
    assert seq_[-1] == (120.0, 3)                                   # 6/8 at the end
    smf = smfsong.read_smf(SONG)
    sec = seconds_of(smf)
    start = changes[[c[1:] for c in changes].index((90.0, 3))][0]
    t132 = changes[seq_.index((132.0, 4))][0]
    bar40_beat3 = smf.timesigs[1][0] + 31 * 4 * smf.ppq + 2 * smf.ppq
    assert (t132 - start) / RATE == pytest.approx(sec(bar40_beat3), abs=0.02)


def test_locate_plays_from_inside_the_long_patterns(song, rig):
    """setSequencePlayPosition into bar 40: the tracks play from there (not from their pattern starts), with
    the tempo of bar 40 (120 BPM, 132 from beat 3)"""
    lib, ref, plan = song
    smf = smfsong.read_smf(SONG)
    s = (ref.scene, ref.phrase, ref.sequence)
    bar40 = (8 * 3 + 31 * 4) * PPQN
    lib.setSequencePlayPosition(*s, bar40)
    assert lib.getSequencePlayPosition(*s) == bar40
    play(rig, lib, ref, 4.0)
    lib.setPlayState(*s, STOPPED)
    rig.runner.run_seconds(2.0)
    got = recorded_events(rig)
    # stopping leaves no note sounding
    for (status, note), frames in got.items():
        if status & 0xf0 == 0x90:
            assert len(got.get((0x80 | status & 0x0f, note), [])) == len(frames), (status, note)
    sec = seconds_of(smf)
    bar40_tick = smf.timesigs[1][0] + 31 * 4 * smf.ppq
    first = min(f for frames in got.values() for f in frames)
    # the notes of the file from bar 40 for 3.5 s
    exp = defaultdict(list)
    t0 = sec(bar40_tick)
    for t in smf.tracks:
        for n in t.notes:
            if n.tick >= bar40_tick and sec(n.tick) - t0 < 3.5:
                exp[(0x90 | t.channel, n.note)].append(sec(n.tick))
    played_on = {k: v for k, v in got.items() if k[0] & 0xf0 == 0x90}
    errors = []
    for key, times in exp.items():
        frames = sorted(played_on.get(key, []))
        assert len(frames) >= len(times), f"{key}: {frames} for {times}"
        errors += [f - first - (t - t0) * RATE for t, f in zip(times, frames)]
    assert max(abs(e) for e in errors) <= TOL_ON


def test_song_survives_save_and_load(song, rig):
    """getState/setState keeps tracks, patterns, timebase, repeat 1 (no loop) and the playback"""
    lib, ref, plan = song
    s = (ref.scene, ref.phrase, ref.sequence)
    t = time.monotonic()
    state = lib.getState()
    t_get = time.monotonic() - t
    play(rig, lib, ref, 20.0)
    lib.setPlayState(*s, STOPPED)
    rig.runner.run_seconds(0.2)
    before = [d for _, d in rig.rec.midi["out"] if d[0] & 0xf0 in (0x90, 0xb0)]
    lib.reset()
    t = time.monotonic()
    assert lib.setState(state)
    t_set = time.monotonic() - t
    log.warning(f"state with the song: {len(state)} bytes, getState {t_get * 1000:.1f} ms, "
                f"setState {t_set * 1000:.1f} ms")
    assert lib.getTracksInSequence(*s) == 2
    assert lib.getSequenceRepeat(*s) == 1
    assert lib.getSequenceGroup(*s) == smfsong.SONG_GROUP
    assert lib.getTimeSigAt(*s, 80) == 3
    assert lib.getTempoAt(*s, 40, 2 * PPQN) == pytest.approx(132.0)
    # the song's sequence and the patterns as saved (the other sequences load with another followAction: the
    # older loop format is converted on load)
    loaded, saved = json.loads(lib.getState()), json.loads(state)

    def song_seq(st):
        return st["scenes"][ref.scene]["phrases"][ref.phrase]["sequences"][ref.sequence]
    assert diff(song_seq(loaded), song_seq(saved)) == []
    assert diff(loaded["patns"], saved["patns"]) == []
    rig.runner.run_seconds(0.2)
    rig.rec.clear()
    play(rig, lib, ref, 20.0)
    lib.setPlayState(*s, STOPPED)
    rig.runner.run_seconds(0.2)
    # note ons and CCs (a note off left from before reset() comes at the next start)
    after = [d for _, d in rig.rec.midi["out"] if d[0] & 0xf0 in (0x90, 0xb0)]
    # the same events, as far as both runs got: the second start may wait for a bar line of the still rolling
    # transport (fewer in 20 s), and the cycles between the end of the freewheel run and setPlayState(STOPPED) run
    # in real time, a varying number of them (either run can have a few more events at its end)
    n = min(len(after), len(before))
    assert n > 0.9 * len(before)
    assert after[:n] == before[:n]

