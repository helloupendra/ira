// The web app's feed: feed.js and markup.js's telegram() run as they are, with a browser's
// parts stubbed. What is checked: only allowed tags become elements, the feed's entries show
// only when the server has a feed for this person, and a live item lands where it belongs.
// Run by tests/test_web_feed.py.
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const STATIC = path.join(__dirname, "../src/ira/web/static");

// A small DOM: elements keep their children, attributes, classes and listeners.
function makeDocument() {
  function element(tag) {
    const attributes = {};
    const classes = new Set();
    const el = {
      tag,
      children: [],
      dataset: {},
      hidden: false,
      handlers: {},
      parent: null,
      get className() {
        return [...classes].join(" ");
      },
      set className(value) {
        classes.clear();
        for (const name of String(value).split(/\s+/)) if (name) classes.add(name);
      },
      classList: {
        toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)),
        contains: (name) => classes.has(name),
      },
      get textContent() {
        return this.text !== undefined ? this.text : this.children.map((c) => c.textContent).join("");
      },
      set textContent(value) {
        this.children = [];
        this.text = String(value);
      },
      get isConnected() {
        let at = this;
        while (at.parent) at = at.parent;
        return at === doc.body;
      },
      setAttribute: (name, value) => (attributes[name] = String(value)),
      getAttribute: (name) => (name in attributes ? attributes[name] : null),
      attributes,
      append(...nodes) {
        for (const child of nodes) {
          child.parent = this;
          this.children.push(child);
        }
        this.text = undefined;
      },
      replaceChildren(...nodes) {
        this.children = [];
        this.text = undefined;
        this.append(...nodes);
      },
      insertBefore(child, before) {
        child.parent = this;
        const at = this.children.indexOf(before);
        this.children.splice(at === -1 ? this.children.length : at, 0, child);
      },
      addEventListener(type, handler) {
        this.handlers[type] = handler;
      },
      all(test) {
        const found = [];
        const walk = (node) => {
          for (const child of node.children || []) {
            if (child.tag !== "#text" && test(child)) found.push(child);
            walk(child);
          }
        };
        walk(this);
        return found;
      },
      querySelector(selector) {
        const name = selector.replace(/^\./, "");
        return this.all((n) => n.classList && n.classList.contains(name))[0] || null;
      },
    };
    return el;
  }
  const doc = {
    createElement: element,
    createTextNode: (text) => ({ tag: "#text", textContent: String(text) }),
    querySelectorAll: (selector) => (selector === '[data-panel="feed"]' ? doc.entries : []),
  };
  doc.body = element("body");
  const entry = () => {
    const button = element("button");
    button.dataset.panel = "feed";
    button.hidden = true;
    const dot = element("span");
    dot.className = "feed-dot";
    dot.hidden = true;
    button.append(dot);
    return button;
  };
  doc.entries = [entry(), entry()];
  return doc;
}

function load(file, sandbox) {
  vm.runInContext(fs.readFileSync(path.join(STATIC, file), "utf8"), sandbox, { filename: file });
}

// --- markup.js: Telegram's tags, drawn from an allow-list ----------------------------------

function shape(node) {
  if (node.tag === "#text") return node.textContent;
  const out = { [node.tag]: node.children.map(shape) };
  if (Object.keys(node.attributes).length) out.attrs = node.attributes;
  return out;
}

function draw(html) {
  const doc = makeDocument();
  const sandbox = { document: doc, URL };
  vm.createContext(sandbox);
  load("markup.js", sandbox);
  const el = doc.createElement("div");
  vm.runInContext("IraMarkup", sandbox).telegram(el, html, doc);
  return el.children.map(shape);
}

