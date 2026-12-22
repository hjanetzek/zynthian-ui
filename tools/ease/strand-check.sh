#!/bin/sh
# Check the strand stack: BASE < strand branches (in order) <= TOP, linear (no merges), no empty
# commits, and the changelog commits (docs: docs/changelog/README.md):
#  - each strand ends with its changelog commit (docs/changelog/<name>.md); exempt are the
#    strands in $STRAND_CHANGELOG_EXEMPT (default: strand/upstream, whose changelog commit is
#    in docs, below docs' own);
#  - a commit that touches a docs/changelog/<name>.md file touches only that file;
#  - each changelog file is touched by exactly one commit (the living changelog commit);
#  - the bare-token living docs (changelog.py bare-docs: docs/upstream-candidates.md,
#    docs/upstream-relevance.md) likewise: one commit each, touching only its file (changelog.py
#    amend finds them by that).
# Snapshot strands (since 2026-12-15; snapshots.py): strand/devtools (bottom) and strand/docs (top)
# are snapshot commits of the branches devtools and docs (and between rebases a "devtools: update
# to devtools@..." commit below the docs snapshot). They are exempt from the changelog rules
# (their changelogs and the bare-token living docs are on the branches, append-only), and
# `snapshots.py check` verifies that each snapshot's tree is its branch commit's delta.
# Usage: strand-check.sh BASE TOP [STRAND_BRANCH...]
#   without STRAND_BRANCHes: all local strand/* markers in their order in history (strand names
#   are plain words, the order comes from history: devtools sits below qt), e.g. strand-check.sh origin/tomita main
set -eu
# the Python the tools run with: $EASE_PYTHON, default uv (no project) when installed, else python3
py=${EASE_PYTHON:-$(command -v uv >/dev/null 2>&1 && echo "uv run --no-project -q python3" || echo python3)}
base=$1 top=$2; shift 2
if [ $# -eq 0 ]; then
	# the markers by the number of commits below them; the loop below checks they are on one line
	set -- $(git for-each-ref --format='%(refname:short)' 'refs/heads/strand/*' | while read -r m; do
		echo "$(git rev-list --count "$m") $m"; done | sort -n | cut -d' ' -f2)
	[ $# -gt 0 ] || { echo "no strand/* markers"; exit 1; }
fi
here=$(cd "$(dirname "$0")" && pwd)
snap="$py $here/snapshots.py"
bare=$($py "$here/changelog.py" bare-docs | tr '\n' ' ')
snapmode= skip=
if $snap model; then
	snapmode=1
	exempt=${STRAND_CHANGELOG_EXEMPT-strand/upstream strand/devtools strand/docs}
	# the snapshot and update commits: not living commits, whatever they touch
	skip=$(git log --format='%H %s' "$base..$top" | awk '/^[0-9a-f]+ (devtools: snapshot of the devtools branch|docs: snapshot of the docs branch|devtools: update to devtools@)/ { print $1 }')
else
	exempt=${STRAND_CHANGELOG_EXEMPT-strand/upstream}
fi
prev=$base; ok=1
[ -z "$(git rev-list --merges "$base..$top")" ] || { echo "merge commits in $base..$top"; ok=0; }
empty=$(git log --format='%H %T %P' "$base..$top" | while read -r h t p; do
	[ "$t" != "$(git rev-parse "$p^{tree}")" ] || echo "$h"; done)
[ -z "$empty" ] || { echo "empty commits: $empty"; ok=0; }
# commits touching changelog files: "<hash> <number of files> <changelog files...>"
cl=$(git log --format=%x00%H --name-only --no-renames "$base..$top" | awk -v skip="$skip" -v bare="$bare" '
	BEGIN { n = split(skip, x, "\n"); for (i = 1; i <= n; i++) sk[x[i]] = 1
		n = split(bare, x, " "); for (i = 1; i <= n; i++) bd[x[i]] = 1 }
	function flush() { if (h != "" && c != "" && !(h in sk)) print h, n, c }
	/^\x00/ { flush(); h = substr($0, 2); n = 0; c = ""; next }
	NF { n++; if ($0 ~ /^docs\/changelog\/[a-z0-9][a-z0-9-]*\.md$/ || ($0 in bd)) c = c " " $0 }
	END { flush() }')
bad=$(echo "$cl" | awk 'NF && ($2 != 1 || NF != 3) { print $1 }')
[ -z "$bad" ] || { echo "commits touching a living doc (changelog, $bare) and more: $bad"; ok=0; }
dup=$(echo "$cl" | awk 'NF { print $3 }' | sort | uniq -d)
[ -z "$dup" ] || { echo "living docs with more than one commit: $dup"; ok=0; }
for s in "$@"; do
	if git merge-base --is-ancestor "$prev" "$s" && git merge-base --is-ancestor "$s" "$top"; then
		file=docs/changelog/${s#strand/}.md; note=
		if echo " $exempt " | grep -q " $s "; then
			note="(changelog exempt$(echo "$cl" | grep -q " $file\$" && echo ", file in $(echo "$cl" | awk -v f="$file" '$3 == f { print substr($1, 1, 9) }')" || true))"
		elif [ "$(echo "$cl" | awk -v f="$file" '$3 == f { print $1 }')" = "$(git rev-parse "$s")" ]; then
			note="ends with its changelog"
		else
			note="DOES NOT END WITH ITS CHANGELOG ($file)"; ok=0
		fi
		printf '%-28s %4d commits  %s\n' "$s" "$(git rev-list --count "$prev..$s")" "$note"
	else
		echo "$s is not stacked on $prev / below $top"; ok=0
	fi
	prev=$s
done
printf '%-28s %4d commits above the last strand\n' "$top" "$(git rev-list --count "$prev..$top")"
if [ -n "$snapmode" ]; then
	out=$($snap check "$top") || ok=0
	echo "$out" | sed 's/^/snapshot: /'
	[ "$(git rev-parse strand/docs)" = "$(git rev-parse "$top")" ] || [ -n "$*" ] ||
		echo "note: $top is $(git rev-list --count "strand/docs..$top") commits above strand/docs (main's top)"
fi
[ $ok = 1 ] && echo "ok" || { echo "FAILED"; exit 1; }
