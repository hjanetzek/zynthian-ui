// Lane recording (lanerecord.cpp) under ThreadSanitizer / AddressSanitizer: a callback-like thread records notes
// with poly pressure, MPE expression, an armed CC and external values in cycles; the worker thread reads the capture
// ring and pushes values into the value ring; a third thread switches overdub and learn. Checks: every sample's
// note was started and not ended before it, every started note ends (note-off or cancel), no allocation in the
// callback's lane recording calls (the note's own Pattern::addNote at the note-off excepted: pre-existing).
// Built by test_lane_record_stress.py from lanerecord.cpp, pattern.cpp and notelanes.cpp.

#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <new>
#include <random>
#include <thread>

#include "lanerecord.h"
#include "pattern.h"
#include "../zynring.h"

static thread_local bool t_bCheck = false;
static std::atomic<uint64_t> g_nRtAllocs{0};

void* operator new(size_t n) {
    if (t_bCheck)
        g_nRtAllocs.fetch_add(1, std::memory_order_relaxed);
    void* p = malloc(n ? n : 1);
    if (!p)
        throw std::bad_alloc();
    return p;
}
void operator delete(void* p) noexcept { free(p); }
void operator delete(void* p, size_t) noexcept { free(p); }

static std::atomic<bool> g_bDone{false};
static std::atomic<uint64_t> g_nCycles{0};

static void callback(int cycles) {
    Pattern pattern(4, 4);
    NoteLaneDef& d0 = pattern.getLaneDef(0);
    d0.source.type = NOTE_LANE_SRC_POLY;
    NoteLaneDef& d1 = pattern.getLaneDef(1);
    d1.source.type = NOTE_LANE_SRC_CC;
    d1.source.cc = 1;
    NoteLaneDef& d2 = pattern.getLaneDef(2);
    d2.source.type = NOTE_LANE_SRC_VALUE;
    d2.source.slot = LANE_VALUE_TOUCH;
    std::mt19937 rng(7);
    uint32_t clocks = pattern.getSteps() * pattern.getClocksPerStep();
    uint32_t pos = 0;
    bool held[2][16] = {};
    for (int c = 0; c < cycles; ++c) {
        LaneRecordCtx ctx;
        ctx.pattern = &pattern;
        ctx.patternId = 1;
        ctx.recording = (c / 500) % 4 != 3;          // recording, and a quarter of the time not (overdub / drop)
        ctx.overdub = !ctx.recording && laneRecordGetOverdub();
        ctx.pos = pos;
        t_bCheck = true;
        laneRecordBeginCycle(ctx);
        t_bCheck = false;
        for (int e = 0; e < 8; ++e) {
            pos = (pos + 7) % clocks;
            ctx.pos = pos;
            uint8_t zmip = rng() & 1, chan = 1 + rng() % 15;
            uint8_t flags = zmip ? ZYNRING_MIDI_MPE : 0;
            int what = rng() % 10;
            if (what == 0 && ctx.recording && !held[zmip][chan]) {
                t_bCheck = true;
                laneRecordNoteOn(ctx, zmip, flags, chan, 60 + chan, 100);
                t_bCheck = false;
                held[zmip][chan] = true;
            } else if (what == 1 && held[zmip][chan]) {
                laneRecordNoteOff(ctx, zmip, chan, 60 + chan);   // adds the note (allocates: not checked)
                held[zmip][chan] = false;
            } else {
                uint8_t msg[3];
                switch (what % 4) {
                    case 0: msg[0] = 0xA0 | chan; msg[1] = 60 + chan; msg[2] = rng() & 0x7F; break;
                    case 1: msg[0] = 0xB0 | chan; msg[1] = (rng() & 1) ? 1 : 74; msg[2] = rng() & 0x7F; break;
                    case 2: msg[0] = 0xD0 | chan; msg[1] = rng() & 0x7F; msg[2] = 0; break;
                    default: msg[0] = 0xE0 | chan; msg[1] = rng() & 0x7F; msg[2] = rng() & 0x7F; break;
                }
                if (rng() % 16 == 0)
                    msg[0] &= 0xF0;  // the master channel
                t_bCheck = true;
                laneRecordExpression(ctx, zmip, (msg[0] & 0x0F) ? flags : (flags ? flags | ZYNRING_MIDI_MASTER : 0), msg, 3);
                t_bCheck = false;
            }
            if (!ctx.recording)
                for (auto& z : held)
                    for (bool& h : z)
                        h = false;
        }
        LaneValueIn v;
        t_bCheck = true;
        for (int i = 0; i < LANE_VALUE_SIZE && laneRecordNextValue(&v); ++i)   // as the callback: one ring's worth
            laneRecordValue(ctx, v.slot, v.value);
        t_bCheck = false;
        g_nCycles.fetch_add(1, std::memory_order_relaxed);
        if (c % 64 == 0)
            std::this_thread::yield();
    }
    // End: recording off drops what is held
    LaneRecordCtx ctx;
    ctx.pattern = &pattern;
    laneRecordBeginCycle(ctx);
    g_bDone.store(true);
}

