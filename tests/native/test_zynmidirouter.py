"""ZynMidiRouter behaviour, checked on the REAL compiled library (TOUCH_ONLY build, dummy jackd).

MIDI goes in through a JACK port (``dev0_in``) and is observed on the router's outputs (``chN_out``,
``mod_out``, ...) and in the queue captured for the UI. Expected values were derived from
``zyncoder/zynmidirouter.c`` and confirmed against the running library.

Router vocabulary: a *zmip* is an input (24 devices, seq, step, ctrl, internal), a *zmop* an output
(16 chains, mod, step, ctrl, 24 devices). By default every chain output is routed from every device, but
has NO MIDI channel assigned (``midi_chan = -1``), so nothing flows until the test assigns one.
"""

import ctypes

import pytest

from tests.fakes.zyncore import ROUTER_CONSTANTS

pytestmark = [pytest.mark.native, pytest.mark.jack]

NOTE_ON, NOTE_OFF, CC, PROG, BEND = 0x90, 0x80, 0xB0, 0xC0, 0xE0
ZMOP_MOD = 16
FLAG_DROPPC, FLAG_DROPCC, FLAG_DROPSYS, FLAG_DROPSYSEX, FLAG_DROPNOTE = 1, 2, 4, 8, 16


def note_on(chan, note=60, vel=100):
    return [NOTE_ON | chan, note, vel]


def note_off(chan, note=60):
    return [NOTE_OFF | chan, note, 0]


@pytest.fixture
def lib(router):
    for name in ("zmop_get_note_low", "zmop_get_note_high"):
        getattr(router.lib, name).restype = ctypes.c_ubyte
    return router.lib


# --- the fake must agree with the real library ----------------------------------------------------------
@pytest.mark.parametrize("name,expected", sorted(ROUTER_CONSTANTS.items()))
def test_fake_zyncore_constants_match_the_real_library(lib, name, expected):
    """tests/fakes/zyncore.py hard-codes these; this keeps the fake honest."""
    assert getattr(lib, name)() == expected


# --- ports -----------------------------------------------------------------------------------------------
def test_router_exposes_the_expected_jack_ports(router):
    import jack
    client = jack.Client("portlister", servername=router.server.name, no_start_server=True)
    try:
        ins = {p.shortname for p in client.get_ports("ZynMidiRouter:", is_midi=True, is_input=True)}
        outs = {p.shortname for p in client.get_ports("ZynMidiRouter:", is_midi=True, is_output=True)}
    finally:
        client.close()
    assert ins == {f"dev{i}_in" for i in range(24)} | {"seq_in", "step_in", "ctrl_in"}
    assert outs == ({f"ch{i}_out" for i in range(16)} | {"mod_out", "step_out", "ctrl_out"}
                    | {f"dev{i}_out" for i in range(24)} | {"sync_out"}), "sync_out: the return stages' order"


# --- channel routing ------------------------------------------------------------------------------------
def test_chain_without_midi_channel_gets_nothing(router, lib):
    router.listen("ch0")
    assert router.send(note_on(0)) == {}


def test_chain_receives_only_its_own_midi_channel(router, lib):
    """Not in active-chain mode: a chain with MIDI channel 3 passes channel 3 and drops the rest."""
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 3)
    assert router.send(note_on(3)) == {"ch0": [bytes(note_on(3))]}
    assert router.send(note_on(4)) == {}


def test_each_chain_gets_its_own_channel(router, lib):
    router.listen("ch0", "ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 0)
    lib.zmop_set_midi_chan(1, 1)
    assert router.send(note_on(0), note_on(1)) == {"ch0": [bytes(note_on(0))], "ch1": [bytes(note_on(1))]}


def test_active_chain_mode_sends_everything_to_the_active_chain_translated(router, lib):
    """Keyboard input (active-chain flag) goes to the active chain only, on that chain's channel."""
    router.listen("ch0", "ch1")
    lib.zmop_set_midi_chan(0, 3)
    lib.zmop_set_midi_chan(1, 5)
    lib.set_active_chain(1)
    assert router.send(note_on(9)) == {"ch1": [bytes(note_on(5))]}
    lib.set_active_chain(0)
    assert router.send(note_on(9)) == {"ch0": [bytes(note_on(3))]}


def test_active_chain_none_drops_keyboard_notes(router, lib):
    router.listen("ch0")
    lib.zmop_set_midi_chan(0, 0)
    lib.set_active_chain(-1)
    assert router.send(note_on(0)) == {}


def test_notes_pressed_on_one_chain_are_released_there_after_active_chain_change(router, lib):
    """Note-off must follow its note-on even if the active chain changed in between (no stuck notes)."""
    router.listen("ch0", "ch1")
    lib.zmop_set_midi_chan(0, 0)
    lib.zmop_set_midi_chan(1, 1)
    lib.set_active_chain(0)
    assert router.send(note_on(0)) == {"ch0": [bytes(note_on(0))]}
    lib.set_active_chain(1)
    assert router.send(note_off(0)) == {"ch0": [bytes(note_off(0))]}
    assert router.send(note_on(0)) == {"ch1": [bytes(note_on(1))]}


def test_a_held_notes_note_off_passes_a_chain_channel_change(router, lib):
    """A sequence on channel 1 plays into a chain on channel 1; the chain changes to channel 2 while the note
    sounds: the note-off (still on channel 1) ends the note, on the channel the note-on went out on. Other
    channel 1 events are dropped from then on, a note-off of a key not sounding too."""
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 0)
    assert router.send(note_on(0, 60), note_on(0, 64)) == {"ch0": [bytes(note_on(0, 60)), bytes(note_on(0, 64))]}
    lib.zmop_set_midi_chan(0, 1)
    assert router.send(note_off(0, 60)) == {"ch0": [bytes(note_off(0, 60))]}
    assert router.send(note_on(0, 62), note_off(0, 61)) == {}
    assert router.send(note_off(0, 64)) == {"ch0": [bytes(note_off(0, 64))]}
    assert router.send(note_off(0, 64)) == {}, "ended: a second note-off is dropped"
    assert router.send(note_on(1, 60)) == {"ch0": [bytes(note_on(1, 60))]}


