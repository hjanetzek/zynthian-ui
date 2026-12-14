"""New ports and the routes: with PipeWire (pipewire-jack) a client's new ports reach zynthian's
JACK client asynchronously, after the engine's start returned. Factory snapshot 006-Tide in CI
(PipeWire, aarch64): the main chain's compressor, the last processor the load started, wasn't
listed yet in the load's final autoconnect pass and nothing requested another one: the main
output stayed without sources for the whole snapshot."""

from types import SimpleNamespace

import pytest

from zynautoconnect import zynthian_autoconnect as zac


@pytest.fixture
def flags(monkeypatch):
    monkeypatch.setattr(zac, "deferred_audio_connect", False)
    monkeypatch.setattr(zac, "deferred_midi_connect", False)


def test_a_new_port_requests_a_deferred_autoconnect(flags):
    zac.cb_jack_port_registration(SimpleNamespace(name="Calf_Compressor-01:out_l"), True)
    assert zac.deferred_audio_connect and zac.deferred_midi_connect


def test_a_port_going_requests_nothing(flags):
    zac.cb_jack_port_registration(SimpleNamespace(name="Calf_Compressor-01:out_l"), False)
    assert not zac.deferred_audio_connect and not zac.deferred_midi_connect


def test_start_registers_the_callback(monkeypatch):
    calls = []

    class FakeClient:
        def __init__(self, name):
            pass

        def __getattr__(self, name):
            return lambda *args, **kwargs: calls.append((name, args))

    # start() sets these module globals: restored after the test
    for name in ("exit_flag", "jclient", "thread", "lock", "chain_manager", "state_manager",
                 "hw_audio_dst_ports", "sidechain_map"):
        monkeypatch.setattr(zac, name, getattr(zac, name, None))
    monkeypatch.setattr(zac, "jclient", None)
    monkeypatch.setattr(zac.jack, "Client", FakeClient)
    monkeypatch.setattr(zac, "init", lambda: None)
    monkeypatch.setattr(zac, "get_hw_audio_dst_ports", lambda: [])
    monkeypatch.setattr(zac, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
    zac.start(SimpleNamespace(chain_manager=None))
    names = [n for n, _ in calls]
    assert ("set_port_registration_callback", (zac.cb_jack_port_registration,)) in calls
    assert names.index("set_port_registration_callback") < names.index("activate")


class LateJack:
    """Lists a pattern's ports only from its n-th query on (pipewire-jack's late registry)"""

    def __init__(self, late):
        self.late = dict(late)
        self.queries = {}

    def get_ports(self, pattern):
        self.queries[pattern] = self.queries.get(pattern, 0) + 1
        n = self.late.get(pattern, 1)
        return ["port"] if n is not None and self.queries[pattern] >= n else []


def test_wait_for_ports_until_listed(monkeypatch):
    fake = LateJack({"Calf_Compressor-01": 4})
    monkeypatch.setattr(zac, "jclient", fake)
    assert zac.wait_for_ports(["zynmixer_bus", "Calf_Compressor-01", None, ""], timeout=5) == []
    assert fake.queries["Calf_Compressor-01"] == 4
    assert fake.queries["zynmixer_bus"] == 1


def test_wait_for_ports_gives_up_after_the_timeout(monkeypatch):
    monkeypatch.setattr(zac, "jclient", LateJack({"Gone-01": None}))
    assert zac.wait_for_ports(["Gone-01", "zynmixer_bus"], timeout=0.1) == ["Gone-01"]


def test_wait_for_ports_without_jack(monkeypatch):
    monkeypatch.setattr(zac, "jclient", None)
    assert zac.wait_for_ports(["a", "a", None]) == ["a"]
