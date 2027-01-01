## Caribou OPi integration checks. Run only in an isolated build tree.
## Based on FrameOS d273531ccc (registry) and ec6a7ec382 (live settings).
import std/[atomics, json, options, os, strutils, tables]
import frameos/[caribou_access, channels, scenes, types]
from frameos/config import updateFrameConfigFrom
from frameos/server/state import globalFrameConfig, liveConfigValue, liveConfigHandle
from frameos/server/listeners import planListeners
import frameos/server/tests/helpers/http_harness
from pixie import newImage

proc dropLocal[T](item: T) {.noinline.} =
  var held = item
  held = nil

proc makeGraph() {.noinline.} =
  var table = initTable[SceneId, ExportedInterpretedScene]()
  let id = SceneId("tests/caribou-int")
  table[id] = ExportedInterpretedScene(
    name: "Registry fixture",
    nodes: @[DiagramNode(id: NodeId(1), nodeType: "event", data: %*{"keyword": "render"}),
             DiagramNode(id: NodeId(2), nodeType: "app", data: newJObject())],
    edges: @[DiagramEdge(id: NodeId(3), source: NodeId(1), target: NodeId(2),
                          sourceHandle: "next", targetHandle: "prev", data: newJObject())],
    apps: newJObject())
  updateUploadedScenes(table)
  let scene = findExportedScene(id).get()
  dropLocal(scene)
  for node in ExportedInterpretedScene(scene).nodes: dropLocal(node)
  for edge in ExportedInterpretedScene(scene).edges: dropLocal(edge)

proc changeGraph() {.thread.} =
  {.cast(gcsafe).}:
    for i in 0 ..< 3:
      updateUploadedScenes(initTable[SceneId, ExportedInterpretedScene]())
    reclaimRetiredExportedScenes(currentExportedScenesGeneration())

proc testGraph() =
  makeGraph()
  var t: Thread[void]
  createThread(t, changeGraph)
  joinThread(t)
  doAssert not hasExportedScene(SceneId("tests/caribou-int"))
  GC_fullCollect()
  echo "PASS ORC cross-thread scene, node and edge retirement"

type Reads = tuple[done: ptr Atomic[bool], ready, count, bad: ptr Atomic[int]]
proc reader(a: Reads) {.thread.} =
  {.cast(gcsafe).}:
    discard a.ready[].fetchAdd(1)
    while not a.done[].load:
      let key = liveConfigValue(frameAccessKey)
      if key notin ["x".repeat(40), "y".repeat(23)] or
          liveConfigValue(frameAccess) != "private" or
          liveConfigValue(assetsPath) != CaribouAssets:
        discard a.bad[].fetchAdd(1)
      discard a.count[].fetchAdd(1)

proc testSettings() =
  var done: Atomic[bool]
  var ready, count, bad: Atomic[int]
  var readers: array[4, Thread[Reads]]
  globalFrameConfig = FrameConfig(frameAccess: "private", frameAccessKey: "x".repeat(40),
                                 assetsPath: CaribouAssets)
  for t in readers.mitems:
    createThread(t, reader, (addr done, addr ready, addr count, addr bad))
  while ready.load < readers.len: sleep(1)
  for i in 0 ..< 2000:
    let text = if i mod 2 == 0: "y".repeat(23) else: "x".repeat(40)
    updateFrameConfigFrom(globalFrameConfig, FrameConfig(frameAccess: "private", frameAccessKey: text, assetsPath: CaribouAssets))
  done.store(true)
  joinThreads(readers)
  doAssert bad.load == 0 and count.load > 0
  doAssert liveConfigValue(frameAccessKey) == "x".repeat(40)
  echo "PASS 2000 settings swaps and ", count.load, " concurrent reads"

proc testLocalApi() =
  # Ephemeral fixtures only. Use the verified upstream loopback test harness.
  const port = 19452
  let config = defaultFrameConfig()
  config.bindHost = "127.0.0.1"
  configureServerState(config)
  drainEventChannel()
  let specs = planListeners(config)
  doAssert specs.len == 1 and specs[0].address == "127.0.0.1"
  var server = startRouterServer(port)
  defer: stopServer(server)
  let h = [("Host", "127.0.0.1:8787")]
  let suffix = "?k=" & config.frameAccessKey
  doAssert httpRequest(port, "GET", "/states", h).status == 401
  doAssert httpRequest(port, "GET", "/states" & suffix).status == 403
  let status = httpRequest(port, "GET", "/states" & suffix, h)
  doAssert status.status == 200 and status.header("Cache-Control") == "no-store"
  doAssert parseJson(status.body)["states"].kind == JObject
  doAssert httpRequest(port, "GET", "/getUploadedScenes" & suffix, h).status == 404
  doAssert httpRequest(port, "POST", "/reload" & suffix, h).status == 404
  let payload = %*{"sceneId": CaribouSlide, "state": {"imageOrder": "random", "navCommand": "hold"}}
  doAssert httpRequest(port, "POST", "/event/setCurrentScene" & suffix, h, $payload).status == 200
  let (ok, action) = eventChannel.tryRecv()
  doAssert ok and action[1] == "setCurrentScene"
  setLastImage(newImage(4, 4))
  doAssert httpRequest(port, "GET", "/image" & suffix, h).status == 403
  setLastImage(newImage(4, 4), true)
  doAssert httpRequest(port, "GET", "/image" & suffix, h).status == 200
  setLastImage(newImage(4, 4))
  doAssert httpRequest(port, "GET", "/image" & suffix, h).status == 403
  echo "PASS private requests, status, scene switch and preview transition"

testGraph()
testSettings()
testLocalApi()
