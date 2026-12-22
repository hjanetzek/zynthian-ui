"""MPE input here (docs/modulation.md "MPE input here") and CC74 for MPE chains:

- chain_manager.mpe_input_routing / route_mpe_input: the MPE input devices (the ease-mpe keygrid's
  zmip) routed to one chain only, back to all chains, off for a chain; "on" / "shared" / "off", None
  without a device or for a chain without MIDI input; other devices untouched; a new chain gets a
  narrowed device only while it plays all chains;
- mpe_input_fixes / apply_mpe_input_fix: what makes a chain take MPE (all channels, per-note
  modulation with MPE controller input, MPE controller input, the MPE flag);
- the Qt model (zynqt.mpe_input.MpeInput): shown on the chain screens only, a tap routes, the offer
  for a chain not taking MPE, the menu when already routed only here; the CUIA."""

import types

import pytest

from tests.unit.test_mpe_expander import AMYX
from tests.unit.test_mpe_cc74 import KEYBOARD, KEYGRID, ccs, chain, router  # noqa: F401 (fixture)
from zyngine.zynthian_chain_manager import zynthian_chain_manager as CM


METHODS = ("mpe_input_mode", "mpe_input_routing", "route_mpe_input", "mpe_input_devices", "_chain_arg",
           "mpe_input_fixes",
           "apply_mpe_input_fix", "_mpe_input_narrowed", "_init_chain_zmop", "set_chain_per_note",
           "_per_note_changed")


def manager(*chains, poly=True):
    modulation = types.SimpleNamespace(poly_supported=lambda: poly, poly_changed=lambda: None)
    cm = types.SimpleNamespace(chains={c.chain_id: c for c in chains}, active_chain=chains[0] if chains else None,
                               state_manager=types.SimpleNamespace(modulation=modulation), calls=[])
    for name in METHODS:
        setattr(cm, name, types.MethodType(getattr(CM, name), cm))
    cm._mpe_zmips = CM._mpe_zmips
    cm._takes_mpe_input, cm._chain_receives = CM._takes_mpe_input, CM._chain_receives
    cm._UNSET = CM._UNSET

    def set_midi_chan(chain_id, chan, send_signal=False):
        cm.calls.append(("set_midi_chan", chain_id, chan))
        cm.chains[chain_id].set_midi_chan(chan)

    def set_engine_mpe(code, value):
        cm.calls.append(("set_engine_mpe", code, value))
        for c in cm.chains.values():
            c.synth_slots[0][0].eng_info["URL"] = AMYX if value else "urn:other"
            c.init_MPE()
    cm.set_midi_chan, cm.set_engine_mpe = set_midi_chan, set_engine_mpe
    cm.get_active_chain = lambda: cm.active_chain
    cm.get_chain = lambda i: cm.chains.get(i)
    return cm


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------

def test_the_default_is_shared_and_here_routes_to_one_chain_only(router):
    a, b = chain(1, 0xFFFF), chain(2, 0xFFFF)
    cm = manager(a, b)
    assert cm.mpe_input_routing(a) == "shared" and cm.mpe_input_routing(b) == "shared"
    assert cm.route_mpe_input(a, "here")
    assert cm.mpe_input_routing(a) == "on" and cm.mpe_input_routing(b) == "off"
    assert [z for z in range(16) if router.routes[(z, KEYGRID)]] == [a.zmop_index]
    # the other device untouched
    assert all((z, KEYBOARD) not in router.routes for z in range(16))
    # switched to the other chain
    cm.route_mpe_input(b, "here")
    assert cm.mpe_input_routing(a) == "off" and cm.mpe_input_routing(b) == "on"
    # back to all chains, and off for one
    cm.route_mpe_input(b, "all")
    assert all(router.routes[(z, KEYGRID)] for z in range(16))
    assert cm.mpe_input_routing(a) == "shared"
    cm.route_mpe_input(a, "off")
    assert cm.mpe_input_routing(a) == "off" and cm.mpe_input_routing(b) == "on"
    # the active chain by default
    cm.active_chain = a
    cm.route_mpe_input()
    assert cm.mpe_input_routing() == "on"


def test_none_without_a_device_or_midi_input(router):
    a = chain(1, 0xFFFF)
    nz = chain(2, 0xFFFF)
    nz.zmop_index = None
    cm = manager(a, nz)
    assert cm.mpe_input_routing(nz) is None and not cm.route_mpe_input(nz, "here")
    router.devices[KEYGRID] = None
    assert cm.mpe_input_routing(a) is None and not cm.route_mpe_input(a, "here")


def test_a_new_chain_gets_a_narrowed_device_only_while_it_plays_all_chains(router, monkeypatch):
    a, b = chain(1, 0xFFFF), chain(2, 4)
    cm = manager(a, b)
    cm.is_free_zmop_index = lambda iz: True
    cm.get_next_free_zmop_index = lambda: 9
    new = chain(3, 5)
    new.zmop_index = None
    cm._init_chain_zmop(new, 7)
    assert router.routes[(7, KEYGRID)] == 1 and router.routes[(7, KEYBOARD)] == 1
    cm.route_mpe_input(a, "here")
    cm.chains[3] = new
    other = chain(4, 6)
    other.zmop_index = None
    cm._init_chain_zmop(other, 8)
    assert router.routes[(8, KEYGRID)] == 0 and router.routes[(8, KEYBOARD)] == 1
    cm.chains[4] = other
    assert cm.mpe_input_routing(a) == "on"


# ---------------------------------------------------------------------------
# The offer: what makes a chain take MPE
# ---------------------------------------------------------------------------

