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

The library: $ZYNTHIAN_ANTON_LIB / $ANTON_LIB, else zynthian's search (zyngine.zynthian_anton_runtime); API >= 25,
or the tests skip. The presets: $ZYNTHIAN_ANTON_PRESETS, /usr/share/anton/presets or the library's tree's."""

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
    return [r for r in records if r.data[0] & 0xF0 == NOTE_ON and len(r.data) > 2 and r.data[2]]


def offs(records):
    return [r for r in records if r.data[0] & 0xF0 == NOTE_OFF or (r.data[0] & 0xF0 == NOTE_ON and not r.data[2])]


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
    no parent, no REPLAY; its poly pressure and note off the same id"""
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
        pressure = [r for r in got[DST] if r.data[0] & 0xF0 == 0xA0]
        assert [r.id for r in pressure] == [held[0].id], ("its poly pressure: the same id", dump)
        assert [r.id for r in offs(got[DST])] == [held[0].id], ("its note off: the same id", dump)
        check_ring_in(src, 2)
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        time.sleep(0.05)
        src.close()


def test_a_note_forwarded_to_two_chain_outputs_in_front_of_an_expander(router, anton_rt, jack_server, thru_preset):
    """Known (anton-ctrl API 25): one input note forwarded to two outputs that both go to the chain (midi1 and
    usbhost1, "merge") comes into Anton's ring twice with the same id (the input's router id). What the expander
    (RING_INPUT, 4 voices, the chain's default repeated-key option) does with the second note on of a sounding id:
    recorded in DUP below and asserted as observed"""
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
        assert len(held) == 1 and len(ring_ons) == 2 and {i for i, _ in ring_ons} == {hex(held[0])}, \
            "the known doubling: twice the input's id in Anton's ring"
        voices_of_id = [i for i, _ in sounding if i == hex(held[0])]
        # as observed (2026-12-24): the allocator gives the second note on its own voice (same id, same key); both
        # end with the two note offs
        assert info["notes_in"] == 2 and len(voices_of_id) == 2, (info, sounding)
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
