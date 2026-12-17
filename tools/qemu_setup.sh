#!/bin/sh
# One-time setup of a running QEMU VM (tools/run_qemu.sh) for scripted use (agents, tests): installs
# this user's SSH public key for the VM's user, and passwordless sudo for that user in the VM, using
# the image's password once. Then ssh/scp work with BatchMode (the other tools with -V). And lets
# the Qt UI's websocket listen on every address of the VM (ZYNTHIAN_UI_WS_BIND=0.0.0.0), so the host
# reaches it through run_qemu.sh's forward (-S; docs/qemu-testing.md); on Nura it also turns the
# image's firewall off (nftables, masked; the Arch image has none). Only the VM: devices and
# packages keep theirs.
#
#   tools/qemu_setup.sh [--distro arch|nura] [--desktop] [-p PORT] [-u USER] [-k PUBKEY] [-w PASSWORD] [-P PID]
#
#   --distro D   the image's distro: arch (run_qemu.sh's default image) or nura. Default: what the
#                VM's /etc/os-release says (ID=arch: arch, else nura)
#   --desktop    instead: the desktop trial's settings (run_qemu.sh --desktop runs this in the
#                background), with the password only (no key, no sudo rule, nothing else changed):
#                the Qt UI's theme Slate and the touch DAW layout, saved as Admin > Theme / Layout
#                save them (ZYNTHIAN_QT_THEME, ZYNTHIAN_QT_LAYOUT in ~/.config/zynthian/
#                zynthian_envars.sh, or in zynthian_custom_config.sh where that sets them), and the
#                software mouse pointer (WLR_NO_HARDWARE_CURSORS=1 in /etc/default/zynthian-cage:
#                QEMU's window draws the guest's hardware cursor upside down or not at all on some
#                desktops; kiosks read that file from the images after 2026-12-17 on). Waits for
#                zynthian's first start (up to 15 minutes: the first boot's setup), then restarts
#                the session (greetd, Nura tinydm) once if something changed. Idempotent
#   -p PORT      the VM's SSH port on this machine (default 2222, as run-qemu.sh)
#   -u USER      the VM's user (default user)
#   -k PUBKEY    public key to install (default the first of ~/.ssh/id_ed25519.pub, id_rsa.pub)
#   -w PASSWORD  the user's password in the image (default: raspberry, then 147147: images built
#                since 2026-11-17 have raspberry, older ones 147147; NURA_IMAGE_PASSWORD in CI)
#   -P PID       give up quietly when process PID is gone (run_qemu.sh: the VM's QEMU)
#
# Run it again after run-qemu.sh -r / -u (a fresh disk).
#
# The Arch test VMs (tools/vm_new.sh NAME) don't need it: they have the key, sudo and the settings
# from arch-builds' base. This is for the public images run with run_qemu.sh.
set -eu

# (the same line in test_vm.sh and qemu_compare.sh setup)
firewall_off='sudo systemctl disable -q --now nftables 2>/dev/null; sudo systemctl mask -q nftables && sudo nft flush ruleset'
# (the same line in test_vm.sh, qemu_compare.sh and uniwidgets' qt_vm.sh setup) The ALSA sequencer's
# queues on the 1 ms system timer instead of the HR timer (160 us): PipeWire's MIDI bridge keeps a
# queue running, and in a VM every HR timer tick is a VM exit, a host CPU at 100 % (docs/qemu-testing.md)
seq_timer='f=/etc/modprobe.d/snd-seq-timer.conf; if ! grep -qs "seq_default_timer_device=0" $f; then
	printf "%s\n" "# tools/qemu_setup.sh: ALSA sequencer queues on the 1 ms system timer, not the HR timer (VM exits)" "options snd-seq seq_default_timer_device=0" | sudo tee $f >/dev/null
	echo 0 | sudo tee /sys/module/snd_seq/parameters/seq_default_timer_device >/dev/null 2>&1
	if systemctl is-active -q tinydm; then systemctl --user restart pipewire 2>/dev/null; sudo systemctl restart tinydm; fi
	if systemctl is-active -q greetd; then systemctl --user restart pipewire 2>/dev/null; sudo systemctl restart greetd; fi
fi; true'

# (the same line in qemu_compare.sh setup) The UI websocket on every address of the VM: zynthian-ui listens on
# 127.0.0.1 only (upstream d108c4a4a), QEMU's port forward connects to the guest's 10.0.2.15. The forwards
# listen on this machine's 127.0.0.1 only, so nothing outside reaches it (docs/qemu-testing.md).
# zynthian_custom_config.sh is sourced at each UI start (also RESTART_UI); restart a running UI once.
ws_bind='f=~/.config/zynthian/zynthian_custom_config.sh; if ! grep -qsx "export ZYNTHIAN_UI_WS_BIND=0.0.0.0" $f; then
	mkdir -p ~/.config/zynthian
	printf "%s\n" "# tools/qemu_setup.sh: the UI websocket on all addresses, for the host'"'"'s port forward (VM only)" "export ZYNTHIAN_UI_WS_BIND=0.0.0.0" >> $f
	if systemctl is-active -q tinydm; then sudo systemctl restart tinydm; fi
