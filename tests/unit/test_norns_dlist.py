"""norns' "ND" display lists (zyngui/zynthian_norns_dlist.py): decoding, the drawing items they make
(uniwidgets' Graphics, as a zw.Canvas draw callback gets it), fonts from a registered folder."""

import struct

import pytest

pytest.importorskip("uniwidgets")
from uniwidgets.core.draw import Graphics             # noqa: E402

from zyngui import zynthian_norns_dlist as ND          # noqa: E402


def op(code, payload=b""):
    payload += bytes(-len(payload) % 4)
    return struct.pack("<HHI", code, 0, len(payload)) + payload


def nd(*ops, flags=0, version=1):
    return struct.pack("<2sBBHHIHH", b"ND", version, 16, 128, 64, len(ops), flags, 0) + b"".join(ops)


def f(*v):
    return struct.pack("<%df" % len(v), *v)


def u(*v):
    return struct.pack("<%dI" % len(v), *v)


def kinds(g):
    return [it[0] for it in g.items]


def style(item):
    return dict(item[2])


def test_decode_header_ops_and_unknown_skipped():
    data = nd(op(ND.OP_CLEAR), op(ND.OP_LEVEL, u(15)), op(0x7F, b"abcd"), op(ND.OP_MOVE, f(1, 2)))
    dl = ND.decode(data)
    assert isinstance(dl, ND.NdList) and (dl.width, dl.height) == (128, 64)
    assert [o for o, _ in dl.ops] == [ND.OP_CLEAR, ND.OP_LEVEL, ND.OP_MOVE]


def test_version_refused():
    try:
        ND.decode(nd(version=2))
    except ND.NdListError:
        return
    raise AssertionError("version 2 decoded")


def test_rect_fill_and_stroke_scaled():
    data = nd(op(ND.OP_CLEAR), op(ND.OP_LEVEL, u(15)), op(ND.OP_RECT, f(10, 10, 20, 8)), op(ND.OP_FILL),
              op(ND.OP_LEVEL, u(5)), op(ND.OP_LINE_WIDTH, f(1)), op(ND.OP_MOVE, f(0.5, 40.5)),
              op(ND.OP_LINE, f(127.5, 40.5)), op(ND.OP_STROKE))
    g = Graphics(512, 256)
    ND.render(ND.decode(data), g, 512, 256)
    assert kinds(g) == ["rect", "polygon", "line"]       # (Graphics records polylines as "line")
    clear, poly, line = g.items
    assert style(clear)["color"] == "#000000"
    assert poly[1] == (40.0, 40.0, 120.0, 40.0, 120.0, 72.0, 40.0, 72.0) and style(poly)["color"] == "#ffffff"
    assert line[1] == (2.0, 162.0, 510.0, 162.0)
    assert style(line)["width"] == 4.0 and style(line)["color"] == ND.GREYS[5]


def test_matrix_and_arc_flattened():
    data = nd(op(ND.OP_MATRIX, f(1, 0, 0, 1, 64, 32)), op(ND.OP_LEVEL, u(10)),
              op(ND.OP_ARC, f(0, 0, 10, 0, 3.14159265)), op(ND.OP_STROKE))
    g = Graphics(128, 64)
    ND.render(ND.decode(data), g, 128, 64)
    pl = next(it for it in g.items if it[0] == "line")
    pts = pl[1]
    assert (round(pts[0]), round(pts[1])) == (74, 32) and (round(pts[-2]), round(pts[-1])) == (54, 32)
    assert len(pts) >= 8


def test_levels_from_a_palette():
    data = nd(op(ND.OP_LEVEL, u(3)), op(ND.OP_RECT, f(0, 0, 4, 4)), op(ND.OP_FILL))
    g = Graphics(128, 64)
    ND.render(ND.decode(data), g, 128, 64, levels={3: "#ff8000"})
    assert style(next(it for it in g.items if it[0] == "polygon"))["color"] == "#ff8000"


def test_mask_as_runs_of_pixels():
    alpha = bytes([0, 255, 255, 0,
                   255, 0, 0, 255])
    data = nd(op(ND.OP_LEVEL, u(15)), op(ND.OP_MASK, f(10, 20, 4, 2) + u(4, 2) + alpha))
    g = Graphics(256, 128)
    ND.render(ND.decode(data), g, 256, 128)
    rects = [it[1] for it in g.items if it[0] == "rect"]
    assert rects == [(22.0, 40.0, 26.0, 42.0), (20.0, 42.0, 22.0, 44.0), (26.0, 42.0, 28.0, 44.0)]   # (x0, y0, x1, y1)


def test_bitmap_as_image():
    px = bytes([0x10, 0x20, 0x30, 0xFF]) * 4
    data = nd(op(ND.OP_BITMAP, f(0, 0, 2, 2) + u(2, 2, 1) + px), flags=ND.FLAG_BITMAP)
    dl = ND.decode(data)
    assert dl.bitmap
    g = Graphics(128, 64)
    ND.render(dl, g, 128, 64)
    assert kinds(g) == ["rgb"]


