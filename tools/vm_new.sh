#!/bin/sh
usage_text='A fresh, up-to-date test VM in seconds: a copy-on-write overlay of the base VM
(tools/vm_base.sh, docs/qemu-testing.md "The base VM"). The base has the current packages, the
test dependencies, the SSH key and the VM settings; the overlay keeps only this VM'"'"'s changes.
Default: Arch (arch-builds'"'"' zynthian base); Nura with --distro nura (see --distro).

Usage: vm_new.sh [options] NAME          create $ZYN_VM_BASE/NAME (overlay of the current base) and
                                         start it headless (prints the ports)
       vm_new.sh [options] start NAME    start an existing one
       vm_new.sh stop NAME               shut it down (sudo poweroff, then kill)
       vm_new.sh rm NAME                 kill it (no shutdown) and delete its directory
       vm_new.sh list                    the overlays of both distros: distro, base version,
                                         size, running, ports (--distro D: only D'"'"'s)
       vm_new.sh ssh NAME [CMD...]       a shell (or CMD) in it
       vm_new.sh port NAME [ssh|web|ws|kasm|osc]
                                         a forwarded port, default SSH (for scripts: ssh -p $(vm_new.sh port NAME) ...)

NAME: a directory name under $ZYN_VM_BASE (default /mnt/ssd860/qemu), or a path with a /.
Only directories vm_new.sh made (disk.qcow2 + vm.env) are started, stopped or removed.

  --distro D  arch (default; ZYN_VM_DISTRO), nura or zynthianos. arch: an overlay of arch-builds'"'"' zynthian
              base, made and run by its tools/vm.sh (ARCH_BUILDS_DIR, default
              ~/bastel/github/arch-builds; docs/qemu-testing.md "Arch VMs"); ports from its
              allocator (SSH 2600+N, webconf 8800+N, websocket 9000+N). nura: an overlay of
              base/base-current (nura-builds'"'"' image; Alpine edge'"'"'s libxml2 soname transition broke
              Nura'"'"'s package builds in 2026-12, hence Arch as the default). Commands on an existing
              overlay use its own distro (vm.env: VARIANT= for Arch), no --distro needed.
              zynthianos: an overlay of upstream'"'"'s virtual zynthian on tomita
              (zynthianos-base/base-current, tools/vm_base.sh --distro zynthianos), run by
              tools/zynthianos_vm.sh --vm NAME (status, sync, restart, run-tests, cuia, shot, log
              ...); root login; ports SSH 2800+N, webconf 9200+N, KasmVNC 9400+N, OSC udp
              1800+N; new/start wait until zynthian is up (docs/zynthianos-vm.md)
  --no-start  create only
Nura only (--distro nura):
  -B FILE     the base version (default: base-current, resolved to its version file at creation:
              later base updates leave existing overlays alone)
  -p PORT     host port for SSH (default: free ports picked, SSH 2400+N, webconf 8200+N,
  -w PORT     webconf, websocket 8600+N; kept in NAME/vm.env for the next start while free)
  -S PORT     the UI websocket (8370 in the VM)
Both:
  -m MEM      memory (default 4G)
  -c CPUS     virtual CPUs (default 4)
  -R WxH      screen size (default 800x480)
  -A AUDIO    run_qemu.sh -A (default silent: a sound card without host output)
  -g          a GTK window instead of headless

The VM: user "user", key login, passwordless sudo; the kiosk session (zynthian) runs. The other
tools reach it with --vm NAME (sync_ui.sh, zynctl.sh, ...). Remove it when done: vm_new.sh rm NAME.'
set -eu
tools_dir=$(cd "$(dirname "$0")" && pwd)
. "$tools_dir/vm_common.sh"

usage() { printf '%s\n' "$usage_text"; exit "${1:-0}"; }

start=1 base_file= opt_ssh= opt_web= opt_ws= runopts=
cmd= name_arg= port_kind= distro=${ZYN_VM_DISTRO:-} arch_opts=
# Options anywhere (before or after NAME); after "ssh NAME" the rest is the command
while [ $# -gt 0 ]; do
	case $1 in
		--no-start) start=0 ;;
		-B) base_file=$2; shift ;;
		-p) opt_ssh=$2; shift ;;
		-w) opt_web=$2; shift ;;
		-S) opt_ws=$2; shift ;;
		-m | -c | -R) runopts="$runopts $1 $2" arch_opts="$arch_opts $1 $2"; shift ;;
		# (Arch: -A none or wav; none is our silent, a sound card without host output)
		-A) runopts="$runopts $1 $2" arch_opts="$arch_opts $1 $(echo "$2" | sed 's/^silent$/none/')"; shift ;;
		-g) runopts="$runopts -D gtk" arch_opts="$arch_opts --gtk" ;;
		--distro) [ $# -ge 2 ] || usage 1; distro=$2; shift ;;
		--distro=*) distro=${1#--distro=} ;;
		-h | --help) usage ;;
		-*) usage 1 ;;
		*)
			if [ -z "$cmd" ]; then
				case $1 in
					start | stop | rm | list | ssh | port) cmd=$1 ;;
					*) cmd=new name_arg=$1 ;;
				esac
			elif [ -z "$name_arg" ]; then
				name_arg=$1
				[ "$cmd" != ssh ] || { shift; break; }
			elif [ "$cmd" = port ] && [ -z "$port_kind" ]; then
				case $1 in ssh | web | ws | kasm | osc) port_kind=$1 ;; *) usage 1 ;; esac
			else
				usage 1
			fi
			;;
	esac
	shift
