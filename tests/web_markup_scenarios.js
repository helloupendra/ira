// markup.js on its own: an answer's **bold** and `code` become nodes, the rest stays text,
// and nothing in an answer is ever read as HTML.
const assert = require("node:assert");
const IraMarkup = require("../src/ira/web/static/markup.js");

function fakeDocument() {
  const element = (tag) => ({
    tag,
    textContent: "",
    children: [],
    replaceChildren(...nodes) {
      this.children = nodes;
    },
  });
  return {
    createElement: element,
    createTextNode: (text) => ({ tag: "#text", textContent: text }),
  };
}

function render(text) {
  const doc = fakeDocument();
  const el = doc.createElement("p");
  IraMarkup.write(el, text, doc);
  return el.children.map((n) => [n.tag, n.textContent]);
}

assert.deepStrictEqual(render("Aaj **29 November 2026** hai, aur abhi **2:27 PM**."), [
  ["#text", "Aaj "],
  ["strong", "29 November 2026"],
  ["#text", " hai, aur abhi "],
  ["strong", "2:27 PM"],
  ["#text", "."],
]);
assert.deepStrictEqual(render("Run `git status` first"), [
  ["#text", "Run "],
  ["code", "git status"],
  ["#text", " first"],
]);
// Lines, list markers and lone stars are left as written.
assert.deepStrictEqual(render("1. NIFTY\n- 2 * 3 = 6\n**not closed"), [
  ["#text", "1. NIFTY\n- 2 * 3 = 6\n**not closed"],
]);
// Bold never spans lines, and markup inside is text, not HTML.
assert.deepStrictEqual(render("**a\nb**"), [["#text", "**a\nb**"]]);
assert.deepStrictEqual(render("**<img src=x onerror=alert(1)>**"), [
  ["strong", "<img src=x onerror=alert(1)>"],
]);
assert.deepStrictEqual(render(""), []);
assert.deepStrictEqual(render(null), []);
console.log("markup scenarios: ok");
