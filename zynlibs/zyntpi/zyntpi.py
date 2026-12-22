# ********************************************************************
# ZYNTHIAN PROJECT: zyntpi Python Wrapper
#
# The writer side of jalv's timed automation (tpi.h): an area (a memfd)
# handed to jalv with --automation-fd, and records written to its rings
# through libzyntpi (the rings need release-ordered stores, which Python
# can't do itself).
#
# Copyright (C) 2026 Hannes Janetzek
#
# ********************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ********************************************************************

import ctypes
import logging
import struct

# tpi.h
TPI_VERSION = 1
SLOT_HOST = 0       # zynthian's timed writer (the modulation tick)
SLOT_RENDERER = 1   # a native renderer (later)
SLOT_HOST_ASAP = 2  # zynthian's untimed (ASAP) writer
SLOT_CLI = 3        # jalv's own command line

SET, RAMP, RELEASE = 1, 2, 3
ASAP, FRAMES, LOG = 1, 2, 4

# tpi_event: t_us, t_frames, kind, flags, target, value, dur_us, tag (32 bytes)
RECORD = struct.Struct("<QIHHIfII")

_lib = None
_lib_error = None


def bind_lib(lib):
    """Set a loaded libzyntpi's signatures and check its format. Returns it"""
    lib.zyntpi_create.restype = ctypes.c_void_p
    lib.zyntpi_create.argtypes = [ctypes.c_uint32]
    lib.zyntpi_fd.argtypes = [ctypes.c_void_p]
    lib.zyntpi_close_fd.argtypes = [ctypes.c_void_p]
    lib.zyntpi_free.argtypes = [ctypes.c_void_p]
    lib.zyntpi_claim.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.zyntpi_write.restype = ctypes.c_uint32
    lib.zyntpi_write.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32]
    lib.zyntpi_n_targets.restype = ctypes.c_uint32
    lib.zyntpi_n_targets.argtypes = [ctypes.c_void_p]
    lib.zyntpi_reader_alive.restype = ctypes.c_uint32
    lib.zyntpi_reader_alive.argtypes = [ctypes.c_void_p]
    lib.zyntpi_ring_stats.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    lib.zyntpi_monotonic_us.restype = ctypes.c_uint64
    lib.zyntpi_record_size.restype = ctypes.c_uint32
    lib.zyntpi_version.restype = ctypes.c_uint32
    if lib.zyntpi_record_size() != RECORD.size or lib.zyntpi_version() != TPI_VERSION:
        raise RuntimeError(f"libzyntpi has format {lib.zyntpi_version()} ({lib.zyntpi_record_size()}-byte records),"
                           f" this wrapper {TPI_VERSION} ({RECORD.size})")
    return lib


def load_lib(path=None):
    """libzyntpi (ctypes), or None if it can't be loaded (then there is no timed automation)"""
    global _lib, _lib_error
    if _lib is not None or (_lib_error is not None and path is None):
        return _lib
    try:
        if path is None:
            from zynconf import zynthian_paths
            path = zynthian_paths.native_lib("libzyntpi.so", f"{zynthian_paths.ui_dir}/zynlibs/zyntpi/build")
        _lib = bind_lib(ctypes.cdll.LoadLibrary(path))
    except Exception as e:
        _lib_error = e
        logging.info(f"No timed automation writer (libzyntpi) => {e}")
    return _lib


def pack(kind, target, value, t_us=0, dur_us=0, flags=0, t_frames=0, tag=0):
    """One record (bytes)"""
    return RECORD.pack(int(t_us), t_frames & 0xFFFFFFFF, kind, flags, target, value, int(dur_us), tag & 0xFFFFFFFF)


class TpiArea:
    """An area for one jalv: create it, pass fd() to jalv (Popen pass_fds, --automation-fd N),
    then close_fd() and write records to the rings this process claimed"""

    def __init__(self, lib=None, capacity=0):
        self.lib = lib or load_lib()
        if self.lib is None:
            raise RuntimeError("libzyntpi not available")
        self.handle = self.lib.zyntpi_create(capacity)
        if not self.handle:
            raise OSError("Can't create the automation area (memfd)")
        self.claimed = set()
        self.seq = 0

    def fd(self):
        return self.lib.zyntpi_fd(self.handle)

    def close_fd(self):
        if self.handle:
            self.lib.zyntpi_close_fd(self.handle)

    def claim(self, slot):
        if slot in self.claimed:
            return True
        if self.lib.zyntpi_claim(self.handle, slot) == 0:
            self.claimed.add(slot)
            return True
        return False

    def write(self, slot, records):
        """records: packed records (bytes, a multiple of 32). Returns the number written"""
        if not records or not self.handle:
            return 0
        return self.lib.zyntpi_write(self.handle, slot, records, len(records) // RECORD.size)

    def n_targets(self):
        return self.lib.zyntpi_n_targets(self.handle) if self.handle else 0

    def reader_alive(self):
        return self.lib.zyntpi_reader_alive(self.handle) if self.handle else 0

    def ring_stats(self, slot):
        """{claimed, written, read, dropped, late, applied} of a ring"""
        out = (ctypes.c_uint32 * 6)()
        if not self.handle or self.lib.zyntpi_ring_stats(self.handle, slot, out):
            return None
        return dict(zip(("claimed", "written", "read", "dropped", "late", "applied"), out))

    def monotonic_us(self):
        return self.lib.zyntpi_monotonic_us()

    def free(self):
        if self.handle:
            self.lib.zyntpi_free(self.handle)
            self.handle = None
