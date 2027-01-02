
/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Zynseq Library
 *
 * Library providing step sequencer as a Jack connected device
 *
 * Copyright (C) 2020-2026 Brian Walton <riban@zynthian.org>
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

#include <cinttypes>
#include <cstring> // provides strcmp
#include <set>
#include <string>
#include <vector>
#include <map>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdint>

#include <jack/jack.h>      // provides JACK interface
#include <jack/midiport.h>  // provides JACK MIDI interface
#include <stdio.h>          // provides printf
#include <stdlib.h>         // provides exit
#include <thread>           // provides thread for timer
#include <cmath>            // provides sqrt
#include <nlohmann/json.hpp>// provides json

#include "metronome.h"       // metronome wav data
#include "notelanes.h"       // per-note curve sets (clip lanes)
#include "lanerecord.h"      // recording per-note curves (clip lanes B5): trackers per held note, capture ring
#include "pattern.h"         // provides pattern objects
#include "sequencemanager.h" // provides management of sequences, patterns, events, etc
#include "timebase.h"        // provides timebase event map
#include "zynseq.h"          // exposes library methods as c functions
#include "../zynring.h"      // the router's step ring (recording, step entry, song select)

#define FILE_VERSION 11

#define DPRINTF(fmt, args...)                                                                                                                                  \
    if (g_bDebug)                                                                                                                                              \
    fprintf(stderr, fmt, ##args)

// The router's step ring (zyncoder zmop_get_step_ring(), zynring.h): what ZynMidiRouter sends to step_out, with
// JACK frame stamps. It replaces the JACK input port: zynseq -> router is the only JACK edge between the two, so
// the router runs after zynseq in every cycle (no feedback edge, no period of playback latency)
static std::atomic<zynring*> g_pRecordRingReq{nullptr}; // the ring setRecordRing() asked for (any thread)
static zynring* g_pRecordRing = nullptr;    // the ring the process callback reads (that thread only)
static int g_nRecordCursor = -1;            // its cursor there (zynring.h v2: a reader cursor of its own)
static std::atomic<bool> g_bRecordCursorLive{false}; // the callback holds a live cursor (getRecordRingInfo)
static std::atomic<uint32_t> g_nRecordRingRead{0};  // records taken from the ring (diagnostics, tests)
static std::atomic<uint32_t> g_nRecordRingStale{0}; // records older than the router's last cycle (clamped to its start)
// The recording offset per input (zmip, zynring_midi::zmip), in frames: how much earlier than the router stamped
// them that input's events were played (a device's latency, a loop through zynthian: setRecordOffset). The process
// callback subtracts it from a record's frame before it maps it to the sequence position. Relaxed atomics: no lock
static std::atomic<uint32_t> g_anRecordOffset[RECORD_OFFSET_ZMIPS];
// The seq ring (getSeqRing): what zynseq sends to its output port, with frames and note ids, for the router
// (zmip_set_step_ring). Static: it outlives every reader; written only by the process callback
static struct {
    zynring hdr;
    zynring_midi ev[SEQ_RING_SIZE];
} g_seqRing;
static jack_nframes_t g_nSeqRingStallFrames = 0; // the period the ring's watchdog limit was set for
jack_port_t* g_pClockInputPort;       // Pointer to the JACK MIDI clock input port
jack_port_t* g_pOutputPort;           // Pointer to the JACK MIDI output port
jack_port_t* g_pClockOutputPort;      // Pointer to the JACK MIDI clock output port
jack_port_t* g_pClippyOutputPort;     // Pointer to the JACK MIDI output port feeding clippy
jack_port_t* g_pMetronomePort;        // Pointer to the JACK metronome audio output port
jack_client_t* g_pJackClient = NULL;  // Pointer to the JACK client
volatile bool g_bJackShutdown = false; // True if jack server has shut down (client must not be used)
jack_nframes_t g_nSampleRate = 48000; // Quantity of samples per second
uint32_t g_nXruns = 0;

std::vector<jack_nframes_t> g_vTicks;               // Vector of internal tick offsets within this jack period => I should be reserved to avoid malloc inside RT thread
EvSchedule g_mSchedule;                             // Schedule of sequence events (queue for sending), indexed by scheduled play time (ticks since tick epoch)
SequenceManager g_seqMan;                           // Instance of sequence manager

uint8_t g_anHeldNotes[16][128];                     // How many notes of each key sound on the output port, per MIDI channel (process callback)
// Their note ids (SEQ_EVENT::noteId), oldest first, for the first HELD_NOTE_IDS of a key: the note-offs
// releaseHeldNotesLocked() queues carry them (more overlapping notes of one key than that: without an id)
static constexpr uint8_t HELD_NOTE_IDS = 8;
static uint32_t g_anHeldNoteIds[16][128][HELD_NOTE_IDS];
uint8_t g_nScene                    = 0;            // Index of currently selected scene
Pattern* g_pPattern                 = NULL;         // Pointer to currently edited pattern
uint32_t g_nPatternId               = 0;            // Index of the currently edited pattern (selectPattern)
uint16_t g_nPhrase                  = 0;            // Index of currently edited phrase
uint16_t g_nSequence                = 0;            // Index of currently edited sequence
std::atomic<bool> g_bMutex{false};                // Lock for access to g_mSchedule and the playing sequences (lockSeq)
bool g_bDebug                       = false;        // True to output debug info
bool g_bPatternModified             = false;        // True if pattern has changed since last check
bool g_bDirty                       = false;        // True if anything has been modified
std::atomic<uint32_t> g_nTransportClients{0};      // Bitwise flags indicating which clients have requested local transport
std::atomic<uint8_t> g_nTransportState{STOPPED};   // State of local (non-jack) transport
std::atomic<bool> g_bTransportRolling{false};      // True if (arranger) transport rolling forward bars
bool g_bMidiRecord                  = false;        // True to add events to current pattern from MIDI input
uint8_t g_nSustainValue             = 0;            // Last sustain pedal value during note input (recording)
uint32_t g_nSustainStart            = 0;            // Step when sustain pedal was last pressed
uint32_t g_nLastStepCC              = 0;            // Step when last => WARNING!! Doesn't work if capturing several CC at once!
uint8_t g_nPlayingSequences         = 0;            // Bitwise flga of playing/starting sequences
std::map<uint16_t, std::set<uint8_t>> g_amCCmap;    // Map of lists of automation CCs, indexed by learned CC 16-bit packed key [chan,cc]

static thread_local bool t_bSeqLocked = false;    // This thread holds lockSeq (PatternLock: taken already)

// Take the lock shared by the JACK process callback (which holds it while it clocks the sequences) and the API
// calls that change the schedule or the list of playing sequences; wait: sleep between tries

static void lockSeq(std::chrono::microseconds wait) {
    while (g_bMutex.exchange(true, std::memory_order_acquire))
        std::this_thread::sleep_for(wait);
    t_bSeqLocked = true;
}

// lockSeq() without waiting: false if another thread holds it
static bool tryLockSeq() {
    if (g_bMutex.exchange(true, std::memory_order_acquire))
        return false;
    t_bSeqLocked = true;
    return true;
}

static void unlockSeq() {
    t_bSeqLocked = false;
    g_bMutex.store(false, std::memory_order_release);
}

// lockSeq() for a scope, for the API calls that read or change the events of a pattern: the process thread walks
// them when it plays the pattern and adds or removes them when MIDI recording is on (both under lockSeq). Taken
// already by this thread (e.g. setPattern() -> patternFromJson() -> collectLanes()): nothing to do
class PatternLock {
  public:
    PatternLock() : m_bTaken(!t_bSeqLocked) {
        if (m_bTaken)
            lockSeq(std::chrono::microseconds(10));
    }
    ~PatternLock() {
        if (m_bTaken)
            unlockSeq();
    }
    PatternLock(const PatternLock&) = delete;
    PatternLock& operator=(const PatternLock&) = delete;

  private:
    bool m_bTaken;
};

char g_sName[256];                                  // Buffer to hold sequence name so that it can be sent back for Python to parse
uint8_t g_nInputRest                = 0xFF;         // MIDI note number that creates rest in pattern

// Patter copy/paste buffer
Pattern* g_pPatternBuffer           = NULL;         // Pointer to pattern copy/paste buffer

// Transport variables apply to next period. Atomic (as the transport state above): the API sets them from its
// threads, without lockSeq, while the JACK process and timebase callbacks read and update them
std::atomic<uint32_t> g_nDefaultBpb{DEFAULT_BPB}; // Default quantity of beats (quater notes) in each bar
std::atomic<uint32_t> g_nBeatsPerBar{DEFAULT_BPB}; // Current quantity of beats (quater notes) in each bar (sync point division)
uint32_t g_nBeatType                  = 4;           // Time signature denominator (not used)
std::atomic<double> g_dTempo{120.0};
std::atomic<double> g_dFramesPerTick{0.0};         // Quantity of frames in each sequence clock cycle (tick)
bool g_bTimebaseChanged               = false;     // True to trigger recalculation of timebase parameters
Timebase* g_pTimebase                 = NULL;      // Pointer to the timebase object for selected song
std::atomic<uint32_t> g_nBar{1};                   // Current bar
std::atomic<uint32_t> g_nBeat{1};                  // Current beat within bar
std::atomic<uint32_t> g_nTick{0};                  // Current tick within bar
std::atomic<uint32_t> g_nBeatTick{0};              // Ticks since the current beat began (the JACK position's tick)
std::atomic<uint32_t> g_nBarStartTick{0};          // Quantity of ticks from start of song to start of current bar
uint32_t g_nExtClockPPQN              = PPQN_MIDI; // Quantity of PPQN of the external clock

// External clock synchronisation (2nd order DLL/PLL)
#define EXT_CLK_IDLE 0              // No external clock
#define EXT_CLK_FIRST 1             // First external clock pulse received
#define EXT_CLK_LOCKED 2            // Locked to external clock
#define EXT_CLK_BW_ACQUIRE 2.0      // Loop bandwidth (Hz) during acquisition
#define EXT_CLK_BW_LOCKED 0.5       // Loop bandwidth (Hz) when locked (lower = more jitter rejection, slower tempo tracking)
#define EXT_CLK_ACQUIRE_BEATS 2     // Quantity of beats to use acquisition bandwidth
#define EXT_CLK_TIMEOUT_PULSES 8    // Quantity of missing pulses to drop lock
#define EXT_CLK_RESYNC_PULSES 3     // Quantity of consecutive large phase errors (same sign) to resync period, e.g. tempo jump
#define EXT_CLK_GAP_TOLERANCE 0.25  // Max distance (in periods) of a pulse interval from a whole number of periods to detect lost pulses
#define EXT_CLK_BURST 0.25          // Pulse intervals shorter than this (in periods) are pulses delivered late, e.g. after xrun
struct EXT_CLK_PLL {
    uint8_t state = EXT_CLK_IDLE;
    uint32_t count = 0;             // Quantity of pulses since (re)acquisition
    double lastFrame = 0.0;         // Frame (since jack epoch) of last received pulse
    double nextFrame = 0.0;         // Predicted frame of next pulse (filtered)
    double period = 0.0;            // Filtered pulse period in frames
    double targetTick = 0.0;        // Internal tick position expected at next pulse
    uint32_t errCount = 0;          // Quantity of consecutive pulses with large phase error of same sign
    double errStartFrame = 0.0;     // Frame of last good pulse before large phase errors
    bool errLate = false;           // True if large phase errors are late pulses
    bool realign = false;           // True to align next pulse to beat (after MIDI START)
    bool anchored = false;          // True if targetTick was anchored to a beat before lock (MIDI START)
    uint32_t gapCount = 0;          // Quantity of consecutive pulse intervals of about a whole number (>1) of periods
    uint32_t pendingMissing = 0;    // Quantity of pulses counted as lost on last gap, not yet received late
};
EXT_CLK_PLL g_extClk;
volatile bool g_bExtClockLocked = false; // True if internal clock is locked to external clock
volatile bool g_bExtClockReset = false;  // True to request reset of external clock PLL

float g_fSwingAmount = 0.0; // Swing amount, range from 0 to 1, but values over 0.5 are not "MPC swing"
float g_fHumanTime = 0.0;   // Timing Humanization, range from 0 to FLOAT_MAX
float g_fHumanVelo = 0.0;   // Velocity Humanization, range from 0 to FLOAT_MAX
float g_fPlayChance = 1.0;  // Probability for playing notes (0 = Notes are not played, 0.5 = Notes plays with prob.50%, 1 = All notes play always)

size_t g_nMetronomePtr = -1;   // Position within metronome click wav data (-1 if not playing, e.g. between beats)
float g_fMetronomeLevel = 1.0; // Factor to scale metronome level (volume)
uint8_t g_nMetronomeMode = 0;  // Metonome play mode
struct metro_wav_t g_metro_pip;
struct metro_wav_t g_metro_peep;
struct metro_wav_t* g_pMetro = &g_metro_pip; // Pointer to the current metronome sound (pip/peep)

using json = nlohmann::ordered_json;

/** @brief  Copy a string into a new buffer for the caller, who frees it with freeState()
    @note   One buffer per call, so getters may be called from several threads at once
*/
static char* newString(const std::string& str) {
    char* pStr = (char*)malloc(str.size() + 1);
    if (pStr)
        std::memcpy(pStr, str.c_str(), str.size() + 1);
    return pStr;
}

// ** Internal (non-public) functions  (not delcared in header so need to be in correct order in source file) **

// Enable / disable debug output
void enableDebug(bool bEnable) {
    fprintf(stderr, "libseq setting debug mode %s\n", bEnable ? "on" : "off");
    g_bDebug = bEnable;
}

// Convert tempo to frames per clock
std::atomic<float> g_fTempoFactor{1.0f}; // Factor on the tempo (setTempoFactor)

void updateClockTiming() {
    g_dFramesPerTick = 60.0 * g_nSampleRate / (g_dTempo * g_fTempoFactor * PPQN_INTERNAL);
}

/*  Process external clock pulse (PLL)
    dFrame: Frame (since jack epoch) of received pulse
    dTickPos: Internal (fractional) tick position at dFrame
    returns: Tick that should be aligned to beat (after MIDI START) or -1

    A 2nd order DLL filters the pulse timestamps, estimating the pulse period and predicting the
    time of next pulse. Internal tick rate is then adjusted so that internal tick position reaches
    the target position (targetTick + PPQN_INTERNAL / ext PPQN) at the predicted time of next pulse.
    This locks phase and frequency without skipping or repeating internal ticks.
*/
int64_t onExtClock(double dFrame, double dTickPos) {
    int64_t nBeatTick = -1;
    double dRatio = double(PPQN_INTERNAL) / g_nExtClockPPQN; // Internal ticks per external pulse
    double dMinPeriod = 60.0 * g_nSampleRate / (500.0 * g_nExtClockPPQN);
    double dMaxPeriod = 60.0 * g_nSampleRate / (10.0 * g_nExtClockPPQN);

    if (g_extClk.state == EXT_CLK_IDLE) {
        g_extClk.state = EXT_CLK_FIRST;
        g_extClk.lastFrame = dFrame;
        g_extClk.anchored = false;
    } else if (g_extClk.state == EXT_CLK_FIRST) {
        double dPeriod = dFrame - g_extClk.lastFrame;
        g_extClk.lastFrame = dFrame;
        if (dPeriod < dMinPeriod || dPeriod > dMaxPeriod) {
            g_extClk.anchored = false;
            return nBeatTick;
        }
        g_extClk.period = dPeriod;
        g_extClk.nextFrame = dFrame + dPeriod;
        // If previous pulse was anchored to beat, keep counting from it. Phase error is corrected by the loop.
        g_extClk.targetTick = g_extClk.anchored ? g_extClk.targetTick + dRatio : dTickPos;
        g_extClk.anchored = false;
        g_extClk.count = 0;
        g_extClk.errCount = 0;
        g_extClk.gapCount = 0;
        g_extClk.pendingMissing = 0;
        g_extClk.state = EXT_CLK_LOCKED;
        g_bExtClockLocked = true;
        DPRINTF("External clock locked\n");
    } else if ((dFrame - g_extClk.lastFrame) < EXT_CLK_BURST * g_extClk.period) {
        // Pulse delivered together with previous one, e.g. pulses delayed by an xrun are delivered together.
        // Count it, but don't use its timing.
        if (g_extClk.pendingMissing) {
            // It's one of the pulses counted as lost on last gap, delivered late => it was already counted
            --g_extClk.pendingMissing;
            g_extClk.targetTick -= dRatio;
        } else {
            g_extClk.nextFrame += g_extClk.period;
        }
        g_extClk.gapCount = 0;
        g_extClk.lastFrame = dFrame;
    } else {
        // Interval of about a whole number of periods => lost pulses (e.g. dropped MIDI bytes or xrun). They may be
        // delivered late (pendingMissing), together with next pulses. Consecutive gaps are a tempo change (e.g. half
        // tempo), so the lost pulses counted on the first gap are discounted.
        double dPulses = (dFrame - g_extClk.lastFrame) / g_extClk.period;
        double dWhole = floor(dPulses + 0.5);
        if (dWhole >= 2 && dWhole <= EXT_CLK_TIMEOUT_PULSES && fabs(dPulses - dWhole) <= EXT_CLK_GAP_TOLERANCE) {
            if (++g_extClk.gapCount == 1) {
                uint32_t nMissing = dWhole - 1;
                g_extClk.nextFrame += nMissing * g_extClk.period;
                g_extClk.targetTick += nMissing * dRatio;
                g_extClk.pendingMissing = nMissing;
            } else if (g_extClk.pendingMissing) {
                g_extClk.nextFrame -= g_extClk.pendingMissing * g_extClk.period;
                g_extClk.targetTick -= g_extClk.pendingMissing * dRatio;
                g_extClk.pendingMissing = 0;
            }
        } else {
            g_extClk.gapCount = 0;
            g_extClk.pendingMissing = 0;
        }

        double dError = dFrame - g_extClk.nextFrame;
        // Large phase error => tempo jump, lost pulse or heavy jitter
        if (fabs(dError) > 0.25 * g_extClk.period) {
            if (g_extClk.errCount == 0 || g_extClk.errLate != (dError > 0)) {
                // Start of large error sequence
                g_extClk.errCount = 0;
                g_extClk.errStartFrame = g_extClk.lastFrame;
                g_extClk.errLate = (dError > 0);
            }
            ++g_extClk.errCount;
        } else {
            g_extClk.errCount = 0;
        }
        if (g_extClk.errCount >= EXT_CLK_RESYNC_PULSES) {
            // Persistent phase error => tempo jump => resync period from raw pulses
            double dPeriod = (dFrame - g_extClk.errStartFrame) / g_extClk.errCount;
            g_extClk.period = dPeriod;
            g_extClk.nextFrame = dFrame + dPeriod;
            g_extClk.errCount = 0;
            g_extClk.count = 0; // Use acquisition bandwidth
            DPRINTF("External clock resync\n");
        } else {
            if (dError > 0.5 * g_extClk.period)
                dError = 0.5 * g_extClk.period;
            else if (dError < -0.5 * g_extClk.period)
                dError = -0.5 * g_extClk.period;
            // DLL update
            double dBw = (g_extClk.count < EXT_CLK_ACQUIRE_BEATS * g_nExtClockPPQN) ? EXT_CLK_BW_ACQUIRE : EXT_CLK_BW_LOCKED;
            double dOmega = 2.0 * M_PI * dBw * g_extClk.period / g_nSampleRate;
            if (dOmega > 0.4)
                dOmega = 0.4; // Keep loop stable with low ext PPQN
            g_extClk.nextFrame += g_extClk.period + M_SQRT2 * dOmega * dError;
            g_extClk.period += dOmega * dOmega * dError;
        }
        if (g_extClk.period < dMinPeriod)
            g_extClk.period = dMinPeriod;
        else if (g_extClk.period > dMaxPeriod)
            g_extClk.period = dMaxPeriod;
        g_extClk.lastFrame = dFrame;
        ++g_extClk.count;
    }

    if (g_extClk.realign) {
        // Align this pulse to next internal tick, which becomes the beat. It may happen before lock (clock started
        // with MIDI START), while internal clock is free running.
        g_extClk.realign = false;
        g_extClk.targetTick = ceil(dTickPos);
        g_extClk.anchored = (g_extClk.state != EXT_CLK_LOCKED);
        nBeatTick = int64_t(g_extClk.targetTick);
    }
    if (g_extClk.state != EXT_CLK_LOCKED)
        return nBeatTick;

    // Internal tick rate to reach next target position at predicted time of next pulse
    g_extClk.targetTick += dRatio;
    double dTicks = g_extClk.targetTick - dTickPos;
    if (dTicks < 0.5 * dRatio)
        dTicks = 0.5 * dRatio;
    else if (dTicks > 1.5 * dRatio)
        dTicks = 1.5 * dRatio;
    double dFramesPerTick = (g_extClk.nextFrame - dFrame) / dTicks;
    if (dFramesPerTick < dMinPeriod / dRatio)
        dFramesPerTick = dMinPeriod / dRatio;
    else if (dFramesPerTick > dMaxPeriod / dRatio)
        dFramesPerTick = dMaxPeriod / dRatio;
    g_dFramesPerTick = dFramesPerTick;

    // Reported tempo from filtered period (smooth)
    g_dTempo = 60.0 * g_nSampleRate / (g_extClk.period * g_nExtClockPPQN);
    g_seqMan.setTempo(g_dTempo);
    return nBeatTick;
}

void onJackConnect(jack_port_id_t source, jack_port_id_t dest, int connect, void* /*args*/) {
    if (jack_port_by_id(g_pJackClient, dest) == g_pClockInputPort) {
        setTempo(g_dTempo);
        // No graph queries here (jack_port_connected, ...): in jack2 they sleep for a period while a graph change is
        // pending, and this notification thread must keep reading the server's notifications
        DPRINTF("MIDI clock port %s\n", connect ? "connected" : "disconnected");
    }
    DPRINTF("Connection from port %u to port %u => %d\n", source, dest, connect);
}

// Handle timebase change
void onJackTimebase(jack_transport_state_t /*nState*/, jack_nframes_t /*nFramesInPeriod*/, jack_position_t* pPosition, int /*bUpdate*/, void* /*pArgs*/) {
    // Also for a new position (bUpdate: a locate, e.g. to 0 at stop, or updateJackPosition's
    // reposition): returning without BBT left the cycle after it without a valid position
    pPosition->bar = g_nBar;
    pPosition->beat = g_nBeat;
    pPosition->tick = g_nBeatTick;
    pPosition->bar_start_tick = g_nBarStartTick;
    pPosition->beats_per_minute = g_dTempo;
    pPosition->beats_per_bar = g_nBeatsPerBar;
    pPosition->ticks_per_beat = PPQN_INTERNAL;
    pPosition->valid = JackPositionBBT;
}

void updateJackPosition() {
    jack_position_t position;
    jack_position_t *pPosition = &position;
    pPosition->bar = g_nBar;
    pPosition->beat = g_nBeat;
    pPosition->tick = g_nBeatTick;
    pPosition->bar_start_tick = g_nBarStartTick;
    pPosition->beats_per_minute = g_dTempo;
    pPosition->beats_per_bar = g_nBeatsPerBar;
    pPosition->ticks_per_beat = PPQN_INTERNAL;
    pPosition->valid = JackPositionBBT;
    jack_transport_reposition(g_pJackClient, pPosition);
}

/*  Process jack period
    nFrames: Quantity of frames in this period
    pArgs: Parameters passed to function by main thread (not used here)

    [For info]
    jack_last_frame_time() returns the quantity of samples since JACK started until start of this period
    jack_midi_event_write sends MIDI message at sample time sequence within this period

    [Process]
    Process incoming MIDI events
    Iterate through events scheduled to trigger within this process period
    For each event, add MIDI events to the output buffer at appropriate frame offset
    Remove events from schedule

    Schedule holds events, indexed by their scheduled execution time in frames since jack epoch.
*/

static bool setSceneLocked(uint8_t scene);

/*  The sequence position (clock cycles) of a recorded event: the play position (that of this period's first
    tick) plus dTicks, the event's distance from that tick (negative: before it, the rule, as the router's events
    come a cycle later). Floored to the tick, and wrapped into the sequence (its loop while it plays the loop),
    so an event just before the loop point lands at the end and not at a huge position (an uint32 underflow)
*/
static uint32_t recordPositionInSequence(Sequence* pSequence, double dTicks);

/*  The pattern clock of a recorded event (the lane recorder's position: step x clocks per step): the edit sequence
    plays the pattern from its loop region's start, so its position 0 is that step
*/
static uint32_t recordPosition(Sequence* pSequence, double dTicks) {
    uint32_t nPos = recordPositionInSequence(pSequence, dTicks);
    return g_pPattern ? nPos + g_pPattern->getPlayStart() * g_pPattern->getClocksPerStep() : nPos;
}

static uint32_t recordPatternClock(uint32_t nSeqPos) {
    return g_pPattern ? nSeqPos + g_pPattern->getPlayStart() * g_pPattern->getClocksPerStep() : nSeqPos;
}

static uint32_t recordPositionInSequence(Sequence* pSequence, double dTicks) {
    int64_t nP0 = pSequence->getPlayPosition();
    // (a frame's tolerance: the ticks' frames are truncated, so an event at a tick's frame, e.g. zynseq's own
    // note played back to it, can be a fraction of a frame before the tick and would floor to the tick before)
    int64_t nPos = nP0 + int64_t(std::floor(dTicks + 1.0 / g_dFramesPerTick));
    int64_t nStart = 0;
    int64_t nEnd = pSequence->getLength();
    int64_t nLoopEnd = pSequence->getLoopEnd();
    int64_t nLoopStart = pSequence->getLoopStart();
    if (nLoopEnd > nLoopStart && nP0 >= nLoopStart && nP0 <= nLoopEnd) {
        nStart = nLoopStart;
        nEnd = nLoopEnd;
    }
    int64_t nLen = nEnd - nStart;
    if (nLen <= 0)
        return nPos < 0 ? 0 : uint32_t(nPos);
    nPos = nStart + ((nPos - nStart) % nLen + nLen) % nLen;
    return uint32_t(nPos);
}

int onJackProcess(jack_nframes_t nFrames, void* /*pArgs*/) {
    // Transport & Clock
    static uint64_t nNow = 0;
    static jack_nframes_t nLastNow32 = 0;
    static double dNextIntClockFrame = 0.0; // Frames since jack epoch of next internal clock
    static uint32_t nTickTime = 0; // Quantity of elapsed ticks since tick epoch that next event will be processed
    static uint32_t nBeatsPerBar = g_nBeatsPerBar; // Sequencer's live beats per bar, updated from g_nBeatsPerBar on bar boundary
    static uint32_t nNextBeatTime = 0; // Tick time of next beat
    //static bool bRolling = g_bTransportRolling; // Transport rolling bars, updates g_bTranportRolling on next bar

    // Populate 64-bit monotonic frame clock (to avoid 24 hour overflow)
    jack_nframes_t nNow32 = jack_last_frame_time(g_pJackClient);
    if (nNow32 < nLastNow32)
        nNow += 0x100000000ULL;
    nNow = (nNow & 0xFFFFFFFF00000000ULL) | nNow32;
    nLastNow32 = nNow32;

    // Metronome audio output buffer
    jack_default_audio_sample_t* pOutMetronome = (jack_default_audio_sample_t*)jack_port_get_buffer(g_pMetronomePort, nFrames);
    memset(pOutMetronome, 0, sizeof(jack_default_audio_sample_t) * nFrames);

    // MIDI output buffers
    void* pOutputBuffer = jack_port_get_buffer(g_pOutputPort, nFrames);
    void* pClockBuffer = jack_port_get_buffer(g_pClockOutputPort, nFrames);
    void* pClippyBuffer = jack_port_get_buffer(g_pClippyOutputPort, nFrames);
    jack_midi_clear_buffer(pOutputBuffer);
    jack_midi_clear_buffer(pClockBuffer);
    jack_midi_clear_buffer(pClippyBuffer);

    // Get mutex lock to protect access to MIDI output schedule. An API call that holds it long (reset() and
    // setState() rebuild the sequence manager under it: milliseconds) makes this cycle late: waited for over half
    // the period, its output would likely miss the cycle's deadline and be lost with the xrun, e.g. the note-offs
    // the stop, reset or state load queued for exactly this cycle (releaseHeldNotesLocked): the schedule's events
    // are then kept for the next period (sent at its first tick)
    bool bLateCycle = false;
    if (!tryLockSeq()) {
        auto tWait = std::chrono::steady_clock::now();
        lockSeq(std::chrono::microseconds(10));
        double dWaited = std::chrono::duration<double>(std::chrono::steady_clock::now() - tWait).count();
        bLateCycle = dWaited * g_nSampleRate > nFrames / 2;
    }
    noteLanesEnterRT(); // The player reads note lane sets until noteLanesExitRT()

    // Process MIDI input
    jack_midi_event_t midiEvent;
    void* pInputBuffer;

    // Ensure next clock frame is not in the past
    if (dNextIntClockFrame < nNow)
        dNextIntClockFrame = nNow;

    // External clock PLL reset / timeout
    if (g_bExtClockReset) {
        g_bExtClockReset = false;
        g_extClk.state = EXT_CLK_IDLE;
    }
    if (g_extClk.state != EXT_CLK_IDLE) {
        double dTimeout = (g_extClk.state == EXT_CLK_LOCKED) ? EXT_CLK_TIMEOUT_PULSES * g_extClk.period : 60.0 * g_nSampleRate / (10.0 * g_nExtClockPPQN);
        if (nNow - g_extClk.lastFrame > dTimeout)
            g_extClk.state = EXT_CLK_IDLE;
    }
    if (g_extClk.state != EXT_CLK_LOCKED && g_bExtClockLocked) {
        // Lost external clock => free run at last tempo
        g_bExtClockLocked = false;
        updateClockTiming();
        DPRINTF("External clock lost\n");
    }

    // MIDI Clock input
    g_vTicks.clear();
    pInputBuffer = jack_port_get_buffer(g_pClockInputPort, nFrames);
    for (jack_nframes_t i = 0; i < jack_midi_get_event_count(pInputBuffer); ++i) {
        if (jack_midi_event_get(&midiEvent, pInputBuffer, i) || midiEvent.size == 0)
            continue;

        switch (midiEvent.buffer[0]) {
            case MIDI_CLOCK: {
                double dClkFrame = double(nNow + midiEvent.time);
                // Populate internal ticks before this pulse at current rate
                for (; dNextIntClockFrame < dClkFrame; dNextIntClockFrame += g_dFramesPerTick)
                    g_vTicks.push_back(dNextIntClockFrame - nNow);
                // Internal (fractional) tick position at this pulse
                double dFramesPerTick = g_dFramesPerTick;
                double dTickPos = double(nTickTime + g_vTicks.size()) - (dNextIntClockFrame - dClkFrame) / dFramesPerTick;
                int64_t nBeatTick = onExtClock(dClkFrame, dTickPos);
                // Retime the pending fraction of next tick to the new tick rate
                dNextIntClockFrame = dClkFrame + (dNextIntClockFrame - dClkFrame) * g_dFramesPerTick / dFramesPerTick;
                if (nBeatTick >= 0) {
                    // First pulse after START => next beat is bar start
                    nNextBeatTime = nBeatTick;
                    g_nBeat = nBeatsPerBar;
                    g_nBar = g_bTransportRolling ? 0 : 1;
                }
                break;
            }
            case MIDI_START: {
                // Rx start on clock port so restart any playing sequences - this may cause disruption to playback - as expected
                g_nBar = 1;
                g_nBeat = 1;
                g_nBarStartTick = 0;
                g_extClk.realign = true; // Next pulse is first beat
                DPRINTF("START\n");
                break;
            }
            case MIDI_POSITION: {
                // Rx song position on clock port - reset to bar boundary, e.g. used by bar clock signal
                if (midiEvent.size < 3)
                    break;
                uint16_t pos = midiEvent.buffer[1] + (midiEvent.buffer[2] << 7);
                if (pos == 0) {
                    g_nBeat = 1;
                    DPRINTF("MIDI SONG POSITION %u\n", pos);
                }
                break;
            }
        }
    }

    // Populate remaining ticks in this period, at current tempo
    for (; dNextIntClockFrame < nNow + nFrames; dNextIntClockFrame += g_dFramesPerTick) {
        g_vTicks.push_back(dNextIntClockFrame - nNow);
    }

    // The router's step ring: claim a cursor on a ring setRecordRing() asked for (here, so every reader-side write
    // is this thread's), live from its current write index; give the old one back. A cursor the router's watchdog
    // evicted (this callback didn't run for a second) is live again from the write index (zynring_resume). Lock-free:
    // no lock or wait is added to this callback
    zynring* pReqRing = g_pRecordRingReq.load(std::memory_order_acquire);
    if (pReqRing != g_pRecordRing) {
        if (g_pRecordRing)
            zynring_unclaim(g_pRecordRing, g_nRecordCursor);
        // (all its cursors taken: not read, tried again next cycle)
        g_nRecordCursor = pReqRing ? zynring_claim(pReqRing) : -1;
        g_pRecordRing = g_nRecordCursor >= 0 ? pReqRing : nullptr;
        g_bRecordCursorLive.store(g_pRecordRing != nullptr, std::memory_order_relaxed);
    } else if (g_pRecordRing) {
        zynring_resume(g_pRecordRing, g_nRecordCursor);
    }

    // Process normal MIDI input from the step ring (ignore MIDI CLOCK). The router writes a cycle's events after
    // this callback has run (zynseq -> router), so they come here in the next cycle, frame-stamped: a recorded
    // event lands at the sequence position of the frame the router received it (recordPosition)
    uint8_t bPatternRecording = (g_bMidiRecord && g_pPattern);
    // The frame (relative to this period's start) of this period's first tick: the sequence's play position is
    // that tick's (the sequence clocks in the tick loop below)
    double dFirstTickFrame = g_vTicks.empty() ? dNextIntClockFrame - double(nNow) : g_vTicks[0];
    uint32_t nRingEnd = g_pRecordRing ? zynring_written(g_pRecordRing) : 0;
    uint32_t nRingIdx = g_pRecordRing ? zynring_read_index(g_pRecordRing, g_nRecordCursor) : 0;
    // Lane recording (lanerecord.h): real-time capture keeps a tracker per held note; lane punch (overdub) while
    // the pattern plays without note recording
    Sequence* pRecSequence = g_pPattern ? g_seqMan.getSequence(g_nScene, g_nPhrase, g_nSequence) : nullptr;
    bool bRecPlaying = pRecSequence && pRecSequence->getPlayState();
    LaneRecordCtx laneCtx;
    laneCtx.pattern = g_pPattern;
    laneCtx.patternId = g_nPatternId;
    laneCtx.recording = bPatternRecording && bRecPlaying;
    laneCtx.overdub = !bPatternRecording && bRecPlaying && laneRecordGetOverdub();
    laneCtx.pos = pRecSequence ? recordPosition(pRecSequence, -dFirstTickFrame / g_dFramesPerTick) : 0;
    laneCtx.frame = nNow32;
    laneCtx.startFrames = g_nSampleRate * LANE_START_MS / 1000;
    laneRecordBeginCycle(laneCtx);
    // The recording's start (real-time capture or lane punch, the sequence playing, not waiting to start): the
    // frame of the first tick of its first cycle; a sequence that started playing since the last cycle (recording
    // armed before): the frame it started at (its position then, read while it was stopped or waiting). An event
    // an input's recording offset moves to before it is clamped to it (the first pass, a one-shot pattern: no
    // wrap to the pattern's end); later, across the loop point, it wraps (recordPosition)
    static bool s_bRecStarted = false;
    static int64_t s_nRecStartFrame = 0;
    static uint32_t s_nRecStartPos = 0;   // the sequence position there
    static int64_t s_nPosBeforePlay = -1; // the sequence's position in the last cycle it didn't play, -1: it played
    uint8_t nRecPlayState = pRecSequence ? pRecSequence->getPlayState() : STOPPED;
    bool bRecStarting = bRecPlaying && nRecPlayState == STARTING;
    if (!(laneCtx.recording || laneCtx.overdub) || !bRecPlaying)
        s_bRecStarted = false;
    else if (!s_bRecStarted && !bRecStarting) {
        s_bRecStarted = true;
        double dStart = dFirstTickFrame;
        s_nRecStartPos = pRecSequence->getPlayPosition();
        int64_t nPlayed = s_nPosBeforePlay < 0 ? -1 : int64_t(s_nRecStartPos) - s_nPosBeforePlay;
        if (nPlayed > 0 && nPlayed * g_dFramesPerTick <= 4.0 * nFrames) {
            dStart -= nPlayed * g_dFramesPerTick;
            s_nRecStartPos = uint32_t(s_nPosBeforePlay);
        }
        s_nRecStartFrame = int64_t(nNow) + int64_t(std::ceil(dStart));
    }
    s_nPosBeforePlay = (pRecSequence && (nRecPlayState == STOPPED || nRecPlayState == STARTING))
                           ? int64_t(pRecSequence->getPlayPosition()) : -1;
    for (; nRingIdx != nRingEnd; ++nRingIdx) {
        const zynring_midi* pRec = (const zynring_midi*)zynring_at(g_pRecordRing, nRingIdx);
        g_nRecordRingRead.fetch_add(1, std::memory_order_relaxed);
        if (pRec->size == 0)
            continue;
        // The record's frame relative to this period's start: the router's last cycle is [-nFrames, 0); older
        // ones (zynseq missed cycles, a stall) are clamped to that cycle's start
        int32_t nRecFrame = zynring_frame_offset(pRec->frame, nNow32);
        if (nRecFrame < -int32_t(nFrames)) {
            nRecFrame = -int32_t(nFrames);
            g_nRecordRingStale.fetch_add(1, std::memory_order_relaxed);
        }
        const uint8_t* pMsg = pRec->data;
        // The sequence position at the event's frame (lane recording, real-time capture), less the input's
        // recording offset (frames: also more than a period). Waiting to start: the start; before the recording's
        // start: clamped to it
        if (bRecPlaying) {
            uint32_t nOffset = g_anRecordOffset[pRec->zmip].load(std::memory_order_relaxed);
            int64_t nEvFrame = int64_t(nNow) + nRecFrame - int64_t(nOffset);
            if (bRecStarting)
                laneCtx.pos = recordPatternClock(pRecSequence->getPlayPosition());
            else if (s_bRecStarted && nEvFrame < s_nRecStartFrame) {
                nEvFrame = s_nRecStartFrame;
                laneCtx.pos = recordPatternClock(s_nRecStartPos);
            } else
                laneCtx.pos = recordPosition(pRecSequence, (double(nEvFrame - int64_t(nNow)) - dFirstTickFrame) / g_dFramesPerTick);
            laneCtx.frame = uint32_t(nEvFrame);
            uint8_t nCmd = pMsg[0] & 0xF0;
            if (nCmd == 0xA0 || nCmd == 0xB0 || nCmd == 0xD0 || nCmd == 0xE0)
                laneRecordExpression(laneCtx, pRec->zmip, pRec->flags, pMsg, pRec->size, pRec->id);
        }
        // Process MIDI RT-events => clock/tranport events
        switch (pMsg[0]) {
            case MIDI_STOP:
                // Rx stop on any port - stops transport rolling on next bar
                //bRolling = false;
                break;
            case MIDI_START:
                // Rx start on any port - starts transport rolling on next bar
                //bRolling = true; //!@todo Use bRolling to acutally start rolling
                //!@todo reset to start of bar
                break;
            case MIDI_CONTINUE:
                // Rx continue on any port - starts jack transport on next bar
                //bRolling = true;
                break;
            /*
            case MIDI_POSITION:
            {
                //!@todo Should we let Jack timebase master manage MIDI position changes?
                uint32_t nPos = (midiEvent.buffer[1] + (midiEvent.buffer[2] << 7)) * 6;
                DPRINTF("StepJackClient POSITION %d (clocks)\n", nPos);
                break;
            }
            */
            case MIDI_SONG: {
                // MIDI song selection will change selected sequencer scene
                uint8_t nSong = pMsg[1];
                DPRINTF("StepJackClient Select song %u\n", nSong);
                if (nSong < g_seqMan.getNumScenes())
                    setSceneLocked(nSong); // this callback holds lockSeq: setScene() would wait for it forever //!@todo Restricted to existing scenes but may want to allow creating new scene
                break;
            }
            default:
                break;
        }

        // Handle MIDI events for programming patterns from MIDI input
        if (bPatternRecording) {
            uint32_t nStep = getPatternPlayhead();
            uint8_t nPlayState = g_seqMan.getSequence(g_nScene, g_nPhrase, g_nSequence)->getPlayState();
            uint8_t nCommand = pMsg[0] & 0xF0;
            uint8_t nChannel = pMsg[0] & 0x0F;
            uint8_t nNum1 = pMsg[1] & 0x7F;
            uint8_t nNum2 = pMsg[2] & 0x7F;

            // Real Time Capture (while playing)
            if (nPlayState) {
                // CCs and the pedal at the event's step (its frame less the input's offset), as the notes
                nStep = laneCtx.pos / g_pPattern->getClocksPerStep();
                // Note on event: a tracker per held note, keyed by its id (the router's), else (input, channel, note),
                // so an MPE device's member channels, two devices and two overlapping notes of a key stay apart
                // (lanerecord.h)
                if (nCommand == MIDI_NOTE_ON && nNum2 > 0) {
                    laneRecordNoteOn(laneCtx, pRec->zmip, pRec->flags, nChannel, nNum1, nNum2, pRec->id);
                }
                // Note off event: the tracked note is added to the pattern at its start, with its duration
                else if ((nCommand == MIDI_NOTE_ON && nNum2 == 0) || nCommand == MIDI_NOTE_OFF) {
                    if (laneRecordNoteOff(laneCtx, pRec->zmip, nChannel, nNum1, pRec->id))
                        setPatternModified(g_pPattern, true, false);
                }
                // CC event
                else if (nCommand == MIDI_CONTROL) {
                    // Manage sustain pedal (CC64)
                    if (nNum1 == 64) {
                        if (nNum2 > 0 && g_nSustainValue == 0) {
                            g_nSustainValue = nNum2;
                            g_nSustainStart = nStep;
                            // Add new pedal press
                            g_pPattern->addControl(g_nSustainStart, 64, g_nSustainValue, g_nSustainValue);
                            setPatternModified(g_pPattern, true, false);
                        } else if (nNum2 == 0) {
                            if (g_nSustainValue > 0) {
                                // Add pedal release
                                g_pPattern->addControl(nStep, 64, 0, 0);
                                // The next should be improved to be functional!
                                // Remove old pedals => "Overdubbing" sustain pedal is a mess!
                                //g_pPattern->removeControlInterval(0, g_pPattern->getSteps() - 1, 64);
                                setPatternModified(g_pPattern, true, false);
                            }
                            g_nSustainValue = 0;
                        }
                        // else => Other cases must be bouncing or pedal "artifacts" that we ignore
                        // Manage rest of CCs
                    } else {
                        // Remove old CCs => "Overdubbing" CC is a mess!
                        uint16_t key = nChannel << 8 | nNum1;
                        if (g_amCCmap.find(key) != g_amCCmap.end()) {
                            for (const auto& cc: g_amCCmap[key]) {
                                if (g_nLastStepCC < nStep)
                                    g_pPattern->removeControlInterval(g_nLastStepCC + 1, nStep, cc);
                                // Add new CC event
                                g_pPattern->addControl(nStep, cc, nNum2, nNum2);
                            }
                            g_nLastStepCC = nStep;
                            setPatternModified(g_pPattern, true, false);
                        }
                    }
                }
            }
            // Step capture
            else {
                bool bAdvance = false;
                // Use sustain pedal for advance step
                if (nCommand == MIDI_CONTROL && nNum1 == 64) {
                    if (nNum2 > 0)
                        g_nSustainValue = nNum2;
                    else {
                        g_nSustainValue = 0;
                        bAdvance = true;
                    }
                }
                // Note on event
                else if (nCommand == MIDI_NOTE_ON && nNum2) {
                    setPatternModified(g_pPattern, true, false);
                    uint32_t nDuration = g_pPattern->getNoteDuration(nStep, nNum1); // not the API call: it locks
                    if (g_nSustainValue > 0)
                        // TODO Make this RT-safe!! Inserting events in pattern calls malloc!!!
                        g_pPattern->addNote(nStep, nNum1, nNum2, nDuration + 1);
                    else {
                        bAdvance = true;
                        if (nDuration)
                            g_pPattern->removeNote(nStep, nNum1);
                        else if (nNum1 != g_nInputRest)
                            // TODO Make this RT-safe!! Inserting events in pattern calls malloc!!!
                            g_pPattern->addNote(nStep, nNum1, nNum2, 1);
                    }
                }
                // Advance step
                if (bAdvance && g_nTransportState != PLAYING) {
                    // (within the loop region: the edit sequence's position 0 is its start)
                    if (++nStep >= g_pPattern->getPlayEnd() || nStep < g_pPattern->getPlayStart())
                        nStep = g_pPattern->getPlayStart();
                    g_seqMan.getSequence(g_nScene, g_nPhrase, g_nSequence)->setPlayPosition((nStep - g_pPattern->getPlayStart()) * g_pPattern->getClocksPerStep());
                    // printf("libzynseq advancing to step %d\n", nStep);
                }
            }
        }
    }
    // The router may write there again
    if (g_pRecordRing)
        zynring_release(g_pRecordRing, g_nRecordCursor, nRingEnd);

    // External values the lane recording worker sampled (the touch slider, encoders) at their JACK frames
    LaneValueIn laneValue;
    for (int nValues = 0; nValues < LANE_VALUE_SIZE && laneRecordNextValue(&laneValue); ++nValues) {
        if (!bRecPlaying)
            continue;
        int32_t nValFrame = zynring_frame_offset(laneValue.frame, nNow32);
        if (nValFrame < -int32_t(nFrames))
            nValFrame = -int32_t(nFrames);
        if (nValFrame > 0)
            nValFrame = 0;
        laneCtx.pos = recordPosition(pRecSequence, (double(nValFrame) - dFirstTickFrame) / g_dFramesPerTick);
        laneCtx.frame = laneValue.frame;
        laneRecordValue(laneCtx, laneValue.slot, laneValue.value);
    }

    // Reset pedal if pattern recording is off
    if (!bPatternRecording && g_nSustainValue > 0) {
        g_nSustainValue = 0;
    }

    // Send MIDI output aligned with first sample of frame resulting in similar latency to audio
    //!@todo Interpolate events across frame, e.g. CC variations

    // Process clock ticks in this period
    jack_nframes_t nMetronomeFrame = 0; // Position within this period of next metronome sample
    uint32_t nPeriodStartTick = nTickTime; // Store the first tick of this period
    for (size_t nTick = 0; nTick < g_vTicks.size(); ++nTick) {
        jack_nframes_t nFrame = g_vTicks[nTick];
        // Iterate clocks within this jack period to prepare MIDI output schedule events

        /* Schedule events in this period
        Pass clock time and schedule to pattern manager so it can populate with events.
        Pass sync pulse so that it can synchronise its sequences, e.g. start zynpad sequences
        */

        bool bBeat = false; // True if start of beat
        bool bSync = false; // True if at start of bar

        // Update local (internal) transport
        if (g_nTransportState == STARTING) {
            g_nTransportState = PLAYING;
            nNextBeatTime = nTickTime + PPQN_INTERNAL;
            g_nBeat = 1;
            if (!g_bTransportRolling)
                g_nBar = 1;
            bSync = true;
            bBeat = true;
            jack_transport_start(g_pJackClient);
            g_mSchedule.map.emplace(
                nTickTime,
                SEQ_EVENT{nTickTime, 0, MIDI_MESSAGE{MIDI_START, 0, 0}}
            );
        } else if (g_nTransportState == STOPPING) {
            if (g_nBeat == 1) {
                g_nTransportState = STOPPED;
                jack_transport_stop(g_pJackClient);
                jack_transport_locate(g_pJackClient, 0);
                if (!g_bTransportRolling)
                    g_nBar = 1; // Located at the start: followers see bar 1 there, not the last bar played
                g_seqMan.resetFollowRepeat();
                g_mSchedule.map.emplace(
                    nTickTime,
                    SEQ_EVENT{nTickTime, 0, MIDI_MESSAGE{MIDI_STOP, 0, 0}}
                );
            }
        }

        if (g_nTransportState == PLAYING) {
            if (nTickTime >= nNextBeatTime) {
                // Beat
                nNextBeatTime = nTickTime + PPQN_INTERNAL;
                nMetronomeFrame = nFrame;
                bBeat = true;
                DPRINTF("Beat at tick %d, frame %u (%" PRIu64 ")\n", nTickTime, nFrame, nNow + nFrame);
                if (++g_nBeat > nBeatsPerBar) {
                    // Bar
                    g_nBeat = 1;
                    bSync = true;
                    // The JACK position's bar counts on (it was only for the arranger's rolling
                    // transport: followers saw the position jump back a bar at each bar line)
                    ++g_nBar;
                }
            }

            // *** THIS IS WHERE THE SEQUENCES ARE CLOCKED ***
            //!@todo Optimise to reduce rate calling clock especially if we increase the clock rate from 24 to 96 or above. Maybe return the time until next check
            uint8_t nPlayingSequences = g_seqMan.clock(nTickTime, &g_mSchedule, bSync, bBeat);

            // Check for sequenced timebase changes (from patterns)
            if (g_seqMan.isTempoChanged()) {
                float tempo = g_seqMan.getTempo();
                if (!g_bExtClockLocked) {
                    double dFramesPerTick = g_dFramesPerTick;
                    setTempo(tempo);
                    if (g_dFramesPerTick != dFramesPerTick) {
                        // Retime the rest of this period's ticks: the new tempo starts after this tick,
                        // not at the next period
                        double dFrame = nNow + nFrame + g_dFramesPerTick;
                        g_vTicks.resize(nTick + 1);
                        for (; dFrame < nNow + nFrames; dFrame += g_dFramesPerTick)
                            g_vTicks.push_back(dFrame - nNow);
                        dNextIntClockFrame = dFrame;
                    }
                }
            }
            if (g_seqMan.isTimeSigChanged()) {
                uint8_t newBpb = g_seqMan.getTimeSig(true);
                if (newBpb > 1) {
                    g_nBeatsPerBar = newBpb;
                }
            }

            if (bSync) { // Bar boundary actions
                // Update time signature
                if (bSync && nBeatsPerBar != g_nBeatsPerBar) {
                    nBeatsPerBar = g_nBeatsPerBar;
                    g_seqMan.setTimeSig(nBeatsPerBar);
                }
                // Stop transport
                if (g_nPlayingSequences != nPlayingSequences) {
                    g_nPlayingSequences = nPlayingSequences;
                    if (!g_nPlayingSequences) {
                        DPRINTF("No sequences playing now: %" PRIu64 " clock: %u beat: %u tick: %u\n", nNow, nTickTime, g_nBeat.load(), g_nTick.load());
                        transportStop(TRANSPORT_CLIENT_ZYNSEQ);
                    }
                }
            }

            // Update transport parameters
            g_nBarStartTick = g_nTick.load();
        }

        // Send MIDI CLOCK...
        if (nTickTime % (PPQN_INTERNAL / PPQN_MIDI) == 0) {
            // Add a MIDI_CLOCK message to the schedule
            g_mSchedule.map.emplace(
                nTickTime,
                SEQ_EVENT{nTickTime, 0, MIDI_MESSAGE{MIDI_CLOCK, 0, 0}}
            );
        }


        if (bBeat) {
            if (g_nMetronomeMode == METRO_MODE_ON ||
            (g_nMetronomeMode == METRO_MODE_TRANSPORT && (g_nTransportState == PLAYING || g_bTransportRolling)) ||
            (g_nMetronomeMode == METRO_MODE_INTRO && !(g_nPlayingSequences & 1))) {
                // Start metronome
                g_nMetronomePtr = 0;
                g_pMetro = bSync ? &g_metro_peep : &g_metro_pip;
            } else if (g_nMetronomeMode == METRO_MODE_NO_PEEP) {
                g_nMetronomePtr = 0;
                g_pMetro = &g_metro_pip;
            }
        }

        ++nTickTime;
    }

    // The JACK position's tick (the timebase callback runs after this, for the next period): ticks
    // since the beat began, so followers see the position move within a beat, not in beat steps
    if (g_nTransportState == PLAYING) {
        int64_t nBeatTick = int64_t(nTickTime) + PPQN_INTERNAL - int64_t(nNextBeatTime);
        g_nBeatTick = nBeatTick < 0 ? 0 : (nBeatTick >= PPQN_INTERNAL ? PPQN_INTERNAL - 1 : uint32_t(nBeatTick));
    } else {
        g_nBeatTick = 0;
    }

    // Play metronome sound
    for (jack_nframes_t n = nMetronomeFrame; n < nFrames; ++n) {
        if (g_nMetronomePtr < g_pMetro->size) {
            pOutMetronome[n] = g_pMetro->data[g_nMetronomePtr++] * g_fMetronomeLevel;
        } else {
            g_nMetronomePtr = -1;
            break;
        }
    }

    // The seq ring: its watchdog (a reader that released nothing for 1 s is evicted), then whether it has a reader
    if (nFrames != g_nSeqRingStallFrames) {
        uint32_t nCycles = nFrames ? uint32_t(g_nSampleRate / nFrames) : ZYNRING_STALL_CYCLES;
        zynring_set_stall_cycles(&g_seqRing.hdr, nCycles < 8 ? 8 : nCycles);
        g_nSeqRingStallFrames = nFrames;
    }
    bool bSeqRing = false;
    if (zynring_has_reader(&g_seqRing.hdr)) {
        zynring_watchdog(&g_seqRing.hdr);
        bSeqRing = zynring_has_reader(&g_seqRing.hdr);
    }

    // Process events scheduled to be sent to MIDI output (a late cycle: none, see lockSeq above)
    size_t nTickIdx = 0;
    auto it = g_mSchedule.map.begin();
    // Iterate the ticks in this period and events for each tick
    while (!bLateCycle && it != g_mSchedule.map.end() && nTickIdx < g_vTicks.size()) {
        // it->first is the scheduled tickTime of the event
        if (it->first > nPeriodStartTick + nTickIdx)
            ++nTickIdx;
        else {
            // Iterate events scheduled for this tick
            size_t nSize = 1;
            bool bSkip = false;
            if (it->second.msg.command < 0xF4) {
                uint8_t nType = it->second.msg.command;
                if (nType < 0xF0)
                    nType &= 0xF0;
                switch (nType) {
                case MIDI_PROGRAM:
                case MIDI_CHAN_PRESSURE:
                case MIDI_TIMECODE:
                case MIDI_SONG:
                    nSize = 2;
                    break;
                case MIDI_CONTROL:
                    // Skip sustain events if recording and sustain is pressed
                    if (it->second.msg.value1 == 64 && g_nSustainValue > 0)
                        bSkip = true;
                    nSize = 3;
                    break;
                default:
                    nSize = 3;
                }
            }
            jack_nframes_t nFrame = g_vTicks[nTickIdx];
            if (it->second.msg.command >= 0xF8 && it->second.msg.command <= 0xFC) {
                unsigned char* pBuffer = jack_midi_event_reserve(pClockBuffer, nFrame, nSize);
                if (pBuffer == NULL)
                    break; // Exceeded buffer size (or other issue)
                pBuffer[0] = it->second.msg.command;
            } else if (!bSkip) {
               unsigned char* pBuffer = jack_midi_event_reserve(it->second.output == 0xfe ? pClippyBuffer : pOutputBuffer, nFrame, nSize);
                if (pBuffer == NULL)
                    break; // Exceeded buffer size (or other issue)
                pBuffer[0] = it->second.msg.command;
                if (nSize > 1)
                    pBuffer[1] = it->second.msg.value1;
                if (nSize > 2)
                    pBuffer[2] = it->second.msg.value2;
                // The notes sounding on the output (releaseHeldNotesLocked), not clippy's
                uint8_t nSentType = pBuffer[0] & 0xF0;
                // (overlapping notes of a key are counted: each gets its note-off, as when they play to their end)
                if (it->second.output != 0xfe && pBuffer[0] < 0xF0 && (nSentType == MIDI_NOTE_ON || nSentType == MIDI_NOTE_OFF)) {
                    uint8_t& nHeld = g_anHeldNotes[pBuffer[0] & 0x0F][pBuffer[1] & 0x7F];
                    uint32_t* pIds = g_anHeldNoteIds[pBuffer[0] & 0x0F][pBuffer[1] & 0x7F];
                    if (nSentType == MIDI_NOTE_ON && pBuffer[2]) {
                        if (nHeld < HELD_NOTE_IDS)
                            pIds[nHeld] = it->second.noteId;
                        if (nHeld < 255)
                            ++nHeld;
                    } else if (nHeld) {
                        // The note with this note-off's id (none or not found: the oldest) ends
                        uint8_t nIds = nHeld < HELD_NOTE_IDS ? nHeld : HELD_NOTE_IDS;
                        uint8_t i = 0;
                        while (it->second.noteId && i < nIds && pIds[i] != it->second.noteId)
                            ++i;
                        if (i == nIds)
                            i = 0;
                        for (; i + 1 < nIds; ++i)
                            pIds[i] = pIds[i + 1];
                        if (nHeld > HELD_NOTE_IDS)
                            pIds[HELD_NOTE_IDS - 1] = 0; // (the next one's id wasn't kept)
                        --nHeld;
                    }
                }
                // The seq ring: the event as it goes out, with its note id (the router takes ZMIP_STEP from there)
                if (bSeqRing && it->second.output != 0xfe) {
                    uint8_t nStatus = pBuffer[0];
                    bool bChan = nStatus < 0xF0;
                    uint8_t nType = nStatus & 0xF0;
                    bool bKey = bChan && nSize > 1 && (nType == MIDI_NOTE_ON || nType == MIDI_NOTE_OFF || nType == 0xA0);
                    zynring_midi_meta meta = {uint32_t(nNow + nFrame), it->second.noteId, 0, ZYNRING_MIDI_NO_ZMIP,
                                              ZYNRING_MIDI_NO_ZMOP, 0,
                                              uint8_t(bChan ? nStatus & 0x0F : ZYNRING_MIDI_NONE),
                                              uint8_t(bKey ? pBuffer[1] & 0x7F : ZYNRING_MIDI_NONE)};
                    zynring_midi_push(&g_seqRing.hdr, &meta, pBuffer, uint32_t(nSize));
                }
                // The clip lanes bridge: the note-on's record at the frame it goes out (zynlanes.h)
                if (it->second.lanes)
                    noteLanesSent(it->second.lanes, uint32_t(nNow + nFrame), it->second.msg.command & 0x0F,
                                  it->second.msg.value1, it->second.msg.value2);
                // and its note-off's (the same note id): overlapping notes of a key stay apart
                else if (it->second.noteId && (it->second.msg.command & 0xF0) == MIDI_NOTE_OFF)
                    noteLanesNoteOff(it->second.noteId, uint32_t(nNow + nFrame), it->second.msg.command & 0x0F,
                                     it->second.msg.value1);
                DPRINTF("Sending MIDI event %x,%x,%x at %" PRIu64 "\n", pBuffer[0], pBuffer[1], pBuffer[2], nNow + nFrame);
            }
            ++it;
        }
        g_mSchedule.map.erase(g_mSchedule.map.begin(), it);
    }
    // Staged note-ons never sent (the schedule was cleared): free their stages after 16 beats
    noteLanesStageExpire(nTickTime, 16 * PPQN_INTERNAL);
    noteLanesCycle();
    noteLanesExitRT();
    unlockSeq();
    return 0;
}

int onJackSampleRateChange(jack_nframes_t nFrames, void* /*pArgs*/) {
    DPRINTF("zynseq: Jack sample rate: %u\n", nFrames);
    if (nFrames == 0)
        return 0;
    g_nSampleRate = nFrames;
    updateClockTiming();
    g_bExtClockReset = true; // External clock periods are in frames
    return 0;
}

void onJackShutdown(void* /*pArgs*/) {
    g_bJackShutdown = true;
}

int onJackXrun(void* /*pArgs*/) {
    DPRINTF("zynseq detected XRUN %u\n", ++g_nXruns);
    // g_bTimebaseChanged = true; // Discontinuity so need to recalculate timebase parameters
    return 0;
}

void end() {
    DPRINTF("zynseq exit\n");
    // Stop jack client before global objects (e.g. g_vTicks) are destroyed at exit, so process callback can't use them.
    // end() is registered with atexit() in init(), after global objects are constructed, so it runs before their destructors.
    // If jack server has already shut down, the client can't be used anymore.
    if (g_pJackClient && !g_bJackShutdown) {
        jack_deactivate(g_pJackClient);
        jack_client_close(g_pJackClient);
    }
    g_pJackClient = NULL;
    // The callback doesn't run any more: give the step ring's cursor back (the router stops writing for it)
    if (g_pRecordRing)
        zynring_unclaim(g_pRecordRing, g_nRecordCursor);
    g_pRecordRing = nullptr;
    g_nRecordCursor = -1;
    g_bRecordCursorLive.store(false, std::memory_order_relaxed);
    g_pRecordRingReq.store(nullptr, std::memory_order_release);
}

// ** Library management functions **

__attribute__((constructor)) void zynseq(void) {
    zynring_init(&g_seqRing.hdr, SEQ_RING_SIZE, sizeof(zynring_midi));
    fprintf(stderr, "Started libzynseq\n");
}

void init(char* name) {
    //!@todo Invalid name triggers seg fault

    g_metro_pip.data = metronome_pip;
    g_metro_pip.size = sizeof(metronome_pip) / sizeof(float);
    g_metro_peep.data = metronome_peep;
    g_metro_peep.size = sizeof(metronome_peep) / sizeof(float);

    // Register with Jack server
    // fprintf(stderr, "**zynseq initialising as %s**\n", name);
    char* sServerName = NULL;
    jack_status_t nStatus;
    jack_options_t nOptions = JackNoStartServer;

    if (g_pJackClient) {
        fprintf(stderr, "libzynseq already initialised\n");
        return; // Already initialised
    }

    if ((g_pJackClient = jack_client_open(name, nOptions, &nStatus, sServerName)) == 0) {
        fprintf(stderr, "libzynseq failed to start jack client: %d\n", nStatus);
        return;
    }

    // Create input ports (the recorded MIDI comes from the router's step ring: setRecordRing)
    if (!(g_pClockInputPort = jack_port_register(g_pJackClient, "clock_in", JACK_DEFAULT_MIDI_TYPE, JackPortIsInput, 0))) {
        fprintf(stderr, "libzynseq cannot register clock input port\n");
        return;
    }

    // Create output ports
    if (!(g_pOutputPort = jack_port_register(g_pJackClient, "output", JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0))) {
        fprintf(stderr, "libzynseq cannot register output port\n");
        return;
    }
    if (!(g_pClockOutputPort = jack_port_register(g_pJackClient, "clock", JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0))) {
        fprintf(stderr, "libzynseq cannot register MIDI clock output port\n");
        return;
    }
    if (!(g_pClippyOutputPort = jack_port_register(g_pJackClient, "clippy", JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0))) {
        fprintf(stderr, "libzynseq cannot register clippy output port\n");
        return;
    }

    // Create metronome output port
    if (!(g_pMetronomePort = jack_port_register(g_pJackClient, "metronome", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0))) {
        fprintf(stderr, "linzynseq cannot register metronome port\n");
        return;
    }

    g_nSampleRate = jack_get_sample_rate(g_pJackClient);
    updateClockTiming();

    // Pre-reserve memory to avoid later malloc calls
    g_vTicks.reserve(PPQN_INTERNAL);

    // Register JACK callbacks
    jack_set_process_callback(g_pJackClient, onJackProcess, 0);
    jack_set_sample_rate_callback(g_pJackClient, onJackSampleRateChange, 0);
    jack_set_port_connect_callback(g_pJackClient, onJackConnect, 0);
    jack_on_shutdown(g_pJackClient, onJackShutdown, 0);
    //jack_set_xrun_callback(g_pJackClient, onJackXrun, 0);

    if (jack_activate(g_pJackClient)) {
        fprintf(stderr, "libzynseq cannot activate client\n");
        return;
    }

    // Register the cleanup function to be called when program exits
    atexit(end);

    if (jack_set_timebase_callback(g_pJackClient, 0, onJackTimebase, NULL))
        fprintf(stderr, "ERROR: Failed to become timebase master\n");
    jack_transport_locate(g_pJackClient, 0);
    selectPattern(1);
    setTempo(120.0);
}

bool isModified() { return g_bDirty; }

// Write a single signed byte
int fileWrite8(int8_t value, FILE* pFile) {
    fwrite(&value, 1, 1, pFile);
    return 1;
}

// Write a single unsigned byte
int fileWrite8u(uint8_t value, FILE* pFile) {
    fwrite(&value, 1, 1, pFile);
    return 1;
}

// Write a 16-bit signed word as 2 bytes
int fileWrite16(int16_t value, FILE* pFile) {
    for (int i = 1; i >= 0; --i)
        fileWrite8u((value >> i * 8), pFile);
    return 2;
}

// Write a 16-bit unsigned word as 2 bytes
int fileWrite16u(uint16_t value, FILE* pFile) {
    for (int i = 1; i >= 0; --i)
        fileWrite8u((value >> i * 8), pFile);
    return 2;
}

// Write a 32-bit signed word as 4 bytes
int fileWrite32(int32_t value, FILE* pFile) {
    for (int i = 3; i >= 0; --i)
        fileWrite8u((value >> i * 8), pFile);
    return 4;
}

// Write a 32-bit unsigned word as 4 bytes
int fileWrite32u(uint32_t value, FILE* pFile) {
    for (int i = 3; i >= 0; --i)
        fileWrite8u((value >> i * 8), pFile);
    return 4;
}

int fileWrite32f(float value, FILE* pFile) {
    uint8_t* p = (uint8_t*)&value;
    for (int i = 3; i >= 0; --i)
        fileWrite8u(*(p + i), pFile);
    return 4;
}

// Read a single signed byte
int8_t fileRead8(FILE* pFile) {
    int8_t nResult = 0;
    fread(&nResult, 1, 1, pFile);
    return nResult;
}

// Read a single unsigned byte
uint8_t fileRead8u(FILE* pFile) {
    uint8_t nResult = 0;
    fread(&nResult, 1, 1, pFile);
    return nResult;
}

// Read a 2-byte signed word
int16_t fileRead16(FILE* pFile) {
    int16_t nResult = 0;
    for (int i = 1; i >= 0; --i) {
        uint8_t nValue = fileRead8u(pFile);
        nResult |= (nValue << (i * 8));
    }
    return nResult;
}

// Read a 2-byte unsigned word
uint16_t fileRead16u(FILE* pFile) {
    uint16_t nResult = 0;
    for (int i = 1; i >= 0; --i) {
        uint8_t nValue = fileRead8u(pFile);
        nResult |= (nValue << (i * 8));
    }
    return nResult;
}

// Read a 4-byte signed word
int32_t fileRead32(FILE* pFile) {
    int32_t nResult = 0;
    for (int i = 3; i >= 0; --i) {
        uint8_t nValue = fileRead8u(pFile);
        nResult |= (nValue << (i * 8));
    }
    return nResult;
}

// Read a 4-byte unsigned word
uint32_t fileRead32u(FILE* pFile) {
    uint32_t nResult = 0;
    for (int i = 3; i >= 0; --i) {
        uint8_t nValue = fileRead8u(pFile);
        nResult |= (nValue << (i * 8));
    }
    return nResult;
}

// Read a 4-byte float
float fileRead32f(FILE* pFile) {
    float fResult = 0.0;
    uint8_t* p = (uint8_t*)&fResult;
    for (int i = 3; i >= 0; --i)
        *(p + i) = fileRead8u(pFile);
    return fResult;
}

// Read a BCD (Binary-Coded Decimal) value from a 4 byte word
float fileReadBCD(FILE* f) {
    return float(fileRead16u(f)) / 10000 + fileRead16(f);
}

/* Check if there is sufficient data left in a block to process next stanza. If not, consume remaining bytes. */
bool checkBlock(FILE* pFile, uint32_t nActualSize, uint32_t nExpectedSize) {
    if (nActualSize < nExpectedSize) {
        for (size_t i = 0; i < nActualSize; ++i)
            fileRead8u(pFile);
        return true;
    }
    return false;
}

// Note-offs for the notes the output port left sounding (one each: overlapping notes of a key too), queued in the
// schedule for the next period: the process callback sends them at its first tick, before that period's other
// events (key 0 is never later than the period's start). Called with lockSeq held where the events that would end
// the notes go: stop() clears the schedule, reset() and setState() delete the sequences that play them (bDropNotes:
// their notes' events still in the schedule go too: a note-on not sent yet would sound after the release, a
// note-off would follow it)
static void releaseHeldNotesLocked(bool bDropNotes) {
    if (bDropNotes) {
        for (auto it = g_mSchedule.map.begin(); it != g_mSchedule.map.end();) {
            uint8_t nType = it->second.msg.command & 0xF0;
            if (it->second.output != 0xfe && it->second.msg.command < 0xF0 &&
                    (nType == MIDI_NOTE_ON || nType == MIDI_NOTE_OFF || nType == MIDI_POLY_PRESSURE))
                it = g_mSchedule.map.erase(it);
            else
                ++it;
        }
    }
    for (uint8_t nChan = 0; nChan < 16; ++nChan)
        for (uint8_t nNote = 0; nNote < 128; ++nNote)
            for (uint8_t i = 0; i < g_anHeldNotes[nChan][nNote]; ++i)
                // With the note's id: the seq ring carries it to the router (and the clip lanes bridge ends its note)
                g_mSchedule.map.emplace(0, SEQ_EVENT{0, 0, MIDI_MESSAGE{uint8_t(MIDI_NOTE_OFF | nChan), nNote, 0}, 0,
                                                     i < HELD_NOTE_IDS ? g_anHeldNoteIds[nChan][nNote][i] : 0});
}

void reset() {
    // init() deletes the patterns, phrases and sequences the process thread plays and getStateChange() walks
    lockSeq(std::chrono::microseconds(10));
    releaseHeldNotesLocked(true);
    g_nPhrase = 0;
    g_nSequence = 0;
    g_seqMan.init();
    g_pPattern = NULL; // init() deleted the patterns
    g_nScene = 0;
    g_nBar = 1;
    g_nBarStartTick = g_nTick.load();
    g_nBeat = 1;
    g_nDefaultBpb = DEFAULT_BPB;
    g_nBeatsPerBar = DEFAULT_BPB;
    // Create default phrases (g_seqMan's: insertPhrase() takes the lock)
    for (uint8_t phrase = 0; phrase < 8; ++phrase)
        g_seqMan.insertPhrase(g_nScene, phrase);
    unlockSeq();
    g_bDirty = true;
}

char* convertToJson(const char* filename) {
    uint32_t nVersion = 0;
    FILE* pFile;
    pFile = fopen(filename, "r");
    if (pFile == NULL)
        return newString("{}");
    char sHeader[4];
    int bs;
    json j;

    // Iterate each block within IFF file
    while (fread(sHeader, 4, 1, pFile) == 1) {
        uint32_t nBlockSize = fileRead32(pFile);
        if (memcmp(sHeader, "vers", 4) == 0) {
            if (nBlockSize != 16) {
                fclose(pFile);
                // printf("Error reading vers block from sequence file\n");
                return newString("{}");
            }
            nVersion = fileRead32(pFile);
            if (nVersion < 4 || nVersion > 10) {
                fclose(pFile);
                printf("Unsupported sequence file version %d. Not loading file.\n", nVersion);
                return newString("{}");
            }
            j["tempo"] = fileRead16(pFile); //!@todo save and load tempo as fraction of BPM
            j["bpb"] = fileRead16(pFile);
            fileRead8u(pFile); // No longer use trigger channel
            fileRead8u(pFile); // No longer use trigger input
            fileRead8u(pFile); // No longer use trigger output
            fileRead8(pFile); // padding
            fileRead16u(pFile); // No longer use vertical zoom
            fileRead16u(pFile); // No longer use horizontal zoom
            // printf("Version:%u Tempo:%0.2lf Zoom\n", nVersion, g_dTempo);
        } else if (memcmp(sHeader, "patn", 4) == 0) {
            if (nVersion > 8) {
                if (checkBlock(pFile, nBlockSize, 32))
                    continue;
            } else if (nVersion > 4) {
                if (checkBlock(pFile, nBlockSize, 14))
                    continue;
            } else {
                if (checkBlock(pFile, nBlockSize, 12))
                    continue;
            }
            json patj;
            uint32_t nPattern = fileRead32(pFile);
            uint32_t beats = fileRead32(pFile);
            uint16_t spb = fileRead16(pFile);
            patj["steps"] = beats * spb;
            patj["beats"] = beats;
            patj["scale"] = fileRead8u(pFile);
            patj["tonic"] = fileRead8u(pFile);
            if (nVersion > 4) {
                patj["refNote"] = fileRead8u(pFile); //!@todo What is this?
                nBlockSize -= 1;
            }
            if (nVersion > 8) {
                patj["quantize"] = fileRead8u(pFile);
                patj["swingDiv"] = fileRead8u(pFile);
                patj["swing"] = fileReadBCD(pFile);
                patj["humanTime"] = fileReadBCD(pFile);
                patj["humanVel"] = fileReadBCD(pFile);
                patj["chance"] = int(fileReadBCD(pFile) * 100);
                nBlockSize -= 18;
            }
            if (nVersion > 4) {
                fileRead8(pFile); // padding
                nBlockSize -= 1;
            }
            nBlockSize -= 12;
            // printf("Pattern:%u Beats:%u StepsPerBeat:%u Scale:%u Tonic:%u\n", nPattern, pPattern->getBeatsInPattern(), pPattern->getStepsPerBeat(),
            // pPattern->getScale(), pPattern->getTonic());
            while (nBlockSize) {
                if (nVersion > 8) {
                    if (checkBlock(pFile, nBlockSize, 21))
                        break;
                } else if (nVersion > 7) {
                    if (checkBlock(pFile, nBlockSize, 16))
                        break;
                } else {
                    if (checkBlock(pFile, nBlockSize, 14))
                        break;
                }
                json jEvent;
                jEvent.push_back(fileRead32(pFile)); // step
                if (nVersion > 8) {
                    jEvent.push_back(fileReadBCD(pFile)); // offset
                    jEvent.push_back(fileReadBCD(pFile)); // duration
                    nBlockSize -= 4;
                } else {
                    jEvent.push_back(0);
                    jEvent.push_back(float(fileRead16(pFile)) / 100 + fileRead16(pFile)); // fractional + integral (BCD)
                }
                jEvent.push_back(fileRead8u(pFile)); // command
                jEvent.push_back(fileRead8u(pFile)); // value 1 start
                jEvent.push_back(fileRead8u(pFile)); // value 2 start
                jEvent.push_back(fileRead8u(pFile)); // value 1 end
                jEvent.push_back(fileRead8u(pFile)); // value 2 end

                if (nVersion > 7) {
                    // Read stutter legacy values
                    uint8_t stut_cnt = fileRead8u(pFile);    // Legacy stutter count
                    fileRead8u(pFile);                       // Legacy stutter duration => uint8_t stut_dur
                    if (stut_cnt > 0) {                      // Stutter speed calculated from legacy values
                        uint16_t legacy_clocks_step = 24 * patj.value("beats", 4) / patj.value("steps", 16);  // 6 by default (96/16) => 4 steps/beat
                        jEvent.push_back(legacy_clocks_step / stut_cnt);
                    } else {
                        jEvent.push_back(0);
                    }
                    jEvent.push_back(0);    // Stutter velocity FX
                    nBlockSize -= 2;
                } else {
                    jEvent.push_back(0);
                    jEvent.push_back(0);
                }
                jEvent.push_back(0);        // Stutter speed ramp

                if (nVersion > 8) {         // Play chance
                    jEvent.push_back(int(fileRead8u(pFile) * 100));
                    nBlockSize -= 1;
                } else {
                    jEvent.push_back(100);
                }
                jEvent.push_back(1);        // Play frequency
                jEvent.push_back(100);      // Stutter chance
                jEvent.push_back(1);        // Stutter frequency
                fileRead8(pFile);           // Padding
                nBlockSize -= 14;
                // printf(" Step:%u Duration:%u Command:%02X, Value1:%u..%u, Value2:%u..%u\n", nTime, nDuration, nCommand, nValue1start, nValue2end,
                // nValue2start, nValue2end);
                patj["events"].push_back(jEvent);
            }
            j["patns"][std::to_string(nPattern)] = patj;
        } else if (memcmp(sHeader, "bank", 4) == 0) {
            // Load scenes
            if (checkBlock(pFile, nBlockSize, 6))
                continue;
            fileRead8u(pFile);     // Legacy did not save scene (bank) 0 (nScene + 1)
            fileRead8(pFile);      // Padding
            uint32_t nSequences = fileRead32(pFile);
            nBlockSize -= 6;
            json jScene;
            uint8_t nextPhrase[] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0}; // Index of next phrase to add MIDI channel based sequence.
            bool bAddScene = false;
            for (uint32_t nSequence = 0; nSequence < nSequences; ++nSequence) {
                if (nVersion > 5 && checkBlock(pFile, nBlockSize, 24))
                    continue;
                else if (checkBlock(pFile, nBlockSize, 8))
                    continue;
                uint8_t nMidiChan=0; // Used to define which phrase to add sequence to
                json jSeq;
                bool bAddSeq = false;
                switch (fileRead8u(pFile)) {
                        case 0:
                            // DISABLED
                            jSeq["repeat"] = 0;
                            break;
                        case 1:
                            // ONESHOT
                            jSeq["mode"] = MODE_END_IMMEDIATE;
                            jSeq["repeat"] = 1;
                            break;
                        case 2:
                            // LOOP
                            jSeq["repeat"] = 255;
                            break;
                        case 3:
                            // ONESHOTALL
                            jSeq["repeat"] = 1;
                            break;
                        case 4:
                            // LOOPALL
                            jSeq["repeat"] = 255;
                            break;
                        case 5:
                            // ONESHOTSYNC
                            jSeq["mode"] = MODE_END_SYNC;
                            jSeq["repeat"] = 1;
                            break;
                        case 6:
                            // LOOPSYNC
                            jSeq["mode"] = MODE_END_SYNC;
                            jSeq["repeat"] = 255;
                            break;
                }
                uint8_t nGroup = fileRead8u(pFile);
                jSeq["group"] = nGroup;
                fileRead8u(pFile); // No longer use trigger note
                fileRead8(pFile); // Padding
                char sName[17];
                if (nVersion > 5) {
                    if (checkBlock(pFile, nBlockSize, 24))
                        continue;
                    size_t nIndex;
                    for (nIndex = 0; nIndex < 16; ++nIndex)
                        sName[nIndex] = fileRead8u(pFile);
                    sName[nIndex] = '\0';
                    nBlockSize -= 16;
                } else {
                    sprintf(sName, "%d", nSequence + 1);
                }
                jSeq["name"] = std::string(sName);
                uint32_t nTracks = fileRead32(pFile);
                nBlockSize -= 8;
                if (nVersion > 9)
                    bs = 8;
                else
                    bs = 6;
                for (uint32_t nTrack = 0; nTrack < nTracks; ++nTrack) {
                    if (checkBlock(pFile, nBlockSize, bs))
                        break;
                    json trackj;
                    if (nVersion > 9)
                        fileRead16(pFile); // Type & chain id not used
                    nMidiChan = fileRead8u(pFile);
                    trackj["chan"] = nMidiChan;
                    trackj["output"] = fileRead8u(pFile);
                    trackj["map"] = fileRead8u(pFile);
                    fileRead8(pFile); // Padding
                    uint16_t nPatterns = fileRead16(pFile);
                    nBlockSize -= bs;
                    // printf("    Track:%u Channel:%u Output:%u Map:%u\n", nTrack, pTrack->getChannel(), pTrack->getOutput(), pTrack->getMap());
                    for (uint16_t nPattern = 0; nPattern < nPatterns; ++nPattern) {
                        if (checkBlock(pFile, nBlockSize, 8))
                            break;
                        uint32_t nTime = fileRead32(pFile);
                        uint32_t nId = fileRead32(pFile);
                        if (j["patns"].contains(std::to_string(nId))) {
                            trackj["patns"][std::to_string(nTime)] = nId;
                            bAddSeq = true;
                        }
                        nBlockSize -= 8;
                    }
                    jSeq["tracks"].push_back(trackj);
                }
                if (checkBlock(pFile, nBlockSize, 4))
                    break;
                uint32_t nTimebaseEvents = fileRead32(pFile);
                nBlockSize -= 4;
                for (uint32_t nEvent = 0; nEvent < nTimebaseEvents; ++nEvent) {
                    if (checkBlock(pFile, nBlockSize, 8))
                        break;
                    json tbjEvent;
                    tbjEvent["bar"] = fileRead16(pFile);
                    tbjEvent["tick"] = fileRead16(pFile);
                    tbjEvent["type"] = fileRead16(pFile);
                    tbjEvent["value"] = fileRead16(pFile);
                    nBlockSize -= 8;
                    jSeq["timebase"].push_back(tbjEvent);
                    // printf("    Timebase event:%u at time %u\n", pSequence->)
                }
                if (nTracks == 1) {
                    // Single track sequence so add to phrase defined by MIDI channel
                    uint8_t nPhrase = nextPhrase[nMidiChan];
                    if (jScene["phrases"].size() <= nPhrase) {
                        // Create phrase
                        json jPhrase;
                        jPhrase["mode"] = 4; // Phrase play mode
                        jScene["phrases"].push_back(jPhrase);
                    }
                    if (bAddSeq) {
                        // Don't add empty sequences
                        while (jScene["phrases"][nPhrase]["sequences"].size() < nMidiChan)
                            jScene["phrases"][nPhrase]["sequences"].emplace_back();
                        jScene["phrases"][nPhrase]["sequences"][nMidiChan] = jSeq;
                        nextPhrase[nMidiChan] += 1;
                        bAddScene = true;
                    }
                }
                else {
                    //!@todo Handle multi-track sequences
                }
            }
            if (bAddScene) // Don't add empty scenes
                j["scenes"].push_back(jScene);
        }
    }
    fclose(pFile);
    std::string json_str = j.dump();
    return newString(json_str);
}


