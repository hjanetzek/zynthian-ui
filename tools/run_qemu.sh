#!/bin/sh
# Run zynthian's public QEMU image on this desktop: KVM, OpenGL through virgl (virtio-vga-gl: the
# guest's Mesa renders on the desktop's GPU), PipeWire audio, SSH and webconf forwarded, USB devices
# (MIDI controllers) passed through. Two images (--distro):
#
#   arch (default; ZYN_VM_DISTRO): arch-builds' zynthian-arch-amd64.qcow2 (Arch Linux, release
#        "zynthian-latest"): downloaded to the cache directory and checked against its .sha256,
#        then copied once to disk.qcow2 there (the download stays pristine); later runs boot the same
#        disk (state kept) until -r or -u. A qcow2 with zstd-compressed clusters (QEMU 5.1 or newer):
#        nothing to unpack. arch-builds docs/qemu-image.md
#   nura: nura-builds' zynthian-qemu-amd64.img.zst (Nura, postmarketOS; the engine of tools/vm_new.sh
#        --distro nura, test_vm.sh --distro nura and qemu_compare.sh), unpacked once to the cache
#        directory
#
#   tools/run_qemu.sh [--distro arch|nura] [--desktop] [options] [IMAGE]
#
# IMAGE: a disk to boot instead of the download: a .qcow2 (booted in place, e.g. an overlay of the
# base VM: tools/vm_new.sh, docs/qemu-testing.md "The base VM"; keep a copy, it is changed), an .img
# (raw) or an .img.zst (unpacked to the cache directory).
#
#   --distro D  arch (default) or nura: the image downloaded, the cache directory, the hints printed
#   --desktop   a desktop trial: the screen 1280x800 (-R wins), and once the VM is up (in the
#               background, its progress here and in desktop.log in the cache directory) the Qt
#               UI in the touch DAW layout with the Slate theme and the software mouse pointer
#               (the hardware one is drawn upside down or not at all in some desktops' QEMU
#               windows; images from 2026-12-17 on read the setting): tools/qemu_setup.sh
#               --desktop, with the password, idempotent (the session restarts once when it
#               changes something). Admin > Theme / Layout change them again
#   -u          download the newest image (if the release has a newer one) and start from it
#   -F          only download the newest image (as -u) to the cache directory, print its path and
#               exit: no unpacking, no VM (nura: tools/vm_base.sh --distro nura create)
#   -r          start from a fresh copy of the downloaded image (discards the VM's changes)
#   -s SIZE     disk size of a fresh copy (default 8G). Given for an existing disk that is smaller,
#               it grows that one (raw: the file only grows, the data stays; qcow2: qemu-img resize).
#               arch: systemd-repart grows the root partition and its filesystem at the next boot.
#               nura: postmarketOS grows its root partition to the disk at each boot
#               (pmos.force-partition-resize); the root filesystem then once in the guest: sudo
#               resize2fs /dev/vda2 (docs/qemu-testing.md)
#   -m MEM      memory (default 4G)
#   -c CPUS     virtual CPUs (default: half of this machine's)
#   -R WxH      the screen's resolution (default 800x480: the V5 kit's display; --desktop 1280x800),
#               e.g. 1280x800 (16:10 as the Duet: 1920x1200 at the kiosk's scale 1.5), 1024x600,
#               480x320 (v4).
#               With a window the kiosk sets it from SMBIOS (nura: postmarketos-ui-zynthian r21 or
#               newer; arch: images from arch-builds 98b7746 on; older ones start at 640x480: set
#               ZYNTHIAN_OUTPUT_MODE=WxH in the guest's /etc/default/zynthian, restart greetd)
#   -D DISPLAY  gtk (default), sdl, or none: no window (agents, tests; screenshots with grim in the
#               guest): OpenGL through egl-headless (qemu-ui-egl-headless). Headless (or without a
#               terminal) the serial console goes to serial.log in the cache directory, QEMU's PID
#               to qemu.pid. With QEMU display options after a comma, e.g. -D gtk,zoom-to-fit=off
#   -n          no OpenGL (software rendering in the guest: slow, for checking a GL problem). Only
#               on request: without OpenGL on this machine (no DRM render node, EGL failing, QEMU
#               without its GL modules) the script stops with the cause instead of falling back
#   -A AUDIO    virtio (default: virtio-sound, QEMU 8.2+) or hda (emulated Intel HDA), none, or
#               silent (Intel HDA without host output: the guest's audio clock runs, nothing is
#               heard; for long unattended zynthian tests, where -A none can stall PipeWire's graph)
#   -U VID:PID  pass a USB device through (repeatable), e.g. -U 17cc:1140 (Maschine Mk2). Needs
#               write access to its /dev/bus/usb node (a udev rule, or run as root)
#   -p PORT     host port for the VM's SSH (default 2222, or the next free one: ssh -p PORT user@localhost)
#   -w PORT     host port for the VM's webconf (default 8080, or the next free one: http://localhost:PORT)
#   -S PORT     host port for the UI's websocket (8370 in the VM; default 8371, or the next free one:
#               never 8370 itself, the port of a zynthian running on this desktop;
#               ws://localhost:PORT, e.g. the zynthian-operator skill's zynctl.py --host localhost --port
#               PORT). Only in a VM set up with tools/qemu_setup.sh (our VMs: vm_new.sh, test_vm.sh,
#               qemu_compare.sh): a fresh image's UI listens on its 127.0.0.1 only (and Nura's
#               firewall drops the forward). There use webconf's bridge, ws://localhost:WEBCONF/zynws
#               (-w's port). Nura's sshd doesn't allow port forwarding (ssh -L)
#   -d DIR      cache directory (default $ZYN_VM_BASE/arch-builds, nura: .../nura-builds; ZYN_VM_BASE
#               defaults to ~/.cache)
#   -l          list this user's running QEMU VMs (PID, disk, forwarded host ports) and exit
#   -L MAC      a second NIC on a VM-to-VM LAN (no root needed): QEMU's socket multicast netdev,
#               shared by every VM started with -L on this machine (and the same group). MAC must be
#               unique per VM, e.g. 52:54:00:77:00:01. The group: NURA_QEMU_LAN (default
#               230.0.0.1:12345). The guests get their addresses on it themselves (qemu_compare.sh -l
#               sets static ones with NetworkManager)
#
# Given ports (-p, -w, -S) that are taken stop the script, naming the holder (NURA_QEMU_PORT_HINT:
# the wrapper's own options for other ports, e.g. test_vm.sh's -p).
#
# Both images: user "user", password "raspberry" (SSH with the password; tools/qemu_setup.sh installs
# your key and passwordless sudo). Arch: no factory content packs (sudo zynthian-factory-content).
# The test VMs of the other tools (tools/vm_new.sh NAME: Arch overlays made by arch-builds' tools/vm.sh)
# don't use this script; Nura's do (with --distro nura).
#
# Needs qemu-system-x86_64 (with the virtio-vga-gl device: QEMU's GL/virglrenderer support),
# qemu-img, OVMF (UEFI firmware: Arch edk2-ovmf, Debian/Ubuntu ovmf), curl, sha256sum, zstd (nura);
# /dev/kvm for full speed (without it QEMU emulates, slowly).
set -eu

