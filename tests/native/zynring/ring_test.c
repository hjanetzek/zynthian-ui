/* zynring.h v2 (zynlibs/zynring.h, the copy of zyncoder's): the index core, the reader cursors, the watchdog
 * and the MIDI records.
 *
 *   ring_test basic           single thread: layout, fill/drain/wrap of the 32-bit indexes, overflow, claim /
 *                             unclaim / rearm, two cursors (the producer's room is the slowest one's), the
 *                             watchdog (a stalled cursor evicted, the reader resumes), the MIDI record, ids,
 *                             the frame offset
 *   ring_test stress N        a producer thread and three readers: a fast one, a slow one (sleeps between
 *                             drains) and one that stalls for long stretches now and then (the producer's
 *                             watchdog evicts it, it resumes) and gives its cursor back and claims again; N
 *                             producer rounds. Every record checked (in order, complete). The fast reader
 *                             must lose nothing while the stalled one is evicted. Run under -fsanitize=thread/address
 *   ring_test layout          prints the header's and the record's sizes and field offsets (compared with the
 *                             C++ build of the header and the tests' ctypes layout)
 *
 * Prints "ok ..." and exits 0, or prints what failed and exits 1. */

#include <pthread.h>
#include <sched.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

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

static int push(zynring* r, uint32_t frame, uint8_t zmip, uint8_t flags, const uint8_t* msg, uint32_t size) {
    zynring_midi_meta meta = {frame, 0, 0, zmip, ZYNRING_MIDI_NO_ZMOP, flags, ZYNRING_MIDI_NONE, ZYNRING_MIDI_NONE};
    return zynring_midi_push(r, &meta, msg, size);
}

static void set_indexes(midi_ring* r, uint32_t i) {
    r->hdr.write = i;
    for (int c = 0; c < ZYNRING_READERS; ++c)
        r->hdr.read[c] = i;
}

