import QtQuick
import QtQuick.Effects
import ".."

// The selector's info pane: the selected entry's icon above its description (engines: their
// quality stars and complexity gears first)
Panel {
    id: pane
    property string icon
    property string info
    property int quality: -1
    property int complexity: -1

    color: Theme.infoBackground
    cut: Theme.cutLarge

    // Theme.infoBracket: a thin bar down the left, joined to a short one along the top
    Rectangle {
        id: bracketLeft
        visible: Theme.infoBracket.a > 0
        x: 0; y: 0
        width: 3; height: parent.height
        color: Theme.infoBracket
    }
    Rectangle {
        visible: bracketLeft.visible
        x: 0; y: 0
        width: Math.round(parent.width * 0.35); height: 3
        topRightRadius: 1.5; bottomRightRadius: 1.5
        color: Theme.infoBracket
    }

    Image {
        id: infoIcon
        anchors.top: parent.top
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.topMargin: 6
        width: Math.min(parent.width - 12, 160)
        height: source != "" ? width : 0
        fillMode: Image.PreserveAspectFit
        asynchronous: true
        source: pane.icon
        // Icons (white line art) in the theme's text colour
        layer.enabled: Theme.tintIcons
        layer.effect: MultiEffect { colorization: 1.0; colorizationColor: Theme.text }
    }
    Label {
        anchors.top: infoIcon.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.margins: 6
        anchors.leftMargin: bracketLeft.visible ? 12 : 6
        wrapMode: Text.WordWrap
        text: pane.quality < 0 ? pane.info
              : "★".repeat(pane.quality) + "☆".repeat(Math.max(0, 5 - pane.quality)) + "\n"
                + "⚙".repeat(Math.max(0, pane.complexity)) + "\n\n" + pane.info
        color: Theme.valueText
        body: true
        size: Theme.infoTextSize
    }
}
