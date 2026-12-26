#!/bin/sh
usage_text='A fresh, up-to-date test VM in seconds: a copy-on-write overlay of the base VM
(tools/vm_base.sh, docs/qemu-testing.md "The base VM"). The base has the current packages, the
test dependencies, the SSH key and the VM settings; the overlay keeps only this VM'"'"'s changes.
Default: Arch (arch-builds'"'"' zynthian base); Nura with --distro nura (see --distro).

Usage: vm_new.sh [options] --owner WHO --purpose TEXT [new] NAME
                                         create $ZYN_VM_BASE/NAME (overlay of the current base) and
                                         start it headless (prints the ports)
       vm_new.sh [options] start NAME    start an existing one
       vm_new.sh testing NAME            Arch: switch an existing overlay to the testing packages
                                         (as --testing; started first if stopped)
       vm_new.sh test-plugins NAME       Arch and Nura: install the test plugins into an existing
                                         overlay (as --test-plugins; started first if stopped)
       vm_new.sh factory-content NAME    Arch and Nura: the factory content (as --factory-content)
       vm_new.sh stop NAME               shut it down (sudo poweroff, then kill)
       vm_new.sh rm NAME                 kill it (no shutdown) and delete its directory
       vm_new.sh list (or ls)            the overlays of all distros: distro, owner, purpose, state,
                                         created, last activity, ports (--distro D: only D'"'"'s)
       vm_new.sh idle [HOURS]            running overlays without activity (serial console or disk
                                         written) for HOURS (default 12); stops nothing
       vm_new.sh ssh NAME [CMD...]       a shell (or CMD) in it
       vm_new.sh usb NAME add|del VID:PID [--save] | list
                                         Arch: pass a host USB device to a running VM (QMP hot-plug;
                                         --save also stores it for the next start), or list them
       vm_new.sh port NAME [ssh|web|ws|kasm|osc]
                                         a forwarded port, default SSH (for scripts: ssh -p $(vm_new.sh port NAME) ...)

NAME: a directory name under $ZYN_VM_BASE (default /mnt/ssd860/qemu), or a path with a /.
Only directories vm_new.sh made (disk.qcow2 + vm.env) are started, stopped or removed.
A new VM (all distros, as arch-builds'"'"' tools/vm.sh new): a descriptive NAME (6-40 characters of
a-z 0-9 -, at least one hyphen, not first or last: qt6-compare-tk, mixer-fix-test; not ls, pc2,
test), who runs it and why. Existing VMs keep working (only new checks the name; no owner: "?").

  --owner WHO       who runs it: your session or agent name, A-Z a-z 0-9 . _ -, at most 40
                    (default $ZYN_VM_OWNER, else $VM_OWNER); OWNER= in NAME/vm.env; new only
  --purpose TEXT    one line, at most 200 characters, why it exists (default $ZYN_VM_PURPOSE, else $VM_PURPOSE),
                    e.g. "Qt/Tk compare pair 2"; in NAME/purpose (never sourced); new only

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
  --testing   Arch only: after the start, install arch-builds'"'"' testing builds of dev work (the
              pacman group zynthian-testing, e.g. zynthian-ui-testing with the dev-only native
              libs; before the group is published: every arch-builds *-testing package) and
              upgrade the installed arch-builds packages, restart the kiosk session, wait for
              zynthian and print the versions (log: NAME/testing.log). Idempotent; NAME/testing
              records it, list shows "[testing]" before the purpose. Then sync_ui.sh --vm NAME -R
              puts the work tree on top (docs/qemu-testing.md "Testing packages")
  --test-plugins
              Arch and Nura: after the start (and --testing), install zynthian-test-plugins (the
              LV2 plugins the demo and test performances use: amyx-dsp-lv2, ams-lv2), then rescan
              zynthian'"'"'s plugins with the kiosk session stopped (tools/rescan_plugins.sh; the
              AMYX plugins enabled) and start it again if it ran. Idempotent; log
              NAME/test-plugins.log, NAME/test-plugins records it, list shows "[test-plugins]"
  --factory-content
              Arch and Nura, opt-in: also the factory content (zynthian-factory-content: the
              content packs of ZynthianOS'"'"' image, so the factory snapshots'"'"' SFZ/SF2 chains sound):
              about 3 GB to download, 3.5 GB installed (Arch: 2 minutes here). Before the test
              plugins; installed packs are skipped. Log NAME/factory-content.log, list shows
              "[factory-content]"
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
  -U VID:PID  pass a host USB device through (repeatable; e.g. -U 17cc:1500). Arch: stored in the
              VM, kept on later starts, -U none clears; a replugged device comes back by itself
              (qemu re-checks every 2 s). Nura: for this start only. The device is gone from the
              host while the VM holds it.

