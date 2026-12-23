#!/bin/bash
usage_text='Build a performance (a snapshot) from a spec inside a running zynthian, verify it and save it
(tools/performance/README.md, .claude/skills/zynthian-performance/SKILL.md).

Usage: make_performance.sh [-c CONFIG] [-H HOST] [-u USER] [-P PORT] [-V | --vm NAME | -L]
                           [--dry-run] [-o OUT.zss] [--install BANK] [--enable] [--keep]
                           [-t TIMEOUT] [--wait SECONDS] [--result FILE] SPEC.yaml|SPEC.json

  --dry-run       only validate the spec against what is installed (plugins, ZM kinds, enabled
                  engines, the controller symbols of LV2 plugins); builds nothing, saves nothing
  -o OUT.zss      copy the snapshot to this file here (default: SPEC with .zss next to it)
  --install BANK  also put it into the target'"'"'s snapshot bank BANK (my-data/snapshots/BANK) as
                  NNN-<name>.zss: the next free number, or the number a snapshot of that name has
  --enable        enable the plugins the spec needs that are installed but disabled
  --keep          leave the snapshot on the target only (/tmp/make_performance-<name>.zss)
  -t TIMEOUT      seconds for the whole build (default 300)
  --wait SECONDS  how long each step waits for processes, per-note, sources, JACK (default 30)
  --result FILE   also write make_performance.py'"'"'s result (JSON: checks, errors, warnings, ids, missing,
                  failed: verify | build | missing) to FILE here (tests/scenarios reads it)

The target: the desktop'"'"'s local zynthian (-H localhost -u $USER), a VM (--vm NAME, tools/vm_new.sh),
a device (-H HOST -u USER, default from the pmbootstrap config), as tools/zyninject.sh; -L (--local):
the zynthian of this machine without SSH (inside a VM or CI container; passwordless sudo).
The spec: YAML (converted to JSON here with PyYAML) or JSON. Exit code 0 when built, verified and
saved; 1 when built but a verification check failed (the list of problems, nothing saved); 2 when it
did not build or run (the spec, a build step, the target, zyninject; the list of problems); 3 when
plugins the spec needs are not installed (nothing built; the line "missing: [...]" names them).'
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tools=$(dirname "$here")
# Exit code 1 is the verification's alone: any other failure (an option, the target, scp, zyninject, a
# command under set -e) is 2, "didn't run"
tmp= check_failed=0
trap 'rc=$?; [ -z "$tmp" ] || rm -rf "$tmp"; [ "$rc" != 1 ] || [ "$check_failed" = 1 ] || rc=2; exit "$rc"' EXIT

dry=0 out= install= enable=0 keep=0 timeout=300 wait=30 result=
common=()
spec=
while [ $# -gt 0 ]; do
	case $1 in
		--dry-run|-n) dry=1 ;;
		-o) out=$2; shift ;;
		--install) install=$2; shift ;;
		--enable) enable=1 ;;
		--keep) keep=1 ;;
		-t) timeout=$2; shift ;;
		--wait) wait=$2; shift ;;
		--result) result=$2; shift ;;
		--vm|-c|-H|-u|-P) common+=("$1" "$2"); shift ;;
		--vm=*|-V|-L|--local) common+=("$1") ;;
		-h|--help) printf '%s\n' "$usage_text"; exit 0 ;;
		-*) echo "unknown option: $1" >&2; exit 2 ;;
		*) [ -z "$spec" ] || { echo "one spec only" >&2; exit 2; }; spec=$1 ;;
	esac
	shift
done
[ -n "$spec" ] || { printf '%s\n' "$usage_text" >&2; exit 2; }
[ -f "$spec" ] || { echo "no such spec: $spec" >&2; exit 2; }
case $install in ''|[0-9A-Za-z]*) ;; *) echo "--install: a bank name" >&2; exit 2 ;; esac

# The target, as zyninject.sh resolves it (common.sh)
usage_text=
set -- "${common[@]}"
. "$tools/common.sh"
parse_common "$@"
setup_target

tmp=$(mktemp -d)
# YAML -> JSON here (and the name the files get)
python3 - "$spec" "$tmp/spec.json" <<'EOF'
import json, sys
src, dst = sys.argv[1:]
with open(src) as f:
    text = f.read()
if src.endswith((".yaml", ".yml")):
    import yaml
    spec = yaml.safe_load(text)
else:
    spec = json.loads(text)
with open(dst, "w") as f:
    json.dump(spec, f)
EOF
name=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("name") or "")' "$tmp/spec.json")
[ -n "$name" ] || { echo "$spec: no name" >&2; exit 2; }
# (a name for the files on the target: no spaces or quotes)
fname=$(printf '%s' "$name" | tr -c 'A-Za-z0-9._+-' '_')
rspec=/tmp/make_performance-$fname.json
rzss=/tmp/make_performance-$fname.zss
mode=build
[ "$dry" = 1 ] && mode=dry-run
devcp "$tmp/spec.json" "$target:$rspec"
dev "rm -f '$rzss'"

status=0
"$tools/zyninject.sh" "${common[@]}" -t "$timeout" \
	-s "SPEC=\"$rspec\"" -s "MODE=\"$mode\"" -s "SAVE=\"$([ "$dry" = 1 ] || printf '%s' "$rzss")\"" \
	-s "INSTALL=\"$install\"" -s "ENABLE=$enable" -s "WAIT=$wait" \
	"$here/make_performance.py" > "$tmp/result.json" || status=$?
dev "rm -f '$rspec'"
[ -z "$result" ] || cp "$tmp/result.json" "$result"
if [ "$status" != 0 ]; then
	# (zyninject: no target, no zynthian, a timeout: it didn't run)
	cat "$tmp/result.json" >&2
	exit 2
fi
python3 - "$tmp/result.json" <<'EOF' || status=$?
import json, sys
with open(sys.argv[1]) as f:
    text = f.read()
try:
    r = json.loads(text)
except ValueError:
    print(text)
    sys.exit(2)
print(f"{r.get('name')}: {r.get('mode')} {'OK' if r.get('ok') else 'FAILED'}")
for c in r.get("checks", []):
    print(f"  [{'ok' if c['ok'] else 'FAIL'}] {c['check']}" + (f": {c['detail']}" if c.get("detail") else ""))
for w in r.get("warnings", []):
    print(f"  warning: {w}")
for e in r.get("errors", []):
    print(f"  ERROR: {e}")
if r.get("ids"):
    print(f"  ids: {json.dumps(r['ids'])}")
if r.get("installed"):
    print(f"  installed on the target: {r['installed']}")
if r.get("missing"):
    print(f"  missing: {json.dumps(r['missing'])}")
# 1: built, a verification check failed; 2: it didn't build; 3: plugins not installed
sys.exit(0 if r.get("ok") else {"verify": 1, "missing": 3}.get(r.get("failed"), 2))
EOF
[ "$status" != 1 ] || check_failed=1
[ "$status" = 0 ] || exit "$status"
if [ "$dry" = 0 ] && [ "$keep" = 0 ]; then
	[ -n "$out" ] || out=${spec%.*}.zss
	devcp "$target:$rzss" "$out"
	dev "rm -f '$rzss'"
	echo "  saved: $out"
elif [ "$keep" = 1 ]; then
	echo "  saved on the target: $rzss"
fi
