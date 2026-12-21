"""zynseq: a pattern read while MIDI input records into it.

With MIDI recording on, the JACK process thread adds the notes it receives to the selected pattern (and removes
them again in step capture: a note-on on a note that is there). The pattern editor and the state saving read
that pattern from the UI thread meanwhile: getPatternState()/getState() walk its event vector, the note queries
(getNoteVelocity(), getNoteDuration(), ...) look a note up in it. An insert reallocates the vector and a removal
deletes the event, so the readers read freed memory: wrong values, or a crash.

Reading freed memory seldom crashes at once, so the child runs libzynseq built with AddressSanitizer (conftest's
``zynseq_asan``): the first read of a freed event or vector ends the child with ASan's report. JACK runs in
freewheel with a MIDI source sending a note-on each cycle, so the process thread records as fast as it can.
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
SECONDS = 5.0  # the reads go on this long

SCRIPT = textwrap.dedent("""
    import ctypes, json, os, sys, threading, time
    sys.path.insert(0, sys.argv[1])
    os.environ["ZYNTHIAN_TEST_ZYNSEQ_LIB"] = sys.argv[3]
    import jack
    from tests.jacktest import JackTestServer
    server = JackTestServer(sys.argv[4], die_with_parent=True)   # sets $JACK_DEFAULT_SERVER
    server.start()
    from tests.native.zynseq.conftest import load_libzynseq
    lib = load_libzynseq()
    lib.enableMidiRecord.argtypes = [ctypes.c_bool]
    lib.enableMidiRecord.restype = None
    lib.getNoteStutterSpeed.argtypes = [ctypes.c_uint32, ctypes.c_uint8]
    lib.getNoteStutterSpeed.restype = ctypes.c_uint8
    lib.getPatternSelectionKeys.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32,
                                            ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8]
    lib.getPatternSelectionKeys.restype = ctypes.c_uint32
    lib.init(b"zyntest_seq_rec_threads")
    # The recorded MIDI comes through the router's step ring (zynseq has no input port)
    zyncore = ctypes.CDLL(sys.argv[5])
    assert zyncore.init_zyncore() == 0
    zyncore.zmop_get_step_ring.restype = ctypes.c_void_p
    lib.setRecordRing.argtypes = [ctypes.c_void_p]
    assert lib.setRecordRing(zyncore.zmop_get_step_ring()) == 0
    lib.reset()                                       # each sequence with a track and a pattern
    pattern = lib.getPattern(0, 0, 0, 0, 0)
    lib.selectPattern(pattern)                        # sequence 0/0/0 stopped: step capture
    steps = lib.getSteps()
    lib.enableMidiRecord(True)

    # A note-on each cycle: step capture adds it at the playhead's step and advances; a lap of the pattern later
    # the same notes come again and are removed (60 on lap 0, 61 on lap 1, both removed on laps 2 and 3)
    src = jack.Client("zyntest_seq_rec_src", no_start_server=True)
    port = src.midi_outports.register("out")
    sent = [0]
    @src.set_process_callback
    def process(nframes):
        port.clear_buffer()
        n = sent[0]
        port.write_midi_event(0, bytes([0x90, 60 + (n // steps) % 2, 100]))
        sent[0] = n + 1
    src.activate()
    src.connect(port, "ZynMidiRouter:dev0_in")
    src.connect("zyntest_seq_rec_threads:output", "ZynMidiRouter:step_in")   # zynseq => router, as autoconnect

    stop = threading.Event()
    reads = [0, 0]
    def read_state(i):
        while not stop.is_set():
            json.loads(lib.getPatternState(pattern))
            if reads[i] % 8 == 0:
                json.loads(lib.getState())
            reads[i] += 1
    def read_notes():
        keys = (ctypes.c_uint32 * 256)()
        while not stop.is_set():
            for step in range(steps):
                for note in (60, 61):
                    lib.getNoteVelocity(step, note)
                    lib.getNoteDuration(step, note)
                    lib.getNoteStart(step, note)
                    lib.getNoteStutterSpeed(step, note)
            lib.getPatternSelectionKeys(pattern, keys, 256, 0, steps - 1, 0, 127)
            lib.isPatternEmpty(pattern)
    threads = [threading.Thread(target=read_state, args=(0,)), threading.Thread(target=read_state, args=(1,)),
               threading.Thread(target=read_notes)]
    src.set_freewheel(True)                           # the process thread runs cycle after cycle
    try:
        for t in threads:
            t.start()
        time.sleep(float(sys.argv[2]))
    finally:
        stop.set()
        for t in threads:
            t.join()
        src.set_freewheel(False)
    print(json.dumps({"sent": sent[0], "reads": sum(reads)}), flush=True)
    os._exit(0)                                       # not through the Python process callback's teardown
""")


def test_reads_of_a_recording_pattern(zynseq, jack_server, zynseq_asan):
    """The selected pattern read from other threads while MIDI input records into it: no access to freed memory"""
    from tests.native.support import lib_path, missing_lib_reason
    if missing_lib_reason("zyncore"):
        pytest.skip(missing_lib_reason("zyncore"))
    # The child runs its own jackd (see test_play_state_threads.py)
    server = f"{jack_server.name}_rec"
    result = subprocess.run([sys.executable, "-c", SCRIPT, str(REPO), str(SECONDS), str(zynseq_asan.lib), server,
                             str(lib_path("zyncore"))],
                            cwd=REPO, env=os.environ | zynseq_asan.env | {"JACK_DEFAULT_SERVER": server},
                            capture_output=True, text=True, timeout=60)
    assert "AddressSanitizer" not in result.stderr, result.stderr[-4000:]
    assert result.returncode == 0, f"exit {result.returncode}: {result.stderr[-2000:]}"
    report = json.loads(result.stdout.splitlines()[-1])
    assert report["sent"] > 1000 and report["reads"] > 100, report
