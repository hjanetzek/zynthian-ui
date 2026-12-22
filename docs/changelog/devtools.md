# Changelog: devtools, developer tools

What strand devtools of `main` changes, newest entry first: `tools/` (test VM, QEMU VMs, syncing to
devices, profiling, screenshots) and its docs. File-disjoint from the code strands. Since
2026-12-15 devtools is the branch `devtools`, which keeps the full history and is never rewritten
(entries are new commits); main carries it as one snapshot commit at its bottom
(`strand/devtools`, "devtools: snapshot of the devtools branch", on tomita) plus between rebases
an update commit below the docs snapshot (see [README.md](README.md)). Hashes here name commits of
this branch.

## 2026-12-22: VM owners and purposes, vm_new.sh --testing / --test-plugins / --factory-content, switch_ui.sh on Arch, dev-integrate.sh, CI against the fork's zyncoder (ease / testing), clangd and Pyright config, tools/README.md (phase 2 of the 2026-12-22 tomita rebase, from dev)

- `d3bd98c63` VM tools: descriptive names, an owner and a purpose for every new VM
- `a5350792c` VM tools: owner and purpose from qemu_compare.sh, test_vm.sh and the base work VMs
- `312717914` docs: qemu-testing.md: VM names, owners and purposes; list and idle
- `8a867b0b3` docs: test-vm.md, tests/README.md, zynthianos-vm.md: VM owners and purposes
- `6ef45ab94` VM tools: VM_PURPOSE as --purpose's default too, as arch-builds' vm.sh (eecf0ca)
- `2f4634b39` rescan_plugins.sh --vm NAME: the VM, not this desktop
- `f0d151778` docs: the forks' branch nura is ease now (zyncoder, zynthian-webconf)
- `bb6ab4651` vm_new.sh: --testing and testing NAME install arch-builds' testing packages (Arch)
- `294507659` docs: vm_new.sh --testing for UI checks of dev work; why test_vm.sh has none
- `f8b9a12c2` vm_new.sh --testing: anton-ctrl from arch-builds' anton-ctrl-testing repository too
- `92ab55e18` dev-integrate.sh: feature branches onto dev with their name kept (git notes features)
- `2252adb22` dev-integrate.sh: feature markers (feature/NAME branches) instead of git notes
- `fc696c59a` clangd and Pyright config for editors and Claude Code's code intelligence
- `a4a5cddd7` Pyright: typeCheckingMode off (syntax errors and undefined names), as ruff
- `808f2d70b` sync_ui.sh -h: it deploys the checkout it lives in, not the current directory
- `1273cbb22` tools: README with the scripts by category; new scripts go into category subdirectories
- `fba9a3689` CI: build the native router from zyncoder's tomita branch (moved here from strand upstream, where it was `0d91c01c7`: the workflow is devtools')
- `81f255c05` CI: build the native libraries against the fork's zyncoder (ease), as the packages
- `d1f8ec827` CI: zyncoder testing for dev/testing, ease for main and the strand PRs
- `484b4ffb9` switch_ui.sh: Arch and Nura, zyncoder along with the UI
- `a5aa11323` docs: switch_ui.sh on Arch, zyncoder-testing in the testing packages
- `0ab6ebd8f` switch_ui.sh: away from testing also blocks zynthian-ui-testing on Nura
- `89bae97f7` tools/vm_new.sh: --test-plugins and --factory-content (Arch and Nura)
- `0da62515a` tools/vm_common.sh: the test plugins' Nura versions: package names only
- `c6d03b0f4` tools/vm_new.sh: count the factory content from its -l list only
- `884533fad` docs: test VMs' test plugins and factory content (vm_new.sh --test-plugins, --factory-content)
- `3dcac38c6` tools/vm_new.sh: --factory-content's help: the measured time
- `16d8d6b73` gitignore: agent worktrees in .claude/worktrees
- `afdafdc08` test_vm.sh: zyncoder and zynthian-data next to the main checkout too
- `020ae56d7` gitignore: the agent worktrees entry after the editor entries

