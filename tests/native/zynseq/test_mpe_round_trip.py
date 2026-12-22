"""The MPE round trip (docs/modulation.md "MPE devices"): a pattern played as MPE to an external device and recorded
back from it, the REAL libzyncore.so, libzynseq.so and libzynmod.so on the dummy jackd (freewheel).

    pattern A (sequence track 1, channel CA) -> zynseq:output -> ZynMidiRouter:step_in -> chain A's zmop (ch0_out)
      -> zynmod:mpe_in (a MIDI-out chain's expander: 15 voices, member bend range 48, master 2, RPN 0 sent;
         a Clip lanes modulator following it: lane 1 -> MPE pitch, lane 2 -> pressure, lane 3 -> timbre)
      -> zynmod:mpe_out (member-channel MPE) -> a JACK loopback -> ZynMidiRouter:dev1_in (marked "MPE device":
         its lower zone, MULTI) -> the step ring -> zynseq's B5 recording into pattern B (track 0, channel CB)

A and B play in one sequence (one clock): a note of A at step s is recorded into B at step s. The loopback is a loop
through zynthian (router -> expander -> router: a cycle in the JACK graph, a period late); zynautoconnect finds it in
the graph and gives its input the recording offset of a period (docs/architecture.md "Recording offset"), so no
latency allowance is left. Compared: the notes
(pitch, start within a tick, length), overlapping notes of a pitch kept apart, each lane's curve within the
recording's tolerance (thinning 1/512, the 7-bit values of pressure and timbre, the expander's update step), the
master channel's expression (a master-channel bend of the device with zynthian's MIDI master channel on the
zone's master channel: zynmidirouter.c's rule, docs/modulation.md).

Timing: 120 BPM, 48 kHz, 4 steps per beat: a step is 6000 frames, a tick 12.5 frames, the pattern 96000."""

import ctypes
import json
from types import SimpleNamespace

import pytest

from tests.jacktest import MidiSource, Recorder
from tests.native.support import lib_path, missing_lib_reason
from tests.native.stepring import out_ring_address, step_ring_address
from tests.native.zynseq.conftest import CLIENT, REPEAT_ENDLESS, STARTING, STOPPED, MODE_END_END, MODE_START_IMMEDIATE
from tests.native.zynseq.test_record_ring import declare
from zynautoconnect import zynthian_autoconnect as zac
from zynlibs.zynseq import lanerecord, notelanes
from zynlibs.zynseq.lanerecord import LaneCapture, LaneRecorder, LibOps

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
PAT_A, PAT_B = 1201, 1202
CA, CB = 2, 5           # the MIDI channels of chain A (MIDI-out, the expander) and chain B (the recording)
LOOP_ZMIP = 1           # the loopback's device input (dev1_in)
STEP = 6000
TICK = 12.5
STEP_TICKS = 480
LOOP = 16 * STEP
VMAX = 65535
BEND_MEMBER, BEND_MASTER = 48, 2

# Pattern A's lanes: 0 Pitch (bipolar, rest at the centre), 1 Pressure, 2 Timbre (rest 64), 3 unused
DEFS_A = {"polyPressure": False,
          "lanes": [{"name": "Pitch", "bipolar": True, "rest": 32768},
                    {"name": "Pressure", "bipolar": False, "rest": 0},
                    {"name": "Timbre", "bipolar": False, "rest": round(64 / 127 * VMAX)},
                    {"name": "Lane 4", "bipolar": False, "rest": 0}]}
LANE_NAMES = ("Pitch", "Pressure", "Timbre")


def pts(*p):
    """Breakpoints [steps, value 0..1, shape (0 step, 1 linear, 2 curve), curvature]"""
    return [[float(s), round(v * VMAX), shape, k] for s, v, shape, k in p]


# (step, note, velocity, duration in steps, {lane index: points}): ramps, a held bend, a curve segment, two
# overlapping notes of a pitch (67: steps 6..10 and 8..12) with their own curves, a note without curves (rest values)
NOTES = [
    (1, 60, 100, 4.0, {0: pts((0, 0.5, 1, 0), (2, 0.5 + 2 / 96, 1, 0), (4, 0.5 - 3 / 96, 1, 0)),   # +2 then -3 st
                       1: pts((0, 0.1, 1, 0), (3, 0.9, 1, 0)),
                       2: pts((0, 0.8, 1, 0), (4, 0.2, 1, 0))}),
    (2, 64, 90, 3.0, {0: pts((0, 0.5 + 0.5 / 96, 0, 0)),                                           # +0.5 st, held
                      1: pts((0, 0.0, 2, -60), (2, 1.0, 1, 0), (3, 0.6, 1, 0))}),
    (6, 67, 80, 4.0, {1: pts((0, 0.3, 0, 0)), 2: pts((0, 0.25, 0, 0))}),
    (8, 67, 70, 4.0, {1: pts((0, 0.7, 1, 0), (4, 0.95, 1, 0)), 2: pts((0, 0.75, 0, 0))}),
    (13, 72, 110, 2.0, {}),
]


