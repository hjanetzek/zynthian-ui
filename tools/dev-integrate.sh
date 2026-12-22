#!/bin/sh
usage_text='Put a finished feature branch on dev and mark where it ends, so a placement can first sort
dev into one strand per feature on top of main and then check which groups can move further
down (docs/rebasing-onto-upstream.md "Strands").

Usage: dev-integrate.sh [-n FEATURE] BRANCH     fast-forward dev to BRANCH, or cherry-pick BRANCH'"'"'s
                                                own commits onto dev when dev moved on
       dev-integrate.sh -m FEATURE [COMMIT]     mark the commits since the previous marker (up to
                                                COMMIT, default dev'"'"'s head) as FEATURE
       dev-integrate.sh -l [RANGE]              dev'"'"'s commits with their feature (default main..dev)

  -n FEATURE  the feature name (default: the branch name)

A feature marker is a local branch feature/NAME at the last commit of the feature'"'"'s segment on
dev; its commits are those after the previous marker (or main). A feature that comes back later
gets feature/NAME.2, .3, ... The repository config rebase.updateRefs=true moves the markers along
when dev is rebased. Run in the worktree that has dev checked out; its working tree must be clean
(untracked files are fine). Pushes nothing.'
set -eu
usage() { echo "$usage_text"; exit "${1:-0}"; }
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

# marker FEATURE COMMIT: feature/FEATURE, or .N when that name already marks another segment
marker() {
	name=feature/$1 n=1
	while git rev-parse -q --verify "refs/heads/$name" >/dev/null &&
		[ "$(git rev-parse "refs/heads/$name")" != "$(git rev-parse "$2")" ]; do
		n=$((n + 1)) name=feature/$1.$n
	done
	git branch -f "$name" "$2" >/dev/null
	echo "$name"
}

case $mode in
list)
	range=${1:-main..dev}
	marks=$(git for-each-ref --format='%(objectname) %(refname:strip=3)' 'refs/heads/feature/')
	pending=
	for c in $(git rev-list --reverse "$range"); do
		pending="$pending $c"
		f=$(echo "$marks" | awk -v c="$c" '$1 == c { print $2; exit }')
		[ -n "$f" ] || continue
		for p in $pending; do printf '%-30s %s\n' "$f" "$(git log -1 --format='%h %s' "$p")"; done
		pending=
	done
	for p in $pending; do printf '%-30s %s\n' "-" "$(git log -1 --format='%h %s' "$p")"; done
	exit 0 ;;
mark)
	[ $# -le 1 ] || usage 1
	c=$(git rev-parse --verify -q "${1:-dev}^{commit}") || { echo "dev-integrate.sh: no commit ${1:-dev}" >&2; exit 1; }
	echo "$(marker "$feature" "$c") -> $(git rev-parse --short "$c")"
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
	[ "$tip" != "$old" ] || { echo "dev-integrate.sh: $branch has nothing beyond dev"; exit 0; }
	git merge -q --ff-only "$tip"
	how=fast-forward
else
	# the branch's own commits: those not on dev, by patch id too
	picks=$(git rev-list --reverse --cherry-pick --right-only --no-merges "dev...$tip")
	[ -n "$picks" ] || { echo "dev-integrate.sh: $branch has nothing beyond dev"; exit 0; }
	# shellcheck disable=SC2086
	git cherry-pick $picks >/dev/null || {
		echo "dev-integrate.sh: the cherry-pick stopped (conflict): resolve, git cherry-pick --continue," >&2
		echo "then mark it: dev-integrate.sh -m $feature" >&2
		exit 1; }
	how="cherry-picked (dev had moved on: new hashes)"
fi
echo "dev $(git rev-parse --short "$old") -> $(git rev-parse --short dev): $branch, $(git rev-list --count "$old..dev") commit(s), $how; $(marker "$feature" dev)"
