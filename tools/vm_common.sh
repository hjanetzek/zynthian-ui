# Shared by tools/vm_new.sh and tools/vm_base.sh (sourced): the base VM's directory, overlay
# directories, ports, starting and stopping a VM (docs/qemu-testing.md, "The base VM").
#
# Layout under $ZYN_VM_BASE (default /mnt/ssd860/qemu):
#   base/zynthian-base-YYYYMMDD[-N].qcow2   a base version (read-only), with .info (metadata)
#   base/base-current                       symlink to the newest version
#   NAME/disk.qcow2                         an overlay (vm_new.sh), its backing file a base version
#   NAME/vm.env                             the overlay's base version, host ports, OWNER= (who runs it)
#   NAME/purpose                            one line: why it exists (read, never sourced; all distros)

vm_root=${ZYN_VM_BASE:-${NURA_QEMU_DRIVE:-/mnt/ssd860/qemu}}
base_dir=$vm_root/base
current=$base_dir/base-current

vm_ssh_opts="-o BatchMode=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o ConnectTimeout=10 -o ServerAliveInterval=30"

die() { echo "$*" >&2; exit 1; }

need_qemu_img() {
	command -v qemu-img >/dev/null || die "qemu-img not found (Arch: sudo pacman -S qemu-img; Debian: qemu-utils)"
}

check_root() {
	[ -d "$vm_root" ] || die "$vm_root doesn't exist (the VM drive not mounted? ZYN_VM_BASE)"
}

# NAME (a directory under $vm_root) or a path (with a /)
vm_dir_of() {
	case $1 in
		*/*) echo "$1" ;;
		*) echo "$vm_root/$1" ;;
	esac
}

# The PID of the VM in DIR (run_qemu.sh's qemu.pid), if it runs
vm_pid() { [ -f "$1/qemu.pid" ] && kill -0 "$(cat "$1/qemu.pid")" 2>/dev/null && cat "$1/qemu.pid"; }

# vm_ssh PORT [CMD...]
vm_ssh() {
	p=$1
	shift
	# shellcheck disable=SC2086 # several options
	ssh $vm_ssh_opts -p "$p" user@127.0.0.1 "$@"
}

# The file a qcow2's backing file resolves to (empty: none)
backing_of() {
	qemu-img info -U --output=json "$1" 2>/dev/null |
		sed -n 's/^ *"full-backing-filename": *"\(.*\)",*$/\1/p' | head -n 1
}

# Allocated size of a file, human readable
alloc_of() { du -h "$1" 2>/dev/null | cut -f 1; }

port_free() { ! ss -Hltn "sport = :$1" 2>/dev/null | grep -q .; }

# Free host ports for a VM in DIR: SSH 2400+N, webconf 8200+N, websocket 8600+N with the first N
# where all three are free and no other overlay's vm.env has them (stopped overlays keep theirs).
# (Below 2400 and the websocket ports 8370-8499 are the fixed VMs': the user's 2222/8080, the
# builder 2240, the compare pairs 2242/2243, 2252/2253, the test VM 2262, ZynthianOS 2272, ...)
# Sets SSH_PORT WEB_PORT WS_PORT
pick_ports() {
	own=$1
	reserved=$(for f in "$vm_root"/*/vm.env; do
		[ -f "$f" ] && [ "$(dirname "$f")" != "$own" ] || continue
		sed -n 's/^\(SSH\|WEB\|WS\)_PORT=//p' "$f"
	done)
	n=0
	while :; do
		ok=1
		for p in $((2400 + n)) $((8200 + n)) $((8600 + n)); do
			if ! port_free "$p" || echo "$reserved" | grep -qx "$p"; then
				ok=0
				break
			fi
		done
		[ $ok = 0 ] || break
		n=$((n + 1))
		[ $n -lt 200 ] || die "no free ports in 2400-2599 / 8200-8399 / 8600-8799"
	done
	SSH_PORT=$((2400 + n)) WEB_PORT=$((8200 + n)) WS_PORT=$((8600 + n))
}

