// The web app's notifications card: push.js runs as it is, with a browser's parts stubbed (a
// small DOM, the service worker's PushManager, Notification). What is checked: an iPhone's
// Safari tab is told to use the Home Screen app; a tap asks for permission before anything
// else, subscribes with the server's key and sends the subscription; a refusal subscribes
// nothing; turning off and signing out forget this browser. Run by tests/test_web_push.py.
"use strict";
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const SOURCE = fs.readFileSync(path.join(__dirname, "../src/ira/web/static/push.js"), "utf8");
// PUBLIC TEST DATA, not secrets: two public keys from RFC 8291's published example. Each line
// says so to both secret scanners (detect-secrets, gitleaks).
const SERVER_A = "BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8"; // pragma: allowlist secret gitleaks:allow
const SERVER_B = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"; // pragma: allowlist secret gitleaks:allow
const SAFARI_IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1";
const CHROME_MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36";

function makeDocument() {
  function element(tag) {
    const el = {
      tag,
      children: [],
      attributes: {},
      handlers: {},
      className: "",
      disabled: false,
      checked: false,
      hidden: false,
      get textContent() {
        return this.text !== undefined ? this.text : this.children.map((c) => c.textContent).join("");
      },
      set textContent(value) {
        this.children = [];
        this.text = String(value);
      },
      setAttribute(name, value) {
        this.attributes[name] = String(value);
      },
      addEventListener(type, handler) {
        this.handlers[type] = handler;
      },
      append(...nodes) {
        this.text = undefined;
        this.children.push(...nodes);
      },
      replaceChildren(...nodes) {
        this.children = [];
        this.text = undefined;
        this.children.push(...nodes.filter((n) => n !== null && n !== undefined));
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
        const role = /^\[role="(\w+)"\]$/.exec(selector);
        return role ? this.all((n) => n.attributes.role === role[1])[0] || null : null;
      },
    };
    return el;
  }
  return { createElement: element, createTextNode: (text) => ({ tag: "#text", textContent: String(text) }) };
}

function world({ userAgent = SAFARI_IPHONE, standalone = true, push = true, permission = "default", answer = "granted", feedOwner = true } = {}) {
  const asked = []; // what the page asked the server
  const order = []; // what it asked the browser, in order
  const stored = {};
  let subscription = null;
  let nextId = 5;
  const server = { public_key: SERVER_A, warn: false, subscriptions: [] };
  const subscribe = (options) => {
    order.push("subscribe");
    const endpoint = `https://web.push.apple.com/test-${nextId}`;
    subscription = {
      endpoint,
      options: { applicationServerKey: options.applicationServerKey.buffer },
      toJSON: () => ({ endpoint, expirationTime: null, keys: { p256dh: "BKEY", auth: "AUTH" } }),
      unsubscribe: async () => {
        order.push("unsubscribe");
        subscription = null;
        return true;
      },
    };
    return subscription;
  };
  const pushManager = { getSubscription: async () => subscription, subscribe: async (options) => subscribe(options) };
  const registration = { pushManager, getNotifications: async () => [] };
  const navigator = {
    userAgent,
    standalone,
    maxTouchPoints: /iPhone/.test(userAgent) ? 5 : 0,
    serviceWorker: { ready: Promise.resolve(registration), getRegistration: async () => registration, addEventListener() {} },
  };
  const Notification = {
    permission,
    requestPermission: async () => {
      order.push("permission");
      Notification.permission = answer;
      return answer;
    },
  };
  const reply = (status, body) => ({ ok: status < 300, status, detail: body && body.detail, json: async () => JSON.parse(JSON.stringify(body)) });
  const api = async (address, { method = "GET", json } = {}) => {
    asked.push({ method, address, json: json && JSON.parse(JSON.stringify(json)) });
    if (!feedOwner) return reply(404, { detail: "Not Found" });
    if (address === "/v1/me/push" && method === "GET") return reply(200, server);
    if (address === "/v1/me/push/subscriptions" && method === "POST") {
      const view = { id: nextId++, label: json.label, service: "web.push.apple.com", created_at: 1, last_used_at: null };
      server.subscriptions.push(view);
      return reply(201, view);
    }
    if (address.startsWith("/v1/me/push/subscriptions/") && method === "DELETE") {
      server.subscriptions = server.subscriptions.filter((s) => `/v1/me/push/subscriptions/${s.id}` !== address);
      return reply(204, null);
    }
    if (address === "/v1/me/push/test") return reply(200, { sent: 1, removed: 0, failed: 0 });
    return reply(404, { detail: "Not Found" });
  };
  const sandbox = {
    document: makeDocument(),
    navigator,
    Notification,
    localStorage: {
      getItem: (k) => (k in stored ? stored[k] : null),
      setItem: (k, v) => (stored[k] = String(v)),
      removeItem: (k) => delete stored[k],
    },
    matchMedia: () => ({ matches: standalone }),
    api,
    detail: async (response) => response.detail,
    atob,
    URL,
    Uint8Array,
    Date,
    history: { replaceState() {} },
    location: { origin: "https://ira.example.com" },
  };
  if (push) sandbox.PushManager = function PushManager() {};
  vm.createContext(sandbox);
  vm.runInContext(SOURCE, sandbox, { filename: "push.js" });
  const IraPush = vm.runInContext("IraPush", sandbox);
  return { IraPush, asked, order, stored, server, sandbox };
}

