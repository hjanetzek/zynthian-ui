"""The websocket feeds a remote surface draws (docs/remote-surface.md): the active chain's special mode
(an engine with has_remote_mode: its screen, its grid host's arc), for a zynthian kit that controls
this zynthian (zynqt/remote.py on its side).

  "chain_screen"   {"chain_id": id, "gen": n, "dlist": base64}: the engine's screen as a display list
                   ("ND" format, zyngui/zynthian_norns_dlist.py decodes and draws it), sent when its
                   generation moves; {"chain_id": null} while the active chain has no special mode
  "arc_state"      {"chain_id": id, "rings": n, "levels": [hex]}: its grid host's arc, each ring's 64
                   LED levels (0-15) as 64 hex digits, sent when they change; {"chain_id": null} without
  "remote_surface" a client in a chain's special mode subscribes to it meanwhile (its value: this
                   zynthian's host name): the ease-mpe overlay fills the window, grid only
                   (EaseView.set_fullscreen); a dropped connection ends it

The first two are read only while a client is subscribed: one GUI thread timer, at the screen's rate
while someone is, else a slow check (the subscriptions come from the websocket thread)."""

import base64
import logging
import socket

from PySide6.QtCore import QObject, QTimer

FAST_MS = 33
SLOW_MS = 500
STREAMS = ("chain_screen", "arc_state")


def remote_processor(chain):
    """The chain's processor with a special mode for remote surfaces (its engine's has_remote_mode)"""
    for slot in getattr(chain, "synth_slots", None) or []:
        for proc in slot:
            if getattr(getattr(proc, "engine", None), "has_remote_mode", False):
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
        self.sent = {s: None for s in STREAMS}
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

    def subscribed(self):
        has = getattr(self.ui, "websocket_has_subscribers", None)
        return [s for s in STREAMS if has is not None and has(s)]

    def active(self):
        """(chain_id, processor with a special mode or None) of the active chain"""
        cm = getattr(self.ui, "chain_manager", None)
        chain = cm.get_active_chain() if cm is not None else None
        if chain is None:
            return None, None
        return chain.chain_id, remote_processor(chain)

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
            eng = getattr(proc, "engine", None) if proc is not None else None
            if "chain_screen" in subs:
                self.send("chain_screen", self.screen(chain_id, eng))
            if "arc_state" in subs:
                host = getattr(eng, "surface_host", None) if eng is not None else None
                self.send("arc_state", arc_payload(chain_id, getattr(host, "arc", None)))
        except Exception as e:
            logging.exception(f"remote feeds: {e}")

    def send(self, stream, value):
        if value is None or value == self.sent[stream]:
            return
        self.sent[stream] = value
        self.ui.websocket_broadcast(stream, value)

    def screen(self, chain_id, eng):
        """The chain_screen message: the display list when its generation moved (None: nothing new)"""
        if eng is None:
            return {"chain_id": None}
        gen = eng.remote_screen_generation()
        if gen is None:
            return None
        last = self.sent["chain_screen"]
        if last and last.get("chain_id") == chain_id and last.get("gen") == gen:
            return None
        got = eng.remote_screen()
        if got is None:
            return None
        return {"chain_id": chain_id, "gen": got[0], "dlist": base64.b64encode(got[1]).decode("ascii")}
