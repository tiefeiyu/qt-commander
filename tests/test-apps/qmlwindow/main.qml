import QtQuick 2.15
import QtQuick.Controls 2.15

ApplicationWindow {
    id: window
    objectName: "qmlWindow"
    width: 960
    height: 720
    visible: true
    title: "QML Window Test"

    // Counters and state written by the probe controls below. The regression
    // script reads them through qt_get, so every capability has an observable
    // effect rather than an inferred one.
    Item {
        id: probeState
        objectName: "probeState"
        width: 1
        height: 1
        property int dragPressCount: 0
        property int dragReleaseCount: 0
        property int dragMoveCount: 0
        property int leftClickCount: 0
        property int rightClickCount: 0
        property int hoverEnterCount: 0
        property int hoverLeaveCount: 0
        property int wheelCount: 0
        property int wheelDelta: 0
        property int dropEnterCount: 0
        property int dropCount: 0
        property string dropUrls: ""
        property string positionHit: ""
        property real positionX: -1
        property int rightPressButtons: -1
    }

    Component {
        id: duplicateComponent
        Rectangle {
            id: duplicateItem
            objectName: "duplicateItem"
            width: 50
            height: 20
            color: "#c0c0c0"
        }
    }

    Row {
        anchors.centerIn: parent
        spacing: 24

        Column {
            objectName: "rootColumn"
            spacing: 10

            Text {
                id: titleLabel
                objectName: "titleLabel"
                text: "QML Window Test"
            }

            TextField {
                id: nameField
                objectName: "nameField"
                text: "initial"
            }

            Rectangle {
                id: actionArea
                objectName: "actionArea"
                width: 120
                height: 40
                color: "#e0e0e0"
                Text {
                    anchors.centerIn: parent
                    text: "Run"
                }
                MouseArea {
                    id: actionMouse
                    objectName: "actionMouse"
                    anchors.fill: parent
                    onClicked: statusLabel.text = "clicked"
                }
            }

            Text {
                id: statusLabel
                objectName: "statusLabel"
                text: "idle"
            }

            TextField {
                id: hiddenField
                objectName: "hiddenField"
                visible: false
                text: "hidden"
            }

            Loader { sourceComponent: duplicateComponent }
            Loader { sourceComponent: duplicateComponent }

            Item {
                objectName: "callProbe"
                width: 1
                height: 1
                function echo(text) {
                    clickResult.text = text
                    return text
                }
                function hello() { return "hello" }
            }

            Flickable {
                objectName: "clickFlick"
                width: 220
                height: 100
                contentHeight: 96
                clip: true
                Column {
                    spacing: 3
                    Repeater {
                        model: ["row-1", "row-2", "row-3"]
                        Item {
                            objectName: "click-" + modelData
                            width: 200
                            height: 30
                            Rectangle {
                                anchors.fill: parent
                                color: "#333333"
                            }
                            Text {
                                anchors.centerIn: parent
                                text: modelData
                                color: "white"
                            }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: clickResult.text = modelData
                            }
                        }
                    }
                }
            }

            Text {
                id: clickResult
                objectName: "clickResult"
                text: "none"
            }
        }

        Column {
            objectName: "probeColumn"
            spacing: 10

            Text { text: "Drag thumb" }

            Item {
                id: dragTrack
                objectName: "dragTrack"
                width: 48
                height: 220
                Rectangle {
                    anchors.fill: parent
                    radius: 6
                    color: "#eceff1"
                }
                Rectangle {
                    id: dragThumb
                    objectName: "dragThumb"
                    width: 44
                    height: 44
                    x: 2
                    y: 20
                    radius: 6
                    color: dragMouse.pressed ? "#1e88e5" : "#42a5f5"
                    Text {
                        anchors.centerIn: parent
                        text: "⇕"
                        color: "white"
                    }
                    MouseArea {
                        id: dragMouse
                        objectName: "dragMouse"
                        anchors.fill: parent
                        drag.target: dragThumb
                        drag.axis: Drag.YAxis
                        drag.minimumY: 0
                        drag.maximumY: dragTrack.height - dragThumb.height
                        onPressed: probeState.dragPressCount++
                        onReleased: probeState.dragReleaseCount++
                        onPositionChanged: probeState.dragMoveCount++
                    }
                }
            }

            Text { text: "Position / right click" }

            Rectangle {
                id: positionArea
                objectName: "positionArea"
                width: 200
                height: 44
                color: "#fff8e1"
                border.color: "#ffe082"
                MouseArea {
                    id: positionMouse
                    objectName: "positionMouse"
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    onPressed: {
                        if (mouse.button === Qt.RightButton)
                            probeState.rightPressButtons = mouse.buttons
                    }
                    onClicked: {
                        if (mouse.button === Qt.RightButton) {
                            probeState.rightClickCount++
                        } else {
                            probeState.leftClickCount++
                            probeState.positionX = mouse.x
                            probeState.positionHit =
                                mouse.x < positionArea.width / 2 ? "left" : "right"
                        }
                    }
                }
            }

            Text { text: "Hover" }

            Rectangle {
                id: hoverArea
                objectName: "hoverArea"
                width: 160
                height: 44
                color: "#e8f5e9"
                MouseArea {
                    id: hoverMouse
                    objectName: "hoverMouse"
                    anchors.fill: parent
                    hoverEnabled: true
                    onEntered: probeState.hoverEnterCount++
                    onExited: probeState.hoverLeaveCount++
                }
            }

            Text { text: "Wheel" }

            Rectangle {
                id: wheelArea
                objectName: "wheelArea"
                width: 160
                height: 44
                color: "#e3f2fd"
                MouseArea {
                    id: wheelMouse
                    objectName: "wheelMouse"
                    anchors.fill: parent
                    onWheel: {
                        probeState.wheelCount++
                        probeState.wheelDelta += wheel.angleDelta.y
                    }
                }
            }

            Text { text: "Drop files" }

            Rectangle {
                id: dropArea
                objectName: "dropArea"
                width: 200
                height: 80
                color: "#f3e5f5"
                DropArea {
                    id: dropTarget
                    objectName: "dropTarget"
                    anchors.fill: parent
                    onEntered: probeState.dropEnterCount++
                    onDropped: (drag) => {
                        probeState.dropCount++
                        // `urls` is a QML list, not a JS array: stringify the
                        // entries rather than assuming Array.prototype.join.
                        probeState.dropUrls =
                            drag.urls.length > 0 ? String(drag.urls[0]) : "<none>"
                    }
                }
            }
        }
    }
}
