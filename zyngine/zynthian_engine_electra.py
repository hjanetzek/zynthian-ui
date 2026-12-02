# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_electra)
#
# The Electra source engine: Electra One presets (sequencers, LFOs: Euclidean,
# Cartesian, Send LFO, ...) as a MIDI Tool of a chain (docs/electra-engine.md).
# They play the chain's synth, follow zynseq's JACK transport, show their
# controls as zctrls and offer their data pipes ("lanes") as modulation sources
# (zynthian_modulation).
#
# Each processor's preset is a source of the one Electra runtime inside
# zynthian's process (zynthian_electra_runtime: electra-one's libzynelectra.so),
# in its own slot and with its own JACK client.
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

import os
import re
import json
import logging
from threading import Lock, Event, Timer
from time import monotonic

from zynconf import zynthian_paths
from zyngine.zynthian_engine import zynthian_engine
from zyngine import zynthian_electra_runtime as electra_runtime

# zyngine/__init__ star-imports the engines: only the class
__all__ = ["zynthian_engine_electra"]

# ------------------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------------------

LOAD_TIMEOUT_MS = 30000      # ze_source_load / ze_state_set: python3 and the preset's onReady
UNLOAD_TIMEOUT_MS = 10000
STATE_GET_TIMEOUT_MS = 10000
VIEW_TIMEOUT_MS = 2000       # ze_pages / ze_page_view / ze_lanes
SLOT = 1                     # The slot of a saved state's preset (and of the lane ids): one per engine
FB_HOLD = 0.3                # Seconds a value change from zynthian has priority over value events
LANE_RELIST = (1.0, 4.0, 12.0)  # Seconds after a preset load to read the lanes' ranges again
ORIGINS = {0: "internal", 1: "midi", 2: "lua", 3: "modulation", 4: "file"}   # ZE_ORIGIN_* as 7E 63's
VIEW_CONTROLS_CHANGED = 3
# An encoder detent as Electra knob steps (ZE_POT_TURN's delta, 1/64 turn; fine: ZE_POT_TURN_FINE,
# 1/512 turn): zynthian's encoders have 24 detents a turn, 3 steps each move a widget as far per
# degree as the unit's knob does (include/zynelectra.h "Knob steps")
POT_STEPS_PER_DETENT = 3
ZE_EREFUSED = -6
ZE_POT_TOUCH_DOWN, ZE_POT_CHANGE, ZE_POT_TOUCH_UP, ZE_POT_TURN, ZE_POT_TURN_FINE = 1, 2, 3, 4, 5

# Who hears of new widget frames: f(engine, control), called on the runtime's poller thread (the Qt
# layout hands it to its UI thread)
frame_listeners = []

# What a source's JACK port midi_out (the chain's MIDI from the source) carries: "din1", MIDI IO
# port 1, where the sequencer presets send by default (Euclidean, Cartesian: OUT IFACE "MIDI IO",
# port 1); "port1" for presets sending on USB Dev port 1. $ZYNTHIAN_ELECTRA_JACK_OUT changes it
# (port1, port2, din1, din2, ctrl, merge).
JACK_OUT = os.environ.get("ZYNTHIAN_ELECTRA_JACK_OUT", "din1")
JACK_OUT_CODES = {"port1": 0, "port2": 1, "ctrl": 2, "din1": 3, "din2": 4, "merge": -1}   # ZE_PORT_*


def range_of(lo, hi):
    """The range class of observed values, as ze_lanes names it"""
    if lo is None or hi is None:
        return "unknown"
    if lo >= 0.0 and hi <= 1.0:
        return "0..1"
    if lo >= -1.0 and hi <= 1.0:
        return "-1..1"
    return "raw"


# ------------------------------------------------------------------------------
# Controllers from the page view (02 52, docs/surface-link.md §6c)
# ------------------------------------------------------------------------------

class ElectraParam:
    """A control value of the loaded preset, as a zctrl"""

    def __init__(self, cid, vid, kind, symbol, name, page_id, page_name, options, items=None,
                 vmin=0, vmax=127):
        self.cid = cid
        self.vid = vid
        self.kind = kind            # "number", "list", "toggle", "trigger"
        self.symbol = symbol
        self.name = name
        self.page_id = page_id
        self.page_name = page_name
        self.options = options      # zctrl options
        self.items = items          # list: the overlay items' values, by index
        self.vmin = vmin
        self.vmax = vmax

    def to_electra(self, value):
        """A zctrl value as ze_set_value's display value (14 55's): a list's index as its item's value, numbers rounded"""
        if self.kind == "list":
            i = min(len(self.items) - 1, max(0, int(round(value))))
            return self.items[i]
        if self.kind in ("toggle", "trigger"):
            return self.vmax if value >= (self.vmin + self.vmax) / 2 else self.vmin
        if isinstance(value, float):
            value = int(round(value))
        return min(self.vmax, max(self.vmin, value))

    def from_electra(self, value):
        """A value event's (or page view's) display value as the zctrl's value (a list: its index)"""
        if self.kind == "list":
            return min(len(self.items) - 1, max(0, int(value)))
        return value


def param_symbol(cid, vid):
    return f"e{cid}" if vid == "value" else f"e{cid}_{re.sub(r'[^A-Za-z0-9]+', '_', str(vid))}"


