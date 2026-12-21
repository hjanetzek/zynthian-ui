"""A JACK port unregistered while autoconnect lists the ports. python-jack's Client.get_ports lists the
names, then looks each one up (get_port_by_name): a port gone in between raises JackError. On a
device the modulation renderer's gc removed a CV input during a pass started by the "Modulation
routes" thread:

    jack.JackError: Port 'zynmod:cv_in_1' not available

The pass aborted, its request lost (deferred_audio_connect was already cleared), and the thread died
with a traceback. Now the listing retries, then skips the vanished ports; a pass that still fails
sets its deferred flag again; the thread logs a warning."""

import logging
import re
import threading
from types import SimpleNamespace

import jack
import pytest

from zynautoconnect import zynthian_autoconnect as zac


class Port:
    def __init__(self, name, uuid, is_input):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.uuid = uuid
        self.is_input = is_input
        self.is_output = not is_input


SYNTH = [Port("Synth-01:out_l", 51, False), Port("Synth-01:out_r", 52, False)]
STRIP = [Port("zynmixer_chan:input_01a", 10, True), Port("zynmixer_chan:input_01b", 11, True)]
GONE = Port("zynmod:cv_in_1", 90, True)
ROUTES = {"zynmixer_chan:input_01": ["Synth-01"]}
EXPECTED = {("Synth-01:out_l", "zynmixer_chan:input_01a"), ("Synth-01:out_r", "zynmixer_chan:input_01b")}


class RacyJack:
    """get_ports raises like python-jack when a listed port vanished, the first `fails` times"""

    def __init__(self, ports, fails=1):
        self.ports = ports
        self.fails = fails
        self.calls = 0
        self.connections = set()

    def _listed(self, name_pattern="", is_audio=False, is_midi=False, is_input=False,
                is_output=False, is_physical=False):
        return [p for p in self.ports + [GONE] if re.search(name_pattern, p.name)
                and (not is_input or p.is_input) and (not is_output or p.is_output)
                and not is_physical]

    def get_ports(self, *args, **kwargs):
        self.calls += 1
        if self.fails is None or self.calls <= self.fails:
            if GONE in self._listed(*args, **kwargs):
                raise jack.JackError(f"Port {GONE.name!r} not available")
        return [p for p in self._listed(*args, **kwargs) if p is not GONE]

    def get_port_by_name(self, name):
        for p in self.ports:
            if p.name == name:
                return p
        raise jack.JackError(f"Port {name!r} not available")

    def get_all_connections(self, dst):
        return [SimpleNamespace(name=s) for s, d in self.connections if d == dst]

    def connect(self, src, dst):
        self.connections.add((src, dst))

    def disconnect(self, src, dst):
        self.connections.discard((src, dst))


def listing_by_name(client, *args, **kwargs):
    """Stands in for python-jack's Client.get_ports: the names jack_get_ports lists, each looked up
    with client.get_port_by_name"""
    return [client.get_port_by_name(p.name) for p in client._listed(*args, **kwargs)]


@pytest.fixture
def setup(monkeypatch):
    def run(fake):
        chain = SimpleNamespace(is_audio=lambda: True)
        monkeypatch.setattr(zac, "jclient", fake)
        monkeypatch.setattr(zac, "lock", threading.Lock())
        monkeypatch.setattr(zac, "_failed_passes", set())
        monkeypatch.setattr(zac, "deferred_audio_connect", True)
        monkeypatch.setattr(zac, "_jack_client_get_ports", listing_by_name)
        monkeypatch.setattr(zac.jack, "get_property", lambda subject, key: None)
        monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
            chains={1: chain}, get_chain=lambda cid: chain, processors={},
            get_chain_audio_routing=lambda cid: {d: set(s) for d, s in ROUTES.items()}))
        monkeypatch.setattr(zac, "state_manager", SimpleNamespace(audio_player=None, audio2midi_in=[]))
        monkeypatch.setattr(zac, "hw_audio_dst_ports", [])
        monkeypatch.setattr(zac, "sidechain_ports", [])
        monkeypatch.setattr(zac, "zyn_routed_audio", {})
        return fake
    return run


