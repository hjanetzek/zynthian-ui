"""Anton's note ids through zynthian (N1z, anton-ctrl docs/note-ids-plan.md N1 + N2, API 25; docs/anton-engine.md
"Note ids") on the REAL libanton, libzyncore and libzynmod (dummy jackd, real time: Anton's firmware thread
schedules in wall-clock time, so no freewheel). Anton gets both rings as zynthian gives them: its note ring (what
it plays) and its chain's zmop output ring as its input (N2: Port 1's messages with the router's ids).

- Echo on a MIDI-only chain feeding a staged chain: the router's chain return reads Anton's note ring
  (zmip_set_chain_ring), so in the destination's zmop ring every note has Anton's id (origin 4), the input note's
  ROUTER id as its parent (exact, through N2), the echoes REPLAY ("from the parent's start"); the destination's
  channel; no note twice;
- the same without the rings: router stand-ins, no parents;
- MPE Arp on a MIDI-only chain, two keys held: each arp note's parent is exactly the router id of the held note it
  plays (the real router in front of Anton's ring read: what anton-ctrl's own tests fake);
- MPE Arp in front of an instrument chain's expander (it reads Anton's ring): the voices get Anton's ids and the
  held note's router id as parent; the port's copies skipped (port_extra 0), no stand-ins.

The firmware's MIDI thru (API 25, note-ids-plan "As built: the thru"): a forwarded note keeps the input's id (the
router's, from the in ring), no parent, one note on per id; Echo and MPE Arp turn the thru off (midi.thru(false)),
so the chain gets only their notes. A preset that plays nothing (a thru-only one, written here: anton-ctrl's
tests/fixtures/thruids): the input note once, with its router id. One input note forwarded to two outputs that both
go to the chain (midi1 and usbhost1, "merge") comes twice with the same id: what the expander makes of it.

One note on per id (API 27): one input note forwarded to two outputs that both go to the chain ("merge") comes
once, the expander one voice.

N3 (API 28, zynring.h "Per-note expression"): a note's pitch, pressure and timbre as UMP records of its id.
- Out: a preset's midi.sendExpression on Anton's ring after the note on (the clamp to +-48 counted), the expander
  (RING_INPUT) applying them to the voice of the id (member channel bend, CC 74, pressure), the port's poly pressure
  its pressure record's copy; through a chain return as records, byte for byte;
- in: zynthian's UMP records (a synthetic producer ring: the router writes none yet) for the notes Anton read,
  passed on by the thru, followed by a child (API 27's follow table) and by MPE Arp's notes; an unknown id counted.
- MPE Arp's steps (359534d): none at or after the held note's end (no on/off pair at one frame), each after the
  held note's pitch record with its pitch;
- zones from the router's marks (359534d): no zone in the port map, a member channel's bend marked
  ZYNRING_MIDI_MPE is its note's (the follow child gets it), unmarked the channel's, marked MASTER the zone's.

The library: $ZYNTHIAN_ANTON_LIB / $ANTON_LIB, else zynthian's search (zyngine.zynthian_anton_runtime); API >= 25,
or the tests skip (the N3 tests: API >= 28). The presets: $ZYNTHIAN_ANTON_PRESETS, /usr/share/anton/presets or the library's tree's."""

import ctypes
import os
import time
from pathlib import Path

import pytest

from tests.native.stepring import RingReader, out_ring_address

pytestmark = [pytest.mark.native, pytest.mark.jack]

SRC, DST = 1, 2
NOTE_ON, NOTE_OFF = 0x90, 0x80
REPLAY = 0x20
ORIGIN_ANTON = 4
STANDIN_BIT = 1 << 27       # Anton's input stage's stand-ins (counter bit 27)
UMP = 0x10                  # ZYNRING_MIDI_UMP: a note's expression (N3, API 28)
MPE, MASTER = 0x01, 0x02    # ZYNRING_MIDI_MPE (an MPE device's message), ZYNRING_MIDI_MASTER (its zone master's)
PITCH, PRESSURE, TIMBRE = 0, 1, 2


def library_path():
    for var in ("ZYNTHIAN_ANTON_LIB", "ANTON_LIB"):
        if os.environ.get(var):
            return os.environ[var]
    from zyngine import zynthian_anton_runtime as rtmod
    return rtmod.library_path()


def preset_path(lib, bank, name):
    dirs = [os.environ.get("ZYNTHIAN_ANTON_PRESETS"), "/usr/share/anton/presets",
            str(Path(lib).resolve().parent.parent / "presets") if os.sep in lib else None]
    for d in dirs:
        if d and (Path(d) / bank / f"{name}.eproj").is_file():
            return str(Path(d) / bank / f"{name}.eproj")
    return None


@pytest.fixture(scope="session")
def anton_rt(jack_server, tmp_path_factory):
    """The one Anton runtime of the process (on the session's jackd), API >= 22"""
    from zynlibs.anton import anton
    path = library_path()
    try:
        ze = anton.anton(path)
    except Exception as e:
        pytest.skip(f"libanton ({path}) can't be used: {e}")
    if ze.libanton.anton_api_version() < 25:
        pytest.skip("libanton before API 25: the thru gives new ids (N2's ring read since 23)")
    ze.create(str(tmp_path_factory.mktemp("anton")), transport=anton.ANTON_TRANSPORT_INTERNAL, timeout_ms=30000)
    ze.path = path
    yield ze
    ze.destroy()


class Source:
    """A preset in an Anton slot with its own JACK client and note ring"""

    def __init__(self, ze, slot, bank, name, jackname, in_ring=None, fpath=None):
        from zynlibs.anton import anton
        from zynlibs.zynmod.zynmod import MidiRing
        fpath = fpath or preset_path(ze.path, bank, name)
        if not fpath:
            pytest.skip(f"Anton's {bank}/{name} preset not found")
        self.ze, self.slot, self.jackname = ze, slot, jackname
        ze.source_load(slot, fpath, None, jackname, anton.ANTON_PORT_DIN1, timeout_ms=30000)
        self.ring = MidiRing.new()
        self.addr = ctypes.addressof(self.ring)
        assert ze.source_note_rings(slot, self.addr, in_ring) == 0

    def close(self):
        self.ze.source_note_rings(self.slot, None, None)
        self.ze.source_unload(self.slot, timeout_ms=10000)

    def ring_stats(self, key="ring"):
        """The source's "jack" figures of its note ring ("ring") or its ring read ("ringIn", API 23)"""
        for s in self.ze.stats().get("sources", []):
            if s.get("slot") == self.slot:
                return s.get("jack", {}).get(key, {})
        return {}


