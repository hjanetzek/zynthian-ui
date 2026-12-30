/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Step Sequencer Library
 *
 * Lane recording (clip lanes B5): trackers, the capture and value rings (lanerecord.h)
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

#include "lanerecord.h"

#include <atomic>
#include <cstring>

#include "../zynring.h"
#include "pattern.h"

// ---- The rings: static storage, a zynring header and its records ----

static struct {
    zynring hdr;
    LaneCapture rec[LANE_CAPTURE_SIZE];
} s_capture;

static struct {
    zynring hdr;
    LaneValueIn rec[LANE_VALUE_SIZE];
} s_values;

// Initialised before any thread uses them (the library's static initialisation)
static struct RingInit {
    RingInit() {
        zynring_init(&s_capture.hdr, LANE_CAPTURE_SIZE, sizeof(LaneCapture));
        zynring_init(&s_values.hdr, LANE_VALUE_SIZE, sizeof(LaneValueIn));
    }
} s_ringInit;

// The rings' reader cursors (zynring.h v2; one reader each, no watchdog: their producers don't run one)
static int s_nValuesCursor = -1;                 // the callback's (the value ring's reader)
static std::atomic<int> s_nCaptureCursor{-1};    // the worker's (the capture ring's reader)

// ---- Settings (any thread) ----

static std::atomic<bool> s_bOverdub{false};
static std::atomic<int> s_nLearn{-1};
static std::atomic<uint8_t> s_nBendMember{48};
static std::atomic<uint8_t> s_nBendMaster{2};

// ---- The callback's state ----

struct LaneTracker {
    bool active = false;
    bool mpe = false;
    uint8_t zmip = 0;
    uint8_t chan = 0;
    uint8_t note = 0;
    uint8_t vel = 0;
    uint32_t id = 0;
    uint32_t noteId = 0;            // The note's id in the step ring (the router's, zynring_midi::id), 0: none
    bool overlap = false;           // Another note of its key (input, channel) sounded at once: both are kept
    uint32_t start = 0;             // The sequence position of the note-on (clocks)
    uint32_t startFrame = 0;        // The note-on's JACK frame
    uint32_t order = 0;             // Higher: newer
    int32_t last[NOTE_LANES + 4];   // The last value sent per lane (0..3) and kind (4..6), -1: none
    int32_t standIn[NOTE_LANES + 4]; // A start value not sent yet (LANE_START_MS), -1: none
};

static LaneTracker s_trackers[LANE_TRACKERS];
static uint32_t s_nNextId = 1;
static uint32_t s_nOrder = 0;
static std::atomic<uint32_t> s_nHeld{0};

// The MPE channel state per input (bend 14 bit, pressure and timbre 7 bit) and the zone's master channel
#define LANE_ZMIPS 64
struct LaneChanState {
    uint16_t bend = 8192;
    uint8_t press = 0;
    uint8_t timbre = 64;
};
static LaneChanState s_chan[LANE_ZMIPS][16];
static uint8_t s_master[LANE_ZMIPS];   // 0: the lower zone's master channel
static int32_t s_lastValue[NOTE_LANES] = {-1, -1, -1, -1}; // An armed channel-wide source's last value

static inline uint8_t zidx(uint8_t zmip) { return zmip < LANE_ZMIPS - 1 ? zmip : LANE_ZMIPS - 1; }

static inline uint16_t v7to16(uint8_t v) { return uint16_t((uint32_t(v & 0x7F) * 65535 + 63) / 127); }

// 14-bit bend to 16 bit, the centre (8192) at 32768 exactly
static inline uint16_t bendTo16(int32_t v) {
    if (v < 0)
        v = 0;
    if (v > 16383)
        v = 16383;
    if (v <= 8192)
        return uint16_t(v * 4);
    return uint16_t(32768 + ((v - 8192) * 32767 + 4095) / 8191);
}

// ---- Capture writes (only while the worker reads) ----

static inline bool capturing() { return zynring_has_reader(&s_capture.hdr); }

static void capture(const LaneCapture& rec) {
    if (capturing())
        zynring_push(&s_capture.hdr, &rec);
}

static LaneCapture capRecord(uint8_t type, const LaneRecordCtx& ctx) {
    LaneCapture r;
    memset(&r, 0, sizeof(r));
    r.type = type;
    r.pattern = ctx.patternId;
    r.frame = ctx.frame;
    return r;
}

