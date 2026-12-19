# Engine channel (jalv synths)

**Where:** the chain's controller pages, page "MIDI Controllers" of an LV2 (jalv) synth, entry
"Engine channel" (after the modulation wheel etc.; a page of its own for plugins without MIDI
controllers, e.g. Dexed). The MIDI Controllers page is the last of the plugin's pages (since
2026-12-19; before, it came first). Tk and Qt UIs show it like any other selector.

**What:** the MIDI channel the synth gets the chain's events on.

- **Chain** (default): the chain's own MIDI channel, as always.
- **1..16**: the chain still listens on its own channel (keyboard, step sequencer / pads, CC
  route), but the events reach the synth on the chosen channel, and the controllers zynthian sends
  as MIDI CC (modulation wheel, ...) too. Use it to play one part / track of a multitimbral plugin
  from a chain, e.g. FM1Player Skiff's track 3 from a chain on channel 8: Engine channel 3.
- A chain on **ALL** channels passes every channel through unchanged; the setting has no effect
  there (MPE stays as it is).
- The DSP56300 emulations (Osirus, OsTIrus, Vavra, Xenia, JE8086, Nodal Red 2x) play on channel 1:
  their default is **1** (as before, now changeable).

Saved in snapshots and ZS3s like other controllers. It can be MIDI-learned; it is not offered for
modulation.

Implementation: `zynthian_chain.apply_zmop_midi_chan()` (the router's channel translation,
`zmop_set_midi_chan_trans`), `zynthian_processor.get_engine_midi_chan()`,
`zynthian_engine_jalv.add_engine_midi_chan_ctrl()` / `apply_engine_midi_chan()`; tests in
tests/unit/test_engine_midi_chan.py. Other multitimbral engines (FluidSynth, ZynAddSubFX,
LinuxSampler, setBfree) keep their own part translation and don't have the controller.
