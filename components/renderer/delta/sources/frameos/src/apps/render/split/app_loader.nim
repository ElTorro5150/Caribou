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
  cfgFieldInt(app_module.AppConfig, rows),
  cfgFieldInt(app_module.AppConfig, columns),
  cfgFieldBool(app_module.AppConfig, hideEmpty),
  cfgFieldNode(app_module.AppConfig, render_function),
  cfgFieldStr(app_module.AppConfig, gap),
  cfgFieldStr(app_module.AppConfig, margin),
  cfgFieldStr(app_module.AppConfig, width_ratios),
  cfgFieldStr(app_module.AppConfig, height_ratios),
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
    rows: 1,
    columns: 1,
    hideEmpty: false,
    render_functions: block:
        let start1 = 1
        let stop1 = cfgInt(params, "rows", 1)
        let start2 = 1
        let stop2 = cfgInt(params, "columns", 1)
        let size1 = (if stop1 >= start1: stop1 - start1 + 1 else: 0)
        let size2 = (if stop2 >= start2: stop2 - start2 + 1 else: 0)
        var output: seq[seq[NodeId]]
        output = newSeq[seq[NodeId]](size1)
        for i1 in start1..stop1:
          output[i1 - start1] = newSeq[NodeId](size2)
          for i2 in start2..stop2:
            var v: NodeId = 0.NodeId
            let k = "render_functions" & "[" & $i1 & "]" & "[" & $i2 & "]"
            if params.hasKey(k):
                  let n2 = params[k]
                  if n2.kind == JInt: v = n2.getInt().int.NodeId
                  elif n2.kind == JFloat: v = int(n2.getFloat()).NodeId
                  elif n2.kind == JString:
                    try: v = int(parseFloat(n2.getStr())).NodeId
                    except CatchableError: discard
            output[i1 - start1][i2 - start2] = v
        output,
    render_function: 0.NodeId,
    gap: "",
    margin: "",
    width_ratios: "",
    height_ratios: "",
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
  of "render_functions":
    if value.kind == fkJson:
      let n = value.asJson()
      if n.kind == JArray:
        var arr: seq[seq[NodeId]] = @[]
        for row in n.items():
          if row.kind == JArray:
            var r: seq[NodeId] = @[]
            for it in row.items():
              if it.kind == JInt: r.add(it.getInt().int.NodeId)
              elif it.kind == JFloat: r.add(int(it.getFloat()).NodeId)
              elif it.kind == JString:
                try: r.add(int(parseFloat(it.getStr())).NodeId)
                except CatchableError: discard
            arr.add(r)
        app.appConfig.render_functions = arr
      else:
        raise newException(ValueError, "Expected JSON 2D array for seq field: render_functions")
    else:
      raise newException(ValueError, "Expected JSON for seq field: render_functions")
  else:
    if not setConfigField(addr app.appConfig, configFields, field, value):
      raise newException(ValueError, "Unknown field: " & field)

proc get*(self: AppRoot, context: ExecutionContext): Value =
  return app_module.get(app_module.App(self), context)

proc run*(self: AppRoot, context: ExecutionContext) =
  app_module.run(app_module.App(self), context)
