"""zyngine.zynthian_engine_norns without norns: the script's parameters (the PRMV layout of
test_norns_shm's fake writer) as controllers and pages, values from norns into them (with norns'
texts), changes back as OSC /param/<id>, and scripts as banks and presets. norns-run isn't started
(start() is a no-op here)."""

import sys
from types import SimpleNamespace

import struct

import pytest

import zyngine.zynthian_engine_norns  # noqa: F401 (the module: zyngine star-imports the classes)

from zyngine import zynthian_norns_shm as ns           # noqa: E402

try:
    from tests.unit.test_norns_shm import FakeNorns, LAYOUT
except ImportError:
    from test_norns_shm import FakeNorns, LAYOUT

M = sys.modules["zyngine.zynthian_engine_norns"]


class FakeProcessor:
    midi_autolearn = False

    def __init__(self):
        self.controllers_dict = {}
        self.screens = None

    def get_midi_chan(self):
        return 0

    def refresh_controllers(self):
        self.engine.get_controllers_dict(self)

    def init_ctrl_screens(self, force_refresh=False):
        self.screens = list(self.engine._ctrl_screens)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("NOODLES_SHM_DIR", str(tmp_path / "shm"))
    (tmp_path / "shm").mkdir()
    monkeypatch.setattr(M.zynthian_engine_norns, "home_dir", str(tmp_path / "home"))
    monkeypatch.setattr(M.zynthian_engine_norns, "start", lambda self: None)
    monkeypatch.setattr(M.zynthian_engine_norns, "server_up", classmethod(lambda cls, env: None))
    monkeypatch.setattr(M.zynthian_engine_norns, "server_down", classmethod(lambda cls: None))
    monkeypatch.setattr(M.zynthian_engine_norns, "instances", {})
    sm = SimpleNamespace(chain_manager=SimpleNamespace(clear_midi_binding=lambda *a: None))
    eng = M.zynthian_engine_norns(sm)
    sent = []
    eng.osc_server = SimpleNamespace(send=lambda target, path, *args: sent.append((path, args)))
    eng.sent = sent
    proc = FakeProcessor()
    proc.engine = eng
    eng.processors.append(proc)
    fake = FakeNorns(str(tmp_path / "shm"))
    yield eng, proc, fake
    fake.close()


def poll(eng):
    eng.shm.t_check = 0
    eng.poll()


def test_layout_makes_controllers_in_group_pages(engine):
    eng, proc, fake = engine
    fake.layout(LAYOUT)
    poll(eng)
    # the system's parameters and those zynthian can't turn (file) are left out
    assert list(proc.controllers_dict) == ["cutoff", "shape", "steps", "hold"]
    assert proc.screens == [["filter", ["cutoff"]], ["osc", ["shape"]], ["seq", ["steps", "hold"]]]
    cut, shape, steps, hold = (proc.controllers_dict[s] for s in ("cutoff", "shape", "steps", "hold"))
    assert (cut.value_min, cut.value_max) == (50, 5000) and not cut.is_integer
    assert shape.labels == ["sine", "saw", "square"] and shape.ticks == [1, 2, 3]
    assert steps.is_integer and (steps.value_min, steps.value_max) == (1, 16)
    assert hold.is_toggle


def test_values_follow_norns_with_its_texts(engine):
    eng, proc, fake = engine
    fake.layout(LAYOUT)
    poll(eng)
    fake.value(1, 1200.0, "1200.0 Hz", gen=3)
    poll(eng)
    cut = proc.controllers_dict["cutoff"]
    assert cut.value == 1200.0 and cut.get_engine_text() == "1200.0 Hz"
    assert eng.sent == []                               # (norns' own change: not sent back)
    assert cut.get_engine_text(900.0) is None           # another value: zynthian's own text


def test_a_change_goes_to_norns(engine):
    eng, proc, fake = engine
    fake.layout(LAYOUT)
    poll(eng)
    zc = proc.controllers_dict["cutoff"]
    zc.value = 2000.0
    eng.send_controller_value(zc)
    assert eng.sent == [("/param/cutoff", (("d", 2000.0),))]


def test_a_value_goes_as_a_double_on_its_step(engine):
    eng, proc, fake = engine
    fake.layout([(1, "hipass", "hipass", "", "control", "0", "100", "0", "0.5", "", "script")])
    poll(eng)
    zc = proc.controllers_dict["hipass"]
    zc.value = 17.000001668930054                       # (what a float32 makes of 17)
    eng.send_controller_value(zc)
    assert eng.sent[-1] == ("/param/hipass", (("d", 17.0),))


