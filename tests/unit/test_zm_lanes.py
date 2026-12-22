"""Clip lanes as modulation sources (ZM/Lanes, docs/modulation.md "ZM modulators", docs/zynmod.md "Clip lanes"): the
Python model (the parity reference: curves by beats, rest values, polarity), the matching rules, the engine
(outputs, names, the channel controller, Add Modulator's category), the manager (rendered only, its chain's
channel, zynseq's ring attached while a Lanes modulator is rendered, per voice with per-note modulation, the
matching's status for the UI) and the per-note page's clip lanes entries."""

import types

import pytest

from zyngine import zynmod_modulators as zm
from tests.unit.test_modulation_renderer_zm import world, graph, manager  # noqa: F401 (fixtures)
from tests.unit.test_mpe_expander import MPERenderer, chains  # noqa: F401 (fixtures)
from tests.unit.test_zm_modulators import mod_chain, zm_proc

V = 65535


def record(note=60, lanes=(), spb=4.0, duration=2.0, bipolar=0, stretch=0, rest=(0, 0, 0, 0)):
    lanes = list(lanes) + [[]] * (4 - len(lanes))
    return {"frame": 0, "id": 1, "channel": 0, "note": note, "velocity": 100, "steps_per_beat": spb,
            "duration": duration, "bipolar": bipolar, "stretch": stretch, "rest": list(rest),
            "lanes": [[list(p) for p in lane] for lane in lanes]}


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------

def test_curves_by_beats_rest_and_polarity():
    m = zm.LanesModel()
    assert m.outputs == ("lane1", "lane2", "lane3", "lane4")
    assert m.value_at("lane1", 0.0) == 0.0 and not m.is_bipolar("lane1")          # nothing yet: rest 0
    rec = record(lanes=[[[0.0, 0, 1, 0], [2.0, V, 1, 0]], [[0.0, V, 0, 0]], []], bipolar=0b0010,
                 rest=(0, 0, 32768, 0))
    m.start(0, rec, 10.0)
    assert m.value_at("lane1", 10.0) == 0.0
    assert m.value_at("lane1", 10.25) == pytest.approx(0.5)                       # 1 step of 4 per beat
    assert m.value_at("lane1", 11.0) == 1.0                                       # held after the last point
    assert m.value_at("lane2", 10.0) == 1.0 and m.is_bipolar("lane2")
    assert m.value_at("lane3", 10.5) == pytest.approx(32768 / V)                  # no curve: the rest
    assert m.value_at("lane1", 9.0) == 0.0                                        # before the note-on: its start
    m.start(0, None, 12.0)                                                         # a note without a record
    assert m.value_at("lane1", 12.0) == 0.0 and m.value_at("lane2", 12.0) == -1.0   # rest 0, bipolar
    assert m.value("lane3", 0.0) == pytest.approx(32768 / V)                       # Python's own: the rest


def test_stretched_lane_and_shapes():
    pts = [[0.0, 0, zm.LANE_SHAPE_CURVE, 60], [0.5, V, zm.LANE_SHAPE_STEP, 0], [1.0, 0, 1, 0]]
    m = zm.LanesModel()
    m.start(0, record(lanes=[pts], duration=4.0, stretch=1), 0.0)
    assert m.value_at("lane1", 0.25) > 0.5                                         # a fast-start curve, 1 of 2 steps
    assert m.value_at("lane1", 0.5) == 1.0 and m.value_at("lane1", 0.74) == 1.0   # (stretched: 0.5 = 2 steps)
    assert m.value_at("lane1", 1.0) == 0.0
    # equal to notelanes' evaluation (the editor's drawing)
    from zynlibs.zynseq import notelanes
    lane = {"stretch": True, "points": pts}
    for b in (0.1, 0.3, 0.45, 0.6, 0.9):
        assert m.value_at("lane1", b) == pytest.approx(notelanes.note_lane_value(lane, b * 4.0, 4.0), abs=1e-12)


def test_per_voice_each_its_own_record():
    m = zm.LanesModel(zm.PolyAllocator(3))
    m.start(0, record(60, lanes=[[[0.0, 10000, 0, 0]]]), 0.0)
    m.start(2, record(64, lanes=[[[0.0, 50000, 0, 0]]]), 1.0)
    assert m.value_at("lane1", 2.0, 0) == 10000 / V and m.value_at("lane1", 2.0, 2) == 50000 / V
    assert m.value_at("lane1", 2.0, 1) == 0.0


