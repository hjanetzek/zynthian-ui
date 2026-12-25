"""Chain-to-chain MIDI through the router (the note-ids design Q8, "Phase 3"), on the REAL libzyncore.so (dummy
jackd, freewheel): a source chain's output comes back into the router as its chain return input
(zmip_get_chain_index), a return stage (ZynMidiReturn<stage>) applies the destination zmop's settings and writes
its output port and output ring.

- The destination's channel, transpose and note range apply to the source chain's notes.
- No added latency: a note reaches the destination's port in the cycle and at the frame the source's zmop sent it.
- Ids: a transparent source (an empty chain, a pass-through or delaying tool) keeps its notes' ids; notes a tool
  makes get new router ids (origin 2) without a parent, flagged as stand-ins; note-offs end their own notes.
- The router's own events to a staged zmop (live input) merge with the chain return's by frame.
- Two stages in a row (a chain fed by a destination of stage 1) keep the ids."""

import ctypes

import pytest

from tests.native.stepring import RingReader, out_ring_address, ZYNRING_MIDI_STANDIN

pytestmark = [pytest.mark.native, pytest.mark.jack]

NOTE_ON, NOTE_OFF = 0x90, 0x80
ORIGIN_ROUTER = 2
SRC, DST, DST2 = 1, 2, 3


def on(note, chan=0, vel=100):
    return bytes([NOTE_ON | chan, note, vel])


def off(note, chan=0):
    return bytes([NOTE_OFF | chan, note, 0])


class MidiTool:
    """A MIDI tool between a chain's zmop and its chain return: each input event becomes fn(event) (a list of
    (frame offset, bytes)), in the same cycle"""

    def __init__(self, server, name, fn):
        from tests.jacktest import TestClient

        class _Tool(TestClient):
            def __init__(self):
                super().__init__(server, name)
                self.inp = self.client.midi_inports.register("in")
                self.out = self.client.midi_outports.register("out")
                self.held = []

            def process(self, frame, nframes):
                self.out.clear_buffer()
                pending = list(self.held)
                self.held = []
                for t, data in self.inp.incoming_midi_events():
                    for dt, ev in fn(bytes(data)):
                        pending.append((t + dt, ev))
                for t, ev in sorted(pending, key=lambda x: x[0]):
                    if t < nframes:
                        self.out.write_midi_event(t, ev)
                    else:
                        self.held.append((t - nframes, ev))

        self.tool = _Tool()
        self.tool.activate()

    def close(self):
        self.tool.close()


def declare(lib):
    c = ctypes
    lib.zmop_set_transpose_octave.argtypes = [c.c_int, c.c_int8]
    lib.zmop_set_note_low.argtypes = [c.c_int, c.c_uint8]
    lib.zmop_set_note_high.argtypes = [c.c_int, c.c_uint8]
    lib.zmr_get_stage_info.argtypes = [c.c_int] + [c.POINTER(c.c_uint32)] * 5
    lib.zmip_set_chain_ring.argtypes = [c.c_int, c.c_void_p]