The VM: user "user", key login, passwordless sudo; the kiosk session (zynthian) runs. The other
tools reach it with --vm NAME (sync_ui.sh, zynctl.sh, ...). Remove it when done: vm_new.sh rm NAME.'
set -eu
tools_dir=$(cd "$(dirname "$0")" && pwd)
. "$tools_dir/vm_common.sh"

usage() { printf '%s\n' "$usage_text"; exit "${1:-0}"; }

start=1 testing=0 test_plugins=0 factory=0 base_file= opt_ssh= opt_web= opt_ws= runopts=
usb_save= usb_action= usb_id=
cmd= name_arg= port_kind= distro=${ZYN_VM_DISTRO:-} arch_opts= idle_hours=
# Options anywhere (before or after NAME); after "ssh NAME" the rest is the command
while [ $# -gt 0 ]; do
	case $1 in
		--no-start) start=0 ;;
		--testing) testing=1 ;;
		--test-plugins) test_plugins=1 ;;
		--factory-content) factory=1 ;;
		-B) base_file=$2; shift ;;
		-p) opt_ssh=$2; shift ;;
		-w) opt_web=$2; shift ;;
		-S) opt_ws=$2; shift ;;
		-m | -c | -R) runopts="$runopts $1 $2" arch_opts="$arch_opts $1 $2"; shift ;;
		# (Arch: -A none or wav; none is our silent, a sound card without host output)
		-A) runopts="$runopts $1 $2" arch_opts="$arch_opts $1 $(echo "$2" | sed 's/^silent$/none/')"; shift ;;
		-g) runopts="$runopts -D gtk" arch_opts="$arch_opts --gtk" ;;
		-U)
			[ $# -ge 2 ] || usage 1
			case $2 in none | [0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]:[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]) ;;
				*) die "-U $2: VID:PID as 4+4 hex digits (lsusb), or none" ;; esac
			[ "$2" = none ] || runopts="$runopts -U $2"
			arch_opts="$arch_opts -U $2"; shift ;;
		--save) usb_save=--save ;;
		--distro) [ $# -ge 2 ] || usage 1; distro=$2; shift ;;
		--distro=*) distro=${1#--distro=} ;;
		--owner) [ $# -ge 2 ] || usage 1; vm_owner=$2; shift ;;
		--owner=*) vm_owner=${1#--owner=} ;;
		--purpose) [ $# -ge 2 ] || usage 1; vm_purpose=$2; shift ;;
		--purpose=*) vm_purpose=${1#--purpose=} ;;
		-h | --help) usage ;;
		-*) usage 1 ;;
		*)
			if [ -z "$cmd" ]; then
				case $1 in
					start | stop | rm | list | ssh | port | idle | new | testing | usb) cmd=$1 ;;
					test-plugins) cmd=$1 test_plugins=1 ;;
					factory-content) cmd=$1 factory=1 ;;
					ls) cmd=list ;;
					*) cmd=new name_arg=$1 ;;
				esac
			elif [ "$cmd" = idle ] && [ -z "$idle_hours" ]; then
				case $1 in "" | *[!0-9]*) die "idle HOURS: a whole number of hours" ;; esac
				idle_hours=$1
			elif [ "$cmd" = list ] || [ "$cmd" = idle ]; then
				usage 1
			elif [ -z "$name_arg" ]; then
				name_arg=$1
				[ "$cmd" != ssh ] || { shift; break; }
			elif [ "$cmd" = port ] && [ -z "$port_kind" ]; then
				case $1 in ssh | web | ws | kasm | osc) port_kind=$1 ;; *) usage 1 ;; esac
			elif [ "$cmd" = usb ] && [ -z "$usb_action" ]; then
				case $1 in add | del | list) usb_action=$1 ;; *) usage 1 ;; esac
			elif [ "$cmd" = usb ] && [ -z "$usb_id" ] && [ "$usb_action" != list ]; then
				usb_id=$1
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
# A new VM: a descriptive name, its owner and purpose (vm_common.sh)
if [ "$cmd" = new ]; then
	[ -n "$name_arg" ] || usage 1
	vm_name_check "$name_arg"
	vm_meta_check "$vm_owner" "$vm_purpose"