def test_matching_rules():
    recs = [{"frame": 100, "channel": 0, "note": n, "id": i} for i, n in enumerate((67, 60, 64))]
    # a chord transposed: by note order
    picks, st = zm.lanes_match(recs, [(100, 0, 71), (100, 0, 62), (100, 0, 66)])
    assert [recs[p]["note"] for p in picks] == [67, 60, 64] and st["matched"] == 3
    # a note more (a chord tool): by note number, the extra one unmatched
    picks, st = zm.lanes_match(recs, [(100, 0, 60), (100, 0, 64), (100, 0, 67), (100, 0, 72)])
    assert [p is not None and recs[p]["note"] for p in picks] == [60, 64, 67, False]
    assert st["mismatches"] == 4 and st["unmatched"] == 1
    # other frames and channels don't pair; the channel parameter takes its channel from any note-on channel
    assert zm.lanes_match(recs, [(101, 0, 60)])[0] == [None]
    assert zm.lanes_match(recs, [(100, 1, 60)])[0] == [None]
    assert zm.lanes_match(recs[:1], [(100, 5, 60)], chan=1)[0] == [0]
    # a period late
    assert zm.lanes_match(recs[:1], [(612, 0, 60)], period=512) == ([0], {"matched": 1, "late": 1, "unmatched": 0,
                                                                         "mismatches": 0})


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------

def test_engine_outputs_names_channel_and_category(world, manager):
    p = zm_proc(world, "Lanes", 70)
    assert p.name == "Clip lanes 1"
    assert [s.id for s in p.zm_sources] == [f"zm:70:lane{i}" for i in range(1, 5)]
    assert [s.name for s in p.zm_sources] == [f"Clip lanes 1: lane {i}" for i in range(1, 5)]
    assert dict(p.engine._ctrl_screens) == {"Clip lanes": ["channel"]}
    c = p.controllers_dict["channel"]
    assert c.value == 0 and c.labels[:2] == ["chain", "1"]
    src = manager.get_source("zm:70:lane1")
    assert not src.computed and src.get_value(0) == 0.0         # Python: no records, the rest
    from zyngine.zynthian_lv2 import zm_engine_entries
    e = zm_engine_entries()["ZM/Lanes"]
    assert e["CAT"] == "Sequencer" and e["TYPE"] == "Modulator" and e["NAME"] == "Clip lanes"


# ---------------------------------------------------------------------------
# The manager with the renderer
# ---------------------------------------------------------------------------

class LanesRenderer(MPERenderer):
    def __init__(self, name="zynmod"):
        super().__init__(name)
        self.lane_ring = None
        self.ring_calls = []

    def set_lane_ring(self, ring):
        self.lane_ring = ring
        self.ring_calls.append(ring)
        return 0

    def lanes_info(self, zm_slot):
        return {"slot": zm_slot, "ring": int(self.lane_ring is not None), "matched": 12, "late": 0, "unmatched": 1,
                "misses": self.misses, "mismatches": 0, "ring_pushed": 13, "ring_dropped": 0, "bipolar": 0}

    misses = 0


@pytest.fixture
def renderer(world, manager):
    world.zynseq.libseq.getLaneRing = lambda: 0x5000
    r = LanesRenderer()
    manager.set_renderer(r)
    return r


def test_rendered_with_its_chains_channel_and_the_ring_attached(world, manager, renderer):
    assert renderer.lane_ring is None                           # no Lanes modulator: no ring (zynseq idle)
    chain = mod_chain(midi_chan=4)
    p = zm_proc(world, "Lanes", 71, chain)
    manager.poly_changed()
    slot = manager._r_zm[p.id][0]
    assert renderer.zms[slot]["kind"] == "Lanes"
    assert renderer.zms[slot]["params"]["channel"] == 5         # the chain's channel (1..16)
    assert renderer.lane_ring == 0x5000
    assert manager.lanes_status(p) == ("12 notes with curves", False)
    renderer.misses = 3
    text, warn = manager.lanes_status(p)
    assert warn and "3 missed" in text and "MIDI tool" in text
    p.engine.remove_processor(p)
    manager.poly_changed()
    assert renderer.lane_ring is None and renderer.ring_calls[-1] is None


