#!/bin/bash
#******************************************************************************
# Try the Qt Quick UI port (hjanetzek/zynthian-ui) on ZynthianOS, and go back
#
#   zynthianos-try-qt.sh status            what is installed, which UI, which ref
#   zynthianos-try-qt.sh switch            the fork's "testing" branch, the Qt UI
#   zynthianos-try-qt.sh switch --stable   the fork's "main" branch instead
#   zynthianos-try-qt.sh switch --ref REF  any branch, tag or commit of the fork
#   zynthianos-try-qt.sh ui qt|tk          which UI the next start runs (same checkout)
#   zynthianos-try-qt.sh revert            back to the recorded upstream checkout
#
# Options: --yes (no questions: you have a backup), --dry-run (print the steps only),
# --keep-packages (revert: leave PySide6 and the X libraries installed), --no-restart,
# --force (switch even if zyncoder or zynthian-sys lag behind upstream).
#
# Run as root on a 64-bit ZynthianOS (Raspberry Pi). Docs: docs/try-qt-port-on-zynthianos.md
# Log: /var/log/zynthian-try-qt.log; state (what revert undoes): /var/lib/zynthian-try-qt
#******************************************************************************

set -euo pipefail

FORK_URL="https://github.com/hjanetzek/zynthian-ui.git"
LOCAL_BRANCH="qtport"        # the local branch it checks out: no upstream branch has this name
DEFAULT_REF="testing"
STABLE_REF="main"
# PySide6 for the venv: the core modules (QtQuick, Shapes, Effects, Layouts) bundle their Qt
PYSIDE_SPEC="pyside6-essentials==6.12.*"
# Debian packages Qt's X11 (xcb) platform plugin needs beyond what ZynthianOS has
APT_PACKAGES=(libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-image0
	libxcb-render-util0 libxcb-shape0 libxcb-xkb1)

ZDIR=/zynthian
UI_DIR=$ZDIR/zynthian-ui
VENV=$ZDIR/venv
CONFIG=$ZDIR/config/zynthian_envars.sh
STATE_DIR=/var/lib/zynthian-try-qt
STATE=$STATE_DIR/state.env
LOG=/var/log/zynthian-try-qt.log
# zynthian.service's stop: upstream's zynthian_stop.sh asks only zynthian_main.py (Tk) to exit
DROPIN=/etc/systemd/system/zynthian.service.d/zynthian-try-qt.conf

yes=0 dry=0 force=0 keep_packages=0 restart=1 ref=""

usage() { sed -n '3,17s/^# \{0,1\}//p' "$0"; exit "${1:-0}"; }

say() { echo "==> $*"; [ $dry = 1 ] || echo "$(date '+%F %T') $*" >> "$LOG"; }
warn() { echo "warning: $*" >&2; [ $dry = 1 ] || echo "$(date '+%F %T') warning: $*" >> "$LOG"; }
die() { echo "error: $*" >&2; [ $dry = 1 ] || [ ! -w "$(dirname "$LOG")" ] || echo "$(date '+%F %T') error: $*" >> "$LOG"; exit 1; }
# run CMD...: run it (output into the log too), or print it with --dry-run
run() {
	if [ $dry = 1 ]; then
		echo "    $*"
		return 0
	fi
	echo "$(date '+%F %T') \$ $*" >> "$LOG"
	"$@" 2>&1 | tee -a "$LOG"
}
git_ui() { git -C "$UI_DIR" "$@"; }
# branch_of DIR => the checkout's branch (fails when detached); not --short, which says
# "heads/vangelis-2612.1" when a tag has the branch's name (upstream's release-tag branches)
branch_of() { local b; b=$(git -C "$1" symbolic-ref -q HEAD) && echo "${b#refs/heads/}"; }

#------------------------------------------------------------------------------
# Checks
#------------------------------------------------------------------------------

check_zynthianos() {
	[ "$(id -u)" = 0 ] || die "run it as root (sudo bash $0 ...); ZynthianOS logs you in as root"
	[ -d "$UI_DIR/.git" ] && [ -x "$VENV/bin/python3" ] && [ -f "$CONFIG" ] &&
		systemctl cat zynthian.service > /dev/null 2>&1 ||
		die "this isn't ZynthianOS (needs $UI_DIR as a git checkout, $VENV, $CONFIG and zynthian.service)"
}

