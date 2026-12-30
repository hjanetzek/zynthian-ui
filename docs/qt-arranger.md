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
  more tracks scroll. The header shows the track's name (the file's, from the song information;
  else the chain's), the MIDI channel and the chain's name, in the launcher group colour of the
  channel (`Theme.launcherGroupColors`, Tk's `LAUNCHER_COLOUR` in tk).
- **M S R**: the mute, solo and record arm of the chain the track plays on (the first chain on
  its channel), the same as the mixer's: a chain with a mixer strip mutes, solos and arms there; a
  MIDI-only chain (MIDI tools, an empty MIDI chain) mutes and solos at its MIDI input (no record
  arm: recording is audio; "Mixer: MIDI-only chains" below). Tracks on one chain share them; a
  track without a chain on its channel has no buttons.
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
- ■ stops and goes back to the start (a pause is later work).
- The tempo and time signature the transport had before a song with a tempo map are restored when
  it stops or ends (the arranger keeps polling while the song plays, also when another screen
  shows).
- Arrows: previous / next bar. The keypad LEDs: ▶ green while playing (yellow starting), the
  pattern key lit (the arranger is the pattern editor's workflow).

**Hooks for editing** (later): `Arranger.tapBlock(track, block)` and `holdBlock` are called by
the blocks' taps and long presses and do nothing yet. Move / copy / split would go through
libzynseq's `addPattern` / `removePattern` (as Tk's arranger did).

## Loop (draft, not built)

A DAW-style loop region over the song. Not built yet: the pattern's own loop region came first
(docs/qt-pattern-loop.md, a block of a looping pattern is as long as its region). libzynseq
already has the engine side: `setSequenceLoop(scene, phrase, sequence, start, end)` (clocks; at
`end` it goes on at `start` as a locate; end 0: none), runtime only (not in the state), no getter,
nothing in the UI.

- **Markers**: on the ruler, a band in the loop colour (`Theme.widgetLoop`, faint while off) with
  grips at both ends; the tracks shaded outside it while on. The ruler isn't part of the tracks'
  `Flickable`, so a **drag along the ruler draws a region** (no long press needed), a drag of a
  grip moves its edge, a tap still locates.
- **LOOP** on the daw bar (lit while on); without a region: the 4 bars from the bar at the
  playhead. A `cuia_toggle_loop` on the screen (not in the CUIA list: Tk has none).
- **Snapping**: bar lines; beats when a beat is at least 0.6 finger wide.
- **▶ outside the region**: before it, it plays into it (a lead-in, useful for practice); at or
  after its end, at its start (libzynseq's rule: a position at or past the end goes to the start;
  nothing to loop after it).
- **■**: back to the loop start while the loop is on, a second ■ there to the song start. Why:
  the region is the working area, replaying it is the common next step; the second stop as in
  DAWs.
- **Tempo factor (trainer)**: the loop is in clocks, the factor only changes the speed. **Tempo
  map**: the jump replays the timebase up to the loop start (its tempo and time signature again).
- **Recording**: the arranger doesn't record; pattern recording (the pattern editor) is unaffected.
- **Notes across the jump**: their note-offs are scheduled with their note-on, so they end at their
  time; notes at the loop start play again (the locate positions the tracks).
- **Persistence**: in libzynseq's state per sequence (`"loop": {"start", "end", "on"}` in clocks),
  so a snapshot keeps it and libzynseq stays the source of truth while it plays (song_info would
  need the UI to apply it again after every load). Needs `setSequenceLoopOn`, the getters and a fix:
  a loop ending at the sequence's end ends the song instead of looping (the end-of-sequence check
  comes before the loop check).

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

## Song information

libzynseq keeps no track names. `zynseq.song_info` (Python) holds what it doesn't keep of a song,
per sequence (`"scene/phrase/sequence"`): title, file, the tracks' names and channels (later: the
trainer's hand split, difficulty, ...). It is part of zynseq's state under `"songs"`, so it goes
into snapshots with the song (libzynseq ignores the key), is cleared by `reset()` and read back by
`set_state()`. The import writes it (`zynthian_smf_song.song_info()`).

