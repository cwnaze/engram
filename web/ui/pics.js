// Pictures as answer choices. A question whose choices are things you'd know by sight ("which of
// these is a tree?") carries one line per choice saying what to draw, in the small language
// engram/pictures.py teaches the writer. Everything here is a still SVG string in the ink of
// wherever it's put, so the app, a video's check card and an exported frame all show the same one.
//   tree 8(3(1,6),10(_,14))    graph a>b b>c c>a    array 4 8 2    bars 3 5 2
//   plot x=-3..3 y=-1..9; x^2; dot 1,1    draw disc 0,0 2; hole 0,0 .5    field -y, x
//   surface x^2-y^2               surface 2*cos(u), 2*sin(u), v; u=0..2*pi; v=-2..2
import { compileFn } from "../motion.js";

const W = 240, H = 160, PAD = 12;
const VARS = { x: 0, y: 0, t: 0, u: 0, v: 0 };
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const n1 = (v) => (Math.round(v * 10) / 10).toString();
const wrong = (why) => { throw new Error(why); };

// a formula of any of the variables, as f({x, y, t, u, v})
function fn(src) {
  const { x, ...rest } = VARS, f = compileFn(String(src).trim() || wrong("an empty formula"), rest);
  const g = (o) => f(o.x ?? 0, { ...rest, ...o });
  if (![{ x: .7, y: .6, t: .8, u: .9, v: .4 }, { x: -1.3, y: 1.7, t: 2.1, u: .3, v: 1.1 }, { x: 2.3, y: -.8, t: .2, u: 2, v: -.7 }].some((o) => !Number.isNaN(g(o)))) wrong(`can't read ${src}`);
  return g;
}
const num = (src) => { const v = fn(src)({}); return Number.isFinite(v) ? v : wrong(`${src} isn't a number`); };
// split at top-level commas: "(a, b), c" -> ["(a, b)", "c"]
function commas(s) {
  const out = [""]; let d = 0;
  for (const c of s) { if (c === "(") d++; if (c === ")") d--; if (c === "," && !d) out.push(""); else out[out.length - 1] += c; }
  return out.map((p) => p.trim());
}
const pair = (s) => { const p = commas(s); return p.length === 2 ? p.map(num) : wrong(`${s} isn't a point`); };
const range = (s) => { const p = s.split(".."); const r = p.length === 2 ? p.map(num) : wrong(`${s} isn't a range`); return r[0] < r[1] ? r : wrong(`${s} runs backward`); };

const line = (x1, y1, x2, y2, cls = "p-line") => `<path class="${cls}" d="M${n1(x1)} ${n1(y1)}L${n1(x2)} ${n1(y2)}"/>`;
function arrow(x1, y1, x2, y2, { cls = "p-line", head = 7 } = {}) {
  const a = Math.atan2(y2 - y1, x2 - x1), p = (k) => `${n1(x2 - head * Math.cos(a + k))} ${n1(y2 - head * Math.sin(a + k))}`;
  return line(x1, y1, x2, y2, cls) + `<path class="${cls}" d="M${p(.45)}L${n1(x2)} ${n1(y2)}L${p(-.45)}"/>`;
}
const text = (x, y, s, size = 13) => `<text x="${n1(x)}" y="${n1(y)}" font-size="${n1(size)}">${esc(s)}</text>`;
function node(x, y, r, label) {
  if (!label || r < 6) return `<circle class="p-dot" cx="${n1(x)}" cy="${n1(y)}" r="${n1(Math.min(r, 7))}"/>`;
  return `<circle class="p-node" cx="${n1(x)}" cy="${n1(y)}" r="${n1(r)}"/>${text(x, y, label, Math.min(r * 1.05, (r * 2.9) / label.length))}`;
}

// ---- nodes and links

