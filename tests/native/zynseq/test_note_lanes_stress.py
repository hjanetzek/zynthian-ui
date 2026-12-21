"""zynseq's note lane store (notelanes.cpp) under ThreadSanitizer and AddressSanitizer: lanes_stress.cpp (a
player thread reading and evaluating sets in callback-like cycles while an editor thread adds sets, points notes
at them, keeps an undo history and collects), built from notelanes.cpp with -fsanitize. With the clip lanes bridge
(zynlanes.h): the player stages note-ons and sends them later (each set copied into the ring by id, after edits),
a renderer thread reads the ring."""

import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native]

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[2] / "zynlibs" / "zynseq"


def build(tmp_path, sanitizer):
    cxx = shutil.which("c++") or shutil.which("g++")
    if cxx is None:
        pytest.skip("no C++ compiler")
    exe = tmp_path / f"lanes-stress-{sanitizer}"
    cmd = [cxx, "-std=c++17", "-O1", "-g", f"-fsanitize={sanitizer}", "-I", str(SRC), str(HERE / "lanes_stress.cpp"),
           str(SRC / "notelanes.cpp"), "-o", str(exe), "-lpthread"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        if "libtsan" in res.stderr or "libasan" in res.stderr:
            pytest.skip(f"no {sanitizer} sanitizer runtime: {res.stderr.strip()[-300:]}")
        pytest.fail(f"build failed:\n{res.stderr}")
    return exe


def run(exe, env_extra):
    env = dict(os.environ, **env_extra)
    res = subprocess.run([str(exe), "20000"], capture_output=True, text=True, env=env, timeout=300)
    if "unexpected memory mapping" in res.stderr:
        res = subprocess.run(["setarch", platform.machine(), "-R", str(exe), "20000"], capture_output=True,
                             text=True, env=env, timeout=300)
    return res


def test_thread_sanitizer(tmp_path):
    res = run(build(tmp_path, "thread"), {"TSAN_OPTIONS": "halt_on_error=1 second_deadlock_stack=1"})
    assert "ThreadSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
    assert "reads" in res.stdout and " bad 0" in res.stdout


def test_address_sanitizer(tmp_path):
    res = run(build(tmp_path, "address"), {"ASAN_OPTIONS": "detect_leaks=1"})
    assert "AddressSanitizer" not in res.stderr and "LeakSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