static inline uint32_t patternClocks(const LaneRecordCtx& ctx) {
    // (the part it plays: the loop region; a note held across its end wraps to its start)
    return ctx.pattern ? ctx.pattern->getPlaySteps() * ctx.pattern->getClocksPerStep() : 0;
}

// Steps from a tracker's start to ctx's position (across the loop point)
static float stepsSince(const LaneRecordCtx& ctx, const LaneTracker& t) {
    if (!ctx.pattern)
        return 0.0f;
    int64_t d = int64_t(ctx.pos) - int64_t(t.start);
    if (d < 0)
        d += patternClocks(ctx);
    return float(double(d) / ctx.pattern->getClocksPerStep());
}

static inline int lastIndex(uint8_t lane) { return lane & LANE_KIND_FLAG ? NOTE_LANES + (lane & 3) : lane; }

static void emit(const LaneRecordCtx& ctx, LaneTracker& t, uint8_t lane, uint16_t value, float pos) {
    t.last[lastIndex(lane)] = value;
    LaneCapture r = capRecord(LANE_CAP_SAMPLE, ctx);
    r.id = t.id;
    r.lane = lane;
    r.value = value;
    r.note = t.note;
    r.pos = pos;
    capture(r);
}

// A lane's stand-in start value still pending (LANE_START_MS): sent at the note's start
static void flushStandIn(const LaneRecordCtx& ctx, LaneTracker& t, uint8_t lane) {
    int i = lastIndex(lane);
    if (t.standIn[i] < 0)
        return;
    uint16_t v = uint16_t(t.standIn[i]);
    t.standIn[i] = -1;
    emit(ctx, t, lane, v, 0.0f);
}

static void sample(const LaneRecordCtx& ctx, LaneTracker& t, uint8_t lane, uint16_t value) {
    int i = lastIndex(lane);
    if (t.standIn[i] >= 0) {
        // The first value within LANE_START_MS of the note-on is its start value; later, the stand-in was it
        if (uint32_t(ctx.frame - t.startFrame) <= ctx.startFrames) {
            t.standIn[i] = -1;
            emit(ctx, t, lane, value, 0.0f);
            return;
        }
        flushStandIn(ctx, t, lane);
    }
    if (t.last[i] == int32_t(value))
        return;
    emit(ctx, t, lane, value, stepsSince(ctx, t));
}

// A start value that is only a stand-in (poly pressure's 0, an MPE note's channel pressure): see LANE_START_MS
static void standIn(LaneTracker& t, uint8_t lane, uint16_t value) { t.standIn[lastIndex(lane)] = value; }

// ---- Lane sources ----

static inline const NoteLaneSource& laneSource(const LaneRecordCtx& ctx, uint8_t lane) {
    return ctx.pattern->getLaneDef(lane).source;
}

// The lane an MPE kind goes to: an armed lane of the matching source, else the kind (the worker picks)
static uint8_t kindLane(const LaneRecordCtx& ctx, uint8_t kind) {
    if (ctx.pattern)
        for (uint8_t l = 0; l < NOTE_LANES; ++l) {
            const NoteLaneSource& s = laneSource(ctx, l);
            if ((kind == LANE_KIND_PITCH && s.type == NOTE_LANE_SRC_BEND) ||
                (kind == LANE_KIND_PRESSURE && s.type == NOTE_LANE_SRC_CHANPRESS) ||
                (kind == LANE_KIND_TIMBRE && s.type == NOTE_LANE_SRC_CC && s.cc == 74))
                return l;
        }
    return LANE_KIND_FLAG | kind;
}

static LaneTracker* newest() {
    LaneTracker* best = nullptr;
    for (LaneTracker& t : s_trackers)
        if (t.active && (!best || int32_t(t.order - best->order) > 0))
            best = &t;
    return best;
}

// A channel-wide value of an armed lane: to the held notes (recording) or as an overdub sample
static void laneValue(const LaneRecordCtx& ctx, uint8_t lane, uint16_t value) {
    s_lastValue[lane] = value;
    if (ctx.recording) {
        if (ctx.pattern->getLaneRecordMode() == NOTE_LANE_RECORD_ALL) {
            for (LaneTracker& t : s_trackers)
                if (t.active)
                    sample(ctx, t, lane, value);
        } else if (LaneTracker* t = newest()) {
            sample(ctx, *t, lane, value);
        }
    } else if (ctx.overdub) {
        LaneCapture r = capRecord(LANE_CAP_OVERDUB, ctx);
        r.lane = lane;
        r.value = value;
        r.pos = float(double(ctx.pos) / ctx.pattern->getClocksPerStep());
        capture(r);
    }
}

