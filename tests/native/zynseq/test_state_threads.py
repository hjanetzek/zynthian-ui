"""zynseq's JSON getters called from two threads at once.

zynseq.py calls getState(), getPatternState(), convertToJson() and convertPattern() from the UI thread (e.g.
refresh_state() after a change in the sequencer) and from the thread that loads a snapshot (e.g. a program change on
the master MIDI channel, handled in the MIDI thread). Each thread must get its own, complete JSON: each call returns
a new string, which the caller frees with freeState(). (They used to return one shared buffer, which the next call
and freeState() freed under the other thread.)

A freed buffer may crash the process (double free), so the threads run in a child process: a crash fails the test
instead of the test session.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import jack
import pytest

from tests.native.support import lib_path

pytestmark = [pytest.mark.native, pytest.mark.jack]

REPO = Path(__file__).resolve().parents[3]
SECONDS = 3.0  # each thread calls its getter in a loop for this long (or until the first wrong result)

SCRIPT = textwrap.dedent("""
    import ctypes, json, sys, threading, time, types
    sys.path.insert(0, sys.argv[1])
    from tests.jacktest import JackTestServer
    server = JackTestServer(sys.argv[4], die_with_parent=True)   # sets $JACK_DEFAULT_SERVER
    server.start()
    import tests.bootstrap                            # sandbox; the real library is opened below with CDLL
    import zyngine.zynthian_state_manager             # import order, see tests/conftest.py
    from zynlibs.zynseq.zynseq import declare_string_functions, zynseq
    u8, u32, flt = ctypes.c_uint8, ctypes.c_uint32, ctypes.c_float
    lib = ctypes.CDLL(sys.argv[2])
    declare_string_functions(lib)                     # as zynseq.__init__() does
    lib.addNote.argtypes = [u32, u8, u8, flt, flt]
    lib.addNote.restype = ctypes.c_bool
    lib.init(b"zyntest_seq_threads")                  # connects to $JACK_DEFAULT_SERVER, the child's own jackd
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


def test_each_thread_gets_its_own_json(zynseq, jack_server):
    """refresh_state() in one thread and get_pattern_json() in two others: every result is complete and right"""
    # The child runs its own jackd: its libzynseq would take the session server's timebase master from the
    # session's zynseq and drop it at its exit, leaving the rest of the session without one (test_play_state_threads.py)
    server = f"{jack_server.name}_state"
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO), str(lib_path("zynseq")), str(SECONDS), server],
                            cwd=REPO, env=os.environ | {"JACK_DEFAULT_SERVER": server},  # jackd and its drivers as here
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr[-2000:]
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["errors"] == [], report
    assert all(report["calls"]), report
    # The session's zynseq is still the timebase master: the JACK position carries its tempo (BBT)
    client = jack.Client("zyntest_state_threads_bbt", servername=jack_server.name, no_start_server=True)
    try:
        _, pos = client.transport_query_struct()
        assert pos.valid & jack.POSITION_BBT, "no timebase master"
    finally:
        client.close()
