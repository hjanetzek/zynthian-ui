"""tests/scenarios/run_scenarios.py and the tools' target options (no zynthian, no JACK): make_performance's exit codes
as the scenario's state (1: its verification failed = a failed check; 3: its plugins aren't installed = didn't run,
counted apart; else an error), the summary's counts and the exit code, --local (sh -c and copies instead of ssh and
scp; common.sh -L)."""

import importlib.util
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def rs(monkeypatch):
    pytest.importorskip("yaml")
    monkeypatch.syspath_prepend(str(REPO / "tests/scenarios"))
    spec = importlib.util.spec_from_file_location("run_scenarios_mod", REPO / "tests/scenarios/run_scenarios.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


BUILD_FAILED = {"ok": False, "failed": "verify", "checks": [
    {"check": "processor modal (JV/AMYX Modal Synth) loaded", "ok": True, "detail": ""},
    {"check": "chain modal: per-note modulation running", "ok": False, "detail": "starting"}],
    "warnings": ["waited 30 s for per-note modulation on modal"],
    "errors": ["chain modal: per-note modulation running: starting"]}


def test_build_checks_are_the_failed_verification_checks(rs):
    checks = rs.build_checks(BUILD_FAILED)
    assert [c["title"] for c in checks] == ["build: chain modal: per-note modulation running"]
    assert checks[0]["ok"] is False and checks[0]["measured"] == "starting"
    assert "waited 30 s" in checks[0]["detail"]


def fake_build(monkeypatch, rs, rc, result, out=""):
    def run(cmd, **kw):
        if result is not None:
            Path(cmd[cmd.index("--result") + 1]).write_text(json.dumps(result))
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="")
    monkeypatch.setattr(rs.subprocess, "run", run)


def build(rs, tmp_path):
    t = types.SimpleNamespace(common=[])
    sc = {"name": "012", "performance": {"chains": [{"id": "modal"}]}}
    return rs.build_performance(t, sc, tmp_path, types.SimpleNamespace(enable=False))


def test_make_performances_exit_codes(rs, tmp_path, monkeypatch):
    fake_build(monkeypatch, rs, 1, BUILD_FAILED)
    with pytest.raises(rs.BuildCheckFailed) as e:
        build(rs, tmp_path)
    assert e.value.checks[0]["title"].startswith("build: ")
    fake_build(monkeypatch, rs, 3, {"ok": False, "failed": "missing", "missing": ["CP/org.surge-synth-team.surge-xt"],
                                    "errors": ["surge: engine 'CP/org.surge-synth-team.surge-xt' not found: ..."]})
    with pytest.raises(rs.NotRun) as e:
        build(rs, tmp_path)
    assert e.value.missing == ["CP/org.surge-synth-team.surge-xt"]
    fake_build(monkeypatch, rs, 2, {"ok": False, "failed": "build", "errors": ["chain modal: not made: ..."]})
    with pytest.raises(RuntimeError):
        build(rs, tmp_path)
    # (zyninject failed: no result)
    fake_build(monkeypatch, rs, 2, None)
    with pytest.raises(RuntimeError):
        build(rs, tmp_path)
    fake_build(monkeypatch, rs, 0, {"ok": True}, 'scenario-012: build OK\n  ids: {"chains": {"modal": 1}}\n')
    assert build(rs, tmp_path) == {"chains": {"modal": 1}}


def test_states_counts_and_exit_code(rs):
    p, f = {"name": "a", "ok": True}, {"name": "b", "ok": False, "checks": []}
    e, n = {"name": "c", "ok": False, "error": "x"}, {"name": "d", "ok": None, "missing": ["CP/x"]}
    assert [rs.status(r) for r in (p, f, e, n)] == ["pass", "fail", "error", "not_run"]
    assert rs.counts([p, f, e, n]) == {"pass": 1, "fail": 1, "error": 1, "not_run": 1}
    # every scenario that ran passed: 0, whatever didn't run for its plugins
    assert rs.exit_code([p, n]) == 0 and rs.exit_code([n]) == 0
    assert rs.exit_code([p, f, n]) == 1 and rs.exit_code([p, f, e]) == 2


