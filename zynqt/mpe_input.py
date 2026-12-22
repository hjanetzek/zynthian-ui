"""MPE input here (docs/modulation.md "MPE input here"): the top bar's button that routes the MPE
devices (the MIDI inputs marked "MPE device", the ease-mpe keygrid by default:
zynautoconnect.get_mpe_input_zmips) to the chain the screen is about, so their member channels reach
one chain, not every chain (an MPE device's MULTI default).

With one MPE device the button routes it; with several a tap lists them: the one picked plays this
chain only (and no other MPE device plays it), so each MPE chain can have its own device at the same
time.

The chain: the active chain, on the screens about a chain (chain control, chain options, the chain
manager: its selected chain, the mixer: its selected strip; all of them select by the active
chain). Shown only there, with an MPE input device and for a chain with MIDI input (not Main, not
an audio chain).

States (chain_manager.mpe_input_routing, per device: mpe_input_devices; the button's: "on" if a device
plays only this chain, else "shared" if one plays it and others, else "off"): "on" (routed only to
this chain), "shared" (to this chain and others, e.g. the default: all chains), "off" (not to this
chain). A tap routes the device to this chain only; on a chain that doesn't take MPE (mpe_input_mode "channel") it first offers what
would make it take MPE (chain_manager.mpe_input_fixes). A tap when already "on" gives a small menu:
back to all chains, or off for this chain. Also in chain options ("MPE input -> this chain") and as
the CUIA MPE_INPUT_HERE."""

import logging

from PySide6.QtCore import QObject, QTimer, Property, Signal, Slot


# The screens about a chain (their chain: the active chain)
CHAIN_SCREENS = ("chain_control", "chain_options", "chain_manager", "mixer")

ROUTING_TEXTS = {"on": "this chain only", "shared": "this chain and others", "off": "not this chain"}
ROUTING_MARKS = {"on": "\u2612", "shared": "\u25e9", "off": "\u2610"}


def button_routing(devices):
    """The button's state for the devices' routings (chain_manager.mpe_input_devices): "" without"""
    routings = [d["routing"] for d in devices]
    for state in ("on", "shared", "off"):
        if state in routings:
            return state
    return ""

