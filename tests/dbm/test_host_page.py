# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Control Device Driver
#
# DrivenByMoss on zynthian: chain control's grid as the host's pages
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

"""The host's pages (dbm_zynthian/host_page.py, doc/HOST_PAGE_PLAN.md §12) with zynthian-ui's
grid modules (this checkout or ``$ZYNTHIAN_UI_DIR`` must have them, else the tests are skipped):
the reports, the placement on the surface the core announces (HostPageSurface: pads, encoders;
HostCellPad, HostSetSlot), the commands with their epochs and the shared selection (with a fake
screen as its owner, or none), the handled commands, and end to end with the Maschine JAM in the
core as the reference host's tests (bindings/python/tests/test_host_page.py)."""

import logging
import sys
import tempfile
import unittest

import zynstubs

zynstubs.install()

import drivenbymoss  # noqa: E402
from dbm_host import Banks  # noqa: E402
from drivenbymoss import protocol  # noqa: E402

GRID_FILE = zynstubs.UI_DIR / "zyngui" / "zynthian_control_grid_data.py"
GRID_MODULE = "zyngui.zynthian_control_grid_data"
M = protocol.Msg
JAM = "72F32A83-A697-446B-9016-64AA3F9476E4"
# The surfaces (HostPageSurface: pads x, y, encoders, colour, value LEDs, touch, display columns)
# DEV-COMPAT(drivenbymoss<host-pad-mode cfa8055): the surface's mode token ("controls" / "pads") with
# the bindings that have it (HostSurfaceMode); once the package has it, always
MODE = " controls" if hasattr(protocol, "HostSurfaceMode") else ""
STRIPS = "0 0 8 palette 1 1 0" + MODE      # the JAM's host page strips
FULL = "8 8 8 palette 1 1 0" + MODE        # the JAM's full surface
MK2 = "4 4 8 palette 0 1 8" + MODE         # the Maschine Mk2's parameters mode
SHOW_OFF = "int\thostpage\tshow\t0"


def show_line(surface=STRIPS):
    """HostPageShow on and the surface after it (as the core sends them)"""
    return f"int\thostpage\tshow\t1\nstring\thostpage\tsurface\t{surface}"


def pad(seen, cell):
    """A cell's pad (x, y) from its HostCellPad (y << 8 | x), None"""
    value = seen.get(M.HOST_CELL_PAD | cell << 16, -1)
    return None if value < 0 else (value & 0xFF, value >> 8)


def set_slots(seen, s):
    """The cells on encoders 1-8 of set s (HostSetSlot, -1 none)"""
    return [seen.get(M.HOST_SET_SLOT | s << 16 | k << 32, -1) for k in range(8)]


def first_slot(page):
    """The slot (0-3) of a page's first controller, -1"""
    return next((i for i, z in enumerate(page.zctrls) if z is not None), -1)


def grid_available():
    from zyngine.zynthian_signal_manager import zynsigman
    return GRID_FILE.exists() and hasattr(zynsigman, "SS_GUI_CONTROL_GRID_PAGE")


class GridModule:
    """zyngui's grid module importable while a test runs (zynstubs' zyngui has no path: the
    other tests see a stock zynthian)"""

    # the Grid layout's model and the modules it imports (each test gets the fresh grid module)
    USERS = ("zyngui.zynthian_grid_model", "zyngui.zynthian_grid_placement", "zyngui.zynthian_modulation_ui")

    def __enter__(self):
        import zyngui
        self.path = str(GRID_FILE.parent)
        zyngui.__path__.append(self.path)
        sys.modules.pop(GRID_MODULE, None)
        for name in self.USERS:
            sys.modules.pop(name, None)
        import importlib
        self.gd = importlib.import_module(GRID_MODULE)
        self.gd.shared_selection = self.gd.SharedSelection()
        return self.gd

    def __exit__(self, *args):
        import zyngui
        zyngui.__path__.remove(self.path)
        sys.modules.pop(GRID_MODULE, None)
        for name in ("zynthian_control_grid_data",) + tuple(n.split(".")[1] for n in self.USERS):
            sys.modules.pop(f"zyngui.{name}", None)
            if hasattr(zyngui, name):
                delattr(zyngui, name)


def synth_state(screens=14):
    """zynstubs' project with a synth of 14 screens and an effect on the active chain (1)"""
    state = zynstubs.project()
    screens = [(f"S{i}", [f"p{i}0", f"mode{i}", f"toggle{i}", f"float{i}"]) for i in range(screens)]
    state.synth = state.add_processor(1, "Helm", screens)
    state.fx = state.add_processor(1, "Reverb", [("Room", ["steps0", "float0"])], type="Audio Effect")
    return state


def handler(state):
    from zyngine.ctrldev.dbm_zynthian.commands import ZynCommandHandler
    from zyngine.ctrldev.dbm_zynthian.model import ZynthianModel
    from zyngine.ctrldev.dbm_zynthian.reporter import ZynReporter
    model = ZynthianModel(state.chain_manager, palette=["#0000FF"], zynseq=None)
    banks = Banks.from_model_setup({"numTracks": 8, "numSends": 2})
    commands = ZynCommandHandler(model, banks, ZynReporter(model, banks))
    commands.configure()
    return commands


class FakeScreen:
    """Chain control's screen as the shared selection's owner: requests are queued (its GUI
    thread) until apply(), which selects and reports as the Qt screen does"""

    def __init__(self, gd, state):
        self.gd = gd
        self.state = state
        self.queue = []
        self.first_row = 0
        gd.shared_selection.set_owner(self)

    grid_layout = ""
    """The Grid layout shown ("grid": its row is shared, grid_row requests move it), "" none"""

    def grid_selection_request(self, *args):
        self.queue.append(args)

    def apply(self):
        gd = self.gd
        for kind, chain_id, page, slot, first_row in self.queue:
            chain = self.state.chain_manager.get_active_chain()
            if chain.chain_id != chain_id:
                continue
            if kind == "grid_row":
                # As chain control: its Grid model shows the row (and the row's screen), reported
                if self.grid_layout:
                    gd.shared_selection.report_grid_row(chain_id, slot, page, first_row, self.grid_layout)
                continue
            pages, _ = gd.chain_pages(chain, chain.get_processors(), chain.current_processor)
            if kind == "window" or not 0 <= page < len(pages):
                continue
            if kind == "page" or slot < 0:
                slot = first_slot(pages[page])
            # The screen (grid4x6, by rows) scrolls to show the selected page
            if page < self.first_row:
                self.first_row = page
            elif page >= self.first_row + 6:
                self.first_row = page - 5
            gd.shared_selection.report_page(chain_id, page, slot)
            gd.shared_selection.report_window(chain_id, self.first_row, 6, "grid4x6")
        self.queue.clear()


@unittest.skipUnless(grid_available(), f"no grid module in {zynstubs.UI_DIR} (zynthian-ui electra-grid)")
class HostPagesTest(unittest.TestCase):

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.grid = GridModule()
        self.gd = self.grid.__enter__()
        self.addCleanup(self.grid.__exit__)
        self.state = synth_state()
        self.commands = handler(self.state)

    def run_commands(self, *lines):
        if any("\tshow\t1" in line or "\tsurface\t" in line for line in lines):
            self.seen = {}      # the reporter forgets on show and surface: a dump
            self.sent = {}
        self.commands.process_commands(drivenbymoss.messages_from_text("\n".join(lines)))

    def report(self, full=True):
        """A pass: its reports (``out``); ``self.sent`` the reporter's last values (change-only,
        its forget), ``self.seen`` the core's (a counted list's items past a smaller count dropped,
        as the core's HostPage)"""
        from zyngine.ctrldev.dbm_zynthian.host_page import COUNTED
        reporter = self.commands.reporter
        out = {}
        seen = self.__dict__.setdefault("seen", {})
        sent = self.__dict__.setdefault("sent", {})

        def put(k, v):
            """change-only, as the reporter's put"""
            if k not in sent or sent[k] != v or type(sent[k]) is not type(v):
                sent[k] = seen[k] = out[k] = v
                items = COUNTED.get(k)
                if items is not None:
                    for key in [key for key in seen if (key & ~(0xFFFF << 16)) in items and key >> 16 & 0xFFFF >= v]:
                        del seen[key]
        pages = reporter.host_pages
        pages.collect_full(put, lambda k: sent.pop(k, None)) if full else pages.collect_fast(put)
        return out

    def test_declared_only_with_the_grid_module(self):
        from zyngine.ctrldev.dbm_zynthian.commands import HOST_PAGE_COMMANDS
        self.assertTrue(set(HOST_PAGE_COMMANDS) <= self.commands.handled_commands())
        self.grid.__exit__()
        self.addCleanup(self.grid.__enter__)       # (the cleanup leaves it again)
        stock = handler(self.state)
        self.assertFalse(set(HOST_PAGE_COMMANDS) & stock.handled_commands())
        self.assertIsNone(stock.host_pages)

    def test_reports_and_show(self):
        """Nothing while not shown; show on and the surface: the reports; change-only; the fast
        pass the changed values; off: nothing more"""
        self.assertEqual(self.report(), {}, "nothing while not shown")
        self.run_commands(show_line())
        out = self.report()
        self.assertEqual(out[M.HOST_PAGE_TITLE], "zynthian · Synth")
        # Helm's 14 screens on 4 pages of 4, the Reverb's, the mixer strip's; a set a screen
        self.assertEqual((out[M.HOST_PAGE_COLUMNS], out[M.HOST_PAGE_ROWS], out[M.HOST_PAGE_COUNT]), (8, 4, 6))
        self.assertEqual(self.report(), {}, "change-only")
        self.state.synth.controllers_dict["p10"].set_value(100)
        out = self.report(full=False)
        self.assertEqual(sorted(out), sorted([M.HOST_CELL_VALUE | 4 << 16, M.HOST_CELL_TEXT | 4 << 16]))
        self.run_commands(SHOW_OFF)
        self.state.synth.controllers_dict["p10"].set_value(10)
        self.assertEqual(self.report(full=False), {})

    def test_commands_without_a_screen(self):
        """No owner of the shared selection (the Tk UI): requests apply at once; a cell command of
        another epoch is dropped"""
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        synth = self.state.synth.controllers_dict
        self.run_commands(f"int\thostpage\tcell/3/turn/travel/fine/{epoch}\t127")
        self.assertAlmostEqual(synth["float0"].value, 0.6)
        self.run_commands("int\thostpage\tset\t2")
        self.assertEqual(self.gd.shared_selection.get(1).page, 2)
        self.run_commands("int\thostpage\tsection\t2")
        self.assertEqual(self.gd.shared_selection.get(1).page, 15)
        out = self.report()
        self.assertNotEqual(out[M.HOST_PAGE_EPOCH], epoch, "another host page: a new epoch")
        self.run_commands(f"int\thostpage\tcell/0/turn/detent/normal/{epoch}\t3")
        self.assertEqual(self.commands.host_pages.dropped, 1)

    def test_selection_through_the_screen(self):
        """With the screen as the owner: requests reach it, only its reports move the surface; a
        change on the screen is reported; another chain"""
        screen = FakeScreen(self.gd, self.state)
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        self.run_commands(f"int\thostpage\tcell/9/press/{epoch}\t1")     # S2's mode2
        self.assertEqual(screen.queue, [("cell", 1, 2, 1, 0)])
        screen.apply()
        self.report()
        self.assertEqual((self.seen[M.HOST_SET_SELECTED], self.seen[M.HOST_CELL_SELECTED]), (2, 9))
        # From the screen: another page and cell (S13, its float)
        self.gd.shared_selection.report_page(1, 13, 3)
        self.report()
        self.assertEqual((self.seen[M.HOST_PAGE_SELECTED], self.seen[M.HOST_SET_SELECTED], self.seen[M.HOST_CELL_SELECTED]),
                         (3, 1, 7))
        # Another chain
        self.state.chain_manager.active_chain = self.state.chain_manager.chains[2]
        out = self.report()
        self.assertEqual(out[M.HOST_PAGE_TITLE], "zynthian · Piano")
        self.assertEqual(out[M.HOST_CELL_NAME | 0], "level")

    def zctrl_chain(self):
        """The active chain with chain controller pages (zynthian-ui's zyngine.zynthian_zctrl_pages)"""
        from zyngine.zynthian_zctrl_pages import ZctrlPages
        chain = self.state.chain_manager.get_active_chain()
        for i, proc in enumerate(chain.get_processors()):
            proc.id = i + 1
        chain.zctrl_pages = ZctrlPages(chain)
        return chain

    def test_zctrl_pages_and_assign(self):
        """The chain controllers' pages (4 slots) are the first section, in a colour of their own;
        assign (HostPageCellAssign, the JAM's hold-a-row + touch-a-strip, slots 0-7) puts a
        cell's controller into slot n % 4 of page current + n // 4"""
        chain = self.zctrl_chain()
        self.run_commands(show_line())
        out = self.report()
        epoch = out[M.HOST_PAGE_EPOCH]
        self.assertEqual(out[M.HOST_SECTION_NAME], "Helm", "no chain controllers: no section")
        pages = self.commands.host_pages
        # No screen (the Tk UI): applied at once; the first page is created
        mode1 = self.state.synth.controllers_dict["mode1"]
        self.assertTrue(pages.assign(5, epoch, 2))                  # mode1 to slot 3
        self.assertEqual(chain.zctrl_pages.pages[0].slots[2], (1, "mode1"))
        self.report()
        self.assertEqual([self.seen[M.HOST_SECTION_NAME | s << 16] for s in range(self.seen[M.HOST_SECTION_COUNT])],
                         ["Chain", "Helm", "Reverb", "Mixer"])
        self.run_commands("int\thostpage\tsection\t0")
        out = self.report()
        new_epoch = out[M.HOST_PAGE_EPOCH]
        self.assertNotEqual(new_epoch, epoch, "the cells hold other controllers")
        self.assertEqual((self.seen[M.HOST_CELL_NAME | 2 << 16], self.seen[M.HOST_CELL_KIND | 3 << 16]), ("mode1", 0))
        # The chain's own controllers (chain controllers, mixer strip) in the chain's colour (its
        # MIDI channel's: gd.chain_rgb), their cells too; the processors keep theirs
        chain_color = self.gd.chain_rgb(chain)
        self.assertEqual(chain_color, self.gd._rgb(self.gd.chain_colors()[chain.midi_chan]))
        self.assertEqual((self.seen[M.HOST_SECTION_COLOR], self.seen[M.HOST_SET_COLOR]), (chain_color, chain_color))
        self.assertEqual(self.seen[M.HOST_CELL_COLOR | 2 << 16], chain_color)
        self.assertEqual(self.seen[M.HOST_SECTION_COLOR | 1 << 16], self.gd.section_color(0))
        self.assertEqual(self.seen[M.HOST_SECTION_COLOR | 2 << 16], self.gd.section_color(1))
        self.assertEqual(self.seen[M.HOST_SECTION_COLOR | 3 << 16], chain_color, "the mixer strip")
        # Another epoch: dropped; strips 5-8 go to the next page; -1 removes (an emptied
        # default-named last page goes)
        self.assertFalse(pages.assign(2, epoch, 0))
        self.assertTrue(pages.assign(2, new_epoch, 7))              # mode1 to slot 4 of page 2
        self.assertEqual(chain.zctrl_pages.pages[1].slots[3], (1, "mode1"))
        self.assertTrue(pages.assign(2, new_epoch, -1))
        self.assertEqual(chain.zctrl_pages.find(mode1), [])
        self.assertFalse(pages.assign(3, new_epoch, -1), "nothing to remove")
        self.assertFalse(pages.assign(2, new_epoch, 8), "no such slot")

    def test_zctrl_assign_goes_through_the_screen(self):
        """With the screen as the owner, an assignment is applied in its thread"""
        chain = self.zctrl_chain()
        calls = []
        screen = FakeScreen(self.gd, self.state)
        screen.grid_zctrl_request = lambda chain, call: calls.append((chain, call))
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        self.commands.host_pages.assign(0, epoch, 0)
        self.assertEqual(chain.zctrl_pages.pages, [], "not before the screen applies it")
        self.assertIs(calls[0][0], chain)
        calls[0][1]()
        self.assertEqual(chain.zctrl_pages.pages[0].slots[0], (1, "p00"))

    def test_show_and_navigation_bring_chain_control_to_the_front(self):
        """HostPageShow on: zynthian's screen opens chain control of the active chain, on the
        surface's page when it wasn't shown; navigation and presses bring it to the front;
        turns and HostPageShow off don't"""
        screen = FakeScreen(self.gd, self.state)
        log = []
        screen.grid_show_request = lambda chain: log.append(("show", chain))
        screen.grid_selection_request = lambda *args: log.append(args)
        self.run_commands(show_line())
        self.assertEqual(log, [("show", 1), ("page", 1, 0, -1, 0)], "opened on the surface's page")
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        log.clear()
        screen.shown = True
        self.run_commands(show_line())
        self.assertEqual(log, [("show", 1)], "shown: no page request")
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        log.clear()
        self.run_commands(f"int\thostpage\tcell/1/turn/{epoch}/0/0\t1")
        self.assertEqual(log, [], "a turn doesn't")
        self.run_commands("int\thostpage\tset\t3")
        self.assertEqual(log, [("show", 1), ("page", 1, 3, -1, 0)])
        log.clear()
        self.run_commands(f"int\thostpage\tcell/1/press/{epoch}\t1")
        self.assertEqual(log[0], ("show", 1))
        log.clear()
        self.run_commands(SHOW_OFF)
        self.assertEqual(log, [], "off: the screen stays")

    def test_device_page_selects_the_screens_page(self):
        """The core's device page (DeviceParameterPage, the JAM's < > in CONTROL: 8 parameters,
        two zynthian screens) selects chain control's page of its first screen, only while the
        screen is shown; the chain controllers' pages before it are counted"""
        screen = FakeScreen(self.gd, self.state)
        synth = self.state.synth
        self.run_commands("int\tdevice\tparameterPage\t1")
        self.assertEqual(synth.get_current_screen_index(), 2)
        self.assertEqual(screen.queue, [], "chain control not shown: nothing")
        screen.shown = True
        self.run_commands("int\tdevice\tparameterPage\t2")
        self.assertEqual(screen.queue, [("page", 1, 4, -1, 0)])
        chain = self.zctrl_chain()
        chain.zctrl_pages.add_page("Perform")
        screen.queue.clear()
        self.run_commands("int\tdevice\tparameterPage\t0")
        self.assertEqual(screen.queue, [("page", 1, 1, -1, 0)])
        self.assertEqual(self.commands.host_pages.show_processor_screen(synth, 99), False)

    def test_a_failing_chain_is_none(self):
        """An exception reading a chain's pages: reported as no page (exists false), logged once,
        the pass goes on; the chain's pages come back when they can be read"""
        self.run_commands(show_line())
        out = self.report()
        epoch = out[M.HOST_PAGE_EPOCH]
        chain = self.state.chain_manager.get_active_chain()
        processors = chain.get_processors

        def broken(*args, **kwargs):
            raise KeyError("zoom")
        chain.get_processors = broken
        gd_chain_page_items = self.gd.chain_page_items
        self.gd.chain_page_items = lambda *args: broken()
        try:
            out = self.report()
            self.assertEqual(out[M.HOST_PAGE_EXISTS], False)
            self.assertNotEqual(out[M.HOST_PAGE_EPOCH], epoch, "no cell of the old pages stays addressable")
            self.assertEqual(self.report(), {}, "the same, once")
            self.run_commands(f"int\thostpage\tcell/0/turn/detent/normal/{epoch}\t3")
            self.run_commands("int\thostpage\tset\t1")       # no pages: nothing, no exception
        finally:
            chain.get_processors = processors
            self.gd.chain_page_items = gd_chain_page_items
        out = self.report()
        self.assertEqual(out[M.HOST_PAGE_EXISTS], True)
        self.assertEqual(self.seen[M.HOST_CELL_NAME | 0], "p00")

    def test_a_failing_command_is_logged(self):
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        zctrl = self.state.synth.controllers_dict["p00"]

        def broken(*args, **kwargs):
            raise RuntimeError("zynmixer")
        zctrl.nudge = broken
        self.run_commands(f"int\thostpage\tcell/0/turn/detent/normal/{epoch}\t3")   # no exception
        self.run_commands("int\thostpage\tset\t1")
        self.assertEqual(self.gd.shared_selection.get(1).page, 1, "the next commands still work")


