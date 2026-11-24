// Client-side search over window.SEARCH_INDEX: [name, description, url, kind]
(function () {
  "use strict";
  const KIND = { i: "inst", c: "csr", e: "ext" };
  const root = window.SITE_ROOT || "";
  const HEX = /^\s*(0x)?([0-9a-f]{4}|[0-9a-f]{8})\s*$/i;

  function score(q, name, desc) {
    const n = name.toLowerCase();
    if (n === q) return 0;
    if (n.startsWith(q)) return 1 + n.length / 100;
    const parts = n.split(/[._]/);
    if (parts.some(p => p.startsWith(q))) return 2 + n.length / 100;
    if (n.includes(q)) return 3 + n.length / 100;
    const d = desc.toLowerCase();
    const words = q.split(/\s+/).filter(Boolean);
    if (words.length && words.every(w => d.includes(w) || n.includes(w))) return 5 + d.length / 1000;
    return Infinity;
  }

  function search(q) {
    q = q.trim().toLowerCase();
    if (!q || !window.SEARCH_INDEX) return [];
    const out = [];
    for (const it of window.SEARCH_INDEX) {
      const s = score(q, it[0], it[1]);
      if (s !== Infinity) out.push([s, it]);
    }
    out.sort((a, b) => a[0] - b[0] || a[1][0].localeCompare(b[1][0]));
    return out.slice(0, 40).map(x => x[1]);
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function attach(box) {
    const input = box.querySelector("input");
    const list = box.querySelector(".results");
    let sel = -1;

    function render() {
      const q = input.value;
      let hits = search(q);
      let html = "";
      if (HEX.test(q)) {
        html += `<li><a href="${root}decode.html#${encodeURIComponent(q.trim())}"><b>Decode</b><span>${esc(q.trim())}</span><em>decoder</em></a></li>`;
      }
      html += hits.map(h => `<li><a href="${root}${h[2]}"><b>${esc(h[0])}</b><span>${esc(h[1])}</span><em>${KIND[h[3]]}</em></a></li>`).join("");
      list.innerHTML = html;
      list.hidden = !html;
      sel = html ? 0 : -1;
      mark();
    }
    function mark() {
      [...list.children].forEach((li, i) => li.classList.toggle("sel", i === sel));
      const cur = list.children[sel];
      if (cur) cur.scrollIntoView({ block: "nearest" });
    }
    input.addEventListener("input", render);
    input.addEventListener("focus", () => { if (input.value) render(); });
    input.addEventListener("keydown", e => {
      const n = list.children.length;
      if (e.key === "ArrowDown") { sel = Math.min(n - 1, sel + 1); mark(); e.preventDefault(); }
      else if (e.key === "ArrowUp") { sel = Math.max(0, sel - 1); mark(); e.preventDefault(); }
      else if (e.key === "Enter") {
        const a = list.children[sel] && list.children[sel].querySelector("a");
        if (a) location.href = a.href;
      } else if (e.key === "Escape") { list.hidden = true; input.blur(); }
    });
    document.addEventListener("click", e => { if (!box.contains(e.target)) list.hidden = true; });
  }

  function init() {
    document.querySelectorAll(".search").forEach(attach);
    document.addEventListener("keydown", e => {
      if (e.key === "/" && !/^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName)) {
        const inp = document.querySelector(".search.big input") || document.querySelector(".search input");
        if (inp) { inp.focus(); e.preventDefault(); }
      }
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
