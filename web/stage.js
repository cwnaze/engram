// The stage: renders lesson visuals as animated elements, and updates them in place when a
// later visual reuses a ref. Node-link pictures (trees, graphs) tween node positions so the
// learner sees structure change rather than a new picture popping in.

import { centerText } from "./textcenter.js";
import { icon } from "./ui/icons.js";

const SVGNS = "http://www.w3.org/2000/svg";
const MAX_ITEMS = 3;

const h = (tag, cls, text) => {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text != null) el.textContent = text;
  return el;
};
const s = (tag, attrs = {}) => {
  const el = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
};
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

// "**bold**" -> accent-colored words; each word animates in on its own delay.
function richWords(text, container, { stagger = 45, startDelay = 0 } = {}) {
  // math ($…$) is one piece, typeset (split into words, it showed as raw TeX: "From $(1,0)$")
  const parts = String(text ?? "").split(/(\$[^$]+\$|\*\*[^*]+\*\*)/g);
  let i = 0;
  for (const part of parts) {
    if (!part) continue;
    if (/^\$[^$]+\$$/.test(part)) {
      const span = h("span", "w m");
      if (window.katex) {
        try { window.katex.render(part.slice(1, -1), span, { throwOnError: false }); } catch { span.textContent = part.slice(1, -1); }
      } else span.textContent = part.slice(1, -1);
      span.style.setProperty("--d", `${startDelay + i * stagger}ms`);
      container.append(span);
      i++;
      continue;
    }
    const em = part.startsWith("**") && part.endsWith("**");
    const words = (em ? part.slice(2, -2) : part).split(/(\s+)/);
    for (const w of words) {
      if (!w) continue;
      if (/^\s+$/.test(w)) { container.append(document.createTextNode(" ")); continue; }
      const span = h("span", em ? "w em" : "w", w);
      span.style.setProperty("--d", `${startDelay + i * stagger}ms`);
      container.append(span);
      i++;
    }
  }
  return i;
}

function katexInto(el, latex) {
  if (window.katex) {
    try { window.katex.render(latex, el, { displayMode: true, throwOnError: false }); return; } catch {}
  }
  el.textContent = latex;
}

// ---------- node-link view (trees and graphs) ----------

function layoutTree(root) {
  const nodes = [], edges = [];
  let leaf = 0, maxDepth = 0;
  (function walk(n, depth, parent) {
    if (!n) return;
    const id = String(n.id ?? n.label);
    const node = { id, label: String(n.label ?? n.id), depth };
    nodes.push(node);
    if (parent) edges.push({ from: parent.id, to: id });
    maxDepth = Math.max(maxDepth, depth);
    const kids = (n.children || []).filter(Boolean);
    if (!kids.length) node.x = leaf++;
    else {
      const placed = kids.map((k) => { walk(k, depth + 1, node); return nodes.find((m) => m.id === String(k.id ?? k.label)); });
      node.x = placed.reduce((a, m) => a + m.x, 0) / placed.length;
    }
  })(root, 0, null);
  const W = 600, H = 300, padX = 40, padY = 36;
  const spanX = Math.max(leaf - 1, 1), spanY = Math.max(maxDepth, 1);
  for (const n of nodes) {
    n.px = leaf === 1 ? W / 2 : padX + (n.x / spanX) * (W - 2 * padX);
    n.py = maxDepth === 0 ? H / 2 : padY + (n.depth / spanY) * (H - 2 * padY);
  }
  return { nodes, edges, directed: false, W, H };
}

function layoutGraph(v) {
  const W = 600, H = 320, pad = 34;
  const nodes = (v.nodes || []).map((n) => ({
    id: String(n.id), label: String(n.label ?? n.id),
    px: pad + (Number(n.x ?? 50) / 100) * (W - 2 * pad),
    py: pad + (Number(n.y ?? 50) / 100) * (H - 2 * pad),
  }));
  const edges = (v.edges || []).map((e) => ({ from: String(e.from), to: String(e.to), label: e.label }));
  return { nodes, edges, directed: !!v.directed, W, H };
}

