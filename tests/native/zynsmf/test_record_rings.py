"""zynsmf's recording from the router's output rings (zyncore zmop_get_out_ring(): what goes to each chain's MIDI
output, frame-stamped, with its source input), with the per-input recording offset (docs/architecture.md
"Recording offset"), on the REAL libzyncore.so and libzynsmf.so in one process, the dummy jackd (freewheel).

- time 0 is the recording's start (the first cycle after startRecording), not the first event;
- two inputs with different offsets recorded into one file land at their corrected times; an event an offset moves
  to before the start is clamped to it;
- a loop through zynthian (router -> a client -> router, a period late): zynautoconnect's loop check gives its
  input a period (the same offsets as zynseq's), the echo lands with the original;
- the rings have a reader only while zynsmf records: no records otherwise;
- the recorder has no JACK input any more.

120 BPM, 48 kHz, 96 ticks per beat: a tick is 250 frames."""

import time
from types import SimpleNamespace

import jack
import pytest

from tests.jacktest import MidiSource, TestClient
from tests.native.stepring import RingReader, out_ring_address
from tests.native.zynsmf.conftest import Smf
from zynautoconnect import zynthian_autoconnect as zac

pytestmark = [pytest.mark.native, pytest.mark.jack]

BEAT = 24000
TICK = 250
CHAN = 2
NOTE_ON, NOTE_OFF = 0x90 | CHAN, 0x80 | CHAN


def ticks(frames):
    return frames / TICK


class Loopback(TestClient):
    """A JACK client that sends what it gets (a MIDI tool downstream of the router feeding a router input)"""

    def __init__(self, server, name="zyntest_smf_loop"):
        super().__init__(server, name)
        self.inp = self.client.midi_inports.register("in")
        self.out = self.client.midi_outports.register("out")

    def process(self, frame, nframes):
        self.out.clear_buffer()
        for offset, data in self.inp.incoming_midi_events():
            self.out.write_midi_event(offset, bytes(data))


@pytest.fixture
def rig(router, zynsmf_lib, jack_server):
    """Chain zmops 0 and 1 on MIDI channel CHAN, zmop 0 from dev0 (the rig's source) only, zmop 1 from dev1 (a source
    of its own) only, both inputs multitimbral; zynsmf records from both zmops' rings; a timebase master at 120 BPM,
    the transport rolling (zynsmf's recording tempo)"""
    lib, smf = router.lib, Smf(zynsmf_lib)
    ctl = jack.Client("zyntest_smf_tb", servername=jack_server.name, no_start_server=True)

    def timebase(state, blocksize, pos, new_pos):
        pos.valid = jack.POSITION_BBT
        pos.bar, pos.beat, pos.tick, pos.bar_start_tick = 1, 1, 0, 0.0
        pos.beats_per_bar, pos.beat_type, pos.ticks_per_beat = 4.0, 4.0, 1920.0
        pos.beats_per_minute = 120.0
    ctl.activate()
    ctl.set_timebase_callback(timebase)
    ctl.transport_start()
    dev1 = MidiSource(jack_server, "zyntest_smf_dev1")
    dev1.activate()
    dev1.client.connect(dev1.port, "ZynMidiRouter:dev1_in")
    router.listen("ch5")
    for zmip in (0, 1):
        lib.zmip_set_flag_active_chain(zmip, 0)
    for zmop in (0, 1):
        lib.zmop_set_midi_chan(zmop, CHAN)
        lib.zmop_set_route_from(zmop, 1 - zmop, 0)
        assert zynsmf_lib.setRecordRing(zmop, out_ring_address(lib, zmop)) == 0
    assert smf.attachRecorder()
    router.runner.run(1024)
    rig = SimpleNamespace(router=router, lib=lib, smflib=zynsmf_lib, smf=smf, dev1=dev1, ctl=ctl)
    try:
        yield rig
    finally:
        zynsmf_lib.stopRecording()
        for slot in range(17):
            zynsmf_lib.setRecordRing(slot, None)
        zynsmf_lib.resetRecordOffsets()
        zynsmf_lib.removeRecorder()
        zynsmf_lib.removeSmf(smf.h)
        dev1.close()
        ctl.transport_stop()
        ctl.release_timebase()
        ctl.deactivate()
        ctl.close()
        for zmip in (0, 1):
            lib.zmip_set_flag_active_chain(zmip, 1)


