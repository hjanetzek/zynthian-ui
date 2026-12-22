/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Step Sequencer Library
 *
 * Note lanes (clip lanes): per-note automation curves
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

/*  A note event (StepEvent::m_nLanes) refers to a curve set: up to NOTE_LANES lanes of breakpoints,
    positioned in steps from the note's start (or, with a lane's stretch flag, as fractions of the
    note's duration), 16-bit values, a segment shape per breakpoint.

    Sets are immutable once added to the store and shared: copies of an event (copy / paste, undo
    snapshots, pattern copies, a group edit) share one set by its id; an edit adds a new set and
    moves only the edited notes' ids.

    Lifetime (RT safety): the store is a table of atomic pointers indexed by id. The JACK callback
    reads a set through noteLanesGet() between noteLanesEnterRT() / noteLanesExitRT(), which move an
    epoch counter (odd while the callback runs). Unused sets are found by a mark and sweep over
    every event that can refer to one (patterns, their undo snapshots, the paste buffer: the
    caller marks them, see noteLanesCollect()), taken out of the table only when found unused by
    two collections in a row (a grace for ids that live in a Python event_data copy for a while),
    and freed once the callback's epoch moved past the time they were taken out. No allocation,
    free or lock in the callback.
*/

#pragma once
#include <cstdint>
#include <string>
#include <vector>

#define NOTE_LANES 4                    // Lanes per curve set (and per pattern)
#define NOTE_LANE_MAX_POINTS 64         // Breakpoints per lane
#define NOTE_LANES_SLOTS 16384          // Ids in the store (0 = no set)
#define NOTE_LANES_MAX_BYTES (8u << 20) // Memory limit of all sets: adding more is refused

// Segment shapes (from a breakpoint to the next)
#define NOTE_LANE_SHAPE_STEP 0          // Hold the value until the next breakpoint
#define NOTE_LANE_SHAPE_LINEAR 1        // Straight line to the next breakpoint
#define NOTE_LANE_SHAPE_CURVE 2         // Exponential-like, bent by the breakpoint's curve (-127..127 = -1..1)

// Lane flags
#define NOTE_LANE_FLAG_STRETCH 1        // Positions are fractions of the note's duration (0 = start, 1 = end)

#pragma pack(push, 1)
struct NoteLanePoint {
    float pos;          // Steps from the note's start (stretch: fraction of the duration); may run past the note's end
    uint16_t value;     // 0..65535 (unipolar 0..1, or bipolar -1..1 by the pattern's lane definition)
    uint8_t shape;      // NOTE_LANE_SHAPE_* of the segment to the next breakpoint
    int8_t curve;       // Bend of a NOTE_LANE_SHAPE_CURVE segment, -127..127 (as the ZM Envelope's -1..1)
};
#pragma pack(pop)

struct NoteLane {
    uint8_t flags = 0;                  // NOTE_LANE_FLAG_*
    std::vector<NoteLanePoint> points;  // Sorted by position; empty: the lane has no curve (the lane's rest value)
};

/** A curve set: immutable once added to the store */
struct NoteLanes {
    NoteLane lane[NOTE_LANES];

    /** @brief  True if no lane has a breakpoint */
    bool empty() const;

    /** @brief  The lane's value at a position
        @param  nLane Lane index (0..NOTE_LANES-1)
        @param  fSteps Steps since the note's start
        @param  fDuration The note's duration in steps (for stretched lanes)
        @retval float 0..1, or -1 if the lane has no breakpoint
    */
    float value(uint8_t nLane, float fSteps, float fDuration) const;

    /** @brief  Bytes this set takes (for the store's limit) */
    size_t bytes() const;

    bool operator==(const NoteLanes& other) const;
};

