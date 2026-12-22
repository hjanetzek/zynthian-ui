"""Lane recording (clip lanes B5, zynlibs/zynseq/lanerecord.h / lanerecord.py) through the router's step ring: the REAL
libzyncore.so and libzynseq.so on the dummy jackd (freewheel), the worker's LaneRecorder fed from the capture ring.

- poly pressure per key into its own note's lane;
- MPE: two devices on the same member channels kept apart; the same pitch on two member channels, two notes with
  their own curves; a master-channel bend reaches every sounding note of its device; the kind lanes created;
- punch-in (an armed CC to the newest held note, or to all), an external value (the worker's value ring), learn;
- overdub: a sounding note's lane replaced from the first movement on, one undo step per pass;
- the curve accuracy after thinning (a CC sweep and a 14-bit bend sweep).

Timing as test_record_ring: 120 BPM, 48 kHz, 4 steps per beat: a step is 6000 frames, the pattern 96000."""

import ctypes
import json
import math

import pytest

from tests.jacktest import MidiSource
from tests.native.zynseq.test_record_ring import (LOOP, PATTERN, STEP, declare, recorded,  # noqa: F401 (rr)
                                                  rr, start_with_reference, CHAN)
from tests.native.zynseq.conftest import REPEAT_ENDLESS, STARTING, STOPPED
from tests.native.zynseq.test_record_ring import SEQ0, note_ons
from zynlibs.zynseq import lanerecord, notelanes
from zynlibs.zynseq.lanerecord import LaneCapture, LaneRecorder, LibOps

pytestmark = [pytest.mark.native, pytest.mark.jack]

VMAX = 65535


def lane_defs(seq, **lanes):
    """Arm lanes: lane index -> source dict (or a full definition with "source")"""
    defs = notelanes.get_defs(seq, PATTERN)
    for i, src in lanes.items():
        defs["lanes"][int(i[1:])]["source"] = src
    assert notelanes.set_defs(seq, PATTERN, defs)
    return defs


@pytest.fixture
def lr(rr, router):
    lib, seq, rec = rr
    notelanes.declare(seq)
    lanerecord.declare(seq)
    seq.getPatternIndex.restype = ctypes.c_uint32
    notelanes.set_defs(seq, PATTERN, {})
    seq.setLaneCaptureReader(True)
    recorder = LaneRecorder(LibOps(seq))
    try:
        yield lib, seq, rec, recorder
    finally:
        seq.setLaneCaptureReader(False)
        seq.setLaneOverdub(False)
        seq.setLaneLearn(-1)
        notelanes.set_defs(seq, PATTERN, {})
        lib.zmip_set_mpe_zones(0, 0, 0)
        lib.zmip_set_mpe_zones(1, 0, 0)
        lib.zmip_set_flag_active_chain(0, 1)
        lib.zmip_set_flag_active_chain(1, 1)


def drain(seq, recorder):
    buf = (LaneCapture * 512)()
    while True:
        n = seq.readLaneCapture(ctypes.addressof(buf), 512)
        recorder.feed(buf[:n])
        if n < 512:
            return


def run_until(router, seq, recorder, frame):
    """Run in chunks (the capture ring holds 4096 records), draining it as the worker would"""
    while router.runner.frame_time < frame:
        router.runner.run(min(8192, frame - router.runner.frame_time + 256))
        drain(seq, recorder)