def test_main_reports_the_not_run_apart(rs, tmp_path, monkeypatch):
    monkeypatch.setenv("SCN_TARGET", "zyn@127.0.0.1")

    def run_scenario(t, sc, outdir, args):
        if sc["name"].startswith("010"):
            return {"name": sc["name"], "title": "t", "ok": True, "checks": []}
        if sc["name"].startswith("011"):
            raise rs.BuildCheckFailed(rs.build_checks(BUILD_FAILED), "log")
        raise rs.NotRun(["CP/org.surge-synth-team.surge-xt"])
    monkeypatch.setattr(rs, "run_scenario", run_scenario)
    monkeypatch.setattr(sys, "argv", ["run_scenarios.py", "--results", str(tmp_path), "010", "011", "090"])
    assert rs.main() == 1
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert (summary["passed"], summary["failed"], summary["errors"], summary["not_run"]) == (1, 1, 0, 1)
    assert [s["status"] for s in summary["scenarios"]] == ["pass", "fail", "not_run"]
    assert summary["scenarios"][2]["missing"] == ["CP/org.surge-synth-team.surge-xt"]
    report = (tmp_path / "report.md").read_text()
    assert "**1/2 scenarios passed**; 1 didn't run" in report and "## NOT RUN: 090" in report
    assert "## FAIL: 011" in report and "build: chain modal: per-note modulation running" in report
    # only the not run besides passes: 0
    monkeypatch.setattr(sys, "argv", ["run_scenarios.py", "--results", str(tmp_path), "010", "090"])
    assert rs.main() == 0


def test_local_target_runs_and_copies_here(rs, tmp_path, monkeypatch):
    monkeypatch.setenv("SCN_TARGET", "zyn@localhost")
    monkeypatch.setenv("SCN_LOCAL", "1")
    t = rs.Target()
    assert t.ssh_cmd("echo hi") == ["sh", "-c", "echo hi"]
    assert t.sh("echo hi; echo there").split() == ["hi", "there"]
    src = tmp_path / "a.json"
    src.write_text("{}")
    t.put(src, tmp_path / "b.json")
    t.get(tmp_path / "b.json", tmp_path / "c.json")
    assert (tmp_path / "c.json").read_text() == "{}"
    monkeypatch.delenv("SCN_LOCAL")
    assert rs.Target().ssh_cmd("x")[0] == "ssh"


def test_common_sh_local(tmp_path):
    script = f"""
usage_text=x
. "{REPO}/tools/common.sh"
parse_common -L
setup_target
echo "target=$target local=$local"
dev 'echo one' two
echo hello > "{tmp_path}/src"
devcp "{tmp_path}/src" "$target:{tmp_path}/dst"
cat "{tmp_path}/dst"
"""
    r = subprocess.run(["sh", "-c", script], capture_output=True, text=True, env={**os.environ, "HOME": str(tmp_path)})
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0].startswith("target=") and lines[0].endswith("@localhost local=1")
    assert lines[1:] == ["one two", "hello"]


def test_make_performance_sh_exit_codes(tmp_path):
    sh = REPO / "tools/performance/make_performance.sh"
    # (it parses: its help; an option, a spec: didn't run, 2)
    assert subprocess.run([str(sh), "--help"], capture_output=True).returncode == 0
    assert subprocess.run([str(sh), "--bogus"], capture_output=True).returncode == 2
    assert subprocess.run([str(sh), str(tmp_path / "none.yaml")], capture_output=True).returncode == 2


def xrun_runs(monkeypatch, rs, runs):
    """run_scenario's results in turn: (ok, xruns), or an exception to raise; the calls made"""
    calls = []

    def run_scenario(t, sc, outdir, args):
        outdir.mkdir(parents=True, exist_ok=True)
        (outdir / "capture.json").write_text(json.dumps({"run": len(calls)}))
        what = runs[len(calls)]
        calls.append(sc["name"])
        if isinstance(what, Exception):
            raise what
        ok, xruns = what
        return {"name": sc["name"], "title": "t", "ok": ok, "xruns": xruns,
                "checks": [{"check": "notes", "title": "notes", "ok": ok, "measured": 1, "expected": "== 2",
                            "detail": ""}]}
    monkeypatch.setattr(rs, "run_scenario", run_scenario)
    return calls


