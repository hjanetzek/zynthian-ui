"""Real state manager + chain manager on the faked native layer."""

import sys

import pytest


def test_state_manager_constructs(state_manager, fake_subprocess):
    assert state_manager.chain_manager is not None
    assert state_manager.fast_thread.is_alive() and state_manager.slow_thread.is_alive()


def test_no_real_processes_were_started(state_manager, fake_subprocess):
    """Whatever the state manager shelled out to was intercepted (recorded, not executed)."""
    assert isinstance(fake_subprocess.commands, list)
    # Characterization: today construction runs the power-save script.
    assert any("powersave_control.sh" in str(c) for c in fake_subprocess.commands)


def test_construction_touches_the_native_layer(state_manager, zyncore):
    assert zyncore.call_count() > 0


# ---------------------------------------------------------------------------
# Chains
# ---------------------------------------------------------------------------

@pytest.fixture
def chains(state_manager):
    return state_manager.chain_manager


def test_initial_chains(chains):
    # chain 0 is the main (audio) chain created by the state manager
    assert chains.get_chain(0) is not None
    assert chains.get_chain_count() >= 1


def test_add_and_remove_midi_chain(chains):
    before = chains.get_chain_count()
    cid = chains.add_chain(5, midi_chan=3)
    assert cid == 5
    assert chains.get_chain(5) is not None
    assert chains.get_chain_count() == before + 1
    assert 5 in chains.get_chain_ids_by_midi_chan(3)
    assert chains.remove_chain(5)
    assert chains.get_chain(5) is None
    assert chains.get_chain_count() == before


def test_chain_added_signal(chains):
    import threading
    from zyngine.zynthian_signal_manager import zynsigman
    got = threading.Event()

    def cb(**kw):
        got.set()

    zynsigman.register(zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_CHAIN, cb)
    try:
        chains.add_chain(7, midi_chan=1)
        assert got.wait(2.0), "SS_ADD_CHAIN (queued) was not delivered"
    finally:
        zynsigman.unregister(zynsigman.S_CHAIN_MAN, zynsigman.SS_ADD_CHAIN, cb)


def test_chain_ids_are_unique(chains):
    chains.add_chain(10, midi_chan=0)
    chains.add_chain(11, midi_chan=0)
    ids = list(chains.chains)
    assert len(ids) == len(set(ids))


def test_set_active_chain(chains):
    chains.add_chain(12, midi_chan=2)
    chains.set_active_chain_by_id(12)
    assert chains.active_chain.chain_id == 12


# ---------------------------------------------------------------------------
# State / snapshots
# ---------------------------------------------------------------------------

def test_get_state_is_json_serialisable_and_versioned(state_manager):
    import json
    from zynthian_state_schema import ZynthianState
    state = state_manager.get_state()
    json.dumps(state)
    assert state["schema_version"] == ZynthianState["schema_version"]


def test_state_has_every_top_level_key_of_the_schema(state_manager):
    from zynthian_state_schema import ZynthianState
    state = state_manager.get_state()
    optional = {"engine_config"}  # only present when an engine has extended configuration
    missing = set(ZynthianState) - optional - set(state)
    assert not missing, f"state is missing documented keys: {sorted(missing)}"


def test_snapshot_save_load_roundtrip(state_manager, zynthian_dirs):
    chains = state_manager.chain_manager
    chains.add_chain(3, midi_chan=4)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "roundtrip.zss")
    state_manager.save_snapshot(path)

    chains.remove_chain(3)
    assert chains.get_chain(3) is None

    assert state_manager.load_snapshot(path) is not False
    assert chains.get_chain(3) is not None
    assert 3 in chains.get_chain_ids_by_midi_chan(4)


# --- slow update callbacks ----------------------------------------------------------------------------------
def test_slow_update_callback_is_added(state_manager):
    def cb():
        pass
    before = len(state_manager.slow_update_callbacks)
    state_manager.add_slow_update_callback(1.0, cb)
    try:
        assert len(state_manager.slow_update_callbacks) == before + 1
        assert state_manager.slow_update_callbacks[-1][:2] == [1.0, cb]
    finally:
        state_manager.slow_update_callbacks[:] = [c for c in state_manager.slow_update_callbacks if c[1] is not cb]


