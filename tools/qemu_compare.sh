#!/bin/sh
usage_text='Run upstream zynthian (Tk UI) and the Qt port side by side in two QEMU VMs, at the V5 kit'"'"'s
screen size, to compare them (docs/qemu-testing.md, "Side by side").

Default Arch (--distro arch): two overlays of arch-builds'"'"' zynthian base (tools/vm_new.sh, made and
run by arch-builds'"'"' tools/vm.sh), the Qt VM with zynthian-ui (the Qt port, ZYNTHIAN_UI=qt), the Tk
VM with arch-builds'"'"' zynthian-ui-tomita (upstream tomita with the port patches, ZYNTHIAN_UI=tk).
--distro nura: the Nura pair as before (Nura-only options marked below).

Usage: qemu_compare.sh [options] [start | stop | status | shot [DIR] | ssh qt|tk [CMD...] | rm]

  start       start both VMs (default): Arch: create the overlays on the first start (with -r: new
              ones), upgrade their packages once, install the UI package each one runs and set
              ZYNTHIAN_UI. Nura: set them up on the first start (SSH key, sudo, grim) and install
              the UI package each one runs
  stop        shut both down (sudo poweroff, then kill); Arch: the overlays stay
  status      their ports, PIDs and installed zynthian-ui packages
  shot [DIR]  a screenshot of each (DIR/qt.png, DIR/tk.png, and DIR/side-by-side.png with
              ImageMagick on this machine); DIR default: the current directory
  ssh qt|tk   a shell (or CMD) in one of them
  rm          Arch: delete both overlays (killed, no shutdown)

  -n N        Arch: pair N (default 1): directories $ZYN_VM_BASE/compareN-qt and -tk (names for
              the other tools'"'"' --vm: compareN-qt, compareN-tk), SSH ports 2242 + 10 (N - 1) and +1
  -g          GTK windows (Nura: and sound through the desktop'"'"'s PipeWire; Arch: silent, arch-builds'"'"'
              vm.sh has no host audio). Default: headless, a silent sound card; screenshots with "shot"
  -T UI       the Tk VM'"'"'s UI: tomita (default: upstream'"'"'s development branch, which the Qt port is
              based on; Arch: arch-builds'"'"' zynthian-ui-tomita), port (this repository'"'"'s own Tk UI,
              ZYNTHIAN_UI=tk with zynthian-ui), Nura only: vangelis (stable)
  -R WxH      screen size (default 800x480: the V5 kit'"'"'s display)
  -r          fresh disks (discards both VMs'"'"' changes; overlays: new ones of the current base)
  -b          Nura: disks: overlays of the base VM (tools/vm_new.sh --distro nura,
              docs/qemu-testing.md "The base VM") instead of raw copies of the image: new in seconds,
              packages current. Default -d then $ZYN_VM_BASE/compare-base (pass -p/-W when a pair
              runs on the default ports). Directories with an overlay (disk.qcow2) are used as ones
              without -b too. Arch: always overlays (accepted, nothing to do)
  -i IMAGE    Nura: the image (.img.zst) for new disks (default: the user'"'"'s downloaded one,
              ~/.cache/nura-builds/zynthian-qemu-amd64.img.zst, else run_qemu.sh downloads it)
  -d BASE     directories BASE-qt and BASE-tk (Arch default $ZYN_VM_BASE/compare1, see -n;
              Nura default $ZYN_VM_BASE/nura-builds-compare, ZYN_VM_BASE unset: ~/.cache/...;
              Arch: ZYN_VM_BASE unset: /mnt/ssd860/qemu)
  -p PORT     SSH ports PORT (Qt) and PORT+1 (Tk), webconf 8080 + the same offset
              (default 2242: 2242/2243, webconf 8100/8101; Arch: kept in each overlay'"'"'s vm.env)
  -W PORT     webconf ports PORT (Qt) and PORT+1 (Tk), when the default ones are taken (a taken
              port stops start with its holder; tools/run_qemu.sh -l lists the running VMs)
              The UI websocket (8370 in the VMs) is forwarded to 8370 + the SSH port - 2222
              (default 8390/8391; never 8370, a zynthian on this desktop uses it: 8369 then): ws://localhost:PORT, e.g. for the zynthian-operator skill
              (ZYNTHIAN_UI_WS_BIND=0.0.0.0 in the VMs: zynthian-ui listens on localhost
              only, the forward connects to the guest'"'"'s network address; upstream'"'"'s Tk UI in the
              Tk VM ignores it: ws://localhost:WEBCONF/zynws, webconf'"'"'s bridge, see qemu-testing.md)
  -m MEM      memory per VM (default Nura 3G, Arch 4G)
  -c CPUS     Arch: virtual CPUs per VM (default 4)
  -l          Nura: a LAN between the two VMs (run_qemu.sh -L: QEMU socket multicast, no root), static
              addresses 192.168.77.1 (Qt VM) and 192.168.77.2 (Tk VM) on its NIC (NetworkManager
              connection "zynlan"), for several zynthians (docs/multi-zynthian-protocol.md).
              (VMs running without it: stop them first)
  --distro D  arch (default; ZYN_VM_DISTRO) or nura. Existing directories keep their own distro
              (their vm.env; a raw disk: Nura)
  --owner WHO       new overlays (the first start, -r): who runs the pair, your session or agent
                    name (default $ZYN_VM_OWNER, else $VM_OWNER; required then; -r keeps the old
                    owner); tools/vm_new.sh list shows it
  --purpose TEXT    their purpose (default "Qt/Tk compare pair N"; Nura "Qt/Tk compare pair (Nura)")

The other tools reach an Arch pair with --vm (tools/sync_ui.sh --vm compare1-qt -R,
tools/zynctl.sh --vm compare1-qt ..., tools/screenshot.sh --vm compare1-tk ...) or, as for the
Nura pair, -V with NURA_VM_PORT=2242 / 2243 (the same fixed ports). Nura: the Qt VM runs the
image'"'"'s zynthian-ui (the Qt port), the Tk VM zynthian-ui-tomita or -vangelis from nura-builds'"'"'
x86_64 package repository; test changes of this checkout there: NURA_VM_PORT=2242 tools/sync_ui.sh -V -r.'
set -eu
here=$(cd "$(dirname "$0")" && pwd)

usage() { printf '%s\n' "$usage_text"; exit "${1:-0}"; }

cmp_owner= cmp_purpose=
gui=0 tk=tomita res=800x480 reset=0 base= port= web= mem= lan=0 use_base=0 pair= cpus= image_opt=
distro=${ZYN_VM_DISTRO:-}
image=${ZYN_VM_BASE:-${XDG_CACHE_HOME:-$HOME/.cache}}/nura-builds/zynthian-qemu-amd64.img.zst
while getopts gT:R:rbi:d:p:W:m:c:n:lh-: opt; do
	case $opt in
		g) gui=1 ;;
		T) tk=$OPTARG ;;
		R) res=$OPTARG ;;
		r) reset=1 ;;
		b) use_base=1 ;;
		i) image=$OPTARG image_opt=1 ;;
		d) base=$OPTARG ;;
		p) port=$OPTARG ;;
		W) web=$OPTARG ;;
		m) mem=$OPTARG ;;
		c) cpus=$OPTARG ;;
		n) pair=$OPTARG ;;
		l) lan=1 ;;
		h) usage ;;
		-)
			case $OPTARG in
				distro=* | distro)
					if [ "$OPTARG" = distro ]; then
						[ $OPTIND -le $# ] || usage 1
						eval "d=\${$OPTIND}"
						OPTIND=$((OPTIND + 1))
					else
						d=${OPTARG#distro=}
					fi
					distro=$d
					;;
				owner=* | purpose=*)
					eval "cmp_${OPTARG%%=*}=\${OPTARG#*=}"
					;;
				owner | purpose)
					[ $OPTIND -le $# ] || usage 1
					eval "cmp_$OPTARG=\${$OPTIND}"
					OPTIND=$((OPTIND + 1))
					;;
				help) usage ;;
				*) usage 1 ;;
			esac
			;;
		*) usage 1 ;;
	esac
