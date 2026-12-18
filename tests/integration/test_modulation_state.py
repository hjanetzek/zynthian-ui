"""Modulation bindings in the state (docs/modulation.md "Storage"): ZS3 save/recall keeps bindings
and bases, a snapshot round trip restores them, merged snapshots remap them, stock-format
snapshots load without them, a removed processor takes its bindings along."""

import json

import pytest

pytestmark = pytest.mark.integration


@pytest.fixture
def mod_chain(state_manager, monkeypatch):
    """Chain 1 with its mixer strip; the mixer engine made a modulation target that records sends"""
    cm = state_manager.chain_manager
    cm.add_chain(1, midi_chan=0, audio_thru=True)
    cm.add_processor(1, "MI")
    mixer = cm.get_chain(1).zynmixer_proc
    assert mixer is not None
    sent = []
    monkeypatch.setattr(mixer.engine, "supports_modulation", True)
    monkeypatch.setattr(mixer.engine, "send_controller_value",
                        lambda zctrl: sent.append((zctrl.symbol, zctrl.get_send_value())))
    mixer.sent = sent
    # Tick by hand, no scheduler thread
    monkeypatch.setattr(state_manager.modulation, "_start", lambda: None)
    return mixer


def level(proc):
    return proc.controllers_dict["level"]


