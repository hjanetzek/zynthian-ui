"""The learn UX of modulation bindings, UI independent (no Qt, no Tk): what the Qt UI's chain
control shows and does for modulation (docs/modulation.md "UX", docs/qt-grid-layout.md
"Modulation"; electra-one docs/zynthian-page-model.md §5, M5).

- **indicator(manager, zctrl)**: a cell's modulation indicator (bound, the effective value's
  position), polled at the layout's tick.
- **SourceTracker**: the sources' latest values and which of them move (a short history per
  source), for live values in lists and the learn mode's auto-pick.
- **list_sources(...)**: the sources a controller of a chain can be bound to, in the order a
  picker shows them: the chain's own sources (its Anton processors' lanes), the modulation
  chains' (their ZM modulators' outputs, their plugins' CV outputs: grouped by chain), the other
  chains' lanes, other sources.
- **lanes_of(manager, processor)**: a source processor's lanes (its slot's "Lanes" page).
- **target_choices(chain)**: the controllers of a chain a lane can be bound to ("bind to..."); with
  the modulation renderer also the processors' CV inputs (CVTargetController, docs/zynmod.md).
- **ControllerModulation**: one controller's modulation (the detail view): supported or why not,
  its bindings, add / depth / mode / remove, a new LFO (a ZM LFO in the current modulation chain,
  or in a new one; tests and scripts: the Qt detail view's "Add Modulator" picks any modulator).
- **modulator_destinations / modulator_outputs**: "Add Modulator" of the detail view: the
  modulation chain the new modulator goes to (the rule, one place), its outputs to bind.
- **LearnModulation**: the "learn modulation" mode's state machine: a target (touched or
  selected), then a source (a moving source picked by itself, a source picked from the list, or
  a MIDI CC moved: a ZM MIDI CC modulator); or the reverse (a lane first, then the target).

Not thread safe: use it from the GUI thread (the manager's own methods lock).
"""

import logging
from collections import deque
from time import monotonic

from zyngui import zynthian_control_grid_data as gd

DEFAULT_DEPTH = 0.5
DEPTH_STEP = 0.01

# Source groups, in the order a picker shows them
GROUP_CHAIN = "chain"           # the chain's own sources (lanes)
GROUP_MODULATION = "modulation" # modulation chains' sources (ZM modulators, plugins' CV outputs), per chain
GROUP_OTHER = "other"           # other chains' lanes
GROUP_EXTERNAL = "external"     # other registered sources (chainless processors, ...)
GROUP_ORDER = (GROUP_CHAIN, GROUP_MODULATION, GROUP_OTHER, GROUP_EXTERNAL)


# ------------------------------------------------------------------------------
# Indicator
# ------------------------------------------------------------------------------

def indicator(manager, zctrl):
    """(bound, fraction): bound when zctrl has a binding; fraction the effective value's position
    0..1 (the cell's own scale, gd.cell_fraction) while it is modulated, else -1"""
    if manager is None or zctrl is None or not manager.bindings:
        return False, -1.0
    try:
        bound = bool(manager.get_bindings(zctrl))
    except AttributeError:
        return False, -1.0
    if not bound or zctrl.mod_offset is None:
        return bound, -1.0
    return True, gd.cell_fraction(zctrl, manager.get_effective_value(zctrl))


def unsupported_reason(zctrl):
    """Why a controller can't be modulated ("" when it can)"""
    if zctrl is None:
        return "No controller"
    try:
        if zctrl.supports_modulation():
            return ""
    except Exception:
        pass
    if getattr(zctrl, "is_cv_target", False):
        return "A CV input needs the modulation renderer (zynmod)."
    if getattr(zctrl, "is_path", False):
        return "A file controller can't be modulated."
    if getattr(zctrl, "is_trigger", False):
        return "A trigger can't be modulated."
    if not getattr(zctrl, "value_range", None):
        return "This controller has no range to modulate."
    engine = getattr(zctrl, "engine", None)
    if engine is None:
        return "This controller has no engine."
    name = getattr(engine, "name", "") or "This engine"
    return f"{name} doesn't take modulation for this controller (its values go out another way)."


# ------------------------------------------------------------------------------
# Sources: live values, moving
# ------------------------------------------------------------------------------

