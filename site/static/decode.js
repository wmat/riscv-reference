// Instruction decoder over window.DECODE_DATA:
// {n: name, x: "RV32"|"RV64"|null, w: width, m: match, k: mask, a: assembly,
//  f: [[field, [[hi, lo], ...], left_shift, sign_extend], ...]}
(function () {
  "use strict";
  const input = document.getElementById("dec");
  const out = document.getElementById("decout");
  const XREG = /^(xd|xs\d|rd|rs\d|xd_xs1)$/;

  function esc(s) {
    return String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  }

  function field(word, segs, shift, sext) {
    let v = 0n, width = 0;
    for (const [hi, lo] of segs) {
      const n = hi - lo + 1;
      v = (v << BigInt(n)) | ((word >> BigInt(lo)) & ((1n << BigInt(n)) - 1n));
      width += n;
    }
    v <<= BigInt(shift);
    width += shift;
    if (sext && (v >> BigInt(width - 1)) & 1n) v -= 1n << BigInt(width);
    return v;
  }

  function run() {
    let s = input.value.trim().replace(/^0x/i, "").replace(/[_\s]/g, "");
    if (!/^[0-9a-f]+$/i.test(s) || s.length > 8) {
      out.innerHTML = s ? "<p class='dim'>Enter up to 8 hex digits.</p>" : "";
      return;
    }
    const word = BigInt("0x" + s);
    const width = (word & 3n) === 3n ? 32 : 16;
    const hits = window.DECODE_DATA.filter(d => d.w === width && (word & BigInt(d.k)) === BigInt(d.m));
    let html = `<p class="dim">${width}-bit instruction word 0x${word.toString(16).padStart(width / 4, "0")} — ` +
      `${hits.length} matching encoding${hits.length === 1 ? "" : "s"}.</p>`;
    for (const h of hits) {
      const vals = h.f.map(([name, segs, sh, sx]) => [name, field(word, segs, sh, sx)]);
      const asm = h.a.replace(/\b[a-z_][a-z0-9_]*\b/g, tok => {
        const f = vals.find(v => v[0] === tok);
        if (!f) return tok;
        if (XREG.test(tok)) return "x" + f[1];
        if (/^(vd|vs\d)$/.test(tok)) return "v" + f[1];
        if (/^(fd|fs\d)$/.test(tok)) return "f" + f[1];
        return f[1].toString();
      });
      html += `<div class="dechit"><h3><a href="inst/${encodeURIComponent(h.n)}.html">${esc(h.n)}</a>` +
        (h.x ? ` <span class="dim small">${h.x}</span>` : "") + `</h3>` +
        `<pre class="asm">${esc(h.n + " " + asm)}</pre>` +
        (vals.length ? `<table class="ops"><tr>${vals.map(v => `<th class="mono">${esc(v[0])}</th>`).join("")}</tr>` +
          `<tr>${vals.map(v => `<td class="mono">${v[1]} <span class="dim">(0x${(v[1] < 0n ? -v[1] : v[1]).toString(16)}${v[1] < 0n ? ", neg" : ""})</span></td>`).join("")}</tr></table>` : "") +
        `</div>`;
    }
    if (!hits.length) html += "<p>No instruction in the database matches this encoding.</p>";
    out.innerHTML = html;
  }

  input.addEventListener("input", () => { history.replaceState(null, "", "#" + input.value.trim()); run(); });
  if (location.hash.length > 1) input.value = decodeURIComponent(location.hash.slice(1));
  run();
  input.focus();
})();
