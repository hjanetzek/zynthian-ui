#!/bin/sh
# Move commits of the current branch to the end of a strand, before the strand's changelog commit,
# and add an entry for them to the strand's changelog (docs:
# docs/rebasing-onto-upstream.md "Strands", docs/changelog/README.md).
# With the snapshot strands (since 2026-12-15, snapshots.py): STRAND may also be devtools or docs
# (the commits are appended to that branch, the snapshots at main's top made again); after a code
# strand placement the docs branch's hashes are remapped and the docs snapshot made again.
#
# Usage: strand-place.sh [-n | -m TITLE] [-b BASE] STRAND_BRANCH COMMIT...
#   STRAND_BRANCH  the branch that marks the strand's last commit (e.g. strand/loadopt); it
#                  and every strand branch above it are moved along (git rebase --update-refs)
#   COMMIT         commits above STRAND_BRANCH, in the order they should get
#   -m TITLE       the changelog entry's title (default: the first commit's subject, "+ N more")
#   -n             no changelog entry
#   -b BASE        upstream base (default origin/tomita)
# The commits go before the strand's changelog block (the changelog commits at the strand's top:
# its own, and in docs also upstream's); a strand without one (upstream) gets them at
# its end. The entry (today's date, TITLE, one line per commit) goes into
# docs/changelog/<name>.md, wherever its changelog commit is (upstream's is in docs).
# Every living commit in the rebased range (the changelog commits and the commits of the
# bare-token living docs, changelog.py living / bare-docs: upstream-candidates.md, upstream-relevance.md) gets its commit hashes remapped to the rewritten history
# below it (changelog.py amend, an exec step after it), so the files stay correct.
# Non-interactive (GIT_SEQUENCE_EDITOR is this script's editor mode). Checks afterwards that the
# tree changed only in docs/changelog/*.md and the bare-token living docs (everything else: a
# pure reorder, main's CI result stays the same) and that only the strand's changelog file got
# new lines (the others, the bare-token docs included: remapped hashes only).
# On a conflict: resolve, `git rebase --continue` (the exec steps and the entry still run), then
# check by hand: git diff <old HEAD> HEAD -- . ':!docs/changelog/'.
# The strand branches must not be checked out in another worktree (--update-refs skips those).
# Every other local branch inside the rebased range moves too (backup branches!): use tags.
set -eu
# the Python the tools run with: $EASE_PYTHON, default uv (no project) when installed, else python3
py=${EASE_PYTHON:-$(command -v uv >/dev/null 2>&1 && echo "uv run --no-project -q python3" || echo python3)}
self=$(cd "$(dirname "$0")" && pwd)/$(basename "$0")
changelog="$py $(dirname "$self")/changelog.py"
if [ "${1:-}" = --edit-todo ]; then
	# editor mode: $2 = todo file; from the environment: PLACE_BEFORE (a commit, or the line
	# "update-ref refs/heads/<strand>"), PLACE_COMMITS, CL_COMMITS (exec CL_EXEC after these)
	todo=$2; tmp=$todo.place
	awk -v before="$PLACE_BEFORE" -v list="$PLACE_COMMITS" -v cls="$CL_COMMITS" -v ex="$CL_EXEC" '
		BEGIN { n = split(list, cs, " "); m = split(cls, cl, " ") }
		function pre(a, b) { return index(a, b) == 1 || index(b, a) == 1 }
		function wanted(h,   i) { for (i = 1; i <= n; i++) if (pre(cs[i], h)) return i; return 0 }
		function iscl(h,   i) { for (i = 1; i <= m; i++) if (pre(cl[i], h)) return 1; return 0 }
		function isbefore(line,   f) { split(line, f, " "); return line == before || (f[1] == "pick" && before !~ / / && pre(before, f[2])) }
		NR == FNR { if ($1 == "pick" && (k = wanted($2))) moved[k] = $0; next }
		$1 == "pick" && wanted($2) { next }
		n && isbefore($0) { for (i = 1; i <= n; i++) if (i in moved) print moved[i]; found = 1 }
		{ print }
		$1 == "pick" && iscl($2) { print "exec " ex }
		END { if (n && !found) { print "strand-place: no place \"" before "\" in the todo list" > "/dev/stderr"; exit 1 } }
	' "$todo" "$todo" > "$tmp" && mv "$tmp" "$todo"
	exit 0
