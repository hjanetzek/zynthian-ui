// classic: the pattern editor's toolbar in both layouts (PatternTools.qml, shared): the keypad
// layout with play, record and the menu as before, the daw layout as every theme's.
import QtQuick
import ".."

PatternTools {
    touch: Theme.layoutMode === "daw"
}
