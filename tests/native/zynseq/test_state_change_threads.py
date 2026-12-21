"""zynseq: the sequences' state changes read while their tracks are added and removed.

zynseq.py's status thread ("Status Manager") polls getStateChange(), which walks the sequences of the current
scene and asks each one whether it changed: Sequence::isModified() walks the sequence's track vector. The UI thread
adds and removes tracks (arranger, song import, chain changes) meanwhile, and the JACK process thread walks the
same vector when it plays the sequence. A track vector reallocated under the walk: SIGSEGV in
Track::isModified() <- Sequence::isModified() <- getStateChange() (a core of the UI's status thread).

The walks read freed memory now and then; a crash needs the freed vector to be unmapped. So the threads run in a
child process with libzynseq built with AddressSanitizer (conftest's ``zynseq_asan``): the first read of a freed
vector ends the child with ASan's report. JACK runs in freewheel (the process thread clocks the sequencer as fast
as it can).
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native, pytest.mark.jack]

REPO = Path(__file__).resolve().parents[3]
SECONDS = 5.0  # the threads go on this long

SCRIPT = textwrap.dedent("""
    import ctypes, json, os, sys, threading, time
    sys.path.insert(0, sys.argv[1])
    os.environ["ZYNTHIAN_TEST_ZYNSEQ_LIB"] = sys.argv[3]
    import jack
    from tests.jacktest import JackTestServer
    server = JackTestServer(sys.argv[4], die_with_parent=True)   # sets $JACK_DEFAULT_SERVER
    server.start()
    from tests.native.zynseq.conftest import (MODE_END_IMMEDIATE, MODE_START_IMMEDIATE, REPEAT_ENDLESS, STARTING,
                                              load_libzynseq)
    lib = load_libzynseq()
    lib.getStateChange.restype = ctypes.c_uint32
    lib.getStateChange.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32]
    lib.init(b"zyntest_seq_state_threads")
    lib.reset()                                       # 17 phrases x 8 sequences, each with a track
    lib.setTempo(400.0)
    SEQS = 8
    if sys.argv[5] == "playing":
        for seq in range(SEQS):
            lib.setSequenceMode(0, 0, seq, MODE_START_IMMEDIATE | MODE_END_IMMEDIATE)
            lib.setSequenceRepeat(0, 0, seq, REPEAT_ENDLESS)
            lib.setPlayState(0, 0, seq, STARTING)

    runner = jack.Client("zyntest_seq_state_freewheel", no_start_server=True)
    runner.activate()
    runner.set_freewheel(True)                       # the process thread clocks the sequencer meanwhile
    counts = {"polls": 0, "edits": 0}
    deadline = time.monotonic() + float(sys.argv[2])

    def status():                                     # zynseq.py's status thread (three: more walks to race)
        states = (ctypes.c_uint32 * 256)()
        while time.monotonic() < deadline:
            lib.getStateChange(states, 256)
            counts["polls"] += 1

    def edit():                                       # the UI thread: tracks added and removed
        while time.monotonic() < deadline:
            for seq in range(SEQS):
                for _ in range(64):                    # the track vector grows and moves
                    lib.addTrackToSequence(0, 0, seq, 0xFFFFFFFF)
                while lib.getTracksInSequence(0, 0, seq) > 1:
                    lib.removeTrackFromSequence(0, 0, seq, 0)
                counts["edits"] += 1

    threads = [threading.Thread(target=status) for _ in range(3)] + [threading.Thread(target=edit)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        runner.set_freewheel(False)
    print(json.dumps(counts), flush=True)
""")


@pytest.mark.parametrize("play", ["stopped", "playing"])
def test_state_changes_polled_while_tracks_change(zynseq, jack_server, zynseq_asan, play):
    """getStateChange() in one thread, tracks added and removed in another (the sequences stopped: the status
    thread's walk, as in the core; playing: also the process thread's): no access to freed memory"""
    # The child runs its own jackd (see test_play_state_threads.py)
    server = f"{jack_server.name}_state"
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO), str(SECONDS), str(zynseq_asan.lib), server,
                             play],
                            cwd=REPO, env=os.environ | zynseq_asan.env | {"JACK_DEFAULT_SERVER": server},
                            capture_output=True, text=True, timeout=40)
    assert "AddressSanitizer" not in result.stderr, result.stderr[-4000:]
    assert result.returncode == 0, f"exit {result.returncode}: {result.stderr[-2000:]}"
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["polls"] > 1000 and report["edits"] > 10, report   # an edit: 64 tracks added to 8 sequences, removed
