"""Generates the test MIDI files of this directory (run: uv run --with mido python make_songs.py).

two_hands.mid (format 1, ~3 minutes): a conductor track, "Right hand" on channel 1 (melody, runs,
repeated notes, quintuplets off the step grid, chords) and "Left hand" on channel 2 (bass and
chords); 3/4 at 90 BPM for 8 bars, then 4/4 at 120 BPM, a tempo change in the middle of a bar
(132 BPM at bar 40, beat 3), back to 120 at bar 60, 6/8 from bar 80 to the end (bar 92).

format0.mid (format 0, 8 bars): one track with two channels (1: melody, 10: drums), 6/8 at 100 BPM.

The expected note times (seconds) are computed by the tests from the files with the tempo map.
"""

import os

import mido

HERE = os.path.dirname(os.path.abspath(__file__))
PPQ = 480


def write(path, tracks, fmt=1):
    mid = mido.MidiFile(type=fmt, ticks_per_beat=PPQ)
    for events in tracks:
        tr = mido.MidiTrack()
        last = 0
        for tick, msg in sorted(events, key=lambda e: (e[0], e[1].type == "note_on")):
            tr.append(msg.copy(time=tick - last))
            last = tick
        mid.tracks.append(tr)
    mid.save(path)


def note(events, chan, start, length, pitch, vel=80):
    events.append((start, mido.Message("note_on", channel=chan, note=pitch, velocity=vel)))
    events.append((start + length, mido.Message("note_off", channel=chan, note=pitch, velocity=0)))


def two_hands():
    # bar starts in ticks
    bars = []       # (bar, start tick, beats per bar in quarters)
    tick = 0
    for bar in range(1, 93):
        bpb = 3 if bar <= 8 else (3 if bar >= 80 else 4)  # 6/8 = 3 quarters
        bars.append((bar, tick, bpb))
        tick += bpb * PPQ
    end = tick
    start = {b: t for b, t, _ in bars}
    cond = [(0, mido.MetaMessage("track_name", name="Song")),
            (0, mido.MetaMessage("time_signature", numerator=3, denominator=4)),
            (0, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(90))),
            (start[9], mido.MetaMessage("time_signature", numerator=4, denominator=4)),
            (start[9], mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(120))),
            (start[40] + 2 * PPQ, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(132))),
            (start[60], mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(120))),
            (start[80], mido.MetaMessage("time_signature", numerator=6, denominator=8)),
            (end, mido.MetaMessage("end_of_track"))]
    right = [(0, mido.MetaMessage("track_name", name="Right hand"))]
    left = [(0, mido.MetaMessage("track_name", name="Left hand"))]
    scale = [60, 62, 64, 65, 67, 69, 71, 72]
    for bar, t0, bpb in bars:
        kind = bar % 4
        if kind == 1:      # quarter notes
            for b in range(bpb):
                note(right, 0, t0 + b * PPQ, PPQ - 20, scale[(bar + b) % 8], 70 + b * 10)
        elif kind == 2:    # eighth-note run with a repeated note
            for i in range(bpb * 2):
                p = scale[(i // 2) % 8] if i % 4 != 3 else scale[((i - 1) // 2) % 8]
                note(right, 0, t0 + i * PPQ // 2, PPQ // 2, p, 90)
        elif kind == 3:    # quintuplets on the first beat (96 ticks: off the 24 steps/beat grid), then a chord
            for i in range(5):
                note(right, 0, t0 + i * PPQ // 5, PPQ // 5 - 10, 72 + i, 85)
            note(right, 0, t0 + PPQ, (bpb - 1) * PPQ - 30, 64)
            note(right, 0, t0 + PPQ, (bpb - 1) * PPQ - 30, 67)
            note(right, 0, t0 + PPQ, (bpb - 1) * PPQ - 30, 72)
        else:              # sixteenth notes, legato (note off at the next note on)
            for i in range(bpb * 4):
                note(right, 0, t0 + i * PPQ // 4, PPQ // 4, scale[i % 8] + 12, 60 + i)
        # left hand: bass on 1, chord on 2 (two notes) or a half note
        note(left, 1, t0, PPQ, 36 + bar % 12, 100)
        note(left, 1, t0 + PPQ, (bpb - 1) * PPQ - 10, 48, 70)
        note(left, 1, t0 + PPQ, (bpb - 1) * PPQ - 10, 55, 70)
    left.append((start[1], mido.Message("control_change", channel=1, control=64, value=127)))
    left.append((start[2] - 10, mido.Message("control_change", channel=1, control=64, value=0)))
    right.append((end, mido.MetaMessage("end_of_track")))
    left.append((end, mido.MetaMessage("end_of_track")))
    write(os.path.join(HERE, "two_hands.mid"), [cond, right, left])


def format0():
    ev = [(0, mido.MetaMessage("time_signature", numerator=6, denominator=8)),
          (0, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(100))),
          (0, mido.Message("program_change", channel=0, program=4))]
    for bar in range(8):
        t0 = bar * 3 * PPQ
        for i in range(6):
            note(ev, 0, t0 + i * PPQ // 2, PPQ // 2 - 40, 67 + (i % 3) * 2, 80)
        note(ev, 9, t0, 60, 36, 110)
        note(ev, 9, t0 + 3 * PPQ // 2, 60, 38, 100)
    ev.append((8 * 3 * PPQ, mido.MetaMessage("end_of_track")))
    write(os.path.join(HERE, "format0.mid"), [ev], fmt=0)


if __name__ == "__main__":
    two_hands()
    format0()