def params_from_pages(pages):
    """ElectraParams and controller screens from page views (01 52 JSONs, one per page, in page
    order): one zctrl per control value; a list's items as labels, toggle pads as toggles,
    momentary pads as triggers; text boxes and controls without values are left out. Screens of 4
    per page, the controls in the page's order (control set, row, column), named after the page.
    Returns (params, screens)."""
    params = []
    screens = []
    seen = set()
    for view in pages:
        page = view.get("page") or {}
        page_id = page.get("id")
        page_name = (page.get("name") or "").strip() or f"Page {page_id}"
        controls = sorted(view.get("controls", []),
                          key=lambda c: (c.get("controlSetId", 1), (c.get("cell") or {}).get("row", 0),
                                         (c.get("cell") or {}).get("column", 0), c.get("id", 0)))
        symbols = []
        for c in controls:
            ctype = c.get("type")
            if ctype in ("textBox", "text", "group"):
                continue
            values = c.get("values") or []
            cname = (c.get("name") or "").strip()
            for v in values:
                cid, vid = c.get("id"), v.get("id", "value")
                if cid is None or (cid, vid) in seen:
                    continue
                seen.add((cid, vid))
                vmin, vmax = v.get("min", 0), v.get("max", 127)
                value, default = v.get("value", vmin), v.get("default", vmin)
                name = cname or str(vid)
                if len(values) > 1:
                    name = f"{cname} {vid}".strip()
                symbol = param_symbol(cid, vid)
                options = {
                    "name": name,
                    "short_name": name,
                    "group_symbol": f"page{page_id}",
                    "group_name": page_name,
                    "not_on_gui": not c.get("visible", True),
                }
                items = None
                if v.get("items"):
                    kind = "list"
                    items = [item.get("value") for item in v["items"]]
                    labels = [str(item.get("label", item.get("value"))) for item in v["items"]]
                    if len(labels) == 1:
                        labels.append(labels[0] + " ")  # Not a trigger
                        items.append(items[0])
                    options.update(labels=labels, ticks=list(range(len(labels))),
                                   value=min(len(labels) - 1, max(0, int(value))),
                                   value_default=min(len(labels) - 1, max(0, int(default))),
                                   is_integer=True)
                elif ctype == "pad" and c.get("mode") == "momentary":
                    kind = "trigger"
                    options.update(is_trigger=True, value_min=vmin, value_max=vmax, value=vmin,
                                   is_integer=True)
                elif ctype == "pad" or (vmin, vmax) == (0, 1) and c.get("mode") == "toggle":
                    kind = "toggle"
                    options.update(labels=["off", "on"], ticks=[vmin, vmax],
                                   value=vmax if value >= (vmin + vmax) / 2 else vmin,
                                   value_default=vmax if default >= (vmin + vmax) / 2 else vmin,
                                   is_toggle=True)
                else:
                    kind = "number"
                    is_int = all(isinstance(x, int) for x in (vmin, vmax, value))
                    options.update(value_min=vmin, value_max=vmax if not is_int else int(vmax),
                                   value=value, value_default=default, is_integer=is_int)
                    if not is_int:
                        options["value_max"] = float(vmax)
                params.append(ElectraParam(cid, vid, kind, symbol, name, page_id, page_name, options,
                                           items, vmin, vmax))
                if not options["not_on_gui"]:
                    symbols.append(symbol)
        for i in range(0, len(symbols), 4):
            n = i // 4
            title = page_name if n == 0 else f"{page_name} {n + 1}"
            screens.append([title, symbols[i:i + 4]])
    return params, screens


def _page_order(view):
    """A page view's controls in the page's order (control set, row, column)"""
    return sorted(view.get("controls", []),
                  key=lambda c: (c.get("controlSetId", 1), (c.get("cell") or {}).get("row", 0),
                                 (c.get("cell") or {}).get("column", 0), c.get("id", 0)))


def is_widget(control):
    """A Lua widget (L3): a Custom control whose script gave it a paint callback"""
    return bool(control.get("custom")) and bool(control.get("hasPaint"))


def widgets_from_pages(pages, params):
    """The Lua widgets of page views (in page order), as the Electra layout places them
    (zyngui.zynthian_electra_model): [{control, name, page_id, page_name, group_symbol, bounds
    [x, y, w, h], cell {row, column}, span {columns, rows}, inputs [{potId, valueId}], symbols
    (its values' zctrls), pot_callback / touch_callback (its script set knob / touch callbacks:
    the page view's hasPotCallback / hasTouchCallback), before (the next shown zctrl of its page that isn't a widget's, None),
    after (the last shown zctrl before it, any page, that isn't a widget's, None)}]. Invisible
    controls are left out."""
    by_id = {(p.cid, p.vid): p for p in params}
    hidden = {p.symbol for p in params if p.options.get("not_on_gui")}
    widget_ids = {c.get("id") for view in pages for c in view.get("controls", []) if is_widget(c)}
    widgets = []
    last = None         # the last shown symbol that isn't a widget's
    for view in pages:
        page = view.get("page") or {}
        page_id = page.get("id")
        page_name = (page.get("name") or "").strip() or f"Page {page_id}"
        controls = _page_order(view)
        pending = []    # this page's widgets waiting for the next shown symbol
        for c in controls:
            cid = c.get("id")
            symbols = [by_id[(cid, v.get("id", "value"))].symbol for v in c.get("values") or []
                       if (cid, v.get("id", "value")) in by_id]
            if is_widget(c):
                if not c.get("visible", True):
                    continue
                bounds = c.get("bounds") or [0, 0, 146, 56]
                w = {"control": cid, "name": (c.get("name") or "").strip(), "page_id": page_id,
                     "page_name": page_name, "group_symbol": f"page{page_id}", "bounds": list(bounds),
                     "cell": dict(c.get("cell") or {"row": 1, "column": 1}),
                     "span": dict(c.get("span") or {"columns": 1, "rows": 1}),
                     "inputs": [dict(i) for i in c.get("inputs") or []], "symbols": symbols,
                     "pot_callback": bool(c.get("hasPotCallback")),
                     "touch_callback": bool(c.get("hasTouchCallback")),
                     "before": None, "after": last}
                widgets.append(w)
                pending.append(w)
                continue
            if cid in widget_ids:
                continue
            shown = [s for s in symbols if s not in hidden]
            if shown:
                for w in pending:
                    w["before"] = shown[0]
                pending = []
                last = shown[-1]
    return widgets


# ------------------------------------------------------------------------------
# The Electra's own placement (the layout shows a source's pages as the Electra does)
# ------------------------------------------------------------------------------

