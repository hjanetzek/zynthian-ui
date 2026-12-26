"""zyngine/zynthian_norns_shm: the reader of norns' shared memory (noodles_shm.h, version 1), against a
fake writer that lays the file out as norns' C struct does (nshm_t). Where norns' own C reader
(build-linux/shm-peek, $NORNS_SHM_PEEK) is there, it reads the fake file too: the offsets agree."""

import os
import re
import shutil
import struct
import subprocess

import pytest

from zyngine import zynthian_norns_shm as ns


class FakeNorns:
    """Writes a version 1 file the way norns' remote.c does: seq odd while it writes"""

    def __init__(self, directory, instance=0, prmv=True):
        self.path = f"{directory}/{instance}.shm"
        self.instance = instance
        self.prmv = prmv
        with open(self.path, "wb") as f:
            f.write(b"\0" * (ns.SIZE_CROW if prmv else ns.SIZE))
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
        self.put(0, struct.pack("<6I", ns.MAGIC, ns.VERSION, self.seq, ns.SIZE_CROW if self.prmv else ns.SIZE,
                                0x3FF if self.prmv else 0x3F, 0))
        self.put(24, struct.pack("<4I", self.instance, instance_id, os.getpid() if pid is None else pid, 0))   # (state 0: starting)
        self.beat()
        for block, size in ((ns.SCREEN, 33048), (ns.GRID, ns.GRID_SIZE), (ns.ARC, ns.ARC_SIZE),
                            (ns.FOLLOW, ns.FOLLOW_SIZE), (ns.HOME, ns.HOME_SIZE), (ns.PARAMS, 65560)):
            self.put(block[0], struct.pack("<4I", block[1], 1, size, 0))
        if self.prmv:
            self.put(ns.PRMV[0], struct.pack("<4I", ns.PRMV[1], 1, ns.SIZE_PRMV - ns.PRMV[0], 0))
            self.put(ns.SCRIPT[0], struct.pack("<4I", ns.SCRIPT[1], 1, ns.SCRIPT_SIZE, 0))
            self.put(ns.SCRIPT[0] + 16, bytes(ns.SCRIPT_SIZE - 16))    # (a new norns runs no script yet)
            self.put(ns.CROW[0], struct.pack("<4I", ns.CROW[1], 1, ns.CROW_SIZE, 0))
        self.layout_frame = self.values_frame = 0
        self.end()

    def layout(self, lines):
        """The parameters' layout (lines of 11 fields); the values all 0 with gen 1"""
        t = "".join("\t".join(str(f) for f in line) + "\n" for line in lines).encode()
        self.begin()
        self.layout_frame += 1
        self.put(ns.PRMV_COUNTS, struct.pack("<4I", self.layout_frame, self.values_frame, len(lines), len(t)))
        self.put(ns.PRMV_LAYOUT, t)
        self.end()

    def value(self, i, value, text, gen):
        self.begin()
        self.values_frame += 1
        self.put(ns.PRMV_COUNTS + 4, struct.pack("<I", self.values_frame))
        self.put(ns.PRMV_VALUES + i * 48, struct.pack("<IId32s", gen, 0, value, text.encode()))
        self.end()

    def script(self, state, path="", real=""):
        """The running script block: a new frame, its state and paths"""
        self.begin()
        self.frames[ns.SCRIPT[0]] = self.frames.get(ns.SCRIPT[0], 0) + 1
        self.put(ns.SCRIPT[0] + 12, struct.pack("<I", self.frames[ns.SCRIPT[0]]))
        self.put(ns.SCRIPT[0] + 16, struct.pack("<II", state, 0) + path.encode().ljust(512, b"\0")
                 + real.encode().ljust(512, b"\0"))
        self.end()

    def dlist(self, data, gen):
        """A new screen display list into the other buffer, flipped between two seq increments"""
        seq, which = struct.unpack("<2I", self.read(ns.DLIST_SEQ, 8))
        w = 1 - (which & 1)
        self.put(ns.DLIST_BUF + w * ns.DLIST_BYTES, data)
        self.put(ns.DLIST_SEQ, struct.pack("<I", seq + 1))
        self.put(ns.DLIST_SEQ + 4, struct.pack("<I", w))
        self.put(ns.DLIST_SEQ + 8 + 4 * w, struct.pack("<I", len(data)))
        self.put(ns.DLIST_SEQ + 16 + 4 * w, struct.pack("<I", gen))
        self.put(ns.DLIST_SEQ, struct.pack("<I", seq + 2))

    def read(self, off, n):
        self.f.seek(off)
        return self.f.read(n)

    def set_state(self, state):
        """The header's state word: 0 starting, 1 ready, 2 failed"""
        self.begin()
        self.put(36, struct.pack("<I", state))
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


def test_ready(fake):
    r = ns.NornsShm()
    attach(r)
    assert not r.ready()
    fake.set_state(ns.STATE_READY)
    assert r.ready()
    fake.set_state(ns.STATE_FAILED)
    assert not r.ready()


def test_script_block(fake):
    r = ns.NornsShm()
    attach(r)
    assert r.read_script()["state"] == ns.SCRIPT_NONE
    fake.script(ns.SCRIPT_RUNNING, "/home/we/dust/code/x/x.lua", "/h/norns/dust/code/x/x.lua")
    s = r.read_script()
    assert s == {"frame": 1, "state": 2, "path": "/home/we/dust/code/x/x.lua", "real_path": "/h/norns/dust/code/x/x.lua"}