done
shift $((OPTIND - 1))
case ${distro:-arch} in arch | nura) ;; *) echo "qemu_compare.sh: --distro arch or nura" >&2; exit 1 ;; esac
case $pair in '' | [1-9] | [1-9][0-9]) ;; *) usage 1 ;; esac
# The distro: --distro / ZYN_VM_DISTRO, else that of existing directories (-d BASE), else arch
if [ -z "$distro" ] && [ -n "$base" ]; then
	for d in "$base-qt" "$base-tk"; do
		if [ -f "$d/vm.env" ] && grep -qs '^VARIANT=' "$d/vm.env"; then distro=arch; break; fi
		if [ -f "$d/vm.env" ] || [ -f "$d/zynthian-qemu-amd64.img" ]; then distro=nura; break; fi
	done
fi
distro=${distro:-arch}
if [ "$distro" = arch ]; then
	. "$here/vm_common.sh"
	pair=${pair:-1}
	[ -n "$base" ] || base=$vm_root/compare$pair
	[ -n "$port" ] || port=$((2242 + 10 * (pair - 1)))
	mem=${mem:-4G} cpus=${cpus:-4}
	[ $lan = 0 ] || { echo "qemu_compare.sh: -l (a LAN between the VMs) is Nura only (--distro nura)" >&2; exit 1; }
	[ -z "$image_opt" ] || { echo "qemu_compare.sh: -i is Nura only (Arch: overlays of arch-builds' base)" >&2; exit 1; }
	case $tk in tomita | port) ;; *)
		echo "qemu_compare.sh: -T $tk: Arch has tomita (zynthian-ui-tomita) or port; vangelis: --distro nura" >&2; exit 1 ;;
	esac