fi
# Snapshot strands (since 2026-12-15): devtools and docs are branches with snapshot commits on main
# (snapshots.py). Placing into devtools or docs appends to the branch; into a code strand: this
# script's linear mode (STRAND_LINEAR=1), then the docs branch's hashes and the docs snapshot again.
snap="$py $(dirname "$self")/snapshots.py"
snapmode=
[ -n "${STRAND_LINEAR:-}" ] || ! $snap model || snapmode=1
title= noentry= base=origin/tomita
while getopts nm:b: o; do
	case $o in n) noentry=1 ;; m) title=$OPTARG ;; b) base=$OPTARG ;; *) exit 2 ;; esac
done
shift $((OPTIND - 1))
ref=${1:?usage: strand-place.sh [-n | -m TITLE] [-b BASE] STRAND_BRANCH COMMIT...}; shift
[ $# -gt 0 ] || { echo "no commits given" >&2; exit 1; }
if [ -n "$snapmode" ]; then
	case ${ref#strand/} in
	devtools|docs)
		if [ -n "$noentry" ]; then exec $snap "${ref#strand/}" -n "$@"
		elif [ -n "$title" ]; then exec $snap "${ref#strand/}" -m "$title" "$@"
		else exec $snap "${ref#strand/}" "$@"; fi ;;
	esac
fi
git rev-parse -q --verify "refs/heads/$ref" >/dev/null || { echo "no branch $ref" >&2; exit 1; }
commits=""
for c in "$@"; do
	full=$(git rev-parse --verify "$c^{commit}")
	git merge-base --is-ancestor "$ref" "$full" && [ "$(git rev-parse "$ref")" != "$full" ] ||
		{ echo "$c is not above $ref" >&2; exit 1; }
	commits="$commits $full"
done
name=${ref#strand/}; clfile=docs/changelog/$name.md
cl=$($changelog list --base "$base" HEAD)
clcommits=$($changelog living --base "$base" HEAD | cut -d' ' -f1 | tr '\n' ' ')
# the strand's changelog block: the changelog commits at its top (walking down from the marker)
first= c=$(git rev-parse "$ref")
while [ -n "$cl" ] && echo "$cl" | grep -q "^$c "; do first=$c; c=$(git rev-parse "$c^"); done
if [ -n "$first" ]; then before=$first start=$first^; else before="update-ref refs/heads/$ref" start=$ref^; fi
echo "$cl" | grep -q " $clfile\$" || { [ -n "$noentry" ] || echo "note: no changelog commit for $clfile: no entry" >&2; noentry=1; }
entries=$(git rev-parse --absolute-git-dir)/strand-place-entries
: > "$entries"
if [ -z "$noentry" ]; then
	set -- $commits
	[ -n "$title" ] || { title=$(git log -1 --format=%s "$1"); [ $# -eq 1 ] || title="$title (+ $(($# - 1)) more)"; }
	printf '%s\t%s\t%s\n' "$name" "$title" "$commits" > "$entries"
fi
bare=$($changelog bare-docs | tr '\n' ' ')  # the bare-token living docs (no spaces, no globs)
notliving=":!docs/changelog/[a-z0-9]*.md $(for f in $bare; do printf ' :!%s' "$f"; done)"
orig=$(git rev-parse HEAD)
PLACE_BEFORE=$before PLACE_COMMITS=$commits CL_COMMITS=$clcommits \
	CL_EXEC="CHANGELOG_ENTRIES=$entries $changelog amend --base $base" \
	GIT_SEQUENCE_EDITOR="$self --edit-todo" git rebase -q -i --update-refs "$start"
rm -f "$entries"
# checks: outside the living docs a pure reorder; in them only remaps, plus the new entry
[ -z "$(git diff --name-only "$orig" HEAD -- . $notliving)" ] ||
	{ echo "WARNING: the tree changed outside the living docs (conflict resolved differently?): git diff $orig HEAD" >&2; exit 1; }
other=$(git diff --numstat "$orig" HEAD -- docs/changelog/ $bare |
	awk -v f="$clfile" -v e="$noentry" '($3 != f || e) && $1 != $2 { print $3 }')
[ -z "$other" ] || { echo "WARNING: lines added/removed beyond hash remaps in: $other" >&2; exit 1; }
echo "placed at the end of $ref${first:+ (before its changelog block)}; tree unchanged outside the living docs"
[ -z "$snapmode" ] || $snap refresh -b "$base"
git diff --stat "$orig" HEAD -- docs/changelog/ $bare | sed 's/^/  /'
