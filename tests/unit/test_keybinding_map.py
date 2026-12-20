"""zynthian_gui_keybinding.set_html_map(): an entry of modifiers only (no key) has no binding; it
reused the key of the previous entry (or raised NameError, caught, for the first)."""

from zyngui import zynthian_gui_keybinding as kb


def test_modifiers_only_entry_binds_nothing():
    saved = kb.binding_map
    kb.set_html_map({"KeyA": "FIRST", "ctrl": "MODIFIER_ONLY"})
    try:
        assert kb.binding_map == {f"{kb.html2tk['KeyA']},0": "FIRST"}
    finally:
        kb.binding_map = saved