else
	[ -z "$pair" ] || { echo "qemu_compare.sh: -n is Arch only (Nura: -d and -p)" >&2; exit 1; }
	[ -z "$cpus" ] || { echo "qemu_compare.sh: -c is Arch only" >&2; exit 1; }
	port=${port:-2242} mem=${mem:-3G}
fi
if [ -z "$base" ]; then
	if [ $use_base = 1 ]; then
		base=${ZYN_VM_BASE:-/mnt/ssd860/qemu}/compare-base
	else
		base=${ZYN_VM_BASE:-${XDG_CACHE_HOME:-$HOME/.cache}}/nura-builds-compare
	fi
fi
cmd=${1:-start}
[ $# -eq 0 ] || shift
case $tk in vangelis | tomita | port) ;; *) usage 1 ;; esac

# The two VMs: name, directory, SSH and webconf ports
vm_dir() { echo "$base-$1"; }
vm_port() { if [ "$1" = qt ]; then echo "$port"; else echo $((port + 1)); fi; }
vm_web() {
	if [ -n "$web" ]; then echo $((web + $(vm_port "$1") - port)); else echo $((8080 + $(vm_port "$1") - 2222)); fi
}
# (never 8370 itself, the port of a zynthian on this desktop: -p 2222's Qt VM gets 8369)
vm_ws() { p=$((8370 + $(vm_port "$1") - 2222)); [ "$p" != 8370 ] || p=8369; echo "$p"; }
# The LAN (-l): MAC and address per VM
vm_lan_n() { if [ "$1" = qt ]; then echo 1; else echo 2; fi; }
vm_lan_mac() { echo "52:54:00:77:00:0$(vm_lan_n "$1")"; }
vm_lan_ip() { echo "192.168.77.$(vm_lan_n "$1")"; }

ssh_opts="-o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=10"
# shellcheck disable=SC2086 # $ssh_opts: several options
vm_ssh() { v=$1; shift; ssh $ssh_opts -p "$(vm_port "$v")" user@127.0.0.1 "$@"; }

vm_pid() {
	f=$(vm_dir "$1")/qemu.pid
	[ -f "$f" ] && kill -0 "$(cat "$f")" 2>/dev/null && cat "$f"
}

start_vm() {
	v=$1 dir=$(vm_dir "$1")
	if [ -n "$(vm_pid "$v")" ]; then
		echo "$v: running (PID $(vm_pid "$v"))"
		return
	fi
	mkdir -p "$dir"
	set -- -d "$dir" -R "$res" -m "$mem" -p "$(vm_port "$v")" -w "$(vm_web "$v")" -S "$(vm_ws "$v")"
	if [ $use_base = 1 ] || [ -f "$dir/disk.qcow2" ]; then
		# An overlay of the base VM (vm_new.sh; -r: a new one of the current base)
		[ ! -f "$dir/zynthian-qemu-amd64.img" ] || { echo "$v: $dir has a raw disk: another -d for -b" >&2; exit 1; }
		[ $reset = 0 ] || rm -f "$dir/disk.qcow2"
		# (an owner: --owner, else vm_new.sh's ZYN_VM_OWNER / VM_OWNER)
		[ -f "$dir/disk.qcow2" ] ||
			"$here/vm_new.sh" --distro nura --no-start -p "$(vm_port "$v")" -w "$(vm_web "$v")" -S "$(vm_ws "$v")" \
				${cmp_owner:+--owner "$cmp_owner"} --purpose "${cmp_purpose:-Qt/Tk compare pair (Nura)}" "$dir"
		disk=$dir/disk.qcow2
	else
		# A new disk from the image: run_qemu.sh unpacks the .img.zst it finds in its directory (a link
		# to the user's download, so it isn't downloaded again)
		if [ ! -e "$dir/zynthian-qemu-amd64.img.zst" ] && [ -f "$image" ]; then
			ln -sf "$image" "$dir/zynthian-qemu-amd64.img.zst"
		fi
		[ $reset = 0 ] || set -- "$@" -r
		disk=$dir/zynthian-qemu-amd64.img
	fi
	[ $lan = 0 ] || set -- "$@" -L "$(vm_lan_mac "$v")"
	if [ $gui = 1 ]; then
		set -- "$@" -D gtk
	else
		set -- "$@" -D none -A silent
	fi
	[ "$disk" = "$dir/zynthian-qemu-amd64.img" ] || set -- "$@" "$disk"
	echo "$v: starting (SSH $(vm_port "$v"), webconf $(vm_web "$v"), websocket $(vm_ws "$v"), log $dir/run.log)"
	NURA_QEMU_PORT_HINT="qemu_compare.sh -p PORT (SSH PORT/PORT+1, websocket 8370 + PORT - 2222 and +1), -W PORT (webconf PORT/PORT+1)" \
		setsid "$here/run_qemu.sh" --distro nura "$@" < /dev/null > "$dir/run.log" 2>&1 &
	# the next VM uses the image this one may be downloading: wait until its disk exists
	i=0
	while [ ! -f "$disk" ] || [ -z "$(vm_pid "$v")" ]; do
		i=$((i + 1))
		if [ $i -gt 600 ] || ! kill -0 $! 2>/dev/null; then
			echo "$v: QEMU didn't start:" >&2
			tail -n 20 "$dir/run.log" >&2
			exit 1
		fi
		sleep 1
	done
	[ -e "$image" ] || image=$dir/zynthian-qemu-amd64.img.zst
}