def test_a_note_off_ends_only_the_chain_where_its_note_sounds(router, lib):
    """Two chains on channels 1 and 2 hold the same key; the second changes to channel 3: channel 1's note-off
    ends the first chain's note only, channel 2's the second's (on channel 2, its note-on's)"""
    router.listen("ch0", "ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 0)
    lib.zmop_set_midi_chan(1, 1)
    router.send(note_on(0), note_on(1))
    lib.zmop_set_midi_chan(1, 2)
    assert router.send(note_off(0)) == {"ch0": [bytes(note_off(0))]}
    assert router.send(note_off(1)) == {"ch1": [bytes(note_off(1))]}


def test_active_chain_mode_a_held_notes_note_off_goes_out_on_its_note_ons_channel(router, lib):
    """Keyboard input: the active chain changes its channel from 4 to 6 while a key is held: the note-off goes
    out on channel 4 (a synth keying its voices by channel matches it), the next note on channel 6"""
    router.listen("ch0")
    lib.zmop_set_midi_chan(0, 3)
    lib.set_active_chain(0)
    assert router.send(note_on(9)) == {"ch0": [bytes(note_on(3))]}
    lib.zmop_set_midi_chan(0, 5)
    assert router.send(note_off(9)) == {"ch0": [bytes(note_off(3))]}
    assert router.send(note_on(9)) == {"ch0": [bytes(note_on(5))]}


# --- routing zmip => zmop -------------------------------------------------------------------------------
def test_unrouting_an_input_stops_it_reaching_a_chain(router, lib):
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 0)
    assert router.send(note_on(0)) != {}
    lib.zmop_set_route_from(0, 0, 0)
    assert router.send(note_on(0)) == {}
    lib.zmop_set_route_from(0, 0, 1)
    assert router.send(note_on(0)) != {}


# --- note range & transpose -----------------------------------------------------------------------------
@pytest.fixture
def chain0(router, lib):
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 0)
    return router


def test_note_range_drops_notes_outside(chain0, lib):
    lib.zmop_set_note_low(0, 50)
    lib.zmop_set_note_high(0, 70)
    assert chain0.send(note_on(0, 60)) == {"ch0": [bytes(note_on(0, 60))]}
    assert chain0.send(note_on(0, 49)) == {}
    assert chain0.send(note_on(0, 71)) == {}


def test_transpose_octave_and_semitone(chain0, lib):
    lib.zmop_set_transpose_octave(0, 1)
    lib.zmop_set_transpose_semitone(0, 2)
    assert chain0.send(note_on(0, 60)) == {"ch0": [bytes(note_on(0, 74))]}


def test_note_off_uses_the_transpose_of_its_note_on(chain0, lib):
    """Changing transpose while a note is held must not leave a hanging note."""
    lib.zmop_set_transpose_octave(0, 1)
    assert chain0.send(note_on(0, 60)) == {"ch0": [bytes(note_on(0, 72))]}
    lib.zmop_set_transpose_octave(0, -1)
    assert chain0.send(note_off(0, 60)) == {"ch0": [bytes(note_off(0, 72))]}


def test_transpose_out_of_range_drops_the_note(chain0, lib):
    lib.zmop_set_transpose_octave(0, 5)
    assert chain0.send(note_on(0, 100)) == {}


def test_global_transpose_adds_to_chain_transpose(chain0, lib):
    lib.set_global_transpose(2)
    lib.zmop_set_transpose_semitone(0, 1)
    assert chain0.send(note_on(0, 60)) == {"ch0": [bytes(note_on(0, 63))]}


# --- drop flags -----------------------------------------------------------------------------------------
def test_drop_cc_blocks_cc_unless_explicitly_routed(chain0, lib):
    lib.zmop_set_flag_dropcc(0, 1)
    assert chain0.send([CC, 7, 100]) == {}
    routed = (ctypes.c_ubyte * 128)()
    routed[7] = 1
    lib.zmop_set_cc_route(0, routed)
    assert chain0.send([CC, 7, 100]) == {"ch0": [bytes([CC, 7, 100])]}
    assert chain0.send([CC, 8, 100]) == {}


def test_drop_program_change(chain0, lib):
    assert chain0.send([PROG, 5]) == {"ch0": [bytes([PROG, 5])]}
    lib.zmop_set_flag_droppc(0, 1)
    assert chain0.send([PROG, 5]) == {}


def test_drop_notes_keeps_other_events(chain0, lib):
    lib.zmop_set_flag_dropnote(0, 1)
    assert chain0.send(note_on(0), [CC, 7, 1]) == {"ch0": [bytes([CC, 7, 1])]}


