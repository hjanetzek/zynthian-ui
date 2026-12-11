# The arranger and the MIDI file import

The arranger shows a zynseq sequence laid out in time and plays it: its tracks as rows, their
patterns as blocks along a ruler of bars, the playhead from zynseq. It is the touch DAW's
counterpart of Tk's arranger (`zyngui/zynthian_gui_arranger.py`, switched off on tomita) and the
technical base of the piano trainer (zynkids strand, working title: a MIDI file's notes falling
onto a keyboard). This first step is **read and play**: no editing yet.

A MIDI file imported with **IMPORT** becomes a song: one zynseq sequence in a scene of its own,
which zynseq plays through the chains like any sequence.

## Reaching it

| from | how |
|---|---|
| daw bar | **STEP**: the pattern editor and the arranger in turn; from another screen the one shown last. Lit on both |
| launcher | a pad's sheet (long press): **Show in arranger** (its sequence) |
| anywhere | the CUIA `SCREEN_ARRANGER` (OSC, a key of a kit's wiring profile) |

The keypad layout has no button for it (not required for this step): the CUIA reaches it, the
screen works with the kit's arrows (previous / next bar) and transport keys.

## The screen

```
+-----------+-----------------------------------------------------------------+
| 5.2 90BPM | 1     2     3     4  ...   (bars; 3/4, ♩120 where they change)  |  ruler: tap = locate
+-----------+-----------------------------------------------------------------+
| CH 1      | [Pattern 145  ··· notes preview ···                          ]  |
| MDA ePiano|                                                                 |
+-----------+-----------------------------------------------------------------+
| CH 2      | [Pattern 146  ··· ]                                             |
+-----------+-------------|---------------------------------------------------+
                          playhead
```

- **Tracks**: a row per track, at least 1.1 and at most 3 finger sizes high (`Theme.fingerPx`),
  more tracks scroll. The header shows the MIDI channel and the name of the chain on it (zynseq
  keeps no track names, the file's are not kept), in the launcher group colour of the channel
  (`Theme.launcherGroupColors`, Tk's `LAUNCHER_COLOUR` in tk).
- **Blocks**: a pattern at its position, in the track's colour, labelled with its number (the
  label stays in view while a long block scrolls), with a preview of its notes (pitch from the
  block's lowest to highest note; a `Canvas` over three view widths around the view, repainted
  when the view moves past it or the zoom changes; at most 4000 notes per block are drawn).
- **Ruler**: bar numbers (thinned out when zoomed out), the time signature where it changes, the
  tempo marks (♩ BPM) of the sequence's timebase. A **tap locates** to the start of that bar.
  The corner shows the position (bar.beat) and the tempo.
- **Playhead**: zynseq's play position polled every 50 ms and extrapolated per frame
  (`PlayClock.qml`: the pattern editor's clock without wrapping, also for the note view later).
  While playing the view follows: a page on when the playhead passes 85 %.
- **Scroll**: drag / flick (a `Flickable`, both axes); the mixer's `SnapAxis` is for views that
  rest on whole items, which a timeline doesn't. **Zoom**: pinch (the beat under the fingers
  stays), or the bar's zoom buttons (around the playhead, or the view's centre). The default shows
  16 bars of 4/4.
- Nothing to show: a hint to IMPORT a file or put notes into a pad.
- Theme tokens: the pattern editor's grid and ruler colours (`gridRow`, `gridRowDark`,
  `gridRowLine`, `gridBar`, `patternRuler`, `patternRulerText`), `playheadColor`,
  `playheadLineWidth`, `keyText` (time signatures). Checked in tk and slate.

**The daw bar** (docs/qt-daw-actions.md): IMPORT (the file picker for `.mid`, then the song is
shown), SONG (the songs and the launcher's sequences with notes, as an options list), zoom out,
zoom in. Play / stop are the bar's ▶ ■ (`TOGGLE_PLAY`, `STOP`: the arranger's own handling first):

- ▶ plays the sequence shown from the play position (a song: once; zynseq waits for the next bar
  line when other sequences play).
- ■ while playing stops and leaves the position at the start of the bar it was in (zynseq rewinds
  a stopped sequence; the arranger locates back); ■ again rewinds to the start.
- Arrows: previous / next bar. The keypad LEDs: ▶ green while playing (yellow starting), the
  pattern key lit (the arranger is the pattern editor's workflow).

**Hooks for editing** (later): `Arranger.tapBlock(track, block)` and `holdBlock` are called by
the blocks' taps and long presses and do nothing yet. Move / copy / split would go through
libzynseq's `addPattern` / `removePattern` (as Tk's arranger did).

## The model

`zynqt/models/arranger.py`, `Arranger` (screen object and QML model, `zyn.arrangerModel`):

- reads the sequence from `getState()` (decoded JSON: tracks, pattern positions, the patterns'
  notes, the sequence's `timebase`, the phrase's bpb): `song_from_state()`, `songs_in_state()`,
  `bar_grid()` are plain functions;
- the bars: zynseq's timebase rule (a time signature event at a bar's start; bars before the first
  one have the phrase's bpb), tempo events at bar / clock;
