// A chain's ease-mpe view of a client's remote surface (zyn.ease.surface, zynqt/ease_view.py):
// ease-mpe's RemoteSurface (norns: its screen, K1-K3, E1-E3, grid and arc), played by touch.
// Loaded only with ease-mpe installed (its QML module EaseMpe on the import path)
import QtQuick
import EaseMpe

Rectangle {
    color: Theme.background

    RemoteSurface {
        anchors.fill: parent
        surface: zyn.ease.surface
        multitouch: Theme.multitouch
    }
}
