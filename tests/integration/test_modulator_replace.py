"""Replacing a modulator through chain edit's Replace (zynqt/chain_edit.py; docs/modulation.md
"Replacing a modulator") on the real state manager: a clean replace moves the bindings at once (a
notice), one that can't move cleanly asks (the "confirm" step): YES moves what can and drops the rest,
NO removes the new modulator again and keeps the old one with its bindings; ZS3s follow; a processor
that isn't a modulator is replaced as before."""

import pytest

from tests.integration.test_local_modulators import m, synth  # noqa: F401 (fixtures)
from tests.integration.test_modulation_chains import cm  # noqa: F401 (fixture)

pytestmark = pytest.mark.integration


@pytest.fixture
def edit(state_manager, monkeypatch):
    import zynautoconnect
    monkeypatch.setattr(zynautoconnect, "autoconnect", lambda *a, **k: None)
    from zynqt.chain_edit import ChainEdit
    return ChainEdit(state_manager)


def replace(edit, proc, eng_code):
    edit.start({"chain_id": proc.chain_id, "processor": proc, "type": proc.type, "engine": eng_code})
    return edit.next_step()


def sources(m):
    return [(b.source_id, b.proc_id, b.symbol, b.depth) for b in m.get_bindings()]


def test_a_clean_replace_moves_the_bindings(state_manager, cm, synth, m, edit):
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    level = synth.controllers_dict["level"]
    assert m.add_binding(f"zm:{lfo.id}:out", level, depth=0.4, curve="exp") is not None
    state_manager.zs3 = {"zs3-1": {"modulation": m.get_state()}}
    step, (chain_id, rnd) = replace(edit, lfo, "ZM/Random")
    assert step == "done" and rnd.eng_code == "ZM/Random" and chain_id == 1
    assert lfo.id not in cm.processors and cm.get_chain(1).get_local_modulators() == [rnd]
    assert sources(m) == [(f"zm:{rnd.id}:out", synth.id, "level", 0.4)] and m.get_bindings()[0].curve == "exp"
    assert edit.status["notice"] == "LFO 1 → Random 1: 1 binding moved"
    assert state_manager.zs3["zs3-1"]["modulation"]["bindings"][0]["source"] == f"zm:{rnd.id}:out"


def test_a_polarity_change_asks_yes_replaces(cm, synth, m, edit):
    lfo = cm.add_zm_modulator("LFO", chain_id=1)
    m.add_binding(f"zm:{lfo.id}:out", synth.controllers_dict["level"], depth=0.4)
    step, text = replace(edit, lfo, "ZM/Envelope")
    assert step == "confirm" and text.startswith("Replace LFO 1 with Envelope 1?") and "Envelope 1 is unipolar" in text
    # both exist while it asks; the old one still has its binding
    assert lfo.id in cm.processors and sources(m)[0][0] == f"zm:{lfo.id}:out"
    step, (_, env) = edit.finish_replace()
    assert step == "done" and lfo.id not in cm.processors
    assert sources(m) == [(f"zm:{env.id}:out", synth.id, "level", 0.4)]


def test_no_cancels_the_replace(cm, synth, m, edit):
    note = cm.add_zm_modulator("Note", chain_id=1)
    m.add_binding(f"zm:{note.id}:velocity", synth.controllers_dict["level"], depth=0.4)
    before = sources(m)
    step, text = replace(edit, note, "ZM/LFO")
    assert step == "confirm" and "no output for 'velocity'" in text
    new_ids = [p.id for p in cm.processors.values() if p.eng_code == "ZM/LFO"]
    step, (chain_id, kept) = edit.cancel_replace()
    assert step == "cancelled" and kept is note and chain_id == 1
    assert note.id in cm.processors and not [i for i in new_ids if i in cm.processors]
    assert cm.get_chain(1).get_local_modulators() == [note] and sources(m) == before


def test_yes_drops_only_what_cant_move(cm, synth, m, edit):
    note = cm.add_zm_modulator("Note", chain_id=1)
    mix = synth.controllers_dict
    m.add_binding(f"zm:{note.id}:gate", mix["level"], depth=0.5)
    m.add_binding(f"zm:{note.id}:pitch", mix["balance"], depth=0.5)
    step, _ = replace(edit, note, "ZM/Envelope")
    assert step == "confirm"
    step, (_, env) = edit.finish_replace()
    assert sources(m) == [(f"zm:{env.id}:out", synth.id, "level", 0.5)]


def test_a_modulation_chains_lv2_modulator_to_zm(cm, m, edit):
    """An LV2 modulator in a modulation chain replaced by a ZM LFO (without the renderer it has no
    sources: nothing bound, nothing to move): the replace works as for any modulator"""
    from tests.integration.test_modulation_chains import mod_chain
    chain, (proc,) = mod_chain(cm)
    xl = cm.add_processor(chain.chain_id, "XL")
    assert xl.type == "Modulator"
    step, (chain_id, lfo) = replace(edit, xl, "ZM/LFO")
    assert step == "done" and lfo.type == "Modulator" and xl.id not in cm.processors
    assert lfo in cm.get_chain(chain_id).get_modulators()
    assert proc.id in cm.processors


def test_other_processors_are_replaced_as_before(cm, synth, edit):
    fx = cm.add_processor(1, "XL")
    assert fx.type != "Modulator"
    step, (chain_id, new) = replace(edit, fx, "XL")
    assert step == "done" and fx.id not in cm.processors and edit.pending is None
