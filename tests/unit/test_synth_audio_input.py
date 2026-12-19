"""A synth whose plugin has audio inputs gets the chain's audio input (docs/architecture.md "Synths
with audio inputs"):

- the rule: a "MIDI Synth" / "Audio Generator" processor whose engine has audio inputs (jalv: the
  plugin's lv2:AudioPort inputs; CV ports never count); other engines, "Special" processors and
  processors without an engine don't;
- the routes: the chain's audio_in to the synth as get_input_pairs pairs them (stereo pairs, mono
  odd ones), none by default; without audio inputs on the synth: no route;
- autoconnect: stereo / mono pairing into the synth's inputs, its CV inputs and its order port
  (automation_in) never get audio."""

from types import SimpleNamespace

import pytest

import zynautoconnect
from tests.unit.test_autoconnect_cv_ports import FakeJack, ins, outs
from zynautoconnect import zynthian_autoconnect as zac
from zyngine import zynthian_lv2
from zyngine.zynthian_chain import zynthian_chain
from zyngine.zynthian_engine import zynthian_engine
from zyngine.zynthian_engine_jalv import zynthian_engine_jalv


# --- the LV2 description -------------------------------------------------------------------------

INPUT, OUTPUT = "lv2:InputPort", "lv2:OutputPort"
AUDIO, CV, CONTROL, ATOM = "lv2:AudioPort", "lv2:CVPort", "lv2:ControlPort", "atom:AtomPort"


class FakePort:
    def __init__(self, symbol, *classes):
        self.symbol = symbol
        self.classes = set(classes)

    def is_a(self, uri):
        return str(uri) in self.classes

    def get_symbol(self):
        return self.symbol


class FakePlugin:
    def __init__(self, ports):
        self.ports = ports

    def get_num_ports(self):
        return len(self.ports)

    def get_port_by_index(self, i):
        return self.ports[i]


@pytest.fixture
def lv2_world(monkeypatch):
    """zynthian_lv2's world with the plugins given: {uri: [FakePort, ...]}"""
    plugins = {}
    world = SimpleNamespace(get_all_plugins=lambda: plugins, new_uri=lambda uri: uri)
    monkeypatch.setattr(zynthian_lv2, "get_world", lambda: world)
    monkeypatch.setattr(zynthian_lv2.lilv, "LILV_URI_INPUT_PORT", INPUT, raising=False)
    monkeypatch.setattr(zynthian_lv2.lilv, "LILV_URI_AUDIO_PORT", AUDIO, raising=False)
    monkeypatch.setattr(zynthian_lv2, "plugin_audio_inputs_cache", {})
    return plugins


def test_audio_inputs_of_a_plugin_are_its_audio_input_ports_not_cv(lv2_world):
    # a modal resonator instrument: MIDI in, exciter In L/R, a CV input, stereo out, a control
    lv2_world["urn:modal"] = FakePlugin([
        FakePort("midi_in", INPUT, ATOM), FakePort("in_l", INPUT, AUDIO), FakePort("in_r", INPUT, AUDIO),
        FakePort("cv_pitch", INPUT, CV), FakePort("out_l", OUTPUT, AUDIO), FakePort("out_r", OUTPUT, AUDIO),
        FakePort("decay", INPUT, CONTROL)])
    lv2_world["urn:synth"] = FakePlugin([FakePort("midi_in", INPUT, ATOM), FakePort("cv_mod", INPUT, CV),
                                         FakePort("out", OUTPUT, AUDIO)])
    assert zynthian_lv2.get_plugin_audio_inputs("urn:modal") == ["in_l", "in_r"]
    assert zynthian_lv2.get_plugin_audio_inputs("urn:synth") == []


def test_audio_inputs_are_cached_and_unknown_plugins_arent(lv2_world):
    lv2_world["urn:modal"] = FakePlugin([FakePort("in", INPUT, AUDIO)])
    assert zynthian_lv2.get_plugin_audio_inputs("urn:modal") == ["in"]
    lv2_world["urn:modal"].ports = []
    assert zynthian_lv2.get_plugin_audio_inputs("urn:modal") == ["in"]       # cached
    zynthian_lv2.get_plugin_audio_inputs("urn:modal").append("x")             # callers get a copy
    assert zynthian_lv2.get_plugin_audio_inputs("urn:modal") == ["in"]
    assert zynthian_lv2.get_plugin_audio_inputs("urn:none") == []
    assert "urn:none" not in zynthian_lv2.plugin_audio_inputs_cache


