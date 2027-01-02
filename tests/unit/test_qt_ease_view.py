"""zynqt/ease_view: the active chain's ease-mpe surface as an overlay (a norns chain's remote surface,
a synth chain's keys / pads), against a fake ease_mpe: a claimed host per norns chain, the mode per chain"""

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
        self.show = (True, True, True)

    def set_show(self, display, controls, arc):
        self.show = (display, controls, arc)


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


MODES = (
    {"id": "keygrid", "label": "Keys", "midi": True, "setup": ""},
    {"id": "drums", "label": "Drums", "midi": True, "setup": ""},
    {"id": "hands", "label": "Hands", "midi": True, "setup": "calibration"},
    {"id": "grid", "label": "Grid", "midi": False, "setup": "client"},
)


class FakeInstrument:
    def __init__(self, output=None):
        self.output = output
        self.settings = SimpleNamespace(surface="keygrid")
        self.state = {}
        self.channel_modes = []
        self.released = 0

    def to_dict(self):
        return dict(self.state, surface=self.settings.surface)

    def from_dict(self, state):
        self.state = dict(state)
        self.settings.surface = state.get("surface", self.settings.surface)

    def apply_channel_mode(self, info, send_config=True):
        self.channel_modes.append(info)

    def release_all(self):
        self.released += 1


class FakeEaseBridge:
    def __init__(self, instrument, parent=None, own_grid=True):
        assert own_grid is False
        self.instrument = instrument
        self.grid = None
        self.settings = {}

    def set(self, key, value):
        self.settings[key] = value
        if key == "surface" or key.startswith("grid_"):
            setattr(self.instrument.settings, key, value)
        return True

    def apply(self, values):
        for k, v in values.items():
            self.set(k, v)
        return True

    def set_grid(self, surface):
        self.grid = surface


@pytest.fixture
def ease(monkeypatch):
    m = types.ModuleType("ease_mpe")
    m.Instrument = FakeInstrument
    gh = types.ModuleType("ease_mpe.grid_host")
    gh.GridHost = FakeHost
    qs = types.ModuleType("ease_mpe.qt_surface")
    qs.SurfaceBridge = FakeBridge
    qb = types.ModuleType("ease_mpe.qt_bridge")
    qb.EaseBridge = FakeEaseBridge
    st = types.ModuleType("ease_mpe.settings")
    st.SURFACE_MODES = MODES
    out = types.ModuleType("ease_mpe.output")
    out.MidiOut = object
    zc = types.ModuleType("zyncoder.zyncore")
    zc.lib_zyncore = SimpleNamespace()
    for name, mod in (("ease_mpe", m), ("ease_mpe.grid_host", gh), ("ease_mpe.qt_surface", qs),
                      ("ease_mpe.qt_bridge", qb), ("ease_mpe.settings", st), ("ease_mpe.output", out),
                      ("zyncoder.zyncore", zc)):
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.setattr(EV, "_ease", m)
    FakeBridge.made = []
    return m


def norns_chain(cid, n):
    eng = SimpleNamespace(nickname="NR", instance=n)
    return SimpleNamespace(chain_id=cid, midi_chan=cid, synth_slots=[[SimpleNamespace(engine=eng)]], midi_slots=[],
                           ease={})


def synth_chain(cid):
    eng = SimpleNamespace(nickname="ZY", instance=None)
    return SimpleNamespace(chain_id=cid, midi_chan=cid, synth_slots=[[SimpleNamespace(engine=eng)]], midi_slots=[],
                           ease={})


def audio_chain(cid):
    return SimpleNamespace(chain_id=cid, midi_chan=None, synth_slots=[], midi_slots=[], ease={})


@pytest.fixture
def view(ease):
    chains = {1: norns_chain(1, 0), 2: norns_chain(2, 1), 3: synth_chain(3), 4: audio_chain(4)}
    cm = SimpleNamespace(chains=chains, active=1, mpe_input_mode=lambda chain: {"mode": "channel", "channel": chain.chain_id})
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


def test_the_overlay_follows_the_active_chain_on_its_screens(view):
    v, ui, cm, chains = view
    assert v.offered() and not v.shown and v.mode() == "grid" and v.bridge is None
    v.toggle()
    b = v.bridge
    assert v.shown and b.grid is v.hosts[0] and not v.lowerHalf
    assert b.settings == {"surface": "grid", "grid_client": "norns-0"}
    cm.active = 2
    v.refresh()                                                 # (the overlay follows the active chain)
    assert v.shown and b.grid is v.hosts[1] and b.settings["grid_client"] == "norns-1"
    assert chains[1].ease["state"]["surface"] == "grid"         # (the chain before: its state kept)
    ui.current_screen = "pattern_editor"                        # (STEP: over its lower half)
    v.refresh()
    assert v.shown and v.lowerHalf and b.grid is v.hosts[1]
    ui.current_screen = "admin"                                 # (no toggle there: no overlay)
    v.refresh()
    assert not v.shown and b.grid is None
    ui.current_screen = "mixer"
    v.refresh()
    assert v.shown                                              # (still on)
    cm.active = 4
    v.refresh()
    assert not v.offered() and not v.shown and v.mode() == ""   # (an audio chain: none)
    cm.active = 1
    v.toggle()
    assert not v.shown and b.grid is None


