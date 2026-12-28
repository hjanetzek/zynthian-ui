"""The checks of the scenarios (tests/scenarios/README.md): pure functions on what the player recorded and what
zynthian reported (no JACK, no zynthian: tested in tests/unit/test_scenario_checks.py).

A capture is a list of [frame, [bytes]] (frames relative to the start of playing); an audio capture a sequence of
samples from the start of playing (its tone checks need numpy). Each check returns (ok, measured, expected, detail);
ok None is a measurement only (a "record:" entry, reported, never failing)."""

import math
import re

NOTE_NAMES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_number(note):
    """A MIDI note number from an int or a name ("C4" = 60, "F#3", "Bb2")"""
    if isinstance(note, int):
        return note
    m = re.match(r"^([A-Ga-g])([#b]?)(-?\d)$", str(note))
    if not m:
        raise ValueError(f"not a note: {note!r}")
    return NOTE_NAMES[m.group(1).upper()] + {"#": 1, "b": -1, "": 0}[m.group(2)] + (int(m.group(3)) + 1) * 12


def note_hz(note):
    """A note's frequency (12-TET, A4 440 Hz) from a name or number, or {hz: F}"""
    if isinstance(note, dict):
        return float(note["hz"])
    return 440.0 * 2.0 ** ((note_number(note) - 69) / 12.0)


def note_name(n):
    return ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"][n % 12] + str(n // 12 - 1)


# --- the MIDI of a capture ----------------------------------------------------------------------------------

def messages(capture):
    """[(frame, kind, chan 1..16, a, b)]: kind on/off/cc/pp (poly pressure)/cp (channel pressure)/bend/pc/other;
    a note-on with velocity 0 is an off; bend's a is the 14-bit value (8192 centre)"""
    out = []
    for frame, data in capture:
        if not data:
            continue
        st = data[0]
        if st >= 0xF0:
            out.append((frame, "other", 0, st, 0))
            continue
        kind, chan = st & 0xF0, (st & 0x0F) + 1
        a = data[1] if len(data) > 1 else 0
        b = data[2] if len(data) > 2 else 0
        if kind == 0x90 and b > 0:
            out.append((frame, "on", chan, a, b))
        elif kind in (0x80, 0x90):
            out.append((frame, "off", chan, a, b))
        elif kind == 0xB0:
            out.append((frame, "cc", chan, a, b))
        elif kind == 0xA0:
            out.append((frame, "pp", chan, a, b))
        elif kind == 0xD0:
            out.append((frame, "cp", chan, a, 0))
        elif kind == 0xE0:
            out.append((frame, "bend", chan, a | (b << 7), 0))
        elif kind == 0xC0:
            out.append((frame, "pc", chan, a, 0))
        else:
            out.append((frame, "other", chan, a, b))
    return out


def notes(capture):
    """(notes, stray offs): each note {key, chan, vel, on, off (None: never ended), all_off (ended by an all notes
    off / all sounds off, CC 123 / 120, of its channel)}, its note-off the first one of its key on its channel after
    it (first in, first out for overlapping notes of a key on one channel)"""
    held = {}
    out = []
    stray = 0
    for frame, kind, chan, a, b in messages(capture):
        if kind == "cc" and a in (120, 123):
            for (c, _), q in held.items():
                if c == chan:
                    for n in q:
                        n["off"], n["all_off"] = frame, True
                    q.clear()
        elif kind == "on":
            n = {"key": a, "chan": chan, "vel": b, "on": frame, "off": None}
            out.append(n)
            held.setdefault((chan, a), []).append(n)
        elif kind == "off":
            q = held.get((chan, a))
            if q:
                q.pop(0)["off"] = frame
            else:
                stray += 1
    return out, stray


def channel_values(capture, chan, kind, number=None, start=None, end=None):
    """The values of one kind of message on a channel ([(frame, value)]): cc NUMBER, pp (any key, or NUMBER), cp,
    bend; within [start, end) frames if given"""
    out = []
    for frame, k, ch, a, b in messages(capture):
        if ch != chan or k != kind:
            continue
        if start is not None and frame < start or end is not None and frame >= end:
            continue
        if kind == "cc":
            if number is None or a == number:
                out.append((frame, b))
        elif kind == "pp":
            if number is None or a == number:
                out.append((frame, b))
        else:
            out.append((frame, a))
    return out


# --- the audio of a capture ---------------------------------------------------------------------------------------