# --- MIDI event filter / mapping (set by MidiFilterRule) --------------------------------------------------
def test_event_ignore_rule_drops_only_that_event(chain0, lib):
    lib.set_midi_filter_event_ignore(0xB, 0, 7)
    assert chain0.send([CC, 7, 100]) == {}
    assert chain0.send([CC, 8, 100]) == {"ch0": [bytes([CC, 8, 100])]}
    lib.reset_midi_filter_event_map()
    assert chain0.send([CC, 7, 100]) == {"ch0": [bytes([CC, 7, 100])]}


def test_event_map_rewrites_cc_number(chain0, lib):
    lib.set_midi_filter_event_map(0xB, 0, 7, 0xB, 0, 74)
    assert chain0.send([CC, 7, 100]) == {"ch0": [bytes([CC, 74, 100])]}


def test_midi_filter_rule_text_drives_the_real_router(chain0, lib, monkeypatch):
    """End to end: the production parser (zynthian_midi_filter) calling the real library."""
    from zyngine import zynthian_midi_filter as mf
    monkeypatch.setattr(mf, "lib_zyncore", lib)
    # The channel in the rule text is passed to the library unchanged, so it is 0-based: CH#0 is MIDI channel 1.
    mf.MidiFilterRule("IGNORE CH#1 CC#7")
    assert chain0.send([CC, 7, 100]) != {}  # channel 1 (CH#0) is not affected
    mf.MidiFilterRule("IGNORE CH#0 CC#7")
    assert chain0.send([CC, 7, 100]) == {}
    assert chain0.send([CC, 8, 100]) != {}


# --- UI capture ------------------------------------------------------------------------------------------
def test_device_events_are_captured_for_the_ui_with_device_index(chain0, lib):
    chain0.send(note_on(2, 64, 90))
    assert chain0.ui_events() == [(0, NOTE_ON | 2, 64, 90)]


def test_ui_reserved_channels_are_captured_but_not_routed(chain0, lib):
    lib.zmip_set_ui_midi_chans(0, 1 << 0)  # channel 1 reserved for the UI
    assert chain0.send(note_on(0)) == {}
    assert chain0.ui_events() == [(0, NOTE_ON, 60, 100)]


# --- system messages -------------------------------------------------------------------------------------
SYSEX = [0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7]


def test_sysex_is_not_sent_to_chains_by_default(chain0, lib):
    assert lib.zmip_get_flag_sysex(0) == 0
    assert chain0.send(SYSEX) == {}


def test_sysex_reaches_chain_when_enabled_on_the_input(chain0, lib):
    lib.zmip_set_flag_sysex(0, 1)
    assert lib.zmip_get_flag_sysex(0) == 1
    assert chain0.send(SYSEX) == {"ch0": [bytes(SYSEX)]}
    # The output's own drop flag still wins
    lib.zmop_set_flag_dropsysex(0, 1)
    assert chain0.send(SYSEX) == {}


def test_sysex_longer_than_a_short_message_is_passed_whole(chain0, lib):
    lib.zmip_set_flag_sysex(0, 1)
    sysex = [0xF0, 0x44] + [i & 0x7F for i in range(700)] + [0xF7]
    assert chain0.send(sysex) == {"ch0": [bytes(sysex)]}