@pytest.fixture
def chains(router):
    """Chain zmop SRC on channel 1 fed by dev0, DST on channel 4 fed only by SRC's chain return (stage 1); a
    recorder on the destination's stage port; both output rings read"""
    from tests.jacktest import Recorder
    lib = router.lib
    declare(lib)
    router.listen("ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(SRC, 0)
    lib.zmop_set_midi_chan(DST, 3)
    lib.zmop_set_midi_chan(DST2, 5)
    for iz in (DST, DST2):
        lib.zmop_set_route_from(iz, 0, 0)
    assert lib.zmop_set_return_stage(DST, 1) == 1
    assert lib.zmop_get_return_stage(DST) == 1
    assert lib.zmop_set_route_from(DST, lib.zmip_get_chain_index(SRC), 1) == 1
    rec = Recorder(router.server, name="zyntest_return_rec", midi_ports=("dst", "dst2"))
    rec.activate()
    router._clients.append(rec)
    rec.client.connect(f"ZynMidiReturn1:ch{DST}_out", rec.midi_ports["dst"])
    readers = {iz: RingReader(out_ring_address(lib, iz)) for iz in (SRC, DST, DST2)}
    for r in readers.values():
        r.attach()
    try:
        yield lib, rec, readers
    finally:
        for r in readers.values():
            r.detach()
        for iz in (DST, DST2):
            lib.zmop_set_return_stage(iz, 0)
            lib.zmop_set_route_from(iz, lib.zmip_get_chain_index(SRC), 0)
            lib.zmop_set_route_from(iz, lib.zmip_get_chain_index(DST), 0)
            lib.zmop_set_route_from(iz, 0, 1)
            lib.zmop_reset_note_range_transpose(iz)
        lib.zmip_set_flag_active_chain(0, 1)


def connect(router, src, dst):
    router.rec.client.connect(src, dst)


def records(reader):
    return [(r.data, r.id, r.parent, r.flags, r.zmip) for r in reader.drain_records()]


def test_an_empty_source_chain_plays_the_destination_with_its_settings_and_ids(router, chains):
    lib, rec, readers = chains
    connect(router, f"ZynMidiRouter:ch{SRC}_out", f"ZynMidiReturn1:ch{SRC}_in")
    lib.zmop_set_transpose_octave(DST, 1)
    got = router.send(on(60), off(60))
    assert got["ch1"] == [on(60), off(60)]
    assert [d for _, d in rec.midi["dst"]] == [on(72, 3), off(72, 3)], "the destination's channel and transpose"
    src = records(readers[SRC])
    dst = records(readers[DST])
    assert [r[0] for r in dst] == [on(72, 3), off(72, 3)]
    assert [r[1] for r in dst] == [r[1] for r in src] and dst[0][1] >> 28 == ORIGIN_ROUTER, "the source's ids"
    assert dst[0][4] == lib.zmip_get_chain_index(SRC) and not dst[0][3] & ZYNRING_MIDI_STANDIN
    # no added latency: the destination's port has the note at the frame the source's zmop sent it
    assert [f for f, _ in rec.midi["dst"]] == [f for f, _ in router.rec.midi["ch1"]]


def test_the_destinations_note_range_applies(router, chains):
    lib, rec, readers = chains
    connect(router, f"ZynMidiRouter:ch{SRC}_out", f"ZynMidiReturn1:ch{SRC}_in")
    lib.zmop_set_note_low(DST, 62)
    router.send(on(60), on(64), off(60), off(64))
    assert [d for _, d in rec.midi["dst"]] == [on(64, 3), off(64, 3)]
    for r in readers.values():
        r.drain_records()


def test_a_tool_keeps_pass_through_ids_and_gives_its_own_notes_new_ones(router, chains):
    lib, rec, readers = chains

    def fifth(ev):
        # the note and its fifth, the fifth a little later (a chord tool)
        if ev[0] & 0xE0 == 0x80:
            return [(0, ev), (10, bytes([ev[0], ev[1] + 7, ev[2]]))]
        return [(0, ev)]

    tool = MidiTool(router.server, "zyntest_tool_fifth", fifth)
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", "zyntest_tool_fifth:in")
        connect(router, "zyntest_tool_fifth:out", f"ZynMidiReturn1:ch{SRC}_in")
        router.send(on(60), off(60))
        (_, a, *_), _ = records(readers[SRC])
        dst = records(readers[DST])
        # (the router sends the note-off a frame after the note-on, the fifth comes 10 frames later)
        assert [r[0] for r in dst] == [on(60, 3), off(60, 3), on(67, 3), off(67, 3)]
        ids = [r[1] for r in dst]
        assert ids[0] == a and ids[1] == a, "the pass-through note keeps its id"
        assert ids[2] == ids[3] and ids[2] != a and ids[2] >> 28 == ORIGIN_ROUTER, "the tool's note: a new id"
        assert dst[2][2] == 0 and dst[2][3] & ZYNRING_MIDI_STANDIN, "no parent (an LV2 tool's note), a stand-in"
        info = [ctypes.c_uint32() for _ in range(5)]
        assert lib.zmr_get_stage_info(1, *[ctypes.byref(x) for x in info]) == 1
        deferred, dropped, returned, paired, new_ids = (x.value for x in info)
        assert paired >= 1 and new_ids >= 1 and dropped == 0
    finally:
        tool.close()


def test_a_delaying_tool_keeps_the_ids(router, chains):
    lib, rec, readers = chains
    tool = MidiTool(router.server, "zyntest_tool_delay", lambda ev: [(300, ev)])
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", "zyntest_tool_delay:in")
        connect(router, "zyntest_tool_delay:out", f"ZynMidiReturn1:ch{SRC}_in")
        router.send(on(60), off(60))
        src = [r[1] for r in records(readers[SRC])]
        dst = records(readers[DST])
        assert [r[0] for r in dst] == [on(60, 3), off(60, 3)]
        assert [r[1] for r in dst] == src and not dst[0][3] & ZYNRING_MIDI_STANDIN
    finally:
        tool.close()


def test_live_input_to_a_staged_chain_merges_by_frame(router, chains):
    lib, rec, readers = chains
    connect(router, f"ZynMidiRouter:ch{SRC}_out", f"ZynMidiReturn1:ch{SRC}_in")
    lib.zmop_set_route_from(DST, 0, 1)
    lib.zmop_set_transpose_octave(DST, 1)
    # dev0 channel 1 reaches SRC (channel 1) and DST (MULTI: only its channel 4)
    router.send(on(60, 0), on(50, 3), off(60, 0), off(50, 3))
    dst = records(readers[DST])
    assert [r[0] for r in dst] == [on(72, 3), on(62, 3), off(72, 3), off(62, 3)], "both, in frame order"
    assert [d for _, d in rec.midi["dst"]] == [r[0] for r in dst]
    assert dst[1][4] == 0 and dst[0][4] == lib.zmip_get_chain_index(SRC)
    readers[SRC].drain_records()


def test_two_stages_keep_the_ids(router, chains):
    lib, rec, readers = chains
    assert lib.zmop_set_return_stage(DST2, 2) == 1
    lib.zmop_set_route_from(DST2, lib.zmip_get_chain_index(DST), 1)
    rec.client.connect(f"ZynMidiReturn2:ch{DST2}_out", rec.midi_ports["dst2"])
    connect(router, f"ZynMidiRouter:ch{SRC}_out", f"ZynMidiReturn1:ch{SRC}_in")
    connect(router, f"ZynMidiReturn1:ch{DST}_out", f"ZynMidiReturn2:ch{DST}_in")
    lib.zmop_set_transpose_octave(DST2, -1)
    router.send(on(60), off(60))
    src = [r[1] for r in records(readers[SRC])]
    readers[DST].drain_records()
    dst2 = records(readers[DST2])
    assert [r[0] for r in dst2] == [on(48, 5), off(48, 5)]
    assert [r[1] for r in dst2] == src
    assert [f for f, _ in rec.midi["dst2"]] == [f for f, _ in router.rec.midi["ch1"]], "no added latency"


def test_a_bad_stage_is_refused(router):
    lib = router.lib
    assert lib.zmop_set_return_stage(DST, 5) == 0
    assert lib.zmop_set_return_stage(17, 1) == 0
    assert lib.zmip_get_chain_index(SRC) == 29 + SRC and lib.zmip_get_chain_index(17) == -1


def test_zm_arp_on_a_midi_chain_gives_each_note_its_exact_parent(router, chains):
    """The user's case: ZM Arp the MIDI tool of a MIDI-only chain (SRC) feeding an instrument chain (DST, stage 1).
    The arp reads SRC's zmop ring (the held notes' router ids) and gives its notes to the chain return by its ring:
    in DST's ring every arp note has its own id (origin 5, ZM Arp's) and the held note it plays as parent; two held
    notes alternate. At 120 BPM, 1/16: notes held 3.5 sixteenths play the first note at once and one per sixteenth
    after it (the test's transport is stopped: the arp's steps a sixteenth apart from the key down) until the keys
    go up: 4"""
    from tests.native.support import lib_path, missing_lib_reason
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    from zynlibs.zynmod import zynmod
    zm = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    lib, rec, readers = chains
    arp = zynmod.Arp(zm)
    try:
        assert arp.set_input_ring(out_ring_address(lib, SRC)) == 0
        assert lib.zmip_set_chain_ring(SRC, arp.ring()) == 0
        connect(router, f"ZynMidiRouter:ch{SRC}_out", f"{arp.jackname}_in")
        connect(router, f"{arp.jackname}_out", f"ZynMidiReturn1:ch{SRC}_in")
        router.rec.clear()
        start = router.runner.frame_time + 512
        router.src.schedule([(start, on(60)), (start + 1, on(64)), (start + 21000, off(60)), (start + 21001, off(64))])
        router.runner.run(24000 + 8192)
        held = [r for r in records(readers[SRC]) if r[0][0] & 0xF0 == NOTE_ON]
        a, b = held[0][1], held[1][1]
        dst = records(readers[DST])
        notes = [r for r in dst if r[0][0] & 0xF0 == NOTE_ON and r[0][2]]
        assert len(notes) == 4, [r[0] for r in dst]
        assert [r[0][1] for r in notes] == [60, 64, 60, 64]
        assert [r[2] for r in notes] == [a, b, a, b], "each arp note's parent: the exact held note"
        assert all(r[1] >> 28 == 5 for r in notes) and len({r[1] for r in notes}) == len(notes)
        assert all(r[0][0] & 0x0F == 3 for r in dst if r[0][0] < 0xF0), "the destination's channel"
        offs_ = [r for r in dst if r[0][0] & 0xF0 == NOTE_OFF or (r[0][0] & 0xF0 == NOTE_ON and not r[0][2])]
        assert sorted(r[1] for r in offs_) == sorted(r[1] for r in notes), "every arp note ends, by its id"
        info = arp.info()
        assert info["steps"] == len(notes) and info["ring_read"] >= 4
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        arp.close()
        router.runner.run(1024)


def test_a_notes_expression_records_go_on_as_records(router, chains):
    """N3 (zynring.h "Per-note expression"): a source's UMP expression records (Anton's, through its note ring as the
    chain ring) reach the destination's ring as records: the flag kept, the 8 bytes unchanged (no channel put into
    UMP word 0: timbre's controller index 74 intact; the UMP's note number and src_key the sounding key, with the
    destination's transpose), the note's id, after its note on; the destination's JACK port gets the note only (MIDI
    1.0: the records are ring-only)"""
    from zynlibs.zynmod import zynmod
    lib, rec, readers = chains
    ring = zynmod.MidiRing.new()
    lib.zmop_set_transpose_octave(DST, 1)
    assert lib.zmip_set_chain_ring(SRC, ctypes.addressof(ring)) == 0
    try:
        router.runner.run(1024)                  # (the stage claims its cursor)
        readers[DST].drain_records()
        rec.clear()
        t = router.runner.frame_time + 512
        nid = 4 << 28 | 7
        pitch = zynmod.ump_expr(zynmod.EXPR_PITCH, 60, 7.0)
        timbre = zynmod.ump_expr(zynmod.EXPR_TIMBRE, 60, 0.6)
        pressure = zynmod.ump_expr(zynmod.EXPR_PRESSURE, 60, 0.4)
        for frame, data, flags in ((t, on(60), 0), (t, pitch, zynmod.RING_MIDI_UMP),
                                   (t + 64, timbre, zynmod.RING_MIDI_UMP), (t + 96, pressure, zynmod.RING_MIDI_UMP),
                                   (t + 128, off(60), 0)):
            assert ring.push(frame, data, id=nid, flags=flags)
        router.runner.run(4096)
        dst = readers[DST].drain_records()
        # (the destination's transpose: the sounding key 72, the UMP's note number with it)
        sounding = [zynmod.ump_expr(k, 72, v) for k, v in ((zynmod.EXPR_PITCH, 7.0), (zynmod.EXPR_TIMBRE, 0.6),
                                                           (zynmod.EXPR_PRESSURE, 0.4))]
        assert [(r.data, r.id, r.flags & zynmod.RING_MIDI_UMP) for r in dst] == [
            (on(72, 3), nid, 0), (sounding[0], nid, zynmod.RING_MIDI_UMP), (sounding[1], nid, zynmod.RING_MIDI_UMP),
            (sounding[2], nid, zynmod.RING_MIDI_UMP), (off(72, 3), nid, 0)]
        assert [r.frame - t for r in dst] == [0, 0, 64, 96, 128], "at their frames"
        assert all(r.src_key == 72 for r in dst[1:4]), "src_key: the sounding key"
        assert zynmod.ump_expr_decode(dst[2].data) == (zynmod.EXPR_TIMBRE, 72, pytest.approx(0.6, abs=1e-9))
        assert [d for _, d in rec.midi["dst"]] == [on(72, 3), off(72, 3)], "the port: MIDI 1.0 only"
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        router.runner.run(1024)