def grid_model_available():
    return grid_available() and (GRID_FILE.parent / "zynthian_grid_model.py").exists()


def cells(seen, key, first, count):
    return [seen.get(key | c << 16) for c in range(first, first + count)]


GRID_SHOW = show_line()      # the JAM's strips: encoders only
NATIVE_PAGES = [{"name": "Main", "controls": [
    {"control": 1, "name": "A0", "row": 0, "column": 0, "columns": 2, "rows": 1, "symbols": ["a0"], "color": "F45C51"},
    {"control": 2, "name": "A1", "row": 0, "column": 2, "symbols": ["a1"]},
    {"control": 3, "name": "PATTERN", "row": 1, "column": 0, "columns": 3, "rows": 2, "widget": True},
    {"control": 4, "name": "A2", "row": 1, "column": 4, "symbols": ["a2"]}],
    "groups": [{"name": "OSC", "color": "FFFFFF", "row": 0, "column": 0, "columns": 3, "rows": 1}]}]
NATIVE_WIDGETS = [{"control": 3, "name": "PATTERN", "symbols": ["a3"], "inputs": [{"potId": 7, "valueId": "value"}],
                   "cell": {"row": 2, "column": 1}, "span": {"columns": 3, "rows": 2}}]


@unittest.skipUnless(grid_model_available(), f"no Grid model in {zynstubs.UI_DIR}")
class NotifyTest(HostPagesTest):
    """The notifications on zynthian's screen (notify.py): what the strips control after every
    change, a touched / turned control's value (old → new), coalesced"""

    def setUp(self):
        super().setUp()
        from zyngine.ctrldev.dbm_zynthian import notify
        self.notify = notify
        self.sent_notices = []
        self.now = [100.0]
        pages = self.commands.host_pages
        pages.notices = notify.Notices(send=lambda text, ms: self.sent_notices.append((text, ms)),
                                       clock=lambda: self.now[0])

    def tick(self, s=1.0):
        self.now[0] += s

    def texts(self):
        out = [text for text, _ms in self.sent_notices]
        self.sent_notices.clear()
        return out

    def test_mapping_on_every_change(self):
        """Show, set, section, surface and chain changes: one notice each, none for values"""
        self.run_commands(show_line())
        self.report()
        self.assertEqual(self.texts(), ["Strips: Helm \u00b7 S0"])
        self.tick()
        self.report()
        self.state.synth.controllers_dict["p10"].set_value(100)
        self.report(full=False)
        self.assertEqual(self.texts(), [], "no notice for values")
        self.run_commands("int\thostpage\tset\t2")
        self.tick()
        self.report()
        self.assertEqual(self.texts(), ["Strips: Helm \u00b7 S2"])
        self.run_commands("int\thostpage\tsection\t1")
        self.tick()
        self.report()
        self.assertEqual(self.texts(), ["Strips: Reverb \u00b7 Room"])
        # The surface switch (show off, show on, the surface): again, under the surface's name
        self.run_commands(SHOW_OFF, show_line(FULL))
        self.tick()
        self.report()
        self.assertEqual(self.texts(), ["Surface: Reverb \u00b7 Room"])
        self.run_commands(SHOW_OFF, show_line(MK2))
        self.tick()
        self.report()
        self.assertEqual(self.texts(), ["Encoders: Reverb \u00b7 Room"])
        # Another chain
        self.state.chain_manager.active_chain = self.state.chain_manager.chains[2]
        self.tick()
        self.report()
        self.assertEqual(len(self.texts()), 1)
        self.assertEqual(self.sent_notices, [])

    def test_mapping_coalesced(self):
        """Rapid stepping: the latest set only"""
        self.run_commands(show_line())
        self.report()
        self.texts()
        self.tick(0.01)
        for s in (1, 2, 3):
            self.run_commands(f"int\thostpage\tset\t{s}")
            self.report()
            self.tick(0.01)
        self.assertEqual(self.texts(), [], "within MIN_INTERVAL of the last")
        self.tick()
        self.report(full=False)
        self.assertEqual(self.texts(), ["Strips: Helm \u00b7 S3"])

    def test_mapping_off(self):
        self.notify.MAPPING_NOTICES = False
        self.addCleanup(setattr, self.notify, "MAPPING_NOTICES", True)
        self.run_commands(show_line())
        self.report()
        self.assertEqual(self.texts(), [])

    def selector(self):
        """An eDrumSynth-like engine selector in mode0's place (cell 1)"""
        from zyngine.zynthian_controller import zynthian_controller
        synth = self.state.synth
        old = synth.controllers_dict.pop("mode0")
        z = zynthian_controller(old.engine, "engine", {"name": "Engine", "labels": ["Drum", "Snare", "Cymbal", "Hihat"],
                                                       "value": 0, "processor": synth})
        synth.controllers_dict["engine"] = z
        synth.ctrl_screens_dict["S0"][1] = z
        return z

    def test_touch_and_turn_a_selector(self):
        """Touch: its label; turning while held: "start → now", kept while held (HELD_MS);
        the release: shortly (RELEASE_MS)"""
        n = self.notify
        z = self.selector()
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        self.texts()
        self.tick()
        self.run_commands(f"int\thostpage\tcell/1/touch/{epoch}\t1")
        self.report(full=False)
        self.assertEqual(self.sent_notices, [("Helm \u00b7 Engine: Drum", n.HELD_MS)])
        self.texts()
        self.tick()
        self.run_commands(f"int\thostpage\tcell/1/turn/detent/normal/{epoch}\t1")
        self.report(full=False)
        self.assertEqual(z.get_value2label(), "Snare")
        self.assertEqual(self.sent_notices, [("Helm \u00b7 Engine: Drum \u2192 Snare", n.HELD_MS)])
        self.texts()
        self.tick()
        self.run_commands(f"int\thostpage\tcell/1/turn/detent/normal/{epoch}\t1")
        self.report(full=False)
        self.assertEqual(self.texts(), ["Helm \u00b7 Engine: Drum \u2192 Cymbal"], "from the touch's value")
        self.tick()
        self.run_commands(f"int\thostpage\tcell/1/touch/{epoch}\t0")
        self.report(full=False)
        self.assertEqual(self.sent_notices, [("Helm \u00b7 Engine: Drum \u2192 Cymbal", n.RELEASE_MS)])

    def test_turns_without_touch(self):
        """The Mk2 (no touch): turns closer than TURN_BURST share their start value, VALUE_MS;
        numbers as the screen shows them (gd.cell_value_text)"""
        n = self.notify
        self.run_commands(show_line(MK2))
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        self.texts()
        z = self.state.synth.controllers_dict["p00"]
        start = self.gd.cell_value_text(z)
        cell = next(c.id for c in self.commands.host_pages.g_cells if c.zctrl is z)
        for _ in range(3):
            self.tick(0.5)
            self.run_commands(f"int\thostpage\tcell/{cell}/turn/detent/normal/{epoch}\t1")
            self.report(full=False)
        now = self.gd.cell_value_text(z)
        self.assertNotEqual(start, now)
        self.assertEqual(self.sent_notices[-1], (f"Helm \u00b7 p00: {start} \u2192 {now}", n.VALUE_MS))
        self.texts()
        self.tick(n.TURN_BURST + 1)
        self.run_commands(f"int\thostpage\tcell/{cell}/turn/detent/normal/{epoch}\t1")
        self.report(full=False)
        self.assertEqual(self.texts(), [f"Helm \u00b7 p00: {now} \u2192 {self.gd.cell_value_text(z)}"], "a new burst")

    def test_value_notices_off_and_hidden_while_held(self):
        n = self.notify
        self.selector()
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        self.texts()
        self.tick()
        self.run_commands(f"int\thostpage\tcell/1/touch/{epoch}\t1")
        self.report(full=False)
        self.texts()
        # hidden while held: the held notice goes at once
        self.tick(0.01)
        self.run_commands(SHOW_OFF)
        self.tick()
        self.assertEqual(self.sent_notices, [("Helm \u00b7 Engine: Drum", n.RELEASE_MS)])
        self.texts()
        n.VALUE_NOTICES = False
        self.addCleanup(setattr, n, "VALUE_NOTICES", True)
        self.run_commands(show_line())
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        self.texts()
        self.tick()
        self.run_commands(f"int\thostpage\tcell/1/touch/{epoch}\t1", f"int\thostpage\tcell/1/turn/detent/normal/{epoch}\t1")
        self.report(full=False)
        self.assertEqual(self.texts(), [])


