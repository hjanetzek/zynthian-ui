#!/bin/bash
usage_text='Run zynthian from this zynthian-ui checkout: its Python (zynthian_qt_main.py, zyngine, zyngui,
zynqt, ...) on the installed packages'"'"' runtime, in a window of the desktop or headless.

Usage: desktop/run_checkout.sh [OPTION]... [-- LAUNCHER_ARG...]

Runtime:
  --runtime package   (default when zynthian-ui is installed: /usr/lib/zynthian, /usr/share/zynthian)
                      native libraries, jalv, Python modules, zynthian-data/-help/-sys from the
                      packages, only the zynthian-ui code from this checkout
  --runtime source    the checkouts next to this one and setup_desktop.sh'"'"'s venv and builds
                      (default when there are no packages; run desktop/setup_desktop.sh first)
  --native package    (default) the packaged native libraries (libzyncore, libzynseq, ...)
  --native checkout   the libraries this checkout built (zynlibs/*/build, zyncoder/build) where
                      they exist, the packaged ones for the rest (with --runtime package)
  --widgets checkout  the uniwidgets checkout next to this one (../uniwidgets or ../zynwidgets) for
                      the plugin widgets (default when there is one)
  --widgets package   the installed uniwidgets package
  Both runtimes use your configuration (~/.config/zynthian) and data (~/.local/share/zynthian/
  my-data), as the packaged zynthian does. A check at start warns when the checkout calls native
  functions the libraries lack (desktop/native_check.py).

Window (the default: a normal window of your Wayland/X11 desktop, like zynthian-desktop-qt):
  --size WxH          window size (default 960x600); "kiosk" = 1280x800, the Duet'"'"'s logical size
  --fullscreen        full screen, no decorations (the kiosk)
  --theme NAME        Qt theme, whatever the configuration says (e.g. tk, v4; default: the one
                      chosen in Admin > Theme, ZYNTHIAN_QT_THEME in zynthian_envars.sh)
  --layout NAME       Qt layout mode (keypad, daw), whatever the configuration says (default: the
                      one chosen in Admin > Layout, ZYNTHIAN_QT_LAYOUT; docs/qt-layout-modes.md)
  --ui qt|tk          the UI, whatever the configuration says (default qt)
  --headless[=WxH@S]  no window: a headless labwc with that output (default 1920x1200@1.5, the
                      Duet: 1280x800 logical), full screen; WAYLAND_DISPLAY is printed (screenshots:
                      WAYLAND_DISPLAY=<it> grim FILE). desktop/preview_qt.sh builds on this.
  --headless-dir DIR  the headless labwc'"'"'s runtime directory (default: a new temporary one)

ZYNTHIAN_PACKAGE_PREFIX: where the packages are (default /usr). It refuses to start while another zynthian runs (OSC port 1370 or websocket 8370 in use). Stop it
with Ctrl+C (zynthian saves its state and stops its engines). docs/desktop.md.'
set -u

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ui_dir=$(dirname "$here")
# the packages' prefix: /usr (Arch, Nura), or desktop/install.sh's PREFIX (e.g. /usr/local)
prefix=${ZYNTHIAN_PACKAGE_PREFIX:-/usr}
pkg_dir=$prefix/share/zynthian
pkg_lib=$prefix/lib/zynthian

runtime=
native=package
widgets=
size=
fullscreen=
theme=
layout=
ui=qt
headless=
headless_dir=
# need_val "$@": the option's value, --opt=VALUE or the next argument (shift_extra=1)
need_val() {
	if [ -z "$val" ]; then
		[ $# -ge 2 ] || { echo "run_checkout.sh: $opt needs a value" >&2; exit 2; }
		val=$2
		shift_extra=1
	fi
}
while [ $# -gt 0 ]; do
	opt=$1
	val=
	shift_extra=0
	case $opt in
		--*=*) val=${opt#*=}; opt=${opt%%=*} ;;
	esac
	case $opt in
		--runtime) need_val "$@"; runtime=$val ;;
		--native) need_val "$@"; native=$val ;;
		--widgets) need_val "$@"; widgets=$val ;;
		--size) need_val "$@"; size=$val ;;
		--fullscreen) fullscreen=1 ;;
		--theme) need_val "$@"; theme=$val ;;
		--layout) need_val "$@"; layout=$val ;;
		--ui) need_val "$@"; ui=$val ;;
		--headless) headless=${val:-1920x1200@1.5} ;;
		--headless-dir) need_val "$@"; headless_dir=$val ;;
		-h | --help) echo "$usage_text"; exit 0 ;;
		--) shift; break ;;
		*) echo "$usage_text" >&2; exit 2 ;;
	esac
	shift $((1 + shift_extra))
done
case $native in package | checkout) ;; *) echo "run_checkout.sh: --native package|checkout" >&2; exit 2 ;; esac
case $ui in qt | tk) ;; *) echo "run_checkout.sh: --ui qt|tk" >&2; exit 2 ;; esac
case $widgets in "" | package | checkout) ;; *) echo "run_checkout.sh: --widgets package|checkout" >&2; exit 2 ;; esac
[ "$size" != kiosk ] || size=1280x800
case $size in "" | [0-9]*x[0-9]*) ;; *) echo "run_checkout.sh: --size WxH or kiosk" >&2; exit 2 ;; esac
if [ -n "$headless" ] && ! [[ $headless =~ ^[0-9]+x[0-9]+(@[0-9.]+)?$ ]]; then
	echo "run_checkout.sh: --headless=WxH@SCALE, e.g. 1920x1200@1.5" >&2
	exit 2
fi

# The runtime: the packages if installed, else a source setup (setup_desktop.sh)
pkg_ok() { [ -f "$pkg_lib/libzyncore.so" ] && [ -d "$pkg_dir/zynthian-sys" ] && [ -d "$pkg_dir/zynthian-data" ]; }
src_dir=$(dirname "$ui_dir")
venv=${ZYNTHIAN_VENV_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/zynthian/venv}
src_missing() {
	local m=
	[ -x "$venv/bin/python3" ] || m="$m the venv ($venv);"
	[ -f "$ui_dir/zyncoder/build/libzyncore.so" ] || m="$m zyncore's build ($ui_dir/zyncoder/build);"
	[ -d "$src_dir/zynthian-sys" ] && [ -d "$src_dir/zynthian-data" ] || m="$m zynthian-sys/zynthian-data checkouts in $src_dir;"
	printf %s "$m"
}
if [ -z "$runtime" ]; then
	if pkg_ok; then
		runtime=package
	elif [ -z "$(src_missing)" ]; then
		runtime=source
	else
		cat >&2 <<-EOF
		run_checkout.sh: nothing to run this checkout on:
		  - no zynthian packages ($pkg_lib/libzyncore.so, $pkg_dir/zynthian-sys, $pkg_dir/zynthian-data):
		    install zynthian-ui (Arch: arch-builds; Nura: apk add zynthian-ui), or
		  - no source setup, missing:$(src_missing)
		    run desktop/setup_desktop.sh (docs/desktop.md, "Source mode")
		EOF
		exit 1
	fi
fi
case $runtime in
	package)
		pkg_ok || { echo "run_checkout.sh: --runtime package, but zynthian-ui isn't installed ($pkg_lib, $pkg_dir)" >&2; exit 1; }
		;;
	source)
		m=$(src_missing)
		[ -z "$m" ] || { echo "run_checkout.sh: --runtime source: missing$m run desktop/setup_desktop.sh" >&2; exit 1; }
		[ "$native" = package ] || echo "run_checkout.sh: --native is for --runtime package; source mode uses the checkout's builds" >&2
		;;
	*) echo "run_checkout.sh: --runtime package|source" >&2; exit 2 ;;
esac

# Another zynthian (the packaged one, another checkout) has the ports and the configuration
busy=
if command -v ss >/dev/null; then
	ss -Hlnu 'sport = :1370' 2>/dev/null | grep -q . && busy="OSC port 1370"
	ss -Hlnt 'sport = :8370' 2>/dev/null | grep -q . && busy="${busy:+$busy, }websocket port 8370"
fi
pids=$(pgrep -u "$(id -u)" -f 'python3? (\./)?zynthian(_qt)?_main\.py' | xargs)
if [ -n "$busy$pids" ]; then
	echo "run_checkout.sh: another zynthian is running (${busy:-}${busy:+; }${pids:+pid $pids}): stop it first" >&2
	echo "  (its menu: Power > Exit, or: pkill -TERM -f zynthian_qt_main.py)" >&2
	exit 1
fi

export ZYNTHIAN_UI_DIR=$ui_dir
if [ "$runtime" = package ]; then
	export ZYNTHIAN_DIR=$pkg_dir
	lib_dir=$pkg_lib
	if [ "$native" = checkout ]; then
		# ZYNTHIAN_LIB_DIR is where zynthian looks first (zynthian_paths.native_lib, zyncore.py): a
		# directory of links to the checkout's builds and, for the rest, to the packaged libraries
		lib_dir=${XDG_RUNTIME_DIR:-/tmp/zynthian-$(id -u)}/zynthian-checkout/lib
		rm -rf "$lib_dir" && mkdir -p "$lib_dir" || exit 1
		for f in "$pkg_lib"/*.so; do
			name=$(basename "$f")
			case $name in
				libzyncore.so) b=$ui_dir/zyncoder/build/$name ;;
				libzynmixer*.so) b=$ui_dir/zynlibs/zynmixer/build/$name ;;
				*) b=$(echo "$ui_dir"/zynlibs/*/build/"$name") ;;
			esac
			[ -f "$b" ] || b=$f
			ln -s "$b" "$lib_dir/$name"
		done
		ln -s "$pkg_lib/bin" "$lib_dir/bin"
		# a kit's zyncore builds (zyncoder-hw) only when the checkout has no zyncore of its own
		[ -d "$pkg_lib/hw" ] && [ ! -f "$ui_dir/zyncoder/build/libzyncore.so" ] && ln -s "$pkg_lib/hw" "$lib_dir/hw"
	fi
	export ZYNTHIAN_LIB_DIR=$lib_dir
	[ -d "$pkg_dir/python" ] && export PYTHONPATH="$pkg_dir/python${PYTHONPATH:+:$PYTHONPATH}"
	if [ ! -e "$ui_dir/zyncoder/zyncore.py" ]; then
		echo "run_checkout.sh: $ui_dir/zyncoder isn't a zyncoder checkout (a link to ../zyncoder): clone zyncoder next to this checkout" >&2
		exit 1
	fi
	python=python3
