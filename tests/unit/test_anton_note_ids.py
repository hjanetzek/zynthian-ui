"""Anton's note ids, zynthian's side (N1z: anton-ctrl docs/note-ids-plan.md, API 22; docs/anton-engine.md "Note
ids"), with fakes:

- the engine gives its slot's note ring to Anton (anton_source_note_rings) once its slot is taken, offers it to the
  readers only once Anton has it, re-sends it with the input ring zynautoconnect asks for (N2), detaches it before
  the source ends; the ring is the runtime's, one per slot, made once and kept;
- no ring for the router's chain return while the port map sends outputs to other chains by their own ports (the
  chain return's port also carries those);
- zynautoconnect: Anton as a MIDI-only chain's last tool gives its ring to the router's chain return
  (zmip_set_chain_ring), as its first tool gets the chain's zmop ring as its input ring; not as the last tool, or
  with another tool beside it in the slot: none;
- the modulation manager: an instrument chain's expander reads Anton's ring (ring input) when Anton is the chain's
  last MIDI tool, the chain's zmop ring paired with its port otherwise; it hears when a tool's ring comes."""

import ctypes
import threading
from types import SimpleNamespace

import pytest

from zynautoconnect import zynthian_autoconnect as zac
from tests.unit.test_anton_engine import lib, add_processor, drain_worker, el  # noqa: F401 (the fixture)
from tests.unit.test_note_ids_phase3 import Chain, Proc, stage_env  # noqa: F401 (the fixture)
from zynlibs.zynmod import zynmod


def give_note_rings(ze):
    """The fake wrapper takes rings as libanton does (zynring_check), records the calls"""
    ze.note_ring_calls = []

    def source_note_rings(slot, out_ring=None, in_ring=None):
        if out_ring is not None:
            hdr = zynmod.RingHeader.from_address(out_ring)
            assert (hdr.magic, hdr.version, hdr.record_size) == (zynmod.RING_MAGIC, 2, 32)
            assert hdr.capacity and not hdr.capacity & (hdr.capacity - 1)
        ze.note_ring_calls.append((slot, out_ring, in_ring, threading.current_thread().name))
        return 0
    ze.source_note_rings = source_note_rings


@pytest.fixture
def anton(lib, monkeypatch):  # noqa: F811
    """An engine whose fake library takes note rings; zynautoconnect's MIDI requests counted"""
    requests = []
    import zynautoconnect
    monkeypatch.setattr(zynautoconnect, "request_midi_connect", lambda fast=False: requests.append(fast))
    from zyngine import zynthian_anton_runtime as rtmod
    original = rtmod.load_wrapper

    def load(path):
        ze = original(path)
        give_note_rings(ze)
        return ze
    monkeypatch.setattr(rtmod, "load_wrapper", load)
    lib["requests"] = requests
    return lib


def test_the_slots_ring_goes_to_anton_on_the_worker_and_then_to_the_readers(anton):
    engine = anton["make"]("anton-03")
    drain_worker()
    ze = anton["ze"]
    runtime = engine.lib
    ring = runtime.note_ring(engine.lib_slot)
    assert ze.note_ring_calls == [(2, ctypes.addressof(ring), None, ze.note_ring_calls[0][3])]
    assert ze.note_ring_calls[0][3] != threading.current_thread().name, "on the worker, not the caller's thread"
    assert engine.output_ring() == ctypes.addressof(ring)
    assert anton["requests"], "autoconnect asked to hand the ring to its readers"
    assert runtime.note_ring(engine.lib_slot) is ring, "one ring per slot"


def test_no_ring_for_the_readers_before_anton_has_it(lib):  # noqa: F811
    """A library refusing the ring (or without the call): no reader reads a ring Anton doesn't write"""
    engine = lib["make"]("anton-01")
    drain_worker()
    assert not hasattr(lib["ze"], "source_note_rings")
    assert engine.output_ring() is None and engine.chain_return_ring() is None


