#!/usr/bin/env python3
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian LV2-plugin management
#
# zynthian LV2
#
# Copyright (C) 2015-2026 Fernando Moyano <jofemodo@zynthian.org>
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

import os
import re
import sys

# Also run as a script from zyngine/ (first boot, plugin cache regeneration)
if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
from zynconf import zynthian_paths
import json
import lilv
import copy
import time
import string
import hashlib
import logging
import urllib.parse
import shutil
import platform
import threading
from subprocess import run, Popen, STDOUT, PIPE

from enum import Enum
from random import randrange

# ------------------------------------------------------------------------------
# Some variables & definitions
# ------------------------------------------------------------------------------


class EngineType(Enum):
    MIDI_SYNTH = "MIDI Synth"
    MIDI_TOOL = "MIDI Tool"
    AUDIO_EFFECT = "Audio Effect"
    AUDIO_GENERATOR = "Audio Generator"
    SPECIAL = "Special"
    GLOBAL = "Global"
    # Processors of a modulation chain (docs/modulation.md "Modulation chains"): a view of other
    # types' engines (get_modulator_engines), never an engine's own TYPE (but the strip's, MM)
    MODULATOR = "Modulator"
    # norns' scripts (the entries "NR/<folder>", their own TYPE Special): a view by the catalog's tags
    # (norns_engines_by_cat), Add chain's "norns"
    NORNS = "norns"
    # UNKNOWN = "Unknown"


engine_type_title = {
    "MIDI Synth": "MIDI Instrument",
    "Audio Effect": "Audio Effect",
    "MIDI Tool": "MIDI tool",
    "Audio Generator": "Audio Generator",
    "Special": "Special",
    "Modulator": "Modulator",
    "norns": "norns"
}

lv2_plugin_classes = {
    "MIDI_SYNTH": ("Instrument"),
    "AUDIO_EFFECT": ("Analyser", "Spectral", "Delay", "Compressor", "Distortion", "Filter", "Equaliser",
                     "Modulator", "Expander", "Spatial", "Limiter", "Pitch Shifter", "Reverb", "Simulator", "Envelope",
                     "Gate", "Amplifier", "Chorus", "Flanger", "Phaser", "Highpass", "Lowpass", "Dynamics"),
    "AUDIO_GENERATOR": ("Oscillator", "Generator"),
    "UNKNOWN": ("Utility", "Plugin")
}

engine_categories = {
    "MIDI Synth": (
        "Synth",
        "Sampler",
        "Piano",
        "Organ",
        "Acoustic",
        "Percussion",
        "Other"
    ),
    "Audio Effect": (
        "Analyzer",
        "Delay",
        "Distortion",
        "Dynamics",
        "Filter & EQ",
        "Modulation",
        "Panning",
        "Pitch",
        "Reverb",
        "Simulator",
        "Spatial",
        "Other"
    ),
    "MIDI Tool": (
        "Analyzer",
        "Arpeggiator",
        "Automation",
        "Filter",
        "Mapper",
        "Sequencer",
        "Other"
    ),
    "Audio Generator": (
        "Generator",
        "Oscillator",
        "Other"
    ),
    "Special": (
        "Language",
        "Patchbay",
        "Sampler",
        "Other"
    ),
    # Categories of the modulators (get_modulator_engines): by the plugin's name, Lua Sources
    # (AT) on their own
    "Modulator": (
        "LFO",
        "Envelope",
        "Random",
        "MIDI",
        "Sequencer",
        "Utility",
        "Lua Sources"
    )
}

lv2class2engcat = {
    "Analogue": "Synth",
    "Sampler & Wavetable": "Synth",
    "Hybrid": "Synth",
    "Emulator": "Synth",
    "Soundfont": "Sampler",
    "Instrument": "Synth",
    "Analyser": "Analyzer",
    "Spectral": "Filter & EQ",
    "Delay": "Delay",
    "Looper": "Delay",
    "Compressor": "Dynamics",
    "Distortion": "Distortion",
    "Filter": "Filter & EQ",
    "EQ": "Filter & EQ",
    "Equaliser": "Filter & EQ",
    "Modulator": "Modulation",
    "Expander": "Dynamics",
    "Spatial": "Spatial",
    "Panning": "Panning",
    "Panning & Spatial": "Panning",
    "Limiter": "Dynamics",
    "Pitch Shifter": "Pitch",
    "Reverb": "Reverb",
    "Simulator": "Simulator",
    "Envelope": "Modulation",
    "Gate": "Dynamics",
    "Amplifier": "Simulator",
    "Chorus": "Modulation",
    "Flanger": "Modulation",
    "Phaser": "Modulation",
    "Highpass": "Filter & EQ",
    "Lowpass": "Filter & EQ",
    "Dynamics": "Dynamics",
    "Oscillator": "Oscillator",
    "Generator": "Generator",
    "Utility": "Other",
    "Plugin": "Other"
}

# The Anton engine's generic entry ("AT", any preset): its visible title and description, in
# one place. Each preset has an own entry too ("AT/<preset>", add_anton_preset_engines).
ANTON_TITLE = "Lua Sources"
ANTON_DESCR = "Lua MIDI scripts (plays Electra One presets)"
ANTON_PRESET_DESCR = "Lua MIDI script"

standalone_engine_info = {
    "ZY": ["ZynAddSubFX", "ZynAddSubFX", "MIDI Synth", "Synth", True],
    "FS": ["FluidSynth", "FluidSynth: SF2, SF3", "MIDI Synth", "Sampler", True],
    "SF": ["Sfizz", "Sfizz: SFZ", "MIDI Synth", "Sampler", True],
    "LS": ["LinuxSampler", "LinuxSampler: GIG", "MIDI Synth", "Sampler", True],
    "CL": ["Clippy", "Clip launcher", "Audio Generator", "Other", True],
    "BF": ["setBfree", "setBfree - Hammond Emulator", "MIDI Synth", "Organ", True],
    "AE": ["Aeolus", "Aeolus - Pipe Organ Emulator", "MIDI Synth", "Organ", True],
    "PT": ['Pianoteq', "Pianoteq", "MIDI Synth", "Piano", True],
    "AP": ["AudioPlayer", "Audio Player", "Audio Generator", "Other", True],
    "SL": ["SooperLooper", "SooperLooper", "Audio Effect", "Delay", True],
    'SX': ["SysEx", "SysEx Manager", "MIDI Tool", "Other", True],
    'MC': ["MIDI Control", "MIDI Control External", "MIDI Tool", "Other", True],
    'AT': [ANTON_TITLE, ANTON_TITLE, "MIDI Tool", "Sequencer", True],
    'IR': ["InternetRadio", "Internet Radio", "Audio Generator", "Other", True],
    'PD': ["PureData", "PureData - Visual Programming", "Special", "Language", True],
    'NR': ["norns", "norns - sound computer scripts (Lua, SuperCollider)", "Special", "Language", True],
    'MD': ["MOD-UI", "MOD-UI - Plugin Host", "Special", "Language", True]
}

rpi5_plugins = [
    "http://theusualsuspects.lv2/Osirus",
    "http://theusualsuspects.lv2/OsTIrus",
    "http://theusualsuspects.lv2/Vavra",
    "http://theusualsuspects.lv2/Xenia",
    "http://theusualsuspects.lv2/JE8086"
]

try:
    rbpi_version_number = int(os.environ.get('RBPI_VERSION_NUMBER', '4'))
except:
    rbpi_version_number = 4

ENGINE_DEFAULT_CONFIG_FILE = "{}/config/engine_config.json".format(zynthian_paths.sys_dir)
ENGINE_CONFIG_FILE = "{}/engine_config.json".format(zynthian_paths.config_dir)
JALV_LV2_CONFIG_FILE = "{}/jalv/plugins.json".format(zynthian_paths.config_dir)
# Cache of plugin info extracted from LV2 data, so plugins whose data files didn't change are not parsed by lilv
LV2_PLUGIN_INFO_CACHE_FILE = "{}/jalv/plugin_info_cache.json".format(zynthian_paths.config_dir)
# Touch this file after updating files inside an existing LV2 bundle (e.g. a widget's manifest),
# so the UI reloads the LV2 data. Adding or removing bundles is detected without it.
LV2_STAMP_FILE = "{}/lv2.stamp".format(zynthian_paths.config_dir)
LV2_DIR = zynthian_paths.lv2_dir

engines = None
engines_by_type = None
engines_mtime = None

# The lilv world with all LV2 data: built on first use (get_world), not at import. Building it reads
# every bundle's TTL (~2.5 s on a slow device with ~500 plugins), and a start needs only the engine
# list (engine_config.json) until a plugin's ports, presets or UIs are asked for. Also as
# zynthian_lv2.world (module __getattr__).
_world = None
_world_lock = threading.RLock()
_world_loader = None  # Name of the thread that loads (loaded) the world, for the log
lv2_signature = None   # Modification times of LV2_PATH folders & stamp file when LV2 data was loaded
lv2_generation = 0     # Incremented each time LV2 data is (re)loaded
lv2_load_time_ns = None  # Wall clock time (ns) when the current LV2 data started loading
zyngui_widget_cache = {}  # Widget lookups indexed by plugin URI, cleared when LV2 data is reloaded

# ------------------------------------------------------------------------------
# Zynthian widget UI (zyngui:widget). See lv2/zyngui.lv2/zyngui.ttl
# ------------------------------------------------------------------------------

ZYNGUI_NS = "http://zynthian.org/ns/lv2/zyngui#"
ZYNGUI_WIDGET_UI = ZYNGUI_NS + "widget"
ZYNGUI_WIDGET_API_VERSION = 1
# Built-in widgets live inside zynthian-ui (bundles in lv2/, shared widgets in zyngui/).
# Widgets from anywhere else (user widgets) take precedence.
ZYNGUI_BUILTIN_WIDGETS_DIR = os.path.realpath(zynthian_paths.ui_dir)

# ------------------------------------------------------------------------------
# Lilv LV2 library initialization
# ------------------------------------------------------------------------------


def get_lv2_signature():
    """Get a cheap signature of the LV2 data: modification times of the LV2_PATH folders
    (changed by adding or removing bundles) and of the LV2 stamp file."""
    lv2_path = os.environ.get('LV2_PATH', "/usr/lib/lv2:/usr/local/lib/lv2")
    sig = []
    for fpath in lv2_path.split(":") + [LV2_STAMP_FILE]:
        try:
            sig.append(os.stat(fpath).st_mtime_ns)
        except OSError:
            sig.append(None)
    return tuple(sig)


def check_lv2_changes():
    """Reload LV2 data if bundles were added, removed or updated since last load.
    Cheap (a few stat calls), so it can be called when the UI needs LV2 info.
    Nothing to do while the LV2 data isn't loaded yet (its first use loads the current data), and
    never waits for a load in progress in another thread (that one reads the current data).
    Returns True if LV2 data was reloaded."""
    if _world is None:
        return False
    signature = get_lv2_signature()
    if signature == lv2_signature:
        return False
    if not _world_lock.acquire(blocking=False):
        return False
    try:
        old = lv2_signature
        signature = get_lv2_signature()
        if signature == old:
            return False
        paths = os.environ.get('LV2_PATH', "/usr/lib/lv2:/usr/local/lib/lv2").split(":") + [LV2_STAMP_FILE]
        changed = [p for p, a, b in zip(paths, old or (), signature) if a != b]
        logging.info(f"LV2 data changed ({', '.join(changed)}) => reloading")
        _init_lilv("changed")
        return True
    finally:
        _world_lock.release()


def get_world():
    """The lilv world, built on first use. Thread-safe: built once, also when several threads ask
    at the same time (a snapshot starts its engines in parallel threads)."""
    world = _world
    if world is None:
        start = time.monotonic()
        with _world_lock:
            if _world is None:
                _init_lilv("first use")
            else:
                waited = time.monotonic() - start
                if waited > 0.05:
                    logging.info(f"LV2 data: waited {waited:.2f} s for the load in thread '{_world_loader}'")
            world = _world
    return world


