"""zynseq's JSON getters called from two threads at once.

getState(), getPatternState(), convertToJson() and convertPattern() return their JSON in ONE buffer of the library,
which the next such call and freeState() free. zynseq.py calls them from the UI thread (e.g. refresh_state() after a
change in the sequencer) and from the thread that loads a snapshot (e.g. a program change on the master MIDI channel,
handled in the MIDI thread). Each thread must get its own, complete JSON.

A freed buffer may crash the process (double free), so the threads run in a child process: a crash fails the test
instead of the test session.
"""

import json
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.native.support import lib_path

pytestmark = [pytest.mark.native, pytest.mark.jack]

REPO = Path(__file__).resolve().parents[3]
SECONDS = 3.0  # each thread calls its getter in a loop for this long (or until the first wrong result)

SCRIPT = textwrap.dedent("""
    import ctypes, json, sys, threading, time, types
    sys.path.insert(0, sys.argv[1])
    import tests.bootstrap                            # sandbox; the real library is opened below with CDLL
    import zyngine.zynthian_state_manager             # import order, see tests/conftest.py
    from zynlibs.zynseq.zynseq import zynseq
    u8, u32, flt = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_float
    lib = ctypes.CDLL(sys.argv[2])
    lib.getState.restype = ctypes.c_char_p            # as zynseq.__init__() declares them
    lib.getPatternState.restype = ctypes.c_char_p
    lib.getPatternState.argtypes = [u32]
    lib.addNote.argtypes = [u32, u8, u8, flt, flt]
    lib.addNote.restype = ctypes.c_bool
    lib.init(b"zyntest_seq_threads")                  # connects to $JACK_DEFAULT_SERVER
    lib.reset()                                       # the default state: scenes, phrases, sequences
    for pattern, note in ((1, 36), (2, 60)):          # two patterns with different, long JSON
        lib.selectPattern(pattern)
        for step in range(16):
            for i in range(8):
                lib.addNote(step, note + i, 100, 1.0, 0.0)

    seq = object.__new__(zynseq)                       # the wrapper without its engine/controller setup
    seq.libseq = lib
    seq.scene, seq.bpb, seq.song_info = 0, 4, {}
    seq.zctrl_tempo = seq.zctrl_bpb = types.SimpleNamespace(value=120.0, set_value=lambda value: None)
    seq.refresh_state(send=False)
    expected_state = seq.state
    expected_pattern = {pattern: seq.get_pattern_json(pattern) for pattern in (1, 2)}
    assert expected_pattern[1] != expected_pattern[2]

    errors, calls = [], [0, 0, 0]
    deadline = time.monotonic() + float(sys.argv[3])

    def loop(index, call, check):
        while time.monotonic() < deadline and not errors:
            try:
                result = call()
                if not check(result):
                    errors.append(f"thread {index}: wrong result {str(result)[:80]!r}")
            except Exception as e:
                errors.append(f"thread {index}: {e!r}"[:200])
            calls[index] += 1

    def refresh():                                     # the UI thread
        seq.refresh_state(send=False)
        return seq.state

    threads = [threading.Thread(target=loop, args=(0, refresh, lambda state: state == expected_state)),
               threading.Thread(target=loop, args=(1, lambda: seq.get_pattern_json(1),
                                                   lambda patn: patn == expected_pattern[1])),
               threading.Thread(target=loop, args=(2, lambda: seq.get_pattern_json(2),
                                                   lambda patn: patn == expected_pattern[2]))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print(json.dumps({"calls": calls, "errors": errors[:5]}), flush=True)
""")


@pytest.mark.xfail(strict=True, reason="zynseq.cpp returns the JSON of getState()/getPatternState() in one global "
                                       "buffer (g_pState) that the next getter and freeState() free; zynseq.py calls "
                                       "them without a lock, so another thread frees or replaces the buffer while it "
                                       "is read: wrong JSON, UnicodeDecodeError, double free. In the UI: a snapshot "
                                       "loaded by MIDI program change while the UI refreshes the sequencer state "
                                       "fails with 'Invalid snapshot'")
def test_each_thread_gets_its_own_json(zynseq, jack_server):
    """refresh_state() in one thread and get_pattern_json() in two others: every result is complete and right"""
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO), str(lib_path("zynseq")), str(SECONDS)],
                            cwd=REPO, env={"JACK_DEFAULT_SERVER": jack_server.name, "PATH": "/usr/bin:/bin"},
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr[-2000:]
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["errors"] == [], report
    assert all(report["calls"]), report