def test_engines_have_no_audio_inputs_unless_they_say_so():
    assert zynthian_engine.has_audio_inputs(SimpleNamespace()) is False
    jalv = zynthian_engine_jalv.__new__(zynthian_engine_jalv)
    assert jalv.has_audio_inputs() is False                   # nothing known before the start
    jalv.lv2_audio_in_symbols = ["in_l", "in_r"]
    assert jalv.has_audio_inputs() is True


# --- the chain -----------------------------------------------------------------------------------

class Engine:
    def __init__(self, audio_inputs):
        self.audio_inputs = audio_inputs

    def has_audio_inputs(self):
        if isinstance(self.audio_inputs, Exception):
            raise self.audio_inputs
        return self.audio_inputs


def proc(jackname, audio_inputs=True, type="MIDI Synth", engine=True):
    return SimpleNamespace(type=type, engine=Engine(audio_inputs) if engine else None,
                           get_jackname=lambda: jackname)


@pytest.fixture
def capture(monkeypatch):
    """Four capture ports; the autoconnect lock and requests stubbed"""
    ports = [SimpleNamespace(name=f"system:capture_{i}") for i in range(1, 5)]
    monkeypatch.setattr(zynautoconnect, "get_audio_capture_ports", lambda: ports)
    monkeypatch.setattr(zynautoconnect, "acquire_lock", lambda: True)
    monkeypatch.setattr(zynautoconnect, "release_lock", lambda: None)
    monkeypatch.setattr(zynautoconnect, "request_audio_connect", lambda fast=False: None)
    return ports


def synth_chain(synth, audio_in=(), audio_thru=False):
    chain = zynthian_chain.__new__(zynthian_chain)
    chain.chain_id = 1
    chain.midi_slots = []
    chain.synth_slots = [[synth]] if synth else []
    chain.audio_slots = [[SimpleNamespace(get_jackname=lambda: "zynmixer_chan", mixer_chan=0, eng_code="MI")]]
    chain.audio_thru = audio_thru
    chain.zynmixer_proc = chain.audio_slots[0][0]
    chain.zmop_index = 0
    chain.audio_in = list(audio_in)
    chain.audio_out = [0]
    return chain


@pytest.mark.parametrize("synth, takes", [
    (proc("Modal-01"), True),
    (proc("Gen-01", type="Audio Generator"), True),
    (proc("Dexed-01", audio_inputs=False), False),
    (proc("Special-01", type="Special"), False),               # audio thru chains: their own path
    (proc("Modal-01", engine=False), False),                   # not started (yet)
    (proc("Modal-01", audio_inputs=RuntimeError("gone")), False),
    (None, False),
])
def test_the_rule(synth, takes):
    chain = synth_chain(synth)
    assert chain.synth_takes_audio() is takes
    assert chain.get_audio_input_synths() == ([synth] if takes else [])


@pytest.mark.parametrize("audio_in, sources", [
    ([], []),                                                  # the default: no input
    ([1, 2], ["^system:capture_1$|^system:capture_2$"]),       # a stereo pair: L/R
    ([3], ["^system:capture_3$"]),                             # mono
    ([1, 2, 4], ["^system:capture_1$|^system:capture_2$", "^system:capture_4$"]),
    ([7], []),                                                 # an input that isn't there
])
def test_the_chain_input_goes_to_the_synth(capture, audio_in, sources):
    chain = synth_chain(proc("Modal-01"), audio_in)
    chain.rebuild_audio_graph()
    assert chain.audio_routes["Modal-01"] == sources
    # the synth's output still goes to the mixer strip, as before
    assert chain.audio_routes["zynmixer_chan:input_00"] == ["Modal-01"]


def test_a_synth_without_audio_inputs_gets_no_route(capture):
    chain = synth_chain(proc("Dexed-01", audio_inputs=False), [1, 2])
    chain.rebuild_audio_graph()
    assert "Dexed-01" not in chain.audio_routes


def test_a_special_processor_keeps_its_own_route(capture):
    special = proc("Special-01", type="Special")
    chain = synth_chain(special, [1, 2], audio_thru=True)
    chain.rebuild_audio_graph()
    assert chain.audio_routes["Special-01"] == ["^system:capture_1$|^system:capture_2$"]