def test_the_input_ring_is_sent_with_the_output_ring_and_detached_at_the_end(anton):
    engine = anton["make"]("anton-01")
    drain_worker()
    ze = anton["ze"]
    out = engine.output_ring()
    engine.set_input_ring(0x7F000004)
    engine.set_input_ring(0x7F000004)       # (no change: no call)
    drain_worker()
    assert [c[:3] for c in ze.note_ring_calls] == [(0, out, None), (0, out, 0x7F000004)]
    engine.stop()
    assert [c[:3] for c in ze.note_ring_calls][-1] == (0, None, None), "detached before the source ends"
    assert engine.output_ring() is None
    assert out in [ctypes.addressof(r) for r in engine_runtime_rings()], "the ring is kept"


def engine_runtime_rings():
    from zyngine import zynthian_anton_runtime as rtmod
    return list(rtmod.current_runtime().note_rings.values())


def test_an_input_ring_asked_for_before_the_first_attach_isnt_lost(anton):
    engine = anton["make"]("anton-01")
    engine.set_input_ring(0x7F000002)
    drain_worker()
    assert anton["ze"].note_ring_calls[-1][2] == 0x7F000002


def test_outputs_to_other_chains_by_their_own_ports_keep_the_chain_return_on_its_port(anton):
    engine = anton["make"]("anton-01")
    drain_worker()
    assert engine.chain_return_ring() == engine.output_ring()
    engine.get_midi_port_routes = lambda: [("anton-01:midi2_out", "to-chain", 5)]
    assert engine.chain_return_ring() is None and engine.output_ring() is not None
    engine.get_midi_port_routes = lambda: [("anton-01:midi2_out", "dev", "uid")]
    assert engine.chain_return_ring() == engine.output_ring(), "a device output doesn't come back"


# zynautoconnect ----------------------------------------------------------------------------------------------------

def anton_proc(pid=9, out=0xB000, chain_ring=None):
    rings = {}
    engine = SimpleNamespace(set_input_ring=lambda r: rings.__setitem__("in", r), output_ring=lambda: out,
                             chain_return_ring=lambda: out if chain_ring is None else chain_ring)
    return Proc(id=pid, eng_code="AT", engine=engine), rings


def test_anton_as_a_midi_chains_last_tool_gives_the_chain_return_its_ring(stage_env):
    proc, rings = anton_proc()
    src = Chain(1, zmop=3, midi_out=[2], midi_slots=[[proc]])
    stage_env([src, Chain(2, zmop=4)])
    assert rings["in"] == 0x7F000003, "as the first tool: the chain's zmop ring (N2)"
    assert zac.chain_tool_ring(src) == 0xB000
    assert (3, 0xB000) in zac.lib_zyncore.calls_to("zmip_set_chain_ring")


def test_anton_with_outputs_to_other_chains_gives_the_chain_return_none(stage_env):
    proc, _ = anton_proc(chain_ring=0)
    src = Chain(1, zmop=3, midi_out=[2], midi_slots=[[proc]])
    stage_env([src, Chain(2, zmop=4)])
    assert zac.chain_tool_ring(src) == 0xB000, "an expander behind it still reads the ring"
    assert all(ring is None for iz, ring in zac.lib_zyncore.calls_to("zmip_set_chain_ring") if iz == 3)


def test_anton_not_last_or_not_alone_gives_no_ring(stage_env):
    proc, rings = anton_proc()
    lv2 = Proc(id=8, eng_code="JV/x", engine=None)
    assert zac.chain_tool_ring(Chain(3, zmop=5, midi_slots=[[proc], [lv2]])) is None
    assert zac.chain_tool_ring(Chain(3, zmop=5, midi_slots=[[proc, lv2]])) is None
    second, rings2 = anton_proc(pid=10)
    src = Chain(1, zmop=3, midi_out=[2], midi_slots=[[lv2], [second]])
    stage_env([src, Chain(2, zmop=4)])
    assert rings2["in"] is None, "not the first tool: no input ring"
    assert zac.chain_tool_ring(src) == 0xB000