# Wait for SSH; on a new disk install the SSH key and passwordless sudo (qemu_setup.sh) and bring
# the packages up to date (the image may be older than nura-builds' x86_64 repository). Both VMs
# show the UI at scale 1, as the V5 kit (kiosk packages before r21 use the Duet's 1.5 in a VM too).
nura_repo=https://github.com/hjanetzek/nura-builds/releases/download
nura_key=https://raw.githubusercontent.com/hjanetzek/nura-builds/main/keys/nura-builds-ci.rsa.pub
setup_vm() {
	v=$1 upgrade=0
	# (sshd first: a key login that fails while the VM boots isn't a new disk)
	i=0
	until ssh-keyscan -T 5 -p "$(vm_port "$v")" 127.0.0.1 >/dev/null 2>&1; do
		# (QEMU can still fail after writing its PID file, e.g. "eglInitialize failed")
		if [ -z "$(vm_pid "$v")" ]; then
			echo "$v: QEMU exited:" >&2
			tail -n 20 "$(vm_dir "$v")/run.log" >&2
			exit 1
		fi
		i=$((i + 1))
		[ $i -lt 60 ] || { echo "$v: no SSH on port $(vm_port "$v") after 5 minutes (see $(vm_dir "$v")/run.log)" >&2; exit 1; }
		sleep 5
	done
	if ! vm_ssh "$v" true 2>/dev/null; then
		echo "$v: setting up SSH (first boot of a new disk takes about a minute)"
		"$here/qemu_setup.sh" -p "$(vm_port "$v")" > /dev/null
		upgrade=1
	fi
	# nura-builds' package repository (release x86_64: apk appends the architecture), which the
	# image doesn't have: zynthian-ui-tomita/-vangelis and everything newer than the image
	if ! vm_ssh "$v" "grep -qxF '$nura_repo' /etc/apk/repositories"; then
		echo "$v: adding nura-builds' package repository"
		vm_ssh "$v" "set -e
			sudo wget -q -O /etc/apk/keys/nura-builds-ci.rsa.pub '$nura_key'
			echo '$nura_repo' | sudo tee -a /etc/apk/repositories >/dev/null"
		upgrade=1
	fi
	if [ $upgrade = 1 ]; then
		echo "$v: upgrading the packages"
		vm_ssh "$v" 'sudo apk update -q 2>&1 | grep -v "^WARNING: Permanently redirected"
			sudo apk upgrade -q 2>&1 | grep -v "^WARNING: Permanently redirected" || true'
	fi
	# No firewall in the VM (as qemu_setup.sh, for disks set up before it did): the image's nftables
	# drops the forwarded ports but SSH, e.g. the websocket (docs/qemu-testing.md)
	vm_ssh "$v" 'sudo systemctl disable -q --now nftables 2>/dev/null; sudo systemctl mask -q nftables && sudo nft flush ruleset'
	# The ALSA sequencer's queues on the 1 ms system timer (as qemu_setup.sh, for older disks): PipeWire's
	# MIDI bridge keeps one running on the 160 us HR timer, a host CPU at 100 % in a VM (docs/qemu-testing.md)
	vm_ssh "$v" 'f=/etc/modprobe.d/snd-seq-timer.conf; if ! grep -qs "seq_default_timer_device=0" $f; then
		printf "%s\n" "# ALSA sequencer queues on the 1 ms system timer, not the HR timer (VM exits)" "options snd-seq seq_default_timer_device=0" | sudo tee $f >/dev/null
		echo 0 | sudo tee /sys/module/snd_seq/parameters/seq_default_timer_device >/dev/null 2>&1
		if systemctl is-active -q tinydm; then systemctl --user restart pipewire 2>/dev/null; sudo systemctl restart tinydm; fi
	fi; true'
	# The UI websocket on every address of the VM (as qemu_setup.sh): zynthian-ui listens on 127.0.0.1
	# only, QEMU's forward (8390/8391 on this machine's 127.0.0.1) connects to the guest's 10.0.2.15
	vm_ssh "$v" 'f=~/.config/zynthian/zynthian_custom_config.sh; if ! grep -qsx "export ZYNTHIAN_UI_WS_BIND=0.0.0.0" $f; then
		mkdir -p ~/.config/zynthian
		printf "%s\n" "# tools/qemu_compare.sh: the UI websocket on all addresses, for the host'"'"'s port forward (VM only)" "export ZYNTHIAN_UI_WS_BIND=0.0.0.0" >> $f
		if systemctl is-active -q tinydm; then sudo systemctl restart tinydm; fi
	fi; true'
	# grim for screenshots; font-dejavu: the Tk UI's mixer loads DejaVuSans.ttf and dies without it
	# (a dependency of zynthian-ui since 2026-11-09, missing in older images and packages)
	vm_ssh "$v" 'sudo apk add -q grim font-dejavu 2>/dev/null
		if ! grep -qx "ZYNTHIAN_OUTPUT_SCALE=1" /etc/default/zynthian 2>/dev/null; then
			sudo sed -i "/^ZYNTHIAN_OUTPUT_SCALE=/d" /etc/default/zynthian 2>/dev/null || true
			echo ZYNTHIAN_OUTPUT_SCALE=1 | sudo tee -a /etc/default/zynthian >/dev/null
			sudo systemctl restart tinydm
		fi'
}

