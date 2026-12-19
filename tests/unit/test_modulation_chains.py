"""Modulation chains (docs/modulation.md "Modulation chains"): the strip's amount and hold in the
maths of the modulation manager's tick and of the renderer's configuration (amount through the depth
fast path, hold through a new table); the Modulator rule and its overrides; the modulator
categories.

The manager runs on test_modulation's World (processors with controllers); a processor of a
modulation chain has a chain whose modulation_proc is the strip (strip_amount, strip_hold as the
MM engine keeps them)."""

import types

import pytest

from tests.unit.test_modulation import FakeEngine, World, mod, fixed_source
from tests.unit.test_modulation_renderer import FakeRenderer, CvEngine


def strip(proc_id=100, amount=1.0, hold=False):
    return types.SimpleNamespace(id=proc_id, strip_amount=amount, strip_hold=hold)


def in_modulation_chain(proc, mm):
    proc.chain = types.SimpleNamespace(modulation_proc=mm)
    return proc


@pytest.fixture
def world():
    return World()


@pytest.fixture
def manager(world):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    return m


def owned_source(m, sid, owner, value):
    s = mod().ModulationSource(sid, owner=owner)
    s.push(value)
    m.register_source(s)
    return s


# ---------------------------------------------------------------------------
# The strip's factor
# ---------------------------------------------------------------------------

def test_strip_scale():
    from zyngine.zynthian_engine_modulation_strip import strip_scale
    assert strip_scale(None) == 1.0
    assert strip_scale(strip(amount=0.25)) == 0.25
    assert strip_scale(strip(amount=0.25, hold=True)) is None


def test_source_strip_comes_from_the_owners_chain(world, manager):
    mm = strip()
    owner = in_modulation_chain(world.add(5, FakeEngine()), mm)
    s = owned_source(manager, "lane", owner, 0.5)
    assert manager.source_strip(s) is mm
    # a port source finds its processor by id
    p = mod().PortSource("proc:5:out", "cv", 5, "out")
    assert manager.source_strip(p) is mm
    # sources without a processor, or of other chains: none
    assert manager.source_strip(fixed_source(manager, "free", 0.5)) is None
    other = world.add(6, FakeEngine())
    other.chain = types.SimpleNamespace(modulation_proc=None)
    assert manager.source_strip(owned_source(manager, "other", other, 0.1)) is None


# ---------------------------------------------------------------------------
# The tick
# ---------------------------------------------------------------------------

