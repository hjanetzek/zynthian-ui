# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# norns' screen as a display list ("ND" format 1), for the norns widget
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
"""norns' screen as recorded by its Linux port (linux/display-list.md, "ND" format 1), decoded in
pure Python and replayed into a uniwidgets drawing (the `g` of a zw.Canvas draw callback), which
zynthian's Tk and Qt UIs both draw: zyngui/zynthian_widget_norns.py's screen.

decode(data) -> NdList: the header and the ops as (opcode, fields) tuples; unknown ops are skipped
by their length, an op running past the end ends the list, a version other than 1 is refused.

render(dl, g, w, h, levels=None, fit="stretch") replays it at w x h node pixels: cairo's model (a
pixel (x, y) is the square to (x + 1, y + 1); the matrix maps user coordinates to the 128 x 64
canvas), scaled to the node. Paths (curves and arcs flattened) are stroked as polylines and filled
as polygons in the level's colour; levels 0-15 are norns' greys, or the colours of `levels` (a list
or {level: colour}). Text (TTF faces) is drawn glyph by glyph at norns' pens in the font file's
family (register_fonts(): norns' resources; the Qt UI loads the files, Tk draws installed faces);
MASKs (norns' bitmap fonts) as runs of their pixels, so they stay sharp at any size; BITMAPs as
images. Blend modes other than over / source are drawn as over; antialiasing is the backend's, norns'
screen.aa(0) passed to one that takes it (supports_aa). fit="integer": a whole-number scale."""

import math
import os
import struct

FORMAT_VERSION = 1
FLAG_BITMAP = 1

OP_SAVE, OP_RESTORE, OP_MATRIX, OP_CLEAR, OP_LEVEL = 0x01, 0x02, 0x03, 0x04, 0x05
OP_LINE_WIDTH, OP_LINE_CAP, OP_LINE_JOIN, OP_MITER_LIMIT, OP_ANTIALIAS = 0x06, 0x07, 0x08, 0x09, 0x0A
CAIRO_ANTIALIAS_NONE = 1            # (OP_ANTIALIAS: cairo's antialias mode; screen.aa(0) sets NONE)
CAPS = {0: "butt", 1: "round", 2: "projecting"}     # cairo's line caps as Tk's capstyle (uniwidgets' cap)
# norns' pixel fonts (drawn for whole pixels): at a whole-number scale (fit="integer") without antialiasing
PIXEL_FONTS = ("norns.ttf", "basis33.ttf", "liquid.ttf", "Particle.ttf")
OP_OPERATOR, OP_FONT = 0x0B, 0x0C
OP_MOVE, OP_LINE, OP_CURVE, OP_ARC, OP_RECT, OP_CLOSE = 0x10, 0x11, 0x12, 0x13, 0x14, 0x15
OP_STROKE, OP_FILL = 0x20, 0x21
OP_TEXT, OP_MASK, OP_TEXT_INFO, OP_BITMAP, OP_IMAGE = 0x30, 0x31, 0x32, 0x40, 0x41

OPERATOR_CLEAR = 0

_SHAPES = {OP_MATRIX: "<6f", OP_LEVEL: "<I", OP_LINE_WIDTH: "<f", OP_LINE_CAP: "<I", OP_LINE_JOIN: "<I",
           OP_MITER_LIMIT: "<f", OP_ANTIALIAS: "<I", OP_OPERATOR: "<I", OP_FONT: "<If",
           OP_MOVE: "<2f", OP_LINE: "<2f", OP_CURVE: "<6f", OP_ARC: "<5f", OP_RECT: "<4f"}