def test_a_new_synth_chain_has_no_audio_input(capture, monkeypatch):
    monkeypatch.setattr(zynautoconnect, "request_midi_connect", lambda fast=False: None)
    chain = zynthian_chain(3, midi_chan=2, midi_thru=False, audio_thru=False)
    assert chain.audio_in == []
    audio_chain = zynthian_chain(4, audio_thru=True)          # (audio chains: the first two inputs)
    assert audio_chain.audio_in == [1, 2]


# --- autoconnect ---------------------------------------------------------------------------------

CAPTURE = outs("system", ("capture_1", 1), ("capture_2", 2), ("capture_3", 3))
STRIP = ins("zynmixer_chan", ("input_01a", 10), ("input_01b", 11))


def stereo_synth():
    """Exciter inputs In L/R with a CV input between them and jalv's order port, stereo out"""
    return (ins("Modal-01", ("in_l", 20), ("cv_pitch", 21), ("in_r", 22), ("automation_in", 23))
            + outs("Modal-01", ("out_l", 24), ("out_r", 25)))


def mono_synth():
    return ins("Mono-01", ("in", 30), ("cv_pitch", 31)) + outs("Mono-01", ("out", 32))


@pytest.fixture
def connect(monkeypatch):
    """connect(ports, synth jackname, chain audio_in, cv=CV port names) -> the connections made"""

    def run(ports, synth, audio_in, cv=()):
        fake = FakeJack(ports)
        capture_ports = [p for p in ports if p.name.startswith("system:capture")]
        monkeypatch.setattr(zynautoconnect, "get_audio_capture_ports", lambda: capture_ports)
        monkeypatch.setattr(zynautoconnect, "acquire_lock", lambda: True)
        monkeypatch.setattr(zynautoconnect, "release_lock", lambda: None)
        monkeypatch.setattr(zynautoconnect, "request_audio_connect", lambda fast=False: None)
        chain = synth_chain(proc(synth), audio_in)
        chain.is_audio = lambda: True
        chain.rebuild_audio_graph()
        routes = {dst: src for dst, src in chain.audio_routes.items() if dst == synth}
        engine = SimpleNamespace(get_cv_port_names=lambda: list(cv))
        monkeypatch.setattr(zac, "jclient", fake)
        monkeypatch.setattr(zac.jack, "get_property", lambda subject, key: None)
        monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
            chains={1: chain}, get_chain=lambda cid: chain, processors={1: SimpleNamespace(engine=engine)},
            get_chain_audio_routing=lambda cid: {d: set(s) for d, s in routes.items()}))
        monkeypatch.setattr(zac, "state_manager", SimpleNamespace(audio_player=None, audio2midi_in=[]))
        monkeypatch.setattr(zac, "hw_audio_dst_ports", [])
        monkeypatch.setattr(zac, "sidechain_ports", [])
        monkeypatch.setattr(zac, "zyn_routed_audio", {})
        zac._audio_autoconnect()
        return fake.connections
    return run


def test_stereo_input_into_a_stereo_synth(connect):
    conns = connect(CAPTURE + stereo_synth() + STRIP, "Modal-01", [1, 2], cv={"Modal-01:cv_pitch"})
    assert conns == {("system:capture_1", "Modal-01:in_l"), ("system:capture_2", "Modal-01:in_r")}


def test_a_mono_input_feeds_both_inputs_of_a_stereo_synth(connect):
    conns = connect(CAPTURE + stereo_synth() + STRIP, "Modal-01", [3], cv={"Modal-01:cv_pitch"})
    assert conns == {("system:capture_3", "Modal-01:in_l"), ("system:capture_3", "Modal-01:in_r")}


def test_a_stereo_input_is_summed_into_a_mono_synth(connect):
    conns = connect(CAPTURE + mono_synth() + STRIP, "Mono-01", [1, 2], cv={"Mono-01:cv_pitch"})
    assert conns == {("system:capture_1", "Mono-01:in"), ("system:capture_2", "Mono-01:in")}


def test_cv_and_order_ports_never_get_audio(connect):
    """The order port by its name, the CV input even before its metadata arrived (LV2 description)"""
    conns = connect(CAPTURE + stereo_synth() + STRIP, "Modal-01", [1, 2, 3], cv={"Modal-01:cv_pitch"})
    assert not [c for c in conns if c[1] in ("Modal-01:cv_pitch", "Modal-01:automation_in")]
    assert ("system:capture_3", "Modal-01:in_l") in conns and ("system:capture_3", "Modal-01:in_r") in conns


def test_no_input_no_connections(connect):
    assert connect(CAPTURE + stereo_synth() + STRIP, "Modal-01", []) == set()

