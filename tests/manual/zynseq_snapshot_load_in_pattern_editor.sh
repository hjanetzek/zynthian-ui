#!/bin/sh
# zynseq_snapshot_load_in_pattern_editor.sh - load snapshots by MIDI program
# change while the pattern editor is shown, and count how often zynthian
# crashes or ends up with corrupted sequencer data.
#
# It reproduces two zynseq bugs that show up together in this scenario:
#   - reset()/setState() deleted every pattern but kept the selected one
#     (g_pPattern): the still shown pattern editor then reads and writes freed
#     memory (segfaults in getEventDataAt / Pattern::getEventAt, "free():
#     invalid pointer", "double free or corruption"; the UI restarts).
#   - getState()/getPatternState() share one result buffer: the snapshot load
#     (MIDI thread) and the UI's sequencer refresh may free it under each
#     other ("ERROR: Invalid snapshot" on the screen, UnicodeDecodeError in
#     the log; the UI stays stuck there).
# A manual test: it drives the running UI, it is not part of the pytest suite.
#
# Prerequisites
#   - Run it ON the zynthian, as root, while zynthian runs:
#       scp zynseq_snapshot_load_in_pattern_editor.sh root@zynthian.local:
#       ssh root@zynthian.local sh zynseq_snapshot_load_in_pattern_editor.sh [ROUNDS]
#     ROUNDS defaults to 10; one round takes about a minute.
#   - webconf > MIDI options: Master MIDI channel = 16 (the script checks it).
#   - oscsend (liblo-tools) and the factory snapshots 003-FluidR3 GM and
#     004-Mistic Arp in /zynthian/zynthian-my-data/snapshots/000-Factory.
#
# What it changes (and cleans up)
#   - It creates the snapshot bank 119-repro619 with copies of the two factory
#     snapshots and removes it again when it ends (also on Ctrl-C). Each round
#     selects that bank with a bank change (CC 0 = 119) on the master channel,
#     so program changes load from it, also after zynthian restarted.
#   - It loads snapshots, so the current state of zynthian is replaced: save
#     yours first.
#   - After a failed round it restarts zynthian (systemctl) and goes on.
#
# What one round does (as a user would do it by hand)
#   - bank change 119, program change 4 on the master channel: 004-Mistic Arp
#   - opens the pattern editor of the first pad and taps two notes
#   - program change 3 on the master channel: 003-FluidR3 GM is loaded while
#     the pattern editor stays shown; taps notes again; three times
#   - checks whether zynthian crashed (its process was restarted) or logged
#     one of the errors above
#
# All actions are sent to the UI as CUIAs over OSC (port 1370), like the keys,
# buttons and MIDI controllers of a zynthian send them.
#
# Reading the result
#   Each round prints "ok", "CRASH (zynthian restarted)" or "FAILED
#   (corrupted memory, zynthian is stuck)" with the matching log lines. The
#   last lines give the failed rounds and the new libzynseq segfaults in the
#   kernel log. With both bugs fixed every round is "ok"; with neither, most
#   rounds crash.

ROUNDS=${1:-10}
OSC=osc.udp://127.0.0.1:1370
SNAPSHOTS=/zynthian/zynthian-my-data/snapshots
BANK=$SNAPSHOTS/119-repro619