# The mk2 editor's grid (electra-one tools/eproj_convert.py mk2_place): control row r at y 28 + 90 r,
# its group label band at y 6 + 90 r; column c at x 20 + 167 c (labels 14 + 167 c); a label 158
# wide (+167 a column), 16 high, or 90 rows - 9 high when it frames rows
MK2_ROW_PITCH = 90
MK2_COLUMN_PITCH = 167
MK2_LABEL_X = 14
MK2_LABEL_Y = 6
MK2_GRID = (6, 6)


def _int(x, default=0):
    try:
        return int(x)
    except (TypeError, ValueError):
        return default


def group_place(bounds):
    """A group label's place on the mk2 grid from its bounds [x, y, w, h]: (row, column, columns,
    rows) from 0; rows > 1: a frame over that many control rows (a label spanning rows), else a
    label over its columns of control row `row`"""
    try:
        x, y, w, h = (float(v) for v in bounds[:4])
    except (TypeError, ValueError):
        return None
    cols, rows = MK2_GRID
    row = max(0, min(rows - 1, int(round((y - MK2_LABEL_Y) / MK2_ROW_PITCH))))
    column = max(0, min(cols - 1, int(round((x - MK2_LABEL_X) / MK2_COLUMN_PITCH))))
    columns = max(1, min(cols - column, int(round((w + 9) / MK2_COLUMN_PITCH))))
    nrows = max(1, min(rows - row, int(round((h + 9) / MK2_ROW_PITCH))))
    return row, column, columns, nrows


