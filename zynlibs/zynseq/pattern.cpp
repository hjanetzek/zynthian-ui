/*
 * ******************************************************************
 * ZYNTHIAN PROJECT: Step Sequencer Library
 *
 * Pattern class providing a sequence of events
 *
 * Copyright (C) 2020-2026 Brian Walton <riban@zynthian.org>
 *                         Fernando Moyano <jofemodo@zynthian.org>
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

#include <cmath>
#include <cstddef>
#include <cstring>
#include <map>
#include <string>

#include "pattern.h"

/**    Pattern class methods implementation **/

Pattern::Pattern(uint32_t beats, uint32_t stepsPerBeat) : m_nBeats(beats), m_nStepsPerBeat(stepsPerBeat) {
    setStepsPerBeat(stepsPerBeat);
    resetSnapshots();
    setInterpolateCCDefaults();
    resetLaneDefs();
}

Pattern::Pattern(Pattern* pattern) { *this = *pattern; }

Pattern::~Pattern() {
    clear();
    for (StepEventVector* sev : m_vSnapshots) {
        clearStepEventVector(sev);
        delete (sev);
    }
}

// copy assignment
Pattern& Pattern::operator=(Pattern& p) {
    // Guard self assignment
    if (this == &p)
        return *this;
    clear();
    m_nBeats = p.getBeatsInPattern();
    setStepsPerBeat(p.getStepsPerBeat());
    m_nScale = p.m_nScale;
    m_nTonic = p.m_nTonic;
    m_nRefNote = p.m_nRefNote;
    m_nQuantizeNotes = p.m_nQuantizeNotes;
    m_nSwingDiv = p.m_nSwingDiv;
    m_fSwingAmount = p.m_fSwingAmount;
    m_fHumanTime = p.m_fHumanTime;
    m_fHumanVelo = p.m_fHumanVelo;
    m_fPlayChance = p.m_fPlayChance;
    m_nZoom = p.m_nZoom;
    for (int i = 0; i < NOTE_LANES; ++i)
        m_aLaneDefs[i] = p.m_aLaneDefs[i];
    m_bLanePolyPressure = p.m_bLanePolyPressure;
    m_nLaneRecordMode = p.m_nLaneRecordMode;
    m_nLoopStart = p.m_nLoopStart;
    m_nLoopEnd = p.m_nLoopEnd;
    m_bLoopOn = p.m_bLoopOn;
    // Copy flags array
    for (int i = 0; i<128; i++) m_bInterpolateCC[i] = p.m_bInterpolateCC[i];
    // Copy Events
    uint32_t i = 0;
    while (StepEvent* ev = p.getEventAt(i)) {
        addEvent(ev, true);
        i++;
    }
    resetSnapshots();
    return *this;
}

// add assignment (merge)
Pattern& Pattern::operator+=(Pattern& p) {
    pastePattern(&p, 0, 0.0, 0, true);
    return *this;
}

static uint32_t scaledLanes(uint32_t id, float fScale, std::map<uint32_t, uint32_t>& mScaled, uint32_t& nAdded);

// Paste (merge) a pattern into this
void Pattern::pastePattern(Pattern* p, int32_t dstep, float doffset, int8_t dnote, bool truncate) {
    // Add note events from argument pattern into this pattern. Ignore other events.
    uint32_t nsteps = getSteps();
    // The argument's steps per beat may differ from this pattern's: its notes keep their time and length in beats
    // (dstep and doffset count in this pattern's steps)
    float fScale = 1.0f;
    if (p->m_nStepsPerBeat && p->m_nStepsPerBeat != m_nStepsPerBeat)
        fScale = float(m_nStepsPerBeat) / p->m_nStepsPerBeat;
    std::map<uint32_t, uint32_t> mLanes; // the scaled curve sets (scaleNoteLanes)
    uint32_t nLanesAdded = 0;
    std::vector<StepEvent> vPaste;      // the notes to paste
    for (auto it = p->m_vEvents.begin(); it != p->m_vEvents.end(); ++it) {
        StepEvent* ev = *it;
        if (ev->m_nCommand != MIDI_NOTE_ON)
            continue;
        uint32_t srcpos = ev->m_nPosition;
        float srcoffset = ev->m_fOffset;
        if (fScale != 1.0f) {
            float fStart = (ev->m_nPosition + ev->m_fOffset) * fScale;
            srcpos = uint32_t(fStart + 1e-4f); // a step, not a hair before it (e.g. 3 x 4/3)
            srcoffset = fStart > srcpos ? fStart - srcpos : 0.0f;
        }
        // Calculate time offset
        int32_t pos = srcpos + dstep;
        float offset = srcoffset + doffset;
        if (offset >= 1.0) {
            pos++;
            offset -= 1.0;
        } else if (offset <= -1.0) {
            pos--;
            offset = 1.0 - offset;
        }
        // Skip notes out off step-range
        if (truncate) {
            if (pos < 0 || pos >= nsteps)
                continue;
        }
        // Circular horizontal overflow
        else {
            // Move left overflowed notes to the end of pattern
            if (pos < 0) {
                pos += nsteps;
            }
            // Move right overflowed notes to the beggining of pattern
            else if (pos >= nsteps) {
                pos -= nsteps;
            }
        }
        // Calculate note offset
        int16_t note = int16_t(ev->m_nValue1start) + dnote;
        // Skip notes out of note-range
        if (note < 0 || note > 127)
            continue;

        // The note to add to this pattern (below: it overwrites existing notes in the same position)
        StepEvent pasted_ev = *ev;
        pasted_ev.m_nPosition = pos;
        pasted_ev.m_fOffset = offset;
        pasted_ev.m_fDuration = ev->m_fDuration * fScale;
        // The note's curves keep their time in beats too
        if (fScale != 1.0f && pasted_ev.m_nLanes)
            pasted_ev.m_nLanes = scaledLanes(pasted_ev.m_nLanes, fScale, mLanes, nLanesAdded);
        pasted_ev.m_nValue1start = note;
        vPaste.push_back(pasted_ev);
    }
    // The pasted notes overwrite the notes of their step and pitch that were here; pasted notes of one pitch on one
    // step (two notes of a pitch, e.g. different lengths) are all kept
    for (auto it = m_vEvents.begin(); it != m_vEvents.end();) {
        bool bHit = false;
        if ((*it)->m_nCommand == MIDI_NOTE_ON)
            for (const StepEvent& ev : vPaste)
                if (ev.m_nPosition == (*it)->m_nPosition && ev.m_nValue1start == (*it)->m_nValue1start) {
                    bHit = true;
                    break;
                }
        if (bHit) {
            delete *it;
            it = m_vEvents.erase(it);
        } else
            ++it;
    }
    for (StepEvent& ev : vPaste)
        addEvent(&ev, true);
}

