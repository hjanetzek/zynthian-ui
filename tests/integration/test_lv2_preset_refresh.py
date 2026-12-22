"""A plugin that rewrites its presets (upstream 2d989da2: e.g. banks following the content it finds, when jalv
instantiates it) gets its presets cache regenerated at the engine's preset load
(zynthian_lv2.refresh_plugin_presets_cache), with the lazily built lilv world of strand 06: the LV2 data is
reloaded only when a file changed after it was loaded, and a missing cache is made from the loaded data.

Needs the real lilv binding: skipped where tests/bootstrap.py had to stub it.
"""

import os
import threading
import time
import types

import pytest

pytestmark = pytest.mark.integration

PLUGIN = "urn:zyntest:presets"

MANIFEST = f"""\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix pset: <http://lv2plug.in/ns/ext/presets#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<{PLUGIN}> a lv2:Plugin, lv2:InstrumentPlugin ; lv2:binary <plugin.so> ; rdfs:seeAlso <plugin.ttl> .
<{PLUGIN}#a> a pset:Preset ; lv2:appliesTo <{PLUGIN}> ; rdfs:seeAlso <presets.ttl> .
<{PLUGIN}#b> a pset:Preset ; lv2:appliesTo <{PLUGIN}> ; rdfs:seeAlso <presets.ttl> .
"""

PLUGIN_TTL = f"""\
@prefix doap: <http://usefulinc.com/ns/doap#> .
<{PLUGIN}> doap:name "Presets" .
"""


def presets_ttl(label_a, label_b):
    """The presets' data (the manifest declares them, as LV2 bundles do): their labels"""
    return ("@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
            f'<{PLUGIN}#a> rdfs:label "{label_a}" .\n'
            f'<{PLUGIN}#b> rdfs:label "{label_b}" .\n')


def needs_lilv():
    from tests.bootstrap import STUBBED_MODULES
    if "lilv" in STUBBED_MODULES:
        pytest.skip("needs the lilv binding (stubbed here)")


@pytest.fixture
def lv2(tmp_path, monkeypatch):
    """zynthian_lv2 on a private LV2_PATH with one plugin, its presets cache in tmp_path; lilv.World counts builds"""
    needs_lilv()
    from zyngine import zynthian_lv2 as z
    bundle = tmp_path / "system" / "presets.lv2"
    bundle.mkdir(parents=True)
    (bundle / "manifest.ttl").write_text(MANIFEST)
    (bundle / "plugin.ttl").write_text(PLUGIN_TTL)
    (bundle / "presets.ttl").write_text(presets_ttl("Alpha", "Beta"))
    old = time.time() - 60  # installed a while ago
    for f in bundle.iterdir():
        os.utime(f, (old, old))
    cache = tmp_path / "presets_Presets.json"
    monkeypatch.setenv("LV2_PATH", str(bundle.parent))
    monkeypatch.setattr(z, "LV2_STAMP_FILE", str(tmp_path / "lv2.stamp"))
    monkeypatch.setattr(z, "_get_plugin_preset_cache_fpath", lambda name: str(cache))
    monkeypatch.setattr(z, "_world", None)
    builds = []
    world_cls = z.lilv.World

    class CountingWorld(world_cls):  # a subclass: the bindings check isinstance(world, World)
        def __init__(self, *args, **kwargs):
            builds.append(threading.current_thread().name)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(z.lilv, "World", CountingWorld)
    yield types.SimpleNamespace(z=z, builds=builds, bundle=bundle, cache=cache)
    monkeypatch.undo()
    z.init_lilv()


def labels(z):
    return sorted(p["label"] for bank in z.get_plugin_presets_cache("Presets").values() for p in bank["presets"])


def test_missing_cache_made_from_the_loaded_data(lv2):
    z = lv2.z
    assert z.refresh_plugin_presets_cache(PLUGIN, "Presets") is True
    assert lv2.builds == [threading.current_thread().name]  # the first use built the world, no reload
    assert labels(z) == ["Alpha", "Beta"]


def test_unchanged_presets_no_regeneration(lv2):
    z = lv2.z
    z.refresh_plugin_presets_cache(PLUGIN, "Presets")
    mtime = lv2.cache.stat().st_mtime_ns
    assert z.refresh_plugin_presets_cache(PLUGIN, "Presets") is False
    assert lv2.cache.stat().st_mtime_ns == mtime and len(lv2.builds) == 1


def test_presets_rewritten_by_the_plugin_reload_and_regenerate(lv2):
    z = lv2.z
    z.refresh_plugin_presets_cache(PLUGIN, "Presets")
    generation = z.lv2_generation
    # The plugin rewrites its presets when instantiated: no LV2_PATH folder changes
    presets = lv2.bundle / "presets.ttl"
    old = time.time() - 30  # the cache was made before (not within the file system's time stamp resolution)
    os.utime(lv2.cache, (old, old))
    presets.write_text(presets_ttl("Alpha", "Gamma"))
    assert z.check_lv2_changes() is False
    assert z.refresh_plugin_presets_cache(PLUGIN, "Presets") is True
    assert z.lv2_generation == generation + 1 and len(lv2.builds) == 2
    assert labels(z) == ["Alpha", "Gamma"]  # lilv had parsed the old file: the data was reloaded
    assert z.refresh_plugin_presets_cache(PLUGIN, "Presets") is False


def test_unknown_plugin(lv2):
    assert lv2.z.refresh_plugin_presets_cache("urn:zyntest:none", "None") is False


def test_bank_label_without_applies_to(lv2):
    """A bank found only through its presets (no lv2:appliesTo) keeps its rdfs:label; a bank
    without a label is named after its URI"""
    z = lv2.z
    (lv2.bundle / "manifest.ttl").write_text(MANIFEST + (
        f'<{PLUGIN}:bank:one> a pset:Bank ; rdfs:label "Bank One" .\n'
        f'<{PLUGIN}#two> a pset:Bank .\n'))
    (lv2.bundle / "presets.ttl").write_text(presets_ttl("Alpha", "Beta") + (
        "@prefix pset: <http://lv2plug.in/ns/ext/presets#> .\n"
        f"<{PLUGIN}#a> pset:bank <{PLUGIN}:bank:one> .\n"
        f"<{PLUGIN}#b> pset:bank <{PLUGIN}#two> .\n"))
    z.refresh_plugin_presets_cache(PLUGIN, "Presets")
    banks = {name: [p["label"] for p in info["presets"]]
             for name, info in z.get_plugin_presets_cache("Presets").items() if info["presets"]}
    assert banks == {"Bank One": ["Alpha"], "two": ["Beta"]}
