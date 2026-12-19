"""Keys, knobs and switches on the mixer, as zynthian_gui_mixer (arrow_*, switch_select, switch,
zynpot_cb, cuia_v5_zynpot_switch, back_action): left / right select the previous / next chain, up
/ down nudge its level, SELECT opens its chain control, bold SELECT its options. The mixer's view is
QML (MixerScreen); this is its screen object for ZynUI."""

from zyngui import zynthian_gui_config
from zynqt.hw_input import STEP_ACCEL, STEP_FIXED


class MixerNav:
    name = "mixer"

    def __init__(self, ui):
        self.ui = ui
        self.chain_manager = ui.chain_manager

    def build(self):
        pass

    def hide(self):
        pass

    def back(self):
        """BACK (zynthian_gui_mixer.back_action): the launcher (Tk toggles its launcher mode)"""
        self.ui.show_screen("launcher", history=False)
        return True

    def update_wsleds(self, leds):
        """zynthian_gui_mixer.update_wsleds: in ALT mode CTRL orange; in the launcher F3 (add
        chain) orange too, F1 / F2 (the clipboard) orange when empty, else blinking by what a paste
        would do: green it can, orange the pad is the copy's own, red the pad doesn't take it"""
        if not self.ui.alt_mode:
            return
        wsl = self.ui.keypad_leds
        wsl.set_led(leds[15], wsl.wscolor_active2)
        if self.ui.current_screen == "launcher":
            launcher = self.ui.launcher
            for n, i in enumerate((10, 11)):
                if launcher.clipboard[n] is None:
                    wsl.set_led(leds[i], wsl.wscolor_active2)
                else:
                    can = launcher.can_paste(n)
                    wsl.blink(leds[i], wsl.wscolor_red if can is None
                              else wsl.wscolor_active if can else wsl.wscolor_active2)
            wsl.set_led(leds[12], wsl.wscolor_active2)

    def bar_actions(self):
        """The daw bar's context buttons (docs/qt-daw-actions.md): what the kit reaches with knob
        pushes and bold keys and the strips' touch doesn't: add a chain (knob 3 push), move the
        active one (knob 3 bold), the chain manager (BACK bold; the bar's ← is hidden on the
        mixer, which has no history), the ALSA mixer (the MIX key's bold press)"""
        return [
            {"id": "add", "label": "ADD", "title": "Add chain", "tap": "V5_ZYNPOT_SWITCH 2,S"},
            {"id": "move", "label": "MOVE", "title": "Move chain", "tap": "V5_ZYNPOT_SWITCH 2,B",
             "active": self.chain_manager.get_active_chain() is not None},
            {"id": "chains", "label": "CHAINS", "title": "Chain manager", "tap": "BACK B"},
            {"id": "alsa", "label": "ALSA", "title": "ALSA mixer", "tap": "SCREEN_ALSA_MIXER"},
        ]

    def cuia_back(self, params=None):
        """BACK:B on the mixer: the chain manager (zynthian_gui_mixer.cuia_back)"""
        if params and str(params[0]).upper() == "B":
            self.ui.show_screen("chain_manager")
            return True
        return False

    def _mixer_ctrl(self, chain, symbol):
        if chain is None:
            return None
        if not chain.zynmixer_proc:
            # A modulation chain's strip: level is its amount, mute its hold
            from zynqt.models.mixer import MixerModel
            return MixerModel._controller(chain, symbol)
        return chain.zynmixer_proc.controllers_dict.get(symbol)

    def _toggle(self, symbol):
        """Toggle the active chain's mute or toggle control (zynthian_gui_mixer strip
        toggle_mute / toggle_toggle)"""
        zctrl = self._mixer_ctrl(self.chain_manager.get_active_chain(), symbol)
        if zctrl is not None:
            zctrl.set_value(int(not zctrl.value))

    def switch(self, i, t):
        """The four switches (zynthian_gui_mixer.switch): 0 short the toggle control, 0 bold the
        chain manager, 1 bold the main menu, 2 short mute, 3 the select switch"""
        if i == 0:
            if t == "S":
                self._toggle(zynthian_gui_config.mixer_toggle)
                return True
            if t == "B":
                self.ui.show_screen("chain_manager")
                return True
        elif i == 1:
            if t == "B":
                self.ui.show_screen("main_menu")
                return True
        elif i == 2:
            if t == "S":
                self._toggle("mute")
                return True
        elif i == 3:
            return self.switch_select(t)
        return False

    def switch_select(self, t="S"):
        if t == "S":
            self.ui.chain_control()
        elif t == "B":
            self.item_menu()
        else:
            return False
        return True

    def item_menu(self):
        """Bold select (zynthian_gui_mixer.item_menu): the chain's options (Tk: chain control
        with its chain options subscreen)"""
        self.ui.show_screen("chain_options")

    def cuia_v5_zynpot_switch(self, params):
        """V5 knob pushes: 0 short toggle, 0 bold the chain's mixer controls, 1 short mute, 2 short
        add a chain, 2 bold move it, 3 the select switch"""
        try:
            i, t = int(params[0]), str(params[1]).upper()
        except (TypeError, ValueError, IndexError):
            return False
        if i == 0:
            if t == "S":
                self._toggle(zynthian_gui_config.mixer_toggle)
                return True
            if t == "B":
                self.ui.chain_control()
                self.ui.chain_control_screen.select_mixer_processor()
                return True
        elif i == 1:
            if t == "S":
                self._toggle("mute")
                return True
        elif i == 2:
            if t == "S":
                self.ui.cuia_add_chain()
                return True
            if t == "B":
                self.ui.start_move_chain(stay=True)
                return False   # as Tk: falls through to the defaults (nothing for knob 2)
        elif i == 3:
            self.ui.switch_select(t)
            return True
        return False

    def zynpot_steps(self):
        """The kit's encoders (zynthian_gui_mixer.setup_zynpots): the levels accelerate, the
        select knob (the layout's last) one chain per detent"""
        order = list(zynthian_gui_config.layout.get("ctrl_order", (0, 1, 2, 3)))
        return {i: (STEP_FIXED if n == len(order) - 1 else STEP_ACCEL) for n, i in enumerate(order)}

    def zynpot(self, i, d):
        """Knobs (zynthian_gui_mixer.zynpot_cb): 0 the active chain's level, 1 its balance, 2
        the main level, 3 the chain selection"""
        cm = self.chain_manager
        if i == 0 or i == 1:
            zctrl = self._mixer_ctrl(cm.get_active_chain(), "level" if i == 0 else "balance")
            if zctrl is not None:
                zctrl.nudge(d)
        elif i == 2:
            zctrl = self._mixer_ctrl(cm.get_chain(0), "level")
            if zctrl is not None:
                zctrl.nudge(d)
        elif i == 3:
            cm.next_chain(d)
        return True

    def navigate(self, what):
        cm = self.chain_manager
        if what == "left":
            cm.previous_chain()
        elif what == "right":
            cm.next_chain()
        elif what in ("up", "down"):
            zctrl = self._mixer_ctrl(cm.get_active_chain(), "level")
            if zctrl is not None:
                zctrl.nudge(1 if what == "up" else -1)
        elif what == "select":
            self.ui.chain_control()
        elif what == "select_bold":
            self.item_menu()

    def zynpot_abs(self, i, val):
        """ZYNPOT_ABS (zynthian_gui_mixer.zynpot_abs): 0 the active chain's level, 1 its balance,
        2 the main level, 3 the main balance"""
        cm = self.chain_manager
        chain = cm.get_active_chain() if i < 2 else cm.get_chain(0)
        if chain is not None and i == 0 and chain.is_modulation():
            chain.modulation_proc.controllers_dict["amount"].set_value(val)
            return True
        if chain is None or not chain.zynmixer_proc:
            return True
        ctrls = chain.zynmixer_proc.controllers_dict
        if i in (0, 2):
            ctrls["level"].set_value(val)
        elif i in (1, 3):
            ctrls["balance"].set_value(val * 2 - 1)
        return True