done
[ -n "$cmd" ] || usage 1
check_root
[ -z "$distro" ] || check_distro "$distro"

# Arch VMs: arch-builds' tools/vm.sh does the work (the same VM root, overlays and vm.env format;
# defaults as ours: 4G, 4 CPUs, 800x480, a silent sound card (vm.sh's own); later options win)
arch_main() {
	[ -z "$base_file$opt_ssh$opt_web$opt_ws" ] ||
		die "-B, -p, -w, -S: Nura only (--distro nura); arch-builds' vm.sh picks the Arch base and ports"
	case $cmd in
		port) arch_vm port "$name_arg" "${port_kind:-ssh}"; return ;;
		ssh) arch_vm ssh "$name_arg" "$@"; return ;;
	esac
	[ -n "$name_arg" ] || usage 1
	case $cmd in
		new)
			# (vm.sh prints "NAME: overlay of ..." on stderr, the ports on stdout)
			arch_vm new "$name_arg" >/dev/null
			[ $start = 1 ] || return 0
			;;
		start) ;;
		stop | rm) arch_vm "$cmd" "$name_arg"; return ;;
	esac
	# shellcheck disable=SC2086 # several options
	arch_vm start "$name_arg" -m 4G -c 4 -R 800x480 $arch_opts >/dev/null
	. "$(vm_dir_of "$name_arg")/vm.env"
	echo "$name_arg: ready (Arch, PID $(vm_pid "$(vm_dir_of "$name_arg")"))"
	echo "  ssh:     ssh -p $SSH_PORT user@127.0.0.1   (or: tools/vm_new.sh ssh $name_arg)"
	echo "  webconf: http://localhost:$WEB_PORT"
	echo "  ws:      ws://localhost:$WS_PORT   (tools/zynctl.sh --vm $name_arg ...)"
	echo "  tools:   tools/sync_ui.sh --vm $name_arg ...; done: tools/vm_new.sh rm $name_arg"
}
# ZynthianOS VMs: overlays of zynthianos-base/base-current, run by zynthianos_vm.sh --vm NAME
# (UEFI, its own OVMF_VARS.fd copy; root login)
zos_main() {
	[ -z "$opt_ssh$opt_web$opt_ws" ] || die "-p, -w, -S: not for ZynthianOS (ports from the allocator)"
	[ -n "$name_arg" ] || usage 1
	dir=$(vm_dir_of "$name_arg")
	name=$name_arg
	zos_opts=
	for o in $runopts; do
		case $o in -R | -A | -D | [0-9]*x[0-9]* | silent | none | wav | gtk) ;; *) zos_opts="$zos_opts $o" ;; esac
	done
	case $runopts in *-R* | *-A* | *-D*) echo "(-R, -A, -g: not for ZynthianOS, ignored: KasmVNC's display, snd-dummy)" >&2 ;; esac
	if [ "$cmd" != new ]; then
		[ -f "$dir/disk.qcow2" ] && [ "$(vm_distro_of "$dir")" = zynthianos ] ||
			die "$dir: not a ZynthianOS overlay made by vm_new.sh"
	fi
	case $cmd in
		new)
			need_qemu_img
			[ ! -e "$dir/disk.qcow2" ] || die "$dir already has a disk (start it: vm_new.sh start $name; or vm_new.sh rm $name)"
			[ -n "$base_file" ] || { [ -e "$zos_current" ] || die "no ZynthianOS base ($zos_current): tools/vm_base.sh --distro zynthianos create"; base_file=$zos_current; }
			b=$(readlink -f "$base_file")
			[ -f "$b" ] || die "base $b missing"
			mkdir -p "$dir"
			exec 8>"$vm_root/.zynthianos-ports.lock"
			flock 8
			qemu-img create -q -f qcow2 -b "$b" -F qcow2 "$dir/disk.qcow2"
			BASE=$b CREATED=
			pick_zos_ports "$dir"
			zos_env_write "$dir"
			flock -u 8
			echo "$name: overlay of $(basename "$b")"
			[ $start = 1 ] || return 0
			;;
		start) ;;
		stop) "$tools_dir/zynthianos_vm.sh" --vm "$dir" stop; return ;;
		rm)
			pid=$(vm_pid "$dir") || pid=
			[ -z "$pid" ] || kill_pid "$pid"
			rm -rf "$dir"
			echo "$name: removed"
			return
			;;
		port)
			case ${port_kind:-ssh} in
				ssh | web | kasm | osc) vm_port_of "$dir" "${port_kind:-ssh}" ;;
				ws) die "no websocket on ZynthianOS (upstream's Tk UI): ssh, web, kasm or osc" ;;
			esac
			return
			;;
		ssh)
			p=$(vm_port_of "$dir" ssh)
			# shellcheck disable=SC2086
			if [ $# -eq 0 ]; then exec ssh $vm_ssh_opts -t -p "$p" root@127.0.0.1; fi
			exec ssh $vm_ssh_opts -p "$p" root@127.0.0.1 "$@"
			;;
	esac
	# start: vm.env's ports while free, else new ones
	if [ -z "$(vm_pid "$dir")" ]; then
		exec 8>"$vm_root/.zynthianos-ports.lock"
		flock 8
		# shellcheck disable=SC1091
		. "$dir/vm.env"
		keep=1
		for p in "$SSH_PORT" "$WEB_PORT" "$KASM_PORT"; do port_free "$p" || keep=0; done
		udp_port_free "$OSC_PORT" || keep=0
		[ $keep = 1 ] || { pick_zos_ports "$dir"; zos_env_write "$dir"; }
		flock -u 8
	fi
	t0=$(date +%s%N)
	# shellcheck disable=SC2086 # several options
	"$tools_dir/zynthianos_vm.sh" --vm "$dir" $zos_opts start
	"$tools_dir/zynthianos_vm.sh" --vm "$dir" wait 300
	t=$(( ($(date +%s%N) - t0) / 100000000 ))
	# shellcheck disable=SC1091
	. "$dir/vm.env"
	echo "$name: ready in $((t / 10)).$((t % 10)) s (ZynthianOS, PID $(vm_pid "$dir"))"
	echo "  ssh:     ssh -p $SSH_PORT root@127.0.0.1   (or: tools/vm_new.sh ssh $name)"
	echo "  webconf: http://localhost:$WEB_PORT   KasmVNC: https://localhost:$KASM_PORT (root/opensynth)   OSC: udp $OSC_PORT"
	echo "  tools:   tools/zynthianos_vm.sh --vm $name status|sync|restart|run-tests|cuia|shot|log; done: tools/vm_new.sh rm $name"
}
# The distro: an existing overlay's own, else --distro / ZYN_VM_DISTRO, else arch (vm_common.sh);
# list shows both (--distro: one)
list_distro=$distro
if [ -n "$name_arg" ] && [ "$cmd" != new ] && [ -f "$(vm_dir_of "$name_arg")/vm.env" ]; then
	d=$(vm_distro_of "$(vm_dir_of "$name_arg")")
	[ -z "$distro" ] || [ "$distro" = "$d" ] || die "$name_arg: a VM of distro $d (its vm.env), not --distro $distro"
	distro=$d