// Returns a new pattern copying note events from this pattern, in the specified step & note range
Pattern* Pattern::getPatternSelection(uint32_t step1, uint32_t step2, uint8_t note1, uint8_t note2, bool cut) {
    uint32_t nsteps = getSteps();

    // Check range of offset parameters
    if (step1 >= nsteps)
        step1 = nsteps - 1;
    if (step2 >= nsteps)
        step2 = nsteps - 1;
    if (note1 > 127)
        note1 = 127;
    if (note2 > 127)
        note2 = 127;

    // Create an empty pattern for the result. The caller must delete when not needed anymore.
    Pattern* res = new Pattern(m_nBeats, m_nStepsPerBeat);

    // Copy note events from this pattern into the result pattern. Ignore other events.
    for (auto it = m_vEvents.begin(); it != m_vEvents.end(); /*don't increment here!*/) {
        StepEvent* ev = *it;
        if (ev->m_nCommand != MIDI_NOTE_ON ||
            ev->m_nPosition < step1 || ev->m_nPosition > step2 ||
            ev->m_nValue1start < note1 || ev->m_nValue1start > note2) {
            it++;
            continue;
        }
        res->addEvent(ev, true);
        if (cut) {
            delete ev;
            it = m_vEvents.erase(it);
        } else {
            it++;
        }
    }
    return res;
}

// Get keys (step+note) of note events in a time & note range, upto the specified limit => ev_keys
// Returns the number of event indexes copied into ev_indexes.
uint32_t Pattern::getPatternSelectionKeys(uint32_t* ev_keys, uint32_t limit, uint32_t step1, uint32_t step2, uint8_t note1, uint8_t note2) {
    uint32_t nsteps = getSteps();

    // Check range of offset parameters
    if (step1 >= nsteps)
        step1 = nsteps - 1;
    if (step2 >= nsteps)
        step2 = nsteps - 1;
    if (note1 > 127)
        note1 = 127;
    if (note2 > 127)
        note2 = 127;

    // Copy indexes of note events from argument pattern into this pattern. Ignore other events.
    uint32_t i = 0;
    for (auto it = m_vEvents.begin(); it != m_vEvents.end(); it++) {
        StepEvent* ev = *it;
        if (ev->m_nCommand != MIDI_NOTE_ON ||
            ev->m_nPosition < step1 || ev->m_nPosition > step2 ||
            ev->m_nValue1start < note1 || ev->m_nValue1start > note2) {
            continue;
        }
        ev_keys[i++] = ev->m_nValue1start * MAX_STEPS_PATTERN + ev->m_nPosition;
        if (i >= limit)
            break;
    }
    return i;
}

