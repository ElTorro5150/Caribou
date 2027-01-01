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
  cfgFieldStr(app_module.AppConfig, chartType),
  cfgFieldStr(app_module.AppConfig, title),
  cfgFieldColor(app_module.AppConfig, color),
  cfgFieldBool(app_module.AppConfig, transparentBackground),
  cfgFieldColor(app_module.AppConfig, backgroundColor),
  cfgFieldColor(app_module.AppConfig, axisColor),
  cfgFieldBool(app_module.AppConfig, showGrid),
  cfgFieldBool(app_module.AppConfig, showLabels),
  cfgFieldStr(app_module.AppConfig, minY),
  cfgFieldStr(app_module.AppConfig, maxY),
  cfgFieldFloat(app_module.AppConfig, lineWidth),
  cfgFieldFloat(app_module.AppConfig, fontSize),
  cfgFieldFloat(app_module.AppConfig, padding),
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
    data: params{"data"},
    chartType: "line",
    title: "",
    color: Color(r: 0.164705882, g: 0.470588235, b: 0.839215686, a: 1),
    transparentBackground: true,
    backgroundColor: Color(r: 1, g: 1, b: 1, a: 1),
    axisColor: Color(r: 0.2, g: 0.2, b: 0.2, a: 1),
    showGrid: true,
    showLabels: true,
    minY: "",
    maxY: "",
    lineWidth: 2.0,
    fontSize: 16.0,
    padding: 16.0,
  )
  applyConfigParams(addr config, configFields, params)

  result = app_module.App(
    appConfig: config,
    nodeName: node.data{"name"}.getStr(),
    nodeId: node.id,
    scene: scene,
    frameConfig: scene.frameConfig,
  )
  app_module.init(app_module.App(result))

proc setField*(self: AppRoot, field: string, value: Value) =
  let app = app_module.App(self)
  case field:
  of "inputImage":
    app.appConfig.inputImage = (if value.kind == fkImage: some(value.asImage()) else: none(Image))
  of "data":
    app.appConfig.data = value.asJson()
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)

proc run*(self: AppRoot, context: ExecutionContext) =
  app_module.run(app_module.App(self), context)
