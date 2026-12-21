"""Chain control's modulation UX for QML (docs/qt-grid-layout.md "Modulation", docs/modulation.md
"UX"): the cells' indicator, the detail view of one controller, the learn modulation mode, the
lanes of a source processor and "bind to...". The logic is zyngui.zynthian_modulation_ui's (UI
independent); this is its Qt face, owned by ChainControl and polled at its 50 ms tick.

- **Indicator**: every controller proxy shown (the controller column, the grid's and the Grid
  layout's cells, the detail view's control) gets modBound / modFraction (ControllerProxy),
  updated by poll() when they change.
- **Detail view** (ModulationView.shown): a long press on a cell of the Grid layout, or the
  controller options' "Modulation..." entry in every layout: a bigger control, its MIDI learn
  (chain / global learn, the options), its bindings (depth as a bipolar fader, mode, remove) and
  the sources to add (the chain's lanes first, the modulation chains' ZM modulators and CV
  outputs, other chains' lanes; "Add Modulator": a modulator picked as ADD -> Modulation picks
  it, in a modulation chain (mui.modulator_destinations), its output bound;
  "Learn source": a moving source or a MIDI CC, which makes a ZM MIDI CC modulator).
- **Learn modulation** (learning): a target touched / selected / turned, then a source moved
  (picked by itself when exactly one moves) or picked from the list; a binding opens the detail
  view of its target. Reverse: a lane's "bind to..." (a list, or "Touch a control").

Lists QML shows keep their structure (sources, bindings: names, kinds) apart from their live
values (sourceValues, bindingValues, bindingDepths), so a value change doesn't recreate the
delegates (a depth fader keeps its drag).
"""

import logging

from PySide6.QtCore import QObject, Property, Signal, Slot

from zyngui import zynthian_control_grid_data as gd
from zyngui import zynthian_modulation_ui as mui
from zynqt.screens.control import ControllerProxy

from zyngine.zynmod_modulators import SHAPES as LFO_SHAPES

LFO_RATES = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0)


def _proc_name(proc):
    try:
        return proc.get_name()
    except Exception:
        return getattr(proc, "name", "") or "The modulator"


