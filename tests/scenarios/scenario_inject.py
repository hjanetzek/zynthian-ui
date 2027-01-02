# The zynthian side of a scenario (tests/scenarios/README.md), run inside the running UI by tools/zyninject.sh:
#   ACTION "prepare": the chains' ports (the expanders' input/output, the synths' MIDI inputs, zmops, MIDI outputs)
#   ACTION "start":   the player's device (its zmip; "MPE device" on if asked), the active chain, the expanders'
#                     counters before; then (a thread) GO for the player and the timed ops
#   ACTION "stats":   the expanders' counters and voices after, the ops' log, the sequencer states
# ARGS: a JSON file with the action's arguments (written by tests/scenarios/run_scenarios.py).
OUTPUT = "/tmp/scenario-inject-result.json"
ACTION = "prepare"
ARGS = "/tmp/scenario-inject-args.json"
OPS_LOG = "/tmp/scenario-ops.json"
ZMIP = None         # (the player's device, for the ops: set by start)

import json
import os
import threading
import time
import traceback


def _sm():
    from zyngui import zynthian_gui_config as cfg
    return cfg.zyngui.state_manager


def _chain(cm, cid):
    return cm.get_chain(int(cid))


def clapjack_note_stats(sm, cid):
    """The chain's clapjack counters (N3): its note ring's ("notes stats" -> "#NOTE> ring stats ...": clapjack_*) and its
    automation ring's ("automation stats" -> "#AUT> stats ...": clapjack_aut_*); {} without a clapjack"""
    chain = _chain(sm.chain_manager, cid)
    for slot in getattr(chain, "synth_slots", None) or []:
        for proc in slot:
            eng = getattr(proc, "engine", None)
            if eng is None or not hasattr(eng, "note_ring_stats") or not getattr(eng, "proc", None):
                continue
            out = {}
            for attr, cmd, prefix in (("note_ring_stats", "notes stats", "clapjack_"),
                                      ("automation_stats", "automation stats", "clapjack_aut_")):
                setattr(eng, attr, {})
                eng.proc_cmd(cmd)
                t0 = time.monotonic()
                while not getattr(eng, attr, None) and time.monotonic() - t0 < 2:
                    time.sleep(0.02)
                for k, v in (getattr(eng, attr, None) or {}).items():
                    try:
                        out[f"{prefix}{k}"] = int(v)
                    except ValueError:
                        pass
            return out
    return {}


def expander_infos(sm, chains):
    """The chains' expanders (zynmod_expander_info) and their clapjacks' note ring counters (clapjack_*)"""
    m = sm.modulation
    out = {}
    for ref, cid in chains.items():
        info = m.expander_info(int(cid))
        if info is not None:
            info = dict(info, **clapjack_note_stats(sm, cid))
        out[ref] = info
    return out


NORNS_TEST_SCRIPTS = "/usr/share/norns-test-scripts"   # norns-test-scripts: <name>/ and amenbreak-audio/, -data/


def norns_scripts(args):
    """The norns scripts a scenario needs ("NR/<name>" engines, args names) in the norns home: each missing
    dust/code/<name> a link to norns-test-scripts' <name>; its <name>-audio / <name>-data copied into
    dust/audio/<name> and dust/data/<name> when missing (scripts write there: amenbreak); then zynthian's
    engine list read again (the NR/<name> entries are made at its load). {name: what was done}"""
    import shutil
    from zyngine import zynthian_lv2
    from zyngine.zynthian_engine_norns import zynthian_engine_norns as E
    dust = f"{E.home_dir}/dust"
    out = {}
    for name in args.get("names", []):
        done = []
        code, src = f"{dust}/code/{name}", f"{NORNS_TEST_SCRIPTS}/{name}"
        if not os.path.exists(code) and os.path.isdir(src):
            os.makedirs(f"{dust}/code", exist_ok=True)
            os.symlink(src, code)
            done.append("code linked")
        for kind in ("audio", "data"):
            dst, src = f"{dust}/{kind}/{name}", f"{NORNS_TEST_SCRIPTS}/{name}-{kind}"
            if not os.path.exists(dst) and os.path.isdir(src):
                shutil.copytree(src, dst)
                done.append(f"{kind} copied")
        out[name] = done or ("there" if os.path.exists(code) else "missing")
    if any(v not in ("there", "missing") for v in out.values()):
        zynthian_lv2.load_engines()
        _sm().chain_manager.get_engine_info()
    return out


