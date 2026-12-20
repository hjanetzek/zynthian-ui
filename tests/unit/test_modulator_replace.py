"""Replacing a modulator keeps its bindings (docs/modulation.md "Replacing a modulator";
zyngine/zynthian_modulator_replace.py): the plan (outputs matched by name, then in order; what changes
polarity, what can't move: no output, a refusal) and its application (the bindings moved in place with
their depth, mode, curve, range and reduction; the bindings onto its controllers; the ZS3s' stored
bindings), with the manager and its renderer stand-in (test_modulation_renderer_zm's world: ZM
modulators rendered, a CV LFO plugin, a CV input, ring controllers)."""

import types

import pytest

from tests.unit.test_modulation import mod
from tests.unit.test_modulation_renderer_ring import ctl
from tests.unit.test_modulation_renderer_zm import cv_world, graph, manager, mod_chain, renderer, world  # noqa: F401
from tests.unit.test_zm_modulators import zm_proc
from zyngine import zynthian_modulator_replace as mrep


def zm(world, kind, pid, chain=None):
    p = zm_proc(world, kind, pid, chain or mod_chain(zmop=3))
    assert p.type == "Modulator" and mrep.is_modulator(p)
    return p


def states(manager):
    return [b.get_state() for b in manager.get_bindings()]


def test_lfo_to_random_keeps_the_bindings(cv_world, manager, renderer):
    lfo = zm(cv_world, "LFO", 50)
    other = zm(cv_world, "LFO", 52)
    b1 = manager.add_binding("zm:50:out", ctl(cv_world, 2, "cutoff"), depth=0.3, mode="set", curve="exp", lo=0.1, hi=0.8)
    b2 = manager.add_binding("zm:50:out", manager.cv_target(6, "gate"), depth=-0.5)
    # a cascade onto the LFO's rate (another LFO) moves to the Random's rate
    b3 = manager.add_binding("zm:52:out", lfo.controllers_dict["rate"], depth=0.2)
    keep = manager.add_binding("zm:52:out", ctl(cv_world, 2, "res"), depth=0.4)
    assert None not in (b1, b2, b3, keep)
    rnd = zm(cv_world, "Random", 51)
    plan = mrep.plan_replace(manager, lfo, rnd)
    assert plan.clean and len(plan.moves) == 3 and plan.source_map["zm:50:out"] == "zm:51:out"
    zs3 = {"zs3-1": {"modulation": {"bindings": [b.get_state() for b in manager.get_bindings()]}},
           "zs3-2": {"processors": {}}}
    mrep.apply_replace(manager, plan, zs3)
    lfo.engine.remove_processor(lfo)
    manager.remove_processor(lfo.id)
    got = states(manager)
    assert got == [
        {"source": "zm:51:out", "target": [2, "cutoff"], "depth": 0.3, "mode": "set", "curve": "exp", "range": [0.1, 0.8]},
        {"source": "zm:51:out", "target": [6, "cv:gate"], "depth": -0.5},
        {"source": "zm:52:out", "target": [51, "rate"], "depth": 0.2},
        {"source": "zm:52:out", "target": [2, "res"], "depth": 0.4}]
    # the paths as for a binding made new: exact on the CV input, a cascade on the rate
    b = manager.get_bindings((6, "cv:gate"))[0]
    assert manager.binding_path(b)[:2] == (mod().PATH_CV, mod().LATENCY_EXACT)
    assert manager.binding_path(manager.get_bindings((51, "rate"))[0])[0] == mod().PATH_PARAM
    assert zs3["zs3-1"]["modulation"]["bindings"] == got
    assert plan.notice() == "LFO 1 → Random 1: 3 bindings moved"
    assert other.id == 52


def test_lfo_to_envelope_warns_of_the_polarity(cv_world, manager, renderer):
    lfo = zm(cv_world, "LFO", 50)
    manager.add_binding("zm:50:out", ctl(cv_world, 2, "cutoff"), depth=0.3)
    env = zm(cv_world, "Envelope", 51)
    plan = mrep.plan_replace(manager, lfo, env)
    assert not plan.clean and len(plan.moves) == 1 and not plan.drops
    text = plan.summary()
    assert text.startswith("Replace LFO 1 with Envelope 1?")
    assert text.splitlines()[1] == "Envelope 1 is unipolar: #2 cutoff moves one way (0..+depth, not ±depth)."
    assert plan.changes[0][1:] == ("#2 cutoff", False)
    mrep.apply_replace(manager, plan)
    assert states(manager) == [{"source": "zm:51:out", "target": [2, "cutoff"], "depth": 0.3}]
    # back: a unipolar source to a bipolar one
    lfo2 = zm(cv_world, "LFO", 52)
    plan = mrep.plan_replace(manager, env, lfo2)
    assert "LFO 2 is bipolar: #2 cutoff moves both ways (±depth, not 0..+depth)." in plan.summary()


