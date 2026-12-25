"""zynmpe, the shared MPE library (zynlibs/zynmpe, docs/zynmpe.md): its unit tests (mpe_test.c: zones, decoding,
allocation, encoding), plain and under Address- and UndefinedBehaviorSanitizer; the headers from C++ with the parts in
a row (mpe_api.cpp: an MPE controller's input to an MPE synth's); and the vendored copies compared with the master
here (zyncoder's mpe_zones.h / mpe_zones.c: keep them the same, as zynring.h)."""

import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native]

HERE = Path(__file__).resolve().parent
UI = HERE.parents[2]
SRC = UI / "zynlibs" / "zynmpe"
SOURCES = ["mpe_zones.c", "mpe_decode.c", "mpe_alloc.c", "mpe_encode.c", "mpe_ump.c"]
# The files other repositories vendor, byte for byte: zyncoder (ZynMidiRouter's MPE zones) next to its zynring.h
VENDORED_IN_ZYNCODER = ["mpe_zones.h", "mpe_zones.c"]


def zyncoder_dir():
    """The zyncoder checkout build_zyncore.sh uses: $ZYNCODER_DIR, else ../zyncoder next to zynthian-ui"""
    return Path(os.environ.get("ZYNCODER_DIR") or UI.parent / "zyncoder")


def compiler(cxx=False):
    cc = (shutil.which("c++") or shutil.which("g++")) if cxx else (shutil.which("cc") or shutil.which("gcc"))
    if cc is None:
        pytest.skip(f"no {'C++' if cxx else 'C'} compiler")
    return cc


def check_build(res, sanitizer=None):
    if res.returncode:
        if sanitizer and any(f"lib{s}" in res.stderr for s in ("asan", "ubsan", "tsan")):
            pytest.skip(f"no {sanitizer} sanitizer runtime: {res.stderr.strip()[-300:]}")
        pytest.fail(f"build failed:\n{res.stderr}")


def build_test(tmp_path, sanitizer=None):
    exe = tmp_path / f"mpe-test-{sanitizer or 'plain'}"
    cmd = [compiler(), "-std=c11", "-O1", "-g", "-Wall", "-Wextra", "-Werror", "-ffp-contract=off", "-I", str(SRC),
           "-I", str(SRC.parent),
           str(HERE / "mpe_test.c"), *(str(SRC / s) for s in SOURCES), "-o", str(exe), "-lm"]
    if sanitizer:
        cmd[1:1] = [f"-fsanitize={sanitizer}", "-fno-sanitize-recover=all"]
    check_build(subprocess.run(cmd, capture_output=True, text=True), sanitizer)
    return exe


def run(exe):
    res = subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    if "unexpected memory mapping" in res.stderr:
        res = subprocess.run(["setarch", platform.machine(), "-R", str(exe)], capture_output=True, text=True,
                             timeout=120)
    return res


@pytest.mark.parametrize("sanitizer", [None, "address,undefined"])
def test_the_unit_tests_pass(tmp_path, sanitizer):
    res = run(build_test(tmp_path, sanitizer))
    assert res.returncode == 0 and res.stdout.startswith("ok "), res.stdout + res.stderr
    assert "runtime error" not in res.stderr and "ERROR: AddressSanitizer" not in res.stderr, res.stderr


def test_the_headers_work_from_cxx_and_the_parts_play_an_mpe_synth(tmp_path):
    """C++17 includes every header and links the C objects; an MPE controller's MCM, note, bend and note off reach
    the synth as the setup, the note on its member channel (the first voice: channel 2), its starting bend (centred),
    its bend (+24 of 48 semitones) and its note off; the same from an upper-zone controller to an upper-zone synth
    (the MCM on 16, RPN 0 24 on its members, the note on member channel 15, the bend scaled to 24 semitones)"""
    objs = []
    for s in SOURCES:
        o = tmp_path / s.replace(".c", ".o")
        check_build(subprocess.run([compiler(), "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(SRC.parent),
                                    "-c", str(SRC / s), "-o", str(o)], capture_output=True, text=True))
        objs.append(str(o))
    exe = tmp_path / "mpe-api"
    check_build(subprocess.run([compiler(cxx=True), "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-I", str(SRC),
                                "-I", str(SRC.parent), str(HERE / "mpe_api.cpp"), *objs, "-o", str(exe), "-lm"],
                               capture_output=True, text=True))
    res = run(exe)
    assert res.returncode == 0, res.stderr
    rpn0 = lambda ch, semis: [f"b{ch:x} 65 00", f"b{ch:x} 64 00", f"b{ch:x} 06 {semis:02x}", f"b{ch:x} 26 00",
                              f"b{ch:x} 65 7f", f"b{ch:x} 64 7f"]
    assert res.stdout.splitlines() == [
        "lower zones 15 events 1",                                      # the controller's MCM: one zones event
        "b0 65 00", "b0 64 06", "b0 06 02", "b0 65 7f", "b0 64 7f",     # the MCM: 2 member channels, the null RPN
        "91 3c 64", "e1 00 40",                                         # the note on voice 0, its starting bend
        "e1 00 60",                                                     # its bend: +24 of 48
        "81 3c 00",                                                     # its note off
        "upper zones 3840 events 1",                                    # the upper zone of 15 (15 << 8)
        "bf 65 00", "bf 64 06", "bf 06 02", "bf 65 7f", "bf 64 7f",     # the MCM on 16
        *rpn0(0xF, 2), *rpn0(0xE, 24), *rpn0(0xD, 24),                  # RPN 0: the master 2, members 15, 14 24
        "9e 3c 64", "ee 00 40",                                         # the note on voice 0: member channel 15
        "ee 7f 7f",                                                     # its bend: +24 over 24 (the top)
        "8e 3c 00",                                                     # its note off
    ]


@pytest.mark.parametrize("name", VENDORED_IN_ZYNCODER)
def test_zyncoders_copy_is_the_master(name):
    """zyncoder vendors mpe_zones (ZynMidiRouter: an MPE device's zones, learned from its MCM); the master is here"""
    copy = zyncoder_dir() / name
    if not copy.is_file():
        pytest.skip(f"no zyncoder checkout with {name} at {copy.parent}")
    assert copy.read_bytes() == (SRC / name).read_bytes(), \
        f"{copy} differs from zynlibs/zynmpe/{name}: copy the master there (cp zynlibs/zynmpe/{name} {copy})"


def test_the_vendored_files_stand_alone(tmp_path):
    """mpe_zones.c and .h build without the rest of zynmpe (what zyncoder takes)"""
    for name in VENDORED_IN_ZYNCODER:
        shutil.copy(SRC / name, tmp_path / name)
    res = subprocess.run([compiler(), "-std=c11", "-Wall", "-Wextra", "-Werror", "-c", str(tmp_path / "mpe_zones.c"),
                          "-o", str(tmp_path / "mpe_zones.o")], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
