# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# The modulation graph: the bindings of the modulation manager as nodes and edges, for the views
# (the Qt modulation matrix, the chain pane's modulations; later the chain manager's modulation
# layer). UI independent (no Qt, no Tk), as zynthian_chain_graph.
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""The modulation graph (docs/modulation.md "The binding model"; design: zynthian-stuff
research/2026-12-19-modulation-chains-and-graph-design.md §2.1).

- **Sources**, grouped by chain and processor: the modulation chains first (their modulators'
  outputs: ZM, plugin CV outputs, Lua Sources' lanes), then the source processors of the other
  chains (lanes, CV outputs), then the external ones (no processor, or one that is gone). A
  binding's source that isn't registered (dormant) is a node too, `present` False.
- **Targets**, grouped by chain, then processor: the bound controllers and CV inputs.
- **Edges**, one per binding: depth, effective depth (× its modulation chain's amount), mode,
  curve, range, and from the manager's binding_path(): `path` (renderer-cv, renderer-ring,
  renderer-param: a ZM modulator's controller inside the renderer, tick),
  `latency` (exact, +P, tick; "" refused), plus `state`: active, dormant (its source or target
  away), held (its modulation chain holds), refused (with the manager's reason).

build_mod_graph() makes one from the manager's current state; rebuild it when the manager's
`generation` moved (its change signal), read the live values (source values, depths) at the
view's poll. On top of it:

- matrix_rows(graph, by, chain_id): the matrix's rows (by target or by source, a chain filter);
- pane_entries(graph, processor_id): a processor's modulations for the chain pane;
- modulator_page(manager, chain_manager, source_id): the page that shows a source's modulator.
"""

from zyngine.zynthian_modulation import (PATH_CV, PATH_RING, PATH_PARAM, PATH_TICK, LATENCY_EXACT, LATENCY_PERIOD,
                                         LATENCY_TICK, CV_PREFIX, is_cv_symbol, is_mpe_symbol, processor_labels)

# Edge states
STATE_ACTIVE = "active"
STATE_DORMANT = "dormant"
STATE_HELD = "held"
STATE_REFUSED = "refused"

# Source groups, in this order
GROUP_MODULATION = "modulation"     # a modulation chain's sources
GROUP_INSTRUMENT = "instrument"     # another chain's source processors (lanes, CV outputs)
GROUP_EXTERNAL = "external"         # no chain (no processor, or one that is gone)
SOURCE_GROUP_ORDER = (GROUP_MODULATION, GROUP_INSTRUMENT, GROUP_EXTERNAL)

# The matrix's groupings
BY_TARGET = "target"
BY_SOURCE = "source"

# The chain pane: more modulations than this under a processor collapse to one entry with the count
PANE_MAX_ENTRIES = 3

# The page a modulator's entry opens
PAGE_CONTROLS = "controls"
PAGE_LANES = "lanes"

__all__ = ["build_mod_graph", "matrix_rows", "source_key", "pair_title", "pane_entries", "modulator_page", "ModGraph",
           "SourceNode", "TargetNode", "Edge", "PATH_CV", "PATH_RING", "PATH_PARAM", "PATH_TICK", "LATENCY_EXACT",
           "LATENCY_PERIOD",
           "LATENCY_TICK"]


class SourceNode:
    """A source: id, name, kind, bipolar, present (registered), its processor (proc_id, proc_name;
    None: none) and chain (chain_id, chain_name), group (GROUP_*), voices (a per-voice source of a
    per-note chain: its voices; 0: mono)"""

    def __init__(self, sid, name, kind="", bipolar=True, present=True, proc=None, chain=None, group=GROUP_EXTERNAL,
                 chain_name="", output="", proc_name=None):
        self.id = sid
        self.name = name
        self.kind = kind
        self.bipolar = bipolar
        self.present = present
        self.proc = proc
        self.proc_id = getattr(proc, "id", None)
        # (proc_name: its unambiguous label, processor_labels: "AMS LFO 2")
        self.proc_name = (proc_name or _proc_name(proc)) if proc is not None else ""
        self.chain_id = getattr(chain, "chain_id", None)
        self.chain_name = chain_name
        self.group = group
        self.output = output
        self.voices = 0

    @property
    def label(self):
        """The name with its processor where the name alone says little (a plugin's CV output
        "Sine": "AMS LFO: Sine"); dormant ones "(away)" """
        name = self.name
        if self.proc_name and self.kind in ("cv", "ctl_out") and not name.startswith(self.proc_name):
            name = f"{self.proc_name}: {name}"
        if self.voices:
            name = f"{name} \u00d7{self.voices}"
        return name if self.present else f"{name} (away)"

    def __repr__(self):
        return f"<SourceNode {self.id} {self.group} chain={self.chain_id}>"


class TargetNode:
    """A bound target: key (proc_id, symbol), name, cv (a CV input), zctrl (None: away), its
    processor and chain; off: a per-voice target whose destination in the synth is "Off" (its
    MPE routing, docs/modulation.md "The synth's MPE routing": shown greyed, still bound)"""

    def __init__(self, key, name, zctrl=None, proc=None, chain=None, chain_name="", proc_name=None):
        self.key = key
        self.proc_id, self.symbol = key
        self.name = name
        self.zctrl = zctrl
        self.cv = is_cv_symbol(self.symbol)
        self.off = bool(getattr(zctrl, "mpe_off", False)) if zctrl is not None else False
        self.proc = proc
        self.proc_name = (proc_name or _proc_name(proc)) if proc is not None else f"Processor {self.proc_id}"
        self.chain_id = getattr(proc, "chain_id", None)
        self.chain = chain
        self.chain_name = chain_name

    @property
    def label(self):
        return self.name if self.zctrl is not None else f"{self.name} (away)"

    def __repr__(self):
        return f"<TargetNode {self.key}>"


class Edge:
    """A binding: source (SourceNode), target (TargetNode), binding (the manager's), depth,
    effective (depth x amount; None while held), mode, curve, lo, hi, path, latency, state,
    reason"""

    def __init__(self, binding, source, target, path, latency, state, reason, effective):
        self.binding = binding
        self.source = source
        self.target = target
        self.mode = binding.mode
        self.curve = binding.curve
        self.lo = binding.lo
        self.hi = binding.hi
        self.path = path
        self.latency = latency
        self.state = state
        self.reason = reason
        self.effective = effective

    @property
    def depth(self):
        return self.binding.depth

    @property
    def key(self):
        return self.source.id, self.target.proc_id, self.target.symbol

    def __repr__(self):
        return f"<Edge {self.source.id} -> {self.target.key} {self.state} {self.path} {self.latency}>"


class ModGraph:
    """sources (SourceNodes, in group order), targets (TargetNodes, in chain order), edges (in the
    manager's order), chains (chain_id => (name, is modulation), in the chain manager's order),
    generation (the manager's at build time)"""

    def __init__(self):
        self.sources = []
        self.targets = []
        self.edges = []
        self.chains = {}
        self.generation = None

    def source(self, sid):
        return next((s for s in self.sources if s.id == sid), None)

    def target(self, key):
        return next((t for t in self.targets if t.key == tuple(key)), None)

    def edges_of_source(self, sid):
        return [e for e in self.edges if e.source.id == sid]

    def edges_of_target(self, key):
        key = tuple(key)
        return [e for e in self.edges if e.target.key == key]

    def edges_of_processor(self, proc_id):
        """The edges into a processor's controllers and CV inputs"""
        return [e for e in self.edges if e.target.proc_id == proc_id]

    def edges_of_chain(self, chain_id):
        """The edges with an end in the chain (a target in it, or a source owned by it)"""
        return [e for e in self.edges if chain_id in (e.target.chain_id, e.source.chain_id)]


# ------------------------------------------------------------------------------
# Building
# ------------------------------------------------------------------------------

def _proc_name(proc):
    for getter in ("get_name",):
        try:
            name = getattr(proc, getter)()
            if name:
                return name
        except Exception:
            pass
    return getattr(proc, "name", "") or f"Processor {getattr(proc, 'id', '?')}"


def chain_title(chain):
    name = ""
    for getter in ("get_title", "get_name"):
        try:
            name = getattr(chain, getter)() or ""
        except Exception:
            pass
        if name:
            break
    return name or f"Chain {getattr(chain, 'chain_id', '?')}"


def _is_modulation(chain):
    try:
        return bool(chain.is_modulation())
    except AttributeError:
        return False


def _chains(chain_manager):
    try:
        return list(chain_manager.chains.values())
    except AttributeError:
        return []


def _processors(chain_manager):
    try:
        return chain_manager.processors
    except AttributeError:
        return {}


def _chain_of(proc, chains_by_id):
    chain = getattr(proc, "chain", None)
    if chain is not None and getattr(chain, "chain_id", None) in chains_by_id:
        return chain
    return chains_by_id.get(getattr(proc, "chain_id", None))


def _proc_order(chain):
    """A chain's processors in display order"""
    try:
        return chain.get_processors()
    except Exception:
        return []


def _source_proc(manager, source, sid, processors):
    """The processor that owns a source (its owner, a CV output's processor; for an absent one the
    processor its id names: "proc:<id>:...", "zm:<id>:..."), None"""
    if source is not None:
        proc = getattr(source, "owner", None)
        if proc is None and hasattr(source, "proc"):
            proc = processors.get(getattr(source, "proc"))
        return proc
    parts = str(sid).split(":", 2)
    if len(parts) == 3 and parts[0] in ("proc", "zm"):
        try:
            return processors.get(int(parts[1]))
        except ValueError:
            return None
    return None


def _source_node(manager, sid, processors, chains_by_id, labels=None):
    source = manager.sources.get(sid)
    proc = _source_proc(manager, source, sid, processors)
    chain = _chain_of(proc, chains_by_id) if proc is not None else None
    if chain is None:
        group = GROUP_EXTERNAL
    elif _is_modulation(chain):
        group = GROUP_MODULATION
    else:
        group = GROUP_INSTRUMENT
    if source is not None:
        name, kind, bipolar = source.name, getattr(source, "kind", ""), bool(source.bipolar)
        output = getattr(source, "output", "") or getattr(source, "port", "") or ""
    else:
        parts = str(sid).split(":", 2)
        name = parts[2] if len(parts) == 3 else str(sid)
        if proc is not None and len(parts) == 3:
            name = f"{(labels or {}).get(getattr(proc, 'id', None)) or _proc_name(proc)}: {name}"
        kind, bipolar, output = "", True, ""
    node = SourceNode(sid, name, kind, bipolar, source is not None, proc if chain is not None else None, chain, group,
                      chain_title(chain) if chain is not None else "", output,
                      (labels or {}).get(getattr(proc, "id", None)) if proc is not None else None)
    # (a per-note chain's per-voice modulator: its voices, docs/zynmod.md "Per-note modulation")
    try:
        if source is not None and proc is not None and manager.is_poly_source(source):
            node.voices = int(manager.processor_voices(proc))
    except AttributeError:
        pass
    return node


def _target_name(zctrl, symbol):
    if zctrl is not None:
        return getattr(zctrl, "name", None) or symbol
    return symbol[len(CV_PREFIX):] if is_cv_symbol(symbol) else symbol


def _edge_state(manager, binding, source, zctrl, latency, reason):
    """(state, reason) of a binding"""
    if source is None:
        return STATE_DORMANT, "its source is away"
    if zctrl is None:
        return STATE_DORMANT, "its target is away"
    if not latency:
        return STATE_REFUSED, reason
    held = getattr(manager, "is_held", None)
    if callable(held) and held(binding):
        strip = manager.source_strip(source) if hasattr(manager, "source_strip") else None
        chain = getattr(strip, "chain", None)
        name = chain_title(chain) if chain is not None else "its modulation chain"
        return STATE_HELD, f"{name} holds"
    return STATE_ACTIVE, reason


def _ctrl_rank(proc, symbol):
    """A controller's place in its processor (its controllers' order; CV inputs after them)"""
    if is_cv_symbol(symbol):
        return (1, symbol)
    keys = list(getattr(proc, "controllers_dict", {}) or {})
    return (0, keys.index(symbol) if symbol in keys else len(keys))


def build_mod_graph(manager, chain_manager):
    """The modulation graph of the manager's bindings and sources (a ModGraph)"""
    g = ModGraph()
    if manager is None:
        return g
    refresh = getattr(manager, "refresh_source_names", None)
    if refresh is not None:
        refresh()   # the sources' names after the processors' labels ("AMS LFO 2: Sine")
    with manager.lock:
        bindings = list(manager.bindings)
        source_ids = list(manager.sources)
        g.generation = getattr(manager, "generation", None)
    chains = _chains(chain_manager)
    chains_by_id = {c.chain_id: c for c in chains}
    chain_order = {c.chain_id: i for i, c in enumerate(chains)}
    g.chains = {c.chain_id: (chain_title(c), _is_modulation(c)) for c in chains}
    processors = _processors(chain_manager)
    # processors of the same name told apart ("AMS LFO", "AMS LFO 2"): the sources' names have them
    labels = processor_labels(processors)
    proc_order = {}
    for c in chains:
        for i, p in enumerate(_proc_order(c)):
            proc_order[id(p)] = i

    # Sources: the registered ones (port sources only while the renderer runs, as the pickers),
    # and those of the bindings
    running = manager.renderer_running() if hasattr(manager, "renderer_running") else False
    nodes = {}
    for sid in source_ids:
        s = manager.sources.get(sid)
        if s is None or (getattr(s, "native", False) and not (running and getattr(s, "kind", "") == "cv")):
            continue
        nodes[sid] = _source_node(manager, sid, processors, chains_by_id, labels)
    for b in bindings:
        if b.source_id not in nodes:
            nodes[b.source_id] = _source_node(manager, b.source_id, processors, chains_by_id, labels)
    lane_order = {}
    for node in nodes.values():
        source = manager.sources.get(node.id)
        outputs = list(getattr(getattr(node.proc, "zm_model", None), "outputs", ()))
        out = getattr(source, "output", None)
        lane_order[node.id] = outputs.index(out) if out in outputs else len(outputs)

    def _order(n):
        return (SOURCE_GROUP_ORDER.index(n.group), chain_order.get(n.chain_id, 999),
                proc_order.get(id(n.proc), 999) if n.proc is not None else 0, lane_order.get(n.id, 0), _id_key(n.id))
    g.sources = sorted(nodes.values(), key=_order)

    # Targets and edges
    targets = {}
    for b in bindings:
        key = (b.proc_id, b.symbol)
        zctrl = manager._resolve(b.proc_id, b.symbol)
        if key not in targets:
            proc = processors.get(b.proc_id) or getattr(zctrl, "processor", None)
            chain = _chain_of(proc, chains_by_id) if proc is not None else None
            targets[key] = TargetNode(key, _target_name(zctrl, b.symbol), zctrl, proc, chain,
                                      chain_title(chain) if chain is not None else "",
                                      labels.get(getattr(proc, "id", None)) if proc is not None else None)
        target = targets[key]
        source = manager.sources.get(b.source_id)
        path, latency, reason = manager.binding_path(b)
        state, reason = _edge_state(manager, b, source, zctrl, latency, reason)
        effective = manager.effective_depth(b) if source is not None and hasattr(manager, "effective_depth") else b.depth
        g.edges.append(Edge(b, nodes[b.source_id], target, path, latency, state, reason, effective))

    def target_key(t):
        return (chain_order.get(t.chain_id, 999), proc_order.get(id(t.proc), 999), t.proc_id or 0,
                _ctrl_rank(t.proc, t.symbol))
    g.targets = sorted(targets.values(), key=target_key)
    return g


def _id_key(sid):
    parts = str(sid).split(":", 2)
    if len(parts) == 3:
        try:
            return (parts[0], int(parts[1]), parts[2])
        except ValueError:
            pass
    return (str(sid), 0, "")


# ------------------------------------------------------------------------------
# The matrix (docs/modulation.md "The modulation matrix")
# ------------------------------------------------------------------------------

def _row(kind, title="", level=0, **kw):
    row = {"kind": kind, "title": title, "level": level, "edge": -1, "item": None, "chainId": None,
           "procId": None, "modulation": False}
    row.update(kw)
    return row


def source_key(source):
    """A source's processor end (the modulation layer's bundles, a pair filter): its processor's
    id, or "src:<id>" for a source without one"""
    return source.proc_id if source.proc_id is not None else f"src:{source.id}"


def pair_title(graph, pair):
    """A pair filter's title, "LFO 1 → JC303" (None: "")"""
    if not pair:
        return ""
    e = next((e for e in graph.edges if (source_key(e.source), e.target.proc_id) == tuple(pair)), None)
    if e is None:
        return "?"
    return f"{e.source.proc_name or e.source.label} → {e.target.proc_name}"


def matrix_rows(graph, by=BY_TARGET, chain_id=None, pair=None):
    """The matrix's rows, in order. Each row a dict: kind, title, level (indent), and

    - "chain": a chain's header (chainId, modulation);
    - "processor": a processor's header (chainId, procId);
    - "binding": an edge (edge: its index in graph.edges); the first of its item (a target by
      target, a source by source) carries the item's title and key (item), the others title "";
    - "item": a source without bindings (by source: "+" binds it), item its id.

    By target: the bound targets, grouped by chain and processor. By source: all sources (the
    unbound ones as "item" rows), grouped by chain and processor (modulation chains first, then
    the instrument chains' source processors, then external ones under the header "Other").
    chain_id: only the edges with an end in that chain (a target in it or a source of it); by
    source also the chain's own sources without bindings. pair (source key, target processor
    id; source_key()): only the edges from that source processor to that target processor (the
    modulation layer's tap on an edge), no unbound sources."""
    edges = graph.edges
    index = {id(e): i for i, e in enumerate(edges)}
    keep = (lambda e: True) if chain_id is None else (lambda e: chain_id in (e.target.chain_id, e.source.chain_id))
    if pair:
        pair = tuple(pair)
        in_chain = keep
        keep = lambda e: in_chain(e) and (source_key(e.source), e.target.proc_id) == pair  # noqa: E731
    rows = []
    if by == BY_SOURCE:
        last_chain, last_proc = object(), object()
        for s in graph.sources:
            sedges = [e for e in edges if e.source is s and keep(e)]
            if not sedges and (pair or (chain_id is not None and s.chain_id != chain_id)):
                continue
            if s.chain_id != last_chain:
                last_chain, last_proc = s.chain_id, object()
                if s.chain_id is None:
                    rows.append(_row("chain", "Other", 0))
                else:
                    name, modulation = graph.chains.get(s.chain_id, (s.chain_name, False))
                    rows.append(_row("chain", name, 0, chainId=s.chain_id, modulation=modulation))
            if s.proc_id != last_proc:
                last_proc = s.proc_id
                if s.proc_id is not None:
                    rows.append(_row("processor", s.proc_name, 1, chainId=s.chain_id, procId=s.proc_id))
            if not sedges:
                rows.append(_row("item", s.label, 2, item=s.id, chainId=s.chain_id, procId=s.proc_id))
            for i, e in enumerate(sedges):
                rows.append(_row("binding", s.label if i == 0 else "", 2, edge=index[id(e)], item=s.id,
                                 chainId=s.chain_id, procId=s.proc_id))
        return rows
    last_chain, last_proc = object(), object()
    for t in graph.targets:
        tedges = [e for e in edges if e.target is t and keep(e)]
        if not tedges:
            continue
        if t.chain_id != last_chain:
            last_chain, last_proc = t.chain_id, object()
            name, modulation = graph.chains.get(t.chain_id, (t.chain_name or "Other", False))
            rows.append(_row("chain", name, 0, chainId=t.chain_id, modulation=modulation))
        if t.proc_id != last_proc:
            last_proc = t.proc_id
            rows.append(_row("processor", t.proc_name, 1, chainId=t.chain_id, procId=t.proc_id))
        for i, e in enumerate(tedges):
            rows.append(_row("binding", t.label if i == 0 else "", 2, edge=index[id(e)], item=list(t.key),
                             chainId=t.chain_id, procId=t.proc_id))
    return rows


def voice_badge(edge):
    """How a binding reads a per-voice source: "per voice" (a per-voice target), the reduction for a
    mono target ("last", "max", "sum", "mean"); "" for a mono source"""
    if not edge.source.voices:
        return ""
    if is_mpe_symbol(edge.target.symbol):
        return "per voice"
    return getattr(edge.binding, "reduce", "last")


def latency_badge(edge):
    """The matrix's latency badge: "exact", "+P", "tick", or "—" when refused"""
    return edge.latency or "—"


# ------------------------------------------------------------------------------
# The chain pane (docs/modulation.md "The chain pane")
# ------------------------------------------------------------------------------

def pane_entries(graph, proc_id, limit=PANE_MAX_ENTRIES):
    """A processor's modulations as the chain pane lists them under it: one entry per binding
    ("LFO 1 → Cutoff"), in the processor's controller order; more than limit collapse to one
    entry with the count. Each entry: title, state (as the edge's; a collapsed one: "active" if
    any is, else the first's), reason, sourceId (the modulator a tap opens; a collapsed entry:
    None, a tap opens the matrix filtered to the chain), count, edge (index into graph.edges, -1),
    off (its target drives nothing: a per-voice target whose destination in the synth is "Off")"""
    index = {id(e): i for i, e in enumerate(graph.edges)}
    order = {t.key: i for i, t in enumerate(graph.targets)}
    edges = sorted(graph.edges_of_processor(proc_id), key=lambda e: order.get(e.target.key, 0))
    if not edges:
        return []
    if len(edges) > limit:
        states = [e.state for e in edges]
        state = STATE_ACTIVE if STATE_ACTIVE in states else states[0]
        held = sum(1 for s in states if s != STATE_ACTIVE)
        return [{"title": f"{len(edges)} modulations", "state": state,
                 "reason": f"{held} not active" if held else "", "sourceId": None, "count": len(edges),
                 "edge": -1, "off": False}]
    out = []
    for e in edges:
        out.append({"title": f"{e.source.label} → {e.target.label}", "state": e.state, "reason": e.reason,
                    "sourceId": e.source.id, "count": 1, "edge": index[id(e)], "off": e.target.off})
    return out


def modulator_page(manager, chain_manager, source_id):
    """The page that shows a source's modulator: (chain_id, processor, page): the processor that
    owns it (a ZM modulator, a plugin with CV outputs, a Lua Source), page PAGE_LANES for the
    lanes of an engine that provides them besides its own controllers (a Lua Source, AT: its slot's
    "Lanes" page in the Grid layout), else PAGE_CONTROLS (its controller pages: a ZM modulator's
    are the modulator). None when it has no processor in a chain"""
    if manager is None:
        return None
    processors = _processors(chain_manager)
    chains_by_id = {c.chain_id: c for c in _chains(chain_manager)}
    proc = _source_proc(manager, manager.sources.get(source_id), source_id, processors)
    chain = _chain_of(proc, chains_by_id) if proc is not None else None
    if chain is None:
        return None
    lanes = bool(getattr(getattr(proc, "engine", None), "provides_modulation_sources", False)) \
        and not str(getattr(proc, "eng_code", "") or "").startswith("ZM")
    return chain.chain_id, proc, PAGE_LANES if lanes else PAGE_CONTROLS


def modulator_counts(graph, proc_id):
    """How many bindings a processor's sources have (the chain pane's subtitle of a modulator)"""
    return sum(1 for e in graph.edges if e.source.proc_id == proc_id)
