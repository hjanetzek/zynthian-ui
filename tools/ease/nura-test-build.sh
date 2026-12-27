#!/bin/sh
# shellcheck disable=SC2034 # usage_text, tool_opts: read by common.sh
usage_text='Build Nura packages of zynthian-ui, zyncoder, anton-ctrl and clapjack from given commits
(before they are merged or released) in nura-builds CI, and install them on a Nura device or VM.

Usage: nura-test-build.sh [TARGET OPTIONS] [--ui REF] [--zyncoder REF] [--anton REF] [--clapjack REF]
                          [--arch ARCH] [--channel CH] [--release-names] [--no-install] [--run RUN_ID]
       nura-test-build.sh [TARGET OPTIONS] --rollback

  --ui REF        zynthian-ui: a branch or commit of hjanetzek/zynthian-ui (built as zynthian-ui-testing)
  --zyncoder REF  zyncoder: a branch or commit of hjanetzek/zyncoder (built as zyncoder-testing);
                  given --ui alone, zyncoder is built from its branch "testing" too (they go together)
  --anton REF     anton-ctrl: a commit or branch of hjanetzek/anton-ctrl (recipe moved in the job)
  --clapjack REF  clapjack: a commit or branch of hjanetzek/clapjack (recipe moved in the job)
                  (recipe-moved packages must not be older than nura-builds'"'"' pin: versions only go up)
  --arch ARCH     aarch64 (default), x86_64 or armv7
  --channel CH    edge or v26.12 (the pmaports channel the packages are built for); default: the
                  target'"'"'s, from a vYY.MM in its /etc/apk/repositories (else edge); with
                  --no-install edge
  --release-names build zynthian-ui/zyncoder under their release names (target zynthian) instead
                  of the testing names (target zynthian-testing, what the Duet runs)
  --no-install    build and download only (into $NURA_TEST_BUILD_DIR, default ./nura-test-build/RUN)
  --run RUN_ID    no new build: download and install the artifact of this packages.yml run
  --rollback      back to the repositories'"'"' packages: the versions recorded on the target before
                  the last install if the repositories still have them, else their newest
                  (apk add NAME=VERSION, so it downgrades from a test build); packages that
                  weren'"'"'t installed before are removed

TARGET OPTIONS (tools/common.sh): -H HOST -u USER [-P PORT] | -V | --vm NAME | -L (this machine).
Without one, the pmbootstrap config'"'"'s device (e.g. the Duet).

Every REF must be on GitHub (pushed): CI checks them out. The build is nura-builds'"'"'
packages.yml (docs/packages-workflow.md there), ~6-10 minutes; its artifact packages-RUN holds
signed .apk files (nura-builds'"'"' key, so a Nura device that uses its repositories installs them
without --allow-untrusted). Installed: every .apk of the artifact except -dbg, -dev and
zyncoder-hw-testing (kits only). The versions before the first test install are kept on the
target in ~/.cache/nura-test-build/before.txt for --rollback: a later test install keeps that
record (it would only record the previous test build), --rollback removes it. Both add the
packages by name again afterwards: installing from files (or NAME=VERSION) pins them in
/etc/apk/world, and apk upgrade would skip them for good. Needs gh (logged in).'

set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
R=hjanetzek/nura-builds
ui='' zyncoder='' anton='' clapjack='' arch=aarch64 channel='' release_names='' no_install='' run='' rollback=''
tool_opts=
tool_long_opt() {
	case $1 in
		ui=*) ui=${1#ui=} ;;
		zyncoder=*) zyncoder=${1#zyncoder=} ;;
		anton=*) anton=${1#anton=} ;;
		clapjack=*) clapjack=${1#clapjack=} ;;
		arch=*) arch=${1#arch=} ;;
		channel=*) channel=${1#channel=} ;;
		run=*) run=${1#run=} ;;
		release-names) release_names=1 ;;
		no-install) no_install=1 ;;
		rollback) rollback=1 ;;
		*) return 1 ;;
	esac
}
# "--ui REF" (a separate value) as "--ui=REF": common.sh's getopts takes long options without values
args=
for a; do
	case $a in
		--ui|--zyncoder|--anton|--clapjack|--arch|--channel|--run) pending=${a#--}; continue ;;
	esac
	if [ -n "${pending:-}" ]; then a=--$pending=$a; pending=; fi
	args="$args $(printf '%s' "$a" | sed "s/'/'\\\\''/g; s/^/'/; s/\$/'/")"
done
[ -z "${pending:-}" ] || { echo "--$pending needs a value" >&2; exit 2; }
eval "set -- $args"
# shellcheck source=../common.sh
. "$here/common.sh"
parse_common "$@"
shift $((OPTIND - 1))
[ $# -eq 0 ] || usage 1

need() { command -v "$1" >/dev/null || { echo "needs $1" >&2; exit 1; }; }
state=.cache/nura-test-build/before.txt
pkgs="zynthian-ui-testing zyncoder-testing anton-ctrl clapjack"
[ -z "$release_names" ] || pkgs="zynthian-ui zyncoder anton-ctrl clapjack"

if [ -n "$rollback" ]; then
	setup_target
	dev "test -s $state" || { echo "no recorded versions on $target ($state)" >&2; exit 1; }
	echo "== rollback on $target (recorded before the last install):"; dev "cat $state"
	# Back to what the repositories offer: the recorded version if they still have it, else their
	# newest (the repositories keep mostly the latest build, and a test build is versioned newer, so
	# a plain "apk add NAME" would keep it: NAME=VERSION downgrades); packages that weren't
	# installed before are removed. apk policy lists a package's versions oldest first, each with
	# its sources ("lib/apk/db/installed" for the installed one).
	dev "sh -s" <<EOF
set -e
add= del=
while read -r n v; do
	if [ "\$v" = - ]; then
		if apk info -e "\$n" >/dev/null; then del="\$del \$n"; echo "  \$n: remove (not installed before)"; fi
		continue
	fi
	repo=\$(apk policy "\$n" 2>/dev/null | awk -v want="\$v" '
		/^  [^ ].*:\$/ { ver = \$1; sub(/:\$/, "", ver); next }
		/^    / && \$1 != "lib/apk/db/installed" { last = ver; if (ver == want) found = 1 }
		END { print (found ? want : last) }')
	if [ -z "\$repo" ]; then echo "  \$n: no version in the repositories, left as is"; continue; fi
	if [ "\$repo" = "\$v" ]; then echo "  \$n: \$v (as before)"
	else echo "  \$n: \$repo (the repositories' newest; \$v is gone)"; fi
	add="\$add \$n=\$repo"
done < $state
[ -z "\$add" ] || sudo apk add \$add
# (NAME=VERSION pins it in /etc/apk/world: by name again, so apk upgrade takes newer builds)
[ -z "\$add" ] || sudo apk add \$(for a in \$add; do echo "\${a%%=*}"; done)
[ -z "\$del" ] || sudo apk del \$del
rm -f $state
EOF
	exit 0
fi

need gh
# A ref must exist on GitHub (CI checks it out)
check_ref() {
	gh api "repos/hjanetzek/$1/commits/$2" -q .sha >/dev/null 2>&1 ||
		{ echo "$1: $2 is not on GitHub (push it first)" >&2; exit 1; }
}

if [ -z "$run" ]; then
	[ -n "$ui$zyncoder$anton$clapjack" ] || { echo "nothing to build (--ui, --zyncoder, --anton, --clapjack)" >&2; usage 1; }
	[ -z "$ui" ] || [ -n "$zyncoder" ] || zyncoder=testing
	set --
	packages='' recipes=''
	if [ -n "$release_names" ]; then t=zynthian zc=zyncoder zu=zynthian-ui; else t=zynthian-testing zc=zyncoder-testing zu=zynthian-ui-testing; fi
	if [ -n "$zyncoder" ]; then check_ref zyncoder "$zyncoder"; packages="$zc=@zyncoder"; set -- "$@" -f "zyncoder-ref=$zyncoder"; fi
	if [ -n "$ui" ]; then check_ref zynthian-ui "$ui"; packages="$packages $zu=@zynthian-ui"; set -- "$@" -f "zynthian-ui-ref=$ui"; fi
	[ -z "$anton" ] || { check_ref anton-ctrl "$anton"; recipes="anton-ctrl=$anton"; }
	[ -z "$clapjack" ] || { check_ref clapjack "$clapjack"; recipes="${recipes:+$recipes }clapjack=$clapjack"; }
	# The channel: the target's (a stable channel's repositories have its vYY.MM in their URL)
	if [ -z "$channel" ]; then
		channel=edge
		if [ -z "$no_install" ]; then
			setup_target
			c=$(dev "grep -v '^#' /etc/apk/repositories | grep -o 'v[0-9][0-9]\.[0-9][0-9]' | head -n 1") || c=
			[ -z "$c" ] || channel=$c
		fi
	fi
	id=ntb-$(date +%s)-$$
	echo "== packages.yml $arch $channel $t: ${packages:-} ${recipes:-} ($id)"
	gh workflow run packages.yml -R "$R" --ref main -f "arch=$arch" -f "channel=$channel" -f "target=$t" \
		-f "packages=${packages# }" ${recipes:+-f "recipe-refs=$recipes"} -f "reason=$id" "$@"
	# The run the dispatch started: its title carries the reason
	i=0
	while :; do
		run=$(gh run list -R "$R" -w packages.yml -e workflow_dispatch -L 20 --json databaseId,displayTitle \
			--jq "[.[]|select(.displayTitle|contains(\"$id\"))][0].databaseId // empty")
		[ -z "$run" ] || break
		i=$((i + 1)); [ $i -lt 30 ] || { echo "the run didn't show up" >&2; exit 1; }
		sleep 5
	done
	echo "== run $run: https://github.com/$R/actions/runs/$run (~6-10 min)"
	gh run watch "$run" -R "$R" --exit-status --interval 60 >/dev/null ||
		{ echo "run $run failed: gh run view $run -R $R --log-failed" >&2; exit 1; }
fi

dir=${NURA_TEST_BUILD_DIR:-./nura-test-build}/$run
rm -rf "$dir"; mkdir -p "$dir"
gh run download "$run" -R "$R" -n "packages-$run" -D "$dir"
apks=$(find "$dir" -name '*.apk' ! -name '*-dbg-*' ! -name '*-dev-*' ! -name 'zyncoder-hw-testing-*' | sort)
[ -n "$apks" ] || { echo "no packages in the artifact packages-$run" >&2; exit 1; }
echo "== packages:"; for a in $apks; do echo "  ${a##*/}"; done
[ -z "$no_install" ] || { echo "(--no-install: $dir)"; exit 0; }

setup_target
# Record the versions before (NAME VERSION, - for not installed) for --rollback, unless a record of
# an earlier test install is still there (then that one stays: it holds what came before the test
# builds; --rollback removes it)
if dev "test -s $state"; then
	echo "== kept (on $target, a test build is installed; for --rollback):"
else
	dev "mkdir -p .cache/nura-test-build; for n in $pkgs; do v=\$(apk info -e -v \$n 2>/dev/null | sed \"s/^\$n-//\"); echo \"\$n \${v:--}\"; done > $state"
	echo "== before (on $target, for --rollback):"
fi
dev "cat $state"
tmp=nura-test-build-$run
dev "rm -rf $tmp && mkdir -p $tmp"
# shellcheck disable=SC2086 # $apks: the file list
devcp $apks "$target:$tmp/"
# Installed from files, apk pins each package to its file in /etc/apk/world (NAME><Q1...=), and
# apk upgrade skips it for good (after a Python upgrade the test build stayed on the old Python and
# zynthian didn't start): added by name again right after, which keeps the installed versions
names=$(for a in $apks; do a=${a##*/}; echo "${a%-*-r*.apk}"; done | sort -u | tr '\n' ' ')
dev "cd $tmp && sudo apk add ./*.apk && sudo apk add $names && cd && rm -rf $tmp"
echo "== installed on $target:"
dev "for n in $pkgs; do apk info -e -v \$n 2>/dev/null; done"
echo "(restart zynthian to use it: tools/restart_ui.py or a session restart; --rollback to go back)"
