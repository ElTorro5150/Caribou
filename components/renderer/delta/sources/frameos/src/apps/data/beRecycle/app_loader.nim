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
  cfgFieldStr(app_module.AppConfig, streetName),
  cfgFieldInt(app_module.AppConfig, number),
  cfgFieldInt(app_module.AppConfig, postalCode),
  cfgFieldStr(app_module.AppConfig, exportFrom),
  cfgFieldStr(app_module.AppConfig, exportUntil),
  cfgFieldInt(app_module.AppConfig, exportCount),
  cfgFieldStr(app_module.AppConfig, language),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    streetName: "",
    number: 0,
    postalCode: 0,
    exportFrom: "",
    exportUntil: "",
    exportCount: 50,
    language: "en",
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
