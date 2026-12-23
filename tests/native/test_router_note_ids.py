"""The router's note ids for live input (the note-ids design §2.2, §4.3 "the router's own state per id", step g3),
on the REAL libzyncore.so (dummy jackd, freewheel): what a chain zmop's output ring records.

- A note-on from an input gets a new id (origin 2, the router), its note-off the same; a key pressed twice without
  a note-off between is two notes, and the note-offs take them oldest first (FIFO, Q4).
- The zmop keeps the transpose each note went out with: a note-off after a transpose change ends its own note, also
  one of two same-key notes sent with different transposes.
- Poly pressure gets its note's id and its note's transpose (it wasn't transposed before).
- A note-off without an id (all notes off from another input) ends the key's oldest sounding note and carries its
  id; the tables are empty afterwards.
- The active chain release finds the note by its id."""

import ctypes

import pytest

from tests.native.stepring import RingReader, out_ring_address

pytestmark = [pytest.mark.native, pytest.mark.jack]

NOTE_ON, NOTE_OFF, KEY_PRESS, CC = 0x90, 0x80, 0xA0, 0xB0
ORIGIN_ROUTER = 2
CHAN = 2
ZMIP_UI = 28


def on(note, chan=CHAN, vel=100):
    return bytes([NOTE_ON | chan, note, vel])


def off(note, chan=CHAN):
    return bytes([NOTE_OFF | chan, note, 0])


def declare(lib):
    c = ctypes
    lib.zmop_set_transpose_octave.argtypes = [c.c_int, c.c_int8]
    lib.zmop_set_transpose_semitone.argtypes = [c.c_int, c.c_int8]
    lib.zmip_get_notes.argtypes = [c.c_int, c.c_int, c.POINTER(c.c_uint32), c.POINTER(c.c_uint8), c.c_int]
    lib.zmop_get_notes.argtypes = [c.c_int, c.POINTER(c.c_uint32), c.POINTER(c.c_uint8), c.POINTER(c.c_int8), c.c_int]
    lib.get_note_id_info.argtypes = [c.POINTER(c.c_uint32)] * 3


def zmop_notes(lib, iz):
    ids, keys, tr = (ctypes.c_uint32 * 64)(), (ctypes.c_uint8 * 64)(), (ctypes.c_int8 * 64)()
    n = lib.zmop_get_notes(iz, ids, keys, tr, 64)
    return [(ids[i], keys[i], tr[i]) for i in range(n)]


def zmip_notes(lib, iz, chan):
    ids, keys = (ctypes.c_uint32 * 16)(), (ctypes.c_uint8 * 16)()
    n = lib.zmip_get_notes(iz, chan, ids, keys, 16)
    return [(ids[i], keys[i]) for i in range(n)]


