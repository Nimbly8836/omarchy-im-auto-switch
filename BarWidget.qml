import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "SafeText.js" as SafeText

BarWidget {
  id: root
  moduleName: "leat_lk.im-auto-switch"

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  readonly property var imService: bar && bar.shell && typeof bar.shell.serviceFor === "function"
    ? bar.shell.serviceFor("leat_lk.im-auto-switch")
    : null

  // Preview properties allow `omarchy agent look plugin --set ...` to render
  // every state cleanly without a running service.
  property bool previewEnabled: true
  property bool previewChinese: false
  property bool previewRuleActive: false
  property string previewRuleType: "process"
  property string previewRuleDetail: "yazi"
  property string previewWindowClass: "org.omarchy.herdr"
  property string previewTerminalProcess: "yazi"
  property bool previewIsTerminal: true
  property bool previewWillRestore: true
  property bool previewFcitxAvailable: true
  property string previewCurrentIm: ""
  property string previewCurrentImName: ""
  property string previewCurrentImLabel: ""
  property string previewPreferredIm: ""
  property string previewEnglishIm: ""
  property string previewRestoreTargetName: ""
  property var previewAvailableIms: []
  property bool popupOpen: false

  function close() {
    popupOpen = false
  }

  onPopupOpenChanged: {
    if (popupOpen && root.imService) root.imService.refreshIms()
  }

  readonly property bool autoEnabled: imService ? imService.enabled : previewEnabled
  readonly property bool restoreOnLeave: imService ? imService.restoreOnLeave : true
  readonly property bool detectPasswordPrompt: imService ? imService.detectPasswordPrompt : true
  readonly property bool isolateTerminalTabs: imService ? imService.isolateTerminalTabs : true
  readonly property bool fcitxAvailable: imService ? imService.fcitxAvailable : previewFcitxAvailable
  readonly property bool isChinese: imService ? imService.isChinese : previewChinese
  readonly property string currentIm: imService
    ? imService.currentIm
    : (previewCurrentIm || (previewChinese ? "pinyin" : "keyboard-us"))
  readonly property string currentImName: imService ? imService.currentImName : previewCurrentImName
  readonly property string currentImLabel: imService ? imService.currentImLabel : previewCurrentImLabel
  readonly property var availableIms: imService ? imService.availableIms : previewAvailableIms
  readonly property string preferredIm: imService ? imService.preferredIm : previewPreferredIm
  readonly property string englishIm: imService ? imService.englishIm : previewEnglishIm
  readonly property string restoreTargetName: imService ? imService.restoreTargetName : previewRestoreTargetName
  readonly property string windowClass: imService ? imService.windowClass : previewWindowClass
  readonly property bool isTerminal: imService ? imService.isTerminal : previewIsTerminal
  readonly property string terminalProcess: imService ? imService.terminalProcess : previewTerminalProcess
  readonly property bool ruleActive: imService ? imService.ruleActive : previewRuleActive
  readonly property string ruleType: imService ? imService.ruleType : (previewRuleActive ? previewRuleType : "")
  readonly property string ruleDetail: imService ? imService.ruleDetail : (previewRuleActive ? previewRuleDetail : "")
  readonly property bool willRestore: imService ? imService.willRestore : (previewRuleActive && previewWillRestore)
  readonly property var englishProcesses: imService ? imService.englishProcesses : ["vim", "nvim", "yazi", "sudo", "ssh"]
  readonly property var englishClasses: imService ? imService.englishClasses : ["Bitwarden", "KeePassXC", "pinentry"]

  readonly property int nonEnglishCount: {
    var count = 0
    for (var i = 0; i < availableIms.length; i++) {
      if (availableIms[i] && !availableIms[i].isEnglish) count++
    }
    return count
  }

  readonly property int englishCount: {
    var count = 0
    for (var i = 0; i < availableIms.length; i++) {
      if (availableIms[i] && availableIms[i].isEnglish) count++
    }
    return count
  }

  readonly property bool showImPicker: nonEnglishCount > 1 || englishCount > 1

  readonly property string activeImDisplayName: {
    if (!root.fcitxAvailable) return strings.t("status.noFcitx")
    if (root.isChinese) {
      return root.currentImName || strings.t("status.chinese")
    }
    if (root.englishCount > 1 && root.currentImName) {
      return root.currentImName
    }
    return strings.t("status.english")
  }

  readonly property string pinnedPreferredName: {
    if (!root.preferredIm) return ""
    for (var i = 0; i < root.availableIms.length; i++) {
      var item = root.availableIms[i]
      if (item && item.id === root.preferredIm) return item.name || item.id
    }
    return root.preferredIm
  }

  readonly property bool processInRules: SafeText.containsCaseInsensitive(englishProcesses, terminalProcess)
  readonly property bool classInRules: SafeText.containsCaseInsensitive(englishClasses, windowClass)

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  function formattedRuleText() {
    if (!root.ruleActive || !root.ruleType) return ""
    var detail = SafeText.cleanPlainText(root.ruleDetail, 36)
    if (root.ruleType === "process") return strings.t("rule.process").arg(detail)
    if (root.ruleType === "password_prompt") return strings.t("rule.passwordPrompt")
    if (root.ruleType === "class") return strings.t("rule.class").arg(detail)
    if (root.ruleType === "title") return strings.t("rule.title").arg(detail)
    if (root.ruleType === "layer") return strings.t("rule.layer").arg(detail)
    if (root.ruleType === "session_lock") return strings.t("rule.sessionLock")
    return detail
  }

  readonly property string ruleSummary: formattedRuleText()

  readonly property string barLabel: {
    if (!root.fcitxAvailable) return "\u{F0E06}"
    var base
    if (root.isChinese) {
      base = (root.nonEnglishCount > 1 && root.currentImLabel)
        ? SafeText.sanitizeText(root.currentImLabel, 4)
        : strings.t("bar.labelZh")
    } else {
      base = (root.englishCount > 1 && root.currentImLabel)
        ? SafeText.sanitizeText(root.currentImLabel, 4)
        : strings.t("bar.labelEn")
    }
    if (root.bar && root.bar.vertical) return base
    if (root.autoEnabled && root.ruleActive && !root.isChinese) return "\u{F033E} " + base
    return base
  }

  readonly property string sanitizedTooltip: {
    if (!root.fcitxAvailable) return SafeText.sanitizeText(strings.t("status.noFcitx"), 96)
    var imLabel = root.activeImDisplayName
    var autoLabel = root.autoEnabled ? strings.t("status.autoOn") : strings.t("status.autoOff")
    var top = root.ruleSummary
      ? strings.t("tooltip.withRule").arg(imLabel).arg(autoLabel).arg(root.ruleSummary)
      : strings.t("tooltip.base").arg(imLabel).arg(autoLabel)
    return SafeText.sanitizeText(top + "\n" + strings.t("tooltip.hint"), 180)
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.barLabel
    dimmed: !root.autoEnabled || !root.fcitxAvailable
    tooltipText: root.sanitizedTooltip
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        if (root.imService) root.imService.toggleIm()
      } else if (mouseButton === Qt.MiddleButton) {
        if (root.imService) root.imService.toggleEnabled()
      } else {
        root.popupOpen = !root.popupOpen
      }
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(316))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(10)

      // Header: title + master Auto-Switch toggle
      Item {
        width: parent.width
        height: Math.max(headerTitle.implicitHeight, masterSwitch.implicitHeight)

        PlainText {
          id: headerTitle
          anchors.left: parent.left
          anchors.right: masterSwitch.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          text: strings.t("title")
          font.pixelSize: Style.font.subtitle
          font.bold: true
          elide: Text.ElideRight
        }

        ToggleSwitch {
          id: masterSwitch
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          checked: root.autoEnabled
          foreground: Commons.Color.popups.text
          onToggled: if (root.imService) root.imService.toggleEnabled()
        }
      }

      // Live IM status card
      BorderSurface {
        width: parent.width
        implicitHeight: statusCol.implicitHeight + Style.space(18)
        radius: Style.cornerRadius
        color: root.ruleActive
          ? Style.selectedFillFor(Commons.Color.popups.text, Commons.Color.accent)
          : Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent)
        borderSpec: Border.controlSpec(
          root.ruleActive ? "selected" : "normal",
          Commons.Color.popups.text,
          Commons.Color.accent
        )

        Column {
          id: statusCol
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.margins: Style.space(10)
          spacing: Style.space(6)

          Item {
            width: parent.width
            height: Math.max(imMetaCol.implicitHeight, switchImBtn.implicitHeight)

            Column {
              id: imMetaCol
              anchors.left: parent.left
              anchors.right: switchImBtn.left
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(2)

              PlainText {
                width: parent.width
                text: root.activeImDisplayName
                font.pixelSize: Style.font.subtitle
                font.bold: true
                elide: Text.ElideRight
              }

              PlainText {
                width: parent.width
                text: !root.autoEnabled
                  ? strings.t("status.paused")
                  : (root.ruleActive ? strings.t("status.locked") : strings.t("status.following"))
                font.pixelSize: Style.font.caption
                opacity: 0.78
                elide: Text.ElideRight
              }
            }

            Button {
              id: switchImBtn
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              text: strings.t("action.switchIm")
              iconText: "󰗊"
              bordered: true
              enabled: root.fcitxAvailable
              opacity: enabled ? 1.0 : 0.45
              foreground: Commons.Color.popups.text
              onClicked: if (root.imService) root.imService.toggleIm()
            }
          }

          PlainText {
            width: parent.width
            visible: root.ruleActive && root.willRestore
            text: "\u{F099B} " + (
              root.nonEnglishCount > 1 && root.restoreTargetName
                ? strings.t("status.willRestoreNamed").arg(root.restoreTargetName)
                : strings.t("status.willRestore")
            )
            font.pixelSize: Style.font.caption
            color: Commons.Color.accent
            elide: Text.ElideRight
          }
        }
      }

      // Multi-IM direct switcher & default target pin controls
      Column {
        width: parent.width
        spacing: Style.space(6)
        visible: root.fcitxAvailable && root.showImPicker

        Item {
          width: parent.width
          height: Math.max(imListTitle.implicitHeight, imTargetHint.implicitHeight)

          PlainText {
            id: imListTitle
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: strings.t("section.inputMethods")
            font.pixelSize: Style.font.bodySmall
            opacity: 0.65
          }

          PlainText {
            id: imTargetHint
            anchors.left: imListTitle.right
            anchors.leftMargin: Style.space(8)
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            visible: root.nonEnglishCount > 1
            text: root.pinnedPreferredName
              ? strings.t("im.targetPinned").arg(root.pinnedPreferredName)
              : strings.t("im.targetAuto")
            font.pixelSize: Style.font.caption
            color: root.pinnedPreferredName ? Commons.Color.accent : Commons.Color.popups.text
            opacity: root.pinnedPreferredName ? 1.0 : 0.65
            elide: Text.ElideRight
          }
        }

        Repeater {
          model: root.availableIms

          Item {
            id: imRow
            width: parent.width
            height: Math.max(imSelectBtn.implicitHeight, pinBtn.visible ? pinBtn.implicitHeight : 0)

            readonly property bool isCurrent: modelData.id === root.currentIm
            readonly property bool canPin: (modelData.isEnglish && root.englishCount > 1)
              || (!modelData.isEnglish && root.nonEnglishCount > 1)
            readonly property bool isPinned: modelData.isEnglish
              ? (modelData.id === root.englishIm)
              : (modelData.id === root.preferredIm)

            Button {
              id: imSelectBtn
              anchors.left: parent.left
              anchors.right: pinBtn.visible ? pinBtn.left : parent.right
              anchors.rightMargin: pinBtn.visible ? Style.space(6) : 0
              anchors.verticalCenter: parent.verticalCenter
              bordered: true
              leftAlign: true
              selected: imRow.isCurrent
              foreground: Commons.Color.popups.text
              iconText: imRow.isCurrent ? "\u{F012C}" : ""
              text: SafeText.sanitizeText(modelData.name || modelData.id, 32)
              onClicked: if (root.imService) root.imService.setIm(modelData.id)
            }

            Button {
              id: pinBtn
              visible: imRow.canPin
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              bordered: true
              selected: imRow.isPinned
              foreground: Commons.Color.popups.text
              iconText: imRow.isPinned ? "\u{F0403}" : "\u{F0404}"
              horizontalPadding: Style.space(8)
              tooltipText: SafeText.sanitizeText(
                imRow.isPinned
                  ? strings.t("tooltip.unpinTarget")
                  : (modelData.isEnglish ? strings.t("tooltip.pinEnglish") : strings.t("tooltip.pinPreferred")),
                120
              )
              onClicked: {
                if (!root.imService) return
                if (modelData.isEnglish) {
                  root.imService.setEnglishIm(imRow.isPinned ? "" : modelData.id)
                } else {
                  root.imService.setPreferredIm(imRow.isPinned ? "" : modelData.id)
                }
              }
            }
          }
        }
      }

      // Current detected context details
      Column {
        width: parent.width
        spacing: Style.space(4)

        Item {
          width: parent.width
          height: winLabel.implicitHeight

          PlainText {
            id: winLabel
            anchors.left: parent.left
            text: strings.t("field.window")
            font.pixelSize: Style.font.bodySmall
            opacity: 0.65
          }

          PlainText {
            anchors.left: winLabel.right
            anchors.leftMargin: Style.space(10)
            anchors.right: parent.right
            horizontalAlignment: Text.AlignRight
            text: root.windowClass || strings.t("field.none")
            font.pixelSize: Style.font.bodySmall
            elide: Text.ElideRight
          }
        }

        Item {
          width: parent.width
          height: procLabel.implicitHeight
          visible: root.isTerminal

          PlainText {
            id: procLabel
            anchors.left: parent.left
            text: strings.t("field.process")
            font.pixelSize: Style.font.bodySmall
            opacity: 0.65
          }

          PlainText {
            anchors.left: procLabel.right
            anchors.leftMargin: Style.space(10)
            anchors.right: parent.right
            horizontalAlignment: Text.AlignRight
            text: root.terminalProcess || strings.t("field.none")
            font.pixelSize: Style.font.bodySmall
            elide: Text.ElideRight
          }
        }

        Item {
          width: parent.width
          height: ruleLabel.implicitHeight
          visible: root.ruleSummary !== ""

          PlainText {
            id: ruleLabel
            anchors.left: parent.left
            text: strings.t("field.rule")
            font.pixelSize: Style.font.bodySmall
            opacity: 0.65
          }

          PlainText {
            anchors.left: ruleLabel.right
            anchors.leftMargin: Style.space(10)
            anchors.right: parent.right
            horizontalAlignment: Text.AlignRight
            text: root.ruleSummary
            font.pixelSize: Style.font.bodySmall
            color: Commons.Color.accent
            elide: Text.ElideRight
          }
        }
      }

      // One-click quick rule buttons for current terminal process or app class
      Column {
        width: parent.width
        spacing: Style.space(6)
        visible: (root.isTerminal && root.terminalProcess !== "") || (!root.isTerminal && root.windowClass !== "")

        Button {
          width: parent.width
          visible: root.isTerminal && root.terminalProcess !== ""
          bordered: true
          leftAlign: true
          selected: root.processInRules
          foreground: Commons.Color.popups.text
          iconText: root.processInRules ? "\u{F0156}" : "\u{F0415}"
          text: root.processInRules
            ? strings.t("action.removeProcess").arg(SafeText.sanitizeText(root.terminalProcess, 28))
            : strings.t("action.addProcess").arg(SafeText.sanitizeText(root.terminalProcess, 28))
          onClicked: if (root.imService) root.imService.toggleProcessRule(root.terminalProcess)
        }

        Button {
          width: parent.width
          visible: !root.isTerminal && root.windowClass !== ""
          bordered: true
          leftAlign: true
          selected: root.classInRules
          foreground: Commons.Color.popups.text
          iconText: root.classInRules ? "\u{F0156}" : "\u{F0415}"
          text: root.classInRules
            ? strings.t("action.removeApp").arg(SafeText.sanitizeText(root.windowClass, 28))
            : strings.t("action.addApp").arg(SafeText.sanitizeText(root.windowClass, 28))
          onClicked: if (root.imService) root.imService.toggleClassRule(root.windowClass)
        }
      }

      PanelSeparator {
        foreground: Commons.Color.popups.text
      }

      // Compact behavior toggles
      Column {
        width: parent.width
        spacing: Style.space(6)

        Item {
          width: parent.width
          height: Math.max(restoreText.implicitHeight, restoreToggle.implicitHeight)

          PlainText {
            id: restoreText
            anchors.left: parent.left
            anchors.right: restoreToggle.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            text: strings.t("setting.restoreOnLeave")
            font.pixelSize: Style.font.bodySmall
            elide: Text.ElideRight
          }

          ToggleSwitch {
            id: restoreToggle
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            trackHeight: Style.space(18)
            checked: root.restoreOnLeave
            foreground: Commons.Color.popups.text
            onToggled: if (root.imService) root.imService.toggleRestoreOnLeave()
          }
        }

        Item {
          width: parent.width
          height: Math.max(pwText.implicitHeight, pwToggle.implicitHeight)

          PlainText {
            id: pwText
            anchors.left: parent.left
            anchors.right: pwToggle.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            text: strings.t("setting.passwordPrompt")
            font.pixelSize: Style.font.bodySmall
            elide: Text.ElideRight
          }

          ToggleSwitch {
            id: pwToggle
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            trackHeight: Style.space(18)
            checked: root.detectPasswordPrompt
            foreground: Commons.Color.popups.text
            onToggled: if (root.imService) root.imService.toggleDetectPasswordPrompt()
          }
        }

        Item {
          width: parent.width
          height: Math.max(tabIsoText.implicitHeight, tabIsoToggle.implicitHeight)

          PlainText {
            id: tabIsoText
            anchors.left: parent.left
            anchors.right: tabIsoToggle.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            text: strings.t("setting.isolateTerminalTabs")
            font.pixelSize: Style.font.bodySmall
            elide: Text.ElideRight
          }

          ToggleSwitch {
            id: tabIsoToggle
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            trackHeight: Style.space(18)
            checked: root.isolateTerminalTabs
            foreground: Commons.Color.popups.text
            onToggled: if (root.imService) root.imService.toggleIsolateTerminalTabs()
          }
        }
      }

      // Footer: rules count summary + reset
      Item {
        width: parent.width
        height: Math.max(countsText.implicitHeight, resetBtn.implicitHeight)

        PlainText {
          id: countsText
          anchors.left: parent.left
          anchors.right: resetBtn.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          font.pixelSize: Style.font.caption
          opacity: 0.65
          elide: Text.ElideRight
          text: strings.t("summary.counts")
            .arg(strings.tn("summary.processes", root.englishProcesses.length).arg(Commons.I18n.formatNumber(root.englishProcesses.length)))
            .arg(strings.tn("summary.apps", root.englishClasses.length).arg(Commons.I18n.formatNumber(root.englishClasses.length)))
        }

        Button {
          id: resetBtn
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          text: strings.t("action.resetDefaults")
          fontSize: Style.font.caption
          horizontalPadding: Style.space(8)
          verticalPadding: Style.space(4)
          foreground: Commons.Color.popups.text
          onClicked: if (root.imService) root.imService.resetDefaults()
        }
      }
    }
  }
}
