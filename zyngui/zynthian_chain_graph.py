# -*- coding: utf-8 -*-
# ******************************************************************************
# ZYNTHIAN PROJECT: Zynthian GUI
#
# The chain manager's graph: UI-independent part of zynthian_gui_chain_manager, used by the Tk
# and Qt UIs.
#
# Copyright (C) 2025-2026 Fernando Moyano <jofemodo@zynthian.org>
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation; either version 2 of
# the License, or any later version.
#
# For a full copy of the GNU General Public License see the LICENSE.txt file.
#
# ******************************************************************************

DST_TYPES = ("MIDI Synth", "Audio Effect", "MIDI Tool", "Special", "midi_key_range", "add_midi_proc",
             "midi_output", "audio_out")
# (modulators sit side by side: no lines between them; the strip neither)
SRC_TYPES = ("MIDI Synth", "Audio Generator", "Audio Effect", "MIDI Tool", "Special", "midi_key_range",
             "midi_input", "add_midi_proc", "audio_in")


def _add_node(nodes, chain_idx, row, title, chain_id, proc="", slot=None, idx=None):
    """Add a node to the graph

    chain_idx: column (chain) of the node
    row: row of the node
    title: title shown
    chain_id: the zynthian chain_id (not necessarily the display position)
    proc: processor object, or a string naming a non-processor node
    """
    while len(nodes) <= chain_idx:
        nodes.append([])
    while len(nodes[chain_idx]) <= row:
        nodes[chain_idx].append([])
    proc_type = proc if isinstance(proc, str) else proc.type
    nodes[chain_idx][row].append({
        "title": title,
        "chain_id": chain_id,
        "proc": proc,
        "slot": slot,  # processor slot
        "idx": idx,  # index of (parallel) processor within slot
        "pos": [chain_idx, row, len(nodes[chain_idx][row])],  # position of node within graph
        "is_dst": proc_type in DST_TYPES,
        "is_src": proc_type in SRC_TYPES
    })


def _modulator_voices(chain_manager, processor):
    """A local modulator's voices while its chain's per-note modulation runs it per voice, else 0"""
    modulation = getattr(getattr(chain_manager, "state_manager", None), "modulation", None)
    try:
        return int(modulation.processor_voices(processor)) if modulation is not None else 0
    except (AttributeError, TypeError):
        return 0


def build_chain_graph(chain_manager):
    """The chains as graph: nodes[chain_idx][row] is the list of (parallel) nodes in that row.
    Rows: chain options, MIDI input, MIDI processors, synths or MIDI output, audio input, audio
    processors, audio output, local modulators (a modulation chain: its modulators, its strip). A synth with audio inputs has its audio input, once one is set,
    beside the row above it (the MIDI input or the last MIDI tool). Returns (nodes, rows): rows is
    the largest number of rows."""
    nodes = []
    rows = 0
    for chain_idx, chain in enumerate(chain_manager.chains.values()):
        chain_id = chain.chain_id
        row = 0

        # Chain option button
        _add_node(nodes, chain_idx, row, chain.get_name(), chain_id, "chain_options")
        row += 1
        # MIDI input
        if chain.is_midi():
            _add_node(nodes, chain_idx, row, "MIDI Input", chain_id, "midi_input")
            row += 1
        # MIDI processors
        for slot_idx, slot in enumerate(chain.midi_slots):
            for proc_idx, processor in enumerate(slot):
                _add_node(nodes, chain_idx, row, processor.get_name(), chain_id, processor, slot_idx, proc_idx)
            if len(nodes[chain_idx]) > row:
                row += 1
        if chain.is_modulation():
            # A modulation chain (docs/modulation.md "Modulation chains"): a row per modulator,
            # then its strip (amount, hold) at the bottom, as a mixbus's
            for slot_idx, slot in enumerate(chain.mod_slots):
                for proc_idx, processor in enumerate(slot):
                    if processor is chain.modulation_proc:
                        continue
                    _add_node(nodes, chain_idx, row, processor.get_name(), chain_id, processor, slot_idx, proc_idx)
                if len(nodes[chain_idx]) > row:
                    row += 1
            _add_node(nodes, chain_idx, row, "Modulation Strip", chain_id, chain.modulation_proc, 0, 0)
            row += 1
            rows = max(rows, row)
            continue
        if chain.synth_slots:
            if chain.audio_in and row > 0 and chain.synth_takes_audio():
                # A synth with audio inputs (docs/architecture.md "Synths with audio inputs"), once
                # one is set: its audio input beside the MIDI input (or the last MIDI tool), both
                # feeding the synth
                _add_node(nodes, chain_idx, row - 1, "Audio Input", chain_id, "audio_in")
            # Synths
            for slot_idx, slot in enumerate(chain.synth_slots):
                for proc_idx, processor in enumerate(slot):
                    _add_node(nodes, chain_idx, row, processor.get_name(), chain_id, processor, slot_idx, proc_idx)
                if len(nodes[chain_idx]) > row:
                    row += 1
        elif chain.is_midi():
            _add_node(nodes, chain_idx, row, "MIDI Output", chain_id, "midi_output")
            row += 1
        # Audio input
        if chain.audio_thru and chain.zynmixer_proc and chain.zynmixer_proc.eng_code != "MR":
            _add_node(nodes, chain_idx, row, "Audio Input", chain_id, "audio_in")
            row += 1
        # Audio processors
        for slot_idx, slot in enumerate(chain.audio_slots):
            for proc_idx, processor in enumerate(slot):
                _add_node(nodes, chain_idx, row, processor.get_name(), chain_id, processor, slot_idx, proc_idx)
            if len(nodes[chain_idx]) > row:
                row += 1
        # Audio output
        if chain.is_audio():
            _add_node(nodes, chain_idx, row, "Audio Output", chain_id, "audio_out")
            row += 1
        # Local modulators (docs/modulation.md "Local modulators"): below the chain's flow, a row
        # each, in the modulation colour, without lines (they feed nothing in the chain); a per-voice
        # one (per-note modulation, docs/zynmod.md) with its voices: "LFO 1 ×4"
        for slot_idx, slot in enumerate(getattr(chain, "mod_slots", None) or ()):
            for proc_idx, processor in enumerate(slot):
                name = processor.get_name()
                voices = _modulator_voices(chain_manager, processor)
                if voices:
                    name = f"{name} \u00d7{voices}"
                _add_node(nodes, chain_idx, row, name, chain_id, processor, slot_idx, proc_idx)
            if len(nodes[chain_idx]) > row:
                row += 1
        rows = max(rows, row)
    return nodes, rows


def node_kind(node):
    """Colour class of a node: "chain", "midi", "synth", "audio", "special", "modulation" (a
    modulation chain's modulators and strip, an instrument chain's local modulators) or "" (other)"""
    proc = node.get("proc")
    if isinstance(proc, str):
        match proc:
            case "chain_options":
                return "chain"
            case "midi_input" | "note_range" | "add_midi_proc" | "midi_output" | "midi_key_range":
                return "midi"
            case "audio_in" | "audio_out":
                return "audio"
        return ""
    match proc.type:
        case "MIDI Input" | "MIDI Output" | "MIDI Tool":
            return "midi"
        case "MIDI Synth" | "Audio Generator":
            return "synth"
        case "Audio Input" | "Audio Output" | "Audio Effect":
            return "audio"
        case "Special":
            return "special"
        case "Modulator":
            return "modulation"
    return ""
