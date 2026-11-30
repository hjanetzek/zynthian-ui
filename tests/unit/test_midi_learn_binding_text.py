"""The MIDI binding shown on a controller (zyngui.zynthian_midi_learn_data.binding), shared by
the Tk and Qt UIs. Upstream 6367048de (zynthian-issue-tracking 1866): a binding on all channels
(channel 16 and up in the bind key) shows only the CC, global ones too."""

from types import SimpleNamespace

import pytest

from zyngine.zynthian_chain_manager import zynthian_chain_manager
from zyngui.zynthian_midi_learn_data import binding


class FakeChains:
    unpack_midi_bind_key = zynthian_chain_manager.unpack_midi_bind_key

    def __init__(self, bindings):
        self.bindings = bindings

    def get_midi_binding_from_zctrl(self, zctrl):
        return self.bindings


def key(cc, chan):
    return (chan << 8) | cc


@pytest.mark.parametrize("kind,shown", [("global", "abs"), ("chain", "chain")])
def test_channel_and_cc(kind, shown):
    zctrl = SimpleNamespace(midi_cc_mode=0)
    assert binding(FakeChains([(key(74, 2), kind)]), zctrl) == ("3#74", shown)


@pytest.mark.parametrize("kind,shown", [("global", "abs"), ("chain", "chain")])
def test_all_channels_only_the_cc(kind, shown):
    zctrl = SimpleNamespace(midi_cc_mode=0)
    assert binding(FakeChains([(key(74, 16), kind)]), zctrl) == ("74", shown)


def test_automated_and_relative_learning():
    zctrl = SimpleNamespace(midi_cc_mode=-1)
    assert binding(FakeChains([(0, "automate"), (key(7, 16), "global")]), zctrl) == ("\u23faA:7", "abs")
    assert binding(FakeChains([(0, "automate")]), zctrl) == ("A:", "automate")
    assert binding(FakeChains([]), zctrl) is None