StepEvent* Pattern::addEvent(uint32_t position, uint8_t command, uint8_t value1, uint8_t value2, float duration, float offset,
                             bool keep) {
    uint8_t nStutterSpeed = 0;
    uint8_t nStutterVelfx = 0;
    uint8_t nStutterRamp = 0;
    float fPlayChance = 1.0;
    uint8_t nPlayFreq = 1;
    float fStutterChance = 1.0;
    uint8_t nStutterFreq = 1;
    uint32_t nLanes = 0;
    // Delete overlapping events. Notes: only one at the same step (it is replaced, its settings kept); notes of
    // the same pitch at other steps may overlap (two voices; the note ids keep them apart). keep: notes of the same
    // pitch on the same step too (the data paths: load, copy, paste), only an identical one (offset, duration) goes
    bool bFirstNote = false;
    for (auto it = m_vEvents.begin(); it != m_vEvents.end(); ++it) {
        if ((*it)->getCommand() == command && (*it)->getValue1start() == value1) {
            float fEventEnd = position + duration;
            uint32_t nCheckStart = (*it)->getPosition();
            float fCheckEnd = nCheckStart + (*it)->getDuration();
            bool bOverlap = command == MIDI_NOTE_ON
                                ? nCheckStart == position && (!keep || ((*it)->getOffset() == offset && (*it)->getDuration() == duration))
                                : (nCheckStart >= position && nCheckStart < fEventEnd) || (fCheckEnd > position && fCheckEnd <= fEventEnd);
            if (bOverlap) {
                if (!bFirstNote) {
                    nStutterSpeed = (*it)->getStutterSpeed();
                    nStutterVelfx = (*it)->getStutterVelfx();
                    nStutterRamp = (*it)->getStutterRamp();
                    fPlayChance = (*it)->getPlayChance();
                    nPlayFreq = (*it)->getPlayFreq();
                    fStutterChance = (*it)->getStutterChance();
                    nStutterFreq = (*it)->getStutterFreq();
                    nLanes = (*it)->getLanes();
                    bFirstNote = true;
                }
                delete *it;
                it = m_vEvents.erase(it) - 1;
                if (it == m_vEvents.end())
                    break;
            }
        }
    }
    auto it = m_vEvents.begin();
    for (; it != m_vEvents.end(); ++it) {
        if ((*it)->getPosition() > position)
            break;
    }
    auto itInserted = m_vEvents.insert(it, new StepEvent(position, command, value1, value2, duration, offset));
    (*itInserted)->setStutter(nStutterSpeed, nStutterVelfx, nStutterRamp);
    (*itInserted)->setPlayChance(fPlayChance);
    (*itInserted)->setPlayFreq(nPlayFreq);
    (*itInserted)->setStutterChance(fStutterChance);
    (*itInserted)->setStutterFreq(nStutterFreq);
    (*itInserted)->setLanes(nLanes);
    return *itInserted;
}

StepEvent* Pattern::addEvent(StepEvent* pEvent, bool keep) {
    StepEvent* sev = addEvent(pEvent->getPosition(), pEvent->getCommand(), pEvent->getValue1start(), pEvent->getValue2start(),
                              pEvent->getDuration(), pEvent->getOffset(), keep);
    sev->setValue1end(pEvent->getValue1end());
    sev->setValue2end(pEvent->getValue2end());
    sev->setStutter(pEvent->getStutterSpeed(), pEvent->getStutterVelfx(), pEvent->getStutterRamp());
    sev->setPlayChance(pEvent->getPlayChance());
    sev->setPlayFreq(pEvent->getPlayFreq());
    sev->setStutterChance(pEvent->getStutterChance());
    sev->setStutterFreq(pEvent->getStutterFreq());
    sev->setLanes(pEvent->getLanes());
    return sev;
}

void Pattern::deleteEvent(uint32_t position, uint8_t command, uint8_t value1) {
    for (auto it = m_vEvents.begin(); it != m_vEvents.end(); ++it) {
        if ((*it)->getPosition() == position && (*it)->getCommand() == command && (*it)->getValue1start() == value1) {
            delete *it;
            m_vEvents.erase(it);
            return;
        }
    }
}

bool Pattern::addNote(uint32_t step, uint8_t note, uint8_t velocity, float duration, float offset, bool keep) {
    //!@todo Should we limit note length to size of pattern?
    if (step >= (m_nBeats * m_nStepsPerBeat) || note > 127 || velocity > 127) // || duration > (m_nBeats * m_nStepsPerBeat))
        return false;
    addEvent(step, MIDI_NOTE_ON, note, velocity, duration, offset, keep);
    return true;
}

void Pattern::removeNote(uint32_t step, uint8_t note) { deleteEvent(step, MIDI_NOTE_ON, note); }

void Pattern::clearNotes() {
    auto it = m_vEvents.begin();
    while (it != m_vEvents.end()) {
        if ((*it)->getCommand() == MIDI_NOTE_ON) {
            delete *it;
            it = m_vEvents.erase(it);
        } else {
            ++it;
        }
    }
}

int32_t Pattern::getNoteIndex(uint32_t step, uint8_t note) {
    int index;
    for (index = 0; index < m_vEvents.size(); ++index) {
        StepEvent* ev = m_vEvents[index];
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return index;
    }
    return -1;
}

int32_t Pattern::getNoteData(uint32_t step, uint8_t note, StepEvent* data) {
    int index;
    for (index = 0; index < m_vEvents.size(); ++index) {
        StepEvent* ev = m_vEvents[index];
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            *data = *ev; // StepEvent's assignment: not memcpy, it isn't trivially copyable
            return index;
        }
    }
    return -1;
}

int32_t Pattern::setNoteData(uint32_t step, uint8_t note, StepEvent* data) {
    int index;
    for (index = 0; index < m_vEvents.size(); ++index) {
        StepEvent* ev = m_vEvents[index];
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            // All but the note's place (position, offset, duration, command, note) and its lanes
            ev->m_nValue2start = data->m_nValue2start;
            ev->m_nValue1end = data->m_nValue1end;
            ev->m_nValue2end = data->m_nValue2end;
            ev->m_nStutterSpeed = data->m_nStutterSpeed;
            ev->m_nStutterVelfx = data->m_nStutterVelfx;
            ev->m_nStutterRamp = data->m_nStutterRamp;
            ev->m_nPlayFreq = data->m_nPlayFreq;
            ev->m_nStutterFreq = data->m_nStutterFreq;
            ev->m_fPlayChance = data->m_fPlayChance;
            ev->m_fStutterChance = data->m_fStutterChance;
            // The lanes id comes along only while it names a set (a copy kept by Python, e.g. to put a
            // note back after removing it): a stale id must not point the note at a reused one
            if (noteLanesValid(data->m_nLanes))
                ev->setLanes(data->m_nLanes);
            return index;
        }
    }
    return -1;
}

