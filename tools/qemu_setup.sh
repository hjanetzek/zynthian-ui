#!/bin/sh
# One-time setup of a running QEMU VM (tools/run_qemu.sh) for scripted use (agents, tests): installs
# this user's SSH public key for the VM's user, and passwordless sudo for that user in the VM, using
# the image's password once. Then ssh/scp work with BatchMode (the other tools with -V). And turns
# the image's firewall off (nftables, masked): the host reaches every forwarded port, e.g. the Qt
# UI's websocket (docs/qemu-testing.md). Only the VM: devices and packages keep theirs.
#
#   tools/qemu_setup.sh [-p PORT] [-u USER] [-k PUBKEY] [-w PASSWORD]
#
#   -p PORT      the VM's SSH port on this machine (default 2222, as run-qemu.sh)
#   -u USER      the VM's user (default user)
#   -k PUBKEY    public key to install (default the first of ~/.ssh/id_ed25519.pub, id_rsa.pub)
#   -w PASSWORD  the user's password in the image (default 147147, NURA_IMAGE_PASSWORD in CI)
#
# Run it again after run-qemu.sh -r / -u (a fresh disk).
set -eu

# (the same line in test_vm.sh and qemu_compare.sh setup)
firewall_off='sudo systemctl disable -q --now nftables 2>/dev/null; sudo systemctl mask -q nftables && sudo nft flush ruleset'
# (the same line in test_vm.sh, qemu_compare.sh and zynwidgets' qt_vm.sh setup) The ALSA sequencer's
# queues on the 1 ms system timer instead of the HR timer (160 us): PipeWire's MIDI bridge keeps a
# queue running, and in a VM every HR timer tick is a VM exit, a host CPU at 100 % (docs/qemu-testing.md)
seq_timer='f=/etc/modprobe.d/snd-seq-timer.conf; if ! grep -qs "seq_default_timer_device=0" $f; then
	printf "%s\n" "# tools/qemu_setup.sh: ALSA sequencer queues on the 1 ms system timer, not the HR timer (VM exits)" "options snd-seq seq_default_timer_device=0" | sudo tee $f >/dev/null
	echo 0 | sudo tee /sys/module/snd_seq/parameters/seq_default_timer_device >/dev/null 2>&1
	if systemctl is-active -q tinydm; then systemctl --user restart pipewire 2>/dev/null; sudo systemctl restart tinydm; fi
fi; true'

usage() { sed -n '2,/^set -eu/{/^set -eu/d;s/^# \{0,1\}//;p}' "$0"; exit "${1:-0}"; }
port=2222 user=user key= password=147147
while getopts p:u:k:w:h opt; do
	case $opt in
		p) port=$OPTARG ;;
		u) user=$OPTARG ;;
		k) key=$OPTARG ;;
		w) password=$OPTARG ;;
		h) usage ;;
		*) usage 1 ;;
	esac
done
if [ -z "$key" ]; then
	for k in "$HOME/.ssh/id_ed25519.pub" "$HOME/.ssh/id_rsa.pub"; do
		[ -f "$k" ] && { key=$k; break; }
	done
fi
[ -f "$key" ] || { echo "no SSH public key (-k)" >&2; exit 1; }

# The VM's host key changes with every fresh disk: don't record it
opts="-p $port -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR"

# The password for ssh through SSH_ASKPASS (OpenSSH 8.4+), no terminal needed
askpass=$(mktemp)
trap 'rm -f "$askpass"' EXIT
printf '#!/bin/sh\necho %s\n' "'$password'" > "$askpass"
chmod 700 "$askpass"

echo "waiting for the VM's SSH on port $port"
i=0
until SSH_ASKPASS=$askpass SSH_ASKPASS_REQUIRE=force DISPLAY=${DISPLAY:-:0} \
	ssh $opts -o ConnectTimeout=5 -o NumberOfPasswordPrompts=1 "$user@127.0.0.1" true 2>/dev/null; do
	i=$((i + 1))
	[ $i -lt 60 ] || { echo "no SSH login on port $port (is the VM running? the password right?)" >&2; exit 1; }
	sleep 5
done

# shellcheck disable=SC2086 # $opts: several options
SSH_ASKPASS=$askpass SSH_ASKPASS_REQUIRE=force DISPLAY=${DISPLAY:-:0} ssh $opts "$user@127.0.0.1" \
	"set -e
	mkdir -p ~/.ssh && chmod 700 ~/.ssh
	grep -qxF '$(cat "$key")' ~/.ssh/authorized_keys 2>/dev/null || echo '$(cat "$key")' >> ~/.ssh/authorized_keys
	chmod 600 ~/.ssh/authorized_keys
	echo '$password' | sudo -S -p '' sh -c \"echo '$user ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/90-nura-vm && chmod 440 /etc/sudoers.d/90-nura-vm\""

# No firewall: postmarketOS' nftables drops incoming connections but SSH (and the ports of
# /etc/nftables.d/), also QEMU's port forwards. Masked, so neither its preset nor an upgrade
# enables it again; stopping it flushes the ruleset. test_vm.sh/qemu_compare.sh setup repeat it
# for older disks.
# shellcheck disable=SC2086
ssh $opts -o BatchMode=yes "$user@127.0.0.1" "$firewall_off"
# shellcheck disable=SC2086
ssh $opts -o BatchMode=yes "$user@127.0.0.1" "$seq_timer"

# shellcheck disable=SC2086
ssh $opts -o BatchMode=yes "$user@127.0.0.1" 'sudo -n true' && echo "ready: ssh -p $port $user@127.0.0.1 (key login, passwordless sudo)"
