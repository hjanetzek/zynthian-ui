#!/usr/bin/env python3
"""The scenario runner (tests/scenarios/README.md), on the host. Started by run_scenarios.sh, which resolves the
target (as the other tools: --vm NAME, -H HOST -u USER) into the environment: SCN_TARGET (user@host), SCN_PORT,
SCN_SSH_OPTS, SCN_COMMON (the target options for zyninject.sh / make_performance.sh, one per line), SCN_LOCAL (-L:
this machine, sh -c and copies instead of ssh and scp).

Per scenario: build its performance (tools/performance/make_performance.sh: the UI's own code paths, verified),
the chains' ports (scenario_inject.py prepare), the player/recorder on the target (scenario_jack.py) with its
device connected by zynthian's autoconnect, GO and the timed ops (scenario_inject.py start), the counters after
(stats), the checks (checks.py). Results: RESULTS/<scenario>/ (the spec, the snapshot, the build log, the
player's plan and captures, the MIDI as text, the stats, result.json) and RESULTS/report.md, RESULTS/summary.json.
Exit code: 0 all that ran passed, 1 a check failed (also make_performance's verification: the performance built, a
check of it failed), 2 a scenario didn't run (no target, the build failed, the device, the player). A scenario whose
plugins aren't installed on the target (make_performance's exit code 3) is "not run": counted apart, not a failure.
A scenario that failed with xruns in its capture (the player's count) runs once more (--no-xrun-retry: not): passing
then, it passes ("retried after N xruns"); failing with xruns again, it is "not run (xruns)", counted apart as the
plugins' not run; failing without xruns, it fails."""

import argparse
import datetime
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import checks  # noqa: E402

import yaml  # noqa: E402

REMOTE = "/tmp/zyn-scenario"
CLIENT = "zyn-scenario"
DEVICE = "keys"


class Target:
    def __init__(self):
        self.target = os.environ["SCN_TARGET"]
        self.port = os.environ.get("SCN_PORT") or ""
        self.opts = shlex.split(os.environ.get("SCN_SSH_OPTS", ""))
        self.common = [a for a in os.environ.get("SCN_COMMON", "").split("\n") if a]
        # --local (-L): this machine, without SSH (inside the VM or the CI container)
        self.local = bool(os.environ.get("SCN_LOCAL"))

    def ssh_cmd(self, cmd):
        if self.local:
            return ["sh", "-c", cmd]
        return ["ssh", *self.opts, *(["-p", self.port] if self.port else []), self.target, cmd]

    def sh(self, cmd, check=True, timeout=120):
        r = subprocess.run(self.ssh_cmd(cmd), capture_output=True, text=True, timeout=timeout)
        if check and r.returncode:
            raise RuntimeError(f"on the target: {cmd}: {r.stderr.strip() or r.stdout.strip()}")
        return r.stdout

    def put(self, src, dst):
        if self.local:
            shutil.copy(src, dst)
            return
        subprocess.run(["scp", "-q", *self.opts, *(["-P", self.port] if self.port else []), str(src),
                        f"{self.target}:{dst}"], check=True, timeout=60)

    def get(self, src, dst):
        if self.local:
            shutil.copy(src, dst)
            return
        subprocess.run(["scp", "-q", *self.opts, *(["-P", self.port] if self.port else []),
                        f"{self.target}:{src}", str(dst)], check=True, timeout=60)

    def inject(self, action, args, outdir, timeout=120):
        """scenario_inject.py ACTION with ARGS (a dict) inside the running zynthian: its result"""
        local = outdir / f"inject-{action}-args.json"
        local.write_text(json.dumps(args, indent=1))
        remote = f"{REMOTE}/inject-{action}-args.json"
        self.put(local, remote)
        r = subprocess.run([str(REPO / "tools/zyninject.sh"), *self.common, "-t", str(timeout),
                            "-s", f'ACTION="{action}"', "-s", f'ARGS="{remote}"',
                            str(HERE / "scenario_inject.py")], capture_output=True, text=True, timeout=timeout + 30)
        (outdir / f"inject-{action}.json").write_text(r.stdout + (("\n# stderr\n" + r.stderr) if r.stderr else ""))
        if r.returncode:
            raise RuntimeError(f"inject {action}: {r.stderr.strip() or r.stdout.strip()}")
        res = json.loads(r.stdout)
        if not res.get("ok"):
            raise RuntimeError(f"inject {action}: {res.get('error')}")
        return res["result"]


