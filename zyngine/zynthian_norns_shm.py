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
SIZE = 100456                   # the whole file, version 1
ALIVE_MS = 2000                 # no heartbeat for this long: norns is gone (or hangs)
SCREEN_W, SCREEN_H = 128, 64
FOLLOWS = 24                    # 0-15 CC knobs 1-16, 16 X, 17 Y (0-16383), 18-23 X/Y slot amounts (0-100)

F_SCREEN, F_GRID, F_ARC, F_FOLLOW, F_HOME, F_PARAMS = (1 << i for i in range(6))

# header: magic version seq size features reader instance instance_id pid reserved0 heartbeat_ms
HDR = struct.Struct("<10IQ")
SEQ_OFF, READER_OFF = 8, 20
BLOCK_HEAD = struct.Struct("<4I")   # magic, version, size, frame

# the blocks: offset, magic (nshm_t in noodles_shm.h, pinned there by _Static_assert)
SCREEN = (64, 0x4E524353)       # "SCRN": style i32 @+16, reserved, state[256] @+24, pixels u32[64][128] @+280
GRID = (33112, 0x44495247)      # "GRID": cols rows intensity i32, reserved, level[16][16] ([y][x], 0-15)
ARC = (33400, 0x20435241)       # "ARC ": plugged intensity i32, level[4][64], float turn[4]
FOLLOW = (33696, 0x4C4C4F46)    # "FOLL": u32 seq[24], u16 value[24]
HOME = (33856, 0x454D4F48)      # "HOME": char path[1024]
PARAMS = (34896, 0x4D524150)    # "PARM": u32 length, reserved, char text[65536]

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


def now_ms():
    return time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000000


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
                "instance": v[6], "instance_id": v[7], "pid": v[8], "heartbeat_ms": v[10]}

    def alive(self):
        """A norns runs behind the file mapped: the right magic and version, a pid, a recent heartbeat"""
        h = self.header()
        return bool(h and h["magic"] == MAGIC and h["version"] == VERSION and h["pid"]
                    and now_ms() - h["heartbeat_ms"] < ALIVE_MS)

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
            try:
                # read-write for the reader word only; never a link put in the file's place
                fd = os.open(path, os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW)
            except OSError:
                return False, False
            try:
                self.mm = mmap.mmap(fd, SIZE, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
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
        if self.mm is None or offset + size > SIZE:
            return None
        for _ in range(1000):
            s1 = struct.unpack_from("<I", self.mm, SEQ_OFF)[0]
            if s1 & 1:
                time.sleep(0)
                continue
            data = self.mm[offset:offset + size]
            if struct.unpack_from("<I", self.mm, SEQ_OFF)[0] == s1:
                return data
        return None

    def frame(self, block):
        """A block's frame, to see whether it moved (not consistent with anything: read() is)"""
        if self.mm is None:
            return None
        return BLOCK_HEAD.unpack_from(self.mm, block[0])[3]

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

    def show(self):
        """This reader shows the screen: call it at least once a second while it does"""
        if self.mm is None:
            return
        v = ((now_ms() // 250) ^ (os.getpid() << 16)) & 0xFFFFFFFF
        if v != self.shown:
            self.shown = v
            struct.pack_into("<I", self.mm, READER_OFF, v)
