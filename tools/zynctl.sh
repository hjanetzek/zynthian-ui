#!/bin/sh
# Drive a zynthian UI over its websocket (CUIAs, screen state as text) with the zynthian-operator
# skill's client, without installing websocket-client: uv caches it once for every worktree.
#
# Usage: tools/zynctl.sh [--host HOST] [--url URL | --port PORT | --vm NAME] [--settle MS] [--full] [STEP...]
#   e.g. tools/zynctl.sh --host localhost --port 8390 chains   (compare VM 2242's websocket)
#        tools/zynctl.sh --vm NAME chains   (an overlay VM, tools/vm_new.sh, Nura or Arch: its websocket
#        port from NAME/vm.env, WS_PORT: Nura 8600+N, Arch 9000+N)
#        tools/zynctl.sh --url ws://kick-duet.local:8080/zynws BACK   (a device: webconf's bridge)
# The UI websocket listens on localhost only (upstream d108c4a4a): --port reaches it on this machine and
# in our VMs (ZYNTHIAN_UI_WS_BIND=0.0.0.0 there, docs/qemu-testing.md); a device through webconf's
# /zynws bridge (Nura's webconf: port 8080; without --url/--port the client tries ws://HOST/zynws).
# A step is the bare CUIA name (BACK, SCREEN_ADMIN, REBOOT:CONFIRM), not "CUIA BACK": a space makes it one
# unknown CUIA name, which the Qt UI shows as "…: not in the Qt UI yet".
# Steps and options: .claude/skills/zynthian-operator/SKILL.md, or tools/zynctl.sh -h.
here=$(cd "$(dirname "$0")" && pwd)
# "cuias" reads the CUIA list from this checkout (zynagent/zynagent_tools.py, upstream 314e5a050), not
# from ~/Zynthian/zynthian-ui (the client's default)
ZYNTHIAN_UI_DIR=${ZYNTHIAN_UI_DIR:-$(cd "$here/.." && pwd)}
export ZYNTHIAN_UI_DIR
# --vm NAME (or --vm=NAME): --host localhost --port WS_PORT of the overlay's vm.env
first=1 vm=
for a do
	[ $first = 0 ] || { set --; first=0; }
	if [ "$vm" = next ]; then vm=$a; continue; fi
	case $a in
		--vm) vm=next; continue ;;
		--vm=*) vm=${a#--vm=}; continue ;;
	esac
	set -- "$@" "$a"
done
if [ -n "$vm" ]; then
	[ "$vm" != next ] || { echo "--vm: a VM name" >&2; exit 1; }
	case $vm in */*) d=$vm ;; *) d=${ZYN_VM_BASE:-${NURA_QEMU_DRIVE:-/mnt/ssd860/qemu}}/$vm ;; esac
	if grep -qsx 'DISTRO=zynthianos' "$d/vm.env"; then
		# ZynthianOS (tools/vm_new.sh --distro zynthianos): webconf's /zynws bridge on WEB_PORT
		web=$(sed -n 's/^WEB_PORT=//p' "$d/vm.env" | head -n 1)
		set -- --url "ws://127.0.0.1:$web/zynws" "$@"
	else
		ws=$(sed -n 's/^WS_PORT=//p' "$d/vm.env" 2>/dev/null | head -n 1)
		[ -n "$ws" ] || { echo "--vm $vm: no VM ($d/vm.env)" >&2; exit 1; }
		set -- --host localhost --port "$ws" "$@"
	fi
fi
exec uv run -q --no-project --with websocket-client python3 \
	"$here/../.claude/skills/zynthian-operator/scripts/zynctl.py" "$@"