class GridModeTest(unittest.TestCase):
    """The Qt Grid layout's pages on the JAM's strips (no pads): a set a screen (paging 4) or the
    paging window, an mk2 page's row; the row shared with the Grid layout"""

    setUp = HostPagesTest.setUp
    run_commands = HostPagesTest.run_commands
    report = HostPagesTest.report

    def sel(self):
        """(PAGE_SELECTED, SET_SELECTED, PAGE_ROW, SECTION_SELECTED)"""
        self.report()
        return tuple(self.seen[k] for k in (M.HOST_PAGE_SELECTED, M.HOST_SET_SELECTED, M.HOST_PAGE_ROW, M.HOST_SECTION_SELECTED))

    def test_rows_of_screen_pages(self):
        """zynthian's screens unpacked as the screen's Grid: a screen a row of a 4 x 4 page
        (controller k in column k), a set a row with paging 4"""
        self.run_commands(GRID_SHOW)
        out = self.report()
        seen = self.seen
        self.assertEqual((out[M.HOST_PAGE_COLUMNS], out[M.HOST_PAGE_ROWS], out[M.HOST_PAGE_COUNT]), (8, 4, 6))
        self.assertEqual(cells(seen, M.HOST_PAGE_NAME, 0, 6),
                         ["Helm S0/S1/S2/S3", "Helm S4/S5/S6/S7", "Helm S8/S9/S10/S11", "Helm S12/S13", "Reverb Room", "Mixer"])
        self.assertEqual(cells(seen, M.HOST_SECTION_NAME, 0, seen[M.HOST_SECTION_COUNT]), ["Helm", "Reverb", "Mixer"])
        self.assertEqual(seen[M.HOST_SECTION_COLOR | 1 << 16], self.gd.section_color(1))
        # A set a row (paging 4): named after its screen, the processor's section and colour
        self.assertEqual(seen[M.HOST_SET_COUNT], 4)
        self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, 4), ["S0", "S1", "S2", "S3"])
        self.assertEqual((seen[M.HOST_SET_SECTION | 2 << 16], seen[M.HOST_SET_COLOR | 2 << 16]), (0, self.gd.section_color(0)))
        # Cells: set * 4 + column, their set the row; none after the sets; no pads (the strips),
        # encoders 1-4 a set's
        self.assertEqual((pad(seen, 0), set_slots(seen, 1)), (None, [4, 5, 6, 7, -1, -1, -1, -1]))
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 4, 4), ["p10", "mode1", "toggle1", "float1"])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 0, 4), [1, 2, 3, 1])
        self.assertEqual(cells(seen, M.HOST_CELL_SET, 0, 20), [r for r in range(4) for _ in range(4)] + [-1] * 4)
        self.assertEqual(seen[M.HOST_CELL_TEXT | 1 << 16], "saw")
        self.assertEqual(self.sel(), (0, 0, 0, 0))
        self.assertEqual(seen[M.HOST_CELL_SELECTED], 0)
        # The fast pass: a changed value and its text
        self.state.synth.controllers_dict["p10"].set_value(100)
        out = self.report(full=False)
        self.assertEqual(sorted(out), sorted([M.HOST_CELL_VALUE | 4 << 16, M.HOST_CELL_TEXT | 4 << 16]))
        # Helm S12/S13: two rows; Reverb's screen of 2 controllers: one row, its gaps empty and dark
        self.run_commands("int\thostpage\tpage/first\t3")
        self.report()
        self.assertEqual((self.seen[M.HOST_PAGE_ROWS], self.seen[M.HOST_SET_COUNT], self.seen[M.HOST_CELL_SET | 8 << 16]), (2, 2, -1))
        self.run_commands("int\thostpage\tpage/first\t4")
        self.report()
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 0, 4), ["steps0", "float0", "", ""])
        self.assertEqual((self.seen[M.HOST_CELL_KIND | 2 << 16], self.seen[M.HOST_CELL_ENABLED | 2 << 16],
                          self.seen[M.HOST_CELL_COLOR | 2 << 16], self.seen[M.HOST_CELL_SET | 2 << 16]), (0, False, (0, 0, 0), 0))
        self.run_commands("int\thostpage\tpage/first\t5")
        self.report()
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 0, 4), ["level", "balance", "mute", "solo"])

    def test_paging_8_sets_of_two_rows(self):
        """While a surface pages 8 (zynthian_ctrl_paging.announce), a set is the paging window:
        the two rows of a window's screens (as the screen's Grid lights them); the set stepping
        moves by the window, a cell's set the window of its row"""
        from zyngine import zynthian_ctrl_paging as paging
        owner = object()
        paging.announce(owner, 8)
        self.addCleanup(paging.withdraw, owner)
        self.run_commands(GRID_SHOW)
        seen = self.seen
        self.report()
        self.assertEqual((seen[M.HOST_PAGE_COLUMNS], seen[M.HOST_PAGE_ROWS], seen[M.HOST_SET_COUNT]), (8, 2, 2))
        self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, 2), ["S0 / S1", "S2 / S3"])
        self.assertEqual(set_slots(seen, 1), list(range(8, 16)), "encoders 1-4 the upper row, 5-8 the lower")
        self.assertEqual(cells(seen, M.HOST_CELL_SET, 0, 16), [0] * 8 + [1] * 8)
        selection = self.gd.shared_selection
        # The second set: its first row, the screen on its first screen
        self.run_commands("int\thostpage\tset\t1")
        self.assertEqual((self.sel(), selection.get(1).page), ((0, 1, 1, 0), 2))
        self.assertEqual(self.gd.shared_selection.get(1).page, 2)
        # A press in the lower row of the set: that row active, the set the same
        epoch = seen[M.HOST_PAGE_EPOCH]
        self.run_commands(f"int\thostpage\tcell/13/press/{epoch}\t1", f"int\thostpage\tcell/13/press/{epoch}\t0")
        self.assertEqual((self.sel(), self.seen[M.HOST_CELL_SELECTED], self.commands.host_pages.gm.row), ((0, 1, 1, 0), 13, 3))
        # Back from the first set: the previous page's last row (its last set); zynthian's
        # page changes elsewhere: the set follows
        self.run_commands("int\thostpage\tpage/last\t0")
        self.assertEqual(self.sel()[:3], (0, 1, 1))
        selection.report_page(1, 5, 0)
        self.assertEqual(self.sel(), (1, 0, 0, 0))
        # Helm S12/S13 one window, the Reverb (one screen) one set of one row
        self.run_commands("int\thostpage\tpage/first\t3")
        self.report()
        self.assertEqual((self.seen[M.HOST_SET_COUNT], cells(self.seen, M.HOST_CELL_SET, 0, 8)), (1, [0] * 8))
        self.run_commands("int\thostpage\tpage/first\t4")
        self.report()
        self.assertEqual(self.seen[M.HOST_SET_COUNT], 1)
        # Back to paging 4: a set a row again (the next full pass)
        paging.withdraw(owner)
        self.run_commands("int\thostpage\tpage/first\t1")
        self.report()
        self.assertEqual((self.seen[M.HOST_SET_COUNT], cells(self.seen, M.HOST_CELL_SET, 0, 16)), (4, [r for r in range(4) for _ in range(4)]))

    def native_processor(self):
        """A processor with an Anton source's native page (a control over 2 columns, a widget of
        3 x 2, a gap, a group) on the active chain, after Helm"""
        proc = self.state.add_processor(1, "Seq", [("Main", ["a0", "a1", "a2", "a3"])], type="MIDI Tool")
        chain = self.state.chain_manager.get_active_chain()
        chain.processors.remove(proc)
        chain.processors.insert(1, proc)
        calls = []
        proc.engine.get_anton_pages = lambda: [dict(p) for p in NATIVE_PAGES]
        proc.engine.get_anton_widgets = lambda: [dict(w) for w in NATIVE_WIDGETS]
        proc.engine.widget_pot = lambda control, pot, event, delta=0, fine=False, steps=None: \
            calls.append((control, pot, event, delta)) or True
        return proc, calls

    def test_native_pages_and_spanning_cells(self):
        proc, calls = self.native_processor()
        self.commands = handler(self.state)
        self.run_commands(GRID_SHOW, "int\thostpage\tsection\t1")
        out = self.report()
        seen = self.seen
        self.assertEqual(cells(seen, M.HOST_SECTION_NAME, 0, seen[M.HOST_SECTION_COUNT]), ["Helm", "Seq", "Reverb", "Mixer"])
        self.assertEqual(self.sel(), (4, 0, 0, 1))
        self.assertEqual(seen[M.HOST_PAGE_NAME | 4 << 16], "Seq Main")
        self.assertEqual(self.gd.shared_selection.get(1).page, 14, "the screen shows the row's zynthian page")
        # Spanning cells on their first column, the places they cover empty and dark
        names = cells(seen, M.HOST_CELL_NAME, 0, 18)
        self.assertEqual(names, ["A0", "", "A1", "", "", "", "PATTERN", "", "", "", "A2", "", "", "", "", "", "", ""])
        kinds = cells(seen, M.HOST_CELL_KIND, 0, 18)
        self.assertEqual(kinds, [1, 0, 1, 0, 0, 0, 5, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0])
        # A0 its own (page view) colour; the covered place dark; A1 (no own colour) its section's
        # in the theme's grid colours, as the screen's Grid draws it (accent(cell.colorIndex))
        a1 = next(c for c in self.commands.host_pages.gm.current_page.cells if c.name == "A1")
        self.assertEqual((seen[M.HOST_CELL_COLOR], seen[M.HOST_CELL_COLOR | 1 << 16], seen[M.HOST_CELL_COLOR | 2 << 16]),
                         ((0xF4, 0x5C, 0x51), (0, 0, 0), self.gd.section_color(a1.color_index)))
        self.assertEqual((seen[M.HOST_CELL_ENABLED | 6 << 16], seen[M.HOST_CELL_TEXT | 6 << 16]), (True, ""))
        # The sets: the rows with cells, the group's name, else the page's
        self.assertEqual(seen[M.HOST_SET_COUNT], 3)
        self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, 3), ["OSC", "Main", "Main"])
        # A turn of the control, of the widget (its knob 7), touch
        epoch = seen[M.HOST_PAGE_EPOCH]
        a0 = proc.controllers_dict["a0"]
        self.run_commands(f"int\thostpage\tcell/0/turn/detent/normal/{epoch}\t3")
        self.assertEqual(a0.value, 67)
        self.run_commands(f"int\thostpage\tcell/1/turn/detent/normal/{epoch}\t3")
        self.assertEqual(a0.value, 67, "a covered place: nothing")
        self.run_commands(f"int\thostpage\tcell/6/touch/{epoch}\t1", f"int\thostpage\tcell/6/turn/detent/normal/{epoch}\t2",
                          f"int\thostpage\tcell/6/turn/travel/normal/{epoch}\t127", f"int\thostpage\tcell/6/touch/{epoch}\t0")
        self.assertEqual(calls, [(3, 7, 1, 0), (3, 7, 2, 2), (3, 7, 2, 24), (3, 7, 3, 0)])

    def test_set_stepping_and_page_wrap(self):
        """HostPageSet selects a row; HostPagePage the page's first row, with end last its last
        (the main encoder stepping back over a page's first row); the screen shows each row's page"""
        self.run_commands(GRID_SHOW)
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        selection = self.gd.shared_selection
        self.run_commands("int\thostpage\tset\t3")
        self.assertEqual((self.sel(), selection.get(1).page), ((0, 3, 3, 0), 3))
        self.assertEqual(self.seen[M.HOST_PAGE_EPOCH], epoch, "the same page: the same epoch")
        self.run_commands("int\thostpage\tpage/first\t1")
        self.assertEqual((self.sel(), selection.get(1).page), ((1, 0, 0, 0), 4))
        self.assertNotEqual(self.seen[M.HOST_PAGE_EPOCH], epoch)
        self.run_commands("int\thostpage\tpage/last\t0")
        self.assertEqual((self.sel(), selection.get(1).page), ((0, 3, 3, 0), 3))
        self.run_commands("int\thostpage\tpage/last\t3")
        self.assertEqual((self.sel(), selection.get(1).page), ((3, 1, 1, 0), 13))
        self.run_commands("int\thostpage\tpage/first\t4")
        self.assertEqual((self.sel(), selection.get(1).page), ((4, 0, 0, 1), 14))
        self.run_commands("int\thostpage\tset\t1", "int\thostpage\tpage/first\t9", "int\thostpage\tsection\t7")
        self.assertEqual(self.sel(), (4, 0, 0, 1), "no such row, page or section: nothing")
        # zynthian's page changes (another layout on the screen): the row follows
        selection.report_page(1, 9, 0)
        self.assertEqual(self.sel(), (2, 1, 1, 0))

    def test_cell_commands(self):
        self.run_commands(GRID_SHOW)
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        synth = self.state.synth.controllers_dict
        self.run_commands(f"int\thostpage\tcell/0/turn/detent/normal/{epoch}\t3")
        self.assertEqual(synth["p00"].value, 67)
        self.run_commands(f"int\thostpage\tcell/1/turn/travel/normal/{epoch}\t70")
        self.assertEqual(synth["mode0"].get_value2label(), "square")
        self.run_commands(f"noArg\thostpage\tcell/0/reset/{epoch}")
        self.assertEqual(synth["p00"].value, 64)
        # A press: its row the active one, then by its kind (a toggle switches)
        self.run_commands(f"int\thostpage\tcell/6/press/{epoch}\t1", f"int\thostpage\tcell/6/press/{epoch}\t0")
        self.assertEqual((synth["toggle1"].get_value2label(), self.sel()[2]), ("on", 1))
        # A momentary controller is held while pressed
        held = []
        synth["p20"].is_momentary = True
        synth["p20"].press = held.append
        self.run_commands(f"int\thostpage\tcell/8/press/{epoch}\t1")
        self.assertEqual((held, self.sel()[2]), ([True], 2))
        self.run_commands(f"int\thostpage\tcell/8/press/{epoch}\t0")
        self.assertEqual(held, [True, False])
        # Another epoch: dropped
        self.run_commands(f"int\thostpage\tcell/0/turn/detent/normal/{epoch + 1}\t3")
        self.assertEqual((synth["p00"].value, self.commands.host_pages.dropped), (64, 1))

    def test_selected_cell_shared(self):
        """Without the Grid layout on the screen: a press selects its cell on the screen too (its
        page and slot), zynthian's selected cell is the selected one when the active row holds it"""
        self.run_commands(GRID_SHOW)
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        selection = self.gd.shared_selection
        # mode1 (row 1): its row, S1 and its slot 1 on the screen
        self.run_commands(f"int\thostpage\tcell/5/press/{epoch}\t1", f"int\thostpage\tcell/5/press/{epoch}\t0")
        self.assertEqual(selection.get(1)[1:3], (1, 1))
        self.assertEqual((self.sel()[2], self.seen[M.HOST_CELL_SELECTED]), (1, 5))
        # float1, the same row: the cell
        self.run_commands(f"int\thostpage\tcell/7/press/{epoch}\t1", f"int\thostpage\tcell/7/press/{epoch}\t0")
        self.assertEqual((selection.get(1)[1:3], self.sel()[2], self.seen[M.HOST_CELL_SELECTED]), ((1, 3), 1, 7))
        # The screen selects toggle2 (S2, slot 2): row 2, its third cell
        selection.report_page(1, 2, 2)
        self.assertEqual((self.sel()[2], self.seen[M.HOST_CELL_SELECTED]), (2, 10))
        selection.report_page(1, 2, 0)
        self.assertEqual((self.sel()[2], self.seen[M.HOST_CELL_SELECTED]), (2, 8))

    def test_row_shared_with_the_grid_layout(self):
        """With chain control showing the Grid layout, its row is the surface's: reported rows
        move the surface, the surface's selections are requests to it (grid_row)"""
        from zyngine.ctrldev.dbm_zynthian.bridge import change_signals
        from zyngine.zynthian_signal_manager import zynsigman
        self.assertIn(zynsigman.SS_GUI_CONTROL_GRID_ROW, [sub for _sig, sub, _trees in change_signals()])
        screen = FakeScreen(self.gd, self.state)
        screen.grid_layout = "grid44"
        selection = self.gd.shared_selection
        selection.report_grid_row(1, 0, 1, 2, "grid44")
        self.run_commands(GRID_SHOW)
        self.assertEqual(self.sel(), (1, 2, 2, 0))
        self.assertEqual(self.seen[M.HOST_CELL_NAME | 8 << 16], "p60")
        screen.queue.clear()
        self.run_commands("int\thostpage\tset\t3", "int\thostpage\tpage/last\t0")
        self.assertEqual(screen.queue, [("grid_row", 1, 1, 0, 3), ("grid_row", 1, 0, 0, 3)])
        self.assertEqual(self.sel(), (1, 2, 2, 0), "not before the screen applied it")
        screen.apply()
        self.assertEqual(self.sel(), (0, 3, 3, 0))
        # The screen moves its row
        selection.report_grid_row(1, 1, 0, 0, "grid44")
        self.assertEqual(self.sel(), (4, 0, 0, 1))
        # Another chain's row, another layout: the own row (following zynthian's page)
        selection.report_grid_row(1, -1, -1, -1, "")
        selection.report_page(1, 4, 0)
        self.assertEqual(self.sel(), (1, 0, 0, 0))
        screen.queue.clear()
        self.run_commands("int\thostpage\tset\t1")
        self.assertEqual(screen.queue, [("page", 1, 5, -1, 0)], "the screen shows the row's page")
        screen.apply()
        self.assertEqual(self.sel(), (1, 1, 1, 0))

    # The layout followed: the Grid's reported names

    def test_layout_switch_rebuilds(self):
        """Chain control's layout (shared_selection.grid_layout, its signal one of the bridge's): the
        Grid layout's reported name (gd.GRID_NAMES: grid44, grid44-mini with the Anton Pages option)
        is followed, a change rebuilds the host pages, a new epoch; another layout is the Grid's
        default name; without a report the configured layout"""
        import os
        from zyngine.ctrldev.dbm_zynthian.bridge import change_signals
        from zyngine.zynthian_signal_manager import zynsigman
        self.assertIn(zynsigman.SS_GUI_CONTROL_GRID_LAYOUT, [sub for _sig, sub, _trees in change_signals()])
        selection = self.gd.shared_selection
        pages = self.commands.host_pages
        saved = {k: os.environ.pop(k, None) for k in ("ZYNTHIAN_QT_CONTROL_LAYOUT", "ZYNTHIAN_QT_GRID_ANTON")}
        try:
            self.run_commands(GRID_SHOW)
            self.report()
            epoch = self.seen[M.HOST_PAGE_EPOCH]
            self.assertEqual(pages._layout, "grid44")
            os.environ["ZYNTHIAN_QT_CONTROL_LAYOUT"] = "grid"
            os.environ["ZYNTHIAN_QT_GRID_ANTON"] = "mini"
            self.report()
            self.assertEqual(pages._layout, "grid44-mini", "no screen's report: the configured layout")
            self.assertNotEqual(self.seen[M.HOST_PAGE_EPOCH], epoch)
            for layout, followed in (("grid44", "grid44"), ("grid44-mini", "grid44-mini"), ("v5", "grid44"),
                                     ("grid8x6", "grid44")):
                epoch, before = self.seen[M.HOST_PAGE_EPOCH], pages._layout
                selection.report_grid_layout(layout)
                self.report()
                self.assertEqual(pages._layout, followed, layout)
                self.assertEqual(self.seen[M.HOST_PAGE_EPOCH] != epoch, before != followed, layout)
                self.assertEqual((self.seen[M.HOST_PAGE_COLUMNS], self.seen[M.HOST_PAGE_COUNT]), (8, 6), "zynthian's screens either way")
            epoch = self.seen[M.HOST_PAGE_EPOCH]
            self.report()
            self.assertEqual(self.seen[M.HOST_PAGE_EPOCH], epoch, "the same layout: the same epoch")
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v

    def test_row_shared_with_either_grid_name(self):
        """Chain control's Grid with Anton Pages "Mini preferred" (grid44-mini): its row is shared as
        the grid44's; the shown layout is followed even before chain control's own layout report"""
        screen = FakeScreen(self.gd, self.state)
        screen.grid_layout = "grid44-mini"
        selection = self.gd.shared_selection
        selection.report_grid_row(1, 0, 3, 1, "grid44-mini")
        self.run_commands(GRID_SHOW)
        self.assertEqual(self.sel(), (3, 1, 1, 0))
        self.assertEqual((self.seen[M.HOST_PAGE_COLUMNS], self.seen[M.HOST_CELL_SELECTED]), (8, 4))
        self.assertEqual(self.seen[M.HOST_CELL_NAME | 4 << 16], "p130")
        screen.queue.clear()
        self.run_commands("int\thostpage\tset\t0", "int\thostpage\tpage/first\t1")
        self.assertEqual(screen.queue, [("grid_row", 1, 3, 0, 0), ("grid_row", 1, 1, 0, 0)])
        screen.apply()
        self.assertEqual(self.sel(), (1, 0, 0, 0))
        selection.report_grid_row(1, 0, 0, 2, "grid44")
        self.assertEqual(self.sel(), (0, 2, 2, 0))