# Who runs a VM and why (docs/qemu-testing.md "Names, owners, purposes"; the user, 2026-12-19): the
# same rule, flags and storage as arch-builds' tools/vm.sh (its vm-common.sh check_new_name,
# check_owner, check_purpose): a new VM needs a descriptive name, an owner (--owner WHO, default
# $ZYN_VM_OWNER, else $VM_OWNER; OWNER= in vm.env) and a purpose (--purpose TEXT, default
# $ZYN_VM_PURPOSE, else $VM_PURPOSE; one line in NAME/purpose, read with head, never sourced). Existing VMs keep
# working: only new checks the name; VMs without an owner show "?" in list.
vm_owner=${ZYN_VM_OWNER:-${VM_OWNER:-}} vm_purpose=${ZYN_VM_PURPOSE:-${VM_PURPOSE:-}}
vm_new_example='e.g. tools/vm_new.sh --owner qt6-port --purpose "Qt vs Tk UI comparison" qt6-compare-tk'

# vm_name_check NAME: dies unless NAME (a path: its last part) is a name for a new VM: 6-40
# characters of a-z 0-9 -, at least one hyphen, not first or last
vm_name_check() {
	n=${1%/}
	n=${n##*/}
	case $n in
		*[!a-z0-9-]* | -* | *-) ok=0 ;;
		*-*) ok=1 ;;
		*) ok=0 ;;
	esac
	[ "${#n}" -ge 6 ] && [ "${#n}" -le 40 ] || ok=0
	[ "$ok" = 1 ] || die "'$n': not a name for a new VM. Names are 6-40 characters of a-z, 0-9 and '-',
with at least one '-' (not first or last), and say what the VM is for: e.g. qt6-compare-tk or
mixer-fix-test, not ls, pc2 or test. (Listing the VMs: tools/vm_new.sh list)"
}

# vm_meta_check OWNER PURPOSE: OWNER A-Z a-z 0-9 . _ - (at most 40), PURPOSE one line (at most 200)
vm_meta_check() {
	[ -n "$1" ] || die "--owner WHO is required (who runs this VM: your session or agent name; or
set ZYN_VM_OWNER / VM_OWNER), $vm_new_example"
	case $1 in *[!A-Za-z0-9._-]*) die "--owner '$1': only A-Z a-z 0-9 . _ - (a session or agent name)" ;; esac
	[ "${#1}" -le 40 ] || die "--owner '$1': at most 40 characters"
	[ -n "$(printf '%s' "$2" | tr -d '[:space:]')" ] ||
		die "--purpose TEXT is required (one line: why this VM exists; or ZYN_VM_PURPOSE / VM_PURPOSE), $vm_new_example"
	[ "$(printf '%s' "$2" | wc -l)" -eq 0 ] || die "--purpose: one line only"
	[ "${#2}" -le 200 ] || die "--purpose: at most 200 characters"
}

# vm_owner_of DIR / vm_purpose_of DIR: OWNER= of vm.env, the first line of DIR/purpose (empty: none)
vm_owner_of() { sed -n 's/^OWNER=//p' "$1/vm.env" 2>/dev/null | head -n 1; }
vm_purpose_of() { [ -f "$1/purpose" ] && head -n 1 "$1/purpose" | tr -d '[:cntrl:]'; }

# vm_meta_write DIR OWNER PURPOSE: OWNER= into vm.env (replaced), the purpose file
vm_meta_write() {
	{ grep -v '^OWNER=' "$1/vm.env"; echo "OWNER=$2"; } > "$1/vm.env.tmp"
	mv "$1/vm.env.tmp" "$1/vm.env"
	printf '%s\n' "$3" > "$1/purpose"
}

# vm_meta_reuse DIR: the old VM's owner and purpose unless given (a -r reset makes it again)
vm_meta_reuse() {
	[ -n "$vm_owner" ] || vm_owner=$(vm_owner_of "$1")
	[ -n "$vm_purpose" ] || vm_purpose=$(vm_purpose_of "$1") || vm_purpose=
}

# vm_activity DIR: when the VM last did something: the newer mtime of serial.log and disk.qcow2
# (epoch seconds; arch-builds' activity_of)
vm_activity() { stat -c %Y "$1/serial.log" "$1/disk.qcow2" 2>/dev/null | sort -n | tail -n 1; }

# vm_created DIR: CREATED= of vm.env (epoch seconds), else the directory's mtime
vm_created() {
	c=$(sed -n 's/^CREATED=//p' "$1/vm.env" 2>/dev/null | head -n 1)
	{ [ -n "$c" ] && date -d "$c" +%s 2>/dev/null; } || stat -c %Y "$1"
}