# remove_slow_update_callback() once never removed anything (loop variable shadowed the parameter;
# fixed in 7ed6003b). These two tests guard against a regression.


def test_slow_update_callback_is_removed(state_manager):
    def cb():
        pass
    before = len(state_manager.slow_update_callbacks)
    state_manager.add_slow_update_callback(1.0, cb)
    try:
        state_manager.remove_slow_update_callback(cb)
        assert len(state_manager.slow_update_callbacks) == before
    finally:
        state_manager.slow_update_callbacks[:] = [c for c in state_manager.slow_update_callbacks if c[1] is not cb]


def test_adding_a_slow_update_callback_twice_keeps_one(state_manager):
    def cb():
        pass
    before = len(state_manager.slow_update_callbacks)
    try:
        state_manager.add_slow_update_callback(1.0, cb)
        state_manager.add_slow_update_callback(2.0, cb)
        assert len(state_manager.slow_update_callbacks) == before + 1
    finally:
        state_manager.slow_update_callbacks[:] = [c for c in state_manager.slow_update_callbacks if c[1] is not cb]


# ---------------------------------------------------------------------------
# ZS3 restore of chain MIDI inputs
# ---------------------------------------------------------------------------

def test_zs3_restore_feeds_a_chain_from_its_own_router_output(state_manager):
    """A saved MIDI input naming another chain's router output (e.g. the zmop changed) is replaced by the chain's
    own: else the chain plays the other chain's MIDI and nothing of its own"""
    cm = state_manager.chain_manager
    cm.add_chain(1, midi_chan=0)
    cm.add_chain(2, midi_chan=1)
    chain1, chain2 = cm.get_chain(1), cm.get_chain(2)
    assert chain1.zmop_index != chain2.zmop_index
    own1, own2 = (f"ZynMidiRouter:ch{c.zmop_index}_out" for c in (chain1, chain2))
    state_manager.save_zs3("zs3-0")
    state_manager.zs3["zs3-0"]["chains"][1]["midi_in"] = [own2]  # stale: chain 2's router output
    state_manager.load_zs3("zs3-0", autoconnect=False)
    assert chain1.midi_in == [own1]
    assert chain2.midi_in == [own2]


def test_router_midi_inputs_are_fixed_and_others_kept(state_manager):
    import types
    fix = state_manager.fix_chain_router_midi_in
    chain = types.SimpleNamespace(chain_id=3, zmop_index=4)
    assert fix(chain, ["ZynMidiRouter:ch1_out", "MIDI-IN", "ZynMidiRouter:ch4_out"]) == ["ZynMidiRouter:ch4_out",
                                                                                         "MIDI-IN"]
    no_zmop = types.SimpleNamespace(chain_id=3, zmop_index=None)
    assert fix(no_zmop, ["ZynMidiRouter:ch1_out", "MIDI-IN"]) == ["MIDI-IN"]


# ---------------------------------------------------------------------------
# ZS3 restore option of the audio levels (ALSA mixer) processor: issue #1827
# ---------------------------------------------------------------------------

@pytest.fixture
def alsa_proc_id():
    from zyngine.zynthian_state_manager import ALSA_ID
    return ALSA_ID


def alsa_restore(state_manager, zs3_id, alsa_proc_id):
    return state_manager.zs3[zs3_id]["processors"].get(alsa_proc_id, {}).get("restore")


def test_explicit_audio_levels_restore_survives_resaving(state_manager, alsa_proc_id):
    """With the global setting OFF, an explicit ON override must not be lost when the ZS3 is saved again"""
    if alsa_proc_id not in state_manager.chain_manager.processors:
        pytest.skip("No audio levels processor")
    state_manager.save_zs3("zs3-1", "test")
    state_manager.zs3["zs3-1"]["processors"][alsa_proc_id]["restore"] = True
    state_manager.save_zs3("zs3-1")
    assert alsa_restore(state_manager, "zs3-1", alsa_proc_id) is True
    state_manager.zs3["zs3-1"]["processors"][alsa_proc_id]["restore"] = False
    state_manager.save_zs3("zs3-1")
    assert alsa_restore(state_manager, "zs3-1", alsa_proc_id) is False