function tree(src) {
  let i = 0;
  const read = () => {
    let label = "";
    while (i < src.length && !"(),".includes(src[i])) label += src[i++];
    const it = { label: label.trim(), kids: [] };
    if (!it.label) wrong("a node with no name (use . for one)");
    if (src[i] === "(") { do { i++; it.kids.push(read()); } while (src[i] === ","); if (src[i++] !== ")") wrong("a bracket that never closes"); while (src[i] === " ") i++; }
    return it;
  };
  const root = read();
  if (i < src.length) wrong("something after the tree");
  if (root.label === "_") wrong("a tree with no root");
  let slots = 0, depth = 0, count = 0;
  (function place(it, d) { // leaves (and gaps) take the next slot, a parent sits over the middle of its children
    if (++count > 63) wrong("too many nodes");
    it.d = d; if (it.label !== "_") depth = Math.max(depth, d);
    it.kids.forEach((k) => place(k, d + 1));
    it.x = it.kids.length ? (it.kids[0].x + it.kids.at(-1).x) / 2 : slots++;
  })(root, 0);
  // the names that stay on the canvas decide its width: a chain leaning one way isn't squeezed by its gaps
  const seen = []; (function walk(it) { if (it.label !== "_") seen.push(it); it.kids.forEach(walk); })(root);
  const lo = Math.min(...seen.map((s) => s.x)), hi = Math.max(...seen.map((s) => s.x));
  const row = Math.min(44, (H - 2 * PAD - 22) / Math.max(1, depth)), col = Math.min(46, (W - 2 * PAD - 26) / Math.max(1, hi - lo));
  const close = Math.min(...seen.flatMap((a, k) => seen.slice(k + 1).filter((b) => b.d === a.d).map((b) => Math.abs(a.x - b.x) * col)), 60);
  const r = Math.max(3.5, Math.min(13, close * .44, row * .4)), at = (it) => [W / 2 + (it.x - (lo + hi) / 2) * col, H / 2 + (it.d - depth / 2) * row];
  let links = "", dots = "";
  (function draw(it) {
    const [x, y] = at(it);
    for (const k of it.kids) if (k.label !== "_") { links += line(x, y, ...at(k)); draw(k); }
    dots += node(x, y, r, it.label === "." ? "" : it.label);
  })(root);
  return links + dots;
}

function graph(src) {
  const bare = /^bare\s/.test(src), at = new Map(), links = [], ids = [];
  const know = (id) => { if (!ids.includes(id)) ids.push(id); return id; };
  for (const w of src.replace(/^bare\s+/, "").split(/\s+/).filter(Boolean)) {
    const pos = w.match(/^([\p{L}\p{N}_]+)@(-?[\d.]+),(-?[\d.]+)$/u), link = w.match(/^([\p{L}\p{N}_]+)(<?[>-])([\p{L}\p{N}_]+)$/u);
    if (pos) at.set(know(pos[1]), [Number(pos[2]), Number(pos[3])]);
    else if (link) links.push([know(link[1]), know(link[3]), link[2]]);
    else if (/^[\p{L}\p{N}_]+$/u.test(w)) know(w);
    else wrong(`can't read ${w}`);
  }
  if (!ids.length || ids.length > 20) wrong("no nodes, or too many");
  let p; // each node's place, in any unit
  if (at.size) p = new Map(ids.map((id) => [id, at.get(id) || wrong(`${id} has no place`)]));
  else {
    const level = new Map(ids.map((id) => [id, 0])), arrows = links.filter((l) => l[2] === ">");
    let loop = !arrows.length || arrows.length < links.length;
    for (let k = 0, moved = true; moved && !loop; k++) { moved = false; for (const [a, b] of arrows) if (level.get(b) <= level.get(a)) { level.set(b, level.get(a) + 1); moved = true; } if (k > ids.length) loop = true; }
    if (loop) p = new Map(ids.map((id, k) => { const a = -Math.PI / 2 + (k * 2 * Math.PI) / ids.length; return [id, [Math.cos(a), -Math.sin(a)]]; }));
    else {
      const rows = []; for (const id of ids) (rows[level.get(id)] ||= []).push(id);
      p = new Map(rows.flatMap((row, d) => row.map((id, k) => [id, [k - (row.length - 1) / 2, -d]])));
    }
  }
  const xs = [...p.values()].map((q) => q[0]), ys = [...p.values()].map((q) => q[1]), R = 13, m = PAD + R + (links.some((l) => l[0] === l[1]) ? 8 : 0);
  const w = Math.max(...xs) - Math.min(...xs), hh = Math.max(...ys) - Math.min(...ys), k = Math.min(w ? (W - 2 * m) / w : 62, hh ? (H - 2 * m) / hh : 62, 62);
  const px = (id) => { const [x, y] = p.get(id); return [W / 2 + (x - Math.min(...xs) - w / 2) * k, H / 2 - (y - Math.min(...ys) - hh / 2) * k]; };
  const r = bare ? 7 : R;
  let out = "";
  for (const [a, b, kind] of links) {
    const [x1, y1] = px(a), [x2, y2] = px(b), d = Math.hypot(x2 - x1, y2 - y1);
    if (!d) { out += `<path class="p-line" d="M${n1(x1 - 6)} ${n1(y1 - r + 1)}C${n1(x1 - 20)} ${n1(y1 - r - 20)} ${n1(x1 + 20)} ${n1(y1 - r - 20)} ${n1(x1 + 6)} ${n1(y1 - r + 1)}"/>`; continue; }
    const back = kind === ">" && links.some((l) => l[0] === b && l[1] === a && l[2] === ">"), ux = (x2 - x1) / d, uy = (y2 - y1) / d, o = back ? 5 : 0; // two arrows between a pair run side by side
    const s = [x1 + ux * r - uy * o, y1 + uy * r + ux * o, x2 - ux * (r + 2) - uy * o, y2 - uy * (r + 2) + ux * o];
    out += kind === "-" ? line(...s) : arrow(...s);
  }
  return out + ids.map((id) => node(...px(id), r, bare ? "" : id)).join("");
}

