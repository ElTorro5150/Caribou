{.warning[UnusedImport]: off.}
import json
import options
import strutils
import pixie
import frameos/app_config
import frameos/values
import frameos/types
import ./app as app_module

const configFields = [
  cfgFieldInt(app_module.AppConfig, year),
  cfgFieldInt(app_module.AppConfig, month),
  cfgFieldBool(app_module.AppConfig, startWeekOnMonday),
  cfgFieldInt(app_module.AppConfig, scale),
  cfgFieldStr(app_module.AppConfig, theme),
  cfgFieldBool(app_module.AppConfig, transparentBackground),
  cfgFieldColor(app_module.AppConfig, backgroundColor),
  cfgFieldColor(app_module.AppConfig, weekendBackgroundColor),
  cfgFieldColor(app_module.AppConfig, todayStrokeColor),
  cfgFieldColor(app_module.AppConfig, todayBackgroundColor),
  cfgFieldFloat(app_module.AppConfig, todayStrokeWidth),
  cfgFieldColor(app_module.AppConfig, dateTextColor),
  cfgFieldColor(app_module.AppConfig, eventTimeColor),
  cfgFieldColor(app_module.AppConfig, eventTitleColor),
  cfgFieldStr(app_module.AppConfig, titleFont),
  cfgFieldFloat(app_module.AppConfig, titleFontSize),
  cfgFieldColor(app_module.AppConfig, titleTextColor),
  cfgFieldColor(app_module.AppConfig, titleBackgroundColor),
  cfgFieldStr(app_module.AppConfig, weekdayFont),
  cfgFieldFloat(app_module.AppConfig, weekdayFontSize),
  cfgFieldColor(app_module.AppConfig, weekdayTextColor),
  cfgFieldColor(app_module.AppConfig, weekdayBackgroundColor),
  cfgFieldStr(app_module.AppConfig, dateFont),
  cfgFieldFloat(app_module.AppConfig, dateFontSize),
  cfgFieldStr(app_module.AppConfig, eventTitleFont),
  cfgFieldStr(app_module.AppConfig, eventTimeFont),
  cfgFieldFloat(app_module.AppConfig, eventFontSize),
  cfgFieldInt(app_module.AppConfig, padding),
  cfgFieldBool(app_module.AppConfig, showMonthYear),
  cfgFieldStr(app_module.AppConfig, monthYearPosition),
  cfgFieldBool(app_module.AppConfig, showGrid),
  cfgFieldFloat(app_module.AppConfig, gridWidth),
  cfgFieldColor(app_module.AppConfig, gridColor),
  cfgFieldBool(app_module.AppConfig, showEventTimes),
  cfgFieldInt(app_module.AppConfig, eventColorCount),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    inputImage: none(Image),
    events: params{"events"},
    year: 0,
    month: 0,
    startWeekOnMonday: true,
    scale: 100,
    theme: "light",
    transparentBackground: false,
    backgroundColor: Color(r: 1, g: 1, b: 1, a: 1),
    weekendBackgroundColor: Color(r: 0.619607843, g: 0.68627451, b: 0.839215686, a: 1),
    todayStrokeColor: Color(r: 1, g: 0, b: 0, a: 1),
    todayBackgroundColor: Color(r: 0.898039216, g: 0.68627451, b: 0.68627451, a: 1),
    todayStrokeWidth: 2.0,
    dateTextColor: Color(r: 0, g: 0, b: 0, a: 1),
    eventTimeColor: Color(r: 0.2, g: 0.2, b: 0.2, a: 1),
    eventTitleColor: Color(r: 0.2, g: 0.2, b: 0.2, a: 1),
    titleFont: "",
    titleFontSize: 28.0,
    titleTextColor: Color(r: 0, g: 0, b: 0, a: 1),
    titleBackgroundColor: Color(r: 1, g: 1, b: 1, a: 1),
    weekdayFont: "",
    weekdayFontSize: 16.0,
    weekdayTextColor: Color(r: 0, g: 0, b: 0, a: 1),
    weekdayBackgroundColor: Color(r: 1, g: 1, b: 1, a: 1),
    dateFont: "",
    dateFontSize: 18.0,
    eventTitleFont: "Ubuntu-Medium.ttf",
    eventTimeFont: "Ubuntu-Light.ttf",
    eventFontSize: 14.0,
    padding: 18,
    showMonthYear: true,
    monthYearPosition: "top",
    showGrid: true,
    gridWidth: 1.0,
    gridColor: Color(r: 0.6, g: 0.6, b: 0.6, a: 1),
    showEventTimes: true,
    eventColorCount: 1,
    eventColorBackground: block:
        let start1 = 1
        let stop1 = cfgInt(params, "eventColorCount", 1)
        let size1 = (if stop1 >= start1: stop1 - start1 + 1 else: 0)
        var output: seq[Color]
        output = newSeq[Color](size1)
        for i1 in start1..stop1:
          var v: Color = Color(r: 1, g: 1, b: 1, a: 1)
          let k = "eventColorBackground" & "[" & $i1 & "]"
          if params.hasKey(k) and params[k].kind == JString:
                v = parseHtmlColor(params[k].getStr())
          output[i1 - start1] = v
        output,
    eventColorForeground: block:
        let start1 = 1
        let stop1 = cfgInt(params, "eventColorCount", 1)
        let size1 = (if stop1 >= start1: stop1 - start1 + 1 else: 0)
        var output: seq[Color]
        output = newSeq[Color](size1)
        for i1 in start1..stop1:
          var v: Color = Color(r: 0, g: 0, b: 0, a: 1)
          let k = "eventColorForeground" & "[" & $i1 & "]"
          if params.hasKey(k) and params[k].kind == JString:
                v = parseHtmlColor(params[k].getStr())
          output[i1 - start1] = v
        output,
  )
  applyConfigParams(addr config, configFields, params)

  result = app_module.App(
    appConfig: config,
    nodeName: node.data{"name"}.getStr(),
    nodeId: node.id,
    scene: scene,
    frameConfig: scene.frameConfig,
  )


proc setField*(self: AppRoot, field: string, value: Value) =
  let app = app_module.App(self)
  case field:
  of "inputImage":
    app.appConfig.inputImage = (if value.kind == fkImage: some(value.asImage()) else: none(Image))
  of "events":
    app.appConfig.events = value.asJson()
  of "eventColorBackground":
    if value.kind == fkJson:
      let n = value.asJson()
      if n.kind == JArray:
        var arr: seq[Color] = @[]
        for it in n.items():
          if it.kind == JString: arr.add(parseHtmlColor(it.getStr()))
        app.appConfig.eventColorBackground = arr
      else:
        raise newException(ValueError, "Expected JSON array for seq field: eventColorBackground")
    else:
      raise newException(ValueError, "Expected JSON for seq field: eventColorBackground")
  of "eventColorForeground":
    if value.kind == fkJson:
      let n = value.asJson()
      if n.kind == JArray:
        var arr: seq[Color] = @[]
        for it in n.items():
          if it.kind == JString: arr.add(parseHtmlColor(it.getStr()))
        app.appConfig.eventColorForeground = arr
      else:
        raise newException(ValueError, "Expected JSON array for seq field: eventColorForeground")
    else:
      raise newException(ValueError, "Expected JSON for seq field: eventColorForeground")
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)

proc run*(self: AppRoot, context: ExecutionContext) =
  app_module.run(app_module.App(self), context)
