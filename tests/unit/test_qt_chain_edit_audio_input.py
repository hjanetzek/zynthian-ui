"""zynqt.chain_edit: a new chain whose engine doesn't want the physical inputs (auto_audio_input
False) starts without an audio input, even as an audio thru chain (Special); other engines keep
their chain type's default."""

from types import SimpleNamespace

import pytest

from zynqt import chain_edit


class FakeChain:
    def __init__(self, audio_thru):
        self.audio_in = [1, 2] if audio_thru else []
        self.synth_slots = [[1]]

    def init_MPE(self):
        pass


class FakeChainManager:
    def __init__(self, engine):
        self.engine = engine
        self.chain = None

    def add_chain(self, chain_id, midi_chan, midi_thru, audio_thru, zmop_index, chain_pos=None, fast_refresh=False):
        self.chain = FakeChain(audio_thru)
        return 5

    def get_chain(self, chain_id):
        return self.chain

    def add_processor(self, chain_id, eng_code):
        return SimpleNamespace(engine=self.engine, type="Special")

    def set_chain_title(self, *a):
        pass

    def rebuild_optimisation_cache(self):
        pass

    def set_active_chain_by_id(self, chain_id):
        pass


@pytest.mark.parametrize("auto, audio_in", [(False, []), (True, [1, 2])])
def test_a_new_special_chain_and_its_engines_audio_input(monkeypatch, auto, audio_in):
    monkeypatch.setattr(chain_edit.zynautoconnect, "request_audio_connect", lambda *a: None)
    monkeypatch.setattr(chain_edit.zynautoconnect, "request_midi_connect", lambda *a: None)
    cm = FakeChainManager(SimpleNamespace(auto_audio_input=auto))
    sm = SimpleNamespace(chain_manager=cm, start_busy=lambda *a, **k: None, end_busy=lambda *a: None)
    ce = chain_edit.ChainEdit(sm)
    ce.start({"type": "Special", "engine": "NR", "midi_chan": 0, "midi_thru": True, "audio_thru": True})
    step, result = ce.next_step()
    assert step == "done" and cm.chain.audio_in == audio_in
