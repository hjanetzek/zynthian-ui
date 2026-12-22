"""LV2 plugins with internal state (docs/snapshot-plugin-state.md):

- ports marked pprops:notAutomatic (e.g. a sequencer's edit ports) aren't saved or restored with
  snapshots and ZS3s;
- the plugin's own LV2 state (state:interface) is saved with a snapshot, embedded in its JSON, and
  restored after the preset (jalv's "save state" / "load state").

jalv is faked: its commands are answered by a function. The port and state:interface checks need
the real lilv binding (skipped where tests/bootstrap.py had to stub it).
"""

import base64
import os
import sys
import types

import pytest

pytestmark = pytest.mark.integration

PLUGIN_URI = "urn:zyntest:stateful"

MANIFEST = """\
@prefix lv2:  <http://lv2plug.in/ns/lv2core#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
<{uri}> a lv2:Plugin ; lv2:binary <plugin.so> ; rdfs:seeAlso <plugin.ttl> .
"""

PLUGIN_TTL = """\
@prefix lv2:    <http://lv2plug.in/ns/lv2core#> .
@prefix doap:   <http://usefulinc.com/ns/doap#> .
@prefix pprops: <http://lv2plug.in/ns/ext/port-props#> .
@prefix state:  <http://lv2plug.in/ns/ext/state#> .
<{uri}> a lv2:Plugin, lv2:InstrumentPlugin ; doap:name "Stateful" ;
  {extension}
  lv2:port [ a lv2:InputPort, lv2:ControlPort ; lv2:index 0 ; lv2:symbol "level" ; lv2:name "Level" ;
             lv2:default 0.5 ; lv2:minimum 0.0 ; lv2:maximum 1.0 ] ,
           [ a lv2:InputPort, lv2:ControlPort ; lv2:index 1 ; lv2:symbol "edit_step" ; lv2:name "Step" ;
             lv2:portProperty lv2:integer, pprops:notAutomatic ;
             lv2:default 0 ; lv2:minimum 0 ; lv2:maximum 15 ] .
"""


@pytest.fixture
def jalv_mod():
    # (zyngine's star imports shadow the module attribute with the class of the same name)
    import zyngine.zynthian_engine_jalv  # noqa: F401
    return sys.modules["zyngine.zynthian_engine_jalv"]


@pytest.fixture
def lv2(tmp_path, monkeypatch):
    from tests.bootstrap import STUBBED_MODULES
    if "lilv" in STUBBED_MODULES:
        pytest.skip("needs the lilv binding (stubbed here)")
    from zyngine import zynthian_lv2 as z
    system = tmp_path / "system"
    for name, extension in (("stateful", "lv2:extensionData state:interface ;"), ("plain", "")):
        bundle = system / f"{name}.lv2"
        bundle.mkdir(parents=True)
        uri = PLUGIN_URI if name == "stateful" else PLUGIN_URI + "-plain"
        (bundle / "manifest.ttl").write_text(MANIFEST.format(uri=uri))
        (bundle / "plugin.ttl").write_text(PLUGIN_TTL.format(uri=uri, extension=extension))
    monkeypatch.setenv("LV2_PATH", str(system))
    monkeypatch.setattr(z, "LV2_STAMP_FILE", str(tmp_path / "lv2.stamp"))
    z.init_lilv()
    yield z
    monkeypatch.undo()
    z.init_lilv()


def make_engine(cls, url=PLUGIN_URI):
    engine = cls.__new__(cls)
    engine.plugin_url = url
    engine.plugin_name = "Stateful"
    engine.type = "MIDI Synth"
    return engine


# --- pprops:notAutomatic ---------------------------------------------------------------------------

def test_not_automatic_ports_are_flagged(lv2, jalv_mod):
    ports = {p["symbol"]: p for p in lv2.get_plugin_ports(PLUGIN_URI)}
    assert ports["edit_step"]["not_automatic"] and not ports["level"]["not_automatic"]
    zctrls = make_engine(jalv_mod.zynthian_engine_jalv).get_lv2_controllers_dict()
    assert zctrls["edit_step"].not_automatic is True
    assert zctrls["level"].not_automatic is False


def test_plugin_state_support_is_detected(lv2):
    assert lv2.plugin_has_state(PLUGIN_URI) is True
    assert lv2.plugin_has_state(PLUGIN_URI + "-plain") is False
    assert lv2.plugin_has_state("urn:zyntest:missing") is False


def make_zctrl(symbol, not_automatic=False, value=0):
    from zyngine.zynthian_controller import zynthian_controller
    zctrl = zynthian_controller(None, symbol, {"value": value, "value_min": 0, "value_max": 15,
                                               "is_integer": True, "not_automatic": not_automatic})
    return zctrl


def test_not_automatic_values_are_not_saved():
    zctrl = make_zctrl("edit_step", True, 3)
    zctrl.midi_cc_mode = 0
    state = zctrl.get_state()
    assert "value" not in state
    # MIDI learn options are kept: the port may still be learned
    assert state["midi_cc_mode"] == 0
    assert make_zctrl("level", False, 3).get_state()["value"] == 3


class FakeEngine:
    def __init__(self, restores=True):
        self.restores = restores
        self.plugin_states = []

    def set_plugin_state(self, processor, lv2_state):
        self.plugin_states.append(lv2_state)
        return self.restores


def make_processor(engine, zctrls):
    from zyngine.zynthian_processor import zynthian_processor
    proc = zynthian_processor.__new__(zynthian_processor)
    proc.engine = engine
    proc.controllers_dict = {z.symbol: z for z in zctrls}
    proc.bank_subdir_info = proc.preset_subdir_info = None
    proc.name = "Stateful"
    proc.midi_chan = 0
    for zctrl in zctrls:
        zctrl.send_value_cb = None
    return proc


