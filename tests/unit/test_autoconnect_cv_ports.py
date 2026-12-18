"""LV2 CV ports are JACK audio ports (jalv: metadata signal-type=CV), but they carry control signals:
zynautoconnect's chain audio routing must never connect them (docs/zynmod.md "Autoconnect"). Before,
a plugin's CV inputs got the chain's audio (an LFO-rate input fed with a synth's output) and its CV
outputs went to the mixer strip like audio outputs.

CV ports are known from the processors' LV2 descriptions (jalv engines' get_cv_port_names) or from
the JACK metadata, whichever says so first."""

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


class CvEngine:
    def __init__(self, names):
        self.names = names

    def get_cv_port_names(self):
        return list(self.names)


# A synth with stereo audio outputs and a CV input and output (jalv: CV ports among the audio ones,
# in LV2 port order), an effect with a CV input between its audio inputs, the mixer strip
SYNTH = outs("Synth-01", ("cv_env", 50), ("out_l", 51), ("out_r", 52)) + ins("Synth-01", ("cv_mod", 53))
FX = ins("Fx-01", ("in_l", 60), ("cv_rate", 61), ("in_r", 62)) + outs("Fx-01", ("out_l", 63), ("out_r", 64))
STRIP = ins("zynmixer_chan", ("input_01a", 10), ("input_01b", 11))
CV_PORTS = {"Synth-01:cv_env", "Synth-01:cv_mod", "Fx-01:cv_rate"}
ROUTES = {"Fx-01": ["Synth-01"], "zynmixer_chan:input_01": ["Fx-01"]}


@pytest.fixture
def connect(monkeypatch):
    """connect(ports, routes, lv2=set of CV port names from the processors, meta=set of port names with
    signal-type=CV metadata, connected=existing connections) -> the connections after _audio_autoconnect"""

    def run(ports, routes, lv2=(), meta=(), connected=(), routed=None):
        fake = FakeJack(ports)
        fake.connections.update(connected)
        chain = SimpleNamespace(is_audio=lambda: True)
        procs = {1: SimpleNamespace(engine=CvEngine(lv2), get_jackname=lambda engine=False: "x"),
                 2: SimpleNamespace(engine=None)}
        uuids = {p.uuid for p in ports if p.name in meta}
        monkeypatch.setattr(zac, "jclient", fake)
        monkeypatch.setattr(zac.jack, "get_property", lambda subject, key: (
            (b"CV", "text/plain") if key == zac.JACK_SIGNAL_TYPE and subject in uuids else None))
        monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(
            chains={1: chain}, get_chain=lambda cid: chain, processors=procs,
            get_chain_audio_routing=lambda cid: {d: set(s) for d, s in routes.items()}))
        monkeypatch.setattr(zac, "state_manager", SimpleNamespace(audio_player=None, audio2midi_in=[]))
        monkeypatch.setattr(zac, "hw_audio_dst_ports", [])
        monkeypatch.setattr(zac, "sidechain_ports", [])
        monkeypatch.setattr(zac, "zyn_routed_audio", routed if routed is not None else {})
        zac._audio_autoconnect()
        return fake.connections
    return run


EXPECTED = {
    ("Synth-01:out_l", "Fx-01:in_l"), ("Synth-01:out_r", "Fx-01:in_r"),
    ("Fx-01:out_l", "zynmixer_chan:input_01a"), ("Fx-01:out_r", "zynmixer_chan:input_01b"),
}


def test_without_knowing_the_cv_ports_they_are_routed_as_audio(connect):
    """The bug: the CV output is paired with the effect's first input, the CV input gets audio"""
    conns = connect(SYNTH + FX + STRIP, ROUTES)
    assert ("Synth-01:cv_env", "Fx-01:in_l") in conns
    assert ("Synth-01:out_l", "Fx-01:cv_rate") in conns


@pytest.mark.parametrize("known", ["lv2", "meta", "both"])
def test_cv_ports_get_no_audio_routes(connect, known):
    lv2 = CV_PORTS if known in ("lv2", "both") else ()
    meta = CV_PORTS if known in ("meta", "both") else ()
    assert connect(SYNTH + FX + STRIP, ROUTES, lv2=lv2, meta=meta) == EXPECTED


def test_either_source_is_enough(connect):
    """PipeWire passes metadata on asynchronously: a port described by its processor only, another
    only by metadata (a CV port of a client that isn't a jalv processor)"""
    assert connect(SYNTH + FX + STRIP, ROUTES, lv2={"Synth-01:cv_env", "Synth-01:cv_mod"},
                   meta={"Fx-01:cv_rate"}) == EXPECTED


def test_other_metadata_values_are_audio(connect, monkeypatch):
    ports = outs("Synth-01", ("out_l", 51), ("out_r", 52))
    monkeypatch.setattr(zac.jack, "get_property", lambda subject, key: (b"AUDIO", "text/plain"))
    assert zac.without_cv_ports(ports) == ports


def test_metadata_errors_mean_audio(monkeypatch):
    def fail(subject, key):
        raise RuntimeError("no metadata")
    monkeypatch.setattr(zac.jack, "get_property", fail)
    ports = outs("Synth-01", ("out_l", 51))
    assert zac.without_cv_ports(ports) == ports


