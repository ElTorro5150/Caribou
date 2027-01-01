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
  cfgFieldFloat(app_module.AppConfig, baseFontSize),
  cfgFieldFloat(app_module.AppConfig, titleFontSize),
  cfgFieldColor(app_module.AppConfig, titleColor),
  cfgFieldColor(app_module.AppConfig, textColor),
  cfgFieldColor(app_module.AppConfig, timeColor),
  cfgFieldBool(app_module.AppConfig, startWithToday),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    events: params{"events"},
    baseFontSize: 24.0,
    titleFontSize: 48.0,
    titleColor: Color(r: 1, g: 1, b: 1, a: 1),
    textColor: Color(r: 1, g: 1, b: 1, a: 1),
    timeColor: Color(r: 1, g: 0, b: 0, a: 1),
    startWithToday: true,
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
  of "events":
    app.appConfig.events = value.asJson()
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)
