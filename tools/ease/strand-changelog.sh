#!/bin/sh
# Bring the strands' changelog files and the bare-token living docs (upstream-candidates.md,
# upstream-relevance.md: changelog.py bare-docs; together the living commits,
# changelog.py living) up to date after a rewrite of main that strand-place.sh didn't do (an
# upstream rebase, a fixup, a reword): map their commit hashes to the current history and
# optionally add entries. (docs: docs/changelog/README.md)
#
# Usage: strand-changelog.sh [-b BASE] [-e STRAND=TITLE [-c COMMIT...]]...
#   -e STRAND=TITLE  add an entry "today: TITLE" to STRAND's changelog (e.g.
#                    -e "strand/tkabs=rebased onto tomita 0123abcd: conflicts in ..."),
#   -c COMMIT        with the commits (any version: old hashes are mapped) as its lines
#   -b BASE          upstream base (default origin/tomita)
# A scripted `git rebase -i --update-refs` from the first living commit's parent with an exec
# step (changelog.py amend) after each living commit; nothing else changes. Checks that the
# tree changed only in docs/changelog/*.md and the bare-token living docs.
# With the snapshot strands (since 2026-12-15) it runs snapshots.py changelog: the code strands'
# changelog commits as below (STRAND_LINEAR=1), then the docs branch's living docs (upstream.md,
# docs.md, tkfix.md, upstream-candidates.md, upstream-relevance.md) by a new commit there and the docs snapshot again.
set -eu
# the Python the tools run with: $EASE_PYTHON, default uv (no project) when installed, else python3
py=${EASE_PYTHON:-$(command -v uv >/dev/null 2>&1 && echo "uv run --no-project -q python3" || echo python3)}
here=$(cd "$(dirname "$0")" && pwd)
if [ -z "${STRAND_LINEAR:-}" ] && $py "$here/snapshots.py" model; then
	exec $py "$here/snapshots.py" changelog "$@"
fi
changelog="$py $here/changelog.py"
base=origin/tomita
entries=$(git rev-parse --absolute-git-dir)/strand-place-entries
: > "$entries"; cur=
flush() { [ -z "$cur" ] || printf '%s\t%s\t%s\n' "${cur%%=*}" "${cur#*=}" "$ccs" >> "$entries"; }
while getopts b:e:c: o; do
	case $o in
	b) base=$OPTARG ;;
	e) flush; cur=${OPTARG#strand/}; ccs= ;;
	c) [ -n "$cur" ] || { echo "-c needs an -e before it" >&2; exit 2; }; ccs="$ccs $(git rev-parse --verify "$OPTARG^{commit}")" ;;
	*) exit 2 ;;
	esac
done
flush
cl=$($changelog living --base "$base" HEAD)
[ -n "$cl" ] || { echo "no living commits in $base..HEAD" >&2; exit 1; }
first=$(echo "$cl" | head -n1 | cut -d' ' -f1)
bare=$($changelog bare-docs | tr '\n' ' ')  # the bare-token living docs (no spaces, no globs)
notliving=":!docs/changelog/[a-z0-9]*.md $(for f in $bare; do printf ' :!%s' "$f"; done)"
orig=$(git rev-parse HEAD)
PLACE_BEFORE= PLACE_COMMITS= CL_COMMITS=$(echo "$cl" | cut -d' ' -f1 | tr '\n' ' ') \
	CL_EXEC="CHANGELOG_ENTRIES=$entries $changelog amend --base $base" \
	GIT_SEQUENCE_EDITOR="$here/strand-place.sh --edit-todo" git rebase -q -i --update-refs "$first^"
rm -f "$entries"
[ -z "$(git diff --name-only "$orig" HEAD -- . $notliving)" ] ||
	{ echo "WARNING: the tree changed outside the living docs: git diff $orig HEAD" >&2; exit 1; }
other=$(git diff --numstat "$orig" HEAD -- $bare | awk '$1 != $2 { print $3 }')
[ -z "$other" ] || { echo "WARNING: lines added/removed beyond hash remaps in: $other" >&2; exit 1; }
echo "changelogs updated"; git diff --stat "$orig" HEAD | sed 's/^/  /'
