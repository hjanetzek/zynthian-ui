"""zyngine/zynthian_norns_shm: the reader of norns' shared memory (noodles_shm.h, version 1), against a
fake writer that lays the file out as norns' C struct does (nshm_t). Where norns' own C reader
(build-linux/shm-peek, $NORNS_SHM_PEEK) is there, it reads the fake file too: the offsets agree."""

import os
import re
import struct
import subprocess

import pytest

from zyngine import zynthian_norns_shm as ns


class FakeNorns:
    """Writes a version 1 file the way norns' remote.c does: seq odd while it writes"""

    def __init__(self, directory, instance=0):
        self.path = f"{directory}/{instance}.shm"
        self.instance = instance
        with open(self.path, "wb") as f:
            f.write(b"\0" * ns.SIZE)
        os.chmod(self.path, 0o600)
        self.f = open(self.path, "r+b")
        self.seq = 0
        self.frames = {}
        self.instance_id = 0x1234
        self.start(0x1234)

    def put(self, off, data):
        self.f.seek(off)
        self.f.write(data)
        self.f.flush()

    def begin(self):
        self.seq |= 1
        self.put(ns.SEQ_OFF, struct.pack("<I", self.seq))

    def end(self):
        self.seq += 1
        self.put(ns.SEQ_OFF, struct.pack("<I", self.seq))

    def start(self, instance_id, pid=None):
        self.instance_id = instance_id
        self.begin()
        self.put(0, struct.pack("<6I", ns.MAGIC, ns.VERSION, self.seq, ns.SIZE, 0x3F, 0))
        self.put(24, struct.pack("<3I", self.instance, instance_id, os.getpid() if pid is None else pid))
        self.beat()
        for block, size in ((ns.SCREEN, 33048), (ns.GRID, ns.GRID_SIZE), (ns.ARC, ns.ARC_SIZE),
                            (ns.FOLLOW, ns.FOLLOW_SIZE), (ns.HOME, ns.HOME_SIZE), (ns.PARAMS, 65560)):
            self.put(block[0], struct.pack("<4I", block[1], 1, size, 0))
        self.end()

    def beat(self, ago_ms=0):
        self.put(40, struct.pack("<Q", ns.now_ms() - ago_ms))

    def block(self, block, body_off, data):
        self.begin()
        self.put(block[0] + body_off, data)
        fr = self.frames.get(block[0], 0) + 1
        self.frames[block[0]] = fr
        self.put(block[0] + 12, struct.pack("<I", fr))
        self.end()

    def close(self):
        self.f.close()


@pytest.fixture
def fake(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path))
    f = FakeNorns(str(tmp_path))
    yield f
    f.close()


def attach(r):
    r.t_check = 0               # (look again now, not 500 ms later)
    return r.attach()


def test_path(monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", "/x/y")
    assert ns.shm_path(2) == "/x/y/2.shm"
    monkeypatch.delenv("NOODLES_SHM_DIR")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/7")
    assert ns.shm_path() == "/run/user/7/noodles/0.shm"


def test_attach_alive_restart(fake):
    r = ns.NornsShm()
    assert attach(r) == (True, True)
    assert attach(r) == (True, False)
    fake.start(0x5678)                              # norns started again: another instance_id
    assert attach(r) == (True, True)
    fake.beat(ago_ms=3000)                          # no heartbeat for 3 s: gone
    assert attach(r)[0] is False
    fake.beat()
    fake.start(0x5678, pid=0)                       # pid 0: stopped
    assert attach(r)[0] is False


def test_missing_and_short(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path))
    r = ns.NornsShm()
    assert attach(r) == (False, False)
    (tmp_path / "0.shm").write_bytes(b"\0" * 100)
    assert attach(r) == (False, False)


def test_no_link_followed(tmp_path, monkeypatch, fake):
    other = tmp_path / "elsewhere"
    os.rename(fake.path, other)
    os.symlink(other, fake.path)
    assert attach(ns.NornsShm()) == (False, False)


