"""N3 (zynthian-stuff research/2026-12-22-note-ids-design.md "N3"), offline: the expander's note ring (the CLAP output
mode: a memfd zynring of zynring_midi records for clapjack, zynmod_note_ring_create /
zynmod_expander_set_note_ring) and its input's expression records:

- with a live reader on the ring, the expander writes its notes (copies of the port's), its voices' expression as UMP
  records (per-note pitch bend over +-48 semitones, poly pressure, per-note controller 74) and its per-voice
  parameter targets as PARAM records, by note id, each after its note on; its port keeps the notes but no per-voice
  expression;
- without a reader (clapjack not attached, or evicted) it plays MPE on its port, and a reader attaching later gets
  every value anew;
- ring input: a note's expression records (a producer such as Anton) move the voice of their id as MPE member
  channel expression does; records for unknown ids are skipped and counted, PARAM records left alone;
- the ring between two processes: a memfd passed to a reader process (clapjack's --notes-fd) or opened by it through
  /proc/PID/fd/N (its "notes attach PATH"), records read there as written."""

import json
import os
import subprocess
import sys
import textwrap

import pytest

from tests.native.zynmod.conftest import linear_map
from tests.native.zynmod.test_mpe import expander, run
from tests.native.zynmod.test_note_id_input import Rig, notes, rid
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native]

UMP, PARAM, STANDIN = zynmod.RING_MIDI_UMP, zynmod.RING_MIDI_PARAM, zynmod.RING_MIDI_STANDIN
PITCH, PRESSURE, TIMBRE = zynmod.EXPR_PITCH, zynmod.EXPR_PRESSURE, zynmod.EXPR_TIMBRE
UI = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def gate_rig(r, x, param_id=0x1234):
    """A MIDI note modulator per voice; its gate => MPE pitch (+6 semitones), MPE pressure (+0.2) and a per-voice
    parameter (0..10, base 2: +3 while the gate is open)"""
    z = r.add_zm("Note")
    r.set_zm_expander(z, x)
    gate = r.add_zm_source(z, "gate")
    t = r.add_mpe_target(x, zynmod.MPE_PITCH, 0, linear_map(-12.0, 12.0), 0.0)
    tp = r.add_mpe_target(x, zynmod.MPE_PRESSURE, 0, linear_map(0.0, 1.0), 0.0)
    tq = r.add_mpe_param_target(x, param_id, linear_map(0.0, 10.0), 2.0)
    assert min(t, tp, tq) >= 0
    assert r.add_mpe_param_target(x, param_id, linear_map(0.0, 10.0), 2.0) == -3, "one target per parameter"
    for target, depth in ((t, 0.25), (tp, 0.2), (tq, 0.3)):
        assert r.add_binding(gate, target, depth) >= 0
    r.commit()
    return tq


@pytest.fixture
def note_ring(offline):
    """A note ring (a memfd) mapped here as clapjack maps it, and the expander writing it"""
    fd = offline.note_ring_create()
    assert fd >= 0
    ring = zynmod.NoteRing.map(fd)
    assert ring.hdr.capacity == zynmod.NOTE_RING_SIZE and ring.hdr.version == 2
    yield fd, ring
    os.close(fd)


def expr_of(rec):
    """An expression record's (kind, note, value)"""
    return zynmod.ump_expr_decode(rec[6])


