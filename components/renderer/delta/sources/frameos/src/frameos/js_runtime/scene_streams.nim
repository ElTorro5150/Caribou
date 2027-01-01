## FrameOS #1034, limited to the file and string streams in this runtime.
import std/[json, streams, tables]

const MaxOpenJsStreams* = 64
const MaxStringStreamBytes* = when defined(frameosEmbedded): 512 * 1024 else: 16 * 1024 * 1024

type JsStream = object
  stream: Stream
  scene: string

var jsStreamsGlobal = initOrderedTable[int, JsStream]()
var jsNextStreamId = 0

proc jsStreamOf(scene: string, id: int): bool =
  scene.len != 0 and id != 0 and jsStreamsGlobal.hasKey(id) and jsStreamsGlobal[id].scene == scene

proc jsStreamById*(scene: string, options: JsonNode): Stream =
  let id = options{"id"}.getInt(0)
  if jsStreamOf(scene, id): return jsStreamsGlobal[id].stream
  nil

proc closeJsStream*(scene: string, id: int): bool =
  if not jsStreamOf(scene, id): return false
  try:
    jsStreamsGlobal[id].stream.close()
  finally:
    jsStreamsGlobal.del(id)
  true

proc closeSceneStreams*(scene: string) =
  var owned: seq[int]
  for id, held in jsStreamsGlobal.pairs:
    if held.scene == scene: owned.add(id)
  for id in owned:
    try: discard closeJsStream(scene, id)
    except CatchableError: discard

proc stringStreamBytes*(scene: string): int =
  for held in jsStreamsGlobal.values:
    if held.scene == scene and held.stream of StringStream:
      result += StringStream(held.stream).data.len

proc streamFits*(scene: string, bytes: int): bool =
  scene.len > 0 and bytes >= 0 and bytes <= MaxStringStreamBytes - stringStreamBytes(scene)

proc registerJsStream*(scene: string, stream: Stream): JsonNode =
  if stream.isNil: return newJNull()
  if scene.len == 0 or (stream of StringStream and not streamFits(scene, StringStream(stream).data.len)):
    stream.close()
    return newJNull()
  if jsStreamsGlobal.len >= MaxOpenJsStreams:
    var oldest = 0
    for id, held in jsStreamsGlobal.pairs:
      if held.scene == scene:
        oldest = id
        break
    # At capacity a new scene cannot evict another scene's open file.
    if oldest == 0:
      stream.close()
      return newJNull()
    try: discard closeJsStream(scene, oldest)
    except CatchableError: discard
  inc jsNextStreamId
  jsStreamsGlobal[jsNextStreamId] = JsStream(stream: stream, scene: scene)
  %*{"__frameosType": "streamRef", "id": jsNextStreamId}

proc writeJsStream*(scene: string, stream: Stream, bytes: string): bool =
  if stream.isNil: return false
  if stream of StringStream and not streamFits(scene, bytes.len): return false
  stream.write(bytes)
  true
