## Appliance renderer. No external admin, cloud, file, setup, WebSocket or
## arbitrary event routes. CSMP, Direct Upload and recovery are separate services.
import std/[json, strutils, tables]
import mummy
import mummy/routers
import frameos/[caribou_access, channels, events, types]
from frameos/scenes import getAllPublicStates, publicStateFieldsCopy, getLastImagePng
import ./auth
import ./state

proc buildRouter*(connectionsState: ConnectionsState, adminConnectionsState: ConnectionsState): Router =
  # Retain the server startup interface. The handler below is the entire surface.
  discard

proc replyCaribou(request: Request, status: int, body = "", mime = "text/plain") =
  var headers: mummy.HttpHeaders
  headers["Content-Type"] = mime
  headers["Cache-Control"] = "no-store"
  headers["Referrer-Policy"] = "no-referrer"
  headers["X-Content-Type-Options"] = "nosniff"
  headers["X-Frame-Options"] = "DENY"
  headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
  request.respond(status, headers, body)

proc serveCaribouState(request: Request) {.gcsafe.} =
  # getAllPublicStates makes a private copy under lastPublicStatesLock.
  {.gcsafe.}:
    let (current, states) = getAllPublicStates()
    let sid = $current
    let safe = safeSlideState(states{CaribouSlide})
    for field in publicStateFieldsCopy(SceneId(CaribouSlide)):
      if field.secret and safe.hasKey(field.name): safe.delete(field.name)
    var payload = %*{"sceneId": sid}
    if request.path == "/states":
      let exported = newJObject()
      if not states{CaribouSlide}.isNil: exported[CaribouSlide] = safe
      payload["states"] = exported
    else:
      payload["state"] = if sid == CaribouSlide: safe else: newJObject()
    replyCaribou(request, 200, $payload, "application/json")

proc buildRouterHandler*(router: Router): RequestHandler =
  result = proc(request: Request) {.gcsafe.} =
    let forwarded = request.headers.contains("Forwarded") or
      request.headers.contains("X-Forwarded-Host") or request.headers.contains("X-Forwarded-For")
    if not localRendererRequest(request.remoteAddress, request.headers["Host"],
        request.headers["Origin"], forwarded):
      replyCaribou(request, 403)
      return
    if request.path == "/ping" and request.httpMethod == "GET":
      replyCaribou(request, 200, "pong")
      return
    let key = frameAccessKeyValue()
    if key.len == 0 or not request.queryParams.contains("k") or
        not constantTimeEquals(request.queryParams["k"], key):
      replyCaribou(request, 401)
      return
    if sceneReadAllowed(request.httpMethod, request.path):
      if request.path == "/image":
        # Check the slideshow flag in the *same* lock as the clean pixels.
        # A scene switch must never return a pairing, setup, or calendar image.
        var png: string
        {.gcsafe.}:
          png = getLastImagePng(slideshowOnly = true)
        if png.len == 0: replyCaribou(request, 403)
        else: replyCaribou(request, 200, png, "image/png")
      else:
        serveCaribouState(request)
      return
    if sceneWriteAllowed(request.httpMethod, request.path) and
        originMayEmit(eoHttpWrite, "setCurrentScene"):
      if request.body.len > MaxSceneCommand:
        replyCaribou(request, 413)
        return
      var payload: JsonNode
      try:
        payload = parseJson(request.body)
      except CatchableError:
        replyCaribou(request, 400)
        return
      if not validSceneCommand(payload):
        replyCaribou(request, 400)
        return
      sendEventOwned("setCurrentScene", move(payload), eoHttpWrite)
      replyCaribou(request, 200, "{\"status\":\"ok\"}", "application/json")
      return
    replyCaribou(request, 404)