int32_t Pattern::getNoteStart(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() <= step && int(std::ceil(ev->getPosition() + ev->getDuration())) > step && ev->getCommand() == MIDI_NOTE_ON &&
            ev->getValue1start() == note)
            return ev->getPosition();
    return -1;
}

uint8_t Pattern::getNoteVelocity(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getValue2start();
    return 0;
}

void Pattern::setNoteVelocity(uint32_t step, uint8_t note, uint8_t velocity) {
    if (velocity > 127)
        return;
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setValue2start(velocity);
            return;
        }
}

float Pattern::getNoteDuration(uint32_t step, uint8_t note) {
    if (step >= (m_nBeats * m_nStepsPerBeat))
        return 0.0;
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() != step || ev->getCommand() != MIDI_NOTE_ON || ev->getValue1start() != note)
            continue;
        return ev->getDuration();
    }
    return 0.0;
}

float Pattern::getNoteOffset(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getOffset();
    return 0;
}

void Pattern::setNoteOffset(uint32_t step, uint8_t note, float offset) {
    if (offset < 0.0)
        offset = 0.0;
    else if (offset > 0.99)
        offset = 0.99;
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setOffset(offset);
            return;
        }
    }
}

void Pattern::setStutter(uint32_t step, uint8_t note, uint8_t speed, uint8_t velfx, uint8_t ramp) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setStutter(speed, velfx, ramp);
            return;
        }
}

uint8_t Pattern::getStutterSpeed(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            return ev->getStutterSpeed();
        }
    }
    return 0;
}

void Pattern::setStutterSpeed(uint32_t step, uint8_t note, uint8_t speed) {
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setStutterSpeed(speed);
            return;
        }
    }
}

uint8_t Pattern::getStutterVelfx(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getStutterVelfx();
    return 1;
}

void Pattern::setStutterVelfx(uint32_t step, uint8_t note, uint8_t velfx) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setStutterVelfx(velfx);
            return;
        }
}

uint8_t Pattern::getStutterRamp(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getStutterRamp();
    return 1;
}

void Pattern::setStutterRamp(uint32_t step, uint8_t note, uint8_t ramp) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setStutterRamp(ramp);
            return;
        }
}

float Pattern::getPlayChance(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getPlayChance();
    return 1.0;
}

void Pattern::setPlayChance(uint32_t step, uint8_t note, float chance) {
    if (chance > 1.0f)
        chance = 1.0f;
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setPlayChance(chance);
            return;
        }
}

uint8_t Pattern::getPlayFreq(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getPlayFreq();
    return 1.0;
}

void Pattern::setPlayFreq(uint32_t step, uint8_t note, uint8_t freq) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setPlayFreq(freq);
            return;
        }
}

float Pattern::getStutterChance(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getStutterChance();
    return 1.0;
}

void Pattern::setStutterChance(uint32_t step, uint8_t note, float chance) {
    if (chance > 1.0f)
        chance = 1.0f;
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setStutterChance(chance);
            return;
        }
}

uint8_t Pattern::getStutterFreq(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getStutterFreq();
    return 1.0;
}

void Pattern::setStutterFreq(uint32_t step, uint8_t note, uint8_t freq) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setStutterFreq(freq);
            return;
        }
}

bool Pattern::addProgramChange(uint32_t step, uint8_t program) {
    if (step >= (m_nBeats * m_nStepsPerBeat) || program > 127)
        return false;
    removeProgramChange(step); // Only one PC per step
    addEvent(step, MIDI_PROGRAM, program);
    return true;
}

bool Pattern::removeProgramChange(uint32_t step) {
    if (step >= (m_nBeats * m_nStepsPerBeat))
        return false;
    uint8_t program = getProgramChange(step);
    if (program == 0xFF)
        return false;
    deleteEvent(step, MIDI_PROGRAM, program);
    return true;
}

uint8_t Pattern::getProgramChange(uint32_t step) {
    if (step >= (m_nBeats * m_nStepsPerBeat))
        return 0xFF;
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() != step || ev->getCommand() != MIDI_PROGRAM)
            continue;
        return ev->getValue1start();
    }
    return 0xFF;
}

bool Pattern::addControl(uint32_t step, uint8_t control, uint8_t valueStart, uint8_t valueEnd, float duration, float offset) {
    if (step > (m_nBeats * m_nStepsPerBeat) || control > 127 || valueStart > 127 || valueEnd > 127 || duration > (m_nBeats * m_nStepsPerBeat))
        return false;

    if (m_bInterpolateCC[control]) stepControlEvents(control);
    StepEvent* pEvent = addEvent(step, MIDI_CONTROL, control, valueStart, duration, offset);
    pEvent->setValue2end(valueEnd);
    if (m_bInterpolateCC[control])
        joinControlEvents(control);

    return true;
}

