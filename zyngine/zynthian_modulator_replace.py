# ******************************************************************************
# ZYNTHIAN PROJECT: replacing a modulator keeps its bindings
#
# docs/modulation.md "Replacing a modulator". A modulator processor (a ZM modulator, an LV2
# modulator, a Lua Sources processor as a modulator) replaced by another (chain edit's "Replace"):
# its bindings move to the new one instead of going with the old processor.
#
#   - its outputs' bindings: output for output, by name (a ZM output's name, a plugin port's
#     symbol, a lane's key; case ignored), the rest in their order (the main output to the main
#     output: an LFO's "out" to a MIDI note's "gate"); depth, mode, curve, range and reduction kept;
#   - the bindings onto its controllers (a cascade: an LFO on its rate): to the new modulator's
#     controller of the same symbol;
#   - the ZS3s' stored bindings follow (else a ZS3 would bring the old, dormant ones back).
#
# What can't move cleanly is reported before (plan_replace: the UI asks): a binding without a
# matching output or controller, one the new source can't drive (binding_refusal: a Python source
# onto a CV input, one writer per controller...) are dropped; a polarity change (a bipolar LFO to a
# unipolar envelope) keeps the binding and says what changes. The new processor gets a new id (the
# chain manager's replace adds it before it removes the old one): the bindings are remapped.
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

import logging

__all__ = ["ReplacePlan", "plan_replace", "apply_replace", "remap_zs3s", "is_modulator"]

SOURCE_PREFIXES = ("zm", "proc")


def is_modulator(processor):
    return getattr(processor, "type", None) == "Modulator" and getattr(processor, "eng_code", None) != "MM"


def _name(processor):
    return getattr(processor, "name", None) or getattr(processor, "eng_code", None) or f"#{getattr(processor, 'id', '?')}"


def _key(source_id):
    """A source's output key: "out", "gate" (ZM), a port symbol or a lane key ("proc:<id>:<key>")"""
    parts = str(source_id).split(":", 2)
    return parts[2].lower() if len(parts) == 3 else str(source_id).lower()


def _owned_id(source_id, proc_id):
    parts = str(source_id).split(":", 2)
    return len(parts) == 3 and parts[0] in SOURCE_PREFIXES and parts[1] == str(proc_id)


def _outputs(manager, processor):
    """A modulator's outputs as [(source id, source or None)], the main one first: its registered
    sources (a ZM modulator's in their order, a plugin's in port order), then source ids of its
    bindings whose source isn't registered (dormant: a CV output without the renderer)"""
    out = []
    try:
        from zyngui import zynthian_modulation_ui as mui
        sources = mui.modulator_outputs(manager, processor)
    except Exception as e:
        logging.debug(f"modulator outputs of {_name(processor)}: {e}")
        sources = []
    seen = set()
    for s in sources:
        out.append((s.id, s))
        seen.add(s.id)
    # the others it owns (control outputs, sources modulator_outputs leaves out)
    for sid, s in sorted(manager.sources.items()):
        if sid in seen:
            continue
        if getattr(s, "owner", None) is processor or _owned_id(sid, getattr(processor, "id", None)):
            out.append((sid, s))
            seen.add(sid)
    for b in manager.get_bindings():
        if b.source_id not in seen and _owned_id(b.source_id, getattr(processor, "id", None)):
            out.append((b.source_id, None))
            seen.add(b.source_id)
    return out


def match_outputs(old, new):
    """{old source id: new source id} for [(id, source)] lists (main first): the same key (a ZM
    output's name, a port symbol, a lane key), then the rest in their order"""
    mapping = {}
    new_by_key = {}
    for sid, _ in new:
        new_by_key.setdefault(_key(sid), sid)
    used = set()
    for sid, _ in old:
        nid = new_by_key.get(_key(sid))
        if nid is not None and nid not in used:
            mapping[sid] = nid
            used.add(nid)
    rest_new = [sid for sid, _ in new if sid not in used]
    for sid, _ in old:
        if sid in mapping or not rest_new:
            continue
        mapping[sid] = rest_new.pop(0)
    return mapping


def _polarity(source):
    if source is None:
        return None
    try:
        return bool(source.bipolar)
    except Exception:
        return None


def _short(source, sid):
    name = getattr(source, "short_name", None) or getattr(source, "output", None)
    return name or _key(sid)


def _target_name(manager, b):
    zctrl = manager._resolve(b.proc_id, b.symbol)
    proc = manager._processor(b.proc_id)
    pname = _name(proc) if proc is not None else f"#{b.proc_id}"
    return f"{pname} {getattr(zctrl, 'name', None) or b.symbol}"


class ReplacePlan:
    """What replacing old by new does to the bindings: moves [(binding, its state for the new
    modulator)], changes [(binding, target text, new source bipolar)] (kept: a polarity change),
    drops [(binding, text)]"""

    def __init__(self, old, new):
        self.old, self.new = old, new
        self.moves = []
        self.changes = []
        self.drops = []
        self.source_map = {}        # old source id => new source id (the outputs that map)
        self.target_symbols = set()  # the old modulator's controllers whose bindings move

    def drop_keys(self):
        """(source id, target proc id as str, symbol) of the dropped bindings (the ZS3s drop them too)"""
        return {(b.source_id, str(b.proc_id), b.symbol) for b, _ in self.drops}

    @property
    def clean(self):
        return not self.changes and not self.drops

    def summary(self, limit=3):
        """A short text for the question before replacing (800x480: a few lines)"""
        old, new = _name(self.old), _name(self.new)
        lines = [f"Replace {old} with {new}?"]
        for bipolar in (False, True):
            names = [what for _, what, pn in self.changes if pn == bipolar]
            if not names:
                continue
            how = "both ways (±depth, not 0..+depth)" if bipolar else "one way (0..+depth, not ±depth)"
            verb = "moves" if len(names) == 1 else "move"
            lines.append(_listed(f"{new} is {'bipolar' if bipolar else 'unipolar'}", names, limit, ", ") +
                         f" {verb} {how}.")
        if self.drops:
            lines.append(_listed(f"Dropped ({len(self.drops)} of {len(self.drops) + len(self.moves)})",
                                 [t for _, t in self.drops], limit) + ".")
        return "\n".join(lines)

    def notice(self):
        """A short notice after a clean replace (None: nothing to tell)"""
        if not self.moves:
            return None
        n = len(self.moves)
        return f"{_name(self.old)} → {_name(self.new)}: {n} binding{'s' if n > 1 else ''} moved"


