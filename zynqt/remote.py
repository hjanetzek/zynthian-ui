"""Remote mode (docs/remote-surface.md): this zynthian's kit controls another zynthian over its UI
websocket, and shows what that one shows: its screen state; in the active chain's special mode (S2: an
engine with a remote mode, e.g. norns) the engine's screen and the arc's rings (2 x 2, beside the encoders).

- The other zynthian: ZYNTHIAN_REMOTE_HOST (host[:port], the port 8370 by default), e.g. the Duet
  on the box link (it binds its websocket there: ZYNTHIAN_UI_WS_BIND).
- REMOTE_TOGGLE (a custom switch's action: S1 on the V4 kit) turns remote mode on and off; it is never
  forwarded, so remote mode can always be left.
- In remote mode the encoders (ZYNPOT i,d) and switches (ZYNSWITCH i,S|B|L; the custom switches as
  their configured CUIAs) go to the other zynthian (ZynUI.remote_switch / _take_zynpots).
- The link subscribes to  "screen_state", "chain_screen" and "arc_state" (zynqt/remote_feeds.py there); in a chain's special
  mode also "remote_surface" (the other one's grid fills its window meanwhile). A lost connection ends
  remote mode (the kit is local again).

RemoteLink runs the websocket in a thread of its own; what arrives goes to the GUI thread by queued
signals. ChainScreenItem and ArcRingItem are QML items that paint it."""

import base64
import json
import logging
import os
import threading

from PySide6.QtCore import QObject, QPointF, QRectF, QTimer, Property, Qt, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPolygonF
from PySide6.QtQuick import QQuickPaintedItem

from zyngui import zynthian_norns_dlist as ndl

ENV = "ZYNTHIAN_REMOTE_HOST"
DEFAULT_PORT = 8370
STREAMS = ("screen_state", "chain_screen", "arc_state")
# a chain mode's pages (S3 + select cycles them): its screen maximized, the arc's rings large
PAGES = ("screen", "arc")
# the faces display lists name ("ND" format: norns' fonts, where the norns package puts them)
DLIST_FONTS = "/usr/share/norns/resources"
TOGGLE = "remote_toggle"
CHAIN_MODE = "chain_mode"           # the active chain's special mode (here, or in remote mode there)
SHIFT = "mode_shift"                # its modifier held (S3): with select it cycles the pages
LOCAL_CUIAS = (TOGGLE, CHAIN_MODE, SHIFT)   # never forwarded: remote mode can always be left


def remote_url(value=None):
    """The other zynthian's websocket URL from ZYNTHIAN_REMOTE_HOST ("host" or "host:port"), None unset"""
    value = (os.environ.get(ENV, "") if value is None else value).strip()
    if not value:
        return None
    if value.startswith("ws://") or value.startswith("wss://"):
        return value
    host, _, port = value.partition(":")
    return f"ws://{host}:{int(port) if port.isdigit() else DEFAULT_PORT}"


