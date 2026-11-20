# Changelog: 09-devtools, developer tools

What strand 09 of `main` changes, newest entry first: `tools/` (test VM, QEMU VMs, syncing to
devices, profiling, screenshots) and its docs. File-disjoint from the code strands. Marker
`strand/09-devtools`; this file is the strand's last commit (see [README.md](README.md)).

## 2026-12-03: VM tooling: the UI websocket through the port forward (ZYNTHIAN_UI_WS_BIND); tools/zynthianos-try-qt.sh, the Qt port on a ZynthianOS install

- `0b55f6c10` VM tooling: the UI websocket reachable through the port forward (ZYNTHIAN_UI_WS_BIND)
- `988d9aa9d` tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- `c00dfa25d` zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server

## 2026-11-28: VM tools: ALSA sequencer queues on the 1 ms system timer; tools/push-strands.sh: the strands as draft PRs in the fork

- `6809b39f1` VM tools: ALSA sequencer queues on the 1 ms system timer in the VMs
- `5f39e5afc` tools/push-strands.sh: the strand markers as a stack of draft PRs in the fork

## 2026-11-28: VM tools: ZYN_VM_BASE for the VM directories (the external drive), 800x480 by default; docs

- `5dc423951` docs: qemu-testing: VM directories on the external drive (/mnt/ssd860/qemu), reuse the existing VM pairs
- `244e7d52f` VM tools: 800x480 (the V5 kit's display) as run_qemu.sh's default screen, as qemu_compare.sh; docs
- `736bab66d` VM tools: default directories from ZYN_VM_BASE (the VM drive; unset: ~/.cache), no ~/.cache symlinks; docs

## 2026-11-28: tools: switch_ui.sh testing (zynthian-ui-testing); zynctl.sh, the zynthian-operator client through uv

- `6e530d630` switch_ui.sh: testing (zynthian-ui-testing, the testing branch)
- `69d2c005f` tools/zynctl.sh: the zynthian-operator client through uv

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: test VM: py3-jsonschema for upstream's zynseq schema tests

- `da10b447a` test_vm.sh: py3-jsonschema for upstream's zynseq schema tests

## 2026-11-26: VM tools: clear errors for missing OpenGL and taken ports, run_qemu.sh -s grows a disk, zynthianos_vm.sh native rebuilds

- `ed2a0d2be` zynthianos_vm.sh: every run-tests mode rebuilds the native libraries first
- `5818a4c0c` VM tools: missing OpenGL and taken ports are clear errors
- `6d90f48a8` run_qemu.sh: -s grows an existing, smaller disk

## 2026-11-21: VM tools: no firewall in the VMs, zynthianos_vm.sh sync/run-tests, qemu_compare.sh no longer upgrades on every start

- `a8519ef79` QEMU VMs: no firewall (nftables stopped and masked)
- `91a760ebf` zynthianos_vm.sh: sync and restore write changed files with a new mtime and keep root ownership; run-tests native rebuilds
- `9376c0372` qemu_compare.sh: setup waits for the VM's sshd before the key login check

## 2026-11-20: VMs forward the UI websocket

- `eed448017` tools: forward the UI websocket (8370) of the QEMU VMs

## 2026-11-20: the strand when the changelog started

31 commits on strand 07, written 2026-11-03 to 2026-11-19.

- **Test suite VM:** `tools/test_vm.sh`, a QEMU VM that runs the test suite (never on the host)
  (`eacff28b5`, `479c5db01`). Docs: [test-vm.md](../test-vm.md).
- **QEMU VMs:** run_qemu.sh, qemu_compare.sh (upstream's Tk UI and the Qt UI side by side), VM-to-VM
  LAN without root, a VM with upstream's own x86_64 ZynthianOS (`87c96102f`, `ae6992f42`,
  `b4a04f8b4`, `55a1aae5b`, `a61a98075`). Docs: [qemu-testing.md](../qemu-testing.md),
  [zynthianos-vm.md](../zynthianos-vm.md).
- **Devices:** sync_ui.sh (with -R: restart only the UI, checked; -q: QML only), switch_ui.sh,
  zyninject.sh, show_screen.py (`081644a16`, `b19863702`, `10c32716e`, `521c1062f`, `a36eb7c9c`,
  `851ccdece`).
- **Measuring:** profiling and screenshot tools, screen_timing.py, display_bench.sh, Qt start-up
  (`be2d3baea`, `876ca4556`, `c1d6c779c`, `23f673a70`). Docs:
  [performance-measurement.md](../performance-measurement.md).
- **Other:** factory snapshot test, lv2_widget_designations.py, references to the Nura packaging in
  nura-builds (`bd37f9b8c`, `84f837214`, `417ec78fe`).
