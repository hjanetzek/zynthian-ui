"""zyngui.zynthian_grid_placement: the Grid pages' control sets placed on a control surface's pads
and encoders (the JAM's full surface and strips, the Mk2; mirror and pack; Anton mk2 and Mini
pages; the navigation rows; paging 4 and 8)."""

from zyngui import zynthian_grid_placement as gp

JAM = gp.Surface(8, 8, 8)
STRIPS = gp.Surface(0, 0, 8)
MK2 = gp.Surface(4, 4, 8)


def screen_page(page, screens, paging=4, surface=None, mode=gp.MIRROR):
    """A screen page's sets: rows of 4, while 8 are paged two rows (the window)"""
    per = paging // 4
    return [gp.screen_set(page, range(r, min(r + per, screens)), surface=surface, mode=mode)
            for r in range(0, screens, per)]


def slot_sets(screens, paging=4, surface=None, mode=gp.MIRROR):
    """A slot of `screens` zynthian screens on 4 x 4 pages (4 screens a page)"""
    out = []
    for p, first in enumerate(range(0, screens, 4)):
        out += screen_page(p, min(4, screens - first), paging, surface, mode)
    return out


def test_frame_navigation_rows():
    f = gp.frame(JAM)
    assert (f.x, f.y, f.width, f.height) == (0, 1, 8, 6)
    assert f.page_row == [(x, 0) for x in range(8)] and f.section_row == [(x, 7) for x in range(8)]
    mini = gp.frame(JAM, mini=True)
    assert mini.button_row == [(x, 7) for x in range(4)] and mini.section_row == [(x, 7) for x in range(4, 8)]
    assert gp.frame(MK2) == gp.Frame(0, 0, 4, 4, [], [], [])
    assert gp.frame(STRIPS).width == 0


def test_mirror_jam_screen_page_paging_4():
    sets = slot_sets(14)
    pages = gp.host_pages(sets, JAM, gp.MIRROR)
    assert [len(p) for p in pages] == [4, 4, 4, 2], "a model page a host page"
    p = gp.place([sets[i] for i in pages[0]], JAM, gp.MIRROR, active=1)
    # rows 1-4 of the pads, columns 1-4 (a page of 4 columns: not centred)
    assert p.pads[0] == [(x, 1) for x in range(4)] and p.pads[3] == [(x, 4) for x in range(4)]
    # a set on one pad row, a strip under each pad: the strip under the pad
    assert p.slots[1] == [0, 1, 2, 3, None, None, None, None]


def test_mirror_jam_paging_8_two_rows_a_set():
    sets = slot_sets(14, paging=8)
    pages = gp.host_pages(sets, JAM, gp.MIRROR)
    assert [len(p) for p in pages] == [2, 2, 2, 1]
    p = gp.place([sets[i] for i in pages[0]], JAM, gp.MIRROR)
    assert p.pads[1][:5] == [(0, 3), (1, 3), (2, 3), (3, 3), (0, 4)]
    assert p.slots[0] == list(range(8)), "encoders 1-4 the upper row, 5-8 the lower"


def test_pack_jam_rows_of_8():
    """Paging 8 on the JAM's 8 columns: a window one pad row (its first screen in columns 1-4,
    the second in 5-8), each strip under its pad; 6 windows (12 screens) a host page, across the
    model's pages; a window of one screen (13 screens) 4 wide"""
    sets = slot_sets(14, paging=8, surface=JAM, mode=gp.PACK)
    pages = gp.host_pages(sets, JAM, gp.PACK)
    assert [len(p) for p in pages] == [6, 1]
    p = gp.place([sets[i] for i in pages[0]], JAM, gp.PACK)
    assert p.pads[0] == [(x, 1) for x in range(8)] and p.pads[1] == [(x, 2) for x in range(8)]
    assert [pads[0] for pads in p.pads] == [(0, y) for y in range(1, 7)]
    assert {s.page for s in (sets[i] for i in pages[0])} == {0, 1, 2}
    assert sets[1].model == [(2, c) for c in range(4)] + [(3, c) for c in range(4)]
    assert p.slots[1] == list(range(8)), "strips 1-4 the first screen, 5-8 the second"
    sets = slot_sets(13, paging=8, surface=JAM, mode=gp.PACK)
    p = gp.place([sets[i] for i in gp.host_pages(sets, JAM, gp.PACK)[1]], JAM, gp.PACK)
    assert p.pads[0] == [(x, 1) for x in range(4)] and p.slots[0][:5] == [0, 1, 2, 3, None]
    # mirror keeps the screen's page: the window 4 x 2
    assert gp.screen_set(0, [0, 1], surface=JAM, mode=gp.MIRROR).places[4] == (0, 1)
    # paging 4: rows of 4, two a pad row (the same pads as paging 8), 12 a host page; a strip
    # under each pad
    sets = slot_sets(14, surface=JAM, mode=gp.PACK)
    pages = gp.host_pages(sets, JAM, gp.PACK)
    assert [len(p) for p in pages] == [12, 2]
    p = gp.place([sets[i] for i in pages[0]], JAM, gp.PACK)
    assert p.pads[1] == [(x, 1) for x in range(4, 8)]
    assert p.slots[1] == [None] * 4 + [0, 1, 2, 3]