def src_stats(ze, slot):
    """A source's anton_stats entry"""
    for s in ze.stats().get("sources", []):
        if s.get("slot") == slot:
            return s
    return {}


def drain_for(readers, secs):
    """Real time: drain the readers every 50 ms (the router's watchdog evicts a cursor holding records)"""
    got = {k: [] for k in readers}
    end = time.monotonic() + secs
    while time.monotonic() < end:
        time.sleep(0.05)
        for k, r in readers.items():
            got[k] += r.drain_records()
    return got


def ons(records):
    return [r for r in records if not r.flags & UMP and r.data[0] & 0xF0 == NOTE_ON and len(r.data) > 2 and r.data[2]]


def offs(records):
    return [r for r in records if not r.flags & UMP and
            (r.data[0] & 0xF0 == NOTE_OFF or (r.data[0] & 0xF0 == NOTE_ON and not r.data[2]))]


def exprs(records):
    """The UMP expression records (N3): [(index in records, id, kind, note, value)]"""
    from zynlibs.zynmod import zynmod
    out = []
    for i, r in enumerate(records):
        if r.flags & UMP:
            kind, note, value = zynmod.ump_expr_decode(r.data)
            out.append((i, r.id, kind, note, value))
    return out


def origin(nid):
    return nid >> 28


@pytest.fixture
def chains(router):
    """SRC (channel 1) fed by dev0, DST (channel 4) fed only by SRC's chain return (stage 1)"""
    lib = router.lib
    c = ctypes
    lib.zmip_set_chain_ring.argtypes = [c.c_int, c.c_void_p]
    router.listen("ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(SRC, 0)
    lib.zmop_set_midi_chan(DST, 3)
    lib.zmop_set_route_from(DST, 0, 0)
    assert lib.zmop_set_return_stage(DST, 1) == 1
    assert lib.zmop_set_route_from(DST, lib.zmip_get_chain_index(SRC), 1) == 1
    readers = {iz: RingReader(out_ring_address(lib, iz)) for iz in (SRC, DST)}
    for r in readers.values():
        r.attach()
    try:
        yield lib, readers
    finally:
        for r in readers.values():
            r.detach()
        lib.zmip_set_chain_ring(SRC, None)
        lib.zmop_set_return_stage(DST, 0)
        lib.zmop_set_route_from(DST, lib.zmip_get_chain_index(SRC), 0)
        lib.zmop_set_route_from(DST, 0, 1)
        lib.zmip_set_flag_active_chain(0, 1)


def connect(router, a, b):
    router.rec.client.connect(a, b)


def check_ring_in(src, records):
    """Anton's ring read (API 23 "ringIn"): live, the records taken, none stale, the port's copies dropped"""
    st = src.ring_stats("ringIn")
    assert st.get("live") and st.get("records", 0) >= records and st.get("stale", 0) == 0, st
    assert st.get("duplicates", 0) >= records, st
    return st


def test_echo_on_a_midi_chain_gives_the_destination_antons_ids_parents_and_replay(router, chains, anton_rt):
    """Echo (Time 250 ms, Repeats 3): one note in, four out (at once and three echoes), each Anton's own id, each
    made from the input note: its router id as parent (N2); the one at once during its life (no REPLAY), the echoes
    from its start (REPLAY); in DST's ring on DST's channel, each once; no thru of the input (midi.thru(false))"""
    lib, readers = chains
    src = Source(anton_rt, 0, "MPE", "Echo", "zyntest_anton_echo", in_ring=out_ring_address(lib, SRC))
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", f"ZynMidiReturn1:ch{SRC}_in")
        assert lib.zmip_set_chain_ring(SRC, src.addr) == 0
        time.sleep(0.3)                          # the stage claims its cursor, the connections settle
        drain_for(readers, 0.1)
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 60, 100])), (t0 + 9600, bytes([NOTE_OFF, 60, 0]))])
        got = drain_for(readers, 1.8)
        held = ons(got[SRC])
        assert len(held) == 1 and origin(held[0].id) == 2, "the input note: a router id"
        dump = [(r.frame, hex(r.id), hex(r.parent), r.flags, r.data.hex()) for r in got[DST]]
        # (Echo turns the firmware's MIDI thru off: no note without a parent, API 25)
        thru = [r for r in ons(got[DST]) if not r.parent]
        notes, ends = [r for r in ons(got[DST]) if r.parent], offs(got[DST])
        assert not thru and len(notes) == 4, ("4 note ons for one input, no thru", dump)
        assert all(r.data[1] == 60 and r.data[0] & 0x0F == 3 for r in notes), "the key, the destination's channel"
        assert all(origin(r.id) == ORIGIN_ANTON and not r.id & STANDIN_BIT for r in notes), "Anton's own ids"
        assert len({r.id for r in notes}) == 4
        assert all(r.parent == held[0].id for r in notes), ("made from the input note: its router id", dump)
        assert not notes[0].flags & REPLAY, "at once: during the parent's life"
        assert all(r.flags & REPLAY for r in notes[1:]), "the echoes: from the parent's start"
        assert sorted(r.id for r in ends) == sorted(r.id for r in notes), "each note's off, by its id"
        # the echoes Time apart (250 ms = 12000 frames), the frames Anton placed them at
        gaps = [b.frame - a.frame for a, b in zip(notes, notes[1:])]
        assert all(abs(g - 12000) < 1200 for g in gaps), gaps
        stats = src.ring_stats()
        assert stats.get("records", 0) >= 8 and stats.get("dropped", 0) == 0, stats
        check_ring_in(src, 2)
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        time.sleep(0.05)
        src.close()


def test_without_the_rings_the_chain_return_gives_stand_ins(router, chains, anton_rt):
    """The same chain without Anton's rings (zynthian before N1z): router ids flagged STANDIN, no parents"""
    lib, readers = chains
    src = Source(anton_rt, 1, "MPE", "Echo", "zyntest_anton_echo2")
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", f"ZynMidiReturn1:ch{SRC}_in")
        time.sleep(0.3)
        drain_for(readers, 0.1)
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 62, 100])), (t0 + 4800, bytes([NOTE_OFF, 62, 0]))])
        notes = ons(drain_for(readers, 1.5)[DST])
        assert len(notes) == 4, "at once, three echoes (no thru: midi.thru(false))"
        assert all(origin(r.id) == 2 and r.flags & 0x08 and not r.parent for r in notes)
        assert src.ring_stats().get("noReader", 0) > 0 or src.ring_stats().get("records", 0) == 0, \
            "no reader: Anton writes nothing"
        assert not src.ring_stats("ringIn").get("attached"), "no ring read"
    finally:
        src.close()