def merge_state(old, new):
    """The screen_state after a message: a full one (with "screen") replaces it, a partial one is merged"""
    if "screen" in new or not isinstance(old, dict):
        return dict(new)
    out = dict(old)
    for k, v in new.items():
        out[k] = merge_state(out.get(k), v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def arc_levels(msg):
    """[[64 levels] per ring] of an arc_state message"""
    out = []
    for hexs in (msg or {}).get("levels") or []:
        try:
            out.append([int(c, 16) for c in hexs[:64]])
        except ValueError:
            out.append([0] * 64)
    return out


def arc_message(chain_id, arc):
    """An ease-mpe Arc as the arc_state message (levels: bytes, ring by ring, 64 a ring)"""
    if arc is None or not arc.rings:
        return {"chain_id": None}
    n = min(4, arc.rings)
    level = bytes(arc.level)
    return {"chain_id": chain_id, "rings": n,
            "levels": ["".join("%x" % (v & 15) for v in level[r * 64:(r + 1) * 64]) for r in range(n)]}


def list_lines(state):
    """The screen state's list as (lines, selected): the first view with items (screen_state's format)"""
    def find(d):
        if not isinstance(d, dict):
            return None
        if isinstance(d.get("items"), list):
            return d
        for v in d.values():
            got = find(v)
            if got is not None:
                return got
        return None
    view = find({k: v for k, v in (state or {}).items() if k not in ("screen", "title")})
    if view is None:
        return [], -1
    sel = view.get("selected", -1)
    return [str(i) for i in view["items"]], sel if isinstance(sel, int) else -1


class RemoteLink(QObject):
    """The websocket to the other zynthian (a thread), and what it sent (properties for QML)"""
    changed = Signal()
    screenChanged = Signal()
    arcChanged = Signal()
    _received = Signal(str)
    _ended = Signal(str)

    def __init__(self, ui=None, parent=None, url=None):
        super().__init__(parent)
        self.ui = ui
        self.url = url if url is not None else remote_url()
        self._on = False
        self._connected = False
        self._peer = ""
        self.state = {}
        self.dlist = None           # the chain mode's screen, its decoded display list; None: none
        self.dlist_gen = None
        self.levels = []
        self.mode_chain = None      # the active chain there with a special mode, None: none
        self._chain_mode = False    # in its special mode (its encoders, keys and pages here)
        # a local chain's special mode (not in remote mode): its screen and arc read here
        self._local = False
        self._local_timer = QTimer(self, interval=33)
        self._local_timer.timeout.connect(self._local_tick)
        self._page = 0
        self.shift = False          # the modifier switch held (written by the CUIA thread)
        self._ws = None
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._received.connect(self._on_message, Qt.QueuedConnection)
        self._ended.connect(self._on_ended, Qt.QueuedConnection)
        if os.path.isdir(DLIST_FONTS):
            ndl.register_fonts(DLIST_FONTS)

    # ---- for QML -----------------------------------------------------------------------------------

    @Property(bool, notify=changed)
    def available(self):
        return bool(self.url)

    @Property(bool, notify=changed)
    def on(self):
        return self._on

    @Property(bool, notify=changed)
    def connected(self):
        return self._connected

    @Property(str, notify=changed)
    def peer(self):
        return self._peer or (self.url or "")

    @Property(str, notify=screenChanged)
    def title(self):
        return str(self.state.get("title", "") or "")

    @Property(str, notify=screenChanged)
    def screen(self):
        return str(self.state.get("screen", "") or "")

    @Property(bool, notify=screenChanged)
    def screenShown(self):
        return self.dlist is not None

    @Property("QVariantList", notify=screenChanged)
    def lines(self):
        return list_lines(self.state)[0]

    @Property(int, notify=screenChanged)
    def selected(self):
        return list_lines(self.state)[1]

    @Property(int, notify=arcChanged)
    def rings(self):
        return len(self.levels)

    @Property(bool, notify=changed)
    def chainMode(self):
        return self._chain_mode or self._local

    @Property(bool, notify=changed)
    def local(self):
        """The chain mode is a local chain's"""
        return self._local

    @Property(str, notify=changed)
    def page(self):
        return PAGES[self._page]

    @property
    def chain_mode(self):
        return self._chain_mode or self._local

    def set_chain_mode(self, on):
        """The active chain's special mode on (only with such a chain active) or off. In remote mode the
        other zynthian's (subscribed to "remote_surface" meanwhile: it shows its grid fullscreen), else
        this one's (set_local_mode). True: on"""
        if not self._on:
            return self.set_local_mode(on)
        on = bool(on) and self.mode_chain is not None
        if on == self._chain_mode:
            return on
        self._chain_mode = on
        self._page = 0
        self.send_text(("/subscribe " if on else "/unsubscribe ") + "remote_surface")
        self.changed.emit()
        return on

    # ---- a local chain's special mode ----------------------------------------------------------------

    def _local_engine(self):
        feeds = getattr(self.ui, "remote_feeds", None) if self.ui is not None else None
        if feeds is None:
            return None, None
        chain_id, proc = feeds.active()
        return chain_id, (getattr(proc, "engine", None) if proc is not None else None)

    def set_local_mode(self, on):
        """This zynthian's active chain's special mode (its engine has a remote mode): its screen and its
        grid host's arc read here, shown and played as in remote mode. True: on"""
        on = bool(on) and not self._on and self._local_engine()[1] is not None
        if on == self._local:
            return on
        self._local = on
        self._page, self.shift = 0, False
        self.dlist, self.dlist_gen, self.levels = None, None, []
        if on:
            self._local_tick()
            self._local_timer.start()
        else:
            self._local_timer.stop()
        self.screenChanged.emit()
        self.arcChanged.emit()
        self.changed.emit()
        return on

    def _local_tick(self):
        chain_id, eng = self._local_engine()
        if eng is None:
            self.set_local_mode(False)          # (the active chain has no special mode any more)
            return
        self.mode_chain = chain_id
        try:
            gen = eng.remote_screen_generation()
            if gen is not None and (gen != self.dlist_gen or self.dlist is None):
                got = eng.remote_screen()
                if got is not None:
                    self.dlist, self.dlist_gen = ndl.decode(got[1]), got[0]
                    self.screenChanged.emit()
            host = getattr(eng, "surface_host", None)
            arc = getattr(host, "arc", None)
            levels = arc_levels(arc_message(chain_id, arc))
            if levels != self.levels:
                self.levels = levels
                self.arcChanged.emit()
        except (ValueError, ndl.NdListError) as e:
            logging.debug(f"Chain mode: the chain's screen: {e}")

    def cycle_page(self, step):
        self._page = (self._page + (1 if step > 0 else -1)) % len(PAGES)
        self.changed.emit()

    def send_text(self, text):
        with self._lock:
            if self._ws is not None:
                try:
                    self._ws.send(text)
                except Exception as e:
                    logging.warning(f"Remote mode: sending {text}: {e}")

    # ---- on / off ----------------------------------------------------------------------------------

    def set_on(self, on):
        on = bool(on) and bool(self.url)
        if on == self._on:
            return
        if on:
            self.set_local_mode(False)
        self._on = on
        if on:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, name="remote surface", daemon=True)
            self._thread.start()
        else:
            self._close()
            self._connected = False
            self._chain_mode, self._page, self.shift = False, 0, False
            self.state, self.dlist, self.dlist_gen, self.levels = {}, None, None, []
            self.mode_chain = None
            self.screenChanged.emit()
            self.arcChanged.emit()
        self.changed.emit()

    def toggle(self):
        if not self.url:
            logging.warning(f"Remote mode: no other zynthian ({ENV} unset)")
            return False
        self.set_on(not self._on)
        return True

    def stop(self):
        self._close()

    def _close(self):
        self._stop.set()
        with self._lock:
            ws, self._ws = self._ws, None
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    # ---- sending -----------------------------------------------------------------------------------

    def send_cuia(self, cuia, args=()):
        """A CUIA to the other zynthian (any thread); False if not connected"""
        with self._lock:
            ws = self._ws
            if ws is None:
                return False
            try:
                ws.send(json.dumps({"cuia": str(cuia).upper(), "args": list(args)}))
                return True
            except Exception as e:
                logging.warning(f"Remote mode: sending {cuia} {list(args)}: {e}")
                return False

    # ---- the thread --------------------------------------------------------------------------------

    def _run(self):
        import websocket
        reason = ""
        try:
            ws = websocket.create_connection(self.url, timeout=3)
            ws.settimeout(None)
            with self._lock:
                if self._stop.is_set():
                    ws.close()
                    return
                self._ws = ws
                ws.send("/subscribe " + " ".join(STREAMS))
            self._received.emit(json.dumps({"_connected": True}))
            while not self._stop.is_set():
                msg = ws.recv()
                if not msg:
                    reason = "the other zynthian closed the connection"
                    break
                self._received.emit(msg)
        except Exception as e:
            reason = str(e) or type(e).__name__
        finally:
            with self._lock:
                self._ws = None
        if not self._stop.is_set():
            self._ended.emit(reason or "connection lost")

    @Slot(str)
    def _on_ended(self, reason):
        if not self._on:
            return
        logging.warning(f"Remote mode ended ({self.url}): {reason}")
        self.set_on(False)
        if self.ui is not None and hasattr(self.ui, "show_info"):
            self.ui.show_info(f"Remote mode ended: {reason}")

    @Slot(str)
    def _on_message(self, text):
        if not self._on:
            return
        try:
            msg = json.loads(text)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        if msg.get("_connected"):
            self._connected = True
            self.changed.emit()
        if "remote_surface" in msg:
            self._peer = str(msg["remote_surface"] or "")
            self.changed.emit()
        if "screen_state" in msg and isinstance(msg["screen_state"], dict):
            self.state = merge_state(self.state, msg["screen_state"])
            self.screenChanged.emit()
        if "chain_screen" in msg:
            self.take_screen(msg["chain_screen"] or {})
        if "arc_state" in msg:
            self.levels = arc_levels(msg["arc_state"])
            self.arcChanged.emit()

    def take_screen(self, m):
        self.mode_chain = m.get("chain_id")
        if self.mode_chain is None and self._chain_mode:
            self.set_chain_mode(False)          # (the active chain there has no special mode any more)
        if m.get("chain_id") is None or not m.get("dlist"):
            if self.dlist is not None:
                self.dlist, self.dlist_gen = None, None
                self.screenChanged.emit()
            return
        if m.get("gen") == self.dlist_gen and self.dlist is not None:
            return
        try:
            self.dlist = ndl.decode(base64.b64decode(m["dlist"]))
            self.dlist_gen = m.get("gen")
        except (ValueError, ndl.NdListError) as e:
            logging.debug(f"Remote mode: the chain's screen: {e}")
            return
        self.screenChanged.emit()


