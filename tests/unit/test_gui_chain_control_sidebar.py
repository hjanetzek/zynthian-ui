"""zyngui.zynthian_gui_chain_control: SHOW/HIDE/TOGGLE_SIDEBAR (zynthian_gui.cuia_*_sidebar act on
the current screen) reach the shown subscreen, whose controller column it is (bare instances, no
Tk widgets). Before, chain control had zynthian_gui_base's no-op show_sidebar and its own flag."""

from zyngui.zynthian_gui_chain_control import zynthian_gui_chain_control


class Subscreen:
    def __init__(self):
        self.sidebar_shown = True
        self.calls = []

    def show_sidebar(self, show):
        self.calls.append(show)
        self.sidebar_shown = show


def chain_control():
    cc = zynthian_gui_chain_control.__new__(zynthian_gui_chain_control)
    cc.sidebar_shown = True                 # (zynthian_gui_base, before the subscreens)
    cc.subscreen = Subscreen()
    return cc


def toggle(cc):
    """zynthian_gui.cuia_toggle_sidebar"""
    cc.show_sidebar(not cc.sidebar_shown)


def test_toggle_reaches_the_subscreen():
    cc = chain_control()
    toggle(cc)
    assert cc.subscreen.calls == [False] and not cc.sidebar_shown
    toggle(cc)
    assert cc.subscreen.calls == [False, True] and cc.sidebar_shown


def test_the_state_is_the_subscreens():
    cc = chain_control()
    cc.subscreen.sidebar_shown = False      # hidden by the subscreen itself (e.g. a widget)
    assert not cc.sidebar_shown
    toggle(cc)
    assert cc.subscreen.sidebar_shown


def test_before_the_subscreens():
    cc = zynthian_gui_chain_control.__new__(zynthian_gui_chain_control)
    cc.sidebar_shown = False
    assert cc.sidebar_shown is False
