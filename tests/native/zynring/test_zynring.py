"""zynring.h, the lock-free SPSC record ring between ZynMidiRouter (zyncoder, the producer of the step ring)
and zynseq (its reader): ring_test.c on zynthian-ui's copy (zynlibs/zynring.h), plain and under Thread- and
AddressSanitizer, and the copy compared with zyncoder's master (keep the two the same)."""

import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native]

HERE = Path(__file__).resolve().parent
UI = HERE.parents[2]
COPY = UI / "zynlibs" / "zynring.h"


def zyncoder_dir():
    """The zyncoder checkout build_zyncore.sh uses: $ZYNCODER_DIR, else ../zyncoder next to zynthian-ui"""
    return Path(os.environ.get("ZYNCODER_DIR") or UI.parent / "zyncoder")


def build(tmp_path, sanitizer=None):
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None:
        pytest.skip("no C compiler")
    exe = tmp_path / f"ring-test-{sanitizer or 'plain'}"
    cmd = [cc, "-std=c11", "-D_GNU_SOURCE", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", str(COPY.parent),
           str(HERE / "ring_test.c"), "-o", str(exe), "-lpthread"]
    if sanitizer:
        cmd.insert(1, f"-fsanitize={sanitizer}")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        if sanitizer and ("libtsan" in res.stderr or "libasan" in res.stderr or "libubsan" in res.stderr):
            pytest.skip(f"no {sanitizer} sanitizer runtime: {res.stderr.strip()[-300:]}")
        pytest.fail(f"build failed:\n{res.stderr}")
    return exe


def run(exe, *args, env_extra=None):
    env = dict(os.environ, **(env_extra or {}))
    res = subprocess.run([str(exe), *args], capture_output=True, text=True, env=env, timeout=300)
    if "unexpected memory mapping" in res.stderr:
        res = subprocess.run(["setarch", platform.machine(), "-R", str(exe), *args], capture_output=True,
                             text=True, env=env, timeout=300)
    return res


def test_the_copy_is_zyncoders_header():
    master = zyncoder_dir() / "zynring.h"
    if not master.is_file():
        pytest.skip(f"no zyncoder checkout with zynring.h at {master.parent}")
    assert COPY.read_bytes() == master.read_bytes(), \
        f"zynlibs/zynring.h differs from {master}: keep the two the same (ZYNRING_VERSION with a layout change)"


def test_basic(tmp_path):
    res = run(build(tmp_path), "basic")
    assert res.returncode == 0 and "ok basic" in res.stdout, res.stdout + res.stderr


def test_stress_plain(tmp_path):
    res = run(build(tmp_path), "stress", "20000")
    assert res.returncode == 0 and " bad 0" in res.stdout, res.stdout + res.stderr


def test_stress_thread_sanitizer(tmp_path):
    res = run(build(tmp_path, "thread"), "stress", "20000",
              env_extra={"TSAN_OPTIONS": "halt_on_error=1 second_deadlock_stack=1"})
    assert "ThreadSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0 and " bad 0" in res.stdout, res.stdout + res.stderr[-2000:]


def test_address_and_undefined_sanitizers(tmp_path):
    exe = build(tmp_path, "address,undefined")
    for args in (("basic",), ("stress", "5000")):
        res = run(exe, *args, env_extra={"ASAN_OPTIONS": "detect_leaks=1", "UBSAN_OPTIONS": "halt_on_error=1"})
        assert "Sanitizer" not in res.stderr and "runtime error" not in res.stderr, res.stderr[-4000:]
        assert res.returncode == 0, res.stdout + res.stderr[-2000:]
