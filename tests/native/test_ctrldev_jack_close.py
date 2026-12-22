"""Controller drivers' Python JACK clients end without jack2 cancelling a thread inside Python.

jack2's jack_deactivate() (also in jack_client_close()) stops the process thread with an asynchronous
pthread_cancel(): a thread cancelled inside a Python process callback, running or waiting for the GIL, dies holding
the GIL (the process hangs) or halfway through a change of the interpreter's state (a segfault later). The drivers
now stop their clients with zyngine/zynthian_jack_process.py. Each scenario runs in a child process (the driver
code, with four Python threads that want the GIL all the time in the driver's process), so a hang can't take the
test run with it.
"""

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = [pytest.mark.native, pytest.mark.jack]

REPO = Path(__file__).resolve().parents[2]

PRELUDE = """
    import random, sys, threading, time
    sys.path.insert(0, sys.argv[1])
    import tests.bootstrap  # noqa: the sandbox, before any production import
    import zyngine.zynthian_state_manager  # noqa: import order (tests/conftest.py)
    import jack
    from zyngine.zynthian_jack_process import zynthian_jack_process

    def busy():                                # Python threads that want the GIL all the time
        while True:
            sum(range(2000))

    def start_busy_threads(n=4):
        for _ in range(n):
            threading.Thread(target=busy, daemon=True).start()
"""

# Akai APC Key25 mk2: the step sequencer's clock monitor (StepSyncProvider, its own process) is enabled and
# disabled with the step sequencer mode. Disabling deactivated its client: the monitor hung at once, the step
# sequencer got no more steps.
STEP_SYNC_SCRIPT = textwrap.dedent(PRELUDE + """
    from zyngine.ctrldev.zynthian_ctrldev_akai_apc_key25_mk2 import StepSyncProvider

    # zynseq's ports, with MIDI clock on "clock"
    zynseq = jack.Client("zynseq")
    out = zynseq.midi_outports.register("output")
    clock = zynseq.midi_outports.register("clock")
    def zynseq_process(nframes):
        out.clear_buffer()
        clock.clear_buffer()
        clock.write_midi_event(0, b"\\xf8")
    zynseq_jack = zynthian_jack_process(zynseq, zynseq_process)
    zynseq_jack.activate()

    class Provider(StepSyncProvider):
        def _init(self):
            super()._init()
            start_busy_threads()
        def _process(self, nframes):
            sum(range(300))
            super()._process(nframes)

    steps = []
    provider = Provider(4, steps.append)
    for i in range(int(sys.argv[2])):
        provider.enable()
        time.sleep(random.random() * 0.03)
        provider.disable()
    provider.enable()
    end = time.monotonic() + 5
    while time.monotonic() < end and len(steps) < 3:
        time.sleep(0.01)
    print("steps", len(steps), flush=True)
    provider.end()
    provider.join(10)
    print("alive" if provider.is_alive() else f"exitcode {provider.exitcode}", flush=True)
    if provider.is_alive():
        provider.kill()
    zynseq_jack.close()
""")

# A driver's midiproc task (zynthian_ctrldev_base.init_midiproc()/end_midiproc()), here the mode enforcer's:
# end_midiproc() SIGTERMs it, it closes its client and exits.
MIDIPROC_SCRIPT = textwrap.dedent(PRELUDE + """
    from zyngine.ctrldev.zynthian_ctrldev_base import zynthian_ctrldev_base
    from zyngine.ctrldev.zynthian_ctrldev_base_moder import zynthian_ctrldev_base_moder

    class Driver(zynthian_ctrldev_base_moder, zynthian_ctrldev_base):
        def __init__(self):  # only what the midiproc needs
            self.midiproc = None
            self.midiproc_jackname = None
        n = 0
        def get_driver_name(self):  # a name per task: jackd may still be removing the last one
            return f"zyntest_moder{self.n}"
        def midiproc_task(self, jackname):
            start_busy_threads(2)  # 4 starve its main thread so long, on a busy machine, that end_midiproc() kills it
            super().midiproc_task(jackname)

    def connected():
        # jack2 connects only ports of active clients: the task runs its client (and handles SIGTERM)
        try:
            probe.connect(probe_out, f"{name}:in_1")
            return True
        except jack.JackError:
            return False

    probe = jack.Client("zyntest_probe_moder")
    probe_out = probe.midi_outports.register("out")
    probe.activate()
    driver = Driver()
    for i in range(int(sys.argv[2])):
        driver.n = i
        driver.init_midiproc()
        proc = driver.midiproc
        name = driver.midiproc_jackname
        end = time.monotonic() + 10
        running = connected()
        while not running and time.monotonic() < end:
            time.sleep(0.01)
            running = connected()
        if running:
            time.sleep(random.random() * 0.03)
        else:
            print("not running", flush=True)
        driver.end_midiproc()
        # A task whose process thread didn't get the GIL in time exits without closing: jackd removes it
        end = time.monotonic() + 5
        while probe.get_ports(f"{name}:") and time.monotonic() < end:
            time.sleep(0.01)
        if not running or proc.exitcode != 0 or probe.get_ports(f"{name}:"):
            print(f"exitcode {proc.exitcode}, ports {probe.get_ports(name + ':')}", flush=True)
            break
    else:
        print("ended", flush=True)
    probe.deactivate()  # no Python process callback: nothing to end first
    probe.close()
""")


def run_script(script, jack_server, count, timeout):
    # timeout: below the test's own (pytest-timeout's thread method would end the whole run)
    return subprocess.run([sys.executable, "-c", script, str(REPO), str(count)], cwd=REPO,
                          env=jack_server.client_env(ZYNTHIAN_TEST_JACK="1"), capture_output=True, text=True,
                          timeout=timeout)


def test_apc_key25_step_sync_survives_enable_disable(jack_server):
    result = run_script(STEP_SYNC_SCRIPT, jack_server, 20, 50)
    assert result.returncode == 0, result.stderr[-2000:]
    lines = result.stdout.split("\n")
    assert int(lines[0].split()[1]) >= 3, result.stdout + result.stderr[-2000:]  # it still monitors the clock
    assert lines[1] == "exitcode 0", result.stdout + result.stderr[-2000:]  # "stop" ended it, client closed


def test_midiproc_closes_its_client_on_end(jack_server):
    result = run_script(MIDIPROC_SCRIPT, jack_server, 3, 50)
    assert result.returncode == 0 and "ended" in result.stdout, result.stdout + result.stderr[-2000:]