def declare_all(seq):
    declare(seq)
    notelanes.declare(seq)
    lanerecord.declare(seq)
    c = ctypes
    for name, res, args in (("getPatternIndex", c.c_uint32, []), ("selectSequence", c.c_bool, [c.c_uint8] * 3),
                            ("getPatternNoteLanesId", c.c_uint32, [c.c_uint32, c.c_uint32, c.c_uint8]),
                            ("setLaneBendRanges", None, [c.c_uint8, c.c_uint8])):
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args


def auto_offsets(monkeypatch, seq, client):
    """zynautoconnect's loop check on this JACK graph (update_record_offset_loops: the edges, the period): the
    loopback's input (dev1_in, fed by the expander that the router's ch0_out feeds) gets a period; zynseq gets it
    through the state manager's zynseq (set_record_offset)"""
    seq.setRecordOffset.restype, seq.setRecordOffset.argtypes = None, [ctypes.c_uint8, ctypes.c_uint32]
    seq.getRecordOffset.restype, seq.getRecordOffset.argtypes = ctypes.c_uint32, [ctypes.c_uint8]
    seq.resetRecordOffsets.restype, seq.resetRecordOffsets.argtypes = None, []
    devices_in = [None] * 64
    devices_in[LOOP_ZMIP] = object()
    for name, value in (("jclient", client), ("devices_in", devices_in), ("max_num_devs", 4),
                        ("hw_midi_dst_ports", []), ("record_offset_uids", {}), ("record_offset_loops", {}),
                        ("record_offset_applied", {}),
                        ("state_manager", SimpleNamespace(zynseq=SimpleNamespace(
                            set_record_offset=lambda zmip, frames: seq.setRecordOffset(zmip, frames))))):
        monkeypatch.setattr(zac, name, value)
    zac.update_record_offset_loops()
    assert zac.record_offset_loops == {LOOP_ZMIP: 1}
    assert zac.get_record_offset_auto(LOOP_ZMIP) == (1, client.blocksize)
    assert zac.record_offset_label(LOOP_ZMIP) == "0 ms (auto: +1 period)"
    assert seq.getRecordOffset(LOOP_ZMIP) == client.blocksize and seq.getRecordOffset(0) == 0


