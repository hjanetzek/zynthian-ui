import QtQuick

// The frame around the screens in themes with Theme.elbow (+enterprise/Elbow.qml draws it):
// nothing elsewhere. Main.qml places it and makes room for it from the tokens; the properties are
// the ones Main.qml sets.
Item {
    property color color: Theme.elbowColor
    property real arm: 180
    property real thickness: Theme.elbowBar
    property real barWidth: thickness * 1.6
    property bool learning: false
    property string number: ""
    property bool touchColumn: false
    property string currentKey: ""
    signal keyTapped(string cuia)
}
