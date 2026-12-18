// A button of the layouts' bars (LayoutDaw.qml): the theme's keypad plate (KeyPlate.qml) with a
// label or a ForkAwesome glyph. key: the V5 keypad key it stands for (Keypad.qml's index, -1:
// none): its fill (Theme.keyGroupFills, keyFills; fillKey: another key's) and, where the theme
// colours labels with the keypad's LEDs (Theme.barLedLabels), its LED colour (zyn.keypadLeds:
// transport states, ALT, BACK's red).
// lit: the button's state is on (the panel shown, ALT, recording, playing). Themes may override
// this file (+<theme>/BarButton.qml).
import QtQuick

Item {
    id: b

    property int key: -1
    // the key whose fill the plate takes (default: key's); buttons without a LED of their own
    property int fillKey: key
    property string label: ""
    property string glyph: ""
    property bool lit: false
    property bool active: true
    // a plain grey plate (no key colour, no LED), e.g. the daw bar's ← without history
    property bool neutral: false
    // the glyph's size, a part of the height (the top bar's view button: larger)
    property real glyphScale: 0.38
    // held down (actions that act while held: zyn.barActions.pressed)
    readonly property bool down: tap.pressed
    signal tapped
    signal held

    readonly property color fill: b.neutral ? Theme.keyBackground
                                  : Theme.keyGroupFills[b.fillKey] !== undefined ? Theme.keyGroupFills[b.fillKey]
                                  : b.fillKey === 12 ? Theme.keyBack
                                  : (Theme.keyFills.length ? Theme.keyFills[Math.max(0, b.fillKey) % Theme.keyFills.length]
                                                           : Theme.keyBackground)
    readonly property color ledColor: b.key >= 0 && !b.neutral ? (zyn.keypadLeds.colors[b.key] || Theme.keyText) : Theme.keyText
    readonly property color labelColor: b.neutral ? Theme.keyText
                                        : Theme.keyFilled ? Theme.keyFilledText
                                        : !Theme.barLedLabels ? Theme.keyText
                                        : b.lit && b.key < 0 ? Theme.barLit
                                        : b.lit && !(zyn.keypadLeds.lit || [])[b.key] ? Theme.barLit
                                        : b.ledColor

    opacity: b.active ? 1 : 0.35

    KeyPlate {
        anchors.fill: parent
        minSide: Math.min(b.width, b.height)
        fill: b.lit && Theme.keyFilled ? Qt.lighter(b.fill, 1.3) : b.fill
        pressed: tap.pressed
    }

    // Lit, where the label doesn't show it: a strip along the bottom
    Rectangle {
        visible: b.lit && (!Theme.barLedLabels || Theme.keyFilled)
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Math.round(b.height * 0.1)
        width: Math.round(b.width * 0.5)
        height: Math.max(3, Math.round(b.height * 0.06))
        radius: height / 2
        color: Theme.keyFilled ? Theme.keyFilledText : (b.key >= 0 && (zyn.keypadLeds.lit || [])[b.key] ? b.ledColor : Theme.barLit)
    }

    Text {
        anchors.centerIn: parent
        width: parent.width - 6
        height: parent.height - Math.round(parent.height * 0.25)
        fontSizeMode: Text.Fit
        minimumPixelSize: 6
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        text: b.glyph || (Theme.caps ? b.label.toUpperCase() : b.label)
        color: b.labelColor
        font.family: b.glyph ? "forkawesome" : Theme.fontFamily
        font.pixelSize: Math.round(b.height * (b.glyph ? b.glyphScale : (b.label.indexOf("\n") >= 0 ? 0.24 : 0.3)))
        lineHeight: 0.95
    }

    TapHandler {
        id: tap
        enabled: b.active
        gesturePolicy: TapHandler.ReleaseWithinBounds
        longPressThreshold: 0.8
        onTapped: b.tapped()
        onLongPressed: b.held()
    }
}
