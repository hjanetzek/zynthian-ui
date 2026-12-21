"""The MIDI note's incoming expression outputs (docs/modulation.md "MIDI note: the incoming expression"):
the Python model (mono: the channel's bend, CC74 and pressure, CC 121; per voice: the expander's
"expr" events, ExpanderInput plain and MPE), the engine's names and MIDI path, the manager: a new
binding's reduction (bend last, pressure max, timbre mean), refused onto the same chain's MPE targets
(the synth's own routing) and left out when stored, allowed onto other targets."""

import pytest

from tests.unit.test_modulation import mod
from tests.unit.test_modulation_renderer_ring import ctl
from tests.unit.test_mpe_expander import chains, renderer, setup_poly  # noqa: F401 (fixtures)
from tests.unit.test_modulation_renderer_zm import world, graph, manager  # noqa: F401 (fixtures)
from tests.unit.test_zm_modulators import mod_chain as zm_mod_chain, zm_proc
from zyngine import zynmod_modulators as zm


def test_mono_model_follows_the_channel():
    n = zm.NoteModel()
    assert (n.value("bend", 0), n.value("timbre", 0), n.value("pressure", 0)) == (0.0, 64 / 127, 0.0)
    n.bend(16383, 0)
    n.timbre(100, 0)
    n.pressure(90, 0)
    assert n.value("bend", 0) == (16383 - 8192) / 8192 and n.value("timbre", 0) == 100 / 127
    assert n.value("pressure", 0) == 90 / 127 and n.value("aftertouch", 0) == 90 / 127
    n.note_on(60, 100, 0)
    n.pressure(20, 0, note=60)                      # poly pressure: aftertouch only
    assert n.value("pressure", 0) == 90 / 127 and n.value("aftertouch", 0) == 20 / 127
    n.bend(0, 0)
    assert n.value("bend", 0) == -1.0
    n.reset_controllers(0)
    assert (n.value("bend", 0), n.value("timbre", 0), n.value("pressure", 0)) == (0.0, 64 / 127, 0.0)
    assert n.is_bipolar("bend") and not n.is_bipolar("timbre") and not n.is_bipolar("pressure")


def feed(inp, model, *msgs):
    for m in msgs:
        for ev in inp.event(bytes(m)):
            model.voice_event(ev, 0.0)


def test_per_voice_plain_input():
    inp = zm.ExpanderInput(4)
    n = zm.NoteModel(zm.PolyAllocator(4))
    feed(inp, n, b"\xe1\x00\x60", b"\xb1\x4a\x10", b"\x90\x3c\x64", b"\x91\x40\x64", b"\xd1\x30")
    # voice 0 plays channel 1's note: rest; voice 1 channel 2's: its bend (taken at the note on), CC74, pressure
    assert (n.value("bend", 0, 0), n.value("timbre", 0, 0), n.value("pressure", 0, 0)) == (0.0, 64 / 127, 0.0)
    assert n.value("bend", 0, 1) == pytest.approx(((0x60 << 7) - 8192) / 8192)
    assert n.value("timbre", 0, 1) == 0x10 / 127 and n.value("pressure", 0, 1) == 0x30 / 127
    # a released voice keeps its values (its tail); a new note takes its channel's
    feed(inp, n, b"\x81\x40\x00", b"\xd1\x00")
    assert n.value("pressure", 0, 1) == 0x30 / 127


def test_per_voice_mpe_input_master_adds():
    inp = zm.ExpanderInput(2, mpe=True)
    n = zm.NoteModel(zm.PolyAllocator(2))
    feed(inp, n, b"\xe1\x00\x50", b"\x91\x3c\x64", b"\xe0\x00\x60", b"\xd0\x20", b"\xb0\x4a\x50", b"\xd1\x40")
    member = (0x50 << 7) - 8192
    assert n.value("bend", 0, 0) == pytest.approx((member / 8192 * 48 + ((0x60 << 7) - 8192) / 8192 * 2) / 48)
    assert n.value("pressure", 0, 0) == pytest.approx(0x40 / 127 + 0x20 / 127)
    assert n.value("timbre", 0, 0) == pytest.approx(64 / 127 + (0x50 - 64) / 127)
    # the master reaches the idle voice too (for its next note)
    assert n.value("pressure", 0, 1) == pytest.approx(0x20 / 127)
    # an RPN 0 on a member: its bend range (+-1: that range)
    feed(inp, n, b"\xb2\x65\x00", b"\xb2\x64\x00", b"\xb2\x06\x0c", b"\xe2\x00\x48", b"\x92\x40\x64")
    assert inp.bend_range[2] == 12.0
    assert n.value("bend", 0, 1) == pytest.approx(1024 / 8192 + ((0x60 << 7) - 8192) / 8192 * 2 / 48)


