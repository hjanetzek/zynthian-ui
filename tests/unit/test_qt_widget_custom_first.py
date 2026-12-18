"""Qt chain control: a processor's own widget comes before a page's generic one, as
zynthian_gui_control.show_widget (upstream 26efa5fdc "Prioritize custom widgets over generic ones
(screen type)"). A processor with a custom widget (a plugin widget, one on the widget shim) keeps
it on every page, also on pages whose controllers would choose the envelope / filter widget;
generic page widgets only for processors without one, or with one the Qt UI can't show."""

import pytest

pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_control_grid_selection import UI, Chain, app  # noqa: E402,F401
from tests.unit.test_qt_widget_sidebar import View  # noqa: E402


@pytest.fixture
def make(app, monkeypatch):
    """A chain control (v5 layout) whose Helm has an envelope page (S1) and a filter page (S2)"""
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "v5")
    made = []

    def f(shim_widgets=None):
        monkeypatch.setattr(control.widget_shim, "create_view",
                            lambda cc: View(shim_widgets) if shim_widgets is not None else None)
        chain = Chain()
        helm = chain.procs[0]
        for z, phase in zip(helm.screens["S1"], ("attack", "decay", "sustain", "release")):
            z.envelope = phase
        for z, part in zip(helm.screens["S2"], ("cutoff", "resonance")):
            z.filter = part
        helm.get_group_zctrls = lambda group: helm.screens["S1"]
        cc = control.ChainControl(UI(chain))
        made.append(cc)
        cc.build()
        return cc, helm
    yield f
    for cc in made:
        cc._timer.stop()


def page(cc, i):
    cc.setPage(cc._page_rows[1 + i])
    return cc.widgetType


def test_without_own_widget_the_pages_generic_widgets(make):
    cc, helm = make()
    assert [page(cc, i) for i in range(3)] == ["", "envelope", "filter"]


def test_a_plugin_widget_stays_on_envelope_and_filter_pages(make, monkeypatch):
    from zynqt.screens import control
    monkeypatch.setattr(control.wd, "plugin_widget", lambda proc: "spectr30" if proc is not None and proc.get_name() == "Helm" else None)
    cc, helm = make()
    assert [page(cc, i) for i in range(3)] == ["plugin", "plugin", "plugin"]
    assert cc.plugin_view.processor is helm


def test_a_shim_widget_stays_on_envelope_and_filter_pages(make):
    cc, helm = make({"Helm": True})
    assert [page(cc, i) for i in range(3)] == ["tk", "tk", "tk"]
    assert cc.tk_view.active


def test_an_engine_widget_on_the_shim_stays(make):
    cc, helm = make({})
    cc.tk_view.has_port = lambda proc: False
    cc.tk_view.set_processor = lambda proc: True
    helm.engine.custom_gui_fpath = "/usr/lib/lv2/helm.lv2/zynthian_widget_helm.py"
    assert [page(cc, i) for i in range(3)] == ["tk", "tk", "tk"]


def test_an_unsupported_widget_leaves_generic_pages_their_widget(make):
    cc, helm = make()
    helm.engine.custom_gui_fpath = "/usr/lib/lv2/helm.lv2/zynthian_widget_helm.py"
    assert [page(cc, i) for i in range(3)] == ["unsupported", "envelope", "filter"]
    assert cc.unsupportedWidget == ""
    page(cc, 0)
    assert cc.unsupportedWidget == "zynthian_widget_helm"