else
	unset ZYNTHIAN_DIR ZYNTHIAN_LIB_DIR
	python=$venv/bin/python3
fi

# The plugin widgets' library (uniwidgets): a checkout next to this one, or the installed package.
# ZYNTHIAN_QT_WIDGET_SHIM puts the checkout first for the Qt UI's loader, PYTHONPATH for the Tk
# UI's declarations (they import uniwidgets)
uw_dir=
for d in "$src_dir/uniwidgets" "$src_dir/zynwidgets"; do
	[ -f "$d/uniwidgets/__init__.py" ] && { uw_dir=$d; break; }
done
if [ -z "$widgets" ]; then
	if [ -n "${ZYNTHIAN_QT_WIDGET_SHIM:-}" ]; then widgets=env
	elif [ -n "$uw_dir" ]; then widgets=checkout
	else widgets=package; fi
fi
if [ "$widgets" = checkout ]; then
	[ -n "$uw_dir" ] || { echo "run_checkout.sh: --widgets checkout: no uniwidgets checkout in $src_dir (uniwidgets or zynwidgets)" >&2; exit 2; }
	export ZYNTHIAN_QT_WIDGET_SHIM=$uw_dir
	export PYTHONPATH="$uw_dir${PYTHONPATH:+:$PYTHONPATH}"