void Pattern::removeControl(uint32_t step, uint8_t control) {
    deleteEvent(step, MIDI_CONTROL, control);
    if (m_bInterpolateCC[control])
        joinControlEvents(control);
}

void Pattern::removeControlInterval(uint32_t stepFrom, uint32_t stepTo, uint8_t control) {
    uint32_t step;
    if (stepTo >= stepFrom) {
        for (step = stepFrom; step <= stepTo; step++) {
            deleteEvent(step, MIDI_CONTROL, control);
        }
    } else {
        for (step = 0; step <= stepTo; step++) {
            deleteEvent(step, MIDI_CONTROL, control);
        }
        for (step = stepFrom; step < getSteps(); step++) {
            deleteEvent(step, MIDI_CONTROL, control);
        }
    }
}

void Pattern::clearControl(uint8_t control) {
    auto it = m_vEvents.begin();
    while (it != m_vEvents.end()) {
        if ((*it)->getCommand() == MIDI_CONTROL && (*it)->getValue1start() == control) {
            delete *it;
            it = m_vEvents.erase(it);
        } else {
            ++it;
        }
    }
}

int32_t Pattern::getControlStart(uint32_t step, uint8_t control) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() <= step && int(std::ceil(ev->getPosition() + ev->getDuration())) > step && ev->getCommand() == MIDI_CONTROL &&
            ev->getValue1start() == control)
            return ev->getPosition();
    return -1;
}

float Pattern::getControlDuration(uint32_t step, uint8_t control) {
    if (step >= (m_nBeats * m_nStepsPerBeat))
        return 0.0;
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() != step || ev->getCommand() != MIDI_CONTROL || ev->getValue1start() != control)
            continue;
        return ev->getDuration();
    }
    return 0.0;
}

float Pattern::getControlOffset(uint32_t step, uint8_t control) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_CONTROL && ev->getValue1start() == control)
            return ev->getOffset();
    return 0;
}

void Pattern::setControlOffset(uint32_t step, uint8_t control, float offset) {
    if (offset < 0.0)
        offset = 0.0;
    else if (offset > 0.99)
        offset = 0.99;
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() == step && ev->getCommand() == MIDI_CONTROL && ev->getValue1start() == control) {
            ev->setOffset(offset);
            return;
        }
    }
}

uint8_t Pattern::getControlValue(uint32_t step, uint8_t control) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_CONTROL && ev->getValue1start() == control)
            return ev->getValue2start();
    return -1;
}

uint8_t Pattern::getControlValueEnd(uint32_t step, uint8_t control) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_CONTROL && ev->getValue1start() == control)
            return ev->getValue2end();
    return 0xff;
}

void Pattern::setControlValue(uint32_t step, uint8_t control, uint8_t valueStart, uint8_t valueEnd) {
    if (valueStart > 127 || valueEnd > 127)
        return;
    auto it = m_vEvents.begin();
    for (; it != m_vEvents.end(); ++it) {
        if ((*it)->getCommand() == MIDI_CONTROL && (*it)->getValue1start() == control) {
            if ((*it)->getPosition() == step) {
                (*it)->setValue2start(valueStart);
                (*it)->setValue2end(valueEnd);
                if (m_bInterpolateCC[control]) joinControlEvents(control);
                    break;
            }
        }
    }
}

void Pattern::joinControlEvents(uint8_t control) {
    StepEvent* pFirst = nullptr;
    StepEvent* pPrev = nullptr;
    for (StepEvent* pEvent : m_vEvents) {
        if (pEvent->getCommand() != MIDI_CONTROL || pEvent->getValue1start() != control)
            continue;
        if (pPrev) {
            pPrev->setValue2end(pEvent->getValue2start());
            pPrev->setDuration(pEvent->getPosition() - pPrev->getPosition());
        } else {
            pFirst = pEvent;
        }
        pPrev = pEvent;
    }
    if (!pFirst)
        return;
    if (pFirst == pPrev) {
        pFirst->setValue2end(pFirst->getValue2start());
        pFirst->setDuration(1);
        return;
    }
    pPrev->setValue2end(pFirst->getValue2start());
    pPrev->setDuration(getSteps() - pPrev->getPosition() + pFirst->getPosition());
}

void Pattern::stepControlEvents(uint8_t control) {
    auto it = m_vEvents.begin();
    for (; it != m_vEvents.end(); ++it) {
        if ((*it)->getCommand() == MIDI_CONTROL && (*it)->getValue1start() == control) {
            (*it)->setValue2end((*it)->getValue2start());
            (*it)->setDuration(1);
            //fprintf(stderr, "Step CC%u values => Pos=%u, Duration=%u, Start=%u, End=%u\n", control, (*it)->getPosition(), 1, (*it)->getValue2start(), (*it)->getValue2end());
        }
    }
}

uint32_t Pattern::getSteps() { return (m_nBeats * m_nStepsPerBeat); }

uint32_t Pattern::getLength() { return m_nBeats * PPQN_INTERNAL; }

uint32_t Pattern::getClocksPerStep() {
    if (m_nStepsPerBeat > PPQN_INTERNAL || m_nStepsPerBeat == 0)
        return 1;
    return PPQN_INTERNAL / m_nStepsPerBeat;
}

