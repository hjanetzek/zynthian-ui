import QtQuick
import ".."

// slate: tk's top bar (TopBar.qml: its places, content and touch) as the Electra's page bar:
// a dark strip with rounded ends under the title and the status, the title in bold caps, the
// main meters as slim rounded bars in the Electra's green / orange / red. Kept in step with tk's
// TopBar.qml for behaviour.
Rectangle {
    id: root

    property string title: ""
    property real barStart: 0
    property color frameColor: "transparent"   // the frame's colour (themes with the elbow)
    property bool frameLearning: false         // MIDI learn: the frame pulses
    signal statusTapped

    readonly property var status: zyn.status
    readonly property var mainLevels: mainMeters.levels
    // What the bar shows and the title's touch are shared by all themes (TopBarState,
    // TopBarTitleTouch): this file only places and styles them
    readonly property TopBarState barState: TopBarState { title: root.title }
    readonly property bool onMixer: barState.onMixer
    readonly property real statusWidth: Math.round(0.27 * width)
    readonly property int statusFontPt: Math.floor(0.25 * height)

    color: Theme.background
    readonly property int inset: Math.max(1, Math.round(height * 0.08))
    readonly property int endPad: Math.round((height - 2 * inset) / 2)

    // The page bar's strip
    Rectangle {
        x: 2
        y: root.inset
        width: parent.width - 4
        height: parent.height - 2 * root.inset
        radius: height / 2
        color: Theme.panel
    }

    // The pattern editor's edit modes (set_edit_mode): their title inverted (color_header_bg on
    // color_panel_tx)
    readonly property bool inverted: barState.inverted && Theme.titleInverted
    Rectangle {
        anchors.left: viewButton.right
        anchors.right: loadingIndicator.left
        anchors.rightMargin: Math.floor(0.36 * root.height)   // Tk's title canvas
        height: parent.height
        visible: root.inverted
        color: Theme.text
    }

    // The screen's view button (shared; none: no width), in the strip's rounded end
    TopBarViewButton {
        id: viewButton
        anchors.left: parent.left
        anchors.leftMargin: shown ? 2 + root.inset : 0
        anchors.top: parent.top
        anchors.topMargin: root.inset
        anchors.bottom: parent.bottom
        anchors.bottomMargin: root.inset
    }

    ScrollingTitle {
        objectName: "topBarTitle"
        anchors.left: viewButton.right
        anchors.leftMargin: viewButton.shown ? Math.round(root.endPad / 2) : root.endPad
        anchors.right: loadingIndicator.left
        // Tk's title canvas ends status_lpad (0.36 of the top bar's height) before the status area
        anchors.rightMargin: Math.floor(0.36 * root.height)
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        text: root.barState.text
        color: root.inverted ? Theme.background : Theme.text
        size: Theme.titleSize
    }

    // Title: tap the root (mixer <-> launcher), bold / long press the main menu (shared)
    TopBarTitleTouch {
        anchors.left: viewButton.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.right: loadingIndicator.left
    }

    // What engines still load after they started (shared): left of the MPE button, the title gives way
    TopBarLoading {
        id: loadingIndicator
        anchors.right: mpeButton.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        maxWidth: Math.round(0.3 * root.width)
    }

    // MPE input here (shared, zyn.mpeInput): the MPE keygrid to this chain only; none: no width
    TopBarMpeButton {
        id: mpeButton
        anchors.right: statusArea.left
        anchors.rightMargin: shown ? Math.round(0.15 * root.height) : 0
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.topMargin: root.inset
        anchors.bottomMargin: root.inset
    }

    // Tempo on the mixer: beat | bpb/4 and the bpm, right-aligned left of the status area
    Text {
        visible: root.barState.tempoShown
        anchors.right: parent.right
        anchors.rightMargin: Math.round(0.065 * root.width) + root.endPad
        y: root.inset
        z: 2
        text: root.barState.tempoText
        color: Theme.text
        font.family: Theme.textFamily
        font.pixelSize: Theme.tkPx(root.statusFontPt)
    }

    Item {
        id: statusArea
        anchors.right: parent.right
        anchors.rightMargin: root.endPad
        anchors.top: parent.top
        anchors.topMargin: root.inset
        anchors.bottom: parent.bottom
        anchors.bottomMargin: root.inset
        width: root.statusWidth - root.endPad
        z: 1

        // Main meters (init_dpmeter): two horizontal zynthian_gui_dpm along the top, H/4 - 2 high,
        // the status width - 2 rows - 1 wide: the tri-colour scale covered by #222222 above the
        // level, the -10 dB line, the peak hold. Tk's mixer shows the tempo there instead.
        Repeater {
            model: 2
            Item {
                id: dpm
                required property int index
                readonly property int rh: Math.max(2, Math.floor(root.height / 4))
                readonly property real level: root.mainLevels[index] || 0
                readonly property real hold: root.mainLevels[2 + index] || 0
                visible: !root.onMixer
                x: 0
                y: Math.round(root.inset / 2) + index * (height + 2)
                width: Math.floor(root.statusWidth) - 2 * rh - 1
                height: Math.floor(root.height / 4 - 2)
                clip: true
                // get_bg: dark to light green to 73 %, to yellow at 80 %, yellow to 90 %, to red at 97 %
                Rectangle {
                    width: dpm.height
                    height: dpm.width
                    anchors.centerIn: parent
                    rotation: -90
                    gradient: Gradient {
                        GradientStop { position: 0.0; color: Theme.meterLow }
                        GradientStop { position: 0.73; color: Theme.meterLow }
                        GradientStop { position: 0.80; color: Theme.meterMid }
                        GradientStop { position: 0.90; color: Theme.meterMid }
                        GradientStop { position: 0.97; color: Theme.meterHigh }
                        GradientStop { position: 1.0; color: Theme.meterHigh }
                    }
                }
                Rectangle {   // the overlay above the level
                    x: Math.floor(dpm.width * dpm.level)
                    width: dpm.width - x
                    height: dpm.height
                    color: Theme.e1Grey
                }
                Rectangle {   // peak hold (2 px; no hairlines: no -10 dB line)
                    visible: dpm.hold > 0
                    x: Math.floor(dpm.width * dpm.hold) - 1
                    width: 2
                    height: dpm.height
                    color: dpm.hold >= 0.94 ? Theme.meterHigh : (dpm.hold >= 0.8 ? Theme.meterMid : Theme.meterLow)
                }
            }
        }
        // The main meters run on every screen (Tk refreshes the status on all of them)
        Binding { target: mainMeters; property: "active"; value: true }
        // Heart: CPU load colour, warning sign on xruns, undervoltage, overtemperature
        Text {
            anchors.right: parent.right
            anchors.rightMargin: 2
            y: 0
            font.family: "forkawesome"
            font.pixelSize: Math.floor(0.36 * root.height)
            text: root.status.xrun || root.status.undervoltage || root.status.overtemp ? "" : ""
            color: root.status.xrun || root.status.undervoltage || root.status.overtemp ? Theme.warning
                 : ((root.status.cpuLoad || 0) < 50 ? Theme.meterLow : (root.status.cpuLoad || 0) < 80 ? Theme.meterMid : Theme.meterHigh)
        }
        // Flags: audio recorder, audio / MIDI player, MIDI recorder, sequencer
        Row {
            x: 0
            y: Math.round(root.height * 0.45)
            spacing: 6
            Repeater {
                model: [
                    { on: !!root.status.audioRecorder, glyph: "", color: Theme.flagRecord },
                    { on: !!root.status.audioPlayer, glyph: "", color: Theme.flagPlay },
                    { on: !!root.status.midiRecorder, glyph: "", color: Theme.flagRecord },
                    { on: !!root.status.midiPlayer, glyph: "", color: Theme.flagMidi },
                    { on: !!root.status.seqRecord, glyph: "", color: Theme.flagSeq },
                    { on: !!root.status.seqPlay, glyph: "", color: Theme.flagSeq }
                ]
                Text {
                    required property var modelData
                    visible: modelData.on
                    text: modelData.glyph
                    color: modelData.color
                    font.family: "forkawesome"
                    font.pixelSize: Math.floor(0.36 * root.height)
                }
            }
        }
        Text {
            visible: !!root.status.midi
            anchors.right: parent.right
            anchors.rightMargin: 2
            anchors.bottom: parent.bottom
            text: "m"
            color: Theme.midiActivity
            font.family: Theme.textFamily
            font.pixelSize: Theme.tkPx(root.statusFontPt)
            font.underline: !!root.status.midiClock
        }

        TapHandler {
            onTapped: root.statusTapped()
            onLongPressed: zyn.cuia("all_sounds_off", [])
        }
    }
}