class SourceTracker:
    """The sources' values over a short window: latest(id), moving() (sources whose value spans
    more than `threshold` of their range within `window` seconds). sample() at the UI's tick."""

    def __init__(self, manager, window=0.6, threshold=0.04):
        self.manager = manager
        self.window = window
        self.threshold = threshold
        self.history = {}       # id => deque of (t, value)
        self.started = None     # the first sample's time

    def reset(self):
        self.history.clear()
        self.started = None

    def sample(self, now=None):
        if now is None:
            now = monotonic()
        if self.started is None or now < self.started:
            # (a clock that went back: start over)
            self.started = now
            self.history.clear()
        sources = self.manager.sources if self.manager is not None else {}
        watch = getattr(self.manager, "watch_sources", None)
        if watch is not None:
            watch()     # sources read only while bound (Anton's lanes) are read while shown
        poll = getattr(self.manager, "poll_renderer", None)
        if poll is not None and getattr(self.manager, "renderer", None) is not None:
            poll(now)   # the renderer's monitor: CV sources' values (and their min/max between reads)
        for sid in list(self.history):
            if sid not in sources:
                del self.history[sid]
        for sid, source in sources.items():
            try:
                v = source.get_value(now)
            except Exception:
                v = None
            hist = self.history.get(sid)
            if hist is None:
                hist = self.history[sid] = deque()
            if v is not None:
                span = getattr(source, "mon_range", None)
                if span is not None:
                    # a CV source between two reads: its extremes (a fast LFO wouldn't alias)
                    hist.append((now, span[0]))
                    hist.append((now, span[1]))
                hist.append((now, v))
            while hist and hist[0][0] < now - self.window:
                hist.popleft()
        self.now = now

    @property
    def ready(self):
        """The history covers the window (moving() means something)"""
        return self.started is not None and getattr(self, "now", self.started) - self.started >= self.window

    def latest(self, sid):
        hist = self.history.get(sid)
        return hist[-1][1] if hist else None

    def is_moving(self, sid):
        hist = self.history.get(sid)
        if not hist or len(hist) < 2:
            return False
        source = self.manager.sources.get(sid)
        span = 2.0 if source is not None and source.bipolar else 1.0
        values = [v for _, v in hist]
        return (max(values) - min(values)) / span > self.threshold

    def moving(self):
        return {sid for sid in self.history if self.is_moving(sid)}


def _owner_chain_id(source):
    owner = getattr(source, "owner", None)
    return getattr(owner, "chain_id", None) if owner is not None else None


def _owner_is_modulation(source):
    chain = getattr(getattr(source, "owner", None), "chain", None)
    try:
        return bool(chain.is_modulation())
    except AttributeError:
        return False


def _source_group(source, chain_id):
    owner_chain = _owner_chain_id(source)
    if owner_chain is not None and owner_chain == chain_id:
        return GROUP_CHAIN
    if owner_chain is not None and _owner_is_modulation(source):
        return GROUP_MODULATION
    if owner_chain is not None:
        return GROUP_OTHER
    return GROUP_EXTERNAL


def source_entry(source, chain_id=None, tracker=None, chain_names=None):
    """A source as a picker shows it: id, name, kind, group, groupName, bipolar, value (latest,
    None), moving"""
    group = _source_group(source, chain_id)
    owner_chain = _owner_chain_id(source)
    if group == GROUP_CHAIN:
        group_name = "This chain"
    elif group in (GROUP_MODULATION, GROUP_OTHER):
        group_name = (chain_names or {}).get(owner_chain) or f"Chain {owner_chain}"
    else:
        group_name = "Other"
    value = tracker.latest(source.id) if tracker is not None else None
    if value is None:
        value = source._value if source.kind == "external" else None
    return {"id": source.id, "name": source.name, "kind": source.kind, "group": group, "groupName": group_name,
            "chainId": owner_chain, "bipolar": bool(source.bipolar), "value": value,
            "moving": bool(tracker is not None and tracker.is_moving(source.id))}


def chain_names(chain_manager):
    """chain id => title, for the picker's group names"""
    names = {}
    if chain_manager is None:
        return names
    for chain_id, chain in list(chain_manager.chains.items()):
        name = ""
        for getter in ("get_title", "get_name"):
            try:
                name = getattr(chain, getter)() or ""
            except Exception:
                pass
            if name:
                break
        names[chain_id] = name or f"Chain {chain_id}"
    return names


def renderer_running(manager):
    running = getattr(manager, "renderer_running", None)
    return bool(running()) if callable(running) else False