# What switch needs on top: 64-bit, a glibc and Python the PySide6 wheels support, room, network
check_switch_requirements() {
	local arch darch glibc py free
	arch=$(uname -m)
	darch=$(dpkg --print-architecture 2>/dev/null || echo unknown)
	if [ "$arch" != aarch64 ] || [ "$darch" != arm64 ]; then
		die "this is a ${darch} system (kernel ${arch}): the Qt UI needs a 64-bit ZynthianOS (arm64).
PySide6 has no 32-bit ARM builds. Install the 64-bit ZynthianOS image (Raspberry Pi 4, 5, 3B+/CM4
with 64-bit) on another SD card and run this there."
	fi
	glibc=$(getconf GNU_LIBC_VERSION | awk '{print $2}')
	[ "$(printf '%s\n2.39\n' "$glibc" | sort -V | head -n 1)" = 2.39 ] ||
		die "glibc $glibc: PySide6's wheels need 2.39 or newer (ZynthianOS on Debian trixie); update ZynthianOS first"
	py=$("$VENV/bin/python3" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
	[ "$(printf '%s\n3.10\n' "$py" | sort -V | head -n 1)" = 3.10 ] || die "Python $py in $VENV: PySide6 needs 3.10 or newer"
	free=$(df -Pm / | awk 'NR==2 {print $4}')
	[ "$free" -ge 800 ] || die "only ${free} MB free on /: PySide6 and the build need about 800 MB"
	git ls-remote --exit-code "$FORK_URL" HEAD > /dev/null 2>&1 || die "can't reach $FORK_URL (network?)"
	check_upstream_current
}

# The port follows upstream's newest code: zynthian's other repositories (zyncoder's library,
# zynthian-sys' scripts and config) must be up to date with their branch
check_upstream_current() {
	local r branch head last behind=""
	for r in zyncoder zynthian-sys; do
		[ -d "$ZDIR/$r/.git" ] || continue
		branch=$(branch_of "$ZDIR/$r") || continue
		head=$(git -C "$ZDIR/$r" ls-remote origin "refs/heads/$branch" 2> /dev/null | cut -f1)
		if [ -n "$head" ]; then
			git -C "$ZDIR/$r" merge-base --is-ancestor "$head" HEAD 2> /dev/null || behind="$behind $r ($branch)"
		elif [[ $branch == *-[0-9]* ]]; then
			# a release-tag branch (ZYNTHIAN_STABLE_TAG=last: vangelis-2612.1): the newest such tag?
			last=$(git -C "$ZDIR/$r" ls-remote --tags --refs origin "${branch%%-*}-*" 2> /dev/null |
				sed 's|.*refs/tags/||' | sort -V | tail -n 1)
			[ -z "$last" ] || [ "$last" = "$branch" ] || behind="$behind $r ($branch, newest $last)"
		fi
	done
	[ -z "$behind" ] && return 0
	if [ $force = 1 ]; then
		warn "not up to date:$behind (--force: going on anyway)"
		return 0
	fi
	die "ZynthianOS isn't up to date:$behind lag behind upstream. The Qt port is based on
upstream's newest code: update first (webconf: Admin > Software > Update, or update_zynthian.sh),
then run this again (--force skips this check)"
}

confirm_backup() {
	[ $yes = 1 ] && return 0
	[ $dry = 1 ] && { echo "(would ask to confirm a backup of the SD card)"; return 0; }
	cat <<EOF

This replaces zynthian's UI code ($UI_DIR) with the Qt port from
$FORK_URL and installs PySide6 into $VENV.
"$0 revert" goes back, but have a copy of your SD card before you go on:
an image of the card (Raspberry Pi Imager, dd, Win32 Disk Imager) or a clone on a second card,
and webconf's Backup (snapshots, presets, config) for your data.

EOF
	local answer=""
	# from a terminal also when the script came in on a pipe (curl ... | bash)
	(: < /dev/tty) 2> /dev/null || die "no terminal to ask on: make the backup, then run it again with --yes"
	read -r -p "Do you have a backup or a copy of this SD card? Type yes to go on: " answer < /dev/tty || true
	[ "$answer" = yes ] || die "stopped: no backup confirmed (nothing was changed)"
}

#------------------------------------------------------------------------------
# Config (zynthian_envars.sh)
#------------------------------------------------------------------------------

# get_var NAME => its value in zynthian_envars.sh ("" if unset)
get_var() { sed -n "s/^[[:space:]]*export $1=[\"']\{0,1\}\([^\"']*\)[\"']\{0,1\}.*/\1/p" "$CONFIG" | tail -n 1; }

# set_var NAME VALUE: replace its line or append one
set_var() {
	if [ $dry = 1 ]; then echo "    $CONFIG: export $1=\"$2\""; return 0; fi
	if grep -q "^[[:space:]]*export $1=" "$CONFIG"; then
		sed -i "s|^[[:space:]]*export $1=.*|export $1=\"$2\"|" "$CONFIG"
	else
		echo "export $1=\"$2\"" >> "$CONFIG"
	fi
	echo "$(date '+%F %T') $CONFIG: $1=$2" >> "$LOG"
}

# The Qt port's variables out of the config again (ZYNTHIAN_UI, ZYNTHIAN_QT_*, e.g. the theme
# Admin > Theme saved)
drop_qt_vars() {
	if [ $dry = 1 ]; then echo "    $CONFIG: remove the ZYNTHIAN_UI and ZYNTHIAN_QT_* lines"; return 0; fi
	sed -i -E '/^[[:space:]]*export (ZYNTHIAN_UI|ZYNTHIAN_QT_[A-Z_]+)=/d' "$CONFIG"
	echo "$(date '+%F %T') $CONFIG: ZYNTHIAN_UI and ZYNTHIAN_QT_* removed" >> "$LOG"
}

#------------------------------------------------------------------------------
# State: what the first switch found and added (revert undoes it)
#------------------------------------------------------------------------------

load_state() { [ -f "$STATE" ] && . "$STATE"; }

# Once, before the first change: the checkout's branch/commit and remotes, the config files,
# the venv's packages and which of the Debian packages were missing
record_state() {
	if [ -f "$STATE" ]; then
		say "keeping the state recorded on $(sed -n 's/^RECORDED="\(.*\)"/\1/p' "$STATE") ($STATE)"
		return 0
	fi
	local branch commit stamp
	branch=$(branch_of "$UI_DIR" || true)
	commit=$(git_ui rev-parse HEAD)
	if [ "$branch" = "$LOCAL_BRANCH" ]; then
		die "$UI_DIR is on '$LOCAL_BRANCH' but $STATE is missing: check out your upstream branch
(git -C $UI_DIR checkout vangelis) or restore your SD card copy"
	fi
	stamp=$(date '+%F %T')
	say "recording the current state in $STATE_DIR"
	if [ $dry = 1 ]; then
		echo "    zynthian-ui ${branch:-detached} $commit, remotes, config files, venv packages"
		return 0
	fi
	mkdir -p "$STATE_DIR"
	git_ui remote -v > "$STATE_DIR/remotes.txt"
	cp -a "$CONFIG" "$STATE_DIR/zynthian_envars.sh"
	[ ! -f $ZDIR/config/zynthian_custom_config.sh ] || cp -a $ZDIR/config/zynthian_custom_config.sh "$STATE_DIR/"
	"$VENV/bin/python3" -m pip freeze --all 2> /dev/null | sort > "$STATE_DIR/pip-before.txt"
	local missing=() p
	for p in "${APT_PACKAGES[@]}"; do
		dpkg-query -W -f '${Status}' "$p" 2> /dev/null | grep -q 'install ok installed' || missing+=("$p")
	done
	cat > "$STATE" <<EOF
RECORDED="$stamp"
ORIG_BRANCH="$branch"
ORIG_COMMIT="$commit"
APT_ADDED="${missing[*]}"
EOF
	echo "$stamp state: zynthian-ui ${branch:-detached} $commit; missing Debian packages: ${missing[*]:-none}" >> "$LOG"
}

#------------------------------------------------------------------------------
# Steps
#------------------------------------------------------------------------------

# Upstream's way (update_zynthian_code.sh): each zynlibs library's build.sh, so the native
# libraries match the checkout's Python (zynseq.py, zynmixer.py ... call their C functions)
build_zynlibs() {
	say "building the native libraries (zynlibs) for the checkout"
	local b failed=""
	for b in "$UI_DIR"/zynlibs/*/build.sh; do
		run "$b" Release || failed="$failed $(basename "$(dirname "$b")")"
	done
	[ -z "$failed" ] || die "zynlibs build failed:$failed (see $LOG)"
}

# A second ExecStop for zynthian.service: zynthian_stop.sh (zynthian-sys) finds the UI with
# "pgrep -f zynthian_main.py" and asks it to exit over OSC (EXIT_UI), so it saves the last state
# while X still runs. It doesn't find zynthian_qt_main.py: systemd then stopped X and the Qt UI
# together, the Qt UI died with X ("X11 connection broke") and the last state was lost. This
# does the same for the Qt UI; it is a no-op for Tk.
install_stop_dropin() {
	say "zynthian.service: a clean stop for the Qt UI too ($DROPIN)"
	[ $dry = 1 ] && return 0
	mkdir -p "$(dirname "$DROPIN")"
	cat > "$DROPIN" <<'EOF'
# Added by zynthian-ui's tools/zynthianos-try-qt.sh, removed by its revert: zynthian_stop.sh's
# clean exit (EXIT_UI, the UI saves the last state) for the Qt UI, zynthian_qt_main.py, too
[Service]
# ([z]: the pattern must not match this command line itself)
ExecStop=-/bin/bash -c 'pid=$$(pgrep -o -f "[z]ynthian_qt_main[.]py") || exit 0; oscsend localhost 1370 /cuia/exit_ui; for i in $$(seq 600); do kill -0 $$pid 2>/dev/null || exit 0; sleep 0.1; done'
EOF
	systemctl daemon-reload
}

remove_stop_dropin() {
	[ -f "$DROPIN" ] || return 0
	say "zynthian.service: removing $DROPIN"
	[ $dry = 1 ] && return 0
	rm -f -- "$DROPIN"
	rmdir --ignore-fail-on-non-empty "$(dirname "$DROPIN")"
	systemctl daemon-reload
}

# schema_of REV => the snapshot format version zynthian-ui REV writes and reads up to
schema_of() {
	git_ui show "$1:zyngine/zynthian_legacy_snapshot.py" 2> /dev/null |
		sed -n 's/^SNAPSHOT_SCHEMA_VERSION = \([0-9]*\).*/\1/p'
}

# After revert: snapshots saved with the port in a newer format than upstream's checkout reads.
# Its last state is moved aside (upstream's UI stays busy on it: "Invalid snapshot"), the others
# are only listed.
check_snapshots() {
	local schema dir=$ZDIR/zynthian-my-data/snapshots newer
	schema=$(schema_of HEAD)
	[ -n "$schema" ] && [ -d "$dir" ] && [ $dry = 0 ] || return 0
	# only those saved since the first switch (newer than the state file), and the last state
	newer=$("$VENV/bin/python3" - "$dir" "$schema" "$STATE" <<'EOF'
import json, os, sys
top, schema, since = sys.argv[1], int(sys.argv[2]), os.path.getmtime(sys.argv[3])
for root, dirs, files in os.walk(top):
    for f in files:
        if f.endswith(".zss"):
            p = os.path.join(root, f)
            try:
                if f != "last_state.zss" and os.path.getmtime(p) < since:
                    continue
                with open(p) as fh:
                    if int(json.load(fh).get("schema_version", 0)) > schema:
                        print(p)
            except (OSError, ValueError, AttributeError):
                pass
EOF
)
	[ -n "$newer" ] || return 0
	local f
	while IFS= read -r f; do
		if [ "$(basename "$f")" = last_state.zss ]; then
			mv -f "$f" "$f.qtport"
			warn "the last state is in a newer snapshot format than upstream's zynthian-ui reads: moved to $f.qtport"
		else
			warn "newer snapshot format than upstream's zynthian-ui reads (loads after a ZynthianOS update): $f"
		fi
	done <<< "$newer"
}

restart_zynthian() {
	if [ $restart = 0 ]; then
		if [ $stopped = 1 ]; then
			say "not starting zynthian (--no-restart): systemctl start zynthian"
			stopped=0
		else
			say "not restarting (--no-restart): systemctl restart zynthian"
		fi
		return 0
	fi
	if [ $stopped = 1 ]; then
		say "starting zynthian"
		run systemctl start zynthian
		stopped=0
	else
		say "restarting zynthian"
		run systemctl restart zynthian
	fi
}

# Stop zynthian while the drop-in can still stop the Qt UI cleanly (it saves the last state);
# started again at the end, or on an error (trap)
stopped=0
stop_zynthian() {
	systemctl -q is-active zynthian || return 0
	say "stopping zynthian (the UI saves its last state)"
	run systemctl stop zynthian
	[ $dry = 1 ] || stopped=1
}
trap 'if [ $stopped = 1 ]; then echo "starting zynthian again" >&2; systemctl start zynthian; fi' EXIT

check_clean_tree() {
	local changes
	changes=$(git_ui status --porcelain --untracked-files=no)
	[ -z "$changes" ] || die "$UI_DIR has local changes (they'd be lost; webconf's update discards
them too). Keep them with 'git -C $UI_DIR stash' or drop them with 'git -C $UI_DIR checkout .':
$changes"
}

