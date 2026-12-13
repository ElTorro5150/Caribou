import assert from "node:assert/strict";
import fs from "node:fs/promises";

const sceneDoc = JSON.parse(await fs.readFile("scenes/steve-local-swipe.json", "utf8"));
const scene = sceneDoc[0];
const source = scene.apps.steveSwipeSlideshow.sources["app.js"];
const moduleUrl = "data:text/javascript;base64," + Buffer.from(source).toString("base64");

let files = ["01.jpg", "02.jpg", "03.jpg", "notes.txt", "album/04.jpg"];
let loaded = [];
let now = 1000000;
let sleep = null;
let app = {
  state: {
    imageOrder: "random",
    playlist: [],
    playlistSignature: "",
    swipeIndex: -1,
    currentFilename: "",
    navCommand: "hold",
  },
};

const originalRandom = Math.random;
const originalNow = Date.now;
Math.random = () => 0.25;
Date.now = () => now;

globalThis.frameos = {
  listAssets() {
    return files.slice();
  },
  setState(key, value) {
    app.state[key] = value;
  },
  loadAssetImage(path) {
    loaded.push(path);
    return { path };
  },
  setNextSleep(seconds) { sleep = seconds; },
  svg(source, dimensions) { return { __frameosType: "image", source, ...dimensions }; },
};

try {
  const slideshow = await import(moduleUrl);

  let image = slideshow.get(app, { event: "render" });
  assert.equal(image.path, app.state.currentFilename);
  assert.equal(app.state.playlist.length, 3);
  assert.equal(app.state.navCommand, "");
  const first = app.state.currentFilename;

  app.state.navCommand = "next";
  image = slideshow.get(app, { event: "render" });
  const second = image.path;
  assert.notEqual(second, first, "next should advance to a different photo");

  app.state.navCommand = "prev";
  image = slideshow.get(app, { event: "render" });
  assert.equal(image.path, first, "prev should return to the actual previous photo");

  app.state.navCommand = "next";
  slideshow.get(app, { event: "render" });
  app.state.navCommand = "";
  now += 300001;
  image = slideshow.get(app, { event: "render" });
  assert.notEqual(image.path, second, "automatic interval render should advance");

  const beforeHold = app.state.currentFilename;
  app.state.navCommand = "hold";
  image = slideshow.get(app, { event: "render" });
  assert.equal(image.path, beforeHold, "hold should keep the current photo");

  files = ["01.jpg", "02.jpg", "03.jpg", "04.jpg"];
  app.state.navCommand = "hold";
  image = slideshow.get(app, { event: "render" });
  assert.equal(image.path, beforeHold, "library refresh should preserve current photo when possible");
  assert.equal(app.state.playlist.length, 4);

  app.state.imageOrder = "alphabetical";
  app.state.navCommand = "hold";
  slideshow.get(app, { event: "render" });
  assert.deepEqual(app.state.playlist, ["01.jpg", "02.jpg", "03.jpg", "04.jpg"]);
  assert.equal(app.state.currentFilename, beforeHold);

  // A new frame has no photos. Null is coerced to fkString by the pinned
  // runtime, so the empty result must be a typed image, not null/text.
  files = ["notes.txt", "album/hidden.jpg"];
  image = slideshow.get(app, { event: "render" });
  assert.equal(image.__frameosType, "image");
  assert.match(image.source, /No photos yet/);
  assert.doesNotMatch(image.source, /(?:width|height|x|y)="[^"]*%"/, "pinned SVG decoder requires numeric geometry");
  assert.equal(image.width, 1024);
  assert.equal(image.height, 600);
  assert.equal(app.state.currentFilename, "");
  assert.equal(app.state.photoDueAt, 0);
  assert.equal(sleep, 2);

  // Adding the first photo after an empty frame must resume real image loading.
  files = ["first.png"];
  image = slideshow.get(app, { event: "render" });
  assert.equal(image.path, "first.png");
  assert.equal(app.state.currentFilename, "first.png");

  assert.ok(loaded.length >= 7);
  console.log("PASS: swipe slideshow JS preserves previous/next history and automatic advance.");
} finally {
  Math.random = originalRandom;
  Date.now = originalNow;
  delete globalThis.frameos;
}
