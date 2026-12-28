# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: an engine's surface sections on the host's pages
#
# Copyright (C) 2026 Hannes Janetzek
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""An engine's surface sections (zynthian_engine.get_surface_sections) as host pages after its
processor's parameter pages (dbm_zynthian/host_page.py): a pads section (16 x 8 levels, a
virtual grid) in windows of the surface's pads, an encoders section (4 items, a virtual arc) as
fader cells on the strips; the gen diffing, the commands, surface_shown"""

import unittest

import zynstubs

zynstubs.install()

import test_host_page as hpt  # noqa: E402

M = hpt.M
FULL, STRIPS, MK2, SHOW_OFF = hpt.FULL, hpt.STRIPS, hpt.MK2, hpt.SHOW_OFF
show_line, pad, set_slots, cells = hpt.show_line, hpt.pad, hpt.set_slots, hpt.cells
LEVEL = M.HOST_CELL_LEVEL
NOTE = getattr(M, "HOST_CELL_NOTE", None)
WHITE = (255, 255, 255)


class SectionsEngine:
    """An engine with a pads section ("grid": columns x rows levels, hue None) and an encoders
    section ("arc": 4 rings), each a new dict when its gen moves; its callbacks recorded"""

    name = "SN/Sections"

    pads = None

    def __init__(self, columns=16, rows=8):
        self.columns, self.rows = columns, rows
        self.levels = [0] * (columns * rows)
        self.values = [0.0, 0.25, 0.5, 1.0]
        self.gen = 0
        self.presses, self.turns, self.pushes, self.shown = [], [], [], []
        self.calls = 0
        self.fail = False
        self.build()

    def build(self):
        self.grid = {"id": "grid", "name": "GRID", "kind": "pads", "columns": self.columns, "rows": self.rows,
                     "levels": list(self.levels), "hue": None, "gen": self.gen,
                     "press": lambda x, y, on: self.presses.append((x, y, on))}
        if self.pads:
            # (a pad mode: its name, a note per pad as norns' grid: x + 16 y)
            self.grid.update(pads=self.pads, notes=[x + 16 * y for y in range(self.rows) for x in range(self.columns)])
        self.arc = {"id": "arc", "name": "ARC", "kind": "encoders", "gen": self.gen, "items": [
            {"name": f"RING {i + 1}", "value": self.values[i],
             "turn": lambda delta, unit="detent", i=i: self.turns.append((i, delta, unit)),
             "push": lambda on, i=i: self.pushes.append((i, on))} for i in range(4)]}

    def changed(self):
        self.gen += 1
        self.build()

    def set_level(self, x, y, level):
        self.levels[y * self.columns + x] = level
        self.changed()

    def get_surface_sections(self, processor=None):
        self.calls += 1
        if self.fail:
            raise RuntimeError("broken")
        return [self.grid, self.arc]

    def surface_shown(self, processor, section_id, on):
        self.shown.append((section_id, on))


@unittest.skipUnless(hpt.grid_model_available(), f"no Grid model in {zynstubs.UI_DIR}")
class SurfaceSectionsTest(unittest.TestCase):

    run_commands = hpt.HostPagesTest.run_commands
    report = hpt.HostPagesTest.report

    def setUp(self):
        hpt.HostPagesTest.setUp(self)
        self.engine = SectionsEngine()
        self.state.synth.engine = self.engine
        self.commands = hpt.handler(self.state)
        self.fulls = []
        pages = self.commands.host_pages
        on_change = pages.on_change
        pages.on_change = lambda: (self.fulls.append(1), on_change())

    @property
    def pages(self):
        return self.commands.host_pages

    def names(self):
        return cells(self.seen, M.HOST_PAGE_NAME, 0, self.seen[M.HOST_PAGE_COUNT])

    def page(self, name, last=False):
        """The host page of that name shown (the core's page command), reported"""
        self.run_commands(f"int\thostpage\tpage/{'last' if last else 'first'}\t{self.names().index(name)}")
        self.report()
        self.assertEqual(self.seen[M.HOST_PAGE_SELECTED], self.names().index(name))
        return self.seen[M.HOST_PAGE_EPOCH]

    def cell(self, cell, epoch, *lines):
        hpt.MiniSectionTest.cell(self, cell, epoch, *lines)

    def level(self, cell):
        return self.seen.get(LEVEL | cell << 16)

    def test_pages_after_the_processors(self):
        """The grid's two 8 x 8 windows and the arc after Helm's pages, in Helm's section; nothing
        on the screen's side changes; the engine without sections (Reverb) as before"""
        self.run_commands(show_line(FULL))
        self.report()
        self.assertEqual(self.names(), ["Helm S0/S1/S2/S3", "Helm S4/S5/S6/S7", "Helm S8/S9/S10/S11", "Helm S12/S13",
                                        "Helm GRID x1-8", "Helm GRID x9-16", "Helm ARC", "Reverb Room", "Mixer"])
        self.assertEqual(self.seen[M.HOST_PAGE_SELECTED], 0, "the model's page shown")
        self.assertEqual(self.engine.shown, [])
        # The section's page row lists them
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 112, 8),
                         ["Helm S0/S1/S2/S3", "Helm S4/S5/S6/S7", "Helm S8/S9/S10/S11", "Helm S12/S13",
                          "Helm GRID x1-8", "Helm GRID x9-16", "Helm ARC", ""])
        self.assertEqual(self.level(0), -1, "a parameter cell: no level")
        # On the strips: no pads, no grid pages
        self.run_commands(SHOW_OFF, show_line(STRIPS))
        self.report()
        self.assertEqual(self.names()[4:6], ["Helm ARC", "Reverb Room"])

    def test_grid_windows(self):
        """A window's 64 pads on the whole surface (no navigation cells), momentary, white, its
        levels; a press goes to x, y of the whole grid"""
        for x in range(16):
            for y in range(8):
                self.engine.levels[y * 16 + x] = (x + y) % 16
        self.engine.changed()
        self.run_commands(show_line(FULL))
        self.report()
        epoch = self.page("Helm GRID x9-16")
        seen = self.seen
        self.assertEqual((seen[M.HOST_SET_COUNT], seen[M.HOST_SET_NAME], seen[M.HOST_PAGE_ROWS]), (1, "GRID x9-16", 1))
        self.assertEqual([pad(seen, c) for c in (0, 7, 8, 63)], [(0, 0), (7, 0), (0, 1), (7, 7)])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 0, 65), [4] * 64 + [0])
        self.assertEqual(set(cells(seen, M.HOST_CELL_COLOR, 0, 64)), {WHITE})
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 0, 2), [True, True])
        self.assertEqual([self.level(c) for c in (0, 1, 9, 63)], [8, 9, 10, (15 + 7) % 16])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 112, 16), [0] * 16, "no navigation cells")
        self.assertEqual(self.level(112), -1)
        self.assertEqual(set_slots(seen, 0), [-1] * 8, "no strips")
        self.cell(9, epoch, "down")
        self.cell(9, epoch, "up")
        self.assertEqual(self.engine.presses, [(9, 1, True), (9, 1, False)])
        # The left half: its own cells, a new epoch
        epoch2 = self.page("Helm GRID x1-8")
        self.assertNotEqual(epoch2, epoch)
        self.assertEqual(self.level(9), 2)
        self.cell(9, epoch2, "press")
        self.assertEqual(self.engine.presses[-2:], [(1, 1, True), (1, 1, False)])
        self.cell(9, epoch, "press")
        self.assertEqual(len(self.engine.presses), 4, "another epoch's press dropped")

    def test_hue_and_colors(self):
        """A hue colours every pad; a "colors" section its pads one by one, without a level"""
        self.engine.grid["hue"] = "#FF8000"
        self.run_commands(show_line(FULL))
        self.report()
        self.page("Helm GRID x1-8")
        self.assertEqual(self.seen[M.HOST_CELL_COLOR], (255, 128, 0))
        grid = dict(self.engine.grid, gen=99, hue=None, levels=None,
                    colors=[(i, 0, 255 - i) for i in range(128)])
        grid.pop("levels")
        self.engine.grid = grid
        self.report(full=False)
        self.assertEqual((self.seen[M.HOST_CELL_COLOR | 1 << 16], self.level(1)), ((1, 0, 254), -1))
        self.assertEqual(self.seen[M.HOST_CELL_COLOR | 8 << 16], (16, 0, 239), "row 2's first: 16")

    def test_gen_diffing(self):
        """The fast pass: nothing while the gen stays (even if the levels changed in place), the
        changed cells only once it moves; the other window's changes not reported; another shape:
        a full pass, the pages again"""
        self.run_commands(show_line(FULL))
        self.report()
        epoch = self.page("Helm GRID x1-8")
        self.fulls.clear()
        self.assertEqual(self.report(full=False), {})
        self.engine.grid["levels"][3] = 15         # (in place, the gen unchanged)
        self.assertEqual(self.report(full=False), {})
        self.engine.set_level(3, 2, 15)
        self.engine.levels[3] = 0
        self.engine.set_level(12, 0, 7)            # (the right half)
        self.assertEqual(self.report(full=False), {LEVEL | 19 << 16: 15})
        self.assertEqual(self.report(full=False), {})
        self.assertEqual(self.report(), {}, "the full pass: nothing new")
        self.assertEqual(self.fulls, [])
        # Another shape (16 x 16): a full pass, the quarters
        self.engine.rows = 16
        self.engine.levels = [0] * 256
        self.engine.changed()
        self.assertEqual(self.report(full=False), {})
        self.assertEqual(len(self.fulls), 1, "a full pass asked for")
        self.report()
        self.assertNotEqual(self.seen[M.HOST_PAGE_EPOCH], epoch)
        self.assertEqual(self.names()[4:8], ["Helm GRID x1-8 y1-8", "Helm GRID x9-16 y1-8", "Helm GRID x1-8 y9-16",
                                             "Helm GRID x9-16 y9-16"])
        self.assertEqual(self.seen[M.HOST_PAGE_SELECTED], 4, "the window at the same place")
        self.engine.set_level(9, 9, 5)
        self.page("Helm GRID x9-16 y9-16")
        self.assertEqual(self.level(9), 5)

    def test_arc(self):
        """Fader cells, a set of the 4 rings on the strips under their pads; values; turns with their
        unit; touch and a press push; another gen: the changed value only"""
        self.run_commands(show_line(FULL))
        self.report()
        epoch = self.page("Helm ARC")
        seen = self.seen
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 0, 5), ["RING 1", "RING 2", "RING 3", "RING 4", ""])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 0, 5), [1, 1, 1, 1, 0])
        self.assertEqual(cells(seen, M.HOST_CELL_VALUE, 0, 4), [0.0, 0.25, 0.5, 1.0])
        self.assertEqual([self.level(c) for c in range(4)], [-1] * 4)
        self.assertEqual(set_slots(seen, 0), [0, 1, 2, 3, -1, -1, -1, -1])
        self.assertEqual([pad(seen, c) for c in range(4)], [(x, 1) for x in range(4)])
        self.assertEqual(seen[M.HOST_SET_NAME], "ARC")
        self.assertEqual(seen[M.HOST_CELL_KIND | 112 << 16], 3, "the navigation cells")
        self.cell(1, epoch, "travel 5", "turn -2")
        self.assertEqual(self.engine.turns, [(1, 5, "travel"), (1, -2, "detent")])
        self.cell(2, epoch, "touch 1", "touch 0", "press")
        self.assertEqual(self.engine.pushes, [(2, True), (2, False), (2, True), (2, False)])
        self.cell(2, epoch, "reset")
        self.engine.values[3] = 0.5
        self.engine.changed()
        self.assertEqual(self.report(full=False), {M.HOST_CELL_VALUE | 3 << 16: 0.5})
        # A touch let go after the page changed reaches its ring
        self.cell(0, epoch, "touch 1")
        self.page("Helm GRID x1-8")
        self.cell(0, epoch, "touch 0")
        self.assertEqual(self.engine.pushes[-2:], [(0, True), (0, False)])

    def test_surface_shown(self):
        """On while the shown page holds a section, off when no more: another page, another
        section, zynthian's selection moving, show off, another chain, close"""
        shown = self.engine.shown
        self.run_commands(show_line(FULL))
        self.report()
        self.page("Helm GRID x1-8")
        self.assertEqual(shown, [("grid", True)])
        self.page("Helm GRID x9-16")
        self.assertEqual(shown, [("grid", True)], "the same section")
        self.page("Helm ARC")
        self.assertEqual(shown[1:], [("grid", False), ("arc", True)])
        self.page("Helm S4/S5/S6/S7")
        self.assertEqual(shown[3:], [("arc", False)])
        self.page("Helm GRID x1-8")
        self.run_commands("int\thostpage\tsection\t1")
        self.report()
        self.assertEqual(shown[4:], [("grid", True), ("grid", False)])
        self.assertEqual(self.names()[self.seen[M.HOST_PAGE_SELECTED]], "Reverb Room")
        # zynthian's screen selects another page of Helm: the surface follows
        self.page("Helm GRID x1-8")
        self.gd.shared_selection.request_page(1, 2)
        self.report()
        self.assertEqual(shown[6:], [("grid", True), ("grid", False)])
        self.assertEqual(self.names()[self.seen[M.HOST_PAGE_SELECTED]], "Helm S0/S1/S2/S3")
        # Show off; on again: shown again (the page kept)
        self.page("Helm ARC")
        self.run_commands(SHOW_OFF)
        self.assertEqual(shown[8:], [("arc", True), ("arc", False)])
        self.run_commands(show_line(FULL))
        self.report()
        self.assertEqual(shown[10:], [("arc", True)])
        # Another chain
        self.state.chain_manager.active_chain = self.state.chain_manager.chains[2]
        self.report()
        self.assertEqual(shown[11:], [("arc", False)])
        self.state.chain_manager.active_chain = self.state.chain_manager.chains[1]
        self.report()
        self.page("Helm GRID x1-8")
        self.pages.close()
        self.assertEqual(shown[12:], [("grid", True), ("grid", False)])

    def test_pad_held_at_show_off(self):
        """A pad held when the host pages hide: let go"""
        self.run_commands(show_line(FULL))
        self.report()
        epoch = self.page("Helm GRID x1-8")
        self.cell(5, epoch, "down")
        self.run_commands(SHOW_OFF)
        self.assertEqual(self.engine.presses, [(5, 0, True), (5, 0, False)])

    def test_stepping_into_and_out_of_the_sections(self):
        """The core's page stepping: from Helm's last page into the grid, on to Reverb; back
        (last) from Reverb to the arc"""
        self.run_commands(show_line(FULL))
        self.report()
        self.page("Helm S12/S13")
        self.page("Helm GRID x1-8")
        self.page("Reverb Room")
        self.assertEqual(self.engine.shown, [("grid", True), ("grid", False)])
        self.page("Helm ARC", last=True)
        self.assertEqual(self.seen[M.HOST_SECTION_SELECTED], 0)
        self.assertEqual(self.engine.shown[2:], [("arc", True)])

    def test_mk2_and_mapping_notice(self):
        """The Mk2's 4 x 4: eight windows; the mapping notice names the window"""
        from zyngine.ctrldev.dbm_zynthian import notify
        texts = []
        self.pages.notices = notify.Notices(send=lambda text, ms: texts.append(text), clock=lambda: 100.0 + len(texts))
        self.run_commands(show_line(MK2))
        self.report()
        windows = [f"Helm GRID x{x}-{x + 3} y{y}-{y + 3}" for y in (1, 5) for x in (1, 5, 9, 13)]
        self.assertEqual(self.names()[4:13], windows + ["Helm ARC"])
        self.page("Helm GRID x5-8 y5-8")
        self.assertEqual(texts[-1], "Encoders: Helm \u00b7 GRID x5-8 y5-8")
        self.cell(5, self.seen[M.HOST_PAGE_EPOCH], "down")
        self.assertEqual(self.engine.presses, [(5, 5, True)])

    def test_failing_engine(self):
        """An engine whose sections fail: logged, its pages as without them, the passes go on"""
        self.engine.fail = True
        self.run_commands(show_line(FULL))
        self.report()
        self.assertEqual(self.seen[M.HOST_PAGE_COUNT], 6)
        self.engine.fail = False
        self.report()
        self.assertEqual(self.seen[M.HOST_PAGE_COUNT], 9)
        self.page("Helm GRID x1-8")
        self.engine.fail = True
        self.engine.changed()
        self.report(full=False)
        self.report()
        self.assertEqual(self.seen[M.HOST_PAGE_COUNT], 6, "the sections gone")
        self.assertEqual(self.engine.shown, [("grid", True), ("grid", False)])


    # The pad mode (HostPageSurface's mode pads: a controller's pad mode, norns' grid)

    PADS_SURFACE = "8 8 0 palette 1 1 0 pads"    # the JAM's pads in the pad mode

    def note(self, cell):
        return self.seen.get(NOTE | cell << 16)

    @unittest.skipUnless(NOTE is not None, "drivenbymoss without HostCellNote")
    def test_pad_mode_shows_only_the_chains_pad_section(self):
        """The pad mode: the pad section's windows only (no other host pages, no navigation), the
        first shown at once and told to the engine; each pad's note; zynthian's selection moving
        within the chain keeps it; the controls mode again: the usual pages"""
        self.engine.pads = "norns test"
        self.engine.changed()
        self.run_commands(show_line(self.PADS_SURFACE))
        self.report()
        self.assertEqual(self.names(), ["Helm GRID x1-8", "Helm GRID x9-16"])
        self.assertEqual(self.seen[M.HOST_PAGE_SELECTED], 0)
        self.assertEqual(self.engine.shown, [("grid", True)])
        self.assertEqual([self.note(c) for c in (0, 9, 63)], [0, 17, 7 + 16 * 7])
        self.assertEqual(cells(self.seen, M.HOST_CELL_KIND, 112, 16), [0] * 16, "no navigation cells")
        self.page("Helm GRID x9-16")
        self.assertEqual(self.note(9), 9 + 16 * 1)
        self.run_commands(SHOW_OFF, show_line(FULL))
        self.report()
        self.assertIn("Helm S0/S1/S2/S3", self.names())
        self.assertEqual(self.engine.shown[-1], ("grid", False))

    @unittest.skipUnless(NOTE is not None, "drivenbymoss without the pad mode")
    def test_a_chain_without_a_pad_section_has_none(self):
        self.run_commands(show_line(self.PADS_SURFACE))
        self.report()
        self.assertEqual(self.seen.get(M.HOST_PAGE_COUNT, 0), 0)

    def test_the_pad_surface_name_of_a_chain(self):
        from zyngine.ctrldev.dbm_zynthian.host_page import pad_surface_name
        engine = SectionsEngine()
        proc = type("P", (), {"engine": engine})()
        chain = type("C", (), {"get_processors": lambda self: [proc]})()
        self.assertEqual(pad_surface_name(chain), "")
        engine.pads = "norns mlre"
        engine.changed()
        self.assertEqual(pad_surface_name(chain), "norns mlre")


if __name__ == "__main__":
    unittest.main()