do_switch() {
	check_zynthianos
	check_switch_requirements
	load_state || true
	local target=${ref:-$DEFAULT_REF}
	echo "Switching $UI_DIR to $FORK_URL '$target' (Qt UI)"
	confirm_backup
	[ $dry = 1 ] || { mkdir -p "$STATE_DIR"; touch "$LOG"; }
	say "switch to '$target' ($(date))"
	check_clean_tree
	record_state

	say "fetching '$target' from $FORK_URL"
	# by URL, no git remote: upstream's update (set_last_stable_tag.sh) runs "git fetch --tags
	# --all --prune-tags", and the fork as a remote made it drop upstream's newest release tags
	run git -C "$UI_DIR" fetch --no-tags "$FORK_URL" "$target"
	# a local branch without upstream tracking: webconf's update (git pull) leaves it alone
	# instead of merging the fork's rebased history
	local old_schema new_schema
	old_schema=$(schema_of HEAD)
	new_schema=$(schema_of FETCH_HEAD)
	if [ -n "$old_schema" ] && [ -n "$new_schema" ] && [ "$new_schema" -gt "$old_schema" ]; then
		warn "the port saves snapshots in format $new_schema, your zynthian-ui reads up to $old_schema: snapshots
saved while you try the port (also the last state) won't load after a revert until you update ZynthianOS"
	fi
	run git -C "$UI_DIR" checkout -q --no-track -B "$LOCAL_BRANCH" FETCH_HEAD
	[ $dry = 1 ] || { echo "QTPORT_REF=\"$target\"" > "$STATE_DIR/ref.env"; say "zynthian-ui now: $(git_ui log -1 --format='%h %cd %s' --date=short)"; }

	build_zynlibs

	local missing=() p
	for p in "${APT_PACKAGES[@]}"; do
		dpkg-query -W -f '${Status}' "$p" 2> /dev/null | grep -q 'install ok installed' || missing+=("$p")
	done
	if [ ${#missing[@]} -gt 0 ]; then
		say "installing X libraries for Qt: ${missing[*]}"
		run apt-get update -q
		run env DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${missing[@]}"
	fi
	if "$VENV/bin/python3" -c 'import PySide6.QtQuick' 2> /dev/null; then
		say "PySide6 is installed: $("$VENV/bin/python3" -c 'import PySide6; print(PySide6.__version__)')"
	else
		say "installing PySide6 into $VENV ($PYSIDE_SPEC, about 85 MB download)"
		run "$VENV/bin/python3" -m pip install --no-cache-dir "$PYSIDE_SPEC"
		[ $dry = 1 ] || "$VENV/bin/python3" -c 'import PySide6.QtQuick' || die "PySide6 doesn't import (see $LOG)"
	fi

	install_stop_dropin
	set_var ZYNTHIAN_UI qt
	# V4 kits' 480x320 display: the v4 theme (the user can change it in Admin > Theme)
	if [ -z "$(get_var ZYNTHIAN_QT_THEME)" ] && [ "$(get_var DISPLAY_WIDTH)x$(get_var DISPLAY_HEIGHT)" = 480x320 ]; then
		set_var ZYNTHIAN_QT_THEME v4
	fi
	restart_zynthian
	say "done: the Qt UI starts now. Tk UI with the same code: $0 ui tk. Back to upstream: $0 revert"
}

do_ui() {
	check_zynthianos
	case "${1:-}" in
		qt)
			[ -f "$UI_DIR/zynthian_qt_main.py" ] || die "$UI_DIR has no Qt UI: run '$0 switch' first"
			"$VENV/bin/python3" -c 'import PySide6.QtQuick' 2> /dev/null || die "PySide6 is missing: run '$0 switch'"
			;;
		tk) ;;
		*) usage 1 ;;
	esac
	[ $dry = 1 ] || touch "$LOG"
	if [ "$1" = qt ]; then install_stop_dropin; fi
	set_var ZYNTHIAN_UI "$1"
	restart_zynthian
}

