#!/bin/bash
#******************************************************************************
# ZYNTHIAN PROJECT: a kiosk session's compositor, stopped after zynthian
#
#   zynthian_session.sh COMPOSITOR [ARG...]   e.g. zynthian_session.sh cage -d -s -- CLIENT
#
# A display manager ends its session by signalling the session's process: greetd sends it SIGTERM
# and exits, then the VT hangs up (SIGHUP to its foreground process group). Signalled directly,
# the compositor (cage) quits at once and drops its clients, and Qt's Wayland client ends the UI
# at the broken connection with _exit(-1) (qtbase's QWaylandDisplay::checkWaylandError, no
# handler: exit status 255), before zynthian has saved its last state or stopped its engines
# (2027-01-02, the Duet: "The Wayland connection broke", "zynthian exit status: 255", then
# "Recover unsaved session?" at the next start).
#
# This script is the session's process instead: the compositor runs in a process group of its
# own (the VT's hangup doesn't reach it), and on TERM, HUP or INT this script sends TERM to the
# zynthian launcher (zynthian_desktop.sh writes its PID to ZYNTHIAN_SESSION_PIDFILE), which stops
# zynthian as usual (its state saved, exit status 101); the compositor ends by itself when its
# client, the launcher, has ended. Without a launcher yet (the session's setup still running) the
# compositor's client gets TERM (the compositor itself if it has none: a compositor stopped under
# a living client waited for it, and the launcher went on starting zynthian without a display).
# A compositor still there after ZYNTHIAN_SESSION_STOP_TIMEOUT seconds (default: the launcher's
# ZYNTHIAN_STOP_TIMEOUT + 20: its own wait and its cleanup) gets TERM, 5 s later KILL.
# Exit status: the compositor's.
#
# In the signal handler only builtins: the VT's hangup, right after greetd's TERM, reaches this
# script's process group and a command it runs meanwhile (a $(cat PIDFILE) ended with status 129,
# the PID read as empty, the compositor stopped first: status 255 again).
#******************************************************************************

[ $# -gt 0 ] || { echo "usage: zynthian_session.sh COMPOSITOR [ARG...]" >&2; exit 2; }

stop_timeout=${ZYNTHIAN_STOP_TIMEOUT:-30}
case $stop_timeout in '' | *[!0-9]*) stop_timeout=30 ;; esac
session_timeout=${ZYNTHIAN_SESSION_STOP_TIMEOUT:-$((stop_timeout + 20))}
case $session_timeout in '' | *[!0-9]*) session_timeout=$((stop_timeout + 20)) ;; esac

pidfile=$(mktemp "${XDG_RUNTIME_DIR:-/tmp}/zynthian-session.XXXXXX") || exit 1
export ZYNTHIAN_SESSION_PIDFILE=$pidfile

comp=
stopping=
on_signal() {
	[ -z "$stopping" ] || return 0
	stopping=$1
	local pid='' client=''
	read -r pid <"$pidfile" 2>/dev/null
	if [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null; then
		echo "zynthian session: $1, stopping zynthian (launcher $pid) before the compositor"
		return 0
	fi
	[ -n "$comp" ] || return 0
	read -r client <"/proc/$comp/task/$comp/children" 2>/dev/null
	# shellcheck disable=SC2086  # a list of PIDs
	if [ -n "$client" ] && kill -TERM $client 2>/dev/null; then
		echo "zynthian session: $1, no zynthian launcher yet, stopping the compositor's client ($client)"
	else
		echo "zynthian session: $1, no zynthian launcher yet, stopping the compositor"
		kill -TERM "$comp" 2>/dev/null
	fi
}
trap 'on_signal TERM' TERM
trap 'on_signal HUP' HUP
trap 'on_signal INT' INT

# Wait until process $1 (a child) is gone, at most $2 seconds
wait_gone() {
	local deadline=$((SECONDS + $2))
	while kill -0 "$1" 2>/dev/null && [ $SECONDS -lt "$deadline" ]; do
		sleep 0.2
	done
	! kill -0 "$1" 2>/dev/null
}

# set -m: the compositor in a process group of its own, outside the VT's foreground group. TTOU/TTIN
# ignored: a terminal call from the background group must not stop it (as the launcher's zynthian).
set -m
(trap '' TTOU TTIN; exec "$@") &
comp=$!
set +m
# a signal before $comp was set
[ -z "$stopping" ] || [ -s "$pidfile" ] || kill -TERM "$comp" 2>/dev/null

# wait returns early (> 128) when a trapped signal comes in
while kill -0 "$comp" 2>/dev/null && [ -z "$stopping" ]; do
	wait "$comp"
done
if [ -n "$stopping" ] && ! wait_gone "$comp" "$session_timeout"; then
	echo "zynthian session: the compositor is still running after ${session_timeout}s, stopping it"
	kill -TERM "$comp" 2>/dev/null
	wait_gone "$comp" 5 || kill -KILL "$comp" 2>/dev/null
fi
wait "$comp" 2>/dev/null
status=$?
rm -f "$pidfile"
exit $status
