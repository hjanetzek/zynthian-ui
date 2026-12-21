"""Modulation bindings in the state (docs/modulation.md "Storage"): ZS3 save/recall keeps bindings
and bases, a snapshot round trip restores them (with the ZM modulators that are their sources),
merged snapshots remap them, stock-format snapshots load without them, older snapshots load
without their built-in sources, a removed processor takes its bindings along."""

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


def zm(state_manager, kind="LFO", **params):
    """A ZM modulator in the current modulation chain (a new one): (processor, its first source id)"""
    proc = state_manager.chain_manager.add_zm_modulator(kind, params=params)
    assert proc is not None and proc.chain.is_modulation()
    return proc, proc.zm_sources[0].id


def test_zs3_keeps_bindings_and_bases(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    z = level(mod_chain)
    z.set_value(0.5)
    lfo_proc, lfo = zm(sm, rate=3.0, shape="square")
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
    lfo_proc.controllers_dict["rate"].set_value(0.5)
    z.set_value(0.2)
    m.tick()
    assert not z.is_modulated()
    assert sm.load_zs3("zs3-1")
    assert z.value == 0.5
    assert [(b.source_id, b.depth) for b in m.get_bindings(z)] == [(lfo, 0.25)]
    assert lfo_proc.controllers_dict["rate"].value == 3.0 and m.get_source(lfo).model.clock.rate == 3.0
    m.tick()
    assert z.is_modulated()


def test_zs3_without_bindings_clears_them_and_an_old_zs3_keeps_them(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    z = level(mod_chain)
    _, lfo = zm(sm)
    sm.save_zs3("zs3-1", "Plain")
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
    _, lfo = zm(sm)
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
    lfo_proc, lfo = zm(sm, rate=0.25, shape="triangle", phase=180, polarity="unipolar")
    rnd_proc, rnd = zm(sm, "Random", smoothing=0.5)
    seed = rnd_proc.controllers_dict["seed"].value
    cc_proc, cc = zm(sm, "CC", cc=1, channel=1)
    cc_proc.engine.set_device(cc_proc, "ALSA:/dev/snd/midiC1D0 Keystation/in")
    m.add_binding(lfo, z, depth=-0.2, curve="exp")
    m.add_binding(cc, (mod_chain.id, "balance"), depth=0.5)
    m.add_binding(rnd, (mod_chain.id, "balance"), depth=0.1)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "modulation.zss")
    assert sm.save_snapshot(path)
    expected = m.get_state()

    data = json.loads(open(path).read())
    assert data["zs3"]["zs3-0"]["modulation"] == json.loads(json.dumps(expected))

    assert set(expected) == {"bindings"}       # no "sources": the ZM processors bring them back

    m.reset()
    z.set_value(0.9)
    sm.chain_manager.processors[lfo_proc.id].controllers_dict["rate"].set_value(4.0)
    rnd_proc.controllers_dict["seed"].set_value((seed + 1) % 1000)
    assert sm.load_snapshot(path) is not None
    assert sm.modulation.get_state() == expected
    proc = sm.chain_manager.get_chain(1).zynmixer_proc
    assert level(proc).value == 0.4
    # the modulators, as they were: their sources registered again under the same ids
    lfo_src, rnd_src, cc_src = (m.get_source(sid) for sid in (lfo, rnd, cc))
    assert lfo_src.model.clock.rate == 0.25 and lfo_src.model.shape == "triangle"
    assert lfo_src.model.phase == 0.5 and not lfo_src.bipolar
    assert rnd_src.model.seed == seed and rnd_src.model.smoothing == 0.5     # the same sequence
    assert (cc_src.model.cc, cc_src.model.chan) == (1, 0)
    assert cc_src.model.device == "ALSA:/dev/snd/midiC1D0 Keystation/in"
    assert lfo_src.owner.chain.is_modulation() and lfo_src.owner is not lfo_proc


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
    _, lfo = zm(sm)
    m.add_binding(lfo, level(mod_chain), depth=0.1)
    assert sm.load_snapshot(str(path)) is not None
    assert m.get_bindings() == [] and m.get_sources() == []


def test_an_older_snapshot_loads_without_the_built_in_sources(state_manager, mod_chain, zynthian_dirs, caplog):
    """A snapshot saved before M2: its ZS3s' "sources" (built-in LFOs, MIDI CCs) are ignored, the
    bindings to them dropped (one log line), the other bindings restored"""
    sm, m = state_manager, state_manager.modulation
    _, lfo = zm(sm)
    m.add_binding(lfo, level(mod_chain), depth=0.2)
    path = zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "older.zss"
    assert sm.save_snapshot(str(path))
    data = json.loads(path.read_text())
    mod = data["zs3"]["zs3-0"]["modulation"]
    mod["sources"] = {"lfo1": {"type": "lfo", "name": "LFO lfo1", "rate": 1.0, "shape": "sine", "phase": 0.0},
                      "cc1": {"type": "midi_cc", "name": "CC1 ch1", "cc": 1, "chan": 0, "device": None}}
    mod["bindings"] += [{"source": "lfo1", "target": [mod_chain.id, "balance"], "depth": 0.5},
                        {"source": "cc1", "target": [mod_chain.id, "level"], "depth": 0.5, "mode": "set"}]
    path.write_text(json.dumps(data))
    with caplog.at_level("INFO"):
        assert sm.load_snapshot(str(path)) is not None
    assert [b.source_id for b in m.get_bindings()] == [lfo]
    assert all(s.kind != "lfo" and s.kind != "midi_cc" for s in m.sources.values())
    assert len([r for r in caplog.records if "former built-in" in r.getMessage()]) == 1


def test_new_key_is_ignored_by_the_stock_reader(state_manager, mod_chain, zynthian_dirs):
    """The only new data is the ZS3's "modulation" key: the legacy converter and the ZS3 sanitizer
    (what stock zynthian runs on load) pass it through untouched, everything else is as before"""
    sm, m = state_manager, state_manager.modulation
    m.add_binding(zm(sm)[1], level(mod_chain), depth=0.1)
    state = json.loads(json.dumps(sm.get_state()))
    zs3 = state["zs3"]["zs3-0"]
    assert set(zs3["modulation"]) == {"bindings"}
    from zyngine.zynthian_legacy_snapshot import zynthian_legacy_snapshot
    converted = zynthian_legacy_snapshot(sm).convert_state(json.loads(json.dumps(state)))
    sanitized = sm.sanitize_zs3_from_json(converted["zs3"])
    assert sanitized["zs3-0"]["modulation"] == zs3["modulation"]


def test_merged_snapshot_remaps_binding_targets(state_manager, mod_chain, zynthian_dirs):
    sm, m = state_manager, state_manager.modulation
    lfo_proc, lfo = zm(sm)
    m.add_binding(lfo, level(mod_chain), depth=0.3)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge_mod.zss")
    assert sm.save_snapshot(path)
    assert sm.load_snapshot(path, merge=True) is not None
    bindings = sorted(m.get_bindings(), key=lambda b: b.proc_id)
    assert len(bindings) == 2 and bindings[0].proc_id == mod_chain.id and bindings[0].source_id == lfo
    new_proc = sm.chain_manager.processors[bindings[1].proc_id]
    assert new_proc.chain_id not in (0, 1)
    # the merged binding's source is the merged LFO ("zm:<its new id>:out")
    new_lfo = m.get_source(bindings[1].source_id)
    assert new_lfo is not None and new_lfo.owner is not lfo_proc and new_lfo.owner.eng_code == "ZM/LFO"


def test_removing_a_chain_drops_its_bindings(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    m.add_binding(zm(sm)[1], level(mod_chain), depth=0.3)
    sm.chain_manager.remove_chain(1)
    assert m.get_bindings() == []


def test_removing_a_zm_modulator_drops_its_bindings_and_sources(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    proc, sid = zm(sm, "Note")
    assert [s.id for s in proc.zm_sources] == [f"zm:{proc.id}:{o}" for o in ("gate", "velocity", "pitch", "aftertouch",
                                                                         "keytrack", "release_vel", "age", "random",
                                                                         "bend", "timbre", "pressure")]
    m.add_binding(f"zm:{proc.id}:velocity", level(mod_chain), depth=0.3)
    assert sm.chain_manager.remove_processor(proc.chain_id, proc)
    assert m.get_bindings() == [] and not [s for s in m.sources if s.startswith(f"zm:{proc.id}:")]
    assert all(l[0] is not proc for l in m.midi_listeners)


def test_purged_zs3_drops_bindings_of_removed_processors(state_manager, mod_chain):
    sm, m = state_manager, state_manager.modulation
    m.add_binding(zm(sm)[1], level(mod_chain), depth=0.3)
    sm.save_zs3("zs3-1", "Mod")
    sm.chain_manager.remove_chain(1)
    sm.purge_zs3()
    assert sm.zs3["zs3-1"]["modulation"]["bindings"] == []


def feed_midi(state_manager, zyncore, events):
    """Events (izmip, status, data1, data2) through zynmidi_read, the state manager's MIDI thread path"""
    queue = [(izmip << 24) | (status << 16) | (d1 << 8) | d2 for izmip, status, d1, d2 in events]

    def read(buf, n):
        k = min(n, len(queue))
        for i in range(k):
            buf[i] = queue.pop(0)
        return k
    zyncore.set_return("get_zynmidi_num_pending", lambda: len(queue))
    zyncore.set_return("read_zynmidi_buffer", read)
    state_manager.zynmidi_read()
    assert queue == []


def test_midi_cc_source_through_the_midi_thread_path(state_manager, mod_chain, zyncore):
    """A CC read by zynmidi_read updates the ZM MIDI CC modulators it matches (CC, channel)"""
    m = state_manager.modulation
    _, sid = zm(state_manager, "CC", cc=20, channel=1)
    _, any_chan = zm(state_manager, "CC", cc=20)
    feed_midi(state_manager, zyncore, [(0, 0xB1, 20, 100)])     # channel 2: only "any"
    assert m.get_source(sid).get_value(0) is None and m.get_source(any_chan).get_value(0) == pytest.approx(100 / 127)
    feed_midi(state_manager, zyncore, [(0, 0xB0, 20, 64), (0, 0xB0, 21, 1)])
    assert m.get_source(sid).get_value(0) == pytest.approx(64 / 127)
    assert m.get_source(any_chan).get_value(0) == pytest.approx(64 / 127)


def test_midi_notes_through_the_midi_thread_path(state_manager, mod_chain, zyncore):
    """Notes of the modulation chain's channel drive a ZM MIDI note modulator: last-note priority,
    legato keeps the gate open, aftertouch; other channels, and a chain without channel, don't"""
    sm, m = state_manager, state_manager.modulation
    proc, _ = zm(sm, "Note")
    chain_id = proc.chain_id

    def values():
        return [m.get_source(f"zm:{proc.id}:{o}").get_value(0) for o in ("gate", "velocity", "pitch", "aftertouch")]
    feed_midi(sm, zyncore, [(0, 0x90, 60, 100)])
    assert values() == [0.0, None, None, 0.0]               # no MIDI channel yet: nothing
    assert sm.chain_manager.set_modulation_midi_chan(chain_id, 2)
    feed_midi(sm, zyncore, [(0, 0x91, 60, 100)])            # another channel
    assert values() == [0.0, None, None, 0.0]
    feed_midi(sm, zyncore, [(0, 0x92, 60, 127), (0, 0x92, 72, 64)])     # legato: the newest sounds
    assert values() == [1.0, pytest.approx(64 / 127), pytest.approx(72 / 127), 0.0]
    feed_midi(sm, zyncore, [(0, 0xD2, 90, 0), (0, 0x82, 72, 0)])         # pressure; back to the held 60
    assert values() == [1.0, 1.0, pytest.approx(60 / 127), pytest.approx(90 / 127)]
    feed_midi(sm, zyncore, [(0, 0x92, 60, 0)])                           # note on, velocity 0: off
    assert values()[0] == 0.0 and values()[2] == pytest.approx(60 / 127)    # pitch holds