class QtG:
    """The drawing calls zynthian_norns_dlist.render makes (uniwidgets' Graphics subset) on a QPainter"""

    supports_aa = True              # (norns' screen.aa(0): no antialiasing on text and paths)
    supports_argb = True            # (IMAGEs with their alpha)
    supports_fit_width = True       # (text in another font, stretched to norns' measured width)
    supports_angle = True           # (rotated text: screen.rotate)

    def __init__(self, p):
        self.p = p
        self.items = []             # (render counts what it drew by this list's length: one entry a call)

    @staticmethod
    def colour(c):
        return QColor(c) if isinstance(c, str) else QColor(0, 0, 0)

    def clip(self, x=None, y=None, w=None, h=None):
        if x is None:
            self.p.setClipping(False)
        else:
            self.p.setClipRect(QRectF(x, y, w, h))

    def rect(self, x, y, w, h, role=None, color=None, **_):
        self.items.append(None)
        self.p.fillRect(QRectF(x, y, w, h), self.colour(color) if color else QColor(0, 0, 0))

    @staticmethod
    def _poly(points):
        pts = [float(v) for v in points]
        return QPolygonF([QPointF(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, 2)])

    def _aa(self, on):
        self.p.setRenderHint(QPainter.Antialiasing, on)

    def polygon(self, points, color=None, outline=None, aa=True, **_):
        self.items.append(None)
        self._aa(aa)
        self.p.setPen(Qt.NoPen)
        self.p.setBrush(QBrush(self.colour(color)))
        self.p.drawPolygon(self._poly(points))

    CAPS = {"butt": Qt.FlatCap, "round": Qt.RoundCap, "projecting": Qt.SquareCap}

    def polyline(self, points, color=None, width=1, aa=True, cap="butt", **_):
        self.items.append(None)
        self._aa(aa)
        # (joins as cairo's: a miter past the limit a bevel, Qt's SvgMiterJoin)
        self.p.setPen(QPen(self.colour(color), float(width), Qt.SolidLine, self.CAPS.get(cap, Qt.FlatCap),
                           Qt.SvgMiterJoin))
        self.p.setBrush(Qt.NoBrush)
        self.p.drawPolyline(self._poly(points))

    def text(self, x, y, s, color=None, anchor="baseline", px=None, family=None, aa=True, fit_width=None, angle=0.0,
             **_):
        self.items.append(None)
        f = QFont(family) if family else QFont()
        f.setPixelSize(max(1, int(round(px or 8))))
        f.setHintingPreference(QFont.PreferFullHinting)
        if not aa:
            f.setStyleStrategy(QFont.NoAntialias)
        self.p.setFont(f)
        self.p.setPen(self.colour(color))
        if angle:
            self.p.save()
            self.p.translate(x, y)
            self.p.rotate(angle)
            self.p.drawText(QPointF(0, 0), str(s))
            self.p.restore()
            return
        if fit_width:
            # (another font than norns drew it with: stretched to the width norns measured, so layouts that
            # place by pixel still fit)
            natural = QFontMetricsF(f).horizontalAdvance(str(s))
            if natural > 0:
                self.p.save()
                self.p.translate(x, y)
                self.p.scale(fit_width / natural, 1.0)
                self.p.drawText(QPointF(0, 0), str(s))
                self.p.restore()
                return
        self.p.drawText(QPointF(x, y), str(s))

    def image_argb(self, x, y, w, h, data, pw, ph):
        """cairo's ARGB32 (premultiplied, little endian), nearest neighbour, over what is there"""
        self.items.append(None)
        img = QImage(bytes(data), int(pw), int(ph), int(pw) * 4, QImage.Format_ARGB32_Premultiplied)
        self.p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        self.p.drawImage(QRectF(x, y, w, h), img)

    def image_rgb(self, x, y, w, h, data, pw, ph):
        """(nearest neighbour: norns' pixels as blocks, not smoothed; a screen that comes as a bitmap too)"""
        self.items.append(None)
        img = QImage(bytes(data), int(pw), int(ph), int(pw) * 3, QImage.Format_RGB888)
        self.p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        self.p.drawImage(QRectF(x, y, w, h), img)


