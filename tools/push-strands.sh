#!/bin/sh
usage_text='Push the strand markers to the fork as a stack of draft pull requests ("strand PRs").

Usage: push-strands.sh [-n] [-f] [-b BASE] [-r REMOTE] [-R OWNER/REPO] [STRAND...]

Each marker strand/<name> is pushed as the branch strand/<name> and gets a draft pull request
onto the strand below it; strand upstream'"'"'s goes onto upstream-tomita, a mirror of main'"'"'s base
(git merge-base main origin/tomita). The pull requests are never merged: they show each strand'"'"'s
diff, its changelog and the CI result at its top. Strand order is the order of the markers in history
(strand names are plain words: devtools sits below qt), whichever subset is pushed, so a pull
request always targets the next lower marker; markers not on one line are an error.

  STRAND   markers to push: upstream or strand/upstream (default: all)
  -n       dry run: print what would be done (pushes, pull requests, bodies in $TMPDIR)
  -f       push even while Actions runs other than this tool'"'"'s strand runs are active
  -b BASE  the base commit for upstream-tomita (default: git merge-base main origin/tomita)
  -r       the fork'"'"'s git remote (default hjanetzek)
  -R       the fork on GitHub (default hjanetzek/zynthian-ui); pull requests are only ever
           created there, with base and head in the fork

Per pushed strand:
- the branch is pushed with --force-with-lease against the remote'"'"'s current value (a missing
  branch must still be missing); unchanged branches are skipped;
- running CI of that branch is cancelled first: the tests workflow (.github/workflows/tests.yml,
  in every strand) runs on the push, at the strand'"'"'s top, and reports on the pull request;
- the draft pull request is created if missing, its base corrected if the stack changed, and its
  title and body set from docs/changelog/<name>.md (from the strand'"'"'s tree, else from the top
  marker'"'"'s: upstream'"'"'s file sits in strand docs) plus the strand'"'"'s commit list.