def tone(samples, rate, win, hz, cents=50.0):
    """The strongest component within +-cents of hz in the samples of the window [t0, t1) (seconds after the start):
    (its frequency, its level in dB re full scale as a sine's peak). A Hann window, zero-padded to 2^17 bins or more,
    the peak interpolated on the log magnitudes: for a steady tone far below a cent at 0.5 s"""
    import numpy as np
    a = np.asarray(samples, dtype=float)[int(round(win[0] * rate)):int(round(win[1] * rate))]
    if len(a) < 64:
        raise LookupError(f"audio in {win} (only {len(a)} samples)")
    w = np.hanning(len(a))
    n = 1 << max(17, int(np.ceil(np.log2(len(a)))) + 2)
    mag = np.abs(np.fft.rfft(a * w, n))
    lo = max(1, int(np.floor(hz * 2.0 ** (-cents / 1200.0) * n / rate)))
    hi = min(len(mag) - 2, int(np.ceil(hz * 2.0 ** (cents / 1200.0) * n / rate)))
    k = lo + int(np.argmax(mag[lo:hi + 1]))
    al, be, ga = (float(np.log(max(m, 1e-30))) for m in mag[k - 1:k + 2])
    den = al - 2.0 * be + ga
    p = 0.5 * (al - ga) / den if den else 0.0
    peak = np.exp(be - 0.25 * (al - ga) * p)
    return float((k + p) * rate / n), float(20.0 * np.log10(max(2.0 * peak / w.sum(), 1e-12)))


def check_tone(e, ctx, rate):
    """A tone of an audio capture: {audio, window: [t0, t1], near: NOTE (or {hz}), cents (the search, default 50),
    measure: cents|db, ref: {window, near} (default the entry's own), floor (dB, default -80)}. cents: how far its
    frequency is from near's (12-TET), or with a ref from the ref's times their notes' ratio (C5 against C4: twice);
    db: its level against the ref's. A tone (cents) or ref below the floor: measured None (the check fails: silence
    isn't in tune). (measured, detail)"""
    audio = ctx["audio"][e["audio"]]
    arate = ctx.get("audio_rate", rate)
    search = float(e.get("cents", 50))
    floor = float(e.get("floor", -80))
    f, db = tone(audio, arate, e["window"], note_hz(e["near"]), search)
    detail = f"{f:.2f} Hz, {db:.1f} dB"
    ref = e.get("ref")
    if ref is not None:
        rwin, rnear = ref.get("window", e["window"]), ref.get("near", e["near"])
        rf, rdb = tone(audio, arate, rwin, note_hz(rnear), search)
        detail += f"; ref {rf:.2f} Hz, {rdb:.1f} dB"
        if rdb < floor:
            return None, detail + f": no ref tone (below {floor} dB)"
    if e.get("measure", "cents") == "db":
        return round(db - rdb, 2) if ref is not None else round(db, 2), detail
    if db < floor:
        return None, detail + f": no tone (below {floor} dB)"
    if ref is not None:
        want = note_hz(e["near"]) / note_hz(rnear)
        return round(1200.0 * math.log2(f / rf / want), 2), detail
    return round(1200.0 * math.log2(f / note_hz(e["near"])), 2), detail


# --- comparing --------------------------------------------------------------------------------------------------

def compare(value, spec):
    """value against an expectation: a number/list/str (equal), or {eq, min, max, tol, in}. (ok, expected text)"""
    if not isinstance(spec, dict):
        return value == spec, repr(spec)
    ok = True
    parts = []
    if "eq" in spec:
        tol = spec.get("tol", 0)
        if isinstance(spec["eq"], (int, float)) and isinstance(value, (int, float)):
            ok &= abs(value - spec["eq"]) <= tol
        else:
            ok &= value == spec["eq"]
        parts.append(f"= {spec['eq']!r}" + (f" ±{tol}" if tol else ""))
    if "min" in spec:
        ok &= value is not None and value >= spec["min"]
        parts.append(f">= {spec['min']}")
    if "max" in spec:
        ok &= value is not None and value <= spec["max"]
        parts.append(f"<= {spec['max']}")
    if "in" in spec:
        ok &= value in spec["in"]
        parts.append(f"in {spec['in']!r}")
    return bool(ok), " and ".join(parts) or "any"


def _expect(e):
    """The expectation of a check entry: "expect" (or the shorthand keys eq/min/max)"""
    if "expect" in e:
        return e["expect"]
    spec = {k: e[k] for k in ("eq", "min", "max", "tol", "in") if k in e}
    return spec or None


