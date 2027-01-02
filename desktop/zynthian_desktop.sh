#!/bin/bash
#******************************************************************************
# ZYNTHIAN PROJECT: start zynthian on desktop Linux
#
# Desktop counterpart of zynthian.sh: no splash screens, display rotation,
# first-boot handling, wifi or power off. Expects a running JACK server, which
# on current desktops is PipeWire with pipewire-jack.
#
#   zynthian_desktop.sh               run zynthian (first run included: zynthian_firstrun.sh)
#   zynthian_desktop.sh --setup-dirs  only the first run: the user's directories, then exit
#
# Environment: see zynthian_desktop_env.sh for the directories. Also
#   ZYNTHIAN_LOG_LEVEL   10=DEBUG, 20=INFO (default), 30=WARNING, ...
#   ZYNTHIAN_DEBUG=1     same as ZYNTHIAN_LOG_LEVEL=10 plus Python fault handler
#   ZYNTHIAN_FULLSCREEN=1  use the whole screen (kiosk), ignoring DISPLAY_WIDTH/HEIGHT
#   ZYNTHIAN_STOP_TIMEOUT  seconds zynthian gets to stop on TERM/HUP/INT (default 30)
#   ZYNTHIAN_JACK_CLIENT_TIMEOUT  seconds a start waits for the JACK clients of a killed zynthian
#                        (ZynMidiRouter, ...) to go (default 5)
#
# Stopping: TERM, HUP (the kiosk session's end hangs up its terminal) or INT (Ctrl-C) ask
# zynthian to stop (TERM: it saves its state and stops its engines), wait up to
# ZYNTHIAN_STOP_TIMEOUT, then kill what is left of it: its process group (zynthian runs in its
# own) and the processes that carry this launcher's ZYNTHIAN_LAUNCHER_ID in their environment.
# The engines zynthian drives through pexpect (Pure Data, jalv, fluidsynth, ...) run in sessions
# of their own, on their own pty, outside the group; most end on that pty's hangup when zynthian
# is gone, Pure Data doesn't (SIGHUP is its watchdog's nudge). After every exit (a crash too)
# both are killed, so no engine outlives zynthian. A second launcher with the same configuration
# waits until the first one has finished (a lock in ZYNTHIAN_CONFIG_DIR).
#******************************************************************************

source "$(dirname "${BASH_SOURCE[0]}")/zynthian_desktop_env.sh"

# Under zynthian_session.sh (a kiosk's compositor): it stops zynthian through this launcher (TERM)
# before the compositor. First thing: until the signal traps below, TERM ends the launcher at once
# (nothing of zynthian runs yet), not the compositor under a launcher that goes on starting zynthian.
if [ -n "$ZYNTHIAN_SESSION_PIDFILE" ] && [ "$1" != "--setup-dirs" ]; then
	echo $$ >"$ZYNTHIAN_SESSION_PIDFILE"
fi

# zynthian --setup-dirs: only the first run (the user's directories), see zynthian_firstrun.sh
if [ "$1" == "--setup-dirs" ]; then
	exec "$ZYNTHIAN_UI_DIR/desktop/zynthian_firstrun.sh"
fi

if [ -z "$ZYNTHIAN_LIB_DIR" ]; then
	# Source checkout: the venv and the native libraries (a package brings them)
	if [ ! -x "$ZYNTHIAN_VENV_DIR/bin/python3" ]; then
		echo "zynthian is not set up yet, running setup_desktop.sh venv ..."
		"$ZYNTHIAN_UI_DIR/desktop/setup_desktop.sh" venv || exit 1
	fi
	if [ ! -f "$ZYNTHIAN_ZYNCODER_DIR/build/libzyncore.so" ]; then
		"$ZYNTHIAN_UI_DIR/desktop/setup_desktop.sh" build || exit 1
	fi
fi

# The user's configuration and data directories (first run; a lock: webconf or a kiosk's first-run
# service may run it at the same time)
"$ZYNTHIAN_UI_DIR/desktop/zynthian_firstrun.sh" || exit 1