def test_mpe_arp_on_a_midi_chain_gives_each_note_the_router_id_of_its_held_note(router, chains, anton_rt):
    """MPE Arp (8 steps a second, up, gate 50 %) on SRC, C4 and E4 held 0.9 s: the arp alternates C4, E4; in DST's
    ring each arp note's parent is exactly the router id of the held note it plays (Anton read them from SRC's zmop
    ring: N2), each arp note an id of Anton's own"""
    lib, readers = chains
    src = Source(anton_rt, 3, "MPE", "MPE_Arp", "zyntest_anton_arp2", in_ring=out_ring_address(lib, SRC))
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", f"ZynMidiReturn1:ch{SRC}_in")
        assert lib.zmip_set_chain_ring(SRC, src.addr) == 0
        time.sleep(0.3)
        drain_for(readers, 0.1)
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 60, 100])), (t0 + 1, bytes([NOTE_ON, 64, 100])),
                             (t0 + 43200, bytes([NOTE_OFF, 60, 0])), (t0 + 43201, bytes([NOTE_OFF, 64, 0]))])
        got = drain_for(readers, 1.6)
        held = {r.data[1]: r.id for r in ons(got[SRC])}
        assert set(held) == {60, 64} and all(origin(i) == 2 for i in held.values()), "the router's ids"
        dump = [(r.frame, hex(r.id), hex(r.parent), r.data.hex()) for r in got[DST]]
        arp = [r for r in ons(got[DST]) if r.parent]
        assert len(arp) >= 6 and len(arp) == len(ons(got[DST])), ("arp notes only, no thru", dump)
        assert all(r.parent == held[r.data[1]] for r in arp), ("each arp note: its held note's router id", dump)
        assert {r.data[1] for r in arp} == {60, 64}
        assert all(origin(r.id) == ORIGIN_ANTON and not r.id & STANDIN_BIT for r in arp)
        assert len({r.id for r in arp}) == len(arp)
        assert not any(r.flags & REPLAY for r in arp), "during the parent's life"
        ends = offs(got[DST])
        assert {r.id for r in arp} <= {r.id for r in ends}, "every arp note ends, by its id"
        check_ring_in(src, 4)
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        time.sleep(0.05)
        src.close()


def test_mpe_arp_in_front_of_an_expander_gives_its_voices_antons_ids_and_router_parents(router, anton_rt,
                                                                                        jack_server):
    """An instrument chain with per-note modulation whose MIDI tool is Anton (MPE Arp): the expander reads Anton's
    ring as its input: each arp note a voice with Anton's id, the held note's router id its parent; the expander's
    port copies of the ring's records skipped, no stand-ins, every note once at the synth"""
    from tests.jacktest import Recorder
    from tests.native.support import lib_path, missing_lib_reason
    from zynlibs.zynmod import zynmod
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    zm = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zm)
    assert r.start("zynmod_anton")
    router.listen("ch1")
    zmop_ring = RingReader(out_ring_address(router.lib, 1))
    zmop_ring.attach()
    src = Source(anton_rt, 2, "MPE", "MPE_Arp", "zyntest_anton_arp", in_ring=out_ring_address(router.lib, 1))
    synth = Recorder(jack_server, "zyntest_anton_synth", midi_ports=("in",))
    synth.activate()
    x = -1
    try:
        x = r.add_expander()
        assert x >= 0
        r.set_expander_param(x, "voices", 4)
        assert r.commit(1000) == 0
        pin, pout = r.expander_ports(x)
        connect(router, "ZynMidiRouter:ch1_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", pin)
        synth.client.connect(pout, synth.midi_ports["in"])
        assert r.set_expander_ring(x, src.addr, zynmod.RING_INPUT) == 0
        router.lib.zmip_set_flag_active_chain(0, 0)
        router.lib.zmop_set_midi_chan(1, 0)
        time.sleep(0.4)
        zmop_ring.drain_records()
        synth.clear()
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 64, 100])), (t0 + 28800, bytes([NOTE_OFF, 64, 0]))])
        # (while the note is held: the voices' ids and parents)
        time.sleep(0.45)
        mid = r.expander_info(x)
        held = [rec.id for rec in ons(zmop_ring.drain_records())]
        time.sleep(1.0)
        info = r.expander_info(x)
        played = [d for _, d in synth.midi["in"] if d[0] & 0xF0 == NOTE_ON and d[2] and d[0] & 0x0F]
        assert 4 <= info["notes_in"] <= 7, info
        assert len(played) == info["notes_in"], "every arp note once at the synth (the port's copies skipped)"
        assert info["standins"] == 0 and info["port_extra"] == 0 and info["ring_mode"] == zynmod.RING_INPUT
        # (the arp's notes are made from the held note; MPE Arp turns the firmware's thru off)
        assert info["notes_in"] == info["parents_in"] and info["replay_in"] == 0, info
        voices = [(i, p) for i, p in zip(mid["voice_id"], mid["voice_parent"]) if i and p]
        assert voices and all(origin(i) == ORIGIN_ANTON and not i & STANDIN_BIT for i, _ in voices), mid
        assert len(held) == 1 and origin(held[0]) == 2
        assert {p for _, p in voices} == {held[0]}, "the held note's router id"
        check_ring_in(src, 2)
    finally:
        router.lib.zmip_set_flag_active_chain(0, 1)
        if x >= 0:
            r.set_expander_ring(x, None)
        time.sleep(0.05)
        src.close()
        zmop_ring.detach()
        synth.close()
        r.stop()


# anton-ctrl's tests/fixtures/thruids (GPL-3.0): a preset that plays no notes of its own, so what reaches the chain
# from Port 1 in is the firmware router's thru (midi.thru on, the default)
THRU_EPR = ('{"version": 3, "name": "THRUIDS", "projectId": "thruids-test", "pages": [{"id": 1, "name": "THRU"}], '
            '"devices": [{"id": 1, "name": "GENERIC", "port": 1, "channel": 1}], "overlays": [], "groups": [], '
            '"controls": [{"id": 1, "type": "fader", "name": "CUTOFF", "color": "529DEC", "bounds": [20, 28, 146, 56], '
            '"pageId": 1, "controlSetId": 1, "visible": true, "inputs": [{"potId": 1, "valueId": "value"}], '
            '"values": [{"id": "value", "min": 0, "max": 127, "defaultValue": 64, "message": {"deviceId": 1, '
            '"type": "cc7", "parameterNumber": 74, "min": 0, "max": 127}}]}]}')
THRU_LUA = 'function preset.onReady()\n    print("THRU ready " .. tostring(midi.thru()))\nend\n'


@pytest.fixture
def thru_preset(tmp_path):
    (tmp_path / "thruids.epr").write_text(THRU_EPR)
    (tmp_path / "thruids.lua").write_text(THRU_LUA)
    return str(tmp_path / "thruids.epr")