elif [ "$widgets" = package ]; then
	unset ZYNTHIAN_QT_WIDGET_SHIM
fi

# What comes from where
echo "zynthian checkout run ($runtime runtime):"
echo "  zynthian-ui code:   $ui_dir"
echo "  zyncoder (Python):  $(readlink -f "$ui_dir/zyncoder")"
if [ "$runtime" = package ]; then
	echo "  native libraries:   $(for f in "$ZYNTHIAN_LIB_DIR"/*.so; do readlink -f "$f"; done | sed 's|/[^/]*$||' | sort -u | tr '\n' ' ')"
	echo "  jalv:               $pkg_lib/bin"
	echo "  Python modules:     system + $pkg_dir/python"
	echo "  data, help, sys:    $pkg_dir"
	if [ "$native" = package ] && ls "$ui_dir"/zynlibs/*/build/*.so "$ui_dir"/zyncoder/build/libzyncore.so >/dev/null 2>&1; then
		echo "  (this checkout has native builds of its own; --native checkout uses them)"
	fi
else
	echo "  native libraries:   the build directories of this checkout"
	echo "  jalv, Python:       ${ZYNTHIAN_SW_DIR:-~/.local/share/zynthian/sw}/bin, $venv"
	echo "  data, help, sys:    $src_dir"
fi
case $widgets in
	checkout) echo "  plugin widgets:     uniwidgets $(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$uw_dir/uniwidgets/__init__.py") from $uw_dir" ;;
	env) echo "  plugin widgets:     uniwidgets from \$ZYNTHIAN_QT_WIDGET_SHIM=$ZYNTHIAN_QT_WIDGET_SHIM" ;;
	*) echo "  plugin widgets:     the installed uniwidgets package" ;;
esac
echo "  config, my-data:    ${ZYNTHIAN_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/zynthian}, ${ZYNTHIAN_MY_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/zynthian/my-data}"

# The checkout's Python against the libraries: newer native calls than the libraries have fail
# late, with an AttributeError (undefined symbol) when first used
if ! "$python" "$here/native_check.py" --quiet "$ui_dir"; then
	if [ "$runtime" = package ] && [ "$native" = checkout ]; then
		echo "  => rebuild them in the checkout (zyncoder/build.sh, zynlibs/build.sh), or use --native package" >&2
	elif [ "$runtime" = package ]; then
		echo "  => update the packages, or build the libraries in this checkout and use --native checkout" >&2
	else
		echo "  => rebuild: desktop/setup_desktop.sh build" >&2
	fi
fi

# A JACK server (PipeWire's pipewire-jack, or jackd), as zynthian-desktop checks
if ! "$python" -c 'import jack; jack.Client("zynthian-checkout-check", no_start_server=True).close()' 2>/dev/null; then
	echo "run_checkout.sh: no JACK server: install pipewire-jack (PipeWire) or start jackd" >&2
	exit 1
fi
# PipeWire's JACK clients: the period zynthian's engines are tuned for (256) or the one PipeWire
# runs at (its forced or minimum quantum), as zynthian-desktop sets it (docs/desktop.md)
if [ -z "${PIPEWIRE_LATENCY:-}" ]; then
	pw_setting() {
		timeout 2 pw-metadata -n settings 0 "$1" 2>/dev/null | sed -n "s/.*value:'\([0-9]*\)'.*/\1/p" | head -n 1
	}
	quantum=256 rate=
	if command -v pw-metadata >/dev/null; then
		force=$(pw_setting clock.force-quantum)
		min=$(pw_setting clock.min-quantum)
		rate=$(pw_setting clock.force-rate)
		[ "${rate:-0}" -gt 0 ] || rate=$(pw_setting clock.rate)
		if [ "${force:-0}" -gt 0 ]; then quantum=$force; elif [ "${min:-0}" -gt $quantum ]; then quantum=$min; fi
	fi
	export PIPEWIRE_LATENCY=$quantum/${rate:-48000}
