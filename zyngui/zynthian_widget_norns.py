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
"""norns' face: its screen (128 x 64, from the shared memory norns publishes itself in), keys K1-K3
and encoders E1-E3, as a uniwidgets declaration (zynthian's Tk and Qt UIs from one file).

The keys and encoders are virtual controllers (zw.Virtual) that send norns' OSC through the engine
(/remote/key, /remote/enc): a touch presses a key while the finger holds it, a drag turns an
encoder, and zynthian's knobs turn E1-E3 (the encoder group). The screen is copied only when norns
drew a new one, and norns copies it into the file at its full rate only while this widget shows it
(the reader word).
"""

import uniwidgets as zw

from zyngine import zynthian_norns_shm as nshm

API = (0, 8)

ENC_RANGE = 128                 # the encoders' virtual values wrap in 0..127: the change is the turn


def bgrx_to_rgb(px):
    """norns' pixels (u32 0xXXrrggbb: bytes b, g, r, x) as RGB888"""
    out = bytearray(len(px) // 4 * 3)
    out[0::3] = px[2::4]
    out[1::3] = px[1::4]
    out[2::3] = px[0::4]
    return bytes(out)


class Norns(zw.Widget):
    title = "norns"
    sidebar = False
    tick_hz = 10

    def __init__(self):
        self.shm = nshm.NornsShm()
        self.alive = False
        self.frame = None           # the screen frame last converted
        self.rgb = None
        self.seq = 0                # moves with every new picture (zw.Image redraws on it)
        self.enc_last = [0, 0, 0]
        self.keys_down = set()

    def ensure_virtuals(self):
        """K1-K3 and E1-E3 as virtual controllers (once: the runtime is there after __init__)"""
        if self.virtuals:
            return
        self.set_virtuals(
            [zw.Virtual(f"k{n}", value=0, lo=0, hi=1, integer=True, label=f"K{n}",
                        on_set=lambda v, n=n: self.key(n, v)) for n in (1, 2, 3)] +
            [zw.Virtual(f"e{n}", value=0, lo=0, hi=ENC_RANGE - 1, integer=True, step=1, label=f"E{n}",
                        on_set=lambda v, n=n: self.enc(n, v)) for n in (1, 2, 3)])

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

    def release_keys(self):
        for n in list(self.keys_down):
            self.key(n, 0)

    # ---- from norns -------------------------------------------------------------------------------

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

    def screen(self):
        """zw.Image's source: (rgb, 128, 64, seq), or None without a running norns"""
        if not self.alive:
            return None
        fr = self.shm.frame(nshm.SCREEN)
        if fr != self.frame or self.rgb is None:
            got = self.shm.read_screen()
            if got is not None:
                self.frame = fr
                self.rgb = bgrx_to_rgb(got[1])
                self.seq += 1
        return (self.rgb, nshm.SCREEN_W, nshm.SCREEN_H, self.seq) if self.rgb else None

    # ---- the panel --------------------------------------------------------------------------------

    def build(self):
        self.ensure_virtuals()

        def key(n):
            return zw.Momentary(f"k{n}", label=f"K{n}", latch=False, shape="round")

        def enc(n):
            return zw.Encoder(f"e{n}", label=f"E{n}", group="enc")

        return zw.Free(590, 440,
                       zw.Place(zw.Image(self.screen, fps=30, label="norns is starting..."), 39, 8, 512, 256),
                       zw.Place(key(1), 24, 290, 80, 80),
                       zw.Place(enc(1), 120, 280, 100, 100),
                       zw.Place(key(2), 262, 330, 80, 80),
                       zw.Place(key(3), 352, 330, 80, 80),
                       zw.Place(enc(2), 446, 330, 64, 64),
                       zw.Place(enc(3), 516, 330, 64, 64))


zynthian_widget_norns = zw.export(Norns)