def retry(rs, tmp_path, no_retry=False):
    sc = {"name": "011", "title": "t"}
    return rs.run_with_retry(None, sc, tmp_path / "011", types.SimpleNamespace(no_xrun_retry=no_retry))


def test_failed_with_xruns_runs_again_and_passes(rs, tmp_path, monkeypatch):
    calls = xrun_runs(monkeypatch, rs, [(False, 3), (True, 0)])
    r = retry(rs, tmp_path)
    assert calls == ["011", "011"]
    assert rs.status(r) == "pass" and r["retries"] == 1 and r["xruns"] == [3, 0]
    assert rs.xrun_note(r) == "Retried after 3 xruns: the second run passed (no xruns)"
    # (the first run's files apart: RESULTS/011-attempt1, with its result)
    assert json.loads((tmp_path / "011-attempt1/capture.json").read_text()) == {"run": 0}
    assert json.loads((tmp_path / "011-attempt1/result.json").read_text())["xruns"] == [3]
    assert json.loads((tmp_path / "011/capture.json").read_text()) == {"run": 1}


def test_failed_with_xruns_twice_is_not_run(rs, tmp_path, monkeypatch):
    xrun_runs(monkeypatch, rs, [(False, 2), (False, 5)])
    r = retry(rs, tmp_path)
    assert rs.status(r) == "not_run" and r["not_run"] == "xruns" and r["ok"] is None
    assert r["retries"] == 1 and r["xruns"] == [2, 5]
    assert rs.exit_code([r]) == 0 and rs.counts([r])["not_run"] == 1
    assert rs.xrun_note(r) == "Failed with xruns in both runs (2 and 5 xruns): didn't run"


def test_failed_with_xruns_then_without_is_a_failure(rs, tmp_path, monkeypatch):
    xrun_runs(monkeypatch, rs, [(False, 1), (False, 0)])
    r = retry(rs, tmp_path)
    assert rs.status(r) == "fail" and r["retries"] == 1 and r["xruns"] == [1, 0]
    assert rs.exit_code([r]) == 1
    # (the second run an error: the error)
    xrun_runs(monkeypatch, rs, [(False, 1), RuntimeError("the player failed")])
    r = retry(rs, tmp_path)
    assert rs.status(r) == "error" and r["retries"] == 1 and r["xruns"] == [1, None]


def test_failed_without_xruns_fails_at_once(rs, tmp_path, monkeypatch):
    calls = xrun_runs(monkeypatch, rs, [(False, 0)])
    r = retry(rs, tmp_path)
    assert calls == ["011"] and rs.status(r) == "fail" and r["retries"] == 0 and r["xruns"] == [0]
    assert not (tmp_path / "011-attempt1").exists()
    # (didn't capture: an error, a build check: no retry either)
    calls = xrun_runs(monkeypatch, rs, [RuntimeError("no target")])
    assert rs.status(retry(rs, tmp_path)) == "error" and calls == ["011"]
    calls = xrun_runs(monkeypatch, rs, [rs.BuildCheckFailed(rs.build_checks(BUILD_FAILED), "log")])
    assert rs.status(retry(rs, tmp_path)) == "fail" and calls == ["011"]


def test_passed_with_xruns_passes(rs, tmp_path, monkeypatch):
    calls = xrun_runs(monkeypatch, rs, [(True, 4)])
    r = retry(rs, tmp_path)
    assert calls == ["011"] and rs.status(r) == "pass" and r["retries"] == 0 and r["xruns"] == [4]
    assert rs.xrun_note(r) == "Passed with 4 xruns"


def test_no_xrun_retry(rs, tmp_path, monkeypatch):
    calls = xrun_runs(monkeypatch, rs, [(False, 3)])
    r = retry(rs, tmp_path, no_retry=True)
    assert calls == ["011"] and rs.status(r) == "fail" and r["retries"] == 0