fi

# The UI and the theme whatever the configuration says (the launcher applies them after sourcing it)
export ZYNTHIAN_UI=$ui ZYNTHIAN_DESKTOP_FORCE_UI=$ui
[ -z "$theme" ] || export ZYNTHIAN_QT_THEME=$theme ZYNTHIAN_DESKTOP_FORCE_QT_THEME=$theme
[ -z "$layout" ] || export ZYNTHIAN_QT_LAYOUT=$layout ZYNTHIAN_DESKTOP_FORCE_QT_LAYOUT=$layout
[ -z "$size" ] || export ZYNTHIAN_QT_WINDOW_SIZE=$size

if [ -z "$headless" ]; then
	# A window of the desktop session, like zynthian-desktop-qt: its decorations and scaling
	unset QT_WAYLAND_DISABLE_WINDOWDECORATION
	if [ -n "$fullscreen" ]; then export ZYNTHIAN_FULLSCREEN=1; else unset ZYNTHIAN_FULLSCREEN; fi
	if [ -z "${QT_QPA_PLATFORM:-}" ] && [ "$ui" = qt ]; then
		if [ -n "${WAYLAND_DISPLAY:-}" ]; then
			export QT_QPA_PLATFORM=wayland
		elif [ -n "${DISPLAY:-}" ]; then
			export QT_QPA_PLATFORM=xcb
		else
			echo "run_checkout.sh: no desktop session (WAYLAND_DISPLAY, DISPLAY): use --headless" >&2
			exit 1
		fi
	fi
	exec "$here/zynthian_desktop.sh" "$@"
