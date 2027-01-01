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
  cfgFieldStr(app_module.AppConfig, prompt),
  cfgFieldStr(app_module.AppConfig, model),
  cfgFieldStr(app_module.AppConfig, size),
  cfgFieldStr(app_module.AppConfig, style),
  cfgFieldStr(app_module.AppConfig, quality),
  cfgFieldStr(app_module.AppConfig, outputFormat),
  cfgFieldInt(app_module.AppConfig, outputCompression),
  cfgFieldStr(app_module.AppConfig, metadataStateKey),
  cfgFieldStr(app_module.AppConfig, saveAssets),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    prompt: "",
    model: "gpt-image-2",
    size: "best for orientation",
    style: "vivid",
    quality: "standard",
    outputFormat: "auto",
    outputCompression: 0,
    metadataStateKey: "",
    saveAssets: "auto",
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
