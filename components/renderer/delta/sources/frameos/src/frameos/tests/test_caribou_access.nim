# Uses only the Nim standard library and the embedded access policy.
import std/json
import frameos/caribou_access

doAssert localRendererRequest("127.0.0.1", "127.0.0.1:8787", "", false)
doAssert not localRendererRequest("10.42.0.2", "127.0.0.1:8787", "", false)
doAssert not localRendererRequest("127.0.0.1", "caribou.local:5150", "", false)
doAssert not localRendererRequest("127.0.0.1", "127.0.0.1:8787", "https://caribou.local:5150", false)
doAssert not localRendererRequest("127.0.0.1", "127.0.0.1:8787", "", true)
for path in ["/state", "/states", "/image"]:
  doAssert sceneReadAllowed("GET", path)
  doAssert not sceneReadAllowed("POST", path)
for path in ["/config", "/admin", "/api/assets", "/getUploadedScenes", "/wifi",
             "/setup", "/ws", "/uploadScenes", "/reload", "/event/reboot"]:
  doAssert not sceneReadAllowed("GET", path)
  doAssert not sceneWriteAllowed("POST", path)
doAssert sceneWriteAllowed("POST", "/event/setCurrentScene")
for id in CaribouScenes:
  doAssert validSceneCommand(%*{"sceneId": id})
doAssert validSceneCommand(%*{"sceneId": CaribouSlide, "state": {"cycleSeconds": 300,
    "refreshInterval": 300, "fadeSeconds": -1, "imageOrder": "random", "navCommand": "hold"}})
doAssert not validSceneCommand(%*{"sceneId": "system/index"})
doAssert not validSceneCommand(%*{"sceneId": CaribouSlide, "settings": {}})
doAssert not validSceneCommand(%*{"sceneId": CaribouSlide, "state": {"cycleSeconds": 0}})
doAssert not validSceneCommand(%*{"sceneId": CaribouScenes[1], "state": {"imageOrder": "random"}})
doAssert not validSceneCommand(%*{"sceneId": CaribouSlide, "state": {"other": true}})
doAssert safeSlideState(nil).len == 0
let filtered = safeSlideState(%*{"cycleSeconds": "300", "imageOrder": "random", "other": "private", "fadeSeconds": -1})
doAssert filtered.len == 3 and not filtered.hasKey("other")
doAssert filtered["cycleSeconds"].getFloat() == 300.0
doAssert safeSlideState(%*{"cycleSeconds": "private", "imageOrder": "private"}).len == 0
echo "PASS caribou access policy, routes, scene command and state projection"
