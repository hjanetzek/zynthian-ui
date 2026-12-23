"""A plugin's installed UI classes (zynthian_lv2.get_plugin_ui_classes), all of them: the jalv engine runs a
plugin with an X11 UI in jalv --x11-ui also when its preferred UI (get_plugin_ui) is a Qt one (rncbc's).
A UI whose binary isn't installed doesn't count. Needs the real lilv binding (a throw-away LV2_PATH).
"""

import types

import pytest

pytestmark = pytest.mark.integration

MANIFEST = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix ui:   <http://lv2plug.in/ns/extensions/ui#> .
<urn:zyntest:qtx11> a lv2:Plugin ; lv2:binary <plugin.so> ; rdfs:seeAlso <plugin.ttl> .
<urn:zyntest:gtk> a lv2:Plugin ; lv2:binary <plugin.so> ; rdfs:seeAlso <plugin.ttl> .
<urn:zyntest:none> a lv2:Plugin ; lv2:binary <plugin.so> ; rdfs:seeAlso <plugin.ttl> .
<urn:zyntest:qtx11#qt> a ui:Qt5UI ; ui:binary <ui.so> ; rdfs:seeAlso <plugin.ttl> .
<urn:zyntest:qtx11#x11> a ui:X11UI ; ui:binary <ui.so> ; rdfs:seeAlso <plugin.ttl> .
<urn:zyntest:gtk#gtk> a ui:GtkUI ; ui:binary <ui.so> ; rdfs:seeAlso <plugin.ttl> .
<urn:zyntest:gtk#x11> a ui:X11UI ; ui:binary <missing_ui.so> ; rdfs:seeAlso <plugin.ttl> .
"""

PLUGIN_TTL = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix doap: <http://usefulinc.com/ns/doap#> .
@prefix ui:   <http://lv2plug.in/ns/extensions/ui#> .
<urn:zyntest:qtx11> a lv2:Plugin ; doap:name "Qt and X11" ; ui:ui <urn:zyntest:qtx11#qt>, <urn:zyntest:qtx11#x11> .
<urn:zyntest:gtk> a lv2:Plugin ; doap:name "GTK" ; ui:ui <urn:zyntest:gtk#gtk>, <urn:zyntest:gtk#x11> .
<urn:zyntest:none> a lv2:Plugin ; doap:name "No UI" .
"""


@pytest.fixture
def lv2(tmp_path, monkeypatch):
    from tests.bootstrap import STUBBED_MODULES
    if "lilv" in STUBBED_MODULES:
        pytest.skip("needs the lilv binding (stubbed here)")
    from zyngine import zynthian_lv2 as z
    bundle = tmp_path / "system" / "uis.lv2"
    bundle.mkdir(parents=True)
    (bundle / "manifest.ttl").write_text(MANIFEST)
    (bundle / "plugin.ttl").write_text(PLUGIN_TTL)
    (bundle / "ui.so").write_bytes(b"")
    monkeypatch.setenv("LV2_PATH", str(tmp_path / "system"))
    monkeypatch.setattr(z, "LV2_STAMP_FILE", str(tmp_path / "lv2.stamp"))
    z.init_lilv()
    yield types.SimpleNamespace(z=z)
    monkeypatch.undo()
    z.init_lilv()


def plugin(z, uri):
    world = z.get_world()
    return world.get_all_plugins()[world.new_uri(uri)]


def test_all_installed_ui_classes(lv2):
    assert lv2.z.get_plugin_ui_classes("urn:zyntest:qtx11") == {"Qt5UI", "X11UI"}
    # the preferred one is Qt's
    assert lv2.z.get_plugin_ui(plugin(lv2.z, "urn:zyntest:qtx11")) == "Qt5UI"


def test_a_ui_without_its_binary_doesnt_count(lv2):
    assert lv2.z.get_plugin_ui_classes("urn:zyntest:gtk") == {"GtkUI"}
    assert lv2.z.get_plugin_ui(plugin(lv2.z, "urn:zyntest:gtk")) == "GtkUI"


def test_no_uis_and_unknown_plugins(lv2):
    assert lv2.z.get_plugin_ui_classes("urn:zyntest:none") == frozenset()
    assert lv2.z.get_plugin_ui_classes("urn:zyntest:unknown") == frozenset()


def test_cached_until_the_lv2_data_is_reloaded(lv2):
    lv2.z.get_plugin_ui_classes("urn:zyntest:qtx11")
    assert "urn:zyntest:qtx11" in lv2.z.plugin_ui_classes_cache
    lv2.z.init_lilv()
    assert "urn:zyntest:qtx11" not in lv2.z.plugin_ui_classes_cache
