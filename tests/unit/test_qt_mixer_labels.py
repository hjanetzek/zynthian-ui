"""The Qt mixer strips' label (zynqt.models.mixer.fader_label_lines), as the Tk mixer's draw_fader_text after
upstream #1864 (d272934e, 00a84384, ccc2d58b): the chain's title, then "bank/preset" when the processor has
several banks and the title doesn't end with the bank (Pianoteq: "PT: <instrument>"), else the preset; the
preset alone as the short form. Before, the Qt strips showed chain.get_description(2), which is now the title
and the bank: the preset was gone (an empty second line for most engines)."""

import pytest

pytest.importorskip("PySide6.QtCore")

from zyngine.zynthian_chain import zynthian_chain  # noqa: E402
from zynqt.models.mixer import fader_label_lines  # noqa: E402


class FakeProc:
    def __init__(self, name, banks=1, bank="", preset=""):
        self.name = name
        self.bank_list = [["b"]] * banks
        self.bank = bank
        self.preset = preset

    def get_name(self):
        return self.name

    def get_bank_name(self):
        return self.bank

    def get_preset_name(self):
        return self.preset


def synth_chain(proc, title=None):
    chain = zynthian_chain(1, midi_chan=0)
    chain.synth_slots = [[proc]]
    chain.title = title
    return chain


def test_one_bank_shows_the_preset():
    assert fader_label_lines(synth_chain(FakeProc("Dexed", banks=1, bank="Cart 1", preset="E.Piano 1"))) == \
        (["Dexed", "E.Piano 1"], "")


def test_several_banks_show_bank_and_preset_with_the_preset_as_short_form():
    lines, short = fader_label_lines(synth_chain(FakeProc("ZynAddSubFX", banks=3, bank="Pads", preset="Warm")))
    assert lines == ["ZynAddSubFX", "Pads/Warm"]
    assert short == "Warm"


def test_bank_already_in_the_title_isnt_repeated():
    # Pianoteq: the engine's name carries the instrument (00a84384), the bank is the instrument
    proc = FakeProc("PT: Steinway D", banks=5, bank="Steinway D", preset="Prelude")
    assert fader_label_lines(synth_chain(proc)) == (["PT: Steinway D", "Prelude"], "")


def test_bank_without_preset():
    assert fader_label_lines(synth_chain(FakeProc("ZynAddSubFX", banks=3, bank="Pads"))) == \
        (["ZynAddSubFX", "Pads"], "")


def test_user_title_and_empty_preset():
    assert fader_label_lines(synth_chain(FakeProc("Dexed", preset=None), title="Keys")) == (["Keys"], "")


@pytest.mark.parametrize("chain_id, title", [(0, "Main"), (2, "Audio Input 1,2")])
def test_chains_without_processor(chain_id, title):
    chain = zynthian_chain(chain_id, audio_thru=True)
    chain.audio_in = [1, 2]
    assert fader_label_lines(chain) == ([title], "")
