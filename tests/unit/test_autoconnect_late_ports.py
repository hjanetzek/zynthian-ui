"""A destination port registered while an autoconnect pass runs. The pass lists all input ports first
(required_routes: the sources per destination, every destination pre-filled), then looks up each
chain's destinations by name. With pipewire-jack another client's new ports reach autoconnect's JACK
client asynchronously, so a port registered just before the pass (a new chain's mixer strip, a MIDI
return stage opened by update_chain_returns) can be missing from the first listing and found by the
lookups. The routes to it raised KeyError and aborted the pass (CI test-scenarios, performance builds):

    required_routes[dst_ports[0].name].add(src_ports[0].name)  KeyError: 'ZynMidiReturn1:ch1_in'
    required_routes[dst.name].add(src.name)                    KeyError: 'zynmixer_chan:input_00b'

The routes to such a port are connected in the same pass, like those to any other new port."""

import re
from types import SimpleNamespace

import itertools

import pytest

from zynautoconnect import zynthian_autoconnect as zac


_uuids = itertools.count(1)


class Port:
    def __init__(self, name, is_input, is_midi=False):
        self.name = name
        self.shortname = name.split(":", 1)[1]
        self.aliases = []
        self.uuid = next(_uuids)  # registration order
        self.is_input = is_input
        self.is_output = not is_input
        self.is_midi = is_midi
        self.is_audio = not is_midi


class LateJack:
    """The ports in `late` are left out of a listing of all ports (no name pattern): registered, not yet
    known to this client when the pass started; a lookup by name finds them"""

    def __init__(self, ports, late):
        self.ports = ports
        self.late = set(late)
        self.connections = set()

    def get_ports(self, name_pattern="", is_audio=False, is_midi=False, is_input=False,
                  is_output=False, is_physical=False, **kwargs):
        if is_physical:
            return []
        return [p for p in self.ports if (name_pattern or p.name not in self.late)
                and (not name_pattern or re.search(name_pattern, p.name))
                and (not is_input or p.is_input) and (not is_output or p.is_output)
                and (not is_midi or p.is_midi) and (not is_audio or p.is_audio)]

    def get_port_by_name(self, name):
        raise Exception("no port")

    def get_all_connections(self, dst):
        return [SimpleNamespace(name=s) for s, d in self.connections if d == dst]

    def connect(self, src, dst):
        self.connections.add((src, dst))

    def disconnect(self, src, dst):
        self.connections.discard((src, dst))


def test_audio_routes_to_a_late_mixer_strip(monkeypatch):
    synth = [Port("Synth-01:out_l", False), Port("Synth-01:out_r", False)]
    strip = [Port("zynmixer_chan:input_00a", True), Port("zynmixer_chan:input_00b", True)]
    fake = LateJack(synth + strip, late={"zynmixer_chan:input_00b"})
    chain = SimpleNamespace(is_audio=lambda: True)
    monkeypatch.setattr(zac, "jclient", fake)
    monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
        chains={1: chain}, get_chain=lambda cid: chain, processors={},
        get_chain_audio_routing=lambda cid: {"zynmixer_chan:input_00": {"Synth-01"}}))
    monkeypatch.setattr(zac, "state_manager", SimpleNamespace(audio_player=None, audio2midi_in=[]))
    monkeypatch.setattr(zac, "hw_audio_dst_ports", [])
    monkeypatch.setattr(zac, "sidechain_ports", [])
    monkeypatch.setattr(zac, "zyn_routed_audio", {})
    zac._audio_autoconnect()
    assert fake.connections == {("Synth-01:out_l", "zynmixer_chan:input_00a"),
                                ("Synth-01:out_r", "zynmixer_chan:input_00b")}


class MidiChain(SimpleNamespace):
    def is_midi(self):
        return True


@pytest.fixture
def midi(monkeypatch):
    """run(ports, late, chains, routing) -> the MIDI connections _midi_autoconnect makes (the
    router's, zynseq's and the renderer's own routes left out)"""

    def run(ports, late, chains, routing):
        router = [Port(f"ZynMidiRouter:{n}", True, True) for n in ("step_in", "seq_in", "ctrl_in")]
        fake = LateJack(router + ports, late)
        monkeypatch.setattr(zac, "jclient", fake)
        monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
            chains=chains, get_chain=chains.get, processors={},
            get_chain_midi_routing=lambda cid: {d: set(s) for d, s in routing.get(cid, {}).items()}))
        monkeypatch.setattr(zac, "state_manager", SimpleNamespace(
            ctrldev_manager=SimpleNamespace(get_hid_claimed_midi_dev_ids=lambda: set()),
            update_audio2midi_outputs=lambda: None))
        for name in ("update_chain_returns", "add_processor_port_routes", "add_renderer_expander_routes",
                     "add_internal_midi_devices", "add_renderer_midi_routes", "route_zynseq_record_inputs",
                     "update_record_offset_loops"):
            monkeypatch.setattr(zac, name, lambda *args: None)
        monkeypatch.setattr(zac, "max_num_devs", 2)
        monkeypatch.setattr(zac, "devices_in", [None] * 2)
        monkeypatch.setattr(zac, "devices_out", [None] * 2)
        monkeypatch.setattr(zac, "hw_midi_src_ports", [])
        monkeypatch.setattr(zac, "hw_midi_dst_ports", [])
        monkeypatch.setattr(zac, "zyn_routed_midi", {})
        monkeypatch.setattr(zac, "ext_clock_zmip", -1)
        monkeypatch.setattr(zac, "ctrl_fb_procs", [])
        monkeypatch.setattr(zac, "midi_clock_output_ports", [])
        zac._midi_autoconnect()
        return {c for c in fake.connections if not c[1].startswith("ZynMidiRouter:")}
    return run


def test_midi_chain_route_to_a_late_return_stage(midi):
    """A chain's internal MIDI route (get_chain_midi_routing) to a return stage's input"""
    ports = [Port("Arp:out", False, True), Port("ZynMidiReturn1:ch1_in", True, True)]
    chain = MidiChain(chain_id=1, zmop_index=1, midi_thru=False, midi_in=[])
    conns = midi(ports, {"ZynMidiReturn1:ch1_in"}, {1: chain}, {1: {"ZynMidiReturn1:ch1_in": {"Arp:out"}}})
    assert conns == {("Arp:out", "ZynMidiReturn1:ch1_in")}


def test_midi_chain_output_to_a_late_return_stage(midi, monkeypatch):
    """A chain's MIDI output to a chain fed through its return stage (chain_return_port)"""
    arp = SimpleNamespace(get_jackname=lambda local=False: "Arp")
    src = MidiChain(chain_id=1, zmop_index=1, midi_thru=True, midi_out=[2], midi_slots=[[arp]],
                    audio_slots=[], midi_in=[])
    dst = MidiChain(chain_id=2, zmop_index=2, midi_thru=False, midi_in=[])
    monkeypatch.setattr(zac, "chain_return_stage", {2: 1})
    ports = [Port("Arp:out", False, True), Port("ZynMidiReturn1:ch1_in", True, True)]
    conns = midi(ports, {"ZynMidiReturn1:ch1_in"}, {1: src, 2: dst}, {})
    assert conns == {("Arp:out", "ZynMidiReturn1:ch1_in")}
