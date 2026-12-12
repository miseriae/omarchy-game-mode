// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Game Mode panel. Owns no state of its own except the on-demand thermal
// snapshot; everything else comes from the bar widget's state file and the
// live `gaming-mode status --json --thermal` read.
Panel {
  id: root
  moduleName: "io.github.miseriae.game-mode"
  ipcTarget: "io.github.miseriae.game-mode"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  property var thermal: ({})
  property bool thermalBusy: false
  property string thermalError: ""

  property bool forceConfirm: false
  property bool cpuConfirm: false
  property bool batteryConfirm: false
  property bool fanConfirm: false
  property bool advancedExpanded: false

  readonly property var st: hostWidget && hostWidget.state ? hostWidget.state : ({})
  readonly property var current: thermal && thermal.active !== undefined ? thermal : st
  readonly property var reasons: current && Array.isArray(current.reasons) ? current.reasons : []
  readonly property bool active: current ? current.active === true : false
  readonly property bool autoActive: active && reasons.indexOf("gamemode") >= 0
  readonly property bool manualActive: active && reasons.indexOf("manual") >= 0
  readonly property bool cpuMax: current ? current.cpu_profile === "max" : false
  readonly property bool cpuCool: current ? current.cpu_profile === "cool" : false
  readonly property bool fanBoostActive: current ? current.fan_boost === true : false
  readonly property bool coolOk: current ? current.cool_ok !== false : true
  readonly property var capabilities: current && current.capabilities ? current.capabilities : ({})
  readonly property bool fanSupported: !!(capabilities && capabilities.gpu
    && capabilities.gpu.asusctl === true && capabilities.gpu.fan_write === true)
  readonly property bool capabilitiesLoaded: !!(current && current.capabilities)
  readonly property var cpuCaps: capabilities && capabilities.cpu ? capabilities.cpu : ({})
  readonly property var cpuProfiles: {
    if (current && Array.isArray(current.cpu_profiles))
      return current.cpu_profiles
    if (cpuCaps && Array.isArray(cpuCaps.profiles))
      return cpuCaps.profiles
    if (current && current.helper !== "absent") {
      var fallback = ["safe", "max"]
      if (current && current.cool_supported !== false)
        fallback.splice(1, 0, "cool")
      return fallback
    }
    return []
  }
  readonly property bool canSafe: cpuProfiles.indexOf("safe") >= 0
  readonly property bool canCool: cpuProfiles.indexOf("cool") >= 0
  readonly property bool canMax: cpuProfiles.indexOf("max") >= 0
  readonly property bool coolSupported: canCool
  readonly property bool coolPctSupported: cpuCaps ? cpuCaps.cool_pct_supported === true : false
  readonly property int coolMaxPct: current && current.cool_max_pct
    ? Number(current.cool_max_pct) : 80
  readonly property int autoCoolDelay: current && current.auto_cool_delay_s !== undefined && current.auto_cool_delay_s !== null
    ? Number(current.auto_cool_delay_s) : 0
  readonly property bool autoCoolActive: current ? current.auto_cool_active === true : false
  readonly property string defaultCpuProfile: current && current.default_cpu_profile
    ? String(current.default_cpu_profile) : "safe"
  readonly property string autoCoolValue: {
    var text = autoCoolDelay > 0 ? (String(autoCoolDelay) + "s") : strings.t("panel.auto_off")
    if (autoCoolActive)
      text += strings.t("panel.pending")
    else if (!active && autoCoolDelay > 0)
      text += strings.t("panel.next")
    return text
  }
  readonly property bool adaptiveCool: current ? current.adaptive_cool === true : false
  readonly property bool guardActive: current ? current.guard_active === true : false
  readonly property string adaptiveValue: {
    var text = adaptiveCool
      ? (guardActive ? strings.t("panel.guard_running") : strings.t("panel.on_value"))
      : strings.t("panel.auto_off")
    if (!active && adaptiveCool)
      text += strings.t("panel.next")
    return text
  }
  readonly property string coolMaxValue: String(coolMaxPct) + "% · default"
  readonly property bool helperInstalled: current ? current.helper !== "absent" : false
  readonly property string helperMode: current && current.helper ? String(current.helper) : "absent"
  readonly property bool onBattery: hostWidget ? hostWidget.onBattery === true : false
  readonly property bool confirmBattery: hostWidget ? hostWidget.confirmBattery : true
  readonly property bool showAdvanced: hostWidget ? hostWidget.showAdvanced : true
  readonly property bool busy: hostWidget ? hostWidget.busy : false
  readonly property string lastError: hostWidget ? hostWidget.lastError : ""
  readonly property string gamingModeBin: hostWidget ? hostWidget.gamingModeBin : ((Quickshell.env("HOME") || "") + "/.local/bin/gaming-mode")
  readonly property string iconGlyph: hostWidget && hostWidget.iconGlyph ? String(hostWidget.iconGlyph) : "󰊗"

  readonly property var gpu: current && current.gpu ? current.gpu : null
  readonly property var cpu: current && current.cpu ? current.cpu : null
  readonly property var fans: current && current.fans ? current.fans : null
  readonly property var windowInfo: current && current.window ? current.window : null

  readonly property color fg: bar ? bar.foreground : Commons.Color.foreground
  readonly property color muted: Commons.Color.muted
  readonly property color accent: Commons.Color.accent
  readonly property color urgent: Commons.Color.urgent
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property string profileValue: {
    if (!current) return "?"
    if (current.ppd_available === false && !current.ppd) return strings.t("panel.unavailable")
    var ppd = current.ppd || "?"
    var baseline = current.baseline || ""
    if (!active || baseline === "" || ppd === baseline)
      return ppd
    return ppd + "  (baseline " + baseline + ")"
  }
  readonly property string governorValue: current
    ? ((current.governor || "?") + "  /  EPP " + (current.epp || "?"))
    : "?"
  readonly property bool governorOk: current ? current.governor_ok !== false : true
  readonly property bool eppOk: current ? current.epp_ok !== false : true
  readonly property bool ppdOk: current ? current.ppd_ok !== false : true
  readonly property string reasonsValue: reasons.length > 0 ? reasons.join(", ") : strings.t("panel.none")
  readonly property string cpuProfileValue: {
    if (!current) return "?"
    var profile = current.cpu_profile || "auto"
    var text = profile
    if (profile === "cool" && current.cpu_max_freq_mhz !== undefined && current.cpu_max_freq_mhz !== null)
      text += "  ·  max " + fmt(current.cpu_max_freq_mhz, " MHz")
    if (helperMode !== "installed")
      text += "  ·  helper " + helperMode
    return text
  }
  readonly property string batteryValue: onBattery ? strings.t("panel.on_battery") : strings.t("panel.ac")
  readonly property string windowTitle: windowInfo && windowInfo.title
    ? windowInfo.title
    : strings.t("panel.no_window")
  readonly property string windowClass: windowInfo && windowInfo.class ? windowInfo.class : ""

  readonly property string gpuName: gpu && gpu.name ? gpu.name : strings.t("panel.no_gpu")
  readonly property string gpuLoad: gpu
    ? (fmt(gpu.util_percent, "%") + "  ·  " + fmt(gpu.temp_c, "°C") + "  ·  "
       + fmt(gpu.power_w, "W") + "  ·  " + fmt(gpu.clock_mhz, "MHz"))
    : "?"
  readonly property string gpuThrottle: gpu
    ? (Array.isArray(gpu.throttle) && gpu.throttle.length > 0
        ? gpu.throttle.join(", ")
        : (gpu.throttle_hex && gpu.throttle_hex !== "0x0" && gpu.throttle_hex !== "0x0000000000000000"
            ? "raw " + gpu.throttle_hex
            : strings.t("panel.none")))
    : "?"
  readonly property string cpuValue: {
    if (!cpu) return "?"
    if (cpu.tctl_c !== undefined && cpu.tctl_c !== null)
      return "Tctl " + fmt(cpu.tctl_c, "°C") + "  ·  CCD "
        + fmt(cpu.tccd1_c, "°C") + "/" + fmt(cpu.tccd2_c, "°C")
    return "package " + fmt(cpu.package_c, "°C")
  }
  readonly property string fansValue: fans
    ? ("CPU " + fmt(fans.cpu_rpm, " RPM") + "  ·  GPU " + fmt(fans.gpu_rpm, " RPM"))
    : "?"
  readonly property string socValue: {
    var parts = []
    var ppt = current ? (current.soc_ppt_w !== undefined ? current.soc_ppt_w : current.igpu_ppt_w) : undefined
    var edge = current ? current.soc_edge_c : undefined
    if (ppt !== undefined && ppt !== null)
      parts.push("PPT " + fmt(ppt, " W"))
    if (edge !== undefined && edge !== null)
      parts.push("edge " + fmt(edge, "°C"))
    return parts.length > 0 ? parts.join("  ·  ") : ""
  }
  readonly property bool socVisible: socValue !== ""
  readonly property string igpuValue: {
    var parts = []
    if (current && current.igpu_busy_percent !== undefined && current.igpu_busy_percent !== null)
      parts.push("busy " + fmt(current.igpu_busy_percent, "%"))
    if (current && current.igpu_sclk_mhz !== undefined && current.igpu_sclk_mhz !== null)
      parts.push(fmt(current.igpu_sclk_mhz, "MHz"))
    if (current && current.igpu_temp_c !== undefined && current.igpu_temp_c !== null)
      parts.push(fmt(current.igpu_temp_c, "°C"))
    return parts.length > 0 ? parts.join("  ·  ") : ""
  }
  readonly property bool igpuVisible: igpuValue !== ""

  readonly property string primaryLabel: {
    if (!active) return onBattery ? strings.t("panel.enable_on_battery") : strings.t("panel.enable_game_mode")
    if (manualActive) return strings.t("panel.disable_manual")
    if (autoActive) return strings.t("panel.auto_active")
    return strings.t("panel.disable_game_mode")
  }
  readonly property bool primaryVisible: !active || manualActive
  readonly property bool primaryEnabled: !busy && primaryVisible && !(active && !manualActive)

  function fmt(value, suffix) {
    if (value === null || value === undefined || value === "")
      return "?"
    var number = Number(value)
    if (!isFinite(number))
      return "?"
    var rounded = Math.round(number * 10) / 10
    return String(rounded) + (suffix || "")
  }

  function refreshThermal() {
    if (thermalProc.running)
      return
    thermalBusy = true
    thermalError = ""
    thermalProc.command = [gamingModeBin, "status", "--json", "--thermal"]
    thermalProc.running = true
  }

  function applyThermal(raw) {
    try {
      var parsed = JSON.parse(String(raw || "{}"))
      if (parsed && typeof parsed === "object")
        thermal = parsed
      else
        thermalError = strings.t("panel.invalid_status")
    } catch (e) {
      thermalError = strings.t("panel.parse_status_failed")
    }
  }

  function refreshAll() {
    if (hostWidget) hostWidget.refresh()
    refreshThermal()
  }

  function enableBattery() {
    batteryConfirm = false
    if (hostWidget) hostWidget.enableBattery()
  }

  function forceOff() {
    forceConfirm = false
    if (hostWidget) hostWidget.forceOff()
  }

  function cpuMaxNow() {
    cpuConfirm = false
    if (hostWidget) hostWidget.cpuMax()
  }

  function cpuCoolNow() {
    if (hostWidget) hostWidget.cpuCoolProfile()
  }

  function setAutoCool(delay) {
    if (hostWidget) hostWidget.runAction(["config", "set", "auto_cool_delay_s", String(delay)])
  }

  function setDefaultProfile(profile) {
    if (hostWidget) hostWidget.runAction(["config", "set", "default_cpu_profile", profile])
  }

  function setAdaptive(enabled) {
    if (hostWidget) hostWidget.runAction(["config", "set", "adaptive_cool", enabled ? "true" : "false"])
  }

  function setCoolPct(pct) {
    if (hostWidget) hostWidget.runAction(["config", "set", "cool_max_pct", String(pct)])
  }

  function cpuAutoNow() {
    if (hostWidget) hostWidget.cpuAuto()
  }

  function fanBoostOn() {
    root.fanConfirm = false
    if (hostWidget) hostWidget.runAction(["fan", "boost", "on"])
  }

  function fanBoostOff() {
    if (hostWidget) hostWidget.runAction(["fan", "boost", "off"])
  }

  function primaryAction() {
    if (active) {
      if (manualActive && hostWidget) hostWidget.runAction(["off", "--reason", "manual"])
      return
    }
    if (onBattery && confirmBattery) {
      batteryConfirm = true
      return
    }
    var args = ["on", "--reason", "manual"]
    if (onBattery) args.push("--allow-battery")
    if (hostWidget) hostWidget.runAction(args)
  }

  function open() {
    forceConfirm = false
    cpuConfirm = false
    batteryConfirm = false
    fanConfirm = false
    advancedExpanded = false
    refreshThermal()
    if (hostWidget) hostWidget.refresh()
    root.controller.show()
  }

  function close() {
    forceConfirm = false
    cpuConfirm = false
    batteryConfirm = false
    fanConfirm = false
    advancedExpanded = false
    root.controller.hide()
  }

  Connections {
    target: root.hostWidget
    function onActionFinished() {
      root.forceConfirm = false
      root.cpuConfirm = false
      root.batteryConfirm = false
      root.fanConfirm = false
      root.refreshThermal()
    }
  }

  Process {
    id: thermalProc
    command: []
    stdout: StdioCollector {
      waitForEnd: true
      onStreamFinished: root.applyThermal(text)
    }
    stderr: StdioCollector {
      id: thermalErr
      waitForEnd: true
    }
    onExited: function(exitCode) {
      root.thermalBusy = false
      if (exitCode !== 0)
        root.thermalError = thermalErr.text.trim() || ("status exited with code " + exitCode)
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    centerOnBar: false
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(430))
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight)

    content: PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      implicitHeight: contentColumn.implicitHeight
      onCloseRequested: root.close()

      Flickable {
        id: contentScroll
        anchors.fill: parent
        contentWidth: contentColumn.width
        contentHeight: contentColumn.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        interactive: contentHeight > height

        WheelScroll {
          flickable: contentScroll
        }

        Column {
          id: contentColumn
          width: contentScroll.width
          spacing: Style.space(12)

          // ---------- Header ----------
          Item {
            width: parent.width
            implicitHeight: Math.max(headerTitle.implicitHeight, headerStatus.implicitHeight)

            Column {
              id: headerTitle
              anchors.left: parent.left
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(2)

              Row {
                spacing: Style.space(6)

                Text {
                  textFormat: Text.PlainText
                  text: root.iconGlyph
                  color: root.active ? root.fg : root.muted
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.title
                }

                Text {
                  textFormat: Text.PlainText
                  text: strings.t("panel.title")
                  color: root.fg
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.title
                  font.letterSpacing: 1
                }
              }

              Text {
                textFormat: Text.PlainText
                text: root.active ? strings.t("panel.on") + "  ·  " + root.reasonsValue : strings.t("panel.off")
                color: root.active ? (root.cpuMax ? root.urgent : root.fg) : root.muted
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }
            }

            Text {
              id: headerStatus
              textFormat: Text.PlainText
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              text: root.cpuMax ? strings.t("panel.max_cpu") : (root.cpuCool ? strings.t("panel.cool_cpu") : (root.onBattery ? strings.t("panel.battery") : strings.t("panel.ac")))
              color: root.cpuMax ? root.urgent : (root.cpuCool ? root.fg : root.muted)
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
              font.letterSpacing: 1
            }
          }

          // ---------- Power state ----------
          InfoPair { label: strings.t("panel.profile"); value: root.profileValue }
          InfoPair { label: strings.t("panel.governor"); value: root.governorValue }
          InfoPair { label: strings.t("panel.reasons"); value: root.reasonsValue }
          InfoPair { label: strings.t("panel.cpu_profile"); value: root.cpuProfileValue }
          InfoPair { label: strings.t("panel.default_cpu"); value: root.defaultCpuProfile }
          InfoPair { label: strings.t("panel.cool_cap"); value: root.coolMaxValue; visible: root.canCool && !root.cpuCool }
          InfoPair { label: strings.t("panel.auto_cool"); value: root.autoCoolValue }
          InfoPair { label: strings.t("panel.adaptive_cool"); value: root.adaptiveValue }
          InfoPair { label: strings.t("panel.battery_label"); value: root.batteryValue }

          Text {
            textFormat: Text.PlainText
            visible: root.active && (!root.governorOk || !root.eppOk || (root.cpuCool && (!root.coolOk || !root.coolSupported)))
            width: parent.width
            wrapMode: Text.Wrap
            text: {
              if (!root.helperInstalled)
                return "The CPU helper is not installed. Run `gaming-mode install-helper` in a terminal, then `gaming-mode cpu auto`."
              if (root.cpuCool && !root.coolSupported)
                return "The installed CPU helper does not support COOL CPU. Reinstall it with `gaming-mode install-helper`, then `gaming-mode cpu cool`."
              if (root.helperMode === "legacy" && !root.eppOk)
                return "The CPU helper is outdated and cannot set EPP. Reinstall it with `gaming-mode install-helper`, then `gaming-mode cpu auto`."
              if (root.cpuCool && !root.coolOk)
                return "COOL CPU is active but the max frequency cap is not applied. Click Reapply COOL CPU profile."
              if (root.cpuMax)
                return "MAX CPU is not fully applied. Click Reapply MAX CPU profile."
              if (!root.governorOk)
                return "Governor is not powersave. Click Reapply safe CPU profile."
              if (root.cpuCool)
                return "COOL CPU EPP is not power. Click Reapply COOL CPU profile."
              return "EPP is not the safe balance_performance. Click Reapply safe CPU profile."
            }
            color: root.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          Button {
            width: parent.width
            visible: root.active && (!root.governorOk || !root.eppOk || (root.cpuCool && (!root.coolOk || !root.coolSupported))) && root.helperInstalled && (!root.cpuCool || root.coolSupported)
            enabled: !root.busy
            text: root.cpuCool ? strings.t("panel.reapply_cool") : (root.cpuMax ? strings.t("panel.reapply_max") : strings.t("panel.reapply_safe"))
            foreground: root.fg
            fontFamily: root.fontFamily
            fontSize: Style.font.bodySmall
            bordered: true
            onClicked: root.cpuCool ? root.cpuCoolNow() : (root.cpuMax ? root.cpuMaxNow() : root.cpuAutoNow())
          }

          Text {
            textFormat: Text.PlainText
            visible: root.active && !root.ppdOk
            width: parent.width
            wrapMode: Text.Wrap
            text: "The active PPD profile changed externally. Game mode did not overwrite it; use the power panel if you want to restore it."
            color: root.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          // ---------- Fan boost warning ----------
          Text {
            textFormat: Text.PlainText
            visible: root.fanBoostActive
            width: parent.width
            wrapMode: Text.Wrap
            text: strings.t("panel.fan_boost_active_short")
            color: root.accent
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          // ---------- Battery warning ----------
          Text {
            textFormat: Text.PlainText
            visible: root.active && root.onBattery
            width: parent.width
            wrapMode: Text.Wrap
            text: "On battery: the performance profile will drain faster."
            color: root.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          // ---------- Primary control / battery confirmation ----------
          Button {
            width: parent.width
            visible: root.primaryVisible
            enabled: root.primaryEnabled
            text: root.primaryLabel
            foreground: root.fg
            fontFamily: root.fontFamily
            fontSize: Style.font.body
            bordered: true
            onClicked: root.primaryAction()
          }

          Column {
            width: parent.width
            spacing: Style.space(8)
            visible: !root.active && root.onBattery && root.batteryConfirm

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              text: "Game mode uses PPD performance and will drain the battery faster. Enable it for this session?"
              color: root.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Row {
              width: parent.width
              spacing: Style.space(8)

              Button {
                width: (parent.width - parent.spacing) / 2
                text: strings.t("panel.cancel")
                foreground: root.fg
                fontFamily: root.fontFamily
                fontSize: Style.font.bodySmall
                bordered: true
                onClicked: root.batteryConfirm = false
              }

              Button {
                width: (parent.width - parent.spacing) / 2
                text: strings.t("panel.enable_anyway")
                foreground: root.urgent
                fontFamily: root.fontFamily
                fontSize: Style.font.bodySmall
                bordered: true
                onClicked: root.enableBattery()
              }
            }
          }

          // ---------- Force off ----------
          Button {
            width: parent.width
            visible: root.active
            enabled: !root.busy
            text: strings.t("panel.force_off_action")
            foreground: root.fg
            fontFamily: root.fontFamily
            fontSize: Style.font.bodySmall
            bordered: true
            onClicked: root.forceConfirm = true
          }

          Column {
            width: parent.width
            spacing: Style.space(8)
            visible: root.active && root.forceConfirm

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              text: "This removes every reason, including the automatic GameMode reason. Continue?"
              color: root.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Row {
              width: parent.width
              spacing: Style.space(8)

              Button {
                width: (parent.width - parent.spacing) / 2
                text: strings.t("panel.cancel")
                foreground: root.fg
                fontFamily: root.fontFamily
                fontSize: Style.font.bodySmall
                bordered: true
                onClicked: root.forceConfirm = false
              }

              Button {
                width: (parent.width - parent.spacing) / 2
                text: strings.t("panel.force_off")
                foreground: root.urgent
                fontFamily: root.fontFamily
                fontSize: Style.font.bodySmall
                bordered: true
                onClicked: root.forceOff()
              }
            }
          }

          // ---------- Thermal snapshot ----------
          PanelSectionHeader {
            text: strings.t("panel.thermals")
            foreground: root.fg
            fontFamily: root.fontFamily
          }

          Text {
            textFormat: Text.PlainText
            visible: root.thermalBusy
            width: parent.width
            text: strings.t("panel.reading_gpu_cpu")
            color: root.muted
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          Text {
            textFormat: Text.PlainText
            visible: root.thermalError !== ""
            width: parent.width
            wrapMode: Text.Wrap
            text: strings.t("panel.thermal_failed") + " " + root.thermalError
            color: root.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          InfoPair { label: strings.t("panel.gpu"); value: root.gpuName }
          InfoPair { label: strings.t("panel.gpu_load"); value: root.gpuLoad }
          InfoPair { label: strings.t("panel.throttle"); value: root.gpuThrottle }
          InfoPair { label: strings.t("panel.cpu"); value: root.cpuValue }
          InfoPair { label: strings.t("panel.fans"); value: root.fansValue }
          InfoPair { label: strings.t("panel.soc"); value: root.socValue; visible: root.socVisible }
          InfoPair { label: strings.t("panel.igpu"); value: root.igpuValue; visible: root.igpuVisible }
          InfoPair { label: strings.t("panel.window"); value: root.windowTitle + (root.windowClass !== "" ? "  (" + root.windowClass + ")" : "") }

          Text {
            textFormat: Text.PlainText
            visible: root.socVisible
            width: parent.width
            wrapMode: Text.Wrap
            text: "SoC PPT includes the CPU; it is not iGPU-only power."
            color: root.muted
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }

          Button {
            width: parent.width
            enabled: !root.thermalBusy
            text: root.thermalBusy ? strings.t("panel.reading") : strings.t("panel.refresh")
            foreground: root.fg
            fontFamily: root.fontFamily
            fontSize: Style.font.bodySmall
            bordered: true
            onClicked: root.refreshAll()
          }

          // ---------- Advanced CPU override ----------
          PanelSectionHeader {
            text: strings.t("panel.advanced")
            foreground: root.fg
            fontFamily: root.fontFamily
            visible: root.showAdvanced
          }

          Button {
            width: parent.width
            visible: root.showAdvanced
            enabled: !root.busy
            text: root.advancedExpanded ? strings.t("panel.hide_cpu_override") : strings.t("panel.cpu_override")
            foreground: root.fg
            fontFamily: root.fontFamily
            fontSize: Style.font.bodySmall
            bordered: true
            onClicked: root.advancedExpanded = !root.advancedExpanded
          }

          Column {
            width: parent.width
            spacing: Style.space(8)
            visible: root.showAdvanced && root.advancedExpanded

            Column {
              id: fanColumn
              width: parent.width
              spacing: Style.space(8)
              visible: root.fanSupported

              // ---------- Fan boost (independent of Game Mode) ----------
              PanelSectionHeader {
                text: strings.t("panel.fan_section")
                foreground: root.fg
                fontFamily: root.fontFamily
              }

              Text {
                textFormat: Text.PlainText
                width: parent.width
                wrapMode: Text.Wrap
                visible: !root.fanBoostActive
                text: "ASUS auto. Cooling boost applies aggressive custom curves to all ASUS profiles and persists until restored."
                color: root.muted
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }

              Text {
                textFormat: Text.PlainText
                width: parent.width
                wrapMode: Text.Wrap
                visible: root.fanBoostActive
                text: strings.t("panel.fan_boost_active")
                color: root.accent
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }

              Button {
                width: parent.width
                visible: !root.fanBoostActive && !root.fanConfirm
                enabled: !root.busy
                text: strings.t("panel.enable_fan_boost")
                foreground: root.fg
                fontFamily: root.fontFamily
                fontSize: Style.font.bodySmall
                bordered: true
                onClicked: root.fanConfirm = true
              }

              Column {
                width: parent.width
                spacing: Style.space(8)
                visible: !root.fanBoostActive && root.fanConfirm

                Text {
                  textFormat: Text.PlainText
                  width: parent.width
                  wrapMode: Text.Wrap
                  text: strings.t("panel.fan_boost_confirm")
                  color: root.urgent
                  font.family: root.fontFamily
                  font.pixelSize: Style.font.bodySmall
                }

                Row {
                  width: parent.width
                  spacing: Style.space(8)

                  Button {
                    width: (parent.width - parent.spacing) / 2
                    text: strings.t("panel.cancel")
                    foreground: root.fg
                    fontFamily: root.fontFamily
                    fontSize: Style.font.bodySmall
                    bordered: true
                    onClicked: root.fanConfirm = false
                  }

                  Button {
                    width: (parent.width - parent.spacing) / 2
                    text: strings.t("panel.apply_fan_boost")
                    foreground: root.urgent
                    fontFamily: root.fontFamily
                    fontSize: Style.font.bodySmall
                    bordered: true
                    onClicked: root.fanBoostOn()
                  }
                }
              }

              Button {
                width: parent.width
                visible: root.fanBoostActive
                enabled: !root.busy
                text: strings.t("panel.disable_fan_boost")
                foreground: root.fg
                fontFamily: root.fontFamily
                fontSize: Style.font.bodySmall
                bordered: true
                onClicked: root.fanBoostOff()
              }

            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: !root.helperInstalled
              text: "The CPU profiles need the narrow systemd/polkit helper. Run `gaming-mode install-helper` in a terminal."
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && !root.coolSupported
              text: "The installed CPU helper does not support COOL CPU. Reinstall it with `gaming-mode install-helper`."
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && root.cpuCool
              text: "COOL CPU · EPP " + (root.current && root.current.epp_managed === false ? "n/a" : "power")
                + " + " + root.coolMaxPct + "% max frequency"
                + (root.current && root.current.cpu_max_freq_mhz !== undefined && root.current.cpu_max_freq_mhz !== null
                    ? " (" + fmt(root.current.cpu_max_freq_mhz, " MHz") + ")" : "")
              color: root.accent
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.cpuCool
              enabled: !root.busy
              text: strings.t("panel.disable_cool")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.cpuAutoNow()
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && root.coolSupported && !root.cpuCool && !root.cpuMax && !root.cpuConfirm
              text: "Optional: cap the CPU at " + root.coolMaxPct + "% of its max frequency and use EPP power. Useful when the GPU is thermal-throttling; trades CPU boost for cooling headroom."
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.coolSupported && !root.cpuCool && !root.cpuMax && !root.cpuConfirm
              enabled: !root.busy
              text: strings.t("panel.enable_cool")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.cpuCoolNow()
            }

            Row {
              width: parent.width
              spacing: Style.space(8)
              visible: root.helperInstalled && root.coolSupported && root.coolPctSupported

              Repeater {
                model: [75, 80, 85]

                Button {
                  width: (parent.width - parent.spacing * 2) / 3
                  enabled: !root.busy && root.coolMaxPct !== modelData
                  text: modelData + "%"
                  foreground: root.coolMaxPct === modelData ? root.accent : root.fg
                  fontFamily: root.fontFamily
                  fontSize: Style.font.bodySmall
                  bordered: true
                  onClicked: root.setCoolPct(modelData)
                }
              }
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && root.coolSupported && root.capabilitiesLoaded && !root.coolPctSupported
              text: "Reinstall the helper to choose a COOL cap other than 80%."
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled
              text: "Defaults: " + root.defaultCpuProfile
                + " · auto " + root.autoCoolValue
                + " · adaptive " + root.adaptiveValue
                + " · cap " + root.coolMaxPct + "%"
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.canCool && !root.cpuCool
              enabled: !root.busy
              text: root.defaultCpuProfile === "safe" ? strings.t("panel.use_cool_default") : strings.t("panel.use_safe_default")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.setDefaultProfile(root.defaultCpuProfile === "safe" ? "cool" : "safe")
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.canCool
              enabled: !root.busy
              text: root.autoCoolDelay > 0 ? strings.t("panel.disable_auto") : strings.t("panel.enable_auto")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.setAutoCool(root.autoCoolDelay > 0 ? 0 : 45)
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && root.canCool
              text: "Adaptive: caps only at low CPU pressure + high GPU load."
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.canCool
              enabled: !root.busy
              text: root.adaptiveCool ? strings.t("panel.disable_adaptive") : strings.t("panel.enable_adaptive")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.setAdaptive(!root.adaptiveCool)
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && root.cpuMax
              text: "MAX CPU active: the performance governor pins all cores. Expect more heat and fan noise. It is restored when game mode ends."
              color: root.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.cpuMax
              enabled: !root.busy
              text: strings.t("panel.disable_max")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.cpuAutoNow()
            }

            Text {
              textFormat: Text.PlainText
              width: parent.width
              wrapMode: Text.Wrap
              visible: root.helperInstalled && root.canMax && !root.cpuMax && !root.cpuConfirm
              text: "MAX CPU: performance governor for CPU-bound games; more heat/noise."
              color: root.muted
              font.family: root.fontFamily
              font.pixelSize: Style.font.bodySmall
            }

            Button {
              width: parent.width
              visible: root.helperInstalled && root.canMax && !root.cpuMax && !root.cpuConfirm
              enabled: !root.busy
              text: strings.t("panel.enable_max")
              foreground: root.fg
              fontFamily: root.fontFamily
              fontSize: Style.font.bodySmall
              bordered: true
              onClicked: root.cpuConfirm = true
            }

            Column {
              width: parent.width
              spacing: Style.space(8)
              visible: root.helperInstalled && root.canMax && !root.cpuMax && root.cpuConfirm

              Text {
                textFormat: Text.PlainText
                width: parent.width
                wrapMode: Text.Wrap
                text: "Switch to the performance governor? It pins all cores, increases heat and fan noise, and is intended only for CPU-bound games."
                  + (root.onBattery ? " You are on battery; this will drain faster." : "")
                color: root.urgent
                font.family: root.fontFamily
                font.pixelSize: Style.font.bodySmall
              }

              Row {
                width: parent.width
                spacing: Style.space(8)

                Button {
                  width: (parent.width - parent.spacing) / 2
                  text: strings.t("panel.cancel")
                  foreground: root.fg
                  fontFamily: root.fontFamily
                  fontSize: Style.font.bodySmall
                  bordered: true
                  onClicked: root.cpuConfirm = false
                }

                Button {
                  width: (parent.width - parent.spacing) / 2
                  text: strings.t("panel.enable_anyway")
                  foreground: root.urgent
                  fontFamily: root.fontFamily
                  fontSize: Style.font.bodySmall
                  bordered: true
                  onClicked: root.cpuMaxNow()
                }
              }
            }
          }

          // ---------- Error ----------
          Text {
            textFormat: Text.PlainText
            visible: root.lastError !== ""
            width: parent.width
            wrapMode: Text.Wrap
            text: strings.t("panel.error_prefix") + " " + root.lastError
            color: root.urgent
            font.family: root.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
        }
      }
    }
  }

  component InfoPair: Row {
    property string label: ""
    property string value: ""

    width: parent ? parent.width : 0
    spacing: Style.space(8)

    Text {
      id: pairLabel
      textFormat: Text.PlainText
      text: label
      width: Style.space(112)
      color: root.fg
      opacity: 0.6
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
    }

    Text {
      textFormat: Text.PlainText
      text: value
      width: Math.max(0, parent.width - pairLabel.width - parent.spacing)
      wrapMode: Text.Wrap
      color: root.fg
      font.family: root.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
  }
}
