#!/bin/sh
usage_text='Put a finished feature branch on dev and record which feature its commits belong to, so a
placement can first sort dev into one strand per feature on top of main and then check which
groups can move further down (docs/rebasing-onto-upstream.md "Strands").

Usage: dev-integrate.sh [-n FEATURE] BRANCH          fast-forward dev to BRANCH, or cherry-pick
                                                     BRANCH'"'"'s own commits onto dev when dev moved on
       dev-integrate.sh -m FEATURE COMMIT|RANGE...   only record FEATURE for commits already on dev
       dev-integrate.sh -l [RANGE]                   dev'"'"'s commits with their feature (default main..dev)

  -n FEATURE  the feature name to record (default: the branch name)

The feature is a git note in refs/notes/features ("feature: NAME"); the repository config
(notes.rewriteRef, notes.rewrite.rebase/amend) carries it through rebases and amends, and
notes.displayRef shows it in git log. Run in the worktree that has dev checked out; its working
tree must be clean (untracked files are fine). Pushes nothing.'
set -eu
usage() { echo "$usage_text"; exit "${1:-0}"; }
ref=refs/notes/features
feature= mode=integrate
while getopts n:m:lh o; do
	case $o in
		n) feature=$OPTARG ;;
		m) feature=$OPTARG mode=mark ;;
		l) mode=list ;;
		h) usage ;;
		*) usage 1 ;;
	esac
done
shift $((OPTIND - 1))

mark() { # COMMIT...: record $feature
	for c do git notes --ref=$ref add -f -m "feature: $feature" "$c" >/dev/null; done
}
commits() { # ARG: a commit or a range (A..B)
	case $1 in *..*) git rev-list --reverse "$1" ;; *) git rev-parse --verify -q "$1^{commit}" ;; esac
}

case $mode in
list)
	for c in $(git rev-list --reverse "${1:-main..dev}"); do
		f=$(git notes --ref=$ref show "$c" 2>/dev/null | sed -n 's/^feature: //p' | head -n 1)
		printf '%-28s %s\n' "${f:--}" "$(git log -1 --format='%h %s' "$c")"
	done
	exit 0 ;;
mark)
	[ $# -ge 1 ] || usage 1
	for a do
		cs=$(commits "$a") || { echo "dev-integrate.sh: no commit $a" >&2; exit 1; }
		# shellcheck disable=SC2086
		mark $cs
	done
	echo "feature $feature recorded on $(for a do commits "$a"; done | wc -l) commit(s)"
	exit 0 ;;
esac

[ $# -eq 1 ] || usage 1
branch=$1
feature=${feature:-$branch}
[ "$(git branch --show-current)" = dev ] || { echo "dev-integrate.sh: dev isn't checked out here" >&2; exit 1; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || {
	echo "dev-integrate.sh: the working tree has changes" >&2; exit 1; }
tip=$(git rev-parse --verify -q "$branch^{commit}") || { echo "dev-integrate.sh: no branch $branch" >&2; exit 1; }
old=$(git rev-parse dev)
if git merge-base --is-ancestor dev "$tip"; then
	new=$(git rev-list --reverse "$old..$tip")
	[ -n "$new" ] || { echo "dev-integrate.sh: $branch has nothing beyond dev"; exit 0; }
	git merge -q --ff-only "$tip"
	how=fast-forward
else
	# the branch's own commits: those not on dev, by patch id too
	picks=$(git rev-list --reverse --cherry-pick --right-only --no-merges "dev...$tip")
	[ -n "$picks" ] || { echo "dev-integrate.sh: $branch has nothing beyond dev"; exit 0; }
	# shellcheck disable=SC2086
	git cherry-pick $picks >/dev/null || {
		echo "dev-integrate.sh: the cherry-pick stopped (conflict): resolve and git cherry-pick --continue," >&2
		echo "then record the feature: dev-integrate.sh -m $feature $old..dev" >&2
		exit 1; }
	new=$(git rev-list --reverse "$old..dev")
	how="cherry-picked (dev had moved on: new hashes)"
fi
# shellcheck disable=SC2086
mark $new
echo "dev $(git rev-parse --short "$old") -> $(git rev-parse --short dev): $branch, $(echo "$new" | wc -l) commit(s), $how; feature $feature recorded"