# vm_ago EPOCH: "35s ago", "12m ago", "3h ago", "4d ago" (arch-builds' ago)
vm_ago() {
	[ -n "$1" ] || { echo '?'; return 0; }
	d=$(($(date +%s) - $1))
	[ "$d" -ge 0 ] || d=0
	if [ "$d" -lt 60 ]; then echo "${d}s ago"
	elif [ "$d" -lt 3600 ]; then echo "$((d / 60))m ago"
	elif [ "$d" -lt 172800 ]; then echo "$((d / 3600))h ago"
	else echo "$((d / 86400))d ago"; fi
}

# vm_env_write DIR: vm.env from BASE, SSH_PORT, WEB_PORT, WS_PORT, OWNER
vm_env_write() {
	cat > "$1/vm.env.tmp" <<EOF
# tools/vm_new.sh: an overlay of the base VM (docs/qemu-testing.md, "The base VM")
BASE=$BASE
SSH_PORT=$SSH_PORT
WEB_PORT=$WEB_PORT
WS_PORT=$WS_PORT
CREATED=${CREATED:-$(date -Iseconds)}
OWNER=${OWNER:-}
EOF
	mv "$1/vm.env.tmp" "$1/vm.env"
}

# start_vm DIR DISK [run_qemu.sh options...]: start it in the background (run.log in DIR) with
# SSH_PORT/WEB_PORT/WS_PORT and wait until its sshd answers. Default headless, a silent sound card
# (the guest's audio clock runs), 4G, 4 CPUs; later options win
start_vm() {
	dir=$1 disk=$2
	shift 2
	[ -z "$(vm_pid "$dir")" ] || die "$dir: already running (PID $(vm_pid "$dir"))"
	rm -f "$dir/qemu.pid"
	NURA_QEMU_PORT_HINT="vm_new.sh -p (SSH), -w (webconf), -S (websocket)" \
		setsid "$tools_dir/run_qemu.sh" --distro nura -d "$dir" -D none -A silent -m 4G -c 4 \
		-p "$SSH_PORT" -w "$WEB_PORT" -S "$WS_PORT" "$@" "$disk" < /dev/null > "$dir/run.log" 2>&1 &
	runner=$!
	i=0
	while [ -z "$(vm_pid "$dir")" ]; do
		i=$((i + 1))
		if [ $i -gt 600 ] || ! kill -0 $runner 2>/dev/null; then
			echo "QEMU didn't start:" >&2
			tail -n 20 "$dir/run.log" >&2
			exit 1
		fi
		sleep 0.2
	done
	wait_ssh "$dir" "$SSH_PORT"
}

# wait_ssh DIR PORT: until the VM's sshd answers (QEMU can still fail after writing its PID file,
# e.g. "eglInitialize failed": then its error from run.log)
wait_ssh() {
	i=0
	until ssh-keyscan -T 2 -p "$2" 127.0.0.1 >/dev/null 2>&1; do
		if [ -z "$(vm_pid "$1")" ]; then
			echo "QEMU exited:" >&2
			tail -n 20 "$1/run.log" >&2
			exit 1
		fi
		i=$((i + 1))
		[ $i -lt 300 ] || die "no SSH on port $2 after 5 minutes (see $1/serial.log)"
		sleep 1
	done
}

# kill_pid PID: SIGTERM, SIGKILL after 10 s; returns when it is gone
kill_pid() {
	kill "$1" 2>/dev/null || return 0
	i=0
	while kill -0 "$1" 2>/dev/null; do
		i=$((i + 1))
		[ $i -ne 50 ] || kill -9 "$1" 2>/dev/null || true
		sleep 0.2
	done
}

# stop_vm DIR PORT: sudo poweroff, then kill after 90 s (systemd's default stop timeout)
stop_vm() {
	pid=$(vm_pid "$1") || { echo "$1: not running"; return 0; }
	vm_ssh "$2" 'sudo poweroff' 2>/dev/null || true
	i=0
	while kill -0 "$pid" 2>/dev/null; do
		i=$((i + 1))
		if [ $i -ge 180 ]; then
			echo "no clean shutdown in 90 s: killing QEMU" >&2
			kill_pid "$pid"
			break
		fi
		sleep 0.5
	done
	rm -f "$1/qemu.pid"
}