# The LAN's address (-l): a NetworkManager connection on the NIC with the VM's LAN MAC
setup_lan() {
	v=$1 mac=$(vm_lan_mac "$1") ip=$(vm_lan_ip "$1")
	vm_ssh "$v" "set -e
		# (NetworkManager clones a stable MAC: the QEMU one is the permanent address)
		dev=\$(ip -o link | sed -n 's/^[0-9]*: \\([^:@]*\\).* permaddr $mac.*/\\1/p')
		[ -n \"\$dev\" ] || { echo '$v: no NIC with $mac (VM started without -l?)' >&2; exit 1; }
		if ! nmcli -t -f NAME connection show | grep -qx zynlan; then
			sudo nmcli connection add type ethernet con-name zynlan ifname \"\$dev\" \\
				ipv4.method manual ipv4.addresses '$ip/24' ipv6.method link-local \\
				connection.autoconnect yes connection.autoconnect-priority 10 >/dev/null
		fi
		sudo nmcli connection up zynlan >/dev/null
		echo \"$v: LAN \$dev $ip\""
}

# The UI package of each VM (switch_ui.sh; a restart of the kiosk session when it changes)
setup_ui() {
	v=$1
	if [ "$v" = qt ]; then
		NURA_VM_PORT=$(vm_port qt) "$here/switch_ui.sh" -V qt
	elif [ "$tk" = port ]; then
		NURA_VM_PORT=$(vm_port tk) "$here/switch_ui.sh" -V qt
		vm_ssh tk 'grep -qx "ZYNTHIAN_UI=tk" /etc/default/zynthian 2>/dev/null || {
			sudo sed -i "/^ZYNTHIAN_UI=/d" /etc/default/zynthian 2>/dev/null || true
			echo ZYNTHIAN_UI=tk | sudo tee -a /etc/default/zynthian >/dev/null
			sudo systemctl restart tinydm; }'
	else
		vm_ssh tk 'sudo apk update -q >/dev/null 2>&1 || true'
		NURA_VM_PORT=$(vm_port tk) "$here/switch_ui.sh" -V "$tk" || {
			echo "tk: zynthian-ui-$tk isn't available (published in nura-builds' x86_64 release?)" >&2
			echo "    -T port runs this repository's Tk UI instead" >&2
			exit 1
		}
	fi
}

# Arch (the default): two overlays of arch-builds' zynthian base, made and run by its tools/vm.sh
# (vm_common.sh's arch_vm). The fixed ports go into each overlay's vm.env (vm.sh keeps them while
# they are free; the other allocators skip every port of a vm.env). vm_common.sh's helpers of the
# same names (vm_pid, vm_ssh, start_vm, ...) are replaced by this script's ones above: these take
# qt|tk, the directory's qemu.pid and the fixed SSH port work for both distros.

# arch_ports_free V: the VM's three fixed ports are free (else: who holds them, and stop)
arch_ports_free() {
	for p in "$(vm_port "$1")" "$(vm_web "$1")" "$(vm_ws "$1")"; do
		port_free "$p" && continue
		echo "$1: port $p is taken:" >&2
		ss -Hltnp "sport = :$p" >&2 2>/dev/null || true
		echo "    (tools/vm_new.sh list; another pair: -n N, or -p PORT / -W PORT)" >&2
		exit 1
	done
}

