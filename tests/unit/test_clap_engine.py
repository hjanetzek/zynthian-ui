"""CLAP engine (zynthian_engine_clap, docs/clap-engine.md): clapjack's protocol as the engine reads it.

clapjack is faked as a stream, as jalv in test_jalv_state_replies.py: its stdout is a pipe the
engine's real reader thread (proc_poll_thread_task()) reads; each command line written to its
stdin answers with lines in that pipe. The controllers come from clapjack --describe lines
(zynthian_clap.get_params, monkeypatched).
"""

import base64
import json
import os
import threading
import types
from threading import Event, RLock

import pytest

import zyngine.zynthian_engine_jalv  # noqa: F401  (the clap engine's base, imported first as zyngine does)
from zyngine import zynthian_clap
from zyngine.zynthian_engine_clap import zynthian_engine_clap
from zyngine.zynthian_engine_jalv import zynthian_engine_jalv

CLAP_ID = "org.example.synth"


class FakeClapjack:
    """stdin: the engine's commands (a write may hold several lines), answered by answer(cmd) ->
    lines; stdout: a pipe"""

    def __init__(self, answer):
        self.answer = answer
        self.commands = []
        rfd, self.wfd = os.pipe()
        self.stdout = os.fdopen(rfd, "r")
        self.stdin = self

    def writelines(self, chunks):
        for chunk in chunks:
            for cmd in chunk.rstrip("\n").split("\n"):
                self.commands.append(cmd)
                out = "".join(line + "\n" for line in self.answer(cmd))
                if out:
                    os.write(self.wfd, out.encode())

    def poll(self):
        return None

    def close(self):
        os.close(self.wfd)


def presets_answer(prs_lines):
    """clapjack's answer to "presets": a #PRS> line per preset, then "#PRS> end N" """
    def answer(cmd):
        if cmd == "presets":
            return [f"#PRS> {line}" for line in prs_lines] + [f"#PRS> end {len(prs_lines)}"]
        return []
    return answer


def bare_engine(etype="MIDI Synth"):
    """An engine without clapjack and without __init__"""
    eng = zynthian_engine_clap.__new__(zynthian_engine_clap)
    eng.name = "CLAP/Test"
    eng.jackname = "Test-01"
    eng.nickname = "CP/" + CLAP_ID
    eng.plugin_name = "Test"
    eng.type = etype
    eng.clap_id = CLAP_ID
    eng.clap_path = "/usr/lib/clap/Test.clap"
    eng.plugin_url = f"/usr/lib/clap/Test.clap#{CLAP_ID}"
    eng.command = ["clapjack", "-n", "Test-01", eng.plugin_url]
    eng.command_prompt = ">"
    eng.ctr_index_only_until = 0.0
    eng.proc_exit = False
    eng.restart_lock = RLock()
    eng.state_cmd_done = Event()
    eng.state_cmd_done.set()
    eng.state_cmd_result = None
    eng.state_cmd_pending = None
    eng.save_preset_failed = False
    eng.save_preset_uri = None
    eng.save_bank = None
    eng.has_lv2_state = True
    eng.preset_info = {}
    eng.presets_listing = None
    eng.presets_done = Event()
    eng.presets_done.set()
    eng.params_changed = False
    eng.params_rescan = None
    eng.params_lines = []
    eng.processors = []
    eng._ctrl_screens = []
    eng.ignore_not_on_gui = False
    eng.clap_monitors = {}
    eng.lv2_zctrl_dict = {}
    eng.lv2_monitors_dict = {}
    eng.dyn_range_ctrls = {}
    eng.bypass_zctrl = None
    eng.note_end_target = None
    eng.reports_note_ends = False
    eng.note_end_counts = {"plugin": 0, "timeout": 0, "lost": 0, "dropped": 0, "bad": 0}
    eng.clap_notes = None
    eng.note_ring = None
    eng.note_ring_stats = {}
    eng._notes_starting = None
    eng.native_gui = True
    eng.native_gui_shown = False
    return eng


@pytest.fixture
def engine(monkeypatch):
    """An engine reading a FakeClapjack; set engine.fake.answer to script it"""
    monkeypatch.setattr(zynthian_engine_clap, "STATE_CMD_TIMEOUT", 0.5)
    monkeypatch.setattr(zynthian_engine_clap, "PRESETS_TIMEOUT", 0.5)
    eng = bare_engine()
    eng.fake = FakeClapjack(lambda cmd: [])
    eng.proc = eng.fake
    reader = threading.Thread(target=eng.proc_poll_thread_task, daemon=True)
    reader.start()
    yield eng
    eng.proc_exit = True
    eng.fake.close()
    reader.join(2)


# --- Presets ------------------------------------------------------------------------------------

def host_preset(tmp_path, name, label, bank):
    d = tmp_path / "Test.presets.clap" / name
    d.mkdir(parents=True)
    (d / "preset.txt").write_text(f"label={label}\nbank={bank}\nplugin={CLAP_ID}\n")
    (d / "state.clap").write_bytes(b"\0state")
    return "file://" + str(d).replace(" ", "%20") + "/"