MINI_FILE = zynstubs.UI_DIR / "tests" / "unit" / "data" / "anton" / "grid-test-mini-pages-native.json"
MINI_SECTION = 1        # the Mini source's slot: after Helm
MINI_PAGE = 4           # its first host page: after Helm's four (14 screens, 4 a page)


def anton_pages(copies=1, path=None):
    """anton-ctrl's Grid_Test_Mini (an Electra One Mini preset: Main, Upper, Lower, Empty) through
    the Anton engine's own functions (zynthian_engine_anton; its wrapper zynlibs.anton stubbed
    while it is imported): (params, screens, widgets, native pages); copies > 1: the pages again,
    named "<name> <n>" (more Mini pages than a host page holds)"""
    import copy
    import importlib
    import json
    import types
    saved = {name: sys.modules.get(name) for name in ("zynlibs.anton", "zynlibs.anton.anton",
                                                      "zyngine.zynthian_anton_runtime", "zyngine.zynthian_engine_anton")}
    pkg, lib = types.ModuleType("zynlibs.anton"), types.ModuleType("zynlibs.anton.anton")

    class AntonError(Exception):
        pass
    lib.__getattr__ = lambda name: AntonError if name == "AntonError" else 0
    pkg.anton = lib
    sys.modules.update({"zynlibs.anton": pkg, "zynlibs.anton.anton": lib})
    try:
        ee = importlib.import_module("zyngine.zynthian_engine_anton")
        pages = json.loads((path or MINI_FILE).read_text())
        params, screens = ee.params_from_pages(pages)
        widgets = ee.widgets_from_pages(pages, params)
        native = ee.native_pages(pages, params, widgets)
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    for n in range(2, copies + 1):
        for np in native[:4]:
            np = copy.deepcopy(np)
            np["name"] = f"{np['name']} {n}"
            native.append(np)
    return params, screens, widgets, native


class MiniEngine(zynstubs.FakeEngine):
    """The Mini source's zctrls' engine: a momentary pad's presses recorded"""

    def __init__(self):
        super().__init__()
        self.presses = []

    def send_controller_press(self, zctrl, on):
        self.presses.append((zctrl.symbol, on))


def mini_processor(state, copies=1, path=None):
    """A Lua source with Grid_Test_Mini on the active chain after Helm: its zctrls with the
    recording's options, its engine's native pages, widgets, pushes (switch_control) and widget
    knobs (widget_pot) recorded"""
    from zyngine.zynthian_controller import zynthian_controller
    params, screens, widgets, native = anton_pages(copies, path)
    proc = state.add_processor(1, "Mini", [(title, list(symbols)) for title, symbols in screens], type="MIDI Tool")
    chain = state.chain_manager.get_active_chain()
    chain.processors.remove(proc)
    chain.processors.insert(MINI_SECTION, proc)
    engine = MiniEngine()
    options = {p.symbol: dict(p.options) for p in params}
    proc.controllers_dict = {}
    for title, symbols in screens:
        zctrls = [zynthian_controller(engine, s, dict(options[s], processor=proc)) for s in symbols]
        proc.ctrl_screens_dict[title] = zctrls
        proc.controllers_dict.update((z.symbol, z) for z in zctrls)
    proc.zengine = engine
    proc.switches, proc.pots = [], []
    proc.engine.get_anton_pages = lambda: native
    proc.engine.get_anton_widgets = lambda: [dict(w) for w in widgets]
    proc.engine.switch_control = lambda control, pot, down: proc.switches.append((control, pot, bool(down))) or True
    proc.engine.widget_pot = lambda control, pot, event, delta=0, fine=False, steps=None: \
        proc.pots.append((control, pot, event, delta)) or True
    return proc