static int basic(void) {
    static midi_ring r;
    CHECK(sizeof(zynring) == 128);
    CHECK(sizeof(zynring_midi) == 32);
    CHECK(offsetof(zynring, claimed) == 64);
    CHECK((char*)zynring_records(&r.hdr) == (char*)r.ev);

    zynring_init(&r.hdr, CAP, sizeof(zynring_midi));
    CHECK(r.hdr.version == 2 && r.hdr.stall_cycles == ZYNRING_STALL_CYCLES);
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, sizeof(zynring_midi)) == 0);
    CHECK(zynring_check(&r.hdr, 1, sizeof(zynring_midi)) == -1);
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, 16) == -1);
    CHECK(zynring_check(NULL, ZYNRING_VERSION, sizeof(zynring_midi)) == -1);
    r.hdr.magic ^= 1;
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, sizeof(zynring_midi)) == -1);
    r.hdr.magic ^= 1;
    r.hdr.capacity = 48;
    CHECK(zynring_check(&r.hdr, ZYNRING_VERSION, sizeof(zynring_midi)) == -1);
    r.hdr.capacity = CAP;

    /* No reader: the producer side asks first (zynring_has_reader) */
    CHECK(!zynring_has_reader(&r.hdr));

    /* One cursor: fill, drain and wrap of the 32-bit indexes */
    set_indexes(&r, 0xFFFFFF00u);
    int c0 = zynring_claim(&r.hdr);
    CHECK(c0 == 0 && zynring_has_reader(&r.hdr) && r.hdr.claimed == 1 && r.hdr.live == 1);
    CHECK(zynring_read_index(&r.hdr, c0) == 0xFFFFFF00u);
    uint8_t msg[3] = {0x90, 60, 100};
    uint32_t n = 0;
    for (int round = 0; round < 10; ++round) {
        for (int i = 0; i < CAP; ++i) {
            msg[1] = (uint8_t)(n + i);
            CHECK(push(&r.hdr, 1000u + n + i, 3, ZYNRING_MIDI_MPE, msg, 3) == 1);
        }
        /* Full: the newest is dropped and counted */
        uint32_t dropped = r.hdr.dropped;
        CHECK(push(&r.hdr, 0, 0, 0, msg, 3) == 0);
        CHECK(r.hdr.dropped == dropped + 1);
        uint32_t end = zynring_written(&r.hdr);
        CHECK(end - zynring_read_index(&r.hdr, c0) == CAP);
        for (uint32_t i = zynring_read_index(&r.hdr, c0); i != end; ++i) {
            const zynring_midi* m = (const zynring_midi*)zynring_at(&r.hdr, i);
            CHECK(m->frame == 1000u + n);
            CHECK(m->zmip == 3 && m->flags == ZYNRING_MIDI_MPE && m->size == 3);
            CHECK(m->data[0] == 0x90 && m->data[1] == (uint8_t)n && m->data[2] == 100 && m->data[3] == 0);
            ++n;
        }
        zynring_release(&r.hdr, c0, end);
    }
    CHECK(r.hdr.write < 0xFFFFFF00u); /* it wrapped */
    CHECK(r.hdr.pushed == 10 * CAP && r.hdr.dropped == 10);

    /* A partial drain keeps the rest (the at/release window) */
    push(&r.hdr, 1, 0, 0, msg, 3);
    push(&r.hdr, 2, 0, 0, msg, 3);
    uint32_t first = zynring_read_index(&r.hdr, c0);
    zynring_release(&r.hdr, c0, first + 1);
    CHECK(((const zynring_midi*)zynring_at(&r.hdr, zynring_read_index(&r.hdr, c0)))->frame == 2);

    /* Rearm: what was left is dropped */
    zynring_rearm(&r.hdr, c0);
    CHECK(zynring_written(&r.hdr) == zynring_read_index(&r.hdr, c0));

    /* A second cursor starts at the write index; the producer's room is the slowest cursor's */
    for (int i = 0; i < CAP / 2; ++i)
        push(&r.hdr, 10u + i, 0, 0, msg, 3);
    int c1 = zynring_claim(&r.hdr);
    CHECK(c1 == 1 && r.hdr.claimed == 3 && r.hdr.live == 3);
    CHECK(zynring_read_index(&r.hdr, c1) == zynring_written(&r.hdr));
    int ok = 0;
    while (push(&r.hdr, 99, 0, 0, msg, 3))
        ++ok;
    CHECK(ok == CAP / 2); /* c0 holds CAP/2 */
    zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
    ok = 0;
    while (push(&r.hdr, 98, 0, 0, msg, 3))
        ++ok;
    CHECK(ok == CAP / 2); /* now c1 holds CAP/2 + CAP/2 */
    CHECK(zynring_written(&r.hdr) - zynring_read_index(&r.hdr, c1) == CAP);
    zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
    zynring_release(&r.hdr, c1, zynring_written(&r.hdr));

    /* Four cursors at most; unclaim frees one; a cursor index < 0 is ignored */
    int c2 = zynring_claim(&r.hdr), c3 = zynring_claim(&r.hdr);
    CHECK(c2 == 2 && c3 == 3 && zynring_claim(&r.hdr) == -1);
    zynring_unclaim(&r.hdr, c2);
    CHECK(r.hdr.claimed == 0xB && r.hdr.live == 0xB);
    zynring_unclaim(&r.hdr, -1);
    CHECK(zynring_claim(&r.hdr) == 2);
    zynring_unclaim(&r.hdr, 2);
    zynring_unclaim(&r.hdr, c3);

    /* The watchdog: c1 stalls while c0 reads; after stall_cycles calls c1 is evicted (stays claimed), the
       producer has c0's room again, c1's reader resumes */
    zynring_set_stall_cycles(&r.hdr, 5);
    uint32_t evicted = r.hdr.evicted;
    /* (the first call takes c1's index as it is: the count starts there) */
    for (int cycle = 0; cycle < 5; ++cycle) {
        push(&r.hdr, 200u + cycle, 0, 0, msg, 3);
        CHECK(zynring_watchdog(&r.hdr) == 0);
        zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
    }
    CHECK(r.hdr.wd_count[c1] == 4 && r.hdr.wd_count[c0] == 0);
    push(&r.hdr, 204, 0, 0, msg, 3);
    CHECK(zynring_watchdog(&r.hdr) == (1u << c1));
    CHECK(r.hdr.evicted == evicted + 1 && r.hdr.live == 1 && r.hdr.claimed == 3);
    CHECK(!zynring_cursor_live(&r.hdr, c1) && zynring_cursor_live(&r.hdr, c0));
    zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
    ok = 0;
    while (push(&r.hdr, 97, 0, 0, msg, 3))
        ++ok;
    CHECK(ok == CAP); /* the evicted cursor holds nothing back */
    zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
    CHECK(zynring_resume(&r.hdr, c1) == 1);
    CHECK(zynring_resume(&r.hdr, c1) == 0);
    CHECK(zynring_cursor_live(&r.hdr, c1) && zynring_read_index(&r.hdr, c1) == zynring_written(&r.hdr));
    /* An idle reader (nothing pending) is never evicted, nor is one that keeps releasing */
    for (int cycle = 0; cycle < 50; ++cycle) {
        CHECK(zynring_watchdog(&r.hdr) == 0);
        if (cycle % 2) {
            push(&r.hdr, 300u + cycle, 0, 0, msg, 3);
            zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
        }
        if (cycle % 4 == 3)
            zynring_release(&r.hdr, c1, zynring_written(&r.hdr));
    }
    CHECK(r.hdr.live == 3);
    /* 0: off */
    zynring_set_stall_cycles(&r.hdr, 0);
    push(&r.hdr, 400, 0, 0, msg, 3);
    for (int cycle = 0; cycle < 100; ++cycle)
        CHECK(zynring_watchdog(&r.hdr) == 0);
    zynring_set_stall_cycles(&r.hdr, 5);
    zynring_unclaim(&r.hdr, c1);
    zynring_unclaim(&r.hdr, c0);
    CHECK(!zynring_has_reader(&r.hdr) && r.hdr.claimed == 0);
    /* A cursor given back and claimed again in one producer cycle doesn't inherit the stall count */
    c0 = zynring_claim(&r.hdr);
    c1 = zynring_claim(&r.hdr);
    push(&r.hdr, 500, 0, 0, msg, 3);
    for (int cycle = 0; cycle < 4; ++cycle) {
        zynring_watchdog(&r.hdr);
        zynring_release(&r.hdr, c0, zynring_written(&r.hdr));
    }
    zynring_unclaim(&r.hdr, c1);
    CHECK(zynring_claim(&r.hdr) == c1);
    push(&r.hdr, 501, 0, 0, msg, 3);
    CHECK(zynring_watchdog(&r.hdr) == 0 && r.hdr.wd_count[c1] == 0);
    zynring_unclaim(&r.hdr, c1);
    zynring_unclaim(&r.hdr, c0);

    /* The MIDI record: every field; long messages cut at 8 bytes, short ones zero-padded */
    c0 = zynring_claim(&r.hdr);
    uint8_t ump[12] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12};
    zynring_midi_meta meta = {9, zynring_id_make(ZYNRING_ID_ROUTER, 5), zynring_id_make(ZYNRING_ID_ZYNSEQ, 7), 4, 6,
                              ZYNRING_MIDI_DERIVED | ZYNRING_MIDI_MPE, 3, 61};
    zynring_midi_push(&r.hdr, &meta, ump, 12);
    const zynring_midi* m = (const zynring_midi*)zynring_at(&r.hdr, zynring_read_index(&r.hdr, c0));
    CHECK(m->frame == 9 && m->size == 8 && m->data[7] == 8 && m->zmip == 4 && m->zmop == 6);
    CHECK(m->id == 0x20000005u && m->parent == 0x10000007u && m->flags == (ZYNRING_MIDI_DERIVED | ZYNRING_MIDI_MPE));
    CHECK(m->src_chan == 3 && m->src_key == 61 && m->reserved[0] == 0 && m->reserved[1] == 0 && m->reserved2 == 0);
    meta.frame = 10;
    zynring_midi_push(&r.hdr, &meta, msg, 2);
    m = (const zynring_midi*)zynring_at(&r.hdr, zynring_read_index(&r.hdr, c0) + 1);
    CHECK(m->size == 2 && m->data[1] == msg[1] && m->data[2] == 0 && m->data[7] == 0);
    zynring_unclaim(&r.hdr, c0);

    /* Ids: origin bits, the counter wraps and skips 0 */
    CHECK(zynring_id_origin(zynring_id_make(ZYNRING_ID_EXPANDER, 1)) == ZYNRING_ID_EXPANDER);
    CHECK(zynring_id_next(ZYNRING_ID_ROUTER, 0) == 0x20000001u);
    CHECK(zynring_id_next(ZYNRING_ID_ROUTER, 0x2FFFFFFFu) == 0x20000001u);
    CHECK((zynring_id_make(7, 0xFFFFFFFFu) & 0x80000000u) == 0);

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
static uint32_t s_seq_written = 0; /* producer: messages tried while a reader was live (the seq numbers) */
static uint32_t s_watchdog_evictions = 0;

