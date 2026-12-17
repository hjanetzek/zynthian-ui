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
c42dead86, 861b03b48, 4efce68a4 (zynthian_gui.py, upstream's KEYBOARD_TEXT and CHAIN_CONTROL work);
6bc250b9e (upstream's copy-on-write signal manager 0988cce09 rewrote `unregister_all()`, but the
`range(self.last_signal)` off-by-one is still there); 22544861b. All five need a small rebase, and none is fixed upstream.

## Status (kept up to date)

Upstream (jofemodo, 2026-12-17) accepts a fix only with steps a user can follow: "No steps to
reproduce => no error => no fix". So a fix is offered only when it is reproduced by hand on a stock
tomita zynthian (the x86 virtual zynthian, docs/zynthianos-vm.md: `tools/vm_new.sh --distro
zynthianos NAME`, its UI over VNC), as one PR with two commits: the failing test (strict xfail),
then the fix, with the steps in the PR text.

| Commit(s) | State |
|---|---|
| 32e3ed071 chain controllers | PR #636 (2026-12-17), reproduced by hand 4 of 4, fixed 3 of 3 |
| 8c22dc48a zynseq dangling pattern | PR #619, closed for now (waits for #636); reproduced by hand and with a script (snapshot load by program change while the pattern editor is open: 6 of 6 rounds fail on stock); the branch also gets the per-call-buffer fix of zynseq's shared state buffer (a second race found with the script) |
| 7ce55b71b zynmixer solo | PR #618 postponed: the crash shows at Shutdown/Reboot/Restart UI only, not reproducible through the virtual zynthian's menus |
| 903c516a9 audio player at exit | not reproducible on ZynthianOS (0 of 9 Restart UI, 0 of 4 Shutdown; Python 3.13): class C (our port's Python 3.14) |

## Summary table

| Commit(s) | Subject | Class | Symptom on ZynthianOS | Steps sketch | Evidence |
|---|---|---|---|---|---|
| 7ce55b71b | zynmixer solo invalid free (PR #618) | A | abort at exit (`free()` of a JACK port buffer) once solo was used | solo a chain, un-solo, Admin > Restart UI / Power off; journal shows the abort | upstream's own tests/native/zynmixer conftest works around it ("see test_exit_after_solo_is_clean"); native test in commit |
| 8c22dc48a | zynseq dangling selected pattern (PR #619) | A | segfault (use after free) in pattern editor / bindings right after a snapshot load | open a pattern, load a snapshot with sequences, open the pattern editor again or change zoom | native test crashed before; glibc can hide the read (unreliable) |
| 903c516a9 | audio player crash at exit; `lib_stop` doesn't exist | A | SIGSEGV in `file_thread_fn` at exit after a file was played; `zynaudioplayer.stop()` raises AttributeError | Audio player: load + play a file, stop, Restart UI / Power off | old report zynthian-issue-tracking#782 "Audio Player crashes on exit" (2022, closed); tomita still has `libaudioplayer.lib_stop()` |
| ceae1089a | oldest snapshot formats (2019-2020) | A | load fails (error, back to the list) or chains lost silently | upload an Oram-era / 2019-2020 .zss via webconf, load it | 87 of 366 forum/GitHub snapshots failed; upstream has strict-xfail V0 legacy tests |
| 32e3ed071 | removing any processor drops all chain controllers | A | all "Chain Controller" marks of a chain vanish | control screen: long-press a knob > "Chain Controller" on 2 controllers; remove an effect from the chain; the chain controllers are gone | one-line fix, `zctrl.processor in procs_by_id` compares an object with int keys |
| 002cc38ff | Load Merge Chains loses chain controllers | A | merged chains have no chain controllers (error log per ctrl) or wrong ones | snapshot with chain controllers > Load Merge Chains | test in commit (tests/integration/test_state_manager.py) |
| f8f1c5b2e | presets with list ids not restored | A | "MIDI Control" processor (external gear) loses its preset on snapshot load: `unhashable type: 'list'` | MIDI chain with MIDI Control engine, pick Bank/Preset, save snapshot, load it | engine_midi_control ids are `[bank, i]`. The commit message names FluidSynth, which is wrong on tomita (FS ids are strings): fix the message |
| 91d539472 | Save pattern saves an old state | A | saved .zpat misses recent edits; a pattern first filled since the last snapshot save isn't saved | edit a pattern, pattern options > Save pattern, re-import | |
| 2d3d02595 | deleting the current snapshot bank | A | `snapshot_dir` becomes None: later snapshot paths are "None/..." (save/list fails until restart) | Snapshots: select bank, bank options > Delete; then save a snapshot | |
| e7a5c910e (+7a01feaed, 44fe55d7b) | zynseq ctypes restypes (uint8_t, bool, int16_t) | A (x86, maybe Pi) | CC editor removes instead of adding (getControlValue -1 instead of 255); `getTonic` IndexError; zoom -1 read as 65535 | pattern editor > CC lane: SEL on an empty step | `Pattern::getControlValue` does `return -1` as uint8_t: the upper register bits depend on the compiler. Seen on x86-64; check aarch64 codegen before claiming it for the Pi |
| 353bfb186 | UI-zmip notes not recorded into patterns | A | notes from webconf's new remote page piano (zynremote, via `/zynws` -> `ui_send_note_on`) sound but are not recorded | pattern editor: record on; play the piano on webconf's remote page | webconf tomita mockup/zynremote.html sends `note_on` |
| e833125f4 | 4-column main menu "MIDI Output" opens MIDI inputs | A | wrong screen | display >= 800 px wide (x86 VM, 7" DSI): Main menu > MIDI Output | one-word fix |
| 5a0efc7de | MENU on ALSA mixer / audio player / tempo drops to mixer | A | view closes instead of staying | open Audio player (or ALSA mixer), press MENU / bold SELECT | verified in ZynthianOS VM |
| 4efce68a4 | CHAIN_OPTIONS after visiting audio player | A | "No bank options!" instead of chain options | open audio player, back to mixer, CHAIN_OPTIONS (V5 OPT key or a custom switch) | verified in ZynthianOS VM; needs a rebase |
| ff8ba5e0f | BACK from a second options list jumps to an older screen | A | BACK lands in the pattern editor instead of Admin | pattern editor > MENU > MENU (main menu) > Admin > Touch Navigation > BACK | test in commit |
| c37c6093b | MIDI recorder Rename/Delete on any row | A | file options on the record row / headers act on a non-file path | MIDI recorder, highlight "Start recording", MENU | verified in ZynthianOS VM |
| b6c0c9780 | Randomize: floats from 0..range | A | pan never < 0, -40..-20 dB gets 0..20 | processor options > Randomize on a plugin with negative ranges | |
| 10207180e | START_MIDI_PLAY raises TypeError | A | nothing plays | Ctrl+M on a USB keyboard, or master-channel CC 43 (zynthian_config CUIA map) | |
| 247806e3e | SMF import, multi-channel file | A | pattern keeps its length instead of the file's | pattern editor > Import SMF with a multi-channel file, choose a channel | |
| 2038bb8e5 | bankless mode: bank 000 not selected | A (minor) | first visit after creating 000 shows no bank selected | empty snapshot dir, open Snapshots | verified in ZynthianOS VM |
| 62d613d4c | MIXER / ZYNPOT_ABS with string numbers | A (low) | custom switch "MIXER 0,level,0.5": level set to the string "0.5" (`parse_cuia_params` only converts ints) | webconf Wiring > custom switch action MIXER with float | also OSC clients without typed args |
| e1734a637 | Launchpad Pro MK2 sends faders show 0 | A (hw) | sends mode always 0 | Launchpad Pro MK2, sends mode | |
| 080c33102, 86e7e05ec | Organelle widget switches on V4 kits / touch keypad | A (hw/config) | V4: no select-mode/AUX switches; touch keypad: select mode never toggles, AUX never released | Pd Organelle patch on a V4 kit, or with the V5 touch keypad | 86e7: tests/unit/test_tk_organelle_switches.py |
| 8be4cab09, 16d7019f2, 7589d1744 | touch keypad LEDs: flicker, CPU, lag | A (cosmetic/perf) | buttons flicker between two colours/labels (F1-F4 in ALT), CPU use 5x/s, LEDs lag the screen | Admin > touch navigation with V5 keypad; ALT mode in MIDI recorder | 8be4 needs a rebase |
| 45286b6aa | Record from MIDI missing with touch navigation | A (UX) | no visible way to record in the pattern editor | touch navigation, no REC button: pattern editor > MENU | regression from 631c645d6; needs a rebase |
| 3dd65b515 | V4: no Snapshots/ZS3s/Tempo in the 3x3 main menu | A (feature, ask first) | only reachable by long/bold press of S3 | V4 kit 480x320 main menu | test in commit |
| 31fcec27b | external media walked fully for every bank list | A (perf) | snapshot loads take minutes with a big USB disk in /media/root | plug a disk with ~100k files, load 003-FluidR3 GM | test in commit |
| e470187f5 | pattern editor: exactly horizontal drags dropped | A (low) | mouse drag sideways doesn't scroll / becomes bold click | mouse on x86 VM / Pi | verified in ZynthianOS VM |
| d7bc2448c | cursor not centred after a zoom change | A (cosmetic) | | change pattern zoom, reopen | |
| 23a3d6cfd | `event_data.set_values()` sets 'osffset' | A (low) | new notes' offset never set | pated_notes add note with offset | one char |
| 9939f1d22 | mixer strip label IndexError | A (low) | label not updated, IndexError logged, for a chain without title whose processor has no name | rare: needs a processor without name | test in commit |
| df0403180 (7d7b80fe4) | strips without mixer widgets | A (low)/partly D | `no attribute 'toggle'` errors drawing a strip built before its mixer processor (snapshot with a missing synth) | load a snapshot whose synth engine is missing | upstream 6a149c4a/3f4d5937 fixed the fader part; ours guards toggle/mute/DPM |
| b86fedd5f | transport client ids passed as name bytes | A (unverified) | `transport_start("zynsmf")`/`stop` use the low byte of a pointer as the id: transport may keep rolling after SMF playback, `transport_stop("ALL")` doesn't stop all | play a MIDI file in the MIDI recorder, stop; watch the transport | test in commit; random by allocator, not verified on a device |
| 342d0cdc8 | JACK BBT: tick always 0, bar jumps back | A (unverified) | tempo-synced plugins following JACK BBT relocate every beat | zynseq playing + a BBT-synced LV2 | native test; needs a ZynthianOS plugin that shows it |
| e9a82b3e6 | CHANNEL_CHARS 'PQ' | A (cosmetic) | chain on MIDI ch 16 labelled "PQ" in the mixer/launcher | | |
| cf209a2c7 | "Preload disabled." never shown | A (cosmetic) | | preset preload off in admin, open presets | |
| 5e66e05e6 | websocket worker without WS LEDs | A (log only) | traceback at start; `/subscribe wsled_state` from webconf's remote page logs an error | x86 VM or V4 kit (no V5/Z2, no touch keypad), open the webconf remote page | |
| bac20585f | audio effects with MIDI input get no notes without MIDI tools | A (behaviour change) | vocoder/autotune-type effects in a synth chain get no MIDI until a MIDI tool is added | synth chain + MIDI-input audio effect | jofemodo (discourse 2026-05): "should be addressed by the zynthian autoconnect"; discuss first |
| 001f60a81 | audio player: seek right after load lost | A (low) | playback starts at 0 though the position shows the target | set position/crop start right after loading a file | race, 13/30 test runs before; test in commit |
| a7f5f6bb8, f1ef4e2fc, 846565bd7 | plugin failing at start: busy forever | partly D | hang fixed upstream by af039ebc2 (EOF ends `proc_get_output`); left: a jalv that hangs before its prompt still hangs; a jalv dying at start leaves a silent processor (3 restarts, then nothing shown) | add a plugin that can't instantiate | rework on top of af039ebc2 if wanted |
| 90c421714 | engine selector: empty category | C (+B) | TclError, UI stuck in Add Chain | only when no engine of a type is available: desktop mode; ZynthianOS only if all of a type are disabled in webconf (unverified) | |
| 44e086b3c | invalid UTF-8 in jalv output | B | output thread dies, jalv blocks on a full pipe | needs a plugin printing non-UTF-8 | test in commit |
| 2b1a9bd1c | vanished MIDI port name; busy left on load error | C (+B) | `.name` of a gone port is NULL only under pipewire-jack; the busy-in-finally part is a generic B | | |
| others | | B/C/D | see below | | |

## Ranked A-list (most severe / most likely first)

1. **7ce55b71b zynmixer solo invalid free (PR #618).** On jackd2 the reachable part is the exit after solo
   (end() frees the JACK port buffer); onJackBuffersize and the send-buffer caching are not reachable
   (fixed period, jackd2 keeps buffers). Steps: solo any chain, Restart UI/Power off: glibc
   `free(): invalid pointer` abort. Reliable on glibc. Upstream's own test suite has a workaround and a
   named test for it. For the PR, keep it to the solo/exit part (plus reading g_solo once). Make the period/sends parts a separate PR, or drop them.
2. **8c22dc48a zynseq dangling pattern (PR #619).** A segfault in the pattern editor after a snapshot load. On glibc it is
   intermittent (freed memory often still readable); the native test shows it.
3. **903c516a9 audio player crash at exit.** Play a file, exit: SIGSEGV in the file thread, and
   `stop()` raises AttributeError (`lib_stop`). A crash instead of a clean exit code can change what
   zynthian.sh does after Restart/Power off. Similar old report: zynthian-issue-tracking#782.
4. **ceae1089a oldest snapshot formats.** Data loss or a failed load for old user snapshots. Strong evidence:
   87/366 shared snapshots failed, and upstream keeps strict-xfail V0 tests.
5. **32e3ed071 chain controllers dropped on processor removal.** A one-line fix with clear steps (mark chain
   controllers, remove an effect).
6. **f8f1c5b2e MIDI Control preset not restored** (fix the commit message: MIDI Control, not FluidSynth).
7. **002cc38ff Load Merge Chains loses chain controllers** (test in commit).
8. **91d539472 Save pattern saves an old state** (data loss).
9. **2d3d02595 delete current snapshot bank -> "None/..." paths** (saving breaks until restart).
10. **e7a5c910e (+7a01feaed, 44fe55d7b) zynseq restypes**: the CC editor is unusable where the compiler returns -1.
    Check the aarch64 build before claiming it for the Pi; on the x86 virtual zynthian it is likely.
11. **353bfb186 remote-page piano not recorded into patterns** (webconf's zynremote page is new upstream).
12. **e833125f4 MIDI Output opens MIDI inputs** (wide displays, trivial).
13. **5a0efc7de MENU on special views**, 14. **4efce68a4 CHAIN_OPTIONS after the audio player**,
    16. **c37c6093b MIDI recorder file options on non-file rows**, 20. **2038bb8e5 bankless bank 000**
    (all verified in the ZynthianOS VM).
15. **ff8ba5e0f BACK history with options lists** (test in commit).
17. **b6c0c9780 Randomize range**, 18. **10207180e START_MIDI_PLAY (Ctrl+M / CC 43)**,
    19. **247806e3e SMF import length**.
21. Lower: 62d613d4c (custom switch MIXER floats), e1734a637 (Launchpad Pro MK2), 080c33102/86e7e05ec
    (Organelle on V4/touch keypad), 8be4cab09/16d7019f2/7589d1744 (touch keypad LEDs), 45286b6aa,
    3dd65b515 (ask first), 31fcec27b (big USB disk), e470187f5, d7bc2448c, 23a3d6cfd, 9939f1d22,
    df0403180, b86fedd5f and 342d0cdc8 (both unverified), e9a82b3e6, cf209a2c7, 5e66e05e6, bac20585f
    (discussion first), 001f60a81.

Outside strand upstream (candidates doc, "ready", likely A on ZynthianOS):
- **6ad394e4 (branch engine-output-drain)**: a snapshot change hangs under xruns because ZynAddSubFX
  blocks writing to an unread pty and jackd stops answering. Reproduced with jackd in a VM, so it is
  jackd2-relevant. Severe (hang) but needs an xrun storm.
- **zyncoder f55b0ca**: on MCP23017 (V4) kits, encoders and switches stop responding mid-session (lost interrupt edge).
  Seen on a real V4 kit. It is a zyncoder PR, not a zynthian-ui one.
- **01a41f928/b889f4904** live in strand upstream (B below); the open item "a synth that fails to start replaces
  the chain's synth anyway" (chain_manager add_processor) is reachable with af039ebc2 too.

## B: real bug, not user-reachable on ZynthianOS
- c42dead86 OSC `/CUIA/SELECT` without args: OSC/websocket API only.
- 861b03b48 ENABLE_MIDI_LEARN_CC / MIDI_UNLEARN_NODE always TypeError: no UI caller, CUIA API only.
- 6bc250b9e `unregister_all()` off by one: no caller in tomita (still present after 0988cce09).
- 3bf1264d7 sidebar CUIAs on chain control: CUIA only (no key binding).
- cda9f105f zynmixer wrapper calls missing functions: `toggle_pfl`/`get_all_monos` have no callers; `reset()`'s
  extra argument is ignored by ctypes; the getMS `restypes` typo is harmless for its small return.
- a5034b4dd zynseq.h declarations without definitions: header only.
- 042e604e7 chain move with None index: the Tk UI doesn't offer Move for the main chain; only reachable via API.
- d3c4a09d2 rebuild_midi_graph with engine None at exit: needs an engine still starting at exit.
- 01a41f928, b889f4904 Aeolus/setBfree busy forever on failed start: needs a broken build.
- 849b54157 Aeolus `-O localhost:None`: real, but tomita uses only stdout for ready; the OSC feedback is unused.
- 9ac4abc75 new standalone engines missing from an existing engine_config.json: only after an update adds one.
- 59dba2999 sequenced tempo change one period late: sub-period timing, not audible as a bug report.
- 1ccd1936d setSequencePlayPosition doesn't move the tracks: the arranger's bold "to 0" while playing; low.
- 50034b83c sequence timebase events never played: the Tk UI doesn't create them (zynkids).
- af8edfac6 addTrackToSequence default -1: the Tk callers pass explicit tracks.
- 856a44528 notAutomatic ports: needs a plugin like eDrumSynth (not on ZynthianOS).
- e9f5b0b9d bank label via presets: only FM1Player-like bundles.
- b6464c674 import cycle: webconf tomita imports zynthian_gui first.
- d666d0220 misleading "Loading engine config failed" on first run: log only.
- 44e086b3c strict UTF-8 decoding of jalv output: needs a plugin printing non-UTF-8.
- b0cc61e9e sfz SyntaxWarning: log at start (Python 3.13 on trixie).
- 0b1237425 CI uses zyncoder's default branch: upstream CI only.
- 0e68a61b6, 165a17813, bea84b326: test/CI robustness. Upstream's CI has the same race, so worth offering as test PRs.

## C: only our port / environment
- d37658767 zynmixer deadlock, 964d290d6 late ports, 7c65826e8 CPU > 100 %, 2b1a9bd1c port NULL name: pipewire-jack.
- 439d86257, 918283a8a printf formats: armv7 / Alpine -Werror (on 64-bit glibc only a wrong log format).
- ecd29af7d jalv/ dir, 271881b26 samplv1 widget path: non-/zynthian layouts (ZynthianOS always has them).
- b30ed2f03 TERM=dumb: cage/terminal sessions (the systemd service has no TERM).
- a642e85c5 plugin UI from lilv: distribution packages without GUIs (ZynthianOS builds them).
- fd400e0a8 ALSA mixer with 1178 controls: Pixel 3.
- ed7e0bfce LS SFZ -> sfizz: on ZynthianOS LinuxSampler still loads the SFZ by path (001-ThreeOnThree's
  TR909 chain is LS/SFZ in zynthian-data tomita). Needed where LS is missing; for upstream a policy question.
- 90c421714 empty engine category: desktop mode.
- a56812e40 (Arch test VM), 3a0c4573e (stubbed websocket-server), 5f7c28020 (tests for our tests).
- Features for our UIs: 4aad7e846 (load progress), 22544861b (SS_ZS3_LIST, ZS3_DELETE), 0bd60545e (Anton
  MIDI outs), 450870a6d (hold/loop/tempo factor), 8293e12ae (SIDEBAR = False).

## D: obsolete / fixed upstream
- 7f42fd649 ZS3 cursor: upstream 4fa0cd850 (issue 1857); only the test is left.
- 9d59b84c8 freewheel runner: upstream 25bc6c01b/bae21ad5a; only the regression test is left.
- 7ec89e843, 1dc409553 jalv EOF loops: upstream af039ebc2; only tests are left.
- 7d7b80fe4 fader_overlay guard: upstream 6a149c4a/3f4d5937 (df0403180 still adds the other widgets).
- a7f5f6bb8 (+f1ef4e2fc, 846565bd7): the 100 % CPU hang is fixed by af039ebc2. The watchdog for a jalv
  without a prompt and the clean failure of the start are left, and would need a rework on top of upstream's restart logic.

## Counts
A: 44 commits (ranked core: the first 20). B: 26. C: 21. D: 8 (5 fully, 3 partly: a7f5f6bb8, f1ef4e2fc, 846565bd7). Total 99.