cuia() {
	# cuia NAME [INT...]: send one UI action
	name=$1
	shift
	if [ $# -gt 0 ]; then
		types=$(printf 'i%.0s' "$@")
		oscsend "$OSC" "/cuia/$name" "$types" "$@"
	else
		oscsend "$OSC" "/cuia/$name"
	fi
	sleep 0.4
}

service() {
	# the UI's systemd service: zynthian.service on a device, virtual_zynthian.service in a VM
	for s in zynthian virtual_zynthian; do
		systemctl is-active -q "$s" && { echo "$s"; return; }
	done
	echo zynthian
}

errors_since() {
	# errors in zynthian's log since time $1 that come from the corrupted memory
	journalctl -u "$(service)" --since "$1" --no-pager 2>/dev/null |
		grep -E 'Invalid snapshot|UnicodeDecodeError|invalid pointer|double free|corrupted|SEGV|status=134'
}

ui_pid() {
	pgrep -f 'python3 .*zynthian_main\.py' | head -n 1
}

wait_for_ui() {
	# wait (up to 3 minutes) until zynthian runs again, then give it time to start
	i=0
	while [ -z "$(ui_pid)" ] && [ $i -lt 180 ]; do
		sleep 1
		i=$((i + 1))
	done
	sleep 15
}

tap_notes() {
	cuia SELECT_ACTION
	cuia ARROW_RIGHT
	cuia SELECT_ACTION
	cuia ARROW_DOWN
	cuia SELECT_ACTION
}

# Checks
command -v oscsend >/dev/null || { echo "oscsend is missing (apt install liblo-tools)"; exit 1; }
[ -n "$(ui_pid)" ] || { echo "zynthian isn't running"; exit 1; }
master=$(sed -n 's/^export ZYNTHIAN_MIDI_MASTER_CHANNEL="*\([0-9]*\)"*/\1/p' \
	/zynthian/config/midi-profiles/default.sh 2>/dev/null)
if [ "$master" != 16 ]; then
	echo "The master MIDI channel is '${master:-off}', not 16: set it in webconf > MIDI options first."
	exit 1
fi

mkdir -p "$BANK"
cp "$SNAPSHOTS/000-Factory/003-FluidR3 GM.zss" "$SNAPSHOTS/000-Factory/004-Mistic Arp.zss" "$BANK/" ||
	{ echo "the factory snapshots 003/004 are missing in $SNAPSHOTS/000-Factory"; exit 1; }
trap 'rm -rf "$BANK"' EXIT
trap 'exit 130' INT TERM

echo "zynthian-ui: $(git -C /zynthian/zynthian-ui log -1 --format='%h %s' 2>/dev/null)"
echo "$ROUNDS rounds; watch the screen, or wait for the result."

segv_before=$(dmesg 2>/dev/null | grep -ci 'segfault.*libzynseq')
crashes=0
round=1
while [ $round -le "$ROUNDS" ]; do
	pid=$(ui_pid)
	start=$(date '+%Y-%m-%d %H:%M:%S')
	cuia ZYN_CC 15 0 119              # bank change on the master channel: our bank
	cuia PROGRAM_CHANGE 4 15          # load 004-Mistic Arp
	sleep 10
	cuia SCREEN_ZYNPAD
	cuia ARROW_LEFT
	cuia ARROW_LEFT
	cuia SCREEN_PATTERN_EDITOR        # pattern editor of the first pad
	tap_notes
	for _ in 1 2 3; do
		cuia PROGRAM_CHANGE 3 15      # load 003-FluidR3 GM, the editor stays open
		sleep 10
		tap_notes
	done
	sleep 3
	errors=$(errors_since "$start")
	if [ "$(ui_pid)" != "$pid" ]; then
		crashes=$((crashes + 1))
		echo "round $round: CRASH (zynthian restarted)"
		[ -z "$errors" ] || echo "$errors" | sed 's/^/    /' | tail -n 3
		wait_for_ui
	elif [ -n "$errors" ]; then
		crashes=$((crashes + 1))
		echo "round $round: FAILED (corrupted memory, zynthian is stuck):"
		echo "$errors" | sed 's/^/    /' | tail -n 3
		echo "    restarting zynthian"
		systemctl restart "$(service)"
		wait_for_ui
	else
		echo "round $round: ok"
	fi
	round=$((round + 1))
done

echo
echo "Result: $crashes failed rounds (crash or corrupted memory) in $ROUNDS rounds."
echo "New segfaults in the kernel log:"
dmesg 2>/dev/null | grep -i 'segfault.*libzynseq' | tail -n +$((segv_before + 1))