// ---- Note lanes (clip lanes): curve sets in JSON, the store's collection ----

/** Flag the lane set ids used by every pattern, its undo snapshots and the paste buffer, then let the
    store take out the unused ones (notelanes.h)
*/
static void collectLanes() {
    std::vector<bool> marks(NOTE_LANES_SLOTS, false);
    {
        PatternLock lock; // the patterns' events (MIDI recording changes them)
        g_seqMan.markLanes(marks);
        if (g_pPatternBuffer)
            g_pPatternBuffer->markLanes(marks);
    }
    noteLanesCollect(marks);
}

/** Add a set to the store, collecting first when it wants to. Returns its id, 0 if refused */
static uint32_t addLanes(NoteLanes* pSet) {
    if (noteLanesWantCollect())
        collectLanes();
    return noteLanesAdd(pSet);
}

/** A curve set as JSON: {"lanes": [{"stretch": bool, "points": [[pos, value, shape, curve], ...]} x 4]} */
static json lanesToJson(const NoteLanes* pSet) {
    json j;
    j["lanes"] = json::array();
    for (int i = 0; i < NOTE_LANES; ++i) {
        json jLane;
        jLane["stretch"] = pSet ? bool(pSet->lane[i].flags & NOTE_LANE_FLAG_STRETCH) : false;
        jLane["points"] = json::array();
        if (pSet)
            for (const NoteLanePoint& pt : pSet->lane[i].points)
                jLane["points"].push_back(json::array({pt.pos, pt.value, pt.shape, pt.curve}));
        j["lanes"].push_back(jLane);
    }
    return j;
}

