"""The Anton engine (zyngine/zynthian_engine_anton.py, zyngine/zynthian_anton_runtime.py,
docs/anton-engine.md) against a fake of zynlibs/anton's wrapper: zctrls from recorded page
views (tests/unit/data/anton, recorded with electra-one ff9bc02: Send LFO's two pages,
Euclidean's Patterns and Ch 1-3), lane ranges, a library that can't be used, the one worker
(loads never overlap, never on the caller's thread), zctrls from anton_pages/anton_page_view, anton_set_value
from any thread, value events and their feedback rules, CONTROLS_CHANGED, ring overflow, lanes,
the state round trip, ANTON_EDEAD, the log ring."""

import json
import logging
import threading
import time
from pathlib import Path

import pytest

import zyngine.zynthian_engine_anton  # noqa: F401 (the module)
import sys
from zyngine import zynthian_anton_runtime as rtmod
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_processor import zynthian_processor
from zyngine.zynthian_modulation import ModulationManager
from zynlibs.anton.anton import AntonError, LaneRule, LaneSample, ANTON_EBUSY, ANTON_EDEAD, ANTON_EIO, ANTON_ENOSOURCE


def el():
    return sys.modules["zyngine.zynthian_engine_anton"]


DATA = Path(__file__).parent / "data" / "anton"
PAGES = {
    "Send LFO": json.loads((DATA / "sendlfo-pages.json").read_text()),
    "Euclidean": json.loads((DATA / "euclidean-pages.json").read_text()),
    # recorded with electra-one ccda557 (L3: custom, hasPaint, bounds): Patterns and Ch 1-3
    "Euclidean L3": json.loads((DATA / "euclidean-pages-l3.json").read_text()),
    # anton-ctrl's Grid_Test_Mini (API 11: an Electra One Mini preset, 4 x 2, context buttons)
    "Grid Test Mini": json.loads((DATA / "grid-test-mini-pages-native.json").read_text()),
}
# The page views of an editor project's layouts (a project without a recording of its own)
LAYOUT_PAGES = {"mk2": "Send LFO", "mini": "Grid Test Mini"}
FRAMES = DATA / "frames"


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class FakeZe:
    """anton.anton's calls, the firmware replaced by recorded page views"""

    def __init__(self, path):
        self.path = path
        self.created = None
        self.sources = {}           # slot => {"preset", "jackname", "jack_out", "views"}
        self.busy = threading.Lock()
        self.calls = []             # (call, thread name, args)
        self.load_delay = 0.0
        self.values = []
        self.views = []
        self.lanes_ring = []        # LaneSample, or (slot, name, value, _) as a sample now (ids by name)
        self.lane_seq = 0
        self.lane_seqs = {}         # lane_id => the untimed entries' last lane_seq
        self.lane_ids = {}          # (slot, name) => lane_id of the untimed entries
        self.readers = []           # FakeLaneReader (API 14), open or closed
        self.log = []
        self.overflow = {"values": False, "view": False, "lanes": False}
        self.lane_info = []
        self.set_values = []
        self.dead = False
        self.destroyed = False
        self.states = {}
        self.watches = []           # (slot, control, on, timeout)
        self.frames = {}            # (slot, control) => (bytes, generation)
        self.frame_reads = []
        self.touches = []
        self.pots = []              # (slot, control, pot, event, delta, timeout)
        self.no_callbacks = set()   # widgets whose scripts set no knob / touch callbacks (API 4 flags)
        self.port_maps = {}         # slot => the port map given (API 10), kept across loads and restores
        self.default_routes = {"midi2": "chain"}    # the default: the preset's device on port 2
        self.layouts = {}           # slot => the layout set (API 11, anton_source_layout), kept across loads
        self.loaded_layouts = {}    # slot => the layout the last load placed
        self.switches = []          # (slot, pot, down, timeout) (API 11, anton_switch_pot)
        self.control_switches = []  # (slot, control, pot, down, timeout) (API 12, anton_switch_control)
        self.switch_error = None    # an ANTON_E* anton_switch_control raises at once (a test's)

    def _call(self, name, *args):
        self.calls.append((name, threading.current_thread().name, args))
        if self.dead:
            raise AntonError(name, ANTON_EDEAD, "the runtime has stopped")

    def version(self):
        return "0.1.0 fake"

    def alive(self):
        return not self.dead

    def create(self, directory, **options):
        self._call("create", directory)
        self.created = dict(options, directory=directory)
        return self

    def destroy(self):
        self.destroyed = True

    def _exclusive(self, name, slot, work):
        """Loads, unloads and restores may not overlap (ANTON_EBUSY)"""
        if not self.busy.acquire(blocking=False):
            raise AntonError(name, ANTON_EBUSY, "another load is under way")
        try:
            time.sleep(self.load_delay)
            work()
        finally:
            self.busy.release()

    def source_layout(self, slot, layout="auto"):
        self._call("source_layout", slot, layout)
        if layout not in (None, "auto", "mk2", "mini"):
            raise AntonError("anton_source_layout", -1, f"no layout {layout}")
        self.layouts[slot] = layout or "auto"
        return 0

    def _project_layout(self, slot, preset):
        """The layout an editor project's load places (as eproj_convert: auto the mk2 one when it
        has controls), None: no layouts (an .epr, a recording's stand-in); ANTON_EIO without it"""
        try:
            data = json.loads(Path(preset).read_text())
        except (OSError, ValueError):
            return None
        layouts = {l.get("targetDevice"): l for l in (data.get("layouts") or []) if isinstance(l, dict)}
        if not layouts or not str(preset).endswith(".eproj"):
            return None
        want = self.layouts.get(slot, "auto")
        if want == "auto":
            want = "mk2" if layouts.get("mk2", {}).get("slots") else "mini"
        if not layouts.get(want, {}).get("slots"):
            raise AntonError("anton_source_load", ANTON_EIO, f"the project has no {want} layout with controls")
        return want

    def source_load(self, slot, preset, lua=None, jackname=None, jack_out=0, timeout_ms=30000):
        self._call("source_load", slot, preset, jackname, jack_out, timeout_ms)
        name = Path(preset).stem.replace("_", " ")
        layout = self._project_layout(slot, preset)
        self.loaded_layouts[slot] = layout
        views = PAGES.get(name) or PAGES[LAYOUT_PAGES.get(layout, "Send LFO")]
        self._exclusive("anton_source_load", slot, lambda: self.sources.__setitem__(
            slot, {"preset": preset, "jackname": jackname, "jack_out": jack_out,
                   "views": json.loads(json.dumps(views))}))
        self.views.append((slot, 3, 0, 0))     # CONTROLS_CHANGED after every load
        return 0

    def source_unload(self, slot, timeout_ms=10000):
        self._call("source_unload", slot)
        self._exclusive("anton_source_unload", slot, lambda: (self.sources.pop(slot, None),
                                                               self.port_maps.pop(slot, None)))
        return 0

    PORT_IDS = ("usbdev1", "usbdev2", "ctrl", "midi1", "midi2", "usbhost1", "usbhost2")
    PORT_JACK = {"usbdev1": "Port 1 out", "usbdev2": "Port 2 out", "ctrl": "CTRL out", "midi1": "MIDI 1 out",
                 "midi2": "MIDI 2 out", "usbhost1": "usbhost1", "usbhost2": "usbhost2"}

    def source_ports(self, slot, map=None, timeout_ms=2000):
        """API 10: the doubling check (EREFUSED), the map kept until replaced, CONTROLS_CHANGED"""
        self._call("source_ports", slot, map, timeout_ms)
        self._source("anton_source_ports", slot)
        if isinstance(map, str):
            map = json.loads(map) if map not in ("", "null") else None
        if map is not None:
            chained = {}
            for pid, out in (map.get("outputs") or {}).items():
                if pid not in self.PORT_IDS:
                    raise AntonError("anton_source_ports", -1, f"no output {pid}")
                if out.get("to") == "chain" and pid[-1].isdigit():
                    chained.setdefault(pid[-1], []).append(pid)
            for number, ids in chained.items():
                if len(ids) > 1 and not map.get("merge"):
                    raise AntonError("anton_source_ports", -6, f"{' and '.join(ids)} both to the chain "
                                     f"(port {number}) without \"merge\": true")
        self.port_maps[slot] = json.loads(json.dumps(map)) if map is not None else None
        self.views.append((slot, 3, 0, 0))
        return 0

    def _ports_stats(self, slot):
        given = self.port_maps.get(slot)
        outputs = {}
        for pid in self.PORT_IDS:
            name = self.sources[slot]["jackname"]
            if given is None:
                to, label = self.default_routes.get(pid, "port"), ""
            else:
                out = (given.get("outputs") or {}).get(pid, {})
                to, label = out.get("to", "port"), out.get("label", "")
            outputs[pid] = {"to": to, "label": label, "jackPort": f"{name}:{self.PORT_JACK[pid]}"}
        return {"given": given is not None, "merge": bool(given and given.get("merge")), "dropped": 0,
                "outputs": outputs, "inputs": (given or {}).get("inputs", {})}

    def _source(self, name, slot):
        if slot not in self.sources:
            raise AntonError(name, ANTON_ENOSOURCE, "no source in that slot")
        return self.sources[slot]

    def pages(self, slot, timeout_ms=2000):
        self._call("pages", slot)
        views = self._source("anton_pages", slot)["views"]
        recorded = {v["page"]["id"] for v in views}     # the recordings have some pages only
        current = self.sources[slot].get("current", views[0]["page"]["id"])
        return {"current": current, "device": (views[0].get("grid") or {}).get("device", "mk2"),
                "pages": [p for p in views[0]["pages"] if p["id"] in recorded]}

    def page_view(self, slot, page=0, timeout_ms=2000):
        self._call("page_view", slot, page)
        if page == 0:       # the current page
            page = self.pages(slot)["current"]
        for view in self._source("anton_page_view", slot)["views"]:
            if view["page"]["id"] == page:
                for c in view.get("controls", []):     # API 4's flags (the L3 recording has none)
                    widget = bool(c.get("custom")) and bool(c.get("hasPaint")) and c.get("id") not in self.no_callbacks
                    c.setdefault("hasPotCallback", widget)
                    c.setdefault("hasTouchCallback", widget)
                return view
        raise AntonError("anton_page_view", -6, "no such page")

    def detail_close(self, slot, timeout_ms=1000):
        """API 15: the detail page shown closes (an ANTON_VIEW_OVERLAY close follows); EREFUSED
        without one, only to a caller that waits (as the library)"""
        self._call("detail_close", slot, timeout_ms)
        source = self._source("anton_detail_close", slot)
        overlay = source["views"][0].get("overlay")
        if overlay is None:
            if timeout_ms:
                raise AntonError("anton_detail_close", -6, "no detail page shows")
            return 0
        self.script_detail(slot, None)
        return 0

    def script_detail(self, slot, overlay):
        """A script's pages.showDetail (overlay: the page view's "overlay") or closeDetail (None):
        every page view's "overlay", one ANTON_VIEW_OVERLAY (a close before a new open)"""
        source = self._source("script", slot)
        old = source["views"][0].get("overlay")
        if old == overlay:
            return
        for view in source["views"]:
            view["overlay"] = overlay
        if old is not None:
            self.views.append((slot, 7, old["page"], 0))
        if overlay is not None:
            self.views.append((slot, 7, overlay["page"], 1))

    def set_value(self, slot, control, value, value_id=None, timeout_ms=1000):
        self._call("set_value", slot, control, value, value_id, timeout_ms)
        self.set_values.append((slot, control, value_id, value, timeout_ms))
        return 0

    def _ring(self, attr, key):
        """API 4: a dead runtime's rings hand out what is left, then ANTON_EDEAD"""
        entries, items = getattr(self, attr), list(getattr(self, attr))
        del entries[:len(items)]
        overflow, self.overflow[key] = self.overflow[key], False
        if self.dead and not items:
            raise AntonError("anton_read_" + key, ANTON_EDEAD, "the runtime has stopped")
        return items, overflow

    def read_values(self):
        return self._ring("values", "values")

    def read_view(self):
        return self._ring("views", "view")

    def lane_reader(self, rules=()):
        """API 14: a reader of its own (one in these tests, as the runtime has)"""
        self._call("lane_reader_open")
        self.readers.append(FakeLaneReader(self, rules))
        return self.readers[-1]

    def _lane_sample(self, item):
        """A ring entry as a LaneSample: a tuple (slot, name, value, _) becomes a sample now with
        the next seq, its lane's id (anton_lanes' "id" in lane_info, else one of its own) and
        lane_seq"""
        if isinstance(item, LaneSample):
            return item
        slot, name, value = item[:3]
        lane_id = next((i["id"] for i in self.lane_info
                        if i.get("slot") == slot and i.get("name") == name and "id" in i), None)
        if lane_id is None:
            lane_id = self.lane_ids.setdefault((slot, name), 1000 + len(self.lane_ids))
        self.lane_seq += 1
        lane_seq = self.lane_seqs[lane_id] = self.lane_seqs.get(lane_id, -1) + 1
        return LaneSample(slot, lane_id, name, time.monotonic_ns() // 1000, None, value, self.lane_seq,
                          lane_seq, False)

    def stats(self):
        self._call("stats")
        return {"api": 10, "sources": [{"slot": slot, "ports": self._ports_stats(slot)} for slot in self.sources]}

    def read_log(self):
        lines, self.log = self.log, []
        return lines, False

    def lanes(self, slot=-1, timeout_ms=2000):
        self._call("lanes", slot)
        return [lane for lane in self.lane_info if slot < 0 or lane["slot"] == slot]

    def state_get(self, slot, path, timeout_ms=10000):
        self._call("state_get", slot, path, timeout_ms)
        source = self._source("anton_state_get", slot)
        state = {"format": "electra-state", "version": 1, "foreground": 72, "presets": [
            {"slot": slot + 1, "name": Path(source["preset"]).stem, "pinned": True, "foreground": False,
             "suspended": False, "epr": '{"version":2,"name":"x"}', "lua": "print('hi')", "values": {"v": 1}}]}
        Path(path).write_text(json.dumps(state))
        return 0

    def widget_watch(self, slot, control, on=True, timeout_ms=2000):
        self._call("widget_watch", slot, control, on, timeout_ms)
        self._source("anton_widget_watch", slot)
        self.watches.append((slot, control, bool(on), timeout_ms))
        return 0

    def widget_frame(self, slot, control):
        self._call("widget_frame", slot, control)
        self.frame_reads.append((slot, control))
        return self.frames.get((slot, control), (b"", 0))

    def touch_control(self, slot, control, event, x, y, touch_id=0, timeout_ms=1000):
        self._call("touch_control", slot, control, event, x, y, touch_id, timeout_ms)
        self.touches.append((slot, control, event, x, y, touch_id, timeout_ms))
        return 0

    def pot_control(self, slot, control, pot, event, delta=0, timeout_ms=1000):
        self._call("pot_control", slot, control, pot, event, delta, timeout_ms)
        self.pots.append((slot, control, pot, event, delta, timeout_ms))
        if control in self.pot_refused and timeout_ms:
            raise AntonError("anton_pot_control", -6, "no callback takes the event")
        return 0

    def switch_pot(self, slot, pot, down, timeout_ms=1000):
        self._call("switch_pot", slot, pot, down, timeout_ms)
        self._source("anton_switch_pot", slot)
        if not 1 <= pot <= 12:
            raise AntonError("anton_switch_pot", -1, "no such pot")
        self.switches.append((slot, pot, bool(down), timeout_ms))
        return 0

    def switch_control(self, slot, control, pot, down, timeout_ms=1000):
        """API 12: a push to a control by id on any page; the current page stays. EINVAL / EREFUSED
        (the pot not one of the control's inputs; no such control or switch callback) only to a
        caller that waits (timeout_ms > 0), as the library"""
        self._call("switch_control", slot, control, pot, down, timeout_ms)
        source = self._source("anton_switch_control", slot)
        if not 1 <= pot <= 12:
            raise AntonError("anton_switch_control", -1, "no such pot")
        if self.switch_error is not None:
            raise AntonError("anton_switch_control", self.switch_error, "refused")
        if timeout_ms:
            c = next((c for v in source["views"] for c in v.get("controls", []) if c.get("id") == control), None)
            if c is None or not c.get("hasSwitchCallback"):
                raise AntonError("anton_switch_control", -6, "no such control or no switch callback")
            if pot not in [i.get("potId") for i in c.get("inputs") or []]:
                raise AntonError("anton_switch_control", -1, "the pot is not one of the control's inputs")
        self.control_switches.append((slot, control, pot, bool(down), timeout_ms))
        return 0

    def script_switch_page(self, slot, page):
        """A script's commands.run("switchPage", page) (or the "< PAGE >" buttons): the source's
        current page, one ANTON_VIEW_PAGE_SWITCHED when it changed (API 12)"""
        source = self._source("script", slot)
        if self.pages(slot)["current"] == page:
            return
        source["current"] = page
        self.views.append((slot, 2, page, 0))

    def state_set(self, slot, path, timeout_ms=30000):
        self._call("state_set", slot, path, timeout_ms)
        state = json.loads(Path(path).read_text())
        self._exclusive("anton_state_set", slot, lambda: self.states.__setitem__(slot, state))
        self.views.append((slot, 3, 0, 0))
        return 0


