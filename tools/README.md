# tools/

Developer tools for zynthian-ui: VMs, devices, tests, plugins, demos. Each script's own usage text
(`-h`) is the reference; this page says which category a script belongs to.

**New scripts go into a category subdirectory** (`tools/<category>/`, e.g. `tools/performance/`),
with a README there if it needs more than its usage text. The scripts below stay where they are:
docs, memory notes and other sessions use their paths. Shared shell helpers (`common.sh`,
`vm_common.sh`) stay at the top for both.

## VMs (QEMU)

- `vm_new.sh`: a test VM in seconds, a copy-on-write overlay of the base (Arch by default, `--testing` for dev builds)
- `vm_base.sh`: the base VMs the overlays start from (maintainer only)
- `vm_common.sh`: shared VM functions (directories, ports, start/stop), sourced
- `run_qemu.sh`: run zynthian's QEMU image on this desktop (KVM, virgl, PipeWire)
- `qemu_setup.sh`: one-time setup of a running QEMU VM for scripted use (SSH key, ...)
- `qemu_compare.sh`: upstream (Tk) and the Qt port side by side in two VMs
- `test_vm.sh`: the VM for zynthian-ui's test suite (setup, sync, run)
- `zynthianos_vm.sh`: upstream's virtual zynthian (Debian + ZynthianOS) in a VM
- `zynthianos_base.sh`: the read-only ZynthianOS base images

## Devices: deploy, sync, control

- `common.sh`: the target options of the tools (`-H`, `-u`, `-V`, `--vm NAME`), sourced
- `sync_ui.sh`: copy this checkout's Python code into an installed zynthian-ui (`-R` restarts the UI)
- `sync_anton.sh`: build and install Anton (libanton, AntonWidget) from a local checkout
- `restart_ui.py`: the UI restart behind `sync_ui.sh -R`
- `switch_ui.sh`: switch a device or VM (Arch or Nura) between the zynthian-ui packages, zyncoder with them
- `device_update.sh`: check Nura devices for updates and apply them
- `ease/nura-test-build.sh`: build Nura packages of zynthian-ui, zyncoder, anton-ctrl, clapjack from pushed commits in CI and install them on a device (before merging)
- `zynctl.sh`: drive a UI over its websocket (CUIAs, screen state as text)
- `zyninject.sh`: run a Python script inside the running zynthian
- `show_screen.py`: (zyninject) show a screen
- `screenshot.sh`: a screenshot of the kiosk session
- `zynthianos-try-qt.sh`: try the Qt UI port on ZynthianOS

## Tests and checks

- `test_factory_snapshots.py`: load snapshots and check their engines and presets
- `scale_audit.py`: text that doesn't grow with the screen scaling
- `qml_preview.py`: render a QML scene offscreen to a PNG
- `anton_layout_fixture.py`: the test fixture of `zyngine/anton_layout.py`

## Performance measurement (CPU, timing)

- `perf_profile.sh`: `perf` recording of zynthian and Xwayland
- `profile_idle.py`, `profile_screen.py`: (zyninject) profile the idle UI, a screen switch
- `screen_timing.py`, `qt_switch_timing.sh`: screen switch times (Tk, Qt)
- `thread_cpu.sh`: CPU per thread of zynthian, the compositor and the engines
- `display_bench.sh`: how fast frames reach a display panel

## Plugins (LV2)

- `rescan_plugins.sh`, `rescan_plugins.py`: rescan the LV2 plugins (zynthian stopped), enable some
- `lv2_coverage.py`: which default-enabled plugins are installed and load
- `lv2_widget_designations.py`: plugins whose ports select the envelope, filter or drawbar widgets

## Performances (demo and test snapshots)

- `performance/`: `make_performance.sh` builds a snapshot from a YAML spec inside a running zynthian,
  through the UI's code paths, verifies and saves it ([performance/README.md](performance/README.md),
  the skill `.claude/skills/zynthian-performance`)

## Git, strands, CI

- `dev-integrate.sh`: put a finished feature branch on dev, mark it (`feature/NAME`)
- `push-strands.sh`: push the strand markers as a stack of draft PRs
- `strand_pr_body.py`: a strand PR's body
- `nura-dispatch.sh`: CI: start a package build in nura-builds (or another builder)
- `ease/`: the fork's history and rebase tools: strand-check/place/changelog, the changelog
  and snapshot tools, refactor_report.py (moved code, lost upstream changes), conflict_map.py
  (which of our commits an upstream range hits, conflict forecast) ([ease/README.md](ease/README.md))