fi; true'
# The same on the Arch image: its kiosk reads /etc/default/zynthian at each session start (greetd)
ws_bind_arch='f=/etc/default/zynthian; if ! grep -qsx "ZYNTHIAN_UI_WS_BIND=0.0.0.0" $f; then
	sudo sed -i "/^#* *ZYNTHIAN_UI_WS_BIND=/d" $f 2>/dev/null
	printf "%s\n" "# tools/qemu_setup.sh: the UI websocket on all addresses, for the host'"'"'s port forward (VM only)" "ZYNTHIAN_UI_WS_BIND=0.0.0.0" | sudo tee -a $f >/dev/null
	sudo systemctl restart greetd
fi; true'

# --desktop (run_qemu.sh --desktop): the desktop trial's settings, run in the VM as its user (sh -s
# PASSWORD; sudo with the password). Waits for zynthian's first start (the first boot's setup writes
# the user's config, then the UI starts), sets the theme and layout where the UI saves them
# (zynqt/theme.py save_theme, zynqt/ui.py setLayoutMode: zynthian_envars.sh as zynconf.save_config
# writes it, or zynthian_custom_config.sh when that sets the variable: it is sourced last and wins)
# and the software pointer for cage (/etc/default/zynthian-cage: VAR=value lines the kiosks export
# before cage starts, arch-builds' and nura-builds' kiosks after 2026-12-17; older images ignore
# it), then restarts the session once if something changed and waits for the UI again
# shellcheck disable=SC2016 # (expanded in the VM)
desktop_apply='set -u
pw=$1
# (sudo -v first: its first-use lecture not in the output)
sudo_pw() {
	printf "%s\n" "$pw" | sudo -S -p "" -v >/dev/null 2>&1
	printf "%s\n" "$pw" | sudo -S -p "" "$@"
}
cfg=${ZYNTHIAN_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/zynthian}
envars=$cfg/zynthian_envars.sh custom=$cfg/zynthian_custom_config.sh
ui_pid() { pgrep -n -u "$(id -u)" -f "python3 .*zynthian_(qt_)?main\.py" || true; }
# wait_ui [OLD PID]: until zynthian runs (another process than OLD), at most 15 minutes
wait_ui() {
	i=0 said=0
	while :; do
		p=$(ui_pid)
		[ -f "$envars" ] && [ -n "$p" ] && [ "$p" != "${1:-}" ] && return 0
		if [ $said = 0 ] && [ $i -ge 6 ]; then
			echo "waiting for zynthian to start (the first boot sets it up: some minutes)"
			said=1
		fi
		i=$((i + 1))
		[ $i -lt 180 ] || { echo "zynthian did not start in 15 minutes: settings not applied" >&2; return 1; }
		sleep 5
	done
}
changed=0
# set_var VAR VALUE: export VAR="VALUE" (zynconf.save_config'"'"'s form) in the file that wins
set_var() {
	f=$envars
	grep -qs "^[[:space:]]*export $1=" "$custom" && f=$custom
	line="export $1=\"$2\""
	[ "$(grep "^[[:space:]]*export $1=" "$f" | sort -u)" != "$line" ] || return 0
	if grep -q "^[[:space:]]*export $1=" "$f"; then
		sed -i "s|^[[:space:]]*export $1=.*|$line|" "$f"
	elif grep -q "^# Directory Paths" "$f"; then
		sed -i "/^# Directory Paths/i $line" "$f"
	else
		echo "$line" >> "$f"
	fi
	echo "$1=$2 in $f"
	changed=1
}
wait_ui || exit 1
set_var ZYNTHIAN_QT_THEME slate
set_var ZYNTHIAN_QT_LAYOUT daw
f=/etc/default/zynthian-cage
if ! grep -qsx "WLR_NO_HARDWARE_CURSORS=1" $f; then
	sudo_pw sh -c "sed -i \"/^#* *WLR_NO_HARDWARE_CURSORS=/d\" $f 2>/dev/null; printf \"%s\n\" \"# tools/run_qemu.sh --desktop: software mouse pointer (QEMU windows draw the hardware cursor wrong)\" WLR_NO_HARDWARE_CURSORS=1 >> $f" || exit 1
	echo "WLR_NO_HARDWARE_CURSORS=1 in $f"
	changed=1
fi
if [ $changed = 1 ]; then
	old=$(ui_pid)
	if systemctl is-active -q greetd; then
		s=greetd
	elif systemctl is-active -q tinydm; then
		s=tinydm
	else
		echo "no greetd or tinydm session running: restart the session yourself" >&2
		exit 1
	fi
	echo "restarting the session ($s)"
	sudo_pw systemctl restart $s || exit 1
	wait_ui "$old" || exit 1
fi
ui=$(tr "\0" " " < /proc/$(ui_pid)/cmdline)
case $ui in
	*zynthian_qt_main.py*) ;;
	*) echo "zynthian runs the Tk UI: theme and layout are the Qt UI'"'"'s (ZYNTHIAN_UI=qt in /etc/default/zynthian)" >&2 ;;
