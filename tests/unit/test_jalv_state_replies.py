"""jalv engine: the replies of the state commands (zynthian_engine_jalv.state_cmd(), save_preset()).

A pending "save state" / "load state" ends only with a "#STA>" line for that command ("saved DIR",
"loaded FILE", "#STA> error save state: REASON", ...). jalv's "error: ..." lines (stderr, read with
stdout) belong to other commands: they are logged and never end the wait, nor turn the state
commands off. A failed "save preset" is "#STA> error save preset: REASON".

jalv is faked as a stream: its stdout is a pipe the engine's real reader thread
(proc_poll_thread_task()) reads; each command written to its stdin answers with lines in that pipe.
"""

import os
import sys
import threading
import types
from threading import Event, RLock

import pytest


def jalv_mod():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    return sys.modules["zyngine.zynthian_engine_jalv"]


class FakeJalv:
    """stdin: the engine's commands, answered by answer(cmd) -> lines; stdout: a pipe"""

    def __init__(self, answer):
        self.answer = answer
        self.commands = []
        rfd, self.wfd = os.pipe()
        self.stdout = os.fdopen(rfd, "r")
        self.stdin = self

    def writelines(self, lines):
        for chunk in lines:
            cmd = chunk.rstrip("\n")
            self.commands.append(cmd)
            out = "".join(line + "\n" for line in self.answer(cmd))
            if out:
                os.write(self.wfd, out.encode())

    def poll(self):
        return None

    def close(self):
        os.close(self.wfd)


@pytest.fixture
def engine(monkeypatch):
    """An engine reading a FakeJalv; set engine.fake.answer to script it"""
    cls = jalv_mod().zynthian_engine_jalv
    monkeypatch.setattr(cls, "STATE_CMD_TIMEOUT", 0.5)
    eng = cls.__new__(cls)
    eng.name = eng.jackname = eng.nickname = "jalv-test"
    eng.command = ["jalv", "-n", "jalv-test", "urn:test"]
    eng.plugin_url = "urn:test"
    eng.command_prompt = "> "
    eng.ctr_index_only_until = 0.0
    eng.proc_exit = False
    eng.restart_lock = RLock()
    eng.state_cmd_done = Event()
    eng.state_cmd_done.set()
    eng.state_cmd_result = None
    eng.state_cmd_pending = None
    eng.save_preset_failed = False
    eng.save_preset_uri = None
    eng.has_lv2_state = True
    eng.chain_manager = types.SimpleNamespace(reload_engine_preset_info=lambda nickname: None)
    eng.fake = FakeJalv(lambda cmd: [])
    eng.proc = eng.fake
    reader = threading.Thread(target=eng.proc_poll_thread_task, daemon=True)
    reader.start()
    yield eng
    eng.proc_exit = True
    eng.fake.close()
    reader.join(2)


def save_state_ok(cmd):
    """jalv's answer to "save state DIR" (a state.ttl written)"""
    d = cmd[len("save state "):]
    with open(os.path.join(d, "state.ttl"), "w") as fh:
        fh.write("<> a <http://lv2plug.in/ns/ext/presets#Preset> .\n")
    return [f"#STA> saved {d}"]


PROC = types.SimpleNamespace(get_basepath=lambda: "1#Test")


def test_save_state_success(engine):
    engine.fake.answer = lambda cmd: save_state_ok(cmd) if cmd.startswith("save state ") else []
    state = engine.get_plugin_state(PROC)
    assert state and "state.ttl" in state["files"]


def test_load_state_success(engine):
    engine.fake.answer = lambda cmd: [f"#STA> loaded {cmd[11:]}/state.ttl"]
    assert engine.set_plugin_state(PROC, {"plugin": "urn:test", "files": {"state.ttl": "x"}}) is True


def test_unrelated_error_during_pending_save_state(engine):
    # As jalv prints them: the error of a command sent with "save state" (stderr, unbuffered)
    # comes before the state's "#STA>" (stdout, flushed after the batch)
    def answer(cmd):
        if cmd.startswith("save state "):
            return ["error: invalid command (try `help')", "error: unknown control `x'",
                    *save_state_ok(cmd)]
        return []
    engine.fake.answer = answer
    state = engine.get_plugin_state(PROC)
    assert state and "state.ttl" in state["files"]
    # and the state commands stay on: the next save state is sent and answered
    assert engine.get_plugin_state(PROC)
    assert sum(c.startswith("save state ") for c in engine.fake.commands) == 2


def test_unrelated_error_alone_doesnt_end_the_wait(engine):
    # An older jalv (no "#STA> error ..."): its errors don't answer, the command times out
    engine.fake.answer = lambda cmd: ["error: invalid command (try `help')"]
    assert engine.state_cmd("save state /nonexistent") is None
    assert engine.state_cmd_done.is_set() and engine.state_cmd_pending is None
    # not turned off: asked again
    assert engine.state_cmd("save state /nonexistent") is None
    assert len(engine.fake.commands) == 2


def test_save_state_error(engine):
    engine.fake.answer = lambda cmd: [f"#STA> error save state: can't save to {cmd[11:]}"]
    assert engine.get_plugin_state(PROC) is None
    assert engine.state_cmd("save state /x").startswith("error save state: ")
    # a failure doesn't turn the commands off
    assert engine.get_plugin_state(PROC) is None
    assert sum(c.startswith("save state ") for c in engine.fake.commands) == 3


def test_load_state_error(engine):
    engine.fake.answer = lambda cmd: [f"#STA> error load state: can't load {cmd[11:]}/state.ttl"]
    assert engine.set_plugin_state(PROC, {"plugin": "urn:test", "files": {"state.ttl": "x"}}) is False


def test_reply_of_another_command_doesnt_answer(engine):
    # A late "loaded" (an earlier load that timed out) or a save preset's error while a save state
    # waits: not its reply
    def answer(cmd):
        return ["#STA> loaded /tmp/old/state.ttl", "#STA> error load state: can't load /y",
                "#STA> error save preset: can't save /z.ttl"]
    engine.fake.answer = answer
    assert engine.state_cmd("save state /x") is None


def test_save_preset_error_ends_the_wait(engine):
    engine.fake.answer = lambda cmd: ["#STA> error save preset: can't save /p/x.ttl"]
    assert engine.save_preset(None, "x") is None
    assert engine.save_preset_failed is True
    assert engine.fake.commands == ["save preset x"]


def test_save_preset_success(engine):
    engine.fake.answer = lambda cmd: ["error: unknown control `x'", "#PRS> file:///p/x.ttl (x)"]
    assert engine.save_preset(None, "x") == "file:///p/x.ttl"


def test_state_reply_command():
    f = jalv_mod().zynthian_engine_jalv.state_reply_command
    assert f("saved /a b") == "save state"
    assert f("loaded /a/state.ttl") == "load state"
    assert f("error save state: can't save to /a") == "save state"
    assert f("error load state: can't load /a: b") == "load state"
    assert f("error save preset: can't save /p") == "save preset"
    assert f("error saving state to /a") is None  # the old format: no reply of a command
    assert f("bogus") is None
