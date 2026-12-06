import QtQuick
import QtQuick.Effects
import ".."

// slate: classic's tile of the main menu / add chain grid (+classic/GridTile.qml: icon above,
// title below, a full 4x4 grid with placeholder cells) as an Electra menu button: a dark card
// without outline, the title in small caps, the selected one a pad that is on (the selection
// colour); placeholders empty slots (the ground, a 1 px outline); disabled ones their content in
// g4 on the unchanged card.
Item {
    id: tile

    property int tileIndex
    property string tileTitle
    property string tileIcon
    property bool enabledEntry: true
    property bool placeholder: false
    property bool selected: false
    property real spacing: 0     // the gap right and below (themes with gridSpacing)
    signal activated(string t)

    Panel {
        anchors.fill: parent
        anchors.margins: Theme.tileMargin
        visible: tile.placeholder
        // an empty slot: the ground with a 1 px outline
        color: Theme.g0
        borderColor: Theme.g3
        borderWidth: 1
        cut: Theme.cutLarge
    }
    Panel {
        anchors.fill: parent
        anchors.margins: Theme.tileMargin
        visible: !tile.placeholder
        color: tile.selected ? Theme.select : Theme.panel
        // no outline: the selection is the fill
        borderWidth: 0
        cut: Theme.cutLarge

        Image {
            id: icon
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: parent.top
            anchors.topMargin: 8
            // half the tile, but room for two title lines below it in low tiles
            width: Math.max(Math.min(parent.width, parent.height) * 0.3,
                            Math.min(Math.min(parent.width, parent.height) * 0.5,
                                     parent.height - 16 - 2.4 * Math.round(18 * Theme.fontScale)))
            height: width
            fillMode: Image.PreserveAspectFit
            source: tile.tileIcon
            sourceSize.width: width
            sourceSize.height: height
            asynchronous: true
            layer.enabled: Theme.tintIcons
            layer.effect: MultiEffect {
                colorization: 1.0
                colorizationColor: !tile.enabledEntry ? Theme.g4 : tile.selected ? Theme.selectText : Theme.text
            }
        }
        Label {
            anchors.top: icon.bottom
            anchors.bottom: parent.bottom
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.margins: 4
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.WordWrap
            // two-line titles in low tiles (4 rows at 480 px) shrink instead of running into
            // the next row
            fontSizeMode: Text.Fit
            minimumPixelSize: 9
            // Tk's titles break lines for its icon-beside-text tiles; here, below the icon, a
            // line with only a "+" ("MIDI\n+\nAudio") joins its neighbours: "MIDI+Audio"
            text: tile.tileTitle.replace(/\n\+\n/g, "+")
            color: !tile.enabledEntry ? Theme.g4 : tile.selected ? Theme.selectText : Theme.text
            size: Math.max(12, Math.round(Theme.tkFontSize * 1.15))
            title: true
        }
        TapHandler {
            id: tap
            onTapped: tile.activated("S")
            onLongPressed: tile.activated("B")
        }
    }
}
