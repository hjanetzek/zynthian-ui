# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian Engine (zynthian_engine_anton)
#
# The Anton engine: Electra One presets (sequencers, LFOs: Euclidean,
# Cartesian, Send LFO, ...) as a MIDI Tool of a chain (docs/anton-engine.md).
# They play the chain's synth, follow zynseq's JACK transport, show their
# controls as zctrls and offer their data pipes ("lanes") as modulation sources
# (zynthian_modulation).
#
# Each processor's preset is a source of the one Anton runtime inside
# zynthian's process (zynthian_anton_runtime: Anton's libanton.so),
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
import sys
import json
import ctypes
import logging
from threading import Lock, Event, Timer, Thread
from time import monotonic

from zynconf import zynthian_paths
from zyngine.zynthian_engine import zynthian_engine
from zyngine import zynthian_anton_runtime as anton_runtime
from zyngine.zynthian_signal_manager import zynsigman

# zyngine/__init__ star-imports the engines: only the class
__all__ = ["zynthian_engine_anton"]

# ------------------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------------------

LOAD_TIMEOUT_MS = 30000      # anton_source_load / anton_state_set: python3 and the preset's onReady
UNLOAD_TIMEOUT_MS = 10000
STATE_GET_TIMEOUT_MS = 10000
VIEW_TIMEOUT_MS = 2000       # anton_pages / anton_page_view / anton_lanes
# The layout of an editor project a load places (anton_source_layout, API 11): "auto" (the mk2
# one when the project has one with controls, else the Electra One Mini's; in chain control's
# AUTO_MINI_GRIDS the Mini's when the project has one: resolve_layout), "mk2", "mini"
SOURCE_LAYOUTS = ("auto", "mk2", "mini")
# Chain control's layouts (ZYNTHIAN_QT_CONTROL_LAYOUT) in which Auto loads a project's Mini layout
# (the Grid layout with Anton Pages "mini": zyngui.zynthian_control_grid_data.reported_layout)
AUTO_MINI_GRIDS = ("grid44-mini",)
LAYOUT_TITLES = {"mk2": "mk2", "mini": "Mini"}
SLOT = 1                     # The slot of a saved state's preset (and of the lane ids): one per engine
FB_HOLD = 0.3                # Seconds a value change from zynthian has priority over value events
TEXTS_MAX = 512              # Formatted texts kept per value (display value => text)
TEXT_HOLD = 0.5              # A value sent by zynthian shows the previous text until its own comes (s, at most)
LANE_RELIST = (1.0, 4.0, 12.0)  # Seconds after a preset load to read the lanes' ranges again
ORIGINS = {0: "internal", 1: "midi", 2: "lua", 3: "modulation", 4: "file"}   # ANTON_ORIGIN_* as 7E 63's
VIEW_CHANGED = 1
VIEW_PAGE_SWITCHED = 2
VIEW_CONTROLS_CHANGED = 3
VIEW_OVERLAY = 7             # API 15: a detail page over the current page opened (arg 1) or closed (0)
VIEW_REREAD_MIN = 0.1        # Seconds between two reads of a page's view for its live colours (CHANGED), API < 17
# From VIEW_PUSH_API on CHANGED is pushed right after the firmware pass the change ran in (about 1 ms
# after a pad's anton_set_value), at most one per page per view_coalesce_ms (the runtime's
# VIEW_COALESCE_MS, 5 ms; the last change always reported): no throttle of zynthian's own, a page's
# re-read is queued once (the CHANGED of one burst merge while it waits for the worker).
VIEW_REREAD_MIN_PUSH = 0.0
VIEW_PUSH_API = 17
# The settle read (docs/anton-engine.md "Live colours"): up to API 15 ANTON_VIEW_CHANGED covers the
# source's current page only, a script's recolour of another page (Step Seq's Steps pads after a
# toggle, Clear, Multi, a length change) comes without an event. VIEW_SETTLE after a source's last
# value or view event (its script recolours in the same pass, 40-90 ms after the value event in the
# VM) the pages with pads and the page a layout shows are read again; a stream of events delays it
# VIEW_SETTLE_MAX at most. From VIEW_ALL_PAGES_API on the library reports CHANGED for every page.
VIEW_SETTLE = 0.15
VIEW_SETTLE_MAX = 1.0
VIEW_ALL_PAGES_API = 16
# An encoder detent as Electra knob steps (ANTON_POT_TURN's delta, 1/64 turn; fine: ANTON_POT_TURN_FINE,
# 1/512 turn): zynthian's encoders have 24 detents a turn, 3 steps each move a widget as far per
# degree as the unit's knob does (include/anton.h "Knob steps")
POT_STEPS_PER_DETENT = 3
ANTON_EINVAL = -1
ANTON_EREFUSED = -6
ANTON_POT_TOUCH_DOWN, ANTON_POT_CHANGE, ANTON_POT_TOUCH_UP, ANTON_POT_TURN, ANTON_POT_TURN_FINE = 1, 2, 3, 4, 5

# Who hears of new widget frames: f(engine, control), called on the runtime's poller thread (the Qt
# layout hands it to its UI thread)
frame_listeners = []

# Who hears of a source's page switches (ANTON_VIEW_PAGE_SWITCHED, API 12: its script's
# commands.run("switchPage"...), pages.display, the preset's "< PAGE >" buttons): f(engine, page id),
# called on the runtime's poller thread (the Qt layout hands it to its UI thread)
page_listeners = []

# Who hears of a source's view changes that need no new zctrls (docs/anton-engine.md "Detail pages",
# "Live colours"): f(engine, what), what "colors" (a control's colour changed: get_anton_pages,
# get_anton_detail) or "detail" (a detail page opened or closed: get_anton_detail), called on the
# runtime's worker thread (the Qt layout hands it to its UI thread)
view_listeners = []

# What a source's JACK port midi_out (the chain's MIDI from the source) carries: "din1", MIDI IO
# port 1, where the sequencer presets send by default (Euclidean, Cartesian: OUT IFACE "MIDI IO",
# port 1); "port1" for presets sending on USB Dev port 1. $ZYNTHIAN_ANTON_JACK_OUT changes it
# (port1, port2, din1, din2, ctrl, merge).
JACK_OUT = os.environ.get("ZYNTHIAN_ANTON_JACK_OUT", "din1")
JACK_OUT_CODES = {"port1": 0, "port2": 1, "ctrl": 2, "din1": 3, "din2": 4, "merge": -1}   # ANTON_PORT_*


def control_grid_layout():
    """Chain control's layout ("grid44", "grid44-mini", "v5" ...): as its screen reported it
    (zyngui's shared_selection.grid_layout, SS_GUI_CONTROL_GRID_LAYOUT), else (no screen, or
    the module not loaded: the Tk UI, headless) the configured one (ZYNTHIAN_QT_CONTROL_LAYOUT)"""
    gd = sys.modules.get("zyngui.zynthian_control_grid_data")
    selection = getattr(gd, "shared_selection", None)
    layout = getattr(selection, "grid_layout", None)
    if not isinstance(layout, str):
        layout = os.environ.get("ZYNTHIAN_QT_CONTROL_LAYOUT", "").strip()
        if layout == "grid":
            # (as reported_layout: the Grid layout's name carries the Anton Pages option)
            mini = os.environ.get("ZYNTHIAN_QT_GRID_ANTON", "").strip().lower() == "mini"
            layout = "grid44-mini" if mini else "grid44"
    return layout


def settle_reads_needed():
    """True while the library reports ANTON_VIEW_CHANGED for the source's current page only"""
    return anton_runtime.anton.ANTON_API_VERSION < VIEW_ALL_PAGES_API


def view_reread_min():
    """Seconds between two reads of a page's view (request_view): none once the library pushes its
    view events (VIEW_PUSH_API) and coalesces them itself, VIEW_REREAD_MIN before. The wrapper's
    version check is a minimum (anton_api_version() >= ANTON_API_VERSION, API 19: additions only),
    so a library has at least the API of its constant."""
    return VIEW_REREAD_MIN_PUSH if anton_runtime.anton.ANTON_API_VERSION >= VIEW_PUSH_API else VIEW_REREAD_MIN


# ------------------------------------------------------------------------------
# The port map (API 10, anton_source_ports; docs/anton-engine.md "Port map")
# ------------------------------------------------------------------------------

# The unit's outputs as the map names them, in the order the picker lists them; the unit's names
# for them; their own JACK ports (M3's names, then usbhost1/2: include/anton.h "The port map")
PORT_IDS = ("midi1", "midi2", "usbdev1", "usbdev2", "usbhost1", "usbhost2", "ctrl")
PORT_NAMES = {"midi1": "MIDI IO 1", "midi2": "MIDI IO 2", "usbdev1": "USB DEV 1", "usbdev2": "USB DEV 2",
              "usbhost1": "USB HOST 1", "usbhost2": "USB HOST 2", "ctrl": "CTRL"}
PORT_JACK = {"midi1": "MIDI 1 out", "midi2": "MIDI 2 out", "usbdev1": "Port 1 out", "usbdev2": "Port 2 out",
             "usbhost1": "usbhost1", "usbhost2": "usbhost2", "ctrl": "CTRL out"}
# Two interfaces of one port number to the chain need "merge" (the library's doubling check)
PORT_NUMBER = {"midi1": 1, "usbdev1": 1, "usbhost1": 1, "midi2": 2, "usbdev2": 2, "usbhost2": 2}
# The input zynthian feeds from the chain (autoconnect: the source's first input, "Port 1 in")
CHAIN_INPUT = "usbdev1"
LABEL_LEN = 10
PORT_TIMEOUT_MS = 2000
ANTON_ENOSOURCE = -5

# A target in the model (the processor's saved state): "chain" (midi_out, merged), "off" (dropped),
# "dev:<uid>" (a MIDI output device of zynautoconnect.devices_out by its uid: hardware MIDI outs,
# USB MIDI devices, the USB gadget) or "chain:<id>" (another chain's MIDI input); an output not in
# the model follows the library's default
TARGET_CHAIN = "chain"
TARGET_OFF = "off"


def port_label(text):
    """A label as the unit shows it: at most LABEL_LEN characters"""
    return re.sub(r"\s+", " ", str(text or "")).strip()[:LABEL_LEN].rstrip()


def target_kind(target):
    """("chain"|"off"|"dev"|"to-chain"|None, argument) of a model target"""
    if target == TARGET_CHAIN:
        return "chain", None
    if target == TARGET_OFF:
        return "off", None
    if isinstance(target, str) and target.startswith("dev:"):
        return "dev", target[4:]
    if isinstance(target, str) and target.startswith("chain:"):
        try:
            return "to-chain", int(target[6:])
        except ValueError:
            return None, None
    return None, None


def clean_port_model(outputs):
    """The outputs of a saved model that make sense (known ids, known targets)"""
    out = {}
    for pid, target in (outputs or {}).items():
        if pid in PORT_IDS and target_kind(target)[0] is not None:
            out[pid] = target
    return out


# A chain's MPE controller input zone (zynthian_chain.mpe_input_zone) as Anton's input setting
# ("inputs".ID."mpe", API 24): the member channels Anton decodes on its chain input
MPE_INPUT_ZONES = {"lower": "lower", "upper": "upper", "both": "both", "auto": "learn"}


