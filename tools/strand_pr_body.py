#!/usr/bin/env python3
"""Markdown from the repository for a strand PR's body (tools/push-strands.sh).

Usage: strand_pr_body.py DIR BRANCH REF FALLBACK URL < markdown > markdown

- Relative links become links to the fork's files: URL/blob/BRANCH/DIR/<path> if the file exists
  at REF, else URL/blob/FALLBACK/<path> (the top marker, which has all docs).
- Hashes in backticks that are ancestors of REF become commit links in the fork.
- Issue references (#123, owner/repo#123), GitHub issue/PR URLs of other repositories and
  @mentions are put in code spans: a draft PR in the fork must not cross-reference upstream
  issues or notify anyone.
"""
import re
import subprocess
import sys


def git_ok(*args):
	return subprocess.run(["git", *args], capture_output=True).returncode == 0


def norm(path):
	parts = []
	for p in path.split("/"):
		if p == "..":
			if parts:
				parts.pop()
		elif p not in ("", "."):
			parts.append(p)
	return "/".join(parts)


def main():
	fdir, branch, ref, fallback, url = sys.argv[1:6]
	fork = url.rstrip("/").split("/")[-2]
	foreign = re.compile(r"https?://github\.com/(?!%s/)[^/\s)]+/[^/\s)]+/(?:issues|pull|discussions)/[0-9]+\S*" % re.escape(fork))

	def link(m):
		text, target = m.group(1), m.group(2)
		if foreign.fullmatch(target):
			return f"{text} (`{target}`)"
		if re.match(r"[a-z]+:|#", target):
			return m.group(0)
		path, _, frag = target.partition("#")
		path = norm(fdir + "/" + path)
		at = branch if git_ok("cat-file", "-e", f"{ref}:{path}") else fallback
		frag = "#" + frag if frag else ""
		return f"{text}({url}/blob/{at}/{path}{frag})"

	def commit(m):
		h = m.group(1)
		if git_ok("merge-base", "--is-ancestor", h, ref):
			return f"[`{h}`]({url}/commit/{h})"
		return m.group(0)

	out = []
	for part in re.split(r"(`[^`\n]*`)", sys.stdin.read()):
		if len(part) > 1 and part.startswith("`"):
			out.append(re.sub(r"^`([0-9a-f]{7,40})`$", commit, part))
			continue
		part = re.sub(r"(\[[^\]]*\])\(([^)\s]+)\)", link, part)
		part = re.sub(r"(?<![`(])" + foreign.pattern, lambda m: f"`{m.group(0)}`", part)
		part = re.sub(r"(?<![\w`/])((?:[\w.-]+/[\w.-]+)?#[0-9]+\b|@[A-Za-z0-9][\w-]*)", r"`\1`", part)
		out.append(part)
	sys.stdout.write("".join(out))


if __name__ == "__main__":
	main()