_SIZES = {op: struct.calcsize(f) for op, f in _SHAPES.items()}
_EMPTY = (OP_SAVE, OP_RESTORE, OP_CLEAR, OP_CLOSE, OP_STROKE, OP_FILL)
_TEXT_HEAD = "<fIIII"
_TEXT_SIZE = struct.calcsize(_TEXT_HEAD)
_MASK_HEAD = "<4f2I"
_MASK_SIZE = struct.calcsize(_MASK_HEAD)
_BITMAP_HEAD = "<4f3I"
_BITMAP_SIZE = struct.calcsize(_BITMAP_HEAD)
# TEXT_INFO (norns-ease display-list.md "Text"), right before each TEXT and text MASK: pen x, y, size, face
# (0-based), the op it describes, cairo's extents (x/y bearing, width, height, x advance), the text
_TEXT_INFO_HEAD = "<3f2I5fI"
_TEXT_INFO_SIZE = struct.calcsize(_TEXT_INFO_HEAD)


class NdListError(ValueError):
    pass


class NdList:
    """A decoded list: width, height (the canvas), flags, ops [(opcode, fields tuple)], declared"""

    __slots__ = ("width", "height", "flags", "ops", "declared")

    def __init__(self, width, height, flags, ops, declared):
        self.width, self.height, self.flags, self.ops, self.declared = width, height, flags, ops, declared

    @property
    def bitmap(self):
        return bool(self.flags & FLAG_BITMAP)


def _finite(t):
    return tuple(0.0 if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))) else v for v in t)


def _read(fmt, size, data, at, length):
    if length >= size:
        return _finite(struct.unpack_from(fmt, data, at))
    return _finite(struct.unpack_from(fmt, bytes(data[at:at + length]) + bytes(size - length)))


def is_nd(data):
    return len(data) >= 2 and bytes(data[0:2]) == b"ND"


def decode(data):
    """The list in data (bytes-like) -> NdList"""
    mv = memoryview(data) if not isinstance(data, memoryview) else data
    n = len(mv)
    if n < 16 or bytes(mv[0:2]) != b"ND":
        raise NdListError("not a norns display list")
    version, hlen, width, height, count, flags = struct.unpack_from("<BBHHIH", mv, 2)
    if version != FORMAT_VERSION:
        raise NdListError(f"norns display list version {version} (this decoder: {FORMAT_VERSION})")
    at = max(hlen, 16)
    ops = []
    add = ops.append
    unpack = struct.unpack_from
    while at + 8 <= n:
        op, _f, length = unpack("<HHI", mv, at)
        at += 8
        if at + length > n:
            break                   # (runs past the end: the list ends)
        if op in _SHAPES:
            add((op, _read(_SHAPES[op], _SIZES[op], mv, at, length)))
        elif op in _EMPTY:
            add((op, ()))
        elif op == OP_TEXT and length >= _TEXT_SIZE:
            size, face, k, tlen, flen = unpack(_TEXT_HEAD, mv, at)
            p = at + _TEXT_SIZE
            if k * 12 + tlen + flen <= length - _TEXT_SIZE:
                glyphs = [_finite(unpack("<Iff", mv, p + 12 * i)) for i in range(k)]
                p += 12 * k
                text = bytes(mv[p:p + tlen]).decode("utf-8", "replace")
                p += tlen
                font = bytes(mv[p:p + flen]).split(b"\0", 1)[0].decode("utf-8", "replace")
                add((op, (_finite((size,))[0], face, glyphs, text, font)))
        elif op == OP_MASK and length >= _MASK_SIZE:
            head = _read(_MASK_HEAD, _MASK_SIZE, mv, at, length)
            pw, ph = head[4], head[5]
            if pw * ph <= length - _MASK_SIZE:
                add((op, head + (bytes(mv[at + _MASK_SIZE:at + _MASK_SIZE + pw * ph]),)))
        elif op == OP_TEXT_INFO and length >= _TEXT_INFO_SIZE:
            head = unpack(_TEXT_INFO_HEAD, mv, at)
            tlen = head[10]
            if tlen <= length - _TEXT_INFO_SIZE:
                text = bytes(mv[at + _TEXT_INFO_SIZE:at + _TEXT_INFO_SIZE + tlen]).decode("utf-8", "replace")
                add((op, _finite(head[:3]) + head[3:5] + _finite(head[5:10]) + (text,)))
        elif op in (OP_BITMAP, OP_IMAGE) and length >= _BITMAP_SIZE:
            head = _read(_BITMAP_HEAD, _BITMAP_SIZE, mv, at, length)
            pw, ph = head[4], head[5]
            if pw * ph * 4 <= length - _BITMAP_SIZE:
                add((op, head + (bytes(mv[at + _BITMAP_SIZE:at + _BITMAP_SIZE + pw * ph * 4]),)))
        # else: an op of a newer format (or one too short), skipped
        at += length
    return NdList(width, height, flags, ops, count)