@pytest.fixture
def trip(router, seq, jack_server, monkeypatch):
    """The rig: the router (chain A on zmop 0, chain B on zmop 1), zynseq reading its step ring, zynmod's expander
    with a Clip lanes modulator, the loopback into dev1_in marked as an MPE device"""
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    from zynlibs.zynmod import zynmod
    lib = router.lib
    declare_all(seq)
    router.listen("ch0", "ch1")
    lib.zmop_set_midi_chan(0, CA)
    lib.zmop_set_midi_chan(1, CB)
    lib.set_active_chain(1)
    # the loopback device: an MPE device (as autoconnect applies the option: zone, MULTI), routed to chain B only
    # (MPE input here: never to chain A, its own output); zynseq records from it only
    assert lib.zmip_set_mpe_zones(LOOP_ZMIP, 15, 0) == 1
    lib.zmip_set_flag_active_chain(LOOP_ZMIP, 0)
    zmop_step = lib.zmop_get_step_index()
    for zmip in range(32):
        lib.zmop_set_route_from(zmop_step, zmip, int(zmip == LOOP_ZMIP))
    lib.zmop_set_route_from(0, LOOP_ZMIP, 0)
    lib.zmop_set_route_from(1, LOOP_ZMIP, 1)

    zlib = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zlib)
    assert r.start("zyntest_trip_mod")
    rec = Recorder(jack_server, "zyntest_trip_rec", midi_ports=("seq", "mpe"))
    rec.activate()
    master_src = MidiSource(jack_server, "zyntest_trip_master")
    master_src.activate()
    try:
        x = r.add_expander()
        for name, value in (("voices", 15), ("step", 64), ("bend_range", BEND_MEMBER),
                            ("master_bend_range", BEND_MASTER), ("send_bend", 1)):
            r.set_expander_param(x, name, value)
        z = r.add_zm("Lanes")
        r.set_zm_param(z, "channel", CA + 1)
        r.set_zm_expander(z, x)
        srcs = [r.add_zm_source(z, f"lane{i + 1}") for i in range(3)]

        def linear(lo, hi):
            m = zynmod.Map()
            m.vmin, m.vmax, m.vmid, m.kind = lo, hi, (lo + hi) / 2, zynmod.MAP_LINEAR
            return m
        # lane 1 (bipolar -1..1) -> pitch -48..48 semitones (amount 0.5 around the centre); lanes 2, 3 -> 0..1
        tgts = [r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear(-BEND_MEMBER, BEND_MEMBER), 0.0),
                r.add_mpe_target(x, zynmod.MPE_PRESSURE, 0, linear(0.0, 1.0), 0.0),
                r.add_mpe_target(x, zynmod.MPE_CC, 74, linear(0.0, 1.0), 0.0)]
        assert min([x, z] + srcs + tgts) >= 0
        for s, t, amount in zip(srcs, tgts, (0.5, 1.0, 1.0)):
            assert r.add_binding(s, t, amount) >= 0
        assert r.commit(500) == 0
        assert r.set_lane_ring(seq.getLaneRing()) == 0
        # the note ids: zynseq's into the router (its seq ring), the router's chain A ring paired with the expander's
        # port (another source, the master's, plays into the port too)
        seq.getSeqRing.restype = ctypes.c_void_p
        lib.zmip_set_step_ring.argtypes = [ctypes.c_void_p]
        assert lib.zmip_set_step_ring(seq.getSeqRing()) == 0
        assert r.set_expander_ring(x, out_ring_address(lib, 0), zynmod.RING_PAIR) == 0
        pin, pout = r.expander_ports(x)
        # zynseq -> the router only (the step ring, no step_out edge); chain A's zmop -> the expander; the
        # expander -> the loopback (dev1_in) and a recorder
        rec.client.connect(f"{CLIENT}:output", "ZynMidiRouter:step_in")
        rec.client.connect(f"{CLIENT}:output", rec.midi_ports["seq"])
        rec.client.connect("ZynMidiRouter:ch0_out", pin)
        rec.client.connect(pout, "ZynMidiRouter:dev1_in")
        rec.client.connect(pout, rec.midi_ports["mpe"])
        rec.client.connect(master_src.port, pin)
        assert seq.setRecordRing(step_ring_address(lib)) == 0
        router.runner.run(1024)
        auto_offsets(monkeypatch, seq, rec.client)

        # the patterns: B (track 0, recorded into: the selected pattern) and A (track 1) in one sequence
        for pat in (PAT_B, PAT_A):
            seq.selectPattern(pat)
            seq.clearNotes()
        assert seq.addPattern(*SEQ0, 0, 0, PAT_B, True)
        track = seq.addTrackToSequence(*SEQ0, 0)
        assert seq.addPattern(*SEQ0, track, 0, PAT_A, True)
        seq.setChannel(*SEQ0, 0, CB)
        seq.setChannel(*SEQ0, track, CA)
        seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
        seq.setSequenceRepeat(*SEQ0, REPEAT_ENDLESS)
        assert notelanes.set_defs(seq, PAT_A, DEFS_A)
        notelanes.set_defs(seq, PAT_B, {})
        seq.selectPattern(PAT_A)
        for step, note, vel, dur, lanes in NOTES:
            assert seq.addNote(step, note, vel, dur, 0.0)
            if lanes:
                full = {"lanes": [{"points": lanes.get(i, [])} for i in range(4)]}
                id = notelanes.add_set(seq, full)
                assert id and seq.setNoteLanesId(step, note, id)
        seq.selectPattern(PAT_B)
        assert seq.selectSequence(0, 0, 0)
        seq.setLaneBendRanges(BEND_MEMBER, BEND_MASTER)
        seq.setLaneCaptureReader(True)
        recorder = LaneRecorder(LibOps(seq))
        yield lib, seq, r, z, x, rec, recorder, master_src
    finally:
        seq.enableMidiRecord(False)
        seq.setPlayState(*SEQ0, STOPPED)
        seq.setLaneCaptureReader(False)
        r.set_lane_ring(None)
        r.set_expander_ring(x, None)
        lib.zmip_set_step_ring(None)
        seq.setRecordRing(None)
        seq.resetRecordOffsets()
        router.runner.run(1024)
        for pat in (PAT_A, PAT_B):
            notelanes.set_defs(seq, pat, {})
        lib.zmip_set_mpe_zones(LOOP_ZMIP, 0, 0)
        lib.zmip_set_flag_active_chain(LOOP_ZMIP, 1)
        lib.set_midi_master_chan(-1)
        master_src.close()
        rec.close()
        r.stop()


