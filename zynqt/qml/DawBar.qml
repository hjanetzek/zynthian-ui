// The daw layout's bottom bar (LayoutDaw.qml, docs/qt-layout-modes.md): the panel switches, the
// context area with the screen's actions (zyn.barActions, docs/qt-daw-actions.md), the screen's
// options, ALT, tempo, transport, main menu and help. Narrow bars shrink the buttons, then leave out
// the less needed ones (prio): those go into the context area, under its MORE button when it is
// full. Themes may override this file (+<theme>/DawBar.qml).
import QtQuick

Rectangle {
    id: bar
    color: Theme.barBackground

    // The buttons in bar order; key: the keypad key whose LED colours the label (transport,
    // ALT, OPT, BACK), fillKey: whose plate it takes (the panel switches: lit by the panel
    // shown, not by the keys' LEDs, which follow the V5's key functions); prio: 0 always, then
    // left out from the highest when the bar is too narrow for all at barButtonMinWidth (the
    // ones left out go into the context area: shown there when it has room, else under its
    // MORE button); name: their entry in MORE's list. ctx: the context area's slots for the
    // screen's actions (zyn.barActions), in between (their prios: half steps), so a narrower
    // bar keeps one slot (for MORE) and leaves the others out with the buttons around them
    // Groups (2026-12-18): the main menu and the panels, the screen's context, the transport, TEMPO,
    // ALT / OPT / ZS3 / help; "group": a fixed gap between groups (groupGap), "spacer": the
    // free width (after the context)
    readonly property var buttons: [
        { id: "menu", glyph: "", key: -1, fillKey: 0, prio: 0 },
        { id: "mixer", label: "MIX", key: -1, fillKey: 1, prio: 0 },
        { id: "pads", label: "PADS", name: "Pads", key: -1, fillKey: 1, prio: 1.5 },   // a narrow bar: under MORE before STEP, ZS3 and the transport
        { id: "chain", label: "CHAIN", key: -1, fillKey: 2, prio: 0 },
        { id: "step", label: "STEP", name: "Step sequencer", key: -1, fillKey: 6, prio: 1 },
        { id: "group_b", group: true, prio: 0 },
        { id: "ctx0", ctx: 0, prio: 0 },
        { id: "ctx1", ctx: 1, prio: 1.5 },
        { id: "ctx2", ctx: 2, prio: 2.5 },
        { id: "ctx3", ctx: 3, prio: 3.5 },
        { id: "gap", spacer: true, prio: 0 },
        { id: "stop", glyph: "", name: "Stop", key: 9, prio: 1 },
        { id: "record", glyph: "", name: "Record", key: 8, prio: 2 },
        { id: "play", glyph: "", name: "Play", key: 10, prio: 1 },
        { id: "group_c", group: true, prio: 0 },
        { id: "tempo", label: "TEMPO", name: "Tempo", key: 5, prio: 3 },
        { id: "group_d", group: true, prio: 0 },
        { id: "alt", label: "ALT", name: "ALT", key: 4, prio: 4 },
        { id: "options", label: "OPT", name: "Options", key: -1, fillKey: 0, prio: 0 },   // a toggle: lit while the options show
        { id: "zs3", label: "ZS3", name: "ZS3", key: -1, fillKey: 3, prio: 1 },
        { id: "help", glyph: "", name: "Help", key: -1, fillKey: 4, prio: 3 }
    ]
    readonly property var prios: [4, 3.5, 3, 2.5, 2, 1.5, 1]
    // The highest prio that fits, the buttons shown and their width
    readonly property real maxPrio: {
        for (const p of prios) {
            if (count(p) * Theme.barButtonMinWidth <= buttonsWidth)
                return p
        }
        return 0
    }
    function count(p) {
        let n = 0
        for (const b of buttons)
            if (!b.spacer && !b.group && b.prio <= p)
                n++
        return n
    }
    readonly property int groupCount: buttons.filter(b => b.group).length
    readonly property real groupGap: Math.max(4, Math.round(height * 0.18))
    readonly property real buttonsWidth: Math.max(1, width - groupCount * groupGap)
    readonly property real buttonWidth: Math.max(1, Math.min(Theme.barButtonWidth, Math.floor(buttonsWidth / count(maxPrio))))
    readonly property real spacerWidth: Math.max(0, buttonsWidth - count(maxPrio) * buttonWidth)

    // The context area: the screen's actions, then the bar's buttons left out; when they're
    // more than the slots shown, the last slot is MORE (the rest, as an options list)
    readonly property int ctxSlots: {
        let n = 0
        for (const b of buttons)
            if (b.ctx !== undefined && b.prio <= maxPrio)
                n++
        return n
    }
    readonly property var ctxItems: {
        const items = []
        for (const a of zyn.barActions.items)
            items.push(Object.assign({ action: true }, a))
        for (const b of buttons)
            if (!b.spacer && !b.group && b.ctx === undefined && b.prio > maxPrio)
                items.push(b)
        return items
    }
    readonly property bool ctxMore: ctxItems.length > ctxSlots
    function ctxItem(i) {
        if (i >= ctxSlots)
            return null
        if (ctxMore && i === ctxSlots - 1)
            return { id: "more", label: "MORE", more: true }
        return i < ctxItems.length ? ctxItems[i] : null
    }

    Row {
        anchors.fill: parent
        Repeater {
            model: bar.buttons
            Item {
                id: slot
                required property var modelData
                readonly property bool shown: modelData.prio <= bar.maxPrio
                // a context slot's content (an action, a bar button left out, MORE), or the
                // button itself
                readonly property var item: modelData.ctx !== undefined ? bar.ctxItem(modelData.ctx)
                                            : modelData.spacer || modelData.group ? null : modelData
                visible: shown
                width: modelData.spacer ? bar.spacerWidth : modelData.group ? bar.groupGap : bar.buttonWidth
                height: bar.height
                BarButton {
                    anchors.fill: parent
                    visible: !!slot.item
                    readonly property var it: slot.item || {}
                    // actions and MORE: the F keys' plate (the kit's screen-specific keys)
                    key: it.action || it.more ? -1 : (it.key !== undefined ? it.key : -1)
                    fillKey: it.action || it.more ? 7 : (it.fillKey !== undefined ? it.fillKey : key)
                    glyph: it.glyph || ""
                    label: it.action || it.more ? (it.label || "") : bar.labelOf(it)
                    lit: it.action ? !!it.lit : (it.id ? bar.isLit(it.id) : false)
                    // OPT on a screen without options (← is the top bar's now: TopBarViewButton): grey and
                    // inactive (the slot stays: the panels don't move)
                    readonly property bool unavailable: (it.id === "back" && !zyn.canGoBack)
                                                        || (it.id === "options" && zyn.optionsState === "inactive")
                    neutral: unavailable
                    active: it.action ? it.active : !unavailable
                    onTapped: bar.press(it, false)
                    onHeld: bar.press(it, true)
                    // actions that act while held (the launcher's COPY / PASTE): down and up
                    property string downId: ""
                    onDownChanged: {
                        if (down && it.action && it.press) {
                            downId = it.id
                            zyn.barActions.pressed(downId, true)
                        } else if (!down && downId !== "") {
                            zyn.barActions.pressed(downId, false)
                            downId = ""
                        }
                    }
                }
            }
        }
    }

    // Labels: the tempo with the bpm; ZS3 on its second screen names that one (SNAP: where the
    // next tap goes back from)
    function labelOf(b) {
        const base = zyn.baseScreen
        if (b.id === "tempo")
            return "TEMPO\n" + (zyn.status.tempo || 0).toFixed(1)
        if (b.id === "zs3" && base === "snapshot")
            return "SNAP"
        return b.label || ""
    }

    function isLit(id) {
        if (id === "mixer" || id === "pads" || id === "chain" || id === "step" || id === "zs3")
            return zyn.layoutPanel === id
        // OPT: lit (the indicator) while the screen's options are shown (its toggle)
        if (id === "options")
            return zyn.optionsState === "selected"
        if (id === "alt")
            return zyn.altMode
        const keys = { record: 8, stop: 9, play: 10 }
        return keys[id] !== undefined && !!(zyn.keypadLeds.lit || [])[keys[id]]
    }

    // What each button sends: an action of the screen (zyn.barActions: its CUIA or callable),
    // MORE the overflow list, the bar's own buttons the CUIAs of the keypad's keys (the V5 wiring
    // profile; zyn.barPress: the panel switches, long presses where touch needs a key's bold
    // action: BACK to the root, STOP all notes off)
    function press(b, held) {
        if (!b || !b.id)
            return
        if (b.more) {
            const rest = []
            const items = bar.ctxItems
            for (let i = bar.ctxSlots - 1; i < items.length; i++) {
                const it = items[i]
                rest.push(it.action ? { id: it.id, bar: false }
                                    : { id: it.id, bar: true, title: it.name || it.label || it.id })
            }
            zyn.barActions.overflow(rest)
        } else if (b.action) {
            // a hold-to-act action's tap is its press and release (above)
            if (!(b.press && !held))
                zyn.barActions.trigger(b.id, held)
        } else {
            zyn.barPress(b.id, held)
        }
    }
}