class FakeChainManager:
    def clear_midi_binding(self, processor, symbol):
        pass

    def add_default_midi_binding(self, zctrl, processor):
        pass


def lane(slot, lane_id, name, time_us, value, lane_seq, lost=False, seq=0):
    """An API 14 LaneSample (by keyword: the fields in their order)"""
    return LaneSample(slot=slot, lane_id=lane_id, name=name, time_us=time_us, jack_frames=None, value=value,
                      seq=seq, lane_seq=lane_seq, lost=lost)


class FakeLaneReader:
    """anton.LaneReader (API 14) on FakeZe's lanes_ring: its rules applied (by id, or slot and
    name; no decimation: tests give the samples a rule would keep), the others read and dropped;
    ze.overflow["lanes"] is this reader's overflow"""

    def __init__(self, ze, rules=()):
        self.ze = ze
        self.rule_list = []
        self.closed = False
        self.reads = 0
        if rules:
            self.rules(rules)

    def rules(self, rules=()):
        self.ze._call("lane_rules", list(rules))
        self.rule_list = list(rules)
        return 0

    def _match(self, sample):
        if not self.rule_list:
            return True
        for rule in self.rule_list:
            if rule.lane_id:
                if rule.lane_id == sample.lane_id:
                    return True
            elif rule.slot in (-1, sample.slot) and rule.name in ("", sample.name):
                return True
        return False

    def read(self, max_samples=None):
        assert not self.closed
        self.reads += 1
        items, overflow = self.ze._ring("lanes_ring", "lanes")
        return [s for s in map(self.ze._lane_sample, items) if self._match(s)], overflow

    def close(self):
        self.ze._call("lane_reader_close")
        self.closed = True


