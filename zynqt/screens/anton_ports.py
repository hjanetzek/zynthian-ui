"""Outputs of a Lua Sources (Anton, AT) processor: its port map (docs/anton-engine.md "Port map").
The unit's outputs with the preset's device names, each to Chain, Off, the library's default or a
zynthian MIDI destination (a MIDI output device, the USB gadget, another chain's input); a refused
map's reason; Merge when two interfaces of one port number go to the chain."""

from zyngine.zynthian_engine_anton import port_destinations
from zyngui.zynthian_anton_ports_data import MERGE_INFO, output_rows, target_options
from zynqt.screens.base import SelectorScreen, entry, separator


class AntonPorts(SelectorScreen):
    name = "anton_ports"
    default_icon = "midi_output.png"

    def __init__(self, ui, parent=None):
        super().__init__(ui, parent)
        self.processor = None

    def build(self):
        self.processor = self.ui.current_processor
        engine = getattr(self.processor, "engine", None)
        if engine is not None and hasattr(engine, "refresh_port_routes"):
            engine.refresh_port_routes()
        super().build()

    def _engine(self):
        engine = getattr(self.processor, "engine", None)
        return engine if engine is not None and hasattr(engine, "get_port_outputs") else None

    def fill(self):
        engine = self._engine()
        if engine is None:
            self.set_title("Outputs")
            self.set_entries([entry("Not a Lua Sources processor.", enabled=False)])
            return
        self.set_title(f"{self.processor.get_basepath()} > Outputs")
        destinations = port_destinations(self.state_manager, self.processor.chain)
        old = self.entries[self._index]["data"] if 0 <= self._index < len(self.entries) else None
        refused = f"Refused: {engine.port_error}\nThe previous map stays in effect.\n\n" if engine.port_error else ""
        e = []
        if engine.port_error:
            e.append(entry(f"⚠ Refused: {engine.port_error}", enabled=False,
                           info=f"The map was refused, the previous one stays in effect:\n{engine.port_error}"))
        if not engine.lib_loaded:
            e.append(entry("No preset loaded: the map applies with the next one.", enabled=False))
        e.append(separator("> Outputs"))
        for title, info, row in output_rows(engine, destinations):
            e.append(entry(title, lambda x, r=row: self.pick(r), info=refused + info, icon="midi_output.png", level=True,
                           data=row["id"]))
        if engine.port_merge_matters():
            e.append(separator("> Options"))
            e.append(entry(("☒ " if engine.port_merge else "☐ ") + "Merge",
                           lambda x: self.apply(lambda: engine.set_port_merge(not engine.port_merge)),
                           icon="midi_output.png",
                           info=refused + MERGE_INFO, data="merge"))
        if engine.get_port_state() is not None:
            e.append(entry("Reset to default", lambda x: self.apply(engine.reset_ports), icon="delete.png",
                           info="Forget this processor's map: the library's default routes again."))
        # The same output (or Merge) stays selected when a refusal's row comes or goes
        index = next((i for i, x in enumerate(e) if old is not None and x["data"] == old), None)
        self.set_entries(e, index)

    def pick(self, row):
        engine = self._engine()
        destinations = port_destinations(self.state_manager, self.processor.chain)
        current = row["target"]

        opts = []
        for title, target, info in target_options(engine, row["id"], destinations):
            if target == "":
                opts.append((title, None, None, None))
                continue
            mark = "\u2612 " if target == current else "\u2610 "
            opts.append((mark + title, lambda t=target: self.apply(lambda: engine.set_port_target(row["id"], t)),
                         info, "midi_output.png"))
        selected = next((i for i, o in enumerate(opts) if o[0].startswith("☒")), 0)
        self.ui.show_options(f"{row['name']} →", opts, selected)

    def apply(self, change):
        """A change of the map (anton_source_ports waits on the runtime's worker): in the
        background, then the list again (with the reason when it was refused)"""
        def done(error):
            if error:
                self.ui.show_info(f"Refused: {error}", 4000)
            if self.ui.current_screen == self.name:
                self.fill()
        self.ui.run_background(change, done)