def test_presets_listed_until_the_end_line(engine, tmp_path):
    mine = host_preset(tmp_path, "Soft", "Soft", "My Bank")
    plain = host_preset(tmp_path, "Plain", "Plain", "")
    engine.fake.answer = presets_answer([
        "clap-preset:0:/usr/share/Example/Patches/Basses/Deep%20Bass.fxp# (Deep Bass)",
        "clap-preset:0:/usr/share/Example/Patches/Leads/Saw.fxp# (Saw)",
        "clap-preset:1:builtin#7 (Init)",
        f"{mine} (Soft)",
        f"{plain} (Plain)",
    ])
    engine.load_preset_info()
    assert engine.fake.commands == ["presets"]
    assert list(engine.preset_info) == ["Basses", "Leads", "Factory", "My Bank", "User"]
    assert engine.preset_info["Basses"]["presets"] == [
        {"label": "Deep Bass", "url": "clap-preset:0:/usr/share/Example/Patches/Basses/Deep%20Bass.fxp#"}]
    assert engine.preset_info["My Bank"]["presets"] == [{"label": "Soft", "url": mine}]
    # jalv's bank and preset lists from it
    banks = engine.get_bank_list()
    assert [b[2] for b in banks] == ["Basses", "Leads", "Factory", "My Bank", "User"]
    assert engine.get_preset_list(banks[3]) == [[mine, None, "Soft", "My Bank"]]
    assert engine.is_preset_user(engine.get_preset_list(banks[3])[0])
    assert not engine.is_preset_user(engine.get_preset_list(banks[0])[0])


def test_empty_preset_list(engine):
    engine.fake.answer = presets_answer([])
    engine.preset_info = {"old": {}}
    engine.load_preset_info()
    assert engine.preset_info == {}
    assert engine.get_bank_list() == [("", None, "None", None)]


def test_no_end_line_keeps_what_came(engine):
    # (an answer without its end line: the wait ends after PRESETS_TIMEOUT)
    engine.fake.answer = lambda cmd: ["#PRS> clap-preset:1:x#1 (One)"] if cmd == "presets" else []
    engine.load_preset_info()
    assert engine.preset_info == {"Factory": {"bank_url": "Factory",
                                              "presets": [{"label": "One", "url": "clap-preset:1:x#1"}]}}
    assert engine.presets_listing is None and engine.presets_done.is_set()


def test_end_line_isnt_a_preset(engine):
    # a count that differs (logged) still ends the list; an end line outside a list is no preset
    engine.fake.answer = lambda cmd: ["#PRS> clap-preset:1:x#1 (One)", "#PRS> end 2"] if cmd == "presets" else []
    engine.load_preset_info()
    assert [p["label"] for p in engine.preset_info["Factory"]["presets"]] == ["One"]
    engine.save_preset_uri = None
    engine.proc_poll_parse_line("#PRS> end 0")
    assert engine.save_preset_uri is None and engine.presets_done.is_set()


def test_set_preset(engine):
    engine.set_preset(None, ["clap-preset:1:x#1", None, "One", "Factory"])
    assert engine.fake.commands == ["preset clap-preset:1:x#1"]


def test_save_preset(engine, tmp_path):
    uri = host_preset(tmp_path, "New", "New", "Mine")

    def answer(cmd):
        if cmd.startswith("save preset "):
            return [f"#PRS> {uri} (New)"]
        return presets_answer([f"{uri} (New)"])(cmd)
    engine.fake.answer = answer
    assert engine.save_preset(("Mine", None, "Mine", None), "New") == uri
    assert engine.fake.commands[0] == "save preset Mine,New"
    # the list made anew, with the preset in its bank
    assert engine.preset_info["Mine"]["presets"] == [{"label": "New", "url": uri}]
    assert engine.preset_exists(("Mine", None, "Mine", None), "New")


def test_save_preset_without_bank_and_comma_in_bank(engine):
    engine.fake.answer = lambda cmd: ["#STA> error save preset: can't save"] if cmd.startswith("save preset") else []
    assert engine.save_preset(None, "X") is None
    assert engine.save_preset(("a,b", None, "a,b", None), "Y") is None
    assert engine.fake.commands == ["save preset User,X", "save preset a b,Y"]
    assert engine.get_user_bank_urid("New, Bank") == "New  Bank"


def test_delete_and_rename_host_preset(engine, tmp_path):
    uri = host_preset(tmp_path, "Gone", "Gone", "Mine")
    keep = host_preset(tmp_path, "Keep", "Keep", "Mine")
    engine.fake.answer = presets_answer([f"{keep} (Keep)"])
    bank = ("Mine", None, "Mine", None)
    assert engine.delete_preset(bank, [uri, None, "Gone", "Mine"]) == 1
    assert not (tmp_path / "Test.presets.clap" / "Gone").exists()
    engine.rename_preset(bank, [keep, None, "Keep", "Mine"], "Kept")
    assert "label=Kept\n" in (tmp_path / "Test.presets.clap" / "Keep" / "preset.txt").read_text()
    # a plugin preset isn't touched
    assert engine.delete_preset(bank, ["clap-preset:1:x#1", None, "x", "Factory"], refresh_cache=False) == 1


