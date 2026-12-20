// Note lane sets (zynlibs/zynseq/notelanes.cpp) under concurrent edit and playback, for ThreadSanitizer and
// AddressSanitizer (test_note_lanes_stress.py).
//
// A "player" thread runs callback-like cycles: noteLanesEnterRT(), the ids of the notes that start (read from
// the published event table, as the player reads StepEvent::m_nLanes), noteLanesGet() and an evaluation of
// every lane over the note, noteLanesExitRT(). An "editor" thread adds sets, points notes at them (single and
// group edits), keeps a short undo history of event tables, drops it, and collects. A freed set read by the
// player, or a set leaked at the end, is a sanitizer error.
//
// Usage: lanes_stress [iterations]

#include "notelanes.h"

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

static void player() {
    std::mt19937 rng(1);
    float sink = 0.0f;
    while (!g_stop.load()) {
        noteLanesEnterRT();
        for (int n = 0; n < NOTES; ++n) {
            if ((rng() & 3) != 0)
                continue;   // a note that doesn't start in this cycle
            uint32_t id = g_events[n].load(std::memory_order_relaxed);
            const NoteLanes* pSet = noteLanesGet(id);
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
    // Everything unused at the end: all sets freed (LeakSanitizer checks)
    for (int n = 0; n < NOTES; ++n)
        g_events[n].store(0);
    std::vector<bool> none(NOTE_LANES_SLOTS, false);
    noteLanesCollect(none);
    noteLanesCollect(none);
    noteLanesReclaim();
    printf("cycles %llu reads %llu collections %llu sets left %u retired %u bytes %zu\n",
           (unsigned long long)g_cycles.load(), (unsigned long long)g_reads.load(), (unsigned long long)collections,
           noteLanesCount(), noteLanesRetired(), noteLanesBytes());
    return noteLanesCount() == 0 && noteLanesRetired() == 0 && noteLanesBytes() == 0 ? 0 : 1;
}
