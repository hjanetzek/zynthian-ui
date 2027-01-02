"""ease-mpe inside zynthian's Qt UI (ease-mpe's doc/EMBEDDING.md "The ease-mpe view of zynthian's
chains"): the active chain's ease-mpe surface as an **overlay** over the screen shown (Main.qml,
EaseOverlay.qml: under the bars, so the screen's top bar, its transport and recording stay; on the
sequencer screens, STEP and the arranger, its lower half, the pattern above), switched on and off by
a toggle in the top bar (the daw layout's view buttons, zynqt.bar_actions) on the screens about the
active chain and its sequences; it follows the active chain. Its mode (ease-mpe's surface: keys,
drums, handpan, hands, thunder for a chain that plays MIDI, a norns chain's remote surface) and the
instrument's settings are remembered per chain (chain.ease, saved with the chain). A long press on
the toggle lists the chain's modes in the top bar.

- **One instrument** (ease_mpe.Instrument, its MIDI into zynthian's router as the UI's: zyncore's
  ui_send_*, ZynCoreMidiOut) and **one EaseBridge** for the whole UI; the shown chain's state is in
  it while its view is shown (from_dict when shown, to_dict when hidden), its MPE channels from the
  chain (chain_manager.mpe_input_mode).
- **A norns chain's remote surface**: zynthian is the one host of each norns' surface file
  (surface-norns-N.shm): a GridHost pinned to norns-N per norns chain, claimed from the chain's start
  (norns plugs its grid and arc while a host is there; a controller's sections read the same host
  with snapshot() and post_*), shown by EaseView (it sets the shown surface's visible) through the
  bridge (set_grid: the instrument's touches and the native engine follow the shown host).
- **One timer** ticks every host on the Qt thread (GridHost is single-threaded but for snapshot()
  and the posts): the shown host every 16 ms, the others every ~100 ms.

Without the ease_mpe package there's no ease-mpe view (available false: no toggle)."""

import ctypes
import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

from zynqt.mpe_input import CHAIN_SCREENS

GLYPH = "\uf00a"                # th: a grid of keys
TICK_MS = 16
HIDDEN_EVERY = 6                # a hidden host's tick: every 6th (~100 ms)
SCAN_MS = 1000                  # the norns chains looked for again
GRID = "grid"                   # ease-mpe's surface mode of a remote surface (a norns)
# The screens with the toggle: those about a chain (the active chain) and the ones about the active
# chain's sequences (PADS: the selected pad's chain is the active one; STEP; the arranger)
SCREENS = CHAIN_SCREENS + ("launcher", "pattern_editor", "arranger")
HALF_SCREENS = ("pattern_editor", "arranger")

_ease = None                    # the ease_mpe module, False: not installed


def ease_mpe():
    global _ease
    if _ease is None:
        try:
            import ease_mpe as m
            from ease_mpe import qt_surface, qt_bridge  # noqa: F401
            _ease = m
        except Exception as e:
            logging.info(f"ease-mpe isn't there ({e}): no ease-mpe view")
            _ease = False
    return _ease or None


def setup_engine(engine):
    """ease-mpe's QML module on the engine's import path, its QML types registered (once per engine)"""
    m = ease_mpe()
    if m is None:
        return False
    from ease_mpe import qt_surface
    qt_surface.register_types()
    engine.addImportPath(m.qml_import_path())
    return True


def norns_instance(chain):
    """The norns instance of a norns chain, else None"""
    for slot in getattr(chain, "synth_slots", []) or []:
        for proc in slot:
            eng = getattr(proc, "engine", None)
            if getattr(eng, "nickname", None) == "NR" and getattr(eng, "instance", None) is not None:
                return eng.instance
    return None


def norns_engine(chain):
    """The norns engine of a norns chain, else None"""
    for slot in getattr(chain, "synth_slots", []) or []:
        for proc in slot:
            eng = getattr(proc, "engine", None)
            if getattr(eng, "nickname", None) == "NR":
                return eng
    return None


def plays_midi(chain):
    """A chain the MIDI modes play: one with MIDI input (an instrument, a MIDI chain), not Main"""
    return (getattr(chain, "midi_chan", None) is not None and getattr(chain, "chain_id", 0) != 0
            and bool(getattr(chain, "synth_slots", None) or getattr(chain, "midi_slots", None)))


