"""The state manager hands zyncore's step ring (zmop_get_step_ring(), what the router sends to
step_out) to zynseq (setRecordRing()): zynseq records from it, it has no MIDI input port."""

from types import SimpleNamespace

import pytest

from zyngine import zynthian_state_manager as zsm
from zyngine.zynthian_state_manager import zynthian_state_manager as StateManager


class FakeSeq:
    def __init__(self, result=0, lib=True):
        self.libseq = object() if lib else None
        self.result = result
        self.rings = []

    def set_record_ring(self, ring):
        self.rings.append(ring)
        return self.result


@pytest.fixture
def lib(zyncore, monkeypatch):
    monkeypatch.setattr(zsm, "lib_zyncore", zyncore)
    zyncore.set_return("zmop_get_step_ring", 0x7F001234)
    return zyncore


def test_zynseq_gets_zyncores_step_ring(lib):
    sm = SimpleNamespace(zynseq=FakeSeq())
    assert StateManager.attach_zynseq_record_ring(sm) is True
    assert sm.zynseq.rings == [0x7F001234]


def test_no_ring_from_zyncore_is_an_error_without_a_hand_off(lib, caplog):
    lib.set_return("zmop_get_step_ring", None)
    sm = SimpleNamespace(zynseq=FakeSeq())
    assert StateManager.attach_zynseq_record_ring(sm) is False
    assert sm.zynseq.rings == [] and "no step ring" in caplog.text


def test_a_ring_zynseq_refuses_is_logged(lib, caplog):
    sm = SimpleNamespace(zynseq=FakeSeq(result=-1))
    assert StateManager.attach_zynseq_record_ring(sm) is False
    assert "refused" in caplog.text


def test_zynseq_that_failed_to_load_gets_nothing(lib):
    sm = SimpleNamespace(zynseq=FakeSeq(lib=False))
    assert StateManager.attach_zynseq_record_ring(sm) is False
    assert sm.zynseq.rings == [] and lib.call_count("zmop_get_step_ring") == 0


# The other way: zynseq's seq ring (its playback with note ids) to the router (zmip_set_step_ring)

class FakeSeqRing:
    def __init__(self, ring=0x7F005678, lib=True):
        self.libseq = object() if lib else None
        self.ring = ring

    def get_seq_ring(self):
        return self.ring


def test_the_router_gets_zynseqs_seq_ring(lib):
    lib.set_return("zmip_set_step_ring", 0)
    sm = SimpleNamespace(zynseq=FakeSeqRing())
    assert StateManager.attach_router_seq_ring(sm) is True
    assert lib.calls_to("zmip_set_step_ring") == [(0x7F005678,)]


def test_a_seq_ring_the_router_refuses_is_logged(lib, caplog):
    lib.set_return("zmip_set_step_ring", -1)
    sm = SimpleNamespace(zynseq=FakeSeqRing())
    assert StateManager.attach_router_seq_ring(sm) is False
    assert "refused" in caplog.text


def test_no_seq_ring_no_hand_off(lib, caplog):
    for seq in (FakeSeqRing(ring=None), FakeSeqRing(lib=False)):
        sm = SimpleNamespace(zynseq=seq)
        assert StateManager.attach_router_seq_ring(sm) is False
    assert lib.call_count("zmip_set_step_ring") == 0 and "no seq ring" in caplog.text
