/* zynmod's table swap under ThreadSanitizer / AddressSanitizer (tests/native/zynmod/test_stress.py):
 * a "callback" thread runs offline cycles while a configuration thread adds and removes slots,
 * commits, sets bases and depths and reads the monitor. Built from zynmod.c with -fsanitize.
 * The clip lanes ring (zynlanes.h): a "zynseq" thread writes records while it has a reader, the
 * configuration thread attaches and detaches it, the callback reads and matches them.
 * A router output ring (zynring_midi records with note ids): a "router" thread writes records while it has a
 * reader (with its watchdog), the configuration thread attaches and detaches it to expanders (input and pair
 * mode) and MIDI inputs, the callback reads them. */
#include "zynmod.h"
#include "../zynlanes.h"

#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>

static atomic_int stop;
static atomic_long cycles;

static atomic_long rt_frame;     /* the callback's frame (its cycles x 64): the router's records near it */

static void* rt_thread(void* arg) {
    (void)arg;
    unsigned seed = 11;
    while (!atomic_load(&stop)) {
        /* notes, pressure, bends, the pedal into every expander slot (queued on this thread: the
           offline queue belongs to the callback's thread) */
        for (int x = 0; x < ZYNMOD_MAX_EXPANDERS; ++x) {
            uint8_t ev[3] = {(uint8_t)(0x80 | ((rand_r(&seed) % 7) << 4) | (rand_r(&seed) % 4)),
                             (uint8_t)(rand_r(&seed) % 128), (uint8_t)(rand_r(&seed) % 128)};
            if ((ev[0] & 0xF0) == 0xB0)
                ev[1] = (uint8_t[]){64, 74, 123, 1}[rand_r(&seed) % 4];
            zynmod_offline_expander_midi(x, (uint32_t)(rand_r(&seed) % 64), ev, 3);
        }
        if (zynmod_offline_process(64) != 0)
            abort();
        atomic_fetch_add(&cycles, 1);
        atomic_fetch_add(&rt_frame, 64);
    }
    return NULL;
}

static zynlanes_ring lane_ring;
static atomic_long lane_records;

/* zynseq's side: a record per "note-on" while the ring has a reader (its frames near the callback's) */
static void* lane_thread(void* arg) {
    (void)arg;
    unsigned seed = 13;
    uint32_t frame = 0;
    while (!atomic_load(&stop)) {
        frame += 64;
        zynring_watchdog(&lane_ring.hdr);
        if (!zynring_has_reader(&lane_ring.hdr))
            continue;
        zynlanes_record* r = (zynlanes_record*)zynring_reserve(&lane_ring.hdr);
        if (!r)
            continue;
        r->frame = frame + (uint32_t)(rand_r(&seed) % 64);
        r->channel = (uint8_t)(rand_r(&seed) % 4);
        r->note = (uint8_t)(rand_r(&seed) % 128);
        r->steps_per_beat = 4.0f;
        r->duration = 1.0f + (float)(rand_r(&seed) % 4);
        r->stretch = (uint8_t)(rand_r(&seed) % 16);
        r->bipolar = (uint8_t)(rand_r(&seed) % 16);
        for (int l = 0; l < ZYNLANES_LANES; ++l) {
            int n = rand_r(&seed) % 8;
            r->n_points[l] = (uint8_t)n;
            r->rest[l] = (uint16_t)rand_r(&seed);
            for (int k = 0; k < n; ++k) {
                r->points[l][k].pos = 0.5f * (float)k;
                r->points[l][k].value = (uint16_t)rand_r(&seed);
                r->points[l][k].shape = (uint8_t)(rand_r(&seed) % 3);
                r->points[l][k].curve = (int8_t)rand_r(&seed);
            }
        }
        zynring_commit(&lane_ring.hdr);
        atomic_fetch_add(&lane_records, 1);
    }
    return NULL;
}

static struct {
    zynring hdr;
    zynring_midi rec[512];
} midi_ring;
static atomic_long midi_records;

/* the router's side: note ons and offs with ids, pressure, bends, CCs, while the ring has a reader */
static void* router_thread(void* arg) {
    (void)arg;
    unsigned seed = 17;
    uint32_t id = 0;
    while (!atomic_load(&stop)) {
        zynring_watchdog(&midi_ring.hdr);
        if (!zynring_has_reader(&midi_ring.hdr))
            continue;
        uint8_t d[3] = {(uint8_t)(0x80 | ((rand_r(&seed) % 7) << 4) | (rand_r(&seed) % 16)),
                        (uint8_t)(rand_r(&seed) % 128), (uint8_t)(rand_r(&seed) % 128)};
        zynring_midi_meta m = {(uint32_t)atomic_load(&rt_frame) + (uint32_t)(rand_r(&seed) % 128),
                               (d[0] & 0xE0) == 0x80 ? zynring_id_next(ZYNRING_ID_ROUTER, id = id + (rand_r(&seed) % 2)) : 0,
                               0, 0, 0, (uint8_t)(rand_r(&seed) % 4), d[0] & 0x0F, d[1]};
        if (zynring_midi_push(&midi_ring.hdr, &m, d, 3))
            atomic_fetch_add(&midi_records, 1);
    }
    return NULL;
}

