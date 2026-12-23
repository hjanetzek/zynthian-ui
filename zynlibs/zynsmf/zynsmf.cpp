/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Standard MIDI File Library
 *
 * Library providing standard MIDI file load, save, playback and recording
 *
 * Copyright (C) 2021-2025 Brian Walton <riban@zynthian.org>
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

/*  Standard MIDI File library for Zynthian
 *   Loads a SMF and parses events
 *   Provides time information, e.g. duration of song
 */

#include "zynsmf.h"

#include <atomic>         //provides std::atomic (the recording's hand-over between the threads)
#include <cstring>         //provides strcmp, memset
#include <jack/jack.h>     //provides interface to JACK
#include <jack/midiport.h> //provides interface to JACK MIDI ports
#include <map>             //provides std::map
#include <stdio.h>         //provides printf
#include <unistd.h>        //provides usleep

#include "../zynring.h" //the router's output rings (recording)

#define DPRINTF(fmt, args...)                                                                                                                                  \
    if (g_bDebug)                                                                                                                                              \
    fprintf(stderr, fmt, ##args)

enum playState {
    STOPPED  = 0,
    STARTING = 1,
    PLAYING  = 2,
    STOPPING = 3
};

jack_client_t* g_pJackClient           = NULL;
jack_port_t* g_pMidiOutputPort         = NULL;

bool g_bDebug                          = false;
uint8_t g_nPlayState                   = STOPPED;
// The recording (startRecording, stopRecording): the events the router writes to the chains' outputs, from its
// output rings (zyncoder zmop_get_out_ring(), zynring.h: setRecordRing), frame-stamped with their source input.
// The process callback claims a reader cursor on each ring while it records (the router writes them only then: other
// readers of a ring, up to zynring.h's ZYNRING_READERS, have their own cursors), takes the events,
// less their input's recording offset (setRecordOffset), and finishes the recording (the held notes' note-offs)
std::atomic<bool> g_bRecording{false};
std::atomic<uint32_t> g_nRecordGen{0};     // startRecording counts the recordings
std::atomic<uint32_t> g_nRecordDone{0};    // the callback: the last recording it finished
static std::atomic<zynring*> g_apRecordRingReq[ZYNSMF_RECORD_RINGS]; // the rings setRecordRing() asked for
static zynring* g_apRecordRing[ZYNSMF_RECORD_RINGS];                 // the rings the callback reads (that thread)
static int g_anRecordCursor[ZYNSMF_RECORD_RINGS];                    // its cursor on each (that thread)
static bool g_bRecordActive  = false;                                // the callback records (that thread)
static uint32_t g_nRecordActiveGen = 0;                              // the recording it records
static std::atomic<uint32_t> g_anRecordOffset[RECORD_OFFSET_ZMIPS];  // an input's recording offset, frames
static std::atomic<uint32_t> g_nRecordRead{0};                       // records taken from the rings (tests)
bool g_bLoop                           = false; // True to loop at end of song
jack_nframes_t g_nSamplerate           = 44100;
uint32_t g_nMicrosecondsPerQuarterNote = 500000; // Current tempo
double g_dPlayerTicksPerFrame;                   // Current tempo
double g_dRecorderTicksPerFrame;                 // Current tempo
double g_dPosition              = 0.0;           // Position within song in ticks
uint32_t g_nRecordStartPosition = 0;             // JACK frame where the recording started (its time 0)
std::map<uint16_t, uint8_t>
    m_mHangingMidi; // Map of played (not released) notes or pitchbend indexed by 16-bit word (MIDI channel << 8) | note/controller number
bool g_aRecNotes[16][128];
int8_t g_nTranspose  = 0;     // +/- notes to transpose playback
bool g_bClearHanging = false; // True to request hanging notes are cleared in next process cycle

Smf* g_pPlayerSmf    = NULL; // Pointer to the SMF object that is attached to player
Smf* g_pRecorderSmf  = NULL; // Pointer to the SMF object that is attached to recorder
Smf* g_pSmf          = NULL; // Pointer to the SMF containing g_pEvent (current event)
Event* g_pEvent      = NULL; // Pointer to the current event

//!@todo If playback is active and the parent process closes then seg fault occurs probably because Jack continutes to try to access the object

// Silly little class to provide a vector of pointers and clean up on exit
class SmfFactory {
  public:
    SmfFactory() { DPRINTF("Initialise SMF\n"); }
    ~SmfFactory() {
        for (auto it = m_vSmf.begin(); it != m_vSmf.end(); ++it)
            delete *it;
        DPRINTF("Exit SMF\n");
    }
    std::vector<Smf*>* getVector() { return &m_vSmf; }

  private:
    std::vector<Smf*> m_vSmf;
};

// Create instance of SmfFactory on stack so that it will clean up on exit
SmfFactory g_Smf;
auto g_pvSmf = g_Smf.getVector();

/*** Private functions not exposed as external C functions (not declared in header) ***/

// return true if pointer is in list
bool isSmfValid(Smf* pSmf) {
    for (auto it = g_pvSmf->begin(); it != g_pvSmf->end(); ++it) {
        if (*it == pSmf) {
            return true;
        }
    }
    return false;
}

/*** Public functions exposed as external C functions in header ***/

Smf* addSmf() {
    Smf* pSmf = new Smf();
    g_pvSmf->push_back(pSmf);
    return pSmf;
}

void removeSmf(Smf* pSmf) {
    if (pSmf == g_pPlayerSmf)
        removePlayer();
    if (pSmf == g_pRecorderSmf)
        removeRecorder();
    if (pSmf == g_pSmf) {
        g_pSmf   = NULL;
        g_pEvent = NULL;
    }
    for (auto it = g_pvSmf->begin(); it != g_pvSmf->end(); ++it) {
        if (*it != pSmf)
            continue;
        delete *it;
        g_pvSmf->erase(it);
        return;
    }
}

size_t getSmfCount() { return g_pvSmf->size(); }

void enableDebug(bool bEnable) {
    fprintf(stderr, "libsmf setting debug mode %s\n", bEnable ? "on" : "off");
    g_bDebug = bEnable;
    for (auto it = g_pvSmf->begin(); it != g_pvSmf->end(); ++it)
        (*it)->enableDebug(bEnable);
}

bool load(Smf* pSmf, char* filename) {
    if (!isSmfValid(pSmf))
        return false;
    return pSmf->load(filename);
}

bool save(Smf* pSmf, char* filename) {
    if (!isSmfValid(pSmf))
        return false;
    return pSmf->save(filename);
}

void unload(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return;
    pSmf->unload();
}

double getDuration(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return 0.0;
    return pSmf->getDuration();
}

void setPosition(Smf* pSmf, uint32_t time) {
    if (!isSmfValid(pSmf))
        return;
    pSmf->setPosition(time);
    g_pSmf      = pSmf;
    g_pEvent    = pSmf->getEvent(false);
    g_dPosition = double(time);
}

uint32_t getTracks(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return 0;
    return pSmf->getTracks();
}

uint8_t getFormat(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return 0;
    return pSmf->getFormat();
}

uint32_t getEvents(Smf* pSmf, size_t nTrack) {
    if (!isSmfValid(pSmf))
        return 0;
    return pSmf->getEvents(nTrack);
}

void addNote(Smf* pSmf, uint32_t nTrack, uint32_t nTime, uint32_t nDuration, uint8_t nChannel, uint8_t nNote, uint8_t nVelocity) {
    if (!isSmfValid(pSmf))
        return;
    uint8_t* pData = new uint8_t[2];
    *pData         = nNote;
    *(pData + 1)   = nVelocity;
    Event* pEvent  = new Event(nTime, EVENT_TYPE_MIDI, 0x90 | (nChannel & 0x0F), 2, pData);
    pSmf->addEvent(nTrack, pEvent);
    pData        = new uint8_t[2];
    *pData       = nNote;
    *(pData + 1) = 0;
    pEvent       = new Event(nTime + nDuration, EVENT_TYPE_MIDI, 0x90 | (nChannel & 0x0F), 2, pData);
    pSmf->addEvent(nTrack, pEvent);
}

void addTempo(Smf* pSmf, uint32_t nTime, double dTempo) {
    if (!isSmfValid(pSmf))
        return;
    uint32_t nUspqn = (60000000 / dTempo);
    //!@todo Validate tempo calculation
    uint8_t* pData  = new uint8_t[3];
    *pData          = uint8_t(nUspqn >> 16);
    *(pData + 1)    = uint8_t(nUspqn >> 8);
    *(pData + 2)    = uint8_t(nUspqn & 0xFF);
    Event* pEvent   = new Event(nTime, EVENT_TYPE_META, 0x51, 3, pData);
    pSmf->addEvent(0, pEvent);
}

void setEndOfTrack(Smf* pSmf, uint32_t nTrack, uint32_t nTime) {
    if (!isSmfValid(pSmf))
        return;
    //!@todo remove existing end of track event
    Event* pEvent = new Event(nTime, EVENT_TYPE_META, 0x2F, 0, NULL);
    pSmf->addEvent(nTrack, pEvent);
}

uint16_t getTicksPerQuarterNote(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return 0;
    return pSmf->getTicksPerQuarterNote();
}

bool getEvent(Smf* pSmf, bool bAdvance) {
    if (!isSmfValid(pSmf))
        return false;
    g_pSmf   = pSmf;
    g_pEvent = pSmf->getEvent(bAdvance);
    return (g_pEvent != NULL);
}

size_t getEventTrack() {
    if (!isSmfValid(g_pSmf))
        return NO_EVENT;
    return g_pSmf->getCurrentTrack();
}

uint32_t getEventTime() {
    if (!g_pEvent)
        return NO_EVENT;
    return g_pEvent->getTime();
}

uint8_t getEventType() {
    if (!g_pEvent)
        return EVENT_TYPE_NONE;
    return g_pEvent->getType();
}

uint8_t getEventChannel() {
    if (!g_pEvent || g_pEvent->getType() != EVENT_TYPE_MIDI)
        return 0xFF;
    return g_pEvent->getSubtype() & 0x0F;
}

uint8_t getEventStatus() {
    if (!g_pEvent) // || g_pEvent->getType() != EVENT_TYPE_MIDI)
        return 0x00;
    return g_pEvent->getSubtype();
}

uint8_t getEventValue1() {
    if (!g_pEvent || g_pEvent->getType() != EVENT_TYPE_MIDI || g_pEvent->getSize() < 1)
        return 0xFF;
    return *(g_pEvent->getData());
}

uint8_t getEventValue2() {
    if (!g_pEvent || g_pEvent->getType() != EVENT_TYPE_MIDI || g_pEvent->getSize() < 2)
        return 0xFF;
    return *(g_pEvent->getData() + 1);
}

// Handle JACK samplerate change (also used to recalculate ticks per frame)
static int onJackSamplerate(jack_nframes_t nFrames, void* args) {
    if (nFrames == 0)
        return 0; // Avoid divide by zero errors - better to have wrong samplerate than crash
    g_nSamplerate = nFrames;
    //!@todo This is a nasty use of double precision floating point where we should be able to do most of this with integer maths
    if (g_pPlayerSmf)
        g_dPlayerTicksPerFrame = double(g_pPlayerSmf->getTicksPerQuarterNote()) / ((double(g_nMicrosecondsPerQuarterNote) / 1000000) * double(g_nSamplerate));
    if (g_pRecorderSmf)
        g_dRecorderTicksPerFrame =
            double(g_pRecorderSmf->getTicksPerQuarterNote()) / ((double(g_nMicrosecondsPerQuarterNote) / 1000000) * double(g_nSamplerate));
    return 0;
}

// Read a ring in slot i: claim a cursor there (none free: the slot isn't read, tried again next cycle)
static void attachRecordRing(size_t i, zynring* pRing) {
    g_anRecordCursor[i] = pRing ? zynring_claim(pRing) : -1;
    g_apRecordRing[i] = g_anRecordCursor[i] >= 0 ? pRing : nullptr;
}

// The ring in slot i: its cursor given back (the router stops writing for it)
static void detachRecordRing(size_t i) {
    if (g_apRecordRing[i])
        zynring_unclaim(g_apRecordRing[i], g_anRecordCursor[i]);
    g_apRecordRing[i] = nullptr;
    g_anRecordCursor[i] = -1;
}

// The rings the callback reads: none
static void detachRecordRings() {
    for (size_t i = 0; i < ZYNSMF_RECORD_RINGS; ++i)
        detachRecordRing(i);
}

// A recorded MIDI message (1..3 bytes) at a frame since the recording's start
static void recordEvent(uint32_t nPosition, const uint8_t* pMsg, uint8_t nMsgSize) {
    uint8_t nStatus = pMsg[0];
    uint8_t* pData;
    size_t nSize;
    switch (nStatus & 0xF0) {
    case MIDI_NOTE_OFF:
    case MIDI_NOTE_ON:
    case MIDI_POLY_PRESSURE:
    case MIDI_CONTROLLER:
    case MIDI_PITCH_BEND:
        // 3 byte messages
        if (nMsgSize < 3)
            return;
        if ((nStatus & 0xF0) == MIDI_NOTE_ON)
            g_aRecNotes[nStatus & 0x0F][pMsg[1] & 0x7F] = pMsg[2] != 0;
        else if ((nStatus & 0xF0) == MIDI_NOTE_OFF)
            g_aRecNotes[nStatus & 0x0F][pMsg[1] & 0x7F] = false;
        nSize    = 2;
        pData    = new uint8_t[nSize];
        pData[0] = pMsg[1];
        pData[1] = pMsg[2];
        break;
    case MIDI_PROGRAM_CHANGE:
    case MIDI_CHANNEL_PRESSURE:
        // 2 byte messages
        if (nMsgSize < 2)
            return;
        nSize    = 1;
        pData    = new uint8_t[nSize];
        pData[0] = pMsg[1];
        break;
    default:
        return; // system messages aren't recorded
    }
    Event* pEvent = new Event(g_dRecorderTicksPerFrame * nPosition, EVENT_TYPE_MIDI, nStatus, nSize, pData);
    g_pRecorderSmf->addEvent(nStatus & 0x0F, pEvent); // Add event to a track based on its MIDI channel
}

// The recording's part of a process cycle (nNow: its first frame). A new recording starts here: its time 0 is
// this cycle's start, the rings are attached (dropping what an earlier reader left). The records' frames are the
// router's (a cycle start + offset, the same clock), less their input's recording offset: an event the offset
// moves to before the start is clamped to it. The router may run before or after this client in a cycle (no
// JACK edge between them): what it wrote after this callback read comes in the next cycle, at its frame. Stopped
// (stopRecording): the rings' last records, the held notes' note-offs at this cycle's start, then detached
static void recordCycle(jack_nframes_t nNow) {
    bool bRecording = g_bRecording.load(std::memory_order_acquire);
    uint32_t nGen   = g_nRecordGen.load(std::memory_order_acquire);
    if (bRecording && (!g_bRecordActive || nGen != g_nRecordActiveGen)) {
        detachRecordRings();
        for (int ch = 0; ch < 16; ++ch)
            for (int note = 0; note < 128; ++note)
                g_aRecNotes[ch][note] = false;
        g_nRecordStartPosition = nNow;
        g_nRecordActiveGen     = nGen;
        g_bRecordActive        = true;
    }
    if (!g_bRecordActive)
        return;
    if (!g_pRecorderSmf) {
        detachRecordRings();
        g_bRecordActive = false;
        g_nRecordDone.store(g_nRecordActiveGen, std::memory_order_release);
        return;
    }
    // Follow setRecordRing(), also while recording
    for (size_t i = 0; i < ZYNSMF_RECORD_RINGS; ++i) {
        zynring* pReq = g_apRecordRingReq[i].load(std::memory_order_acquire);
        if (pReq == g_apRecordRing[i]) {
            // evicted by the router's watchdog (this callback didn't run for a second): live again from now
            if (pReq)
                zynring_resume(pReq, g_anRecordCursor[i]);
            continue;
        }
        detachRecordRing(i);
        attachRecordRing(i, pReq);
    }
    for (size_t i = 0; i < ZYNSMF_RECORD_RINGS; ++i) {
        zynring* pRing = g_apRecordRing[i];
        if (!pRing)
            continue;
        uint32_t nEnd = zynring_written(pRing);
        int nCursor = g_anRecordCursor[i];
        uint32_t nIdx = zynring_read_index(pRing, nCursor);
        for (; nIdx != nEnd; ++nIdx) {
            const zynring_midi* pRec = (const zynring_midi*)zynring_at(pRing, nIdx);
            g_nRecordRead.fetch_add(1, std::memory_order_relaxed);
            if (pRec->size == 0 || (pRec->zmip >= RECORD_CHAIN_RETURN_ZMIP0 &&
                                    pRec->zmip < RECORD_CHAIN_RETURN_ZMIP0 + RECORD_CHAIN_RETURN_ZMIPS))
                continue;
            int64_t nPos = int64_t(zynring_frame_offset(pRec->frame, g_nRecordStartPosition)) -
                           int64_t(g_anRecordOffset[pRec->zmip].load(std::memory_order_relaxed));
            recordEvent(nPos > 0 ? uint32_t(nPos) : 0, pRec->data, pRec->size);
        }
        zynring_release(pRing, nCursor, nEnd);
    }
    if (!bRecording) {
        // Add note-off for any currently held notes
        uint32_t nPosition = nNow - g_nRecordStartPosition;
        for (int chan = 0; chan < 16; ++chan) {
            for (int note = 0; note < 128; ++note) {
                if (g_aRecNotes[chan][note]) {
                    uint8_t msg[3] = {uint8_t(MIDI_NOTE_OFF | chan), uint8_t(note), 0};
                    recordEvent(nPosition, msg, 3);
                }
            }
        }
        detachRecordRings();
        g_bRecordActive = false;
        g_nRecordDone.store(g_nRecordActiveGen, std::memory_order_release);
    }
}

// Handle JACK process callback
static int onJackProcess(jack_nframes_t nFrames, void* notused) {
    static uint8_t nCommand;
    static uint8_t nData1;
    static uint8_t nData2;

    if (!g_pRecorderSmf && g_pMidiOutputPort == NULL)
        return 0;
    static jack_transport_state_t nPreviousTransportState = JackTransportStopped;
    static uint8_t nPreviousPlayState                     = STOPPED;
    static uint8_t nStatus;
    static jack_position_t transport_position;
    static double dBeatsPerMinute          = 120.0;

    jack_nframes_t nNow                    = jack_last_frame_time(g_pJackClient);
    jack_transport_state_t nTransportState = jack_transport_query(g_pJackClient, &transport_position);

    // Handle change of tempo: only from a timebase master (BBT valid); without one the BBT fields are undefined
    // (libjack's locate leaves them uninitialised, e.g. 6.9e-310 BPM: an endless quarter note, the song ends at once)
    bool bTempo = (transport_position.valid & JackPositionBBT) && transport_position.beats_per_minute > 0;
    if (nPreviousTransportState != nTransportState || bTempo && transport_position.beats_per_minute != dBeatsPerMinute) {
        if (bTempo) {
            dBeatsPerMinute               = transport_position.beats_per_minute;
            g_nMicrosecondsPerQuarterNote = 60000000.0 / dBeatsPerMinute;
        }
        onJackSamplerate(g_nSamplerate, 0);
    }
    // Handle change of transport state
    if (nTransportState != nPreviousTransportState) {
        if (g_nPlayState == STARTING || g_nPlayState == PLAYING) {
            if (nTransportState == JackTransportStarting)
                g_nPlayState = STARTING;
            else if (nTransportState == JackTransportRolling)
                g_nPlayState = PLAYING;
            else
                g_nPlayState = STOPPED;
        } else
            g_nPlayState = STOPPED;
        nPreviousTransportState = nTransportState;
    }

    void* pMidiBuffer; // Pointer to the memory area used by MIDI input / output ports (reused for each)

    recordCycle(nNow);

    if (g_pMidiOutputPort && (pMidiBuffer = jack_port_get_buffer(g_pMidiOutputPort, nFrames))) {
        jack_midi_clear_buffer(pMidiBuffer);
        if (!g_pPlayerSmf || g_nPlayState == STOPPED)
            return 0; // We don't have a SMF loaded or we are stopped so don't bother processing any data

        // Handle change of play state
        if (nPreviousPlayState != g_nPlayState || g_nPlayState == STOPPING) {
            DPRINTF("zysmf::onJackProcess Previous play state: %u New play state: %u\n", nPreviousPlayState, g_nPlayState);
            if (g_nPlayState == STOPPED || g_nPlayState == STOPPING) {
                g_nPlayState    = STOPPED;
                g_bClearHanging = true;
            }
        }
        if (g_nPlayState == STARTING and nTransportState == JackTransportRolling)
            g_nPlayState = PLAYING;
        nPreviousPlayState = g_nPlayState;

        if (g_nPlayState == PLAYING) {
            //!@todo Store playback position to allow pause / resume
            // Process all pending smf events
            g_dPosition += g_dPlayerTicksPerFrame * nFrames; // Ticks since start of song
            while (Event* pEvent = g_pPlayerSmf->getEvent(false)) {
                if (pEvent->getTime() > g_dPosition)
                    break;
                pEvent = g_pPlayerSmf->getEvent(true);

                if (pEvent->getType() == EVENT_TYPE_META) {
                    if (pEvent->getSubtype() == META_TYPE_TEMPO && pEvent->getInt32()) {
                        g_nMicrosecondsPerQuarterNote = pEvent->getInt32();
                        onJackSamplerate(g_nSamplerate, 0);
                    }
                    continue;
                }
                if (pEvent->getType() == EVENT_TYPE_MIDI) {
                    jack_nframes_t nOffset    = g_dPosition - nNow;
                    jack_midi_data_t* pBuffer = jack_midi_event_reserve(pMidiBuffer, nOffset, pEvent->getSize() + 1);
                    if (!pBuffer)
                        break;
                    nCommand = pEvent->getSubtype();

                    // Store note and some controller values to allow reset when stopped
                    if (pEvent->getSize() == 2) {
                        nData1 = *(pEvent->getData());
                        nData2 = *(pEvent->getData() + 1);
                        switch (nCommand & 0xF0) {
                        case MIDI_NOTE_ON:
                            nData1 += g_nTranspose;
                            if (nData1 > 127)
                                continue;
                            if (nData2 == 0) {
                                nCommand = nCommand & 0x8f;
                                m_mHangingMidi.erase(nCommand << 8 | nData1);
                            } else
                                m_mHangingMidi[(nCommand & 0x8f) << 8 | nData1] = nData2;
                            break;
                        case MIDI_NOTE_OFF:
                            nData1 += g_nTranspose;
                            if (nData1 > 127)
                                continue;
                            m_mHangingMidi.erase(nCommand << 8 | nData1);
                            break;
                        case MIDI_CONTROLLER:
                            if (nData1 < 64 || nData1 > 69)
                                break; // Only handle sustain type CC
                        case MIDI_POLY_PRESSURE:
                        case MIDI_CHANNEL_PRESSURE:
                            if (nData2 == 0)
                                m_mHangingMidi.erase(nCommand << 8 | nData1);
                            else
                                m_mHangingMidi[nCommand << 8 | nData1] = 0;
                            break;
                        case MIDI_PITCH_BEND:
                            m_mHangingMidi[nCommand << 8] = 0x40;
                            break;
                        }
                        *pBuffer       = nCommand;
                        *(pBuffer + 1) = nData1;
                        *(pBuffer + 2) = nData2;
                    } else {
                        *pBuffer = nCommand;
                        memcpy(pBuffer + 1, pEvent->getData(), pEvent->getSize());
                    }
                }
            }
            if (!g_pPlayerSmf->getEvent(false)) {
                // No more events so must be at end of song
                stopPlayback();
                if (g_bLoop)
                    startPlayback();
            }
        }
        if (g_bClearHanging) {
            // Reset any hanging events (held notes, pitchbend, sustain, etc.)
            for (auto it = m_mHangingMidi.begin(); it != m_mHangingMidi.end(); ++it) {
                jack_midi_data_t* pBuffer = jack_midi_event_reserve(pMidiBuffer, 0, 3);
                if (!pBuffer)
                    break;
                uint8_t nStatus = it->first >> 8;
                uint8_t nValue1 = it->first & 0x00FF;
                *pBuffer        = nStatus;
                *(pBuffer + 1)  = nValue1;
                *(pBuffer + 2)  = it->second;
            }
            m_mHangingMidi.clear();
            g_bClearHanging = false;
        }
    }

    return 0;
}

void removeJackClient() {
    if (g_pJackClient)
        jack_client_close(g_pJackClient);
    g_pJackClient = NULL;
    // The callback doesn't run any more: stop the router writing to the rings it read
    detachRecordRings();
    g_bRecordActive = false;
}

bool createJackClient() {
    if (!g_pJackClient) {
        // Initialise JACK client
        g_pJackClient = jack_client_open("zynsmf", JackNoStartServer, NULL);
        if (g_pJackClient && !jack_set_process_callback(g_pJackClient, onJackProcess, 0) &&
            !jack_set_sample_rate_callback(g_pJackClient, onJackSamplerate, 0) && !jack_activate(g_pJackClient)) {
            fprintf(stderr, "Started libzynsmf\n");
            return true;
        }
        removeJackClient();
        return false;
    }
    return true;
}

bool attachPlayer(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return false;
    if (!createJackClient())
        return false;
    if (!g_pMidiOutputPort)
        g_pMidiOutputPort = jack_port_register(g_pJackClient, "midi_out", JACK_DEFAULT_MIDI_TYPE, JackPortIsOutput, 0);
    if (!g_pMidiOutputPort) {
        removePlayer();
        DPRINTF("Failed to create JACK output port\n");
        return false;
    }
    DPRINTF("Created new JACK player\n");
    g_pPlayerSmf  = pSmf;
    g_nSamplerate = jack_get_sample_rate(g_pJackClient);
    onJackSamplerate(g_nSamplerate, 0); // Set g_dTicksPerFrame

    return true;
}

void removePlayer() {
    if (g_pMidiOutputPort)
        jack_port_unregister(g_pJackClient, g_pMidiOutputPort);
    g_pMidiOutputPort = NULL;
    if (!g_pRecorderSmf)
        removeJackClient();
    g_pPlayerSmf = NULL;
}

void setLoop(bool bLoop) { g_bLoop = bLoop; }

void startPlayback() {
    if (!g_pJackClient)
        return;
    g_dPosition  = 0.0;
    g_nPlayState = STARTING;
}

void stopPlayback() {
    if (g_nPlayState == STOPPED)
        return;
    g_nPlayState = STOPPING;
    if (g_pPlayerSmf)
        g_pPlayerSmf->setPosition(0);
}

uint8_t getPlayState() { return g_nPlayState; }

bool attachRecorder(Smf* pSmf) {
    if (!isSmfValid(pSmf))
        return false;
    if (g_bRecording)
        stopRecording();
    if (!createJackClient())
        return false;
    DPRINTF("Created new JACK recorder\n");
    g_pRecorderSmf = pSmf;
    g_nSamplerate  = jack_get_sample_rate(g_pJackClient);
    onJackSamplerate(g_nSamplerate, 0); // Set g_dRecorderTicksPerFrame
    return true;
}

void removeRecorder() {
    if (g_bRecording)
        stopRecording();
    g_pRecorderSmf = NULL;
    if (!g_pPlayerSmf)
        removeJackClient();
}

int setRecordRing(uint8_t nSlot, void* ring) {
    zynring* pRing = (zynring*)ring;
    if (nSlot >= ZYNSMF_RECORD_RINGS)
        return -1;
    if (pRing && zynring_check(pRing, ZYNRING_VERSION, sizeof(zynring_midi)) != 0) {
        fprintf(stderr, "libzynsmf: the output ring isn't a zynring v%u of %zu-byte MIDI records\n", ZYNRING_VERSION,
                sizeof(zynring_midi));
        return -1;
    }
    g_apRecordRingReq[nSlot].store(pRing, std::memory_order_release);
    return 0;
}

uint32_t getRecordRingRead() { return g_nRecordRead.load(std::memory_order_relaxed); }

uint32_t getRecordStartFrame() { return g_nRecordStartPosition; }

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

void startRecording() {
    if (!g_pJackClient || !g_pRecorderSmf || g_bRecording)
        return;
    jack_position_t transport_position;
    jack_transport_query(g_pJackClient, &transport_position);
    // The tempo of the timebase master; without one (BBT not valid) the current tempo
    if ((transport_position.valid & JackPositionBBT) && transport_position.beats_per_minute > 0)
        g_nMicrosecondsPerQuarterNote = 60000000.0 / transport_position.beats_per_minute;
    g_dRecorderTicksPerFrame = double(g_pRecorderSmf->getTicksPerQuarterNote()) / ((double(g_nMicrosecondsPerQuarterNote) / 1000000) * double(g_nSamplerate));
    addTempo(g_pRecorderSmf, 0, 60000000.0 / g_nMicrosecondsPerQuarterNote);
    // The process callback starts the recording in its next cycle (recordCycle)
    g_nRecordGen.fetch_add(1, std::memory_order_acq_rel);
    g_bRecording.store(true, std::memory_order_release);
}

void stopRecording() {
    if (!g_bRecording)
        return;
    uint32_t nGen = g_nRecordGen.load(std::memory_order_acquire);
    g_bRecording.store(false, std::memory_order_release);
    // The process callback takes the last records and adds the held notes' note-offs (recordCycle): wait for it,
    // so the caller can save the SMF (at most 0.5 s: a callback that doesn't run records nothing anyway)
    for (int i = 0; i < 500 && g_pJackClient && g_nRecordDone.load(std::memory_order_acquire) != nGen; ++i)
        usleep(1000);
}

bool isRecording() { return g_bRecording; }

double getTempo(Smf* pSmf, uint32_t nTime) {
    if (!isSmfValid(pSmf))
        return 120.0;
    return 60000000.0 / pSmf->getMicrosecondsPerQuarterNote(nTime);
}

void printEvents(Smf* pSmf, size_t nTrack) {
    printf("Print events for track %zu\n", nTrack);
    if (!isSmfValid(pSmf))
        return;
    setPosition(pSmf, 0);
    while (getEvent(pSmf, true)) {
        if (pSmf->getCurrentTrack() == nTrack) {
            printf("Time: %u ", getEventTime());
            switch (getEventType()) {
            case EVENT_TYPE_META:
                printf("Meta event 0x%02X\n", getEventStatus());
                break;
            case EVENT_TYPE_MIDI:
                printf("MIDI event 0x%02X 0x%02X 0x%02X\n", getEventStatus(), getEventValue1(), getEventValue2());
                break;
            default:
                printf("Other event type: 0x%02X\n", getEventType());
            }
        }
    }
}

void muteTrack(Smf* pSmf, size_t nTrack, bool bMute) {
    if (!isSmfValid(pSmf))
        return;
    pSmf->muteTrack(nTrack, bMute);
    g_bClearHanging = true;
}

bool isTrackMuted(Smf* pSmf, size_t nTrack) {
    if (!isSmfValid(pSmf))
        return false;
    return pSmf->isTrackMuted(nTrack);
}

void setTranspose(int8_t nTranspose) {
    g_bClearHanging = true;
    g_nTranspose    = nTranspose;
}

uint8_t getTranspose() { return g_nTranspose; }