def test_per_voice_in_a_per_note_chain(world, manager, renderer, chains):
    inst, mc = chains
    p = zm_proc(world, "Lanes", 72, inst)
    inst.per_note = True
    inst.per_note_voices = None
    manager.poly_changed()
    slot = manager._r_zm[p.id][0]
    assert renderer.zm_exp.get(slot) == 0                       # follows the chain's expander
    assert manager.is_poly_source(manager.get_source("zm:72:lane2"))
    b = manager.add_binding("zm:72:lane2", manager.mpe_target(2, "cc1") or manager.mpe_target(2, "timbre"), depth=1.0)
    assert b is not None and manager.binding_path(b)[0] == __import__("zyngine.zynthian_modulation",
                                                                      fromlist=["x"]).PATH_MPE
    assert manager.lanes_modulators(inst) == [p] if hasattr(inst, "get_modulators") else True


def test_without_the_renderer_not_running(world, manager):
    p = zm_proc(world, "Lanes", 73, mod_chain(midi_chan=0))
    assert manager.lanes_status(p) == ("not running (needs the modulation renderer)", True)


def test_per_note_page_lists_clip_lanes(world, manager, renderer, chains):
    pytest.importorskip("PySide6")      # the Qt screen (CI's default job has no PySide6)
    from zynqt.screens.chain_options import ChainOptions
    inst, mc = chains
    inst.per_note = True
    inst.per_note_voices = None
    inst.per_note_legato = False
    inst.mpe_input = False
    p = zm_proc(world, "Lanes", 74, inst)
    inst.get_modulators = lambda: [p]
    manager.poly_changed()
    shown = []
    screen = ChainOptions.__new__(ChainOptions)
    screen.ui = types.SimpleNamespace(show_options=lambda t, o, s=0: shown.append(o), chain_control=lambda *a: None)
    screen.state_manager = world
    world.chain_manager.set_chain_per_note = lambda *a, **k: None
    world.chain_manager.add_zm_modulator = lambda *a, **k: None
    type(screen).chain_manager = property(lambda self: world.chain_manager)
    inst.takes_per_note = lambda: True
    inst.get_per_note_voices = lambda: 4
    inst.synth_polyphony = lambda: 4
    screen.show_per_note(inst)
    labels = [o[0] for o in shown[-1]]
    i = labels.index("Clip lanes")
    assert labels[i + 1] == "Clip lanes 1: 12 notes with curves"
    inst.get_modulators = lambda: []
    screen.show_per_note(inst)
    labels = [o[0] for o in shown[-1]]
    assert labels[labels.index("Clip lanes") + 1] == "Add clip lanes"


def test_per_note_page_offers_the_repeated_key_option(world, manager, renderer, chains):
    """The Q4 chain option on the per-note page: "New voice" (the default) or "Retrigger", one checked; a tap sets
    it through the chain manager"""
    pytest.importorskip("PySide6")
    from zynqt.screens.chain_options import ChainOptions
    inst, mc = chains
    inst.per_note, inst.per_note_voices, inst.per_note_legato, inst.mpe_input = True, None, False, False
    inst.per_note_retrigger = False
    inst.get_modulators = lambda: []
    manager.poly_changed()
    shown, calls = [], []
    screen = ChainOptions.__new__(ChainOptions)
    screen.ui = types.SimpleNamespace(show_options=lambda t, o, s=0: shown.append(o), chain_control=lambda *a: None)
    screen.state_manager = world
    world.chain_manager.set_chain_per_note = lambda cid, **k: calls.append((cid, k))
    world.chain_manager.add_zm_modulator = lambda *a, **k: None
    type(screen).chain_manager = property(lambda self: world.chain_manager)
    inst.takes_per_note = lambda: True
    inst.get_per_note_voices = lambda: 4
    inst.synth_polyphony = lambda: 4
    screen.show_per_note(inst)
    labels = [o[0] for o in shown[-1]]
    i = labels.index("Repeated key")
    assert labels[i + 1:i + 3] == ["☒ New voice", "☐ Retrigger"]
    shown[-1][i + 2][1]()
    assert calls == [(inst.chain_id, {"retrigger": True})]
    inst.per_note_retrigger = True
    screen.show_per_note(inst)
    labels = [o[0] for o in shown[-1]]
    assert labels[i + 1:i + 3] == ["☐ New voice", "☒ Retrigger"]
