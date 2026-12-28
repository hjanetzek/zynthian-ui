#!/usr/bin/env python3
"""The JACK side of a scenario (tests/scenarios/README.md), run on the target next to the running zynthian:
    PYTHONPATH=/usr/share/zynthian/python python3 scenario_jack.py PLAN.json OUT.json

A player: a MIDI output registered as a PHYSICAL port ("<client>:<device>"), so zynthian's autoconnect takes it
for a hardware MIDI input device (a zmip, its aliases, its "MPE device" option) as a USB keyboard; it plays the
plan's events frame-exactly from the process callback. Recorders: MIDI inputs connected to the plan's capture
sources (the expander's output = what the synth gets, zynseq:output, a MIDI-out chain's device ...), every
event with its frame relative to the start of playing.

Audio recorders (plan "audio": {name: [source ports]}): an audio input per source in a client of their own
("<client>-audio": the player's client feeds the router, so a synth connected to it would look like a feedback loop
to zynthian's modulation renderer), its samples from the start of playing to the end (float32, native order) in
OUT.json's directory as audio-NAME-I.f32 ("audio" in the result: {name: [files]}).

Device clients (plan "clients": {name: [ports]}): extra JACK clients with MIDI inputs, e.g. an external MPE
device a MIDI-out chain sends to ("<name>:<port>"); captured as {name: [client, port]} in plan "device_ports". Their
own clients so that the player's ops can restart them.

The player's ops (plan "ops": [{at: seconds after GO, op, ...}], a thread): "reconnect" {port, gap} (a port's
connections dropped, then made again after gap seconds: a quick replug, a patchbay reconnect), "disconnect"
{port}, "restart" {client, gap} (a device client closed, then opened again with the same name and ports after gap
seconds: a USB replug, a restarted synth; zynthian's autoconnect connects it again as it connected it first). A
port: "<client>:<port>" or one of the player's own. Each op's log entry: its time and frame (relative to the start),
what it did, an error.

The graph's notifications the player gets (port connect, port registration), with their frames: "graph" in the
result (what the server notified, e.g. whether a reconnect produced a connect notification).

The handshake with the runner: when the device is connected to the router (or at once without a device), the
file READY (plan "ready") is written; the player waits for GO (plan "go") and plays from the next period. The
result (OUT.json) after the last event + plan "tail" seconds:
    {"rate", "period", "connected": [ports the device reached], "start": the start frame (absolute),
     "captures": {name: [[frame, [bytes...]], ...]}, "xruns", "late": events played after their frame,
     "ops": the ops' log, "graph": [[frame, "connect"|"disconnect"|"register"|"unregister", names]],
     "connections": {device port: [its connections at the end]}}"""

import json
import os
import sys
import threading
import time

import jack


class DeviceClient:
    """An extra JACK client with MIDI inputs (a device zynthian sends to), recorded into got[capture name]; can be
    closed and opened again (restart)"""

    def __init__(self, name, ports, caps, got, lock):
        self.name, self.ports, self.caps, self.got, self.lock = name, list(ports), caps, got, lock
        self.client = None
        self.opened = 0

    def open(self):
        # (the same name: an exact name, a moment more if the server still has the old one)
        err = None
        for _ in range(50):
            try:
                c = jack.Client(self.name, no_start_server=True, use_exact_name=True)
                break
            except jack.JackOpenError as e:
                err = e
                time.sleep(0.02)
        else:
            raise err
        inports = {p: c.midi_inports.register(p) for p in self.ports}
        mine = [(cap, inports[port]) for cap, (client, port) in self.caps.items() if client == self.name]

        @c.set_process_callback
        def process(nframes):
            f0 = c.last_frame_time
            with self.lock:
                for cap, port in mine:
                    for t, d in port.incoming_midi_events():
                        self.got[cap].append([f0 + t, list(bytes(d))])

        c.activate()
        self.client = c
        self.opened += 1
        return c.name

    def close(self):
        if self.client is not None:
            c, self.client = self.client, None
            c.deactivate()
            c.close()


