# Rebase of main onto origin/tomita 314e5a05, for testing (2026-12-01)

`main` 59bc0dac2 (tomita 1132870f6 + 8 strands + 19 unplaced commits) rebased onto `origin/tomita`
314e5a050: 14 upstream commits, 13 files, +643/−211 (docs/upstream-tomita-changes-2026-12-01.md).
Basis: docs/rebase-onto-tomita-2026-11-30.md. Procedure: docs/rebasing-onto-upstream.md, on the
branch `rebase-tomita-2026-12-01` in its own worktree (`zynthian-ui-rebase`). Backup tag:
`backup/main-pre-rebase-2026-12-01` = 59bc0dac2.

A rebase for testing, as the one of 2026-11-30: the 19 unplaced commits of main (the chain MIDI
fix and its second "docs: upstream candidates" commit, the 11 enterprise/LCARS and launcher
commits, the 5 Qt/shared follow-ups of 2026-11-30, its notes) stay on top in their order, the new
follow-ups and these notes after them, unplaced too.

## Steps

1. `main` was still 59bc0dac2 (no new commits). `packaged` (b2b4a3cba) and
   `archive/tkfix-2026-11-28` are outside main's history: not moved. `enterprise-lcars`
   (2af85f292, checked out in `zynthian-ui-enterprise`) isn't moved; its counterpart on the branch
   is 591063811 ("Qt launcher: idle pads dimmed, playing ones lit; a group palette per theme").
2. `git -c rerere.enabled=false rebase --update-refs origin/tomita`: 609 commits, none dropped,
   three conflicts (below), the 8 markers moved.
3. The upstream commits' impact (docs/upstream-tomita-changes-2026-12-01.md), the lost-upstream
   check, the follow-ups on top.
4. Changelogs: not updated, as on 2026-11-30 (`strand-changelog.sh` stops at the second
   upstream-candidates commit until it is sorted). Entries to add once the commits are placed: 01
   (the FreewheelRunner commit now a test only, the options list history commit reapplied in
   upstream's `with` block), 05 (the websocket mixin with upstream's localhost binding and the
   `state_key` `getattr`).

## Conflicts, by strand

Three, resolved by hand (no rerere).

| Strand | Commit | Conflict | Resolution |
|---|---|---|---|
| 01 | "tests: FreewheelRunner counts a run from the server's current cycle" | `tests/jacktest.py`: upstream 25bc6c01/bae21ad5 rewrote `FreewheelRunner.run()` (frames processed, `run_until()`), our commit fixed the old target (`max(frame_time, last_frame_time)`) | upstream's version; the commit keeps only its test (`tests/native/test_jacktest.py`: a fresh runner right after `activate()` runs the whole time, which upstream's run() does too), reworded "tests: a freewheel run right after activate() runs the whole time" (1b9c5b5be) |
| 01 | "zynthian_gui: an options list shown again doesn't end the screen history at an older one" | `zynthian_gui.show_screen()`: upstream a785b571 re-indented the method into `with self.screen_lock:` | the commit's `SHARED_SCREENS` purge inside the `with` block (3bc6ae5d1) |
| 05 | "zyngui: websocket server and feedback streams in a toolkit-independent mixin" | `zynthian_gui.py`: upstream d108c4a4 (`host="127.0.0.1"`) and 3939683b (`getattr(screen_obj, "state_key", None)`) in the code the commit moves to `zyngui/zynthian_websocket.py` | the commit's side in the Tk file; both changes ported into the mixin (7749f92aa), so both UIs have them |

## Upstream changes lost in moved code

`refactor_report.py --lost-upstream 1132870f6 314e5a050 <top>`: 0 lost, 0 partly lost, 0 re-added.
Right after the rebase: 2 hunks "arrived" (d108c4a4's binding and 3939683b's `getattr`, both in
the mixin), 65 kept, 5 format-only. At the top (with the follow-ups): 1 "reverted" = d108c4a4's
`"127.0.0.1"` literal, now `WEBSOCKET_BIND_DEFAULT = "127.0.0.1"` behind `ZYNTHIAN_UI_WS_BIND`
(b0344807d, the default unchanged); 1 "changed" = d272934e's `desc_parts` line, padded by the Tk
mixer fix (1cf95df7c, "upstream's edit is there"); 1 arrived, 64 kept.

