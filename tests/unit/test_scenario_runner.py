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
