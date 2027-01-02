"""zyngine.zynthian_engine_norns without norns: the script's parameters (the PRMV layout of
test_norns_shm's fake writer) as controllers and pages, values from norns into them (with norns'
texts), changes back as OSC /param/<id>, and scripts as banks and presets. norns-run isn't started
(start() is a no-op here)."""

import sys
from types import SimpleNamespace

import pytest

import zyngine.zynthian_engine_norns  # noqa: F401 (the module: zyngine star-imports the classes)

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
    monkeypatch.setattr(M.zynthian_engine_norns, "SHARE_DIRS", ())      # (not the machine's packaged scripts)
    monkeypatch.setattr(M.zynthian_engine_norns, "start", lambda self: None)
    monkeypatch.setattr(M.zynthian_engine_norns, "server_up", classmethod(lambda cls, env: None))
    monkeypatch.setattr(M.zynthian_engine_norns, "server_down", classmethod(lambda cls: None))
    monkeypatch.setattr(M.zynthian_engine_norns, "instances", {})
    monkeypatch.setattr(M.zynthian_engine_norns, "SETTLE_S", 0.0)      # (test_a_restore_waits_for_the_script_to_settle)
    # (no process of norns-run: its restart on a new server, check_server, calls the base engine's start;
    # a runner without norns-run (CI) would fail it and drop proc)
    monkeypatch.setattr(M.zynthian_engine, "start", lambda self: None)
    monkeypatch.setattr(M.zynthian_engine, "stop", lambda self: None)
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
    # norns' own parameters (of SYSTEM_GROUPS) after the script's, "norns · <group>"; those zynthian
    # can't turn (file) are left out
    assert list(proc.controllers_dict) == ["cutoff", "shape", "steps", "hold", "output_level"]
    assert proc.screens == [["filter", ["cutoff"]], ["osc", ["shape"]], ["seq", ["steps", "hold"]],
                            ["norns · levels", ["output_level"]]]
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
    eng.lua = lambda code: (sent.append(code) if not code.startswith("params:set(\"clock_source\"") else None) or True
    fake.set_state(1)
    poll(eng)
    assert eng.set_preset(proc, presets[0])
    assert sent == ['norns.script.load("/home/we/dust/code/awake/awake.lua")']    # (norns' own name for it)


def test_each_script_is_an_entry_and_its_chain_runs_only_it(engine, tmp_path, monkeypatch):
    eng, proc, fake = engine
    code = tmp_path / "home" / "dust" / "code"
    (code / "awake").mkdir(parents=True)
    (code / "awake" / "awake.lua").write_text("-- awake: time changes\n-- 2.4.0 @tehn\n\nlocal x = 1\n")
    (code / "awake" / "lib.lua").write_text("")
    (code / "Bees").mkdir()
    (code / "Bees" / "only.lua").write_text("-- bees\n")
    (code / "many").mkdir()
    for f in ("a.lua", "b.lua"):                        # (no main script: not an entry)
        (code / "many" / f).write_text("")
    monkeypatch.setattr(M.zynthian_engine_norns, "CATALOG_PATHS", (str(tmp_path / "none.json"),))
    entries = M.zynthian_engine_norns.get_script_entries()
    assert [(k, t, d, c) for k, t, d, _p, c in entries] == [("NR/awake", "awake", "awake: time changes / 2.4.0 @tehn", []),
                                                            ("NR/Bees", "Bees", "bees", [])]
    proc.eng_info = {"PRESET": entries[0][3]}
    banks = eng.get_bank_list(proc)
    assert [b[2] for b in banks] == ["awake"]
    assert [p[2] for p in eng.get_preset_list(banks[0], proc)] == ["awake"]   # (not lib: no switching)


def test_a_script_waits_for_norns_ready_and_follows_a_restart(engine, tmp_path):
    eng, proc, fake = engine
    sent = []
    eng.lua = lambda code: (sent.append(code) if not code.startswith("params:set(\"clock_source\"") else None) or True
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
    eng.lua = lambda code: (sent.append(code) if not code.startswith("params:set(\"clock_source\"") else None) or True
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
    with pytest.raises(RuntimeError):                       # (all 3 of the server's chains taken)
        M.zynthian_engine_norns(sm)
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