do_revert() {
	check_zynthianos
	load_state || die "nothing to revert: no $STATE (this script hasn't switched this system, or it was reverted)"
	[ $dry = 1 ] || touch "$LOG"
	say "revert to zynthian-ui ${ORIG_BRANCH:-$ORIG_COMMIT} (recorded $RECORDED) ($(date))"
	stop_zynthian
	local cur now
	cur=$(branch_of "$UI_DIR" || echo detached)
	if [ "$cur" != "$LOCAL_BRANCH" ]; then
		say "zynthian-ui is on '$cur', not the port's branch (webconf's update or a branch change moved it): left as it is"
	else
		# the fork's files only: drop local changes in its tree (webconf's update does the same)
		run git -C "$UI_DIR" checkout -q -f .
		if [ -z "$ORIG_BRANCH" ]; then
			run git -C "$UI_DIR" checkout -q "$ORIG_COMMIT"
		elif now=$(git_ui rev-parse -q --verify "refs/heads/$ORIG_BRANCH"); then
			run git -C "$UI_DIR" switch -q "$ORIG_BRANCH"
			[ "$now" = "$ORIG_COMMIT" ] || warn "$ORIG_BRANCH is at ${now:0:9} now, not the recorded ${ORIG_COMMIT:0:9} (updated since): kept"
		else
			# deleted since (upstream's update replaces the branch by one for its newest release tag)
			run git -C "$UI_DIR" switch -q -c "$ORIG_BRANCH" "$ORIG_COMMIT"
		fi
	fi
	! git_ui rev-parse -q --verify "refs/heads/$LOCAL_BRANCH" > /dev/null || run git -C "$UI_DIR" branch -q -D "$LOCAL_BRANCH"

	# (moved by upstream's update: it built them for its checkout already)
	[ "$cur" != "$LOCAL_BRANCH" ] || build_zynlibs
	check_snapshots
	drop_qt_vars
	remove_stop_dropin

	if [ $keep_packages = 1 ]; then
		say "keeping PySide6 and the X libraries (--keep-packages)"
	else
		local added
		added=$(comm -13 "$STATE_DIR/pip-before.txt" <("$VENV/bin/python3" -m pip freeze --all 2> /dev/null | sort) |
			sed 's/[=@ ].*//' | grep -i -E '^(pyside6|shiboken6)' || true)
		if [ -n "$added" ]; then
			say "removing from $VENV: $(echo "$added" | tr "\n" " ")"
			# shellcheck disable=SC2086 # one word per package
			run "$VENV/bin/python3" -m pip uninstall -y $added
		fi
		if [ -n "${APT_ADDED:-}" ]; then
			say "removing the Debian packages it installed: $APT_ADDED"
			# shellcheck disable=SC2086
			run env DEBIAN_FRONTEND=noninteractive apt-get remove -y -q $APT_ADDED
		fi
	fi
	restart_zynthian
	if [ $dry = 0 ]; then
		local keep
		keep=$STATE_DIR.reverted-$(date +%Y%m%d-%H%M%S)
		mv "$STATE_DIR" "$keep"
		say "done: upstream's zynthian-ui $(git_ui log -1 --format='%h %s'). The recorded files are in $keep"
		say "(your config as it was before the first switch: $keep/zynthian_envars.sh)"
	fi
}