## Mixer: MIDI-only chains

The mixer's MIDI-only strips (MIDI tools, empty MIDI chains) had no buttons. They now have mute,
and solo when the admin's toggle control is solo (`hasMute`, `hasToggle` roles; tk, slate, v4,
MixerView themes); a record toggle stays off (the audio recorder arms audio strips). zyngine:
`chain_manager.get/set_chain_mute`, `get/set_chain_solo` for every chain: a strip's controllers,
else the chain's MIDI input (its zmop) drops notes (`zmop_set_flag_dropnote`; note offs are sent
for what sounds, `ui_send_all_notes_off_chain`; notes from the UI itself pass, as zynmidirouter
does). Solo among MIDI-only chains: while one is soloed the others drop notes (independent of the
audio mixer's solo). Both are kept in the chain's state (`midi_mute`, `midi_solo`, only when set),
not in ZS3s. Tk has no mute for these chains either (upstream: no equivalent); the Tk mixer ignores
the state keys.

Verified in the VM: two empty MIDI chains (right hand ch 1, left hand ch 2) routed to an ePiano
chain, the song playing: muting the right hand's chain stopped its notes at its router output
(`ZynMidiRouter:ch1_out`) with note offs for the sounding ones, the left hand went on; the mute
survives a restart (last state).

## Hands as MIDI chains (evaluated, not built)

Decided (2026-12-11): per-hand mute goes this way (a MIDI chain per hand), not by zynseq track mutes; not built yet.

The trainer's idea: a MIDI chain per hand feeding one instrument chain, so the mixer's mute of a
hand's chain silences that hand's track. It works with today's routing:

- An empty MIDI chain (`midi_thru`) with the instrument chain in its MIDI outputs
  (`chain.toggle_midi_out(instrument_id)`): autoconnect connects the hand chain's router output
  (`ZynMidiRouter:chN_out`) to the instrument's first processor (checked: the ePiano's `event_in`
  gets ch0 / ch1 / ch2_out).
- The notes keep the hand's channel. OMNI synths (most LV2 synths: the ePiano) play them; engines
  that filter by channel (FluidSynth, ZynAddSubFX parts, setBfree manuals) need the hand chain's
  zmop to translate to the instrument's channel (`zmop_set_midi_chan_trans`, not exposed for
  chains yet).
- The player's keyboard must go to the instrument chain (the active chain), not to a hand chain,
  or a muted hand mutes the player too.

What an import option ("piano file: hands as MIDI chains") needs: pick or create the instrument
chain (the chain flow: an engine, its mixer strip; `zynqt/chain_edit.py` adds the strip as the UI
does — creating it bare leaves a synth chain without strip), create the two MIDI chains on the
tracks' channels with free MIDI channels if those are taken, route them, the channel translation
above, and remove them with the song. Undecided: who owns these chains (the song, saved with it?)
and how they show in the mixer (a group under the instrument).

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
| e1ef78db | a sequenced tempo change takes effect at its tick, not at the next JACK period |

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

- Read and play only; no editing (move, copy, split, length).
- Mute / solo are per chain, not per track: two tracks on one chain (a piano file's hands on one
  piano chain) mute together. zynseq's own track mute (`toggleMute`) could split them, but it is
  a second mute beside the mixer's, not saved in the state, and silences only the sequence (not
  the player on that chain); the hands as their own MIDI chains ("Hands as MIDI chains") use the
  mixer's mute instead.
- A song started elsewhere (the launcher, a driver) restores no tempo / time signature: only the
  arranger's play saves them.
- `enableChannel()` (a chain added or removed) sets the sequence of that channel in every scene to
  loop or disabled: the arranger sets repeat 1 again before playing.
- Notes sounding across a locate point are not restarted.
- `getState()` (5 ms with a 3-minute song) is parsed on every refresh (import, song change,
  screen shown); a long song collection would want a lighter read.
- The playground has the daw bar only as a stand-in: its sidebar has play, rewind and zoom.