// ---- values in a row

function cells(src) {
  const v = src.split(/[\s,]+/).filter(Boolean);
  if (!v.length || v.length > 12) wrong("no values, or too many");
  const w = Math.min(38, (W - 2 * PAD) / v.length), x0 = (W - w * v.length) / 2, y = (H - w) / 2;
  return v.map((s, i) => { const hit = s.startsWith("*"), t = s.replace(/^\*/, ""); return `<rect class="${hit ? "p-hit" : "p-node"}" x="${n1(x0 + i * w)}" y="${n1(y)}" width="${n1(w)}" height="${n1(w)}"/>${t === "_" ? "" : text(x0 + (i + .5) * w, y + w / 2, t, Math.min(15, (w * 1.5) / t.length))}`; }).join("");
}
function bars(src) {
  const v = src.split(/[\s,]+/).filter(Boolean).map(Number);
  if (!v.length || v.length > 24 || v.some((x) => !(x >= 0))) wrong("bars are numbers, zero or more");
  const w = Math.min(34, (W - 2 * PAD) / v.length), x0 = (W - w * v.length) / 2, top = Math.max(...v, 1e-9), base = H - PAD;
  return v.map((x, i) => `<rect class="p-fill" x="${n1(x0 + i * w + w * .1)}" y="${n1(base - (x / top) * (H - 2 * PAD))}" width="${n1(w * .8)}" height="${n1((x / top) * (H - 2 * PAD))}"/>`).join("") + line(PAD, base, W - PAD, base, "p-axis");
}

// ---- the plane: curves on axes (plot), or shapes with none (draw)