def window(e, ctx, rate):
    """The frames [start, end) of a check entry's window (None: open): from/to (seconds after GO), or from_op N
    (the start of the player's N-th op, its log in the order they ran), or from_op_end N (its end: a restart's
    device client opened again), or from_connect {port, op: N} (the first
    connect notification of that port the player got from op N's start on: e.g. autoconnect connecting a restarted
    device), and within S seconds after it. No such op or notification: LookupError (the check fails)"""
    start = int(round(e["from"] * rate)) if "from" in e else None
    end = int(round(e["to"] * rate)) if "to" in e else None
    if "from_op" in e or "from_op_end" in e or "from_connect" in e:
        log = ctx.get("player_ops") or []
        fc = e.get("from_connect")
        n = fc.get("op", 0) if fc else e["from_op_end"] if "from_op_end" in e else e["from_op"]
        if n >= len(log):
            raise LookupError(f"player op {n} (ran {len(log)})")
        start = log[n]["end_frame"] if "from_op_end" in e else log[n]["frame"]
        if fc:
            conns = [g[0] for g in (ctx.get("graph") or []) if g[1] == "connect" and fc["port"] in g[2] and g[0] >= start]
            if not conns:
                raise LookupError(f"a connect notification of {fc['port']} after player op {n}")
            start = conns[0]
        if "within" in e:
            end = start + int(round(float(e["within"]) * rate))
    return start, end


def in_window(frame, w):
    return (w[0] is None or frame >= w[0]) and (w[1] is None or frame < w[1])


def _select(ns, e, rate, ctx=None):
    """The notes of a check entry's filters: key (name or number), keys, chan, from/to (seconds), from_op/within"""
    if "key" in e:
        ns = [n for n in ns if n["key"] == note_number(e["key"])]
    if "keys" in e:
        keys = {note_number(k) for k in e["keys"]}
        ns = [n for n in ns if n["key"] in keys]
    if "chan" in e:
        ns = [n for n in ns if n["chan"] == e["chan"]]
    w = window(e, ctx or {}, rate)
    ns = [n for n in ns if in_window(n["on"], w)]
    if "index" in e:
        ns = ns[e["index"]:e["index"] + 1]
    return ns


def _note_window(ns, e, rate):
    """The frames of the "note" an entry names: {key, index} (the index-th note of that key, 0 first)"""
    sel = _select(ns, e.get("note", {}), rate)
    return sel[0] if sel else None


# --- the checks ---------------------------------------------------------------------------------------------------