# What a scenario's "needs" names, as Python modules zynthian imports (else the name itself as a module)
NEEDS_MODULES = {"ease-mpe": "ease_mpe"}


def needs(args):
    """The scenario's needs (args names: "ease-mpe", ...) that this zynthian lacks: {"missing": [...]}"""
    import importlib.util
    missing = []
    for name in args.get("names", []):
        try:
            found = importlib.util.find_spec(NEEDS_MODULES.get(name, name)) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(name)
    return {"missing": missing}


def prepare(args):
    sm = _sm()
    cm, m = sm.chain_manager, sm.modulation
    routes = {cid: (xin, xout) for cid, xin, xout in m.get_renderer_expander_routes()}
    out = {"chains": {}, "pid": os.getpid()}
    for ref, cid in args["chains"].items():
        chain = _chain(cm, cid)
        if chain is None:
            out["chains"][ref] = None
            continue
        synth = chain.synth_slots[0][0] if chain.synth_slots else None
        synth_in, synth_audio = None, []
        if synth is not None:
            from zynautoconnect import zynthian_autoconnect as zac
            ports = zac._get_ports(synth.get_jackname(True), is_midi=True, is_input=True)
            synth_in = ports[0].name if ports else None
            # (an engine whose JACK name is its MIDI port names its audio client: norns' crone-N)
            audio_client = getattr(synth.engine, "audio_jackclient", None) or synth.get_jackname(True)
            synth_audio = [p.name for p in zac._get_ports(audio_client, is_audio=True, is_output=True)]
        xin, xout = routes.get(int(cid), (None, None))
        from zynautoconnect import zynthian_autoconnect as zac
        xin_sources = []
        if xin and zac.jclient is not None:
            xin_sources = [p.name for p in zac.jclient.get_all_connections(xin)]
        out["chains"][ref] = {
            "chain_id": int(cid), "zmop": chain.zmop_index, "midi_chan": chain.midi_chan,
            "midi_out": [o for o in chain.midi_out], "per_note": m.per_note_status(chain),
            "expander_in": xin, "expander_in_sources": xin_sources, "expander_out": xout, "synth": synth.eng_code if synth else None,
            "synth_in": synth_in, "synth_audio_out": synth_audio, "midi_tools": [p.eng_code for slot in chain.midi_slots for p in slot],
            # (what the UI's loading indicator shows for the synth now: engine.get_loading, None: loaded)
            "loading": (synth.engine.get_loading(synth) if synth is not None and callable(getattr(synth.engine, "get_loading", None))
                        else None)}
    return out


def find_zmip(port_name):
    from zynautoconnect import zynthian_autoconnect as zac
    for i, port in enumerate(zac.devices_in):
        if port is not None and getattr(port, "name", None) == port_name:
            return i
    return None


