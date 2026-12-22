"""The custom GUI widget's options in the Qt UI (upstream 3c35bf307, edb6176c2, a1cd183d2: Tk's
zynthian_gui_processor_options): the processor options turn a processor's own widget on / off,
fullscreen, and choose between the plugin's widgets; they are the engine's preferences
(zynthian_engine_prefs, shared with Tk). Chain control follows them: with the widget off only the
page's generic widget, the chosen widget's view, and fullscreen hides the controller column and
puts a shim widget over the whole area."""

import sys
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_control_grid_selection import UI, Chain, app  # noqa: E402,F401
from tests.unit.test_qt_widget_sidebar import View  # noqa: E402
from zyngine import zynthian_engine_prefs  # noqa: E402
from zyngine.zynthian_engine import zynthian_engine  # noqa: E402
from zynqt.screens.processor_options import ProcessorOptions  # noqa: E402

WIDGETS = [{"uri": "urn:w:touch", "label": "native dexed", "fpath": "/w/zynthian_widget_dexed_native.py"},
           {"uri": "urn:w:decl", "label": "Dexed (uniwidgets)", "fpath": "/w/zynthian_widget_dexed_zw.py"}]


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    p = zynthian_engine_prefs.zynthian_engine_prefs(str(tmp_path / "engine_prefs.json"))
    monkeypatch.setattr(sys.modules["zyngine.zynthian_engine"], "engine_prefs", p)
    return p


class Engine:
    """An engine with the base class' custom GUI preferences, and a choice of widgets"""
    name = "Dexed"
    get_custom_gui_allow = zynthian_engine.get_custom_gui_allow
    set_custom_gui_allow = zynthian_engine.set_custom_gui_allow
    toggle_custom_gui_allow = zynthian_engine.toggle_custom_gui_allow
    get_custom_gui_fullscreen = zynthian_engine.get_custom_gui_fullscreen
    set_custom_gui_fullscreen = zynthian_engine.set_custom_gui_fullscreen
    toggle_custom_gui_fullscreen = zynthian_engine.toggle_custom_gui_fullscreen
    get_custom_gui_widget = zynthian_engine.get_custom_gui_widget
    set_custom_gui_widget = zynthian_engine.set_custom_gui_widget

    def __init__(self, widgets=WIDGETS):
        self.widgets = widgets
        self.refresh_custom_gui()

    def get_options(self):
        return {"replace": False}

    def get_pref_key(self):
        return "https://github.com/dcoredump/dexed.lv2"

    def get_custom_gui_widgets(self):
        return self.widgets

    def refresh_custom_gui(self):
        uri = self.get_custom_gui_widget()
        self.custom_gui_fpath = next((w["fpath"] for w in self.widgets if w["uri"] == uri),
                                     "/w/zynthian_widget_dexed_native.py")


def options(engine):
    entries = []
    proc = SimpleNamespace(eng_code="JV/dexed", type="MIDI Synth", name="Dexed", chain=None, preset_list=[],
                           engine=engine, get_bank_list=lambda: [], is_bypassed=lambda: False,
                           get_basepath=lambda: "1#Dexed")
    screen = SimpleNamespace(processor=proc, last_random={}, set_title=lambda t: None, set_entries=entries.extend)
    screen.fill = lambda: (entries.clear(), ProcessorOptions.fill(screen))
    ProcessorOptions.fill(screen)
    return screen, entries


def titles(entries):
    return [e["title"] for e in entries]


def run(screen, entries, title):
    e = next(e for e in entries if e["title"].strip().endswith(title))
    e["action"](e)


# --- processor options -------------------------------------------------------------------------------------


def test_the_options_as_tk(prefs):
    screen, entries = options(Engine())
    t = titles(entries)
    i = t.index("\u2612 Custom GUI widget")
    assert t[i + 1:i + 4] == ["    \u2610 Fullscreen widget", "    \u25c9 native dexed", "    \u25cb Dexed (uniwidgets)"]
    assert t[i + 4] == "Info"       # before Info, after the MIDI-learn entries, as Tk
    assert t[i - 1] == "Restore MIDI-learn Defaults"


def test_choosing_a_widget_is_saved_and_shown(prefs):
    engine = Engine()
    screen, entries = options(engine)
    run(screen, entries, "Dexed (uniwidgets)")
    assert prefs.get(engine.get_pref_key(), "custom_gui_widget") == "urn:w:decl"
    assert "    \u25c9 Dexed (uniwidgets)" in titles(entries)
    # a new preferences object reads the file: the choice is global, the Tk UI's too
    again = zynthian_engine_prefs.zynthian_engine_prefs(prefs.fpath)
    assert again.get(engine.get_pref_key(), "custom_gui_widget") == "urn:w:decl"


