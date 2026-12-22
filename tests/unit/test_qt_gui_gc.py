"""Python's garbage collector only in the GUI thread (zynqt/gui_gc.py): run by another thread, it
deleted Qt objects left in reference cycles there while the GUI thread used them (segfaults)."""

import gc
import threading
import weakref

import pytest

QtCore = pytest.importorskip("PySide6.QtCore")

from tests.unit.test_qt_gui_thread import app, wait_for  # noqa: E402,F401
from zynqt import gui_gc  # noqa: E402


class Cyclic(QtCore.QObject):
    """A QObject only the collector frees: a QTimer child running, a reference to itself"""

    def __init__(self):
        super().__init__()
        self.me = self
        self.timer = QtCore.QTimer(self, interval=1000)
        self.timer.timeout.connect(lambda: None)
        self.timer.start()


@pytest.fixture
def collections():
    """The threads the collector ran in"""
    threads = []

    def cb(phase, info):
        if phase == "start":
            threads.append(threading.current_thread())
    gc.callbacks.append(cb)
    yield threads
    gc.callbacks.remove(cb)


@pytest.fixture
def gui_gc_running(app):
    timer = gui_gc.start(interval=10)
    yield timer
    timer.stop()


def test_collect_due_follows_the_thresholds(app):
    gc.collect()
    obj = Cyclic()
    ref = weakref.ref(obj)
    del obj
    assert gui_gc.collect_due(threshold=(10 ** 9, 10, 10)) == 0   # not due: nothing collected
    assert ref() is not None
    gui_gc.collect_due(threshold=(0, 10, 10))
    assert ref() is None


def test_garbage_of_other_threads_is_collected_in_the_gui_thread(app, gui_gc_running, collections):
    assert not gc.isenabled()
    refs = []

    class Node:
        pass

    def worker():
        # Cyclic garbage and enough allocations for many automatic collections in this thread
        for _ in range(100000):
            node = Node()
            node.me = node
            if len(refs) < 20:
                refs.append(weakref.ref(node))
    gui = threading.current_thread()
    t = threading.Thread(target=worker, name="worker")
    t.start()
    t.join()
    assert wait_for(app, lambda: all(r() is None for r in refs))
    assert collections and set(collections) == {gui}
