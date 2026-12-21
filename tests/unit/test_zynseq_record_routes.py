"""zynautoconnect.route_zynseq_record_inputs(): which MIDI inputs reach what zynseq records
(zmop_step: the router's step ring, which zynseq reads; ZynMidiRouter:step_out stays a JACK port),
and the MPE input devices marked for the ring's records."""

from types import SimpleNamespace

import pytest

from zynautoconnect import zynthian_autoconnect as zac
from zyngine.zynthian_chain_manager import ZMIP_UI_INDEX

ZMOP_STEP = 17


def port(alias):
    return SimpleNamespace(aliases=[alias])


@pytest.fixture
def routes(zyncore, monkeypatch):
    monkeypatch.setattr(zac, "lib_zyncore", zyncore)
    monkeypatch.setattr(zac, "state_manager", SimpleNamespace(
        get_zmop_step_index=lambda: ZMOP_STEP, get_zmip_ui_index=lambda: ZMIP_UI_INDEX))
    monkeypatch.setattr(zac, "max_num_devs", 4)
    monkeypatch.setattr(zac, "devices_in", [port("Keys"), None, port("Pads"), None])
    monkeypatch.setattr(zac, "zynseq_input_exclude_ports", ["Pads"])

    def run():
        zyncore.reset_fake()
        zac.route_zynseq_record_inputs()
        return zyncore.calls_to("zmop_set_route_from")
    return run


def test_devices_are_routed_unless_excluded(routes):
    calls = routes()
    assert (ZMOP_STEP, 0, 1) in calls
    assert (ZMOP_STEP, 2, 0) in calls
    assert not [c for c in calls if c[1] in (1, 3)]


def test_notes_played_through_the_ui_zmip_are_recorded(routes):
    """ctrldev drivers that unroute their device and play the notes with ui_send_note_on (e.g.
    DrivenByMoss) and the websocket keyboard: ZMIP_FAKE_UI, routed by init_zyncore to the chain
    zmops only."""
    assert ZMIP_UI_INDEX == 28  # ZMIP_FAKE_UI in zynmidirouter.h
    assert (ZMOP_STEP, ZMIP_UI_INDEX, 1) in routes()


def test_mpe_input_devices_are_marked_for_the_step_ring(routes, monkeypatch):
    """An MPE input device (the ease-mpe keygrid) gets its lower zone (15 member channels), the
    others none, an empty slot too (a device that went away)"""
    monkeypatch.setattr(zac, "is_mpe_input_zmip", lambda zmip: zmip == 2)
    routes()
    assert zac.lib_zyncore.calls_to("zmip_set_mpe_zones") == [(0, 0, 0), (1, 0, 0), (2, 15, 0), (3, 0, 0)]