## The websocket and our tooling

Upstream's UI websocket listens on 127.0.0.1 only; remote clients use webconf's `/zynws` bridge.
QEMU's user-mode forward (`run_qemu.sh -S`, `qemu_compare.sh`'s 8390/8391) connects to the guest's
10.0.2.15, so `tools/zynctl.sh --port` stopped reaching the UI in our VMs. Solution:

- b0344807d (05): `ZYNTHIAN_UI_WS_BIND` names the listen address (`websocket_bind_address()` in
  `zyngui/zynthian_websocket.py`); unset or empty = 127.0.0.1, upstream's default; a warning in
  the log otherwise.
- 0bd544f0b (09): `qemu_setup.sh` (fresh disks) and `qemu_compare.sh` (each start, older disks
  too) add `export ZYNTHIAN_UI_WS_BIND=0.0.0.0` to the VM's
  `~/.config/zynthian/zynthian_custom_config.sh` (read at each UI start, RESTART_UI too; a
  running session restarts once when the line is added). Safe there: the forwards listen on the
  host's 127.0.0.1 only. `tools/zynctl.sh` documents `--url ws://HOST:8080/zynws` (Nura's webconf
  port) for devices and upstream's code (the Tk VM's `zynthian-ui-tomita` ignores the variable),
  and sets `ZYNTHIAN_UI_DIR` to the checkout for the `cuias` step. docs/qemu-testing.md says so.

