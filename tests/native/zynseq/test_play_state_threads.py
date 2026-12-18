"""zynseq's list of playing sequences, changed by the UI thread and the JACK process thread at once.

A pad press (togglePlayState / setPlayState from the UI thread) walks SequenceManager's list of playing
sequences to stop the other sequences of the started one's group, and adds the started one. The JACK process
thread walks the same list at each clock and removes the sequences that stopped. When it removed one while the
UI thread was walking the list, the UI thread's iterator ran past the list's end, into the vector's unused
capacity, and called getGroup() on a NULL or stale pointer: a SIGSEGV in Sequence::getGroup() under
SequenceManager::setPlayState() (seen on a Duet while switching clips in the launcher's pad mode).

A crash would end the process, so the pad presses run in a child process with JACK in freewheel (the process
thread clocks the sequencer as fast as it can): a crash fails the test instead of the test session.
"""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from tests.native.support import lib_path

pytestmark = [pytest.mark.native, pytest.mark.jack]

REPO = Path(__file__).resolve().parents[3]
SECONDS = 5.0  # the pad presses go on this long

SCRIPT = textwrap.dedent("""
    import json, os, sys, time
    sys.path.insert(0, sys.argv[1])
    os.environ["ZYNTHIAN_TEST_ZYNSEQ_LIB"] = sys.argv[3]
    import jack
    from tests.jacktest import JackTestServer
    server = JackTestServer(sys.argv[4], die_with_parent=True)   # sets $JACK_DEFAULT_SERVER
    server.start()
    from tests.native.zynseq.conftest import (MODE_END_IMMEDIATE, MODE_START_IMMEDIATE, REPEAT_ENDLESS, STARTING,
                                              load_libzynseq)
    lib = load_libzynseq()
    lib.init(b"zyntest_seq_play_threads")
    lib.reset()                                       # 17 phrases x 8 sequences, each with a pattern
    lib.setTempo(400.0)
    PHRASES, GROUPS = 16, 8
    for phrase in range(PHRASES):
        for chan in range(GROUPS):
            # one group per channel, as the launcher's pads of a chain: starting a pad stops the chain's other one
            lib.setSequenceGroup(0, phrase, chan, chan)
            lib.setSequenceMode(0, phrase, chan, MODE_START_IMMEDIATE | MODE_END_IMMEDIATE)
            lib.setSequenceRepeat(0, phrase, chan, REPEAT_ENDLESS)

    runner = jack.Client("zyntest_seq_play_freewheel", no_start_server=True)
    runner.activate()
    runner.set_freewheel(True)                       # the process thread runs cycle after cycle
    presses = 0
    deadline = time.monotonic() + float(sys.argv[2])
    try:
        while time.monotonic() < deadline:
            # switch every chain to the next phrase's clip: the process thread drops the stopped ones meanwhile
            for chan in range(GROUPS):
                lib.setPlayState(0, presses % PHRASES, chan, STARTING)
            presses += 1
    finally:
        runner.set_freewheel(False)
    print(json.dumps({"presses": presses * GROUPS, "playing": lib.getPlayingSequences()}), flush=True)
""")


@pytest.mark.xfail(strict=True, reason="setPlayState() walks the playing list while the process thread changes it")
def test_pad_presses_while_the_process_thread_drops_stopped_sequences(zynseq, jack_server):
    """Clip switches from the UI thread while JACK clocks the sequencer: no crash"""
    # The child runs its own jackd: its libzynseq would take the session server's timebase master from the
    # session's zynseq (and drop it at its exit); the test process itself connecting to a second server crashed its libjack
    server = f"{jack_server.name}_play"
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO), str(SECONDS), str(lib_path("zynseq")), server],
                            cwd=REPO, env=os.environ | {"JACK_DEFAULT_SERVER": server},  # jackd and its drivers as here
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, f"exit {result.returncode}: {result.stderr[-2000:]}"
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["presses"] > 1000, report
