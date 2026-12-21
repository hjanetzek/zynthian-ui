/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Step Sequencer Library
 *
 * Note lanes (clip lanes): per-note automation curves (see notelanes.h)
 *
 * Copyright (C) 2026 Hannes Janetzek
 *
 * ******************************************************************
 *
 * This program is free software; you can redistribute it and/or
 * modify it under the terms of the GNU General Public License as
 * published by the Free Software Foundation; either version 2 of
 * the License, or any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
 * GNU General Public License for more details.
 *
 * For a full copy of the GNU General Public License see the LICENSE.txt file.
 *
 * ******************************************************************
 */

#include "notelanes.h"
#include "../zynlanes.h"

#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstddef>
#include <cstring>
#include <mutex>

#define NOTE_LANE_CURVE_K 6.0f      // As the ZM Envelope's curves (zynmod_zm.c ZM_ENV_K)
#define COLLECT_EVERY 256           // Sets added between collections

// ---- Curve sets ----

bool NoteLanes::empty() const {
    for (const NoteLane& l : lane)
        if (!l.points.empty())
            return false;
    return true;
}

float noteLaneSegment(const NoteLanePoint& a, const NoteLanePoint& b, float fPos) {
    float va = a.value / 65535.0f;
    float vb = b.value / 65535.0f;
    float span = b.pos - a.pos;
    if (a.shape == NOTE_LANE_SHAPE_STEP || span <= 0.0f)
        return fPos >= b.pos ? vb : va;
    float x = (fPos - a.pos) / span;
    x = x < 0.0f ? 0.0f : (x > 1.0f ? 1.0f : x);
    if (a.shape == NOTE_LANE_SHAPE_CURVE && a.curve != 0) {
        float c = a.curve / 127.0f;
        float k = NOTE_LANE_CURVE_K * std::fabs(c);
        float den = 1.0f - std::exp(-k);
        if (c > 0.0f)
            x = (1.0f - std::exp(-k * x)) / den;
        else
            x = 1.0f - (1.0f - std::exp(-k * (1.0f - x))) / den;
    }
    return va + (vb - va) * x;
}

float NoteLanes::value(uint8_t nLane, float fSteps, float fDuration) const {
    if (nLane >= NOTE_LANES)
        return -1.0f;
    const NoteLane& l = lane[nLane];
    size_t n = l.points.size();
    if (n == 0)
        return -1.0f;
    float pos = fSteps;
    if (l.flags & NOTE_LANE_FLAG_STRETCH)
        pos = fDuration > 0.0f ? fSteps / fDuration : 0.0f;
    const NoteLanePoint* p = l.points.data();
    if (pos <= p[0].pos)
        return p[0].value / 65535.0f;
    if (pos >= p[n - 1].pos)
        return p[n - 1].value / 65535.0f;
    // Few breakpoints (<= 64): a linear search is as fast as a binary one here
    size_t i = 1;
    while (i < n && p[i].pos <= pos)
        ++i;
    return noteLaneSegment(p[i - 1], p[i], pos);
}

size_t NoteLanes::bytes() const {
    size_t n = sizeof(NoteLanes);
    for (const NoteLane& l : lane)
        n += l.points.capacity() * sizeof(NoteLanePoint);
    return n;
}

bool NoteLanes::operator==(const NoteLanes& other) const {
    for (int i = 0; i < NOTE_LANES; ++i) {
        const NoteLane& a = lane[i];
        const NoteLane& b = other.lane[i];
        if (a.flags != b.flags || a.points.size() != b.points.size())
            return false;
        for (size_t j = 0; j < a.points.size(); ++j) {
            const NoteLanePoint& pa = a.points[j];
            const NoteLanePoint& pb = b.points[j];
            if (pa.pos != pb.pos || pa.value != pb.value || pa.shape != pb.shape || pa.curve != pb.curve)
                return false;
        }
    }
    return true;
}

NoteLanes* noteLanesScaled(const NoteLanes& set, float fScale) {
    bool bSteps = false;
    for (const NoteLane& l : set.lane)
        if (!(l.flags & NOTE_LANE_FLAG_STRETCH) && !l.points.empty())
            bSteps = true;
    if (!bSteps)
        return nullptr;
    NoteLanes* pSet = new NoteLanes(set);
    for (NoteLane& l : pSet->lane)
        if (!(l.flags & NOTE_LANE_FLAG_STRETCH))
            for (NoteLanePoint& p : l.points)
                p.pos *= fScale;
    return pSet;
}

// ---- The store ----

