"""tests/scenarios/checks.py (no JACK, no zynthian): the MIDI parsing of a capture, the notes with their note-offs
(overlapping notes of a key, all notes off), the play section's events, each check kind against made-up captures,
and the scenario files' form (every scenario parses, its play section converts, its checks are known kinds)."""

import importlib.util
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ck = load("scenario_checks", REPO / "tests/scenarios/checks.py")
R = 48000


def on(f, key, ch=1, vel=100):
    return [f, [0x90 | (ch - 1), key, vel]]


def off(f, key, ch=1):
    return [f, [0x80 | (ch - 1), key, 0]]


def cc(f, n, v, ch=1):
    return [f, [0xB0 | (ch - 1), n, v]]


def test_messages_kinds_and_velocity_zero_is_off():
    cap = [on(0, 60), [1, [0x90, 60, 0]], [2, [0xE1, 0, 0x50]], [3, [0xD2, 70]], [4, [0xA0, 60, 5]], [5, [0xF8]]]
    kinds = [(m[1], m[2]) for m in ck.messages(cap)]
    assert kinds == [("on", 1), ("off", 1), ("bend", 2), ("cp", 3), ("pp", 1), ("other", 0)]
    assert ck.messages(cap)[2][3] == 0x50 << 7


def test_overlapping_notes_of_a_key_end_first_in_first_out():
    ns, stray = ck.notes([on(0, 60), on(10, 60), off(20, 60), off(30, 60), off(40, 61)])
    assert [(n["on"], n["off"]) for n in ns] == [(0, 20), (10, 30)]
    assert stray == 1


def test_all_notes_off_ends_the_channels_notes_only():
    ns, _ = ck.notes([on(0, 60), on(0, 62, ch=2), cc(5, 120, 0)])
    assert ns[0]["off"] == 5 and ns[0]["all_off"] and ns[1]["off"] is None


def test_note_names():
    assert ck.note_number("C4") == 60 and ck.note_number("F#3") == 54 and ck.note_number("Bb2") == 46
    assert ck.note_name(60) == "C4" and ck.note_name(73) == "C#5"


def test_play_events_times_beats_and_repeats():
    ev = ck.play_events([{"beat": 1, "note_on": "C4"}, {"t": 0.1, "cc": 74, "value": 9, "ch": 2},
                         {"t": 0, "bend": -8192, "ch": 3},
                         {"t": 0.0, "poly_pressure": 60, "value": 3, "repeat": {"count": 3, "every": "0.5b"}}], 120)
    assert ev[0] == [0.0, [0xE2, 0, 0]]
    assert [e for e in ev if e[1][0] == 0xA0] == [[0.0, [0xA0, 60, 3]], [0.25, [0xA0, 60, 3]], [0.5, [0xA0, 60, 3]]]
    assert [0.5, [0x90, 60, 100]] in ev and [0.1, [0xB1, 74, 9]] in ev


def ctx(caps, **kw):
    c = {"captures": caps, "rate": R, "stats": {"before": {}, "after": {}}, "ops": [], "player": {}}
    c.update(kw)
    return c


def test_counts_keys_durations_channels():
    cap = [on(0, 60, 2), on(100, 64, 3), off(6000, 60, 2), off(12000, 64, 3)]
    c = ctx({"s": cap})
    assert ck.check_entry({"check": "notes", "capture": "s", "eq": 2}, c)["ok"]
    assert ck.check_entry({"check": "notes", "capture": "s", "key": "E4", "eq": 1}, c)["ok"]
    assert ck.check_entry({"check": "keys", "capture": "s", "expect": ["C4", "E4"]}, c)["ok"]
    assert ck.check_entry({"check": "distinct_channels", "capture": "s", "eq": 2}, c)["ok"]
    assert ck.check_entry({"check": "notes_closed", "capture": "s"}, c)["ok"]
    r = ck.check_entry({"check": "durations", "capture": "s", "index": 0, "expect": {"each": 0.125, "tol": 0.001}}, c)
    assert r["ok"] and r["measured"] == [0.125]
    assert not ck.check_entry({"check": "durations", "capture": "s", "expect": {"each": 0.125, "tol": 0.001}}, c)["ok"]