def surface_modes():
    """ease-mpe's modes: [{id, label, midi, setup}] (ease_mpe.settings.SURFACE_MODES)"""
    from ease_mpe import settings
    return [dict(m) for m in settings.SURFACE_MODES]


def zyncore_midi_out(lib):
    """ease-mpe's MIDI into zynthian's router as the UI's (zynmidirouter's ZMIP_FAKE_UI), after
    ease-mpe's examples/zyncore_midi_out.py; channels 0-based"""
    from ease_mpe.output import MidiOut

    class ZynCoreMidiOut(MidiOut):
        def __init__(self, lib):
            self.lib = lib

        def note_on(self, chan, note, velocity):
            self.lib.ui_send_note_on(chan, note, max(1, min(127, velocity)))

        def note_off(self, chan, note, velocity=64):
            self.lib.ui_send_note_off(chan, note, velocity)

        def pitch_bend(self, chan, value):
            self.lib.ui_send_pitchbend_change(chan, max(0, min(16383, value)))

        def cc(self, chan, controller, value):
            self.lib.ui_send_ccontrol_change(chan, controller, max(0, min(127, value)))

        def channel_pressure(self, chan, value):
            self.lib.ui_send_chan_press(chan, max(0, min(127, value)))

        def raw(self, data):
            buffer = (ctypes.c_uint8 * len(data)).from_buffer_copy(bytes(data))
            self.lib.ui_send_midi_event(buffer, len(data))

    return ZynCoreMidiOut(lib)


