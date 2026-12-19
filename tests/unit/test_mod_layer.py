"""The chain manager's modulation layer, its model (zyngui.zynthian_mod_layer; docs/modulation.md
"The modulation layer"): bundles per source processor -> target processor (count, weight, worst
latency as dash, state, colour key, the pulsing source), positions on the chain grid, the curves'
geometry (sides, ports, arrows, badges), stubs for ends out of view (side, label, spread),
external sources, hit tests, the selection's edges, the pulse, and the matrix's pair filter.

The world is test_mod_graph's: Bass (1): JC303 (2: cutoff, res, ring), Old (3: gain, no order
port), Dexed (5: vol, Python), VCF (6: CV input freq); FX (2): Env FX (4: CV output env; mix);
Mods (7, a modulation chain): AMS LFO (1: CV output sine), LFO 1 (10, ZM), the strip."""

import types

import pytest

from tests.unit.test_mod_graph import world, graph, manager, renderer, lfo, mod  # noqa: F401
from tests.unit.test_modulation import fixed_source
from zyngui import zynthian_mod_graph as mg
from zyngui import zynthian_mod_layer as ml


def node(chain_id, proc, title=""):
    return {"title": title, "chain_id": chain_id, "proc": proc}


def grid(world):
    """build_chain_graph's shape for the world: Bass, FX, Mods as columns"""
    p = world.chain_manager.processors
    return [
        [[node(1, "chain_options")], [node(1, p[2])], [node(1, p[3])], [node(1, p[5])], [node(1, p[6])],
         [node(1, "audio_out")]],
        [[node(2, "chain_options")], [node(2, p[4])]],
        [[node(7, "chain_options")], [node(7, p[1])], [node(7, p[10])], [node(7, world.mm)]],
    ]


M = ml.Metrics(block_w=100, block_h=50, h_spacing=10, v_spacing=10, node_x=5, node_y=5, label_h=20)
# Node rects: column x 0, 110, 220; node x +5, y 5 + 60 r


def layer(manager, world, viewport=None):
    g = mg.build_mod_graph(manager, world.chain_manager)
    bundles = ml.bundle_edges(g)
    return g, bundles, ml.layout(bundles, grid(world), M, viewport)


@pytest.fixture
def bound(manager, renderer, world, lfo):
    m = manager
    m.add_binding(lfo.id, (5, "vol"), depth=0.4)
    m.add_binding("proc:1:sine", (2, "cutoff"), depth=0.3)
    m.add_binding("proc:1:sine", (2, "res"), depth=-0.7)
    m.add_binding("proc:1:sine", m.cv_target(6, "freq"), depth=0.5)
    return m


def by_key(bundles):
    return {b.key: b for b in bundles}


# ---------------------------------------------------------------------------
# Bundles and styles
# ---------------------------------------------------------------------------

def test_one_bundle_per_source_processor_and_target_processor(bound, world):
    g, bundles, _ = layer(bound, world)
    b = by_key(bundles)
    assert list(b) == [(10, 5), (1, 2), (1, 6)]
    jc = b[(1, 2)]
    assert jc.count == 2 and jc.weight == pytest.approx(0.7) and len(jc.edges) == 2
    assert (jc.source_name, jc.target_name, jc.title) == ("AMS LFO", "JC303", "AMS LFO → JC303")
    assert b[(10, 5)].count == 1 and b[(10, 5)].weight == pytest.approx(0.4)
    # the pulse follows the strongest active edge's source
    assert jc.pulse_source == "proc:1:sine" and b[(10, 5)].pulse_source == lfo_id(bound)


def lfo_id(manager):
    return "zm:10:out"


def test_dash_from_the_worst_latency(bound, world):
    bound.add_binding("proc:1:sine", (3, "gain"))       # no order port: +P
    _, bundles, _ = layer(bound, world)
    b = by_key(bundles)
    assert (b[(1, 6)].dash, b[(1, 6)].latency) == (ml.DASH_SOLID, mg.LATENCY_EXACT)    # CV
    assert b[(1, 2)].dash == ml.DASH_SOLID                                              # ring with edge
    assert (b[(1, 3)].dash, b[(1, 3)].latency) == (ml.DASH_DASH, mg.LATENCY_PERIOD)
    assert (b[(10, 5)].dash, b[(10, 5)].latency) == (ml.DASH_DOT, mg.LATENCY_TICK)