bool Pattern::setStepsPerBeat(uint32_t value) {
    float fScale = 1.0;
    if (m_nStepsPerBeat == 0 || m_nStepsPerBeat > PPQN_INTERNAL)
        m_nStepsPerBeat = 4;
    else
        fScale = float(value) / m_nStepsPerBeat;

    switch (value) {
    case 1:
    case 2:
    case 3:
    case 4:
    case 6:
    case 8:
    case 12:
    case 24:
        m_nStepsPerBeat = value;
        break;
    default:
        return false;
    }
    // Move events
    for (StepEvent* ev : m_vEvents) {
        ev->setPosition(ev->getPosition() * fScale);
        ev->setDuration(ev->getDuration() * fScale);
    }
    // The loop region keeps its time in beats
    m_nLoopStart = uint32_t(m_nLoopStart * fScale + 0.5f);
    m_nLoopEnd = uint32_t(m_nLoopEnd * fScale + 0.5f);
    clampLoop();
    // The curves keep their time in beats too
    if (fScale != 1.0f)
        scaleNoteLanes(fScale);
    return true;
}

uint32_t Pattern::getStepsPerBeat() { return m_nStepsPerBeat; }

void Pattern::setBeatsInPattern(uint32_t beats) {
    if (beats > 0)
        m_nBeats = beats;

    // Remove steps if shrinking
    size_t nIndex = 0;
    for (; nIndex < m_vEvents.size(); ++nIndex)
        if (m_vEvents[nIndex]->getPosition() >= (m_nBeats * m_nStepsPerBeat))
            break;
    m_vEvents.resize(nIndex);
    clampLoop();
}

void Pattern::clampLoop() {
    uint32_t nSteps = getSteps();
    if (m_nLoopEnd >= nSteps)
        m_nLoopEnd = 0;
    if (m_nLoopStart >= (m_nLoopEnd ? m_nLoopEnd : nSteps)) {
        m_nLoopStart = 0;
        m_nLoopEnd = 0;
    }
}

void Pattern::setLoop(uint32_t start, uint32_t end) {
    if (end <= start) {
        m_nLoopStart = 0;
        m_nLoopEnd = 0;
        return;
    }
    m_nLoopStart = start;
    m_nLoopEnd = end;
    clampLoop();
}

void Pattern::setLoopOn(bool on) { m_bLoopOn = on; }

uint32_t Pattern::getLoopStart() { return m_nLoopStart; }

uint32_t Pattern::getLoopEnd() { return m_nLoopEnd ? m_nLoopEnd : getSteps(); }

bool Pattern::getLoopOn() { return m_bLoopOn; }

bool Pattern::isLooping() { return m_bLoopOn && (m_nLoopStart > 0 || (m_nLoopEnd && m_nLoopEnd < getSteps())); }

uint32_t Pattern::getPlayStart() { return isLooping() ? m_nLoopStart : 0; }

uint32_t Pattern::getPlayEnd() { return isLooping() ? getLoopEnd() : getSteps(); }

uint32_t Pattern::getPlaySteps() { return getPlayEnd() - getPlayStart(); }

uint32_t Pattern::getPlayLength() { return isLooping() ? getPlaySteps() * getClocksPerStep() : getLength(); }

uint32_t Pattern::getBeatsInPattern() { return m_nBeats; }

void Pattern::setScale(uint8_t scale) { m_nScale = scale; }

uint8_t Pattern::getScale() { return m_nScale; }

void Pattern::setTonic(uint8_t tonic) { m_nTonic = tonic; }

uint8_t Pattern::getTonic() { return m_nTonic; }

void Pattern::setSwingDiv(uint32_t div) { m_nSwingDiv = div; }

uint32_t Pattern::getSwingDiv() { return m_nSwingDiv; }

void Pattern::setSwingAmount(float amount) { m_fSwingAmount = amount; }

float Pattern::getSwingAmount() { return m_fSwingAmount; }

void Pattern::setHumanTime(float amount) { m_fHumanTime = amount; }

float Pattern::getHumanTime() { return m_fHumanTime; }

void Pattern::setHumanVelo(float amount) { m_fHumanVelo = amount; }

float Pattern::getHumanVelo() { return m_fHumanVelo; }

void Pattern::setPlayChance(float chance) { m_fPlayChance = clampChance(chance); }

float Pattern::getPlayChance() { return m_fPlayChance; }

void Pattern::transpose(int value) {
    // Check if any notes will be transposed out of MIDI note range (0..127)
    for (StepEvent* ev : m_vEvents) {
        if (ev->getCommand() != MIDI_NOTE_ON)
            continue;
        int note = ev->getValue1start() + value;
        if (note > 127 || note < 0)
            return;
    }

    for (auto it = m_vEvents.begin(); it != m_vEvents.end(); ++it) {
        if ((*it)->getCommand() != MIDI_NOTE_ON)
            continue;
        int note = (*it)->getValue1start() + value;
        if (note > 127 || note < 0) {
            // Delete notes that have been pushed out of range
            //!@todo Should we squash notes that are out of range back in at ends? I don't think so.
            delete (*it);
            m_vEvents.erase(it);
        } else {
            (*it)->setValue1start(note);
            (*it)->setValue1end(note);
        }
    }
}

