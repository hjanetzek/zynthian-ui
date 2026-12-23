"""zynmod's lock-free table swap under ThreadSanitizer and AddressSanitizer: stress.c (a callback
thread running offline cycles while a configuration thread adds and removes slots, commits, sets bases
and depths and reads the monitor), built from zynmod.c with -fsanitize; and its ring changes without a sanitizer.

Times of the stress run (a QEMU VM with 2 vCPUs, like GitHub's runner, which is about 3x slower; four busy threads in
stress.c): TSan 2.3-2.9 s (3.7 s with two busy loops beside it), ASan under 1 s, plain under 0.5 s; with 4 vCPUs TSan
1.3-1.6 s, ASan and plain under 0.5 s; the build takes a few seconds more. Before offline ring changes waited for the
running cycle only (each waited up to its whole bound for a moment without a cycle) TSan took 18-25 s on 2 vCPUs, 60 s
and more on the runner, and on 4 vCPUs (no preemption, no gaps) ASan 49-56 s, TSan 44-48 s, even plain 44 s.
RUN_TIMEOUT fails a run that takes far longer as this test (with its output), below the test's timeout, which would
end the whole session."""

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native]

RUN_TIMEOUT = 100  # s: a stress run (about 10 s under TSan on the runner)
TEST_TIMEOUT = 150  # s: the build and the run

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[2] / "zynlibs" / "zynmod"
MPE = SRC.parent / "zynmpe"


def build(tmp_path, sanitizer):
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None:
        pytest.skip("no C compiler")
    exe = tmp_path / f"stress-{sanitizer or 'plain'}"
    cmd = [cc, "-std=gnu11", "-O1", "-g", *([f"-fsanitize={sanitizer}"] if sanitizer else []), "-I", str(SRC), "-I", str(MPE),
           str(HERE / "stress.c"),
           str(SRC / "zynmod.c"), str(SRC / "zynmod_zm.c"), str(SRC / "zynmod_arp.c"),
           *(str(MPE / f"mpe_{p}.c") for p in ("zones", "decode", "alloc", "encode")), "-o", str(exe), "-ljack",
           "-lm", "-lpthread"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        if "cannot find -l" in res.stderr or "libtsan" in res.stderr or "libasan" in res.stderr:
            pytest.skip(f"no {sanitizer} sanitizer runtime: {res.stderr.strip()[-300:]}")
        pytest.fail(f"build failed:\n{res.stderr}")
    return exe


def run(exe, env_extra):
    env = dict(os.environ, **env_extra)
    try:
        res = subprocess.run([str(exe), "20000"], capture_output=True, text=True, env=env, timeout=RUN_TIMEOUT)
        if "unexpected memory mapping" in res.stderr:
            # TSan and high mmap randomisation (newer kernels): without ASLR
            res = subprocess.run(["setarch", platform.machine(), "-R", str(exe), "20000"], capture_output=True,
                                 text=True, env=env, timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        out = [x.decode(errors="replace") if isinstance(x, bytes) else x or "" for x in (e.stdout, e.stderr)]
        pytest.fail(f"{exe.name} still ran after {RUN_TIMEOUT} s:\n{out[0]}{out[1][-2000:]}")
    return res


@pytest.mark.timeout(TEST_TIMEOUT)
def test_thread_sanitizer(tmp_path):
    exe = build(tmp_path, "thread")
    res = run(exe, {"TSAN_OPTIONS": "halt_on_error=1 second_deadlock_stack=1"})
    assert "ThreadSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
    assert "swaps" in res.stdout and "router records" in res.stdout


@pytest.mark.timeout(TEST_TIMEOUT)
def test_address_sanitizer(tmp_path):
    exe = build(tmp_path, "address")
    res = run(exe, {"ASAN_OPTIONS": "detect_leaks=1"})
    assert "AddressSanitizer" not in res.stderr and "LeakSanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]


def test_offline_ring_changes_wait_one_cycle(tmp_path):
    """Offline ring changes (the clip lanes ring, the router rings of expanders and MIDI inputs) wait for the offline
    cycle that runs now only, also while another thread runs them back to back (stress.c's callback): waiting for a
    moment without a cycle took each change its wait's whole bound (100 ms and more) and made the TSan run slow."""
    # (unsanitized: the waits' own times. Fixed: the longest 3-8 ms on 2 vCPUs, under 1 ms on 4, all together about
    # 0.1 s. The old waits: on 2 vCPUs the longest 90-160 ms in 7 of 8 runs (preemption gave gaps, 0.2-2 s together);
    # on 4 vCPUs the callback never paused: 155 ms the longest, 42-52 s together)
    exe = build(tmp_path, None)
    res = run(exe, {})
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
    m = re.search(r"ring calls (\d+) wait max ([\d.]+) ms total ([\d.]+) ms", res.stdout)
    assert m and int(m.group(1)) > 100, res.stdout
    assert float(m.group(2)) < 50 and float(m.group(3)) < 2000, res.stdout