def check_entry(e, ctx):
    """One expect/record entry against the context {"captures": {name: capture}, "rate", "stats": {"before",
    "after"} (expander infos by chain ref), "ops": log, "player": result}. Returns a dict for the report"""
    kind = e["check"]
    rate = ctx.get("rate", 48000)
    exp = _expect(e)
    detail = ""
    try:
        if kind in ("notes", "note_count"):
            ns, _ = notes(ctx["captures"][e["capture"]])
            ns = _select(ns, e, rate, ctx)
            measured = len(ns)
            detail = " ".join(f"{note_name(n['key'])}/{n['chan']}@{n['on']}" for n in ns[:24]) + \
                (" ..." if len(ns) > 24 else "")
        elif kind == "notes_closed":
            # every note-on has its note-off (on its channel), no stray note-off; measured: [open, stray]
            ns, stray = notes(ctx["captures"][e["capture"]])
            ns = _select(ns, e, rate, ctx)
            open_ = [n for n in ns if n["off"] is None]
            measured = {"notes": len(ns), "open": len(open_), "stray_offs": stray}
            ended_all = sum(1 for n in ns if n.get("all_off"))
            if ended_all:
                detail = f"{ended_all} ended by an all notes off; "
            exp = exp if exp is not None else {"eq": {"notes": len(ns), "open": 0, "stray_offs": 0}}
            detail = (detail if ns and any(n.get("all_off") for n in ns) else "") + \
                ", ".join(f"open {note_name(n['key'])}/{n['chan']}@{n['on']}" for n in open_[:12])
        elif kind == "keys":
            ns, _ = notes(ctx["captures"][e["capture"]])
            ns = _select(ns, e, rate, ctx)
            measured = [note_name(n["key"]) for n in ns]
            if exp is not None and not isinstance(exp, dict):
                exp = [note_name(note_number(k)) for k in exp]
        elif kind == "distinct_channels":
            # overlapping notes on their own member channels: the number of channels the notes used
            ns, _ = notes(ctx["captures"][e["capture"]])
            ns = _select(ns, e, rate, ctx)
            measured = len({n["chan"] for n in ns})
            detail = " ".join(f"{note_name(n['key'])}/{n['chan']}" for n in ns)
        elif kind == "durations":
            # each selected note's length in seconds (rounded to ms)
            ns, _ = notes(ctx["captures"][e["capture"]])
            ns = _select(ns, e, rate, ctx)
            measured = [round((n["off"] - n["on"]) / rate, 3) if n["off"] is not None else None for n in ns]
            if isinstance(exp, dict) and "each" in exp:
                tol = exp.get("tol", 0)
                each = exp["each"]
                ok = bool(measured) and all(m is not None and abs(m - each) <= tol for m in measured)
                return _result(e, ok, measured, f"each {each} ±{tol} s", detail)
        elif kind == "values":
            # the values of a message kind on the channel of a note, while it sounds: {capture, note: {key,
            # index}, kind: cc|pp|cp|bend, number, stat: first|last|min|max|count|distinct}
            ns, _ = notes(ctx["captures"][e["capture"]])
            n = _note_window(ns, e, rate)
            if n is None:
                return _result(e, False, None, exp, "no such note")
            vals = channel_values(ctx["captures"][e["capture"]], n["chan"], e["kind"], e.get("number"),
                                  n["on"], n["off"] if n["off"] is not None else None)
            if e.get("stat") == "at":
                # the value in force AT seconds after the note-on (the last one sent at or before)
                frame = n["on"] + int(round(float(e["at"]) * rate))
                before = [v for f, v in vals if f <= frame]
                measured = before[-1] if before else None
            else:
                measured = _stat([v for _, v in vals], e.get("stat", "last"))
            detail = f"{note_name(n['key'])}/{n['chan']}: {len(vals)} values" + \
                (f" {vals[0][1]}..{vals[-1][1]}" if vals else "")
        elif kind == "messages":
            # the number of messages of a kind (on, off, cc, pp, cp, bend, other) in a capture: chan, number (a
            # cc's number, a note), value (a cc's value), within the window (from/to, from_op/from_op_end/from_connect + within)
            w = window(e, ctx, rate)
            ms = [m for m in messages(ctx["captures"][e["capture"]]) if m[1] == e["kind"] and in_window(m[0], w)]
            if "chan" in e:
                ms = [m for m in ms if m[2] == e["chan"]]
            if "number" in e:
                ms = [m for m in ms if m[3] == e["number"]]
            if "value" in e:
                ms = [m for m in ms if m[4] == e["value"]]
            measured = len(ms)
            detail = " ".join(f"{m[0] / rate:.3f}s" for m in ms[:12]) + (" ..." if len(ms) > 12 else "")
        elif kind == "expander":
            # a counter of a chain's expander: its change during the scenario (delta: true, default) or its value
            after = (ctx["stats"]["after"] or {}).get(e["chain"])
            before = (ctx["stats"]["before"] or {}).get(e["chain"])
            if after is None:
                return _result(e, False, None, exp, "no expander (per-note modulation not running?)")
            if e.get("delta", True):
                measured = after[e["field"]] - (before or {}).get(e["field"], 0)
            else:
                measured = after[e["field"]]
        elif kind == "voices_idle":
            # no voice of a chain's expander held or sustained (ZM_VS: 0 idle, 1 held, 2 sustained, 3 released)
            after = (ctx["stats"]["after"] or {}).get(e["chain"])
            if after is None:
                return _result(e, False, None, "no voice held", "no expander")
            held = [(i, after["voice_note"][i]) for i, s in enumerate(after["voice_state"]) if s in (1, 2)]
            measured = len(held)
            exp = exp if exp is not None else 0
            detail = f"states {after['voice_state']}, notes {after['voice_note']}"
        elif kind == "ops_ok":
            # (of: player: the player's own ops, player_ops)
            log = ctx.get("player_ops" if e.get("of") == "player" else "ops") or []
            bad = [o for o in log if "error" in o]
            measured = {"ran": len(log), "errors": len(bad)}
            exp = exp if exp is not None else {"eq": {"ran": e.get("ops", len(log)), "errors": 0}}
            detail = "; ".join(o["error"].strip().splitlines()[-1] for o in bad)
        elif kind == "contains":
            # raw messages in this order (other messages between them allowed); measured: how many were found
            seq = [list(m) for m in e["sequence"]]
            w = window(e, ctx, rate)
            i = 0
            for frame, data in ctx["captures"][e["capture"]]:
                if i < len(seq) and in_window(frame, w) and list(data) == seq[i]:
                    i += 1
            measured = i
            exp = exp if exp is not None else len(seq)
            detail = f"{i} of {len(seq)} in order" + (f"; missing from {seq[i]}" if i < len(seq) else "")
        elif kind == "graph":
            # the graph's notifications the player got (port connect / registration): how many of an event
            # (connect, disconnect, register, unregister) of a port, within the window
            w = window(e, ctx, rate)
            evs = [g for g in (ctx.get("graph") or []) if g[1] == e.get("event", "connect") and in_window(g[0], w)
                   and ("port" not in e or e["port"] in g[2])]
            measured = len(evs)
            detail = "; ".join(f"{g[0] / rate:.3f}s {' '.join(str(n) for n in g[2])}" for g in evs[:6])
        elif kind == "recorded":
            measured, exp, detail = check_recorded(e, ctx, rate)
        elif kind == "pattern_notes":
            # the notes (note-ons) a pattern has after the scenario (inspect: {patterns: [SEQ]}), e.g. recorded
            # from an engine's own MIDI (norns' "record" device)
            pat = (ctx.get("patterns") or {}).get(str(e["sequence"])) or {}
            evs = [ev for ev in pat.get("events", []) if ev["command"] == 0x90]
            measured = len(evs)
            detail = ", ".join(f"{note_name(ev['key'])}@{ev['step'] + ev['offset']:.2f}" for ev in evs[:12])
        elif kind == "tone":
            measured, detail = check_tone(e, ctx, rate)
        elif kind == "same_process":
            # zynthian still the process it was before the scenario played (no crash, no restart)
            before, after = ctx.get("pids", (None, None))
            measured = after is not None and before == after
            exp = exp if exp is not None else True
            detail = f"pid {before} -> {after}"
        elif kind == "player":
            p = ctx.get("player") or {}
            measured = {"late": p.get("late"), "connected": bool(p.get("connected")) or not e.get("device", True)}
            exp = exp if exp is not None else {"eq": {"late": 0, "connected": True}}
            detail = f"connected to {p.get('connected')}, xruns {p.get('xruns')}"
        else:
            return _result(e, False, None, exp, f"unknown check {kind!r}")
    except LookupError as err:
        return _result(e, False, None, exp, f"missing {err}")
    if exp is None:
        return _result(e, None, measured, None, detail)
    ok, etext = compare(measured, exp)
    return _result(e, ok, measured, etext, detail)