// A plain (channel-wide) source event: every armed lane it matches
static void plainSource(const LaneRecordCtx& ctx, uint8_t type, uint8_t zmip, uint8_t chan, uint8_t cc, uint16_t value) {
    for (uint8_t l = 0; l < NOTE_LANES; ++l) {
        const NoteLaneSource& s = laneSource(ctx, l);
        if (s.type != type || (type == NOTE_LANE_SRC_CC && s.cc != cc))
            continue;
        if ((s.chan != NOTE_LANE_ANY_CHAN && s.chan != chan) || (s.zmip != NOTE_LANE_ANY_ZMIP && s.zmip != zmip))
            continue;
        laneValue(ctx, l, value);
    }
}

// The pitch of an MPE note: its member channel's bend plus the master channel's, scaled by the ranges
static uint16_t mpePitch(uint8_t zmip, uint8_t chan) {
    uint8_t z = zidx(zmip);
    int32_t member = s_chan[z][chan].bend;
    uint8_t m = s_master[z];
    if (chan == m)
        return bendTo16(member);
    int32_t master = s_chan[z][m].bend - 8192;
    uint8_t rMember = s_nBendMember.load(std::memory_order_relaxed);
    uint8_t rMaster = s_nBendMaster.load(std::memory_order_relaxed);
    if (rMember && master)
        member += master * rMaster / rMember;
    return bendTo16(member);
}

// An MPE kind's value for the trackers of an input (its master channel: all of them) or of one member channel
static void mpeKind(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t chan, bool master, uint8_t kind) {
    if (!ctx.recording)
        return;
    uint8_t lane = kindLane(ctx, kind);
    uint8_t z = zidx(zmip);
    for (LaneTracker& t : s_trackers) {
        if (!t.active || !t.mpe || t.zmip != zmip || (!master && t.chan != chan))
            continue;
        uint16_t v;
        if (kind == LANE_KIND_PITCH)
            v = mpePitch(zmip, t.chan);
        else if (kind == LANE_KIND_PRESSURE)
            v = v7to16(master ? s_chan[z][chan].press : s_chan[z][t.chan].press);
        else
            v = v7to16(master ? s_chan[z][chan].timbre : s_chan[z][t.chan].timbre);
        sample(ctx, t, lane, v);
    }
}

// ---- Trackers ----

static void dropTracker(const LaneRecordCtx& ctx, LaneTracker& t) {
    LaneCapture r = capRecord(LANE_CAP_CANCEL, ctx);
    r.id = t.id;
    r.note = t.note;
    capture(r);
    t.active = false;
    s_nHeld.fetch_sub(1, std::memory_order_relaxed);
}

// The tracker of a note: by its id (the router's, the note-ids design §4.4); else the key's oldest on that input and
// channel among the trackers without an id (an event with an id never ends another note of its key: its note-on
// came before the recording, or had no id)
static LaneTracker* findTracker(uint8_t zmip, uint8_t chan, uint8_t note, uint32_t noteId = 0) {
    if (noteId)
        for (LaneTracker& t : s_trackers)
            if (t.active && t.noteId == noteId)
                return &t;
    LaneTracker* best = nullptr;
    for (LaneTracker& t : s_trackers)
        if (t.active && !t.noteId && t.zmip == zmip && t.chan == chan && t.note == note &&
            (!best || int32_t(t.order - best->order) < 0))
            best = &t;
    return best;
}

// The oldest tracker of a key on that input and channel, with an id or not
static LaneTracker* findKey(uint8_t zmip, uint8_t chan, uint8_t note) {
    LaneTracker* best = nullptr;
    for (LaneTracker& t : s_trackers)
        if (t.active && t.zmip == zmip && t.chan == chan && t.note == note &&
            (!best || int32_t(t.order - best->order) < 0))
            best = &t;
    return best;
}