assert.deepStrictEqual(draw("<b>BUY</b> NIFTY at <code>112.5</code>"), [{ strong: ["BUY"] }, " NIFTY at ", { code: ["112.5"] }]);
assert.deepStrictEqual(draw("<i>a <b>b</b></i> &lt;b&gt; &amp; &#8377;5"), [{ em: ["a ", { strong: ["b"] }] }, " <b> & ₹5"]);
// What is not on the list is dropped; its words stay as words, never as markup.
assert.deepStrictEqual(draw("<script>alert(1)</script>"), ["alert(1)"]);
assert.deepStrictEqual(draw('<img src=x onerror="alert(1)">hi'), ["hi"]);
assert.deepStrictEqual(draw('<b onclick="x()" style="color:red">bold</b>'), [{ strong: ["bold"] }]);
// Links: only http, https and mailto, and they open apart from Ira.
assert.deepStrictEqual(draw('<a href="javascript:alert(1)">click</a>'), [{ a: ["click"] }]);
assert.deepStrictEqual(draw("<a href='/relative'>here</a>"), [{ a: ["here"] }]);
assert.deepStrictEqual(draw('<a href="https://desk.example.com/t?a=1&amp;b=2">chart</a>'), [
  { a: ["chart"], attrs: { href: "https://desk.example.com/t?a=1&b=2", target: "_blank", rel: "noopener noreferrer nofollow" } },
]);
// A tag left open ends with the text; a stray closing tag is nothing; lines stay as written.
assert.deepStrictEqual(draw("<b>open\n</i>end"), [{ strong: ["open\n", "end"] }]);
assert.deepStrictEqual(draw("<pre>a\nb</pre><br>2 < 3"), [{ pre: ["a\nb"] }, "\n", "2 < 3"]);
assert.deepStrictEqual(draw(""), []);

// --- feed.js ------------------------------------------------------------------------------

const CATEGORIES = [
  { name: "Market", count: 2, last_at: 20, last_id: 2, sections: [
    { name: "Sentinel", count: 1, last_at: 10, last_id: 1 },
    { name: "Trades", count: 1, last_at: 20, last_id: 2 },
  ] },
  { name: "GitHub", count: 1, last_at: 5, last_id: 3, sections: [{ name: "CI", count: 1, last_at: 5, last_id: 3 }] },
];
const ITEMS = [
  { id: 2, category: "Market", section: "Trades", text: "<b>BUY</b> NIFTY", severity: "info", at: 20, received_at: 20 },
  { id: 1, category: "Market", section: "Sentinel", text: "All quiet", severity: "warn", at: 10, received_at: 10 },
];

function world({ feed = true, categories = CATEGORIES, items = ITEMS } = {}) {
  const doc = makeDocument();
  const asked = [];
  const sent = [];
  const stored = {};
  const answer = (status, body, more = "false") => ({
    ok: status < 300,
    status,
    json: async () => JSON.parse(JSON.stringify(body)),
    headers: { get: (name) => (name === "X-Has-More" ? more : null) },
  });
  const sandbox = {
    document: doc,
    URL,
    URLSearchParams,
    localStorage: {
      getItem: (k) => (k in stored ? stored[k] : null),
      setItem: (k, v) => (stored[k] = String(v)),
    },
    api: async (address, { method = "GET", json } = {}) => {
      asked.push(address);
      if (method !== "GET") {
        sent.push({ method, address, json });
        const counts = { category: (json && json.category) || "Market", unread: 0, high: 0, urgent: null, sections: { Trades: { unread: 0, high: 0 }, Sentinel: { unread: 0, high: 0 } } };
        return answer(200, counts);
      }
      if (!feed) return answer(404, { detail: "Not Found" });
      if (address === "/v1/me/feed/categories") return answer(200, categories);
      const query = new URLSearchParams(address.split("?")[1] || "");
      const rows = items.filter((i) => (!query.get("category") || i.category === query.get("category")) && (!query.get("section") || i.section === query.get("section")));
      return answer(200, rows);
    },
  };
  vm.createContext(sandbox);
  load("markup.js", sandbox);
  load("feed.js", sandbox);
  const feedApi = vm.runInContext("IraFeed", sandbox);
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  return { doc, asked, sent, stored, feed: feedApi, settle };
}