def test_a_forwarded_note_arrives_once_with_the_inputs_router_id(router, chains, anton_rt, thru_preset):
    """A preset without midi.thru(false) that plays nothing on a MIDI chain feeding DST: the firmware's thru forwards
    the input note (API 25): in DST's ring one note on of the key, with the input's ROUTER id (from Anton's in ring),
    no parent, no REPLAY; its pressure (API 28: a UMP record, through the chain return as one) and note off the same
    id"""
    lib, readers = chains
    src = Source(anton_rt, 4, None, None, "zyntest_anton_thru", in_ring=out_ring_address(lib, SRC), fpath=thru_preset)
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", f"ZynMidiReturn1:ch{SRC}_in")
        assert lib.zmip_set_chain_ring(SRC, src.addr) == 0
        time.sleep(0.3)
        drain_for(readers, 0.1)
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 60, 100])), (t0 + 2400, bytes([0xA0, 60, 70])),
                             (t0 + 9600, bytes([NOTE_OFF, 60, 0]))])
        got = drain_for(readers, 1.0)
        held = ons(got[SRC])
        assert len(held) == 1 and origin(held[0].id) == 2, "the input note: a router id"
        dump = [(r.frame, hex(r.id), hex(r.parent), r.flags, r.data.hex()) for r in got[DST]]
        notes = ons(got[DST])
        assert len(notes) == 1 and notes[0].data[1] == 60 and notes[0].data[0] & 0x0F == 3, ("once", dump)
        assert notes[0].id == held[0].id and not notes[0].parent and not notes[0].flags & REPLAY, \
            ("the input's router id, no parent", dump)
        # (API 28: the note's pressure on the ring is a UMP pressure record, no poly pressure record)
        assert not [r for r in got[DST] if not r.flags & UMP and r.data[0] & 0xF0 == 0xA0], dump
        pressure = [(i, k, v) for _, i, k, _, v in exprs(got[DST])]
        assert len(pressure) == 1 and pressure[0][:2] == (held[0].id, PRESSURE), ("its pressure: the same id", dump)
        assert pressure[0][2] == pytest.approx(70 / 127, abs=1e-6)
        assert [r.id for r in offs(got[DST])] == [held[0].id], ("its note off: the same id", dump)
        check_ring_in(src, 2)
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        time.sleep(0.05)
        src.close()


def test_a_note_forwarded_to_two_chain_outputs_in_front_of_an_expander(router, anton_rt, jack_server, thru_preset):
    """One input note forwarded to two outputs that both go to the chain (midi1 and usbhost1, "merge"): Anton's
    dedupe (API 27: one note on per id per stream, a copy dropped with its off) gives its ring the note once, with the
    input's router id, and its off once; the expander (RING_INPUT, 4 voices) one voice for the id. (API 25/26 wrote
    the note twice and the expander gave the id two voices: what this test asserted until N3's verification)"""
    from tests.jacktest import Recorder
    from tests.native.support import lib_path, missing_lib_reason
    from zynlibs.zynmod import zynmod
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    zm = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zm)
    assert r.start("zynmod_anton_dup")
    router.listen("ch1")
    zmop_ring = RingReader(out_ring_address(router.lib, 1))
    zmop_ring.attach()
    src = Source(anton_rt, 5, None, None, "zyntest_anton_dup", in_ring=out_ring_address(router.lib, 1),
                 fpath=thru_preset)
    tap = RingReader(src.addr)
    tap.attach()
    synth = Recorder(jack_server, "zyntest_anton_dupsynth", midi_ports=("in",))
    synth.activate()
    x = -1
    try:
        anton_rt.source_ports(src.slot, {"outputs": {"midi1": {"label": "Chain", "to": "chain"},
                                                     "usbhost1": {"label": "Chain", "to": "chain"}},
                                         "merge": True})
        x = r.add_expander()
        assert x >= 0
        r.set_expander_param(x, "voices", 4)
        assert r.commit(1000) == 0
        pin, pout = r.expander_ports(x)
        connect(router, "ZynMidiRouter:ch1_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", pin)
        synth.client.connect(pout, synth.midi_ports["in"])
        assert r.set_expander_ring(x, src.addr, zynmod.RING_INPUT) == 0
        router.lib.zmip_set_flag_active_chain(0, 0)
        router.lib.zmop_set_midi_chan(1, 0)
        time.sleep(0.4)
        zmop_ring.drain_records()
        tap.drain_records()
        synth.clear()
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 64, 100])), (t0 + 14400, bytes([NOTE_OFF, 64, 0]))])
        time.sleep(0.15)
        mid = r.expander_info(x)
        time.sleep(0.6)
        info = r.expander_info(x)
        recs = tap.drain_records()
        held = [rec.id for rec in ons(zmop_ring.drain_records())]
        ring_ons = [(hex(rec.id), hex(rec.parent)) for rec in ons(recs)]
        ring_offs = [hex(rec.id) for rec in offs(recs)]
        played = [d for _, d in synth.midi["in"] if d[0] & 0xF0 in (NOTE_ON, NOTE_OFF)]
        sounding = [(hex(i), s) for i, s in zip(mid["voice_id"], mid["voice_state"]) if i]
        print("DUP ring ons", ring_ons, "offs", ring_offs, "held", [hex(i) for i in held])
        print("DUP expander mid", sounding, "notes_in", info["notes_in"], "steals", info.get("steals"))
        print("DUP synth", [bytes(d).hex() for d in played])
        print("DUP voices after", list(zip(map(hex, info["voice_id"]), info["voice_state"])))
        assert len(held) == 1 and ring_ons == [(hex(held[0]), "0x0")], "once in Anton's ring: the input's id"
        assert ring_offs == [hex(held[0])], "its off once"
        voices_of_id = [i for i, _ in sounding if i == hex(held[0])]
        assert info["notes_in"] == 1 and len(voices_of_id) == 1, ("one voice for the id", info, sounding)
        ons_out = [d for d in played if d[0] & 0xF0 == NOTE_ON and d[2]]
        assert len(ons_out) == 1, "one note on at the synth"
        offs_out = [d for d in played if d[0] & 0xF0 == NOTE_OFF or (d[0] & 0xF0 == NOTE_ON and not d[2])]
        assert len(offs_out) == 1, "and one note off"
    finally:
        router.lib.zmip_set_flag_active_chain(0, 1)
        if x >= 0:
            r.set_expander_ring(x, None)
        time.sleep(0.05)
        tap.detach()
        src.close()
        zmop_ring.detach()
        synth.close()
        r.stop()


# N3 (anton-ctrl API 28): a note's expression as UMP records on the note rings, out and in

