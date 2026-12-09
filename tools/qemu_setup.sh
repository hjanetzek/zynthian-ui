#!/bin/sh
# One-time setup of a running QEMU VM (tools/run_qemu.sh) for scripted use (agents, tests): installs
# this user's SSH public key for the VM's user, and passwordless sudo for that user in the VM, using
# the image's password once. Then ssh/scp work with BatchMode (the other tools with -V). And lets
# the Qt UI's websocket listen on every address of the VM (ZYNTHIAN_UI_WS_BIND=0.0.0.0), so the host
# reaches it through run_qemu.sh's forward (-S; docs/qemu-testing.md); on Nura it also turns the
# image's firewall off (nftables, masked; the Arch image has none). Only the VM: devices and
# packages keep theirs.
#
#   tools/qemu_setup.sh [--distro arch|nura] [-p PORT] [-u USER] [-k PUBKEY] [-w PASSWORD]
#
#   --distro D   the image's distro: arch (run_qemu.sh's default image) or nura. Default: what the
#                VM's /etc/os-release says (ID=arch: arch, else nura)
#   -p PORT      the VM's SSH port on this machine (default 2222, as run-qemu.sh)
#   -u USER      the VM's user (default user)
#   -k PUBKEY    public key to install (default the first of ~/.ssh/id_ed25519.pub, id_rsa.pub)
#   -w PASSWORD  the user's password in the image (default: raspberry, then 147147: images built
#                since 2026-11-17 have raspberry, older ones 147147; NURA_IMAGE_PASSWORD in CI)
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

usage() { sed -n '2,/^set -eu/{/^set -eu/d;s/^# \{0,1\}//;p}' "$0"; exit "${1:-0}"; }
port=2222 user=user key= password= distro=
while getopts p:u:k:w:h-: opt; do
	case $opt in
		p) port=$OPTARG ;;
		u) user=$OPTARG ;;
		k) key=$OPTARG ;;
		w) password=$OPTARG ;;
		h) usage ;;
		-)
			case $OPTARG in
				distro=*) distro=${OPTARG#distro=} ;;
				distro)
					eval "distro=\${$OPTIND:-}"
					OPTIND=$((OPTIND + 1))
					;;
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
if [ -z "$key" ]; then
	for k in "$HOME/.ssh/id_ed25519.pub" "$HOME/.ssh/id_rsa.pub"; do
		[ -f "$k" ] && { key=$k; break; }
	done
fi
[ -f "$key" ] || { echo "no SSH public key (-k)" >&2; exit 1; }

# The VM's host key changes with every fresh disk: don't record it
opts="-p $port -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"

# The password for ssh through SSH_ASKPASS (OpenSSH 8.4+), no terminal needed; without -w the
# images' passwords in turn (raspberry: nura-builds images since 2026-11-17; 147147 before)
askpass=$(mktemp)
trap 'rm -f "$askpass"' EXIT
chmod 700 "$askpass"
set_askpass() { printf '#!/bin/sh\necho %s\n' "'$1'" > "$askpass"; }
# shellcheck disable=SC2015 # (set -- never fails)
[ -n "$password" ] && set -- "$password" || set -- raspberry 147147

echo "waiting for the VM's SSH on port $port"
i=0 password=
while [ -z "$password" ]; do
	for pw in "$@"; do
		set_askpass "$pw"
		# shellcheck disable=SC2086 # $opts: several options
		if SSH_ASKPASS=$askpass SSH_ASKPASS_REQUIRE=force DISPLAY=${DISPLAY:-:0} \
			ssh $opts -o ConnectTimeout=5 -o NumberOfPasswordPrompts=1 "$user@127.0.0.1" true 2>/dev/null; then
			password=$pw
			break
		fi
	done
	[ -n "$password" ] && break
	i=$((i + 1))
	[ $i -lt 60 ] || { echo "no SSH login on port $port (is the VM running? the password right? tried: $*)" >&2; exit 1; }
	sleep 5
done

# shellcheck disable=SC2086 # $opts: several options
SSH_ASKPASS=$askpass SSH_ASKPASS_REQUIRE=force DISPLAY=${DISPLAY:-:0} ssh $opts "$user@127.0.0.1" \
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