int main(int argc, char** argv) {
    int cycles = argc > 1 ? atoi(argv[1]) : 20000;
    laneCaptureSetReader(true);
    std::thread rt(callback, cycles);
    std::thread ctl([] {
        std::mt19937 rng(3);
        while (!g_bDone.load()) {
            laneRecordSetOverdub(rng() & 1);
            if (rng() % 8 == 0)
                laneRecordSetLearn(rng() % 4);
            laneRecordSetBendRanges(48, 2 + rng() % 12);
            std::this_thread::yield();
        }
    });
    std::map<uint32_t, int> open;   // id: 1 started
    uint64_t reads = 0, bad = 0, samples = 0, ended = 0, pushed = 0;
    LaneCapture buf[256];
    std::mt19937 rng(5);
    while (true) {
        bool done = g_bDone.load();
        if (laneValuePush(0, LANE_VALUE_TOUCH, rng() & 0xFFFF))
            ++pushed;
        std::this_thread::sleep_for(std::chrono::microseconds(20));   // the worker: a value per tick
        uint32_t n;
        while ((n = laneCaptureRead(buf, 256))) {
            for (uint32_t i = 0; i < n; ++i) {
                ++reads;
                const LaneCapture& r = buf[i];
                if (r.type == LANE_CAP_NOTE_ON) {
                    if (open.count(r.id))
                        ++bad;
                    open[r.id] = 1;
                } else if (r.type == LANE_CAP_SAMPLE) {
                    ++samples;
                    if (!open.count(r.id) || r.lane >= NOTE_LANES && !(r.lane & LANE_KIND_FLAG))
                        ++bad;
                } else if (r.type == LANE_CAP_NOTE_OFF || r.type == LANE_CAP_CANCEL) {
                    if (!open.erase(r.id))
                        ++bad;
                    ++ended;
                }
            }
        }
        if (done)
            break;
    }
    uint32_t cap, dropped;
    laneCaptureInfo(&cap, &dropped);
    // A dropped record may be a NOTE_ON or an end: then the books don't balance; only count when nothing dropped
    if (dropped)
        bad = 0;
    printf("cycles %llu reads %llu samples %llu ended %llu values %llu open %zu dropped %u rt_allocs %llu bad %llu\n",
           (unsigned long long)g_nCycles.load(), (unsigned long long)reads, (unsigned long long)samples,
           (unsigned long long)ended, (unsigned long long)pushed, dropped ? 0 : open.size(), dropped,
           (unsigned long long)g_nRtAllocs.load(), (unsigned long long)bad);
    rt.join();
    ctl.join();
    return (bad || g_nRtAllocs.load() || (!dropped && !open.empty())) ? 1 : 0;
}
