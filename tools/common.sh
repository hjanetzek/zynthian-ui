#!/bin/sh
# Shared option handling of the tools: device address from the pmbootstrap config, as nura-builds' deploy.sh;
# -P PORT for another SSH port, -V for the local QEMU VM (user@127.0.0.1:2222, docs/qemu-testing.md),
# --vm NAME for an overlay VM (tools/vm_new.sh, Nura or Arch: its SSH port from NAME/vm.env),
# -L / --local for the zynthian of this machine without SSH (dev = sh -c, devcp = cp: inside a VM or a CI
# container, as the user zynthian runs as, with passwordless sudo for zyninject).
# Sourced by the tools after setting $usage_text; leaves the remaining arguments in "$@".

cfg=$HOME/.config/pmbootstrap-zynthian.cfg
host=
user=
port=
# SSH options (-V adds the VM's: its host key changes with every fresh disk)
ssh_opts="-o BatchMode=yes"
# -L / --local: no SSH, this machine (dev runs sh -c, devcp copies)
local=

usage() { printf '%s\n' "$usage_text"; exit "${1:-0}"; }

# --vm NAME: an overlay under $ZYN_VM_BASE (tools/vm_new.sh, either distro), like -V on its port
vm_target() {
	d=$1
	case $d in */*) ;; *) d=${ZYN_VM_BASE:-${NURA_QEMU_DRIVE:-/mnt/ssd860/qemu}}/$d ;; esac
	port=$(sed -n 's/^SSH_PORT=//p' "$d/vm.env" 2>/dev/null | head -n 1)
	[ -n "$port" ] || { echo "--vm $1: no VM ($d/vm.env; tools/vm_new.sh list)" >&2; exit 1; }
	# ZynthianOS overlays: upstream's tree and services (/zynthian/zynthian-ui, Tk on KasmVNC),
	# not the port's layout these tools expect: zynthianos_vm.sh drives them
	! grep -qsx 'DISTRO=zynthianos' "$d/vm.env" ||
		{ echo "--vm $1: a ZynthianOS VM: tools/zynthianos_vm.sh --vm $1 (sync, restart, shot, cuia, log, run-tests), tools/zynctl.sh --vm $1" >&2; exit 1; }
	host=127.0.0.1; user=${user:-user}
	ssh_opts="$ssh_opts -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"
}

# -L / --local: the zynthian of this machine, as the current user, without SSH
local_target() {
	local=1 host=localhost user=$(id -un)
}

# Options common to all tools; a tool's own options are passed in $tool_opts (getopts letters).
# Long options through getopts' "-:": --vm NAME, --vm=NAME
parse_common() {
	while getopts "c:H:u:P:VLh${tool_opts:-}-:" opt; do
		case $opt in
			c) cfg=$OPTARG ;;
			H) host=$OPTARG ;;
			u) user=$OPTARG ;;
			P) port=$OPTARG ;;
			# The local QEMU VM (nura-builds' tools/run-qemu.sh, docs/qemu-testing.md)
			V) host=127.0.0.1; user=${user:-user}; port=${NURA_VM_PORT:-2222}
			   ssh_opts="$ssh_opts -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR" ;;
			L) local_target ;;
			h) usage ;;
			-)
				case $OPTARG in
					local) local_target ;;
					vm=*) vm_target "${OPTARG#vm=}" ;;
					vm)
						[ "$OPTIND" -le $# ] || usage 1
						eval "vm_target \"\${$OPTIND}\""
						OPTIND=$((OPTIND + 1))
						;;
					help) usage ;;
					# (a tool's own long options: tool_long_opt NAME, non-zero when it isn't one)
					*) { command -v tool_long_opt >/dev/null && tool_long_opt "$OPTARG"; } || usage 1 ;;
				esac
				;;
			\?) usage 1 ;;
			*) tool_opt "$opt" "${OPTARG:-}" ;;
		esac
	done
}

setup_target() {
	if [ -z "$host" ] || [ -z "$user" ]; then
		[ -f "$cfg" ] || { echo "no pmbootstrap config: $cfg (or use -H HOST -u USER)" >&2; exit 1; }
		cfgval() { sed -n "s/^$1 *= *//p" "$cfg" | head -n 1; }
		[ -n "$user" ] || user=$(cfgval user)
		[ -n "$host" ] || host=$(cfgval hostname).local
	fi
	target=$user@$host
}

# Run a command on the device; copy files from/to it (devcp SRC... DST, remote paths as $target:PATH)
# (-L: the command through sh -c here, as ssh hands its words to the remote shell; "$target:PATH" is PATH)
# shellcheck disable=SC2086 # $ssh_opts: several options
dev() {
	if [ -n "$local" ]; then
		sh -c "$*"
	else
		ssh $ssh_opts ${port:+-p "$port"} "$target" "$@"
	fi
}
# shellcheck disable=SC2086
devcp() {
	if [ -n "$local" ]; then
		for a; do
			shift
			case $a in "$target":*) a=${a#"$target":} ;; esac
			set -- "$@" "$a"
		done
		cp "$@"
	else
		scp -q $ssh_opts ${port:+-P "$port"} "$@"
	fi
}

# Shell snippet (for dev) that sets $P to zynthian's PID or fails
# The newest match: with ZYNTHIAN_QT_QMLPREVIEW=1 the UI is a child of qmlpreview, started by a
# waiting "python3 ./zynthian_qt_main.py" as "/usr/bin/python3 /usr/share/.../zynthian_qt_main.py"
ZYN_PID='P=$(pgrep -n -f "^(/usr/bin/)?python3 [^ ]*zynthian_(qt_)?main.py"); [ -n "$P" ] || { echo "zynthian is not running" >&2; exit 1; }'

# Environment of the kiosk session, for Wayland tools like grim: its runtime directory and the newest
# Wayland socket there (cage: wayland-0, niri: wayland-1; a stale one may remain after a restart)
SESSION_ENV='XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=$(cd /run/user/$(id -u) && ls -t wayland-[0-9] 2>/dev/null | head -n 1)'
