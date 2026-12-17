"""The plugin rescan of tools/rescan_plugins.sh, in zynthian's environment: the engine list before,
the refresh (zynthian_lv2.generate_engines_config_file), the new and removed plugins, and enabling
the ones that match the -e patterns (RESCAN_PATTERNS, one per line). RESCAN_LIST=1 lists them all."""

import os
import sys

from zyngine import zynthian_lv2 as lv2


def matches(key, info, pats):
    url = str(info.get("URL", "")).lower()
    return any(p in key.lower() or p in url for p in pats)


def line(key, info):
    state = "enabled" if info.get("ENABLED") else "disabled"
    return f"{key:32} {info.get('CAT', ''):14} {state:8}  {info.get('URL', '')}"


def main():
    pats = [p.lower() for p in os.environ.get("RESCAN_PATTERNS", "").split("\n") if p]
    # Only the LV2 plugins (entries with a URL): other entries (e.g. Anton's AT/<preset>) are made in
    # memory at each load and would show up as removed
    before = {k for k, v in (lv2.load_engines() or {}).items() if v.get("URL")}
    lv2.generate_engines_config_file(refresh=True)
    engines = lv2.engines
    after = {k for k, v in engines.items() if v.get("URL")}
    new = sorted(after - before)
    gone = sorted(before - after)
    enabled = []
    for key, info in engines.items():
        if pats and matches(key, info, pats) and not info.get("ENABLED"):
            info["ENABLED"] = True
            enabled.append(key)
    if enabled:
        lv2.save_engines()
    plugins = sorted(k for k, v in engines.items() if v.get("URL"))
    print(f"{len(plugins)} LV2 plugins; {len(new)} new, {len(gone)} removed")
    for key in new:
        print("  new:     " + line(key, engines[key]))
    for key in gone:
        print(f"  removed: {key}")
    for key in enabled:
        print(f"  enabled: {key}")
    for p in pats:
        if not any(matches(k, v, [p]) for k, v in engines.items()):
            print(f"  no plugin matches -e {p}", file=sys.stderr)
    if os.environ.get("RESCAN_LIST") == "1":
        for key in plugins:
            print("  " + line(key, engines[key]))


main()