# zynthian's configuration (the user's files): sourced only in subshells (the LV2 scan, each UI
# start in run_zynthian), never in the launcher itself. A variable a config file exported would
# otherwise stay in the launcher's environment after the line is removed, for every later start
# until the session restarts (ZYNTHIAN_UI=tk kept the Tk UI after RESTART_UI). Each start sees the
# session's environment plus exactly the current files.
load_config_env() {
	source "$ZYNTHIAN_CONFIG_DIR/zynthian_envars.sh"
	if [ -n "$ZYNTHIAN_SCRIPT_MIDI_PROFILE" ] && [ -f "$ZYNTHIAN_SCRIPT_MIDI_PROFILE" ]; then
		source "$ZYNTHIAN_SCRIPT_MIDI_PROFILE"
	elif [ -f "$ZYNTHIAN_CONFIG_DIR/midi-profiles/default.sh" ]; then
		source "$ZYNTHIAN_CONFIG_DIR/midi-profiles/default.sh"
	fi
	if [ -f "$ZYNTHIAN_CONFIG_DIR/zynthian_custom_config.sh" ]; then
		source "$ZYNTHIAN_CONFIG_DIR/zynthian_custom_config.sh"
	fi
	# Kiosk: use the whole screen, whatever size the config has
	if [ "$ZYNTHIAN_FULLSCREEN" == "1" ]; then
		unset DISPLAY_WIDTH DISPLAY_HEIGHT
	fi
}

del_last_state() {
	local ss_dpath="$ZYNTHIAN_MY_DATA_DIR/snapshots"
	if [ -f "$ss_dpath/last_state.zss" ]; then
		cp -a "$ss_dpath/last_state.zss" "$ss_dpath/recovery.zss"
		rm -f "$ss_dpath/last_state.zss"
	fi
}

if [ "$ZYNTHIAN_DEBUG" == "1" ]; then
	export ZYNTHIAN_LOG_LEVEL=10
	export PYTHONFAULTHANDLER=1
fi

# zyncoder is imported as a package from the UI directory
if [ ! -e "$ZYNTHIAN_UI_DIR/zyncoder" ]; then
	echo "Missing $ZYNTHIAN_UI_DIR/zyncoder (symlink to $ZYNTHIAN_ZYNCODER_DIR, or the zyncoder package)"
	exit 1
fi

# The venv, if there is one (source checkout); a package uses the system Python, also when a
# source checkout's venv is left in the user's data directory (its Python packages, PySide6
# among them, would stay at the versions of the day it was made)
if [ -z "$ZYNTHIAN_LIB_DIR" ] && [ -f "$ZYNTHIAN_VENV_DIR/bin/activate" ]; then
	source "$ZYNTHIAN_VENV_DIR/bin/activate"
fi

# LV2 plugin cache, generated on first boot on ZynthianOS. Regenerate it after
# installing plugins with: (cd zyngine && python3 zynthian_lv2.py)
if [ ! -f "$ZYNTHIAN_CONFIG_DIR/engine_config.json" ]; then
	echo "Scanning LV2 plugins ($LV2_PATH) ..."
	(load_config_env && cd "$ZYNTHIAN_UI_DIR/zyngine" && python3 ./zynthian_lv2.py)
fi

cd "$ZYNTHIAN_UI_DIR"

stop_timeout=${ZYNTHIAN_STOP_TIMEOUT:-30}
case $stop_timeout in '' | *[!0-9]*) stop_timeout=30 ;; esac

# One launcher per configuration: a new kiosk session starts while the old zynthian may still be
# stopping its engines (their JACK client names would clash). Not inherited by zynthian.
if command -v flock >/dev/null && exec 9>>"$ZYNTHIAN_CONFIG_DIR/.launcher.lock"; then
	if ! flock -n 9; then
		echo "Waiting for the previous zynthian to stop ..."
		flock -w $((stop_timeout + 10)) 9 || echo "The previous zynthian launcher is still running, starting anyway"
	fi
fi

# Every process zynthian starts inherits this (engines: os.environ.copy()), also the ones in
# sessions of their own; unique per launcher, so another launcher's zynthian isn't touched
export ZYNTHIAN_LAUNCHER_ID="$$.${EPOCHREALTIME:-$SECONDS}.$RANDOM"

zpid=
stop_signal=
on_signal() {
	echo "zynthian launcher: $1, stopping zynthian"
	stop_signal=$1
	[ -n "$zpid" ] && kill -TERM "$zpid" 2>/dev/null
}
trap 'on_signal TERM' TERM
trap 'on_signal HUP' HUP
trap 'on_signal INT' INT

