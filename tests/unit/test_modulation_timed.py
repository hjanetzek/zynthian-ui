"""Timed automation (docs/modulation.md "Timed automation"): the modulation tick's records for
engines with a ring (jalv --automation-fd, tpi.h): segments, holds, ASAP sources, release,
discrete and log targets, fallback to stdin, full rings, restarts. A fake engine, no jalv."""

import sys
import types

import pytest

from zyngine.zynthian_controller import zynthian_controller as Controller
from zynlibs.zyntpi import zyntpi
from tests.unit.zm_helpers import lfo_source

SET, RAMP, RELEASE = zyntpi.SET, zyntpi.RAMP, zyntpi.RELEASE
ASAP, LOG = zyntpi.ASAP, zyntpi.LOG
HOST, HOST_ASAP = zyntpi.SLOT_HOST, zyntpi.SLOT_HOST_ASAP


def mod():
    import zyngine.zynthian_modulation  # noqa: F401
    return sys.modules["zyngine.zynthian_modulation"]


class TimedEngine:
    """An engine with a ring: records what send_timed_values gets; stdin-path sends too"""

    supports_modulation = True
    supports_timed_automation = True
    modulation_max_sends_per_tick = 8
    modulation_max_timed_per_tick = 256
    name = "timed"

    def __init__(self):
        self.ready = True
        self.tpi_generation = 1
        self.records = []           # (symbol, slot, kind, t_us, dur_us, value, flags)
        self.batches = []
        self.stdin = []             # send_modulated_values (the fallback)
        self.full = False

    def zctrl_supports_modulation(self, zctrl):
        return True

    def timed_automation_ready(self):
        return self.ready

    def timed_target_ok(self, zctrl):
        return not zctrl.is_path

    def send_timed_values(self, entries):
        if self.full:
            return [e[0] for e in entries]
        self.batches.append(len(entries))
        self.records.extend((z.symbol, *rest) for z, *rest in entries)
        return []

    def send_controller_value(self, zctrl):
        self.stdin.append((zctrl.symbol, zctrl.get_send_value()))

    def send_modulated_values(self, zctrls):
        for z in zctrls:
            self.stdin.append((z.symbol, z.get_send_value()))

    def take(self):
        r, self.records = self.records, []
        return r


class World:
    def __init__(self):
        self.chain_manager = types.SimpleNamespace(processors={})

    def add(self, proc_id, engine, **zctrls):
        proc = types.SimpleNamespace(id=proc_id, chain_id=1, controllers_dict={})
        for symbol, options in zctrls.items():
            z = Controller(engine, symbol, dict(options))
            z.processor = proc
            proc.controllers_dict[symbol] = z
        self.chain_manager.processors[proc_id] = proc
        return proc


FLOAT = {"value_min": 0.0, "value_max": 1.0, "value": 0.5, "is_integer": False}


@pytest.fixture
def world():
    return World()


@pytest.fixture
def manager(world):
    m = mod().ModulationManager(world)
    m._start = lambda: None
    return m


class Clock:
    """Ticks at the manager's period, from t = 100 s"""

    def __init__(self, m):
        self.t = 100.0
        self.period = 1.0 / m.tick_rate

    def tick(self, m):
        m.tick(self.t)
        self.t += self.period


def us(t):
    return int(t * 1e6)


def lead_us(t):
    return int((t + mod().TIMED_LEAD) * 1e6)


def fixed(m, sid, value, bipolar=True):
    s = mod().ModulationSource(sid, bipolar=bipolar)
    s.push(value)
    m.register_source(s)
    return s


class FakeTimedSource:
    """A source with value_at() (like SampledSource): value = t in seconds"""

    kind = "external"
    stored = False
    computed = False
    timed = True
    bipolar = True
    bound = False
    on_bound = None

    def __init__(self, sid):
        self.id = sid
        self.name = sid
        self.owner = None
        self.reads = []

    def value_at(self, t_us):
        self.reads.append(t_us)
        return (t_us / 1e6) % 1.0 - 0.5

    def get_value(self, now):
        raise AssertionError("a timed source is read with value_at()")

    def get_state(self):
        return None

    def get_info(self):
        return {"id": self.id}


def lfo_at(m, sid, t0, rate=1.0, shape="sine"):
    return lfo_source(m, sid, rate=rate, shape=shape, t0=t0)


# ---------------------------------------------------------------------------
# Segments
# ---------------------------------------------------------------------------