The image's sshd doesn't allow `ssh -L`, so a tunnel (upstream's suggestion) isn't an option in
the VMs; webconf's bridge works there too, but its service is disabled in the image
(`systemctl --user start zynthian-webconf`).

## zynagent_tools vs zynthian_cuia_list

Upstream's `zynagent/zynagent_tools.py` (314e5a05) and 05's `zyngui/zynthian_cuia_list.py` both
answer "which CUIAs are there" without importing the Tk UI, for different users:

- `zynagent_tools.generate_zynthian_cuia_tools(categories=None)` parses `zyngui/zynthian_gui.py`
  with `ast` at each call and returns tool schemas (lower case name, description with "AI
  Guidance", typed parameters with enums and required flags, the docstring's category) for the
  **documented** `cuia_*` methods only (no docstring: left out). It imports `pyliblo3` at module
  level (for `execute_zynthian_cuia()` over OSC; zynctl stubs it), reads the Tk source file by path,
  and knows nothing about the Qt UI's CUIAs (`zynqt/ui.py`).
- `zynthian_cuia_list` is a constant tuple of **all** names (upper case, `dir()` order, what
  `zynthian_gui.get_cuia_list()` returns for webconf's wiring, MIDI options and key binding
  pages) plus the category map, imported at no cost; it is maintained by hand, and
  `tests/architecture/test_cuia_list.py` checks it against `zynthian_gui`'s methods, their
  docstrings' categories and the Qt UI's names.

Upstream's tool doesn't make ours redundant: it skips undocumented CUIAs, has another name case
and order, parses a 4,500-line file per call and needs liblo (or a stub) to import. But it makes
the hand-maintained tuple avoidable. Proposal (for the tkabs upstream offer, not done here): a
small liblo-free helper in `zynagent_tools` (e.g. `list_cuia_methods(path)` →
`[(name, category, documented)]`, from the same `ast` walk, with `pyliblo3` imported inside
`execute_zynthian_cuia()`), and `zynthian_cuia_list.get_cuia_list()` / `get_cuia_categories()`
built from it once (cached); the tuple and the "maintained by hand" rule go, the architecture test
keeps only the comparison with the Qt UI. Until upstream wants that, ours stays as it is.

## Follow-ups (on top, unplaced)

| Commit | Strand (suggested) | What | Test |
|---|---|---|---|
| b0344807d "Websocket: listen address from ZYNTHIAN_UI_WS_BIND (default localhost only)" | 05 | see above | `test_websocket_bind.py` |
| 1cf95df7c "Tk mixer: the strip label of a chain without processor (Main, audio input)" | 01 (upstream candidate) | upstream's `draw_fader_text` raised an IndexError for chains without processor (`get_description_parts` has no bank/preset parts then): padded | `test_mixer_fader_text.py` (fails without the change) |
| eaff04704 "qt: mixer strip labels as Tk's since upstream #1864 (title, bank/preset or preset)" | 07 | `fader_label_lines(chain)` in `zynqt/models/mixer.py`, the `descriptionShort` role, the strips' fallback to the preset when "bank/preset" doesn't fit (TextMetrics) | `test_qt_mixer_labels.py` |
| 0bd544f0b "VM tooling: the UI websocket reachable through the port forward (ZYNTHIAN_UI_WS_BIND)" | 09 | see above | checked in the compare pair (below) |

Open (issues log): upstream's double `get_name()` in `zynthian_engine_pianoteq.py` (ruff F811);
`get_description_parts()` shifts to [bank, preset] for a processor without name and no title, and
`get_description(n)` joins empty parts into blank lines; the Qt selector doesn't keep the
neighbours of the selection in view (Tk does, #1863 extends it to resizes).

## Checks

- Markers after the rebase: 01 45025fc0a, 03 e60d232b3, 05 d15a46ab3, 06 236415a4e, 07 504a79b1e,
  08 2d57cbe34, 09 35e776d98, 10 ee862f2a7 (unchanged by the follow-ups, which sit above).
- `strand-check.sh origin/tomita strand/10-docs <markers>`: ok (01: 73 commits; 03: 46; 05: 53;
  06: 31; 07: 286; 08: 14; 09: 47; 10: 40). Above 10: the 19 unplaced commits, the 4 follow-ups,
  these notes.
- No Claude-Session lines in 01; 01 sits directly on tomita 314e5a05.
- `ruff check --select F` (by file, rule and message) against main 59bc0dac2: 719 → 720, nothing
  of ours: the new one is upstream's F811 (`get_name` twice in `zynthian_engine_pianoteq.py`).
- The host had no OpenGL (kernel 7.3.1 running, its modules gone after an update): the VMs were
  started with `run_qemu.sh -n` (software rendering in the guest), by hand with the scripts'
  arguments; `test_vm.sh` and `qemu_compare.sh` then used the running VMs.
- Tests in a test VM of its own (`/mnt/ssd860/qemu/rebase-1201-test`, port 2282, deleted
  afterwards): `run default` at the 01 top: 1152 passed, 5 skipped, 30 xfailed; at the 05 top:
  1290 passed, 6 skipped, 30 xfailed. `run all` at the top (these notes): default 1655 passed,
  42 skipped, 30 xfailed; gui 1659 passed, 38 skipped, 30 xfailed; native 375 passed, 17 xfailed.
- Qt UI in a compare pair of its own (`/mnt/ssd860/qemu/rebase-1201-compare`, SSH 2286/2287,
  webconf 8186/8187, websocket 8434/8435, deleted afterwards), the branch synced with
  `sync_ui.sh -V -R`, `ZYNTHIAN_QT_THEME=enterprise`: starts, the enterprise theme (Antonio, the
  LCARS frame) shown, "900-Test/001-Parity Test" loads (Dexed, MiniOPL3, Fabla). Websocket: with
  the setup's line the Qt UI listens on 0.0.0.0 (warning logged) and `tools/zynctl.sh --host
  127.0.0.1 --port 8434 state` answers; without it 127.0.0.1, the forward is reset, and `--url
  ws://127.0.0.1:8186/zynws` (webconf started) answers; `qemu_compare.sh start` adds the line
  again. Mixer labels: Dexed on bank 2 "DX7II_FD-Voice32-B", preset "BopBass" shows "BopBass"
  (bank/preset too wide) in enterprise, classic and v4 (vertical label), MiniOPL3 "None" (a bank
  named None, as Tk). Pianoteq isn't in the image: its "PT: <instrument>" label not checked.
