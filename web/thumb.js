// A YouTube thumbnail as its own poster, not a frame of the video: engram/covers.py picks the idea (a few
// words and one or two things to show) and this draws it. A thumbnail is mostly seen about 170 px wide,
// between a dozen others, so: a bright flat ground, things big enough to fill their side, and words sized
// to the room they have. Nothing overlaps by construction, and the corner under YouTube's length badge
// stays empty.
import * as T from "./vendor/three.min.js";
import { buildModel, modelOf } from "./props3d.js";
import { picture } from "./ui/pics.js";
import { compileFn } from "./motion.js";

const DEEP = "#0b2a30", BONE = "#fff3df", RED = "#e5322d", FLAME = "#f4511c", SUN = "#ffcb3d";
// bg, the lighter disc behind the thing, ink, the thing's own color and what supports it, the highlight
const GROUNDS = {
  sun: { bg: SUN, disc: "#ffde82", ink: DEEP, main: FLAME, trim: BONE, hot: DEEP, onHot: SUN },
  flame: { bg: "#ff7a3a", disc: "#ff9d6b", ink: DEEP, main: BONE, trim: "#14505a", hot: DEEP, onHot: "#ffb48d" },
  mint: { bg: "#7ddba6", disc: "#aaeec8", ink: DEEP, main: FLAME, trim: BONE, hot: DEEP, onHot: "#9df0c1" },
  sky: { bg: "#6cc4f5", disc: "#a0dcfc", ink: DEEP, main: SUN, trim: BONE, hot: DEEP, onHot: "#a0dcfc" },
  bone: { bg: "#fbeed6", disc: "#ffffff", ink: DEEP, main: FLAME, trim: "#14505a", hot: FLAME, onHot: "#ffffff" },
  deep: { bg: "#10424a", disc: "#1a5a64", ink: BONE, main: SUN, trim: BONE, hot: SUN, onHot: DEEP },
};
const PALE = new Set([SUN, BONE, "#ffffff"]);

