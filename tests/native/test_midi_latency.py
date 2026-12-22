"""The recording offset's measurement (zynautoconnect/zynthian_midi_latency.py, docs/architecture.md "Recording
offset"): a probe note out of a MIDI output, timed back on an input, on the private dummy jackd (real time, not
freewheel: the measurement waits in wall-clock time). A "device" with a MIDI thru that answers N frames into the
cycle it receives the probe in: the round trip is a period (the cycle between the two clients, either order) plus N.
Nothing answering: None."""

import pytest

from tests.jacktest import TestClient
from zynautoconnect.zynthian_midi_latency import PROBE_NOTE, measure_round_trip

pytestmark = [pytest.mark.native, pytest.mark.jack]


class Thru(TestClient):
    """A device's MIDI thru: what comes in goes out delay frames later in the same cycle"""

    def __init__(self, server, delay, name="zyntest_thru"):
        super().__init__(server, name)
        self.inport = self.client.midi_inports.register("in")
        self.outport = self.client.midi_outports.register("out")
        self.delay = delay

    def process(self, frame, nframes):
        self.outport.clear_buffer()
        for offset, data in self.inport.incoming_midi_events():
            self.outport.write_midi_event(min(nframes - 1, offset + self.delay), bytes(data))


@pytest.mark.parametrize("delay", [0, 100])
def test_the_round_trip_through_a_thru(jack_server, delay):
    thru = Thru(jack_server, delay)
    thru.activate()
    try:
        frames = measure_round_trip("zyntest_thru:in", "zyntest_thru:out", tries=3, timeout=1.0,
                                    servername=jack_server.name)
    finally:
        thru.close()
    assert frames == jack_server.period + delay, frames


def test_nothing_coming_back_is_none(jack_server):
    """The probe into one thru, the input measured on another's output (nothing feeds that one)"""
    a, b = Thru(jack_server, 0, "zyntest_thru_a"), Thru(jack_server, 0, "zyntest_thru_b")
    a.activate()
    b.activate()
    try:
        assert measure_round_trip("zyntest_thru_a:in", "zyntest_thru_b:out", tries=1, timeout=0.3,
                                  servername=jack_server.name) is None
    finally:
        a.close()
        b.close()


def test_the_probe_is_a_quiet_note():
    assert PROBE_NOTE == 0
