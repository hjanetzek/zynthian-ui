# The test suite VM

zynthian-ui's test suite (`run_tests.sh`, [tests/README.md](../tests/README.md)) runs in a QEMU VM of
its own, not on the developer's machine: `tools/test_vm.sh` creates it, installs what the suite
needs, copies a checkout into it and runs the tests there over SSH. Every mode runs completely there:
the hermetic layers, the Tk tests under xvfb and the native libraries on a private dummy jackd.

**Default: an Arch VM** (since 2026-12-15): an overlay of arch-builds' zynthian base in
`$ZYN_VM_BASE/test-arch`, see [Arch VMs](#arch-vms). Alpine edge's libxml2 soname transition
breaks Nura's package builds, so the Nura VM (`--distro nura` or `ZYN_VM_DISTRO=nura`; the sections
below up to "Rebuild from scratch" describe it) can't follow the current packages. A directory that
already holds a VM keeps its distro: an existing Nura test VM or overlay is used as Nura without
`--distro`.

```sh
cd ~/bastel/github/zynthian-ui-<your worktree>
tools/test_vm.sh setup               # the Arch VM test-arch: created (needs --owner, below) and started if needed
tools/test_vm.sh status              # running? (start / stop)
tools/test_vm.sh sync                # this checkout -> the VM
tools/test_vm.sh run all             # default + gui + native, with a summary per mode
tools/test_vm.sh run gui -k mixer    # one mode, pytest arguments after it
tools/test_vm.sh shell               # a shell in the VM, in the synced tree
```

`test_vm.sh -h` has all options. It works from any checkout or worktree of zynthian-ui (the script
of one checkout can sync another: `test_vm.sh sync DIR`).

