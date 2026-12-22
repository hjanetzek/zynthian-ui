"""A Python reader of zynring.h's MIDI rings (the router's step ring, zmop_get_step_ring(), and its output rings,
zmop_get_out_ring()), for tests: the header and the 16-byte records read through ctypes at the ring's address.
Use it only while the producer is idle (between the freewheel runs of a test), it is no RT consumer."""

import ctypes

ZYNRING_MAGIC = 0x474E525A
ZYNRING_VERSION = 1
ZYNRING_MIDI_NO_ZMIP = 0xFF
ZYNRING_MIDI_MPE = 0x01
ZYNRING_MIDI_MASTER = 0x02


class ZynRing(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint32) for n in ("magic", "version", "record_size", "capacity", "write", "read",
                                               "reader", "pushed", "dropped")] + [("reserved", ctypes.c_uint32 * 3)]


class ZynRingMidi(ctypes.Structure):
    _fields_ = [("frame", ctypes.c_uint32), ("zmip", ctypes.c_uint8), ("flags", ctypes.c_uint8),
                ("size", ctypes.c_uint8), ("reserved", ctypes.c_uint8), ("data", ctypes.c_uint8 * 8)]


assert ctypes.sizeof(ZynRing) == 48 and ctypes.sizeof(ZynRingMidi) == 16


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
    def __init__(self, address):
        assert address
        self.address = address
        self.hdr = ZynRing.from_address(address)
        assert self.hdr.magic == ZYNRING_MAGIC and self.hdr.version == ZYNRING_VERSION
        assert self.hdr.record_size == 16

    def attach(self):
        self.hdr.read = self.hdr.write
        self.hdr.reader = 1

    def detach(self):
        self.hdr.reader = 0

    def drain(self):
        """The records written since the last drain: [(frame, zmip, flags, bytes), ...]"""
        out = []
        end, i = self.hdr.write, self.hdr.read
        while i != end:
            rec = ZynRingMidi.from_address(self.address + 48 + (i & (self.hdr.capacity - 1)) * 16)
            out.append((rec.frame, rec.zmip, rec.flags, bytes(rec.data[:rec.size])))
            i = (i + 1) & 0xFFFFFFFF
        self.hdr.read = end
        return out
