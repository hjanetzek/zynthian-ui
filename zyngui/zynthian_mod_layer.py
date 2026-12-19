# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# The chain manager's modulation layer: the modulation graph's edges bundled per source
# processor -> target processor, placed on the chain manager's grid of nodes (curves, stubs for
# ends out of view, badges, hit tests). UI independent (no Qt, no Tk): the views only draw.
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""The modulation layer of the chain manager (docs/modulation.md "The modulation layer"; design:
zynthian-stuff research/2026-12-19-modulation-chains-and-graph-design.md §2.3, step M4).

Three steps, each a plain function, so a view only draws what they return:

- **bundle_edges(graph)**: the ModGraph's edges (zynthian_mod_graph) bundled per source processor
  → target processor (a Bundle): how many controllers (the badge), the largest |depth| (the
  thickness), the worst latency of the bundle (the dash: exact solid, +P dashed, tick dotted), one
  state (refused before active before held before dormant), the colour key (the source's node kind,
  "modulation" for a modulation chain's or an external source) and the source whose value pulses;
- **node_positions(nodes)**: where each processor (and chain) sits in build_chain_graph's grid;
- **layout(bundles, nodes, metrics, viewport)**: an EdgeGeom per bundle: a cubic from the source
  node's side to the target node's side (ports spread along a side), an arrow into the target, a
  badge point; an end outside the viewport becomes a stub at the viewport's edge with the other
  end's name; bundles with both ends out of view are left out.

Then edge_at(geoms, x, y) / node_at(nodes, metrics, x, y) for taps, edges_of_node(geoms, pos) for
the selection's highlight and pulse(value, bipolar) for the live opacity.
"""

from zyngui import zynthian_mod_graph as mg
from zyngui.zynthian_chain_graph import node_kind
from zyngui.zynthian_mod_graph import source_key

# Latency styles, from best to worst (a bundle takes its worst)
DASH_SOLID = "solid"    # exact
DASH_DASH = "dash"      # +P
DASH_DOT = "dot"        # tick (and refused: "" latency)
_DASH_OF = {mg.LATENCY_EXACT: DASH_SOLID, mg.LATENCY_PERIOD: DASH_DASH, mg.LATENCY_TICK: DASH_DOT}
_DASH_RANK = (DASH_SOLID, DASH_DASH, DASH_DOT)

# Bundle states, the first that any of its edges has wins
STATE_ORDER = (mg.STATE_REFUSED, mg.STATE_ACTIVE, mg.STATE_HELD, mg.STATE_DORMANT)

# Colour keys (the view maps them to the theme): a node kind of chain_graph, or this
COLOR_MODULATION = "modulation"

# Sides of a node an edge attaches to
LEFT = "left"
RIGHT = "right"
TOP = "top"
BOTTOM = "bottom"

__all__ = ["bundle_edges", "node_positions", "layout", "edge_at", "node_at", "edges_of_node", "pulse",
           "Bundle", "Metrics", "DASH_SOLID", "DASH_DASH", "DASH_DOT"]


class Bundle:
    """The edges from one source processor (or a processor-less source) to one target processor.

    key (source key, target proc id), edges, count (distinct target controllers), weight (the
    largest |depth|, 0..1), latency (the worst), dash, state, reason (the first edge's of that
    state), color_key, source_proc / source_chain_id / source_name, target_proc / target_chain_id /
    target_name, target_chain (the chain object, for a fallback node), pulse_source (the id of the
    strongest active edge's source; None: nothing pulses), bipolar (that source's)"""

    def __init__(self, key, edges):
        self.key = key
        self.edges = edges
        first = edges[0]
        src, dst = first.source, first.target
        self.source_proc = src.proc
        self.source_proc_id = src.proc_id
        self.source_chain_id = src.chain_id
        self.source_name = src.proc_name or src.label
        self.target_proc = dst.proc
        self.target_proc_id = dst.proc_id
        self.target_chain_id = dst.chain_id
        self.target_chain = dst.chain
        self.target_name = dst.proc_name
        # a stub's label: the name and its chain (two chains may have a JC303 each)
        self.source_label = f"{self.source_name} ({src.chain_name})" if src.chain_name else self.source_name
        self.target_label = f"{self.target_name} ({dst.chain_name})" if dst.chain_name else self.target_name
        self.count = len({e.target.key for e in edges})
        self.weight = min(1.0, max(abs(_num(e.depth)) for e in edges))
        dashes = [_DASH_OF.get(e.latency, DASH_DOT) for e in edges]
        self.dash = max(dashes, key=_DASH_RANK.index)
        lat = [e.latency for e in edges if _DASH_OF.get(e.latency, DASH_DOT) == self.dash]
        self.latency = lat[0] if lat else ""
        states = [e.state for e in edges]
        self.state = next(s for s in STATE_ORDER if s in states) if any(s in STATE_ORDER for s in states) else states[0]
        self.reason = next((e.reason for e in edges if e.state == self.state and e.reason), "")
        if src.group == mg.GROUP_INSTRUMENT and src.proc is not None:
            self.color_key = _kind(src.proc) or COLOR_MODULATION
        else:
            self.color_key = COLOR_MODULATION
        active = [e for e in edges if e.state == mg.STATE_ACTIVE]
        strongest = max(active, key=lambda e: abs(_num(e.depth)), default=None)
        self.pulse_source = strongest.source.id if strongest is not None else None
        self.bipolar = bool(strongest.source.bipolar) if strongest is not None else True

    @property
    def title(self):
        return f"{self.source_name} → {self.target_name}"

    def __repr__(self):
        return f"<Bundle {self.key} x{self.count} {self.state} {self.dash}>"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _kind(proc):
    try:
        return node_kind({"proc": proc})
    except Exception:
        return ""


def bundle_edges(graph):
    """The graph's edges as Bundles, one per source processor → target processor, in the order of
    their first edge (the manager's)"""
    groups = {}
    for e in graph.edges:
        key = (source_key(e.source), e.target.proc_id)
        groups.setdefault(key, []).append(e)
    return [Bundle(k, v) for k, v in groups.items()]


# ------------------------------------------------------------------------------
# Positions on the chain manager's grid
# ------------------------------------------------------------------------------

class Metrics:
    """The chain manager's grid as drawn (ChainManagerMetrics.qml): block size, spacings, the first
    node's offset in its column; arrow, the arrowhead's length; margin, a stub's inset from the
    viewport's edge; label_h, a stub label's height (stubs on one side keep this apart)"""

    def __init__(self, block_w=132, block_h=60, h_spacing=8, v_spacing=14, node_x=4, node_y=4, arrow=None,
                 margin=None, label_h=None):
        self.block_w = float(block_w)
        self.block_h = float(block_h)
        self.h_spacing = float(h_spacing)
        self.v_spacing = float(v_spacing)
        self.node_x = float(node_x)
        self.node_y = float(node_y)
        self.arrow = float(arrow) if arrow is not None else max(6.0, round(self.block_h * 0.14))
        self.margin = float(margin) if margin is not None else max(4.0, self.h_spacing)
        self.label_h = float(label_h) if label_h is not None else max(14.0, round(self.block_h * 0.36))

    def as_tuple(self):
        return (self.block_w, self.block_h, self.h_spacing, self.v_spacing, self.node_x, self.node_y, self.arrow,
                self.margin, self.label_h)


def column_x(nodes, metrics):
    """Each column's left edge: columns are as wide as their widest row (parallel nodes), as
    ChainManagerScreen's Row of columns"""
    xs, x = [], 0.0
    for column in nodes:
        xs.append(x)
        cols = max([len(row) for row in column] + [1])
        x += cols * (metrics.block_w + metrics.h_spacing)
    return xs


def node_rect(nodes, metrics, pos, xs=None):
    """(x, y, w, h) of the node at pos [column, row, index], content coordinates"""
    c, r, i = pos
    xs = xs if xs is not None else column_x(nodes, metrics)
    return (xs[c] + metrics.node_x + i * (metrics.block_w + metrics.h_spacing),
            metrics.node_y + r * (metrics.block_h + metrics.v_spacing), metrics.block_w, metrics.block_h)


def node_positions(nodes):
    """{"proc": {id(processor): pos}, "chain": {chain_id: pos of its header}, "audio_out": {chain_id:
    pos}} of build_chain_graph's nodes"""
    procs, chains, outs = {}, {}, {}
    for c, column in enumerate(nodes):
        for r, row in enumerate(column):
            for i, n in enumerate(row):
                proc = n.get("proc")
                if proc == "chain_options":
                    chains.setdefault(n.get("chain_id"), (c, r, i))
                elif proc == "audio_out":
                    outs.setdefault(n.get("chain_id"), (c, r, i))
                elif not isinstance(proc, str) and proc is not None:
                    procs.setdefault(id(proc), (c, r, i))
    return {"proc": procs, "chain": chains, "audio_out": outs}


def _target_pos(b, pos):
    if b.target_proc is not None and id(b.target_proc) in pos["proc"]:
        return pos["proc"][id(b.target_proc)]
    # the chain's mixer (not a node): its audio output; anything else: the chain's header
    chain = b.target_chain
    if chain is not None and b.target_proc is not None and b.target_proc is getattr(chain, "zynmixer_proc", None) \
            and b.target_chain_id in pos["audio_out"]:
        return pos["audio_out"][b.target_chain_id]
    return pos["chain"].get(b.target_chain_id)


def _source_pos(b, pos):
    if b.source_proc is not None and id(b.source_proc) in pos["proc"]:
        return pos["proc"][id(b.source_proc)]
    if b.source_chain_id is not None:
        return pos["chain"].get(b.source_chain_id)
    return None     # an external source: a stub at its target


# ------------------------------------------------------------------------------
# Geometry
# ------------------------------------------------------------------------------

def _center(rect):
    x, y, w, h = rect
    return x + w / 2, y + h / 2


def _inside(pt, vp):
    if vp is None:
        return True
    x, y = pt
    vx, vy, vw, vh = vp
    return vx <= x <= vx + vw and vy <= y <= vy + vh


def _exit_point(a, b, rect):
    """Where the ray from a (inside rect) towards b leaves rect: (x, y, side)"""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    rx, ry, rw, rh = rect
    best = (float("inf"), None)
    if dx > 1e-9:
        best = min(best, ((rx + rw - ax) / dx, RIGHT), key=lambda t: t[0])
    elif dx < -1e-9:
        best = min(best, ((rx - ax) / dx, LEFT), key=lambda t: t[0])
    if dy > 1e-9:
        best = min(best, ((ry + rh - ay) / dy, BOTTOM), key=lambda t: t[0])
    elif dy < -1e-9:
        best = min(best, ((ry - ay) / dy, TOP), key=lambda t: t[0])
    t, side = best
    if side is None:
        return ax, ay, RIGHT
    t = max(0.0, t)
    x, y = ax + dx * t, ay + dy * t
    return min(max(x, rx), rx + rw), min(max(y, ry), ry + rh), side


def _spread(values, lo, hi, gap):
    """values (sorted positions along a side) moved apart to at least gap, kept within lo..hi"""
    out = []
    for v in values:
        v = max(lo, min(hi, v))
        if out and v < out[-1] + gap:
            v = out[-1] + gap
        out.append(v)
    # pushed past the end: back from the end
    for k in range(len(out) - 1, -1, -1):
        limit = hi if k == len(out) - 1 else out[k + 1] - gap
        if out[k] > limit:
            out[k] = max(lo, limit)
    return out


_OUT = {LEFT: (-1.0, 0.0), RIGHT: (1.0, 0.0), TOP: (0.0, -1.0), BOTTOM: (0.0, 1.0)}


def _bezier(p0, c1, c2, p3, t):
    u = 1 - t
    return (u * u * u * p0[0] + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t * t * t * p3[0],
            u * u * u * p0[1] + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t * t * t * p3[1])


def _sides(src_rect, dst_rect, src_col, dst_col):
    """The sides of the source and the target an edge leaves and enters: facing each other across
    columns, both right within one column (a loop)"""
    if src_col < dst_col:
        return RIGHT, LEFT
    if src_col > dst_col:
        return LEFT, RIGHT
    return RIGHT, RIGHT


def _side_towards(rect, other):
    """The left or right side of rect that faces the point other"""
    cx, _ = _center(rect)
    return RIGHT if other[0] >= cx else LEFT


def layout(bundles, nodes, metrics, viewport=None):
    """The bundles placed on the chain grid (nodes: build_chain_graph's). viewport (x, y, w, h,
    content coordinates; None: all visible). Returns a list of EdgeGeom dicts, the bundles' order:

    index (into bundles), title, src / dst ([c, r, i] or None), p0, c1, c2, p3 (the cubic), arrow
    (three points: the tip into the target, or at an outgoing stub), badge ((x, y), count > 1:
    the badge's place), stub (None, or {x, y, side, label, end: "source"/"target"}), count, weight,
    dash, state, reason, color, latency, sourceName, targetName.

    An end is in view when its node's centre is in the viewport; with one end out of view the edge
    goes from the other to a stub at the viewport's edge (inset by metrics.margin) towards it,
    labelled with its name and chain ("JC303 (Bass)"); the edges to or from one node out of view share its stub (its label on
    the first of them: the others' label ""); stubs along one side keep label_h apart. A source
    without a node (an external one) is a stub to the left of its target. Both ends out of view:
    left out."""
    pos = node_positions(nodes)
    xs = column_x(nodes, metrics)
    inset = None
    if viewport is not None:
        vx, vy, vw, vh = (float(v) for v in viewport)
        m = metrics.margin
        inset = (vx + m, vy + m, max(0.0, vw - 2 * m), max(0.0, vh - 2 * m))

    items = []
    for index, b in enumerate(bundles):
        sp, dp = _source_pos(b, pos), _target_pos(b, pos)
        if dp is None and sp is None:
            continue
        srect = node_rect(nodes, metrics, sp, xs) if sp is not None else None
        drect = node_rect(nodes, metrics, dp, xs) if dp is not None else None
        sin = srect is not None and _inside(_center(srect), viewport)
        din = drect is not None and _inside(_center(drect), viewport)
        item = {"index": index, "b": b, "src": sp, "dst": dp, "srect": srect, "drect": drect, "stub": None}
        if srect is not None and drect is not None and sin and din:
            item["sides"] = _sides(srect, drect, sp[0], dp[0])
        elif din and srect is None:
            # an external source: a stub left of the target
            x, y, w, h = drect
            sx = x - max(metrics.block_w * 0.6, 3 * metrics.h_spacing)
            if inset is not None:
                sx = max(inset[0], sx)
            item["stub"] = {"x": sx, "y": y + h / 2, "side": LEFT, "label": b.source_label, "end": "source"}
            item["sides"] = (None, LEFT)
        elif sin and drect is not None and not din:
            x, y, side = _exit_point(_center(srect), _center(drect), inset)
            item["stub"] = {"x": x, "y": y, "side": side, "label": b.target_label, "end": "target"}
            item["sides"] = (_side_towards(srect, (x, y)), None)
        elif din and srect is not None and not sin:
            x, y, side = _exit_point(_center(drect), _center(srect), inset)
            item["stub"] = {"x": x, "y": y, "side": side, "label": b.source_label, "end": "source"}
            item["sides"] = (None, _side_towards(drect, (x, y)))
        else:
            continue
        items.append(item)

    # One stub per node out of view: the edges to or from it meet there, the first carries the label
    shared = {}
    for it in items:
        st = it["stub"]
        if st is None:
            continue
        other = it["dst"] if st["end"] == "target" else it["src"]
        key = (st["end"], tuple(other) if other is not None else ("ext", it["index"]))
        first = shared.get(key)
        if first is None:
            shared[key] = st
        else:
            it["stub"] = st = first
    # Stubs along one side of the viewport kept apart (by their position along it)
    by_side = {}
    for st in shared.values():
        if inset is not None:
            by_side.setdefault(st["side"], []).append(st)
    for side, stubs in by_side.items():
        along = "y" if side in (LEFT, RIGHT) else "x"
        lo = inset[1] if along == "y" else inset[0]
        hi = lo + (inset[3] if along == "y" else inset[2])
        stubs.sort(key=lambda s: s[along])
        gap = metrics.label_h if along == "y" else metrics.block_w * 0.75
        for s, v in zip(stubs, _spread([s[along] for s in stubs], lo, hi, gap)):
            s[along] = v

    # Ports: the ends on one side of a node, spread along it in the order of their other ends
    ends = {}

    def other_point(it, which):
        if which == "src":
            if it["drect"] is not None and it["stub"] is None:
                return _center(it["drect"])
        elif it["srect"] is not None and it["stub"] is None:
            return _center(it["srect"])
        st = it["stub"]
        return (st["x"], st["y"]) if st is not None else (0.0, 0.0)

    for it in items:
        ss, ds = it["sides"]
        if ss is not None:
            ends.setdefault((tuple(it["src"]), ss), []).append((it, "src"))
        if ds is not None:
            ends.setdefault((tuple(it["dst"]), ds), []).append((it, "dst"))
    for (p, side), lst in ends.items():
        lst.sort(key=lambda e: (other_point(*e)[1], other_point(*e)[0], e[0]["index"], e[1] != "src"))
        rect = lst[0][0]["srect"] if lst[0][1] == "src" else lst[0][0]["drect"]
        x, y, w, h = rect
        n = len(lst)
        px = x + w if side == RIGHT else x
        for k, (it, which) in enumerate(lst):
            it["p0" if which == "src" else "p3"] = (px, y + h * (k + 1) / (n + 1))

    out = []
    labelled = set()
    for it in items:
        b = it["b"]
        st = it["stub"]
        ss, ds = it["sides"]
        if st is not None and st["end"] == "source":
            p0 = (st["x"], st["y"])
        else:
            p0 = it["p0"]
        if st is not None and st["end"] == "target":
            p3 = (st["x"], st["y"])
        else:
            p3 = it["p3"]
        k = max(abs(p3[0] - p0[0]) * 0.5, metrics.block_w * 0.3)
        if ss is not None:
            c1 = (p0[0] + _OUT[ss][0] * k, p0[1])
        else:
            c1 = p0
        if ds is not None:
            c2 = (p3[0] + _OUT[ds][0] * k, p3[1])
        else:
            c2 = p3
        a = metrics.arrow
        if ds is not None:
            d = -_OUT[ds][0]     # into the node
            arrow = [(p3[0] - d * a, p3[1] - a / 2), p3, (p3[0] - d * a, p3[1] + a / 2)]
        else:
            # an outgoing stub: the arrow at the stub, pointing out of view
            ox, oy = _OUT[st["side"]]
            arrow = [(p3[0] - ox * a - oy * a / 2, p3[1] - oy * a - ox * a / 2), p3,
                     (p3[0] - ox * a + oy * a / 2, p3[1] - oy * a + ox * a / 2)]
        badge = _bezier(p0, c1, c2, p3, 0.5)
        if st is not None:
            # (a shared stub: its label once, on its first edge)
            stub = dict(st, label=st["label"] if id(st) not in labelled else "")
            labelled.add(id(st))
        else:
            stub = None
        out.append({"index": it["index"], "title": b.title, "src": list(it["src"]) if it["src"] is not None else None,
                    "dst": list(it["dst"]) if it["dst"] is not None else None, "p0": p0, "c1": c1, "c2": c2,
                    "p3": p3, "arrow": arrow, "badge": badge, "stub": stub,
                    "count": b.count, "weight": b.weight, "dash": b.dash, "state": b.state, "reason": b.reason,
                    "color": b.color_key, "latency": b.latency, "sourceName": b.source_name,
                    "targetName": b.target_name})
    return out


# ------------------------------------------------------------------------------
# Taps, selection, live values
# ------------------------------------------------------------------------------

def _seg_dist2(p, a, b):
    ax, ay = a
    bx, by = b
    px, py = p
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    t = 0.0 if ll <= 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
    qx, qy = ax + t * dx - px, ay + t * dy - py
    return qx * qx + qy * qy


def edge_at(geoms, x, y, tolerance=12.0, samples=24):
    """The index (into geoms) of the edge nearest (x, y) within tolerance (its curve, its badge, its
    stub's label), else -1"""
    best, best_d = -1, tolerance * tolerance
    p = (float(x), float(y))
    for k, g in enumerate(geoms):
        pts = [_bezier(g["p0"], g["c1"], g["c2"], g["p3"], t / samples) for t in range(samples + 1)]
        d = min(_seg_dist2(p, pts[j], pts[j + 1]) for j in range(samples))
        st = g.get("stub")
        if st is not None:
            d = min(d, (st["x"] - p[0]) ** 2 + (st["y"] - p[1]) ** 2)
        if d < best_d:
            best, best_d = k, d
    return best


def node_at(nodes, metrics, x, y):
    """[c, r, i] of the node under (x, y), else None"""
    xs = column_x(nodes, metrics)
    for c, column in enumerate(nodes):
        for r, row in enumerate(column):
            for i, _ in enumerate(row):
                nx, ny, w, h = node_rect(nodes, metrics, (c, r, i), xs)
                if nx <= x <= nx + w and ny <= y <= ny + h:
                    return [c, r, i]
    return None


def edges_of_node(geoms, pos):
    """The indexes of the edges with an end at the node pos (its highlight)"""
    pos = list(pos) if pos is not None else None
    return [k for k, g in enumerate(geoms) if pos is not None and pos in (g["src"], g["dst"])]


def involved_nodes(bundles, nodes):
    """The positions of all nodes that are an end of a bundle (the layer dims the others)"""
    pos = node_positions(nodes)
    out = set()
    for b in bundles:
        for p in (_source_pos(b, pos), _target_pos(b, pos)):
            if p is not None:
                out.add(tuple(p))
    return out


def pulse(value, bipolar=True):
    """A source's value as 0..1 for the edge's opacity (bipolar -1..1 → 0..1); None: 0"""
    if value is None:
        return 0.0
    v = _num(value)
    if bipolar:
        v = (v + 1.0) / 2.0
    return max(0.0, min(1.0, v))