def test_last_state_uses_the_audio_levels_option_of_the_last_zs3(state_manager, alsa_proc_id):
    if alsa_proc_id not in state_manager.chain_manager.processors:
        pytest.skip("No audio levels processor")
    state_manager.save_zs3("zs3-1", "test")
    state_manager.zs3["zs3-1"]["processors"][alsa_proc_id]["restore"] = False
    state_manager.last_zs3_id = "zs3-1"
    state_manager.save_zs3("zs3-0")
    assert alsa_restore(state_manager, "zs3-0", alsa_proc_id) is False
    # Last ZS3 without override => zs3-0 uses the global setting too
    del state_manager.zs3["zs3-1"]["processors"][alsa_proc_id]["restore"]
    state_manager.save_zs3("zs3-0")
    assert alsa_restore(state_manager, "zs3-0", alsa_proc_id) is None
    # Regular processors keep zs3-0's own options
    state_manager.last_zs3_id = None
    state_manager.zs3["zs3-0"]["processors"][alsa_proc_id]["restore"] = True
    state_manager.save_zs3("zs3-0")
    assert alsa_restore(state_manager, "zs3-0", alsa_proc_id) is True


def test_is_global_proc_id(state_manager):
    from zyngine.zynthian_state_manager import ALSA_ID, MAIN_MIXBUS_ID
    assert state_manager.is_global_proc_id(ALSA_ID)
    assert state_manager.is_global_proc_id(str(ALSA_ID))
    assert not state_manager.is_global_proc_id(MAIN_MIXBUS_ID)
    assert not state_manager.is_global_proc_id(1)
    assert not state_manager.is_global_proc_id("bad")


class FakeOscServer:
    def __init__(self):
        self.sent = []

    def send(self, target, path, *args):
        self.sent.append((target, path, args))


def test_osc_status_query_reports_busy_and_idle(state_manager):
    import os
    server = FakeOscServer()
    state_manager.clear_busy()
    assert state_manager.osc_status_reply(server, "src", "BUSY")
    assert server.sent[-1] == ("src", "/STATUS/BUSY", (os.getpid(), 0, "", "", ""))
    state_manager.start_busy("start_aeolus", "Starting Aeolus", "details")
    state_manager.start_busy("add_chain")
    state_manager.osc_status_reply(server, "src", "BUSY")
    assert server.sent[-1] == ("src", "/STATUS/BUSY",
                               (os.getpid(), 1, "add_chain,start_aeolus", "Starting Aeolus", "details"))
    state_manager.clear_busy()
    assert not state_manager.osc_status_reply(server, "src", "OTHER")
    assert len(server.sent) == 2


def test_tk_osc_callback_answers_the_status_query_while_busy(state_manager):
    # Answered from the OSC callback, before the "busy: CUIA ignored" check
    import os
    from zyngui.zynthian_gui import zynthian_gui
    g = zynthian_gui.__new__(zynthian_gui)
    g.state_manager = state_manager
    g.osc_server = FakeOscServer()
    state_manager.start_busy("start_aeolus")
    try:
        g.osc_cb_all("/status/busy", [], "", type("Src", (), {"url": "osc.udp://x:1/"})())
        assert g.osc_server.sent[-1][1:] == ("/STATUS/BUSY", (os.getpid(), 1, "start_aeolus", "", ""))
    finally:
        state_manager.clear_busy()