@pytest.fixture
def ch(router):
    """Chain zmop 1 on channel CHAN (multitimbral input), its output ring read"""
    lib = router.lib
    declare(lib)
    router.listen("ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(1, CHAN)
    reader = RingReader(out_ring_address(lib, 1))
    reader.attach()
    try:
        yield lib, reader
    finally:
        reader.detach()
        lib.zmip_set_flag_active_chain(0, 1)
        lib.zmop_reset_note_range_transpose(1)


def send(router, reader, *events, via="dev0_in"):
    """The records of the events (bytes, ids) and the JACK output"""
    router.send(*events, via=via)
    return [(r.data, r.id) for r in reader.drain_records()]


def test_a_note_gets_a_router_id_its_note_off_the_same(router, ch):
    lib, reader = ch
    got = send(router, reader, on(60), bytes([CC | CHAN, 1, 64]), off(60))
    assert [d for d, _ in got] == [on(60), bytes([CC | CHAN, 1, 64]), off(60)]
    (_, a), (_, cc), (_, b) = got
    assert a and a >> 28 == ORIGIN_ROUTER and a == b and cc == 0
    assert zmop_notes(lib, 1) == [] and zmip_notes(lib, 0, CHAN) == []
    last = ctypes.c_uint32()
    lib.get_note_id_info(ctypes.byref(last), None, None)
    assert last.value == a


def test_a_key_pressed_twice_is_two_notes_ended_oldest_first(router, ch):
    lib, reader = ch
    got = send(router, reader, on(60), on(60, vel=90))
    (_, a), (_, b) = got
    assert a != b
    assert [i for i, _ in zmip_notes(lib, 0, CHAN)] == [a, b]
    assert [i for i, _, _ in zmop_notes(lib, 1)] == [a, b]
    assert send(router, reader, off(60)) == [(off(60), a)]
    assert send(router, reader, off(60)) == [(off(60), b)]
    assert send(router, reader, off(60)) == [(off(60), 0)], "a stray note-off: passed on without an id"


def test_a_note_off_after_a_transpose_change_ends_its_own_note(router, ch):
    lib, reader = ch
    (_, a), = send(router, reader, on(60))
    lib.zmop_set_transpose_octave(1, 1)
    (_, b), = send(router, reader, on(60))
    assert zmop_notes(lib, 1) == [(a, 60, 0), (b, 60, 12)]
    lib.zmop_set_transpose_octave(1, -1)
    assert send(router, reader, off(60)) == [(off(60), a)], "the first note-off: the oldest note, untransposed"
    assert send(router, reader, off(60)) == [(off(72), b)], "the second: its own transpose, +12"
    assert zmop_notes(lib, 1) == []
    # the JACK output agrees
    lib.zmop_set_transpose_octave(1, 1)
    assert router.send(on(64)) == {"ch1": [on(76)]}
    lib.zmop_set_transpose_octave(1, 0)
    assert router.send(off(64)) == {"ch1": [off(76)]}
    reader.drain_records()


def test_poly_pressure_follows_its_notes_transpose_and_id(router, ch):
    lib, reader = ch
    lib.zmop_set_transpose_octave(1, 1)
    (_, a), = send(router, reader, on(60))
    lib.zmop_set_transpose_octave(1, 0)
    got = send(router, reader, bytes([KEY_PRESS | CHAN, 60, 77]), off(60))
    assert got == [(bytes([KEY_PRESS | CHAN, 72, 77]), a), (off(72), a)]
    router.rec.clear()
    router.send(on(61))
    router.send(bytes([KEY_PRESS | CHAN, 61, 50]))
    assert router.rec.midi["ch1"][-1][1] == bytes([KEY_PRESS | CHAN, 61, 50])
    lib.zmop_set_transpose_semitone(1, 2)
    router.send(bytes([KEY_PRESS | CHAN, 61, 51]))
    assert router.rec.midi["ch1"][-1][1] == bytes([KEY_PRESS | CHAN, 61, 51]), "the JACK output too"
    router.send(off(61))
    reader.drain_records()


def test_all_notes_off_from_the_ui_ends_every_sounding_note(router, ch):
    lib, reader = ch
    got = send(router, reader, on(60), on(60), on(62))
    ids = [i for _, i in got]
    assert len(set(ids)) == 3
    assert lib.zmip_send_all_notes_off(ZMIP_UI) == 1
    router.runner.run(2048)
    got = [(r.data, r.id) for r in reader.drain_records()]
    offs = [(d[1], i) for d, i in got if d[0] & 0xF0 == NOTE_OFF]
    assert sorted(offs) == sorted([(60, ids[0]), (60, ids[1]), (62, ids[2])]), \
        "one note-off per sounding note, each with its note's id"
    assert zmop_notes(lib, 1) == []


def test_all_notes_off_cc_forgets_the_channels_notes(router, ch):
    lib, reader = ch
    send(router, reader, on(60), on(61))
    send(router, reader, bytes([CC | CHAN, 123, 0]))
    assert zmop_notes(lib, 1) == [] and zmip_notes(lib, 0, CHAN) == []
    assert send(router, reader, off(60)) == [(off(60), 0)]


def test_the_active_chain_release_finds_the_note_by_its_id(router):
    lib = router.lib
    declare(lib)
    router.listen("ch0", "ch1")
    lib.zmop_set_midi_chan(0, 0)
    lib.zmop_set_midi_chan(1, 1)
    lib.set_active_chain(0)
    r0, r1 = RingReader(out_ring_address(lib, 0)), RingReader(out_ring_address(lib, 1))
    r0.attach()
    r1.attach()
    try:
        assert router.send(on(60, 0)) == {"ch0": [on(60, 0)]}
        lib.set_active_chain(1)
        assert router.send(on(60, 0)) == {"ch1": [on(60, 1)]}
        a = [r.id for r in r0.drain_records()]
        b = [r.id for r in r1.drain_records()]
        assert router.send(off(60, 0)) == {"ch0": [off(60, 0)]}, "the oldest note: chain 0's"
        assert router.send(off(60, 0)) == {"ch1": [off(60, 1)]}
        assert [r.id for r in r0.drain_records()] == a and [r.id for r in r1.drain_records()] == b
    finally:
        r0.detach()
        r1.detach()
        lib.set_active_chain(0)


def test_an_auto_mpe_device_learns_its_zones_from_its_mcm(router):
    """zmip_set_mpe_auto: the device's own MPE configuration messages set its zones (RPN 6 on channel 1: the lower
    zone's members, on 16: the upper's; a zone that overlaps shrinks the other), and its upper zone's events are
    marked in the rings then (its master channel 16)"""
    lib = router.lib
    router.listen("ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan_all(1)
    try:
        assert lib.zmip_set_mpe_zones(0, 15, 0) == 1 and lib.zmip_set_mpe_auto(0, 1) == 1
        assert lib.zmip_get_mpe_auto(0) == 1
        mcm = lambda ch, n: [bytes([CC | ch, 101, 0]), bytes([CC | ch, 100, 6]), bytes([CC | ch, 6, n])]
        router.send(*mcm(15, 15))
        assert lib.zmip_get_mpe_zones(0) == 0 | 15 << 8, "an upper zone of 15: the lower one gives way"
        router.send(*mcm(0, 7))
        assert lib.zmip_get_mpe_zones(0) == 7 | 7 << 8, "both zones: 7 + 7"
        router.send(*mcm(15, 0))
        assert lib.zmip_get_mpe_zones(0) == 7, "the upper zone ended"
        lib.zmip_set_mpe_auto(0, 0)
        router.send(*mcm(15, 15))
        assert lib.zmip_get_mpe_zones(0) == 7, "not learning: the zones as set"
        # a device's master channel 16 in its upper zone is marked in the ring
        lib.zmip_set_mpe_zones(0, 0, 15)
        reader = RingReader(out_ring_address(lib, 1))
        reader.attach()
        try:
            router.send(bytes([0xEF, 0, 0x50]))
            (r,) = reader.drain_records()
            assert r.flags & 0x03 == 0x03, "MPE | MASTER"
        finally:
            reader.detach()
    finally:
        lib.zmip_set_mpe_auto(0, 0)
        lib.zmip_set_mpe_zones(0, 0, 0)
        lib.zmip_set_flag_active_chain(0, 1)
        lib.zmop_reset_midi_chans(1)