/** A new curve set from JSON (lanesToJson's format; a lane may also be just its points array).
    Values are clamped, points sorted by position and limited to NOTE_LANE_MAX_POINTS.
    Returns nullptr for null, no lanes or no breakpoint at all. Throws json errors on wrong types.
*/
static NoteLanes* lanesFromJson(const json& j) {
    if (j.is_null() || !j.contains("lanes"))
        return nullptr;
    NoteLanes* pSet = new NoteLanes();
    int i = 0;
    for (const json& jLane : j["lanes"]) {
        if (i >= NOTE_LANES)
            break;
        NoteLane& lane = pSet->lane[i++];
        const json* jPoints = &jLane;
        if (jLane.is_object()) {
            if (jLane.value("stretch", false))
                lane.flags |= NOTE_LANE_FLAG_STRETCH;
            if (!jLane.contains("points"))
                continue;
            jPoints = &jLane["points"];
        }
        for (const json& jPt : *jPoints) {
            NoteLanePoint pt;
            pt.pos = jPt.at(0).get<float>();
            if (!std::isfinite(pt.pos))
                continue;
            int v = int(std::lround(jPt.at(1).get<double>()));
            pt.value = uint16_t(v < 0 ? 0 : (v > 65535 ? 65535 : v));
            int shape = jPt.size() > 2 ? jPt.at(2).get<int>() : NOTE_LANE_SHAPE_LINEAR;
            pt.shape = uint8_t(shape < 0 || shape > NOTE_LANE_SHAPE_CURVE ? NOTE_LANE_SHAPE_LINEAR : shape);
            int curve = jPt.size() > 3 ? jPt.at(3).get<int>() : 0;
            pt.curve = int8_t(curve < -127 ? -127 : (curve > 127 ? 127 : curve));
            lane.points.push_back(pt);
        }
        std::stable_sort(lane.points.begin(), lane.points.end(),
                         [](const NoteLanePoint& a, const NoteLanePoint& b) { return a.pos < b.pos; });
        if (lane.points.size() > NOTE_LANE_MAX_POINTS)
            lane.points.resize(NOTE_LANE_MAX_POINTS);
        lane.points.shrink_to_fit();
    }
    if (pSet->empty()) {
        delete pSet;
        return nullptr;
    }
    return pSet;
}