@unittest.skipUnless(grid_model_available(), f"no Grid model in {zynstubs.UI_DIR}")
class MiniSectionTest(unittest.TestCase):
    """Grid mode's Mini sections (host_page.py): a Lua source's Mini pages a row of 8 each, up
    to 6 a host page, their context buttons after the grid; the other sections' pages of screens
    (4 columns)"""

    setUp = HostPagesTest.setUp
    run_commands = HostPagesTest.run_commands
    report = HostPagesTest.report
    sel = GridModeTest.sel

    def mini(self, copies=1, show=GRID_SHOW, path=None):
        self.proc = mini_processor(self.state, copies, path)
        self.z = self.proc.controllers_dict
        self.commands = handler(self.state)
        self.run_commands(show, f"int\thostpage\tsection\t{MINI_SECTION}")
        return self.report()[M.HOST_PAGE_EPOCH]

    def gm(self):
        return self.commands.host_pages.gm

    def cell(self, cell, epoch, *lines):
        """Commands on a cell: "press" (down and up), "down", "up", "touch 1", "turn 3"..."""
        out = []
        for line in lines:
            if line == "press":
                out += [f"int\thostpage\tcell/{cell}/press/{epoch}\t1", f"int\thostpage\tcell/{cell}/press/{epoch}\t0"]
            elif line in ("down", "up"):
                out.append(f"int\thostpage\tcell/{cell}/press/{epoch}\t{int(line == 'down')}")
            elif line == "reset":
                out.append(f"noArg\thostpage\tcell/{cell}/reset/{epoch}")
            else:
                verb, value = line.split()
                path = {"turn": "turn/detent/normal", "travel": "turn/travel/normal", "touch": "touch"}[verb]
                out.append(f"int\thostpage\tcell/{cell}/{path}/{epoch}\t{value}")
        self.run_commands(*out)

    def test_mini_host_page(self):
        """A set of 8 a Mini page (pots 1-4 then 5-8), named after it; its context buttons after
        the sets (8 * pages + page * 4 + k); the same cells on the strips and the full surface"""
        for show in (GRID_SHOW, show_line(FULL)):
            self.setUp()
            self.mini(show=show)
            seen = self.seen
            self.assertEqual((seen[M.HOST_PAGE_COLUMNS], seen[M.HOST_PAGE_ROWS], seen[M.HOST_PAGE_COUNT]), (8, 4, 7), show)
            self.assertEqual(cells(seen, M.HOST_PAGE_NAME, 3, 3), ["Helm S12/S13", "Mini Main/Upper/Lower/Empty", "Reverb Room"])
            self.assertEqual(cells(seen, M.HOST_SECTION_NAME, 0, 4), ["Helm", "Mini", "Reverb", "Mixer"])
            self.assertEqual(self.sel(), (MINI_PAGE, 0, 0, MINI_SECTION))
            self.assertEqual(seen[M.HOST_SET_COUNT], 4)
            self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, 4), ["Main", "Upper", "Lower", "Empty"])
            self.assertEqual(cells(seen, M.HOST_SET_SECTION, 0, 4), [MINI_SECTION] * 4)
            # The grid: Wide over 2 columns, Scope a widget over both pot rows (columns 3 and 7)
            self.assertEqual(cells(seen, M.HOST_CELL_NAME, 0, 32),
                             ["Wide", "", "Wave", "Scope", "Tune", "Depth", "", "",
                              "U1", "U2", "U3", "U4", "", "", "", "",
                              "", "", "", "", "L List", "L Wide", "", "",
                              "", "", "", "", "", "", "", ""])
            self.assertEqual(cells(seen, M.HOST_CELL_KIND, 0, 8), [1, 0, 2, 5, 1, 1, 0, 0])
            self.assertEqual(cells(seen, M.HOST_CELL_SET, 0, 32), [r for r in range(4) for _ in range(8)])
            self.assertEqual(seen[M.HOST_CELL_TEXT | 2 << 16], "Saw")
            self.assertEqual(seen[M.HOST_CELL_SELECTED], 0)
            # The context buttons: Run (a toggle pad), Tap (momentary), Mode (switch callback),
            # Next (momentary); Upper none; Lower L Pad (a toggle); Empty none
            self.assertEqual(cells(seen, M.HOST_CELL_NAME, 32, 16),
                             ["Run", "Tap", "Mode", "Next", "", "", "", "", "L Pad", "", "", "", "", "", "", ""])
            self.assertEqual(cells(seen, M.HOST_CELL_KIND, 32, 16), [3, 4, 4, 4, 0, 0, 0, 0, 3, 0, 0, 0, 0, 0, 0, 0])
            self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 32, 9), [True] * 4 + [False] * 4 + [True])
            self.assertEqual(cells(seen, M.HOST_CELL_SET, 32, 16), [r for r in range(4) for _ in range(4)])
            # Run's colour (F49500): an off toggle dimmed by the host, unless the core draws
            # HostCellOn itself (capability hostCellOnDrawn: then the colour as it is)
            from zyngine.ctrldev.dbm_zynthian.host_page import CORE_DRAWS_CELL_ON
            self.assertEqual(seen[M.HOST_CELL_COLOR | 32 << 16],
                             (0xF4, 0x95, 0x00) if CORE_DRAWS_CELL_ON else (0x49, 0x2D, 0x00))
            self.assertEqual(cells(seen, M.HOST_CELL_KIND, 48, 24), [0] * 24, "nothing after the buttons")

    def test_rows_capped_at_six(self):
        """8 Mini pages: 6 on the first host page, 2 on the next; set stepping wraps the pages"""
        self.mini(copies=2)
        seen = self.seen
        self.assertEqual((seen[M.HOST_PAGE_ROWS], seen[M.HOST_PAGE_COUNT], seen[M.HOST_SET_COUNT]), (6, 8, 6))
        self.assertEqual(cells(seen, M.HOST_PAGE_NAME, 4, 2),
                         ["Mini Main/Upper/Lower/Empty/Main 2/Upper 2", "Mini Lower 2/Empty 2"])
        self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, 6), ["Main", "Upper", "Lower", "Empty", "Main 2", "Upper 2"])
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 48, 4), ["Run", "Tap", "Mode", "Next"], "the buttons after 6 rows")
        self.assertEqual(seen[M.HOST_CELL_NAME | 32 << 16], "Wide", "row 4: Main 2")
        self.run_commands("int\thostpage\tset\t5")
        self.assertEqual(self.sel(), (4, 5, 5, MINI_SECTION))
        self.run_commands("int\thostpage\tpage/first\t5")
        out = self.report()
        self.assertEqual(self.sel(), (5, 0, 0, MINI_SECTION))
        self.assertEqual((out[M.HOST_PAGE_ROWS], self.seen[M.HOST_SET_COUNT]), (2, 2))
        self.assertEqual(cells(self.seen, M.HOST_SET_NAME, 0, 2), ["Lower 2", "Empty 2"])
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 16, 4), ["L Pad", "", "", ""], "the buttons after 2 rows")
        self.assertEqual(self.gm().page, 6)
        self.run_commands("int\thostpage\tpage/last\t4")
        self.assertEqual((self.sel(), self.gm().page), ((4, 5, 5, MINI_SECTION), 5))

    def test_turns_and_presses_on_other_pages(self):
        """Turns, resets and touches act on the cell's page, the source's current one or not; a
        press makes its page the active set (a pushed control's push both edges)"""
        epoch = self.mini()
        z = self.z
        self.assertEqual(self.gm().page, 0)
        self.cell(8, epoch, "turn 3")
        self.cell(21, epoch, "travel 64")
        self.assertEqual((z["e20"].value, z["e31"].value > 0), (3, True))
        self.cell(8, epoch, "reset")
        self.assertEqual(z["e20"].value, 0)
        self.assertEqual(self.gm().page, 0, "turns don't move the active set")
        # Scope: a widget's knob (pot 4), its push to its switch callback
        self.run_commands("int\thostpage\tset\t1")
        self.assertEqual(self.sel()[1], 1)
        self.cell(3, epoch, "touch 1", "turn 2", "touch 0", "down")
        self.assertEqual(self.proc.pots, [(3, 4, 1, 0), (3, 4, 2, 2), (3, 4, 3, 0)])
        self.assertEqual((self.proc.switches, self.sel()[1]), ([(3, 4, True)], 0), "held, its page the active set")
        self.cell(3, epoch, "up")
        self.assertEqual(self.proc.switches, [(3, 4, True), (3, 4, False)])
        # A list (L List, Lower) steps; its page the active set; the epoch stays on the host page
        self.cell(20, epoch, "press")
        self.assertEqual((z["e30"].get_value2label(), self.sel()[1], self.gm().row), ("Two", 2, 1))
        self.assertEqual((self.seen[M.HOST_PAGE_EPOCH], self.seen[M.HOST_CELL_SELECTED]), (epoch, 20))
        self.assertEqual(self.commands.host_pages.dropped, 0)

    def test_context_buttons(self):
        """A toggle pad switches on the press, a momentary pad is held while pressed (lit), a
        switch callback hears both edges; an empty slot does nothing; another row's button makes
        its page the active set"""
        epoch = self.mini()
        z = self.z
        self.cell(32, epoch, "press")
        self.assertEqual(z["e6"].value, 1)
        self.assertTrue(self.report(full=False).get(M.HOST_CELL_ON | 32 << 16), "Run on")
        self.cell(33, epoch, "down")
        self.assertEqual(self.proc.zengine.presses, [("e7", True)])
        self.assertTrue(self.report(full=False).get(M.HOST_CELL_ON | 33 << 16), "Tap lit while held")
        self.cell(33, epoch, "up")
        self.assertEqual(self.proc.zengine.presses, [("e7", True), ("e7", False)])
        self.assertIs(self.report(full=False).get(M.HOST_CELL_ON | 33 << 16), False)
        mode = z["e8"].value
        self.cell(34, epoch, "press")
        self.assertEqual((self.proc.switches, z["e8"].value), ([(8, 11, True), (8, 11, False)], mode))
        self.cell(37, epoch, "press")
        self.assertEqual(self.sel()[1], 0, "an empty slot: nothing")
        self.cell(40, epoch, "press")
        self.assertEqual((z["e32"].value, self.sel()[1]), (1, 2), "L Pad: Lower the active set")

    def test_mixed_chain(self):
        """Helm's pages of screens (4 columns), the Mini section (8), Reverb (4): section and page
        commands cross them, each host page with its own geometry"""
        self.mini()
        geometry = lambda: (self.seen[M.HOST_PAGE_COLUMNS], self.seen[M.HOST_PAGE_ROWS])  # noqa: E731
        self.assertEqual(geometry(), (8, 4))
        self.run_commands("int\thostpage\tpage/last\t3")
        self.assertEqual((self.sel(), geometry()), ((3, 1, 1, 0), (8, 2)))
        self.assertEqual(self.seen[M.HOST_CELL_KIND | 40 << 16], 0, "no button cells left over")
        self.run_commands("int\thostpage\tpage/first\t4")
        self.assertEqual((self.sel(), geometry()), ((4, 0, 0, 1), (8, 4)))
        self.run_commands("int\thostpage\tpage/last\t4")
        self.assertEqual(self.sel(), (4, 3, 3, 1), "the last Mini page")
        self.run_commands("int\thostpage\tpage/first\t5")
        self.assertEqual((self.sel(), geometry()), ((5, 0, 0, 2), (8, 1)))
        self.assertEqual(self.seen[M.HOST_CELL_NAME], "steps0")
        self.run_commands("int\thostpage\tsection\t1", "int\thostpage\tset\t2")
        self.assertEqual((self.sel(), geometry()), ((4, 2, 2, 1), (8, 4)))
        self.run_commands("int\thostpage\tsection\t0")
        self.assertEqual((self.sel(), geometry()), ((0, 0, 0, 0), (8, 4)))

    def test_selection_shared_with_the_grid_layout(self):
        """A Mini row is the Qt Grid layout's page (slot, page) of the source, either pot row"""
        self.proc = mini_processor(self.state)
        self.commands = handler(self.state)
        screen = FakeScreen(self.gd, self.state)
        screen.grid_layout = "grid44"
        selection = self.gd.shared_selection
        selection.report_grid_row(1, MINI_SECTION, 2, 1, "grid44")
        self.run_commands(GRID_SHOW)
        self.assertEqual(self.sel(), (MINI_PAGE, 2, 2, MINI_SECTION))
        self.assertEqual(self.seen[M.HOST_CELL_SELECTED], 20, "the Qt row's first cell")
        selection.report_grid_row(1, MINI_SECTION, 0, 1, "grid44")
        self.assertEqual(self.sel()[1:3], (0, 0), "Main's lower row: the Main set")
        screen.queue.clear()
        self.run_commands("int\thostpage\tset\t2", "int\thostpage\tset\t1")
        self.assertEqual(screen.queue, [("grid_row", 1, 2, MINI_SECTION, 1), ("grid_row", 1, 1, MINI_SECTION, 0)],
                         "a page's first row with cells")
        screen.apply()
        self.assertEqual(self.sel()[1], 1)
        # Without the Grid layout: the own row following zynthian's page, the screen shows the
        # page's zynthian screen
        chain = self.state.chain_manager.get_active_chain()
        pages, _ = self.gd.chain_pages(chain, chain.get_processors(), chain.current_processor)
        upper = next(i for i, p in enumerate(pages) if p.title == "Upper" and p.section == "Mini")
        selection.report_grid_row(1, -1, -1, -1, "")
        screen.grid_layout = ""
        selection.report_page(1, upper, 0)
        self.assertEqual(self.sel()[1], 1, "zynthian's page Upper: the Upper set")
        screen.queue.clear()
        self.run_commands("int\thostpage\tset\t2")
        ((kind, _chain, page, _slot, _row),) = screen.queue
        self.assertEqual((kind, pages[page].title), ("page", "Lower"))
        screen.apply()
        self.assertEqual(self.sel()[1], 2)

    def test_euclid_drums(self):
        """anton-ctrl's Euclid Drums (Mini layout): a voice's page a row of its six knobs (a push
        mutes the voice: their switch callbacks) and its Ring, a display without input over pots
        7-8 (disabled: no press, turn or push); its context buttons Mute, -, Prev, Next only
        pushed (pads with a switch callback: a press as a pad too would act twice)"""
        epoch = self.mini(path=ANTON_DATA / "euclid-drums-mini-pages-native.json")
        seen = self.seen
        self.assertEqual((seen[M.HOST_PAGE_COLUMNS], seen[M.HOST_PAGE_ROWS]), (8, 5))
        self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, 5), ["Kick", "Snare", "Hat", "Perc", "Setup"])
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 0, 8), ["Hits", "Steps", "Rotate", "Note", "Vel", "Prob", "Ring", ""])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 0, 8), [1, 1, 1, 1, 1, 1, 5, 0])
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 0, 8), [True] * 6 + [False, False])
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 32, 5), ["Division", "Swing", "Channel", "Seed", "Rings"])
        self.assertEqual(seen[M.HOST_CELL_ENABLED | 36 << 16], False, "Setup's rings: a display")
        # Pads 1-6: a push on the knob (the voice muted by the script), the value stays
        hits = self.z[self.gm().pages[0].cells[0].zctrl.symbol]
        value = hits.value
        self.cell(0, epoch, "press")
        self.assertEqual((self.proc.switches, hits.value), ([(201, 1, True), (201, 1, False)], value))
        # Pad 7, the Ring: nothing to play
        self.proc.switches.clear()
        self.cell(6, epoch, "press", "touch 1", "turn 2", "touch 0")
        self.assertEqual((self.proc.switches, self.proc.pots), ([], []))
        # The context buttons after the 5 rows: Kick's Mute (a toggle pad), none, Prev, Next
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 40, 4), ["Mute", "", "Prev", "Next"])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 40, 4), [3, 0, 4, 4])
        mute = self.gm().pages_of(MINI_SECTION)[0].buttons[0].zctrl
        self.cell(40, epoch, "press")
        self.cell(43, epoch, "press")
        self.assertEqual(self.proc.switches, [(300, 9, True), (300, 9, False), (303, 12, True), (303, 12, False)])
        self.assertEqual((mute.value, self.proc.zengine.presses), (0, []), "pushed, not pressed as pads too")