def can_bind(manager, source, zctrl):
    """True if source can be bound to zctrl (the manager's binding_refusal: CV outputs to CV inputs
    and to controllers of jalvs with an automation ring, through the renderer; one writer per
    target: a controller the renderer drives takes no Python source, and the other way round)"""
    refusal = getattr(manager, "binding_refusal", None)
    if refusal is None:
        return not getattr(source, "native", False)
    try:
        return not refusal(source, zctrl)
    except Exception:
        return False


def list_sources(manager, chain_id=None, tracker=None, chain_manager=None, target=None):
    """The sources for a controller of chain chain_id, in picker order: the chain's own (lanes),
    the modulation chains' (ZM modulators' outputs, CV outputs), the other chains' lanes (both in
    chain order, a group per chain), others; by id within a chain (by processor, then output). Plugin port sources (CV outputs) only while the
    modulation renderer runs (docs/zynmod.md); with a target only the sources it can take (a CV
    input: CV outputs, without loops; a jalv controller with an automation ring: CV outputs or
    Python sources, not both; another controller: no CV outputs)"""
    if manager is None:
        return []
    names = chain_names(chain_manager)
    chain_order = {cid: i for i, cid in enumerate(names)}
    renderer = renderer_running(manager)
    if renderer:
        refresh = getattr(manager, "refresh_port_sources", None)
        if refresh is not None:
            refresh()
    _refresh_names(manager)
    entries = []
    for s in list(manager.sources.values()):
        native = getattr(s, "native", False)
        if native and not (renderer and s.kind == "cv"):
            continue
        if target is not None and not can_bind(manager, s, target):
            continue
        entries.append(source_entry(s, chain_id, tracker, names))

    def key(e):
        g = GROUP_ORDER.index(e["group"])
        per_chain = e["group"] in (GROUP_MODULATION, GROUP_OTHER)
        return (g, chain_order.get(e["chainId"], 999) if per_chain else 0, _id_key(e["id"]))
    entries.sort(key=key)
    return entries


def _refresh_names(manager):
    """The sources named after their processors' current labels ("AMS LFO 2: Sine")"""
    refresh = getattr(manager, "refresh_source_names", None)
    if refresh is not None:
        try:
            refresh()
        except Exception as e:
            logging.debug(f"Modulation: can't name the sources => {e}")


def _id_key(sid):
    """Source ids in a natural order: by processor id as a number ("zm:9:out" before "zm:10:out"),
    the outputs in their order"""
    parts = str(sid).split(":", 2)
    if len(parts) == 3:
        try:
            return (parts[0], int(parts[1]), "", parts[2])
        except ValueError:
            pass
    return (str(sid), 0, "", "")


def lanes_of(manager, processor):
    """The sources a processor owns (its lanes), in lane order"""
    if manager is None or processor is None:
        return []
    out = [s for s in list(manager.sources.values()) if getattr(s, "owner", None) is processor]
    outputs = list(getattr(getattr(processor, "zm_model", None), "outputs", ()))
    if outputs:
        # a ZM modulator's outputs in their order (gate, velocity, pitch, aftertouch)
        out.sort(key=lambda s: outputs.index(s.output) if getattr(s, "output", None) in outputs else len(outputs))
    else:
        out.sort(key=lambda s: s.id)
    return out


def modulator_outputs(manager, processor):
    """The outputs of a modulator just added, as sources a controller can be bound to, its main
    output first (a ZM modulator's in their order: gate, velocity, pitch, aftertouch; a plugin's CV
    outputs in port order, registered here while the renderer runs; no plugin ports without it)"""
    if manager is None or processor is None:
        return []
    renderer = renderer_running(manager)
    if renderer:
        refresh = getattr(manager, "refresh_port_sources", None)
        if refresh is not None:
            refresh()
    _refresh_names(manager)
    out = [s for s in lanes_of(manager, processor)
           if not getattr(s, "native", False) or (renderer and s.kind == "cv")]
    # a plugin's CV outputs in port order (the plugin's first output first, not by symbol)
    mod_ports = getattr(manager, "_mod_ports", None)
    ports = (mod_ports(getattr(processor, "id", None)) or {}) if callable(mod_ports) else {}
    order = [info.get("symbol") for info in ports.get("cv_out", ())]
    if order:
        out.sort(key=lambda s: order.index(s.port) if getattr(s, "port", None) in order else len(order))
    return out