fi

# arch_testing: the testing packages into the running Arch overlay $name_arg (vm_common.sh
# vm_testing_script), then NAME/testing
arch_testing() {
	d=$(vm_dir_of "$name_arg")
	# shellcheck disable=SC1091
	. "$d/vm.env"
	echo "$name_arg: installing the testing packages (log: $d/testing.log) ..."
	if ! vm_testing_script | vm_ssh "$SSH_PORT" 'sudo sh -s' > "$d/testing.log" 2>&1; then
		tail -n 20 "$d/testing.log" >&2
		die "$name_arg: installing the testing packages failed ($d/testing.log)"
	fi
	grep '^testing packages' "$d/testing.log" || true
	pk=$(sed -n 's/^TESTING-PKGS: //p' "$d/testing.log" | tail -n 1)
	if grep -q '^kiosk session (greetd) restarted' "$d/testing.log"; then
		echo "$name_arg: kiosk session restarted, waiting for zynthian ..."
		vm_testing_wait "$SSH_PORT" 240 || die "$name_arg: zynthian didn't come back after the testing packages"
	else
		echo "$name_arg: kiosk session not running (left stopped)"
	fi
	printf 'installed=%s\npackages=%s\n' "$(date -Iseconds)" "$pk" > "$d/testing"
	echo "$name_arg: testing packages installed: $pk"
}

