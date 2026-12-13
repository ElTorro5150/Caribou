import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const script = await readFile("steve5150/static/steve5150.js", "utf8");
const template = await readFile("steve5150/templates/index.html", "utf8");
const start = script.indexOf("  let startupCatalog = null;");
const end = script.indexOf("  async function loadSupport() {", start);
assert.ok(start >= 0 && end > start);
const chooser = script.slice(start, end);
const ids = Array.from(template.matchAll(/id="([^"]+)"/g), ([, id]) => id);

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.listeners = {};
    this.classList = { toggle: (_class, hidden) => { this.hidden = hidden; } };
  }

  get childElementCount() {
    return this.children.length;
  }

  append(...items) {
    for (const item of items) {
      if (item instanceof Element) item.parent = this;
      this.children.push(item);
    }
  }

  add(option) {
    this.append(option);
  }

  replaceChildren() {
    this.children = [];
  }

  remove() {
    this.parent.children.splice(this.parent.children.indexOf(this), 1);
  }

  querySelectorAll(selector) {
    if (selector === "label") return this.children.filter((child) => child.tagName === "label");
    assert.equal(selector, "input:not(:checked)");
    return this.children.flatMap((label) => label.children)
      .filter((child) => child.tagName === "input" && !child.checked);
  }

  addEventListener(event, listener) {
    this.listeners[event] = listener;
  }
}

function fixture(settings) {
  const elements = new Map(ids.map((id) => [id, new Element(id)]));
  const $ = (id) => {
    assert.ok(elements.has(id), `Missing template ID ${id}`);
    return elements.get(id);
  };
  const posts = [];
  const browser = {
    $,
    document: { createElement: (tagName) => new Element(tagName) },
    Option: class {
      constructor(text, value) {
        this.text = text;
        this.value = value;
      }
    },
    async jsonFetch(path, options) {
      assert.equal(path, "/api/startup-splash");
      if (!options) return settings;
      assert.equal(options.method, "POST");
      posts.push(JSON.parse(options.body));
    }
  };
  vm.runInNewContext(chooser, browser);
  return { $, posts, load: browser.loadStartup };
}

const canonical = "paper-cut-midnight-fjord.png";
const concert = "1970s-cowbell-concert.png";
const pirate = "pirate-cowbell.png";
const alternatePirate = "pirate alternate.png";
const christmas = "cranberry-ribbon-bridge.png";
const firstBootStudy = "first-boot-study.png";
const catalog = {
  general: [canonical, concert],
  holidays: { "09-19": pirate, "12-25": christmas },
  holidayPools: { "09-19": [pirate, alternatePirate] },
  holidayWindows: { "09-19": { label: "Talk Like a Pirate Day" }, "12-25": { label: "Christmas" } },
  previewOnly: { [firstBootStudy]: "First boot study" }
};
const { $, posts, load } = fixture({
  catalog, installed: true, enabled: true, mode: "shuffle", fixed: canonical,
  holidaysEnabled: true, disabledHolidays: ["12-25"]
});
await load();
const preview = $("startupPreviewChoice");
const preferred = $("startupFixed");
const mode = $("startupMode");
const usePreview = $("useStartupPreviewButton");
const holidays = $("startupHolidayChoices");
assert.deepEqual(preview.children.map((group) => group.label), ["Regular screens", "Holiday screens", "Preview only"]);
assert.deepEqual(preview.children[1].children.map((option) => option.value), [pirate, alternatePirate, christmas]);
assert.deepEqual(preferred.children.map((option) => option.value), [canonical, concert]);
assert.equal(preferred.disabled, true);

preview.value = alternatePirate;
preview.listeners.change();
assert.equal($("startupPreview").src, "/api/startup-splash/preview/pirate%20alternate.png");
assert.equal(usePreview.hidden, true);
usePreview.listeners.click();
assert.equal(preferred.value, canonical);
preview.value = firstBootStudy;
preview.listeners.change();
assert.equal($("startupPreview").alt, "First boot study");
assert.equal(usePreview.hidden, true);

preview.value = concert;
preview.listeners.change();
assert.equal(usePreview.hidden, false);
usePreview.listeners.click();
assert.equal(mode.value, "fixed");
assert.equal(preferred.disabled, false);
assert.equal(preferred.value, concert);
assert.equal(posts.length, 0);
preferred.value = canonical;
preferred.listeners.change();
assert.equal($("startupPreview").src, "/api/startup-splash/preview/" + canonical);
mode.value = "shuffle";
mode.listeners.change();
assert.equal(preferred.disabled, true);
$("startupHolidays").checked = false;
$("startupHolidays").listeners.change();
assert.equal(holidays.disabled, true);
await $("saveStartupButton").listeners.click();
assert.deepEqual(posts, [{
  enabled: true, mode: "shuffle", fixed: canonical, holidaysEnabled: false, disabledHolidays: ["12-25"]
}]);
await load();
assert.equal(holidays.children.length, 2);
assert.equal(preview.children.length, 3);

const legacy = fixture({ installed: true, enabled: false });
await legacy.load();
assert.equal(legacy.$("startupArtwork").hidden, true);
await legacy.$("saveStartupButton").listeners.click();
assert.deepEqual(legacy.posts, [{ enabled: false }]);
console.log("PASS: grouped splash previews, direct selection, fixed and shuffle, holiday save, and legacy settings");