def build_port_map(outputs, merge=False, defaults=None, label_of=None, input_mpe=None):
    """The JSON object for anton_source_ports from the model: None when no output is set and the
    input takes no MPE (the library's default). outputs {id: target}; defaults {id:
    "chain"|"port"|None}: the library's default routes, for the outputs the model leaves out (else
    their own port); label_of(target): the label of a destination ("dev:"/"chain:"). Chain ->
    "chain", Off -> null, a destination -> "port" (zynautoconnect connects the output's JACK port
    to it). input_mpe: the chain input's MPE zones ("lower", "upper", "both", "learn"; the chain's
    MPE controller input), else None (Anton's default: learned from an MCM)."""
    outputs = clean_port_model(outputs)
    if not outputs and not input_mpe:
        return None
    result = {}
    for pid in PORT_IDS:
        target = outputs.get(pid)
        kind, _ = target_kind(target)
        if kind == "chain":
            result[pid] = {"label": "Chain", "to": "chain"}
        elif kind == "off":
            result[pid] = {"label": "Off", "to": None}
        elif kind in ("dev", "to-chain"):
            label = port_label(label_of(target) if label_of else "") or ("Device" if kind == "dev" else "Chain In")
            result[pid] = {"label": label, "to": "port"}
        else:
            to = (defaults or {}).get(pid, "port")
            result[pid] = {"to": to} if to in ("chain", "port", None) else {"to": "port"}
    chain_in = {"label": "Chain In"}
    if input_mpe:
        chain_in["mpe"] = input_mpe
    return {"outputs": result, "inputs": {CHAIN_INPUT: chain_in}, "merge": bool(merge)}


def port_destinations(state_manager, own_chain=None):
    """zynthian's MIDI destinations for an output: [(target, title, label)]: the MIDI output
    devices zynautoconnect knows (hardware MIDI outs, USB MIDI devices, the USB gadget, network
    and BLE ports; by uid, as chains' MIDI outputs keep them), then the other chains with a MIDI
    input (their first MIDI processor or synth, as chain-to-chain routing connects them)"""
    out = []
    try:
        import zynautoconnect
        devices = list(zynautoconnect.devices_out)
    except Exception:
        devices = []
    for port in devices:
        aliases = getattr(port, "aliases", None) or []
        if len(aliases) > 1 and aliases[0]:
            out.append((f"dev:{aliases[0]}", aliases[1], port_label(aliases[1])))
    chain_manager = getattr(state_manager, "chain_manager", None)
    for chain_id, chain in (getattr(chain_manager, "chains", None) or {}).items():
        if chain is own_chain or not (getattr(chain, "midi_slots", None) or getattr(chain, "synth_slots", None)):
            continue
        try:
            name = chain.get_name() or f"Chain {chain_id}"
        except Exception:
            name = f"Chain {chain_id}"
        # The label without the "N#" of the chain's MIDI channel: the unit has 10 characters
        out.append((f"chain:{chain_id}", name, port_label(re.sub(r"^\d+#", "", name))))
    return out


def port_map_doubles(routes):
    """The port numbers with more than one interface to the chain (routes {id: "chain"|...}):
    what needs "merge" """
    seen = {}
    for pid, to in routes.items():
        if to == "chain" and pid in PORT_NUMBER:
            seen.setdefault(PORT_NUMBER[pid], []).append(pid)
    return sorted(n for n, ids in seen.items() if len(ids) > 1)


def range_of(lo, hi):
    """The range class of observed values, as anton_lanes names it"""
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

class AntonParam:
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
        self.texts = {}             # number: display value => the library's text for it (its formatter)
        self.shown = None           # number: the current value's text (set_text, text_for), held while a sent value's comes
        self.pending = None         # number: (text key, deadline) of a value sent whose text isn't known yet

    @staticmethod
    def text_key(value):
        try:
            return round(float(value), 4)
        except (TypeError, ValueError):
            return None

    def set_text(self, value, text):
        """The library's text for a display value (a value event's, a page view's); True: it changed"""
        key = self.text_key(value)
        if key is None or self.kind != "number":
            return False
        text = (text or "").strip()
        self.shown = text or None   # the control's current value (page views and value events give that)
        if not text:
            return self.texts.pop(key, None) is not None
        if self.texts.get(key) == text:
            return False
        if len(self.texts) >= TEXTS_MAX:
            self.texts.pop(next(iter(self.texts)), None)
        self.texts[key] = text
        return True

    def text_for(self, value):
        """The library's text for a zctrl value, None: not known (a list's and a toggle's labels serve).
        A value zynthian just sent whose text hasn't come back yet keeps the previous text (TEXT_HOLD):
        the centred value doesn't flicker through the raw number for the few ms until the echo."""
        if self.kind != "number" or value is None:
            return None
        try:
            key = self.text_key(self.to_anton(value))
        except (TypeError, ValueError):
            return None
        text = self.texts.get(key)
        if text is not None:
            self.shown = text
            return text
        pending = self.pending
        if pending is not None and pending[0] == key and monotonic() < pending[1]:
            return self.shown
        self.shown = None           # the raw value is shown: nothing to hold on to
        return None

    def text_sent(self, value):
        """zynthian sent this display value: until its text comes back (or TEXT_HOLD), text_for keeps
        the previous text for it"""
        key = self.text_key(value)
        if self.kind == "number" and key is not None and key not in self.texts:
            self.pending = (key, monotonic() + TEXT_HOLD)

    def text_came(self, value):
        """A value event for this display value came (with or without a text): the hold ends; True if
        one was held (the layouts redraw: its text, or the raw value)"""
        pending = self.pending
        if pending is not None and pending[0] == self.text_key(value):
            self.pending = None
            return True
        return False

    def to_anton(self, value):
        """A zctrl value as anton_set_value's display value (14 55's): a list's index as its item's value, numbers rounded"""
        if self.kind == "list":
            i = min(len(self.items) - 1, max(0, int(round(value))))
            return self.items[i]
        if self.kind in ("toggle", "trigger"):
            return self.vmax if value >= (self.vmin + self.vmax) / 2 else self.vmin
        if isinstance(value, float):
            value = int(round(value))
        return min(self.vmax, max(self.vmin, value))

    def from_anton(self, value):
        """A value event's (or page view's) display value as the zctrl's value (a list: its index)"""
        if self.kind == "list":
            return min(len(self.items) - 1, max(0, int(value)))
        return value


def param_symbol(cid, vid):
    return f"e{cid}" if vid == "value" else f"e{cid}_{re.sub(r'[^A-Za-z0-9]+', '_', str(vid))}"


