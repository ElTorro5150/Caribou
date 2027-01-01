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
  cfgFieldBool(app_module.AppConfig, condition),
  cfgFieldNode(app_module.AppConfig, thenNode),
  cfgFieldNode(app_module.AppConfig, elseNode),
]

proc init*(
    node: DiagramNode,
    scene: FrameScene,
): AppRoot =
  let params = node.data["config"]
  if params.kind != JObject:
    raise newException(Exception, "Invalid config format")
  var config = app_module.AppConfig(
    condition: true,
    thenNode: 0.NodeId,
    elseNode: 0.NodeId,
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

proc run*(self: AppRoot, context: ExecutionContext) =
  app_module.run(app_module.App(self), context)