fi
distro=${distro:-$vm_default_distro}
if [ "$distro" = arch ] && [ "$cmd" != list ]; then
	arch_main "$@"
	exit 0
fi
if [ "$distro" = zynthianos ] && [ "$cmd" != list ]; then
	zos_main "$@"
	exit 0
fi

need_name() {
	[ -n "$name_arg" ] || usage 1
	dir=$(vm_dir_of "$name_arg")
	name=$name_arg
}
# A directory vm_new.sh made
need_overlay() {
	[ -f "$dir/disk.qcow2" ] && [ -f "$dir/vm.env" ] ||
		die "$dir: not an overlay made by vm_new.sh (no disk.qcow2 + vm.env); fixed VMs aren't touched"
}
load_env() {
	BASE= SSH_PORT= WEB_PORT= WS_PORT= CREATED=
	# shellcheck disable=SC1091
	. "$dir/vm.env"
}

# The ports for a start: given ones, else vm.env's while free, else new free ones
choose_ports() {
	keep=1
	for p in $SSH_PORT $WEB_PORT $WS_PORT; do port_free "$p" || keep=0; done
	[ -n "$SSH_PORT" ] || keep=0
	[ $keep = 1 ] || pick_ports "$dir"
	[ -z "$opt_ssh" ] || SSH_PORT=$opt_ssh
	[ -z "$opt_web" ] || WEB_PORT=$opt_web
	[ -z "$opt_ws" ] || WS_PORT=$opt_ws
}

