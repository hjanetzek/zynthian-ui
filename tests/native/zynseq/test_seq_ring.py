"""zynseq -> router through the seq ring (the note-ids design §4.1, step g2): zynseq writes every event it sends to
zynseq:output into its seq ring (getSeqRing) with the note's id; the router takes ZMIP_STEP's events from that ring
only (zmip_set_step_ring), the JACK edge zynseq:output -> step_in orders the two. The REAL libzyncore.so and
libzynseq.so in one process on the dummy jackd (freewheel).

- The chain gets the notes at the frames zynseq sends them (as through the port), and the chain's output ring
  carries zynseq's ids (origin 1): a note-off has its note-on's id, two same-pitch notes on one step two ids.
- step_in's buffer isn't read while the ring is attached (Q7: no pairing of port bytes with records); detached,
  the router reads the port again.

Timing: 120 BPM, 4 steps per beat: a step is 6000 frames."""

import ctypes

import pytest

from tests.jacktest import Recorder
from tests.native.stepring import RingReader, out_ring_address
from tests.native.zynseq.conftest import CLIENT, MODE_END_END, MODE_START_IMMEDIATE, STARTING, STOPPED

pytestmark = [pytest.mark.native, pytest.mark.jack]

SEQ0 = (0, 0, 0)
PATTERN = 1401
CHAN = 2
STEP = 6000
ORIGIN_ZYNSEQ = 1


def declare(seq, lib):
    c = ctypes
    for name, res, args in (("getSeqRing", c.c_void_p, []),
                            ("getSeqRingInfo", c.c_int, [c.POINTER(c.c_uint32), c.POINTER(c.c_uint32)]),
                            ("addNoteKeep", c.c_bool, [c.c_uint32, c.c_uint8, c.c_uint8, c.c_float, c.c_float])):
        f = getattr(seq, name)
        f.restype, f.argtypes = res, args
    lib.zmip_set_step_ring.argtypes = [c.c_void_p]
    lib.zmip_set_step_ring.restype = c.c_int
    lib.zmip_get_step_ring_info.argtypes = [c.POINTER(c.c_uint32)] * 3
    lib.zmip_get_step_ring_info.restype = c.c_int


def router_ring_info(lib):
    read, stale, resumed = ctypes.c_uint32(), ctypes.c_uint32(), ctypes.c_uint32()
    attached = lib.zmip_get_step_ring_info(ctypes.byref(read), ctypes.byref(stale), ctypes.byref(resumed))
    return attached, read.value, stale.value, resumed.value


@pytest.fixture
def sr(router, seq, jack_server):
    """Chain 0 on channel CHAN (the active chain), the router reading zynseq's seq ring, a reader on ch0's output
    ring, a recorder on zynseq:output"""
    lib = router.lib
    declare(seq, lib)
    router.listen("ch0")
    lib.zmop_set_midi_chan(0, CHAN)
    lib.set_active_chain(0)
    rec = Recorder(jack_server, "zyntest_seqring_rec", midi_ports=("seq",))
    rec.activate()
    rec.client.connect(f"{CLIENT}:output", rec.midi_ports["seq"])
    rec.client.connect(f"{CLIENT}:output", "ZynMidiRouter:step_in")
    out = RingReader(out_ring_address(lib, 0))
    hdr = out.hdr
    stall = hdr.stall_cycles
    try:
        assert lib.zmip_set_step_ring(seq.getSeqRing()) == 0
        router.runner.run(1024)
        assert router_ring_info(lib)[0] == 1
        assert seq.getSeqRingInfo(None, None) == 1, "the router's cursor is live on the seq ring"
        out.attach()
        hdr.stall_cycles = 0        # (the test drains between runs: no watchdog)
        seq.selectPattern(PATTERN)
        seq.clearNotes()
        assert seq.addPattern(*SEQ0, 0, 0, PATTERN, True)
        seq.setChannel(*SEQ0, 0, CHAN)
        seq.setSequenceMode(*SEQ0, MODE_START_IMMEDIATE | MODE_END_END)
        seq.setSequenceRepeat(*SEQ0, 1)
        yield lib, seq, rec, out
    finally:
        seq.setPlayState(*SEQ0, STOPPED)
        out.detach()
        hdr.stall_cycles = stall
        lib.zmip_set_step_ring(None)
        router.runner.run(1024)
        rec.close()


