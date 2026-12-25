# Build a performance (a snapshot) from a declarative spec inside the running zynthian, through the
# UI's own code paths, verify it and save it. Run by tools/performance/make_performance.sh (which
# converts the YAML spec to JSON, copies it to the target and fetches the snapshot), or directly:
#   tools/zyninject.sh --vm NAME -t 300 -s SPEC='"/tmp/spec.json"' tools/performance/make_performance.py
# The spec format, the checks and the workflow: .claude/skills/zynthian-performance/SKILL.md and
# tools/performance/README.md.
#
# Chains: zynqt.chain_edit.ChainEdit (as ADD -> Synth / Modulation, Chain options -> Add audio effect
# / Add modulator), the chain manager's per-note settings (set_chain_per_note) and MPE input routing,
# the modulation manager's add_binding, the zynseq Python API for patterns and clip lanes.
#
# The parameters (zyninject.sh -s NAME=VALUE):
OUTPUT = "/tmp/make_performance-result.json"
SPEC = "/tmp/make_performance-spec.json"   # the spec (JSON, or YAML when PyYAML is there)
MODE = "build"                             # "build" or "dry-run" (validate against what's installed)
SAVE = "/tmp/make_performance.zss"         # where the snapshot goes ("": not saved)
INSTALL = ""                               # a snapshot bank ("000"): also copied there as NNN-<name>.zss
ENABLE = 0                                 # 1: enable plugins the spec needs that are installed but disabled
WAIT = 30                                  # seconds to wait for processors, per-note, sources, JACK

import json
import os
import re
import threading
import time
import traceback

# ---------------------------------------------------------------------------------------------------------
# The spec (pure: no zynthian imports, tested in tests/unit/test_make_performance.py)
# ---------------------------------------------------------------------------------------------------------

TOP_KEYS = {"name", "description", "clear", "tempo", "chains", "bindings", "zs3", "active_chain"}
CHAIN_KEYS = {"id", "title", "channel", "synth", "bank", "preset", "controls", "effects", "modulators",
              "per_note", "mixer", "modulation", "pattern", "mpe_input_here", "midi_out",
              "midi_tools", "transpose"}
PROC_KEYS = {"id", "plugin", "kind", "bank", "preset", "controls", "device", "post_fader"}
PER_NOTE_KEYS = {"voices", "legato", "mpe_input", "bend_range", "master_bend_range", "retrigger", "follow_tool_notes",
                 "mpe_zone"}
BINDING_KEYS = {"source", "target", "depth", "mode", "curve", "range", "reduce", "expect"}
PATTERN_KEYS = {"sequence", "name", "beats", "steps_per_beat", "notes", "controls", "lane_defs"}
NOTE_KEYS = {"step", "note", "velocity", "duration", "offset", "lanes"}
CC_KEYS = {"step", "cc", "value", "duration", "offset"}
ZS3_KEYS = {"title", "controls"}
MODES = ("modulate", "set")
CURVES = ("linear", "exp", "log")
REDUCTIONS = ("last", "max", "sum", "mean")
LANE_PRESETS = ("rise", "fall", "swell", "vibrato", "flat")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.+-]*$")
NOTE_NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def load_spec(path):
    """The spec from a JSON or YAML file"""
    with open(path) as f:
        text = f.read()
    if path.endswith((".yaml", ".yml")):
        import yaml
        return yaml.safe_load(text)
    return json.loads(text)


def note_number(note):
    """A MIDI note number from an int or a name ("C4" = 60, "F#3", "Bb2")"""
    if isinstance(note, int) and 0 <= note <= 127:
        return note
    m = re.match(r"^([A-Ga-g])([#b]?)(-?\d)$", str(note))
    if not m:
        raise ValueError(f"not a note: {note!r}")
    n = NOTE_NAMES[m.group(1).upper()] + {"#": 1, "b": -1, "": 0}[m.group(2)] + (int(m.group(3)) + 1) * 12
    if not 0 <= n <= 127:
        raise ValueError(f"note out of range: {note!r}")
    return n


def midi_chan(channel):
    """The chain's MIDI channel from the spec's 1..16 (as the UI shows it) or "all": 0..15, 0xffff,
    None (no MIDI input: a modulation chain without one)"""
    if channel is None:
        return None
    if channel == "all":
        return 0xFFFF
    if isinstance(channel, int) and 1 <= channel <= 16:
        return channel - 1
    raise ValueError(f"channel must be 1..16 or \"all\": {channel!r}")


def split_ref(ref):
    """A reference "name/symbol" -> (name, symbol); the symbol may hold ":" (cv:..., mpe:...)"""
    if not isinstance(ref, str) or "/" not in ref:
        raise ValueError(f"not a reference NAME/SYMBOL: {ref!r}")
    name, symbol = ref.split("/", 1)
    if not name or not symbol:
        raise ValueError(f"not a reference NAME/SYMBOL: {ref!r}")
    return name, symbol


def plugin_ref(value):
    """A plugin reference from the spec: an engine key ("JV/AMYX Modal Synth", "ZM/LFO") or an LV2
    URI; a dict {"uri": ...} or {"engine": ...} too"""
    if isinstance(value, dict):
        if set(value) - {"uri", "engine"} or len(value) != 1:
            raise ValueError(f"a plugin is {{uri: ...}} or {{engine: ...}}: {value!r}")
        return next(iter(value.values()))
    if not isinstance(value, str) or not value:
        raise ValueError(f"not a plugin: {value!r}")
    return value


def is_uri(ref):
    return "://" in ref or ref.startswith("urn:")


def _unknown(where, d, allowed, errors):
    if not isinstance(d, dict):
        errors.append(f"{where}: must be a mapping")
        return False
    for k in sorted(set(d) - allowed):
        errors.append(f"{where}: unknown key {k!r} (allowed: {', '.join(sorted(allowed))})")
    return True