LOCAL_DESTINATION = "In this chain"
NEW_MODULATION_CHAIN = "New modulation chain..."


def _own_chain(chain_manager, zctrl):
    """The chain of a controller's processor, if modulators may go into it (an instrument chain: a
    local modulator; a modulation chain); None"""
    proc = getattr(zctrl, "processor", None)
    chain = getattr(proc, "chain", None)
    if chain is None:
        chain = getattr(chain_manager, "chains", {}).get(getattr(proc, "chain_id", None))
    try:
        return chain if chain is not None and chain.takes_modulators() else None
    except AttributeError:
        return None


def modulator_destinations(chain_manager, zctrl=None):
    """Where the detail view's "Add Modulator" puts the new modulator: [(label, chain_id)] in the
    order a choice shows them, chain_id None for a new modulation chain. A single entry: nothing to
    ask. The rule (this is the one place for it; docs/modulation.md "Local modulators"):

    - the controller's own chain ("In this chain": an instrument chain's local modulator, or the
      modulation chain of a modulator's controller) first, the default; without modulation chains
      (other than it) it is the only entry: no question (a local modulator moves to a modulation
      chain later, processor options "Move to modulation chain...");
    - then the modulation chains, the current one first (chains of the same title with their
      modulators), then "New modulation chain...";
    - a controller without such a chain (Main, a mixbus, a chainless processor): no modulation
      chain: a new one; exactly one: that one; several: the choice."""
    if chain_manager is None:
        return [("New modulation chain", None)]
    own = _own_chain(chain_manager, zctrl) if zctrl is not None else None
    own_id = own.chain_id if own is not None else None
    ids = [i for i in chain_manager.get_modulation_chain_ids() if i != own_id]
    if own is not None and not ids:
        return [(LOCAL_DESTINATION, own_id)]
    if own is None and not ids:
        return [("New modulation chain", None)]
    names = chain_names(chain_manager)
    if own is None and len(ids) == 1:
        return [(names.get(ids[0], f"Chain {ids[0]}"), ids[0])]
    current = chain_manager.get_current_modulation_chain_id()
    if current in ids:
        ids.remove(current)
        ids.insert(0, current)
    titles = [names.get(i, f"Chain {i}") for i in ids]
    labels = []
    for i, title in zip(ids, titles):
        if titles.count(title) > 1:
            # chains of the same title ("Modulation"): told apart by their modulators
            title = f"{title} ({_modulator_names(chain_manager, i) or 'empty'})"
        labels.append(title)
    out = [(LOCAL_DESTINATION, own_id)] if own is not None else []
    return out + list(zip(labels, ids)) + [(NEW_MODULATION_CHAIN, None)]


def move_destinations(chain_manager, processor):
    """Where a modulator can move (processor options; docs/modulation.md "Moving a modulator"):
    [(label, chain_id)], chain_id None for a new modulation chain. A local modulator: the
    modulation chains (the current one first), then "New modulation chain..."; a modulation chain's
    modulator: the instrument chains that take local modulators, in chain order. [] for others."""
    if chain_manager is None or processor is None or getattr(processor, "type", None) != "Modulator" \
            or getattr(processor, "eng_code", None) == "MM":
        return []
    src = getattr(processor, "chain", None)
    if src is None:
        return []
    names = chain_names(chain_manager)
    if not src.is_modulation():
        ids = list(chain_manager.get_modulation_chain_ids())
        current = chain_manager.get_current_modulation_chain_id()
        if current in ids:
            ids.remove(current)
            ids.insert(0, current)
        titles = [names.get(i, f"Chain {i}") for i in ids]
        out = []
        for i, title in zip(ids, titles):
            if titles.count(title) > 1:
                title = f"{title} ({_modulator_names(chain_manager, i) or 'empty'})"
            out.append((title, i))
        return out + [(NEW_MODULATION_CHAIN, None)]
    return [(names.get(cid, f"Chain {cid}"), cid) for cid, chain in chain_manager.chains.items()
            if chain is not src and chain.takes_local_modulators()]


def _modulator_names(chain_manager, chain_id, most=3):
    chain = getattr(chain_manager, "chains", {}).get(chain_id)
    try:
        procs = chain.get_modulators()
    except AttributeError:
        return ""
    names = []
    for p in procs:
        try:
            names.append(p.get_name())
        except Exception:
            names.append(getattr(p, "name", "?"))
    return ", ".join(names[:most]) + (", ..." if len(names) > most else "")


