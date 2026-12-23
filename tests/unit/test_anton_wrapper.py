"""zynlibs/anton's wrapper (anton-ctrl's, API 23): a library of the wrapper's API or newer with
its ABI is accepted, an older API or another ABI refused; a library without anton_abi_version is
ABI 1. The library is a fake (ctypes.cdll.LoadLibrary replaced)."""

import pytest

from zynlibs.anton import anton


class FakeFunction:
    def __init__(self, result=0):
        self.result = result
        self.restype = None
        self.argtypes = None

    def __call__(self, *args):
        return self.result


class FakeLib:
    """Every call the wrapper declares; anton_api_version / anton_abi_version give their versions
    (abi None: no anton_abi_version, a library before API 19)"""

    def __init__(self, api, abi):
        self.api = api
        self.abi = abi

    def __getattr__(self, name):
        if name == "anton_api_version":
            return FakeFunction(self.api)
        if name == "anton_abi_version":
            if self.abi is None:
                raise AttributeError(name)
            return FakeFunction(self.abi)
        function = FakeFunction()
        setattr(self, name, function)
        return function


def load(monkeypatch, api, abi):
    monkeypatch.setattr(anton.ctypes.cdll, "LoadLibrary", lambda path: FakeLib(api, abi))
    return anton.anton("libanton-fake.so")


def test_the_wrapper_is_api_23_abi_1():
    assert anton.ANTON_API_VERSION == 23 and anton.ANTON_ABI_VERSION == 1


@pytest.mark.parametrize("api, abi", [(23, 1), (24, 1), (25, None)])
def test_a_library_of_the_api_or_newer_with_the_abi_loads(monkeypatch, api, abi):
    assert load(monkeypatch, api, abi).libanton.api == api


@pytest.mark.parametrize("api, abi", [(22, 1), (21, 1), (18, None), (23, 2), (24, 0)])
def test_an_older_api_or_another_abi_is_refused(monkeypatch, api, abi):
    with pytest.raises(RuntimeError, match="needs API >= 23, ABI 1"):
        load(monkeypatch, api, abi)


def test_source_note_rings_passes_the_addresses(monkeypatch):
    """API 22/23: source_note_rings(slot, out_ring, in_ring) hands anton_source_note_rings the rings' addresses (an
    int, a ctypes object, None for none)"""
    import ctypes
    ze = load(monkeypatch, 23, 1)
    calls = []
    ze.libanton.anton_source_note_rings = lambda rt, slot, out_ring, in_ring: calls.append((slot, out_ring, in_ring)) or 0
    ring = (ctypes.c_uint8 * 64)()
    assert ze.source_note_rings(3, ring, 0x1000) == 0
    assert ze.source_note_rings(3) == 0
    assert calls == [(3, ctypes.addressof(ring), 0x1000), (3, None, None)]