def test_sysex_in_multitimbral_mode_goes_to_all_routed_chains(router, lib):
    router.listen("ch0", "ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(0, 3)
    lib.zmop_set_midi_chan(1, 5)
    lib.zmip_set_flag_sysex(0, 1)
    assert router.send(SYSEX) == {"ch0": [bytes(SYSEX)], "ch1": [bytes(SYSEX)]}


def test_sysex_in_active_chain_mode_goes_to_the_active_chain_only(router, lib):
    router.listen("ch0", "ch1")
    lib.zmop_set_midi_chan(0, 3)
    lib.zmop_set_midi_chan(1, 5)
    lib.zmip_set_flag_sysex(0, 1)
    lib.set_active_chain(1)
    assert router.send(SYSEX) == {"ch1": [bytes(SYSEX)]}
    lib.set_active_chain(0)
    assert router.send(SYSEX) == {"ch0": [bytes(SYSEX)]}


# --- direct send (used by the Python side to inject MIDI) -------------------------------------------------
def test_internal_direct_send_reaches_the_chains(chain0, lib):
    """zmip_send_* on the internal input (ZMIP_FAKE_INT) is how Python injects MIDI into the router.

    Only inputs created with FLAG_ZMIP_DIRECTIN have a ring buffer; calling zmip_send_* on a plain device
    input (e.g. 0) dereferences NULL and segfaults the process (zyncoder bug, see tests/README.md),
    so this test deliberately uses the internal input."""
    chain0.rec.clear()
    assert lib.zmip_send_note_on(lib.zmip_get_int_index(), 0, 62, 90) == 1
    chain0.runner.run(2048)
    assert [d for _, d in chain0.rec.midi["ch0"]] == [bytes(note_on(0, 62, 90))]


# --- step sequencer record input (ZMOP_STEP: step_out and the step ring, zynseq) ----------------------------------
def test_ui_notes_reach_the_step_recorder_only_with_the_autoconnect_route(router, lib):
    """MIDI sent by the UI (ui_send_note_on: ctrldev drivers that take the device's MIDI from the
    chains and play the notes themselves, the websocket keyboard) goes into ZMIP_FAKE_UI, which
    init_zyncore routes to the chain zmops only, not to step_out (zynseq's record input).
    zynautoconnect adds that route (ZMIP_UI_INDEX: ZMIP_CTRL + 1, zyncore has no getter)."""
    from zyngine.zynthian_chain_manager import ZMIP_UI_INDEX
    router.listen("step")
    zmop_step = lib.zmop_get_step_index()
    zmip_ui = lib.zmip_get_ctrl_index() + 1
    assert zmip_ui == ZMIP_UI_INDEX

    def ui_note():
        router.rec.clear()
        assert lib.ui_send_note_on(0, 64, 90) == 1
        router.runner.run(2048)
        return [d for _, d in router.rec.midi["step"]]

    assert lib.zmop_get_route_from(zmop_step, zmip_ui) == 0
    assert ui_note() == []
    assert lib.zmop_set_route_from(zmop_step, zmip_ui, 1) == 1
    assert ui_note() == [bytes(note_on(0, 64, 90))]


# --- the step ring (zmop_get_step_ring: what goes to step_out, frame-stamped, for zynseq) ----------------
from tests.native.stepring import (RingReader, step_ring_address, ZYNRING_MIDI_MASTER, ZYNRING_MIDI_MPE,
                                   ZYNRING_MIDI_NO_ZMIP)


@pytest.fixture
def ring(router, lib):
    reader = RingReader(step_ring_address(lib))
    reader.attach()
    try:
        yield reader
    finally:
        reader.detach()
        lib.zmip_set_mpe_zones(0, 0, 0)
        lib.set_midi_master_chan(-1)


def ring_send(router, ring, *events, via="dev0_in"):
    """Events into a router input at known frames: [(frame, zmip, flags, bytes)] the ring got, and the frames"""
    router._connect_input(via)
    ring.drain()
    start = router.runner.frame_time + 512 + 37
    frames = [start + 100 * i for i in range(len(events))]
    router.src.schedule([(f, bytes(ev)) for f, ev in zip(frames, events)])
    router.runner.run(FRAMES_PER_SEND)
    assert router.src.late == 0
    return ring.drain(), frames


FRAMES_PER_SEND = 2048


def test_no_reader_no_records(router, lib):
    router.listen("ch0")
    reader = RingReader(step_ring_address(lib))
    reader.detach()
    pushed = reader.hdr.pushed
    router.send(note_on(0))
    assert reader.hdr.pushed == pushed


def test_events_reach_the_ring_at_their_frame_with_step_out_unconnected(router, lib, ring):
    router.listen("ch0")
    got, frames = ring_send(router, ring, note_on(2, 64, 90), note_off(2, 64), [CC | 2, 74, 33])
    assert got == [(frames[0], 0, 0, bytes(note_on(2, 64, 90))), (frames[1], 0, 0, bytes(note_off(2, 64))),
                   (frames[2], 0, 0, bytes([CC | 2, 74, 33]))]
    pushed, dropped = ctypes.c_uint32(), ctypes.c_uint32()
    assert lib.zmop_get_step_ring_info(ctypes.byref(pushed), ctypes.byref(dropped)) == 1
    assert pushed.value >= 3 and dropped.value == 0


def test_step_out_still_delivers_to_a_connected_client(router, lib, ring):
    """webconf's MIDI log listens on step_out: the JACK port gets what the ring gets"""
    router.listen("step")
    router.rec.clear()
    got, frames = ring_send(router, ring, note_on(0, 61))
    assert [d for _, d in router.rec.midi["step"]] == [bytes(note_on(0, 61))]
    assert [g[3] for g in got] == [bytes(note_on(0, 61))]


def test_the_routes_and_filters_apply_as_for_step_out(router, lib, ring):
    router.listen("ch0")
    zmop_step = lib.zmop_get_step_index()
    # an input not routed to zmop_step (zynseq_input_exclude_ports)
    lib.zmop_set_route_from(zmop_step, 0, 0)
    assert ring_send(router, ring, note_on(0))[0] == []
    lib.zmop_set_route_from(zmop_step, 0, 1)
    # the master channel: to the UI only
    lib.set_midi_master_chan(5)
    assert ring_send(router, ring, note_on(5))[0] == []
    lib.set_midi_master_chan(-1)
    # channels reserved for the UI, CCs for the UI only
    lib.zmip_set_ui_midi_chans(0, 1 << 3)
    assert ring_send(router, ring, note_on(3))[0] == []
    lib.zmip_set_ui_midi_chans(0, 0)
    lib.zmip_set_cc_ui_only(0, 1, 20, 1)
    assert ring_send(router, ring, [CC | 1, 20, 5])[0] == []
    lib.zmip_reset_cc_ui_only(0)
    # SysEx (step_out drops it), clock and active sense (the router drops them)
    assert ring_send(router, ring, [0xF0, 0x7D, 0x01, 0xF7], [0xF8], [0xFE])[0] == []
    router.ui_events()


def test_direct_step_sends_reach_the_ring_at_the_cycles_last_frame(router, lib, ring):
    router.listen("ch0")
    ring.drain()
    assert lib.zynstep_send_note_on(4, 70, 80) == 1
    router.runner.run(FRAMES_PER_SEND)
    got = ring.drain()
    assert [(g[1], g[2], g[3]) for g in got] == [(ZYNRING_MIDI_NO_ZMIP, 0, bytes(note_on(4, 70, 80)))]
    period = router.server.period
    assert got[0][0] % period == period - 1


def test_ui_notes_reach_the_ring_with_the_autoconnect_route(router, lib, ring):
    router.listen("ch0")
    zmip_ui = lib.zmip_get_ctrl_index() + 1
    lib.zmop_set_route_from(lib.zmop_get_step_index(), zmip_ui, 1)
    ring.drain()
    assert lib.ui_send_note_on(0, 64, 90) == 1
    router.runner.run(FRAMES_PER_SEND)
    assert [(g[1], g[3]) for g in ring.drain()] == [(zmip_ui, bytes(note_on(0, 64, 90)))]


def test_mpe_devices_mark_their_records(router, lib, ring):
    """zmip_set_mpe_zones: the lower zone's master channel is channel 1 (0), the upper zone's 16 (15)"""
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    assert lib.zmip_set_mpe_zones(0, 15, 0) == 1
    assert lib.zmip_get_mpe_zones(0) == 15
    got, _ = ring_send(router, ring, [BEND | 0, 0, 70], note_on(3), note_on(15))
    assert [g[2] for g in got] == [ZYNRING_MIDI_MPE | ZYNRING_MIDI_MASTER, ZYNRING_MIDI_MPE, ZYNRING_MIDI_MPE]
    assert lib.zmip_set_mpe_zones(0, 7, 7) == 1
    got, _ = ring_send(router, ring, note_on(0), note_on(8), note_on(15))
    assert [g[2] for g in got] == [ZYNRING_MIDI_MPE | ZYNRING_MIDI_MASTER, ZYNRING_MIDI_MPE,
                                   ZYNRING_MIDI_MPE | ZYNRING_MIDI_MASTER]
    assert lib.zmip_set_mpe_zones(0, 15, 1) == 0
    assert lib.zmip_set_mpe_zones(0, 0, 0) == 1
    got, _ = ring_send(router, ring, note_on(0))
    assert [g[2] for g in got] == [0]
    lib.zmip_set_flag_active_chain(0, 1)


def test_the_midi_master_channel_does_not_apply_to_an_mpe_devices_zone(router, lib, ring):
    """zynthian's MIDI master channel is dropped from every input (captured for the UI), except on the channels of
    an MPE device's zone: there it is the zone's master or a member channel, routed and recorded as the others"""
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    try:
        for master, zones in ((0, (15, 0)), (15, (15, 0)), (15, (0, 15)), (7, (7, 7))):
            lib.set_midi_master_chan(master)
            lib.zmop_set_midi_chan(0, master)
            # not an MPE device: the master channel to the UI only
            assert lib.zmip_set_mpe_zones(0, 0, 0) == 1
            router.ui_events()
            assert router.send(note_on(master)) == {}, master
            assert router.ui_events() == [(0, NOTE_ON | master, 60, 100)]
            assert ring_send(router, ring, note_on(master))[0] == []
            # an MPE device: the zone's channel reaches the chain and the ring (and the UI as any device event)
            assert lib.zmip_set_mpe_zones(0, *zones) == 1
            assert router.send(note_on(master)) == {"ch0": [bytes(note_on(master))]}, (master, zones)
            router.ui_events()
            got, _ = ring_send(router, ring, note_on(master))
            assert [g[3] for g in got] == [bytes(note_on(master))] and got[0][2] & ZYNRING_MIDI_MPE
        # a channel outside the device's zones (a lower zone of 3 members: channels 1..4): the master channel
        # applies there
        assert lib.zmip_set_mpe_zones(0, 3, 0) == 1
        lib.set_midi_master_chan(9)
        lib.zmop_set_midi_chan(0, 9)
        router.ui_events()
        assert router.send(note_on(9)) == {}
        assert router.ui_events() == [(0, NOTE_ON | 9, 60, 100)]
    finally:
        lib.zmip_set_mpe_zones(0, 0, 0)
        lib.set_midi_master_chan(-1)
        lib.zmip_set_flag_active_chain(0, 1)


def test_a_route_on_all_channels_passes_one_input_whole(router, lib):
    """zmop_set_route_chans_all: an MPE chain on its own channel (3) gets every channel of its MPE device (dev1, a
    source of its own) untouched, while a keyboard (dev0) reaches it only on its channel, active chain or
    multitimbral as usual"""
    from tests.jacktest import MidiSource
    router.listen("ch0")
    router._connect_input("dev0_in")
    lib.zmop_set_midi_chan(0, 3)
    dev = MidiSource(router.server, "zyntest_mpe_dev")
    dev.activate()
    dev.client.connect(dev.port, "ZynMidiRouter:dev1_in")
    lib.zmip_set_flag_active_chain(1, 0)

    def mpe(*events):
        router.rec.clear()
        start = router.runner.frame_time + 512
        dev.schedule([(start + i, bytes(ev)) for i, ev in enumerate(events)])
        router.runner.run(FRAMES_PER_SEND)
        return {k: [d for _, d in v] for k, v in router.rec.midi.items() if v and k == "ch0"}
    try:
        assert lib.zmop_get_route_chans_all(0, 1) == 0
        # without the mode the device is filtered as any input
        assert mpe(note_on(7)) == {}
        assert lib.zmop_set_route_chans_all(0, 1, 1) == 1 and lib.zmop_get_route_chans_all(0, 1) == 1
        for chan in (0, 1, 3, 7, 15):
            assert mpe(note_on(chan), [BEND | chan, 0, 70]) == \
                {"ch0": [bytes(note_on(chan)), bytes([BEND | chan, 0, 70])]}, chan
        # the keyboard, multitimbral: its channel only
        lib.zmip_set_flag_active_chain(0, 0)
        assert router.send(note_on(7)) == {}
        assert router.send(note_on(3)) == {"ch0": [bytes(note_on(3))]}
        # the keyboard, active chain mode: translated to the chain's channel while it is active, else nothing
        lib.zmip_set_flag_active_chain(0, 1)
        lib.set_active_chain(0)
        assert router.send(note_on(7)) == {"ch0": [bytes(note_on(3))]}
        lib.set_active_chain(1)
        assert router.send(note_on(7)) == {}
        # the device in active chain mode too: still all its channels, untranslated
        lib.zmip_set_flag_active_chain(1, 1)
        assert mpe(note_on(9)) == {"ch0": [bytes(note_on(9))]}
        # unrouted: nothing (the mode is kept for when it is routed again)
        lib.zmop_set_route_from(0, 1, 0)
        assert mpe(note_on(9)) == {}
        assert lib.zmop_get_route_chans_all(0, 1) == 1
        lib.zmop_set_route_from(0, 1, 1)
        assert lib.zmop_set_route_chans_all(0, 1, 0) == 1
        assert mpe(note_on(9)) == {}
        assert lib.zmop_set_route_chans_all(99, 1, 1) == 0 and lib.zmop_set_route_chans_all(0, 99, 1) == 0
    finally:
        dev.close()
        lib.zmop_set_route_chans_all(0, 1, 0)
        lib.zmip_set_flag_active_chain(0, 1)
        lib.zmip_set_flag_active_chain(1, 1)
        lib.set_active_chain(-1)


# --- the output rings (zmop_get_out_ring: what goes to a chain zmop's JACK output, frame-stamped, with its source,
# for zynsmf's recording) ----------------------------------------------------------------------------------------
from tests.native.stepring import out_ring_address


@pytest.fixture
def out_ring(router, lib):
    """The output ring of chain zmop 1, a reader attached; chain 1 on MIDI channel 2, multitimbral inputs"""
    reader = RingReader(out_ring_address(lib, 1))
    reader.attach()
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(1, 2)
    try:
        yield reader
    finally:
        reader.detach()
        lib.zmip_set_flag_active_chain(0, 1)
        lib.zmop_reset_note_range_transpose(1)


def test_the_chain_zmops_have_an_output_ring_the_others_none(router, lib):
    addresses = [out_ring_address(lib, i) for i in range(17)]
    assert all(addresses) and len(set(addresses)) == 17
    assert addresses[0] != step_ring_address(lib)
    for izmop in (-1, 17, lib.zmop_get_step_index(), 18, 19, 42, 43):
        assert out_ring_address(lib, izmop) is None, izmop
    pushed, dropped = ctypes.c_uint32(), ctypes.c_uint32()
    assert lib.zmop_get_out_ring_info(17, ctypes.byref(pushed), ctypes.byref(dropped)) == -1
    assert lib.zmop_get_out_ring_info(1, ctypes.byref(pushed), ctypes.byref(dropped)) == 0


def test_an_output_ring_without_a_reader_gets_no_records(router, lib):
    router.listen("ch1")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(1, 2)
    reader = RingReader(out_ring_address(lib, 1))
    reader.detach()
    pushed = reader.hdr.pushed
    assert router.send(note_on(2)) == {"ch1": [bytes(note_on(2))]}
    assert reader.hdr.pushed == pushed
    lib.zmip_set_flag_active_chain(0, 1)


def test_an_unconnected_chain_output_fills_its_ring_at_the_frames_with_the_source(router, lib, out_ring):
    """ch1_out has no JACK connection: with a reader the router still processes it; the step ring is not involved"""
    router.listen("ch0")
    got, frames = ring_send(router, out_ring, note_on(2, 64, 90), [CC | 2, 74, 33], note_off(2, 64))
    assert got == [(frames[0], 0, 0, bytes(note_on(2, 64, 90))), (frames[1], 0, 0, bytes([CC | 2, 74, 33])),
                   (frames[2], 0, 0, bytes(note_off(2, 64)))]
    pushed, dropped = ctypes.c_uint32(), ctypes.c_uint32()
    assert lib.zmop_get_out_ring_info(1, ctypes.byref(pushed), ctypes.byref(dropped)) == 1
    assert pushed.value >= 3 and dropped.value == 0


def test_the_ring_gets_what_the_jack_output_gets(router, lib, out_ring):
    """The zmop's channel filter, note range and transpose apply; the connected port's output is unchanged. SysEx
    (here enabled for the input) goes to the port only: a record holds 8 bytes"""
    router.listen("ch1")
    lib.zmop_set_note_range_transpose(1, 40, 80, 1, 2)      # notes 40..80, +14 semitones
    lib.zmip_set_flag_sysex(0, 1)
    try:
        router.rec.clear()
        got, frames = ring_send(router, out_ring, note_on(2, 60), note_on(3, 61), note_on(2, 90), note_off(2, 60),
                                [PROG | 2, 5], [0xF0, 0x7D, 0x01, 0xF7])
    finally:
        lib.zmip_set_flag_sysex(0, 0)
    expected = [bytes(note_on(2, 74)), bytes(note_off(2, 74)), bytes([PROG | 2, 5])]
    assert [d for _, d in router.rec.midi["ch1"]] == expected + [bytes([0xF0, 0x7D, 0x01, 0xF7])]
    assert got == [(frames[0], 0, 0, expected[0]), (frames[3], 0, 0, expected[1]), (frames[4], 0, 0, expected[2])]


def test_active_chain_mode_translates_the_channel_in_the_ring_too(router, lib, out_ring):
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 1)
    lib.set_active_chain(1)
    got, _ = ring_send(router, out_ring, note_on(9, 62))
    assert [g[3] for g in got] == [bytes(note_on(2, 62))]
    lib.set_active_chain(0)
    assert ring_send(router, out_ring, note_on(9, 62))[0] == []


