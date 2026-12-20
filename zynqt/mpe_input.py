"""MPE input here (docs/modulation.md "MPE input here"): the top bar's button that routes the MPE
input devices (the ease-mpe keygrid: zynautoconnect.get_mpe_input_zmips) to the chain the screen is
about, so their member channels reach one chain, not every chain (the keygrid's MULTI default).

The chain: the active chain, on the screens about a chain (chain control, chain options, the chain
manager: its selected chain, the mixer: its selected strip; all of them select by the active
chain). Shown only there, with an MPE input device and for a chain with MIDI input (not Main, not
an audio chain).

States (chain_manager.mpe_input_routing): "on" (routed only to this chain), "shared" (to this chain
and others, e.g. the default: all chains), "off" (not to this chain). A tap routes the devices to
this chain only; on a chain that doesn't take MPE (mpe_input_mode "channel") it first offers what
would make it take MPE (chain_manager.mpe_input_fixes). A tap when already "on" gives a small menu:
back to all chains, or off for this chain. Also in chain options ("MPE input -> this chain") and as
the CUIA MPE_INPUT_HERE."""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot


# The screens about a chain (their chain: the active chain)
CHAIN_SCREENS = ("chain_control", "chain_options", "chain_manager", "mixer")

FIX_TEXTS = {
    "all_channels": ("Take MPE: all MIDI channels",
                     "The chain takes all MIDI channels and its MPE synth gets an MPE zone (channel 1 the master, "
                     "2-16 a note each). It then also hears keyboards on any channel."),
    "per_note": ("Take MPE: per-note modulation, MPE controller input",
                 "Per-note modulation with MPE controller input: the chain reads all channels as MPE, its own "
                 "modulators run per note. For the rest the chain keeps its MIDI channel."),
    "mpe_input": ("Take MPE: MPE controller input on",
                  "Per-note modulation is on: MPE controller input makes the chain read all channels as MPE."),
    "mpe_synth": ("Take MPE: mark as MPE synth, all channels",
                  "The synth isn't marked as an MPE synth. Only if it takes MPE (a channel per note): the flag "
                  "applies to the engine everywhere, and the chain takes all MIDI channels."),
}


def channel_text(chain):
    chan = getattr(chain, "midi_chan", None)
    if isinstance(chan, int) and 0 <= chan < 16:
        return f"channel {chan + 1}"
    return "its channel"


class MpeInput(QObject):
    changed = Signal()

    def __init__(self, ui, parent=None, interval=500):
        super().__init__(parent)
        self.ui = ui
        self._state = ""
        self._title = ""
        # (the routing changes elsewhere too: the MIDI config, a keygrid coming or going, a ZS3)
        self._timer = QTimer(self, interval=interval)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

    @property
    def chain_manager(self):
        return self.ui.chain_manager

    def chain(self):
        """The chain the screen shown is about (None: not such a screen)"""
        if getattr(self.ui, "current_screen", None) not in CHAIN_SCREENS:
            return None
        return self.chain_manager.get_active_chain()

    @Slot()
    def refresh(self):
        chain = self.chain()
        state = ""
        title = ""
        if chain is not None:
            try:
                state = self.chain_manager.mpe_input_routing(chain) or ""
                title = chain.get_title() if state else ""
            except Exception as e:
                logging.debug(f"MPE input routing: {e}")
                state = ""
        if state != self._state or title != self._title:
            self._state, self._title = state, title
            self.changed.emit()

    @Property(bool, notify=changed)
    def shown(self):
        return self._state != ""

    @Property(str, notify=changed)
    def state(self):
        """"on", "shared", "off" or "" (not shown)"""
        return self._state

    @Property(str, notify=changed)
    def chainTitle(self):
        return self._title

    @Slot()
    def tap(self):
        """The top bar's button: routed only here, or (already) the menu"""
        chain = self.chain()
        if chain is None:
            return
        if self.chain_manager.mpe_input_routing(chain) == "on":
            self.show_menu(chain)
        else:
            self.route_here(chain)

    def route_here(self, chain=None):
        """Route the MPE input devices only to the chain (the active chain); a chain that doesn't take
        MPE gets the offer first"""
        cm = self.chain_manager
        chain = chain or cm.get_active_chain()
        if chain is None:
            return False
        if cm.mpe_input_routing(chain) is None:
            self.ui.show_info("No MPE input device (MPE keygrid)." if not self._devices()
                              else "This chain has no MIDI input.")
            return False
        if cm.mpe_input_mode(chain)["mode"] != "mpe":
            fixes = cm.mpe_input_fixes(chain)
            if fixes:
                self.show_offer(chain, fixes)
                return True
        self._route(chain, "here")
        return True

    def _devices(self):
        import zynautoconnect
        return zynautoconnect.get_mpe_input_zmips()

    def _route(self, chain, how, fixed=False):
        cm = self.chain_manager
        cm.route_mpe_input(chain, how)
        self.refresh()
        if how == "here":
            if fixed or cm.mpe_input_mode(chain)["mode"] == "mpe":
                self.ui.show_info(f"MPE input: {chain.get_title()} only.")
            else:
                self.ui.show_info(f"MPE input: {chain.get_title()} only (plain notes on {channel_text(chain)}).")
        elif how == "all":
            self.ui.show_info("MPE input: all chains.")
        else:
            self.ui.show_info(f"MPE input: not {chain.get_title()}.")

    def show_offer(self, chain, fixes):
        """The chain doesn't take MPE: what would make it, or route as it is"""
        cm = self.chain_manager

        def fix_and_route(fix):
            def run():
                cm.apply_mpe_input_fix(chain, fix)
                # (per-note modulation's expander may start a moment later: it takes MPE then)
                self._route(chain, "here", fixed=True)
            return run

        opts = [(f"Not taking MPE: plays {channel_text(chain)} only", None, None, None)]
        for fix in fixes:
            label, info = FIX_TEXTS[fix]
            opts.append((label, fix_and_route(fix), info, "midi_logo.png"))
        opts.append(("Route it as it is", lambda: self._route(chain, "here"),
                     f"Only the MPE notes on {channel_text(chain)} play this chain (the keygrid's other member "
                     "channels are lost).", None))
        self.ui.show_options(f"{chain.get_title()}: MPE input", opts, 1)

    def show_menu(self, chain=None):
        """Already routed only here: back to all chains, or off for this chain"""
        chain = chain or self.chain_manager.get_active_chain()
        if chain is None:
            return
        self.ui.show_options(f"{chain.get_title()}: MPE input", [
            ("MPE input: this chain only", None, None, None),
            ("Back to all chains", lambda: self._route(chain, "all"),
             "The MPE input devices (MPE keygrid) play every chain again (their default).", None),
            ("Off for this chain", lambda: self._route(chain, "off"),
             "The MPE input devices don't play this chain (nor any other until routed).", None),
        ], 1)