def is_world_loaded():
    return _world is not None


def preload_world(busy=None, idle_time=1.0):
    """Build the lilv world in a background thread (after the start-up), so the first chain added
    or snapshot loaded doesn't wait for it. busy: a function returning True while zynthian is busy
    (a snapshot loading): the preload starts only after idle_time seconds without, so it doesn't
    compete with a load (which builds the world itself when it needs it).
    Returns the thread, or None if already built."""
    if _world is not None:
        return None

    def preload():
        idle_since = time.monotonic()
        while _world is None:
            if busy is not None and busy():
                idle_since = time.monotonic()
            elif time.monotonic() - idle_since >= (idle_time if busy is not None else 0):
                with _world_lock:
                    if _world is None:
                        _init_lilv("preload")
                return
            time.sleep(0.1)

    thread = threading.Thread(target=preload, name="lv2_world", daemon=True)
    thread.start()
    return thread


def __getattr__(name):
    # zynthian_lv2.world for code outside this module (inside, functions call get_world())
    if name == "world":
        return get_world()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def init_lilv():
    """(Re)load all LV2 data into a new lilv world"""
    with _world_lock:
        _init_lilv("reload")


def _init_lilv(reason):
    """Called with _world_lock held"""
    global _world, _world_loader, lv2_signature, lv2_generation, lv2_load_time_ns
    _world_loader = threading.current_thread().name
    logging.info(f"LV2 data: loading ({reason}, thread '{_world_loader}')")
    start = time.monotonic()
    # Get signature before loading, so changes done while loading are detected next time
    signature = get_lv2_signature()
    load_time_ns = time.time_ns()
    world = lilv.World()
    # Disable language filtering
    # world.set_option(lilv.OPTION_FILTER_LANG, world.new_bool(False))
    world.load_all()
    world.ns.lv2 = lilv.Namespace(world, "http://lv2plug.in/ns/lv2core#")
    world.ns.ev = lilv.Namespace(world, "http://lv2plug.in/ns/ext/event#")
    world.ns.presets = lilv.Namespace(world, "http://lv2plug.in/ns/ext/presets#")
    world.ns.portprops = lilv.Namespace(world, "http://lv2plug.in/ns/ext/port-props#")
    world.ns.portgroups = lilv.Namespace(world, "http://lv2plug.in/ns/ext/port-groups#")
    world.ns.parameters = lilv.Namespace(world, "http://lv2plug.in/ns/ext/parameters#")
    world.ns.patch = lilv.Namespace(world, "http://lv2plug.in/ns/ext/patch#")
    world.ns.atom = lilv.Namespace(world, "http://lv2plug.in/ns/ext/atom#")
    world.ns.doap = lilv.Namespace(world, "http://usefulinc.com/ns/doap#")
    world.ns.mod = lilv.Namespace(world, "http://moddevices.com/ns/mod#")
    world.ns.zyngui = lilv.Namespace(world, ZYNGUI_NS)
    lv2_signature = signature
    lv2_load_time_ns = load_time_ns
    _world = world
    lv2_generation += 1
    zyngui_widget_cache.clear()
    plugin_bundles_cache.clear()
    plugin_ports_cache.clear()
    plugin_mod_ports_cache.clear()
    plugin_audio_inputs_cache.clear()
    plugin_ui_classes_cache.clear()
    logging.info(f"LV2 data loaded in {time.monotonic() - start:.2f} s ({reason}, thread '{_world_loader}',"
                 f" generation {lv2_generation})")


# ------------------------------------------------------------------------------
# Bundles of a plugin, for starting jalv with a small LV2 world (jalv -B)
# ------------------------------------------------------------------------------

plugin_bundles_cache = {}  # Bundle lists indexed by plugin URI, cleared when LV2 data is reloaded


def _get_bundle_dir(path, lv2_dirs):
    """The bundle directory of a file below one of the LV2_PATH directories, as lilv names it
    (LV2_PATH directory + '/' + bundle name), or None"""
    for d in lv2_dirs:
        if path.startswith(d + "/"):
            name = path[len(d) + 1:].split("/", 1)[0]
            if name:
                return d + "/" + name
    return None


def _node_path(node):
    if node is None or not node.is_uri() or not str(node).startswith("file://"):
        return None
    return node.get_path()


def get_plugin_bundles(plugin_url):
    """Get the LV2 bundle directories jalv needs to run a plugin with the same data it gets
    from the whole LV2_PATH: the plugin's bundle, the bundles of its data files (extension
    bundles), of its presets and banks, of its UIs, the specification bundles (lv2core & co.,
    small) and the user preset bundles in my-data (also those saved after the LV2 data was
    loaded). The paths are lilv's own (not resolved), so preset URIs stay the same.

    plugin_url : plugin URI
    Returns a list of bundle directories, or None if the plugin isn't known
    """
    lv2_dirs = [os.path.expanduser(d) for d in os.environ.get('LV2_PATH', "/usr/lib/lv2:/usr/local/lib/lv2").split(":") if d]

    def add_bundles(bundles, paths):
        for path in paths:
            bundle = _get_bundle_dir(path, lv2_dirs) if path else None
            if bundle and bundle not in bundles:
                bundles.append(bundle)
        return bundles

    try:
        bundles = plugin_bundles_cache[plugin_url]
    except KeyError:
        world = get_world()
        try:
            plugin = world.get_all_plugins()[world.new_uri(plugin_url)]
        except Exception:
            return None
        paths = [_node_path(plugin.get_bundle_uri())]
        paths += [_node_path(uri) for uri in plugin.get_data_uris()]
        for res in list(plugin.get_related(world.ns.presets.Preset)) + list(plugin.get_related(world.ns.presets.Bank)):
            paths.append(_node_path(res))
            for see_also in world.find_nodes(res, world.ns.rdfs.seeAlso, None):
                paths.append(_node_path(see_also))
        for ui in get_plugin_uis(plugin):
            paths.append(_node_path(ui.get_bundle_uri()))
        bundles = add_bundles([], paths)
        if not bundles:
            return None
        # Specifications (lilv_world_load_all loads their data for every jalv)
        try:
            specs = plugin_bundles_cache[None]
        except KeyError:
            paths = []
            for spec in world.find_nodes(None, world.ns.rdf.type, world.ns.lv2.Specification):
                paths += [_node_path(f) for f in world.find_nodes(spec, world.ns.rdfs.seeAlso, None)]
            specs = plugin_bundles_cache[None] = add_bundles([], paths)
        bundles = add_bundles(bundles, specs)
        plugin_bundles_cache[plugin_url] = bundles

    # User presets & banks (jalv saves them in my-data), read now: the LV2 data may be older
    bundles = list(bundles)
    user_dir = os.path.realpath(zynthian_paths.my_data_dir + "/presets/lv2")
    user_dir = next((d for d in lv2_dirs if os.path.realpath(d) == user_dir), None)
    uri_ref = f"<{plugin_url}>".encode()
    try:
        names = sorted(os.listdir(user_dir)) if user_dir else []
    except OSError:
        names = []
    for name in names:
        bundle = user_dir + "/" + name
        if bundle in bundles:
            continue
        try:
            with open(bundle + "/manifest.ttl", "rb") as f:
                if uri_ref in f.read():
                    bundles.append(bundle)
        except OSError:
            pass
    return bundles


# ------------------------------------------------------------------------------
# Engines management
# ------------------------------------------------------------------------------


def get_engines():
    try:
        mtime = os.stat(ENGINE_CONFIG_FILE).st_mtime
    except:
        mtime = None
    if not mtime or not engines_mtime or engines_mtime != mtime:
        return load_engines()
    else:
        check_lv2_changes()
        return engines


def load_engines():
    """Load the engine list from the engine config (no LV2 data needed, unless the config has to be
    generated). LV2 data already loaded is reloaded if it changed (check_lv2_changes)."""
    global engines, engines_mtime
    check_lv2_changes()
    engines = {}

    # The engine config, or the one of old setups (jalv/plugins.json, nothing writes it any more);
    # neither on a first run: the config is generated below
    for fpath in (ENGINE_CONFIG_FILE, JALV_LV2_CONFIG_FILE):
        if os.path.exists(fpath):
            break
    else:
        fpath = None

    if fpath:
        try:
            with open(fpath) as f:
                engines = json.load(f)
            engines_mtime = os.stat(fpath).st_mtime
            logging.debug(f'Loaded engine config with timestamp: {engines_mtime}')
        except Exception as e:
            logging.error('Loading engine config failed: {}'.format(e))

    # Regenerate config file if it doesn't exist or is an older version
    if not os.path.exists(ENGINE_CONFIG_FILE) or 'AE' in engines and "ID" not in engines['AE']:
        generate_engines_config_file(reset_rankings=1)

    # Standalone engines added after the config was generated (e.g. "AT", the Anton engine)
    add_missing_standalone_engines()
    # The Anton presets as engines of their own
    add_anton_preset_engines()
    # The norns scripts as engines of their own
    add_norns_script_engines()
    # The ZM modulators (built in, modulation chains only)
    add_zm_engines()
    # The CLAP plugins (clapjack, zynthian_clap): cached, libraries scanned when they changed
    add_clap_engines()

    # Remove not supported engines
    for key in list(engines.keys()):
        if rbpi_version_number < 5 and 'URL' in engines[key] and engines[key]['URL'] in rpi5_plugins:
            logging.debug(f"Removing {key} from engine list.")
            engines.pop(key, None)

    get_engines_by_type()
    return engines


def sanitize_engines():
    for key, info in engines.items():
        info['ENABLED'] = bool(info['ENABLED'])
        info['QUALITY'] = int(info['QUALITY'])
        info['COMPLEX'] = int(info['COMPLEX'])


def save_engines():
    global engines_mtime

    # Make a deep copy and remove not serializable objects (ENGINE)
    # without the entries made at startup (the Anton presets', add_anton_preset_engines; the ZM
    # modulators', add_zm_engines)
    sengines = copy.deepcopy({key: info for key, info in engines.items()
                              if "PRESET" not in info and not info.get("BUILTIN")})
    for key, info in sengines.items():
        try:
            del info['ENGINE']
        except:
            pass
    # Save to file
    try:
        with open(ENGINE_CONFIG_FILE, 'w') as f:
            json.dump(sengines, f, indent=0)
        engines_mtime = os.stat(ENGINE_CONFIG_FILE).st_mtime
        logging.info(
            f"Saved engine config file with timestamp {engines_mtime}")
    except Exception as e:
        logging.error(f"Saving engine config file failed: {e}")


def update_engine_defaults(refresh=True):
    global engines

    default_engines = {}
    fpath = ENGINE_DEFAULT_CONFIG_FILE
    try:
        with open(fpath) as f:
            default_engines = json.load(f)
        mtime = os.stat(fpath).st_mtime
        logging.debug(f'Loaded default engine config with timestamp: {mtime}')
    except Exception as e:
        logging.error('Loading default engine config failed: {}'.format(e))

    current_engines = {}
    fpath = ENGINE_CONFIG_FILE
    try:
        with open(fpath) as f:
            current_engines = json.load(f)
        mtime = os.stat(fpath).st_mtime
        logging.debug(f'Loaded current engine config with timestamp: {mtime}')
    except Exception as e:
        logging.error('Loading current engine config failed: {}'.format(e))

    # Merge default and current engine DBs
    if default_engines:
        for key, info in default_engines.items():
            info['EDIT'] = 0
            if isinstance(current_engines.get(key), dict) and current_engines[key].get("MPE") is not None:
                info["MPE"] = current_engines[key]["MPE"]
            try:
                if current_engines[key]['EDIT'] == 1:
                    info['ENABLED'] = current_engines[key]['ENABLED']
                    info['EDIT'] = 1
                elif current_engines[key]['EDIT'] >= 2:
                    continue
            except:
                pass
            current_engines[key] = info

        engines = current_engines
        generate_engines_config_file(refresh=refresh)