def _stat(vals, stat):
    if stat == "count":
        return len(vals)
    if stat == "distinct":
        return len(set(vals))
    if not vals:
        return None
    return {"first": vals[0], "last": vals[-1], "min": min(vals), "max": max(vals)}[stat]


def _result(e, ok, measured, expected, detail):
    return {"check": e["check"], "title": e.get("title") or _title(e), "ok": ok, "measured": measured,
            "expected": expected, "detail": detail, "note": e.get("note_text")}


def _title(e):
    keys = [f"{k}={e[k]}" for k in ("capture", "audio", "near", "measure", "window", "chain", "field", "key", "kind", "number", "value", "stat", "at",
                                    "event", "port", "from_op", "from_op_end", "from_connect", "within") if k in e]
    if isinstance(e.get("note"), dict):
        keys.insert(0, "note=" + ",".join(f"{v}" for v in e["note"].values()))
    return f"{e['check']}" + (f" ({', '.join(keys)})" if keys else "")


def run_checks(spec, ctx):
    """The expect entries (pass/fail) and the record entries (measured only) of a scenario"""
    res = [check_entry(e, ctx) for e in spec.get("expect") or []]
    for e in spec.get("record") or []:
        r = check_entry(e, ctx)
        r["record"] = True
        if r["ok"] is not None:
            r["ok_if_expected"] = r["ok"]
        r["ok"] = None
        res.append(r)
    return res


# --- the play section ----------------------------------------------------------------------------------------------

