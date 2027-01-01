## Caribou renderer profile. Local clients get scene controls only.
import std/[json, strutils]

const
  CaribouAssets* = "/var/lib/steveos-frameos-smoke/assets"
  CaribouSlide* = "7a78b1af-7446-4c63-9ac2-1a07a52d5c72"
  CaribouScenes* = [
    CaribouSlide, "4607bd7e-9825-5284-be7d-5e51f4815345",
    "51505150-5150-4515-8515-535445564546", "51505150-5150-4515-8515-504f57455230",
    "51505150-5150-4515-8515-504149523031", "51505150-5150-4515-8515-504f57455231",
    "51505150-5150-4515-8515-504f57455232", "51505150-5150-4515-8515-534554555030",
    "51505150-5150-4515-8515-534554555031", "51505150-5150-4515-8515-534554555032",
    "51505150-5150-4515-8515-534554555033", "51505150-5150-4515-8515-535441545553",
    "51505150-5150-4515-8515-43534d503031", "51505150-5150-4515-8515-43414c454e44",
    "51505150-5150-4515-8515-555044415445", "51505150-5150-4515-8515-414343455353",
    "51505150-5150-4515-8515-574541544852"]
  MaxSceneCommand* = 2048

proc localRendererRequest*(peer, host, origin: string, forwarded: bool): bool =
  peer in ["127.0.0.1", "::ffff:127.0.0.1"] and host == "127.0.0.1:8787" and
    origin.len == 0 and not forwarded

proc sceneReadAllowed*(verb, path: string): bool =
  verb == "GET" and path in ["/state", "/states", "/image"]

proc sceneWriteAllowed*(verb, path: string): bool =
  verb == "POST" and path == "/event/setCurrentScene"

proc safeSlideState*(state: JsonNode): JsonNode =
  ## Allow only values read by the local CSMP status client.
  result = newJObject()
  if state.isNil or state.kind != JObject: return
  for key in ["cycleSeconds", "refreshInterval", "fadeSeconds"]:
    let v = state{key}
    if v.isNil: continue
    if v.kind in {JInt, JFloat}:
      result[key] = v
    elif v.kind == JString:
      # Some scene inputs store defaults as decimal strings.
      let text = v.getStr()
      if text.len in 1..16 and text.allCharsInSet({'0'..'9', '.', '-'}):
        try: result[key] = %parseFloat(text)
        except ValueError: discard
  if state{"imageOrder"}.getStr() in ["alphabetical", "random"]:
    result["imageOrder"] = state["imageOrder"]

proc validSceneCommand*(payload: JsonNode): bool =
  if payload.isNil or payload.kind != JObject: return false
  let id = payload{"sceneId"}.getStr()
  if id notin CaribouScenes: return false
  for key in payload.keys:
    if key notin ["sceneId", "state"]: return false
  if not payload.hasKey("state"): return true
  let state = payload["state"]
  if id != CaribouSlide or state.kind != JObject: return false
  for key, value in state.pairs:
    case key
    of "imageOrder":
      if value.getStr() notin ["alphabetical", "random"]: return false
    of "navCommand":
      if value.getStr() != "hold": return false
    of "cycleSeconds", "refreshInterval":
      if value.kind != JInt or value.getBiggestInt() notin
          [15'i64, 30, 60, 300, 900, 1200, 1800, 3600]: return false
    of "fadeSeconds":
      if value.kind != JInt or value.getBiggestInt() != -1: return false
    else: return false
  true