class FakeStateManager:
    def __init__(self):
        self.chain_manager = FakeChainManager()
        self.modulation = ModulationManager(self)


@pytest.fixture
def lib(monkeypatch, tmp_path):
    """The library backend with a fake wrapper; the runtime made anew for each test"""
    monkeypatch.setattr(zynthian_engine, "my_data_dir", str(tmp_path / "my-data"))
    monkeypatch.setattr(rtmod.zynthian_paths, "my_data_dir", str(tmp_path / "my-data"))
    monkeypatch.setattr(el(), "LANE_RELIST", (0.05,))
    monkeypatch.setattr(rtmod, "POLL_PERIOD", 3600)     # the tests poll themselves
    notices = []
    monkeypatch.setattr(rtmod, "notify", notices.append)
    state = {"ze": None, "fail": None, "notices": notices, "engines": []}

    def load(path):
        if state["fail"]:
            raise state["fail"]
        state["ze"] = FakeZe(path)
        return state["ze"]

    monkeypatch.setattr(rtmod, "load_wrapper", load)
    rtmod._reset_for_tests()

    def make(jackname="anton-01"):
        engine = el().zynthian_engine_anton(FakeStateManager(), jackname=jackname)
        state["engines"].append(engine)
        return engine

    state["make"] = make
    yield state
    for engine in state["engines"]:
        engine.stop()
    rtmod._reset_for_tests()


def add_processor(engine, proc_id=7):
    processor = zynthian_processor("AT", {"TYPE": "MIDI Tool", "NAME": "Anton"}, proc_id)
    processor.set_engine(engine)
    return processor


def preset(tmp_path, name):
    fpath = tmp_path / f"{name}.eproj"
    fpath.write_text("{}")
    return [str(fpath), 0, name, "eproj", fpath.name]


def poll():
    rtmod.current_runtime().poll()


def drain_worker():
    rtmod.current_runtime().worker.submit(lambda: None).result()


# ---------------------------------------------------------------------------
# Page views and lanes
# ---------------------------------------------------------------------------

def test_send_lfo_pages_become_zctrls_and_screens():
    params, screens = el().params_from_pages(PAGES["Send LFO"])
    by_symbol = {p.symbol: p for p in params}
    # The text box (PIPE NAME) is no controller
    assert "e20" not in by_symbol
    # A list: its items as labels, the zctrl's value is the item's index
    output = by_symbol["e21"]
    assert output.kind == "list" and output.options["labels"][0] == "USB Dev 1"
    assert output.options["ticks"] == list(range(len(output.options["labels"])))
    assert output.to_anton(2) == output.items[2]
    # A momentary pad is a trigger
    assert by_symbol["e27"].kind == "trigger"
    # Screens of at most 4, named after the page, in page order
    assert screens[0][0] == "LFO" and all(len(s[1]) <= 4 for s in screens)
    assert [s[0] for s in screens if s[0].startswith("Config")][0] == "Config"
    assert all(p.options["group_name"] in ("LFO", "Config") for p in params)


def test_euclidean_multi_value_controls_get_one_zctrl_per_value():
    params, screens = el().params_from_pages(PAGES["Euclidean"])
    by_symbol = {p.symbol: p for p in params}
    patterns = [p for p in params if p.cid == 1]
    assert len(patterns) == 16 and by_symbol["e1_quick1"].name == "PATTERNS quick1"
    assert by_symbol["e1_quick1"].options["value_min"] == -100
    tempo = by_symbol["e3"]
    assert tempo.kind == "number" and (tempo.options["value_min"], tempo.options["value_max"]) == (20, 300)
    assert by_symbol["e3"].to_anton(400) == 300
    symbols = [s for screen in screens for s in screen[1]]
    assert len(symbols) == len(set(symbols))


def test_lane_ranges_follow_what_is_observed():
    lane = el().Lane(1, 1, "lfo")
    lane.observe(0.3)
    assert lane.range == "0..1"
    lane.observe(-0.4)
    assert lane.range == "-1..1" and lane.normalise(-2) == -1.0
    lane.observe(3.0)
    assert lane.range == "raw" and lane.normalise(3.0) == 1.0 and lane.normalise(-0.4) == 0.0


def test_a_declared_lane_range_wins_over_what_is_observed():
    # anton_lanes "declared" (API 10): the modulation engine's range, before any sample
    lane = el().Lane(1, 1, "LFO")
    lane.declare("-1..1")
    assert lane.range == "-1..1"
    lane.observe(0.3)                           # an LFO's first half cycle
    assert lane.range == "-1..1" and lane.normalise(-0.5) == -0.5
    lane.declare(None)                          # dropped (offset + depth leave -1..1): observed
    assert lane.range == "0..1"
    lane.declare("raw")                         # not a declaration zynthian knows
    assert lane.declared is None and lane.range == "0..1"
    unipolar = el().Lane(1, 1, "Env")
    unipolar.declare("0..1")
    unipolar.observe(0.0)
    assert unipolar.range == "0..1" and unipolar.normalise(-0.2) == 0.0


# ---------------------------------------------------------------------------
# The library
# ---------------------------------------------------------------------------

def test_the_library_path(monkeypatch, tmp_path):
    monkeypatch.setenv("ZYNTHIAN_ANTON_LIB", "/dev/libanton.so")
    assert rtmod.library_path() == "/dev/libanton.so"
    monkeypatch.delenv("ZYNTHIAN_ANTON_LIB")
    (tmp_path / "libanton.so").write_text("")
    monkeypatch.setattr(rtmod.zynthian_paths, "lib_dir", str(tmp_path))
    assert rtmod.library_path() == str(tmp_path / "libanton.so")
    (tmp_path / "libanton.so.1").write_text("")
    assert rtmod.library_path() == str(tmp_path / "libanton.so.1")     # the soname first
    monkeypatch.setattr(rtmod.zynthian_paths, "lib_dir", str(tmp_path / "none"))
    monkeypatch.setattr(rtmod.zynthian_paths, "ui_dir", str(tmp_path / "none"))
    assert rtmod.library_path() == "libanton.so.1"    # the dynamic linker's search (the package)