@unittest.skipUnless(grid_model_available(), f"no Grid model in {zynstubs.UI_DIR}")
class PlacementTest(unittest.TestCase):
    """zynthian places the cells on the surface the core announces (HostPageSurface): each
    cell's pad (HostCellPad), each set's encoders (HostSetSlot), the navigation cells of an 8 x 8
    surface; the admin option Mirror screen / Pack for surface (an Anton source always mirrored)"""

    setUp = HostPagesTest.setUp
    run_commands = HostPagesTest.run_commands
    report = HostPagesTest.report
    sel = GridModeTest.sel
    cell = MiniSectionTest.cell

    def placement(self, value):
        from zyngine import zynthian_ctrl_paging as paging
        paging.configure_placement(value)
        self.addCleanup(paging.configure_placement, paging.MIRROR)

    def paging8(self):
        from zyngine import zynthian_ctrl_paging as paging
        owner = object()
        paging.announce(owner, 8)
        self.addCleanup(paging.withdraw, owner)

    def test_jam_full_mirror(self):
        """The screen's page in pad rows 2-5, columns 1-4; the section's host pages in row 1 and the
        sections in row 8 (toggles, on: the shown one; a press selects it); a strip under each pad
        of the active set"""
        self.run_commands(show_line(FULL))
        seen = self.seen
        self.report()
        self.assertEqual([pad(seen, c) for c in (0, 3, 4, 15, 16)], [(0, 1), (3, 1), (0, 2), (3, 4), None])
        self.assertEqual((set_slots(seen, 0), set_slots(seen, 2)), ([0, 1, 2, 3, -1, -1, -1, -1], [8, 9, 10, 11, -1, -1, -1, -1]))
        # Helm's 4 host pages in row 1, the 3 sections in row 8
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 112, 5), ["Helm S0/S1/S2/S3", "Helm S4/S5/S6/S7", "Helm S8/S9/S10/S11",
                                                                  "Helm S12/S13", ""])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 112, 5), [3, 3, 3, 3, 0])
        self.assertEqual(cells(seen, M.HOST_CELL_ON, 112, 4), [True, False, False, False])
        self.assertEqual([pad(seen, c) for c in range(112, 116)], [(x, 0) for x in range(4)])
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 120, 4), ["Helm", "Reverb", "Mixer", ""])
        self.assertEqual([pad(seen, c) for c in range(120, 123)], [(x, 7) for x in range(3)])
        self.assertEqual(seen[M.HOST_CELL_COLOR | 121 << 16], self.commands.host_pages.slot_color(1), "the section's colour")
        self.assertEqual(seen[M.HOST_CELL_SET | 112 << 16], 0, "drawn as the active set's")
        # A press on a page's cell, a section's cell
        epoch = seen[M.HOST_PAGE_EPOCH]
        self.cell(114, epoch, "press")
        self.assertEqual((self.sel(), self.gd.shared_selection.get(1).page), ((2, 0, 0, 0), 8))
        self.assertEqual(cells(seen, M.HOST_CELL_ON, 112, 4), [False, False, True, False])
        self.cell(121, seen[M.HOST_PAGE_EPOCH], "press")
        self.assertEqual(self.sel(), (4, 0, 0, 1))
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 112, 2), ["Reverb Room", ""], "the Reverb's host pages")
        self.assertEqual(cells(seen, M.HOST_CELL_ON, 120, 3), [False, True, False])

    def test_surface_switch(self):
        """The strips, then the full surface (show off, show on + its surface): a new epoch, the
        cells on pads; the strips again: none"""
        self.run_commands(show_line())
        self.report()
        epoch = self.seen[M.HOST_PAGE_EPOCH]
        self.assertEqual((pad(self.seen, 0), self.seen[M.HOST_CELL_KIND | 112 << 16]), (None, 0))
        self.run_commands(SHOW_OFF, show_line(FULL))
        self.report()
        self.assertNotEqual(self.seen[M.HOST_PAGE_EPOCH], epoch)
        self.assertEqual((pad(self.seen, 0), self.seen[M.HOST_CELL_KIND | 112 << 16]), ((0, 1), 3))
        self.run_commands(SHOW_OFF, show_line())
        self.report()
        self.assertEqual((pad(self.seen, 0), self.seen[M.HOST_CELL_KIND | 112 << 16]), (None, 0))

    def test_jam_full_pack_paging_8(self):
        """Pack for surface: a window one pad row of 8 (its first screen in pad columns 1-4, the
        second in 5-8: each strip under its pad), 6 a host page in pad rows 2-7 (Helm's S0-S11
        across the screen's pages 1-3); the set moves across the screen's pages in the same host
        page (the same epoch)"""
        self.placement("pack")
        self.paging8()
        self.run_commands(show_line(FULL))
        seen = self.seen
        self.report()
        self.assertEqual((seen[M.HOST_PAGE_COUNT], seen[M.HOST_SET_COUNT]), (4, 6))
        self.assertEqual(cells(seen, M.HOST_PAGE_NAME, 0, 2),
                         ["Helm S0/S1/S2/S3/S4/S5/S6/S7/S8/S9/S10/S11", "Helm S12/S13"])
        self.assertEqual([pad(seen, 8 * s) for s in range(6)], [(0, y) for y in range(1, 7)])
        self.assertEqual([pad(seen, c) for c in range(8, 16)], [(x, 2) for x in range(8)], "S2 then S3")
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 40, 8),
                         ["p100", "mode10", "toggle10", "float10", "p110", "mode11", "toggle11", "float11"])
        self.assertEqual(set_slots(seen, 1), list(range(8, 16)))
        epoch = seen[M.HOST_PAGE_EPOCH]
        self.run_commands("int\thostpage\tset\t3")
        self.assertEqual((self.sel(), self.gd.shared_selection.get(1).page, seen[M.HOST_PAGE_EPOCH]), ((0, 3, 3, 0), 6, epoch))
        # A turn on a cell of another screen page: its controller
        self.cell(40, epoch, "turn 3")
        self.assertEqual(self.state.synth.controllers_dict["p100"].value, 67)
        # Mirror again: a page a host page, a window 4 x 2 as on the screen
        from zyngine import zynthian_ctrl_paging as paging
        paging.configure_placement(paging.MIRROR)
        self.report()
        self.assertEqual((seen[M.HOST_PAGE_COUNT], seen[M.HOST_SET_COUNT], self.sel()), (6, 2, (1, 1, 1, 0)))
        self.assertEqual([pad(seen, c) for c in (0, 4, 8, 12)], [(0, 1), (0, 2), (0, 3), (0, 4)])

    def test_pack_paging_4_chain_controllers_and_mk2(self):
        """Pack with paging 4 on the JAM: a screen a set of 4, two a pad row (the same pads as
        paging 8), each strip under its pad (strips 5-8 the right one's). The chain controllers
        (a page a set of 4, not paged): the same, their pages side by side. The Mk2 with paging 8:
        a window 4 x 2, encoders 1-4 its upper row, 5-8 the lower"""
        self.placement("pack")
        chain = HostPagesTest.zctrl_chain(self)
        self.run_commands(show_line(FULL))
        seen = self.seen
        epoch = self.report()[M.HOST_PAGE_EPOCH]
        pages = self.commands.host_pages
        self.assertTrue(pages.assign(5, epoch, 2))      # mode1: chain page 1, slot 3
        self.assertTrue(pages.assign(0, epoch, 4))      # p00: chain page 2, slot 1
        self.assertEqual(len(chain.zctrl_pages.pages), 2)
        self.report()
        self.run_commands("int\thostpage\tsection\t1")
        self.report()
        self.assertEqual(seen[M.HOST_SET_COUNT], 12, "12 screens a host page")
        self.assertEqual([pad(seen, 4 * s) for s in range(4)], [(0, 1), (4, 1), (0, 2), (4, 2)])
        self.assertEqual((set_slots(seen, 0), set_slots(seen, 1)),
                         ([0, 1, 2, 3, -1, -1, -1, -1], [-1, -1, -1, -1, 4, 5, 6, 7]))
        # The chain controllers: two pages side by side in pad row 2
        self.run_commands("int\thostpage\tsection\t0")
        self.report()
        self.assertEqual(seen[M.HOST_SET_COUNT], 2)
        self.assertEqual([pad(seen, c) for c in (0, 3, 4, 7)], [(0, 1), (3, 1), (4, 1), (7, 1)])
        self.assertEqual((seen[M.HOST_CELL_NAME | 2 << 16], seen[M.HOST_CELL_NAME | 4 << 16]), ("mode1", "p00"))
        self.assertEqual(set_slots(seen, 1), [-1, -1, -1, -1, 4, 5, 6, 7], "strip 5: chain page 2's slot 1")
        # The Mk2, paging 8: a window 4 x 2, two a host page
        self.paging8()
        self.run_commands(SHOW_OFF, show_line(MK2), "int\thostpage\tsection\t1")
        seen = self.seen
        self.report()
        self.assertEqual(seen[M.HOST_SET_COUNT], 2)
        self.assertEqual([pad(seen, c) for c in (0, 4, 7, 8, 15)], [(0, 0), (0, 1), (3, 1), (0, 2), (3, 3)])
        self.assertEqual(set_slots(seen, 1), list(range(8, 16)))

    def test_mk2(self):
        """The Mk2's 4 x 4 pads: the screen's page, no navigation pads; encoders 1-4 a screen
        (paging 4), 1-8 the window (paging 8)"""
        self.run_commands(show_line(MK2))
        seen = self.seen
        self.report()
        self.assertEqual([pad(seen, c) for c in (0, 5, 15)], [(0, 0), (1, 1), (3, 3)])
        self.assertEqual((seen[M.HOST_CELL_KIND | 112 << 16], set_slots(seen, 1)), (0, [4, 5, 6, 7, -1, -1, -1, -1]))
        self.paging8()
        self.report()
        self.assertEqual(set_slots(seen, 1), list(range(8, 16)))

    def test_sets_after_the_lanes_page(self):
        """The Lanes page (no sets: HostSetCount 0, the core drops its sets) and back: the sets'
        slots, names and colours reported again (they were the same as before: the strips stayed
        dark until the next show)"""
        for surface in (STRIPS, FULL, MK2):
            self.setUp()
            self.proc = mini_processor(self.state)
            self.proc.engine.provides_modulation_sources = True
            self.commands = handler(self.state)
            self.run_commands(show_line(surface), f"int\thostpage\tsection\t{MINI_SECTION}")
            seen = self.seen
            self.report()
            sets = seen[M.HOST_SET_COUNT]
            slots = [set_slots(seen, s) for s in range(sets)]
            names = cells(seen, M.HOST_SET_NAME, 0, sets)
            self.assertNotEqual(slots[0], [-1] * 8, surface)
            lanes = cells(seen, M.HOST_PAGE_NAME, 0, seen[M.HOST_PAGE_COUNT]).index("Mini Lanes")
            self.run_commands(f"int\thostpage\tpage/first\t{lanes}")
            self.report()
            self.assertEqual((seen[M.HOST_PAGE_SELECTED], seen[M.HOST_SET_COUNT]), (lanes, 0), surface)
            self.assertEqual(set_slots(seen, 0), [-1] * 8, "the core dropped the sets")
            self.run_commands(f"int\thostpage\tpage/first\t{MINI_PAGE}")
            self.report()
            self.assertEqual(seen[M.HOST_SET_COUNT], sets, surface)
            self.assertEqual([set_slots(seen, s) for s in range(sets)], slots, surface)
            self.assertEqual(cells(seen, M.HOST_SET_NAME, 0, sets), names, surface)
            self.assertEqual(cells(seen, M.HOST_SET_COLOR, 0, sets).count(None), 0, surface)

    def test_counts_shrinking_and_growing(self):
        """Any page change between shapes: Helm's last page (fewer sets), the first again (the
        sets past the smaller count reported again), mirror and pack, the strips, the JAM, the Mk2"""
        for surface, placement in ((STRIPS, "mirror"), (FULL, "mirror"), (FULL, "pack"), (MK2, "pack")):
            self.setUp()
            self.placement(placement)
            self.run_commands(show_line(surface))
            seen = self.seen
            self.report()
            sets = seen[M.HOST_SET_COUNT]
            slots = [set_slots(seen, s) for s in range(sets)]
            last = seen[M.HOST_PAGE_COUNT]
            helm = [i for i in range(last) if seen[M.HOST_PAGE_NAME | i << 16].startswith("Helm")]
            self.run_commands(f"int\thostpage\tpage/first\t{helm[-1]}")
            self.report()
            self.assertLess(seen[M.HOST_SET_COUNT], sets, (surface, placement))
            self.run_commands("int\thostpage\tpage/first\t0")
            self.report()
            self.assertEqual([set_slots(seen, s) for s in range(seen[M.HOST_SET_COUNT])], slots, (surface, placement))

    def test_anton_mini_mirrored(self):
        """An Anton source's pages are designed layouts: mirrored with Pack too. On the JAM a row of
        8 a Mini page, the active one's context buttons in row 8's pads 1-4, the sections in 5-8;
        on the Mk2 a Mini page 4 x 2 with its buttons below"""
        self.placement("pack")
        epoch = MiniSectionTest.mini(self, show=show_line(FULL))
        seen = self.seen
        self.assertEqual(self.sel(), (2, 0, 0, MINI_SECTION), "Helm's 14 screens packed on 2 host pages")
        self.assertEqual([pad(seen, c) for c in (0, 7, 8, 31)], [(0, 1), (7, 1), (0, 2), (7, 4)])
        self.assertEqual([pad(seen, c) for c in range(32, 36)], [(x, 7) for x in range(4)], "Main's buttons")
        self.assertEqual(pad(seen, 36), None, "Upper's: not the active set")
        self.assertEqual([pad(seen, c) for c in range(120, 124)], [(x, 7) for x in range(4, 8)])
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 120, 4), ["Helm", "Mini", "Reverb", "Mixer"])
        self.assertEqual(set_slots(seen, 2), list(range(16, 24)))
        # Lower the active set: its buttons on the pads
        self.cell(20, epoch, "press")
        self.report()
        self.assertEqual(([pad(seen, c) for c in (32, 40)], seen[M.HOST_PAGE_EPOCH]), ([None, (0, 7)], epoch))
        # The Mk2: Main 4 x 2, its buttons in row 3
        self.run_commands(SHOW_OFF, show_line(MK2))
        self.report()
        self.assertEqual(self.seen[M.HOST_SET_COUNT], 1)
        self.assertEqual([pad(self.seen, c) for c in (0, 3, 4, 7, 8, 11)], [(0, 0), (3, 0), (0, 1), (3, 1), (0, 2), (3, 2)])
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 8, 1), ["L Pad"])