def test_devices_plugged_while_wanted(udp, monkeypatch):
    eng, proc, fake = udp
    t = [100.0]
    monkeypatch.setattr(M.time, "monotonic", lambda: t[0])
    eng.want_device("crow", "widget", True, ttl=3)
    assert eng.sent_udp == [(20, 1, 1)]
    t[0] += 1.5
    eng.plug_devices()
    assert eng.sent_udp[-1] == (20, 1, 1)                # (said again)
    eng.want_device("crow", "widget", False)
    assert eng.sent_udp[-1] == (20, 1, 0)                # nobody: unplugged at once
    eng.want_device("crow", "widget", True, ttl=3)
    t[0] += 4                                            # the widget hidden: its want lapses
    eng.plug_devices()
    assert eng.sent_udp[-1] == (20, 1, 0)
    eng.want_device("grid", "widget", True)              # (grid and arc: ease-mpe's surface, not plugged here)
    assert eng.sent_udp[-1] == (20, 1, 0)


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


def test_the_clock_follows_zynthian_host_once_per_norns_start(engine):
    eng, proc, fake = engine
    sent = []
    eng.lua = lambda code: sent.append(code) or True
    poll(eng)
    assert sent == []                                   # (starting)
    fake.set_state(1)
    poll(eng)
    poll(eng)
    assert sent == ['params:set("clock_source", 5)']    # (host: JACK transport, once)
    fake.start(0x4343)                                  # (norns restarted)
    fake.set_state(1)
    poll(eng)
    assert sent == ['params:set("clock_source", 5)'] * 2


def test_a_snapshot_restores_the_scripts_parameters_once_it_runs(engine, tmp_path):
    eng, proc, fake = engine
    sent = []
    eng.lua = lambda code: (sent.append(code) if not code.startswith("params:set(\"clock_source\"") else None) or True
    script = str(tmp_path / "home/dust/code/x/x.lua")
    eng.set_preset(proc, [script, 0, "x", "x.lua"])
    fake.layout(LAYOUT)
    poll(eng)
    fake.value(1, 1200.0, "1200.0 Hz", gen=3)
    poll(eng)
    st = eng.get_processor_state(proc)
    assert st["script"] == "/home/we/dust/code/x/x.lua" and st["params"]["cutoff"] == 1200.0
    proc.controllers_dict["cutoff"].value = 1500.0       # (a change norns hasn't reported yet: saved too)
    assert eng.get_processor_state(proc)["params"]["cutoff"] == 1500.0
    # (a new start: the snapshot's values kept until the script runs with its parameters)
    sent.clear()
    eng.set_processor_state(proc, {"script": st["script"], "params": {"cutoff": 2400.0, "gone": 1.0}})
    fake.set_state(1)
    poll(eng)
    assert [c for c in sent if "params:set" in c] == []  # (the script not running yet)
    fake.script(2, "/home/we/dust/code/x/x.lua")
    poll(eng)
    assert sent[-1] == 'params:set("cutoff", 2400.0)' and eng.restore is None
    n = len(sent)
    poll(eng)
    assert len(sent) == n                               # (once)
    eng.set_processor_state(proc, {"script": "/home/we/dust/code/y/y.lua", "params": {"cutoff": 1.0}})
    poll(eng)
    assert eng.restore is None and len(sent) == n       # (saved with another script: dropped)


def test_presets_are_the_scripts_psets(engine, tmp_path):
    eng, proc, fake = engine
    sent = []
    eng.lua = lambda code: (sent.append(code) if not code.startswith("params:set(\"clock_source\"") else None) or True
    code = tmp_path / "home" / "dust" / "code" / "x"
    code.mkdir(parents=True)
    script = str(code / "x.lua")
    (code / "x.lua").write_text("")
    data = tmp_path / "home" / "dust" / "data" / "x"
    data.mkdir(parents=True)
    (data / "x-02.pset").write_text("-- slow\n\"cutoff\": 300\n")
    (data / "x-01.pset").write_text("\"cutoff\": 900\n")
    (data / "other-01.pset").write_text("-- not x's\n")
    proc.eng_info = {"PRESET": script}
    presets = eng.get_preset_list([str(code), 0, "x", "_", "x"], proc)
    assert [(p[2], p[3]) for p in presets] == [("x", "x.lua"), ("pset 01", 1), ("slow", 2)]
    assert not eng.is_preset_user(presets[0]) and eng.is_preset_user(presets[2])
    eng.set_preset(proc, presets[0])
    eng.set_preset(proc, presets[2])                    # (read once the script runs)
    fake.layout(LAYOUT)
    fake.set_state(1)
    poll(eng)
    assert "params:read(2)" not in sent
    fake.script(2, "/home/we/dust/code/x/x.lua")
    poll(eng)
    poll(eng)
    assert sent.count("params:read(2)") == 1
    eng.set_preset(proc, presets[1])                    # (running: read at once)
    assert sent[-1] == "params:read(1)"
    sent.append("-")
    eng.set_preset(proc, presets[1])                    # (picked again: read again)
    assert sent[-1] == "params:read(1)"
    assert eng.preset_exists(None, "slow") and not eng.preset_exists(None, "fast")
    eng.rename_preset(None, presets[2], "fast")
    assert (data / "x-02.pset").read_text().startswith("-- fast\n") and eng.preset_exists(None, "fast")
    assert eng.delete_preset(None, presets[1]) == 2 and not (data / "x-01.pset").exists()
    eng.set_preset(proc, presets[0])                    # (the script itself again: loaded anew, its defaults)
    assert sent[-1] == 'norns.script.load("/home/we/dust/code/x/x.lua")'