def test_a_synth_chain_plays_its_mode_on_its_channels(view):
    v, ui, cm, chains = view
    cm.active = 3
    assert [m["id"] for m in v.modes()] == ["keygrid", "drums", "hands"] and v.mode() == "keygrid"
    v.toggle()
    b = v.bridge
    assert b.settings["surface"] == "keygrid" and b.grid is None
    assert v.instrument.channel_modes == [{"mode": "channel", "channel": 3}]
    v.set_mode("drums")                                         # (shown: switched at once)
    assert chains[3].ease["mode"] == "drums" and b.settings["surface"] == "drums"
    v.set_mode("grid")                                          # (not one of its modes)
    assert chains[3].ease["mode"] == "drums"
    cm.active = 1
    v.refresh()
    assert chains[3].ease["state"]["surface"] == "drums" and v.instrument.released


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


def test_the_bar_toggle_stays_on_the_screen(view):
    v, ui, cm, chains = view
    for screen in ("mixer", "chain_control", "launcher", "pattern_editor", "arranger"):
        ui.current_screen = screen
        [b] = v.view_button()
        assert b["id"] == "ease" and b["lit"] is False and b["title"] == "Show the ease-mpe surface"
        b["tap"]()
        assert ui.current_screen == screen and v.shown          # (an overlay: the screen stays)
        [b] = v.view_button()
        assert b["lit"] is True and b["title"] == "Hide the ease-mpe surface"
        b["tap"]()
        assert not v.shown
    ui.current_screen = "admin"
    assert v.view_button() == []


def test_a_long_press_lists_the_modes(view):
    v, ui, cm, chains = view
    cm.active = 3
    ui.current_screen = "launcher"
    [b] = v.view_button()
    b["hold"]()
    bs = v.view_button()
    assert [(x["id"], x["label"], x["lit"]) for x in bs[1:]] == [("ease_keygrid", "Keys", True),
                                                               ("ease_drums", "Drums", False),
                                                               ("ease_hands", "Hands", False)]
    bs[3]["tap"]()                                              # (Hands: chosen, the overlay on)
    assert chains[3].ease["mode"] == "hands" and ui.current_screen == "launcher" and v.shown
    assert v.bridge.settings["surface"] == "hands" and len(v.view_button()) == 1   # (the list closed)


def test_a_norns_chain_offers_its_surface_then_the_midi_modes(view):
    v, ui, cm, chains = view
    assert [m["id"] for m in v.modes()] == ["grid", "keygrid", "drums", "hands"] and v.mode() == "grid"
    v.toggle()
    b = v.bridge
    assert b.grid is v.hosts[0]
    v.set_mode("keygrid")                                       # (keys into norns' MIDI: no host shown)
    assert chains[1].ease["mode"] == "keygrid" and b.settings["surface"] == "keygrid" and b.grid is None
    assert v.instrument.channel_modes[-1] == {"mode": "channel", "channel": 1}
    v.set_mode("grid")
    assert b.grid is v.hosts[0] and b.settings["surface"] == "grid"


def test_a_remote_surface_shows_the_grid_fullscreen_on_every_screen(view):
    """REMOTE_SURFACE (a kit controlling this zynthian, zynqt/remote_feeds.py): the overlay fills the
    window on every screen, never a half; it ends with the subscription"""
    v, ui, cm, chains = view
    ui.current_screen = "admin"                                 # (no toggle there)
    v.set_fullscreen(True)
    assert v.shown and v.fullscreen and v.bridge.grid is v.hosts[0]
    parts = ("grid_screen", "grid_controls", "grid_arc")
    assert [v.bridge.settings[k] for k in parts] == [False] * 3     # (only the grid: the kit shows the rest)
    assert v.hosts[0].host.show == (False, False, False)
    ui.current_screen = "pattern_editor"
    v.refresh()
    assert v.shown and not v.lowerHalf
    v.set_fullscreen(False)
    assert not v.shown and not v.fullscreen
    v.toggle()                                                  # (the overlay again: its parts as before)
    ui.current_screen = "chain_control"
    v.refresh()
    assert v.shown and [v.bridge.settings[k] for k in parts] == [True] * 3


def test_the_touch_controllers_are_in_the_ease_list_and_hide_the_overlay(view):
    """A DrivenByMoss touch controller (zynqt/touch_controllers.py): an entry after the chain's modes in
    the toggle's list; while it shows, the ease overlay doesn't (one engine on the touchscreen)"""
    v, ui, cm, chains = view
    toggled = []
    ui.touch_controllers = SimpleNamespace(available=True, device=None, toggle=lambda: toggled.append(1))
    cm.active = 1
    v.toggle()
    assert v.shown
    ease = v.view_button()[0]
    assert ease["hold"] is not None
    ease["hold"]()
    buttons = v.view_button()
    assert buttons[0]["id"] == "ease" and buttons[-1]["id"] == "touch_push3"   # (after the chain's modes)
    buttons[-1]["tap"]()
    assert toggled == [1]
    ui.touch_controllers.device = object()                      # (it shows)
    assert not v.shown