def test_the_ring_goes_when_anton_does(stage_env):
    proc, _ = anton_proc()
    src = Chain(1, zmop=3, midi_out=[2], midi_slots=[[proc]])
    dst = Chain(2, zmop=4)
    stage_env([src, dst])
    zac.lib_zyncore.log.clear()
    src.midi_slots = []
    stage_env([src, dst])
    assert (3, None) in zac.lib_zyncore.calls_to("zmip_set_chain_ring")


def test_the_expanders_hear_when_a_tools_ring_comes(stage_env, monkeypatch):
    told = threading.Event()
    monkeypatch.setattr(zac, "state_manager", SimpleNamespace(modulation=SimpleNamespace(
        router_rings_changed=told.set)))
    out = {"ring": None}
    engine = SimpleNamespace(set_input_ring=lambda r: None, output_ring=lambda: out["ring"])
    src = Chain(1, zmop=3, midi_slots=[[Proc(id=9, eng_code="AT", engine=engine)]])
    stage_env([src])
    assert not told.wait(0.2), "no ring yet: nothing to tell"
    out["ring"] = 0xC000
    stage_env([src])
    assert told.wait(2.0)
    told.clear()
    stage_env([src])
    assert not told.wait(0.2), "changes only"


# The modulation manager ----------------------------------------------------------------------------------------------

class FakeRenderer:
    def __init__(self):
        self.rings = {}

    def set_expander_ring(self, slot, ring, mode=zynmod.RING_INPUT):
        self.rings[slot] = (ring, mode) if ring else None
        return 0

    def set_midi_in_ring(self, slot, ring):
        return 0


def test_an_instrument_chains_expander_reads_antons_ring(zyncore):
    from zyngine.zynthian_modulation import ModulationManager
    proc, _ = anton_proc()
    inst = Chain(2, zmop=1, midi_slots=[[proc]])
    mod = ModulationManager.__new__(ModulationManager)
    mod.state_manager = SimpleNamespace(chain_manager=SimpleNamespace(get_chain=lambda cid: inst))
    mod._r_exp = {2: (0, 2, None)}
    mod._r_midi = {}
    mod._r_rings = {}
    mod.lock = threading.RLock()
    r = FakeRenderer()
    mod.renderer = r
    zyncore.set_return("zmop_get_out_ring", lambda iz: 0x7F000000 + iz)
    mod.router_rings_changed()
    assert r.rings[0] == (0xB000, zynmod.RING_INPUT), "Anton's ring is the expander's input"
    inst.midi_slots = [[proc], [Proc(id=8, eng_code="JV/x", engine=None)]]
    mod.router_rings_changed()
    assert r.rings[0] == (0x7F000001, zynmod.RING_PAIR), "a tool after it: the zmop's ring, paired"


def test_antons_notes_know_their_parents_as_its_chains_first_tool():
    """N2: Anton as its chain's first MIDI tool, its ring attached, reads the chain's zmop ring: its notes' parents
    are zynthian's ids ("follow the original note's lanes" works, as with ZM Arp); after another tool, or without
    its ring: like an LV2 tool"""
    from zyngine.zynthian_modulation import ModulationManager
    proc, _ = anton_proc()
    inst = Chain(2, zmop=1)
    src = Chain(1, zmop=0, midi_out=[2], midi_slots=[[proc]])
    mod = ModulationManager.__new__(ModulationManager)
    mod._chains = lambda: {1: src, 2: inst}
    assert ModulationManager.tool_notes_source(mod, inst) == "zm_arp"
    src.midi_slots = [[Proc(id=8, eng_code="JV/x", engine=None)], [proc]]
    assert ModulationManager.tool_notes_source(mod, inst) == "lv2"
    unattached, _ = anton_proc(out=None)
    src.midi_slots = [[unattached]]
    assert ModulationManager.tool_notes_source(mod, inst) == "lv2"