def play_events(play, tempo=120.0):
    """The player's events from a scenario's play section: [[seconds, [bytes]]]. Entry times: t (seconds) or
    beat (at the tempo); messages: note_on/note_off KEY (vel), poly_pressure KEY value, cc N value, pressure value,
    bend value (-8192..8191 or 0..16383 with raw: true), raw [bytes]; ch 1..16 (default 1); "repeat": {count,
    every} repeats an entry"""
    out = []
    for e in play or []:
        times = [_time(e, tempo)]
        if "repeat" in e:
            every = _dur(e["repeat"]["every"], tempo)
            times = [times[0] + i * every for i in range(int(e["repeat"]["count"]))]
        ch = int(e.get("ch", 1)) - 1
        if "note_on" in e:
            msg = [0x90 | ch, note_number(e["note_on"]), int(e.get("vel", 100))]
        elif "note_off" in e:
            msg = [0x80 | ch, note_number(e["note_off"]), int(e.get("vel", 0))]
        elif "poly_pressure" in e:
            msg = [0xA0 | ch, note_number(e["poly_pressure"]), int(e["value"])]
        elif "cc" in e:
            msg = [0xB0 | ch, int(e["cc"]), int(e["value"])]
        elif "pressure" in e:
            msg = [0xD0 | ch, int(e["pressure"])]
        elif "bend" in e:
            v = int(e["bend"]) + (0 if e.get("raw") else 8192)
            msg = [0xE0 | ch, v & 0x7F, (v >> 7) & 0x7F]
        elif "raw" in e:
            msg = list(e["raw"])
        else:
            raise ValueError(f"play entry without a message: {e!r}")
        out += [[round(t, 6), msg] for t in times]
    out.sort(key=lambda x: x[0])
    return out


def _dur(v, tempo):
    if isinstance(v, str) and v.endswith("b"):
        return float(v[:-1]) * 60.0 / tempo
    return float(v)


def _time(e, tempo):
    if "beat" in e:
        return float(e["beat"]) * 60.0 / tempo
    return float(e.get("t", 0))


def check_recorded(e, ctx, rate):
    """Real-time recording: the notes the player played against the notes the pattern got. Entry: sequence, ref (the
    pattern's reference note: its note-ons in the capture "seq_capture" mark the pattern's starts), steps (the
    pattern's), step_seconds, offset_frames (the input's recording offset: the notes expected that much earlier),
    tol (steps, default 1/6: one tick at 24 PPQN and 4 steps per beat). (measured, expected, detail)"""
    step = float(e["step_seconds"]) * rate
    steps = int(e["steps"])
    ref = note_number(e["ref"])
    tol = float(e.get("tol", 1.0 / 6))
    starts = [n["on"] for n in notes(ctx["captures"][e.get("seq_capture", "seq")])[0] if n["key"] == ref]
    played = [n for n in notes(ctx["played"])[0] if n["key"] != ref]
    pat = (ctx.get("patterns") or {}).get(str(e["sequence"])) or {}
    rec = sorted([ev for ev in pat.get("events", []) if ev["command"] == 0x90 and ev["key"] != ref],
                 key=lambda ev: (ev["step"] + ev["offset"], ev["key"]))
    want = []
    for n in played:
        s0 = [f for f in starts if f <= n["on"]]
        if not s0:
            return {"played": len(played), "recorded": len(rec)}, None, "no pattern start before a played note"
        pos = ((n["on"] - s0[-1] - float(e.get("offset_frames", 0))) / step) % steps
        dur = (n["off"] - n["on"]) / step if n["off"] is not None else None
        want.append((n["key"], pos, dur))
    want.sort(key=lambda w: (w[1], w[0]))
    pairs = list(zip(want, rec))
    dpos = [round(abs(r["step"] + r["offset"] - w[1]), 3) for w, r in pairs]
    ddur = [round(abs(r["duration"] - w[2]), 3) for w, r in pairs if w[2] is not None]
    keys_ok = all(w[0] == r["key"] for w, r in pairs)
    measured = {"played": len(want), "recorded": len(rec), "keys_match": keys_ok,
                "max_pos_err": max(dpos, default=None), "max_dur_err": max(ddur, default=None)}
    detail = "; ".join(f"{note_name(w[0])} want {w[1]:.3f}/{w[2]:.3f} got {note_name(r['key'])} "
                       f"{r['step'] + r['offset']:.3f}/{r['duration']:.3f}" for w, r in pairs)
    ok = len(want) == len(rec) and keys_ok and all(d <= tol for d in dpos) and all(d <= tol for d in ddur)
    return measured, {"eq": measured} if ok else f"{len(want)} notes, positions and lengths within {tol:.3f} steps", \
        detail