# ---- fonts --------------------------------------------------------------------------------------

_font_dirs = []
_font_files = {}                    # file name -> (path, family) (None: unreadable)


def register_fonts(directory):
    """The folder of the font files a list names (norns' resources)"""
    if directory and directory not in _font_dirs and os.path.isdir(directory):
        _font_dirs.append(directory)


def font_family(name):
    """The family of a font file named in a list (looked for in the registered folders), or None;
    in the Qt UI the file is loaded into Qt's font database the first time"""
    if name in _font_files:
        got = _font_files[name]
        return got[1] if got else None
    for d in _font_dirs:
        path = os.path.join(d, os.path.basename(name))
        if os.path.isfile(path):
            fam = ttf_family(path)
            _font_files[name] = (path, fam) if fam else None
            if fam:
                _load_qt_font(path)
            return fam
    return None


def _load_qt_font(path):
    """Qt UI: the font file into Qt's font database, and uniwidgets' cache of the installed families
    made again, so its canvas draws the face (Tk: installed faces only, the theme's otherwise)"""
    import sys
    if "PySide6.QtGui" not in sys.modules:
        return
    try:
        from PySide6.QtGui import QFontDatabase, QGuiApplication
        if not isinstance(QGuiApplication.instance(), QGuiApplication):
            return                              # (no Qt UI here: Qt's font database needs a GUI application)
        QFontDatabase.addApplicationFont(path)
        model = sys.modules.get("uniwidgets.qt.model")
        if model is not None and hasattr(model, "_families"):
            model._families = None
    except Exception:
        pass


def ttf_family(path):
    """A TrueType / OpenType file's family name (name table, ID 1), or None"""
    try:
        with open(path, "rb") as fh:
            data = fh.read(1 << 20)
        num = struct.unpack_from(">H", data, 4)[0]
        for i in range(num):
            tag, _sum, off, _len = struct.unpack_from(">4sIII", data, 12 + 16 * i)
            if tag != b"name":
                continue
            _fmt, count, strings = struct.unpack_from(">HHH", data, off)
            best = None
            for j in range(count):
                pid, eid, lid, nid, ln, so = struct.unpack_from(">6H", data, off + 6 + 12 * j)
                if nid != 1:
                    continue
                raw = data[off + strings + so:off + strings + so + ln]
                if pid == 3 or (pid == 0):
                    name = raw.decode("utf-16-be", "replace")
                    if pid == 3 and lid == 0x409:
                        return name
                    best = best or name
                elif pid == 1 and best is None:
                    best = raw.decode("latin-1", "replace")
            return best
    except (OSError, struct.error, IndexError):
        return None
    return None


# ---- drawing ------------------------------------------------------------------------------------