// Recording sources of a lane (B5, lanerecord.h): what moves a lane's curve while notes are recorded or played
#define NOTE_LANE_SRC_NONE 0            // Not armed
#define NOTE_LANE_SRC_POLY 1            // Polyphonic key pressure of the note's own key (0xA0)
#define NOTE_LANE_SRC_CHANPRESS 2       // Channel pressure (0xD0); from an MPE device's member channel: its note's
#define NOTE_LANE_SRC_BEND 3            // Pitch bend (0xE0); from an MPE device's member channel: its note's
#define NOTE_LANE_SRC_CC 4              // A controller (cc; chan, zmip: a filter or any); MPE CC74: its note's
#define NOTE_LANE_SRC_VALUE 5           // An external value (slot: the touch slider, an encoder, a ZM source), sampled by the worker
#define NOTE_LANE_SRC_MAX 5

#define NOTE_LANE_ANY_CHAN 0xFF         // LaneSource::chan: any channel
#define NOTE_LANE_ANY_ZMIP 0xFF         // LaneSource::zmip: any input

/** A lane's recording source (POD: the JACK callback reads it under lockSeq) */
struct NoteLaneSource {
    uint8_t type = NOTE_LANE_SRC_NONE;  // NOTE_LANE_SRC_*
    uint8_t cc = 0;                     // NOTE_LANE_SRC_CC: the controller number
    uint8_t chan = NOTE_LANE_ANY_CHAN;  // CC / channel pressure / bend: the channel (0..15) or any
    uint8_t zmip = NOTE_LANE_ANY_ZMIP;  // CC / channel pressure / bend: the input (zmip) or any
    uint8_t slot = 0;                   // NOTE_LANE_SRC_VALUE: the value slot (lanerecord.h LANE_VALUE_*)
    bool operator==(const NoteLaneSource& o) const {
        return type == o.type && cc == o.cc && chan == o.chan && zmip == o.zmip && slot == o.slot;
    }
};

// How an armed lane's channel-wide source reaches the held notes
#define NOTE_LANE_RECORD_NEWEST 0       // The newest held (or sounding) note
#define NOTE_LANE_RECORD_ALL 1          // Every held (or sounding) note

/** A pattern's lane definitions: display metadata (what a lane drives is decided by its consumer) and the lane's
    recording source */
struct NoteLaneDef {
    std::string name;
    bool bipolar = false;   // Values shown as -1..1 instead of 0..1
    uint16_t rest = 0;      // Value of a note without a curve on this lane
    uint8_t range = 0;      // A pitch lane's bend range in semitones (metadata, 0: none)
    NoteLaneSource source;  // What records into this lane (B5)
};

/** @brief  A copy of a set with the positions of its step-based lanes (not stretched) scaled (non-RT)
    @param  set The set
    @param  fScale Factor of the positions
    @retval NoteLanes* The new set (allocated with new, for noteLanesAdd), nullptr if no step-based lane has a
            breakpoint (the set stays as it is)
*/
NoteLanes* noteLanesScaled(const NoteLanes& set, float fScale);

// ---- The store (non-RT unless marked) ----

/** @brief  Add a set to the store (it is owned by the store from now on, also when refused)
    @param  pSet The set, allocated with new
    @retval uint32_t Its id, 0 if refused (empty set, the store full or over its memory limit)
*/
uint32_t noteLanesAdd(NoteLanes* pSet);

/** @brief  The set of an id (RT-safe; in the JACK callback only between noteLanesEnterRT/ExitRT)
    @retval const NoteLanes* The set, nullptr for 0, an unknown or a freed id
*/
const NoteLanes* noteLanesGet(uint32_t id);

/** @brief  True if id is 0 or a set in the store */
bool noteLanesValid(uint32_t id);

/** @brief  Start of the JACK callback (RT-safe) */
void noteLanesEnterRT();

/** @brief  End of the JACK callback (RT-safe) */
void noteLanesExitRT();

/** @brief  Collect the unused sets
    @param  marks One flag per id (NOTE_LANES_SLOTS): true for the ids still referenced
*/
void noteLanesCollect(const std::vector<bool>& marks);

