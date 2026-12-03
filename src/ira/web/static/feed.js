// Your feed: what your own systems sent to Ira (a trading desk's alerts, your GitHub activity),
// in categories and sections, newest first and live. Only the feed's owner has one: the menu
// entries appear when /v1/me/feed/categories answers, and stay hidden for everyone else.
// An item's text is Telegram-style HTML, drawn by IraMarkup.telegram from an allow-list of
// tags; nothing else here is HTML. The markup is plain and classed (feed-*), with data-*
// for state, so a later design can restyle it without touching what it does.
// Loaded after app.js (api) and markup.js; personal.js opens it as the "feed" panel and
// passes it the event stream's `event: feed` frames.
"use strict";

const IraFeed = (() => {
  const SEEN = "ira.feed.seen"; // {"Market\nTrades": the newest id seen there}
  const VIEW = "ira.feed.view"; // {category, section}: where it was last open
  const PAGE = 50;
  const EMPTY = "Nothing here yet. What your own systems send to Ira (a trading desk's alerts, your GitHub activity) shows here, newest first, as it arrives.";
  let categories = null; // what the server says, or null: no feed for this person
  let seen = null;
  let view = { category: null, section: "" };
  let open = null; // the panel while it shows the feed: {root, list, more, items, hasMore}
  let loading = null; // the first refresh after signing in
  let focus = null; // an item to bring into view once it is drawn (a notification's)

  // Notifications this device showed that the person has now seen here (push.js).
  const seenHere = (what) => typeof IraPush !== "undefined" && IraPush.clear(what);

  // --- small helpers ------------------------------------------------------------------

  function load(key, fallback) {
    try {
      const value = JSON.parse(localStorage.getItem(key) || "null");
      return value && typeof value === "object" ? value : fallback;
    } catch {
      return fallback;
    }
  }

  function save(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* a private window: unread marks last until the page closes */
    }
  }

  function node(tag, className, text) {
    const made = document.createElement(tag);
    if (className) made.className = className;
    if (text !== undefined) made.textContent = text;
    return made;
  }

  const key = (category, section) => `${category}\n${section}`;

  function stamp(at) {
    const date = new Date(at * 1000);
    const time = node("time", "feed-time");
    time.dateTime = date.toISOString();
    time.textContent = date.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    return time;
  }

  // --- unread marks -------------------------------------------------------------------
  // The server keeps them (read on one client, read on all) and sends `unread` with the
  // categories. A server without them leaves `unread` out: then this browser counts alone.

  const marked = (category) => typeof category.unread === "number";

  function unread(category, section) {
    if (marked(category)) return section.unread > 0;
    return section.last_id > (seen[key(category.name, section.name)] || 0);
  }

  const anyUnread = (category) => category.sections.some((s) => unread(category, s));

  function markSeen(category, sectionName) {
    if (marked(category)) {
      const upto = Math.max(0, ...category.sections.filter((s) => !sectionName || s.name === sectionName).map((s) => s.last_id));
      const wasUnread = category.sections.some((s) => (!sectionName || s.name === sectionName) && s.unread > 0);
      for (const section of category.sections) if (!sectionName || section.name === sectionName) section.unread = 0;
      category.unread = category.sections.reduce((sum, s) => sum + s.unread, 0);
      if (!wasUnread || !upto) return;
      const json = { category: category.name, upto_id: upto };
      if (sectionName) json.section = sectionName;
      api("/v1/me/feed/read", { method: "PUT", json })
        .then((response) => (response.ok ? response.json() : null))
        .then((counts) => counts && counted(counts))
        .catch(() => {});
      return;
    }
    for (const section of category.sections) {
      if (!sectionName || section.name === sectionName) seen[key(category.name, section.name)] = section.last_id;
    }
    save(SEEN, seen);
  }

  // A category's counts from the server: a read, an answer or an item on any client.
  function counted(counts) {
    const category = (categories || []).find((c) => c.name === counts.category);
    if (!category) return false;
    category.unread = counts.unread;
    category.high = counts.high;
    category.urgent = counts.urgent || null;
    for (const section of category.sections) {
      const now = counts.sections && counts.sections[section.name];
      if (now) Object.assign(section, now);
    }
    return true;
  }

  function showEntries() {
    const has = Boolean(categories && categories.length && categories.some(anyUnread));
    for (const button of document.querySelectorAll('[data-panel="feed"]')) {
      button.hidden = !categories;
      button.classList.toggle("has-new", has);
      const dot = button.querySelector(".feed-dot");
      if (dot) dot.hidden = !has;
    }
  }

  // --- the server ---------------------------------------------------------------------

  async function refresh() {
    try {
      const response = await api("/v1/me/feed/categories");
      categories = response.ok ? await response.json() : null;
    } catch {
      categories = null;
    }
    if (categories && seen === null) {
      seen = load(SEEN, null);
      if (seen === null && categories.some(marked)) seen = {};
      if (seen === null) {
        // The first time: what is there already is not news.
        seen = {};
        for (const category of categories) markSeen(category, "");
      }
    }
    showEntries();
    return categories;
  }

  async function loadItems(older) {
    if (!open) return;
    const query = new URLSearchParams({ limit: String(PAGE) });
    if (view.category) query.set("category", view.category);
    if (view.section) query.set("section", view.section);
    const last = open.items[open.items.length - 1];
    if (older && last) {
      query.set("before", String(last.at));
      query.set("before_id", String(last.id));
    }
    const asked = open;
    const response = await api(`/v1/me/feed?${query}`);
    if (open !== asked) return; // another tab was chosen meanwhile
    if (!response.ok) throw new Error(response.status === 404 ? "There is no feed for you on this server." : "The feed did not load. Try again.");
    const rows = await response.json();
    open.hasMore = response.headers.get("X-Has-More") === "true";
    for (const item of rows) {
      open.items.push(item);
      open.list.append(itemNode(item));
    }
    drawState();
    const wanted = focus !== null && Array.from(open.list.children).find((li) => li.dataset && li.dataset.id === String(focus));
    if (wanted) {
      focus = null;
      wanted.dataset.focus = "";
      if (wanted.scrollIntoView) wanted.scrollIntoView({ block: "center" });
    }
  }

  // --- drawing ------------------------------------------------------------------------

  function itemNode(item) {
    const li = node("li", "feed-item");
    li.dataset.severity = item.severity;
    li.dataset.id = String(item.id);
    const meta = node("p", "feed-meta");
    if (!view.section) meta.append(node("span", "feed-item-section", item.section));
    meta.append(stamp(item.at));
    if (item.severity !== "info") meta.append(node("span", `chip feed-severity ${item.severity}`, item.severity === "high" ? "High" : "Warn"));
    const text = node("div", "feed-text");
    IraMarkup.telegram(text, item.text);
    li.append(meta, text);
    // A high item waits for an answer: reading it is not enough.
    if (item.severity === "high" && item.acked === false) {
      li.dataset.waiting = "";
      const answer = node("button", "btn btn-ghost feed-ack", "Theek hai");
      answer.type = "button";
      answer.addEventListener("click", () => ack(item, li, answer));
      li.append(answer);
    }
    return li;
  }

  async function ack(item, li, answer) {
    answer.disabled = true;
    try {
      const response = await api(`/v1/me/feed/${item.id}/ack`, { method: "PUT" });
      if (!response.ok) throw new Error("not answered");
      answered(item.id);
      counted(await response.json());
      drawTabs();
      showEntries();
    } catch {
      answer.disabled = false;
    }
  }

  // An item answered here or on another client: its button goes, and its notification.
  function answered(id) {
    seenHere({ id });
    if (!open) return;
    const item = open.items.find((i) => i.id === id);
    if (item) item.acked = true;
    const li = Array.from(open.list.children).find((n) => n.dataset && n.dataset.id === String(id));
    const button = li && li.querySelector(".feed-ack");
    if (li) delete li.dataset.waiting;
    if (button) button.hidden = true;
  }

  function tab(label, selected, isNew, count, choose, high = 0) {
    const button = node("button", "feed-tab");
    button.type = "button";
    button.setAttribute("role", "tab");
    button.setAttribute("aria-selected", String(selected));
    button.append(node("span", "feed-tab-name", label));
    if (count !== undefined) button.append(node("span", "feed-count", String(count)));
    if (high > 0) button.append(node("span", "chip feed-severity high feed-high", String(high)));
    const dot = node("span", "feed-dot");
    dot.hidden = !isNew;
    dot.setAttribute("aria-label", "new");
    button.append(dot);
    button.addEventListener("click", choose);
    return button;
  }

  function current() {
    return (categories || []).find((c) => c.name === view.category) || null;
  }

  function drawTabs() {
    if (!open) return;
    const category = current();
    const cats = node("div", "feed-tabs feed-categories");
    cats.setAttribute("role", "tablist");
    cats.setAttribute("aria-label", "Categories");
    for (const each of categories) {
      cats.append(tab(each.name, each === category, each !== category && anyUnread(each), undefined, () => choose(each.name, ""), each.high || 0));
    }
    const sections = node("div", "feed-tabs feed-sections");
    sections.setAttribute("role", "tablist");
    sections.setAttribute("aria-label", `Sections of ${category.name}`);
    sections.append(tab("All", !view.section, false, category.count, () => choose(category.name, "")));
    for (const section of category.sections) {
      const here = view.section === section.name;
      sections.append(tab(section.name, here, !here && unread(category, section), section.count, () => choose(category.name, section.name)));
    }
    open.tabs.replaceChildren(cats, sections);
  }

  function drawState() {
    if (!open) return;
    open.empty.hidden = open.items.length > 0;
    open.more.hidden = !open.hasMore;
  }

  function choose(category, section) {
    view = { category, section };
    save(VIEW, view);
    show();
  }

  function show() {
    if (!open) return;
    const category = current();
    if (!category) {
      open.tabs.replaceChildren();
      open.list.replaceChildren();
      open.items = [];
      open.hasMore = false;
      drawState();
      return;
    }
    markSeen(category, view.section);
    seenHere({ category: category.name }); // on screen here: its notifications have done their job
    showEntries();
    open = { ...open, items: [], hasMore: false };
    open.list.replaceChildren();
    open.empty.textContent = EMPTY;
    drawTabs();
    drawState();
    const asked = open;
    loadItems(false).catch((problem) => {
      asked.empty.hidden = false;
      asked.empty.textContent = problem.message;
    });
  }

  async function render(body) {
    await refresh();
    if (!categories) throw new Error("There is no feed for you on this server.");
    if (!categories.some((c) => c.name === view.category)) view = { category: categories.length ? categories[0].name : null, section: "" };
    if (!current() || !current().sections.some((s) => s.name === view.section)) view.section = "";
    const root = node("div", "feed");
    root.dataset.feed = "";
    const tabs = node("nav", "feed-nav");
    tabs.setAttribute("aria-label", "Your feed");
    const list = node("ol", "feed-items");
    list.setAttribute("aria-live", "polite");
    list.setAttribute("aria-label", "Messages, newest first");
    const empty = node("p", "feed-empty muted", EMPTY);
    const more = node("button", "btn btn-ghost feed-more", "Older");
    more.type = "button";
    more.addEventListener("click", () => {
      more.disabled = true;
      loadItems(true)
        .catch(() => {})
        .finally(() => (more.disabled = false));
    });
    root.append(tabs, list, empty, more);
    body.replaceChildren(root);
    open = { root, tabs, list, empty, more, items: [], hasMore: false };
    show();
  }

  // --- live ---------------------------------------------------------------------------

  // A new item from the event stream: counted, marked unread, and shown at once when its
  // category and section are on screen.
  function pushed(frame) {
    const item = frame && frame.item;
    if (!item || !categories) return;
    const server = categories.some(marked) || Boolean(frame.unread);
    let category = categories.find((c) => c.name === item.category);
    let known = Boolean(category);
    if (!category) {
      category = { name: item.category, count: 0, last_at: 0, last_id: 0, sections: [] };
      if (server) Object.assign(category, { unread: 0, high: 0, urgent: null });
      categories.push(category);
    }
    let section = category.sections.find((s) => s.name === item.section);
    if (!section) {
      known = false;
      section = { name: item.section, count: 0, last_at: 0, last_id: 0 };
      if (server) Object.assign(section, { unread: 0, high: 0 });
      category.sections.push(section);
    }
    for (const each of [category, section]) {
      each.count += 1;
      each.last_at = Math.max(each.last_at, item.at);
      each.last_id = Math.max(each.last_id, item.id);
    }
    if (frame.unread) counted(frame.unread);
    if (!known) refresh().then(() => open && drawTabs()); // a new name: the server's order
    if (open && !open.root.isConnected) open = null; // the panel closed, or shows another page
    if (open && !view.category) {
      view = { category: item.category, section: "" }; // the first item of an empty feed
      show();
      return;
    }
    const onScreen = open && view.category === item.category && (!view.section || view.section === item.section);
    if (onScreen && !open.items.some((i) => i.id === item.id)) {
      const after = open.items.findIndex((i) => i.at < item.at || (i.at === item.at && i.id < item.id));
      const li = itemNode(item);
      if (after === -1) {
        open.items.push(item);
        open.list.append(li);
      } else {
        open.list.insertBefore(li, open.list.children[after]);
        open.items.splice(after, 0, item);
      }
      markSeen(category, view.section);
      drawState();
    }
    if (open) drawTabs();
    showEntries();
  }

  // Another client read a category (event: feed_read) or answered a high item (feed_ack).
  function changed(frame) {
    if (!frame || !categories) return;
    if (frame.type === "feed_ack") answered(frame.id);
    if (!counted(frame)) {
      refresh().then(() => open && drawTabs());
      return;
    }
    if (open && open.root.isConnected) drawTabs();
    showEntries();
  }

  function entered() {
    seen = null;
    const going = focus !== null ? view : null; // a notification's link came first
    view = going || load(VIEW, { category: null, section: "" });
    loading = refresh();
  }

  function left() {
    categories = null;
    open = null;
    loading = null;
    focus = null;
    showEntries();
  }

  // Once the server said whether this person has a feed (a link waits for it).
  function ready() {
    return loading || (loading = refresh());
  }

  // Open next at this category, with this item brought into view (a notification's link).
  function goTo(category, id) {
    view = { category: String(category), section: "" };
    save(VIEW, view);
    focus = id;
  }

  return { entered, left, render, pushed, changed, ready, goTo, available: () => Boolean(categories) };
})();