def test_the_clap_output_mode_writes_notes_expression_and_params(offline, note_ring):
    r = offline
    fd, ring = note_ring
    c = ring.claim()
    x = expander(r, voices=4, step=64)
    gate_rig(r, x)
    assert r.set_expander_note_ring(x, fd) == 0
    events = {10: [b"\x90\x3c\x64"], 20: [b"\x90\x40\x50"], 300: [b"\x80\x3c\x00"]}
    out, _ = run(r, x, 2, events=events)
    recs = ring.records(c)
    info = r.expander_info(x)
    assert info["note_ring"] == 1 and info["note_ring_live"] == 1
    # the notes: copies of the port's (member channels 2 and 3), with the voices' ids (stand-ins: no id came)
    port_notes = [(f, d) for f, d in out if d[0] & 0xE0 == 0x80]
    ring_notes = [(f, d, i) for f, i, _, fl, _, _, d in recs if not fl & (UMP | PARAM)]
    assert [(f, d) for f, d, _ in ring_notes] == port_notes
    on60, on64, off60 = ring_notes
    assert on60[2] >> 28 == zynmod.ID_EXPANDER and on60[2] != on64[2] and off60[2] == on60[2]
    assert all(fl & STANDIN for _, _, _, fl, _, _, d in recs if not fl & (UMP | PARAM))
    # no per-voice expression on the port: no bends, channel pressure or CC74 on the member channels
    assert not [d for _, d in out if d[0] & 0x0F and (d[0] & 0xF0 in (0xE0, 0xD0) or d[:2] == bytes([d[0], 74]))]
    # each note's expression and its PARAM right after its note on, at its frame, by its id, the key its UMP note
    i60 = recs.index(next(rr for rr in recs if rr[1] == on60[2]))
    after = [rr for rr in recs[i60 + 1:i60 + 5]]
    assert all(rr[0] == 10 and rr[1] == on60[2] for rr in after)
    got = {}
    for rr in after:
        if rr[3] & UMP:
            kind, note, value = expr_of(rr)
            assert note == 60 and rr[5] == 60 and rr[4] == 1
            got[kind] = value
        else:
            assert rr[3] & PARAM
            got["param"] = zynmod.param_decode(rr[6])
    assert got[PITCH] == pytest.approx(6.0, abs=1e-6)
    assert got[PRESSURE] == pytest.approx(0.2, abs=1e-6)
    assert got[TIMBRE] == pytest.approx(64 / 127, abs=1e-6)
    assert got["param"][0] == 0x1234 and got["param"][1] == pytest.approx(3.0, abs=1e-5)
    # the note off: its gate closed, pitch and pressure back (the voice releases: still its id), PARAM 0
    late = [rr for rr in recs if rr[0] >= 300 and rr[1] == on60[2] and rr[3] & (UMP | PARAM)]
    vals = {expr_of(rr)[0] if rr[3] & UMP else "param": (expr_of(rr)[2] if rr[3] & UMP else zynmod.param_decode(rr[6])[1])
            for rr in late}
    assert vals[PITCH] == pytest.approx(0.0, abs=1e-6) and vals["param"] == pytest.approx(0.0, abs=1e-6)
    # nothing more while the values hold
    assert sum(1 for rr in recs if rr[1] == on64[2] and rr[3] & UMP) == 3
    assert info["ring_notes_out"] == 3 and info["ring_params_out"] >= 3 and info["ring_dropped"] == 0
    assert info["ring_expr_out"] == sum(1 for rr in recs if rr[3] & UMP)
    ring.unclaim(c)


def test_without_a_reader_the_port_plays_mpe_and_a_reader_gets_every_value(offline, note_ring):
    r = offline
    fd, ring = note_ring
    x = expander(r, voices=4, step=64)
    gate_rig(r, x)
    assert r.set_expander_note_ring(x, fd) == 0
    out, _ = run(r, x, 1, events={10: [b"\x90\x3c\x64"]})
    assert r.expander_info(x)["note_ring_live"] == 0
    assert any(d[0] == 0xE1 for _, d in out), "MPE pitch on the port"
    assert ring.hdr.write == 0, "nothing written without a reader"
    # clapjack attaches: from its first cycle the values come as records (sent anew), not on the port
    c = ring.claim()
    out, _ = run(r, x, 1)
    recs = ring.records(c)
    assert not any(d[0] == 0xE1 for _, d in out)
    kinds = {expr_of(rr)[0] for rr in recs if rr[3] & UMP}
    assert kinds == {PITCH, PRESSURE, TIMBRE}
    assert any(rr[3] & PARAM for rr in recs)
    # (the note on came before the reader: its records address an id the reader doesn't know, it skips them)
    # evicted by the producer's watchdog (the reader stopped): MPE on the port again
    ring.hdr.stall_cycles = 2
    run(r, x, 1, events={5: [b"\x90\x40\x64"]})
    run(r, x, 3)
    assert ring.hdr.live == 0 and r.expander_info(x)["note_ring_live"] == 0
    out, _ = run(r, x, 1, events={5: [b"\x90\x43\x64"]})
    assert any(d[0] & 0xF0 == 0xE0 and d[0] & 0x0F for _, d in out)
    r.set_expander_note_ring(x, -1)
    assert r.expander_info(x)["note_ring"] == 0