const el = (cls, style = {}, html = "") => { const e = document.createElement("div"); e.className = cls; Object.assign(e.style, style); e.innerHTML = html; return e; };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const SUPS = { "⁰": 0, "¹": 1, "²": 2, "³": 3, "⁴": 4, "⁵": 5, "⁶": 6, "⁷": 7, "⁸": 8, "⁹": 9, "ⁿ": "n" };
const math = (s) => esc(s).replace(/[⁰¹²³⁴-⁹ⁿ]+/g, (m) => `<sup>${[...m].map((c) => SUPS[c]).join("")}</sup>`).replace(/\^(\w+|\([^)]*\))/g, (_, p) => `<sup>${p.replace(/^\(|\)$/g, "")}</sup>`);
const place = (e, r) => Object.assign(e.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.w}px`, height: `${r.h}px` });

// The biggest type that fits the box: the inner element is measured, since a flex box hides overflow.
function fit(box, inner, max, min = 24) {
  const w = box.clientWidth, h = box.clientHeight;
  let lo = min, hi = max;
  const ok = (s) => { box.style.fontSize = `${s}px`; return inner.scrollWidth <= w + 1 && inner.offsetWidth <= w + 1 && inner.offsetHeight <= h + 1; };
  if (ok(hi)) return hi;
  while (hi - lo > 1) { const m = (lo + hi) / 2; if (ok(m)) lo = m; else hi = m; }
  ok(lo);
  return lo;
}

// ---------------------------------------------------------------- solid things

let gl = null;
function renderer() { // one WebGL context for every picture; each is copied out to its own canvas
  if (gl) return gl;
  gl = new T.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  gl.setClearColor(0, 0); gl.shadowMap.enabled = true;
  gl.toneMapping = T.NeutralToneMapping; gl.toneMappingExposure = 1.12;
  const pm = new T.PMREMGenerator(gl);
  gl.env = pm.fromScene(new T.RoomEnvironment(), 0.04).texture;
  pm.dispose();
  return gl;
}

function paints(g, main = g.main) {
  const made = new Map(), pale = PALE.has(main);
  const of = { main, bone: main === g.trim ? g.ink : g.trim, accent: pale ? FLAME : SUN, gold: SUN, glow: SUN, light: SUN, dark: "#123c44", metal: "#c9d3d0", screen: "#8fd6fb", glass: "#ffffff", paper: "#ffffff", ink: DEEP, muted: "#8fa3a0" };
  return (role) => {
    if (made.has(role)) return made.get(role);
    const color = new T.Color(of[role] || (/^#/.test(role) ? role : g.trim)), lit = role === "glow" || role === "light";
    const m = new T.MeshStandardMaterial({ color, roughness: { metal: .4, gold: .4, glass: .1 }[role] ?? .62, metalness: { metal: .4, gold: .3 }[role] ?? 0,
      ...(lit ? { emissive: color, emissiveIntensity: .6 } : {}), ...(role === "glass" ? { transparent: true, opacity: .38, side: T.DoubleSide, depthWrite: false } : {}) });
    made.set(role, m);
    return m;
  };
}

function face(text, ink, w, h) { // a word painted on the front of a block
  const c = document.createElement("canvas"); c.height = 256; c.width = Math.round(256 * w / h);
  const x = c.getContext("2d");
  let size = 170;
  do { x.font = `800 ${size}px "National Park", sans-serif`; size -= 6; } while (x.measureText(text).width > c.width * .84 && size > 30);
  x.fillStyle = ink; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(text, c.width / 2, c.height / 2 + 8);
  const map = new T.CanvasTexture(c); map.colorSpace = T.SRGBColorSpace; map.anisotropy = 8;
  return new T.Mesh(new T.PlaneGeometry(w, h), new T.MeshBasicMaterial({ map, transparent: true, toneMapped: false }));
}

const box = (w, h, d, mat) => { const m = new T.Mesh(new T.RoundedBoxGeometry(w, h, d, 4, Math.min(.08, w / 3, h / 3)), mat); m.castShadow = m.receiveShadow = true; return m; };

function solid(art, g) {
  const paint = paints(g), group = new T.Group();
  const main = (hot) => (hot ? g.main : g.trim === BONE && g.bg !== "#10424a" ? BONE : g.trim);
  if (art.kind === "prop") { group.add(buildModel(art.model, paint)); return { group, az: -24, up: 14 }; }
  const hot = new Set(art.hot || []);
  const all = !hot.size;
  if (art.kind === "bars") {
    const v = art.values.map(Number), top = Math.max(...v, 1e-9), n = v.length, tall = Math.min(4.2, n * .8 + .6);
    v.forEach((q, i) => {
      const h = Math.max(.12, (q / top) * tall), col = main(all || hot.has(i)), m = box(.82, h, .82, paints(g, col)("main"));
      m.position.set((i - (n - 1) / 2) * .98, h / 2, 0); group.add(m);
      if (n > 7) return;
      const low = h < .62, f = face(String(art.values[i]), low ? g.ink : PALE.has(col) ? DEEP : "#ffffff", .8, .6); // a short one wears its number on top
      f.position.set(m.position.x, low ? h + .3 : h - .36, .42); group.add(f);
    });
    return { group, az: -20, up: 12 };
  }
  // blocks: a row of values, or rows of them
  const n = art.values.length;
  art.values.forEach((q, i) => {
    const on = all || hot.has(i), col = main(on), m = box(1, 1, 1, paints(g, col)("main"));
    m.position.set((i - (n - 1) / 2) * 1.08, .5 + (on && !all ? .42 : 0), 0); group.add(m);
    if (String(q).trim()) { const f = face(String(q), PALE.has(col) ? DEEP : "#ffffff", .94, .94); f.position.set(m.position.x, m.position.y, .505); group.add(f); }
  });
  return { group, az: -16, up: 14 };
}

// The thing drawn as big as its box allows: the camera backs off until its outline just fits, then the lens
// shifts to put it there, so the shadow falls past the box onto the same ground.
function shoot(stage, r, art, g, W, H, clip) {
  const { group, az, up } = solid(art, g), scene = new T.Scene(), R = renderer(), dpr = window.devicePixelRatio || 1;
  scene.add(group); scene.environment = R.env; scene.environmentIntensity = .62;
  scene.updateMatrixWorld(true);
  const bb = new T.Box3().setFromObject(group), mid = bb.getCenter(new T.Vector3()), size = bb.getSize(new T.Vector3()).length();
  const sun = new T.DirectionalLight("#fff4e2", 2.5); sun.position.set(mid.x - size * .7, mid.y + size * 1.5, mid.z + size * 1.1); sun.target.position.copy(mid);
  sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); sun.shadow.radius = 6; sun.shadow.normalBias = .02; sun.shadow.bias = -.0004;
  const sc = sun.shadow.camera; sc.left = sc.bottom = -size * 1.3; sc.right = sc.top = size * 1.3; sc.near = .1; sc.far = size * 6;
  scene.add(sun, sun.target, new T.HemisphereLight("#ffffff", g.bg, .55));
  const floor = new T.Mesh(new T.PlaneGeometry(200, 200), new T.ShadowMaterial({ opacity: g.bg === "#10424a" ? .42 : .26 })); floor.rotation.x = -Math.PI / 2; floor.position.y = -.002; floor.receiveShadow = true; scene.add(floor);
  const pts = [], v = new T.Vector3();
  group.traverse((m) => { const p = m.geometry?.attributes?.position; if (!p) return; const step = Math.max(1, Math.floor(p.count / 500)); for (let i = 0; i < p.count; i += step) pts.push(v.fromBufferAttribute(p, i).applyMatrix4(m.matrixWorld).clone()); });
  const cam = new T.PerspectiveCamera(22, W / H, .05, 400), a = (az * Math.PI) / 180, e = (up * Math.PI) / 180;
  const dir = new T.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e));
  let far = size * 3, b;
  for (let k = 0; k < 8; k++) {
    cam.position.copy(mid).addScaledVector(dir, far); cam.lookAt(mid); cam.updateMatrixWorld(true); cam.updateProjectionMatrix();
    b = { x0: 1e9, x1: -1e9, y0: 1e9, y1: -1e9 };
    for (const p of pts) { v.copy(p).project(cam); const x = (v.x + 1) * W / 2, y = (1 - v.y) * H / 2; b.x0 = Math.min(b.x0, x); b.x1 = Math.max(b.x1, x); b.y0 = Math.min(b.y0, y); b.y1 = Math.max(b.y1, y); }
    far *= Math.max((b.x1 - b.x0) / r.w, (b.y1 - b.y0) / r.h);
  }
  cam.setViewOffset(W, H, (b.x0 + b.x1) / 2 - (r.x + r.w / 2), (b.y0 + b.y1) / 2 - (r.y + r.h / 2), W, H);
  R.setPixelRatio(dpr); R.setSize(W, H, false); R.render(scene, cam);
  const c = document.createElement("canvas"); c.className = "t-gl"; c.width = W * dpr; c.height = H * dpr;
  c.getContext("2d").drawImage(R.domElement, 0, 0);
  if (clip) c.style.clipPath = clip;
  stage.append(c);
}

// ---------------------------------------------------------------- flat things

function curves(stage, r, art, g) {
  const colors = [g.main === g.bg ? g.ink : g.main, g.ink, g.trim], pad = 26;
  const list = art.curves.slice(0, 3).map((c) => ({ ...c, f: compileFn(c.y) }));
  const [x0, x1] = art.x?.length === 2 ? art.x : [0, 10];
  const at = (f, x) => { const y = f(x); return Number.isFinite(y) ? y : 0; };
  // the steepest runs out of the top, or the flat ones would be all there is to see
  const ends = list.map((c) => at(c.f, x1)).sort((a, b) => b - a), top = Math.max(1e-9, ends.length > 1 ? Math.min(ends[0], Math.max(ends[1] * 2.6, ends[0] * .3)) : ends[0]);
  const tagW = r.w * .02, pw = r.w - pad - tagW, ph = r.h - pad, X = (x) => pad + ((x - x0) / (x1 - x0)) * pw, Y = (y) => ph - (y / top) * ph;
  let s = `<path d="M${pad} 0V${ph}H${r.w}" fill="none" stroke="${g.ink}" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>`, tags = "";
  const used = [];
  list.forEach((c, i) => {
    let d = "", end = [X(x0), Y(0)];
    for (let k = 0; k <= 160; k++) { const x = x0 + ((x1 - x0) * k) / 160, y = at(c.f, x); if (y > top * 1.02) break; end = [X(x), Y(Math.max(0, y))]; d += `${k ? "L" : "M"}${end[0].toFixed(1)} ${end[1].toFixed(1)}`; }
    s += `<path d="${d}" fill="none" stroke="${colors[i]}" stroke-width="${i ? 20 : 28}" stroke-linecap="round" stroke-linejoin="round"/>`;
    if (!c.tag) return;
    const fs = Math.min(r.w, r.h) * (i ? .13 : .17);
    let ty = end[1] + (i ? -fs * .62 : fs * .5);
    while (used.some((u) => Math.abs(u - ty) < fs * 1.05)) ty -= fs * .3;
    used.push(ty);
    const tx = i ? r.w : end[0] - fs * .35;
    tags += `<foreignObject x="${tx - r.w}" y="${ty - fs * .7}" width="${r.w}" height="${fs * 1.5}"><div xmlns="http://www.w3.org/1999/xhtml" class="t-tag" style="font-size:${fs}px;text-align:right;color:${colors[i]};line-height:1.4">${math(c.tag)}</div></foreignObject>`;
  });
  const e = el("t-box"); place(e, r);
  e.innerHTML = `<svg class="t-svg" width="${r.w}" height="${r.h}" viewBox="0 0 ${r.w} ${r.h}">${s}${tags}</svg>`;
  stage.append(e);
}

function drawText(stage, r, art, g) {
  const e = el("t-box t-text", { color: g.ink }), inner = el("in");
  place(e, r);
  inner.innerHTML = art.parts.map((p) => `<span class="part"><span class="${p.cut ? "cut" : ""}" style="${!p.cut && art.parts.some((q) => q.cut) ? `color:${g.main === BONE ? BONE : g.main === SUN ? g.ink : g.main}` : ""}">${math(p.text)}</span>${p.cut ? `<span class="t-strike" style="background:${g.bg === "#ff7a3a" ? DEEP : RED}"></span>` : ""}</span>`).join("");
  e.append(inner); stage.append(e);
  // on one line or stacked, whichever comes out bigger
  const one = fit(e, inner, r.h);
  if (art.parts.length < 2) return;
  const flat = inner.innerHTML; inner.innerHTML = [...inner.children].map((c) => `<div>${c.outerHTML}</div>`).join("");
  if (fit(e, inner, r.h) <= one * 1.15) { inner.innerHTML = flat; fit(e, inner, r.h); }
}

function code(stage, r, art, g) {
  const e = el("t-box t-code"), inner = el("in", { background: g.bg === "#10424a" ? "#082127" : DEEP, color: BONE, borderRadius: "26px" });
  place(e, r);
  inner.innerHTML = art.lines.slice(0, 5).map((l, i) => `<span class="ln" style="${(art.hot || []).includes(i) ? `background:${SUN};color:${DEEP}` : ""}">${esc(l) || " "}</span>`).join("");
  e.append(inner); stage.append(e);
  fit(e, inner, r.h * .4);
}

function drawing(stage, r, art, g) {
  const e = el("t-box t-pic", { color: g.ink }, picture(art.draw));
  e.style.setProperty("--main", g.main); e.style.setProperty("--on-main", PALE.has(g.main) ? DEEP : "#fff");
  place(e, r); stage.append(e);
  const svg = e.querySelector("svg"); // cropped to what's drawn: the app's pictures leave air around theirs
  if (!svg) throw new Error(`can't draw ${art.draw}`);
  const b = svg.getBBox(); svg.setAttribute("viewBox", `${b.x - 4} ${b.y - 4} ${b.width + 8} ${b.height + 8}`);
}