def test_routes_made_to_cv_ports_before_are_removed(connect):
    """A CV input that zynthian fed with audio (before the fix, in the same session) loses that route;
    connections zynthian didn't make (a later renderer's, the user's) stay"""
    stale = ("Synth-01:out_l", "Fx-01:cv_rate")
    foreign = ("zynmod:cv_out_1", "Fx-01:cv_rate")
    conns = connect(SYNTH + FX + STRIP, ROUTES, lv2=CV_PORTS, connected={stale, foreign},
                    routed={"Fx-01:cv_rate": {stale[0]}})
    assert stale not in conns and foreign in conns


def test_a_cv_only_source_gets_no_route(connect):
    """A modulation plugin with CV outputs only (anton.lv2's lanes): nothing goes to the mixer"""
    ports = outs("Lanes-01", ("lane_1", 70), ("lane_2", 71)) + STRIP
    assert connect(ports, {"zynmixer_chan:input_01": ["Lanes-01"]}, meta={"Lanes-01:lane_1", "Lanes-01:lane_2"}) \
        == set()


def test_processors_without_cv_port_names(monkeypatch):
    """Engines without get_cv_port_names, a failing one, no chain manager"""
    def fail():
        raise RuntimeError("gone")
    procs = {1: SimpleNamespace(engine=SimpleNamespace(get_cv_port_names=fail), get_jackname=lambda engine=False: "x"),
             2: SimpleNamespace(engine=SimpleNamespace()), 3: SimpleNamespace(engine=CvEngine(["A-01:cv"]))}
    monkeypatch.setattr(zac, "chain_manager", SimpleNamespace(processors=procs))
    assert zac.get_cv_port_names() == {"A-01:cv"}
    monkeypatch.setattr(zac, "chain_manager", None)
    assert zac.get_cv_port_names() == set()


class Renderer:
    """The modulation manager's side autoconnect asks for the renderer's routes"""

    def __init__(self, routes):
        self.routes = routes

    def get_renderer_routes(self):
        return self.routes


def test_the_renderers_cv_routes_are_made(connect, monkeypatch):
    """The modulation renderer's routes (docs/zynmod.md, phase 1): a CV output => zynmod:cv_in_N,
    zynmod:cv_out_N => a CV input; the chain audio routes stay as they are. Made by autoconnect so
    they come back after an engine restarts; gone with the binding"""
    zynmod = ins("zynmod", ("cv_in_0", 80)) + outs("zynmod", ("cv_out_0", 81))
    routes = (("Synth-01:cv_env", "zynmod:cv_in_0"), ("zynmod:cv_out_0", "Fx-01:cv_rate"))
    orig = zac._audio_autoconnect

    def with_renderer(routes_now):
        def run():
            zac.state_manager.modulation = Renderer(routes_now)
            orig()
        return run
    monkeypatch.setattr(zac, "_audio_autoconnect", with_renderer(routes))
    routed = {}
    conns = connect(SYNTH + FX + STRIP + zynmod, ROUTES, lv2=CV_PORTS, routed=routed)
    assert conns == EXPECTED | set(routes)
    # the binding removed: autoconnect takes its routes away
    monkeypatch.setattr(zac, "_audio_autoconnect", with_renderer(()))
    conns = connect(SYNTH + FX + STRIP + zynmod, ROUTES, lv2=CV_PORTS, connected=conns, routed=routed)
    assert conns == EXPECTED


def test_order_ports_get_no_audio_routes_but_the_renderers_order_route(connect, monkeypatch):
    """A jalv's order port (automation_in, --automation-order, docs/zynmod.md "Phase 2") is an audio
    input carrying nothing: never chain audio (by its name, before PipeWire passes the metadata on),
    but the renderer's zynmod:order_out => it, and that goes with the binding"""
    # a mono effect: paired by position, its order port would get the synth's right channel
    fx = ins("Fx-01", ("in", 60), ("automation_in", 65)) + outs("Fx-01", ("out_l", 63), ("out_r", 64))
    zynmod = outs("zynmod", ("order_out", 82))
    routes = (("zynmod:order_out", "Fx-01:automation_in"),)
    expected = {("Synth-01:out_l", "Fx-01:in"), ("Synth-01:out_r", "Fx-01:in"),
                ("Fx-01:out_l", "zynmixer_chan:input_01a"), ("Fx-01:out_r", "zynmixer_chan:input_01b")}
    orig = zac._audio_autoconnect

    def with_renderer(routes_now):
        def run():
            zac.state_manager.modulation = Renderer(routes_now)
            orig()
        return run
    monkeypatch.setattr(zac, "_audio_autoconnect", with_renderer(()))
    routed = {}
    conns = connect(SYNTH + fx + STRIP + zynmod, ROUTES, lv2=CV_PORTS, routed=routed)
    assert conns == expected
    monkeypatch.setattr(zac, "_audio_autoconnect", with_renderer(routes))
    conns = connect(SYNTH + fx + STRIP + zynmod, ROUTES, lv2=CV_PORTS, connected=conns, routed=routed)
    assert conns == expected | set(routes)
    monkeypatch.setattr(zac, "_audio_autoconnect", with_renderer(()))
    conns = connect(SYNTH + fx + STRIP + zynmod, ROUTES, lv2=CV_PORTS, connected=conns, routed=routed)
    assert conns == expected


def test_order_metadata_means_no_audio(monkeypatch):
    ports = ins("Other-01", ("sync", 90), ("in_l", 91))
    monkeypatch.setattr(zac.jack, "get_property", lambda subject, key: (b"order", "text/plain") if subject == 90 else None)
    assert [p.name for p in zac.without_cv_ports(ports)] == ["Other-01:in_l"]