def test_a_port_vanishing_once_is_retried(setup):
    fake = setup(RacyJack(SYNTH + STRIP, fails=1))
    zac.audio_autoconnect()
    assert fake.connections == EXPECTED
    assert not zac.deferred_audio_connect


def test_a_port_vanishing_twice_is_skipped(setup):
    """Both tries raise: the ports are listed one by one, the vanished one left out"""
    fake = setup(RacyJack(SYNTH + STRIP, fails=2))
    assert zac._get_ports(is_input=True, is_audio=True) == STRIP
    fake.calls = 0
    zac.audio_autoconnect()
    assert fake.connections == EXPECTED
    assert not zac.deferred_audio_connect


def test_a_failing_pass_stays_deferred_and_logs_once(setup, monkeypatch, caplog):
    fake = setup(RacyJack(SYNTH + STRIP, fails=None))

    def fail(client, *args, **kwargs):
        raise jack.JackError("Port 'zynmod:cv_in_1' not available")
    monkeypatch.setattr(zac, "_jack_client_get_ports", fail)
    with caplog.at_level(logging.DEBUG, logger=zac.logger.name):
        zac.audio_autoconnect()
        assert zac.deferred_audio_connect
        zac.audio_autoconnect()
        assert zac.deferred_audio_connect
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "zynmod:cv_in_1" in warnings[0].getMessage()
    assert not warnings[0].exc_info  # a JACK race: no traceback
    # The lock was released: the next pass completes
    fake.fails = 0
    caplog.clear()
    with caplog.at_level(logging.INFO, logger=zac.logger.name):
        zac.audio_autoconnect()
    assert fake.connections == EXPECTED and not zac.deferred_audio_connect
    assert any("completes again" in r.getMessage() for r in caplog.records)


def test_a_failing_midi_pass_stays_deferred(monkeypatch):
    def boom():
        raise RuntimeError("bug")
    monkeypatch.setattr(zac, "lock", threading.Lock())
    monkeypatch.setattr(zac, "_failed_passes", set())
    monkeypatch.setattr(zac, "deferred_midi_connect", False)
    monkeypatch.setattr(zac, "_midi_autoconnect", boom)
    zac.midi_autoconnect()
    assert zac.deferred_midi_connect
    assert not zac.lock.locked()


def test_the_proxy_skips_vanished_ports(monkeypatch):
    """_VanishedPortsSkipped stands in for the client in python-jack's own get_ports"""
    fake = RacyJack(SYNTH + STRIP)
    proxy = zac._VanishedPortsSkipped(fake)
    assert proxy.get_port_by_name(GONE.name) is None
    assert proxy.get_port_by_name(SYNTH[0].name) is SYNTH[0]
    assert proxy.ports is fake.ports  # anything else is the client's
    assert zac._VanishedPortsSkipped._port_list_from_pointers is jack.Client._port_list_from_pointers


def test_the_modulation_routes_thread_logs_instead_of_raising(caplog):
    from zyngine import zynthian_modulation
    calls = []

    def request(fast):
        calls.append(fast)
        if fast:
            raise jack.JackError("Port 'zynmod:cv_in_1' not available")

    errors = []
    old_hook = threading.excepthook
    threading.excepthook = lambda args: errors.append(args)
    try:
        with caplog.at_level(logging.WARNING):
            t = threading.Thread(target=zynthian_modulation.ModulationManager._connect_routes,
                                 args=(request,), name="Modulation routes")
            t.start()
            t.join()
    finally:
        threading.excepthook = old_hook
    assert not errors
    assert calls == [True, False]  # the deferred request is set
    assert any("Modulation routes" in r.getMessage() for r in caplog.records)
