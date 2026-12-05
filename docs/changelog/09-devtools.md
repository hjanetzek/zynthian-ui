# Changelog: 09-devtools, developer tools

What strand 09 of `main` changes, newest entry first: `tools/` (test VM, QEMU VMs, syncing to
devices, profiling, screenshots) and its docs. File-disjoint from the code strands. Marker
`strand/09-devtools`; this file is the strand's last commit (see [README.md](README.md)).

## 2026-12-05: VM tools: a versioned base VM with copy-on-write test VMs; CI: zynthian-ui-testing and release builds dispatched to nura-builds

- `39732c861` run_qemu.sh: boot qcow2 disks in place, -F only downloads the image
- `e3e41bd12` VM tools: a versioned base VM and copy-on-write test VMs (vm_base.sh, vm_new.sh)
- `998efb951` qemu_compare.sh: -b, a pair of overlays of the base VM
- `285e2c36d` docs: the base VM, overlays and the refresh protocol
- `f356713a8` CI: a push to testing has nura-builds build the zynthian-ui-testing package
- `639008684` CI: a push to main has nura-builds release the zynthian-ui package, then moves packaged

## 2026-12-03: VM tooling: the UI websocket through the port forward (ZYNTHIAN_UI_WS_BIND); tools/zynthianos-try-qt.sh, the Qt port on a ZynthianOS install

- `cf7f116ee` VM tooling: the UI websocket reachable through the port forward (ZYNTHIAN_UI_WS_BIND)
- `8089357f5` tools: zynthianos-try-qt.sh, the Qt port on a ZynthianOS install and back
- `f4dc94d69` zynthianos-try-qt.sh: stop without the zombie wait, no revert, websocket-server

## 2026-11-28: VM tools: ALSA sequencer queues on the 1 ms system timer; tools/push-strands.sh: the strands as draft PRs in the fork

- `1b209bc73` VM tools: ALSA sequencer queues on the 1 ms system timer in the VMs
- `fd0bba747` tools/push-strands.sh: the strand markers as a stack of draft PRs in the fork

## 2026-11-28: VM tools: ZYN_VM_BASE for the VM directories (the external drive), 800x480 by default; docs

- `db1df4302` docs: qemu-testing: VM directories on the external drive (/mnt/ssd860/qemu), reuse the existing VM pairs
- `a672514c5` VM tools: 800x480 (the V5 kit's display) as run_qemu.sh's default screen, as qemu_compare.sh; docs
- `8c79713d3` VM tools: default directories from ZYN_VM_BASE (the VM drive; unset: ~/.cache), no ~/.cache symlinks; docs

## 2026-11-28: tools: switch_ui.sh testing (zynthian-ui-testing); zynctl.sh, the zynthian-operator client through uv

- `da795f85d` switch_ui.sh: testing (zynthian-ui-testing, the testing branch)
- `af564c0a0` tools/zynctl.sh: the zynthian-operator client through uv

## 2026-11-26: rebased onto tomita e2f423d33: no conflicts; see rebase-onto-tomita-2026-11-26.md

## 2026-11-26: test VM: py3-jsonschema for upstream's zynseq schema tests

- `aacd277fd` test_vm.sh: py3-jsonschema for upstream's zynseq schema tests

## 2026-11-26: VM tools: clear errors for missing OpenGL and taken ports, run_qemu.sh -s grows a disk, zynthianos_vm.sh native rebuilds

- `e43f387ab` zynthianos_vm.sh: every run-tests mode rebuilds the native libraries first
- `08b508efa` VM tools: missing OpenGL and taken ports are clear errors
- `c11794e17` run_qemu.sh: -s grows an existing, smaller disk

## 2026-11-21: VM tools: no firewall in the VMs, zynthianos_vm.sh sync/run-tests, qemu_compare.sh no longer upgrades on every start

- `8cf6f8db6` QEMU VMs: no firewall (nftables stopped and masked)
- `2da34fbe0` zynthianos_vm.sh: sync and restore write changed files with a new mtime and keep root ownership; run-tests native rebuilds
- `b6c9997b9` qemu_compare.sh: setup waits for the VM's sshd before the key login check

## 2026-11-20: VMs forward the UI websocket

- `b8ba534a3` tools: forward the UI websocket (8370) of the QEMU VMs

## 2026-11-20: the strand when the changelog started

31 commits on strand 07, written 2026-11-03 to 2026-11-19.

- **Test suite VM:** `tools/test_vm.sh`, a QEMU VM that runs the test suite (never on the host)
  (`741b66787`, `5b6338c78`). Docs: [test-vm.md](../test-vm.md).
- **QEMU VMs:** run_qemu.sh, qemu_compare.sh (upstream's Tk UI and the Qt UI side by side), VM-to-VM
  LAN without root, a VM with upstream's own x86_64 ZynthianOS (`a1ee08920`, `cd5bb31e1`,
  `a82ea4b99`, `49b568547`, `4194f36b6`). Docs: [qemu-testing.md](../qemu-testing.md),
  [zynthianos-vm.md](../zynthianos-vm.md).
- **Devices:** sync_ui.sh (with -R: restart only the UI, checked; -q: QML only), switch_ui.sh,
  zyninject.sh, show_screen.py (`891f02717`, `1556d4c56`, `fec44eeee`, `0b5d760e4`, `814c7d6cf`,
  `34c4044e8`).
- **Measuring:** profiling and screenshot tools, screen_timing.py, display_bench.sh, Qt start-up
  (`7bee67a5b`, `e9981f25a`, `e79cede56`, `ddab1ce6a`). Docs:
  [performance-measurement.md](../performance-measurement.md).
- **Other:** factory snapshot test, lv2_widget_designations.py, references to the Nura packaging in
  nura-builds (`a6b209f7c`, `ff2886b64`, `839b3b69b`).
