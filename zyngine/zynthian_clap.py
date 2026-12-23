# ******************************************************************************
# ZYNTHIAN PROJECT: CLAP plugin list (zynthian_clap)
#
# The CLAP plugins zynthian's CLAP engine (zynthian_engine_clap, clapjack) offers:
# found by `clapjack --scan`, their parameters by `clapjack --describe`, both cached.
#
# Copyright (C) 2026 Hannes Janetzek
#
# ******************************************************************************
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

"""The CLAP plugins of zynthian's CLAP engine (docs/clap-engine.md).

clapjack (zynthian's jalv with CLAP hosting) keeps no caches: this module does, as
zynthian_lv2 does for LV2 (jalv/plugins.json, jalv/plugin_info_cache.json):

- CLAP_DIR/plugin_info_cache.json: per library (a .clap file) its stamp (mtime, size), clapjack's
  stamp and the lines `clapjack --scan` printed for it (its plugins, or {"error"}). A library whose
  stamp (and clapjack's) didn't change isn't scanned again; a changed or new one is (one
  `clapjack --scan PATH...` for all of them).
- CLAP_DIR/plugins.json: the plugins found, by engine code ("CP/<clap id>").
- CLAP_DIR/params/<engine code>.json: a plugin's `clapjack --describe` (its parameters), with the
  library's and clapjack's stamps; the running clapjack's rescans update it.
- CLAP_DIR/notes.json: per engine code the note input --describe gave ("notes": its dialects and
  who reads MPE; "per_note_params") and its editor ("gui": null or the window APIs it supports),
  with the same stamps: the engine list's MPE flag (CLAP "mpe"), the engine's Plugin GUI entry.

The engine list (zynthian_lv2.engines, the engine config) gets an entry per plugin
(add_clap_engines): "CP/<clap id>", or "CP/<clap id>@<file>" for plugins whose id another library
has too. Without clapjack (shutil.which) there are none.
"""

import os
import json
import shutil
import hashlib
import logging
from subprocess import run, DEVNULL, PIPE, TimeoutExpired

from zynconf import zynthian_paths

ENG_PREFIX = "CP/"
PROGRAM = "clapjack"

CLAP_DIR = os.path.join(zynthian_paths.config_dir, "clap")
PLUGINS_FILE = os.path.join(CLAP_DIR, "plugins.json")
PLUGIN_INFO_CACHE_FILE = os.path.join(CLAP_DIR, "plugin_info_cache.json")
PARAMS_DIR = os.path.join(CLAP_DIR, "params")
NOTES_FILE = os.path.join(CLAP_DIR, "notes.json")

# clapjack's scan gives each library 20 s (a child process each); the whole scan gets that per
# library and a margin
SCAN_TIMEOUT_PER_LIBRARY = 25
DESCRIBE_TIMEOUT = 60

# zynthian's engine types (zynthian_lv2.EngineType) for clapjack's "type": it says "Other" for
# plugins without the features it knows
TYPE_MAP = {"Other": "Audio Effect"}

plugins = None          # {eng_code: scan line}, see get_plugins()


def clapjack_bin():
    """The clapjack program (PATH), None if it isn't installed"""
    return shutil.which(PROGRAM)


def clap_dirs():
    """The directories clapjack scans by default (CLAPJACK.md "For a host")"""
    dirs = [d for d in os.environ.get("CLAP_PATH", "").split(":") if d]
    dirs += [os.path.expanduser("~/.clap"), "/usr/lib/clap", "/usr/local/lib/clap", "/opt/kick/plugins/clap"]
    res = []
    for d in dirs:
        if d not in res:
            res.append(d)
    return res


def program_stamp(program=None):
    """clapjack's stamp (mtime, size): what it prints may change with it, so the caches go with it"""
    return library_stamp(program or clapjack_bin())


def find_libraries(dirs=None):
    """The CLAP libraries under dirs (default clap_dirs()): {path: [mtime, size]}, mtime in whole
    seconds as clapjack's scan has it"""
    libs = {}
    for top in dirs if dirs is not None else clap_dirs():
        if not os.path.isdir(top):
            continue
        for root, subdirs, fnames in os.walk(top, followlinks=True):
            subdirs.sort()
            for fname in sorted(fnames):
                if not fname.endswith(".clap"):
                    continue
                fpath = os.path.join(root, fname)
                try:
                    st = os.stat(fpath)
                except OSError:
                    continue
                libs.setdefault(fpath, [int(st.st_mtime), st.st_size])
    return libs