// Add a tracked note to the pattern at ctx's position (its end), as the old start table did
static bool finishTracker(const LaneRecordCtx& ctx, LaneTracker& t) {
    for (uint8_t i = 0; i < NOTE_LANES + 4; ++i)
        if (t.standIn[i] >= 0)
            flushStandIn(ctx, t, i < NOTE_LANES ? i : uint8_t(LANE_KIND_FLAG | (i - NOTE_LANES)));
    Pattern* p = ctx.pattern;
    uint32_t nClocksPerStep = p->getClocksPerStep();
    uint32_t nStart = t.start / nClocksPerStep;
    float fOffset = double(t.start % nClocksPerStep) / nClocksPerStep;
    float fDuration = double(int64_t(ctx.pos) - int64_t(t.start)) / nClocksPerStep;
    // Constrain duration
    if (fDuration < 0.0)
        fDuration += p->getPlaySteps();
    if (fDuration < 1.0)
        fDuration = 1.0;
    // (two overlapping notes of a key are both kept, also at one step; else a note replaces one of its key there)
    bool bAdded = p->addNote(nStart, t.note, t.vel, fDuration, fOffset, t.overlap);
    LaneCapture r = capRecord(bAdded ? LANE_CAP_NOTE_OFF : LANE_CAP_CANCEL, ctx);
    r.id = t.id;
    r.note = t.note;
    r.zmip = t.zmip;
    r.chan = t.chan;
    r.step = nStart;
    r.pos = fOffset;
    r.duration = fDuration;
    capture(r);
    t.active = false;
    s_nHeld.fetch_sub(1, std::memory_order_relaxed);
    return bAdded;
}

// ---- The callback's entry points ----

void laneRecordBeginCycle(const LaneRecordCtx& ctx) {
    if (s_nValuesCursor < 0)
        s_nValuesCursor = zynring_claim(&s_values.hdr);
    if (!ctx.recording || !ctx.pattern) {
        for (LaneTracker& t : s_trackers)
            if (t.active)
                dropTracker(ctx, t);
    }
    if ((ctx.recording || ctx.overdub) && ctx.pattern) {
        LaneCapture r = capRecord(LANE_CAP_POS, ctx);
        r.pos = float(double(ctx.pos) / ctx.pattern->getClocksPerStep());
        r.step = ctx.pattern->getSteps();
        r.flags = (ctx.recording ? LANE_CAP_FLAG_RECORDING : 0) | (ctx.overdub ? LANE_CAP_FLAG_OVERDUB : 0);
        r.value = ctx.pattern->getLaneRecordMode();
        capture(r);
    }
}

void laneRecordNoteOn(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t flags, uint8_t chan, uint8_t note, uint8_t vel,
                      uint32_t noteId) {
    if (!ctx.recording || !ctx.pattern)
        return;
    // The same key again on that input and channel: with ids two notes (each ends at its own note-off, both are
    // kept); without (MIDI 1 can't tell two apart) the first one ends here
    LaneTracker* old = findKey(zmip, chan, note);
    bool bOverlap = false;
    if (old && !noteId)
        finishTracker(ctx, *old);
    else if (old) {
        bOverlap = true;
        for (LaneTracker& x : s_trackers)
            if (x.active && x.zmip == zmip && x.chan == chan && x.note == note)
                x.overlap = true;
    }
    LaneTracker* t = nullptr;
    for (LaneTracker& x : s_trackers)
        if (!x.active) {
            t = &x;
            break;
        }
    if (!t) {
        // All in use: the oldest is finished (a stuck note-off)
        t = &s_trackers[0];
        for (LaneTracker& x : s_trackers)
            if (int32_t(x.order - t->order) < 0)
                t = &x;
        finishTracker(ctx, *t);
    }
    t->active = true;
    t->mpe = flags & ZYNRING_MIDI_MPE;
    t->zmip = zmip;
    t->chan = chan;
    t->note = note;
    t->vel = vel;
    t->start = ctx.pos;
    t->startFrame = ctx.frame;
    t->order = ++s_nOrder;
    t->noteId = noteId;
    t->overlap = bOverlap;
    t->id = s_nNextId++;
    if (!s_nNextId)
        s_nNextId = 1;
    for (int32_t& v : t->last)
        v = -1;
    for (int32_t& v : t->standIn)
        v = -1;
    s_nHeld.fetch_add(1, std::memory_order_relaxed);

    LaneCapture r = capRecord(LANE_CAP_NOTE_ON, ctx);
    r.id = t->id;
    r.zmip = zmip;
    r.chan = chan;
    r.note = note;
    r.flags = t->mpe ? LANE_CAP_FLAG_MPE : 0;
    r.pos = float(double(ctx.pos) / ctx.pattern->getClocksPerStep());
    capture(r);

    // Initial values: an armed source's value now; an MPE note its channel's state. Poly pressure (0) and MPE
    // pressure are stand-ins until LANE_START_MS (the keyboard's first pressure comes after the note-on); bend and
    // CC 74 an MPE controller sends before the note-on, a channel-wide source's last value is real
    for (uint8_t l = 0; l < NOTE_LANES; ++l) {
        uint8_t type = laneSource(ctx, l).type;
        if (type == NOTE_LANE_SRC_POLY)
            standIn(*t, l, 0);
        else if (type != NOTE_LANE_SRC_NONE && s_lastValue[l] >= 0 && !(t->mpe && kindLane(ctx, LANE_KIND_PITCH) == l)
                 && !(t->mpe && kindLane(ctx, LANE_KIND_PRESSURE) == l) && !(t->mpe && kindLane(ctx, LANE_KIND_TIMBRE) == l))
            sample(ctx, *t, l, uint16_t(s_lastValue[l]));
    }
    if (t->mpe) {
        uint8_t z = zidx(zmip);
        sample(ctx, *t, kindLane(ctx, LANE_KIND_PITCH), mpePitch(zmip, chan));
        standIn(*t, kindLane(ctx, LANE_KIND_PRESSURE), v7to16(s_chan[z][chan].press));
        sample(ctx, *t, kindLane(ctx, LANE_KIND_TIMBRE), v7to16(s_chan[z][chan].timbre));
    }
}

