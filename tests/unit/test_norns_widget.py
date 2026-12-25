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

    def send_control(self, kind, n, value):
        self.sent.append(("ctl", kind, n, value))


@pytest.fixture
def norns(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path))
    f = FakeNorns(str(tmp_path))
    yield f
    f.close()


def make():
    p = T.processor_from_ports("norns", [])
    eng = FakeEngine()
    p.engine.send_key, p.engine.send_enc, p.engine.send_control = eng.send_key, eng.send_enc, eng.send_control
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


def show_view(rt, host, view):
    rt.w.view = view
    host.clock.advance(0.2)
    rt.tick()


def test_grid_tab_plugs_a_grid_and_its_size(norns):
    rt, host, eng = make()
    show_view(rt, host, 1)
    assert ("ctl", W.SN_GRID_PLUG, 2, 2) in eng.sent and eng.sent[-1] == ("ctl", W.SN_GRID_PLUG, 1, 1)
    n = len(eng.sent)
    host.clock.advance(0.5)
    rt.tick()
    assert len(eng.sent) == n                           # (said again only every second)
    host.clock.advance(0.6)
    rt.tick()
    assert eng.sent[-1] == ("ctl", W.SN_GRID_PLUG, 1, 1)
    rt.w.grid_size = 2
    assert eng.sent[-1] == ("ctl", W.SN_GRID_PLUG, 2, 3)  # 256
    show_view(rt, host, 2)                              # ARC: the grid goes, the arc comes
    assert ("ctl", W.SN_GRID_PLUG, 1, 0) in eng.sent and eng.sent[-1] == ("ctl", W.SN_ARC_PLUG, 1, 1)


def test_grid_keys_by_touch(norns):
    lv = bytearray(256)
    norns.block(ns.GRID, 16, struct.pack("<3iI", 16, 8, 15, 0) + bytes(lv))
    rt, host, eng = make()
    show_view(rt, host, 1)
    rt.w.grid_wh = (320, 160)                           # 16 x 8 keys of 20 px
    eng.sent.clear()
    rt.w.grid_touched("down", 45, 25, 0)                # key (2, 1)
    rt.w.grid_touched("down", 5, 5, 1)                  # a second finger: (0, 0)
    rt.w.grid_touched("move", 65, 25, 0)                # the first onto (3, 1)
    rt.w.grid_touched("up", 0, 0, 0)
    rt.w.grid_touched("up", 0, 0, 1)
    k = W.SN_GRID_KEY
    assert eng.sent == [("ctl", k, 18, 1), ("ctl", k, 0, 1), ("ctl", k, 18, 0), ("ctl", k, 19, 1),
                        ("ctl", k, 19, 0), ("ctl", k, 0, 0)]


def test_arc_rings_turn_and_push(norns):
    rt, host, eng = make()
    show_view(rt, host, 2)
    eng.sent.clear()
    a2 = node(rt, "a2")
    rt.turn(a2.id, 2)
    rt.turn(a2.id, -1)
    rt.w.arc_push(0, 1)
    rt.w.arc_push(0, 0)
    assert eng.sent == [("ctl", W.SN_ARC_ENC, 2, 2 * W.ARC_TICKS), ("ctl", W.SN_ARC_ENC, 2, -W.ARC_TICKS),
                        ("ctl", W.SN_ARC_KEY, 0, 1), ("ctl", W.SN_ARC_KEY, 0, 0)]


def test_views_draw(norns):
    lv = bytearray(256)
    lv[0] = 15
    norns.block(ns.GRID, 16, struct.pack("<3iI", 8, 8, 15, 0) + bytes(lv))
    norns.block(ns.ARC, 16, struct.pack("<2i", 1, 15) + bytes(256) + struct.pack("<4f", 0, 0, 0, 0))
    rt, host, eng = make()
    for view in (1, 2, 0):
        show_view(rt, host, view)
        host.clock.advance(0.2)
        rt.tick()
        assert rt.nodes
