// Ira's answers carry light markdown inside their lines: **bold** and `code`. It is drawn as
// DOM nodes and never as HTML, because an answer is untrusted text. Line breaks, list markers
// and everything else stay as written (an answer keeps white-space: pre-wrap).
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

  return { write };
})();

if (typeof module !== "undefined") module.exports = IraMarkup; // the scenario test
