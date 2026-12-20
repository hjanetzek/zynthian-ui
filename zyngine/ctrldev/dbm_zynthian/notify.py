"""Notifications of a controller driver's host pages on zynthian's screen (docs/qt-grid-layout.md
"DrivenByMoss host pages: notifications").

- **The mapping** (``mapping_notice``): what the strips / encoders control now, after every
  change (the active set, the host page, the section, the chain, the surface): "Strips: Helm ·
  Osc 1 / Osc 2".
- **A touched or turned control's value** (``value_notice``): "Helm · Cutoff: 1.20 kHz", while
  turning "Helm · Cutoff: 1.20 kHz → 3.40 kHz" (the value at the touch or the turns' start → now),
  in zynthian's value text (gd.cell_value_text: a selector's label, a number as the screen shows
  it); kept while the strip is held, gone shortly after its release.

Both go out as SS_GUI_SHOW_MESSAGE with how long they show (``ms``): Qt's info box, Tk's title.
``Notices`` coalesces them: the latest only, at most one every MIN_INTERVAL (sent from the
driver's passes). MAPPING_NOTICES / VALUE_NOTICES switch them (no option yet)."""

import logging
import time

MAPPING_NOTICES = True
VALUE_NOTICES = True

MAPPING_MS = 2000       # a mapping change
VALUE_MS = 1500         # a turn without a touch (the Mk2's encoders)
HELD_MS = 600000        # while a strip is held (replaced at the release)
RELEASE_MS = 800        # after the release
MIN_INTERVAL = 0.08     # s between two messages (Tk's title takes one every 33 ms)
TURN_BURST = 1.5        # s: turns without a touch closer than this share their start value
ARROW = "→"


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


def value_notice(processor, name, start, now, held):
    """The (text, ms) of a control's value, None when off: its value text, "start → now" once it
    changed; held: while its strip is touched"""
    if not VALUE_NOTICES:
        return None
    value = now if start is None or start == now else f"{start} {ARROW} {now}"
    label = f"{processor} · {name}" if processor else name
    return f"{label}: {value}", HELD_MS if held else VALUE_MS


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
