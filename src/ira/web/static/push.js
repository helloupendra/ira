// Notifications with the app closed (Web Push), for the feed's owner: a high item from their
// own systems wakes this device. The server says whether this person has them at all
// (GET /v1/me/push answers 404 for everyone else) and gives its public key; this browser
// subscribes with it on a tap, and the server keeps the subscription. sw.js shows what comes.
//
// On iPhone and iPad, only a web app opened from the Home Screen may ask (iOS 16.4 and later),
// and only from a tap, so the permission prompt is the first thing the button does.
// Loaded after app.js (api, detail, $) and before personal.js, which puts card() on the
// Your devices page.
"use strict";

const IraPush = (() => {
  const MINE = "ira.push.id"; // this browser's subscription, by its id on the server

  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(props)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "text") node.textContent = value;
      else if (key === "className") node.className = value;
      else if (key.startsWith("on")) node.addEventListener(key.slice(2).toLowerCase(), value);
      else if (key === "checked" || key === "disabled" || key === "hidden") node[key] = Boolean(value);
      else node.setAttribute(key, value === true ? "" : String(value));
    }
    for (const child of children.flat()) {
      if (child === null || child === undefined || child === false) continue;
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  async function call(path, options = {}) {
    const response = await api(path, options);
    if (!response.ok) {
      const problem = new Error(await detail(response));
      problem.status = response.status;
      throw problem;
    }
    return response.status === 204 ? null : response.json();
  }

  const mine = () => Number(localStorage.getItem(MINE)) || null;
  const remember = (id) => {
    try {
      localStorage.setItem(MINE, String(id));
    } catch {
      /* a private window: this browser is not marked as on, and can turn on again */
    }
  };
  const forget = () => {
    try {
      localStorage.removeItem(MINE);
    } catch {
      /* nothing kept */
    }
  };

  // --- what this browser can do -------------------------------------------------------------

  function apple() {
    // iPadOS says it is a Mac; a Mac has no touch screen.
    return /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  }

  function standalone() {
    return navigator.standalone === true || (typeof matchMedia === "function" && matchMedia("(display-mode: standalone)").matches);
  }

  function supported() {
    return "serviceWorker" in navigator && typeof PushManager !== "undefined" && typeof Notification !== "undefined";
  }

  // What this browser is called in the list: "iPhone (Home Screen)", "Chrome on Mac".
  function label() {
    const ua = navigator.userAgent;
    const system = /iPhone/.test(ua) ? "iPhone" : /iPad/.test(ua) || (apple() && /Macintosh/.test(ua)) ? "iPad" : /Android/.test(ua) ? "Android" : /Windows/.test(ua) ? "Windows" : /Macintosh/.test(ua) ? "Mac" : /Linux/.test(ua) ? "Linux" : "";
    if (standalone()) return system ? `${system} (Home Screen)` : "Home Screen app";
    const browser = /Edg\//.test(ua) ? "Edge" : /Firefox\//.test(ua) ? "Firefox" : /Chrome\//.test(ua) ? "Chrome" : /Safari\//.test(ua) ? "Safari" : "";
    if (browser && system) return `${browser} on ${system}`;
    return browser || system || "A browser";
  }

  function keyBytes(text) {
    const base64 = text.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (text.length % 4)) % 4);
    return Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  }

  // A subscription made for another server key can never be reached: the server dropped it.
  function sameKey(subscription, publicKey) {
    const made = subscription.options && subscription.options.applicationServerKey;
    if (!made) return true;
    const want = keyBytes(publicKey);
    const have = new Uint8Array(made);
    return have.length === want.length && have.every((byte, i) => byte === want[i]);
  }

  // This browser's subscription, if it has one. getRegistration, not ready: ready never
  // settles where no service worker was registered (a plain http:// address).
  async function local() {
    if (!supported()) return null;
    const registration = await navigator.serviceWorker.getRegistration();
    return registration ? registration.pushManager.getSubscription() : null;
  }

  // --- on and off ---------------------------------------------------------------------------

  // From the button's click, so iOS shows its prompt: nothing may be awaited before it.
  async function turnOn(publicKey) {
    const permission = await Notification.requestPermission();
    if (permission !== "granted") throw new Error(permission === "denied" ? blocked() : "Notifications stay off: the question was closed without an answer.");
    const pushManager = (await navigator.serviceWorker.ready).pushManager;
    let subscription = await pushManager.getSubscription();
    if (subscription && !sameKey(subscription, publicKey)) {
      await subscription.unsubscribe();
      subscription = null;
    }
    subscription = subscription || (await pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(publicKey) }));
    const view = await call("/v1/me/push/subscriptions", { method: "POST", json: { ...subscription.toJSON(), label: label() } });
    remember(view.id);
    return view;
  }

  async function turnOff() {
    const id = mine();
    if (id) {
      try {
        await call(`/v1/me/push/subscriptions/${id}`, { method: "DELETE" });
      } catch (problem) {
        if (problem.status !== 404) throw problem; // gone already: off is off
      }
    }
    forget();
    const subscription = await local();
    if (subscription) await subscription.unsubscribe();
  }

  // Signing out turns them off here: a signed-out browser must not keep showing the alerts.
  async function signOut() {
    try {
      await turnOff();
    } catch {
      forget();
    }
  }

  function blocked() {
    return apple()
      ? "Notifications are blocked for Ira. Turn them on in the iPhone's Settings → Notifications → Ira, then come back here."
      : "Notifications are blocked for Ira in this browser. Allow them in the site's settings (the icon beside the address), then come back here.";
  }

  // --- the card on Your devices ---------------------------------------------------------------

  function when(seconds) {
    if (!seconds) return "never";
    const ago = Date.now() / 1000 - seconds;
    if (ago < 60) return "just now";
    if (ago < 3600) return `${Math.round(ago / 60)} min ago`;
    if (ago < 86400) return `${Math.round(ago / 3600)} h ago`;
    return new Date(seconds * 1000).toLocaleDateString();
  }

  // The Notifications section, or null when this server has none for this person.
  async function card() {
    let state;
    try {
      state = await call("/v1/me/push");
    } catch (problem) {
      if (problem.status === 404) return null;
      throw problem;
    }
    const box = el("section", { className: "stack push", "aria-labelledby": "push-title" });
    await draw(box, state);
    return box;
  }

  async function draw(box, state) {
    const subscription = await local().catch(() => null);
    const listed = state.subscriptions.some((s) => s.id === mine());
    const on = Boolean(subscription && listed && sameKey(subscription, state.public_key));
    const status = el("p", { className: "muted small", role: "status" });
    const error = el("p", { className: "error", role: "alert" });
    const redraw = async (note) => {
      const fresh = await call("/v1/me/push");
      await draw(box, fresh);
      if (note) box.querySelector('[role="status"]').textContent = note;
    };
    const act = (button, work) => async () => {
      button.disabled = true;
      error.textContent = "";
      try {
        await work();
      } catch (problem) {
        error.textContent = problem.message;
        button.disabled = false;
      }
    };

    const controls = el("div", { className: "row" });
    let lead;
    if (!supported()) {
      lead = apple() && !standalone()
        ? "On iPhone, Ira can notify you only from its Home Screen app: in Safari tap Share, then Add to Home Screen, open Ira from your Home Screen, and turn notifications on here."
        : "This browser cannot show notifications from Ira.";
    } else if (Notification.permission === "denied") {
      lead = blocked();
    } else if (on) {
      lead = "On in this browser. A high item in your feed comes even with Ira closed.";
      const test = el("button", { type: "button", className: "btn btn-ghost", text: "Send a test" });
      test.addEventListener(
        "click",
        act(test, async () => {
          const sent = await call("/v1/me/push/test", { method: "POST" });
          await redraw(sent.sent ? `Sent to ${sent.sent} ${sent.sent === 1 ? "browser" : "browsers"}. It should arrive in a few seconds.` : "It reached no browser. Turn notifications off and on again here.");
        }),
      );
      const off = el("button", { type: "button", className: "text-btn danger", text: "Turn off in this browser" });
      off.addEventListener(
        "click",
        act(off, async () => {
          await turnOff();
          await redraw("Turned off in this browser.");
        }),
      );
      controls.append(test, off);
    } else {
      lead = "Let Ira wake this device when something urgent comes, such as a desk alert, even with the app closed.";
      const start = el("button", { type: "button", className: "btn btn-primary", text: "Turn on notifications" });
      start.addEventListener(
        "click",
        act(start, async () => {
          await turnOn(state.public_key);
          await redraw("On. Send a test to see one arrive.");
        }),
      );
      controls.append(start);
    }

    const warn = el("input", { type: "checkbox", checked: state.warn, role: "switch" });
    warn.addEventListener("change", async () => {
      error.textContent = "";
      try {
        await call("/v1/me/push", { method: "PATCH", json: { warn: warn.checked } });
      } catch (problem) {
        warn.checked = !warn.checked;
        error.textContent = problem.message;
      }
    });

    const list = el("ul", { className: "cards", "aria-label": "Browsers with notifications on" });
    for (const each of state.subscriptions) {
      const remove = el("button", { type: "button", className: "btn btn-ghost", text: "Remove" });
      remove.addEventListener(
        "click",
        act(remove, async () => {
          await call(`/v1/me/push/subscriptions/${each.id}`, { method: "DELETE" });
          if (each.id === mine()) {
            forget();
            const here = await local();
            if (here) await here.unsubscribe();
          }
          await redraw();
        }),
      );
      const here = each.id === mine() && on ? " (this browser)" : "";
      list.append(
        el(
          "li",
          { className: "card row push-browser" },
          el("span", {}, el("strong", { text: `${each.label}${here}` }), el("span", { className: "muted small", text: ` on since ${when(each.created_at)}, last sent ${when(each.last_used_at)}` })),
          remove,
        ),
      );
    }

    box.replaceChildren(
      el("h3", { id: "push-title", text: "Notifications" }),
      el("p", { className: "muted small", text: lead }),
      controls.children.length ? controls : null,
      el("label", { className: "switch" }, el("span", { text: "Warn items too, when your mode shows them at once (Market items in Market mode)" }), warn),
      el("p", { className: "muted small", text: "A notification shows the item's first line and where it is from, never the rest of it." }),
      state.subscriptions.length ? list : null,
      status,
      error,
    );
  }

  // --- what was shown -----------------------------------------------------------------------

  // Close the notifications the person has now seen here: one item (answered), or a category
  // (open on screen).
  async function clear({ id, category } = {}) {
    if (!("serviceWorker" in navigator)) return;
    try {
      const reg = await navigator.serviceWorker.getRegistration();
      if (!reg || !reg.getNotifications) return;
      for (const shown of await reg.getNotifications()) {
        const data = shown.data || {};
        if ((id !== undefined && data.id === id) || (category && data.category === category)) shown.close();
      }
    } catch {
      /* nothing to close */
    }
  }

  // A tapped notification while the app is open: the service worker asks it to go there.
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.addEventListener("message", (event) => {
      const message = event.data || {};
      if (message.type !== "ira-open" || typeof message.url !== "string") return;
      const url = new URL(message.url, location.origin);
      if (url.origin !== location.origin) return;
      history.replaceState(null, "", url.pathname + url.search + url.hash);
      if (typeof IraPersonal !== "undefined") IraPersonal.openLink();
    });
  }

  return { card, clear, signOut, label };
})();
