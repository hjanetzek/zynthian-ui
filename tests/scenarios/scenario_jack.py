#!/usr/bin/env python3
"""The JACK side of a scenario (tests/scenarios/README.md), run on the target next to the running zynthian:
    PYTHONPATH=/usr/share/zynthian/python python3 scenario_jack.py PLAN.json OUT.json

A player: a MIDI output registered as a PHYSICAL port ("<client>:<device>"), so zynthian's autoconnect takes it
for a hardware MIDI input device (a zmip, its aliases, its "MPE device" option) as a USB keyboard; it plays the
plan's events frame-exactly from the process callback. Recorders: MIDI inputs connected to the plan's capture
sources (the expander's output = what the synth gets, zynseq:output, a MIDI-out chain's device ...), every
event with its frame relative to the start of playing.

The handshake with the runner: when the device is connected to the router (or at once without a device), the
file READY (plan "ready") is written; the player waits for GO (plan "go") and plays from the next period. The
result (OUT.json) after the last event + plan "tail" seconds:
    {"rate", "period", "connected": [ports the device reached], "start": the start frame (absolute),
     "captures": {name: [[frame, [bytes...]], ...]}, "xruns", "late": events played after their frame}"""

import json
import os
import sys
import threading
import time

import jack


def main(plan_path, out_path):
    with open(plan_path) as f:
        plan = json.load(f)
    client = jack.Client(plan.get("client", "zyn-scenario"), no_start_server=True)
    dev = plan.get("device")
    out = client.midi_outports.register(dev, is_physical=True, is_terminal=True) if dev else None
    # (a capture of own ports: {"port": NAME} is an input of this client others connect to, e.g. an external MPE
    # device a MIDI-out chain sends to: "<client>:NAME"; the rest record their sources' outputs)
    caps = {name: client.midi_inports.register(f"cap_{name}") for name in plan.get("captures", {})}
    own = {name: client.midi_inports.register(pname) for name, pname in plan.get("ports", {}).items()}
    caps.update(own)
    rate = client.samplerate
    # the events: [seconds or {"frame": n}, [bytes]] -> sorted (frame, bytes)
    events = []
    for t, data in plan.get("events", []):
        frame = t["frame"] if isinstance(t, dict) else int(round(float(t) * rate))
        events.append((int(frame), bytes(data)))
    events.sort(key=lambda e: e[0])
    state = {"start": None, "next": 0, "late": 0, "xruns": 0}
    got = {name: [] for name in caps}
    lock = threading.Lock()
    go = threading.Event()
    done = threading.Event()

    @client.set_xrun_callback
    def xrun(delay):
        state["xruns"] += 1

    @client.set_process_callback
    def process(nframes):
        f0 = client.last_frame_time
        if out is not None:
            out.clear_buffer()
        if state["start"] is None and go.is_set():
            state["start"] = f0
        start = state["start"]
        if start is not None and out is not None:
            i = state["next"]
            while i < len(events) and events[i][0] - (f0 - start) < nframes:
                off = events[i][0] - (f0 - start)
                if off < 0:
                    state["late"] += 1
                    off = 0
                out.write_midi_event(off, events[i][1])
                i += 1
            state["next"] = i
            if i >= len(events):
                done.set()
        elif start is not None:
            done.set()
        # (all along, absolute frames: what comes before GO too, e.g. an MPE device's setup on connecting)
        with lock:
            for name, port in caps.items():
                for t, d in port.incoming_midi_events():
                    got[name].append([f0 + t, list(bytes(d))])

    client.activate()
    period = client.blocksize
    try:
        for name, sources in plan.get("captures", {}).items():
            for src in sources:
                client.connect(src, caps[name])
        connected = []
        if out is not None:
            t0 = time.monotonic()
            while time.monotonic() - t0 < float(plan.get("connect_timeout", 20)):
                connected = [p.name for p in client.get_all_connections(out)]
                if any(p.startswith("ZynMidiRouter:") for p in connected):
                    break
                time.sleep(0.1)
        with open(plan["ready"] + ".part", "w") as f:
            json.dump({"connected": connected, "rate": rate}, f)
        os.rename(plan["ready"] + ".part", plan["ready"])
        t0 = time.monotonic()
        while not os.path.exists(plan["go"]):
            if time.monotonic() - t0 > float(plan.get("go_timeout", 60)):
                raise SystemExit("no GO from the runner")
            time.sleep(0.01)
        go.set()
        done.wait(float(plan.get("max_seconds", 120)))
        time.sleep(float(plan.get("tail", 1.0)))
    finally:
        client.deactivate()
        client.close()
    with lock:
        # frames relative to the start of playing (before GO: negative)
        for evs in got.values():
            for ev in evs:
                ev[0] -= state["start"] or 0
        res = {"rate": rate, "period": period, "connected": connected, "start": state["start"],
               "late": state["late"], "xruns": state["xruns"], "captures": got}
    with open(out_path + ".part", "w") as f:
        json.dump(res, f)
    os.rename(out_path + ".part", out_path)


if __name__ == "__main__":
    main(*sys.argv[1:3])