def next_lap(router, f0):
    return f0 + LOOP * (1 + (router.runner.frame_time + 4096 - f0) // LOOP)


def note_set(seq, step, note):
    return notelanes.get_set(seq, seq.getPatternNoteLanesId(PATTERN, step, note))


def curve_at(lanes, lane, steps, duration=4.0):
    return notelanes.note_lane_value(lanes["lanes"][lane], steps, duration)


def ramp(on, length, v0, v1, status, key=None, every=500):
    """7-bit values from v0 to v1 over length frames from on: [(frame, bytes)], the expected value function"""
    out = []
    n = length // every
    for i in range(n + 1):
        v = round(v0 + (v1 - v0) * i / n)
        data = [status, key, v] if key is not None else ([status, v] if status & 0xF0 == 0xD0 else [status, 1, v])
        out.append((on + i * every, bytes(data)))
    return out


def step_of(seq, note):
    got = recorded(seq, note)
    return [round(start / 480) for start, _, _ in got]


def test_poly_pressure_goes_to_each_keys_own_note(lr, router):
    lib, seq, rec, recorder = lr
    lane_defs(seq, l0={"type": "poly"})
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    a_on, b_on = lap + 2 * STEP + 200, lap + 3 * STEP + 200
    ev = [(a_on, bytes([0x90 | CHAN, 60, 90])), (a_on + 4 * STEP, bytes([0x80 | CHAN, 60, 0])),
          (b_on, bytes([0x90 | CHAN, 64, 90])), (b_on + 4 * STEP, bytes([0x80 | CHAN, 64, 0]))]
    ev += ramp(a_on + 10, 3 * STEP, 0, 127, 0xA0 | CHAN, 60)
    ev += ramp(b_on + 10, 3 * STEP, 127, 20, 0xA0 | CHAN, 64)
    ev += [(a_on + 7 * STEP // 2, bytes([0xD0 | CHAN, 99]))]   # channel pressure: not armed, nothing
    router.src.schedule(sorted(ev))
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()
    a, b = note_set(seq, 2, 60), note_set(seq, 3, 64)
    assert a and b
    for s in (0.5, 1.0, 1.5, 2.5):
        assert abs(curve_at(a, 0, s) - min(1.0, s / 3)) < 2.0 / 127, s
        assert abs(curve_at(b, 0, s) - (127 - 107 * min(1.0, s / 3)) / 127) < 2.0 / 127, s
    assert not a["lanes"][1]["points"] and not b["lanes"][1]["points"]


START = 48000 * 20 // 1000   # LANE_START_MS (lanerecord.h) in frames at 48 kHz


def record_pass(router, seq, recorder, rec, events):
    """Events at frames relative to a lap's step 2 (+200): recorded over one pass, the pass ended"""
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    base = lap + 2 * STEP + 200
    router.src.schedule(sorted((base + f, d) for f, d in events))
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()


def test_a_poly_lanes_start_value_is_the_first_pressure_within_the_start_window(lr, router):
    """A keyboard's first pressure comes some ms after the note-on (here 300 frames: the next 256-frame cycle, 24
    ticks): within LANE_START_MS it is the curve's start value, no 0 before it (lanerecord.h LANE_START_MS). Later
    (twice the window) the 0 stays at the start; no pressure at all, no curve"""
    lib, seq, rec, recorder = lr
    lane_defs(seq, l0={"type": "poly"})
    late = 2 * START    # 0.32 steps: past HOLD_GAP, the 0 held until then
    ev = [(0, bytes([0x90 | CHAN, 60, 90])), (4 * STEP, bytes([0x80 | CHAN, 60, 0])),
          (0, bytes([0x90 | CHAN, 64, 90])), (4 * STEP, bytes([0x80 | CHAN, 64, 0])),
          (0, bytes([0x90 | CHAN, 67, 90])), (4 * STEP, bytes([0x80 | CHAN, 67, 0]))]
    ev += ramp(300, 2 * STEP, 100, 40, 0xA0 | CHAN, 60)
    ev += ramp(late, 2 * STEP, 100, 40, 0xA0 | CHAN, 64)
    record_pass(router, seq, recorder, rec, ev)
    a, b, c = note_set(seq, 2, 60), note_set(seq, 2, 64), note_set(seq, 2, 67)
    assert a and b
    pa, pb = a["lanes"][0]["points"], b["lanes"][0]["points"]
    assert pa[0][:2] == [0.0, round(100 / 127 * VMAX)], pa[:3]
    assert pb[0][:2] == [0.0, 0], pb[:3]
    assert pb[1][1] == 0 and pb[2][1] == round(100 / 127 * VMAX), pb[:3]
    assert abs(pb[2][0] - late / STEP) < 0.01, pb[:3]
    assert not c or not c["lanes"][0]["points"]


def test_an_mpe_notes_pressure_starts_with_its_first_value_within_the_start_window(lr, router):
    """MPE pressure: the member channel's last value (here a previous note's 90) is a stand-in like poly
    pressure's 0; the first pressure 300 frames after the note-on replaces it at the start. Bend and CC 74 (sent
    before the note-on, MPE) stay the channel's state"""
    lib, seq, rec, recorder = lr
    mpe_setup(lib, router)
    ev = [(f - 5000, d) for f, d in mpe_reset(0)] + [(-3000, bytes([0xD1, 90])), (-20, bytes([0xB1, 74, 100])),
                                                    (0, bytes([0x91, 60, 90])), (4 * STEP, bytes([0x81, 60, 0]))]
    ev += ramp(300, 2 * STEP, 30, 110, 0xD1)
    record_pass(router, seq, recorder, rec, ev)
    defs = notelanes.get_defs(seq, PATTERN)
    lanes = {d["name"]: i for i, d in enumerate(defs["lanes"])}
    a = note_set(seq, 2, 60)
    assert a
    pp = a["lanes"][lanes["Pressure"]]["points"]
    assert pp[0][:2] == [0.0, round(30 / 127 * VMAX)], pp[:3]
    pt = a["lanes"][lanes["Timbre"]]["points"]
    assert pt and pt[0][:2] == [0.0, round(100 / 127 * VMAX)], pt[:3]


def mpe_reset(frame):
    """Every channel at rest (bend centre, no pressure, CC74 64) before the notes: the callback keeps an MPE
    device's channel state across tests"""
    return [(frame + c, bytes(m)) for c in range(16) for m in ([0xE0 | c, 0, 64], [0xD0 | c, 0], [0xB0 | c, 74, 64])]


def mpe_setup(lib, router, zmips=(0,)):
    for z in zmips:
        lib.zmip_set_flag_active_chain(z, 0)
        assert lib.zmip_set_mpe_zones(z, 15, 0) == 1
        lib.zmop_set_route_from(lib.zmop_get_step_index(), z, 1)


def test_mpe_same_pitch_on_two_member_channels_two_notes(lr, router):
    lib, seq, rec, recorder = lr
    mpe_setup(lib, router)
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    on1, on2 = lap + 2 * STEP + 200, lap + 4 * STEP + 200
    ev = mpe_reset(on1 - 3000) + [(on1 - 20, bytes([0xE1, 0, 64])), (on1, bytes([0x91, 60, 90])), (on1 + 6 * STEP, bytes([0x81, 60, 0])),
          (on2 - 20, bytes([0xE2, 0, 64])), (on2, bytes([0x92, 60, 80])), (on2 + 4 * STEP, bytes([0x82, 60, 0]))]
    # ch 2 bends up a quarter (8192 -> 12288), ch 3 down (8192 -> 4096), 14 bit, every 300 frames
    for i in range(41):
        up, down = 8192 + 4096 * i // 40, 8192 - 4096 * i // 40
        ev.append((on1 + 100 + i * 300, bytes([0xE1, up & 0x7F, up >> 7])))
        ev.append((on2 + 100 + i * 300, bytes([0xE2, down & 0x7F, down >> 7])))
    router.src.schedule(sorted(ev))
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()
    assert sorted(step_of(seq, 60)) == [0, 2, 4] or sorted(step_of(seq, 60)) == [2, 4]
    defs = notelanes.get_defs(seq, PATTERN)
    pitch = [i for i, d in enumerate(defs["lanes"]) if d["name"] == "Pitch"]
    assert len(pitch) == 1 and defs["lanes"][pitch[0]]["bipolar"] and defs["lanes"][pitch[0]]["rest"] == 32768
    lane = pitch[0]
    a, b = note_set(seq, 2, 60), note_set(seq, 4, 60)
    assert a and b
    assert abs(curve_at(a, lane, 0.0) - 0.5) < 1e-3 and abs(curve_at(b, lane, 0.0) - 0.5) < 1e-3
    assert abs(curve_at(a, lane, 3.0) - 0.75) < 2e-3      # 12288 of 16383 -> 0.75
    assert abs(curve_at(b, lane, 3.0) - 0.25) < 2e-3


def test_two_mpe_devices_on_the_same_member_channels_stay_apart(lr, router):
    lib, seq, rec, recorder = lr
    mpe_setup(lib, router, (0, 1))
    src2 = MidiSource(router.server, "zyntest_midi_src2")
    src2.activate()
    src2.client.connect(src2.port, "ZynMidiRouter:dev1_in")
    try:
        f0 = start_with_reference(router, seq, rec)
        lap = next_lap(router, f0)
        on = lap + 2 * STEP + 200
        # both on member channel 2, notes 62 and 65, pressure up on device 0, down on device 1
        router.src.schedule(sorted(mpe_reset(on - 3000) + [(on, bytes([0x91, 62, 90])), (on + 5 * STEP, bytes([0x81, 62, 0]))]
                                   + ramp(on + 50, 4 * STEP, 0, 120, 0xD1)))
        src2.schedule(sorted(mpe_reset(on - 3000) + [(on + 7, bytes([0x91, 65, 90])), (on + 5 * STEP, bytes([0x81, 65, 0]))]
                             + ramp(on + 60, 4 * STEP, 120, 0, 0xD1)))
        run_until(router, seq, recorder, lap + LOOP)
        seq.enableMidiRecord(False)
        run_until(router, seq, recorder, router.runner.frame_time + 2048)
        recorder.end_pass()
    finally:
        src2.close()
    defs = notelanes.get_defs(seq, PATTERN)
    lane = [i for i, d in enumerate(defs["lanes"]) if d["name"] == "Pressure"][0]
    a, b = note_set(seq, 2, 62), note_set(seq, 2, 65)
    assert a and b
    assert curve_at(a, lane, 3.9) > 0.9 and curve_at(b, lane, 3.9) < 0.1
    assert abs(curve_at(a, lane, 2.0) - 60 / 127) < 3.0 / 127 and abs(curve_at(b, lane, 2.0) - 60 / 127) < 3.0 / 127


def test_a_master_channel_bend_reaches_every_sounding_note(lr, router):
    lib, seq, rec, recorder = lr
    mpe_setup(lib, router)
    seq.setLaneBendRanges(48, 2)
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    on = lap + 2 * STEP + 200
    ev = mpe_reset(on - 3000) + [(on, bytes([0x91, 60, 90])), (on + 1, bytes([0x92, 64, 90])), (on + 2, bytes([0x93, 67, 90]))]
    ev += [(on + 5 * STEP, bytes([0x80 | c, n, 0])) for c, n in ((1, 60), (2, 64), (3, 67))]
    # master channel (1) to full up: 2 of 48 semitones -> +8191 * 2/48 on each note's 14 bit pitch
    ev += [(on + STEP + i * 200, bytes([0xE0, (8192 + 8191 * i // 20) & 0x7F, (8192 + 8191 * i // 20) >> 7]))
           for i in range(21)]
    router.src.schedule(sorted(ev))
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()
    defs = notelanes.get_defs(seq, PATTERN)
    lane = [i for i, d in enumerate(defs["lanes"]) if d["name"] == "Pitch"][0]
    want = (32768 + (8191 * 2 // 48) * 32767 / 8191) / VMAX
    for n in (60, 64, 67):
        s = note_set(seq, 2, n)
        assert s, n
        assert abs(curve_at(s, lane, 0.5) - 0.5) < 1e-3
        assert abs(curve_at(s, lane, 4.0) - want) < 1e-3, n


def punch(lr, router, mode):
    lib, seq, rec, recorder = lr
    defs = lane_defs(seq, l1={"type": "cc", "cc": 1})
    defs["recordMode"] = mode
    notelanes.set_defs(seq, PATTERN, defs)
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    a_on, b_on = lap + 2 * STEP + 200, lap + 4 * STEP + 200
    ev = [(a_on - 100, bytes([0xB0 | CHAN, 1, 10])),
          (a_on, bytes([0x90 | CHAN, 60, 90])), (a_on + 8 * STEP, bytes([0x80 | CHAN, 60, 0])),
          (b_on, bytes([0x90 | CHAN, 64, 90])), (b_on + 4 * STEP, bytes([0x80 | CHAN, 64, 0]))]
    ev += ramp(b_on + 100, 3 * STEP, 10, 110, 0xB0 | CHAN)
    router.src.schedule(sorted(ev))
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()
    return seq


def test_punch_in_goes_to_the_newest_held_note(lr, router):
    seq = punch(lr, router, "newest")
    a, b = note_set(seq, 2, 60), note_set(seq, 4, 64)
    assert b and abs(curve_at(b, 1, 3.1) - 110 / 127) < 2.0 / 127 and abs(curve_at(b, 1, 0.0) - 10 / 127) < 2.0 / 127
    assert a is None or not a["lanes"][1]["points"]   # held, but not the newest: no movement of its own


def test_punch_in_to_all_held_notes(lr, router):
    seq = punch(lr, router, "all")
    a, b = note_set(seq, 2, 60), note_set(seq, 4, 64)
    assert a and b
    assert abs(curve_at(a, 1, 1.0) - 10 / 127) < 2.0 / 127          # the knob's value from its start
    assert abs(curve_at(a, 1, 5.1) - 110 / 127) < 2.0 / 127         # (2 steps later than b's)
    assert abs(curve_at(b, 1, 3.1) - 110 / 127) < 2.0 / 127


def test_an_external_value_and_learn(lr, router):
    lib, seq, rec, recorder = lr
    lane_defs(seq, l2={"type": "value", "slot": lanerecord.VALUE_TOUCH})
    seq.setLaneLearn(3)
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    on = lap + 2 * STEP + 200
    router.src.schedule([(on - 500, bytes([0xB0 | CHAN, 7, 33])), (on, bytes([0x90 | CHAN, 60, 90])),
                         (on + 4 * STEP, bytes([0x80 | CHAN, 60, 0]))])
    run_until(router, seq, recorder, on + 100)
    assert seq.getLaneLearn() == -1
    assert recorder.learned[1] == 3 and recorder.learned[2]["type"] == "cc" and recorder.learned[2]["cc"] == 7
    assert notelanes.get_defs(seq, PATTERN)["lanes"][3]["source"]["cc"] == 7
    # the worker's value ring, sampled while the note is held: 0.2 then 0.8 two steps later
    for v, until in ((0.2, on + 2 * STEP), (0.8, on + 4 * STEP - 100)):
        assert seq.pushLaneValue(lanerecord.VALUE_TOUCH, int(v * VMAX))
        run_until(router, seq, recorder, until)
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()
    s = note_set(seq, 2, 60)
    assert s and abs(curve_at(s, 2, 1.5) - 0.2) < 1e-3 and abs(curve_at(s, 2, 3.5) - 0.8) < 1e-3


def test_overdub_replaces_a_sounding_notes_lane_from_the_first_movement(lr, router):
    lib, seq, rec, recorder = lr
    lane_defs(seq, l1={"type": "cc", "cc": 1})
    assert seq.addNote(4, 60, 100, 4.0, 0.0)
    old = {"lanes": [{"stretch": False, "points": []}, {"stretch": False, "points": [[0.0, 20000, 1, 0], [4.0, 20000, 1, 0]]},
                     {"stretch": False, "points": []}, {"stretch": False, "points": []}]}
    assert seq.setPatternNoteLanesId(PATTERN, 4, 60, notelanes.add_set(seq, old))
    seq.savePatternSnapshot()
    seq.setLaneOverdub(True)
    assert seq.addNote(0, 40, 100, 1.0, 0.0)
    seq.setSequenceRepeat(*SEQ0, REPEAT_ENDLESS)
    rec.clear()
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(8 * 1024)
    f0 = note_ons(rec.midi["seq"], 40)[0]
    lap = next_lap(router, f0)
    # the knob moves from step 6 (2 steps into the note) to its end
    router.src.schedule(ramp(lap + 6 * STEP + 200, 2 * STEP - 600, 40, 120, 0xB0 | CHAN))
    run_until(router, seq, recorder, lap + LOOP + STEP)
    s = note_set(seq, 4, 60)
    assert s
    assert abs(curve_at(s, 1, 1.0) - 20000 / VMAX) < 1e-3          # before the first movement: the old curve
    assert abs(curve_at(s, 1, 1.99) - 20000 / VMAX) < 2e-3
    assert abs(curve_at(s, 1, 3.9) - 120 / 127) < 2.0 / 127          # replaced from there on
    assert recorder.stats["punched"] == 1 and recorder.stats["passes"] == 1
    assert seq.undoPattern()                                        # one undo step: the old curve back
    s = note_set(seq, 4, 60)
    assert abs(curve_at(s, 1, 3.9) - 20000 / VMAX) < 1e-3
    seq.setPlayState(*SEQ0, STOPPED)


def test_the_curve_accuracy_after_thinning(lr, router):
    """A CC sine (7 bit) and a 14-bit bend sine, sent every 240 frames over a 6-step note: the thinned curve
    against the sent signal at every event's position (measured, printed). One sine period over the note"""
    lib, seq, rec, recorder = lr
    lane_defs(seq, l1={"type": "cc", "cc": 1}, l2={"type": "bend"})
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    on, length = lap + 2 * STEP + 200, 6 * STEP
    ev = [(on, bytes([0x90 | CHAN, 60, 90])), (on + length + 300, bytes([0x80 | CHAN, 60, 0]))]
    sent_cc, sent_bend = [], []
    for i in range(1, length // 240):
        f = on + i * 240
        x = (f - on) / STEP
        cc = round(63.5 + 63.5 * math.sin(2 * math.pi * x / 6))
        b = round(8191.5 + 8191.5 * math.sin(2 * math.pi * x / 6))
        ev.append((f, bytes([0xB0 | CHAN, 1, cc])))
        ev.append((f + 1, bytes([0xE0 | CHAN, b & 0x7F, b >> 7])))
        sent_cc.append((x, cc / 127))
        sent_bend.append((x, (b * 4 if b <= 8192 else 32768 + (b - 8192) * 32767 / 8191) / VMAX))
    router.src.schedule(sorted(ev))
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()
    s = note_set(seq, 2, 60)
    assert s
    tick = 1 / 480      # a sample's position is floored to its tick
    err_cc = max(abs(curve_at(s, 1, x + tick, 6.0) - v) for x, v in sent_cc[1:])
    err_bend = max(abs(curve_at(s, 2, x + tick, 6.0) - v) for x, v in sent_bend[1:])
    n_cc, n_bend = len(s["lanes"][1]["points"]), len(s["lanes"][2]["points"])
    print(f"accuracy: CC {len(sent_cc)} samples -> {n_cc} breakpoints, max error {err_cc * 127:.3f}/127 "
          f"({err_cc:.5f}); bend {len(sent_bend)} -> {n_bend}, max error {err_bend * 16383:.1f}/16383 ({err_bend:.5f})")
    # The 14-bit bend fits 64 breakpoints at 1/512; the 7-bit staircase (±1/254 around any smooth line) needs a
    # coarser tolerance to fit: within one CC step
    # plus the slope over a tick: a sample's position is its event's tick, floored (the sine's slope: pi/6 per step)
    assert err_bend <= 1.0 / 512 + (math.pi / 6) / 480 + 1e-4
    assert err_cc <= 1.0 / 127 + 1e-4
    assert n_cc < len(sent_cc) and n_bend < len(sent_bend)


def test_held_notes_are_dropped_when_recording_stops(lr, router):
    lib, seq, rec, recorder = lr
    f0 = start_with_reference(router, seq, rec)
    lap = next_lap(router, f0)
    router.src.schedule([(lap + STEP, bytes([0x90 | CHAN, 70, 90]))])
    run_until(router, seq, recorder, lap + 2 * STEP)
    assert seq.getLaneHeld() == 1
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    assert seq.getLaneHeld() == 0 and not recorder.notes
    seq.enableMidiRecord(True)
    router.src.schedule([(router.runner.frame_time + 1024, bytes([0x80 | CHAN, 70, 0]))])
    run_until(router, seq, recorder, router.runner.frame_time + 4096)
    assert recorded(seq, 70) == []      # a note-off without its note-on records nothing


def test_the_arm_state_is_saved_with_the_pattern(lr, router):
    """The lanes' sources and the record mode go into the pattern's JSON (noteLanes) and come back"""
    lib, seq, rec, recorder = lr
    defs = lane_defs(seq, l0={"type": "poly"}, l1={"type": "cc", "cc": 1, "chan": 3, "zmip": -1},
                     l3={"type": "value", "slot": 2})
    defs["recordMode"] = "all"
    notelanes.set_defs(seq, PATTERN, defs)
    state = json.loads(seq.getPatternState(PATTERN))
    assert state["noteLanes"]["recordMode"] == "all"
    assert state["noteLanes"]["lanes"][1]["source"] == {"type": "cc", "cc": 1, "chan": 3, "zmip": -1}
    notelanes.set_defs(seq, PATTERN, {})
    assert "noteLanes" not in json.loads(seq.getPatternState(PATTERN))
    seq.setPattern(PATTERN, json.dumps(state).encode())
    back = notelanes.get_defs(seq, PATTERN)
    assert back["recordMode"] == "all" and back["lanes"][0]["source"] == {"type": "poly"}
    assert back["lanes"][3]["source"] == {"type": "value", "slot": 2}


def test_recorded_curves_play_back_per_voice(lr, router, jack_server):
    """End to end through JACK: two overlapping notes recorded through the router's step ring, each with its own
    poly pressure into lane 2; the pattern plays them on into zynmod (an MPE expander, a ZM/Lanes modulator
    following it, lane 2 -> the voice's MPE CC1): two voices, each its own recorded curve"""
    from tests.jacktest import Recorder
    from tests.native.support import lib_path, missing_lib_reason
    from tests.native.zynseq.conftest import CLIENT
    from zynlibs.zynmod import zynmod
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    lib, seq, rec, recorder = lr
    zlib = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zlib)
    assert r.start("zyntest_b5_mod")
    mrec = Recorder(jack_server, "zyntest_b5_rec", midi_ports=("mpe",))
    mrec.activate()
    try:
        x = r.add_expander()
        r.set_expander_param(x, "voices", 4)
        r.set_expander_param(x, "step", 64)
        z = r.add_zm("Lanes")
        r.set_zm_param(z, "channel", CHAN + 1)
        r.set_zm_expander(z, x)
        src = r.add_zm_source(z, "lane2")
        m = zynmod.Map()
        m.vmin, m.vmax, m.vmid, m.kind = 0.0, 1.0, 0.5, zynmod.MAP_LINEAR
        tgt = r.add_mpe_target(x, zynmod.MPE_CC, 1, m, 0.0)
        assert min(x, z, src, tgt) >= 0 and r.add_binding(src, tgt, 1.0) >= 0
        assert r.commit(500) == 0
        seq.getLaneRing.restype = ctypes.c_void_p
        assert r.set_lane_ring(seq.getLaneRing()) == 0
        # zynseq's output with its note ids: the expander's input (zynseq:output -> mpe_in orders the two)
        seq.getSeqRing.restype = ctypes.c_void_p
        assert r.set_expander_ring(x, seq.getSeqRing(), zynmod.RING_INPUT) == 0
        pin, pout = r.expander_ports(x)
        mrec.client.connect(f"{CLIENT}:output", pin)
        mrec.client.connect(pout, mrec.midi_ports["mpe"])

        defs = lane_defs(seq, l1={"type": "poly"})
        defs["polyPressure"] = False
        notelanes.set_defs(seq, PATTERN, defs)
        f0 = start_with_reference(router, seq, rec)
        lap = next_lap(router, f0)
        a_on, b_on = lap + 2 * STEP + 200, lap + 3 * STEP + 200
        ev = [(a_on, bytes([0x90 | CHAN, 60, 90])), (a_on + 4 * STEP, bytes([0x80 | CHAN, 60, 0])),
              (b_on, bytes([0x90 | CHAN, 64, 90])), (b_on + 4 * STEP, bytes([0x80 | CHAN, 64, 0]))]
        # The pressure ramps start at their note-on's frame (the note-on first: sorted by bytes). A poly lane's
        # start value 0 is a stand-in that a first pressure within LANE_START_MS replaces at the start
        # (lanerecord.h); before that, a first pressure a tick after the note-on (the note-on's tick is floored,
        # its phase depends on the cycle the pattern started in) left a 0 for a tick: flaky on a loaded runner
        ev += ramp(a_on, 3 * STEP, 0, 120, 0xA0 | CHAN, 60)
        ev += ramp(b_on, 3 * STEP, 120, 0, 0xA0 | CHAN, 64)
        router.src.schedule(sorted(ev))
        run_until(router, seq, recorder, lap + LOOP)
        seq.enableMidiRecord(False)
        run_until(router, seq, recorder, lap + LOOP + 1024)
        # (right after the run: between runs the dummy server goes on in real time, the next pass's notes from
        # 0.25 s on)
        mrec.clear()
        before = r.lanes_info(z)
        recorder.end_pass()
        sa, sb = note_set(seq, 2, 60), note_set(seq, 3, 64)
        assert sa and sb
        # the recorded curves start at the ramps' first values (a failure here is the recording's, not playback's)
        assert sa["lanes"][1]["points"][0][:2] == [0.0, 0], sa["lanes"][1]["points"][:2]
        assert sb["lanes"][1]["points"][0][:2] == [0.0, round(120 / 127 * 65535)], sb["lanes"][1]["points"][:2]
        # the next pass plays them; it ends 2 steps before the pass after it, whose reference note (at its first
        # frame) the run's last cycle or the real-time cycles after it may or may not play. At least 60 and 64
        # matched: on a loaded machine an xrun can leave the pattern behind the frame time (JACK2 skips the
        # missed periods, jacktest.FreewheelRunner), then the window holds other notes of the pattern too; every
        # note-on of the window matched (no misses, none unmatched) is the contract
        run_until(router, seq, recorder, lap + 2 * LOOP - 2 * STEP)
        info = r.lanes_info(z)
        assert info["matched"] - before["matched"] >= 2, (before, info)
        assert info["misses"] == before["misses"] and info["unmatched"] == before["unmatched"], (before, info)
        out = mrec.midi["mpe"]
        ons = {d[1]: (f, d[0] & 0x0F) for f, d in out if d[0] & 0xF0 == 0x90 and d[1] in (60, 64) and d[2]}
        assert set(ons) == {60, 64} and ons[60][1] != ons[64][1]
        for n, up in ((60, True), (64, False)):
            f_on, ch = ons[n]
            ccs = [(f, d[2]) for f, d in out if d[0] == 0xB0 | ch and d[1] == 1 and f_on <= f < f_on + 3 * STEP]
            assert len(ccs) > 10, n
            for f, v in ccs:
                s = (f - f_on) / STEP
                want = (120 * min(1.0, s / 3)) if up else (120 - 120 * min(1.0, s / 3))
                assert abs(v - want) <= 3.0, (n, s, v, want)
    finally:
        r.set_lane_ring(None)
        mrec.close()
        r.stop()


# --- by note id (the note-ids design §4.4, step g4): the router's ids keep two overlapping notes of a key apart ------

def test_two_overlapping_notes_of_one_key_record_separately(lr, router):
    """A plain keyboard on one channel: a key pressed again while held is a second note (the router gives it its own
    id); the note-offs end them oldest first (FIFO). Both are recorded with their own lengths, also when both start
    on one step"""
    lib, seq, rec, recorder = lr
    on, off = bytes([0x90 | CHAN, 62, 90]), bytes([0x80 | CHAN, 62, 0])
    record_pass(router, seq, recorder, rec, [(0, on), (STEP, on), (3 * STEP, off), (5 * STEP, off),
                                             (8 * STEP, on), (8 * STEP + 300, on), (10 * STEP, off), (12 * STEP + 300, off)])
    got = sorted((int(start // 480), round(dur, 3)) for start, dur, _ in recorded(seq, 62))
    assert got == [(2, 3.0), (3, 4.0), (10, 2.0), (10, 4.0)], got
