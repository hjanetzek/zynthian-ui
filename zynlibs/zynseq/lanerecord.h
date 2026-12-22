/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Step Sequencer Library
 *
 * Lane recording (clip lanes B5): per-note curves recorded from MIDI input and external values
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

/*  Lane recording (design: zynthian-stuff research/2026-12-20-per-note-modulation-and-clip-lanes-design.md §3.2,
    research/2026-12-21-zynseq-router-ring-plan.md "MPE recording").

    zynseq's process callback reads the router's step ring (zynring.h) and, while it records a pattern, keeps a
    tracker per held note, keyed by the note's id (the router's, zynring_midi::id: the note-ids design §4.4), else
    by (source zmip, channel, note): an MPE device's member channel stays its note's, two MPE devices on the same
    member channels never mix, two overlapping notes of a pitch on two member channels are two notes, and so are
    two overlapping notes of one key on one channel (a plain keyboard too): each ends at its own note-off, and both
    are kept in the pattern (also when they start on one step). The trackers replace the old "each pitch once"
    start table.

    The callback doesn't build curves (that allocates): it writes samples into the CAPTURE RING (a zynring of
    LaneCapture records, producer: the callback, consumer: the Python worker, zynlibs/zynseq/lanerecord.py), which
    thins them into breakpoints at each note's end and gives the note its curve set (one undo step per pass).

    What records into a lane:
    - the lane's armed source (NoteLaneDef::source, saved with the pattern): poly pressure of the note's own key;
      channel pressure, pitch bend or a CC (a filter on channel and input, or any) to the newest held note or every
      held one (the pattern's record mode); an external value (the touch slider, an encoder, a ZM source), sampled
      by the worker at 100 Hz into the VALUE RING (producer: the worker, consumer: the callback) with JACK frames;
    - an MPE device (ZYNRING_MIDI_MPE) without an armed lane: its member channel's bend, pressure and CC74 go to
      the note on that channel as the kinds pitch, pressure, timbre (the worker picks or creates their lanes);
      its master channel's (ZYNRING_MIDI_MASTER) to every sounding note of the device.
    - Overdub (lane punch on, the pattern plays, no note recording): an armed channel-wide source's movement is
      written with the sequence position (LANE_CAP_OVERDUB); the worker replaces the lane of the sounding note
      (newest or all) from the first movement on.

    RT safety: static storage only (trackers, channel state, both rings), no lock, wait or allocation is added to
    the callback (the note itself is still added by Pattern::addNote at the note-off, as before: pre-existing).
*/

#pragma once
#include <cstdint>

#include "notelanes.h"

class Pattern;

// Capture record types (LaneCapture::type)
#define LANE_CAP_NOTE_ON 1      // A tracked note started: id, zmip, chan, note, flags (LANE_CAP_FLAG_MPE), pos = its start in steps
#define LANE_CAP_SAMPLE 2       // id, lane (0..3, or LANE_KIND_FLAG | kind), value 0..65535, pos = steps from the note's start
#define LANE_CAP_NOTE_OFF 3     // The note was added to the pattern: id, pattern, step, note, duration (steps), pos = its offset
#define LANE_CAP_CANCEL 4       // The note wasn't recorded (recording stopped, out of the pattern): drop its samples
#define LANE_CAP_OVERDUB 5      // Overdub: pattern, lane, value, pos = the sequence position in steps
#define LANE_CAP_POS 6          // Once per cycle while recording or punching: pattern, pos = the position in steps, step = the
                                // pattern's steps, flags LANE_CAP_FLAG_RECORDING / LANE_CAP_FLAG_OVERDUB
#define LANE_CAP_LEARN 7        // A source learned for lane: zmip, chan, note = the CC number, flags = NOTE_LANE_SRC_*

#define LANE_CAP_FLAG_MPE 0x01
#define LANE_CAP_FLAG_RECORDING 0x02
#define LANE_CAP_FLAG_OVERDUB 0x04

// The MPE kinds (a sample's lane LANE_KIND_FLAG | kind: the worker picks the lane)
#define LANE_KIND_FLAG 0x80
#define LANE_KIND_PITCH 1
#define LANE_KIND_PRESSURE 2
#define LANE_KIND_TIMBRE 3

// External value slots (NoteLaneSource::slot of NOTE_LANE_SRC_VALUE)
#define LANE_VALUE_TOUCH 0      // The pattern editor's lane slider
#define LANE_VALUE_ENCODER 1    // 1..4: the encoders 0..3 (V5 knobs)
#define LANE_VALUE_ZM 8         // 8..: a ZM source (later)
#define LANE_VALUE_SLOTS 16

