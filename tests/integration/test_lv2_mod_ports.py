"""The ports a plugin offers to modulation (docs/zynmod.md "Port metadata"): its LV2 CV ports and
control outputs with their ranges and properties (zynthian_lv2.get_plugin_mod_ports), cached per
plugin URI until the LV2 data is reloaded, and the jalv engine's view of them.

A throw-away LV2_PATH holds a fake plugin (TTL only: lilv doesn't need the binary to describe ports),
shaped like the jalv fork's tpi-probe.lv2 plus CV outputs and control outputs.
Needs the real lilv binding: skipped where tests/bootstrap.py had to stub it.
"""

import os
import types

import pytest

pytestmark = pytest.mark.integration

PLUGIN_URI = "urn:zyntest:modports"

MANIFEST = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<{uri}> a lv2:Plugin ; lv2:binary <plugin.so> ; rdfs:seeAlso <plugin.ttl> .
"""

PLUGIN_TTL = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix doap: <http://usefulinc.com/ns/doap#> .
@prefix rdf:  <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix pprops: <http://lv2plug.in/ns/ext/port-props#> .
<{uri}> a lv2:Plugin ; doap:name "Mod ports" ;
  lv2:port [ a lv2:InputPort, lv2:ControlPort ; lv2:index 0 ; lv2:symbol "ctl" ; lv2:name "Control" ;
             lv2:default 0.0 ; lv2:minimum -1000.0 ; lv2:maximum 1000.0 ] ,
           [ a lv2:InputPort, lv2:CVPort ; lv2:index 1 ; lv2:symbol "cv" ; lv2:name "CV in" ;
             lv2:default 0.0 ; lv2:minimum -1.0 ; lv2:maximum 1.0 ] ,
           [ a lv2:OutputPort, lv2:AudioPort ; lv2:index 2 ; lv2:symbol "cv_out" ; lv2:name "CV seen" ] ,
           [ a lv2:OutputPort, lv2:CVPort ; lv2:index 3 ; lv2:symbol "cv_gen" ; lv2:name "CV generator" ] ,
           [ a lv2:OutputPort, lv2:CVPort ; lv2:index 4 ; lv2:symbol "env" ; lv2:name "Envelope" ;
             lv2:minimum 0.0 ; lv2:maximum 10.0 ] ,
           [ a lv2:OutputPort, lv2:ControlPort ; lv2:index 5 ; lv2:symbol "level" ; lv2:name "Level" ;
             lv2:default 0.1 ; lv2:minimum 0.001 ; lv2:maximum 1.0 ; lv2:portProperty pprops:logarithmic ] ,
           [ a lv2:OutputPort, lv2:ControlPort ; lv2:index 6 ; lv2:symbol "gate" ; lv2:name "Gate" ;
             lv2:minimum 0 ; lv2:maximum 1 ; lv2:portProperty lv2:toggled ] ,
           [ a lv2:OutputPort, lv2:ControlPort ; lv2:index 7 ; lv2:symbol "step" ; lv2:name "Step" ;
             lv2:minimum 0 ; lv2:maximum 2 ; lv2:portProperty lv2:integer, lv2:enumeration ;
             lv2:scalePoint [ rdfs:label "B" ; rdf:value 1 ] , [ rdfs:label "A" ; rdf:value 0 ] ] ,
           [ a lv2:OutputPort, lv2:ControlPort ; lv2:index 8 ; lv2:symbol "latency" ; lv2:name "Latency" ;
             lv2:portProperty lv2:reportsLatency ; lv2:designation lv2:latency ] ,
           [ a lv2:OutputPort, lv2:ControlPort ; lv2:index 9 ; lv2:symbol "raw" ; lv2:name "Raw" ]
           {extra} .
"""

EXTRA_PORT = """, [ a lv2:InputPort, lv2:CVPort ; lv2:index 10 ; lv2:symbol "cv2" ; lv2:name "CV in 2" ]"""


def write_plugin(bundle, extra=""):
    (bundle / "manifest.ttl").write_text(MANIFEST.format(uri=PLUGIN_URI))
    (bundle / "plugin.ttl").write_text(PLUGIN_TTL.format(uri=PLUGIN_URI, extra=extra))


@pytest.fixture
def lv2(tmp_path, monkeypatch):
    from tests.bootstrap import STUBBED_MODULES
    if "lilv" in STUBBED_MODULES:
        pytest.skip("needs the lilv binding (stubbed here)")
    from zyngine import zynthian_lv2 as z
    system = tmp_path / "system"
    bundle = system / "modports.lv2"
    bundle.mkdir(parents=True)
    write_plugin(bundle)
    monkeypatch.setenv("LV2_PATH", str(system))
    monkeypatch.setattr(z, "LV2_STAMP_FILE", str(tmp_path / "lv2.stamp"))
    z.init_lilv()
    yield types.SimpleNamespace(z=z, bundle=bundle, tmp=tmp_path)
    monkeypatch.undo()
    z.init_lilv()


def test_cv_ports_with_and_without_ranges(lv2):
    assert lv2.z.get_plugin_cv_ports(PLUGIN_URI) == [
        {"symbol": "cv", "name": "CV in", "index": 1, "is_input": True, "min": -1.0, "max": 1.0, "default": 0.0},
        {"symbol": "cv_gen", "name": "CV generator", "index": 3, "is_input": False,
         "min": None, "max": None, "default": None},
        {"symbol": "env", "name": "Envelope", "index": 4, "is_input": False, "min": 0.0, "max": 10.0,
         "default": None},
    ]