void Pattern::changeVelocityAll(int value) {
    for (StepEvent* ev : m_vEvents) {
        if (ev->getCommand() != MIDI_NOTE_ON)
            continue;
        int vel = ev->getValue2start() + value;
        if (vel > 127)
            vel = 127;
        if (vel < 1)
            vel = 1;
        ev->setValue2start(vel);
    }
}

void Pattern::changeVelocityList(float value, uint32_t* ev_key_list, uint32_t n) {
    for (uint32_t j = 0; j < n; ++j) {
        uint8_t num = ev_key_list[j] / MAX_STEPS_PATTERN;
        uint32_t step = ev_key_list[j] % MAX_STEPS_PATTERN;
        int32_t index = getNoteIndex(step, num);
        if (index >= 0) {
            StepEvent* ev = m_vEvents[index];
            if (ev->getCommand() != MIDI_NOTE_ON)
                continue;
            int vel = ev->getValue2start() + value;
            if (vel > 127)
                vel = 127;
            if (vel < 1)
                vel = 1;
            ev->setValue2start(vel);
        }
    }
}

void Pattern::changeDurationAll(float value) {
    for (StepEvent* ev : m_vEvents) {
        if (ev->getCommand() != MIDI_NOTE_ON)
            continue;
        float duration = ev->getDuration() + value;
        if (duration < 0.1) //!@todo How short should we allow duration change?
            duration = 0.1;
        ev->setDuration(duration);
    }
}

void Pattern::changeDurationList(float value, uint32_t* ev_key_list, uint32_t n) {
    for (uint32_t j = 0; j < n; ++j) {
        uint8_t num = ev_key_list[j] / MAX_STEPS_PATTERN;
        uint32_t step = ev_key_list[j] % MAX_STEPS_PATTERN;
        int32_t index = getNoteIndex(step, num);
        if (index >= 0) {
            StepEvent* ev = m_vEvents[index];
            if (ev->getCommand() != MIDI_NOTE_ON)
                continue;
            float duration = ev->getDuration() + value;
            if (duration < 0.1) //!@todo How short should we allow duration change?
                duration = 0.1;
            ev->setDuration(duration);
        }
    }
}

void Pattern::clear() { clearStepEventVector(&m_vEvents); }

StepEvent* Pattern::getEventAt(uint32_t index) {
    if (index < 0 || index >= m_vEvents.size())
        return NULL;
    return m_vEvents[index];
}

int Pattern::getFirstEventAtStep(uint32_t step) {
    int index;
    for (index = 0; index < m_vEvents.size(); ++index) {
        if (m_vEvents[index]->getPosition() == step)
            return index;
    }
    return -1;
}

size_t Pattern::getEvents() { return m_vEvents.size(); }

uint8_t Pattern::getRefNote() { return m_nRefNote; }

void Pattern::setRefNote(uint8_t note) {
    if (note < 128)
        m_nRefNote = note;
}

uint8_t Pattern::getQuantizeNotes() { return m_nQuantizeNotes; }

void Pattern::setQuantizeNotes(uint8_t qn) { m_nQuantizeNotes = qn; }

bool Pattern::getInterpolateCC(uint8_t ccnum) { return m_bInterpolateCC[ccnum]; }

void Pattern::setInterpolateCC(uint8_t ccnum, bool flag) {
    m_bInterpolateCC[ccnum] = flag;
    if (flag)
        joinControlEvents(ccnum);
    else
        stepControlEvents(ccnum);
}

void Pattern::setInterpolateCCDefaults() {
    int ccnum;
    for (ccnum=0; ccnum<128; ccnum++)
        m_bInterpolateCC[ccnum] = true;
    m_bInterpolateCC[64] = false;
    m_bInterpolateCC[66] = false;
    m_bInterpolateCC[67] = false;
    m_bInterpolateCC[69] = false;
    for (ccnum=0; ccnum<128; ccnum++) {
        if (m_bInterpolateCC[ccnum])
            joinControlEvents(ccnum);
        else
            stepControlEvents(ccnum);
    }
}

int32_t Pattern::getLastStep() {
    if (m_vEvents.size() == 0)
        return -1;
    int32_t nStep = 0;
    for (StepEvent* ev : m_vEvents) {
        if (ev->getPosition() > nStep)
            nStep = ev->getPosition();
    }
    return nStep;
}

// Note lanes

uint32_t Pattern::getNoteLanes(uint32_t step, uint8_t note) {
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note)
            return ev->getLanes();
    return 0;
}

bool Pattern::setNoteLanes(uint32_t step, uint8_t note, uint32_t id) {
    if (!noteLanesValid(id))
        return false;
    for (StepEvent* ev : m_vEvents)
        if (ev->getPosition() == step && ev->getCommand() == MIDI_NOTE_ON && ev->getValue1start() == note) {
            ev->setLanes(id);
            return true;
        }
    return false;
}

void Pattern::markLanes(std::vector<bool>& marks) {
    for (StepEvent* ev : m_vEvents)
        if (ev->m_nLanes && ev->m_nLanes < marks.size())
            marks[ev->m_nLanes] = true;
    for (StepEventVector* sev : m_vSnapshots)
        for (StepEvent* ev : *sev)
            if (ev->m_nLanes && ev->m_nLanes < marks.size())
                marks[ev->m_nLanes] = true;
}

