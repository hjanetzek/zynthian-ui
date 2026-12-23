"""zyngui/zynthian_smf_song.py without libzynseq: reading MIDI files and converting them to zynseq's units.

The files are tests/data/smf/*.mid (made by make_songs.py there) and small ones built here byte by byte.
A fake libseq records the calls write_song() makes. Playback is tested on the real library in
tests/native/zynseq/test_smf_song.py.
"""

import os
import struct

import pytest

from zyngui import zynthian_smf_song as smfsong

DATA = os.path.join(os.path.dirname(__file__), "..", "data", "smf")
PPQN = smfsong.PPQN


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7f))
        n >>= 7
    return bytes(out)


def smf(tmp_path, tracks, ppq=480, fmt=1, name="t.mid"):
    """A MIDI file from tracks of [(delta, bytes)]"""
    data = b"MThd" + struct.pack(">IHHH", 6, fmt, len(tracks), ppq)
    for events in tracks:
        body = b"".join(vlq(d) + e for d, e in events) + b"\x00\xff\x2f\x00"
        data += b"MTrk" + struct.pack(">I", len(body)) + body
    path = tmp_path / name
    path.write_bytes(data)
    return str(path)


def timesig(num, den_pow):
    return bytes([0xff, 0x58, 4, num, den_pow, 24, 8])


def tempo(bpm):
    us = int(round(60000000 / bpm))
    return bytes([0xff, 0x51, 3]) + us.to_bytes(3, "big")


# --- reading ----------------------------------------------------------------------------------------------
def test_two_hands_tracks_tempo_and_time_signatures():
    song = smfsong.read_smf(os.path.join(DATA, "two_hands.mid"))
    assert song.ppq == 480
    assert [(t.name, t.channel) for t in song.tracks] == [("Right hand", 0), ("Left hand", 1)]
    assert [round(b, 2) for _, b in song.tempos] == [90.0, 120.0, 132.0, 120.0]
    assert [(n, d) for _, n, d in song.timesigs] == [(3, 4), (4, 4), (6, 8)]
    assert song.tracks[1].controls == [(0, 64, 127), (3 * 480 - 10, 64, 0)]


def test_format0_is_split_by_channel():
    song = smfsong.read_smf(os.path.join(DATA, "format0.mid"))
    assert [(t.name, t.channel, len(t.notes)) for t in song.tracks] == [("Channel 1", 0, 48), ("Channel 10", 9, 16)]
    assert song.tracks[0].program == 4


def test_running_status_note_on_velocity_0_and_overlapping_notes_of_a_key(tmp_path):
    path = smf(tmp_path, [[(0, b"\x90\x3c\x40"), (100, b"\x3c\x00"),        # running status, velocity 0 = off
                           (0, b"\x90\x3e\x50"), (50, b"\x90\x3e\x60"),     # a key again while it sounds:
                           (50, b"\x80\x3e\x00")]])                          # two notes, the off ends the oldest
    t = smfsong.read_smf(path).tracks[0]
    assert [(n.tick, n.length, n.note, n.velocity) for n in t.notes] == [(0, 100, 60, 64), (100, 100, 62, 80),
                                                                         (150, 50, 62, 96)], \
        "both kept (the second ends with the track)"


def test_not_a_midi_file(tmp_path):
    p = tmp_path / "x.mid"
    p.write_bytes(b"RIFF....")
    with pytest.raises(smfsong.SmfError):
        smfsong.read_smf(str(p))


def test_no_notes(tmp_path):
    with pytest.raises(smfsong.SmfError):
        smfsong.plan_song(smfsong.read_smf(smf(tmp_path, [[(0, tempo(100))]])))


# --- converting -------------------------------------------------------------------------------------------
def test_plan_of_two_hands():
    plan = smfsong.plan_song(smfsong.read_smf(os.path.join(DATA, "two_hands.mid")))
    assert plan.steps_per_beat == 24
    assert plan.beats == 8 * 3 + 71 * 4 + 13 * 3
    assert plan.bars == [(1, 0, 3), (9, 24 * PPQN, 4), (80, (24 + 71 * 4) * PPQN, 3)]
    assert plan.timesigs == [(1, 3), (9, 4), (80, 3)]
    assert plan.tempos == [(1, 0, 90.0), (9, 0, 120.0), (40, 2 * PPQN, 132.0), (60, 0, 120.0)]
    assert plan.info == []
    right = plan.tracks[0]
    # a quintuplet note (96 ticks = 384 clocks after the bar of 3/4 at bar 3) is off the step grid: offset
    step, note, vel, dur, off = [n for n in right.notes if n[1] == 73][0]
    clock = step * 80 + off * 80 - 0.5
    assert clock == pytest.approx(2 * 3 * PPQN + 384)


def test_defaults_without_tempo_and_time_signature(tmp_path):
    path = smf(tmp_path, [[(0, b"\x90\x3c\x40"), (480, b"\x80\x3c\x00")]])
    plan = smfsong.plan_song(smfsong.read_smf(path))
    assert plan.tempos == [(1, 0, 120.0)]
    assert plan.timesigs == [(1, 4)]
    assert plan.beats == 4                                            # one whole bar


def test_odd_eighths_are_rounded_and_reported(tmp_path):
    """zynseq's bars are whole beats: 7/8 plays as 4/4 (3.5 rounded), noted in the plan's info"""
    path = smf(tmp_path, [[(0, timesig(7, 3)), (0, b"\x90\x3c\x40"), (480, b"\x80\x3c\x00")]])
    plan = smfsong.plan_song(smfsong.read_smf(path))
    assert plan.timesigs == [(1, 4)]
    assert any("7/8" in line for line in plan.info)