def test_one_runtime_created_on_the_worker_with_the_options(lib):
    engine = lib["make"]()
    ze = lib["ze"]
    assert ze.created["transport"] == 1 and ze.created["clock_port"] == 3 and ze.created["lane_rate"] == 200
    assert ze.created["directory"].endswith("my-data/anton/runtime")
    assert [c[1] for c in ze.calls if c[0] == "create"] == ["anton worker_0"]
    engine2 = lib["make"]("anton-02")
    assert lib["ze"] is ze and engine.lib is engine2.lib
    assert (engine.lib_slot, engine2.lib_slot) == (0, 1)    # anton-NN: slot NN - 1


@pytest.mark.parametrize("error", [OSError("libanton.so: cannot open shared object file"),
                                   RuntimeError("libanton API 3, the wrapper speaks 4"),
                                   AntonError("anton_create", -7, "the firmware did not boot")])
def test_a_library_that_cant_be_used_makes_no_processor_and_says_so_once(lib, error):
    lib["fail"] = error
    with pytest.raises(rtmod.AntonUnavailable, match="Lua Sources engine unavailable"):
        lib["make"]()
    with pytest.raises(rtmod.AntonUnavailable, match="Lua Sources engine unavailable"):
        lib["make"]("anton-02")
    assert len(lib["notices"]) == 1 and lib["notices"][0].startswith("Lua Sources engine unavailable: ")
    assert str(error).split(":")[0] in lib["notices"][0] or "firmware" in lib["notices"][0]


# ---------------------------------------------------------------------------
# Loads on the worker
# ---------------------------------------------------------------------------

