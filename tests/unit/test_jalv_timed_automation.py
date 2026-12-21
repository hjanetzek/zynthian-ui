"""Timed automation, the jalv engine's side (docs/modulation.md "Timed automation"): the area and
its --automation-fd argument, "#AUT> ready", packing records with the control index, the fallback
to stdin (no option, no libzyntpi, no ready line, ZYNTHIAN_MODULATION_TIMED=0), only "base N V" on
stdin for ring-automated controllers; for the modulation renderer (docs/zynmod.md "Phase 2"): the area's fd
kept, --automation-order and "#AUT> order PORT", base changes of renderer-driven controllers to the
renderer. Fakes for the area: no jalv, no libzyntpi."""

import struct
import sys
import types

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zynlibs.zyntpi import zyntpi

SET, RAMP = zyntpi.SET, zyntpi.RAMP
ASAP, LOG = zyntpi.ASAP, zyntpi.LOG
HOST, HOST_ASAP = zyntpi.SLOT_HOST, zyntpi.SLOT_HOST_ASAP

FLOAT = {"value_min": 0.0, "value_max": 1.0, "value": 0.5, "is_integer": False}


class FakeArea:
    """zyntpi.TpiArea stand-in: records what is written per slot"""

    def __init__(self, room=1000):
        self.written = {}
        self.claimed = set()
        self.freed = False
        self.fd_closed = False
        self.room = room

    def fd(self):
        return 42

    def close_fd(self):
        self.fd_closed = True

    def claim(self, slot):
        self.claimed.add(slot)
        return True

    def write(self, slot, data):
        n = min(len(data) // 32, self.room)
        self.room -= n
        self.written.setdefault(slot, []).extend(
            zyntpi.RECORD.unpack_from(data, i * 32) for i in range(n))
        return n

    def ring_stats(self, slot):
        return {}

    def free(self):
        self.freed = True


@pytest.fixture
def jalv():
    import zyngine.zynthian_engine_jalv  # noqa: F401
    mod_jalv = sys.modules["zyngine.zynthian_engine_jalv"]
    engine = mod_jalv.zynthian_engine_jalv.__new__(mod_jalv.zynthian_engine_jalv)
    engine.name = engine.jackname = "jalv-test"
    engine.command = ["jalv", "-n", "jalv-test", "urn:plugin"]
    engine.command_env = {}
    lines = []
    engine.proc = types.SimpleNamespace(stdin=types.SimpleNamespace(
        writelines=lambda ls: lines.extend("".join(ls).rstrip("\n").split("\n"))))
    engine.stdin_lines = lines
    z = Controller(engine, "cutoff", dict(FLOAT))
    z.graph_path = 3
    engine.lv2_zctrl_dict = {"cutoff": z}
    return mod_jalv, engine, z


def test_jalv_packs_records_with_the_control_index(jalv):
    mod_jalv, engine, z = jalv
    engine.tpi = area = FakeArea()
    assert engine.send_timed_values([(z, HOST, RAMP, 1000, 500, 0.75, LOG),
                                     (z, HOST_ASAP, SET, 0, 0, 0.5, ASAP)]) == []
    assert area.written[HOST] == [(1000, 0, RAMP, LOG, 3, 0.75, 500, 0)]
    assert area.written[HOST_ASAP] == [(0, 0, SET, ASAP, 3, 0.5, 0, 0)]
    assert z.ignore_engine_fb_modulated()
    assert engine.stdin_lines == []


def test_jalv_reports_records_that_did_not_fit(jalv):
    mod_jalv, engine, z = jalv
    other = Controller(engine, "res", dict(FLOAT))
    other.graph_path = 4
    engine.tpi = FakeArea(room=1)
    assert engine.send_timed_values([(z, HOST, SET, 1, 0, 0.1, 0), (other, HOST, SET, 1, 0, 0.2, 0)]) == [other]
    engine.tpi = None
    assert engine.send_timed_values([(z, HOST, SET, 1, 0, 0.1, 0)]) == [z]


def test_jalv_area_is_used_after_aut_ready(jalv, monkeypatch):
    mod_jalv, engine, z = jalv
    area = FakeArea()
    monkeypatch.setattr(mod_jalv.zyntpi, "TpiArea", lambda: area)
    monkeypatch.setattr(engine, "timed_automation_wanted", lambda: True)
    monkeypatch.setattr(engine, "jalv_automation_options", lambda: {"--automation-fd"})
    assert engine.timed_automation_prepare() == (42,)
    assert engine.command == ["jalv", "-n", "jalv-test", "--automation-fd", "42", "urn:plugin"]
    engine.timed_automation_started("JACK Name: x\n#AUT> ready v1 12\n")
    assert engine.tpi is area and engine.timed_automation_ready()
    # the fd stays open: the modulation renderer maps the area from it; no order port (older jalv)
    assert area.claimed == {HOST, HOST_ASAP} and not area.fd_closed
    assert engine.timed_automation_fd() == 42 and engine.timed_automation_order_port() is None
    assert engine.command == ["jalv", "-n", "jalv-test", "urn:plugin"]
    gen = engine.tpi_generation
    # A restart: a new area, a new generation; the old one freed
    area2 = FakeArea()
    monkeypatch.setattr(mod_jalv.zyntpi, "TpiArea", lambda: area2)
    engine.timed_automation_prepare()
    assert area.freed and engine.tpi is None
    engine.timed_automation_started("#AUT> ready v1 12\n")
    assert engine.tpi is area2 and engine.tpi_generation != gen
    engine.timed_automation_release()
    assert area2.freed and engine.timed_automation_fd() == -1


def test_jalv_order_port(jalv, monkeypatch):
    """A jalv with --automation-order: the option passed, its order port taken from "#AUT> order" """
    mod_jalv, engine, z = jalv
    area = FakeArea()
    monkeypatch.setattr(mod_jalv.zyntpi, "TpiArea", lambda: area)
    monkeypatch.setattr(engine, "timed_automation_wanted", lambda: True)
    monkeypatch.setattr(engine, "jalv_automation_options", lambda: {"--automation-fd", "--automation-order"})
    engine.timed_automation_prepare()
    assert engine.command == ["jalv", "-n", "jalv-test", "--automation-fd", "42", "--automation-order", "urn:plugin"]
    engine.timed_automation_started("#AUT> ready v1 12\n#AUT> order jalv-test:automation_in\n")
    assert engine.timed_automation_order_port() == "jalv-test:automation_in"
    assert engine.command == ["jalv", "-n", "jalv-test", "urn:plugin"]
    engine.timed_automation_release()
    assert engine.timed_automation_order_port() is None


def test_jalv_base_of_a_renderer_driven_controller_goes_to_the_renderer_and_jalvs_base(jalv):
    mod_jalv, engine, z = jalv

    class Owner:
        def __init__(self):
            self.bases = []
            self.owns = True

        def renderer_base_changed(self, zctrl):
            if self.owns:
                self.bases.append(zctrl.value)
            return self.owns

    z.mod_renderer = owner = Owner()
    z.set_value(0.7)
    # jalv's automation base (what its presets store), not a set the plugin would get for a block
    assert owner.bases == [0.7] and engine.stdin_lines == ["base 3 0.700000"]
    engine.stdin_lines.clear()
    owner.owns = False      # (not the renderer's any more)
    z.set_value(0.2)
    assert engine.stdin_lines == ["set 3 0.200000"]

@pytest.mark.parametrize("output", ["JACK Name: x\n", "#AUT> error not a TPI v1 area\n", "#AUT> ready v2 3\n", None])
def test_jalv_without_aut_ready_falls_back_to_stdin(jalv, monkeypatch, output):
    mod_jalv, engine, z = jalv
    area = FakeArea()
    monkeypatch.setattr(mod_jalv.zyntpi, "TpiArea", lambda: area)
    monkeypatch.setattr(engine, "timed_automation_wanted", lambda: True)
    engine.timed_automation_prepare()
    engine.timed_automation_started(output)
    assert engine.tpi is None and not engine.timed_automation_ready() and area.freed
    assert "--automation-fd" not in engine.command
    # stdin as before
    z.mod_offset = 0.25
    engine.send_controller_value(z)
    assert engine.stdin_lines == ["set 3 0.750000"]


def test_jalv_not_wanted_passes_nothing(jalv, monkeypatch):
    mod_jalv, engine, z = jalv
    monkeypatch.setattr(engine, "timed_automation_wanted", lambda: False)
    assert engine.timed_automation_prepare() == ()
    assert engine.command == ["jalv", "-n", "jalv-test", "urn:plugin"]


def test_jalv_timed_automation_switch_and_option_probe(jalv, monkeypatch):
    mod_jalv, engine, z = jalv
    monkeypatch.setattr(mod_jalv.zyntpi, "load_lib", lambda: object())
    help_text = {"text": "  -x   Exit if ...\n  --automation-fd FD\n"}
    monkeypatch.setattr(mod_jalv, "run", lambda *a, **k: types.SimpleNamespace(stdout=help_text["text"]))
    monkeypatch.setattr(mod_jalv.zynthian_engine_jalv_base, "jalv_automation_support", {})
    monkeypatch.delenv("ZYNTHIAN_MODULATION_TIMED", raising=False)
    assert engine.timed_automation_wanted()
    assert engine.jalv_automation_options() == {"--automation-fd"}
    monkeypatch.setattr(mod_jalv.zynthian_engine_jalv_base, "jalv_automation_support", {})
    help_text["text"] = "  --automation-fd FD\n  --automation-order\n"
    assert engine.jalv_automation_options() == {"--automation-fd", "--automation-order"}
    monkeypatch.setenv("ZYNTHIAN_MODULATION_TIMED", "0")
    assert not engine.timed_automation_wanted()
    monkeypatch.delenv("ZYNTHIAN_MODULATION_TIMED")
    # An older jalv (no option in -h)
    monkeypatch.setattr(mod_jalv.zynthian_engine_jalv_base, "jalv_automation_support", {})
    help_text["text"] = "  -x   Exit if ...\n"
    assert not engine.timed_automation_wanted()
    # No libzyntpi
    monkeypatch.setattr(mod_jalv.zynthian_engine_jalv_base, "jalv_automation_support", {"jalv": {"--automation-fd"}})
    monkeypatch.setattr(mod_jalv.zyntpi, "load_lib", lambda: None)
    assert not engine.timed_automation_wanted()


def test_jalv_sends_only_the_base_of_ring_automated_controllers(jalv):
    mod_jalv, engine, z = jalv
    engine.tpi = FakeArea()
    engine.tpi_generation = 5
    z.mod_offset = 0.1
    z.tpi_slot, z.tpi_gen = HOST, 5
    engine.send_controller_value(z)
    # The base, not the effective value (0.6) and not as a set: jalv's automation base
    assert engine.stdin_lines == ["base 3 0.500000"]
    z.set_value(0.25)
    assert engine.stdin_lines == ["base 3 0.500000", "base 3 0.250000"]
    assert engine.tpi.written == {}      # the next segment carries the base, not this
    engine.stdin_lines.clear()
    z.value = 0.5
    # Another area (restarted) or no longer modulated: stdin again
    z.tpi_gen = 4
    engine.send_controller_value(z)
    z.tpi_gen = 5
    z.mod_offset = None
    engine.send_controller_value(z)
    assert engine.stdin_lines == ["set 3 0.600000", "set 3 0.500000"]


def test_jalv_ring_targets(jalv):
    mod_jalv, engine, z = jalv
    assert engine.timed_target_ok(z)
    path = Controller(engine, "file", {"is_path": True, "value": ""})
    path.graph_path = 5
    assert not engine.timed_target_ok(path)
    unknown = Controller(engine, "noidx", dict(FLOAT))
    assert not engine.timed_target_ok(unknown)      # no control index from jalv yet
    cc = Controller(engine, "cc", dict(FLOAT, midi_cc=7))
    cc.graph_path = 6
    assert not engine.timed_target_ok(cc)
    engine.dyn_range_ctrls = {"cutoff": None}
    assert not engine.timed_target_ok(z)


def test_record_layout_matches_tpi_h():
    # tpi_event: t_us u64, t_frames u32, kind u16, flags u16, target u32, value f32, dur_us u32, tag u32
    assert zyntpi.RECORD.size == 32
    rec = zyntpi.pack(RAMP, 7, 0.5, t_us=2 ** 40, dur_us=10000, flags=LOG, t_frames=3, tag=9)
    assert struct.unpack("<QIHHIfII", rec) == (2 ** 40, 3, RAMP, LOG, 7, 0.5, 10000, 9)


def test_jalv_learns_the_control_indices_at_start(jalv, monkeypatch):
    """With a ring, jalv is asked for its controls at once: every control index is known (a controller
    that never changed can be a ring target), the answer's values don't touch the bases"""
    mod_jalv, engine, z = jalv
    z.graph_path = None
    z.value = 0.25
    engine.processors = []
    monkeypatch.setattr(mod_jalv.zyntpi, "TpiArea", lambda: FakeArea())
    monkeypatch.setattr(engine, "timed_automation_wanted", lambda: True)
    monkeypatch.setattr(engine, "jalv_automation_options", lambda: {"--automation-fd"})
    engine.timed_automation_prepare()
    engine.timed_automation_started("#AUT> ready v1 12\n")
    assert engine.stdin_lines == ["controls"]
    engine.proc_poll_parse_line("#CTR> 7#cutoff=0.900000")
    assert z.graph_path == 7 and z.value == 0.25
    engine.proc_poll_parse_line("bypass=0")
    engine.proc_poll_parse_line("#CTR> 7#cutoff=0.600000")     # a real echo again
    assert z.value == 0.6


def test_a_base_change_of_a_ticked_ring_target_goes_to_jalvs_base(jalv):
    """The Python timed path end to end: an LFO on a jalv controller through the ring; the user's
    base changes go to jalv as "base N V" (its presets store it), never as a set; before the
    automation and after the unbinding as usual"""
    from tests.unit.zm_helpers import lfo_source
    import zyngine.zynthian_modulation  # noqa: F401
    mod = sys.modules["zyngine.zynthian_modulation"]
    mod_jalv, engine, z = jalv
    engine.tpi = FakeArea()
    engine.tpi_generation = 7
    engine.dyn_range_ctrls = {}
    proc = types.SimpleNamespace(id=1, chain_id=1, controllers_dict={"cutoff": z})
    z.processor = proc
    world = types.SimpleNamespace(chain_manager=types.SimpleNamespace(processors={1: proc}))
    manager = mod.ModulationManager(world)
    manager._start = lambda: None
    z.set_value(0.4)
    assert engine.stdin_lines == ["set 3 0.400000"]     # not automated: a set
    engine.stdin_lines.clear()

    lfo_source(manager, "l", rate=1.0, t0=100.0)
    b = manager.add_binding("l", z, depth=0.3)
    manager.tick(100.1)
    assert z.tpi_slot == HOST and engine.tpi.written[HOST]
    # (nothing on stdin when the binding starts: jalv takes the base from the port)
    assert engine.stdin_lines == []
    z.set_value(0.6)                # the user, MIDI learn, a ZS3 recall, a snapshot
    assert engine.stdin_lines == ["base 3 0.600000"]
    manager.tick(100.11)
    assert engine.stdin_lines == ["base 3 0.600000"]

    manager.remove_binding(b)
    manager.tick(100.12)
    assert z.tpi_slot is None and z.mod_offset is None
    z.set_value(0.2)
    assert engine.stdin_lines == ["base 3 0.600000", "set 3 0.200000"]
