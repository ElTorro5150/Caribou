const IMAGE_RE = /\.(jpe?g|png)$/i

function asArray(value) {
  if (Array.isArray(value)) return value.slice()
  if (typeof value === "string" && value.trim()) {
    try {
      const parsed = JSON.parse(value)
      return Array.isArray(parsed) ? parsed : []
    } catch (_) {
      return []
    }
  }
  return []
}

function shuffle(values) {
  const out = values.slice()
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    const tmp = out[i]
    out[i] = out[j]
    out[j] = tmp
  }
  return out
}

function sameMembers(a, b) {
  if (a.length !== b.length) return false
  const left = a.slice().sort()
  const right = b.slice().sort()
  for (let i = 0; i < left.length; i++) {
    if (left[i] !== right[i]) return false
  }
  return true
}

export function get(app, context) {
  const files = frameos.listAssets("")
    .filter((path) => typeof path === "string" && path.indexOf("/") < 0 && IMAGE_RE.test(path))
    .sort()

  if (!files.length) {
    if (app.state.currentFilename) frameos.setState("currentFilename", "")
    return null
  }

  const order = app.state.imageOrder === "alphabetical" ? "alphabetical" : "random"
  const signature = order + "|" + files.join("|")
  let playlist = asArray(app.state.playlist)
  let index = Number(app.state.swipeIndex)
  if (!Number.isInteger(index)) index = -1
  const current = typeof app.state.currentFilename === "string" ? app.state.currentFilename : ""

  const validPlaylist =
    app.state.playlistSignature === signature &&
    playlist.length > 0 &&
    sameMembers(playlist, files)

  if (!validPlaylist) {
    playlist = order === "random" ? shuffle(files) : files.slice()
    let preserved = current ? playlist.indexOf(current) : -1
    index = preserved >= 0 ? preserved : -1
    frameos.setState("playlist", playlist)
    frameos.setState("playlistSignature", signature)
  }

  let command = typeof app.state.navCommand === "string" ? app.state.navCommand : ""
  const now=Date.now(),cycle=Math.max(15,Number(app.state.cycleSeconds)||300)
  let due=Number(app.state.photoDueAt)||0
  if (Number(app.state.photoCycleSeconds)!==cycle) {
    due=0
    frameos.setState("photoCycleSeconds",cycle)
  }
  if (!command && current && due>now && due<=now+3600000) command="hold"
  if (command === "hold") {
    if (current) {
      const found = playlist.indexOf(current)
      index = found >= 0 ? found : index
    }
    if (index < 0 || index >= playlist.length) index = 0
  } else if (command === "prev") {
    if (index < 0 || index >= playlist.length) {
      const found = current ? playlist.indexOf(current) : -1
      index = found >= 0 ? found : 0
    }
    index = (index - 1 + playlist.length) % playlist.length
  } else {
    if (index < 0 || index >= playlist.length) {
      const found = current ? playlist.indexOf(current) : -1
      index = found >= 0 ? found : -1
    }
    index = (index + 1) % playlist.length
  }

  const filename = playlist[index]
  if (!due || due<=now || due>now+3600000 || filename!==current || command==="next" || command==="prev") {
    due=now+cycle*1000
    frameos.setState("photoDueAt",due)
  }
  frameos.setNextSleep(Math.max(0.2,(due-now)/1000))
  if (app.state.swipeIndex !== index) frameos.setState("swipeIndex", index)
  if (app.state.currentFilename !== filename) frameos.setState("currentFilename", filename)
  if (command) frameos.setState("navCommand", "")

  return frameos.loadAssetImage(filename)
}
