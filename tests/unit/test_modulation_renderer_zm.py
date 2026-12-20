"""The modulation manager with the native renderer computing the ZM modulators (docs/zynmod.md "M2b"):
the configuration (a renderer modulator per ZM processor, its parameters from the controllers, its
outputs as renderer sources, its MIDI input: the modulation chain's zmop or the CC's devices, the
tempo), the routing (ZM outputs to CV inputs and jalv rings exactly, to ZM controllers as a cascade,
to other controllers through the tick with the monitor's value), the refusals (circles between
modulators, one writer per controller, loops through the zmop), the binding paths (M3's model),
amount and hold, the pickers, the fallback without the renderer, autoconnect's MIDI routes.

The renderer is a recording stand-in with zynmod.Renderer's interface (the real library: the native
tests, tests/native/zynmod/test_zm.py)."""

import types

import pytest

from tests.unit.test_modulation import FakeEngine, mod
from tests.unit.test_modulation_renderer import mon
from tests.unit.test_modulation_renderer_ring import RingRenderer, ctl, make_world
from tests.unit.test_zm_modulators import LibSeq, zm_proc


class ZMRenderer(RingRenderer):
    """RingRenderer with ZM modulators, their sources and parameter targets, MIDI inputs, the tempo"""

    def __init__(self, name="zynmod"):
        super().__init__(name)
        self.zms, self.midi, self.tempo = {}, {}, None

    def add_zm(self, kind):
        slot = self._free(self.zms, 32)
        self.zms[slot] = {"kind": kind, "midi": -1, "params": {}}
        return slot

    def remove_zm(self, slot):
        del self.zms[slot]
        for s in [s for s, cfg in self.sources.items() if isinstance(cfg, dict) and cfg.get("zm") == slot]:
            self.remove_source(s)
        for t in [t for t, cfg in self.targets.items() if cfg.get("zm") == slot]:
            self.remove_target(t)

    def set_zm_midi(self, slot, midi_in):
        self.zms[slot]["midi"] = midi_in

    def set_zm_param(self, slot, symbol, value):
        self.zms[slot]["params"][symbol] = value
        self.calls.append(("param", slot, symbol, value))

    def add_zm_source(self, zm, output="out"):
        slot = next(i for i in range(32, 64) if i not in self.sources)
        self.sources[slot] = {"zm": zm, "output": output}
        return slot

    def add_zm_target(self, zm, symbol, zmap, base):
        slot = next(i for i in range(32, 128) if i not in self.targets)
        self.targets[slot] = {"map": zmap.key(), "kind": zmap.kind, "base": base, "zm": zm, "param": symbol}
        return slot

    def add_midi_in(self):
        slot = self._free(self.midi, 16)
        self.midi[slot] = True
        return slot

    def remove_midi_in(self, slot):
        del self.midi[slot]
        for z in self.zms.values():
            if z["midi"] == slot:
                z["midi"] = -1

    def midi_in_port(self, slot):
        return f"{self.name}:midi_in_{slot}"

    def set_tempo(self, bpm, factor=1.0, beats_per_bar=4):
        self.tempo = (bpm, factor, beats_per_bar)