def chain_procs(chain, index):
    """The processors a chain declares: [(ref, kind, entry)], kind synth/effect/modulator; refs default
    to the chain's id (its synth), <chain>.fxN, <chain>.<kind lowercased>N"""
    cid = chain.get("id") or f"chain{index + 1}"
    out = []
    if chain.get("synth") is not None:
        out.append((cid, "synth", {"plugin": chain["synth"]}))
    for i, tool in enumerate(chain.get("midi_tools") or []):
        if isinstance(tool, str):
            tool = {"plugin": tool}
        out.append(((tool.get("id") if isinstance(tool, dict) else None) or f"{cid}.midi{i + 1}", "midi_tool", tool))
    for i, fx in enumerate(chain.get("effects") or []):
        if isinstance(fx, (str, dict)) and not (isinstance(fx, dict) and ("plugin" in fx or "id" in fx)):
            fx = {"plugin": fx}
        out.append((fx.get("id") or f"{cid}.fx{i + 1}", "effect", fx))
    counts = {}
    for mod in chain.get("modulators") or []:
        if isinstance(mod, str):
            mod = {"kind": mod}
        if not isinstance(mod, dict):
            out.append((None, "modulator", mod))
            continue
        base = str(mod.get("kind") or "mod").lower()
        counts[base] = counts.get(base, 0) + 1
        out.append((mod.get("id") or f"{cid}.{base}{counts[base]}", "modulator", mod))
    return out


def validate_spec(spec):
    """Check a spec's form (no zynthian needed). Returns (errors, refs): refs maps each processor
    reference to (chain id, kind, entry), chain ids to ("chain", chain)"""
    errors = []
    if not _unknown("spec", spec, TOP_KEYS, errors):
        return errors, {}
    name = spec.get("name")
    if not isinstance(name, str) or not NAME_RE.match(name):
        errors.append(f"name: required, letters/digits/space/._+- (a file name): {name!r}")
    chains = spec.get("chains")
    if not isinstance(chains, list) or not chains:
        errors.append("chains: a non-empty list")
        chains = []
    refs = {}
    channels = {}
    for i, chain in enumerate(chains):
        where = f"chains[{i}]"
        if not _unknown(where, chain, CHAIN_KEYS, errors):
            continue
        cid = chain.get("id") or f"chain{i + 1}"
        where = f"chain {cid}"
        if cid in refs:
            errors.append(f"{where}: the id is used twice")
        refs[cid] = ("chain", None, chain)
        modulation = bool(chain.get("modulation"))
        try:
            ch = midi_chan(chain.get("channel"))
            if ch is None and not modulation:
                errors.append(f"{where}: channel required (1..16 or \"all\")")
            elif ch is not None and ch != 0xFFFF and not modulation:
                # (a modulation chain listens to an instrument's channel: shared)
                if ch in channels:
                    errors.append(f"{where}: channel {ch + 1} is chain {channels[ch]}'s too")
                channels[ch] = cid
        except ValueError as e:
            errors.append(f"{where}: {e}")
        if modulation:
            for k in ("synth", "effects", "per_note", "pattern", "mixer", "bank", "preset", "controls",
                      "mpe_input_here"):
                if k in chain:
                    errors.append(f"{where}: a modulation chain has no {k}")
            if not chain.get("modulators"):
                errors.append(f"{where}: a modulation chain needs a modulator")
        elif "midi_out" in chain:
            # a MIDI-out chain (docs/zynmod.md "External MPE devices"): no synth, its MIDI to devices
            mo = chain["midi_out"]
            if not isinstance(mo, list) or not all(isinstance(o, str) and o for o in mo):
                errors.append(f"{where}: midi_out: a list of MIDI output port names, aliases or chain ids")
            for k in ("synth", "effects", "mixer", "bank", "preset", "controls"):
                if k in chain:
                    errors.append(f"{where}: a MIDI-out chain has no {k}")
        elif chain.get("synth") is None:
            errors.append(f"{where}: synth required (an LV2 URI or an engine key), or midi_out")
        if "midi_tools" in chain and not isinstance(chain["midi_tools"], list):
            errors.append(f"{where}: midi_tools: a list of MIDI tool plugins")
        tr = chain.get("transpose")
        if tr is not None and not (isinstance(tr, dict) and set(tr) <= {"octave", "semitone"} and
                                   all(isinstance(v, int) and -11 <= v <= 11 for v in tr.values())):
            errors.append(f"{where}: transpose: {{octave: -11..11, semitone: -11..11}}: {tr!r}")
        for k in ("controls", "mixer"):
            if k in chain and not isinstance(chain[k], dict):
                errors.append(f"{where}: {k} must be a mapping symbol: value")
        pn = chain.get("per_note")
        if pn is not None and pn is not True and pn is not False:
            if _unknown(f"{where}: per_note", pn, PER_NOTE_KEYS, errors):
                v = pn.get("voices")
                if v is not None and not (isinstance(v, int) and 1 <= v <= 15):
                    errors.append(f"{where}: per_note voices 1..15 or null (the synth's polyphony): {v!r}")
                for k in ("bend_range", "master_bend_range"):
                    v = pn.get(k)
                    if v is not None and not (isinstance(v, int) and 1 <= v <= 96):
                        errors.append(f"{where}: per_note {k} 1..96 semitones: {v!r}")
        for ref, kind, entry in chain_procs(chain, i):
            pwhere = f"{where}: {kind} {ref}"
            if not _unknown(pwhere, entry, PROC_KEYS, errors):
                continue
            if kind == "midi_tool" and "plugin" not in entry:
                errors.append(f"{pwhere}: a MIDI tool needs its plugin")
            if kind == "modulator":
                if ("kind" in entry) == ("plugin" in entry):
                    errors.append(f"{pwhere}: a modulator has kind (a ZM kind) or plugin")
                if "post_fader" in entry:
                    errors.append(f"{pwhere}: post_fader is for effects")
            else:
                for k in ("kind", "device"):
                    if k in entry:
                        errors.append(f"{pwhere}: {k} is for modulators")
                if kind == "synth" and "post_fader" in entry:
                    errors.append(f"{pwhere}: post_fader is for effects")
            if "plugin" in entry:
                try:
                    plugin_ref(entry["plugin"])
                except ValueError as e:
                    errors.append(f"{pwhere}: {e}")
            if "controls" in entry and not isinstance(entry["controls"], dict):
                errors.append(f"{pwhere}: controls must be a mapping symbol: value")
            if ref in refs and ref != cid:
                errors.append(f"{pwhere}: the id is used twice")
            if ref != cid:
                refs[ref] = (cid, kind, entry)
        if "pattern" in chain:
            errors.extend(validate_pattern(f"{where}: pattern", chain["pattern"]))
    for i, b in enumerate(spec.get("bindings") or []):
        where = f"bindings[{i}]"
        if not _unknown(where, b, BINDING_KEYS, errors):
            continue
        for k in ("source", "target"):
            try:
                name, _ = split_ref(b.get(k))
                if name not in refs:
                    errors.append(f"{where}: {k} {b.get(k)!r}: no processor {name!r}")
                elif k == "source" and refs[name][1] not in ("modulator", "synth", "effect"):
                    errors.append(f"{where}: source {b.get(k)!r}: not a processor")
            except ValueError as e:
                errors.append(f"{where}: {e}")
        if b.get("mode", "modulate") not in MODES:
            errors.append(f"{where}: mode {b.get('mode')!r} (one of {', '.join(MODES)})")
        if b.get("curve", "linear") not in CURVES:
            errors.append(f"{where}: curve {b.get('curve')!r} (one of {', '.join(CURVES)})")
        if "reduce" in b and b["reduce"] not in REDUCTIONS:
            errors.append(f"{where}: reduce {b['reduce']!r} (one of {', '.join(REDUCTIONS)})")
        if "depth" in b and not (isinstance(b["depth"], (int, float)) and -1 <= b["depth"] <= 1):
            errors.append(f"{where}: depth -1..1: {b['depth']!r}")
        r = b.get("range")
        if r is not None and not (isinstance(r, list) and len(r) == 2 and 0 <= r[0] <= r[1] <= 1):
            errors.append(f"{where}: range [lo, hi] within 0..1: {r!r}")
        e = b.get("expect")
        if e is not None:
            _unknown(f"{where}: expect", e, {"path", "latency"}, errors)
    for i, z in enumerate(spec.get("zs3") or []):
        where = f"zs3[{i}]"
        if _unknown(where, z, ZS3_KEYS, errors):
            for ref in (z.get("controls") or {}):
                try:
                    name, _ = split_ref(ref)
                    if name not in refs:
                        errors.append(f"{where}: {ref!r}: no processor {name!r}")
                except ValueError as e:
                    errors.append(f"{where}: {e}")
    ids = {c.get("id") or f"chain{i + 1}" for i, c in enumerate(chains) if isinstance(c, dict)}
    for i, chain in enumerate(chains):
        if isinstance(chain, dict) and isinstance(chain.get("midi_out"), list):
            cid = chain.get("id") or f"chain{i + 1}"
            if cid in chain["midi_out"]:
                errors.append(f"chain {cid}: midi_out to itself")
    ac = spec.get("active_chain")
    if ac is not None and (ac not in refs or refs[ac][0] != "chain"):
        errors.append(f"active_chain: no chain {ac!r}")
    return errors, refs


