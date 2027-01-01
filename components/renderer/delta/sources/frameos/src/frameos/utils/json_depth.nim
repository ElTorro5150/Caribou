## FrameOS #1034, adapted to the Caribou Linux scene reader.
import std/json

const MaxJsonDepth* = 32

func jsonNestsWithin*(text: openArray[char], limit: int): bool =
  ## Iterative count. The normal parser still validates JSON syntax.
  var depth = 0
  var i = 0
  while i < text.len:
    case text[i]
    of '"':
      inc i
      while i < text.len and text[i] != '"':
        if text[i] == '\\': inc i
        inc i
    of '{', '[':
      inc depth
      if depth > limit: return false
    of '}', ']':
      if depth > 0: dec depth
    else: discard
    inc i
  true

proc parseJsonBounded*(text: string): JsonNode =
  if not jsonNestsWithin(text, MaxJsonDepth):
    raise newException(JsonParsingError, "Scene JSON exceeds " & $MaxJsonDepth & " levels")
  parseJson(text)