// The id of set id with its step-based positions scaled by fScale, once per id (mScaled: old id -> new id, the old
// one if nothing to scale or refused); nAdded counts the new sets
static uint32_t scaledLanes(uint32_t id, float fScale, std::map<uint32_t, uint32_t>& mScaled, uint32_t& nAdded) {
    auto it = mScaled.find(id);
    if (it == mScaled.end()) {
        uint32_t newId = id;
        const NoteLanes* pSet = noteLanesGet(id);
        if (NoteLanes* pScaled = pSet ? noteLanesScaled(*pSet, fScale) : nullptr) {
            newId = noteLanesAdd(pScaled);
            if (newId)
                ++nAdded;
            else
                newId = id; // refused: the curves stay, at the old speed
        }
        it = mScaled.emplace(id, newId).first;
    }
    return it->second;
}

uint32_t Pattern::scaleNoteLanes(float fScale) {
    std::map<uint32_t, uint32_t> mScaled;
    uint32_t nAdded = 0;
    for (StepEvent* ev : m_vEvents)
        if (ev->m_nLanes)
            ev->m_nLanes = scaledLanes(ev->m_nLanes, fScale, mScaled, nAdded);
    return nAdded;
}

bool Pattern::hasNoteLanes() {
    for (StepEvent* ev : m_vEvents)
        if (ev->m_nLanes && ev->getCommand() == MIDI_NOTE_ON)
            return true;
    return false;
}

void Pattern::resetLaneDefs() {
    for (int i = 0; i < NOTE_LANES; ++i) {
        m_aLaneDefs[i].name = i == 0 ? "Pressure" : "Lane " + std::to_string(i + 1);
        m_aLaneDefs[i].bipolar = false;
        m_aLaneDefs[i].rest = 0;
        m_aLaneDefs[i].range = 0;
        m_aLaneDefs[i].source = NoteLaneSource();
    }
    m_bLanePolyPressure = true;
    m_nLaneRecordMode = NOTE_LANE_RECORD_NEWEST;
}

bool Pattern::isLaneDefsDefault() {
    if (!m_bLanePolyPressure || m_nLaneRecordMode != NOTE_LANE_RECORD_NEWEST)
        return false;
    for (int i = 0; i < NOTE_LANES; ++i) {
        std::string name = i == 0 ? "Pressure" : "Lane " + std::to_string(i + 1);
        if (m_aLaneDefs[i].name != name || m_aLaneDefs[i].bipolar || m_aLaneDefs[i].rest != 0 || m_aLaneDefs[i].range
            || !(m_aLaneDefs[i].source == NoteLaneSource()))
            return false;
    }
    return true;
}

// Pattern Snapshots => Undo/Redo

void Pattern::clearStepEventVector(StepEventVector* sev) {
    if (sev && sev->size() > 0) {
        for (StepEvent* ev : *sev)
            delete ev;
        sev->clear();
    }
}

bool Pattern::restoreSnapshot(StepEventVector* sev) {
    if (sev) {
        clear();
        for (StepEvent* ev : *sev) {
            m_vEvents.push_back(new StepEvent(ev));
        }
        return true;
    }
    return false;
}

void Pattern::resetSnapshots() {
    // Destroy events
    for (StepEventVector* sev : m_vSnapshots) {
        clearStepEventVector(sev);
        delete (sev);
    }
    m_vSnapshots.clear();
    // m_vSnapshotPos = m_vSnapshots.end();
    saveSnapshot();
}

void Pattern::saveSnapshot() {
    // Delete snapshots from the current position, truncating the history
    if (m_vSnapshotPos < m_vSnapshots.end()) {
        for (auto it = m_vSnapshotPos + 1; it < m_vSnapshots.end(); it++) {
            clearStepEventVector(*it);
            delete (*it);
        }
        m_vSnapshots.erase(m_vSnapshotPos + 1, m_vSnapshots.end());
    }
    // Push snapshot at the end of the truncated history
    StepEventVector* ss = new StepEventVector();
    for (StepEvent* ev : m_vEvents) {
        ss->push_back(new StepEvent(ev));
    }
    m_vSnapshots.push_back(ss);
    m_vSnapshotPos = m_vSnapshots.end() - 1;
}

bool Pattern::undo() {
    if (m_vSnapshotPos > m_vSnapshots.begin()) {
        // Undo one position
        m_vSnapshotPos--;
        return restoreSnapshot(*m_vSnapshotPos);
    }
    return false;
}

bool Pattern::redo() {
    if (m_vSnapshots.size() > 1 && m_vSnapshotPos < m_vSnapshots.end() - 1) {
        // Redo one position
        m_vSnapshotPos++;
        return restoreSnapshot(*m_vSnapshotPos);
    }
    return false;
}

bool Pattern::undoAll() {
    if (m_vSnapshotPos > m_vSnapshots.begin()) {
        // Undo one position
        m_vSnapshotPos = m_vSnapshots.begin();
        return restoreSnapshot(*m_vSnapshotPos);
    }
    return false;
}

bool Pattern::redoAll() {
    if (m_vSnapshots.size() > 1 && m_vSnapshotPos < m_vSnapshots.end() - 1) {
        // Undo one position
        m_vSnapshotPos = m_vSnapshots.end() - 1;
        return restoreSnapshot(*m_vSnapshotPos);
    }
    return false;
}