def test_preset_bank():
    f = zynthian_engine_clap.preset_bank
    assert f("clap-preset:0:/a/My%20Folder/x.fxp#") == "My Folder"
    assert f("clap-preset:1:/a/b/x#k") == "Factory"
    assert f("clap-preset:0:x.fxp#") == "Factory"
    assert f("file:///nonexistent/dir/") == "User"


# --- Controllers --------------------------------------------------------------------------------

def param(i, **kw):
    p = {"index": i, "id": 100 + i, "name": f"P{i}", "module": "", "min": 0, "max": 1, "default": 0,
         "stepped": False, "enum": False, "toggle": False, "readonly": False, "hidden": False,
         "automatable": True, "bypass": False, "periodic": False, "modulatable": False,
         "per_note": False, "labels": []}
    p.update(kw)
    return p


PARAMS = [
    param(0, name="Cutoff", module="/A Filters/", min=20, max=20000, default=1000),
    param(1, name="Sustain", stepped=True, toggle=True, default=1,
          labels=[{"value": 0, "label": "0.000000"}, {"value": 1, "label": "1.000000"}]),
    param(2, name="Wave", stepped=True, min=0, max=2, default=1, module="/Osc",
          labels=[{"value": 0, "label": "Saw"}, {"value": 1, "label": "Square"}, {"value": 2, "label": "Sine"}]),
    param(3, name="Voices", stepped=True, min=1, max=16, default=8,
          labels=[{"value": v, "label": f"{v}.000000"} for v in range(1, 17)]),
    param(4, name="Level", readonly=True),
    param(5, name="Internal", hidden=True, automatable=False),
    param(6, name="Bad default", min=0, max=1, default=5),
]


def controllers(monkeypatch, params, etype="MIDI Synth"):
    monkeypatch.setattr(zynthian_clap, "get_params", lambda *a, **kw: params)
    eng = bare_engine(etype)
    return eng, eng.get_lv2_controllers_dict()


def test_params_as_controllers(monkeypatch):
    eng, zctrls = controllers(monkeypatch, PARAMS)
    assert list(zctrls) == ["100", "101", "102", "103", "105", "106"]
    cutoff = zctrls["100"]
    assert (cutoff.name, cutoff.value_min, cutoff.value_max, cutoff.value_default) == ("Cutoff", 20, 20000, 1000)
    assert not cutoff.is_integer and cutoff.group_symbol == "A Filters" and cutoff.group_name == "A Filters"
    sustain = zctrls["101"]
    assert sustain.is_toggle and sustain.labels == ["off", "on"] and sustain.value_default == "on"
    wave = zctrls["102"]
    assert wave.is_integer and wave.labels == ["Saw", "Square", "Sine"] and wave.ticks == [0, 1, 2]
    assert wave.group_symbol == "Osc"
    voices = zctrls["103"]   # labels that only print the values: none
    assert voices.is_integer and not voices.labels and (voices.value_min, voices.value_max) == (1, 16)
    assert eng.clap_monitors == {"104": "Level"}
    hidden = zctrls["105"]
    assert hidden.not_on_gui and hidden.not_automatic
    assert zctrls["106"].value_default == 0
    # a synth gets no soft bypass
    assert eng.bypass_zctrl is None


def test_pages_by_module(monkeypatch):
    eng, zctrls = controllers(monkeypatch, PARAMS)
    eng._ctrl_screens = []
    eng.ignore_not_on_gui = False
    eng.generate_ctrl_screens(zctrls)
    names = [s[0] for s in eng._ctrl_screens]
    assert any(n.startswith("A Filters") for n in names) and any(n.startswith("Osc") for n in names)
    assert not any("105" in s[1] for s in eng._ctrl_screens)


def test_effect_bypass(monkeypatch):
    # the host's soft bypass for an effect without a bypass parameter
    eng, zctrls = controllers(monkeypatch, [param(0)], "Audio Effect")
    assert eng.bypass_zctrl is zctrls["bypass"] and eng.controller_cmd(zctrls["bypass"], 1) == "bypass=1.000000"
    # the plugin's own: the first of its bypass parameters
    eng, zctrls = controllers(monkeypatch, [param(0, stepped=True, toggle=True, bypass=True),
                                            param(1, stepped=True, toggle=True, bypass=True)], "Audio Effect")
    assert eng.bypass_zctrl is zctrls["100"] and "bypass" not in zctrls and not zctrls["101"].is_bypass


def test_ctr_echo_and_commands(engine, monkeypatch):
    monkeypatch.setattr(zynthian_clap, "get_params", lambda *a, **kw: PARAMS)
    engine.lv2_zctrl_dict = engine.get_lv2_controllers_dict()
    cutoff = engine.lv2_zctrl_dict["100"]
    engine.proc_poll_parse_line("#CTR> 0#100=2500.000000")
    assert cutoff.value == 2500 and cutoff.graph_path == 0
    assert engine.controller_cmd(cutoff) == "set 0 2500.000000"