class FakeSurfaceHost:
    def __init__(self, cols=16, rows=8):
        self.seq = 1
        self.levels = [[0] * cols for _ in range(rows)]
        self.cols, self.rows = cols, rows
        self.posted = []

    def snapshot(self, since=None):
        return {"grid": {"seq": self.seq, "cols": self.cols, "rows": self.rows, "levels": self.levels},
                "labels": {"seq": 0, "script": "mlre"}}

    def post_key(self, x, y, down):
        self.posted.append((x, y, down))


def test_the_grid_as_a_pads_section_from_the_surface_host(engine, monkeypatch):
    eng, proc, fake = engine
    assert eng.get_surface_sections(proc) == []         # (no host: no section)
    host = eng.surface_host = FakeSurfaceHost(16, 16)
    host.levels[0][3] = 15
    host.levels[9][2] = 7
    [s] = eng.get_surface_sections(proc)
    assert (s["id"], s["kind"], s["pads"], s["columns"], s["rows"]) == ("grid", "pads", "norns mlre", 16, 16)
    assert s["levels"][3] == 15 and s["levels"][9 * 16 + 2] == 7
    assert s["notes"][0] == 0 and s["notes"][3 + 16 * 1] == 19            # (x + 16 y)
    assert s["notes"][2 + 16 * 9] == (1 << 8) | (2 + 16 * 1)              # (rows 9-16: channel 2)
    assert eng.get_surface_sections(proc)[0] is s                          # (unchanged: the same dict)
    host.seq = 2
    assert eng.get_surface_sections(proc)[0] is not s
    s["press"](4, 1, True)
    assert host.posted == [(4, 1, True)]
    requested = []
    monkeypatch.setitem(sys.modules, "zynautoconnect", SimpleNamespace(request_midi_connect=lambda fast: requested.append(fast)))
    assert eng.get_midi_port_routes() == []
    eng.surface_shown(proc, "grid", True)
    n = eng.instance
    assert eng.get_midi_port_routes() == [(r"^dbm_[^:]+:host_out$", "port", f"matron-midi-{n}:grid in")]
    eng.surface_shown(proc, "grid", False)
    assert eng.get_midi_port_routes() == [] and requested == [True, True]


def test_a_restore_waits_for_the_script_to_settle_and_sends_only_changes(engine, tmp_path, monkeypatch):
    """A script's init may still set its parameters from a clock (amenbreak loading its samples): the
    snapshot's values wait until norns' values stay unchanged for SETTLE_S, and only those that differ
    from norns' are set"""
    eng, proc, fake = engine
    monkeypatch.setattr(M.zynthian_engine_norns, "SETTLE_S", 1.0)
    t = [1000.0]
    monkeypatch.setattr(M.time, "monotonic", lambda: t[0])
    sent = []
    eng.lua = lambda code: (sent.append(code) if not code.startswith("params:set(\"clock_source\"") else None) or True
    eng.set_preset(proc, [str(tmp_path / "home/dust/code/x/x.lua"), 0, "x", "x.lua"])
    fake.layout(LAYOUT)
    fake.set_state(1)
    fake.script(2, "/home/we/dust/code/x/x.lua")
    fake.value(1, 1200.0, "1200.0 Hz", gen=3)
    eng.set_processor_state(proc, {"script": "/home/we/dust/code/x/x.lua", "params": {"cutoff": 1200.0, "steps": 12}})
    poll(eng)
    assert [c for c in sent if "params:set" in c] == []          # (values just changed: not settled)
    t[0] += 0.5
    fake.value(1, 1200.0, "1200.0 Hz", gen=4)                    # (still changing)
    poll(eng)
    t[0] += 0.8
    poll(eng)
    assert [c for c in sent if "params:set" in c] == []
    t[0] += 0.5
    poll(eng)
    assert [c for c in sent if "params:set" in c] == ['params:set("steps", 12.0)']   # (cutoff: norns has it)