def test_off_hides_the_widget_options(prefs):
    screen, entries = options(Engine())
    run(screen, entries, "Custom GUI widget")
    t = titles(entries)
    assert "\u2610 Custom GUI widget" in t
    assert not any("Fullscreen" in x or "dexed" in x for x in t)
    run(screen, entries, "Custom GUI widget")
    run(screen, entries, "Fullscreen widget")
    assert "    \u2612 Fullscreen widget" in titles(entries)


def test_a_single_widget_has_no_choice(prefs):
    screen, entries = options(Engine(WIDGETS[:1]))
    t = titles(entries)
    assert "\u2612 Custom GUI widget" in t and not any("\u25c9" in x for x in t)


def test_no_widget_no_options(prefs):
    engine = Engine([])
    engine.custom_gui_fpath = None
    screen, entries = options(engine)
    assert not any("Custom GUI" in x for x in titles(entries))


# --- chain control -----------------------------------------------------------------------------------------


@pytest.fixture
def make(app, monkeypatch, prefs):
    """A chain control (v5 layout) whose Helm has an envelope page (S1) and a Dexed
    engine with two widgets on the shim"""
    from zynqt.screens import control
    made = []

    def f():
        monkeypatch.setenv(control.LAYOUT_VAR, "v5")
        view = View({"Helm": True})
        monkeypatch.setattr(control.widget_shim, "create_view", lambda cc: view)
        chain = Chain()
        helm = chain.procs[0]
        engine = Engine()
        engine.name = "Helm"
        helm.engine = engine
        for z, phase in zip(helm.screens["S1"], ("attack", "decay", "sustain", "release")):
            z.envelope = phase
        helm.get_group_zctrls = lambda group: helm.screens["S1"]
        shown = []
        view.set_processor = lambda proc, f=view.set_processor: (shown.append(proc.engine.custom_gui_fpath), f(proc))[1]
        cc = control.ChainControl(UI(chain))
        made.append(cc)
        cc.build()
        return cc, helm, shown
    yield f
    for cc in made:
        cc._timer.stop()


def page(cc, i):
    cc.setPage(cc._page_rows[1 + i])
    return cc.widgetType


def test_the_chosen_widget_is_the_one_shown(make):
    cc, helm, shown = make()
    assert page(cc, 0) == "tk" and shown[-1] == WIDGETS[0]["fpath"]
    helm.engine.set_custom_gui_widget("urn:w:decl")
    assert page(cc, 1) == "tk" and shown[-1] == WIDGETS[1]["fpath"]


def test_off_only_the_pages_generic_widget(make):
    cc, helm, shown = make()
    assert page(cc, 1) == "tk"
    helm.engine.set_custom_gui_allow(False)
    assert [page(cc, i) for i in range(2)] == ["", "envelope"]
    assert not cc.tk_view.active        # the shim's widget hidden: it gives back its pages
    assert not cc.widgetFullscreen
    helm.engine.set_custom_gui_allow(True)
    assert [page(cc, i) for i in range(2)] == ["tk", "tk"]


def test_fullscreen_hides_the_controller_column(make):
    cc, helm, shown = make()
    page(cc, 0)
    assert cc.sidebarShown and not cc.widgetFullscreen
    helm.engine.set_custom_gui_fullscreen(True)
    page(cc, 2)
    assert cc.widgetFullscreen and not cc.sidebarShown
    cc.tk_view.toggleCollapsed()        # the controllers: the column back
    assert cc.sidebarShown
    cc.tk_view.toggleCollapsed()
    assert not cc.sidebarShown
    cc.setPage(cc._page_rows[-1])       # Reverb: no widget
    assert cc.sidebarShown and not cc.widgetFullscreen


def test_only_the_processors_own_widget_is_fullscreen(make):
    cc, helm, shown = make()
    helm.engine.set_custom_gui_fullscreen(True)
    helm.engine.set_custom_gui_allow(False)
    assert page(cc, 1) == "envelope"
    assert not cc.widgetFullscreen and cc.sidebarShown


def test_a_qt_view_of_the_own_widget_fullscreen(make, monkeypatch):
    from zynqt.screens import control
    monkeypatch.setattr(control.wd, "plugin_widget", lambda proc: "spectr30" if proc is not None and proc.get_name() == "Helm" else None)
    cc, helm, shown = make()
    helm.engine.set_custom_gui_fullscreen(True)
    assert page(cc, 0) == "plugin"
    assert cc.widgetFullscreen and not cc.sidebarShown