// A lane's recording source in JSON: {"type": name, ...}; the names by NOTE_LANE_SRC_* (none: no "source" key)
static const char* s_laneSourceNames[NOTE_LANE_SRC_MAX + 1] = {"none", "poly", "chanpress", "bend", "cc", "value"};

static json laneSourceToJson(const NoteLaneSource& src) {
    json j;
    j["type"] = s_laneSourceNames[src.type <= NOTE_LANE_SRC_MAX ? src.type : 0];
    if (src.type == NOTE_LANE_SRC_CC)
        j["cc"] = src.cc;
    if (src.type == NOTE_LANE_SRC_CC || src.type == NOTE_LANE_SRC_CHANPRESS || src.type == NOTE_LANE_SRC_BEND) {
        j["chan"] = src.chan == NOTE_LANE_ANY_CHAN ? -1 : int(src.chan);
        j["zmip"] = src.zmip == NOTE_LANE_ANY_ZMIP ? -1 : int(src.zmip);
    }
    if (src.type == NOTE_LANE_SRC_VALUE)
        j["slot"] = src.slot;
    return j;
}

static NoteLaneSource laneSourceFromJson(const json& j) {
    NoteLaneSource src;
    if (!j.is_object())
        return src;
    std::string type = j.value("type", "none");
    for (uint8_t i = 0; i <= NOTE_LANE_SRC_MAX; ++i)
        if (type == s_laneSourceNames[i])
            src.type = i;
    int cc = j.value("cc", 0);
    src.cc = uint8_t(cc < 0 ? 0 : (cc > 127 ? 127 : cc));
    int chan = j.value("chan", -1);
    src.chan = chan < 0 || chan > 15 ? NOTE_LANE_ANY_CHAN : uint8_t(chan);
    int zmip = j.value("zmip", -1);
    src.zmip = zmip < 0 || zmip >= NOTE_LANE_ANY_ZMIP ? NOTE_LANE_ANY_ZMIP : uint8_t(zmip);
    int slot = j.value("slot", 0);
    src.slot = uint8_t(slot < 0 ? 0 : (slot > 255 ? 255 : slot));
    return src;
}

