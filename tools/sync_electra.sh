#!/bin/sh
usage_text='Build electra-one'"'"'s Electra engine (libzynelectra.so and the ElectraWidget QML module) from a
local checkout on the device (or the QEMU VM with -V) and install it where zynthian finds it, for
testing without a package.

Usage: sync_electra.sh [-c CONFIG] [-H HOST] [-u USER] [-P PORT] [-V] [-s SRC] [-b BANK] [-p] [-R] [-n]

  -s   the electra-one checkout (default: $ELECTRA_ONE_SRC; required, one of the two)
  -b   the Electra preset bank for data/*.eproj (default: Sources)
  -p   presets only: copy data/*.eproj, no build or install of the engine
  -R   restart zynthian afterwards (as sync_ui.sh -R), so it loads the new library
  -n   dry run: show what would be copied and where it goes

Copies the checkout (without .git and build directories) to ~/electra-one on the target and builds
the targets zynelectra and electrawidget there (configured once: cmake -G Ninja -DHIRES=OFF, so
the target needs cmake, samurai, g++, zlib-dev, alsa-lib-dev, pipewire-jack-dev and
qt6-qtdeclarative-dev). Installs them as a package would:
  /usr/lib/zynthian/libzynelectra.so          (zynthian'"'"'s ZYNTHIAN_LIB_DIR)
  /usr/lib/zynthian/qml/ElectraWidget/        (found by zynqt/electra_widget.py)
and copies data/*.eproj from the checkout into the user bank
$ZYNTHIAN_MY_DATA_DIR/presets/electra/BANK (the User bank of the engine; files of the same
name are replaced, others are kept).
An export ZYNTHIAN_ELECTRA_LIB or ZYNTHIAN_ELECTRA_QML in ~/.config/zynthian/zynthian_envars.sh
would override these: the script warns about them and leaves them. docs/electra-engine.md.'
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/common.sh"

src=${ELECTRA_ONE_SRC:-}
restart=0
dry=0
bank=Sources
presets_only=0
tool_opts="s:b:pRn"
tool_opt() {
	case $1 in
		s) src=$2 ;;
		b) bank=$2 ;;
		p) presets_only=1 ;;
		R) restart=1 ;;
		n) dry=1 ;;
	esac
}
parse_common "$@"
shift $((OPTIND - 1))
setup_target

[ -n "$src" ] || { echo "no electra-one checkout: set ELECTRA_ONE_SRC or pass -s SRC" >&2; exit 1; }
[ -f "$src/CMakeLists.txt" ] && [ -f "$src/include/zynelectra.h" ] ||
	{ echo "$src is not an electra-one checkout (no CMakeLists.txt, include/zynelectra.h)" >&2; exit 1; }
src=$(cd "$src" && pwd)
rev=$(git -C "$src" log --oneline -1 2>/dev/null || echo "?")
dirty=$(git -C "$src" status --porcelain --untracked-files=no 2>/dev/null | head -1)

if [ $dry = 1 ]; then
	echo "electra-one $src ($rev${dirty:+, with local changes}) -> $target:~/electra-one"
	[ $presets_only = 1 ] || echo "build: zynelectra electrawidget; install: /usr/lib/zynthian/libzynelectra.so, /usr/lib/zynthian/qml/ElectraWidget/"
	echo "presets to \$ZYNTHIAN_MY_DATA_DIR/presets/electra/$bank:"
	(cd "$src/data" 2>/dev/null && ls -1 -- *.eproj) || echo "  (none)"
	exit 0
fi

echo "electra-one $rev${dirty:+ (with local changes)} -> $target"
if [ $presets_only = 0 ]; then
# The submodules' files come along (firmware-mk1); build directories and .git stay behind
(cd "$src" && tar -cf - --exclude='./build' --exclude='./build-*' --exclude='.git' --exclude='*/.git' .) |
	dev 'mkdir -p ~/electra-one && tar -C ~/electra-one -xf -'

# shellcheck disable=SC2016 # expanded on the target
dev 'set -e
	cd ~/electra-one
	unset CMAKE_GENERATOR
	if [ ! -f build/build.ninja ]; then
		cmake -S . -B build -G Ninja -DHIRES=OFF >/dev/null
	fi
	ninja -C build zynelectra electrawidget | tail -1
	test -f build/libzynelectra.so && test -f build/qml/ElectraWidget/qmldir
	sudo install -m 755 build/libzynelectra.so /usr/lib/zynthian/libzynelectra.so
	sudo mkdir -p /usr/lib/zynthian/qml
	sudo rm -rf /usr/lib/zynthian/qml/ElectraWidget
	sudo cp -R build/qml/ElectraWidget /usr/lib/zynthian/qml/
	missing=$(ldd /usr/lib/zynthian/libzynelectra.so /usr/lib/zynthian/qml/ElectraWidget/libelectrawidget.so | grep "not found" || true)
	[ -z "$missing" ] || { echo "missing libraries: $missing" >&2; exit 1; }
	echo "installed /usr/lib/zynthian/libzynelectra.so, /usr/lib/zynthian/qml/ElectraWidget/"
	envars=~/.config/zynthian/zynthian_envars.sh
	if [ -f "$envars" ] && grep -Eq "^export ZYNTHIAN_ELECTRA_(LIB|QML)=" "$envars"; then
		echo "note: $envars overrides the installed paths:" >&2
		grep -E "^export ZYNTHIAN_ELECTRA_(LIB|QML)=" "$envars" >&2
	fi'
fi

# The presets: into the engine's User bank (ZYNTHIAN_MY_DATA_DIR as the desktop launcher sets it)
if ls "$src"/data/*.eproj >/dev/null 2>&1; then
	n=$(ls "$src"/data/*.eproj | wc -l)
	# shellcheck disable=SC2016 # expanded on the target
	(cd "$src/data" && tar -cf - -- *.eproj) |
		dev 'set -e
			[ -f ~/.config/zynthian/zynthian_envars.sh ] && . ~/.config/zynthian/zynthian_envars.sh >/dev/null 2>&1 || true
			d="${ZYNTHIAN_MY_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/zynthian/my-data}/presets/electra/'"$bank"'"
			mkdir -p "$d" && tar -C "$d" -xf - && echo "'"$n"' presets in $d"'
else
	echo "no presets in $src/data"
fi

if [ $restart = 1 ]; then
	dev "python3 - 60" < "$here/restart_ui.py"
fi