**Your own test VM from the base** (agents: preferred over the shared ones), see
[Arch VMs](#arch-vms) (and [below](#a-test-vm-from-the-base) for Nura). A new VM needs a
descriptive name (6-40 characters of a-z 0-9 -, with a hyphen) and says who runs it and why:
`--owner <session>` (or `ZYN_VM_OWNER` / `VM_OWNER`), `--purpose TEXT` (default "test suite");
`-r` keeps the old VM's ([qemu-testing.md](qemu-testing.md#names-owners-purposes)). `tools/vm_new.sh
list` shows every VM's owner, purpose and last activity, `tools/vm_new.sh idle` the running ones
idle for 12 h.

```sh
D=<name>-test                        # a name without /: $ZYN_VM_BASE/<name>-test
tools/test_vm.sh --owner <session> --purpose "<why>" -d $D setup   # Arch overlay, about 25 s to ready
tools/test_vm.sh -d $D sync && tools/test_vm.sh -d $D run all
tools/test_vm.sh -d $D run default -k "qt and layout"   # one mode, pytest arguments after it
tools/vm_new.sh rm $D                # done: kill it and delete the directory
tools/test_vm.sh --distro nura --owner <session> -b -d $D setup   # the same on Nura (a Nura base overlay)
```

## The VM

(The Nura test VM, `--distro nura`; Arch: [Arch VMs](#arch-vms).)

| | |
|---|---|
| Base | zynthian's Nura image (`zynthian-qemu-amd64.img.zst`, the user's download in `~/.cache/nura-builds`) |
| SSH | port **2262** (`ssh -p 2262 user@127.0.0.1`; key login and passwordless sudo) |
| Directory | `/mnt/ssd860/qemu/nura-builds-test` (the VM drive, when mounted), else `~/.cache/nura-builds-test`; `-d DIR` or `NURA_TEST_VM_DIR` |
| Disk | 12 GB sparse, about 4 GB used after setup |
| Resources | 4 GB memory, 8 CPUs (`-m`, `-c`), headless, no sound card |

When the VM drive isn't mounted and `~/.cache/nura-builds-test` has no disk, the script stops with a
message (mount it: `sudo mount /mnt/ssd860`, it is in `/etc/fstab`) instead of creating a new disk in
the home directory. Other VMs on this machine (SSH 2222, 2240, 2242/2243, 2252/2253) belong to the
user and other agents: the script only touches its own directory and port.

Port clashes: other sessions start VM pairs on these ports too (an "electra" pair took 2262/8162).
`start` then stops with the holder, e.g. `host port 2262 (SSH) is taken by PID 1234
(qemu-system-x86, disk .../zynthian-qemu-amd64.img, ports 2262->22 8162->8080)`: take another
port with `-p PORT` or `NURA_TEST_VM_PORT=PORT` (webconf PORT - 2262 + 8162; the same for every
command: `NURA_TEST_VM_PORT=2264 tools/test_vm.sh sync && NURA_TEST_VM_PORT=2264 tools/test_vm.sh run
all`). `tools/run_qemu.sh -l` lists the running VMs and their ports. Without OpenGL on the host
(no render node, e.g. after a kernel update without a reboot) `start` stops with that cause and the
fixes ([qemu-testing.md](qemu-testing.md#troubleshooting)); QEMU's errors from `run.log` are shown
when it doesn't start or exits during the boot.

**Why zynthian's image and not a plain Alpine/postmarketOS one:** the suite imports zynthian's whole
Python stack (lilv, numpy, scipy, PySide6, Tk, JACK-Client, pyliblo3, oyaml, soundfile, ...), and the
Nura zynthian-ui package brings exactly that: Alpine packages as dependencies, and the PyPI modules
Alpine doesn't have vendored in `/usr/share/zynthian/python`. A plain image would need that list
rebuilt by hand and would drift from what the devices run. The kiosk session (zynthian itself,
PipeWire) is switched off: the VM only runs tests.

## What `setup` installs

`test_vm.sh setup` (idempotent; a fresh disk from the image: `test_vm.sh -r setup`, about 1.5 minutes):

- **pytest** with pytest-timeout and pytest-cov, ruff (`py3-pytest*`, `ruff`).
- **Native build**: build-base, cmake, pkgconf, python3-dev, and the headers: pipewire-jack-dev (JACK),
  alsa-lib-dev, liblo-dev, libsndfile-dev, libsamplerate-dev, rubberband-dev, fftw-dev, nlohmann-json.
  zyncoder's sources come from the host (synced next to the tree, see below).
- **GUI tests**: xvfb, xvfb-run, xauth, mesa-dri-gallium, font-dejavu (Tk comes with zynthian-ui).
- **git** (the executable-bit test reads the index, see `sync`), rsync, py3-cffi, py3-cairosvg.
- **jsonschema** (`py3-jsonschema`, with `referencing`): the zynseq state and pattern schema tests
  (`tests/native/zynseq/test_state_schema.py`, upstream 2026-11-23; `requirements-dev.txt` lists it
  for a venv); they skip without it.
- **A venv** `~/zyntest-venv` with the system's modules (`--system-site-packages`), the modules
  zynthian-ui vendors (a `.pth` file for `/usr/share/zynthian/python`), and from PyPI what neither
  has: moderngl-window and pyopengltk (imported by the Tk UI's `zynthian_widget_audio_file.py`).
- **jackd** (next section), and `/etc/profile.d/zyntest.sh` (the venv on `PATH`).
- `tinydm` disabled: no kiosk session.
- No firewall: nftables stopped and masked (as `qemu_setup.sh`, [qemu-testing.md](qemu-testing.md)):
  the forwarded ports (webconf 8162 → 8080) reach the VM.

### jackd

The native tests start a private `jackd --no-realtime -d dummy` (`tests/jacktest.py`, found with
`shutil.which("jackd")`) and talk to it through libjack. On Nura that is a problem twice over:

1. Alpine's `jack` package conflicts with `pipewire-jack` (both own `/usr/lib/libjack.so.0`), and the
   image's zynthian packages depend on pipewire-jack. pipewire-jack's libjack talks to PipeWire, not
   to a jackd.
2. musl's getopt misparses jackd's driver options when the value is a separate argument:
   `-d dummy -r 48000 -p 256` runs with a period of 8192, not 256. With the value attached
   (`-r48000 -p256`) it works. `tests/jacktest.py` passes them separately.

The solution in the VM:

- `jack` is unpacked (`apk fetch`) to **`/opt/jack`**, with a `libjack.so` link (as jack-dev would
  install it: JACK-Client dlopen()s `libjack.so`).
- **`/etc/ld-musl-x86_64.path`** puts `/opt/jack/usr/lib` before `/lib:/usr/local/lib:/usr/lib`: every
  process in the VM loads jack's libjack, also the child processes the tests start with a cleared
  environment (`tests/native/zynmixer/test_exit.py` passes only `PATH`, `JACK_DEFAULT_SERVER` and,
  when set, `LD_LIBRARY_PATH`: `JackTestServer.client_env()`). Nothing in the VM uses PipeWire's JACK.
- **`/usr/local/bin/jackd`**, a wrapper: sets `JACK_DRIVER_DIR=/opt/jack/usr/lib/jack` and attaches
  the separate driver option values before it runs `/opt/jack/usr/bin/jackd`.
- The libraries are compiled against pipewire-jack-dev's headers: the same API and soname.

Removing pipewire-jack and installing jack properly isn't possible without removing zynthian-ui,
zyncoder and the session packages (and with them the Python stack the tests use). `setup` checks the
result: a dummy jackd at 48000 Hz / 256 frames and a JACK-Client client on it. The warning
`Cannot lock down ... memory area (Out of memory)` from jackd is harmless (memlock limit, no realtime).

## `sync` and `run`

`sync [DIR]` copies the checkout (default: the one of the current directory) to
`~/zynthian-ui-test/NAME` in the VM, NAME being its directory name (`-t NAME` for another): every
worktree gets its own tree and its own native build, so several agents can use the VM. Next to the
trees, shared: `~/zynthian-ui-test/zyncoder` (from the checkout's `zyncoder` link or `../zyncoder`;
`build_native.sh` builds libzyncore from it) and `~/zynthian-ui-test/zynthian-data/snapshots` (the
corpus tests). Left out: `.git`, `.gitignore`d files (venv, `__pycache__`, build directories, caches);
the VM's own `tests/native/build` stays. The tree in the VM gets a git index made from the checkout's
(`git ls-files -s`: file modes and blob ids, no history), for `test_cli_scripts.py`'s check of the
committed executable bit.

`run [MODE] [ARGS]` runs `tests/native/build_native.sh` first (incremental with make: a few seconds
when nothing changed; `-B` skips it), then `run_tests.sh` in the VM, streaming the output, with the
exit code of pytest. MODE: `default` (`./run_tests.sh`), `gui`, `native`, or `all` (the three one after
the other and a summary line per mode; exit code: the first failing mode's). The native libraries are
built for every mode, so `default` and `gui` include `tests/native` too: `run gui` alone runs
everything; `all` checks each mode as the README describes it. One run at a time per tree (`flock`).

Always `sync` before `run`: `run` tests what was synced last, not the checkout.

## How long it takes

Measured 2026-11-18 on this desktop (8 vCPUs), from a fresh disk, `run all` on main (4f33b58c):

| Step | Time |
|---|---|
| `-r setup` (fresh disk, packages) | 93 s |
| `sync` | a few seconds |
| native build, first time / unchanged | about 25 s / 2 s |
| `default` | 107 s |
| `gui` | 104 s |
| `native` | 38 s |
| `run all`, first build included | 267 s (about 4.5 min) |

Result there: default 812 passed, 2 skipped, 28 xfailed, 3 failed; gui 814 passed, 28 xfailed,
3 failed; native 249 passed, 13 xfailed, 1 failed. The failures are the three stale xfail markers below.

## Skips by design and known issues

Skips that remain by design:

- `default` mode: `tests/gui/test_tk_infrastructure.py` (2) skip, "no DISPLAY": the
  default mode has no display, by design; `gui` runs them.
- `tests/hardware/` is empty (it would need `ZYNTHIAN_TEST_HARDWARE=1` on a real box).

Known issues (also in the issues log):

- Three strict xfails XPASS on main (4f33b58c), so the suite is red there until their markers are
  removed (test bookkeeping, not the VM): `tests/integration/test_legacy_snapshot.py`
  `test_v0_snapshot_without_note_range_converts` and `test_v0_mod_ui_layer_without_midi_channel_converts`
  (the converter was fixed in 30c3121c), and `tests/native/zynmixer/test_exit.py::test_exit_after_solo_is_clean`
  (the invalid free in mixer.c `end()` was fixed in d850becd: defect 31 is gone).
- One warning per run: moderngl-window imports PyGLM as `glm` (a PendingDeprecationWarning of PyGLM).
- `tests/jacktest.py` passes jackd's driver options as separate arguments, which musl's jackd
  misparses; the VM's wrapper attaches them. On a Nura device with a real jackd the same happens.
- Once, `test_module_imports[zyngine.deconvolve]` timed out (60 s) in the `default` run, inside the
  import of `numpy.testing` (scipy.signal → array_api_compat); it passed in the other modes and alone.
  Not reproduced so far; Alpine's py3-numpy-pyc has no byte code for `numpy/testing`, so that import
  compiles at every run.

## A test VM from the base

(Nura: `--distro nura -b`; an Arch test VM is always an overlay.) `test_vm.sh -b` makes the VM's disk an overlay of the base VM (`tools/vm_new.sh`,
[qemu-testing.md](qemu-testing.md#the-base-vm-fresh-test-vms-in-seconds)) instead of a raw copy of
the image: the base has the current packages and everything `setup-deps` installs, so a new test VM
is ready in seconds and `setup` only adds what changes the session (the library path for jack's
libjack, the jackd wrapper, the profile, the kiosk session off; about 25 s). With `-b` the default
directory is `$ZYN_VM_BASE/test-base`; give each agent its own with `-d`. The ports come from the
directory's `vm.env` (free ones picked at creation; `-p` takes another SSH port), so later commands
need only the same `-d`. A directory with `disk.qcow2` is an overlay for every command, also
without `-b`. `-r` replaces the overlay with a new one of the current base. Without `-b` nothing
changes (the shared VM on 2262, a raw disk).

`setup-deps` installs only the packages, jackd's files (`/opt/jack`) and the venv: what
`tools/vm_base.sh` puts into the base. Measured 2026-12-03 (base zynthian-base-20261203-4, 8
vCPUs): `test_vm.sh -b setup` on a new directory 40 s (overlay to SSH up about 10 s, `setup` 25 s),
`run all` on the vm-base branch (main ebad56eb5 + the base VM tools) 427 s with the first native
build: default 1720 passed, 4 skipped, 30 xfailed; gui 1724 passed, 30 xfailed; native 375 passed,
17 xfailed; no failures. The overlay was 84 MB after that.

## Rebuild from scratch

```sh
tools/test_vm.sh stop
tools/test_vm.sh -r setup            # Arch: a new overlay of the current base; Nura (--distro nura): a fresh disk from the image, then everything installed
tools/test_vm.sh sync && tools/test_vm.sh run all
```

A newer image: download it as `run_qemu.sh --distro nura -u` does (into `~/.cache/nura-builds`), then `-r setup`.

## Arch VMs

The default (`--distro arch` or `ZYN_VM_DISTRO=arch` say it explicitly): the suite runs on Arch
Linux, in an overlay of arch-builds' zynthian base VM ([qemu-testing.md](qemu-testing.md#arch-vms);
arch-builds' `docs/test-vm.md`):

```sh
D=<name>-test                         # $ZYN_VM_BASE/<name>-test; default: $ZYN_VM_BASE/test-arch
tools/test_vm.sh --owner <session> -d $D setup   # vm.sh new --owner --purpose + start, setup-deps, the kiosk off: about 25 s
tools/test_vm.sh -d $D sync && tools/test_vm.sh -d $D run all
tools/vm_new.sh rm $D                 # done
```

The directory's `vm.env` (`VARIANT=`) marks it as an Arch VM. `start`, `stop`, `-r` (a new
overlay), `setup-deps` go to arch-builds' `tools/vm.sh`; `-b` is implied; `-p` and `-i` are Nura
only (refused; the ports: SSH 2600+N, from `vm.env`); `-m`/`-c` only when given (else vm.sh's 6G,
4 CPUs). `sync`, `run` and `shell` are the same as on Nura. The base is refreshed by the main
session after releases (`tools/vm_base.sh refresh`), not by agents.

No `--testing` here (unlike `vm_new.sh --testing`, [qemu-testing.md](qemu-testing.md#testing-packages-ui-checks-of-dev-work)):
the suite runs from the synced tree and builds its native libraries in the guest, so the
installed zynthian-ui package (release or testing) isn't what it tests. Newer arch-builds
dependencies (e.g. uniwidgets) if a test needs them: `tools/vm_new.sh testing $D` installs the
testing packages and upgrades the arch-builds ones; it leaves the kiosk session stopped.

What differs from the Nura test VM:

- **Dependencies in the base**: arch-builds' `tools/vm-zynthian-setup.sh deps` (Arch's names for the
  list above), the venv `~/zyntest-venv` and `/etc/profile.d/zyntest.sh` as here. `setup` runs
  `vm.sh setup-deps` again (checks a private jackd) and disables greetd (the kiosk session), as
  `tinydm` on Nura; PipeWire keeps running (a lingering user service). Run pytest as the venv's
  `python3 -m pytest` (`run_tests.sh` does): `/usr/bin/pytest` is the system Python's.
- **jackd**: jack2 unpacked in `/opt/jack` (it conflicts with pipewire-jack), the wrapper
  `/usr/local/bin/jackd`, but **not global**: clients of the private jackd need
  `. /opt/jack/env.sh` (`LD_LIBRARY_PATH=/opt/jack/usr/lib`, `JACK_DRIVER_DIR`), else they load
  pipewire-jack's libjack and talk to PipeWire. `run` and `shell` source it. Children that the
  tests start with a cleared environment get `LD_LIBRARY_PATH` through
  `JackTestServer.client_env()` (`tests/jacktest.py`). glibc's getopt parses jackd's separate
  option values: no rewriting in the wrapper.
- glibc, Python 3.14, the native libraries built in the guest as on Nura (`build_native.sh`).

Limits: the factory content packs aren't in the base (no test needs them; UI checks of the factory
snapshots: `tools/vm_new.sh --factory-content`, qemu-testing.md "Test plugins and factory
content"); PipeWire's period in the VM is 1024 (zynthian-desktop's choice; Nura forces 256: only
the kiosk, not the tests' private jackd at 256). drivenbymoss is in the base since arch-zynthian-20261215-3 (before: 35
tests skipped with "No module named 'drivenbymoss'").

Measured 2026-12-15 (base arch-zynthian-20261215-2, dev b0fe70c11 + the Arch tools, 4 vCPUs, 6G):
`setup` on a new directory 22 s; `run all` 766 s with the first native build. With drivenbymoss
installed: default 2508 passed, 5 skipped, 30 xfailed; gui 2512 passed, 1 skipped, 30 xfailed;
native 402 passed, 17 xfailed: the same counts as the Nura VM, no Arch-only failures. Without it
(the plain base): default 2459 passed, 40 skipped; gui 2461 passed, 36 skipped. Before
`client_env()` the two `test_exit.py` tests failed there (the child loaded pipewire-jack's libjack).
