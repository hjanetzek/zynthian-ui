"""A snapshot load routes the engines once their ports are listed (zynautoconnect.wait_for_ports:
with pipewire-jack new ports reach zynthian's JACK client late), so load_snapshot() returns with
the snapshot's routes made."""


def test_load_waits_for_the_processors_ports_before_routing(state_manager, fake_autoconnect, zynthian_dirs):
    chains = state_manager.chain_manager
    chains.add_chain(3, midi_chan=4)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "ports.zss")
    state_manager.save_snapshot(path)

    order = []
    fake_autoconnect.wait_for_ports.side_effect = lambda names, *a, **k: order.append(("wait", list(names))) or []
    fake_autoconnect.request_audio_connect.side_effect = lambda *a, **k: order.append(("audio", a))

    assert state_manager.load_snapshot(path) is not False
    waits = [i for i, (what, _) in enumerate(order) if what == "wait"]
    assert waits, "load_snapshot doesn't wait for the ports"
    final_audio = max(i for i, (what, a) in enumerate(order) if what == "audio" and a == (True,))
    assert waits[-1] < final_audio
    names = order[waits[-1]][1]
    assert sorted(n for n in names if n) == sorted(
        p.get_jackname() for p in chains.processors.values() if p.get_jackname())