# Arch VMs (docs/qemu-testing.md, "Arch VMs"): overlays of arch-builds' zynthian base, made and run
# by arch-builds' tools/vm.sh (ARCH_BUILDS_DIR, default ~/bastel/github/arch-builds) in the same VM
# root. Their vm.env has the same ports (SSH_PORT, WEB_PORT, WS_PORT) plus VARIANT=.
arch_builds_dir=${ARCH_BUILDS_DIR:-$HOME/bastel/github/arch-builds}

# The default distro of vm_new.sh, vm_base.sh and test_vm.sh (--distro, ZYN_VM_DISTRO override):
# arch since 2026-12-15 (Alpine edge's libxml2 soname transition breaks Nura's package builds).
# Existing overlays keep their own distro (vm_distro_of): Nura ones have no VARIANT= in vm.env
vm_default_distro=arch

# check_distro VALUE: nura, arch or zynthianos (--distro, ZYN_VM_DISTRO)
check_distro() {
	case $1 in
		nura | arch | zynthianos) ;;
		*) die "unknown distro '$1' (nura, arch or zynthianos)" ;;
	esac
}

# vm_distro_of DIR: zynthianos for an overlay of the ZynthianOS base (vm.env with
# DISTRO=zynthianos), arch for an overlay of arch-builds' bases (vm.env with VARIANT=, or older ones
# without it: BASE= one of its arch-base/arch-zynthian versions), else nura (Nura overlays, raw Nura
# disks; ask only for a directory that has a VM)
vm_distro_of() {
	if grep -qsx 'DISTRO=zynthianos' "$1/vm.env"; then
		echo zynthianos
	elif grep -qs -e '^VARIANT=' -e '^BASE=.*/arch-\(base\|zynthian\)/arch-[^/]*$' "$1/vm.env"; then
		echo arch
	else
		echo nura
	fi
}

# arch_vm ARGS...: arch-builds' tools/vm.sh in our VM root
arch_vm() {
	[ -x "$arch_builds_dir/tools/vm.sh" ] ||
		die "no arch-builds checkout with tools/vm.sh at $arch_builds_dir (ARCH_BUILDS_DIR)"
	ARCH_BUILDS_VM_ROOT=${ARCH_BUILDS_VM_ROOT:-$vm_root} "$arch_builds_dir/tools/vm.sh" "$@"
}

# arch_vm_new DIR|NAME OWNER PURPOSE: a new Arch overlay, vm.sh new --owner --purpose (prints its
# ports; vm.sh checks the name, stores OWNER= and NAME/purpose). A directory in our VM root goes
# by its name (vm.sh's name rule takes no paths); arch-builds before 93a3f03 has no --owner: stop
arch_vm_new() {
	an=${1%/}
	[ "${an%/*}" != "$vm_root" ] || an=${an##*/}
	vm_name_check "$an"
	vm_meta_check "$2" "$3"
	arch_vm --help 2>/dev/null | grep -q -e '--owner' ||
		die "arch-builds' tools/vm.sh at $arch_builds_dir has no new --owner/--purpose: update it (git pull, 93a3f03 or later)"
	arch_vm new --owner "$2" --purpose "$3" "$an"
}

# vm_port_of NAME [ssh|web|ws|kasm|osc]: a port from an overlay's vm.env (any distro; kasm and
# osc: ZynthianOS), default SSH
vm_port_of() {
	f=$(vm_dir_of "$1")/vm.env
	[ -f "$f" ] || die "$1: no VM ($f missing; tools/vm_new.sh list)"
	case ${2:-ssh} in
		ssh) k=SSH_PORT ;;
		web) k=WEB_PORT ;;
		ws) k=WS_PORT ;;
		kasm) k=KASM_PORT ;;
		osc) k=OSC_PORT ;;
		*) die "vm_port_of: ssh, web, ws, kasm or osc" ;;
	esac
	sed -n "s/^$k=//p" "$f" | head -n 1
}

# ZynthianOS VMs (docs/zynthianos-vm.md, "Base and overlays"): overlays of a base made from
# upstream's virtual zynthian (zynthianos_vm.sh setup's disk, then vm_base.sh --distro zynthianos),
# run by tools/zynthianos_vm.sh --vm NAME. Root login, the Tk UI on KasmVNC, OSC for CUIAs.
#   zynthianos-base/zynthianos-base-YYYYMMDD[-N].qcow2   a version (read-only), .info, .packages
#   zynthianos-base/base-current                         symlink to the newest version
#   NAME/disk.qcow2, NAME/vm.env (DISTRO=zynthianos, BASE, SSH/WEB/KASM/OSC_PORT), NAME/OVMF_VARS.fd
zos_base_dir=$vm_root/zynthianos-base
zos_current=$zos_base_dir/base-current