def _display(value, bipolar):
    """A source value as -1..1 for a centred bar (unipolar 0..1 as it is), None: no value"""
    if value is None:
        return None
    try:
        return max(-1.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return None


class DetailCellProxy(ControllerProxy):
    """The detail view's big control: a controller slot as the grid's cells (ControlCell draws
    it)"""

    cellChanged = Signal()

    def __init__(self, control):
        super().__init__(-1, control)
        self.changed.connect(self.cellChanged)

    @Property(bool, notify=cellChanged)
    def valid(self):
        return self.zctrl is not None

    @Property(str, notify=cellChanged)
    def kind(self):
        return gd.cell_kind(self.zctrl)

    @Property(bool, notify=cellChanged)
    def enabled(self):
        return self.zctrl is not None and not getattr(self.zctrl, "readonly", False)

    @Property(float, notify=cellChanged)
    def origin(self):
        return gd.cell_origin(self.zctrl)

    @Property(int, notify=cellChanged)
    def listIndex(self):
        return gd.cell_list_index(self.zctrl)[0]

    @Property(int, notify=cellChanged)
    def listCount(self):
        return gd.cell_list_index(self.zctrl)[1]

    @Property(str, notify=cellChanged)
    def gridName(self):
        return gd.cell_name(self.zctrl)


class ModulationView(QObject):
    """The modulation UX of chain control (see the module's doc)"""

    detailChanged = Signal()    # shown, the controller, the bindings' and sources' structure
    valuesChanged = Signal()    # live values: sources, bindings, depths
    learnChanged = Signal()     # learn modulation state

    def __init__(self, control):
        super().__init__(control)
        self.control = control
        self.ui = control.ui
        self.manager = getattr(self.ui.state_manager, "modulation", None)
        self.tracker = mui.SourceTracker(self.manager)
        self.learn = mui.LearnModulation(self.manager, self.tracker, on_bound=self._bound,
                                         on_change=self._learn_changed)
        self.detail = None          # ControllerModulation of the controller shown, None
        self.cell = DetailCellProxy(control)
        self._sources = []          # source entries of the detail / learn list
        self._bindings = []         # binding infos of the detail
        self._title = ""            # the title shown (a per-voice target's follows the synth's MPE routing)
        self._values = ([], [], [], [])   # sourceValues, sourceMoving, bindingValues, bindingDepths
        self._selected = 0          # the selected binding (encoders)
        self._lanes = []            # lane entries of the Grid layout's lanes page
        self._lane_values = []
        self._learn_list = False    # the learn list shown (sources to pick)
        self._on_close = None       # called when the user closes the detail (opened from the matrix)

    # The owner (ChainControl)

    @property
    def active(self):
        """Polling needed: the detail shown, learning, or a lanes page shown"""
        return self.detail is not None or self.learn.active or bool(self._lanes)

    def poll(self, proxies):
        """At chain control's tick: the indicators of the proxies, the live values, the learn
        mode's auto-pick"""
        if self.manager is None:
            return
        for p in proxies:
            p.poll_modulation(self.manager)
        if self.detail is not None:
            self.cell.poll_modulation(self.manager)
        if not self.active:
            return
        self.tracker.sample()
        if self.learn.active:
            self.learn.poll(sample=False)
        self._update_values()

    def chain_id(self):
        chain = self.control.chain_manager.get_active_chain()
        return chain.chain_id if chain is not None and self.control.special_processor is None else None

    # Detail view

    def open(self, zctrl, source_id=None, on_close=None):
        """Show the detail view of a controller; source_id: its binding of that source selected;
        on_close: called when the user closes it (the modulation matrix: back there)"""
        if zctrl is None:
            return
        self.learn.stop()
        self.detail = mui.ControllerModulation(self.manager, zctrl)
        self.cell.set_zctrl(zctrl)
        self._selected = 0
        if source_id is not None:
            ids = [b.source_id for b in self.detail.bindings()]
            if source_id in ids:
                self._selected = ids.index(source_id)
        self._on_close = on_close
        self.tracker.sample()
        self._rebuild()

    @Slot()
    def close(self):
        """Close the detail view (Close, BACK): back to where it was opened from"""
        on_close = self._on_close
        self.dismiss()
        if on_close is not None:
            on_close()

    def dismiss(self):
        """Close the detail view without going back (the chain changed, another one opened)"""
        self._on_close = None
        if self.detail is not None:
            self.detail = None
            self.cell.set_zctrl(None)
            self._rebuild()

    def _rebuild(self):
        """The structure of the lists, then their values"""
        d = self.detail
        if d is not None:
            self._bindings = d.infos(self.tracker)
            bound = d.bound_sources()
            self._sources = [e for e in mui.list_sources(self.manager, self.chain_id(), self.tracker,
                                                         self.control.chain_manager, target=d.zctrl)
                             if e["id"] not in bound]
        elif self.learn.active:
            self._bindings = []
            self._sources = mui.list_sources(self.manager, self.learn.chain_id or self.chain_id(), self.tracker,
                                             self.control.chain_manager, target=self.learn.target)
        else:
            self._bindings = []
            self._sources = []
        self._selected = max(0, min(self._selected, len(self._bindings) - 1))
        self._title = self._title_now()
        self.detailChanged.emit()
        self._update_values(force=True)

    def _update_values(self, force=False):
        if self.detail is not None or self.learn.active:
            if self.detail is not None and self._title_now() != self._title:
                # (a per-voice target's destination in the synth changed: "MPE CC1 → Structure")
                self._rebuild()
                return
            if self.detail is not None and len(self.detail.bindings()) != len(self._bindings):
                # bindings changed elsewhere (a ZS3 recalled, the learn mode)
                self._rebuild()
                return
            if self.manager is not None and {e["id"] for e in self._sources} - set(self.manager.sources):
                self._rebuild()
                return
            values = ([_display(self.tracker.latest(e["id"]), e["bipolar"]) for e in self._sources],
                      [self.tracker.is_moving(e["id"]) for e in self._sources],
                      [_display(self.tracker.latest(b["source"]), b["bipolar"]) for b in self._bindings],
                      [b.depth for b in self.detail.bindings()] if self.detail is not None else [])
            if force or values != self._values:
                self._values = values
                self.valuesChanged.emit()
        if self._lanes:
            lv = [_display(self.tracker.latest(e["id"]), e["bipolar"]) for e in self._lanes]
            if force or lv != self._lane_values:
                self._lane_values = lv
                self.control.grid_pages.lanesValuesChanged.emit()

    @Property(bool, notify=detailChanged)
    def shown(self):
        return self.detail is not None

    @Property(QObject, constant=True)
    def ctrl(self):
        return self.cell

    def _title_now(self):
        z = self.detail.zctrl if self.detail is not None else None
        return (z.name or z.symbol) if z is not None else ""

    @Property(str, notify=detailChanged)
    def title(self):
        return self._title

    @Property(bool, notify=detailChanged)
    def titleOff(self):
        """A per-voice target whose destination in the synth is "Off" (greyed; still bindable)"""
        z = self.detail.zctrl if self.detail is not None else None
        return bool(getattr(z, "mpe_off", False))

    @Property(str, notify=detailChanged)
    def processorName(self):
        z = self.detail.zctrl if self.detail is not None else None
        proc = getattr(z, "processor", None)
        try:
            return proc.get_name() if proc is not None else ""
        except Exception:
            return ""

    @Property(bool, notify=detailChanged)
    def supported(self):
        return self.detail is not None and self.detail.supported

    @Property(str, notify=detailChanged)
    def reason(self):
        return self.detail.reason if self.detail is not None else ""

    def slot_of(self, zctrl):
        """Chain control's controller slot holding zctrl (MIDI learn acts on slots), -1"""
        for i, c in enumerate(self.control.controllers):
            if zctrl is not None and c.zctrl is zctrl:
                return i
        return -1

    @Property(bool, notify=detailChanged)
    def canLearn(self):
        """MIDI learn of the controller from here (it is in a controller slot)"""
        return self.detail is not None and self.slot_of(self.detail.zctrl) >= 0

    @Property("QVariantList", notify=detailChanged)
    def bindings(self):
        """name, present, kind, mode ("modulate" / "set"), bipolar"""
        return [{"name": b["name"], "present": b["present"], "kind": b["kind"], "mode": b["mode"],
                 "bipolar": b["bipolar"]} for b in self._bindings]

    @Property("QVariantList", notify=valuesChanged)
    def bindingValues(self):
        return [v if v is not None else 0.0 for v in self._values[2]]

    @Property("QVariantList", notify=valuesChanged)
    def bindingDepths(self):
        return self._values[3]

    @Property(int, notify=valuesChanged)
    def selectedBinding(self):
        return self._selected if self._bindings else -1

    @Property("QVariantList", notify=detailChanged)
    def sources(self):
        """The sources to add: id, name, kind, group, groupName (the first of a group: header),
        bipolar"""
        out = []
        last = None
        for e in self._sources:
            out.append({"id": e["id"], "name": e["name"], "kind": e["kind"], "group": e["group"],
                        "groupName": e["groupName"] if e["groupName"] != last else "", "bipolar": e["bipolar"]})
            last = e["groupName"]
        return out

    @Property("QVariantList", notify=valuesChanged)
    def sourceValues(self):
        return [v if v is not None else 0.0 for v in self._values[0]]

    @Property("QVariantList", notify=valuesChanged)
    def sourceMoving(self):
        return self._values[1]

    # Detail actions

    @Slot(int)
    def nudgeBase(self, steps):
        z = self.detail.zctrl if self.detail is not None else None
        if z is not None and steps and not getattr(z, "readonly", False):
            z.nudge(steps)
            self.control.zctrl_changed(z)
            self.cell.changed.emit()

    @Slot(str)
    def addSource(self, source_id):
        if self.detail is not None and self.detail.add(source_id) is not None:
            self._selected = len(self.detail.bindings()) - 1
            self._rebuild()

    # "Add Modulator": a modulator picked as ADD -> Modulation picks it, in the controller's chain
    # (a local modulator) or a modulation chain (mui.modulator_destinations), its output bound to
    # the controller shown

    @Slot()
    def addModulator(self):
        """Where the modulator goes (the controller's chain first; a choice only with modulation
        chains to offer), then the modulator picker (the engine list of ADD -> Modulation)"""
        d = self.detail
        if d is None:
            return
        if not d.supported:
            self.ui.show_info(d.reason)
            return
        ctx = {"target": d.zctrl, "processor": self.ui.current_processor, "on_close": self._on_close}
        choices = mui.modulator_destinations(self.control.chain_manager, d.zctrl)
        if len(choices) == 1:
            self._pick_modulator(choices[0][1], ctx)
            return
        own = getattr(getattr(d.zctrl, "processor", None), "chain_id", None)
        cm = self.control.chain_manager

        def info(label, chain_id):
            if chain_id is None:
                return "A new modulation chain for it: its strip's amount and hold apply."
            chain = cm.get_chain(chain_id) if cm is not None else None
            if chain_id == own and chain is not None and not chain.is_modulation():
                return ("A local modulator of this chain: it gets the chain's notes, and has no strip (amount 1, "
                        "never held). Move it to a modulation chain later from its processor options.")
            return "The modulator goes into this modulation chain: its amount and hold apply."
        opts = [(label, lambda c=chain_id: self._pick_modulator(c, ctx), info(label, chain_id), None)
                for label, chain_id in choices]
        self.ui.show_options("Add Modulator to", opts, 0)

    def _pick_modulator(self, chain_id, ctx):
        """The modulator picker for chain_id (None: a new modulation chain)"""
        status = {"type": "Modulator", "midi_thru": False, "audio_thru": False}
        if chain_id is None:
            status.update(modulation=True, midi_chan=None, pos=None)
        else:
            status.update(chain_id=chain_id, slot=None)
        status["on_done"] = lambda cid, proc: self._modulator_added(cid, proc, chain_id is None, ctx)
        self.ui.modify_chain(status)

    def _back_to_detail(self, ctx):
        """Chain control of the controller's chain (its processor shown before), the detail view"""
        target = ctx["target"]
        proc = getattr(target, "processor", None)
        chain_id = getattr(proc, "chain_id", None)
        shown = ctx["processor"]
        if getattr(shown, "chain_id", None) != chain_id:
            shown = proc
        if chain_id is not None:
            self.ui.chain_control(chain_id, shown)
        else:
            self.ui.show_screen("chain_control")
        self.open(target, on_close=ctx["on_close"])

    def _modulator_added(self, chain_id, processor, new_chain, ctx):
        """The modulator made: back to the detail view; its output bound (a choice with several)"""
        self._back_to_detail(ctx)
        if processor is None:
            return
        target = ctx["target"]
        ctx = dict(ctx, modulator=processor, chain_id=chain_id, new_chain=new_chain)
        outputs = mui.modulator_outputs(self.manager, processor)
        if not outputs:
            self.ui.show_info(f"{_proc_name(processor)} has no output to bind yet: bind it from its lanes later.")
            return
        bindable = [s for s in outputs if mui.can_bind(self.manager, s, target)]
        if not bindable:
            self._refused(mui.binding_refusal(self.manager, outputs[0], target), ctx)
        elif len(bindable) == 1:
            self._bind_output(bindable[0].id, ctx)
        else:
            name = _proc_name(processor)
            # (the processor's outputs: their short names, "Sine", under its name in the title)
            opts = [(getattr(s, "short_name", None) or (s.name[len(name) + 2:] if s.name.startswith(f"{name}: ") else s.name),
                     lambda sid=s.id: self._bind_output(sid, ctx), None, None) for s in bindable]
            self.ui.show_options(f"{name} output for {getattr(target, 'name', '')}", opts, 0)

    def _bind_output(self, source_id, ctx):
        target = ctx["target"]
        b = mui.ControllerModulation(self.manager, target).add(source_id)
        if b is None:
            source = self.manager.get_source(source_id)
            self._refused(getattr(self.manager, "last_refusal", "") or
                          mui.binding_refusal(self.manager, source, target) or "Can't bind", ctx)
            return
        if self.detail is None or self.detail.zctrl is not target:
            self.open(target, on_close=ctx["on_close"])
        ids = [x.source_id for x in self.detail.bindings()] if self.detail is not None else []
        if source_id in ids:
            self._selected = ids.index(source_id)
        self._rebuild()

    def _refused(self, reason, ctx):
        """The binding refused: the modulator stays (to bind it elsewhere), or goes again"""
        name = _proc_name(ctx["modulator"])
        info = f"Can't bind it: {reason}"
        opts = [(f"Keep {name}", lambda: None, info + "\nBind it elsewhere: its lanes, the modulation matrix.", None),
                (f"Remove {name}", lambda: self._remove_modulator(ctx), info, None)]
        self.ui.show_options(f"Can't bind {name}", opts, 0)

    def _remove_modulator(self, ctx):
        cm = self.control.chain_manager
        proc, chain_id = ctx["modulator"], ctx["chain_id"]
        chain = cm.get_chain(chain_id)
        if chain is None:
            return
        cm.remove_processor(chain_id, proc)
        if ctx["new_chain"] and chain.is_modulation() and not chain.get_modulators():
            # the modulation chain made for it goes too
            cm.remove_chain(chain_id)
        try:
            import zynautoconnect
            zynautoconnect.request_audio_connect(True)
            zynautoconnect.request_midi_connect(True)
        except Exception:
            pass
        self._back_to_detail(ctx)

    def navigate(self, what):
        """Keys while the detail view is shown: up / down the binding, left / right its depth,
        SELECT "Add Modulator". True when taken"""
        if self.detail is None:
            return False
        if what in ("up", "down"):
            if self._bindings:
                step = -1 if what == "up" else 1
                self.selectBinding(max(0, min(len(self._bindings) - 1, self._selected + step)))
        elif what in ("left", "right"):
            if self._bindings:
                self.nudgeDepth(self._selected, -5 if what == "left" else 5)
        elif what == "select":
            self.addModulator()
        else:
            return False
        return True

    @Slot(int, float)
    def setDepth(self, i, depth):
        if self.detail is not None and self.detail.set_depth(i, depth) is not None:
            self._selected = i
            self._update_values(force=True)

    @Slot(int, int)
    def nudgeDepth(self, i, steps):
        if self.detail is not None and self.detail.nudge_depth(i, steps) is not None:
            self._selected = i
            self._update_values(force=True)

    @Slot(int)
    def toggleMode(self, i):
        if self.detail is not None and self.detail.toggle_mode(i) is not None:
            self._rebuild()

    @Slot(int)
    def removeBinding(self, i):
        if self.detail is not None and self.detail.remove(i) is not None:
            self._rebuild()

    @Slot(int)
    def selectBinding(self, i):
        if 0 <= i < len(self._bindings):
            self._selected = i
            self._update_values(force=True)

    @Slot(int)
    def sourceOptions(self, i):
        """A binding's source: a ZM LFO's or Random's rate (free), an LFO's shape (the modulator's
        controllers; all of them on its chain's control pages)"""
        b = self.detail.binding(i) if self.detail is not None else None
        source = self.manager.get_source(b.source_id) if b is not None else None
        proc = getattr(source, "owner", None)
        ctrls = getattr(proc, "controllers_dict", None) or {}
        # a per-voice source (a per-note chain's modulator) to a mono target: which voices it reads
        # (docs/zynmod.md "Per-note modulation")
        reduce_opts = []
        is_poly = getattr(self.manager, "is_poly_source", None)
        if source is not None and callable(is_poly) and is_poly(source) and not str(b.symbol).startswith("mpe:"):
            for red, text in (("last", "newest voice"), ("max", "max of the voices"), ("sum", "sum of the voices"),
                              ("mean", "mean of the voices")):
                reduce_opts.append((f"{'☒' if getattr(b, 'reduce', 'last') == red else '☐'} Voices: {text}",
                                    lambda red=red: self.manager.set_binding_reduce(b, red), None, None))
        if source is None or source.kind not in ("zm_lfo", "zm_random") or "rate" not in ctrls:
            if reduce_opts:
                self.ui.show_options(f"{source.name}", reduce_opts, 0)
            return
        rate, sync = ctrls["rate"], ctrls.get("sync")

        def set_rate(r):
            if sync is not None:
                sync.set_value(0, True)
            rate.set_value(r, True)
        synced = sync is not None and bool(sync.value)
        opts = [(f"{'☒' if not synced and abs(rate.value - r) < 1e-6 else '☐'} Rate {r:g} Hz",
                 lambda r=r: set_rate(r), None, None) for r in LFO_RATES]
        shape = ctrls.get("shape")
        if shape is not None:
            opts += [(f"{'☒' if shape.get_value2label() == s else '☐'} {s.title()}",
                      lambda s=s: shape.set_value(s, True), None, None) for s in LFO_SHAPES]
        self.ui.show_options(f"{source.name}", opts + reduce_opts, 0)

    @Slot()
    def learnSource(self):
        """Learn the source of the controller shown: move it (a lane, a MIDI CC) or pick it"""
        z = self.detail.zctrl if self.detail is not None else None
        if z is None or not self.detail.supported:
            return
        self.detail = None
        self.cell.set_zctrl(None)
        self.control.exit_midi_learn()
        self.learn.start(target=z, chain_id=self.chain_id())
        self._rebuild()

    @Slot(int)
    def midiLearn(self, mode):
        """Chain (1) / global (2) MIDI learn of the controller (its controller slot)"""
        z = self.detail.zctrl if self.detail is not None else None
        i = self.slot_of(z)
        if i < 0:
            return
        self.close()
        self.control.midi_learn(i, mode)

    @Slot()
    def options(self):
        """The controller's options (MIDI learn modes, chain controller, ...)"""
        z = self.detail.zctrl if self.detail is not None else None
        i = self.slot_of(z)
        if i >= 0:
            from zynqt.screens.controller_options import show_controller_options
            show_controller_options(self.control, i)

    def zynpot(self, i, d):
        """Encoders while the detail view is shown: 0 the controller, 1 the selected binding's
        depth, 2 the selected binding"""
        if self.detail is None:
            return False
        if i == 0:
            self.nudgeBase(d)
        elif i == 1 and self._bindings:
            self.nudgeDepth(self._selected, d)
        elif i == 2 and self._bindings:
            self.selectBinding(max(0, min(len(self._bindings) - 1, self._selected + (1 if d > 0 else -1))))
        return True

    # Learn modulation

    def start_learn(self, target=None, source_id=None):
        self.close()
        self.control.exit_midi_learn()
        self.learn.start(target=target, source_id=source_id, chain_id=self.chain_id())
        self._rebuild()

    @Slot()
    def stopLearn(self):
        self.learn.stop()

    def target(self, zctrl):
        """A controller touched, selected or turned while learning modulation (target stage);
        True when taken (also when refused: the banner says why)"""
        if self.learn.state != mui.LEARN_TARGET:
            return False
        self.learn.set_target(zctrl)
        return True

    def midi_cc(self, izmip, chan, num, val):
        if self.learn.state == mui.LEARN_SOURCE:
            self.learn.midi_cc(chan, num, val)

    def _learn_changed(self):
        self._rebuild()
        self.learnChanged.emit()
        self.control.learnChanged.emit()

    def _bound(self, binding, zctrl):
        logging.info(f"modulation learned: {binding}")
        self.open(zctrl)
        if self.detail is not None:
            self._selected = len(self.detail.bindings()) - 1
            self._update_values(force=True)

    @Property(bool, notify=learnChanged)
    def learning(self):
        return self.learn.active

    @Property(str, notify=learnChanged)
    def learnState(self):
        return self.learn.state

    @Property(str, notify=learnChanged)
    def learnText(self):
        return self.learn.text(lambda sid: mui.source_name(self.manager, sid))

    @Slot(str)
    def pickSource(self, source_id):
        self.learn.pick_source(source_id)

    # Lanes (the Grid layout's lanes page of a source processor)

    def set_lanes(self, processor):
        """The lanes page shows processor's lanes (None: no lanes page)"""
        lanes = mui.lanes_of(self.manager, processor) if processor is not None else []
        self.tracker.sample()
        self._lanes = [mui.source_entry(s, self.chain_id(), self.tracker) for s in lanes]
        self._lane_processor = processor
        self._lane_values = [_display(self.tracker.latest(e["id"]), e["bipolar"]) for e in self._lanes]

    def lanes_poll(self):
        """The lanes page's source list changed (a lane registered later)? True if so"""
        proc = getattr(self, "_lane_processor", None)
        if proc is None:
            return False
        ids = [s.id for s in mui.lanes_of(self.manager, proc)]
        counts = [len([b for b in self.manager.bindings if b.source_id == sid]) for sid in ids]
        if ids != [e["id"] for e in self._lanes] or counts != getattr(self, "_lane_counts", None):
            self.set_lanes(proc)
            self._lane_counts = counts
            return True
        return False

    def lane_entries(self):
        out = []
        for e in self._lanes:
            n = len([b for b in self.manager.bindings if b.source_id == e["id"]]) if self.manager else 0
            name = e["name"].split(": ", 1)[-1]
            out.append({"id": e["id"], "name": name, "bipolar": e["bipolar"], "bindings": n})
        return out

    def lane_values(self):
        return [v if v is not None else 0.0 for v in self._lane_values]

    def bind_from(self, source_id):
        """A lane's "bind to...": touch a control (learn, reverse), or pick one of the chain's
        controllers (by processor)"""
        if self.manager is None or self.manager.get_source(source_id) is None:
            return
        name = mui.source_name(self.manager, source_id)
        cm = self.control.chain_manager
        chain = cm.get_active_chain()
        opts = [("Touch a control...", lambda: self.start_learn(source_id=source_id), None, None)]
        # the lane's chain first, then the other chains (a source may sit in a chain of its own)
        chains = [chain] if chain is not None else []
        chains += [c for c in list(cm.chains.values()) if c is not chain]
        for ch in chains:
            choices = mui.target_choices(ch.get_processors(), self.manager, self.manager.get_source(source_id))
            if not choices:
                continue
            if ch is not chain:
                opts.append((mui.chain_names(cm).get(ch.chain_id, ""), None, None, None))
            for proc, zctrls in choices:
                try:
                    pname = proc.get_name()
                except Exception:
                    pname = "?"
                opts.append((f"{pname}...", lambda zctrls=zctrls, pname=pname:
                             self._bind_list(source_id, name, pname, zctrls), None, None))
        bound = [b for b in self.manager.bindings if b.source_id == source_id]
        for b in bound:
            z = self.manager._resolve(b.proc_id, b.symbol)
            label = z.name if z is not None else b.symbol
            opts.append((f"Remove => {label} ({mui.depth_text(b.depth)})",
                         lambda b=b: self.manager.remove_binding(b), None, None))
        self.ui.show_options(f"Bind {name} to", opts, 0)

    def _bind_list(self, source_id, name, pname, zctrls):
        bound = {(b.proc_id, b.symbol) for b in self.manager.bindings if b.source_id == source_id}

        def bind(z):
            # (the options screen closed before this runs: chain control is shown)
            if self.manager.add_binding(source_id, z, depth=mui.DEFAULT_DEPTH) is not None:
                self.open(z)
        opts = [(f"{'☒' if (z.processor.id, z.symbol) in bound else '☐'} {z.name}", lambda z=z: bind(z), None, None)
                for z in zctrls]
        self.ui.show_options(f"Bind {name} to {pname}", opts, 0)