def test_mk2_mirror_and_pack():
    """The Mk2's 4 x 4: a screen page (mirror), 2 x 4 x 2 windows (pack: a window doesn't fit a
    row of 4; encoders 1-4 its upper row, 5-8 the lower); no navigation pads"""
    sets = slot_sets(6, paging=8, surface=MK2, mode=gp.PACK)
    assert [len(p) for p in gp.host_pages(sets, MK2, gp.MIRROR)] == [2, 1]
    assert [len(p) for p in gp.host_pages(sets, MK2, gp.PACK)] == [2, 1]
    p = gp.place(sets[:2], MK2, gp.PACK)
    assert p.pads[1][0] == (0, 2) and p.slots[1] == list(range(8))
    # a short screen page and the next page's window packed together
    short = screen_page(0, 2, paging=8)[:1] + [gp.screen_set(1, [0, 1])]
    assert gp.host_pages(short, MK2, gp.MIRROR) == [[0], [1]]
    assert gp.host_pages(short, MK2, gp.PACK) == [[0, 1]]
    # paging 4 on the Mk2 (4 pads, 8 encoders): reading order, encoders 1-4
    p = gp.place(slot_sets(4), MK2, gp.MIRROR)
    assert p.slots[2] == [0, 1, 2, 3, None, None, None, None]


def test_strips_no_pads():
    sets = slot_sets(6, paging=8)
    assert gp.host_pages(sets, STRIPS, gp.PACK) == [[0, 1], [2]], "nothing to pack: the model's pages"
    p = gp.place(sets[:2], STRIPS, gp.PACK)
    assert p.pads == [[None] * 8, [None] * 8] and p.slots[0] == list(range(8))


def test_anton_mk2_page():
    """An mk2 page's rows of 6: centred on the JAM's pads 2-7 and strips 2-7; on the Mk2 the
    rows from the active set's (as many as fit), encoders 2-7"""
    sets = [gp.native_set(0, r) for r in range(6)]
    p = gp.place(sets, JAM, gp.MIRROR)
    assert p.pads[0] == [(x, 1) for x in range(1, 7)] and p.pads[5][0] == (1, 6)
    assert p.slots[0] == [None, 0, 1, 2, 3, 4, 5, None]
    p = gp.place(sets, STRIPS, gp.MIRROR)
    assert p.slots[3] == [None, 0, 1, 2, 3, 4, 5, None]
    p = gp.place(sets, MK2, gp.MIRROR, active=4)
    assert p.pads[0][0] is None and p.pads[2][:5] == [(0, 0), (1, 0), (2, 0), (3, 0), None]
    assert p.pads[5][0] == (0, 3)
    assert p.slots[4] == [None, 0, 1, 2, 3, 4, 5, None]
    p = gp.place(sets, MK2, gp.MIRROR, active=1)
    assert p.pads[1][0] == (0, 0)


def test_mini_pages():
    """Mini pages: on the JAM a row of 8 each (6 a host page), the active one's context buttons in
    the section row's first 4 pads; on the Mk2 4 x 2 with its buttons below, one a host page"""
    sets = [gp.mini_set(p, JAM) for p in range(8)]
    assert gp.host_pages(sets, JAM, gp.PACK) == [list(range(6)), [6, 7]]
    p = gp.place(sets[:6], JAM, gp.MIRROR, active=2)
    assert p.pads[2] == [(x, 3) for x in range(8)] and p.slots[2] == list(range(8))
    assert p.buttons[2] == [(x, 7) for x in range(4)] and p.buttons[0] == [None] * 4
    assert p.frame.section_row == [(x, 7) for x in range(4, 8)]
    sets = [gp.mini_set(p, MK2) for p in range(3)]
    assert gp.host_pages(sets, MK2, gp.MIRROR) == [[0], [1], [2]]
    p = gp.place(sets[:1], MK2, gp.MIRROR)
    assert p.pads[0] == [(x, y) for y in range(2) for x in range(4)]
    assert p.buttons[0] == [(x, 2) for x in range(4)]
    assert p.slots[0] == list(range(8)), "pots 1-4 the upper row, 5-8 the lower"
    sets = [gp.mini_set(p, STRIPS) for p in range(8)]
    assert gp.host_pages(sets, STRIPS, gp.MIRROR) == [list(range(6)), [6, 7]]
    assert gp.place(sets[:6], STRIPS, gp.MIRROR).buttons[0] == [None] * 4


def test_nav_window():
    assert gp.nav_window(3, 1, 8) == [0, 1, 2]
    assert gp.nav_window(20, 9, 8) == list(range(8, 16))
    assert gp.nav_window(20, 17, 8) == [16, 17, 18, 19]
    assert gp.nav_window(5, 0, 0) == []
