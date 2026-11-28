// The web app's modes (Sukoon, Kaam, Market): a browser's parts are stubbed, modes.js runs as
// it is. What is checked is what it decides and asks the server, not what it draws.
// Run by tests/test_web_modes.py.
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "../src/ira/web/static/modes.js"), "utf8");
const KEYS = ["NIFTY", "BANKNIFTY", "SENSEX", "GIFT"];

// An element with only what modes.js touches. Its canvas has no width, so nothing is drawn.
function element(extra = {}) {
  const attributes = {};
  return {
    hidden: false,
    dataset: {},
    textContent: "",
    className: "",
    clientWidth: 0,
    handlers: {},
    setAttribute: (name, value) => (attributes[name] = String(value)),
    getAttribute: (name) => attributes[name],
    addEventListener(type, handler) {
      this.handlers[type] = handler;
    },
    getBoundingClientRect: () => ({ left: 100, top: 100, width: 104, height: 104 }),
    ...extra,
  };
}

// A page signed in as someone who may ask, and a server that answers as `server` says.
function open({ permissions = ["ask"], server = {} } = {}) {
  const world = { calls: [], said: [], status: [], timers: [], mode: server.mode || "market", daily: false };
  const buttons = ["sukoon", "kaam", "market"].map((mode) => element({ dataset: { mode } }));
  const slots = Object.fromEntries(KEYS.map((key) => [key, { ...element(), value: element(), change: element() }]));
  const page = {
    "#hero": element(),
    "#view-chat": element(),
    "#hero-mic": element(),
    "#hero-mic .mode-mark": element(),
    "#mode-hud": element({ hidden: true, label: element(), mark: element() }),
    "#mode-switch": element({ hidden: true, querySelectorAll: () => buttons }),
    "#mode-chip": element({ hidden: true }),
    "#mode-offer": element({ hidden: true, words: element(), daily: element({ hidden: true }) }),
    "#mode-daily": element({ hidden: true }),
    "#mode-daily-toggle": element({ checked: false }),
    'meta[name="theme-color"]': element(),
  };
  const $ = (selector, root) => {
    if (root === page["#mode-hud"]) return selector === "span" ? root.label : root.mark;
    if (root === page["#mode-offer"]) return selector === ".mode-offer-text" ? root.words : root.daily;
    if (root) return selector === "b" ? root.value : root.change;
    const reading = /data-reading="(\w+)"/.exec(selector);
    return reading ? slots[reading[1]] : page[selector];
  };
  const answer = (status, body) => ({ ok: status < 300, status, json: async () => body });
  const api = async (address, { method = "GET", json } = {}) => {
    world.calls.push(`${method} ${address}${json ? ` ${json.mode ?? json.market}` : ""}`);
    if (address === "/v1/me/mode/daily") {
      if (!server.refuses) world.daily = json.market;
      return answer(server.refuses ? 500 : 200, {});
    }
    if (address === "/v1/me/market") return server.feed ? answer(200, server.feed) : answer(404, {});
    if (server.missing) return answer(404, {});
    if (method === "PUT") {
      if (server.refuses) return answer(500, {});
      world.mode = json.mode;
    }
    return answer(200, { mode: world.mode, source: "hand", since: 1, until: null, market_daily: world.daily });
  };
  const root = element();
  const sandbox = {
    $,
    api,
    state: { info: { permissions }, mode: "idle", notice: "" },
    announce: (text) => world.said.push(text),
    setStatus: (text) => world.status.push(text),
    document: element({ documentElement: root, createElement: () => element({ getContext: () => ({}) }) }),
    window: element({ innerWidth: 390, innerHeight: 844 }),
    matchMedia: () => element({ matches: false }),
    MutationObserver: class {
      observe() {}
    },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    requestAnimationFrame: () => 1,
    performance: { now: () => 0 },
    setTimeout: (run, wait) => world.timers.push({ run, wait }),
    clearTimeout: () => {},
  };
  vm.createContext(sandbox);
  vm.runInContext(`${SOURCE}\nglobalThis.IraModes = IraModes;`, sandbox);
  Object.assign(world, { modes: sandbox.IraModes, root, page, buttons, slots, server, state: sandbox.state });
  world.settle = () => new Promise((resolve) => setImmediate(resolve)); // let the answers land
  world.tap = async (mode) => {
    page["#mode-switch"].handlers.click({ target: { closest: () => buttons.find((b) => b.dataset.mode === mode) } });
    await world.settle();
  };
  world.asked = () => world.calls.filter((call) => call.split(" ")[1] === "/v1/me/mode").length; // of the mode, not the price feed
  world.answer = async (which) => {
    page["#mode-offer"].handlers.click({ target: { closest: () => ({ dataset: { answer: which } }) } });
    await world.settle();
  };
  world.pressed = () => buttons.filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.dataset.mode);
  return world;
}