namespace {

struct Retired {
    NoteLanes* set;
    uint32_t id;
    uint32_t epoch;     // The RT epoch when it was taken out of the table
};

std::atomic<NoteLanes*> s_slots[NOTE_LANES_SLOTS];  // The table (RT reads), slot 0 unused
std::atomic<uint32_t> s_epoch{0};                   // Odd while the JACK callback runs

// Non-RT state, under s_mutex
std::mutex s_mutex;
uint32_t s_nextId = 1;                  // Ids never used yet start here
std::vector<uint32_t> s_freeIds;        // Ids freed (their sets reclaimed), for reuse
std::vector<bool> s_candidate(NOTE_LANES_SLOTS, false);   // Found unused by the last collection
std::vector<Retired> s_retired;         // Out of the table, waiting for the RT epoch
uint32_t s_count = 0;                   // Sets in the table
size_t s_bytes = 0;                     // Bytes of the sets in the table and the retired ones
uint32_t s_addedSinceCollect = 0;

// True if the JACK callback can't still be reading a set taken out at epoch e
bool epochPassed(uint32_t e) {
    uint32_t now = s_epoch.load(std::memory_order_seq_cst);
    return (e & 1) == 0 || now != e;
}

void reclaimLocked() {
    for (auto it = s_retired.begin(); it != s_retired.end();) {
        if (epochPassed(it->epoch)) {
            s_bytes -= it->set->bytes();
            delete it->set;
            s_freeIds.push_back(it->id);
            it = s_retired.erase(it);
        } else {
            ++it;
        }
    }
}

} // namespace

uint32_t noteLanesAdd(NoteLanes* pSet) {
    if (!pSet)
        return 0;
    if (pSet->empty()) {
        delete pSet;
        return 0;
    }
    std::lock_guard<std::mutex> lock(s_mutex);
    reclaimLocked();
    size_t nBytes = pSet->bytes();
    uint32_t id = 0;
    if (s_bytes + nBytes <= NOTE_LANES_MAX_BYTES) {
        if (!s_freeIds.empty()) {
            id = s_freeIds.back();
            s_freeIds.pop_back();
        } else if (s_nextId < NOTE_LANES_SLOTS) {
            id = s_nextId++;
        }
    }
    if (!id) {
        fprintf(stderr, "zynseq: note lanes store full (%u sets, %zu bytes): set refused\n", s_count, s_bytes);
        delete pSet;
        return 0;
    }
    s_candidate[id] = false;
    s_bytes += nBytes;
    ++s_count;
    ++s_addedSinceCollect;
    s_slots[id].store(pSet, std::memory_order_release);
    return id;
}

const NoteLanes* noteLanesGet(uint32_t id) {
    if (id == 0 || id >= NOTE_LANES_SLOTS)
        return nullptr;
    // seq_cst: ordered after noteLanesEnterRT() against noteLanesCollect()'s store of nullptr
    return s_slots[id].load(std::memory_order_seq_cst);
}

bool noteLanesValid(uint32_t id) { return id == 0 || noteLanesGet(id) != nullptr; }

void noteLanesEnterRT() { s_epoch.fetch_add(1, std::memory_order_seq_cst); }

void noteLanesExitRT() { s_epoch.fetch_add(1, std::memory_order_seq_cst); }

void noteLanesCollect(const std::vector<bool>& marks) {
    std::lock_guard<std::mutex> lock(s_mutex);
    s_addedSinceCollect = 0;
    for (uint32_t id = 1; id < s_nextId; ++id) {
        NoteLanes* pSet = s_slots[id].load(std::memory_order_relaxed);
        if (!pSet)
            continue;
        bool used = id < marks.size() && marks[id];
        if (used) {
            s_candidate[id] = false;
        } else if (!s_candidate[id]) {
            s_candidate[id] = true;     // First time unused: one more collection of grace
        } else {
            s_candidate[id] = false;
            s_slots[id].store(nullptr, std::memory_order_seq_cst);
            // Read after the store (both seq_cst): a callback that starts later sees nullptr
            s_retired.push_back(Retired{pSet, id, s_epoch.load(std::memory_order_seq_cst)});
            --s_count;
        }
    }
    reclaimLocked();
}

void noteLanesReclaim() {
    std::lock_guard<std::mutex> lock(s_mutex);
    reclaimLocked();
}

uint32_t noteLanesCount() {
    std::lock_guard<std::mutex> lock(s_mutex);
    return s_count;
}

size_t noteLanesBytes() {
    std::lock_guard<std::mutex> lock(s_mutex);
    return s_bytes;
}

uint32_t noteLanesRetired() {
    std::lock_guard<std::mutex> lock(s_mutex);
    return s_retired.size();
}

bool noteLanesWantCollect() {
    std::lock_guard<std::mutex> lock(s_mutex);
    return s_addedSinceCollect >= COLLECT_EVERY || (s_nextId + 64 >= NOTE_LANES_SLOTS && s_freeIds.size() < 64) ||
           s_bytes > NOTE_LANES_MAX_BYTES - NOTE_LANES_MAX_BYTES / 8;
}

// ---- The clip lanes bridge (zynlanes.h) ----

