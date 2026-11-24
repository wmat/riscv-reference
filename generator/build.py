#!/usr/bin/env python3
"""Static-site generator for the RISC-V Reference.

Reads instruction, CSR and extension definitions from the RISC-V Unified
Database (https://github.com/riscv/riscv-unified-db) and writes a plain HTML
site with no server-side requirements and no WebAssembly.

Usage:
    python3 generator/build.py [--udb third_party/riscv-unified-db] [--out site]
"""
import argparse
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
from collections import defaultdict

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))

# --------------------------------------------------------------------------
# Instruction categories (the RISC-V analogue of Base / SIMD&FP / SVE / SME)
# --------------------------------------------------------------------------
CATEGORIES = [
    ("base", "Base & Integer",
     "RV32I/RV64I, M, atomics (A), CSR access, fences, hints, cache-block ops, CFI, MOPs."),
    ("bitmanip", "Bit-Manipulation & Scalar Crypto",
     "B (Zba/Zbb/Zbs), Zbc, Zbk*, and the Zk* scalar cryptography extensions."),
    ("fp", "Floating-Point",
     "F, D, Q, Zfh, Zfa, Zfbfmin."),
    ("compressed", "Compressed",
     "C and the Zc* family of 16-bit encodings."),
    ("vector", "Vector",
     "V and the Zv* vector extensions, including vector crypto."),
    ("priv", "Privileged & Debug",
     "Supervisor, Hypervisor, Svinval, Smrnmi, Smctr, Sdext."),
]
CAT_TITLE = {k: t for k, t, _ in CATEGORIES}

PRIV_GROUPS = [
    ("U", "Unprivileged"),
    ("S", "Supervisor"),
    ("VS", "Virtual Supervisor"),
    ("M", "Machine"),
    ("D", "Debug"),
]


def categorize(ext):
    e = ext or ""
    if e.startswith("Zv") or e == "V":
        return "vector"
    if e in ("C",) or e.startswith("Zc"):
        return "compressed"
    if e in ("F", "D", "Q") or e.startswith("Zf"):
        return "fp"
    if e == "B" or e.startswith("Zb") or e.startswith("Zk"):
        return "bitmanip"
    if e in ("S", "H") or e.startswith("Sm") or e.startswith("Ss") or e.startswith("Sv") or e.startswith("Sd"):
        return "priv"
    return "base"


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def esc(s):
    return html.escape(str(s), quote=True)


def text_of(desc):
    """UDB descriptions are either a string or a list of {text: ...} items."""
    if desc is None:
        return ""
    if isinstance(desc, str):
        return desc
    if isinstance(desc, list):
        parts = []
        for d in desc:
            if isinstance(d, dict):
                parts.append(str(d.get("text", "")))
            else:
                parts.append(str(d))
        return "\n\n".join(parts)
    return str(desc)


def inline(s):
    s = esc(s)
    s = re.sub(r"&amp;(#?\w+);", r"&\1;", s)           # keep HTML entities like &ne;
    s = re.sub(r"`\+?([^`]+?)\+?`", r"<code>\1</code>", s)
    s = re.sub(r"&lt;&lt;[^,&]*,([^&]*)&gt;&gt;", r"\1", s)  # <<ref,text>> -> text
    s = re.sub(r"&lt;&lt;([^&]*)&gt;&gt;", r"\1", s)
    s = re.sub(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w_])_([^_\n]+)_(?![\w_])", r"<em>\1</em>", s)
    s = re.sub(r"\{([a-z_]+)\}", r"<var>\1</var>", s)
    return s


