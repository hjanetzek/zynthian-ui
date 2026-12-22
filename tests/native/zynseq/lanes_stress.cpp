// Note lane sets (zynlibs/zynseq/notelanes.cpp) under concurrent edit and playback, for ThreadSanitizer and
// AddressSanitizer (test_note_lanes_stress.py).
//
// A "player" thread runs callback-like cycles: noteLanesEnterRT(), the ids of the notes that start (read from
// the published event table, as the player reads StepEvent::m_nLanes), noteLanesGet() and an evaluation of
// every lane over the note, noteLanesExitRT(). An "editor" thread adds sets, points notes at them (single and
// group edits), keeps a short undo history of event tables, drops it, and collects. A freed set read by the
// player, or a set leaked at the end, is a sanitizer error.
//
// The clip lanes bridge (zynlanes.h): the player also stages its note-ons (noteLanesStage, the set by id and
// pointer) and sends them a cycle or two later (noteLanesSent: the set copied into the ring's record, read by id
// inside the epoch, after edits replaced it meanwhile); a "renderer" thread reads the ring (the consumer: zynmod's
// callback) and checks each record's points. A data race on the ring or a copy from a freed set is an error.
//
// Usage: lanes_stress [iterations]

#include "notelanes.h"
#include "../zynlanes.h"

#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <random>
#include <thread>
#include <vector>

static const int NOTES = 64;
static std::atomic<uint32_t> g_events[NOTES];     // The "pattern": each note's lanes id
static std::atomic<bool> g_stop{false};
static std::atomic<uint64_t> g_cycles{0}, g_reads{0};

static std::atomic<uint64_t> g_records{0}, g_staged{0}, g_bad{0};

// The renderer's side: records in [its cursor's read index, write), checked, released
static void renderer() {
    zynlanes_ring* ring = (zynlanes_ring*)noteLanesRing();
    int c = zynring_claim(&ring->hdr);
    while (!g_stop.load()) {
        zynring_resume(&ring->hdr, c);
        uint32_t w = zynring_written(&ring->hdr);
        for (uint32_t i = zynring_read_index(&ring->hdr, c); i != w; ++i) {
            const zynlanes_record* r = zynlanes_at(ring, i);
            for (int l = 0; l < ZYNLANES_LANES; ++l) {
                if (r->n_points[l] > ZYNLANES_MAX_POINTS)
                    g_bad.fetch_add(1);
                for (int k = 1; k < r->n_points[l]; ++k)
                    if (r->points[l][k].pos < r->points[l][k - 1].pos)
                        g_bad.fetch_add(1);
            }
            if (r->note >= 128 || r->steps_per_beat != 4.0f)
                g_bad.fetch_add(1);
            g_records.fetch_add(1, std::memory_order_relaxed);
        }
        zynring_release(&ring->hdr, c, w);
        std::this_thread::yield();
    }
    zynring_unclaim(&ring->hdr, c);
}

static void player() {
    std::mt19937 rng(1);
    float sink = 0.0f;
    uint32_t frame = 0, tick = 0;
    std::vector<uint32_t> pending;      // staged note-ons, sent a cycle or two later
    while (!g_stop.load()) {
        noteLanesEnterRT();
        frame += 256;
        tick += 20;
        // the note-ons scheduled before: sent now (their sets copied into the ring)
        for (size_t k = 0; k < pending.size();) {
            if (rng() & 1) {
                noteLanesSent(pending[k], frame, 0, uint8_t(rng() & 0x7F), 100);
                pending[k] = pending.back();
                pending.pop_back();
            } else {
                ++k;
            }
        }
        if (pending.size() > 64)
            pending.clear();    // (a schedule cleared: the stages expire)
        noteLanesStageExpire(tick, 400);
        for (int n = 0; n < NOTES; ++n) {
            if ((rng() & 3) != 0)
                continue;   // a note that doesn't start in this cycle
            uint32_t id = g_events[n].load(std::memory_order_relaxed);
            const NoteLanes* pSet = noteLanesGet(id);
            if (noteLanesBridgeActive()) {
                NoteLanesStage stage;
                stage.setId = id;
                stage.pSet = pSet;
                stage.duration = 4.0f;
                stage.tick = tick;
                uint32_t h = noteLanesStage(stage);
                if (h) {
                    pending.push_back(h);
                    g_staged.fetch_add(1, std::memory_order_relaxed);
                }
            }
            if (!pSet)
                continue;
            for (uint8_t l = 0; l < NOTE_LANES; ++l)
                for (float pos = 0.0f; pos < 4.0f; pos += 0.25f)
                    sink += pSet->value(l, pos, 4.0f);
            g_reads.fetch_add(1, std::memory_order_relaxed);
        }
        noteLanesExitRT();
        g_cycles.fetch_add(1, std::memory_order_relaxed);
        if (sink < -1.0f)
            printf("never\n");
    }
}