do_status() {
	check_zynthianos
	local branch commit ui py qtref=""
	branch=$(branch_of "$UI_DIR" || echo "(detached)")
	commit=$(git_ui log -1 --format='%h %cd %s' --date=short)
	ui=$(get_var ZYNTHIAN_UI)
	echo "ZynthianOS:  $(cat /etc/zynthianos_version 2> /dev/null || echo '?'), $(dpkg --print-architecture 2> /dev/null) ($(uname -m)), $(. /etc/os-release && echo "$PRETTY_NAME")"
	echo "zynthian-ui: $branch, $commit"
	[ -f "$STATE_DIR/ref.env" ] && . "$STATE_DIR/ref.env" && qtref=$QTPORT_REF
	if [ -f "$UI_DIR/zynthian_qt_main.py" ]; then
		echo "             the Qt port${qtref:+ ('$qtref' of $FORK_URL)}: both UIs (ZYNTHIAN_UI=qt or tk)"
	else
		echo "             upstream's code (Tk UI only)"
	fi
	echo "ZYNTHIAN_UI: ${ui:-(unset: Tk)}$( [ -n "$(get_var ZYNTHIAN_QT_THEME)" ] && echo ", Qt theme $(get_var ZYNTHIAN_QT_THEME)")"
	py=$("$VENV/bin/python3" -c 'import PySide6; print(PySide6.__version__)' 2> /dev/null || echo "not installed")
	echo "PySide6:     $py ($VENV)"
	echo "zynthian:    $(systemctl is-active zynthian 2> /dev/null || true)$( [ -f "$DROPIN" ] && echo ", Qt stop drop-in $DROPIN")"
	if load_state 2> /dev/null; then
		echo "recorded:    $RECORDED: zynthian-ui ${ORIG_BRANCH:-detached} ${ORIG_COMMIT:0:9} ($STATE; revert goes back to it)"
		if [ "$branch" != "$LOCAL_BRANCH" ]; then
			echo "note:        the checkout isn't on '$LOCAL_BRANCH' any more (webconf's update or a branch change"
			echo "             moved it): '$0 switch' applies the Qt port again, '$0 revert' cleans up"
		fi
		[ "$ui" != qt ] || [ -f "$UI_DIR/zynthian_qt_main.py" ] || echo "note:        ZYNTHIAN_UI=qt, but this code has no Qt UI: the Tk UI runs"
		if [ "$(get_var ZYNTHIAN_STABLE_TAG)" = last ]; then
			echo "note:        ZYNTHIAN_STABLE_TAG=last: webconf's update moves zynthian-ui to upstream's newest"
			echo "             release (the Tk UI); '$0 switch' applies the Qt port again afterwards"
		fi
	else
		echo "recorded:    nothing (not switched by this script)"
	fi
	echo "log:         $LOG"
}

#------------------------------------------------------------------------------

cmd=""
args=()
while [ $# -gt 0 ]; do
	case $1 in
		-y | --yes) yes=1 ;;
		-n | --dry-run) dry=1 ;;
		--stable) ref=$STABLE_REF ;;
		--ref) [ $# -ge 2 ] || usage 1; ref=$2; shift ;;
		--ref=*) ref=${1#--ref=} ;;
		--keep-packages) keep_packages=1 ;;
		--no-restart) restart=0 ;;
		--force) force=1 ;;
		-h | --help) usage ;;
		-*) echo "unknown option $1" >&2; usage 1 ;;
		*) if [ -z "$cmd" ]; then cmd=$1; else args+=("$1"); fi ;;
	esac
	shift
done
[ $dry = 0 ] || echo "(dry run: nothing is changed)"

case ${cmd:-status} in
	status) do_status ;;
	switch) do_switch ;;
	ui) do_ui "${args[@]:-}" ;;
	revert) do_revert ;;
	*) usage 1 ;;
esac