typedef struct {
    const char* name;
    int kind;            /* 0 fast, 1 slow, 2 staller */
    unsigned seed;
    uint32_t read, bad, gaps, missing, resumed, claims, torn;
} reader_t;

static void nap_us(long us) {
    struct timespec ts = {0, us * 1000};
    nanosleep(&ts, NULL);
}

static void* producer(void* arg) {
    (void)arg;
    unsigned seed = 1;
    for (uint32_t round = 0; round < s_rounds; ++round) {
        s_watchdog_evictions += __builtin_popcount(zynring_watchdog(&sr.hdr));
        int burst = rand_r(&seed) % 16;
        for (int i = 0; i < burst; ++i) {
            if (!zynring_has_reader(&sr.hdr))
                continue;
            uint32_t seq = s_seq_written++;
            uint8_t msg[8];
            for (int b = 0; b < 8; ++b)
                msg[b] = (uint8_t)(seq >> (b % 4 * 8)) ^ (uint8_t)b;
            zynring_midi_meta meta = {seq, seq * 3u, seq ^ 0x5555u, (uint8_t)(seq & 0x1F), (uint8_t)(seq % 17),
                                      (uint8_t)(seq & 3), (uint8_t)(seq & 15), (uint8_t)(seq & 127)};
            zynring_midi_push(&sr.hdr, &meta, msg, 1 + seq % 8);
        }
        /* a producer "cycle": ~20 us */
        if (round % 4 == 0)
            nap_us(20);
    }
    __atomic_store_n(&s_done, 1, __ATOMIC_RELEASE);
    return NULL;
}

