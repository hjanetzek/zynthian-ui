// The chain pane: chain control's side column in the daw layout (docs/qt-layout-modes.md "The chain
// pane"; the keypad layout keeps Tk's side chain, ChainNode.qml). The current chain's items (Chain
// Options, MIDI Input, the processors, Audio / MIDI Output; a modulation chain's modulators and its
// strip; under each processor of an instrument chain its modulations, smaller and indented, "LFO 1
// → Cutoff", a tap opens the modulator's page, docs/modulation.md "The chain pane":
// cc.chainPaneNodes, a tap cc.paneNodeTapped, a long press cc.paneNodeLongPressed: a processor's
// options in the control pane, with a hold ring) or, swapped, the list of the chains (cc.chains; a tap makes the
// chain current, cc.selectChain, and swaps back). At the bottom three buttons: the swap (lit while the chains are shown),
// then the previous and the next chain (cc.chainStep) next to each other on the right. Items and buttons are at
// least the finger size (Theme.fingerPx); their look is the theme's ChainPaneItem and BarButton.
// widgetShown (ChainControlScreen: the Grid layout, whose cells show no widget): the page's widget
// (ControlWidget) in the lower half, above the buttons; the items (or chains) in the upper half.
import QtQuick

Rectangle {
    id: pane

    property var cc: zyn.chainControl
    // the chains are shown instead of the chain's items
    property bool chainsShown: false
    // the screen shown in the control pane (daw: Chain Options, ...): its node is the selected one
    property string openScreen: ""
    // the page's widget in the lower half
    property bool widgetShown: false
    // the lists' height: all above the buttons, or the upper half with the widget
    readonly property real listsHeight: {
        const all = buttons.y - 2 * margin
        return widgetShown ? Math.floor((all - gap) / 2) : all
    }

    readonly property var chains: cc.chains || []
    readonly property int currentChain: {
        for (let i = 0; i < chains.length; i++)
            if (chains[i].current)
                return i
        return -1
    }
    readonly property real gap: Theme.chainPaneGap
    readonly property real margin: Math.max(gap, Math.round(Theme.chainPaneTextPx * 0.3))

    color: Theme.chainPaneBackground

    function swap() {
        chainsShown = !chainsShown
        if (chainsShown)
            Qt.callLater(() => chainList.positionViewAtIndex(currentChain, ListView.Contain))
    }
    // two lines of a node's title ("MIDI Input\nCH#10"): the title and its subtitle
    function titleOf(t) { const i = (t || "").indexOf("\n"); return i < 0 ? (t || "") : t.substring(0, i) }
    function subtitleOf(t) { const i = (t || "").indexOf("\n"); return i < 0 ? "" : t.substring(i + 1).replace(/\n/g, " ") }

    // The chain's items
    ListView {
        id: nodes
        objectName: "chainPaneNodes"
        x: pane.margin
        y: pane.margin
        width: pane.width - 2 * pane.margin
        height: pane.listsHeight
        visible: !pane.chainsShown
        clip: true
        spacing: pane.gap
        boundsBehavior: Flickable.StopAtBounds
        // (the playground's fake chain control has only the nodes)
        readonly property bool withMods: pane.cc.chainPaneNodes !== undefined
        model: withMods ? pane.cc.chainPaneNodes : pane.cc.chainNodes
        currentIndex: withMods ? pane.cc.chainPaneNode : pane.cc.chainNode
        highlightMoveDuration: 0
        highlightFollowsCurrentItem: false
        onCurrentIndexChanged: Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain))
        onModelChanged: { positionViewAtBeginning(); Qt.callLater(() => positionViewAtIndex(currentIndex, ListView.Contain)) }

        delegate: ChainPaneItem {
            id: node
            required property int index
            required property var modelData
            width: nodes.width
            height: implicitHeight
            title: pane.titleOf(modelData.title)
            subtitle: pane.subtitleOf(modelData.title)
            kind: modelData.kind || "other"
            sub: !!modelData.sub
            bypassed: !!modelData.bypassed
            link: index < nodes.count - 1 ? (modelData.link || "") : ""
            // the node whose menu is in the control pane (a processor's options: the processor)
            selected: pane.openScreen === "" ? index === nodes.currentIndex
                      : pane.openScreen === "processor_options" ? (!!modelData.isProcessor && index === nodes.currentIndex)
                      : modelData.screen === pane.openScreen
            TapHandler {
                id: nodeTap
                // a processor's long press: its options (0.5 s as the launcher's pads, the ring
                // fills up meanwhile)
                longPressThreshold: 0.5
                onTapped: nodes.withMods ? pane.cc.paneNodeTapped(node.index) : pane.cc.nodeTapped(node.index)
                onLongPressed: nodes.withMods ? pane.cc.paneNodeLongPressed(node.index) : pane.cc.nodeLongPressed(node.index)
            }
            PadHoldRing {
                objectName: "chainPaneHoldRing"
                anchors.fill: parent
                z: 5
                active: nodeTap.pressed && !!node.modelData.isProcessor
                duration: nodeTap.longPressThreshold * 1000
            }
        }
    }

    // The chains
    ListView {
        id: chainList
        objectName: "chainPaneChains"
        x: pane.margin
        y: pane.margin
        width: pane.width - 2 * pane.margin
        height: pane.listsHeight
        visible: pane.chainsShown
        clip: true
        spacing: pane.gap
        boundsBehavior: Flickable.StopAtBounds
        model: pane.chains

        delegate: ChainPaneItem {
            id: chain
            required property int index
            required property var modelData
            width: chainList.width
            height: implicitHeight
            title: modelData.name
            subtitle: modelData.chan > 0 ? "CH#" + (modelData.chan < 10 ? "0" : "") + modelData.chan : ""
            kind: "chain"
            colorIndex: modelData.colorIndex !== undefined ? modelData.colorIndex : index
            selected: !!modelData.current
            TapHandler {
                onTapped: {
                    // (first: the chain's change rebuilds this list, this delegate with it)
                    const i = chain.index
                    pane.chainsShown = false
                    pane.cc.selectChain(i)
                }
            }
        }
    }

    // The page's widget (filter, plugin views, ...): created when first shown, then kept
    Rectangle {
        id: widgetArea
        objectName: "chainPaneWidget"
        x: pane.margin
        y: nodes.y + pane.listsHeight + pane.gap
        width: pane.width - 2 * pane.margin
        height: buttons.y - pane.gap - y
        visible: pane.widgetShown
        color: Theme.widgetBackground
        radius: Theme.panelRadius > 0 ? Math.min(Theme.panelRadius, 6) : 0
        clip: true
        property bool seen: false
        onVisibleChanged: if (visible) seen = true
        Component.onCompleted: if (visible) seen = true
        Loader {
            anchors.fill: parent
            anchors.margins: 2
            active: widgetArea.seen
            sourceComponent: Component { ControlWidget { cc: pane.cc; lazy: true } }
        }
    }

    // The chains (swap), then previous and next chain next to each other on the right
    Row {
        id: buttons
        objectName: "chainPaneButtons"
        x: pane.margin
        y: pane.height - height - pane.margin
        width: pane.width - 2 * pane.margin
        height: Theme.fingerPx
        spacing: pane.gap
        readonly property real buttonWidth: Math.floor((width - 2 * spacing) / 3)
        BarButton {
            objectName: "chainPaneSwap"
            width: buttons.width - 2 * buttons.buttonWidth - 2 * buttons.spacing
            height: buttons.height
            key: -1
            fillKey: 17
            glyph: ""
            lit: pane.chainsShown
            onTapped: pane.swap()
        }
        BarButton {
            objectName: "chainPanePrevious"
            width: buttons.buttonWidth
            height: buttons.height
            key: 16          // the ◀ key's plate
            glyph: ""
            active: pane.currentChain > 0
            onTapped: pane.cc.chainStep(-1)
        }
        BarButton {
            objectName: "chainPaneNext"
            width: buttons.buttonWidth
            height: buttons.height
            key: 18          // ▶
            glyph: ""
            active: pane.currentChain >= 0 && pane.currentChain < pane.chains.length - 1
            onTapped: pane.cc.chainStep(1)
        }
    }
}