def test_not_automatic_values_are_not_restored():
    """Also from snapshots saved before the port was marked"""
    step, level = make_zctrl("edit_step", True, 0), make_zctrl("level", False, 0)
    proc = make_processor(FakeEngine(), [step, level])
    proc.set_state({"controllers": {"edit_step": {"value": 7}, "level": {"value": 9}}})
    assert step.value == 0
    assert level.value == 9


def test_plugin_state_is_restored_before_the_controllers():
    order = []
    engine = FakeEngine()
    engine.set_plugin_state = lambda proc, s: order.append(("state", s)) or True
    level = make_zctrl("level", False, 0)
    level.set_value = lambda v, send=True: order.append(("level", v))
    proc = make_processor(engine, [level])
    proc.set_state({"lv2_state": {"plugin": PLUGIN_URI, "files": {}}, "controllers": {"level": {"value": 4}}})
    assert order == [("state", {"plugin": PLUGIN_URI, "files": {}}), ("level", 4)]


def test_processor_without_plugin_state_ignores_the_key():
    level = make_zctrl("level", False, 0)
    proc = make_processor(types.SimpleNamespace(), [level])
    proc.set_state({"lv2_state": {"plugin": PLUGIN_URI, "files": {}}, "controllers": {"level": {"value": 4}}})
    assert level.value == 4


# --- jalv's "save state" / "load state" ------------------------------------------------------------

STATE_TTL = "<> a <http://lv2plug.in/ns/ext/presets#Preset> .\n"


@pytest.fixture
def jalv(jalv_mod, monkeypatch):
    """An engine whose jalv answers the state commands as the fork does (#STA> lines)"""
    cls = jalv_mod.zynthian_engine_jalv
    monkeypatch.setattr(cls, "STATE_CMD_TIMEOUT", 2)
    engine = make_engine(cls)
    engine.has_lv2_state = True
    engine.state_cmd_done = jalv_mod.Event()
    engine.state_cmd_done.set()
    engine.state_cmd_result = None
    engine.state_cmd_pending = None
    engine.command = ["jalv"]
    engine.jackname = "jalv_test"
    engine.proc = object()
    engine.loaded = []
    engine.supports_state = True

    def proc_cmd(cmd):
        if not engine.supports_state:
            engine.proc_poll_parse_line("error: invalid command (try `help')")
        elif cmd.startswith("save state "):
            d = cmd[11:]
            with open(os.path.join(d, "manifest.ttl"), "w") as fh:
                fh.write("# manifest\n")
            with open(os.path.join(d, "state.ttl"), "w") as fh:
                fh.write(STATE_TTL)
            os.mkdir(os.path.join(d, "samples"))
            with open(os.path.join(d, "samples", "kick.raw"), "wb") as fh:
                fh.write(b"\xff\x00\xfe")
            engine.proc_poll_parse_line(f"#STA> saved {d}")
        elif cmd.startswith("load state "):
            d = cmd[11:]
            files = {}
            for root, dirs, fnames in os.walk(d):
                for fname in fnames:
                    with open(os.path.join(root, fname), "rb") as fh:
                        files[os.path.relpath(os.path.join(root, fname), d)] = fh.read()
            engine.loaded.append(files)
            engine.proc_poll_parse_line(f"#STA> loaded {d}/state.ttl")

    engine.proc_cmd = proc_cmd
    return engine


def test_plugin_state_round_trip(jalv):
    proc = types.SimpleNamespace(get_basepath=lambda: "1#Stateful")
    lv2_state = jalv.get_plugin_state(proc)
    assert lv2_state == {"plugin": PLUGIN_URI, "files": {
        "manifest.ttl": "# manifest\n",
        "state.ttl": STATE_TTL,
        os.path.join("samples", "kick.raw"): {"base64": base64.b64encode(b"\xff\x00\xfe").decode()}}}
    assert jalv.set_plugin_state(proc, lv2_state) is True
    assert jalv.loaded == [{"manifest.ttl": b"# manifest\n", "state.ttl": STATE_TTL.encode(),
                            os.path.join("samples", "kick.raw"): b"\xff\x00\xfe"}]


def test_plugin_state_of_another_plugin_is_ignored(jalv):
    proc = types.SimpleNamespace(get_basepath=lambda: "1#Stateful")
    assert jalv.set_plugin_state(proc, {"plugin": "urn:other", "files": {"state.ttl": STATE_TTL}}) is False
    assert jalv.set_plugin_state(proc, {"plugin": PLUGIN_URI, "files": {"../../evil.ttl": "x",
                                                                       "state.ttl": STATE_TTL}}) is True
    assert list(jalv.loaded[0]) == ["state.ttl"]


def test_plugins_without_state_save_nothing(jalv):
    jalv.has_lv2_state = False
    assert jalv.get_plugin_state(types.SimpleNamespace(get_basepath=lambda: "x")) is None


def test_jalv_without_state_commands_times_out(jalv, monkeypatch):
    # An older jalv: its "error: invalid command" isn't a state reply (it may be another
    # command's), each state command waits for its reply until the timeout
    monkeypatch.setattr(type(jalv), "STATE_CMD_TIMEOUT", 0.2)
    jalv.supports_state = False
    calls = []
    orig = jalv.proc_cmd
    jalv.proc_cmd = lambda cmd: calls.append(cmd) or orig(cmd)
    proc = types.SimpleNamespace(get_basepath=lambda: "1#Stateful")
    assert jalv.get_plugin_state(proc) is None
    assert jalv.get_plugin_state(proc) is None
    assert len(calls) == 2