def add_missing_standalone_engines():
    """Add the standalone engines that the loaded engine config doesn't list (engines added to
    zynthian after the config was generated), with their default info, in memory only: a new
    standalone engine shows up without regenerating the config (which needs the LV2 data)"""
    if not engines:
        return
    for key, info in standalone_engine_info.items():
        if key in engines:
            continue
        engines[key] = {
            'ID': hashlib.sha1(key.encode()).hexdigest()[:10],
            'NAME': info[0],
            'TITLE': info[1],
            'TYPE': info[2],
            'CAT': info[3],
            'ENABLED': info[4],
            'INDEX': len(engines),
            'URL': "",
            'UI': "",
            'DESCR': get_engine_description(key),
            "QUALITY": 0,
            "COMPLEX": 0,
            "EDIT": 0
        }
        logging.info(f"Standalone engine '{key}' isn't in the engine config: added")


def add_anton_preset_engines():
    """An entry for each Anton preset of the engine's User and System banks, "AT/<preset>" (as
    jalv's "JV/<plugin>"), served by the Anton engine ("AT") with the preset (info "PRESET")
    loaded at start. Made at each load, in memory only (save_engines leaves them out), listed just
    before the generic entry "AT", whose title and description are ANTON_TITLE/ANTON_DESCR.
    docs/anton-engine.md "One entry per preset"."""
    global engines
    if not engines or "AT" not in engines:
        return
    generic = engines["AT"]
    generic["NAME"] = ANTON_TITLE    # (an engine config written before: "Anton", user-facing as the processor's name)
    generic["TITLE"] = ANTON_TITLE
    generic["DESCR"] = ANTON_DESCR
    try:
        from zyngine.zynthian_engine_anton import zynthian_engine_anton
        cats = (generic["CAT"],) + tuple(c for c in engine_categories["MIDI Tool"] if c != generic["CAT"])
        entries = zynthian_engine_anton.get_preset_entries(cats)
    except Exception as e:
        logging.warning(f"Can't list the Anton presets => {e}")
        return
    result = {}
    for key, info in engines.items():
        if key == "AT":
            for eng_code, title, cat, fpath in entries:
                result[eng_code] = {
                    'ID': hashlib.sha1(eng_code.encode()).hexdigest()[:10],
                    'NAME': title,
                    'TITLE': title,
                    'TYPE': generic["TYPE"],
                    'CAT': cat,
                    'ENABLED': True,
                    'INDEX': generic.get("INDEX", 0),
                    'URL': "",
                    'UI': "",
                    'DESCR': ANTON_PRESET_DESCR,
                    "QUALITY": 0,
                    "COMPLEX": 0,
                    "EDIT": 0,
                    "PRESET": fpath
                }
        if "PRESET" not in info:
            result[key] = info
    engines = result


def add_norns_script_engines():
    """An entry for each norns script in the norns home's dust/code (each folder's main script),
    "NR/<folder>", category "norns" (Special), served by the norns engine ("NR") with the script
    (info "PRESET") loaded at its start: a norns chain runs the script it was made for, there's no
    switching scripts in it (its bank and preset lists hold only that one). The generic entry "NR"
    isn't listed. Made at each load, in memory only (save_engines leaves them out)."""
    global engines
    if not engines or "NR" not in engines:
        return
    generic = engines["NR"]
    try:
        from zyngine.zynthian_engine_norns import zynthian_engine_norns
        entries = zynthian_engine_norns.get_script_entries()
    except Exception as e:
        logging.warning(f"Can't list the norns scripts => {e}")
        entries = []
    result = {}
    for key, info in engines.items():
        if key == "NR":
            for eng_code, title, descr, fpath, cats in entries:
                result[eng_code] = {
                    'ID': hashlib.sha1(eng_code.encode()).hexdigest()[:10],
                    'NAME': title,
                    'TITLE': title,
                    'TYPE': generic["TYPE"],
                    'CAT': "norns",
                    'ENABLED': True,
                    'INDEX': generic.get("INDEX", 0),
                    'URL': "",
                    'UI': "",
                    'DESCR': descr or "norns script",
                    "QUALITY": 0,
                    "COMPLEX": 0,
                    "EDIT": 0,
                    "PRESET": fpath,
                    "CATEGORIES": list(cats)
                }
            continue
        if "PRESET" not in info or not key.startswith("NR/"):
            result[key] = info
    engines = result


ALL = "All"


def norns_engines_by_cat(all=False):
    """norns' script entries by category (Add chain's "norns"): "All", then the catalog's categories in its
    order (zynthian_engine_norns.catalog_categories), those of no script left out, a script in each of
    its categories (its catalog entry's; none: only All). all: the disabled too"""
    from zyngine.zynthian_engine_norns import zynthian_engine_norns
    entries = {k: i for k, i in engines.items() if k.startswith("NR/") and (all or i.get("ENABLED", True))}
    out = {ALL: dict(sorted(entries.items(), key=lambda e: e[1]["TITLE"].lower()))}
    order = zynthian_engine_norns.catalog_categories()
    used = {c for i in entries.values() for c in i.get("CATEGORIES") or []}
    for cat in [c for c in order if c in used] + sorted(used - set(order), key=str.lower):
        out[cat] = {k: i for k, i in out[ALL].items() if cat in (i.get("CATEGORIES") or [])}
    return out


def zm_engine_entries():
    """The engine entries of the ZM modulators, "ZM/<kind>" (zynthian_engine_zynmod_modulators):
    type "Modulator" (modulation chains, local modulators), their modulator category, BUILTIN (made at each
    load, in memory only: save_engines leaves them out). docs/modulation.md "ZM modulators"."""
    try:
        from zyngine.zynthian_engine_zynmod_modulators import ZM_KINDS, zm_eng_code
    except Exception as e:
        logging.warning(f"Can't list the ZM modulators => {e}")
        return {}
    entries = {}
    for i, (kind, (title, cat, descr)) in enumerate(ZM_KINDS.items()):
        key = zm_eng_code(kind)
        entries[key] = {
            'ID': hashlib.sha1(key.encode()).hexdigest()[:10],
            'NAME': title,
            'TITLE': title,
            'TYPE': "Modulator",
            'CAT': cat,
            'ENABLED': True,
            'INDEX': i,
            'URL': "",
            'UI': "",
            'DESCR': descr,
            "QUALITY": 5,
            "COMPLEX": 1,
            "EDIT": 0,
            "BUILTIN": True
        }
    return entries


def add_clap_engines(refresh=False):
    """The CLAP plugins' entries into the engine list (zynthian_clap.add_clap_engines): "CP/<id>",
    saved with the engine config as the LV2 plugins' entries (their ENABLED etc. are the user's)"""
    if engines is None:
        return
    try:
        import zyngine.zynthian_clap as zynthian_clap
        zynthian_clap.add_clap_engines(engines, refresh)
    except Exception as e:
        logging.error(f"Can't list the CLAP plugins => {e}")


def add_zm_engines():
    """The ZM modulators' entries into the engine list (zm_engine_entries)"""
    if engines is None:
        return
    engines.update(zm_engine_entries())


def is_engine_enabled(key, default=False):
    try:
        return engines[key]['ENABLED']
    except:
        key = key[3:]
        try:
            return engines[key]['ENABLED']
        except:
            return default


def get_engine_description(key):
    return ""
    description = [
        "Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua.",
        "Ut enim ad minim veniam, quis nostrud exercitation ullamco laboris nisi ut aliquip ex ea commodo consequat.",
        "Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur.",
        "Excepteur sint occaecat cupidatat non proident, sunt in culpa qui officia deserunt mollit anim id est laborum."]
    return description[randrange(4)]

def is_plugin_supported(plugin_uri):
    """Check if a plugin works in the detected RBPi version (without loading plugin data)"""
    return rbpi_version_number >= 5 or plugin_uri not in rpi5_plugins


def get_plugin_data_signature(plugin):
    """Get a cheap signature of the plugin's RDF data files (path, mtime & size).
    Doesn't load the plugin data: data URIs are known after world.load_all()."""
    sig = []
    # Collection's Iter is not iterable in list comprehensions => use a plain for loop
    for uri in plugin.get_data_uris():
        fpath = urllib.parse.unquote(str(uri)[7:])
        try:
            st = os.stat(fpath)
            sig.append([fpath, st.st_mtime_ns, st.st_size])
        except OSError:
            sig.append([fpath, None, None])
    return sig