def mods_file(path, names):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("return {\n-- Table: {1}\n{\n" + "".join(f'   "{n}",\n' for n in names) + "},\n}\n")


def test_the_chains_mods_saved_restored_and_changed_in_norns(engine, tmp_path, monkeypatch):
    """The chain's own mod list (NORNS_MODS): the home's shared list to begin with, saved with the chain; a
    snapshot's other list restarts norns with it; SYSTEM > MODS saving another (system.mods.<N>) becomes the
    chain's and offers a restart"""
    eng, proc, fake = engine
    data = tmp_path / "home" / "dust" / "data"
    mods_file(data / "system.mods", ["nb_mxsynths", "grid_labels"])
    calls = []
    monkeypatch.setattr(M.zynthian_engine, "stop", lambda self: calls.append("stop"))
    monkeypatch.setattr(M.zynthian_engine, "start", lambda self: calls.append(("start", self.command_env["NORNS_MODS"])))
    eng.mods = eng.read_mods(eng.mods_path())
    eng.mods_loaded = list(eng.mods)
    eng.command_env["NORNS_MODS"] = ",".join(eng.mods)
    assert eng.get_processor_state(proc) == {"mods": ["nb_mxsynths", "grid_labels"]}
    titles = [t for t, _cb, _i in eng.get_menu_entries(proc)]
    assert titles == ["Mods: nb_mxsynths, grid_labels"]
    # a snapshot's list: norns restarts with it
    eng.proc = SimpleNamespace(pid=1)
    eng.set_processor_state(proc, {"mods": ["grid_labels"]})
    assert calls == ["stop", ("start", "grid_labels")] and eng.mods_loaded == ["grid_labels"]
    eng.set_processor_state(proc, {"mods": ["grid_labels"]})          # (the same: no restart)
    assert len(calls) == 2
    # SYSTEM > MODS in this norns saves its own list: the chain's, a restart offered
    mods_file(data / f"system.mods.{eng.instance}", ["grid_labels", "nb_rudiments"])
    eng.mods_changed()
    assert eng.mods == ["grid_labels", "nb_rudiments"] and eng.mods_restart
    assert eng.get_processor_state(proc)["mods"] == ["grid_labels", "nb_rudiments"]
    entries = eng.get_menu_entries(proc)
    assert entries[1][0] == "Restart norns (load the mods)"
    entries[1][1]()
    assert calls[-1] == ("start", "grid_labels,nb_rudiments") and not eng.mods_restart
    assert not (data / f"system.mods.{eng.instance}").exists()        # (norns starts from NORNS_MODS)
    eng.proc = None


def test_the_catalog_gives_categories_and_the_mods_a_script_needs(engine, tmp_path, monkeypatch):
    """norns-ease's catalog (/usr/share/norns/catalog.json): an entry's description (with its author, the
    mods it requires / can use: needs whose project is a mod or an nb voice, its hardware, its tags) and its
    categories; mods and nb voices aren't entries of their own; a script without an entry keeps its comments"""
    import json
    eng, proc, fake = engine
    cat = tmp_path / "catalog.json"
    cat.write_text(json.dumps({"format": 1, "categories": ["synth", "sequencer", "mod"], "projects": [
        {"folder": "seq", "description": "a sequencer", "author": "x", "tags": ["sequencer", "nb"],
         "categories": ["sequencer"], "kind": "script",
         "needs": {"projects": ["nb_core", "lib_only"], "optional": ["nb_mxsynths", "midigrid"], "hardware": ["crow"]}},
        {"folder": "nb_core", "kind": "mod", "categories": ["mod"]},
        {"folder": "nb_mxsynths", "kind": "nb voice", "categories": ["mod"]},
        {"folder": "midigrid", "kind": "mod"},
        {"folder": "lib_only", "kind": "script"},
        {"folder": "gone", "description": "a repository that's gone"}]}))
    monkeypatch.setattr(M.zynthian_engine_norns, "CATALOG_PATHS", (str(cat),))
    code = tmp_path / "home" / "dust" / "code"
    for name in ("seq", "nb_mxsynths", "own"):
        (code / name).mkdir(parents=True)
        (code / name / f"{name}.lua").write_text(f"-- {name}'s own words\n")
    entries = {k: (d, c) for k, _t, d, _p, c in M.zynthian_engine_norns.get_script_entries()}
    assert sorted(entries) == ["NR/own", "NR/seq"]                    # (an nb voice: no entry)
    descr, cats = entries["NR/seq"]
    assert cats == ["sequencer"]
    assert descr.split("\n") == ["a sequencer (by x)", "Requires the mods: nb_core", "Can use the mods: nb_mxsynths, midigrid",
                                  "Hardware: crow", "Tags: sequencer, nb"]
    assert entries["NR/own"] == ("own's own words", [])
    assert M.zynthian_engine_norns.catalog_categories() == ["synth", "sequencer", "mod"]


