/* zynring.h (zynlibs/zynring.h, the copy of zyncoder's): the index core and the MIDI records.
 *
 *   ring_test basic           single thread: layout, fill/drain/wrap of the 32-bit indexes, overflow,
 *                             attach (stale records dropped), the MIDI record, the frame offset
 *   ring_test stress N        a producer thread and a consumer thread, N rounds of random bursts, the
 *                             consumer toggling its reader flag (attach / detach) now and then; every
 *                             record checked (in order, complete). Run under -fsanitize=thread/address
 *
 * Prints "ok ..." and exits 0, or prints what failed and exits 1. */

#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "zynring.h"

#define CAP 64

typedef struct {
    zynring hdr;
    zynring_midi ev[CAP];
} midi_ring;

static int failures = 0;
#define CHECK(c)                                                                  \
    do {                                                                          \
        if (!(c)) {                                                               \
            fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #c); \
            ++failures;                                                           \
        }                                                                         \
    } while (0)

static void set_indexes(midi_ring* r, uint32_t i) {
    r->hdr.write = i;
    r->hdr.read = i;
}

static int basic(void) {
    static midi_ring r;
    CHECK(sizeof(zynring) == 48);
    CHECK(sizeof(zynring_midi) == 16);
    CHECK((char*)zynring_records(&r.hdr) == (char*)r.ev);

    zynring_init(&r.hdr, CAP, sizeof(zynring_midi));
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, sizeof(zynring_midi)) == 0);
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION + 1, sizeof(zynring_midi)) == -1);
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, 8) == -1);
    CHECK(zynring_check(NULL, ZYNRING_VERSION, sizeof(zynring_midi)) == -1);
    r.hdr.magic ^= 1;
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, sizeof(zynring_midi)) == -1);
    r.hdr.magic ^= 1;
    r.hdr.capacity = 48;
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, sizeof(zynring_midi)) == -1);
    r.hdr.capacity = CAP;

    /* No reader: the producer side asks first (zynring_has_reader), the ring itself still works */
    CHECK(!zynring_has_reader(&r.hdr));

    /* Fill, drain and wrap of the 32-bit indexes */
    set_indexes(&r, 0xFFFFFF00u);
    uint8_t msg[3] = {0x90, 60, 100};
    uint32_t n = 0;
    for (int round = 0; round < 10; ++round) {
        for (int i = 0; i < CAP; ++i) {
            msg[1] = (uint8_t)(n + i);
            CHECK(zynring_midi_push(&r.hdr, 1000u + n + i, 3, ZYNRING_MIDI_MPE, msg, 3) == 1);
        }
        /* Full: the newest is dropped and counted */
        uint32_t dropped = r.hdr.dropped;
        CHECK(zynring_midi_push(&r.hdr, 0, 0, 0, msg, 3) == 0);
        CHECK(r.hdr.dropped == dropped + 1);
        uint32_t end = zynring_written(&r.hdr);
        CHECK(end - zynring_read_index(&r.hdr) == CAP);
        for (uint32_t i = zynring_read_index(&r.hdr); i != end; ++i) {
            const zynring_midi* m = (const zynring_midi*)zynring_at(&r.hdr, i);
            CHECK(m->frame == 1000u + n);
            CHECK(m->zmip == 3 && m->flags == ZYNRING_MIDI_MPE && m->size == 3);
            CHECK(m->data[0] == 0x90 && m->data[1] == (uint8_t)n && m->data[2] == 100 && m->data[3] == 0);
            ++n;
        }
        zynring_release(&r.hdr, end);
    }
    CHECK(r.hdr.write < 0xFFFFFF00u); /* it wrapped */
    CHECK(r.hdr.pushed == 10 * CAP && r.hdr.dropped == 10);

    /* A partial drain keeps the rest (the at/release window) */
    zynring_midi_push(&r.hdr, 1, 0, 0, msg, 3);
    zynring_midi_push(&r.hdr, 2, 0, 0, msg, 3);
    uint32_t first = zynring_read_index(&r.hdr);
    zynring_release(&r.hdr, first + 1);
    CHECK(((const zynring_midi*)zynring_at(&r.hdr, zynring_read_index(&r.hdr)))->frame == 2);

    /* Attach: what an earlier reader left is dropped; the reader flag is set */
    zynring_attach(&r.hdr);
    CHECK(zynring_has_reader(&r.hdr));
    CHECK(zynring_written(&r.hdr) == zynring_read_index(&r.hdr));
    zynring_midi_push(&r.hdr, 7, 0, 0, msg, 3);
    CHECK(zynring_written(&r.hdr) - zynring_read_index(&r.hdr) == 1);
    zynring_set_reader(&r.hdr, 0);
    CHECK(!zynring_has_reader(&r.hdr));

    /* Long messages are cut at 8 bytes, short ones zero-padded */
    uint8_t ump[12] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12};
    zynring_attach(&r.hdr);
    zynring_midi_push(&r.hdr, 9, ZYNRING_MIDI_NO_ZMIP, 0, ump, 12);
    const zynring_midi* m = (const zynring_midi*)zynring_at(&r.hdr, zynring_read_index(&r.hdr));
    CHECK(m->size == 8 && m->data[7] == 8 && m->zmip == 0xFF && m->reserved == 0);

    /* Frame offsets across the 32-bit wrap */
    CHECK(zynring_frame_offset(10, 0xFFFFFFF0u) == 26);
    CHECK(zynring_frame_offset(0xFFFFFFF0u, 10) == -26);
    CHECK(zynring_frame_offset(1024, 2048) == -1024);

    if (failures)
        return 1;
    printf("ok basic\n");
    return 0;
}