def load_plugin_info_cache():
    try:
        with open(LV2_PLUGIN_INFO_CACHE_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        pass
    except Exception as e:
        logging.warning(f"Can't load LV2 plugin info cache => {e}")
    return {}


def save_plugin_info_cache(cache):
    try:
        os.makedirs(os.path.dirname(LV2_PLUGIN_INFO_CACHE_FILE), exist_ok=True)
        with open(LV2_PLUGIN_INFO_CACHE_FILE, 'w') as f:
            json.dump(cache, f, indent=0)
    except Exception as e:
        logging.error(f"Can't save LV2 plugin info cache => {e}")


def get_plugin_info(plugin, cache):
    """Get the plugin info needed by the engines DB, using the cache when the plugin data files didn't change.
    Querying lilv for a plugin loads & parses all its data files (it can take several seconds and
    hundreds of MB for plugins with big TTL files), so it's avoided whenever possible.
    plugin : lilv plugin
    cache : plugin info cache dict, indexed by URI (not modified)
    Returns a dict {'SIG', 'NAME', 'TYPE', 'CAT', 'UI', 'DESCR'}
    """
    sig = get_plugin_data_signature(plugin)
    info = cache.get(str(plugin.get_uri()))
    if info and info.get('SIG') == sig and 'PORTS' in info:
        return info
    return {
        'SIG': sig,
        'NAME': str(plugin.get_name()),
        'TYPE': get_plugin_type(plugin).value,
        'CAT': get_plugin_cat(plugin),
        'UI': get_plugin_ui(plugin),
        'DESCR': get_plugin_description(plugin),
        'PORTS': get_plugin_port_summary(plugin)
    }


def get_info_from_ttl(bundle_path):
    """ Get a dictionary of info about each plugin from ttl files in a bundle
    Args:
        path: Path to .lv2 directory
    Returns: Dictionary of info, indexed by plugin uri
    """
    # Imported here because it's slow to import and only needed when installing plugins
    from rdflib import Graph, Namespace, RDF

    info = {}
    g = Graph()
    for fname in os.listdir(bundle_path):
        if fname.endswith(".ttl"):
            g.parse(os.path.join(bundle_path, fname), format="turtle")
    for plugin in g.subjects(RDF.type, Namespace("http://lv2plug.in/ns/lv2core#").Plugin):
        uri = str(plugin)
        info[uri] = {
            "name": str(g.value(plugin, Namespace("http://usefulinc.com/ns/doap#").name)),
            "description": str(g.value(plugin, Namespace("http://usefulinc.com/ns/doap#").description)),
            "minorVersion": str(g.value(plugin, Namespace("http://lv2plug.in/ns/lv2core#").minorVersion)),
            "microVersion": str(g.value(plugin, Namespace("http://lv2plug.in/ns/lv2core#").microVersion)),
            "comment": str(g.value(plugin, Namespace("http://www.w3.org/2000/01/rdf-schema").comment)),
        }
    return info

def add_engine(path, enable=True, force=False):
    """ Add a LV2 plugin from a .lv2 path
    Args:
        path: Path to .lv2 to install, e.g. /tmp/myplugin.lv2
        enable: True to enable plugin after install [Default: True]
        force: True to force install if existing plugin exists [Default: False]
    Returns: None on success, else error message
    """
    global engines

    # Find all lv2 plugins
    for root, dirs, files in os.walk(path):
        for d in dirs:
            if d.endswith(".lv2"):
                src = os.path.join(root, d)
                dst = os.path.join(LV2_DIR, d)
                # Validate plugin
                for file in os.listdir(src):
                    if file.endswith(".so"):
                        result = run(["file", f"{src}/{file}"], capture_output=True, text=True)
                        if platform.machine() not in result.stdout.strip():
                            return f"LV2 plugin is for a different platform (expecting {platform.machine()})"
                        if platform.machine() not in result.stdout.strip():
                            return f"LV2 plugin is for a different operating system (expecting {platform.system()})"
                        break
                plugins = get_info_from_ttl(src)
                for uri, info in plugins.items():
                    if not force and f"JV/{info['name']}" in engines:
                        existing_version = new_version = ""
                        try:
                            world = get_world()
                            plugin = world.get_all_plugins()[uri]
                            existing_minor_ver = str(plugin.get_value(world.ns.lv2.minorVersion)[0])
                            existing_micro_ver = str(plugin.get_value(world.ns.lv2.microVersion)[0])
                            if existing_micro_ver and existing_minor_ver:
                                existing_version = f" v{existing_minor_ver}.{existing_micro_ver}"
                            if info["microVersion"] and info["minorVersion"]:
                                new_version = f" v{info['minorVersion']}.{info['microVersion']}"
                        except:
                            pass
                        return f"Failed to install {info['name']}{new_version} - {existing_version} already installed."
                try:
                    shutil.copytree(src, dst, dirs_exist_ok=force)
                except:
                    return "Plugin already installed."
                if not plugins:
                    continue  # No plugin in the bundle (e.g. presets): nothing to register

                try:
                    init_lilv()
                    world = get_world()
                    plugin = world.get_all_plugins()[uri]
                    engine_name = str(plugin.get_name())
                except Exception as e:
                    return f"Failed to install {path}: {e}"

                key = f"JV/{engine_name}"
                if key in engines:
                    # Don't replace existing cache info
                    return None

                # Get plugin description
                engine_description = get_plugin_description(plugin)
                if not engine_description:
                    engine_description = engine_name
                hash = hashlib.new('sha1')
                hash.update(key.encode())

                engines[key] = {
                    'ID': hash.hexdigest()[:10],
                    'NAME': engine_name,
                    'TITLE': engine_name,
                    'TYPE': get_plugin_type(plugin).value,
                    'CAT': get_plugin_cat(plugin),
                    'ENABLED': enable,
                    'INDEX': 9999,
                    'URL': uri,
                    'UI': get_plugin_ui(plugin),
                    'DESCR': engine_description,
                    "QUALITY": 0,
                    "COMPLEX": 0,
                    "EDIT": 0
                }
                engines = dict(sorted(engines.items(), key=lambda r: r[1]['TITLE'].casefold()))
                save_engines()
                get_engines_by_type()

def remove_engine(id):
    global engines

    try:
        uri = engines[id]["URL"]
        plugin = get_world().get_all_plugins().get_by_uri(uri)
        bundle_uri=plugin.get_bundle_uri()
        path = urllib.parse.unquote(urllib.parse.urlparse(str(bundle_uri)).path)
        logging.warning(f"Deleting LV2 plugin {str(plugin.get_name())} ({path})")
        shutil.rmtree(path)
        engines.pop(id)
        save_engines()
        get_engines_by_type()
    except:
        pass

def generate_engines_config_file(refresh=True, reset_rankings=None):
    """ Generate the engines config cache file
    Args:
        refresh: True to reinitiate lilv
        reset_rankings: Reset the engine rankings [1: Set to 0, 2: Set to random value]
    """
    global engines, engines_mtime
    genengines = {}

    hash = hashlib.new('sha1')
    start = int(round(time.time()))
    if refresh:
        init_lilv()
    world = get_world()

    # Add standalone engines
    i = 0
    for key, engine_info in standalone_engine_info.items():
        engine_name = engine_info[0]
        engine_type = engine_info[2]
        try:
            engine_id = engines[key]['ID']
            engine_title = engines[key]['TITLE']
            engine_cat = engines[key]['CAT']
            if engine_cat not in engine_categories[engine_type]:
                engine_cat = engine_info[3]
            engine_index = engines[key]['INDEX']
            engine_descr = engines[key]['DESCR']
            engine_quality = engines[key]['QUALITY']
            engine_complex = engines[key]['COMPLEX']
            try:
                engine_edit = engines[key]['EDIT']
            except:
                engine_edit = 0
        except:
            hash.update(key.encode())
            engine_id = hash.hexdigest()[:10]
            engine_title = engine_info[1]
            engine_cat = engine_info[3]
            engine_index = i
            engine_descr = ""
            engine_quality = 0
            engine_complex = 0
            engine_edit = 0

        if not engine_descr:
            engine_descr = get_engine_description(key)

        if reset_rankings == 1:
            engine_quality = engine_complex = 0
        elif reset_rankings == 2:
            engine_quality = randrange(5)
            engine_complex = randrange(5)

        genengines[key] = {
            'ID': engine_id,
            'NAME': engine_name,
            'TITLE': engine_title,
            'TYPE': engine_type,
            'CAT': engine_cat,
            'ENABLED': is_engine_enabled(key, True),
            'INDEX': engine_index,
            'URL': "",
            'UI': "",
            'DESCR': engine_descr,
            "QUALITY": engine_quality,
            "COMPLEX": engine_complex,
            "EDIT": engine_edit
        }
        logging.debug("Standalone Engine '{}' => {}".format(
            key, genengines[key]))
        i += 1

    # Add LV2 plugins
    plugin_info_cache = load_plugin_info_cache()
    new_plugin_info_cache = {}
    for plugin in world.get_all_plugins():
        try:
            engine_uri = str(plugin.get_uri())
            # Skip plugins that doesn't work in the detected RBPi version (before loading their data!)
            if not is_plugin_supported(engine_uri):
                continue
            plugin_info = get_plugin_info(plugin, plugin_info_cache)
            new_plugin_info_cache[engine_uri] = plugin_info
            engine_name = plugin_info['NAME']
        except Exception as e:
            logging.warning(f"Can't get basic info for plugin => {e}")
            continue

        key = f"JV/{engine_name}"
        try:
            engine_id = engines[key]['ID']
            engine_title = engines[key]['TITLE']
            engine_type = engines[key]['TYPE']
            engine_cat = engines[key]['CAT']
            if engine_cat not in engine_categories[engine_type]:
                try:
                    engine_cat = lv2class2engcat[engine_cat]
                except:
                    engine_cat = plugin_info['CAT']
            engine_index = engines[key]['INDEX']
            engine_descr = engines[key]['DESCR']
            engine_quality = engines[key]['QUALITY']
            engine_complex = engines[key]['COMPLEX']
            try:
                engine_edit = engines[key]['EDIT']
            except:
                engine_edit = 0
        except:
            hash.update(key.encode())
            engine_id = hash.hexdigest()[:10]
            engine_title = engine_name
            engine_type = plugin_info['TYPE']
            engine_cat = plugin_info['CAT']
            engine_index = 9999
            engine_descr = ""
            engine_quality = 0
            engine_complex = 0
            engine_edit = 0

        if not engine_descr:
            # Get plugin description
            engine_descr = plugin_info['DESCR']
            # If not, use "Lorem Ipsum" default
            if not engine_descr:
                engine_descr = get_engine_description(key)

        if reset_rankings == 1:
            engine_quality = engine_complex = 0
        elif reset_rankings == 2:
            engine_quality = randrange(5)
            engine_complex = randrange(5)

        genengines[key] = {
            'ID': engine_id,
            'NAME': engine_name,
            'TITLE': engine_title,
            'TYPE': engine_type,
            'CAT': engine_cat,
            'ENABLED': is_engine_enabled(key, False),
            'INDEX': engine_index,
            'URL': engine_uri,
            'UI': plugin_info['UI'],
            'DESCR': engine_descr,
            "QUALITY": engine_quality,
            "COMPLEX": engine_complex,
            "EDIT": engine_edit
        }
        if plugin_info.get('PORTS'):
            # The port counts the Modulator rule needs (is_modulator)
            genengines[key]['PORTS'] = plugin_info['PORTS']
        logging.debug("LV2 Plugin '{}' => {}".format(
            engine_name, genengines[key]))

    # Save plugin info cache (only the currently installed plugins), if changed
    if new_plugin_info_cache != plugin_info_cache:
        save_plugin_info_cache(new_plugin_info_cache)

    # The CLAP plugins (zynthian_clap), with the user's settings of the current list
    try:
        import zyngine.zynthian_clap as zynthian_clap
        zynthian_clap.add_clap_engines(genengines, refresh, engines if isinstance(engines, dict) else {})
    except Exception as e:
        logging.error(f"Can't list the CLAP plugins => {e}")

    # The user's MPE flags (set_engine_mpe) stay
    for key, info in genengines.items():
        old = engines.get(key) if isinstance(engines, dict) else None
        if isinstance(old, dict) and old.get("MPE") is not None:
            info["MPE"] = old["MPE"]

    try:
        # Sort using title, so user can customize order by changing title from webconf
        engines = dict(sorted(genengines.items(), key=lambda r: r[1]['TITLE'].casefold()))
        # Write to file
        with open(ENGINE_CONFIG_FILE, 'w') as f:
            json.dump(engines, f, indent=0)
        engines_mtime = os.stat(ENGINE_CONFIG_FILE).st_mtime
    except Exception as e:
        logging.error(f"Can't save engines DB => {e}")

    dt = int(round(time.time())) - start
    logging.debug('Generating engine config file took {}s'.format(dt))


def get_engines_by_type():
    global engines_by_type
    engines_by_type = {}

    for t in EngineType:
        engines_by_type[t.value] = {}

    for key, info in engines.items():
        engines_by_type[info['TYPE']][key] = info

    try:
        del engines_by_type["Global"]
    except:
        pass
    # The modulators: a view of the engines that qualify, whatever their type
    engines_by_type["Modulator"] = get_modulator_engines()

    return engines_by_type

# ------------------------------------------------------------------------------
# MPE (docs/zynmod.md "Per-note modulation")
# ------------------------------------------------------------------------------

# Engines that take MPE (the MCM, RPN 6, opens a zone with a member channel per note), by engine key or
# plugin URI: init_MPE configures their zone, their chains offer per-note modulation. The
# engine config's "MPE" (true/false, set from the UI: set_engine_mpe) takes precedence. CLAP plugins
# say it themselves (their entry's CLAP "mpe", from clapjack --describe: docs/clap-engine.md).
MPE_ENGINES = {
    "JV/Surge XT", "JV/OB-Xf", "JV/TAL U-No-LX-V2", "PT",
    # OB-Xf's CLAP build reads MPE as MIDI itself but its note port says only "midi" (clapjack
    # --describe: "mpe": null)
    "CP/org.surge-synth-team.OB-Xf",
    "https://github.com/hjanetzek/amyx/dsp/modal_res_synth",
}


def is_mpe_engine(key, info=None):
    """Whether an engine takes MPE: its info's "MPE" if set, else a CLAP plugin's CLAP "mpe" (who
    reads it: "host" or "plugin"), else MPE_ENGINES (key or URL)"""
    if isinstance(info, dict) and info.get("MPE") is not None:
        return bool(info["MPE"])
    clap = info.get("CLAP") if isinstance(info, dict) else None
    if isinstance(clap, dict) and clap.get("mpe"):
        return True
    if key in MPE_ENGINES:
        return True
    url = info.get("URL") if isinstance(info, dict) else None
    return bool(url) and url in MPE_ENGINES


# ------------------------------------------------------------------------------
# Modulators (docs/modulation.md "Modulation chains")
# ------------------------------------------------------------------------------

# Misfits of the Modulator rule (is_modulator_ports), by plugin URI or engine key ("JV/<name>"):
# True makes an engine a modulator, False never. The user's own list, MODULATOR_OVERRIDES_FILE
# ({"<uri or key>": true/false}, next to the engine config), takes precedence.
MODULATOR_OVERRIDES = {
    # MIDI tools whose control outputs only report their state (a position, a chord): not sources
    "urn:anton:lv2": False,
    "https://dusk-audio.github.io/plugins/chord-analyzer-headless": False,
    "https://dusk-audio.github.io/plugins/chord-analyzer-midi-2": False,
    "http://gareus.org/oss/lv2/midimap": False,
    "http://gareus.org/oss/lv2/midigen": False,
    "http://gareus.org/oss/lv2/stepseq#s8n8": False,
    "https://git.code.sf.net/p/qmidiarp/arp": False,
    "https://git.code.sf.net/p/qmidiarp/lfo": False,
    "https://git.code.sf.net/p/qmidiarp/seq": False,
}
MODULATOR_OVERRIDES_FILE = "{}/modulator_overrides.json".format(zynthian_paths.config_dir)
_modulator_overrides = (None, {})   # (file mtime, the user's overrides)

# A modulator's category from its name (the first match), else "Utility"
MODULATOR_CATEGORY_RULES = (
    ("LFO", re.compile(r"\blfo|oscillat", re.I)),
    ("Envelope", re.compile(r"env|adsr|\bahdsr|\bdahdsr|\bar\b|follower", re.I)),
    ("Random", re.compile(r"random|noise|s ?& ?h|sample.*hold|\bs&h|chaos|drunk", re.I)),
    ("Sequencer", re.compile(r"seq|step|arp", re.I)),
)


def get_plugin_port_summary(plugin):
    """Port counts of a lilv plugin for the Modulator rule: audio_in, audio_out, cv_in, cv_out,
    ctl_out (control outputs that aren't the latency port), midi_in"""
    world = get_world()
    cv_class = world.new_uri(lilv.LILV_URI_CV_PORT)
    audio_class = world.new_uri(lilv.LILV_URI_AUDIO_PORT)
    reports_latency = world.new_uri(LV2_CORE + "reportsLatency")
    summary = {"audio_in": 0, "audio_out": 0, "cv_in": 0, "cv_out": 0, "ctl_out": 0, "midi_in": 0}
    for i in range(plugin.get_num_ports()):
        port = plugin.get_port_by_index(i)
        is_input = port.is_a(lilv.LILV_URI_INPUT_PORT)
        is_output = port.is_a(lilv.LILV_URI_OUTPUT_PORT)
        side = "in" if is_input else "out" if is_output else None
        if side is None:
            continue
        if port.is_a(audio_class):
            summary[f"audio_{side}"] += 1
        elif port.is_a(cv_class):
            summary[f"cv_{side}"] += 1
        elif is_output and port.is_a(lilv.LILV_URI_CONTROL_PORT):
            if not (port.has_property(reports_latency) or str(port.get(world.ns.lv2.designation)) == LV2_LATENCY):
                summary["ctl_out"] += 1
        elif is_input and (port.is_a(world.ns.atom.AtomPort) or port.is_a(world.ns.ev.EventPort)):
            if port.supports_event(world.new_uri("http://lv2plug.in/ns/ext/midi#MidiEvent")):
                summary["midi_in"] += 1
    return summary


def is_modulator_ports(summary):
    """The Modulator rule: no audio ports and at least one CV or control output"""
    if not summary:
        return False
    if summary.get("audio_in", 0) or summary.get("audio_out", 0):
        return False
    return summary.get("cv_out", 0) + summary.get("ctl_out", 0) >= 1


def get_modulator_overrides():
    """MODULATOR_OVERRIDES with the user's (MODULATOR_OVERRIDES_FILE) over them"""
    global _modulator_overrides
    try:
        mtime = os.stat(MODULATOR_OVERRIDES_FILE).st_mtime
    except OSError:
        mtime = None
    if mtime != _modulator_overrides[0]:
        user = {}
        if mtime is not None:
            try:
                with open(MODULATOR_OVERRIDES_FILE) as f:
                    user = {str(k): bool(v) for k, v in json.load(f).items()}
            except Exception as e:
                logging.warning(f"Can't load the modulator overrides => {e}")
        _modulator_overrides = (mtime, user)
    return dict(MODULATOR_OVERRIDES, **_modulator_overrides[1])


def is_modulator(key, info, overrides=None):
    """Whether an engine can be added to a modulation chain: an LV2 plugin by the Modulator
    rule from its port counts (info "PORTS", stored by a full rescan) or the overrides; the Lua
    Sources (AT) entry and its presets of the Automation bank. Its own TYPE stays as it is."""
    if overrides is None:
        overrides = get_modulator_overrides()
    if key == "AT" or key.startswith("ZM/"):
        return True
    if key.startswith("AT/"):
        return info.get("CAT") == "Automation"
    if not key.startswith("JV/"):
        return False
    for k in (info.get("URL"), key):
        if k and k in overrides:
            return overrides[k]
    return is_modulator_ports(info.get("PORTS"))


def modulator_category(key, info):
    """A modulator's category (engine_categories["Modulator"])"""
    if key == "AT" or key.startswith("AT/"):
        return "Lua Sources"
    if key.startswith("ZM/"):
        return info.get("CAT") or "Utility"
    name = f"{info.get('TITLE') or ''} {info.get('NAME') or ''}"
    for cat, rule in MODULATOR_CATEGORY_RULES:
        if rule.search(name):
            return cat
    return "Utility"


def get_modulator_engines():
    """The engines that can be modulators, {key: info}: copies of their entries with the
    modulator category as CAT (TYPE as it is), ENABLED read at the call"""
    result = {}
    if not engines:
        return result
    overrides = get_modulator_overrides()
    for key, info in engines.items():
        try:
            if is_modulator(key, info, overrides):
                result[key] = dict(info, CAT=modulator_category(key, info))
        except Exception as e:
            logging.warning(f"Can't classify engine {key} as modulator => {e}")
    return result

# ------------------------------------------------------------------------------
# LV2 plugin info functions
# ------------------------------------------------------------------------------


# UI classes zynthian knows, in order of preference (see zynthian_engine_jalv)
UI_CLASSES = ("Qt5UI", "Qt4UI", "GtkUI", "X11UI")


def _installed_ui_classes(uis):
    """The classes ("X11UI", "Qt5UI", ...) of the UIs whose binary is installed (packagers may build a
    plugin without its GUI and leave the UI in the TTL). Returns (declared, classes): declared is
    whether there was any UI at all"""
    declared = False
    installed = set()
    for ui in uis:
        declared = True
        binary = ui.get_binary_uri()
        path = urllib.parse.unquote(str(binary)[7:]) if binary is not None else ""
        if not path or not os.path.isfile(path):
            continue
        for cls in ui.get_classes():
            installed.add(str(cls).rsplit("#", 1)[-1])
    return declared, installed


plugin_ui_classes_cache = {}  # Installed UI classes indexed by plugin URI, cleared when LV2 data is reloaded


def get_plugin_ui_classes(plugin_url):
    """The classes of a plugin's installed UIs (all of them, not only the preferred one get_plugin_ui
    gives: a plugin may have a Qt5UI and an X11UI), e.g. {"X11UI"}; empty for an unknown plugin or
    one without UIs. The jalv engine hosts an X11UI in the console jalv (--x11-ui)."""
    try:
        return plugin_ui_classes_cache[plugin_url]
    except KeyError:
        pass
    world = get_world()
    try:
        plugin = world.get_all_plugins()[world.new_uri(plugin_url)]
    except Exception:
        return frozenset()
    try:
        classes = frozenset(_installed_ui_classes(get_plugin_uis(plugin))[1])
    except Exception as e:
        logging.warning(f"Can't get the UIs of plugin {plugin_url} => {e}")
        classes = frozenset()
    plugin_ui_classes_cache[plugin_url] = classes
    return classes


def get_plugin_ui(plugin):
    try:
        declared, installed = _installed_ui_classes(get_plugin_uis(plugin))
        if declared:
            for res in UI_CLASSES:
                if res in installed:
                    logging.debug(f"Plugin '{plugin.get_name()}' => Detected UI type: {res}")
                    return res
            logging.debug(f"Plugin '{plugin.get_name()}' declares no installed UI of a known type")
            return None
    except Exception as e:
        logging.debug(f"Can't get the UIs of plugin {plugin.get_name()} from lilv => {e}")
    return get_plugin_ui_from_ttl(plugin)


def get_plugin_ui_from_ttl(plugin):
    for uri in plugin.get_data_uris():
        try:
            with open(urllib.parse.unquote(str(uri)[7:])) as f:
                ttl = f.read()
                if ttl.find("Qt5UI") > 0:
                    res = "Qt5UI"
                elif ttl.find("Qt4UI") > 0:
                    res = "Qt4UI"
                elif ttl.find("GtkUI") > 0:
                    res = "GtkUI"
                elif ttl.find("X11UI") > 0 or ttl.find("X11") > 0:
                    res = "X11UI"
                elif ttl.find("http://lv2plug.in/ns/extensions/ui#showInterface") > 0:
                    # Fallback UI method when widget based methods are not available.
                    # See: https://lv2plug.in/ns/extensions/ui#showInterface
                    res = "UI"
                else:
                    res = None
                if res:
                    logging.debug(f"Plugin '{plugin.get_name()}' => Detected UI type: {res}")
                    return res
        except:
            pass
    logging.debug(f"Can't find UI for plugin {plugin.get_name()}")
    return None


def get_plugin_zyngui_widgets(plugin_url):
    """Get the zynthian widgets declared for a plugin as zyngui:widget LV2 UIs, the preferred one first.

    The UIs can be declared in the plugin's bundle or in any other bundle
    (extension bundle) on LV2_PATH. They are sorted by highest supported
    zyngui:apiVersion, then user widgets (not in ZYNGUI_BUILTIN_WIDGETS_DIR)
    before built-in widgets, then by URI, so the order doesn't depend on the
    order lilv finds the bundles. The first one is the default widget: the
    user can choose another one (see zynthian_engine.get_custom_gui_widget).

    Results are cached until LV2 data is reloaded (see check_lv2_changes).

    plugin_url : plugin URI
    Returns a list of dicts {'uri', 'label', 'fpath', 'bundle', 'api_version', 'help', 'user'}, empty if none
    """
    try:
        return zyngui_widget_cache[plugin_url]
    except KeyError:
        pass
    res = _find_plugin_zyngui_widgets(plugin_url)
    zyngui_widget_cache[plugin_url] = res
    return res


def get_plugin_zyngui_widget(plugin_url):
    """Get the default zynthian widget declared for a plugin (the first of get_plugin_zyngui_widgets) or None"""
    widgets = get_plugin_zyngui_widgets(plugin_url)
    return widgets[0] if widgets else None


def get_plugin_uis(plugin):
    """Get the UIs of a plugin, or an empty list if it has none.

    The python bindings' plugin.get_uis() raises AssertionError when the plugin has no UIs
    (lilv returns NULL), leaving a broken object behind, so check the C result first.
    """
    try:
        c_uis = lilv.c.plugin_get_uis(plugin.plugin)
    except AttributeError:
        # Bindings internals changed => use the public API
        try:
            return plugin.get_uis()
        except AssertionError:
            return []
    if not c_uis:
        return []
    return lilv.UIs(plugin.world, c_uis)


def _find_plugin_zyngui_widgets(plugin_url):
    world = get_world()
    try:
        plugin = world.get_all_plugins()[world.new_uri(plugin_url)]
    except Exception:
        return []

    res = []
    uis = get_plugin_uis(plugin)
    for ui in uis:
        if not ui.is_a(world.ns.zyngui.widget):
            continue
        ui_uri = str(ui.get_uri())
        try:
            api_version = int(world.get(ui.get_uri(), world.ns.zyngui.apiVersion, None))
        except Exception:
            api_version = 1
        if api_version > ZYNGUI_WIDGET_API_VERSION:
            logging.warning(f"Zynthian widget <{ui_uri}> requires API version {api_version} (supported {ZYNGUI_WIDGET_API_VERSION}) => ignored")
            continue
        fpath = ui.get_binary_uri().get_path()
        if not os.path.isfile(fpath):
            logging.warning(f"Zynthian widget <{ui_uri}> module not found: {fpath}")
            continue
        help_node = world.get(ui.get_uri(), world.ns.zyngui.help, None)
        label_node = world.get(ui.get_uri(), world.ns.rdfs.label, None)
        if label_node is not None:
            label = str(label_node)
        else:
            # Without a label: the name of the widget, from the end of its URI
            label = re.split(r"[#/:]", ui_uri.rstrip("#/:"))[-1].replace("_", " ").replace("-", " ").strip() or ui_uri
        res.append({
            'uri': ui_uri,
            'label': label,
            'fpath': fpath,
            'bundle': ui.get_bundle_uri().get_path(),
            'api_version': api_version,
            'help': help_node.get_path() if help_node is not None and help_node.is_uri() else None,
            'user': not os.path.realpath(fpath).startswith(ZYNGUI_BUILTIN_WIDGETS_DIR + os.sep)
        })
    res.sort(key=lambda info: (-info['api_version'], not info['user'], info['uri']))
    if len(res) > 1:
        logging.info(f"Plugin <{plugin_url}> has several zynthian widgets: " + ", ".join(f"<{info['uri']}>" for info in res))
    return res


def get_plugin_type(plugin):
    world = get_world()
    # Try to determine the plugin type from the LV2 class ...
    try:
        plugin_class = re.sub(' Plugin', '', str(plugin.get_class().get_label()))
    except:
        plugin_class = None

    if plugin_class in lv2_plugin_classes["MIDI_SYNTH"]:
        return EngineType.MIDI_SYNTH
    elif plugin_class in lv2_plugin_classes["AUDIO_EFFECT"]:
        return EngineType.AUDIO_EFFECT
    elif plugin_class in lv2_plugin_classes["AUDIO_GENERATOR"]:
        return EngineType.AUDIO_GENERATOR

    # If failed to determine the plugin type using the LV2 class,
    # inspect the input/output ports ...
    n_audio_in = plugin.get_num_ports_of_class(world.ns.lv2.InputPort, world.ns.lv2.AudioPort)
    n_audio_out = plugin.get_num_ports_of_class(world.ns.lv2.OutputPort, world.ns.lv2.AudioPort)
    n_midi_in = plugin.get_num_ports_of_class(world.ns.lv2.InputPort, world.ns.ev.EventPort)
    n_midi_out = plugin.get_num_ports_of_class(world.ns.lv2.OutputPort, world.ns.ev.EventPort)
    n_midi_in += plugin.get_num_ports_of_class(world.ns.lv2.InputPort, world.ns.atom.AtomPort)
    n_midi_out += plugin.get_num_ports_of_class(world.ns.lv2.OutputPort, world.ns.atom.AtomPort)

    if n_audio_out > 0 and n_audio_in == 0:
        if n_midi_in > 0:
            return EngineType.MIDI_SYNTH
        else:
            return EngineType.AUDIO_GENERATOR
    if n_audio_out > 0 and n_audio_in > 0 and n_midi_out == 0:
        return EngineType.AUDIO_EFFECT
    if n_midi_in > 0 and n_midi_out > 0 and n_audio_in == n_audio_out == 0:
        return EngineType.MIDI_TOOL

    # return EngineType.UNKNOWN
    return EngineType.AUDIO_EFFECT


def get_plugin_cat(plugin):
    plugin_class = str(plugin.get_class().get_label())
    plugin_class = re.sub(' Plugin', '', plugin_class)
    try:
        return lv2class2engcat[plugin_class]
    except:
        return "Other"


def get_plugin_description(plugin):
    world = get_world()
    # Get plugin description from rdfs:comment
    try:
        res = str(plugin.get_value(world.ns.rdfs.comment)[0]).strip()
    except:
        try:
            res = str(plugin.get_value(world.ns.doap.description)[0]).strip()
        except:
            logging.debug(f"Can't get plugin {plugin.get_name()} description. Using default.")
            res = None
    return res

# ------------------------------------------------------------------------------
# LV2 Bank/Preset management
# ------------------------------------------------------------------------------

def generate_all_presets_cache(refresh=True):
    if refresh:
        init_lilv()

    for plugin in get_world().get_all_plugins():
        if is_plugin_supported(str(plugin.get_uri())):
            _generate_plugin_presets_cache(plugin)


def generate_plugin_presets_cache(plugin_url, refresh=True):
    if refresh:
        init_lilv()
    wplugins = get_world().get_all_plugins()
    try:
        plugin = wplugins[plugin_url]
    except:
        logging.debug(f"Plugin {plugin_url} not found.")
        return None
    return _generate_plugin_presets_cache(plugin)


def _get_plugin_preset_cache_fpath(plugin_name):
    return "{}/jalv/presets_{}.json".format(zynthian_paths.config_dir, sanitize_fname(plugin_name))


def _generate_plugin_presets_cache(plugin):
    world = get_world()
    plugin_name = str(plugin.get_name())
    plugin_url = str(plugin.get_uri())
    logging.debug(
        "Generating Bank/Presets cache for '{}' <{}>".format(plugin_name, plugin_url))

    banks_dict = {}
    presets_info = {}

    # Get banks
    banks = plugin.get_related(world.ns.presets.Bank)
    for bank in banks:
        label = world.get(bank, world.ns.rdfs.label, None)
        if label is None:
            label = str(bank).split('#')[-1]
            logging.debug(f"Bank <{bank}> has no label! Using '{label}'")

        banks_dict[str(bank)] = str(label)
        presets_info[str(label)] = {
            'bank_url': str(bank),
            'presets': []
        }
        logging.debug("Bank {} <{}>".format(label, bank))

    presets_info = dict(sorted(presets_info.items()))
    presets_info['None'] = {
        'bank_url': None,
        'presets': []
    }

    # Get presets
    presets = plugin.get_related(world.ns.presets.Preset)
    # Load each preset's data files (rdfs:seeAlso). Many presets usually share the same file
    # (e.g. a bank file) and each load/unload call is slow, even when there is nothing to do,
    # so only load a preset if it has files not loaded yet, and unload only those presets.
    loaded_files = set()
    loaded_presets = []
    for preset in presets:
        preset_files = set()
        # Collection's Iter is not iterable in comprehensions => use a plain for loop
        for fnode in world.find_nodes(preset, world.ns.rdfs.seeAlso, None):
            preset_files.add(str(fnode))
        if not preset_files <= loaded_files:
            world.load_resource(preset)
            loaded_files |= preset_files
            loaded_presets.append(preset)

        label = world.get(preset, world.ns.rdfs.label, None)
        if label is None:
            label = str(preset).split('#')[-1]
            logging.debug(f"Preset <{preset}> has no label! Using '{label}'")
        else:
            label = str(label)

        bank = world.get(preset, world.ns.presets.bank, None)
        if bank is None:
            logging.debug(f"Preset <{preset}> has no bank!")
            bank_label = str(bank)
        else:
            try:
                bank_label = banks_dict[str(bank)]
            except:
                logging.debug(f"Bank <{bank}> doesn't exist. Adding it!")
                # A bank without lv2:appliesTo (not found above) may still have a label
                bank_label = world.get(bank, world.ns.rdfs.label, None)
                bank_label = str(bank_label) if bank_label is not None else str(bank).split('#')[-1]
                banks_dict[str(bank)] = bank_label
                presets_info[bank_label] = {
                    'bank_url': str(bank),
                    'presets': []
                }

        # Disabled because it's ugly and doesn't work very well
        #if label.startswith(bank_label):
        #    label = label[len(bank_label) + 1:].strip()

        presets_info[bank_label]['presets'].append({
            'label': str(label),
            'url': str(preset)
        })

        logging.debug("Preset {} <{}> => <{}>".format(label, bank, preset))

    for preset in loaded_presets:
        world.unload_resource(preset)

    # Sort and Remove empty banks
    presets_info = dict(sorted(presets_info.items()))
    keys = list(presets_info.keys())
    for k in keys:
        if len(presets_info[k]['presets']) == 0:
            del (presets_info[k])
        else:
            presets_info[k]['presets'] = sorted(presets_info[k]['presets'], key=lambda k: k['label'])

    # Save cache file
    save_plugin_presets_cache(plugin_name, presets_info)

    return presets_info


def get_plugin_presets_cache(plugin_name):
    fpath_cache = _get_plugin_preset_cache_fpath(plugin_name)
    try:
        with open(fpath_cache) as f:
            presets_info = json.load(f)
    except Exception as e:
        logging.error("Can't load presets cache file '{}': {}".format(fpath_cache, e))
        try:
            return generate_plugin_presets_cache(engines["JV/" + plugin_name]['URL'])
        except Exception as e:
            logging.error("Error generating presets cache for '{}': {}".format(plugin_name, e))
            presets_info = {}

    return presets_info


def get_plugin_presets(plugin_name):
    return get_plugin_presets_cache(plugin_name)


def get_plugin_presets_data_signature(plugin):
    """Like get_plugin_data_signature, for the data files of the plugin's presets (their rdfs:seeAlso in the
    manifests, e.g. presets.ttl): preset files are often no data file of the plugin itself."""
    world = get_world()
    fpaths = set()
    for preset in plugin.get_related(world.ns.presets.Preset):
        # Collection's Iter is not iterable in comprehensions => use a plain for loop
        for fnode in world.find_nodes(preset, world.ns.rdfs.seeAlso, None):
            if str(fnode).startswith("file://"):
                fpaths.add(urllib.parse.unquote(str(fnode)[7:]))
    sig = []
    for fpath in sorted(fpaths):
        try:
            st = os.stat(fpath)
            sig.append([fpath, st.st_mtime_ns, st.st_size])
        except OSError:
            sig.append([fpath, None, None])
    return sig


def refresh_plugin_presets_cache(plugin_url, plugin_name):
    """Regenerate a plugin's presets cache if any of its or its presets' RDF data files (e.g. presets.ttl) is newer
    than the cache.
    A plugin may rewrite its own presets when it is instantiated (e.g. banks following the content it finds), and that
    changes no LV2_PATH folder, so check_lv2_changes() doesn't see it. Cheap when nothing changed (a few stat calls).
    The LV2 data is reloaded only when a file changed after it was loaded (lilv keeps the data it has parsed);
    a missing cache is generated from the loaded data.
    Returns True if the cache was regenerated."""
    world = get_world()
    try:
        plugin = world.get_all_plugins()[plugin_url]
    except Exception:
        return False
    try:
        cache_mtime = os.stat(_get_plugin_preset_cache_fpath(plugin_name)).st_mtime_ns
    except OSError:
        cache_mtime = None
    signature = get_plugin_data_signature(plugin) + get_plugin_presets_data_signature(plugin)
    if cache_mtime is not None:
        newer = [fpath for fpath, mtime, size in signature if mtime is not None and mtime > cache_mtime]
        if not newer:
            return False
        logging.info(f"LV2 data of '{plugin_name}' changed ({', '.join(newer)}) => regenerating its presets cache")
    # 2 s margin: file systems with coarse time stamps
    load_time_ns = lv2_load_time_ns
    if load_time_ns is None or any(mtime is not None and mtime > load_time_ns - 2_000_000_000
                                   for fpath, mtime, size in signature):
        init_lilv()
    return generate_plugin_presets_cache(plugin_url, False) is not None


def save_plugin_presets_cache(plugin_name, presets_info):
    # Dump json to file
    fpath_cache = _get_plugin_preset_cache_fpath(plugin_name)
    try:
        # jalv/ is missing in setups made before it was (desktop: setup_desktop.sh dirs)
        os.makedirs(os.path.dirname(fpath_cache), exist_ok=True)
        with open(fpath_cache, 'w') as f:
            json.dump(presets_info, f, indent=0)
    except Exception as e:
        logging.error("Can't save presets cache file '{}': {}".format(fpath_cache, e))


def sanitize_fname(s):
    """Take a string and return a valid filename constructed from the string.
    Uses a whitelist approach: any characters not present in valid_chars are
    removed. Also spaces are replaced with underscores.

    Note: this method may produce invalid filenames such as ``, `.` or `..`
    When I use this method I prepend a date string like '2009_01_15_19_46_32_'
    and append a file extension like '.txt', so I avoid the potential of using
    an invalid filename.
    """

    valid_chars = "-_.() %s%s" % (string.ascii_letters, string.digits)
    filename = ''.join(c for c in s if c in valid_chars)
    filename = filename.replace(' ', '_')  # I don't like spaces in filenames.
    return filename


# ------------------------------------------------------------------------------
# LV2 Port management
# ------------------------------------------------------------------------------

def get_node_value(node):
    if node is None:
        return 0
    elif node.is_int():
        return int(node)
    elif node.is_float():
        return float(node)
    elif node.is_bool():
        return bool(node)
    else:
        return str(node)


plugin_ports_cache = {}  # Port descriptions indexed by plugin URI, cleared when LV2 data is reloaded

LV2_STATE_INTERFACE = "http://lv2plug.in/ns/ext/state#interface"


def plugin_has_state(plugin_url):
    """Whether a plugin keeps state beyond its port values (it provides state:interface): the
    host saves it with snapshots (zynthian_engine_jalv.get_plugin_state)"""
    try:
        world = get_world()
        plugin = world.get_all_plugins()[plugin_url]
        return plugin.has_extension_data(world.new_uri(LV2_STATE_INTERFACE))
    except Exception as e:
        logging.warning(f"Can't check the LV2 state support of '{plugin_url}' => {e}")
        return False


def get_plugin_ports(plugin_url):
    """Describe the control ports and property parameters of a plugin.
    Querying lilv is slow for plugins with many controls (Fabla's 517: >1 s on a Pi 4), and every
    jalv instance asks, so the description is cached per plugin URI until the LV2 data is reloaded
    (init_lilv). Callers get their own deep copy: they may modify it."""
    try:
        ports_info = plugin_ports_cache[plugin_url]
    except KeyError:
        ports_info = plugin_ports_cache[plugin_url] = _get_plugin_ports(plugin_url)
    return copy.deepcopy(ports_info)


plugin_mod_ports_cache = {}  # Modulation port descriptions indexed by plugin URI, cleared with plugin_ports_cache

LV2_CORE = "http://lv2plug.in/ns/lv2core#"
LV2_LATENCY = LV2_CORE + "latency"


def get_plugin_control_outputs(plugin_url):
    """The symbols of a plugin's control output ports (what jalv prints as #MON>), cached per plugin URI
    until the LV2 data is reloaded. The jalv engine looks for the <sym>_val / _min / _max outputs of a
    controller in them (zynthian_engine_jalv: dynamic range, value followers)."""
    return [p['symbol'] for p in get_plugin_mod_ports(plugin_url)['ctl_out']]


def get_plugin_cv_ports(plugin_url):
    """A plugin's CV ports (lv2:CVPort), inputs and outputs: see get_plugin_mod_ports"""
    return get_plugin_mod_ports(plugin_url)['cv']


def get_plugin_control_output_ports(plugin_url):
    """A plugin's control output ports (lv2:ControlPort, lv2:OutputPort): see get_plugin_mod_ports"""
    return get_plugin_mod_ports(plugin_url)['ctl_out']


def get_plugin_mod_ports(plugin_url):
    """The ports a plugin offers to modulation (docs/zynmod.md "Port metadata"), cached per plugin URI
    until the LV2 data is reloaded (init_lilv). Callers get their own deep copy.
    Returns {'cv': [...], 'ctl_out': [...]}, each in port index order:
    - 'cv': {'symbol', 'name', 'index', 'is_input', 'min', 'max', 'default'}; the range values are None
      where the TTL declares none (many CV plugins don't);
    - 'ctl_out': {'symbol', 'name', 'index', 'min', 'max', 'default', 'is_toggled', 'is_integer',
      'is_enumeration', 'is_logarithmic', 'is_latency', 'scale_points'}; 'is_latency': the
      lv2:reportsLatency / lv2:latency port (not a modulation source).
    A plugin that can't be described (unknown URI, no LV2 data) gets empty lists, which aren't cached."""
    try:
        ports = plugin_mod_ports_cache[plugin_url]
    except KeyError:
        try:
            ports = _get_plugin_mod_ports(plugin_url)
        except Exception as e:
            logging.warning(f"Can't get the modulation ports of '{plugin_url}' => {e}")
            return {'cv': [], 'ctl_out': []}
        plugin_mod_ports_cache[plugin_url] = ports
    return copy.deepcopy(ports)


plugin_audio_inputs_cache = {}  # Audio input port symbols indexed by plugin URI, cleared with plugin_ports_cache


def get_plugin_audio_inputs(plugin_url):
    """The symbols of a plugin's audio input ports (lv2:AudioPort, lv2:InputPort), in port index
    order, cached per plugin URI until the LV2 data is reloaded (init_lilv). CV ports (lv2:CVPort)
    aren't audio ports: they never count. A synth with audio inputs (an exciter, a vocoder's
    carrier) gets its chain's audio input (docs/architecture.md "Synths with audio inputs").
    A plugin that can't be described gets an empty list, which isn't cached."""
    try:
        return list(plugin_audio_inputs_cache[plugin_url])
    except KeyError:
        pass
    try:
        world = get_world()
        plugin = world.get_all_plugins()[plugin_url]
        audio_class = world.new_uri(lilv.LILV_URI_AUDIO_PORT)
        symbols = []
        for i in range(plugin.get_num_ports()):
            port = plugin.get_port_by_index(i)
            if port.is_a(lilv.LILV_URI_INPUT_PORT) and port.is_a(audio_class):
                symbols.append(str(port.get_symbol()))
    except Exception as e:
        logging.warning(f"Can't get the audio inputs of '{plugin_url}' => {e}")
        return []
    plugin_audio_inputs_cache[plugin_url] = symbols
    return list(symbols)


def _port_range_value(node):
    """A range node's value as a number, None if not declared (or not a number)"""
    if node is None:
        return None
    value = get_node_value(node)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _get_plugin_mod_ports(plugin_url):
    world = get_world()
    plugin = world.get_all_plugins()[plugin_url]
    cv_class = world.new_uri(lilv.LILV_URI_CV_PORT)
    latency_designation = world.new_uri(LV2_LATENCY)
    reports_latency = world.new_uri(LV2_CORE + "reportsLatency")
    cv = []
    ctl_out = []
    for i in range(plugin.get_num_ports()):
        port = plugin.get_port_by_index(i)
        is_input = port.is_a(lilv.LILV_URI_INPUT_PORT)
        is_output = port.is_a(lilv.LILV_URI_OUTPUT_PORT)
        if not is_input and not is_output:
            continue
        is_cv = port.is_a(cv_class)
        if not is_cv and not (is_output and port.is_a(lilv.LILV_URI_CONTROL_PORT)):
            continue
        try:
            vdef, vmin, vmax = port.get_range()
        except Exception:
            vdef = vmin = vmax = None
        info = {
            'symbol': str(port.get_symbol()),
            'name': str(port.get_name()),
            'index': i,
            'min': _port_range_value(vmin),
            'max': _port_range_value(vmax),
            'default': _port_range_value(vdef)
        }
        if is_cv:
            info['is_input'] = is_input
            cv.append(info)
            continue
        sp = []
        for p in port.get_scale_points():
            sp.append({'label': str(p.get_label()), 'value': get_node_value(p.get_value())})
        info.update({
            'is_toggled': port.has_property(world.ns.lv2.toggled),
            'is_integer': port.has_property(world.ns.lv2.integer),
            'is_enumeration': port.has_property(world.ns.lv2.enumeration),
            'is_logarithmic': port.has_property(world.ns.portprops.logarithmic),
            'is_latency': (port.has_property(reports_latency)
                           or str(port.get(world.ns.lv2.designation)) == LV2_LATENCY),
            'scale_points': sorted(sp, key=lambda k: k['value'])
        })
        ctl_out.append(info)
    return {'cv': cv, 'ctl_out': ctl_out}


def _get_plugin_ports(plugin_url):
    world = get_world()
    wplugins = world.get_all_plugins()
    plugin = wplugins[plugin_url]

    ports_info = []
    # Control ports
    for i in range(plugin.get_num_ports()):
        control = plugin.get_port_by_index(i)
        is_trigger = False
        if control.is_a(lilv.LILV_URI_INPUT_PORT) and control.is_a(lilv.LILV_URI_CONTROL_PORT):
            name = str(control.get_name())
            symbol = str(control.get_symbol())

            is_toggled = control.has_property(world.ns.lv2.toggled)
            is_trigger = control.has_property(world.ns.portprops.trigger)
            is_integer = control.has_property(world.ns.lv2.integer)
            is_enumeration = control.has_property(world.ns.lv2.enumeration)
            is_logarithmic = control.has_property(world.ns.portprops.logarithmic)

            # Parameter Desgination => http://lv2plug.in/ns/lv2core#designation
            designation = str(control.get(world.ns.lv2.designation))

            # Detect Envelope designation
            envelope = None
            if designation:
                for env_param in ["delay", "attack", "hold", "decay", "sustain", "fade", "release"]:
                    if designation == f"http://lv2plug.in/ns/ext/parameters#{env_param}":
                        envelope = env_param
                        designation = None

            # Detect Filter designation
            filter = None
            if designation:
                for flt_param in ["cutoffFrequency", "resonance"]:
                    if designation == f"http://lv2plug.in/ns/ext/parameters#{flt_param}":
                        filter = flt_param
                        designation = None

            # Detect Drawbar designation
            drawbar = None
            if designation:
                if designation == "http://lv2plug.in/ns/ext/parameters#drawbar":
                    drawbar = True
                    designation = None

            is_bypass = False
            bypass_value = 0
            if designation:
                if designation == f"http://lv2plug.in/ns/lv2core#enabled":
                    is_bypass = True
                    bypass_value = 0
                    designation = None

            not_on_gui = control.has_property(world.ns.portprops.notOnGUI)
            # pprops:notAutomatic: not to be automated, so not saved / restored by the host either
            # (snapshots, ZS3s): e.g. a sequencer's edit ports (the selected step, its fields)
            not_automatic = control.has_property(world.ns.portprops.notAutomatic)
            display_priority = control.get(world.ns.lv2.displayPriority)
            if display_priority is None:
                display_priority = 0
            else:
                display_priority = int(display_priority)

            # logging.debug("CONTROL {} properties =>".format(control.get_symbol()))
            # for node in control.get_properties():
            # logging.debug("    => {}".format(get_node_value(node)))

            group_index = None
            group_name = None
            group_symbol = None
            group = control.get(world.ns.portgroups.group)
            if group is not None:
                # group_key = str(group).split("#")[-1]
                group_index = world.get(group, world.ns.lv2.index, None)
                if group_index is not None:
                    group_index = int(group_index)
                group_name = world.get(group, world.ns.lv2.name, None)
                if group_name is None:
                    group_name = world.get(group, world.ns.rdfs.label, None)
                if group_name is not None:
                    group_name = str(group_name)
                group_symbol = world.get(group, world.ns.lv2.symbol, None)
                if group_symbol is not None:
                    group_symbol = str(group_symbol)
                group_display_priority = world.get(group, world.ns.lv2.displayPriority, None)
                if group_display_priority is not None:
                    group_display_priority = int(group_display_priority)
                else:
                    group_display_priority = 0
            else:
                group_display_priority = 0
                # logging.debug("Control <{}> has no group.".format(symbol))

            sp = []
            for p in control.get_scale_points():
                sp.append({
                    'label': str(p.get_label()),
                    'value': get_node_value(p.get_value())
                })
            sp = sorted(sp, key=lambda k: k['value'])

            r = control.get_range()
            try:
                vmin = get_node_value(r[1])
            except:
                if sp:
                    vmin = min(sp, key=lambda x: x['value'])
                else:
                    vmin = 0.0
            try:
                vmax = get_node_value(r[2])
            except:
                if sp:
                    vmax = max(sp, key=lambda x: x['value'])
                else:
                    vmax = 1.0
            try:
                vdef = get_node_value(r[0])
            except:
                vdef = vmin

            ports_info.append({
                'symbol': symbol,
                'name': name,
                'group_index': group_index,
                'group_name': group_name,
                'group_symbol': group_symbol,
                'group_display_priority': group_display_priority,
                'value': vdef,
                'range': {
                    'default': vdef,
                    'min': vmin,
                    'max': vmax
                },
                'is_toggled': is_toggled,
                'is_trigger': is_trigger,
                'is_integer': is_integer,
                'is_enumeration': is_enumeration,
                'is_logarithmic': is_logarithmic,
                'is_path': False,
                'path_file_types': None,
                'path_preload': False,
                'envelope': envelope,
                'filter': filter,
                'drawbar': drawbar,
                'is_bypass': is_bypass,
                'bypass_value': bypass_value,
                'not_on_gui': not_on_gui,
                'not_automatic': not_automatic,
                'display_priority': display_priority,
                'scale_points': sp
            })
            #logging.debug("CONTROL PORT {} => {}".format(i, ports_info[i]))

    # Property parameters
    i = len(ports_info)
    for control in world.find_nodes(plugin.get_uri(), world.ns.patch.writable, None):
        symbol = world.get_symbol(control)
        name = str(world.get(control, world.ns.rdfs.label, None))

        #logging.debug(f"Got property parameter with symbol {symbol} => {name}")

        range_type = str(world.get(control, world.ns.rdfs.range, None))
        if range_type == world.ns.atom.Path:
            vdef = None
            vmin = None
            vmax = None
            is_toggled = False
            is_trigger = False
            is_integer = False
            is_enumeration = False
            is_logarithmic = False
            is_path = True
            path_file_types = world.get(control, world.ns.mod.fileTypes, None)
            if path_file_types is not None:
                path_file_types = str(path_file_types).split(",")
            # TODO => Implement LV2 port propierty for path preload => only if really needed!
            path_preload = True
            envelope = None
            filter = None
            drawbar = None
            is_bypass = False
            bypass_value = 0
            sp = []
        else:
            vdef = get_node_value(world.get(control, world.ns.lv2.default, None))
            vmin = get_node_value(world.get(control, world.ns.lv2.minimum, None))
            vmax = get_node_value(world.get(control, world.ns.lv2.maximum, None))

            is_trigger = False
            is_toggled = (range_type == world.ns.atom.Bool)
            is_integer = (range_type == world.ns.atom.Int)
            is_enumeration = world.get(control, world.ns.lv2.enumeration, None) is not None
            is_logarithmic = world.get(control, world.ns.portprops.logarithmic, None) is not None
            is_path = False
            path_file_types = None
            path_preload = False

            # Parameter Desgination => http://lv2plug.in/ns/lv2core#designation
            designation = str(world.get(control, world.ns.lv2.designation, None))

            # Detect Envelope designation
            envelope = None
            if designation:
                for env_param in ["delay", "attack", "hold", "decay", "sustain", "fade", "release"]:
                    if designation == f"http://lv2plug.in/ns/ext/parameters#{env_param}":
                        envelope = env_param
                        designation = None

            # Detect Filter designation
            filter = None
            if designation:
                for flt_param in ["cutoffFrequency", "resonance"]:
                    if designation == f"http://lv2plug.in/ns/ext/parameters#{flt_param}":
                        filter = flt_param
                        designation = None

            # Detect Drawbar designation
            drawbar = None
            if designation:
                if designation == "http://lv2plug.in/ns/ext/parameters#drawbar":
                    drawbar = True
                    designation = None

            is_bypass = False
            bypass_value = 0
            if designation:
                if designation == f"http://lv2plug.in/ns/lv2core#enabled":
                    is_bypass = True
                    bypass_value = 0
                    designation = None

            sp = []
            for p in world.find_nodes(control, world.ns.lv2.scalePoint, None):
                sp.append({
                    'label': str(world.get(p, world.ns.rdfs.label, None)),
                    'value': get_node_value(world.get(p, world.ns.rdf.value, None))
                })
            sp = sorted(sp, key=lambda k: k['value'])

        not_on_gui = world.get(control, world.ns.portprops.notOnGUI, None) is not None
        display_priority = world.get(control, world.ns.lv2.displayPriority, None)
        if display_priority is None:
            display_priority = 0
        else:
            display_priority = int(display_priority)

        # logging.debug("CONTROL {} properties =>".format(control.get_symbol()))
        # for node in control.get_properties():
        # logging.debug("    => {}".format(get_node_value(node)))

        group_index = None
        group_name = None
        group_symbol = None
        group = world.get(control, world.ns.portgroups.group, None)
        if group is not None:
            # group_key = str(group).split("#")[-1]
            group_index = world.get(group, world.ns.lv2.index, None)
            if group_index is not None:
                group_index = int(group_index)
                # logging.warning("Control group <{}> has no index.".format(group_key))
            group_name = world.get(group, world.ns.lv2.name, None)
            if group_name is None:
                group_name = world.get(group, world.ns.rdfs.label, None)
            if group_name is not None:
                group_name = str(group_name)
                # logging.warning("Control group <{}> has no name.".format(group_key))
            group_symbol = world.get(group, world.ns.lv2.symbol, None)
            if group_symbol is not None:
                group_symbol = str(group_symbol)
                # logging.warning("Control group <{}> has no symbol.".format(group_key))
            group_display_priority = world.get(group, world.ns.lv2.displayPriority, None)
            if group_display_priority is not None:
                group_display_priority = int(group_display_priority)
            else:
                group_display_priority = 0
        else:
            group_display_priority = 0
            # logging.debug("Control <{}> has no group.".format(symbol))

        ports_info.append({
            'symbol': symbol,
            'name': name,
            'group_index': group_index,
            'group_name': group_name,
            'group_symbol': group_symbol,
            'group_display_priority': group_display_priority,
            'value': vdef,
            'range': {
                'default': vdef,
                'min': vmin,
                'max': vmax
            },
            'is_toggled': is_toggled,
            'is_trigger': is_trigger,
            'is_integer': is_integer,
            'is_enumeration': is_enumeration,
            'is_logarithmic': is_logarithmic,
            'is_path': is_path,
            'path_file_types': path_file_types,
            'path_preload': path_preload,
            'envelope': envelope,
            'filter': filter,
            'drawbar': drawbar,
            'is_bypass': is_bypass,
            'bypass_value': bypass_value,
            'not_on_gui': not_on_gui,
            'display_priority': display_priority,
            'scale_points': sp
        })
        #logging.debug("CONTROL PROPERTY {} => {}".format(i, ports_info[i]))

    return ports_info


def test_lv2_plugin(plugin_info):
    logging.info(f"Testing '{plugin_info['NAME']}' <{plugin_info['URL']}> ...")
    # Start jalv instance
    try:
        #command = ["jalv", "-s", plugin_info['URL']]
        command = ["jalv", plugin_info['URL']]
        command_env = os.environ.copy()
        if plugin_info['NAME'].endswith("v1"):
            command_env['DISPLAY'] = ":0"
            #logging.warning(f"\tOmitting test!!")
            #return False
        else:
            command_env['DISPLAY'] = "X"
        command_prompt = ">"
        # errors="replace": a plugin printing a non-UTF-8 byte doesn't fail the test
        proc = Popen(command, env=command_env, shell=False, text=True, errors="replace", bufsize=1,
                     stdout=PIPE, stderr=STDOUT, stdin=PIPE)
    except Exception as e:
        logging.error(f"\tCan't start jalv => {e}")
        return False

    # Read lines until prompt
    try:
        res = ""
        while True:
            line = proc.stdout.readline()
            if not line:
                # EOF: jalv has exited before showing the prompt
                proc.wait()
                logging.error(f"\tjalv exited before the prompt (exit code {proc.returncode})")
                return False
            line = line.strip()
            if line == command_prompt:
                break
            elif line:
                res += line
                if "error: Failed to instantiate plugin" in line:
                    logging.error(line)
                    return False
                elif "aborted" in line.lower():
                    logging.error(line)
                    return False
                elif "segmentation fault" in line.lower():
                    logging.error(line)
                    return False
    except Exception as e:
        logging.error(f"\tCan't parse prompt => {e}")
        return False

    # End plugin
    try:
        proc.stdin.writelines(["\n"])
    except Exception as e:
        logging.error(f"\tException while ending jalv => {e}")
    proc.terminate()
    try:
        proc.communicate(timeout=5)
    except Exception as e:
        logging.warning(f"\tCan't terminate jalv. Killing it! => {e}")
        proc.kill()
        return False

    return True

# ------------------------------------------------------------------------------
# Main program
# ------------------------------------------------------------------------------


# Load the engine list (engine_config.json). The LV2 data is loaded on first use (get_world).
load_engines()

if __name__ == '__main__':
    # Init logging
    #log_level = logging.DEBUG
    #log_level = logging.WARNING
    log_level = logging.INFO
    logging.basicConfig(format='%(levelname)s:%(module)s: %(message)s',
                        stream=sys.stderr, level=log_level)
    logging.getLogger().setLevel(level=log_level)

    gstart = int(round(time.time()))
    if len(sys.argv) > 1:
        if sys.argv[1] == "engines":
            prev_engines = engines.keys()
            # generate_engines_config_file(refresh=False)
            update_engine_defaults(refresh=False)
            # Detect new LV2 plugins and generate presets cache for them
            for key, info in engines.items():
                if key not in prev_engines and 'URL' in info and info['URL']:
                    generate_plugin_presets_cache(info['URL'], False)

        elif sys.argv[1] == "presets":
            if len(sys.argv) > 2:
                for plugin_url in sys.argv[2:]:
                    generate_plugin_presets_cache(plugin_url, False)
            else:
                generate_all_presets_cache(False)

        elif sys.argv[1] == "ports":
            if len(sys.argv) > 2:
                logging.info(get_plugin_ports(sys.argv[2]))
            else:
                pass

        elif sys.argv[1] == "mod_ports":
            # The CV and control output ports of plugins, as JSON (docs/zynmod.md)
            print(json.dumps({url: get_plugin_mod_ports(url) for url in sys.argv[2:]}, indent=1))

        elif sys.argv[1] == "all":
            generate_engines_config_file(refresh=False)
            generate_all_presets_cache(False)

        elif sys.argv[1] == "test_lv2_plugins":
            if len(sys.argv) > 3:
                info = {
                    'URL': sys.argv[2],
                    'NAME': sys.argv[3]
                }
                test_lv2_plugin(info)
            else:
                for key, info in engines.items():
                    if 'URL' in info and info['URL']:
                        test_lv2_plugin(info)

    else:
        generate_engines_config_file(refresh=False)
        generate_all_presets_cache(False)

    # get_plugin_ports("https://github.com/dcoredump/dexed.lv2")
    # get_plugin_ports("http://code.google.com/p/amsynth/amsynth")
    # get_plugin_ports("https://obxd.wordpress.com")
    # get_plugin_ports("http://kunz.corrupt.ch/products/tal-noisemaker")
    # get_plugin_ports("http://synthv1.sourceforge.net/lv2")
    # get_plugin_ports("http://drumkv1.sourceforge.net/lv2")

    # generate_plugin_presets_cache("http://code.google.com/p/amsynth/amsynth")
    # logging.info(get_plugin_presets("Dexed"))

    logging.info('Command took {}s'.format(int(round(time.time())) - gstart))

# ------------------------------------------------------------------------------
