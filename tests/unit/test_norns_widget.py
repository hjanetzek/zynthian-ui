"""zyngui/zynthian_widget_norns: norns' screen from the shared memory (the fake writer of
test_norns_shm), keys K1-K3 and encoders E1-E3 to the engine's OSC (a fake engine records them),
on uniwidgets' headless runtime."""

import struct

import pytest

zw = pytest.importorskip("uniwidgets")
T = pytest.importorskip("uniwidgets.testing")

from zyngine import zynthian_norns_shm as ns            # noqa: E402
from zyngui import zynthian_widget_norns as W          # noqa: E402

try:
    from tests.unit.test_norns_shm import FakeNorns    # noqa: E402
except ImportError:                                     # (run alone, outside the package)
    from test_norns_shm import FakeNorns               # noqa: E402


class FakeEngine:
    def __init__(self):
        self.sent = []

    def send_key(self, n, z):
        self.sent.append(("key", n, z))

    def send_enc(self, n, d):
        self.sent.append(("enc", n, d))


@pytest.fixture
def norns(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path))
    f = FakeNorns(str(tmp_path))
    yield f
    f.close()


def make():
    p = T.processor_from_ports("norns", [])
    eng = FakeEngine()
    p.engine.send_key, p.engine.send_enc = eng.send_key, eng.send_enc
    rt, host = T.instance(W.Norns, p)
    rt.w.shm.t_check = 0
    rt.tick()
    return rt, host, eng


def node(rt, sym):
    return next(n for n in rt.nodes if n.props.get("sym") == sym)


def test_bgrx_to_rgb():
    assert W.bgrx_to_rgb(bytes([1, 2, 3, 0xFF, 4, 5, 6, 0])) == bytes([3, 2, 1, 6, 5, 4])


def test_screen_from_the_shared_memory(norns):
    px = bytearray(ns.SCREEN_PIX_SIZE)
    px[0:4] = bytes([0x10, 0x20, 0x30, 0])
    norns.block(ns.SCREEN, 280, bytes(px))
    rt, host, eng = make()
    assert rt.w.alive
    rgb, w, h, seq = rt.w.screen()
    assert (w, h) == (128, 64) and rgb[:3] == bytes([0x30, 0x20, 0x10]) and len(rgb) == 128 * 64 * 3
    assert rt.w.screen()[3] == seq                      # nothing new: the same picture
    norns.block(ns.SCREEN, 280, bytes(ns.SCREEN_PIX_SIZE))
    assert rt.w.screen()[3] == seq + 1


def test_shown_bumps_the_reader_word(norns):
    rt, host, eng = make()
    with open(norns.path, "rb") as f:
        f.seek(ns.READER_OFF)
        assert struct.unpack("<I", f.read(4))[0] != 0


def test_no_norns_no_picture(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path))
    rt, host, eng = make()
    assert not rt.w.alive and rt.w.screen() is None


def test_keys_press_and_release(norns):
    rt, host, eng = make()
    k2 = node(rt, "k2")
    rt.press(k2.id)
    rt.release()
    host.clock.advance(0.2)
    rt.tick()
    assert eng.sent == [("key", 2, 1), ("key", 2, 0)]


def test_encoders_turn_by_detents_wrapping(norns):
    rt, host, eng = make()
    e3 = node(rt, "e3")
    rt.turn(e3.id, 3)
    rt.turn(e3.id, -5)                                  # through 0: the virtual wraps to 126
    assert eng.sent == [("enc", 3, 3), ("enc", 3, -5)]


def test_restart_lets_go_of_held_keys(norns):
    rt, host, eng = make()
    rt.w.key(1, 1)
    norns.start(0x9999)
    rt.w.shm.t_check = 0
    host.clock.advance(0.2)                             # (tick_hz: the next tick)
    rt.tick()
    assert eng.sent[-1] == ("key", 1, 0)