def test_add_chains_norns_view_by_category(monkeypatch):
    """Add chain's "norns": All (by name), then the catalog's categories in its order that a script has, a
    script in each of its categories; Special doesn't list norns' scripts"""
    from zyngine import zynthian_lv2 as L
    nr = {"NR/b": {"TITLE": "b", "TYPE": "Special", "CAT": "norns", "ENABLED": True, "CATEGORIES": ["sequencer", "synth"]},
          "NR/a": {"TITLE": "a", "TYPE": "Special", "CAT": "norns", "ENABLED": True, "CATEGORIES": ["synth"]},
          "NR/t": {"TITLE": "t", "TYPE": "Special", "CAT": "norns", "ENABLED": True, "CATEGORIES": []}}
    monkeypatch.setattr(L, "engines", dict(nr, PD={"TITLE": "PureData", "TYPE": "Special", "CAT": "Language", "ENABLED": True}))
    monkeypatch.setattr(M.zynthian_engine_norns, "catalog_categories", classmethod(lambda cls: ["synth", "drum", "sequencer"]))
    by = L.norns_engines_by_cat()
    assert list(by) == ["All", "synth", "sequencer"]                    # (drum: no script)
    assert list(by["All"]) == ["NR/a", "NR/b", "NR/t"] and list(by["synth"]) == ["NR/a", "NR/b"]
    assert list(by["sequencer"]) == ["NR/b"]


def test_the_packaged_scripts_are_listed_before_any_norns_ran(engine, tmp_path, monkeypatch):
    """A fresh install (no dust yet): the packaged scripts and mods linked into dust/code as norns-run
    does; a mod without a script of its own isn't an entry; a folder of the user's name wins; a link
    whose package went is removed"""
    share = tmp_path / "share"
    for sub, name, lua in (("scripts", "awake", "awake.lua"), ("scripts", "mine", "mine.lua"),
                           ("mods", "grid_labels", None)):
        (share / sub / name / "lib").mkdir(parents=True)
        if lua:
            (share / sub / name / lua).write_text("-- packaged\n")
    monkeypatch.setattr(M.zynthian_engine_norns, "SHARE_DIRS", (str(share / "mods"), str(share / "scripts")))
    monkeypatch.setattr(M.zynthian_engine_norns, "CATALOG_PATHS", (str(tmp_path / "none.json"),))
    home = tmp_path / "home"
    monkeypatch.setattr(M.zynthian_engine_norns, "home_dir", str(home))
    (home / "dust" / "code" / "mine").mkdir(parents=True)
    (home / "dust" / "code" / "mine" / "mine.lua").write_text("-- my own\n")
    import os
    os.symlink(str(share / "scripts" / "gone"), str(home / "dust" / "code" / "gone"))
    entries = {k: d for k, _t, d, _p, _c in M.zynthian_engine_norns.get_script_entries()}
    assert sorted(entries) == ["NR/awake", "NR/mine"] and entries["NR/mine"] == "my own"
    code = home / "dust" / "code"
    assert os.readlink(code / "awake") == str(share / "scripts" / "awake")
    assert os.path.islink(code / "grid_labels") and not os.path.lexists(code / "gone")
    assert (home / "dust" / "data").is_dir() and (home / "dust" / "audio").is_dir()


