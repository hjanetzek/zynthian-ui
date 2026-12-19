"""ZM modulator sources for the modulation tests without a chain manager: a ZM LFO or MIDI CC
model wrapped as its source (zynthian_engine_zynmod_modulators.ZMSource), registered with a
manager, as the ZM engine registers a processor's outputs. They replace the former built-in
LFOSource / MidiCCSource in the tests of the manager's maths (docs/modulation.md "ZM modulators")."""

from zyngine import zynmod_modulators as zm
from zyngine.zynthian_engine_zynmod_modulators import ZMSource


def lfo_source(manager=None, sid="lfo1", rate=1.0, shape="sine", phase=0.0, t0=0.0, bipolar=True, owner=None,
               seed=0):
    """A ZM LFO's output at a fixed rate, its cycle starting at t0 (seconds, CLOCK_MONOTONIC)"""
    model = zm.LFOModel()
    model.clock.rate = rate
    model.shape = shape
    model.phase = phase
    model.bipolar = bipolar
    model.seed = seed
    model.voices[0].reset(t0, 0.0, model.clock.cycles_per_second())
    source = ZMSource(sid, model, "out", name=getattr(owner, "name", None) or f"LFO {sid}", owner=owner)
    if manager is not None:
        manager.register_source(source)
    return source


def cc_source(manager=None, sid="cc1", cc=1, chan=None, device=None, owner=None):
    """A ZM MIDI CC's output; with a manager, its MIDI listener too (the manager's midi_event feeds it)"""
    model = zm.CCModel()
    model.cc = cc
    model.chan = chan
    model.device = device
    source = ZMSource(sid, model, "out", name=getattr(owner, "name", None) or f"CC{cc}", owner=owner)
    if manager is not None:
        manager.register_source(source)

        def listener(key, izmip, evtype, ch, d1, d2, device_uid):
            if evtype == 0xB and model.matches(ch, d1, device_uid):
                model.control(d2)
        manager.add_midi_listener(source, listener)
    return source