def test_the_start_takes_the_plugins_values(engine, monkeypatch):
    """The #CTR> lines before clapjack's prompt are the plugin's values (Surge XT's --describe says 0 for each
    default): the controllers take them, with their indices; at the first start also as their defaults"""
    from zyngine.zynthian_engine_jalv import zynthian_engine_jalv_base
    monkeypatch.setattr(zynthian_engine_jalv_base, "timed_automation_started", lambda self, output: None)
    monkeypatch.setattr(zynthian_clap, "get_params", lambda *a, **kw: PARAMS)
    engine.lv2_zctrl_dict = engine.get_lv2_controllers_dict()
    cutoff = engine.lv2_zctrl_dict["100"]
    engine.timed_automation_started("#AUT> ready v1 2\n#CTR> 0#100=1234.500000\n#CTR> 9#999=1.0\n>")
    assert cutoff.value == 1234.5 and cutoff.graph_path == 0
    assert cutoff.value_default == 1234.5, "the plugin's initial value: what a reset sends"
    engine.timed_automation_started(None)
    assert cutoff.value == 1234.5
    # (a restart: the plugin's state, not its defaults)
    engine.timed_automation_started("#CTR> 0#100=99.000000\n")
    assert cutoff.value == 99 and cutoff.value_default == 1234.5


def par_line(p):
    return "#PAR> " + json.dumps(p)


def test_params_list_changed(engine, monkeypatch):
    # "changed all": "params" gives the new list, which the cache gets; the controllers stay
    monkeypatch.setattr(zynthian_clap, "get_params", lambda *a, **kw: PARAMS)
    engine.lv2_zctrl_dict = engine.get_lv2_controllers_dict()
    saved = []
    monkeypatch.setattr(zynthian_clap, "save_params", lambda code, params: saved.append((code, params)))
    new = [param(0, name="New"), param(1, name="Other")]
    engine.fake.answer = lambda cmd: [par_line(p) for p in new] + ["#PAR> end 2"] if cmd == "params" else []
    engine.proc_poll_parse_line("#PAR> changed all")
    for _ in range(50):
        if saved:
            break
        threading.Event().wait(0.02)
    assert engine.fake.commands == ["params"]
    assert saved == [(engine.nickname, new)] and engine.params_changed
    assert engine.lv2_zctrl_dict["100"].name == "Cutoff" and engine.params_rescan is None


class FakeProcessor:
    def __init__(self):
        self.refreshed = 0

    def init_ctrl_screens(self, force_refresh=False):
        self.refreshed += force_refresh


def test_params_info_changed(engine, monkeypatch):
    # "changed info": the changed parameters' lines, then the end: only those controllers change,
    # their value kept, and the cache's entries; the pages are made anew
    monkeypatch.setattr(zynthian_clap, "get_params", lambda *a, **kw: PARAMS)
    engine.lv2_zctrl_dict = engine.get_lv2_controllers_dict()
    engine.generate_ctrl_screens(engine.lv2_zctrl_dict)
    engine._ctrl_screens.append(["MIDI Controllers", ["modulation_wheel"]])
    updated = []
    monkeypatch.setattr(zynthian_clap, "update_params", lambda code, params: updated.append((code, params)))
    monkeypatch.setattr(zynthian_clap, "save_params", lambda *a: pytest.fail("not a list change"))
    proc = FakeProcessor()
    engine.processors = [proc]
    cutoff = engine.lv2_zctrl_dict["100"]
    cutoff.set_value(2500, False)
    wave = engine.lv2_zctrl_dict["102"]
    renamed = param(0, name="Brightness", module="/B Filters/", min=20, max=20000, default=1000)
    for line in ["#PAR> changed info", par_line(renamed), par_line(param(4, name="Out level", readonly=True)),
                 "#PAR> end 2"]:
        engine.proc_poll_parse_line(line)
    assert updated == [(engine.nickname, [renamed, param(4, name="Out level", readonly=True)])]
    assert (cutoff.name, cutoff.short_name, cutoff.group_name, cutoff.value) == \
        ("Brightness", "Brightness", "B Filters", 2500)
    assert engine.clap_monitors["104"] == "Out level"
    assert wave.name == "Wave" and engine.lv2_zctrl_dict["102"] is wave
    names = [s[0] for s in engine._ctrl_screens]
    assert any(n.startswith("B Filters") for n in names) and not any(n.startswith("A Filters") for n in names)
    assert names[-1] == "MIDI Controllers" and proc.refreshed == 1
    assert engine.params_rescan is None and not engine.params_changed
    # "changed text": a stepped parameter's new value labels
    relabeled = param(2, name="Wave", stepped=True, min=0, max=2, default=1, module="/Osc",
                      labels=[{"value": 0, "label": "Tri"}, {"value": 1, "label": "Pulse"}, {"value": 2, "label": "Noise"}])
    for line in ["#PAR> changed text", par_line(relabeled), "#PAR> end 1"]:
        engine.proc_poll_parse_line(line)
    assert wave.labels == ["Tri", "Pulse", "Noise"] and proc.refreshed == 2


