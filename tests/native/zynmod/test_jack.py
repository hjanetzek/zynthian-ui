"""zynmod on the session's dummy jackd: its ports (CV metadata, registered and removed with the
slots), the graph order (a CV source => zynmod => a recorder: the renderer's output at a frame is
the source's value at that same frame, 0 frames of latency, bit exact for an identity binding), depth
and curve applied per sample, the RT safety of the callback (no allocation, LD_PRELOAD counter)."""

import ctypes
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import jack
import numpy as np
import pytest

from tests.jacktest import FreewheelRunner, TestClient
from tests.native.zynmod.conftest import linear_map
from zynlibs.zynmod import zynmod

pytestmark = [pytest.mark.native, pytest.mark.jack]

HERE = Path(__file__).resolve().parent
UI = HERE.parents[2]
FULL = float(1 << 24)


class FrameSource(TestClient):
    """A CV output whose value at each frame is the frame time mod 2^24 (exact in float32)"""

    def __init__(self, server, name="zyntest_cv_src"):
        super().__init__(server, name)
        self.port = self.client.outports.register("cv")

    def process(self, frame, nframes):
        buf = np.frombuffer(self.port.get_buffer(), dtype=np.float32)
        buf[:] = (np.arange(frame, frame + nframes, dtype=np.int64) % (1 << 24)).astype(np.float32)


class CvRecorder(TestClient):
    """Records its inputs per cycle while recording"""

    def __init__(self, server, names, name="zyntest_cv_rec"):
        super().__init__(server, name)
        self.ports = {n: self.client.inports.register(n) for n in names}
        self.lock = threading.Lock()
        self.cycles = []
        self.recording = False

    def process(self, frame, nframes):
        if not self.recording:
            return
        with self.lock:
            self.cycles.append((frame, {n: np.frombuffer(p.get_buffer(), dtype=np.float32).copy()
                                        for n, p in self.ports.items()}))

    def take(self):
        with self.lock:
            cycles, self.cycles = self.cycles, []
        return cycles


@pytest.fixture
def rig(zmlib, jack_server):
    r = zynmod.Renderer(zmlib)
    assert r.start("zynmod_test")
    src = FrameSource(jack_server)
    rec = CvRecorder(jack_server, ("direct", "mod"))
    runner = FreewheelRunner(jack_server, "zyntest_zynmod_runner")
    for c in (src, rec, runner):
        c.activate()
    yield r, src, rec, runner
    for c in (runner, rec, src):
        c.close()
    r.stop()


def connect_identity(r, src, rec, depth=1.0, curve="linear"):
    s = r.add_cv_source(zynmod.make_range(0.0, FULL))
    t = r.add_cv_target(linear_map(0.0, FULL), 0.0)
    b = r.add_binding(s, t, depth, curve)
    assert min(s, t, b) >= 0
    assert r.commit(500) == 0
    src.client.connect(src.port, r.source_port(s))
    rec.client.connect(r.target_port(t), rec.ports["mod"])
    rec.client.connect(src.port, rec.ports["direct"])
    return s, t, b


def record(rec, runner, frames):
    rec.take()
    rec.recording = True
    runner.run(frames)
    rec.recording = False
    return rec.take()


def test_ports_carry_cv_metadata_and_go_with_their_slots(rig):
    r, src, rec, runner = rig
    s = r.add_cv_source(zynmod.make_range())
    t = r.add_cv_target(linear_map(-1, 1), 0.0)
    names = {p.name for p in src.client.get_ports("zynmod_test:")}
    assert names == {"zynmod_test:cv_in_0", "zynmod_test:cv_out_0"} and r.source_port(s) == "zynmod_test:cv_in_0"
    port = src.client.get_port_by_name(r.target_port(t))
    assert port.is_audio and port.is_output
    assert jack.get_property(port.uuid, "http://jackaudio.org/metadata/signal-type")[0] == b"CV"
    r.remove_source(s)
    r.remove_target(t)
    assert r.commit(500) == 0
    r.gc()
    assert not src.client.get_ports("zynmod_test:")


def test_latency_is_zero_frames_and_identity_bit_exact(rig, jack_server):
    r, src, rec, runner = rig
    connect_identity(r, src, rec)
    runner.run(jack_server.period * 4)      # connections settled
    cycles = record(rec, runner, jack_server.period * 200)
    assert len(cycles) >= 200
    for frame, bufs in cycles:
        expected = (np.arange(frame, frame + len(bufs["direct"])) % (1 << 24)).astype(np.float32)
        assert np.array_equal(bufs["direct"], expected)
        # the renderer's output in the same cycle is the source's: no period of delay
        assert np.array_equal(bufs["mod"], bufs["direct"]), frame
    st = r.stats()
    assert st["cycles"] >= 200 and st["cb_ns_max"] > 0


