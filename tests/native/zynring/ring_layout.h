/* The layout of zynring.h v2's header and MIDI record as the compiler sees it: ring_test.c (C) and
 * ring_layout.cpp (C++) print it, test_zynring.py compares both with the tests' ctypes layout (stepring.py) */
#include <stddef.h>
#include <stdio.h>

static void print_layout(void) {
    printf("zynring %zu write %zu evicted %zu stall_cycles %zu wd_read %zu wd_count %zu claimed %zu live %zu read %zu\n",
           sizeof(zynring), offsetof(zynring, write), offsetof(zynring, evicted), offsetof(zynring, stall_cycles),
           offsetof(zynring, wd_read), offsetof(zynring, wd_count), offsetof(zynring, claimed),
           offsetof(zynring, live), offsetof(zynring, read));
    printf("zynring_midi %zu frame %zu id %zu parent %zu zmip %zu zmop %zu flags %zu size %zu src_chan %zu src_key %zu "
           "data %zu reserved2 %zu\n",
           sizeof(zynring_midi), offsetof(zynring_midi, frame), offsetof(zynring_midi, id),
           offsetof(zynring_midi, parent), offsetof(zynring_midi, zmip), offsetof(zynring_midi, zmop),
           offsetof(zynring_midi, flags), offsetof(zynring_midi, size), offsetof(zynring_midi, src_chan),
           offsetof(zynring_midi, src_key), offsetof(zynring_midi, data), offsetof(zynring_midi, reserved2));
}