def test_a_bundle_takes_its_worst_dash_and_refused_first(manager, renderer, world, lfo):
    # one exact and one +P edge from the same processor to... two processors: separate bundles;
    # the same processor with a refused one: the bundle is refused (dotted: no latency)
    manager.add_binding("proc:1:sine", (2, "cutoff"))
    refused = mod().ModulationBinding(lfo.id, 2, "cutoff")          # a second writer: refused
    ok = mod().ModulationBinding(lfo.id, 2, "res")
    manager._set_bindings(manager.bindings + (refused, ok))
    _, bundles, _ = layer(manager, world)
    b = by_key(bundles)[(10, 2)]
    assert b.count == 2 and b.state == mg.STATE_REFUSED and "one writer" in b.reason
    assert b.dash == ml.DASH_DOT
    assert b.pulse_source == lfo.id           # (the active one pulses)


def test_states_held_and_dormant(bound, world):
    world.mm.strip_hold = True
    bound.strip_changed(world.mm)
    _, bundles, _ = layer(bound, world)
    assert {b.state for b in bundles} == {mg.STATE_HELD}
    assert all(b.pulse_source is None for b in bundles)
    world.mm.strip_hold = False
    bound.strip_changed(world.mm)
    bound.unregister_source("zm:10:out")
    _, bundles, _ = layer(bound, world)
    assert by_key(bundles)[(10, 5)].state == mg.STATE_DORMANT
    assert by_key(bundles)[(1, 2)].state == mg.STATE_ACTIVE


def test_colour_keys(manager, renderer, world, lfo):
    world.chain_manager.processors[4].type = "Audio Effect"
    manager.add_binding("proc:4:env", (2, "res"))           # an instrument chain's source
    manager.add_binding(lfo.id, (5, "vol"))                 # a modulation chain's
    fixed_source(manager, "ext", 0.1)
    manager.add_binding("ext", (2, "cutoff"))               # external
    _, bundles, _ = layer(manager, world)
    b = by_key(bundles)
    assert b[(4, 2)].color_key == "audio"
    assert b[(10, 5)].color_key == ml.COLOR_MODULATION
    assert b[("src:ext", 2)].color_key == ml.COLOR_MODULATION


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def test_positions_on_the_grid(world):
    nodes = grid(world)
    pos = ml.node_positions(nodes)
    p = world.chain_manager.processors
    assert pos["proc"][id(p[2])] == (0, 1, 0) and pos["proc"][id(p[10])] == (2, 2, 0)
    assert pos["chain"] == {1: (0, 0, 0), 2: (1, 0, 0), 7: (2, 0, 0)} and pos["audio_out"] == {1: (0, 5, 0)}
    assert ml.column_x(nodes, M) == [0, 110, 220]
    assert ml.node_rect(nodes, M, (2, 1, 0)) == (225, 65, 100, 50)
    # parallel nodes widen their column
    nodes[0][2].append(node(1, "x"))
    assert ml.column_x(nodes, M) == [0, 220, 330]


def test_curves_from_side_to_side_with_ports_and_arrows(bound, world):
    _, bundles, geoms = layer(bound, world)
    g = {tuple(x["src"] + x["dst"]): x for x in geoms}
    # AMS LFO (2,1,0) -> JC303 (0,1,0): the source's left side, the target's right side
    e = g[(2, 1, 0, 0, 1, 0)]
    assert e["p0"][0] == 225 and e["p3"][0] == 105
    # AMS LFO's two edges leave its left side at 1/3 and 2/3, the upper target first
    to_vcf = g[(2, 1, 0, 0, 4, 0)]
    assert e["p0"][1] == pytest.approx(65 + 50 / 3) and to_vcf["p0"][1] == pytest.approx(65 + 100 / 3)
    # control points: out of the sides, horizontally
    assert e["c1"][0] < e["p0"][0] and e["c1"][1] == e["p0"][1]
    assert e["c2"][0] > e["p3"][0] and e["c2"][1] == e["p3"][1]
    # the arrow points into the target (leftwards into its right side)
    tip = e["arrow"][1]
    assert tuple(tip) == tuple(e["p3"]) and e["arrow"][0][0] > tip[0]
    # the badge on the curve's middle, the count
    assert e["count"] == 2 and e["p3"][0] < e["badge"][0] < e["p0"][0]
    assert (e["dash"], e["state"], e["color"], e["stub"]) == (ml.DASH_SOLID, mg.STATE_ACTIVE, "modulation", None)


