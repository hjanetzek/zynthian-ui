# Changelog: devtools, developer tools

What strand devtools of `main` changes, newest entry first: `tools/` (test VM, QEMU VMs, syncing to
devices, profiling, screenshots) and its docs. File-disjoint from the code strands. Marker
`strand/devtools`; this file is the strand's last commit (see [README.md](README.md)).

## 2026-12-15: tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

- `5e23753c5` tests: children of the private jackd keep LD_LIBRARY_PATH (Arch test VM)

## 2026-12-15: Arch VMs by default, run_qemu.sh boots the public Arch image; VM websocket never on 8370

- `224c84ad2` CI comments: a main push builds packages and the image, it is no release
- `6946908c4` switch_ui.sh -h: testing is built on each push to testing; qt is the releases' package
- `e01ca93c9` qemu-testing.md: zynthian-latest is the newest build, releases are cut in zynthian-ease
- `4933a37a3` VM tools: the UI websocket never on host port 8370 (a zynthian on this desktop uses it)
- `b2213c8d0` vm_new.sh --distro arch: Arch VMs through arch-builds' tools/vm.sh
- `86b24dab0` Device tools: --vm NAME for overlay VMs; sync_ui.sh on Arch
- `5e3728d58` zynctl.sh --vm NAME: the websocket port of an overlay VM
- `ab530438d` test_vm.sh --distro arch: the test suite in an Arch overlay
- `0e42f0934` docs: Arch VMs (qemu-testing.md, test-vm.md)
- `cb9062b9c` vm_common.sh: older Arch overlays (vm.env without VARIANT=) are Arch too
- `e4fd9126e` run_qemu.sh, qemu_setup.sh, qemu_compare.sh: Nura only, say so
- `88048eb2e` vm_base.sh: Arch by default (arch-builds' vm.sh base --variant zynthian)
- `761366a68` vm_new.sh, test_vm.sh: Arch by default, Nura with --distro nura
- `13c2dda8c` docs: Arch as the VM tools' default (qemu-testing.md, test-vm.md, tests/README.md)
- `d042318d6` VM tools: pass --distro nura to run_qemu.sh (test_vm.sh, qemu_compare.sh, vm_base.sh -F, start_vm)
- `a92ac3c4f` run_qemu.sh: arch-builds' public Arch image by default (sha256 checked, a copy booted), Nura with --distro nura
- `544208702` qemu_setup.sh: the Arch image too (detected; ws bind in /etc/default/zynthian, no firewall step)
- `cc7e04378` docs: run_qemu.sh's public Arch image (qemu-testing.md "Try the public image"), --distro nura in the Nura examples
- `42b73ae6d` run_qemu.sh: the screen size via SMBIOS for the Arch image too

## 2026-12-13: push-strands.sh: strand names without numbers (strand/<name>, an exact name as argument)

- `2b04e970f` push-strands.sh: strand names without numbers (strand/<name>, an exact name as argument)

## 2026-12-13: QEMU: the image password, the websocket through webconf's bridge, PipeWire audio only with the backend; qemu-testing.md

- `1f06c47ed` tools: qemu_setup.sh: the image password raspberry, then 147147 (nura-builds images since 2026-11-17)
- `424320f1f` tools: run_qemu.sh: the websocket through webconf's bridge on a fresh image
- `165acdad0` docs: qemu-testing.md: the image's password, ports, qcow2 and rebuilds; no 50_zynthian-multi.nft
- `0063c60ab` tools: run_qemu.sh: PipeWire audio only if QEMU has the backend

## 2026-12-13: rescan_plugins: compare only the LV2 plugins (Anton's entries showed up as removed)

- `501ca1f2b` rescan_plugins: compare only the LV2 plugins (Anton's entries showed up as removed)

## 2026-12-13: tools/rescan_plugins.sh: rescan the LV2 plugins, enable new ones by pattern

- `101574733` tools/rescan_plugins.sh: rescan the LV2 plugins, enable new ones by pattern

## 2026-12-13: push-strands.sh: the strand order from history (09 sits below 07)

- `ac9e574f1` push-strands.sh: the strand order from history, not the numbers

## 2026-12-13: moved below 07-qt (right after 06), so tools/ exists before the Qt strand; its Qt-specific commits moved up into 07 (tools/ and qml_preview.py, zynthianos-try-qt.sh, the Qt port plan's and power control's part of the Nura packaging note); placed from dev: CI dispatch to arch-builds, performance-measurement

- `dc781fe04` docs: performance-measurement: preview_qt.sh on run_checkout.sh, scale 1.5
- `0ab3ee2fc` CI: zynthian-ui-testing and release builds dispatched to arch-builds too

## 2026-12-05: VM tools: a versioned base VM with copy-on-write test VMs; CI: zynthian-ui-testing and release builds dispatched to nura-builds

- `ff0d6a1ec` run_qemu.sh: boot qcow2 disks in place, -F only downloads the image
- `cc2bd02c0` VM tools: a versioned base VM and copy-on-write test VMs (vm_base.sh, vm_new.sh)
- `487a76589` qemu_compare.sh: -b, a pair of overlays of the base VM
- `7f23c4838` docs: the base VM, overlays and the refresh protocol
- `5e6722763` CI: a push to testing has nura-builds build the zynthian-ui-testing package
- `198aeacc4` CI: a push to main has nura-builds release the zynthian-ui package, then moves packaged

## 2026-12-03: VM tooling: the UI websocket through the port forward (ZYNTHIAN_UI_WS_BIND); tools/zynthianos-try-qt.sh, the Qt port on a ZynthianOS install

- `573ce434d` VM tooling: the UI websocket reachable through the port forward (ZYNTHIAN_UI_WS_BIND)
- (moved to 07-qt on 2026-12-13) tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- (moved to 07-qt on 2026-12-13) zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server

## 2026-11-28: VM tools: ALSA sequencer queues on the 1 ms system timer; tools/push-strands.sh: the strands as draft PRs in the fork

- `22ebb38ae` VM tools: ALSA sequencer queues on the 1 ms system timer in the VMs
- `5f262d157` tools/push-strands.sh: the strand markers as a stack of draft PRs in the fork

## 2026-11-28: VM tools: ZYN_VM_BASE for the VM directories (the external drive), 800x480 by default; docs

- `fa1674d91` docs: qemu-testing: VM directories on the external drive (/mnt/ssd860/qemu), reuse the existing VM pairs
- `719bef31f` VM tools: 800x480 (the V5 kit's display) as run_qemu.sh's default screen, as qemu_compare.sh; docs
- `389ff1c5d` VM tools: default directories from ZYN_VM_BASE (the VM drive; unset: ~/.cache), no ~/.cache symlinks; docs

## 2026-11-28: tools: switch_ui.sh testing (zynthian-ui-testing); zynctl.sh, the zynthian-operator client through uv

- `ad3720dc9` switch_ui.sh: testing (zynthian-ui-testing, the testing branch)
- `73e910e52` tools/zynctl.sh: the zynthian-operator client through uv

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: test VM: py3-jsonschema for upstream's zynseq schema tests

- `efc289dc9` test_vm.sh: py3-jsonschema for upstream's zynseq schema tests

## 2026-11-26: VM tools: clear errors for missing OpenGL and taken ports, run_qemu.sh -s grows a disk, zynthianos_vm.sh native rebuilds

- `eceae4d8b` zynthianos_vm.sh: every run-tests mode rebuilds the native libraries first
- `f14822bc8` VM tools: missing OpenGL and taken ports are clear errors
- `3772d7129` run_qemu.sh: -s grows an existing, smaller disk

## 2026-11-21: VM tools: no firewall in the VMs, zynthianos_vm.sh sync/run-tests, qemu_compare.sh no longer upgrades on every start

- `9c59d9bc2` QEMU VMs: no firewall (nftables stopped and masked)
- `86cd75760` zynthianos_vm.sh: sync and restore write changed files with a new mtime and keep root ownership; run-tests native rebuilds
- `c20d757ae` qemu_compare.sh: setup waits for the VM's sshd before the key login check

## 2026-11-20: VMs forward the UI websocket

- `d974f3784` tools: forward the UI websocket (8370) of the QEMU VMs

## 2026-11-20: the strand when the changelog started

31 commits on strand 07, written 2026-11-03 to 2026-11-19.

- **Test suite VM:** `tools/test_vm.sh`, a QEMU VM that runs the test suite (never on the host)
  (`ff81c3ceb`, `3707af229`). Docs: [test-vm.md](../test-vm.md).
- **QEMU VMs:** run_qemu.sh, qemu_compare.sh (upstream's Tk UI and the Qt UI side by side), VM-to-VM
  LAN without root, a VM with upstream's own x86_64 ZynthianOS (`ab63cdd7a`, `8410ce5a6`,
  `309c8a6b4`, `9992d8e25`, `2498e526e`). Docs: [qemu-testing.md](../qemu-testing.md),
  [zynthianos-vm.md](../zynthianos-vm.md).
- **Devices:** sync_ui.sh (with -R: restart only the UI, checked; -q: QML only), switch_ui.sh,
  zyninject.sh, show_screen.py (`8c54d313d`, `5787b7296`, `8597b8489`, `fee048e04`, `7e55f655f`,
  `cb6f77533`).
- **Measuring:** profiling and screenshot tools, screen_timing.py, display_bench.sh, Qt start-up
  (`a42febb7f`, `33d0b20f1`, `e851634a5`, `e9107fbea`). Docs:
  [performance-measurement.md](../performance-measurement.md).
- **Other:** factory snapshot test, lv2_widget_designations.py, references to the Nura packaging in
  nura-builds (`e4e0dfbe3`, `6bb4865c4`, `acebf21c7`).