let clips = 0;
function plane(src, axes) {
  let xr = null, yr = null, square = !axes;
  const items = [];
  for (const raw of src.replace(/^([xy]=[^;]*?\.\.\S+)\s+(?=y=)/, "$1;").split(";").map((s) => s.trim()).filter(Boolean)) {
    const r = raw.match(/^([xy])\s*=\s*([^=]*\.\..*)$/), m = raw.match(/^(dot|open|arrow|line|poly|disc|hole|text|field|area)\s+(.+)$/);
    if (r) { if (r[1] === "x") xr = range(r[2]); else yr = range(r[2]); continue; }
    if (!m) {
      const dash = /\sdashed$/.test(raw), body = raw.replace(/\sdashed$/, "").trim(), par = body.match(/^\((.+)\)\s+t\s*=\s*(.+\.\..+)$/);
      if (par) { const f = commas(par[1]); if (f.length !== 2) wrong("a curve needs two formulas"); square = true; items.push({ k: "par", f: f.map(fn), t: range(par[2]), dash }); }
      else items.push({ k: "fn", f: fn(body.replace(/^y\s*=\s*/, "")), dash });
      continue;
    }
    const [, k, a] = m, words = a.split(/\s+/);
    if (k === "dot" || k === "open") items.push({ k, p: [pair(a)] });
    else if (k === "arrow" || k === "line" || k === "poly") { const p = words.map(pair); if (p.length < 2 || (k === "arrow" && p.length > 2)) wrong(`${k} needs its points`); square ||= k === "arrow"; items.push({ k, p }); }
    else if (k === "disc" || k === "hole") { if (words.length !== 2) wrong(`${k} is a center and a radius`); square = true; items.push({ k, p: [pair(words[0])], r: num(words[1]) }); }
    else if (k === "text") items.push({ k, p: [pair(words[0])], s: words.slice(1).join(" ") });
    else if (k === "area") { const q = a.match(/^(.+?)\s+(\S+\.\.\S+)$/) || wrong("area is a formula and a range"); items.push({ k, f: fn(q[1]), t: range(q[2]) }); }
    else { const f = commas(a); if (f.length !== 2) wrong("a field has two parts"); square = true; items.push({ k, f: f.map(fn) }); }
  }
  if (!items.length) wrong("nothing to draw");
  // the ranges it wasn't given: what its pieces cover
  const pts = items.flatMap((it) => (it.k === "par" ? sample(it.t, 80).map((t) => it.f.map((f) => f({ t }))) : it.p ? it.p.flatMap(([x, y]) => (it.r ? [[x - it.r, y - it.r], [x + it.r, y + it.r]] : [[x, y]])) : []));
  const spread = (v, pad) => { const lo = Math.min(...v), hi = Math.max(...v), g = (hi - lo || 2) * pad; return [lo - g, hi + g]; };
  xr ||= axes && !pts.length ? [-3, 3] : spread([...pts.map((p) => p[0]), ...(pts.length ? [] : [-2, 2])], .1);
  if (!yr) {
    const ys = [...items.filter((it) => it.k === "fn" || it.k === "area").flatMap((it) => sample(xr, 60).map((x) => it.f({ x }))), ...pts.map((p) => p[1])].filter(Number.isFinite).sort((a, b) => a - b);
    yr = ys.length ? spread(ys.slice(Math.floor(ys.length * .04), Math.ceil(ys.length * .96)), .1) : [xr[0] * .66, xr[1] * .66];
    if (axes) yr = [Math.min(yr[0], 0), Math.max(yr[1], 0)];
  }
  let kx = (W - 2 * PAD) / (xr[1] - xr[0]), ky = (H - 2 * PAD) / (yr[1] - yr[0]);
  if (square) kx = ky = Math.min(kx, ky);
  const cx = (xr[0] + xr[1]) / 2, cy = (yr[0] + yr[1]) / 2, X = (x) => W / 2 + (x - cx) * kx, Y = (y) => H / 2 - (y - cy) * ky;
  const box = [X(xr[0]), Y(yr[1]), X(xr[1]), Y(yr[0])];
  const path = (list) => { let d = "", on = false; for (const [x, y] of list) { if (!Number.isFinite(x) || !Number.isFinite(y) || Math.abs(y - cy) > 4 * (yr[1] - yr[0])) { on = false; continue; } d += `${on ? "L" : "M"}${n1(X(x))} ${n1(Y(y))}`; on = true; } return d; };
  const id = `pc${++clips}`;
  let grid = "", under = "", over = "", cut = "";
  if (axes) {
    const ax = Math.min(Math.max(0, yr[0]), yr[1]), ay = Math.min(Math.max(0, xr[0]), xr[1]);
    grid = arrow(box[0], Y(ax), box[2], Y(ax), { cls: "p-axis", head: 5 }) + arrow(X(ay), box[3], X(ay), box[1], { cls: "p-axis", head: 5 });
  }
  for (const it of items) {
    const p = it.p?.[0], dash = it.dash ? " p-dash" : "";
    if (it.k === "fn") over += `<path class="p-curve${dash}" d="${path(sample(xr, 160).map((x) => [x, it.f({ x })]))}"/>`;
    else if (it.k === "par") over += `<path class="p-curve${dash}" d="${path(sample(it.t, 200).map((t) => it.f.map((f) => f({ t }))))}"/>`;
    else if (it.k === "area") under += `<path class="p-fill" d="${path([[it.t[0], 0], ...sample(it.t, 80).map((x) => [x, it.f({ x })]), [it.t[1], 0]])}Z"/>`;
    else if (it.k === "dot") over += `<circle class="p-dot" cx="${n1(X(p[0]))}" cy="${n1(Y(p[1]))}" r="4"/>`;
    else if (it.k === "open") over += `<circle class="p-open" cx="${n1(X(p[0]))}" cy="${n1(Y(p[1]))}" r="4"/>`;
    else if (it.k === "arrow") over += arrow(X(p[0]), Y(p[1]), X(it.p[1][0]), Y(it.p[1][1]), { cls: "p-curve", head: 9 });
    else if (it.k === "line") over += `<path class="p-curve" d="${path(it.p)}"/>`;
    else if (it.k === "poly") under += `<path class="p-fill p-edge" d="${path(it.p)}Z"/>`;
    else if (it.k === "disc") under += `<circle class="p-fill p-edge" cx="${n1(X(p[0]))}" cy="${n1(Y(p[1]))}" r="${n1(it.r * kx)}"/>`;
    else if (it.k === "hole") { const at = `cx="${n1(X(p[0]))}" cy="${n1(Y(p[1]))}" r="${n1(Math.max(3.5, it.r * kx))}"`; cut += `<circle ${at} fill="#000"/>`; over += `<circle class="p-open" ${at}/>`; }
    else if (it.k === "text") over += text(X(p[0]), Y(p[1]), it.s, 13);
    else if (it.k === "field") {
      const nx = 7, ny = Math.max(3, Math.round((nx * (box[3] - box[1])) / (box[2] - box[0]))), v = [];
      for (let i = 0; i < nx; i++) for (let j = 0; j < ny; j++) { const x = xr[0] + ((i + .5) * (xr[1] - xr[0])) / nx, y = yr[0] + ((j + .5) * (yr[1] - yr[0])) / ny; v.push([x, y, it.f[0]({ x, y }), it.f[1]({ x, y })]); }
      const top = Math.max(...v.map((q) => Math.hypot(q[2], q[3])).filter(Number.isFinite), 1e-9), cell = Math.min((box[2] - box[0]) / nx, (box[3] - box[1]) / ny) * .92;
      for (const [x, y, a, b] of v) { const m = Math.hypot(a, b); if (!Number.isFinite(m)) continue; if (m < top * .03) { over += `<circle class="p-dot" cx="${n1(X(x))}" cy="${n1(Y(y))}" r="1.6"/>`; continue; }
        const L = cell * (.32 + .68 * (m / top)) / 2; over += arrow(X(x) - (a / m) * L, Y(y) + (b / m) * L, X(x) + (a / m) * L, Y(y) - (b / m) * L, { head: 4.5 }); }
    }
  }
  const mask = cut ? `<mask id="${id}m"><rect width="${W}" height="${H}" fill="#fff"/>${cut}</mask>` : "", clip = `<clipPath id="${id}"><rect x="${n1(box[0] - 5)}" y="${n1(box[1] - 5)}" width="${n1(box[2] - box[0] + 10)}" height="${n1(box[3] - box[1] + 10)}"/></clipPath>`;
  return `<defs>${clip}${mask}</defs>${grid}<g clip-path="url(#${id})"><g${cut ? ` mask="url(#${id}m)"` : ""}>${under}</g>${over}</g>`;
}
const sample = ([a, b], n) => Array.from({ length: n + 1 }, (_, i) => a + ((b - a) * i) / n);

