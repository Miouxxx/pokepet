// Widget Quickshell pour barre de statut Wayland (#53)
// Copie ou importe dans ~/.config/quickshell/.../barModules/PokepetModule.qml
// Consomme `pokepet bar-status` (JSON) et gère clic gauche (toggle) / clic droit (random) / clic milieu (attack).

import QtQuick
import Quickshell
import Quickshell.Io

Item {
    id: root
    implicitWidth: 36
    implicitHeight: 36

    property string displayText: "●"
    property string tooltipText: "Pokepet arrêté"
    property bool active: false
    property bool hasShiny: false

    Process {
        id: statusProc
        command: ["pokepet", "bar-status"]
        stdout: SplitParser {
            onRead: data => {
                try {
                    const obj = JSON.parse(data);
                    root.active = !!obj.active;
                    root.hasShiny = !!obj.has_shiny;
                    root.displayText = obj.text || (root.active ? "🐾" : "○");
                    root.tooltipText = obj.tooltip || "";
                } catch (e) {}
            }
        }
    }

    Timer {
        interval: 2500
        running: true
        repeat: true
        triggeredOnStart: true
        onTriggered: statusProc.running = true
    }

    Text {
        anchors.centerIn: parent
        text: root.displayText
        color: root.hasShiny ? "#f9e2af" : (root.active ? "#a6e3a1" : "#6c7086")
        font.pixelSize: 13
        font.bold: true
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        onClicked: mouse => {
            if (mouse.button === Qt.LeftButton) {
                Quickshell.execDetached(["pokepet", "toggle"]);
            } else if (mouse.button === Qt.RightButton) {
                Quickshell.execDetached(["pokepet", "random"]);
            } else if (mouse.button === Qt.MiddleButton) {
                Quickshell.execDetached(["pokepet", "attack"]);
            }
            statusProc.running = true;
        }
    }
}
