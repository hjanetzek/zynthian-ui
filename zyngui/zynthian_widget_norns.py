#!/usr/bin/python3
# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# Zynthian Widget for norns (zyngine/zynthian_engine_norns.py)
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
"""norns' face: its screen (norns' display list from the shared memory it publishes itself in, drawn
sharp at any size; uniwidgets API 0.11), keys K1-K3
and encoders E1-E3, as a uniwidgets declaration (zynthian's Tk and Qt UIs from one file); and as
the norns window on a desktop has them, a virtual grid (GRID) and arc (ARC).

The keys and encoders are virtual controllers (zw.Virtual) that send norns' OSC through the engine
(/remote/key, /remote/enc): a touch presses a key while the finger holds it, a drag turns an
encoder, and zynthian's knobs turn E1-E3 (the encoder group). The screen is copied only when norns
drew a new one.

GRID: norns' virtual grid, plugged in while the tab shows (remote_protocol.h SN_GRID_PLUG, said
again every second; norns lets go of it when that stops, e.g. while the widget is hidden), its lights from the shared memory's GRID block, every finger pressing its own
key (SN_GRID_KEY; a finger moved onto another key lets go of the first). 64 / 128 / 256 pick its size.
ARC: the virtual arc's four rings (the ARC block), turned by the encoders below them, which
zynthian's four knobs turn too (SN_ARC_ENC, one ring light a detent), pushed by PUSH (SN_ARC_KEY).
"""

import uniwidgets as zw

from zyngine import zynthian_norns_shm as nshm

# remote_protocol.h's sn_control_t kinds (the engine sends them by UDP)
SN_GRID_KEY, SN_GRID_PLUG, SN_ARC_ENC, SN_ARC_KEY, SN_ARC_PLUG = 8, 9, 10, 11, 12

API = (0, 11)                   # (norns' "ND" display lists in zw.DisplayList)

ENC_RANGE = 128                 # the encoders' virtual values wrap in 0..127: the change is the turn
ARC_TICKS = 16                  # an arc ring's ticks a detent (1024 to the turn: one of its 64 lights)
PLUG_S = 1.0                    # a plugged grid / arc is said again this often
VIEWS = ["SCREEN", "GRID", "ARC"]
GRID_SIZES = ["64", "128", "256"]