# vm_extras: the factory content, then the test plugins into the running overlay $name_arg (Arch
# or Nura; vm_common.sh "Test plugins and factory content"), then a plugin rescan with the kiosk
# session stopped, started again if it ran; NAME/factory-content, NAME/test-plugins
vm_extras() {
	[ $test_plugins$factory != 00 ] || return 0
	d=$(vm_dir_of "$name_arg")
	# shellcheck disable=SC1091
	. "$d/vm.env"
	if [ $factory = 1 ]; then
		echo "$name_arg: installing the factory content: about 3 GB to download, can take long (log: $d/factory-content.log) ..."
		# (as the VM user: it calls sudo itself)
		if ! vm_ssh "$SSH_PORT" zynthian-factory-content > "$d/factory-content.log" 2>&1; then
			tail -n 20 "$d/factory-content.log" >&2
			die "$name_arg: the factory content failed ($d/factory-content.log)"
		fi
		# (-l: every package and pack with its state)
		l=$(vm_ssh "$SSH_PORT" 'zynthian-factory-content -l' 2>&1) || l=
		printf '%s\n' "$l" >> "$d/factory-content.log"
		n=$(printf '%s\n' "$l" | grep -c ': installed$' || true)
		all=$(printf '%s\n' "$l" | grep -c ': ' || true)
		printf 'installed=%s\ncontent=%s of %s installed\n' "$(date -Iseconds)" "$n" "$all" > "$d/factory-content"
		echo "$name_arg: factory content: $n of $all packages and packs installed"
	fi
	en=
	if [ $test_plugins = 1 ]; then
		echo "$name_arg: installing the test plugins (log: $d/test-plugins.log) ..."
		if ! vm_test_plugins_script | vm_ssh "$SSH_PORT" 'sudo sh -s' > "$d/test-plugins.log" 2>&1; then
			tail -n 20 "$d/test-plugins.log" >&2
			die "$name_arg: installing the test plugins failed ($d/test-plugins.log)"
		fi
		pk=$(sed -n 's/^TEST-PLUGINS-PKGS: //p' "$d/test-plugins.log" | tail -n 1)
		en="-e $vm_test_plugins_enable"
	fi
	# the rescan (new plugins: zynthian's engine list), zynthian stopped
	unit=$(vm_session_stop "$SSH_PORT") || die "$name_arg: couldn't stop the kiosk session"
	log=$d/test-plugins.log
	[ $test_plugins = 1 ] || log=$d/factory-content.log
	s="$unit stopped"
	[ "$unit" != none ] || s="not running"
	echo "$name_arg: rescanning the plugins (kiosk session $s) ..."
	# (lilv's python binding prints deallocator noise on stderr: into the log only)
	# shellcheck disable=SC2086 # -e PATTERN or nothing
	if ! "$tools_dir/rescan_plugins.sh" --vm "$name_arg" $en > "$d/rescan.out" 2>> "$log"; then
		cat "$d/rescan.out" >> "$log"
		[ "$unit" = none ] || vm_ssh "$SSH_PORT" "sudo systemctl start $unit" || true
		die "$name_arg: the plugin rescan failed ($log)"
	fi
	cat "$d/rescan.out" >> "$log"
	grep -E 'LV2 plugins;|^  (new|enabled):' "$d/rescan.out" || true
	rm -f "$d/rescan.out"
	if [ "$unit" != none ]; then
		vm_ssh "$SSH_PORT" "sudo systemctl start $unit"
		echo "$name_arg: kiosk session ($unit) started, waiting for zynthian ..."
		vm_testing_wait "$SSH_PORT" 240 || die "$name_arg: zynthian didn't come back after the rescan"
	else
		echo "$name_arg: kiosk session not running (left stopped)"
	fi
	if [ $test_plugins = 1 ]; then
		printf 'installed=%s\npackages=%s\nenabled=%s\n' "$(date -Iseconds)" "$pk" "$vm_test_plugins_enable" > "$d/test-plugins"
		echo "$name_arg: test plugins installed: $pk"
	fi
}

