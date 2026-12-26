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
"""norns' face: its screen (norns' display list from the shared memory it publishes itself in, replayed
into a canvas by zynthian_norns_dlist: sharp at any size), keys K1-K3
and encoders E1-E3, as a uniwidgets declaration (zynthian's Tk and Qt UIs from one file); and as
the norns window on a desktop has them, a virtual grid (GRID) and arc (ARC).

The keys and encoders are virtual controllers (zw.Virtual) that send norns' OSC through the engine
(/remote/key, /remote/enc): a touch presses a key while the finger holds it, a drag turns an
encoder, and zynthian's knobs turn E1-E3 (the encoder group). The screen is copied only when norns
drew a new one.

GRID: norns' virtual grid, plugged in by the engine while the tab shows (engine.want_device, renewed on
every tick: it lapses while the widget is hidden; a surface showing it keeps it), its lights from the
shared memory's GRID block, every finger pressing its own
key (SN_GRID_KEY; a finger moved onto another key lets go of the first). 64 / 128 / 256 pick its size.
ARC: the virtual arc's four rings (the ARC block), turned by the encoders below them, which
zynthian's four knobs turn too (SN_ARC_ENC, one ring light a detent), pushed by PUSH (SN_ARC_KEY).
CROW: norns' virtual crow, plugged in while the tab shows (SN_CROW_PLUG): its inputs' and outputs'
voltages over the last 2 s and now (the CROW block), the inputs set by IN 1 / IN 2 (SN_CROW_IN,
volts kept across unplugs) and 0 V.
X/Y: the pad that turns up to three of the script's parameters with X (slots X1-X3) and three with
Y (Y1-Y3), each by its amount (SN_XY, SN_XY_MAP, SN_XY_DEPTH); the slots and the parameters to pick
from are the PARAMS block's (asked for again with SN_PARAMS when the tab shows).
"""

import uniwidgets as zw

from zyngine import zynthian_norns_shm as nshm
from zyngui import zynthian_norns_dlist as ndl

# remote_protocol.h's sn_control_t kinds (the engine sends them by UDP)
SN_GRID_KEY, SN_GRID_PLUG, SN_ARC_ENC, SN_ARC_KEY, SN_ARC_PLUG = 8, 9, 10, 11, 12
SN_PARAMS, SN_XY, SN_XY_MAP, SN_XY_DEPTH, SN_CROW_PLUG, SN_CROW_IN = 14, 16, 17, 19, 20, 21

API = (0, 8)