def test_param_lines_outside_a_rescan(engine, monkeypatch):
    # a "params" answer nobody asked for, an empty rescan: nothing changes
    monkeypatch.setattr(zynthian_clap, "update_params", lambda *a: pytest.fail("no rescan"))
    engine.proc_poll_parse_line(par_line(param(0, name="X")))
    engine.proc_poll_parse_line("#PAR> end 1")
    engine.proc_poll_parse_line("#PAR> changed info")
    engine.proc_poll_parse_line("#PAR> end 0")
    assert engine.params_rescan is None and not engine.params_changed


def test_timed_automation_program():
    eng = bare_engine()
    assert os.path.basename(eng.command[0]) in eng.automation_programs
    assert "clapjack" not in zynthian_engine_jalv.automation_programs


# --- Plugin state in snapshots ------------------------------------------------------------------

PROC = types.SimpleNamespace(get_basepath=lambda: "1#Test")


def test_state_save_and_load(engine):
    loaded = []

    def answer(cmd):
        if cmd.startswith("save state "):
            d = cmd[11:]
            with open(os.path.join(d, "plugin.id"), "w") as fh:
                fh.write(CLAP_ID)
            with open(os.path.join(d, "state.clap"), "wb") as fh:
                fh.write(b"\x00\xffbinary")
            return [f"#STA> saved {d}"]
        if cmd.startswith("load state "):
            d = cmd[11:]
            with open(os.path.join(d, "state.clap"), "rb") as fh:
                loaded.append(fh.read())
            return [f"#STA> loaded {d}/state.clap"]
        return []
    engine.fake.answer = answer
    state = engine.get_plugin_state(PROC)
    assert state["plugin"] == CLAP_ID and state["files"]["plugin.id"] == CLAP_ID
    assert base64.b64decode(state["files"]["state.clap"]["base64"]) == b"\x00\xffbinary"
    assert engine.set_plugin_state(PROC, state) is True
    assert loaded == [b"\x00\xffbinary"]
    # another plugin's state isn't loaded
    assert engine.set_plugin_state(PROC, dict(state, plugin="org.other")) is False
    assert len(loaded) == 1


def test_state_error(engine):
    engine.fake.answer = lambda cmd: ["#STA> error save state: no state extension"]
    assert engine.get_plugin_state(PROC) is None


# --- Note ends (CLAPJACK.md "Note ends"; docs/clap-engine.md "Note ends") ---------------------------

class FakeExpanders:
    """The renderer's expander side the engine posts to: the ends and parameters it got"""

    def __init__(self, full=False):
        self.ends = []
        self.params = []
        self.full = full

    def expander_note_end(self, slot, chan, key, kind):
        self.ends.append((slot, chan, key, kind))
        return not self.full

    def set_expander_param(self, slot, name, value):
        self.params.append((slot, name, value))


@pytest.mark.parametrize("text, parsed", [
    ("end 17 60 1 plugin", ("end", 17, 60, 1, "plugin")),
    ("end 3 127 15 timeout", ("end", 3, 127, 15, "timeout")),
    ("end -1 64 0 plugin", ("end", -1, 64, 0, "plugin")),        # a plugin given MIDI: no clapjack note id
    ("lost 12", ("lost", 12)),
    ("end 1 60 16 plugin", None), ("end 1 128 0 plugin", None), ("end 1 60 1 gone", None), ("end x 60 1 plugin", None),
    ("end 1 60 1", None), ("lost", None), ("lost -1", None), ("", None), ("start 1 60 1 plugin", None),
])
def test_note_line_parsing(text, parsed):
    assert zynthian_engine_clap.parse_note_line(text) == parsed


def test_note_ends_go_to_the_expander_and_switch_it_to_note_ends():
    eng = bare_engine()
    eng.proc_poll_parse_line("#NOTE> end 5 60 1 plugin")       # (no expander: counted, nothing posted)
    assert eng.reports_note_ends and eng.note_end_counts["plugin"] == 1
    x = FakeExpanders()
    eng.set_note_end_target(x, 2)
    # (a plugin known to send its ends: the expander frees voices by them)
    assert x.params == [(2, "note_ends", 1)]
    eng.proc_poll_parse_line("#NOTE> end 6 62 3 timeout")
    eng.proc_poll_parse_line("#NOTE> end -1 64 4 plugin")
    eng.proc_poll_parse_line("#NOTE> lost 7")
    eng.proc_poll_parse_line("#NOTE> what")
    assert x.ends == [(2, 3, 62, "timeout"), (2, 4, 64, "plugin"), (2, 0, 0, "lost")]
    assert eng.note_end_counts == {"plugin": 2, "timeout": 1, "lost": 7, "dropped": 0, "bad": 1}
    eng.set_note_end_target(None, -1)
    eng.proc_poll_parse_line("#NOTE> end 8 65 5 plugin")
    assert len(x.ends) == 3


