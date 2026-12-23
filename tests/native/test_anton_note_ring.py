"""Anton's note ids through zynthian (N1z: anton-ctrl docs/note-ids-plan.md, API 22; docs/anton-engine.md "Note
ids") on the REAL libanton, libzyncore and libzynmod (dummy jackd, real time: Anton's firmware thread schedules in
wall-clock time, so no freewheel):

- a MIDI-only chain whose MIDI tool is Anton (the shipped Echo) feeding an instrument chain (return stage 1): the
  router's chain return reads Anton's note ring (zmip_set_chain_ring), so in the destination's zmop ring every note
  has Anton's id (origin 4), the note played at once has the input note as its parent, each echo the same parent with
  ZYNRING_MIDI_REPLAY ("from the parent's start"), every note off its note's id; the destination's channel applies;
  no note twice (the port's copies aren't read);
- Anton (MPE Arp) in front of an instrument chain's expander: the expander reads Anton's ring (ring input), its
  voices get Anton's ids and the held note as parent; the port's copies skipped (port_extra 0), no stand-ins.

Anton's firmware also passes the input note through to midi_out (its MIDI thru): that note gets an id of Anton's own
without a parent (a question for anton-ctrl: the input's id, a stand-in, as parent or as its id?).

Anton's parents are its input stage's stand-in ids (origin 4, counter bit 27) until N2 (Anton reading its chain's
zmop ring): zynthian doesn't know them, so a parent's lanes can't be followed yet.

The library: $ZYNTHIAN_ANTON_LIB / $ANTON_LIB, else zynthian's search (zyngine.zynthian_anton_runtime); API >= 22,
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
    if not hasattr(ze.libanton, "anton_source_note_rings"):
        pytest.skip("libanton before API 22: no note rings")
    ze.create(str(tmp_path_factory.mktemp("anton")), transport=anton.ANTON_TRANSPORT_INTERNAL, timeout_ms=30000)
    ze.path = path
    yield ze
    ze.destroy()


class Source:
    """A preset in an Anton slot with its own JACK client and note ring"""

    def __init__(self, ze, slot, bank, name, jackname):
        from zynlibs.anton import anton
        from zynlibs.zynmod.zynmod import MidiRing
        fpath = preset_path(ze.path, bank, name)
        if not fpath:
            pytest.skip(f"Anton's {bank}/{name} preset not found")
        self.ze, self.slot, self.jackname = ze, slot, jackname
        ze.source_load(slot, fpath, None, jackname, anton.ANTON_PORT_DIN1, timeout_ms=30000)
        self.ring = MidiRing.new()
        assert ze.source_note_rings(slot, self.ring) == 0
        self.addr = ctypes.addressof(self.ring)

    def close(self):
        self.ze.source_note_rings(self.slot, None, None)
        self.ze.source_unload(self.slot, timeout_ms=10000)

    def ring_stats(self):
        for s in self.ze.stats().get("sources", []):
            if s.get("slot") == self.slot:
                return s.get("jack", {}).get("ring", {})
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


def test_echo_on_a_midi_chain_gives_the_destination_antons_ids_parents_and_replay(router, chains, anton_rt):
    """Echo (Time 250 ms, Repeats 3): one note in, four out (at once and three echoes), each Anton's own id; the one
    at once made from the input note during its life (no REPLAY), the echoes from its start (REPLAY); in DST's ring
    on DST's channel, each once"""
    lib, readers = chains
    src = Source(anton_rt, 0, "MPE", "Echo", "zyntest_anton_echo")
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
        # (the firmware's MIDI thru also plays the input note: an id of Anton's own, no parent; see the module doc)
        thru = [r for r in ons(got[DST]) if not r.parent]
        notes, ends = [r for r in ons(got[DST]) if r.parent], offs(got[DST])
        assert len(thru) <= 1 and len(notes) == 4, dump
        assert all(r.data[1] == 60 and r.data[0] & 0x0F == 3 for r in notes), "the key, the destination's channel"
        assert all(origin(r.id) == ORIGIN_ANTON and not r.id & STANDIN_BIT for r in notes), "Anton's own ids"
        assert len({r.id for r in notes}) == 4
        parent = notes[0].parent
        assert parent and origin(parent) == ORIGIN_ANTON and parent & STANDIN_BIT, \
            "made from the input note (its id in Anton: a stand-in of its input stage until N2)"
        assert all(r.parent == parent for r in notes)
        assert not notes[0].flags & REPLAY, "at once: during the parent's life"
        assert all(r.flags & REPLAY for r in notes[1:]), "the echoes: from the parent's start"
        assert sorted(r.id for r in ends) == sorted(r.id for r in notes + thru), "each note's off, by its id"
        # the echoes Time apart (250 ms = 12000 frames), the frames Anton placed them at
        gaps = [b.frame - a.frame for a, b in zip(notes, notes[1:])]
        assert all(abs(g - 12000) < 1200 for g in gaps), gaps
        stats = src.ring_stats()
        assert stats.get("records", 0) >= 8 and stats.get("dropped", 0) == 0, stats
    finally:
        lib.zmip_set_chain_ring(SRC, None)
        time.sleep(0.05)
        src.close()


