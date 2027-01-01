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
  cfgFieldStr(app_module.AppConfig, text),
  cfgFieldStr(app_module.AppConfig, richText),
  cfgFieldStr(app_module.AppConfig, position),
  cfgFieldStr(app_module.AppConfig, vAlign),
  cfgFieldFloat(app_module.AppConfig, offsetX),
  cfgFieldFloat(app_module.AppConfig, offsetY),
  cfgFieldFloat(app_module.AppConfig, padding),
  cfgFieldStr(app_module.AppConfig, font),
  cfgFieldColor(app_module.AppConfig, fontColor),
  cfgFieldFloat(app_module.AppConfig, fontSize),
  cfgFieldColor(app_module.AppConfig, borderColor),
  cfgFieldInt(app_module.AppConfig, borderWidth),
  cfgFieldStr(app_module.AppConfig, overflow),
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
    text: "",
    richText: "disabled",
    position: "center",
    vAlign: "middle",
    offsetX: 0.0,
    offsetY: 0.0,
    padding: 10.0,
    font: "",
    fontColor: Color(r: 1, g: 1, b: 1, a: 1),
    fontSize: 32.0,
    borderColor: Color(r: 0, g: 0, b: 0, a: 1),
    borderWidth: 2,
    overflow: "fit-bounds",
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
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)

proc run*(self: AppRoot, context: ExecutionContext) =
  app_module.run(app_module.App(self), context)