def test_an_open_note_fails_notes_closed():
    r = ck.check_entry({"check": "notes_closed", "capture": "s"}, ctx({"s": [on(0, 60), on(5, 61), off(9, 61)]}))
    assert r["ok"] is False and r["measured"]["open"] == 1 and "C4" in r["detail"]


def test_values_of_a_note_on_its_channel_while_it_sounds():
    cap = [cc(0, 74, 10, 2), on(0, 60, 2), cc(100, 74, 20, 2), cc(100, 74, 99, 3), cc(200, 74, 30, 2),
           off(300, 60, 2), cc(400, 74, 40, 2)]
    c = ctx({"s": cap})
    e = {"check": "values", "capture": "s", "note": {"key": "C4"}, "kind": "cc", "number": 74}
    assert ck.check_entry(dict(e, stat="first"), c)["measured"] == 10
    assert ck.check_entry(dict(e, stat="last"), c)["measured"] == 30
    assert ck.check_entry(dict(e, stat="max"), c)["measured"] == 30
    assert ck.check_entry(dict(e, stat="count"), c)["measured"] == 3
    assert ck.check_entry(dict(e, stat="at", at=150 / R), c)["measured"] == 20


def test_expander_counters_delta_and_voices():
    stats = {"before": {"x": {"standins": 4, "voice_state": [0], "voice_note": [0]}},
             "after": {"x": {"standins": 20, "ring_mode": 2, "voice_state": [0, 3, 1, 0], "voice_note": [0, 60, 62, 0]}}}
    c = ctx({}, stats=stats)
    assert ck.check_entry({"check": "expander", "chain": "x", "field": "standins", "eq": 16}, c)["ok"]
    assert ck.check_entry({"check": "expander", "chain": "x", "field": "ring_mode", "delta": False, "eq": 2}, c)["ok"]
    r = ck.check_entry({"check": "voices_idle", "chain": "x"}, c)
    assert r["ok"] is False and r["measured"] == 1, "a held voice (state 1); a released one (3) is fine"
    assert ck.check_entry({"check": "expander", "chain": "y", "field": "standins", "eq": 0}, c)["ok"] is False


def test_contains_in_order():
    cap = [cc(0, 101, 0), cc(0, 7, 1), cc(0, 100, 6), cc(0, 6, 15)]
    seq = [[0xB0, 101, 0], [0xB0, 100, 6], [0xB0, 6, 15]]
    assert ck.check_entry({"check": "contains", "capture": "s", "sequence": seq}, ctx({"s": cap}))["ok"]
    assert not ck.check_entry({"check": "contains", "capture": "s", "sequence": seq[::-1]}, ctx({"s": cap}))["ok"]


