"""zynlibs/anton's wrapper (anton-ctrl's, API 21): a library of the wrapper's API or newer with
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


def test_the_wrapper_is_api_21_abi_1():
    assert anton.ANTON_API_VERSION == 21 and anton.ANTON_ABI_VERSION == 1


@pytest.mark.parametrize("api, abi", [(21, 1), (22, 1), (25, None)])
def test_a_library_of_the_api_or_newer_with_the_abi_loads(monkeypatch, api, abi):
    assert load(monkeypatch, api, abi).libanton.api == api


@pytest.mark.parametrize("api, abi", [(20, 1), (19, 1), (18, None), (21, 2), (22, 0)])
def test_an_older_api_or_another_abi_is_refused(monkeypatch, api, abi):
    with pytest.raises(RuntimeError, match="needs API >= 21, ABI 1"):
        load(monkeypatch, api, abi)
