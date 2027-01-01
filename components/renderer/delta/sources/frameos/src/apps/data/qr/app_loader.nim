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
  cfgFieldStr(app_module.AppConfig, codeType),
  cfgFieldStr(app_module.AppConfig, code),
  cfgFieldFloat(app_module.AppConfig, size),
  cfgFieldStr(app_module.AppConfig, sizeUnit),
  cfgFieldFloat(app_module.AppConfig, alRad),
  cfgFieldFloat(app_module.AppConfig, moRad),
  cfgFieldFloat(app_module.AppConfig, moSep),
  cfgFieldInt(app_module.AppConfig, padding),
  cfgFieldColor(app_module.AppConfig, qrCodeColor),
  cfgFieldColor(app_module.AppConfig, backgroundColor),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    codeType: "Frame Control URL",
    code: "",
    size: 2.0,
    sizeUnit: "pixels per dot",
    alRad: 30.0,
    moRad: 0.0,
    moSep: 0.0,
    padding: 1,
    qrCodeColor: Color(r: 0, g: 0, b: 0, a: 1),
    backgroundColor: Color(r: 1, g: 1, b: 1, a: 1),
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
  if not setConfigField(addr app.appConfig, configFields, field, value):
    raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)
