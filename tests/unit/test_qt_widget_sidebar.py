"""Qt chain control: a widget on the widget shim that asks for no controller column (the shim's
view: sidebar false, from a Tk widget's SIDEBAR or a uniwidgets declaration's sidebar) hides the
column while it is shown; the previous state comes back when it goes (another page or processor,
collapsed, select mode, the screen left). A TOGGLE_SIDEBAR meanwhile stays until then. As
zynthian_gui_control.apply_widget_sidebar (tests/unit/test_gui_control.py)."""

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")
pytest.importorskip("zynqt.ui")

from tests.unit.test_qt_control_grid_selection import UI, Chain, app  # noqa: E402,F401


class View(QtCore.QObject):
    """The shim's view (uniwidgets.shim.qt.view.TkWidgetView) for the processors named in widgets
    ({name: sidebar})"""
    stateChanged = QtCore.Signal()

    def __init__(self, widgets):
        super().__init__()
        self.widgets = widgets
        self.active = False
        self.collapsed = False
        self.hideOnSelect = True
        self.sidebar = True

    def has_port(self, proc):
        return proc.get_name() in self.widgets

    def set_processor(self, proc):
        self.active = True
        self.sidebar = self.widgets[proc.get_name()]
        self.stateChanged.emit()
        return True

    def hide(self):
        if self.active:
            self.active = False
            self.stateChanged.emit()

    def toggleCollapsed(self):
        self.collapsed = not self.collapsed
        self.stateChanged.emit()

    def screen_shown(self, shown):
        pass

    def refresh(self):
        pass


@pytest.fixture
def make(app, monkeypatch):
    from zynqt.screens import control
    monkeypatch.setenv(control.LAYOUT_VAR, "v5")
    made = []

    def f(widgets):
        monkeypatch.setattr(control.widget_shim, "create_view", lambda cc: View(widgets))
        chain = Chain()
        cc = control.ChainControl(UI(chain))
        made.append(cc)
        cc.build()      # the chain controllers' page: no widget
        return cc
    yield f
    for cc in made:
        cc._timer.stop()


def helm(cc, page=0):
    """Helm's pages (with the widget, if any)"""
    cc.setPage(cc._page_rows[1 + page])
    assert cc.widgetType == ("tk" if cc.tk_view.has_port(cc.ui.current_processor) else "")


def reverb(cc):
    cc.setPage(cc._page_rows[-1])
    assert cc.ui.current_processor.get_name() == "Reverb"


def test_a_widget_without_sidebar_hides_the_column_while_shown(make):
    cc = make({"Helm": False})
    assert cc.sidebarShown
    helm(cc)
    assert not cc.sidebarShown
    helm(cc, 3)                     # another page of the same widget
    assert not cc.sidebarShown
    reverb(cc)                      # a processor without widget
    assert cc.sidebarShown
    helm(cc)
    assert not cc.sidebarShown
    cc.setPage(cc._page_rows[0])    # the chain controllers
    assert cc.sidebarShown


def test_widgets_with_the_column_keep_it(make):
    cc = make({"Helm": True, "Reverb": True})
    helm(cc)
    assert cc.sidebarShown
    cc.cuia_hide_sidebar()
    helm(cc, 2)
    reverb(cc)
    assert not cc.sidebarShown      # the user's choice stays


def test_the_users_toggle_wins_until_the_widget_goes(make):
    cc = make({"Helm": False})
    cc.cuia_hide_sidebar()          # hidden before: hidden after
    helm(cc)
    assert not cc.sidebarShown
    cc.cuia_toggle_sidebar()
    assert cc.sidebarShown
    helm(cc, 1)                     # still the widget: the toggle stays
    assert cc.sidebarShown
    reverb(cc)
    assert not cc.sidebarShown
    cc.cuia_show_sidebar()
    helm(cc)                        # shown again: hidden again
    assert not cc.sidebarShown
    reverb(cc)
    assert cc.sidebarShown


def test_collapsed_or_hidden_by_select_mode_the_column_comes_back(make):
    cc = make({"Helm": False})
    helm(cc)
    cc.tk_view.toggleCollapsed()
    assert cc.sidebarShown
    cc.tk_view.toggleCollapsed()
    assert not cc.sidebarShown
    cc.set_mode("select")
    assert cc.sidebarShown
    cc.set_mode("control")
    assert not cc.sidebarShown
    cc.tk_view.hideOnSelect = False     # a widget that stays in select mode
    cc.set_mode("select")
    assert not cc.sidebarShown
    cc.set_mode("control")


def test_leaving_the_screen_brings_the_column_back(make):
    cc = make({"Helm": False})
    helm(cc)
    cc.cuia_toggle_sidebar()
    assert cc.sidebarShown
    cc.hide()
    assert cc.sidebarShown
    cc.build()                      # back on the widget's page: hidden again
    assert cc.ui.current_processor.get_name() == "Helm"
    assert not cc.sidebarShown
