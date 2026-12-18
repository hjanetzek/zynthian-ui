// Top bar: the screen's view button (TopBarViewButton: daw layout), screen title, status (xrun, CPU load, MIDI, recorder) and the main mixbus meters
import QtQuick
import ".."

Rectangle {
    id: root

    property string title
    property real barStart: 0   // enterprise: where the segments start (after the elbow's arm)
    property color frameColor: Theme.elbowColor   // the frame's colour now: the first segment's
    property bool frameLearning: false            // MIDI learn: the first segment pulses with the frame
    // Enterprise: title and status above the segment bar
    readonly property real _shift: Theme.elbow ? -Theme.elbowBar / 2 : 0

    signal statusTapped

    readonly property var status: zyn.status
    readonly property var mainLevels: mainMeters.levels
    // What the bar shows and the title's touch are tk's (shared: TopBarState, TopBarTitleTouch);
    // this file only places and styles them
    readonly property TopBarState barState: TopBarState { title: root.title }

    color: Theme.background

    // Decoration along the bottom edge (galactica: a rule; +<theme>/TopBarRule.qml)
    TopBarRule {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
    }

    // Title: tap the root (on the mixer and launcher: switch between them), bold / long press the
    // main menu, as tk
    TopBarTitleTouch {
        id: titleArea
        anchors.left: viewButton.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.right: statusRow.left
        z: 1
    }

    // Enterprise: segments continuing the elbow's arm, the last one with a rounded end. With
    // Theme.barStatus they carry status, LCARS-style, at no extra height: the long one in the
    // frame's colour with the tempo, MIDI activity (lit on MIDI), the CPU load (dim; lit at
    // 80 %, coral on xruns, overtemperature, undervoltage), recording (the end cap lit while the
    // audio / MIDI recorder or the sequencer records)
    Row {
        id: segments
        visible: Theme.elbow
        anchors.left: parent.left
        anchors.leftMargin: root.barStart
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Theme.elbowBar
        spacing: 5
        readonly property var c: Theme.barColors.length ? Theme.barColors : ["transparent"]
        readonly property var st: root.status
        readonly property bool status: Theme.barStatus
        readonly property real cpuWidth: status ? 44 : 34
        readonly property bool recording: !!st.audioRecorder || !!st.midiRecorder || !!st.seqRecord
        readonly property int cpuState: {
            if (st.xrunLevel === 2 || st.overtemp || st.undervoltage) return 2
            return st.xrunLevel === 1 || (st.cpuLoad || 0) > 80 ? 1 : 0
        }
        Rectangle {
            id: firstSegment
            width: parent.width - 3 * parent.spacing - 70 - segments.cpuWidth - 56; height: parent.height
            color: segments.status ? root.frameColor : parent.c[0 % parent.c.length]
            // the same pulse as the elbow's (+enterprise/Elbow.qml), started by the same change
            SequentialAnimation on opacity {
                running: segments.status && root.frameLearning && Theme.animate && root.visible
                loops: Animation.Infinite
                onRunningChanged: if (!running) firstSegment.opacity = 1
                OpacityAnimator { from: 1; to: 0.55; duration: 500; easing.type: Easing.InOutSine }
                OpacityAnimator { from: 0.55; to: 1; duration: 500; easing.type: Easing.InOutSine }
            }
            SegmentText {
                anchors.right: parent.right
                visible: segments.status
                text: (segments.st.tempo || 0).toFixed(1) + " BPM  " + segments.st.beat + "|" + segments.st.bpb + "/4"
            }
        }
        Rectangle {
            width: 70; height: parent.height
            color: parent.c[1 % parent.c.length]
            opacity: !segments.status || segments.st.midi ? 1 : 0.4
            SegmentText { anchors.right: parent.right; visible: segments.status; text: segments.st.midiClock ? "MIDI CLK" : "MIDI" }
        }
        Rectangle {
            width: segments.cpuWidth; height: parent.height
            color: segments.status && segments.cpuState === 2 ? Theme.alert : parent.c[2 % parent.c.length]
            opacity: !segments.status || segments.cpuState > 0 ? 1 : 0.55
            Behavior on color { enabled: Theme.animate; ColorAnimation { duration: Theme.motionMs } }
            SegmentText { anchors.right: parent.right; visible: segments.status; text: (segments.st.cpuLoad || 0) + "%" }
        }
        Item {
            width: 56; height: parent.height
            clip: true
            opacity: !segments.status || segments.recording ? 1 : 0.3
            Rectangle {   // rounded on the right only
                x: -parent.height; width: parent.width + parent.height; height: parent.height
                radius: parent.height / 2
                color: parent.parent.c[3 % parent.parent.c.length]
            }
            SegmentText {
                anchors.right: parent.right; anchors.rightMargin: parent.height / 2
                visible: segments.status && segments.recording; text: "REC"
            }
        }
    }

    // The screen's view button (shared; none: no width): in the title's place above the segments
    TopBarViewButton {
        id: viewButton
        anchors.left: parent.left
        anchors.leftMargin: shown ? 4 : 0
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.elbow ? Theme.elbowBar : 0
        z: 1
    }

    // The pattern editor's edit modes: their title inverted
    Rectangle {
        anchors.left: viewButton.right
        anchors.right: statusRow.left
        anchors.rightMargin: 6
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.elbow ? Theme.elbowBar : 0
        visible: root.barState.inverted && Theme.titleInverted
        color: Theme.text
    }

    ScrollingTitle {
        objectName: "topBarTitle"
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        verticalOffset: root._shift
        anchors.left: viewButton.right
        anchors.leftMargin: 8
        anchors.right: statusRow.left
        anchors.rightMargin: 10   // clear of the tempo at the status area's left edge
        text: root.barState.text
        color: root.barState.inverted && Theme.titleInverted ? Theme.background : Theme.text
        size: Theme.titleSize
    }

    // Status area as the Tk UI's: top row the main meters, the mute flag and the heart (its
    // colour the CPU load; a warning sign on xruns, undervoltage, overtemperature; an arrow
    // when updates are available); bottom row the recorder / player / sequencer flags in fixed
    // slots (record \uf111, play \uf04b: audio, MIDI file, sequencer), battery, CPU and MIDI
    // activity ("m", underlined with MIDI clock). Nothing moves when flags come and go.
    Item {
        id: statusRow

        readonly property string iconFont: "forkawesome"
        readonly property var st: root.status

        anchors.right: parent.right
        anchors.rightMargin: 6
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.bottomMargin: Theme.elbow ? Theme.elbowBar : 0
        width: 300

        // Tap: docks / undocks the keypad; long press: all sounds off (as tk)
        TapHandler {
            onTapped: root.statusTapped()
            onLongPressed: zyn.cuia("all_sounds_off", [])
        }

        // Tempo on the mixer and launcher (beat | bpb/4 and the bpm) in place of the meters (as tk:
        // the mixer shows the main strip's); with Theme.barStatus the long segment shows it
        Label {
            visible: root.barState.tempoShown && !Theme.barStatus
            x: 0
            y: 1
            width: parent.width - 52
            elide: Text.ElideRight
            text: root.barState.tempoText
            color: Theme.textOff
            body: true
            size: 16
        }
        // Main mixbus meters
        Column {
            visible: !root.barState.tempoShown || Theme.barStatus
            x: 0
            y: 6
            width: parent.width - 52
            spacing: 3
            Repeater {
                model: 2
                Rectangle {
                    required property int index
                    width: parent.width
                    height: 7
                    color: Theme.panel
                    Rectangle {
                        height: parent.height
                        width: parent.width * (root.mainLevels[parent.index] || 0)
                        color: (root.mainLevels[parent.index] || 0) > 0.94 ? Theme.meterHigh : Theme.meterLow
                    }
                }
            }
        }
        Text {
            id: muteFlag
            anchors.right: heart.left
            anchors.rightMargin: 4
            y: 1
            visible: !!statusRow.st.mainMute
            text: "\uf32f"
            font.family: statusRow.iconFont
            font.pixelSize: 20
            color: Theme.alert
        }
        Text {
            id: heart
            anchors.right: parent.right
            y: 1
            font.family: statusRow.iconFont
            font.pixelSize: 22
            text: {
                const s = statusRow.st
                if (s.xrunLevel > 0) return "\uf071"
                if (s.undervoltage) return "\uf0e7"
                if (s.overtemp) return "\uf769"
                return s.updateAvailable ? "\u21bb" : "\u2665"
            }
            color: {
                const s = statusRow.st
                if (s.xrunLevel === 2 || s.overtemp) return Theme.alert
                if (s.xrunLevel === 1) return Theme.warning
                if (s.undervoltage) return Theme.alert
                const load = Math.max(0, Math.min(100, s.cpuLoad || 0))
                // The theme's colours (low below 50 %, mid to 75 %, high above)
                const cc = Theme.cpuColors
                if (cc.length >= 3)
                    return load < 50 ? cc[0] : (load < 75 ? cc[1] : cc[2])
                // As zynthian_gui_base: green below 50 %, to yellow at 75 %, to red at 100 %
                const cr = load < 50 ? 0 : (load < 75 ? Math.round((load - 50) * 0xcc / 25) : 0xcc)
                const cg = load < 75 ? 0xcc : Math.round((100 - load) * 0xcc / 25)
                return Qt.rgba(cr / 255, cg / 255, 0, 1)
            }
        }

        // Bottom row
        Row {
            x: 0
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 3
            spacing: 4
            FlagIcon { glyph: "\uf111"; on: !!statusRow.st.audioRecorder; color: Theme.flagRecord }
            FlagIcon { glyph: "\uf04b"; on: !!statusRow.st.audioPlayer; color: Theme.flagPlay }
            FlagIcon { glyph: "\uf111"; on: !!statusRow.st.midiRecorder; color: Theme.flagMidi }
            FlagIcon { glyph: "\uf04b"; on: !!statusRow.st.midiPlayer; color: Theme.flagMidi }
            FlagIcon { glyph: "\uf111"; on: !!statusRow.st.seqRecord; color: Theme.flagSeq }
            FlagIcon { glyph: "\uf04b"; on: !!statusRow.st.seqPlay; color: Theme.flagSeq }
        }
        Row {
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 3
            spacing: 8
            // Battery (battery powered devices): AC when on external power
            StatusSlot {
                anchors.bottom: parent.bottom
                visible: statusRow.st.battery !== undefined
                sample: "BAT 100%"
                label: statusRow.st.batteryAc ? "AC" : "BAT"
                text: (statusRow.st.battery || 0) + "%"
                color: !statusRow.st.batteryAc && (statusRow.st.battery || 0) <= 15 ? Theme.meterHigh : Theme.textOff
            }
            StatusSlot {
                anchors.bottom: parent.bottom
                visible: !Theme.barStatus   // the CPU segment shows it
                sample: "CPU 100%"
                label: "CPU"
                text: (statusRow.st.cpuLoad || 0) + "%"
                color: (statusRow.st.cpuLoad || 0) > 80 ? Theme.meterHigh : Theme.textOff
            }
            Item {
                width: 18
                height: 20
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 2
                    visible: !!statusRow.st.midi
                    text: "m"
                    font.family: statusRow.iconFont
                    font.pixelSize: 20
                    color: Theme.midiActivity
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 2
                    visible: !!statusRow.st.midiClock
                    color: Theme.midiActivity
                }
            }
        }
    }

    // A label inside a segment: black caps, flush right (LCARS)
    component SegmentText: Text {
        anchors.verticalCenter: parent.verticalCenter
        anchors.rightMargin: 4
        font.family: Theme.fontFamily
        font.weight: Theme.fontWeight
        font.pixelSize: Math.max(8, Theme.elbowBar - 1)
        font.capitalization: Font.AllUppercase
        color: Theme.keyFilledText
    }

    // A flag icon in a fixed slot: shown when on, blank otherwise
    component FlagIcon: Item {
        id: flag
        property string glyph
        property bool on
        property color color
        width: 18
        height: 18
        Text {
            anchors.centerIn: parent
            visible: flag.on
            text: flag.glyph
            font.family: "forkawesome"
            font.pixelSize: 16
            color: flag.color
        }
    }

    // A status text in a slot as wide as `sample`: an optional label at the left, the text
    // right-aligned after it, so neither moves with the text's length
    component StatusSlot: Item {
        id: slot
        property string sample
        property string label
        property string text
        property color color: Theme.textOff
        width: metrics.width
        height: metrics.height
        // In the font of the Labels below
        TextMetrics {
            id: metrics
            text: slot.sample
            font.pixelSize: Math.round(12 * Theme.fontScale)
            font.family: Theme.textFamily
            font.capitalization: Theme.caps ? Font.AllUppercase : Font.MixedCase
            font.letterSpacing: Theme.letterSpacing
        }
        Label {
            visible: slot.label !== ""
            anchors.left: parent.left
            text: slot.label; color: slot.color; size: 12
        }
        Label {
            anchors.right: parent.right
            text: slot.text; color: slot.color; size: 12
        }
    }
}