static_assert(sizeof(NoteLanePoint) == sizeof(zynlanes_point), "NoteLanePoint and zynlanes_point differ");
static_assert(NOTE_LANES == ZYNLANES_LANES && NOTE_LANE_MAX_POINTS == ZYNLANES_MAX_POINTS, "zynlanes limits");

namespace {

#define STAGE_POOL 256      // Note-ons scheduled but not sent yet, with lane data

zynlanes_ring s_ring;        // (static: zero, no reader)
struct RingInit {
    RingInit() { zynlanes_init(&s_ring); }
} s_ringInit;
NoteLanesStage s_stage[STAGE_POOL];
bool s_stageUsed[STAGE_POOL];
uint32_t s_stageNext = 0;   // Where the search for a free stage starts
uint32_t s_stageCount = 0;
uint32_t s_noteIds = 0;     // The notes' ids (records of their note-on and note-off)

} // namespace

bool noteLanesBridgeActive() { return zynlanes_has_reader(&s_ring); }

uint32_t noteLanesStage(const NoteLanesStage& stage) {
    for (uint32_t k = 0; k < STAGE_POOL; ++k) {
        uint32_t i = (s_stageNext + k) % STAGE_POOL;
        if (!s_stageUsed[i]) {
            s_stage[i] = stage;
            s_stage[i].id = ++s_noteIds ? s_noteIds : ++s_noteIds;    // (never 0)
            s_stageUsed[i] = true;
            s_stageNext = (i + 1) % STAGE_POOL;
            ++s_stageCount;
            return i + 1;
        }
    }
    return 0;
}

void noteLanesSent(uint32_t handle, uint32_t frame, uint8_t channel, uint8_t note, uint8_t velocity) {
    if (handle == 0 || handle > STAGE_POOL || !s_stageUsed[handle - 1])
        return;
    const NoteLanesStage& st = s_stage[handle - 1];
    s_stageUsed[handle - 1] = false;
    --s_stageCount;
    if (!zynlanes_has_reader(&s_ring))
        return;
    zynlanes_record* rec = zynlanes_reserve(&s_ring);
    if (!rec)
        return;
    rec->start_beat = double(st.tick) / 1920.0; // PPQN_INTERNAL
    rec->frame = frame;
    rec->id = st.id;
    rec->kind = ZYNLANES_NOTE_ON;
    rec->steps_per_beat = st.stepsPerBeat;
    rec->duration = st.duration;
    for (int i = 0; i < NOTE_LANES; ++i)
        rec->rest[i] = st.rest[i];
    rec->channel = channel;
    rec->note = note;
    rec->velocity = velocity;
    rec->bipolar = st.bipolar;
    rec->stretch = 0;
    // The set by its id (still the one staged: an edit since may have replaced it; the store frees a set only
    // after the callback's epoch, so it is alive here if the table still has it)
    const NoteLanes* pSet = st.setId ? noteLanesGet(st.setId) : nullptr;
    if (pSet != st.pSet)
        pSet = nullptr;
    for (int i = 0; i < NOTE_LANES; ++i) {
        size_t n = pSet ? pSet->lane[i].points.size() : 0;
        if (n > NOTE_LANE_MAX_POINTS)
            n = NOTE_LANE_MAX_POINTS;
        rec->n_points[i] = uint8_t(n);
        if (n) {
            memcpy(rec->points[i], pSet->lane[i].points.data(), n * sizeof(NoteLanePoint));
            if (pSet->lane[i].flags & NOTE_LANE_FLAG_STRETCH)
                rec->stretch |= uint8_t(1u << i);
        }
    }
    zynlanes_commit(&s_ring);
}

uint32_t noteLanesStageId(uint32_t handle) {
    if (handle == 0 || handle > STAGE_POOL || !s_stageUsed[handle - 1])
        return 0;
    return s_stage[handle - 1].id;
}

void noteLanesNoteOff(uint32_t id, uint32_t frame, uint8_t channel, uint8_t note) {
    if (!id || !zynlanes_has_reader(&s_ring))
        return;
    zynlanes_record* rec = zynlanes_reserve(&s_ring);
    if (!rec)
        return;
    memset(rec, 0, offsetof(zynlanes_record, points));     // (no curves: the points stay as they were)
    rec->kind = ZYNLANES_NOTE_OFF;
    rec->frame = frame;
    rec->id = id;
    rec->channel = channel;
    rec->note = note;
    zynlanes_commit(&s_ring);
}

void noteLanesStageExpire(uint32_t nTick, uint32_t nAge) {
    if (!s_stageCount)
        return;
    for (uint32_t i = 0; i < STAGE_POOL; ++i)
        if (s_stageUsed[i] && int32_t(nTick - s_stage[i].tick) > int32_t(nAge)) {
            s_stageUsed[i] = false;
            --s_stageCount;
        }
}

void* noteLanesRing() { return &s_ring; }

uint32_t noteLanesStaged() { return s_stageCount; }