def test_a_new_script_replaces_the_controllers(engine):
    eng, proc, fake = engine
    fake.layout(LAYOUT)
    poll(eng)
    fake.layout([(1, "rate", "rate", "", "control", "0", "1", "0.5", "", "", "script")])
    poll(eng)
    assert list(proc.controllers_dict) == ["rate"] and proc.screens == [["norns", ["rate"]]]   # (no script name known)


def test_scripts_as_banks_and_presets(engine, tmp_path):
    eng, proc, fake = engine
    code = tmp_path / "home" / "dust" / "code"
    (code / "awake").mkdir(parents=True)
    for f in ("awake.lua", "a_helper.lua", "README.md"):
        (code / "awake" / f).write_text("")
    (code / "empty").mkdir()
    banks = eng.get_bank_list()
    assert [b[2] for b in banks] == ["awake"]
    presets = eng.get_preset_list(banks[0])
    assert [p[2] for p in presets] == ["awake", "a_helper"]       # the main script first
    sent = []
    eng.lua = lambda code: sent.append(code) or True
    fake.set_state(1)
    poll(eng)
    assert eng.set_preset(proc, presets[0])
    assert sent == ['norns.script.load("/home/we/dust/code/awake/awake.lua")']    # (norns' own name for it)


def test_a_script_waits_for_norns_ready_and_follows_a_restart(engine, tmp_path):
    eng, proc, fake = engine
    sent = []
    eng.lua = lambda code: sent.append(code) or True
    poll(eng)
    eng.set_preset(proc, [str(tmp_path / "home/dust/code/x/x.lua"), 0, "x", "x.lua"])
    poll(eng)
    assert sent == []                                   # norns still starting: a load would be cleared
    fake.set_state(1)
    poll(eng)
    poll(eng)
    assert sent == ['norns.script.load("/home/we/dust/code/x/x.lua")']   # once
    fake.script(1, "/home/we/dust/code/x/x.lua")         # loading, then running: nothing more
    poll(eng)
    fake.script(2, "/home/we/dust/code/x/x.lua")
    poll(eng)
    assert len(sent) == 1
    fake.start(0x4242)                                  # norns restarted (SYSTEM > RESTART): a new instance
    poll(eng)
    assert len(sent) == 1                               # (starting again)
    fake.set_state(1)
    poll(eng)
    assert len(sent) == 2 and sent[1] == sent[0]


def test_another_running_script_is_replaced_a_failed_one_not_retried(engine, tmp_path, caplog):
    eng, proc, fake = engine
    sent = []
    eng.lua = lambda code: sent.append(code) or True
    fake.set_state(1)
    fake.script(2, "/home/we/dust/code/y/y.lua")        # norns resumed its own last script
    poll(eng)
    eng.set_preset(proc, [str(tmp_path / "home/dust/code/x/x.lua"), 0, "x", "x.lua"])
    assert sent == ['norns.script.load("/home/we/dust/code/x/x.lua")']
    fake.script(3, "/home/we/dust/code/x/x.lua")        # its init failed
    poll(eng)
    poll(eng)
    assert len(sent) == 1
    assert sum("failed" in r.message for r in caplog.records) == 1


def test_inf_ranges_become_finite():
    o = M.zynthian_engine_norns.ctrl_options({"name": "lvl", "group": "", "type": "control", "min": float("-inf"),
                                              "max": float("inf"), "default": 0.0, "step": None, "options": []})
    assert (o["value_min"], o["value_max"]) == (-96.0, 96.0)


def test_unnamed_separators_make_sections_named_by_their_parameters(engine):
    eng, proc, fake = engine
    eng.script = "/x/dust/code/mlr/mlr.lua"
    sep = []
    # mlr: params:add_separator() without a name before each track (norns names them all "separator");
    # the separators themselves aren't records: the index jumps there
    for t, base in ((1, 10), (2, 20)):
        for k, n in enumerate(("vol", "pan", "rec", "pre")):
            sep.append((base + k, f"{t}{n}", f"{t}{n}", "separator", "control", "0", "1", "0", "", "", "script"))
    sep.append((30, "cutoff", "filter cutoff", "separator", "control", "0", "1", "0", "", "", "script"))
    sep.append((31, "res", "filter res", "separator", "control", "0", "1", "0", "", "", "script"))
    sep.append((40, "a", "alpha", "separator", "control", "0", "1", "0", "", "", "script"))
    sep.append((41, "b", "beta", "separator", "control", "0", "1", "0", "", "", "script"))
    sep.append((50, "rate", "rate", "crow", "control", "0", "1", "0", "", "", "script"))
    fake.layout(sep)
    poll(eng)
    titles = [t for t, _syms in proc.screens]
    assert titles == ["mlr 1", "mlr 2", "filter", "mlr 4", "crow"]


