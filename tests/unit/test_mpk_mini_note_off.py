"""Akai MPK mini mk3 note pad mode: a note off on the pads' MIDI channel that isn't a pad's note
(the keybed may share the channel) raised UnboundLocalError (`pad`)."""

from types import SimpleNamespace

from zyngine.ctrldev.zynthian_ctrldev_akai_mpk_mini_mk3 import NotePadHandler


def make_handler():
    handler = NotePadHandler.__new__(NotePadHandler)
    handler._saved_state = SimpleNamespace(pads_channel=9, keybed_channel=9, pad_notes=list(range(36, 52)))
    handler._timer = None
    handler._pressed_pads = {}
    handler._notes_to_add = {}
    handler._notes_to_remove = set()
    handler._notes_to_change = {}
    handler._libseq = SimpleNamespace(sendMidiCommand=lambda *args: None)
    uploads = []
    handler._upload_mode_layout_to_device = lambda: uploads.append(True)
    return handler, uploads


def test_note_off_of_a_note_without_pad():
    handler, uploads = make_handler()
    handler.note_off(60, 9)
    assert uploads == []


def test_note_off_of_a_pad_releases_it():
    handler, uploads = make_handler()
    handler._pressed_pads[2] = 0
    handler.note_off(38, 9)
    assert handler._pressed_pads == {}