def test_note_to_lfo_several_outputs_to_one(cv_world, manager, renderer):
    note = zm(cv_world, "Note", 50)
    manager.add_binding("zm:50:gate", manager.cv_target(6, "gate"), depth=1.0)
    manager.add_binding("zm:50:velocity", ctl(cv_world, 2, "cutoff"), depth=0.5)
    manager.add_binding("zm:50:pitch", ctl(cv_world, 2, "res"), depth=0.5)
    lfo = zm(cv_world, "LFO", 51)
    plan = mrep.plan_replace(manager, note, lfo)
    # the main output to the main output (gate => out), the others have none
    assert plan.source_map["zm:50:gate"] == "zm:51:out" and "zm:50:velocity" not in plan.source_map
    assert len(plan.moves) == 1 and len(plan.drops) == 2
    text = plan.summary()
    assert "Dropped (2 of 3)" in text and "no output for 'velocity'" in text and "no output for 'pitch'" in text
    # gate (unipolar) to a bipolar LFO: a polarity change too
    assert len(plan.changes) == 1
    zs3 = {"z": {"modulation": {"bindings": states(manager)}}}
    mrep.apply_replace(manager, plan, zs3)
    assert states(manager) == [{"source": "zm:51:out", "target": [6, "cv:gate"], "depth": 1.0}]
    assert zs3["z"]["modulation"]["bindings"] == states(manager)


def test_names_match_before_order(cv_world, manager, renderer):
    """Note => Note: every output to its namesake (not just the main one)"""
    n1 = zm(cv_world, "Note", 50)
    manager.add_binding("zm:50:pitch", ctl(cv_world, 2, "cutoff"), depth=0.5)
    manager.add_binding("zm:50:aftertouch", ctl(cv_world, 2, "res"), depth=0.5)
    n2 = zm(cv_world, "Note", 51)
    plan = mrep.plan_replace(manager, n1, n2)
    assert plan.clean and {m[1]["source"] for m in plan.moves} == {"zm:51:pitch", "zm:51:aftertouch"}


def lv2_modulator(world, pid=1):
    proc = world.chain_manager.processors[pid]
    proc.type, proc.eng_code, proc.name = "Modulator", "JV/AMS LFO", "AMS LFO"
    return proc


def test_an_lv2_modulator_to_zm_and_back(cv_world, manager, renderer):
    """A CV LFO plugin's output (port "sine") bound to a CV input: to a ZM LFO by order (sine => out),
    and back (out => the plugin's first output)"""
    plugin = lv2_modulator(cv_world)
    manager.refresh_port_sources()
    b = manager.add_binding("proc:1:sine", manager.cv_target(6, "gate"), depth=0.7)
    assert b is not None
    lfo = zm(cv_world, "LFO", 50)
    plan = mrep.plan_replace(manager, plugin, lfo)
    assert plan.clean and plan.source_map["proc:1:sine"] == "zm:50:out"
    mrep.apply_replace(manager, plan)
    assert states(manager) == [{"source": "zm:50:out", "target": [6, "cv:gate"], "depth": 0.7}]
    plan = mrep.plan_replace(manager, lfo, plugin)
    assert plan.clean and plan.source_map["zm:50:out"] == "proc:1:sine"
    mrep.apply_replace(manager, plan)
    assert states(manager) == [{"source": "proc:1:sine", "target": [6, "cv:gate"], "depth": 0.7}]
    assert manager.binding_path(manager.get_bindings()[0])[0] == mod().PATH_CV


def lane_processor(world, manager, pid, key="lfo", bipolar=True):
    """A Lua Sources-like modulator: a Python lane source it owns ("proc:<id>:<key>")"""
    proc = types.SimpleNamespace(id=pid, chain_id=7, controllers_dict={}, type="Modulator", eng_code="AT",
                                 name=f"Lua {pid}")
    world.chain_manager.processors[pid] = proc
    src = mod().ModulationSource(f"proc:{pid}:{key}", key.upper(), bipolar, owner=proc)
    manager.register_source(src)
    return proc


def test_refusals_drop_only_what_cant_move(cv_world, manager, renderer):
    """A rendered LFO on a CV input replaced by a Python lane (a CV input takes the renderer's sources
    only): dropped; its binding to a ring controller moves (Python sources go through the tick)"""
    lfo = zm(cv_world, "LFO", 50)
    manager.add_binding("zm:50:out", manager.cv_target(6, "gate"), depth=1.0)
    manager.add_binding("zm:50:out", ctl(cv_world, 2, "cutoff"), depth=0.2)
    lane = lane_processor(cv_world, manager, 70)
    plan = mrep.plan_replace(manager, lfo, lane)
    assert len(plan.drops) == 1 and len(plan.moves) == 1
    assert "a CV input can be modulated by CV outputs and ZM modulators only" in plan.drops[0][1]
    mrep.apply_replace(manager, plan)
    assert states(manager) == [{"source": "proc:70:lfo", "target": [2, "cutoff"], "depth": 0.2}]