const cross = (stage, r) => {
  const s = Math.min(r.w, r.h) * .8, e = el("t-box"); place(e, r);
  const d = "M12 12L88 88M88 12L12 88";
  e.innerHTML = `<svg class="t-svg" width="${s}" height="${s}" viewBox="0 0 100 100"><path d="${d}" stroke="#fff" stroke-width="21" stroke-linecap="round"/><path d="${d}" stroke="${RED}" stroke-width="14" stroke-linecap="round"/></svg>`;
  stage.append(e);
};

function art(stage, r, a, g, W, H, clip) {
  if (a.kind === "text") drawText(stage, r, a, g);
  else if (a.kind === "code") code(stage, r, a, g);
  else if (a.kind === "curves") curves(stage, r, a, g);
  else if (a.kind === "draw") drawing(stage, r, a, g);
  else shoot(stage, r, a, g, W, H, clip);
  if (a.crossed) cross(stage, r);
}

// ---------------------------------------------------------------- the poster

function words(stage, r, cover, g, { left = false, slab = null, max = 230 } = {}) {
  const e = el(`t-box t-words${left ? " left" : ""}`, { color: slab ? DEEP : g.ink });
  place(e, r);
  const hot = String(cover.hot || "").toLowerCase().trim(), text = String(cover.words || "").trim(), i = hot ? text.toLowerCase().indexOf(hot) : -1;
  // a "?" or "!" goes in with its word
  const stop = i < 0 ? 0 : i + hot.length + (text.slice(i + hot.length).match(/^[?!.,…]+/)?.[0].length || 0);
  const mark = slab ? `background:${FLAME};color:#fff` : `background:${g.hot};color:${g.onHot}`;
  const inner = el("in", {}, i < 0 ? math(text) : `${math(text.slice(0, i))}<span class="hot" style="${mark}">${math(text.slice(i, stop))}</span>${math(text.slice(stop))}`);
  e.append(inner); stage.append(e);
  if (slab) {
    const pad = max * .22, box = { w: r.w - pad * 2, h: r.h - pad * 1.4 };
    Object.assign(e.style, { width: `${box.w}px`, height: `${box.h}px`, left: `${r.x + pad}px`, top: `${r.y + pad * .7}px` });
    fit(e, inner, max);
    // the card hugs its words
    const w = Math.min(r.w, inner.getBoundingClientRect().width + pad * 2), back = el("t-words slab", { background: "#fff8ea" });
    place(back, { x: r.x + (r.w - w) / 2, y: r.y, w, h: r.h });
    stage.insertBefore(back, e);
    return;
  }
  fit(e, inner, max);
}