def test_the_expanders_end_ends_its_notes_in_the_ring(offline, note_ring):
    """The expander removed (the chain's per-note modulation off): its sounding notes' offs also in the ring (clapjack
    still reads it until it detaches), with their ids"""
    r = offline
    fd, ring = note_ring
    c = ring.claim()
    x = expander(r, voices=4)
    r.commit()
    assert r.set_expander_note_ring(x, fd) == 0
    run(r, x, 1, events={10: [b"\x90\x3c\x64"], 11: [b"\x90\x40\x64"]})
    ons = {d[1]: i for _, i, _, fl, _, _, d in ring.records(c) if d[0] & 0xF0 == 0x90}
    r.remove_expander(x)
    r.commit()
    assert r.offline_process(512) == 0
    offs = {d[1]: i for _, i, _, fl, _, _, d in ring.records(c) if d[0] & 0xF0 == 0x80}
    assert offs == ons


def test_ring_input_takes_a_notes_expression_records(offline):
    """A producer's expression records (Anton, the router later) by id: the voice of the id follows them as a member
    channel's expression (here an MPE synth's output: pitch as the member's bend over 48, pressure, CC74); records of
    one frame in ring order (the note on first); an unknown id skipped and counted; a PARAM record left alone"""
    r = offline
    ring = zynmod.MidiRing.new()
    x = expander(r, voices=4, step=64)
    r.commit()
    assert r.set_expander_ring(x, ring, zynmod.RING_INPUT) == 0
    rig = Rig(r, x, ring)
    rig.cycle()
    rig.cycle(records=[(10, b"\x90\x3c\x64", rid(1), 0), (10, zynmod.ump_expr(PITCH, 60, 7.0), rid(1), UMP),
                       (40, zynmod.ump_expr(PRESSURE, 60, 0.5), rid(1), UMP),
                       (50, zynmod.ump_expr(TIMBRE, 60, 100 / 127), rid(1), UMP),
                       (60, zynmod.ump_expr(PITCH, 61, 3.0), rid(9), UMP),
                       (70, b"\x34\x12\x00\x00\x00\x00\x40\x40", rid(1), PARAM)])
    out = [(f - 256, d) for f, d in rig.out if f >= 256]
    bend = next(d for f, d in out if f == 10 and d[0] == 0xE1)
    assert ((bend[1] | bend[2] << 7) - 8192) / 8192 * 48 == pytest.approx(7.0, abs=48 / 8192)
    assert (40, b"\xd1\x40\x00") in out
    assert (50, b"\xb1\x4a\x64") in out
    info = r.expander_info(x)
    assert info["expr_in"] == 4 and info["expr_unknown"] == 1 and info["params_in"] == 1
    # (the record at the note on's frame came after it: it found the voice)
    assert [k for _, on, _, k in notes(rig.out) if on] == [60]
    r.set_expander_ring(x, None)