def _load_json(fpath, default):
    try:
        with open(fpath) as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default
    except Exception as e:
        logging.warning(f"Can't read {fpath} => {e}")
        return default


def _save_json(fpath, data):
    try:
        os.makedirs(os.path.dirname(fpath), exist_ok=True)
        tmp = fpath + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh, indent=0)
        os.replace(tmp, fpath)
    except Exception as e:
        logging.error(f"Can't save {fpath} => {e}")


def parse_lines(text):
    """The JSON objects of clapjack's output, one per line (other lines are left out)"""
    res = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            res.append(json.loads(line))
        except ValueError:
            logging.warning(f"clapjack: not a JSON line => {line}")
    return res


def run_scan(paths, program=None):
    """`clapjack --scan PATH...`: the lines it printed, per library {path: [line, ...]}"""
    program = program or clapjack_bin()
    res = {path: [] for path in paths}
    if not program or not paths:
        return res
    try:
        proc = run([program, "--scan", *paths], stdin=DEVNULL, stdout=PIPE, stderr=DEVNULL, text=True,
                   errors="replace", timeout=10 + SCAN_TIMEOUT_PER_LIBRARY * len(paths))
    except (OSError, TimeoutExpired) as e:
        logging.error(f"clapjack --scan failed => {e}")
        return res
    for line in parse_lines(proc.stdout):
        path = line.get("path")
        if path in res:
            res[path].append(line)
        elif path:
            # a library the scan found below one of the paths (a folder)
            res.setdefault(path, []).append(line)
    return res


def scan(force=False, dirs=None, program=None):
    """The plugins of the CLAP libraries, from the cache where a library's stamp didn't change,
    else scanned (clapjack --scan). Updates the cache files. Returns [scan line, ...] (the plugins,
    no error lines)"""
    program = program or clapjack_bin()
    if not program:
        return []
    libs = find_libraries(dirs)
    pstamp = program_stamp(program)
    cache = {} if force else _load_json(PLUGIN_INFO_CACHE_FILE, {})
    new_cache = {}
    todo = []
    for path, stamp in libs.items():
        entry = cache.get(path)
        if isinstance(entry, dict) and entry.get("stamp") == stamp and entry.get("program") == pstamp:
            new_cache[path] = entry
        else:
            todo.append(path)
    if todo:
        logging.info(f"Scanning {len(todo)} CLAP plugin libraries ...")
        for path, lines in run_scan(todo, program).items():
            if path not in libs:
                continue
            for line in lines:
                if "error" in line:
                    logging.warning(f"CLAP library {path} => {line['error']}")
            new_cache[path] = {"stamp": libs[path], "program": pstamp, "lines": lines}
    if new_cache != cache:
        _save_json(PLUGIN_INFO_CACHE_FILE, new_cache)
    found = []
    for path in sorted(new_cache):
        found += [line for line in new_cache[path]["lines"] if "error" not in line and line.get("id")]
    return found


def plugin_entries(found):
    """{eng_code: scan line}: "CP/<id>", "CP/<id>@<file>" for an id that several libraries have
    (DPF's 3 Band EQ, 3 Band Splitter, MVerb and Ping Pong Pan all say studio.kx.distrho.MVerb)"""
    by_id = {}
    for line in found:
        by_id.setdefault(line["id"], []).append(line)
    res = {}
    for clap_id, lines in by_id.items():
        if len(lines) == 1:
            res[ENG_PREFIX + clap_id] = lines[0]
            continue
        logging.warning(f"CLAP plugin id {clap_id} in several libraries: {[l['path'] for l in lines]}")
        for line in lines:
            stem = os.path.splitext(os.path.basename(line["path"]))[0]
            key = f"{ENG_PREFIX}{clap_id}@{stem}"
            if key in res:
                # the same id twice in one file (or in files of one name in two folders)
                continue
            res[key] = line
    return res


def get_plugins(refresh=False, force=False):
    """{eng_code: scan line} of the installed CLAP plugins (scanned once, then on refresh); saves
    PLUGINS_FILE when it changed"""
    global plugins
    if plugins is None or refresh or force:
        found = plugin_entries(scan(force=force))
        if found != _load_json(PLUGINS_FILE, None):
            _save_json(PLUGINS_FILE, found)
        plugins = found
    return plugins