fi

# Headless: a labwc without outputs of its own (wlroots' headless backend) in its own runtime
# directory; zynthian talks to it by the socket's path, PipeWire stays the session's
[ "$ui" = qt ] || { echo "run_checkout.sh: --headless runs the Qt UI only" >&2; exit 2; }
for cmd in labwc wlr-randr; do
	command -v $cmd >/dev/null || { echo "run_checkout.sh: --headless needs $cmd" >&2; exit 1; }
done
mode=${headless%@*}
scale=1
[ "$mode" = "$headless" ] || scale=${headless#*@}
own_dir=
if [ -z "$headless_dir" ]; then
	headless_dir=$(mktemp -d) && own_dir=1 || exit 1
elif [ ${#headless_dir} -gt 90 ]; then
	# a Unix socket's path has at most 107 bytes
	echo "run_checkout.sh: --headless-dir: a shorter path, please (labwc's socket goes there)" >&2
	exit 2
fi
labwc_pid=
zyn_pid=
cleanup() {
	trap - EXIT INT TERM HUP
	if [ -n "$zyn_pid" ] && kill -0 "$zyn_pid" 2>/dev/null; then
		# the launcher asks zynthian to stop (it saves its state, stops its engines) and waits
		kill -TERM "$zyn_pid" 2>/dev/null
		wait "$zyn_pid" 2>/dev/null
	fi
	[ -z "$labwc_pid" ] || kill "$labwc_pid" 2>/dev/null
	[ -z "$own_dir" ] || rm -rf "$headless_dir"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP
session_runtime=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=1 WLR_LIBINPUT_NO_DEVICES=1 XDG_RUNTIME_DIR=$headless_dir \
	labwc -C "$headless_dir" >"$headless_dir/labwc.log" 2>&1 &
labwc_pid=$!
i=0
while [ ! -S "$headless_dir/wayland-0" ]; do
	[ $i -lt 100 ] && kill -0 $labwc_pid 2>/dev/null || { cat "$headless_dir/labwc.log" >&2; echo "run_checkout.sh: labwc did not start" >&2; exit 1; }
	sleep 0.1
	i=$((i + 1))
done
export WAYLAND_DISPLAY=$headless_dir/wayland-0
output=$(wlr-randr | sed -n '1s/ .*//p')
wlr-randr --output "$output" --custom-mode "$mode" --scale "$scale" || exit 1
echo "headless: WAYLAND_DISPLAY=$WAYLAND_DISPLAY ($mode, scale $scale)"
export XDG_RUNTIME_DIR=$session_runtime QT_QPA_PLATFORM=wayland QT_WAYLAND_DISABLE_WINDOWDECORATION=1 ZYNTHIAN_FULLSCREEN=1
"$here/zynthian_desktop.sh" "$@" &
zyn_pid=$!
# wait returns early when a trapped signal comes in (then: exit, cleanup)
while kill -0 "$zyn_pid" 2>/dev/null; do
	wait "$zyn_pid"
done
wait "$zyn_pid" 2>/dev/null
status=$?
zyn_pid=
exit $status