# A preset that plays each note in itself (made from it, the thru off) and sends that note's pitch, timbre and
# pressure at once (EXPR by key: pitch in semitones off its key, timbre and pressure 0..1; 67's pitch beyond the
# ring's +-48: clamped there and counted)
NEXOUT_EPR = THRU_EPR.replace("THRUIDS", "NEXOUT").replace("thruids-test", "nexout-test")
NEXOUT_LUA = '''local EXPR = { [60] = { 7.0, 0.6, 0.4 }, [64] = { -5.0, 0.2, 0.8 }, [67] = { 60.0, 0.5, 0.5 } }
local played = {}
function preset.onReady()
    midi.thru(false)
    print("NEXOUT ready")
end
function midi.onNoteOn(midiInput, channel, key, velocity, id)
    midi.parent(id)
    local n = midi.sendNoteOn(PORT_1, channel, key, velocity)
    midi.parent()
    played[key] = n
    local e = EXPR[key]
    if e and n then
        midi.sendExpression(n, "pitch", e[1])
        midi.sendExpression(n, "timbre", e[2])
        midi.sendExpression(n, "pressure", e[3])
    end
end
function midi.onNoteOff(midiInput, channel, key, velocity, id)
    if played[key] then
        midi.sendNoteOff(PORT_1, channel, key, 0)
        played[key] = nil
    end
end
'''

# A preset that keeps the firmware's thru on (Port 1 in to the chain with the router's ids) and plays a child an
# octave up on channel 2 for each note in on channel 2, following its expression (API 27: midi.parent(id, {follow}))
NEXIN_EPR = THRU_EPR.replace("THRUIDS", "NEXIN").replace("thruids-test", "nexin-test")
NEXIN_LUA = '''function midi.onNoteOn(midiInput, channel, key, velocity, id)
    if channel == 2 then
        midi.parent(id, { follow = true })
        midi.sendNoteOn(PORT_1, 2, key + 12, velocity)
        midi.parent()
    end
end
function midi.onNoteOff(midiInput, channel, key, velocity, id)
    if channel == 2 then
        midi.sendNoteOff(PORT_1, 2, key + 12, 0)
    end
end
function midi.onNoteExpression(id, kind, value)
    print(string.format("NEXIN expr %d %s %.6f", id, kind, value))
end
'''


def write_preset(tmp_path, name, epr, lua):
    (tmp_path / f"{name}.epr").write_text(epr)
    (tmp_path / f"{name}.lua").write_text(lua)
    return str(tmp_path / f"{name}.epr")


def member_values(played):
    """An MPE output's per-note values: {key: {"chan", "bend" (semitones over 48), "cc74", "cp"}}, each the last
    of its member channel from the note's start (an MPE sender's values before the note on: the note's) to its off"""
    out, on, pending = {}, {}, {}
    for d in played:
        st, ch = d[0] & 0xF0, d[0] & 0x0F
        if st == NOTE_ON and d[2]:
            on[ch] = d[1]
            out[d[1]] = dict(pending.pop(ch, {}), chan=ch)
            continue
        if st == NOTE_OFF or (st == NOTE_ON and not d[2]):
            on.pop(ch, None)
            continue
        v = out[on[ch]] if ch in on else pending.setdefault(ch, {})
        if st == 0xE0:
            v["bend"] = ((d[1] | d[2] << 7) - 8192) / 8192 * 48
        elif st == 0xB0 and d[1] == 74:
            v["cc74"] = d[2]
        elif st == 0xD0:
            v["cp"] = d[1]
    return out


