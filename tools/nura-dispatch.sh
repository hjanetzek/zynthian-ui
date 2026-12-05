#!/bin/sh
# CI: start a nura-builds workflow for this commit (repository_dispatch) and wait for its run,
# failing with it (the pattern of hjanetzek/mdt's port/ci/nura-dispatch.sh):
#   zynthian-ui-testing  (push to testing: the zynthian-ui-testing package from this commit)
#   zynthian-ui-release  (push to main: the zynthian-ui package from this commit)
#
#   tools/nura-dispatch.sh EVENT WORKFLOW [ARCHES]
#     EVENT     the repository_dispatch event type
#     WORKFLOW  nura-builds' workflow file that handles it (e.g. zynthian-testing.yml)
#     ARCHES    "all" (default) or a space separated list of aarch64 x86_64 armv7
# Environment: TOKEN (fine-grained PAT on hjanetzek/nura-builds: Contents read and write for the
# dispatch, Actions read to find and watch the run), GITHUB_SHA, GITHUB_STEP_SUMMARY (optional),
# NURA_CANCELLED_OK=1: a cancelled run (superseded by a newer dispatch) doesn't fail this job.
set -e
EVENT="$1"
WORKFLOW="$2"
ARCHES="${3:-all}"
NB=hjanetzek/nura-builds
SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/null}"
[ -n "$EVENT" ] && [ -n "$WORKFLOW" ] || { echo "usage: $0 EVENT WORKFLOW [ARCHES]"; exit 2; }
if [ -z "$TOKEN" ]; then
	echo "::notice::ZYNTHIAN_NURA_DISPATCH_TOKEN not set: no nura-builds $EVENT"
	exit 0
fi
case "$GITHUB_SHA" in
	[0-9a-f][0-9a-f][0-9a-f][0-9a-f]*) ;;
	*) echo "::error::GITHUB_SHA is not a commit sha: '$GITHUB_SHA'"; exit 1 ;;
esac

t0=$(date -u +%Y-%m-%dT%H:%M:%SZ)
resp="$(mktemp)"
code=$(curl -sS -o "$resp" -w '%{http_code}' -X POST -H "Authorization: Bearer $TOKEN" \
	-H "Accept: application/vnd.github+json" "https://api.github.com/repos/$NB/dispatches" \
	-d '{"event_type":"'"$EVENT"'","client_payload":{"ref":"'"$GITHUB_SHA"'","arches":"'"$ARCHES"'"}}')
if [ "$code" != 204 ]; then
	echo "::error::nura-builds dispatch $EVENT: HTTP $code (the token needs Contents: read and write on $NB)"
	cat "$resp"
	exit 1
fi
echo "dispatched $EVENT for $GITHUB_SHA ($ARCHES)"

# Its run: titled "<event> <sha>" (nura-builds' run-name)
export GH_TOKEN="$TOKEN"
run=
for i in $(seq 36); do
	sleep 10
	run=$(gh run list -R "$NB" --workflow "$WORKFLOW" --event repository_dispatch --created ">=$t0" \
		--json databaseId,displayTitle \
		--jq '[.[] | select(.displayTitle | contains("'"$GITHUB_SHA"'"))][0].databaseId // empty') || true
	[ -z "$run" ] || break
done
[ -n "$run" ] || { echo "::error::no nura-builds $EVENT run for $GITHUB_SHA found (the token needs Actions: read)"; exit 1; }
url="https://github.com/$NB/actions/runs/$run"
echo "nura-builds $EVENT for $GITHUB_SHA: $url" | tee -a "$SUMMARY"
if gh run watch "$run" -R "$NB" --exit-status --interval 30 > /dev/null; then
	echo "nura-builds $EVENT done: $url" | tee -a "$SUMMARY"
	exit 0
fi
conclusion=$(gh run view "$run" -R "$NB" --json conclusion --jq .conclusion 2>/dev/null || true)
if [ "$conclusion" = cancelled ] && [ "${NURA_CANCELLED_OK:-0}" = 1 ]; then
	echo "::notice::nura-builds $EVENT was cancelled (superseded by a newer dispatch): $url" | tee -a "$SUMMARY"
	exit 0
fi
echo "::error::nura-builds $EVENT ended '$conclusion': $url"
gh run view "$run" -R "$NB" --log-failed | tail -60 || true
exit 1
