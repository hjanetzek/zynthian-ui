"""zynring.h v2, the lock-free record ring with up to 4 reader cursors between ZynMidiRouter (zyncoder, the
producer of the step ring and the output rings) and its readers (zynseq, zynsmf): ring_test.c on zynthian-ui's copy
(zynlibs/zynring.h), plain and under Thread- and AddressSanitizer (readers at different speeds, a stalled reader
evicted by the watchdog while the others go on), the layout in C, C++ and the tests' ctypes (stepring.py), and the
copy compared with zyncoder's master (keep the two the same)."""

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


def build(tmp_path, sanitizer=None, cxx=False, name="ring_test"):
    cc = (shutil.which("c++") or shutil.which("g++")) if cxx else (shutil.which("cc") or shutil.which("gcc"))
    if cc is None:
        pytest.skip(f"no {'C++' if cxx else 'C'} compiler")
    exe = tmp_path / f"{'ring-layout-cxx' if cxx else name}-{sanitizer or 'plain'}"
    src, std = ("ring_layout.cpp", "-std=c++17") if cxx else (f"{name}.c", "-std=c11")
    cmd = [cc, std, "-D_GNU_SOURCE", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-I", str(COPY.parent),
           str(HERE / src), "-o", str(exe), "-lpthread", "-lm"]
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


def ctypes_layout():
    """The layout lines of ring_layout.h, from the tests' ctypes structures"""
    from tests.native.stepring import ZynRing, ZynRingMidi
    import ctypes
    h = ["zynring", ctypes.sizeof(ZynRing)] + [x for n in ("write", "evicted", "stall_cycles", "wd_read", "wd_count",
                                                            "claimed", "live", "read")
                                               for x in (n, getattr(ZynRing, n).offset)]
    m = ["zynring_midi", ctypes.sizeof(ZynRingMidi)] + [x for n in ("frame", "id", "parent", "zmip", "zmop", "flags",
                                                                    "size", "src_chan", "src_key", "data", "reserved2")
                                                        for x in (n, getattr(ZynRingMidi, n).offset)]
    return [" ".join(map(str, h)), " ".join(map(str, m))]


def test_the_layout_is_the_same_in_c_cxx_and_python(tmp_path):
    c = run(build(tmp_path), "layout")
    cxx = run(build(tmp_path, cxx=True))
    assert c.returncode == 0 and cxx.returncode == 0, c.stderr + cxx.stderr
    assert c.stdout.splitlines() == cxx.stdout.splitlines() == ctypes_layout()
    assert c.stdout.split()[1] == "128" and c.stdout.splitlines()[1].split()[1] == "32"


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


def test_per_note_expression_and_param_helpers(tmp_path):
    """N3: the UMP per-note pitch bend (+-48 semitones, centre 0x80000000), poly pressure and per-note controller 74
    (0..1) and the PARAM records' encodings: round trips, clamping, the bit layout; also under ASan/UBSan"""
    res = run(build(tmp_path, name="expr_test"))
    assert res.returncode == 0 and "ok expr" in res.stdout, res.stdout + res.stderr
    exe = build(tmp_path, "address,undefined", name="expr_test")
    res = run(exe, env_extra={"UBSAN_OPTIONS": "halt_on_error=1"})
    assert "runtime error" not in res.stderr and res.returncode == 0, res.stdout + res.stderr[-2000:]