def test_the_fixes_per_chain(router):
    one = chain(1, 4)                       # an MPE synth on one channel: takes MPE (from its MPE devices)
    assert manager(one).mpe_input_fixes(one) == []
    assert manager(chain(2, 0xFFFF)).mpe_input_fixes() == []            # takes MPE already
    plain = chain(3, 4, mpe=False)
    assert manager(plain).mpe_input_fixes(plain) == ["mpe_synth"]
    pn = chain(4, 4)
    pn.set_per_note_state({"voices": 4})
    pn.set_mpe_expander(0)
    assert manager(pn).mpe_input_fixes(pn) == ["mpe_input"]
    midi = chain(5, 4)
    midi.is_synth = lambda: False
    assert manager(midi).mpe_input_fixes(midi) == []


def test_applying_a_fix(router):
    one = chain(1, 4)
    cm = manager(one)
    assert not cm.apply_mpe_input_fix(one, "all_channels")     # not offered: it takes MPE on its channel
    two = chain(2, 4, mpe=False)
    two.takes_per_note = lambda: True
    cm = manager(two)
    assert cm.apply_mpe_input_fix(two, "per_note")
    assert two.per_note and two.mpe_input
    plain = chain(3, 4, mpe=False)
    cm = manager(plain)
    assert cm.apply_mpe_input_fix(plain, "mpe_synth")
    # the flag only: the chain keeps its channel and takes MPE there
    assert cm.calls[0][0] == "set_engine_mpe" and not [c for c in cm.calls if c[0] == "set_midi_chan"]
    assert plain.midi_chan == 4 and cm.mpe_input_mode(plain)["mode"] == "mpe"


# ---------------------------------------------------------------------------
# The Qt model
# ---------------------------------------------------------------------------

class FakeUI:
    def __init__(self, cm, screen="chain_control"):
        self.chain_manager = cm
        self.current_screen = screen
        self.infos, self.options = [], []

    def show_info(self, text, ms=2500):
        self.infos.append(text)

    def show_options(self, title, options, selected=0, help_fpath=None):
        self.options.append((title, options))

    def choose(self, label):
        title, options = self.options[-1]
        action = next(a for text, a, _, _ in options if text.startswith(label))
        action()


@pytest.fixture
def qt(router):
    pytest.importorskip("PySide6.QtCore")
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])
    from zynqt.mpe_input import MpeInput
    return MpeInput, app


def test_shown_on_the_chain_screens_only(qt, router):
    MpeInput, _ = qt
    a, b = chain(1, 0xFFFF), chain(2, 0xFFFF)
    ui = FakeUI(manager(a, b))
    m = MpeInput(ui)
    for screen in ("chain_control", "chain_options", "chain_manager", "mixer"):
        ui.current_screen = screen
        m.refresh()
        assert m.shown and m.state == "shared"
    for screen in ("launcher", "zs3", "admin", "option"):
        ui.current_screen = screen
        m.refresh()
        assert not m.shown and m.state == ""
    ui.current_screen = "mixer"
    router.devices[KEYGRID] = None
    m.refresh()
    assert not m.shown


def test_a_tap_routes_here_then_gives_the_menu(qt, router):
    MpeInput, _ = qt
    a, b = chain(1, 0xFFFF), chain(2, 0xFFFF)
    cm = manager(a, b)
    ui = FakeUI(cm)
    m = MpeInput(ui)
    seen = []
    m.changed.connect(lambda: seen.append(m.state))
    m.tap()
    assert cm.mpe_input_routing(a) == "on" and m.state == "on" and seen == ["on"]
    assert ui.infos[-1].startswith("MPE input:") and not ui.options
    m.tap()
    title, options = ui.options[-1]
    assert [o[0] for o in options] == ["MPE keygrid: this chain only", "Back to all chains", "Off for this chain"]
    ui.choose("Back to all chains")
    assert m.state == "shared"
    m.tap()
    m.tap()
    ui.choose("Off for this chain")
    assert m.state == "off" and cm.mpe_input_routing(b) == "off"
    # another chain: one tap switches it there
    cm.active_chain = b
    m.tap()
    assert cm.mpe_input_routing(b) == "on" and cm.mpe_input_routing(a) == "off"


def test_a_chain_not_taking_mpe_gets_the_offer(qt, router):
    MpeInput, _ = qt
    one, other = chain(1, 4, mpe=False), chain(2, 0xFFFF)
    cm = manager(one, other)
    ui = FakeUI(cm)
    m = MpeInput(ui)
    m.tap()
    assert cm.mpe_input_routing(one) == "shared"        # nothing changed yet
    title, options = ui.options[-1]
    labels = [o[0] for o in options]
    assert labels == ["Not taking MPE: plays channel 5 only", "Take MPE: mark as MPE synth", "Route it as it is"]
    ui.choose("Take MPE: mark as MPE synth")
    # the flag: it takes MPE on its own channel (its MPE device's route on all channels)
    assert one.midi_chan == 4 and cm.mpe_input_routing(one) == "on"
    assert cm.mpe_input_mode(one)["mode"] == "mpe" and 74 in ccs(router, one)
    # as it is: routed, the channel kept
    two = chain(3, 6, mpe=False)
    other = chain(2, 0xFFFF, mpe=False)
    cm = manager(two, other)
    ui = FakeUI(cm)
    MpeInput(ui).tap()
    ui.choose("Route it as it is")
    assert two.midi_chan == 6 and cm.mpe_input_routing(two) == "on" and "channel 7" in ui.infos[-1]