class NodeLink {
  constructor(v) {
    this.el = h("figure", "viz nodelink");
    if (v.title) this.el.append(h("figcaption", "viz-title", v.title));
    this.svg = s("svg", { class: "nl-svg", preserveAspectRatio: "xMidYMid meet" });
    const defs = s("defs");
    const marker = s("marker", { id: `arrow-${Math.random().toString(36).slice(2)}`, viewBox: "0 0 10 10", refX: "10", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" });
    marker.append(s("path", { d: "M0,0 L10,5 L0,10 z", class: "nl-arrowhead" }));
    defs.append(marker);
    this.markerId = marker.id;
    this.gEdges = s("g");
    this.gNodes = s("g");
    this.svg.append(defs, this.gEdges, this.gNodes);
    this.el.append(this.svg);
    this.nodes = new Map(); // id -> {g, x, y}
    this.edges = new Map(); // "a->b" -> {line, label}
    this.update(v, true);
  }

  update(v, first = false) {
    const L = v.kind === "tree" ? layoutTree(v.root) : layoutGraph(v);
    this.svg.setAttribute("viewBox", `0 0 ${L.W} ${L.H}`);
    const hl = new Set((v.highlight || []).map(String));
    const R = 22;
    const targets = new Map(L.nodes.map((n) => [n.id, n]));
    const from = new Map();
    let order = 0;

    // nodes: keep, add, remove
    for (const [id, rec] of this.nodes) {
      if (!targets.has(id)) {
        rec.g.classList.add("leaving");
        setTimeout(() => rec.g.remove(), 400);
        this.nodes.delete(id);
      }
    }
    for (const n of L.nodes) {
      let rec = this.nodes.get(n.id);
      if (!rec) {
        const g = s("g", { class: "nl-node entering" });
        g.style.setProperty("--d", `${first ? order * 70 : 120}ms`);
        const inner = s("g", { class: "nl-node-inner" });
        const label = s("text", { "text-anchor": "middle", dy: "0.35em" });
        inner.append(s("circle", { r: R }), label);
        g.append(inner);
        this.gNodes.append(g);
        centerText(label); // measured, so it's the same middle in every browser (textcenter.js)
        rec = { g, x: n.px, y: n.py };
        this.nodes.set(n.id, rec);
        order++;
      }
      from.set(n.id, { x: rec.x, y: rec.y });
      const label = rec.g.querySelector("text");
      if (label.textContent !== n.label) {
        if (label.textContent) rec.g.classList.remove("changed"), void rec.g.offsetWidth, rec.g.classList.add("changed");
        label.textContent = n.label;
      }
      rec.g.classList.toggle("hl", hl.has(n.id));
      rec.tx = n.px; rec.ty = n.py;
    }

    // edges
    const want = new Map(L.edges.map((e) => [`${e.from}->${e.to}`, e]));
    for (const [key, rec] of this.edges) {
      if (!want.has(key)) { rec.g.classList.add("leaving"); setTimeout(() => rec.g.remove(), 400); this.edges.delete(key); }
    }
    for (const [key, e] of want) {
      if (this.edges.has(key) || !this.nodes.has(e.from) || !this.nodes.has(e.to)) continue;
      const g = s("g", { class: "nl-edge entering" });
      g.style.setProperty("--d", `${first ? 200 + this.edges.size * 60 : 150}ms`);
      const line = s("path", { pathLength: "1" });
      if (L.directed) line.setAttribute("marker-end", `url(#${this.markerId})`);
      g.append(line);
      let text = null;
      if (e.label != null && e.label !== "") { text = s("text", { class: "nl-edge-label", "text-anchor": "middle" }); text.textContent = e.label; g.append(text); }
      this.gEdges.append(g);
      this.edges.set(key, { g, line, text, from: e.from, to: e.to });
    }
    // Bend an edge when its reverse also exists (so the pair doesn't overlap) or when the
    // straight line would run through another node.
    for (const [key, rec] of this.edges) {
      rec.g.classList.toggle("hl", hl.has(rec.from) && hl.has(rec.to));
      const a = targets.get(rec.from), b = targets.get(rec.to);
      rec.bend = 0;
      if (!a || !b) continue;
      if (this.edges.has(`${rec.to}->${rec.from}`)) { rec.bend = 18; continue; }
      const dx = b.px - a.px, dy = b.py - a.py, len2 = dx * dx + dy * dy || 1, len = Math.sqrt(len2);
      const sideOf = (n) => ((n.px - a.px) * -dy + (n.py - a.py) * dx) / len; // signed distance along the normal
      const others = L.nodes.filter((n) => n.id !== rec.from && n.id !== rec.to);
      const crowd = others.reduce((acc, n) => acc + Math.sign(sideOf(n)), 0);
      for (const n of others) {
        const t = ((n.px - a.px) * dx + (n.py - a.py) * dy) / len2;
        if (t < 0.08 || t > 0.92) continue;
        const side = sideOf(n);
        if (Math.abs(side) >= R + 10) continue;
        // bend away from the blocking node; if it sits on the line, away from the crowded side
        const away = Math.abs(side) > 4 ? -Math.sign(side) : (crowd ? -Math.sign(crowd) : (dx >= 0 ? -1 : 1)); // tie: bend upward
        rec.bend = away * 46;
        break;
      }
    }

    // tween every node from where it was to where it belongs
    const start = performance.now(), dur = first ? 0 : 650;
    cancelAnimationFrame(this.raf);
    const frame = (now) => {
      const t = dur ? Math.min(1, (now - start) / dur) : 1, k = ease(t);
      for (const [id, rec] of this.nodes) {
        const f = from.get(id) || { x: rec.tx, y: rec.ty };
        rec.x = f.x + (rec.tx - f.x) * k;
        rec.y = f.y + (rec.ty - f.y) * k;
        rec.g.setAttribute("transform", `translate(${rec.x},${rec.y})`);
      }
      for (const [, e] of this.edges) {
        const a = this.nodes.get(e.from), b = this.nodes.get(e.to);
        if (!a || !b) continue;
        const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
        const nx = -dy / len, ny = dx / len, bend = e.bend || 0;
        // quadratic control point; the curve's midpoint sits `bend` px off the straight line
        const cx = (a.x + b.x) / 2 + nx * bend * 2, cy = (a.y + b.y) / 2 + ny * bend * 2;
        const da = Math.hypot(cx - a.x, cy - a.y) || 1, db = Math.hypot(b.x - cx, b.y - cy) || 1;
        const sx = a.x + ((cx - a.x) / da) * R, sy = a.y + ((cy - a.y) / da) * R;
        const ex = b.x - ((b.x - cx) / db) * (R + 2), ey = b.y - ((b.y - cy) / db) * (R + 2);
        e.line.setAttribute("d", `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`);
        if (e.text) {
          const off = bend + (bend < 0 ? -11 : 11);
          e.text.setAttribute("x", (a.x + b.x) / 2 + nx * off);
          e.text.setAttribute("y", (a.y + b.y) / 2 + ny * off + 4);
        }
      }
      if (t < 1) this.raf = requestAnimationFrame(frame);
    };
    this.raf = requestAnimationFrame(frame);
  }

  focus(ids) {
    const want = new Set((ids || []).map(String));
    this.svg.classList.toggle("dimming", want.size > 0);
    for (const [id, rec] of this.nodes) rec.g.classList.toggle("cue", want.has(id));
    for (const [, e] of this.edges) e.g.classList.toggle("cue", want.has(e.from) && want.has(e.to));
  }
}

// ---------- array view ----------

class ArrayView {
  constructor(v) {
    this.el = h("figure", "viz arrayview");
    if (v.title) this.el.append(h("figcaption", "viz-title", v.title));
    this.track = h("div", "arr-track");
    this.ptrs = h("div", "arr-ptrs");
    this.cells = h("div", "arr-cells");
    this.track.append(this.ptrs, this.cells);
    this.el.append(this.track);
    this.ptrEls = new Map();
    this.update(v, true);
  }
  update(v, first = false) {
    const values = (v.values || []).map((x) => String(x));
    const hl = new Set((v.highlight || []).map(Number));
    const showIdx = v.labels !== false;
    const cells = [...this.cells.children];
    values.forEach((val, i) => {
      let cell = cells[i];
      if (!cell) {
        cell = h("div", "arr-cell entering");
        cell.style.setProperty("--d", `${first ? i * 60 : 80}ms`);
        cell.append(h("span", "arr-val"), h("span", "arr-idx"));
        this.cells.append(cell);
      }
      const valEl = cell.querySelector(".arr-val");
      if (valEl.textContent !== val) {
        if (!first && valEl.textContent !== "") { cell.classList.remove("changed"); void cell.offsetWidth; cell.classList.add("changed"); }
        valEl.textContent = val;
      }
      cell.querySelector(".arr-idx").textContent = showIdx ? i : "";
      cell.classList.toggle("hl", hl.has(i));
      cell.classList.toggle("empty", val === "" || val === "_" || val === "null");
    });
    cells.slice(values.length).forEach((c) => { c.classList.add("leaving"); setTimeout(() => c.remove(), 350); });

    const pointers = v.pointers || {};
    this.pointers = pointers;
    for (const [name, el] of this.ptrEls) if (!(name in pointers)) { el.remove(); this.ptrEls.delete(name); }
    const names = Object.keys(pointers);
    names.forEach((name, row) => {
      let el = this.ptrEls.get(name);
      if (!el) { el = h("div", "arr-ptr", name); this.ptrs.append(el); this.ptrEls.set(name, el); }
      const idx = Number(pointers[name]);
      el.style.setProperty("--i", idx);
      el.style.setProperty("--row", row);
      el.classList.toggle("off", !(idx >= 0 && idx < values.length));
    });
    this.ptrs.style.setProperty("--rows", Math.max(names.length, 1));
    if (this.cued) this.focus(this.cued);
    this.track.style.setProperty("--n", Math.max(values.length, 1));
  }
  focus(indices) {
    // items can be cell indices or pointer names; a pointer lights up the cell it points at
    const ptrs = this.pointers || {};
    const want = new Set((indices || []).map((x) => (x in ptrs ? Number(ptrs[x]) : Number(x))).filter((n) => !Number.isNaN(n)));
    this.cued = want.size ? [...want] : null;
    this.cells.classList.toggle("dimming", want.size > 0);
    [...this.cells.children].forEach((c, i) => c.classList.toggle("cue", want.has(i)));
    for (const [name, el] of this.ptrEls) el.classList.toggle("cue", (indices || []).includes(name));
  }
}

// ---------- simple visuals ----------

function render(v) {
  switch (v.kind) {
    case "title": {
      const el = h("div", "viz v-title");
      const deco = s("svg", { class: "title-deco", viewBox: "0 0 200 12", preserveAspectRatio: "none" });
      deco.append(s("path", { d: "M2,8 C50,2 150,2 198,6", pathLength: "1" }));
      const t = h("h2"); richWords(v.text, t, { stagger: 70 });
      el.append(t, deco);
      if (v.subtitle) { const p = h("p"); richWords(v.subtitle, p, { startDelay: 400, stagger: 30 }); el.append(p); }
      return { el };
    }
    case "text": {
      const el = h("p", "viz v-text"); richWords(v.text, el); return { el };
    }
    case "list": {
      const el = h("div", "viz v-list");
      if (v.title) { const t = h("div", "viz-title"); richWords(v.title, t, { stagger: 0 }); el.append(t); } // titles can hold math too
      const ul = h("ul");
      const lis = (v.items || []).map((it, i) => {
        const li = h("li");
        if (v._pending) li.classList.add("pending");  // revealed by cues as the narration names them
        else li.style.setProperty("--d", `${i * 380}ms`);
        richWords(it, li, { startDelay: v._pending ? 0 : i * 380, stagger: 25 });
        ul.append(li);
        return li;
      });
      el.append(ul);
      return {
        el,
        reveal(items) { for (const k of items) { const li = lis[Number(k)]; if (li?.classList.contains("pending")) { li.classList.remove("pending"); li.classList.add("appear"); } } },
        focus(items) { const want = new Set((items || []).map(Number)); ul.classList.toggle("dimming", want.size > 0); lis.forEach((li, i) => li.classList.toggle("cue", want.has(i))); },
        revealAll() { lis.forEach((li) => li.classList.remove("pending")); },
      };
    }
    case "equation": {
      const el = h("figure", "viz v-eq");
      const m = h("div", "eq-math"); katexInto(m, v.latex || "");
      el.append(m);
      if (v.caption) el.append(h("figcaption", null, v.caption));
      return { el, update(nv) { katexInto(m, nv.latex || ""); el.classList.remove("changed"); void el.offsetWidth; el.classList.add("changed"); } };
    }
    case "code": {
      const el = h("figure", "viz v-code");
      const pre = h("pre");
      const paint = (cv) => {
        pre.textContent = "";
        const hl = new Set((cv.highlight || []).map(Number));
        String(cv.code || "").replace(/\n$/, "").split("\n").forEach((line, i) => {
          const ln = h("span", "ln" + (hl.has(i + 1) ? " hl" : ""));
          ln.style.setProperty("--d", `${i * 40}ms`);
          ln.append(h("i", null, String(i + 1)), document.createTextNode(line || " "));
          pre.append(ln);
        });
      };
      paint(v);
      if (v.lang) el.append(h("figcaption", "viz-title", v.lang));
      el.append(pre);
      return {
        el, update: paint,
        focus(lines) { const want = new Set((lines || []).map(Number)); pre.classList.toggle("dimming", want.size > 0); [...pre.children].forEach((ln, i) => ln.classList.toggle("cue", want.has(i + 1))); },
      };
    }
    case "compare": {
      const el = h("div", "viz v-compare");
      for (const side of ["left", "right"]) {
        const col = h("div", `cmp-col cmp-${side}`);
        const data = v[side] || {};
        const head = h("div", "cmp-head"); richWords(data.title || "", head, { stagger: 0 }); col.append(head);
        const ul = h("ul");
        (data.items || []).forEach((it, i) => {
          const li = h("li"); li.style.setProperty("--d", `${(side === "left" ? 0 : 200) + i * 260}ms`);
          richWords(it, li, { stagger: 0 }); ul.append(li);
        });
        col.append(ul);
        el.append(col);
      }
      return {
        el,
        focus(items) {
          const want = new Set((items || []).map(String));
          el.classList.toggle("dimming", want.size > 0);
          el.querySelectorAll(".cmp-col").forEach((c) => c.classList.toggle("cue", want.has(c.classList.contains("cmp-left") ? "left" : "right")));
        },
      };
    }
    case "callout": {
      const tone = ["tip", "warning", "key"].includes(v.tone) ? v.tone : "key";
      const el = h("div", `viz v-callout tone-${tone}`);
      const badge = h("span", "co-icon"); badge.append(tone === "warning" ? "!" : icon(tone === "tip" ? "lightbulb" : "key-round")); el.append(badge);
      const p = h("p"); richWords(v.text, p, { stagger: 30 }); el.append(p);
      return { el };
    }
    case "array": { const a = new ArrayView(v); return { el: a.el, update: (nv) => a.update(nv), focus: (x) => a.focus(x) }; }
    case "tree":
    case "graph": { const n = new NodeLink(v); return { el: n.el, update: (nv) => n.update(nv), focus: (x) => n.focus(x), big: true }; }
    default: return null;
  }
}

const MIN_FIT = 0.5;

// Scale a stage visual by k. Math is scaled through its font size: KaTeX lays out every part of a
// matrix in em units, so this keeps entries and brackets together in every browser (Safari's CSS
// zoom scales KaTeX's vertical offsets unevenly and lifts matrix entries off their rows).
// Everything else (lists, code, diagrams) uses zoom, which shrinks its layout with it.
function scale(c, k) {
  c._fit = k;
  if (c.querySelector(".katex")) {
    c.style.zoom = "";
    if (k === 1) { c.style.fontSize = ""; c._fontPx = null; return; } // the natural size follows the window
    if (c._fontPx == null) c._fontPx = parseFloat(getComputedStyle(c).fontSize) || 16;
    c.style.fontSize = `${c._fontPx * k}px`;
  } else {
    c.style.zoom = k === 1 ? "" : String(k);
  }
}

export class Stage {
  constructor(root) {
    this.root = root;
    this.heading = h("div", "stage-heading");
    this.items = h("div", "stage-items");
    root.append(this.heading, this.items);
    this.refs = new Map();
    // the stage has a fixed shape and clips overflow, so whatever lands in it is fitted to it:
    // after every change and whenever the stage resizes
    if (typeof ResizeObserver !== "undefined") { this.ro = new ResizeObserver(() => this.fit()); this.ro.observe(root); }
  }

  // Shrink visuals that don't fit: each one to the stage's width (a wide equation, a long code
  // line), then all of them together to its height. CSS zoom (not a transform) so the layout
  // shrinks with them and nothing is cut off; never below MIN_FIT, so text stays readable.
  fit() {
    cancelAnimationFrame(this._fitRaf);
    this._fitRaf = requestAnimationFrame(() => {
      const items = [...this.items.children].filter((c) => !c.classList.contains("leaving"));
      const kids = items.map((it) => it.firstElementChild).filter(Boolean);
      for (const c of kids) scale(c, 1);
      for (let pass = 0; pass < 2; pass++) {  // font-size scaling isn't exactly proportional: settle it twice
        for (const c of kids) {
          const room = c.parentElement.clientWidth;
          const need = Math.max(c.scrollWidth, c.getBoundingClientRect().width);
          if (room && need > room + 1) scale(c, Math.max(MIN_FIT, (c._fit || 1) * room / need));
        }
      }
      const tall = this.items.scrollHeight, roomH = this.items.clientHeight;
      if (roomH && tall > roomH + 1) {
        const k = Math.max(MIN_FIT, roomH / tall);
        for (const c of kids) scale(c, Math.max(MIN_FIT, (c._fit || 1) * k));
      }
    });
  }

  reset(heading = "") {
    this.items.textContent = "";
    this.refs.clear();
    this.setHeading(heading);
  }

  setHeading(text) {
    if (this.heading.textContent === text) return;
    this.heading.textContent = text;
    this.heading.classList.remove("in"); void this.heading.offsetWidth; this.heading.classList.add("in");
  }

  clear() {
    for (const el of [...this.items.children]) { el.classList.add("leaving"); setTimeout(() => el.remove(), 350); }
    this.refs.clear();
  }

  show(v, { instant = false, pending = false } = {}) {
    if (!v || !v.kind) return;
    if (pending && !instant) v = { ...v, _pending: true };
    const existing = v.ref && this.refs.get(v.ref);
    if (existing && existing.kind === v.kind && existing.update && existing.el.isConnected) {
      existing.update(v);
      this.pulse(existing.el);
      this.fit();
      return;
    }
    const r = render(v);
    if (!r) return;
    r.kind = v.kind;
    const wrap = h("div", "stage-item" + (r.big ? " big" : ""));
    wrap.append(r.el);
    if (instant) wrap.classList.add("instant");
    this.items.append(wrap);
    r.el = wrap;
    if (v.ref) this.refs.set(v.ref, r);
    const live = [...this.items.children].filter((c) => !c.classList.contains("leaving"));
    const limit = live.some((c) => c.classList.contains("big")) ? 2 : MAX_ITEMS;
    for (const old of live.slice(0, Math.max(0, live.length - limit))) {
      old.classList.add("leaving");
      setTimeout(() => old.remove(), 350);
      for (const [k, rr] of this.refs) if (rr.el === old) this.refs.delete(k);
    }
    this.fit();
    setTimeout(() => this.fit(), 400); // again once leaving items are gone
    document.fonts?.ready.then(() => this.fit()); // and once the math fonts are in: measured before, a wide equation runs off the board
  }

  pulse(el) { el.classList.remove("pulse"); void el.offsetWidth; el.classList.add("pulse"); }

  // Point at a visual (or parts of it) while the narration talks about it.
  cue(ref, items = [], style = "focus") {
    const r = this.refs.get(ref);
    if (!r || !r.el.isConnected) return false;
    if (style === "reveal") { r.reveal?.(items); return true; }
    this.clearCues();
    this.items.classList.add("cueing");
    r.el.classList.add("cued");
    if (items.length && r.focus) r.focus(items);
    else { r.el.classList.remove("cue-all"); void r.el.offsetWidth; r.el.classList.add("cue-all"); }
    this.cued = r;
    return true;
  }

  clearCues() {
    this.items.classList.remove("cueing");
    for (const [, r] of this.refs) { r.el.classList.remove("cued", "cue-all"); r.focus?.([]); }
    this.cued = null;
  }

  // On seek: lists whose items were waiting for reveal cues show in full.
  revealAll() { for (const [, r] of this.refs) r.revealAll?.(); }
}