class ChainScreenItem(QQuickPaintedItem):
    """The remote chain's screen, a display list (QML: ChainScreenItem { link: zyn.remote })"""
    linkChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._link = None
        self.setAntialiasing(True)

    def getLink(self):
        return self._link

    def setLink(self, link):
        if link is self._link:
            return
        self._link = link
        if link is not None:
            link.screenChanged.connect(self.update)
        self.linkChanged.emit()
        self.update()

    link = Property(QObject, getLink, setLink, notify=linkChanged)

    def getTextFamily(self):
        return getattr(self, "_text_family", "")

    def setTextFamily(self, family):
        if family != self.getTextFamily():
            self._text_family = family
            self.linkChanged.emit()
            self.update()

    # the theme's family for text norns drew with a bitmap font (its TEXT_INFO); "": norns' own pixels
    textFamily = Property(str, getTextFamily, setTextFamily, notify=linkChanged)

    def paint(self, p):
        w, h = self.width(), self.height()
        p.fillRect(QRectF(0, 0, w, h), QColor(0, 0, 0))
        dl = self._link.dlist if self._link is not None else None
        if dl is None:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        # (a whole-number scale: norns' pixels n x n display pixels, its pixel fonts on the grid)
        ndl.render(dl, QtG(p), w, h, fit="integer", text_font=self.getTextFamily() or None)