def binding_refusal(manager, source, zctrl):
    """Why source can't be bound to zctrl ("" when it can)"""
    reason = unsupported_reason(zctrl)
    if reason:
        return reason
    refusal = getattr(manager, "binding_refusal", None)
    if refusal is None:
        return "needs the modulation renderer (zynmod)" if getattr(source, "native", False) else ""
    try:
        return refusal(source, zctrl) or ""
    except Exception as e:
        return str(e)


def provides_lanes(processor):
    """A processor whose engine offers modulation sources (its slot gets a "Lanes" page)"""
    engine = getattr(processor, "engine", None)
    return bool(getattr(engine, "provides_modulation_sources", False))


def target_choices(processors, manager=None, source=None):
    """[(processor, [zctrl])]: each processor's controllers that take modulation, in screen order
    (no repeats), for "bind to..."; with the manager its CV inputs too (while the renderer runs);
    with a source only the targets it can be bound to (a CV output: CV inputs, and controllers of
    jalvs with an automation ring)"""
    out = []
    for proc in processors or ():
        zctrls = []
        if manager is not None and hasattr(manager, "cv_targets_of"):
            for z in manager.cv_targets_of(proc):
                if source is None or can_bind(manager, source, z):
                    zctrls.append(z)
        if manager is not None and hasattr(manager, "mpe_targets_of"):
            for z in manager.mpe_targets_of(proc):
                if source is None or can_bind(manager, source, z):
                    zctrls.append(z)
        if source is not None and getattr(source, "native", False) and manager is None:
            continue
        seen = set()
        try:
            screens = proc.get_ctrl_screens()
        except Exception:
            continue
        for title in screens:
            try:
                screen = proc.get_ctrl_screen(title)
            except Exception:
                continue
            for z in screen:
                if z is None or id(z) in seen:
                    continue
                seen.add(id(z))
                try:
                    if z.supports_modulation() and (source is None or manager is None or can_bind(manager, source, z)):
                        zctrls.append(z)
                except Exception:
                    pass
        if zctrls:
            out.append((proc, zctrls))
    return out


def source_name(manager, source_id):
    source = manager.get_source(source_id) if manager is not None else None
    if source is not None:
        return source.name
    # a dormant binding: its source is away (an engine restarting, a preset changed); named with
    # its processor's label while that is there ("AMS LFO 2: Sine (away)")
    parts = str(source_id).split(":", 2)
    if len(parts) == 3 and parts[0] in ("proc", "zm"):
        label = None
        labels = getattr(manager, "processor_labels", None)
        if callable(labels):
            try:
                label = labels().get(int(parts[1]))
            except Exception:
                label = None
        if label:
            return f"{label}: {parts[2]} (away)"
        if parts[0] == "proc":
            return f"{parts[2]} (away)"
    return f"{source_id} (away)"


def depth_text(depth):
    return f"{depth:+.2f}"


# ------------------------------------------------------------------------------
# One controller's modulation (the detail view)
# ------------------------------------------------------------------------------

