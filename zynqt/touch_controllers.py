"""DrivenByMoss touch controllers in the Qt UI (drivenbymoss-rust doc/TOUCH_CONTROLLER_PLAN.md §4.5): a
controller drawn on zynthian's screen, a controller view of its own (not a chain's mode: it follows
zynthian's selection as the hardware does), offered in the top bar's ease list.

open() makes the surface (dbm_sim.VirtualDevice, on the GUI thread, before the controller starts),
loads its driver (zyngine/ctrldev/zynthian_ctrldev_dbm_push3_touch.py, the ctrldev manager's virtual
device "VIRT:push3"), and once the controller runs its pads: ease-mpe's EasePads into the core's
note source; then the view shows (TouchControllerView.qml in Main.qml, over the whole window).
close() ends the pads, then the driver. Only one touch view and the ease overlay at a time: each
engine reads the touchscreen, the shown one is active (EaseView.active)."""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

READY_POLL_MS = 100
READY_TIMEOUT_MS = 15000


def dbm_sim():
    """dbm_sim (drivenbymoss' simulator library), None without it"""
    try:
        import dbm_sim as mod
        return mod
    except Exception as e:
        logging.info(f"DBM touch controllers: no dbm_sim ({e})")
        return None


class TouchControllers(QObject):
    changed = Signal()

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self._available = None
        self.device = None          # dbm_sim.VirtualDevice of the shown controller
        self.pads = None            # its dbm_sim.EasePads
        self.driver = None
        self._ready = False
        self._waited = 0
        self._timer = QTimer(self, interval=READY_POLL_MS)
        self._timer.timeout.connect(self._wait_ready)

    # ---- for QML -----------------------------------------------------------------------------------

    @Property(bool, constant=True)
    def available(self):
        if self._available is None:
            self._available = dbm_sim() is not None and self._driver_class() is not None
        return self._available

    @Property(bool, notify=changed)
    def shown(self):
        """The view shows (its surface and pads ready)"""
        return self._ready

    @Property(bool, notify=changed)
    def opening(self):
        return self.device is not None and not self._ready

    @Property(QObject, notify=changed)
    def surface(self):
        return self.device.surface if self._ready and self.device is not None else None

    @Property(QObject, notify=changed)
    def padComponent(self):
        """The surface's pad slot's component: ease-mpe's pads (before the view is made)"""
        if not self._ready or self.pads is None or self.ui.frontend is None:
            return None
        return self.pads.component(self.ui.frontend.engine)

    # ---- on / off ----------------------------------------------------------------------------------

    @staticmethod
    def _driver_class():
        try:
            from zyngine.ctrldev.zynthian_ctrldev_dbm_push3_touch import zynthian_ctrldev_dbm_push3_touch
            return zynthian_ctrldev_dbm_push3_touch
        except Exception as e:
            logging.info(f"DBM touch controllers: no driver ({e})")
            return None

    @Slot()
    def toggle(self):
        if self.device is not None:
            self.close()
        else:
            self.open()

    def open(self):
        mod = dbm_sim()
        cls = self._driver_class()
        manager = getattr(self.ui.state_manager, "ctrldev_manager", None)
        if mod is None or cls is None or manager is None or self.device is not None:
            return False
        try:
            self.device = mod.VirtualDevice.create(model="push3", layout="touch")
            if self.ui.frontend is not None:
                self.device.surface.install(self.ui.frontend.engine)
            self.driver = manager.load_virtual_driver(cls.virtual_name, cls, device=self.device)
            if self.driver is None:
                raise RuntimeError("its driver didn't load")
        except Exception as e:
            logging.exception(f"DBM touch Push 3: {e}")
            self.ui.show_info(f"Touch Push 3: {e}")
            self._forget()
            return False
        self._waited = 0
        self._timer.start()
        self.changed.emit()
        return True

    def _wait_ready(self):
        """The controller runs (its virtual note source): the pads, then the view"""
        self._waited += READY_POLL_MS
        driver = self.driver
        if driver is None:
            self._timer.stop()
            return
        if driver.running():
            self._timer.stop()
            try:
                from dbm_sim.ease_pads import EasePads
                self.pads = EasePads(self.device.surface, app=driver.bridge.app, mode="auto")
            except Exception as e:
                logging.exception(f"DBM touch Push 3: its pads: {e}")
                self.ui.show_info(f"Touch Push 3: its pads: {e}")
                self.close()
                return
            self._ready = True
            self.changed.emit()
        elif self._waited >= READY_TIMEOUT_MS or getattr(driver, "start_failed", False):
            self._timer.stop()
            self.ui.show_info("Touch Push 3: the controller didn't start")
            self.close()

    def close(self):
        self._timer.stop()
        self._ready = False
        self.changed.emit()             # (the view goes first)
        if self.pads is not None:
            try:
                self.pads.close()       # (before the App: its engine is the note source's producer)
            except Exception as e:
                logging.warning(f"DBM touch Push 3: closing its pads: {e}")
        manager = getattr(self.ui.state_manager, "ctrldev_manager", None)
        cls = self._driver_class()
        if manager is not None and cls is not None and self.driver is not None:
            manager.unload_virtual_driver(cls.virtual_name)
        self._forget()
        self.changed.emit()

    def _forget(self):
        self.pads, self.driver, self.device = None, None, None

    def stop(self):
        if self.device is not None:
            self.close()