/** A pattern's lane definitions and options as JSON: {"polyPressure": bool, "recordMode": "newest" | "all",
    "lanes": [{"name", "bipolar", "rest", "range"?, "source"?} x 4]} */
static json laneDefsToJson(Pattern* pPattern) {
    json j;
    j["polyPressure"] = pPattern->getLanePolyPressure();
    j["recordMode"] = pPattern->getLaneRecordMode() == NOTE_LANE_RECORD_ALL ? "all" : "newest";
    j["lanes"] = json::array();
    for (uint8_t i = 0; i < NOTE_LANES; ++i) {
        NoteLaneDef& def = pPattern->getLaneDef(i);
        json jDef = {{"name", def.name}, {"bipolar", def.bipolar}, {"rest", def.rest}};
        if (def.range)
            jDef["range"] = def.range;
        if (def.source.type != NOTE_LANE_SRC_NONE)
            jDef["source"] = laneSourceToJson(def.source);
        j["lanes"].push_back(jDef);
    }
    return j;
}

/** Set a pattern's lane definitions and options from JSON (laneDefsToJson's format; missing keys keep the defaults) */
static void laneDefsFromJson(Pattern* pPattern, const json& j) {
    pPattern->resetLaneDefs();
    pPattern->setLanePolyPressure(j.value("polyPressure", true));
    pPattern->setLaneRecordMode(j.value("recordMode", "newest") == "all" ? NOTE_LANE_RECORD_ALL : NOTE_LANE_RECORD_NEWEST);
    if (!j.contains("lanes"))
        return;
    uint8_t i = 0;
    for (const json& jDef : j["lanes"]) {
        if (i >= NOTE_LANES)
            break;
        NoteLaneDef& def = pPattern->getLaneDef(i++);
        def.name = jDef.value("name", def.name);
        def.bipolar = jDef.value("bipolar", false);
        int rest = jDef.value("rest", 0);
        def.rest = uint16_t(rest < 0 ? 0 : (rest > 65535 ? 65535 : rest));
        int range = jDef.value("range", 0);
        def.range = uint8_t(range < 0 ? 0 : (range > 96 ? 96 : range));
        def.source = jDef.contains("source") ? laneSourceFromJson(jDef["source"]) : NoteLaneSource();
    }
}

/** Replace the content of a pattern with the one described by a JSON pattern object
    (format: see pattern.schema.json). Undo/redo history is reset: it would describe the previous content.
    @param  pPattern    Pattern to load
    @param  jPattern    Parsed pattern object (non-const: missing keys / short arrays must keep throwing
                        json type errors, as they always did, not hit undefined behaviour)
*/
static void patternFromJson(Pattern* pPattern, json& jPattern) {
    pPattern->clear();
    pPattern->setBeatsInPattern(jPattern.value("beats", 4));
    pPattern->setStepsPerBeat(jPattern.value("steps", 16) / pPattern->getBeatsInPattern());
    pPattern->setScale(jPattern.value("scale", 0));
    pPattern->setTonic(jPattern.value("tonic", 0));
    pPattern->setRefNote(jPattern.value("refNote", 60));
    pPattern->setZoom(jPattern.value("zoom", 0));
    if (jPattern.contains("ccnum")) {
        for (uint8_t ccnum = 0; ccnum < 128; ++ccnum)
            pPattern->setInterpolateCC(ccnum, jPattern["ccnum"][ccnum]);
    }
    pPattern->setQuantizeNotes(jPattern.value("quantize", 0));
    pPattern->setSwingDiv(jPattern.value("swingDiv", 1));
    pPattern->setSwingAmount(jPattern.value("swing", 0.0));
    pPattern->setHumanTime(jPattern.value("humanTime", 0.0));
    pPattern->setHumanVelo(jPattern.value("humanVel", 0.0));
    pPattern->setPlayChance(float(jPattern.value("chance", 100)) / 100);
    // Loop region: steps (absent: none, on)
    if (jPattern.contains("loop") && jPattern["loop"].is_object()) {
        json& jLoop = jPattern["loop"];
        pPattern->setLoop(jLoop.value("start", 0), jLoop.value("end", 0));
        pPattern->setLoopOn(jLoop.value("on", true));
    } else {
        pPattern->setLoop(0, 0);
        pPattern->setLoopOn(true);
    }
    // Note lanes: the pattern's sets by their ids in the file, added to the store (event entry 16 refers to them)
    std::map<std::string, uint32_t> mLaneIds;
    pPattern->resetLaneDefs();
    if (jPattern.contains("noteLanes") && jPattern["noteLanes"].is_object()) {
        json& jLanes = jPattern["noteLanes"];
        laneDefsFromJson(pPattern, jLanes);
        if (jLanes.contains("sets") && jLanes["sets"].is_object())
            for (auto& [key, jSet]: jLanes["sets"].items())
                mLaneIds[key] = addLanes(lanesFromJson(jSet));
    }
    for (auto& jEvent: jPattern["events"]) {
        uint32_t nStep = jEvent[0];
        float fOffset = jEvent[1];
        float fDuration = jEvent[2];
        uint8_t nCommand = jEvent[3];
        uint8_t nValue1start = jEvent[4];
        uint8_t nValue2start = jEvent[6];
        // (notes of one pitch on one step are all kept)
        StepEvent* pEvent = pPattern->addEvent(nStep, nCommand, nValue1start, nValue2start, fDuration, fOffset, true);
        pEvent->setValue1end(jEvent[5]);
        pEvent->setValue2end(jEvent[7]);
        pEvent->setStutterSpeed(jEvent[8]);
        pEvent->setStutterVelfx(jEvent[9]);
        // Legacy format
        if (jEvent.size() == 11) {
            pEvent->setPlayChance(float(jEvent[10]) / 100);
        }
        // Extended parameters: stutter speed-ramp, play freq, stutter chance, stutter freq
        else {
            pEvent->setStutterRamp(jEvent[10]);
            pEvent->setPlayChance(float(jEvent[11]) / 100);
            pEvent->setPlayFreq(jEvent[12]);
            pEvent->setStutterChance(float(jEvent[13]) / 100);
            pEvent->setStutterFreq(jEvent[14]);
            if (jEvent.size() > 15 && nCommand == MIDI_NOTE_ON) {
                auto it = mLaneIds.find(std::to_string(jEvent[15].get<uint32_t>()));
                pEvent->setLanes(it == mLaneIds.end() ? 0 : it->second);
            }
        }
    }
    pPattern->resetSnapshots();
}

/** Describe the content of a pattern as a JSON pattern object (format: see pattern.schema.json).
    Inverse of patternFromJson(): patternFromJson(p, patternToJson(p)) leaves the content unchanged.
    @param  pPattern    Pattern to describe
    @retval json        Pattern object. "events" is always present (empty array for an empty pattern)
*/
static json patternToJson(Pattern* pPattern) {
    json jPatn;
    uint32_t nBeats = pPattern->getBeatsInPattern();
    jPatn["beats"] = nBeats;
    jPatn["steps"] = nBeats * pPattern->getStepsPerBeat();
    jPatn["scale"] = pPattern->getScale();
    jPatn["tonic"] = pPattern->getTonic();
    jPatn["refNote"] = pPattern->getRefNote();
    jPatn["zoom"] = pPattern->getZoom();
    json jCcnum = json::array();
    for (uint8_t ccnum = 0; ccnum < 128; ++ccnum)
        jCcnum.push_back(pPattern->getInterpolateCC(ccnum));
    jPatn["ccnum"] = jCcnum;
    jPatn["quantize"] = pPattern->getQuantizeNotes();
    jPatn["swingDiv"] = pPattern->getSwingDiv();
    jPatn["swing"] = pPattern->getSwingAmount();
    jPatn["humanTime"] = pPattern->getHumanTime();
    jPatn["humanVel"] = pPattern->getHumanVelo();
    jPatn["chance"] = int(pPattern->getPlayChance() * 100);
    // Loop region: only when it isn't the default (none, on)
    if (pPattern->getLoopStart() || pPattern->getLoopEnd() != pPattern->getSteps() || !pPattern->getLoopOn())
        jPatn["loop"] = {{"start", pPattern->getLoopStart()}, {"end", pPattern->getLoopEnd()}, {"on", pPattern->getLoopOn()}};
    jPatn["events"] = json::array();
    // Note lanes: the sets of the pattern's notes numbered 1.. in the order of their first use
    std::map<uint32_t, uint32_t> mLaneIds; // store id => file id
    json jSets = json::object();
    uint32_t nEvent = 0;
    while (StepEvent* pEvent = pPattern->getEventAt(nEvent++)) {
        json jEvt;
        // Event Position (step)
        jEvt.push_back(pEvent->getPosition());
        jEvt.push_back(pEvent->getOffset());
        jEvt.push_back(pEvent->getDuration());
        jEvt.push_back(pEvent->getCommand());
        jEvt.push_back(pEvent->getValue1start());
        jEvt.push_back(pEvent->getValue1end());
        jEvt.push_back(pEvent->getValue2start());
        jEvt.push_back(pEvent->getValue2end());
        jEvt.push_back(pEvent->getStutterSpeed());
        jEvt.push_back(pEvent->getStutterVelfx());
        jEvt.push_back(pEvent->getStutterRamp());
        jEvt.push_back(int(pEvent->getPlayChance() * 100));
        jEvt.push_back(pEvent->getPlayFreq());
        jEvt.push_back(int(pEvent->getStutterChance() * 100));
        jEvt.push_back(pEvent->getStutterFreq());
        const NoteLanes* pSet = pEvent->getCommand() == MIDI_NOTE_ON ? noteLanesGet(pEvent->getLanes()) : nullptr;
        if (pSet) {
            auto it = mLaneIds.find(pEvent->getLanes());
            uint32_t nFileId;
            if (it == mLaneIds.end()) {
                nFileId = mLaneIds.size() + 1;
                mLaneIds[pEvent->getLanes()] = nFileId;
                jSets[std::to_string(nFileId)] = lanesToJson(pSet);
            } else {
                nFileId = it->second;
            }
            jEvt.push_back(nFileId);
        }
        jPatn["events"].push_back(jEvt);
    }
    if (!mLaneIds.empty() || !pPattern->isLaneDefsDefault()) {
        json jLanes = laneDefsToJson(pPattern);
        jLanes["version"] = 1;
        jLanes["sets"] = jSets;
        jPatn["noteLanes"] = jLanes;
    }
    return jPatn;
}

void setPattern(uint32_t id, const char* patn_state) {
    json jPattern = json::parse(patn_state);
    lockSeq(std::chrono::microseconds(10));
    patternFromJson(g_seqMan.getPattern(id), jPattern);
    unlockSeq();
}

char* getPatternState(uint32_t id) {
    json jPattern;
    {
        PatternLock lock;
        jPattern = patternToJson(g_seqMan.getPattern(id));
    }
    std::string json_str = jPattern.dump();
    return newString(json_str);
}