class ControllerModulation:
    """A controller's bindings for a UI: supported / reason, bindings (in the manager's order),
    add, depth, mode, remove, new LFO. Bindings are addressed by index into bindings()."""

    def __init__(self, manager, zctrl):
        self.manager = manager
        self.zctrl = zctrl

    @property
    def supported(self):
        return self.manager is not None and not unsupported_reason(self.zctrl)

    @property
    def reason(self):
        if self.manager is None:
            return "Modulation isn't available."
        return unsupported_reason(self.zctrl)

    def bindings(self):
        if self.manager is None or self.zctrl is None:
            return []
        return self.manager.get_bindings(self.zctrl)

    def binding(self, i):
        b = self.bindings()
        return b[i] if 0 <= i < len(b) else None

    def infos(self, tracker=None):
        """The bindings as a list shows them: source (id, name, present, kind, bipolar, value),
        depth, depthText, mode, curve"""
        out = []
        for b in self.bindings():
            source = self.manager.get_source(b.source_id)
            value = tracker.latest(b.source_id) if tracker is not None else None
            out.append({"source": b.source_id, "name": source_name(self.manager, b.source_id),
                        "present": source is not None, "kind": source.kind if source is not None else "",
                        "bipolar": bool(source.bipolar) if source is not None else True,
                        "value": value, "depth": b.depth, "depthText": depth_text(b.depth),
                        "mode": b.mode, "curve": b.curve})
        return out

    def bound_sources(self):
        return {b.source_id for b in self.bindings()}

    def add(self, source_id, depth=DEFAULT_DEPTH, mode="modulate"):
        """Bind a source (an existing binding of the same source: its depth and mode kept, unless
        given again here). The binding, or None (not supported)"""
        if not self.supported:
            return None
        return self.manager.add_binding(source_id, self.zctrl, depth=depth, mode=mode)

    def set_depth(self, i, depth):
        b = self.binding(i)
        if b is None:
            return None
        set_depth = getattr(self.manager, "set_binding_depth", None)
        if set_depth is not None:
            return set_depth(b, depth)
        with self.manager.lock:
            b.depth = max(-1.0, min(1.0, float(depth)))
        return b.depth

    def nudge_depth(self, i, steps):
        b = self.binding(i)
        if b is None:
            return None
        return self.set_depth(i, round(b.depth + steps * DEPTH_STEP, 4))

    def set_mode(self, i, mode):
        b = self.binding(i)
        if b is None or b.mode == mode:
            return b
        index = self.manager.bindings.index(b)
        nb = self.manager.add_binding(b.source_id, self.zctrl, b.depth, mode, b.curve, b.lo, b.hi)
        if nb is not None:
            # keep its place in the list
            with self.manager.lock:
                bindings = [x for x in self.manager.bindings if x is not nb]
                bindings.insert(min(index, len(bindings)), nb)
                self.manager._set_bindings(tuple(bindings))
        return nb

    def toggle_mode(self, i):
        b = self.binding(i)
        if b is None:
            return None
        return self.set_mode(i, "set" if b.mode == "modulate" else "modulate")

    def remove(self, i):
        b = self.binding(i)
        if b is not None:
            self.manager.remove_binding(b)
        return b

    def new_lfo(self, rate=1.0, shape="sine", depth=DEFAULT_DEPTH):
        """A new ZM LFO bound to the controller, where "Add Modulator" puts it by default: in the
        controller's instrument chain (a local modulator), else in the current modulation chain (a
        new one without): (source id, binding); (None, None) when it can't be made"""
        if not self.supported:
            return None, None
        chain = getattr(getattr(self.zctrl, "processor", None), "chain", None)
        try:
            chain_id = chain.chain_id if chain is not None and chain.takes_local_modulators() else None
        except AttributeError:
            chain_id = None
        proc = self.manager.add_modulator("LFO", chain_id=chain_id, params={"rate": rate, "shape": shape})
        sources = getattr(proc, "zm_sources", None)
        if not sources:
            return None, None
        sid = sources[0].id
        return sid, self.add(sid, depth)

    def fraction(self):
        return gd.cell_fraction(self.zctrl)

    def effective_fraction(self):
        """The effective value's position while modulated, else -1"""
        return indicator(self.manager, self.zctrl)[1]


# ------------------------------------------------------------------------------
# Learn modulation: target, then source (or source, then target)
# ------------------------------------------------------------------------------

LEARN_IDLE = "idle"
LEARN_TARGET = "target"     # waiting for the target controller (touch or select)
LEARN_SOURCE = "source"     # the target chosen: waiting for a source (moving, picked, a MIDI CC)