def test_each_record_carries_its_input(router, lib, out_ring):
    """Two devices into one chain: the source zmip per record (an input's recording offset), MPE flags as in the
    step ring"""
    from tests.jacktest import MidiSource
    router.listen("ch0")
    dev = MidiSource(router.server, "zyntest_out_ring_dev1")
    dev.activate()
    dev.client.connect(dev.port, "ZynMidiRouter:dev1_in")
    lib.zmip_set_flag_active_chain(1, 0)
    try:
        router._connect_input("dev0_in")
        out_ring.drain()
        start = router.runner.frame_time + 512
        router.src.schedule([(start, bytes(note_on(2, 60)))])
        dev.schedule([(start + 50, bytes(note_on(2, 61)))])
        router.runner.run(FRAMES_PER_SEND)
        assert out_ring.drain() == [(start, 0, 0, bytes(note_on(2, 60))), (start + 50, 1, 0, bytes(note_on(2, 61)))]
        assert lib.zmip_set_mpe_zones(1, 15, 0) == 1
        dev.schedule([(router.runner.frame_time + 512, bytes(note_on(2, 63)))])
        router.runner.run(FRAMES_PER_SEND)
        assert [(g[1], g[2]) for g in out_ring.drain()] == [(1, ZYNRING_MIDI_MPE)]
    finally:
        dev.close()
        lib.zmip_set_mpe_zones(1, 0, 0)
        lib.zmip_set_flag_active_chain(1, 1)


