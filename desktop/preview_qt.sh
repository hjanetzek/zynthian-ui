#!/bin/sh
usage_text='Run this checkout'"'"'s Qt UI headless (desktop/run_checkout.sh --headless: the installed packages'"'"'
runtime, else a source setup), take screenshots, send CUIAs, and stop it again.

Usage: preview_qt.sh [-o FILE] [-w SECONDS] [-r WxH@SCALE] [-t THEME] [-l LAYOUT] [-s CUIA]... [-k] [-- RUN_CHECKOUT_ARG...]

  -o FILE        screenshot (PNG; default /tmp/zynthian-qt.png)
  -w SECONDS     wait before the first screenshot (default 20: snapshot loading)
  -r WxH@SCALE   the headless output (default 1920x1200@1.5: the Duet kiosk, 1280x800 logical
                 pixels; PREVIEW_SCALE overrides the scale)
  -t THEME       Qt theme (ZYNTHIAN_QT_THEME)
  -l LAYOUT      Qt layout mode: keypad, daw (ZYNTHIAN_QT_LAYOUT)
  -s CUIA        after the first screenshot, send this CUIA (e.g. "screen_mixer", "show_screen
                 main_menu": name, then its arguments) over the UI websocket (tools/zynctl.sh; OSC
                 with oscsend when the websocket is not up), wait 2 s, take another screenshot
                 (FILE-1.png, ...)
  -k             keep it running afterwards (WAYLAND_DISPLAY printed; stop with Ctrl+C)
  -- ARGS        more options for desktop/run_checkout.sh, e.g. -- --native checkout

Output of zynthian goes to /tmp/zynthian-qt.log. Needs labwc, grim, wlr-randr, and uv (zynctl.sh)
or oscsend. It refuses to start while another zynthian runs (run_checkout.sh). docs/desktop.md.'
set -eu

out=/tmp/zynthian-qt.png
wait=20
keep=
cuias=
res=1920x1200@${PREVIEW_SCALE:-1.5}
theme=
layout=
while getopts "o:w:r:t:l:s:kh" opt; do
	case $opt in
		o) out=$OPTARG ;;
		w) wait=$OPTARG ;;
		r) res=$OPTARG ;;
		t) theme=$OPTARG ;;
		l) layout=$OPTARG ;;
		s) cuias="$cuias
$OPTARG" ;;
		k) keep=1 ;;
		h) echo "$usage_text"; exit 0 ;;
		*) echo "$usage_text" >&2; exit 1 ;;
	esac
done
shift $((OPTIND - 1))
[ "${1:-}" != -- ] || shift
here=$(cd "$(dirname "$0")" && pwd)
log=/tmp/zynthian-qt.log
for cmd in labwc grim wlr-randr; do
	command -v $cmd >/dev/null || { echo "preview_qt.sh: needs $cmd" >&2; exit 1; }
done

tmp=$(mktemp -d)
run_pid=
cleanup() {
	# run_checkout.sh asks zynthian's launcher to stop (zynthian saves its state and stops its
	# engines), waits for it, then stops the headless labwc
	if [ -n "$run_pid" ] && kill -0 "$run_pid" 2>/dev/null; then
		kill -TERM "$run_pid" 2>/dev/null || true
		i=0
		while kill -0 "$run_pid" 2>/dev/null && [ $i -lt 600 ]; do sleep 0.1; i=$((i + 1)); done
	fi
	rm -rf "$tmp"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

set -- --headless="$res" --headless-dir "$tmp" ${theme:+--theme "$theme"} ${layout:+--layout "$layout"} "$@"
ZYNTHIAN_QT_TIMING=1 "$here/run_checkout.sh" "$@" >"$log" 2>&1 &
run_pid=$!
i=0
while [ ! -S "$tmp/wayland-0" ] || ! grep -q '^headless: ' "$log"; do
	if ! kill -0 "$run_pid" 2>/dev/null || [ $i -ge 150 ]; then
		cat "$log" >&2
		echo "preview_qt.sh: run_checkout.sh did not start" >&2
		exit 1
	fi
	sleep 0.1
	i=$((i + 1))
done
export WAYLAND_DISPLAY="$tmp/wayland-0"

shot() {
	grim "$1"
	echo "$1"
}
# CUIA "name arg..." over the websocket (port 8370, as zynctl's NAME:arg,...); OSC (port 1370) if
# the websocket isn't up or there's no uv
send_cuia() {
	name=${1%% *}
	args=
	[ "$name" = "$1" ] || args=${1#* }
	if command -v uv >/dev/null && ss -Hlnt 'sport = :8370' 2>/dev/null | grep -q .; then
		step=$(echo "$name" | tr '[:lower:]' '[:upper:]')
		[ -z "$args" ] || step="$step:$(echo "$args" | tr ' ' ',')"
		if r=$(ZYNTHIAN_UI_DIR=$(dirname "$here") "$here/../tools/zynctl.sh" --host localhost --port 8370 --settle 500 "$step"); then
			echo "$r" | sed -n 1p
			return 0
		fi
		echo "preview_qt.sh: the websocket failed, sending $name over OSC" >&2
	fi
	command -v oscsend >/dev/null || { echo "preview_qt.sh: no websocket and no oscsend: $1 not sent" >&2; return 1; }
	if [ -n "$args" ]; then
		# shellcheck disable=SC2086 # args: one OSC string argument per word
		oscsend localhost 1370 "/cuia/$name" "$(printf 's%.0s' $args)" $args
	else
		oscsend localhost 1370 "/cuia/$name"
	fi
}

sleep "$wait"
kill -0 "$run_pid" 2>/dev/null || { tail -20 "$log" >&2; echo "zynthian exited" >&2; exit 1; }
shot "$out"
n=0
printf '%s\n' "$cuias" | while IFS= read -r cuia; do
	[ -n "$cuia" ] || continue
	n=$((n + 1))
	send_cuia "$cuia" || true
	sleep 2
	shot "${out%.png}-$n.png"
done

if [ -n "$keep" ]; then
	echo "running: WAYLAND_DISPLAY=$WAYLAND_DISPLAY (Ctrl+C to stop)"
	wait "$run_pid" || true
fi