def params_from_pages(pages, detail_pages=()):
    """AntonParams and controller screens from page views (01 52 JSONs, one per page, in page
    order): one zctrl per control value; a list's items as labels, toggle pads as toggles,
    momentary pads as triggers; text boxes and controls without values are left out. Screens of 4
    per page, the controls in the page's order (control set, row, column), named after the page;
    detail pages (the ids in detail_pages: anton_pages' "detail") have zctrls but no screens (they
    are no pages of the navigation; the Grid layout shows them as a panel). Returns (params,
    screens)."""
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
                    options.update(is_trigger=True, is_momentary=True, value_min=vmin, value_max=vmax,
                                   value=vmin, is_integer=True)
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
                param = AntonParam(cid, vid, kind, symbol, name, page_id, page_name, options,
                                   items, vmin, vmax)
                param.set_text(value, v.get("text"))
                params.append(param)
                if not options["not_on_gui"]:
                    symbols.append(symbol)
        if page_id in detail_pages:
            continue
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
    """The Lua widgets of page views (in page order), as the Grid layout places them
    (zyngui.zynthian_grid_model): [{control, name, page_id, page_name, group_symbol, bounds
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
                     "switch_callback": bool(c.get("hasSwitchCallback")),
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


GROUP_VARIANTS = ("default", "highlighted", "buttonlike")


def page_groups(view):
    """A page view's groups (electra-one 6d0fe2e: "groups", every group of the page, hidden ones
    included, live: Lua's changes too) as the layout draws them: [{name, color, variant, row,
    column, columns, rows}] from 0, the shown ones with a name; their cell and span are the
    firmware's (a label bar in the row of the controls under it, a frame in the row of its
    controls; rows > 1: a frame over that many rows), else from the bounds (group_place)"""
    out = []
    for g in view.get("groups") or ():
        if not isinstance(g, dict) or not g.get("visible", True) or not str(g.get("name") or "").strip():
            continue
        cell, span = g.get("cell"), g.get("span")
        if isinstance(cell, dict) and isinstance(span, dict):
            row, column = max(0, _int(cell.get("row"), 1) - 1), max(0, _int(cell.get("column"), 1) - 1)
            columns, rows = max(1, _int(span.get("columns"), 1)), max(1, _int(span.get("rows"), 1))
        else:
            place = group_place(g.get("bounds"))
            if place is None:
                continue
            row, column, columns, rows = place
        variant = g.get("variant") if g.get("variant") in GROUP_VARIANTS else "default"
        out.append({"name": str(g["name"]).strip(), "color": str(g.get("color") or "FFFFFF").upper(),
                    "variant": variant, "row": row, "column": column, "columns": columns, "rows": rows})
    return out


GRID_MK2 = {"columns": 6, "rows": 6, "device": "mk2"}
MINI_BUTTONS = 4                # an Electra One Mini preset's context buttons (pots 9-12)


def page_grid(view):
    """A page view's grid (API 11 "grid"): {columns, rows, device}; the mk2's 6 x 6 without one"""
    grid = view.get("grid")
    if not isinstance(grid, dict):
        return dict(GRID_MK2)
    device = grid.get("device") if grid.get("device") in ("mk2", "mini") else "mk2"
    return {"columns": max(1, _int(grid.get("columns"), 6)), "rows": max(1, _int(grid.get("rows"), 6)),
            "device": device}


def native_pages(pages, params, widgets):
    """The pages as the Electra shows them, for the layout's native placement (zyngui.
    zynthian_grid_model): [{page_id, name, controls, groups, grid, buttons}], one per page view. A
    control: {control, name, type, mode, color (hex as the page view gives it), row, column,
    columns, rows (its cell and span in the page's grid, from 0), symbols (its shown values'
    zctrls, in value order), knob (the symbol its knob turns: its first input's value, else the
    active one, else the first), pot (its knob: the first input's potId, None), switch (its
    script set setSwitchCallback: a knob push reaches it, switch_control), widget (a Lua
    widget)}; invisible controls and controls without shown values (text boxes) are left out.
    Groups: the page view's (page_groups). grid: the page's grid (page_grid: an Electra One Mini
    preset's {"columns": 4, "rows": 2, "device": "mini"}); buttons: a Mini preset's four context
    buttons below the grid (the page view's "buttons"; None for an mk2 preset), each a control
    as above with its slot (1-4) and pot (9-12), or None for an empty slot (or a hidden control);
    their controls are not in controls (nor their label bands in groups)."""
    by_id = {(p.cid, p.vid): p for p in params}
    widget_ids = {w["control"] for w in widgets}
    out = []
    for view in pages:
        page = view.get("page") or {}
        page_id = page.get("id")
        page_name = (page.get("name") or "").strip() or f"Page {page_id}"
        grid = page_grid(view)
        mini = grid["device"] == "mini"
        controls = []
        by_control = {}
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
            switch = bool(c.get("hasSwitchCallback"))
            if not symbols and not widget and not switch:
                continue
            knob = None
            for vid in [i.get("valueId") for i in c.get("inputs") or []] + [c.get("activeValueId")]:
                p = by_id.get((cid, vid or "value"))
                if p is not None and p.symbol in symbols:
                    knob = p.symbol
                    break
            pot = next((i.get("potId") for i in c.get("inputs") or [] if isinstance(i.get("potId"), int)), None)
            cell = c.get("cell") or {}
            span = c.get("span") or {}
            row, column = max(0, _int(cell.get("row"), 1) - 1), max(0, _int(cell.get("column"), 1) - 1)
            entry = {"control": cid, "name": (c.get("name") or "").strip(), "type": c.get("type"),
                     "mode": c.get("mode"), "color": str(c.get("color") or "FFFFFF").upper(),
                     "row": row, "column": column,
                     "columns": max(1, _int(span.get("columns"), 1)), "rows": max(1, _int(span.get("rows"), 1)),
                     "symbols": symbols, "knob": knob or (symbols[0] if symbols else None),
                     "pot": pot, "switch": switch, "widget": widget}
            by_control[cid] = entry
            if mini and (_int(c.get("button"), 0) > 0 or row >= grid["rows"]):
                continue    # a context button (below)
            if not symbols and not widget:
                continue    # (a switch callback only: reachable on a context button)
            controls.append(entry)
        buttons = None
        if mini:
            buttons = [None] * MINI_BUTTONS
            for b in view.get("buttons") or ():
                if not isinstance(b, dict):
                    continue
                n = _int(b.get("slot"), 0)
                entry = by_control.get(b.get("controlId"))
                if 1 <= n <= MINI_BUTTONS and entry is not None:
                    buttons[n - 1] = dict(entry, slot=n, pot=_int(b.get("potId"), 8 + n))
        groups = [g for g in page_groups(view) if not mini or g["row"] < grid["rows"]]
        out.append({"page_id": page_id, "name": page_name, "controls": controls, "groups": groups,
                    "grid": grid, "buttons": buttons})
    return out


def native_shape(np):
    """A native page (native_pages' entry) without its controls' colours: what the Grid's cells are
    made of (a colour alone changes in place: native_colors)"""
    def bare(c):
        return {k: v for k, v in c.items() if k != "color"} if isinstance(c, dict) else c
    return dict(np, controls=[bare(c) for c in np.get("controls") or ()],
                buttons=None if np.get("buttons") is None else [bare(b) for b in np["buttons"]])


def native_colors(np):
    """{control id: colour} of a native page's controls and context buttons"""
    out = {c["control"]: c.get("color") for c in np.get("controls") or ()}
    for b in np.get("buttons") or ():
        if b is not None:
            out.setdefault(b["control"], b.get("color"))
    return out


def detail_place(overlay, grid):
    """The panel of a page view's "overlay" (API 15: {page, name, bounds, cell, span,
    controlSetId}) on its page's grid (page_grid): (row, column, columns, rows) from 0, clipped to
    the grid; the whole grid without cells"""
    cell, span = overlay.get("cell"), overlay.get("span")
    if not isinstance(cell, dict) or not isinstance(span, dict) or _int(cell.get("row"), 0) < 1:
        return 0, 0, grid["columns"], grid["rows"]
    row = max(0, min(grid["rows"] - 1, _int(cell.get("row"), 1) - 1))
    column = max(0, min(grid["columns"] - 1, _int(cell.get("column"), 1) - 1))
    columns = max(1, min(grid["columns"] - column, _int(span.get("columns"), 1)))
    rows = max(1, min(grid["rows"] - row, _int(span.get("rows"), 1)))
    return row, column, columns, rows


def project_layouts(fpath):
    """The layouts a preset file can be loaded with (anton_source_layout): an editor project's
    (.eproj, schemaVersion 3) "mk2" and / or "mini" (its layouts with controls); an older project
    or a preset (.epr) has the one it was made for. [] when the file can't be read."""
    try:
        with open(fpath) as f:
            data = json.load(f)
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    layouts = data.get("layouts")
    if isinstance(layouts, list) and layouts and data.get("schemaVersion") != 2:
        have = {l.get("targetDevice") for l in layouts if isinstance(l, dict) and l.get("slots")}
        return [d for d in SOURCE_LAYOUTS[1:] if d in have]
    layout = data.get("layout")
    device = None
    if isinstance(layout, dict):
        device = layout.get("targetDevice") or layout.get("tagetDevice")
    device = device or data.get("targetDevice")
    return ["mini"] if device == "mini" else ["mk2"]


# ------------------------------------------------------------------------------
# Lanes as modulation sources
# ------------------------------------------------------------------------------

class Lane:
    """A data pipe of the loaded preset: its range (declared by the modulation engine, else the
    observed one) and its modulation source"""

    def __init__(self, bank, slot, name):
        self.bank = bank
        self.slot = slot
        self.name = name
        self.min = None
        self.max = None
        self.declared = None
        self.range = "unknown"
        self.source = None
        self.id = None          # anton_lanes "id", its timestamped samples' lane_id (API 13)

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
        self._update_range()

    def declare(self, declared):
        """anton_lanes' "declared" (API 10): the range a native modulation declares for its pipe,
        known before any sample; None (a plain pipe, or a modulation whose offset + depth leave
        0..1 / -1..1): the observed range"""
        self.declared = declared if declared in ("0..1", "-1..1") else None
        self._update_range()

    def _update_range(self):
        self.range = self.declared or range_of(self.min, self.max)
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
# Anton Engine Class
# ------------------------------------------------------------------------------

# anton-ctrl's own presets (the package installs them, ${CMAKE_INSTALL_DATADIR}/anton/presets/<Bank>/,
# e.g. Automation/Basic_LFO.eproj): they need its library's API (the modulation module), so they come
# with it instead of with zynthian-data
ANTON_PACKAGE_PRESETS = os.environ.get("ZYNTHIAN_ANTON_PRESETS", "/usr/share/anton/presets")


class zynthian_engine_anton(zynthian_engine):

    # ---------------------------------------------------------------------------
    # Config variables
    # ---------------------------------------------------------------------------

    preset_fexts = ["eproj", "epr"]
    root_bank_dirs = [
        ('User', zynthian_engine.my_data_dir + "/presets/anton"),
    ] + [('System', d) for d in zynthian_paths.system_data_paths("presets/anton")] + [
        ('System', ANTON_PACKAGE_PRESETS),
    ]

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
        # the user-facing name (zynthian_lv2.ANTON_TITLE): "Anton" is the code's, never shown
        self.name = "Lua Sources"
        self.nickname = "AT"
        self.type = "MIDI Tool"
        self.options['midi_chan'] = False
        self.options['replace'] = True
        if jackname:
            self.jackname = jackname
        elif self.state_manager:
            self.jackname = self.state_manager.chain_manager.get_next_jackname("anton")
        else:
            self.jackname = "anton-01"
        self.instance_dir = None
        self.processor = None
        self.exit_flag = False
        self.params = []                # AntonParams of the loaded preset
        self.params_by_id = {}          # (controlId, valueId) => AntonParam
        self.params_by_symbol = {}      # zctrl symbol => AntonParam
        self.params_sig = None          # What the zctrls were made of (regenerate when it changes)
        self.sent = {}                  # (controlId, valueId) => monotonic() of the last value sent
        self.held = set()               # (controlId, valueId) of momentary pads held down (send_controller_press)
        self.held_lock = Lock()
        self.discrete_seen = {}         # (controlId, valueId) => a list's / toggle's last value (on_value_text)
        self.lanes = {}                 # (bank, slot, name) => Lane
        self.lane_ids = {}              # lane_id (API 13) => Lane
        self.lanes_lock = Lock()
        self.lane_timers = []
        self.lanes_listed = False       # anton_lanes read since the load: a new lane's range is known
        self.lane_list_timer = None     # the read a lane's first sample asked for
        self.lanes_open = False         # a preset's lanes are taken (from its load to the next one)
        self.lane_gen = 0               # the loads' count: a list read for an earlier one is dropped
        self.lane_relist_time = 0.0     # the last list a sample of an unlisted pipe asked for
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
        self.widgets_all = []           # the widgets of every page, the detail pages' too
        # Detail pages (API 15, docs/anton-engine.md "Detail pages"): the preset's pages marked
        # "detail" (no pages of the navigation), their native pages, the overlay shown (the page
        # view's "overlay": None or {page, name, bounds, cell, span, controlSetId})
        self.detail_ids = set()
        self.detail_native = {}         # detail page id => native_pages' entry
        self.overlay = None
        self.view_lock = Lock()
        self.view_pending = set()       # pages whose view is to be read again (their colours)
        self.view_read_at = {}          # page => monotonic() of its last read
        self.settle_first = None        # monotonic() of the first event of a pending settle read
        self.settle_last = 0.0          # ... and of its last
        self.shown_page = None          # the page a layout showed last (page_shown)
        self.widget_frames = {}         # control => (display list bytes, generation): the latest
        self.widget_lock = Lock()
        self.watched = set()            # controls in the runtime's visible set (anton_widget_watch)
        # The port map (docs/anton-engine.md "Port map"): the model as wanted (saved with the
        # processor), the one in effect (autoconnect connects its destinations), the library's
        # default routes (for the outputs the model leaves out) and why the last map was refused
        self.port_outputs = {}          # id => target (TARGET_CHAIN, TARGET_OFF, "dev:<uid>", "chain:<id>")
        self.port_merge = False
        self.port_applied = {}          # the outputs of the last map the library took
        self.port_input_mpe = None      # its chain input's MPE zones (chain_input_mpe)
        self.port_defaults = {}         # id => the library's default "to" (stats, without a map)
        self.port_routes = {}           # id => "to" in effect (stats after the last apply)
        self.port_error = ""            # the last refusal's reason ("" when the map is in effect)
        self.preset_devices = []        # the loaded preset's devices [{port, name}]
        # The layout of an editor project the loads place (saved with the processor, applied with
        # anton_source_layout before each load; docs/anton-engine.md "Mini presets")
        self.source_layout = "auto"
        self.loaded_layout = None       # the layout the last load passed (resolve_layout)
        self.device = "mk2"             # the loaded preset's device (anton_pages "device")
        self.current_page = None        # the source's current page (the script's; anton_pages)
        # The note rings (API 22, docs/anton-engine.md "Note ids"): the slot's ring Anton writes each note's id and
        # parent into (the runtime's, kept per slot), and the ring its input is to read (N2: zynautoconnect gives
        # the chain's zmop ring when the source is the chain's first MIDI tool); what Anton took: (out, in)
        self.note_in_ring = None
        self.note_rings_set = None
        self.reset()
        self.start()

    # ---------------------------------------------------------------------------
    # The source in the runtime
    # ---------------------------------------------------------------------------

    def get_instance_dir(self):
        return os.path.join(self.my_data_dir, "anton", self.jackname)

    def start(self):
        """A slot in the runtime (created with the first processor). No source until a preset is
        loaded: its JACK client comes with it. Raises AntonUnavailable with the reason (the
        processor isn't made)."""
        if self.lib:
            return
        runtime = anton_runtime.get_runtime()
        match = re.search(r"(\d+)$", self.jackname)
        slot = runtime.attach(self, int(match.group(1)) - 1 if match else None)
        if slot is None:
            raise anton_runtime.AntonUnavailable(anton_runtime.MSG_UNAVAILABLE.format(
                f"{anton_runtime.MAX_SOURCES} Lua Sources processors run already"))
        self.lib = runtime
        self.lib_slot = slot
        self.exit_flag = False
        self.instance_dir = self.get_instance_dir()
        os.makedirs(self.instance_dir, exist_ok=True)
        if hasattr(zynsigman, "SS_GUI_CONTROL_GRID_LAYOUT"):
            zynsigman.register(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_LAYOUT, self.cb_grid_layout)
        logging.info(f"Anton {self.jackname}: source slot {slot} of the runtime")
        self._apply_note_rings()

    def stop(self):
        """The source ends (anton_source_unload on the worker: its JACK client closes); the slot
        is free again"""
        runtime, slot, loaded = self.lib, self.lib_slot, self.lib_loaded
        if not runtime:
            return
        logging.info(f"Anton {self.jackname}: source slot {slot} ends")
        self.exit_flag = True
        if hasattr(zynsigman, "SS_GUI_CONTROL_GRID_LAYOUT"):
            zynsigman.unregister(zynsigman.S_GUI, zynsigman.SS_GUI_CONTROL_GRID_LAYOUT, self.cb_grid_layout)
        for timer in self.lane_timers:
            timer.cancel()
        self._unregister_lanes()
        self.release_pads()
        self.lib = None
        self.lib_loaded = False
        self.port_applied = {}          # the unload takes the library's map with it
        self.port_input_mpe = None
        self.port_routes = {}
        with self.widget_lock:
            self.watched.clear()
            self.widget_frames.clear()
        # (the note rings detached first, after an attach still on the worker: the call returns once no cycle uses
        # them; the ring stays the runtime's)
        if hasattr(runtime.ze, "source_note_rings") and not runtime.dead:
            try:
                runtime.run(lambda ze: ze.source_note_rings(slot, None, None))
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: can't detach the note rings of slot {slot} => {e}")
        self.note_rings_set = None
        if loaded and not runtime.dead:
            try:
                runtime.run(lambda ze: ze.source_unload(slot, timeout_ms=UNLOAD_TIMEOUT_MS))
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: can't unload slot {slot} => {e}")
        runtime.detach(slot)

    def _jack_out(self):
        return JACK_OUT_CODES.get(JACK_OUT.lower(), 3)

    # ---------------------------------------------------------------------------
    # The runtime's events for this slot (its poller thread)
    # ---------------------------------------------------------------------------

    def on_lib_value(self, event):
        """anton_read_values' (slot, control, value_id, value, midi_value, origin, text): the text
        (the preset's formatter) kept for that value, the value into the zctrl"""
        _, cid, vid, value, _, origin, text = event
        self.on_value_text(cid, vid, value, text)
        # (a pad's colour may carry its state; CHANGED comes for the current page only, the script
        # recolours after this event: the settle read)
        self.request_settle()
        self.on_value_event({"controlId": cid, "valueId": vid, "value": value,
                             "origin": ORIGINS.get(origin, origin)})

    def on_value_text(self, cid, vid, value, text):
        """A value's text from the library (every origin: the echoes of zynthian's changes and of the
        modulated values too, a text belongs to its value). A list's or toggle's change may change
        how the numbers are formatted (a rate in Hz or note values): the numbers' texts are read
        again from the page views."""
        param = self.params_by_id.get((cid, vid))
        if param is None:
            return
        if param.kind == "number":
            changed = param.set_text(value, text)
            if param.text_came(value) or changed:
                self._text_changed(param)
        elif param.kind in ("list", "toggle") and self.lib_loaded:
            key = (cid, vid)
            if self.discrete_seen.get(key) != value:
                first = key not in self.discrete_seen
                self.discrete_seen[key] = value
                if not first:
                    self.request_resync(values=False)

    def _text_changed(self, param):
        """The text of a zctrl's current value may have changed: the layouts redraw it"""
        processor = self.processor
        zctrl = processor.controllers_dict.get(param.symbol) if processor is not None else None
        if zctrl is not None:
            zctrl.value_text_changed()

    def value_text(self, zctrl, value):
        """zctrl.value_text_fn: the library's text for the value (the preset's formatter), None
        without one (the zctrl's own label)"""
        param = self.params_by_symbol.get(zctrl.symbol)
        return param.text_for(value) if param is not None else None

    def on_lib_view(self, kind, page, arg):
        """A view event: CONTROLS_CHANGED (a load, Lua renamed/hid/re-ranged) regenerates the
        zctrls when what they are made of changed; PAGE_SWITCHED (API 12: one per change of the
        source's current page, whoever made it) is the source's current page, the page listeners
        hear of it; CHANGED (the page's view changed: colours, the control set; the values come as
        value events) reads that page's view again for its colours (request_view; API < 17 at most every
        VIEW_REREAD_MIN; a duplicate, the window's after the hook's, is one more harmless read); OVERLAY (API 15: a detail page opened or closed) reads the overlay and
        the detail page's view again (read_overlay)"""
        if kind == VIEW_CONTROLS_CHANGED:
            self.request_resync(values=False)
        elif kind == VIEW_PAGE_SWITCHED:
            self.page_switched(page)
        elif kind == VIEW_CHANGED:
            self.request_view(page if isinstance(page, int) and page > 0 else self.current_page)
            self.request_settle()       # (the current page's recolour may come with others')
        elif kind == VIEW_OVERLAY:
            self.request_overlay()
            self.request_settle()       # (a detail's open or close recolours the step picked)

    def page_switched(self, page):
        """The source's current page is now page (its id): kept (current_page), the page
        listeners hear of it. Every event is passed on, also one for the page a resync read
        already (the listeners compare with what they show)."""
        if not isinstance(page, int) or page < 1 or page in self.detail_ids:
            return      # (a detail page is no page of the navigation)
        self.current_page = page
        for listener in list(page_listeners):
            try:
                listener(self, page)
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: page listener => {e}")

    # ---------------------------------------------------------------------------
    # Live colours and detail pages (API 15; docs/anton-engine.md "Detail pages", "Live colours")
    # ---------------------------------------------------------------------------

    def _notify_view(self, what):
        for listener in list(view_listeners):
            try:
                listener(self, what)
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: view listener => {e}")

    def _take_colors(self, native, detail_native):
        """The colours of fresh native pages (of the same shape) into the ones kept: True when any
        changed (the pages kept are replaced, under the widget lock)"""
        with self.widget_lock:
            old = [native_colors(n) for n in self.native] + [native_colors(n) for n in self.detail_native.values()]
            new = [native_colors(n) for n in native] + [native_colors(n) for n in detail_native.values()]
            if old == new:
                return False
            self.native = native
            self.detail_native = {**self.detail_native, **detail_native}
            return True

    def _take_overlay(self, overlay, detail_ids=None):
        """The page view's "overlay" kept (None: no detail shows; a page that isn't a detail page
        counts as none): True when it changed"""
        ids = self.detail_ids if detail_ids is None else detail_ids
        if not isinstance(overlay, dict) or overlay.get("page") not in ids:
            overlay = None
        with self.widget_lock:
            if overlay == self.overlay:
                return False
            self.overlay = overlay
            return True

    def request_view(self, page):
        """Read page's view again on the worker (once while queued, at most every view_reread_min()
        per page: API 17 no throttle, before VIEW_REREAD_MIN): its colours (a pad's state on Step Seq's Steps pages) into the native pages;
        a change of its shape regenerates (request_resync)"""
        if not self.lib or not self.lib_loaded or not isinstance(page, int) or page < 1:
            return
        with self.view_lock:
            if page in self.view_pending:
                return
            self.view_pending.add(page)
            delay = self.view_read_at.get(page, -1e9) + view_reread_min() - monotonic()

        def read(ze=None):
            with self.view_lock:
                self.view_pending.discard(page)
                self.view_read_at[page] = monotonic()
            if self.lib and self.lib_loaded and not self.exit_flag:
                self._read_view(page)
        read.__name__ = f"view {self.jackname} page {page}"
        if delay > 0:
            timer = Timer(delay, lambda: self.lib and self.lib.submit(read))
            timer.daemon = True
            timer.start()
        else:
            self.lib.submit(read)

    def _read_view(self, page):
        """(the worker) page's view: its colours, and the overlay it reports"""
        slot = self.lib_slot
        view = self.lib.now(lambda ze: ze.page_view(slot, page, timeout_ms=VIEW_TIMEOUT_MS))
        self._take_view(view)

    def _take_view(self, view):
        """A fresh page view: a native page (or detail page) of the same shape takes its colours
        (the "colors" listeners hear of it), another shape regenerates the zctrls; its overlay"""
        pid = (view.get("page") or {}).get("id")
        with self.widget_lock:
            widgets_all = list(self.widgets_all)
            native = list(self.native)
            detail_native = dict(self.detail_native)
        fresh = native_pages([view], self.params, widgets_all)[0]
        if pid in detail_native:
            old = detail_native[pid]
            detail_native[pid] = fresh
        else:
            i = next((i for i, n in enumerate(native) if n.get("page_id") == pid), None)
            if i is None:
                return
            old, native[i] = native[i], fresh
        if repr(native_shape(old)) != repr(native_shape(fresh)):
            self.request_resync(values=False)
            return
        changed = self._take_colors(native, detail_native)
        if "overlay" in view and self._take_overlay(view.get("overlay")):
            self._notify_view("detail")
        elif changed:
            self._notify_view("colors")

    def page_shown(self, page):
        """A layout shows the source's page (its id): its view is read again (its colours may have
        changed while it wasn't the source's current page: no CHANGED for it), and with each
        settle read (request_settle)"""
        if isinstance(page, int) and page > 0:
            self.shown_page = page
        if isinstance(page, int) and page != self.current_page:
            self.request_view(page)

    def request_settle(self):
        """A value or view event of the source: VIEW_SETTLE after its last one (VIEW_SETTLE_MAX
        after the first at most) the pages whose colours may have changed without an event are read
        again (settle_pages, request_view). Only for a library that reports CHANGED for the current
        page only (API < VIEW_ALL_PAGES_API)."""
        if not self.lib or not self.lib_loaded or not settle_reads_needed():
            return
        now = monotonic()
        with self.view_lock:
            self.settle_last = now
            if self.settle_first is not None:
                return          # (a settle read is pending: it waits for this event too)
            self.settle_first = now
        self._settle_after(VIEW_SETTLE)

    def _settle_after(self, delay):
        if delay <= 0:
            self._settle()
            return
        timer = Timer(delay, self._settle)
        timer.daemon = True
        timer.start()

    def _settle(self):
        with self.view_lock:
            if self.settle_first is None:
                return
            wait = min(self.settle_last + VIEW_SETTLE, self.settle_first + VIEW_SETTLE_MAX) - monotonic()
            if wait > 0.001:
                again = True
            else:
                again = False
                self.settle_first = None
        if again:
            self._settle_after(wait)
            return
        if self.exit_flag:
            return
        for page in self.settle_pages():
            self.request_view(page)

    def settle_pages(self):
        """The pages a settle read reads, not the source's current page (its CHANGED comes): a
        source with pads (their colours may carry state: Step Seq's steps; its Mini Notes and Vel
        knobs grey with their step) every page of the navigation and the detail pages with pads; any
        other the page a layout shows"""
        pads = {p.page_id for p in list(self.params) if p.kind in ("trigger", "toggle")}
        pages = set()
        if pads:
            with self.widget_lock:
                pages = {n.get("page_id") for n in self.native}
            pages |= pads & set(self.detail_ids)
        if self.shown_page is not None:
            pages.add(self.shown_page)
        pages.discard(self.current_page)
        return sorted(p for p in pages if isinstance(p, int) and p > 0)

    def request_overlay(self):
        """ANTON_VIEW_OVERLAY: the current page's view (its "overlay") and the detail page's view
        read again on the worker; the "detail" listeners hear of it"""
        if not self.lib or not self.lib_loaded:
            return

        def read(ze=None):
            if self.lib and self.lib_loaded and not self.exit_flag:
                self._read_overlay()
        read.__name__ = f"overlay {self.jackname}"
        self.lib.submit(read)

    def _read_overlay(self):
        slot = self.lib_slot
        view = self.lib.now(lambda ze: ze.page_view(slot, 0, timeout_ms=VIEW_TIMEOUT_MS))
        overlay = view.get("overlay")
        page = overlay.get("page") if isinstance(overlay, dict) else None
        if page is not None and page not in self.detail_ids:
            # (a detail page not read yet: the pages again first)
            self.refresh_params(force=False)
        if page in self.detail_ids:
            try:
                self._take_view(self.lib.now(lambda ze: ze.page_view(slot, page, timeout_ms=VIEW_TIMEOUT_MS)))
            except anton_runtime.AntonUnavailable:
                raise
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: can't read detail page {page} => {e}")
        changed = self._take_overlay(overlay)
        self._notify_view("detail")
        return changed

    def get_anton_detail(self):
        """The detail page shown over the source's current page (the page view's "overlay"), for
        zyngui.zynthian_grid_model: None, or {page_id, name, row, column, columns, rows (the panel's
        cells on the page's grid, from 0), control_set (the control set whose knobs its controls
        take: 1-3), page (its native_pages entry), widgets (its widgets)}"""
        with self.widget_lock:
            overlay = self.overlay
            np = self.detail_native.get(overlay.get("page")) if overlay else None
            if np is None:
                return None
            widgets = [w for w in self.widgets_all if w["page_id"] == overlay.get("page")]
        row, column, columns, rows = detail_place(overlay, np.get("grid") or page_grid({}))
        return {"page_id": overlay.get("page"), "name": str(overlay.get("name") or np.get("name") or ""),
                "row": row, "column": column, "columns": columns, "rows": rows,
                "control_set": max(1, _int(overlay.get("controlSetId"), 1)), "page": np, "widgets": widgets}

    def detail_close(self):
        """The detail page shown closed, as its script's pages.closeDetail() (anton_detail_close,
        queued; a back button, a touch outside the panel): True when one showed (the overlay kept),
        False: none (ANTON_EREFUSED; back then does what it does without one). The close comes back
        as ANTON_VIEW_OVERLAY."""
        if not self.lib or not self.lib_loaded or self.overlay is None:
            return False
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.detail_close(slot, timeout_ms=0))
            return True
        except Exception as e:
            if getattr(e, "code", None) == ANTON_EREFUSED:
                return False
            logging.warning(f"Anton {self.jackname}: can't close the detail page => {e}")
            return False

    def page_screens(self, page):
        """The indexes of the zynthian controller screens holding a source page's controllers
        (the page's id), in order; [] without such a page"""
        out = []
        for i, (_title, symbols) in enumerate(self._ctrl_screens):
            if any(getattr(self.params_by_symbol.get(s), "page_id", None) == page for s in symbols):
                out.append(i)
        return out

    def ctrl_page_windows(self, processor, size):
        """The controller paging windows (zynthian_ctrl_paging.engine_windows) while more than a
        screen is paged: a Mini source's pages, each its screens (a 4 x 2 Mini page of 8 is the
        window of 8, as the Grid layout and the DrivenByMoss host pages show it), None: the aligned
        windows (an mk2 source, zynthian's screens)"""
        with self.widget_lock:
            native = list(self.native)
        if not native or not all((np.get("grid") or {}).get("device") == "mini" for np in native):
            return None
        return [w for w in (self.page_screens(np.get("page_id")) for np in native) if w]

    def on_lib_lane_samples(self, samples):
        """The runtime's poller: this slot's timestamped lane samples (anton.LaneSample, read by
        attribute), oldest first, as its lane reader read them (API 14: the bound lanes'). A
        sample with lost (its lane's samples before it were lost in the ring) restarts that
        lane's curve there: no interpolation across the gap; the other lanes go on."""
        if not self.lanes_open:
            return      # between a preset's unload and the next load
        by_lane = {}    # lane_id => [LaneSample]
        for sample in samples:
            batch = by_lane.get(sample.lane_id)
            if batch is None:
                batch = by_lane[sample.lane_id] = []
            batch.append(sample)
        for lane_id, batch in by_lane.items():
            lane = self._lane_of_id(lane_id, batch[0].name)
            if lane is None:
                continue
            values = [sample.value for sample in batch]
            lane.observe(min(values), max(values))
            if lane.source is None:
                if self.lanes_listed:
                    self._register_lane(lane)
                else:
                    self._request_lane_list()
            source = lane.source
            if source is None:
                continue
            run = []
            for sample in batch:
                if sample.lost:
                    if run:
                        source.push_samples(run)
                        run = []
                    source.restart()
                run.append((sample.time_us, lane.normalise(sample.value)))
            source.push_samples(run)

    def lane_read_names(self):
        """The runtime's poller: the names of this slot's lanes to read (their sources bound)"""
        with self.lanes_lock:
            if not self.lanes_open:
                return []
            return [lane.name for lane in self.lanes.values() if lane.source is not None and lane.source.bound]

    def lanes_watched(self):
        """The runtime's poller: a UI shows the sources' values (every lane read for a while)"""
        modulation = self._modulation()
        try:
            return modulation is not None and modulation.sources_watched()
        except AttributeError:
            return False

    def _lane_bound(self, source):
        """A lane source's bound flag changed (the modulation manager's lock held: only flags)"""
        runtime = self.lib
        if runtime is not None:
            runtime.lane_rules_changed()

    def _lane_of_id(self, lane_id, name):
        """The Lane of a sample's lane_id: known from a lane list or an earlier sample, else by
        its name (then the list is read again: a new pipe, or the lane of a reloaded source)"""
        lane = self.lane_ids.get(lane_id)
        if lane is not None:
            return lane
        lane = self._lane_of(1, SLOT, name)
        if lane is None:
            return None
        with self.lanes_lock:
            if self.lanes.get((lane.bank, lane.slot, lane.name)) is not lane:
                return None
            if lane.id is not None and lane.id != lane_id:
                # another lane under the name (its source reloaded): no curve across the two
                self.lane_ids.pop(lane.id, None)
                if lane.source is not None:
                    lane.source.restart()
            lane.id = lane_id
            self.lane_ids[lane_id] = lane
        if self.lanes_listed:
            self._request_lane_list(again=True)
        return lane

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
                before = self.current_page
                self.refresh_params(force=False, take_values=take_values)
                if before is not None and self.current_page != before:
                    # anton_pages says the source is on another page: its PAGE_SWITCHED may be lost
                    # (a ring overflowed) or still to come (then the listeners hear it twice)
                    self.page_switched(self.current_page)
        resync.__name__ = f"resync {self.jackname}"
        self.lib.submit(resync)

    def on_runtime_dead(self):
        """The runtime stopped (ANTON_EDEAD): no lanes, no values; the processor stays (silent)"""
        for timer in self.lane_timers:
            timer.cancel()
        self._unregister_lanes()
        self.lib_loaded = False
        self.release_pads()             # (nothing is sent: the zctrls let go)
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
        zctrl.set_value(param.from_anton(event["value"]), False)

    # ---------------------------------------------------------------------------
    # Processor Management
    # ---------------------------------------------------------------------------

    def add_processor(self, processor):
        self.processor = processor
        super().add_processor(processor)
        # A processor made from a preset's own entry ("AT/<preset>"): that preset, right away
        fpath = (processor.eng_info or {}).get("PRESET")
        if fpath and not processor.preset_info:
            self.load_entry_preset(processor, fpath)

    def load_entry_preset(self, processor, fpath):
        """Select the bank and preset of fpath in the processor (the bank and preset lists stay
        usable for another preset) and load it. False when the file is gone."""
        if not os.path.isfile(fpath):
            logging.error(f"Anton {self.jackname}: no preset file {fpath}")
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
        self.release_pads()
        super().remove_processor(processor)
        if processor is self.processor:
            self.processor = None

    def get_name(self, processor=None):
        return self.name

    def get_subtitle(self, processor=None):
        """The preset (Basic LFO, Euclidean, ...): "Lua Sources" alone doesn't say what it does"""
        return self.preset_name or ""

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
        """One engine list entry per preset of the User and System banks ("AT/<preset>", see
        zynthian_lv2.add_anton_preset_engines): (key, title, category, path), in bank order.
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
                    entries.append((f"AT/{title}", title, cat, fpath))
        return entries

    def cmp_presets(self, preset1, preset2):
        try:
            return preset1[0] == preset2[0]
        except (TypeError, IndexError):
            return False

    def set_preset(self, processor, preset, preload=False):
        """anton_source_load on the worker (python3, onReady): the slot's source, its JACK client
        made with the first one (the same name and jack_out later: kept, connections too)"""
        fpath = preset[0]
        if getattr(processor, "set_state_flag", False) and fpath == self.loaded_preset:
            # A ZS3 recall with the preset already playing: its values follow as zctrl values; a
            # load would restart the sequencer and lose the script's state
            return True
        if not os.path.isfile(fpath):
            logging.error(f"Anton {self.jackname}: no preset file {fpath}")
            return False
        if not self.lib:
            return False
        slot = self.lib_slot
        self._unregister_lanes()
        self.release_pads()
        layout = self.resolve_layout(fpath)
        try:
            self.lib.run(lambda ze: self._load(ze, slot, fpath, layout))
        except Exception as e:
            if layout == "auto" or isinstance(e, anton_runtime.AntonUnavailable):
                logging.error(f"Anton {self.jackname}: can't load {fpath} => {e}")
                self.lib_loaded = False
                return False
            # (a layout the project doesn't have: its own, rather than no source)
            logging.warning(f"Anton {self.jackname}: can't load {fpath} with its {layout} "
                            f"layout => {e}; loading its default layout")
            layout = "auto"
            try:
                self.lib.run(lambda ze: self._load(ze, slot, fpath, "auto"))
            except Exception as e:
                logging.error(f"Anton {self.jackname}: can't load {fpath} => {e}")
                self.lib_loaded = False
                return False
        new_client = not self.lib_loaded
        self.lib_loaded = True
        self.loaded_layout = layout
        self.preset_name = preset[2]
        self.loaded_preset = fpath
        try:
            with open(fpath) as f:
                self._read_preset_devices(f.read())
        except OSError:
            self.preset_devices = []
        self._apply_ports(after_load=True)
        self._after_load(processor, new_client)
        return True

    def _load(self, ze, slot, fpath, layout):
        """anton_source_layout, then anton_source_load (on the worker): the layout is the slot's
        until set again, so it is set before every load (an .epr ignores it)"""
        ze.source_layout(slot, layout)
        return ze.source_load(slot, fpath, None, self.jackname, self._jack_out(), timeout_ms=LOAD_TIMEOUT_MS)

    # ---------------------------------------------------------------------------
    # The layout of an editor project (API 11; docs/anton-engine.md "Mini presets")
    # ---------------------------------------------------------------------------

    def resolve_layout(self, fpath):
        """The layout a load of fpath passes to anton_source_layout: a chosen mk2 / Mini as chosen;
        Auto in chain control's Grid with Anton Pages "Mini preferred" (AUTO_MINI_GRIDS) "mini" when the project has a Mini
        layout, else "auto" (the library's: the mk2 layout when the project has one)"""
        if self.source_layout != "auto":
            return self.source_layout
        if fpath and control_grid_layout() in AUTO_MINI_GRIDS and "mini" in project_layouts(fpath):
            return "mini"
        return "auto"

    def auto_layout(self):
        """The layout Auto gives the loaded preset now ("mk2", "mini"; None without a preset)"""
        have = project_layouts(self.loaded_preset) if self.loaded_preset else []
        if not have:
            return None
        if control_grid_layout() in AUTO_MINI_GRIDS and "mini" in have:
            return "mini"
        return "mk2" if "mk2" in have else have[0]

    def get_layout_options(self):
        """[(layout, title, available)] for a picker: auto, mk2 and mini; available: the loaded
        preset file has that layout (auto always); Auto's title says what it gives ("Auto (Mini)")"""
        have = project_layouts(self.loaded_preset) if self.loaded_preset else []
        auto = self.auto_layout()
        return [("auto", f"Auto ({LAYOUT_TITLES[auto]})" if auto else "Auto", True),
                ("mk2", "mk2 (6x6)", "mk2" in have), ("mini", "Mini (4x2)", "mini" in have)]

    def cb_grid_layout(self, layout=None, **kwargs):
        """Chain control's layout changed (SS_GUI_CONTROL_GRID_LAYOUT, the UI thread): a source on
        Auto whose layout that changes is loaded again with it at once, on a thread of its own (its
        script starts again, as with a choice in the picker); shown or not"""
        if not self.lib or not self.lib_loaded or self.source_layout != "auto" or not self.loaded_preset:
            return
        if self.resolve_layout(self.loaded_preset) == self.loaded_layout:
            return
        Thread(target=self._follow_grid_layout, name=f"anton layout {self.jackname}", daemon=True).start()

    def _follow_grid_layout(self):
        processor = self.processor
        fpath = self.loaded_preset
        if processor is None or not processor.preset_info or not fpath or self.source_layout != "auto":
            return
        layout = self.resolve_layout(fpath)
        if layout == self.loaded_layout:
            return
        logging.info(f"Anton {self.jackname}: chain control's layout is {control_grid_layout() or 'the default'}: "
                     f"{fpath} loaded again with its {layout} layout")
        self.set_preset(processor, processor.preset_info)

    def set_source_layout(self, processor, layout):
        """The layout the loads place (SOURCE_LAYOUTS); the loaded preset is loaded again with it
        (its script starts again). "" when it took, else why not (a layout the preset hasn't is
        refused)."""
        if layout not in SOURCE_LAYOUTS:
            return f"no layout {layout}"
        if layout == self.source_layout:
            return ""
        if layout != "auto" and self.loaded_preset and layout not in project_layouts(self.loaded_preset):
            return f"the preset has no {layout} layout"
        self.source_layout = layout
        processor = processor or self.processor
        if self.loaded_preset and processor is not None and processor.preset_info:
            if not self.set_preset(processor, processor.preset_info):
                return "the preset didn't load"
        return ""

    # ---------------------------------------------------------------------------
    # The port map (API 10; docs/anton-engine.md "Port map")
    # ---------------------------------------------------------------------------

    def _read_port_routes(self, ze):
        """{id: {"to", "label", "jackPort"}} of the slot's outputs from anton_stats"""
        for source in ze.stats().get("sources") or []:
            if source.get("slot") == self.lib_slot:
                return {k: dict(v) for k, v in ((source.get("ports") or {}).get("outputs") or {}).items()}
        return {}

    def _apply_ports(self, after_load=False, fast_connect=True):
        """The model to the library (anton_source_ports, on the worker, waited for): after every
        load and restore (after_load: the library's default routes are read first, for the outputs
        the model leaves out) and after a change. No source (also ENOSOURCE during a reload): the
        map waits for the next load. A refusal keeps the old map in the library and its reason in
        port_error (logged). Then the MIDI connections are asked for: at once (fast_connect), or at
        autoconnect's next cycle (from inside autoconnect, which holds its lock). Returns port_error."""
        if not self.lib or not self.lib_loaded:
            return self.port_error
        slot = self.lib_slot
        outputs = clean_port_model(self.port_outputs)
        merge = self.port_merge
        input_mpe = self.chain_input_mpe()

        def apply(ze):
            if after_load or not self.port_defaults:
                if self.port_applied or outputs or self.port_input_mpe:
                    ze.source_ports(slot, None, timeout_ms=PORT_TIMEOUT_MS)
                self.port_applied = {}
                self.port_input_mpe = None
                self.port_defaults = {k: v.get("to") for k, v in self._read_port_routes(ze).items()}
            ports = build_port_map(outputs, merge, self.port_defaults, self.destination_label, input_mpe)
            if ports is not None or self.port_applied or self.port_input_mpe:
                ze.source_ports(slot, ports, timeout_ms=PORT_TIMEOUT_MS)
            self.port_applied = dict(outputs)
            self.port_input_mpe = input_mpe
            self.port_routes = self._read_port_routes(ze)
        apply.__name__ = f"ports {self.jackname}"
        try:
            self.lib.run(apply)
            self.port_error = ""
        except Exception as e:
            code = getattr(e, "code", None)
            if code == ANTON_ENOSOURCE:
                logging.debug(f"Anton {self.jackname}: no source for the port map yet, after the load")
                return self.port_error
            self.port_error = getattr(e, "message", None) or str(e)
            logging.warning(f"Anton {self.jackname}: the port map is refused => {self.port_error}")
            try:
                self.port_routes = self.lib.run(self._read_port_routes)
            except Exception:
                pass
        self._request_midi_connect(fast_connect)
        return self.port_error

    def _request_midi_connect(self, fast=True):
        try:
            from zynautoconnect import request_midi_connect
            request_midi_connect(fast)
        except Exception as e:
            logging.debug(f"Can't request the MIDI connections => {e}")

    def set_port_target(self, port_id, target):
        """An output's target in the model (None: the library's default), applied at once.
        Returns the refusal's reason, "" when the map is in effect."""
        if port_id not in PORT_IDS:
            raise ValueError(f"no output {port_id}")
        if target is None:
            self.port_outputs.pop(port_id, None)
        elif target_kind(target)[0] is None:
            raise ValueError(f"no target {target}")
        else:
            self.port_outputs[port_id] = target
        return self._apply_ports()

    def chain_input_mpe(self):
        """The MPE zones of the chain input (MPE_INPUT_ZONES' value) when the source's chain takes MPE
        controller input (zynthian_chain.takes_mpe_input: its member channels reach the chain's MIDI
        tools untouched), else None"""
        chain = getattr(self.processor, "chain", None)
        try:
            if chain is None or not chain.takes_mpe_input():
                return None
            return MPE_INPUT_ZONES.get(getattr(chain, "mpe_input_zone", "lower"), "lower")
        except Exception:
            return None

    def chain_mpe_changed(self):
        """The chain's MPE input changed (zynthian_chain.apply_mpe_routes): the input's zones to the
        library when they differ from the applied ones. Called by autoconnect with its lock held
        (midi_autoconnect → apply_mpe_chain_routes; the lock isn't reentrant): the connections
        are only asked for at its next cycle, a fast request here would wait for that lock forever."""
        if self.lib and self.lib_loaded and self.chain_input_mpe() != self.port_input_mpe:
            self._apply_ports(fast_connect=False)

    def set_port_merge(self, merge):
        self.port_merge = bool(merge)
        return self._apply_ports()

    def reset_ports(self):
        """Back to the library's default"""
        self.port_outputs = {}
        self.port_merge = False
        return self._apply_ports()

    def get_port_state(self):
        """The model as saved with the processor (None when it is the default)"""
        outputs = clean_port_model(self.port_outputs)
        if not outputs and not self.port_merge:
            return None
        return {"outputs": outputs, "merge": self.port_merge}

    def set_port_state(self, state):
        """A saved model (None: the default); applied with the next load or restore"""
        state = state if isinstance(state, dict) else {}
        self.port_outputs = clean_port_model(state.get("outputs"))
        self.port_merge = bool(state.get("merge"))

    def port_routes_wanted(self):
        """{id: "chain"|"port"|None}: what the model asks for, the library's default for the rest"""
        routes = {}
        for pid in PORT_IDS:
            kind, _ = target_kind(self.port_outputs.get(pid))
            if kind is None:
                routes[pid] = self.port_defaults.get(pid, "port")
            else:
                routes[pid] = {"chain": "chain", "off": None}.get(kind, "port")
        return routes

    def port_merge_matters(self):
        """Whether "merge" changes anything: two interfaces of one port number to the chain (or
        merge on already)"""
        return self.port_merge or bool(port_map_doubles(self.port_routes_wanted()))

    def get_port_outputs(self):
        """The outputs for a picker: [{id, name (the unit's), devices (the preset's device names on
        its port number), target (the model's, None: default), to and label (in effect)}]"""
        rows = []
        for pid in PORT_IDS:
            routes = self.port_routes.get(pid) or {}
            number = PORT_NUMBER.get(pid)
            devices = [d["name"] for d in self.preset_devices if number and d.get("port") == number and d.get("name")]
            rows.append({"id": pid, "name": PORT_NAMES[pid], "devices": devices,
                         "target": self.port_outputs.get(pid), "to": routes.get("to", self.port_defaults.get(pid)),
                         "label": routes.get("label") or "", "jack_port": f"{self.jackname}:{PORT_JACK[pid]}"})
        return rows

    def destination_label(self, target):
        """The short label (<= 10 characters) of a destination target"""
        for t, title, label in port_destinations(self.state_manager, None):
            if t == target:
                return label
        kind, arg = target_kind(target)
        if kind == "dev":
            return port_label(str(arg).split("/")[-1].split(":")[-1])
        if kind == "to-chain":
            return port_label(f"Chain {arg}")
        return ""

    def refresh_port_routes(self):
        """The routes in effect again from anton_stats (a default follows the preset's devices)"""
        if self.lib and self.lib_loaded:
            try:
                self.port_routes = self.lib.now(self._read_port_routes)
            except Exception as e:
                logging.debug(f"Anton {self.jackname}: can't read the port routes => {e}")
                return
            if not self.port_applied:
                self.port_defaults = {k: v.get("to") for k, v in self.port_routes.items()}

    def get_midi_port_routes(self):
        """For zynautoconnect: [(source JACK port, kind "dev"|"to-chain", uid | chain id)] of the
        outputs in effect that go to a destination"""
        if not self.lib or not self.lib_loaded:
            return []
        routes = []
        for pid, target in self.port_applied.items():
            kind, arg = target_kind(target)
            if kind in ("dev", "to-chain"):
                routes.append((f"{self.jackname}:{PORT_JACK[pid]}", kind, arg))
        return routes

    # ---------------------------------------------------------------------------
    # The note rings (API 22, docs/anton-engine.md "Note ids"; anton-ctrl docs/note-ids-plan.md N1)
    # ---------------------------------------------------------------------------

    def _apply_note_rings(self):
        """The slot's note ring (and the input ring asked for) to Anton, on the worker (anton_source_note_rings
        returns once no cycle uses the rings it had: up to a second). Once Anton has the ring, zynautoconnect is
        asked to give it to its readers (the router's chain return, an expander)"""
        runtime, slot = self.lib, self.lib_slot
        if not runtime or runtime.dead or not hasattr(runtime.ze, "source_note_rings"):
            return
        out = ctypes.addressof(runtime.note_ring(slot))
        want = (out, self.note_in_ring)

        def attach(ze):
            if self.lib is not runtime or self.note_rings_set == want:
                return
            ze.source_note_rings(slot, want[0], want[1])
            first = self.note_rings_set is None
            self.note_rings_set = want
            if first:
                logging.info(f"Anton {self.jackname}: note ring of slot {slot} attached")
                try:
                    from zynautoconnect import request_midi_connect
                    request_midi_connect()
                except Exception as e:
                    logging.debug(f"Can't request the MIDI connections => {e}")
        attach.__name__ = "source_note_rings"
        runtime.submit(attach)

    def output_ring(self):
        """The address of the ring Anton writes the source's notes into (their ids and parents: zmip_set_chain_ring,
        zynmod_expander_set_ring), None until Anton has it"""
        runtime = self.lib
        if not runtime or runtime.dead or self.note_rings_set is None:
            return None
        return self.note_rings_set[0]

    def chain_return_ring(self):
        """The ring for the router's chain return of the source's chain: it replaces that input's JACK port, which
        also takes the outputs the port map sends to other chains (their own ports, not in the ring): None then"""
        if any(kind == "to-chain" for _, kind, _ in self.get_midi_port_routes()):
            return None
        return self.output_ring()

    def set_input_ring(self, ring):
        """The ring the source's input is to read (N2: Anton keeps it, doesn't read it yet): the chain's zmop output
        ring when the source is the chain's first MIDI tool, None else (zynautoconnect.update_tool_rings)"""
        ring = ring or None
        if ring == self.note_in_ring:
            return
        self.note_in_ring = ring
        self._apply_note_rings()

    def _read_preset_devices(self, preset_json):
        """The preset's devices [{port, name}] (eproj or epr JSON), for the picker's labels"""
        try:
            data = json.loads(preset_json) if isinstance(preset_json, str) else preset_json
            self.preset_devices = [{"port": d.get("port"), "name": str(d.get("name") or "").strip()}
                                   for d in data.get("devices") or [] if isinstance(d, dict)]
        except Exception:
            self.preset_devices = []

    def _after_load(self, processor, new_client):
        """A source came in (load, state set): its controllers and lanes. No transport catch-up:
        the runtime gives a source that comes up while rolling Song Position and Continue."""
        self.refresh_params(processor)
        with self.lanes_lock:
            self.lanes_open = True
        self._request_lane_list()
        self._schedule_lane_refresh()
        if new_client:
            try:
                from zynautoconnect import request_midi_connect
                request_midi_connect(True)
            except Exception as e:
                logging.debug(f"Can't request the MIDI connections => {e}")

    def read_pages(self):
        """The page views of the source's shown pages (and its current one) and of its detail
        pages, in page order: anton_pages, then anton_page_view of each (no paging: any page can be
        read). The detail pages' ids (anton_pages' "detail", API 15) go to read_detail_ids."""
        slot = self.lib_slot
        info = self.lib.now(lambda ze: ze.pages(slot, timeout_ms=VIEW_TIMEOUT_MS))
        current = info.get("current")
        self.device = info.get("device") if info.get("device") in ("mk2", "mini") else "mk2"
        self.current_page = current
        self.read_detail_ids = {p.get("id") for p in info.get("pages", []) if p.get("detail")}
        views = []
        for page in info.get("pages", []):
            pid = page.get("id")
            if not isinstance(pid, int) or pid < 1 or (page.get("hidden") and pid != current
                                                        and not page.get("detail")):
                continue
            try:
                view = self.lib.now(lambda ze: ze.page_view(slot, pid, timeout_ms=VIEW_TIMEOUT_MS))
                views.append(view)
            except anton_runtime.AntonUnavailable:
                raise
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: can't read page {pid} => {e}")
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
            logging.warning(f"Anton {self.jackname}: can't read the page views => {e}")
            return
        detail_ids = set(getattr(self, "read_detail_ids", ())) if pages else set()
        nav = [v for v in pages if (v.get("page") or {}).get("id") not in detail_ids]
        params, screens = params_from_pages(pages, detail_ids)
        widgets_all = widgets_from_pages(pages, params)
        widgets = [w for w in widgets_all if w["page_id"] not in detail_ids]
        native = native_pages(nav, params, widgets_all)
        detail_native = {(v.get("page") or {}).get("id"): native_pages([v], params, widgets_all)[0]
                         for v in pages if (v.get("page") or {}).get("id") in detail_ids}
        overlay = next((v.get("overlay") for v in pages if "overlay" in v), None)
        overlay = overlay if isinstance(overlay, dict) and overlay.get("page") in detail_ids else None
        # (the colours aren't part of it: they change in place, no new zctrls; a held pad stays held)
        sig = (self.params_signature(params, screens), repr(widgets_all), repr([native_shape(n) for n in native]),
               repr(sorted((k, repr(native_shape(n))) for k, n in detail_native.items())))
        if not force and sig == self.params_sig:
            self._take_texts(params)
            if take_values and processor:
                self._take_values(params)
            colors = self._take_colors(native, detail_native)
            if self._take_overlay(overlay, detail_ids):
                self._notify_view("detail")
            elif colors:
                self._notify_view("colors")
            return
        # Pads held on the controllers that go: let go first (the new ones start released)
        self.release_pads()
        self.discrete_seen = {}
        self.params_sig = sig
        self.params, self._ctrl_screens = params, screens
        with self.widget_lock:
            self.widgets = widgets
            self.widgets_all = widgets_all
            self.native = native
            self.detail_ids = detail_ids
            self.detail_native = detail_native
            self.widgets_by_control = {w["control"]: w for w in widgets_all}
            for control in list(self.widget_frames):
                if control not in self.widgets_by_control:
                    del self.widget_frames[control]
            self.watched &= set(self.widgets_by_control)
        self.params_by_id = {(p.cid, p.vid): p for p in self.params}
        self.params_by_symbol = {p.symbol: p for p in self.params}
        self._ctrls = [[p.symbol, dict(p.options, value_text_fn=self.value_text)] for p in self.params]
        if processor:
            processor.refresh_controllers()
            try:
                processor.init_ctrl_screens(force_refresh=True)
            except Exception as e:
                logging.debug(f"Can't signal new controller screens => {e}")
        if self._take_overlay(overlay, detail_ids):
            self._notify_view("detail")
        logging.info(f"Anton {self.jackname}: {len(self.params)} controllers, {len(widgets_all)} widgets on "
                     f"{len(pages)} pages ({len(detail_ids)} detail)")

    def _take_texts(self, params):
        """The page views' texts of the numbers' current values (a resync: the formatting may have
        changed, e.g. a rate's unit after a sync switch): each number's texts start again from
        its current one"""
        for p in params:
            old = self.params_by_id.get((p.cid, p.vid))
            if old is None or old.kind != "number":
                continue
            current = dict(p.texts)
            if current != old.texts:
                old.texts = current
                self._text_changed(old)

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
        """anton_set_value, queued (timeout 0: any thread, the UI's too)"""
        param = self.params_by_symbol.get(zctrl.symbol)
        if param is None or not self.lib or not self.lib_loaded:
            return
        value = zctrl.get_send_value()
        self.sent[(param.cid, param.vid)] = monotonic()
        slot = self.lib_slot
        if param.kind == "trigger":
            values = (param.vmax, param.vmin)
        else:
            values = (param.to_anton(value),)
            if not zctrl.is_modulated():    # modulated: the base is shown, not the value sent
                param.text_sent(values[0])
        try:
            for v in values:
                self.lib.now(lambda ze: ze.set_value(slot, param.cid, v, param.vid, timeout_ms=0))
        except Exception as e:
            logging.warning(f"Anton {self.jackname}: can't set {param.symbol} => {e}")

    def send_controller_press(self, zctrl, on):
        """A momentary pad pressed (on: its maximum) or let go (its minimum), anton_set_value queued,
        so its gate lasts as long as the press (send_controller_value fires a trigger: both at
        once). A release of a pad that isn't held (a preset change let it go) sends nothing."""
        param = self.params_by_symbol.get(zctrl.symbol)
        if param is None or param.kind != "trigger":
            raise ValueError(f"{zctrl.symbol} is no momentary pad")
        key = (param.cid, param.vid)
        with self.held_lock:
            if on:
                if key in self.held:
                    return
                self.held.add(key)
            else:
                if key not in self.held:
                    return
                self.held.discard(key)
        self._send_pad(param, on)

    def _send_pad(self, param, on):
        if not self.lib or not self.lib_loaded:
            return
        self.sent[(param.cid, param.vid)] = monotonic()
        slot, value = self.lib_slot, param.vmax if on else param.vmin
        try:
            self.lib.now(lambda ze: ze.set_value(slot, param.cid, value, param.vid, timeout_ms=0))
        except Exception as e:
            logging.warning(f"Anton {self.jackname}: can't {'press' if on else 'release'} {param.symbol} => {e}")

    def release_pads(self):
        """Let go of every held pad (a preset change, the processor removed): the source gets the
        release, the zctrls aren't pressed any more (their touch's release then sends nothing)"""
        with self.held_lock:
            held, self.held = self.held, set()
        for key in held:
            param = self.params_by_id.get(key)
            if param is None:
                continue
            self._send_pad(param, False)
            processor = self.processor
            zctrl = processor.controllers_dict.get(param.symbol) if processor is not None else None
            if zctrl is not None and zctrl.pressed:
                zctrl.pressed = False
                zctrl.value_text_changed()

    def switch_control(self, control, pot, down):
        """A knob push (down) or its release on control's knob pot (1-12, one of the control's
        inputs; a Mini preset's context buttons 9-12) to the control's setSwitchCallback, on any
        page of the source (anton_switch_control, queued; API 12): the source's current page
        doesn't matter and doesn't change. True: sent. A queued call learns nothing of the
        firmware's refusals (the pot not on the control, no switch callback): the Grid offers
        pushes only on controls whose page view says hasSwitchCallback, on their input pots; an
        error raised at once (EINVAL, EREFUSED) is logged, not raised."""
        if not self.lib or not self.lib_loaded or not isinstance(control, int) or not isinstance(pot, int) \
                or not 1 <= pot <= 12:
            return False
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.switch_control(slot, control, pot, bool(down), timeout_ms=0))
            return True
        except Exception as e:
            code = getattr(e, "code", None)
            if code in (ANTON_EINVAL, ANTON_EREFUSED):
                logging.debug(f"Anton {self.jackname}: push on knob {pot} of control {control} refused => {e}")
            else:
                logging.warning(f"Anton {self.jackname}: can't push knob {pot} of control {control} => {e}")
            return False

    def zctrl_supports_modulation(self, zctrl):
        param = self.params_by_symbol.get(zctrl.symbol)
        return param is not None and param.kind != "trigger"

    # ---------------------------------------------------------------------------
    # Lua widgets (L3/L4 part 2: zynthian's Grid layout shows them as cells)
    # ---------------------------------------------------------------------------

    def get_anton_pages(self):
        """The pages as the Electra shows them (native_pages), for zyngui.zynthian_grid_model"""
        with self.widget_lock:
            return list(self.native)

    def get_anton_widgets(self):
        """The preset's widgets (widgets_from_pages), for zyngui.zynthian_grid_model"""
        with self.widget_lock:
            return list(self.widgets)

    def widget_watch(self, control, on=True):
        """The widget in (a cell shows it) or out of the runtime's visible set: recorded at once,
        then whenever it is dirty (anton_widget_watch, queued: any thread). control 0 with on False:
        every widget of the slot. True when queued."""
        if not self.lib or not self.lib_loaded:
            return False
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.widget_watch(slot, control, on, timeout_ms=0))
        except Exception as e:
            logging.warning(f"Anton {self.jackname}: can't {'watch' if on else 'unwatch'} widget {control} => {e}")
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
        """A widget's new frame (the poller's anton_widget_frame): kept, then the listeners hear of it"""
        with self.widget_lock:
            old = self.widget_frames.get(control)
            if old is not None and old[1] == generation and old[0] == data:
                return
            self.widget_frames[control] = (data, generation)
        for listener in list(frame_listeners):
            try:
                listener(self, control)
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: widget frame listener => {e}")

    def widget_frame(self, control):
        """(display list bytes, generation) of the widget's latest frame; (b"", 0) before one"""
        with self.widget_lock:
            return self.widget_frames.get(control, (b"", 0))

    def widget_touch(self, control, event, x, y, touch_id=0):
        """A touch (ANTON_TOUCH_*) at x, y of the widget's logical coordinates to its touch callback
        (anton_touch_control, queued). False: no widget, or its script has no touch callback"""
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
            logging.debug(f"Anton {self.jackname}: touch on widget {control} => {e}")
            return False

    def widget_pot(self, control, pot, event, delta=0, fine=False, steps=None):
        """Knob pot (1-12, one of the widget's inputs) turned by delta encoder detents (event
        ANTON_POT_CHANGE) or touched (ANTON_POT_TOUCH_DOWN / _UP, which ends the library's banked
        remainder). A widget whose script has knob callbacks (hasPotCallback) gets them queued
        (anton_pot_control): a turn as ANTON_POT_TURN (fine: ANTON_POT_TURN_FINE), POT_STEPS_PER_DETENT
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
        if event == ANTON_POT_CHANGE:
            steps = int(steps) if steps is not None else int(delta) * POT_STEPS_PER_DETENT
            if not steps:
                return True
            event = ANTON_POT_TURN_FINE if fine else ANTON_POT_TURN
        else:
            steps = 0
        slot = self.lib_slot
        try:
            self.lib.now(lambda ze: ze.pot_control(slot, control, pot, event, steps, timeout_ms=0))
        except Exception as e:
            logging.debug(f"Anton {self.jackname}: knob {pot} on widget {control} => {e}")
        return True

    def _pot_fallback(self, control, pot, event, delta):
        """A widget without knob callbacks: a turn of delta detents steps the input's value (its zctrl)"""
        if event != ANTON_POT_CHANGE or not delta or self.processor is None:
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
        from zyngine.zynthian_modulation import SampledSource
        name = f"{self.preset_name}: {lane.name}" if self.preset_name else lane.name
        with self.lanes_lock:
            # (once, and only a lane of the preset loaded: not one _unregister_lanes took away
            # while a sample or a list was on its way)
            if lane.source is not None or self.lanes.get((lane.bank, lane.slot, lane.name)) is not lane:
                return
            lane.source = SampledSource(self._source_id(lane), name=name,
                                        bipolar=lane.range == "-1..1", owner=self.processor)
            lane.source.lane = lane.key
            # named "<preset>: <lane>" by the manager, numbered where two processors play one preset
            lane.source.short_name = lane.name
            lane.source.on_bound = self._lane_bound
            modulation.register_source(lane.source)
        logging.info(f"Anton {self.jackname}: lane {lane.key} ({lane.range}) => source {lane.source.id}")

    def _unregister_lanes(self):
        """The preset's lanes go (preset change, removal): their sources are unregistered, their
        bindings stay (dormant, back with the same lane)"""
        modulation = self._modulation()
        with self.lanes_lock:
            lanes, self.lanes = self.lanes, {}
            self.lane_ids = {}
            # closed until the next load is in (_after_load): the old preset's last samples, and
            # lane lists read for it, don't bring its lanes back
            self.lanes_open = False
            self.lanes_listed = False
            self.lane_list_timer = None
            self.lane_gen += 1
        for lane in lanes.values():
            if lane.source is not None and modulation is not None:
                modulation.unregister_source(lane.source.id)
            lane.source = None

    def refresh_lanes(self):
        """anton_lanes of the slot: every pipe of the preset (also before its first sample), the
        range its modulation declares ("declared", API 10) and the range seen so far. The key is bank 1, slot 1 whatever the runtime slot (one source
        per engine): the lane ids stay M4's."""
        if not self.lib or not self.lib_loaded:
            return None
        slot = self.lib_slot
        gen = self.lane_gen
        listed = set()
        for info in self.lib.now(lambda ze: ze.lanes(slot, timeout_ms=VIEW_TIMEOUT_MS)):
            if info.get("slot") != slot or not info.get("name"):
                continue
            key = (1, SLOT, info["name"])
            with self.lanes_lock:
                if not self.lanes_open or gen != self.lane_gen:
                    return None     # read across a preset change: the new load lists its own
                lane = self.lanes.get(key)
                if lane is None:
                    lane = self.lanes[key] = Lane(*key)
                lane_id = info.get("id")
                if lane_id is not None and lane_id != lane.id:
                    if lane.id is not None:
                        self.lane_ids.pop(lane.id, None)
                        if lane.source is not None:
                            lane.source.restart()
                    lane.id = lane_id
                    self.lane_ids[lane_id] = lane
            listed.add(key)
            if info.get("min") is not None:
                lane.observe(info["min"], info.get("max"))
            lane.declare(info.get("declared"))
            self._register_lane(lane)
        return listed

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
            gen = self.lane_gen
            listed = None
            try:
                listed = self.refresh_lanes()
            except Exception as e:
                logging.warning(f"Anton {self.jackname}: can't read the lanes => {e}")
            self._lanes_listed(gen, listed)

    def _lanes_listed(self, gen, listed=None):
        """After a lane list for load gen (listed: its keys; None: not read). The list names
        every pipe of the preset: a lane only seen in samples and not listed is a sample of the
        previous preset, read after the load (the library's table still had it), and goes. Without
        a list, lanes from samples are registered with their observed range."""
        with self.lanes_lock:
            if gen != self.lane_gen or not self.lanes_open:
                return
            self.lanes_listed = True
            self.lane_list_timer = None
            if listed is not None:
                for key in [k for k, lane in self.lanes.items() if lane.source is None and k not in listed]:
                    del self.lanes[key]
            pending = [lane for lane in self.lanes.values() if lane.source is None]
        for lane in pending:
            self._register_lane(lane)

    def _request_lane_list(self, again=False):
        """A lane's first sample before the lane list: the list read now (off the poller), so its
        source is registered with the declared range, not with the first sample's; also right
        after a load"""
        with self.lanes_lock:
            if not self.lanes_open or self.lane_list_timer is not None:
                return
            if again:
                # a pipe the list didn't name (made later by the script, or a stale sample): at
                # most a list a second
                if monotonic() - self.lane_relist_time < 1.0:
                    return
                self.lane_relist_time = monotonic()
            elif self.lanes_listed:
                return
            self.lane_list_timer = timer = Timer(0, self._lane_refresh_task)
        timer.daemon = True
        timer.start()

    def _lane_of(self, bank, slot, name):
        """The Lane a sample of the pipe name goes to (made before the lane list), None: not
        taken (closed, or not in the preset's list: then the list is read again)"""
        if not self.lanes_open:
            return None     # between a preset's unload and the next load: the old preset's samples
        key = (bank, slot, name)
        lane = self.lanes.get(key)
        if lane is None:
            with self.lanes_lock:
                if not self.lanes_open:
                    return None
                lane = self.lanes.get(key)
                listed = self.lanes_listed
                if lane is None and not listed:
                    lane = self.lanes[key] = Lane(bank, slot, name)
            if lane is None:
                # not in the preset's list: a new pipe is taken by the next list, not by a sample
                self._request_lane_list(again=True)
                return None
        return lane

    def on_lane(self, bank, slot, name, value):
        """An untimed sample (a sample now)"""
        lane = self._lane_of(bank, slot, name)
        if lane is None:
            return
        lane.observe(value)
        if lane.source is None:
            if self.lanes_listed:
                self._register_lane(lane)
            else:
                self._request_lane_list()
        if lane.source is not None:
            lane.source.push(lane.normalise(value))

    def get_lanes(self):
        """[{key, name, range, min, max, source}] of the loaded preset (for a UI)"""
        with self.lanes_lock:
            lanes = list(self.lanes.values())
        return [{"key": lane.key, "name": lane.name, "range": lane.range, "min": lane.min,
                 "max": lane.max, "source": lane.source.id if lane.source else None} for lane in lanes]

    # ---------------------------------------------------------------------------
    # State: the source's state in snapshots (docs/anton-engine.md "State")
    # ---------------------------------------------------------------------------

    def get_plugin_state(self, processor):
        """anton_state_get of the slot (on the worker): the preset, its Lua, data and values (format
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
            logging.error(f"Anton {self.jackname}: state get failed => {e}")
            return None
        if state.get("format") != "electra-state":
            return None
        state = portable_state(state)
        ports = self.get_port_state()
        if ports is not None:
            # The port map is the host's, not the preset's (not in the electra-state the library
            # reads): beside it, under a key of zynthian's own
            state = dict(state, zynthian_port_map=ports)
        if self.source_layout != "auto":
            # The layout the loads place: the host's too (the state's preset is the converted one)
            state = dict(state, zynthian_layout=self.source_layout)
        return state

    def set_plugin_state(self, processor, state):
        """anton_state_set into the slot (on the worker); True when restored. A slot without a source
        gets the state's preset loaded first: anton_state_set keeps the slot's JACK client but makes
        none."""
        if not isinstance(state, dict) or state.get("format") != "electra-state" or not self.lib:
            return False
        # The snapshot's port map (none: the library's default), applied after the restore
        state = dict(state)
        self.set_port_state(state.pop("zynthian_port_map", None))
        layout = state.pop("zynthian_layout", "auto")
        self.source_layout = layout if layout in SOURCE_LAYOUTS else "auto"
        fpath = os.path.join(self.instance_dir, "state.json")
        slot = self.lib_slot
        state = portable_state(state)
        try:
            with open(fpath, "w") as f:
                json.dump(state, f)
        except OSError as e:
            logging.error(f"Anton {self.jackname}: can't write its state => {e}")
            return False
        self._unregister_lanes()
        self.release_pads()
        new_client = not self.lib_loaded
        try:
            if new_client:
                epr = self._stage_state_preset(state)
                self.lib.run(lambda ze: self._load(ze, slot, epr, self.source_layout))
                self.lib_loaded = True
            self.lib.run(lambda ze: ze.state_set(slot, fpath, timeout_ms=LOAD_TIMEOUT_MS))
        except Exception as e:
            logging.error(f"Anton {self.jackname}: state set failed => {e}")
            return False
        self.lib_loaded = True
        presets = state.get("presets") or [{}]
        self.preset_name = presets[0].get("name") or self.preset_name
        self._read_preset_devices(presets[0].get("epr") or {})
        if processor.preset_info:
            self.loaded_preset = processor.preset_info[0]
        # The state carries its converted preset (in the layout it was saved with): it counts as
        # Auto's current layout, a change of chain control's layout reloads from the file
        self.loaded_layout = self.resolve_layout(self.loaded_preset) if self.loaded_preset else None
        self._apply_ports(after_load=True)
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
    # ("AT/3") but looks them up by engine code ("AT"), and they are per engine, not per processor


# ******************************************************************************