def test_engine_names_and_midi_path(world, manager):
    chain = zm_mod_chain(midi_chan=0)
    zm_proc(world, "Note", 61, chain)
    for o in ("bend", "timbre", "pressure"):
        assert manager.get_source(f"zm:61:{o}") is not None
    assert manager.get_source("zm:61:bend").name.endswith(": pitch bend")
    assert manager.get_source("zm:61:timbre").name.endswith(": timbre (CC74)")
    assert manager.get_source("zm:61:bend").bipolar and not manager.get_source("zm:61:pressure").bipolar
    manager.midi_event(0, 0xE, 0, 0x7F, 0x7F)
    manager.midi_event(0, 0xB, 0, 74, 100)
    manager.midi_event(0, 0xD, 0, 50, 0)
    assert manager.get_source("zm:61:bend").get_value(0) == (16383 - 8192) / 8192
    assert manager.get_source("zm:61:timbre").get_value(0) == 100 / 127
    assert manager.get_source("zm:61:pressure").get_value(0) == 50 / 127
    manager.midi_event(0, 0xB, 0, 121, 0)
    assert manager.get_source("zm:61:bend").get_value(0) == 0.0
    manager.midi_event(1, 0xE, 1, 0, 0)            # another channel: not the chain's
    assert manager.get_source("zm:61:bend").get_value(0) == 0.0


def test_bindings_reductions_and_the_synths_own_routing(world, manager, renderer, chains):
    inst, mc = chains
    lfo, rnd, note, cc = setup_poly(world, manager, chains)
    synth = world.chain_manager.processors[2]
    # onto the same chain's MPE targets: refused (the synth gets them already)
    for o in ("bend", "timbre", "pressure"):
        assert manager.add_binding(f"zm:{note.id}:{o}", manager.mpe_target(synth.id, "pitch")) is None
        assert "own MPE routing" in manager.last_refusal
    # the note's other outputs and other modulators still go there
    assert manager.add_binding(f"zm:{note.id}:keytrack", manager.mpe_target(synth.id, "timbre")) is not None
    # onto other targets, with the reductions by output
    b = {o: manager.add_binding(f"zm:{note.id}:{o}", ctl(world, pid, t))
         for o, pid, t in (("bend", 2, "cutoff"), ("pressure", 2, "res"), ("timbre", 4, "mix"))}
    assert {o: x.reduce for o, x in b.items()} == {"bend": "last", "pressure": "max", "timbre": "mean"}
    for x in b.values():
        assert manager.binding_path(x)[1] != ""
    # an LFO's binding stays "last"
    assert manager.add_binding(f"zm:{lfo.id}:out", ctl(world, 4, "mix")).reduce == "last"
    # a modulation chain's MIDI note onto the synth's MPE target: a global offset, allowed
    mnote = zm_proc(world, "Note", 70, mc)
    manager.poly_changed()
    assert manager.add_binding(f"zm:{mnote.id}:pressure", manager.mpe_target(synth.id, "pressure")) is not None
    # stored (an older snapshot): left out of the renderer with the reason
    stored = mod().ModulationBinding(f"zm:{note.id}:pressure", synth.id, "mpe:pressure", 0.5)
    manager._set_bindings(manager.bindings + (stored,))
    key = (stored.source_id, stored.proc_id, stored.symbol)
    assert key not in manager._r_bindings
    path = manager.binding_path(stored)
    assert path[1] == "" and "own MPE routing" in path[2]
