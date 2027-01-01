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
  cfgFieldStr(app_module.AppConfig, motion),
  cfgFieldFloat(app_module.AppConfig, zoomStart),
  cfgFieldFloat(app_module.AppConfig, zoomEnd),
  cfgFieldFloat(app_module.AppConfig, durationSeconds),
  cfgFieldStr(app_module.AppConfig, easing),
  cfgFieldStr(app_module.AppConfig, anchor),
  cfgFieldStr(app_module.AppConfig, phaseStateKey),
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
    image: nil,
    motion: "kenBurns",
    zoomStart: 1.0,
    zoomEnd: 1.4,
    durationSeconds: 60.0,
    easing: "easeInOut",
    anchor: "center",
    phaseStateKey: "",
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
  of "image":
    app.appConfig.image = value.asImage()
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)

proc run*(self: AppRoot, context: ExecutionContext) =
  app_module.run(app_module.App(self), context)