ENC_RANGE = 128                 # the encoders' virtual values wrap in 0..127: the change is the turn
ARC_TICKS = 16                  # an arc ring's ticks a detent (1024 to the turn: one of its 64 lights)
PLUG_S = 1.0                    # a plugged grid / arc is said again this often
VIEWS = ["SCREEN", "GRID", "ARC", "CROW", "X/Y"]
V_SCREEN, V_GRID, V_ARC, V_CROW, V_XY = range(5)
CROW_LO, CROW_HI = -5.0, 10.0           # crow's range, volts
CROW_ROWS = ["IN 1", "IN 2", "OUT 1", "OUT 2", "OUT 3", "OUT 4"]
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
        self.dlist = None           # (generation, decoded list) of the screen last read
        self.fonts = None           # the font folder registered (norns' resources)
        self.enc_last = [0, 0, 0]
        self.keys_down = set()
        self.arc_last = [0, 0, 0, 0]
        self.arc_pushed = set()
        self.grid_touch = {}        # touch id -> the grid key it holds (x, y)
        self.grid_wh = (1, 1)       # the grid canvas's size, for mapping touches
        self.plugged = None         # the device the shown tab wants ("grid", "arc", "crow"), None
        self.xy = [0.5, 0.5]        # the pad's dot, 0-1 (y from the bottom)
        self.xy_params = []         # [(index, name)] the pad's slots may move (the PARAMS block's P lines)
        self.params_frame = None
        self.follow_seen = None
        self.asked_params = False
        self.fixed = None           # the virtuals that don't depend on the script
        self.slot_virtuals = []
    def ensure_virtuals(self):
        """K1-K3, E1-E3, the arc's, crow's and the pad's controls as virtual controllers (once: the runtime
        is there after __init__); the pad's slots follow the script's parameters (xy_slots)"""
        if self.virtuals:
            return
        self.fixed = (
            [zw.Virtual(f"k{n}", value=0, lo=0, hi=1, integer=True, label=f"K{n}",
                        on_set=lambda v, n=n: self.key(n, v)) for n in (1, 2, 3)] +
            [zw.Virtual(f"e{n}", value=0, lo=0, hi=ENC_RANGE - 1, integer=True, step=1, label=f"E{n}",
                        on_set=lambda v, n=n: self.enc(n, v)) for n in (1, 2, 3)] +
            [zw.Virtual(f"a{r}", value=0, lo=0, hi=ENC_RANGE - 1, integer=True, step=1, label=f"RING {r + 1}",
                        on_set=lambda v, r=r: self.arc_enc(r, v)) for r in range(4)] +
            [zw.Virtual(f"ap{r}", value=0, lo=0, hi=1, integer=True, label=f"PUSH {r + 1}",
                        on_set=lambda v, r=r: self.arc_push(r, v)) for r in range(4)] +
            [zw.Virtual(f"cin{i}", value=0.0, lo=CROW_LO, hi=CROW_HI, step=0.05, label=f"IN {i}",
                        text=lambda v: f"{v:+.2f} V", on_set=lambda v, i=i: self.crow_in(i, v)) for i in (1, 2)] +
            [zw.Virtual("xy_x", value=0.5, label="X", on_set=lambda v: self.pad(0, v)),
             zw.Virtual("xy_y", value=0.5, label="Y", on_set=lambda v: self.pad(1, v))] +
            [zw.Virtual(f"xd{i}", value=0, lo=0, hi=100, integer=True, label=f"AMT {i}", unit="%",
                        on_set=lambda v, i=i: self.control(SN_XY_DEPTH, i, v)) for i in range(1, 7)])
        self.xy_slots()

    def xy_slots(self):
        """The pad's six slots as selectors of the script's parameters (new ones when the list changed)"""
        labels = ["-"] + [name for _i, name in self.xy_params]
        self.slot_virtuals = [zw.Virtual(f"xs{i}", value=0, lo=0, hi=len(labels) - 1, labels=labels,
                                         ticks=list(range(len(labels))), label=f"{'X' if i <= 3 else 'Y'}{(i - 1) % 3 + 1}",
                                         on_set=lambda v, i=i: self.xy_map(i, v)) for i in range(1, 7)]
        self.set_virtuals(list(self.fixed) + self.slot_virtuals)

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

    def crow_zero(self, i):
        v = self.virtual(f"cin{i}")
        if v is not None:
            v.update(value=0.0)
        self.crow_in(i, 0.0)

    def crow_in(self, i, v):
        self.control(SN_CROW_IN, i, round(v * 1000))

    def pad(self, axis, v):
        self.xy[axis] = min(1.0, max(0.0, float(v)))
        self.control(SN_XY, axis + 1, round(self.xy[axis] * 10000))
        self.invalidate("xy")

    def xy_map(self, slot, v):
        k = int(round(v))
        self.control(SN_XY_MAP, slot, self.xy_params[k - 1][0] if 0 < k <= len(self.xy_params) else 0)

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
        """The engine plugs the virtual device the shown tab wants (renewed on every tick: it lapses
        while the widget is hidden), and the other no more. The engine counts who wants a device (a
        surface showing the grid keeps it plugged)"""
        eng = self.engine()
        if eng is None or not hasattr(eng, "want_device"):
            return
        want = {V_GRID: "grid", V_ARC: "arc", V_CROW: "crow"}.get(self.view) if self.alive else None
        if want != self.plugged and self.plugged is not None:
            eng.want_device(self.plugged, ("widget", id(self)), False)
        self.plugged = want
        if want is not None:
            if want == "grid":
                eng.set_grid_size(self.grid_size + 1)
            eng.want_device(want, ("widget", id(self)), True, ttl=PLUG_S * 3)

    def tick(self, now):
        self.ensure_virtuals()
        n = getattr(self.engine(), "instance", 0) or 0
        if n != self.shm.instance:                  # (this chain's norns: its own shared memory file)
            self.shm.close()
            self.shm = nshm.NornsShm(instance=n)
            self.dlist, self.alive = None, False
        alive, restarted = self.shm.attach()
        if restarted:
            self.release_keys()
        if alive != self.alive:
            self.alive = alive
            self.invalidate()
        if alive:
            self.shm.show()         # (norns publishes the screen at its rate only while it moves)
        self.plug(now)
        if alive:
            self.follow_pad()
            if self.view == V_GRID:
                self.shm.read_labels()          # (a stat; read again only when the file changed)
            if self.view == V_XY:
                if not self.asked_params:
                    self.asked_params = True
                    self.control(SN_PARAMS, 0, 0)       # (norns writes the slots and parameters again)
                self.read_slots()
            else:
                self.asked_params = False
            if self.view == V_CROW and self.shm.changed(nshm.CROW):
                self.crow_now = self.shm.read_crow()
                self.invalidate("crow")

    def read_slots(self):
        """The PARAMS block's parameters (P lines) and the pad's slots (X lines) and amounts (A lines)"""
        fr = self.shm.frame(nshm.PARAMS)
        if fr == self.params_frame:
            return
        p = self.shm.read_params()
        if p is None:
            return
        self.params_frame = fr
        params = [(i, name) for i, _knob, _group, name in p["params"]]
        if params != self.xy_params:
            self.xy_params = params
            self.xy_slots()
        index = {i: k + 1 for k, (i, _n) in enumerate(params)}
        for slot in range(1, 7):
            v = self.virtual(f"xs{slot}")
            if v is not None:
                v.update(value=index.get(p["xy"].get(slot, (0, ""))[0], 0))
            d = self.virtual(f"xd{slot}")
            if d is not None and slot in p["amounts"]:
                d.update(value=p["amounts"][slot])

    def follow_pad(self):
        """The pad's dot follows X / Y moved elsewhere (a mod's controller: the FOLLOW block's 16, 17)"""
        got = self.shm.read_follow() if self.shm.changed(nshm.FOLLOW) else None
        if got is None:
            return
        seq, value = got
        if self.follow_seen is not None:
            for axis, k in ((0, 16), (1, 17)):
                if seq[k] and seq[k] != self.follow_seen[k]:
                    self.xy[axis] = value[k] / 16383
                    v = self.virtual(("xy_x", "xy_y")[axis])
                    if v is not None:
                        v.update(value=self.xy[axis])
                    self.invalidate("xy")
        self.follow_seen = seq

    def screen_gen(self):
        """The screen canvas's generation: the display list's (it redraws when that moved)"""
        return self.shm.dlist_generation() if self.alive else None

    def screen(self):
        """The screen's display list (decoded), copied only when norns drew a new one; None without one"""
        if not self.alive:
            return None
        if self.fonts is None:
            home = self.shm.read_home()
            if home:
                self.fonts = f"{home}/norns/resources"        # (NORNS_HOME/norns: norns' share folder)
                ndl.register_fonts(self.fonts)
        gen = self.shm.dlist_generation()
        if gen is not None and (self.dlist is None or self.dlist[0] != gen):
            got = self.shm.read_dlist()
            if got is not None:
                try:
                    self.dlist = (got[0], ndl.decode(bytes(got[1])))
                except ndl.NdListError:
                    pass
        return self.dlist[1] if self.dlist else None

    def draw_screen(self, g, node):
        _, _, w, h = node.rect
        dl = self.screen()
        g.rect(0, 0, w, h, role="background")
        if dl is None:
            g.text(w / 2, h / 2, "norns is starting..." if not self.alive else "", role="text_off", anchor="center")
            return
        ndl.render(dl, g, w, h, fit="aspect")

    def grid(self):
        """The GRID block (cols, rows, intensity, level), or None"""
        return self.shm.read_grid() if self.alive else None

    def arc(self):
        return self.shm.read_arc() if self.alive else None

    # ---- the grid ---------------------------------------------------------------------------------

    @staticmethod
    def grid_geom(w, h, cols, rows, top=0.0):
        """Square keys filling w x h below a title band of ``top``: (x0, y0, pitch)"""
        pitch = min(w / cols, (h - top) / rows)
        return (w - pitch * cols) / 2, top + (h - top - pitch * rows) / 2, pitch

    def grid_labels(self, cols, rows):
        """The script's names of the keys (the grid_labels mod) for this grid's size, None"""
        lb = self.shm.labels
        return lb if lb is not None and lb["cols"] == cols and lb["rows"] == rows else None

    def grid_top(self, h, labels):
        """The title band's height: the labels' title (what the grid shows now), else none"""
        return h * 0.09 if labels is not None and labels["title"] else 0.0

    def draw_grid(self, g, node):
        _, _, w, h = node.rect
        self.grid_wh = (w, h)
        grid = self.grid()
        if not grid or grid["cols"] <= 0 or grid["rows"] <= 0:
            g.text(w / 2, h / 2, "no grid yet" if self.alive else "norns isn't running", role="text_off", anchor="center")
            return
        cols, rows = min(grid["cols"], 16), min(grid["rows"], 16)
        labels = self.grid_labels(cols, rows)
        top = self.grid_top(h, labels)
        x0, y0, p = self.grid_geom(w, h, cols, rows, top)
        if top:
            g.text(w / 2, top / 2, labels["title"], role="label", anchor="center", px=top * 0.6)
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
                name = labels["names"][y][x] if labels is not None else ""
                if name:
                    # (dark on a lit key, light on a dark one; as small as a 7-letter name needs)
                    ink = "#101010" if v > 140 else "#d8d8d0"
                    px = min(p * 0.26, p * 0.8 / max(3, len(name)) * 1.7)
                    g.text(x0 + x * p + p / 2, y0 + y * p + p / 2, name, color=zw.Color(ink, contrast=False),
                           anchor="center", px=px)
        for gx1, gy1, gx2, gy2, gname in (labels["groups"] if labels is not None else ()):
            # (a thin frame around the group's keys, its name on the bottom edge, on the background)
            fx, fy = x0 + gx1 * p + p * 0.03, y0 + gy1 * p + p * 0.03
            fw, fh = (gx2 - gx1 + 1) * p - p * 0.06, (gy2 - gy1 + 1) * p - p * 0.06
            g.rect(fx, fy, fw, fh, role=None, outline=zw.Color("#7a7a74", contrast=False),
                   width=max(1.0, p * 0.025), radius=p * 0.1)
            if gname:
                px = p * 0.17
                tw = len(gname) * px * 0.6 + px * 0.6
                g.rect(fx + fw / 2 - tw / 2, fy + fh - px * 0.6, tw, px * 1.2, role="background")
                g.text(fx + fw / 2, fy + fh, gname, color=zw.Color("#a8a8a0", contrast=False), anchor="center", px=px)

    def grid_key_at(self, x, y):
        grid = self.grid()
        if not grid or grid["cols"] <= 0 or grid["rows"] <= 0:
            return None
        cols, rows = min(grid["cols"], 16), min(grid["rows"], 16)
        top = self.grid_top(self.grid_wh[1], self.grid_labels(cols, rows))
        x0, y0, p = self.grid_geom(self.grid_wh[0], self.grid_wh[1], cols, rows, top)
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

    # ---- crow ---------------------------------------------------------------------------------------

    crow_now = None

    def draw_crow(self, g, node):
        _, _, w, h = node.rect
        crow = self.crow_now
        if not crow or not crow["plugged"]:
            g.text(w / 2, h / 2, "no crow yet" if self.alive else "norns isn't running", role="text_off", anchor="center")
            return
        rh = h / 6
        lw = w * 0.16
        sw = w - lw * 2

        def vy(v, top):
            return top + rh * 0.9 - (min(CROW_HI, max(CROW_LO, v)) - CROW_LO) / (CROW_HI - CROW_LO) * rh * 0.8

        for r, name in enumerate(CROW_ROWS):
            top = r * rh
            now = crow["ins"][r] if r < 2 else crow["outs"][r - 2]
            g.text(4, top + rh / 2, name, role="label", anchor="w")
            if r < 2 and crow["modes"][r]:
                g.text(4, top + rh * 0.82, crow["modes"][r], role="text_off", anchor="w", size=0.6)
            g.rect(lw, top + rh * 0.08, sw, rh * 0.84, role="panel")
            g.line(lw, vy(0, top), lw + sw, vy(0, top), role="grid")
            bins = crow["scope"][r]
            bw = sw / len(bins)
            for k, (lo, hi) in enumerate(bins):
                if hi < lo:
                    continue
                y0, y1 = vy(hi, top), vy(lo, top)
                g.rect(lw + k * bw, y0, max(1.0, bw), max(1.0, y1 - y0), role="accent" if r < 2 else "select")
            g.text(w - 4, top + rh / 2, f"{now:+.2f} V", role="value", anchor="e")

    # ---- the X/Y pad --------------------------------------------------------------------------------

    def pad_rect(self, w, h):
        side = min(w, h) - 8
        return (w - side) / 2, (h - side) / 2, side

    def draw_xy(self, g, node):
        _, _, w, h = node.rect
        self.xy_wh = (w, h)
        x0, y0, side = self.pad_rect(w, h)
        g.rect(x0, y0, side, side, role="panel", radius=6)
        for k in (0.25, 0.5, 0.75):
            g.line(x0 + side * k, y0, x0 + side * k, y0 + side, role="grid")
            g.line(x0, y0 + side * k, x0 + side, y0 + side * k, role="grid")
        cx, cy = x0 + side * self.xy[0], y0 + side * (1 - self.xy[1])
        g.ellipse(cx, cy, side * 0.035, side * 0.035, role="select")

    xy_wh = (1, 1)

    def xy_touched(self, ev, x, y, tid):
        if ev in ("down", "move") and tid == 0:
            x0, y0, side = self.pad_rect(*self.xy_wh)
            for axis, v in ((0, (x - x0) / side), (1, 1 - (y - y0) / side)):
                v = min(1.0, max(0.0, v))
                if abs(v - self.xy[axis]) > 1e-4:
                    self.virtual(("xy_x", "xy_y")[axis]).update(value=v)
                    self.pad(axis, v)

    # ---- the panel --------------------------------------------------------------------------------

    def build(self):
        self.ensure_virtuals()
        tabs = zw.TabBar(VIEWS, bind="view", weight=6)
        if self.view == V_GRID:
            sizes = zw.TabBar(GRID_SIZES, bind="grid_size", weight=3)
            return zw.Column(zw.Row(tabs, sizes, weight=1),
                             zw.Canvas(self.draw_grid, fps=30, gen=lambda: (self.shm.frame(nshm.GRID), self.shm.labels_seen),
                                       on_touch=self.grid_touched, key="grid", weight=9))
        if self.view == V_ARC:
            rings = zw.Row(*(zw.Column(zw.Encoder(f"a{r}", label=f"RING {r + 1}", group="arc", weight=3),
                                       zw.Momentary(f"ap{r}", label="PUSH", latch=False, weight=1))
                             for r in range(4)), weight=4)
            return zw.Column(zw.Row(tabs, weight=1),
                             zw.Canvas(self.draw_arc, fps=30, gen=lambda: self.shm.frame(nshm.ARC), key="arc", weight=5),
                             rings)
        if self.view == V_CROW:
            ins = zw.Row(*(zw.Column(zw.Fader(f"cin{i}", label=f"IN {i}", group="crow", weight=4),
                                     zw.Button("0 V", on_tap=lambda i=i: self.crow_zero(i), weight=1))
                           for i in (1, 2)), weight=2)
            return zw.Column(zw.Row(tabs, weight=1),
                             zw.Row(zw.Canvas(self.draw_crow, fps=20, key="crow", weight=5), ins, weight=9))
        if self.view == V_XY:
            slots = zw.Grid(*(zw.Row(zw.Stepper(f"xs{i}", wrap=True, weight=3), zw.Knob(f"xd{i}", label="AMT", weight=1))
                              for i in range(1, 7)), cols=1, weight=5)
            pad = zw.Column(zw.Canvas(self.draw_xy, fps=30, on_touch=self.xy_touched, key="xy", weight=6),
                            zw.Row(zw.Knob("xy_x", label="X", group="pad"), zw.Knob("xy_y", label="Y", group="pad"), weight=2),
                            weight=4)
            return zw.Column(zw.Row(tabs, weight=1), zw.Row(pad, slots, weight=9))
        return zw.Column(zw.Row(tabs, weight=1), self.face(), )

    def face(self):
        def key(n):
            return zw.Momentary(f"k{n}", label=f"K{n}", latch=False, shape="round")

        def enc(n):
            return zw.Encoder(f"e{n}", label=f"E{n}", group="enc")

        return zw.Free(590, 400,
                       zw.Place(zw.Canvas(self.draw_screen, fps=30, gen=self.screen_gen, key="screen"), 39, 0, 512, 256),
                       zw.Place(key(1), 24, 270, 80, 80),
                       zw.Place(enc(1), 120, 262, 100, 100),
                       zw.Place(key(2), 262, 300, 80, 80),
                       zw.Place(key(3), 352, 300, 80, 80),
                       zw.Place(enc(2), 446, 300, 64, 64),
                       zw.Place(enc(3), 516, 300, 64, 64), weight=9)


zynthian_widget_norns = zw.export(Norns)
