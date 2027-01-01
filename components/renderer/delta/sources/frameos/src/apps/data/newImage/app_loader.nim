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
  cfgFieldInt(app_module.AppConfig, width),
  cfgFieldInt(app_module.AppConfig, height),
  cfgFieldColor(app_module.AppConfig, color),
  cfgFieldFloat(app_module.AppConfig, opacity),
  cfgFieldNode(app_module.AppConfig, renderNext),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    width: 0,
    height: 0,
    color: Color(r: 1, g: 1, b: 1, a: 1),
    opacity: 1.0,
    renderNext: 0.NodeId,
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