esac
c=$(pgrep -n -u "$(id -u)" -x cage || true)
if [ -n "$c" ] && tr "\0" "\n" < /proc/$c/environ | grep -qx "WLR_NO_HARDWARE_CURSORS=1"; then
	pointer="software pointer"
else
	pointer="hardware pointer (this image'"'"'s kiosk ignores $f: run_qemu.sh -u for a newer image)"
fi
[ $changed = 1 ] && what="applied" || what="already set"
echo "$what: theme Slate, layout Touch DAW, $pointer"'

usage() { sed -n '2,/^set -eu/{/^set -eu/d;s/^# \{0,1\}//;p}' "$0"; exit "${1:-0}"; }

# vm_askpass_init, vm_pw_login, vm_pw_ssh (vm_common.sh)
. "$(cd "$(dirname "$0")" && pwd)/vm_common.sh"

port=2222 user=user key= password= distro= desktop=0 watch=
while getopts p:u:k:w:P:h-: opt; do
	case $opt in
		p) port=$OPTARG ;;
		u) user=$OPTARG ;;
		k) key=$OPTARG ;;
		w) password=$OPTARG ;;
		P) watch=$OPTARG ;;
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
case $distro in
	'' | arch | nura) ;;
	*) echo "unknown distro '$distro' (arch or nura)" >&2; exit 1 ;;
esac
if [ $desktop = 0 ]; then
	if [ -z "$key" ]; then
		for k in "$HOME/.ssh/id_ed25519.pub" "$HOME/.ssh/id_rsa.pub"; do
			[ -f "$k" ] && { key=$k; break; }
		done
	fi
	[ -f "$key" ] || { echo "no SSH public key (-k)" >&2; exit 1; }
fi

# The VM's host key changes with every fresh disk: don't record it
opts="-p $port $vm_pw_opts"

# The password for ssh through SSH_ASKPASS, no terminal needed; without -w the images' passwords in
# turn (raspberry: nura-builds images since 2026-11-17; 147147 before)
vm_askpass_init
trap 'rm -f "$vm_askpass"' EXIT
# shellcheck disable=SC2015 # (set -- never fails)
[ -n "$password" ] && set -- "$password" || set -- raspberry 147147

echo "waiting for the VM's SSH on port $port"
# (--desktop: from QEMU's start on, a first boot can take minutes)
vm_pw_watch=$watch
if ! vm_pw_login "$port" "$user" $([ $desktop = 1 ] && echo 120 || echo 60) "$@"; then
	[ -z "$watch" ] || kill -0 "$watch" 2>/dev/null || exit 0
	echo "no SSH login on port $port (is the VM running? the password right? tried: $*)" >&2
	exit 1
fi
password=$vm_password

if [ $desktop = 1 ]; then
	# (a session restart or the VM's shutdown can drop the connection: quiet when QEMU is gone)
	if ! vm_pw_ssh "$port" "$user" "sh -s -- '$password'" <<EOF
$desktop_apply
EOF
	then
		[ -z "$watch" ] || kill -0 "$watch" 2>/dev/null || exit 0
		echo "the desktop settings failed (run it again: tools/qemu_setup.sh --desktop -p $port)" >&2
		exit 1
	fi
	exit 0
fi

vm_pw_ssh "$port" "$user" \
	"set -e
	mkdir -p ~/.ssh && chmod 700 ~/.ssh
	grep -qxF '$(cat "$key")' ~/.ssh/authorized_keys 2>/dev/null || echo '$(cat "$key")' >> ~/.ssh/authorized_keys
	chmod 600 ~/.ssh/authorized_keys
	echo '$password' | sudo -S -p '' sh -c \"echo '$user ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/90-nura-vm && chmod 440 /etc/sudoers.d/90-nura-vm\""

# shellcheck disable=SC2086
[ -n "$distro" ] || distro=$(ssh $opts -o BatchMode=yes "$user@127.0.0.1" '. /etc/os-release; echo $ID')
[ "$distro" = arch ] || distro=nura

# No firewall: postmarketOS' nftables drops incoming connections but SSH (and the ports of
# /etc/nftables.d/), also QEMU's port forwards. Masked, so neither its preset nor an upgrade
# enables it again; stopping it flushes the ruleset. test_vm.sh/qemu_compare.sh setup repeat it
# for older disks.
# shellcheck disable=SC2086
[ "$distro" = arch ] || ssh $opts -o BatchMode=yes "$user@127.0.0.1" "$firewall_off"
# shellcheck disable=SC2086
ssh $opts -o BatchMode=yes "$user@127.0.0.1" "$seq_timer"

if [ "$distro" = arch ]; then
	# shellcheck disable=SC2086
	ssh $opts -o BatchMode=yes "$user@127.0.0.1" "$ws_bind_arch"
else
	# shellcheck disable=SC2086
	ssh $opts -o BatchMode=yes "$user@127.0.0.1" "$ws_bind"
fi

# shellcheck disable=SC2086
ssh $opts -o BatchMode=yes "$user@127.0.0.1" 'sudo -n true' && echo "ready: ssh -p $port $user@127.0.0.1 (key login, passwordless sudo)"
