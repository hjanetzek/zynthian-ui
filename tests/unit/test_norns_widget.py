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

    def want_device(self, device, owner, on=True, ttl=None):
        self.sent.append(("want", device, on))

    def set_grid_size(self, size):
        self.sent.append(("size", size))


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
    p.engine.want_device, p.engine.set_grid_size = eng.want_device, eng.set_grid_size
    rt, host = T.instance(W.Norns, p)
    rt.w.shm.t_check = 0
    rt.tick()
    return rt, host, eng


def node(rt, sym):
    return next(n for n in rt.nodes if n.props.get("sym") == sym)


ND_FRAME = (struct.pack("<2sBBHHIHH", b"ND", 1, 16, 128, 64, 3, 0, 0)
            + struct.pack("<HHI", 0x04, 0, 0)                                   # CLEAR
            + struct.pack("<HHII", 0x05, 0, 4, 15)                              # LEVEL 15
            + struct.pack("<HHI4f", 0x14, 0, 16, 0, 0, 64, 32) + struct.pack("<HHI", 0x21, 0, 0))   # RECT, FILL


def test_screen_from_the_display_list(norns):
    norns.block(ns.HOME, 16, b"/tmp/no-such-norns\0")
    norns.dlist(ND_FRAME, 9)
    rt, host, eng = make()
    assert rt.w.alive
    dl = rt.w.screen()
    assert rt.w.dlist[0] == 9 and len(dl.ops) == 4
    assert rt.w.fonts == "/tmp/no-such-norns/norns/resources"
    assert rt.w.screen_gen() == 9
    norns.dlist(ND_FRAME + b"", 10)
    assert rt.w.screen_gen() == 10 and rt.w.screen() is not dl
    host.clock.advance(0.2)
    rt.tick()
    n = next(x for x in rt.nodes if x.kind == "canvas")                 # (the screen: SCREEN has one canvas)
    assert any(it[0] == "polygon" for it in (rt.drawings.get(n.id) or []))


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


def test_grid_tab_wants_the_grid_and_its_size(norns):
    rt, host, eng = make()
    show_view(rt, host, 1)
    assert ("size", 2) in eng.sent and eng.sent[-1] == ("want", "grid", True)
    rt.w.grid_size = 2
    host.clock.advance(0.2)
    rt.tick()
    assert ("size", 3) in eng.sent                      # 256
    show_view(rt, host, 2)                              # ARC: the grid no more, the arc wanted
    assert ("want", "grid", False) in eng.sent and eng.sent[-1] == ("want", "arc", True)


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


def test_crow_tab_plugs_crow_and_sets_inputs(norns):
    rt, host, eng = make()
    show_view(rt, host, W.V_CROW)
    assert eng.sent[-1] == ("want", "crow", True)
    eng.sent.clear()
    rt.user_set("cin2", 2.5)
    rt.w.crow_zero(1)
    assert eng.sent == [("ctl", W.SN_CROW_IN, 2, 2500), ("ctl", W.SN_CROW_IN, 1, 0)]


def test_xy_pad_and_slots(norns):
    text = "P\t12\t0\tfilter\tcutoff\nP\t13\t0\tfilter\tres\nX\t1\t13\tres\nA\t1\t40\n".encode()
    norns.block(ns.PARAMS, 16, struct.pack("<II", len(text), 0) + text)
    rt, host, eng = make()
    show_view(rt, host, W.V_XY)
    assert ("ctl", W.SN_PARAMS, 0, 0) in eng.sent
    host.clock.advance(0.2)
    rt.tick()
    assert rt.w.virtual("xs1").labels == ["-", "cutoff", "res"]
    assert rt.w.virtual("xs1").value == 2 and rt.w.virtual("xd1").value == 40     # res, 40 %
    eng.sent.clear()
    rt.user_set("xs4", 1)                               # Y1 -> cutoff (params index 12)
    rt.user_set("xd4", 75)
    rt.w.xy_wh = (200, 200)
    rt.w.xy_touched("down", 100, 50, 0)                 # x 0.5, y 0.75 of a 192 px pad at 4, 4
    assert eng.sent[:2] == [("ctl", W.SN_XY_MAP, 4, 12), ("ctl", W.SN_XY_DEPTH, 4, 75)]
    assert ("ctl", W.SN_XY, 2, 7604) in eng.sent


def test_grid_key_names_and_title(norns, tmp_path):
    lv = bytearray(256)
    lv[0] = 15
    norns.block(ns.GRID, 16, struct.pack("<3iI", 4, 2, 15, 0) + bytes(lv))
    (tmp_path / "0.labels").write_text("grid_labels 1 4 2\nscript\tx\tscript\ntitle\tREC\nREC\tCUT\t\t\nrec\t\t\t\n"
                                         "group\t1\t2\t4\t2\tspeed\n")
    rt, host, eng = make()
    show_view(rt, host, W.V_GRID)
    host.clock.advance(0.2)
    rt.tick()
    n = next(x for x in rt.nodes if x.kind == "canvas")
    texts = [it for it in (rt.drawings.get(n.id) or []) if it[0] == "text"]
    words = [str(it) for it in texts]
    assert any("'REC'" in w for w in words) and any("'CUT'" in w for w in words) and any("'rec'" in w for w in words)
    assert any("'speed'" in w for w in words)          # (the group's name)