def preset_groups(path):
    """The group labels of a preset file (the page view has none): an .epr's "groups", or an
    .eproj's mk2 layout's label tiles placed as the editor places them (eproj_convert.py's
    mk2_place). [{id, page_id, name, color, bounds}]; [] for anything else. The file's: names and
    visibility a script changes later aren't seen."""
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    out = []
    if isinstance(data.get("groups"), list):
        for g in data["groups"]:
            if isinstance(g, dict) and isinstance(g.get("bounds"), list):
                out.append({"id": g.get("id"), "page_id": _int(g.get("pageId"), 1), "name": str(g.get("name") or ""),
                            "color": str(g.get("color") or "FFFFFF"), "bounds": list(g["bounds"])})
        return out
    layout = next((lay for lay in data.get("layouts") or [] if isinstance(lay, dict)
                   and lay.get("targetDevice") == "mk2" and lay.get("slots")), None)
    if layout is None:
        return []
    upper = "presetVersion" not in data     # (older projects: names upper-cased, as the editor's download)
    tiles = {t.get("id"): t for t in data.get("tiles") or [] if isinstance(t, dict)}
    for slot in layout["slots"]:
        ref = slot.get("tile") or {}
        tile = tiles.get(ref.get("tileId"), ref) if ref.get("type") == "ref" else ref
        if not isinstance(tile, dict) or tile.get("type") != "label":
            continue
        page, index = divmod(_int(slot.get("id")), 72)
        band, column = divmod(index, 6)
        span, vspan = max(1, _int(tile.get("span"), 1)), max(0, _int(tile.get("vspan"), 0))
        bounds = [MK2_LABEL_X + MK2_COLUMN_PITCH * column, MK2_LABEL_Y + MK2_ROW_PITCH * (band // 2),
                  158 + MK2_COLUMN_PITCH * (span - 1), 16 if vspan == 0 else MK2_ROW_PITCH * vspan - 9]
        own = (tile.get("placement") or {}).get("bounds")
        if isinstance(own, list) and len(own) == 4:
            bounds = list(own)
        name = str(tile.get("name") or "")
        out.append({"id": tile.get("reference"), "page_id": page + 1, "name": name.upper() if upper else name,
                    "color": str(tile.get("color") or "FFFFFF"), "bounds": bounds})
    return out


def native_pages(pages, params, widgets, groups=()):
    """The pages as the Electra shows them, for the layout's native placement (zyngui.
    zynthian_electra_model): [{page_id, name, controls, groups}], one per page view. A control:
    {control, name, type, color (hex as the page view gives it), row, column, columns, rows (its
    cell and span on the mk2 grid, from 0), symbols (its shown values' zctrls, in value order),
    knob (the symbol its knob turns: its first input's value, else the active one, else the
    first), widget (a Lua widget)}; invisible controls and controls without shown values (text
    boxes) are left out. A group: {name, color, row, column, columns, rows} (group_place)."""
    by_id = {(p.cid, p.vid): p for p in params}
    widget_ids = {w["control"] for w in widgets}
    out = []
    for view in pages:
        page = view.get("page") or {}
        page_id = page.get("id")
        page_name = (page.get("name") or "").strip() or f"Page {page_id}"
        controls = []
        for c in _page_order(view):
            cid = c.get("id")
            if not c.get("visible", True):
                continue
            symbols = []
            for v in c.get("values") or []:
                p = by_id.get((cid, v.get("id", "value")))
                if p is not None and not p.options.get("not_on_gui"):
                    symbols.append(p.symbol)
            widget = cid in widget_ids
            if not symbols and not widget:
                continue
            knob = None
            for vid in [i.get("valueId") for i in c.get("inputs") or []] + [c.get("activeValueId")]:
                p = by_id.get((cid, vid or "value"))
                if p is not None and p.symbol in symbols:
                    knob = p.symbol
                    break
            cell = c.get("cell") or {}
            span = c.get("span") or {}
            row, column = max(0, _int(cell.get("row"), 1) - 1), max(0, _int(cell.get("column"), 1) - 1)
            controls.append({"control": cid, "name": (c.get("name") or "").strip(), "type": c.get("type"),
                             "color": str(c.get("color") or "FFFFFF").upper(),
                             "row": row, "column": column,
                             "columns": max(1, _int(span.get("columns"), 1)), "rows": max(1, _int(span.get("rows"), 1)),
                             "symbols": symbols, "knob": knob or (symbols[0] if symbols else None),
                             "widget": widget})
        page_groups = []
        for g in groups:
            if g.get("page_id") != page_id or not g.get("name"):
                continue
            place = group_place(g.get("bounds"))
            if place is not None:
                row, column, columns, rows = place
                page_groups.append({"name": g["name"], "color": str(g.get("color") or "FFFFFF").upper(),
                                    "row": row, "column": column, "columns": columns, "rows": rows})
        out.append({"page_id": page_id, "name": page_name, "controls": controls, "groups": page_groups})
    return out


# ------------------------------------------------------------------------------
# Lanes as modulation sources
# ------------------------------------------------------------------------------

class Lane:
    """A data pipe of the loaded preset: its observed range and its modulation source"""

    def __init__(self, bank, slot, name):
        self.bank = bank
        self.slot = slot
        self.name = name
        self.min = None
        self.max = None
        self.range = "unknown"
        self.source = None

    @property
    def key(self):
        return f"{self.bank}.{self.slot}.{self.name}"

    def observe(self, lo, hi=None):
        if hi is None:
            hi = lo
        if lo is None or hi is None:
            return
        self.min = lo if self.min is None else min(self.min, lo)
        self.max = hi if self.max is None else max(self.max, hi)
        self.range = range_of(self.min, self.max)
        if self.source is not None:
            self.source.bipolar = self.range == "-1..1"

    def normalise(self, value):
        """A raw sample as the source's value: 0..1 / -1..1 as they are, "raw" by min/max to 0..1"""
        if self.range == "raw":
            span = self.max - self.min
            return (value - self.min) / span if span > 0 else 0.0
        if self.range == "-1..1":
            return min(1.0, max(-1.0, value))
        return min(1.0, max(0.0, value))


def portable_state(state, slot=SLOT):
    """An electra-state with only its foreground preset (else its first), in slot, shown and not
    pinned (electra-one tools/state_tool.py into_slot): a saved state doesn't depend on the
    runtime slot it came from; M4's snapshots have this form"""
    presets = state.get("presets") or []
    if not presets:
        return state
    chosen = next((p for p in presets if p.get("foreground")), presets[0])
    chosen = dict(chosen, slot=slot, foreground=True, pinned=False, suspended=False)
    return dict(state, foreground=slot, presets=[chosen])


# ------------------------------------------------------------------------------
# Electra Engine Class
# ------------------------------------------------------------------------------

class zynthian_engine_electra(zynthian_engine):

    # ---------------------------------------------------------------------------
    # Config variables
    # ---------------------------------------------------------------------------

    preset_fexts = ["eproj", "epr"]
    root_bank_dirs = [
        ('User', zynthian_engine.my_data_dir + "/presets/electra"),
    ] + [('System', d) for d in zynthian_paths.system_data_paths("presets/electra")]

    # Value changes go out with get_send_value(): modulation works on every controller
    supports_modulation = True
    modulation_max_sends_per_tick = 16
    # Its lanes are modulation sources (owner: the processor): UIs show them with the processor
    provides_modulation_sources = True

    _ctrls = []
    _ctrl_screens = []

    # ---------------------------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------------------------

    def __init__(self, state_manager=None, jackname=None):
        super().__init__(state_manager)
        self.name = "Electra"
        self.nickname = "EL"
        self.type = "MIDI Tool"
        self.options['midi_chan'] = False
        self.options['replace'] = True
        if jackname:
            self.jackname = jackname
        elif self.state_manager:
            self.jackname = self.state_manager.chain_manager.get_next_jackname("electra")
        else:
            self.jackname = "electra-01"
        self.instance_dir = None
        self.processor = None
        self.exit_flag = False
        self.params = []                # ElectraParams of the loaded preset
        self.params_by_id = {}          # (controlId, valueId) => ElectraParam
        self.params_by_symbol = {}      # zctrl symbol => ElectraParam
        self.params_sig = None          # What the zctrls were made of (regenerate when it changes)
        self.sent = {}                  # (controlId, valueId) => monotonic() of the last value sent
        self.lanes = {}                 # (bank, slot, name) => Lane
        self.lanes_lock = Lock()
        self.lane_timers = []
        self.preset_name = ""
        self.loaded_preset = None       # The preset file last loaded (not after a state restore)
        self.lib = None                 # The runtime
        self.lib_slot = None            # This processor's source slot in it (0-based)
        self.lib_loaded = False         # A source is in the slot
        self.resync_pending = Event()   # A regeneration or resync is queued on the worker
        self.resync_values = False
        self.widgets = []               # the preset's Lua widgets (widgets_from_pages)
        self.widgets_by_control = {}
        self.native = []                # the pages as the Electra shows them (native_pages)
        self._groups_of = (None, [])    # (preset file, its group labels)
        self.widget_frames = {}         # control => (display list bytes, generation): the latest
        self.widget_lock = Lock()
        self.watched = set()            # controls in the runtime's visible set (ze_widget_watch)
        self.reset()
        self.start()

    # ---------------------------------------------------------------------------
    # The source in the runtime
    # ---------------------------------------------------------------------------

    def get_instance_dir(self):
        return os.path.join(self.my_data_dir, "electra", self.jackname)

    def start(self):
        """A slot in the runtime (created with the first processor). No source until a preset is
        loaded: its JACK client comes with it. Raises ElectraUnavailable with the reason (the
        processor isn't made)."""
        if self.lib:
            return
        runtime = electra_runtime.get_runtime()
        match = re.search(r"(\d+)$", self.jackname)
        slot = runtime.attach(self, int(match.group(1)) - 1 if match else None)
        if slot is None:
            raise electra_runtime.ElectraUnavailable(electra_runtime.MSG_UNAVAILABLE.format(
                f"{electra_runtime.MAX_SOURCES} Electra sources run already"))
        self.lib = runtime
        self.lib_slot = slot
        self.exit_flag = False
        self.instance_dir = self.get_instance_dir()
        os.makedirs(self.instance_dir, exist_ok=True)
        logging.info(f"Electra {self.jackname}: source slot {slot} of the runtime")

    def stop(self):
        """The source ends (ze_source_unload on the worker: its JACK client closes); the slot
        is free again"""
        runtime, slot, loaded = self.lib, self.lib_slot, self.lib_loaded
        if not runtime:
            return
        logging.info(f"Electra {self.jackname}: source slot {slot} ends")
        self.exit_flag = True
        for timer in self.lane_timers:
            timer.cancel()
        self._unregister_lanes()
        self.lib = None
        self.lib_loaded = False
        with self.widget_lock:
            self.watched.clear()
            self.widget_frames.clear()
        if loaded and not runtime.dead:
            try:
                runtime.run(lambda ze: ze.source_unload(slot, timeout_ms=UNLOAD_TIMEOUT_MS))
            except Exception as e:
                logging.warning(f"Electra {self.jackname}: can't unload slot {slot} => {e}")
        runtime.detach(slot)

    def _jack_out(self):
        return JACK_OUT_CODES.get(JACK_OUT.lower(), 3)

    # ---------------------------------------------------------------------------
    # The runtime's events for this slot (its poller thread)
    # ---------------------------------------------------------------------------

    def on_lib_value(self, event):
        """ze_read_values' (slot, control, value_id, value, midi_value, origin, text)"""
        _, cid, vid, value, _, origin, _ = event
        self.on_value_event({"controlId": cid, "valueId": vid, "value": value,
                             "origin": ORIGINS.get(origin, origin)})

    def on_lib_view(self, kind, page, arg):
        """A view event: CONTROLS_CHANGED (a load, Lua renamed/hid/re-ranged) regenerates the
        zctrls when what they are made of changed; CHANGED/PAGE_SWITCHED aren't used by the
        zctrls (the values come as value events)"""
        if kind == VIEW_CONTROLS_CHANGED:
            self.request_resync(values=False)

    def on_lib_lane(self, name, value):
        self.on_lane(1, SLOT, name, value)

    def request_resync(self, values=True):
        """Re-read the page views on the worker (once while queued): regenerate the zctrls if
        their structure changed; with values (a ring overflowed) also take the values"""
        if not self.lib or not self.lib_loaded:
            return
        if values:
            self.resync_values = True
        if self.resync_pending.is_set():
            return
        self.resync_pending.set()

        def resync(ze):
            self.resync_pending.clear()
            take_values, self.resync_values = self.resync_values, False
            if self.lib and self.lib_loaded and not self.exit_flag:
                self.refresh_params(force=False, take_values=take_values)
        resync.__name__ = f"resync {self.jackname}"
        self.lib.submit(resync)

    def on_runtime_dead(self):
        """The runtime stopped (ZE_EDEAD): no lanes, no values; the processor stays (silent)"""
        for timer in self.lane_timers:
            timer.cancel()
        self._unregister_lanes()
        self.lib_loaded = False
        with self.widget_lock:
            self.watched.clear()

    def on_value_event(self, event):
        """A value change of the source into its zctrl, unless it is the echo of a change from
        zynthian (origin "internal"), the controller is modulated, or zynthian changed it a moment
        ago (its later value wins)"""
        if event.get("origin") == "internal":
            return
        key = (event.get("controlId"), event.get("valueId"))
        param = self.params_by_id.get(key)
        processor = self.processor
        if param is None or processor is None or param.kind == "trigger":
            return
        zctrl = processor.controllers_dict.get(param.symbol)
        if zctrl is None or event.get("value") is None:
            return
        if zctrl.ignore_engine_fb_modulated():
            return
        if monotonic() - self.sent.get(key, 0) < FB_HOLD:
            return
        if zctrl.get_ignore_engine_fb():
            return
        zctrl.set_value(param.from_electra(event["value"]), False)

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        self.processor = processor
        super().add_processor(processor)
        # A processor made from a preset's own entry ("EL/<preset>"): that preset, right away
        fpath = (processor.eng_info or {}).get("PRESET")
        if fpath and not processor.preset_info:
            self.load_entry_preset(processor, fpath)

    def load_entry_preset(self, processor, fpath):
        """Select the bank and preset of fpath in the processor (the bank and preset lists stay
        usable for another preset) and load it. False when the file is gone."""
        if not os.path.isfile(fpath):
            logging.error(f"Electra {self.jackname}: no preset file {fpath}")
            return False
        processor.get_bank_list()
        bank_dir = os.path.dirname(fpath)
        for bank in processor.bank_list:
            if bank[0] == bank_dir:
                processor.set_bank_by_info(bank)
                break
        processor.load_preset_list()
        for preset in processor.preset_list:
            if preset[0] == fpath:
                return processor.set_preset(preset)
        title, ext = os.path.splitext(os.path.basename(fpath))
        return processor.set_preset([fpath, 0, title.replace("_", " "), ext[1:].lower(),
                                     os.path.basename(fpath)])

    def remove_processor(self, processor):
        self._unregister_lanes()
        super().remove_processor(processor)
        if processor is self.processor:
            self.processor = None

    def get_name(self, processor=None):
        return self.name

    # ---------------------------------------------------------------------------
    # Bank Management
    # ---------------------------------------------------------------------------

    def get_bank_list(self, processor=None):
        return self.get_bank_dirlist(recursion=1)

    def set_bank(self, processor, bank):
        return True

    # ---------------------------------------------------------------------------
    # Preset Management
    # ---------------------------------------------------------------------------

    @classmethod
    def _get_preset_list(cls, bank):
        presets = []
        for i, fpath in enumerate(cls.find_all_preset_files(bank[0], cls.preset_fexts, recursion=0)):
            fname = os.path.basename(fpath)
            title, ext = os.path.splitext(fname)
            presets.append([fpath, i, title.replace("_", " "), ext[1:].lower(), fname])
        return presets

    def get_preset_list(self, bank, processor=None):
        return self._get_preset_list(bank)

    @classmethod
    def get_preset_entries(cls, categories=("Sequencer",)):
        """One engine list entry per preset of the User and System banks ("EL/<preset>", see
        zynthian_lv2.add_electra_preset_engines): (key, title, category, path), in bank order.
        The title is the preset's (as _get_preset_list makes it), the category the bank folder's
        when it is one of categories, else the first of them. A title found again (the System
        bank's after the User bank's) is left out: the first one wins."""
        entries = []
        seen = set()
        for _, root in cls.root_bank_dirs:
            try:
                banks = sorted(e.name for e in os.scandir(root) if e.is_dir() and not e.name.startswith("."))
            except OSError:
                continue
            for bank in banks:
                cat = bank if bank in categories else categories[0]
                for fpath, _, title, _, _ in cls._get_preset_list([os.path.join(root, bank)]):
                    if title in seen:
                        continue
                    seen.add(title)
                    entries.append((f"EL/{title}", title, cat, fpath))
        return entries

    def cmp_presets(self, preset1, preset2):
        try:
            return preset1[0] == preset2[0]
        except (TypeError, IndexError):
            return False

    def set_preset(self, processor, preset, preload=False):
        """ze_source_load on the worker (python3, onReady): the slot's source, its JACK client
        made with the first one (the same name and jack_out later: kept, connections too)"""
        fpath = preset[0]
        if getattr(processor, "set_state_flag", False) and fpath == self.loaded_preset:
            # A ZS3 recall with the preset already playing: its values follow as zctrl values; a
            # load would restart the sequencer and lose the script's state
            return True
        if not os.path.isfile(fpath):
            logging.error(f"Electra {self.jackname}: no preset file {fpath}")
            return False
        if not self.lib:
            return False
        slot = self.lib_slot
        self._unregister_lanes()
        try:
            self.lib.run(lambda ze: ze.source_load(slot, fpath, None, self.jackname, self._jack_out(),
                                                   timeout_ms=LOAD_TIMEOUT_MS))
        except Exception as e:
            logging.error(f"Electra {self.jackname}: can't load {fpath} => {e}")
            self.lib_loaded = False
            return False
        new_client = not self.lib_loaded
        self.lib_loaded = True
        self.preset_name = preset[2]
        self.loaded_preset = fpath
        self._after_load(processor, new_client)
        return True

    def _after_load(self, processor, new_client):
        """A source came in (load, state set): its controllers and lanes. No transport catch-up:
        the runtime gives a source that comes up while rolling Song Position and Continue."""
        self.refresh_params(processor)
        self._schedule_lane_refresh()
        if new_client:
            try:
                from zynautoconnect import request_midi_connect
                request_midi_connect(True)
            except Exception as e:
                logging.debug(f"Can't request the MIDI connections => {e}")

    def read_pages(self):
        """The page views of the source's shown pages (and its current one), in page order:
        ze_pages, then ze_page_view of each (no paging: any page can be read)"""
        slot = self.lib_slot
        info = self.lib.now(lambda ze: ze.pages(slot, timeout_ms=VIEW_TIMEOUT_MS))
        current = info.get("current")
        views = []
        for page in info.get("pages", []):
            pid = page.get("id")
            if not isinstance(pid, int) or pid < 1 or (page.get("hidden") and pid != current):
                continue
            try:
                views.append(self.lib.now(lambda ze: ze.page_view(slot, pid, timeout_ms=VIEW_TIMEOUT_MS)))
            except electra_runtime.ElectraUnavailable:
                raise
            except Exception as e:
                logging.warning(f"Electra {self.jackname}: can't read page {pid} => {e}")
        return views

    @staticmethod
    def params_signature(params, screens):
        """What the zctrls are made of, without their values"""
        return (tuple((p.symbol, p.kind, tuple(sorted((k, repr(v)) for k, v in p.options.items()
                                                      if k not in ("value", "value_default"))))
                      for p in params), repr(screens))

    def refresh_params(self, processor=None, force=True, take_values=False):
        """Regenerate the processor's controllers from the preset's page views (sfizz's pattern).
        force=False (a CONTROLS_CHANGED, a resync): only when their structure changed; take_values:
        the page views' values into the zctrls (after lost value events)"""
        processor = processor or self.processor
        try:
            pages = self.read_pages() if self.lib and self.lib_loaded else []
        except Exception as e:
            logging.warning(f"Electra {self.jackname}: can't read the page views => {e}")
            return
        params, screens = params_from_pages(pages)
        widgets = widgets_from_pages(pages, params)
        native = native_pages(pages, params, widgets, self._preset_groups())
        sig = (self.params_signature(params, screens), repr(widgets), repr(native))
        if not force and sig == self.params_sig:
            if take_values and processor:
                self._take_values(params)
            return
        self.params_sig = sig
        self.params, self._ctrl_screens = params, screens
        with self.widget_lock:
            self.widgets = widgets
            self.native = native
            self.widgets_by_control = {w["control"]: w for w in widgets}
            for control in list(self.widget_frames):
                if control not in self.widgets_by_control:
                    del self.widget_frames[control]
            self.watched &= set(self.widgets_by_control)
        self.params_by_id = {(p.cid, p.vid): p for p in self.params}
        self.params_by_symbol = {p.symbol: p for p in self.params}
        self._ctrls = [[p.symbol, dict(p.options)] for p in self.params]
        if processor:
            processor.refresh_controllers()
            try:
                processor.init_ctrl_screens(force_refresh=True)
            except Exception as e:
                logging.debug(f"Can't signal new controller screens => {e}")
        logging.info(f"Electra {self.jackname}: {len(self.params)} controllers, {len(widgets)} widgets on "
                     f"{len(pages)} pages")

    def _take_values(self, params):
        """The page views' values into the zctrls, with value events' feedback rules"""
        for p in params:
            if p.kind != "trigger":
                self.on_value_event({"controlId": p.cid, "valueId": p.vid, "origin": "resync",
                                     "value": p.options.get("value")})

    # ---------------------------------------------------------------------------
    # Controllers Management
    # ---------------------------------------------------------------------------

    def send_controller_value(self, zctrl):
        """ze_set_value, queued (timeout 0: any thread, the UI's too)"""
        param = self.params_by_symbol.get(zctrl.symbol)
        if param is None or not self.lib or not self.lib_loaded:
            return
        value = zctrl.get_send_value()
        self.sent[(param.cid, param.vid)] = monotonic()
        slot = self.lib_slot
        if param.kind == "trigger":
            values = (param.vmax, param.vmin)
        else:
            values = (param.to_electra(value),)
        try:
            for v in values:
                self.lib.now(lambda ze: ze.set_value(slot, param.cid, v, param.vid, timeout_ms=0))
        except Exception as e:
            logging.warning(f"Electra {self.jackname}: can't set {param.symbol} => {e}")

    def zctrl_supports_modulation(self, zctrl):
        param = self.params_by_symbol.get(zctrl.symbol)
        return param is not None and param.kind != "trigger"

    # ---------------------------------------------------------------------------
    # Lua widgets (L3/L4 part 2: zynthian's Electra layout shows them as cells)
    # ---------------------------------------------------------------------------

    def _preset_groups(self):
        """The loaded preset file's group labels (preset_groups), read once a file"""
        path = self.loaded_preset
        if not path:
            return []
        if self._groups_of[0] != path:
            self._groups_of = (path, preset_groups(path))
        return self._groups_of[1]

    def get_electra_pages(self):
        """The pages as the Electra shows them (native_pages), for zyngui.zynthian_electra_model"""
        with self.widget_lock:
            return list(self.native)

    def get_electra_widgets(self):
        """The preset's widgets (widgets_from_pages), for zyngui.zynthian_electra_model"""
        with self.widget_lock:
            return list(self.widgets)

    def widget_watch(self, control, on=True):
        """The widget in (a cell shows it) or out of the runtime's visible set: recorded at once,
        then whenever it is dirty (ze_widget_watch, queued: any thread). control 0 with on False:
        every widget of the slot. True when queued."""
        if not self.lib or not self.lib_loaded:
            return False
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.widget_watch(slot, control, on, timeout_ms=0))
        except Exception as e:
            logging.warning(f"Electra {self.jackname}: can't {'watch' if on else 'unwatch'} widget {control} => {e}")
            return False
        with self.widget_lock:
            if control == 0 and not on:
                self.watched.clear()
            elif on:
                self.watched.add(control)
            else:
                self.watched.discard(control)
        return True

    def on_lib_frame(self, control, data, generation):
        """A widget's new frame (the poller's ze_widget_frame): kept, then the listeners hear of it"""
        with self.widget_lock:
            old = self.widget_frames.get(control)
            if old is not None and old[1] == generation and old[0] == data:
                return
            self.widget_frames[control] = (data, generation)
        for listener in list(frame_listeners):
            try:
                listener(self, control)
            except Exception as e:
                logging.warning(f"Electra {self.jackname}: widget frame listener => {e}")

    def widget_frame(self, control):
        """(display list bytes, generation) of the widget's latest frame; (b"", 0) before one"""
        with self.widget_lock:
            return self.widget_frames.get(control, (b"", 0))

    def widget_touch(self, control, event, x, y, touch_id=0):
        """A touch (ZE_TOUCH_*) at x, y of the widget's logical coordinates to its touch callback
        (ze_touch_control, queued). False: no widget, or its script has no touch callback"""
        if not self.lib or not self.lib_loaded:
            return False
        with self.widget_lock:
            w = self.widgets_by_control.get(control)
        if w is None or not w.get("touch_callback"):
            return False
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.touch_control(slot, control, event, x, y, touch_id, timeout_ms=0))
            return True
        except Exception as e:
            logging.debug(f"Electra {self.jackname}: touch on widget {control} => {e}")
            return False

    def widget_pot(self, control, pot, event, delta=0, fine=False, steps=None):
        """Knob pot (1-12, one of the widget's inputs) turned by delta encoder detents (event
        ZE_POT_CHANGE) or touched (ZE_POT_TOUCH_DOWN / _UP, which ends the library's banked
        remainder). A widget whose script has knob callbacks (hasPotCallback) gets them queued
        (ze_pot_control): a turn as ZE_POT_TURN (fine: ZE_POT_TURN_FINE), POT_STEPS_PER_DETENT
        knob steps a detent, scaled by the library as the unit scales its knob; steps (a drag on
        the cell, a virtual knob) gives the knob steps (1/64 turn) instead of detents. Otherwise a
        turn steps the input's value as the unit does (its zctrl)."""
        if not self.lib or not self.lib_loaded:
            return False
        with self.widget_lock:
            w = self.widgets_by_control.get(control)
        if w is None:
            return False
        if not w.get("pot_callback"):
            self._pot_fallback(control, pot, event, delta)
            return True
        if event == ZE_POT_CHANGE:
            steps = int(steps) if steps is not None else int(delta) * POT_STEPS_PER_DETENT
            if not steps:
                return True
            event = ZE_POT_TURN_FINE if fine else ZE_POT_TURN
        else:
            steps = 0
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.pot_control(slot, control, pot, event, steps, timeout_ms=0))
        except Exception as e:
            logging.debug(f"Electra {self.jackname}: knob {pot} on widget {control} => {e}")
        return True

    def _pot_fallback(self, control, pot, event, delta):
        """A widget without knob callbacks: a turn of delta detents steps the input's value (its zctrl)"""
        if event != ZE_POT_CHANGE or not delta or self.processor is None:
            return
        w = self.widgets_by_control.get(control)
        vid = next((i.get("valueId") for i in (w or {}).get("inputs", []) if i.get("potId") == pot), None)
        param = self.params_by_id.get((control, vid or "value"))
        zctrl = self.processor.controllers_dict.get(param.symbol) if param is not None else None
        if zctrl is not None:
            zctrl.nudge(delta)

    # ---------------------------------------------------------------------------
    # Lanes (data pipes) as modulation sources
    # ---------------------------------------------------------------------------

    def _modulation(self):
        return getattr(self.state_manager, "modulation", None)

    def _source_id(self, lane):
        return f"proc:{self.processor.id}:{lane.key}"

    def _register_lane(self, lane):
        """Register a lane as a modulation source (once the processor is known)"""
        modulation = self._modulation()
        if modulation is None or self.processor is None or lane.source is not None:
            return
        from zyngine.zynthian_modulation import ModulationSource
        name = f"{self.preset_name}: {lane.name}" if self.preset_name else lane.name
        lane.source = ModulationSource(self._source_id(lane), name=name,
                                       bipolar=lane.range == "-1..1", owner=self.processor)
        lane.source.lane = lane.key
        modulation.register_source(lane.source)
        logging.info(f"Electra {self.jackname}: lane {lane.key} ({lane.range}) => source {lane.source.id}")

    def _unregister_lanes(self):
        """The preset's lanes go (preset change, removal): their sources are unregistered, their
        bindings stay (dormant, back with the same lane)"""
        modulation = self._modulation()
        with self.lanes_lock:
            lanes, self.lanes = self.lanes, {}
        for lane in lanes.values():
            if lane.source is not None and modulation is not None:
                modulation.unregister_source(lane.source.id)
            lane.source = None

    def refresh_lanes(self):
        """ze_lanes of the slot: every pipe of the preset (also before its first sample), and
        the range seen so far. The key is bank 1, slot 1 whatever the runtime slot (one source
        per engine): the lane ids stay M4's."""
        if not self.lib or not self.lib_loaded:
            return
        slot = self.lib_slot
        for info in self.lib.now(lambda ze: ze.lanes(slot, timeout_ms=VIEW_TIMEOUT_MS)):
            if info.get("slot") != slot or not info.get("name"):
                continue
            key = (1, SLOT, info["name"])
            with self.lanes_lock:
                lane = self.lanes.get(key)
                if lane is None:
                    lane = self.lanes[key] = Lane(*key)
            if info.get("min") is not None:
                lane.observe(info["min"], info.get("max"))
            self._register_lane(lane)

    def _schedule_lane_refresh(self):
        for timer in self.lane_timers:
            timer.cancel()
        self.lane_timers = []
        for delay in LANE_RELIST:
            timer = Timer(delay, self._lane_refresh_task)
            timer.daemon = True
            timer.start()
            self.lane_timers.append(timer)

    def _lane_refresh_task(self):
        if not self.exit_flag:
            try:
                self.refresh_lanes()
            except Exception as e:
                logging.warning(f"Electra {self.jackname}: can't read the lanes => {e}")

    def on_lane(self, bank, slot, name, value):
        key = (bank, slot, name)
        lane = self.lanes.get(key)
        if lane is None:
            with self.lanes_lock:
                lane = self.lanes.get(key)
                if lane is None:
                    lane = self.lanes[key] = Lane(bank, slot, name)
        lane.observe(value)
        if lane.source is None:
            self._register_lane(lane)
        if lane.source is not None:
            lane.source.push(lane.normalise(value))

    def get_lanes(self):
        """[{key, name, range, min, max, source}] of the loaded preset (for a UI)"""
        with self.lanes_lock:
            lanes = list(self.lanes.values())
        return [{"key": lane.key, "name": lane.name, "range": lane.range, "min": lane.min,
                 "max": lane.max, "source": lane.source.id if lane.source else None} for lane in lanes]

    # ---------------------------------------------------------------------------
    # State: the source's state in snapshots (docs/electra-engine.md "State")
    # ---------------------------------------------------------------------------

    def get_plugin_state(self, processor):
        """ze_state_get of the slot (on the worker): the preset, its Lua, data and values (format
        electra-state 1) in the one-preset slot-1 form, saved with the snapshot as the
        processor's "lv2_state" (zynthian_state_manager.add_plugin_states)"""
        if not self.lib or not self.lib_loaded or not self.instance_dir:
            return None
        fpath = os.path.join(self.instance_dir, "state.json")
        slot = self.lib_slot
        try:
            self.lib.run(lambda ze: ze.state_get(slot, fpath, timeout_ms=STATE_GET_TIMEOUT_MS))
            with open(fpath) as f:
                state = json.load(f)
        except Exception as e:
            logging.error(f"Electra {self.jackname}: state get failed => {e}")
            return None
        if state.get("format") != "electra-state":
            return None
        return portable_state(state)

    def set_plugin_state(self, processor, state):
        """ze_state_set into the slot (on the worker); True when restored. A slot without a source
        gets the state's preset loaded first: ze_state_set keeps the slot's JACK client but makes
        none."""
        if not isinstance(state, dict) or state.get("format") != "electra-state" or not self.lib:
            return False
        fpath = os.path.join(self.instance_dir, "state.json")
        slot = self.lib_slot
        state = portable_state(state)
        try:
            with open(fpath, "w") as f:
                json.dump(state, f)
        except OSError as e:
            logging.error(f"Electra {self.jackname}: can't write its state => {e}")
            return False
        self._unregister_lanes()
        new_client = not self.lib_loaded
        try:
            if new_client:
                epr = self._stage_state_preset(state)
                self.lib.run(lambda ze: ze.source_load(slot, epr, None, self.jackname, self._jack_out(),
                                                       timeout_ms=LOAD_TIMEOUT_MS))
                self.lib_loaded = True
            self.lib.run(lambda ze: ze.state_set(slot, fpath, timeout_ms=LOAD_TIMEOUT_MS))
        except Exception as e:
            logging.error(f"Electra {self.jackname}: state set failed => {e}")
            return False
        self.lib_loaded = True
        presets = state.get("presets") or [{}]
        self.preset_name = presets[0].get("name") or self.preset_name
        if processor.preset_info:
            self.loaded_preset = processor.preset_info[0]
        self._after_load(processor, new_client)
        return True

    def _stage_state_preset(self, state):
        """The state's preset (and script) as files in the instance directory, for a first load"""
        preset = state["presets"][0]
        directory = os.path.join(self.instance_dir, "presets")
        os.makedirs(directory, exist_ok=True)
        epr = os.path.join(directory, "state-preset.epr")
        lua = os.path.splitext(epr)[0] + ".lua"
        text = preset["epr"] if isinstance(preset["epr"], str) else json.dumps(preset["epr"])
        with open(epr, "w") as f:
            f.write(text)
        if preset.get("lua"):
            with open(lua, "w") as f:
                f.write(preset["lua"])
        elif os.path.exists(lua):
            os.remove(lua)
        return epr

    # get_extended_config / set_extended_config stay unused: the snapshot keys them by engine
    # ("EL/3") but looks them up by engine code ("EL"), and they are per engine, not per processor


# ******************************************************************************
