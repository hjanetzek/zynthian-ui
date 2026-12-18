# zynmod: LV2 CV and control-output modulation

zynmod will be a native modulation renderer (`zynlibs/zynmod`, a JACK client in zynthian's
process). It reads modulation sources (LV2 CV outputs, jalv control outputs, Anton lanes, LFOs,
MIDI CC), applies the bindings of [modulation.md](modulation.md) (depth, curve, limits, the
target's value mapping) and writes the targets (CV inputs, jalv's automation ring, MIDI CC). The
design and the phases are in zynthian-stuff `research/2026-12-18-lv2-modulation-renderer-design.md`.

This file describes what exists so far.

## Phase 0: port metadata, autoconnect, the model

Phase 0 adds no renderer and no UI. It provides the data the later phases build on, and it fixes
how autoconnect treats CV ports.

### Port metadata

`zynthian_lv2.get_plugin_mod_ports(uri)` describes the ports a plugin offers to modulation:

```python
{'cv': [{'symbol': 'freqPort', 'name': 'Frequency Mod', 'index': 1, 'is_input': True,
         'min': -1.0, 'max': 1.0, 'default': 0.0}, ...],
 'ctl_out': [{'symbol': 'level', 'name': 'Level', 'index': 5, 'min': 0.001, 'max': 1.0, 'default': 0.1,
              'is_toggled': False, 'is_integer': False, 'is_enumeration': False,
              'is_logarithmic': True, 'is_latency': False, 'scale_points': []}, ...]}
```

- **`cv`**: the `lv2:CVPort` inputs and outputs, in port index order.
  - `min`/`max`/`default` are `None` where the TTL declares no value. Many CV plugins declare none,
    and later phases then assume −1..1.
  - Bipolarity follows from the range: `min < 0 < max`.
- **`ctl_out`**: the control output ports (`lv2:ControlPort` + `lv2:OutputPort`) with their ranges
  and the port properties that matter for a value mapping.
  - `is_latency` marks the `lv2:reportsLatency` / `lv2:latency` port, which is not a modulation
    source.
- `get_plugin_cv_ports(uri)` and `get_plugin_control_output_ports(uri)` return one list each.
  `get_plugin_control_outputs(uri)` still returns only the symbols, for the dynamic ranges and
  value followers.
- **The cache.** Results are cached in memory per plugin URI (`plugin_mod_ports_cache`), like
  `get_plugin_ports`, and dropped when the LV2 data is reloaded (`init_lilv`, e.g. after a plugin
  update). Callers get their own copy.
  - There is no file: zynthian keeps no port data on disk (`jalv/plugin_info_cache.json` holds only
    the engine list's info). So there is no cache version to bump.
  - A plugin that can't be described (unknown URI) gets empty lists, which aren't cached.

**The jalv engine** (`zynthian_engine_jalv_base`):
- `get_modulation_ports()`: `{'cv_in': [...], 'cv_out': [...], 'ctl_out': [...]}` with the
  descriptions above. Each entry also has `port`, the JACK port name (`<jackname>:<symbol>`). It is
  `None` for control outputs, which have no JACK port, and while jalv's client name isn't known.
- `get_cv_port_names()`: the JACK names of the CV ports. Autoconnect calls it. The symbols are
  read before jalv starts (`lv2_cv_symbols`), so the call never queries lilv.
- `log_modulation_ports()`: at start, an INFO line per plugin with modulation ports (visible with
  `ZYNTHIAN_LOG_LEVEL=20`):

  ```
  jalv AMS_VCF-01: modulation ports: CV in ['freqPort [-1.0..1.0]', 'expFM [-1.0..1.0]', ...], CV out [], control out []
  ```

From the command line: `cd zyngine && python3 zynthian_lv2.py mod_ports URI...` prints the
descriptions as JSON.

### CV ports and autoconnect

- **How jalv registers CV ports.** jalv registers an LV2 CV port as a JACK **audio** port named
  after its symbol, with the JACK metadata `http://jackaudio.org/metadata/signal-type` = `CV`
  (`src/jack.c`, `case TYPE_CV`).
  - It does that only when built with JACK metadata. Without metadata it doesn't register CV ports
    at all.
  - Checked with Arch's `zynthian-jalv 1.12.1_git20261215`, under pipewire-jack (PipeWire 1.6.12)
    and under jackd2 (the test VM's dummy jackd): the CV ports carry `signal-type=CV` and the audio
    ports don't.
- **The bug.** The chain audio routing picked a processor's ports with `get_ports(is_audio=True)`
  and paired them by position:
  - a CV output went to the next processor's first audio input, or into the mixer strip;
  - a CV input got the chain's audio.
  
  For example, an AMS LFO → AMS VCF chain connected `outSine` → the VCF's `in` and `outTriangle`
  → its `freqPort` CV input.
- **The fix.** The chain routes leave out every port that either of these names as CV:
  - the processors' LV2 descriptions (`get_cv_port_names()`), which are known before the ports
    exist;
  - the port's JACK metadata, which covers other hosts and any case where the description is
    missing.
  
  With the fix that chain makes only `AMS_VCF-01:out` → `zynmixer_chan:input_00a/b`.
- **Existing connections.** CV inputs stay in autoconnect's table, without sources. A route zynthian
  made to one before is removed. Connections zynthian didn't make (the user's, a later
  renderer's) stay.
- Tests: `tests/unit/test_autoconnect_cv_ports.py`, `tests/integration/test_lv2_mod_ports.py`.

### Port sources in the model

`zynthian_modulation.PortSource` represents a plugin port as a modulation source:
- **Kinds:** `cv` (an LV2 CV output) or `ctl_out` (a control output).
- **Id:** `proc:<processor id>:<port symbol>`.
- **Fields:** `proc`, `port`, and `range` (the TTL range used for normalisation; `None`: −1..1).
  Bipolar if `min < 0 < max`.
- **Not used yet.** The source is `native`: only the renderer will read it.
  - Python has no value for it, so the tick skips its bindings.
  - The source picker (`zynthian_modulation_ui.list_sources`) doesn't list it yet.
- **Storage:** stored in the manager's state like LFOs:

  ```json
  "proc:7:lane_1": {"type": "cv", "name": "lane_1", "proc": 7, "port": "lane_1", "range": [-1, 1]}
  ```

- **Processor changes:**
  - `remap_state()` moves the source with its processor, and drops it when the processor isn't
    in the map;
  - `remove_processor()` removes the source and its bindings.
