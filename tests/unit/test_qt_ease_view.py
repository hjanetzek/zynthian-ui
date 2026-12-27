"""zynqt/ease_view: the ease-mpe view of a chain (a norns chain's remote surface), against a fake
ease_mpe: a claimed host per norns chain, the view per chain, shown only on chain control"""

import sys
import types
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from zynqt import ease_view as EV  # noqa: E402


class FakeHost:
    def __init__(self, choice="auto", name="ease-mpe"):
        self.choice, self.name = choice, name
        self.visible = False
        self.ticks = 0
        self.closed = False


class FakeBridge:
    made = []

    def __init__(self, host, parent=None):
        self.host = host
        self.active = None
        self.visible = False
        FakeBridge.made.append(self)

    def set_options(self, active, choice, slide, labels, size, settings=None):
        self.active = active

    def tick(self):
        self.host.ticks += 1

    def close(self):
        self.host.closed = True

    def deleteLater(self):
        pass


@pytest.fixture
def ease(monkeypatch):
    m = types.ModuleType("ease_mpe")
    gh = types.ModuleType("ease_mpe.grid_host")
    gh.GridHost = FakeHost
    qs = types.ModuleType("ease_mpe.qt_surface")
    qs.SurfaceBridge = FakeBridge
    monkeypatch.setitem(sys.modules, "ease_mpe", m)
    monkeypatch.setitem(sys.modules, "ease_mpe.grid_host", gh)
    monkeypatch.setitem(sys.modules, "ease_mpe.qt_surface", qs)
    monkeypatch.setattr(EV, "_ease", m)
    FakeBridge.made = []
    return m


def norns_chain(cid, n):
    eng = SimpleNamespace(nickname="NR", instance=n)
    return SimpleNamespace(chain_id=cid, synth_slots=[[SimpleNamespace(engine=eng)]], ease={})


def other_chain(cid):
    eng = SimpleNamespace(nickname="ZY", instance=None)
    return SimpleNamespace(chain_id=cid, synth_slots=[[SimpleNamespace(engine=eng)]], ease={})


@pytest.fixture
def view(ease):
    chains = {1: norns_chain(1, 0), 2: norns_chain(2, 1), 3: other_chain(3)}
    cm = SimpleNamespace(chains=chains, active=1)
    cm.get_active_chain = lambda: chains[cm.active]
    ui = SimpleNamespace(chain_manager=cm, current_screen="chain_control")
    v = EV.EaseView(ui)
    v.scan()
    yield v, ui, cm, chains
    v.close()


def test_a_claimed_host_per_norns_chain(view):
    v, ui, cm, chains = view
    assert sorted(v.hosts) == [0, 1]
    assert [b.host.choice for b in FakeBridge.made] == ["norns-0", "norns-1"]
    assert all(b.active for b in FakeBridge.made)               # (claimed from the chain's start)
    del chains[2]
    v.scan()
    assert sorted(v.hosts) == [0] and FakeBridge.made[1].host.closed


def test_the_view_per_chain_shown_only_on_chain_control(view):
    v, ui, cm, chains = view
    assert v.offered() and not v.shown and v.mode == "surface"
    v.toggle()
    assert v.shown and chains[1].ease == {"shown": True} and v.hosts[0].visible
    cm.active = 2
    v.refresh()
    assert not v.shown and not v.hosts[0].visible and not v.hosts[1].visible
    cm.active = 1
    v.refresh()
    assert v.shown and v.hosts[0].visible                       # (remembered for its chain)
    ui.current_screen = "mixer"
    v.refresh()
    assert not v.hosts[0].visible and chains[1].ease["shown"]
    cm.active = 3
    assert not v.offered() and v.surface is None and v.mode == ""
    v.toggle()                                                  # (no view for it: nothing)
    assert chains[3].ease == {}


def test_the_shown_host_ticks_fast_the_others_slow(view):
    v, ui, cm, chains = view
    v.toggle()
    t0, t1 = v.hosts[0].host.ticks, v.hosts[1].host.ticks
    for _ in range(EV.HIDDEN_EVERY * 2):
        v._tick()
    assert v.hosts[0].host.ticks - t0 == EV.HIDDEN_EVERY * 2
    assert v.hosts[1].host.ticks - t1 == 2


def test_without_ease_mpe_no_view(monkeypatch):
    monkeypatch.setattr(EV, "_ease", False)
    ui = SimpleNamespace(chain_manager=SimpleNamespace(chains={}, get_active_chain=lambda: None),
                         current_screen="chain_control")
    v = EV.EaseView(ui)
    assert not v.available and not v.offered() and not v.shown
    v.close()


def test_the_bar_toggle_on_every_screen_about_the_chain(view):
    v, ui, cm, chains = view
    shown_screens = []
    ui.show_screen = lambda name: shown_screens.append(name) or setattr(ui, "current_screen", name)
    ui.current_screen = "mixer"
    b = v.view_button()
    assert b["id"] == "ease" and b["lit"] is False and b["title"] == "Show the ease-mpe view"
    b["tap"]()                                                  # (from the mixer: chain control, the ease-mpe view)
    assert shown_screens == ["chain_control"] and v.shown and v.hosts[0].visible
    b = v.view_button()
    assert b["lit"] is True and b["title"] == "Show the zynthian view"
    b["tap"]()                                                  # (on chain control: back to the zynthian view)
    assert not v.shown and not chains[1].ease["shown"]
    ui.current_screen = "pattern_editor"                        # (not about a chain)
    assert v.view_button() is None
    ui.current_screen = "chain_control"
    cm.active = 3                                               # (no ease-mpe view for it yet)
    assert v.view_button() is None
