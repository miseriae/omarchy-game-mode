// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Services.UPower
import qs.Commons
import qs.Ui

// Game Mode: a reversible PPD/CPU profile toggle for the Omarchy bar.
//
// Default profile: PPD performance + governor powersave + EPP balance_performance.
// The optional COOL CPU profile adds EPP power and a configurable cap (default
// 80%) on the max frequency; the Advanced MAX CPU override uses the
// performance governor. Both live in the panel and need the narrow
// systemd/polkit helper.
BarWidget {
  id: root
  moduleName: "io.github.miseriae.game-mode"

  Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  readonly property string iconGlyph: String(setting("icon", "󰊗"))
  readonly property real iconScale: {
    var value = parseFloat(setting("iconScale", 1.33))
    if (!isFinite(value)) value = 1.33
    return Math.max(0.8, Math.min(2.0, value))
  }
  readonly property string configuredLabel: String(setting("label", ""))
  readonly property bool showLabel: boolSetting("showLabel", false)
  readonly property int pollInterval: Math.max(10, Math.min(300, parseInt(setting("pollInterval", 60), 10) || 60))
  readonly property bool confirmBattery: boolSetting("confirmBattery", true)
  readonly property bool showAdvanced: boolSetting("showAdvanced", true)
  readonly property bool onBattery: UPower.onBattery === true

  readonly property string gamingModeBin: (Quickshell.env("HOME") || "") + "/.local/bin/gaming-mode"

  readonly property string statePath: {
    var stateHome = Quickshell.env("XDG_STATE_HOME") || ""
    if (stateHome === "")
      stateHome = (Quickshell.env("HOME") || "") + "/.local/state"
    return stateHome + "/gaming-mode/state.json"
  }

  property var state: ({
    active: false,
    reasons: [],
    ppd: "",
    baseline: "",
    governor: "",
    epp: "",
    battery: false,
    cpu_profile: "auto",
    cool_max_pct: 0,
    helper: "absent",
    updated: 0
  })

  property bool busy: false
  property bool refreshing: false
  property bool refreshQueued: false
  property string lastError: ""

  readonly property var reasons: Array.isArray(state.reasons) ? state.reasons : []
  readonly property bool active: state.active === true
  readonly property bool autoActive: active && reasons.indexOf("gamemode") >= 0
  readonly property bool manualActive: active && reasons.indexOf("manual") >= 0
  readonly property bool cpuMax: state.cpu_profile === "max"
  readonly property bool cpuCool: state.cpu_profile === "cool"
  readonly property bool helperInstalled: state.helper !== "absent"
  readonly property bool governorWarning: active && !cpuMax && state.governor !== "" && state.governor !== "powersave"
  readonly property bool eppWarning: active && !cpuMax && state.epp !== "" && state.epp !== (cpuCool ? "power" : "balance_performance")

  readonly property color iconColor: {
    if (!active) return Color.muted
    if (cpuMax || governorWarning || eppWarning) return Color.urgent
    return button.foreground
  }

  readonly property string tooltipText: {
    var parts = []
    if (active) {
      parts.push(strings.t("bar.game_on"))
      if (autoActive) parts.push(strings.t("bar.auto_gamemode"))
      if (manualActive) parts.push(strings.t("bar.manual"))
    } else {
      parts.push(strings.t("bar.game_off"))
    }
    if (state.ppd !== "") parts.push(strings.t("bar.ppd") + " " + state.ppd)
    if (state.governor !== "") parts.push(strings.t("bar.governor") + " " + state.governor)
    if (governorWarning) parts.push(strings.t("bar.governor_warning"))
    if (eppWarning) parts.push(strings.t("bar.epp_warning"))
    if (active && state.helper === "legacy") parts.push(strings.t("bar.cpu_helper_outdated"))
    if (active && state.helper === "absent") parts.push(strings.t("bar.cpu_helper_absent"))
    if (cpuMax) parts.push(strings.t("bar.max_cpu"))
    if (cpuCool) parts.push(strings.t("bar.cool_cpu") + (state.cool_max_pct > 0 ? " " + state.cool_max_pct + "%" : ""))
    if (onBattery) parts.push(strings.t("bar.battery"))
    if (busy) parts.push(strings.t("bar.working"))
    if (lastError !== "" && !busy) parts.push(strings.t("bar.error"))
    parts.push(strings.t("bar.hint"))
    return parts.join(" · ")
  }

  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false
  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false
  readonly property real openPanelIndicatorWidth: button.labelWidth
  readonly property real openPanelIndicatorHeight: Math.max(Style.space(10), Math.round(Style.bar.iconSlot * 0.55))

  signal actionFinished()

  function boolSetting(name, fallback) {
    var value = setting(name, fallback)
    if (typeof value === "boolean") return value
    var text = String(value).toLowerCase()
    if (text === "true" || text === "1" || text === "yes" || text === "on") return true
    if (text === "false" || text === "0" || text === "no" || text === "off") return false
    return fallback !== false
  }

  function offState() {
    return {
      active: false,
      reasons: [],
      ppd: "",
      baseline: "",
      governor: "",
      epp: "",
      battery: false,
      cpu_profile: "auto",
      cool_max_pct: 0,
      helper: "absent",
      updated: 0
    }
  }

  function applyState(raw) {
    var parsed
    try {
      parsed = JSON.parse(String(raw || "{}"))
    } catch (e) {
      return
    }
    if (!parsed || typeof parsed !== "object")
      return

    var parsedReasons = Array.isArray(parsed.reasons)
      ? parsed.reasons.map(function(item) { return String(item) })
      : []

    root.state = {
      active: parsed.active === true,
      reasons: parsedReasons,
      ppd: String(parsed.ppd || ""),
      baseline: String(parsed.baseline || ""),
      governor: String(parsed.governor || ""),
      epp: String(parsed.epp || ""),
      battery: parsed.battery === true,
      cpu_profile: parsed.cpu_profile === "max"
        ? "max"
        : (parsed.cpu_profile === "cool" ? "cool" : "auto"),
      cool_max_pct: Number(parsed.cool_max_pct || 0),
      helper: String(parsed.helper || "absent"),
      updated: Number(parsed.updated || 0)
    }
  }

  function refresh() {
    if (stateProc.running) {
      refreshQueued = true
      return
    }
    refreshing = true
    stateProc.running = true
  }

  function runAction(args) {
    if (actionProc.running || busy)
      return
    busy = true
    lastError = ""
    actionProc.command = [gamingModeBin].concat(args)
    actionProc.running = true
  }

  function toggle() {
    if (busy)
      return

    if (active) {
      if (autoActive) {
        open()
        return
      }
      if (manualActive) {
        runAction(["off", "--reason", "manual"])
        return
      }
      runAction(["on", "--reason", "manual"])
      return
    }

    if (onBattery) {
      if (confirmBattery) {
        open()
        return
      }
      runAction(["on", "--reason", "manual", "--allow-battery"])
      return
    }

    runAction(["on", "--reason", "manual"])
  }

  function enableBattery() {
    runAction(["on", "--reason", "manual", "--allow-battery"])
  }

  function forceOff() {
    runAction(["off", "--force"])
  }

  function cpuMax() {
    runAction(["cpu", "max", "--allow-battery"])
  }

  function cpuCoolProfile() {
    runAction(["cpu", "cool"])
  }

  function cpuAuto() {
    runAction(["cpu", "auto"])
  }

  function open() {
    if (panelLoader.item)
      panelLoader.item.open()
  }

  function close() {
    if (panelLoader.item)
      panelLoader.item.close()
  }

  function togglePanel() {
    if (panelLoader.item)
      panelLoader.item.toggle()
  }

  function closeForPopoutSwitch() {
    if (panelLoader.item)
      panelLoader.item.closeForPopoutSwitch()
  }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
  }

  implicitWidth: contentRow.implicitWidth
  implicitHeight: contentRow.implicitHeight

  Behavior on implicitWidth {
    NumberAnimation {
      duration: Style.duration(120)
      easing.type: Easing.OutCubic
    }
  }

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Timer {
    id: fallbackRefresh
    interval: root.pollInterval * 1000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: root.refresh()
  }

  Process {
    id: stateProc
    command: ["cat", root.statePath]
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.applyState(text)
    }
    onExited: function(exitCode) {
      root.refreshing = false
      if (exitCode !== 0)
        root.state = root.offState()
      if (root.refreshQueued) {
        root.refreshQueued = false
        root.refresh()
      }
    }
  }

  Timer {
    id: actionWatchdog
    interval: 2000
    running: root.busy
    repeat: true
    onTriggered: {
      // Self-heal if a process exited without clearing the action state.
      if (!actionProc.running && root.busy) {
        root.busy = false
        root.refresh()
        root.actionFinished()
      }
    }
  }

  Process {
    id: actionProc
    command: []
    stdout: StdioCollector { waitForEnd: true }
    stderr: StdioCollector {
      id: actionErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      root.busy = false
      if (exitCode !== 0) {
        var message = actionErr.text.trim()
        if (message === "")
          message = "gaming-mode exited with code " + exitCode
        root.lastError = message
      }
      root.refresh()
      root.actionFinished()
    }
  }

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  ShellIpc {
    target: "io.github.miseriae.game-mode"
    function refresh() { root.refresh() }
    function toggle() { root.toggle() }
    function open() { root.open() }
    function close() { root.close() }
    function togglePanel() { root.togglePanel() }
  }

  Item {
    id: contentRow
    anchors.fill: parent
    readonly property real spacing: root.showLabel && root.configuredLabel !== "" ? Style.space(4) : 0
    implicitWidth: iconSlot.width + (barLabel.visible ? spacing + barLabel.implicitWidth : 0)
    implicitHeight: iconSlot.height

    Item {
      id: iconSlot
      width: Style.bar.iconSlot
      height: Style.bar.iconSlot

      WidgetButton {
        id: button
        anchors.fill: parent
        z: 1
        opacity: 1
        bar: root.bar
        text: ""
        keepSpace: true
        fixedWidth: Style.bar.iconSlot
        fixedHeight: Style.bar.iconSlot
        tooltipText: root.tooltipText
        active: root.active
        activeColor: root.iconColor
        horizontalMargin: 0
        verticalPadding: 0

        onPressed: function(pressedButton) {
          if (pressedButton === Qt.LeftButton)
            root.toggle()
          else if (pressedButton === Qt.MiddleButton)
            root.refresh()
          else if (pressedButton === Qt.RightButton)
            root.open()
        }
      }

      OpticalGlyph {
        anchors.centerIn: parent
        z: 0
        width: Style.bar.iconCanvas
        height: Style.bar.iconCanvas
        visible: root.iconGlyph !== ""
        text: root.iconGlyph
        fontFamily: button.fontFamily
        fontSize: Style.bar.iconCanvas
        paintedSize: Math.max(Style.bar.iconSize, Math.round(Style.bar.iconSize * root.iconScale))
        color: root.iconColor
        scale: button.pressScale
      }

      Text {
        anchors.centerIn: parent
        visible: root.iconGlyph === "" && !barLabel.visible
        text: strings.t("bar.fallback_label")
        color: root.iconColor
        font.family: button.fontFamily
        font.pixelSize: Style.font.bodySmall
        font.letterSpacing: 1
        scale: button.pressScale
      }
    }

    Text {
      id: barLabel
      x: iconSlot.width + contentRow.spacing
      anchors.verticalCenter: parent.verticalCenter
      visible: root.showLabel && root.configuredLabel !== ""
      textFormat: Text.PlainText
      text: root.configuredLabel
      color: root.iconColor
      font.family: button.fontFamily
      font.pixelSize: Style.font.body
      renderType: Text.NativeRendering
      scale: button.pressScale
    }
  }
}