def test_snapshot_round_trip_keeps_zctrl_pages(state_manager, zynthian_dirs):
    """Chain controller pages (docs/chain-controller-pages.md) are in the chain's state: saved and
    loaded with the snapshot, references to missing processors kept"""
    chains = state_manager.chain_manager
    main = chains.get_chain(0)
    mixer = main.get_processors()[0]
    symbol = next(iter(mixer.controllers_dict))
    rp = main.zctrl_pages
    rp.assign(mixer.controllers_dict[symbol], 0, 3)
    rp.rename_page(0, "Main")
    chains.add_chain(3, midi_chan=4)
    chains.get_chain(3).zctrl_pages.set_state([{"name": "Later", "slots": [[99, "cutoff"]]}])
    state = state_manager.get_state()
    assert state["chains"][0]["zctrl_pages"][0]["slots"][3] == [mixer.id, symbol]
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "zctrl_pages.zss")
    state_manager.save_snapshot(path)

    rp.set_state([])
    chains.remove_chain(3)
    assert state_manager.load_snapshot(path) is not False
    main = chains.get_chain(0)
    assert [p.name for p in main.zctrl_pages.pages] == ["Main"]
    assert main.zctrl_pages.zctrls(0)[3] is main.get_processors()[0].controllers_dict[symbol]
    assert chains.get_chain(3).zctrl_pages.pages[0].slots[0] == (99, "cutoff")


def test_snapshot_merge_maps_zctrl_page_references(state_manager, zynthian_dirs):
    """A merged snapshot's processors get new ids: the chain controller pages' references follow (or are
    cleared when their processor isn't in the snapshot)"""
    chains = state_manager.chain_manager
    chains.add_chain(3, midi_chan=4)
    chains.get_chain(3).zctrl_pages.set_state([{"name": "Gone", "slots": [[99, "cutoff"]]}])
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge.zss")
    state_manager.save_snapshot(path)
    assert state_manager.load_snapshot(path, merge=True) is not False
    merged = [c for cid, c in chains.chains.items() if cid not in (0, 3)]
    assert merged and merged[0].zctrl_pages.pages[0].name == "Gone"
    assert merged[0].zctrl_pages.pages[0].slots[0] is None


def test_snapshot_merge_maps_chain_controller_references(state_manager, zynthian_dirs, monkeypatch):
    """A merged snapshot's processors get new ids: the chain controllers' references (the chain
    state's "zctrls") follow; references to processors not in the snapshot are dropped"""
    import json
    chains = state_manager.chain_manager
    chains.add_chain(3, midi_chan=4)
    path = zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge_zctrls.zss"
    state_manager.save_snapshot(str(path))
    snapshot = json.loads(path.read_text())
    snapshot["chains"]["3"]["slots"] = [{"7": "XY"}]
    snapshot["chains"]["3"]["zctrls"] = [[7, "cutoff"], [99, "gone"]]
    path.write_text(json.dumps(snapshot))
    seen = {}
    monkeypatch.setattr(chains, "set_state", lambda state, engine_config, merge: seen.update(state))
    assert state_manager.load_snapshot(str(path), merge=True) is not False
    (chain_state,) = seen.values()
    (new_id,) = chain_state["slots"][0]
    assert new_id != 7
    assert chain_state["zctrls"] == [[new_id, "cutoff"]]


# --- ZS3 ids -------------------------------------------------------------------------------------------------

def test_new_zs3_after_clean_all_survives_a_snapshot_save(state_manager, zynthian_dirs):
    """With no ZS3 left (clean_all), a new ZS3 took the id zs3-0, the snapshot's own state ("Last state"):
    save_snapshot() overwrote it and the new ZS3 was lost."""
    state_manager.clean_all()
    assert state_manager.zs3 == {}
    state_manager.save_zs3(None, "Verse")
    (zs3_id,) = state_manager.get_zs3_ids()
    assert zs3_id != "zs3-0"
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "new_zs3.zss")
    state_manager.save_snapshot(path)
    assert state_manager.zs3[zs3_id]["title"] == "Verse"
    assert state_manager.zs3["zs3-0"]["title"] == "Last state"
    assert state_manager.load_snapshot(path) is not False
    assert [state_manager.zs3[zid]["title"] for zid in state_manager.get_zs3_ids()] == ["Verse"]


def test_new_zs3_id_is_never_one_in_use(state_manager):
    """A ZS3 whose title names a lower index than its id (ZS3-1 as zs3-2) hid that id from the next index."""
    state_manager.reset_zs3()
    state_manager.save_zs3("zs3-0", "Last state")
    state_manager.save_zs3("zs3-2", "ZS3-1")
    state_manager.save_zs3()
    assert state_manager.zs3["zs3-2"]["title"] == "ZS3-1"
    assert len(state_manager.get_zs3_ids()) == 2  # zs3-2 and the new one


