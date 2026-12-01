#!/bin/sh
# Drive a zynthian UI over its websocket (CUIAs, screen state as text) with the zynthian-operator
# skill's client, without installing websocket-client: uv caches it once for every worktree.
#
# Usage: tools/zynctl.sh [--host HOST] [--url URL | --port PORT] [--settle MS] [--full] [STEP...]
#   e.g. tools/zynctl.sh --host localhost --port 8390 chains   (compare VM 2242's websocket)
#        tools/zynctl.sh --url ws://kick-duet.local:8080/zynws "CUIA BACK"   (a device: webconf's bridge)
# The UI websocket listens on localhost only (upstream d108c4a4a): --port reaches it on this machine and
# in our VMs (ZYNTHIAN_UI_WS_BIND=0.0.0.0 there, docs/qemu-testing.md); a device through webconf's
# /zynws bridge (Nura's webconf: port 8080; without --url/--port the client tries ws://HOST/zynws).
# Steps and options: .claude/skills/zynthian-operator/SKILL.md, or tools/zynctl.sh -h.
here=$(cd "$(dirname "$0")" && pwd)
# "cuias" reads the CUIA list from this checkout (zynagent/zynagent_tools.py, upstream 314e5a050), not
# from ~/Zynthian/zynthian-ui (the client's default)
ZYNTHIAN_UI_DIR=${ZYNTHIAN_UI_DIR:-$(cd "$here/.." && pwd)}
export ZYNTHIAN_UI_DIR
exec uv run -q --no-project --with websocket-client python3 \
	"$here/../.claude/skills/zynthian-operator/scripts/zynctl.py" "$@"