usage() { sed -n '2,/^set -eu/{/^set -eu/d;s/^# \{0,1\}//;p}' "$0"; exit "${1:-0}"; }

# check_distro, vm_default_distro (vm_common.sh)
. "$(cd "$(dirname "$0")" && pwd)/vm_common.sh"

cache= distro=${ZYN_VM_DISTRO:-} desktop=0
update=0 fetch=0 reset=0 size=8G mem=4G cpus= res= display=gtk gl=on audio=virtio usb= ssh_port= web_port= ws_port= lan_mac= list=0 size_given=0
while getopts uFrs:m:c:R:D:nA:U:p:w:S:d:lL:h-: opt; do
	case $opt in
		u) update=1 ;;
		F) fetch=1 update=1 ;;
		r) reset=1 ;;
		s) size=$OPTARG size_given=1 ;;
		m) mem=$OPTARG ;;
		c) cpus=$OPTARG ;;
		R) res=$OPTARG ;;
		D) display=$OPTARG ;;
		n) gl=off ;;
		A) audio=$OPTARG ;;
		U) usb="$usb $OPTARG" ;;
		p) ssh_port=$OPTARG ;;
		w) web_port=$OPTARG ;;
		S) ws_port=$OPTARG ;;
		d) cache=$OPTARG ;;
		l) list=1 ;;
		L) lan_mac=$OPTARG ;;
		h) usage ;;
		-)
			case $OPTARG in
				distro=*) distro=${OPTARG#distro=} ;;
				distro)
					eval "distro=\${$OPTIND:-}"
					OPTIND=$((OPTIND + 1))
					;;
				desktop) desktop=1 ;;
				*) usage 1 ;;
			esac
			;;
		*) usage 1 ;;
	esac