class BuildCheckFailed(Exception):
    """The performance built, but make_performance's verification failed (its exit code 1): the scenario's
    checks failed (exit code 1), not "didn't run" (2)"""

    def __init__(self, checks, text):
        super().__init__(text)
        self.checks = checks


class NotRun(Exception):
    """The scenario's plugins aren't installed on the target (make_performance's exit code 3): it didn't run, counted
    apart, not a failure"""

    def __init__(self, missing):
        super().__init__("not installed: " + ", ".join(missing))
        self.missing = missing


def build_checks(result):
    """make_performance's failed checks (its --result JSON) as checks.py results"""
    warnings = "; ".join(result.get("warnings") or [])
    return [{"check": "build", "title": f"build: {c['check']}", "ok": False, "measured": c.get("detail") or "failed",
             "expected": None, "detail": warnings} for c in result.get("checks") or [] if not c.get("ok")]


def build_performance(t, sc, outdir, args):
    """The scenario's performance, built and verified by make_performance.sh: the chain ids by spec id. Its exit code
    1 (built, a verification check failed): BuildCheckFailed; 3 (plugins not installed): NotRun; any other failure:
    RuntimeError (an error: didn't run)"""
    spec = dict(sc["performance"])
    spec.setdefault("name", f"scenario-{sc['name']}")
    path = outdir / "performance.yaml"
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    rpath = outdir / "build-result.json"
    rpath.unlink(missing_ok=True)
    cmd = [str(REPO / "tools/performance/make_performance.sh"), *t.common, "-o", str(outdir / f"{spec['name']}.zss"),
           "--result", str(rpath), *(["--enable"] if args.enable else []), str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=400)
    (outdir / "build.log").write_text(r.stdout + r.stderr)
    try:
        result = json.loads(rpath.read_text())
    except (OSError, ValueError):
        result = {}
    if r.returncode == 3 and result.get("missing"):
        raise NotRun(result["missing"])
    if r.returncode == 1 and build_checks(result):
        raise BuildCheckFailed(build_checks(result), (r.stdout + r.stderr).strip())
    if r.returncode:
        raise RuntimeError("the performance didn't build:\n" + (r.stdout + r.stderr).strip())
    ids = None
    for line in r.stdout.splitlines():
        if line.strip().startswith("ids: "):
            ids = json.loads(line.strip()[5:])
    if not ids:
        raise RuntimeError("the build printed no ids")
    return ids


def resolve_capture(src, ports):
    """A capture source: [JACK output port names] from a port name, or {expander_out: chain ref} (what the synth
    gets), {expander_in: chain ref} (the sources connected to the expander's input: what reaches it)"""
    if isinstance(src, str):
        return [src]
    (what, ref), = src.items()
    info = ports["chains"].get(ref) or {}
    if what == "zmop_out":
        # the router's output of the chain's zmop (stable across snapshot loads, unlike the expander's ports)
        if info.get("zmop") is None:
            raise RuntimeError(f"capture {src}: chain {ref} has no zmop")
        return [f"ZynMidiRouter:ch{info['zmop']}_out"]
    key = {"expander_in": "expander_in_sources"}.get(what, what)
    port = info.get(key)
    if not port:
        raise RuntimeError(f"capture {src}: chain {ref} has no {key} ({info})")
    return port if isinstance(port, list) else [port]


def midi_text(capture, rate):
    lines = []
    for frame, kind, chan, a, b in checks.messages(capture):
        what = {"on": f"note-on  {checks.note_name(a):4} vel {b}", "off": f"note-off {checks.note_name(a):4} vel {b}",
                "cc": f"cc {a} = {b}", "pp": f"poly pressure {checks.note_name(a)} = {b}", "cp": f"pressure {a}",
                "bend": f"bend {a - 8192:+d}", "pc": f"program {a}"}.get(kind, f"{kind} {a} {b}")
        lines.append(f"{frame:9d} {frame / rate:8.4f}s ch{chan:<2d} {what}")
    return "\n".join(lines) + "\n"