def test_text_per_glyph_with_the_font_files_family(tmp_path, monkeypatch):
    monkeypatch.setattr(ND, "_load_qt_font", lambda path: None)   # (the fake font below is no font for Qt)
    fam = "Testface"
    name = fam.encode("utf-16-be")
    # a minimal sfnt with only a name table: one record, platform 3 (Windows), English, ID 1
    names = struct.pack(">HHH", 0, 1, 18) + struct.pack(">6H", 3, 1, 0x409, 1, len(name), 0) + name
    sfnt = struct.pack(">IHHHH", 0x00010000, 1, 16, 0, 0) + struct.pack(">4sIII", b"name", 0, 28, len(names)) + names
    (tmp_path / "test.ttf").write_bytes(sfnt)
    ND.register_fonts(str(tmp_path))
    glyphs = struct.pack("<Iff", 5, 2.0, 10.0) + struct.pack("<Iff", 6, 8.0, 10.0)
    text, fname = b"hi", b"test.ttf"
    data = nd(op(ND.OP_LEVEL, u(15)),
              op(ND.OP_TEXT, struct.pack("<fIIII", 8.0, 3, 2, len(text), len(fname)) + glyphs + text + fname))
    g = Graphics(256, 128)
    ND.render(ND.decode(data), g, 256, 128)
    texts = [it for it in g.items if it[0] == "text"]
    assert len(texts) == 2
    assert all(style(t).get("family") == fam for t in texts)
    assert ND.font_family("test.ttf") == fam


def test_integer_fit_puts_canvas_pixels_on_the_grid():
    """fit="integer": the largest whole-number scale, offsets on whole pixels (a norns pixel n x n node pixels:
    pixel fonts land on the grid); below 1 as "aspect\""""
    dl = ND.decode(nd())
    assert ND.fit_rect(dl, 470, 290, "integer") == (43.0, 49.0, 3.0, 3.0)      # (3.67 / 4.53 -> 3)
    assert ND.fit_rect(dl, 470, 290, "aspect")[2] == pytest.approx(470 / 128)
    assert ND.fit_rect(dl, 100, 40, "integer")[2] == pytest.approx(40 / 64)    # (below 1: as aspect)


class AaGraphics(Graphics):
    """A Graphics that takes norns' antialiasing (as zynqt.remote's QtG): records the aa it got"""
    supports_aa = True

    def __init__(self, *a):
        super().__init__(*a)
        self.aa = []

    def polygon(self, points, aa=True, **kw):
        self.aa.append(aa)
        return super().polygon(points, **kw)


def test_screen_aa_off_reaches_a_graphics_that_takes_it():
    """screen.aa(0) (OP_ANTIALIAS: cairo's NONE) -> aa=False on the following drawing calls of a g with
    supports_aa; a plain g gets no aa argument"""
    data = nd(op(ND.OP_LEVEL, u(15)), op(ND.OP_RECT, f(1, 1, 4, 4)), op(ND.OP_FILL),
              op(ND.OP_ANTIALIAS, u(ND.CAIRO_ANTIALIAS_NONE)), op(ND.OP_RECT, f(10, 1, 4, 4)), op(ND.OP_FILL))
    g = AaGraphics(256, 128)
    ND.render(ND.decode(data), g, 256, 128)
    assert g.aa == [True, False]
    plain = Graphics(256, 128)
    ND.render(ND.decode(data), plain, 256, 128)           # (no aa argument: no TypeError)
    assert kinds(plain).count("polygon") == 2


def test_integer_fit_snaps_masks_to_whole_pixels():
    """A glyph mask at a half pixel (as norns places them): at a whole-number scale on whole node pixels"""
    mask = struct.pack("<4f2I", 10.5, 20.5, 2, 1, 2, 1) + bytes([255, 255]) + bytes(2)
    data = nd(op(ND.OP_LEVEL, u(15)), op(ND.OP_MASK, mask))
    g = Graphics(384, 192)
    ND.render(ND.decode(data), g, 384, 192, fit="integer")
    [r] = [it for it in g.items if it[0] == "rect"]
    assert all(float(v).is_integer() for v in r[1])


def text_info(x, y, size, face, describes, width, height, text):
    t = text.encode()
    return struct.pack("<3f2I5fI", x, y, size, face, describes, 0.0, -height, width, height, width, len(t)) + t


class FitGraphics(Graphics):
    """A Graphics that takes fitted text and ARGB images (as zynqt.remote's QtG)"""
    supports_fit_width = True
    supports_argb = True

    def __init__(self, *a):
        super().__init__(*a)
        self.fitted, self.argb = [], []

    def text(self, x, y, s, fit_width=None, **kw):
        if fit_width:
            self.fitted.append((x, y, s, fit_width, kw.get("family")))
        return super().text(x, y, s, **kw)

    def image_argb(self, x, y, w, h, data, pw, ph):
        self.argb.append((x, y, w, h, pw, ph))