def test_main_reports_retries_and_xruns(rs, tmp_path, monkeypatch):
    monkeypatch.setenv("SCN_TARGET", "zyn@127.0.0.1")
    # 010 passes with xruns, 011 fails with xruns then passes, 013 fails with xruns twice, 090 plugins missing
    runs = {"010": [(True, 2)], "011": [(False, 3), (True, 0)], "013": [(False, 1), (False, 2)],
            "090": [rs.NotRun(["CP/x"])]}

    def run_scenario(t, sc, outdir, args):
        what = runs[sc["name"][:3]].pop(0)
        if isinstance(what, Exception):
            raise what
        return {"name": sc["name"], "title": "t", "ok": what[0], "xruns": what[1],
                "checks": [{"check": "notes", "title": "notes", "ok": what[0], "measured": 1, "expected": None,
                            "detail": ""}]}
    monkeypatch.setattr(rs, "run_scenario", run_scenario)
    monkeypatch.setattr(sys, "argv", ["run_scenarios.py", "--results", str(tmp_path), "010", "011", "013", "090"])
    assert rs.main() == 0
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert (summary["passed"], summary["failed"], summary["errors"], summary["not_run"]) == (2, 0, 0, 2)
    assert (summary["not_run_xruns"], summary["retried"]) == (1, 2)
    by = {s["name"][:3]: s for s in summary["scenarios"]}
    assert [by[k]["status"] for k in ("010", "011", "013", "090")] == ["pass", "pass", "not_run", "not_run"]
    assert (by["010"]["retries"], by["010"]["xruns"]) == (0, [2])
    assert (by["011"]["retries"], by["011"]["xruns"]) == (1, [3, 0])
    assert (by["013"]["retries"], by["013"]["xruns"], by["013"]["not_run"]) == (1, [1, 2], "xruns")
    assert by["090"]["missing"] == ["CP/x"] and by["090"]["xruns"] == [None]
    assert {"name", "status", "ok", "error"} <= set(by["090"])
    report = (tmp_path / "report.md").read_text()
    assert "**2/2 scenarios passed**; 2 didn't run (plugins not installed: 090-" in report
    assert "xruns in both runs: 013-" in report
    assert "Retried after xruns: 011-" in report and "(3 + 0 xruns, PASS)" in report
    assert "Passed with 2 xruns" in report and "Retried after 3 xruns: the second run passed" in report
    assert "## NOT RUN: 013" in report
    assert "Failed with xruns in both runs (1 and 2 xruns): didn't run; the second run's checks:" in report


# DEV-COMPAT(clapjack<step5): remove with run_scenarios.dev_compat_clapjack
@pytest.mark.parametrize("dev_compat, other, state", [("clapjack<step5", 2268, "not_run"), ("clapjack<step5", 0, "fail"),
                                                      (None, 2268, "fail")])
def test_a_clapjack_skipping_the_ring_records_is_didnt_run(rs, tmp_path, monkeypatch, dev_compat, other, state):
    """Scenario 110 with a clapjack before its step 5 (it skips the note ring's expression and PARAM records: its
    "other" counter) didn't run instead of failing; another failure stays one"""
    def run_scenario(t, sc, outdir, args):
        return {"name": sc["name"], "title": "t", "ok": False, "xruns": 0, "checks": [
            {"check": "expander", "title": "expander (chain=surge, field=clapjack_other)", "ok": other == 0,
             "measured": other, "expected": {"eq": 0}, "detail": ""},
            {"check": "notes", "title": "notes (capture=synth)", "ok": False, "measured": 3, "expected": {"eq": 4},
             "detail": ""}]}
    monkeypatch.setattr(rs, "run_scenario", run_scenario)
    sc = {"name": "110", "title": "t", **({"dev_compat": dev_compat} if dev_compat else {})}
    r = rs.run_with_retry(None, sc, tmp_path / "110", types.SimpleNamespace(no_xrun_retry=False))
    assert rs.status(r) == state
    rs.report([r], tmp_path / "report.md", "vm")
    if state == "not_run":
        assert "DEV-COMPAT" in (tmp_path / "report.md").read_text() and rs.exit_code([r]) == 0