def drain(seq, recorder):
    buf = (LaneCapture * 512)()
    while True:
        n = seq.readLaneCapture(ctypes.addressof(buf), 512)
        recorder.feed(buf[:n])
        if n < 512:
            return


def run_until(router, seq, recorder, frame):
    while router.runner.frame_time < frame:
        router.runner.run(min(8192, frame - router.runner.frame_time + 256))
        drain(seq, recorder)


def record_one_pass(router, seq, rec, recorder):
    """Play the sequence, recording on for the second pass: the frame of that pass's start"""
    rec.clear()
    seq.enableMidiRecord(False)
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(2 * STEP + 2048)
    first = [f for f, d in rec.midi["seq"] if d[0] == 0x90 | CA and d[2]]   # A's first note-on: step 1
    assert first, rec.midi["seq"]
    f0 = first[0] - STEP
    lap = f0 + LOOP * (1 + (router.runner.frame_time + 4096 - f0) // LOOP)
    run_until(router, seq, recorder, lap - 2 * STEP)
    seq.enableMidiRecord(True)
    return lap


def finish(router, seq, recorder, lap):
    run_until(router, seq, recorder, lap + LOOP)
    seq.enableMidiRecord(False)
    run_until(router, seq, recorder, router.runner.frame_time + 2048)
    recorder.end_pass()


def notes_of(seq, pattern):
    """[(position in ticks, note, duration in steps, velocity, the curve store's set id)] of a pattern's notes"""
    evs = json.loads(seq.getPatternState(pattern))["events"]
    # (the JSON's set keys are the pattern's own; the store's id by step and note)
    return sorted((e[0] * STEP_TICKS + round(e[1] * STEP_TICKS), e[4], e[2], e[6],
                   seq.getPatternNoteLanesId(pattern, e[0], e[4])) for e in evs if e[3] == 0x90)


def lane_of(defs, name):
    return next(i for i, d in enumerate(defs["lanes"]) if d["name"] == name)


def value(lanes, defs, name, steps, duration):
    """A recorded note's lane value 0..1 at steps (the lane's rest without a curve)"""
    i = lane_of(defs, name)
    v = notelanes.note_lane_value(lanes["lanes"][i], steps, duration) if lanes else None
    return defs["lanes"][i]["rest"] / VMAX if v is None else v


def a_value(note, name, steps):
    step, n, vel, dur, lanes = note
    i = LANE_NAMES.index(name)
    if i in lanes:
        return notelanes.note_lane_value({"points": lanes[i]}, steps, dur)
    return DEFS_A["lanes"][i]["rest"] / VMAX


# A recorded value's tolerance: the thinning (1/512) and the transmission (bend 14 bit over 96 semitones); for the
# 7-bit pressure and timbre one CC step (the thinned line through the staircase, as test_lane_record's accuracy
# test); the curve's own change over the expander's update step (64 frames) and a tick (a sample's position is
# floored to its tick) comes on top (slope_tol). Measured: pitch 0.0, pressure <= 0.8, timbre <= 0.25 of 127
TOL = {"Pitch": 1 / 512 + 2 / 16383, "Pressure": 1 / 127 + 1e-4, "Timbre": 1 / 127 + 1e-4}


def slope_tol(note, name, steps):
    d = 64 / STEP + 1 / STEP_TICKS
    vals = [a_value(note, name, s) for s in (max(0.0, steps - d), steps, steps + d)]
    return max(vals) - min(vals)


def find(got, step, n):
    """The recorded note of A's (step, n): it starts within a tick of step"""
    cand = [g for g in got if g[1] == n and abs(g[0] - step * STEP_TICKS) <= 1]
    assert len(cand) == 1, (step, n, [(round(g[0] / STEP_TICKS, 3), g[1], g[2]) for g in got])
    return cand[0]


def test_a_pattern_played_as_mpe_is_recorded_back(trip, router):
    lib, seq, r, z, x, rec, recorder, _ = trip
    lap = record_one_pass(router, seq, rec, recorder)
    finish(router, seq, recorder, lap)
    info = r.lanes_info(z)
    assert info["misses"] == 0 and info["unmatched"] == 0, info
    # the expander played each note on a member channel of its own (the overlapping 67s too)
    out = [(f, d) for f, d in rec.midi["mpe"] if lap <= f < lap + LOOP]
    ons = [(f, d[0] & 0x0F, d[1]) for f, d in out if d[0] & 0xF0 == 0x90 and d[2]]
    assert sorted(n for _, _, n in ons) == sorted(n for _, n, _, _, _ in NOTES), ons
    assert len({c for _, c, n in ons if n == 67}) == 2 and all(c >= 1 for _, c, _ in ons)

    got = notes_of(seq, PAT_B)
    assert seq.getRecordOffset(LOOP_ZMIP) == router.server.period      # the auto part: one period
    print("recorded:", [(round(t / STEP_TICKS, 3), n, round(d, 3), v) for t, n, d, v, _ in got])
    assert sorted(n for _, n, _, _, _ in got) == sorted(n for _, n, _, _, _ in NOTES)
    defs_b = notelanes.get_defs(seq, PAT_B)
    for name in LANE_NAMES:
        assert name in [d["name"] for d in defs_b["lanes"]], defs_b
    assert defs_b["lanes"][lane_of(defs_b, "Pitch")]["bipolar"]
    excess = {}
    for note in NOTES:
        step, n, vel, dur, lanes = note
        start, _, gdur, gvel, sid = find(got, step, n)
        assert abs(gdur - dur) <= 1 / STEP_TICKS + 1e-6, (n, gdur, dur)
        assert gvel == vel
        rec_lanes = notelanes.get_set(seq, sid)
        for name in LANE_NAMES:
            worst = 0.0
            for k in range(1, int(dur * 16)):
                s = k / 16
                want = a_value(note, name, s)
                have = value(rec_lanes, defs_b, name, s, gdur)       # (both from their note's start)
                err = abs(have - want) - slope_tol(note, name, s)
                worst = max(worst, err)
            excess[(n, step, name)] = (worst, len(rec_lanes["lanes"][lane_of(defs_b, name)]["points"]) if rec_lanes else 0)
    print("worst error beyond the curve's slope (of 127), breakpoints:",
          {k: (round(v * 127, 2), p) for k, (v, p) in excess.items()})
    for (n, step, name), (worst, _) in excess.items():
        assert worst <= TOL[name], (n, step, name, worst)


def test_the_master_channel_expression_with_zynthians_master_channel_on_it(trip, router):
    """A bend on the device's zone master channel (1) while 60 and 64 sound: each sounding note's pitch gets it at
    2 of 48 semitones. zynthian's MIDI master channel is channel 1 too: the router doesn't drop it from an MPE
    device (without the rule it would never reach the recording)"""
    lib, seq, r, z, x, rec, recorder, master_src = trip
    lib.set_midi_master_chan(0)
    # the expander reads its input as MPE (MPE controller input: channel 1 the master, passed to the device's
    # master channel); the pattern's notes on CA are member-channel notes of that input
    r.set_expander_param(x, "input", "mpe")
    lap = record_one_pass(router, seq, rec, recorder)
    ev = []
    for i in range(21):           # full up from step 2.5 to step 3.5, back to the centre at step 5
        b = 8192 + 8191 * i // 20
        ev.append((lap + int(2.5 * STEP) + i * 300, bytes([0xE0, b & 0x7F, b >> 7])))
    ev.append((lap + 5 * STEP + 100, bytes([0xE0, 0, 64])))
    master_src.schedule(ev)
    finish(router, seq, recorder, lap)
    master_out = [(f, d) for f, d in rec.midi["mpe"] if d[0] == 0xE0 and lap <= f < lap + LOOP]
    assert len(master_out) >= 21, rec.midi["mpe"][:40]
    got = notes_of(seq, PAT_B)
    defs_b = notelanes.get_defs(seq, PAT_B)
    up = (8191 * BEND_MASTER // BEND_MEMBER) * 32767 / 8191 / VMAX      # the master's full bend in the pitch lane
    for step, n in ((1, 60), (2, 64)):
        note = next(nt for nt in NOTES if nt[0] == step and nt[1] == n)
        start, _, gdur, _, sid = find(got, step, n)
        lanes = notelanes.get_set(seq, sid)
        at = 3.8 - step                                  # steps into the note: the master full up
        want = a_value(note, "Pitch", at) + up
        have = value(lanes, defs_b, "Pitch", at, gdur)
        assert abs(have - want) <= TOL["Pitch"] + slope_tol(note, "Pitch", at) + 1 / VMAX, (n, have, want)
        before = 2.4 - step                              # before the master moved
        assert abs(value(lanes, defs_b, "Pitch", before, gdur) - a_value(note, "Pitch", before)) <= \
            TOL["Pitch"] + slope_tol(note, "Pitch", before), n
    # a note that starts after the master went back: no master part
    start, _, gdur, _, sid = find(got, 6, 67)
    assert abs(value(notelanes.get_set(seq, sid), defs_b, "Pitch", 1.0, gdur) - 0.5) <= TOL["Pitch"]
