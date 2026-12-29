"""The websocket feeds a remote surface draws (docs/remote-surface.md): the active chain's norns screen
and its arc rings, for a zynthian kit that controls this zynthian (zynqt/remote.py on its side).

  "norns_screen"  {"chain_id": id, "gen": n, "dlist": base64}: norns' screen as its display list ("ND"
                  format, zyngui/zynthian_norns_dlist.py decodes and draws it), sent when its generation
                  moves; {"chain_id": null} while the active chain runs no norns
  "arc_state"     {"chain_id": id, "rings": n, "levels": [hex]}: each ring's 64 LED levels (0-15) as 64
                  hex digits, sent when they change; {"chain_id": null} without an arc

  "remote_surface" a client that controls this zynthian subscribes to it while it does (its value: this
                  zynthian's host name): the ease-mpe overlay fills the window meanwhile
                  (EaseView.set_fullscreen); a dropped connection ends it

The first two are read only while a client is subscribed: one GUI thread timer, at the screen's rate while someone
is, else a slow check (the subscriptions come from the websocket thread)."""

import base64
import logging
import socket

from PySide6.QtCore import QObject, QTimer

from zyngine import zynthian_norns_shm as nshm

FAST_MS = 33            # (norns draws at 15-30 fps)
SLOW_MS = 500
STREAMS = ("norns_screen", "arc_state")


def norns_processor(chain):
    """The chain's norns processor, or None"""
    for slot in getattr(chain, "synth_slots", None) or []:
        for proc in slot:
            if getattr(getattr(proc, "engine", None), "nickname", "") == "NR":
                return proc
    return None


def arc_payload(chain_id, arc):
    """The arc_state message of an ease-mpe Arc (levels: bytes, ring by ring, 64 a ring)"""
    if arc is None or not arc.rings:
        return {"chain_id": None}
    n = min(4, arc.rings)
    level = bytes(arc.level)
    return {"chain_id": chain_id, "rings": n,
            "levels": ["".join("%x" % (v & 15) for v in level[r * 64:(r + 1) * 64]) for r in range(n)]}


class RemoteFeeds(QObject):
    """Registers the streams with the UI's websocket feedback (ZynUI) and sends them while subscribed"""

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.shm = None             # this feed's own reader of the active norns' shared memory
        self.sent = {s: None for s in STREAMS}
        self.shown_t = 0
        streams = getattr(ui, "websocket_feedback_streams", None)
        if streams is not None:
            for s in STREAMS:
                streams[s] = (lambda s=s: self.sent[s])
            streams["remote_surface"] = socket.gethostname
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(SLOW_MS)

    def stop(self):
        self.timer.stop()
        if self.shm is not None:
            self.shm.close()
            self.shm = None

    def subscribed(self):
        has = getattr(self.ui, "websocket_has_subscribers", None)
        return [s for s in STREAMS if has is not None and has(s)]

    def active(self):
        """(chain_id, norns processor or None) of the active chain"""
        cm = getattr(self.ui, "chain_manager", None)
        chain = cm.get_active_chain() if cm is not None else None
        if chain is None:
            return None, None
        return chain.chain_id, norns_processor(chain)

    def tick(self):
        has = getattr(self.ui, "websocket_has_subscribers", None)
        ease = getattr(self.ui, "ease_view", None)
        if ease is not None and has is not None:
            ease.set_fullscreen(has("remote_surface"))
        subs = self.subscribed()
        want = FAST_MS if subs else SLOW_MS
        if self.timer.interval() != want:
            self.timer.setInterval(want)
        if not subs:
            if any(v is not None for v in self.sent.values()):
                self.sent = {s: None for s in STREAMS}       # (a new subscriber gets everything again)
            return
        try:
            chain_id, proc = self.active()
            if "norns_screen" in subs:
                self.send("norns_screen", self.screen(chain_id, proc))
            if "arc_state" in subs:
                host = getattr(getattr(proc, "engine", None), "surface_host", None) if proc else None
                self.send("arc_state", arc_payload(chain_id, getattr(host, "arc", None)))
        except Exception as e:
            logging.exception(f"remote feeds: {e}")

    def send(self, stream, value):
        if value is None or value == self.sent[stream]:
            return
        self.sent[stream] = value
        self.ui.websocket_broadcast(stream, value)

    def screen(self, chain_id, proc):
        """The norns_screen message: the display list when its generation moved, else the last one
        (None: nothing new)"""
        n = getattr(getattr(proc, "engine", None), "instance", None) if proc else None
        if n is None:
            return {"chain_id": None}
        if self.shm is None or self.shm.instance != n:
            if self.shm is not None:
                self.shm.close()
            self.shm = nshm.NornsShm(instance=n)
        self.shm.attach()
        self.shm.show()             # (norns publishes its screen at its rate only while a reader shows it)
        last = self.sent["norns_screen"]
        gen = self.shm.dlist_generation()
        if gen is None:
            return None
        if last and last.get("chain_id") == chain_id and last.get("gen") == gen:
            return None
        got = self.shm.read_dlist()
        if got is None:
            return None
        return {"chain_id": chain_id, "gen": got[0], "dlist": base64.b64encode(bytes(got[1])).decode("ascii")}
