// The pattern editor's toolbar of every theme (PatternTools.qml, shared): only in the daw layout.
// The keypad layout has none (tk: Tk's pattern editor has the knobs, switches and the menu only;
// classic has its own, +classic/PatternToolbar.qml).
import QtQuick

PatternTools {
    touch: true
    visible: Theme.layoutMode === "daw"
    height: visible ? toolHeight : 0
}