function tag(stage, r, text, color, max) {
  const e = el("t-box", { color }), inner = el("t-tag", {}, math(text)); place(e, r); e.append(inner); stage.append(e); fit(e, inner, max);
}

export function drawThumb(stage, cover, vertical) {
  const W = vertical ? 1080 : 1280, H = vertical ? 1920 : 720;
  Object.assign(stage.style, { width: `${W}px`, height: `${H}px` });
  stage.replaceChildren();
  const arts = cover.art.slice(0, 2), bright = GROUNDS[cover.ground] || GROUNDS.sun;
  if (arts.length === 1) {
    const g = bright, a = arts[0];
    const flat = ["text", "code", "curves"].includes(a.kind);
    let r = vertical ? { x: 80, y: 900, w: 920, h: a.tag ? 600 : 760 } : { x: 650, y: 60, w: 570, h: a.tag ? 450 : 580 };
    const wr = vertical ? { x: 70, y: 210, w: 940, h: 600 } : { x: 60, y: 50, w: 550, h: 620 };
    stage.append(el("t-ground", { background: g.bg }));
    if (!flat) { const d = vertical ? 1000 : 720, c = { x: r.x + r.w / 2 - d / 2, y: r.y + r.h / 2 - d / 2, w: d, h: d }, e = el("t-disc", { background: g.disc }); place(e, c); stage.append(e); }
    if (["bars", "blocks"].includes(a.kind) && !vertical) r = { ...r, x: 630, w: 610 };
    if (cover.words) words(stage, wr, cover, g, { left: !vertical, max: vertical ? 250 : 210 });
    else r = vertical ? { x: 80, y: 400, w: 920, h: 1000 } : { x: 90, y: 60, w: 1100, h: 560 };
    art(stage, r, a, g, W, H);
    if (a.tag) tag(stage, vertical ? { x: 90, y: r.y + r.h + 40, w: 900, h: 170 } : { x: 640, y: 540, w: 480, h: 130 }, a.tag, g.ink, vertical ? 170 : 124);
    return;
  }
  // two things against each other: a dark half and a bright one, split on a slant
  const slant = vertical ? 60 : 46, L = `polygon(0 0, ${W / 2 + slant}px 0, ${W / 2 - slant}px 100%, 0 100%)`, Rt = `polygon(${W / 2 + slant}px 0, 100% 0, 100% 100%, ${W / 2 - slant}px 100%)`;
  const sides = [[GROUNDS.deep, L], [bright, Rt]], top = cover.words ? (vertical ? 640 : 196) : (vertical ? 380 : 50);
  sides.forEach(([g, clip]) => stage.append(el("t-ground", { background: g.bg, clipPath: clip })));
  sides.forEach(([g, clip], i) => {
    const a = arts[i], cx = W * (i ? .76 : .24), w = vertical ? 420 : 470, h = vertical ? 660 : (H - top - (a.tag ? 176 : 60));
    const r = { x: cx - w / 2, y: top + (vertical ? 60 : 8), w, h }, d = Math.max(w, h) * (vertical ? 1.15 : 1.2);
    if (!["text", "code", "curves"].includes(a.kind)) { const holder = el("t-ground", { clipPath: clip }), e = el("t-disc", { background: g.disc, position: "absolute" }); place(e, { x: cx - d / 2, y: r.y + h / 2 - d / 2, w: d, h: d }); holder.append(e); stage.append(holder); }
    art(stage, r, a, g, W, H, clip);
    if (a.tag) tag(stage, vertical ? { x: cx - 235, y: r.y + h + 40, w: 470, h: 230 } : { x: i ? cx - 215 : cx - 270, y: H - 148, w: i ? 400 : 540, h: 122 }, a.tag, g.ink, vertical ? 140 : 116);
  });
  if (cover.join) {
    const s = vertical ? 170 : 116, cy = vertical ? top + 390 : (top + H - 150) / 2 + 10, e = el("t-join", { background: "#fff8ea", color: DEEP, fontSize: `${s * .44}px` });
    place(e, { x: W / 2 - s / 2, y: cy - s / 2, w: s, h: s });
    e.innerHTML = cover.join === "arrow" ? `<svg width="${s * .62}" height="${s * .62}" viewBox="0 0 24 24" fill="none" stroke="${DEEP}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"><path d="M4 12h15M13 5.500l6.500 6.500-6.500 6.500"/></svg>` : "vs";
    stage.append(e);
  }
  if (cover.words) words(stage, vertical ? { x: 60, y: 230, w: 960, h: 370 } : { x: 60, y: 30, w: 1160, h: 156 }, cover, bright, { slab: true, max: vertical ? 170 : 116 });
}

// thumb.html: the drafts route holds {covers: [...], vertical: [...]}; the page draws one at a time, on request.
export async function mountThumbs() {
  const id = decodeURIComponent(location.hash.slice(1));
  const set = await (await fetch(`/api/drafts/${encodeURIComponent(id)}`)).json();
  await Promise.all([document.fonts.load('800 80px "National Park"'), document.fonts.load('700 80px "Atkinson Hyperlegible Mono"')]);
  const stage = document.getElementById("thumb");
  window.__thumb = { ready: true, known: (m) => !!modelOf(m), draw: (i) => drawThumb(stage, set.covers[i], set.vertical[i]) };
}
