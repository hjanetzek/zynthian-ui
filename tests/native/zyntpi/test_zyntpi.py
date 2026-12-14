"""zyntpi: the real libzyntpi.so, the writer side of jalv's timed automation (tpi.h).

The area is read back through its memfd as jalv would map it: the header, the rings' offsets and
counters, the records as written, the ring-full drop count, claiming. No JACK, no jalv."""

import ctypes
import mmap
import os
import struct
import threading

import pytest

from tests.native.support import lib_path, missing_lib_reason
from zynlibs.zyntpi import zyntpi

pytestmark = [pytest.mark.native]

HEADER = 64
RING = 64


@pytest.fixture(scope="module")
def lib():
    reason = missing_lib_reason("zyntpi")
    if reason:
        pytest.skip(reason)
    return zyntpi.bind_lib(ctypes.CDLL(str(lib_path("zyntpi"))))


@pytest.fixture
def area(lib):
    a = zyntpi.TpiArea(lib, capacity=16)
    yield a
    a.free()


def mapped(a):
    fd = a.fd()
    size = os.fstat(fd).st_size
    return mmap.mmap(fd, size), size


def ring(mem, slot):
    names = ("claimed", "write_idx", "read_idx", "dropped", "late", "applied", "capacity", "offset")
    return dict(zip(names, struct.unpack_from("<8I", mem, HEADER + RING * slot)))


def test_area_layout(area):
    mem, size = mapped(area)
    magic, version, header_size, record_size, total = struct.unpack_from("<5I", mem, 0)
    assert (magic, version, header_size, record_size) == (0x31495054, 1, 320, 32)
    assert total == size == 320 + 4 * 16 * 32
    offsets = [ring(mem, i)["offset"] for i in range(4)]
    assert offsets == [320 + i * 16 * 32 for i in range(4)]
    assert all(ring(mem, i)["capacity"] == 16 for i in range(4))
    # No reader yet
    assert area.n_targets() == 0 and area.reader_alive() == 0


def test_records_as_written(area):
    mem, _ = mapped(area)
    assert area.claim(zyntpi.SLOT_HOST)
    recs = [zyntpi.pack(zyntpi.RAMP, 3, 0.25, t_us=123456789, dur_us=10000, flags=zyntpi.LOG),
            zyntpi.pack(zyntpi.SET, 4, -1.5, flags=zyntpi.FRAMES, t_frames=4800)]
    assert area.write(zyntpi.SLOT_HOST, b"".join(recs)) == 2
    r = ring(mem, zyntpi.SLOT_HOST)
    assert r["write_idx"] == 2 and r["read_idx"] == 0 and r["claimed"] == os.getpid()
    got = [zyntpi.RECORD.unpack_from(mem, r["offset"] + 32 * i) for i in range(2)]
    assert got == [(123456789, 0, zyntpi.RAMP, zyntpi.LOG, 3, 0.25, 10000, 0),
                   (0, 4800, zyntpi.SET, zyntpi.FRAMES, 4, -1.5, 0, 0)]
    assert area.ring_stats(zyntpi.SLOT_HOST)["written"] == 2


def test_full_ring_drops_and_counts(area):
    mem, _ = mapped(area)
    rec = zyntpi.pack(zyntpi.SET, 0, 1.0)
    assert area.write(zyntpi.SLOT_HOST_ASAP, rec * 20) == 16
    assert area.ring_stats(zyntpi.SLOT_HOST_ASAP)["dropped"] == 4
    # A reader frees room (as jalv: read_idx forward)
    struct.pack_into("<I", mem, HEADER + RING * zyntpi.SLOT_HOST_ASAP + 8, 10)
    assert area.write(zyntpi.SLOT_HOST_ASAP, rec * 20) == 10
    assert area.ring_stats(zyntpi.SLOT_HOST_ASAP)["dropped"] == 14


def test_claims_are_per_writer(area, lib):
    assert area.claim(zyntpi.SLOT_HOST)
    assert area.claim(zyntpi.SLOT_HOST)     # its own again
    mem, _ = mapped(area)
    # Another writer (another pid) has slot 1
    struct.pack_into("<I", mem, HEADER + RING * 1, 99999)
    assert not area.claim(1)


def test_fd_is_inheritable_only_on_purpose(area):
    fd = area.fd()
    assert fd >= 0
    assert not os.get_inheritable(fd)       # MFD_CLOEXEC: only Popen(pass_fds=...) hands it on
    area.close_fd()
    assert area.fd() == -1
    # The mapping stays: writes still work
    assert area.write(zyntpi.SLOT_HOST, zyntpi.pack(zyntpi.SET, 0, 0.0)) == 1


def test_monotonic_clock(area):
    import time
    a = time.monotonic_ns() // 1000
    b = area.monotonic_us()
    c = time.monotonic_ns() // 1000
    assert a <= b <= c


def test_writer_and_reader_threads(area):
    """A reader thread (as jalv, through the mapping) sees every record complete and in order"""
    mem, _ = mapped(area)
    base = HEADER + RING * zyntpi.SLOT_HOST
    offset = ring(mem, zyntpi.SLOT_HOST)["offset"]
    n_total = 20000
    seen = []

    def reader():
        r = 0
        while r < n_total:
            w = struct.unpack_from("<I", mem, base + 4)[0]
            while r != w:
                seen.append(zyntpi.RECORD.unpack_from(mem, offset + 32 * (r % 16))[4])
                r += 1
                struct.pack_into("<I", mem, base + 8, r)

    t = threading.Thread(target=reader)
    t.start()
    i = 0
    while i < n_total:
        i += area.write(zyntpi.SLOT_HOST, zyntpi.pack(zyntpi.SET, i, 0.0))
    t.join(timeout=30)
    assert seen == list(range(n_total))