static int record_ok(const zynring_midi* m) {
    uint32_t seq = m->frame;
    int ok = m->id == seq * 3u && m->parent == (seq ^ 0x5555u) && m->zmip == (seq & 0x1F) && m->zmop == seq % 17 &&
             m->flags == (seq & 3) && m->src_chan == (seq & 15) && m->src_key == (seq & 127) && m->size == 1 + seq % 8;
    for (int b = 0; ok && b < 8; ++b) {
        uint8_t want = b < m->size ? ((uint8_t)(seq >> (b % 4 * 8)) ^ (uint8_t)b) : 0;
        ok = m->data[b] == want;
    }
    return ok;
}

static void* reader(void* arg) {
    reader_t* rd = (reader_t*)arg;
    int c = zynring_claim(&sr.hdr);
    ++rd->claims;
    uint32_t last = 0;
    int have_last = 0;
    for (uint32_t iter = 0; !__atomic_load_n(&s_done, __ATOMIC_ACQUIRE); ++iter) {
        if (c < 0) {
            c = zynring_claim(&sr.hdr);
            ++rd->claims;
            have_last = 0;
            continue;
        }
        if (zynring_resume(&sr.hdr, c)) {
            ++rd->resumed;
            have_last = 0; /* records were lost */
        }
        uint32_t end = zynring_written(&sr.hdr);
        uint32_t i = zynring_read_index(&sr.hdr, c);
        uint32_t bad = 0, gaps = 0, missing = 0;
        for (; i != end; ++i) {
            const zynring_midi* m = (const zynring_midi*)zynring_at(&sr.hdr, i);
            uint32_t seq = m->frame;
            int ok = record_ok(m);
            if (have_last && (int32_t)(seq - last) <= 0)
                ok = 0; /* in order */
            if (have_last && seq != last + 1) {
                ++gaps; /* records dropped (the ring was full for the slowest live cursor) */
                missing += seq - last - 1;
            }
            if (!ok)
                ++bad;
            last = seq;
            have_last = 1;
            ++rd->read;
        }
        /* Evicted while it read (a stall inside the loop): the producer may have overwritten what it read, so the
           batch doesn't count (zynring_resume next round) */
        if (!zynring_cursor_live(&sr.hdr, c)) {
            ++rd->torn;
            have_last = 0;
        } else {
            rd->bad += bad;
            rd->gaps += gaps;
            rd->missing += missing;
        }
        zynring_release(&sr.hdr, c, end);
        int r = rand_r(&rd->seed) % 1000;
        if (rd->kind == 1) {
            nap_us(200);
        } else if (rd->kind == 2) {
            if (r < 5 || iter == 10)
                nap_us(20000); /* a stall: ~1000 producer rounds, the watchdog's limit is 256 */
            else if (r < 8) {
                zynring_unclaim(&sr.hdr, c);
                c = -1;
            } else
                nap_us(50);
        } else if (r < 300) {
            sched_yield();
        }
    }
    zynring_unclaim(&sr.hdr, c);
    return NULL;
}