@pytest.fixture
def world():
    w = make_world()
    w.zynseq = types.SimpleNamespace(libseq=LibSeq(130.0, 1.0), bpb=3)
    # a controller of an engine without a ring (the tick's)
    proc = w.add(5, FakeEngine(), level={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    proc.engine = proc.controllers_dict["level"].engine
    proc.get_ctrl_screens = lambda: {"main": None}
    proc.get_ctrl_screen = lambda title, proc=proc: list(proc.controllers_dict.values())
    return w


@pytest.fixture
def graph():
    return {}


@pytest.fixture
def manager(world, graph):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    m.graph_fn = lambda: graph
    m.routes_requested = []
    m._request_routes = lambda midi=False: m.routes_requested.append(midi)
    world.modulation = m
    return m


@pytest.fixture
def renderer(manager):
    r = ZMRenderer()
    manager.set_renderer(r)
    return r


def mod_chain(chain_id=7, zmop=None, hold=False, amount=1.0):
    mm = types.SimpleNamespace(id=99, strip_amount=amount, strip_hold=hold)
    return types.SimpleNamespace(chain_id=chain_id, midi_chan=None if zmop is None else 0, zmop_index=zmop,
                                 midi_in=[f"ZynMidiRouter:ch{zmop}_out"] if zmop is not None else [],
                                 modulation_proc=mm, is_modulation=lambda: True)


def zm_entry(manager, proc):
    return manager._r_zm[proc.id]


def zm_slots(renderer, kind):
    return [s for s, z in renderer.zms.items() if z["kind"] == kind]


def source_slot(manager, sid):
    return manager._r_sources[sid][0]


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def test_zm_modulators_are_rendered_with_their_parameters(world, manager, renderer):
    lfo = zm_proc(world, "LFO", 50)
    note = zm_proc(world, "Note", 51)
    assert zm_slots(renderer, "LFO") == [zm_entry(manager, lfo)[0]] and zm_slots(renderer, "Note")
    params = renderer.zms[zm_entry(manager, lfo)[0]]["params"]
    assert params["rate"] == 1.0 and params["division"] == 7 and params["shape"] == 0
    # every output is a renderer source (the monitor shows them), marked rendered
    for s in lfo.zm_sources + note.zm_sources:
        assert s.rendered and s.id in manager._r_sources and not s.computed
    assert {cfg["output"] for cfg in renderer.sources.values()} >= {"out", "gate", "velocity", "pitch", "aftertouch"}
    # a controller change: the renderer's parameter at once (no table)
    commits = renderer.commits
    lfo.controllers_dict["rate"].set_value(4.5)
    assert params["rate"] == 4.5 and renderer.commits == commits
    lfo.controllers_dict["phase"].set_value(90)
    assert params["phase"] == 90
    # zynseq's tempo for the synced ones while the transport is stopped
    assert renderer.tempo == (130.0, 1.0, 3)
    world.zynseq.libseq.factor = 0.5
    manager.poll_renderer(force=True)
    assert renderer.tempo == (130.0, 0.5, 3)


def test_removing_a_zm_processor_removes_it_from_the_renderer(world, manager, renderer):
    lfo = zm_proc(world, "LFO", 50)
    manager.add_binding("zm:50:out", ctl(world, 2, "cutoff"))
    assert renderer.bindings
    lfo.engine.remove_processor(lfo)
    assert not renderer.zms and not renderer.bindings and 50 not in manager._r_zm
    assert not [cfg for cfg in renderer.sources.values() if isinstance(cfg, dict)]


def test_the_values_come_from_the_monitor(world, manager, renderer):
    lfo = zm_proc(world, "LFO", 50)
    src = manager.get_source("zm:50:out")
    assert src.get_value(0) is None                 # nothing read yet
    renderer.mon_sources = {source_slot(manager, src.id): mon(value=-0.25, vmin=-0.5, vmax=0.1)}
    manager.poll_renderer(force=True)
    assert src.get_value(123.0) == -0.25 and src.mon_range == (-0.5, 0.1)


# ---------------------------------------------------------------------------
# Routing: CV inputs, rings, cascades, the tick
# ---------------------------------------------------------------------------

@pytest.fixture
def cv_world(world):
    """A CV input to modulate (an envelope's gate)"""
    from tests.unit.test_modulation_renderer import CvEngine
    eng = CvEngine("ENV-01", cv_in=[("gate", 0.0, 10.0)], cv_out=[("out", 0.0, 1.0)])
    proc = world.add(6, eng)
    proc.engine = eng
    proc.get_ctrl_screens = lambda: {}
    return world


def test_a_note_gate_drives_a_cv_input_exactly(cv_world, manager, renderer):
    chain = mod_chain(zmop=3)
    zm_proc(cv_world, "Note", 51, chain)
    gate = manager.cv_target(6, "gate")
    b = manager.add_binding("zm:51:gate", gate, depth=1.0)
    assert b is not None and manager.last_refusal == ""
    assert manager.binding_path(b) == (mod().PATH_CV, mod().LATENCY_EXACT, "")
    cfg = renderer.bindings[manager._r_bindings[("zm:51:gate", 6, "cv:gate")][0]]
    assert renderer.sources[cfg["src"]] == {"zm": zm_entry(manager, cv_world.chain_manager.processors[51])[0],
                                            "output": "gate"}
    # the renderer's routes: its CV output to the gate; no audio route from a ZM source
    assert manager.get_renderer_routes() == ((renderer.target_port(cfg["tgt"]), "ENV-01:gate"),)
    # the MIDI: the chain's zmop into a renderer MIDI input
    assert manager.get_renderer_midi_routes() == ((("chain", 7), "zynmod:midi_in_0"),)
    assert renderer.zms[zm_entry(manager, cv_world.chain_manager.processors[51])[0]]["midi"] == 0
    assert True in manager.routes_requested


def test_zm_to_a_jalv_ring_and_the_tick_never_computes_it(world, manager, renderer):
    lfo = zm_proc(world, "LFO", 50)
    z = ctl(world, 2, "cutoff")
    b = manager.add_binding("zm:50:out", z, depth=0.5)
    assert b is not None
    assert manager.binding_path(b) == (mod().PATH_RING, mod().LATENCY_EXACT, "")
    assert manager.renderer_owns(z)
    assert [t for t in renderer.targets.values() if t.get("control") == z.graph_path]
    engine = world.chain_manager.processors[2].engine
    manager.tick()
    assert not getattr(engine, "records", None) and z.mod_offset is None    # nothing from the tick
    assert lfo.zm_sources[0].rendered


def test_zm_to_a_tick_target_reads_the_monitor(world, manager, renderer):
    zm_proc(world, "LFO", 50)
    z = ctl(world, 5, "level")
    b = manager.add_binding("zm:50:out", z, depth=0.4)
    assert b is not None
    assert manager.binding_path(b) == (mod().PATH_TICK, mod().LATENCY_TICK, "")
    assert not manager.renderer_owns(z) and not renderer.bindings
    renderer.mon_sources = {source_slot(manager, "zm:50:out"): mon(value=0.5, vmin=0.5, vmax=0.5)}
    manager.poll_renderer(force=True)
    manager.tick()
    assert z.mod_offset == pytest.approx(0.2)


def test_a_cascade_lfo_rate_by_another_lfo(world, manager, renderer):
    a = zm_proc(world, "LFO", 50)
    zm_proc(world, "LFO", 52)
    rate = a.controllers_dict["rate"]
    b = manager.add_binding("zm:52:out", rate, depth=0.3)
    assert b is not None
    assert manager.binding_path(b) == (mod().PATH_PARAM, mod().LATENCY_EXACT, "")
    (slot, config, z) = manager._r_ptargets[(50, "rate")]
    assert renderer.targets[slot]["zm"] == zm_entry(manager, a)[0] and renderer.targets[slot]["param"] == "rate"
    assert manager.renderer_owns(rate) and z is rate
    # its base: the renderer's (the controller's value), not sent elsewhere
    rate.set_value(2.0)
    assert renderer.targets[slot]["base"] == 2.0
    # the monitor's effective value for the indicator
    renderer.mon_targets = {slot: mon(value=3.0, pos=0.8, base=2.0)}
    manager.poll_renderer(force=True)
    assert rate.mod_offset == pytest.approx(0.8 - rate.value2pos(2.0))
    # a CV output can drive a ZM controller too (in the same callback)
    assert manager.add_binding("proc:1:sine", a.controllers_dict["phase"], depth=0.5) is not None
    assert (50, "phase") in manager._r_ptargets
    assert "LFO-01" in manager._extra_source_clients()


def test_circles_between_modulators_are_refused(world, manager, renderer):
    a, b, c = zm_proc(world, "LFO", 50), zm_proc(world, "LFO", 52), zm_proc(world, "Random", 53)
    assert manager.add_binding("zm:50:out", b.controllers_dict["rate"]) is not None
    assert manager.add_binding("zm:52:out", c.controllers_dict["rate"]) is not None
    assert manager.add_binding("zm:53:out", a.controllers_dict["rate"]) is None
    assert manager.last_refusal.startswith("feedback loop: LFO 1 modulates Random 1 already")
    assert manager.add_binding("zm:50:out", a.controllers_dict["phase"]) is None
    assert manager.last_refusal == "feedback loop: LFO 1 can't modulate its own controllers"
    # a restored state with a circle: the binding closing it is left out, with the reason
    b3 = mod().ModulationBinding("zm:53:out", 50, "rate")
    manager._set_bindings(manager.bindings + (b3,))
    path, latency, reason = manager.binding_path(b3)
    assert (path, latency) == (mod().PATH_PARAM, "") and "feedback loop" in reason


def test_one_writer_per_zm_controller(world, manager, renderer):
    a = zm_proc(world, "LFO", 50)
    zm_proc(world, "LFO", 52)
    lane = mod().ModulationSource("lane1")
    lane.push(0.5)
    manager.register_source(lane)
    assert manager.add_binding("zm:52:out", a.controllers_dict["rate"]) is not None
    assert manager.add_binding("lane1", a.controllers_dict["rate"]) is None
    assert manager.last_refusal.startswith("the renderer drives this controller")
    manager.remove_bindings(a.controllers_dict["rate"])
    assert manager.add_binding("lane1", a.controllers_dict["rate"]) is not None
    assert manager.add_binding("zm:52:out", a.controllers_dict["rate"]) is None
    assert manager.last_refusal.startswith("a Lua Source lane modulates this controller")
    # (the lane's binding: the tick, into the renderer's parameter through the engine)
    manager.tick()
    assert renderer.zms[zm_entry(manager, a)[0]]["params"]["rate"] > 1.0


def test_a_loop_through_the_zmop_is_refused(cv_world, manager, renderer, graph):
    """A note modulator reads ZynMidiRouter: a CV target that feeds ZynMidiRouter would close a loop"""
    zm_proc(cv_world, "Note", 51, mod_chain(zmop=3))
    graph["ENV-01"] = {"ZynMidiRouter"}
    assert manager.add_binding("zm:51:gate", manager.cv_target(6, "gate")) is None
    assert manager.last_refusal.startswith("feedback loop: ENV-01 feeds ZynMidiRouter")


def test_amount_and_hold(world, manager, renderer):
    chain = mod_chain(amount=0.5)
    zm_proc(world, "LFO", 50, chain)
    b = manager.add_binding("zm:50:out", ctl(world, 2, "cutoff"), depth=0.8)
    slot = manager._r_bindings[("zm:50:out", 2, "cutoff")][0]
    assert renderer.bindings[slot]["depth"] == pytest.approx(0.4)
    chain.modulation_proc.strip_amount = 0.25
    manager.strip_changed(chain.modulation_proc)
    assert renderer.bindings[slot]["depth"] == pytest.approx(0.2)
    chain.modulation_proc.strip_hold = True
    manager.strip_changed(chain.modulation_proc)
    assert not renderer.bindings and renderer.zms          # held: the bindings out, the modulator stays
    assert manager.binding_path(b)[:2] == (mod().PATH_RING, mod().LATENCY_EXACT)


# ---------------------------------------------------------------------------
# MIDI inputs
# ---------------------------------------------------------------------------

def test_midi_inputs_follow_the_chain_and_the_cc_device(world, manager, renderer):
    chain = mod_chain(zmop=None)
    note = zm_proc(world, "Note", 51, chain)
    cc = zm_proc(world, "CC", 52, chain)
    assert manager.zm_midi_spec(note) is None and manager.zm_midi_spec(cc) == ("devices", None)
    assert manager.get_renderer_midi_routes() == ((("devices", None), "zynmod:midi_in_0"),)
    assert renderer.zms[zm_entry(manager, note)[0]]["midi"] == -1
    # the chain gets a MIDI channel (a zmop): the next poll configures it
    chain.zmop_index, chain.midi_in = 4, ["ZynMidiRouter:ch4_out"]
    manager.poll_renderer(force=True)
    routes = dict(manager.get_renderer_midi_routes())
    assert set(routes) == {("chain", 7), ("devices", None)}
    assert renderer.zms[zm_entry(manager, note)[0]]["midi"] == int(routes[("chain", 7)].rsplit("_", 1)[1])
    # a device for the CC: its own input; "any" goes
    cc.engine.set_device(cc, "ALSA:/dev/x/in")
    assert set(dict(manager.get_renderer_midi_routes())) == {("chain", 7), ("device", "ALSA:/dev/x/in")}
    # the chain loses its channel
    chain.zmop_index, chain.midi_in = None, []
    manager.poll_renderer(force=True)
    assert set(dict(manager.get_renderer_midi_routes())) == {("device", "ALSA:/dev/x/in")}
    assert renderer.zms[zm_entry(manager, note)[0]]["midi"] == -1


def test_a_cc_with_the_chain_input_reads_the_devices_routed_to_its_chain(world, manager, renderer):
    """The chain input: the input devices routed to the chain's zmop, on the chain's channel (a synth
    chain's zmop drops CCs, so not its output); the renderer's channel follows the chain's while the
    CC's own channel is any"""
    from zyngine import zynmod_modulators as zmm
    chain = mod_chain(zmop=None)
    cc = zm_proc(world, "CC", 52, chain)
    cc.engine.set_device(cc, zmm.CC_DEVICE_CHAIN)
    assert manager.zm_midi_spec(cc) is None                 # no channel, no input
    assert manager.get_renderer_midi_routes() == ()
    chain.zmop_index, chain.midi_in, chain.midi_chan = 4, ["ZynMidiRouter:ch4_out"], 2
    manager.poll_renderer(force=True)
    spec = ("chain_cc", (7, 2))
    assert manager.zm_midi_spec(cc) == spec
    routes = dict(manager.get_renderer_midi_routes())
    assert set(routes) == {spec}
    slot = zm_entry(manager, cc)[0]
    assert renderer.zms[slot]["midi"] == int(routes[spec].rsplit("_", 1)[1])
    assert renderer.zms[slot]["params"]["channel"] == 3.0   # the chain's channel 3 (index 2)
    # it reads input devices: no ZynMidiRouter in the loop check
    assert manager._source_client(manager.get_source("zm:52:out")) == "zm:52"
    # the chain's channel changes: the spec and the renderer's channel follow
    chain.midi_chan = 5
    manager.poll_renderer(force=True)
    assert manager.zm_midi_spec(cc) == ("chain_cc", (7, 5)) and renderer.zms[slot]["params"]["channel"] == 6.0
    # its own channel wins over the chain's
    cc.controllers_dict["channel"].set_value("10")
    assert renderer.zms[slot]["params"]["channel"] == 10.0
    cc.controllers_dict["channel"].set_value("any")
    assert renderer.zms[slot]["params"]["channel"] == 6.0
    # back to any device: its channel "any" again
    cc.engine.set_device(cc, None)
    assert set(dict(manager.get_renderer_midi_routes())) == {("devices", None)}
    assert renderer.zms[slot]["params"]["channel"] == 0.0


def test_autoconnect_resolves_a_cc_chain_input_to_the_devices_routed_to_the_chain(monkeypatch):
    from zynautoconnect import zynthian_autoconnect as zac
    chain = types.SimpleNamespace(zmop_index=3, midi_in=["ZynMidiRouter:ch3_out"])
    devs = [types.SimpleNamespace(name=f"a2j:{i}", aliases=[f"ALSA:/dev/{i}/in"]) for i in range(3)]
    devs += [None, zac.fake_port("CV/Gate")]
    routed = {(3, 0), (3, 2), (3, 4)}
    monkeypatch.setattr(zac, "chain_manager", types.SimpleNamespace(get_chain=lambda cid: chain if cid == 7 else None),
                        raising=False)
    monkeypatch.setattr(zac, "devices_in", devs, raising=False)
    monkeypatch.setattr(zac, "lib_zyncore", types.SimpleNamespace(
        zmop_get_route_from=lambda iz, i: 1 if (iz, i) in routed else 0), raising=False)
    routes = ((("chain_cc", (7, 0)), "zynmod:midi_in_0"), (("chain_cc", (8, 0)), "zynmod:midi_in_1"))
    monkeypatch.setattr(zac, "state_manager",
                        types.SimpleNamespace(modulation=types.SimpleNamespace(get_renderer_midi_routes=lambda: routes)),
                        raising=False)
    required = {"zynmod:midi_in_0": set(), "zynmod:midi_in_1": set()}
    zac.add_renderer_midi_routes(required)
    assert required == {"zynmod:midi_in_0": {"a2j:0", "a2j:2"}, "zynmod:midi_in_1": set()}


def test_cc_smoothing_is_a_renderer_parameter(world, manager, renderer):
    cc = zm_proc(world, "CC", 52)
    slot = zm_entry(manager, cc)[0]
    assert renderer.zms[slot]["params"]["smooth_time"] == 0.0
    cc.controllers_dict["smooth_time"].set_value(0.1)
    assert renderer.zms[slot]["params"]["smooth_time"] == pytest.approx(0.1)


def test_first_autoconnect_run_has_zynseq_for_any_device(monkeypatch):
    """The internal devices (zynseq, the SMF player, CV/Gate) go into devices_in before the renderer's
    MIDI routes are resolved: a MIDI CC listening to any device has zynseq from the first run on (it
    used to get it only at the second run); CV/Gate's stand-in has no port and isn't routed"""
    import inspect
    from zynautoconnect import zynthian_autoconnect as zac

    class Jack:
        def get_ports(self, name, is_midi=False, is_output=False, is_input=False):
            if name in ("zynseq:output", "zynsmf:midi_out"):
                return [types.SimpleNamespace(name=name, aliases=[name])]
            return []
    devices = [None] * 27
    dev_a = types.SimpleNamespace(name="a2j:A [20] (capture): in", aliases=["ALSA:/dev/a/in"])
    devices[0] = dev_a
    monkeypatch.setattr(zac, "jclient", Jack(), raising=False)
    monkeypatch.setattr(zac, "devices_in", devices, raising=False)
    monkeypatch.setattr(zac, "update_midi_port_aliases", lambda port: False)
    routes = ((("devices", None), "zynmod:midi_in_0"), (("device", "CV/Gate"), "zynmod:midi_in_1"))
    monkeypatch.setattr(zac, "state_manager", types.SimpleNamespace(
        get_zmip_step_index=lambda: 25, get_zmip_seq_index=lambda: 24, get_zmip_int_index=lambda: 26,
        modulation=types.SimpleNamespace(get_renderer_midi_routes=lambda: routes)), raising=False)
    zac.add_internal_midi_devices()
    assert devices[25].name == "zynseq:output" and devices[24].name == "zynsmf:midi_out"
    assert isinstance(devices[26], zac.fake_port)
    required = {"zynmod:midi_in_0": set(), "zynmod:midi_in_1": set()}
    zac.add_renderer_midi_routes(required)
    assert required == {"zynmod:midi_in_0": {dev_a.name, "zynseq:output", "zynsmf:midi_out"},
                        "zynmod:midi_in_1": set()}
    # and midi_autoconnect does it in this order
    src = inspect.getsource(zac._midi_autoconnect)
    assert src.index("add_internal_midi_devices()") < src.index("add_renderer_midi_routes(required_routes)")


def test_autoconnect_resolves_the_renderers_midi_routes(monkeypatch):
    from zynautoconnect import zynthian_autoconnect as zac

    class Jack:
        def get_ports(self, name, is_midi=False, is_output=False, is_input=False):
            return [types.SimpleNamespace(name=name)] if name.startswith("ZynMidiRouter:") else []
    chain = types.SimpleNamespace(midi_in=["ZynMidiRouter:ch3_out"])
    dev_a = types.SimpleNamespace(name="a2j:A [20] (capture): in", aliases=["ALSA:/dev/a/in"])
    dev_b = types.SimpleNamespace(name="a2j:B [21] (capture): in", aliases=["ALSA:/dev/b/in"])
    routes = ((("chain", 7), "zynmod:midi_in_0"), (("device", "ALSA:/dev/b/in"), "zynmod:midi_in_1"),
              (("devices", None), "zynmod:midi_in_2"))
    monkeypatch.setattr(zac, "jclient", Jack(), raising=False)
    monkeypatch.setattr(zac, "chain_manager", types.SimpleNamespace(get_chain=lambda cid: chain if cid == 7 else None),
                        raising=False)
    monkeypatch.setattr(zac, "devices_in", [dev_a, None, dev_b], raising=False)
    monkeypatch.setattr(zac, "state_manager",
                        types.SimpleNamespace(modulation=types.SimpleNamespace(get_renderer_midi_routes=lambda: routes)),
                        raising=False)
    required = {f"zynmod:midi_in_{i}": set() for i in range(3)}
    zac.add_renderer_midi_routes(required)
    assert required == {"zynmod:midi_in_0": {"ZynMidiRouter:ch3_out"}, "zynmod:midi_in_1": {dev_b.name},
                        "zynmod:midi_in_2": {dev_a.name, dev_b.name}}


# ---------------------------------------------------------------------------
# Pickers and the graph model
# ---------------------------------------------------------------------------

def test_pickers_offer_zm_sources_where_cv_sources_go_and_their_tick_targets(cv_world, manager, renderer):
    from zyngui import zynthian_modulation_ui as mui
    a = zm_proc(cv_world, "LFO", 50)
    zm_proc(cv_world, "LFO", 52)
    gate = manager.cv_target(6, "gate")
    ids = [e["id"] for e in mui.list_sources(manager, target=gate)]
    assert "zm:50:out" in ids and "proc:1:sine" in ids
    ids = [e["id"] for e in mui.list_sources(manager, target=a.controllers_dict["rate"])]
    assert "zm:52:out" in ids and "zm:50:out" not in ids            # not onto itself
    procs = [cv_world.chain_manager.processors[i] for i in (2, 5, 6)] + [a]
    choices = {p.id: [z.symbol for z in zs] for p, zs in mui.target_choices(procs, manager,
                                                                             manager.get_source("zm:52:out"))}
    assert "cv:gate" in choices[6] and "cutoff" in choices[2] and "level" in choices[5]
    assert "rate" in choices[50]
    # a CV output: its targets plus the ZM controllers, no tick targets
    choices = {p.id: [z.symbol for z in zs] for p, zs in mui.target_choices(procs, manager,
                                                                             manager.get_source("proc:1:sine"))}
    assert 5 not in choices and "rate" in choices[50]


def test_the_graph_model_shows_the_paths(world, manager, renderer):
    from zyngui import zynthian_mod_graph as mg
    a = zm_proc(world, "LFO", 50)
    zm_proc(world, "LFO", 52)
    manager.add_binding("zm:50:out", ctl(world, 2, "cutoff"))
    manager.add_binding("zm:52:out", a.controllers_dict["rate"])
    manager.add_binding("zm:50:out", ctl(world, 5, "level"))
    world.chains = {}
    world.chain_manager.chains = {}
    g = mg.build_mod_graph(manager, world.chain_manager)
    paths = {(e.source.id, e.target.key): (e.path, e.latency, e.state) for e in g.edges}
    assert paths[("zm:50:out", (2, "cutoff"))] == (mod().PATH_RING, "exact", "active")
    assert paths[("zm:52:out", (50, "rate"))] == (mod().PATH_PARAM, "exact", "active")
    assert paths[("zm:50:out", (5, "level"))] == (mod().PATH_TICK, "tick", "active")


# ---------------------------------------------------------------------------
# Fallback
# ---------------------------------------------------------------------------

def test_without_zm_support_or_renderer_python_computes(cv_world, manager):
    zm_proc(cv_world, "LFO", 50)
    src = manager.get_source("zm:50:out")
    assert not src.rendered and src.computed and src.get_value(0.0) is not None
    assert manager.add_binding("zm:50:out", manager.cv_target(6, "gate") or types.SimpleNamespace()) is None
    # a renderer without ZM modulators (an older library): Python's values too
    manager.set_renderer(RingRenderer())
    assert not src.rendered and src.get_value(0.0) is not None
    assert manager.binding_path(mod().ModulationBinding("zm:50:out", 6, "cv:gate"))[1] == ""


def test_stopping_the_renderer_gives_the_values_back_to_python(world, manager, renderer):
    zm_proc(world, "LFO", 50)
    src = manager.get_source("zm:50:out")
    b = manager.add_binding("zm:50:out", ctl(world, 2, "cutoff"))
    assert src.rendered
    manager.stop_renderer()
    assert not src.rendered and src.computed and src.get_value(0.0) is not None
    assert manager.binding_path(b) == (mod().PATH_TICK, mod().LATENCY_TICK, "")


def test_an_envelope_is_rendered_gated_by_its_chains_notes(cv_world, manager, renderer):
    """The ZM Envelope: a renderer modulator with its parameters, reading its chain's zmop (the notes
    gate it), its output exact on a CV input"""
    chain = mod_chain(zmop=3)
    env = zm_proc(cv_world, "Envelope", 55, chain)
    slot = zm_entry(manager, env)[0]
    assert renderer.zms[slot]["kind"] == "Envelope" and manager.zm_midi_spec(env) == ("chain", 7)
    params = renderer.zms[slot]["params"]
    assert (params["attack"], params["sustain"], params["retrigger"], params["polarity"], params["key_center"]) == \
        (0.01, 0.7, 0, 1, 60)
    env.controllers_dict["release"].set_value("2 s")
    assert params["release"] == 2.0
    src = manager.get_source("zm:55:out")
    assert src.rendered and not src.computed
    b = manager.add_binding("zm:55:out", manager.cv_target(6, "gate"), depth=1.0)
    assert b is not None and manager.binding_path(b) == (mod().PATH_CV, mod().LATENCY_EXACT, "")
    # a cascade onto its attack (a ZM controller of a rendered modulator)
    lfo = zm_proc(cv_world, "LFO", 56, chain)
    b2 = manager.add_binding("zm:56:out", env.controllers_dict["attack"], depth=0.2)
    assert b2 is not None and manager.binding_path(b2)[0] == mod().PATH_PARAM
    assert lfo.id in manager._r_zm