def validate_pattern(where, pat):
    errors = []
    if not _unknown(where, pat, PATTERN_KEYS, errors):
        return errors
    for i, n in enumerate(pat.get("notes") or []):
        nwhere = f"{where}: notes[{i}]"
        if not _unknown(nwhere, n, NOTE_KEYS, errors):
            continue
        try:
            note_number(n.get("note"))
        except ValueError as e:
            errors.append(f"{nwhere}: {e}")
        if not isinstance(n.get("step"), int) or n["step"] < 0:
            errors.append(f"{nwhere}: step (0..) required")
        lanes = n.get("lanes")
        if lanes is not None:
            if not isinstance(lanes, list) or len(lanes) > 4:
                errors.append(f"{nwhere}: lanes: a list of up to 4 (a preset name, points, or null)")
            else:
                for j, lane in enumerate(lanes):
                    if lane is None or (isinstance(lane, str) and lane in LANE_PRESETS):
                        continue
                    if isinstance(lane, dict) and isinstance(lane.get("points"), list):
                        continue
                    errors.append(f"{nwhere}: lanes[{j}]: a preset ({', '.join(LANE_PRESETS)}), "
                                  f"{{points: [[pos, value, shape, curve], ...], stretch: bool}} or null")
    for i, c in enumerate(pat.get("controls") or []):
        cwhere = f"{where}: controls[{i}]"
        if _unknown(cwhere, c, CC_KEYS, errors):
            if not isinstance(c.get("cc"), int) or not 0 <= c["cc"] <= 127:
                errors.append(f"{cwhere}: cc 0..127 required")
            if not isinstance(c.get("step"), int):
                errors.append(f"{cwhere}: step required")
    return errors


def next_bank_file(names, name):
    """The file name a snapshot gets in a bank: the next free number NNN-<name>.zss after the bank's highest"""
    nums = [int(m.group(1)) for m in (re.match(r"^(\d{3})-", n) for n in names) if m]
    return f"{(max(nums) + 1) if nums else 1:03d}-{name}.zss"


def note_lanes_set(lanes, duration, preset_points):
    """A note's curve set (notelanes.py's dict) from the spec's lanes: preset names, {points, stretch}, null"""
    out = []
    for lane in list(lanes) + [None] * (4 - len(lanes)):
        if lane is None:
            out.append({"stretch": False, "points": []})
        elif isinstance(lane, str):
            out.append({"stretch": False, "points": preset_points(lane, duration)})
        else:
            out.append({"stretch": bool(lane.get("stretch", False)), "points": [list(p) for p in lane["points"]]})
    return {"lanes": out}


# ---------------------------------------------------------------------------------------------------------
# Inside zynthian
# ---------------------------------------------------------------------------------------------------------