def test_zs3_keeps_bindings_and_bases(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    z = level(mod_chain)
    z.set_value(0.5)
    lfo = m.add_lfo(rate=3.0, shape="square")
    assert m.add_binding(lfo, z, depth=0.25) is not None
    m.tick()
    assert z.value == 0.5 and z.is_modulated()
    sm.save_zs3("zs3-1", "Mod")
    saved = sm.zs3["zs3-1"]
    # The base is what's saved, not the effective value
    assert saved["processors"][mod_chain.id]["controllers"]["level"]["value"] == 0.5
    assert saved["modulation"]["bindings"] == [{"source": lfo, "target": [mod_chain.id, "level"], "depth": 0.25}]

    # Change everything, then recall
    m.remove_bindings(target=z)
    m.get_source(lfo).configure(rate=0.5)
    z.set_value(0.2)
    m.tick()
    assert not z.is_modulated()
    assert sm.load_zs3("zs3-1")
    assert z.value == 0.5
    assert [(b.source_id, b.depth) for b in m.get_bindings(z)] == [(lfo, 0.25)]
    assert m.get_source(lfo).rate == 3.0
    m.tick()
    assert z.is_modulated()


def test_zs3_without_bindings_clears_them_and_an_old_zs3_keeps_them(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    z = level(mod_chain)
    sm.save_zs3("zs3-1", "Plain")
    lfo = m.add_lfo()
    m.add_binding(lfo, z, depth=0.1)
    assert sm.load_zs3("zs3-1")
    assert m.get_bindings() == []
    # A ZS3 saved by a zynthian without modulation: bindings stay
    m.add_binding(lfo, z, depth=0.1)
    del sm.zs3["zs3-1"]["modulation"]
    assert sm.load_zs3("zs3-1")
    assert len(m.get_bindings()) == 1


def test_zs3_recall_respects_the_chain_restore_flag(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    z = level(mod_chain)
    lfo = m.add_lfo()
    m.add_binding(lfo, z, depth=0.1)
    sm.save_zs3("zs3-1", "Mod")
    sm.zs3["zs3-1"]["chains"][1]["restore"] = False
    m.remove_bindings(target=z)
    m.add_binding(lfo, z, depth=0.7)
    assert sm.load_zs3("zs3-1")
    assert [b.depth for b in m.get_bindings(z)] == [0.7]


def test_snapshot_round_trip_restores_bindings_and_sources(state_manager, mod_chain, zynthian_dirs):
    sm, m = state_manager, state_manager.modulation
    z = level(mod_chain)
    z.set_value(0.4)
    lfo = m.add_lfo(rate=0.25, shape="triangle", phase=0.5)
    cc = m.add_midi_cc_source(1, chan=0)
    m.add_binding(lfo, z, depth=-0.2, curve="exp")
    m.add_binding(cc, (mod_chain.id, "balance"), depth=0.5)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "modulation.zss")
    assert sm.save_snapshot(path)
    expected = m.get_state()

    data = json.loads(open(path).read())
    assert data["zs3"]["zs3-0"]["modulation"] == json.loads(json.dumps(expected))

    m.reset()
    z.set_value(0.9)
    assert sm.load_snapshot(path) is not None
    assert sm.modulation.get_state() == expected
    proc = sm.chain_manager.get_chain(1).zynmixer_proc
    assert level(proc).value == 0.4


def test_stock_snapshot_loads_without_bindings(state_manager, mod_chain, zynthian_dirs):
    """A snapshot from a zynthian without modulation (no "modulation" key) loads with no bindings,
    and the current ones don't survive the load"""
    sm, m = state_manager, state_manager.modulation
    path = zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "stock.zss"
    assert sm.save_snapshot(str(path))
    data = json.loads(path.read_text())
    for zs3 in data["zs3"].values():
        zs3.pop("modulation", None)
    path.write_text(json.dumps(data))
    lfo = m.add_lfo()
    m.add_binding(lfo, level(mod_chain), depth=0.1)
    assert sm.load_snapshot(str(path)) is not None
    assert m.get_bindings() == [] and m.get_sources() == []


def test_new_key_is_ignored_by_the_stock_reader(state_manager, mod_chain, zynthian_dirs):
    """The only new data is the ZS3's "modulation" key: the legacy converter and the ZS3 sanitizer
    (what stock zynthian runs on load) pass it through untouched, everything else is as before"""
    sm, m = state_manager, state_manager.modulation
    m.add_binding(m.add_lfo(), level(mod_chain), depth=0.1)
    state = json.loads(json.dumps(sm.get_state()))
    zs3 = state["zs3"]["zs3-0"]
    assert set(zs3["modulation"]) == {"sources", "bindings"}
    from zyngine.zynthian_legacy_snapshot import zynthian_legacy_snapshot
    converted = zynthian_legacy_snapshot(sm).convert_state(json.loads(json.dumps(state)))
    sanitized = sm.sanitize_zs3_from_json(converted["zs3"])
    assert sanitized["zs3-0"]["modulation"] == zs3["modulation"]


def test_merged_snapshot_remaps_binding_targets(state_manager, mod_chain, zynthian_dirs):
    sm, m = state_manager, state_manager.modulation
    lfo = m.add_lfo()
    m.add_binding(lfo, level(mod_chain), depth=0.3)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge_mod.zss")
    assert sm.save_snapshot(path)
    assert sm.load_snapshot(path, merge=True) is not None
    targets = sorted(b.proc_id for b in m.get_bindings())
    assert len(targets) == 2 and targets[0] == mod_chain.id
    new_proc = sm.chain_manager.processors[targets[1]]
    assert new_proc.chain_id not in (0, 1)


def test_removing_a_chain_drops_its_bindings(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    m.add_binding(m.add_lfo(), level(mod_chain), depth=0.3)
    sm.chain_manager.remove_chain(1)
    assert m.get_bindings() == []


def test_purged_zs3_drops_bindings_of_removed_processors(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    m.add_binding(m.add_lfo(), level(mod_chain), depth=0.3)
    sm.save_zs3("zs3-1", "Mod")
    sm.chain_manager.remove_chain(1)
    sm.purge_zs3()
    assert sm.zs3["zs3-1"]["modulation"]["bindings"] == []


def test_midi_cc_source_through_the_midi_thread_path(state_manager, mod_chain, zyncore):
    """A CC read by zynmidi_read (the state manager's MIDI thread) updates the CC sources"""
    import time
    m = state_manager.modulation
    sid = m.add_midi_cc_source(20, chan=0)
    events = [(0 << 24) | (0xB0 << 16) | (20 << 8) | 64]

    def read(buf, n):
        if not events:
            return 0
        buf[0] = events.pop()
        return 1
    zyncore.set_return("get_zynmidi_num_pending", lambda: len(events))
    zyncore.set_return("read_zynmidi_buffer", read)
    state_manager.zynmidi_read()
    deadline = time.monotonic() + 2
    while m.get_source(sid).get_value(0) is None and time.monotonic() < deadline:
        time.sleep(0.01)
    assert m.get_source(sid).get_value(0) == pytest.approx(64 / 127)