def test_amount_scales_the_depth_in_the_tick(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    mm = strip(amount=0.5)
    owner = in_modulation_chain(world.add(5, FakeEngine()), mm)
    owned_source(manager, "lfo", owner, 1.0)
    manager.add_binding("lfo", (1, "cutoff"), depth=0.4)
    manager.tick()
    assert e.sent[-1] == ("cutoff", pytest.approx(0.7))        # 0.5 + 0.4 x 0.5 x 1.0
    assert manager.effective_depth(manager.bindings[0]) == pytest.approx(0.2)
    mm.strip_amount = 1.0
    manager.strip_changed(mm)
    manager.tick()
    assert e.sent[-1] == ("cutoff", pytest.approx(0.9))
    mm.strip_amount = 0.0
    manager.tick()
    assert e.sent[-1] == ("cutoff", pytest.approx(0.5))
    assert p.controllers_dict["cutoff"].value == 0.5            # the base never moves


def test_hold_returns_the_target_to_its_base_and_release_resumes(world, manager):
    e = FakeEngine()
    p = world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    z = p.controllers_dict["cutoff"]
    mm = strip()
    owner = in_modulation_chain(world.add(5, FakeEngine()), mm)
    owned_source(manager, "lfo", owner, 1.0)
    manager.add_binding("lfo", z, depth=0.25)
    manager.tick()
    assert z.is_modulated() and e.sent[-1] == ("cutoff", pytest.approx(0.75))
    mm.strip_hold = True
    manager.strip_changed(mm)
    assert manager.is_held(manager.bindings[0]) and manager.effective_depth(manager.bindings[0]) is None
    manager.tick()
    assert not z.is_modulated() and e.sent[-1] == ("cutoff", 0.5)
    # the binding stays (stored, shown): only suspended
    assert len(manager.get_bindings(z)) == 1
    mm.strip_hold = False
    manager.strip_changed(mm)
    manager.tick()
    assert z.is_modulated() and e.sent[-1] == ("cutoff", pytest.approx(0.75))


def test_sources_outside_a_modulation_chain_are_unaffected(world, manager):
    e = FakeEngine()
    world.add(1, e, cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5},
              level={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    mm = strip(amount=0.0, hold=True)
    owner = in_modulation_chain(world.add(5, FakeEngine()), mm)
    owned_source(manager, "held", owner, 1.0)
    fixed_source(manager, "free", 1.0)
    manager.add_binding("held", (1, "cutoff"), depth=0.4)
    manager.add_binding("free", (1, "level"), depth=0.4)
    manager.tick()
    assert dict(e.sent) == {"level": pytest.approx(0.9)}


def test_amount_leaves_set_bindings_alone_hold_suspends_them(world, manager):
    e = FakeEngine()
    p = world.add(1, e, level={"value_min": 0, "value_max": 100, "value": 0})
    mm = strip(amount=0.1)
    owner = in_modulation_chain(world.add(5, FakeEngine()), mm)
    s = owned_source(manager, "cc", owner, 1.0)
    s.bipolar = False
    manager.add_binding("cc", (1, "level"), depth=1.0, mode="set")
    manager.tick()
    assert p.controllers_dict["level"].value == 100
    mm.strip_hold = True
    s.push(0.0)
    manager.tick()
    assert p.controllers_dict["level"].value == 100           # held: not set


# ---------------------------------------------------------------------------
# The renderer (zynmod): amount through the depth fast path, hold through a new table
# ---------------------------------------------------------------------------

@pytest.fixture
def cv_world():
    w = World()
    for pid, engine in ((1, CvEngine("LFO-01", cv_out=[("sine", -1.0, 1.0)])),
                        (2, CvEngine("VCF-01", cv_in=[("freq", -5.0, 5.0)]))):
        w.add(pid, engine).engine = engine
    return w


@pytest.fixture
def cv_manager(cv_world):
    m = mod().ModulationManager(cv_world)
    m._start = lambda: None
    m.graph_fn = lambda: {}
    return m


def test_renderer_amount_fast_path_and_hold_table(cv_world, cv_manager):
    mm = strip(amount=0.5)
    in_modulation_chain(cv_world.chain_manager.processors[1], mm)
    r = FakeRenderer()
    cv_manager.set_renderer(r)
    z = cv_manager.cv_target(2, "freq")
    b = cv_manager.add_binding("proc:1:sine", z, depth=0.4)
    assert b is not None
    [slot] = r.bindings
    assert r.bindings[slot]["depth"] == pytest.approx(0.2)     # depth x amount
    # amount: the renderer's depth at once, no new table
    commits = r.commits
    mm.strip_amount = 0.25
    cv_manager.strip_changed(mm)
    assert r.bindings[slot]["depth"] == pytest.approx(0.1) and r.commits == commits
    # the binding's own depth (the detail view): scaled too
    cv_manager.set_binding_depth(b, -0.8)
    assert r.bindings[slot]["depth"] == pytest.approx(-0.2) and b.depth == -0.8
    # hold: the binding out of the table (a commit), its target back to the base
    mm.strip_hold = True
    cv_manager.strip_changed(mm)
    assert r.bindings == {} and r.commits > commits
    assert len(cv_manager.bindings) == 1
    # released: back in, with the current amount
    mm.strip_hold = False
    cv_manager.strip_changed(mm)
    [slot] = r.bindings
    assert r.bindings[slot]["depth"] == pytest.approx(-0.2)


def test_chain_activity_is_the_largest_bound_source_value_after_the_amount(world, manager):
    world.add(1, FakeEngine(), cutoff={"value_min": 0.0, "value_max": 1.0, "value": 0.5})
    p1 = world.add(5, FakeEngine())
    p2 = world.add(6, FakeEngine())
    owned_source(manager, "a", p1, -0.75)
    owned_source(manager, "b", p2, 0.25)
    owned_source(manager, "idle", p2, 1.0)                          # bound to nothing
    owned_source(manager, "c", world.add(7, FakeEngine()), 1.0)    # another chain's
    for sid in ("a", "b", "c"):
        manager.add_binding(sid, (1, "cutoff"), depth=0.1)
    mm = strip(amount=0.5)
    chain = types.SimpleNamespace(get_processors=lambda: [p1, p2], modulation_proc=mm)
    assert manager.chain_activity(chain) == pytest.approx(0.375)    # 0.75 x 0.5
    mm.strip_hold = True
    assert manager.chain_activity(chain) == 0.0
    assert manager.chain_activity(types.SimpleNamespace(get_processors=lambda: [])) == 0.0


# ---------------------------------------------------------------------------
# The Modulator rule
# ---------------------------------------------------------------------------

def lv2():
    from zyngine import zynthian_lv2
    return zynthian_lv2


AMS = {
    # (name, port counts) as the AMS plugins have them
    "LFO": ("AMS LFO", dict(audio_in=0, audio_out=0, cv_in=1, cv_out=6, ctl_out=0, midi_in=0)),
    "LFO2": ("AMS LFO2 Freq", dict(audio_in=0, audio_out=0, cv_in=1, cv_out=6, ctl_out=0, midi_in=0)),
    "MLFO": ("AMS Multiphase LFO", dict(audio_in=0, audio_out=0, cv_in=2, cv_out=8, ctl_out=0, midi_in=0)),
    "ENV": ("AMS ENV", dict(audio_in=0, audio_out=0, cv_in=2, cv_out=2, ctl_out=0, midi_in=0)),
    "AENV": ("AMS Advanced ENV", dict(audio_in=0, audio_out=0, cv_in=2, cv_out=2, ctl_out=0, midi_in=0)),
    "VCO": ("AMS VCO2", dict(audio_in=0, audio_out=1, cv_in=3, cv_out=0, ctl_out=0, midi_in=0)),
    "VCF": ("AMS VCF", dict(audio_in=1, audio_out=1, cv_in=3, cv_out=0, ctl_out=0, midi_in=0)),
    "VCA": ("AMS VCA lin", dict(audio_in=2, audio_out=1, cv_in=2, cv_out=0, ctl_out=0, midi_in=0)),
}


@pytest.mark.parametrize("key,expected", [("LFO", True), ("LFO2", True), ("MLFO", True), ("ENV", True),
                                          ("AENV", True), ("VCO", False), ("VCF", False), ("VCA", False)])
def test_the_ams_set(key, expected):
    name, ports = AMS[key]
    info = {"NAME": name, "TITLE": name, "URL": f"urn:ams:{key}", "PORTS": ports, "TYPE": "Audio Effect"}
    assert lv2().is_modulator(f"JV/{name}", info, overrides={}) is expected


def test_the_rule_needs_an_output_and_no_audio():
    z = lv2()
    assert not z.is_modulator_ports(None)
    assert not z.is_modulator_ports(dict(audio_in=0, audio_out=0, cv_in=2, cv_out=0, ctl_out=0))
    assert z.is_modulator_ports(dict(audio_in=0, audio_out=0, cv_in=0, cv_out=0, ctl_out=1))
    assert not z.is_modulator_ports(dict(audio_in=1, audio_out=0, cv_in=0, cv_out=3, ctl_out=0))


def test_overrides_both_ways_by_uri_or_key():
    z = lv2()
    lfo = {"NAME": "AMS LFO", "URL": "urn:ams:LFO", "PORTS": AMS["LFO"][1]}
    vco = {"NAME": "AMS VCO2", "URL": "urn:ams:VCO", "PORTS": AMS["VCO"][1]}
    assert not z.is_modulator("JV/AMS LFO", lfo, overrides={"urn:ams:LFO": False})
    assert z.is_modulator("JV/AMS VCO2", vco, overrides={"JV/AMS VCO2": True})
    # without port data (no rescan yet): only an override makes one
    assert not z.is_modulator("JV/Old", {"URL": "urn:old"}, overrides={})


def test_user_overrides_file(tmp_path, monkeypatch):
    z = lv2()
    f = tmp_path / "modulator_overrides.json"
    monkeypatch.setattr(z, "MODULATOR_OVERRIDES_FILE", str(f))
    monkeypatch.setattr(z, "MODULATOR_OVERRIDES", {"urn:a": True, "urn:b": True})
    monkeypatch.setattr(z, "_modulator_overrides", (None, {}))
    assert z.get_modulator_overrides() == {"urn:a": True, "urn:b": True}
    f.write_text('{"urn:b": false, "JV/C": true}')
    assert z.get_modulator_overrides() == {"urn:a": True, "urn:b": False, "JV/C": True}


def test_lua_sources_and_categories(monkeypatch):
    z = lv2()
    engines = {
        "AT": {"TITLE": "Lua Sources", "TYPE": "MIDI Tool", "CAT": "Sequencer", "ENABLED": True},
        "AT/Basic LFO": {"TITLE": "Basic LFO", "TYPE": "MIDI Tool", "CAT": "Automation", "ENABLED": True},
        "AT/Euclidean": {"TITLE": "Euclidean", "TYPE": "MIDI Tool", "CAT": "Sequencer", "ENABLED": True},
        "JV/AMS LFO": {"NAME": "AMS LFO", "TITLE": "AMS LFO", "URL": "urn:ams:LFO", "TYPE": "Audio Generator",
                       "CAT": "Oscillator", "ENABLED": False, "PORTS": AMS["LFO"][1]},
        "JV/AMS ENV": {"NAME": "AMS ENV", "TITLE": "AMS ENV", "URL": "urn:ams:ENV", "TYPE": "Audio Effect",
                       "CAT": "Modulation", "ENABLED": True, "PORTS": AMS["ENV"][1]},
        "JV/AMS VCO2": {"NAME": "AMS VCO2", "TITLE": "AMS VCO2", "URL": "urn:ams:VCO", "TYPE": "Audio Generator",
                        "CAT": "Oscillator", "ENABLED": True, "PORTS": AMS["VCO"][1]},
        "ZY": {"TITLE": "ZynAddSubFX", "TYPE": "MIDI Synth", "CAT": "Synth", "ENABLED": True},
    }
    monkeypatch.setattr(z, "engines", engines)
    monkeypatch.setattr(z, "get_modulator_overrides", lambda: {})
    mods = z.get_modulator_engines()
    assert {k: v["CAT"] for k, v in mods.items()} == {
        "AT": "Lua Sources", "AT/Basic LFO": "Lua Sources", "JV/AMS LFO": "LFO", "JV/AMS ENV": "Envelope"}
    # copies: the engine's own type and category stay
    assert engines["JV/AMS LFO"]["CAT"] == "Oscillator" and mods["JV/AMS LFO"]["TYPE"] == "Audio Generator"
    assert set(z.engine_categories["Modulator"]) >= {"LFO", "Envelope", "Random", "Sequencer", "Utility",
                                                     "Lua Sources"}


@pytest.mark.parametrize("name,cat", [("AMS LFO", "LFO"), ("AMS Advanced ENV", "Envelope"), ("ADSR", "Envelope"),
                                      ("Sample & Hold", "Random"), ("Noise S&H", "Random"),
                                      ("Step Sequencer CV", "Sequencer"), ("CV Mixer", "Utility")])
def test_modulator_category(name, cat):
    assert lv2().modulator_category(f"JV/{name}", {"TITLE": name, "NAME": name}) == cat