def notes(records, chan=CHAN):
    """The note records: [(frame, on, key, id)]"""
    out = []
    for r in records:
        st = r.data[0]
        if st & 0x0F != chan or st & 0xF0 not in (0x80, 0x90):
            continue
        out.append((r.frame, st & 0xF0 == 0x90 and r.data[2] > 0, r.data[1], r.id))
    return out


def play(router, seq, rec, frames):
    rec.clear()
    router.rec.clear()
    seq.setPlayState(*SEQ0, STARTING)
    router.runner.run(frames)


def test_the_chain_gets_zynseqs_notes_with_their_ids(sr, router):
    lib, seq, rec, out = sr
    for step in (0, 1, 3):
        assert seq.addNote(step, 60 + step, 100, 0.5, 0.0)
    play(router, seq, rec, 16 * STEP + 4096)
    sent = [(f, d) for f, d in rec.midi["seq"] if d[0] & 0xF0 in (0x80, 0x90)]
    chain = [(f, d) for f, d in router.rec.midi["ch0"] if d[0] & 0xF0 in (0x80, 0x90)]
    assert len(sent) == 6 and chain == sent, "the same notes at the same frames as through the port"
    recs = notes(out.drain_records())
    assert [(f, k) for f, _, k, _ in recs] == [(f, d[1]) for f, d in sent]
    ids = {}
    for f, on, key, nid in recs:
        assert nid and nid >> 28 == ORIGIN_ZYNSEQ, hex(nid)
        if on:
            assert key not in ids
            ids[key] = nid
        else:
            assert ids.pop(key) == nid, "the note-off carries its note-on's id"
    attached, read, stale, resumed = router_ring_info(lib)
    assert attached == 1 and read >= 6 and stale == 0 and resumed == 0


def test_two_same_pitch_notes_on_one_step_have_two_ids(sr, router):
    lib, seq, rec, out = sr
    assert seq.addNote(0, 60, 100, 2.0, 0.0)
    assert seq.addNoteKeep(0, 60, 90, 1.0, 0.0)
    play(router, seq, rec, 16 * STEP + 4096)
    recs = notes(out.drain_records())
    ons = [(f, nid) for f, on, _, nid in recs if on]
    offs = [(f, nid) for f, on, _, nid in recs if not on]
    assert len(ons) == 2 and ons[0][0] == ons[1][0] and ons[0][1] != ons[1][1]
    # the shorter note (1 step) ends first, with its own id
    assert len(offs) == 2 and offs[0][0] < offs[1][0]
    by_vel = {nid: 0 for _, nid in ons}
    assert set(by_vel) == {nid for _, nid in offs}
    assert offs[1][0] - offs[0][0] == pytest.approx(STEP, abs=2)


def test_step_in_is_not_read_while_the_ring_is_attached(sr, router, jack_server):
    lib, seq, rec, out = sr
    from tests.jacktest import MidiSource
    src = MidiSource(jack_server, "zyntest_seqring_src")
    src.activate()
    try:
        src.client.connect(src.port, "ZynMidiRouter:step_in")

        def send():
            router.rec.clear()
            t = router.runner.frame_time + 512
            src.schedule([(t, bytes([0x90 | CHAN, 64, 100])), (t + 1, bytes([0x80 | CHAN, 64, 0]))])
            router.runner.run(2048)
            return [d[1] for _, d in router.rec.midi["ch0"] if d[0] & 0xF0 in (0x80, 0x90)]

        assert send() == [], "step_in's bytes are ignored: ZMIP_STEP comes from the ring (Q7)"
        lib.zmip_set_step_ring(None)
        router.runner.run(1024)
        assert router_ring_info(lib)[0] == 0
        assert send() == [64, 64], "detached: the port is read again"
    finally:
        src.close()


def test_a_ring_of_another_version_is_refused(sr):
    lib, seq, rec, out = sr
    buf = (ctypes.c_uint8 * 4096)()
    ctypes.memmove(buf, seq.getSeqRing(), 128)
    ctypes.c_uint32.from_buffer(buf, 4).value = 1    # the version
    assert lib.zmip_set_step_ring(ctypes.addressof(buf)) == -1
    assert router_ring_info(lib)[0] == 1, "the old ring stays"