class LearnModulation:
    """The learn modulation mode.

    start(): wait for a target (set_target: a controller touched, selected or turned), then for a
    source: pick_source(id) from a list, midi_cc() (a MIDI CC moved: a CC source), or poll() picks
    a moving source by itself: when the history is first ready, the one moving source if exactly
    one moves; later the one source that started moving (exactly one). start(target=z) begins at
    the source; start(source_id=s) at the target (a lane's "bind to..."), and a target then binds.
    A binding ends the mode and calls on_bound(binding, zctrl) (the UI opens the detail view to
    adjust the depth). Depth: `depth` (DEFAULT_DEPTH)."""

    def __init__(self, manager, tracker=None, depth=DEFAULT_DEPTH, on_bound=None, on_change=None):
        self.manager = manager
        self.tracker = tracker if tracker is not None else SourceTracker(manager)
        self.depth = depth
        self.on_bound = on_bound
        self.on_change = on_change
        self.state = LEARN_IDLE
        self.target = None
        self.source_id = None
        self.chain_id = None
        self.message = ""
        self.baseline = None        # sources moving when the source stage got its history

    @property
    def active(self):
        return self.state != LEARN_IDLE

    def _changed(self):
        if self.on_change is not None:
            try:
                self.on_change()
            except Exception as e:
                logging.exception(f"learn modulation listener: {e}")

    def start(self, target=None, source_id=None, chain_id=None):
        self.target = None
        self.source_id = source_id
        self.chain_id = chain_id
        self.message = ""
        self.baseline = None
        self.state = LEARN_TARGET
        if target is not None:
            if not self.set_target(target):
                self.state = LEARN_TARGET
        self._changed()
        return self.state

    def stop(self):
        if self.state != LEARN_IDLE:
            self.state = LEARN_IDLE
            self.target = None
            self.source_id = None
            self.baseline = None
            self._changed()

    def set_target(self, zctrl):
        """The target controller (in the target stage). With a source given (reverse): binds.
        False when it can't be modulated (message says why)"""
        if self.state != LEARN_TARGET or zctrl is None:
            return False
        reason = unsupported_reason(zctrl)
        if reason:
            self.message = reason
            self._changed()
            return False
        self.target = zctrl
        self.message = ""
        if self.source_id is not None:
            return self._bind(self.source_id) is not None
        self.state = LEARN_SOURCE
        self.baseline = None
        if self.chain_id is None:
            proc = getattr(zctrl, "processor", None)
            self.chain_id = getattr(proc, "chain_id", None)
        self._changed()
        return True

    def pick_source(self, source_id):
        if self.state != LEARN_SOURCE or self.target is None:
            return None
        return self._bind(source_id)

    def midi_cc(self, chan, cc, val=None, device=None):
        """A MIDI CC moved while waiting for a source: a ZM MIDI CC modulator of that CC and
        channel (any device; an existing one, else a new one in the current modulation chain) bound"""
        if self.state != LEARN_SOURCE or self.target is None or cc >= 120:
            return None
        sid = self.manager.midi_cc_source(cc, chan, device)
        if sid is None:
            self.message = "Can't make a MIDI CC modulator"
            self._changed()
            return None
        source = self.manager.get_source(sid)
        model = getattr(source, "model", None)
        if model is not None and val is not None:
            model.control(val)
        return self._bind(sid)

    def candidates(self):
        """The moving sources (the list highlights them)"""
        return self._bindable(self.tracker.moving())

    def _bindable(self, ids):
        """The source ids the target can take (the manager's binding_refusal, docs/zynmod.md)"""
        if self.target is None or self.manager is None:
            return set(ids)
        out = set()
        for sid in ids:
            source = self.manager.get_source(sid)
            if source is None or can_bind(self.manager, source, self.target):
                out.add(sid)
        return out

    def poll(self, now=None, sample=True):
        """At the UI's tick: sample the sources, auto-pick a moving one in the source stage. The
        binding made, or None"""
        if sample:
            self.tracker.sample(now)
        if self.state != LEARN_SOURCE or not self.tracker.ready:
            return None
        moving = self._bindable(self.tracker.moving())
        if self.baseline is None:
            self.baseline = set(moving)
            if len(moving) == 1:
                return self._bind(next(iter(moving)))
            return None
        # sources that stopped moving may start again: they count then
        self.baseline &= moving
        new = moving - self.baseline
        if len(new) == 1:
            return self._bind(next(iter(new)))
        return None

    def _bind(self, source_id):
        zctrl = self.target
        binding = self.manager.add_binding(source_id, zctrl, depth=self.depth) if zctrl is not None else None
        if binding is None:
            self.message = unsupported_reason(zctrl) or getattr(self.manager, "last_refusal", "") or "Can't bind"
            self._changed()
            return None
        self.state = LEARN_IDLE
        self.target = None
        self.source_id = None
        self.baseline = None
        self._changed()
        if self.on_bound is not None:
            self.on_bound(binding, zctrl)
        return binding

    def text(self, source_name_of=None):
        """The learn banner's text"""
        if self.state == LEARN_TARGET:
            if self.source_id is not None:
                name = source_name_of(self.source_id) if source_name_of else self.source_id
                text = f"Bind {name}: touch a control"
            else:
                text = "Modulation learn: touch a control"
        elif self.state == LEARN_SOURCE:
            text = f"Modulate {getattr(self.target, 'name', '')}: move a source or pick one"
        else:
            return ""
        return f"{text}  ({self.message})" if self.message else text
