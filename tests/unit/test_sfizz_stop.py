"""zynthian_engine_sfizz.stop(): sfizz_jack ends by itself after "quit", closing its JACK client.

sfizz_jack 1.2.3 acts on "quit" when its main thread wakes up, once a second; then it closes its
JACK client. Killed before that, it leaves a dead client active in the JACK graph: jackd2 then
switches graphs only once per client timeout (-t 2000: 2 s) until it has removed the dead client,
and every deactivate/close of other clients in the meantime waits for a switch (a snapshot load
replacing 20 jalvs and 4 sfizz stalled the audio for 28 s)."""

import sys
import time

import pexpect

from zyngine.zynthian_engine_sfizz import zynthian_engine_sfizz

# A stand-in for sfizz_jack: its command line thread sets a flag on "quit", its main thread checks
# it once a second, then "closes the JACK client" (writes the file) and ends
FAKE_SFIZZ = r"""
import sys, threading, time
closed_path = sys.argv[1]
quit = threading.Event()
def cli():
    for line in sys.stdin:
        if line.strip() == "quit":
            quit.set()
            return
threading.Thread(target=cli, daemon=True).start()
print("> ", flush=True)
while not quit.is_set():
    time.sleep(1)
print("Closing...", flush=True)
time.sleep(0.05)
open(closed_path, "w").write("closed")
"""


def fake_engine(proc):
    engine = object.__new__(zynthian_engine_sfizz)
    engine.proc = proc
    engine.name = "sfizz"
    engine.jackname = "sfizz-01"
    engine.proc_exit = False
    return engine


def test_stop_lets_sfizz_close_its_jack_client(tmp_path):
    closed = tmp_path / "closed"
    proc = pexpect.spawn(sys.executable, ["-c", FAKE_SFIZZ, str(closed)])
    proc.expect("> ")
    # just after its main thread's wake-up: the longest wait for the next one
    time.sleep(0.05)
    t = time.monotonic()
    fake_engine(proc).stop()
    assert closed.exists(), "sfizz was killed before it closed its JACK client"
    assert time.monotonic() - t < 2.0
    assert not proc.isalive()


def test_stop_kills_a_hung_sfizz(tmp_path):
    proc = pexpect.spawn("sh", ["-c", "trap '' HUP INT TERM; echo '> '; sleep 30"])
    proc.expect("> ")
    t = time.monotonic()
    fake_engine(proc).stop()
    assert not proc.isalive()
    assert time.monotonic() - t < zynthian_engine_sfizz.QUIT_GRACE + 1.0
