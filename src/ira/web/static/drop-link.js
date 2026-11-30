// The page a drop link opens. Whoever has the link chooses files or writes text and sends it,
// once, to the person who gave it; nothing ever comes back from that person's Drop. First what
// is coming is announced (the text goes then), then each file in a request of its own, so a
// dropped connection resumes from the file it was on. Everything is drawn with textContent.
"use strict";

(() => {
  const body = document.body;
  const $ = (id) => document.getElementById(id);
  const MB = 1024 * 1024;
  const limits = {
    files: Number(body.dataset.maxFiles) || 20,
    file: (Number(body.dataset.maxFileMb) || 95) * MB,
    total: (Number(body.dataset.maxTotalMb) || 200) * MB,
    text: Number(body.dataset.maxText) || 20000,
  };
  // Drawn from a blob only for images a browser shows without running anything: never SVG.
  const PREVIEWS = ["image/png", "image/jpeg", "image/gif", "image/webp"];
  const base = `/d/${encodeURIComponent(location.pathname.split("/")[2] || "")}`;

  let chosen = []; // { file, url }
  let sendToken = null; // once the send is claimed, what is chosen can no longer change
  let next = 0; // the next file to go
  let busy = false;

  class Stopped extends Error {}

  function bytes(n) {
    if (n < 1024) return `${n} B`;
    if (n < MB) return `${(n / 1024).toFixed(0)} KB`;
    return `${(n / MB).toFixed(1)} MB`;
  }

  function extension(name) {
    const match = /\.([A-Za-z0-9]{1,5})$/.exec(name || "");
    return match ? match[1] : "";
  }

  function node(tag, className, text) {
    const made = document.createElement(tag);
    if (className) made.className = className;
    if (text !== undefined) made.textContent = text;
    return made;
  }

  function add(files) {
    if (sendToken !== null || busy) return;
    for (const file of files) {
      if (!file || chosen.some((entry) => entry.file === file)) continue;
      const url = PREVIEWS.includes(file.type) && file.size <= 30 * MB ? URL.createObjectURL(file) : null;
      chosen.push({ file, url });
    }
    paint();
  }

  function remove(entry) {
    if (entry.url) URL.revokeObjectURL(entry.url);
    chosen = chosen.filter((other) => other !== entry);
    paint();
  }

  function total() {
    return chosen.reduce((sum, entry) => sum + entry.file.size, 0);
  }

  function problem() {
    if (chosen.length > limits.files) return `Ek baar mein ${limits.files} files tak. Kuch hataiye. · Up to ${limits.files} files at a time.`;
    if (chosen.some((entry) => entry.file.size > limits.file)) return `Har file ${limits.file / MB} MB tak: laal wali hataiye. · Each file can be up to ${limits.file / MB} MB.`;
    if (total() > limits.total) return `Sab milakar ${limits.total / MB} MB tak. · ${limits.total / MB} MB in all, at most.`;
    if ($("text").value.length > limits.text) return `Text ${limits.text.toLocaleString("en-IN")} characters tak. · Text is limited to ${limits.text} characters.`;
    return "";
  }

  function tile(entry) {
    const { file } = entry;
    const li = node("li", file.size > limits.file ? "preview too-big" : "preview");
    let thumb;
    if (entry.url) {
      thumb = node("img", "thumb");
      thumb.src = entry.url;
      thumb.alt = "";
    } else {
      thumb = node("span", "thumb", extension(file.name) || "file");
    }
    const drop = node("button", "remove", "×");
    drop.type = "button";
    drop.disabled = busy || sendToken !== null;
    drop.setAttribute("aria-label", `Hataiye: ${file.name || "file"}`);
    drop.addEventListener("click", () => remove(entry));
    li.append(thumb, node("span", "name", file.name || "file"), node("span", "size", bytes(file.size)), drop);
    return li;
  }

  function paint() {
    $("previews").replaceChildren(...chosen.map(tile));
    const locked = busy || sendToken !== null;
    const issue = problem();
    if (!busy) $("error").textContent = issue;
    const empty = !chosen.length && !$("text").value.trim();
    $("go").disabled = locked || Boolean(issue) || empty;
    $("go").hidden = sendToken !== null && !busy;
    $("go").textContent = chosen.length ? `Bhejiye (${chosen.length} ${chosen.length === 1 ? "file" : "files"})` : "Bhejiye";
    for (const id of ["choose", "text", "name"]) $(id).disabled = locked;
    $("zone").classList.toggle("locked", locked);
  }

  function progress(done, all) {
    const part = all ? Math.min(1, done / all) : 1;
    $("bar").value = part;
    return part;
  }

  function status(text) {
    $("status").textContent = text;
  }

  // 404: the link no longer works; 429: too many tries; otherwise the server's own words.
  function answer(code, data) {
    if (code === 404) {
      body.dataset.state = "gone";
      throw new Stopped();
    }
    if (code === 429) {
      body.dataset.state = "slow";
      throw new Stopped();
    }
    if (code < 200 || code >= 300) {
      const said = data && typeof data.detail === "string" ? data.detail : `HTTP ${code}`;
      throw new Error(`Nahi gaya: ${said}. · Not sent.`);
    }
    return data || {};
  }

  async function start() {
    let response;
    try {
      response = await fetch(`${base}/send`, {
        method: "POST",
        credentials: "omit",
        headers: { "Content-Type": "application/json", "X-Ira-Request": "1" },
        body: JSON.stringify({
          name: $("name").value.trim(),
          text: $("text").value,
          files: chosen.map((entry) => ({ name: entry.file.name || "file", size: entry.file.size })),
        }),
      });
    } catch {
      throw new Error("Network nahi mila. Dobara koshish kariye. · The connection dropped. Try again.");
    }
    return answer(response.status, await response.json().catch(() => null));
  }

  // XMLHttpRequest, not fetch: only it says how much of an upload has gone.
  function upload(entry, before, all) {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      form.append("file", entry.file, entry.file.name || "file");
      const request = new XMLHttpRequest();
      request.open("POST", `${base}/file`);
      request.setRequestHeader("X-Ira-Request", "1");
      request.setRequestHeader("X-Ira-Send", sendToken);
      request.responseType = "json";
      request.upload.addEventListener("progress", (event) => {
        if (!event.lengthComputable) return;
        const part = progress(before + entry.file.size * (event.loaded / event.total), all);
        status(`${next + 1} / ${chosen.length} · ${Math.round(part * 100)}%`);
      });
      request.addEventListener("load", () => {
        try {
          resolve(answer(request.status, request.response));
        } catch (error) {
          reject(error);
        }
      });
      request.addEventListener("error", () => reject(new Error("Network toot gaya. Jahan ruka wahin se: Dobara koshish kariye. · The connection dropped; try again to carry on.")));
      request.send(form);
    });
  }

  function done() {
    busy = false;
    progress(1, 1);
    for (const entry of chosen) if (entry.url) URL.revokeObjectURL(entry.url);
    body.dataset.state = "done";
  }

  async function send() {
    if (busy || (!chosen.length && !$("text").value.trim()) || problem()) return;
    busy = true;
    $("retry").hidden = true;
    $("error").textContent = "";
    $("progress").hidden = false;
    paint();
    const all = total();
    try {
      if (sendToken === null) {
        status("Shuru ho raha hai… · Starting…");
        const started = await start();
        if (started.done) return done();
        sendToken = started.send;
        next = 0;
      }
      for (; next < chosen.length; next += 1) {
        const before = chosen.slice(0, next).reduce((sum, entry) => sum + entry.file.size, 0);
        status(`${next + 1} / ${chosen.length} · ${Math.round(progress(before, all) * 100)}%`);
        const kept = await upload(chosen[next], before, all);
        if (kept.done) break;
      }
      done();
    } catch (error) {
      busy = false;
      if (error instanceof Stopped) return;
      paint();
      $("error").textContent = error.message;
      // Before the send was claimed, Bhejiye tries again; after, Retry carries on from here.
      $("retry").hidden = sendToken === null;
    }
  }

  if (body.dataset.state !== "open") return;

  $("choose").addEventListener("click", () => $("pick").click());
  $("pick").addEventListener("change", () => {
    add([...$("pick").files]);
    $("pick").value = "";
  });
  $("text").addEventListener("input", paint);
  $("send").addEventListener("submit", (event) => {
    event.preventDefault();
    send();
  });
  $("retry").addEventListener("click", send);

  const zone = $("zone");
  const hasFiles = (event) => Boolean(event.dataTransfer && [...event.dataTransfer.types].includes("Files"));
  window.addEventListener("dragover", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    zone.classList.add("over");
  });
  window.addEventListener("dragleave", (event) => {
    if (event.relatedTarget === null) zone.classList.remove("over");
  });
  window.addEventListener("drop", (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    zone.classList.remove("over");
    add([...event.dataTransfer.files]);
  });
  // A pasted photo is a file to send; pasted words go into the text box as usual.
  document.addEventListener("paste", (event) => {
    const files = event.clipboardData ? [...event.clipboardData.files] : [];
    if (!files.length) return;
    event.preventDefault();
    add(files);
  });
  window.addEventListener("beforeunload", (event) => {
    if (busy) event.preventDefault();
  });
  paint();
})();