ANTON_DATA = zynstubs.UI_DIR / "tests" / "unit" / "data" / "anton"
STEP_SECTION = MINI_SECTION    # the Step Seq source's slot: after Helm
STEP_PAGE = MINI_PAGE          # its first host page: after Helm's four
ON, OFF, PICKED = (0xF4, 0x95, 0x00), (0x5A, 0x5A, 0x5A), (0x03, 0xA5, 0x98)


class AntonModule:
    """zynthian_engine_anton importable for its page functions (its wrapper zynlibs.anton stubbed
    while it is imported; the modules restored after)"""

    NAMES = ("zynlibs.anton", "zynlibs.anton.anton", "zyngine.zynthian_anton_runtime", "zyngine.zynthian_engine_anton")

    def __enter__(self):
        import importlib
        import types
        self.saved = {name: sys.modules.get(name) for name in self.NAMES}
        pkg, lib = types.ModuleType("zynlibs.anton"), types.ModuleType("zynlibs.anton.anton")

        class AntonError(Exception):
            pass
        lib.__getattr__ = lambda name: AntonError if name == "AntonError" else 0
        pkg.anton = lib
        sys.modules.update({"zynlibs.anton": pkg, "zynlibs.anton.anton": lib})
        sys.modules.pop("zyngine.zynthian_engine_anton", None)     # (ViewListeners' stand-in)
        return importlib.import_module("zyngine.zynthian_engine_anton")

    def __exit__(self, *args):
        for name, module in self.saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class StepSeqEngine(MiniEngine):
    """anton-ctrl's Step_Seq (tests/unit/data/anton/step-seq-*.json) as the Anton engine shows it
    to the Grid model: its native pages (the colours live: change them in ``native``), its "Step"
    detail page (``open()`` / ``close()`` set the overlay of the detail-open recording; the
    engine's own get_anton_detail), pushes, widget knobs and detail closes recorded"""

    def __init__(self, device="mini"):
        import json
        import threading
        super().__init__()
        pages = json.loads((ANTON_DATA / f"step-seq-{device}-pages-native.json").read_text())
        opened = json.loads((ANTON_DATA / f"step-seq-{device}-detail-native.json").read_text())
        ids = {p["id"] for p in pages[0]["pages"] if p.get("detail")}
        with AntonModule() as ee:
            self.params, self.screens = ee.params_from_pages(pages, ids)
            self.widgets_all = ee.widgets_from_pages(pages, self.params)
            nav = [v for v in pages if v["page"]["id"] not in ids]
            self.native = ee.native_pages(nav, self.params, self.widgets_all)
            self.detail_native = {v["page"]["id"]: ee.native_pages([v], self.params, self.widgets_all)[0]
                                  for v in opened if v["page"]["id"] in ids}
            self._get_detail = ee.zynthian_engine_anton.get_anton_detail
        self.widgets = [w for w in self.widgets_all if w["page_id"] not in ids]
        self.opened = opened[0]["overlay"]
        self.overlay = None
        self.widget_lock = threading.Lock()
        self.switches, self.pots, self.closes = [], [], 0
        self.name = "AT/Step Seq"

    def get_anton_pages(self):
        return self.native

    def get_anton_widgets(self):
        return [dict(w) for w in self.widgets]

    def get_anton_detail(self):
        return self._get_detail(self)

    def detail_close(self):
        self.closes += 1
        return self.overlay is not None

    def switch_control(self, control, pot, down):
        self.switches.append((control, pot, bool(down)))
        return True

    def widget_pot(self, control, pot, event, delta=0, fine=False, steps=None):
        self.pots.append((control, pot, event, delta))
        return True

    def recolor(self, name, color, page=0):
        """A control's colour in the page view of native page `page` (the script's setColor)"""
        np = self.native[page]
        found = [c for c in list(np.get("controls") or ()) + [b for b in np.get("buttons") or () if b]
                 if c.get("name") == name]
        for c in found:
            c["color"] = color
        return found[0]["control"]


def step_seq_processor(state, device="mini"):
    """A Lua source with anton-ctrl's Step_Seq on the active chain after Helm: a zctrl per value
    (the detail page's too: on no screen), its engine the StepSeqEngine"""
    from zyngine.zynthian_controller import zynthian_controller
    engine = StepSeqEngine(device)
    proc = state.add_processor(1, "Step Seq", [(title, list(symbols)) for title, symbols in engine.screens],
                               type="MIDI Tool")
    chain = state.chain_manager.get_active_chain()
    chain.processors.remove(proc)
    chain.processors.insert(STEP_SECTION, proc)
    proc.controllers_dict = {p.symbol: zynthian_controller(engine, p.symbol, dict(p.options, processor=proc))
                             for p in engine.params}
    for title, symbols in engine.screens:
        proc.ctrl_screens_dict[title] = [proc.controllers_dict[s] for s in symbols]
    proc.engine = proc.zengine = engine
    engine.processor = proc
    return proc


class ViewListeners:
    """zynthian_engine_anton's view_listeners as the driver finds it (sys.modules) while a test
    runs"""

    def __enter__(self):
        import types
        self.saved = sys.modules.get(ANTON_ENGINE)
        module = types.ModuleType(ANTON_ENGINE)
        module.view_listeners = []
        sys.modules[ANTON_ENGINE] = module
        return module.view_listeners

    def __exit__(self, *args):
        if self.saved is None:
            sys.modules.pop(ANTON_ENGINE, None)
        else:
            sys.modules[ANTON_ENGINE] = self.saved


ANTON_ENGINE = "zyngine.zynthian_engine_anton"


@unittest.skipUnless(grid_model_available(), f"no Grid model in {zynstubs.UI_DIR}")
class AntonLiveTest(unittest.TestCase):
    """An Anton source's live colours and its detail page on the host's pages (Grid mode):
    anton-ctrl's Step_Seq, its steps' state in the pads' colours, its "Step" detail page"""

    setUp = HostPagesTest.setUp
    run_commands = HostPagesTest.run_commands
    report = HostPagesTest.report
    sel = GridModeTest.sel
    cell = MiniSectionTest.cell

    def source(self, device="mini"):
        self.listeners = self.enterContext(ViewListeners())
        self.proc = step_seq_processor(self.state, device)
        self.engine = self.proc.engine
        self.commands = handler(self.state)
        self.run_commands(GRID_SHOW, f"int\thostpage\tsection\t{STEP_SECTION}")
        self.report()
        return self.seen[M.HOST_PAGE_EPOCH]

    def view(self, what):
        """The engine's view event, as its worker thread sends it (zynthian_engine_anton)"""
        for listener in list(self.listeners):
            listener(self.engine, what)

    def test_mini_step_colours_follow_the_page_view(self):
        """A step toggled (its pad's colour in the page view): the fast pass re-reports the pad's
        colour as it is and its on state, nothing else"""
        epoch = self.source()
        self.assertEqual(len(self.listeners), 1, "the host pages listen to the Anton engine")
        seen = self.seen
        self.assertEqual((seen[M.HOST_PAGE_COLUMNS], seen[M.HOST_PAGE_ROWS], seen[M.HOST_PAGE_SELECTED]), (8, 6, STEP_PAGE))
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 0, 8), [str(i) for i in range(1, 9)])
        self.assertEqual(cells(seen, M.HOST_CELL_COLOR, 0, 8), [ON, ON, ON, OFF, ON, ON, ON, ON])
        self.assertEqual(cells(seen, M.HOST_CELL_ON, 0, 8), [True, True, True, False, True, True, True, True])
        self.engine.recolor("4", "F49500")
        self.engine.recolor("1", "5A5A5A")
        self.engine.recolor("3", "03A598")
        self.view("colors")
        out = self.report(full=False)
        self.assertEqual(out, {M.HOST_CELL_COLOR | 3 << 16: ON, M.HOST_CELL_ON | 3 << 16: True,
                               M.HOST_CELL_COLOR | 0 << 16: OFF, M.HOST_CELL_ON | 0 << 16: False,
                               M.HOST_CELL_COLOR | 2 << 16: PICKED})
        self.assertEqual(self.report(full=False), {})
        # Another Mini page's (Steps 9-16, row 1) too; the full pass has nothing new
        self.engine.recolor("12", "F49500", page=1)
        self.view("colors")
        self.assertEqual(self.report(full=False), {M.HOST_CELL_COLOR | 11 << 16: ON, M.HOST_CELL_ON | 11 << 16: True})
        self.assertEqual(self.report(), {})
        self.assertEqual(self.seen[M.HOST_PAGE_EPOCH], epoch)
        # A step's pad pressed: its push (the script times the hold)
        self.cell(3, epoch, "down")
        self.assertEqual(self.engine.switches[-1], (474, 4, True), "the pad's push (its switch callback)")

    def button_color(self, name, page=0):
        """A context button's colour in the page view (native page `page`), as RGB"""
        np = self.engine.native[page]
        c = next(c for c in [b for b in np.get("buttons") or () if b] + list(np.get("controls") or ())
                 if c.get("name") == name)
        return tuple(int(c["color"][i:i + 2], 16) for i in (0, 2, 4))

    def test_mini_multi_lit_by_its_value(self):
        """Multi (context button 1, a toggle pad of the shared MULTI): its page view colour when on,
        dimmed when off; a press pushes it (the script toggles MULTI) and toggles it. The momentary
        buttons in their page view colours (colour-agnostic: anton-ctrl colours them by role)"""
        from zyngine.ctrldev.dbm_zynthian.host_page import dimmed as host_dimmed, CORE_DRAWS_CELL_ON

        def dimmed(c):
            """an off toggle's colour: the host's dimming, or as it is when the core draws HostCellOn"""
            return c if CORE_DRAWS_CELL_ON else host_dimmed(c)
        epoch = self.source()
        multi = 6 * 8      # the buttons after the 6 Mini rows: row 0's first
        seen = self.seen
        color = self.button_color("Multi")
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, multi, 4), ["Multi", "Clear", "Prev", "Next"])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, multi, 4), [3, 4, 4, 4])
        self.assertEqual((seen[M.HOST_CELL_ON | multi << 16], seen[M.HOST_CELL_COLOR | multi << 16]),
                         (False, dimmed(color)), "off: dimmed (by the host or the core)")
        self.assertEqual(cells(seen, M.HOST_CELL_COLOR, multi + 1, 3),
                         [self.button_color(n) for n in ("Clear", "Prev", "Next")], "momentary: their colours")
        self.assertEqual(cells(seen, M.HOST_CELL_ON, multi + 1, 3), [False] * 3, "actions: lit only while held")
        # A press is only a push (a pad with a switch callback: not pressed as a pad too); the
        # script turns MULTI on (its value event on every Multi): lit
        z = next(b.zctrl for b in self.commands.host_pages.gm.pages_of(STEP_SECTION)[0].buttons if b.name == "Multi")
        self.cell(multi, epoch, "press")
        self.assertEqual((self.engine.switches, z.value), ([(300, 9, True), (300, 9, False)], 0))
        z.set_value(1, False)
        out = self.report(full=False)
        self.assertEqual((out.get(M.HOST_CELL_ON | multi << 16), seen[M.HOST_CELL_COLOR | multi << 16]), (True, color))
        # The script turns MULTI off: dimmed again
        z.set_value(0, False)
        out = self.report(full=False)
        self.assertEqual((out.get(M.HOST_CELL_ON | multi << 16), seen[M.HOST_CELL_COLOR | multi << 16]),
                         (False, dimmed(color)))
        # A button recoloured in the page view (its "colors" event): the pad follows
        self.engine.recolor("Prev", "529DEC" if self.button_color("Prev") != (0x52, 0x9D, 0xEC) else "F45C51")
        self.view("colors")
        self.assertEqual(self.report(full=False), {M.HOST_CELL_COLOR | (multi + 2) << 16: self.button_color("Prev")})

    def test_mini_detail(self):
        """A long press on a step opens the detail page (the script's, after 500 ms): its 4 x 2
        cells take the Mini row of the page and its buttons Multi / Close the row's buttons, the
        other rows dimmed; the pad's release reaches it; turns and presses drive the detail's
        controllers; a press outside or Close closes it, the page comes back"""
        epoch = self.source()
        gm = self.commands.host_pages.gm
        self.cell(2, epoch, "down")                       # step 3 held...
        self.assertEqual(self.engine.switches, [(473, 3, True)])
        self.engine.overlay = self.engine.opened          # ...the script opens the detail
        self.view("detail")
        self.assertTrue(self.commands.reporter.full_requested, "a full pass next")
        out = self.report()
        detail = out[M.HOST_PAGE_EPOCH]
        self.assertNotEqual(detail, epoch)
        seen = self.seen
        self.assertEqual((seen[M.HOST_PAGE_ROWS], seen[M.HOST_SET_SELECTED], seen[M.HOST_SET_NAME]), (6, 0, "Step"))
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 0, 8), ["Note", "Vel", "Gate", "Prob", "Ratch", "Micro", "Tie", "Step"])
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 0, 8), [True] * 8)
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 8, 40), [False] * 40, "the other Mini rows dimmed")
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 8, 4), ["9", "10", "11", "12"], "(their cells kept)")
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 48, 4), ["Multi", "Close", "", ""])
        self.assertEqual(cells(seen, M.HOST_CELL_KIND, 48, 4), [3, 4, 0, 0])
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 52, 4), [False] * 4)
        self.assertEqual(seen[M.HOST_CELL_SELECTED], 0, "the selection in the panel")
        # The held pad let go (its press's epoch): its push released
        self.cell(2, epoch, "up")
        self.assertEqual(self.engine.switches, [(473, 3, True), (473, 3, False)])
        self.assertEqual(self.commands.host_pages.dropped, 0)
        # Turns and presses on the detail's controllers
        note = gm.detail.page.cells[0].zctrl
        self.assertEqual(note.name, "Note")
        value = note.value
        self.cell(0, detail, "turn 3")
        self.assertNotEqual(note.value, value)
        self.cell(5, detail, "press")
        self.assertEqual((gm.row, self.report()[M.HOST_CELL_SELECTED]), (1, 5), "Micro: the panel's lower row")
        self.cell(49, detail, "press")                     # Close: its push (the script closes)
        self.assertEqual(self.engine.switches[-2:], [(333, 10, True), (333, 10, False)])
        # Sets outside the detail: none to step to
        self.run_commands("int\thostpage\tset\t2")
        self.assertEqual(self.sel()[1], 0)
        # A press on a dimmed place (another Mini page's step) closes it, as a touch outside
        self.cell(9, detail, "press")
        self.assertEqual(self.engine.closes, 1)
        self.assertEqual(self.engine.switches[-1], (333, 10, False), "nothing pressed there")
        self.engine.overlay = None
        self.view("detail")
        out = self.report()
        self.assertNotEqual(out[M.HOST_PAGE_EPOCH], detail)
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 0, 8), [str(i) for i in range(1, 9)])
        self.assertEqual(cells(self.seen, M.HOST_CELL_ENABLED, 0, 16), [True] * 16)
        self.assertEqual(cells(self.seen, M.HOST_CELL_NAME, 48, 4), ["Multi", "Clear", "Prev", "Next"])
        self.assertEqual((self.seen[M.HOST_SET_NAME], gm.row, self.seen[M.HOST_CELL_SELECTED]), ("Steps 1-8", 0, 0))

    def test_mini_detail_closes_on_page_and_section(self):
        """Another host page or section closes the detail page"""
        self.source()
        self.engine.overlay = self.engine.opened
        self.view("detail")
        self.report()
        self.run_commands("int\thostpage\tpage/first\t4")
        self.assertEqual(self.engine.closes, 1)
        self.run_commands("int\thostpage\tsection\t0")
        self.assertEqual(self.engine.closes, 2)

    def test_mk2_detail(self):
        """mk2: the detail page's panel (rows 3-5) over the Steps page, the rows above dimmed; the
        active row in the panel (its control set's), shared with the Qt Grid layout; the panel's
        rows only; closed, the page's row again"""
        epoch = self.source("mk2")
        gm = self.commands.host_pages.gm
        seen = self.seen
        self.assertEqual((seen[M.HOST_PAGE_COLUMNS], seen[M.HOST_PAGE_SELECTED]), (8, STEP_PAGE))
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 0, 6), [str(i) for i in range(1, 7)])
        self.assertEqual(cells(seen, M.HOST_CELL_COLOR, 0, 6), [ON, ON, ON, OFF, ON, ON])
        self.engine.recolor("2", "03A598")
        self.view("colors")
        self.assertEqual(self.report(full=False), {M.HOST_CELL_COLOR | 1 << 16: PICKED})
        self.engine.overlay = self.engine.opened
        self.view("detail")
        out = self.report()
        detail = out[M.HOST_PAGE_EPOCH]
        self.assertNotEqual(detail, epoch)
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 0, 18), [False] * 18, "rows 0-2 dimmed")
        self.assertEqual(cells(seen, M.HOST_CELL_NAME, 18, 18),
                         ["Steps", "", "", "", "", "", "Note", "Velocity", "Gate", "Probability", "Ratchet", "Micro",
                          "Tie", "Step", "", "", "Multi", "Close"])
        self.assertEqual(cells(seen, M.HOST_SET_NAME, 3, 3), ["Steps", "Step", "Step"], "the detail page's groups")
        self.assertEqual((gm.row, seen[M.HOST_PAGE_ROW], seen[M.HOST_CELL_SELECTED]), (4, 4, 24), "its control set's row")
        velocity = gm.detail.page.cells[2].zctrl
        value = velocity.value
        self.cell(25, detail, "travel 64")
        self.assertGreater(velocity.value, value)
        # Rows outside the panel: none; inside: the row
        self.run_commands("int\thostpage\trow\t1")
        self.assertEqual(gm.row, 4)
        self.run_commands("int\thostpage\trow\t5")
        self.assertEqual((gm.row, self.sel()[2]), (5, 5))
        # Close (a momentary pad): held while pressed
        self.cell(35, detail, "down")
        self.assertEqual(self.engine.presses[-1], (gm.cell_at(35).zctrl.symbol, True))
        self.cell(35, detail, "up")
        self.assertEqual(self.engine.presses[-1][1], False)
        # With the Qt Grid layout: its row in the panel, a press on another row requests it
        screen = FakeScreen(self.gd, self.state)
        screen.grid_layout = "grid"
        self.gd.shared_selection.report_grid_row(1, STEP_SECTION, 0, 4, "grid44")
        self.assertEqual(self.sel()[2], 4)
        screen.queue.clear()
        self.cell(31, detail, "press")                     # Step (row 5)
        self.assertEqual(screen.queue, [("grid_row", 1, 0, STEP_SECTION, 5)])
        # Closed: the page's row
        self.engine.overlay = None
        self.view("detail")
        self.gd.shared_selection.report_grid_row(1, STEP_SECTION, 0, 0, "grid44")
        self.report()
        self.assertEqual(cells(seen, M.HOST_CELL_ENABLED, 0, 6), [True] * 6)
        self.assertEqual(seen[M.HOST_CELL_NAME | 24 << 16], "", "the Steps widget's row again")