# Wait until process $1 (in this shell: a child) is gone, or $1 = -PGID: process group PGID
# is empty, at most $2 seconds
wait_gone() {
	local deadline=$((SECONDS + $2))
	while kill -0 -- "$1" 2>/dev/null && [ $SECONDS -lt "$deadline" ]; do
		sleep 0.2
	done
	! kill -0 -- "$1" 2>/dev/null
}

# The processes left with this launcher's ZYNTHIAN_LAUNCHER_ID: one grep for all of /proc. The
# launcher's own /proc environment is the one it started with (before the export), as its forked
# subshells'. The list is taken before grep and sed start: they carry the variable too.
launcher_pids() {
	local files=(/proc/[0-9]*/environ)
	grep -lsxzF "ZYNTHIAN_LAUNCHER_ID=$ZYNTHIAN_LAUNCHER_ID" "${files[@]}" |
		sed -n 's|^/proc/\([0-9]*\)/environ$|\1|p'
}

# Wait until the processes $1 (a list) are gone, at most $2 seconds
wait_pids_gone() {
	local deadline=$((SECONDS + $2)) left=$1
	while [ -n "$left" ] && [ $SECONDS -lt "$deadline" ]; do
		sleep 0.2
		left=$(for p in $left; do kill -0 "$p" 2>/dev/null && echo "$p"; done)
	done
	[ -z "$left" ]
}

# The UI the configuration asks for (in run_zynthian's subshell, after load_config_env).
# ZYNTHIAN_UI=qt: the Qt Quick UI (docs/qt-port-plan.md) instead of the Tk UI (if this tree has
# it: upstream zynthian-ui hasn't). ZYNTHIAN_DESKTOP_FORCE_UI (qt|tk: zynthian-desktop --ui,
# run_checkout.sh --ui), ZYNTHIAN_DESKTOP_FORCE_QT_THEME (run_checkout.sh --theme) and
# ZYNTHIAN_DESKTOP_FORCE_QT_LAYOUT (--layout) win over the configuration's ZYNTHIAN_UI,
# ZYNTHIAN_QT_THEME and ZYNTHIAN_QT_LAYOUT, which load_config_env just sourced
start_ui() {
	[ -z "$ZYNTHIAN_DESKTOP_FORCE_UI" ] || ZYNTHIAN_UI=$ZYNTHIAN_DESKTOP_FORCE_UI
	[ -z "$ZYNTHIAN_DESKTOP_FORCE_QT_THEME" ] || export ZYNTHIAN_QT_THEME=$ZYNTHIAN_DESKTOP_FORCE_QT_THEME
	[ -z "$ZYNTHIAN_DESKTOP_FORCE_QT_LAYOUT" ] || export ZYNTHIAN_QT_LAYOUT=$ZYNTHIAN_DESKTOP_FORCE_QT_LAYOUT
	if [ "$ZYNTHIAN_UI" == "qt" ] && [ -f ./zynthian_qt_main.py ]; then
		exec python3 ./zynthian_qt_main.py
	fi
	# Tk draws through X11 (XWayland on a Wayland desktop): its OpenGL widgets
	# (pyopengltk) need GLX, PyOpenGL would pick EGL when WAYLAND_DISPLAY is set
	export PYOPENGL_PLATFORM="${PYOPENGL_PLATFORM:-glx}"
	exec python3 ./zynthian_main.py
}