bool setState(const char* state) {
    bool bLocked = false;
    try {
        json j = json::parse(state);
        g_nPhrase = 0;
        g_nSequence = 0;
        uint8_t nLowestScene = 255;

        setTempo(j.value("tempo", g_dTempo.load())); //!@todo Do we want to reset tempo to default or use previous if not in state?

        // The sequence manager is rebuilt under the lock: init() deletes the patterns, phrases and sequences the
        // process thread plays and getStateChange() walks. Only zynseq's own objects are built in it (no JACK
        // call, nothing that takes the lock itself: g_seqMan's and the *Locked functions)
        lockSeq(std::chrono::microseconds(10));
        bLocked = true;
        releaseHeldNotesLocked(true);
        g_seqMan.init();
        g_pPattern = NULL; // init() deleted the patterns
        setDefaultBpb(j.value("bpb", DEFAULT_BPB));
        //fprintf(stderr, "Default Timesig = %d\n", j.value("bpb", DEFAULT_BPB));

        if (j.contains("patns")) {
            for (auto& [key, jPattern]: j["patns"].items()) {
                uint32_t id = std::stoi(key);
                patternFromJson(g_seqMan.getPattern(id), jPattern);
            }
        }
        if (j.contains("scenes")) {
            for (uint32_t nScene = 0; nScene <j["scenes"].size(); ++nScene) {
                json jScene = j["scenes"][nScene];
                if (nScene < nLowestScene)
                    nLowestScene = nScene;
                uint32_t nPhrase = 0;
                uint8_t phrase_bpb;
                std::vector<std::array<int16_t, 6>> vFollowActions;
                for (auto& jPhrase: jScene["phrases"]) {
                    Sequence* pPhrase = g_seqMan.insertPhrase(nScene, -1);
                    if (!pPhrase)
                        continue;

                    if (jPhrase.contains("name"))
                        pPhrase->setName(jPhrase["name"]);
                    if (jPhrase.contains("mode"))
                        pPhrase->setPlayMode(jPhrase["mode"]);

                    // Set phrase time signature, fixing if needed
                    phrase_bpb = jPhrase.value("bpb", DEFAULT_BPB);
                    if (phrase_bpb <= 0)
                        phrase_bpb = DEFAULT_BPB;
                    pPhrase->setTimeSig(phrase_bpb);
                    //fprintf(stderr, "Phrase %d Timesig = %d\n", nPhrase, phrase_bpb);

                    pPhrase->setTempo(jPhrase.value("tempo", 0));
                    pPhrase->setRepeat(jPhrase.value("repeat", 1));

                    // Store the follow configuration to apply after all sequences have been created
                    std::array<int16_t, 6> followAction;
                    followAction[0] = nPhrase;
                    followAction[1] = PHRASE_CHANNEL;
                    followAction[2] = jPhrase.value("followAction", FOLLOW_ACTION_NONE);
                    followAction[3] = jPhrase.value("followParam", 0);
                    followAction[4] = jPhrase.value("playFlags", 0);
                    followAction[5] = jPhrase.value("followRepeat", 0);
                    vFollowActions.push_back(followAction);

                    uint8_t nSeq = 0;
                    for (auto& jSeq: jPhrase["sequences"]) {
                        uint32_t nTracks = jSeq["tracks"].size();
                        if (nTracks == 1) {
                            // Single track sequences are mapped by their first midi channel
                            //nSeq = jSeq["tracks"][0].value("chan", 0);
                        } else {
                            //!@todo Handle multtrack sequences
                            //fprintf(stderr, "Ignoring multitrack sequence\n");
                            //continue;
                        }
                        Sequence* pSequence = g_seqMan.getSequence(nScene, nPhrase, nSeq);
                        if (!pSequence) {
                            fprintf(stderr, "getSequence(%u, %u, %u) failed\n", nScene, nPhrase, nSeq);
                            continue;
                        }
                        pSequence->setPlayMode(jSeq.value("mode", 1));
                        pSequence->setGroup(jSeq.value("group", 0)); //!@todo Set default group to MIDI channel
                        pSequence->setName(jSeq.value("name", ""));

                        // Backward compatibility =>
                        // Older vangelis sequences used FOLLOW_ACTION_RELATIVE for endless loop.
                        // Currently, endless loop is flagged with repeat=255
                        // Sequences loop by default (repeat=255), so "repeat" may be omitted. An explicit repeat=0
                        // (disabled) is never overridden: getState() writes followAction=RELATIVE for every
                        // sequence created by insertPhrase(), including the disabled ones.
                        uint8_t nRepeat = jSeq.value("repeat", 255);
                        if (nRepeat != 0 && jSeq.value("followAction", FOLLOW_ACTION_NONE) != FOLLOW_ACTION_NONE)
                            nRepeat = 255;
                        pSequence->setRepeat(nRepeat);
                        // Store the follow configuration to apply after all sequences have been created
                        std::array<int16_t, 6> followAction;
                        followAction[0] = nPhrase;
                        followAction[1] = nSeq;
                        followAction[2] = FOLLOW_ACTION_NONE;
                        followAction[3] = jSeq.value("followParam", 0);
                        followAction[4] = jSeq.value("playFlags", 0);
                        followAction[5] = jSeq.value("followRepeat", 0);
                        vFollowActions.push_back(followAction);
                        uint32_t nTrack = 0;
                        for (auto& jTrack: jSeq["tracks"]) {
                            if (pSequence->getTracks() <= nTrack)
                                pSequence->addTrack(nTrack);
                            Track* pTrack = pSequence->getTrack(nTrack);
                            pTrack->setChannel(jTrack.value("chan", 0));
                            pTrack->setOutput(jTrack.value("output", 0));
                            pTrack->setMap(jTrack.value("map", 0));
                            for (auto& [sTime, jPatn]: jTrack["patns"].items()){
                                uint32_t nTime = std::stoi(sTime);
                                uint32_t nPatn = jPatn.get<uint32_t>();
                                g_seqMan.addPattern(pSequence, nTrack, nTime, nPatn, true);
                            }
                            ++nTrack;
                        }
                        if (jSeq.contains("timebase")) {
                            for (auto& jTbEvt: jSeq["timebase"]) {
                                pSequence->getTimebase()->addTimebaseEvent(jTbEvt["bar"], jTbEvt["tick"], jTbEvt["type"], jTbEvt["value"]);
                            }
                        }
                        ++nSeq;
                    }
                    // Set Phrase BPB after adding the patterns
                    pPhrase->setTimeSig(phrase_bpb);
                    ++nPhrase;
                }
                // Set follow actions late, after creating all sequence objects
                for (auto& followAction : vFollowActions) {
                    Sequence* pSeq = g_seqMan.getSequence(nScene, followAction[0], followAction[1]);
                    g_seqMan.setFollowAction(nScene, pSeq, followAction[2], followAction[3], followAction[4], followAction[5]);
                }
            }
        }
        // The previous state's note lane sets
        collectLanes();
        // Reset dirty flag
        g_bDirty = false;
        // Setup scene
        if (nLowestScene == 255)
            nLowestScene = 0;
        setSceneLocked(j.value("scene", nLowestScene));
        unlockSeq();
    } catch (const nlohmann::json::exception& e) {
        if (bLocked)
            unlockSeq();
        fprintf(stderr, "Failed to set zynseq state due to json handling exception: %s\n", e.what());
        reset();
        return false;
    }
    return true;
}

char* getState() {
    uint8_t nScene = getScene();
    json jState;
    jState["tempo"] = g_dTempo.load();
    jState["bpb"] = g_nDefaultBpb.load();
    jState["scene"] = nScene;
    // Iterate through patterns
    int32_t nPattern = 0;
    while ((nPattern = g_seqMan.getNextPattern(nPattern)) != -1) {
        Pattern* pPattern = g_seqMan.getPattern(nPattern);
        // Only save patterns with content
        PatternLock lock;
        if (pPattern->getEventAt(0))
            jState["patns"][std::to_string(nPattern)] = patternToJson(pPattern);
    }

    // Iterate through scenes
    for (uint32_t nScene = 0; nScene < g_seqMan.getNumScenes(); ++nScene) {
        json jScene;
        uint32_t nPhrase = 0;
        while (true) {
            Sequence* pPhrase = g_seqMan.getSequence(nScene, nPhrase, PHRASE_CHANNEL);
            if (!pPhrase) // Reached end of phrases
                break;
            json jPhrase;
            //!@todo Optimise - do not save default values
            jPhrase["name"] = pPhrase->getName().c_str();
            jPhrase["mode"] = pPhrase->getPlayMode();
            jPhrase["bpb"] = pPhrase->getTimeSig();
            jPhrase["tempo"] = pPhrase->getTempo();
            jPhrase["repeat"] = pPhrase->getRepeat();
            jPhrase["followAction"] = pPhrase->getFollowAction();
            jPhrase["followParam"] = pPhrase->getFollowParam();
            jPhrase["playFlags"] = pPhrase->getPlayFlags();
            jPhrase["followRepeat"] = pPhrase->getFollowRepeat();
            jPhrase["state"] = pPhrase->getPlayState();
            for (const auto& pSequence : pPhrase->m_aChildSequences) {
                json jSeq;
                if (pSequence) {
                    jSeq["mode"] = pSequence->getPlayMode();
                    jSeq["group"] = pSequence->getGroup();
                    jSeq["name"] = pSequence->getName().c_str();
                    jSeq["mode"] = pSequence->getPlayMode();
                    jSeq["repeat"] = pSequence->getRepeat();
                    jSeq["followAction"] = pSequence->getFollowAction();
                    jSeq["followParam"] = pSequence->getFollowParam();
                    jSeq["state"] = pSequence->getPlayState();
                    uint32_t seq_n_beats = 0;
                    uint32_t seq_n_events = 0;
                    for (size_t nTrack = 0; nTrack < pSequence->getTracks(); ++nTrack) {
                        Track* pTrack = pSequence->getTrack(nTrack);
                        if (pTrack) {
                            json jTrack;
                            jTrack["chan"] = pTrack->getChannel();
                            jTrack["output"] = pTrack->getOutput();
                            jTrack["map"] = pTrack->getMap();
                            for (uint16_t nPattern = 0; nPattern < pTrack->getPatterns(); ++nPattern) {
                                std::string sPos = std::to_string(pTrack->getPatternPositionByIndex(nPattern));
                                Pattern* pPattern   = pTrack->getPatternByIndex(nPattern);
                                uint32_t nPatternId = g_seqMan.getPatternIndex(pPattern);
                                jTrack["patns"][sPos] = nPatternId;
                                seq_n_beats += pPattern->getBeatsInPattern();
                                seq_n_events += pPattern->getEvents();
                            }
                            jSeq["tracks"].push_back(jTrack);
                        }
                    }
                    jSeq["nBeats"] = seq_n_beats;
                    jSeq["nEvents"] = seq_n_events;
                    Timebase* pTimebase = pSequence->getTimebase();
                    if (pTimebase) {
                        json jTimebase;
                        for (uint32_t nIndex = 0; nIndex < pTimebase->getEventQuant(); ++nIndex) {
                            TimebaseEvent* pEvent = pTimebase->getEvent(nIndex);
                            jTimebase["bar"] = pEvent->bar;
                            jTimebase["tick"] = pEvent->clock;
                            jTimebase["type"] = pEvent->type;
                            jTimebase["value"] = pEvent->value;
                            jSeq["timebase"].push_back(jTimebase);
                        }
                    }
                }
                jPhrase["sequences"].push_back(jSeq);
            }
            jScene["phrases"].push_back(jPhrase);
            ++nPhrase;
        }
        jState["scenes"].push_back(jScene);
    }

    std::string json_str = jState.dump();
    return newString(json_str);
}

void freeState(char* pState) {
    free(pState);
}

char* convertPattern(const char* filename) {
    // Legacy binary format
    uint32_t nVersion = 0;
    FILE* pFile;
    pFile = fopen(filename, "r");
    if (pFile == NULL)
        return nullptr;
    json jPattern;
    char sHeader[4];
    // Iterate each block within IFF file
    while (fread(sHeader, 4, 1, pFile) == 1) {
        uint32_t nBlockSize = fileRead32u(pFile);
        if (memcmp(sHeader, "vers", 4) == 0) {
            if (nBlockSize != 10) {
                fclose(pFile);
                printf("Error reading vers block from pattern file\n");
                return nullptr;
            }
            nVersion = fileRead32u(pFile);
            if (nVersion < 4 || nVersion > FILE_VERSION) {
                fclose(pFile);
                DPRINTF("Unsupported pattern file version %d. Not loading file.\n", nVersion);
                return nullptr;
            }
            // Loaded from file but not used!
            // g_nBeatsPerBar
            fileRead16u(pFile);
            fileRead16u(pFile);
            fileRead16u(pFile);
            // printf("Version:%u Beats per bar:%u\n", nVersion, g_nBeatsPerBar);
        } else if (memcmp(sHeader, "patn", 4) == 0) {
            if (nVersion > 8) {
                if (checkBlock(pFile, nBlockSize, 28))
                    continue;
            } else if (nVersion > 4) {
                if (checkBlock(pFile, nBlockSize, 10))
                    continue;
            } else {
                if (checkBlock(pFile, nBlockSize, 8))
                    continue;
            }
            uint32_t beats = fileRead32(pFile);
            uint16_t spb = fileRead16(pFile);
            jPattern["steps"] = beats * spb;
            jPattern["beats"] = beats;
            jPattern["scale"] = fileRead8u(pFile);
            jPattern["tonic"] = fileRead8u(pFile);
            if (nVersion > 4) {
                jPattern["refNote"] = fileRead8u(pFile);
                nBlockSize -= 1;
            }
            if (nVersion > 8) {
                jPattern["quantize"] = fileRead8u(pFile);
                jPattern["swingDiv"] = fileRead8u(pFile);
                jPattern["swing"] = fileReadBCD(pFile);
                jPattern["humanTime"] = fileReadBCD(pFile);
                jPattern["humanVel"] = fileReadBCD(pFile);
                jPattern["chance"] = int(100 * fileReadBCD(pFile));
                nBlockSize -= 18;
            }
            if (nVersion > 4) {
                fileRead8u(pFile);
                nBlockSize -= 1;
            }
            nBlockSize -= 8;
            // printf("Pattern:%u Beats:%u StepsPerBeat:%u Scale:%u Tonic:%u\n", nPattern, pPattern->getBeatsInPattern(nPattern), pPattern->getStepsPerBeat(),
            // pPattern->getScale(), pPattern->getTonic());
            while (nBlockSize) {
                if (nVersion > 8) {
                    if (checkBlock(pFile, nBlockSize, 21))
                        break;
                } else if (nVersion > 7) {
                    if (checkBlock(pFile, nBlockSize, 16))
                        break;
                } else {
                    if (checkBlock(pFile, nBlockSize, 14))
                        break;
                }
                json jEvent;
                jEvent.push_back(fileRead32(pFile)); // step
                if (nVersion > 8) {
                    jEvent.push_back(fileReadBCD(pFile)); // offset
                    jEvent.push_back(fileReadBCD(pFile)); // duration
                    nBlockSize -= 4;
                } else {
                    jEvent.push_back(0);
                    jEvent.push_back(float(fileRead16(pFile)) / 100 + fileRead16(pFile)); // fractional + integral (BCD)
                }
                jEvent.push_back(fileRead8u(pFile)); // command
                jEvent.push_back(fileRead8u(pFile)); // value 1 start
                jEvent.push_back(fileRead8u(pFile)); // value 2 start
                jEvent.push_back(fileRead8u(pFile)); // value 1 end
                jEvent.push_back(fileRead8u(pFile)); // value 2 end
                if (nVersion > 7) {
                    // Read legacy values
                    uint8_t stut_cnt = fileRead8u(pFile);    // Legacy stutter count
                    fileRead8u(pFile);                       // Legacy stutter duration (uint8_t stut_dur)
                    if (stut_cnt > 0) {                      // Stutter speed calculated from legacy values
                        uint16_t legacy_clocks_step = 24 * jPattern.value("beats", 4) / jPattern.value("steps", 16);  // 6 by default (96/16) => 4 steps/beat
                        jEvent.push_back(legacy_clocks_step / stut_cnt);
                    } else {
                        jEvent.push_back(0);
                    }
                    jEvent.push_back(0);                     // Stutter velocity FX
                    nBlockSize -= 2;
                } else {
                    jEvent.push_back(0);
                    jEvent.push_back(0);
                }
                jEvent.push_back(0);                         // Stutter Ramp
                if (nVersion > 8) {                          // Play chance
                    jEvent.push_back(int(100 * fileReadBCD(pFile)));
                    nBlockSize -= 1;
                } else {
                    jEvent.push_back(100);
                }
                jEvent.push_back(1);                         // Play frequency
                jEvent.push_back(100);                       // Stutter chance
                jEvent.push_back(1);                         // Stutter frequency
                fileRead8(pFile);                            // Padding
                nBlockSize -= 14;
                // printf(" Step:%u Duration:%u Command:%02X, Value1:%u..%u, Value2:%u..%u\n", nTime, nDuration, nCommand, nValue1start, nValue2end,
                // nValue2start, nValue2end);
                jPattern["events"].push_back(jEvent);
            }
        }
    }
    fclose(pFile);
    // printf("Ver: %d Loaded %lu pattern from file %s\n", nVersion, m_mPatterns.size(), filename);
    std::string json_str = jPattern.dump();
    return newString(json_str);
}

void savePatternSnapshot() {
    PatternLock lock;
    if (g_pPattern)
        g_pPattern->saveSnapshot();
}

void resetPatternSnapshots() {
    if (g_pPattern)
        g_pPattern->resetSnapshots();
}

bool undoPattern() {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bResult = g_pPattern->undo();
        unlockSeq();
        return bResult;
    }
    return false;
}

bool redoPattern() {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bResult = g_pPattern->redo();
        unlockSeq();
        return bResult;
    }
    return false;
}

bool undoPatternAll() {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bResult = g_pPattern->undoAll();
        unlockSeq();
        return bResult;
    }
    return false;
}

bool redoPatternAll() {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bResult = g_pPattern->redoAll();
        unlockSeq();
        return bResult;
    }
    return false;
}

void setPatternZoom(int16_t zoom) {
    if (g_pPattern)
        g_pPattern->setZoom(zoom);
}

int16_t getPatternZoom() {
    if (g_pPattern)
        return g_pPattern->getZoom();
    return 0;
}

// ** Direct MIDI interface **

// Schedule a MIDI message to be sent in next JACK process period
void sendMidiMsg(MIDI_MESSAGE& msg) {
    // Find first available time slot
    uint32_t tick = g_nBarStartTick + g_nTick;;
    lockSeq(std::chrono::milliseconds(1));
    g_mSchedule.map.emplace(
        tick,
        SEQ_EVENT{tick, 0, msg}
    );
    unlockSeq();
}

// Schedule a note off event after 'duration' ms
void noteOffTimer(uint8_t note, uint8_t channel, uint32_t duration) {
    std::this_thread::sleep_for(std::chrono::milliseconds(duration));
    MIDI_MESSAGE msg;
    msg.command = MIDI_NOTE_OFF | (channel & 0x0F);
    msg.value1 = note;
    msg.value2 = 0;
    sendMidiMsg(msg);
}

void playNote(uint8_t note, uint8_t velocity, uint8_t channel, uint32_t duration) {
    if (note > 127 || velocity > 127 || channel > 15 || duration > 60000)
        return;
    MIDI_MESSAGE msg;
    msg.command = MIDI_NOTE_ON | channel;
    msg.value1 = note;
    msg.value2 = velocity;
    sendMidiMsg(msg);
    if (duration) {
        std::thread noteOffThread(noteOffTimer, note, channel, duration);
        noteOffThread.detach();
    }
}

void sendMidiCommand(uint8_t status, uint8_t value1, uint8_t value2) {
    MIDI_MESSAGE msg;
    msg.command = status;
    msg.value1 = value1;
    msg.value2 = value2;
    sendMidiMsg(msg);
}

// ** Pattern management functions **

uint32_t createPattern() { return g_seqMan.createPattern(); }

void toggleMute(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Track* pTrack = g_seqMan.getSequence(scene, phrase, sequence)->getTrack(track);
    if (pTrack)
        pTrack->mute(!pTrack->isMuted());
}

bool isMuted(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Track* pTrack = g_seqMan.getSequence(scene, phrase, sequence)->getTrack(track);
    if (pTrack)
        return pTrack->isMuted();
    return false;
}

void enableMidiRecord(bool enable) { g_bMidiRecord = enable; }

bool isMidiRecord() { return g_bMidiRecord; }

void addLearnMapping(uint32_t learned_key, uint8_t automate_cc) {
    uint16_t key = learned_key & 0xffff;
    g_amCCmap[key].insert(automate_cc);
}

void clearLearnMapping() {
    g_amCCmap.clear();
}

bool isPatternEmpty(uint32_t pattern) {
    PatternLock lock;
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    return pPattern->getEventAt(0) == NULL;
}

void selectPattern(uint32_t pattern) {
    PatternLock lock; // the process callback records into the selected pattern (with its index)
    g_pPattern = g_seqMan.getPattern(pattern);
    g_nPatternId = pattern;
}

uint32_t getPatternIndex() { return g_seqMan.getPatternIndex(g_pPattern); }

uint32_t getSteps() {
    if (g_pPattern)
        return g_pPattern->getSteps();
    return 0;
}

uint32_t getPatternLength(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern)
        return pPattern->getLength();
    return 0;
}

uint8_t getNoteAtIndex(uint32_t pattern, uint32_t index) {
    PatternLock lock;
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (!pPattern || index >= pPattern->getEvents())
        return 0xff;
    StepEvent* pEvent = pPattern->getEventAt(index);
    if (pEvent->getCommand() == MIDI_NOTE_ON)
        return pEvent->getValue1start();
    return 0xff;
}

uint32_t getBeatsInPattern(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern)
        return pPattern->getBeatsInPattern();
    return 0;
}

void setBeatsInPattern(uint32_t pattern, uint32_t beats) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern) {
        lockSeq(std::chrono::microseconds(10));
        pPattern->setBeatsInPattern(beats);
        unlockSeq();
        g_seqMan.updateAllSequenceLengths();
        setPatternModified(pPattern, true, true);
        g_bDirty = true;
    }
}

static void setPatternLoopLocked(Pattern* pPattern, uint32_t start, uint32_t end, int on) {
    lockSeq(std::chrono::microseconds(10));
    uint32_t nOldStart = pPattern->getPlayStart();
    uint32_t nOldLength = pPattern->getPlayLength();
    bool bOldLooping = pPattern->isLooping();
    pPattern->setLoop(start, end);
    if (on >= 0)
        pPattern->setLoopOn(on);
    g_seqMan.updateAllSequenceLengths(); // the pattern's blocks are as long as the region
    // Playing: the global position (where the unlooped pattern is now, in sync with the transport)
    if (nOldStart != pPattern->getPlayStart() || nOldLength != pPattern->getPlayLength()
            || bOldLooping != pPattern->isLooping())
        g_seqMan.syncPatternTime(pPattern, nOldLength);
    unlockSeq();
    setPatternModified(pPattern, true, true);
    g_bDirty = true;
}

void setPatternLoop(uint32_t pattern, uint32_t start, uint32_t end) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern)
        setPatternLoopLocked(pPattern, start, end, -1);
}

uint32_t getPatternLoopStart(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    return pPattern ? pPattern->getLoopStart() : 0;
}

uint32_t getPatternLoopEnd(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    return pPattern ? pPattern->getLoopEnd() : 0;
}

void setPatternLoopOn(uint32_t pattern, bool on) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern)
        setPatternLoopLocked(pPattern, pPattern->getLoopStart(), pPattern->getLoopEnd(), on ? 1 : 0);
}

bool getPatternLoopOn(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    return pPattern ? pPattern->getLoopOn() : true;
}

uint32_t getClocksPerStep(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern)
        return pPattern->getClocksPerStep();
    return 6;
}

uint32_t getStepsPerBeat() {
    if (g_pPattern)
        return g_pPattern->getStepsPerBeat();
    return 4;
}

