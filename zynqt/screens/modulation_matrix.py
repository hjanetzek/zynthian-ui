"""The modulation matrix: the screen "Modulation" (docs/modulation.md "The modulation matrix";
design §2.2), the main editor of the modulation bindings. Its model is
zyngui.zynthian_mod_graph (UI independent); this is the Qt face, ModulationMatrixScreen.qml.

- **Rows** by target (chains, processors, the bound controllers and CV inputs, a binding per row:
  its source) or, toggled, by source (chains, processors, the sources, a binding per row: its
  target; unbound sources too). A chain filter: all, or one chain (an instrument chain's "Modulated
  by...": the bindings with an end in it), or one source processor -> target processor pair (the
  chain manager's modulation layer: a tap on an edge; the chain filter's choices clear it).
- **Each binding:** the other end, a depth bar with the live value (the source's value x depth),
  the depth, the mode (mod / set), the curve and a latency badge (exact, +P, tick); refused,
  dormant and held ones are greyed out with their reason.
- **Touch:** a tap on a binding opens the controller's detail view (ModulationDetail in chain
  control; closing it returns here), a long press removes it (confirmed); "+" on a target (or its
  processor, its chain) picks a source (list_sources with the target), on a source a target
  (target_choices with the source); on a modulation chain's header (by source) adds a modulator.
- **Encoders and keys** (V5 keypad, kits): the select knob / up, down the row; knob 2 the selected
  binding's depth (0.01 per detent), left / right too (0.05); SELECT as a tap, bold SELECT as a
  long press; knob 1 toggles the grouping, knob 0 steps the chain filter; OPT: grouping and filter.

The structure is rebuilt only when the manager's generation moved (its change signal); the live
values (depths, source values) are polled at 20 Hz while shown, kept apart from the rows so QML
keeps its delegates.
"""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot

from zyngui import zynthian_gui_config
from zyngui import zynthian_mod_graph as mg
from zyngui import zynthian_modulation_ui as mui
from zynqt.hw_input import STEP_FIXED, list_step

DEPTH_STEP = 0.01
DEPTH_ARROW_STEP = 0.05
POLL_MS = 50

MODE_TEXT = {"modulate": "mod", "set": "set"}
CURVE_TEXT = {"linear": "lin", "exp": "exp", "log": "log"}


