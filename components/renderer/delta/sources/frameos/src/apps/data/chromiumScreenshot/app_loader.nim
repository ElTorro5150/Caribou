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
  cfgFieldStr(app_module.AppConfig, url),
  cfgFieldInt(app_module.AppConfig, width),
  cfgFieldInt(app_module.AppConfig, height),
  cfgFieldBool(app_module.AppConfig, persistSession),
  cfgFieldBool(app_module.AppConfig, disableLowMemoryCheck),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    url: "https://frameos.net/",
    width: 0,
    height: 0,
    persistSession: true,
    disableLowMemoryCheck: false,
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
  if not setConfigField(addr app.appConfig, configFields, field, value):
    raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)