def test_instances_ports_names_and_the_limit(engine, monkeypatch):
    eng0, proc, fake = engine
    assert eng0.instance == 0 and eng0.jackname == "matron-midi-0:virtual"
    assert eng0.crone == "crone-0:(input|output)_[12]" and eng0.osc_target_port == 10111
    monkeypatch.setenv("ZYNTHIAN_NORNS_MAX", "3")
    sm = eng0.state_manager
    eng1 = M.zynthian_engine_norns(sm)
    eng2 = M.zynthian_engine_norns(sm)
    assert eng1.instance == 1 and eng1.jackname == "matron-midi-1:virtual"
    assert eng1.crone == "crone-1:(input|output)_[12]" and eng1.audio_jackclient == "crone-1"
    assert eng1.osc_target_port == 10121 and eng1.ws_url == "ws://127.0.0.1:5565/"
    assert eng1.shm.instance == 1 and eng1.command_env["NORNS_INSTANCE"] == "1"
    assert eng1.command == "norns-run --instance"
    assert eng1.command_env["NORNS_AUDIO_LINKS"] == (f"capture={M.zynthian_engine.my_data_dir}/capture:"
                                                     f"files={M.zynthian_engine.my_data_dir}/files")
    assert M.zynthian_engine_norns(sm).instance is None      # (all 3 of the server's chains taken)
    eng1.proc = None
    eng1.stop()
    assert M.zynthian_engine_norns(sm).instance == 1        # (freed: the lowest free one again)
    del eng2


def test_loading_state_for_the_ui(engine, tmp_path):
    eng, proc, fake = engine
    eng.proc = SimpleNamespace(pid=1)                    # (started)
    eng.lua = lambda code: True
    poll(eng)
    assert eng.get_loading() == "starting SuperCollider"
    eng.set_preset(proc, [str(tmp_path / "home/dust/code/x/x.lua"), 0, "x", "x.lua"])
    fake.set_state(1)
    poll(eng)
    assert eng.get_loading() == "loading x"             # (sent, norns runs no script yet)
    fake.script(1, "/home/we/dust/code/x/x.lua")
    assert eng.get_loading() == "loading x"             # (its engine loading)
    fake.script(2, "/home/we/dust/code/x/x.lua")
    assert eng.get_loading() is None                    # (running: nothing to show)
    eng.proc = None


def plugs(eng):
    return [(path, args) for path, args in eng.sent_udp]


@pytest.fixture
def udp(engine):
    eng, proc, fake = engine
    eng.sent_udp = []
    eng.send_control = lambda kind, n, value: eng.sent_udp.append((kind, n, value))
    return engine


def test_devices_plugged_while_wanted_by_anyone(udp, monkeypatch):
    eng, proc, fake = udp
    t = [100.0]
    monkeypatch.setattr(M.time, "monotonic", lambda: t[0])
    eng.want_device("grid", "widget", True, ttl=3)
    assert eng.sent_udp == [(9, 2, 2), (9, 1, 1)]         # (the size, then the plug)
    eng.want_device("grid", "jam", True)                # a surface too
    eng.want_device("grid", "widget", False)            # the widget's tab left: still the surface's
    assert (9, 1, 0) not in eng.sent_udp
    t[0] += 1.5
    eng.plug_devices()
    assert eng.sent_udp[-1] == (9, 1, 1)                # (said again)
    eng.want_device("grid", "jam", False)
    assert eng.sent_udp[-1] == (9, 1, 0)                # nobody: unplugged at once
    eng.want_device("arc", "widget", True, ttl=3)
    t[0] += 4                                           # the widget hidden: its want lapses
    eng.plug_devices()
    assert eng.sent_udp[-1] == (12, 1, 0)


