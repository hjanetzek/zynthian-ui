"""zynautoconnect's audio routes pair ports by position (1st output -> 1st input: left -> left).
PipeWire (pipewire-jack) lists a client's ports by their port id, which it reuses last freed
first: zynmixer's strip ports, unregistered and registered again by a snapshot load, came back
listed b before a, and every such chain got left and right swapped (CI test-snapshots, PipeWire:
"Ultramaster_KR-106-03:audio_out_2 -> zynmixer_chan:input_02a"). The ports are ordered by their
JACK UUID (registration order with pipewire-jack and jackd) within each client."""

import re
from types import SimpleNamespace

import pytest

from zynautoconnect import zynthian_autoconnect as zac


class Port:
    def __init__(self, name, uuid, is_input):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.uuid = uuid
        self.is_input = is_input
        self.is_output = not is_input


class FakeJack:
    """A JACK client that lists the ports in the order given (as the server returns them)"""

    def __init__(self, ports):
        self.ports = ports
        self.connections = set()

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False,
                  is_output=False, is_physical=False):
        return [p for p in self.ports if re.search(name_pattern, p.name)
                and (not is_input or p.is_input) and (not is_output or p.is_output)
                and not is_physical]

    def get_all_connections(self, dst):
        return [SimpleNamespace(name=s) for s, d in self.connections if d == dst]

    def connect(self, src, dst):
        self.connections.add((src, dst))

    def disconnect(self, src, dst):
        self.connections.discard((src, dst))


def outs(client, *names_uuids):
    return [Port(f"{client}:{n}", u, False) for n, u in names_uuids]


def ins(client, *names_uuids):
    return [Port(f"{client}:{n}", u, True) for n, u in names_uuids]


# zynmixer's strip 2 registered again (a before b: uuids 42 < 43), listed b first as PipeWire does
MIXER_STRIP_2 = ins("zynmixer_chan", ("input_02b", 43), ("input_02a", 42))


@pytest.fixture
def connect(monkeypatch):
    """connect(ports, {dst: {src clients}}) -> the audio connections _audio_autoconnect makes"""

    def run(ports, routes):
        fake = FakeJack(ports)
        chain = SimpleNamespace(is_audio=lambda: True)
        monkeypatch.setattr(zac, "jclient", fake)
        monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
            chains={1: chain}, get_chain=lambda cid: chain,
            get_chain_audio_routing=lambda cid: {d: set(s) for d, s in routes.items()}))
        monkeypatch.setattr(zac, "state_manager", SimpleNamespace(audio_player=None, audio2midi_in=[]))
        monkeypatch.setattr(zac, "hw_audio_dst_ports", [])
        monkeypatch.setattr(zac, "sidechain_ports", [])
        monkeypatch.setattr(zac, "zyn_routed_audio", {})
        zac._audio_autoconnect()
        return fake.connections
    return run


def test_stereo_lv2_synth_into_a_re_registered_mixer_strip(connect):
    """The case seen in CI: a new jalv lists its ports in order, the mixer strip doesn't"""
    src = outs("Ultramaster_KR-106-03", ("audio_out_1", 50), ("audio_out_2", 51))
    assert connect(src + MIXER_STRIP_2, {"zynmixer_chan:input_02": ["Ultramaster_KR-106-03"]}) == {
        ("Ultramaster_KR-106-03:audio_out_1", "zynmixer_chan:input_02a"),
        ("Ultramaster_KR-106-03:audio_out_2", "zynmixer_chan:input_02b"),
    }


@pytest.mark.parametrize("left,right", [
    ("OutputL", "OutputR"), ("out_L", "out_R"), ("left", "right"), ("lv2_audio_out_1", "lv2_audio_out_2"),
])
@pytest.mark.parametrize("listed", ["src reversed", "dst reversed"])
def test_left_right_names(connect, left, right, listed):
    """The plugin registers left first (LV2 port order), whatever the names"""
    if listed == "src reversed":
        src = outs("Fx-01", (right, 61), (left, 60))
        dst = ins("zynmixer_chan", ("input_02a", 42), ("input_02b", 43))
    else:
        src = outs("Fx-01", (left, 60), (right, 61))
        dst = MIXER_STRIP_2
    assert connect(src + dst, {"zynmixer_chan:input_02": ["Fx-01"]}) == {
        (f"Fx-01:{left}", "zynmixer_chan:input_02a"),
        (f"Fx-01:{right}", "zynmixer_chan:input_02b"),
    }


def test_ports_listed_in_registration_order_stay_as_they_are(connect):
    """jackd lists the ports in registration order (UUID order): unchanged"""
    src = outs("Obxd-01", ("lv2_audio_out_1", 70), ("lv2_audio_out_2", 71))
    dst = ins("zynmixer_chan", ("input_01a", 10), ("input_01b", 11))
    assert connect(src + dst, {"zynmixer_chan:input_01": ["Obxd-01"]}) == {
        ("Obxd-01:lv2_audio_out_1", "zynmixer_chan:input_01a"),
        ("Obxd-01:lv2_audio_out_2", "zynmixer_chan:input_01b"),
    }


def test_four_outputs_route_the_first_two_registered(connect):
    src = outs("Drums-01", ("out_3", 82), ("out_1", 80), ("out_4", 83), ("out_2", 81))
    assert connect(src + MIXER_STRIP_2, {"zynmixer_chan:input_02": ["Drums-01"]}) == {
        ("Drums-01:out_1", "zynmixer_chan:input_02a"),
        ("Drums-01:out_2", "zynmixer_chan:input_02b"),
    }


def test_mono_output_feeds_both_inputs(connect):
    src = outs("Mono-01", ("out", 90))
    assert connect(src + MIXER_STRIP_2, {"zynmixer_chan:input_02": ["Mono-01"]}) == {
        ("Mono-01:out", "zynmixer_chan:input_02a"),
        ("Mono-01:out", "zynmixer_chan:input_02b"),
    }


def test_stereo_output_into_a_mono_input_mixes_both(connect):
    src = outs("Synth-01", ("out_r", 101), ("out_l", 100))
    dst = ins("Mono_Fx-01", ("in", 110))
    assert connect(src + dst, {"Mono_Fx-01": ["Synth-01"]}) == {
        ("Synth-01:out_l", "Mono_Fx-01:in"),
        ("Synth-01:out_r", "Mono_Fx-01:in"),
    }


def test_registration_order_keeps_the_client_order():
    """Several clients (e.g. the hardware outputs of two devices): grouped, in the order listed"""
    ports = (ins("card_b", ("playback_FR", 5), ("playback_FL", 4))
             + ins("card_a", ("playback_2", 2), ("playback_1", 1)))
    assert [p.name for p in zac.port_registration_order(ports)] == [
        "card_b:playback_FL", "card_b:playback_FR", "card_a:playback_1", "card_a:playback_2"]


def test_ports_without_uuid_keep_their_order():
    class NoUuid:
        def __init__(self, name):
            self.name = name

        @property
        def uuid(self):
            raise RuntimeError("no uuid")

    ports = [NoUuid("c:b"), NoUuid("c:a")]
    assert zac.port_registration_order(ports) == ports