def test_loads_run_on_the_one_worker_and_never_overlap(lib, tmp_path):
    engines = [lib["make"](f"anton-0{i}") for i in (1, 2, 3)]
    processors = [add_processor(e, 7 + i) for i, e in enumerate(engines)]
    lib["ze"].load_delay = 0.05
    results = []
    threads = [threading.Thread(target=lambda e=e, p=p: results.append(e.set_preset(p, preset(tmp_path, "Euclidean"))))
               for e, p in zip(engines, processors)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [True, True, True]     # no ANTON_EBUSY: serialised
    loads = [c for c in lib["ze"].calls if c[0] == "source_load"]
    assert len(loads) == 3 and {c[1] for c in loads} == {"anton worker_0"}
    assert sorted(c[2][2] for c in loads) == ["anton-01", "anton-02", "anton-03"]
    assert all(c[2][3] == 3 for c in loads)  # jack_out din1


def test_a_preset_load_gives_regenerates_the_zctrls_from_every_page(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    assert engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    params, screens = el().params_from_pages(PAGES["Euclidean"])
    assert [p.symbol for p in engine.params] == [p.symbol for p in params]
    assert engine._ctrl_screens == screens
    assert "e1_quick1" in processor.controllers_dict
    # Every page read by its id, no paging
    assert [c[2][1] for c in lib["ze"].calls if c[0] == "page_view"] == [v["page"]["id"] for v in PAGES["Euclidean"]]
    assert engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    assert "e21" in processor.controllers_dict and "e1_quick1" not in processor.controllers_dict


def test_zctrl_changes_queue_ze_set_value_with_the_send_value(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    tempo = processor.controllers_dict["e3"]
    tempo.set_value(140)
    assert (0, 3, "value", 140, 0) in lib["ze"].set_values      # timeout 0, on the caller's thread
    assert [c[1] for c in lib["ze"].calls if c[0] == "set_value"] == [threading.current_thread().name]
    humanize = processor.controllers_dict["e281"]
    humanize.set_value(50)
    humanize.mod_offset = 0.2
    humanize.send_effective()
    assert lib["ze"].set_values[-1][3] == 70
    # Lists send the item's value, triggers press and release
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    processor.controllers_dict["e21"].set_value(4)
    assert lib["ze"].set_values[-1][3] == engine.params_by_symbol["e21"].items[4]
    processor.controllers_dict["e27"].set_value(1)
    assert [v[3] for v in lib["ze"].set_values[-2:]] == [1, 0]


def test_value_events_follow_m4s_feedback_rules(lib, tmp_path, monkeypatch):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    tempo = processor.controllers_dict["e3"]
    tempo.set_value(140)
    ze = lib["ze"]
    ze.values.append((0, 3, "value", 99.0, 99, 0, "99"))     # its echo (origin internal)
    poll()
    assert tempo.value == 140
    ze.values.append((0, 3, "value", 98.0, 98, 2, "98"))     # Lua, within FB_HOLD of the change
    poll()
    assert tempo.value == 140
    monkeypatch.setattr(el(), "FB_HOLD", 0.0)
    ze.values.append((0, 3, "value", 97.0, 97, 2, "97"))
    ze.values.append((5, 3, "value", 11.0, 11, 2, "11"))     # another slot's: not this engine's
    poll()
    assert tempo.value == 97
    humanize = processor.controllers_dict["e281"]
    humanize.set_value(50)
    humanize.mod_offset = 0.2
    ze.values.append((0, 281, "value", 10.0, 10, 2, "10"))   # modulated: ignored
    poll()
    assert humanize.value == 50


def test_controls_changed_regenerates_only_when_the_controls_changed(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    refreshed = []
    real = processor.refresh_controllers
    processor.refresh_controllers = lambda *a, **k: refreshed.append(1) or real(*a, **k)
    poll()                       # the load's CONTROLS_CHANGED: nothing new
    drain_worker()
    assert refreshed == []
    # Lua renames a control
    ze = lib["ze"]
    ze.sources[0]["views"][0]["controls"][0]["name"] = "SPEED"
    ze.views.append((0, 3, 0, 0))
    poll()
    drain_worker()
    assert refreshed == [1] and processor.controllers_dict["e1"].name == "SPEED"
    # Read on the worker
    assert [c for c in ze.calls if c[0] == "page_view"][-1][1] == "anton worker_0"
    # only a group changes (Lua's setLabel / setVisible: electra-one 6d0fe2e): the pages again,
    # the zctrls as they were
    group = {"id": 7, "name": "LFO", "color": "F45C51", "variant": "highlighted", "visible": True,
             "bounds": [14, 6, 158, 16], "cell": {"row": 1, "column": 1}, "span": {"columns": 1, "rows": 1}}
    ze.sources[0]["views"][0]["groups"] = [group]
    ze.views.append((0, 3, 0, 0))
    poll()
    drain_worker()
    assert len(refreshed) == 2 and [g["name"] for g in engine.get_anton_pages()[0]["groups"]] == ["LFO"]
    group["visible"] = False
    ze.views.append((0, 3, 0, 0))
    poll()
    drain_worker()
    assert len(refreshed) == 3 and engine.get_anton_pages()[0]["groups"] == []


def test_a_ring_overflow_rereads_the_page_views(lib, tmp_path, monkeypatch):
    monkeypatch.setattr(el(), "FB_HOLD", 0.0)
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    tempo = processor.controllers_dict["e3"]
    ze = lib["ze"]
    for view in ze.sources[0]["views"]:
        for c in view["controls"]:
            if c["id"] == 3:
                c["values"][0]["value"] = 133
    ze.overflow["values"] = True
    poll()
    drain_worker()
    assert tempo.value == 133
    assert rtmod.current_runtime().stats["resyncs"] == 1


def test_lanes_become_modulation_sources_with_m4s_ids(lib, tmp_path):
    engine = lib["make"]("anton-03")
    processor = add_processor(engine)
    ze = lib["ze"]
    ze.lane_info = [{"slot": 2, "bank": 1, "bankSlot": 3, "name": "output", "samples": 9, "min": -0.9, "max": 0.95,
                     "range": "-1..1"},
                    {"slot": 0, "bank": 1, "bankSlot": 1, "name": "other", "samples": 1, "min": 0, "max": 1,
                     "range": "0..1"}]
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    modulation = engine.state_manager.modulation
    sid = "proc:7:1.1.output"       # M4's id: bank 1 slot 1 whatever the runtime slot
    assert wait_for(lambda: modulation.get_source(sid) is not None)
    assert modulation.get_source(sid).bipolar
    assert modulation.get_source("proc:7:1.1.other") is None     # another slot's
    modulation.add_binding(sid, (7, "e1"), depth=0.5)              # bound: its samples are read
    ze.lanes_ring.append((2, "output", 0.5, 10))
    # A pipe the script makes later: its sample (read while a UI shows the sources' values) asks
    # for the list again, the list takes it
    modulation.watch_sources()
    ze.lane_info.append({"slot": 2, "bank": 1, "bankSlot": 3, "name": "ramp", "samples": 1, "min": 0.25,
                         "max": 0.25, "range": "0..1"})
    ze.lanes_ring.append((2, "ramp", 0.25, 1))
    poll()
    assert modulation.get_source(sid).get_value(0) == pytest.approx(0.5)
    assert wait_for(lambda: modulation.get_source("proc:7:1.1.ramp") is not None)
    ze.lanes_ring.append((2, "ramp", 0.3, 2))
    poll()
    assert modulation.get_source("proc:7:1.1.ramp").get_value(0) == pytest.approx(0.3)
    engine.stop()
    assert modulation.get_source(sid) is None
    assert ("source_unload", "anton worker_0", (2,)) in ze.calls


def test_declared_lanes_are_bipolar_from_their_first_sample(lib, tmp_path, monkeypatch):
    # The modulation presets (anton-ctrl presets/Automation): a sample can come before the lane
    # list; the source waits for the list (read at once) and takes its declared range, so an LFO
    # starting at +0.3 is never offered as unipolar
    monkeypatch.setattr(el(), "LANE_RELIST", (3600,))
    engine = lib["make"]("anton-01")
    processor = add_processor(engine)
    ze = lib["ze"]
    ze.lane_info = [{"slot": 0, "bank": 1, "bankSlot": 1, "name": "LFO 1", "samples": 0, "min": None,
                     "max": None, "range": "-1..1", "declared": "-1..1"},
                    {"slot": 0, "bank": 1, "bankSlot": 1, "name": "Env", "samples": 0, "min": None,
                     "max": None, "range": "0..1", "declared": "0..1"}]
    modulation = engine.state_manager.modulation
    registered = []
    register = modulation.register_source
    monkeypatch.setattr(modulation, "register_source",
                        lambda source: (registered.append((source.id, source.bipolar)), register(source)))
    modulation.watch_sources()      # (a UI shows the values: every lane read)
    engine.set_preset(processor, preset(tmp_path, "Dual LFO"))
    ze.lane_info.append({"slot": 0, "bank": 1, "bankSlot": 1, "name": "plain", "samples": 1, "min": 0.5,
                         "max": 0.5, "range": "0..1"})     # a plain pipe: no declaration
    ze.lanes_ring.append((0, "LFO 1", 0.3, 1))
    ze.lanes_ring.append((0, "plain", 0.5, 1))
    poll()
    assert wait_for(lambda: modulation.get_source("proc:7:1.1.plain") is not None)
    assert ("proc:7:1.1.LFO 1", True) in registered and ("proc:7:1.1.Env", False) in registered
    assert ("proc:7:1.1.LFO 1", False) not in registered
    assert modulation.get_source("proc:7:1.1.LFO 1").name == "Dual LFO: LFO 1"
    assert not modulation.get_source("proc:7:1.1.plain").bipolar
    assert [c for c in ze.calls if c[0] == "lanes"]             # the list, read at the load
    ze.lanes_ring.append((0, "LFO 1", 0.6, 2))
    poll()
    source = modulation.get_source("proc:7:1.1.LFO 1")
    assert source.bipolar and source.get_value(0) == pytest.approx(0.6)


def test_a_preset_change_offers_only_the_new_presets_lanes(lib, tmp_path, monkeypatch):
    # Basic LFO -> Dual LFO -> Envelope: the old preset's lanes go with it, also when its last
    # samples are still in the ring or a lane list read for it comes late; the new ones are named
    # after the new preset; bindings to the old ones stay (dormant)
    monkeypatch.setattr(el(), "LANE_RELIST", (3600,))
    engine = lib["make"]("anton-01")
    processor = add_processor(engine)
    ze = lib["ze"]
    modulation = engine.state_manager.modulation

    def info(name, declared):
        return {"slot": 0, "bank": 1, "bankSlot": 1, "name": name, "samples": 0, "min": None,
                "max": None, "range": declared, "declared": declared}

    def sources():
        return sorted((s["id"], s["name"], s["bipolar"]) for s in modulation.get_sources())

    ze.lane_info = [info("LFO", "-1..1")]
    engine.set_preset(processor, preset(tmp_path, "Basic LFO"))
    assert wait_for(lambda: sources() == [("proc:7:1.1.LFO", "Basic LFO: LFO", True)])
    modulation.add_binding("proc:7:1.1.LFO", (7, "e1"), depth=0.5)

    ze.lanes_ring.append((0, "LFO", 0.4, 5))        # Basic LFO's last sample, read after the change
    ze.lane_info = [info("LFO 1", "-1..1"), info("LFO 2", "-1..1")]
    engine.set_preset(processor, preset(tmp_path, "Dual LFO"))
    poll()
    assert wait_for(lambda: len(sources()) == 2)
    assert sources() == [("proc:7:1.1.LFO 1", "Dual LFO: LFO 1", True),
                         ("proc:7:1.1.LFO 2", "Dual LFO: LFO 2", True)]

    # A sample between the unload and the next load (the source closed): dropped
    engine._unregister_lanes()
    engine.on_lane(1, 1, "LFO 1", 0.2)
    assert sources() == [] and engine.get_lanes() == []
    # A list read for an earlier load, finished after it: no lanes of its own
    engine._lanes_listed(engine.lane_gen - 1)
    assert not engine.lanes_listed

    ze.lane_info = [info("Env", "0..1")]
    engine.set_preset(processor, preset(tmp_path, "Envelope"))
    ze.lanes_ring.append((0, "Env", 0.0, 1))
    poll()
    assert wait_for(lambda: len(sources()) == 1)
    assert sources() == [("proc:7:1.1.Env", "Envelope: Env", False)]
    assert [l["name"] for l in engine.get_lanes()] == ["Env"]
    assert [b.source_id for b in modulation.get_bindings()] == ["proc:7:1.1.LFO"]    # dormant


def lane_info(name, lane_id, declared="-1..1", slot=0):
    return {"slot": slot, "bank": 1, "bankSlot": 1, "name": name, "id": lane_id, "samples": 0, "min": None,
            "max": None, "range": declared, "declared": declared}


def load_lanes(lib, tmp_path, monkeypatch, infos, name="Basic LFO", bind=()):
    """An engine with a preset whose lanes are infos, the lanes in bind bound (to e1, e2 ...)"""
    monkeypatch.setattr(el(), "LANE_RELIST", (3600,))
    engine = lib["make"]("anton-01")
    processor = add_processor(engine)
    ze = lib["ze"]
    ze.lane_info = list(infos)
    engine.set_preset(processor, preset(tmp_path, name))
    modulation = engine.state_manager.modulation
    for info in infos:
        assert wait_for(lambda: modulation.get_source(f"proc:7:1.1.{info['name']}") is not None)
    for i, lane_name in enumerate(bind):
        modulation.add_binding(f"proc:7:1.1.{lane_name}", (7, f"e{i + 1}"), depth=0.5)
    return engine, ze, modulation


def reader(ze):
    """The runtime's lane reader (the fake's), open"""
    open_readers = [r for r in ze.readers if not r.closed]
    assert len(open_readers) <= 1
    return open_readers[0] if open_readers else None


def rule(name, slot=0, rate=None):
    return LaneRule(slot=slot, name=name, max_rate_hz=rtmod.LANE_READ_RATE if rate is None else rate)


def test_the_lane_reader_reads_the_bound_lanes_only(lib, tmp_path, monkeypatch):
    # API 14: a reader of the runtime's own (not the default one), its rules the bound lanes by
    # slot and name at LANE_READ_RATE; no lane bound: no reader, nothing read
    engine, ze, modulation = load_lanes(lib, tmp_path, monkeypatch, [lane_info("LFO 1", 7), lane_info("LFO 2", 8)],
                                        name="Dual LFO")
    poll()
    assert reader(ze) is None and not [c for c in ze.calls if c[0] == "lane_reader_open"]
    binding = modulation.add_binding("proc:7:1.1.LFO 2", (7, "e1"), depth=0.5)
    assert modulation.get_source("proc:7:1.1.LFO 2").bound
    assert not modulation.get_source("proc:7:1.1.LFO 1").bound
    ze.lanes_ring += [lane(0, 7, "LFO 1", 1_000_000, 0.1, 0), lane(0, 8, "LFO 2", 1_000_000, 0.2, 0)]
    poll()
    assert reader(ze).rule_list == [rule("LFO 2")]
    assert modulation.get_source("proc:7:1.1.LFO 2").value_at(1_000_000) == pytest.approx(0.2)
    assert modulation.get_source("proc:7:1.1.LFO 1").get_value(0) is None    # not read
    stats = rtmod.current_runtime().stats
    assert stats["lane_rules"] == 1 and stats["lanes"] == 1
    # both bound: both read, the rules sorted by name
    modulation.add_binding("proc:7:1.1.LFO 1", (7, "e2"), depth=0.5)
    poll()
    assert reader(ze).rule_list == [rule("LFO 1"), rule("LFO 2")]
    # every binding gone: the reader closes
    modulation.remove_bindings()
    poll()
    assert reader(ze) is None and ("lane_reader_close", "MainThread", ()) in ze.calls
    assert binding is not None


def test_a_ui_showing_the_sources_reads_every_lane_for_a_while(lib, tmp_path, monkeypatch):
    # The modulation screen / learn (SourceTracker) asks for the values: the bound lanes keep
    # their rule (the first), every lane of every slot after them at LANE_WATCH_RATE, until
    # WATCH_TIME after the last ask
    engine, ze, modulation = load_lanes(lib, tmp_path, monkeypatch, [lane_info("LFO 1", 7), lane_info("LFO 2", 8)],
                                        name="Dual LFO", bind=["LFO 1"])
    poll()
    assert reader(ze).rule_list == [rule("LFO 1")]
    modulation.watch_sources()
    ze.lanes_ring += [lane(0, 8, "LFO 2", 1_000_000, 0.3, 0)]
    poll()
    assert reader(ze).rule_list == [rule("LFO 1"), LaneRule(slot=0, max_rate_hz=rtmod.LANE_WATCH_RATE)]
    assert modulation.get_source("proc:7:1.1.LFO 2").get_value(0) == pytest.approx(0.3)
    modulation.watched_until = 0.0      # WATCH_TIME passed
    poll()
    assert reader(ze).rule_list == [rule("LFO 1")]


def test_a_source_tracker_asks_for_the_values():
    from zyngui import zynthian_modulation_ui as mui
    manager = ModulationManager(None)
    assert not manager.sources_watched()
    mui.SourceTracker(manager).sample(1.0)
    assert manager.sources_watched()


def test_timestamped_lane_samples_make_a_curve(lib, tmp_path, monkeypatch):
    # every sample with its time, routed by slot, mapped by lane_id; the source gives its value
    # at a time, interpolated
    engine, ze, modulation = load_lanes(lib, tmp_path, monkeypatch, [lane_info("LFO", 7)], bind=["LFO"])
    source = modulation.get_source("proc:7:1.1.LFO")
    assert source.timed and engine.lane_ids[7].name == "LFO"
    ze.lanes_ring += [lane(0, 7, "LFO", 1_000_000 + i * 5000, i / 10, i) for i in range(5)]
    ze.lanes_ring.append(lane(3, 9, "LFO", 1_000_000, 0.9, 0))     # another slot's: no rule
    poll()
    assert source.value_at(1_007_500) == pytest.approx(0.15)
    assert source.get_value(0) == pytest.approx(0.4)
    stats = rtmod.current_runtime().stats
    assert stats["lanes"] == 5 and stats["lane_lost"] == 0 and stats["lane_skipped"] == 0
    assert stats["lane_lag_us"] > 0
    # the next read continues the curve; lane_seq steps (the rule's decimation) are counted only
    ze.lanes_ring.append(lane(0, 7, "LFO", 1_025_000, 0.0, 9))
    poll()
    assert source.value_at(1_022_500) == pytest.approx(0.2)
    assert stats["lane_skipped"] == 4 and source.restarts == 0


def test_lost_samples_restart_only_their_lane(lib, tmp_path, monkeypatch):
    # API 14: ANTON_LANE_LOST on the first sample after a lane's lost ones: that lane's curve
    # starts there (no ramp across the gap), the other lane's goes on
    engine, ze, modulation = load_lanes(lib, tmp_path, monkeypatch, [lane_info("LFO 1", 7), lane_info("LFO 2", 8)],
                                        name="Dual LFO", bind=["LFO 1", "LFO 2"])
    one, two = modulation.get_source("proc:7:1.1.LFO 1"), modulation.get_source("proc:7:1.1.LFO 2")
    ze.lanes_ring += [lane(0, 7, "LFO 1", 1_000_000, 0.0, 0), lane(0, 8, "LFO 2", 1_000_000, 0.0, 0),
                      lane(0, 7, "LFO 1", 1_005_000, 0.2, 1), lane(0, 8, "LFO 2", 1_005_000, 0.2, 1)]
    poll()
    # LFO 1 lost samples in the ring (the reader fell behind), LFO 2 none: within one read, an
    # LFO 1 sample before the loss still continues its old curve
    ze.lanes_ring += [lane(0, 7, "LFO 1", 1_010_000, 0.4, 2), lane(0, 8, "LFO 2", 1_010_000, 0.4, 2),
                      lane(0, 7, "LFO 1", 1_040_000, 1.0, 90, lost=True), lane(0, 7, "LFO 1", 1_045_000, 0.8, 91)]
    ze.overflow["lanes"] = True
    poll()
    stats = rtmod.current_runtime().stats
    assert stats["lane_overflows"] == 1 and stats["lane_lost"] == 1
    assert one.restarts == 1 and two.restarts == 0
    assert one.value_at(1_020_000) == 1.0                  # no ramp from 0.4 across the gap
    assert one.value_at(1_042_500) == pytest.approx(0.9)
    assert two.value_at(1_007_500) == pytest.approx(0.3)   # LFO 2's curve kept
    assert stats["lane_skipped"] == 0                       # the lost ones are not the rules'


def test_slim_samples_unpack_by_name():
    # API 14's anton_lane_slim (48 bytes, no name): the wrapper names them from anton_lanes by
    # lane_id, reading the list again for an id it hasn't seen; LaneSample's fields by name
    from zynlibs.anton import anton as wrapper
    ze = wrapper.anton.__new__(wrapper.anton)
    ze._lane_names = {7: "LFO"}
    lists = []
    ze.lanes = lambda *a, **k: lists.append(1) or [{"id": 7, "name": "LFO"}, {"id": 9, "name": "Env"}]
    rows = [(1, 0, 1_000_000, 7, 0, 0.5, 0, 0, 0), (2, 3, 1_001_000, 9, 2, 0.25, 480, 1 | 2, 0)]
    buffer = b"".join(wrapper._LANE_SLIM.pack(*r) for r in rows)
    assert wrapper._LANE_SLIM.size == 48
    out = ze._slim_samples(buffer, 2)
    assert [(s.name, s.lane_id, s.slot, s.time_us, s.value, s.seq, s.lane_seq, s.lost, s.jack_frames) for s in out] == \
        [("LFO", 7, 0, 1_000_000, 0.5, 1, 0, False, None), ("Env", 9, 2, 1_001_000, 0.25, 2, 3, True, 480)]
    assert lists == [1]


def test_an_unknown_lane_id_reads_the_list_again(lib, tmp_path, monkeypatch):
    # a pipe the script makes after the list (its samples read while a UI shows the values):
    # its id is unknown; the name maps it (a lane of the list) or not (a new pipe: the list,
    # read again, takes it)
    engine, ze, modulation = load_lanes(lib, tmp_path, monkeypatch, [lane_info("LFO", 7)])
    modulation.watch_sources()
    lists = len([c for c in ze.calls if c[0] == "lanes"])
    ze.lane_info.append(lane_info("ramp", 8, declared="0..1"))
    ze.lanes_ring.append(lane(0, 8, "ramp", 1_000_000, 0.25, 0))
    poll()
    assert wait_for(lambda: modulation.get_source("proc:7:1.1.ramp") is not None)
    assert len([c for c in ze.calls if c[0] == "lanes"]) > lists
    assert engine.lane_ids[8].name == "ramp"
    ze.lanes_ring.append(lane(0, 8, "ramp", 1_005_000, 0.5, 1))
    ze.lanes_ring.append(lane(0, 8, "ramp", 1_010_000, 0.75, 2))
    poll()
    assert modulation.get_source("proc:7:1.1.ramp").value_at(1_007_500) == pytest.approx(0.625)


def test_a_reloaded_source_is_found_again_by_slot_and_name(lib, tmp_path, monkeypatch):
    # Basic LFO loaded again (or its state restored): same pipe names, new ids (never reused).
    # The reader's rule (slot and name) matches the new lane at once; the old ids' samples are
    # not the new lane's
    engine, ze, modulation = load_lanes(lib, tmp_path, monkeypatch, [lane_info("LFO", 7)], bind=["LFO"])
    poll()
    assert reader(ze).rule_list == [rule("LFO")]
    processor = engine.processor
    ze.lane_info = [lane_info("LFO", 12)]
    engine.set_preset(processor, preset(tmp_path, "Basic LFO"))
    assert wait_for(lambda: 12 in engine.lane_ids)
    assert 7 not in engine.lane_ids and engine.lane_ids[12].id == 12
    source = modulation.get_source("proc:7:1.1.LFO")
    assert source.bound                         # the binding (dormant between) is back
    ze.lanes_ring.append(lane(0, 12, "LFO", 2_000_000, 0.5, 0))
    poll()
    assert reader(ze).rule_list == [rule("LFO")]
    assert source.value_at(2_000_000) == 0.5
    # a sample under the name with an id the list didn't give yet (the source replaced again):
    # taken by its name, the curve restarts at it; the list is read again
    ze.lane_info = [lane_info("LFO", 13)]
    lists = len([c for c in ze.calls if c[0] == "lanes"])
    ze.lanes_ring.append(lane(0, 13, "LFO", 2_001_000, -0.5, 0))
    poll()
    assert wait_for(lambda: len([c for c in ze.calls if c[0] == "lanes"]) > lists)
    assert engine.lane_ids[13] is engine.lanes[(1, 1, "LFO")] and 12 not in engine.lane_ids
    assert source.value_at(2_000_500) == -0.5
    assert reader(ze).rule_list == [rule("LFO")]


def test_the_preset_is_the_processors_subtitle(lib, tmp_path):
    # the chain pane's second line (zynthian_engine.get_subtitle): "Anton" alone says little
    engine = lib["make"]("anton-01")
    processor = add_processor(engine)
    assert engine.get_subtitle(processor) == ""
    engine.set_preset(processor, preset(tmp_path, "Basic LFO"))
    assert engine.get_subtitle(processor) == "Basic LFO"
    assert zynthian_engine.get_subtitle(engine, processor) == ""


def test_the_user_facing_name_is_lua_sources(lib, tmp_path):
    # no "Anton" in the UI (neutral names): the engine and its processors are "Lua Sources", the
    # preset the second line; ids, JACK names and files keep "anton"
    engine = lib["make"]("anton-01")
    processor = add_processor(engine)
    assert engine.name == "Lua Sources" and processor.get_name() == "Lua Sources"
    assert engine.nickname == "AT" and engine.jackname == "anton-01"
    engine.set_preset(processor, preset(tmp_path, "Basic LFO"))
    from zyngine.zynthian_modulation import processor_label
    assert processor_label(processor) == "Basic LFO"


def test_lanes_are_named_preset_and_lane(lib, tmp_path):
    engine = lib["make"]("anton-03")
    processor = add_processor(engine)
    ze = lib["ze"]
    ze.lane_info = [{"slot": 2, "bank": 1, "bankSlot": 3, "name": "output", "samples": 9, "min": -0.9, "max": 0.95,
                     "range": "-1..1"}]
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    modulation = engine.state_manager.modulation
    sid = "proc:7:1.1.output"
    assert wait_for(lambda: modulation.get_source(sid) is not None)
    source = modulation.get_source(sid)
    assert source.name == "Send LFO: output" and source.short_name == "output" and source.id == sid


def test_state_round_trip_in_the_portable_form(lib, tmp_path):
    engine = lib["make"]("anton-04")
    processor = add_processor(engine)
    assert engine.get_plugin_state(processor) is None       # no source yet
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    state = engine.get_plugin_state(processor)
    # The runtime's slot 4 (pinned, off screen) saved as M4 saved: slot 1, shown
    assert state["presets"][0]["slot"] == 1 and state["presets"][0]["foreground"] and not state["presets"][0]["pinned"]
    assert state["foreground"] == 1
    get = [c for c in lib["ze"].calls if c[0] == "state_get"][0]
    assert get[1] == "anton worker_0" and get[2][2] > 0      # never timeout 0

    # A new processor (a snapshot load, no preset first): the state's preset loaded (its JACK
    # client), then the state restored into the same slot
    engine2 = lib["make"]("anton-05")
    processor2 = add_processor(engine2, 8)
    processor2.set_state({"preset_info": None, "controllers": {}, "lv2_state": state})
    calls = [c for c in lib["ze"].calls if c[0] in ("source_load", "state_set") and c[2][0] == 4]
    assert [c[0] for c in calls] == ["source_load", "state_set"]
    assert calls[0][2][1].endswith("state-preset.epr") and calls[0][2][2] == "anton-05"
    assert Path(calls[0][2][1]).with_suffix(".lua").read_text() == "print('hi')"
    assert lib["ze"].states[4]["presets"][0]["slot"] == 1
    assert "e21" in processor2.controllers_dict
    # With a source already there: only the restore (the client stays)
    n = len(lib["ze"].calls)
    assert engine2.set_plugin_state(processor2, state)
    assert [c[0] for c in lib["ze"].calls[n:] if c[0] in ("source_load", "state_set")] == ["state_set"]
    assert not engine2.set_plugin_state(processor2, {"plugin": "http://lv2/other"})


def test_an_m4_state_restores_unchanged():
    state = {"format": "electra-state", "version": 1, "presets": [
        {"slot": 1, "name": "Euclidean 1.2", "foreground": True, "pinned": False, "suspended": False, "epr": "{}"}]}
    assert el().portable_state(state)["presets"] == state["presets"]


def test_edead_stops_the_runtime_for_the_session_and_says_so_once(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    lib["ze"].lane_info = [{"slot": 0, "name": "output", "min": 0, "max": 1}]
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    modulation = engine.state_manager.modulation
    assert wait_for(lambda: modulation.get_source("proc:7:1.1.output") is not None)
    modulation.add_binding("proc:7:1.1.output", (7, "e1"), depth=0.5)     # its lane reader open
    ze = lib["ze"]
    rtmod.current_runtime().poll()
    assert reader(ze) is not None
    stats_before = sum(1 for c in ze.calls if c[0] == "stats")     # the load's (the port map's defaults)
    ze.dead = True
    ze.values.append((0, 3, "value", 5.0, 5, 0, "5"))     # still in the ring: handed out first
    ze.log.append((0, 99, "reset requested"))
    runtime = rtmod.current_runtime()
    with pytest.raises(AntonError):
        runtime.poll()     # alive() says dead: the log first, what is left in the rings, then ANTON_EDEAD
    assert not ze.values and not ze.log
    assert sum(1 for c in ze.calls if c[0] == "stats") == stats_before
    runtime.on_dead()   # the poller's reaction to the error
    # (the worker may be the first to see EDEAD, by a call the value event led to: it tells)
    assert runtime.dead and wait_for(lambda: lib["notices"] == [rtmod.MSG_DEAD])
    assert modulation.get_source("proc:7:1.1.output") is None
    # Calls fail at once, nothing is recreated, a new processor isn't made
    assert not engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    processor.controllers_dict["e1"].set_value(3)
    with pytest.raises(rtmod.AntonUnavailable, match="stopped"):
        lib["make"]("anton-02")
    assert lib["notices"] == [rtmod.MSG_DEAD]
    assert sum(1 for c in lib["ze"].calls if c[0] == "create") == 1


def test_edead_from_a_call_stops_the_runtime(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    lib["ze"].dead = True
    assert not engine.set_preset(processor, preset(tmp_path, "Euclidean"))
    assert rtmod.current_runtime().dead and lib["notices"] == [rtmod.MSG_DEAD]


def test_the_log_ring_goes_to_zynthians_log(lib, caplog):
    lib["make"]()
    lib["ze"].log = [(6, 10, "getControl: control does not exist"), (4, 11, "lua: hello"), (3, 12, "trace"),
                     (0, 13, "host: load_preset.py exited with 1"), (1, 14, "Electra SysEx on Port 1 in ignored"),
                     (0, 15, "error running function 'onReady'")]
    with caplog.at_level(logging.DEBUG):
        rtmod.current_runtime().forward_log()
    levels = {r.getMessage(): r.levelno for r in caplog.records if r.getMessage().startswith("Anton: ")}
    # the wrapper's LOG_SEVERITY as it is: the library sorts its lines (a failed tool: error,
    # ignored SysEx: warning; routine, Lua's and trace lines: debug)
    assert levels == {"Anton: getControl: control does not exist": logging.DEBUG, "Anton: lua: hello": logging.DEBUG,
                      "Anton: trace": logging.DEBUG, "Anton: host: load_preset.py exited with 1": logging.ERROR,
                      "Anton: Electra SysEx on Port 1 in ignored": logging.WARNING,
                      "Anton: error running function 'onReady'": logging.ERROR}


def test_shutdown_destroys_the_runtime(lib):
    lib["make"]()
    ze = lib["ze"]
    rtmod.shutdown()
    assert ze.destroyed and rtmod.current_runtime() is None


# ---------------------------------------------------------------------------
# Lua widgets (L4 part 2): descriptions, the visible set, frames, touch and knobs
# ---------------------------------------------------------------------------

def test_widgets_from_l3_page_views():
    params, screens = el().params_from_pages(PAGES["Euclidean L3"])
    widgets = el().widgets_from_pages(PAGES["Euclidean L3"], params)
    by_name = {}
    for w in widgets:
        by_name.setdefault(w["name"], w)
    patterns = by_name["PATTERNS"]
    assert (patterns["control"], patterns["bounds"], patterns["page_name"]) == (1, [20, 28, 981, 416], "Patterns")
    assert [i["potId"] for i in patterns["inputs"]] == list(range(1, 9))
    assert len(patterns["symbols"]) == 16 and "e1_quick1" in patterns["symbols"]
    # its place in the page's order: first on Patterns (nothing before it), TEMPO after it
    assert patterns["after"] is None and patterns["before"] == "e3"
    # QUICK MODE (row 6, column 4): after HUMANIZE, before RUN... which is a widget too: RESET
    quick = by_name["QUICK MODE"]
    assert quick["after"] == "e281" and quick["before"] == "e7"
    # the plain controls aren't widgets; Ch 1-3's MESSAGE is (one row, one column)
    assert "TEMPO" not in by_name and by_name["MESSAGE"]["page_name"] == "Ch 1-3"


def test_the_visible_set_frames_once_a_tick_and_their_listeners(lib, tmp_path, monkeypatch):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Euclidean L3"))
    assert [w["name"] for w in engine.get_anton_widgets()][:3] == ["PATTERNS", "QUICK MODE", "RUN"]
    ze = lib["ze"]
    assert engine.widget_watch(1, True) and engine.widget_watch(264, True)
    assert ze.watches == [(0, 1, True, 0), (0, 264, True, 0)]    # queued: timeout 0
    heard = []
    monkeypatch.setattr(el(), "frame_listeners", [lambda eng, control: heard.append((eng, control,
                                                                                     threading.current_thread().name))])
    data = (FRAMES / "euclidean-1-patterns.ed").read_bytes()
    ze.frames[(0, 1)] = (data, 3)
    # three FRAME_READYs of one widget between two ticks: one read
    ze.views += [(0, 6, 1, 1), (0, 6, 1, 1), (0, 6, 1, 1), (9, 6, 1, 1)]
    poll()
    assert ze.frame_reads == [(0, 1)]
    assert heard == [(engine, 1, threading.current_thread().name)]
    assert engine.widget_frame(1) == (data, 3) and engine.widget_frame(264) == (b"", 0)
    # the same generation again: not news
    ze.views.append((0, 6, 1, 1))
    poll()
    assert len(heard) == 1
    assert engine.widget_watch(264, False) and ze.watches[-1] == (0, 264, False, 0)
    assert engine.watched == {1}
    engine.widget_watch(0, False)
    assert engine.watched == set() and ze.watches[-1] == (0, 0, False, 0)


def test_touch_and_knobs_go_to_the_widget_and_a_widget_without_knob_callbacks_steps_its_value(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Euclidean L3"))
    ze = lib["ze"]
    assert engine.widget_touch(1, 1, 30.4, 40.6, 2)
    assert ze.touches == [(0, 1, 1, 30.4, 40.6, 2, 0)]
    # PATTERNS has knob callbacks (hasPotCallback): everything queued on the caller's thread, a
    # detent as ANTON_POT_TURN of POT_STEPS_PER_DETENT knob steps (fine: ANTON_POT_TURN_FINE, as many)
    engine.widget_pot(1, 3, el().ANTON_POT_TOUCH_DOWN, 0)
    engine.widget_pot(1, 3, el().ANTON_POT_CHANGE, 2)
    assert ze.pots == [(0, 1, 3, 1, 0, 0), (0, 1, 3, el().ANTON_POT_TURN, 6, 0)]
    engine.widget_pot(1, 3, el().ANTON_POT_CHANGE, -1, fine=True)
    assert ze.pots[-1] == (0, 1, 3, el().ANTON_POT_TURN_FINE, -3, 0)
    # a drag on the cell (a virtual knob) gives knob steps, not detents
    engine.widget_pot(1, 3, el().ANTON_POT_CHANGE, 0, steps=5)
    assert ze.pots[-1] == (0, 1, 3, el().ANTON_POT_TURN, 5, 0)
    engine.widget_pot(1, 3, el().ANTON_POT_CHANGE, 0, True, steps=-2)
    assert ze.pots[-1] == (0, 1, 3, el().ANTON_POT_TURN_FINE, -2, 0)
    engine.widget_pot(1, 3, el().ANTON_POT_TOUCH_UP, 0)
    assert ze.pots[-1] == (0, 1, 3, 3, 0, 0)
    assert all(c[1] == threading.current_thread().name for c in ze.calls if c[0] == "pot_control")
    assert (el().ANTON_POT_TURN, el().ANTON_POT_TURN_FINE) == (4, 5)


def test_a_widget_without_callbacks_steps_its_value_and_takes_no_touch(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    ze = lib["ze"]
    ze.no_callbacks.add(19)    # MESSAGE (Ch 1-3, control 19)
    engine.set_preset(processor, preset(tmp_path, "Euclidean L3"))
    zctrl = processor.controllers_dict["e19_number"]
    v = zctrl.value
    assert engine.widget_pot(19, 5, el().ANTON_POT_TOUCH_DOWN, 0)
    assert engine.widget_pot(19, 5, el().ANTON_POT_CHANGE, 1)
    assert zctrl.value != v and ze.pots == []
    assert not engine.widget_touch(19, 1, 3.0, 4.0) and ze.touches == []


def test_a_new_preset_forgets_the_widgets_frames_and_knob_answers(lib, tmp_path):
    engine = lib["make"]()
    processor = add_processor(engine)
    engine.set_preset(processor, preset(tmp_path, "Euclidean L3"))
    engine.on_lib_frame(1, b"ED...", 1)
    assert engine.widgets_by_control[1]["pot_callback"]
    engine.set_preset(processor, preset(tmp_path, "Send LFO"))
    assert engine.get_anton_widgets() == [] and engine.widget_frame(1) == (b"", 0)
    assert not engine.widget_pot(1, 3, el().ANTON_POT_CHANGE, 1) and lib["ze"].pots == []


def test_the_runtime_is_created_with_api_3s_widget_options(lib):
    lib["make"]()
    created = lib["ze"].created
    assert (created["widget_op_cap"], created["widget_rate"]) == (4096, 30)
    assert created["view_coalesce_ms"] == rtmod.VIEW_COALESCE_MS == 5     # API 17's pushed view events
    assert rtmod.MSG_DEAD == "Lua Sources runtime stopped, restart the UI"


def test_a_reset_ends_the_poller_at_once(lib):
    """The poller waits on the runtime's stop_event: _reset_for_tests() (and destroy) wake it, so no
    sleeping "anton poller" thread is left behind (the tests' POLL_PERIOD is 3600 s)"""
    lib["make"]()
    runtime = rtmod.get_runtime()
    poller = runtime.poller
    assert poller.is_alive()
    rtmod._reset_for_tests()
    poller.join(timeout=2.0)
    assert not poller.is_alive()


def test_a_dead_runtime_ends_its_poller(lib):
    lib["make"]()
    runtime = rtmod.get_runtime()
    runtime.on_dead("test")
    runtime.poller.join(timeout=2.0)
    assert not runtime.poller.is_alive()