const tabs = (root, which) => root.all((n) => n.classList.contains(which))[0].children.map((t) => ({
  name: t.children[0].textContent,
  selected: t.getAttribute("aria-selected") === "true",
  dot: !t.all((n) => n.classList.contains("feed-dot"))[0].hidden,
}));
const shown = (root) => root.all((n) => n.classList.contains("feed-item")).map((li) => li.dataset.id);

(async () => {
  // Someone with no feed: the entries stay hidden, and nothing else is asked.
  {
    const w = world({ feed: false });
    w.feed.entered();
    await w.settle();
    assert.deepStrictEqual(w.doc.entries.map((b) => b.hidden), [true, true]);
    assert.deepStrictEqual(w.asked, ["/v1/me/feed/categories"]);
    assert.strictEqual(w.feed.available(), false);
  }

  // The owner: the entries show, without a dot the first time (what is there is not news).
  const w = world();
  w.feed.entered();
  await w.settle();
  assert.deepStrictEqual(w.doc.entries.map((b) => b.hidden), [false, false]);
  assert.ok(w.doc.entries.every((b) => !b.classList.contains("has-new")));

  // The page: Market first, its sections under it, newest first.
  const body = w.doc.createElement("div");
  w.doc.body.append(body);
  await w.feed.render(body);
  await w.settle();
  const root = body.children[0];
  assert.deepStrictEqual(tabs(root, "feed-categories").map((t) => [t.name, t.selected]), [["Market", true], ["GitHub", false]]);
  assert.deepStrictEqual(tabs(root, "feed-sections").map((t) => t.name), ["All", "Sentinel", "Trades"]);
  assert.ok(w.asked.includes("/v1/me/feed?limit=50&category=Market"));
  assert.deepStrictEqual(shown(root), ["2", "1"]);
  const high = root.all((n) => n.classList.contains("feed-item"))[1];
  assert.strictEqual(high.dataset.severity, "warn");
  assert.strictEqual(root.all((n) => n.classList.contains("feed-text"))[0].children[0].tag, "strong");

  // Live: an item for the open category lands on top; one elsewhere marks its tab.
  w.feed.pushed({ type: "feed", item: { id: 9, category: "Market", section: "Trades", text: "SELL", severity: "high", at: 30, received_at: 30 } });
  assert.deepStrictEqual(shown(root), ["9", "2", "1"]);
  w.feed.pushed({ type: "feed", item: { id: 10, category: "GitHub", section: "CI", text: "<b>app</b>: CI failed", severity: "warn", at: 31, received_at: 31 } });
  assert.deepStrictEqual(shown(root), ["9", "2", "1"]);
  const github = tabs(root, "feed-categories").find((t) => t.name === "GitHub");
  assert.ok(github.dot);
  assert.ok(w.doc.entries.every((b) => b.classList.contains("has-new")));
  // A new category appears as a tab of its own.
  w.feed.pushed({ type: "feed", item: { id: 11, category: "Pager", section: "Desk", text: "up", severity: "info", at: 32, received_at: 32 } });
  assert.deepStrictEqual(tabs(root, "feed-categories").map((t) => t.name), ["Market", "GitHub", "Pager"]);
  // Unread marks are kept by this browser only.
  assert.ok(JSON.parse(w.stored["ira.feed.seen"])["Market\nTrades"] >= 9);

  // Signed out: the entries go.
  w.feed.left();
  assert.deepStrictEqual(w.doc.entries.map((b) => b.hidden), [true, true]);

  // A server that keeps the read marks: its counts are used, opening reads on the server,
  // and a high item waits for "Theek hai".
  {
    const marked = [
      { name: "Market", count: 2, last_at: 20, last_id: 2, unread: 2, high: 1, urgent: { id: 1, at: 10, section: "Sentinel", title: "Down" }, conversation_id: "feed-market", sections: [
        { name: "Trades", count: 1, last_at: 20, last_id: 2, unread: 1, high: 0 },
        { name: "Sentinel", count: 1, last_at: 10, last_id: 1, unread: 1, high: 1 },
      ] },
      { name: "GitHub", count: 1, last_at: 5, last_id: 3, unread: 1, high: 0, urgent: null, conversation_id: "feed-github", sections: [{ name: "CI", count: 1, last_at: 5, last_id: 3, unread: 1, high: 0 }] },
    ];
    const items = [
      { id: 2, category: "Market", section: "Trades", title: "BUY", body: "", text: "BUY", severity: "info", acked: false, at: 20, received_at: 20 },
      { id: 1, category: "Market", section: "Sentinel", title: "Down", body: "", text: "<b>Down</b>", severity: "high", acked: false, at: 10, received_at: 10 },
    ];
    const s = world({ categories: marked, items });
    s.feed.entered();
    await s.settle();
    assert.ok(s.doc.entries.every((b) => b.classList.contains("has-new"))); // the server says unread, first time too
    const page = s.doc.createElement("div");
    s.doc.body.append(page);
    await s.feed.render(page);
    await s.settle();
    const root2 = page.children[0];
    const plain = (value) => JSON.parse(JSON.stringify(value)); // across the sandbox's realm
    assert.deepStrictEqual(plain(s.sent[0]), { method: "PUT", address: "/v1/me/feed/read", json: { category: "Market", upto_id: 2 } });
    const highChip = tabs(root2, "feed-categories")[0];
    assert.ok(highChip);
    assert.ok(root2.all((n) => n.classList.contains("feed-high")).length >= 1);
    const answerButton = root2.all((n) => n.classList.contains("feed-ack"))[0];
    assert.ok(answerButton && !answerButton.hidden);
    await answerButton.handlers.click();
    await s.settle();
    assert.deepStrictEqual(plain(s.sent[1]), { method: "PUT", address: "/v1/me/feed/1/ack" });
    assert.ok(answerButton.hidden);
    // Read on another client: the GitHub dot goes here too.
    s.feed.changed({ type: "feed_read", category: "GitHub", unread: 0, high: 0, urgent: null, sections: { CI: { unread: 0, high: 0 } } });
    assert.ok(!tabs(root2, "feed-categories").find((t) => t.name === "GitHub").dot);
    assert.ok(s.doc.entries.every((b) => !b.classList.contains("has-new")));
    // A live item on screen comes with the server's counts and is read at once.
    s.feed.pushed({ type: "feed", deliver: "now", unread: { category: "Market", unread: 1, high: 0, urgent: null, sections: { Trades: { unread: 1, high: 0 } } }, item: { id: 9, category: "Market", section: "Trades", title: "SELL", body: "", text: "SELL", severity: "info", acked: false, at: 30, received_at: 30 } });
    assert.deepStrictEqual(shown(root2), ["9", "2", "1"]);
    assert.deepStrictEqual(plain(s.sent[2].json), { category: "Market", upto_id: 9 });
  }

  // A notification's link (/#panel=feed&category=GitHub&item=3): once the feed is known, it
  // opens on that category with that item marked.
  {
    const ci = { id: 3, category: "GitHub", section: "CI", text: "<b>app</b>: CI failed", severity: "high", at: 5, received_at: 5 };
    const n = world({ items: [...ITEMS, ci] });
    n.feed.entered();
    n.feed.goTo("GitHub", 3);
    await n.feed.ready();
    assert.ok(n.feed.available());
    const page = n.doc.createElement("div");
    n.doc.body.append(page);
    await n.feed.render(page);
    await n.settle();
    const root3 = page.children[0];
    assert.deepStrictEqual(tabs(root3, "feed-categories").map((t) => [t.name, t.selected]), [["Market", false], ["GitHub", true]]);
    const marked = root3.all((node) => node.dataset && "focus" in node.dataset);
    assert.deepStrictEqual(marked.map((li) => li.dataset.id), ["3"]);
  }
  console.log("feed scenarios: ok");
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
