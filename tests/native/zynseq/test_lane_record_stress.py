"""Lane recording (lanerecord.cpp) under ThreadSanitizer and AddressSanitizer: lanerecord_stress.cpp (a
callback-like thread recording notes with poly pressure, MPE expression, an armed CC and external values; the
worker thread reading the capture ring and feeding the value ring; a thread switching overdub, learn and the bend
ranges), built from lanerecord.cpp, pattern.cpp and notelanes.cpp with -fsanitize. It also counts allocations in
the callback's lane recording calls (none allowed; the note's own Pattern::addNote at its note-off is
pre-existing and not counted)."""

import pytest

from tests.native.zynseq.test_note_lanes_stress import HERE, SRC, run

pytestmark = [pytest.mark.native]


def build(tmp_path, sanitizer):
    import shutil
    import subprocess
    cxx = shutil.which("c++") or shutil.which("g++")
    if cxx is None:
        pytest.skip("no C++ compiler")
    exe = tmp_path / f"lanerecord-stress-{sanitizer}"
    cmd = [cxx, "-std=c++17", "-O1", "-g", f"-fsanitize={sanitizer}", "-I", str(SRC), str(HERE / "lanerecord_stress.cpp"),
           str(SRC / "lanerecord.cpp"), str(SRC / "pattern.cpp"), str(SRC / "notelanes.cpp"), "-o", str(exe),
           "-lpthread"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        if "libtsan" in res.stderr or "libasan" in res.stderr:
            pytest.skip(f"no {sanitizer} sanitizer runtime: {res.stderr.strip()[-300:]}")
        pytest.fail(f"build failed:\n{res.stderr}")
    return exe


@pytest.mark.parametrize("sanitizer,env", [("thread", {"TSAN_OPTIONS": "halt_on_error=1"}),
                                           ("address", {"ASAN_OPTIONS": "detect_leaks=1"})])
def test_lane_recording_under_sanitizers(tmp_path, sanitizer, env):
    res = run(build(tmp_path, sanitizer), env)
    assert "Sanitizer" not in res.stderr, res.stderr[-4000:]
    assert res.returncode == 0, res.stdout + res.stderr[-2000:]
    assert " rt_allocs 0 " in res.stdout and res.stdout.rstrip().endswith("bad 0"), res.stdout