FIX_TEXTS = {
    "per_note": ("Take MPE: per-note modulation, MPE controller input",
                 "Per-note modulation with MPE controller input: the chain reads all channels as MPE, its own "
                 "modulators run per note. For the rest the chain keeps its MIDI channel."),
    "mpe_input": ("Take MPE: MPE controller input on",
                  "Per-note modulation is on: MPE controller input makes the chain read all channels as MPE."),
    "mpe_synth": ("Take MPE: mark as MPE synth",
                  "The synth isn't marked as an MPE synth. Only if it takes MPE (a channel per note): the flag "
                  "applies to the engine everywhere. The chain keeps its MIDI channel for other inputs."),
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
        self._devices = []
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

    def devices(self, chain=None):
        """The MPE devices and their routing to the chain (chain_manager.mpe_input_devices), [] without"""
        chain = chain or self.chain()
        if chain is None:
            return []
        try:
            return self.chain_manager.mpe_input_devices(chain)
        except Exception as e:
            logging.debug(f"MPE input routing: {e}")
            return []

    @Slot()
    def refresh(self):
        devices = self.devices()
        state = button_routing(devices)
        chain = self.chain()
        title = chain.get_title() if state and chain is not None else ""
        if state != self._state or title != self._title or devices != self._devices:
            self._state, self._title, self._devices = state, title, devices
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

    @Property(int, notify=changed)
    def deviceCount(self):
        """The MPE devices there (more than one: a tap lists them)"""
        return len(self._devices)

    @Property(str, notify=changed)
    def deviceName(self):
        """The MPE device that plays only this chain ("" none, or with one device)"""
        if len(self._devices) < 2:
            return ""
        return next((d["name"] for d in self._devices if d["routing"] == "on"), "")

    @Slot()
    def tap(self, chain=None):
        """The top bar's button: one MPE device, routed only here, or (already) the menu; several: the list"""
        chain = chain or self.chain()
        if chain is None:
            return
        devices = self.devices(chain)
        if len(devices) > 1:
            self.show_devices(chain, devices)
        elif devices and devices[0]["routing"] == "on":
            self.show_menu(chain)
        else:
            self.route_here(chain)

    def route_here(self, chain=None, zmip=None):
        """Route an MPE device (zmip; None: the only one, or the list when there are several) only to the
        chain (the active chain); a chain that doesn't take MPE gets the offer first"""
        cm = self.chain_manager
        chain = chain or cm.get_active_chain()
        if chain is None:
            return False
        devices = self.devices(chain)
        if not devices:
            self.ui.show_info("No MPE input device (mark one \"MPE device\" in the MIDI input options)."
                              if not self._device_zmips() else "This chain has no MIDI input.")
            return False
        if zmip is None and len(devices) > 1:
            self.show_devices(chain, devices)
            return True
        zmips = [zmip] if zmip is not None else [d["zmip"] for d in devices]
        if zmip is not None and zmip not in [d["zmip"] for d in devices]:
            self.ui.show_info("This MPE device isn't there.")
            return False
        if cm.mpe_input_mode(chain)["mode"] != "mpe":
            fixes = cm.mpe_input_fixes(chain)
            if fixes:
                self.show_offer(chain, fixes, zmips)
                return True
        self._route(chain, "only", zmips=zmips)
        return True

    def _device_zmips(self):
        import zynautoconnect
        return zynautoconnect.get_mpe_input_zmips()

    def _device_names(self, zmips):
        import zynautoconnect
        return ", ".join(zynautoconnect.get_mpe_device_name(z) for z in zmips or ())

    def _route(self, chain, how, fixed=False, zmips=None):
        cm = self.chain_manager
        cm.route_mpe_input(chain, how, zmips)
        self.refresh()
        several = len(self._device_zmips()) > 1
        who = f"{self._device_names(zmips)}: " if several and zmips else "MPE input: "
        if how in ("here", "only"):
            if fixed or cm.mpe_input_mode(chain)["mode"] == "mpe":
                self.ui.show_info(f"{who}{chain.get_title()} only.")
            else:
                self.ui.show_info(f"{who}{chain.get_title()} only (plain notes on {channel_text(chain)}).")
        elif how == "all":
            self.ui.show_info(f"{who}all chains.")
        else:
            self.ui.show_info(f"{who}not {chain.get_title()}.")

    def show_devices(self, chain, devices=None):
        """Several MPE devices: which one plays this chain (only this chain, and no other MPE device plays it);
        the one that already does: its menu"""
        devices = devices if devices is not None else self.devices(chain)

        def pick(device):
            def run():
                if device["routing"] == "on":
                    self.show_menu(chain, [device["zmip"]])
                else:
                    self.route_here(chain, device["zmip"])
            return run

        opts = [("MPE device for this chain", None, None, None)]
        for d in devices:
            opts.append((f"{ROUTING_MARKS[d['routing']]} {d['name']} ({ROUTING_TEXTS[d['routing']]})", pick(d),
                         f"{d['name']} plays only {chain.get_title()}, and no other MPE device plays it. "
                         "Already so: back to all chains, or off for this chain.", "midi_logo.png"))
        opts.append(("All MPE devices: all chains", lambda: self._route(chain, "all"),
                     "Every MPE device plays every chain again (their default).", None))
        selected = next((i + 1 for i, d in enumerate(devices) if d["routing"] == "on"), 1)
        self.ui.show_options(f"{chain.get_title()}: MPE input", opts, selected)

    def show_offer(self, chain, fixes, zmips=None):
        """The chain doesn't take MPE: what would make it, or route as it is"""
        cm = self.chain_manager

        def fix_and_route(fix):
            def run():
                cm.apply_mpe_input_fix(chain, fix)
                # (per-note modulation's expander may start a moment later: it takes MPE then)
                self._route(chain, "only", fixed=True, zmips=zmips)
            return run

        opts = [(f"Not taking MPE: plays {channel_text(chain)} only", None, None, None)]
        for fix in fixes:
            label, info = FIX_TEXTS[fix]
            opts.append((label, fix_and_route(fix), info, "midi_logo.png"))
        opts.append(("Route it as it is", lambda: self._route(chain, "only", zmips=zmips),
                     f"Only the MPE notes on {channel_text(chain)} play this chain (the device's other member "
                     "channels are lost).", None))
        self.ui.show_options(f"{chain.get_title()}: MPE input", opts, 1)

    def show_menu(self, chain=None, zmips=None):
        """Already routed only here (zmips: these MPE devices, None: all): back to all chains, or off for this
        chain"""
        chain = chain or self.chain_manager.get_active_chain()
        if chain is None:
            return
        names = self._device_names(zmips if zmips is not None else self._device_zmips())
        self.ui.show_options(f"{chain.get_title()}: MPE input", [
            (f"{names}: this chain only", None, None, None),
            ("Back to all chains", lambda: self._route(chain, "all", zmips=zmips),
             f"Every chain gets {names} again (the default).", None),
            ("Off for this chain", lambda: self._route(chain, "off", zmips=zmips),
             f"This chain doesn't get {names} (nor does any other chain until routed).", None),
        ], 1)
