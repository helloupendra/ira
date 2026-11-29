// Ira's answers carry light markdown inside their lines: **bold** and `code`. It is drawn as
// DOM nodes and never as HTML, because an answer is untrusted text. Line breaks, list markers
// and everything else stay as written (an answer keeps white-space: pre-wrap).
//
// Feed items come as Telegram-style HTML (<b>, <i>, <u>, <s>, <code>, <pre>, <a>,
// <blockquote>). telegram() draws those tags from an allow-list, as new elements: any other
// tag is dropped and its words kept as text, a link goes only to http, https or mailto, and
// every attribute but a link's address is ignored. Nothing is ever parsed as HTML.
const IraMarkup = (() => {
  const INLINE = /(\*\*[^*\n]+?\*\*|`[^`\n]+`)/;

  function write(el, text, doc = document) {
    const nodes = [];
    // split() with a capture group: the odd pieces are what INLINE matched, the even ones text.
    String(text || "")
      .split(INLINE)
      .forEach((part, index) => {
        if (!part) return;
        if (index % 2 === 1 && part.startsWith("**")) {
          const strong = doc.createElement("strong");
          strong.textContent = part.slice(2, -2);
          nodes.push(strong);
        } else if (index % 2 === 1) {
          const code = doc.createElement("code");
          code.textContent = part.slice(1, -1);
          nodes.push(code);
        } else {
          nodes.push(doc.createTextNode(part));
        }
      });
    el.replaceChildren(...nodes);
  }

  // Telegram's tags, and the element each becomes.
  const TAGS = {
    b: "strong", strong: "strong", i: "em", em: "em", u: "u", ins: "u",
    s: "s", strike: "s", del: "s", code: "code", pre: "pre", a: "a",
    blockquote: "blockquote", "tg-spoiler": "span", span: "span",
  };
  const TAG = /<(\/?)([a-zA-Z][\w-]*)((?:\s[^<>]*)?)\/?>/g;
  const HREF = /\shref\s*=\s*("([^"]*)"|'([^']*)'|([^\s"'>]+))/i;
  const NAMED = { lt: "<", gt: ">", amp: "&", quot: '"', apos: "'", nbsp: " " };
  const MAX_DEPTH = 16;

  function decode(text) {
    return text.replace(/&(#x[0-9a-f]{1,6}|#[0-9]{1,7}|[a-z]{2,6});/gi, (whole, name) => {
      if (name[0] !== "#") return NAMED[name.toLowerCase()] ?? whole;
      const point = name[1] === "x" || name[1] === "X" ? parseInt(name.slice(2), 16) : parseInt(name.slice(1), 10);
      return point > 0 && point <= 0x10ffff && !(point >= 0xd800 && point <= 0xdfff) ? String.fromCodePoint(point) : whole;
    });
  }

  function safeHref(attributes) {
    const found = HREF.exec(attributes || "");
    if (!found) return null;
    const raw = decode(found[2] ?? found[3] ?? found[4] ?? "").trim();
    try {
      const url = new URL(raw);
      return ["http:", "https:", "mailto:"].includes(url.protocol) ? url.href : null;
    } catch {
      return null; // a relative or broken address: shown as words only
    }
  }

  function telegram(el, html, doc = document) {
    const root = { node: null, tag: null, children: [] };
    const stack = [root];
    const add = (node) => {
      const top = stack[stack.length - 1];
      if (top.node) top.node.append(node);
      else top.children.push(node);
    };
    const text = String(html || "");
    let last = 0;
    for (const match of text.matchAll(TAG)) {
      if (match.index > last) add(doc.createTextNode(decode(text.slice(last, match.index))));
      last = match.index + match[0].length;
      const name = match[2].toLowerCase();
      if (name === "br" && !match[1]) {
        add(doc.createTextNode("\n"));
        continue;
      }
      const kind = TAGS[name];
      if (!kind) continue; // an unknown tag: gone, its words stay
      if (match[1]) {
        // A closing tag closes the latest open one of its name, and any left open inside it.
        const at = stack.map((entry) => entry.tag).lastIndexOf(name);
        if (at > 0) stack.length = at;
        continue;
      }
      if (stack.length > MAX_DEPTH) continue;
      const node = doc.createElement(kind);
      if (kind === "a") {
        const href = safeHref(match[3]);
        if (href) {
          node.setAttribute("href", href);
          node.setAttribute("target", "_blank");
          node.setAttribute("rel", "noopener noreferrer nofollow");
        }
      }
      add(node);
      stack.push({ node, tag: name });
    }
    if (last < text.length) add(doc.createTextNode(decode(text.slice(last))));
    el.replaceChildren(...root.children);
  }

  return { write, telegram };
})();

if (typeof module !== "undefined") module.exports = IraMarkup; // the scenario tests