def test_screen(fake):
    pix = bytearray(ns.SCREEN_PIX_SIZE)
    pix[(10 * 128 + 5) * 4:(10 * 128 + 5) * 4 + 4] = bytes([0x30, 0x20, 0x10, 0xFF])    # b g r x at (5, 10)
    fake.block(ns.SCREEN, 16, struct.pack("<i", 2))
    fake.block(ns.SCREEN, 280, bytes(pix))
    r = ns.NornsShm()
    attach(r)
    assert r.changed(ns.SCREEN)
    style, px = r.read_screen()
    assert style == 2 and len(px) == 128 * 64 * 4
    assert px[(10 * 128 + 5) * 4:(10 * 128 + 5) * 4 + 3] == bytes([0x30, 0x20, 0x10])
    assert not r.changed(ns.SCREEN)
    fake.block(ns.SCREEN, 280, bytes(ns.SCREEN_PIX_SIZE))
    assert r.changed(ns.SCREEN)


def test_grid_arc_follow_home(fake):
    lv = bytearray(256)
    lv[3 * 16 + 7] = 15
    fake.block(ns.GRID, 16, struct.pack("<3iI", 16, 8, 12, 0) + bytes(lv))
    rings = bytearray(256)
    rings[2 * 64 + 63] = 9
    fake.block(ns.ARC, 16, struct.pack("<2i", 1, 15) + bytes(rings) + struct.pack("<4f", 0.25, 0, 0, -1.5))
    seq = list(range(24))
    val = [0] * 24
    val[16] = 16383
    fake.block(ns.FOLLOW, 16, struct.pack("<24I", *seq) + struct.pack("<24H", *val))
    fake.block(ns.HOME, 16, "/home/we/ä".encode() + b"\0")
    r = ns.NornsShm()
    attach(r)
    g = r.read_grid()
    assert (g["cols"], g["rows"], g["intensity"]) == (16, 8, 12) and g["level"][3][7] == 15
    a = r.read_arc()
    assert a["plugged"] == 1 and a["level"][2][63] == 9 and a["turn"] == [0.25, 0.0, 0.0, -1.5]
    s, v = r.read_follow()
    assert s == seq and v[16] == 16383
    assert r.read_home() == "/home/we/ä"


def test_params(fake):
    text = "N\t1\tcutoff\nP\t12\t1\tfilter\tcutoff\nP\t13\t0\tfilter\tres\nX\t2\t13\tres\nA\t2\t40\nbad\tline\n"
    t = text.encode()
    fake.block(ns.PARAMS, 16, struct.pack("<II", len(t), 0) + t)
    r = ns.NornsShm()
    attach(r)
    p = r.read_params()
    assert p["knobs"] == {1: "cutoff"}
    assert p["params"] == [(12, 1, "filter", "cutoff"), (13, 0, "filter", "res")]
    assert p["xy"] == {2: (13, "res")} and p["amounts"] == {2: 40}


def test_torn_copy_refused(fake):
    r = ns.NornsShm()
    attach(r)
    fake.begin()                                    # norns stopped halfway through a write
    assert r.read(ns.HOME[0], 16) is None
    fake.end()
    assert r.read(ns.HOME[0], 16) is not None


def test_show_bumps_the_reader_word(fake):
    r = ns.NornsShm()
    attach(r)
    r.show()
    with open(fake.path, "rb") as f:
        f.seek(ns.READER_OFF)
        assert struct.unpack("<I", f.read(4))[0] == r.shown != 0


PEEK = os.environ.get("NORNS_SHM_PEEK", os.path.expanduser("~/bastel/github/plugins/noodles/build-linux/shm-peek"))


@pytest.mark.skipif(not os.access(PEEK, os.X_OK), reason="norns' shm-peek isn't built here")
def test_c_reader_agrees(fake, tmp_path):
    lv = bytearray(256)
    fake.block(ns.GRID, 16, struct.pack("<3iI", 8, 8, 15, 0) + bytes(lv))
    fake.block(ns.HOME, 16, b"/home/we\0")
    t = b"N\t1\tcutoff\n"
    fake.block(ns.PARAMS, 16, struct.pack("<II", len(t), 0) + t)
    out = subprocess.run([PEEK], capture_output=True, text=True, timeout=10,
                         env=dict(os.environ, NOODLES_SHM_DIR=str(tmp_path))).stdout
    assert "home: /home/we" in out
    assert re.search(r"grid: 8x8 \(frame 1\)", out)
    assert re.search(r"knob list: %d bytes \(frame 1\)" % len(t), out)
    assert "features 0x3f" in out
