import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import "SafeText.js" as SafeText

Item {
  id: root

  property var shell: null

  property bool enabled: true
  property bool restoreOnLeave: true
  property bool detectPasswordPrompt: true
  property bool isolateTerminalTabs: true
  property bool fcitxAvailable: true
  property string currentIm: "keyboard-us"
  property string currentImName: ""
  property string currentImLabel: ""
  property bool isChinese: false
  property var availableIms: []
  property string preferredIm: ""
  property string englishIm: ""
  property string lastNonEnglishIm: ""
  property string restoreTargetName: ""
  property string windowClass: ""
  property string windowTitle: ""
  property bool isTerminal: false
  property string terminalProcess: ""
  property string terminalContext: ""
  property bool passwordPrompt: false
  property bool ruleActive: false
  property string ruleType: ""
  property string ruleDetail: ""
  property string lastSwitchReason: ""
  property bool willRestore: false
  property var englishProcesses: []
  property var englishClasses: []
  property string configPath: ""
  property bool restartPending: false

  readonly property string scriptPath: String(Qt.resolvedUrl("im_switcher.py")).replace(/^file:\/\//, "")
  readonly property bool sessionLocked: !!(shell && shell.sessionLocked)
  readonly property string liveInputMethod: String((Commons.InputMethodState.state && Commons.InputMethodState.state.current) || "")
  readonly property string liveMethodsKey: {
    var list = Commons.InputMethodState.state && Commons.InputMethodState.state.methods
    return Array.isArray(list) ? list.join(",") : ""
  }

  function sendCommand(payload) {
    if (!daemon.running) return false
    try {
      daemon.write(JSON.stringify(payload) + "\n")
      return true
    } catch (e) {
      return false
    }
  }

  function applySnapshot(raw) {
    var data
    try {
      data = JSON.parse(raw)
    } catch (e) {
      return
    }
    if (!data || typeof data !== "object") return
    root.enabled = !!data.enabled
    root.restoreOnLeave = !!data.restoreOnLeave
    root.detectPasswordPrompt = !!data.detectPasswordPrompt
    root.isolateTerminalTabs = data.isolateTerminalTabs === undefined ? true : !!data.isolateTerminalTabs
    root.fcitxAvailable = !!data.fcitxAvailable
    root.currentIm = SafeText.cleanPlainText(data.currentIm || "", 48)
    root.currentImName = SafeText.cleanPlainText(data.currentImName || "", 48)
    root.currentImLabel = SafeText.cleanPlainText(data.currentImLabel || "", 6)
    root.isChinese = !!data.isChinese
    if (Array.isArray(data.availableIms)) {
      var cleanedIms = []
      for (var i = 0; i < data.availableIms.length && cleanedIms.length < 32; i++) {
        var item = data.availableIms[i]
        if (!item || typeof item !== "object") continue
        var imId = SafeText.cleanPlainText(item.id || "", 48)
        if (!imId) continue
        cleanedIms.push({
          id: imId,
          name: SafeText.cleanPlainText(item.name || imId, 48),
          label: SafeText.cleanPlainText(item.label || "", 6),
          lang: SafeText.cleanPlainText(item.lang || "", 16),
          isEnglish: !!item.isEnglish
        })
      }
      root.availableIms = cleanedIms
    }
    root.preferredIm = SafeText.cleanPlainText(data.preferredIm || "", 48)
    root.englishIm = SafeText.cleanPlainText(data.englishIm || "", 48)
    root.lastNonEnglishIm = SafeText.cleanPlainText(data.lastNonEnglishIm || "", 48)
    root.restoreTargetName = SafeText.cleanPlainText(data.restoreTargetName || "", 48)
    root.windowClass = SafeText.cleanPlainText(data.windowClass || "", 64)
    root.windowTitle = SafeText.cleanPlainText(data.windowTitle || "", 80)
    root.isTerminal = !!data.isTerminal
    root.terminalProcess = SafeText.cleanPlainText(data.terminalProcess || "", 48)
    root.terminalContext = SafeText.cleanPlainText(data.terminalContext || "", 96)
    root.passwordPrompt = !!data.passwordPrompt
    root.ruleActive = !!data.ruleActive
    root.ruleType = SafeText.cleanPlainText(data.ruleType || "", 32)
    root.ruleDetail = SafeText.cleanPlainText(data.ruleDetail || "", 48)
    root.lastSwitchReason = SafeText.cleanPlainText(data.lastSwitchReason || "", 64)
    root.willRestore = !!data.willRestore
    root.englishProcesses = Array.isArray(data.englishProcesses) ? data.englishProcesses : []
    root.englishClasses = Array.isArray(data.englishClasses) ? data.englishClasses : []
    root.configPath = SafeText.cleanPlainText(data.configPath || "", 200)
  }

  function setEnabled(value) {
    root.enabled = !!value
    sendCommand({ cmd: "set_enabled", value: !!value })
  }

  function toggleEnabled() {
    setEnabled(!root.enabled)
  }

  function toggleRestoreOnLeave() {
    var next = !root.restoreOnLeave
    root.restoreOnLeave = next
    sendCommand({ cmd: "set_restore_on_leave", value: next })
  }

  function toggleDetectPasswordPrompt() {
    var next = !root.detectPasswordPrompt
    root.detectPasswordPrompt = next
    sendCommand({ cmd: "set_detect_password_prompt", value: next })
  }

  function toggleIsolateTerminalTabs() {
    var next = !root.isolateTerminalTabs
    root.isolateTerminalTabs = next
    sendCommand({ cmd: "set_isolate_terminal_tabs", value: next })
  }

  function toggleIm() {
    sendCommand({ cmd: "toggle_im" })
  }

  function setIm(imName) {
    var target = SafeText.cleanPlainText(imName || "", 48)
    if (!target) return
    sendCommand({ cmd: "set_im", value: target })
  }

  function cycleIm() {
    sendCommand({ cmd: "cycle_im" })
  }

  function setPreferredIm(imName) {
    var target = SafeText.cleanPlainText(imName || "", 48)
    root.preferredIm = target
    sendCommand({ cmd: "set_preferred_im", value: target })
  }

  function setEnglishIm(imName) {
    var target = SafeText.cleanPlainText(imName || "", 48)
    root.englishIm = target
    sendCommand({ cmd: "set_english_im", value: target })
  }

  function refreshIms() {
    sendCommand({ cmd: "refresh_ims" })
  }

  function toggleProcessRule(procName) {
    var target = SafeText.cleanPlainText(procName || root.terminalProcess, 48)
    if (!target) return
    sendCommand({ cmd: "toggle_process_rule", value: target })
  }

  function toggleClassRule(className) {
    var target = SafeText.cleanPlainText(className || root.windowClass, 64)
    if (!target) return
    sendCommand({ cmd: "toggle_class_rule", value: target })
  }

  function resetDefaults() {
    sendCommand({ cmd: "reset_defaults" })
  }

  function refresh() {
    sendCommand({ cmd: "refresh" })
  }

  onSessionLockedChanged: {
    sendCommand({ cmd: "set_session_locked", value: root.sessionLocked })
  }

  onLiveInputMethodChanged: {
    if (!root.liveInputMethod) return
    root.currentIm = SafeText.cleanPlainText(root.liveInputMethod, 48)
    root.isChinese = !SafeText.isDirectEnglishIm(root.currentIm)
    root.fcitxAvailable = true
    sendCommand({ cmd: "im_state_hint", current: root.currentIm })
  }

  onLiveMethodsKeyChanged: {
    if (root.liveMethodsKey) sendCommand({ cmd: "refresh_ims" })
  }

  ShellIpc {
    target: "leat_lk.im-auto-switch"

    function toggleAuto(): void {
      root.toggleEnabled()
    }

    function enable(): void {
      root.setEnabled(true)
    }

    function disable(): void {
      root.setEnabled(false)
    }

    function toggleIm(): void {
      root.toggleIm()
    }

    function setIm(imName: string): void {
      root.setIm(imName)
    }

    function cycleIm(): void {
      root.cycleIm()
    }

    function setPreferredIm(imName: string): void {
      root.setPreferredIm(imName)
    }

    function setEnglishIm(imName: string): void {
      root.setEnglishIm(imName)
    }

    function refresh(): void {
      root.refresh()
    }

    function status(): string {
      return JSON.stringify({
        enabled: root.enabled,
        currentIm: root.currentIm,
        currentImName: root.currentImName,
        isChinese: root.isChinese,
        preferredIm: root.preferredIm,
        englishIm: root.englishIm,
        availableIms: root.availableIms,
        ruleActive: root.ruleActive,
        ruleType: root.ruleType,
        ruleDetail: root.ruleDetail,
        windowClass: root.windowClass,
        terminalProcess: root.terminalProcess,
        terminalContext: root.terminalContext,
        passwordPrompt: root.passwordPrompt,
        isolateTerminalTabs: root.isolateTerminalTabs,
        lastSwitchReason: root.lastSwitchReason
      })
    }
  }

  Process {
    id: daemon
    command: ["setpriv", "--pdeathsig", "TERM", "/usr/bin/python3", root.scriptPath]
    running: !root.restartPending
    stdinEnabled: true

    onRunningChanged: {
      if (running) {
        if (root.sessionLocked) sendCommand({ cmd: "set_session_locked", value: true })
        if (root.liveInputMethod) sendCommand({ cmd: "im_state_hint", current: root.liveInputMethod })
      }
    }

    stdout: SplitParser {
      onRead: data => root.applySnapshot(String(data || ""))
    }

    onExited: {
      root.restartPending = true
      restartTimer.restart()
    }
  }

  Timer {
    id: restartTimer
    interval: 3000
    onTriggered: root.restartPending = false
  }

  Component.onDestruction: {
    restartTimer.stop()
    daemon.running = false
  }
}
