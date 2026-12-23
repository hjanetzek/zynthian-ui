"""The expander's input with note ids (the note-ids design §4.3, §5.1, step g5), offline: a router output ring (a
zynring v2 of zynring_midi records, written here as the router writes a chain zmop's) as the expander's input or
paired with its port; a cursor the producer's watchdog evicted taken up again; the upper MPE zone; master values
replayed onto notes that start later; and the stuck-note stress test of design R3 (random drops, delays, duplicates
and transpositions between the ring and the port: no voice is left held after all notes off and silence).

Frames: the offline renderer's cycles of N frames count from 0 (the records' frames are absolute)."""

import random

import pytest

from tests.native.zynmod.test_mpe import expander
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

N = 256
MPE, MASTER = zynmod.RING_MIDI_MPE, zynmod.RING_MIDI_MASTER


def rid(n):
    """A router note id (origin 2)"""
    return zynmod.ID_ROUTER << 28 | n


class Rig:
    """An offline renderer's expander fed from a MidiRing (and its offline port events), cycle by cycle"""

    def __init__(self, r, x, ring=None):
        self.r, self.x, self.ring = r, x, ring
        self.c = 0
        self.out = []

    def cycle(self, records=(), port=(), watchdog=True):
        """records: [(frame in the cycle, bytes, id, flags)] pushed into the ring before the cycle (the router runs
        first); port: [(frame in the cycle, bytes, id)] the expander's offline port events. Returns the output"""
        f0 = self.c * N
        for f, data, nid, flags in records:
            self.ring.push(f0 + f, bytes(data), id=nid, flags=flags)
        if self.ring is not None and watchdog:
            self.ring.watchdog()
        for f, data, nid in port:
            assert self.r.offline_expander_midi(self.x, f, bytes(data), id=nid) == 0
        assert self.r.offline_process(N) == 0
        out = [(f0 + f, d) for f, d in self.r.offline_expander_output(self.x)]
        self.out += out
        self.c += 1
        return out


def notes(out, key=None):
    """[(frame, on, member channel, key)] of the expander's note events (not the master channel's)"""
    res = []
    for f, d in out:
        if d[0] & 0xF0 in (0x80, 0x90) and d[0] & 0x0F and (key is None or d[1] == key):
            res.append((f, d[0] & 0xF0 == 0x90 and d[2] > 0, d[0] & 0x0F, d[1]))
    return res


@pytest.fixture
def ringed(offline):
    ring = zynmod.MidiRing.new()
    x = expander(offline, voices=4)
    offline.commit()
    yield offline, x, ring
    offline.set_expander_ring(x, None)
    assert ring.hdr.claimed == 0, "the cursor given back"


def test_the_ring_is_the_input_with_its_ids(ringed):
    """Two overlapping C4s with the router's ids, the second's note-off first: each note-off ends its own voice
    (by id: the oldest-of-key rule would end the first); the port's events that are the ring's are skipped (the
    zmop's port), other ones play (test_ring_mode_plays_the_ports_other_events_once)"""
    r, x, ring = ringed
    assert r.set_expander_ring(x, ring, zynmod.RING_INPUT) == 0
    assert ring.hdr.claimed == 1 and ring.hdr.live == 1
    rig = Rig(r, x, ring)
    rig.cycle()
    rig.cycle(records=[(10, b"\x90\x3c\x64", rid(1), 0), (50, b"\x90\x3c\x50", rid(2), 0)],
              port=[(10, b"\x90\x3c\x64", 0)])
    rig.cycle(records=[(20, b"\x80\x3c\x00", rid(2), 0)])
    rig.cycle(records=[(30, b"\x80\x3c\x00", rid(1), 0)])
    got = notes(rig.out)
    (fa, _, ca, _), (fb, _, cb, _) = [n for n in got if n[1]]
    assert (fa, fb) == (N + 10, N + 50) and ca != cb
    assert [(f, c) for f, on, c, _ in got if not on] == [(2 * N + 20, cb), (3 * N + 30, ca)]
    # (the port's C4 at 10 is the ring's first record: played once)
    info = r.expander_info(x)
    assert info["ring_mode"] == zynmod.RING_INPUT and info["ring_read"] == 4 and info["standins"] == 0


