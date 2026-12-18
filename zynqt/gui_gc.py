"""Python's cyclic garbage collector in the GUI thread only.

The collector runs in whichever thread happens to allocate past its threshold: zynsigman's queue
thread, the CUIA thread, an engine's or a controller driver's thread. QObjects the UI created and
dropped in reference cycles (models, a QTimer child, a GuiCaller: many hold a lambda or a bound
method of themselves) are then deleted in that thread. Their timers can't be unregistered from
there ("QObject::~QObject: Timers cannot be stopped from another thread"): the GUI thread's event
dispatcher later sends a timer event to the deleted object, a segfault (QTimerInfoList::
activateTimers). Rare: the test suite crashed now and then, the UI can too.

start() turns the automatic collection off and collects from a timer in the GUI thread instead,
by the same thresholds (gc.get_threshold()). collect_due() is that step, for code without an
event loop (the test suite runs it after each test).
"""

import gc
import time

# A full collection walks every object (tens of ms on a Pi): at most this often. CPython's own
# collector also skips most of the full ones its threshold asks for (only when the objects that
# survived since the last one are a quarter of the oldest generation)
FULL_INTERVAL = 10.0

_timer = None
_last_full = 0.0


def collect_due(threshold=None):
    """Collect the generations whose counts are past their thresholds (as the automatic
    collection would have), in the calling thread. Returns the number of objects freed"""
    global _last_full
    t0, t1, t2 = threshold or gc.get_threshold()
    c0, c1, c2 = gc.get_count()
    if c0 <= t0:
        return 0
    if c1 + 1 <= t1:
        return gc.collect(0)
    now = time.monotonic()
    if c2 + 1 <= t2 or now - _last_full < FULL_INTERVAL:
        return gc.collect(1)
    _last_full = now
    return gc.collect(2)


def start(parent=None, interval=200):
    """Collect in the GUI thread from now on: call it there, with a QCoreApplication running"""
    global _timer
    from PySide6.QtCore import QTimer
    if _timer is None:
        threshold = gc.get_threshold()
        _timer = QTimer(parent, interval=interval)
        _timer.timeout.connect(lambda: collect_due(threshold))
    gc.disable()
    _timer.start()
    return _timer
