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
  cfgFieldStr(app_module.AppConfig, exportFrom),
  cfgFieldStr(app_module.AppConfig, exportUntil),
  cfgFieldInt(app_module.AppConfig, exportCount),
  cfgFieldStr(app_module.AppConfig, search),
  cfgFieldBool(app_module.AppConfig, addLocation),
  cfgFieldBool(app_module.AppConfig, addUrl),
  cfgFieldBool(app_module.AppConfig, addDescription),
  cfgFieldBool(app_module.AppConfig, addTimezone),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    ical: newMemorySpool(params{"ical"}.getStr("")),
    exportFrom: "",
    exportUntil: "",
    exportCount: 50,
    search: "",
    addLocation: true,
    addUrl: true,
    addDescription: false,
    addTimezone: false,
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
  of "ical":
    app.appConfig.ical = value.asSpool()
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)