def test_a_record_of_an_earlier_cycle_is_at_frame_0_a_later_ones_wait(ringed):
    r, x, ring = ringed
    assert r.set_expander_ring(x, ring) == 0
    rig = Rig(r, x, ring)
    rig.cycle()
    ring.push(0 * N + 100, b"\x90\x3e\x64", id=rid(5))        # a cycle that already ran
    ring.push(3 * N + 7, b"\x90\x41\x64", id=rid(6))          # two cycles ahead
    rig.cycle()
    rig.cycle()
    rig.cycle()
    ons = [(f, k) for f, on, _, k in notes(rig.out) if on]
    assert ons == [(N, 0x3e), (3 * N + 7, 0x41)]
    assert r.expander_info(x)["ring_stale"] == 1


def test_an_evicted_cursor_is_taken_up_again(ringed):
    """The router's watchdog evicts a cursor that held records and released none for stall_cycles calls (the
    renderer stalled: here its cycles don't run); the renderer takes it up again at its next cycle (counted), from
    the write index: the notes written meanwhile are lost, the later ones arrive"""
    r, x, ring = ringed
    ring.hdr.stall_cycles = 4
    assert r.set_expander_ring(x, ring) == 0
    rig = Rig(r, x, ring)
    rig.cycle()
    ring.push(N + 5, b"\x90\x3c\x64", id=rid(1))
    for _ in range(4):
        ring.watchdog()                    # the producer's cycles while the renderer stalls
    assert ring.hdr.live == 0 and ring.hdr.evicted == 1
    rig.cycle(records=[(5, b"\x90\x40\x64", rid(2), 0)], watchdog=False)
    assert ring.hdr.live == 1 and r.expander_info(x)["ring_resumed"] == 1
    rig.cycle(records=[(5, b"\x90\x43\x64", rid(3), 0)])
    assert [k for _, on, _, k in notes(rig.out) if on] == [0x43], "resumed at the write index"


def test_pair_mode_takes_the_records_ids_for_the_ports_notes(ringed):
    """MIDI tools between the zmop and the expander: the port is the input; a note at its record's frame takes its id
    (a pass-through tool), one a cycle later the oldest record of its key within two periods (a delaying tool), a note
    a tool made gets a stand-in. So two overlapping same-key notes end on their own voices"""
    r, x, ring = ringed
    assert r.set_expander_ring(x, ring, zynmod.RING_PAIR) == 0
    rig = Rig(r, x, ring)
    rig.cycle()
    rig.cycle(records=[(10, b"\x90\x3c\x64", rid(1), 0), (40, b"\x90\x3c\x64", rid(2), 0)],
              port=[(10, b"\x90\x3c\x64", 0), (12, b"\x90\x48\x64", 0)])         # B delayed; an arpeggiator's 72
    rig.cycle(records=[(5, b"\x80\x3c\x00", rid(2), 0)],
              port=[(1, b"\x90\x3c\x64", 0), (5, b"\x80\x3c\x00", 0)])            # B arrives, then its note-off
    rig.cycle(records=[(9, b"\x80\x3c\x00", rid(1), 0)], port=[(9, b"\x80\x3c\x00", 0), (9, b"\x80\x48\x00", 0)])
    got = notes(rig.out, 0x3c)
    (fa, _, ca, _), (fb, _, cb, _) = [n for n in got if n[1]]
    assert (fa, fb) == (N + 10, 2 * N + 1) and ca != cb
    assert [(f, c) for f, on, c, _ in got if not on] == [(2 * N + 5, cb), (3 * N + 9, ca)]
    info = r.expander_info(x)
    assert info["paired"] == 4 and info["standins"] == 1 and info["ring_mode"] == zynmod.RING_PAIR


def test_the_upper_zone(offline):
    """MPE input on the upper zone (master channel 16, members 15 downwards): its master's bend goes to the synth's
    master channel (the expander's output is a lower zone) and to the voices' master part; the members' notes play
    on voices. Auto mode reads an MCM on channel 16; in ring mode the records' marks (the router's zones) say it"""
    x = expander(offline, voices=2, input="mpe_upper")
    offline.commit()
    rig = Rig(offline, x)
    rig.cycle()
    assert offline.expander_info(x)["input_mpe"] == 2
    out = rig.cycle(port=[(5, b"\x9e\x3c\x64", 0), (10, b"\xef\x00\x50", 0), (20, b"\xbe\x4a\x20", 0)])
    assert [(on, k) for _, on, _, k in notes(out)] == [(True, 0x3c)]
    assert (N + 10, b"\xe0\x00\x50") in out, "the upper master's bend: the synth's master channel"
    assert not any(d[0] == 0xE0 | c for _, d in out for c in range(1, 16) if d[1:] == b"\x00\x50")
    # auto: plain until an MCM on channel 16 (RPN 6: 7 members)
    y = expander(offline, voices=2)
    offline.commit()
    rig = Rig(offline, y)
    rig.cycle(port=[(1, b"\xbf\x65\x00", 0), (2, b"\xbf\x64\x06", 0), (3, b"\xbf\x06\x07", 0)])
    assert offline.expander_info(y)["input_mpe"] == 2
    rig.cycle(port=[(4, b"\xb0\x65\x00", 0), (5, b"\xb0\x64\x06", 0), (6, b"\xb0\x06\x07", 0)])
    assert offline.expander_info(y)["input_mpe"] == 3, "and an MCM on channel 1: both zones (7 + 7 members)"