def test_dlist_double_buffer(fake):
    r = ns.NornsShm()
    attach(r)
    assert r.read_dlist() is None and r.dlist_generation() == 0
    fake.dlist(b"ND-one", 5)
    assert r.dlist_generation() == 5 and r.read_dlist() == (5, b"ND-one")
    fake.dlist(b"ND-second", 6)
    assert r.read_dlist() == (6, b"ND-second")


def test_crow_block(fake):
    n = ns.CROW_SCOPE
    lo = [0.0] * (6 * n)
    hi = [0.0] * (6 * n)
    lo[n - 1], hi[n - 1] = -1.0, 2.5                    # in1's newest bin
    body = struct.pack("<iI2f4f", 1, 0, 1.5, -2.0, 0, 0, 5.0, 0) + b"stream 0.1s".ljust(32, b"\0") + bytes(32)
    fake.block(ns.CROW, 16, body + struct.pack(f"<{6 * n}f", *lo) + struct.pack(f"<{6 * n}f", *hi))
    r = ns.NornsShm()
    attach(r)
    c = r.read_crow()
    assert c["plugged"] == 1 and c["ins"] == [1.5, -2.0] and c["outs"][2] == 5.0
    assert c["modes"] == ["stream 0.1s", ""] and c["scope"][0][-1] == (-1.0, 2.5) and len(c["scope"][5]) == n


def test_a_dead_process_is_not_alive(fake):
    r = ns.NornsShm()
    assert attach(r)[0]
    fake.start(0x777, pid=2 ** 22 + 12345)              # (a pid no process has)
    assert not r.alive()


LABELS = ("grid_labels 1 4 2\nscript\tmlre\tscript\ntitle\tREC  track 1\n"
          "REC\tCUT\t\tALTERNATIVE\nrec\tthresh\n")


def test_labels_file(fake, tmp_path):
    p = ns.parse_labels(LABELS)
    assert (p["cols"], p["rows"], p["script"], p["mode"], p["title"]) == (4, 2, "mlre", "script", "REC  track 1")
    assert p["names"] == [["REC", "CUT", "", "ALTERNA"], ["rec", "thresh", "", ""]]   # (7 letters at most)
    assert ns.parse_labels("something else\n") is None
    g = ns.parse_labels(LABELS + "group\t1\t2\t2\t2\trec\ngroup\tx\n")
    assert g["groups"] == [(0, 1, 1, 1, "rec")]          # (from 0, inclusive; a bad line left out)
    r = ns.NornsShm()
    attach(r)
    assert r.read_labels() is None                      # (no file: the lights only)
    (tmp_path / "0.labels").write_text(LABELS)
    assert r.read_labels()["title"] == "REC  track 1"
    seen = r.labels_seen
    assert r.read_labels() is r.labels and r.labels_seen == seen   # (unchanged: not read again)
    (tmp_path / "0.labels").unlink()
    assert r.read_labels() is None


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


LAYOUT = [
    (1, "output_level", "output", "LEVELS", "control", "-inf", "6", "0", "", "", "system"),
    (2, "cutoff", "cutoff", "filter", "control", "50", "5000", "800", "", "", "script"),
    (3, "shape", "shape", "osc", "option", "", "", "1", "", "sine\x1fsaw\x1fsquare", "script"),
    (4, "steps", "steps", "seq", "number", "1", "16", "8", "1", "", "script"),
    (5, "hold", "hold", "seq", "binary", "", "", "0", "", "", "script"),
    (6, "sample", "sample", "", "file", "", "", "", "", "", "script"),
]


def test_prmv_layout_and_values(fake):
    fake.layout(LAYOUT)
    fake.value(1, 1200.0, "1200.0 Hz", gen=7)
    r = ns.NornsShm()
    attach(r)
    lf, params = r.read_prmv_layout()
    assert lf == 1 and len(params) == 6
    assert params[0]["min"] == float("-inf") and params[0]["owner"] == "system"
    assert params[2]["options"] == ["sine", "saw", "square"] and params[3]["step"] == 1.0
    assert params[5]["min"] is None and params[5]["group"] == ""
    vf, values = r.read_prmv_values()
    assert vf == 1 and len(values) == 6 and values[1] == (7, 1200.0, "1200.0 Hz")
    assert r.prmv_frames() == (1, 1)


def test_no_prmv_in_an_older_file(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path))
    f = FakeNorns(str(tmp_path), prmv=False)
    r = ns.NornsShm()
    assert attach(r)[0]
    assert r.prmv_frames() is None and r.read_prmv_layout() is None
    f.close()


PEEK = os.environ.get("NORNS_SHM_PEEK") or shutil.which("norns-shm-peek") or ""


@pytest.mark.skipif(not os.access(PEEK, os.X_OK), reason="norns' shm-peek isn't here (NORNS_SHM_PEEK)")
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
    assert "features 0x3ff" in out
    fake.layout(LAYOUT)
    fake.value(1, 1200.0, "1200.0 Hz", gen=7)
    out = subprocess.run([PEEK, "--params"], capture_output=True, text=True, timeout=10,
                         env=dict(os.environ, NOODLES_SHM_DIR=str(tmp_path))).stdout
    assert "parameters: 6 (layout frame 1, values frame 1)" in out
    assert re.search(r"1  2\tcutoff\tcutoff\tfilter.*= 1200  \"1200.0 Hz\"  \(gen 7\)", out), out