def test_the_first_plugin_end_sets_note_ends_a_timeout_doesnt():
    eng = bare_engine()
    x = FakeExpanders(full=True)
    eng.set_note_end_target(x, 0)
    assert x.params == []
    eng.proc_poll_parse_line("#NOTE> end 6 62 3 timeout")
    assert not eng.reports_note_ends and x.params == []
    eng.proc_poll_parse_line("#NOTE> end 7 62 3 plugin")
    assert eng.reports_note_ends and x.params == [(0, "note_ends", 1)]
    assert eng.note_end_counts["dropped"] == 2         # (the expander's queue was full)


def test_note_lines_from_clapjacks_output(engine):
    """The reader thread passes #NOTE> lines to the parser (not logged as text)"""
    x = FakeExpanders()
    engine.set_note_end_target(x, 1)
    os.write(engine.fake.wfd, b"#NOTE> end 9 72 2 plugin\n")
    for _ in range(100):
        if x.ends:
            break
        threading.Event().wait(0.01)
    assert x.ends == [(1, 2, 72, "plugin")]


@pytest.mark.parametrize("supported, choke", [(["clap"], True), (["clap", "midi"], False), (["midi"], False),
                                              ([], False), (None, False)])
def test_choke_only_for_a_port_taking_clap_notes_alone(supported, choke):
    eng = bare_engine()
    eng.clap_notes = {"notes": {"inputs": 1, "supported": supported, "preferred": "clap", "mpe": "host"}} \
        if supported is not None else None
    assert eng.chokes_voices() is choke


# --- The note ring (N3: CLAPJACK.md "The note ring"; docs/clap-engine.md "The note ring") ------------------

class FakeRingRenderer(FakeExpanders):
    """The renderer's note ring side: the rings it made (their fds), the expanders' rings"""

    def __init__(self):
        super().__init__()
        self.made, self.set = [], []

    def note_ring_create(self):
        fd = os.open(os.devnull, os.O_RDONLY)
        self.made.append(fd)
        return fd

    def set_expander_note_ring(self, slot, fd):
        self.set.append((slot, fd))
        return 0


def fd_open(fd):
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


def wait_for(cond):
    for _ in range(200):
        if cond():
            return True
        threading.Event().wait(0.01)
    return cond()


@pytest.fixture
def ring_engine(engine, monkeypatch):
    """A plugin whose note input takes CLAP notes, a clapjack with the note ring"""
    monkeypatch.setattr(zynthian_engine_clap, "_note_ring_option", True)
    monkeypatch.setattr(zynthian_engine_clap, "NOTE_RING_DETACH_DELAY", 0.05)
    engine.clap_notes = {"notes": {"inputs": 1, "supported": ["clap", "midi"], "preferred": "clap", "mpe": "host"}}
    return engine


def test_the_expander_gets_a_note_ring_clapjack_attaches_through_proc(ring_engine):
    """The expander's note end target also gets the note ring: zynmod makes it (a memfd) and maps it as the
    expander's, clapjack attaches it through /proc/PID/fd/N; the fd stays open until clapjack has it"""
    r = FakeRingRenderer()
    ring_engine.set_note_end_target(r, 2)
    fd, = r.made
    assert r.set == [(2, fd)]
    assert ring_engine.fake.commands[-1] == f"notes attach /proc/{os.getpid()}/fd/{fd}"
    assert ring_engine.note_ring["attached"] is False and fd_open(fd)
    os.write(ring_engine.fake.wfd, b"#NOTE> ring attached 1024\n")
    assert wait_for(lambda: ring_engine.note_ring["attached"] is True)
    assert wait_for(lambda: not fd_open(fd)) and "fd" not in ring_engine.note_ring
    assert ring_engine.note_end_counts["bad"] == 0
    # stats
    os.write(ring_engine.fake.wfd, b"#NOTE> ring stats attached=1 notes=4 late=0 resumed=0 exprs=9 mods=2 behind=0 "
                                   b"unknown=0 far=0 full=0 ignored=4\n")
    assert wait_for(lambda: ring_engine.note_ring_stats.get("exprs") == "9")
    assert ring_engine.note_ring_stats["mods"] == "2" and ring_engine.note_ring_stats["unknown"] == "0"
    # the same target again: nothing new
    ring_engine.set_note_end_target(r, 2)
    assert len(r.made) == 1


def test_no_expander_any_more_detaches_later(ring_engine):
    """The expander gone: clapjack detaches after the delay (the expander's last note offs are in the ring first);
    a new ring meanwhile isn't detached (its attach replaced the old one)"""
    r = FakeRingRenderer()
    ring_engine.set_note_end_target(r, 1)
    ring_engine.set_note_end_target(None, -1)
    assert ring_engine.note_ring is None and not fd_open(r.made[0]), "the fd goes at once"
    assert wait_for(lambda: "notes detach" in ring_engine.fake.commands)
    ring_engine.set_note_end_target(r, 1)
    ring_engine.set_note_end_target(r, 3)
    threading.Event().wait(0.15)
    assert ring_engine.fake.commands.count("notes detach") == 1
    assert [c for c in ring_engine.fake.commands if c.startswith("notes attach")][-1] == \
        f"notes attach /proc/{os.getpid()}/fd/{r.made[-1]}"
    ring_engine.set_note_end_target(None, -1)