Refuses to run while Actions runs are active in the fork or in OWNER/nura-builds (no pushes while
CI runs), except runs of strand/* and upstream-tomita, which it cancels. Never pushes main or
testing.

Snapshot strands (since 2026-12-15): strand/devtools (main'"'"'s bottom) and strand/docs (its top)
are snapshot commits of the branches devtools and docs, which keep the full history and are never
rewritten. With all markers pushed, those two branches are pushed too (they only grow: a push
that isn'"'"'t a fast-forward is refused), so the snapshots'"'"' devtools@<hash> / docs@<hash> resolve in
the fork; their strand PRs name the branch.'
set -eu

remote=hjanetzek
repo=hjanetzek/zynthian-ui
base=
dry=
force=
while getopts "nfb:r:R:h" opt; do
	case $opt in
		n) dry=1 ;;
		f) force=1 ;;
		b) base=$OPTARG ;;
		r) remote=$OPTARG ;;
		R) repo=$OPTARG ;;
		h) printf '%s\n' "$usage_text"; exit 0 ;;
		*) printf '%s\n' "$usage_text" >&2; exit 1 ;;
	esac
done
shift $((OPTIND - 1))

mirror=upstream-tomita
owner=${repo%%/*}
url=https://github.com/$repo
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
[ -z "$dry" ] || { tmp=${TMPDIR:-/tmp}/push-strands; mkdir -p "$tmp"; trap - EXIT; }

die() { echo "push-strands: $*" >&2; exit 1; }
run() { if [ -n "$dry" ]; then echo "would: $*"; else "$@"; fi; }

# All markers in their order in history (bottom first): by the number of commits below them; the
# loop further down checks that each contains the one before it (one line)
all=$(git for-each-ref --format='%(refname:short)' 'refs/heads/strand/*' | while read -r m; do
	echo "$(git rev-list --count "$m") $m"; done | sort -n | cut -d' ' -f2)
[ -n "$all" ] || die "no strand/* markers"
[ -z "$(git for-each-ref --format='%(objectname)' 'refs/heads/strand/*' | sort | uniq -d)" ] ||
	die "two strand markers at the same commit"
top=$(echo "$all" | tail -n 1)

# The markers to push, as full names
sel=
for a in "$@"; do
	a=${a#strand/}
	m=$(echo "$all" | grep -Fx "strand/$a" || true)
	[ "$(echo "$m" | grep -c .)" = 1 ] || die "no single marker for $a: ${m:-none}"
	sel="$sel $m"
done
[ -n "$sel" ] || sel=$(echo "$all" | tr '\n' ' ')

# Never main or testing; the markers must form one linear stack on the base
[ -n "$base" ] || base=$(git merge-base main origin/tomita)
base=$(git rev-parse --verify "$base^{commit}")
prev=$base
for m in $all; do
	case $m in strand/main|strand/testing) die "refusing marker $m" ;; esac
	git merge-base --is-ancestor "$prev" "$m" || die "$m doesn't contain the strand below it"
	prev=$m
done

# No pushes while CI runs, except our own strand runs (cancelled below anyway)
active_runs() { # REPO: "id branch" of every run that isn't completed
	gh run list -R "$1" -L 100 --json databaseId,headBranch,status \
		-q '.[] | select(.status != "completed") | "\(.databaseId) \(.headBranch)"'
}
own=$(active_runs "$repo")
other=$(echo "$own" | grep -vE " (strand/|$mirror\$)" | grep . || true)
nb=$(active_runs "$owner/nura-builds" || true)
if [ -n "$other$nb" ] && [ -z "$force" ]; then
	echo "Actions runs active (no pushes while CI runs; -f to push anyway):" >&2
	[ -z "$other" ] || echo "$other" | sed "s|^|  $repo |" >&2
	[ -z "$nb" ] || echo "$nb" | sed "s|^|  $owner/nura-builds |" >&2
	exit 1
fi

cancel_runs() { # BRANCH: cancel its active runs (concurrency per strand, cancel in progress)
	echo "$own" | while read -r id br; do
		[ "$br" = "$1" ] || continue
		run gh run cancel -R "$repo" "$id" >/dev/null || true
	done
}

push_ref() { # LOCAL-COMMIT BRANCH: force-push with a lease on the remote's current value
	new=$(git rev-parse "$1")
	cur=$(git ls-remote "$remote" "refs/heads/$2" | cut -f1)
	if [ "$cur" = "$new" ]; then echo "$2: up to date ($(git rev-parse --short "$new"))"; return; fi
	echo "$2: ${cur:-new} -> $new"
	cancel_runs "$2"
	run git push --force-with-lease="refs/heads/$2:$cur" "$remote" "$new:refs/heads/$2"
}

push_ref "$base" "$mirror"

# The branches behind the snapshot strands: fast-forward only (never rewritten)
if [ $# -eq 0 ]; then
	for b in devtools docs; do
		git show-ref -q --verify "refs/heads/$b" || continue
		cur=$(git ls-remote "$remote" "refs/heads/$b" | cut -f1)
		if [ -n "$cur" ] && ! git merge-base --is-ancestor "$cur" "$b" 2>/dev/null; then
			die "$b on $remote isn't an ancestor of the local $b (the branch is never rewritten)"
		fi
		[ "$cur" = "$(git rev-parse "$b")" ] && { echo "$b: up to date"; continue; }
		echo "$b: ${cur:-new} -> $(git rev-parse "$b")"
		run git push "$remote" "refs/heads/$b:refs/heads/$b"
	done
fi

# Markdown for a PR body: links to the fork, no cross-references or mentions (strand_pr_body.py)
here=$(cd "$(dirname "$0")" && pwd)
body_md() { # DIR BRANCH REF
	python3 -I "$here/strand_pr_body.py" "$1" "$2" "$3" "$top" "$url"
}

prs=$(gh pr list -R "$repo" --state open -L 100 --json number,headRefName,baseRefName \
	-q '.[] | "\(.number) \(.headRefName) \(.baseRefName)"')

below=$mirror
for m in $all; do
	this_below=$below
	below=$m
	echo " $sel " | grep -q " $m " || continue
	name=${m#strand/}
	push_ref "$m" "$m"

	# Changelog: the strand's own tree, else the top marker's (upstream's file is in strand docs)
	cl=docs/changelog/$name.md
	clref=$m
	git cat-file -e "$m:$cl" 2>/dev/null || clref=$top
	clbranch=$m
	[ "$clref" = "$m" ] || clbranch=$top
	if git cat-file -e "$clref:$cl" 2>/dev/null; then
		git show "$clref:$cl" > "$tmp/cl"
	else
		printf '# Changelog: %s\n\n(no changelog file)\n' "$name" > "$tmp/cl"
	fi
	what=$(sed -n '1s/^# Changelog: [^,]*, *//p' "$tmp/cl")
	title="strand $name: ${what:-$name}"
	bnn=${this_below#strand/}
	{
		printf '> [!CAUTION]\n> **Draft, not for merging.** Strand %s (`%s`) of the Qt port'"'"'s `main`, onto ' "$name" "$m"
		if [ "$this_below" = "$mirror" ]; then
			printf '`%s` (main'"'"'s base on upstream tomita, %s).' "$mirror" "$(git rev-parse --short=9 "$base")"
		else
			printf 'strand %s (`%s`).' "$bnn" "$this_below"
		fi
		snap=$(git log -1 --format=%B "$m" | grep -o "\(devtools\|docs\)@[0-9a-f]\{40\}" | head -n 1 || true)
		[ -z "$snap" ] || printf '\n> A snapshot commit of the branch `%s` at %s (its history is on that branch).' "${snap%@*}" "${snap#*@}"
		printf '\n> Updated automatically by `tools/push-strands.sh` from [docs/changelog/%s.md](%s/blob/%s/docs/changelog/%s.md); edits here are overwritten.\n\n' \
			"$name" "$url" "$clbranch" "$name"
		body_md docs/changelog "$clbranch" "$clref" < "$tmp/cl"
		printf '\n\n## Commits (%s)\n\n' "$(git rev-list --count "$this_below..$m" 2>/dev/null || git rev-list --count "$base..$m")"
		lb=$this_below
		[ "$lb" != "$mirror" ] || lb=$base
		git log --reverse --format='- %h %s' --abbrev=9 "$lb..$m" | body_md . "$m" "$m"
		echo
	} > "$tmp/body-$name.md"
	# GitHub's limit is 65536 characters
	if [ "$(wc -c < "$tmp/body-$name.md")" -gt 64000 ]; then
		head -c 63000 "$tmp/body-$name.md" > "$tmp/b" && printf '\n\n… (truncated)\n' >> "$tmp/b"
		mv "$tmp/b" "$tmp/body-$name.md"
	fi

	pr=$(echo "$prs" | awk -v h="$m" '$2 == h { print $1 " " $3 }')
	if [ -z "$pr" ]; then
		echo "$m: new draft PR onto $this_below: $title"
		run gh pr create -R "$repo" --draft --base "$this_below" --head "$m" \
			--title "$title" --body-file "$tmp/body-$name.md"
	else
		set -- $pr
		if [ "$2" != "$this_below" ]; then
			echo "$m: PR #$1 base $2 -> $this_below"
			run gh pr edit -R "$repo" "$1" --base "$this_below" >/dev/null
		fi
		echo "$m: PR #$1 title and body"
		run gh pr edit -R "$repo" "$1" --title "$title" --body-file "$tmp/body-$name.md" >/dev/null
	fi
done

# Pull requests of strands that no longer exist (removed or renamed markers)
echo "$prs" | while read -r n h b; do
	case $h in strand/*) ;; *) continue ;; esac
	echo "$all" | grep -qx "$h" || echo "note: PR #$n ($h) has no local marker any more; close it by hand"
done
[ -z "$dry" ] || echo "bodies in $tmp"