def test_direct_sends_to_a_chain_reach_its_ring_without_a_source(router, lib, out_ring):
    router.listen("ch0")
    out_ring.drain()
    assert lib.zmop_send_note_on(1, 2, 70, 80) == 1
    router.runner.run(FRAMES_PER_SEND)
    got = out_ring.drain()
    assert [(g[1], g[3]) for g in got] == [(ZYNRING_MIDI_NO_ZMIP, bytes(note_on(2, 70, 80)))]


def test_only_the_reader_zmops_ring_is_written(router, lib, out_ring):
    router.listen("ch0")
    lib.zmop_set_midi_chan(0, 2)
    other = RingReader(out_ring_address(lib, 0))
    other.detach()
    pushed = other.hdr.pushed
    got, _ = ring_send(router, out_ring, note_on(2, 66))
    assert [g[3] for g in got] == [bytes(note_on(2, 66))]
    assert other.hdr.pushed == pushed


def test_an_unconnected_chain_zmop_without_a_reader_keeps_its_activity_and_note_state(router, lib):
    """Every chain zmop is processed (zynsmf's JACK input used to connect them all): its MIDI activity bit (the
    chain's indicator) and note state (all notes off, panic) follow its routes; only the JACK and ring writes are
    skipped"""
    router.listen("ch0")
    lib.zmip_set_flag_active_chain(0, 0)
    lib.zmop_set_midi_chan(1, 2)
    reader = RingReader(out_ring_address(lib, 1))
    reader.detach()
    pushed = reader.hdr.pushed
    try:
        lib.zmop_get_midi_activity()
        assert router.send(note_on(2, 65)) == {}
        assert lib.zmop_get_midi_activity() & (1 << 1)
        assert reader.hdr.pushed == pushed
        # the held note is known: all notes off on the chain sends its note-off (through the UI input), which now
        # reaches the ring once it has a reader
        reader.attach()
        zmip_ui = lib.zmip_get_ctrl_index() + 1
        assert lib.zmip_send_all_notes_off_chain(zmip_ui, 1) == 1
        router.runner.run(FRAMES_PER_SEND)
        assert [(g[1], g[3]) for g in reader.drain()] == [(zmip_ui, bytes(note_off(2, 65)))]
    finally:
        reader.detach()
        lib.zmip_set_flag_active_chain(0, 1)