def test_without_the_ring_the_chain_return_gives_stand_ins(router, chains, anton_rt):
    """The same chain without Anton's ring (zynthian before N1z): router ids flagged STANDIN, no parents"""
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
        assert len(notes) in (4, 5), "at once, three echoes (and the firmware's thru)"
        assert all(origin(r.id) == 2 and r.flags & 0x08 and not r.parent for r in notes)
        assert src.ring_stats().get("noReader", 0) > 0 or src.ring_stats().get("records", 0) == 0, \
            "no reader: Anton writes nothing"
    finally:
        src.close()


def test_mpe_arp_in_front_of_an_expander_gives_its_voices_antons_ids_and_parents(router, anton_rt, jack_server):
    """An instrument chain with per-note modulation whose MIDI tool is Anton (MPE Arp, 8 steps a second, gate 50 %):
    the expander reads Anton's ring as its input: each arp note a voice with Anton's id, the held note its parent;
    the expander's port copies of the ring's records skipped, no stand-ins, every note once at the synth"""
    from tests.jacktest import Recorder
    from tests.native.support import lib_path, missing_lib_reason
    from zynlibs.zynmod import zynmod
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    zm = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    r = zynmod.Renderer(zm)
    assert r.start("zynmod_anton")
    src = Source(anton_rt, 2, "MPE", "MPE_Arp", "zyntest_anton_arp")
    synth = Recorder(jack_server, "zyntest_anton_synth", midi_ports=("in",))
    synth.activate()
    router.listen("ch1")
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
        synth.clear()
        t0 = router.runner.frame_time + 2048
        router.src.schedule([(t0, bytes([NOTE_ON, 64, 100])), (t0 + 28800, bytes([NOTE_OFF, 64, 0]))])
        # (while the note is held: the voices' ids and parents)
        time.sleep(0.45)
        mid = r.expander_info(x)
        time.sleep(1.0)
        info = r.expander_info(x)
        played = [d for _, d in synth.midi["in"] if d[0] & 0xF0 == NOTE_ON and d[2] and d[0] & 0x0F]
        assert 4 <= info["notes_in"] <= 7, info
        assert len(played) == info["notes_in"], "every arp note once at the synth (the port's copies skipped)"
        assert info["standins"] == 0 and info["port_extra"] == 0 and info["ring_mode"] == zynmod.RING_INPUT
        # (the arp's notes are made from the held note; the firmware's thru of the held note has no parent)
        assert info["notes_in"] - info["parents_in"] in (0, 1) and info["replay_in"] == 0, info
        voices = [(i, p) for i, p in zip(mid["voice_id"], mid["voice_parent"]) if i and p]
        assert voices and all(origin(i) == ORIGIN_ANTON and not i & STANDIN_BIT for i, _ in voices), mid
        parents = {p for _, p in voices}
        assert len(parents) == 1 and origin(parents.pop()) == ORIGIN_ANTON, "one held note: one parent"
    finally:
        router.lib.zmip_set_flag_active_chain(0, 1)
        r.set_expander_ring(x, None)
        time.sleep(0.05)
        src.close()
        synth.close()
        r.stop()
