# Upstream relevance: which strand-upstream fixes matter on a stock ZynthianOS

2026-12-17. Scope: `strand/devtools..strand/upstream` in zynthian-ui (99 commits), checked against the
current `origin/tomita` (e3fe9d440). The commit messages and docs/upstream-candidates.md were
read, and the code paths in origin/tomita were followed. No VM was run: steps are sketches from
code reading unless marked "verified in the ZynthianOS VM" (from the candidates doc).
Target: Raspberry Pi / x86 virtual zynthian, Debian trixie, glibc, jackd2 with a fixed period,
no PipeWire, Tk UI.

Classes: **A** relevant on ZynthianOS and reachable by a user; **B** a real upstream bug, but not
reachable by a user on ZynthianOS (API/tests/CI only, or needs a broken install); **C** only our
port or environment; **D** obsolete (upstream fixed it or the code is gone).

Applicability: all 99 commits applied on origin/tomita one after another (git apply, 3-way where needed).
Five failed because upstream's recent changes moved the surrounding lines:
07c6ad63c, 0d430c4db, 3dbb267ab (zynthian_gui.py, upstream's KEYBOARD_TEXT and CHAIN_CONTROL work);
c14027756 (upstream's copy-on-write signal manager 0988cce09 rewrote `unregister_all()`, but the
`range(self.last_signal)` off-by-one is still there); 7573a3874. All five need a small rebase, and none is fixed upstream.

## Status (kept up to date)

Upstream (jofemodo, 2026-12-17) accepts a fix only with steps a user can follow: "No steps to
reproduce => no error => no fix". So a fix is offered only when it is reproduced by hand on a stock
tomita zynthian (the x86 virtual zynthian, docs/zynthianos-vm.md: `tools/vm_new.sh --distro
zynthianos NAME`, its UI over VNC), as one PR with two commits: the failing test (strict xfail),
then the fix, with the steps in the PR text.

| Commit(s) | State |
|---|---|
| 9acfdfd4a chain controllers | PR #636 (2026-12-17), reproduced by hand 4 of 4, fixed 3 of 3 |
| e2c5ade03 zynseq dangling pattern | PR #619, closed for now (waits for #636); reproduced by hand and with a script (snapshot load by program change while the pattern editor is open: 6 of 6 rounds fail on stock); the branch also gets the per-call-buffer fix of zynseq's shared state buffer (a second race found with the script) |
| 1ebd7a300 zynmixer solo | PR #618 postponed: the crash shows at Shutdown/Reboot/Restart UI only, not reproducible through the virtual zynthian's menus |
| db4acaecf audio player at exit | not reproducible on ZynthianOS (0 of 9 Restart UI, 0 of 4 Shutdown; Python 3.13): class C (our port's Python 3.14) |

## Summary table

| Commit(s) | Subject | Class | Symptom on ZynthianOS | Steps sketch | Evidence |
|---|---|---|---|---|---|
| 1ebd7a300 | zynmixer solo invalid free (PR #618) | A | abort at exit (`free()` of a JACK port buffer) once solo was used | solo a chain, un-solo, Admin > Restart UI / Power off; journal shows the abort | upstream's own tests/native/zynmixer conftest works around it ("see test_exit_after_solo_is_clean"); native test in commit |
| e2c5ade03 | zynseq dangling selected pattern (PR #619) | A | segfault (use after free) in pattern editor / bindings right after a snapshot load | open a pattern, load a snapshot with sequences, open the pattern editor again or change zoom | native test crashed before; glibc can hide the read (unreliable) |
| db4acaecf | audio player crash at exit; `lib_stop` doesn't exist | A | SIGSEGV in `file_thread_fn` at exit after a file was played; `zynaudioplayer.stop()` raises AttributeError | Audio player: load + play a file, stop, Restart UI / Power off | old report zynthian-issue-tracking#782 "Audio Player crashes on exit" (2022, closed); tomita still has `libaudioplayer.lib_stop()` |
| 9ae897871 | oldest snapshot formats (2019-2020) | A | load fails (error, back to the list) or chains lost silently | upload an Oram-era / 2019-2020 .zss via webconf, load it | 87 of 366 forum/GitHub snapshots failed; upstream has strict-xfail V0 legacy tests |
| 9acfdfd4a | removing any processor drops all chain controllers | A | all "Chain Controller" marks of a chain vanish | control screen: long-press a knob > "Chain Controller" on 2 controllers; remove an effect from the chain; the chain controllers are gone | one-line fix, `zctrl.processor in procs_by_id` compares an object with int keys |
| 54c9406d0 | Load Merge Chains loses chain controllers | A | merged chains have no chain controllers (error log per ctrl) or wrong ones | snapshot with chain controllers > Load Merge Chains | test in commit (tests/integration/test_state_manager.py) |
| 8f3c3dec3 | presets with list ids not restored | A | "MIDI Control" processor (external gear) loses its preset on snapshot load: `unhashable type: 'list'` | MIDI chain with MIDI Control engine, pick Bank/Preset, save snapshot, load it | engine_midi_control ids are `[bank, i]`. The commit message names FluidSynth, which is wrong on tomita (FS ids are strings): fix the message |
| 619beebf0 | Save pattern saves an old state | A | saved .zpat misses recent edits; a pattern first filled since the last snapshot save isn't saved | edit a pattern, pattern options > Save pattern, re-import | |
| 1e14ba206 | deleting the current snapshot bank | A | `snapshot_dir` becomes None: later snapshot paths are "None/..." (save/list fails until restart) | Snapshots: select bank, bank options > Delete; then save a snapshot | |
| 548dbad74 (+63bac3375, 5f44f196c) | zynseq ctypes restypes (uint8_t, bool, int16_t) | A (x86, maybe Pi) | CC editor removes instead of adding (getControlValue -1 instead of 255); `getTonic` IndexError; zoom -1 read as 65535 | pattern editor > CC lane: SEL on an empty step | `Pattern::getControlValue` does `return -1` as uint8_t: the upper register bits depend on the compiler. Seen on x86-64; check aarch64 codegen before claiming it for the Pi |
| 0c7748be8 | UI-zmip notes not recorded into patterns | A | notes from webconf's new remote page piano (zynremote, via `/zynws` -> `ui_send_note_on`) sound but are not recorded | pattern editor: record on; play the piano on webconf's remote page | webconf tomita mockup/zynremote.html sends `note_on` |
| 305a7d555 | 4-column main menu "MIDI Output" opens MIDI inputs | A | wrong screen | display >= 800 px wide (x86 VM, 7" DSI): Main menu > MIDI Output | one-word fix |
| 63c59f205 | MENU on ALSA mixer / audio player / tempo drops to mixer | A | view closes instead of staying | open Audio player (or ALSA mixer), press MENU / bold SELECT | verified in ZynthianOS VM |
| 3dbb267ab | CHAIN_OPTIONS after visiting audio player | A | "No bank options!" instead of chain options | open audio player, back to mixer, CHAIN_OPTIONS (V5 OPT key or a custom switch) | verified in ZynthianOS VM; needs a rebase |
| 524466c29 | BACK from a second options list jumps to an older screen | A | BACK lands in the pattern editor instead of Admin | pattern editor > MENU > MENU (main menu) > Admin > Touch Navigation > BACK | test in commit |
| 44eb6dd91 | MIDI recorder Rename/Delete on any row | A | file options on the record row / headers act on a non-file path | MIDI recorder, highlight "Start recording", MENU | verified in ZynthianOS VM |
| d61cbd287 | Randomize: floats from 0..range | A | pan never < 0, -40..-20 dB gets 0..20 | processor options > Randomize on a plugin with negative ranges | |
| 508711a24 | START_MIDI_PLAY raises TypeError | A | nothing plays | Ctrl+M on a USB keyboard, or master-channel CC 43 (zynthian_config CUIA map) | |
| ce4a5fed3 | SMF import, multi-channel file | A | pattern keeps its length instead of the file's | pattern editor > Import SMF with a multi-channel file, choose a channel | |
| a7a3840a0 | bankless mode: bank 000 not selected | A (minor) | first visit after creating 000 shows no bank selected | empty snapshot dir, open Snapshots | verified in ZynthianOS VM |
| 1f494ce6f | MIXER / ZYNPOT_ABS with string numbers | A (low) | custom switch "MIXER 0,level,0.5": level set to the string "0.5" (`parse_cuia_params` only converts ints) | webconf Wiring > custom switch action MIXER with float | also OSC clients without typed args |
| 0253098e3 | Launchpad Pro MK2 sends faders show 0 | A (hw) | sends mode always 0 | Launchpad Pro MK2, sends mode | |
| 62ba4b604, d470bca14 | Organelle widget switches on V4 kits / touch keypad | A (hw/config) | V4: no select-mode/AUX switches; touch keypad: select mode never toggles, AUX never released | Pd Organelle patch on a V4 kit, or with the V5 touch keypad | 86e7: tests/unit/test_tk_organelle_switches.py |
| 1a8162f35, 7c8f3628c, 4ca8dea59 | touch keypad LEDs: flicker, CPU, lag | A (cosmetic/perf) | buttons flicker between two colours/labels (F1-F4 in ALT), CPU use 5x/s, LEDs lag the screen | Admin > touch navigation with V5 keypad; ALT mode in MIDI recorder | 8be4 needs a rebase |
| 9346ee6e4 | Record from MIDI missing with touch navigation | A (UX) | no visible way to record in the pattern editor | touch navigation, no REC button: pattern editor > MENU | regression from 631c645d6; needs a rebase |
| b90e7ab8a | V4: no Snapshots/ZS3s/Tempo in the 3x3 main menu | A (feature, ask first) | only reachable by long/bold press of S3 | V4 kit 480x320 main menu | test in commit |
| 829dc851f | external media walked fully for every bank list | A (perf) | snapshot loads take minutes with a big USB disk in /media/root | plug a disk with ~100k files, load 003-FluidR3 GM | test in commit |
| be0466af2 | pattern editor: exactly horizontal drags dropped | A (low) | mouse drag sideways doesn't scroll / becomes bold click | mouse on x86 VM / Pi | verified in ZynthianOS VM |
| 854570d44 | cursor not centred after a zoom change | A (cosmetic) | | change pattern zoom, reopen | |
| a2fedbf27 | `event_data.set_values()` sets 'osffset' | A (low) | new notes' offset never set | pated_notes add note with offset | one char |
| 1781d8233 | mixer strip label IndexError | A (low) | label not updated, IndexError logged, for a chain without title whose processor has no name | rare: needs a processor without name | test in commit |
| aa0914c48 (fadf009d4) | strips without mixer widgets | A (low)/partly D | `no attribute 'toggle'` errors drawing a strip built before its mixer processor (snapshot with a missing synth) | load a snapshot whose synth engine is missing | upstream 6a149c4a/3f4d5937 fixed the fader part; ours guards toggle/mute/DPM |
| 14d47b449 | transport client ids passed as name bytes | A (unverified) | `transport_start("zynsmf")`/`stop` use the low byte of a pointer as the id: transport may keep rolling after SMF playback, `transport_stop("ALL")` doesn't stop all | play a MIDI file in the MIDI recorder, stop; watch the transport | test in commit; random by allocator, not verified on a device |
| 88656650c | JACK BBT: tick always 0, bar jumps back | A (unverified) | tempo-synced plugins following JACK BBT relocate every beat | zynseq playing + a BBT-synced LV2 | native test; needs a ZynthianOS plugin that shows it |
| 9e073f7ff | CHANNEL_CHARS 'PQ' | A (cosmetic) | chain on MIDI ch 16 labelled "PQ" in the mixer/launcher | | |
| 15d7084d3 | "Preload disabled." never shown | A (cosmetic) | | preset preload off in admin, open presets | |
| 5e66e05e6 | websocket worker without WS LEDs | A (log only) | traceback at start; `/subscribe wsled_state` from webconf's remote page logs an error | x86 VM or V4 kit (no V5/Z2, no touch keypad), open the webconf remote page | |
| 59b364fb1 | audio effects with MIDI input get no notes without MIDI tools | A (behaviour change) | vocoder/autotune-type effects in a synth chain get no MIDI until a MIDI tool is added | synth chain + MIDI-input audio effect | jofemodo (discourse 2026-05): "should be addressed by the zynthian autoconnect"; discuss first |
| 6a7b2c49c | audio player: seek right after load lost | A (low) | playback starts at 0 though the position shows the target | set position/crop start right after loading a file | race, 13/30 test runs before; test in commit |
| 61c2921ee, e872348ad, 5ca45b0fb | plugin failing at start: busy forever | partly D | hang fixed upstream by af039ebc2 (EOF ends `proc_get_output`); left: a jalv that hangs before its prompt still hangs; a jalv dying at start leaves a silent processor (3 restarts, then nothing shown) | add a plugin that can't instantiate | rework on top of af039ebc2 if wanted |
| b17472b22 | engine selector: empty category | C (+B) | TclError, UI stuck in Add Chain | only when no engine of a type is available: desktop mode; ZynthianOS only if all of a type are disabled in webconf (unverified) | |
| 41a4e8852 | invalid UTF-8 in jalv output | B | output thread dies, jalv blocks on a full pipe | needs a plugin printing non-UTF-8 | test in commit |
| bcf4a5ea5 | vanished MIDI port name; busy left on load error | C (+B) | `.name` of a gone port is NULL only under pipewire-jack; the busy-in-finally part is a generic B | | |
| others | | B/C/D | see below | | |

## Ranked A-list (most severe / most likely first)

1. **1ebd7a300 zynmixer solo invalid free (PR #618).** On jackd2 the reachable part is the exit after solo
   (end() frees the JACK port buffer); onJackBuffersize and the send-buffer caching are not reachable
   (fixed period, jackd2 keeps buffers). Steps: solo any chain, Restart UI/Power off: glibc
   `free(): invalid pointer` abort. Reliable on glibc. Upstream's own test suite has a workaround and a
   named test for it. For the PR, keep it to the solo/exit part (plus reading g_solo once). Make the period/sends parts a separate PR, or drop them.
2. **e2c5ade03 zynseq dangling pattern (PR #619).** A segfault in the pattern editor after a snapshot load. On glibc it is
   intermittent (freed memory often still readable); the native test shows it.
3. **db4acaecf audio player crash at exit.** Play a file, exit: SIGSEGV in the file thread, and
   `stop()` raises AttributeError (`lib_stop`). A crash instead of a clean exit code can change what
   zynthian.sh does after Restart/Power off. Similar old report: zynthian-issue-tracking#782.
4. **9ae897871 oldest snapshot formats.** Data loss or a failed load for old user snapshots. Strong evidence:
   87/366 shared snapshots failed, and upstream keeps strict-xfail V0 tests.
5. **9acfdfd4a chain controllers dropped on processor removal.** A one-line fix with clear steps (mark chain
   controllers, remove an effect).
6. **8f3c3dec3 MIDI Control preset not restored** (fix the commit message: MIDI Control, not FluidSynth).
7. **54c9406d0 Load Merge Chains loses chain controllers** (test in commit).
8. **619beebf0 Save pattern saves an old state** (data loss).
9. **1e14ba206 delete current snapshot bank -> "None/..." paths** (saving breaks until restart).
10. **548dbad74 (+63bac3375, 5f44f196c) zynseq restypes**: the CC editor is unusable where the compiler returns -1.
    Check the aarch64 build before claiming it for the Pi; on the x86 virtual zynthian it is likely.
11. **0c7748be8 remote-page piano not recorded into patterns** (webconf's zynremote page is new upstream).
12. **305a7d555 MIDI Output opens MIDI inputs** (wide displays, trivial).
13. **63c59f205 MENU on special views**, 14. **3dbb267ab CHAIN_OPTIONS after the audio player**,
    16. **44eb6dd91 MIDI recorder file options on non-file rows**, 20. **a7a3840a0 bankless bank 000**
    (all verified in the ZynthianOS VM).
15. **524466c29 BACK history with options lists** (test in commit).
17. **d61cbd287 Randomize range**, 18. **508711a24 START_MIDI_PLAY (Ctrl+M / CC 43)**,
    19. **ce4a5fed3 SMF import length**.
21. Lower: 1f494ce6f (custom switch MIXER floats), 0253098e3 (Launchpad Pro MK2), 62ba4b604/d470bca14
    (Organelle on V4/touch keypad), 1a8162f35/7c8f3628c/4ca8dea59 (touch keypad LEDs), 9346ee6e4,
    b90e7ab8a (ask first), 829dc851f (big USB disk), be0466af2, 854570d44, a2fedbf27, 1781d8233,
    aa0914c48, 14d47b449 and 88656650c (both unverified), 9e073f7ff, 15d7084d3, 5e66e05e6, 59b364fb1
    (discussion first), 6a7b2c49c.

Outside strand upstream (candidates doc, "ready", likely A on ZynthianOS):
- **d1f46fcd (branch engine-output-drain)**: a snapshot change hangs under xruns because ZynAddSubFX
  blocks writing to an unread pty and jackd stops answering. Reproduced with jackd in a VM, so it is
  jackd2-relevant. Severe (hang) but needs an xrun storm.
- **zyncoder f55b0ca**: on MCP23017 (V4) kits, encoders and switches stop responding mid-session (lost interrupt edge).
  Seen on a real V4 kit. It is a zyncoder PR, not a zynthian-ui one.
- **e6871196e/540907890b** live in strand upstream (B below); the open item "a synth that fails to start replaces
  the chain's synth anyway" (chain_manager add_processor) is reachable with af039ebc2 too.

## B: real bug, not user-reachable on ZynthianOS
- 07c6ad63c OSC `/CUIA/SELECT` without args: OSC/websocket API only.
- 0d430c4db ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE always TypeError: no UI caller, CUIA API only.
- c14027756 `unregister_all()` off by one: no caller in tomita (still present after 0988cce09).
- bb7a5240b sidebar CUIAs on chain control: CUIA only (no key binding).
- d8b0f740c zynmixer wrapper calls missing functions: `toggle_pfl`/`get_all_monos` have no callers; `reset()`'s
  extra argument is ignored by ctypes; the getMS `restypes` typo is harmless for its small return.
- 32e3f9268 zynseq.h declarations without definitions: header only.
- 5d20c65dc chain move with None index: the Tk UI doesn't offer Move for the main chain; only reachable via API.
- 3c36a887e rebuild_midi_graph with engine None at exit: needs an engine still starting at exit.
- e6871196e, 540907890b Aeolus/setBfree busy forever on failed start: needs a broken build.
- 4ac916ab1 Aeolus `-O localhost:None`: real, but tomita uses only stdout for ready; the OSC feedback is unused.
- 1126fc206 new standalone engines missing from an existing engine_config.json: only after an update adds one.
- a2efbac05 sequenced tempo change one period late: sub-period timing, not audible as a bug report.
- e933052fa setSequencePlayPosition doesn't move the tracks: the arranger's bold "to 0" while playing; low.
- eb5b5f7a9 sequence timebase events never played: the Tk UI doesn't create them (zynkids).
- 9f1bf72d0 addTrackToSequence default -1: the Tk callers pass explicit tracks.
- 8b2ce2eaf notAutomatic ports: needs a plugin like eDrumSynth (not on ZynthianOS).
- 53482d1b5 bank label via presets: only FM1Player-like bundles.
- b0836d14f import cycle: webconf tomita imports zynthian_gui first.
- a2f0e6565 misleading "Loading engine config failed" on first run: log only.
- 41a4e8852 strict UTF-8 decoding of jalv output: needs a plugin printing non-UTF-8.
- a37facb8d sfz SyntaxWarning: log at start (Python 3.13 on trixie).
- 0b1237425 CI uses zyncoder's default branch: upstream CI only.
- 439128087d, 7ae09cd93, 6ed923def: test/CI robustness. Upstream's CI has the same race, so worth offering as test PRs.

## C: only our port / environment
- 372da474f zynmixer deadlock, 65daa0e48 late ports, 9dacb4875 CPU > 100 %, bcf4a5ea5 port NULL name: pipewire-jack.
- 30e05c6f0, c6d61d555 printf formats: armv7 / Alpine -Werror (on 64-bit glibc only a wrong log format).
- f36502d93 jalv/ dir, 30964b721 samplv1 widget path: non-/zynthian layouts (ZynthianOS always has them).
- 3668a968b TERM=dumb: cage/terminal sessions (the systemd service has no TERM).
- 03b03ac64 plugin UI from lilv: distribution packages without GUIs (ZynthianOS builds them).
- 705fb4065 ALSA mixer with 1178 controls: Pixel 3.
- 0a98e02be LS SFZ -> sfizz: on ZynthianOS LinuxSampler still loads the SFZ by path (001-ThreeOnThree's
  TR909 chain is LS/SFZ in zynthian-data tomita). Needed where LS is missing; for upstream a policy question.
- b17472b22 empty engine category: desktop mode.
- cde5f23df (Arch test VM), a144503ce (stubbed websocket-server), 302551b45 (tests for our tests).
- Features for our UIs: caf1d50ab (load progress), 7573a3874 (SS_ZS3_LIST, ZS3_DELETE), 2697756f6 (Anton
  MIDI outs), ab5e4e925 (hold/loop/tempo factor), 8c1d90ffb (SIDEBAR = False).

## D: obsolete / fixed upstream
- 1429a746e ZS3 cursor: upstream 4fa0cd850 (issue 1857); only the test is left.
- 547da72b8 freewheel runner: upstream 25bc6c01b/bae21ad5a; only the regression test is left.
- 7a50c6008, e5c867b20 jalv EOF loops: upstream af039ebc2; only tests are left.
- fadf009d4 fader_overlay guard: upstream 6a149c4a/3f4d5937 (aa0914c48 still adds the other widgets).
- 61c2921ee (+e872348ad, 5ca45b0fb): the 100 % CPU hang is fixed by af039ebc2. The watchdog for a jalv
  without a prompt and the clean failure of the start are left, and would need a rework on top of upstream's restart logic.

## Counts
A: 44 commits (ranked core: the first 20). B: 26. C: 21. D: 8 (5 fully, 3 partly: 61c2921ee, e872348ad, 5ca45b0fb). Total 99.