# Arch VMs: arch-builds' tools/vm.sh does the work (the same VM root, overlays and vm.env format;
# defaults as ours: 4G, 4 CPUs, 800x480, a silent sound card (vm.sh's own); later options win)
arch_main() {
	[ -z "$base_file$opt_ssh$opt_web$opt_ws" ] ||
		die "-B, -p, -w, -S: Nura only (--distro nura); arch-builds' vm.sh picks the Arch base and ports"
	case $cmd in
		port) arch_vm port "$name_arg" "${port_kind:-ssh}"; return ;;
		ssh) arch_vm ssh "$name_arg" "$@"; return ;;
		usb)
			[ -n "$name_arg" ] && [ -n "$usb_action" ] || usage 1
			[ "$usb_action" = list ] || [ -n "$usb_id" ] || usage 1
			# shellcheck disable=SC2086 # usb_id/usb_save empty or one word
			arch_vm usb "$name_arg" "$usb_action" $usb_id $usb_save
			return
			;;
	esac
	[ -n "$name_arg" ] || usage 1
	case $cmd in
		new)
			# (vm.sh prints "NAME: overlay of ..." on stderr, the ports on stdout)
			arch_vm_new "$name_arg" "$vm_owner" "$vm_purpose" >/dev/null
			[ $start = 1 ] || return 0
			;;
		start) ;;
		testing)
			# shellcheck disable=SC2086 # several options
			[ -n "$(vm_pid "$(vm_dir_of "$name_arg")")" ] ||
				arch_vm start "$name_arg" -m 4G -c 4 -R 800x480 $arch_opts >/dev/null
			arch_testing
			return
			;;
		test-plugins | factory-content)
			# shellcheck disable=SC2086 # several options
			[ -n "$(vm_pid "$(vm_dir_of "$name_arg")")" ] ||
				arch_vm start "$name_arg" -m 4G -c 4 -R 800x480 $arch_opts >/dev/null
			vm_extras
			return
			;;
		stop | rm) arch_vm "$cmd" "$name_arg"; return ;;
	esac
	# shellcheck disable=SC2086 # several options
	arch_vm start "$name_arg" -m 4G -c 4 -R 800x480 $arch_opts >/dev/null
	. "$(vm_dir_of "$name_arg")/vm.env"
	[ "$cmd$testing" != new1 ] || arch_testing
	vm_extras
	t=
	[ -z "$(vm_testing_of "$(vm_dir_of "$name_arg")")" ] || t=", testing packages"
	[ -z "$(vm_test_plugins_of "$(vm_dir_of "$name_arg")")" ] || t="$t, test plugins"
	[ -z "$(vm_factory_content_of "$(vm_dir_of "$name_arg")")" ] || t="$t, factory content"
	echo "$name_arg: ready (Arch$t, PID $(vm_pid "$(vm_dir_of "$name_arg")"))"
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
			BASE=$b CREATED= OWNER=$vm_owner
			pick_zos_ports "$dir"
			zos_env_write "$dir"
			printf '%s\n' "$vm_purpose" > "$dir/purpose"
			flock -u 8
			echo "$name: overlay of $(basename "$b") (owner $vm_owner: $vm_purpose)"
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
		OWNER=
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
# list and idle show all (--distro: one)
list_distro=$distro
if [ -n "$name_arg" ] && [ "$cmd" != new ] && [ -f "$(vm_dir_of "$name_arg")/vm.env" ]; then
	d=$(vm_distro_of "$(vm_dir_of "$name_arg")")
	[ -z "$distro" ] || [ "$distro" = "$d" ] || die "$name_arg: a VM of distro $d (its vm.env), not --distro $distro"
	distro=$d
fi
distro=${distro:-$vm_default_distro}
if [ "$distro" != arch ] && [ "$cmd" = usb ]; then
	die "usb NAME: Arch overlays only (QMP hot-plug); a Nura VM takes -U VID:PID at its start"
fi
if [ "$distro" = zynthianos ] && case $runopts in *-U*) true ;; *) false ;; esac; then
	die "-U: Arch and Nura overlays only (not ZynthianOS)"
fi
if [ "$distro" != arch ] && [ "$cmd" != usb ] && case $arch_opts in *"-U none"*) true ;; *) false ;; esac; then
	die "-U none: Arch only (a Nura VM keeps no USB list)"
fi
if [ "$distro" != arch ] && { [ $testing = 1 ] || [ "$cmd" = testing ]; }; then
	die "--testing / testing NAME: Arch overlays only (arch-builds' testing packages; this is $distro)"
fi
if [ $start = 0 ] && [ $test_plugins$factory != 00 ]; then
	die "--test-plugins, --factory-content need a running VM: not with --no-start"
fi
if [ "$distro" = zynthianos ] && [ $test_plugins$factory != 00 ]; then
	die "--test-plugins, --factory-content: Arch and Nura overlays only (this is ZynthianOS)"
fi
if [ "$distro" = arch ] && [ "$cmd" != list ] && [ "$cmd" != idle ]; then
	arch_main "$@"
	exit 0