def test_the_upper_zone_from_the_rings_marks(offline):
    ring = zynmod.MidiRing.new()
    x = expander(offline, voices=2)
    offline.commit()
    assert offline.set_expander_ring(x, ring) == 0
    rig = Rig(offline, x, ring)
    rig.cycle()
    out = rig.cycle(records=[(5, b"\x9e\x3c\x64", rid(1), MPE), (10, b"\xef\x00\x50", 0, MPE | MASTER)])
    assert offline.expander_info(x)["input_mpe"] & 2
    assert (N + 10, b"\xe0\x00\x50") in out
    offline.set_expander_ring(x, None)


def test_master_values_are_replayed_onto_notes_that_start_later(offline):
    """A master bend and pressure (lower zone) before any note: a note that starts later has them in its voice's bend
    and pressure outputs from its first frame (as omx-clap replays them), not the rest values"""
    x = expander(offline, voices=2, input="mpe")
    z = offline.add_zm("Note")
    offline.set_zm_expander(z, x)
    bend = offline.add_zm_source(z, "bend")
    press = offline.add_zm_source(z, "pressure")
    for s in (bend, press):
        assert offline.offline_capture_voices(s) == 0
    offline.commit()
    rig = Rig(offline, x)
    rig.cycle()
    rig.cycle(port=[(5, b"\xe0\x7f\x7f", 0), (6, b"\xd0\x40", 0)])          # full up (2 of 48), pressure 64
    rig.cycle(port=[(100, b"\x91\x3c\x64", 0)])
    vb = [offline.offline_voice_values(bend, v, N) for v in range(2)]
    vp = [offline.offline_voice_values(press, v, N) for v in range(2)]
    v = next(i for i in range(2) if vb[i][100] == vb[i][100] and vp[i][100] > 0.0)
    assert vb[v][100] == pytest.approx(8191 / 8192 * 2 / 48, abs=1e-6)
    assert vp[v][100] == pytest.approx(64 / 127, abs=1e-6)


def test_no_voice_is_held_after_all_notes_off_whatever_the_tools_did(offline):
    """Design R3, the stuck-note stress test: a random stream of notes (the router's ids, same keys overlapping) into
    the ring; the port gets it through a "tool" that drops, delays (up to a period), duplicates and transposes events
    at random. Pair mode and ring mode, 4 voices, sustain pedal included. After CC 123 and a period of silence, no
    voice is held or sustained"""
    for mode in (zynmod.RING_INPUT, zynmod.RING_PAIR):
        for seed in range(6):
            rng = random.Random(seed)
            ring = zynmod.MidiRing.new()
            x = expander(offline, voices=4, repeat=seed % 2)
            offline.commit()
            assert offline.set_expander_ring(x, ring, mode) == 0
            rig = Rig(offline, x, ring)
            held = {}
            nid = 0
            late = []
            for c in range(60):
                recs, port = [], [(f - N, d, 0) for f, d in late if f >= N] + [(f, d, 0) for f, d in late if f < N]
                late = []
                for f in sorted(rng.randrange(N) for _ in range(rng.randrange(6))):
                    key = rng.choice((60, 62, 64))
                    kind = rng.random()
                    if kind < 0.45:
                        nid += 1
                        held.setdefault(key, []).append(rid(nid))
                        data, i = bytes([0x90, key, 100]), rid(nid)
                    elif kind < 0.9:
                        i = held[key].pop(0) if held.get(key) else 0
                        data = bytes([0x80, key, 0])
                    else:
                        data, i = bytes([0xB0, 64, rng.choice((0, 127))]), 0
                    recs.append((f, data, i, 0))
                    # the tool
                    t = rng.random()
                    if t < 0.1:
                        continue                                   # dropped
                    if t < 0.2 and data[0] & 0xF0 in (0x80, 0x90):
                        data = bytes([data[0], data[1] + 12, data[2]])   # transposed
                    if t < 0.3:
                        late.append((f + rng.randrange(1, N), data))     # delayed
                        continue
                    port.append((f, data, 0))
                    if t > 0.95:
                        port.append((f, data, 0))                  # duplicated
                port.sort(key=lambda e: e[0])
                rig.cycle(records=recs, port=port if mode == zynmod.RING_PAIR else ())
            rig.cycle(records=[(0, b"\xb0\x40\x00", 0, 0), (1, b"\xb0\x7b\x00", 0, 0)],
                      port=[(0, b"\xb0\x40\x00", 0), (1, b"\xb0\x7b\x00", 0)] if mode == zynmod.RING_PAIR else ())
            rig.cycle()
            info = offline.expander_info(x)
            assert all(s in (0, 3) for s in info["voice_state"]), (mode, seed, info["voice_state"])
            sounding = {}
            for f, on, ch, key in notes(rig.out):
                sounding[ch] = key if on else None
            assert not any(v is not None for v in sounding.values()), (mode, seed, sounding)
            offline.set_expander_ring(x, None)
            offline.remove_expander(x)
            offline.commit()