/** @brief  Free the sets taken out of the table whose epoch passed (called by add and collect too) */
void noteLanesReclaim();

/** @brief  Quantity of sets in the store and the bytes they take (tests, diagnostics) */
uint32_t noteLanesCount();
size_t noteLanesBytes();

/** @brief  Quantity of sets taken out of the table but not freed yet (waiting for the epoch) */
uint32_t noteLanesRetired();

/** @brief  True if adding sets should run a collection first (many added since the last one, or
            the store near a limit)
*/
bool noteLanesWantCollect();

// ---- The clip lanes bridge (zynlanes.h): a record per note-on for the modulation renderer (RT, the JACK
//      callback only, between noteLanesEnterRT / ExitRT) ----

/** A note-on's lane data from when it is scheduled (Track::getEvent) to when it is sent (the callback's
    output): the set by id (and its pointer, to see that the id still names it), the pattern's timing and lane
    definitions. The schedule's SEQ_EVENT carries its handle. */
struct NoteLanesStage {
    uint32_t setId = 0;
    const NoteLanes* pSet = nullptr;
    float stepsPerBeat = 4.0f;
    float duration = 1.0f;          // Steps
    uint16_t rest[NOTE_LANES] = {0, 0, 0, 0};
    uint8_t bipolar = 0;            // A bit per lane
    uint32_t tick = 0;              // The note-on's scheduled clock (PPQN_INTERNAL per beat)
    uint32_t id = 0;                // The note's id (noteIdNext, SEQ_EVENT::noteId): its note-on's and note-off's records
};

/* Note ids (zynthian-stuff research/2026-12-22-note-ids-design.md §2.3, zynring.h zynring_id_make): origin << 28 |
   counter, bit 31 0, 0 none; zynseq's origin is ZYNRING_ID_ZYNSEQ (1) */

/** @brief  A new note id (RT: the JACK callback, Track::getEvent): every note-on zynseq plays gets one (a stutter's
            re-triggers and each pass of a loop too), its note-off carries it; unique in the sequencer, whether a
            renderer reads the clip lanes or not
*/
uint32_t noteIdNext();

/** @brief  True while the renderer takes records (the ring has a reader): stage note-ons then */
bool noteLanesBridgeActive();

/** @brief  Stage a note-on's lane data (RT)
    @retval uint32_t Its handle for SEQ_EVENT::lanes, 0 if the stage pool is full
*/
uint32_t noteLanesStage(const NoteLanesStage& stage);

/** @brief  A note-off of a staged note (its id) was sent at a JACK frame: its record (kind ZYNLANES_NOTE_OFF)
            into the ring, if it has a reader and room (RT)
*/
void noteLanesNoteOff(uint32_t id, uint32_t frame, uint8_t channel, uint8_t note);

/** @brief  A note-on with a staged handle was sent at a JACK frame: its record into the ring (if the ring
            has a reader and room), the stage freed (RT)
*/
void noteLanesSent(uint32_t handle, uint32_t frame, uint8_t channel, uint8_t note, uint8_t velocity);

/** @brief  Once per JACK cycle (RT): the ring's watchdog (a reader that stopped releasing records is evicted) */
void noteLanesCycle();

/** @brief  Free stages scheduled before nTick - nAge (their note-on was never sent: the schedule was cleared) */
void noteLanesStageExpire(uint32_t nTick, uint32_t nAge);

/** @brief  The ring (zynlanes.h) */
void* noteLanesRing();

/** @brief  Quantity of stages in use (tests) */
uint32_t noteLanesStaged();

/** @brief  Value of a segment between two breakpoints (shared with the Python editor's drawing)
    @param  a Start breakpoint (its shape and curve apply)
    @param  b End breakpoint
    @param  fPos Position between a.pos and b.pos
    @retval float 0..1
*/
float noteLaneSegment(const NoteLanePoint& a, const NoteLanePoint& b, float fPos);
