// "What Ira knows about you": personal.js runs as it is, with a browser's parts and app.js's
// helpers stubbed. What is checked: the fast path's section lists the built-in routes the server
// has and the learned ones, its switches and "Forget it" reach the server, and an older server
// without the fast path still shows the rest. Run by tests/test_web_knows.py.
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const STATIC = path.join(__dirname, "../src/ira/web/static");

class Node {}

function text(value) {
  const node = new Node();
  node.tag = "#text";
  node.children = [];
  node.data = String(value);
  Object.defineProperty(node, "textContent", { get: () => node.data });
  return node;
}

function element(tag) {
  const node = new Node();
  const classes = new Set();
  Object.assign(node, { tag, children: [], attributes: {}, handlers: {}, dataset: {}, hidden: false, checked: false, disabled: false, required: false, value: "", open: false, parent: null });
  Object.defineProperty(node, "className", {
    get: () => [...classes].join(" "),
    set: (value) => {
      classes.clear();
      for (const name of String(value).split(/\s+/)) if (name) classes.add(name);
    },
  });
  node.classList = {
    add: (name) => classes.add(name),
    remove: (name) => classes.delete(name),
    toggle: (name, on) => ((on === undefined ? !classes.has(name) : on) ? classes.add(name) : classes.delete(name)),
    contains: (name) => classes.has(name),
  };
  Object.defineProperty(node, "textContent", {
    get: () => node.children.map((child) => child.textContent).join(""),
    set: (value) => {
      node.children = [];
      node.append(text(value));
    },
  });
  node.append = (...children) => {
    for (const child of children) {
      child.parent = node;
      node.children.push(child);
    }
  };
  node.prepend = (...children) => node.children.unshift(...children);
  node.replaceChildren = (...children) => {
    node.children = [];
    node.append(...children);
  };
  node.setAttribute = (name, value) => (node.attributes[name] = String(value));
  node.getAttribute = (name) => (name in node.attributes ? node.attributes[name] : null);
  node.addEventListener = (type, handler) => (node.handlers[type] = handler);
  node.showModal = () => (node.open = true);
  node.close = () => (node.open = false);
  return node;
}

function descendants(root) {
  const found = [];
  const walk = (node) => {
    for (const child of node.children) {
      if (child.tag === "#text") continue;
      found.push(child);
      walk(child);
    }
  };
  walk(root);
  return found;
}

// Enough of querySelector for personal.js: "#id", a tag, [name=value] and :checked.
function matches(node, selector) {
  const match = /^([a-z0-9]*)(?:\[name=([a-z]+)\])?(:checked)?$/.exec(selector);
  if (!match) throw new Error(`no stub for the selector ${selector}`);
  const [, tag, name, checked] = match;
  return (!tag || node.tag === tag) && (!name || node.attributes.name === name) && (!checked || node.checked);
}