def proc_alive(processor):
    """False if the processor's engine process ended (a jalv crash); True for engines without one"""
    engine = getattr(processor, "engine", None)
    if engine is None:
        return False
    proc = getattr(engine, "proc", None)
    if proc is None:
        return not hasattr(engine, "proc") or getattr(engine, "command", None) in (None, "", [])
    if hasattr(proc, "poll"):
        return proc.poll() is None
    if hasattr(proc, "isalive"):
        return proc.isalive()
    return True


def jack_client(processor):
    """The JACK client name of a processor's engine's audio (jalv's own, the mixer's zynmixer_chan;
    norns: crone, its engine's JACK name is its MIDI)"""
    audio = getattr(getattr(processor, "engine", None), "audio_jackclient", None)
    return audio or processor.get_jackname(True) or processor.get_jackname()


class Builder:

    def __init__(self, spec, res):
        self.spec = spec
        self.res = res
        self.errors = res["errors"]
        self.warnings = res["warnings"]
        from zyngui import zynthian_gui_config as cfg
        self.sm = cfg.zyngui.state_manager
        self.cm = self.sm.chain_manager
        self.m = self.sm.modulation
        self.chains = {}     # spec chain id -> chain id
        self.procs = {}      # spec ref -> processor
        self.engines = {}    # plugin reference -> engine key

    # --- what's installed ---------------------------------------------------------------------------------
    def resolve_plugins(self):
        from zyngine import zynthian_lv2
        info = self.cm.get_engine_info()
        by_uri = {i.get("URL"): k for k, i in info.items() if i.get("URL")}
        needed = []
        for i, chain in enumerate(self.spec["chains"]):
            for ref, kind, entry in chain_procs(chain, i):
                if "plugin" in entry:
                    needed.append((ref, plugin_ref(entry["plugin"])))
                elif kind == "modulator":
                    needed.append((ref, f"ZM/{entry['kind']}"))
        to_enable = []
        for ref, p in needed:
            key = by_uri.get(p) if is_uri(p) else p
            if key is None or key not in info:
                what = "LV2 plugin" if is_uri(p) or p.startswith("JV/") else "engine"
                hint = ("install its package, then tools/rescan_plugins.sh (zynthian stopped)"
                        if what == "LV2 plugin" else "unknown engine key (ZM kinds: " +
                        ", ".join(sorted(k[3:] for k in info if k.startswith("ZM/"))) + ")")
                self.errors.append(f"{ref}: {what} {p!r} not found: {hint}")
                # (a plugin not installed, an LV2 URI or a plugin engine key like CP/... (CLAP), not a ZM kind:
                # tests/scenarios counts the scenario as "didn't run", not as failed)
                if not p.startswith("ZM/"):
                    self.res.setdefault("missing", [])
                    if p not in self.res["missing"]:
                        self.res["missing"].append(p)
                continue
            self.engines[p] = key
            if not info[key].get("ENABLED", False) and not key.startswith("ZM/"):
                to_enable.append((ref, key))
        for ref, key in to_enable:
            if ENABLE and MODE == "dry-run":
                self.warnings.append(f"{ref}: {key} is disabled: the build enables it")
            elif ENABLE:
                zynthian_lv2.engines[key]["ENABLED"] = True
                self.warnings.append(f"{ref}: {key} was disabled: enabled")
            else:
                self.errors.append(f"{ref}: {key} is installed but disabled: enable it (webconf: "
                                   "Software -> Engines, or ENABLE=1 / make_performance.sh --enable)")
        if ENABLE and to_enable and MODE != "dry-run":
            zynthian_lv2.save_engines()
            self.cm.get_engine_info()
        if MODE == "dry-run":
            # (a build checks the real controllers instead, zynthian's own ones included)
            self.check_symbols(info)

    def check_symbols(self, info):
        """The controller symbols the spec sets or binds, against the LV2 plugins' ports (a port renamed
        in a plugin update shows here, not as a silently ignored value). Controllers zynthian adds to a
        plugin's own (none of the demos use one) show as missing here; a build checks the real ones"""
        try:
            from zyngine import zynthian_lv2
            world = zynthian_lv2.get_world()
            plugins = world.get_all_plugins()
        except Exception as e:
            self.warnings.append(f"controller symbols not checked: no LV2 world ({e})")
            return
        # (ref -> [(symbol, where)]): the controls, the bindings' plain targets and LV2 sources, the ZS3s
        wanted, urls = {}, {}
        for i, chain in enumerate(self.spec["chains"]):
            for ref, kind, entry in chain_procs(chain, i):
                key = self.engines.get(plugin_ref(entry["plugin"])) if "plugin" in entry else None
                urls[ref] = (key, info.get(key, {}).get("URL") if key else None)
                controls = chain.get("controls") if kind == "synth" else entry.get("controls")
                wanted.setdefault(ref, []).extend((s, "control") for s in (controls or {}))
        for b in self.spec.get("bindings") or []:
            name, symbol = split_ref(b["target"])
            if not symbol.startswith(("cv:", "mpe:")):
                wanted.setdefault(name, []).append((symbol, f"binding target {b['target']}"))
            name, symbol = split_ref(b["source"])
            wanted.setdefault(name, []).append((symbol, f"binding source {b['source']}"))
        for z in self.spec.get("zs3") or []:
            for ref in z.get("controls") or {}:
                name, symbol = split_ref(ref)
                wanted.setdefault(name, []).append((symbol, f"ZS3 {z.get('title')}"))
        for ref, symbols in wanted.items():
            key, url = urls.get(ref, (None, None))
            if not url or not symbols:
                continue
            try:
                plugin = plugins.get_by_uri(world.new_uri(url))
                ports = {str(plugin.get_port_by_index(n).get_symbol()) for n in range(plugin.get_num_ports())}
            except Exception as e:
                self.warnings.append(f"{ref}: ports of {url} not read ({e})")
                continue
            for symbol, where in symbols:
                if symbol not in ports:
                    self.errors.append(f"{ref}: no port {symbol!r} in {key} ({where})")

    # --- building -------------------------------------------------------------------------------------------
    def wait(self, what, cond, timeout=None):
        end = time.monotonic() + (WAIT if timeout is None else timeout)
        while True:
            try:
                v = cond()
            except Exception:
                v = None
            if v or time.monotonic() > end:
                if not v:
                    self.warnings.append(f"waited {WAIT if timeout is None else timeout} s for {what}")
                return v
            time.sleep(0.2)

    def set_controls(self, ref, processor, controls):
        for symbol, value in (controls or {}).items():
            if not self.wait(f"{ref}'s controller {symbol}", lambda: symbol in processor.controllers_dict, 5):
                self.errors.append(f"{ref}: no controller {symbol!r} (has: "
                                   f"{', '.join(sorted(map(str, processor.controllers_dict)))})")
                continue
            zctrl = processor.controllers_dict[symbol]
            if isinstance(value, str) and zctrl.labels:
                if value not in zctrl.labels:
                    self.errors.append(f"{ref}/{symbol}: {value!r} not one of {zctrl.labels}")
                    continue
                idx = zctrl.labels.index(value)
                value = zctrl.ticks[idx] if zctrl.ticks else idx
            zctrl.set_value(value, True)

    def set_preset(self, ref, processor, entry):
        if entry.get("bank") is not None:
            processor.get_bank_list()
            if not processor.set_bank_by_name(entry["bank"]):
                names = [b[2] for b in processor.bank_list if b[0] is not None]
                self.errors.append(f"{ref}: no bank {entry['bank']!r} (banks: {', '.join(names[:20])})")
                return
        if entry.get("preset") is not None:
            if entry.get("bank") is None and not processor.bank_info:
                # (no bank asked for: the first, as the preset screen shows it)
                processor.get_bank_list()
                if processor.bank_list:
                    processor.set_bank(0)
            processor.load_preset_list()
            if not processor.set_preset_by_name(entry["preset"]):
                names = [p[2] for p in processor.preset_list if p[0] is not None]
                self.errors.append(f"{ref}: no preset {entry['preset']!r} (presets: {', '.join(names[:20])}"
                                   f"{' ...' if len(names) > 20 else ''})")

    def chain_edit(self, status):
        from zynqt.chain_edit import ChainEdit
        ce = ChainEdit(self.sm)
        ce.start(status)
        step, result = ce.next_step()
        if step == "confirm":
            step, result = ce.finish_replace()
        if step != "done":
            return None, f"{step}: {result}"
        return result, None

    def build(self):
        sm, cm = self.sm, self.cm
        if self.spec.get("clear", True):
            sm.clean_all()
        if self.spec.get("tempo") is not None:
            sm.zynseq.set_tempo(float(self.spec["tempo"]))
        for i, chain in enumerate(self.spec["chains"]):
            self.build_chain(i, chain)
            if self.errors:
                return
        self.routes()
        self.wait_per_note()
        self.bind()
        for i, chain in enumerate(self.spec["chains"]):
            if chain.get("pattern"):
                self.build_pattern(chain.get("id") or f"chain{i + 1}", chain["pattern"])
        self.build_zs3()
        for i, chain in enumerate(self.spec["chains"]):
            if chain.get("mpe_input_here"):
                if not cm.route_mpe_input(self.chains[chain.get("id") or f"chain{i + 1}"], "here"):
                    self.warnings.append(f"chain {chain.get('id')}: mpe_input_here: no MPE input device "
                                         "(a keygrid) to route")
        ac = self.spec.get("active_chain")
        cid = self.chains.get(ac) if ac else None
        if cid is None:
            cid = next(iter(self.chains.values()))
        cm.set_active_chain_by_id(cid)

    def build_chain(self, i, chain):
        cm = self.cm
        cid_ref = chain.get("id") or f"chain{i + 1}"
        procs = chain_procs(chain, i)
        ch = midi_chan(chain.get("channel"))
        if chain.get("modulation"):
            ref, _, first = next(p for p in procs if p[1] == "modulator")
            result, err = self.chain_edit({"type": "Modulator", "modulation": True, "midi_chan": ch,
                                           "engine": self.mod_engine(first)})
            if err:
                self.errors.append(f"chain {cid_ref}: the modulation chain not made: {err}")
                return
            chain_id, proc = result
            self.procs[ref] = proc
            self.setup_modulator(ref, proc, first)
            rest = [p for p in procs if p[0] != ref]
        elif "midi_out" in chain:
            # a MIDI-out chain: a MIDI chain (Add chain -> MIDI -> its first MIDI tool or None), its outputs
            # devices or other chains (spec chain ids: set when all chains are there, routes())
            tools = [p for p in procs if p[1] == "midi_tool"]
            engine = self.engines[plugin_ref(tools[0][2]["plugin"])] if tools else "None"
            result, err = self.chain_edit({"type": "MIDI Tool", "engine": engine, "midi_chan": ch,
                                           "midi_thru": True, "audio_thru": False})
            if err:
                self.errors.append(f"chain {cid_ref}: not made: {err}")
                return
            chain_id, proc = result
            if tools:
                if proc is None:
                    self.errors.append(f"chain {cid_ref}: {engine} didn't start")
                    return
                self.procs[tools[0][0]] = proc
                self.set_preset(tools[0][0], proc, tools[0][2])
                self.set_controls(tools[0][0], proc, tools[0][2].get("controls"))
            spec_ids = {c.get("id") or f"chain{n + 1}" for n, c in enumerate(self.spec["chains"])}
            cm.set_chain_midi_outputs(chain_id, [o for o in chain["midi_out"] if o not in spec_ids])
            rest = [p for p in procs if not tools or p[0] != tools[0][0]]
        else:
            synth_ref, _, entry = procs[0]
            key = self.engines[plugin_ref(entry["plugin"])]
            result, err = self.chain_edit({"type": cm.engine_info[key].get("TYPE", "MIDI Synth"), "engine": key,
                                           "midi_chan": ch, "midi_thru": False, "audio_thru": False})
            if err:
                self.errors.append(f"chain {cid_ref}: not made: {err}")
                return
            chain_id, proc = result
            if proc is None:
                self.errors.append(f"chain {cid_ref}: {key} didn't start")
                return
            self.procs[synth_ref] = proc
            self.set_preset(synth_ref, proc, chain)
            self.set_controls(synth_ref, proc, chain.get("controls"))
            rest = procs[1:]
        self.chains[cid_ref] = chain_id
        if chain.get("title"):
            cm.set_chain_title(chain_id, chain["title"])
        pn = chain.get("per_note")
        if pn:
            pn = {} if pn is True else pn
            kw = {k: pn[k] for k in ("voices", "legato", "mpe_input", "bend_range", "master_bend_range", "retrigger",
                                     "follow_tool_notes", "mpe_zone") if k in pn}
            if not cm.set_chain_per_note(chain_id, on=True, **kw):
                self.errors.append(f"chain {cid_ref}: per-note modulation refused (no MPE synth?)")
        for ref, kind, entry in rest:
            if kind == "midi_tool":
                status = {"chain_id": chain_id, "type": "MIDI Tool", "engine": self.engines[plugin_ref(entry["plugin"])],
                          "slot": None, "midi_thru": True, "audio_thru": False}
            elif kind == "effect":
                key = self.engines[plugin_ref(entry["plugin"])]
                # as Chain options -> Add audio effect: before the mixer strip (pre-fader); post_fader:
                # after it (Processor options of the strip: add post-fader)
                chain_obj = cm.get_chain(chain_id)
                strip = chain_obj.zynmixer_proc
                slot = strip.get_chain_slot() if strip and not entry.get("post_fader") else None
                status = {"chain_id": chain_id, "type": "Audio Effect", "engine": key, "slot": slot,
                          "midi_thru": chain_obj.midi_chan is not None, "audio_thru": True}
            else:
                status = {"chain_id": chain_id, "type": "Modulator", "engine": self.mod_engine(entry),
                          "slot": None, "midi_thru": False, "audio_thru": False}
            result, err = self.chain_edit(status)
            if err or result[1] is None:
                self.errors.append(f"{ref}: not added to chain {cid_ref}: {err or 'failed'}")
                continue
            proc = result[1]
            self.procs[ref] = proc
            if kind in ("effect", "midi_tool"):
                self.set_preset(ref, proc, entry)
                self.set_controls(ref, proc, entry.get("controls"))
            else:
                self.setup_modulator(ref, proc, entry)
        tr = chain.get("transpose")
        if tr:
            from zyncoder.zyncore import lib_zyncore
            zmop = cm.get_chain(chain_id).zmop_index
            lib_zyncore.zmop_set_transpose_octave(zmop, int(tr.get("octave", 0)))
            lib_zyncore.zmop_set_transpose_semitone(zmop, int(tr.get("semitone", 0)))
        if chain.get("mixer"):
            strip = cm.get_chain(chain_id).zynmixer_proc
            if strip is None:
                self.errors.append(f"chain {cid_ref}: mixer controls, but no mixer strip")
            else:
                self.set_controls(f"{cid_ref} (mixer)", strip, chain["mixer"])

    def routes(self):
        """MIDI-out chains to other chains of the spec (chain-to-chain MIDI, as the chain's MIDI output menu)"""
        for i, chain in enumerate(self.spec["chains"]):
            outs = chain.get("midi_out")
            if not outs or not any(o in self.chains for o in outs):
                continue
            cid = self.chains[chain.get("id") or f"chain{i + 1}"]
            self.cm.set_chain_midi_outputs(cid, [self.chains.get(o, o) for o in outs])

    def mod_engine(self, entry):
        if "plugin" in entry:
            return self.engines[plugin_ref(entry["plugin"])]
        return f"ZM/{entry['kind']}"

    def setup_modulator(self, ref, proc, entry):
        if entry.get("device") is not None:
            eng = proc.engine
            if not hasattr(eng, "set_device"):
                self.errors.append(f"{ref}: device: {proc.eng_code} has no MIDI input device")
            else:
                eng.refresh_devices(proc)
                eng.set_device(proc, entry["device"])
        self.set_preset(ref, proc, entry)
        self.set_controls(ref, proc, entry.get("controls"))

    def wait_per_note(self):
        for cref, cid in self.chains.items():
            chain = self.cm.get_chain(cid)
            if getattr(chain, "per_note", False):
                self.wait(f"per-note modulation on {cref}",
                          lambda: self.m.per_note_status(chain).endswith("voices"))

    def source_id(self, ref):
        name, output = split_ref(ref)
        proc = self.procs[name]
        if proc.eng_code.startswith("ZM/"):
            return f"zm:{proc.id}:{output}"
        return f"proc:{proc.id}:{output}"

    def target(self, ref):
        name, symbol = split_ref(ref)
        proc = self.procs.get(name)
        if proc is None and name in self.chains:
            chain = self.cm.get_chain(self.chains[name])
            # (its synth; a MIDI-out chain's MPE device, the owner of its per-voice targets)
            proc = chain.synth_slots[0][0] if chain.synth_slots else self.m.per_note_processor(chain)
        return proc, symbol

    def bind(self):
        m = self.m
        self.bindings = []
        for i, b in enumerate(self.spec.get("bindings") or []):
            where = f"binding {b['source']} -> {b['target']}"
            sid = self.source_id(b["source"])
            def source_there():
                if sid.startswith("proc:") and sid not in m.sources:
                    # an LV2 processor's CV output: a source while the renderer runs (as the
                    # modulation screen refreshes them)
                    m.refresh_port_sources()
                return sid in m.sources
            if not self.wait(f"the source {sid}", source_there):
                self.errors.append(f"{where}: no source {sid} (sources: "
                                   f"{', '.join(s for s in m.sources if s.startswith(sid.rsplit(':', 1)[0]))})")
                continue
            proc, symbol = self.target(b["target"])
            if proc is None:
                self.errors.append(f"{where}: no target processor")
                continue
            if symbol.startswith(("cv:", "mpe:")):
                if self.wait(f"the target {b['target']}", lambda: m._resolve(proc.id, symbol) is not None) is None:
                    self.errors.append(f"{where}: no target {symbol} on {proc.eng_code}")
                    continue
                target = m._resolve(proc.id, symbol)
            else:
                target = proc.controllers_dict.get(symbol)
                if target is None:
                    self.errors.append(f"{where}: no controller {symbol!r} on {proc.eng_code}")
                    continue
            lo, hi = b.get("range") or (0.0, 1.0)
            binding = m.add_binding(sid, target, depth=b.get("depth", 0.5), mode=b.get("mode", "modulate"),
                                    curve=b.get("curve", "linear"), lo=lo, hi=hi)
            if binding is None:
                self.errors.append(f"{where}: refused: {m.last_refusal}")
                continue
            if "reduce" in b:
                m.set_binding_reduce(binding, b["reduce"])
            self.bindings.append((b, binding))

    def build_pattern(self, cref, pat):
        from zynlibs.zynseq import notelanes as nl
        zs = self.sm.zynseq
        ls = zs.libseq
        cid = self.chains[cref]
        ch = self.cm.get_chain(cid).midi_chan
        seq = pat.get("sequence", ch if ch is not None and ch < 16 else 0)
        pattern = ls.getPattern(zs.scene, 0, seq, 0, 0)
        if pattern in (0xFFFFFFFF, -1):
            pattern = ls.createPattern()
            ls.addPattern(zs.scene, 0, seq, 0, 0, pattern, True)
            ls.setChannel(zs.scene, 0, seq, 0, ch if ch is not None and ch < 16 else 0)
        ls.selectPattern(pattern)
        if pat.get("beats"):
            ls.setBeatsInPattern(pattern, int(pat["beats"]))
        if pat.get("steps_per_beat"):
            ls.setStepsPerBeat(int(pat["steps_per_beat"]))
        ls.clearNotes()
        if pat.get("lane_defs") is not None:
            nl.set_defs(ls, pattern, pat["lane_defs"])
        sets = {}
        for n in pat.get("notes") or []:
            note = note_number(n["note"])
            dur = float(n.get("duration", 1.0))
            if not ls.addNote(n["step"], note, int(n.get("velocity", 100)), dur, float(n.get("offset", 0.0))):
                self.errors.append(f"pattern of {cref}: note {n['note']} at step {n['step']} refused")
                continue
            if n.get("lanes"):
                # notes with the same curves share one set (as a group edit in the editor)
                lanes = note_lanes_set(n["lanes"], dur, nl.preset_points)
                key = json.dumps(lanes, sort_keys=True)
                if key in sets:
                    ok = ls.setNoteLanesId(n["step"], note, sets[key])
                else:
                    ok = zs.set_note_lanes(n["step"], note, lanes)
                    sets[key] = ls.getNoteLanesId(n["step"], note)
                if not ok:
                    self.errors.append(f"pattern of {cref}: lanes of {n['note']}@{n['step']} refused")
        for c in pat.get("controls") or []:
            v = c.get("value", 0)
            start, end = (v, v) if isinstance(v, int) else v
            ls.addControl(c["step"], c["cc"], start, end, float(c.get("duration", 1.0)), float(c.get("offset", 0.0)))
        ls.savePatternSnapshot()
        if pat.get("name"):
            zs.set_sequence_param(zs.scene, 0, seq, "name", pat["name"])
        self.res.setdefault("patterns", {})[cref] = {"pattern": pattern, "sequence": seq}

    def build_zs3(self):
        sm = self.sm
        if self.spec.get("zs3") and "zs3-0" not in sm.zs3:
            # (after clean_all the ZS3s are empty: a new one would get "zs3-0", the "Last state"
            # that save_snapshot overwrites; issues log 2026-12-21)
            sm.save_zs3("zs3-0", "Last state")
        for z in self.spec.get("zs3") or []:
            old = []
            for ref, value in (z.get("controls") or {}).items():
                proc, symbol = self.target(ref)
                zctrl = proc.controllers_dict.get(symbol) if proc else None
                if zctrl is None:
                    self.errors.append(f"zs3 {z.get('title')}: no controller {ref}")
                    continue
                old.append((zctrl, zctrl.value))
                zctrl.set_value(value, True)
            sm.save_zs3(None, z.get("title"))
            for zctrl, value in reversed(old):
                zctrl.set_value(value, True)

    # --- verifying --------------------------------------------------------------------------------------------
    def check(self, name, ok, detail=""):
        self.res["checks"].append({"check": name, "ok": bool(ok), "detail": detail})
        if not ok:
            self.errors.append(f"{name}: {detail}")

    def audio_reach(self, jc, start):
        """The JACK clients reached from a client's audio outputs (breadth first)"""
        seen, todo = set(), [start]
        while todo:
            client = todo.pop()
            if client in seen:
                continue
            seen.add(client)
            if client.startswith("zynmixer"):
                continue
            for port in jc.get_ports(f"^{re.escape(client)}:", is_audio=True, is_output=True):
                for dst in jc.get_all_connections(port):
                    todo.append(dst.name.split(":", 1)[0])
        return seen

    def verify(self):
        from zynautoconnect import zynthian_autoconnect as zac
        cm, m = self.cm, self.m
        for ref, proc in self.procs.items():
            self.check(f"processor {ref} ({proc.eng_code}) loaded", proc_alive(proc) and proc.id in cm.processors,
                       "its engine process ended (a crash? see the journal)" if not proc_alive(proc) else "")
        jc = zac.jclient
        for cref, cid in self.chains.items():
            chain = cm.get_chain(cid)
            if chain.is_modulation():
                continue
            if chain.is_midi_out():
                # (no audio: its MIDI to its output devices, those there now)
                there = [o for o in chain.get_midi_out_devices() if zac._midi_dst_port(o)]
                self.check(f"chain {cref}: a MIDI-out chain", True,
                           f"outputs {chain.midi_out}, devices present: {there}")
                if not there and chain.get_midi_out_devices():
                    self.warnings.append(f"chain {cref}: no output device present ({chain.get_midi_out_devices()})")
                continue
            strip = chain.zynmixer_proc
            self.check(f"chain {cref} has its mixer strip", strip is not None and strip.eng_code == "MI",
                       "" if strip is not None else "no MI strip: the synth has no audio path")
            if strip is None or jc is None or not chain.synth_slots:
                continue
            synth = chain.synth_slots[0][0]
            # (audio_slots: the effects before the strip are pre-fader, those after it post-fader)
            flat = [p for slot in chain.audio_slots for p in slot if p.type != "Modulator"]
            pre = flat[:flat.index(strip)] if strip in flat else flat
            post = flat[flat.index(strip) + 1:] if strip in flat else []
            # the synth through the pre-fader effects to zynmixer; a post-fader effect from zynmixer's
            # strip output on to zynmixer (the main bus) or the system playback

            def problems():
                out = []
                r = self.audio_reach(jc, jack_client(synth))
                if not any(c.startswith("zynmixer") for c in r):
                    out.append(f"{jack_client(synth)} reaches {sorted(r)}, not zynmixer")
                out += [f"{jack_client(f)} (pre-fader) not on the way" for f in pre if jack_client(f) not in r]
                for f in post:
                    rf = self.audio_reach(jc, jack_client(f))
                    ins = jc.get_ports(f"^{re.escape(jack_client(f))}:", is_audio=True, is_input=True)
                    if not any(jc.get_all_connections(p) for p in ins):
                        out.append(f"{jack_client(f)} (post-fader) has no input")
                    if not any(c.startswith(("zynmixer", "system")) for c in rf if c != jack_client(f)):
                        out.append(f"{jack_client(f)} (post-fader) reaches {sorted(rf)}")
                return out
            self.wait(f"the audio of chain {cref} to reach zynmixer", lambda: not problems())
            p = problems()
            self.check(f"chain {cref}: audio reaches zynmixer" + (f" through {len(pre)} pre-fader, "
                       f"{len(post)} post-fader effects" if pre or post else ""), not p, "; ".join(p))
        for cref, cid in self.chains.items():
            chain = cm.get_chain(cid)
            if getattr(chain, "per_note", False):
                st = m.per_note_status(chain)
                self.check(f"chain {cref}: per-note modulation running", st.endswith("voices"), st)
        # clip lanes modulators: rendered, zynseq's ring of note-on records attached (docs/zynmod.md "Clip lanes")
        for ref, proc in self.procs.items():
            if getattr(getattr(proc, "engine", None), "kind", None) != "Lanes" or not hasattr(m, "lanes_info"):
                continue
            info = self.wait(f"the clip lanes ring of {ref}", lambda proc=proc: (m.lanes_info(proc) or {}).get("ring"))
            why = "" if info else ("not rendered (no renderer?)" if m.lanes_info(proc) is None else "no ring")
            self.check(f"clip lanes {ref}: rendered, zynseq's ring attached", bool(info), why)
        for b, binding in getattr(self, "bindings", []):
            name = f"binding {b['source']} -> {b['target']}"
            live = binding in m.bindings
            path, latency, reason = m.binding_path(binding) if live else ("", "", "gone")
            exp = b.get("expect") or {}
            ok = live and latency != "" and all(
                {"path": path, "latency": latency}[k] == v for k, v in exp.items())
            self.check(name, ok, f"path {path}, latency {latency or '-'}" + (f", {reason}" if reason else "") +
                       (f" (expected {exp})" if exp else ""))
        titles = [z.get("title") for z in self.sm.zs3.values()]
        for z in self.spec.get("zs3") or []:
            self.check(f"ZS3 {z.get('title')} saved", z.get("title") in titles, f"ZS3s: {titles}")
        self.res["ids"] = {"chains": dict(self.chains), "processors": {k: p.id for k, p in self.procs.items()}}

    def save(self):
        name = self.spec["name"]
        if SAVE:
            self.sm.save_snapshot(SAVE)
            self.res["saved"] = SAVE
        if INSTALL:
            from zynconf import zynthian_paths
            import shutil
            bank = os.path.join(zynthian_paths.my_data_dir, "snapshots", INSTALL)
            if not os.path.isdir(bank):
                self.errors.append(f"install: no snapshot bank {bank}")
                return
            existing = os.listdir(bank)
            same = [n for n in existing if re.match(rf"^\d{{3}}-{re.escape(name)}\.zss$", n)]
            dest = os.path.join(bank, same[0] if same else next_bank_file(existing, name))
            if SAVE:
                shutil.copyfile(SAVE, dest)
            else:
                self.sm.save_snapshot(dest)
            self.res["installed"] = dest