def test_a_refused_ring_is_closed(ring_engine):
    r = FakeRingRenderer()
    ring_engine.set_note_end_target(r, 0)
    os.write(ring_engine.fake.wfd, b"#NOTE> ring error can't open /proc/1/fd/9: No such file or directory\n")
    assert wait_for(lambda: not fd_open(r.made[0]))
    assert ring_engine.note_end_counts["bad"] == 0


@pytest.mark.parametrize("supported, option", [(["midi"], True), (["clap"], False)])
def test_no_note_ring_without_clap_notes_or_the_option(engine, monkeypatch, supported, option):
    monkeypatch.setattr(zynthian_engine_clap, "_note_ring_option", option)
    engine.clap_notes = {"notes": {"inputs": 1, "supported": supported}}
    r = FakeRingRenderer()
    engine.set_note_end_target(r, 0)
    assert r.made == [] and not [c for c in engine.fake.commands if c.startswith("notes")]


def test_a_restart_passes_a_memfd_ring(ring_engine, monkeypatch):
    """clapjack (re)started while an expander plays it: a ring (a memfd) passed with --notes-fd, mapped as the
    expander's once clapjack said it attached (before its prompt); the option goes from the command again"""
    from zyngine.zynthian_engine_jalv import zynthian_engine_jalv_base
    monkeypatch.setattr(zynthian_engine_jalv_base, "timed_automation_prepare", lambda self: ())
    monkeypatch.setattr(zynthian_engine_jalv_base, "timed_automation_started", lambda self, output: None)
    r = FakeRingRenderer()
    ring_engine.note_end_target = (r, 3)
    fds = ring_engine.timed_automation_prepare()
    fd, = r.made
    assert fds == (fd,)
    i = ring_engine.command.index("--notes-fd")
    assert ring_engine.command[i + 1] == str(fd) and ring_engine.command[-1] == ring_engine.plugin_url
    ring_engine.timed_automation_started("#NOTE> ring attached 1024\n")
    assert r.set == [(3, fd)] and "--notes-fd" not in ring_engine.command
    assert ring_engine.note_ring["attached"] is True
    # (without the attach line: not mapped)
    r2 = FakeRingRenderer()
    ring_engine.note_end_target = (r2, 0)
    ring_engine.timed_automation_prepare()
    ring_engine.timed_automation_started("")
    assert r2.set == []


# --- Plugin GUI (docs/clap-engine.md "Plugin GUI") ---------------------------------------------

def until(cond):
    for _ in range(200):
        if cond():
            return True
        threading.Event().wait(0.01)
    return False


@pytest.fixture
def gui_session(monkeypatch):
    """A session that shows plugin windows (desktop/zynthian_desktop_env.sh); the signals sent"""
    monkeypatch.setenv("ZYNTHIAN_NATIVE_GUI", "1")
    monkeypatch.setenv("DISPLAY", ":0")
    sent = []
    from zyngine.zynthian_signal_manager import zynsigman
    monkeypatch.setattr(zynsigman, "send_queued", lambda s, ss, **kw: sent.append((s, ss, kw)))
    return sent


def gui_signals(sent, engine):
    from zyngine.zynthian_signal_manager import zynsigman
    return [kw["engine"] for s, ss, kw in sent
            if (s, ss) == (zynsigman.S_PROCESSOR, zynsigman.SS_PROCESSOR_NATIVE_GUI)] == [engine] * len(sent) \
        and len(sent)


def window_answer(cmd):
    """clapjack with a plugin window (an X display)"""
    if cmd == "ui show":
        return ["#GUI> shown"]
    if cmd == "ui hide":
        return ["#GUI> hidden"]
    return []


def qt_titles(engine):
    screen_mod = pytest.importorskip("zynqt.screens.processor_options")
    engine.options = {"replace": True}
    proc = types.SimpleNamespace(eng_code=engine.nickname, type=engine.type, name="Test", chain=None,
                                 preset_list=[], engine=engine, get_bank_list=lambda: [],
                                 is_bypassed=lambda: False, get_basepath=lambda: "1#Test")
    entries = []
    screen = types.SimpleNamespace(processor=proc, last_random={}, set_title=lambda t: None,
                                   set_entries=entries.extend)
    screen_mod.ProcessorOptions.fill(screen)
    return [e["title"] for e in entries]


def tk_titles(engine):
    from zyngui.zynthian_gui_processor_options import zynthian_gui_processor_options
    engine.custom_gui_fpath = None
    engine.options = {"replace": True}
    proc = types.SimpleNamespace(eng_code=engine.nickname, type=engine.type, name="Test", chain=None,
                                 engine=engine, controllers_dict={})
    screen = zynthian_gui_processor_options.__new__(zynthian_gui_processor_options)
    screen.processor = proc
    screen.last_random = {}
    screen.zyngui = types.SimpleNamespace(state_manager=types.SimpleNamespace())
    try:
        zynthian_gui_processor_options.fill_list(screen)
    except AttributeError:
        pass  # the base selector's part (no Tk here): the list is filled by then
    return [entry[2] for entry in screen.list_data]


