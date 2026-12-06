import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts

ApplicationWindow {
    id: window
    required property QtObject studio
    property QtObject chrome: null
    readonly property var work: studio.state
    readonly property var values: studio.values
    property string interfaceFont: "Segoe UI"
    property bool allowClose: false
    property bool closingWorkspace: false
    property bool advanced: false
    readonly property color obsidian: "#0e0e10"
    readonly property color charcoal: "#18181b"
    readonly property color graphite: "#242326"
    readonly property color ash: "#353437"
    readonly property color fieldOutline: "#767077"
    readonly property color smoke: "#b4aea5"
    readonly property color ivory: "#e6e1da"
    readonly property color caution: "#d2ad8d"
    readonly property string mono: "Consolas"
    readonly property string extension: work.format === "APNG" ? "png" : work.format.toLowerCase()

    title: "Ashenmere ASCII"
    width: 1080
    height: 850
    minimumWidth: 670
    minimumHeight: 500
    color: obsidian
    font.family: interfaceFont
    font.pixelSize: 13
    palette.window: obsidian
    palette.windowText: ivory
    palette.base: graphite
    palette.text: ivory
    palette.button: graphite
    palette.buttonText: ivory
    palette.highlight: ash
    palette.highlightedText: ivory
    palette.mid: ash
    palette.dark: ash
    palette.light: smoke

    onClosing: function(close) {
        close.accepted = allowClose
        if (!allowClose && !closingWorkspace) {
            if (work.busy)
                closeDialog.open()
            else
                window.beginShutdown()
        }
    }
    function beginShutdown() {
        closingWorkspace = true
        studio.shutdown()
    }
    Connections {
        target: studio
        function onReadyToClose() {
            window.allowClose = true
            window.close()
        }
        function onMigrationNeeded(notes) {
            migrationText.text = notes
            migrationDialog.open()
        }
    }

    component Caption: Label {
        color: window.smoke
        font.pixelSize: 13
        textFormat: Text.PlainText
    }
    component SectionTitle: Caption {
        font.weight: Font.DemiBold
        font.letterSpacing: 0.5
    }
    component Rule: Rectangle {
        Layout.fillWidth: true
        implicitHeight: 1
        color: window.ash
    }
    component ActionButton: Button {
        id: button
        property bool primary: false
        property bool quiet: false
        property bool selected: false
        property bool outlined: false
        implicitHeight: 33
        leftPadding: 11
        rightPadding: 11
        spacing: 7
        icon.width: 15
        icon.height: 15
        icon.color: primary || selected ? window.obsidian : window.ivory
        palette.buttonText: primary || selected ? window.obsidian : quiet ? window.smoke : window.ivory
        font.weight: primary || selected ? Font.DemiBold : Font.Medium
        opacity: enabled ? 1 : 0.45
        background: Rectangle {
            radius: 7
            border.width: button.visualFocus || button.outlined ? 1 : 0
            border.color: button.visualFocus ? window.smoke : window.ash
            color: button.primary || button.selected ? (button.down ? "#b8b3ab" : button.hovered ? "#f4efe8" : window.ivory)
                : button.down ? "#403e41" : button.hovered ? window.ash
                : button.quiet ? "transparent" : window.graphite
        }
    }
    component Choice: ComboBox {
        id: choice
        property string chosen
        property int popupMinimumWidth: 0
        currentIndex: model ? model.indexOf(chosen) : -1
        implicitWidth: 150
        implicitHeight: 33
        leftPadding: 9
        rightPadding: 26
        flat: true
        popup.width: Math.max(width, popupMinimumWidth)
        background: Rectangle {
            radius: 6
            color: choice.hovered ? "#2c2b2e" : window.graphite
            border.width: 1
            border.color: choice.visualFocus ? window.ivory : window.fieldOutline
        }
        indicator: Image {
            x: choice.width - 20
            y: (choice.height - height) / 2
            width: 11
            height: 11
            source: "../assets/chevron.svg"
        }
        contentItem: Label {
            text: choice.displayText
            color: window.ivory
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        delegate: ItemDelegate {
            required property string modelData
            required property int index
            width: choice.popup.width
            text: modelData
            highlighted: choice.highlightedIndex === index
        }
        popup.background: Rectangle {
            color: window.graphite
            border.color: window.ash
            radius: 6
        }
    }
    component CaptionButton: ActionButton {
        id: captionButton
        property bool nativeHover: false
        property bool nativePressed: false
        Layout.preferredWidth: 35
        Layout.preferredHeight: 32
        display: AbstractButton.IconOnly
        icon.width: 13
        icon.height: 13
        icon.color: window.ivory
        ToolTip.visible: hovered
        ToolTip.delay: 600
        ToolTip.text: text
        background: Rectangle {
            radius: 6
            color: captionButton.down || captionButton.nativePressed ? window.ash
                : captionButton.hovered || captionButton.nativeHover ? window.graphite : "transparent"
            border.width: captionButton.visualFocus ? 1 : 0
            border.color: window.smoke
        }
    }
    component SettingChoice: RowLayout {
        id: control
        required property string label
        required property string key
        required property var options
        property bool workspaceChoice: false
        property int popupMinimumWidth: 0
        spacing: 8
        Layout.fillWidth: true
        Caption { text: control.label; color: window.ivory; Layout.fillWidth: true }
        Choice {
            objectName: control.key + "Choice"
            Accessible.name: control.label
            Layout.preferredWidth: Math.min(204, Math.round(settingsColumn.width * 0.64))
            Layout.minimumWidth: 100
            model: control.options
            popupMinimumWidth: control.popupMinimumWidth
            chosen: String(control.workspaceChoice ? window.work[control.key] : window.values[control.key])
            onActivated: index => {
                if (control.workspaceChoice)
                    window.studio.select(control.key, textAt(index))
                else
                    window.studio.edit(control.key, textAt(index))
            }
        }
    }
    component SettingEditor: TextField {
        id: editor
        required property string key
        property bool compact: false
        readonly property string storedText: String(window.values[key])
        objectName: key + "Field"
        implicitHeight: compact ? 29 : 31
        selectByMouse: true
        leftPadding: 8
        rightPadding: 8
        horizontalAlignment: compact ? Text.AlignRight : Text.AlignLeft
        color: window.ivory
        font.family: key === "custom" ? window.interfaceFont : window.mono
        background: Rectangle {
            radius: 6
            color: window.graphite
            border.width: 1
            border.color: editor.activeFocus ? window.ivory : window.fieldOutline
        }
        text: storedText
        onEditingFinished: if (text !== storedText) window.studio.edit(key, text)
        Keys.onEscapePressed: text = Qt.binding(() => editor.storedText)
    }
    component Field: GridLayout {
        id: control
        required property string label
        required property string key
        property bool inline: false
        columns: inline ? 2 : 1
        rowSpacing: 3
        columnSpacing: 8
        Layout.fillWidth: true
        Caption { text: control.label; color: window.ivory; Layout.fillWidth: control.inline }
        SettingEditor {
            key: control.key
            Accessible.name: control.label
            compact: control.inline
            Layout.fillWidth: !control.inline
            Layout.minimumWidth: 44
            Layout.preferredWidth: control.inline ? 77 : 70
        }
    }
    component Track: Slider {
        id: track
        property real thumbSize: 14
        implicitHeight: 24
        leftPadding: thumbSize / 2
        rightPadding: thumbSize / 2
        hoverEnabled: true
        background: Rectangle {
            x: track.leftPadding
            y: (track.height - height) / 2
            width: track.availableWidth
            height: 3
            radius: 2
            color: window.ash
            Rectangle {
                width: track.visualPosition * parent.width
                height: parent.height
                radius: parent.radius
                color: track.pressed || track.hovered ? window.ivory : window.smoke
            }
        }
        handle: Rectangle {
            x: track.leftPadding + track.visualPosition * track.availableWidth - width / 2
            y: (track.height - height) / 2
            width: track.thumbSize
            height: width
            radius: width / 2
            color: window.ivory
            border.width: track.visualFocus ? 2 : 0
            border.color: window.smoke
        }
    }
    component Tone: RowLayout {
        id: control
        required property string label
        required property string key
        required property real low
        required property real high
        spacing: 8
        Layout.fillWidth: true
        Caption {
            text: control.label
            color: window.ivory
            Layout.preferredWidth: 68
        }
        Track {
            objectName: control.key + "Slider"
            Layout.fillWidth: true
            Accessible.name: control.label
            from: control.low
            to: control.high
            stepSize: 0.01
            value: Number.isFinite(Number(window.values[control.key])) ? Number(window.values[control.key]) : control.low
            onMoved: window.studio.edit(control.key, Math.round(value * 1000) / 1000)
        }
        SettingEditor {
            key: control.key
            compact: true
            Layout.preferredWidth: 62
            Accessible.name: control.label + " value"
        }
    }
    component Flag: CheckBox {
        id: box
        required property string key
        checked: Boolean(window.values[key])
        leftPadding: 0
        topPadding: 1
        bottomPadding: 1
        spacing: 8
        implicitHeight: 23
        indicator: Rectangle {
            x: box.leftPadding
            y: (box.height - height) / 2
            implicitWidth: 14
            implicitHeight: 14
            radius: 3
            color: box.hovered ? window.ash : window.graphite
            border.color: box.activeFocus || box.checked ? window.ivory : window.smoke
            Text {
                anchors.centerIn: parent
                visible: box.checked
                text: "✓"
                font.pixelSize: 11
                color: window.ivory
            }
        }
        onToggled: window.studio.edit(key, checked)
    }

    FileDialog {
        id: mediaDialog
        title: "Open media"
        nameFilters: [studio.mediaFilter, "All files (*)"]
        onAccepted: studio.openMedia(selectedFile)
    }
    FileDialog {
        id: projectDialog
        title: "Open project"
        nameFilters: ["Ashenmere ASCII project (*.json)"]
        onAccepted: studio.openProject(selectedFile)
    }
    FileDialog {
        id: saveDialog
        title: "Save project"
        nameFilters: ["Ashenmere ASCII project (*.json)"]
        defaultSuffix: "json"
        fileMode: FileDialog.SaveFile
        onAccepted: studio.saveProject(selectedFile)
    }
    FileDialog {
        id: exportDialog
        title: "Export ASCII"
        nameFilters: [work.format + " (*." + window.extension + ")"]
        defaultSuffix: window.extension
        fileMode: FileDialog.SaveFile
        onAccepted: studio.exportTo(selectedFile)
    }
    ColorDialog {
        id: backgroundDialog
        title: "Background color"
        onAccepted: studio.edit("background", selectedColor.toString())
    }
    Dialog {
        id: closeDialog
        objectName: "closeConfirmation"
        anchors.centerIn: Overlay.overlay
        title: "Cancel and close?"
        modal: true
        standardButtons: Dialog.Yes | Dialog.No
        Label { text: "The current operation will stop." }
        onAccepted: window.beginShutdown()
    }
    Dialog {
        id: migrationDialog
        anchors.centerIn: Overlay.overlay
        title: "Update saved project?"
        modal: true
        standardButtons: Dialog.Ok | Dialog.Cancel
        Label { id: migrationText; width: 380; wrapMode: Text.Wrap; textFormat: Text.PlainText }
        onAccepted: studio.confirmMigration(true)
        onRejected: studio.confirmMigration(false)
    }
    CropDialog { id: cropDialog; studio: window.studio }

    Menu {
        id: projectMenu
        y: projectButton.height + 4
        x: projectButton.width - width
        parent: projectButton
        MenuItem { text: "Open project…"; onTriggered: projectDialog.open() }
        MenuItem { text: "Save project…"; enabled: work.loaded && !work.loading; onTriggered: saveDialog.open() }
        MenuSeparator {}
        MenuItem { text: "Reset settings"; onTriggered: studio.reset() }
    }
    Shortcut { sequences: [StandardKey.Open]; onActivated: mediaDialog.open() }
    Shortcut { sequences: [StandardKey.Save]; enabled: work.loaded && !work.loading; onActivated: saveDialog.open() }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        anchors.topMargin: 8
        anchors.bottomMargin: 4
        spacing: 9

        RowLayout {
            objectName: "windowCaption"
            property bool hitEnabled: !projectMenu.visible && !closeDialog.visible
                && !migrationDialog.visible && !cropDialog.visible
            Layout.fillWidth: true
            Layout.preferredHeight: 40
            spacing: 9
            Image {
                Layout.preferredWidth: 31
                Layout.preferredHeight: 31
                source: "../assets/ashenmere-small.svg"
            }
            ColumnLayout {
                spacing: 0
                Label {
                    text: "ASHENMERE"
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    font.letterSpacing: 3
                    color: window.ivory
                }
                Caption { text: "ASCII"; font.pixelSize: 10; font.letterSpacing: 1.6 }
            }
            Item { Layout.fillWidth: true }
            ActionButton {
                id: projectButton
                objectName: "projectButton"
                quiet: true
                text: "Project"
                icon.source: "../assets/settings.svg"
                onClicked: projectMenu.open()
            }
            RowLayout {
                visible: window.chrome !== null
                spacing: 1
                CaptionButton {
                    objectName: "minimizeWindow"
                    text: "Minimize"
                    icon.source: "../assets/window-minimize.svg"
                    onClicked: window.showMinimized()
                }
                CaptionButton {
                    objectName: "maximizeWindow"
                    readonly property bool maximized: window.visibility === Window.Maximized
                        || window.visibility === Window.FullScreen
                    text: maximized ? "Restore" : "Maximize"
                    icon.source: maximized ? "../assets/window-restore.svg" : "../assets/window-maximize.svg"
                    nativeHover: window.chrome ? window.chrome.maximizeHovered : false
                    nativePressed: window.chrome ? window.chrome.maximizePressed : false
                    onClicked: maximized ? window.showNormal() : window.showMaximized()
                }
                CaptionButton {
                    objectName: "closeWindow"
                    text: "Close"
                    icon.source: "../assets/window-close.svg"
                    onClicked: window.close()
                }
            }
        }
        Rule {}
        RowLayout {
            Layout.fillWidth: true
            spacing: 9
            ActionButton {
                objectName: "openMedia"
                text: "Open media"
                icon.source: "../assets/folder.svg"
                Layout.preferredHeight: 40
                onClicked: mediaDialog.open()
            }
            ColumnLayout {
                spacing: 1
                Layout.fillWidth: true
                Label {
                    Layout.fillWidth: true
                    text: work.loading ? "Opening media…" : work.name
                    textFormat: Text.PlainText
                    elide: Text.ElideMiddle
                    color: window.ivory
                }
                Caption {
                    Layout.fillWidth: true
                    text: work.info.replace("\n", " · ")
                    elide: Text.ElideRight
                }
            }
            ActionButton {
                objectName: "exportButton"
                text: "Export"
                primary: true
                enabled: work.valid
                icon.source: "../assets/export.svg"
                Layout.preferredHeight: 40
                onClicked: exportDialog.open()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 12
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumWidth: 290
                spacing: 6
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    spacing: 4
                    Repeater {
                        model: ["Original", "ASCII", "Compare"]
                        ActionButton {
                            required property string modelData
                            objectName: modelData + "Tab"
                            text: modelData
                            enabled: work.loaded && !work.loading
                            selected: work.mode === modelData
                            Accessible.checkable: true
                            Accessible.checked: selected
                            quiet: true
                            Layout.preferredHeight: 28
                            onClicked: studio.select("mode", modelData)
                        }
                    }
                }
                Rectangle {
                    id: preview
                    readonly property real pixelRatio: Math.max(1, Screen.devicePixelRatio)
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 120
                    color: "#0a0a0b"
                    border.color: drop.containsDrag ? window.ivory : window.graphite
                    radius: 8
                    clip: true

                    function updateViewport() {
                        studio.viewport((width - 18) * pixelRatio, (height - 18) * pixelRatio)
                    }
                    onWidthChanged: updateViewport()
                    onHeightChanged: updateViewport()
                    onPixelRatioChanged: updateViewport()

                    Flickable {
                        id: pan
                        anchors.fill: parent
                        anchors.margins: 1
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        flickableDirection: Flickable.AutoFlickIfNeeded
                        interactive: work.loaded && work.zoom !== "Fit"
                        contentWidth: Math.max(width, frame.width)
                        contentHeight: Math.max(height, frame.height)
                        property bool recenter: true
                        property string zoom: work.zoom
                        property string sourceName: work.name
                        onZoomChanged: recenter = true
                        onSourceNameChanged: recenter = true
                        function centerFrame() {
                            contentX = Math.max(0, (contentWidth - width) / 2)
                            contentY = Math.max(0, (contentHeight - height) / 2)
                            recenter = false
                        }
                        Image {
                            id: frame
                            objectName: "previewFrame"
                            anchors.centerIn: parent
                            source: studio.previewUrl
                            cache: false
                            fillMode: work.zoom === "Fit" ? Image.PreserveAspectFit : Image.Stretch
                            width: work.zoom === "Fit" ? pan.width - 16 : implicitWidth * (work.zoom === "200%" ? 2 : 1) / preview.pixelRatio
                            height: work.zoom === "Fit" ? pan.height - 16 : implicitHeight * (work.zoom === "200%" ? 2 : 1) / preview.pixelRatio
                            smooth: work.zoom === "Fit"
                            onStatusChanged: if (status === Image.Ready && pan.recenter) Qt.callLater(pan.centerFrame)
                            Rectangle {
                                visible: work.mode === "Compare" && frame.status === Image.Ready
                                width: 1
                                height: frame.paintedHeight
                                anchors.centerIn: parent
                                color: "#8aa39e96"
                            }
                        }
                        ScrollBar.horizontal: ScrollBar { policy: pan.interactive ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
                        ScrollBar.vertical: ScrollBar { policy: pan.interactive ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }
                    }
                    Brand {
                        anchors.centerIn: parent
                        height: parent.height
                        visible: !work.loaded
                        loading: work.loading
                        artwork: studio.artwork
                        pixelRatio: preview.pixelRatio
                        showArtwork: visible && !loading && !window.closingWorkspace
                            && window.visible && window.visibility !== Window.Minimized
                        animateArtwork: showArtwork
                            && (!window.chrome || window.chrome.animationsEnabled)
                        onOpenRequested: mediaDialog.open()
                    }
                    DropArea {
                        id: drop
                        anchors.fill: parent
                        onDropped: function(event) {
                            if (event.hasUrls && event.urls.length > 0) {
                                let file = event.urls[0]
                                if (file.toString().toLowerCase().endsWith(".json"))
                                    studio.openProject(file)
                                else
                                    studio.openMedia(file)
                                event.acceptProposedAction()
                            }
                        }
                    }
                }
                RowLayout {
                    visible: work.animated
                    Layout.fillWidth: true
                    spacing: 5
                    ActionButton {
                        objectName: "restartButton"
                        quiet: true
                        Accessible.name: "Restart"
                        icon.source: "../assets/restart.svg"
                        Layout.preferredHeight: 30
                        ToolTip.visible: hovered
                        ToolTip.delay: 550
                        ToolTip.text: Accessible.name
                        onClicked: studio.seek(0)
                    }
                    ActionButton {
                        objectName: "playButton"
                        quiet: true
                        Accessible.name: work.playing ? "Pause" : "Play"
                        icon.source: work.playing ? "../assets/pause.svg" : "../assets/play.svg"
                        Layout.preferredHeight: 30
                        ToolTip.visible: hovered
                        ToolTip.delay: 550
                        ToolTip.text: Accessible.name
                        onClicked: studio.toggle()
                    }
                    Track {
                        objectName: "seekBar"
                        Layout.fillWidth: true
                        Accessible.name: "Playback position"
                        thumbSize: 8
                        to: Math.max(0.001, studio.timeline.end)
                        value: studio.timeline.position
                        enabled: !work.loading && studio.timeline.end > 0
                        onMoved: studio.seek(value)
                    }
                    Caption {
                        text: studio.timeline.position.toFixed(2) + " / " + studio.timeline.duration.toFixed(2) + " s"
                        font.family: window.mono
                    }
                }
                RowLayout {
                    visible: work.loaded
                    Layout.fillWidth: true
                    spacing: 5
                    Caption { Layout.fillWidth: true; text: work.grid }
                    ActionButton {
                        objectName: "cropButton"
                        quiet: true
                        text: "Crop"
                        enabled: !work.loading
                        onClicked: cropDialog.start()
                    }
                    ActionButton {
                        quiet: true
                        visible: Boolean(values.crop)
                        text: "Reset crop"
                        onClicked: studio.edit("crop", "")
                    }
                    Choice {
                        Accessible.name: "Preview zoom"
                        Layout.preferredWidth: 76
                        Layout.preferredHeight: 28
                        model: ["Fit", "100%", "200%"]
                        chosen: work.zoom
                        onActivated: index => studio.select("zoom", textAt(index))
                    }
                }
                ColumnLayout {
                    visible: work.busy
                    Layout.fillWidth: true
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            spacing: 2
                            Label {
                                objectName: "exportStatus"
                                Layout.fillWidth: true
                                text: work.exportStatus
                                textFormat: Text.PlainText
                                color: window.ivory
                                elide: Text.ElideRight
                            }
                            Caption {
                                Layout.fillWidth: true
                                visible: work.progressText !== ""
                                text: work.progressText
                                font.family: window.mono
                                elide: Text.ElideRight
                            }
                        }
                        ActionButton {
                            objectName: "cancelExportButton"
                            text: work.cancelling ? "Cancelling…" : "Cancel"
                            outlined: true
                            enabled: !work.cancelling
                            onClicked: studio.cancel()
                        }
                    }
                    ProgressBar {
                        id: exportProgress
                        objectName: "exportProgress"
                        Accessible.name: "Export progress"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 5
                        indeterminate: work.progress < 0
                        value: Math.max(0, work.progress)
                        background: Rectangle { radius: 2.5; color: window.ash }
                        contentItem: Item {
                            id: progressTrack
                            clip: true
                            Rectangle {
                                visible: !exportProgress.indeterminate
                                height: parent.height
                                width: exportProgress.visualPosition * parent.width
                                radius: height / 2
                                color: window.ivory
                                Behavior on width {
                                    enabled: exportProgress.visible && exportProgress.value > 0
                                    NumberAnimation { duration: 110; easing.type: Easing.OutCubic }
                                }
                            }
                            Rectangle {
                                visible: exportProgress.indeterminate
                                height: parent.height
                                width: parent.width * 0.22
                                radius: height / 2
                                color: window.smoke
                                NumberAnimation on x {
                                    running: exportProgress.visible && exportProgress.indeterminate
                                    loops: Animation.Infinite
                                    from: -progressTrack.width * 0.22
                                    to: progressTrack.width
                                    duration: 1100
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.preferredWidth: Math.max(235, Math.min(352, Math.round(window.width * 0.36)))
                Layout.fillHeight: true
                color: window.charcoal
                radius: 9
                clip: true
                RowLayout {
                    id: sectionNavigation
                    visible: window.height < 730 || window.advanced
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.margins: 8
                    spacing: 5
                    ActionButton {
                        objectName: "appearanceJump"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 30
                        text: "Appearance"
                        onClicked: settingsScroll.showSection(appearanceTitle)
                    }
                    ActionButton {
                        objectName: "outputJump"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 30
                        text: "Output"
                        onClicked: settingsScroll.showSection(outputTitle)
                    }
                }
                ScrollView {
                    id: settingsScroll
                    objectName: "settingsScroll"
                    anchors.fill: parent
                    anchors.margins: 1
                    anchors.topMargin: sectionNavigation.visible ? 44 : 1
                    contentWidth: availableWidth
                    ScrollBar.vertical.policy: sectionNavigation.visible ? ScrollBar.AlwaysOn : ScrollBar.AsNeeded
                    ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                    function showSection(section) {
                        let flick = contentItem
                        let top = section.mapToItem(flick.contentItem, 0, 0).y
                        flick.contentY = Math.max(0, Math.min(top - 10, flick.contentHeight - flick.height))
                    }
                    Connections {
                        target: window
                        function onActiveFocusItemChanged() {
                            let focused = window.activeFocusItem
                            let ancestor = focused
                            while (ancestor && ancestor !== settingsColumn)
                                ancestor = ancestor.parent
                            if (!ancestor)
                                return
                            let flick = settingsScroll.contentItem
                            let top = focused.mapToItem(flick.contentItem, 0, 0).y
                            let trailing = top + focused.height - flick.height + 8
                            if (top < flick.contentY)
                                flick.contentY = Math.max(0, top - 8)
                            else if (trailing > flick.contentY)
                                flick.contentY = Math.min(flick.contentHeight - flick.height, trailing)
                        }
                    }
                    ColumnLayout {
                        id: settingsColumn
                        readonly property bool timedOutput: work.animated && work.format !== "TXT" && work.format !== "PNG"
                        width: settingsScroll.availableWidth - 24
                        x: 12
                        y: 10
                        spacing: 4
                        SectionTitle { id: appearanceTitle; text: "APPEARANCE" }
                        SettingChoice { label: "Characters"; key: "ramp"; options: studio.ramps }
                        Field { label: "Columns"; key: "columns"; inline: true }
                        Field { label: "Font ratio"; key: "font_ratio"; inline: true }
                        Field { label: "Luminance"; key: "luminance"; inline: true }
                        SettingChoice { label: "Color"; key: "color"; options: studio.colors }
                        Tone { label: "Brightness"; key: "brightness"; low: -1; high: 1 }
                        Tone { label: "Contrast"; key: "contrast"; low: 0.1; high: 3 }
                        RowLayout {
                            Layout.fillWidth: true
                            Caption { Layout.fillWidth: true; text: "Background"; color: window.ivory }
                            ActionButton {
                                objectName: "backgroundButton"
                                text: String(values.background).toUpperCase()
                                Accessible.name: "Background " + text
                                contentItem: RowLayout {
                                    spacing: 7
                                    Rectangle {
                                        objectName: "backgroundSwatch"
                                        Layout.preferredWidth: 16
                                        Layout.preferredHeight: 16
                                        radius: 3
                                        color: values.background
                                        border.color: window.smoke
                                    }
                                    Label { text: String(values.background).toUpperCase(); font.family: window.mono }
                                }
                                onClicked: {
                                    backgroundDialog.selectedColor = values.background
                                    backgroundDialog.open()
                                }
                            }
                        }
                        Flag {
                            visible: work.format !== "MP4" && work.format !== "TXT"
                            text: "Transparent background"
                            key: "transparent"
                        }
                        Rule {}
                        ActionButton {
                            objectName: "advancedButton"
                            Layout.fillWidth: true
                            quiet: true
                            text: "Advanced"
                            Accessible.checkable: true
                            Accessible.checked: window.advanced
                            contentItem: RowLayout {
                                Caption { Layout.fillWidth: true; text: "Advanced"; color: window.ivory }
                                Image {
                                    Layout.preferredWidth: 11
                                    Layout.preferredHeight: 11
                                    rotation: window.advanced ? 180 : 0
                                    source: "../assets/chevron.svg"
                                }
                            }
                            onClicked: window.advanced = !window.advanced
                        }
                        ColumnLayout {
                            objectName: "advancedSettings"
                            Layout.fillWidth: true
                            visible: window.advanced
                            Tone { label: "Gamma"; key: "gamma"; low: 0.1; high: 4 }
                            Tone { label: "Saturation"; key: "saturation"; low: 0; high: 3 }
                            Tone { label: "Sharpness"; key: "sharpen"; low: 0; high: 2 }
                            Flag { text: "Invert image"; key: "invert" }
                            Field { label: "Custom characters"; key: "custom" }
                            SettingChoice { label: "Framing"; key: "fit"; options: ["Contain", "Cover"] }
                        }
                        Rule {}
                        SectionTitle { id: outputTitle; text: "OUTPUT" }
                        SettingChoice {
                            label: "Size"
                            key: "canvas"
                            workspaceChoice: true
                            options: studio.canvases
                            popupMinimumWidth: 230
                        }
                        SettingChoice {
                            label: "Format"
                            key: "format"
                            workspaceChoice: true
                            options: work.formats
                        }
                        RowLayout {
                            visible: work.canvas === "Custom"
                            Field { key: "width"; label: "Width" }
                            Field { key: "height"; label: "Height" }
                        }
                        Caption {
                            objectName: "outputSummary"
                            visible: work.summary !== ""
                            Layout.fillWidth: true
                            text: work.summary
                            wrapMode: Text.Wrap
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            visible: work.loaded && work.format === "MP4"
                            columns: width >= 296 ? 2 : 1
                            columnSpacing: 16
                            rowSpacing: 4
                            Flag {
                                objectName: "sourceAudio"
                                visible: work.hasAudio && values.loop !== "Ping-pong"
                                text: "Source audio"
                                key: "keep_audio"
                            }
                            Flag {
                                objectName: "hardwareEncoding"
                                text: "Hardware encoding"
                                key: "hardware_encode"
                            }
                        }
                        ColumnLayout {
                            visible: settingsColumn.timedOutput
                            Layout.fillWidth: true
                            spacing: 5
                            RowLayout {
                                Layout.fillWidth: true
                                Field { key: "start"; label: "Start (s)" }
                                Field { key: "seconds"; label: "Duration (s)" }
                                Field { key: "fps"; label: "FPS" }
                            }
                            SettingChoice { label: "Loop"; key: "loop"; options: ["Repeat", "Ping-pong"] }
                        }
                        RowLayout {
                            visible: work.loaded
                            Layout.fillWidth: true
                            ActionButton {
                                objectName: "fullSource"
                                visible: settingsColumn.timedOutput
                                text: "Use full source"
                                enabled: !work.loading && !work.busy
                                onClicked: studio.fullSource()
                            }
                            ActionButton {
                                objectName: "copyAscii"
                                text: "Copy ASCII"
                                enabled: !work.busy && !work.loading
                                onClicked: studio.copyAscii()
                            }
                        }
                        Caption {
                            Layout.fillWidth: true
                            visible: work.warning !== ""
                            color: window.caution
                            wrapMode: Text.Wrap
                            text: work.warning
                        }
                        Item { implicitHeight: 10 }
                    }
                }
            }
        }
        Rule {}
        RowLayout {
            Layout.fillWidth: true
            Layout.preferredHeight: 21
            Caption { text: "Natural Engine" }
            Caption {
                id: operationStatus
                objectName: "operationStatus"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                elide: Text.ElideRight
                text: work.busy ? "" : work.status
                color: work.status.startsWith("Could not ") || work.status.startsWith("Import failed:")
                    ? window.caution : window.smoke
                ToolTip {
                    id: statusTip
                    visible: statusHover.hovered && operationStatus.truncated
                    delay: 500
                    text: operationStatus.text
                    width: Math.min(440, implicitWidth)
                    contentItem: Label {
                        text: statusTip.text
                        textFormat: Text.PlainText
                        wrapMode: Text.WrapAnywhere
                    }
                }
                HoverHandler { id: statusHover }
            }
            Caption {
                visible: text !== ""
                text: [work.backend, work.encoder.replace("CPU / ", "")].filter(value => value !== "").join(" · ")
            }
        }
    }
}