bool laneRecordNoteOff(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t chan, uint8_t note, uint32_t noteId) {
    if (!ctx.recording || !ctx.pattern)
        return false;
    LaneTracker* t = findTracker(zmip, chan, note, noteId);
    if (!t)
        return false;
    return finishTracker(ctx, *t);
}

static void learn(const LaneRecordCtx& ctx, uint8_t type, uint8_t zmip, uint8_t chan, uint8_t cc) {
    int lane = s_nLearn.load(std::memory_order_relaxed);
    if (lane < 0 || lane >= NOTE_LANES || !s_nLearn.compare_exchange_strong(lane, -1))
        return;
    LaneCapture r = capRecord(LANE_CAP_LEARN, ctx);
    r.lane = uint8_t(lane);
    r.flags = type;
    r.zmip = zmip;
    r.chan = chan;
    r.note = cc;
    capture(r);
}

void laneRecordExpression(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t flags, const uint8_t* msg, uint8_t size,
                          uint32_t noteId) {
    if (size < 2)
        return;
    uint8_t cmd = msg[0] & 0xF0;
    uint8_t chan = msg[0] & 0x0F;
    bool mpe = flags & ZYNRING_MIDI_MPE;
    bool master = flags & ZYNRING_MIDI_MASTER;
    uint8_t z = zidx(zmip);
    if (mpe && master)
        s_master[z] = chan;
    switch (cmd) {
        case 0xA0: { // Poly pressure: the key's own note
            if (size < 3 || !ctx.pattern || !ctx.recording)
                break;
            LaneTracker* t = findTracker(zmip, chan, msg[1] & 0x7F, noteId);
            if (!t)
                break;
            for (uint8_t l = 0; l < NOTE_LANES; ++l)
                if (laneSource(ctx, l).type == NOTE_LANE_SRC_POLY)
                    sample(ctx, *t, l, v7to16(msg[2]));
            break;
        }
        case 0xD0: { // Channel pressure
            learn(ctx, NOTE_LANE_SRC_CHANPRESS, zmip, chan, 0);
            if (mpe) {
                s_chan[z][chan].press = msg[1] & 0x7F;
                if (ctx.pattern)
                    mpeKind(ctx, zmip, chan, master, LANE_KIND_PRESSURE);
            } else if (ctx.pattern) {
                plainSource(ctx, NOTE_LANE_SRC_CHANPRESS, zmip, chan, 0, v7to16(msg[1]));
            }
            break;
        }
        case 0xE0: { // Pitch bend
            if (size < 3)
                break;
            learn(ctx, NOTE_LANE_SRC_BEND, zmip, chan, 0);
            uint16_t v14 = (msg[1] & 0x7F) | ((msg[2] & 0x7F) << 7);
            if (mpe) {
                s_chan[z][chan].bend = v14;
                if (ctx.pattern)
                    mpeKind(ctx, zmip, chan, master, LANE_KIND_PITCH);
            } else if (ctx.pattern) {
                plainSource(ctx, NOTE_LANE_SRC_BEND, zmip, chan, 0, bendTo16(v14));
            }
            break;
        }
        case 0xB0: { // Controllers (not the sustain pedal, not channel mode messages)
            if (size < 3)
                break;
            uint8_t cc = msg[1] & 0x7F;
            if (cc == 64 || cc >= 120)
                break;
            learn(ctx, NOTE_LANE_SRC_CC, zmip, chan, cc);
            if (mpe && cc == 74) {
                s_chan[z][chan].timbre = msg[2] & 0x7F;
                if (ctx.pattern)
                    mpeKind(ctx, zmip, chan, master, LANE_KIND_TIMBRE);
            } else if (ctx.pattern) {
                plainSource(ctx, NOTE_LANE_SRC_CC, zmip, chan, cc, v7to16(msg[2]));
            }
            break;
        }
        default:
            break;
    }
}

