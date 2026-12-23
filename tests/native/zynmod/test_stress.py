"""zynmod's lock-free table swap under ThreadSanitizer and AddressSanitizer: stress.c (a callback
thread running offline cycles while a configuration thread adds and removes slots, commits, sets bases
and depths and reads the monitor), built from zynmod.c with -fsanitize."""

import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native]

# Not on CI for now: the sanitizer runs went past pytest's 60 s there (TSan, run 51192782009) and in a 4-vCPU VM (ASan,
# twice); the cause is being looked into (zynthian-stuff results/2026-12-23-zynmod-stress-timeout-issues.txt). Locally
# and in the test VMs they run.
skip_on_ci = pytest.mark.skipif(bool(os.environ.get("CI")),
                                reason="zynmod sanitizer stress past the timeout on CI (2026-12-23, being looked into)")

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[2] / "zynlibs" / "zynmod"


def build(tmp_path, sanitizer):
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None:
        pytest.skip("no C compiler")
    exe = tmp_path / f"stress-{sanitizer}"
    cmd = [cc, "-std=gnu11", "-O1", "-g", f"-fsanitize={sanitizer}", "-I", str(SRC), str(HERE / "stress.c"),
           str(SRC / "zynmod.c"), str(SRC / "zynmod_zm.c"), str(SRC / "zynmod_voices.c"), "-o", str(exe), "-ljack",
           "-lm", "-lpthread"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        if "cannot find -l" in res.stderr or "libtsan" in res.stderr or "libasan" in res.stderr:
            pytest.skip(f"no {sanitizer} sanitizer runtime: {res.stderr.strip()[-300:]}")
        pytest.fail(f"build failed:\n{res.stderr}")
    return exe


def run(exe, env_extra):
    env = dict(os.environ, **env_extra)
    res = subprocess.run([str(exe), "20000"], capture_output=True, text=True, env=env, timeout=300)
    if "unexpected memory mapping" in res.stderr:
        # TSan and high mmap randomisation (newer kernels): without ASLR
        res = subprocess.run(["setarch", platform.machine(), "-R", str(exe), "20000"], capture_output=True,
                             text=True, env=env, timeout=300)
    return res


@skip_on_ci
def test_thread_sanitizer(tmp_path):
    exe = build(tmp_path, "thread")
    res = run(exe, {"TSAN_OPTIONS": "halt_on_error=1 second_deadlock_stack=1"})
    assert "ThreadSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
    assert "swaps" in res.stdout and "router records" in res.stdout


@skip_on_ci
def test_address_sanitizer(tmp_path):
    exe = build(tmp_path, "address")
    res = run(exe, {"ASAN_OPTIONS": "detect_leaks=1"})
    assert "AddressSanitizer" not in res.stderr and "LeakSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