class ArcRingItem(QQuickPaintedItem):
    """One remote arc ring: its 64 LEDs around a circle (QML: ArcRingItem { link: zyn.remote; ring: 0 })"""
    changedProps = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._link = None
        self._ring = 0
        self.setAntialiasing(True)

    def getLink(self):
        return self._link

    def setLink(self, link):
        if link is self._link:
            return
        self._link = link
        if link is not None:
            link.arcChanged.connect(self.update)
        self.changedProps.emit()
        self.update()

    def getRing(self):
        return self._ring

    def setRing(self, r):
        if int(r) != self._ring:
            self._ring = int(r)
            self.changedProps.emit()
            self.update()

    link = Property(QObject, getLink, setLink, notify=changedProps)
    ring = Property(int, getRing, setRing, notify=changedProps)

    def paint(self, p):
        levels = self._link.levels if self._link is not None else []
        lv = levels[self._ring] if self._ring < len(levels) else None
        w, h = self.width(), self.height()
        size = min(w, h)
        if size <= 4:
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        thick = max(2.0, size * 0.12)
        r = QRectF((w - size) / 2 + thick / 2, (h - size) / 2 + thick / 2, size - thick, size - thick)
        span = 360.0 / 64
        for i in range(64):
            v = lv[i] if lv else 0
            c = QColor(255, 170, 40) if lv else QColor(60, 60, 60)
            c.setAlphaF(0.12 + 0.88 * v / 15 if lv else 0.4)
            p.setPen(QPen(c, thick, Qt.SolidLine, Qt.FlatCap))
            # LED 0 at the top, clockwise (Qt's angles: from 3 o'clock, counter-clockwise, 1/16 degrees)
            start = 90 - i * span - span * 0.85
            p.drawArc(r, int(start * 16), int(span * 0.85 * 16))


def register_qml():
    from PySide6.QtQml import qmlRegisterType
    qmlRegisterType(ChainScreenItem, "ZynRemote", 1, 0, "ChainScreenItem")
    qmlRegisterType(ArcRingItem, "ZynRemote", 1, 0, "ArcRingItem")