def test_snapshot_merge_gives_each_chain_its_own_id(state_manager, zynthian_dirs, monkeypatch):
    """A merged snapshot's chains each get their own new chain id: the merged ZS3-0 keeps one chain
    state per merged chain, keyed by the id the chain is created with"""
    chains = state_manager.chain_manager
    chains.add_chain(3, midi_chan=4)
    chains.add_chain(4, midi_chan=5)
    path = str(zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge_two.zss")
    state_manager.save_snapshot(path)
    before = set(chains.chains)
    seen = {}
    load_zs3 = state_manager.load_zs3

    def capture(zs3_state, *args, **kwargs):
        seen.update(zs3_state.get("chains", {}))
        return load_zs3(zs3_state, *args, **kwargs)

    monkeypatch.setattr(state_manager, "load_zs3", capture)
    assert state_manager.load_snapshot(path, merge=True) is not False
    new_ids = set(chains.chains) - before
    assert len(new_ids) == 2
    assert {int(cid) for cid in seen} == new_ids
    assert sorted(cfg["midi_chan"] for cfg in seen.values()) == [4, 5]


def test_snapshot_merge_ignores_zs3_chains_not_in_the_snapshot(state_manager, zynthian_dirs):
    """A chain in the merged snapshot's ZS3-0 but not in its chains (a hand-edited or foreign
    snapshot; our own saves purge those) is ignored: the other chains are merged"""
    import json
    chains = state_manager.chain_manager
    chains.add_chain(3, midi_chan=4)
    path = zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge_orphan.zss"
    state_manager.save_snapshot(str(path))
    snapshot = json.loads(path.read_text())
    snapshot["zs3"]["zs3-0"]["chains"]["9"] = {"midi_chan": 7, "audio_out": [0]}
    path.write_text(json.dumps(snapshot))
    before = set(chains.chains)
    assert state_manager.load_snapshot(str(path), merge=True) is not None
    new_ids = set(chains.chains) - before
    assert len(new_ids) == 1


def test_snapshot_merge_maps_routing_references(state_manager, zynthian_dirs, fake_autoconnect, monkeypatch):
    """A merged snapshot's chains and processors get new ids: the ZS3-0 audio and MIDI outputs to
    merged chains and the sidechain outputs to merged processors follow; outputs to Main (chain 0)
    and to ports keep their meaning; outputs to chains or processors not in the snapshot are dropped"""
    import json
    from tests.integration.test_synth_audio_input import FakeSynth, info
    chains = state_manager.chain_manager
    chains.get_engine_info()
    monkeypatch.setitem(chains.engine_info, "XF", dict(info("Fake Reverb", FakeSynth), TYPE="Audio Effect"))
    fake_autoconnect.acquire_lock.return_value = True
    chains.add_chain(3, midi_chan=4)
    chains.add_chain(4, midi_chan=5)
    fx = chains.add_processor(4, "XF")
    path = zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "merge_routes.zss"
    state_manager.save_snapshot(str(path))
    snapshot = json.loads(path.read_text())
    zs3_chain = snapshot["zs3"]["zs3-0"]["chains"]["3"]
    zs3_chain["audio_out"] = [0, 4, "system:playback_1", [fx.id, "sc_in"], [999, "sc_in"], 77]
    zs3_chain["midi_out"] = [4, 77, "Some Device:in"]
    path.write_text(json.dumps(snapshot))
    before = set(chains.chains)
    assert state_manager.load_snapshot(str(path), merge=True) is not None
    new_ids = set(chains.chains) - before
    (new_4,) = [cid for cid in new_ids if any(p.eng_code == "XF" for p in chains.get_chain(cid).get_processors())]
    (new_3,) = new_ids - {new_4}
    (new_fx,) = [p for p in chains.get_chain(new_4).get_processors() if p.eng_code == "XF"]
    assert new_fx.id != fx.id
    assert chains.get_chain(new_3).audio_out == [0, new_4, "system:playback_1", f"{new_fx.jackname}:sc_in"]
    assert chains.get_chain(new_3).midi_out == [new_4, "Some Device:in"]


def test_zs3_sidechain_output_to_a_removed_processor_is_dropped(state_manager, fake_autoconnect, monkeypatch):
    """A ZS3 saved with a sidechain output to a processor removed since (its chain removed: the
    ZS3 keeps the other chain's output) loads: the output is dropped, the others are restored"""
    from tests.integration.test_synth_audio_input import FakeSynth, info
    chains = state_manager.chain_manager
    chains.get_engine_info()
    monkeypatch.setitem(chains.engine_info, "XF", dict(info("Fake Reverb", FakeSynth), TYPE="Audio Effect"))
    fake_autoconnect.acquire_lock.return_value = True
    chains.add_chain(3, midi_chan=4)
    chains.add_chain(4, midi_chan=5)
    fx = chains.add_processor(4, "XF")
    sidechain = f"{fx.jackname}:sc_in"
    fake_autoconnect.get_sidechain_portnames.return_value = [sidechain]
    chains.get_chain(3).audio_out = [0, sidechain]
    state_manager.save_zs3("zs3-1")
    assert state_manager.zs3["zs3-1"]["chains"][3]["audio_out"] == [0, [fx.id, "sc_in"]]
    chains.remove_chain(4)
    assert state_manager.load_zs3("zs3-1")
    assert chains.get_chain(3).audio_out == [0]


def test_chain_controllers_are_the_pages_flat_view(state_manager):
    """chain.zctrls is the flat view of the chain's pages (slot n % 4 of page n // 4); the
    toggle adds to the first free slot; remove_all_processors clears the pages"""
    main = state_manager.chain_manager.get_chain(0)
    mixer = main.get_processors()[0]
    zs = list(mixer.controllers_dict.values())[:6]
    for z in zs[:5]:
        main.toggle_zctrl(z)
    assert main.zctrls == tuple(zs[:5])
    assert [p.name for p in main.zctrl_pages.pages] == ["Controllers 1", "Controllers 2"]
    main.toggle_zctrl(zs[1])
    assert main.zctrls == (zs[0], None, zs[2], zs[3], zs[4])
    assert main.get_zctrls_state() == [[mixer.id, z.symbol] for z in (zs[0], zs[2], zs[3], zs[4])]
    main.toggle_zctrl(zs[5])
    assert main.zctrls[1] is zs[5]
    main.zctrls = [zs[3]]
    assert main.zctrls == (zs[3],)
    main.clean_zctrls()
    assert main.zctrls == () and main.zctrl_pages.pages == []


def test_old_snapshot_chain_controllers_become_pages(state_manager, zynthian_dirs):
    """A snapshot with upstream's "zctrls" only (no pages): pages of 4 in order; saved again it
    has both, and an older zynthian reads "zctrls" (the filled slots in order)"""
    import json
    chains = state_manager.chain_manager
    main = chains.get_chain(0)
    mixer = main.get_processors()[0]
    symbols = list(mixer.controllers_dict)[:5]
    path = zynthian_dirs["ZYNTHIAN_MY_DATA_DIR"] / "snapshots" / "old_zctrls.zss"
    state_manager.save_snapshot(str(path))
    snapshot = json.loads(path.read_text())
    snapshot["chains"]["0"].pop("zctrl_pages", None)
    snapshot["chains"]["0"]["zctrls"] = [[mixer.id, s] for s in symbols]
    path.write_text(json.dumps(snapshot))
    assert state_manager.load_snapshot(str(path)) is not False
    main = chains.get_chain(0)
    mixer = main.get_processors()[0]
    assert [p.name for p in main.zctrl_pages.pages] == ["Controllers 1", "Controllers 2"]
    assert main.zctrls == tuple(mixer.controllers_dict[s] for s in symbols)
    main.zctrl_pages.assign(None, 0, 1)
    state = state_manager.get_state()["chains"][0]
    assert state["zctrls"] == [[mixer.id, s] for s in symbols if s != symbols[1]]
    assert state["zctrl_pages"][0]["slots"][1] is None
