#!/bin/sh
usage_text='Rescan the LV2 plugins: zynthian'"'"'s engine list (engine_config.json) gets newly installed
plugins and drops removed ones, as webconf'"'"'s "Search for new plugins". New plugins are disabled,
as zynthian adds them; -e enables them.

Usage: rescan_plugins.sh [-e PATTERN]... [-l]                    this desktop (desktop/run_checkout.sh'"'"'s
                                                                 configuration: ~/.config/zynthian)
       rescan_plugins.sh [-c CONFIG] [-H HOST] [-u USER] [-P PORT] [-V | --vm NAME] [-e PATTERN]... [-l]
                                                                 a device or the QEMU VM (-V)

  -e PATTERN  enable the plugins whose engine key or URI contains PATTERN (case-insensitive;
              repeatable), e.g. -e fm1player
  -l          list every LV2 plugin with its state after the scan (default: only the new ones)

Refuses while zynthian runs (it keeps the list in memory and writes it back): stop it first,
start it again afterwards. The desktop scan uses the installed packages'"'"' runtime with this
checkout'"'"'s code, as run_checkout.sh does.'
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/common.sh"

patterns=
list=0
tool_opts="e:l"
tool_opt() {
	case $1 in
		e) patterns="$patterns${patterns:+
}$2" ;;
		l) list=1 ;;
	esac
}
remote=0
for a do case $a in -H* | -V | -P* | -c* | -u* | --vm | --vm=*) remote=1 ;; esac; done
parse_common "$@"
shift $((OPTIND - 1))
[ $# -eq 0 ] || usage 1

running='pgrep -f "zynthian_(qt_)?main\.py" >/dev/null'

if [ $remote = 0 ]; then
	if eval "$running"; then
		echo "rescan_plugins.sh: zynthian is running: stop it first (it would write its own list back)" >&2
		exit 1
	fi
	ui_dir=$(dirname "$here")
	pkg_dir=${ZYNTHIAN_PACKAGE_PREFIX:-/usr}/share/zynthian
	pkg_lib=${ZYNTHIAN_PACKAGE_PREFIX:-/usr}/lib/zynthian
	if [ -f "$pkg_lib/libzyncore.so" ]; then
		export ZYNTHIAN_DIR=$pkg_dir ZYNTHIAN_LIB_DIR=$pkg_lib
		py_path=$pkg_dir/python:$ui_dir
	else
		py_path=$ui_dir     # a source setup (setup_desktop.sh): zynthian_desktop_env.sh finds it
	fi
	export ZYNTHIAN_UI_DIR=$ui_dir RESCAN_PATTERNS="$patterns" RESCAN_LIST=$list
	cd "$ui_dir"
	exec bash -c '. desktop/zynthian_desktop_env.sh >/dev/null 2>&1
		PYTHONPATH="$1${PYTHONPATH:+:$PYTHONPATH}" exec python3 "$2"' rescan "$py_path" "$here/rescan_plugins.py"
fi

setup_target
remote_py=/tmp/rescan_plugins.$$.py
devcp "$here/rescan_plugins.py" "$target:$remote_py"
# shellcheck disable=SC2016
dev "if $running; then rm -f $remote_py; echo 'rescan_plugins.sh: zynthian is running on $host: stop it first' >&2; exit 1; fi
	cd /usr/share/zynthian/zynthian-ui && RESCAN_PATTERNS='$patterns' RESCAN_LIST=$list bash -c '. desktop/zynthian_desktop_env.sh >/dev/null 2>&1
		PYTHONPATH=/usr/share/zynthian/python:.\${PYTHONPATH:+:\$PYTHONPATH} python3 $remote_py'; rc=\$?; rm -f $remote_py; exit \$rc"