def test_antons_per_note_expression_reaches_the_expanders_voices_as_ump_records(router, anton_rt, jack_server,
                                                                              tmp_path):
    """N3 out (API 28): a preset's midi.sendExpression for each note it plays (NEXOUT: C4 pitch +7, timbre 0.6,
    pressure 0.4; E4 -5, 0.2, 0.8; G4 +60, clamped to +48) on Anton's ring as UMP records of the note's id, each
    after its note on, none after its off, frame-ordered, the values zynring_ump_expr_encode's; the expander (it reads
    the ring, RING_INPUT) applies them to the voice of the id: the member channels' bend (over 48), CC 74 and
    channel pressure of the right notes; expr_in 9, expr_unknown 0; Anton's "ring" expressions 9, clamped 1"""
    from tests.jacktest import Recorder
    from tests.native.support import lib_path, missing_lib_reason
    from zynlibs.zynmod import zynmod
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    if anton_rt.libanton.anton_api_version() < 28:
        pytest.skip("libanton before API 28: no expression records (N3)")
    zm = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zm)
    assert r.start("zynmod_anton_expr")
    router.listen("ch1")
    zmop_ring = RingReader(out_ring_address(router.lib, 1))
    zmop_ring.attach()
    src = Source(anton_rt, 6, None, None, "zyntest_anton_nexout", in_ring=out_ring_address(router.lib, 1),
                 fpath=write_preset(tmp_path, "nexout", NEXOUT_EPR, NEXOUT_LUA))
    tap = RingReader(src.addr)
    tap.attach()
    synth = Recorder(jack_server, "zyntest_anton_exprsynth", midi_ports=("in",))
    synth.activate()
    x = -1
    try:
        x = r.add_expander()
        assert x >= 0
        r.set_expander_param(x, "voices", 4)
        assert r.commit(1000) == 0
        pin, pout = r.expander_ports(x)
        connect(router, "ZynMidiRouter:ch1_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", pin)
        synth.client.connect(pout, synth.midi_ports["in"])
        assert r.set_expander_ring(x, src.addr, zynmod.RING_INPUT) == 0
        router.lib.zmip_set_flag_active_chain(0, 0)
        router.lib.zmop_set_midi_chan(1, 0)
        time.sleep(0.4)
        zmop_ring.drain_records()
        tap.drain_records()
        synth.clear()
        before = src.ring_stats()
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 60, 100])), (t0 + 2400, bytes([NOTE_ON, 64, 100])),
                             (t0 + 4800, bytes([NOTE_ON, 67, 100])),
                             (t0 + 19200, bytes([NOTE_OFF, 60, 0])), (t0 + 19201, bytes([NOTE_OFF, 64, 0])),
                             (t0 + 19202, bytes([NOTE_OFF, 67, 0]))])
        time.sleep(0.25)
        mid = r.expander_info(x)
        time.sleep(0.6)
        info = r.expander_info(x)
        recs = tap.drain_records()
        after = src.ring_stats()
        held = {rec.data[1]: rec.id for rec in ons(zmop_ring.drain_records())}
        played = [bytes(d) for _, d in synth.midi["in"]]
        dump = [(rec.frame, hex(rec.id), rec.flags, rec.data.hex()) for rec in recs]
        print("NEXOUT ring", dump)
        print("NEXOUT synth", [d.hex() for d in played])
        print("NEXOUT expander", {k: info[k] for k in ("notes_in", "expr_in", "expr_unknown", "expr_clamped",
                                                         "port_extra", "standins", "events_in")})
        print("NEXOUT anton ring", {k: after.get(k, 0) - before.get(k, 0) for k in after if isinstance(after[k], int)})
        # Anton's ring: three notes (Anton's ids, the held notes' router ids as parents), nine UMP records
        notes = ons(recs)
        assert sorted(n.data[1] for n in notes) == [60, 64, 67], dump
        nid = {n.data[1]: n.id for n in notes}
        assert all(origin(i) == ORIGIN_ANTON for i in nid.values())
        assert all(n.parent == held[n.data[1]] for n in notes), ("each made from its held note", dump)
        ex = exprs(recs)
        want = {60: (7.0, 0.6, 0.4), 64: (-5.0, 0.2, 0.8), 67: (48.0, 0.5, 0.5)}
        assert len(ex) == 9, dump
        for key, (pitch, timbre, pressure) in want.items():
            mine = {k: v for _, i, k, nk, v in ex if i == nid[key] and nk == key}
            assert mine.keys() == {PITCH, TIMBRE, PRESSURE}, (key, mine, dump)
            assert mine[PITCH] == pytest.approx(pitch, abs=1e-6), (key, mine)
            assert mine[TIMBRE] == pytest.approx(timbre, abs=1e-6) and mine[PRESSURE] == pytest.approx(pressure,
                                                                                                     abs=1e-6)
        on_at = {n.id: recs.index(n) for n in notes}
        off_at = {o.id: recs.index(o) for o in offs(recs)}
        assert set(off_at) == set(on_at), dump
        assert all(on_at[i] < j < off_at[i] for j, i, *_ in ex), ("after its note on, before its off", dump)
        assert all(recs[j].flags == UMP for j, *_ in ex), "flag UMP only (no MPE, no PARAM)"
        assert [rec.frame for rec in recs] == sorted(rec.frame for rec in recs), ("frame-ordered", dump)
        assert not [rec for rec in recs if not rec.flags & UMP and rec.data[0] & 0xF0 == 0xA0], \
            "no poly pressure records for a note's pressure (UMP only)"
        # Anton's stats
        d = {k: after.get(k, 0) - before.get(k, 0) for k in ("expressions", "clamped", "unmatched", "dropped")}
        assert d["expressions"] == 9 and d["clamped"] == 1 and d["unmatched"] == 0 and d["dropped"] == 0, (d, after)
        # the expander: each record for its voice, none unknown
        assert info["notes_in"] == 3 and info["standins"] == 0, info
        assert info["expr_in"] == 9 and info["expr_unknown"] == 0, info
        voices = {i for i, s in zip(mid["voice_id"], mid["voice_state"]) if i}
        assert voices == set(nid.values()), ("the voices have Anton's ids", mid)
        got = member_values(played)
        assert set(got) == {60, 64, 67} and len({v["chan"] for v in got.values()}) == 3, got
        for key, (pitch, timbre, pressure) in want.items():
            v = got[key]
            assert v.get("bend") == pytest.approx(pitch, abs=48 / 8192 * 1.01), (key, v)
            assert v.get("cc74") == round(timbre * 127) or abs(v.get("cc74", -9) - timbre * 127) <= 1, (key, v)
            assert abs(v.get("cp", -9) - pressure * 127) <= 1, (key, v)
        assert info["port_extra"] == 0, ("the port's copies skipped (its poly pressure too)", info)
    finally:
        router.lib.zmip_set_flag_active_chain(0, 1)
        if x >= 0:
            r.set_expander_ring(x, None)
        time.sleep(0.05)
        tap.detach()
        src.close()
        zmop_ring.detach()
        synth.close()
        r.stop()


class Producer:
    """A synthetic router ring (zynmod.MidiRing): zynthian's UMP expression records for Anton's ring read (N3 in),
    written ahead at their JACK frames (Anton takes each in its cycle)"""

    def __init__(self):
        from zynlibs.zynmod import zynmod
        self.zynmod = zynmod
        self.ring = zynmod.MidiRing.new()
        self.addr = ctypes.addressof(self.ring)

    def note(self, frame, status, key, vel, nid, flags=0):
        assert self.ring.push(frame, bytes([status, key, vel]), id=nid, flags=flags, zmip=0, zmop=1)

    def bend(self, frame, chan, value, flags=0):
        """A channel's pitch bend (14 bits), no id: as the router writes a device's channel message"""
        assert self.ring.push(frame, bytes([0xE0 | chan, value & 0x7F, value >> 7]), id=0, flags=flags, zmip=0,
                              zmop=1)

    def expr(self, frame, kind, key, value, nid):
        assert self.ring.push(frame, self.zynmod.ump_expr(kind, key, value), id=nid, flags=UMP, zmip=0, zmop=1)


def router_id(n):
    return 2 << 28 | n          # origin 2: the router's ids


