"""zynseq: a pattern edited while it plays.

The pattern editor (UI thread) adds and removes the notes of a pattern while the JACK process thread plays it:
Track::getEvent() walks the pattern's event vector at each clock. An edit inserts into or erases from that
vector (reallocating it) and deletes the removed events, so the player read freed memory: wrong events, or a
crash.

Reading freed memory seldom crashes at once, so the child runs libzynseq built with AddressSanitizer (conftest's
``zynseq_asan``): the first read of a freed event or vector ends the child with ASan's report. The edits run with JACK in freewheel (the process thread clocks
the sequencer as fast as it can).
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
SECONDS = 5.0  # the edits go on this long

SCRIPT = textwrap.dedent("""
    import json, os, sys, time
    sys.path.insert(0, sys.argv[1])
    os.environ["ZYNTHIAN_TEST_ZYNSEQ_LIB"] = sys.argv[3]
    import jack
    from tests.jacktest import JackTestServer
    server = JackTestServer(sys.argv[4], die_with_parent=True)   # sets $JACK_DEFAULT_SERVER
    server.start()
    from tests.native.zynseq.conftest import (MODE_END_IMMEDIATE, MODE_START_IMMEDIATE, PLAYING, REPEAT_ENDLESS,
                                              STARTING, load_libzynseq)
    lib = load_libzynseq()
    lib.init(b"zyntest_seq_edit_threads")
    lib.reset()                                       # each sequence with a track and a pattern
    lib.setTempo(400.0)
    pattern = lib.getPattern(0, 0, 0, 0, 0)
    lib.selectPattern(pattern)
    lib.setSequenceMode(0, 0, 0, MODE_START_IMMEDIATE | MODE_END_IMMEDIATE)
    lib.setSequenceRepeat(0, 0, 0, REPEAT_ENDLESS)
    lib.setPlayState(0, 0, 0, STARTING)

    runner = jack.Client("zyntest_seq_edit_freewheel", no_start_server=True)
    runner.activate()
    runner.set_freewheel(True)                       # the process thread runs cycle after cycle
    edits = 0
    deadline = time.monotonic() + float(sys.argv[2])
    try:
        while time.monotonic() < deadline:
            # fill the pattern note by note (the event vector grows and moves), then empty it (events deleted)
            for step in range(lib.getSteps()):
                for note in range(60, 68):
                    lib.addNote(step, note, 100, 0.5, 0.0)
                    edits += 1
            for step in range(0, lib.getSteps(), 2):
                lib.removeNote(step, 60)
                edits += 1
            lib.clearNotes()
            edits += 1
        playing = lib.getPlayState(0, 0, 0) == PLAYING
    finally:
        runner.set_freewheel(False)
    print(json.dumps({"edits": edits, "playing": playing}), flush=True)
""")


def test_edits_of_a_playing_pattern(zynseq, jack_server, zynseq_asan):
    """Notes added and removed from the UI thread while JACK plays their pattern: no access to freed memory"""
    # The child runs its own jackd (see test_play_state_threads.py)
    server = f"{jack_server.name}_edit"
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO), str(SECONDS), str(zynseq_asan.lib), server],
                            cwd=REPO, env=os.environ | zynseq_asan.env | {"JACK_DEFAULT_SERVER": server},
                            capture_output=True, text=True, timeout=40)
    assert "AddressSanitizer" not in result.stderr, result.stderr[-4000:]
    assert result.returncode == 0, f"exit {result.returncode}: {result.stderr[-2000:]}"
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["edits"] > 1000 and report["playing"], report