## 2026-12-18: ZynthianOS VMs: versioned bases and overlays (vm_base.sh / vm_new.sh --distro zynthianos), zynthianos_vm.sh --vm NAME, zynctl.sh via webconf, KasmVNC, docs

- `6645a209a` vm_common.sh: distro zynthianos, its base dir and port allocator
- `a4735a949` zynthianos_vm.sh: --vm NAME for overlays of the ZynthianOS base; wait, update, setup-tests
- `506eb6a83` vm_base.sh --distro zynthianos: versioned ZynthianOS bases
- `7a00ded52` vm_new.sh --distro zynthianos: ZynthianOS overlays
- `4348a569d` --vm NAME of a ZynthianOS VM: zynctl.sh via webconf's /zynws; the port's tools refuse it
- `01cad4afd` docs: ZynthianOS base and overlays for agents
- `b51612e11` ZynthianOS VMs: KasmVNC without its WebCodecs video stream; base versions never reuse a name

## 2026-12-17: Arch VM tools: run_qemu.sh --desktop, qemu_compare.sh on Arch, vm_new.sh ports, vm_base.sh's Nura refresh

- `24a94e7e9` vm_new.sh port NAME [ssh|web|ws]: the web and websocket ports too
- `e12e79af8` run_qemu.sh, qemu-testing.md: the Arch image reads the screen size from arch-builds 98b7746 on
- `84e35dd95` vm_base.sh: the Nura refresh names the distro for qemu_setup.sh, one retry, its errors logged
- `839b9b967` qemu_setup.sh --desktop: Slate, touch DAW layout and the software pointer, with the password only
- `4651a1c90` run_qemu.sh --desktop: a desktop trial (1280x800, qemu_setup.sh --desktop in the background)
- `a96284a19` docs/qemu-testing.md: run_qemu.sh --desktop and where its settings live
- `107b82267` qemu-testing.md: Nura's image is only built weekly for the builder VMs, no qcow2 any more
- `d6098ea63` qemu_compare.sh: Arch as the default distro (--distro nura: the Nura pair as before)
- `09e00914c` qemu-testing.md: side by side on Arch (compare pair 1), the Nura pair as a subsection
- `0181eddb4` qemu_compare.sh: Arch's setup marker and pacman log inside the overlay directory

## 2026-12-15: devtools is a branch that keeps its history (never rewritten); main has it as a snapshot commit at the bottom of the strands, so every strand (and its CI) has the tools; the jackd test harness fix moved to strand upstream, the Nura-packaging pointer of desktop/setup_desktop.sh to strand port, the uniwidgets name of the QEMU setup came here from qt; push-strands.sh pushes the branches devtools and docs too

- `35fb32238` qemu_setup.sh, qemu-testing.md: uniwidgets.hook, the widget library's new name
- `0c90389e7` push-strands.sh: snapshot strands; the branches devtools and docs pushed too (fast-forward only)

## 2026-12-15: tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

- tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM): moved to strand upstream on 2026-12-15 (a test harness fix for any distro)

## 2026-12-15: Arch VMs by default, run_qemu.sh boots the public Arch image; VM websocket never on 8370

