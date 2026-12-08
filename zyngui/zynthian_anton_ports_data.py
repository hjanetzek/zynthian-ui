"""The Outputs picker's lists for a Lua Sources (Anton, AT) processor's port map, shared by the
Qt UI (zynqt.screens.anton_ports) and Tk (zynthian_gui_processor_options); docs/anton-engine.md
"Port map"."""

from zyngine.zynthian_engine_anton import TARGET_CHAIN, TARGET_OFF, target_kind

INFO = ("Where this output of the source goes:\n"
        "Chain: the chain's MIDI (and its own JACK port).\n"
        "Off: nowhere.\n"
        "A device or chain: its own JACK port, connected there.\n"
        "Default: the preset's device port to the chain, the others unconnected.")


def target_title(target, destinations):
    """A target as the picker names it"""
    kind, arg = target_kind(target)
    if kind == "chain":
        return "Chain"
    if kind == "off":
        return "Off"
    for t, title, _ in destinations:
        if t == target:
            return title
    if kind == "dev":
        return f"{arg} (absent)"
    if kind == "to-chain":
        return f"Chain {arg} (absent)"
    return "Default"


def route_title(to):
    return {"chain": "Chain", "port": "own port", None: "Off"}.get(to, "own port")


def output_rows(engine, destinations):
    """(title, info, row) of each output"""
    rows = []
    for row in engine.get_port_outputs():
        name = row["name"]
        if row["devices"]:
            name += " · " + ", ".join(row["devices"])
        if row["target"] is None:
            where = f"Default ({route_title(row['to'])})"
        else:
            where = target_title(row["target"], destinations)
        info = [f"{row['name']}: {where}."]
        if row["devices"]:
            info.append("The preset's devices on this port: " + ", ".join(row["devices"]) + ".")
        if row["label"]:
            info.append(f"Label on the unit: {row['label']}")
        info.append(f"JACK port: {row['jack_port']}")
        rows.append((f"{name} → {where}", "\n".join(info) + "\n\n" + INFO, row))
    return rows


def target_options(engine, port_id, destinations):
    """(title, target, info) for the targets of an output: Default, Chain, Off, then the
    destinations under "Devices" and "Chains" headings (target "" for a heading)"""
    opts = [(f"Default ({route_title(engine.port_defaults.get(port_id, 'port'))})", None,
             "The library's default: the preset's device port to the chain, the others unconnected."),
            ("Chain", TARGET_CHAIN, "To the chain's MIDI (merged with the other outputs there)."),
            ("Off", TARGET_OFF, "Nowhere: what the source sends here is dropped.")]
    devices = [d for d in destinations if d[0].startswith("dev:")]
    chains = [d for d in destinations if d[0].startswith("chain:")]
    if devices:
        opts.append(("Devices", "", None))
        opts += [(title, target, f"To the MIDI output {title}.") for target, title, _ in devices]
    if chains:
        opts.append(("Chains", "", None))
        opts += [(title, target, f"To the MIDI input of chain {title}.") for target, title, _ in chains]
    return opts


MERGE_INFO = ("Two interfaces of one port number (e.g. MIDI IO 1 and USB DEV 1) go to the chain: Merge "
              "lets both in, each message once per interface.")