@unittest.skipUnless(grid_available(), f"no grid module in {zynstubs.UI_DIR} (zynthian-ui electra-grid)")
class JamEndToEndTest(unittest.TestCase):
    """The Maschine JAM in the core with zynthian's pages (as the reference host's EndToEndTest)"""

    def setUp(self):
        from zyngine.ctrldev.dbm_zynthian.bridge import ZynBridge
        from zyngine.ctrldev.dbm_zynthian.model import ZynthianModel
        self.grid = GridModule()
        self.gd = self.grid.__enter__()
        self.addCleanup(self.grid.__exit__)
        self.state = synth_state()
        self.screen = FakeScreen(self.gd, self.state)
        self.temp = tempfile.TemporaryDirectory(prefix="dbm-zynthian-hostpage-")
        self.addCleanup(self.temp.cleanup)
        self.midi_out = []
        model = ZynthianModel(self.state.chain_manager, palette=["#0000FF"], zynseq=None)
        self.bridge = ZynBridge(model, JAM, self.temp.name, "zynthian", midi_sink=self.midi_out.append)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.bridge.wait_for_startup()
        self.advance(1100)

    def advance(self, ms):
        for _ in range(0, ms, 10):
            self.screen.apply()         # the screen's GUI thread
            self.bridge.advance(10)

    def cc(self, control, value):
        self.bridge.receive(bytes([0xB0, control, value]))

    def pad(self, x, y):
        note = 36 + (7 - y) * 8 + x
        self.bridge.receive(bytes([0x90, note, 127]))
        self.bridge.receive(bytes([0x80, note, 0]))

    def led(self, x, y):
        note = 36 + (7 - y) * 8 + x
        return next((m[2] for m in reversed(self.midi_out) if len(m) == 3 and m[0] & 0xF0 == 0x90 and m[1] == note), None)

    def test_shared_selection(self):
        # Select + CONTROL: the host's pages (Select + SONG before the core had the snapshot view)
        surface = 39 if hasattr(protocol.Cmd, "SNAPSHOT_LOAD") else 30
        for control, value in ((50, 127), (surface, 127), (surface, 0), (50, 0)):
            self.cc(control, value)
        self.advance(200)
        notifications = self.bridge.take_notifications()
        self.assertTrue(any(n.startswith("Surface: ") for n in notifications), notifications)
        self.full_surface()
        self.assertEqual(self.bridge.core_errors(), [])

    def strip(self, index):
        """A swipe up on strip index (0-7) by its travel"""
        self.cc(20 + index, 127)
        for position in (30, 50, 70, 90):
            self.cc(8 + index, position)
            self.advance(30)
        self.cc(20 + index, 0)
        self.advance(100)

    def full_surface(self):
        """The full surface (HostPageSurface 8 8 8), mirrored: zynthian's screens a row of a 4 x 4
        page (Helm's 14 screens: pages of 4 rows) in pad rows 2-5 x pad columns 1-4, the section's
        host pages in pad row 1, the sections in row 8; the active set's cells on strips 1-8 (one
        row: the strips under its pads; two rows: 1-4 its upper row, 5-8 its lower one)"""
        synth = self.state.synth.controllers_dict
        selection = self.gd.shared_selection
        # Row 0 (S0: p00 mode0 toggle0 float0) active, its first cell selected (a level up); each
        # row (one of Helm's screens, a section of its own) in its section's colour as on the
        # screen; pad columns 5-8 off
        # NI's palette: 4 shades a colour (index % 4 the shade), so rows in different section
        # colours compare by shade: selected = active + 1, inactive = active - 1
        level = self.led(1, 1)
        shade = lambda x, y: self.led(x, y) % 4      # noqa: E731
        top = level % 4
        self.assertEqual(self.led(0, 1), level + 1, "row 0 active, p00 selected")
        self.assertEqual(shade(1, 2), top - 1, "row 1 outside the set (paging 4: a row)")
        self.assertEqual([self.led(x, 1) or 0 for x in (4, 5, 6, 7)], [0, 0, 0, 0])
        self.assertFalse(self.led(0, 5), "4 rows")
        # A press on mode1 (cell 5: row 1, column 1): the screen selects S1 and the cell; the JAM follows
        self.pad(1, 2)
        self.advance(100)
        self.assertEqual(selection.get(1)[1:3], (1, 1))
        self.assertEqual(synth["mode1"].get_value2label(), "square", "a list steps")
        self.assertEqual((shade(1, 2), shade(0, 2), shade(0, 1)), (top + 1, top, top - 1),
                         "row 1 active, mode1 selected")
        # The screen changes the selection (S2, its first cell): the JAM follows
        selection.report_page(1, 2, 0)
        self.advance(100)
        self.assertEqual((shade(0, 3), shade(1, 3), shade(1, 2)), (top + 1, top, top - 1))
        # Strip 1 turns the active row's first cell (p20) by its travel; strips 5-8 nothing (a
        # set of one row)
        values = {name: zctrl.value for name, zctrl in synth.items()}
        for index in (4, 7):
            self.strip(index)
        self.assertEqual({name: zctrl.value for name, zctrl in synth.items()}, values, "strips 5-8 off")
        self.strip(0)
        self.assertGreater(synth["p20"].value, 64)
        # The main encoder steps the sets: S3; from the page's last (S3) the next page's first
        # (S4, zynthian's page 4), back over it the last again
        self.cc(57, 1)
        self.advance(100)
        self.assertEqual(selection.get(1).page, 3)
        self.assertEqual((shade(0, 4), shade(1, 4), shade(0, 3)), (top + 1, top, top - 1))
        self.cc(57, 1)
        self.advance(100)
        self.assertEqual(selection.get(1).page, 4, "the next page")
        self.assertEqual(shade(0, 1), top + 1, "its first row active")
        self.cc(57, 127)
        self.advance(100)
        self.assertEqual(selection.get(1).page, 3, "back: the previous page's last row")
        self.assertEqual(shade(0, 4), top + 1)
        # PAGE RIGHT: the next page (S4-S7), its first row on the screen
        self.cc(93, 127)
        self.cc(93, 0)
        self.advance(100)
        self.assertEqual(selection.get(1).page, 4)
        # Paging 8 (a driver announced it): a set the window's two rows, both lit; strip 5 the
        # lower row's first cell; the encoder steps by the window
        from zyngine import zynthian_ctrl_paging as paging
        owner = object()
        paging.announce(owner, 8)
        self.addCleanup(paging.withdraw, owner)
        selection.report_page(1, 0, 0)
        self.advance(100)
        self.assertEqual((shade(0, 1), shade(1, 1), shade(1, 2), shade(1, 3)), (top + 1, top, top, top - 1),
                         "rows 0 and 1 the active set")
        before = synth["p10"].value
        self.strip(4)
        self.assertNotEqual(synth["p10"].value, before, "strip 5: S1's p10")
        self.cc(57, 1)
        self.advance(100)
        self.assertEqual(selection.get(1).page, 2, "the next window: S2 and S3")
        self.assertEqual((shade(1, 3), shade(1, 4), shade(1, 2)), (top, top, top - 1))


class CoreCapabilityTest(unittest.TestCase):
    """The host dims an off toggle itself only when the core doesn't draw HostCellOn (capability
    "hostCellOnDrawn", drivenbymoss 418a57c)"""

    def test_detection(self):
        from unittest import mock
        from zyngine.ctrldev.dbm_zynthian import host_page
        with mock.patch.object(protocol, "CORE_CAPABILITIES", frozenset({"hostCellOnDrawn"}), create=True):
            self.assertTrue(host_page.core_draws_cell_on())
        with mock.patch.object(protocol, "CORE_CAPABILITIES", frozenset(), create=True):
            self.assertFalse(host_page.core_draws_cell_on())


if __name__ == "__main__":
    unittest.main()
