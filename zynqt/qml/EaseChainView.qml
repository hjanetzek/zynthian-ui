// The active chain's ease-mpe surface (zyn.ease, zynqt/ease_view.py; Main.qml's overlay): ease-mpe's
// EaseView with the chain's mode
// (keys, drums, handpan, hands, thunder; a norns chain's remote surface: its screen, K1-K3, E1-E3,
// grid and arc), played by touch. Loaded only with ease-mpe installed (its QML module EaseMpe on the
// import path). EaseView sets the shown surface's visible while it plays
import QtQuick
import EaseMpe

Rectangle {
    id: v
    color: Theme.background

    EaseView {
        anchors.fill: parent
        engine: zyn.ease.bridge
        active: zyn.ease.shown && v.visible
        multitouch: Theme.multitouch
    }
}
