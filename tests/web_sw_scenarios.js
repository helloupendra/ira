// The web app's service worker, offline and online: a browser's parts are stubbed, sw.js runs as
// it is. Run by tests/test_web_sw.py.
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "../src/ira/web/static/sw.js"), "utf8");
const ORIGIN = "https://ira.test";
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html" };

function absolute(input) {
  return typeof input === "string" ? new URL(input, ORIGIN).href : input.url;
}

// A request as a page makes it: relative paths resolve against the app, and a page load is
// "navigate" (which Node's own Request will not take).
class SWRequest extends Request {
  constructor(input, init = {}) {
    const { mode, ...rest } = init;
    super(typeof input === "string" ? absolute(input) : input, rest);
    if (mode === "navigate" || input.mode === "navigate") Object.defineProperty(this, "mode", { value: "navigate" });
  }
}

function page(pathname) {
  const ext = path.extname(pathname) || ".html";
  return new Response(`${pathname === "/" ? "<!doctype html>" : ""}copy of ${pathname}`, {
    headers: { "Content-Type": TYPES[ext] || "application/octet-stream" },
  });
}

// The Cache API, as browsers match it: by the whole address unless told to ignore the query.
class Cache {
  constructor() {
    this.entries = new Map();
  }
  async put(request, response) {
    this.entries.set(absolute(request), response);
  }
  async addAll(requests) {
    for (const request of requests) this.entries.set(absolute(request), page(new URL(absolute(request)).pathname));
  }
  async match(request, options = {}) {
    const wanted = new URL(absolute(request));
    for (const [key, response] of this.entries) {
      const url = new URL(key);
      const same = options.ignoreSearch ? url.origin + url.pathname === wanted.origin + wanted.pathname : key === wanted.href;
      if (same) return response.clone();
    }
    return undefined;
  }
}

async function newWorker() {
  // shown: the notifications; windows: the app's open windows; opened: windows it opened.
  const world = { online: true, served: [], handlers: {}, shown: [], windows: [], opened: [] };
  const stores = new Map();
  const caches = {
    async open(name) {
      if (!stores.has(name)) stores.set(name, new Cache());
      return stores.get(name);
    },
    async keys() {
      return [...stores.keys()];
    },
    async delete(name) {
      return stores.delete(name);
    },
    async match(request, options) {
      for (const cache of stores.values()) {
        const hit = await cache.match(request, options);
        if (hit) return hit;
      }
      return undefined;
    },
  };
  const self = {
    location: { origin: ORIGIN },
    addEventListener(type, handler) {
      world.handlers[type] = handler;
    },
    skipWaiting() {},
    registration: {
      async showNotification(title, options) {
        world.shown.push({ title, options });
      },
    },
    clients: {
      claim() {},
      async matchAll() {
        return world.windows;
      },
      async openWindow(url) {
        world.opened.push(url);
        return null;
      },
    },
  };
  async function fetch(request) {
    if (!world.online) throw new TypeError("Failed to fetch");
    const url = new URL(absolute(request));
    world.served.push(url.pathname + url.search);
    return page(url.pathname);
  }
  vm.runInNewContext(SOURCE, { self, caches, fetch, Request: SWRequest, Response, URL, Promise, console });

  const waiting = [];
  world.handlers.install({ waitUntil: (promise) => waiting.push(promise) });
  world.handlers.activate({ waitUntil: (promise) => waiting.push(promise) });
  await Promise.all(waiting);

  world.get = async (address, mode) => {
    let answer;
    const event = {
      request: new SWRequest(address, { mode }),
      respondWith(promise) {
        answer = promise;
      },
    };
    world.handlers.fetch(event);
    if (answer === undefined) return undefined; // left to the network: the worker kept out
    const response = await answer;
    await new Promise((resolve) => setTimeout(resolve, 0)); // let a copy land in the cache
    return response;
  };
  world.stores = stores;
  // A push as the browser hands it over: its data, or data that is not JSON.
  world.push = async (payload) => {
    let done;
    const data = payload === undefined ? null : { json: () => (typeof payload === "string" ? JSON.parse(payload) : payload) };
    world.handlers.push({ data, waitUntil: (promise) => (done = promise) });
    await done;
    return world.shown[world.shown.length - 1];
  };
  world.tap = async (notification) => {
    let done;
    let closed = false;
    const event = { notification: { ...notification, close: () => (closed = true) }, waitUntil: (promise) => (done = promise) };
    world.handlers.notificationclick(event);
    await done;
    return closed;
  };
  world.window = (url) => {
    const client = { url, messages: [], focused: false };
    client.postMessage = (message) => client.messages.push(message);
    client.focus = async () => (client.focused = true);
    world.windows.push(client);
    return client;
  };
  return world;
}