done
shift $((OPTIND - 1))
# The screen: -R, else 1280x800 for --desktop, else the V5 kit's
[ -n "$res" ] || { [ $desktop = 1 ] && res=1280x800 || res=800x480; }
[ $# -le 1 ] || usage 1
distro=${distro:-$vm_default_distro}
check_distro "$distro"
[ "$distro" != zynthianos ] || die "ZynthianOS VMs: tools/zynthianos_vm.sh --vm NAME (start, run-tests, ...; docs/zynthianos-vm.md)"

# The release's image: its repository, file and cache directory
if [ "$distro" = arch ]; then
	repo=arch-builds image_name=zynthian-arch-amd64.qcow2
else
	repo=nura-builds image_name=zynthian-qemu-amd64.img.zst
fi
url=https://github.com/hjanetzek/$repo/releases/download/zynthian-latest/$image_name
[ -n "$cache" ] || cache=${ZYN_VM_BASE:-${XDG_CACHE_HOME:-$HOME/.cache}}/$repo

# This user's QEMU processes: their disk (the first -drive with if=none: run_qemu.sh's, also other
# scripts' virtio disks) and forwarded host ports (hostfwd=tcp:ADDR:HOSTPORT-:GUESTPORT)
qemu_disk() { tr '\0' '\n' < "/proc/$1/cmdline" 2>/dev/null | sed -n 's/^file=\([^,]*\),.*if=none.*/\1/p; s/^.*if=virtio.*file=\([^,]*\).*/\1/p' | head -n 1; }
qemu_ports() {
	tr '\0' '\n' < "/proc/$1/cmdline" 2>/dev/null | tr ',' '\n' |
		sed -n 's/^hostfwd=[a-z]*:[0-9.]*:\([0-9]*\)-[0-9.]*:\([0-9]*\)$/\1->\2/p' | paste -sd ' ' -
}
if [ $list = 1 ]; then
	found=0
	for pid in $(pgrep -u "$(id -u)" -f '^qemu-system' || true); do
		found=1
		echo "PID $pid: disk $(qemu_disk "$pid"), ports (host->guest) $(qemu_ports "$pid")"
	done
	[ $found = 1 ] || echo "no QEMU VMs running"
	exit 0
fi

for cmd in qemu-system-x86_64 qemu-img curl sha256sum $([ "$distro" = arch ] || echo zstd); do
	command -v "$cmd" >/dev/null || { echo "$cmd not found" >&2; exit 1; }
done

# The release file through GitHub's API (when the download URL fails: seen with HTTP 504 for
# release downloads while the API's asset URL worked); without authentication (60 API calls/hour)
download_api() {
	echo "retrying through the GitHub API" >&2
	api=https://api.github.com/repos/hjanetzek/$repo/releases/tags/zynthian-latest
	asset=$(curl -fsL "$api" | tr '{},' '\n\n\n' | grep -B8 "\"name\": *\"$image_name\"" |
		sed -n 's|.*"url": *"\(https://api.github.com/[^"]*/assets/[0-9]*\)".*|\1|p' | tail -n 1)
	[ -n "$asset" ] || { echo "no $image_name in the release" >&2; return 1; }
	curl -fLR --progress-bar "$@" -H "Accept: application/octet-stream" -o "$zst.part" "$asset"
}

# Arch: the download against the release's .sha256 (a few seconds after a new image's upload the
# .sha256 is still the previous one's: asked again after 15 s). Not for Nura (no .sha256 published)
check_sha256() {
	want=$(curl -fsL "$url.sha256" | cut -d ' ' -f 1) || want=
	have=$(sha256sum "$1" | cut -d ' ' -f 1)
	[ "$want" != "$have" ] || return 0
	echo "checksum differs from $url.sha256 (a new image being published?): asking again in 15 s" >&2
	sleep 15
	want=$(curl -fsL "$url.sha256" | cut -d ' ' -f 1) || want=
	[ "$want" = "$have" ] || { echo "sha256 mismatch: $have, the release says ${want:-nothing}" >&2; return 1; }
}

# The release's image to $zst (the download: an .img.zst for nura, the .qcow2 for arch): downloaded
# when missing or (-u) when the release has a newer one (then reset=1: a fresh disk from it)
fetch_image() {
	if [ ! -f "$zst" ] || [ $update = 1 ]; then
		echo "downloading $url"
		old=$(stat -c %Y "$zst" 2>/dev/null || echo 0)
		# -z: only if the release's file is newer than the local copy; -R: keep its time
		if [ -f "$zst" ]; then
			set -- -z "$zst"
		else
			set --
		fi
		if ! curl -fLR --progress-bar "$@" -o "$zst.part" "$url" && ! download_api "$@"; then
			rm -f "$zst.part"
			echo "can't download $url: is it published yet?" >&2
			[ -f "$zst" ] || exit 1
			echo "using the downloaded $zst" >&2
		fi
		set --
		if [ -s "$zst.part" ] && [ "$distro" = arch ] && ! check_sha256 "$zst.part"; then
			rm -f "$zst.part"
			[ -f "$zst" ] || exit 1
			echo "using the downloaded $zst" >&2
		fi
		if [ -s "$zst.part" ]; then
			mv "$zst.part" "$zst"
		else
			rm -f "$zst.part"
		fi
		[ "$(stat -c %Y "$zst")" = "$old" ] || reset=1
	fi
}

# -F: only the download
if [ $fetch = 1 ]; then
	mkdir -p "$cache"
	zst=$cache/$image_name
	fetch_image
	echo "$zst"
	exit 0
fi

# UEFI firmware (the image boots with systemd-boot)
ovmf=
for f in /usr/share/edk2/x64/OVMF.4m.fd /usr/share/edk2/x64/OVMF.fd /usr/share/OVMF/OVMF.fd \
	/usr/share/edk2/ovmf/OVMF.fd /usr/share/qemu/ovmf-x86_64.bin /usr/share/ovmf/OVMF.fd; do
	[ -f "$f" ] && { ovmf=$f; break; }
done
[ -n "$ovmf" ] || { echo "no OVMF (UEFI) firmware found: install edk2-ovmf (Arch) or ovmf (Debian/Ubuntu)" >&2; exit 1; }

# QEMU's optional modules (distributions package them separately: on Arch qemu-hw-display-*,
# qemu-ui-*, qemu-audio-*, qemu-hw-usb-host; Debian/Ubuntu: qemu-system-gui, qemu-system-modules-*)
devices=$(qemu-system-x86_64 -device help 2>/dev/null)
audiodevs=$(qemu-system-x86_64 -audiodev help 2>/dev/null)
displays=$(qemu-system-x86_64 -display help 2>/dev/null)
missing=
has_device() { echo "$devices" | grep -q "name \"$1\""; }
if [ "$gl" = on ]; then
	# (the -gl modules need the plain virtio-gpu/-vga ones too: without them QEMU lists none)
	has_device virtio-vga-gl || missing="$missing qemu-hw-display-virtio-gpu qemu-hw-display-virtio-gpu-gl qemu-hw-display-virtio-gpu-pci qemu-hw-display-virtio-gpu-pci-gl qemu-hw-display-virtio-vga qemu-hw-display-virtio-vga-gl qemu-ui-opengl"
else
	has_device virtio-vga || missing="$missing qemu-hw-display-virtio-vga qemu-hw-display-virtio-gpu"
fi
if [ "$display" = none ]; then
	# Headless: OpenGL through egl-headless
	[ "$gl" = off ] || echo "$displays" | grep -qx egl-headless || missing="$missing qemu-ui-egl-headless"
else
	echo "$displays" | grep -qx "${display%%,*}" || missing="$missing qemu-ui-${display%%,*}"
fi
if [ "$audio" != none ] && [ "$audio" != silent ]; then
	echo "$audiodevs" | grep -qx -e pipewire -e pa || missing="$missing qemu-audio-pipewire"
fi
if [ -n "$usb" ]; then
	has_device usb-host || missing="$missing qemu-hw-usb-host"
fi
if [ -n "$missing" ]; then
	echo "QEMU lacks modules this needs; on Arch: sudo pacman -S$missing" >&2
	echo "(Debian/Ubuntu: sudo apt install qemu-system-gui qemu-system-modules-opengl)" >&2
	echo "(or -n for no OpenGL, -A none for no audio)" >&2
	exit 1
fi

# OpenGL on this machine: QEMU renders through a DRM render node (egl-headless opens the first
# /dev/dri/renderD*). Missing, it fails late ("egl: render node init failed", "eglInitialize
# failed: EGL_NOT_INITIALIZED"), e.g. after a kernel update without a reboot. A clear error then,
# no silent fallback to software rendering: -n is that, on request
gl_error() {
	echo "no OpenGL for QEMU: $1" >&2
	echo "fixes: reboot (after a kernel update the running kernel's GPU modules can be gone), or" >&2
	echo "recreate the DRM device nodes: sudo udevadm trigger --subsystem-match=drm --action=add" >&2
	echo "(-n starts without OpenGL: software rendering in the guest, slow)" >&2
	exit 1
}
if [ "$gl" = on ]; then
	node=
	for n in /dev/dri/renderD*; do
		[ -e "$n" ] && { node=$n; break; }
	done
	[ -n "$node" ] || gl_error "no DRM render node (/dev/dri/renderD*)"
	[ -r "$node" ] && [ -w "$node" ] ||
		gl_error "no access to $node (owner $(stat -c %U:%G "$node"), mode $(stat -c %A "$node"); the render group?)"
	# Headless: does egl-headless initialise? (a QEMU without a machine, quit at once over QMP:
	# a fraction of a second)
	if [ "$display" = none ]; then
		probe=$(printf '%s\n' '{"execute":"qmp_capabilities"}' '{"execute":"quit"}' |
			timeout 20 qemu-system-x86_64 -nodefaults -machine none -display egl-headless -qmp stdio 2>&1 >/dev/null) ||
			gl_error "egl-headless doesn't initialise on $node: $(echo "$probe" | grep -v '^$' | tail -n 2 | tr '\n' ' ')"
	fi
fi

[ -n "$cpus" ] || cpus=$(( $(nproc) / 2 ))
[ "$cpus" -ge 1 ] || cpus=1

# Host ports: the given ones, else the first free one from the default on
port_free() { ! ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; }
free_port() {
	p=$1
	while ! port_free "$p"; do p=$((p + 1)); done
	echo "$p"
}
# A given port that is taken: stop, naming the holder (ss shows this user's processes; QEMU's disk
# from /proc), else QEMU fails late with "Could not set up host forwarding rule"
port_check() {
	port_free "$2" && return 0
	holder=$(ss -Hltnp "sport = :$2" 2>/dev/null | sed -n 's/.*users:(("\([^"]*\)",pid=\([0-9]*\),.*/\2 \1/p' | head -n 1)
	pid=${holder%% *}
	if [ -z "$holder" ]; then
		holder="another user's process (sudo ss -ltnp 'sport = :$2' names it)"
	elif d=$(qemu_disk "$pid") && [ -n "$d" ]; then
		holder="PID $pid (${holder#* }, disk $d, ports $(qemu_ports "$pid"))"
	else
		holder="PID $pid (${holder#* }: $(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | cut -c1-120))"
	fi
	echo "host port $2 ($1) is taken by $holder" >&2
	echo "choose other ports: ${NURA_QEMU_PORT_HINT:-run_qemu.sh -p (SSH), -w (webconf), -S (websocket)}; running VMs: run_qemu.sh -l" >&2
	exit 1
}
[ -z "$ssh_port" ] || port_check SSH "$ssh_port"
[ -z "$web_port" ] || port_check webconf "$web_port"
[ -z "$ws_port" ] || port_check websocket "$ws_port"
[ -n "$ssh_port" ] || ssh_port=$(free_port 2222)
[ -n "$web_port" ] || web_port=$(free_port 8080)
[ "$web_port" != "$ssh_port" ] || web_port=$(free_port $((web_port + 1)))
# not 8370: that's a zynthian on this desktop (run_checkout.sh refuses to start when it's taken)
[ -n "$ws_port" ] || ws_port=$(free_port 8371)

# The disk (after the checks: no download or unpacking for a VM that can't start): a given .img or
# .qcow2 as it is; a .img.zst (given or downloaded) unpacked to the cache; arch's download copied to
# disk.qcow2 there (the download stays as it is: -r copies it again)
mkdir -p "$cache"
fresh=0
if [ $# -eq 1 ] && [ "${1%.zst}" = "$1" ]; then
	disk=$1
elif [ $# -eq 0 ] && [ "$distro" = arch ]; then
	zst=$cache/$image_name
	fetch_image
	disk=$cache/disk.qcow2
	if [ ! -f "$disk" ] || [ $reset = 1 ]; then
		echo "copying $zst to $disk"
		cp --reflink=auto "$zst" "$disk.tmp" && mv "$disk.tmp" "$disk"
		fresh=1
	fi
else
	if [ $# -eq 1 ]; then
		zst=$1
	else
		zst=$cache/$image_name
		fetch_image
	fi
	disk=$cache/$(basename "${zst%.zst}")
	if [ ! -f "$disk" ] || [ $reset = 1 ]; then
		echo "unpacking $zst"
		zstd -d -q -f "$zst" -o "$disk"
		truncate -s ">$size" "$disk"
	fi
fi
# The disk's format: qcow2 (its magic "QFI\xfb"), else raw
fmt=raw
[ "$(head -c 3 "$disk" 2>/dev/null)" != QFI ] || fmt=qcow2
# -s for an existing disk (and arch's fresh copy, 8G as downloaded): grow it (never shrinks). Arch:
# systemd-repart grows the root partition and its filesystem at the next boot. Nura: the initramfs
# grows the root partition; its offline resize2fs refuses a filesystem without a recent full fsck,
# so the filesystem is grown online in the guest
if [ "$distro" = arch ]; then
	grown="disk grown to $size: the root partition and filesystem grow at the next boot"
else
	grown="disk grown to $size: after the boot grow the root filesystem in the guest: sudo resize2fs /dev/vda2"
fi
if [ $size_given = 1 ] || [ $fresh = 1 ]; then
	if [ $fmt = qcow2 ]; then
		old_size=$(qemu-img info -U "$disk" | sed -n 's/^virtual size: .*(\([0-9]*\) bytes)/\1/p')
		new_size=$(numfmt --from=iec "$size")
		if [ "$new_size" -gt "$old_size" ]; then
			qemu-img resize -q "$disk" "$size"
			echo "$grown"
		fi
	else
		old_size=$(stat -c %s "$disk")
		truncate -s ">$size" "$disk"
		if [ "$(stat -c %s "$disk")" != "$old_size" ]; then
			echo "$grown"
		fi
	fi
fi
# qcow2: the guest's discards (fstrim) free the space in the file
drive_opts=
[ $fmt = raw ] || drive_opts=,discard=unmap

set -- -nodefaults -machine q35 -smp "$cpus" -m "$mem" \
	-drive "if=pflash,format=raw,readonly=on,file=$ovmf" \
	-drive "file=$disk,format=$fmt,if=none,id=disk$drive_opts" -device virtio-blk-pci,drive=disk,bootindex=0 \
	-device virtio-tablet-pci -device virtio-keyboard-pci \
	-netdev "user,id=net,hostfwd=tcp:127.0.0.1:$ssh_port-:22,hostfwd=tcp:127.0.0.1:$web_port-:8080,hostfwd=tcp:127.0.0.1:$ws_port-:8370" \
	-device virtio-net-pci,netdev=net,romfile= \
	-fw_cfg name=opt/org.tianocore/IPv4PXESupport,string=n \
	-fw_cfg name=opt/org.tianocore/IPv6PXESupport,string=n

# The VM-to-VM LAN: UDP multicast on the host, every VM in the group sees the others' frames.
# On the loopback interface (localaddr): multicast through the default interface didn't come back
# to the host's own sockets here (and would put the VMs' frames on the real LAN). No ROM: the
# firmware must not try PXE on it
if [ -n "$lan_mac" ]; then
	set -- "$@" -netdev "socket,id=lan,mcast=${NURA_QEMU_LAN:-230.0.0.1:12345},localaddr=127.0.0.1" \
		-device "virtio-net-pci,netdev=lan,mac=$lan_mac,romfile="
fi

if [ -w /dev/kvm ]; then
	set -- "$@" -enable-kvm -cpu host
else
	echo "warning: no access to /dev/kvm, QEMU emulates the CPU (slow)" >&2
fi

# The screen: the guest's preferred mode (virtio-gpu's EDID). A GTK/SDL window reports its own
# size instead (the firmware's 640x480 at first), so the size also goes to the guest as SMBIOS SKU
# "nura-screen=WxH" (/sys/class/dmi/id/product_sku): both kiosks (Nura's, and Arch's from arch-builds
# 98b7746's image on) set that mode unless ZYNTHIAN_OUTPUT_MODE is set in the guest
xres=${res%x*} yres=${res#*x}
set -- "$@" -smbios "type=1,sku=nura-screen=${xres}x${yres}"
if [ "$display" = none ]; then
	if [ "$gl" = on ]; then
		set -- "$@" -device "virtio-vga-gl,xres=$xres,yres=$yres" -display egl-headless
	else
		set -- "$@" -device "virtio-vga,xres=$xres,yres=$yres" -display none
	fi
elif [ "$gl" = on ]; then
	set -- "$@" -device "virtio-vga-gl,xres=$xres,yres=$yres" -display "$display,gl=on,show-cursor=on"
else
	set -- "$@" -device "virtio-vga,xres=$xres,yres=$yres" -display "$display,show-cursor=on"
fi

# Serial console: here, or (headless, no terminal) in a file; the PID for stopping a background VM
serial_log=
if [ "$display" = none ] || [ ! -t 0 ]; then
	serial_log=$cache/serial.log
	set -- "$@" -serial "file:$serial_log"
else
	set -- "$@" -serial mon:stdio
fi
set -- "$@" -pidfile "$cache/qemu.pid"

# Audio through the desktop's PipeWire (or PulseAudio, also PipeWire's pulse server)
if [ "$audio" = silent ]; then
	set -- "$@" -audiodev none,id=snd -device intel-hda -device hda-duplex,audiodev=snd
elif [ "$audio" != none ]; then
	# PipeWire if the desktop runs it and QEMU has the backend (QEMU 8.1+: Debian 12's 7.2 has only pa)
	if command -v pw-cli >/dev/null && echo "$audiodevs" | grep -qx pipewire; then
		set -- "$@" -audiodev pipewire,id=snd
	else
		set -- "$@" -audiodev pa,id=snd
	fi
	case $audio in
		virtio) set -- "$@" -device virtio-sound-pci,audiodev=snd ;;
		hda) set -- "$@" -device intel-hda -device hda-duplex,audiodev=snd ;;
		*) echo "unknown audio $audio" >&2; exit 1 ;;
	esac
fi

# USB passthrough (xHCI)
if [ -n "$usb" ]; then
	set -- "$@" -device qemu-xhci,id=xhci
	for dev in $usb; do
		set -- "$@" -device "usb-host,bus=xhci.0,vendorid=0x${dev%%:*},productid=0x${dev#*:}"
	done
fi

echo "disk:    $disk"
echo "screen:  ${xres}x${yres}"
if [ "$distro" = arch ]; then
	echo "ssh:     ssh -p $ssh_port user@localhost (password raspberry; sudo asks for it)"
else
	echo "ssh:     ssh -p $ssh_port user@localhost (password raspberry; images built before 2026-11-17: 147147)"
fi
echo "webconf: http://localhost:$web_port (user / raspberry)"
echo "ws:      ws://localhost:$web_port/zynws (webconf's bridge); ws://localhost:$ws_port once set up (tools/qemu_setup.sh)"
echo "opengl:  $gl"
if [ "$distro" = arch ] && [ "$display" != none ] && [ $# -eq 0 ]; then
	echo "         (an image before arch-builds 98b7746 starts at 640x480 in the window: ZYNTHIAN_OUTPUT_MODE=${xres}x${yres}"
	echo "         in the VM's /etc/default/zynthian, then sudo systemctl restart greetd; run_qemu.sh -u updates)"
fi
[ -z "$lan_mac" ] || echo "lan:     $lan_mac on ${NURA_QEMU_LAN:-230.0.0.1:12345}"
# --desktop: the trial's settings once the VM's SSH answers (qemu_setup.sh --desktop), in the
# background beside QEMU (this shell's PID is QEMU's after the exec: -P stops the step with it).
# Its lines go here (with a carriage return: the serial console puts the terminal in raw mode)
# and to desktop.log
if [ $desktop = 1 ]; then
	echo "desktop: Slate theme, touch DAW layout and the software pointer once the VM is up (log: $cache/desktop.log)"
	qemu_pid=$$
	echo "--- $(date '+%F %T') port $ssh_port" >> "$cache/desktop.log"
	"$(dirname "$0")/qemu_setup.sh" --desktop -p "$ssh_port" -P "$qemu_pid" < /dev/null 2>&1 |
		while IFS= read -r line; do
			printf '%s\n' "$line" >> "$cache/desktop.log"
			printf 'desktop: %s\r\n' "$line" >&2
		done &
fi
if [ -n "$serial_log" ]; then
	echo "serial:  $serial_log; stop: kill \$(cat $cache/qemu.pid)"
else
	echo "serial console here (Ctrl-A x quits QEMU, Ctrl-A c the monitor)"
fi
exec qemu-system-x86_64 "$@"
