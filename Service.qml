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
  property bool fcitxAvailable: true
  property string currentIm: "keyboard-us"
  property bool isChinese: false
  property string windowClass: ""
  property string windowTitle: ""
  property bool isTerminal: false
  property string terminalProcess: ""
  property bool passwordPrompt: false
  property bool ruleActive: false
  property string ruleType: ""
  property string ruleDetail: ""
  property bool willRestore: false
  property var englishProcesses: []
  property var englishClasses: []
  property string configPath: ""
  property bool restartPending: false

  readonly property string scriptPath: String(Qt.resolvedUrl("im_switcher.py")).replace(/^file:\/\//, "")
  readonly property bool sessionLocked: !!(shell && shell.sessionLocked)
  readonly property string liveInputMethod: String((Commons.InputMethodState.state && Commons.InputMethodState.state.current) || "")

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
    root.fcitxAvailable = !!data.fcitxAvailable
    root.currentIm = SafeText.cleanPlainText(data.currentIm || "", 48)
    root.isChinese = !!data.isChinese
    root.windowClass = SafeText.cleanPlainText(data.windowClass || "", 64)
    root.windowTitle = SafeText.cleanPlainText(data.windowTitle || "", 80)
    root.isTerminal = !!data.isTerminal
    root.terminalProcess = SafeText.cleanPlainText(data.terminalProcess || "", 48)
    root.passwordPrompt = !!data.passwordPrompt
    root.ruleActive = !!data.ruleActive
    root.ruleType = SafeText.cleanPlainText(data.ruleType || "", 32)
    root.ruleDetail = SafeText.cleanPlainText(data.ruleDetail || "", 48)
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

  function toggleIm() {
    sendCommand({ cmd: "toggle_im" })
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

    function refresh(): void {
      root.refresh()
    }

    function status(): string {
      return JSON.stringify({
        enabled: root.enabled,
        currentIm: root.currentIm,
        isChinese: root.isChinese,
        ruleActive: root.ruleActive,
        ruleType: root.ruleType,
        ruleDetail: root.ruleDetail,
        windowClass: root.windowClass,
        terminalProcess: root.terminalProcess,
        passwordPrompt: root.passwordPrompt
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
