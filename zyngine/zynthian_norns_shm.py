# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_norns)
#
# Reader of the shared memory a running norns (the Linux port, "Noodles") publishes itself in
#
# Copyright (C) 2026 Hannes Janetzek
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 3 of
# the License, or any later version. For a full copy of the GNU
# General Public License see the LICENSE.txt file.
#
# ******************************************************************************
"""What a running norns shows of itself: its screen, the grid's and arc's lights, what a controller
moved, its home folder and the loaded script's knob list.

The format is norns' (the Linux port's) plugin/noodles_shm.h, version 1: one file per instance,
$NOODLES_SHM_DIR/<instance>.shm, by default $XDG_RUNTIME_DIR/noodles (else /tmp/noodles-<uid>),
mode 0600: the UI runs as the user that started norns. Native byte order (little endian here).

- The header's seq is odd while norns writes; a copy counts only if seq was even and the same
  before and after it (read()).
- Each block starts with magic, version, size and frame; frame moves with every change of the
  block, so a reader copies a block only when it moved.
- The reader word: a reader that shows the screen changes it at least once a second (show());
  norns copies its pixels into the file at the screen's rate only while it moved within 2 s.
- pid and heartbeat (CLOCK_MONOTONIC ms, every 250 ms) say norns runs; instance_id is new at every
  start: a reader lets go of what it latched (attach()'s restarted).
"""

import os
import mmap
import time
import struct
import logging

MAGIC = 0x314C444E              # "NDL1"
VERSION = 1
SIZE = 100456                   # the whole file, version 1's first blocks
SIZE_PRMV = 280712              # with the parameters block (PRMV, features bit 6), added after them
SIZE_SCRIPT = 281760            # with the running script's block (SCRP, features bit 7), after PRMV
SIZE_DLIST = 543952             # with the screen as a display list (DLST, features bit 8), after SCRP
SIZE_CROW = 551744              # with the virtual crow (CROW, features bit 9), after DLST
ALIVE_MS = 2000                 # no heartbeat for this long: norns is gone (or hangs)
SCREEN_W, SCREEN_H = 128, 64
FOLLOWS = 24                    # 0-15 CC knobs 1-16, 16 X, 17 Y (0-16383), 18-23 X/Y slot amounts (0-100)

F_SCREEN, F_GRID, F_ARC, F_FOLLOW, F_HOME, F_PARAMS, F_PRMV, F_SCRIPT, F_DLIST, F_CROW = (1 << i for i in range(10))

# header: magic version seq size features reader instance instance_id pid reserved0 heartbeat_ms
HDR = struct.Struct("<10IQ")
SEQ_OFF, READER_OFF = 8, 20
STATE_STARTING, STATE_READY, STATE_FAILED = 0, 1, 2   # the header's state word (@36): startup done or not
BLOCK_HEAD = struct.Struct("<4I")   # magic, version, size, frame

# the blocks: offset, magic (nshm_t in noodles_shm.h, pinned there by _Static_assert)
SCREEN = (64, 0x4E524353)       # "SCRN": style i32 @+16, reserved, state[256] @+24, pixels u32[64][128] @+280
GRID = (33112, 0x44495247)      # "GRID": cols rows intensity i32, reserved, level[16][16] ([y][x], 0-15)
ARC = (33400, 0x20435241)       # "ARC ": plugged intensity i32, level[4][64], float turn[4]
FOLLOW = (33696, 0x4C4C4F46)    # "FOLL": u32 seq[24], u16 value[24]
HOME = (33856, 0x454D4F48)      # "HOME": char path[1024]
PARAMS = (34896, 0x4D524150)    # "PARM": u32 length, reserved, char text[65536]
# "PRMV": u32 layout_frame values_frame count layout_length, char layout[131072], then 1024 records of
# {u32 gen, u32 pad, f64 value, char text[32]}
PRMV = (100456, 0x564D5250)
PRMV_COUNTS = PRMV[0] + 16
PRMV_LAYOUT, PRMV_LAYOUT_SIZE = PRMV[0] + 32, 131072
PRMV_VALUES, PRMV_MAX = PRMV_LAYOUT + PRMV_LAYOUT_SIZE, 1024
PRMV_REC = struct.Struct("<IId32s")
# "SCRP": u32 state (SCRIPT_*), reserved, char path[512] (/home/we/dust/code/x/x.lua), char real_path[512]
SCRIPT = (280712, 0x50524353)
SCRIPT_SIZE = SIZE_SCRIPT - SCRIPT[0]
SCRIPT_NONE, SCRIPT_LOADING, SCRIPT_RUNNING, SCRIPT_ERROR = range(4)
# "DLST": norns' screen as a display list ("ND" format, norns' linux/display-list.md), double buffered with
# its own seq: u32 seq @+16 (odd while the writer flips), which @+20, length[2] @+24, generation[2] @+32,
# then buf[2][131072] @+48
DLIST = (281760, 0x54534C44)
DLIST_SEQ = DLIST[0] + 16
DLIST_BUF, DLIST_BYTES = DLIST[0] + 48, 131072
# "CROW": i32 plugged @+16, f32 in[2] @+24, out[4] @+32, char mode[2][32] @+48 (the inputs' modes),
# f32 scope_min[6][160] @+112, scope_max[6][160] @+3952: rows in1, in2, out1-4, the last 2 s in 12.5 ms bins
CROW = (543952, 0x574F5243)
CROW_SIZE, CROW_SCOPE = SIZE_CROW - CROW[0], 160
PRMV_TYPES = ("number", "option", "control", "taper", "binary", "trigger", "file", "text")