def plugin_ref(line):
    """What clapjack runs: PATH#ID"""
    return f"{line['path']}#{line['id']}"


def engine_entry(key, line, old=None, index=0, notes=None):
    """The engine list entry of a CLAP plugin (as zynthian_lv2's for LV2 plugins): the user's
    settings of old (title, category, enabled, rankings, MPE) kept. notes: the plugin's entry of
    NOTES_FILE (its --describe), for CLAP "mpe" (who reads MPE: "host", "plugin" or None)"""
    etype = TYPE_MAP.get(line.get("type"), line.get("type") or "Audio Effect")
    entry = {
        'ID': hashlib.sha1(key.encode()).hexdigest()[:10],
        'NAME': line.get("name") or line["id"],
        # (an LV2 build of the plugin may be listed too)
        'TITLE': f"{line.get('name') or line['id']} (CLAP)",
        'TYPE': etype,
        'CAT': line.get("category") or "Other",
        # CLAP plugins are few and installed on purpose: on by default (LV2's are off)
        'ENABLED': True,
        'INDEX': index,
        'URL': plugin_ref(line),
        'UI': "",
        'DESCR': line.get("description") or "",
        "QUALITY": 0,
        "COMPLEX": 0,
        "EDIT": 0,
        "CLAP": {"id": line["id"], "path": line["path"], "vendor": line.get("vendor", ""),
                 "version": line.get("version", ""), "features": line.get("features", []),
                 "presets": bool(line.get("presets")), "mpe": notes_mpe(notes)}
    }
    if isinstance(old, dict):
        for k in ("ID", "TITLE", "ENABLED", "INDEX", "QUALITY", "COMPLEX", "EDIT", "MPE"):
            if k in old:
                entry[k] = old[k]
        if old.get("TYPE") == etype and old.get("CAT"):
            entry["CAT"] = old["CAT"]
        if old.get("DESCR"):
            entry["DESCR"] = old["DESCR"]
    return entry


def add_clap_engines(engines, refresh=False, old_engines=None):
    """The CLAP plugins' entries into the engine list engines (a dict, changed in place): the
    entries of plugins gone (or of all, without clapjack) removed, new ones added, the others'
    plugin data updated and their user settings (from old_engines, default engines) kept. The
    entries go in by title among their type's, as the engine config is sorted. Returns engines"""
    if engines is None:
        return engines
    found = get_plugins(refresh) if clapjack_bin() else {}
    notes = load_notes(found)
    old = {key: info for key, info in (old_engines if old_engines is not None else engines).items()
           if key.startswith(ENG_PREFIX)}
    rest = [(key, info) for key, info in engines.items() if not key.startswith(ENG_PREFIX)]
    new = sorted(((key, engine_entry(key, line, old.get(key), i, notes.get(key))) for i, (key, line) in enumerate(found.items())),
                 key=lambda item: item[1]["TITLE"].casefold())
    # (the list isn't sorted throughout: entries added at load, the ZM modulators', come last)
    queues = {}
    for key, info in new:
        queues.setdefault(info["TYPE"], []).append((key, info))
    engines.clear()
    for key, info in rest:
        queue = queues.get(info.get("TYPE"))
        title = str(info.get("TITLE", "")).casefold()
        while queue and queue[0][1]["TITLE"].casefold() < title:
            engines.update([queue.pop(0)])
        engines[key] = info
    for queue in queues.values():
        engines.update(queue)
    return engines


# ------------------------------------------------------------------------------
# Parameters (clapjack --describe)
# ------------------------------------------------------------------------------

def params_file(eng_code):
    name = "".join(c if c.isalnum() or c in "._-@" else "_" for c in eng_code[len(ENG_PREFIX):])
    return os.path.join(PARAMS_DIR, name + ".json")


def library_stamp(path):
    if not path:
        return None
    try:
        st = os.stat(path)
        return [int(st.st_mtime), st.st_size]
    except OSError:
        return None