def main(plan_path, out_path):
    with open(plan_path) as f:
        plan = json.load(f)
    client = jack.Client(plan.get("client", "zyn-scenario"), no_start_server=True)
    dev = plan.get("device")
    # (a keyboard: a physical port zynthian takes as an input device; a controller's own output (device_physical
    # false, e.g. dbm_<model>:host_out): a plain port an engine routes)
    physical = plan.get("device_physical", True)
    out = (client.midi_outports.register(dev, is_physical=physical, is_terminal=physical) if dev else None)
    # (a capture of own ports: {"port": NAME} is an input of this client others connect to, e.g. an external MPE
    # device a MIDI-out chain sends to: "<client>:NAME"; the rest record their sources' outputs)
    caps = {name: client.midi_inports.register(f"cap_{name}") for name in plan.get("captures", {})}
    own = {name: client.midi_inports.register(pname) for name, pname in plan.get("ports", {}).items()}
    caps.update(own)
    aclient = jack.Client(client.name + "-audio", no_start_server=True) if plan.get("audio") else None
    auds = {name: [aclient.inports.register(f"{name}_{i}") for i in range(len(srcs))]
            for name, srcs in plan.get("audio", {}).items()}
    # ([(frame, [bytes per port])] per capture, from its connections on: trimmed to the start of playing at the end)
    aud_data = {name: [] for name in auds}
    rate = client.samplerate
    lock = threading.Lock()
    dev_caps = {name: list(cp) for name, cp in plan.get("device_ports", {}).items()}
    got = {name: [] for name in list(caps) + list(dev_caps)}
    devices = {name: DeviceClient(name, ports, dev_caps, got, lock) for name, ports in plan.get("clients", {}).items()}
    graph = []

    def frame_now():
        return client.frame_time

    def _names(*ports):
        out = []
        for p in ports:
            try:
                out.append(p.name)
            except Exception:
                out.append(None)
        return out

    @client.set_port_connect_callback
    def on_connect(a, b, connect):
        with lock:
            graph.append([frame_now(), "connect" if connect else "disconnect", _names(a, b)])

    @client.set_port_registration_callback
    def on_registration(port, register):
        with lock:
            graph.append([frame_now(), "register" if register else "unregister", _names(port)])
    # the events: [seconds or {"frame": n}, [bytes]] -> sorted (frame, bytes)
    events = []
    for t, data in plan.get("events", []):
        frame = t["frame"] if isinstance(t, dict) else int(round(float(t) * rate))
        events.append((int(frame), bytes(data)))
    events.sort(key=lambda e: e[0])
    state = {"start": None, "next": 0, "late": 0, "xruns": 0}
    ops_log = []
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

    def port_of(name):
        return name if ":" in name else f"{client.name}:{name}"

    def run_op(op):
        kind = op["op"]
        if kind in ("reconnect", "disconnect"):
            port = port_of(op["port"])
            p = client.get_port_by_name(port)
            conns = [q.name for q in client.get_all_connections(p)]
            pairs = [(q, port) if p.is_input else (port, q) for q in conns]
            for a, b in pairs:
                client.disconnect(a, b)
            res = {"port": port, "connections": conns}
            if kind == "reconnect":
                t = time.monotonic()
                time.sleep(float(op.get("gap", 0.002)))
                for a, b in pairs:
                    client.connect(a, b)
                res["gap"] = round(time.monotonic() - t, 4)
            return res
        if kind == "restart":
            dev = devices[op["client"]]
            dev.close()
            time.sleep(float(op.get("gap", 0.3)))
            return {"name": dev.open()}
        raise ValueError(f"unknown op {kind!r}")

    def run_ops():
        t0 = time.monotonic()
        for op in sorted(plan.get("ops", []), key=lambda o: float(o.get("at", 0))):
            wait = float(op.get("at", 0)) - (time.monotonic() - t0)
            if wait > 0:
                time.sleep(wait)
            entry = {"op": op, "t": round(time.monotonic() - t0, 4), "frame": frame_now()}
            try:
                entry["result"] = run_op(op)
            except Exception as e:
                entry["error"] = f"{type(e).__name__}: {e}"
            entry["end_frame"] = frame_now()
            ops_log.append(entry)

    if aclient is not None:
        audio_on = threading.Event()

        @aclient.set_process_callback
        def audio_process(nframes):
            if audio_on.is_set():
                f0 = aclient.last_frame_time
                for name, ports in auds.items():
                    aud_data[name].append((f0, [bytes(p.get_buffer()) for p in ports]))

    for dev in devices.values():
        dev.open()
    client.activate()
    if aclient is not None:
        aclient.activate()
    period = client.blocksize
    ops_thread = None
    try:
        for name, sources in plan.get("captures", {}).items():
            for src in sources:
                client.connect(src, caps[name])
        for name, sources in plan.get("audio", {}).items():
            for src, port in zip(sources, auds[name]):
                aclient.connect(src, port)
        if aclient is not None:
            audio_on.set()
        connected = []
        if out is not None and physical:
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
        if plan.get("ops"):
            ops_thread = threading.Thread(target=run_ops, name="scenario-player-ops", daemon=True)
            ops_thread.start()
        done.wait(float(plan.get("max_seconds", 120)))
        played_to = [p.name for p in client.get_all_connections(out)] if out is not None else []
        if ops_thread is not None:
            ops_thread.join(float(plan.get("max_seconds", 120)))
        time.sleep(float(plan.get("tail", 1.0)))
        connections = {}
        for dev in devices.values():
            for p in dev.ports:
                name = f"{dev.name}:{p}"
                try:
                    connections[name] = [q.name for q in client.get_all_connections(name)]
                except jack.JackError:
                    connections[name] = None
    finally:
        for dev in devices.values():
            dev.close()
        if aclient is not None:
            aclient.deactivate()
            aclient.close()
        client.deactivate()
        client.close()
    with lock:
        # frames relative to the start of playing (before GO: negative)
        start = state["start"] or 0
        for evs in got.values():
            for ev in evs:
                ev[0] -= start
        for ev in graph:
            ev[0] -= start
        for entry in ops_log:
            entry["frame"] -= start
            entry["end_frame"] -= start
        audio = {}
        for name, chunks in aud_data.items():
            audio[name] = []
            # (the samples from the start of playing: the chunks before it dropped, zeros for a late first one)
            skip = (state["start"] or 0) - (chunks[0][0] if chunks else 0)
            for i in range(len(auds[name])):
                data = b"".join(c[1][i] for c in chunks)
                data = data[skip * 4:] if skip >= 0 else bytes(-skip * 4) + data
                fname = f"audio-{name}-{i}.f32"
                with open(os.path.join(os.path.dirname(os.path.abspath(out_path)), fname), "wb") as f:
                    f.write(data)
                audio[name].append(fname)
        if out is not None and not physical:
            # (a controller's output: what the engine connected it to while it played)
            connected = played_to
        res = {"rate": rate, "period": period, "audio": audio, "connected": connected, "start": state["start"],
               "late": state["late"], "xruns": state["xruns"], "captures": got, "ops": ops_log, "graph": graph,
               "connections": connections}
    with open(out_path + ".part", "w") as f:
        json.dump(res, f)
    os.rename(out_path + ".part", out_path)


if __name__ == "__main__":
    main(*sys.argv[1:3])