def record(rig, dev0=(), dev1=(), length=4 * BEAT):
    """Record: the events (frame after the recording's start, bytes) into dev0 and dev1; the recorded MIDI
    events [(time, status, v1)] and the start frame"""
    rig.smflib.startRecording()
    assert rig.smflib.isRecording()
    rig.router.runner.run(1024)                     # the callback starts the recording
    start = rig.smflib.getRecordStartFrame()
    assert start and rig.router.runner.frame_time >= start
    rig.router.src.schedule([(start + f, bytes(d)) for f, d in dev0])
    rig.dev1.schedule([(start + f, bytes(d)) for f, d in dev1])
    rig.router.runner.run_until(start + length)
    assert rig.router.src.late == 0 and rig.dev1.late == 0
    rig.smflib.stopRecording()
    assert not rig.smflib.isRecording()
    return [(e["time"], e["status"], e["v1"]) for e in rig.smf.events() if e["type"] == 1], start


def note(frame, n, length=BEAT // 2, vel=100):
    return [(frame, [NOTE_ON, n, vel]), (frame + length, [NOTE_OFF, n, 0])]


def at(events, status, n):
    return [t for t, s, v in events if s == status and v == n]


def test_the_recorder_has_no_jack_input(rig, jack_server):
    client = jack.Client("zyntest_smf_ports", servername=jack_server.name, no_start_server=True)
    try:
        assert {p.name for p in client.get_ports("zynsmf:")} <= {"zynsmf:midi_out"}
    finally:
        client.close()


def test_time_0_is_the_recordings_start_not_the_first_event(rig):
    events, _ = record(rig, dev0=note(BEAT, 60))
    assert at(events, NOTE_ON, 60) == [pytest.approx(ticks(BEAT), abs=1)]
    assert at(events, NOTE_OFF, 60) == [pytest.approx(ticks(BEAT + BEAT // 2), abs=1)]


def test_two_inputs_with_different_offsets_land_at_their_corrected_times(rig):
    """dev1 has a 6000-frame offset (a quarter beat), dev0 none: dev1's note played a quarter beat after dev0's
    lands with it; dev0's notes don't move"""
    rig.smflib.setRecordOffset(1, 6000)
    assert rig.smflib.getRecordOffset(1) == 6000 and rig.smflib.getRecordOffset(0) == 0
    events, _ = record(rig, dev0=note(BEAT, 60) + note(2 * BEAT, 62), dev1=note(BEAT + 6000, 64))
    on60, on62, on64 = at(events, NOTE_ON, 60), at(events, NOTE_ON, 62), at(events, NOTE_ON, 64)
    assert on60 == [pytest.approx(ticks(BEAT), abs=1)] and on62 == [pytest.approx(ticks(2 * BEAT), abs=1)]
    assert on64 == on60
    # the duration stays
    assert at(events, NOTE_OFF, 64)[0] - on64[0] == pytest.approx(ticks(BEAT // 2), abs=1)
    # the file is in time order (the corrected event came after dev0's)
    times = [t for t, _, _ in events]
    assert times == sorted(times)


def test_an_event_moved_before_the_start_is_clamped_to_it(rig):
    rig.smflib.setRecordOffset(1, 48000)
    events, _ = record(rig, dev1=note(BEAT // 2, 64, length=2 * BEAT))
    assert at(events, NOTE_ON, 64) == [0]
    assert at(events, NOTE_OFF, 64) == [pytest.approx(ticks(BEAT // 2 + 2 * BEAT - 48000), abs=1)]


def test_the_offset_is_clamped_and_reset(rig):
    rig.smflib.setRecordOffset(3, 10 ** 7)
    assert rig.smflib.getRecordOffset(3) == 192000
    rig.smflib.resetRecordOffsets()
    assert rig.smflib.getRecordOffset(3) == 0


def test_the_rings_have_a_reader_only_while_recording(rig):
    lib = rig.lib
    rings = [RingReader(out_ring_address(lib, z)) for z in (0, 1)]
    assert [(r.hdr.claimed, r.hdr.live) for r in rings] == [(0, 0), (0, 0)]
    pushed = [r.hdr.pushed for r in rings]
    read = rig.smflib.getRecordRingRead()
    assert rig.router.send([NOTE_ON, 60, 100], [NOTE_OFF, 60, 0]) == {}
    assert [r.hdr.pushed for r in rings] == pushed and rig.smflib.getRecordRingRead() == read
    events, _ = record(rig, dev0=note(BEAT, 60))
    assert at(events, NOTE_ON, 60)
    assert rings[0].hdr.pushed == pushed[0] + 2 and rings[1].hdr.pushed == pushed[1]
    assert [(r.hdr.claimed, r.hdr.live) for r in rings] == [(0, 0), (0, 0)]
    # nothing more is recorded once stopped
    n = len(rig.smf.events())
    rig.router.send([NOTE_ON, 61, 100])
    assert len(rig.smf.events()) == n


def test_another_reader_of_a_ring_gets_the_same_events_with_its_own_cursor(rig):
    """zynring v2: a second reader (here the test's) claims its own cursor on zmop 0's ring; zynsmf records from
    its cursor and gives it back at the stop; the other reader keeps its cursor and got every event, with the
    source, the zmop and the source channel and key"""
    other = RingReader(out_ring_address(rig.lib, 0))
    other.attach()
    # the test's reader drains only after the recording (2 s): the watchdog would evict it after 1 s
    stall_cycles, other.hdr.stall_cycles = other.hdr.stall_cycles, 0
    try:
        assert other.cursor == 0
        events, start = record(rig, dev0=note(BEAT, 60))
        assert at(events, NOTE_ON, 60) == [pytest.approx(ticks(BEAT), abs=1)]
        # zynsmf's cursor is given back, the test's stays
        assert (other.hdr.claimed, other.hdr.live) == (1, 1)
        got = [r for r in other.drain_records() if r.data[0] & 0xF0 in (0x80, 0x90)]
        assert [(r.frame - start, r.zmip, r.zmop, r.src_chan, r.src_key, r.data) for r in got] == [
            (BEAT, 0, 0, CHAN, 60, bytes([NOTE_ON, 60, 100])),
            (BEAT + BEAT // 2, 0, 0, CHAN, 60, bytes([NOTE_OFF, 60, 0]))]
    finally:
        other.hdr.stall_cycles = stall_cycles
        other.detach()


def test_notes_held_at_the_stop_get_a_note_off_and_released_notes_none(rig):
    events, start = record(rig, dev0=note(BEAT, 60) + [(2 * BEAT, [NOTE_ON, 67, 90])], length=3 * BEAT)
    assert len(at(events, NOTE_OFF, 60)) == 1
    off67 = at(events, NOTE_OFF, 67)
    assert len(off67) == 1 and off67[0] >= ticks(3 * BEAT) - 1


def test_a_loop_through_zynthian_is_compensated_by_the_auto_offset(rig, jack_server, monkeypatch):
    """ch0_out -> a client -> dev1_in: a cycle in the JACK graph, the echo a period late. Chain zmop 1 (from dev1)
    transposes by a semitone, so the echo of 60 is 61. Without an offset 61 comes a period (> a tick) later;
    zynautoconnect's loop check gives dev1 a period, set in zynsmf as in zynseq: 61 lands with 60"""
    lib, smflib = rig.lib, rig.smflib
    lib.zmop_set_note_range_transpose(1, 0, 127, 0, 1)
    loop = Loopback(jack_server)
    loop.activate()
    try:
        loop.client.connect("ZynMidiRouter:ch0_out", loop.inp)
        loop.client.connect(loop.out, "ZynMidiRouter:dev1_in")
        # the router learns of the ch0_out connection by a JACK notification (not reliably delivered in freewheel)
        time.sleep(0.5)
        rig.router.runner.run(2048)
        period = jack_server.period
        events, _ = record(rig, dev0=note(BEAT, 60))
        on60, on61 = at(events, NOTE_ON, 60), at(events, NOTE_ON, 61)
        assert len(on60) == 1 and len(on61) == 1
        assert on61[0] - on60[0] == pytest.approx(ticks(period), abs=1) and on61[0] > on60[0]
        # the offsets from zynautoconnect (its loop check on this graph), to zynseq and zynsmf alike
        given = {}
        devices_in = [None] * 64
        devices_in[1] = object()
        for name, value in (("jclient", loop.client), ("devices_in", devices_in), ("max_num_devs", 4),
                            ("hw_midi_dst_ports", []), ("record_offset_uids", {}), ("record_offset_loops", {}),
                            ("record_offset_applied", {}),
                            ("state_manager", SimpleNamespace(zynseq=SimpleNamespace(
                                set_record_offset=lambda zmip, frames: given.__setitem__(zmip, frames))))):
            monkeypatch.setattr(zac, name, value)
        monkeypatch.setattr(zac.zynsmf, "set_record_offset", lambda zmip, frames: smflib.setRecordOffset(zmip, frames))
        zac.update_record_offset_loops()
        assert zac.record_offset_loops == {1: 1}
        assert smflib.getRecordOffset(1) == period == given[1] and smflib.getRecordOffset(0) == 0
        rig.smf.unload()
        events, _ = record(rig, dev0=note(BEAT, 60))
        on60, on61 = at(events, NOTE_ON, 60), at(events, NOTE_ON, 61)
        assert len(on60) == 1 and on61 == on60
        assert at(events, NOTE_OFF, 61) == at(events, NOTE_OFF, 60)
    finally:
        loop.close()
        lib.zmop_reset_note_range_transpose(1)