static void collectLanes();

void setStepsPerBeat(uint32_t steps) {
    if (g_pPattern) {
        bool bLanes;
        {
            PatternLock lock;
            bLanes = g_pPattern->hasNoteLanes();
        }
        if (bLanes && noteLanesWantCollect())
            collectLanes(); // the curves are scaled into new sets
        lockSeq(std::chrono::microseconds(10));
        g_pPattern->setStepsPerBeat(steps);
        unlockSeq();
        setPatternModified(g_pPattern, true, true);
        g_bDirty = true;
    }
}

uint32_t getSwingDiv() {
    if (g_pPattern)
        return g_pPattern->getSwingDiv();
    return 1;
}

void setSwingDiv(uint32_t div) {
    if (g_pPattern) {
        g_pPattern->setSwingDiv(div);
        // setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
}

float getSwingAmount() {
    if (g_pPattern)
        return g_pPattern->getSwingAmount();
    return 0.0;
}

void setSwingAmount(float amount) {
    if (g_pPattern) {
        g_pPattern->setSwingAmount(amount);
        // setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
}

float getHumanTime() {
    if (g_pPattern)
        return g_pPattern->getHumanTime();
    return 0.0;
}

void setHumanTime(float amount) {
    if (g_pPattern) {
        g_pPattern->setHumanTime(amount);
        // setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
}

float getHumanVelo() {
    if (g_pPattern)
        return g_pPattern->getHumanVelo();
    return 0.0;
}

void setHumanVelo(float amount) {
    if (g_pPattern) {
        g_pPattern->setHumanVelo(amount);
        // setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
}

float getPlayChance() {
    if (g_pPattern)
        return g_pPattern->getPlayChance();
    return 0.0;
}

void setPlayChance(float chance) {
    if (g_pPattern) {
        g_pPattern->setPlayChance(chance);
        // setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
}

static bool addNoteTo(uint32_t step, uint8_t note, uint8_t velocity, float duration, float offset, bool keep) {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bAdded = g_pPattern->addNote(step, note, velocity, duration, offset, keep);
        unlockSeq();
        if (bAdded) {
            setPatternModified(g_pPattern, true, false);
            g_bDirty = true;
            return true;
        }
    }
    return false;
}

bool addNote(uint32_t step, uint8_t note, uint8_t velocity, float duration, float offset) {
    return addNoteTo(step, note, velocity, duration, offset, false);
}

bool addNoteKeep(uint32_t step, uint8_t note, uint8_t velocity, float duration, float offset) {
    return addNoteTo(step, note, velocity, duration, offset, true);
}

void removeNote(uint32_t step, uint8_t note) {
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        lockSeq(std::chrono::microseconds(10));
        g_pPattern->removeNote(step, note);
        unlockSeq();
        g_bDirty = true;
    }
}

void clearNotes() {
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        lockSeq(std::chrono::microseconds(10));
        g_pPattern->clearNotes();
        unlockSeq();
        g_bDirty = true;
    }
}

int32_t getEventDataAt(uint32_t index, StepEvent* data){
    PatternLock lock;
    if (g_pPattern) {
        StepEvent* ev = g_pPattern->getEventAt(index);
        if (ev) {
            *data = *ev; // StepEvent's assignment, not memcpy
            return index;
        }
    }
    return -1;
}

int32_t getBufferEventDataAt(uint32_t index, StepEvent* data){
    if (g_pPattern) {
        StepEvent* ev = g_pPatternBuffer->getEventAt(index);
        if (ev) {
            *data = *ev; // StepEvent's assignment, not memcpy
            return index;
        }
    }
    return -1;
}

int32_t getNoteIndex(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getNoteIndex(step, note);
    return -1;
}

int32_t getNoteData(uint32_t step, uint8_t note, StepEvent* data, bool cp_buffer){
    PatternLock lock;
    if (g_pPattern) {
        if (cp_buffer)
            return g_pPatternBuffer->getNoteData(step, note, data);
        else
            return g_pPattern->getNoteData(step, note, data);
    }
    return -1;
}

int32_t setNoteData(uint32_t step, uint8_t note, StepEvent* data){
    PatternLock lock;
    if (g_pPattern) {
        int32_t i = g_pPattern->setNoteData(step, note, data);
        if (i > 0) g_bDirty = true;
        return i;
    }
    return -1;
}

// ** Note lanes (clip lanes): per-note curve sets, see notelanes.h **

uint32_t getNoteLanesId(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getNoteLanes(step, note);
    return 0;
}

bool setNoteLanesId(uint32_t step, uint8_t note, uint32_t id) {
    PatternLock lock;
    if (g_pPattern && g_pPattern->setNoteLanes(step, note, id)) {
        setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
        return true;
    }
    return false;
}

uint32_t setNoteLanesIdList(uint32_t id, uint32_t* keys, uint32_t n) {
    PatternLock lock;
    if (!g_pPattern || !noteLanesValid(id))
        return 0;
    uint32_t nChanged = 0;
    for (uint32_t i = 0; i < n; ++i)
        if (g_pPattern->setNoteLanes(keys[i] % MAX_STEPS_PATTERN, keys[i] / MAX_STEPS_PATTERN, id))
            ++nChanged;
    if (nChanged) {
        setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
    return nChanged;
}

int64_t addNoteLanesJson(const char* lanes) {
    try {
        json j = json::parse(lanes);
        NoteLanes* pSet = lanesFromJson(j);
        if (!pSet)
            return 0;
        uint32_t id = addLanes(pSet);
        return id ? int64_t(id) : -1;
    } catch (const nlohmann::json::exception& e) {
        fprintf(stderr, "zynseq: note lanes: %s\n", e.what());
        return -1;
    }
}

char* getNoteLanesJson(uint32_t id) {
    const NoteLanes* pSet = noteLanesGet(id);
    if (!pSet)
        return newString("null");
    json j = lanesToJson(pSet);
    j["id"] = id;
    return newString(j.dump());
}

float evalNoteLanes(uint32_t id, uint8_t lane, float steps, float duration) {
    const NoteLanes* pSet = noteLanesGet(id);
    return pSet ? pSet->value(lane, steps, duration) : -1.0f;
}

char* getPatternLanesJson(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    return newString(laneDefsToJson(pPattern).dump());
}

bool setPatternLanesJson(uint32_t pattern, const char* defs) {
    try {
        json j = json::parse(defs);
        PatternLock lock; // the process callback reads the selected pattern's lane sources (lane recording)
        laneDefsFromJson(g_seqMan.getPattern(pattern), j);
        g_bDirty = true;
        return true;
    } catch (const nlohmann::json::exception& e) {
        fprintf(stderr, "zynseq: note lane definitions: %s\n", e.what());
        return false;
    }
}

bool patternHasNoteLanes(uint32_t pattern) {
    PatternLock lock;
    return g_seqMan.getPattern(pattern)->hasNoteLanes();
}

void collectNoteLanes() { collectLanes(); }

uint32_t getNoteLanesCount() { return noteLanesCount(); }

uint32_t getNoteLanesRetired() { return noteLanesRetired(); }

void* getLaneRing() { return noteLanesRing(); }

void* getSeqRing() { return &g_seqRing.hdr; }

int getSeqRingInfo(uint32_t* pushed, uint32_t* dropped) {
    if (pushed)
        *pushed = __atomic_load_n(&g_seqRing.hdr.pushed, __ATOMIC_RELAXED);
    if (dropped)
        *dropped = __atomic_load_n(&g_seqRing.hdr.dropped, __ATOMIC_RELAXED);
    return zynring_has_reader(&g_seqRing.hdr);
}

int setRecordRing(void* ring) {
    zynring* pRing = (zynring*)ring;
    if (pRing && zynring_check(pRing, ZYNRING_VERSION, sizeof(zynring_midi)) != 0) {
        fprintf(stderr, "libzynseq: the step ring isn't a zynring v%u of %zu-byte MIDI records\n", ZYNRING_VERSION,
                sizeof(zynring_midi));
        return -1;
    }
    g_pRecordRingReq.store(pRing, std::memory_order_release); // the process callback attaches it
    return 0;
}

void setRecordOffset(uint8_t zmip, uint32_t frames) {
    if (frames > RECORD_OFFSET_MAX_FRAMES)
        frames = RECORD_OFFSET_MAX_FRAMES;
    g_anRecordOffset[zmip].store(frames, std::memory_order_relaxed);
}

uint32_t getRecordOffset(uint8_t zmip) { return g_anRecordOffset[zmip].load(std::memory_order_relaxed); }

void resetRecordOffsets() {
    for (auto& a : g_anRecordOffset)
        a.store(0, std::memory_order_relaxed);
}

int getRecordRingInfo(uint32_t* read, uint32_t* stale) {
    if (read)
        *read = g_nRecordRingRead.load(std::memory_order_relaxed);
    if (stale)
        *stale = g_nRecordRingStale.load(std::memory_order_relaxed);
    return g_bRecordCursorLive.load(std::memory_order_relaxed) ? 1 : 0;
}

uint32_t getLaneStaged() { return noteLanesStaged(); }

// ---- Lane recording (clip lanes B5, lanerecord.h) ----

uint32_t getPatternNoteLanesId(uint32_t pattern, uint32_t step, uint8_t note) {
    PatternLock lock;
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    return pPattern ? pPattern->getNoteLanes(step, note) : 0;
}

bool setPatternNoteLanesId(uint32_t pattern, uint32_t step, uint8_t note, uint32_t id) {
    PatternLock lock;
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern && pPattern->setNoteLanes(step, note, id)) {
        setPatternModified(pPattern, true, false);
        g_bDirty = true;
        return true;
    }
    return false;
}

void setLaneOverdub(bool enable) { laneRecordSetOverdub(enable); }

bool isLaneOverdub() { return laneRecordGetOverdub(); }

void setLaneLearn(int lane) { laneRecordSetLearn(lane); }

int getLaneLearn() { return laneRecordGetLearn(); }

void setLaneBendRanges(uint8_t member, uint8_t master) { laneRecordSetBendRanges(member, master); }

uint32_t getLaneHeld() { return laneRecordHeld(); }

void setLaneCaptureReader(bool enable) { laneCaptureSetReader(enable); }

uint32_t readLaneCapture(void* buf, uint32_t max) { return laneCaptureRead((LaneCapture*)buf, max); }

void getLaneCaptureInfo(uint32_t* pushed, uint32_t* dropped) { laneCaptureInfo(pushed, dropped); }

uint32_t getLaneFrameTime() { return g_pJackClient && !g_bJackShutdown ? jack_frame_time(g_pJackClient) : 0; }

bool pushLaneValue(uint8_t slot, uint16_t value) { return laneValuePush(getLaneFrameTime(), slot, value); }

uint32_t getNoteLanesBytes() { return noteLanesBytes(); }

int32_t getNoteStart(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getNoteStart(step, note);
    return -1;
}

uint8_t getNoteVelocity(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getNoteVelocity(step, note);
    return 0;
}

void setNoteVelocity(uint32_t step, uint8_t note, uint8_t velocity) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setNoteVelocity(step, note, velocity);
        g_bDirty = true;
    }
}

float getNoteOffset(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getNoteOffset(step, note);
    return 0.0;
}

void setNoteOffset(uint32_t step, uint8_t note, float offset) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setNoteOffset(step, note, offset);
        g_bDirty = true;
    }
}

bool addControl(uint32_t step, uint8_t control, uint8_t valueStart, uint8_t valueEnd, float duration, float offset) {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bAdded = g_pPattern->addControl(step, control, valueStart, valueEnd, duration, offset);
        unlockSeq();
        if (bAdded) {
            setPatternModified(g_pPattern, true, false);
            g_bDirty = true;
            return true;
        }
    }
    return false;
}

void removeControl(uint32_t step, uint8_t control) {
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        lockSeq(std::chrono::microseconds(10));
        g_pPattern->removeControl(step, control);
        unlockSeq();
        g_bDirty = true;
    }
}

void clearControl(uint8_t control) {
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        lockSeq(std::chrono::microseconds(10));
        g_pPattern->clearControl(control);
        unlockSeq();
        g_bDirty = true;
    }
}

int32_t getControlStart(uint32_t step, uint8_t control) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getControlStart(step, control);
    return -1;
}

float getControlDuration(uint32_t step, uint8_t control) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getControlDuration(step, control);
    return 0;
}

uint8_t getControlValue(uint32_t step, uint8_t control) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getControlValue(step, control);
    return 0;
}

uint8_t getControlValueEnd(uint32_t step, uint8_t control) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getControlValueEnd(step, control);
    return 0;
}

void setControlValue(uint32_t step, uint8_t control, uint8_t valueStart, uint8_t valueEnd) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setControlValue(step, control, valueStart, valueEnd);
        g_bDirty = true;
    }
}

float getControlOffset(uint32_t step, uint8_t control) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getControlOffset(step, control);
    return 0.0;
}

void setControlOffset(uint32_t step, uint8_t control, float offset) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setControlOffset(step, control, offset);
        g_bDirty = true;
    }
}

void setNoteStutter(uint32_t step, uint8_t note, uint8_t speed, uint8_t velfx, uint8_t ramp) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setStutter(step, note, speed, velfx, ramp);
        g_bDirty = true;
    }
}

uint8_t getNoteStutterSpeed(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getStutterSpeed(step, note);
    return 0;
}

void setNoteStutterSpeed(uint32_t step, uint8_t note, uint8_t speed) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setStutterSpeed(step, note, speed);
        g_bDirty = true;
    }
}

uint8_t getNoteStutterVelfx(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getStutterVelfx(step, note);
    return 0;
}

void setNoteStutterVelfx(uint32_t step, uint8_t note, uint8_t velfx) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setStutterVelfx(step, note, velfx);
        g_bDirty = true;
    }
}

uint8_t getNoteStutterRamp(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getStutterRamp(step, note);
    return 0;
}

void setNoteStutterRamp(uint32_t step, uint8_t note, uint8_t ramp) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setStutterRamp(step, note, ramp);
        g_bDirty = true;
    }
}

float getNotePlayChance(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getPlayChance(step, note);
    return 1.0;
}

void setNotePlayChance(uint32_t step, uint8_t note, float chance) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setPlayChance(step, note, chance);
        g_bDirty = true;
    }
}

uint8_t getNotePlayFreq(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getPlayFreq(step, note);
    return 1.0;
}

void setNotePlayFreq(uint32_t step, uint8_t note, uint8_t freq) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setPlayFreq(step, note, freq);
        g_bDirty = true;
    }
}

float getNoteStutterChance(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getStutterChance(step, note);
    return 1.0;
}

void setNoteStutterChance(uint32_t step, uint8_t note, float chance) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setStutterChance(step, note, chance);
        g_bDirty = true;
    }
}

uint8_t getNoteStutterFreq(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getStutterFreq(step, note);
    return 1.0;
}

void setNoteStutterFreq(uint32_t step, uint8_t note, uint8_t freq) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->setStutterFreq(step, note, freq);
        g_bDirty = true;
    }
}

float getNoteDuration(uint32_t step, uint8_t note) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getNoteDuration(step, note);
    return 0.0;
}

bool addProgramChange(uint32_t step, uint8_t program) {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bAdded = g_pPattern->addProgramChange(step, program);
        unlockSeq();
        if (bAdded) {
            setPatternModified(g_pPattern, true, false);
            g_bDirty = true;
            return true;
        }
    }
    return false;
}

void removeProgramChange(uint32_t step) {
    if (g_pPattern) {
        lockSeq(std::chrono::microseconds(10));
        bool bRemoved = g_pPattern->removeProgramChange(step);
        unlockSeq();
        if (bRemoved)
            return;
        setPatternModified(g_pPattern, true, false);
        g_bDirty = true;
    }
}

uint8_t getProgramChange(uint32_t step) {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getProgramChange(step);
    return 0xFF;
}

void transpose(int8_t value) {
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        lockSeq(std::chrono::microseconds(10));
        g_pPattern->transpose(value);
        unlockSeq();
        g_bDirty = true;
    }
}

void changeVelocityAll(int value) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->changeVelocityAll(value);
        g_bDirty = true;
    }
}

void changeVelocityList(float value, uint32_t* ev_key_list, uint32_t n) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->changeVelocityList(value, ev_key_list, n);
        g_bDirty = true;
    }
}

void changeDurationAll(float value) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->changeDurationAll(value);
        g_bDirty = true;
    }
}

void changeDurationList(float value, uint32_t* ev_key_list, uint32_t n) {
    PatternLock lock;
    if (g_pPattern) {
        setPatternModified(g_pPattern, true, false);
        g_pPattern->changeDurationList(value, ev_key_list, n);
        g_bDirty = true;
    }
}

void setScale(uint32_t scale) {
    if (g_pPattern) {
        if (scale != g_pPattern->getScale())
            g_bDirty = true;
        g_pPattern->setScale(scale);
    }
}

uint32_t getScale() {
    if (g_pPattern)
        return g_pPattern->getScale();
    return 0;
}

void setTonic(uint8_t tonic) {
    if (g_pPattern) {
        g_pPattern->setTonic(tonic);
        g_bDirty = true;
    }
}

uint8_t getTonic() {
    if (g_pPattern)
        return g_pPattern->getTonic();
    return 0;
}

void clearPattern(uint32_t pattern) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern) {
        setPatternModified(pPattern, true, false);
        lockSeq(std::chrono::microseconds(10));
        pPattern->clear();
        unlockSeq();
        // pPattern->resetSnapshots();
        g_bDirty = true;
    }
}

void copyPattern(uint32_t source, uint32_t destination) {
    lockSeq(std::chrono::microseconds(10));
    g_seqMan.copyPattern(source, destination);
    unlockSeq();
    g_bDirty = true;
}

void pastePatternBuffer(uint32_t pattern, int32_t dstep, float doffset, int8_t dnote, bool truncate) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern) {
        if (g_pPatternBuffer) {
            if (g_pPatternBuffer->getStepsPerBeat() != pPattern->getStepsPerBeat() && g_pPatternBuffer->hasNoteLanes()
                && noteLanesWantCollect())
                collectLanes(); // the curves are scaled into new sets
            lockSeq(std::chrono::microseconds(10));
            pPattern->pastePattern(g_pPatternBuffer, dstep, doffset, dnote, truncate);
            unlockSeq();
            g_bDirty = true;
        }
    }
}

uint32_t copyPatternBuffer(uint32_t pattern, uint32_t step1, uint32_t step2, uint8_t note1, uint8_t note2, bool cut) {
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern) {
        // Free last selection
        if (g_pPatternBuffer)
            delete g_pPatternBuffer;
        // Copy new selection to buffer
        lockSeq(std::chrono::microseconds(10));
        g_pPatternBuffer = pPattern->getPatternSelection(step1, step2, note1, note2, cut);
        unlockSeq();
        // If something was cutted ...
        uint32_t n = g_pPatternBuffer->getEvents();
        if (cut &&  n > 0)
            g_bDirty = true;
        return n;
    }
    return 0;
}

uint32_t getPatternSelectionKeys(uint32_t pattern, uint32_t* ev_keys, uint32_t limit, uint32_t step1, uint32_t step2, uint8_t note1, uint8_t note2) {
    PatternLock lock;
    Pattern* pPattern = g_seqMan.getPattern(pattern);
    if (pPattern) {
        return pPattern->getPatternSelectionKeys(ev_keys, limit, step1, step2, note1, note2);
    }
    return 0;
}

void setInputRest(uint8_t note) {
    if (note > 127)
        g_nInputRest = 0xFF;
    g_nInputRest = note;
    g_bDirty = true;
}

uint8_t getInputRest() { return g_nInputRest; }

bool isPatternModified() {
    if (g_bPatternModified) {
        g_bPatternModified = false;
        return true;
    }
    return false;
}

uint8_t getRefNote() {
    if (g_pPattern)
        return g_pPattern->getRefNote();
    return 60;
}

void setRefNote(uint8_t note) {
    if (g_pPattern)
        g_pPattern->setRefNote(note);
}

uint8_t getQuantizeNotes() {
    if (g_pPattern)
        return g_pPattern->getQuantizeNotes();
    return false;
}

void setQuantizeNotes(uint8_t qn) {
    if (g_pPattern)
        g_pPattern->setQuantizeNotes(qn);
}

void setInterpolateCC(uint8_t ccnum, bool flag) {
    if (g_pPattern)
        g_pPattern->setInterpolateCC(ccnum, flag);
}

bool getInterpolateCC(uint8_t ccnum) {
    if (g_pPattern)
        return g_pPattern->getInterpolateCC(ccnum);
    return false;
}

