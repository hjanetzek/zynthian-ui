"""Notifications of a controller driver's host pages on zynthian's screen (docs/qt-grid-layout.md
"DrivenByMoss host pages: notifications").

- **The mapping** (``mapping_notice``): what the strips / encoders control now, after every
  change (the active set, the host page, the section, the chain, the surface): "Strips: Helm ·
  Osc 1 / Osc 2".

It goes out as SS_GUI_SHOW_MESSAGE with how long they show (``ms``): Qt's info box, Tk's title.
``Notices`` coalesces them: the latest only, at most one every MIN_INTERVAL (sent from the
driver's passes). MAPPING_NOTICES switches them (no option yet)."""

import logging
import time

MAPPING_NOTICES = True

MAPPING_MS = 2000       # a mapping change
MIN_INTERVAL = 0.08     # s between two messages (Tk's title takes one every 33 ms)


def send_message(text, ms):
    """The message on zynthian's screen (queued: any thread)"""
    try:
        from zyngine.zynthian_signal_manager import zynsigman
        zynsigman.send_queued(zynsigman.S_GUI, zynsigman.SS_GUI_SHOW_MESSAGE, message=text, ms=ms)
    except Exception as e:
        logging.debug(f"Can't show '{text}' => {e}")


def surface_label(surface):
    """What a surface's strips / encoders are called in a mapping notice (a placement Surface):
    without pads the strips (the JAM's host page strips), a surface narrower than 8 pads its
    encoders (the Mk2's parameters), else "Surface" (the JAM's full surface: its strips control
    the active set)"""
    if surface.pads_x <= 0 or surface.pads_y <= 0:
        return "Strips"
    return "Encoders" if surface.pads_x < 8 else "Surface"


def mapping_notice(surface, processor, set_name):
    """The (text, ms) of a mapping change, None when off: the surface's controls ("Strips",
    "Encoders"), the processor (section) and the active set's name"""
    if not MAPPING_NOTICES:
        return None
    what = processor if not set_name or set_name == processor else f"{processor} · {set_name}"
    return f"{surface}: {what}", MAPPING_MS


class Notices:
    """The latest notice only, sent at most every MIN_INTERVAL (``flush`` from the passes)"""

    def __init__(self, send=send_message, clock=time.monotonic):
        self.send = send
        self.clock = clock
        self.pending = None
        self.last = None
        self.last_time = None

    def post(self, notice):
        """A (text, ms) notice (None: nothing), replacing one not sent yet"""
        if notice is not None:
            self.pending = notice

    def flush(self, force=False):
        """Send the pending notice unless the last one went out less than MIN_INTERVAL ago (then
        the next flush does); force: now (no pass follows)"""
        if self.pending is None:
            return
        now = self.clock()
        if not force and self.last_time is not None and now - self.last_time < MIN_INTERVAL:
            return
        notice, self.pending = self.pending, None
        self.last, self.last_time = notice, now
        self.send(*notice)
