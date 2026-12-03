"""The Tk mixer strip's label (zynthian_gui_mixer_strip.draw_fader_text) since upstream #1864 (d272934e,
ccc2d58b): chain.get_description_parts(preset=True) has a bank and a preset part only when the chain has a
processor. For the main chain or an audio input chain without effects it is just the title, and the label
raised an IndexError (logged by the strip's draw, the label left as it was)."""

from types import SimpleNamespace

import pytest

mixer = pytest.importorskip("zyngui.zynthian_gui_mixer")
from zyngine.zynthian_chain import zynthian_chain  # noqa: E402


class Canvas:
    def __init__(self):
        self.text = None

    def itemconfig(self, item, text=None, **kwargs):
        self.text = text


class Font:
    def measure(self, text):
        return 7 * len(text)


class FakeProc:
    bank_list = [["b"]] * 3

    def get_name(self):
        return "Zyn"

    def get_bank_name(self):
        return "Pads"

    def get_preset_name(self):
        return "Warm"


def strip_for(chain, limit=1000):
    strip = object.__new__(mixer.zynthian_gui_mixer_strip)
    strip.canvas = Canvas()
    strip.fader_text = 1
    strip.fader_text_limit = limit
    strip.gui_mixer = SimpleNamespace(font_fader=Font())
    strip.chain = chain
    return strip


@pytest.mark.parametrize("chain_id, label", [(0, "Main"), (2, "Audio Input 1")])
def test_chain_without_processor_shows_its_title(chain_id, label):
    chain = zynthian_chain(chain_id, audio_thru=True)
    chain.audio_in = [1]
    strip = strip_for(chain)
    strip.draw_fader_text()
    assert strip.canvas.text == label


def test_bank_and_preset_or_the_preset_when_too_wide():
    chain = zynthian_chain(1, midi_chan=0)
    chain.synth_slots = [[FakeProc()]]
    strip = strip_for(chain)
    strip.draw_fader_text()
    assert strip.canvas.text == "Zyn\nPads/Warm"
    strip = strip_for(chain, limit=7 * len("Pads/War"))
    strip.draw_fader_text()
    assert strip.canvas.text == "Zyn\nWarm"


class NamelessProc(FakeProc):
    def get_name(self):
        return ""


def test_processor_without_name_no_index_error():
    # No title and a processor without name: get_description_parts gives [bank, preset], two parts;
    # upstream's c91ff4ed guard (len >= 2) would still read a third
    chain = zynthian_chain(1, midi_chan=0)
    chain.synth_slots = [[NamelessProc()]]
    assert chain.get_description_parts(preset=True) == ["Pads", "Warm"]
    strip = strip_for(chain)
    strip.draw_fader_text()
    assert strip.canvas.text == "Pads\nWarm"