class Norns(zw.Widget):
    title = "norns"
    sidebar = False
    tick_hz = 10
    view = zw.state(0)
    grid_size = zw.state(1)         # index into GRID_SIZES (128 by default)
    nav = zw.Nav(updown="view", leftright="group")

    def __init__(self):
        self.shm = nshm.NornsShm()
        self.alive = False
        self.dlist = None           # (generation, bytes) of the screen's display list last read
        self.fonts = None           # the font folder registered (norns' resources)
        self.enc_last = [0, 0, 0]
        self.keys_down = set()
        self.arc_last = [0, 0, 0, 0]
        self.arc_pushed = set()
        self.grid_touch = {}        # touch id -> the grid key it holds (x, y)
        self.grid_wh = (1, 1)       # the grid canvas's size, for mapping touches
        self.plugged = None         # the view whose device norns was told is plugged, and when
        self.plug_t = 0.0

    def ensure_virtuals(self):
        """K1-K3 and E1-E3 as virtual controllers (once: the runtime is there after __init__)"""
        if self.virtuals:
            return
        self.set_virtuals(
            [zw.Virtual(f"k{n}", value=0, lo=0, hi=1, integer=True, label=f"K{n}",
                        on_set=lambda v, n=n: self.key(n, v)) for n in (1, 2, 3)] +
            [zw.Virtual(f"e{n}", value=0, lo=0, hi=ENC_RANGE - 1, integer=True, step=1, label=f"E{n}",
                        on_set=lambda v, n=n: self.enc(n, v)) for n in (1, 2, 3)] +
            [zw.Virtual(f"a{r}", value=0, lo=0, hi=ENC_RANGE - 1, integer=True, step=1, label=f"RING {r + 1}",
                        on_set=lambda v, r=r: self.arc_enc(r, v)) for r in range(4)] +
            [zw.Virtual(f"ap{r}", value=0, lo=0, hi=1, integer=True, label=f"PUSH {r + 1}",
                        on_set=lambda v, r=r: self.arc_push(r, v)) for r in range(4)])

    # ---- to norns ---------------------------------------------------------------------------------

    def engine(self):
        proc = getattr(self, "processor", None)
        return getattr(proc, "engine", None) if proc is not None else None

    def key(self, n, v):
        z = 1 if v >= 0.5 else 0
        if (n in self.keys_down) == bool(z):
            return
        self.keys_down.add(n) if z else self.keys_down.discard(n)
        eng = self.engine()
        if eng is not None and hasattr(eng, "send_key"):
            eng.send_key(n, z)

    def enc(self, n, v):
        d = (int(v) - self.enc_last[n - 1] + ENC_RANGE // 2) % ENC_RANGE - ENC_RANGE // 2   # (wrap-aware)
        self.enc_last[n - 1] = int(v)
        eng = self.engine()
        if d and eng is not None and hasattr(eng, "send_enc"):
            eng.send_enc(n, d)

    def control(self, kind, n, value):
        eng = self.engine()
        if eng is not None and hasattr(eng, "send_control"):
            eng.send_control(kind, n, value)

    def arc_enc(self, r, v):
        d = (int(v) - self.arc_last[r] + ENC_RANGE // 2) % ENC_RANGE - ENC_RANGE // 2
        self.arc_last[r] = int(v)
        if d:
            self.control(SN_ARC_ENC, r, d * ARC_TICKS)

    def arc_push(self, r, v):
        z = 1 if v >= 0.5 else 0
        if (r in self.arc_pushed) == bool(z):
            return
        self.arc_pushed.add(r) if z else self.arc_pushed.discard(r)
        self.control(SN_ARC_KEY, r, z)

    def release_keys(self):
        for n in list(self.keys_down):
            self.key(n, 0)
        for r in list(self.arc_pushed):
            self.arc_push(r, 0)
        for tid in list(self.grid_touch):
            self.grid_press(tid, None)

    def plug(self, now):
        """Tell norns which virtual device the shown tab wants (again every PLUG_S), and let go of the other"""
        want = {1: SN_GRID_PLUG, 2: SN_ARC_PLUG}.get(self.view) if self.alive else None
        if want != self.plugged:
            if self.plugged is not None:
                self.control(self.plugged, 1, 0)
            self.plugged, self.plug_t = want, 0.0
            if want == SN_GRID_PLUG:
                self.control(SN_GRID_PLUG, 2, self.grid_size + 1)
        if want is not None and now - self.plug_t >= PLUG_S:
            self.plug_t = now
            self.control(want, 1, 1)

    @zw.on_state("grid_size")
    def grid_size_changed(self, name, value):
        if self.plugged == SN_GRID_PLUG:
            self.control(SN_GRID_PLUG, 2, value + 1)

    def tick(self, now):
        self.ensure_virtuals()
        alive, restarted = self.shm.attach()
        if restarted:
            self.release_keys()
        if alive != self.alive:
            self.alive = alive
            self.invalidate()
        if alive:
            self.shm.show()         # (norns publishes the screen at its rate only while it moves)
        self.plug(now)

    def screen(self):
        """zw.DisplayList's source: (generation, the screen's ND display list), or None without a running
        norns; copied only when norns drew a new one"""
        if not self.alive:
            return None
        if self.fonts is None:
            home = self.shm.read_home()
            if home:
                self.fonts = f"{home}/norns/resources"        # (NORNS_HOME/norns: norns' share folder)
                zw.register_fonts(self.fonts)
        gen = self.shm.dlist_generation()
        if gen is not None and (self.dlist is None or self.dlist[0] != gen):
            got = self.shm.read_dlist()
            if got is not None:
                self.dlist = (got[0], bytes(got[1]))
        return self.dlist

    def grid(self):
        """The GRID block (cols, rows, intensity, level), or None"""
        return self.shm.read_grid() if self.alive else None

    def arc(self):
        return self.shm.read_arc() if self.alive else None

    # ---- the grid ---------------------------------------------------------------------------------

    @staticmethod
    def grid_geom(w, h, cols, rows):
        """Square keys filling w x h: (x0, y0, pitch)"""
        pitch = min(w / cols, h / rows)
        return (w - pitch * cols) / 2, (h - pitch * rows) / 2, pitch

    def draw_grid(self, g, node):
        _, _, w, h = node.rect
        self.grid_wh = (w, h)
        grid = self.grid()
        if not grid or grid["cols"] <= 0 or grid["rows"] <= 0:
            g.text(w / 2, h / 2, "no grid yet" if self.alive else "norns isn't running", role="text_off", anchor="center")
            return
        cols, rows = min(grid["cols"], 16), min(grid["rows"], 16)
        x0, y0, p = self.grid_geom(w, h, cols, rows)
        scale = (grid["intensity"] + 1) / 16 if 0 <= grid["intensity"] <= 15 else 1.0
        held = set(self.grid_touch.values())
        for y in range(rows):
            for x in range(cols):
                lv = grid["level"][y][x]
                v = int(28 + (255 - 28) * lv / 15 * scale) if lv else 28
                g.rect(x0 + x * p + p * 0.08, y0 + y * p + p * 0.08, p * 0.84, p * 0.84,
                       color=zw.Color(f"#{v:02x}{v:02x}{int(v * 0.86):02x}", contrast=False), radius=p * 0.12)
                if (x, y) in held:
                    g.rect(x0 + x * p + p * 0.08, y0 + y * p + p * 0.08, p * 0.84, p * 0.84,
                           role="frame_active", radius=p * 0.12)

    def grid_key_at(self, x, y):
        grid = self.grid()
        if not grid or grid["cols"] <= 0 or grid["rows"] <= 0:
            return None
        cols, rows = min(grid["cols"], 16), min(grid["rows"], 16)
        x0, y0, p = self.grid_geom(self.grid_wh[0], self.grid_wh[1], cols, rows)
        kx, ky = int((x - x0) // p), int((y - y0) // p)
        return (kx, ky) if 0 <= kx < cols and 0 <= ky < rows else None

    def grid_press(self, tid, key):
        """Finger tid now holds key (None: lets go): the key it held goes up, the new one down"""
        old = self.grid_touch.get(tid)
        if old == key:
            return
        if old is not None:
            del self.grid_touch[tid]
            if old not in self.grid_touch.values():
                self.control(SN_GRID_KEY, old[0] + old[1] * 16, 0)
        if key is not None:
            if key not in self.grid_touch.values():
                self.control(SN_GRID_KEY, key[0] + key[1] * 16, 1)
            self.grid_touch[tid] = key
        self.invalidate("grid")

    def grid_touched(self, ev, x, y, tid):
        if ev in ("down", "move"):
            self.grid_press(tid, self.grid_key_at(x, y))
        elif ev == "up":
            self.grid_press(tid, None)

    # ---- the arc ----------------------------------------------------------------------------------

    def draw_arc(self, g, node):
        _, _, w, h = node.rect
        arc = self.arc()
        if not arc or not arc["plugged"]:
            g.text(w / 2, h / 2, "no arc yet" if self.alive else "norns isn't running", role="text_off", anchor="center")
            return
        cell = w / 4
        r = min(cell, h) * 0.38
        for ring in range(4):
            cx, cy = cell * ring + cell / 2, h / 2
            for led in range(64):
                lv = arc["level"][ring][led]
                v = int(36 + (255 - 36) * lv / 15) if lv else 36
                start = 90 - led * 360 / 64            # (led 0 at the top, clockwise; degrees counter-clockwise)
                g.arc(cx, cy, r, start - 360 / 64 * 0.8, 360 / 64 * 0.8,
                      color=zw.Color(f"#{v:02x}{v:02x}{int(v * 0.86):02x}", contrast=False), width=max(3, r * 0.16))

    # ---- the panel --------------------------------------------------------------------------------

    def build(self):
        self.ensure_virtuals()
        tabs = zw.TabBar(VIEWS, bind="view", weight=6)
        if self.view == 1:
            sizes = zw.TabBar(GRID_SIZES, bind="grid_size", weight=3)
            return zw.Column(zw.Row(tabs, sizes, weight=1),
                             zw.Canvas(self.draw_grid, fps=30, gen=lambda: self.shm.frame(nshm.GRID),
                                       on_touch=self.grid_touched, key="grid", weight=9))
        if self.view == 2:
            rings = zw.Row(*(zw.Column(zw.Encoder(f"a{r}", label=f"RING {r + 1}", group="arc", weight=3),
                                       zw.Momentary(f"ap{r}", label="PUSH", latch=False, weight=1))
                             for r in range(4)), weight=4)
            return zw.Column(zw.Row(tabs, weight=1),
                             zw.Canvas(self.draw_arc, fps=30, gen=lambda: self.shm.frame(nshm.ARC), key="arc", weight=5),
                             rings)
        return zw.Column(zw.Row(tabs, weight=1), self.face(), )

    def face(self):
        def key(n):
            return zw.Momentary(f"k{n}", label=f"K{n}", latch=False, shape="round")

        def enc(n):
            return zw.Encoder(f"e{n}", label=f"E{n}", group="enc")

        return zw.Free(590, 400,
                       zw.Place(zw.DisplayList(self.screen, fps=30, fit="aspect", bg="background"), 39, 0, 512, 256),
                       zw.Place(key(1), 24, 270, 80, 80),
                       zw.Place(enc(1), 120, 262, 100, 100),
                       zw.Place(key(2), 262, 300, 80, 80),
                       zw.Place(key(3), 352, 300, 80, 80),
                       zw.Place(enc(2), 446, 300, 64, 64),
                       zw.Place(enc(3), 516, 300, 64, 64), weight=9)


zynthian_widget_norns = zw.export(Norns)