const FEED = {
  state: "weekend",
  chip: "Fri close",
  indices: [
    { key: "NIFTY", price: 25607.2, changePercent: -1.07 },
    { key: "BANKNIFTY", price: 163040.9, changePercent: 0.5 },
    { key: "SENSEX", price: null, changePercent: null },
  ],
  gift: null,
};

const scenarios = {
  "Ira always opens in Sukoon, and tells the server so": async () => {
    const world = open({ server: { mode: "market" } });
    await world.settle();
    assert.deepEqual(world.calls, ["PUT /v1/me/mode sukoon", "GET /v1/me/mode"]);
    assert.equal(world.root.dataset.mode, "sukoon");
    assert.equal(world.page["#mode-switch"].hidden, false);
    assert.deepEqual(world.pressed(), ["sukoon"]);
  },

  "the switcher changes the mode at once and tells the server": async () => {
    const world = open();
    await world.settle();
    await world.tap("kaam");
    assert.equal(world.root.dataset.mode, "kaam");
    assert.equal(world.mode, "kaam");
    assert.deepEqual(world.pressed(), ["kaam"]);
    assert.deepEqual(world.said, ["Kaam mode"]);
  },

  "when the server refuses a switch, the page goes back and says so": async () => {
    const world = open();
    await world.settle();
    world.server.refuses = true;
    await world.tap("market");
    assert.equal(world.root.dataset.mode, "sukoon");
    assert.deepEqual(world.pressed(), ["sukoon"]);
    assert.deepEqual(world.status, ["Couldn't switch to Market mode."]);
  },

  "on a server from before modes the switch still works here, and nothing is said": async () => {
    const world = open({ server: { missing: true } });
    await world.settle();
    assert.equal(world.root.dataset.mode, "sukoon");
    await world.tap("market");
    assert.equal(world.root.dataset.mode, "market");
    assert.deepEqual(world.status, []);
  },

  "a person who may not ask gets the app as it was": async () => {
    const world = open({ permissions: [] });
    await world.modes.entered();
    assert.equal(world.root.dataset.mode, undefined);
    assert.equal(world.page["#mode-switch"].hidden, true);
    assert.deepEqual(world.calls, []);
  },

  "a mode frame from another device switches the page; an unknown mode does nothing": async () => {
    const world = open();
    await world.settle();
    const before = world.asked();
    world.modes.pushed({ type: "mode", mode: "kaam" });
    assert.equal(world.root.dataset.mode, "kaam");
    world.modes.pushed({ type: "mode", mode: "turbo" });
    world.modes.pushed(null);
    assert.equal(world.root.dataset.mode, "kaam");
    assert.equal(world.asked(), before); // a push is not answered with a request
  },

  "a reply that switched the mode switches the page; other replies do not": async () => {
    const world = open();
    await world.settle();
    const before = world.asked();
    world.modes.replied("Market mode on.", "market"); // the last frame names the mode
    assert.equal(world.root.dataset.mode, "market");
    world.modes.replied("Kaam mode on. Anything else?", null);
    world.modes.replied("I can switch to Kaam mode on. request", undefined);
    await world.settle();
    assert.equal(world.root.dataset.mode, "market");
    assert.equal(world.asked(), before);
    // A server that names no mode still answers in one fixed line: the mode is read back.
    world.mode = "kaam";
    world.modes.replied("Kaam mode on.", null);
    await world.settle();
    assert.equal(world.asked(), before + 1);
    assert.equal(world.root.dataset.mode, "kaam");
  },

  "an offer shows the server's words and changes nothing until it is answered": async () => {
    const world = open();
    await world.settle();
    const offer = world.page["#mode-offer"];
    const text = "Market khulne wala hai. Market mode on karun?";
    world.modes.suggested({ type: "mode_suggestion", mode: "market", text, daily: false });
    assert.equal(offer.hidden, false);
    assert.equal(offer.words.textContent, text);
    assert.equal(offer.daily.hidden, true); // "Roz khud karo" only when the server offers it
    assert.equal(world.root.dataset.mode, "sukoon");
    await world.answer("no"); // Abhi nahi
    assert.equal(offer.hidden, true);
    assert.equal(world.root.dataset.mode, "sukoon");
    world.modes.suggested({ type: "mode_suggestion", mode: "market", text, daily: false });
    await world.answer("yes"); // Haan
    assert.equal(world.root.dataset.mode, "market");
    assert.equal(world.mode, "market");
    // An offer of the mode already on, or one with no words, shows nothing.
    world.modes.suggested({ type: "mode_suggestion", mode: "market", text, daily: false });
    world.modes.suggested({ type: "mode_suggestion", mode: "kaam", daily: false });
    assert.equal(offer.hidden, true);
  },

  "Roz khud karo switches now and every trading morning; Settings can turn that off": async () => {
    const world = open();
    await world.settle();
    const toggle = world.page["#mode-daily-toggle"];
    assert.equal(world.page["#mode-daily"].hidden, false); // the server said how it is set
    assert.equal(toggle.checked, false);
    world.modes.suggested({ type: "mode_suggestion", mode: "market", text: "Market mode on karun?", daily: true });
    assert.equal(world.page["#mode-offer"].daily.hidden, false);
    await world.answer("daily");
    assert.ok(world.calls.includes("PUT /v1/me/mode/daily true"));
    assert.ok(world.calls.includes("PUT /v1/me/mode market"));
    assert.equal(world.root.dataset.mode, "market");
    assert.equal(toggle.checked, true);
    toggle.checked = false; // switched off in Settings
    toggle.handlers.change();
    await world.settle();
    assert.equal(world.daily, false);
    world.server.refuses = true; // and when the server will not take it, the switch goes back
    toggle.checked = true;
    toggle.handlers.change();
    await world.settle();
    assert.equal(toggle.checked, false);
    assert.deepEqual(world.status, ["Couldn't change the daily switch to Market mode."]);
  },

  "the price feed is asked only in Market, and shows only what it sent": async () => {
    const world = open({ server: { feed: FEED } });
    await world.settle();
    assert.ok(!world.calls.includes("GET /v1/me/market")); // not in Sukoon
    await world.tap("market");
    await world.settle();
    assert.equal(world.calls.filter((call) => call === "GET /v1/me/market").length, 1);
    assert.equal(world.slots.NIFTY.value.textContent, "25,607.20");
    assert.equal(world.slots.NIFTY.change.textContent, "▼ 1.07%");
    assert.equal(world.slots.NIFTY.change.className, "down");
    assert.equal(world.slots.BANKNIFTY.value.textContent, "1,63,040.90"); // grouped the Indian way
    assert.equal(world.slots.BANKNIFTY.change.className, "up");
    assert.equal(world.slots.SENSEX.value.textContent, "—"); // no number: a dash, never a made-up one
    assert.equal(world.slots.SENSEX.change.textContent, "");
    assert.equal(world.slots.GIFT.hidden, true); // no GIFT Nifty sent: that corner stays empty
    assert.equal(world.page["#mode-chip"].textContent, "Fri close");
    assert.equal(world.page["#mode-chip"].hidden, false);
    assert.equal(world.timers.at(-1).wait, 60000); // after hours: once a minute
  },

  "while the market trades the feed is asked every 3 seconds, with GIFT Nifty when it is sent": async () => {
    const gift = { name: "GIFT Nifty", price: 25684.5, changePercent: 0.31 };
    const world = open({ server: { feed: { ...FEED, state: "open", chip: null, gift } } });
    await world.settle();
    await world.tap("market");
    await world.settle();
    assert.equal(world.timers.at(-1).wait, 3000);
    assert.equal(world.slots.GIFT.hidden, false);
    assert.equal(world.slots.GIFT.value.textContent, "25,684.50");
    assert.equal(world.page["#mode-chip"].hidden, true);
    // Back in Sukoon, the next turn of the timer asks nothing.
    await world.tap("sukoon");
    const asked = world.calls.length;
    world.timers.at(-1).run();
    await world.settle();
    assert.equal(world.calls.length, asked);
  },

  "a server with no price feed is asked once; the readings stay dashes": async () => {
    const world = open();
    await world.settle();
    await world.tap("market");
    await world.settle();
    assert.equal(world.calls.filter((call) => call === "GET /v1/me/market").length, 1);
    assert.ok(!world.timers.some((timer) => timer.wait === 60000 || timer.wait === 3000));
    assert.equal(world.slots.NIFTY.value.textContent, "");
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