def run_op(sm, op, chains):
    from zyncoder.zyncore import lib_zyncore
    cm = sm.chain_manager
    kind = op["op"]
    if kind == "transpose":
        chain = _chain(cm, chains[op["chain"]])
        lib_zyncore.zmop_set_transpose_octave(chain.zmop_index, int(op.get("octave", 0)))
        lib_zyncore.zmop_set_transpose_semitone(chain.zmop_index, int(op.get("semitone", 0)))
        return {"zmop": chain.zmop_index}
    if kind == "note_range":
        chain = _chain(cm, chains[op["chain"]])
        lib_zyncore.zmop_set_note_low(chain.zmop_index, int(op["low"]))
        lib_zyncore.zmop_set_note_high(chain.zmop_index, int(op["high"]))
        return {"zmop": chain.zmop_index}
    if kind in ("seq_play", "seq_stop"):
        zs = sm.zynseq
        ls = zs.libseq
        seq = int(op["sequence"])
        if kind == "seq_play":
            ls.setSequenceRepeat(zs.scene, 0, seq, int(op.get("repeat", 1)))
            ls.setPlayState(zs.scene, 0, seq, 2)          # STARTING
        else:
            ls.setPlayState(zs.scene, 0, seq, 3)          # SEQ_STOPPING
        return {"state": ls.getPlayState(zs.scene, 0, seq)}
    if kind == "tempo":
        sm.zynseq.set_tempo(float(op["bpm"]))
        return {}
    if kind == "load_snapshot":
        t = time.monotonic()
        ok = sm.load_snapshot(op["path"])
        return {"ok": bool(ok) if ok is not None else None, "seconds": round(time.monotonic() - t, 3)}
    if kind in ("record_start", "record_stop"):
        # as the pattern editor's record: its pattern selected, MIDI record on, the sequence playing
        zs = sm.zynseq
        ls = zs.libseq
        seq = int(op["sequence"])
        if kind == "record_start":
            pattern = ls.getPattern(zs.scene, 0, seq, 0, 0)
            ls.selectPattern(pattern)
            ls.enableMidiRecord(True)
            ls.setSequenceRepeat(zs.scene, 0, seq, int(op.get("repeat", 1)))
            ls.setPlayState(zs.scene, 0, seq, 2)
            return {"pattern": pattern, "record": bool(ls.isMidiRecord())}
        ls.enableMidiRecord(False)
        ls.setPlayState(zs.scene, 0, seq, 3)
        return {"record": bool(ls.isMidiRecord())}
    if kind == "record_offset":
        # the recording offset of the player's device (as MIDI input options -> recording offset)
        zmip = op.get("zmip", ZMIP)
        sm.zynseq.set_record_offset(zmip, int(op["frames"]))
        return {"zmip": zmip, "offset": sm.zynseq.get_record_offset(zmip)}
    if kind == "save_snapshot":
        sm.save_snapshot(op["path"])
        return {"saved": os.path.exists(op["path"])}
    if kind == "mpe_input_here":
        # Chain options -> MPE input here: the MPE devices (the player's, marked "MPE device") only to the chain
        return {"routed": cm.route_mpe_input(_chain(cm, chains[op["chain"]]), "here")}
    if kind == "per_note":
        # the chain's per-note settings (chain options -> Per-note modulation), e.g. {mpe_input: true}
        kw = {k: op[k] for k in ("voices", "legato", "mpe_input", "bend_range", "master_bend_range", "retrigger",
                                 "follow_tool_notes", "mpe_zone") if k in op}
        return {"ok": cm.set_chain_per_note(int(chains[op["chain"]]), on=op.get("on", True), **kw)}
    if kind in ("norns_ready", "surface_shown", "norns_errors", "norns_param", "norns_log"):
        return norns_op(cm, op, chains)
    if kind == "sleep":
        time.sleep(float(op["seconds"]))
        return {}
    if kind == "all_notes_off":
        lib_zyncore.ui_send_all_notes_off()
        return {}
    raise ValueError(f"unknown op {kind!r}")


# norns (zyngine/zynthian_engine_norns.py): its chain's engine, the script's start, a controller's pad mode

NORNS_ERRORS = {}   # chain ref => the norns log's Lua errors counted at norns_ready
NORNS_LINES = {}    # chain ref => the norns log's lines at norns_ready


def _norns(cm, ref, chains):
    chain = _chain(cm, chains[ref])
    for slot in chain.synth_slots:
        for proc in slot:
            if getattr(proc.engine, "nickname", None) == "NR":
                return proc, proc.engine
    raise ValueError(f"chain {ref}: no norns")


def _norns_log(engine):
    try:
        with open(f"{engine.home_dir}/norns-{engine.instance}.log", errors="replace") as f:
            return [line.rstrip() for line in f]
    except OSError:
        return []


def _norns_log_errors(engine):
    """The Lua errors in the norns' log so far ("lua: ..." lines)"""
    try:
        with open(f"{engine.home_dir}/norns-{engine.instance}.log", errors="replace") as f:
            return [line.rstrip() for line in f if line.startswith("lua: ")]
    except OSError:
        return []


