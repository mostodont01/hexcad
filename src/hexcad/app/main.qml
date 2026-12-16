import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick3D
import QtQuick3D.Helpers
import QtQuick.Dialogs
import HexCAD

ApplicationWindow {
    id: win
    width: 1400; height: 900; visible: true
    title: "HexCAD — " + studio.path
    color: "#1d1f24"
    readonly property color panel: "#26292f"
    readonly property color text: "#d8dbe0"
    readonly property color dim: "#8a8f98"
    readonly property color accent: "#d9a521"

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // ---------- side panel ----------
        Rectangle {
            Layout.preferredWidth: 380; Layout.fillHeight: true; color: win.panel
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 10; spacing: 8
                Label { text: "⬡ HexCAD"; color: win.accent; font.pixelSize: 20; font.bold: true }
                RowLayout {
                    Label { text: studio.path; color: win.dim; elide: Text.ElideMiddle; Layout.fillWidth: true }
                    Button { text: "Open…"; onClicked: openDlg.active = true }
                }
                ComboBox {
                    // recent projects (newest first): pick one to open it
                    Layout.fillWidth: true; model: studio.recent; displayText: "Recent projects…"
                    enabled: studio.recent.length > 1
                    delegate: ItemDelegate {
                        width: ListView.view.width; text: modelData.split("/").slice(-3).join("/")
                        onClicked: studio.open(modelData)
                    }
                }
                // created only when needed: a FileDialog made at start-up blocks rendering on Wayland
                Loader {
                    id: openDlg; active: false
                    sourceComponent: FileDialog {
                        visible: true; nameFilters: ["HexCAD project or mesh (*.py *.stl)", "HexCAD project (*.py)", "STL mesh (*.stl)"]
                        onAccepted: { studio.open(selectedFile); openDlg.active = false }
                        onRejected: openDlg.active = false
                    }
                }
                RowLayout {
                    ComboBox { id: feat; model: studio.features; Layout.fillWidth: true; onActivated: studio.showFeature(currentText) }
                    Button { text: studio.busy ? "…" : "Rebuild"; enabled: !studio.busy; onClicked: studio.rebuild() }
                }
                RowLayout {
                    Button { text: "Show default"; onClicked: studio.showAll(true) }
                    Button { text: "Hide all"; onClicked: studio.showAll(false) }
                    Button { text: "Clash check"; onClicked: studio.checkClashes() }
                }
                ListView {
                    id: list
                    Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                    model: studio.partsModel
                    ScrollBar.vertical: ScrollBar {}
                    // folders = features: a header per feature, ▸/▾ collapses it, its checkbox shows/hides all its parts
                    property var collapsed: ({})
                    function toggleCollapsed(f) { var c = Object.assign({}, collapsed); c[f] = !c[f]; collapsed = c }
                    section.property: "feature"
                    section.delegate: Rectangle {
                        required property string section
                        width: list.width; height: 34; color: "#22252b"
                        MouseArea { anchors.fill: parent; onClicked: list.toggleCollapsed(section) }
                        RowLayout {
                            anchors.fill: parent; anchors.leftMargin: 6; anchors.rightMargin: 4
                            Label { text: list.collapsed[section] ? "▸" : "▾"; color: win.accent; font.pixelSize: 14 }
                            Label { text: section; color: win.text; font.bold: true; Layout.fillWidth: true; elide: Text.ElideRight }
                            Button { text: "show / hide"; font.pixelSize: 11; onClicked: studio.toggleFeature(section) }
                        }
                    }
                    delegate: Rectangle {
                        width: list.width; height: list.collapsed[feature] ? 0 : 44
                        visible: !list.collapsed[feature]
                        color: selected ? "#3a3420" : (index % 2 ? "#2a2d33" : "transparent")
                        MouseArea { anchors.fill: parent; onClicked: studio.setSelected(index, !selected) }
                        RowLayout {
                            anchors.fill: parent; anchors.margins: 4
                            CheckBox { checked: shown; onToggled: studio.setShown(index, checked) }
                            Rectangle { width: 14; height: 14; radius: 3; color: model.color }
                            ColumnLayout {
                                spacing: 0; Layout.fillWidth: true
                                Label { text: name; color: win.text; elide: Text.ElideRight; Layout.fillWidth: true }
                                Label { text: feature + " · " + info; color: win.dim; font.pixelSize: 11; elide: Text.ElideRight; Layout.fillWidth: true }
                            }
                        }
                    }
                }
                // joints: a slider each; it only moves the parts' nodes, nothing is rebuilt
                ListView {
                    id: jointList; objectName: "joints"
                    visible: count > 0; clip: true; interactive: contentHeight > height
                    Layout.fillWidth: true; Layout.preferredHeight: Math.min(contentHeight, 176)
                    model: studio.jointsModel
                    ScrollBar.vertical: ScrollBar {}
                    delegate: ColumnLayout {
                        id: row
                        required property string name
                        required property real lo
                        required property real hi
                        required property real value
                        required property string unit
                        width: jointList.width; height: 44; spacing: 0
                        RowLayout {
                            Label { text: row.name; color: win.text; elide: Text.ElideRight; Layout.fillWidth: true }
                            Label { text: row.value.toFixed(1) + row.unit; color: win.accent }
                            Label { text: "(" + row.lo + " to " + row.hi + ")"; color: win.dim; font.pixelSize: 11 }
                        }
                        Slider {
                            objectName: "slider-" + row.name
                            Layout.fillWidth: true; Layout.preferredHeight: 24
                            from: row.lo; to: row.hi; value: row.value
                            onMoved: studio.setJoint(row.name, value)
                            // after the slider has handled the click itself, which moves it
                            TapHandler { onDoubleTapped: Qt.callLater(studio.resetJoint, row.name) }
                            ToolTip.visible: hovered && !pressed; ToolTip.delay: 800; ToolTip.text: "Double-click: back to default"
                        }
                    }
                }
                Label { text: "Click parts to select them for printing (none selected = all shown parts)."; color: win.dim; wrapMode: Text.Wrap; Layout.fillWidth: true; font.pixelSize: 11 }
                RowLayout {
                    Button { text: "To Workbench"; onClicked: studio.sendToWorkbench(false) }
                    Button { text: "Slice"; onClicked: studio.sendToWorkbench(true) }
                }
                ScrollView {
                    Layout.fillWidth: true; Layout.preferredHeight: 130
                    TextArea {
                        readOnly: true; wrapMode: Text.Wrap; color: win.text; font.family: "monospace"; font.pixelSize: 11
                        text: studio.status + (studio.clashes ? "\n\nClashes:\n" + studio.clashes : "")
                        background: Rectangle { color: "#1d1f24" }
                    }
                }
            }
        }

        // ---------- 3D view ----------
        View3D {
            id: view; objectName: "view"
            Layout.fillWidth: true; Layout.fillHeight: true
            environment: SceneEnvironment {
                clearColor: "#1d1f24"; backgroundMode: SceneEnvironment.Color
                antialiasingMode: SceneEnvironment.MSAA; antialiasingQuality: SceneEnvironment.High
            }
            // preset views (keys 0-6, also on the numpad, or the buttons top right): orbit angles in the y-up scene,
            // model frame is z up, front = looking along +Y
            readonly property var presets: [
                { key: "0", name: "Home",   rot: Qt.vector3d(-30, 35, 0) },
                { key: "1", name: "Front",  rot: Qt.vector3d(0, 0, 0) },
                { key: "2", name: "Right",  rot: Qt.vector3d(0, 90, 0) },
                { key: "3", name: "Back",   rot: Qt.vector3d(0, 180, 0) },
                { key: "4", name: "Left",   rot: Qt.vector3d(0, -90, 0) },
                { key: "5", name: "Top",    rot: Qt.vector3d(-90, 0, 0) },
                { key: "6", name: "Bottom", rot: Qt.vector3d(90, 0, 0) }
            ]
            // jump to a preset: re-centre on the model, reset zoom, turn the shortest way round
            function setView(i) {
                var r = presets[i].rot, cur = orbit.eulerRotation
                var wrap = function (a, from) { return a + 360 * Math.round((from - a) / 360) }
                viewAnim.stop()
                viewAnim.fromRot = Qt.vector3d(cur.x, cur.y, cur.z)
                viewAnim.toRot = Qt.vector3d(wrap(r.x, cur.x), wrap(r.y, cur.y), 0)
                viewAnim.fromPos = orbit.position
                viewAnim.fromZ = cam.z
                viewAnim.start()
            }
            function centerPos() { return Qt.vector3d(studio.center.x, studio.center.z, -studio.center.y) }
            NumberAnimation {
                id: viewAnim
                property vector3d fromRot; property vector3d toRot; property vector3d fromPos; property real fromZ
                target: viewAnim; property: "t"; from: 0; to: 1; duration: 250; easing.type: Easing.InOutQuad
                property real t: 0
                onTChanged: {
                    var lerp = function (a, b) { return a + (b - a) * t }
                    var c = view.centerPos()
                    orbit.eulerRotation = Qt.vector3d(lerp(fromRot.x, toRot.x), lerp(fromRot.y, toRot.y), lerp(fromRot.z, toRot.z))
                    orbit.position = Qt.vector3d(lerp(fromPos.x, c.x), lerp(fromPos.y, c.y), lerp(fromPos.z, c.z))
                    cam.z = lerp(fromZ, studio.radius * 1.9)
                }
            }
            Repeater {
                model: view.presets
                Item {
                    Shortcut { sequences: [modelData.key, "Num+" + modelData.key]; onActivated: view.setView(index) }
                }
            }
            Row {
                anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 8; spacing: 4; z: 1
                Repeater {
                    model: view.presets
                    Button {
                        text: modelData.key + " " + modelData.name; font.pixelSize: 11; focusPolicy: Qt.NoFocus
                        onClicked: view.setView(index)
                    }
                }
            }
            Node {
                id: orbit; objectName: "orbit"
                position: view.centerPos()
                eulerRotation: Qt.vector3d(-30, 35, 0)
                PerspectiveCamera {
                    id: cam
                    z: studio.radius * 1.9
                    clipNear: 1; clipFar: studio.radius * 20
                }
            }
            DirectionalLight { eulerRotation: Qt.vector3d(-45, 30, 0); brightness: 1.2 }
            DirectionalLight { eulerRotation: Qt.vector3d(-20, 210, 0); brightness: 0.5 }
            // robot frame is z up: turn it so z points up in the y-up scene
            Node {
                objectName: "parts3d"
                eulerRotation.x: -90
                Repeater3D {
                    model: studio.partsModel
                    Model {
                        objectName: "part-" + name
                        geometry: model.geometry
                        visible: shown
                        position: model.jointPos; rotation: model.jointRot
                        materials: PrincipledMaterial {
                            baseColor: selected ? win.accent : model.color
                            roughness: 0.6; metalness: 0
                            opacity: model.opacity
                            alphaMode: model.opacity < 1 ? PrincipledMaterial.Blend : PrincipledMaterial.Opaque
                            cullMode: Material.NoCulling
                        }
                    }
                }
            }
            OrbitCameraController { origin: orbit; camera: cam; anchors.fill: parent }
            Label {
                anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 8
                color: win.dim; text: "drag: orbit · Ctrl+drag: pan · wheel: zoom · 0–6: preset views · saves rebuild automatically"
            }
        }
    }
}