def test_a_sources_repeated_key_override(offline):
    """zynmod_set_source_repeat: a device's override of the chain's "Repeated key" by the ring record's zmip: the chain
    says new voice, device 3 retriggers (one voice for its key twice), device 4 follows the chain (two voices)"""
    ring = zynmod.MidiRing.new()
    x = expander(offline, voices=4)
    offline.commit()
    assert offline.set_expander_ring(x, ring) == 0
    offline.set_source_repeat(3, "retrigger")
    try:
        assert offline.get_source_repeat(3) == 2 and offline.get_source_repeat(4) == 0
        rig = Rig(offline, x, ring)
        rig.cycle()
        f0 = rig.c * N
        ring.push(f0 + 5, b"\x90\x3c\x64", id=rid(1), zmip=3)
        ring.push(f0 + 6, b"\x90\x3c\x64", id=rid(2), zmip=3)
        ring.push(f0 + 7, b"\x90\x40\x64", id=rid(3), zmip=4)
        ring.push(f0 + 8, b"\x90\x40\x64", id=rid(4), zmip=4)
        ring.watchdog()
        assert offline.offline_process(N) == 0
        out = offline.offline_expander_output(x)
        on60 = [d for _, d in out if d[0] & 0xF0 == 0x90 and d[1] == 0x3c and d[2]]
        on64 = [d for _, d in out if d[0] & 0xF0 == 0x90 and d[1] == 0x40 and d[2]]
        assert len({d[0] & 0x0F for d in on60}) == 1, "retrigger: the key's one voice restarts"
        assert len({d[0] & 0x0F for d in on64}) == 2, "the chain's option: a new voice"
    finally:
        offline.set_source_repeat(3, "chain")
        offline.set_expander_ring(x, None)


def test_ring_mode_plays_the_ports_other_events_once(ringed):
    """Ring-input mode: the port has the zmop's events (the ring's, each skipped once: same frame and bytes) and
    another source's (played, a note with a stand-in); merged by frame"""
    r, x, ring = ringed
    assert r.set_expander_ring(x, ring) == 0
    rig = Rig(r, x, ring)
    rig.cycle()
    out = rig.cycle(records=[(5, b"\x90\x3c\x64", rid(1), 0), (9, b"\x90\x3c\x64", rid(2), 0)],
                    port=[(5, b"\x90\x3c\x64", 0), (7, b"\x90\x40\x50", 0), (9, b"\x90\x3c\x64", 0)])
    ons = [(f, k) for f, on, _, k in notes(out) if on]
    assert ons == [(N + 5, 0x3c), (N + 7, 0x40), (N + 9, 0x3c)], "two C4s (the ring's, once each), the other E4"
    info = r.expander_info(x)
    assert info["port_extra"] == 1 and info["standins"] == 1
    out = rig.cycle(records=[(3, b"\x80\x3c\x00", rid(1), 0), (4, b"\x80\x3c\x00", rid(2), 0)],
                    port=[(3, b"\x80\x3c\x00", 0), (4, b"\x80\x3c\x00", 0), (6, b"\x80\x40\x00", 0)])
    assert len([1 for _, on, _, _ in notes(out) if not on]) == 3