def norns_op(cm, op, chains):
    """norns_ready {chain, timeout, settle}: the script runs with its parameters, its values unchanged for
    settle seconds (default 1: a script's init may still load from a clock, amenbreak its samples, before its
    grid works) (and its grid surface host, if grid: true); surface_shown {chain, section, shown, port}: a controller shows (or no more) the engine's surface
    section (its pad mode), waiting until autoconnect connected port to the norns' "grid in" (or disconnected);
    norns_param {chain, id, value}: a script parameter (/param); norns_errors {chain}: raises if the norns' log
    got Lua errors since norns_ready; norns_log {chain, match, min}: the log's lines since norns_ready holding
    match (a test script's prints, e.g. "ZYNTEST in"), raises below min"""
    kind = op["op"]
    proc, eng = _norns(cm, op["chain"], chains)
    timeout = float(op.get("timeout", 120))
    t0 = time.monotonic()
    if kind == "norns_ready":
        # (the loading states the UI shows, engine.get_loading: in the order seen; loaded: none left)
        seen = []
        while time.monotonic() - t0 < timeout:
            eng.shm.t_check = 0
            state = eng.get_loading(proc)
            if state is not None and (not seen or seen[-1] != state):
                seen.append(state)
            settled = time.monotonic() - getattr(eng, "values_t", 0.0) >= float(op.get("settle", 1.0))
            if eng.script_running() and eng.records and settled and (not op.get("grid") or eng.get_surface_sections(proc)):
                NORNS_ERRORS[op["chain"]] = len(_norns_log_errors(eng))
                NORNS_LINES[op["chain"]] = len(_norns_log(eng))
                left = eng.get_loading(proc)
                if op.get("loaded", True) and left is not None:
                    raise AssertionError(f"norns {eng.instance}: the script runs, but loading says {left!r}")
                return {"instance": eng.instance, "seconds": round(time.monotonic() - t0, 1),
                        "params": len(eng.records), "loading_seen": seen}
            time.sleep(0.2)
        raise TimeoutError(f"norns {eng.instance}: the script isn't running after {timeout} s (loading seen {seen})")
    if kind == "surface_shown":
        on = bool(op.get("shown", True))
        eng.surface_shown(proc, op.get("section", "grid"), on)
        dst = f"matron-midi-{eng.instance}:grid in"
        from zynautoconnect import zynthian_autoconnect as zac
        while time.monotonic() - t0 < float(op.get("timeout", 10)):
            conns = [p.name for p in zac.jclient.get_all_connections(dst)]
            if (op.get("port") in conns) == on if op.get("port") else bool(conns) == on:
                return {"grid_in": conns}
            time.sleep(0.05)
        raise TimeoutError(f"{dst}: not {'connected' if on else 'disconnected'} ({conns})")
    if kind == "norns_param":
        sym = op["id"]
        zctrl = proc.controllers_dict[sym]
        zctrl.set_value(op["value"])
        return {sym: zctrl.value}
    if kind == "norns_log":
        lines = [line for line in _norns_log(eng)[NORNS_LINES.get(op["chain"], 0):] if op["match"] in line]
        if len(lines) < int(op.get("min", 1)):
            raise AssertionError(f"{len(lines)} lines with {op['match']!r} (want >= {op.get('min', 1)}): {lines[:4]}")
        return {"lines": len(lines), "first": lines[:6]}
    if kind == "norns_errors":
        errors = _norns_log_errors(eng)[NORNS_ERRORS.get(op["chain"], 0):]
        if errors:
            raise AssertionError(f"{len(errors)} Lua errors: " + " | ".join(errors[:3]))
        return {"errors": 0}
    raise ValueError(kind)


def timeline(args):
    """(a thread) GO for the player, then each op at its time (seconds after GO); the log to OPS_LOG"""
    sm = _sm()
    log = []
    try:
        t0 = time.monotonic()
        with open(args["go"], "w") as f:
            f.write("go\n")
        for op in sorted(args.get("ops", []), key=lambda o: float(o.get("at", 0))):
            wait = float(op.get("at", 0)) - (time.monotonic() - t0)
            if wait > 0:
                time.sleep(wait)
            entry = {"op": op, "t": round(time.monotonic() - t0, 3)}
            try:
                entry["result"] = run_op(sm, op, args["chains"])
            except Exception:
                entry["error"] = traceback.format_exc()
            log.append(entry)
    finally:
        with open(OPS_LOG + ".part", "w") as f:
            json.dump(log, f, default=str)
        os.rename(OPS_LOG + ".part", OPS_LOG)