create() {
	need_qemu_img
	if [ -f "$dir/disk.qcow2" ]; then
		die "$dir already has a disk (start it: vm_new.sh start $name; or vm_new.sh rm $name)"
	fi
	[ ! -e "$dir/zynthian-qemu-amd64.img" ] || die "$dir has a raw disk: not for an overlay"
	if [ -n "$base_file" ]; then
		b=$(readlink -f "$base_file")
	else
		[ -e "$current" ] || die "no base VM ($current): tools/vm_base.sh create"
		b=$(readlink -f "$current")
	fi
	[ -f "$b" ] || die "base $b missing"
	mkdir -p "$dir"
	# (the lock: two vm_new.sh at once don't pick the same ports)
	exec 8>"$base_dir/.ports.lock"
	flock 8
	qemu-img create -q -f qcow2 -b "$b" -F qcow2 "$dir/disk.qcow2"
	BASE=$b SSH_PORT= WEB_PORT= WS_PORT= CREATED=
	choose_ports
	vm_env_write "$dir"
	flock -u 8
	echo "$name: overlay of $(basename "$b")"
}

do_start() {
	need_overlay
	load_env
	[ -z "$(vm_pid "$dir")" ] || { echo "$name: running (PID $(vm_pid "$dir"), SSH $SSH_PORT)"; return 0; }
	[ -f "$BASE" ] || die "$name: its base $BASE is gone"
	exec 8>"$base_dir/.ports.lock"
	flock 8
	choose_ports
	vm_env_write "$dir"
	flock -u 8
	t0=$(date +%s%N)
	# shellcheck disable=SC2086 # several options
	start_vm "$dir" "$dir/disk.qcow2" $runopts
	vm_ssh "$SSH_PORT" true 2>/dev/null || die "$name: SSH up, but no key login (base without the key?)"
	t=$(( ($(date +%s%N) - t0) / 100000000 ))
	echo "$name: ready in $((t / 10)).$((t % 10)) s (PID $(vm_pid "$dir"))"
	echo "  ssh:     ssh -p $SSH_PORT user@127.0.0.1   (or: tools/vm_new.sh ssh $name)"
	echo "  webconf: http://localhost:$WEB_PORT"
	echo "  ws:      ws://localhost:$WS_PORT"
	echo "  tools:   tools/sync_ui.sh --vm $name ...; done: tools/vm_new.sh rm $name"
}