# Run zynthian (a command line, e.g. start_ui, run after load_config_env) in its own process group,
# its engines with it, and wait for it; status: its exit status
run_zynthian() {
	# set -m: the background job gets its own process group. Not the terminal's foreground group
	# any more: the session's hangup reaches the launcher only, which asks zynthian to stop.
	# TTOU/TTIN ignored: terminal calls from the background group (Qt's linuxfb on the VT) must not
	# stop it.
	set -m
	(trap '' TTOU TTIN; exec 9>&-; load_config_env; "$@") &
	zpid=$!
	set +m
	[ -n "$stop_signal" ] && kill -TERM "$zpid" 2>/dev/null
	# wait returns early (> 128) when a trapped signal comes in
	while kill -0 "$zpid" 2>/dev/null && [ -z "$stop_signal" ]; do
		wait "$zpid"
	done
	if [ -n "$stop_signal" ] && ! wait_gone "$zpid" "$stop_timeout"; then
		echo "zynthian didn't stop within ${stop_timeout}s, killing it"
		kill -KILL -- "-$zpid" 2>/dev/null
	fi
	wait "$zpid" 2>/dev/null
	status=$?
	# What is left of the group and of the engines in sessions of their own: engines of a zynthian
	# that crashed or didn't stop in time
	if kill -0 -- "-$zpid" 2>/dev/null; then
		echo "zynthian launcher: stopping what zynthian left behind (process group $zpid)"
		kill -TERM -- "-$zpid" 2>/dev/null
		wait_gone "-$zpid" 5 || kill -KILL -- "-$zpid" 2>/dev/null
	fi
	local left
	left=$(launcher_pids)
	if [ -n "$left" ]; then
		echo "zynthian launcher: stopping the engines zynthian left behind:" $(ps -o comm= -p "${left//$'\n'/,}" 2>/dev/null)
		kill -TERM $left 2>/dev/null
		wait_pids_gone "$left" 5 || kill -KILL $left 2>/dev/null
	fi
	zpid=
}

# The JACK clients zynthian opens under fixed names. A killed zynthian's clients stay listed until
# jackd has noticed that it is gone, and meanwhile the new zynthian can't open them (ZynMidiRouter:
# "conflicts with another running client", exit 202).
zynthian_jack_clients="ZynMidiRouter zynmixer_bus zynmixer_chan"
jack_client_timeout=${ZYNTHIAN_JACK_CLIENT_TIMEOUT:-5}
case $jack_client_timeout in '' | *[!0-9]*) jack_client_timeout=5 ;; esac

# The clients of zynthian_jack_clients that have ports in JACK (none without a server). jack_lsp
# if installed (Arch: jack-example-tools, not jack2), else the jack module zynthian uses.
stale_jack_clients() {
	local run=()
	command -v timeout >/dev/null && run=(timeout 3)
	if command -v jack_lsp >/dev/null; then
		"${run[@]}" jack_lsp 2>/dev/null
	else
		"${run[@]}" python3 -c '
import jack
for port in jack.Client("zynthian_launcher", no_start_server=True).get_ports():
    print(port.name)' 2>/dev/null
	fi | awk -F: -v names="$zynthian_jack_clients" '
		BEGIN { n = split(names, a, " "); for (i = 1; i <= n; i++) want[a[i]] = 1 }
		($1 in want) && !seen[$1]++ { print $1 }'
}

# Wait until none of zynthian_jack_clients is registered, at most $1 seconds
wait_jack_clients_gone() {
	local deadline=$((SECONDS + $1)) stale
	stale=$(stale_jack_clients)
	[ -z "$stale" ] && return 0
	echo "zynthian launcher: waiting until JACK drops the clients of the last zynthian:" $stale
	while [ -n "$stale" ] && [ -z "$stop_signal" ] && [ $SECONDS -lt "$deadline" ]; do
		sleep 0.2
		stale=$(stale_jack_clients)
	done
	[ -z "$stale" ] || echo "zynthian launcher: JACK clients still registered after ${1}s, starting anyway:" $stale
}

error_counter=0
while [ -z "$stop_signal" ]; do
	wait_jack_clients_gone "$jack_client_timeout"
	[ -n "$stop_signal" ] && break
	run_zynthian start_ui
	echo "zynthian exit status: $status"
	[ -n "$stop_signal" ] && break

	case $status in
		0|101)
			# Power off / exit
			break
			;;
		100|102)
			# Reboot / restart UI => restart UI
			error_counter=0
			sleep 1
			;;
		*)
			# Error; 1 => the last state may be the cause, keep it as recovery.zss. 204: zynthian
			# couldn't start before reading it (START_FAILED_EXIT_CODE, zynthian_qt_main.py: a broken
			# installation, e.g. zynthian-ui newer than its native libraries), the state stays.
			error_counter=$((error_counter + 1))
			[ $status -eq 1 ] && del_last_state
			[ $status -eq 204 ] && echo "zynthian can't start: its installation looks broken" \
				"(a native library, symbol or module missing; the log above); the last state is kept"
			if [ $error_counter -ge 3 ]; then
				echo "zynthian failed $error_counter times, giving up"
				exit $status
			fi
			sleep 3
			;;
	esac
done