def test_time_signature_inside_a_bar_moves_to_the_next_bar(tmp_path):
    # 4/4, then 3/4 at beat 6 (in bar 2): zynseq starts 3/4 with bar 3
    path = smf(tmp_path, [[(0, timesig(4, 2)), (6 * 480, timesig(3, 2)), (0, b"\x90\x3c\x40"),
                           (480, b"\x80\x3c\x00")]])
    plan = smfsong.plan_song(smfsong.read_smf(path))
    assert plan.timesigs == [(1, 4), (3, 3)]
    assert plan.bars == [(1, 0, 4), (3, 8 * PPQN, 3)]
    assert any("next bar" in line for line in plan.info)


def test_same_pitch_in_one_step_is_merged_and_overlaps_are_clipped(tmp_path):
    # 24 steps per beat = 20 ticks per step at 480 PPQ: notes at 0 and 10 share step 0; the note at 100
    # (step 5) lasts to 200, past the next C at 150: it is shortened to end there
    path = smf(tmp_path, [[(0, b"\x90\x3c\x40"), (5, b"\x80\x3c\x00"), (5, b"\x90\x3c\x40"), (5, b"\x80\x3c\x00"),
                           (85, b"\x90\x3c\x40"), (50, b"\x90\x3c\x41"), (100, b"\x80\x3c\x00")]])
    plan = smfsong.plan_song(smfsong.read_smf(path))
    notes = plan.tracks[0].notes
    assert [n[0] for n in notes] == [0, 5, 7]
    step, _, _, dur, off = notes[1]
    assert step + dur <= 7                                            # Pattern::addEvent would drop it
    assert (step + off) * 80 + dur * 80 <= 150 * 4 + 1                # ends where the next C starts
    assert any("merged" in line for line in plan.info) and any("shortened" in line for line in plan.info)


def test_long_song_gets_coarser_steps():
    plan = smfsong.SmfSong("long", 480, [smfsong.SmfTrack("t", 0, [smfsong.SmfNote(0, 480, 60, 100)])],
                           [], [], 20000 * 480)
    p = smfsong.plan_song(plan)
    assert p.beats * p.steps_per_beat <= smfsong.MAX_STEPS_PATTERN
    assert p.steps_per_beat == 12


def test_bar_grid():
    bars = [(1, 0, 3), (9, 24 * PPQN, 4)]
    assert smfsong.bar_grid(bars, 0) == (1, 0)
    assert smfsong.bar_grid(bars, 3 * PPQN + 5) == (2, 5)
    assert smfsong.bar_grid(bars, 24 * PPQN) == (9, 0)
    assert smfsong.bar_grid(bars, 29 * PPQN) == (10, PPQN)


# --- writing ----------------------------------------------------------------------------------------------
class FakeLibseq:
    def __init__(self):
        self.calls = []
        self.scenes = 1
        self.pattern = 5
        self.next_pattern = 100

    def __getattr__(self, name):
        def call(*args):
            self.calls.append((name,) + args)
        return call

    def getNumScenes(self):
        return self.scenes

    def getPatternIndex(self):
        return self.pattern

    def createPattern(self):
        self.next_pattern += 1
        return self.next_pattern


def test_write_song_makes_a_new_scene_and_restores_the_selected_pattern():
    lib = FakeLibseq()
    ref, plan = smfsong.import_smf(lib, os.path.join(DATA, "two_hands.mid"))
    assert (ref.scene, ref.phrase, ref.sequence) == (1, 0, 0)
    names = [c[0] for c in lib.calls]
    assert names[:2] == ["insertPhrase", "clearSequence"]
    assert lib.calls[0] == ("insertPhrase", 1, 0)
    assert ("addTrackToSequence", 1, 0, 0, 0) in lib.calls
    assert [c for c in lib.calls if c[0] == "setChannel"] == [("setChannel", 1, 0, 0, 0, 0),
                                                            ("setChannel", 1, 0, 0, 1, 1)]
    assert [c for c in lib.calls if c[0] == "addPattern"] == [("addPattern", 1, 0, 0, 0, 0, 101, True),
                                                            ("addPattern", 1, 0, 0, 1, 0, 102, True)]
    assert lib.calls[[i for i, n in enumerate(names) if n == "selectPattern"][-1]] == ("selectPattern", 5)
    assert ("setSequenceRepeat", 1, 0, 0, 1) in lib.calls
    assert ("setSequenceGroup", 1, 0, 0, smfsong.SONG_GROUP) in lib.calls
    assert ("addTempoEvent", 1, 0, 0, 132.0, 40, 2 * PPQN) in lib.calls
    assert ("addTimeSigEvent", 1, 0, 0, 80, 3) in lib.calls
    assert names.count("addNoteKeep") == sum(len(t.notes) for t in plan.tracks), "overlapping notes of a key kept"


def test_song_info_keeps_what_libzynseq_doesnt():
    plan = smfsong.plan_song(smfsong.read_smf(os.path.join(DATA, "two_hands.mid")))
    info = smfsong.song_info(plan, "/x/two_hands.mid")
    assert info == {"title": "two_hands", "file": "/x/two_hands.mid",
                    "tracks": [{"name": "Right hand", "channel": 0}, {"name": "Left hand", "channel": 1}]}