def test_one_writer_per_controller(cv_world, manager, renderer):
    """Lane A and lane B both on a ring controller (Python sources: allowed); A replaced by a rendered
    LFO: B still writes it, so A's binding can't move (one writer per controller)"""
    a = lane_processor(cv_world, manager, 70, "a")
    lane_processor(cv_world, manager, 71, "b")
    assert manager.add_binding("proc:70:a", ctl(cv_world, 2, "cutoff"), depth=0.2) is not None
    assert manager.add_binding("proc:71:b", ctl(cv_world, 2, "cutoff"), depth=0.2) is not None
    lfo = zm(cv_world, "LFO", 50)
    plan = mrep.plan_replace(manager, a, lfo)
    assert len(plan.drops) == 1 and "one writer per controller" in plan.drops[0][1]
    # without B, the same replace is clean (the old binding itself isn't a second writer)
    manager.remove_bindings(source_id="proc:71:b")
    plan = mrep.plan_replace(manager, a, lfo)
    assert plan.clean and len(plan.moves) == 1


def test_a_cascade_onto_a_controller_the_new_one_lacks(cv_world, manager, renderer):
    lfo = zm(cv_world, "LFO", 50)
    zm(cv_world, "LFO", 52)
    manager.add_binding("zm:52:out", lfo.controllers_dict["phase"], depth=0.2)
    env = zm(cv_world, "Envelope", 51)
    plan = mrep.plan_replace(manager, lfo, env)
    assert len(plan.drops) == 1 and "Envelope 1 has no such controller" in plan.drops[0][1]
    zs3 = {"z": {"modulation": {"bindings": states(manager)}}}
    mrep.apply_replace(manager, plan, zs3)
    assert states(manager) == [] and zs3["z"]["modulation"]["bindings"] == []


def test_without_bindings_nothing_to_say(cv_world, manager, renderer):
    lfo = zm(cv_world, "LFO", 50)
    rnd = zm(cv_world, "Random", 51)
    plan = mrep.plan_replace(manager, lfo, rnd)
    assert plan.clean and plan.notice() is None


def test_long_summaries_stay_short():
    plan = mrep.ReplacePlan(types.SimpleNamespace(name="A"), types.SimpleNamespace(name="B"))
    plan.drops = [(None, f"target {i}") for i in range(7)]
    text = plan.summary()
    assert text.count("target") == 3 and "(+4 more)" in text and "Dropped (7 of 7)" in text


# ---------------------------------------------------------------------------
# The Qt flow: the question, YES / NO
# ---------------------------------------------------------------------------

class FakeUI:
    """ZynUI's confirm dialog and modify_chain's steps, on a stand-in"""

    def __init__(self, edit):
        self._gui = types.SimpleNamespace(in_gui_thread=lambda: True)
        self.chain_edit = edit
        self.confirmChanged = types.SimpleNamespace(emit=lambda: None)
        self._confirm_text, self._confirm_action, self._confirm_no_action = "", None, None
        self.infos, self.shown = [], []

    def show_info(self, text, ms=2500):
        self.infos.append(text)

    def chain_control(self, chain_id=None, processor=None, **kw):
        self.shown.append((chain_id, processor))


def qt_ui(edit):
    pytest.importorskip("PySide6.QtCore")
    from zynqt.ui import ZynUI
    ui = FakeUI(edit)
    for name in ("confirm", "_confirm_close", "confirmYes", "confirmNo", "_modify_chain_step"):
        setattr(ui, name, types.MethodType(getattr(ZynUI, name), ui))
    return ui


@pytest.mark.parametrize("answer", ["yes", "no", "back"])
def test_the_question_yes_no_back(answer):
    old = types.SimpleNamespace(name="LFO 1", eng_code="ZM/LFO")
    new = types.SimpleNamespace(name="Envelope 1", eng_code="ZM/Envelope")
    calls = []
    edit = types.SimpleNamespace(status={"chain_id": 1}, pending=True,
                                 finish_replace=lambda: calls.append("finish") or ("done", (1, new)),
                                 cancel_replace=lambda: calls.append("cancel") or ("cancelled", (1, old)))
    ui = qt_ui(edit)
    ui._modify_chain_step("confirm", "Replace LFO 1 with Envelope 1?\nPolarity changes: ...")
    assert ui._confirm_text.startswith("Replace LFO 1") and calls == []
    if answer == "yes":
        ui.confirmYes()
    else:
        ui.confirmNo()          # (BACK and the other ways out of the dialog call confirmNo)
    assert ui._confirm_text == "" and ui._confirm_action is None and ui._confirm_no_action is None
    if answer == "yes":
        assert calls == ["finish"] and ui.shown == [(1, new)]
    else:
        assert calls == ["cancel"] and ui.infos == ["LFO 1 kept"] and ui.shown == [(1, old)]