def run_scenario(t, sc, outdir, args):
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "scenario.yaml").write_text(yaml.safe_dump(sc, sort_keys=False))
    res = {"name": sc["name"], "title": sc.get("title", sc["name"]), "started": time.strftime("%H:%M:%S")}
    t.sh(f"rm -rf {REMOTE}; mkdir -p {REMOTE}")
    # (what the scenario needs besides its plugins, "needs: [ease-mpe]": not there => it didn't run, as for a
    # plugin that isn't installed)
    if sc.get("needs"):
        missing = t.inject("needs", {"names": list(sc["needs"])}, outdir).get("missing") or []
        if missing:
            raise NotRun(missing)
    # (norns scripts the performance uses, "NR/<name>": from norns-test-scripts into the norns home)
    nr = [str(c.get("synth"))[3:] for c in sc["performance"].get("chains", []) if str(c.get("synth", "")).startswith("NR/")]
    if nr:
        res["norns_scripts"] = t.inject("norns_scripts", {"names": nr}, outdir)
    chains = {k: int(v) for k, v in build_performance(t, sc, outdir, args)["chains"].items()}
    res["chains"] = chains
    time.sleep(float(sc.get("settle", 1.0)))
    ports = t.inject("prepare", {"chains": chains}, outdir)
    # (an engine that makes its JACK clients late, e.g. norns after its SuperCollider: the audio captures' ports
    # looked for again, up to ports_timeout seconds)
    wanted = [srcs["audio_out"] for srcs in (sc.get("capture") or {}).values()
              if isinstance(srcs, dict) and "audio_out" in srcs]
    t_ports = time.monotonic()
    loading = {}            # chain ref => the loading states seen meanwhile (engine.get_loading), in order

    def note_loading(p):
        for ref, c in (p.get("chains") or {}).items():
            state = (c or {}).get("loading")
            seen = loading.setdefault(ref, [])
            if state is not None and (not seen or seen[-1] != state):
                seen.append(state)
    note_loading(ports)
    while any(not (ports["chains"].get(c) or {}).get("synth_audio_out") for c in wanted) and \
            time.monotonic() - t_ports < float(sc.get("ports_timeout", 0)):
        time.sleep(1.0)
        ports = t.inject("prepare", {"chains": chains}, outdir)
        note_loading(ports)
    res["ports"] = ports
    res["loading_seen"] = {ref: seen for ref, seen in loading.items() if seen}
    inp = sc.get("input") or {}
    use_device = inp.get("device", True)
    # (a controller's own output instead of a keyboard: {client, port, controller: true}, e.g. DrivenByMoss's
    # dbm_<model>:host_out: not a physical port, so no input device of zynthian's; an engine routes it)
    controller = bool(inp.get("controller"))
    client_name, device_name = inp.get("client", CLIENT), inp.get("port", DEVICE)
    tempo = float(sc["performance"].get("tempo") or 120)
    events = checks.play_events(sc.get("play"), tempo)
    caps, own, dev_ports, audio = {}, {}, {}, {}
    for name, srcs in (sc.get("capture") or {}).items():
        if isinstance(srcs, dict) and "audio_out" in srcs:
            # (the chain's synth's first audio outputs: {audio_out: CHAIN, channels: N (default 2, its main pair)})
            audio[name] = ((ports["chains"].get(srcs["audio_out"]) or {}).get("synth_audio_out") or [])[
                :int(srcs.get("channels", 2))]
            if not audio[name]:
                raise RuntimeError(f"capture {srcs}: no audio outputs of its synth")
        elif isinstance(srcs, dict) and "port" in srcs and "client" in srcs:
            # (a port of a device client: "devices")
            dev_ports[name] = [srcs["client"], srcs["port"]]
        elif isinstance(srcs, dict) and "port" in srcs:
            own[name] = srcs["port"]
        else:
            caps[name] = [p for s in (srcs if isinstance(srcs, list) else [srcs]) for p in resolve_capture(s, ports)]
    player_ops = sc.get("player_ops") or []
    last = max([e[0] for e in events] + [float(o.get("at", 0)) for o in (sc.get("ops") or []) + player_ops] + [0])
    plan = {"client": client_name, "device": device_name if use_device else None, "device_physical": not controller,
            "events": events, "captures": caps, "ports": own,
            "audio": audio, "clients": sc.get("devices") or {}, "device_ports": dev_ports, "ops": player_ops,
            "ready": f"{REMOTE}/ready", "go": f"{REMOTE}/go", "tail": float(sc.get("tail", 1.0)),
            "max_seconds": last + 30}
    if not use_device:
        # (no events: the player only records; "done" when the ops are)
        plan["events"] = []
        plan["tail"] = last + float(sc.get("tail", 1.0))
    (outdir / "plan.json").write_text(json.dumps(plan, indent=1))
    t.put(HERE / "scenario_jack.py", f"{REMOTE}/scenario_jack.py")
    t.put(outdir / "plan.json", f"{REMOTE}/plan.json")
    player = subprocess.Popen(t.ssh_cmd(f"cd {REMOTE} && PYTHONPATH=/usr/share/zynthian/python python3 "
                                        f"scenario_jack.py plan.json capture.json"),
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        t0 = time.monotonic()
        while t.sh(f"test -f {REMOTE}/ready && echo y || true").strip() != "y":
            if player.poll() is not None:
                raise RuntimeError("the player ended: " + player.stdout.read())
            if time.monotonic() - t0 > 40:
                raise RuntimeError("the player isn't ready (JACK?)")
            time.sleep(0.3)
        ready = json.loads(t.sh(f"cat {REMOTE}/ready"))
        if use_device and not controller and not ready["connected"]:
            raise RuntimeError(f"zynthian didn't connect the player's device {client_name}:{device_name}")
        # (the router's device slot, its aliases: autoconnect sets them a moment after the connection)
        time.sleep(float(inp.get("connect_settle", 1.0)))
        start_args = {"chains": chains, "go": f"{REMOTE}/go", "ops": sc.get("ops") or [],
                      "before": sc.get("before") or [], "active_chain": inp.get("active_chain"),
                      "device_port": f"{client_name}:{device_name}" if use_device and not controller else None,
                      "mpe_device": bool(inp.get("mpe_device")), "mpe_zone": inp.get("mpe_zone"),
                      "repeat_key": inp.get("repeat_key")}
        started = t.inject("start", start_args, outdir)
        res["start"] = {k: v for k, v in started.items() if k != "expanders_before"}
        if use_device and not controller and started.get("zmip") is None:
            raise RuntimeError(f"the device {client_name}:{device_name} has no zmip in zynthian")
        out, _ = player.communicate(timeout=last + 90)
        (outdir / "player.log").write_text(out or "")
        if player.returncode:
            raise RuntimeError(f"the player failed: {out}")
    finally:
        if player.poll() is None:
            player.kill()
    t.get(f"{REMOTE}/capture.json", outdir / "capture.json")
    cap = json.loads((outdir / "capture.json").read_text())
    for name, c in cap["captures"].items():
        (outdir / f"midi-{name}.txt").write_text(midi_text(c, cap["rate"]))
    audio = {}
    for name, files in (cap.get("audio") or {}).items():
        import numpy as np
        chans = []
        for fname in files:
            t.get(f"{REMOTE}/{fname}", outdir / fname)
            chans.append(np.fromfile(outdir / fname, dtype=np.float32))
        # (mono: the channels' mean)
        audio[name] = np.mean(chans, axis=0) if chans else np.zeros(0, np.float32)
    if cap.get("graph"):
        (outdir / "graph.txt").write_text("".join(f"{f:9d} {f / cap['rate']:8.4f}s {what:10} {' '.join(map(str, names))}\n"
                                                  for f, what, names in cap["graph"]))
    stats = t.inject("stats", {"chains": chains, "device_port": start_args["device_port"],
                               "mpe_device": start_args["mpe_device"], "device_uid": started.get("device_uid"),
                               "zmip": started.get("zmip"), "patterns": (sc.get("inspect") or {}).get("patterns")},
                     outdir)
    (outdir / "stats.json").write_text(json.dumps({"before": started.get("expanders_before"), **stats}, indent=1))
    ctx = {"captures": cap["captures"], "audio": audio, "rate": cap["rate"], "player": cap, "ops": stats.get("ops"),
           "player_ops": cap.get("ops"), "graph": cap.get("graph"), "pids": (ports.get("pid"), stats.get("pid")),
           "patterns": stats.get("patterns") or {}, "played": [[int(round(t * cap["rate"])), m] for t, m in events],
           "stats": {"before": started.get("expanders_before"), "after": stats.get("expanders")}}
    # (JACK xruns while the player ran, its captures' window: what a client wrote in an overrun cycle can be lost)
    res["xruns"] = cap.get("xruns")
    res["checks"] = checks.run_checks(sc, ctx)
    res["ok"] = all(c["ok"] is not False for c in res["checks"])
    return res


def fmt(v):
    if isinstance(v, (dict, list)):
        s = json.dumps(v)
    else:
        s = str(v)
    return s if len(s) <= 120 else s[:117] + "..."


def status(r):
    """pass, fail (a check, also the performance's verification), error (didn't run: the build, the device, the
    player), not_run (its plugins aren't installed, or it failed with xruns twice: counted apart, not a failure)"""
    if "missing" in r or r.get("not_run"):
        return "not_run"
    if r.get("ok"):
        return "pass"
    return "error" if "error" in r else "fail"


def counts(results):
    n = {"pass": 0, "fail": 0, "error": 0, "not_run": 0}
    for r in results:
        n[status(r)] += 1
    return n


def run_one(t, sc, outdir, args):
    """One run of the scenario: its result (a NotRun, BuildCheckFailed or other exception as its state)"""
    try:
        return run_scenario(t, sc, outdir, args)
    except NotRun as e:
        # (its plugins aren't installed: counted apart, not a failure)
        return {"name": sc["name"], "title": sc.get("title", ""), "ok": None, "missing": e.missing}
    except BuildCheckFailed as e:
        # (a check failed: exit code 1)
        return {"name": sc["name"], "title": sc.get("title", ""), "ok": False, "checks": e.checks,
                "build_log": str(e)}
    except Exception as e:
        return {"name": sc["name"], "title": sc.get("title", ""), "ok": False, "error": str(e)}


def run_with_retry(t, sc, outdir, args):
    """The scenario, run again once when it failed with xruns in its capture (not with --no-xrun-retry; the first
    run's files moved to OUTDIR-attempt1): passing then, a pass (retried); failing with xruns again, not run
    (xruns: what a client writes in an overrun cycle can be lost in JACK, outside zynthian); failing without
    xruns (or an error), that result. The result's "xruns": the count of each run, "retries": 0 or 1"""
    r = run_one(t, sc, outdir, args)
    r["xruns"] = [r.get("xruns")]
    r["retries"] = 0
    if getattr(args, "no_xrun_retry", False) or status(r) != "fail" or not r["xruns"][0]:
        return r
    print(f"   failed with {r['xruns'][0]} xruns: once more", flush=True)
    first = outdir.with_name(outdir.name + "-attempt1")
    shutil.rmtree(first, ignore_errors=True)
    if outdir.exists():
        outdir.rename(first)
    first.mkdir(parents=True, exist_ok=True)
    (first / "result.json").write_text(json.dumps(r, indent=1, default=str))
    r2 = run_one(t, sc, outdir, args)
    r2["xruns"] = r["xruns"] + [r2.get("xruns")]
    r2["retries"] = 1
    if status(r2) == "fail" and r2["xruns"][1]:
        r2["not_run"] = "xruns"
        r2["ok"] = None
    return r2


def xrun_note(r):
    """report.md's note on a scenario's xruns and its retry (empty: none)"""
    x = [n or 0 for n in r.get("xruns") or []]
    done = {"pass": "passed", "fail": "failed", "error": "errored", "not_run": "didn't run"}
    if r.get("not_run") == "xruns":
        return f"Failed with xruns in both runs ({x[0]} and {x[1]} xruns): didn't run"
    if r.get("retries"):
        return (f"Retried after {x[0]} xruns: the second run {done[status(r)]} "
                f"({f'{x[1]} xruns' if len(x) > 1 and x[1] else 'no xruns'})")
    if x and x[0]:
        return f"{done[status(r)].capitalize()} with {x[0]} xruns"
    return ""


def exit_code(results):
    """0: every scenario that ran passed (those whose plugins aren't installed don't count); 1: a check failed;
    2: a scenario didn't run for another reason (an error)"""
    n = counts(results)
    if n["error"]:
        return 2
    return 1 if n["fail"] else 0


def report(results, path, target):
    lines = [f"# Scenario tests {datetime.datetime.now():%Y-%m-%d %H:%M}", "", f"Target: `{target}`", ""]
    n = counts(results)
    ran = len(results) - n["not_run"]
    plugins = [r["name"] for r in results if "missing" in r]
    xr = [r["name"] for r in results if r.get("not_run") == "xruns"]
    why = ([f"plugins not installed: {', '.join(plugins)}"] if plugins else []) + \
        ([f"xruns in both runs: {', '.join(xr)}"] if xr else [])
    lines += [f"**{n['pass']}/{ran} scenarios passed**" + (f"; {n['not_run']} didn't run ({'; '.join(why)})"
                                                           if n["not_run"] else ""), ""]
    retried = [r for r in results if r.get("retries")]
    if retried:
        lines += ["Retried after xruns: " + ", ".join(
            f"{r['name']} ({' + '.join(str(x) for x in r['xruns'])} xruns, {status(r).upper().replace('_', ' ')})"
            for r in retried), ""]
    for r in results:
        state = status(r).upper().replace("_", " ")
        lines += [f"## {state}: {r['name']} — {r.get('title', '')}", ""]
        if "missing" in r:
            lines += ["Didn't run: not installed on the target: " + ", ".join(f"`{m}`" for m in r["missing"]), ""]
            continue
        if xrun_note(r):
            lines += [xrun_note(r) + ("; the second run's checks:" if r.get("not_run") == "xruns" else ""), ""]
        elif r.get("xruns") and r["xruns"][-1] is not None:
            lines += ["No xruns", ""]
        if "error" in r:
            lines += ["```", r["error"].strip(), "```", ""]
            continue
        lines += ["| | check | measured | expected | detail |", "|---|---|---|---|---|"]
        for c in r["checks"]:
            mark = "ok" if c["ok"] else ("FAIL" if c["ok"] is False else "info")
            lines.append(f"| {mark} | {c['title']} | `{fmt(c['measured'])}` | {fmt(c['expected'] or '')} | "
                         f"{fmt(c['detail'] or '')}{' — ' + c['note'] if c.get('note') else ''} |")
        lines.append("")
    path.write_text("\n".join(lines))
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=None)
    ap.add_argument("--enable", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--no-xrun-retry", action="store_true",
                    help="no second run of a scenario that failed with xruns (local debugging)")
    ap.add_argument("scenarios", nargs="*")
    args = ap.parse_args()
    files = sorted((HERE / "scenarios").glob("*.yaml"))
    if args.list:
        for f in files:
            sc = yaml.safe_load(f.read_text())
            print(f"{f.stem:32} {sc.get('title', '')}")
        return 0
    if args.scenarios:
        want = set(args.scenarios)
        files = [f for f in files if f.stem in want or any(f.stem.startswith(w) for w in want)] + \
            [Path(s) for s in args.scenarios if s.endswith(".yaml") and Path(s).exists()]
    results_dir = Path(args.results or f"/tmp/zyn-scenarios-{time.strftime('%Y%m%d-%H%M%S')}")
    results_dir.mkdir(parents=True, exist_ok=True)
    t = Target()
    results = []
    for f in files:
        sc = yaml.safe_load(f.read_text())
        sc.setdefault("name", f.stem)
        print(f"== {sc['name']}: {sc.get('title', '')}", flush=True)
        r = run_with_retry(t, sc, results_dir / sc["name"], args)
        (results_dir / sc["name"]).mkdir(parents=True, exist_ok=True)
        (results_dir / sc["name"] / "result.json").write_text(json.dumps(r, indent=1, default=str))
        results.append(r)
        if "missing" in r:
            print(f"   didn't run: not installed: {', '.join(r['missing'])}")
        elif "error" in r:
            print('   ERROR: ' + '\n          '.join(r['error'].strip().splitlines()[-6:]))
        else:
            for c in r["checks"]:
                mark = "ok  " if c["ok"] else ("FAIL" if c["ok"] is False else "info")
                print(f"   [{mark}] {c['title']}: {fmt(c['measured'])}" +
                      (f" (expected {c['expected']})" if c["expected"] and c["ok"] is not True else ""))
        note = xrun_note(r)
        print(f"   => {status(r).upper().replace('_', ' ')}" + (f" ({note})" if note else ""), flush=True)
    report(results, results_dir / "report.md", t.target + (f":{t.port}" if t.port else "") + (" (local)" if t.local else ""))
    n = counts(results)
    (results_dir / "summary.json").write_text(json.dumps(
        {"passed": n["pass"], "failed": n["fail"], "errors": n["error"], "not_run": n["not_run"],
         "not_run_xruns": sum(1 for r in results if r.get("not_run") == "xruns"),
         "retried": sum(1 for r in results if r.get("retries")),
         "scenarios": [{"name": r["name"], "status": status(r), "ok": r.get("ok"), "error": r.get("error"),
                        **({"missing": r["missing"]} if "missing" in r else {}),
                        **({"not_run": r["not_run"]} if "not_run" in r else {}),
                        "retries": r.get("retries", 0), "xruns": r.get("xruns") or []} for r in results]}, indent=1))
    why = [w for w, k in (("plugins not installed", lambda r: "missing" in r),
                          ("xruns in both runs", lambda r: r.get("not_run") == "xruns"))
           if any(map(k, results))]
    print(f"\n{n['pass']}/{len(results) - n['not_run']} passed" +
          (f", {n['not_run']} didn't run ({', '.join(why)})" if n["not_run"] else "") + f"; results: {results_dir}")
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