#define LANE_CAPTURE_SIZE 4096  // Capture records (32 bytes each)
#define LANE_VALUE_SIZE 256     // Value records (16 bytes each)
#define LANE_TRACKERS 64        // Held notes tracked at once
// A note's start value of poly pressure (0) or MPE pressure (its member channel's last value) is only a stand-in:
// a keyboard sends the first pressure some ms after the note-on. A first value within this time replaces it at the
// note's start (no step from the stand-in at the start); none within it, the stand-in stays at the start
#define LANE_START_MS 20

#pragma pack(push, 1)
struct LaneCapture {
    uint8_t type;       // LANE_CAP_*
    uint8_t lane;       // 0..3, LANE_KIND_FLAG | kind
    uint8_t note;
    uint8_t flags;      // LANE_CAP_FLAG_* (LEARN: NOTE_LANE_SRC_*)
    uint8_t zmip;
    uint8_t chan;
    uint16_t value;     // 0..65535
    uint32_t id;        // The tracked note's id (never 0)
    uint32_t pattern;   // The pattern's index
    uint32_t step;
    float pos;
    float duration;
    uint32_t frame;     // The JACK frame of the event (diagnostics)
};

struct LaneValueIn {
    uint32_t frame;     // JACK frame time when the worker sampled it
    uint8_t slot;       // LANE_VALUE_*
    uint8_t reserved;
    uint16_t value;     // 0..65535
    uint32_t pad[2];
};
#pragma pack(pop)

static_assert(sizeof(LaneCapture) == 32, "LaneCapture layout");
static_assert(sizeof(LaneValueIn) == 16, "LaneValueIn layout");

/** What the callback knows about the recording at an event */
struct LaneRecordCtx {
    Pattern* pattern = nullptr;     // The selected pattern (recording target)
    uint32_t patternId = 0;
    bool recording = false;         // Pattern recording, the sequence plays (real-time capture)
    bool overdub = false;           // Lane punch, the sequence plays, no note recording
    uint32_t pos = 0;               // The sequence position (clocks) of the event
    uint32_t frame = 0;             // Its JACK frame
    uint32_t startFrames = 0;       // LANE_START_MS in frames (the sample rate's)
};

// ---- The process callback (RT) ----

/** Start of the ring loop: attach the value ring (once), drop the trackers if not recording, a POS record */
void laneRecordBeginCycle(const LaneRecordCtx& ctx);

/** A note-on while recording: starts its tracker. noteId: the record's note id (0: none). An earlier one of the
    same key on that input and channel: with an id both sound (two notes), without it is finished first */
void laneRecordNoteOn(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t flags, uint8_t chan, uint8_t note, uint8_t vel,
                      uint32_t noteId = 0);

/** A note-off while recording: its tracked note (by noteId, else the key's oldest) is added to the pattern
    (Pattern::addNote; one that overlapped another of its key keeps both).
    @retval bool True if a note was added (the pattern changed) */
bool laneRecordNoteOff(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t chan, uint8_t note, uint32_t noteId = 0);

/** Any other channel message (poly / channel pressure, bend, CC) from the step ring; noteId: poly pressure's note */
void laneRecordExpression(const LaneRecordCtx& ctx, uint8_t zmip, uint8_t flags, const uint8_t* msg, uint8_t size,
                          uint32_t noteId = 0);

/** The next value the worker sampled (the value ring), false when none is left */
bool laneRecordNextValue(LaneValueIn* out);

/** An external value at ctx's position */
void laneRecordValue(const LaneRecordCtx& ctx, uint8_t slot, uint16_t value);

// ---- Any thread ----

void laneRecordSetOverdub(bool on);
bool laneRecordGetOverdub();
/** Learn the next CC / channel pressure / bend from any input for a lane (-1: stop learning) */
void laneRecordSetLearn(int lane);
int laneRecordGetLearn();
/** MPE bend ranges in semitones (member channels, master channel): a master bend adds to the notes' pitch */
void laneRecordSetBendRanges(uint8_t member, uint8_t master);
/** Trackers in use (tests) */
uint32_t laneRecordHeld();

// ---- The worker (one thread) ----

/** The worker takes capture records (on: drops what is left, then the callback writes) */
void laneCaptureSetReader(bool on);
/** Copy up to max capture records into buf, release them. Returns how many */
uint32_t laneCaptureRead(LaneCapture* buf, uint32_t max);
/** Capture records written and dropped (the ring was full) */
void laneCaptureInfo(uint32_t* pushed, uint32_t* dropped);
/** A sampled external value with its JACK frame into the value ring: false if full */
bool laneValuePush(uint32_t frame, uint8_t slot, uint16_t value);