# --- zynring v2: the records' source fields, reader cursors, the watchdog ------------------------------------------
from tests.native.stepring import ZYNRING_MIDI_DERIVED, ZYNRING_MIDI_NONE


def test_records_carry_the_zmop_and_the_channel_and_key_before_translation_and_transpose(router, lib, out_ring):
    """The output ring's data is what the chain gets (channel translated by the active chain mode, key transposed);
    src_chan and src_key are the player's; the note's records carry the router's id for it (origin 2), the CC none"""
    router.listen("ch1")
    lib.zmip_set_flag_active_chain(0, 1)
    lib.set_active_chain(1)
    lib.zmop_set_note_range_transpose(1, 0, 127, 1, 2)      # +14 semitones
    try:
        router._connect_input("dev0_in")
        out_ring.drain()
        start = router.runner.frame_time + 512
        router.src.schedule([(start, bytes(note_on(9, 60))), (start + 10, bytes([0xA9, 60, 50])),
                             (start + 20, bytes([CC | 9, 74, 33])), (start + 30, bytes(note_off(9, 60)))])
        router.runner.run(FRAMES_PER_SEND)
        recs = out_ring.drain_records()
        nid = recs[0].id
        assert nid >> 28 == 2
        assert [(r.frame - start, r.zmip, r.zmop, r.src_chan, r.src_key, r.id, r.parent, r.data) for r in recs] == [
            (0, 0, 1, 9, 60, nid, 0, bytes(note_on(2, 74))),
            # poly pressure is transposed as its note
            (10, 0, 1, 9, 60, nid, 0, bytes([0xA2, 74, 50])),
            (20, 0, 1, 9, ZYNRING_MIDI_NONE, 0, 0, bytes([CC | 2, 74, 33])),
            (30, 0, 1, 9, 60, nid, 0, bytes(note_off(2, 74)))]
    finally:
        lib.set_active_chain(0)
        lib.zmop_reset_note_range_transpose(1)