GREYS = ["#%02x%02x%02x" % (((v * 255 + 7) // 15,) * 3) for v in range(16)]


def level_colours(levels=None):
    """16 colours for norns' levels: its greys, or those given (a list of 16, or {level: colour})"""
    out = list(GREYS)
    if isinstance(levels, dict):
        for k, v in levels.items():
            if isinstance(k, int) and 0 <= k < 16:
                out[k] = v
    elif levels:
        for k, v in enumerate(list(levels)[:16]):
            out[k] = v
    return out


def fit_rect(dl, w, h, fit="stretch"):
    """(x offset, y offset, x scale, y scale) of the list's canvas in w x h: "stretch" fills it, "aspect" keeps
    the aspect, "integer" a whole-number scale on whole pixels (a canvas pixel n x n node pixels: pixel fonts
    and lines land on the grid; "aspect" below 1)"""
    if dl.width <= 0 or dl.height <= 0:
        return 0.0, 0.0, 1.0, 1.0
    sx, sy = w / dl.width, h / dl.height
    if fit == "integer" and min(sx, sy) >= 1:
        s = float(math.floor(min(sx, sy)))
        return float((w - dl.width * s) // 2), float((h - dl.height * s) // 2), s, s
    if fit in ("aspect", "integer"):
        s = min(sx, sy)
        return (w - dl.width * s) / 2, (h - dl.height * s) / 2, s, s
    return 0.0, 0.0, sx, sy


def _curve(p0, p1, p2, p3, steps):
    out = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1 - t
        a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def _premul_to_rgb(px, pw, ph):
    """cairo's ARGB32 (premultiplied, little endian: B G R A) -> RGB888 over black"""
    a = bytes(px[:pw * ph * 4])
    rgb = bytearray(pw * ph * 3)
    rgb[0::3] = a[2::4]
    rgb[1::3] = a[1::4]
    rgb[2::3] = a[0::4]
    return bytes(rgb)


def render(dl, g, w, h, levels=None, fit="stretch", text_font=None):
    """Draws dl into Graphics g (node pixels, w x h). Returns the number of items added. norns' antialiasing
    (screen.aa: OP_ANTIALIAS, cairo's NONE off) goes to a g that says it takes it (supports_aa: aa=False on its
    text, polygon and polyline calls); others antialias as they do. text_font: a family for text norns drew
    with a bitmap font (a MASK its TEXT_INFO describes, or a TEXT in one of its PIXEL_FONTS), upright: drawn
    from the info in that family, stretched to norns' measured width (fit_width, for a g with
    supports_fit_width), the MASK / TEXT skipped; rotated text as norns drew it. IMAGEs (user
    coordinates, with their alpha for a g with supports_argb: image_argb) at their place"""
    n0 = len(g.items)
    skip_next = False
    aa_ok = getattr(g, "supports_aa", False)
    cols = level_colours(levels)
    ox, oy, sx, sy = fit_rect(dl, w, h, fit)
    s = (sx * sy) ** 0.5
    full = (ox, oy, dl.width * sx, dl.height * sy)
    g.clip(*full)
    st = {"level": 15, "lw": 1.0, "op": 2, "m": (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), "face": 1, "size": 8.0, "aa": True,
          "cap": 0}
    # (a g whose text takes an angle: rotated text turned; uniwidgets' Graphics from its API with angle)
    try:
        import inspect
        angle_ok = getattr(g, "supports_angle", False) or "angle" in inspect.signature(g.text).parameters
    except (TypeError, ValueError):
        angle_ok = False

    def aa():
        return {"aa": False} if aa_ok and not st["aa"] else {}
    stack = []
    subpaths = []                   # [[points], closed] in user coordinates
    cur = None                      # the current point (user)

    def dev(p):
        xx, yx, xy, yy, x0, y0 = st["m"]
        x, y = p
        return ox + (xx * x + xy * y + x0) * sx, oy + (yx * x + yy * y + y0) * sy

    def scale():
        xx, yx, xy, yy = st["m"][:4]
        return math.sqrt(abs(xx * yy - xy * yx)) or 1.0

    def colour():
        return "#000000" if st["op"] == OPERATOR_CLEAR else cols[max(0, min(15, st["level"]))]

    def start(p):
        subpaths.append([[p], False])

    def to(p):
        if not subpaths:
            start(p)
        else:
            subpaths[-1][0].append(p)

    ops = dl.ops
    for i, (op, f) in enumerate(ops):
        if skip_next:
            skip_next = False
            if op in (OP_TEXT, OP_MASK):
                continue
        if op == OP_MOVE:
            cur = (f[0], f[1])
            start(cur)
        elif op == OP_LINE:
            cur = (f[0], f[1])
            to(cur)
        elif op == OP_CURVE:
            if cur is None:
                cur = (f[0], f[1])
                start(cur)
            p1, p2, p3 = (f[0], f[1]), (f[2], f[3]), (f[4], f[5])
            steps = max(4, min(32, int((abs(p3[0] - cur[0]) + abs(p3[1] - cur[1])) * scale() * s / 6) + 4))
            for p in _curve(cur, p1, p2, p3, steps):
                to(p)
            cur = p3
        elif op == OP_ARC:
            x, y, r, a1, a2 = f
            while a2 < a1:
                a2 += 2 * math.pi
            first = (x + r * math.cos(a1), y + r * math.sin(a1))
            if cur is None:
                start(first)
            else:
                to(first)
            steps = max(2, min(64, int((a2 - a1) * r * scale() * s / 4) + 2))
            for i in range(1, steps + 1):
                a = a1 + (a2 - a1) * i / steps
                to((x + r * math.cos(a), y + r * math.sin(a)))
            cur = (x + r * math.cos(a2), y + r * math.sin(a2))
        elif op == OP_RECT:
            x, y, ww, hh = f
            subpaths.append([[(x, y), (x + ww, y), (x + ww, y + hh), (x, y + hh)], True])
            cur = (x, y)
            start(cur)
        elif op == OP_CLOSE:
            if subpaths:
                subpaths[-1][1] = True
                cur = subpaths[-1][0][0]
                start(cur)
        elif op == OP_STROKE or op == OP_FILL:
            c = colour()
            for pts, closed in subpaths:
                if op == OP_FILL:
                    if len(pts) >= 3:
                        flat = [v for p in pts for v in dev(p)]
                        g.polygon(flat, color=c, outline=None, **aa())
                elif len(pts) >= 2:
                    distinct = [p for k, p in enumerate(pts) if k == 0 or p != pts[k - 1]]
                    if closed and len(distinct) == 2:
                        # (a closed line of two points, bline's step bars: cairo turns at its ends with a
                        # bevel (miter past the limit), flat; round or miter joins overshoot: an open line)
                        seq, cap = distinct, CAPS[0]
                    else:
                        seq, cap = (pts + [pts[0]] if closed else pts), CAPS.get(st["cap"], "butt")
                    flat = [v for p in seq for v in dev(p)]
                    g.polyline(flat, color=c, width=max(1.0, st["lw"] * scale() * s), cap=cap, **aa())
            subpaths, cur = [], None
        elif op == OP_LEVEL:
            st["level"] = f[0]
        elif op == OP_LINE_WIDTH:
            st["lw"] = f[0]
        elif op == OP_LINE_CAP:
            st["cap"] = f[0]
        elif op == OP_OPERATOR:
            st["op"] = f[0]
        elif op == OP_MATRIX:
            st["m"] = f
        elif op == OP_FONT:
            st["face"], st["size"] = f
        elif op == OP_ANTIALIAS:
            st["aa"] = f[0] != CAIRO_ANTIALIAS_NONE
        elif op == OP_CLEAR:
            g.rect(full[0], full[1], full[2], full[3], color=cols[0])
            st["op"] = 2
        elif op == OP_SAVE:
            stack.append(dict(st))
        elif op == OP_RESTORE:
            if stack:
                st = stack.pop()
        elif op == OP_TEXT:
            size, _face, glyphs, text, font = f
            px = size * scale() * sy
            if px < 1 or not glyphs:
                continue
            family = font_family(font)
            c = colour()
            pixel = aa_ok and fit == "integer" and os.path.basename(font or "") in PIXEL_FONTS
            text_aa = {"aa": False} if aa_ok and (pixel or not st["aa"]) else {}
            # (rotated text, screen.rotate: each glyph turned with the matrix, for a g that turns text)
            turn = math.degrees(math.atan2(st["m"][1], st["m"][0]))
            if abs(turn) > 0.01 and angle_ok:
                text_aa = dict(text_aa, angle=turn)
            chars = [ch for ch in text if not ch.isspace()] if len(text) != len(glyphs) else list(text)
            if len(chars) == len(glyphs):
                for (_idx, gx, gy), ch in zip(glyphs, chars):
                    if not ch.isspace():
                        x, y = dev((gx, gy))
                        g.text(x, y, ch, color=c, anchor="baseline", px=px, family=family, **text_aa)
            else:                   # (glyphs and characters don't pair: the text from the first pen)
                x, y = dev((glyphs[0][1], glyphs[0][2]))
                g.text(x, y, text, color=c, anchor="baseline", px=px, family=family, **text_aa)
        elif op == OP_MASK:
            x, y, ww, hh, pw, ph, alpha = f
            if pw <= 0 or ph <= 0 or pw > 1024 or ph > 1024:
                continue
            c = colour()
            cw, ch = ww / pw * sx, hh / ph * sy
            # (a whole-number scale: the glyph on whole node pixels; norns places glyphs at half pixels,
            # which between node pixels blend into soft edges)
            snap = round if fit == "integer" else (lambda v: v)
            x0, y0 = snap(ox + x * sx), snap(oy + y * sy)
            for row in range(ph):
                line = alpha[row * pw:(row + 1) * pw]
                i = 0
                while i < pw:
                    if line[i] < 96:
                        i += 1
                        continue
                    j = i + 1
                    while j < pw and line[j] >= 96:
                        j += 1
                    g.rect(x0 + i * cw, y0 + row * ch, (j - i) * cw, ch, color=c)
                    i = j
        elif op == OP_TEXT_INFO:
            x, y, size, _face, describes, _xb, _yb, tw, th, _adv, text = f
            nxt = ops[i + 1] if i + 1 < len(ops) else (None, None)
            # (bitmap fonts: a MASK, or a TEXT in one of norns' pixel fonts; not rotated or skewed text)
            bitmap = describes == OP_MASK or (nxt[0] == OP_TEXT and os.path.basename(nxt[1][4] or "") in PIXEL_FONTS)
            upright = abs(st["m"][1]) < 1e-6 and abs(st["m"][2]) < 1e-6
            if (text_font and bitmap and upright and text.strip() and getattr(g, "supports_fit_width", False)
                    and tw > 0):
                px = max(th, size * 0.8) * scale() * sy
                dx, dy = dev((x, y))
                g.text(dx, dy, text, color=colour(), anchor="baseline", px=px, family=text_font,
                       fit_width=tw * scale() * sx, **aa())
                skip_next = True
        elif op == OP_IMAGE:
            x, y, ww, hh, pw, ph, fmt, px = f
            if fmt != 1 or pw <= 0 or ph <= 0 or pw > 4096 or ph > 4096:
                continue
            (x0, y0), (x1, y1) = dev((x, y)), dev((x + ww, y + hh))
            if fit == "integer":
                x0, y0, x1, y1 = round(x0), round(y0), round(x1), round(y1)
            if getattr(g, "supports_argb", False):
                g.image_argb(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0), bytes(px[:pw * ph * 4]), pw, ph)
            else:
                g.image_rgb(min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0), _premul_to_rgb(px, pw, ph), pw, ph)
        elif op == OP_BITMAP:
            x, y, ww, hh, pw, ph, fmt, px = f
            if fmt != 1 or pw <= 0 or ph <= 0 or pw > 4096 or ph > 4096:
                continue
            g.image_rgb(ox + x * sx, oy + y * sy, ww * sx, hh * sy, _premul_to_rgb(px, pw, ph), pw, ph)
        # LINE_JOIN, MITER_LIMIT: the backend's
    g.clip()
    return len(g.items) - n0


def to_logical(dl_size, w, h, x, y, fit="stretch"):
    """A node point (x, y) in the list's canvas coordinates"""
    lw, lh = dl_size

    class _D:
        width, height = lw, lh
    ox, oy, sx, sy = fit_rect(_D, w, h, fit)
    return (x - ox) / sx, (y - oy) / sy