def test_ring_input_takes_a_ports_poly_pressure_as_its_pressure_records_copy(offline):
    """A producer with a JACK port of MIDI 1.0 beside its ring (Anton, API 28): a note's pressure is a UMP record on
    the ring and a poly pressure on the port, at one frame. The port's poly pressure of the record's frame and key
    (the UMP's note) is its copy, skipped (port_extra 0): the voice gets the record's pressure once; a port poly
    pressure without a record (another frame) plays as before"""
    r = offline
    ring = zynmod.MidiRing.new()
    x = expander(r, voices=4, step=64)
    r.commit()
    assert r.set_expander_ring(x, ring, zynmod.RING_INPUT) == 0
    rig = Rig(r, x, ring)
    rig.cycle()
    rig.cycle(records=[(10, b"\x90\x3c\x64", rid(1), 0), (40, zynmod.ump_expr(PRESSURE, 60, 0.4), rid(1), UMP)],
              port=[(10, b"\x90\x3c\x64", 0), (40, b"\xa0\x3c\x33", 0)])
    info = r.expander_info(x)
    assert info["expr_in"] == 1 and info["expr_unknown"] == 0 and info["port_extra"] == 0, info
    out = [(f - 256, d) for f, d in rig.out if f >= 256]
    # (the voice's values before its note on, then the record's pressure once)
    assert [(f, bytes(d[:2])) for f, d in out if d[0] & 0xF0 == 0xD0 and f > 10] == [(40, b"\xd1\x33")], \
        ("the pressure once", out)
    # (a poly pressure of the port alone: no record at its frame)
    rig.cycle(port=[(20, b"\xa0\x3c\x10", 0)])
    assert r.expander_info(x)["port_extra"] == 1
    r.set_expander_ring(x, None)


READER = textwrap.dedent("""
    import json, os, sys, time
    sys.path.insert(0, sys.argv[1])
    from zynlibs.zynmod import zynmod
    how, arg = sys.argv[2], sys.argv[3]
    if how == "fd":
        fd = int(arg)
    else:
        fd = os.open(arg, os.O_RDWR | os.O_CLOEXEC)
    ring = zynmod.NoteRing.map(fd)
    os.close(fd)
    c = ring.claim()
    print("ready", c, flush=True)
    sys.stdin.readline()
    recs = ring.records(c)
    ring.unclaim(c)
    print(json.dumps([[f, i, fl, d.hex()] for f, i, _, fl, _, _, d in recs]), flush=True)
""")


@pytest.mark.parametrize("how", ["fd", "proc"])
def test_the_ring_between_two_processes(offline, how):
    """The writer here, a reader in another process (as clapjack): a memfd it inherits (--notes-fd), or one it opens
    through /proc/PID/fd/N ("notes attach PATH"; the fd closed here once it has it); it claims a cursor, the expander
    sees it live and writes; the reader gets the notes and expression records in order"""
    r = offline
    fd = r.note_ring_create()
    assert fd >= 0
    proc = subprocess.Popen([sys.executable, "-c", READER, UI, how,
                             str(fd) if how == "fd" else f"/proc/{os.getpid()}/fd/{fd}"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                            pass_fds=(fd,) if how == "fd" else ())
    try:
        assert proc.stdout.readline().split()[0] == "ready"
        x = expander(r, voices=2, step=64)
        gate_rig(r, x)
        assert r.set_expander_note_ring(x, fd) == 0
        os.close(fd)
        run(r, x, 2, events={10: [b"\x90\x3c\x64"], 600: [b"\x80\x3c\x00"]})
        assert r.expander_info(x)["note_ring_live"] == 1
        proc.stdin.write("go\n")
        proc.stdin.flush()
        recs = json.loads(proc.stdout.readline())
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
    assert proc.returncode == 0
    kinds = [("note" if not fl & (UMP | PARAM) else "ump" if fl & UMP else "param") for _, _, fl, _ in recs]
    assert kinds[0] == "note" and bytes.fromhex(recs[0][3]) == b"\x91\x3c\x64"
    assert set(kinds[1:4]) == {"ump"} and kinds[4] == "param"
    assert any(k == "note" and bytes.fromhex(d)[0] == 0x81 for k, (_, _, _, d) in zip(kinds, recs))
    assert {i for _, i, _, _ in recs} == {recs[0][1]}