// ---- a surface, seen from above one corner

function surface(src) {
  const [body, ...rest] = src.split(";").map((s) => s.trim()), f = commas(body), r = {};
  for (const s of rest.filter(Boolean)) { const m = s.match(/^([xyuvz])\s*=\s*(.+)$/) || wrong(`can't read ${s}`); r[m[1]] = range(m[2]); }
  let at, a, b;
  if (f.length === 1) { const g = fn(f[0]); a = r.x || [-2, 2]; b = r.y || [-2, 2]; at = (x, y) => [x, y, g({ x, y })]; }
  else if (f.length === 3) { const g = f.map(fn); a = r.u || [0, 2 * Math.PI]; b = r.v || [-2, 2]; at = (u, v) => g.map((q) => q({ u, v })); }
  else wrong("a surface is one formula of x and y, or three of u and v");
  const N = 18, P = sample(a, N).map((p) => sample(b, N).map((q) => at(p, q)));
  let all = P.flat().filter((p) => p.every(Number.isFinite));
  if (all.length < N) wrong("a surface with nothing on it");
  const ext = (k) => { const v = all.map((p) => p[k]); return [Math.min(...v), Math.max(...v)]; }, E = [0, 1, 2].map(ext), mid = E.map((e) => (e[0] + e[1]) / 2);
  const flat = Math.max(E[0][1] - E[0][0], E[1][1] - E[1][0]) || 1, tall = E[2][1] - E[2][0] || 1, kz = f.length === 1 ? Math.min(1, (.8 * flat) / tall) : 1; // a graph's height is pressed to fit; a shape keeps its own
  const az = -.62, el = .5, turn = ([x, y, z]) => { x -= mid[0]; y -= mid[1]; z = (z - mid[2]) * kz; const p = x * Math.cos(az) - y * Math.sin(az), q = x * Math.sin(az) + y * Math.cos(az); return [p, q * Math.sin(el) + z * Math.cos(el), q * Math.cos(el) - z * Math.sin(el)]; };
  const S = all.map(turn), sx = [Math.min(...S.map((p) => p[0])), Math.max(...S.map((p) => p[0]))], sy = [Math.min(...S.map((p) => p[1])), Math.max(...S.map((p) => p[1]))];
  const k = Math.min((W - 2 * PAD) / (sx[1] - sx[0] || 1), (H - 2 * PAD) / (sy[1] - sy[0] || 1)), px = (p) => [W / 2 + (p[0] - (sx[0] + sx[1]) / 2) * k, H / 2 - (p[1] - (sy[0] + sy[1]) / 2) * k];
  const quads = [];
  for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
    const q = [P[i][j], P[i + 1][j], P[i + 1][j + 1], P[i][j + 1]];
    if (!q.every((p) => p.every(Number.isFinite))) continue;
    const t = q.map(turn), d1 = [0, 1, 2].map((c) => t[2][c] - t[0][c]), d2 = [0, 1, 2].map((c) => t[3][c] - t[1][c]);
    const n = [d1[1] * d2[2] - d1[2] * d2[1], d1[2] * d2[0] - d1[0] * d2[2], d1[0] * d2[1] - d1[1] * d2[0]], len = Math.hypot(...n) || 1;
    quads.push({ far: t.reduce((s, p) => s + p[2], 0), d: `M${t.map((p) => px(p).map(n1).join(" ")).join("L")}Z`, light: Math.abs((n[0] * -.35 + n[1] * .85 - n[2] * .4) / len) });
  }
  return quads.sort((p, q) => q.far - p.far).map((q) => `<path class="p-face" style="--l:${n1(12 + 52 * q.light)}%" d="${q.d}"/>`).join("");
}