def _display(value):
    if value is None:
        return 0.0
    try:
        return max(-1.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return 0.0


class ModulationMatrix(QObject):
    name = "modulation"

    rowsChanged = Signal()      # the structure: rows, grouping, filter
    valuesChanged = Signal()    # live values: depths, source values
    selectionChanged = Signal()

    def __init__(self, ui, parent=None):
        super().__init__(parent)
        self.ui = ui
        self.chain_manager = ui.chain_manager
        self.manager = getattr(ui.state_manager, "modulation", None)
        self.tracker = mui.SourceTracker(self.manager)
        self.by = mg.BY_TARGET
        self.chain_id = None        # the filter: None all
        self.pair = None            # or (source key, target processor id): zynthian_mod_graph.source_key
        self.graph = mg.ModGraph()
        self._rows = []
        self._values = ([], [])     # depths, values (per row; 0 for others)
        self._selected = 0
        self._generation = None
        self._shown = False
        self._timer = QTimer(self, interval=POLL_MS)
        self._timer.timeout.connect(self.poll)
        bridge = getattr(ui, "bridge", None)
        if bridge is not None:
            bridge.chainsChanged.connect(self._chains_changed)
            bridge.snapshotLoaded.connect(self._chains_changed)

    # Screen (ZynUI)

    def build(self):
        self._shown = True
        self._rebuild()
        self._timer.start()

    def hide(self):
        self._shown = False
        self._timer.stop()

    def back(self):
        return False

    def open(self, chain_id=None, by=None, pair=None):
        """Show the matrix, filtered to chain_id (None: all), or to pair (source key, target
        processor id)"""
        self.chain_id = chain_id
        self.pair = tuple(pair) if pair else None
        if by in (mg.BY_TARGET, mg.BY_SOURCE):
            self.by = by
        self._selected = 0
        self.ui.show_screen(self.name)

    def _chains_changed(self):
        if self._shown:
            if self.chain_id is not None and self.chain_id not in getattr(self.chain_manager, "chains", {}):
                self.chain_id = None
            self._rebuild()

    # The model

    def _rebuild(self):
        self.graph = mg.build_mod_graph(self.manager, self.chain_manager)
        self._generation = self.graph.generation
        if self.pair and not any((mg.source_key(e.source), e.target.proc_id) == self.pair for e in self.graph.edges):
            self.pair = None    # (its bindings are gone)
        self._rows = mg.matrix_rows(self.graph, self.by, None if self.pair else self.chain_id, pair=self.pair)
        self._selected = max(0, min(self._selected, len(self._rows) - 1))
        self.tracker.sample()
        self.rowsChanged.emit()
        self.selectionChanged.emit()
        self._update_values(force=True)
        self.ui.setup_zynpots(self)

    def poll(self):
        """At 20 Hz while shown: the structure again when the manager changed, the live values"""
        if self.manager is None:
            return
        if getattr(self.manager, "generation", None) != self._generation:
            self._rebuild()
            return
        self.tracker.sample()
        self._update_values()

    def _update_values(self, force=False):
        depths, values = [], []
        for r in self._rows:
            e = self._edge(r)
            if e is None:
                depths.append(0.0)
                values.append(0.0)
                continue
            depths.append(e.binding.depth)
            v = self.tracker.latest(e.source.id) if e.state == mg.STATE_ACTIVE else None
            values.append(_display(v))
        vals = (depths, values)
        if force or vals != self._values:
            self._values = vals
            self.valuesChanged.emit()

    def _edge(self, row):
        i = row.get("edge", -1) if row else -1
        return self.graph.edges[i] if 0 <= i < len(self.graph.edges) else None

    def _row(self, i):
        return self._rows[i] if 0 <= i < len(self._rows) else None

    # For QML

    @Property(str, notify=rowsChanged)
    def grouping(self):
        return self.by

    @Property(str, notify=rowsChanged)
    def chainName(self):
        if self.pair:
            return mg.pair_title(self.graph, self.pair)
        if self.chain_id is None:
            return "All chains"
        return self.graph.chains.get(self.chain_id, ("Chain", False))[0]

    @Property(int, notify=rowsChanged)
    def chainFilter(self):
        """The filtered chain (a pair: its target's chain), -1 all"""
        return -1 if self.chain_id is None else int(self.chain_id)

    @Property(bool, notify=rowsChanged)
    def pairFilter(self):
        """Filtered to a source -> target processor pair (chainName names it)"""
        return bool(self.pair)

    @Property("QVariantList", notify=rowsChanged)
    def rows(self):
        """kind (chain, processor, binding, item), title, level, plus (a "+" there), and for a
        binding: other (the other end), mode, curve, latency, state, reason, bipolar, active, off (its
        target drives nothing: a per-voice target whose destination in the synth is "Off", greyed)"""
        out = []
        for r in self._rows:
            row = {"kind": r["kind"], "title": r["title"], "level": r["level"], "plus": self._has_plus(r),
                   "modulation": bool(r.get("modulation")), "other": "", "mode": "", "curve": "", "latency": "",
                   "state": "", "reason": "", "bipolar": True, "active": True, "off": False}
            e = self._edge(r)
            if e is not None:
                other = e.target if self.by == mg.BY_SOURCE else e.source
                if self.by == mg.BY_SOURCE:
                    label = f"{other.proc_name}: {other.label}" if other.proc_name else other.label
                else:
                    label = other.label
                # (a per-voice source: "per voice" or its reduction for a mono target)
                badge = mg.voice_badge(e)
                if badge:
                    label = f"{label} \u00b7 {badge}"
                row.update(other=label, mode=MODE_TEXT.get(e.mode, e.mode), curve=CURVE_TEXT.get(e.curve, e.curve),
                           latency=mg.latency_badge(e), state=e.state, reason=e.reason,
                           bipolar=bool(e.source.bipolar), active=e.state == mg.STATE_ACTIVE,
                           off=bool(e.target.off))
            out.append(row)
        return out

    @Property("QVariantList", notify=valuesChanged)
    def depths(self):
        return self._values[0]

    @Property("QVariantList", notify=valuesChanged)
    def values(self):
        return self._values[1]

    @Property(int, notify=selectionChanged)
    def selected(self):
        return self._selected if self._rows else -1

    @Property(bool, notify=rowsChanged)
    def empty(self):
        return not self._rows

    @Property(str, notify=rowsChanged)
    def emptyText(self):
        if self.chain_id is not None:
            return f"No modulation in {self.chainName}. Tap + on a chain or use OPT for another chain."
        return ("No modulation yet: add a modulation chain (ADD > Modulation), or long press a control "
                "of a chain and pick a source.")

    def _has_plus(self, r):
        kind = r["kind"]
        if kind == "binding":
            return bool(r["title"])     # the first row of its item
        if kind == "item":
            return True
        if kind == "processor":
            return self.by == mg.BY_TARGET
        if kind == "chain":
            return r.get("chainId") is not None and (self.by == mg.BY_TARGET or bool(r.get("modulation"))
                                                     or self._takes_local(r.get("chainId")))
        return False

    def _takes_local(self, chain_id):
        """By source, an instrument chain's "+": a local modulator (docs/modulation.md "Local modulators")"""
        chain = getattr(self.chain_manager, "chains", {}).get(chain_id)
        try:
            return bool(chain.takes_local_modulators())
        except AttributeError:
            return False

    # Grouping and filter

    @Slot(str)
    def setGrouping(self, by):
        if by in (mg.BY_TARGET, mg.BY_SOURCE) and by != self.by:
            self.by = by
            self._selected = 0
            self._rebuild()

    @Slot()
    def toggleGrouping(self):
        self.setGrouping(mg.BY_SOURCE if self.by == mg.BY_TARGET else mg.BY_TARGET)

    @Slot(int)
    def setChainFilter(self, chain_id):
        chain_id = None if chain_id is None or chain_id < 0 else chain_id
        if chain_id != self.chain_id or self.pair:
            self.chain_id = chain_id
            self.pair = None
            self._selected = 0
            self._rebuild()

    def _chain_ids(self):
        return [None] + list(getattr(self.chain_manager, "chains", {}))

    def step_chain_filter(self, step):
        ids = self._chain_ids()
        i = ids.index(self.chain_id) if self.chain_id in ids else 0
        i = max(0, min(len(ids) - 1, i + step))
        self.setChainFilter(-1 if ids[i] is None else ids[i])

    @Slot()
    def chooseChain(self):
        """The chain filter as an options list"""
        names = mg.chain_title
        cur = None if self.pair else self.chain_id
        opts = []
        if self.pair:
            opts.append((f"☒ {self.chainName}", None, None, None))
        opts.append((f"{'☒' if cur is None and not self.pair else '☐'} All chains", lambda: self.setChainFilter(-1),
                     None, None))
        for cid, chain in list(getattr(self.chain_manager, "chains", {}).items()):
            opts.append((f"{'☒' if cid == cur else '☐'} {names(chain)}",
                         lambda cid=cid: self.setChainFilter(cid), None, None))
        self.ui.show_options("Modulation: chain", opts, 0)

    def show_menu(self):
        """OPT: the grouping and the chain filter"""
        opts = [(f"{'☒' if self.by == mg.BY_TARGET else '☐'} By target", lambda: self.setGrouping(mg.BY_TARGET),
                 "Rows by the modulated controllers, grouped by chain and processor.", None),
                (f"{'☒' if self.by == mg.BY_SOURCE else '☐'} By source", lambda: self.setGrouping(mg.BY_SOURCE),
                 "Rows by the modulation sources, grouped by chain and processor.", None),
                (f"Chain: {self.chainName}...", self.chooseChain, "Show the modulation of one chain only.", None)]
        e = self._edge(self._row(self._selected))
        if e is not None:
            opts.append((f"Remove {e.source.label} → {e.target.label}", lambda: self.removeRow(self._selected),
                         None, None))
        self.ui.show_options("Modulation", opts, 0)

    # Selection and depth

    @Slot(int)
    def selectRow(self, i):
        if 0 <= i < len(self._rows) and i != self._selected:
            self._selected = i
            self.selectionChanged.emit()

    @Slot(int, int)
    def nudgeDepth(self, i, steps):
        self._nudge(i, steps, DEPTH_STEP)

    def _nudge(self, i, steps, step):
        e = self._edge(self._row(i))
        if e is None or not steps or self.manager is None:
            return
        self.manager.set_binding_depth(e.binding, round(e.binding.depth + steps * step, 4))
        self._update_values(force=True)

    # Taps

    @Slot(int)
    def tapRow(self, i):
        """A binding: its controller's detail view; a header or an item: its "+" """
        r = self._row(i)
        if r is None:
            return
        self.selectRow(i)
        e = self._edge(r)
        if e is not None:
            self.open_detail(e)
        elif r["kind"] in ("item", "processor", "chain"):
            self.plusRow(i)

    @Slot(int)
    def plusRow(self, i):
        r = self._row(i)
        if r is None or not self._has_plus(r):
            return
        self.selectRow(i)
        kind = r["kind"]
        if kind == "chain":
            if self.by == mg.BY_SOURCE:
                self.add_modulator(r["chainId"])
            else:
                self.pick_processor(r["chainId"])
        elif kind == "processor":
            proc = self._processor(r["procId"])
            if proc is not None:
                self.pick_controller(proc)
        elif self.by == mg.BY_TARGET:
            t = self.graph.target(r["item"])
            if t is not None and t.zctrl is not None:
                self.pick_source(t.zctrl)
            else:
                self.ui.show_info("This controller is away.")
        else:
            self.pick_target(r["item"])

    @Slot(int)
    def longPressRow(self, i):
        """A binding: remove it (confirmed)"""
        self.selectRow(i)
        e = self._edge(self._row(i))
        if e is not None:
            self.ui.confirm(f"Remove the modulation {e.source.label} → {e.target.label}?",
                            lambda: self.removeRow(i))

    @Slot(int)
    def removeRow(self, i):
        e = self._edge(self._row(i))
        if e is not None and self.manager is not None:
            self.manager.remove_binding(e.binding)
            if self._shown:
                self._rebuild()

    # Actions

    def _processor(self, proc_id):
        try:
            return self.chain_manager.processors.get(proc_id)
        except AttributeError:
            return None

    def open_detail(self, e):
        """The detail view of the edge's target (chain control's ModulationDetail), the binding
        selected; closing it returns here"""
        z = e.target.zctrl
        proc = e.target.proc
        if z is None or proc is None:
            self.ui.show_info("This controller is away.")
            return
        cc = self.ui.chain_control_screen
        self.ui.chain_control(e.target.chain_id, proc)
        cc.show_modulation(z, source_id=e.source.id, on_close=self._detail_closed)

    def _detail_closed(self):
        # (instead of chain control, not BACK: showing chain control may have cut the history before
        # the matrix, when chain control was in it already)
        if self.ui.current_screen == "chain_control":
            self.ui.show_screen(self.name, history=False)

    def pick_source(self, zctrl, chain_id=None):
        """The sources zctrl can take (list_sources with the target), grouped as the detail view's;
        "New LFO" (a ZM LFO in the current modulation chain)"""
        if self.manager is None:
            return
        cm = mui.ControllerModulation(self.manager, zctrl)
        if not cm.supported:
            self.ui.show_info(cm.reason)
            return
        proc = getattr(zctrl, "processor", None)
        bound = cm.bound_sources()
        entries = [e for e in mui.list_sources(self.manager, chain_id if chain_id is not None
                                               else getattr(proc, "chain_id", None), self.tracker,
                                               self.chain_manager, target=zctrl) if e["id"] not in bound]
        opts = []
        last = None
        for e in entries:
            if e["groupName"] != last:
                last = e["groupName"]
                opts.append((last, None, None, None))
            opts.append((e["name"], lambda sid=e["id"]: self._bind(sid, zctrl), None, None))
        if not getattr(zctrl, "is_cv_target", False):
            opts.append(("New LFO", lambda: self._new_lfo(cm), "A ZM LFO in the current modulation chain.", None))
        self.ui.show_options(f"Modulate {getattr(zctrl, 'name', '')} by", opts, 0)

    def _bind(self, source_id, zctrl):
        b = self.manager.add_binding(source_id, zctrl, depth=mui.DEFAULT_DEPTH)
        if b is None:
            self.ui.show_info(f"Can't bind: {self.manager.last_refusal or mui.unsupported_reason(zctrl)}")
        self._select_binding(b)

    def _new_lfo(self, cm):
        sid, b = cm.new_lfo()
        if b is None:
            self.ui.show_info("Can't make a ZM LFO.")
        self._select_binding(b)

    def _select_binding(self, b):
        if b is None or not self._shown:
            return
        self._rebuild()
        for i, r in enumerate(self._rows):
            e = self._edge(r)
            if e is not None and e.binding is b:
                self.selectRow(i)
                break

    def pick_controller(self, proc, then=None):
        """A processor's controllers that take modulation (target_choices), then a source for it"""
        choices = mui.target_choices([proc], self.manager)
        zctrls = choices[0][1] if choices else []
        if not zctrls:
            self.ui.show_info(f"{mg._proc_name(proc)} has no controller that takes modulation.")
            return
        bound = {(b.proc_id, b.symbol) for b in self.manager.bindings} if self.manager else set()
        opts = [(f"{'●' if (proc.id, z.symbol) in bound else '○'} {z.name}",
                 lambda z=z: (then or self.pick_source)(z), None, None) for z in zctrls]
        self.ui.show_options(f"Modulate {mg._proc_name(proc)}", opts, 0)

    def pick_processor(self, chain_id, then=None):
        chain = getattr(self.chain_manager, "chains", {}).get(chain_id)
        if chain is None:
            return
        procs = [p for p in mg._proc_order(chain) if p is not getattr(chain, "modulation_proc", None)]
        opts = [(f"{mg._proc_name(p)}...", lambda p=p: self.pick_controller(p, then), None, None) for p in procs]
        if not opts:
            self.ui.show_info(f"{mg.chain_title(chain)} has no processors.")
            return
        self.ui.show_options(f"Modulate in {mg.chain_title(chain)}", opts, 0)

    def pick_target(self, source_id):
        """The targets a source can be bound to (target_choices with the source): the chains, then
        a processor's controllers"""
        source = self.manager.get_source(source_id) if self.manager is not None else None
        if source is None:
            self.ui.show_info("This source is away.")
            return
        opts = []
        for chain in list(getattr(self.chain_manager, "chains", {}).values()):
            choices = mui.target_choices(mg._proc_order(chain), self.manager, source)
            if not choices:
                continue
            opts.append((mg.chain_title(chain), None, None, None))
            for proc, zctrls in choices:
                opts.append((f"{mg._proc_name(proc)}...",
                             lambda proc=proc, zctrls=zctrls: self._pick_target_ctrl(source_id, proc, zctrls),
                             None, None))
        if not opts:
            self.ui.show_info(f"No target can take {source.name}.")
            return
        self.ui.show_options(f"Bind {source.name} to", opts, 0)

    def _pick_target_ctrl(self, source_id, proc, zctrls):
        bound = {(b.proc_id, b.symbol) for b in self.manager.bindings if b.source_id == source_id}
        opts = [(f"{'☒' if (proc.id, z.symbol) in bound else '☐'} {z.name}",
                 lambda z=z: self._bind(source_id, z), None, None) for z in zctrls]
        self.ui.show_options(f"Bind to {mg._proc_name(proc)}", opts, 0)

    def add_modulator(self, chain_id):
        """A chain's "+" (by source): a new modulator in it (chain options' "Add modulator"), a
        modulation chain's or an instrument chain's local one"""
        self.ui.modify_chain({"chain_id": chain_id, "type": "Modulator", "midi_thru": False,
                              "audio_thru": False, "slot": None})

    # Keys and encoders

    def _move(self, step):
        if self._rows:
            self.selectRow(max(0, min(len(self._rows) - 1, self._selected + step)))

    def navigate(self, what):
        if what == "up":
            self._move(-1)
        elif what == "down":
            self._move(1)
        elif what in ("left", "right"):
            self._nudge(self._selected, -1 if what == "left" else 1, DEPTH_ARROW_STEP)
        elif what == "select":
            self.tapRow(self._selected)
        elif what == "select_bold":
            self.longPressRow(self._selected)

    def zynpot(self, i, d):
        if not d:
            return True
        if i == zynthian_gui_config.select_ctrl:
            self._move(1 if d > 0 else -1)
        elif i == 2:
            self.nudgeDepth(self._selected, d)
        elif i == 1:
            self.toggleGrouping()
        elif i == 0:
            self.step_chain_filter(1 if d > 0 else -1)
        else:
            return False
        return True

    def zynpot_steps(self):
        return {zynthian_gui_config.select_ctrl: list_step(len(self._rows)), 0: STEP_FIXED, 1: STEP_FIXED}

    def switch(self, i, t):
        return False


def show_matrix(ui, chain_id=None, by=None):
    """Open the modulation matrix (filtered to chain_id)"""
    screen = getattr(ui, "modulation_matrix", None)
    if screen is None:
        logging.warning("No modulation matrix")
        return
    screen.open(chain_id, by)
