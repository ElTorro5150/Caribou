import frameos/types
import tables, options

let defaultSceneId* = some("7a78b1af-7446-4c63-9ac2-1a07a52d5c72".SceneId)
const sceneOptions*: array[0, tuple[id: SceneId, name: string]] = []

proc getExportedScenes*(): Table[SceneId, ExportedScene] =
  result = initTable[SceneId, ExportedScene]()