/* ---- stress ---- */

static midi_ring sr;
static volatile int s_done = 0;
static uint32_t s_rounds = 0;
static uint32_t s_seq_written = 0;  /* producer: messages tried (the seq numbers) */
static uint32_t s_read = 0, s_bad = 0, s_attaches = 0;

static void* producer(void* arg) {
    (void)arg;
    unsigned seed = 1;
    for (uint32_t round = 0; round < s_rounds; ++round) {
        int burst = rand_r(&seed) % (CAP + 8);
        for (int i = 0; i < burst; ++i) {
            if (!zynring_has_reader(&sr.hdr))
                continue;
            uint32_t seq = s_seq_written++;
            uint8_t msg[8];
            for (int b = 0; b < 8; ++b)
                msg[b] = (uint8_t)(seq >> (b % 4 * 8)) ^ (uint8_t)b;
            zynring_midi_push(&sr.hdr, seq, (uint8_t)(seq & 0x1F), (uint8_t)(seq & 3), msg, 1 + seq % 8);
        }
        if (round % 64 == 0)
            sched_yield();
    }
    __atomic_store_n(&s_done, 1, __ATOMIC_RELEASE);
    return NULL;
}

static void* consumer(void* arg) {
    (void)arg;
    unsigned seed = 2;
    uint32_t last = 0;
    int have_last = 0;
    zynring_attach(&sr.hdr);
    ++s_attaches;
    while (!__atomic_load_n(&s_done, __ATOMIC_ACQUIRE) || zynring_written(&sr.hdr) != zynring_read_index(&sr.hdr)) {
        uint32_t end = zynring_written(&sr.hdr);
        for (uint32_t i = zynring_read_index(&sr.hdr); i != end; ++i) {
            const zynring_midi* m = (const zynring_midi*)zynring_at(&sr.hdr, i);
            uint32_t seq = m->frame;
            int ok = m->zmip == (seq & 0x1F) && m->flags == (seq & 3) && m->size == 1 + seq % 8;
            for (int b = 0; ok && b < 8; ++b) {
                uint8_t want = b < m->size ? ((uint8_t)(seq >> (b % 4 * 8)) ^ (uint8_t)b) : 0;
                ok = m->data[b] == want;
            }
            if (have_last && (int32_t)(seq - last) <= 0)
                ok = 0; /* in order (gaps: dropped or written while detached) */
            if (!ok)
                ++s_bad;
            last = seq;
            have_last = 1;
            ++s_read;
        }
        zynring_release(&sr.hdr, end);
        int r = rand_r(&seed) % 1000;
        if (r == 0 && !__atomic_load_n(&s_done, __ATOMIC_ACQUIRE)) {
            zynring_set_reader(&sr.hdr, 0);
            sched_yield();
            zynring_attach(&sr.hdr);
            ++s_attaches;
        } else if (r < 300) {
            sched_yield();
        }
    }
    return NULL;
}

static int stress(uint32_t rounds) {
    zynring_init(&sr.hdr, CAP, sizeof(zynring_midi));
    s_rounds = rounds;
    pthread_t p, c;
    pthread_create(&c, NULL, consumer, NULL);
    pthread_create(&p, NULL, producer, NULL);
    pthread_join(p, NULL);
    pthread_join(c, NULL);
    uint32_t pushed = sr.hdr.pushed, dropped = sr.hdr.dropped;
    printf("ok stress: tried %u pushed %u dropped %u reads %u attaches %u bad %u\n", s_seq_written, pushed,
           dropped, s_read, s_attaches, s_bad);
    if (s_bad || pushed + dropped != s_seq_written || s_read > pushed || s_read == 0) {
        fprintf(stderr, "stress failed\n");
        return 1;
    }
    return 0;
}

int main(int argc, char** argv) {
    if (argc > 1 && !strcmp(argv[1], "stress"))
        return stress(argc > 2 ? (uint32_t)atoi(argv[2]) : 20000);
    return basic();
}