def test_surface_sections_grid_and_arc(udp):
    eng, proc, fake = udp
    poll(eng)
    eng.surface_shown(proc, "grid", True)
    eng.surface_shown(proc, "arc", True)
    lv = bytearray(256)
    lv[1 * 16 + 3] = 9
    fake.block(ns.GRID, 16, struct.pack("<3iI", 16, 8, 15, 0) + bytes(lv))
    rings = bytearray(256)
    for i in range(10, 17):
        rings[0 * 64 + i] = 15                          # ring 1 lit from 10 to 16: points at 16/64
    fake.block(ns.ARC, 16, struct.pack("<2i", 1, 15) + bytes(rings) + struct.pack("<4f", 0, 0, 0, 0))
    grid, arc = eng.get_surface_sections(proc)
    assert grid["kind"] == "pads" and (grid["columns"], grid["rows"]) == (16, 8)
    assert grid["levels"][1 * 16 + 3] == 9 and len(grid["levels"]) == 128
    assert eng.get_surface_sections(proc)[0] is grid     # (unchanged: the same, cheap)
    assert arc["kind"] == "encoders" and arc["items"][0]["value"] == 0.25
    eng.sent_udp.clear()
    grid["press"](3, 1, True)
    arc["items"][2]["turn"](2)                          # 2 detents
    arc["items"][2]["turn"](127, "travel")              # a strip's length: a whole turn
    arc["items"][1]["push"](True)
    assert eng.sent_udp == [(8, 19, 1), (10, 2, 32), (10, 2, 1024), (11, 1, 1)]
    eng.surface_shown(proc, "grid", False)
    assert (9, 1, 0) in eng.sent_udp


def test_a_dead_server_restarts_with_the_chains(engine, monkeypatch):
    eng, proc, fake = engine
    calls = []
    E = M.zynthian_engine_norns
    monkeypatch.setattr(E, "server", SimpleNamespace(poll=lambda: 1))       # (exited)
    monkeypatch.setattr(E, "server_gen", 1)

    def up(cls, env):
        calls.append("server")
        cls.server = SimpleNamespace(poll=lambda: None)
        cls.server_gen += 1
    monkeypatch.setattr(E, "server_up", classmethod(up))
    monkeypatch.setattr(M.zynthian_engine, "stop", lambda self: calls.append("stop"))
    monkeypatch.setattr(M.zynthian_engine, "start", lambda self: calls.append("start"))
    eng.proc, eng.on_server, eng.script_sent = SimpleNamespace(pid=1), 1, (1, "x")
    eng.check_server()
    assert calls == ["server", "stop", "start"] and eng.on_server == 2 and eng.script_sent is None
    eng.check_server()                                  # (running: nothing more)
    assert calls == ["server", "stop", "start"]
    eng.proc = None


def test_special_without_the_physical_inputs():
    """norns is Special (its scripts are synths, effects, sequencers); a new chain of it starts without
    an audio input (auto_audio_input False: picked in the chain options), not on the microphones"""
    from zyngine import zynthian_lv2
    assert zynthian_lv2.standalone_engine_info["NR"][2:4] == ["Special", "Language"]
    assert M.zynthian_engine_norns.auto_audio_input is False


def test_a_server_ending_right_after_its_start_isnt_restarted_at_once(engine, monkeypatch):
    eng, proc, fake = engine
    E = M.zynthian_engine_norns
    calls = []
    monkeypatch.setattr(E, "server", SimpleNamespace(poll=lambda: 1))
    monkeypatch.setattr(E, "server_t", M.time.monotonic())                # (just started)
    monkeypatch.setattr(E, "server_up", classmethod(lambda cls, env: calls.append("server")))
    eng.proc = SimpleNamespace(pid=1)
    eng.check_server()
    assert calls == []
    monkeypatch.setattr(E, "server_t", M.time.monotonic() - E.SERVER_RETRY_S - 1)
    monkeypatch.setattr(M.zynthian_engine, "stop", lambda self: None)
    monkeypatch.setattr(M.zynthian_engine, "start", lambda self: None)
    eng.check_server()
    assert calls == ["server"]
    eng.proc = None


def test_leftover_servers_are_stopped_before_a_new_one(monkeypatch):
    E = M.zynthian_engine_norns
    killed = []
    monkeypatch.setattr(M.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="4242\n4343\n"))
    monkeypatch.setattr(M.os, "kill", lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(M.zynthian_norns_shm, "pid_runs", lambda pid: False)
    E.stop_leftover_servers()
    assert killed == [(4242, M.signal.SIGTERM), (4343, M.signal.SIGTERM)]
