"""zynmod: the real libzynmod.so (the native modulation renderer, docs/zynmod.md).

The library is a singleton (one renderer per process): each test starts it (offline: no JACK; or on
the session's dummy jackd) and ends it."""

import ctypes

import pytest

from tests.native.support import lib_path, missing_lib_reason
from zynlibs.zynmod import zynmod

_lib = None


@pytest.fixture(scope="session")
def zmlib():
    global _lib
    reason = missing_lib_reason("zynmod")
    if reason:
        pytest.skip(reason)
    if _lib is None:
        _lib = zynmod.bind_lib(ctypes.CDLL(str(lib_path("zynmod"))))
    return _lib


@pytest.fixture
def offline(zmlib):
    """A renderer without JACK: the test fills the sources' buffers and runs cycles"""
    r = zynmod.Renderer(zmlib)
    assert r.start_offline(48000, 4096)
    yield r
    r.stop()


def linear_map(vmin, vmax, integer=False):
    m = zynmod.Map()
    m.vmin, m.vmax, m.vmid = vmin, vmax, (vmin + vmax) / 2
    m.kind = zynmod.MAP_LINEAR
    m.integer = 1 if integer else 0
    return m