async function text(response) {
  return response.type === "error" ? "(network error)" : response.text();
}

const scenarios = {
  // The page asks for "/app.js?v=28"; offline, it gets the script, not the app's page.
  async "offline, a versioned script is the script"() {
    const world = await newWorker();
    world.online = false;
    const script = await world.get("/app.js?v=28");
    assert.equal(await text(script), "copy of /app.js");
    assert.equal(script.headers.get("Content-Type"), "text/javascript");
    const style = await world.get("/style.css?v=34");
    assert.equal(await text(style), "copy of /style.css");
  },

  async "offline, the app's page opens, with or without a query"() {
    const world = await newWorker();
    world.online = false;
    assert.match(await text(await world.get("/", "navigate")), /<!doctype html>/);
    assert.match(await text(await world.get("/?share=1", "navigate")), /<!doctype html>/);
  },

  // Never HTML for a script: the page would break on it.
  async "offline, a file that is not kept fails as itself"() {
    const world = await newWorker();
    world.online = false;
    const missing = await world.get("/not-kept.js?v=1");
    assert.equal(missing.type, "error");
  },

  async "online, the newest copy is kept by its path and served offline under any version"() {
    const world = await newWorker();
    await world.get("/live.js?v=26");
    assert.deepEqual(world.served, ["/live.js?v=26"]);
    const kept = [...world.stores.get("ira-shell-v47").entries.keys()].filter((key) => key.includes("live.js"));
    assert.deepEqual(kept, [`${ORIGIN}/live.js`]);
    world.online = false;
    assert.equal(await text(await world.get("/live.js?v=27")), "copy of /live.js");
  },

  async "the API and the console are never answered from a cache"() {
    const world = await newWorker();
    world.online = false;
    assert.equal(await world.get("/v1/me/drop"), undefined);
    assert.equal(await world.get("/admin/"), undefined);
  },

  // --- pushes ---------------------------------------------------------------------------------

  async "a push shows its title and where it is from, one per item"() {
    const world = await newWorker();
    const url = "/#panel=feed&category=Market&item=7";
    const shown = await world.push({ title: "Desk down", body: "High · Market · Pager", tag: "feed-7", url, id: 7, category: "Market", at: 1795146310 });
    assert.equal(shown.title, "Desk down");
    assert.equal(shown.options.body, "High · Market · Pager");
    assert.equal(shown.options.tag, "feed-7");
    assert.equal(shown.options.renotify, true);
    assert.equal(shown.options.timestamp, 1795146310000);
    assert.deepEqual({ ...shown.options.data }, { url, id: 7, category: "Market" });
  },

  // Browsers revoke a subscription whose pushes show nothing, so even these show Ira.
  async "a push that cannot be read still shows a notification"() {
    const world = await newWorker();
    assert.equal((await world.push("not json")).title, "Ira");
    assert.equal((await world.push(undefined)).title, "Ira");
    const odd = await world.push({ title: 42, body: { x: 1 } });
    assert.equal(odd.title, "Ira");
    assert.equal(odd.options.body, "");
    assert.equal(odd.options.tag, undefined);
  },

  async "a push can only lead into this app"() {
    const world = await newWorker();
    for (const url of ["https://evil.example/x", "//evil.example/x", "javascript:alert(1)", 7]) {
      assert.equal((await world.push({ title: "x", url })).options.data.url, "/", String(url));
    }
  },

  async "a tap brings an open window to the item"() {
    const world = await newWorker();
    world.window("https://elsewhere.example/");
    const app = world.window(`${ORIGIN}/`);
    const closed = await world.tap({ data: { url: "/#panel=feed&category=Market&item=7" } });
    assert.ok(closed);
    assert.ok(app.focused);
    assert.deepEqual(app.messages.map((m) => ({ ...m })), [{ type: "ira-open", url: "/#panel=feed&category=Market&item=7" }]);
    assert.deepEqual(world.opened, []);
  },

  async "a tap with the app closed opens it at the item"() {
    const world = await newWorker();
    await world.tap({ data: { url: "/#panel=feed&category=Market&item=7" } });
    assert.deepEqual(world.opened, ["/#panel=feed&category=Market&item=7"]);
    await world.tap({ data: { url: "https://evil.example/" } });
    assert.equal(world.opened[1], "/");
  },
};

(async () => {
  for (const [name, scenario] of Object.entries(scenarios)) {
    await scenario().catch((error) => {
      console.error(`failed: ${name}`);
      throw error;
    });
    console.log(`ok: ${name}`);
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
