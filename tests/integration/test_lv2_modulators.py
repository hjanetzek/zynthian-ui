"""The Modulator rule's port counts from real LV2 data (zynthian_lv2.get_plugin_port_summary, docs/modulation.md
"What is a modulator"): AMS-like LFO and envelope TTLs (CV only) qualify, a VCO (an audio output) doesn't; a
control output counts, the latency port doesn't; the summary is kept in the plugin info cache and the
engine config by a full rescan (generate_engines_config_file).
Needs the real lilv binding: skipped where tests/bootstrap.py had to stub it."""

import json
import types

import pytest

pytestmark = pytest.mark.integration

MANIFEST = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<urn:zyntest:{name}> a lv2:Plugin ; lv2:binary <{name}.so> ; rdfs:seeAlso <{name}.ttl> .
"""

TTL = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix doap: <http://usefulinc.com/ns/doap#> .
<urn:zyntest:{name}> a lv2:Plugin, {cls} ; doap:name "{title}" ;
  lv2:port {ports} .
"""


def port(i, kind, direction, symbol, extra=""):
    return (f"[ a lv2:{direction}Port, lv2:{kind}Port ; lv2:index {i} ; lv2:symbol \"{symbol}\" ; "
            f"lv2:name \"{symbol}\" {extra}]")


PLUGINS = {
    # an AMS LFO: a CV input (reset), CV outputs, control inputs
    "lfo": ("Test LFO", "lv2:OscillatorPlugin", [port(0, "CV", "Input", "reset"), port(1, "CV", "Output", "sine"),
                                                 port(2, "CV", "Output", "tri"),
                                                 port(3, "Control", "Input", "freq", "; lv2:default 1.0 ")]),
    "env": ("Test ENV", "lv2:EnvelopePlugin", [port(0, "CV", "Input", "gate"), port(1, "CV", "Input", "retrigger"),
                                              port(2, "CV", "Output", "out"), port(3, "CV", "Output", "inv")]),
    "vco": ("Test VCO", "lv2:OscillatorPlugin", [port(0, "CV", "Input", "pitch"), port(1, "Audio", "Output", "out")]),
    "meter": ("Test Meter", "lv2:AnalyserPlugin", [port(0, "Control", "Output", "level"),
                                                  port(1, "Control", "Output", "latency",
                                                       "; lv2:portProperty lv2:reportsLatency ")]),
    "latency": ("Test Latency", "lv2:UtilityPlugin", [port(0, "Control", "Output", "latency",
                                                          "; lv2:portProperty lv2:reportsLatency ")]),
}


@pytest.fixture
def lv2(tmp_path, monkeypatch):
    from tests.bootstrap import STUBBED_MODULES
    if "lilv" in STUBBED_MODULES:
        pytest.skip("needs the lilv binding (stubbed here)")
    from zyngine import zynthian_lv2 as z
    system = tmp_path / "system"
    for name, (title, cls, ports) in PLUGINS.items():
        bundle = system / f"{name}.lv2"
        bundle.mkdir(parents=True)
        (bundle / "manifest.ttl").write_text(MANIFEST.format(name=name))
        (bundle / f"{name}.ttl").write_text(TTL.format(name=name, cls=cls, title=title, ports=" , ".join(ports)))
    monkeypatch.setenv("LV2_PATH", str(system))
    monkeypatch.setattr(z, "LV2_STAMP_FILE", str(tmp_path / "lv2.stamp"))
    monkeypatch.setattr(z, "get_modulator_overrides", lambda: {})
    z.init_lilv()
    yield types.SimpleNamespace(z=z, tmp=tmp_path)
    monkeypatch.undo()
    z.init_lilv()


def summary(lv2, name):
    world = lv2.z.get_world()
    plugin = world.get_all_plugins()[world.new_uri(f"urn:zyntest:{name}")]
    return lv2.z.get_plugin_port_summary(plugin)


def test_port_counts(lv2):
    assert summary(lv2, "lfo") == dict(audio_in=0, audio_out=0, cv_in=1, cv_out=2, ctl_out=0, midi_in=0)
    assert summary(lv2, "env") == dict(audio_in=0, audio_out=0, cv_in=2, cv_out=2, ctl_out=0, midi_in=0)
    assert summary(lv2, "vco")["audio_out"] == 1
    assert summary(lv2, "meter")["ctl_out"] == 1          # the latency port doesn't count


@pytest.mark.parametrize("name,expected", [("lfo", True), ("env", True), ("vco", False), ("meter", True),
                                           ("latency", False)])
def test_the_rule(lv2, name, expected):
    assert lv2.z.is_modulator_ports(summary(lv2, name)) is expected


def test_a_rescan_stores_the_counts(lv2, monkeypatch):
    z = lv2.z
    monkeypatch.setattr(z, "ENGINE_CONFIG_FILE", str(lv2.tmp / "engine_config.json"))
    monkeypatch.setattr(z, "LV2_PLUGIN_INFO_CACHE_FILE", str(lv2.tmp / "plugin_info_cache.json"))
    monkeypatch.setattr(z, "engines", {})
    z.generate_engines_config_file(refresh=False)
    config = json.loads((lv2.tmp / "engine_config.json").read_text())
    assert config["JV/Test LFO"]["PORTS"]["cv_out"] == 2
    assert config["JV/Test VCO"]["PORTS"]["audio_out"] == 1
    cache = json.loads((lv2.tmp / "plugin_info_cache.json").read_text())
    assert cache["urn:zyntest:env"]["PORTS"]["cv_in"] == 2
    # their type stays the LV2 class's; the modulators are a view
    assert config["JV/Test LFO"]["TYPE"] != "Modulator"
    monkeypatch.setattr(z, "engines", config)
    mods = z.get_modulator_engines()
    assert {k: v["CAT"] for k, v in mods.items() if k.startswith("JV/")} == {
        "JV/Test LFO": "LFO", "JV/Test ENV": "Envelope", "JV/Test Meter": "Utility"}