// ---- what everything else calls

const KINDS = { tree, graph, array: cells, bars, plot: (s) => plane(s, true), draw: (s) => plane(s, false), field: (s) => plane(`field ${s}`, true), surface };

// One picture as SVG, or "" when its line can't be read.
export function picture(spec) {
  const m = String(spec || "").trim().match(/^([a-z]+)\s+([\s\S]+)$/);
  if (!m || !Object.hasOwn(KINDS, m[1])) return "";
  try { return `<svg class="pic" viewBox="0 0 ${W} ${H}" aria-hidden="true">${KINDS[m[1]](m[2].trim())}</svg>`; } catch { return ""; }
}

// How a question's choices look: the class of the list that holds them, and what goes in each after its
// letter. Pictures go with their words, which are read aloud by a screen reader and shown once the
// question is answered (ui.css: .pics).
export function choiceLook(q, rich) {
  const pics = picturesOf(q);
  return { pics, cls: pics ? `pics pics-${Math.min(q.choices.length, 6)}` : "", body: (c) => (pics ? [pictureEl(pics.get(c)), Object.assign(document.createElement("span"), { className: "pic-words" })].map((e, i) => { if (i) e.append(...[rich(c)].flat()); return e; }) : [rich(c)].flat()) };
}
export function pictureEl(svg) { const e = document.createElement("span"); e.className = "pic-box"; e.innerHTML = svg; return e; }

// A question's pictures by choice, or null when it has none. All or nothing: one that can't be drawn
// puts the whole question back in words, or the odd one out would give the answer away.
export function picturesOf(q) {
  if (!q?.pictures?.length || q.pictures.length !== q.choices?.length) return null;
  const all = q.pictures.map(picture);
  return all.every(Boolean) ? new Map(q.choices.map((c, i) => [c, all[i]])) : null;
}