def test_windows_values_and_the_player_ops():
    # an MCM (cc 100 = 6 on channel 1) before GO, one after each of two player ops, an RPN 0 (cc 100 = 0) between
    cap = [cc(-R, 100, 6), cc(R + 480, 100, 6), cc(R + 960, 100, 0), cc(3 * R + 10, 100, 6), on(3 * R + 100, 60, 2)]
    c = ctx({"d": cap})
    c["player_ops"] = [{"frame": R, "end_frame": R + 96}, {"frame": 3 * R, "end_frame": 3 * R + 96}]
    mcm = {"check": "messages", "capture": "d", "kind": "cc", "chan": 1, "number": 100, "value": 6}
    assert ck.check_entry(dict(mcm, eq=3), c)["ok"]
    assert ck.check_entry(dict(mcm, to=0.0, eq=1), c)["ok"], "before GO"
    assert ck.check_entry(dict(mcm, from_op=0, within=1.0, eq=1), c)["ok"]
    assert ck.check_entry(dict(mcm, from_op=1, within=0.0001, eq=0), c)["ok"], "10 frames after the op: outside"
    assert ck.check_entry(dict(mcm, from_op=1, eq=1), c)["ok"], "no within: to the end"
    assert ck.check_entry(dict(mcm, from_op=2, eq=1), c)["ok"] is False, "no such op: fails, doesn't raise"
    seq = [[0xB0, 100, 6], [0xB0, 100, 0]]
    assert ck.check_entry({"check": "contains", "capture": "d", "sequence": seq, "from_op": 0, "within": 1.0}, c)["ok"]
    assert not ck.check_entry({"check": "contains", "capture": "d", "sequence": seq, "from": 2.0}, c)["ok"]
    assert ck.check_entry({"check": "notes", "capture": "d", "from_op": 1, "within": 1.0, "eq": 1}, c)["ok"]
    # from the op's end (a restart's client opened again)
    ends = [op["end_frame"] for op in c["player_ops"]]
    assert ck.window({"from_op_end": 1, "within": 0.5}, c, R) == (ends[1], ends[1] + R // 2)
    assert ck.window({"from_op": 1, "within": 0.5}, c, R)[0] == c["player_ops"][1]["frame"]
    c["player_ops"].append({"frame": 4 * R, "end_frame": 4 * R, "error": "JackError: x"})
    r = ck.check_entry({"check": "ops_ok", "of": "player"}, c)
    assert r["ok"] is False and r["measured"] == {"ran": 3, "errors": 1}


def test_graph_notifications():
    c = ctx({})
    c["graph"] = [[R, "disconnect", ["a:out", "dev:in"]], [R + 100, "connect", ["a:out", "dev:in"]],
                  [R + 200, "connect", ["a:out", "other:in"]], [3 * R, "connect", ["a:out", "dev:in"]]]
    c["player_ops"] = [{"frame": R, "end_frame": R + 96}]
    e = {"check": "graph", "event": "connect", "port": "dev:in"}
    assert ck.check_entry(dict(e, eq=2), c)["ok"]
    assert ck.check_entry(dict(e, from_op=0, within=1.0, eq=1), c)["ok"]
    assert ck.check_entry(dict(e, event="disconnect", from_op=0, within=1.0, eq=1), c)["ok"]
    # a window from the first connect notification of a port after an op (R + 100), 0.01 s
    cap = [cc(R + 50, 100, 6), cc(R + 300, 100, 6), cc(R + 1000, 100, 6)]
    c["captures"] = {"d": cap}
    m = {"check": "messages", "capture": "d", "kind": "cc", "number": 100,
         "from_connect": {"port": "dev:in", "op": 0}, "within": 0.01}
    assert ck.check_entry(dict(m, eq=1), c)["ok"], "R + 300 only: R + 50 before, R + 1000 after"
    r = ck.check_entry(dict(m, from_connect={"port": "none:in", "op": 0}, eq=1), c)
    assert r["ok"] is False and "connect notification" in r["detail"]


def test_recorded_positions_modulo_the_pattern_with_an_offset():
    step = 6000
    seq = [on(1000, 38), off(1000 + step, 38), on(1000 + 16 * step, 38), off(1000 + 17 * step, 38)]
    played = [on(1000 + int(2.5 * step), 60), off(1000 + int(4.5 * step), 60),
              on(1000 + int(17.25 * step), 64), off(1000 + int(18.25 * step), 64)]
    pattern = {"events": [{"step": 0, "offset": 0.0, "duration": 1.0, "command": 0x90, "key": 38},
                          {"step": 2, "offset": 0.0, "duration": 2.0, "command": 0x90, "key": 60},
                          {"step": 0, "offset": 0.75, "duration": 1.0, "command": 0x90, "key": 64}]}
    c = ctx({"seq": seq}, played=played, patterns={"0": pattern})
    e = {"check": "recorded", "sequence": 0, "ref": "D2", "steps": 16, "step_seconds": 0.125, "offset_frames": 3000}
    r = ck.check_entry(e, c)
    assert r["ok"], r
    assert r["measured"]["max_pos_err"] == 0.0
    assert not ck.check_entry(dict(e, offset_frames=0), c)["ok"], "without the offset half a step off"


def saw(hz, seconds, amp=0.5, rate=R, harmonics=12):
    """A band-limited sawtooth (its harmonics' sines), as numpy samples"""
    np = pytest.importorskip("numpy")
    t = np.arange(int(seconds * rate)) / rate
    return amp * sum(np.sin(2 * np.pi * hz * k * t) / k for k in range(1, harmonics + 1))


def test_tone_pitch_and_level_of_an_audio_capture():
    """Two notes sounding together: C4 bent up an octave after 1 s, E4 held and 6 dB quieter after 1 s; the pitch to
    a fraction of a cent, a note's level against its own earlier or another note's"""
    np = pytest.importorskip("numpy")
    first = saw(ck.note_hz("C4"), 1.0) + saw(ck.note_hz("E4"), 1.0)
    then = saw(ck.note_hz("C5") * 2 ** (3 / 1200), 1.0) + saw(ck.note_hz("E4"), 1.0, amp=0.25)
    c = ctx({}, audio={"a": np.concatenate([first, then])})
    w1, w2 = [0.25, 0.75], [1.25, 1.75]
    e = {"check": "tone", "audio": "a", "window": w2, "near": "C5", "ref": {"window": w1, "near": "C4"}}
    r = ck.check_entry(dict(e, eq=0, tol=5), c)
    assert r["ok"] and r["measured"] == pytest.approx(3.0, abs=0.3), r
    assert not ck.check_entry(dict(e, eq=0, tol=1), c)["ok"], "3 cents off"
    r = ck.check_entry({"check": "tone", "audio": "a", "window": w2, "near": "E4", "eq": 0, "tol": 0.5}, c)
    assert r["ok"], r
    r = ck.check_entry({"check": "tone", "audio": "a", "window": w2, "near": "E4", "measure": "db",
                        "ref": {"window": w1}, "max": -5}, c)
    assert r["ok"] and r["measured"] == pytest.approx(-6.02, abs=0.2), r
    r = ck.check_entry({"check": "tone", "audio": "a", "window": w2, "near": "C5", "measure": "db",
                        "ref": {"window": w1, "near": "C4"}, "min": -1, "max": 1}, c)
    assert r["ok"], r
    # (C4 gone after the bend: what's left near it is the window's leakage)
    r = ck.check_entry({"check": "tone", "audio": "a", "window": w2, "near": "C4", "measure": "db",
                        "ref": {"window": w1}, "max": -40}, c)
    assert r["ok"], r
    assert ck.check_entry({"check": "tone", "audio": "a", "window": [5, 6], "near": "C4", "eq": 0}, c)["ok"] is False
    silent = ctx({}, audio={"a": np.zeros(R)})
    r = ck.check_entry({"check": "tone", "audio": "a", "window": [0.25, 0.75], "near": "C4", "eq": 0, "tol": 5}, silent)
    assert r["ok"] is False and r["measured"] is None and "no tone" in r["detail"]


def test_record_entries_never_fail():
    res = ck.run_checks({"record": [{"check": "notes", "capture": "s", "eq": 5}]}, ctx({"s": []}))
    assert res[0]["ok"] is None and res[0]["ok_if_expected"] is False


KNOWN = {"notes", "note_count", "notes_closed", "keys", "distinct_channels", "durations", "values", "messages",
         "expander", "voices_idle", "ops_ok", "player", "same_process", "contains", "recorded", "graph", "tone", "pattern_notes"}


@pytest.mark.parametrize("path", sorted((REPO / "tests/scenarios/scenarios").glob("*.yaml")), ids=lambda p: p.stem)
def test_scenario_files(path):
    yaml = pytest.importorskip("yaml")
    sc = yaml.safe_load(path.read_text())
    assert sc.get("title") and sc.get("description") and sc.get("performance", {}).get("chains")
    ck.play_events(sc.get("play"), float(sc["performance"].get("tempo") or 120))
    for e in (sc.get("expect") or []) + (sc.get("record") or []):
        assert e["check"] in KNOWN, e
    assert sc.get("expect"), "a scenario asserts something"
    mp = load("make_performance", REPO / "tools/performance/make_performance.py")
    spec = dict(sc["performance"], name=f"scenario-{path.stem}")
    assert mp.validate_spec(spec)[0] == []


def test_pattern_notes():
    ctx = {"patterns": {"0": {"events": [{"command": 0x90, "key": 36, "step": 1, "offset": 0.2},
                                         {"command": 0xB0, "key": 20, "step": 2, "offset": 0},
                                         {"command": 0x90, "key": 37, "step": 3, "offset": 0}]}}}
    r = ck.check_entry({"check": "pattern_notes", "sequence": 0, "min": 2}, ctx)
    assert r["ok"] and r["measured"] == 2
