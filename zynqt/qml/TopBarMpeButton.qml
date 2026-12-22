// The top bar's "MPE input here", for every theme's TopBar (shared; a theme places it): on the
// screens about a chain (chain control, chain options, the chain manager, the mixer: the active
// chain) with an MPE input device (the MPE keygrid), zyn.mpeInput (zynqt/mpe_input.py,
// docs/modulation.md "MPE input here"). "MPE" filled: the devices play only this chain; outlined
// with a "+": this chain and others (the default: all chains); dimmed and struck out: not this
// chain. A tap routes the device to this chain only (already: a menu, back to all chains or off
// here); with several MPE devices (inputs marked "MPE device") "MPE▾" and a tap lists them, the one
// picked plays this chain only. Hidden: no width, the title keeps its room.
import QtQuick

Item {
    id: mb

    // the height of the bar's title area (the plate is centred in it)
    property real areaHeight: height
    readonly property var model: zyn.mpeInput
    readonly property bool shown: !!model && model.shown
    readonly property string routing: shown ? model.state : ""
    readonly property bool on: routing === "on"
    readonly property bool off: routing === "off"
    readonly property bool several: shown && model.deviceCount > 1

    objectName: "topBarMpeInput"
    width: shown ? Math.max(Theme.fingerMinPx, Math.round(areaHeight * 1.7)) : 0
    visible: shown

    Rectangle {
        id: plate
        anchors.centerIn: parent
        width: parent.width
        height: Math.round(mb.areaHeight * 0.78)
        radius: Math.round(height / 2)
        color: mb.on ? Theme.barLit : "transparent"
        border.width: mb.on ? 0 : Math.max(1, Math.round(height * 0.08))
        border.color: mb.off ? Theme.disabled : Theme.barLit
        opacity: tap.pressed ? 0.6 : 1

        Text {
            anchors.centerIn: parent
            width: parent.width - 4
            horizontalAlignment: Text.AlignHCenter
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: 6
            text: (mb.routing === "shared" ? "MPE+" : "MPE") + (mb.several ? "\u25be" : "")
            color: mb.on ? Theme.background : mb.off ? Theme.disabled : Theme.barLit
            font.family: Theme.fontFamily
            font.bold: mb.on
            font.strikeout: mb.off
            font.pixelSize: Math.round(plate.height * 0.5)
        }
    }

    TapHandler {
        id: tap
        enabled: mb.shown
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: zyn.mpeInput.tap()
    }
}
