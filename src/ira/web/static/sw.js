// A minimal service worker: it makes the app installable and keeps the shell
// available offline. It never touches /v1 (the API) or /admin: answers,
// audio and actions must always come from the server, never from a cache.
// It also takes what is shared to the installed app (Share → Ira) for Drop.

const CACHE = "ira-shell-v45";
const SHARE = "ira-share";
const SHELL = [
  "/",
  "/markup.js",
  "/app.js",
  "/theme.js",
  "/modes.js",
  "/feed.js",
  "/personal.js",
  "/live.js",
  "/style.css",
  "/modes.css",
  "/feed.css",
  "/tokens.css",
  "/recorder-worklet.js",
  "/manifest.webmanifest",
  "/icon.svg",
  "/icon-192.png",
  "/icon-512.png",
  "/fonts/geist.woff2",
  "/fonts/geist-mono.woff2",
  "/fonts/instrument-serif.woff2",
  "/fonts/instrument-serif-italic.woff2",
];

self.addEventListener("install", (event) => {
  const fresh = SHELL.map((path) => new Request(path, { cache: "reload" }));
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(fresh)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE && k !== SHARE).map((k) => caches.delete(k)))),
  );
  self.clients.claim();
});

// Share → Ira: keep what was shared, then open the app, which shows it and sends it to
// your Drop only when you say so. Nothing here leaves the phone until then. A post that
// another site made (its page named as the referrer) is not kept at all; one that hides
// its referrer still waits for that yes.
async function keepShared(request) {
  try {
    await caches.delete(SHARE);
    if (request.referrer && new URL(request.referrer).origin !== self.location.origin) return Response.redirect("/", 303);
    const form = await request.formData();
    const cache = await caches.open(SHARE);
    const files = form.getAll("files").filter((file) => typeof file !== "string" && file.size);
    for (const [index, file] of files.entries()) {
      const headers = { "Content-Type": file.type || "application/octet-stream", "X-Name": encodeURIComponent(file.name || "file") };
      await cache.put(`/shared/${index}`, new Response(file, { headers }));
    }
    const words = Object.fromEntries(["title", "text", "url"].map((key) => [key, String(form.get(key) || "")]));
    await cache.put("/shared/meta", new Response(JSON.stringify({ ...words, files: files.length })));
  } catch {
    /* nothing kept: the app opens anyway */
  }
  return Response.redirect("/?share=1", 303);
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method === "POST" && url.origin === self.location.origin && url.pathname === "/share") {
    event.respondWith(keepShared(event.request));
    return;
  }
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/v1/") || url.pathname.startsWith("/admin")) return;
  // Network first, so a new version shows up at once; the cache is the offline fallback.
  // Cloudflare tells browsers to keep a file four hours whatever the server says, so
  // "no-cache" makes the browser ask the server (a page load already does).
  const request = event.request.mode === "navigate" ? event.request : new Request(event.request, { cache: "no-cache" });
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok && SHELL.includes(url.pathname)) {
          // Kept by its path alone: the page asks for "/app.js?v=28", and offline any "?v=" gets it.
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(url.pathname, copy));
        }
        return response;
      })
      .catch(() => offline(event.request, url)),
  );
});

// Offline: a shell file by its path, whatever "?v=" the page put on it. Only a page load falls
// back to the app's page; a script or style that is not kept fails as itself, never as HTML.
async function offline(request, url) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(url.pathname);
  if (hit) return hit;
  if (request.mode === "navigate") return (await cache.match("/")) || Response.error();
  return Response.error();
}