def _listed(title, items, limit, sep="; "):
    shown = items[:limit]
    more = len(items) - len(shown)
    return f"{title}: " + sep.join(shown) + (f" (+{more} more)" if more > 0 else "")


def _refusal(manager, source, zctrl, hide):
    """binding_refusal as if the bindings in hide (the old modulator's) were gone"""
    if source is None or zctrl is None:
        return ""
    with manager.lock:
        saved = manager.bindings
        try:
            manager.bindings = tuple(b for b in saved if b not in hide)
            return manager.binding_refusal(source, zctrl) or ""
        except Exception as e:
            logging.warning(f"binding_refusal({getattr(source, 'id', '?')}): {e}")
            return ""
        finally:
            manager.bindings = saved


def plan_replace(manager, old, new):
    """The plan of moving old's bindings to new (both present: new added, old not removed yet)"""
    plan = ReplacePlan(old, new)
    if manager is None or old is None or new is None:
        return plan
    old_outs = _outputs(manager, old)
    new_outs = _outputs(manager, new)
    plan.source_map = match_outputs(old_outs, new_outs)
    old_src = dict(old_outs)
    new_src = dict(new_outs)
    bindings = manager.get_bindings()
    involved = [b for b in bindings if b.source_id in old_src or b.proc_id == old.id]
    hide = set(involved)
    oname, nname = _name(old), _name(new)
    for b in involved:
        state = b.get_state()
        if b.source_id in old_src:
            nid = plan.source_map.get(b.source_id)
            what = _target_name(manager, b)
            if nid is None:
                plan.drops.append((b, f"{what} (no output for '{_short(old_src[b.source_id], b.source_id)}')"))
                continue
            state["source"] = nid
            if b.proc_id == old.id:
                # (old modulating itself can't be: a refused circle; keep it out)
                plan.drops.append((b, f"{what} (its own controller)"))
                continue
            target = manager._resolve(b.proc_id, b.symbol)
            reason = _refusal(manager, manager.get_source(nid), target, hide)
            if reason:
                plan.drops.append((b, f"{what} ({reason})"))
                continue
            po, pn = _polarity(old_src[b.source_id]), _polarity(new_src.get(nid))
            if po is not None and pn is not None and po != pn:
                plan.changes.append((b, what, pn))
            plan.moves.append((b, state))
        else:
            # onto old's controller: new's controller of the same symbol
            what = f"{oname} {b.symbol}"
            target = manager._resolve(new.id, b.symbol)
            if target is None or not _supports_modulation(target):
                plan.drops.append((b, f"{oname} {b.symbol} ({nname} has no such controller)"))
                continue
            state["target"] = [new.id, b.symbol]
            source = manager.get_source(b.source_id)
            reason = _refusal(manager, source, target, hide)
            if reason:
                plan.drops.append((b, f"{what} ({reason})"))
                continue
            plan.target_symbols.add(b.symbol)
            plan.moves.append((b, state))
    return plan


def _supports_modulation(zctrl):
    try:
        return bool(zctrl.supports_modulation())
    except Exception:
        return True


def apply_replace(manager, plan, zs3=None):
    """Move the plan's bindings (in place: the bindings' order kept) and drop the dropped ones; the
    ZS3s' stored bindings follow (zs3: the state manager's dict). Before the old processor goes"""
    from zyngine.zynthian_modulation import ModulationBinding
    moved = {id(b): state for b, state in plan.moves}
    dropped = {id(b) for b, _ in plan.drops}
    with manager.lock:
        out = []
        for b in manager.bindings:
            if id(b) in dropped:
                continue
            state = moved.get(id(b))
            if state is None:
                out.append(b)
                continue
            nb = ModulationBinding.from_state(state)
            nb.last_set = b.last_set
            out.append(nb)
        manager._set_bindings(tuple(out))
    if zs3:
        remap_zs3s(zs3, plan)


def remap_zs3s(zs3, plan):
    """The ZS3s' stored bindings of the old modulator: its outputs' bindings to the new outputs, the
    bindings onto its controllers to the new one's; the others of the old modulator go (as the old
    processor's purge would leave them dormant)"""
    old_id, new_id = plan.old.id, plan.new.id
    drops = plan.drop_keys()
    for state in zs3.values():
        mod = state.get("modulation") if isinstance(state, dict) else None
        if not isinstance(mod, dict) or "bindings" not in mod:
            continue
        out = []
        for b in mod["bindings"]:
            try:
                sid, (pid, symbol) = b["source"], b["target"]
            except (KeyError, TypeError, ValueError):
                out.append(b)
                continue
            if (sid, str(pid), symbol) in drops:
                continue
            if _owned_id(sid, old_id):
                nid = plan.source_map.get(sid)
                if nid is None:
                    continue
                b = dict(b, source=nid)
            if str(pid) == str(old_id):
                if symbol not in plan.target_symbols:
                    continue
                b = dict(b, target=[new_id, symbol])
            out.append(b)
        mod["bindings"] = out
