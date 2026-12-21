"""zynseq: the pattern editor's event data calls (getNoteData, getEventDataAt, getBufferEventDataAt, setNoteData)
on the REAL libzynseq.so: StepEvent copied by its assignment (not memcpy, it isn't trivially copyable)."""

import ctypes

import pytest

pytestmark = [pytest.mark.native, pytest.mark.jack]

PATTERN = 999


@pytest.fixture
def pat(seq):
    """Library in default state with an empty pattern 999 selected."""
    seq.selectPattern(PATTERN)
    seq.clearNotes()
    return seq


class Event(ctypes.Structure):
    """StepEvent (pattern.h, packed)"""
    _pack_ = 1
    _fields_ = [("position", ctypes.c_uint32), ("offset", ctypes.c_float), ("duration", ctypes.c_float),
                ("command", ctypes.c_uint8), ("val1_start", ctypes.c_uint8), ("val2_start", ctypes.c_uint8),
                ("val1_end", ctypes.c_uint8), ("val2_end", ctypes.c_uint8), ("stut_speed", ctypes.c_uint8),
                ("stut_velfx", ctypes.c_uint8), ("stut_ramp", ctypes.c_uint8), ("play_freq", ctypes.c_uint8),
                ("stut_freq", ctypes.c_uint8), ("play_chance", ctypes.c_float), ("stut_chance", ctypes.c_float),
                ("lanes", ctypes.c_uint32)]


def _event_data_calls(lib):
    ev = ctypes.POINTER(Event)
    for name, args in (("getNoteData", [ctypes.c_uint32, ctypes.c_uint8, ev, ctypes.c_bool]),
                       ("setNoteData", [ctypes.c_uint32, ctypes.c_uint8, ev]),
                       ("getEventDataAt", [ctypes.c_uint32, ev]),
                       ("getBufferEventDataAt", [ctypes.c_uint32, ev])):
        getattr(lib, name).argtypes, getattr(lib, name).restype = args, ctypes.c_int32
    for name, args in (("setNoteStutter", [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8,
                                           ctypes.c_uint8]),
                       ("setNotePlayChance", [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_float]),
                       ("setNotePlayFreq", [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8]),
                       ("setNoteStutterChance", [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_float]),
                       ("setNoteStutterFreq", [ctypes.c_uint32, ctypes.c_uint8, ctypes.c_uint8])):
        getattr(lib, name).argtypes, getattr(lib, name).restype = args, None
    lib.copyPatternBuffer.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint8,
                                      ctypes.c_uint8, ctypes.c_bool]
    lib.copyPatternBuffer.restype = ctypes.c_uint32


def test_note_data_copies_every_field(pat):
    """getNoteData / getEventDataAt / getBufferEventDataAt hand out the whole event (StepEvent's assignment)"""
    _event_data_calls(pat)
    assert pat.addNote(3, 64, 90, 2.5, 0.25)
    pat.setNoteStutter(3, 64, 7, 1, 2)
    pat.setNotePlayChance(3, 64, 0.5)
    pat.setNotePlayFreq(3, 64, 5)
    pat.setNoteStutterChance(3, 64, 0.75)
    pat.setNoteStutterFreq(3, 64, 3)
    want = dict(position=3, offset=0.25, duration=2.5, command=0x90, val1_start=64, val2_start=90, val1_end=64,
                val2_end=0, stut_speed=7, stut_velfx=1, stut_ramp=2, play_freq=5, stut_freq=3, play_chance=0.5,
                stut_chance=0.75, lanes=0)
    assert pat.copyPatternBuffer(PATTERN, 0, pat.getSteps() - 1, 0, 127, False) == 1
    for get in (lambda e: pat.getNoteData(3, 64, e, False), lambda e: pat.getNoteData(3, 64, e, True),
                lambda e: pat.getEventDataAt(0, e), lambda e: pat.getBufferEventDataAt(0, e)):
        ev = Event()
        assert get(ctypes.byref(ev)) == 0
        assert {name: getattr(ev, name) for name, _ in Event._fields_} == want


def test_set_note_data_keeps_the_notes_place(pat):
    """setNoteData takes the settings, not the note's position, length, command or note number"""
    _event_data_calls(pat)
    assert pat.addNote(3, 64, 90, 2.5, 0.25)
    ev = Event(position=9, offset=0.5, duration=1.0, command=0xB0, val1_start=10, val2_start=33, val1_end=11,
               val2_end=44, stut_speed=4, stut_velfx=2, stut_ramp=1, play_freq=6, stut_freq=2, play_chance=0.25,
               stut_chance=0.5, lanes=0)
    assert pat.setNoteData(3, 64, ctypes.byref(ev)) == 0
    got = Event()
    assert pat.getNoteData(3, 64, ctypes.byref(got), False) == 0
    assert {name: getattr(got, name) for name, _ in Event._fields_} == dict(
        position=3, offset=0.25, duration=2.5, command=0x90, val1_start=64, val2_start=33, val1_end=11,
        val2_end=44, stut_speed=4, stut_velfx=2, stut_ramp=1, play_freq=6, stut_freq=2, play_chance=0.25,
        stut_chance=0.5, lanes=0)