SCREEN_PIX_OFF, SCREEN_PIX_SIZE = SCREEN[0] + 280, SCREEN_W * SCREEN_H * 4
GRID_SIZE, ARC_SIZE, FOLLOW_SIZE, HOME_SIZE = 288, 296, 160, 1040
PARAMS_TEXT = 65536


def shm_dir():
    """The directory of the files, as norns finds it (nshm_dir)"""
    d = os.environ.get("NOODLES_SHM_DIR")
    if d:
        return d
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run:
        return f"{run}/noodles"
    return f"/tmp/noodles-{os.getuid()}"


def shm_path(instance=0):
    return f"{shm_dir()}/{int(instance)}.shm"


def pid_runs(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True             # (another user's: it runs)
    return True


def labels_path(instance=0):
    """norns' grid labels of an instance (the grid_labels mod): <dir>/<instance>.labels, there only
    while its script names its keys"""
    return f"{shm_dir()}/{int(instance)}.labels"


def parse_labels(text):
    """A grid labels file: {'cols', 'rows', 'script', 'mode' (script / overlay), 'title', 'names': rows
    of cols names ("" nothing), 'groups': [(x1, y1, x2, y2, name)] (keys counted from 0, inclusive: a
    frame around them, its name on the frame)}, None if it isn't one (format 1)"""
    lines = text.split("\n")
    head = lines[0].split() if lines else []
    if len(head) != 4 or head[0] != "grid_labels" or head[1] != "1":
        return None
    try:
        cols, rows = max(0, min(16, int(head[2]))), max(0, min(16, int(head[3])))
    except ValueError:
        return None
    out = {"cols": cols, "rows": rows, "script": "", "mode": "", "title": "", "names": [], "groups": []}
    body = lines[1:]
    while body and body[0].split("\t", 1)[0] in ("script", "title"):
        f = body.pop(0).split("\t")
        if f[0] == "script":
            out["script"] = f[1] if len(f) > 1 else ""
            out["mode"] = f[2] if len(f) > 2 else ""
        else:
            out["title"] = f[1] if len(f) > 1 else ""
    for r in range(rows):
        f = body[r].split("\t") if r < len(body) else []
        out["names"].append([(f[c] if c < len(f) else "")[:7] for c in range(cols)])
    for line in body[rows:]:
        f = line.split("\t")
        if len(f) < 5 or f[0] != "group":
            continue
        try:
            x1, y1, x2, y2 = (int(v) - 1 for v in f[1:5])
        except ValueError:
            continue
        x1, x2 = sorted((max(0, min(cols - 1, x1)), max(0, min(cols - 1, x2))))
        y1, y2 = sorted((max(0, min(rows - 1, y1)), max(0, min(rows - 1, y2))))
        out["groups"].append((x1, y1, x2, y2, f[5] if len(f) > 5 else ""))
    return out


def now_ms():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000000


def _num(f):
    """A layout's number field: None where it means nothing (empty); -inf / inf as floats"""
    f = f.strip()
    if not f:
        return None
    try:
        return float(f)
    except ValueError:
        return None


def parse_prmv_layout(text):
    """The parameters' layout (PRMV): a list of dicts, record i = line i: index, id, name, group, type,
    min, max, default, step (floats or None), options (labels), owner ("script" or "system")"""
    out = []
    for line in text.split("\n"):
        if not line:
            continue
        f = line.split("\t")
        f += [""] * (11 - len(f))
        try:
            index = int(f[0])
        except ValueError:
            index = len(out) + 1
        out.append({"index": index, "id": f[1], "name": f[2] or f[1], "group": f[3], "type": f[4],
                    "min": _num(f[5]), "max": _num(f[6]), "default": _num(f[7]), "step": _num(f[8]),
                    "options": [o for o in f[9].split("\x1f") if o] if f[9] else [], "owner": f[10] or "script"})
    return out


def parse_params(text):
    """The knob list (dust/data/noodles_params.txt's lines) as a dict:
    knobs {knob 1-16: name}, params [(index, knob or 0, group, name)], xy {slot 1-6: (param, name)},
    amounts {slot: amount}"""
    out = {"knobs": {}, "params": [], "xy": {}, "amounts": {}}
    for line in text.splitlines():
        f = line.split("\t")
        try:
            if f[0] == "N" and len(f) >= 3:
                out["knobs"][int(f[1])] = f[2]
            elif f[0] == "P" and len(f) >= 5:
                out["params"].append((int(f[1]), int(f[2]), f[3], f[4]))
            elif f[0] == "X" and len(f) >= 4:
                out["xy"][int(f[1])] = (int(f[2]), f[3])
            elif f[0] == "A" and len(f) >= 3:
                out["amounts"][int(f[1])] = int(f[2])
        except ValueError:
            logging.debug(f"norns knob list: a line not understood: {line!r}")
    return out


class NornsShm:
    """Maps the file of a running norns and gives consistent copies of its blocks (nshm_reader_t)"""

    def __init__(self, instance=0, path=None):
        self.instance = instance
        self.path = path
        self.mm = None
        self.stat = None            # (st_dev, st_ino) of the file mapped
        self.instance_id = None     # of the norns mapped
        self.t_check = 0            # when the file was last looked for (ms)
        self.shown = 0              # the value last put in the reader word
        self.frames = {}            # block offset -> the frame last copied
        self.labels_seen = None     # (mtime_ns, size) of the labels file last read, and what it said
        self.labels = None

    def get_path(self):
        return self.path or shm_path(self.instance)

    def close(self):
        if self.mm is not None:
            try:
                self.mm.close()
            except Exception:
                pass
        self.mm, self.stat = None, None
        self.frames = {}

    def header(self):
        """The header as norns wrote it: a dict, or None while nothing is mapped"""
        if self.mm is None:
            return None
        v = HDR.unpack_from(self.mm, 0)
        return {"magic": v[0], "version": v[1], "seq": v[2], "size": v[3], "features": v[4], "reader": v[5],
                "instance": v[6], "instance_id": v[7], "pid": v[8], "state": v[9], "heartbeat_ms": v[10]}

    def alive(self):
        """A norns runs behind the file mapped: the right magic and version, a pid that runs, a recent
        heartbeat (a restarted chain's old file still says what the dead process ran, until the new
        one replaces it)"""
        h = self.header()
        return bool(h and h["magic"] == MAGIC and h["version"] == VERSION and h["pid"]
                    and now_ms() - h["heartbeat_ms"] < ALIVE_MS and pid_runs(h["pid"]))

    def attach(self):
        """(Re)maps the file of a running norns; call it before each look (cheap: the file is looked for
        at most every 500 ms). Returns (alive, restarted): restarted, it is not the norns of the last call
        (also when there was none): let go of what was latched"""
        now = now_ms()
        if self.t_check and now - self.t_check < 500:
            return self.alive(), False
        self.t_check = now
        path = self.get_path()
        try:
            st = os.stat(path)
        except OSError:
            self.close()
            return False, False
        if self.mm is None or (st.st_dev, st.st_ino) != self.stat:     # a new file: a new start
            self.close()
            if st.st_size < SIZE:
                return False, False
            size = next(n for n in (SIZE_CROW, SIZE_DLIST, SIZE_SCRIPT, SIZE_PRMV, SIZE) if st.st_size >= n)
            try:
                # read-write for the reader word only; never a link put in the file's place
                fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
            except OSError:
                return False, False
            try:
                self.mm = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
            except (OSError, ValueError):
                self.mm = None
                return False, False
            finally:
                os.close(fd)
            self.stat = (st.st_dev, st.st_ino)
        if not self.alive():
            return False, False
        iid = HDR.unpack_from(self.mm, 0)[7]
        restarted = iid != self.instance_id
        if restarted:
            self.instance_id = iid
            self.frames = {}
        return True, restarted

    def read(self, offset, size):
        """A consistent copy of size bytes at offset, or None"""
        got = self.read_parts((offset, size))
        return got[0] if got else None

    def read_parts(self, *parts):
        """Consistent copies of several (offset, size) parts under one seqlock, or None"""
        if self.mm is None or any(o + n > len(self.mm) for o, n in parts):
            return None
        for _ in range(1000):
            s1 = struct.unpack_from("<I", self.mm, SEQ_OFF)[0]
            if s1 & 1:
                time.sleep(0)
                continue
            data = [self.mm[o:o + n] for o, n in parts]
            if struct.unpack_from("<I", self.mm, SEQ_OFF)[0] == s1:
                return data
        return None

    def frame(self, block):
        """A block's frame, to see whether it moved (not consistent with anything: read() is)"""
        if self.mm is None:
            return None
        return BLOCK_HEAD.unpack_from(self.mm, block[0])[3]

    def ready(self):
        """norns' startup is done (SuperCollider up, its last state resumed): scripts load now"""
        h = self.header()
        return bool(h and h["state"] == STATE_READY) and self.alive()

    def has(self, feature):
        h = self.header()
        return bool(h and h["features"] & feature)

    def changed(self, block):
        """True when the block's frame moved since its last copy (changed() then read_*() takes the copy)"""
        return self.frame(block) != self.frames.get(block[0])

    def _block(self, block, size):
        data = self.read(block[0], size)
        if data is None:
            return None
        magic, _version, _size, frame = BLOCK_HEAD.unpack_from(data, 0)
        if magic != block[1]:
            return None
        self.frames[block[0]] = frame
        return data

    def read_screen(self):
        """(style, pixels): pixels 128 x 64 u32 rows, bytes b, g, r, x each (the top byte means nothing)"""
        data = self._block(SCREEN, 280 + SCREEN_PIX_SIZE)
        if data is None:
            return None
        return struct.unpack_from("<i", data, 16)[0], data[280:]

    def read_grid(self):
        """{'cols', 'rows', 'intensity', 'level': 16 rows of 16 (0-15)}; cols 0: no grid"""
        data = self._block(GRID, GRID_SIZE)
        if data is None:
            return None
        cols, rows, intensity = struct.unpack_from("<3i", data, 16)
        lv = data[32:32 + 256]
        return {"cols": cols, "rows": rows, "intensity": intensity,
                "level": [list(lv[y * 16:(y + 1) * 16]) for y in range(16)]}

    def read_arc(self):
        """{'plugged', 'intensity', 'level': 4 rings of 64 (0-15, led 0 at the top, clockwise), 'turn': 4 floats}"""
        data = self._block(ARC, ARC_SIZE)
        if data is None:
            return None
        plugged, intensity = struct.unpack_from("<2i", data, 16)
        lv = data[24:24 + 256]
        return {"plugged": plugged, "intensity": intensity,
                "level": [list(lv[r * 64:(r + 1) * 64]) for r in range(4)],
                "turn": list(struct.unpack_from("<4f", data, 280))}

    def read_follow(self):
        """(seq[24], value[24])"""
        data = self._block(FOLLOW, FOLLOW_SIZE)
        if data is None:
            return None
        return list(struct.unpack_from(f"<{FOLLOWS}I", data, 16)), list(struct.unpack_from(f"<{FOLLOWS}H", data, 112))

    def read_home(self):
        data = self._block(HOME, HOME_SIZE)
        if data is None:
            return None
        return data[16:].split(b"\0", 1)[0].decode("utf-8", "replace")

    def read_params(self):
        """The knob list (parse_params), or None"""
        data = self._block(PARAMS, 24 + PARAMS_TEXT)    # (all of it: the length is only consistent in the copy)
        if data is None:
            return None
        n = min(struct.unpack_from("<I", data, 16)[0], PARAMS_TEXT)
        return parse_params(data[24:24 + n].decode("utf-8", "replace"))

    def prmv_frames(self):
        """(layout_frame, values_frame) of the parameters block, to see whether either moved (not
        consistent with anything), or None without the block"""
        if self.mm is None or len(self.mm) < SIZE_PRMV or not self.has(F_PRMV):
            return None
        return struct.unpack_from("<2I", self.mm, PRMV_COUNTS)

    def read_prmv_layout(self):
        """(layout_frame, parameters (parse_prmv_layout)), or None"""
        if self.prmv_frames() is None:
            return None
        got = self.read_parts((PRMV[0], 32 + PRMV_LAYOUT_SIZE))   # (all: the length is only consistent in the copy)
        if got is None or BLOCK_HEAD.unpack_from(got[0], 0)[0] != PRMV[1]:
            return None
        layout_frame, _values_frame, count, length = struct.unpack_from("<4I", got[0], 16)
        params = parse_prmv_layout(got[0][32:32 + min(length, PRMV_LAYOUT_SIZE)].decode("utf-8", "replace"))
        return layout_frame, params[:min(count, PRMV_MAX)]

    def read_prmv_values(self):
        """(values_frame, [(gen, value, text)] for each record), or None"""
        if self.prmv_frames() is None:
            return None
        got = self.read_parts((PRMV_COUNTS, 16), (PRMV_VALUES, PRMV_MAX * PRMV_REC.size))
        if got is None:
            return None
        _lf, values_frame, n, _length = struct.unpack_from("<4I", got[0], 0)
        n = min(n, PRMV_MAX)
        out = []
        for i in range(n):
            gen, _pad, value, text = PRMV_REC.unpack_from(got[1], i * PRMV_REC.size)
            out.append((gen, value, text.split(b"\0", 1)[0].decode("utf-8", "replace")))
        return values_frame, out

    def read_script(self):
        """The running script: {'frame', 'state' (SCRIPT_*), 'path' (norns' name), 'real_path'}, or None"""
        if self.mm is None or len(self.mm) < SIZE_SCRIPT or not self.has(F_SCRIPT):
            return None
        data = self._block(SCRIPT, SCRIPT_SIZE)
        if data is None:
            return None

        def text(off):
            return data[off:off + 512].split(b"\0", 1)[0].decode("utf-8", "replace")
        return {"frame": BLOCK_HEAD.unpack_from(data, 0)[3], "state": struct.unpack_from("<I", data, 16)[0],
                "path": text(24), "real_path": text(536)}

    def read_crow(self):
        """The virtual crow: {'plugged', 'ins' [2], 'outs' [4] (volts), 'modes' [2], 'scope': 6 rows of
        (min, max) pairs, oldest first}, or None"""
        if self.mm is None or len(self.mm) < SIZE_CROW or not self.has(F_CROW):
            return None
        data = self._block(CROW, CROW_SIZE)
        if data is None:
            return None
        n = CROW_SCOPE
        lo = struct.unpack_from(f"<{6 * n}f", data, 112)
        hi = struct.unpack_from(f"<{6 * n}f", data, 112 + 6 * n * 4)
        return {"plugged": struct.unpack_from("<i", data, 16)[0],
                "ins": list(struct.unpack_from("<2f", data, 24)), "outs": list(struct.unpack_from("<4f", data, 32)),
                "modes": [data[48 + 32 * i:80 + 32 * i].split(b"\0", 1)[0].decode("utf-8", "replace") for i in range(2)],
                "scope": [list(zip(lo[r * n:(r + 1) * n], hi[r * n:(r + 1) * n])) for r in range(6)]}

    def dlist_generation(self):
        """The newest display list's generation (no copy: to see whether it moved), or None"""
        if self.mm is None or len(self.mm) < SIZE_DLIST or not self.has(F_DLIST):
            return None
        which = struct.unpack_from("<I", self.mm, DLIST_SEQ + 4)[0] & 1
        return struct.unpack_from("<I", self.mm, DLIST_SEQ + 16 + 4 * which)[0]

    def read_dlist(self):
        """The newest display list: (generation, bytes), or None (none yet, no block)"""
        if self.dlist_generation() is None:
            return None
        mm = self.mm
        for _ in range(1000):
            s1 = struct.unpack_from("<I", mm, DLIST_SEQ)[0]
            if s1 & 1:
                time.sleep(0)
                continue
            which, len0, len1, gen0, gen1 = struct.unpack_from("<5I", mm, DLIST_SEQ + 4)
            which &= 1
            length = (len0, len1)[which]
            if length > DLIST_BYTES:
                return None
            start = DLIST_BUF + which * DLIST_BYTES
            data = mm[start:start + length]
            if struct.unpack_from("<I", mm, DLIST_SEQ)[0] == s1:
                return ((gen0, gen1)[which], data) if length else None
        return None

    def read_labels(self):
        """What the script names its grid keys (the grid_labels mod's file), read again only when the
        file changed; None without one (a script without labels: the lights only)"""
        try:
            st = os.stat(labels_path(self.instance))
        except OSError:
            self.labels_seen, self.labels = None, None
            return None
        key = (st.st_mtime_ns, st.st_size)
        if key != self.labels_seen:
            self.labels_seen = key
            try:
                with open(labels_path(self.instance)) as f:
                    self.labels = parse_labels(f.read())
            except OSError:
                self.labels = None
        return self.labels

    def show(self):
        """This reader shows the screen: call it at least once a second while it does"""
        if self.mm is None:
            return
        v = ((now_ms() // 250) ^ (os.getpid() << 16)) & 0xFFFFFFFF
        if v != self.shown:
            self.shown = v
            struct.pack_into("<I", self.mm, READER_OFF, v)