def test_control_outputs_with_ranges_and_properties(lv2):
    outs = {p["symbol"]: p for p in lv2.z.get_plugin_control_output_ports(PLUGIN_URI)}
    assert list(outs) == ["level", "gate", "step", "latency", "raw"]
    level = outs["level"]
    assert (level["name"], level["index"], level["min"], level["max"], level["default"]) == \
        ("Level", 5, pytest.approx(0.001), 1.0, pytest.approx(0.1))
    assert level["is_logarithmic"] and not level["is_toggled"] and not level["is_latency"]
    assert outs["gate"]["is_toggled"]
    step = outs["step"]
    assert step["is_integer"] and step["is_enumeration"]
    assert step["scale_points"] == [{"label": "A", "value": 0}, {"label": "B", "value": 1}]
    assert outs["latency"]["is_latency"]
    assert (outs["raw"]["min"], outs["raw"]["max"]) == (None, None)


def test_control_output_symbols_stay_as_before(lv2):
    """get_plugin_control_outputs (the jalv engine's dynamic ranges, value followers): symbols only"""
    assert lv2.z.get_plugin_control_outputs(PLUGIN_URI) == ["level", "gate", "step", "latency", "raw"]


def test_audio_and_control_inputs_are_not_modulation_ports(lv2):
    ports = lv2.z.get_plugin_mod_ports(PLUGIN_URI)
    symbols = {p["symbol"] for kind in ports.values() for p in kind}
    assert "ctl" not in symbols and "cv_out" not in symbols


def test_lilv_is_queried_once_per_plugin(lv2, monkeypatch):
    calls = []
    orig = lv2.z._get_plugin_mod_ports
    monkeypatch.setattr(lv2.z, "_get_plugin_mod_ports", lambda url: calls.append(url) or orig(url))
    lv2.z.plugin_mod_ports_cache.clear()
    first = lv2.z.get_plugin_cv_ports(PLUGIN_URI)
    lv2.z.get_plugin_control_outputs(PLUGIN_URI)
    assert lv2.z.get_plugin_mod_ports(PLUGIN_URI)["cv"] == first
    assert calls == [PLUGIN_URI]


def test_callers_get_their_own_copy(lv2):
    lv2.z.get_plugin_cv_ports(PLUGIN_URI)[0]["min"] = 99
    lv2.z.get_plugin_control_output_ports(PLUGIN_URI)[2]["scale_points"].clear()
    assert lv2.z.get_plugin_cv_ports(PLUGIN_URI)[0]["min"] == -1.0
    assert len(lv2.z.get_plugin_control_output_ports(PLUGIN_URI)[2]["scale_points"]) == 2


def test_unknown_plugin_has_none_and_isnt_cached(lv2):
    assert lv2.z.get_plugin_mod_ports("urn:zyntest:missing") == {"cv": [], "ctl_out": []}
    assert "urn:zyntest:missing" not in lv2.z.plugin_mod_ports_cache


def test_cache_is_dropped_when_lv2_data_is_reloaded(lv2):
    """The cache lives in memory per LV2 generation: an updated plugin is described anew (there is no
    file to upgrade)"""
    assert len(lv2.z.get_plugin_cv_ports(PLUGIN_URI)) == 3
    write_plugin(lv2.bundle, EXTRA_PORT)
    (lv2.tmp / "lv2.stamp").write_text("")
    os.utime(lv2.tmp / "lv2.stamp", ns=(1, 1))
    assert lv2.z.check_lv2_changes()
    assert [p["symbol"] for p in lv2.z.get_plugin_cv_ports(PLUGIN_URI)] == ["cv", "cv_gen", "env", "cv2"]


def make_engine(jackname=None):
    from zyngine.zynthian_engine_jalv import zynthian_engine_jalv
    engine = zynthian_engine_jalv.__new__(zynthian_engine_jalv)
    engine.plugin_url = PLUGIN_URI
    engine.plugin_name = "Mod ports"
    engine.jackname = jackname
    return engine


def test_jalv_engine_lists_its_modulation_ports_with_jack_names(lv2):
    ports = make_engine("Mod_ports-01").get_modulation_ports()
    assert [(p["symbol"], p["port"]) for p in ports["cv_in"]] == [("cv", "Mod_ports-01:cv")]
    assert [(p["symbol"], p["port"]) for p in ports["cv_out"]] == [
        ("cv_gen", "Mod_ports-01:cv_gen"), ("env", "Mod_ports-01:env")]
    assert [p["symbol"] for p in ports["ctl_out"]] == ["level", "gate", "step", "latency", "raw"]
    assert all(p["port"] is None for p in ports["ctl_out"])
    assert all(p["port"] is None for p in make_engine().get_modulation_ports()["cv_in"])


def test_jalv_engine_cv_port_names_need_no_lv2_query(lv2, monkeypatch):
    engine = make_engine("Mod_ports-01")
    assert engine.get_cv_port_names() == []
    engine.lv2_cv_symbols = [p["symbol"] for p in lv2.z.get_plugin_cv_ports(PLUGIN_URI)]
    monkeypatch.setattr(lv2.z, "get_world", lambda: pytest.fail("autoconnect must not load LV2 data"))
    assert engine.get_cv_port_names() == ["Mod_ports-01:cv", "Mod_ports-01:cv_gen", "Mod_ports-01:env"]


def test_jalv_engine_logs_its_modulation_ports(lv2, caplog):
    import logging
    with caplog.at_level(logging.INFO):
        make_engine("Mod_ports-01").log_modulation_ports()
    msg = "\n".join(r.getMessage() for r in caplog.records)
    assert "CV in ['cv [-1.0..1.0]']" in msg and "'cv_gen'" in msg and "'env [0.0..10.0]'" in msg
    assert "'latency'" not in msg
