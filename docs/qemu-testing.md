# Testing in a QEMU VM (for agents)

**Default distro: Arch** (since 2026-12-15). `vm_new.sh`, `vm_base.sh`, `test_vm.sh` and `--vm NAME`
work on Arch VMs (zynthian on Arch Linux, arch-builds' packages, overlays of its zynthian base) unless
told otherwise: Alpine edge is in the middle of a libxml2 soname transition, which breaks Nura's
package builds, so the Nura base can't follow the current zynthian-ui. Nura VMs stay available with
`--distro nura` (or `ZYN_VM_DISTRO=nura`); existing Nura overlays keep working as Nura without it
(their `vm.env` has no `VARIANT=`). The commands for agents:

```sh
tools/vm_new.sh --owner <session> --purpose "<why>" <descriptive-name>
                                      # your VM: an Arch overlay, started headless; prints the ports
tools/vm_new.sh list                  # all VMs: distro, owner, purpose, state, created, last activity, ports
tools/vm_new.sh idle [HOURS]          # running VMs without activity for HOURS (default 12)
tools/sync_ui.sh --vm NAME -R         # this checkout into it, RESTART_UI (also screenshot.sh, zynctl.sh, ... --vm NAME)
tools/test_vm.sh --owner <session> -d NAME-test setup   # the test suite in an Arch VM of your own (default dir: test-arch)
tools/test_vm.sh -d NAME-test sync && tools/test_vm.sh -d NAME-test run all
tools/vm_new.sh rm NAME; tools/vm_new.sh rm NAME-test   # when done
tools/vm_new.sh --distro nura ... NAME     # a Nura VM instead (the rest the same)
tools/vm_new.sh --distro zynthianos ... NAME   # upstream's own virtual zynthian (tomita): see "ZynthianOS VMs"
```

Every new VM has a descriptive name and says who runs it and why ([Names, owners,
purposes](#names-owners-purposes)); `ZYN_VM_OWNER` (or arch-builds' `VM_OWNER`) and `ZYN_VM_PURPOSE`
set them for scripts.

The base (Arch: arch-builds' `arch-zynthian`; Nura: `base/`) is refreshed by the main session after
releases, `tools/vm_base.sh refresh` (`--distro nura refresh` for Nura's), not by agents. The rest of
this page describes the Nura VMs where not said otherwise; [Arch VMs](#arch-vms) has the
differences. `run_qemu.sh` runs the public Arch image by default ([Try the public
image](#try-the-public-image-run_qemush)); the raw Nura image with `run_qemu.sh --distro nura`
([Start a VM](#start-a-vm)). `qemu_setup.sh` sets up either image; `qemu_compare.sh` runs its pair on Arch by default
(`--distro nura`: the Nura pair).

Test zynthian on Nura in a virtual machine on this desktop instead of in desktop mode on the
user's session, headless on the host, or on the Duet: the VM runs the same Nura image and
packages as the devices (kiosk session, PipeWire, the packaged engines and plugins), is isolated
from the user's desktop, can be reset at any time, and several can run side by side.

The Nura image is nura-builds' amd64 build (`zynthian-qemu-amd64.img.zst` in its release
`zynthian-latest`; nura-builds' `docs/zynthian-qemu.md` describes it); the scripts are this
repository's `tools`: `run_qemu.sh --distro nura` (start a VM), `qemu_setup.sh` (SSH key and sudo),
`qemu_compare.sh` (upstream zynthian and the Qt port side by side), and the other tools with `-V`.
Checked 2026-11-08 (headless VM, sync, session restart, screenshot); side by side 2026-11-09.

The image (nura-builds 2026-12-13, not yet checked on a published build):

- Rebuilt only in nura-builds' weekly x86_64 run (Sunday; or by hand: Run workflow > architecture
  `x86_64` with images), for the builder and test VMs, replaced in the GitHub release
  `zynthian-latest` without a gap: no image after zynthian-ui releases any more (since nura-builds
  32e4799, 2026-12-17). The public try-it image is arch-builds' (`run_qemu.sh` without `--distro`).
- Only the `.img.zst`: the release's old `zynthian-qemu-amd64.qcow2` is no longer rebuilt (stale).
  `run_qemu.sh --distro nura`, `vm_base.sh --distro nura create` and `qemu_compare.sh` take the
  `.img.zst`.
- Login: user `user`, password **`raspberry`** in images built since 2026-11-17, **`147147`** in
  older ones (the image of 2026-11-08); `qemu_setup.sh` tries both. Hostname `nura-zynthian`.
- Ports in the guest: SSH 22, webconf **8080** (not 80), the UI websocket 8370 on the guest's
  127.0.0.1 only. postmarketOS' nftables drops incoming connections except SSH and the ports of
  `/etc/nftables.d/` (zynthian-webconf's `50_zynthian-webconf.nft`: 8080). So on a fresh image
  `run_qemu.sh`'s 8370 forward reaches nothing: use webconf's bridge `ws://localhost:WEBCONF/zynws`
  (run_qemu.sh prints it), or set the VM up with `qemu_setup.sh` (no firewall,
  `ZYNTHIAN_UI_WS_BIND=0.0.0.0`; our VMs all are).

**A fresh test VM in seconds**: `tools/vm_new.sh NAME` (an overlay of the prepared base VM, SSH up
in 10-20 s; Arch by default): see [The base VM](#the-base-vm-fresh-test-vms-in-seconds) and
[Arch VMs](#arch-vms). Agents use this for their own VMs.

**The test suite** (`run_tests.sh`) runs in a VM of its own, `tools/test_vm.sh` (Arch:
`$ZYN_VM_BASE/test-arch`; Nura: SSH 2262): see [test-vm.md](test-vm.md).

**Arch Linux VMs** (zynthian on Arch, arch-builds' packages, greetd + cage): the default of the
tools above, see [Arch VMs](#arch-vms).

**Upstream's own environment** (no Nura, no port changes: upstream's x86_64 "virtual zynthian"
setup on tomita, for testing upstream behaviour and upstream fixes) is a VM of its own,
`tools/zynthianos_vm.sh` (SSH 2272): see [zynthianos-vm.md](zynthianos-vm.md).

**To compare upstream zynthian (Tk UI) with the Qt port**, see [Side by side](#side-by-side-upstream-zynthian-and-the-qt-port):
one command starts both at the V5 kit's screen size.

## Rules

- **Agents: your test VM from the base.** Create it with `tools/vm_new.sh --owner <session>
  --purpose "<why>" <descriptive-name>` (Arch; free ports picked and printed; `--distro nura` for a
  Nura one), remove it with `tools/vm_new.sh rm NAME` when done. A raw copy of the image
  (`run_qemu.sh --distro nura -d`, below) only for what the base can't do (an old image, a first-boot test).
- **Your own VM**: its own cache directory (`-d`) and ports (`-p`, `-w`). The user's VM uses the
  defaults (`~/.cache/nura-builds`, SSH 2222, webconf 8080 or the next free port): never start,
  reset or log into that one.
- **Disk location**: VM directories (sparse disks of several GB each) go on the external drive,
  `/mnt/ssd860/qemu/<name>/`, never directly into `~/.cache` (the home partition is nearly
  full; 17 forgotten agent VMs once took 100 GB there). The VM scripts (run_qemu.sh,
  qemu_compare.sh, test_vm.sh, zynthianos_vm.sh, and uniwidgets' tools/vm) take their default
  directories from **`ZYN_VM_BASE`** (here `/mnt/ssd860/qemu`, set in the shell profile;
  unset: `~/.cache`). No symlinks in `~/.cache`; pass `-d $ZYN_VM_BASE/<name>` for your own VM.
- **Reuse, don't multiply**: use the existing pairs instead of a new pair per task: Arch's
  compare pair 1 (`compare1-qt`/`-tk`, SSH 2242/2243, `qemu_compare.sh`), Nura's compare
  (`nura-builds-compare-*`, the same ports), compare2 (2252/2253), widgetshim (2332/2333),
  widgetports (2342/2343). If you need a one-off VM, delete its directory when done.
- **Headless, no audio**: `-D none -A none`. A window or sound on the user's desktop disturbs them.
- **Stop it when done** (`kill $(cat DIR/qemu.pid)`); the disk stays for the next run.
- No USB passthrough (`-U`) without asking: the controllers belong to the user's sessions.
- Performance numbers (CPU per thread, latency) from the VM are not the Duet's: x86-64 with KVM
  against an ARM tablet. Measure on the Duet.

## The base VM: fresh test VMs in seconds

(This section: the Nura base, `vm_base.sh --distro nura`. The Arch base is arch-builds':
[Arch VMs](#arch-vms).)

A prepared, read-only disk that test VMs start from as copy-on-write overlays (qcow2): a new VM is
a small file next to it, ready (SSH up, key login, passwordless sudo, the kiosk session running)
about 10 s after `vm_new.sh`, with the packages current, the test suite's dependencies installed and
the VM settings in place. Without it every new VM directory unpacked an 8 GB raw copy of the
release image, did its first boot and caught up on its own (apk upgrade, test packages, settings).

Needs `qemu-img` on the host (Arch: `qemu-img`, not pulled in by the QEMU packages).

### The base

`$ZYN_VM_BASE/base/` (`/mnt/ssd860/qemu/base/`):

| File | |
|---|---|
| `zynthian-base-YYYYMMDD[-N].qcow2` | a version, read-only (`chmod a-w`), 16 GB virtual, about 3.8 GB allocated |
| `zynthian-base-….info` | its metadata: source image (path, date, sha256), previous version, OS, kernel, apk repositories, jack, pytest, the zynthian packages, which local zynthian-ui commit the package's `.py` files match (`packaged=… main=…`: git blob ids, count/total) |
| `zynthian-base-….packages` | `apk info -v` of the version (diff two versions with it) |
| `base-current` | symlink to the newest version |

A version has: the first boot done; nura-builds' package repository added (as on the devices) and
`apk upgrade`; grim and font-dejavu; the test dependencies (`test_vm.sh setup-deps`: pytest stack,
native build tools and headers, xvfb, jackd's files in `/opt/jack`, the venv `~/zyntest-venv`); the
VM settings and your SSH key (`qemu_setup.sh`: passwordless sudo, no firewall, the 1 ms ALSA
sequencer timer, `ZYNTHIAN_UI_WS_BIND=0.0.0.0`); then a clean poweroff. Nothing that changes the
session: the kiosk session runs in every overlay (`test_vm.sh setup` turns it off in a test VM).

```sh
tools/vm_base.sh --distro nura list            # versions: size, zynthian-ui package, overlays using each, * current
tools/vm_base.sh --distro nura info [VERSION]  # the metadata
tools/vm_base.sh --distro nura path            # base-current's version file
tools/vm_base.sh --distro nura create          # a new version from the newest release image (about 3.5 min)
tools/vm_base.sh --distro nura refresh         # a new version from base-current: apk upgrade, setup again (-C: as an overlay of it)
tools/vm_base.sh --distro nura gc              # versions nothing references: listed (-f gc deletes them)
```

`create` downloads the release's image when it is newer than `$ZYN_VM_BASE/nura-builds/`'s (as
`run_qemu.sh -u`; `run_qemu.sh -F` only downloads), converts it to qcow2, boots it as
`$ZYN_VM_BASE/base-work` (headless, free ports) and prepares it, then boots it once more as an
overlay of that (the upgraded kernel, the setup checked after a reboot) and flattens the two into
the version (3.8 GB: the guest's trims free clusters in an overlay, not in the first standalone
file, which stays at 5.1 GB), and points `base-current` at it.
`refresh` boots an overlay of `base-current`, upgrades and re-runs the setup, then flattens it into
a standalone file (so the old version can go with `gc`; `-C` keeps the new one as an overlay of the
old: faster, but the old one stays referenced). Existing overlays keep the version they were made
from (`vm_new.sh` records the resolved file, not the link), so a refresh never breaks a running VM.
`gc` reads the backing chains of every qcow2 under `$ZYN_VM_BASE` (and of the versions themselves).

**When to refresh** (the protocol; the main session does it, for both distros: `vm_base.sh
refresh` for Arch, the commands below with `--distro nura` for Nura):

- nura-builds published new zynthian-ui packages for main (the local branch `packaged` moved), or
  after a rebase build: `vm_base.sh --distro nura refresh`. `vm_base.sh info` shows which commit the base
  carries (`zynthian_ui_files_matching=packaged=<hash>:N/N`).
- the release image changed (a new `zynthian-latest` image: new kiosk, kernel, base system):
  `vm_base.sh create`.
- then `vm_base.sh gc` (and `-f gc` once nothing uses the old versions); stop your own overlays of
  old versions when done with them, they keep the old version referenced.

Only one `create`/`refresh` runs at a time (a lock); agents don't refresh the base on their own
unless their brief says so: overlays of a new version only start after it.

### Names, owners, purposes

The user's rule (2026-12-19; the same as arch-builds' `tools/vm.sh`, its docs/test-vm.md): several
sessions share the VM root, so every new VM, of every distro, has

- a descriptive **name**: 6-40 characters of `a-z`, `0-9` and `-`, with at least one hyphen (not
  first or last), saying what it is for: `qt6-compare-tk`, `mixer-fix-test`; `ls`, `pc2`, `test`
  are refused;
- an **owner**, `--owner WHO`: the session or agent that runs it (`qt6-port`, `device-testing`;
  default `$ZYN_VM_OWNER`, else `$VM_OWNER`), `A-Z a-z 0-9 . _ -`, at most 40 characters; stored as
  `OWNER=` in `NAME/vm.env` (kept by every start);
- a **purpose**, `--purpose TEXT`: one line, at most 200 characters (default `$ZYN_VM_PURPOSE`);
  stored in `NAME/purpose`, only read (`head -n 1`), never sourced.

Only `new` checks them: existing VMs keep working with their old names (`start`, `stop`, `rm`,
`ssh`, `port`), and VMs without an owner show `?` in `list`. `vm_new.sh ls` is `list` (it used to
create a VM named `ls`). Arch: `vm_new.sh` passes them to `vm.sh new --owner --purpose`.
`qemu_compare.sh` and `test_vm.sh` take `--owner`/`--purpose` too, for the overlays they create
(default purposes "Qt/Tk compare pair N" and "test suite"; `-r` keeps the old VM's); the base
work VMs have owner `vm-base`.

```sh
tools/vm_new.sh --owner <session> --purpose "<why>" <descriptive-name>   # for agent briefs
tools/vm_new.sh list     # NAME DISTRO OWNER PURPOSE STATE CREATED LAST-ACTIVITY PORTS
tools/vm_new.sh idle 6   # running VMs without activity for 6 h (default 12); stops nothing
```

`LAST ACTIVITY` is the newer mtime of `serial.log` and `disk.qcow2` (the VM wrote something); `idle`
lists candidates to ask their owner about (or to stop, if they are your own).

### Overlays: `vm_new.sh`

(Nura with `--distro nura` at creation; `list`, `ssh`, `port`, `stop`, `start`, `rm` find an
overlay's distro themselves.)

```sh
tools/vm_new.sh --distro nura --owner WHO --purpose TEXT NAME
                                     # $ZYN_VM_BASE/NAME: overlay of base-current, started headless
tools/vm_new.sh list                 # overlays of all distros: distro, owner, purpose, state, created, last activity, ports
tools/vm_new.sh idle [HOURS]         # running ones without activity for HOURS (default 12)
tools/vm_new.sh ssh NAME [CMD...]    # a shell or command in it
tools/vm_new.sh port NAME            # its SSH port (the other tools: --vm NAME)
tools/vm_new.sh stop NAME            # poweroff (the disk stays: vm_new.sh start NAME)
tools/vm_new.sh rm NAME              # kill it (no shutdown: the disk goes) + delete the directory
```

Options: `--no-start`, `-p/-w/-S PORT` (SSH, webconf, websocket; default the first free set of
2400+N, 8200+N, 8600+N, above the fixed VMs' ports; kept in `NAME/vm.env` for the next start while
free), `-m MEM` (4G), `-c CPUS` (4), `-R WxH`, `-A AUDIO` (default silent), `-g` (a GTK window),
`-B FILE` (another base version). `NAME/vm.env` has the base version, the ports and `OWNER=`,
`NAME/purpose` the purpose; `run.log`,
`serial.log` and `qemu.pid` are in `NAME/` as with `run_qemu.sh`. `stop`, `rm` and `start` only
act on directories `vm_new.sh` made (`disk.qcow2` + `vm.env`): the fixed VMs (builder, test,
compare pairs, ZynthianOS) are never touched.

```sh
tools/vm_new.sh --distro nura --owner my-session --purpose "the mixer fix on Nura" mixer-fix-nura
                                      # prints: ready in 10 s, ssh -p 2400 ..., webconf, ws
tools/sync_ui.sh --vm mixer-fix-nura -r
tools/vm_new.sh rm mixer-fix-nura
```

Measured 2026-12-03 (8 vCPUs, KVM, the VM drive): `vm_base.sh create` 214 s (the first apk
upgrade about 110 s of it, the second boot 40 s), `refresh` 39 s without new packages, `vm_new.sh NAME` to SSH up 8-13 s
(two at once), `test_vm.sh -b setup` on a new overlay 40 s, `qemu_compare.sh -b start` (a new pair,
the Tk VM switched to zynthian-ui-tomita) 31 s. An overlay starts at a few hundred KB and grows with
what the VM writes: 2 MB after the boot, 40-120 MB after a compare start or a full `run all`. The test suite in an overlay: `tools/test_vm.sh -b` (or `-d` a directory
`vm_new.sh` made; [test-vm.md](test-vm.md#a-test-vm-from-the-base); both with `--distro nura`); a Nura compare pair:
`tools/qemu_compare.sh --distro nura -b -d $ZYN_VM_BASE/<name> -p PORT -W PORT` (Arch's: `-n N`). `run_qemu.sh` boots any `.qcow2`
given as the image in place (format from its header, `discard=unmap`: the guest's `fstrim` frees
space in the file; `-s` grows it with `qemu-img resize`); raw disks work as before.

## Arch VMs

The default distro of the VM tools (since 2026-12-15; Nura: `--distro nura`, see the top).
zynthian on Arch Linux, from arch-builds' packages: overlays of arch-builds' zynthian base VM
(`arch-zynthian-current`), made and run by arch-builds' `tools/vm.sh` (its `docs/test-vm.md`); our
tools delegate to it (`--distro arch` or `ZYN_VM_DISTRO=arch` say so explicitly). arch-builds'
checkout: `ARCH_BUILDS_DIR`, default `~/bastel/github/arch-builds`; the VM root is ours
(`ZYN_VM_BASE`, passed on as `ARCH_BUILDS_VM_ROOT`).

The base: `tools/vm_base.sh create|refresh|list|path|info|gc` run arch-builds' `vm.sh base
--variant zynthian ...` (`gc` deletes only with `-f`: vm.sh's gc deletes right away). The main
session refreshes it after releases (new zynthian-ui packages in arch-builds' repository):
`tools/vm_base.sh refresh`, then `tools/vm_base.sh -f gc` once no overlay uses the old versions.
Agents don't.

```sh
tools/vm_new.sh --owner WHO --purpose TEXT NAME
                                      # vm.sh new --owner --purpose + start: 4G, 4 CPUs, 800x480 (ours); prints the ports
tools/vm_new.sh list                  # all overlays, DISTRO column (--distro arch: only Arch's)
tools/vm_new.sh ssh|port|stop|start|rm NAME   # an Arch overlay is recognised by its vm.env (VARIANT=, or BASE= in arch-base/arch-zynthian)
tools/vm_new.sh --testing --owner WHO --purpose TEXT NAME   # + arch-builds' testing packages (dev work: below)
tools/switch_ui.sh --vm NAME testing  # zynthian-ui-testing + zyncoder-testing; back: qt (below)
tools/sync_ui.sh --vm NAME -R         # this checkout into /usr/share/zynthian/zynthian-ui, RESTART_UI
tools/sync_ui.sh --vm NAME -r         # ... and a session restart (greetd; tinydm is its alias)
tools/screenshot.sh --vm NAME out.png # grim in the cage session (or: arch-builds' vm.sh screenshot)
tools/zynctl.sh --vm NAME chains      # the websocket (WS_PORT of vm.env)
tools/zyninject.sh --vm NAME script.py
tools/test_vm.sh setup                # the test suite (test-arch): test-vm.md "Arch VMs"
tools/vm_new.sh rm NAME
```

`--vm NAME` (the tools with `-V`, and `zynctl.sh`) works for Nura overlays too: the SSH or
websocket port from `NAME/vm.env`. `vm_new.sh` (Arch) takes `-m`, `-c`, `-R`, `-A`
(`silent` is arch-builds' `none`) and `-g`; `-B`, `-p`, `-w`, `-S` are Nura only (arch-builds picks
the base and the ports).

### Testing packages: UI checks of dev work

The base carries arch-builds' **release** packages. Work on `dev` may need what only its testing
build has: native libraries that exist only on dev (`libzynmod`, `libzyntpi`, which `sync_ui.sh`
doesn't build) and the newest dependencies. Agents checking dev work in the UI start from those:

```sh
tools/vm_new.sh --testing --owner WHO --purpose TEXT NAME   # new overlay + the testing packages
tools/sync_ui.sh --vm NAME -R                               # then this checkout on top
tools/vm_new.sh testing NAME          # switch an existing Arch overlay (started first if stopped)
```

What it does (`vm_common.sh` `vm_testing_script`, idempotent): `pacman -Sy`, then the testing
packages by name with `--needed --overwrite '*'` (the files `sync_ui.sh` copied) and `yes |` (the
conflict prompt "remove zynthian-ui?": `--noconfirm` answers N there), plus an upgrade of the
installed arch-builds packages (not the release packages the testing ones replace). The kiosk
session (greetd) restarts if it ran; `vm_new.sh` waits for the UI websocket and prints the
installed versions. Log: `NAME/testing.log`; `NAME/testing` records it (time, versions; `vm.env`
is rewritten by arch-builds' `vm.sh` at every start), `list` shows `[testing]` before the purpose.

Discovery: the pacman group **`zynthian-testing`** (arch-builds' rule: every `*-testing` package
provides and conflicts its release package and joins the group; today `zynthian-ui-testing`,
from zynthian-ui's branch `testing`, which CI builds from `dev`, and since 2026-12-21
`zyncoder-testing`, zyncoder's branch `testing`, which zynthian-ui-testing depends on). Before
the group is published: every arch-builds package named `*-testing`; the output says which was
used. Also the separate testing repository **`[anton-ctrl-testing]`** (anton-ctrl from its
testing branch, release package names; arch-builds `docs/ci.md`): `--testing` adds it above
`[arch-builds]` in the VM's `/etc/pacman.conf`, so the upgrade takes anton-ctrl from there. Not included: `zynthian-ui-tomita`
(upstream's Tk UI) and `[mdt-testing]` (the last pushed testing-* feature branch of mdt, not one
integration line). Back to the release: a new overlay, or `tools/switch_ui.sh --vm NAME qt`
(zynthian-ui and zyncoder by name: zyncoder-testing provides zyncoder, so `pacman -S zynthian-ui`
alone keeps it; by hand: arch-builds' `docs/test-vm.md` "Switching to the testing branches"). Nura
and ZynthianOS overlays refuse `--testing`.

`switch_ui.sh` (Arch and Nura, the target's package manager detected) only swaps the UI package and
zyncoder with it: `testing` zynthian-ui-testing + zyncoder-testing, `qt` zynthian-ui + zyncoder,
`tomita` zynthian-ui-tomita + zyncoder (`vangelis`: Nura only), the installed companions along
(Nura: zyncoder-hw, zyncoder-dbg and their `-testing` variants), in one transaction, then the
kiosk session restarts. Without an argument it prints what is installed. Unlike `--testing` it
neither adds `[anton-ctrl-testing]` nor upgrades the other packages.
Checked 2026-12-21 on an Arch overlay (base arch-zynthian-20261221-3) and a Nura overlay
(zynthian-base-20261221): release → testing → release → tomita → release (Nura also vangelis and
zyncoder-dbg), the versions and the UI process after each, the UI websocket up within seconds
(vangelis: about 2 minutes).

Checked 2026-12-20 (base arch-zynthian-20261219-2, no group yet): `vm_new.sh --testing` to ready
29 s, zynthian-ui-testing 2610_git20261219233919-1 (dev d58711dfd) with `libzynmod.so` and
`libzyntpi.so` in `/usr/lib/zynthian`, the Qt UI up; `sync_ui.sh --vm NAME -R` on top; `testing
NAME` on a plain overlay 10 s.

### USB devices: `-U VID:PID`

A host USB device (a controller such as a Maschine JAM, `lsusb`'s VID:PID) goes into a VM with
`vm_new.sh -U VID:PID` (repeatable) on `new` or `start`. Arch VMs store the list (later starts keep
it, `-U none` clears it) and take hot-plugs while running: `vm_new.sh usb NAME add|del VID:PID
[--save]`, `vm_new.sh usb NAME list` (attached / waiting (not on the host) / not in the VM). A
replugged device comes back by itself within about 2 s (qemu re-checks). While the VM holds a
device it is gone from the host. Nura VMs take `-U` for that start only (run_qemu.sh -U). Details:
arch-builds docs/test-vm.md "USB passthrough"; the host needs qemu's usb-host module (Arch:
qemu-hw-usb-host).

### Test plugins and factory content

The demo and test performances (zynthian-stuff `performances/*.yaml`, built with
`make_performance.sh`) use LV2 plugins the base doesn't carry or zynthian doesn't list yet: the
meta package **`zynthian-test-plugins`** (arch-builds and nura-builds; not in the group
`zynthian-testing`) depends on them, today `amyx-dsp-lv2` and `ams-lv2`. The factory snapshots'
SFZ/SF2 chains need the factory content (`zynthian-factory-content`, zynthian-packages: the content
packs of ZynthianOS' image; Nura also FluidPlug, the FluidR3 SoundFonts and Vaporizer2's extra
data). Arch and Nura overlays, with or without `--testing`:

```sh
tools/vm_new.sh --testing --test-plugins --owner WHO --purpose TEXT NAME   # new overlay
tools/vm_new.sh --test-plugins --factory-content --owner WHO --purpose TEXT NAME
tools/vm_new.sh test-plugins NAME     # an existing overlay (started first if stopped)
tools/vm_new.sh factory-content NAME  # the same for the factory content
```

What it does (`vm_common.sh` "Test plugins and factory content", `vm_new.sh` `vm_extras`), after
the start and the testing packages: `--factory-content` (opt-in: about 3 GB to download, 3.5 GB
installed) runs `zynthian-factory-content` as the VM user (it calls sudo itself; installed packs
are skipped); `--test-plugins` installs the package (Arch `pacman -Sy --needed`, Nura `apk
add`). Then one plugin rescan (`tools/rescan_plugins.sh --vm NAME`, zynthian's engine list) with
the kiosk session stopped (the rescan refuses while zynthian runs: greetd, Nura tinydm), started
again if it ran; `vm_new.sh` waits for the UI websocket. Idempotent. The rescan enables the AMYX
plugins (`-e hjanetzek/amyx/dsp/`, five plugins: the bundle the performances are made for); AMS
stays as zynthian's engine defaults have it (about 60 plugins, mostly disabled; enabled they would
fill the Oscillator, Delay ... menus). Enabled only matters for the chain menus: a snapshot loads
disabled engines too, and `make_performance.sh` enables what a spec uses. Logs
`NAME/test-plugins.log`, `NAME/factory-content.log` (lilv's Python binding prints deallocator
noise on stderr during the rescan: harmless); `NAME/test-plugins` (time, versions, the enable
pattern) and `NAME/factory-content` (time, packs installed) record them, `list` shows
`[test-plugins]`, `[factory-content]` before the purpose. By hand: `sudo pacman -S --needed
zynthian-test-plugins` (Nura `sudo apk add zynthian-test-plugins`) or `zynthian-factory-content`
(`-l` lists the packs, `-n` a dry run), then with zynthian stopped `tools/rescan_plugins.sh --vm
NAME -e hjanetzek/amyx/dsp/`.

Checked 2026-12-21 (Arch base arch-zynthian-20261221-3, Nura zynthian-base-20261221): `vm_new.sh
--testing --test-plugins` to ready 43 s (zynthian-ui-testing, then 5 new AMYX plugins enabled,
AMYX Modal Synth and Macro Oscillator in the UI's Instrument/Synth list); `test-plugins NAME` on a
plain overlay 6 s; `factory-content NAME` 2 min on Arch (10 packs, about 2 GB on the disk; a
rerun 5 s, nothing downloaded) and on Nura (packs plus fluid-soundfont, fluidplug-lv2,
vaporizer2-lv2-data-extra: the rescan found 24 FluidPlug plugins, disabled as zynthian adds them).
Nura `--test-plugins` 27 s (ams-lv2 and amyx-dsp-lv2 from nura-builds; the Arch base already had
ams-lv2). The UI came back after each.

Differences from the Nura VMs:

| | Nura overlay | Arch overlay |
|---|---|---|
| base | `base/base-current` (`vm_base.sh`) | `arch-zynthian/arch-zynthian-current` (arch-builds' `vm.sh base`) |
| ports | SSH 2400+N, webconf 8200+N, ws 8600+N | SSH 2600+N, webconf 8800+N, ws 9000+N |
| session | tinydm → cage → zynthian | greetd (alias `tinydm`) → cage → zynthian-kiosk → zynthian-desktop → `zynthian_desktop.sh` |
| zynthian-ui | `/usr/share/zynthian/zynthian-ui` (apk) | the same path (pacman); Python 3.14, glibc |
| log | `~/.local/state/tinydm.log` | `journalctl -t zynthian-kiosk` |
| PipeWire period | 256 | PipeWire's minimum in a VM, 1024 (zynthian-desktop's choice; Nura forces 256) |
| content packs | not in the base (2026-12-21) | not in the base: the SFZ chains of the factory snapshots stay silent; both: `--factory-content` ([below](#test-plugins-and-factory-content)) |

Both: user `user`, key login, passwordless sudo, no firewall, the UI websocket on all addresses,
Yama `ptrace_scope` 1 (`zyninject.sh` uses sudo). zynthian-desktop's "already running" check
matches any command line containing `zynthian_qt_main.py`, also an SSH shell's: write
`pgrep -f 'zynthian_qt_main[.]py'` in commands sent to the VM. Checked 2026-12-15 (base
arch-zynthian-20261215-2): `vm_new.sh --distro arch` to SSH up 20 s, `sync_ui.sh --vm NAME -R` 6 s
(ready after 4.4 s), `-r` and zynthian back, `zynctl.sh --vm`, `zyninject.sh --vm`, a screenshot.

## ZynthianOS VMs

Upstream's own x86_64 zynthian ("virtual zynthian", Debian trixie + zynthian-sys' setup, on
tomita, Tk UI on KasmVNC) for testing upstream behaviour and upstream fixes without the port:
overlays of the ZynthianOS base, as for Nura/Arch, but run by `tools/zynthianos_vm.sh --vm NAME`.
Details: [zynthianos-vm.md](zynthianos-vm.md), "Base and overlays".

```sh
tools/vm_new.sh --distro zynthianos --owner WHO --purpose TEXT NAME   # ~20 s to zynthian up; root login; ports SSH 2800+N, webconf 9200+N, KasmVNC 9400+N, OSC udp 1800+N
tools/zynthianos_vm.sh --vm NAME status            # usable: yes
tools/zynthianos_vm.sh --vm NAME sync DIR && tools/zynthianos_vm.sh --vm NAME restart
tools/zynthianos_vm.sh --vm NAME run-tests native  # upstream's run_tests.sh (default, gui, native)
tools/zynthianos_vm.sh --vm NAME cuia SCREEN_ADMIN; tools/zynthianos_vm.sh --vm NAME shot x.png; tools/zynctl.sh --vm NAME
tools/vm_new.sh rm NAME
```

`sync_ui.sh`, `screenshot.sh`, `test_vm.sh` & co. (the port's layout) refuse a ZynthianOS VM. The
base (`$ZYN_VM_BASE/zynthianos-base/`) is refreshed by the main session when upstream's tomita moved:
`tools/vm_base.sh --distro zynthianos refresh` (upstream's `update_zynthian.sh` in a work VM, ~6
min), then `-f gc`. The fixed VM `zynthianos-x86` (SSH 2272) is the user's.

## Try the public image: `run_qemu.sh`

`tools/run_qemu.sh` without `--distro` runs arch-builds' public QEMU image, the one people outside
this machine try (arch-builds `docs/qemu-image.md`): `zynthian-arch-amd64.qcow2` from the release
`zynthian-latest` (Arch Linux, the kiosk of the Arch test VMs, PipeWire, webconf; rebuilt weekly and
after zynthian-ui releases). It is a qcow2 with zstd-compressed clusters (1.6 GiB, 8 GB virtual):
nothing to unpack, QEMU 5.1 or newer.

```sh
tools/run_qemu.sh                     # window, sound; downloads the image the first time
tools/run_qemu.sh --desktop           # the desktop trial: 1280x800, touch DAW layout, Slate, software pointer
tools/run_qemu.sh -D none -A silent -c 4 < /dev/null > run.log 2>&1 &   # headless
tools/qemu_setup.sh -p 2222           # optional: your key, passwordless sudo, the websocket forward
```

- The download goes to `$ZYN_VM_BASE/arch-builds/` (default `~/.cache/arch-builds/`; `-d DIR`),
  checked against the release's `.sha256`, and stays as it is; the VM boots a copy,
  `disk.qcow2` there, kept across runs (`-r`: a fresh copy; `-u`: a newer image, then a fresh
  copy; `-s 16G`: a bigger disk, systemd-repart grows the root at the next boot).
- UEFI only (systemd-boot): needs OVMF (Arch `edk2-ovmf`, Debian/Ubuntu `ovmf`); `run_qemu.sh`
  stops with that hint without it.
- Login `user` / `raspberry` (SSH with the password; sudo asks for it; root locked). No keys, no
  firewall; `qemu_setup.sh` (detects Arch) installs your key, passwordless sudo and
  `ZYNTHIAN_UI_WS_BIND=0.0.0.0` in `/etc/default/zynthian` (a greetd restart).
- webconf on the `-w` port (default 8080), login `user` / `raspberry`. The UI's websocket listens on
  the guest's 127.0.0.1: use webconf's bridge `ws://localhost:WEBCONF/zynws`, or the `-S` forward
  (default 8371, never 8370) after `qemu_setup.sh`.
- Screen: the `-R` size (default 800x480), headless and in a window (passed as SMBIOS SKU
  `nura-screen=WxH`, as for Nura). Images before arch-builds 98b7746 (2026-12-15) start at 640x480 in a window:
  `ZYNTHIAN_OUTPUT_MODE=WxH` in `/etc/default/zynthian` and `sudo systemctl restart greetd`, or update
  the image with `-u`.
  Screenshots with grim in the guest (`XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 grim
  shot.png`).
- `--desktop` (also with `--distro nura` and `-D none`): the screen 1280x800 unless `-R` is given;
  once the VM's SSH answers, `qemu_setup.sh --desktop` runs in the background beside QEMU (its
  lines in the terminal and in `desktop.log` in the cache directory; it stops with QEMU). With the
  password only (no key, no sudo rule), it waits for zynthian's first start (the first boot's
  setup, minutes), then sets:
  - `export ZYNTHIAN_QT_THEME="slate"` and `export ZYNTHIAN_QT_LAYOUT="daw"` where Admin > Theme /
    Layout save them: `~/.config/zynthian/zynthian_envars.sh` (before `# Directory Paths`, as
    `zynconf.save_config`), or `zynthian_custom_config.sh` if that already sets the variable (it is
    sourced last and wins). Both distros; Admin shows and changes them as usual.
  - `WLR_NO_HARDWARE_CURSORS=1` in `/etc/default/zynthian-cage` (sudo with the password): cage's
    software pointer. In QEMU's window wlroots' hardware cursor (virtio-gpu's cursor plane, which
    QEMU hands to the host window) is drawn upside down or not at all on some hosts (host
    session, GPU, `gl=on`). The kiosks export that file's `VAR=value` lines before cage starts
    and set this one by default under QEMU (arch-builds `tools/zynthian-kiosk.sh`, nura-builds
    `postmarketos-ui-zynthian` r35); older Arch images ignore the file: the pointer fix needs a
    newer image (`-u`). (The Nura image of 2026-12-13 already gives cage the software pointer,
    `/etc/profile.d/10-wlr-no-hw-cursor.sh`.) The step's last line says which pointer cage got
    (its `/proc/PID/environ`).

  Then it restarts the session once (`greetd`, Nura `tinydm`) if it changed anything; a second run
  changes nothing (`already set`). By hand on a running VM: `tools/qemu_setup.sh --desktop -p PORT`.
- No factory content packs (about 3 GB): the SFZ chains of the factory snapshots stay silent until
  `zynthian-factory-content` (as the user; it calls sudo itself).
- Agents: your usual VM is still `tools/vm_new.sh NAME` (an overlay of the prepared base); this
  image is for checking what people get.

## Start a VM

(A raw Nura image with `run_qemu.sh --distro nura`. Your usual VM is `tools/vm_new.sh NAME`, above.)

```sh
cd ~/bastel/github/zynthian-ui
VM=$ZYN_VM_BASE/nura-builds-agent      # your directory (ZYN_VM_BASE: /mnt/ssd860/qemu here)
mkdir -p "$VM"
# first time: copy the user's downloaded image instead of downloading it again
[ -f "$VM/zynthian-qemu-amd64.img.zst" ] || cp ~/.cache/nura-builds/zynthian-qemu-amd64.img.zst "$VM/"
tools/run_qemu.sh --distro nura -d "$VM" -D none -A silent -p 2232 -w 8092 < /dev/null > "$VM/run.log" 2>&1 &
```

(As a background command of your tool runner; it prints the ports, the serial log and how to stop it
to `run.log`.) The first boot of a fresh disk takes about a minute (it grows the root partition).

- `-r`: a fresh disk from the downloaded image (discards everything in the VM); `-u`: download a
  newer image (the user may have that one already: copy it from `~/.cache/nura-builds`).
- `-R WxH`: the screen, default **800x480** (the V5 kit's display; all VM tools default to it).
  Other sizes for layout checks: `-R 1280x800` (16:10 as the Duet, whose 1920x1200 at scale 1.5
  is the same logical size), `-R 1024x600`, and `-R 480x320` only for the v4 theme. Headless
  QEMU makes it the guest's preferred mode; a GTK window reports its own first size (640x480)
  instead, so `run_qemu.sh` also passes the size as SMBIOS SKU `nura-screen=WxH` and the kiosk
  (postmarketos-ui-zynthian r21 or newer) sets it. Older disks in a window: `wlr-randr --output
  Virtual-1 --custom-mode 800x480` in the guest (with the session's `WAYLAND_DISPLAY`).
- `-D` takes QEMU display options after a comma, e.g. `-D gtk,zoom-to-fit=off`.
- OpenGL: headless through QEMU's `egl-headless` display (`qemu-ui-egl-headless` on Arch; ask the
  user to install it), in a window through `gtk,gl=on`. Both need the host's GPU: before starting,
  `run_qemu.sh` checks that a DRM render node (`/dev/dri/renderD*`) exists and is read- and writable,
  and headless that `egl-headless` initialises (a QEMU without a machine, quit at once). Missing
  OpenGL is an error that names the cause (see Troubleshooting), not a silent fallback: `-n` (the
  guest renders with llvmpipe: slower, fine for functional tests) only on request.
- Ports: ports given with `-p`/`-w`/`-S` that are taken stop the script with their holder (this
  user's process from `ss -ltnp`; a QEMU with its disk image and forwarded ports from `/proc`), e.g.
  `host port 2262 (SSH) is taken by PID 1234 (qemu-system-x86, disk .../zynthian-qemu-amd64.img,
  ports 2262->22 8162->8080)`. Other sessions start VM pairs on ports these tools use by default.
  Ports not given: the first free one from the default on. `tools/run_qemu.sh -l` lists this
  user's running VMs (PID, disk, host->guest ports). The checks run before the download and
  unpacking of the image. `test_vm.sh` and `qemu_compare.sh` show QEMU's error from `run.log` when it
  doesn't start or exits while they wait for SSH.
- Serial console: `$VM/serial.log`.
- `-A silent`: a sound card without host output (the audio clock runs, nothing is heard); `-A none`
  can stall PipeWire's graph in long tests (see Troubleshooting).

### Manual inspection: window and sound

To look at an agent's VM yourself, stop it and start the same disk with the defaults: a GTK
window (`-D gtk`) and virtio-sound through the desktop's PipeWire (`-A virtio`; `-A hda` for the
emulated Intel HDA card). Keep the ports, so agents can still reach it:

```sh
cd ~/bastel/github/zynthian-ui
ssh -p 2232 user@127.0.0.1 sudo poweroff        # or: kill $(cat /mnt/ssd860/qemu/nura-builds-agent/qemu.pid)
tools/run_qemu.sh --distro nura -d /mnt/ssd860/qemu/nura-builds-agent -p 2232 -w 8092
# a VM started from a copied disk: the image path as last argument (see "A second VM")
tools/run_qemu.sh --distro nura -d /mnt/ssd860/qemu/nura-builds-agent-tk -p 2233 -w 8093 /mnt/ssd860/qemu/nura-builds-agent-tk/zynthian-qemu-amd64.img
```

Turn the volume down: snapshots start playing when they load. Ctrl+Alt+G releases the mouse;
closing the window stops the VM.

## One-time setup per disk

```sh
tools/qemu_setup.sh -p 2232
```

Installs your SSH key for the VM's user and passwordless sudo (with the image's password once:
user `user`, password `raspberry`, or `147147` in images built before 2026-11-17: without `-w` it
tries both). Needed again after `-r`/`-u`. Then ssh works with BatchMode:

```sh
ssh -p 2232 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null user@127.0.0.1
```

(The host key changes with every fresh disk; don't record it in known_hosts.)

It also turns the VM's firewall off: the image's nftables (postmarketOS' ruleset plus
`/etc/nftables.d/`, e.g. zynthian-webconf's `50_zynthian-webconf.nft` for 8080) drops every incoming connection
but SSH and a few listed ports, QEMU's port forwards too, e.g. the Qt UI's websocket (8370 in the
VM). `systemctl disable --now nftables` (which flushes the ruleset) and `systemctl mask nftables`:
the image's systemd preset enables the unit, a mask keeps it off through reboots and package
upgrades (no package script loads rules itself). `test_vm.sh setup` and `qemu_compare.sh start`
do the same on disks set up before (2026-11-21). Only the VMs: the devices and the packages keep
their firewall. Check: `systemctl is-enabled nftables` = `masked`, `sudo nft list ruleset` empty.

It also moves the ALSA sequencer's queues to the 1 ms system timer (2026-11-28):
`/etc/modprobe.d/snd-seq-timer.conf` with `options snd-seq seq_default_timer_device=0`, also set at
runtime with PipeWire and the session restarted. PipeWire's ALSA MIDI bridge (client
`PipeWire-RT-Event`) keeps a sequencer queue running all the time, even without chains or MIDI
traffic, by default on the kernel's high-resolution timer with a 160 µs period: about 6,250 timer
interrupts a second. In the guest each one costs next to nothing (the guest looks 98 % idle, no busy
process), but in a VM every interrupt is a VM exit, so the host's thread for that vCPU spins at
99 %. With the system timer the busiest QEMU thread of an idle compare VM is at about 3 %. 1 ms
doesn't matter for zynthian: MIDI clock and the step sequencer run in zynseq through JACK, not
through this queue. `test_vm.sh setup`, `qemu_compare.sh start` and uniwidgets' `qt_vm.sh` (first
start) do the same on existing disks. Check: `/proc/asound/seq/timer` shows `system timer` and a
period of `0.001000000`; on the host, `top -H -p $(cat DIR/qemu.pid)` has no thread near 100 %.
The devices run the same queue at 6.25 kHz; on real hardware that's much cheaper, not measured yet.

## Test your changes

This repository's `tools` take `-V` for the VM (user@127.0.0.1, port `NURA_VM_PORT`, default
2222: set it to yours):

```sh
cd ~/bastel/github/zynthian-ui
export NURA_VM_PORT=2232
tools/sync_ui.sh -V -r          # copy this checkout's Python code into the VM, restart the session
tools/sync_ui.sh -V -R          # ... and restart only zynthian (RESTART_UI), not the session
tools/screenshot.sh -V out.png  # the kiosk screen (once: ssh ... sudo apk add grim)
tools/zyninject.sh -V ...       # run code inside the running zynthian (see the script)
tools/thread_cpu.sh -V          # CPU per thread (not the Duet's numbers)
tools/switch_ui.sh -V tomita    # upstream zynthian-ui (Tk) instead of the Qt UI, and back: qt
                                # (zyncoder along: testing gets zyncoder-testing; none: installed)
```

- Prefer `-R` over `-r`: `systemctl restart tinydm` restarts the compositor too (the window goes
  black and the screen reinitialises, which looks like a reboot to the user watching). `-R` sends
  the CUIA RESTART_UI over OSC; the launcher starts zynthian again in the running compositor and
  re-reads `~/.config/zynthian/zynthian_envars.sh` and `zynthian_custom_config.sh` (so set
  `ZYNTHIAN_QT_THEME` there to switch themes without a session restart). `/etc/default/zynthian`
  is only read at session start: changes there need `-r`.
- `-R` checks the restart (`tools/restart_ui.py`, run on the target): zynthian ignores
  RESTART_UI while it is busy (a snapshot loading, an engine starting, or stuck busy), so it waits
  until zynthian is idle (the OSC query `/STATUS/BUSY` to UDP 1370, answered by the state manager
  of either UI; it prints what zynthian is busy with), sends RESTART_UI, and waits until that
  process has ended and a new one answers idle (started, snapshot loaded). Each step waits up to
  60 s (`-t SECONDS`). Otherwise it exits non-zero with the reason: 2 still busy (RESTART_UI not
  sent), 3 no restart (the process still runs: the UI hangs, it may restart later), 4 no new
  process, 5 the new one isn't ready. Nothing is killed. A zynthian older than the query (the
  first sync onto older code) doesn't answer it: RESTART_UI then goes out unchecked after 10 s,
  the restart itself is still checked.
- `sync_ui.sh` copies what `desktop/install.sh` installs as Python (zyngui, zyngine, zynconf,
  zynautoconnect, zynqt, the zynlibs modules, fonts, icons, img, the main scripts) into
  `/usr/share/zynthian/zynthian-ui`. Native code (zynlibs `.so`, zyncoder) isn't copied.
- Native changes: the package, built locally for x86_64 with nura-builds'
  `aports/zynthian/deploy.sh` and installed:
  `deploy.sh -a x86_64 -H 127.0.0.1 -P 2232 -u user -r zynthian-ui` (pmbootstrap builds missing
  x86_64 dependencies locally, which can take long; or let nura-builds CI build it and
  `sudo apk upgrade` in the VM). The image doesn't have nura-builds' repository: add it once
  (`qemu_compare.sh` does this for its VMs):
  `sudo wget -O /etc/apk/keys/nura-builds-ci.rsa.pub https://raw.githubusercontent.com/hjanetzek/nura-builds/main/keys/nura-builds-ci.rsa.pub`,
  `echo https://github.com/hjanetzek/nura-builds/releases/download | sudo tee -a /etc/apk/repositories`
  (apk appends the architecture: release `x86_64`), then `sudo apk update`.
- Other packages (drivenbymoss, zynthian-webconf, ...): `deploy.sh -a x86_64 -H 127.0.0.1 -P 2232
  -u user <package>`, or from the CI repository with `sudo apk add`/`upgrade`.
- zynthian's state and config in the VM: `~user/.config/zynthian`,
  `~user/.local/share/zynthian/my-data`; logs with `journalctl -b` in the VM.
- webconf: `http://localhost:8092` (your `-w` port; webconf listens on 8080 in the VM), login user
  `user`, the image's password (`raspberry`; `147147` in images before 2026-11-17).
- The UI's websocket (port 8370 in the VM: CUIAs in, `screen_state` and the other feedback out):
  `ws://localhost:8371` or the next free port (`-S PORT`; run_qemu.sh prints it; never 8370, which a
  zynthian on the desktop uses) in a VM set up
  with `qemu_setup.sh` (below; a fresh image: webconf's bridge, see the next items), e.g. for the
  zynthian-operator skill: `tools/zynctl.sh --host localhost --port PORT state` (the skill's
  `zynctl.py` through uv with websocket-client; no venv needed). The image's sshd doesn't
  allow `ssh -L`; a VM started before the forward existed (2026-11-20) needs a restart for it, or a
  bridge over SSH: `socat TCP-LISTEN:PORT,bind=127.0.0.1,reuseaddr,fork EXEC:"ssh -p SSHPORT
  user@127.0.0.1 nc 127.0.0.1 8370"`. The Qt UI needs the `websocket_server` module: the
  zynthian-ui package bundles it in `/usr/share/zynthian/python` (on the UI's PYTHONPATH).
- **The websocket listens on localhost only** (upstream d108c4a4a, 2026-11-30; both UIs): remote
  clients go through webconf's bridge, `ws://HOST/zynws`, behind its login. QEMU's port forward
  connects to the guest's network address (10.0.2.15), not to its localhost, so in our VMs
  `qemu_setup.sh` and `qemu_compare.sh` (at every start, also for older disks) put
  `export ZYNTHIAN_UI_WS_BIND=0.0.0.0` into the VM's `~/.config/zynthian/zynthian_custom_config.sh`
  (read at each UI start, also RESTART_UI; a running UI is restarted once when the line is added).
  `ZYNTHIAN_UI_WS_BIND` is our setting (`zyngui/zynthian_websocket.py`), unset = `127.0.0.1`; it is
  safe in the VMs because their forwards listen on this machine's 127.0.0.1 only. Never set it on a
  device in a LAN. A VM set up by hand: add the line yourself and restart the UI
  (`tools/sync_ui.sh -V -R`).
- Without it (upstream's code, e.g. the Tk VM's `zynthian-ui-tomita`, which ignores the variable;
  or a device): webconf's bridge, `tools/zynctl.sh --url ws://localhost:WEBCONF/zynws state`
  (WEBCONF: the VM's forwarded webconf port; on a Nura device `ws://HOST.local:8080/zynws`, webconf
  listens on 8080 there). Nura's webconf (zynthian-webconf `ease` branch, formerly `nura`) has the bridge without a
  login; upstream's webconf (tomita) asks for its login unless the root password is the default one
  (`--password`, see the zynthian-operator skill).

## A second VM from the same disk

(For upstream zynthian and the Qt port side by side use `qemu_compare.sh`, see below; this is the
manual way, e.g. for a copy of a VM you have changed.)

Stop the first VM cleanly (`sudo poweroff` in it), copy its disk to a directory of its own and
start the copy **with the image path as argument**: without it, `run_qemu.sh` finds no `.img.zst`
in that directory, downloads the latest image and unpacks it over the copy.

```sh
mkdir -p /mnt/ssd860/qemu/nura-builds-agent-tk
cp --sparse=always /mnt/ssd860/qemu/nura-builds-agent/zynthian-qemu-amd64.img /mnt/ssd860/qemu/nura-builds-agent-tk/
tools/run_qemu.sh --distro nura -d /mnt/ssd860/qemu/nura-builds-agent-tk -D none -A silent -p 2233 -w 8093 \
    /mnt/ssd860/qemu/nura-builds-agent-tk/zynthian-qemu-amd64.img
ssh -p 2233 user@127.0.0.1 'sudo sed -i "s/^ZYNTHIAN_UI=.*/ZYNTHIAN_UI=tk/" /etc/default/zynthian; sudo systemctl restart tinydm'
```

The tools take the port from `NURA_VM_PORT` with `-V` (`NURA_VM_PORT=2233 tools/screenshot.sh -V out.png`).

## Side by side: upstream zynthian and the Qt port

`tools/qemu_compare.sh` runs two VMs at the V5 kit's screen size (800x480, its MIPI DSI panel;
scale 1 in both): one with the Qt port, one with upstream zynthian-ui, the Tk UI (upstream's
tomita branch, which the Qt port is based on, with the port patches). Default: **Arch**, two
overlays of arch-builds' zynthian base ([Arch VMs](#arch-vms)); `--distro nura` runs the Nura pair
as before ([below](#the-nura-pair)).

```sh
cd ~/bastel/github/zynthian-ui
tools/qemu_compare.sh start          # pair 1: compare1-qt + compare1-tk, headless (-g: windows)
tools/qemu_compare.sh --owner <session> -n 2 start   # a new pair of your own (compare2-qt, -tk)
tools/qemu_compare.sh shot DIR       # DIR/qt.png, DIR/tk.png, DIR/side-by-side.png (Tk left)
tools/qemu_compare.sh ssh tk 'journalctl -t zynthian-kiosk --no-pager | tail'
tools/qemu_compare.sh status         # PIDs, ports, the UI package and ZYNTHIAN_UI of each
tools/qemu_compare.sh stop           # the overlays stay (rm: delete both)

tools/sync_ui.sh --vm compare1-qt -R             # this checkout into the Qt VM, RESTART_UI
tools/zynctl.sh --vm compare1-qt SCREEN_ADMIN    # CUIAs / screen state over the websocket
tools/zynctl.sh --vm compare1-tk SCREEN_ADMIN    # the same in the Tk VM
tools/screenshot.sh --vm compare1-tk -s 1 tk.png
tools/zyninject.sh --vm compare1-qt script.py
```

- **Pair N** (`-n N`, default 1): overlays `$ZYN_VM_BASE/compareN-qt` and `compareN-tk` (`-d BASE`
  for others: `BASE-qt`, `BASE-tk`), the names for the other tools' `--vm`. Fixed ports, kept in
  each overlay's `vm.env` (the allocators of `vm_new.sh` and arch-builds' `vm.sh` skip them): pair 1
  SSH **2242** (Qt) / **2243** (Tk), webconf 8100 / 8101, websocket 8390 / 8391; pair N the same
  + 10 (N - 1) (pair 2: 2252/2253). `-p PORT` / `-W PORT` move them. So `-V` with
  `NURA_VM_PORT=2242` / `2243` works as with the Nura pair. A taken port stops `start` with its
  holder.
- **Owner, purpose**: a new pair (first start, `-r`) needs `--owner <session>` (or
  `ZYN_VM_OWNER` / `VM_OWNER`); purpose default "Qt/Tk compare pair N" (`--purpose TEXT`). `-r`
  keeps the old overlays' owner and purpose. Pair 1 belongs to qt6-port.
- **First start** (or `-r`: new overlays of the current base): `vm.sh new`, then once per overlay
  `pacman -Syu` and grim (both VMs at the same state of arch-builds' repository: the same
  zynthian-data, factory snapshots, engines). Two new overlays to both UIs up: about 40 s.
- **Each start**: the Qt VM gets `zynthian-ui` (the Qt port) and `ZYNTHIAN_UI=qt`; the Tk VM
  arch-builds' **`zynthian-ui-tomita`** (replaces `zynthian-ui`, which it provides, so
  zynthian-desktop, webconf and the rest stay) and `ZYNTHIAN_UI=tk`. Both `ZYNTHIAN_OUTPUT_SCALE=1`
  and `ZYNTHIAN_UI_WS_BIND=0.0.0.0` in `/etc/default/zynthian`; the session (greetd) restarts when
  any of it changed.
- `-T port`: this repository's own Tk UI in the Tk VM instead (`zynthian-ui` with
  `ZYNTHIAN_UI=tk`): not upstream's code. A later `start` without `-T` switches back to tomita.
  `-T vangelis` is Nura only. If arch-builds' repository has no `zynthian-ui-tomita`, `start` says
  so and stops (no silent fallback to `-T port`).
- **The Tk VM's websocket**: upstream's UI ignores `ZYNTHIAN_UI_WS_BIND` and listens on
  127.0.0.1:8370 only, which QEMU's forward doesn't reach. The script adds a systemd socket proxy
  in the Tk VM (`zynthian-ws-proxy.socket`, the guest's 10.0.2.15:8370 to 127.0.0.1:8370; disabled
  again with `-T port`, whose UI binds 0.0.0.0 itself), so `zynctl.sh --vm compare1-tk` works as in
  the Qt VM. webconf's bridge works too: `tools/zynctl.sh --url ws://localhost:8101/zynws`.
- `-g`: GTK windows (arch-builds' VMs have no host audio: silent either way). `-m` (default 4G) and
  `-c` (default 4) per VM; `-R WxH` the screen. `-l` (a LAN between the VMs) and `-i` are Nura
  only.
- Both run the factory data and snapshots of the same packages; content packs aren't in the Arch
  base ([Arch VMs](#arch-vms)), so the SFZ chains of the factory snapshots stay silent in both
  (`vm_new.sh factory-content NAME` installs them: [Test plugins and factory
  content](#test-plugins-and-factory-content)).
- Driving both the same way (CUIAs, touch with `wlrctl`, keys with `wtype`): zynthian-stuff's
  `ui-parity/TESTPLAN.md`. Inside the VMs: `pgrep -f 'zynthian_(qt_)?main[.]py'` (the Tk VM runs
  `zynthian_main.py`), the session log `journalctl -t zynthian-kiosk`, packages with `pacman`.

Checked 2026-12-17 (base arch-zynthian-20261217-3): pair 1 created and started, the Qt VM on
zynthian-ui 2610_git20261215223711-1, the Tk VM on zynthian-ui-tomita 0_git20261213-2 (upstream
tomita 606ecf3b + the 32 port patches), both 800x480, identical factory snapshots; `sync_ui.sh --vm
compare1-qt -R`, `zynctl.sh --vm` on both, `-T port` and back.

### The Nura pair

`--distro nura` (or `-d` a directory with a Nura VM): two VMs from nura-builds' image or overlays
of the Nura base (`-b`), the Tk VM with nura-builds' `zynthian-ui-tomita` (`-T vangelis` for the
stable branch). Nura's image is only rebuilt weekly for the builder VMs, so this pair is for
existing disks.

```sh
tools/qemu_compare.sh --distro nura start   # headless, silent (-g: windows and sound)
NURA_VM_PORT=2242 tools/sync_ui.sh -V -r
```

- Directories `$ZYN_VM_BASE/nura-builds-compare-qt` and `-tk` (`-d BASE`; ZYN_VM_BASE unset:
  `~/.cache`), SSH ports 2242 (Qt) and 2243 (Tk), webconf 8100 and 8101 (taken by the builder VM
  2240: `-W 8104`), websocket 8390 and 8391 (`-p PORT` moves them): the same ports as Arch's pair
  1, so only one of the two runs at a time. The other tools reach them with `-V` and
  `NURA_VM_PORT=2242` / `2243`.
- A new disk (first start, `-r`) links the user's downloaded image (`-i` for another), and is set up
  once: SSH key, sudo, no firewall and the sequencer's 1 ms timer (`qemu_setup.sh`), nura-builds' package repository (the image has none),
  `apk upgrade`, grim and font-dejavu, and
  `ZYNTHIAN_OUTPUT_SCALE=1` in `/etc/default/zynthian` (the image's kiosk package before r21 uses the
  Duet's scale 1.5 in a VM). Then `switch_ui.sh` installs each VM's zynthian-ui package.
- The Tk VM needs `zynthian-ui-tomita` (or `-vangelis`) in nura-builds' **x86_64** release (its
  `upstream` stage, published by Run workflow > architecture `x86_64`). Until then `-T port` runs
  this repository's own Tk UI (`ZYNTHIAN_UI=tk`) in the Tk VM instead: not upstream's code.
- Both VMs together: about 6 GB of memory (`-m` per VM, default 3G) and half of this machine's
  CPUs each.
- Black Tk screen, the session restarting every few seconds (`journalctl -b | grep -c "Started
  Tiny"` grows): the Tk UI dies at start; its log is `~/.local/state/tinydm.log` in the VM. Seen
  with images before 2026-11-09: zynthian-ui didn't depend on font-dejavu yet (`OSError: cannot open
  resource` from the mixer's `DejaVuSans.ttf`); the script installs it.

## Several zynthians: a LAN between the VMs

QEMU's user-mode network (`-netdev user`, SSH and webconf forwarded) lets a VM reach the host
(10.0.2.2) but not another VM. For master/slave tests ([multi-zynthian-protocol.md](multi-zynthian-protocol.md))
`run_qemu.sh -L MAC` adds a second NIC on a VM-to-VM LAN, without root: QEMU's socket multicast
netdev (`-netdev socket,mcast=230.0.0.1:12345,localaddr=127.0.0.1`); every VM started with `-L`
on this machine is on it (another group: `NURA_QEMU_LAN=230.0.0.2:12346`). The MAC must be unique
per VM.

`qemu_compare.sh -l` does it for its two VMs and gives them static addresses on that NIC
(NetworkManager connection `zynlan`, kept on the disk): **192.168.77.1** (Qt VM, SSH 2242) and
**192.168.77.2** (the other VM, SSH 2243). Start (or restart) them with it:

```sh
tools/qemu_compare.sh stop                # VMs running without the LAN
tools/qemu_compare.sh -g -l start         # windows; without -g headless
tools/qemu_compare.sh ssh qt ping -c1 192.168.77.2
```

- `localaddr=127.0.0.1`: multicast on the loopback interface. Through the default interface the
  host's own sockets didn't get the looped frames on this machine (a plain Python multicast test
  showed the same), and the VMs' frames would go out to the real LAN.
- The guest's NIC has a NetworkManager "stable" cloned MAC: `qemu_compare.sh` finds the NIC by its
  permanent address (`ip -o link`, `permaddr`).
- The VMs have no firewall (see "One-time setup per disk"). On the devices postmarketOS' firewall
  drops incoming UDP: the master/slave ports and mDNS need a rule in `/etc/nftables.d/` that no
  package installs yet (checked 2026-12-13: zynthian-webconf's `50_zynthian-webconf.nft` opens only
  TCP 8080; the Pi kit's device package masks nftables instead).
  Checked 2026-11-11: ping both ways, OSC request round trip 0.3 ms.
- mDNS: both VMs are called `nura-zynthian` (the image's host name), so `.local` names don't tell
  them apart; the master/slave set-up finds slaves by broadcast or by address
  (`ZYNTHIAN_MULTI_SLAVES=192.168.77.2`), not by name.

Master/slave set-up of the two VMs (the second runs this branch headless instead of upstream's Tk
UI; back to that: `NURA_VM_PORT=2243 tools/switch_ui.sh -V tomita` and `ZYNTHIAN_UI=tk` in its
`/etc/default/zynthian`):

```sh
NURA_VM_PORT=2243 tools/switch_ui.sh -V -n qt     # this repository's package (has the headless mode)
NURA_VM_PORT=2243 tools/sync_ui.sh -V             # this branch's code
tools/qemu_compare.sh ssh tk 'sudo sed -i "s/^ZYNTHIAN_UI=.*/ZYNTHIAN_UI=headless/" /etc/default/zynthian
    echo "export ZYNTHIAN_MULTI_NAME=slave-vm" | sudo tee -a /etc/default/zynthian'
tools/qemu_compare.sh ssh tk sudo reboot          # /etc/default/zynthian is read at session start
NURA_VM_PORT=2242 tools/sync_ui.sh -V             # the master
tools/qemu_compare.sh ssh qt 'echo "export ZYNTHIAN_MULTI_MODE=master" >> ~/.config/zynthian/zynthian_custom_config.sh'
NURA_VM_PORT=2242 tools/sync_ui.sh -V -R          # restart the Qt UI (RESTART_UI)
```

Afterwards code changes go to the slave with `NURA_VM_PORT=2243 tools/sync_ui.sh -V -R` (the
headless slave handles RESTART_UI on port 1370 too).

## Grow a disk

New disks get 8 GB (`-s SIZE`, the test VM 12 GB), a root filesystem of 7.2 GB: a Qt VM with
plugins and a few apk upgrades fills it (2026-11-25: the compare pairs' Qt VMs at 89-93 %, an apk
upgrade ran out of space). The image is raw, GPT, root last (`vda2`, ext4), and its kernel command
line has `pmos.force-partition-resize`: the initramfs grows the root partition to the disk at
each boot. Its offline `resize2fs` refuses a filesystem without a recent full fsck, though, so the
filesystem is grown online in the guest. With the VM stopped:

```sh
tools/run_qemu.sh --distro nura -s 16G -d "$VM" -D none -A silent -p 2232 -w 8092 < /dev/null > "$VM/run.log" 2>&1 &
# (-s for an existing, smaller disk grows the file: truncate, the data stays; run.log says so)
ssh -p 2232 user@127.0.0.1 'sudo resize2fs /dev/vda2 && df -h /'
```

The same by hand: `truncate -s 16G "$VM/zynthian-qemu-amd64.img"`, boot, `sudo resize2fs /dev/vda2`.
`qemu_compare.sh` and `test_vm.sh` pass no size for existing disks (test_vm.sh's `-s 12G` grows only
smaller ones); for them start `run_qemu.sh -s` once on their directory as above (ports of the
pair: qemu_compare.sh's), then use them as usual. Done 2026-11-25 for the compare pairs
(2242/2243, 2252/2253): 16 GB, root 15 GB.

## Stop

```sh
kill $(cat "$VM/qemu.pid")
```

## Troubleshooting

- `QEMU lacks modules ...`: the user has to install them (the message names the packages).
- `no OpenGL for QEMU: no DRM render node (/dev/dri/renderD*)` (or `egl-headless doesn't
  initialise`; QEMU's own words: `egl: render node init failed`, `eglInitialize failed:
  EGL_NOT_INITIALIZED`): seen after a kernel update without a reboot. Fixes: reboot, or recreate the
  DRM device nodes with `sudo udevadm trigger --subsystem-match=drm --action=add`. `-n` starts without
  OpenGL (software rendering in the guest) when that is what you want.
- `host port N (...) is taken by ...`: another VM (often another session's pair) holds it; choose
  other ports (`run_qemu.sh -p/-w/-S`, `test_vm.sh -p` or `NURA_TEST_VM_PORT`, `qemu_compare.sh
  -p/-W`), see `tools/run_qemu.sh -l`.
- `can't download the image`: GitHub's release downloads fail at times (HTTP 503/504; the script
  retries through the API); copy the user's image from `~/.cache/nura-builds` instead.
- No SSH after a minute: `tail $VM/serial.log` (a login prompt there means the system is up).
- zynthian hangs removing chains (a snapshot load that never finishes; a thread dump shows
  `zynmixer.remove_strip` → `removeStrip`): the VM has no sound card with `-A none`, and its PipeWire
  graph can stop (pw-top: every node at quantum 0, zynthian's nodes driven by `Midi-Bridge`). zynmixer
  waits for a JACK period that never comes (upstream log: `removeStrip()`). Restart the session
  (`sudo systemctl restart tinydm`); for long runs use `-A silent` (an Intel HDA card on QEMU's
  `none` backend: the guest's audio clock runs, nothing reaches the host). Seen 2026-11-08, cause
  of the stop not known yet.
- SSH times out "during banner exchange" after a reboot of the VM: the guest got 10.0.2.16, the
  port forward goes to 10.0.2.15. Before 2026-11-09 the firmware tried PXE on the virtio NIC before
  the disk, with the NIC's own MAC, and took .15 from QEMU's DHCP; NetworkManager (cloned "stable"
  MAC) then got .16 and asks for it again at every boot. `run_qemu.sh` now boots the disk first
  (`bootindex=0`, no NIC ROM, OVMF's PXE off). A disk that has the .16 lease: start it fresh (`-r`),
  or delete `/var/lib/NetworkManager/internal-*-eth0.lease` in the guest. Not with `debugfs -w` on
  a VM that was killed: the ext4 journal replay at the next boot brings the file back.
