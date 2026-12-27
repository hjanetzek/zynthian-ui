"""ease-mpe inside zynthian's Qt UI (ease-mpe's doc/EMBEDDING.md): the ease-mpe view of the active
chain, switched with the zynthian view by the top bar's view button in the daw layout
(ChainControl.view_button), remembered per chain (chain.ease["shown"], saved with the chain).

A norns chain's view is its remote surface (ease-mpe's RemoteSurface: norns' screen, K1-K3,
E1-E3, its grid and arc), from the ease-mpe surface file norns writes (surface-norns-N.shm).
zynthian is that file's one host while the chain runs: a GridHost pinned to the chain's norns
(choice "norns-N") per norns chain, claimed from the chain's start (norns plugs its grid and arc
while a host is there: the control surfaces' sections read the same host), shown (GRID_VISIBLE)
only while the view shows it. One timer ticks them all, on the Qt thread (GridHost is
single-threaded): the shown host every 16 ms (touches, drawing), the others every ~100 ms (the
heartbeat, the client's restarts).

Without the ease_mpe package there's no ease-mpe view (available false: no view button)."""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

from zynqt.mpe_input import CHAIN_SCREENS

GLYPH = "\uf00a"                # th: a grid of keys
TICK_MS = 16
HIDDEN_EVERY = 6                # a hidden host's tick: every 6th (~100 ms)
SCAN_MS = 1000                  # the norns chains looked for again

_ease = None                    # the ease_mpe module, False: not installed


def ease_mpe():
    global _ease
    if _ease is None:
        try:
            import ease_mpe as m
            from ease_mpe import qt_surface  # noqa: F401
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


class EaseView(QObject):
    changed = Signal()

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.hosts = {}             # norns instance -> ease_mpe.qt_surface.SurfaceBridge (its GridHost claimed)
        self._shown_n = None        # the instance whose host is shown (GRID_VISIBLE)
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
        for n in sorted(running - set(self.hosts)):
            from ease_mpe.grid_host import GridHost
            from ease_mpe.qt_surface import SurfaceBridge
            try:
                bridge = SurfaceBridge(GridHost(choice=f"norns-{n}", name="zynthian"), parent=self)
                bridge.set_options(True, f"norns-{n}", True, True, "auto")
            except Exception as e:
                logging.warning(f"ease-mpe: no host for norns {n}: {e}")
                continue
            self.hosts[n] = bridge
            logging.info(f"ease-mpe: hosting norns {n}'s surface")
        for n in sorted(set(self.hosts) - running):
            bridge = self.hosts.pop(n)
            if self._shown_n == n:
                self._shown_n = None
            bridge.close()
            bridge.deleteLater()
        if self.hosts and not self._tick_timer.isActive():
            self._tick_timer.start()
        elif not self.hosts:
            self._tick_timer.stop()
        self.refresh()

    def _tick(self):
        self._ticks += 1
        for n, bridge in list(self.hosts.items()):
            if n == self._shown_n or self._ticks % HIDDEN_EVERY == 0:
                try:
                    bridge.tick()
                except Exception as e:
                    logging.debug(f"ease-mpe host {n}: {e}")

    def close(self):
        self._tick_timer.stop()
        self._scan_timer.stop()
        for bridge in self.hosts.values():
            bridge.close()
        self.hosts = {}

    # ---- the active chain's view ---------------------------------------------------------------

    def offered(self, chain=None):
        """The chain has an ease-mpe view (a norns chain, its host there)"""
        chain = chain if chain is not None else self.chain()
        return chain is not None and norns_instance(chain) in self.hosts

    @Property(bool, notify=changed)
    def shown(self):
        chain = self.chain()
        return self.offered(chain) and bool(chain.ease.get("shown"))

    @Property(QObject, notify=changed)
    def surface(self):
        """The active chain's SurfaceBridge (a norns chain), else None"""
        chain = self.chain()
        n = norns_instance(chain) if chain is not None else None
        return self.hosts.get(n) if n is not None else None

    @Property(str, notify=changed)
    def mode(self):
        """What the view shows: "surface" (a client's remote surface), "" none"""
        return "surface" if self.surface is not None else ""

    def view_button(self):
        """The top bar's toggle (zynqt.bar_actions: after the screen's own view buttons) on the
        screens about a chain (zynqt.mpe_input.CHAIN_SCREENS: the active chain) with an ease-mpe
        view; lit while the chain's view is the ease-mpe one. None: no button"""
        if getattr(self.ui, "current_screen", None) not in CHAIN_SCREENS or not self.offered():
            return None
        shown = self.shown
        return {"id": "ease", "glyph": GLYPH, "lit": shown,
                "title": "Show the zynthian view" if shown else "Show the ease-mpe view", "tap": self.tap}

    def tap(self):
        """The toggle: on chain control the chain's view switches; on the other screens about the
        chain, chain control opens with the ease-mpe view"""
        chain = self.chain()
        if not self.offered(chain):
            return
        if getattr(self.ui, "current_screen", None) != "chain_control":
            chain.ease["shown"] = True
            self.ui.show_screen("chain_control")
        else:
            chain.ease["shown"] = not chain.ease.get("shown", False)
        self.refresh()

    @Slot()
    def toggle(self):
        chain = self.chain()
        if not self.offered(chain):
            return
        chain.ease["shown"] = not chain.ease.get("shown", False)
        self.refresh()

    @Slot()
    def refresh(self):
        """The active chain's host shown (GRID_VISIBLE) while its view is, the others not"""
        chain = self.chain()
        on_screen = getattr(self.ui, "current_screen", None) == "chain_control"
        n = norns_instance(chain) if chain is not None and self.shown and on_screen else None
        if n != self._shown_n:
            old = self.hosts.get(self._shown_n)
            if old is not None:
                old.visible = False
            new = self.hosts.get(n)
            if new is not None:
                new.visible = True
                new.tick()
            self._shown_n = n
        self.changed.emit()