def test_text_info_draws_bitmap_font_text_in_the_given_family():
    """TEXT_INFO before a text MASK: with text_font the text is drawn from the info in that family, fitted to
    norns' measured width, and the MASK skipped; without text_font the MASK is drawn as before"""
    mask = struct.pack("<4f2I", 10, 13, 2, 1, 2, 1) + bytes([255, 255]) + bytes(2)
    data = nd(op(ND.OP_LEVEL, u(15)), op(ND.OP_TEXT_INFO, text_info(10, 20, 8, 0, ND.OP_MASK, 17, 7, "bLINE")),
              op(ND.OP_MASK, mask))
    dl = ND.decode(data)
    info = [f for o, f in dl.ops if o == ND.OP_TEXT_INFO][0]
    assert info[-1] == "bLINE" and info[4] == ND.OP_MASK
    g = FitGraphics(384, 192)
    ND.render(dl, g, 384, 192, fit="integer", text_font="Theme Sans")
    assert g.fitted == [(30.0, 60.0, "bLINE", 51.0, "Theme Sans")] and "rect" not in kinds(g)
    g2 = FitGraphics(384, 192)
    ND.render(dl, g2, 384, 192, fit="integer")
    assert g2.fitted == [] and "rect" in kinds(g2)


def test_image_at_its_place_in_user_coordinates_with_alpha():
    """IMAGE (display_png): user coordinates through the matrix, ARGB kept for a g that takes it"""
    img = struct.pack("<4f3I", 4, 2, 2, 2, 2, 2, 1) + bytes(16)
    data = nd(op(ND.OP_MATRIX, f(1, 0, 0, 1, 10, 20)), op(ND.OP_IMAGE, img))
    g = FitGraphics(384, 192)
    ND.render(ND.decode(data), g, 384, 192, fit="integer")
    assert g.argb == [(42, 66, 6, 6, 2, 2)]


def test_text_info_overrides_pixel_font_text_but_not_rotated_text():
    """A TEXT in one of norns' pixel fonts (norns.ttf: face 1) counts as a bitmap font; rotated text (a matrix
    that turns) is drawn as norns drew it"""
    glyphs = struct.pack("<Iff", 5, 2.0, 10.0)
    text, fname = b"b", b"norns.ttf"
    ttf = op(ND.OP_TEXT, struct.pack("<fIIII", 8.0, 0, 1, len(text), len(fname)) + glyphs + text + fname)
    data = nd(op(ND.OP_LEVEL, u(15)), op(ND.OP_TEXT_INFO, text_info(2, 10, 8, 0, ND.OP_TEXT, 4, 6, "b")), ttf)
    g = FitGraphics(384, 192)
    ND.render(ND.decode(data), g, 384, 192, fit="integer", text_font="Theme Sans")
    assert [t[2] for t in g.fitted] == ["b"] and len([it for it in g.items if it[0] == "text"]) == 1
    mask = struct.pack("<4f2I", 10, 13, 1, 2, 1, 2) + bytes([255, 255]) + bytes(2)
    turned = nd(op(ND.OP_MATRIX, f(0, -1, 1, 0, 0, 64)),
                op(ND.OP_TEXT_INFO, text_info(10, 20, 8, 0, ND.OP_MASK, 6, 7, "ov")), op(ND.OP_MASK, mask))
    g2 = FitGraphics(384, 192)
    ND.render(ND.decode(turned), g2, 384, 192, fit="integer", text_font="Theme Sans")
    assert g2.fitted == [] and "rect" in kinds(g2)


def test_rotated_text_turns_its_glyphs_for_a_g_that_can():
    """screen.rotate (a turning matrix): each glyph with the matrix's angle (supports_angle)"""
    class TurnGraphics(Graphics):
        supports_angle = True

        def __init__(self, *a):
            super().__init__(*a)
            self.angles = []

        def text(self, x, y, s, angle=0.0, **kw):
            self.angles.append(round(angle))
            return super().text(x, y, s, **kw)
    glyphs = struct.pack("<Iff", 5, 0.0, 0.0)
    text, fname = b"o", b"norns.ttf"
    data = nd(op(ND.OP_MATRIX, f(0, 1, -1, 0, 123, 12)),
              op(ND.OP_TEXT, struct.pack("<fIIII", 8.0, 0, 1, len(text), len(fname)) + glyphs + text + fname))
    g = TurnGraphics(384, 192)
    ND.render(ND.decode(data), g, 384, 192, fit="integer")
    assert g.angles == [90]


def test_a_closed_two_point_line_is_an_open_line_with_flat_ends():
    """bline's step bars: move, line, close, stroke (width 3): cairo's ends are flat (a bevel at the turn); drawn
    as an open line with butt caps, not a closed polyline whose joins overshoot or round"""
    data = nd(op(ND.OP_LEVEL, u(15)), op(ND.OP_LINE_WIDTH, f(3)), op(ND.OP_MOVE, f(10, 40)), op(ND.OP_LINE, f(10, 20)),
              op(ND.OP_CLOSE), op(ND.OP_STROKE))
    g = Graphics(384, 192)
    ND.render(ND.decode(data), g, 384, 192, fit="integer")
    [line] = [it for it in g.items if it[0] == "line"]
    assert line[1] == (30.0, 120.0, 30.0, 60.0) and style(line)["cap"] == "butt"