def test_zynthians_expression_records_reach_anton_for_their_ids(router, anton_rt, tmp_path):
    """N3 in (API 28): a router ring with UMP expression records (a synthetic producer: zynthian's router writes
    none yet; zynmpe's encoding): for a note Anton read the note on of they become that note's expression: the thru
    passes them on as Anton's records of the router's id (after its note on, the values unchanged), the follow table
    gives the child of a channel 2 note its parent's pitch as the child's record; a record for an id never on is
    dropped and counted ("ringIn" unknown)"""
    if anton_rt.libanton.anton_api_version() < 28:
        pytest.skip("libanton before API 28: no expression records (N3)")
    router.listen("ch1")                         # (the runner's frame time live)
    prod = Producer()
    src = Source(anton_rt, 7, None, None, "zyntest_anton_nexin", in_ring=prod.addr,
                 fpath=write_preset(tmp_path, "nexin", NEXIN_EPR, NEXIN_LUA))
    tap = RingReader(src.addr)
    tap.attach()
    try:
        time.sleep(0.4)                          # Anton's cursor live on the producer's ring
        assert src.ring_stats("ringIn").get("live"), src.ring_stats("ringIn")
        tap.drain_records()
        before = src.ring_stats("ringIn")
        a, c, never = router_id(0x101), router_id(0x102), router_id(0x1FF)
        t0 = router.runner.frame_time + 4800
        prod.note(t0, NOTE_ON, 60, 100, a)
        prod.expr(t0 + 480, PITCH, 60, 2.5, a)
        prod.expr(t0 + 960, TIMBRE, 60, 0.6, a)
        prod.expr(t0 + 1440, PRESSURE, 60, 0.3, a)
        prod.expr(t0 + 1920, PITCH, 61, 1.0, never)
        prod.note(t0 + 2400, NOTE_ON | 1, 62, 90, c)
        prod.expr(t0 + 4800, PITCH, 62, -3.0, c)
        prod.note(t0 + 9600, NOTE_OFF, 60, 0, a)
        prod.note(t0 + 9601, NOTE_OFF | 1, 62, 0, c)
        prod.expr(t0 + 10080, PITCH, 60, 5.0, a)     # after its off: the note is gone
        got = drain_for({"out": tap}, 0.8)["out"]
        after = src.ring_stats("ringIn")
        dump = [(rec.frame, hex(rec.id), hex(rec.parent), rec.flags, rec.data.hex()) for rec in got]
        print("NEXIN ring", dump, "ringIn", after)
        notes = ons(got)
        thru = [n for n in notes if n.id == a]
        child = [n for n in notes if n.parent == c]
        assert len(thru) == 1 and thru[0].data[1] == 60, ("the thru's note: the router's id", dump)
        assert len(child) == 1 and child[0].data[1] == 74 and origin(child[0].id) == ORIGIN_ANTON, dump
        ex = exprs(got)
        of_a = {k: v for _, i, k, _, v in ex if i == a}
        assert of_a == pytest.approx({PITCH: 2.5, TIMBRE: 0.6, PRESSURE: 0.3}, abs=1e-6), ("passed on by the thru",
                                                                                         dump)
        assert all(got.index(thru[0]) < j for j, i, *_ in ex if i == a), "after its note on"
        of_child = [(k, v) for _, i, k, _, v in ex if i == child[0].id]
        assert of_child and of_child[-1][0] == PITCH and of_child[-1][1] == pytest.approx(-3.0, abs=1e-6), \
            ("the child follows its parent's pitch record", dump)
        assert not [e for e in ex if e[1] == never], "nothing for the unknown id"
        of_c = [(k, v) for _, i, k, _, v in ex if i == c]
        assert of_c == [(PITCH, pytest.approx(-3.0, abs=1e-6))], ("the thru passes the parent's own on too", dump)
        assert not [e for e in ex if e[1] == a and got[e[0]].frame >= t0 + 9600], "nothing after its note off"
        # (where the records are: the thru's at the input's frames, the child's followed pitch)
        rel = [(hex(rec.id), rec.flags, rec.frame - t0) for rec in got]
        print("NEXIN frames from t0", rel)
        d = {k: after.get(k, 0) - before.get(k, 0) for k in ("expressions", "unknown")}
        assert d["unknown"] >= 1 and d["expressions"] >= 4, (d, after)
    finally:
        tap.detach()
        src.close()


def test_the_routers_mpe_marks_give_anton_its_zones_without_a_port_map_zone(router, anton_rt, tmp_path):
    """Zones from the router's marks (API 28, 359534d; anton-ctrl docs/note-ids-plan.md "As built: MPE zones from
    the router's marks"): a source whose port map has NO input zone (zynthian's zone for a chain taking MPE input
    left out) and the router's records as an MPE device's (zmop_ring_push: ZYNRING_MIDI_MPE on all of them, MASTER
    on a zone master's): a member channel's bend marked MPE becomes the expression of that channel's newest note
    (the follow child gets it as its UMP pitch record; the thru forwards the bend as it came); the same bend
    unmarked before stays a channel bend (no note's: the child gets nothing); a bend marked MASTER on channel 1 is the zone's, no note's.
    Stat "mpe" "in" "marked"."""
    if anton_rt.libanton.anton_api_version() < 28:
        pytest.skip("libanton before API 28: no expression records (N3)")
    router.listen("ch1")
    prod = Producer()
    src = Source(anton_rt, 9, None, None, "zyntest_anton_mpemarks", in_ring=prod.addr,
                 fpath=write_preset(tmp_path, "mpemarks", NEXIN_EPR.replace("NEXIN", "MPEMARKS"), NEXIN_LUA))
    tap = RingReader(src.addr)
    tap.attach()
    try:
        time.sleep(0.4)
        assert src.ring_stats("ringIn").get("live"), src.ring_stats("ringIn")
        tap.drain_records()
        b, c, d = router_id(0x301), router_id(0x302), router_id(0x303)
        t0 = router.runner.frame_time + 4800
        # unmarked (a plain device): channel 2's bend is the channel's
        prod.note(t0, NOTE_ON | 1, 64, 100, b)
        prod.bend(t0 + 1200, 1, 8192 + 2048)
        prod.note(t0 + 3600, NOTE_OFF | 1, 64, 0, b)
        prod.bend(t0 + 4800, 1, 8192)
        # marked MPE: channel 2 a member channel, its bend the note's (+2048 over 48 semitones: +12)
        prod.note(t0 + 7200, NOTE_ON | 1, 62, 100, c, flags=MPE)
        prod.bend(t0 + 8400, 1, 8192 + 2048, flags=MPE)
        prod.note(t0 + 12000, NOTE_OFF | 1, 62, 0, c, flags=MPE)
        # MASTER on channel 1 (the lower zone known): its bend the zone's, no note's
        prod.note(t0 + 14400, NOTE_ON | 2, 67, 100, d, flags=MPE)
        prod.bend(t0 + 15600, 0, 8192 + 4096, flags=MPE | MASTER)
        prod.note(t0 + 19200, NOTE_OFF | 2, 67, 0, d, flags=MPE)
        prod.bend(t0 + 20400, 0, 8192, flags=MPE | MASTER)
        got = drain_for({"out": tap}, 1.0)["out"]
        st = src_stats(anton_rt, src.slot)
        dump = [(rec.frame - t0, hex(rec.id), hex(rec.parent), rec.flags, rec.data.hex()) for rec in got]
        print("MPEMARKS ring", dump, "mpe", st.get("jack", {}).get("mpe"))
        ex = exprs(got)
        notes = ons(got)
        assert {n.id for n in notes} >= {b, c, d}, ("the thru's notes", dump)
        assert not [e for e in ex if e[1] == b], ("unmarked: the channel's bend, no note's", dump)
        assert not [e for e in ex if e[1] == c], ("the thru forwards the bend as it came (MIDI 1.0)", dump)
        assert [r for r in got if not r.flags & UMP and r.data == bytes([0xE1, 0, 80])], dump
        child = [n for n in notes if n.parent == c]
        assert len(child) == 1, dump
        of_child = [(k, v) for _, i, k, _, v in ex if i == child[0].id]
        assert of_child and of_child[-1] == (PITCH, pytest.approx(12.0, abs=0.05)), ("the child follows", dump)
        assert not [e for e in ex if e[1] == d], ("MASTER: the zone's bend, no note's", dump)
        marked = st.get("jack", {}).get("mpe", {}).get("in", {}).get("marked", 0)
        assert marked >= 2, st.get("jack", {}).get("mpe")
    finally:
        tap.detach()
        src.close()


