"""zyngui.zynthian_gui_control: the menu of the control view (bare instance, no Tk widgets)."""

from types import SimpleNamespace

import pytest

from zyngui.zynthian_gui_control import zynthian_gui_control


@pytest.mark.parametrize("proc_id, shown", [(-2, []), (-3, []), (1, ["processor_options"])])
def test_menu_shows_processor_options_except_for_special_processors(proc_id, shown):
    screen = zynthian_gui_control.__new__(zynthian_gui_control)
    screens = []
    screen.zyngui = SimpleNamespace(get_current_processor=lambda: SimpleNamespace(id=proc_id),
                                    show_screen=screens.append)
    assert screen.show_menu()
    assert screens == shown


# --- A widget without the controller column (SIDEBAR = False: apply_widget_sidebar) ---------------

def sidebar_screen(shown=True):
    """A bare control screen whose show_sidebar only keeps the state"""
    screen = zynthian_gui_control.__new__(zynthian_gui_control)
    screen.sidebar_shown = shown
    screen.sidebar_widget = None
    screen.sidebar_restore = None
    screen.widget_fullscreen = False
    screen.calls = []

    def show_sidebar(show):
        screen.calls.append(show)
        screen.sidebar_shown = show
    screen.show_sidebar = show_sidebar
    return screen


class Widget:
    pass


class NoSidebar:
    SIDEBAR = False


@pytest.mark.parametrize("shown", [True, False])
def test_a_widget_without_sidebar_hides_the_column_while_shown(shown):
    screen = sidebar_screen(shown)
    w = NoSidebar()
    screen.apply_widget_sidebar(w)
    assert not screen.sidebar_shown
    screen.apply_widget_sidebar(w)          # shown again (another page): no change
    screen.apply_widget_sidebar(None)       # hidden: the previous state
    assert screen.sidebar_shown is shown
    assert screen.calls == ([False, True] if shown else [])


def test_widgets_with_the_column_keep_it():
    for w in (Widget(), type("W", (), {"SIDEBAR": True})()):
        screen = sidebar_screen(False)
        screen.apply_widget_sidebar(w)
        screen.apply_widget_sidebar(None)
        assert not screen.sidebar_shown and screen.calls == []


def test_the_users_toggle_wins_until_the_widget_goes():
    screen = sidebar_screen(True)
    w = NoSidebar()
    screen.apply_widget_sidebar(w)
    screen.show_sidebar(True)               # TOGGLE_SIDEBAR
    screen.apply_widget_sidebar(w)          # the same widget again: the toggle stays
    assert screen.sidebar_shown
    screen.show_sidebar(False)
    screen.apply_widget_sidebar(Widget())   # a widget with the column: the state before
    assert screen.sidebar_shown
    w2 = NoSidebar()
    screen.apply_widget_sidebar(w)
    screen.show_sidebar(True)
    screen.apply_widget_sidebar(w2)         # another widget without it: hidden again
    assert not screen.sidebar_shown
    screen.apply_widget_sidebar(None)
    assert screen.sidebar_shown


def test_display_and_hide_widgets_apply_it():
    screen = sidebar_screen(True)
    w = NoSidebar()
    w.rows = 4
    for name in ("grid", "grid_remove", "show", "hide"):
        setattr(w, name, lambda *a, **k: None)
    screen.widgets = {"x": w}
    screen.current_widget = None
    screen.layout = {"rows": 4, "list_pos": (0, 0)}
    screen.padx = 0
    screen.listbox = type("LB", (), {"grid_remove": lambda self: None, "grid": lambda self, **k: None})()
    screen.display_widget("x")
    assert screen.current_widget is w and not screen.sidebar_shown
    screen.hide_widgets()
    assert screen.current_widget is None and screen.sidebar_shown

