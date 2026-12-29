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


def test_the_processor_with_a_special_mode():
    nr = SimpleNamespace(engine=SimpleNamespace(has_remote_mode=True))
    zy = SimpleNamespace(engine=SimpleNamespace(has_remote_mode=False))
    assert F.remote_processor(SimpleNamespace(synth_slots=[[zy], [nr]])) is nr
    assert F.remote_processor(SimpleNamespace(synth_slots=[[zy]])) is None


class FakeLink:
    on = True
    chain_mode = False
    page = "screen"
    shift = False

    def __init__(self):
        self.sent = []
        self.pages = []

    def cycle_page(self, step):
        self.pages.append(step)

    def send_cuia(self, cuia, args=()):
        self.sent.append((cuia, list(args)))
        return True


@pytest.fixture
def ui(monkeypatch):
    from zynqt import ui as U
    monkeypatch.setattr(U.zynthian_gui_config, "custom_switch_ui_actions",
                        [{"S": "REMOTE_TOGGLE"}, {"S": "SCREEN_MIXER", "B": "ZS3_SHOT 2", "AS": "SCREEN_ADMIN"},
                         {"P": "ARROW_UP"}, {}, {"S": "MODE_SHIFT"}], raising=False)
    fake = SimpleNamespace(remote_link=FakeLink(), alt_mode=False,
                           state_manager=SimpleNamespace(parse_cuia_params=lambda s: [int(v) if v.isdigit() else v for v in s.split(",")]))
    fake._push_action = lambda i: U.ZynUI._push_action(fake, i)
    fake.remote_switch = lambda i, t: U.ZynUI.remote_switch(fake, i, t)
    fake.MODE_ENCODERS, fake.ARC_TICKS = U.ZynUI.MODE_ENCODERS, U.ZynUI.ARC_TICKS
    fake._is_shift_switch = lambda i: U.ZynUI._is_shift_switch(fake, i)
    fake._remote_raw_switch = lambda i, t: U.ZynUI._remote_raw_switch(fake, i, t)
    fake._remote_mode_pot = lambda link, i, d: U.ZynUI._remote_mode_pot(fake, link, i, d)
    fake._mode_send = lambda link, c, p: U.ZynUI._mode_send(fake, link, c, p)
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


def test_a_chain_mode_plays_its_keys_encoders_and_the_arc(ui):
    """A chain's special mode: back / learn / select turn its encoders 1-3 and push its keys 1-3 (pushed
    and let go, not timed),
    layer nothing; the modifier (REMOTE_SHIFT, S3) held + select cycles the pages; on the arc page the
    four encoders turn the rings"""
    link = ui.remote_link
    sent = link.sent
    assert ui._remote_raw_switch(8, "P") and link.shift                 # (S3: the modifier)
    assert ui._remote_raw_switch(8, "R") and not link.shift
    assert not ui._remote_raw_switch(2, "P")                            # (no chain mode: timed as ever)
    link.on = False
    link.chain_mode = True                                              # (a local chain's mode: here)
    ui._cuiaRequested = SimpleNamespace(emit=lambda name, params: sent.append(("local " + name, params)))
    assert ui._remote_raw_switch(1, "P") and sent[-1] == ("local chain_key", [1, 1])
    ui._remote_mode_pot(link, 2, 1)
    assert sent[-1] == ("local chain_enc", [2, 1])
    link.on, link.chain_mode = True, False
    link.chain_mode = True
    assert ui._remote_raw_switch(2, "P") and sent[-1] == ("CHAIN_KEY", [2, 1])
    assert ui._remote_raw_switch(2, "R") and sent[-1] == ("CHAIN_KEY", [2, 0])
    n = len(sent)
    assert ui._remote_raw_switch(0, "P") and len(sent) == n             # (layer: nothing)
    assert ui.remote_switch(2, "S") and len(sent) == n                  # (its timed short: nothing)
    for i, d in ((0, 1), (1, -2), (3, 1)):
        ui._remote_mode_pot(link, i, d)
    assert sent[n:] == [("CHAIN_ENC", [1, -2]), ("CHAIN_ENC", [3, 1])]
    link.shift = True
    ui._remote_mode_pot(link, 3, 1)
    assert link.pages == [1] and len(sent) == n + 2
    link.shift, link.page = False, "arc"
    ui._remote_mode_pot(link, 0, -1)
    assert sent[-1] == ("ARC_RING", [0, -ui.ARC_TICKS])


def test_a_local_chains_mode_reads_its_screen_and_arc_here(monkeypatch):
    """Not in remote mode CHAIN_MODE is this zynthian's active chain's: its engine's screen and its grid
    host's arc read here; it ends when the active chain has no special mode"""
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(R.ndl, "decode", lambda data: ("decoded", data))
    arc = SimpleNamespace(rings=1, level=bytes([15] * 64))
    eng = SimpleNamespace(remote_screen_generation=lambda: 3, remote_screen=lambda: (3, b"ND"),
                          surface_host=SimpleNamespace(arc=arc))
    active = {"v": (5, SimpleNamespace(engine=eng))}
    ui = SimpleNamespace(remote_feeds=SimpleNamespace(active=lambda: active["v"]))
    link = R.RemoteLink(ui, url="ws://x:1")
    assert link.set_chain_mode(True) and link.chain_mode and link.local
    assert link.dlist == ("decoded", b"ND") and link.levels == [[15] * 64] and link.mode_chain == 5
    active["v"] = (6, None)
    link._local_tick()
    assert not link.chain_mode and link.dlist is None
    assert not R.RemoteLink(ui, url="ws://x:1").set_chain_mode(True)    # (no such chain: off)