# arch_set_ports V: the fixed ports into the overlay's vm.env (start keeps them)
arch_set_ports() {
	f=$(vm_dir "$1")/vm.env
	sed -i -e "s/^SSH_PORT=.*/SSH_PORT=$(vm_port "$1")/" -e "s/^WEB_PORT=.*/WEB_PORT=$(vm_web "$1")/" \
		-e "s/^WS_PORT=.*/WS_PORT=$(vm_ws "$1")/" "$f"
}

arch_start_vm() {
	v=$1 dir=$(vm_dir "$1")
	if [ -n "$(vm_pid "$v")" ]; then
		echo "$v: running (PID $(vm_pid "$v"), SSH $(vm_port "$v"))"
		return
	fi
	if [ -f "$dir/zynthian-qemu-amd64.img" ] || { [ -f "$dir/vm.env" ] && [ "$(vm_distro_of "$dir")" != arch ]; }; then
		echo "$v: $dir is a Nura VM (--distro nura, or another -d / -n for Arch)" >&2
		exit 1
	fi
	# (owner and purpose of new overlays: --owner / --purpose, the environment, -r: the old ones)
	vm_owner=${cmp_owner:-$vm_owner} vm_purpose=$cmp_purpose
	if [ $reset = 1 ] && [ -f "$dir/disk.qcow2" ]; then
		vm_meta_reuse "$dir"
		arch_vm rm "$dir"
	fi
	if [ ! -f "$dir/disk.qcow2" ]; then
		mkdir -p "$(dirname "$dir")"
		arch_vm_new "$dir" "$vm_owner" "${vm_purpose:-Qt/Tk compare pair $pair}" >/dev/null
	fi
	arch_ports_free "$v"
	arch_set_ports "$v"
	set -- -m "$mem" -c "$cpus" -R "$res"
	[ $gui = 0 ] || set -- "$@" --gtk
	echo "$v: starting $(basename "$dir") (SSH $(vm_port "$v"), webconf $(vm_web "$v"), websocket $(vm_ws "$v"), log $dir/run.log)"
	arch_vm start "$dir" "$@" >/dev/null
	[ "$(sed -n 's/^SSH_PORT=//p' "$dir/vm.env")" = "$(vm_port "$v")" ] ||
		die "$v: vm.sh moved it to other ports (taken meanwhile?): $dir/vm.env"
}

# /etc/default/zynthian: KEY=VALUE, the session restarted later when it changed ($changed)
arch_default() {
	if ! vm_ssh "$1" "grep -qx '$2=$3' /etc/default/zynthian"; then
		vm_ssh "$1" "sudo sed -i '/^#\\?$2=/d' /etc/default/zynthian; echo '$2=$3' | sudo tee -a /etc/default/zynthian >/dev/null"
		changed=1
	fi
}

# arch_ui_package V PKG: PKG installed in V, replacing the other zynthian-ui package (they
# conflict; zynthian-ui-tomita provides zynthian-ui for zynthian-desktop and the rest)
arch_ui_package() {
	# (pacman -Q NAME also finds a package that provides NAME: the installed names)
	vm_ssh "$1" "pacman -Qq | grep -qx '$2'" && return 0
	if [ "$2" != zynthian-ui ] && ! vm_ssh "$1" "pacman -Si $2 >/dev/null 2>&1"; then
		echo "$1: $2 isn't in arch-builds' package repository (pacman -Si $2)" >&2
		echo "    -T port runs this repository's Tk UI instead (ZYNTHIAN_UI=tk with zynthian-ui)" >&2
		exit 1
	fi
	echo "$1: installing $2"
	# (--ask 4: yes to removing the conflicting zynthian-ui package, which --noconfirm declines)
	vm_ssh "$1" "sudo pacman -S --noconfirm --ask 4 $2" >"$(vm_dir "$1")/pacman.log" 2>&1 || {
		tail -n 20 "$(vm_dir "$1")/pacman.log" >&2
		die "$1: pacman -S $2 failed (log: $(vm_dir "$1")/pacman.log)"
	}
	changed=1
}

