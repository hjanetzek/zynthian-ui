"""Novation Launchpad Pro mk2 session pads (update_pad): a slot without a playable sequence
(repeat 0, mode 0) or in a state without own colour turns its LED off; `vel` was unbound
(UnboundLocalError) and the LED update failed."""

import pytest

from zynlibs.zynseq import zynseq
from zyngine.ctrldev.zynthian_ctrldev_launchpad_pro_mk2 import MODE_SESSION, \
    zynthian_ctrldev_launchpad_pro_mk2 as Driver


def make_driver():
    driver = Driver.__new__(Driver)
    driver.mode = MODE_SESSION
    driver.cols = 8
    driver.idev_out = 7
    return driver


@pytest.mark.parametrize("pad_info", [
    {"state": zynseq.SEQ_STOPPED, "mode": 1, "repeat": 0, "group": 0},
    {"state": zynseq.SEQ_STOPPED, "mode": 0, "repeat": 1, "group": 0},
    {"state": zynseq.SEQ_CHILD_PLAYING, "mode": 1, "repeat": 1, "group": 0},
    {},
])
def test_pad_without_colour_is_off(zyncore, pad_info):
    make_driver().update_pad(0, 0, pad_info)
    assert zyncore.calls_to("dev_send_note_on") == [(7, 0, 81, 0)]