def run_describe(ref, program=None):
    """`clapjack --describe PATH#ID`: (plugin line, [param line, ...]), None if it failed"""
    program = program or clapjack_bin()
    if not program:
        return None
    try:
        proc = run([program, "--describe", ref], stdin=DEVNULL, stdout=PIPE, stderr=DEVNULL, text=True,
                   errors="replace", timeout=DESCRIBE_TIMEOUT)
    except (OSError, TimeoutExpired) as e:
        logging.error(f"clapjack --describe {ref} failed => {e}")
        return None
    lines = parse_lines(proc.stdout)
    if proc.returncode != 0 or not lines or "plugin" not in lines[0]:
        error = next((l.get("error") for l in lines if "error" in l), f"exit status {proc.returncode}")
        logging.error(f"clapjack --describe {ref} => {error}")
        return None
    head, params = lines[0], [l for l in lines[1:] if "index" in l]
    if head.get("params") is not None and head["params"] != len(params):
        logging.warning(f"clapjack --describe {ref}: {len(params)} parameters, {head['params']} announced")
    return head, params


def cache_key(ref, path, program=None):
    """What a plugin's cached --describe is valid for: its reference, its library's and clapjack's
    stamps"""
    return {"ref": ref, "stamp": library_stamp(path), "program": program_stamp(program)}


def is_valid(cached, key):
    return isinstance(cached, dict) and all(cached.get(k) == v for k, v in key.items())


def get_params(eng_code, ref, path, refresh=False, program=None):
    """A plugin's parameters ([param line, ...] in the plugin's order), cached while its library
    and clapjack stay; None if clapjack can't describe it. A describe also notes the plugin's note
    input and editor (NOTES_FILE)"""
    key = cache_key(ref, path, program)
    fpath = params_file(eng_code)
    if not refresh:
        cached = _load_json(fpath, None)
        if is_valid(cached, key):
            return cached.get("params", [])
    res = run_describe(ref, program)
    if res is None:
        return None
    head, params = res
    _save_json(fpath, dict(key, plugin=head, params=params))
    notes = _load_json(NOTES_FILE, {})
    notes[eng_code] = dict(key, notes=head.get("notes"), per_note_params=head.get("per_note_params"),
                          gui=head.get("gui"))
    _save_json(NOTES_FILE, notes)
    return params


def save_params(eng_code, params):
    """A plugin's cached parameters replaced by params (its new list: "#PAR> changed all", then
    "params"); nothing without a cache"""
    fpath = params_file(eng_code)
    cached = _load_json(fpath, None)
    if isinstance(cached, dict):
        cached["params"] = params
        _save_json(fpath, cached)


def update_params(eng_code, changed):
    """The cached parameters of changed (param lines: "#PAR> changed info|text") replaced, the
    others kept. Returns how many were replaced"""
    fpath = params_file(eng_code)
    cached = _load_json(fpath, None)
    if not isinstance(cached, dict):
        return 0
    by_id = {p.get("id"): p for p in changed}
    params = cached.get("params", [])
    n = 0
    for i, param in enumerate(params):
        new = by_id.get(param.get("id"))
        if new is not None:
            params[i] = new
            n += 1
    if n:
        _save_json(fpath, cached)
    return n


def load_notes(found=None):
    """NOTES_FILE's entries still valid ({eng_code: entry}), of the plugins found ({eng_code: scan
    line}, default get_plugins())"""
    found = get_plugins() if found is None else found
    notes = _load_json(NOTES_FILE, {})
    if not isinstance(notes, dict):
        return {}
    program = program_stamp()
    res = {}
    for eng_code, line in found.items():
        entry = notes.get(eng_code)
        if is_valid(entry, {"ref": plugin_ref(line), "stamp": library_stamp(line["path"]), "program": program}):
            res[eng_code] = entry
    return res


def get_notes(eng_code, ref, path):
    """A plugin's NOTES_FILE entry (from its last --describe), None if there is none or it's stale"""
    entry = _load_json(NOTES_FILE, {}).get(eng_code)
    return entry if is_valid(entry, cache_key(ref, path)) else None


def notes_mpe(entry):
    """Who reads MPE for a plugin (its NOTES_FILE entry): "host" (clapjack: MPE as CLAP note
    expressions), "plugin" (MPE as MIDI) or None (MIDI only, or not described yet)"""
    notes = entry.get("notes") if isinstance(entry, dict) else None
    mpe = notes.get("mpe") if isinstance(notes, dict) else None
    return mpe if mpe in ("host", "plugin") else None


def notes_x11_gui(entry):
    """Whether clapjack can show a plugin's editor (its NOTES_FILE entry: --describe's "gui"): one
    in an X11 window, embedded or floating (CLAPJACK.md "Windows"); False without one or not
    described yet"""
    gui = entry.get("gui") if isinstance(entry, dict) else None
    return isinstance(gui, dict) and bool(gui.get("x11") or gui.get("x11_floating"))