- the play position, state and tempo polled (`getSequencePlayPosition`, `getPlayState`,
  `getTempo`) while shown;
- through a backend: `ZynseqBackend` (libzynseq, the chains) or the playground's
  `FakeArrangerBackend` (`zynqt/playground/fakes.py`: a 3-track song with 3/4 → 4/4 → 6/8 and tempo
  changes, two pads; the time moves the position while it plays).

## The import

`zyngui/zynthian_smf_song.py` (UI-independent, usable by Tk): `read_smf()` → `plan_song()` →
`write_song()`, or `import_smf(libseq, path)`.

- **Parsing in Python**: zynsmf has no access to the meta events' data (time signatures, track
  names). Format 0 and 1; SMPTE time division and format 2 are refused.
- **A song = a new scene** (`insertPhrase(getNumScenes(), 0)`), the song in the sequence of its
  first track's channel in phrase 0. Why: the launcher (scene 0) stays untouched (no row or pad
  that would also start the song, no phrase follow action), the song is self-contained (its own
  timebase) and scenes are saved with snapshots. Its play group is 40 (starting it stops no
  launcher sequence, and the other way round), mode START_SYNC | END_IMMEDIATE, repeat 1,
  follow action NONE (a sequence with a follow action loads back as a loop).
- **Tracks**: one per MIDI track and channel (format 0 is split by channel), on that channel;
  one pattern per track over the whole song (whole bars).
- **Timing**: 24 steps per beat (coarser for songs over 12288 beats, the pattern's 294912 steps),
  each note at its exact clock as a fractional step offset (+0.5 clock: libzynseq truncates
  offset x clocks per step): the file's timing to the clock (1/1920 beat) whatever the steps.
  24 steps against zynseq's one note per (step, pitch): a pitch repeated within a step is merged,
  durations are clipped where they would reach the next note of the same pitch (Pattern::addEvent
  deletes overlaps by step + duration, ignoring offsets) or cut it with their note off; both are
  reported.
- **Velocities, durations, CCs** (one step each; not bank select, not 120..127). Not imported:
  program changes (they would change the chains' presets; reported), pitch bend, aftertouch.
- **Tempo map** into the sequence's timebase: tempo events at bar / clock, BPM rounded to 0.01
  (the timebase keeps BPM x 100), 10..499 BPM; time signatures in whole beats (6/8 is 3 beats,
  7/8 plays as 4/4, reported), a change inside a bar moves to the next bar (reported), at most 32
  beats per bar (the clock within a bar is 16 bit). Without events: 120 BPM, 4/4.
- The import reports what wasn't exact (`SongPlan.info`), shown after IMPORT.

## zynseq changes

Four fixes made songs play (upstream candidates, docs/upstream-candidates.md):

| commit | change |
|---|---|
| 19752b65 | `addTrackToSequence(..., -1)` appends (it inserted at index 0) |
| 7dd11bde | `setSequencePlayPosition()` moves the tracks within their patterns (they kept their steps: a locate into a long pattern played nothing) |
| 4819684a | a sequence plays its timebase: tempo and time signature events (saved and loaded, but never applied) |
| 8d0f30bc | a sequenced tempo change takes effect at its tick, not at the next JACK period |

## Verified

The spike (zynthian-stuff `results/2026-12-11-zynkids/issues.txt`): a 3-minute two-hand file
(1065 notes, chords, legato, quintuplets off the grid, sustain pedal, 3/4 → 4/4 → 6/8, tempo
changes at a bar line and inside a bar):

- natively (`tests/native/zynseq/test_smf_song.py`, dummy jackd in freewheel): every note on
  within 2 frames of the file's time, note offs one clock early (zynseq's design);
- in the real UI (QEMU VM, pipewire-jack 256/48000, two ePiano chains), captured from
  `zynseq:output`: note ons within 1 frame; snapshot save / load keeps the song (repeat, group,
  timebase); no measurable CPU (the JACK thread 3.2 % idle and playing).
- The system MIDI files (`files/Midi`: chord progressions, beat patterns, five songs up to 18
  tracks / 7425 notes) all import; Bladerunner (15 tracks) in 0.4 s including the arranger's
  refresh.

Tests: `tests/unit/test_smf_song.py` (parser, conversion, the libseq calls), `tests/native/
zynseq/test_smf_song.py` and `test_sequence.py` (playback, locate, timebase, save / load),
`tests/unit/test_qt_arranger.py` (model on the fake backend, `ArrangerScreen.qml` offscreen in tk
and slate), the STEP cycle in `tests/unit/test_qt_layout_modes.py`.

## Limits and open points

- Read and play only; no editing (move, copy, split, length), no mute / solo in the headers yet.
- Track names from the file are lost (zynseq has no track name); the header shows the chain's.
- The global time signature stays at the song's last one after it ends (zynseq).
- `enableChannel()` (a chain added or removed) sets the sequence of that channel in every scene to
  loop or disabled: the arranger sets repeat 1 again before playing.
- Notes sounding across a locate point are not restarted.
- `getState()` (5 ms with a 3-minute song) is parsed on every refresh (import, song change,
  screen shown); a long song collection would want a lighter read.
- The playground has the daw bar only as a stand-in: its sidebar has play, rewind and zoom.
