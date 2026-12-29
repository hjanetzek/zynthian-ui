"""Remote mode (zynqt/remote.py: a kit controls another zynthian) and the feeds the other one sends
(zynqt/remote_feeds.py)"""

from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")

from zynqt import remote as R  # noqa: E402
from zynqt import remote_feeds as F  # noqa: E402


def test_the_remote_host_setting():
    assert R.remote_url("") is None
    assert R.remote_url("172.16.46.2") == "ws://172.16.46.2:8370"
    assert R.remote_url("duet.local:9000") == "ws://duet.local:9000"
    assert R.remote_url("ws://x:1/zynws") == "ws://x:1/zynws"


def test_screen_state_messages_merge():
    s = R.merge_state({}, {"screen": "control", "title": "a", "zyngui_selector": {"items": ["x", "y"], "selected": 0}})
    s = R.merge_state(s, {"zyngui_selector": {"selected": 1}})
    assert s["zyngui_selector"] == {"items": ["x", "y"], "selected": 1} and s["title"] == "a"
    assert R.list_lines(s) == (["x", "y"], 1)
    s = R.merge_state(s, {"screen": "mixer", "title": "b"})                     # (a full one replaces it)
    assert s == {"screen": "mixer", "title": "b"} and R.list_lines(s) == ([], -1)
    nested = {"screen": "control", "zyngui_chain_control": {"zyngui_selector": {"items": ["p"], "selected": 0}}}
    assert R.list_lines(nested) == (["p"], 0)


def test_arc_levels_round_trip():
    level = bytes(range(16)) * 4 + bytes([15] * 64)
    msg = F.arc_payload(7, SimpleNamespace(rings=2, level=level))
    assert msg["chain_id"] == 7 and msg["rings"] == 2 and len(msg["levels"][0]) == 64
    assert R.arc_levels(msg) == [list(range(16)) * 4, [15] * 64]
    assert F.arc_payload(7, None) == {"chain_id": None}
    assert F.arc_payload(7, SimpleNamespace(rings=0, level=b"")) == {"chain_id": None}


def test_the_norns_processor_of_a_chain():
    nr = SimpleNamespace(engine=SimpleNamespace(nickname="NR"))
    zy = SimpleNamespace(engine=SimpleNamespace(nickname="ZY"))
    assert F.norns_processor(SimpleNamespace(synth_slots=[[zy], [nr]])) is nr
    assert F.norns_processor(SimpleNamespace(synth_slots=[[zy]])) is None


class FakeLink:
    on = True

    def __init__(self):
        self.sent = []

    def send_cuia(self, cuia, args=()):
        self.sent.append((cuia, list(args)))
        return True


@pytest.fixture
def ui(monkeypatch):
    from zynqt import ui as U
    monkeypatch.setattr(U.zynthian_gui_config, "custom_switch_ui_actions",
                        [{"S": "REMOTE_TOGGLE"}, {"S": "SCREEN_MIXER", "B": "ZS3_SHOT 2", "AS": "SCREEN_ADMIN"},
                         {"P": "ARROW_UP"}, {}], raising=False)
    fake = SimpleNamespace(remote_link=FakeLink(), alt_mode=False,
                           state_manager=SimpleNamespace(parse_cuia_params=lambda s: [int(v) if v.isdigit() else v for v in s.split(",")]))
    fake._push_action = lambda i: U.ZynUI._push_action(fake, i)
    fake.remote_switch = lambda i, t: U.ZynUI.remote_switch(fake, i, t)
    return fake


def test_remote_mode_forwards_the_switches_but_its_toggle(ui):
    """The standard switches as ZYNSWITCH (short, bold, long; not the push), a custom switch as its
    configured CUIA (the ALT one in ALT mode, a push action on the push), REMOTE_TOGGLE stays here"""
    sent = ui.remote_link.sent
    assert ui.remote_switch(3, "P") and sent == []
    assert ui.remote_switch(3, "S") and sent[-1] == ("ZYNSWITCH", [3, "S"])
    assert ui.remote_switch(1, "L") and sent[-1] == ("ZYNSWITCH", [1, "L"])
    assert ui.remote_switch(4, "S") is False                           # (S1: REMOTE_TOGGLE, here)
    n = len(sent)
    assert ui.remote_switch(5, "S") and sent[-1] == ("SCREEN_MIXER", [])
    assert ui.remote_switch(5, "B") and sent[-1] == ("ZS3_SHOT", [2])
    ui.alt_mode = True
    assert ui.remote_switch(5, "S") and sent[-1] == ("SCREEN_ADMIN", [])
    assert len(sent) == n + 3
    assert ui.remote_switch(7, "S") and len(sent) == n + 3              # (nothing configured: nothing)
    assert ui.remote_switch(6, "P") and sent[-1] == ("ARROW_UP", [])    # (a push action: on the push)
    assert ui.remote_switch(6, "S") and len(sent) == n + 4
