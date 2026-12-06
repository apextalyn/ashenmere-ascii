import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: brand
    objectName: "emptyBrand"
    required property QtObject artwork
    property real pixelRatio: 1
    property bool showArtwork
    property bool loading
    property bool animateArtwork
    signal openRequested()
    width: parent.width - 20
    ColumnLayout {
        id: composition
        anchors.centerIn: parent
        spacing: brand.height < 420 ? 8 : 12
        Image {
            id: ring
            objectName: "emptyAnimation"
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Math.min(brand.width, 500)
            Layout.preferredHeight: Math.max(60, Math.min(brand.height - identity.implicitHeight
                                                        - composition.spacing - 24, 326))
            source: brand.artwork.frameUrl
            cache: false
            function syncArtwork() {
                brand.artwork.viewport(width, height, brand.pixelRatio, brand.showArtwork)
            }
            onWidthChanged: syncArtwork()
            onHeightChanged: syncArtwork()
            Connections {
                target: brand
                function onPixelRatioChanged() { ring.syncArtwork() }
                function onShowArtworkChanged() { ring.syncArtwork() }
            }
            Binding {
                target: brand.artwork
                property: "animating"
                value: brand.animateArtwork
            }
        }
        ColumnLayout {
            id: identity
            Layout.alignment: Qt.AlignHCenter
            spacing: composition.spacing
            Label {
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 5
                text: "ASHENMERE"
                font.pixelSize: 23
                font.weight: Font.DemiBold
                font.letterSpacing: 4.8
            }
            Label {
                Layout.alignment: Qt.AlignHCenter
                text: "ASCII"
                color: palette.light
                font.pixelSize: 12
                font.letterSpacing: 3
            }
            Rectangle {
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: 235
                implicitHeight: 1
                color: "#353437"
            }
            Label {
                Layout.alignment: Qt.AlignHCenter
                text: "Convert media to ASCII art"
                font.pixelSize: 13
            }
            Label {
                Layout.alignment: Qt.AlignHCenter
                text: "IMAGES · GIFs · VIDEO"
                color: palette.light
                font.pixelSize: 12
                font.letterSpacing: 0.9
            }
            Button {
                objectName: "emptyOpenMedia"
                Layout.alignment: Qt.AlignHCenter
                text: brand.loading ? "Opening media…" : "Open or drop media here"
                enabled: !brand.loading
                flat: true
                onClicked: brand.openRequested()
            }
        }
    }
}