void setInterpolateCCDefaults() {
    if (g_pPattern)
        g_pPattern->setInterpolateCCDefaults();
}

uint32_t getLastStep() {
    PatternLock lock;
    if (g_pPattern)
        return g_pPattern->getLastStep();
    return -1;
}

uint32_t getPatternPlayhead() {
    if (g_pPattern)
        return g_pPattern->getPlayStart() + g_seqMan.getSequence(g_nScene, g_nPhrase, g_nSequence)->getPlayPosition() / g_pPattern->getClocksPerStep();
    return 0;
}

void setPatternModified(Pattern* pPattern, bool bModified, bool bModifiedTracks) {
    if (bModified && bModifiedTracks)
        g_seqMan.setPatternModified(pPattern);
    g_bPatternModified = bModified;
}

// ** Sequence management functions **

// The process thread looks the tracks' patterns up in their maps: change them under the lock
bool addPattern(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, uint32_t position, uint32_t pattern, bool force) {
    lockSeq(std::chrono::microseconds(10));
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    bool bUpdated = false;
    if (pSequence) {
        bUpdated = g_seqMan.addPattern(pSequence, track, position, pattern, force);
        g_bDirty |= bUpdated;
    }
    unlockSeq();
    return bUpdated;
}

void removePattern(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, uint32_t position) {
    lockSeq(std::chrono::microseconds(10));
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        g_seqMan.removePattern(pSequence, track, position);
        g_bDirty = true;
    }
    unlockSeq();
}

uint32_t getPattern(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, uint32_t position) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence == nullptr)
        return 0xffffffff;
    Track* pTrack = pSequence->getTrack(track);
    if (!pTrack)
        return 0xffffffff;
    Pattern* pPattern = pTrack->getPattern(position);
    if (!pPattern)
        return 0xffffffff;
    return g_seqMan.getPatternIndex(pPattern);
}

uint32_t getPatternAt(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, uint32_t position) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence == nullptr)
        return -1;
    Track* pTrack = pSequence->getTrack(track);
    if (!pTrack)
        return -1;
    Pattern* pPattern = pTrack->getPatternAt(position);
    if (!pPattern)
        return -1;
    return g_seqMan.getPatternIndex(pPattern);
}

uint8_t getSequenceMode(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getPlayMode();
    return 0;
}

void setSequenceMode(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t mode) {
    PatternLock lock; // the process thread reads the sequence's mode and repeat (and its phrase's length)
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->setPlayMode(mode);
        g_bDirty = true;
    }
}

uint8_t getPlayState(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getPlayState();
    else
        return STOPPED;
}

void setSequenceRepeat(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t repeat) {
    PatternLock lock; // the process thread reads the sequence's mode and repeat (and its phrase's length)
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->setRepeat(repeat);
        g_bDirty = true;
    }
}

uint8_t getSequenceRepeat(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        return pSequence->getRepeat();
    }
    return 0;
}

void setSequenceTempo(uint8_t scene, uint8_t phrase, uint8_t sequence, float tempo) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->setTempo(tempo);
}

float getSequenceTempo(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getTempo();
    return 0.0f;
}

void setSequenceBpb(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t bpb) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->setTimeSig(bpb);
}

uint8_t getSequenceBpb(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getTimeSig();
    return 0;
}

bool selectSequence(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    if (g_seqMan.getSequence(scene, phrase, sequence) == nullptr)
        return false;
    g_nPhrase = phrase;
    g_nSequence = sequence;
    return true;
}

bool isEmpty(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->isEmpty();
    return true;
}

// setPlayState() with the lock held
static void setPlayStateLocked(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t state) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence == nullptr)
        return;
    if (state == STARTING || state == PLAYING) {
        // If no playing sequences, set BPB to the sequence's phrase's timesig
        // This is disabled. We could want to enable it in the future, or not ;-)
        //if (g_seqMan.getPlayingSequencesCount() == 0) {
		//	setBpb(getPhraseBPB(scene, phrase));
    	//}
        transportStart(TRANSPORT_CLIENT_ZYNSEQ);
    }
    else if (!g_nPlayingSequences && state == STOPPING)
        state = STOPPED;
    g_seqMan.setPlayState(pSequence, state);
}

// The list of playing sequences is also changed by the process thread (SequenceManager::clock): change it locked
void setPlayState(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t state) {
    lockSeq(std::chrono::microseconds(10));
    setPlayStateLocked(scene, phrase, sequence, state);
    unlockSeq();
}

// togglePlayState() with the lock held
static void togglePlayStateLocked(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (!pSequence)
        return;
    if (pSequence->getRepeat() == 0) {
        g_seqMan.stopGroup(pSequence->getGroup());
        return;
    }
    uint8_t nState = pSequence->getPlayState();
    switch (nState) {
        case STOPPED:
            nState = STARTING;
            break;
        case STARTING:
            nState = STOPPED;
            break;
        case PLAYING:
            if (pSequence->isPhraseLauncher())
                nState = CHILD_STOPPING;
            else
                nState = STOPPING_SYNC;
            break;
        case STOPPING:
        case STOPPING_SYNC:
            nState = PLAYING;
            break;
        case CHILD_PLAYING:
            nState = CHILD_STOPPING;
            break;
        case CHILD_STOPPING:
            nState = STARTING;
            break;
    }
    setPlayStateLocked(scene, phrase, sequence, nState);
}

void togglePlayState(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    lockSeq(std::chrono::microseconds(10));
    togglePlayStateLocked(scene, phrase, sequence);
    unlockSeq();
}

uint32_t getSequenceState(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getState();
    return 0;
}

// getStateChange() with the lock held
static uint32_t getStateChangeLocked(uint32_t* states, uint32_t size) {
    uint32_t count = 0;
    uint8_t phrase = 0;
    while (Sequence* pPhraseSequence = g_seqMan.getSequence(g_nScene, phrase, PHRASE_CHANNEL)) {
        for (uint8_t channel = 0; channel < 32; ++channel) {
            Sequence* pSequence = pPhraseSequence->m_aChildSequences[channel];
            if (pSequence && pSequence->isModified()) {
                states[count] = (phrase << 24) | (channel << 16) | (pSequence->getState() & 0xffff);
                if (++count >= size)
                    return count;
            }
        }
        if (pPhraseSequence->isModified())
            states[count++] = (phrase << 24) | (PHRASE_CHANNEL << 16) | (pPhraseSequence->getState() & 0xffff);
        if (count >= size)
            return count;
        ++phrase;
    }
    return count;
}

// The sequences' track vectors are changed by other threads (addTrackToSequence...): walk them locked
uint32_t getStateChange(uint32_t* states, uint32_t size) {
    if (size == 0)
        return 0;
    lockSeq(std::chrono::microseconds(10));
    uint32_t count = getStateChangeLocked(states, size);
    unlockSeq();
    return count;
}

float* getProgress() {
    return g_seqMan.getProgress();
}

uint32_t getBeat() {
    return g_nBeat;
}

// stop() with the lock held
static void stopLocked() {
    g_seqMan.stop();
    g_mSchedule.map.clear();
    releaseHeldNotesLocked(false); // the notes' note-offs were in the schedule
}

void stop() {
    lockSeq(std::chrono::microseconds(10));
    stopLocked();
    unlockSeq();
}

uint32_t getSequenceElapsed(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    return pSequence ? pSequence->getElapsed() : 0;
}

uint32_t getSequencePlayPosition(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        return pSequence->getPlayPosition();
    }
    return 0;
}

void setSequencePlayPosition(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t clock) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->locate(clock);
    }
}

void setSequenceHold(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t clock) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->setHold(clock);
}

uint32_t getSequenceHold(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    return pSequence ? pSequence->getHold() : 0xFFFFFFFF;
}

void setSequenceLoop(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t start, uint32_t end) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->setLoop(start, end);
}

uint32_t getSequenceLength(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        return pSequence->getLength();
    }
    return 0;
}

void setSequenceLength(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t length) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->updateLength(length);
}

void clearSequence(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        lockSeq(std::chrono::microseconds(10));
        pSequence->clear();
        unlockSeq();
        g_bDirty = true;
    }
}

size_t getPlayingSequences() {
    return g_seqMan.getPlayingSequencesCount();
}

// ** Sequence management functions **

uint8_t getSequenceGroup(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        return pSequence->getGroup();
    }
    return 0;
}

void setSequenceGroup(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t group) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->setGroup(group);
        g_bDirty = true;
    }
}

bool hasSequenceChanged(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        lockSeq(std::chrono::microseconds(10));
        bool bModified = pSequence->isModified();
        unlockSeq();
        return bModified;
    }
    return false;
}

uint32_t addTrackToSequence(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    g_bDirty = true;
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        lockSeq(std::chrono::microseconds(10));
        uint32_t nTrack = pSequence->addTrack(track);
        unlockSeq();
        return nTrack;
    }
    return 0;
}

void removeTrackFromSequence(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        lockSeq(std::chrono::microseconds(10));
        bool bRemoved = pSequence->removeTrack(track);
        unlockSeq();
        if (!bRemoved)
           return;
    }
    pSequence->updateLength();
    g_bDirty = true;
}

void addTempoEvent(uint8_t scene, uint8_t phrase, uint8_t sequence, float tempo, uint16_t bar, uint16_t tick) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->addTempo(tempo, bar, tick);
    }
    g_bDirty = true;
}

void removeTempoEvent(uint8_t scene, uint8_t phrase, uint8_t sequence, uint16_t bar, uint16_t tick) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->removeTempo(bar, tick);
    }
    g_bDirty = true;
}

float getTempoAt(uint8_t scene, uint8_t phrase, uint8_t sequence, uint16_t bar, uint16_t tick) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        return pSequence->getTempoAt(bar, tick);
    }
    return 0.0f;
}

void addTimeSigEvent(uint8_t scene, uint8_t phrase, uint8_t sequence, uint16_t bar, uint8_t timeSig) {
    if (bar < 1)
        bar = 1;
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        pSequence->addTimeSig(timeSig, bar);
    }
    g_bDirty = true;
}

void removeTimeSigEvent(uint8_t scene, uint8_t phrase, uint8_t sequence, uint16_t bar) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->removeTimeSig(bar);
    g_bDirty = true;
}

uint8_t getTimeSigAt(uint8_t scene, uint8_t phrase, uint8_t sequence, uint16_t bar) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getTimeSigAt(bar);
    return 0;
}

uint32_t getTracksInSequence(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getTracks();
    return 0;
}

void setSequenceName(uint8_t scene, uint8_t phrase, uint8_t sequence, const char* name) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        pSequence->setName(std::string(name));
}

const char* getSequenceName(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        strncpy(g_sName, pSequence->getName().c_str(), sizeof(g_sName) - 1);
        g_sName[sizeof(g_sName) - 1] = 0;  // Ensure null termination
    } else {
        g_sName[0] = 0;
    }
    return g_sName;
}

void setSequenceFollowAction(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t action) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        g_bDirty |= g_seqMan.setFollowAction(scene, pSequence, action, pSequence->getFollowParam(), pSequence->getPlayFlags(), pSequence->getFollowRepeat());
}

uint8_t getSequenceFollowAction(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getFollowAction();
    return FOLLOW_ACTION_NONE;
}

void setSequenceFollowParam(uint8_t scene, uint8_t phrase, uint8_t sequence, int16_t param) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        g_bDirty |= g_seqMan.setFollowAction(scene, pSequence, pSequence->getFollowAction(), param, pSequence->getPlayFlags(), pSequence->getFollowRepeat());
}

int16_t getSequenceFollowParam(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getFollowParam();
    return 0;
}

void setSequencePlayFlags(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t flags) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        g_bDirty |= g_seqMan.setFollowAction(scene, pSequence, pSequence->getFollowAction(), pSequence->getFollowParam(), flags, pSequence->getFollowRepeat());
}

uint32_t getSequencePlayFlags(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getPlayFlags();
    return 0;
}

void setSequenceFollowRepeat(uint8_t scene, uint8_t phrase, uint8_t sequence, uint8_t repeat) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        g_bDirty |= g_seqMan.setFollowAction(scene, pSequence, pSequence->getFollowAction(), pSequence->getFollowParam(), pSequence->getPlayFlags(), repeat);
}

uint8_t getSequenceFollowRepeat(uint8_t scene, uint8_t phrase, uint8_t sequence) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence)
        return pSequence->getFollowRepeat();
    return 0;
}

void updateSequenceInfo() {
    g_seqMan.updateAllSequenceLengths();
}

// ** Scene management **

// setScene() with lockSeq held (the process callback: MIDI song select)
static bool setSceneLocked(uint8_t scene) {
    bool bCreated = g_seqMan.setScene(scene);
    g_nScene = scene;
    return bCreated;
}

bool setScene(uint8_t scene) {
    lockSeq(std::chrono::milliseconds(10));
    bool bCreated = setSceneLocked(scene);
    unlockSeq();
    return bCreated;
}

uint8_t getScene() {
    return g_nScene;
}

uint8_t getNumScenes() {
    return g_seqMan.getNumScenes();
}

void removeScene(uint8_t scene) {
    // As removePhrase(): deletes the scene's phrases and sequences, which the process thread may play
    lockSeq(std::chrono::microseconds(10));
    stopLocked(); //!@todo Blunt stop everything to avoid pointers to events in deleted sequences segfault!
    g_seqMan.removeScene(scene);
    unlockSeq();
}

// ** Track management **

uint32_t getPatternsInTrack(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (!pTrack)
            return 0;
        return pTrack->getPatterns();
    }
    return 0;
}

void setTrackOutput(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, uint8_t output) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (pTrack) {
            pTrack->setOutput(output);
            g_bDirty = true;
        }
    }
}

uint8_t getTrackOutput(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (pTrack) {
            return pTrack->getOutput();
        }
    }
    return 0xFF;
}

void setChannel(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, uint8_t channel) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (pTrack) {
            pTrack->setChannel(channel);
            g_bDirty = true;
        }
    }
}

uint8_t getChannel(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (pTrack) {
            return pTrack->getChannel();
        }
    }
    return 0xFF;
}

void solo(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track, bool solo) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (pTrack) {
            pTrack->solo(solo);
        }
    }
}

bool isSolo(uint8_t scene, uint8_t phrase, uint8_t sequence, uint32_t track) {
    Sequence* pSequence = g_seqMan.getSequence(scene, phrase, sequence);
    if (pSequence) {
        Track* pTrack = pSequence->getTrack(track);
        if (pTrack) {
            return pTrack->isSolo();
        }
    }
    return false;
}

// ** Transport management **/
uint8_t getTransportState() {
    return g_nTransportState;
}

void transportStart(uint8_t id) {
    if (g_nTransportState != PLAYING)
        g_nTransportState = STARTING;
    g_nTransportClients |= (1 << id);
}

void transportStop(uint8_t id) {
    if (id == 255)
        g_nTransportClients = 0;
    else {
        g_nTransportClients &= ~(1 << id);
    }
    if ((g_nTransportClients == 0) && (g_nTransportState != STOPPED))
        g_nTransportState = STOPPING;
}

void transportToggle(uint8_t id) {
    if (g_nTransportState != STOPPED)
        transportStop(id);
    else
        transportStart(id);
}

void setTempo(double tempo) {
    if (g_bExtClockLocked)
        return; // Tempo is driven by external clock
    if (tempo >= 10.0 && tempo < 500.0) {
        g_dTempo = tempo;
        updateClockTiming();
        {
            PatternLock lock; // the process thread reads it (taken already there: a sequenced tempo change)
            g_seqMan.setTempo(tempo);
        }
        updateJackPosition();
        //DPRINTF("Tempo set to: %f FramesPerClock: %u\n", g_dTempo, g_dFramesPerTick);
    }
}

double getTempo() {
    return g_dTempo;
}

void setTempoFactor(float factor) {
    if (factor < 0.1)
        factor = 0.1;
    if (factor > 4.0)
        factor = 4.0;
    g_fTempoFactor = factor;
    if (!g_bExtClockLocked)
        updateClockTiming();
}

float getTempoFactor() {
    return g_fTempoFactor;
}

void setBpb(uint8_t beats) {
    //!@todo This should happen at bar boundary
    if (beats > 0) {
        g_nBeatsPerBar = beats;
    }
}

uint8_t getBpb() {
    return g_nBeatsPerBar;
}

void setDefaultBpb(uint8_t beats) {
    if (beats > 0) {
        g_nDefaultBpb = beats;
        g_seqMan.setDefaultTimeSig(beats);
    }
}

uint8_t getDefaultBpb() { return g_nDefaultBpb; }

void setMetronomeMode(uint8_t mode) {
    if (mode >= METRO_MODE_LAST)
        return;
    g_nMetronomeMode = mode;
    if (mode >= METRO_MODE_ON)
        transportStart(TRANSPORT_CLIENT_METRO);
    else
        transportStop(TRANSPORT_CLIENT_METRO);
}

uint8_t getMetronomeMode() {
    return g_nMetronomeMode;
}

void setMetronomeVolume(float level) {
    if (level > 1.0)
        level = 1.0;
    if (level < 0.0)
        level = 0.0;
    g_fMetronomeLevel = level;
}

float getMetronomeVolume() { return g_fMetronomeLevel; }

uint8_t getExtClockPPQN() {
    return g_nExtClockPPQN;
}

void setExtClockPPQN(uint8_t ppqn) {
    //!@todo Allow pulse per bar - ppqn may be fractional
    if (ppqn > 0)
        g_nExtClockPPQN = ppqn;
    else
        g_nExtClockPPQN = 1;
    g_bExtClockReset = true;
}

#include <chrono>
#include <deque>

void tapTempo() {
    using Clock = std::chrono::steady_clock;
    static Clock::time_point lastCallTime;
    static bool hasLast = false;
    static std::deque<double> intervals; // seconds between calls
    auto now = Clock::now();

    // Timeout: reset if last call was more than 1 second ago
    if (hasLast) {
        std::chrono::duration<double> sinceLast = now - lastCallTime;
        if (sinceLast.count() > 1.0) {
            intervals.clear();
            hasLast = false;
        }
    }
    if (hasLast) {
        std::chrono::duration<double> diff = now - lastCallTime;
        double seconds = diff.count();
        if (seconds > 0.0) {
            intervals.push_back(seconds);
            if (intervals.size() > 4)
                intervals.pop_front();
        }
    }
    lastCallTime = now;
    hasLast = true;
    if (intervals.empty())
        return; // Not enough recent taps

    // Average interval
    double sum = 0.0;
    for (double s : intervals)
        sum += s;
    double averageInterval = sum / intervals.size();
    setTempo(60.0 / averageInterval);
}

void enableChannel(uint8_t channel, bool enable) {
    g_seqMan.enableChannel(channel, enable);
}

bool isChannelEnabled(uint8_t channel) {
    return g_seqMan.isChannelEnabled(channel);
}

/* Phrase management */

uint8_t getNumPhrases(uint8_t scene) {
    return g_seqMan.getNumPhrases(scene);
}

void insertPhrase(uint8_t scene, uint8_t phrase)
{
    lockSeq(std::chrono::microseconds(10));
    g_seqMan.insertPhrase(scene, phrase);
    unlockSeq();
    g_bDirty = true;
}

void duplicatePhrase(uint8_t scene, uint8_t phrase)
{
    lockSeq(std::chrono::microseconds(10));
    g_seqMan.duplicatePhrase(scene, phrase);
    unlockSeq();
    g_bDirty = true;
}

void removePhrase(uint8_t scene, uint8_t phrase) {
    lockSeq(std::chrono::microseconds(10));
    stopLocked(); //!@todo Blunt stop everything to avoid pointers to events in deleted sequences segfault!
    g_seqMan.removePhrase(scene, phrase);
    unlockSeq();
    g_bDirty = true;
}

void nudgePhrase(uint8_t scene, uint8_t phrase, bool forward) {
    lockSeq(std::chrono::microseconds(10));
    g_seqMan.nudgePhrase(scene, phrase, forward);
    unlockSeq();
    g_bDirty = true;
}

void setPhraseBPB(uint8_t scene, uint8_t phrase, uint8_t bpb) {
    lockSeq(std::chrono::microseconds(10));
    g_seqMan.setPhraseTimeSig(scene, phrase, bpb);
    unlockSeq();
    g_bDirty = true;
}

uint8_t getPhraseBPB(uint8_t scene, uint8_t phrase) {
	return g_seqMan.getPhraseTimeSig(scene, phrase);
}

#ifdef HAS_MIMALLOC
#include <mimalloc.h>       // mimalloc API, mainly to display some stats while debugging

void print_mimalloc_stats() {
    fprintf(stderr, "\n====================== ZYNSEQ MIMALLOC STATS ====================\n");
    mi_stats_print(NULL);
}

#endif
