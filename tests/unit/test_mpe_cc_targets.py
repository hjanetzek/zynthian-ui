"""The synth's MPE routing (docs/modulation.md "The synth's MPE routing"): the per-voice targets
"MPE CC1..3" of a synth with ports mpe_cc<n>_number (their CC numbers followed into the expander's
targets), the targets named after the synth's destinations (mpe_<name>_dest's labels: "MPE pressure →
Damping", "MPE CC1 → Off" greyed), plain names without those ports; the graph, the matrix rows and
the chain pane's entries with them."""

import pytest

from tests.unit.test_modulation import mod
from tests.unit.test_mpe_expander import MPERenderer, renderer, chains, setup_poly  # noqa: F401 (fixtures)
from tests.unit.test_modulation_renderer_zm import world, graph, manager  # noqa: F401 (fixtures)

DESTS = ["Off", "Damping", "Brightness", "Position", "Structure", "Volume", "Bright+Pos"]


def add_routing(synth, ccs=(85, 86, 87), pressure=1, timbre=6, cc_dests=(0, 0, 0)):
    """AMYX's MPE routing ports (modal_res: groups "MPE", "MPE CC1".."MPE CC3")"""
    from zyngine.zynthian_controller import zynthian_controller

    def dest(symbol, value):
        return zynthian_controller(None, symbol, {"labels": list(DESTS), "ticks": list(range(7)), "value": value,
                                                   "is_integer": True})
    d = synth.controllers_dict
    d["mpe_pressure_dest"] = dest("mpe_pressure_dest", pressure)
    d["mpe_timbre_dest"] = dest("mpe_timbre_dest", timbre)
    for n, (cc, v) in enumerate(zip(ccs, cc_dests), 1):
        d[f"mpe_cc{n}_number"] = zynthian_controller(None, f"mpe_cc{n}_number", {
            "value_min": 0, "value_max": 119, "value": cc, "is_integer": True})
        d[f"mpe_cc{n}_dest"] = dest(f"mpe_cc{n}_dest", v)
    return d


def synth_of(chains):
    return chains[0].synth_slots[0][0]


def test_plain_names_without_the_routing_ports(world, manager, renderer, chains):
    setup_poly(world, manager, chains)
    targets = manager.mpe_targets_of(synth_of(chains))
    assert [z.symbol for z in targets] == ["mpe:pitch", "mpe:pressure", "mpe:timbre"]
    assert [z.name for z in targets] == ["MPE pitch", "MPE pressure", "MPE timbre (CC74)"]
    assert not any(z.mpe_off for z in targets)
    assert manager.mpe_target(2, "cc1") is None


def test_names_follow_the_synths_destinations(world, manager, renderer, chains):
    d = add_routing(synth_of(chains))
    setup_poly(world, manager, chains)
    targets = manager.mpe_targets_of(synth_of(chains))
    assert [z.symbol for z in targets] == ["mpe:pitch", "mpe:pressure", "mpe:timbre", "mpe:cc1", "mpe:cc2",
                                           "mpe:cc3"]
    assert [z.name for z in targets] == ["MPE pitch", "MPE pressure → Damping", "MPE timbre → Bright+Pos",
                                         "MPE CC1 → Off", "MPE CC2 → Off", "MPE CC3 → Off"]
    assert [z.mpe_off for z in targets] == [False, False, False, True, True, True]
    d["mpe_cc1_dest"].set_value(4)
    d["mpe_pressure_dest"].set_value(0)
    cc1 = manager.mpe_target(2, "cc1")
    assert cc1.name == "MPE CC1 → Structure" and not cc1.mpe_off
    assert manager.mpe_target(2, "pressure").name == "MPE pressure → Off"
    assert manager.mpe_target(2, "pressure").mpe_off


def test_a_cc_target_without_a_dest_port_names_its_number(world, manager, renderer, chains):
    from zyngine.zynthian_controller import zynthian_controller
    synth = synth_of(chains)
    synth.controllers_dict["mpe_cc2_number"] = zynthian_controller(None, "mpe_cc2_number", {
        "value_min": 0, "value_max": 119, "value": 20, "is_integer": True})
    setup_poly(world, manager, chains)
    assert [z.name for z in manager.mpe_targets_of(synth)][3:] == ["MPE CC2 (CC20)"]