def test_a_loop_within_one_column(manager, renderer, world):
    # Env FX's own CV output onto its own mix: both ends on its right side
    manager.add_binding("proc:4:env", (4, "mix"))
    _, _, [e] = layer(manager, world)
    assert e["src"] == e["dst"] == [1, 1, 0]
    assert e["p0"][0] == e["p3"][0] == 215 and e["p0"][1] < e["p3"][1]
    assert e["c1"][0] > e["p0"][0] and e["c2"][0] > e["p3"][0]


def test_a_target_without_its_own_node_falls_back(manager, renderer, world, lfo):
    # the chain's mixer (not a node): its audio output; another processor: the chain's header
    mixer = types.SimpleNamespace(id=50)
    world.chains[1].zynmixer_proc = mixer
    b = mg.Edge.__new__(mg.Edge)
    nodes = grid(world)
    pos = ml.node_positions(nodes)
    fake = types.SimpleNamespace(target_proc=mixer, target_chain=world.chains[1], target_chain_id=1)
    assert ml._target_pos(fake, pos) == (0, 5, 0)
    fake.target_proc = types.SimpleNamespace(id=51)
    assert ml._target_pos(fake, pos) == (0, 0, 0)
    del b


# ---------------------------------------------------------------------------
# Stubs
# ---------------------------------------------------------------------------

def test_ends_out_of_view_become_stubs_with_the_other_name(bound, world):
    # only Bass in view: the Mods column's sources are stubs at the right edge
    _, _, geoms = layer(bound, world, viewport=(0, 0, 110, 400))
    assert len(geoms) == 3
    for e in geoms:
        st = e["stub"]
        assert st["end"] == "source" and st["side"] == ml.RIGHT and st["x"] == pytest.approx(110 - M.margin)
        assert tuple(e["p0"]) == (st["x"], st["y"])
    # AMS LFO's two edges share its stub (labelled once)
    labels = sorted(e["stub"]["label"] for e in geoms)
    assert labels == ["", "AMS LFO (Mods)", "LFO 1 (Mods)"]
    ams = [e for e in geoms if e["sourceName"] == "AMS LFO"]
    assert ams[0]["p0"] == ams[1]["p0"]
    # stubs on one side kept label_h apart
    ys = sorted({e["stub"]["y"] for e in geoms})
    assert len(ys) == 2 and all(b - a >= M.label_h - 1e-6 for a, b in zip(ys, ys[1:]))
    # the targets keep their arrows (into their right sides)
    assert all(e["arrow"][1] == e["p3"] for e in geoms)


def test_targets_out_of_view(bound, world):
    # only Mods in view: stubs at the left edge towards the targets, the arrow out of view
    _, _, geoms = layer(bound, world, viewport=(220, 0, 110, 400))
    assert {e["stub"]["label"] for e in geoms} == {"JC303 (Bass)", "Dexed (Bass)", "VCF (Bass)"}     # (three nodes: three stubs)
    for e in geoms:
        st = e["stub"]
        assert st["end"] == "target" and st["side"] == ml.LEFT and tuple(e["p3"]) == (st["x"], st["y"])
        tip, back = e["arrow"][1], e["arrow"][0]
        assert tip == e["p3"] and back[0] > tip[0]       # pointing left, out of view


def test_both_ends_out_of_view_are_left_out(bound, world):
    # FX only: no edge has an end there
    _, _, geoms = layer(bound, world, viewport=(110, 0, 110, 400))
    assert geoms == []
    # scrolled down past JC303 but Mods' LFO 1 in view and Dexed too: the edge stays whole
    _, _, geoms = layer(bound, world, viewport=(0, 150, 330, 200))
    whole = [e for e in geoms if e["stub"] is None]
    assert [(e["sourceName"], e["targetName"]) for e in whole] == [("LFO 1", "Dexed")]