def run():
    res = {"ok": False, "mode": MODE, "errors": [], "warnings": [], "checks": []}
    try:
        spec = load_spec(SPEC)
        errors, _ = validate_spec(spec)
        res["errors"].extend(errors)
        res["name"] = spec.get("name") if isinstance(spec, dict) else None
        if not errors:
            b = Builder(spec, res)
            b.resolve_plugins()
            if MODE == "build" and not res["errors"]:
                b.build()
                if not res["errors"]:
                    b.verify()
                    # (built, a check failed: "verify"; make_performance.sh exits 1 then, 2 when it didn't build)
                    if res["errors"]:
                        res["failed"] = "verify"
                if not res["errors"]:
                    b.save()
    except Exception:
        res["errors"].append("exception: " + traceback.format_exc())
        res.pop("failed", None)
    res["ok"] = not res["errors"]
    if not res["ok"] and "failed" not in res:
        # "missing": every problem is a plugin or engine that isn't installed (make_performance.sh exits 3)
        nmiss = sum(1 for e in res["errors"] if " not found: " in e and any(repr(m) in e for m in res.get("missing", ())))
        res["failed"] = "missing" if res.get("missing") and nmiss == len(res["errors"]) else "build"
    tmp = OUTPUT + ".part"
    with open(tmp, "w") as f:
        json.dump(res, f, indent=1, default=str)
    os.rename(tmp, OUTPUT)


if __name__ == "__zyninject__":
    # (off the UI's event loop: the build waits for processes, the renderer and JACK)
    threading.Thread(target=run, name="make_performance", daemon=True).start()