# Once per overlay (marker: its compare.setup): all packages up to date (both VMs at the same state of
# arch-builds' repository: same zynthian-data, snapshots, plugins), grim for screenshots. Then each
# start: the UI package and ZYNTHIAN_UI, the websocket on all addresses (the base has it), scale 1.
arch_setup_vm() {
	v=$1 dir=$(vm_dir "$1") changed=0
	if [ ! -f "$dir/compare.setup" ]; then
		echo "$v: upgrading the packages (once per overlay)"
		vm_ssh "$v" "sudo pacman -Syu --noconfirm --needed grim" >"$dir/pacman.log" 2>&1 || {
			tail -n 20 "$dir/pacman.log" >&2
			die "$v: pacman -Syu failed (log: $dir/pacman.log)"
		}
		date -Iseconds > "$dir/compare.setup"
		changed=1
	else
		vm_ssh "$v" "sudo pacman -Sy >/dev/null 2>&1" || true
	fi
	if [ "$v" = qt ] || [ "$tk" = port ]; then
		arch_ui_package "$v" zynthian-ui
	else
		arch_ui_package "$v" "zynthian-ui-$tk"
	fi
	if [ "$v" = qt ]; then arch_default "$v" ZYNTHIAN_UI qt; else arch_default "$v" ZYNTHIAN_UI tk; fi
	[ "$v" = qt ] || arch_ws_proxy "$v"
	arch_default "$v" ZYNTHIAN_UI_WS_BIND 0.0.0.0
	arch_default "$v" ZYNTHIAN_OUTPUT_SCALE 1
	if [ $changed = 1 ]; then
		echo "$v: restarting the session"
		vm_ssh "$v" "sudo systemctl restart greetd"
	fi
	# (after the session: a UI of -T port before held 0.0.0.0:8370 until then; still one (a
	# session left over from an interrupted switch): its session restarted)
	if [ "$v" = tk ] && [ "$tk" = tomita ]; then
		vm_ssh "$v" 'systemctl is-active -q zynthian-ws-proxy.socket && exit 0
			if ss -Hltn "sport = :8370" | grep -q "0[.]0[.]0[.]0:8370"; then
				echo "tk: restarting the session (a UI on 0.0.0.0:8370: not upstream'"'"'s)"
				sudo systemctl restart greetd
			fi
			for i in $(seq 20); do
				sudo systemctl restart zynthian-ws-proxy.socket 2>/dev/null && exit 0
				sleep 1
			done
			echo "tk: the websocket proxy (zynthian-ws-proxy.socket) does not start: zynctl.sh --vm reaches only webconf'"'"'s bridge" >&2' || true
	fi
}

# The Tk VM's websocket: upstream's UI ignores ZYNTHIAN_UI_WS_BIND and listens on 127.0.0.1:8370
# only, which QEMU's forward (to the guest's 10.0.2.15) doesn't reach. tomita: a systemd socket
# proxy on 10.0.2.15:8370 (beside the UI's 127.0.0.1:8370), so that zynctl.sh --vm works as in the
# Qt VM; port (our UI binds 0.0.0.0:8370 itself): none
arch_ws_proxy() {
	if [ "$tk" = tomita ]; then
		vm_ssh "$1" 'systemctl is-enabled -q zynthian-ws-proxy.socket 2>/dev/null && exit 0
			printf "%s\n" "# tools/qemu_compare.sh: the Tk UI'"'"'s websocket (127.0.0.1:8370) for the host'"'"'s port forward (VM only)" \
				"[Socket]" "ListenStream=10.0.2.15:8370" "FreeBind=yes" "[Install]" "WantedBy=sockets.target" |
				sudo tee /etc/systemd/system/zynthian-ws-proxy.socket >/dev/null
			printf "%s\n" "[Service]" "ExecStart=/usr/lib/systemd/systemd-socket-proxyd 127.0.0.1:8370" |
				sudo tee /etc/systemd/system/zynthian-ws-proxy.service >/dev/null
			sudo systemctl daemon-reload && sudo systemctl enable -q zynthian-ws-proxy.socket'
	else
		if vm_ssh "$1" 'systemctl is-enabled -q zynthian-ws-proxy.socket 2>/dev/null'; then
			vm_ssh "$1" 'sudo systemctl disable -q --now zynthian-ws-proxy.socket zynthian-ws-proxy.service' || true
			changed=1
		fi
	fi
}

