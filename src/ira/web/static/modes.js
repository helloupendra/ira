// Ira's three modes on the web app: Sukoon (calm, where Ira always opens), Market (trading)
// and Kaam (work). A mode changes how Ira looks here, how it talks and how alerts arrive;
// the server keeps it (GET and PUT /v1/me/mode) and says when another device changes it.
// docs/design/modes.md has the whole design.
//
// The mark on the first screen is one object that changes shape with the mode: sixty short
// strokes and one disc, drawn on a canvas. Sukoon's pearl is the disc. Market's ring is the
// same disc with its centre cleared, the strokes standing round it. Kaam's five bars are the
// same strokes combed straight. A switch takes about 900 ms; when the device asks for less
// motion it is a 220 ms cross-fade and nothing travels.
"use strict";

const IraModes = (() => {
  const MODES = ["sukoon", "kaam", "market"];
  const LABEL = { sukoon: "Sukoon", kaam: "Kaam", market: "Market" };
  // What the server answers when a person switches by saying so. Only the whole reply counts.
  const SWITCHED = /^(Market|Kaam|Sukoon) mode on\.$/;
  const MORPH_MS = 760; // the mark's own change of shape
  const SPREAD_MS = 700; // the new look spreading out from the mark
  const HUD_MS = 1600; // how long the small mark stays up when the first screen is not showing
  const STROKES = 60;
  const TAU = Math.PI * 2;
  const PEARL = [[255, 177, 153], [201, 167, 255], [127, 216, 208], [255, 217, 168]];
  const BARS = [0.42, 0.72, 1, 0.72, 0.42];

  const root = document.documentElement;
  const lessMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let mode = "sukoon";
  let supported = true; // false once the server turns out not to know modes
  let voice = 0; // how loud the voice is, 0 to 1, while Ira listens or speaks
  let morph = null; // { from, to, began } while the mark changes shape
  let colours = { ring: [110, 231, 255], bars: [126, 231, 135] };
  let frame = 0;
  let hudTimer = 0;

  // --- the mark -----------------------------------------------------------------------

  const clamp = (x) => (x < 0 ? 0 : x > 1 ? 1 : x);
  const lerp = (a, b, t) => a + (b - a) * t;
  const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - (-2 * t + 2) ** 3 / 2);
  const mix = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
  const rgb = (c, alpha = 1) => `rgba(${Math.round(c[0])},${Math.round(c[1])},${Math.round(c[2])},${alpha})`;
  const angle = (i) => (i / STROKES) * TAU - Math.PI / 2;
  const sway = (i, t) => 0.5 + 0.5 * Math.sin(t / 230 + i * 1.7) * Math.sin(t / 410 + i * 0.63);

  function pearlAt(f) {
    const x = f * PEARL.length;
    const i = Math.floor(x) % PEARL.length;
    return mix(PEARL[i], PEARL[(i + 1) % PEARL.length], x - Math.floor(x));
  }

  // The strokes ranked left to right, so the ring combs sideways into the five bars.
  const rank = (() => {
    const order = Array.from({ length: STROKES }, (_, i) => i);
    order.sort((a, b) => Math.cos(angle(a)) - Math.cos(angle(b)) || Math.sin(angle(a)) - Math.sin(angle(b)));
    const out = [];
    order.forEach((stroke, place) => (out[stroke] = place));
    return out;
  })();

  // The mark in one mode at time t, in a 300-unit square: strokes as
  // [x1, y1, x2, y2, width, colour, alpha], the disc as [radius, how much of its centre is
  // cleared, pearl, glow, alpha], and how much of Market's outer ticks and arcs to draw.
  function shape(which, t) {
    const lively = 0.3 + 0.7 * voice;
    const strokes = [];
    for (let i = 0; i < STROKES; i++) {
      const ca = Math.cos(angle(i));
      const sa = Math.sin(angle(i));
      if (which === "market") {
        const outer = 91 + 17 * sway(i, t) * lively;
        strokes.push([150 + 84 * ca, 150 + 84 * sa, 150 + outer * ca, 150 + outer * sa, 2.4, colours.ring, 0.95]);
      } else if (which === "kaam") {
        const bar = Math.floor(rank[i] / 12);
        const height = 150 * BARS[bar] * (0.62 + 0.38 * sway(bar * 5 + 1, t) * lively);
        const x = 150 + (bar - 2) * 32 + ((rank[i] % 12) - 5.5) * 1.9;
        strokes.push([x, 150 - height / 2, x, 150 + height / 2, 2.3, colours.bars, 1]);
      } else {
        strokes.push([150 + 67 * ca, 150 + 67 * sa, 150 + 67 * ca, 150 + 67 * sa, 2.4, pearlAt(i / STROKES), 0]);
      }
    }
    const disc = which === "sukoon" ? [70 * (1 + 0.04 * voice), 0, 1, 0, 1] : which === "market" ? [70, 0.955, 0, 1, 1] : [60, 0.9, 0, 0, 0];
    return { strokes, disc, furniture: which === "market" ? 1 : 0 };
  }

  // Part of the way from one shape to another; the strokes go in a wave, left to right.
  function blend(A, B, p) {
    if (p <= 0) return A;
    if (p >= 1) return B;
    const strokes = A.strokes.map((a, i) => {
      const b = B.strokes[i];
      const q = ease(clamp(p * 1.4 - (0.4 * rank[i]) / STROKES));
      return [lerp(a[0], b[0], q), lerp(a[1], b[1], q), lerp(a[2], b[2], q), lerp(a[3], b[3], q), lerp(a[4], b[4], q), mix(a[5], b[5], q), lerp(a[6], b[6], q)];
    });
    // The disc keeps the pearl's colours while it is thick and takes the ring's only once it
    // is thin. It appears in the first half of a change and goes in the second; a side that is
    // not there borrows the other side's colours, so nothing changes colour while it fades.
    const [a, b, e] = [A.disc, B.disc, ease(p)];
    const opening = b[1] >= a[1];
    const hole = ease(clamp(opening ? p / 0.7 : (p - 0.3) / 0.7));
    const tint = ease(clamp(opening ? (p - 0.3) / 0.6 : p / 0.6));
    const seen = ease(clamp(b[4] >= a[4] ? p / 0.5 : (p - 0.5) / 0.5));
    const from = a[4] === 0 ? [b[2], b[3]] : [a[2], a[3]];
    const to = b[4] === 0 ? [a[2], a[3]] : [b[2], b[3]];
    const disc = [lerp(a[0], b[0], e), lerp(a[1], b[1], hole), lerp(from[0], to[0], tint), lerp(from[1], to[1], tint), lerp(a[4], b[4], seen)];
    return { strokes, disc, furniture: lerp(A.furniture, B.furniture, e) };
  }

  // The pearl is painted on a canvas of its own, so its edge can be softened without a blur
  // filter (which not every browser has on a canvas).
  const pearlLayer = document.createElement("canvas");

  function drawPearl(pixels, radius, hole, t) {
    if (pearlLayer.width !== pixels) pearlLayer.width = pearlLayer.height = pixels;
    const ctx = pearlLayer.getContext("2d");
    const k = pixels / 300;
    ctx.setTransform(k, 0, 0, k, 0, 0);
    ctx.globalCompositeOperation = "source-over";
    ctx.clearRect(0, 0, 300, 300);
    const body = new Path2D();
    body.arc(150, 150, radius, 0, TAU);
    if (hole > 0.002) body.arc(150, 150, radius * hole, 0, TAU, true);
    const cone = ctx.createConicGradient((t / 14000) * TAU - 2.6, 150, 150);
    PEARL.forEach((c, n) => cone.addColorStop(n / PEARL.length, rgb(c)));
    cone.addColorStop(1, rgb(PEARL[0]));
    ctx.fillStyle = cone;
    ctx.fill(body, "evenodd");
    const shine = ctx.createRadialGradient(150 - radius * 0.34, 150 - radius * 0.42, 0, 150 - radius * 0.34, 150 - radius * 0.42, radius * 0.9);
    shine.addColorStop(0, "rgba(255,255,255,.95)");
    shine.addColorStop(0.5, "rgba(255,255,255,0)");
    ctx.fillStyle = shine;
    ctx.fill(body, "evenodd");
    // keep only what lies inside a disc whose last tenth fades out
    const soft = ctx.createRadialGradient(150, 150, radius * 0.88, 150, 150, radius);
    soft.addColorStop(0, "rgba(0,0,0,1)");
    soft.addColorStop(1, "rgba(0,0,0,0)");
    ctx.globalCompositeOperation = "destination-in";
    ctx.fillStyle = soft;
    ctx.fillRect(0, 0, 300, 300);
  }

  function draw(canvas, S, t) {
    const pixels = Math.round(canvas.clientWidth * Math.min(window.devicePixelRatio || 1, 2));
    if (!pixels) return;
    if (canvas.width !== pixels) canvas.width = canvas.height = pixels;
    const ctx = canvas.getContext("2d");
    const k = pixels / 300;
    ctx.setTransform(k, 0, 0, k, 0, 0);
    ctx.clearRect(0, 0, 300, 300);
    ctx.lineCap = "round";

    // Market's furniture: ticks, a thin ring and two slow arcs
    const f = S.furniture;
    if (f > 0.01) {
      ctx.save();
      ctx.translate(150, 150);
      ctx.scale(lerp(0.88, 1, f), lerp(0.88, 1, f));
      ctx.strokeStyle = rgb(colours.ring);
      ctx.globalAlpha = 0.32 * f;
      ctx.lineWidth = 1;
      for (let i = 0; i < 72; i++) {
        const a = (i / 72) * TAU;
        const [inner, outer] = i % 6 ? [134, 138] : [130.5, 141];
        ctx.beginPath();
        ctx.moveTo(inner * Math.cos(a), inner * Math.sin(a));
        ctx.lineTo(outer * Math.cos(a), outer * Math.sin(a));
        ctx.stroke();
      }
      ctx.globalAlpha = 0.26 * f;
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.arc(0, 0, 124, 0, TAU);
      ctx.stroke();
      for (const [radius, width, alpha, turn, arcs] of [
        [127, 2.4, 0.95, (t / 26000) * TAU, [[0, 0.9], [2.1, 2.45]]],
        [116, 1.3, 0.5, (-t / 38000) * TAU, [[0, 0.52], [3.1, 4.15]]],
      ]) {
        ctx.globalAlpha = alpha * f;
        ctx.lineWidth = width;
        for (const [from, to] of arcs) {
          ctx.beginPath();
          ctx.arc(0, 0, radius, turn + from, turn + to);
          ctx.stroke();
        }
      }
      ctx.restore();
    }

    // the disc: a pearl when whole, a ring when its centre is cleared
    const [radius, hole, pearl, glow, alpha] = S.disc;
    if (alpha > 0.01) {
      const R = radius * (1 + 0.012 * Math.sin(t / 900));
      if (pearl > 0.01) {
        const cast = ctx.createRadialGradient(150, 150 + R * 0.3, R * 0.2, 150, 150 + R * 0.3, R * 1.5);
        cast.addColorStop(0, `rgba(180,150,255,${0.28 * pearl * alpha})`);
        cast.addColorStop(1, "rgba(180,150,255,0)");
        ctx.fillStyle = cast;
        ctx.fillRect(0, 0, 300, 300);
        drawPearl(pixels, R, hole, t);
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalAlpha = alpha * pearl;
        ctx.drawImage(pearlLayer, 0, 0);
        ctx.restore();
      }
      if (glow > 0.01) {
        const haze = ctx.createRadialGradient(150, 150, 0, 150, 150, R * 1.35);
        haze.addColorStop(0, rgb(colours.ring, 0.3 * glow * alpha));
        haze.addColorStop(1, rgb(colours.ring, 0));
        ctx.fillStyle = haze;
        ctx.beginPath();
        ctx.arc(150, 150, R * 1.35, 0, TAU);
        ctx.fill();
        const ring = new Path2D();
        ring.arc(150, 150, R, 0, TAU);
        ring.arc(150, 150, R * hole, 0, TAU, true);
        ctx.save();
        ctx.globalAlpha = alpha * glow;
        ctx.shadowColor = rgb(colours.ring, 0.9);
        ctx.shadowBlur = 12 * k;
        ctx.fillStyle = rgb(colours.ring);
        ctx.fill(ring, "evenodd");
        ctx.restore();
      }
    }

    for (const s of S.strokes) {
      if (s[6] < 0.01) continue;
      ctx.globalAlpha = s[6];
      ctx.strokeStyle = rgb(s[5]);
      ctx.lineWidth = s[4];
      ctx.beginPath();
      ctx.moveTo(s[0], s[1]);
      ctx.lineTo(s[2], s[3]);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  // --- the page -----------------------------------------------------------------------

  const hero = $("#hero");
  const heroMark = $("#hero-mic .mode-mark");
  const hud = $("#mode-hud");
  const switcher = $("#mode-switch");

  const onFirstScreen = () => !hero.hidden && !$("#view-chat").hidden;

  // Market's ring and Kaam's bars take their colour from the page, so both themes read well.
  function readColours() {
    const style = getComputedStyle(root);
    const one = (name, fallback) => {
      const hex = /^#([0-9a-f]{6})$/i.exec(style.getPropertyValue(name).trim());
      return hex ? [0, 2, 4].map((at) => parseInt(hex[1].slice(at, at + 2), 16)) : fallback;
    };
    colours = { ring: one("--mark-ring", colours.ring), bars: one("--mark-bars", colours.bars) };
    // The browser's own bar takes the mode's ground too.
    const ground = style.getPropertyValue("--bg").trim();
    const bar = $('meta[name="theme-color"]');
    if (ground && bar) bar.setAttribute("content", ground);
  }

  // One loop draws the mark wherever it shows: on the first screen it keeps breathing, and
  // it stops when there is nothing to move.
  function tick(now) {
    frame = 0;
    const p = morph ? clamp((now - morph.began) / MORPH_MS) : 1;
    const S = morph ? blend(shape(morph.from, now), shape(morph.to, now), p) : shape(mode, now);
    if (morph && p >= 1) morph = null;
    const first = onFirstScreen();
    if (first) draw(heroMark, S, now);
    if (!hud.hidden) draw($(".mode-mark", hud), S, now);
    if (morph || !hud.hidden || (first && !lessMotion.matches && !document.hidden)) wake();
  }

  function wake() {
    if (supported && !frame) frame = requestAnimationFrame(tick);
  }

  function showSwitcher() {
    for (const button of switcher.querySelectorAll("button")) {
      button.setAttribute("aria-pressed", button.dataset.mode === mode ? "true" : "false");
    }
  }

  // Without the first screen in view there is no mark to change, so a small one comes up
  // with the mode's name and goes again.
  function showHud(which) {
    $("span", hud).textContent = `${LABEL[which]} mode`;
    hud.hidden = false;
    clearTimeout(hudTimer);
    hudTimer = setTimeout(() => (hud.hidden = true), HUD_MS);
  }

  // Give the page a mode's look: its colours, the switcher, and Market's readings.
  function show(which) {
    if (offered === which) closeOffer(); // what was offered has happened
    root.dataset.mode = which;
    readColours();
    showSwitcher();
    wake();
    watchMarket();
  }

  // Put the page in a mode at once: on entering, and when nothing should move.
  function set(to) {
    mode = to;
    morph = null;
    show(to);
  }

  // Change to a mode, with the mark changing shape and the new look spreading out from it.
  // The choice is taken at once; the mark holds its old shape until the page is ready to move.
  function go(to) {
    if (!MODES.includes(to) || to === mode || !supported) return;
    const from = mode;
    const first = onFirstScreen();
    const still = lessMotion.matches;
    mode = to;
    morph = still ? null : { from, to, began: Infinity };
    const apply = () => {
      show(to);
      if (!first) showHud(to);
    };
    const move = () => {
      if (morph && morph.to === to) morph.began = performance.now();
      wake();
    };
    if (!document.startViewTransition) {
      apply();
      return move();
    }
    // Where the mark is now: the new look grows from there.
    const box = first ? $("#hero-mic").getBoundingClientRect() : null;
    const x = box ? box.left + box.width / 2 : window.innerWidth / 2;
    const y = box ? box.top + box.height / 2 : 44;
    document
      .startViewTransition(apply)
      .ready.then(() => {
        move();
        if (still) return; // the style sheet cross-fades it
        const reach = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
        root.animate(
          { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${reach}px at ${x}px ${y}px)`] },
          { duration: SPREAD_MS, easing: "cubic-bezier(0.65, 0, 0.35, 1)", pseudoElement: "::view-transition-new(root)" },
        );
      })
      .catch(move);
  }

  // --- the server ---------------------------------------------------------------------

  async function read() {
    try {
      const response = await api("/v1/me/mode");
      if (!response.ok) return null;
      const held = await response.json();
      showDaily(held.market_daily);
      return MODES.includes(held.mode) ? held.mode : null;
    } catch {
      return null;
    }
  }

  // "ok", "missing" (a server from before modes: the switch still works here) or "failed".
  async function write(to) {
    try {
      const response = await api("/v1/me/mode", { method: "PUT", json: { mode: to } });
      return response.ok ? "ok" : response.status === 404 ? "missing" : "failed";
    } catch {
      return "failed";
    }
  }

  // Signed in. Ira always opens calm, whatever mode it was closed in, and tells the server so.
  async function entered() {
    supported = Boolean(state.info && state.info.permissions.includes("ask"));
    switcher.hidden = !supported;
    if (!supported) return delete root.dataset.mode; // a person who may not ask: the app as it was
    set("sukoon");
    await write("sukoon");
    const now = await read();
    if (now) set(now);
  }

  function sorry(text) {
    if (state.mode === "idle") setStatus(text);
    else state.notice = text;
  }

  // The switcher: change at once, and go back if the server refused.
  async function pick(to) {
    if (to === mode || !supported) return;
    const before = mode;
    go(to);
    if ((await write(to)) !== "failed") return announce(`${LABEL[to]} mode`);
    go(before);
    sorry(`Couldn't switch to ${LABEL[to]} mode.`);
  }

  // Take what the server holds: after coming back to the app, or an older server's reply.
  async function sync() {
    if (!supported) return;
    const now = await read();
    if (now) go(now);
  }

  // The server says the mode changed: a frame on the event stream, from any device.
  function pushed(frame) {
    if (frame && MODES.includes(frame.mode)) go(frame.mode);
  }

  // A reply that switched the mode names it in its last frame. A server that does not yet
  // say so still answers in one fixed line, and then the mode is read back.
  function replied(text, switchedTo) {
    if (MODES.includes(switchedTo)) go(switchedTo);
    else if (SWITCHED.test(String(text || "").trim())) sync();
  }

  // --- an offer -------------------------------------------------------------------------

  // Before the market opens Ira may offer Market mode, and after the close the way back, in
  // the server's own words. It only asks: nothing changes until the person answers.
  const offer = $("#mode-offer");
  const daily = $("#mode-daily-toggle");
  let offered = null;

  function closeOffer() {
    offered = null;
    offer.hidden = true;
  }

  function suggested(frame) {
    if (!supported || !frame || !frame.text || !MODES.includes(frame.mode) || frame.mode === mode) return;
    offered = frame.mode;
    $(".mode-offer-text", offer).textContent = frame.text;
    $('[data-answer="daily"]', offer).hidden = frame.daily !== true;
    offer.hidden = false;
    announce(frame.text);
  }

  // "Roz khud karo": Market comes on by itself each trading morning. Settings shows the
  // switch once the server has said how it is set, and can turn it off again.
  function showDaily(on) {
    if (typeof on !== "boolean") return;
    daily.checked = on;
    $("#mode-daily").hidden = false;
  }

  async function setDaily(on) {
    let taken = false;
    try {
      taken = (await api("/v1/me/mode/daily", { method: "PUT", json: { market: on } })).ok;
    } catch {
      /* said below */
    }
    showDaily(taken ? on : !on);
    if (!taken) sorry("Couldn't change the daily switch to Market mode.");
  }

  offer.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-answer]");
    if (!button || !offered) return;
    const to = offered;
    closeOffer();
    if (button.dataset.answer === "no") return;
    if (button.dataset.answer === "daily") setDaily(true);
    pick(to);
  });
  daily.addEventListener("change", () => setDaily(daily.checked));

  // --- Market's readings ----------------------------------------------------------------

  // The price feed, only while Market's first screen is showing: every 3 seconds while the
  // market trades, every minute otherwise. Nothing is shown that the feed did not send; a
  // reading it has no number for stays a dash.
  const money = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  let marketTimer = 0;
  let asking = false;

  function reading(key, quote) {
    const slot = $(`#mode-readings [data-reading="${key}"]`);
    slot.hidden = !quote;
    if (!quote) return;
    const move = quote.changePercent;
    const known = typeof move === "number";
    $("b", slot).textContent = typeof quote.price === "number" ? money.format(quote.price) : "—";
    $("em", slot).textContent = known ? `${move > 0 ? "▲" : move < 0 ? "▼" : ""} ${Math.abs(move).toFixed(2)}%`.trim() : "";
    $("em", slot).className = known && move > 0 ? "up" : known && move < 0 ? "down" : "";
  }

  function showMarket(feed) {
    const indices = Array.isArray(feed.indices) ? feed.indices : [];
    for (const key of ["NIFTY", "BANKNIFTY", "SENSEX"]) reading(key, indices.find((index) => index.key === key) || {});
    reading("GIFT", feed.gift && typeof feed.gift.price === "number" ? feed.gift : null);
    // After hours the feed names the close on show ("Fri close").
    const chip = $("#mode-chip");
    chip.textContent = feed.chip || "";
    chip.hidden = !feed.chip;
  }

  async function watchMarket() {
    clearTimeout(marketTimer);
    if (asking || !supported || mode !== "market" || !onFirstScreen() || document.hidden) return;
    asking = true;
    let wait = 60000;
    let again = true;
    try {
      const response = await api("/v1/me/market");
      if (response.status === 404) again = false; // no feed on this server: the readings stay dashes
      else if (response.ok) {
        const feed = await response.json();
        showMarket(feed);
        if (feed.state === "open") wait = 3000;
      }
    } catch {
      /* offline or a bad answer: the last readings stay, and it asks again later */
    }
    asking = false;
    if (again) marketTimer = setTimeout(watchMarket, wait);
  }

  switcher.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-mode]");
    if (button) pick(button.dataset.mode);
  });
  // The first screen comes and goes with the conversation; the theme changes the colours.
  new MutationObserver(() => {
    wake();
    watchMarket();
  }).observe(hero, { attributes: true, attributeFilter: ["hidden"] });
  new MutationObserver(() => {
    if (!supported) return;
    readColours();
    wake();
  }).observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => supported && readColours());
  // Coming back to the app is not an opening: the mode stays, unless it changed elsewhere.
  document.addEventListener("visibilitychange", () => {
    if (document.hidden || !state.info) return;
    wake();
    watchMarket();
    sync();
  });
  window.addEventListener("resize", wake);

  // Shown calm from the first paint; entered() tells the server.
  root.dataset.mode = "sukoon";
  if (state.info) entered(); // app.js may have entered the chat already

  return {
    entered,
    pushed,
    replied,
    suggested,
    level(value) {
      voice = clamp(value);
    },
  };
})();
