"""jalv engine: value followers (zynthian_engine_jalv, "Dynamic range"): a control input <sym> with a <sym>_val
output and no <sym>_set trigger follows the plugin's value, its sends go to <sym> itself (with an edge when the port
already holds the value), the echo of a write is not taken as the value; optional <sym>_min / <sym>_max set the
range. The dynamic range with <sym>_set is unchanged."""

import sys
import time
import types

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller


class StdinRecorder:
    def __init__(self):
        self.lines = []

    def writelines(self, lines):
        for chunk in lines:
            self.lines.extend(chunk.rstrip("\n").split("\n"))


def jalv():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    return sys.modules["zyngine.zynthian_engine_jalv"]


def make_engine(ctrls, outputs):
    j = jalv()
    engine = j.zynthian_engine_jalv.__new__(j.zynthian_engine_jalv)
    engine.proc = types.SimpleNamespace(stdin=StdinRecorder())
    engine.name = engine.jackname = engine.nickname = "jalv-test"
    engine.command = ["jalv", "-n", "jalv-test", "urn:test"]
    engine.lv2_monitors_dict = {}
    engine.lv2_zctrl_dict = {}
    for i, (sym, opts) in enumerate(ctrls):
        z = Controller(engine, sym, opts)
        z.graph_path = i + 10
        engine.lv2_zctrl_dict[sym] = z
    engine.get_lv2_control_outputs = lambda: list(outputs)
    engine.get_trigger_hold = lambda: 0.001
    engine.dyn_range_find()
    return engine


def wait_sent(engine, n, timeout=2.0):
    t0 = time.monotonic()
    while len(engine.proc.stdin.lines) < n and time.monotonic() - t0 < timeout:
        time.sleep(0.005)
    time.sleep(0.02)   # (nothing more after)
    return engine.proc.stdin.lines


def mon(engine, sym, val):
    engine.proc_parse_mon_value(f"1#{sym}={val:f}")


INT = {"value_min": 0, "value_max": 127, "value": 64, "value_default": 64, "is_integer": True}


@pytest.fixture
def engine():
    return make_engine([("cut", dict(INT)), ("res", dict(INT)), ("eng", dict(INT, value_min=-64, value=0,
                                                                             value_default=0)),
                        ("wave", dict(INT)), ("wave_set", dict(INT, value_min=-1, value=-1, value_default=-1,
                                                               is_trigger=True))],
                       ["cut_val", "eng_val", "eng_min", "eng_max", "wave_val", "wave_min", "wave_max", "level"])


def test_found_by_their_val_output(engine):
    assert engine.dyn_range_ctrls["cut"] is None and engine.dyn_range_ctrls["eng"] is None
    assert "res" not in engine.dyn_range_ctrls                      # no res_val: an ordinary control
    assert engine.dyn_range_ctrls["wave"] is engine.lv2_zctrl_dict["wave_set"]   # a dynamic range as before
    engine.dyn_range_command()
    assert "-p" in engine.command                                   # jalv prints the outputs


def test_follows_the_plugins_value_without_sending(engine):
    cut = engine.lv2_zctrl_dict["cut"]
    fb = []
    cut.send_feedback = lambda *a, **k: fb.append(cut.value)
    mon(engine, "cut_val", 90)
    assert cut.value == 90 and not cut.engine_range
    assert engine.proc.stdin.lines == []                            # nothing written back
    assert fb == [90]                                               # MIDI feedback follows
    assert cut.get_state()["value"] == 90                           # a snapshot keeps the followed value


def test_send_writes_the_port_itself(engine):
    cut = engine.lv2_zctrl_dict["cut"]
    cut.set_value(70)
    assert wait_sent(engine, 1) == ["set 10 70.000000"]
    assert cut.follow_port == 70


def test_a_value_the_port_holds_already_gets_an_edge(engine):
    cut = engine.lv2_zctrl_dict["cut"]
    # the port holds 64 (its default); the plugin's own change moves the value to 90
    mon(engine, "cut_val", 90)
    cut.set_value(64)                                               # back to what the port holds
    assert wait_sent(engine, 2) == ["set 10 90.000000", "set 10 64.000000"]
    engine.proc.stdin.lines.clear()
    mon(engine, "cut_val", 64)
    cut.set_value(65)                                               # a new value: written once
    assert wait_sent(engine, 1) == ["set 10 65.000000"]


def test_echo_of_a_write_is_not_the_value(engine):
    cut = engine.lv2_zctrl_dict["cut"]
    mon(engine, "cut_val", 90)
    engine.proc_parse_ctrl_value("10#cut=12.000000")                # e.g. the edge's first write
    assert cut.value == 90


def test_hold_after_a_send_until_the_plugin_takes_it(engine):
    cut = engine.lv2_zctrl_dict["cut"]
    cut.set_value(100)
    wait_sent(engine, 1)
    mon(engine, "cut_val", 64)                                      # a late report of the value before: held
    assert cut.value == 100
    mon(engine, "cut_val", 100)                                     # taken: the hold ends
    mon(engine, "cut_val", 30)                                      # the plugin's own change shows at once
    assert cut.value == 30


def test_min_max_set_the_range(engine):
    eng = engine.lv2_zctrl_dict["eng"]
    mon(engine, "eng_val", 3)                                       # no range yet: the port's
    assert eng.value == 3 and (eng.value_min, eng.value_max) == (-64, 127)
    mon(engine, "eng_min", 0)
    mon(engine, "eng_max", 6)
    assert eng.engine_range and (eng.value_min, eng.value_max) == (0, 6) and eng.value == 3
    assert not eng.is_trigger
    eng.set_value(5)
    assert wait_sent(engine, 1) == ["set 12 5.000000"]              # still the port itself, no trigger
    mon(engine, "eng_max", 0)                                       # min == max: the range stays
    assert (eng.value_min, eng.value_max) == (0, 6) and not eng.is_trigger


def test_dynamic_range_with_a_set_trigger_unchanged(engine):
    wave = engine.lv2_zctrl_dict["wave"]
    mon(engine, "wave_min", 0)
    mon(engine, "wave_max", 4)
    mon(engine, "wave_val", 2)
    assert wave.engine_range and wave.value == 2
    wave.set_value(3)
    # through the trigger: the value, then its rest
    assert wait_sent(engine, 2) == ["set 14 3.000000", "set 14 -1.000000"]