arch_main() {
	case $cmd in
		start)
			arch_start_vm qt
			arch_start_vm tk
			arch_setup_vm qt
			arch_setup_vm tk
			echo "ready: Qt port $(basename "$(vm_dir qt)") on SSH $(vm_port qt) (webconf http://localhost:$(vm_web qt), ws://localhost:$(vm_ws qt)),"
			echo "       Tk ($tk) $(basename "$(vm_dir tk)") on SSH $(vm_port tk) (webconf http://localhost:$(vm_web tk), ws://localhost:$(vm_ws tk))"
			echo "tools: --vm $(vm_dir qt | sed "s|^$vm_root/||") / --vm $(vm_dir tk | sed "s|^$vm_root/||"); screenshots: $0 shot DIR"
			;;
		stop)
			for v in qt tk; do
				[ -f "$(vm_dir "$v")/vm.env" ] || { echo "$v: no VM ($(vm_dir "$v"))"; continue; }
				[ -n "$(vm_pid "$v")" ] || { echo "$v: not running"; continue; }
				arch_vm stop "$(vm_dir "$v")" 2>/dev/null
				echo "$v: stopped"
			done
			;;
		rm)
			for v in qt tk; do
				[ -f "$(vm_dir "$v")/vm.env" ] || { echo "$v: no VM ($(vm_dir "$v"))"; continue; }
				arch_vm rm "$(vm_dir "$v")" 2>/dev/null
				echo "$v: removed"
			done
			;;
		status)
			for v in qt tk; do
				if [ -z "$(vm_pid "$v")" ]; then
					echo "$v: not running ($(vm_dir "$v"))"
					continue
				fi
				ui=$(vm_ssh "$v" "pacman -Q | grep -E '^zynthian-ui(-tomita)? '; grep -h '^ZYNTHIAN_UI=' /etc/default/zynthian 2>/dev/null" 2>/dev/null | tr '\n' ' ') || true
				echo "$v: $(basename "$(vm_dir "$v")"), PID $(vm_pid "$v"), SSH $(vm_port "$v"), webconf $(vm_web "$v"), websocket $(vm_ws "$v"), ${ui:-no SSH yet}"
			done
			;;
		shot)
			dir=${1:-.}
			mkdir -p "$dir"
			for v in qt tk; do
				"$here/screenshot.sh" --vm "$(vm_dir "$v")" -s 1 "$dir/$v.png" > /dev/null
			done
			if command -v magick >/dev/null; then
				magick "$dir/tk.png" "$dir/qt.png" +append "$dir/side-by-side.png"
			elif command -v convert >/dev/null; then
				convert "$dir/tk.png" "$dir/qt.png" +append "$dir/side-by-side.png"
			fi
			ls "$dir"/qt.png "$dir"/tk.png "$dir"/side-by-side.png 2>/dev/null
			;;
		ssh)
			[ $# -ge 1 ] || usage 1
			v=$1; shift
			case $v in qt | tk) ;; *) usage 1 ;; esac
			# shellcheck disable=SC2086
			exec ssh $ssh_opts -t -p "$(vm_port "$v")" user@127.0.0.1 "$@"
			;;
		*) usage 1 ;;
	esac
}
if [ "$distro" = arch ]; then
	arch_main "$@"
	exit 0
fi

case $cmd in
	start)
		start_vm qt
		start_vm tk
		setup_vm qt
		setup_vm tk
		if [ $lan = 1 ]; then
			setup_lan qt
			setup_lan tk
		fi
		setup_ui qt
		setup_ui tk
		echo "ready: Qt port on SSH $(vm_port qt) (webconf http://localhost:$(vm_web qt)), upstream on SSH $(vm_port tk) (webconf http://localhost:$(vm_web tk))"
		echo "screenshots: $0 shot DIR"
		;;
	stop)
		for v in qt tk; do
			pid=$(vm_pid "$v") || true
			[ -n "$pid" ] || { echo "$v: not running"; continue; }
			vm_ssh "$v" 'sudo poweroff' 2>/dev/null || true
			i=0
			while kill -0 "$pid" 2>/dev/null && [ $i -lt 30 ]; do sleep 1; i=$((i + 1)); done
			kill "$pid" 2>/dev/null || true
			echo "$v: stopped"
		done
		;;
	status)
		for v in qt tk; do
			pid=$(vm_pid "$v") || true
			if [ -z "$pid" ]; then
				echo "$v: not running ($(vm_dir "$v"))"
				continue
			fi
			ui=$(vm_ssh "$v" "apk info -v 2>/dev/null | grep -E '^zynthian-ui(-vangelis|-tomita)?-[0-9]'; grep -h '^ZYNTHIAN_UI=' /etc/default/zynthian 2>/dev/null" 2>/dev/null | tr '\n' ' ') || true
			echo "$v: PID $pid, SSH $(vm_port "$v"), webconf $(vm_web "$v"), websocket $(vm_ws "$v"), ${ui:-no SSH yet}"
		done
		;;
	shot)
		dir=${1:-.}
		mkdir -p "$dir"
		for v in qt tk; do
			NURA_VM_PORT=$(vm_port "$v") "$here/screenshot.sh" -V -s 1 "$dir/$v.png" > /dev/null
		done
		if command -v magick >/dev/null; then
			magick "$dir/tk.png" "$dir/qt.png" +append "$dir/side-by-side.png"
		elif command -v convert >/dev/null; then
			convert "$dir/tk.png" "$dir/qt.png" +append "$dir/side-by-side.png"
		fi
		ls "$dir"/qt.png "$dir"/tk.png "$dir"/side-by-side.png 2>/dev/null
		;;
	ssh)
		[ $# -ge 1 ] || usage 1
		v=$1; shift
		case $v in qt | tk) ;; *) usage 1 ;; esac
		# shellcheck disable=SC2086
		exec ssh $ssh_opts -t -p "$(vm_port "$v")" user@127.0.0.1 "$@"
		;;
	*) usage 1 ;;
esac