def test_a_stub_above_or_below(bound, world):
    # LFO 1 (row 2) out of view above, Dexed (row 3) in view: the stub at the top
    _, _, geoms = layer(bound, world, viewport=(0, 160, 330, 300))
    e = next(e for e in geoms if e["targetName"] == "Dexed")
    st = e["stub"]
    assert (st["side"], st["label"], st["end"]) == (ml.TOP, "LFO 1 (Mods)", "source") and st["y"] == 160 + M.margin


def test_an_external_source_is_a_stub_left_of_its_target(manager, renderer, world):
    fixed_source(manager, "ext", 0.1)
    manager.add_binding("ext", (5, "vol"))
    _, _, [e] = layer(manager, world)
    assert e["src"] is None and e["stub"]["end"] == "source" and e["stub"]["label"] == "ext"
    assert e["stub"]["side"] == ml.LEFT and e["stub"]["x"] < e["p3"][0] and e["p3"][0] == 5


def test_spread_keeps_within_the_side():
    assert ml._spread([10, 10, 10], 0, 100, 20) == [10, 30, 50]
    assert ml._spread([95, 95, 95], 0, 100, 20) == [60, 80, 100]


# ---------------------------------------------------------------------------
# Taps, selection, pulse
# ---------------------------------------------------------------------------

def test_hit_tests(bound, world):
    nodes = grid(world)
    _, _, geoms = layer(bound, world)
    k = next(i for i, e in enumerate(geoms) if e["targetName"] == "JC303")
    bx, by = geoms[k]["badge"]
    assert ml.edge_at(geoms, bx, by + 3) == k
    assert ml.edge_at(geoms, bx, by + 300) == -1
    assert ml.node_at(nodes, M, 30, 70) == [0, 1, 0]
    assert ml.node_at(nodes, M, 107, 70) is None          # (between columns)
    # a stub's point is part of its edge
    _, _, geoms = layer(bound, world, viewport=(0, 0, 110, 400))
    st = geoms[0]["stub"]
    assert ml.edge_at(geoms, st["x"] + 2, st["y"]) == 0


def test_the_selection_highlights_its_edges(bound, world):
    _, bundles, geoms = layer(bound, world)
    assert len(ml.edges_of_node(geoms, [2, 1, 0])) == 2      # AMS LFO
    assert len(ml.edges_of_node(geoms, [0, 1, 0])) == 1      # JC303
    assert ml.edges_of_node(geoms, [1, 1, 0]) == []
    assert ml.involved_nodes(bundles, grid(world)) == {(2, 1, 0), (2, 2, 0), (0, 1, 0), (0, 3, 0), (0, 4, 0)}


def test_pulse():
    assert ml.pulse(None) == 0 and ml.pulse(0.0) == 0.5 and ml.pulse(-1) == 0 and ml.pulse(1) == 1
    assert ml.pulse(0.25, bipolar=False) == 0.25 and ml.pulse(3, bipolar=False) == 1


# ---------------------------------------------------------------------------
# The matrix's pair filter (an edge's tap)
# ---------------------------------------------------------------------------

def test_matrix_pair_filter(bound, world):
    g = mg.build_mod_graph(bound, world.chain_manager)
    rows = mg.matrix_rows(g, mg.BY_TARGET, pair=(1, 2))
    assert [(r["kind"], r["title"]) for r in rows] == [("chain", "Bass"), ("processor", "JC303"),
                                                       ("binding", "cutoff"), ("binding", "res")]
    rows = mg.matrix_rows(g, mg.BY_SOURCE, pair=(1, 2))
    assert [r["kind"] for r in rows] == ["chain", "processor", "binding", "binding"]
    assert mg.pair_title(g, (1, 2)) == "AMS LFO → JC303" and mg.pair_title(g, (9, 9)) == "?"
    assert mg.source_key(g.source("zm:10:out")) == 10