def start(args):
    sm = _sm()
    cm = sm.chain_manager
    out = {}
    try:
        os.remove(OPS_LOG)
    except OSError:
        pass
    if args.get("device_port"):
        zmip = find_zmip(args["device_port"])
        out["zmip"] = zmip
        if zmip is not None:
            from zynautoconnect import zynthian_autoconnect as zac
            out["device_uid"] = zac._zmip_uid(zmip)
        if zmip is not None and args.get("mpe_device"):
            from zynautoconnect import zynthian_autoconnect as zac
            out["mpe_device"] = zac.set_mpe_device(zmip, True)
            if args.get("mpe_zone"):
                # (the device's zone layout: lower, upper, both, auto)
                out["mpe_zone"] = zac.set_mpe_device_zone(zmip, args["mpe_zone"])
            time.sleep(0.5)       # (the routes with the next autoconnect pass)
        if zmip is not None and args.get("repeat_key"):
            from zynautoconnect import zynthian_autoconnect as zac
            out["repeat_key"] = zac.set_repeat_key(zmip, args["repeat_key"])
    global ZMIP
    ZMIP = out.get("zmip")
    if args.get("active_chain") is not None:
        cm.set_active_chain_by_id(int(args["chains"][args["active_chain"]]))
    for op in args.get("before", []):
        out.setdefault("before", []).append(run_op(sm, op, args["chains"]))
    out["expanders_before"] = expander_infos(sm, args["chains"])
    threading.Thread(target=timeline, args=(args,), name="scenario-timeline", daemon=True).start()
    return out


def stats(args):
    sm = _sm()
    out = {"expanders": expander_infos(sm, args["chains"]), "pid": os.getpid()}
    t0 = time.monotonic()
    while not os.path.exists(OPS_LOG) and time.monotonic() - t0 < 30:
        time.sleep(0.1)
    try:
        with open(OPS_LOG) as f:
            out["ops"] = json.load(f)
    except OSError:
        out["ops"] = None
    zs = sm.zynseq
    for seq in args.get("patterns") or []:
        pattern = zs.libseq.getPattern(zs.scene, 0, int(seq), 0, 0)
        data = zs.get_pattern_data(pattern)
        out.setdefault("patterns", {})[str(seq)] = {
            "pattern": pattern, "steps": zs.libseq.getSteps() if hasattr(zs.libseq, "getSteps") else None,
            "events": [{"step": e[0], "offset": e[1], "duration": e[2], "command": e[3], "key": e[4], "vel": e[6]}
                       for e in data.get("events", [])]}
    if args.get("zmip") is not None:
        zs.set_record_offset(int(args["zmip"]), 0)
    if args.get("device_port") and args.get("mpe_device"):
        # (the device is gone: its option back to the default for the next scenario)
        from zynautoconnect import zynthian_autoconnect as zac
        uid = args.get("device_uid")
        if uid:
            zac.set_mpe_device_uid(uid, None)
            zac.set_mpe_zone_uid(uid, None)
    uid = args.get("device_uid")
    if uid:
        from zynautoconnect import zynthian_autoconnect as zac
        zac.set_repeat_key_uid(uid, None)
    return out


def run():
    res = {"ok": False}
    try:
        with open(ARGS) as f:
            args = json.load(f)
        res["result"] = {"prepare": prepare, "start": start, "stats": stats, "norns_scripts": norns_scripts,
                         "needs": needs}[ACTION](args)
        res["ok"] = True
    except Exception:
        res["error"] = traceback.format_exc()
    with open(OUTPUT + ".part", "w") as f:
        json.dump(res, f, default=str)
    os.rename(OUTPUT + ".part", OUTPUT)


if __name__ == "__zyninject__":
    threading.Thread(target=run, name="scenario-inject", daemon=True).start()