udp_port_free() { ! ss -Hlun "sport = :$1" 2>/dev/null | grep -q .; }

# pick_zos_ports DIR: the first N where SSH 2800+N, webconf 9200+N, KasmVNC 9400+N (tcp) and OSC
# 1800+N (udp) are free and in no other vm.env (Nura has 2400-2599/8200-8399/8600-8799, Arch
# 2600-2799/8800-8999/9000-9199, the fixed ZynthianOS VM 2272/8172/8472/1372).
# Sets SSH_PORT WEB_PORT KASM_PORT OSC_PORT
pick_zos_ports() {
	own=$1
	reserved=$(for f in "$vm_root"/*/vm.env; do
		[ -f "$f" ] && [ "$(dirname "$f")" != "$own" ] || continue
		sed -n 's/^\(SSH\|WEB\|WS\|KASM\|OSC\)_PORT=//p' "$f"
	done)
	n=0
	while :; do
		ok=1
		for p in $((2800 + n)) $((9200 + n)) $((9400 + n)); do
			if ! port_free "$p" || echo "$reserved" | grep -qx "$p"; then
				ok=0
				break
			fi
		done
		if [ $ok = 1 ] && { ! udp_port_free $((1800 + n)) || echo "$reserved" | grep -qx $((1800 + n)); }; then
			ok=0
		fi
		[ $ok = 0 ] || break
		n=$((n + 1))
		[ $n -lt 100 ] || die "no free ports in 2800-2899 / 9200-9299 / 9400-9499 / udp 1800-1899"
	done
	SSH_PORT=$((2800 + n)) WEB_PORT=$((9200 + n)) KASM_PORT=$((9400 + n)) OSC_PORT=$((1800 + n))
}

# zos_env_write DIR: vm.env from BASE, SSH_PORT, WEB_PORT, KASM_PORT, OSC_PORT (DISTRO=zynthianos
# marks it for vm_distro_of and zynthianos_vm.sh --vm)
zos_env_write() {
	cat > "$1/vm.env.tmp" <<EOF
# a ZynthianOS overlay (tools/vm_new.sh --distro zynthianos; docs/zynthianos-vm.md)
DISTRO=zynthianos
BASE=$BASE
SSH_PORT=$SSH_PORT
WEB_PORT=$WEB_PORT
KASM_PORT=$KASM_PORT
OSC_PORT=$OSC_PORT
CREATED=${CREATED:-$(date -Iseconds)}
OWNER=${OWNER:-}
EOF
	mv "$1/vm.env.tmp" "$1/vm.env"
}

# Password logins to the public images (tools/qemu_setup.sh, run_qemu.sh --desktop: no key in the
# VM yet) through SSH_ASKPASS (OpenSSH 8.4+), no terminal needed. The VM's host key changes with
# every fresh disk: not recorded. vm_askpass_init makes the askpass script (the caller removes
# $vm_askpass: trap 'rm -f "$vm_askpass"' EXIT)
vm_pw_opts="-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
vm_askpass_init() {
	vm_askpass=$(mktemp)
	chmod 700 "$vm_askpass"
}
vm_askpass_set() { printf '#!/bin/sh\necho %s\n' "'$1'" > "$vm_askpass"; }

# vm_pw_ssh PORT USER [SSH ARGS...]: ssh with the password of the last vm_askpass_set
vm_pw_ssh() {
	p=$1 u=$2
	shift 2
	# shellcheck disable=SC2086 # several options
	SSH_ASKPASS=$vm_askpass SSH_ASKPASS_REQUIRE=force DISPLAY=${DISPLAY:-:0} \
		ssh $vm_pw_opts -p "$p" "$u@127.0.0.1" "$@"
}

# vm_pw_login PORT USER TRIES PASSWORD...: wait for the VM's SSH (TRIES rounds, 5 s apart) and
# find the password that logs in: vm_password, the askpass set to it. Fails after TRIES rounds, or
# at once when $vm_pw_watch (a PID, e.g. the VM's QEMU) is set and gone
vm_pw_login() {
	lp=$1 lu=$2 tries=$3
	shift 3
	i=0 vm_password=
	while :; do
		for pw in "$@"; do
			vm_askpass_set "$pw"
			if vm_pw_ssh "$lp" "$lu" -o ConnectTimeout=5 -o NumberOfPasswordPrompts=1 true 2>/dev/null; then
				vm_password=$pw
				return 0
			fi
		done
		[ -z "${vm_pw_watch:-}" ] || kill -0 "$vm_pw_watch" 2>/dev/null || return 1
		i=$((i + 1))
		[ $i -lt "$tries" ] || return 1
		sleep 5
	done
}

# Testing builds on Arch overlays (tools/vm_new.sh --testing / testing NAME; docs/qemu-testing.md
# "Testing packages"): arch-builds publishes the testing builds of dev work (zynthian-ui-testing,
# from zynthian-ui's branch testing, with the dev-only native libs) into its repository, plus
# anton-ctrl's testing branch in the separate repository anton-ctrl-testing (release names); each
# provides and conflicts its release package and is in the pacman group zynthian-testing (arch-builds
# d3aec56, device-testing's rule). Discovery: the group's members; while the group isn't published,
# every arch-builds package named *-testing. Installed by name (not the group: pacman's group prompt
# would read "y" as a selection), with the installed arch-builds packages upgraded too (the newest
# dependencies, e.g. uniwidgets), except the release packages the testing ones replace. `yes |`
# answers the conflict prompts (replace zynthian-ui; --noconfirm answers N there), --overwrite '*'
# the files sync_ui.sh copied, --needed keeps it idempotent. The kiosk session restarts only when it
# ran (test_vm.sh's VMs have it stopped). NAME/testing records it (vm.env is rewritten by
# arch-builds' vm.sh at every start): the time and the installed versions; list shows "[testing]".
vm_testing_group=zynthian-testing

# vm_testing_script: the root shell script that does it in the VM (sh -s); its last line
# "TESTING-PKGS: <pkg> <version> ..."
vm_testing_script() {
	echo "set -eu; group=$vm_testing_group"
	cat <<'SCRIPT'
# The testing repositories with release package names (arch-builds docs/ci.md): anton-ctrl from its
# testing branch. Above [arch-builds] (pacman takes a package from the first repository that has
# it), with [arch-builds]' SigLevel. mdt-testing stays out: the last pushed testing-* feature branch.
conf=/etc/pacman.conf
for r in anton-ctrl-testing; do
	grep -q "^\[$r\]" "$conf" && continue
	sig=$(awk '/^\[arch-builds\]/{f=1;next} /^\[/{f=0} f && /^SigLevel/{print;exit}' "$conf")
	awk -v r="$r" -v sig="$sig" '/^\[arch-builds\]/ && !done {
		print "[" r "]"; if (sig != "") print sig
		print "Server = https://github.com/hjanetzek/arch-builds/releases/download/" r "-$arch"
		print ""; done = 1 } { print }' "$conf" > "$conf.new" && mv "$conf.new" "$conf"
	echo "repository [$r] added above [arch-builds]"
done
pacman -Sy >/dev/null
pkgs=$(pacman -Sgq "$group" 2>/dev/null || true)
src="group $group"
if [ -z "$pkgs" ]; then
	pkgs=$(pacman -Slq arch-builds | grep -- '-testing$' || true)
	src="arch-builds' *-testing packages: no group $group published yet"
fi
[ -n "$pkgs" ] || { echo "no testing packages found (group $group, arch-builds *-testing)" >&2; exit 1; }
echo "testing packages ($src): $(echo $pkgs)"
# the installed arch-builds packages (newest versions), but not those the testing ones replace
upg=
for p in $(pacman -Slq arch-builds); do
	pacman -Qq "$p" >/dev/null 2>&1 || continue
	case " $(echo $pkgs) " in *" $p "* | *" $p-testing "*) continue ;; esac
	upg="$upg $p"
done
greetd=0
! systemctl -q is-active greetd || greetd=1
# (yes ends with SIGPIPE when pacman is done)
yes | pacman -S --needed --overwrite '*' $pkgs $upg
if [ $greetd = 1 ]; then
	systemctl restart greetd
	echo "kiosk session (greetd) restarted"
else
	echo "kiosk session (greetd) wasn't running: left stopped"
fi
echo "TESTING-PKGS: $(pacman -Q $pkgs $(pacman -Qq anton-ctrl 2>/dev/null) | tr '\n' ' ' | sed 's/ $//')"
SCRIPT
}

# vm_testing_wait SSHPORT SECONDS: until zynthian's UI websocket (8370 in the VM) listens again
vm_testing_wait() {
	sleep 3
	i=0
	until vm_ssh "$1" 'ss -Hltn "sport = :8370" | grep -q .' 2>/dev/null; do
		i=$((i + 2))
		[ $i -lt "$2" ] || { echo "zynthian not up after $2 s (websocket 8370; journalctl -b in the VM)" >&2; return 1; }
		sleep 2
	done
}

# vm_testing_of DIR: the testing packages recorded in DIR/testing (empty: not a testing VM)
vm_testing_of() { [ -f "$1/testing" ] && sed -n 's/^packages=//p' "$1/testing" | head -n 1; }

# Test plugins and factory content (tools/vm_new.sh --test-plugins / test-plugins NAME,
# --factory-content / factory-content NAME; docs/qemu-testing.md "Test plugins and factory
# content"), Arch and Nura overlays. zynthian-test-plugins (arch-builds and nura-builds, a meta
# package, not in the group zynthian-testing) depends on the LV2 plugins the demo and test
# performances use (zynthian-stuff performances/*.yaml: amyx-dsp-lv2, ams-lv2). zynthian knows a
# new plugin only after a rescan of its engine list (tools/rescan_plugins.sh, which refuses while
# zynthian runs): the kiosk session stops for it and starts again if it ran. The rescan enables the
# AMYX plugins (vm_test_plugins_enable: the bundle the performances are made for, five plugins);
# AMS stays as zynthian's engine defaults have it (about 60 plugins, mostly disabled: enabled they
# would fill the Oscillator, Delay ... menus). Enabled or not only matters for the chain menus: a
# snapshot loads disabled engines too, and make_performance.sh enables what a spec uses.
# zynthian-factory-content (zynthian-packages) installs the content packs of ZynthianOS' image,
# about 3 GB to download: run as the VM user (it calls sudo itself); idempotent (installed packs are
# skipped). NAME/test-plugins and NAME/factory-content record them, list shows "[test-plugins]",
# "[factory-content]".
vm_test_plugins_pkg=zynthian-test-plugins
vm_test_plugins_enable=hjanetzek/amyx/dsp/

# vm_test_plugins_script: the root script that installs the package (pacman or apk); its last
# line "TEST-PLUGINS-PKGS: <pkg> <version> ..."
vm_test_plugins_script() {
	echo "set -eu; pkg=$vm_test_plugins_pkg"
	cat <<'SCRIPT'
if command -v pacman >/dev/null; then
	pacman -Sy --needed --noconfirm "$pkg"
	deps=$(pacman -Qi "$pkg" | sed -n 's/^Depends On *: //p')
	echo "TEST-PLUGINS-PKGS: $(pacman -Q "$pkg" $deps | tr '\n' ' ' | sed 's/ $//')"
else
	apk update -q
	apk add "$pkg"
	deps=$(apk info -R "$pkg" | sed '1d;/^$/d;/[/:]/d')   # (names only: not /bin/sh, so:...)
	echo "TEST-PLUGINS-PKGS: $(apk info -e -v "$pkg" $deps | tr '\n' ' ' | sed 's/ $//')"
fi
SCRIPT
}

# vm_session_stop SSHPORT: stop the kiosk session (Arch greetd, Nura tinydm) and wait for zynthian
# to end; prints the unit it stopped (none: it wasn't running)
vm_session_stop() {
	vm_ssh "$1" 'u=none
		for s in greetd tinydm; do
			if systemctl -q is-active "$s" 2>/dev/null; then u=$s; sudo systemctl stop "$s"; break; fi
		done
		i=0
		while pgrep -f "zynthian_(qt_)?main[.]py" >/dev/null; do
			i=$((i + 1)); [ $i -lt 30 ] || { echo "zynthian still runs after the session stop" >&2; exit 1; }
			sleep 1
		done
		echo $u'
}

# vm_test_plugins_of DIR / vm_factory_content_of DIR: the time recorded (empty: not done)
vm_test_plugins_of() { [ -f "$1/test-plugins" ] && sed -n 's/^installed=//p' "$1/test-plugins" | head -n 1; }
vm_factory_content_of() { [ -f "$1/factory-content" ] && sed -n 's/^installed=//p' "$1/factory-content" | head -n 1; }