static NoteLanes* randomSet(std::mt19937& rng) {
    NoteLanes* pSet = new NoteLanes();
    int nLanes = 1 + rng() % NOTE_LANES;
    for (int l = 0; l < nLanes; ++l) {
        int n = 1 + rng() % 16;
        for (int i = 0; i < n; ++i)
            pSet->lane[l].points.push_back(NoteLanePoint{i * 0.5f, uint16_t(rng()), uint8_t(rng() % 3), int8_t(rng())});
        if (rng() & 1)
            pSet->lane[l].flags = NOTE_LANE_FLAG_STRETCH;
    }
    return pSet;
}

int main(int argc, char** argv) {
    int iterations = argc > 1 ? atoi(argv[1]) : 20000;
    std::thread rt(player);
    std::thread rd(renderer);
    std::mt19937 rng(2);
    std::deque<std::vector<uint32_t>> history;   // undo snapshots of the event table
    uint64_t collections = 0;
    for (int it = 0; it < iterations; ++it) {
        uint32_t id = noteLanesAdd(randomSet(rng));
        if (rng() & 1) {
            g_events[rng() % NOTES].store(id, std::memory_order_relaxed);   // single note
        } else {
            int first = rng() % NOTES, count = 1 + rng() % 8;               // group edit
            for (int n = first; n < first + count && n < NOTES; ++n)
                g_events[n].store(id, std::memory_order_relaxed);
        }
        if (rng() % 7 == 0)
            g_events[rng() % NOTES].store(0, std::memory_order_relaxed);   // curves removed
        // Undo history: a snapshot per edit, at most 16, sometimes dropped (a load)
        std::vector<uint32_t> snap(NOTES);
        for (int n = 0; n < NOTES; ++n)
            snap[n] = g_events[n].load(std::memory_order_relaxed);
        history.push_back(snap);
        if (history.size() > 16)
            history.pop_front();
        if (rng() % 500 == 0)
            history.clear();
        if (noteLanesWantCollect() || rng() % 50 == 0) {
            std::vector<bool> marks(NOTE_LANES_SLOTS, false);
            for (int n = 0; n < NOTES; ++n)
                marks[g_events[n].load(std::memory_order_relaxed)] = true;
            for (const auto& s : history)
                for (uint32_t i : s)
                    marks[i] = true;
            noteLanesCollect(marks);
            ++collections;
        }
    }
    g_stop.store(true);
    rt.join();
    rd.join();
    // Everything unused at the end: all sets freed (LeakSanitizer checks)
    for (int n = 0; n < NOTES; ++n)
        g_events[n].store(0);
    std::vector<bool> none(NOTE_LANES_SLOTS, false);
    noteLanesCollect(none);
    noteLanesCollect(none);
    noteLanesReclaim();
    zynlanes_ring* ring = (zynlanes_ring*)noteLanesRing();
    printf("cycles %llu reads %llu collections %llu sets left %u retired %u bytes %zu staged %llu records %llu "
           "dropped %u bad %llu\n",
           (unsigned long long)g_cycles.load(), (unsigned long long)g_reads.load(), (unsigned long long)collections,
           noteLanesCount(), noteLanesRetired(), noteLanesBytes(), (unsigned long long)g_staged.load(),
           (unsigned long long)g_records.load(), ring->hdr.dropped, (unsigned long long)g_bad.load());
    return noteLanesCount() == 0 && noteLanesRetired() == 0 && noteLanesBytes() == 0 && g_bad.load() == 0 &&
                   g_records.load() > 0
               ? 0
               : 1;
}