function harness({ fastPath = true } = {}) {
  const byId = {};
  const sent = [];
  const fast = {
    on: true,
    learning: true,
    seeds: [
      { id: "price", title: "The price of NIFTY", example: "nifty kitna hai?", tool: "market_quote", on: true, available: true },
      { id: "desk", title: "Whether the trading desk is all right", example: "desk theek hai?", tool: "trading_desk", on: true, available: false },
    ],
    routes: [
      { id: "fp_1", pattern: "<symbol> scene", tool: "market_quote", arguments: { symbol: { slot: "symbol" } }, language: "hinglish", status: "live", example: "nifty ka scene kya hai", wordings: 2, seen: 2, hits: 3, failures: 0, why: null, created_at: 1, updated_at: 1, used_at: 1 },
      { id: "fp_2", pattern: "<title> notes", tool: "note_read", arguments: { title: "Work list" }, language: "en", status: "candidate", example: "show the work note", wordings: 1, seen: 1, hits: 0, failures: 0, why: null, created_at: 1, updated_at: 1, used_at: null },
    ],
  };
  const learning = { on: true, sources: [{ name: "conversation", on: true, description: "" }], macs: [], days: 90, nudges: false, networks: [], phone_tokens: [], observations: {}, learnings: [], reminders: [] };
  const document = {
    createElement: element,
    createTextNode: text,
    querySelectorAll: () => [],
    addEventListener: () => {},
    documentElement: element("html"),
  };
  const sandbox = {
    Node,
    document,
    window: { addEventListener: () => {}, confirm: () => true },
    location: { hash: "", pathname: "/", search: "" },
    history: { replaceState: () => {} },
    navigator: {},
    URLSearchParams,
    Intl,
    state: {},
    console,
    sent,
    $: (selector, root) => {
      if (selector.startsWith("#")) return (byId[selector] ||= element("div"));
      return descendants(root).find((node) => matches(node, selector)) || null;
    },
    api: async (url, options = {}) => {
      const method = options.method || "GET";
      sent.push({ url, method, json: options.json });
      const missing = url === "/v1/me/fast-path" && !fastPath;
      const body = url === "/v1/me/learning" ? learning : url.startsWith("/v1/me/fast-path/") ? { ok: true } : fast;
      return { ok: !missing, status: missing ? 404 : 200, json: async () => body };
    },
    detail: async () => "Not Found",
    sessionExpired: () => {},
  };
  vm.createContext(sandbox);
  vm.runInContext(`${fs.readFileSync(path.join(STATIC, "personal.js"), "utf8")}\nthis.IraPersonal = IraPersonal;`, sandbox, { filename: "personal.js" });
  return { sandbox, sent, body: () => byId["#panel-body"] };
}

function section(body, title) {
  return descendants(body).find((node) => node.tag === "section" && node.children[0] && node.children[0].textContent === title);
}

(async () => {
  const { sandbox, sent, body } = harness();
  await sandbox.IraPersonal.open("knows");
  const fast = section(body(), "Answers without the model");
  assert.ok(fast, "the fast path has its section");
  const words = fast.textContent;
  // Only the built-in routes this server has; the learned ones in words, with their state.
  assert.ok(words.includes("The price of NIFTY") && !words.includes("trading desk"), words);
  assert.ok(words.includes("When you ask “nifty ka scene kya hai”, Ira reads the price you name from the market feed."), words);
  assert.ok(words.includes("in use · answered 3 times"), words);
  assert.ok(words.includes("Ira reads your note “Work list”.") && words.includes("waiting for a second"), words);

  // The switch for all of it, a built-in route's own, and forgetting a learned one.
  const boxes = descendants(fast).filter((node) => node.tag === "input" && node.attributes.type === "checkbox");
  assert.strictEqual(boxes.length, 2);
  boxes[0].checked = false;
  await boxes[0].handlers.change();
  boxes[1].checked = false;
  await boxes[1].handlers.change();
  const forget = descendants(section(body(), "Answers without the model")).find((node) => node.tag === "button" && node.textContent === "Forget it");
  await forget.handlers.click();
  // The requests' bodies were made in the page's realm: compared as JSON.
  const changes = sent.filter((request) => request.method !== "GET");
  assert.deepStrictEqual(
    JSON.parse(JSON.stringify(changes.map(({ url, method, json }) => [method, url, json ?? null]))),
    [
      ["PATCH", "/v1/me/fast-path", { on: false }],
      ["PATCH", "/v1/me/fast-path", { seeds: { price: false } }],
      ["DELETE", "/v1/me/fast-path/routes/fp_1", null],
    ],
  );

  // A server without the fast path still shows what Ira knows.
  const older = harness({ fastPath: false });
  await older.sandbox.IraPersonal.open("knows");
  assert.strictEqual(section(older.body(), "Answers without the model"), undefined);
  assert.ok(section(older.body(), "What Ira may notice"));
  console.log("knows scenarios: ok");
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
