import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs

Popup {
    id: browser
    objectName: "moduleBrowser"
    property var api
    property var inventory: ({packages: [], instances: [], bindings: {}, replacements: []})
    property var selected: null
    property var inspected: null
    property bool working: false
    property string message: ""
    property string query: ""
    property int tab: 0
    signal replacementRequested()
    anchors.centerIn: Overlay.overlay
    width: Math.min(parent.width - 32, 960)
    height: Math.min(parent.height - 32, 760)
    modal: true
    focus: true
    padding: 20
    font.pixelSize: 14
    closePolicy: working ? Popup.NoAutoClose : Popup.CloseOnEscape
    background: Rectangle { color: "#171717"; radius: 14; border.color: "#404040" }

    function perform(action, data) { api.libraryAction(action, JSON.stringify(data || {})) }
    function edit(data) {
        data.format = "edits"
        data.revision = inventory.revision
        perform("apply", data)
    }
    function protocolText(items) {
        return items.map(function(item) { return item.protocol + " · v" + item.version }).join("\n") || "None declared"
    }
    function instancesFor(packageId) {
        return inventory.instances.filter(function(item) { return item.package === packageId })
            .map(function(item) { return item.id + " (" + item.state + ")" }).join(", ") || "Not included"
    }
    onOpened: perform("refresh")
    Connections {
        target: browser.api
        function onLibraryReceived(serialized) {
            browser.inventory = JSON.parse(serialized)
            if (browser.selected) {
                var identity = browser.selected.id
                browser.selected = browser.inventory.packages.find(function(item) { return item.id === identity }) || null
            }
        }
        function onLibraryBusy(busy, text) { browser.working = busy; browser.message = text }
        function onLibraryInspected(serialized) {
            browser.inspected = JSON.parse(serialized)
            importReview.open()
        }
    }
    FileDialog {
        id: wheelFiles
        title: "Import local modules and dependency wheels"
        fileMode: FileDialog.OpenFiles
        nameFilters: ["Python wheels (*.whl)"]
        onAccepted: browser.perform("inspect", {paths: selectedFiles.map(function(file) { return file.toString() })})
    }
    Dialog {
        id: importReview
        title: "Import local packages"
        modal: true
        anchors.centerIn: parent
        width: Math.min(browser.width - 30, 560)
        height: Math.min(browser.height - 40, 440)
        standardButtons: Dialog.Ok | Dialog.Cancel
        contentItem: ScrollView {
            clip: true
            TextArea {
                width: parent.width
                readOnly: true; selectByMouse: true
                text: browser.inspected ? browser.inspected.wheels.map(function(wheel) {
                    return wheel.name + " " + wheel.version + "\n" + wheel.modules.join(", ")
                }).join("\n\n") + "\n\nThese packages contain executable code. Only import packages you trust.\nRestart before enabling new modules." : ""
                wrapMode: TextEdit.Wrap
                textFormat: TextEdit.PlainText
            }
        }
        onAccepted: browser.perform("install", {
            paths: browser.inspected.wheels.map(function(wheel) { return wheel.path }),
            fingerprints: browser.inspected.fingerprints
        })
    }
    Dialog {
        id: addDialog
        title: "Add module instance"
        anchors.centerIn: parent
        modal: true
        width: Math.min(browser.width - 30, 520)
        standardButtons: Dialog.Ok | Dialog.Cancel
        ColumnLayout {
            width: parent.width
            Label { text: browser.selected ? browser.selected.id : ""; wrapMode: Text.Wrap; Layout.fillWidth: true }
            TextField { id: instanceId; placeholderText: "Instance ID"; Layout.fillWidth: true; selectByMouse: true }
            Label { text: "Optional: edit bindings if this adds another provider."; wrapMode: Text.Wrap; Layout.fillWidth: true }
            TextArea { id: addBindings; Layout.fillWidth: true; Layout.preferredHeight: 120; wrapMode: TextEdit.Wrap; selectByMouse: true }
        }
        onAccepted: {
            try {
                if (browser.inventory.instances.some(function(item) { return item.id === instanceId.text }))
                    throw new Error("Instance ID already exists")
                browser.edit({upsert: [{id: instanceId.text, package: browser.selected.id}], bindings: JSON.parse(addBindings.text)})
            } catch (error) { browser.message = error.toString() }
        }
    }
    contentItem: ColumnLayout {
        spacing: 14
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Label { text: "Module library"; font.pixelSize: 23; font.bold: true; color: "#ececec"; Layout.fillWidth: true; elide: Text.ElideRight }
                Label { text: "Local packages · Current composition"; color: "#a0a0a0"; Layout.fillWidth: true; elide: Text.ElideRight }
            }
            Item { Layout.fillWidth: true }
            Button { text: "Refresh"; enabled: !browser.working; onClicked: browser.perform("refresh") }
            Button { text: "Close"; enabled: !browser.working; onClicked: browser.close() }
        }
        RowLayout {
            Button { text: "Installed (" + browser.inventory.packages.length + ")"; highlighted: browser.tab === 0; onClicked: browser.tab = 0 }
            Button { text: "Composition (" + browser.inventory.instances.length + ")"; highlighted: browser.tab === 1; onClicked: browser.tab = 1 }
            Item { Layout.fillWidth: true }
            Button {
                text: "Import…"
                enabled: !browser.working && !!browser.inventory.package_management
                onClicked: wheelFiles.open()
            }
        }
        Label {
            visible: !browser.inventory.package_management
            text: "To import or uninstall packages, add local_packages from the installed list."
            color: "#a0a0a0"; wrapMode: Text.Wrap; Layout.fillWidth: true
        }
        TextField {
            objectName: "moduleSearch"
            visible: browser.tab === 0
            Layout.fillWidth: true
            placeholderText: "Search installed modules, descriptions, protocols…"
            placeholderTextColor: "#a0a0a0"
            color: "#ececec"
            background: Rectangle { color: "#222222"; radius: 8; border.color: "#404040" }
            onTextChanged: browser.query = text.toLowerCase()
        }
        RowLayout {
            visible: browser.tab === 0
            Layout.fillWidth: true; Layout.fillHeight: true; spacing: 16
            ScrollView {
                Layout.fillWidth: true; Layout.fillHeight: true; clip: true
                ColumnLayout {
                    width: parent.width
                    Repeater {
                        objectName: "moduleResults"
                        model: browser.inventory.packages.filter(function(item) {
                            return JSON.stringify([item.id, item.name, item.description, item.offers, item.requires]).toLowerCase().indexOf(browser.query) >= 0
                        })
                        delegate: ItemDelegate {
                            id: packageCard
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 76
                            highlighted: browser.selected && browser.selected.id === modelData.id
                            background: Rectangle {
                                radius: 8
                                color: packageCard.highlighted ? "#303030" : packageCard.hovered ? "#252525" : "transparent"
                                border.color: packageCard.highlighted ? "#606060" : "transparent"
                            }
                            onClicked: browser.selected = modelData
                            contentItem: ColumnLayout {
                                Label { text: modelData.name; color: "#ececec"; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true; textFormat: Text.PlainText }
                                Label { text: modelData.description || modelData.id; color: "#a0a0a0"; elide: Text.ElideRight; Layout.fillWidth: true; textFormat: Text.PlainText }
                                Label { text: modelData.diagnostic ? "Manifest needs attention" : modelData.restart_required ? "Installed · Restart required" : "Installed"; font.pixelSize: 11; color: "#8ab4f8" }
                            }
                        }
                    }
                }
            }
            ScrollView {
                visible: !!browser.selected
                Layout.preferredWidth: Math.max(180, browser.width * 0.4)
                Layout.fillHeight: true; clip: true
                ColumnLayout {
                    width: parent.width; spacing: 12
                    Label { text: browser.selected ? browser.selected.id : ""; font.bold: true; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText }
                    Label { text: browser.selected ? browser.selected.description : ""; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText }
                    Label { text: browser.selected ? browser.selected.distribution + " " + browser.selected.version : ""; color: "#a0a0a0"; wrapMode: Text.Wrap; Layout.fillWidth: true; textFormat: Text.PlainText }
                    Label { text: browser.selected ? browser.instancesFor(browser.selected.id) : ""; wrapMode: Text.Wrap; Layout.fillWidth: true; textFormat: Text.PlainText }
                    Label { text: "Provides"; font.bold: true }
                    Label { text: browser.selected ? browser.protocolText(browser.selected.offers) : ""; wrapMode: Text.Wrap; Layout.fillWidth: true; textFormat: Text.PlainText }
                    Label { text: "Requires"; font.bold: true }
                    Label { text: browser.selected ? browser.protocolText(browser.selected.requires) : ""; wrapMode: Text.Wrap; Layout.fillWidth: true; textFormat: Text.PlainText }
                    Label { text: browser.selected ? browser.selected.diagnostic : ""; color: "#f5b65b"; wrapMode: Text.Wrap; Layout.fillWidth: true; textFormat: Text.PlainText }
                    Button {
                        text: "Add to composition"
                        enabled: !browser.working && !!browser.selected && !browser.selected.restart_required
                        onClicked: {
                            instanceId.text = browser.selected.id
                            addBindings.text = JSON.stringify(browser.inventory.bindings, null, 2)
                            addDialog.open()
                        }
                    }
                    Button {
                        text: "Uninstall distribution…"
                        enabled: !browser.working && !!browser.inventory.package_management && !!browser.selected
                        onClicked: browser.perform("uninstall", {distribution: browser.selected.distribution, version: browser.selected.version})
                    }
                }
            }
        }
        ScrollView {
            visible: browser.tab === 1
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            ColumnLayout {
                width: parent.width; spacing: 14
                Repeater {
                    model: browser.inventory.instances
                    delegate: ColumnLayout {
                        required property var modelData
                        Layout.fillWidth: true
                        Label { text: modelData.id; font.bold: true; textFormat: Text.PlainText }
                        Label { text: modelData.package + " · " + modelData.state; color: "#a0a0a0"; textFormat: Text.PlainText }
                        RowLayout {
                            Button {
                                text: modelData.enabled === false ? "Enable" : "Disable"
                                enabled: !browser.working
                                onClicked: browser.edit({upsert: [{id: modelData.id, package: modelData.package, enabled: modelData.enabled === false, options: modelData.options || {}}]})
                            }
                            Button {
                                text: "Remove from composition"
                                enabled: !browser.working
                                onClicked: browser.edit({remove: [modelData.id]})
                            }
                        }
                    }
                }
                Button { text: "Replace packages…"; enabled: !browser.working; onClicked: browser.replacementRequested() }
                Label { text: "Bindings (advanced)"; font.bold: true }
                TextArea {
                    id: bindingsEditor
                    Layout.fillWidth: true; Layout.preferredHeight: 120
                    text: JSON.stringify(browser.inventory.bindings, null, 2)
                    wrapMode: TextEdit.Wrap; selectByMouse: true
                    background: Rectangle { color: "#222222"; radius: 8; border.color: "#404040" }
                }
                Button {
                    text: "Apply bindings"; enabled: !browser.working
                    onClicked: { try { browser.edit({bindings: JSON.parse(bindingsEditor.text)}) } catch (error) { browser.message = error.toString() } }
                }
            }
        }
        RowLayout {
            visible: !!browser.inventory.unsaved
            Label { text: "Live composition has unsaved changes."; color: "#f5b65b" }
            Button { text: "Retry save"; enabled: !browser.working; onClicked: browser.edit({retry_save: true}) }
        }
        ScrollView {
            Layout.fillWidth: true
            Layout.preferredHeight: browser.working ? 24 : 80
            visible: browser.working || browser.message.length > 0
            clip: true
            TextArea {
                text: browser.working ? "Working…" : browser.message
                width: parent.width
                readOnly: true; selectByMouse: true
                color: "#b8c9e5"; wrapMode: TextEdit.Wrap
            }
        }
    }
}