fi
if [ "$distro" = zynthianos ] && [ "$cmd" != list ] && [ "$cmd" != idle ]; then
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
	BASE= SSH_PORT= WEB_PORT= WS_PORT= CREATED= OWNER=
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
	BASE=$b SSH_PORT= WEB_PORT= WS_PORT= CREATED= OWNER=$vm_owner
	choose_ports
	vm_env_write "$dir"
	printf '%s\n' "$vm_purpose" > "$dir/purpose"
	flock -u 8
	echo "$name: overlay of $(basename "$b") (owner $vm_owner: $vm_purpose)"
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
		if [ $start = 1 ]; then do_start; vm_extras; fi
		;;
	start)
		need_name
		do_start
		vm_extras
		;;
	test-plugins | factory-content)
		need_name
		do_start
		vm_extras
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
	list | idle)
		# (arch-builds' vm.sh list columns plus DISTRO; idle: running VMs without activity for
		# HOURS, default 12; it stops nothing)
		if [ "$cmd" = idle ]; then
			idle_hours=${idle_hours:-12}
			limit=$(($(date +%s) - idle_hours * 3600))
		fi
		rows=$(for f in "$vm_root"/*/disk.qcow2; do
			[ -f "$f" ] || continue
			dir=$(dirname "$f")
			[ -f "$dir/vm.env" ] || continue
			d=$(vm_distro_of "$dir")
			[ -z "$list_distro" ] || [ "$list_distro" = "$d" ] || continue
			load_env
			KASM_PORT= OSC_PORT=
			[ "$d" != zynthianos ] || eval "$(grep -E '^(KASM|OSC)_PORT=' "$dir/vm.env")"
			state=stopped
			[ -z "$(vm_pid "$dir")" ] || state=running
			act=$(vm_activity "$dir")
			if [ "$cmd" = idle ]; then
				[ $state = running ] && [ "${act:-0}" -le "$limit" ] || continue
			fi
			p=$(vm_purpose_of "$dir") || p=
			[ ! -f "$dir/factory-content" ] || p="[factory-content] ${p:--}"
			[ ! -f "$dir/test-plugins" ] || p="[test-plugins] ${p:--}"
			[ ! -f "$dir/testing" ] || p="[testing] ${p:--}"
			# tab-separated: purposes have spaces
			printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(basename "$dir")" "$d" "${OWNER:-?}" "${p:--}" "$state" \
				"$(vm_ago "$(vm_created "$dir")")" "$(vm_ago "$act")" "$SSH_PORT $WEB_PORT ${WS_PORT:-| $KASM_PORT $OSC_PORT}"
		done)
		if [ "$cmd" = idle ] && [ -z "$rows" ]; then
			echo "no running VM idle for ${idle_hours}h or longer" >&2
			exit 0
		fi
		{
			printf 'NAME\tDISTRO\tOWNER\tPURPOSE\tSTATE\tCREATED\tLAST ACTIVITY\tPORTS (ssh web ws | kasm osc)\n'
			[ -z "$rows" ] || printf '%s\n' "$rows"
		} | awk -F '\t' '{ if (NR > 1 && length($4) > 40) $4 = substr($4, 1, 39) "~"
			for (i = 1; i <= NF; i++) { c[NR, i] = $i; if (length($i) > w[i]) w[i] = length($i) } n = NF > n ? NF : n }
			END { for (r = 1; r <= NR; r++) { line = ""; for (i = 1; i < n; i++) line = line sprintf("%-" w[i] "s  ", c[r, i]); print line c[r, n] } }'
		[ "$cmd" = list ] || exit 0
		# (the bases: all, or --distro's)
		case ${list_distro:-arch} in arch) echo "arch base: $(basename "$(arch_vm base --variant zynthian path 2>/dev/null || echo none)")" ;; esac
		case ${list_distro:-nura} in nura) echo "nura base: $(basename "$(readlink -f "$current" 2>/dev/null || echo none)")" ;; esac
		case ${list_distro:-zynthianos} in zynthianos) echo "zynthianos base: $(basename "$(readlink -e "$zos_current" 2>/dev/null || echo none)")" ;; esac
		;;
esac