bool laneRecordNextValue(LaneValueIn* out) {
    if (s_nValuesCursor < 0)
        return false;
    uint32_t r = zynring_read_index(&s_values.hdr, s_nValuesCursor);
    if (r == zynring_written(&s_values.hdr))
        return false;
    *out = *(const LaneValueIn*)zynring_at(&s_values.hdr, r);
    zynring_release(&s_values.hdr, s_nValuesCursor, r + 1);
    return true;
}

void laneRecordValue(const LaneRecordCtx& ctx, uint8_t slot, uint16_t value) {
    if (!ctx.pattern)
        return;
    for (uint8_t l = 0; l < NOTE_LANES; ++l) {
        const NoteLaneSource& s = laneSource(ctx, l);
        if (s.type == NOTE_LANE_SRC_VALUE && s.slot == slot)
            laneValue(ctx, l, value);
    }
}

// ---- Any thread ----

void laneRecordSetOverdub(bool on) { s_bOverdub.store(on); }
bool laneRecordGetOverdub() { return s_bOverdub.load(); }
void laneRecordSetLearn(int lane) { s_nLearn.store(lane >= 0 && lane < NOTE_LANES ? lane : -1); }
int laneRecordGetLearn() { return s_nLearn.load(); }
void laneRecordSetBendRanges(uint8_t member, uint8_t master) {
    s_nBendMember.store(member);
    s_nBendMaster.store(master);
}
uint32_t laneRecordHeld() { return s_nHeld.load(std::memory_order_relaxed); }

// ---- The worker ----

void laneCaptureSetReader(bool on) {
    // On: a cursor live from the current write index (what an earlier reading left is dropped); off: given back
    int c = s_nCaptureCursor.load();
    if (on) {
        if (c < 0)
            s_nCaptureCursor.store(zynring_claim(&s_capture.hdr));
        else
            zynring_rearm(&s_capture.hdr, c);
    } else if (c >= 0) {
        s_nCaptureCursor.store(-1);
        zynring_unclaim(&s_capture.hdr, c);
    }
}

uint32_t laneCaptureRead(LaneCapture* buf, uint32_t max) {
    int c = s_nCaptureCursor.load();
    if (c < 0)
        return 0;
    uint32_t r = zynring_read_index(&s_capture.hdr, c);
    uint32_t w = zynring_written(&s_capture.hdr);
    uint32_t n = 0;
    for (; r != w && n < max; ++r, ++n)
        buf[n] = *(const LaneCapture*)zynring_at(&s_capture.hdr, r);
    zynring_release(&s_capture.hdr, c, r);
    return n;
}

void laneCaptureInfo(uint32_t* pushed, uint32_t* dropped) {
    if (pushed)
        *pushed = __atomic_load_n(&s_capture.hdr.pushed, __ATOMIC_RELAXED);
    if (dropped)
        *dropped = __atomic_load_n(&s_capture.hdr.dropped, __ATOMIC_RELAXED);
}

bool laneValuePush(uint32_t frame, uint8_t slot, uint16_t value) {
    if (!zynring_has_reader(&s_values.hdr))
        return false;
    LaneValueIn v;
    memset(&v, 0, sizeof(v));
    v.frame = frame;
    v.slot = slot;
    v.value = value;
    return zynring_push(&s_values.hdr, &v);
}