case $cmd in
	new)
		need_name
		create
		if [ $start = 1 ]; then do_start; fi
		;;
	start)
		need_name
		do_start
		;;
	stop)
		need_name
		need_overlay
		load_env
		stop_vm "$dir" "$SSH_PORT"
		echo "$name: stopped"
		;;
	rm)
		need_name
		need_overlay
		load_env
		# (no clean shutdown: the disk goes anyway)
		pid=$(vm_pid "$dir") || pid=
		[ -z "$pid" ] || kill_pid "$pid"
		rm -rf "$dir"
		echo "$name: removed"
		;;
	port)
		need_name
		need_overlay
		load_env
		case ${port_kind:-ssh} in
			ssh) echo "$SSH_PORT" ;;
			web) echo "$WEB_PORT" ;;
			ws) echo "$WS_PORT" ;;
		esac
		;;
	ssh)
		need_name
		need_overlay
		load_env
		# shellcheck disable=SC2086
		if [ $# -eq 0 ]; then exec ssh $vm_ssh_opts -t -p "$SSH_PORT" user@127.0.0.1; fi
		exec ssh $vm_ssh_opts -p "$SSH_PORT" user@127.0.0.1 "$@"
		;;
	list)
		need_qemu_img
		printf '%-24s %-10s %-30s %6s  %-8s %s\n' NAME DISTRO BASE SIZE STATE "PORTS (ssh web ws | kasm osc)"
		for f in "$vm_root"/*/disk.qcow2; do
			[ -f "$f" ] || continue
			dir=$(dirname "$f")
			[ -f "$dir/vm.env" ] || continue
			d=$(vm_distro_of "$dir")
			[ -z "$list_distro" ] || [ "$list_distro" = "$d" ] || continue
			load_env
			KASM_PORT= OSC_PORT=
			[ "$d" != zynthianos ] || eval "$(grep -E '^(KASM|OSC)_PORT=' "$dir/vm.env")"
			b=$(backing_of "$f")
			state=stopped
			[ -z "$(vm_pid "$dir")" ] || state=running
			printf '%-24s %-10s %-30s %6s  %-8s %s %s %s\n' "$(basename "$dir")" "$d" "$(basename "${b:-?}")" \
				"$(alloc_of "$f")" "$state" "$SSH_PORT" "$WEB_PORT" "${WS_PORT:-| $KASM_PORT $OSC_PORT}"
		done
		# (the bases: all, or --distro's)
		case ${list_distro:-arch} in arch) echo "arch base: $(basename "$(arch_vm base --variant zynthian path 2>/dev/null || echo none)")" ;; esac
		case ${list_distro:-nura} in nura) echo "nura base: $(basename "$(readlink -f "$current" 2>/dev/null || echo none)")" ;; esac
		case ${list_distro:-zynthianos} in zynthianos) echo "zynthianos base: $(basename "$(readlink -e "$zos_current" 2>/dev/null || echo none)")" ;; esac
		;;
esac
