#!/bin/sh
usage_text='End-to-end scenarios in a running zynthian (tests/scenarios/README.md): real chains built through the
UI'"'"'s code paths, played by a JACK MIDI device, the output checked.

Usage: run_scenarios.sh [-c CONFIG] [-H HOST] [-u USER] [-P PORT] [-V | --vm NAME | -L]
                        [-r RESULTS] [-e] [-l] [--no-xrun-retry] [SCENARIO...]

  -r RESULTS  the results directory (default /tmp/zyn-scenarios-DATE-TIME)
  -e          enable the plugins the scenarios need that are installed but disabled (make_performance --enable)
  -l          list the scenarios
  --no-xrun-retry
              no second run of a scenario that failed with JACK xruns in its capture (local debugging)
  SCENARIO    names (or prefixes) of tests/scenarios/scenarios/*.yaml, or YAML paths; default all

The target: a VM (--vm NAME: tools/vm_new.sh --testing --test-plugins), the desktop'"'"'s zynthian
(-H localhost -u $USER), a device (-H HOST -u USER), or -L (--local): the zynthian of the machine it
runs on, without SSH (inside a VM or a CI container, as zynthian'"'"'s user, passwordless sudo).
Each scenario REPLACES the target'"'"'s state (clean_all).
Exit code: 0 all that ran passed, 1 a check failed (a scenario'"'"'s, or the verification of its performance),
2 a scenario did not run (no target, its performance did not build, the device, the player). Scenarios whose
plugins are not installed on the target do not run: counted apart in the report, not a failure.
A scenario that failed with xruns in its capture runs once more: passing then, it passes; failing with xruns
again, it did not run (xruns), counted apart as well; failing without xruns, it fails.'
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tools=$(cd "$here/../../tools" && pwd)
. "$tools/common.sh"

results= enable= list= prev= xrun_retry=
common=
tool_opts="r:el"
tool_opt() {
	case $1 in
		r) results=$2 ;;
		e) enable=--enable ;;
		l) list=--list ;;
	esac
}
tool_long_opt() {
	case $1 in
		no-xrun-retry) xrun_retry=--no-xrun-retry ;;
		*) return 1 ;;
	esac
}
# the target options as given, one per line (for zyninject.sh / make_performance.sh)
for a in "$@"; do
	case $prev in --vm|-c|-H|-u|-P) common="$common
$prev
$a" ;; esac
	case $a in --vm=*|-V|-L|--local) common="$common
$a" ;; esac
	prev=$a
done
parse_common "$@"
shift $((OPTIND - 1))
setup_target
export SCN_TARGET="$target" SCN_PORT="${port:-}" SCN_SSH_OPTS="$ssh_opts" SCN_COMMON="$common" SCN_LOCAL="$local"
exec python3 "$here/run_scenarios.py" ${results:+--results "$results"} $enable $list $xrun_retry "$@"