def test_mpe_arp_notes_follow_their_held_notes_pitch_record(router, anton_rt):
    """N3 in + API 27's follow: MPE Arp (8 steps a second) over a held C4 whose pitch comes as zynthian's UMP record
    (+3 semitones, 0.3 s in): the arp notes after it carry the held note's pitch as UMP records of their own ids
    (their parent the C4's router id); the earlier ones none or 0"""
    if anton_rt.libanton.anton_api_version() < 28:
        pytest.skip("libanton before API 28: no expression records (N3)")
    router.listen("ch1")
    prod = Producer()
    src = Source(anton_rt, 8, "MPE", "MPE_Arp", "zyntest_anton_arpexpr", in_ring=prod.addr)
    tap = RingReader(src.addr)
    tap.attach()
    try:
        time.sleep(0.4)
        tap.drain_records()
        a = router_id(0x201)
        t0 = router.runner.frame_time + 4800
        prod.note(t0, NOTE_ON, 60, 100, a)
        prod.expr(t0 + 14400, PITCH, 60, 3.0, a)
        prod.note(t0 + 48000, NOTE_OFF, 60, 0, a)
        got = drain_for({"out": tap}, 1.5)["out"]
        dump = [(rec.frame, hex(rec.id), hex(rec.parent), rec.flags, rec.data.hex()) for rec in got]
        print("ARPEXPR ring", dump)
        print("ARPEXPR frames from t0", [(hex(rec.id), rec.flags, rec.frame - t0) for rec in got])
        off_at = {o.id: o.frame for o in offs(got)}
        # every step (API 28, 359534d: a step at or after the held key's end isn't placed, its off dropped too)
        arp = [n for n in ons(got) if n.parent == a]
        assert all(n.id in off_at for n in arp), ("each step's note off", dump)
        assert all(off_at[n.id] > n.frame for n in arp), ("no step on and off at one frame", dump)
        st = src_stats(anton_rt, src.slot)
        print("ARPEXPR stats follow", st.get("jack", {}).get("follow"), "modulation",
              (anton_rt.stats().get("modulation") or st.get("modulation") or {}).get("afterParent"))
        assert len(arp) >= 6, dump
        ex = exprs(got)
        late = [n for n in arp if n.frame > t0 + 14400 + 480]
        assert len(late) >= 3, dump
        # (a step just before the key's end too: an ended parent keeps its values 20 ms for such children)
        for n in late:
            p = [v for _, i, k, _, v in ex if i == n.id and k == PITCH]
            assert p and p[-1] == pytest.approx(3.0, abs=1e-6), ("an arp note after the bend: +3", hex(n.id), dump)
        early = [n for n in arp if n.frame + 3000 < t0 + 14400]
        for n in early:
            p = [v for _, i, k, _, v in ex if i == n.id and k == PITCH]
            assert all(abs(v) < 1e-6 for v in p[:1]), ("before the bend: none or 0 at first", hex(n.id), dump)
        assert all(origin(n.id) == ORIGIN_ANTON for n in arp)
    finally:
        tap.detach()
        src.close()


def test_antons_expression_records_pass_a_chain_return_as_records(router, chains, anton_rt, jack_server, tmp_path):
    """N3 through the router's chain return: NEXOUT on the MIDI-only chain SRC feeding DST (the chain return reads
    Anton's ring): DST's zmop ring has Anton's nine UMP records as records (flag UMP kept, the 8 bytes as Anton wrote
    them: no channel put into UMP word 0, timbre's controller index 74 intact), each of its note's id after its note
    on; DST's JACK port gets only MIDI 1.0 (no 8-byte events: the UMP records are ring-only)"""
    from tests.jacktest import Recorder
    if anton_rt.libanton.anton_api_version() < 28:
        pytest.skip("libanton before API 28: no expression records (N3)")
    lib, readers = chains
    src = Source(anton_rt, 9, None, None, "zyntest_anton_nexret", in_ring=out_ring_address(lib, SRC),
                 fpath=write_preset(tmp_path, "nexret", NEXOUT_EPR, NEXOUT_LUA))
    tap = RingReader(src.addr)
    tap.attach()
    port = Recorder(jack_server, "zyntest_anton_dstport", midi_ports=("in",))
    port.activate()
    try:
        connect(router, f"ZynMidiRouter:ch{SRC}_out", f"{src.jackname}:Port 1 in")
        connect(router, f"{src.jackname}:midi_out", f"ZynMidiReturn1:ch{SRC}_in")
        port.client.connect(f"ZynMidiReturn1:ch{DST}_out", port.midi_ports["in"])
        assert lib.zmip_set_chain_ring(SRC, src.addr) == 0
        time.sleep(0.3)
        drain_for(readers, 0.1)
        tap.drain_records()
        port.clear()
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 60, 100])), (t0 + 2400, bytes([NOTE_ON, 64, 100])),
                             (t0 + 4800, bytes([NOTE_ON, 67, 100])), (t0 + 14400, bytes([NOTE_OFF, 60, 0])),
                             (t0 + 14401, bytes([NOTE_OFF, 64, 0])), (t0 + 14402, bytes([NOTE_OFF, 67, 0]))])
        got = drain_for(readers, 1.0)
        mine = tap.drain_records()
        dst = got[DST]
        dump = [(r.frame, hex(r.id), hex(r.parent), r.flags, r.data.hex()) for r in dst]
        print("NEXRET dst", dump)
        print("NEXRET port", [bytes(d).hex() for _, d in port.midi["in"]])
        want = [(r.id, r.data) for r in mine if r.flags & UMP]
        assert len(want) == 9
        have = [(r.id, r.data) for r in dst if r.flags & UMP]
        assert have == want, ("Anton's records, byte for byte, in order", dump)
        notes = ons(dst)
        assert sorted(n.data[1] for n in notes) == [60, 64, 67] and all(n.data[0] & 0x0F == 3 for n in notes)
        on_at = {n.id: dst.index(n) for n in notes}
        assert all(on_at[r.id] < j for j, r in enumerate(dst) if r.flags & UMP), "each after its note on"
        assert all(len(d) <= 3 for _, d in port.midi["in"]), "DST's JACK port: MIDI 1.0 only"
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        time.sleep(0.05)
        port.close()
        tap.detach()
        src.close()