class EaseView(QObject):
    changed = Signal()

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.hosts = {}             # norns instance -> ease_mpe.qt_surface.SurfaceBridge (its GridHost claimed)
        self.instrument = None
        self._bridge = None
        self._shown_chain = None    # the chain whose view is shown (its state in the instrument)
        self._modes_open = False    # the top bar lists the chain's modes (a long press on the toggle)
        self._overlay = False       # the overlay is on (the toggle)
        # a remote surface controls this zynthian (REMOTE_SURFACE, docs/remote-surface.md): the overlay
        # fills the whole window, on every screen
        self._fullscreen = False
        self._parts_saved = None    # the grid's other parts' settings before fullscreen hid them
        self._ticks = 0
        self._tick_timer = QTimer(self, interval=TICK_MS)
        self._tick_timer.timeout.connect(self._tick)
        self._scan_timer = QTimer(self, interval=SCAN_MS)
        self._scan_timer.timeout.connect(self.scan)
        if self.available:
            self._scan_timer.start()

    @Property(bool, constant=True)
    def available(self):
        return ease_mpe() is not None

    @property
    def chain_manager(self):
        return self.ui.chain_manager

    def chain(self):
        try:
            return self.chain_manager.get_active_chain()
        except Exception:
            return None

    def make_bridge(self):
        """The instrument and the bridge (once, on the Qt thread), None without ease-mpe"""
        if self._bridge is None and self.available:
            from ease_mpe import Instrument
            from ease_mpe.qt_bridge import EaseBridge
            from zyncoder.zyncore import lib_zyncore
            self.instrument = Instrument(zyncore_midi_out(lib_zyncore))
            self._bridge = EaseBridge(self.instrument, self, own_grid=False)
        return self._bridge

    @Property(QObject, notify=changed)
    def bridge(self):
        """The EaseBridge (QML: EaseView's engine), None until a view was shown"""
        return self._bridge

    # ---- the hosts: one per norns chain --------------------------------------------------------

    @Slot()
    def scan(self):
        """A host for every norns chain (claimed), none for a norns gone"""
        if not self.available:
            return
        try:
            chains = list(self.chain_manager.chains.values())
        except Exception:
            return
        running = {n for n in (norns_instance(c) for c in chains) if n is not None}
        engines = {norns_instance(c): norns_engine(c) for c in chains if norns_instance(c) is not None}
        for n in sorted(running - set(self.hosts)):
            from ease_mpe.grid_host import GridHost
            from ease_mpe.qt_surface import SurfaceBridge
            try:
                bridge = SurfaceBridge(GridHost(choice=f"norns-{n}", name="zynthian"), parent=self)
                bridge.set_options(True, f"norns-{n}", True, True, "auto",
                                   self.instrument.settings if self.instrument is not None else None)
            except Exception as e:
                logging.warning(f"ease-mpe: no host for norns {n}: {e}")
                continue
            self.hosts[n] = bridge
            logging.info(f"ease-mpe: hosting norns {n}'s surface")
        for n in sorted(set(self.hosts) - running):
            bridge = self.hosts.pop(n)
            if self._bridge is not None and getattr(self._bridge, "grid", None) is bridge:
                self._bridge.set_grid(None)
            bridge.close()
            bridge.deleteLater()
        # Each norns engine reads its host (a controller's pad mode: snapshot() and post_key from its thread)
        for n, eng in engines.items():
            bridge = self.hosts.get(n)
            if eng is not None and getattr(eng, "surface_host", None) is not (bridge.host if bridge else None):
                eng.surface_host = bridge.host if bridge else None
        if self.hosts and not self._tick_timer.isActive():
            self._tick_timer.start()
        elif not self.hosts:
            self._tick_timer.stop()
        self.refresh()

    def _tick(self):
        self._ticks += 1
        shown = getattr(self._bridge, "grid", None) if self._bridge is not None else None
        for n, bridge in list(self.hosts.items()):
            if bridge is shown or self._ticks % HIDDEN_EVERY == 0:
                try:
                    bridge.tick()
                except Exception as e:
                    logging.debug(f"ease-mpe host {n}: {e}")

    def close(self):
        self._hide()
        self._tick_timer.stop()
        self._scan_timer.stop()
        for bridge in self.hosts.values():
            bridge.close()
        self.hosts = {}

    # ---- a chain's modes -----------------------------------------------------------------------

    def modes(self, chain=None):
        """The modes the chain's view offers: a chain that plays MIDI the MIDI modes, a norns chain its
        remote surface first (its host there), then the MIDI modes (into norns' MIDI); [] none"""
        chain = chain if chain is not None else self.chain()
        if chain is None or not self.available:
            return []
        modes = surface_modes()
        midi = [m for m in modes if m["midi"]] if plays_midi(chain) else []
        n = norns_instance(chain)
        if n is not None and n in self.hosts:
            return [m for m in modes if m["id"] == GRID] + midi
        return midi

    def offered(self, chain=None):
        return bool(self.modes(chain))

    def mode(self, chain=None):
        """The chain's mode: its own choice, else its first"""
        chain = chain if chain is not None else self.chain()
        ids = [m["id"] for m in self.modes(chain)]
        if not ids:
            return ""
        return chain.ease.get("mode") if chain.ease.get("mode") in ids else ids[0]

    def on_screen(self):
        return getattr(self.ui, "current_screen", None) in SCREENS

    @Property(bool, notify=changed)
    def shown(self):
        """The overlay shows: on, on a screen with the toggle, for an active chain with a view; with a
        remote surface on every screen (fullscreen)"""
        touch = getattr(self.ui, "touch_controllers", None)
        if touch is not None and touch.device is not None:
            return False            # (a touch controller shows: one engine on the touchscreen)
        return (self._fullscreen or (self._overlay and self.on_screen())) and self.offered()

    @Property(bool, notify=changed)
    def fullscreen(self):
        """The overlay fills the window (a remote surface controls this zynthian)"""
        return self._fullscreen

    def set_fullscreen(self, on):
        """A remote surface came (on) or went: the active chain's view over the whole window"""
        on = bool(on)
        if on != self._fullscreen:
            self._fullscreen = on
            self._hide()                # (shown again: with or without the grid's other parts)
            self.refresh()

    @Property(bool, notify=changed)
    def lowerHalf(self):
        """The overlay takes the screen's lower half (the sequencer screens: the pattern above)"""
        return not self._fullscreen and getattr(self.ui, "current_screen", None) in HALF_SCREENS

    @Property(str, notify=changed)
    def modeName(self):
        return self.mode()

    # ---- showing a chain's view ----------------------------------------------------------------

    def _target(self):
        """The chain whose view shows now: the active chain, while the overlay shows"""
        return self.chain() if self.shown else None

    def _hide(self):
        chain = self._shown_chain
        if chain is None:
            return
        self._shown_chain = None
        try:
            self.instrument.release_all()
            chain.ease["state"] = self.instrument.to_dict()
        except Exception as e:
            logging.warning(f"ease-mpe: the chain's state: {e}")
        self._bridge.set_grid(None)

    def _show(self, chain):
        bridge = self.make_bridge()
        inst = self.instrument
        state = chain.ease.get("state")
        n = norns_instance(chain)
        mode = self.mode(chain)
        try:
            if state:
                inst.from_dict(state)
            if mode == GRID:
                bridge.apply({"surface": GRID, "grid_client": f"norns-{n}"})
                self._grid_parts(bridge, inst)
            else:
                bridge.set("surface", mode)
                inst.apply_channel_mode(self.chain_manager.mpe_input_mode(chain), send_config=False)
        except Exception as e:
            logging.warning(f"ease-mpe: showing the chain's view: {e}")
        surface = self.hosts.get(n) if mode == GRID and n is not None else None
        bridge.set_grid(surface)
        if surface is not None:
            # (the host shows the parts as the settings say: an attached host doesn't read them again)
            s = getattr(inst, "settings", None)
            show = getattr(surface.host, "set_show", None)
            if s is not None and callable(show):
                show(*(getattr(s, k, True) for k in self.GRID_PARTS))
        self._shown_chain = chain

    GRID_PARTS = ("grid_screen", "grid_controls", "grid_arc")

    def _grid_parts(self, bridge, inst):
        """Fullscreen (a remote surface shows norns' screen, keys and arc): only the grid; after it the
        parts as they were"""
        settings = getattr(inst, "settings", None)
        if self._fullscreen:
            if self._parts_saved is None:
                self._parts_saved = {k: getattr(settings, k, True) for k in self.GRID_PARTS}
            bridge.apply({k: False for k in self.GRID_PARTS})
        elif self._parts_saved is not None:
            bridge.apply(self._parts_saved)
            self._parts_saved = None

    @Slot()
    def refresh(self):
        """The shown chain's state in the instrument, its host the bridge's grid"""
        target = self._target()
        if target is not self._shown_chain:
            self._hide()
            if target is not None:
                self._show(target)
        self.changed.emit()

    # ---- the top bar ---------------------------------------------------------------------------

    def view_button(self):
        """The top bar's toggle (zynqt.bar_actions: after the screen's own view buttons) on the
        screens about the active chain with an ease-mpe view, lit while the overlay shows; a long
        press lists the chain's modes after it (with more than one: each a button, the chain's own
        lit). []: none"""
        if not self.on_screen() or not self.offered():
            self._modes_open = False
            return []
        shown = self.shown
        modes = self.modes()
        # (the DrivenByMoss touch controllers: controller views after the chain's modes)
        touch = getattr(self.ui, "touch_controllers", None)
        extra = []
        if touch is not None and touch.available:
            extra.append({"id": "touch_push3", "label": "Push 3", "lit": touch.device is not None,
                          "title": "The touch Push 3 (DrivenByMoss)", "tap": touch.toggle})
        listed = len(modes) > 1 or extra
        buttons = [{"id": "ease", "glyph": GLYPH, "lit": shown,
                    "title": "Hide the ease-mpe surface" if shown else "Show the ease-mpe surface",
                    "tap": self.toggle, "hold": self.toggle_modes if listed else None}]
        if self._modes_open and listed:
            current = self.mode()
            for m in (modes if len(modes) > 1 else []):
                buttons.append({"id": "ease_" + m["id"], "label": m["label"], "lit": m["id"] == current,
                                "title": f"ease-mpe: {m['label']}", "tap": lambda i=m["id"]: self.set_mode(i)})
            buttons += extra
        return buttons

    @Slot()
    def toggle(self):
        """The overlay on or off"""
        self._modes_open = False
        self._overlay = not self._overlay
        self.refresh()

    def toggle_modes(self):
        self._modes_open = not self._modes_open
        self.changed.emit()

    def set_mode(self, mode):
        """The chain's mode, the overlay on"""
        chain = self.chain()
        if chain is None or mode not in [m["id"] for m in self.modes(chain)]:
            return
        chain.ease["mode"] = mode
        self._modes_open = False
        self._overlay = True
        if self._shown_chain is chain:
            self._hide()                # (shown again with the mode: grid or MIDI, its host or none)
        self.refresh()