def test_step_ring_records_carry_the_step_zmop_and_the_source(router, lib, ring):
    router.listen("ch0")
    router._connect_input("dev0_in")
    ring.drain()
    start = router.runner.frame_time + 512
    router.src.schedule([(start, bytes(note_on(3, 61))), (start + 5, bytes([CC | 3, 7, 100]))])
    router.runner.run(FRAMES_PER_SEND)
    step = lib.zmop_get_step_index()
    assert [(r.zmop, r.src_chan, r.src_key, r.data) for r in ring.drain_records()] == [
        (step, 3, 61, bytes(note_on(3, 61))), (step, 3, ZYNRING_MIDI_NONE, bytes([CC | 3, 7, 100]))]


def test_the_tuning_bend_is_derived(router, lib, out_ring):
    """A tuned chain's note-on is preceded on the wire by nothing extra: the router adds a pitch bend after it; in
    the ring that bend is ZYNRING_MIDI_DERIVED (consumers that count notes skip it), on the note's source channel"""
    router.listen("ch1")
    lib.set_tuning_freq.argtypes = [ctypes.c_double]
    lib.zmop_set_flag_tuning(1, 1)
    lib.set_tuning_freq(442.0)
    try:
        router._connect_input("dev0_in")
        out_ring.drain()
        start = router.runner.frame_time + 512
        router.src.schedule([(start, bytes(note_on(2, 60)))])
        router.runner.run(FRAMES_PER_SEND)
        recs = out_ring.drain_records()
        assert [(r.flags, r.src_chan, r.src_key, r.data[0]) for r in recs] == [
            (0, 2, 60, NOTE_ON | 2), (ZYNRING_MIDI_DERIVED, 2, ZYNRING_MIDI_NONE, BEND | 2)]
        assert recs[1].frame == recs[0].frame
    finally:
        lib.zmop_set_flag_tuning(1, 0)
        lib.set_tuning_freq(440.0)
        router.runner.run(FRAMES_PER_SEND)
        out_ring.drain()


def test_two_readers_of_one_ring_each_get_every_record(router, lib, out_ring):
    router.listen("ch0")
    second = RingReader(out_ring_address(lib, 1))
    second.attach()
    try:
        assert {out_ring.cursor, second.cursor} == {0, 1} and out_ring.hdr.live == 3
        got, frames = ring_send(router, out_ring, note_on(2, 62), note_off(2, 62))
        assert got == second.drain() == [(frames[0], 0, 0, bytes(note_on(2, 62))),
                                         (frames[1], 0, 0, bytes(note_off(2, 62)))]
        # the second one gives its cursor back: the first one goes on alone
        second.detach()
        assert out_ring.hdr.live == 1 << out_ring.cursor
        assert [g[3] for g in ring_send(router, out_ring, note_on(2, 63))[0]] == [bytes(note_on(2, 63))]
    finally:
        second.detach()


def test_a_stalled_reader_is_evicted_by_the_watchdog_and_the_other_goes_on(router, lib, out_ring):
    """A reader that holds records and releases none for 1 s (sample rate / period cycles) is evicted: the router
    writes on for the others, without drops; the stalled cursor stays claimed, its reader re-arms it"""
    router.listen("ch0")
    stalled = RingReader(out_ring_address(lib, 1))
    stalled.attach()
    try:
        hdr = out_ring.hdr
        assert hdr.stall_cycles == router.server.rate // router.server.period
        evicted, dropped = hdr.evicted, hdr.dropped
        router._connect_input("dev0_in")
        out_ring.drain()
        sent = 0
        # ~1.5 s in chunks: the live reader drains after each one, the stalled one never
        for chunk in range(36):
            router.src.schedule([(router.runner.frame_time + 512, bytes(note_on(2, 40 + chunk % 40)))])
            sent += 1
            router.runner.run(2048)
            assert len(out_ring.drain()) == 1
        assert hdr.evicted == evicted + 1 and hdr.dropped == dropped
        assert not stalled.live and hdr.claimed & (1 << stalled.cursor)
        assert out_ring.live
        # re-armed: live again at the write index, it gets what comes now
        stalled.attach()
        assert stalled.live and stalled.drain() == []
        got, _ = ring_send(router, out_ring, note_on(2, 70))
        assert [g[3] for g in got] == [g[3] for g in stalled.drain()] == [bytes(note_on(2, 70))]
    finally:
        stalled.detach()