def test_plugin_gui_offered_in_a_gui_session(engine, gui_session):
    assert engine.has_native_gui()
    assert "\u2610 Plugin GUI" in tk_titles(engine)
    assert "☐ Plugin GUI" in qt_titles(engine)


@pytest.mark.parametrize("env", [{}, {"ZYNTHIAN_NATIVE_GUI": "0", "DISPLAY": ":0"}, {"ZYNTHIAN_NATIVE_GUI": "1"}])
def test_no_plugin_gui_without_a_gui_session(engine, monkeypatch, env):
    for name in ("ZYNTHIAN_NATIVE_GUI", "DISPLAY"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert not engine.has_native_gui()
    engine.show_native_gui(True)
    assert "ui show" not in engine.fake.commands
    assert not any("Plugin GUI" in t for t in qt_titles(engine))
    assert not any("Plugin GUI" in t for t in tk_titles(engine))


X11 = {"x11": True, "x11_floating": False, "wayland": False, "wayland_floating": False}


@pytest.mark.parametrize("gui, offered", [
    (X11, True),                                                    # Surge XT, OB-Xf
    (dict(X11, x11=False, x11_floating=True), True),                # a floating window only
    (dict(X11, x11=True, x11_floating=True), True),                 # DPF's
    (dict(X11, x11=False, wayland=True, wayland_floating=True), False),  # Wayland only: clapjack shows X11
    (None, False),                                                  # no editor (Kars)
])
def test_plugin_gui_offered_by_describe(engine, gui_session, gui, offered):
    """--describe's "gui" (the notes entry) says whether the entry is there, and clapjack's Qt platform"""
    engine.clap_notes = {"notes": None, "per_note_params": 0, "gui": gui}
    engine.command_env = {"QT_QPA_PLATFORM": "wayland"}
    engine.setup_native_gui()
    assert engine.has_native_gui() is offered
    assert ("☐ Plugin GUI" in qt_titles(engine)) is offered
    assert ("\u2610 Plugin GUI" in tk_titles(engine)) is offered
    assert engine.command_env["QT_QPA_PLATFORM"] == ("xcb" if offered else "offscreen")


def test_plugin_gui_not_offered_before_a_describe(engine, gui_session):
    engine.clap_notes = None
    engine.command_env = {}
    engine.setup_native_gui()
    assert not engine.has_native_gui()


def test_plugin_gui_show_and_hide(engine, gui_session):
    engine.fake.answer = window_answer
    engine.show_native_gui()            # toggle: show
    assert engine.fake.commands[-1] == "ui show"
    assert until(lambda: engine.native_gui_shown)
    assert "☒ Plugin GUI" in qt_titles(engine)
    engine.show_native_gui()            # toggle: hide
    assert engine.fake.commands[-1] == "ui hide"
    assert until(lambda: not engine.native_gui_shown)
    engine.show_native_gui(False)       # already hidden: said again, no change
    assert engine.fake.commands[-1] == "ui hide"
    # one signal per change (show, hide); a "#GUI> shown" the reader gets only after the hide was assumed
    # flips the mark once more until its "#GUI> hidden" (seen once in a full suite run under load)
    assert gui_signals(gui_session, engine) in (2, 4)


def test_plugin_gui_closed_by_the_person(engine, gui_session):
    engine.fake.answer = window_answer
    engine.show_native_gui(True)
    assert until(lambda: engine.native_gui_shown)
    sent = len(gui_session)
    # The person closes the window: clapjack says so by itself
    os.write(engine.fake.wfd, b"#GUI> hidden\n")
    assert until(lambda: not engine.native_gui_shown)
    assert len(gui_session) == sent + 1
    assert "☐ Plugin GUI" in qt_titles(engine)
    # shown again on the next show
    engine.show_native_gui()
    assert engine.fake.commands[-1] == "ui show"
    assert until(lambda: engine.native_gui_shown)


def test_plugin_without_a_window_isnt_offered_any_more(engine, gui_session):
    """A plugin whose "gui" had an X11 window, but clapjack can't create it: the entry goes (logged)"""
    engine.fake.answer = lambda cmd: ["error: no plugin window: Plugin has no window here", "#GUI> hidden"] \
        if cmd == "ui show" else []
    engine.show_native_gui(True)
    assert until(lambda: not engine.has_native_gui())
    assert until(lambda: not engine.native_gui_shown)
    assert not any("Plugin GUI" in t for t in qt_titles(engine))
    assert gui_signals(gui_session, engine)


def test_other_window_errors_keep_the_option(engine, gui_session):
    engine.fake.answer = lambda cmd: ["error: no plugin window: can't open the X display", "#GUI> hidden"] \
        if cmd == "ui show" else []
    engine.show_native_gui(True)
    assert until(lambda: not engine.native_gui_shown)
    assert engine.has_native_gui()


def test_messages_name_clapjack(engine):
    """The shared base's messages name the host program (not "jalv")"""
    assert engine.program == "clapjack"
    engine.proc = types.SimpleNamespace(stdout=types.SimpleNamespace(readline=lambda: ""))
    with pytest.raises(EOFError, match="^clapjack ended before its prompt"):
        engine.proc_get_output()
