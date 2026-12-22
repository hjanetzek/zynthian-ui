"""The websocket server's listen address (zyngui.zynthian_websocket): localhost only, as upstream
(d108c4a4a: remote clients go through webconf's /zynws bridge), unless ZYNTHIAN_UI_WS_BIND names another
(our QEMU VMs, whose port forward connects to the guest's network address)."""

import socket
from types import SimpleNamespace

import pytest

from tests.bootstrap import STUBBED_MODULES
from zyngui import zynthian_websocket as ws_module


@pytest.mark.parametrize("value", [None, "", "  "])
def test_bind_address_defaults_to_localhost(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("ZYNTHIAN_UI_WS_BIND", raising=False)
    else:
        monkeypatch.setenv("ZYNTHIAN_UI_WS_BIND", value)
    assert ws_module.websocket_bind_address() == "127.0.0.1"


def test_bind_address_from_the_environment(monkeypatch):
    monkeypatch.setenv("ZYNTHIAN_UI_WS_BIND", " 0.0.0.0 ")
    assert ws_module.websocket_bind_address() == "0.0.0.0"


class Recorder:
    """Stands for the websocket server class: records the address, starts nothing"""

    def __init__(self, host, port):
        self.server_address = (host, port)
        self.host = host

    def set_fn_client_left(self, fn):
        pass

    set_fn_new_client = set_fn_message_received = set_fn_client_left


def bare_ui():
    ui = ws_module.zynthian_websocket_feedback.__new__(ws_module.zynthian_websocket_feedback)
    ui.exit_flag = True
    ui.websocket_setup()
    ui.websocket_port = 0
    ui.state_manager = SimpleNamespace(power_save_mode=False)
    return ui


@pytest.mark.parametrize("env, host", [(None, "127.0.0.1"), ("0.0.0.0", "0.0.0.0")])
def test_websocket_init_listens_on_the_bind_address(monkeypatch, env, host):
    if env is None:
        monkeypatch.delenv("ZYNTHIAN_UI_WS_BIND", raising=False)
    else:
        monkeypatch.setenv("ZYNTHIAN_UI_WS_BIND", env)
    monkeypatch.setattr(ws_module, "zynthian_websocket_server", Recorder)
    # websocket_init() runs socketserver.BaseServer.serve_forever(server, 3600) in a thread: nothing to serve here
    monkeypatch.setattr(ws_module.socketserver.BaseServer, "serve_forever", lambda server, poll_interval=0.5: None)
    ui = bare_ui()
    ui.websocket_init()
    try:
        assert ui.websocket_server.host == host
    finally:
        ui.websocket_queue.put(None)
        ui.websocket_sender_thread.join(2)


@pytest.mark.skipif("websocket_server" in STUBBED_MODULES,
                    reason="needs the websocket-server package (stubbed by tests/bootstrap.py when missing)")
def test_default_server_listens_on_loopback(monkeypatch):
    """The real server, by default: only the loopback address accepts connections"""
    monkeypatch.delenv("ZYNTHIAN_UI_WS_BIND", raising=False)
    server = ws_module.zynthian_websocket_server(host=ws_module.websocket_bind_address(), port=0)
    try:
        host, port = server.server_address
        assert host == "127.0.0.1"
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass
    finally:
        server.server_close()