def test_depth_and_curve_per_sample(rig, jack_server):
    r, src, rec, runner = rig
    s, t, b = connect_identity(r, src, rec, depth=0.5, curve="exp")
    runner.run(jack_server.period * 4)
    rng = zynmod.make_range(0.0, FULL)
    zmap = linear_map(0.0, FULL)
    for frame, bufs in record(rec, runner, jack_server.period * 20)[:5]:
        for i in range(0, len(bufs["direct"]), 17):
            x = float(bufs["direct"][i])
            expected = zynmod.evaluate(r.lib, zmap, 0.0, [(x, rng, 0.5, "exp", "modulate", 0.0, 1.0)])
            assert bufs["mod"][i] == np.float32(expected)
    # the depth's fast path: from the next cycle on
    r.set_depth(b, 0.0)
    runner.run(jack_server.period * 2)
    for frame, bufs in record(rec, runner, jack_server.period * 4):
        assert np.all(bufs["mod"] == 0)


RT_CHILD = r"""
import ctypes, json, os, sys, time
sys.path.insert(0, os.environ["ZYN_UI"])
from zynlibs.zynmod import zynmod
lib = zynmod.bind_lib(ctypes.CDLL(os.environ["ZYN_LIB"]))
shim = ctypes.CDLL(os.environ["RTCHECK"])
for f in ("rtcheck_allocs", "rtcheck_frees", "rtcheck_probes"):
    getattr(shim, f).restype = ctypes.c_ulong
lib.zynmod_set_rt_probe(ctypes.cast(shim.rtcheck_probe, ctypes.c_void_p))
r = zynmod.Renderer(lib)
assert r.start("zynmod_rtcheck")
m = zynmod.Map(); m.vmin, m.vmax, m.vmid, m.kind = -1.0, 1.0, 0.0, zynmod.MAP_LINEAR
lm = zynmod.Map(); lm.vmin, lm.vmax, lm.vmid, lm.kind = 20.0, 20000.0, 10010.0, zynmod.MAP_LOG
for k in range(4):
    srcs = [r.add_cv_source(zynmod.make_range(-1, 1)) for _ in range(8)]
    tgts = [r.add_cv_target(m if i % 2 else lm, 0.1) for i in range(8)]
    binds = [r.add_binding(s, t, 0.3, curve, mode) for s in srcs for t in tgts[:4]
             for curve, mode in [("exp", "modulate")]]
    binds += [r.add_binding(srcs[0], tgts[5], 1.0, "log", "set")]
    r.commit(500)
    for i in range(50):
        r.set_base(tgts[i % 8], i / 50)
        r.set_depth(binds[i % len(binds)], -i / 50)
        r.monitor_sources(); r.monitor_targets()
        time.sleep(0.002)
    for s in srcs:
        r.remove_source(s)
    for t in tgts:
        r.remove_target(t)
    r.commit(500)
time.sleep(0.1)
st = r.stats()
lib.zynmod_set_rt_probe(None)
print(json.dumps({"allocs": shim.rtcheck_allocs(), "frees": shim.rtcheck_frees(), "probes": shim.rtcheck_probes(),
                  "cycles": st["cycles"], "swaps": st["swaps"]}))
r.stop()
"""


def test_the_callback_never_allocates(zmlib, jack_server, tmp_path):
    """Allocations on the callback's thread while it runs (the RT probe marks it), counted by an
    LD_PRELOAD shim, in a child process on the session's jackd (real time, not freewheel): table swaps,
    base and depth changes, monitor reads, slots added and removed"""
    cc = shutil.which("cc") or shutil.which("gcc")
    if cc is None:
        pytest.skip("no C compiler")
    shim = tmp_path / "librtcheck.so"
    res = subprocess.run([cc, "-shared", "-fPIC", "-O2", "-o", str(shim), str(HERE / "rtcheck.c")],
                         capture_output=True, text=True)
    assert res.returncode == 0, res.stderr
    from tests.native.support import lib_path
    env = jack_server.client_env(LD_PRELOAD=str(shim), RTCHECK=str(shim), ZYN_UI=str(UI),
                                 ZYN_LIB=str(lib_path("zynmod")), PYTHONPATH=os.environ.get("PYTHONPATH", ""))
    res = subprocess.run([sys.executable, "-c", RT_CHILD], capture_output=True, text=True, env=env, timeout=120)
    assert res.returncode == 0, res.stderr[-3000:]
    out = json.loads(res.stdout.strip().splitlines()[-1])
    assert out["probes"] > 50 and out["swaps"] >= 8, out
    assert out["allocs"] == 0 and out["frees"] == 0, out