const words = (node) => node.textContent;
const button = (card, text) => card.all((n) => n.tag === "button" && n.textContent === text)[0];

(async () => {
  // An iPhone's Safari tab has no PushManager: the card says how to get the Home Screen app.
  {
    const w = world({ standalone: false, push: false });
    const card = await w.IraPush.card();
    assert.match(words(card), /Add to Home Screen/);
    assert.equal(button(card, "Turn on notifications"), undefined);
  }

  // Not the feed's owner: there is no card at all.
  {
    const w = world({ feedOwner: false });
    assert.equal(await w.IraPush.card(), null);
  }

  // The Home Screen app: a tap asks first, then subscribes with the server's key, then tells
  // the server, which keeps this browser as on.
  {
    const w = world();
    const card = await w.IraPush.card();
    const start = button(card, "Turn on notifications");
    assert.ok(start);
    await start.handlers.click();
    assert.deepEqual(w.order, ["permission", "subscribe"]);
    const sent = w.asked.find((a) => a.method === "POST");
    assert.deepEqual(sent.json, { endpoint: "https://web.push.apple.com/test-5", expirationTime: null, keys: { p256dh: "BKEY", auth: "AUTH" }, label: "iPhone (Home Screen)" });
    assert.equal(w.stored["ira.push.id"], "5");
    assert.ok(button(card, "Send a test"), "the card shows it on");
    assert.match(words(card), /iPhone \(Home Screen\) \(this browser\)/);

    // Off: the server forgets it, then the browser does.
    await button(card, "Turn off in this browser").handlers.click();
    assert.ok(w.asked.some((a) => a.method === "DELETE" && a.address === "/v1/me/push/subscriptions/5"));
    assert.deepEqual(w.order, ["permission", "subscribe", "unsubscribe"]);
    assert.equal(w.stored["ira.push.id"], undefined);
    assert.ok(button(card, "Turn on notifications"));
  }

  // A "Don't Allow": nothing is subscribed, nothing is sent, and the card says where to fix it.
  {
    const w = world({ answer: "denied" });
    const card = await w.IraPush.card();
    await button(card, "Turn on notifications").handlers.click();
    assert.deepEqual(w.order, ["permission"]);
    assert.ok(!w.asked.some((a) => a.method === "POST"));
    assert.match(words(card), /Settings → Notifications → Ira/);
  }

  // A key that changed on the server: the old subscription goes and a new one is made.
  {
    const w = world({ userAgent: CHROME_MAC, standalone: false });
    const card = await w.IraPush.card();
    await button(card, "Turn on notifications").handlers.click();
    assert.equal(w.asked.find((a) => a.method === "POST").json.label, "Chrome on Mac");
    w.server.public_key = SERVER_B;
    const again = await w.IraPush.card();
    const restart = button(again, "Turn on notifications");
    assert.ok(restart, "a subscription for the old key does not count as on");
    await restart.handlers.click();
    assert.deepEqual(w.order, ["permission", "subscribe", "permission", "unsubscribe", "subscribe"]);
  }

  // Signing out turns them off here; with nothing on, it asks the server nothing.
  {
    const w = world();
    await w.IraPush.signOut();
    assert.deepEqual(w.asked, []);
    const card = await w.IraPush.card();
    await button(card, "Turn on notifications").handlers.click();
    await w.IraPush.signOut();
    assert.ok(w.asked.some((a) => a.method === "DELETE"));
    assert.equal(w.order[w.order.length - 1], "unsubscribe");
  }
  console.log("push scenarios: ok");
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