def test_cc_targets_take_the_synths_numbers_and_follow_them(world, manager, renderer, chains):
    d = add_routing(synth_of(chains), cc_dests=(4, 0, 0))
    setup_poly(world, manager, chains)
    cc1 = manager.mpe_target(2, "cc1")
    b = manager.add_binding("zm:50:out", cc1, depth=0.5)
    assert b is not None and manager.binding_path(b) == (mod().PATH_MPE, mod().LATENCY_EXACT, "")
    tslot = manager._r_mtargets[(2, "mpe:cc1")][0]
    assert (renderer.targets[tslot]["exp"], renderer.targets[tslot]["dim"], renderer.targets[tslot]["cc"]) == (0, 2, 85)
    # the number changes: the expander's target is made again with it, the binding follows
    d["mpe_cc1_number"].set_value(30)
    assert manager._mpe_routing_changed()
    manager._sync_renderer()
    t2 = manager._r_mtargets[(2, "mpe:cc1")][0]
    assert renderer.targets[t2]["cc"] == 30 and (tslot not in renderer.targets or tslot == t2)
    bslot = manager._r_bindings[("zm:50:out", 2, "mpe:cc1")][0]
    assert renderer.bindings[bslot]["tgt"] == t2
    assert not manager._mpe_routing_changed()
    # a mono source (a modulation chain's) on it: an offset for every voice, as the other MPE targets
    from tests.unit.test_zm_modulators import zm_proc
    zm_proc(world, "LFO", 60, chains[1])
    b2 = manager.add_binding("zm:60:out", manager.mpe_target(2, "cc2"), depth=0.2)
    assert manager.binding_path(b2) == (mod().PATH_MPE, mod().LATENCY_EXACT, "")
    assert renderer.targets[manager._r_mtargets[(2, "mpe:cc2")][0]]["cc"] == 86


def test_cc_numbers_of_timbre_or_taken_are_refused(world, manager, renderer, chains):
    d = add_routing(synth_of(chains))
    setup_poly(world, manager, chains)
    b1 = manager.add_binding("zm:50:out", manager.mpe_target(2, "cc1"), depth=0.5)
    b2 = manager.add_binding("zm:51:out", manager.mpe_target(2, "cc2"), depth=0.5)
    d["mpe_cc2_number"].set_value(85)
    manager._mpe_routing_changed()
    manager._sync_renderer()
    assert manager.binding_path(b1)[1] == mod().LATENCY_EXACT
    path = manager.binding_path(b2)
    assert path[1] == "" and "MPE CC1 has its CC number (85)" in path[2]
    assert (2, "mpe:cc2") not in manager._r_mtargets
    d["mpe_cc1_number"].set_value(74)
    manager._sync_renderer()
    assert "MPE timbre's" in manager.binding_path(b1)[2]
    assert manager.binding_path(b2)[1] == mod().LATENCY_EXACT     # (85 is its own now)


def test_routing_changes_move_the_generation_in_the_poll(world, manager, renderer, chains):
    d = add_routing(synth_of(chains))
    setup_poly(world, manager, chains)
    manager.add_binding("zm:50:out", manager.mpe_target(2, "cc1"), depth=0.5)
    manager.poll_renderer(now=100.0, force=True)
    gen = manager.generation
    manager.poll_renderer(now=100.5, force=True)
    assert manager.generation == gen
    d["mpe_cc1_dest"].set_value(2)
    manager.poll_renderer(now=101.0, force=True)
    assert manager.generation != gen


def test_the_graph_matrix_and_pane_show_the_labels(world, manager, renderer, chains):
    from zyngui import zynthian_mod_graph as mg
    d = add_routing(synth_of(chains))
    setup_poly(world, manager, chains)
    manager.add_binding("zm:50:out", manager.mpe_target(2, "cc1"), depth=0.5)
    manager.add_binding("zm:51:out", manager.mpe_target(2, "pressure"), depth=0.5)
    g = mg.build_mod_graph(manager, world.chain_manager)
    t = g.target((2, "mpe:cc1"))
    assert t.label == "MPE CC1 → Off" and t.off
    assert g.target((2, "mpe:pressure")).label == "MPE pressure → Damping" and not g.target((2, "mpe:pressure")).off
    rows = mg.matrix_rows(g)
    assert "MPE CC1 → Off" in [r["title"] for r in rows]
    pane = mg.pane_entries(g, 2)
    assert {(e["title"].split(" → ", 1)[1], e["off"]) for e in pane} == {("MPE CC1 → Off", True),
                                                                          ("MPE pressure → Damping", False)}
    d["mpe_cc1_dest"].set_value(4)
    g = mg.build_mod_graph(manager, world.chain_manager)
    assert g.target((2, "mpe:cc1")).label == "MPE CC1 → Structure" and not g.target((2, "mpe:cc1")).off


def test_pickers_offer_the_cc_targets(world, manager, renderer, chains):
    from zyngui import zynthian_modulation_ui as mui
    add_routing(synth_of(chains))
    setup_poly(world, manager, chains)
    choices = {p.id: [z.name for z in zs] for p, zs in mui.target_choices([synth_of(chains)], manager,
                                                                            manager.get_source("zm:50:out"))}
    assert {"MPE CC1 → Off", "MPE pressure → Damping"} <= set(choices[2])