static int stress(uint32_t rounds) {
    zynring_init(&sr.hdr, CAP, sizeof(zynring_midi));
    zynring_set_stall_cycles(&sr.hdr, 256);
    s_rounds = rounds;
    reader_t readers[3] = {{"fast", 0, 2, 0, 0, 0, 0, 0, 0, 0}, {"slow", 1, 3, 0, 0, 0, 0, 0, 0, 0},
                           {"staller", 2, 4, 0, 0, 0, 0, 0, 0, 0}};
    pthread_t p, t[3];
    for (int i = 0; i < 3; ++i)
        pthread_create(&t[i], NULL, reader, &readers[i]);
    pthread_create(&p, NULL, producer, NULL);
    pthread_join(p, NULL);
    for (int i = 0; i < 3; ++i)
        pthread_join(t[i], NULL);
    uint32_t pushed = sr.hdr.pushed, dropped = sr.hdr.dropped;
    uint32_t bad = 0;
    printf("ok stress: tried %u pushed %u dropped %u evicted %u", s_seq_written, pushed, dropped, sr.hdr.evicted);
    for (int i = 0; i < 3; ++i) {
        printf(" | %s reads %u gaps %u missing %u resumed %u claims %u torn %u", readers[i].name, readers[i].read,
               readers[i].gaps, readers[i].missing, readers[i].resumed, readers[i].claims, readers[i].torn);
        bad += readers[i].bad;
        /* A live cursor misses only records the producer dropped */
        if (readers[i].missing > dropped)
            ++bad;
    }
    printf(" | bad %u\n", bad);
    if (bad || pushed + dropped != s_seq_written || readers[0].read == 0 || readers[1].read == 0 ||
        sr.hdr.evicted != s_watchdog_evictions || sr.hdr.evicted == 0 || readers[2].resumed == 0 || sr.hdr.claimed ||
        sr.hdr.live) {
        fprintf(stderr, "stress failed\n");
        return 1;
    }
    return 0;
}

#include "ring_layout.h"

static int layout(void) {
    print_layout();
    return 0;
}

int main(int argc, char** argv) {
    if (argc > 1 && !strcmp(argv[1], "stress"))
        return stress(argc > 2 ? (uint32_t)atoi(argv[2]) : 20000);
    if (argc > 1 && !strcmp(argv[1], "layout"))
        return layout();
    return basic();
}
