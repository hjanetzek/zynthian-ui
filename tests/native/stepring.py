"""A Python reader of zynring.h's MIDI rings (v2: the router's step ring, zmop_get_step_ring(), and its output
rings, zmop_get_out_ring()), for tests: the header and the 32-byte records read through ctypes at the ring's
address, with a reader cursor of its own. Use it only while the producer is idle (between the freewheel runs of a
test): it claims and releases its cursor without atomics, it is no RT reader."""

import ctypes
from collections import namedtuple

ZYNRING_MAGIC = 0x474E525A
ZYNRING_VERSION = 2
ZYNRING_READERS = 4
ZYNRING_HEADER_SIZE = 128
ZYNRING_MIDI_SIZE = 32
ZYNRING_MIDI_NO_ZMIP = 0xFF
ZYNRING_MIDI_NO_ZMOP = 0xFF
ZYNRING_MIDI_NONE = 0xFF
ZYNRING_MIDI_MPE = 0x01
ZYNRING_MIDI_MASTER = 0x02
ZYNRING_MIDI_DERIVED = 0x04
ZYNRING_MIDI_STANDIN = 0x08
ZYNRING_MIDI_UMP = 0x10


class ZynRing(ctypes.Structure):
    _fields_ = ([(n, ctypes.c_uint32) for n in ("magic", "version", "record_size", "capacity", "write", "pushed",
                                                "dropped", "evicted", "stall_cycles")]
                + [("wd_read", ctypes.c_uint32 * ZYNRING_READERS), ("wd_count", ctypes.c_uint16 * ZYNRING_READERS),
                   ("reserved_p", ctypes.c_uint32), ("claimed", ctypes.c_uint32), ("live", ctypes.c_uint32),
                   ("read", ctypes.c_uint32 * ZYNRING_READERS), ("reserved_r", ctypes.c_uint32 * 10)])


class ZynRingMidi(ctypes.Structure):
    _fields_ = [("frame", ctypes.c_uint32), ("id", ctypes.c_uint32), ("parent", ctypes.c_uint32),
                ("zmip", ctypes.c_uint8), ("zmop", ctypes.c_uint8), ("flags", ctypes.c_uint8),
                ("size", ctypes.c_uint8), ("src_chan", ctypes.c_uint8), ("src_key", ctypes.c_uint8),
                ("reserved", ctypes.c_uint8 * 2), ("data", ctypes.c_uint8 * 8), ("reserved2", ctypes.c_uint32)]


assert ctypes.sizeof(ZynRing) == ZYNRING_HEADER_SIZE and ctypes.sizeof(ZynRingMidi) == ZYNRING_MIDI_SIZE
assert ZynRing.claimed.offset == 64 and ZynRingMidi.data.offset == 20

# A record as drain_records() returns it
Record = namedtuple("Record", "frame id parent zmip zmop flags src_chan src_key data")


def step_ring_address(lib):
    """libzyncore's step ring (the restype: a pointer, the default int would cut it)"""
    lib.zmop_get_step_ring.restype = ctypes.c_void_p
    lib.zmop_get_step_ring.argtypes = []
    return lib.zmop_get_step_ring()


def out_ring_address(lib, izmop):
    """libzyncore's output ring of a chain zmop (None for another zmop)"""
    lib.zmop_get_out_ring.restype = ctypes.c_void_p
    lib.zmop_get_out_ring.argtypes = [ctypes.c_int]
    return lib.zmop_get_out_ring(izmop)


class RingReader:
    """A test's reader of a ring: attach() claims a cursor (live at the write index), detach() gives it back"""

    def __init__(self, address):
        assert address
        self.address = address
        self.hdr = ZynRing.from_address(address)
        assert self.hdr.magic == ZYNRING_MAGIC and self.hdr.version == ZYNRING_VERSION
        assert self.hdr.record_size == ZYNRING_MIDI_SIZE
        self.cursor = -1

    def attach(self):
        if self.cursor < 0:
            free = [c for c in range(ZYNRING_READERS) if not self.hdr.claimed & (1 << c)]
            assert free, "all the ring's cursors are claimed"
            self.cursor = free[0]
            self.hdr.claimed |= 1 << self.cursor
        self.hdr.read[self.cursor] = self.hdr.write
        self.hdr.live |= 1 << self.cursor

    def detach(self):
        if self.cursor >= 0:
            self.hdr.live &= ~(1 << self.cursor)
            self.hdr.claimed &= ~(1 << self.cursor)
            self.cursor = -1

    @property
    def live(self):
        return self.cursor >= 0 and bool(self.hdr.live & (1 << self.cursor))

    def drain_records(self):
        """The records written since the last drain, as Record tuples"""
        assert self.live, "the cursor isn't live (not attached, or evicted by the watchdog)"
        out = []
        c = self.cursor
        end, i = self.hdr.write, self.hdr.read[c]
        while i != end:
            rec = ZynRingMidi.from_address(self.address + ZYNRING_HEADER_SIZE
                                           + (i & (self.hdr.capacity - 1)) * ZYNRING_MIDI_SIZE)
            out.append(Record(rec.frame, rec.id, rec.parent, rec.zmip, rec.zmop, rec.flags, rec.src_chan, rec.src_key,
                              bytes(rec.data[:rec.size])))
            i = (i + 1) & 0xFFFFFFFF
        self.hdr.read[c] = end
        return out

    def drain(self):
        """The records written since the last drain: [(frame, zmip, flags, bytes), ...]"""
        return [(r.frame, r.zmip, r.flags, r.data) for r in self.drain_records()]