def test_the_first_script_section_doesnt_take_norns_last_group(engine):
    """norns' layout gives a script's first parameters, right after its own, the last own group's name
    (molly_the_poly's MIDI settings came as "crow"): such a section is the script's; norns' own outside
    SYSTEM_GROUPS (crow's clock) aren't shown"""
    eng, proc, fake = engine
    eng.script = "/x/dust/code/molly_the_poly/molly_the_poly.lua"
    fake.layout([
        (37, "clock_source", "source", "CLOCK", "option", "", "", "1", "", "internal\x1fmidi", "system"),
        (63, "clock_crow_out", "crow out", "crow", "option", "", "", "1", "", "off\x1fon", "system"),
        (66, "midi_device", "MIDI Device", "crow", "number", "1", "16", "1", "1", "", "script"),
        (67, "bend_range", "Pitch Bend Range", "crow", "number", "1", "48", "2", "1", "", "script"),
        (71, "glide", "Glide", "separator", "control", "0", "5", "0", "", "", "script"),
    ])
    poll(eng)
    assert [t for t, _syms in proc.screens] == ["molly_the_poly", "molly_the_poly 2", "norns · clock"]
    assert "clock_crow_out" not in proc.controllers_dict


def test_no_norns_chain_beyond_the_limit(engine, monkeypatch):
    """Without a free norns instance (ZYNTHIAN_NORNS_MAX) the engine doesn't start: before, such a chain
    played and showed instance 0's norns (its MIDI port, its screen)"""
    eng, proc, fake = engine
    monkeypatch.setenv("ZYNTHIAN_NORNS_MAX", "1")
    with pytest.raises(RuntimeError, match="all 1 norns instances are in use"):
        M.zynthian_engine_norns(None)


def test_a_state_restore_keeps_the_running_script(engine, tmp_path):
    """A ZS3 (or snapshot) restores the processor with set_preset(its preset) first: for the script that
    runs already nothing is loaded (norns.script.load would start it again, its defaults) nor read (a
    PSET: params:read); its values come with the restore. Picked by hand it loads again as before"""
    eng, proc, fake = engine
    code = tmp_path / "home" / "dust" / "code"
    (code / "awake").mkdir(parents=True)
    (code / "awake" / "awake.lua").write_text("")
    path = str(code / "awake" / "awake.lua")
    sent = []
    eng.lua = lambda c: (sent.append(c) if not c.startswith("params:set(\"clock_source\"") else None) or True
    fake.set_state(1)
    poll(eng)
    preset = [path, 0, "awake", "awake.lua"]
    assert eng.set_preset(proc, preset)                  # (a pick: loads it)
    fake.script(2, "/home/we/dust/code/awake/awake.lua")
    poll(eng)
    n = len(sent)
    proc.set_state_flag = True                          # (processor.set_state: a ZS3)
    assert eng.set_preset(proc, preset)
    assert eng.set_preset(proc, [path.replace("awake.lua", "awake-01.pset"), 0, "one", 1])
    poll(eng)
    assert len(sent) == n                               # (no load, no params:read)
    proc.set_state_flag = False
    assert eng.set_preset(proc, preset)                 # (picked again by hand: loads, its defaults)
    assert sent[-1] == 'norns.script.load("/home/we/dust/code/awake/awake.lua")'


def test_the_widget_is_off_unless_asked_for(engine, monkeypatch):
    """ease-mpe's norns surface shows norns: the widget (chain control) only with ZYNTHIAN_NORNS_WIDGET=1
    (engine: its patches, no norns-run process)"""
    monkeypatch.delenv("ZYNTHIAN_NORNS_WIDGET", raising=False)
    eng = M.zynthian_engine_norns(None)
    try:
        assert not getattr(eng, "custom_gui_fpath", None)
    finally:
        eng.stop()
    monkeypatch.setenv("ZYNTHIAN_NORNS_WIDGET", "1")
    eng = M.zynthian_engine_norns(None)
    try:
        assert eng.custom_gui_fpath.endswith("zyngui/zynthian_widget_norns.py")
    finally:
        eng.stop()


def test_unit_tests_start_no_norns(tmp_path, monkeypatch):
    """tests/conftest.py: without the engine fixture, starting norns fails in every test (as in CI, which
    has no norns-run), also where norns is installed"""
    monkeypatch.setattr(M.zynthian_engine_norns, "home_dir", str(tmp_path / "home"))
    monkeypatch.setattr(M.zynthian_engine_norns, "instances", {})
    with pytest.raises(RuntimeError, match="unit tests start no norns"):
        M.zynthian_engine_norns(None)                   # (the engine starts norns when it's made)
    with pytest.raises(RuntimeError, match="unit tests start no norns"):
        M.zynthian_engine_norns.server_up({})