static double frand(unsigned* seed) {
    return (double)rand_r(seed) / RAND_MAX;
}

/* the ring changes (offline: each waits for the offline cycle that runs now, if one does; never for a moment
   without one, this callback runs them back to back): how many, the longest, all together */
static long ring_calls;
static double ring_wait_max, ring_wait_total;

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static void ring_call_done(double t0) {
    double dt = now_ms() - t0;
    ++ring_calls;
    ring_wait_total += dt;
    if (dt > ring_wait_max)
        ring_wait_max = dt;
}

int main(int argc, char** argv) {
    long ops = argc > 1 ? atol(argv[1]) : 20000;
    unsigned seed = 7;
    if (zynmod_init_offline(48000, 256))
        return 2;
    zynmod_set_monitor_interval(64);
    pthread_t th, lth, mth;
    zynlanes_init(&lane_ring);
    zynring_init(&midi_ring.hdr, 512, sizeof(zynring_midi));
    zynring_set_stall_cycles(&midi_ring.hdr, 0);
    /* (the watchdog off: this producer loops far faster than the cycles; an eviction while the reader reads
       lets the producer overwrite records under it, a race of the eviction itself, zynring.h) */
    zynring_set_stall_cycles(&lane_ring.hdr, 0);
    pthread_create(&th, NULL, rt_thread, NULL);
    pthread_create(&lth, NULL, lane_thread, NULL);
    pthread_create(&mth, NULL, router_thread, NULL);
    int srcs[64], tgts[128], binds[512], zms[32], midis[16], exps[4];
    int ns = 0, nt = 0, nb = 0, nz = 0, nm = 0, nx = 0;
    zynmod_range range = {-1.0, 1.0, 1, 0};
    zynmod_map map = {0};
    map.vmin = -1.0;
    map.vmax = 1.0;
    map.kind = ZYNMOD_MAP_LINEAR;
    zynmod_mon_source ms[64];
    zynmod_mon_target mt[64];
    for (long i = 0; i < ops; ++i) {
        double r = frand(&seed);
        if (r < 0.15 && ns < 30) {
            int s = zynmod_source_cv(&range);
            if (s >= 0)
                srcs[ns++] = s;
        } else if (r < 0.3 && nt < 30) {
            int t = zynmod_target_cv(&map, 0.0);
            if (t >= 0)
                tgts[nt++] = t;
        } else if (r < 0.5 && ns && nt && nb < 500) {
            int b = zynmod_binding(srcs[rand_r(&seed) % ns], tgts[rand_r(&seed) % nt], frand(&seed) * 2 - 1,
                                   rand_r(&seed) % 3, rand_r(&seed) % 2, 0.0, 1.0, (int)i);
            if (b >= 0)
                binds[nb++] = b;
        } else if (r < 0.58 && ns) {
            int k = rand_r(&seed) % ns;
            zynmod_source_remove(srcs[k]);
            srcs[k] = srcs[--ns];
        } else if (r < 0.66 && nt) {
            int k = rand_r(&seed) % nt;
            zynmod_target_remove(tgts[k]);
            tgts[k] = tgts[--nt];
        } else if (r < 0.72 && nb) {
            int k = rand_r(&seed) % nb;
            zynmod_binding_remove(binds[k]);
            binds[k] = binds[--nb];
        } else if (r < 0.76) {
            /* ZM modulators (M2b): a modulator, its outputs as sources, a parameter as a target,
               parameters, MIDI inputs */
            double q = frand(&seed);
            if (q < 0.2 && nz < 30) {
                int z = zynmod_zm_add(rand_r(&seed) % (ZYNMOD_ZM_LANES + 1));
                if (z >= 0)
                    zms[nz++] = z;
            } else if (q < 0.4 && nz && ns < 60) {
                int s = zynmod_source_zm(zms[rand_r(&seed) % nz], rand_r(&seed) % ZYNMOD_ZM_OUTPUTS);
                if (s >= 0)
                    srcs[ns++] = s;
            } else if (q < 0.55 && nz && nt < 120) {
                int t = zynmod_target_zm(zms[rand_r(&seed) % nz], rand_r(&seed) % ZYNMOD_ZP_COUNT, &map, 0.5);
                if (t >= 0)
                    tgts[nt++] = t;
            } else if (q < 0.7 && nz) {
                zynmod_zm_set_param(zms[rand_r(&seed) % nz], rand_r(&seed) % ZYNMOD_ZP_COUNT, frand(&seed) * 10);
            } else if (q < 0.8 && nm < 14) {
                int m = zynmod_midi_in();
                if (m >= 0)
                    midis[nm++] = m;
            } else if (q < 0.88 && nz && nm) {
                zynmod_zm_set_midi(zms[rand_r(&seed) % nz], midis[rand_r(&seed) % nm]);
            } else if (q < 0.94 && nm) {
                int k = rand_r(&seed) % nm;
                zynmod_midi_in_remove(midis[k]);
                midis[k] = midis[--nm];
            } else if (nz) {
                /* (its sources and targets go too: the pools' slots may be stale, removing them is refused) */
                int k = rand_r(&seed) % nz;
                zynmod_zm_remove(zms[k]);
                zms[k] = zms[--nz];
            }
        } else if (r < 0.80) {
            /* MPE expanders: added, removed, modulators following them, per-voice targets,
               parameters, reductions, the MCM, their info */
            double q = frand(&seed);
            if (q < 0.15 && nx < 4) {
                int x = zynmod_expander_add();
                if (x >= 0)
                    exps[nx++] = x;
            } else if (q < 0.25 && nx) {
                int k = rand_r(&seed) % nx;
                zynmod_expander_remove(exps[k]);
                exps[k] = exps[--nx];
            } else if (q < 0.45 && nx && nz) {
                zynmod_zm_set_expander(zms[rand_r(&seed) % nz], rand_r(&seed) % 3 ? exps[rand_r(&seed) % nx] : -1);
            } else if (q < 0.6 && nx && nt < 120) {
                int t = zynmod_target_mpe(exps[rand_r(&seed) % nx], rand_r(&seed) % 3, (int)(rand_r(&seed) % 128), &map,
                                          0.0);
                if (t >= 0)
                    tgts[nt++] = t;
            } else if (q < 0.75 && nx) {
                zynmod_expander_set_param(exps[rand_r(&seed) % nx], rand_r(&seed) % ZYNMOD_EP_COUNT,
                                          1.0 + frand(&seed) * 15);
            } else if (q < 0.85 && nb) {
                zynmod_binding_reduce(binds[rand_r(&seed) % nb], rand_r(&seed) % 4);
            } else if (nx) {
                zynmod_expander_send_mcm(exps[rand_r(&seed) % nx]);
                zynmod_expander_stats xs;
                zynmod_expander_info(exps[rand_r(&seed) % nx], &xs);
            }
        } else if (r < 0.85) {
            zynmod_commit(0);
        } else if (r < 0.95) {
            if (nb)
                zynmod_set_depth(binds[rand_r(&seed) % nb], frand(&seed));
            if (nt)
                zynmod_set_base(tgts[rand_r(&seed) % nt], frand(&seed));
        } else {
            zynmod_monitor_sources(ms, 64, 1);
            zynmod_monitor_targets(mt, 64);
            zynmod_stats st;
            zynmod_get_stats(&st);
            zynmod_transport tp;
            zynmod_transport_info(&tp);
            zynmod_set_tempo(60.0 + frand(&seed) * 120.0, 1.0, 4);
            /* the clip lanes ring attached or detached, a Lanes modulator's counters */
            double t0 = now_ms();
            zynmod_set_lane_ring(rand_r(&seed) % 4 ? &lane_ring : NULL);
            ring_call_done(t0);
            /* the router ring attached to an expander (input or pair mode) or a MIDI input, or detached */
            if (nx) {
                t0 = now_ms();
                zynmod_expander_set_ring(exps[rand_r(&seed) % nx], rand_r(&seed) % 4 ? &midi_ring.hdr : NULL,
                                         1 + (int)(rand_r(&seed) % 2));
                ring_call_done(t0);
            }
            if (nm) {
                t0 = now_ms();
                zynmod_midi_in_set_ring(midis[rand_r(&seed) % nm], rand_r(&seed) % 3 ? &midi_ring.hdr : NULL);
                ring_call_done(t0);
            }
            if (nz) {
                zynmod_lanes_stats ls;
                zynmod_lanes_info(zms[rand_r(&seed) % nz], &ls);
            }
        }
    }
    zynmod_commit(1000);
    atomic_store(&stop, 1);
    pthread_join(th, NULL);
    pthread_join(lth, NULL);
    pthread_join(mth, NULL);
    zynmod_stats st;
    zynmod_get_stats(&st);
    printf("ops %ld cycles %ld swaps %llu gen %u acked %u lane records %ld router records %ld\n", ops,
           atomic_load(&cycles), (unsigned long long)st.swaps, st.gen, st.acked_gen, atomic_load(&lane_records),
           atomic_load(&midi_records));
    printf("ring calls %ld wait max %.1f ms total %.1f ms\n", ring_calls, ring_wait_max, ring_wait_total);
    zynmod_end();
    if (midi_ring.hdr.claimed)
        return 4;     /* a router ring cursor not given back */
    return st.gen == st.acked_gen ? 0 : 3;
}