def adoc(src):
    """A deliberately small AsciiDoc-ish to HTML converter, enough for UDB prose."""
    src = text_of(src).strip("\n")
    if not src:
        return ""
    lines = src.split("\n")
    out, para, lst = [], [], None
    i = 0

    def flush():
        nonlocal para, lst
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para = []
        if lst:
            tag, items = lst
            out.append(f"<{tag}>" + "".join(f"<li>{inline(x)}</li>" for x in items) + f"</{tag}>")
            lst = None

    while i < len(lines):
        ln = lines[i].rstrip()
        st = ln.strip()
        if st in ("----", "...."):
            flush()
            j = i + 1
            block = []
            while j < len(lines) and lines[j].strip() != st:
                block.append(lines[j])
                j += 1
            out.append("<pre>" + esc("\n".join(block)) + "</pre>")
            i = j + 1
            continue
        if st == "|===":
            flush()
            j = i + 1
            rows = []
            while j < len(lines) and lines[j].strip() != "|===":
                if lines[j].strip():
                    rows.append(lines[j].strip())
                j += 1
            cells_rows = [[c.strip() for c in r.split("|")[1:]] for r in rows]
            out.append("<table class='prose'>" + "".join(
                "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in cells_rows) + "</table>")
            i = j + 1
            continue
        m_adm = re.match(r"^\[(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$", st)
        if m_adm:
            flush()
            out.append(f"<p class='admon'><b>{m_adm.group(1).title()}</b></p>")
            i += 1
            continue
        if re.match(r"^(====+|\*\*\*\*+)$", st) or re.match(r"^\[.*\]$", st) or st.startswith("//"):
            flush()
            i += 1
            continue
        m_li = re.match(r"^(\*+|-)\s+(.*)$", st)
        m_ol = re.match(r"^(\.+|\d+\.)\s+(.*)$", st)
        if m_li or m_ol:
            if para:
                out.append("<p>" + inline(" ".join(para)) + "</p>")
                para = []
            tag = "ul" if m_li else "ol"
            item = (m_li or m_ol).group(2)
            if lst and lst[0] == tag:
                lst[1].append(item)
            else:
                if lst:
                    flush()
                lst = (tag, [item])
            i += 1
            continue
        if not st:
            flush()
            i += 1
            continue
        if st == "+":
            i += 1
            continue
        if lst:   # continuation of a list item
            lst[1][-1] += " " + st
        else:
            para.append(st)
        i += 1
    flush()
    return "\n".join(out)


def cond_text(c, link=True):
    """Render a UDB definedBy condition as HTML."""
    if c is None:
        return ""
    if isinstance(c, list):
        return ", ".join(cond_text(x, link) for x in c)
    if not isinstance(c, dict):
        return esc(c)
    if "extension" in c:
        return cond_text(c["extension"], link)
    if "name" in c and isinstance(c["name"], str):
        n = c["name"]
        s = f'<a href="{{ROOT}}ext/{esc(n)}.html">{esc(n)}</a>' if link else esc(n)
        if c.get("version"):
            s += f" <span class='dim'>{esc(c['version'])}</span>"
        return s
    if "xlen" in c:
        return f"RV{esc(c['xlen'])}"
    for key, word in (("allOf", " and "), ("anyOf", " or "), ("oneOf", " xor ")):
        if key in c:
            parts = [cond_text(x, link) for x in c[key]]
            joined = word.join(parts)
            return f"({joined})" if len(parts) > 1 else joined
    if "noneOf" in c:
        return "not (" + " or ".join(cond_text(x, link) for x in c["noneOf"]) + ")"
    if "not" in c:
        return "not " + cond_text(c["not"], link)
    if "param" in c:
        p = c["param"]
        return esc(p.get("name", "param")) + " " + esc(p.get("equal", p.get("includes", "")))
    return esc(json.dumps(c))


def first_ext(c):
    if isinstance(c, dict):
        if "extension" in c:
            return first_ext(c["extension"])
        if isinstance(c.get("name"), str):
            return c["name"]
        for k in ("allOf", "anyOf", "oneOf"):
            if k in c:
                for x in c[k]:
                    e = first_ext(x)
                    if e:
                        return e
    if isinstance(c, list):
        for x in c:
            e = first_ext(x)
            if e:
                return e
    return None


def all_exts(c, acc):
    if isinstance(c, dict):
        if isinstance(c.get("name"), str) and not ("xlen" in c):
            acc.add(c["name"])
        for v in c.values():
            if isinstance(v, (dict, list)):
                all_exts(v, acc)
    elif isinstance(c, list):
        for x in c:
            all_exts(x, acc)
    return acc


# --------------------------------------------------------------------------
# Encodings
# --------------------------------------------------------------------------
def parse_location(loc):
    """'12|6-2' -> [(12,12),(6,2)] (MSB-first segments)."""
    segs = []
    for part in str(loc).split("|"):
        if "-" in part:
            hi, lo = part.split("-")
            segs.append((int(hi), int(lo)))
        else:
            segs.append((int(part), int(part)))
    return segs


def encoding_model(enc):
    """Return dict with width, match/mask ints, per-bit labels and field list."""
    match = enc["match"]
    width = len(match)
    bits = {}  # bit index -> (kind, label, varname, varbit)
    for idx, ch in enumerate(match):
        b = width - 1 - idx
        if ch in "01":
            bits[b] = ("fixed", ch, None, None)
        else:
            bits[b] = ("dc", "", None, None)
    fields = []
    for v in enc.get("variables") or []:
        segs = parse_location(v["location"])
        total = sum(hi - lo + 1 for hi, lo in segs)
        shift = int(v.get("left_shift", 0) or 0)
        top = total - 1 + shift
        whole = len(segs) == 1 and shift == 0
        for hi, lo in segs:
            n = hi - lo + 1
            for k in range(n):
                vb = top - k
                bits[hi - k] = ("var", v["name"], v["name"], vb)
            top -= n
        fields.append({
            "name": v["name"],
            "location": str(v["location"]),
            "segs": segs,
            "width": total,
            "shift": shift,
            "sext": bool(v.get("sign_extend")),
            "not": v.get("not"),
            "whole": whole,
        })
    m = mk = 0
    for idx, ch in enumerate(match):
        b = width - 1 - idx
        if ch in "01":
            mk |= 1 << b
            if ch == "1":
                m |= 1 << b
    return {"width": width, "match": m, "mask": mk, "bits": bits, "fields": fields, "raw": match}


def encoding_table(model):
    width = model["width"]
    bits = model["bits"]
    field_by_name = {f["name"]: f for f in model["fields"]}
    cells = []  # (hi, lo, kind, label)
    b = width - 1
    while b >= 0:
        kind, label, var, vb = bits[b]
        hi = b
        if kind == "var":
            j = b - 1
            while j >= 0 and bits[j][0] == "var" and bits[j][2] == var and bits[j][3] == bits[j + 1][3] - 1:
                j -= 1
            lo = j + 1
            f = field_by_name[var]
            vhi, vlo = bits[hi][3], bits[lo][3]
            if f["whole"] and (vhi - vlo + 1) == f["width"]:
                text = var
            elif vhi == vlo:
                text = f"{var}[{vhi}]"
            else:
                text = f"{var}[{vhi}:{vlo}]"
            cells.append((hi, lo, "var", text))
        else:
            j = b - 1
            while j >= 0 and bits[j][0] == kind:
                j -= 1
            lo = j + 1
            if kind == "fixed":
                text = "".join(bits[k][1] for k in range(hi, lo - 1, -1))
            else:
                text = "—"
            cells.append((hi, lo, kind, text))
        b = lo - 1
    head = "".join(
        f'<td colspan="{hi-lo+1}" class="bn"><span class="l">{hi}</span>'
        + (f'<span class="r">{lo}</span>' if hi != lo else "") + "</td>"
        for hi, lo, _, _ in cells)
    body = "".join(
        f'<td colspan="{hi-lo+1}" class="{k}">{esc(t)}</td>' for hi, lo, k, t in cells)
    return f'<table class="enc w{width}"><tr>{head}</tr><tr>{body}</tr></table>'


def fmt_hex(v, width):
    return f"0x{v:0{width // 4}x}"


# --------------------------------------------------------------------------
# Page chrome
# --------------------------------------------------------------------------
def page(title, body, root, desc=None, home=False):
    nav = "" if home else f'<nav class="top"><a href="{root}index.html">← Home</a>' \
        f'<span class="sp"></span>{search_box(root)}</nav>'
    body = body.replace("{ROOT}", root)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
{f'<meta name="description" content="{esc(desc)}">' if desc else ''}
<link rel="stylesheet" href="{root}static/style.css">
<script>window.SITE_ROOT = {json.dumps(root)};</script>
<script defer src="{root}static/search-index.js"></script>
<script defer src="{root}static/search.js"></script>
</head>
<body>
{nav}
<main>
{body}
</main>
<footer>
<hr>
<p>Generated from the <a href="https://github.com/riscv/riscv-unified-db">RISC-V Unified Database</a>
at commit <code>{UDB_COMMIT[:10]}</code> ({UDB_DATE}). Instruction and register data © its contributors,
licensed under BSD-3-Clause-Clear / CC-BY-4.0. This is a community resource and is not an official
RISC-V International publication; the <a href="https://docs.riscv.org/">ratified specifications</a> are authoritative.</p>
</footer>
</body>
</html>
"""


def search_box(root, big=False):
    cls = "search big" if big else "search"
    return (f'<div class="{cls}"><input type="search" placeholder="Search instructions, CSRs, extensions… '
            f'(or paste an encoding, e.g. 0x00b50533)" autocomplete="off" spellcheck="false" '
            f'aria-label="Search"><ul class="results" hidden></ul></div>')


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------
def load_dir(path, kind):
    items = {}
    for f in sorted(glob.glob(os.path.join(path, "**", "*.yaml"), recursive=True)):
        with open(f) as fh:
            d = yaml.safe_load(fh)
        if isinstance(d, dict) and d.get("kind") == kind:
            d["_file"] = os.path.relpath(f, UDB)
            items[d["name"]] = d
    return items


def inst_slug(name):
    return name


# --------------------------------------------------------------------------
# Instruction pages
# --------------------------------------------------------------------------
def render_inst(i, exts):
    name = i["name"]
    enc = i["encoding"]
    variants = [("RV32", enc["RV32"]), ("RV64", enc["RV64"])] if "RV32" in enc else [(None, enc)]
    parts = [f"<h1>{esc(name)}</h1>",
             f'<p class="sub">{esc(i.get("long_name", ""))}</p>',
             adoc(i.get("description"))]
    parts.append(f'<p class="meta"><b>Defined by:</b> {cond_text(i.get("definedBy"))}'
                 f' &nbsp;·&nbsp; <b>Category:</b> <a href="{{ROOT}}inst/{i["_cat"]}.html">{esc(CAT_TITLE[i["_cat"]])}</a></p>')

    parts.append("<h2>Encoding</h2>")
    for label, e in variants:
        model = encoding_model(e)
        if label:
            parts.append(f"<h4>{label}</h4>")
        parts.append(encoding_table(model))
        parts.append(f'<p class="meta mono">{model["width"]}-bit &nbsp; match {fmt_hex(model["match"], model["width"])}'
                     f' &nbsp; mask {fmt_hex(model["mask"], model["width"])}</p>')

    parts.append("<h2>Assembly</h2>")
    asm = (name + " " + str(i.get("assembly") or "")).strip()
    parts.append(f'<pre class="asm">{esc(asm)}</pre>')

    fields = encoding_model(variants[-1][1])["fields"]
    if fields:
        parts.append("<h2>Operands</h2><table class='ops'><tr><th>Field</th><th>Bits</th><th>Notes</th></tr>")
        for label, e in variants:
            for f in encoding_model(e)["fields"]:
                notes = []
                if f["sext"]:
                    notes.append("sign-extended")
                if f["shift"]:
                    notes.append(f"scaled: value &lt;&lt; {f['shift']} (low {f['shift']} bits zero)")
                if f["not"] is not None:
                    notes.append(f"must not be {esc(f['not'])}")
                pre = f"<span class='dim'>{label}</span> " if label else ""
                parts.append(f"<tr><td class='mono'>{pre}{esc(f['name'])}</td><td class='mono'>{esc(f['location'])}</td>"
                             f"<td>{'; '.join(notes)}</td></tr>")
            if not label:
                break
        parts.append("</table>")

    if i.get("pseudoinstructions"):
        parts.append("<h2>Pseudoinstructions</h2><table class='ops'><tr><th>When</th><th>Assembly</th></tr>")
        for p in i["pseudoinstructions"]:
            parts.append(f"<tr><td class='mono'>{esc(p.get('when',''))}</td><td class='mono'>{esc(p.get('to',''))}</td></tr>")
        parts.append("</table>")

    acc = i.get("access") or {}
    if acc:
        parts.append("<h2>Execution Modes</h2><table class='ops'><tr>" +
                     "".join(f"<th>{esc(k.upper())}</th>" for k in acc) + "</tr><tr>" +
                     "".join(f"<td>{esc(v)}</td>" for v in acc.values()) + "</tr></table>")
        if i.get("access_detail"):
            parts.append(adoc(i["access_detail"]))

    op = i.get("operation()")
    if op:
        parts.append("<h2>Operation</h2>")
        parts.append(f'<pre class="idl">{esc(op.rstrip())}</pre>')
        parts.append("<p class='dim small'>Written in the UDB's Instruction Definition Language (IDL).</p>")

    if "data_independent_timing" in i:
        parts.append("<h2>Operational Information</h2>")
        parts.append("<p>" + ("This instruction is required to have data-independent timing (Zkt)."
                              if i["data_independent_timing"] else
                              "This instruction is not required to have data-independent timing.") + "</p>")

    parts.append(f'<p class="dim small">Source: <a href="https://github.com/riscv/riscv-unified-db/blob/{UDB_COMMIT}/{i["_file"]}">{esc(i["_file"])}</a></p>')
    return "\n".join(parts)


# --------------------------------------------------------------------------
# CSR pages
# --------------------------------------------------------------------------
def loc_str(f):
    out = []
    for key, lab in (("location", None), ("location_rv32", "RV32"), ("location_rv64", "RV64")):
        if key in f:
            v = str(f[key])
            out.append((f"<span class='dim'>{lab}</span> " if lab else "") + esc(v))
    return "<br>".join(out)


def loc_sort(f):
    v = f.get("location", f.get("location_rv64", f.get("location_rv32", 0)))
    try:
        return int(str(v).split("-")[0])
    except ValueError:
        return 0


def render_csr(c):
    name = c["name"]
    parts = [f"<h1>{esc(name)}</h1>", f'<p class="sub">{esc(c.get("long_name", ""))}</p>']
    rows = []
    if "address" in c:
        rows.append(("Address", f"<span class='mono'>0x{int(c['address']):03x}</span>"))
    if "indirect_address" in c:
        rows.append(("Indirect address", f"<span class='mono'>0x{int(c['indirect_address']):x}</span>"
                     + (f" (slot {esc(c.get('indirect_slot'))})" if c.get("indirect_slot") is not None else "")))
    if "virtual_address" in c:
        rows.append(("Virtual address", f"<span class='mono'>0x{int(c['virtual_address']):03x}</span>"))
    rows.append(("Privilege mode", esc(c.get("priv_mode", ""))))
    rows.append(("Length", esc(c.get("length", ""))))
    rows.append(("Writable", "yes" if c.get("writable") else "no"))
    rows.append(("Defined by", cond_text(c.get("definedBy"))))
    parts.append("<table class='kv'>" + "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows) + "</table>")
    parts.append(adoc(c.get("description")))

    fields = c.get("fields") or {}
    if fields:
        parts.append("<h2>Fields</h2><table class='ops fields'><tr><th>Bits</th><th>Field</th><th>Type</th><th>Reset</th><th>Description</th></tr>")
        for fname, f in sorted(fields.items(), key=lambda kv: -loc_sort(kv[1])):
            t = f.get("type")
            t = esc(t) if t is not None else ("<details><summary>computed</summary><pre class='idl'>"
                                               + esc(str(f.get("type()", "")).strip()) + "</pre></details>"
                                               if "type()" in f else "")
            r = f.get("reset_value")
            r = esc(r) if r is not None else ("<details><summary>computed</summary><pre class='idl'>"
                                               + esc(str(f.get("reset_value()", "")).strip()) + "</pre></details>"
                                               if "reset_value()" in f else "")
            d = f"<b>{esc(f.get('long_name', ''))}</b>" + adoc(f.get("description"))
            if f.get("definedBy"):
                d += f"<p class='dim small'>Defined by: {cond_text(f['definedBy'])}</p>"
            parts.append(f"<tr id='{esc(fname)}'><td class='mono'>{loc_str(f)}</td><td class='mono'>{esc(fname)}</td>"
                         f"<td>{t}</td><td>{r}</td><td>{d}</td></tr>")
        parts.append("</table>")

    for k, lab in (("sw_read()", "Software Read"), ("sw_write()", "Software Write")):
        if c.get(k):
            parts.append(f"<h2>{lab}</h2><pre class='idl'>{esc(str(c[k]).rstrip())}</pre>")
    parts.append(f'<p class="dim small">Source: <a href="https://github.com/riscv/riscv-unified-db/blob/{UDB_COMMIT}/{c["_file"]}">{esc(c["_file"])}</a></p>')
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Extension pages
# --------------------------------------------------------------------------
def render_ext(e, insts, csrs):
    name = e["name"]
    parts = [f"<h1>{esc(name)}</h1>", f'<p class="sub">{esc(e.get("long_name", ""))}</p>']
    vers = e.get("versions") or []
    if vers:
        parts.append("<table class='ops'><tr><th>Version</th><th>State</th><th>Ratified</th></tr>" + "".join(
            f"<tr><td>{esc(v.get('version',''))}</td><td>{esc(v.get('state',''))}</td><td>{esc(v.get('ratification_date','') or '')}</td></tr>"
            for v in vers) + "</table>")
    parts.append(adoc(e.get("description")))
    if insts:
        parts.append(f"<h2>Instructions ({len(insts)})</h2><ul class='idx'>" + "".join(
            f'<li><a href="{{ROOT}}inst/{esc(i["name"])}.html">{esc(i["name"])}</a>: {esc(i.get("long_name",""))}</li>'
            for i in insts) + "</ul>")
    if csrs:
        parts.append(f"<h2>Registers ({len(csrs)})</h2><ul class='idx'>" + "".join(
            f'<li><a href="{{ROOT}}csr/{esc(c["name"])}.html">{esc(c["name"])}</a>: {esc(c.get("long_name",""))}</li>'
            for c in csrs) + "</ul>")
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def write(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)


def main():
    global UDB, UDB_COMMIT, UDB_DATE
    ap = argparse.ArgumentParser()
    ap.add_argument("--udb", default=os.path.join(HERE, "..", "third_party", "riscv-unified-db"))
    ap.add_argument("--out", default=os.path.join(HERE, "..", "site"))
    a = ap.parse_args()
    UDB = os.path.abspath(a.udb)
    out = os.path.abspath(a.out)
    try:
        UDB_COMMIT = subprocess.check_output(["git", "-C", UDB, "rev-parse", "HEAD"], text=True).strip()
        UDB_DATE = subprocess.check_output(["git", "-C", UDB, "log", "-1", "--format=%cs"], text=True).strip()
    except Exception:
        UDB_COMMIT, UDB_DATE = "unknown", "unknown"

    isa = os.path.join(UDB, "spec", "std", "isa")
    insts = load_dir(os.path.join(isa, "inst"), "instruction")
    csrs = load_dir(os.path.join(isa, "csr"), "csr")
    exts = load_dir(os.path.join(isa, "ext"), "extension")
    print(f"loaded {len(insts)} instructions, {len(csrs)} CSRs, {len(exts)} extensions from {UDB_COMMIT[:10]}")

    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    shutil.copytree(os.path.join(HERE, "static"), os.path.join(out, "static"))

    by_cat = defaultdict(list)
    ext_insts = defaultdict(list)
    ext_csrs = defaultdict(list)
    search, decode = [], []

    for name in sorted(insts):
        i = insts[name]
        fe = first_ext(i.get("definedBy")) or "I"
        i["_cat"] = categorize(fe)
        by_cat[i["_cat"]].append(i)
        for e in all_exts(i.get("definedBy"), set()):
            ext_insts[e].append(i)
        write(os.path.join(out, "inst", name + ".html"),
              page(f"{name} — {i.get('long_name','')} — RISC-V Reference", render_inst(i, exts), "../",
                   desc=i.get("long_name")))
        search.append([name, i.get("long_name", ""), f"inst/{name}.html", "i"])
        enc = i["encoding"]
        for label, e in ([("RV32", enc["RV32"]), ("RV64", enc["RV64"])] if "RV32" in enc else [(None, enc)]):
            m = encoding_model(e)
            decode.append({"n": name, "x": label, "w": m["width"], "m": m["match"], "k": m["mask"],
                           "a": str(i.get("assembly") or ""),
                           "f": [[f["name"], [list(s) for s in f["segs"]], f["shift"], int(f["sext"])] for f in m["fields"]]})

    for name in sorted(csrs):
        c = csrs[name]
        for e in all_exts(c.get("definedBy"), set()):
            ext_csrs[e].append(c)
        write(os.path.join(out, "csr", name + ".html"),
              page(f"{name} — {c.get('long_name','')} — RISC-V Reference", render_csr(c), "../",
                   desc=c.get("long_name")))
        search.append([name, c.get("long_name", ""), f"csr/{name}.html", "c"])

    for name in sorted(exts, key=str.lower):
        e = exts[name]
        write(os.path.join(out, "ext", name + ".html"),
              page(f"{name} extension — RISC-V Reference", render_ext(e, ext_insts.get(name, []), ext_csrs.get(name, [])),
                   "../", desc=e.get("long_name")))
        search.append([name, e.get("long_name", ""), f"ext/{name}.html", "e"])

    # ---- instruction category indexes
    def cat_nav(active):
        return "<p class='catnav'>" + " · ".join(
            (f"<b>{esc(t)}</b>" if k == active else f'<a href="{{ROOT}}inst/{k}.html">{esc(t)}</a>')
            for k, t, _ in CATEGORIES) + " · " + \
            ("<b>All</b>" if active == "all" else '<a href="{ROOT}inst/index.html">All</a>') + "</p>"

    def inst_list(lst):
        return "<ul class='idx'>" + "".join(
            f'<li><a href="{{ROOT}}inst/{esc(i["name"])}.html">{esc(i["name"])}</a>: {esc(i.get("long_name",""))}'
            f' <span class="dim small">[{cond_text(i.get("definedBy"), link=False)}]</span></li>' for i in lst) + "</ul>"

    for k, t, d in CATEGORIES:
        lst = by_cat[k]
        write(os.path.join(out, "inst", k + ".html"),
              page(f"{t} Instructions — RISC-V Reference",
                   cat_nav(k) + f"<h1>{esc(t)} Instructions</h1><p class='sub'>{esc(d)} {len(lst)} instructions.</p>" + inst_list(lst),
                   "../"))
    allinst = [insts[n] for n in sorted(insts)]
    write(os.path.join(out, "inst", "index.html"),
          page("All Instructions — RISC-V Reference",
               cat_nav("all") + f"<h1>All Instructions</h1><p class='sub'>{len(allinst)} instructions.</p>" + inst_list(allinst), "../"))

    # ---- CSR indexes
    groups = defaultdict(list)
    for c in csrs.values():
        groups[c.get("priv_mode", "M")].append(c)

    def csr_sort(c):
        return (c.get("address", 1 << 20) if isinstance(c.get("address"), int) else 1 << 20, c["name"])

    def csr_nav(active):
        return "<p class='catnav'>" + " · ".join(
            (f"<b>{esc(t)}</b>" if k == active else f'<a href="{{ROOT}}csr/{k}-index.html">{esc(t)}</a>')
            for k, t in PRIV_GROUPS) + " · " + \
            ("<b>All</b>" if active == "all" else '<a href="{ROOT}csr/index.html">All</a>') + "</p>"

    def csr_table(lst):
        return "<table class='ops csrs'><tr><th>Address</th><th>Name</th><th>Description</th><th>Mode</th><th>Defined by</th></tr>" + "".join(
            f"<tr><td class='mono'>{('0x%03x' % c['address']) if isinstance(c.get('address'), int) else '—'}</td>"
            f"<td class='mono'><a href=\"{{ROOT}}csr/{esc(c['name'])}.html\">{esc(c['name'])}</a></td>"
            f"<td>{esc(c.get('long_name',''))}</td><td>{esc(c.get('priv_mode',''))}</td>"
            f"<td class='small'>{cond_text(c.get('definedBy'), link=False)}</td></tr>" for c in lst) + "</table>"

    for k, t in PRIV_GROUPS:
        lst = sorted(groups.get(k, []), key=csr_sort)
        write(os.path.join(out, "csr", f"{k}-index.html"),
              page(f"{t} CSRs — RISC-V Reference",
                   csr_nav(k) + f"<h1>{esc(t)} CSRs</h1><p class='sub'>{len(lst)} registers, sorted by address.</p>" + csr_table(lst), "../"))
    write(os.path.join(out, "csr", "index.html"),
          page("All CSRs — RISC-V Reference",
               csr_nav("all") + f"<h1>All CSRs</h1><p class='sub'>{len(csrs)} registers, sorted by address.</p>"
               + csr_table(sorted(csrs.values(), key=csr_sort)), "../"))

    # ---- extension index
    def ext_state(e):
        v = (e.get("versions") or [{}])[-1]
        return v.get("state", "")
    ext_rows = "".join(
        f"<tr><td class='mono'><a href=\"{{ROOT}}ext/{esc(n)}.html\">{esc(n)}</a></td><td>{esc(exts[n].get('long_name',''))}</td>"
        f"<td>{esc(ext_state(exts[n]))}</td><td class='num'>{len(ext_insts.get(n, []))}</td><td class='num'>{len(ext_csrs.get(n, []))}</td></tr>"
        for n in sorted(exts, key=str.lower))
    write(os.path.join(out, "ext", "index.html"),
          page("All Extensions — RISC-V Reference",
               f"<h1>All Extensions</h1><p class='sub'>{len(exts)} extensions.</p>"
               "<table class='ops'><tr><th>Name</th><th>Description</th><th>State</th><th>Insts</th><th>CSRs</th></tr>"
               + ext_rows + "</table>", "../"))

    # ---- decoder
    write(os.path.join(out, "decode.html"),
          page("Instruction Decoder — RISC-V Reference",
               "<h1>Instruction Decoder</h1><p class='sub'>Paste a 16- or 32-bit instruction word in hex. "
               "Every matching encoding is listed with its decoded operand fields.</p>"
               "<p><input id='dec' class='decin' placeholder='e.g. 0x00b50533 or 4501' spellcheck='false' autocomplete='off'></p>"
               "<div id='decout'></div><script defer src='static/decode-data.js'></script>"
               "<script defer src='static/decode.js'></script>", ""))

    # ---- home
    cat_li = "".join(f'<li><a href="inst/{k}.html">{esc(t)}</a> <span class="dim">({len(by_cat[k])})</span></li>'
                     for k, t, _ in CATEGORIES)
    reg_li = "".join(f'<li><a href="csr/{k}-index.html">{esc(t)}</a> <span class="dim">({len(groups.get(k, []))})</span></li>'
                     for k, t in PRIV_GROUPS)
    home = f"""
<h1>RISC-V Reference</h1>
<p>This site offers reference documentation for the RISC-V instruction set, control and status registers (CSRs)
and extensions, generated directly from the machine-readable
<a href="https://github.com/riscv/riscv-unified-db">RISC-V Unified Database</a>.</p>
<p>Use the search field at the top of every page — or the one below — to find any instruction, CSR or extension by name.
Paste a hex instruction word to decode it. Press <kbd>/</kbd> to focus search.</p>
{search_box("", big=True)}
<h2>Browse</h2>
<div class="cols">
<div><h3><a href="inst/index.html">All Instructions</a> <span class="dim">({len(insts)})</span></h3><ul>{cat_li}</ul></div>
<div><h3><a href="csr/index.html">All Registers</a> <span class="dim">({len(csrs)})</span></h3><ul>{reg_li}</ul></div>
<div><h3><a href="ext/index.html">All Extensions</a> <span class="dim">({len(exts)})</span></h3>
<ul><li><a href="decode.html">Instruction Decoder</a></li>
<li><a href="https://docs.riscv.org/">Ratified specifications</a></li>
<li><a href="https://github.com/riscv/riscv-isa-manual">ISA manual source</a></li></ul></div>
</div>
<p class="dim small">Search works entirely client-side with plain JavaScript — no WebAssembly — so it works offline,
from <code>file://</code>, and in Lockdown Mode.</p>
"""
    write(os.path.join(out, "index.html"),
          page("RISC-V Reference", home, "", desc="Reference documentation for RISC-V instructions, CSRs and extensions.", home=True))

    # ---- data files
    write(os.path.join(out, "static", "search-index.js"),
          "window.SEARCH_INDEX=" + json.dumps(search, separators=(",", ":")) + ";\n")
    write(os.path.join(out, "static", "decode-data.js"),
          "window.DECODE_DATA=" + json.dumps(decode, separators=(",", ":")) + ";\n")
    write(os.path.join(out, ".nojekyll"), "")
    n = sum(len(fs) for _, _, fs in os.walk(out))
    print(f"wrote {n} files to {out}")


if __name__ == "__main__":
    main()