def test_lfo_target_gets_continuous_ramp_segments_computed_ahead(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    clock = Clock(manager)
    lfo = lfo_at(manager, "l", clock.t, rate=2.0)
    manager.add_binding("l", z, depth=0.4)
    period = us(clock.period)

    t1 = clock.t
    clock.tick(manager)
    (rec,) = e.take()
    sym, slot, kind, t_us, dur_us, value, flags = rec
    assert (sym, slot, kind) == ("cutoff", HOST, RAMP)
    # Ends at tick time + lead, with the LFO's value at that time; the first one tick long
    assert t_us + dur_us == lead_us(t1)
    assert dur_us == period
    assert value == pytest.approx(z.get_modulated_value(0.4 * lfo.get_value(t1 + mod().TIMED_LEAD)))
    assert flags == 0
    assert e.stdin == []

    # The next segments start where the previous ended
    end = t_us + dur_us
    for _ in range(5):
        t = clock.t
        clock.tick(manager)
        (rec,) = e.take()
        assert rec[2] == RAMP and rec[3] == end and rec[3] + rec[4] == lead_us(t)
        end = rec[3] + rec[4]
    # The base stays the base
    assert z.value == 0.5
    assert manager.stats["timed"] == 6


def test_unchanged_value_holds_and_the_next_ramp_starts_at_the_last_tick(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    clock = Clock(manager)
    lfo = lfo_at(manager, "l", clock.t, rate=0.0)   # rate 0: constant
    manager.add_binding("l", z, depth=0.5)
    clock.tick(manager)
    assert len(e.take()) == 1
    for _ in range(4):
        clock.tick(manager)
    assert e.take() == []       # held: nothing new
    lfo.model.phase = 0.25      # sine at 0.25: a new value
    t = clock.t
    clock.tick(manager)
    (rec,) = e.take()
    # From the previous tick's time (the value held until then), one tick long
    assert rec[3] == lead_us(t - clock.period) and rec[3] + rec[4] == lead_us(t)


def test_cc_source_goes_asap_on_its_own_ring(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    src = fixed(manager, "cc", 0.5, bipolar=False)
    manager.add_binding("cc", z, depth=0.2)
    manager.tick(100.0)
    (rec,) = e.take()
    assert rec[1:3] == (HOST_ASAP, SET) and rec[6] == ASAP
    assert rec[5] == pytest.approx(0.6)
    src.push(1.0)
    manager.tick(100.01)
    (rec,) = e.take()
    assert rec[1] == HOST_ASAP and rec[5] == pytest.approx(0.7)


def test_a_target_with_an_untimed_source_goes_asap(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lfo_at(manager, "l", 100.0)
    fixed(manager, "cc", 0.0)
    manager.add_binding("l", z, depth=0.2)
    manager.add_binding("cc", z, depth=0.2)
    manager.tick(100.1)
    (rec,) = e.take()
    assert rec[1] == HOST_ASAP and rec[6] == ASAP


def test_timed_source_is_read_in_the_past_and_played_after_the_lead(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    src = FakeTimedSource("lane")
    manager.register_source(src)
    manager.add_binding("lane", z, depth=0.5)
    manager.tick(200.25)
    assert src.reads == [us(200.25 - mod().SAMPLE_DELAY)]
    (rec,) = e.take()
    assert rec[1:3] == (HOST, RAMP) and rec[3] + rec[4] == lead_us(200.25)
    assert rec[5] == pytest.approx(z.get_modulated_value(0.5 * ((200.25 - 0.02) % 1.0 - 0.5)))


def test_unbinding_sets_the_base_after_the_segments_and_releases(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    clock = Clock(manager)
    lfo_at(manager, "l", clock.t)
    b = manager.add_binding("l", z, depth=0.4)
    for _ in range(3):
        clock.tick(manager)
    e.take()
    manager.remove_binding(b)
    t = clock.t
    clock.tick(manager)
    recs = e.take()
    assert [(r[1], r[2]) for r in recs] == [(HOST, SET), (HOST, RELEASE)]
    assert recs[0][3] == recs[1][3] == lead_us(t)
    assert recs[0][5] == 0.5
    assert z.tpi_slot is None and z.mod_offset is None
    assert e.stdin == []
    assert manager.stats["released"] == 1


def test_unbinding_an_asap_target_releases_asap(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    fixed(manager, "cc", 0.5)
    b = manager.add_binding("cc", z, depth=0.4)
    manager.tick(100.0)
    e.take()
    manager.remove_binding(b)
    manager.tick(100.01)
    assert [(r[1], r[2], r[6]) for r in e.take()] == [(HOST_ASAP, SET, ASAP), (HOST_ASAP, RELEASE, ASAP)]


def test_discrete_and_integer_targets_get_steps(world, manager):
    e = TimedEngine()
    p = world.add(1, e, steps={"value_min": 0, "value_max": 10, "value": 5},
                  sw={"labels": ["off", "on"], "ticks": [0, 1], "value": 0})
    lfo_at(manager, "l", 100.0, rate=0.0, shape="square")
    manager.add_binding("l", p.controllers_dict["steps"], depth=0.3)
    manager.add_binding("l", p.controllers_dict["sw"], depth=1.0)
    manager.tick(100.0)
    recs = {r[0]: r for r in e.take()}
    assert recs["steps"][2] == SET and recs["steps"][5] == 8
    assert recs["sw"][2] == SET and recs["sw"][5] == 1


def test_logarithmic_targets_ramp_geometrically(world, manager):
    e = TimedEngine()
    z = world.add(1, e, freq={"value_min": 20.0, "value_max": 20000.0, "value": 1000.0,
                              "is_integer": False, "is_logarithmic": True}).controllers_dict["freq"]
    lfo_at(manager, "l", 100.0)
    manager.add_binding("l", z, depth=0.3)
    manager.tick(100.1)
    (rec,) = e.take()
    assert rec[2] == RAMP and rec[6] == LOG


def test_base_change_while_automated_goes_with_the_next_segment(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lfo_at(manager, "l", 100.0, rate=0.0)
    manager.add_binding("l", z, depth=0.2)
    manager.tick(100.0)
    e.take()
    z.value = 0.25      # the base, as set_value() would (the engine skips its stdin send)
    manager.tick(100.01)
    (rec,) = e.take()
    assert rec[5] == pytest.approx(z.get_modulated_value(z.mod_offset))


def test_engine_without_a_ring_keeps_the_stdin_path(world, manager):
    e = TimedEngine()
    e.ready = False
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lfo = lfo_at(manager, "l", 100.0)
    manager.add_binding("l", z, depth=0.4)
    manager.tick(100.1)
    assert e.records == []
    # The LFO read now, not ahead
    assert e.stdin == [("cutoff", pytest.approx(z.get_modulated_value(0.4 * lfo.get_value(100.1))))]


def test_engine_losing_its_ring_falls_back_to_stdin(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lfo_at(manager, "l", 100.0)
    manager.add_binding("l", z, depth=0.4)
    manager.tick(100.0)
    assert e.take()
    e.ready = False
    manager.tick(100.05)
    assert e.records == [] and len(e.stdin) == 1
    assert z.tpi_slot is None


def test_full_ring_retries_the_next_tick(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lfo_at(manager, "l", 100.0, rate=0.0)
    manager.get_source("l").model.phase = 0.1
    manager.add_binding("l", z, depth=0.4)
    e.full = True
    manager.tick(100.0)
    assert manager.stats["timed_unsent"] == 1 and getattr(z, "tpi_slot", None) is None
    e.full = False
    manager.tick(100.01)
    (rec,) = e.take()
    assert rec[2] == RAMP


def test_restarted_engine_starts_fresh_segments(world, manager):
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    clock = Clock(manager)
    lfo_at(manager, "l", clock.t)
    manager.add_binding("l", z, depth=0.4)
    clock.tick(manager)
    clock.tick(manager)
    e.take()
    e.tpi_generation = 2    # a new area
    t = clock.t
    clock.tick(manager)
    (rec,) = e.take()
    assert rec[4] == us(clock.period) and rec[3] + rec[4] == lead_us(t)


def test_random_lfo_has_one_value_per_cycle_read_ahead_or_now():
    t0 = 50.0
    lfo = lfo_source(None, "r", rate=1.0, shape="random", t0=t0, seed=7)
    ahead = lfo.get_value(t0 + 1.5)
    now = lfo.get_value(t0 + 0.5)
    assert lfo.get_value(t0 + 1.2) == ahead
    assert lfo.get_value(t0 + 0.9) == now
    assert ahead != now


# ---------------------------------------------------------------------------
# An Anton lane (SampledSource, its samples timestamped) through the ring and without it
# ---------------------------------------------------------------------------

def lane_ramp(manager, sid, t0, t1, v0, v1, step=0.005):
    """A SampledSource with a straight line from (t0, v0) to (t1, v1), a sample every step s
    (an Anton lane at the reader's 200/s)"""
    src = mod().SampledSource(sid)
    manager.register_source(src)
    n = int(round((t1 - t0) / step))
    src.push_samples([(us(t0 + i * step), v0 + (v1 - v0) * i / n) for i in range(n + 1)])
    return src


def test_an_anton_lane_goes_through_the_ring_on_its_curve(world, manager):
    # each tick: a RAMP from the last segment's end to the lane's value at now - SAMPLE_DELAY,
    # ending at now + TIMED_LEAD: the curve at the plugin is the lane's, SAMPLE_DELAY + TIMED_LEAD
    # late, whatever the tick's jitter
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lane_ramp(manager, "lane", 99.9, 100.2, -1.0, 1.0)      # slope 2/0.3 per s
    manager.add_binding("lane", z, depth=0.5)
    delay = mod().SAMPLE_DELAY + mod().TIMED_LEAD
    ticks = [100.0, 100.0103, 100.0198, 100.031]          # a jittery tick
    for t in ticks:
        manager.tick(t)
    recs = e.take()
    assert [r[1:3] for r in recs] == [(HOST, RAMP)] * 4 and not e.stdin
    ends = [r[3] + r[4] for r in recs]
    assert ends == [lead_us(t) for t in ticks]
    for r, t in zip(recs, ticks):
        lane_value = -1.0 + 2.0 * (t - mod().SAMPLE_DELAY - 99.9) / 0.3
        assert r[5] == pytest.approx(z.get_modulated_value(0.5 * lane_value), abs=1e-6)
        # the value at the segment's end is the lane's value delay before it
        assert (r[3] + r[4]) / 1e6 - delay == pytest.approx(t - mod().SAMPLE_DELAY)
    # contiguous segments: each starts where the last ended
    assert [r[3] for r in recs[1:]] == ends[:-1]


def test_an_anton_lane_without_a_ring_goes_by_stdin(world, manager):
    # the fallback (no ring: ZYNTHIAN_MODULATION_TIMED=0, an older jalv): the same value at now -
    # SAMPLE_DELAY, sent at the tick through send_modulated_values
    e = TimedEngine()
    e.ready = False
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    lane_ramp(manager, "lane", 99.9, 100.2, -1.0, 1.0)
    manager.add_binding("lane", z, depth=0.5)
    manager.tick(100.0)
    lane_value = -1.0 + 2.0 * (100.0 - mod().SAMPLE_DELAY - 99.9) / 0.3
    assert not e.records and e.stdin == [("cutoff", pytest.approx(z.get_modulated_value(0.5 * lane_value)))]


def test_a_lane_restart_holds_then_follows_the_new_curve_in_the_ring(world, manager):
    # lost samples (ANTON_LANE_LOST: restart): no segment interpolates across the gap
    e = TimedEngine()
    z = world.add(1, e, cutoff=FLOAT).controllers_dict["cutoff"]
    src = lane_ramp(manager, "lane", 99.9, 100.0, 0.0, 0.0)
    manager.add_binding("lane", z, depth=0.5)
    manager.tick(100.0)
    e.take()
    src.restart()
    src.push_samples([(us(99.99), 1.0), (us(99.995), 1.0)])     # after the gap: 1.0
    manager.tick(100.01)
    (rec,) = e.take()
    assert rec[5] == pytest.approx(z.get_modulated_value(0.5))  # the new curve's value, not a mix


def test_the_lead_covers_the_engines_period(monkeypatch):
    """A record must be in the ring before the cycle holding its time starts: the lead is TIMED_LEAD, or one
    period plus a tick when that's longer (256 frames at 48 kHz: 15.3 ms, 512: 20.7 ms)"""
    import types
    m = mod()
    for frames, want in ((128, m.TIMED_LEAD), (256, 256 / 48000 + 0.01), (512, 512 / 48000 + 0.01), (1024, 1024 / 48000 + 0.01)):
        monkeypatch.setattr(m, "_autoconnect", types.SimpleNamespace(get_jackd_blocksize=lambda f=frames: f,
                                                                     get_jackd_samplerate=lambda: 48000))
        assert m.timed_lead() == pytest.approx(want)
    monkeypatch.setattr(m, "_autoconnect", types.SimpleNamespace(get_jackd_blocksize=lambda: None,
                                                                 get_jackd_samplerate=lambda: 48000))
    assert m.timed_lead() == m.TIMED_LEAD                          # (no JACK client: the fixed lead)