- `452640b25` CI comments: a main push builds packages and the image, it is no release
- `a856883c7` switch_ui.sh -h: testing is built on each push to testing; qt is the releases' package
- `171d31754` qemu-testing.md: zynthian-latest is the newest build, releases are cut in zynthian-ease
- `3b7765c91` VM tools: the UI websocket never on host port 8370 (a zynthian on this desktop uses it)
- `929d1a986` vm_new.sh --distro arch: Arch VMs through arch-builds' tools/vm.sh
- `5263dcec8` Device tools: --vm NAME for overlay VMs; sync_ui.sh on Arch
- `163abd3bd` zynctl.sh --vm NAME: the websocket port of an overlay VM
- `0add062aa` test_vm.sh --distro arch: the test suite in an Arch overlay
- `e0a3f1ecc` docs: Arch VMs (qemu-testing.md, test-vm.md)
- `31b751377` vm_common.sh: older Arch overlays (vm.env without VARIANT=) are Arch too
- `26b1e035f` run_qemu.sh, qemu_setup.sh, qemu_compare.sh: Nura only, say so
- `343fae5b6` vm_base.sh: Arch by default (arch-builds' vm.sh base --variant zynthian)
- `ffa4e48c5` vm_new.sh, test_vm.sh: Arch by default, Nura with --distro nura
- `0301fa458` docs: Arch as the VM tools' default (qemu-testing.md, test-vm.md, tests/README.md)
- `482f40bdf` VM tools: pass --distro nura to run_qemu.sh (test_vm.sh, qemu_compare.sh, vm_base.sh -F, start_vm)
- `54700a8d9` run_qemu.sh: arch-builds' public Arch image by default (sha256 checked, a copy booted), Nura with --distro nura
- `6e1c22b93` qemu_setup.sh: the Arch image too (detected; ws bind in /etc/default/zynthian, no firewall step)
- `b4d864e4c` docs: run_qemu.sh's public Arch image (qemu-testing.md "Try the public image"), --distro nura in the Nura examples
- `39002e5cb` run_qemu.sh: the screen size via SMBIOS for the Arch image too

## 2026-12-13: push-strands.sh: strand names without numbers (strand/<name>, an exact name as argument)

- `5adfecc29` push-strands.sh: strand names without numbers (strand/<name>, an exact name as argument)

## 2026-12-13: QEMU: the image password, the websocket through webconf's bridge, PipeWire audio only with the backend; qemu-testing.md

- `4182a7946` tools: qemu_setup.sh: the image password raspberry, then 147147 (nura-builds images since 2026-11-17)
- `ad321b12e` tools: run_qemu.sh: the websocket through webconf's bridge on a fresh image
- `ce95474ae` docs: qemu-testing.md: the image's password, ports, qcow2 and rebuilds; no 50_zynthian-multi.nft
- `aefba3283` tools: run_qemu.sh: PipeWire audio only if QEMU has the backend

## 2026-12-13: rescan_plugins: compare only the LV2 plugins (Anton's entries showed up as removed)

- `4941d53d1` rescan_plugins: compare only the LV2 plugins (Anton's entries showed up as removed)

## 2026-12-13: tools/rescan_plugins.sh: rescan the LV2 plugins, enable new ones by pattern

- `74143517a` tools/rescan_plugins.sh: rescan the LV2 plugins, enable new ones by pattern

## 2026-12-13: push-strands.sh: the strand order from history (09 sits below 07)

- `3b7f7342f` push-strands.sh: the strand order from history, not the numbers

## 2026-12-13: moved below 07-qt (right after 06), so tools/ exists before the Qt strand; its Qt-specific commits moved up into 07 (tools/ and qml_preview.py, zynthianos-try-qt.sh, the Qt port plan's and power control's part of the Nura packaging note); placed from dev: CI dispatch to arch-builds, performance-measurement

- `c4b1d276f` docs: performance-measurement: preview_qt.sh on run_checkout.sh, scale 1.5
- `61d7b60c0` CI: zynthian-ui-testing and release builds dispatched to arch-builds too

## 2026-12-05: VM tools: a versioned base VM with copy-on-write test VMs; CI: zynthian-ui-testing and release builds dispatched to nura-builds

- `095aca941` run_qemu.sh: boot qcow2 disks in place, -F only downloads the image
- `6215c34f3` VM tools: a versioned base VM and copy-on-write test VMs (vm_base.sh, vm_new.sh)
- `83a75c986` qemu_compare.sh: -b, a pair of overlays of the base VM
- `547b4e540` docs: the base VM, overlays and the refresh protocol
- `234eaf93b` CI: a push to testing has nura-builds build the zynthian-ui-testing package
- `c433177d4` CI: a push to main has nura-builds release the zynthian-ui package, then moves packaged

## 2026-12-03: VM tooling: the UI websocket through the port forward (ZYNTHIAN_UI_WS_BIND); tools/zynthianos-try-qt.sh, the Qt port on a ZynthianOS install

- `094ec5072` VM tooling: the UI websocket reachable through the port forward (ZYNTHIAN_UI_WS_BIND)
- (moved to 07-qt on 2026-12-13) tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- (moved to 07-qt on 2026-12-13) zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server

## 2026-11-28: VM tools: ALSA sequencer queues on the 1 ms system timer; tools/push-strands.sh: the strands as draft PRs in the fork

- `fe0319ff8` VM tools: ALSA sequencer queues on the 1 ms system timer in the VMs
- `790197bfd` tools/push-strands.sh: the strand markers as a stack of draft PRs in the fork

## 2026-11-28: VM tools: ZYN_VM_BASE for the VM directories (the external drive), 800x480 by default; docs

- `c604c7fe9` docs: qemu-testing: VM directories on the external drive (/mnt/ssd860/qemu), reuse the existing VM pairs
- `7a51a316b` VM tools: 800x480 (the V5 kit's display) as run_qemu.sh's default screen, as qemu_compare.sh; docs
- `df12f9774` VM tools: default directories from ZYN_VM_BASE (the VM drive; unset: ~/.cache), no ~/.cache symlinks; docs

## 2026-11-28: tools: switch_ui.sh testing (zynthian-ui-testing); zynctl.sh, the zynthian-operator client through uv

- `996d5eec7` switch_ui.sh: testing (zynthian-ui-testing, the testing branch)
- `7eb96aae8` tools/zynctl.sh: the zynthian-operator client through uv

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: test VM: py3-jsonschema for upstream's zynseq schema tests

- `62b8f6b8d` test_vm.sh: py3-jsonschema for upstream's zynseq schema tests

## 2026-11-26: VM tools: clear errors for missing OpenGL and taken ports, run_qemu.sh -s grows a disk, zynthianos_vm.sh native rebuilds

- `e2a392520` zynthianos_vm.sh: every run-tests mode rebuilds the native libraries first
- `7da04621c` VM tools: missing OpenGL and taken ports are clear errors
- `8040bc843` run_qemu.sh: -s grows an existing, smaller disk

## 2026-11-21: VM tools: no firewall in the VMs, zynthianos_vm.sh sync/run-tests, qemu_compare.sh no longer upgrades on every start

- `f7aa0baf1` QEMU VMs: no firewall (nftables stopped and masked)
- `7979c797e` zynthianos_vm.sh: sync and restore write changed files with a new mtime and keep root ownership; run-tests native rebuilds
- `ce561759b` qemu_compare.sh: setup waits for the VM's sshd before the key login check

## 2026-11-20: VMs forward the UI websocket

- `dbd082fe4` tools: forward the UI websocket (8370) of the QEMU VMs

## 2026-11-20: the strand when the changelog started

31 commits on strand 07, written 2026-11-03 to 2026-11-19.

- **Test suite VM:** `tools/test_vm.sh`, a QEMU VM that runs the test suite (never on the host)
  (`dde434931`, `d60387025`). Docs: [test-vm.md](../test-vm.md).
- **QEMU VMs:** run_qemu.sh, qemu_compare.sh (upstream's Tk UI and the Qt UI side by side), VM-to-VM
  LAN without root, a VM with upstream's own x86_64 ZynthianOS (`603f874b7`, `6f2141ea8`,
  `099abed08`, `3670083de`, `c7b269195`). Docs: [qemu-testing.md](../qemu-testing.md),
  [zynthianos-vm.md](../zynthianos-vm.md).
- **Devices:** sync_ui.sh (with -R: restart only the UI, checked; -q: QML only), switch_ui.sh,
  zyninject.sh, show_screen.py (`4b8e504bf`, `8d8946ae0`, `d298c6612`, `98267d6cd`, `a335c96b1`,
  `2b1853982`).
- **Measuring:** profiling and screenshot tools, screen_timing.py, display_bench.sh, Qt start-up
  (`5dc13572a`, `8a7ac6eb0`, `18bd51aff`, `061daa61a`). Docs:
  [performance-measurement.md](../performance-measurement.md).
- **Other:** factory snapshot test, lv2_widget_designations.py, references to the Nura packaging in
  nura-builds (`08cbdf634`, `cf41eb4f4`, `0fa74f20a`).
