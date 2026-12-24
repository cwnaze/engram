// engram motion engine: one continuous canvas, GSAP timelines, word-synced actions.
//
// A lesson video is a list of scenes; each scene owns a region of one big world canvas, and
// scene changes are camera moves (whip pans over the dot grid), never cuts or crossfades. Objects
// persist across beats and scenes and change role through actions (move, morph, swap, relayout,
// rearrange). Every action is anchored to a word in its beat's narration.
//
// Motion rules baked in (so a storyboard can't break them): firm ease-out entrances and moves
// (quick start, clean landing), springs only where weight is the point (a swap, the payoff),
// 3-frame staggers, anticipation on exits, arcs for travel, no linear or plain ease-in-out on
// spatial motion, dimming of everything not in focus, and a plain dot grid behind it all.

import { placeLabels } from "./label-layout.js";
import { centerText } from "./textcenter.js";
import { ICONS } from "./icons.js";
import { Stage3D, TYPES_3D, SETS, modelOf } from "./stage3d.js";
import { Direction } from "./direction.js";
import { oneSlash } from "./util.js";

/* global gsap */
// The frame: 1920x1080 for a lesson video, 1080x1920 for a vertical short. One Motion is live at a
// time (the player or the film page), and it sets these when it's made.
let W = 1920, H = 1080;
const FPS = 30;
export const frameOf = (video) => (video?.format === "vertical" ? { w: 1080, h: 1920 } : { w: 1920, h: 1080 });
const FR = 1 / FPS;
const DUR = { small: 12 * FR, standard: 20 * FR, big: 34 * FR };
const STAGGER = 3 * FR;
// a label's words, chiming as they're said, step up the key from the chime's own note: C D E G A
// (equal-tempered ratios; engram/sfx.py word_chime is the C)
const WORD_NOTES = [1, 1.122462, 1.259921, 1.498307, 1.681793];
// a pointer with no label shows its id only when that's a name a viewer would know it by, never the
// script's own shorthand ("cur", "p1")
const MARKER = /^([ijk]|lo|hi|low|high|mid|left|right|front|back|top|head|tail|root|slow|fast|start|end|min|max|pivot)$/i;
const STEP = 0.2; // seconds between the clicks of something built step by step (an array's boxes, a tree's nodes)
const HALF_HEAD = 3.5; // half an arrowhead's length, in stroke widths (7-wide marker, 10-unit viewBox)
// Overshoot on everything reads as generated and makes nothing feel heavier than anything else, so
// the default is a hard ease-out; `spring` is for things that trade places and `snap` for the payoff.
const EASE = { enter: "expo.out", move: "power4.out", arc: "power3.out", exit: "power3.in", cam: "expo.inOut", spring: "back.out(1.4)", snap: "elastic.out(1, 0.45)", flip: "back.out(2.2)" };
// a split-flap change (a value, a label, a word): the old one folds shut fast, the new one snaps open
const FLIP = { fold: 5 * FR, open: 9 * FR };
// An icon (Lucide, web/icons.js) is a line drawing the size of a node, in the engine's line weight.
// Some pictures do what they are as they arrive, so the motion says the same thing as the picture
// and its sound (engram/sfx.py ICON_SOUNDS): a clock's hands sweep round, a bell rings, an hourglass
// turns over, a gauge's needle swings up, a gear turns. Hands are parts (by index) turning about a
// pivot on the icon's 24-unit grid.
const ICON_STROKE = 6;
const GESTURE = {
  clock: { hands: [1], pivot: "12 12", turn: 360 }, "alarm-clock": { hands: [1], pivot: "12 13", turn: 360, ring: true },
  timer: { hands: [1], pivot: "12 14", turn: 360 }, watch: { hands: [0], pivot: "12 12", turn: 360 },
  gauge: { hands: [0], pivot: "12 14", from: -100 }, compass: { hands: [1], pivot: "12 12", from: -160 },
  hourglass: { flip: true }, bell: { ring: true }, "bell-ring": { ring: true }, megaphone: { ring: true },
  settings: { spin: 120 }, cog: { spin: 120 }, sun: { spin: 45 }, fan: { spin: 360 }, "refresh-cw": { spin: 360 },
  repeat: { spin: 360 }, loader: { spin: 180 }, atom: { spin: 180 }, "dice-5": { spin: 360 },
};
const TEXT = { S: 44, M: 58, L: 86, XL: 132 };
const NS = "http://www.w3.org/2000/svg";
const COLOR_KEYS = ["c1", "c2", "c3", "c4", "ink", "muted"];

const el = (tag, attrs = {}, parent) => {
  const n = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, v);
  if (parent) parent.append(n);
  return n;
};
// Storyboards mark key words in canvas text with **…**: they're drawn in an accent color, never as asterisks
const KEY = /(\*\*[^*]+\*\*)/g;
// TeX as plain text, for an equation update aimed at a text block: common commands become their
// symbols, braces and the rest of the markup go
const TEX_SYMBOLS = { cdot: "·", times: "×", le: "≤", leq: "≤", ge: "≥", geq: "≥", ne: "≠", neq: "≠", to: "→", infty: "∞", pi: "π", alpha: "α", beta: "β", lambda: "λ", theta: "θ", sum: "Σ", pm: "±", approx: "≈", log: "log", ln: "ln", sqrt: "√" };
function plainTex(tex) {
  return String(tex ?? "")
    .replace(/\\text\{([^}]*)\}/g, "$1").replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, "$1/$2")
    .replace(/\\([A-Za-z]+)/g, (m, w) => TEX_SYMBOLS[w] ?? w).replace(/\^\{?2\}?/g, "²").replace(/\^\{?3\}?/g, "³")
    .replace(/[{}]/g, "").replace(/\\[,;:!]/g, " ");
}
const plainOf = (text) => String(text ?? "").replace(/\*\*([^*]+)\*\*/g, "$1");
export const colorVar = (c) => `var(--m-${COLOR_KEYS.includes(c) ? c : "ink"})`;
const tint = (c) => (c && c !== "ink" && COLOR_KEYS.includes(c) ? `var(--m-${c}-soft)` : "var(--m-card)");
// GSAP can't interpolate var(--x) strings (it passes through black), so tweens get real colors.
const real = (v) => {
  const m = /^var\((--[\w-]+)\)$/.exec(v || "");
  return m ? getComputedStyle(document.documentElement).getPropertyValue(m[1]).trim() || v : v;
};
const realAttr = (attrs) => Object.fromEntries(Object.entries(attrs).map(([k, v]) => [k, typeof v === "string" ? real(v) : v]));

// Staging: a new element that takes up space enters at the center of the frame and stays there while
// it's narrated, then glides to its storyboard spot when the next such element arrives (or something
// is moved, or the scene ends). Build-time positions stay the storyboard's, since every other action
// reads them; only the timeline shows the detour.
const STAGED = new Set(["node", "box", "math", "array", "code", "axes", "plot", "icon"]);
// the camera looking straight down at the flat frame
export const FLAT = { tilt: 0, az: 0, roll: 0, h: 0, dist: 1, lamp: 1 };
const RIDES = new Set(["node", "box", "icon", "text", "math", "term", "array", "code", "line", "axes", "plot", "arrow"]); // offset with a staged group
const LABEL_GAP = 20; // canvas px of clear space the label solver keeps between labels
const STAGE_GAP = 36; // how close a staged group may come to the caption band

// Sounds describe what moves: each one's pitch glides with the motion (from, to; 1 = as recorded).
// Up, growing, arriving and counting up rise; down, shrinking, leaving and counting down fall;
// sideways and in-place changes stay level.
const PITCH = { level: [1, 1], arrive: [0.94, 1.08], leave: [1.04, 0.82], up: [0.9, 1.22], down: [1.15, 0.85],
                grow: [1, 1.25], shrink: [1.1, 0.88], zoomIn: [0.95, 1.1], zoomOut: [1.08, 0.95] };

const GLOW = 0.55; // focus glow strength (it hugs the shape, so it needs more than a box did)
const DOT_GAP = 48; // background dot grid spacing, in canvas px

// Math as native SVG (MathJax). KaTeX is HTML, which needs a foreignObject, and Safari draws
// foreignObject content ignoring the transforms and opacity around it: every equation landed huge
// in the top-left corner. KaTeX in a foreignObject stays only as the fallback when MathJax is absent.
const texCache = new Map();
function texSvg(tex, size) {
  const MJ = window.MathJax;
  if (!MJ?.tex2svg) return null;
  // one equation, one size: sizing commands (\Huge\times drew a giant symbol mid-line) are dropped
  tex = String(tex).replace(/\\(?:tiny|scriptsize|footnotesize|small|normalsize|large|Large|LARGE|huge|Huge)\b\s*/g, "");
  let hit = texCache.get(tex);
  if (!hit) {
    try {
      const svg = MJ.tex2svg(tex, { display: false }).querySelector("svg");
      const vb = (svg.getAttribute("viewBox") || "").split(/[\s,]+/).map(Number);
      if (vb.length !== 4 || !vb[2]) return null;
      svg.removeAttribute("style"); svg.removeAttribute("width"); svg.removeAttribute("height");
      // asc: how far the glyphs reach above the baseline (the viewBox's top is -ascent, in 1000ths of an em)
      hit = { markup: svg.outerHTML, w: vb[2] / 1000, h: vb[3] / 1000, asc: -vb[1] / 1000 };
      texCache.set(tex, hit);
    } catch { return null; }
  }
  const holder = document.createElementNS(NS, "g");
  holder.innerHTML = hit.markup;
  const svg = holder.firstElementChild;
  const w = hit.w * size, h = hit.h * size;
  svg.setAttribute("width", w); svg.setAttribute("height", h);
  // every term sits on one line: its math axis (0.25em above the baseline, where = and − sit) at
  // y 0. Centered on its own box instead, a term that is mostly below the baseline (", y = 3")
  // rode up, and its comma floated beside the term before it.
  svg.setAttribute("x", -w / 2); svg.setAttribute("y", (0.25 - hit.asc) * size);
  svg.setAttribute("overflow", "visible");
  svg.classList.add("m-math");
  svg.dataset.tex = tex;
  return { svg, w, h };
}

// Resolves once MathJax can typeset and the video's fonts are loaded (or after a short wait, so a
// failed load falls back). Labels are laid out word by word from measured widths: measured while
// Manrope was still loading, they used the fallback font's widths and the words ran together
// ("positionvector") once Manrope drew them.
export function mathReady() {
  const wait = (p) => Promise.race([p, new Promise((r) => setTimeout(r, 4000))]);
  const fonts = document.fonts?.load ? Promise.all(["500 44px Manrope", "600 44px Manrope", "650 44px Manrope", "700 44px Manrope", "750 44px Manrope",
    "700 44px 'National Park'", "600 44px 'Atkinson Hyperlegible Next'", "750 44px 'Atkinson Hyperlegible Next'", "600 44px 'Atkinson Hyperlegible Mono'",
    "500 44px 'JetBrains Mono'", "600 44px 'JetBrains Mono'", "400 44px KaTeX_Main", "italic 400 44px KaTeX_Main"].map((f) => document.fonts.load(f).catch(() => null))) : Promise.resolve();
  return wait(Promise.all([window.MathJax?.startup?.promise, fonts]));
}

export function region(si) {
  return { x: si * 2400, y: (si % 2) * 520 };
}

// ---------------------------------------------------------------- expression for plots


// A formula written the way a person writes it ("-x^2 + 2x", "a sin(x)"), as a function (x, params).
// Read by hand, not handed to the browser as code: JavaScript refuses -x**2, so every downward parabola
// used to draw nothing at all. Anything it can't read is NaN everywhere, as before.
const FNS = { sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan, sinh: Math.sinh, cosh: Math.cosh, tanh: Math.tanh,
  exp: Math.exp, ln: Math.log, log: Math.log, log2: Math.log2, log10: Math.log10, sqrt: Math.sqrt, abs: Math.abs, sign: Math.sign, pow: Math.pow, min: Math.min, max: Math.max, floor: Math.floor, ceil: Math.ceil };
export function compileFn(src, params = {}) {
  const text = String(src || "x").replace(/\*\*/g, "^").replace(/[−–]/g, "-").replace(/[·×]/g, "*"), bad = () => NaN;
  const toks = text.match(/\d+\.?\d*(?:e[+-]?\d+(?![a-z]))?|\.\d+|[a-z_][a-z_0-9]*|[-+*/^(),]|\S/gi) || [];
  let i = 0;
  const eat = (t) => { if (toks[i] !== t) throw new Error(`expected ${t}`); i++; };
  const sum = () => { let a = term(); while (toks[i] === "+" || toks[i] === "-") { const op = toks[i++], l = a, r = term(); a = op === "+" ? (x, p) => l(x, p) + r(x, p) : (x, p) => l(x, p) - r(x, p); } return a; };
  const starts = () => toks[i] != null && /^[\w.(]/.test(toks[i]);
  const term = () => { let a = unary(); for (;;) { const l = a; if (toks[i] === "*") { i++; const r = unary(); a = (x, p) => l(x, p) * r(x, p); } else if (toks[i] === "/") { i++; const r = unary(); a = (x, p) => l(x, p) / r(x, p); } else if (starts()) { const r = power(); a = (x, p) => l(x, p) * r(x, p); } else return a; } };
  const unary = () => { if (toks[i] === "-") { i++; const a = unary(); return (x, p) => -a(x, p); } if (toks[i] === "+") { i++; return unary(); } return power(); };
  const power = () => { const b = atom(); if (toks[i] !== "^") return b; i++; const e = unary(); return (x, p) => b(x, p) ** e(x, p); }; // right to left, and tighter than a minus in front
  const atom = () => {
    const t = toks[i++];
    if (t === "(") { const a = sum(); eat(")"); return a; }
    if (/^[\d.]/.test(t || "")) { const v = Number(t); return () => v; }
    if (t in params) return (x, p) => p[t];
    if (t === "x") return (x) => x;
    if (t === "pi") return () => Math.PI;
    if (t === "e") return () => Math.E;
    if (Object.hasOwn(FNS, t)) { eat("("); const args = [sum()]; while (toks[i] === ",") { i++; args.push(sum()); } eat(")"); return (x, p) => FNS[t](...args.map((a) => a(x, p))); }
    throw new Error(`can't read ${t}`);
  };
  try { const f = sum(); if (i < toks.length) return bad; return (x, p = {}) => f(x, p); } catch { return bad; }
}

// ---------------------------------------------------------------- the engine

// The slot whose value slides into slot `i` when it's set to `now`, or undefined when the value is new
// there. Only a neighbor holding that value that is itself written later moves over, `next` (the slots
// written later in this line) when `i` is being overwritten, `ever` (in this scene) when it's empty. A
// neighbor nobody writes again keeps its value: in a table being filled, 0 1 then another 1, the second
// 1 is a new answer, and sliding the first one over left its box blank.
export function slidesFrom(values, i, now, next, ever) {
  if (now === "") return undefined;
  const written = values[i] === "" ? ever : next;
  return [i - 1, i + 1].find((k) => k >= 0 && k < values.length && values[k] === now && written.has(k));
}

// A scene's last things leaving well before the next arrives left up to seven seconds of empty screen
// under the narration: they stay until what follows comes in, and go as it does. Works on the scenes in
// place (whoever draws them times the same actions), and a second time changes nothing.
export function holdForNext(scenes) {
  const said = (b) => (b.narration || "").split(/\s+/).filter(Boolean), plain = (w) => w.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
  const place = (b, at) => { const all = said(b).map(plain), want = String(at || "").split(/\s+/).map(plain).filter(Boolean); return want.length ? Math.max(0, all.findIndex((_, i) => want.every((w, k) => all[i + k] === w))) : 0; };
  for (const { beats = [] } of scenes || []) {
    const live = new Set();
    let gone = [], empty = null, n = 0;
    for (const b of beats) {
      for (const a of [...(b.actions || [])]) {
        const at = n + place(b, a.at), objs = a.do === "add" ? (a.objs || [a.obj]).filter(Boolean) : a.do === "become" ? [{ id: a.obj?.id || a.id }] : [];
        if (a.do === "exit") {
          if (live.delete(a.id)) gone.push([b, a, at]);
          if (!live.size && gone.length) empty ??= at;
        } else if (objs.length) {
          // (only what left as the screen emptied: something that went earlier went on purpose)
          if (a.do === "add" && empty != null && at - empty >= 5) for (const [from, x, when] of gone) if (when === empty && x.id && !objs.some((o) => o.id === x.id)) {
            from.actions.splice(from.actions.indexOf(x), 1);
            b.actions.splice(b.actions.indexOf(a), 0, { ...x, at: a.at, ...(a.offset ? { offset: a.offset } : {}) });
          }
          if (a.do === "become") live.delete(a.id);
          for (const o of objs) live.add(o.id);
          gone = []; empty = null;
        }
      }
      n += said(b).length;
    }
  }
}

export class Motion extends Direction {
  constructor(host, video) {
    super();
    holdForNext(video?.scenes);
    this.video = video;
    this.host = host;
    ({ w: W, h: H } = frameOf(video));
    this.frame = { w: W, h: H };
    this.svg = el("svg", { class: "motion", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "xMidYMid meet" });
    host.append(this.svg);
    const defs = el("defs", {}, this.svg);
    const grad = el("linearGradient", { id: "m-bg", x1: "0", y1: "0", x2: "1", y2: "1" }, defs);
    el("stop", { offset: "0", "stop-color": "var(--m-bg-a)" }, grad);
    el("stop", { offset: "1", "stop-color": "var(--m-bg-b)" }, grad);
    this.arrowId = `m-arrow-${Math.random().toString(36).slice(2, 8)}`;
    this.dotsId = `m-dots-${this.arrowId.slice(8)}`;
    // focus glow: the object's own outline (its letters, circle, or card), grown a little and blurred
    // into the glow color, instead of a box behind it; grown only slightly, so the hole in a 0 and
    // the gap in = stay open
    this.glowId = `m-glow-${this.arrowId.slice(8)}`;
    // the region is fixed in the object's own units, not a share of its size: a 50% margin around a
    // small glyph ("0", "=") cut the blur off in a hard-edged box
    const glow = this.glowFilter = el("filter", { id: this.glowId, filterUnits: "userSpaceOnUse", x: -1600, y: -1000, width: 3200, height: 2000 }, defs);
    // grown by blurring and then steepening the edge: the same soft, slightly thickened outline as
    // a dilate, which WebKit runs slowly enough on the CPU to drop frames
    el("feGaussianBlur", { in: "SourceAlpha", stdDeviation: 3, result: "spread" }, glow);
    const grow = el("feComponentTransfer", { in: "spread", result: "grown" }, glow);
    el("feFuncA", { type: "linear", slope: 4, intercept: 0 }, grow);
    el("feGaussianBlur", { in: "grown", stdDeviation: 6, result: "soft" }, glow);
    el("feFlood", { style: "flood-color: var(--m-glow)", result: "tint" }, glow);
    el("feComposite", { in: "tint", in2: "soft", operator: "in", result: "lit" }, glow);
    // drawn over the object (a label's knockout outline would hide it underneath), so the object's
    // own shape is cut out: the glow shows only around it and in its holes
    el("feComposite", { in: "lit", in2: "SourceAlpha", operator: "out" }, glow);
    const dots = el("pattern", { id: this.dotsId, width: DOT_GAP, height: DOT_GAP, patternUnits: "userSpaceOnUse" }, defs);
    el("circle", { cx: DOT_GAP / 2, cy: DOT_GAP / 2, r: 2.4, fill: "var(--m-dot)" }, dots);
    // a theme's ground texture: graph-paper lines (Blueprint) or ruled lines (Notebook), transparent
    // unless the theme colors them
    el("path", { d: `M0,0.5 H${DOT_GAP} M0.5,0 V${DOT_GAP}`, fill: "none", stroke: "var(--m-grid, transparent)", "stroke-width": 1.5 }, dots);
    el("path", { d: `M0,${DOT_GAP - 1} H${DOT_GAP}`, fill: "none", stroke: "var(--m-rule, transparent)", "stroke-width": 2 }, dots);
    this.defs = defs;
    this.markers = new Map();
    this.measure = document.createElement("div");
    Object.assign(this.measure.style, { position: "absolute", left: "-99999px", top: "0", whiteSpace: "nowrap", visibility: "hidden" });
    document.body.append(this.measure);

    this.bg = el("rect", { x: -W, y: -H, width: W * 3, height: H * 3, fill: "url(#m-bg)" }, this.svg);
    // the dot grid lives on the world plane (it pans and zooms with the camera, so scene changes
    // read as travel) but outside this.world, which the layout check treats as content
    this.ground = el("g", { class: "m-ground" }, this.svg);
    const span = ((this.video?.scenes?.length || 1) + 2) * 2400;
    el("rect", { x: -W * 2, y: -H * 2, width: span + W * 4, height: H * 5, fill: `url(#${this.dotsId})` }, this.ground);
    this.world = el("g", { class: "m-world" }, this.svg);
    this.edgesLayer = el("g", {}, this.world);
    this.objLayer = el("g", {}, this.world);
    this.fxLayer = el("g", {}, this.world);
    // titles, names and lower thirds live in their own layer, in screen space: the drawing under them can
    // lie down in perspective (stage3d.js) without taking the words with it
    this.hud = el("svg", { class: "motion-hud", viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "xMidYMid meet" });
    host.append(this.hud);
    this.scrim = el("rect", { x: -W, y: -H, width: W * 3, height: H * 3, fill: "var(--m-bg-b)", opacity: 0 }, this.hud);
    this.names = el("g", { class: "m-names" }, this.hud);
    this.overlay = el("g", { class: "m-overlay" }, this.hud);
    // tilt, az(imuth), roll in degrees; h: how far above the ground it looks (px); dist: a multiplier.
    // All zero is the flat frame, looking straight down.
    this.cam = { ...this._mid(region(0)), s: 1, ...FLAT };
    this._mats = new Map(); this._about = new Map(); // see _matrixLook
    this.stage = new Stage3D(this, host);
    if (this.stage.ok) { this.bg.style.display = "none"; this.ground.style.display = "none"; } // the 3D ground takes over
    // how far unfocused objects fade: on a dark ground 30% of a color turns to mud, so dark mode fades less
    this.dim = parseFloat(real("var(--m-dim)")) || 0.3;
    // a serif look sets its type in regular weight (the bold weights are for the sans look)
    this.lightType = real("var(--m-type)") === "light";
    this.objs = new Map();
    this.labels = [];
    this.focused = new Set();
    this.events = [];
    this.floating = []; // staged groups: {scene, dx, dy, parts: Set}, offset from their storyboard spots
    this.rowShift = new Map(); // {scene, y} -> how far a row has slid to stay centered as it grew (_extendRow)
    // storyboard actions the engine couldn't show, with why: the player logs them and the export
    // lists them, so a mismatch between the narration and the picture is never silent
    this.warnings = [];
    this._quiet = new WeakSet(); // adds whose sounds come from their spoken reveal instead
    this.camAimed = false; // a camera action zoomed or panned onto something: the scene's center isn't the screen's
    this.scene = 0;
    this.applyCam();
    this._tick = () => this.sync();
    gsap.ticker.add(this._tick);
  }

  destroy() {
    gsap.ticker.remove(this._tick);
    this.measure.remove();
    this.stage.destroy();
    this.hud.remove();
    this.svg.remove();
  }

  applyCam() {
    const { x, y, s } = this.cam;
    const view = `translate(${W / 2 - x * s} ${H / 2 - y * s}) scale(${s})`;
    this.world.setAttribute("transform", view);
    this.ground.setAttribute("transform", view);
  }

  reset() {
    for (const layer of [this.edgesLayer, this.objLayer, this.fxLayer, this.overlay, this.names]) layer.replaceChildren();
    this.stage.reset(); this.scrim.setAttribute("opacity", 0); this.framed = null; this.set = "table";
    this.objs.clear();
    this.labels.length = 0;
    this.focused.clear(); this.focusIds = [];
    this.events = [];
    this.floating = [];
    this._mats = new Map(); // matrix brackets went with the layers
    this._about = new Map();
    this.rowShift = new Map();
    this.camAimed = false;
    this.warnings = [];
    this.scene = 0;
    Object.assign(this.cam, { ...this._mid(region(0)), s: 1, ...FLAT });
    this.applyCam();
  }

  // ------------------------------------------------------------ positions

  pos(id) {
    const o = this.objs.get(id);
    if (!o) return null;
    return { x: gsap.getProperty(o.g, "x"), y: gsap.getProperty(o.g, "y") };
  }

  _spot(o) { return o ? { x: gsap.getProperty(o.g, "x"), y: gsap.getProperty(o.g, "y") } : null; }

  // What a line or a pointer holds on to. The scene is built whole before it plays, so by then a later
  // thing may have taken the name: a tree's lines hung off the dots of the next tree in the scene.
  _held(id, was) { return was?.renamed ? was : this.objs.get(id); }

  // pos(id) for a tween that reads it when it starts, falling back to `o` itself: the timeline is
  // built for a whole scene before it plays, so a later action may have removed the id by then
  // ("Cannot read properties of null (reading 'x')")
  _posOr(id, o) {
    return this.pos(id) || { x: gsap.getProperty(o.g, "x"), y: gsap.getProperty(o.g, "y") };
  }

  home(si) { return region(si); }
  // a formula as a function of x (and y): what a surface or a crowd's curve is drawn from
  fnOf(src, params = {}) { const f = compileFn(src, { ...params, y: 0 }); return (x, y = 0) => f(x, { ...params, y }); }

  toWorld(x, y) {
    const r = region(this.scene);
    const m = this._mid(r); // (a spot left out is the scene's middle, as its storyboard is laid out)
    return { x: x == null ? m.x : r.x + Number(x), y: y == null ? m.y : r.y + Number(y) };
  }

  // Keep edges and pointers attached to whatever they connect.
  sync() {
    this.applyCam(); // wherever a jump left the camera: its moves overlap, and the last to run isn't always the one that draws
    this.stage.unface();
    // text is measured flat: labels are laid out on the drawing, not on how it looks lying down
    this.svg.style.transform = "";
    for (const o of this.objs.values()) {
      if (o.type === "edge") this._syncEdge(o);
      else if (o.type === "pointer") this._syncPointer(o);
    }
    const lower = this._clearCaptions(); // (a short) nothing slides behind the captions
    this._placeTags();
    const view = this.svg.getScreenCTM();
    // labels keep LABEL_GAP of clear space between them (8 px let them all but touch: the frame read as cluttered)
    if (view && view.a > 0) placeLabels(this.labels, {
      left: view.e, top: view.f, right: view.e + W * view.a, bottom: view.f + (H > W ? 1360 : H) * view.d, // (a short: none is moved down into the captions)
    }, LABEL_GAP * view.a);
    this._matrixLook();
    this.stage.render();
    lower?.();
  }

  // Matrices. Storyboards build a matrix as one array per row, stacked; drawn as rows of boxes it
  // read as separate lists, with the augmented bar as a box of its own ("|" values) or missing.
  // Rows stacked at one x, same length, evenly spaced are drawn as one matrix instead: square
  // brackets around them, no cell boxes, and a divider line where the augmented column starts
  // (a "|" value, a one-column stack of right-hand sides beside it, or, in a scene whose narration
  // says "augmented", before the last column). Recomputed every frame, so it follows moves and
  // swaps and fades with the rows. Only in a scene about matrices: two rows set close together to be
  // compared (Shell sort's gaps) are still two rows of boxes.
  _matrixLook() {
    this._mats ||= new Map();
    const seen = new Set();
    const vis = (o) => o?.g?.isConnected ? Number(gsap.getProperty(o.g, "opacity") ?? 1) * Number(gsap.getProperty(o.inner, "opacity") ?? 1) : 0;
    const rows = [];
    for (const o of this.objs.values()) {
      if (o.type !== "array" || !o.slots?.length || !this._aboutMatrices(o.scene)) continue;
      const slots = o.slots.map((id) => this.objs.get(id));
      if (slots.some((s) => !s?.g?.isConnected)) continue;
      const op = Math.min(...slots.map(vis));
      if (op < 0.05) continue;
      const ps = slots.map((s) => this.pos(s.id));
      const vals = o.vals.map((id) => this.objs.get(id));
      const bar = vals.map((v) => String(v?.value ?? plainOf(v?.spec?.text) ?? "").trim() === "|");
      rows.push({ o, slots, vals, ps, op, bar, n: slots.length, cell: o.cell || 124, h: o.h || 124,
        x: (ps[0].x + ps[ps.length - 1].x) / 2, y: ps.reduce((a, p) => a + p.y, 0) / ps.length, scene: o.scene });
    }
    // stacks: same center x, same length, one row's pitch apart
    rows.sort((a, b) => a.x - b.x || a.y - b.y);
    const stacks = [];
    for (const r of rows) {
      const s = stacks.find((st) => { const last = st[st.length - 1];
        return Math.abs(last.x - r.x) < 8 && last.n === r.n && r.y > last.y && r.y - last.y < r.h * 1.6 && r.y - last.y > r.h * 0.8; });
      if (s) s.push(r); else stacks.push([r]);
    }
    const tall = stacks.filter((s) => s.length >= 2);
    const used = new Set();
    for (const st of tall) {
      if (used.has(st)) continue;
      // a one-column stack of right-hand sides just to the right, row for row: the augmented column
      const right = st[0].ps[st[0].n - 1].x;
      const rhs = tall.find((t) => t !== st && !used.has(t) && t.length === st.length && t[0].n === 1 &&
        t.every((r, k) => Math.abs(r.y - st[k].y) < 8) && t[0].ps[0].x > right && t[0].ps[0].x - right < st[0].cell * 2.6);
      if (rhs) used.add(rhs);
      used.add(st);
      const parts = rhs ? [st, rhs] : [st];
      const all = parts.flatMap((p) => p.flatMap((r) => r.slots.map((s, i) => ({ s, p: r.ps[i], w: r.cell, h: r.h }))));
      const key = st.map((r) => r.o.id).sort().join("+") + (rhs ? "|" + rhs.map((r) => r.o.id).sort().join("+") : ""); // (the same matrix after its rows trade places)
      seen.add(key);
      // dividers: between the coefficient and right-hand stacks, at a "|" column, or (augmented
      // in the narration, no marker) before the last column
      const divs = [];
      const xs = st[0].ps.map((p) => p.x);
      if (rhs) divs.push((xs[xs.length - 1] + st[0].cell / 2 + rhs[0].ps[0].x - rhs[0].cell / 2) / 2);
      const barCol = st[0].bar.findIndex(Boolean);
      if (barCol >= 0) divs.push(xs[barCol]);
      if (!rhs && barCol < 0 && st[0].n >= 3 && this._aboutMatrices(st[0].scene) === "augmented") divs.push((xs[xs.length - 2] + xs[xs.length - 1]) / 2);
      let m = this._mats.get(key);
      if (!m) {
        m = { g: el("g", { class: "m-matrix" }, this.edgesLayer), cells: new Set() };
        const stroke = { fill: "none", stroke: colorVar("ink"), "stroke-width": 5, "stroke-linecap": "round", "stroke-linejoin": "round" };
        m.left = el("path", stroke, m.g); m.right = el("path", stroke, m.g); m.divs = [];
        this._mats.set(key, m);
      }
      // the cells lose their boxes (the brackets frame them now); a "|" cell shows nothing (the line is the bar)
      for (const r of parts.flat()) r.slots.forEach((s, i) => {
        if (!m.cells.has(s)) { m.cells.add(s); s.shape?.setAttribute("stroke-opacity", "0"); s.shape?.setAttribute("fill-opacity", "0"); }
        if (r.bar[i]) { r.vals[i]?.inner && (r.vals[i].inner.style.visibility = "hidden"); }
      });
      const x0 = Math.min(...all.map((c) => c.p.x - c.w / 2)) - 6, x1 = Math.max(...all.map((c) => c.p.x + c.w / 2)) + 6;
      const y0 = Math.min(...all.map((c) => c.p.y - c.h / 2)) + 4, y1 = Math.max(...all.map((c) => c.p.y + c.h / 2)) - 4;
      const lip = 18;
      m.left.setAttribute("d", `M${x0 + lip},${y0} L${x0},${y0} L${x0},${y1} L${x0 + lip},${y1}`);
      m.right.setAttribute("d", `M${x1 - lip},${y0} L${x1},${y0} L${x1},${y1} L${x1 - lip},${y1}`);
      while (m.divs.length < divs.length) m.divs.push(el("line", { stroke: colorVar("ink"), "stroke-width": 4, "stroke-linecap": "round" }, m.g));
      m.divs.forEach((d, k) => {
        if (k >= divs.length) { d.setAttribute("visibility", "hidden"); return; }
        d.removeAttribute("visibility");
        for (const [a, v] of [["x1", divs[k]], ["x2", divs[k]], ["y1", y0 + 10], ["y2", y1 - 10]]) d.setAttribute(a, v);
      });
      m.g.setAttribute("opacity", String(Math.min(...parts.flat().map((r) => r.op))));
    }
    // matrices that came apart (rows moved away, or gone): their cells get their boxes back
    const kept = new Set([...this._mats].filter(([key]) => seen.has(key)).flatMap(([, m]) => [...m.cells]));
    for (const [key, m] of this._mats) if (!seen.has(key)) {
      for (const s of m.cells) if (!kept.has(s)) { s.shape?.removeAttribute("stroke-opacity"); s.shape?.removeAttribute("fill-opacity"); }
      m.g.remove();
      this._mats.delete(key);
    }
  }

  // Whether a scene is about matrices, by what it says or by a "|" column in its rows: "augmented", "matrix" or "".
  // (A graph's adjacency matrix is a table of cells: it keeps its boxes.)
  _aboutMatrices(scene) {
    if (!this._about.has(scene)) {
      const sc = this.video?.scenes?.[scene], beats = sc?.beats || [], said = [sc?.heading, ...beats.map((b) => b.narration)].join(" ");
      const bar = beats.some((b) => (b.actions || []).some((a) => (a.objs || [a.obj]).some((o) => o?.type === "array" && (o.values || []).some((v) => String(v).trim() === "|"))));
      this._about.set(scene, /\baugment/i.test(said) ? "augmented" : bar || (/\bmatri(x|ces)\b/i.test(said) && !/\badjacency\b/i.test(said)) ? "matrix" : "");
    }
    return this._about.get(scene);
  }

  // A node's or box's tag goes on the side no line touches. Below is the default; when an edge or
  // arrow arrives from below (a vector ending at a labeled point), the tag moves to whichever of
  // below / right / above / left points furthest from every line at that object.
  _placeTags() {
    // only lines that are drawn now: one still to come (built ahead in the timeline) flipped a tag
    // above its shape for a moment while things moved
    const shown = (l) => Number(gsap.getProperty(l.path || l.g, "opacity")) > 0.05 && Number(gsap.getProperty(l.path, "stroke-dashoffset") || 0) < 0.95;
    const lines = [...this.objs.values()].filter((l) => !l.removed && (l.type === "edge" || l.type === "arrow") && shown(l));
    for (const o of this.objs.values()) {
      if (!o.tagEl || o.removed) continue;
      const c = this._spot(o);
      const reach = (o.r || Math.max(o.w || 0, o.h || 0) / 2 || 40) + 30;
      const dirs = [];
      for (const l of lines) {
        let ends;
        if (l.type === "edge") {
          const other = l.from === o.id ? l.to : l.to === o.id ? l.from : null;
          const p = other && this.pos(other);
          if (p) dirs.push([p.x - c.x, p.y - c.y]);
          continue;
        }
        const dx = gsap.getProperty(l.g, "x") || 0, dy = gsap.getProperty(l.g, "y") || 0;
        ends = [[l.a.x + dx, l.a.y + dy], [l.b.x + dx, l.b.y + dy]];
        for (const [k, [x, y]] of ends.entries()) {
          if (Math.hypot(x - c.x, y - c.y) <= reach) { const [ox, oy] = ends[1 - k]; dirs.push([ox - c.x, oy - c.y]); }
        }
      }
      // under its shape unless a line runs down from it; then whichever side no line heads toward
      const down = Math.max(-1, ...dirs.map(([x, y]) => y / (Math.hypot(x, y) || 1)));
      const side = down < 0.35 ? "below" : [["below", 0, 1], ["right", 1, 0], ["above", 0, -1], ["left", -1, 0]]
        // below wins a near tie: a tag hopping sides as a line's far end bobs a few pixels reads as a glitch
        .map(([name, ux, uy]) => [name, Math.max(...dirs.map(([x, y]) => (x * ux + y * uy) / (Math.hypot(x, y) || 1))) - (name === "below" ? 0.2 : 0)])
        .sort((p, q) => p[1] - q[1])[0][0];
      if (side === o.tagSide) continue;
      o.tagSide = side;
      const hw = (o.w || o.r * 2 || 80) / 2, hh = (o.h || o.r * 2 || 80) / 2, t = o.tagEl;
      const at = { below: [0, hh + 34, "middle"], above: [0, -hh - 30, "middle"], right: [hw + 16, 0, "start"], left: [-hw - 16, 0, "end"] }[side];
      t.setAttribute("x", at[0]); t.setAttribute("y", at[1]); t.setAttribute("text-anchor", at[2]);
    }
  }

  _radius(o, dx, dy) {
    if (!o) return 0;
    if (o.type === "node") return o.r;
    const hw = (o.w || 100) / 2, hh = (o.h || 60) / 2;
    const k = Math.min(hw / Math.abs(dx || 1e-6), hh / Math.abs(dy || 1e-6));
    return Math.hypot(dx * k, dy * k);
  }

  _syncEdge(e) {
    const A = this._held(e.from, e.A), B = this._held(e.to, e.B), a = this._spot(A), b = this._spot(B);
    if (!a || !b) return;
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
    // a line longer than the frame's diagonal joins objects in different scenes' regions (one end
    // was moved to another scene): drawn, it would streak across every scene in between
    e.g.style.visibility = len > Math.hypot(W, H) ? "hidden" : "";
    if (len > Math.hypot(W, H)) return;
    const ux = dx / len, uy = dy / len;
    const ra = this._radius(A, dx, dy), rb = this._radius(B, dx, dy) + (e.directed ? 3 + HALF_HEAD * 5 : 0);
    const bend = e.bend || 0, nx = -uy, ny = ux;
    const sx = a.x + ux * ra, sy = a.y + uy * ra, ex = b.x - ux * rb, ey = b.y - uy * rb;
    const cx = (sx + ex) / 2 + nx * bend, cy = (sy + ey) / 2 + ny * bend;
    e.path.setAttribute("d", `M${sx},${sy} Q${cx},${cy} ${ex},${ey}`);
    if (e.label) { e.label.setAttribute("x", cx + nx * 40); e.label.setAttribute("y", cy + ny * 40 + 10); }
  }

  // Slide a pointer to a new target. The pointer moving on from lit cells to one outside them lets
  // go of those cells: the check they were singled out for is over (two boxes stayed lit while i
  // slid on past them). Anything else that's lit stays lit. A ghost slot it leaves fades away.
  _movePointer(tl, p, target, t) {
    const st = p, on = this.objs.get(target);
    const from = p.at ?? p.target; // where it points as the timeline is built (st.target changes as it plays)
    p.at = target;
    tl.call(() => { st.prev = st.target; st.P = st.T; st.target = target; st.T = on; st.k = 0; }, null, t);
    tl.to(st, { k: 1, duration: DUR.standard, ease: EASE.move }, t);
    const cell = /^(.*)\[\d+\]$/;
    const lit = (this.focusIds || []).filter((id) => cell.test(id));
    if (lit.includes(from) && !lit.includes(target) && cell.exec(target)?.[1] === cell.exec(from)?.[1]) {
      const rest = this.focusIds.filter((id) => !lit.includes(id));
      this._focus(tl, rest, t);
    }
    // reading code: the highlight goes along to the line the pointer moves to, so the lit line and
    // the pointed line are always the same one
    const line = /^(.*):\d+$/;
    if (this.objs.get(target)?.isLine && (this.focusIds || []).includes(from) && line.exec(from)?.[1] === line.exec(target)?.[1]) {
      this._focus(tl, this.focusIds.map((id) => (id === from ? target : id)), t);
    }
    const ghost = this.objs.get(from);
    if (ghost?.ghost && ![...this.objs.values()].some((q) => q.type === "pointer" && !q.removed && q !== p && q.at === from)) {
      tl.to(ghost.inner, { opacity: 0, duration: DUR.small, ease: "power1.in" }, t + DUR.standard * 0.5);
    }
  }

  // A slot just past either end of an array ("a[8]" of an 8-box array), for a pointer that goes off
  // the end: an empty dashed box in line with the real ones, there only while something points at it
  // (an index out of bounds made visible). Nothing for a target that isn't an array slot.
  _slotPast(tl, target, t) {
    const m = /^(.*)\[(-?\d+)\]$/.exec(String(target || ""));
    const arr = m && this.objs.get(m[1]);
    if (!arr || arr.type !== "array" || arr.removed) return;
    const i = Number(m[2]), n = arr.slots.length;
    if (i >= 0 && i < n) return;
    let g = this.objs.get(target);
    if (!g) {
      const step = arr.cell + 14, end = i < 0 ? arr.slots[0] : arr.slots[n - 1], k = i < 0 ? i : i - (n - 1);
      g = this.create({ type: "box", id: target, x: arr.spec.x, y: arr.spec.y, w: arr.cell, h: arr.h, label: "", color: "muted", tag: String(i) })[0];
      g.ghost = true;
      g.shape.setAttribute("stroke-dasharray", "14 10");
      g.shape.setAttribute("fill-opacity", "0");
      g.shape.removeAttribute("pathLength");
      gsap.set(g.inner, { opacity: 0, scale: 1 });
      // placed beside the array's end slot as it is when the pointer gets there (the array may have moved)
      tl.call(() => { const e = this.pos(end); if (e) gsap.set(g.g, { x: e.x + k * step, y: e.y }); }, null, t);
    }
    tl.to(g.inner, { opacity: 0.75, duration: DUR.small, ease: "power1.out" }, t);
  }

  // A pointer's shape for where it sits: above or below a box (pointing down or up at it), or at the
  // left of a line of code, pointing right at the line with its label before it, so it marks the
  // line being read instead of covering the one above it.
  _shapePointer(p, mode) {
    if (p.mode === mode || !p.arrow) return;
    p.mode = mode;
    const side = mode === "side";
    p.arrow.setAttribute("d", side ? "M-30,-15 L-30,15 L-4,0 z" : mode === "top" ? "M-16,-6 L16,-6 L0,14 z" : "M-16,6 L16,6 L0,-14 z");
    p.text.setAttribute("text-anchor", side ? "end" : "middle");
    p.text.setAttribute("x", side ? -42 : 0);
    p.text.setAttribute("y", side ? 0 : mode === "top" ? -34 : 34);
  }

  _syncPointer(p) {
    const T = this._held(p.target, p.T), b = this._spot(T), a = p.prev ? this._spot(this._held(p.prev, p.P)) : b;
    // a pointer at something that doesn't exist would sit unplaced at the world origin (the
    // top-left corner of the first scene): keep it hidden instead
    p.g.style.visibility = a && b ? "" : "hidden";
    if (!a || !b) return;
    const k = p.k ?? 1;
    if (T?.isLine) { // a line of code: at its left edge, level with it, sliding line to line
      this._shapePointer(p, "side");
      gsap.set(p.g, { x: a.x + (b.x - a.x) * k - T.w / 2 - 22, y: a.y + (b.y - a.y) * k });
      return;
    }
    this._shapePointer(p, p.side === "bottom" ? "bottom" : "top");
    // the tip stays clear of the target's edge (and of its focus pulse, which grows it a little)
    // pointers at the same target stack, so their labels don't overprint (i and j on one box)
    const below = [...this.objs.values()].filter((q) => q.type === "pointer" && !q.removed && q !== p && q.target === p.target && (q.side === "bottom") === (p.side === "bottom"));
    const stack = below.filter((q) => q.made < p.made).length;
    const off = ((T?.h || T?.r * 2 || 100) / 2 + 44 + stack * 84) * (p.side === "bottom" ? 1 : -1);
    gsap.set(p.g, { x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k + off });
  }

  // ------------------------------------------------------------ object construction

  _base(spec, { x, y }) {
    const g = el("g", { class: `m-obj m-${spec.type}`, "data-id": spec.id }, this.objLayer);
    const inner = el("g", { class: "m-inner" }, g);
    gsap.set(g, { x, y });
    gsap.set(inner, { scale: 0, opacity: 0, transformOrigin: "50% 50%" });
    const o = { id: spec.id, type: spec.type, spec, g, inner, scene: this.scene };
    this.objs.set(spec.id, o);
    return o;
  }

  _trackLabel(content, priority, key = content) {
    const layer = el("g", { "data-label-layout": "" });
    content.replaceWith(layer);
    layer.append(content);
    this.labels.push({ content, layer, priority, key, dx: 0, dy: 0, going: 0 });
  }

  // A size (px) at which words fit in a shape this wide.
  _fit(text, size, wide) { const w = this._textWidth(String(text ?? ""), size); return w > wide ? Math.max(24, Math.floor((size * wide) / w)) : size; }

  _weight(w) { return this.lightType ? (w >= 750 ? 500 : 400) : w; }

  _label(parent, text, size, fill = "var(--m-ink)", weight = 650, font = "var(--m-font)") {
    const t = el("text", { "text-anchor": "middle", fill, style: `font: ${this._weight(weight)} ${size}px ${font}` }, parent);
    this._rich(t, text);
    return centerText(t, size); // the same middle in Safari, Chrome and Firefox (textcenter.js)
  }

  // Set a text element's words, with **key words** as accent-colored spans.
  _rich(t, text) {
    const parts = String(text ?? "").split(KEY).filter(Boolean);
    if (!/\*\*[^*]+\*\*/.test(String(text ?? ""))) { t.textContent = plainOf(text); return; }
    t.replaceChildren();
    for (const p of parts) {
      const key = /^\*\*[^*]+\*\*$/.test(p);
      el("tspan", key ? { fill: colorVar(t.dataset.accent || "c2") } : {}, t).textContent = key ? p.slice(2, -2) : p;
    }
  }

  // A label floating on the canvas (not inside a box or node) gets a knockout outline in the
  // background color under its letters, so a line running behind it can't cut through the text.
  _free(t) {
    t.classList.add("m-free");
    return t;
  }

  _tag(o, text) {
    if (!text) return;
    const below = (o.h || o.r * 2 || 80) / 2 + 34;
    o.tagEl = this._free(this._label(o.inner, text, TEXT.S * 0.82, "var(--m-muted)", 600));
    o.tagEl.setAttribute("y", below);
    // the glow is a copy of the whole object (_halo): the small tag under it is left out of that
    // copy (the variable is 0 inside the halo), or the glow smeared it into a blur
    o.tagEl.style.opacity = "var(--m-tag-shown, 1)";
    this._trackLabel(o.tagEl, 2);
    this.labels.at(-1).index = /\[\d+\]$/.test(o.id); // (an array's index number: under its own box, or not shown)
  }

  // A value sliding from slot `from` to slot `to` of an array, the way memory shifts: the value travels
  // over (a low arc), whatever was in the destination lifts away, and the slot it left is empty.
  _slideValue(tl, arr, from, to, t) {
    const mover = this.objs.get(arr.vals[from]), old = this.objs.get(arr.vals[to]);
    const sTo = arr.slots[to], sFrom = arr.slots[from], oTo = this.objs.get(sTo), oFrom = this.objs.get(sFrom);
    if (!mover || !old || !oTo || !oFrom) return t;
    const d = DUR.standard * 1.1;
    if (String(old.value ?? plainOf(old.spec?.text)) !== "") tl.to(old.inner, { y: 46, opacity: 0, duration: DUR.small, ease: "power2.in" }, t); // overwritten: it drops away
    this._arcMove(tl, mover, () => this._posOr(sTo, oTo).x, () => this._posOr(sTo, oTo).y, t, d, 0.18, EASE.move);
    // the old one (now nothing) takes the slot that was left, empty and in place for what comes next
    tl.set(old.g, { x: () => this._posOr(sFrom, oFrom).x, y: () => this._posOr(sFrom, oFrom).y }, t + d);
    tl.call(() => this._rich(old.words[0], ""), null, t + d);
    tl.set(old.inner, { y: 0, opacity: 1 }, t + d);
    old.value = "";
    old.readyAt = t + d; // empty and in place from here: a value written into it waits until then
    [arr.vals[from], arr.vals[to]] = [arr.vals[to], arr.vals[from]];
    this._pulse(tl, oTo, t + d * 0.8, 1.06);
    return t + d;
  }

  // A value written into an empty slot drops in from above and settles, like a card set down.
  _dropValue(tl, v, text, t) {
    if (!v) return t;
    t = Math.max(t, v.readyAt || 0);
    v.words[0].__said = text;
    tl.call(() => this._rich(v.words[0], text), null, t);
    tl.fromTo(v.inner, { y: -80, opacity: 0 }, { y: 0, opacity: 1, duration: DUR.standard, ease: "back.out(1.8)", immediateRender: false }, t);
    return t;
  }

  // An array with no room left grows a slot at its end: the row slides half a slot the other way
  // so it stays centered where it was, and the new (empty) slot draws in. Returns when it's ready.
  _growArray(tl, arr, t) {
    const step = arr.cell + 14, half = step / 2, n = arr.vals.length;
    const lastSlot = this.objs.get(arr.slots[n - 1]);
    const at = lastSlot.home || this.pos(lastSlot.id), r = region(this.scene);
    const parts = [...arr.slots, ...arr.vals].map((id) => this.objs.get(id)).filter(Boolean);
    parts.forEach((m, k) => {
      const h = m.home || this.pos(m.id);
      if (h) m.home = { x: h.x - half, y: h.y };
      this._arcMove(tl, m, () => this._posOr(m.id, m).x - half, () => this._posOr(m.id, m).y, t + Math.min(k, 4) * FR, DUR.standard, 0);
    });
    const id = arr.spec.id, x = at.x + half - r.x, y = at.y - r.y;
    const slot = this.create({ type: "box", id: `${id}[${n}]`, x, y, w: arr.cell, h: arr.h, label: "", color: arr.spec.color, tag: arr.spec.indices === false ? "" : String(n) })[0];
    const val = this.create({ type: "text", id: `${id}#${n}`, x, y, text: "", size: "M", px: arr.valuePx })[0];
    const below = this.objs.get(arr.vals[0])?.g; // the new box goes under the values that will slide onto it
    if (below?.parentNode === slot.g.parentNode) slot.g.parentNode.insertBefore(slot.g, below);
    val.words.forEach((w) => w.classList.remove("m-free"));
    val.value = "";
    arr.slots.push(slot.id); arr.vals.push(val.id);
    arr.w += step;
    this._enter(tl, [slot, val], t + DUR.small);
    return t + DUR.standard * 1.2;
  }

  // A thing added just past the end of a row of things (a node after the last of a linked list, a
  // card in front of the first) extends that row: the row first slides half a step the other way, so
  // the whole row, the new thing included, stays balanced where it stood (kept inside the frame),
  // then the new thing comes in. Later spots the storyboard gave on that row are read in the row's
  // original frame, so they still land one step past its end.
  _extendRow(tl, specs, t) {
    const kinds = new Set(["node", "box", "icon"]), r = region(this.scene);
    const grouped = new Set([...this.objs.values()].filter((o) => o.type === "treeref" && !o.removed).flatMap((o) => o.members || []));
    const center = (o) => { const h = this._home(o); return h && { x: (h.x0 + h.x1) / 2, y: (h.y0 + h.y1) / 2 - (o.tagEl ? 28 : 0) }; };
    let moved = false;
    for (const s of specs) {
      if (!kinds.has(s.type) || s.on != null || s.x == null || s.y == null) continue;
      const band = [...this.rowShift.keys()].find((k) => k.scene === this.scene && Math.abs(k.y - s.y) < 24);
      if (band) s.x = Number(s.x) + this.rowShift.get(band);
      const wx = r.x + Number(s.x), wy = r.y + Number(s.y);
      const row = [...this.objs.values()].filter((o) => !o.removed && o.g && o.scene === this.scene && kinds.has(o.type)
        && !/[[#]/.test(o.id) && !grouped.has(o.id) && o.id !== s.id && (() => { const c = center(o); return c && Math.abs(c.y - wy) < 24; })());
      if (!row.length) continue;
      const xs = row.map((o) => center(o).x).sort((p, q) => p - q);
      const width = (o) => o.w || (o.r ? o.r * 2 : o.size) || 170;
      let d;
      if (xs.length >= 2) {
        const gaps = xs.slice(1).map((x, k) => x - xs[k]).sort((p, q) => p - q);
        d = gaps[Math.floor(gaps.length / 2)];
        if (gaps.some((g) => Math.abs(g - d) > d * 0.3)) continue; // not an evenly spaced row
      } else {
        d = Math.abs(wx - xs[0]);
        if (d < width(row[0]) * 1.1 || d > width(row[0]) * 3.2) continue;
      }
      const side = Math.abs(wx - (xs[xs.length - 1] + d)) < d * 0.3 ? 1 : Math.abs(wx - (xs[0] - d)) < d * 0.3 ? -1 : 0;
      if (!side) continue;
      // what rides with the row: its members and any label or end marker on the same line ("null")
      const riders = [...this.objs.values()].filter((o) => !o.removed && o.g && o.scene === this.scene && o.type === "text"
        && (() => { const c = center(o); return c && Math.abs(c.y - wy) < 30 && c.x > xs[0] - d * 1.3 && c.x < xs[xs.length - 1] + d * 1.3; })());
      const all = [...row, ...riders];
      const span = this._union(all);
      const nw = Number(s.w || (s.r ? s.r * 2 : s.size) || 170) / 2;
      const x0 = Math.min(span.x0, wx - nw), x1 = Math.max(span.x1, wx + nw);
      // alone at its height (nothing else beside it but its own markers, pointers and captions), the
      // grown row centers in the frame; sharing the height with something, it stays balanced in place
      const others = [...this.objs.values()].some((o) => !o.removed && o.g && o.scene === this.scene && !all.includes(o)
        && !["edge", "arrow", "pointer", "caption", "treeref", "term", "line"].includes(o.type) && !/[[#]/.test(o.id)
        && (() => { const h = this._home(o); return h && h.y1 > span.y0 - 60 && h.y0 < span.y1 + 60; })());
      let shift = others ? -side * d / 2 : this._mid(r).x - (x0 + x1) / 2;
      if (x0 + shift < r.x + 96) shift = r.x + 96 - x0;
      if (x1 + shift > r.x + W - 96) shift = r.x + W - 96 - x1;
      if (x0 + shift < r.x + 96 - 1) continue; // too wide to fit either way: leave it
      if (Math.abs(shift) < 4) { const key = band || { scene: this.scene, y: Number(s.y) }; if (!band) this.rowShift.set(key, 0); continue; }
      all.forEach((m, k) => {
        const h = m.home || this.pos(m.id);
        if (h) m.home = { x: h.x + shift, y: h.y };
        this._arcMove(tl, m, () => this._posOr(m.id, m).x + shift, () => this._posOr(m.id, m).y, t + Math.min(k, 4) * FR, DUR.standard, 0);
      });
      s.x = Number(s.x) + shift;
      const key = band || { scene: this.scene, y: Number(s.y) };
      this.rowShift.set(key, (this.rowShift.get(key) || 0) + shift);
      moved = true;
    }
    return moved ? t + DUR.standard * 0.9 : t;
  }

  // An icon's drawing: its parts on the 24-unit grid, scaled to the icon's size, stroked in its color
  // at the engine's line weight. Returns the drawing's group (an icon morphing into another keeps
  // the old one until it has folded away).
  _drawIcon(o, name) {
    const k = o.size / 24;
    // the flap is what flips (it has no transform of its own for GSAP to overwrite); the drawing
    // inside it is placed and scaled onto the 24-unit grid
    const art = el("g", { class: "m-icon" }, o.inner);
    const grid = el("g", { transform: `translate(${-o.size / 2},${-o.size / 2}) scale(${k})`, fill: "none",
      stroke: colorVar(o.c || "ink"), "stroke-width": ICON_STROKE / k, "stroke-linecap": "round", "stroke-linejoin": "round" }, art);
    const inner = el("g", {}, grid); // what a gesture turns as a whole
    o.icon = name; o.art = art; o.artGrid = grid; o.artInner = inner;
    o.parts = ICONS[name].map(([tag, attrs]) => el(tag, { ...attrs, pathLength: 1 }, inner));
    if (o.text) o.inner.append(o.text.closest("[data-label-layout]") || o.text);
    return art;
  }

  // The icon's drawing traces itself on, part by part, then does its gesture.
  _traceIcon(tl, o, at, d) {
    o.parts.forEach((x, i) => {
      tl.set(x, { attr: { "stroke-dasharray": 1, "stroke-dashoffset": 1 } }, at);
      tl.to(x, { attr: { "stroke-dashoffset": 0 }, duration: d * 0.75, ease: "power2.inOut" }, at + i * 2 * FR);
      tl.set(x, { attr: { "stroke-dasharray": "none" } }, at + i * 2 * FR + d * 0.75);
    });
    return this._gesture(tl, o, at + d * 0.55);
  }

  _gesture(tl, o, t) {
    const g = GESTURE[o.icon];
    if (!g) return t;
    const ease = "power2.inOut";
    if (g.hands) for (const i of g.hands) {
      const hand = o.parts[i];
      if (!hand) continue;
      if (g.turn) tl.fromTo(hand, { rotation: 0, svgOrigin: g.pivot }, { rotation: g.turn, svgOrigin: g.pivot, duration: 1.1, ease, immediateRender: false }, t);
      if (g.from) tl.fromTo(hand, { rotation: g.from, svgOrigin: g.pivot }, { rotation: 0, svgOrigin: g.pivot, duration: 0.8, ease: "back.out(2.4)", immediateRender: false }, t);
      if (g.from) tl.set(hand, { rotation: g.from, svgOrigin: g.pivot }, t - FR); // waiting low before it swings
    }
    const whole = o.artInner;
    if (g.flip) tl.fromTo(whole, { rotation: 0, svgOrigin: "12 12" }, { rotation: 180, svgOrigin: "12 12", duration: 0.7, ease: "back.out(1.6)", immediateRender: false }, t);
    if (g.spin) tl.fromTo(whole, { rotation: 0, svgOrigin: "12 12" }, { rotation: g.spin, svgOrigin: "12 12", duration: 0.9, ease: "power3.out", immediateRender: false }, t);
    if (g.ring) tl.fromTo(whole, { rotation: 0, svgOrigin: "12 3" }, { keyframes: { rotation: [-14, 12, -8, 5, 0] }, svgOrigin: "12 3", duration: 0.7, ease: "none", immediateRender: false }, t);
    return t + 1.1;
  }

  // An arrowhead in one color. Its middle sits on the line's end (refX 5 of 10), so the stem stops
  // halfway into the head instead of poking its round cap out past the point; every line with a
  // head is cut short by half a head (HALF_HEAD × its stroke width) so the tip lands where it did.
  // Each color gets its own marker filled with that color: Safari
  // doesn't support fill="context-stroke", and draws those arrowheads black on the dark ground.
  _marker(c) {
    const key = COLOR_KEYS.includes(c) ? c : "ink";
    if (!this.markers.has(key)) {
      const id = `${this.arrowId}-${key}`;
      const marker = el("marker", { id, viewBox: "0 0 10 10", refX: "5", refY: "5", markerWidth: "7", markerHeight: "7", orient: "auto-start-reverse" }, this.defs);
      el("path", { d: "M0,0 L10,5 L0,10 z", fill: colorVar(key) }, marker);
      this.markers.set(key, id);
    }
    return this.markers.get(key);
  }

  // The focus mark: a soft glow in the object's own shape (shown at GLOW opacity), not a ring or a
  // box around it. It's a live copy of the object, laid over it with the object cut out, so it
  // follows every scale, move, and text change without being resized.
  //
  // Each glow has its own copy of the filter, its region fitted to the object when the glow comes
  // on (_fitGlow). One shared region big enough for anything (3200 x 2000) made Safari blur a
  // canvas that size, doubled on a Retina screen, for every glowing object on every frame that
  // anything moved: the video stuttered whenever something was in focus. A hidden glow is
  // visibility: hidden (GSAP's autoAlpha), not just transparent, so it isn't drawn at all, and it
  // only points at its object while it shows (_syncHalo): WebKit rebuilds a <use>'s copy whenever
  // the original changes, so 24 array cells entering at once each rebuilt an invisible copy too.
  _halo(o) {
    if (!o.inner.id) o.inner.id = `m-in-${Math.random().toString(36).slice(2, 9)}`;
    const f = this.glowFilter.cloneNode(true);
    f.id = `${o.inner.id}-glow`;
    this.defs.append(f);
    o.glowFilter = f;
    o.halo = el("use", { filter: `url(#${f.id})`, opacity: 0, class: "m-halo", style: "--m-tag-shown: 0; visibility: hidden" }, o.g);
    o.haloRef = `#${o.inner.id}`;
  }

  // A glow copies its object only while it's showing.
  _syncHalo(o) {
    const h = o.halo;
    if (!h) return;
    const on = h.style.visibility !== "hidden" && Number(gsap.getProperty(h, "opacity")) > 0;
    if (on && !h.hasAttribute("href")) h.setAttribute("href", o.haloRef);
    else if (!on && h.hasAttribute("href")) h.removeAttribute("href");
  }

  // Fit a glow's filter region to its object as drawn now, with room for the blur and for the
  // object to swell a little while it's lit (a pulse, a payoff lift).
  _fitGlow(o) {
    if (this._deferGlow) { this._deferGlow.add(o); return; } // a seek: fitted once, at the end
    const f = o.glowFilter, host = o.halo?.parentNode;
    if (!f || !host) return;
    let r;
    try { r = o.inner.getBBox(); } catch { return; }
    const into = host.getScreenCTM?.(), from = o.inner.getScreenCTM?.();
    if (!into || !from || !r.width && !r.height) return;
    const M = into.inverse().multiply(from);
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const [x, y] of [[r.x, r.y], [r.x + r.width, r.y], [r.x, r.y + r.height], [r.x + r.width, r.y + r.height]]) {
      const q = new DOMPoint(x, y).matrixTransform(M);
      x0 = Math.min(x0, q.x); x1 = Math.max(x1, q.x); y0 = Math.min(y0, q.y); y1 = Math.max(y1, q.y);
    }
    const pad = 36 + 0.12 * Math.max(x1 - x0, y1 - y0);
    f.setAttribute("x", x0 - pad); f.setAttribute("y", y0 - pad);
    f.setAttribute("width", x1 - x0 + 2 * pad); f.setAttribute("height", y1 - y0 + 2 * pad);
  }

  // Bring a glow up (or down) to `to`, fitting its region as it starts.
  _glowTo(tl, o, to, t, duration = 9 * FR) {
    const sync = () => this._syncHalo(o);
    tl.to(o.halo, { autoAlpha: to, duration, ease: "power2.out", onStart: to > 0 ? () => { this._fitGlow(o); sync(); } : sync, onUpdate: sync, onComplete: sync, onReverseComplete: sync }, t);
  }

  // Plane coordinates -> scene pixels for anything placed "on" an axes object: x, y (and x1…y2)
  // are then coordinates in that plane, so (1, -1) lands one tick right and one tick down.
  _onAxes(spec) {
    const ax = spec && spec.on != null ? this.objs.get(spec.on) : null;
    if (!ax || ax.type !== "axes") return spec;
    const w = this.pos(ax.id), r = region(this.scene);
    const ox = w.x - r.x, oy = w.y - r.y, u = ax.unit;
    const out = { ...spec };
    if (spec.type === "plot") { // a curve on these axes is drawn in their coordinates: its box is the part of them it covers
      const [xa, xb] = ax.spec.x_range || [-4, 4], [ya, yb] = ax.spec.y_range || [-3, 3], [a, b] = spec.x_range || [xa, xb];
      const x0 = Math.max(Number(a), xa), x1 = Math.min(Number(b), xb);
      return { ...out, bare: true, x_range: [x0, x1], y_range: [ya, yb], w: (x1 - x0) * u, h: (yb - ya) * u, x: ox + ((x0 + x1) / 2) * u, y: oy - ((ya + yb) / 2) * u };
    }
    for (const [kx, ky] of [["x", "y"], ["x1", "y1"], ["x2", "y2"]]) {
      if (spec[kx] != null) out[kx] = ox + Number(spec[kx]) * u;
      if (spec[ky] != null) out[ky] = oy - Number(spec[ky]) * u;
    }
    return out;
  }

  // Something plotted on axes that moves to a spot inside their ranges moves in their coordinates, said or not:
  // (2, 3) read as pixels sent the climber's dot from its hill to the corner of the frame.
  _sameAxes(a) {
    const o = a.on == null && this._resolve(a.id)[0], ax = o?.spec?.on != null ? this.objs.get(o.spec.on) : null;
    if (ax?.type !== "axes" || a.x == null || a.y == null) return a;
    const within = (v, [lo, hi]) => Number(v) >= Number(lo) - 1 && Number(v) <= Number(hi) + 1;
    return within(a.x, ax.spec.x_range || [-4, 4]) && within(a.y, ax.spec.y_range || [-3, 3]) ? { ...a, on: o.spec.on } : a;
  }

  // Circles moved closer together than they are wide are made small enough to stand side by side
  // (coins lined up as "4 1 1" lay over each other).
  _makeRoom(tl, o, t) {
    const acts = this._beat?.src?.actions || [], after = acts.slice(acts.findIndex((x) => x.do === "move" && x.id === o.id) + 1);
    const plain = (q) => q.type === "node" && !q.removed && !q.dot && !q.three && q.scene === this.scene && q.spec?.label != null && q.spec.on == null;
    if (!plain(o)) return;
    for (const q of this.objs.values()) {
      if (q === o || !plain(q) || after.some((x) => x.do === "exit" && x.id === q.id)) continue;
      const go = after.find((x) => x.do === "move" && x.id === q.id && x.on == null && x.x != null && x.y != null);
      const at = go ? this.toWorld(go.x, go.y) : q.home || this.pos(q.id); if (!at) continue;
      const d = Math.hypot(at.x - o.home.x, at.y - o.home.y), both = o.r + q.r;
      if (d >= both || d < both * 0.6 || Math.max(o.r, q.r) > Math.min(o.r, q.r) * 1.6) continue; // (one laid right on another is meant to be)
      const room = d - 10, or = o.r, qr = q.r;
      for (const [m, r] of [[o, Math.min(or, Math.max(room / 2, room - qr))], [q, Math.min(qr, Math.max(room / 2, room - or))]]) {
        if (r >= m.r) continue;
        m.r = r; tl.to(m.shape, { attr: { r }, duration: DUR.standard, ease: EASE.move }, t);
        const px = this._fit(m.spec.label, Math.round(r * 0.8), r * 1.72);
        if (m.text) tl.to(m.text, { fontSize: px, attr: { dy: px * 0.33 }, duration: DUR.standard, ease: EASE.move }, t);
      }
    }
  }

  // Named pictures moved into a column closer than they are tall are drawn small enough to stand over their own
  // names (a clock sat on the telescope's "5 kg, $10").
  _stackIcons(tl, o, t) {
    const acts = this._beat?.src?.actions || [], after = acts.slice(acts.findIndex((x) => x.do === "move" && x.id === o.id) + 1);
    const plain = (q) => q.type === "icon" && !q.removed && q.scene === this.scene && q.spec?.on == null && q.art;
    if (!plain(o)) return;
    for (const q of this.objs.values()) {
      if (q === o || !plain(q) || after.some((x) => x.do === "exit" && x.id === q.id)) continue;
      const go = after.find((x) => x.do === "move" && x.id === q.id && x.on == null && x.x != null && x.y != null);
      const at = go ? this.toWorld(go.x, go.y) : q.home || this.pos(q.id); if (!at) continue;
      const over = at.y < o.home.y ? q : o, dy = Math.abs(at.y - o.home.y), size = (o.size + q.size) / 2;
      if (!over.text || Math.abs(at.x - o.home.x) > size * 0.6 || dy < size * 0.6) continue;
      const fit = dy - 84; // the upper one's name, and a little air
      if (fit >= size || fit < 60) continue;
      for (const m of [o, q]) {
        if (m.size <= fit) continue;
        const k = fit / (m.size0 ||= m.size); m.size = m.w = m.h = fit;
        tl.to(m.art, { scale: k, svgOrigin: "0 0", duration: DUR.standard, ease: EASE.move }, t);
        if (m.text) tl.to(m.text, { attr: { y: fit / 2 + 40 }, duration: DUR.standard, ease: EASE.move }, t);
        m.span = { ...m.span, y0: -fit / 2, y1: fit / 2 + (m.text ? 66 : 0) };
      }
    }
  }

  create(spec) {
    spec = this._onAxes(spec);
    if (!spec || !spec.id || !spec.type) return [];
    // A name from an earlier scene is a new object here: storyboards reuse short names ("t1", "cap")
    // scene to scene, and taking the old one ("31 years", parked in scene 1) left the new text unmade.
    // The old one and its parts (an array's boxes and values, an equation's terms) step aside under
    // other keys and stay where they were, in their own scene.
    const prior = this.objs.get(spec.id);
    if (prior && !prior.removed && prior.scene !== this.scene && spec.type !== "treeref") this._retire(spec.id);
    const existing = this.objs.get(spec.id);
    if (existing && !existing.removed) return [existing];
    if (existing) existing.renamed = true;
    if (existing) this.objs.set(`${spec.id}~${Math.random().toString(36).slice(2, 7)}`, existing); // keep syncing the ghost
    if (spec.type === "caption" && spec.y == null && H > W) spec = { ...spec, y: 1370 }; // a short's caption is low in the frame, not across the picture
    const p = this.toWorld(spec.x, spec.y);
    const c = spec.color;
    if (TYPES_3D.has(spec.type)) return this._create3d(spec, p);
    if (this._stands(spec)) return this._standing(spec, p);
    switch (spec.type) {
      case "counter": return this._createCounter(spec, p);
      case "node": {
        const o = this._base(spec, p);
        o.r = spec.r || 58;
        // a point plotted on axes is at least big enough to see land (a 10 px dot vanished into the grid)
        if (spec.on != null) o.r = Math.max(o.r, 14);
        // a point-sized node is a solid dot in its color; a ring that small reads as a hole
        const dot = o.dot = o.r <= 18 && !spec.label;
        o.shape = el("circle", { r: o.r, fill: dot ? colorVar(c || "ink") : tint(c), stroke: colorVar(c || "ink"), "stroke-width": dot ? 0 : 5, pathLength: 1 }, o.inner);
        this._halo(o, "circle");
        o.text = this._label(o.inner, spec.label, this._fit(spec.label, Math.round(o.r * 0.8), o.r * 1.72));
        this._trackLabel(o.text, 0);
        this._tag(o, spec.tag);
        return [o];
      }
      case "box": {
        const o = this._base(spec, p);
        o.w = spec.w || 170; o.h = spec.h || 120;
        o.shape = el("rect", { x: -o.w / 2, y: -o.h / 2, width: o.w, height: o.h, rx: 18, fill: tint(c), stroke: colorVar(c || "ink"), "stroke-width": 5, pathLength: 1 }, o.inner);
        this._halo(o, "rect");
        o.text = this._label(o.inner, spec.label, this._fit(spec.label, Math.min(TEXT.M, o.h * 0.5), o.w - 26));
        this._trackLabel(o.text, 0);
        this._tag(o, spec.tag);
        return [o];
      }
      case "icon": {
        const o = this._base(spec, p);
        o.size = Number(spec.size) || 180;
        o.w = o.h = o.size;
        o.c = c;
        this._drawIcon(o, ICONS[spec.icon] ? spec.icon : "circle-question-mark");
        this._halo(o);
        // its name sits under the picture, ink and small: the picture says what it is, the word confirms it
        if (spec.label) {
          o.text = this._label(o.inner, spec.label, TEXT.S, "var(--m-ink)", 650);
          o.text.setAttribute("y", o.size / 2 + 44);
          this._trackLabel(o.text, 1);
        }
        const half = Math.max(o.size, spec.label ? this._textWidth(plainOf(spec.label), TEXT.S, 650, "var(--m-font)") : 0) / 2;
        o.span = { x0: -half, x1: half, y0: -o.size / 2, y1: o.size / 2 + (spec.label ? 70 : 0) };
        return [o];
      }
      case "text":
      case "title": {
        const o = this._base(spec, p);
        const size = spec.px || (TEXT[spec.size] || (spec.type === "title" ? TEXT.XL : TEXT.M)) * this._besideWords(spec);
        // words, each marked when it's inside a **key** run (a run can span several words)
        const marked = String(spec.text || "").split(KEY).filter(Boolean).flatMap((p) => {
          const key = /^\*\*[^*]+\*\*$/.test(p);
          return (key ? p.slice(2, -2) : p).split(/\s+/).filter(Boolean).map((w) => ({ w, key }));
        });
        const words = marked.map((m) => m.w);
        o.words = [];
        // kinetic titles animate word by word; labels as a single unit
        const group = el("g", {}, o.inner);
        let cursor = 0;
        const widths = words.map((w) => this._textWidth(w, size, spec.type === "title" ? 750 : 650, spec.type === "title" ? "var(--m-display)" : "var(--m-font)"));
        const space = size * 0.3, total = widths.reduce((a, b) => a + b, 0) + space * (words.length - 1);
        words.forEach((w, i) => {
          const t = this._free(this._label(group, w, size, colorVar(marked[i].key ? spec.accent || "c2" : c || "ink"), spec.type === "title" ? 750 : 650, spec.type === "title" ? "var(--m-display)" : "var(--m-font)"));
          if (spec.accent) t.dataset.accent = spec.accent;
          t.setAttribute("x", -total / 2 + cursor + widths[i] / 2);
          cursor += widths[i] + space;
          o.words.push(t);
        });
        // an empty text (an array's empty slot) still has its element, for the value written into it later
        if (!o.words.length) o.words.push(this._free(this._label(group, "", size, colorVar(c || "ink"), spec.type === "title" ? 750 : 650, spec.type === "title" ? "var(--m-display)" : "var(--m-font)")));
        this._trackLabel(group, 1);
        o.w = total + 30; o.h = size * 1.3;
        o.font = [size, spec.type === "title" ? 750 : 650, spec.type === "title" ? "var(--m-display)" : "var(--m-font)"];
        // a row's name wider than the room left for it stands clear of its boxes ("+ telescope" ran into the first one)
        if (W > H && spec.on == null && total > 0 && !/#\d+$/.test(o.id)) {
          const rows = [...this.objs.values()].filter((q) => q.type === "array" && !q.removed && q.scene === this.scene && q.c && Math.abs((this.objs.get(q.slots[0])?.home || q.c).y - p.y) < q.h / 2);
          for (const q of rows) {
            const h = this._union(q.slots.map((id) => this.objs.get(id)).filter(Boolean)); if (!h) continue;
            const half = total / 2 + 26, over = p.x < h.x0 ? h.x0 - half - p.x : p.x > h.x1 ? h.x1 + half - p.x : 0;
            if (p.x < h.x0 ? over < 0 : over > 0) { p.x += over; gsap.set(o.g, { x: p.x }); }
          }
        }
        // words placed to hang off the side of a wide frame go in the middle, or just inside when something's there
        // (the camera went over to fit them in, and the rest of the picture sat off to one side)
        if (W > H && spec.on == null && total > 0 && !/#\d+$/.test(o.id)) {
          const r = region(this.scene), half = o.w / 2, mid = r.x + W / 2;
          // (a number beside a dot stays beside it, however near the edge)
          const beside = [...this.objs.values()].some((q) => !q.removed && q.scene === this.scene && ["node", "box", "icon"].includes(q.type) && (() => { const h = this._home(q); return h && p.y > h.y0 - 40 && p.y < h.y1 + 40 && p.x + half > h.x0 - 90 && p.x - half < h.x1 + 90; })());
          if (!beside && (p.x - half < r.x || p.x + half > r.x + W)) {
            const taken = [...this.objs.values()].some((q) => { if (q === o || q.removed || !q.g || q.scene !== this.scene || ["treeref", "caption", "edge"].includes(q.type)) return false; const h = this._home(q); return h && h.x1 > mid - half - 40 && h.x0 < mid + half + 40 && h.y1 > p.y - o.h / 2 - 30 && h.y0 < p.y + o.h / 2 + 30; });
            const x = taken ? Math.min(Math.max(p.x, r.x + 40 + half), r.x + W - 40 - half) : mid;
            if (total + 80 < W) gsap.set(o.g, { x });
          }
        }
        this._halo(o, "rect");
        return [o];
      }
      case "caption": {
        // a short italic line under or beside the picture ("three colours; borders must differ"),
        // muted, with its **key words** in an accent color
        const o = this._base(spec, p);
        const size = TEXT[spec.size] || TEXT.S;
        const plain = plainOf(spec.text);
        const t = this._free(centerText(el("text", { "text-anchor": "middle", fill: colorVar(c || "muted"),
          style: `font: italic ${this._weight(500)} ${size}px var(--m-font)` }, o.inner), size));
        t.dataset.accent = spec.accent || "c2";
        this._rich(t, spec.text);
        o.words = [t];
        this._trackLabel(t, 1);
        o.w = this._textWidth(plain, size, 500, "var(--m-font)", true) + 30; o.h = size * 1.3;
        o.font = [size, 500, "var(--m-font)"];
        this._halo(o, "rect");
        return [o];
      }
      case "math": {
        const o = this._base(spec, p);
        o.c = { ...p };
        o.size = TEXT[spec.size] || TEXT.L;
        o.terms = new Map();
        this._mathLayout(o, spec.terms || [], true);
        this._halo(o, "rect");
        return [o, ...o.terms.values()];
      }
      case "array": {
        const o = this._base(spec, p);
        o.c = { ...p };
        // a value too wide for a square box ("cop3530"): the boxes widen a little (at most a quarter,
        // so the row doesn't run into what the storyboard placed beside it) and the values shrink the
        // rest of the way, so nothing spills out
        const n = (spec.values || []).length, gap = 14, high = spec.cell || 124;
        const widest = Math.max(0, ...(spec.values || []).map((v) => this._textWidth(String(v), TEXT.M)));
        const cell = Math.min(Math.round(high * 1.25), Math.max(high, Math.ceil(widest + 36)));
        const valuePx = widest + 36 > cell ? Math.max(26, Math.floor(TEXT.M * (cell - 30) / widest)) : null;
        o.w = n * cell + (n - 1) * gap; o.h = high; o.slots = []; o.vals = [];
        o.cell = cell;
        this._halo(o, "rect");
        const made = [o];
        // every box first, then every value: values travel between boxes (a swap, a shift), and one
        // drawn before the next box slid in under it and vanished
        const xs = (spec.values || []).map((v, i) => spec.x - o.w / 2 + cell / 2 + i * (cell + gap));
        const slots = (spec.values || []).map((v, i) => this.create({ type: "box", id: `${spec.id}[${i}]`, x: xs[i], y: spec.y, w: cell, h: high, label: "", color: spec.color, tag: spec.indices === false ? "" : String(i) })[0]);
        (spec.values || []).forEach((v, i) => {
          const val = this.create({ type: "text", id: `${spec.id}#${i}`, x: xs[i], y: spec.y, text: String(v), size: "M", px: valuePx })[0];
          // a value sits on its box, not on the background: no knockout outline (in the background
          // color, it drew a dark smudge around each digit that made it look off-center)
          val.words.forEach((w) => w.classList.remove("m-free"));
          o.slots.push(slots[i].id); o.vals.push(val.id);
          made.push(slots[i], val);
        });
        o.valuePx = valuePx; o.born = this._beat;
        // rows stacked close make a grid: only the bottom one keeps its index numbers (six rows of them
        // had no room between the rows, and were pushed all over the picture)
        if (spec.indices !== false) for (const q of this.objs.values()) {
          if (q === o || q.type !== "array" || q.removed || q.born !== this._beat || q.scene !== this.scene || q.slots.length !== n || Math.abs(q.c.x - p.x) > 30 || !(p.y > q.c.y) || p.y - q.c.y - (q.h + high) / 2 > 100) continue;
          q.spec.indices = false;
          for (const id of q.slots) { const b = this.objs.get(id), l = b?.tagEl && this.labels.findIndex((x) => x.content === b.tagEl); if (!b?.tagEl) continue; if (l >= 0) { this.labels[l].layer.remove(); this.labels.splice(l, 1); } b.tagEl.remove(); b.tagEl = null; }
        }
        o.inner.style.display = "none"; // the array is its slots; its own group only holds the halo
        return made;
      }
      case "tree": {
        const L = this._treeLayout(spec);
        const made = [];
        for (const n of L.nodes) made.push(...this.create({ type: "node", id: n.id, x: n.x, y: n.y, label: n.label, color: n.color || spec.color, r: spec.r }));
        for (const e of L.edges) made.push(...this.create({ type: "edge", id: `${e.from}-${e.to}`, from: e.from, to: e.to }));
        this.objs.set(spec.id, { id: spec.id, type: "treeref", spec, scene: this.scene, members: made.map((m) => m.id), g: made[0]?.g, inner: made[0]?.inner, c: this.toWorld(spec.x, spec.y) });
        return made;
      }
      case "edge": {
        const g = el("g", { class: "m-edge", "data-id": spec.id }, this.edgesLayer);
        const path = el("path", { fill: "none", stroke: colorVar(c || "muted"), "stroke-width": 5, "stroke-linecap": "round", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1, opacity: 0, "marker-end": spec.directed ? `url(#${this._marker(c || "muted")})` : null }, g);
        const o = { id: spec.id, type: "edge", spec, g, inner: g, path, from: spec.from, to: spec.to, A: this.objs.get(spec.from), B: this.objs.get(spec.to), directed: spec.directed, bend: spec.bend || 0, scene: this.scene };
        if (spec.label != null && spec.label !== "") o.label = this._free(this._label(g, spec.label, TEXT.S * 0.85, "var(--m-muted)", 700));
        if (o.label) { this._trackLabel(o.label, 2); gsap.set(o.label, { opacity: 0 }); }
        this.objs.set(spec.id, o);
        this._syncEdge(o);
        return [o];
      }
      case "arrow": {
        const a = this.toWorld(spec.x1, spec.y1), b = this.toWorld(spec.x2, spec.y2);
        if (this.stage.ok && spec.on == null && (this._tilt() > 20 || this.stage.groundAt(a.x, a.y) != null)) return this._create3d({ ...spec, type: "vector3", on: undefined, along: [b.x - a.x, b.y - a.y] }, a); // on a hill, or lying on the ground in front of us
        const g = el("g", { class: "m-edge", "data-id": spec.id }, this.edgesLayer);
        const line = (dx, dy) => { const len = Math.hypot(dx, dy) || 1, cut = Math.min(HALF_HEAD * 6, len / 2); return `M${a.x},${a.y} L${a.x + dx - (dx / len) * cut},${a.y + dy - (dy / len) * cut}`; };
        const path = el("path", { d: line(b.x - a.x, b.y - a.y), fill: "none", stroke: colorVar(c || "ink"), "stroke-width": 6, "stroke-linecap": "round", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1, opacity: 0, "marker-end": `url(#${this._marker(c || "ink")})` }, g);
        const o = { id: spec.id, type: "arrow", spec, g, inner: g, path, scene: this.scene, a, b, tail: a };
        o.draw = (dx, dy) => { path.setAttribute("d", line(dx, dy)); o.lay?.(dx, dy); }; // its tip somewhere else (aim)
        if (Math.hypot(b.x - a.x, b.y - a.y) > Math.hypot(W, H)) g.style.visibility = "hidden"; // same rule as edges
        if (spec.label) { // its name beside its middle: under a flat one, outside a rising one
          const started = [...this.objs.values()].some((q) => q.type === "arrow" && !q.removed && q.scene === this.scene && Math.hypot(q.b.x - a.x, q.b.y - a.y) < 20); // the second leg of a path: outside the corner
          const half = this._textWidth(String(spec.label), TEXT.S, 650) / 2, l = this._free(this._label(g, String(spec.label), TEXT.S, colorVar(c || "ink"), 650));
          o.lay = (dx, dy) => {
          const flat = Math.abs(dy) < Math.abs(dx) * 0.25, up = Math.abs(dx) < Math.abs(dy) * 0.25, n = Math.hypot(dx, dy) || 1;
          let nx = dy / n, ny = -dx / n; // square to it: below a flat one, above a slanted one, left of an upright one (right for a second leg)
          if (flat ? ny < 0 : up ? (nx > 0) !== started : ny > 0) { nx = -nx; ny = -ny; }
          const off = Math.abs(nx) * half + Math.abs(ny) * TEXT.S * 0.5 + (flat ? 40 : 24);
          l.setAttribute("x", a.x + dx / 2 + nx * off); l.setAttribute("y", a.y + dy / 2 + ny * off);
          o.named = { x: dx / 2 + nx * off, y: dy / 2 + ny * off, half }; // (from its tail: its name counts as part of it)
          };
          o.lay(b.x - a.x, b.y - a.y);
          l.setAttribute("opacity", 0); o.text = l; this._trackLabel(l, 2);
        }
        this.objs.set(spec.id, o);
        return [o];
      }
      case "pointer": {
        const g = el("g", { class: "m-obj m-pointer", "data-id": spec.id }, this.objLayer);
        const inner = el("g", { class: "m-inner" }, g);
        const up = spec.side !== "bottom";
        const arrow = el("path", { d: up ? "M-16,-6 L16,-6 L0,14 z" : "M-16,6 L16,6 L0,-14 z", fill: colorVar(c || "c2") }, inner);
        const t = this._free(this._label(inner, spec.label || (MARKER.test(spec.id) ? spec.id : ""), TEXT.S * 0.85, colorVar(c || "c2"), 750));
        this._trackLabel(t, 2);
        t.setAttribute("y", up ? -34 : 34);
        gsap.set(inner, { scale: 0, opacity: 0, transformOrigin: "50% 50%" });
        // its label is its text, so a morph can rename it ("index 0" becomes "i" when it turns into a loop variable)
        const o = { id: spec.id, type: "pointer", spec, g, inner, arrow, text: t, target: spec.target, T: this.objs.get(spec.target), side: spec.side, k: 1, w: 60, h: 60, scene: this.scene, made: this.objs.size, mode: up ? "top" : "bottom" };
        this.objs.set(spec.id, o);
        this._syncPointer(o);
        return [o];
      }
      case "axes": {
        // a coordinate plane: labeled axes with arrowheads, numbered ticks, a faint grid
        const o = this._base(spec, p);
        const u = o.unit = Number(spec.unit) || 90;
        const [xa, xb] = spec.x_range || [-4, 4], [ya, yb] = spec.y_range || [-3, 3];
        const nice = (v) => { const p = 10 ** Math.floor(Math.log10(v)); return [1, 2, 5, 10].map((k) => k * p).find((k) => k >= v - 1e-9); };
        const step = Number(spec.step) || (u < 60 ? nice(74 / u) : 1), g = o.inner, muted = colorVar("muted");
        const ticks = (a, b) => { const out = []; for (let t = Math.ceil(a / step) * step; t <= b + 1e-9; t += step) if (Math.abs(t) > 1e-9) out.push(+t.toFixed(6)); return out; };
        const every = (n) => (n > 10 ? 2 : 1);
        if (spec.grid !== false) {
          for (const t of ticks(xa, xb)) el("line", { x1: t * u, y1: -yb * u, x2: t * u, y2: -ya * u, stroke: muted, "stroke-width": 1.5, opacity: 0.22 }, g);
          for (const t of ticks(ya, yb)) el("line", { x1: xa * u, y1: -t * u, x2: xb * u, y2: -t * u, stroke: muted, "stroke-width": 1.5, opacity: 0.22 }, g);
        }
        el("line", { x1: xa * u, y1: 0, x2: xb * u + 27 - HALF_HEAD * 4, y2: 0, stroke: muted, "stroke-width": 4, "marker-end": `url(#${this._marker("muted")})` }, g);
        el("line", { x1: 0, y1: -ya * u, x2: 0, y2: -yb * u - 27 + HALF_HEAD * 4, stroke: muted, "stroke-width": 4, "marker-end": `url(#${this._marker("muted")})` }, g);
        const tx = ticks(xa, xb), ty = ticks(ya, yb), size = Math.round(TEXT.S * 0.84);
        tx.forEach((t, k) => {
          el("line", { x1: t * u, y1: -8, x2: t * u, y2: 8, stroke: muted, "stroke-width": 3 }, g);
          if (k % every(tx.length) === 0) { const l = this._free(this._label(g, String(t), size, muted, 600)); l.setAttribute("x", t * u); l.setAttribute("y", 34); }
        });
        ty.forEach((t, k) => {
          el("line", { x1: -8, y1: -t * u, x2: 8, y2: -t * u, stroke: muted, "stroke-width": 3 }, g);
          if (k % every(ty.length) === 0) { const l = this._free(this._label(g, String(t), size, muted, 600)); l.setAttribute("x", -30); l.setAttribute("y", -t * u); l.setAttribute("text-anchor", "end"); }
        });
        const [lx, ly] = spec.labels || ["x₁", "x₂"];
        const xl = this._free(this._label(g, lx, TEXT.S, colorVar("ink"), 700)); xl.setAttribute("x", xb * u + 62); xl.setAttribute("y", 0);
        const yl = this._free(this._label(g, ly, TEXT.S, colorVar("ink"), 700)); yl.setAttribute("x", 0); yl.setAttribute("y", -yb * u - 58);
        for (const label of g.querySelectorAll("text")) this._trackLabel(label, 2);
        // where its own axis names sit (storyboard coordinates), so a storyboard label that names the
        // same axis beside it ("x: across") can take its place (see _dedupeAxisLabels)
        o.axisNames = [[xl, String(lx), spec.x + xb * u + 62, spec.y], [yl, String(ly), spec.x, spec.y - yb * u - 58]];
        o.w = (xb - xa) * u; o.h = (yb - ya) * u;
        // its position is the origin, not its middle: the footprint (_home) comes from the ranges,
        // with room for the tick numbers and axis names
        o.span = { x0: xa * u - 50, x1: xb * u + 90, y0: -yb * u - 80, y1: -ya * u + 50 };
        return [o];
      }
      case "plot": {
        const o = this._base(spec, p);
        o.w = spec.w || 900; o.h = spec.h || 520;
        o.params = { ...(spec.params || {}) };
        o.fn = compileFn(spec.fn, o.params);
        const [x0, x1] = spec.x_range || [-5, 5], [y0, y1] = spec.y_range || [-5, 5];
        o.map = (x, y) => [(-o.w / 2) + ((x - x0) / (x1 - x0)) * o.w, (o.h / 2) - ((y - y0) / (y1 - y0)) * o.h];
        const [ax0, ay] = o.map(x0, Math.min(Math.max(0, y0), y1)), [ax1] = o.map(x1, 0);
        const [axx, ay0] = o.map(Math.min(Math.max(0, x0), x1), y0), [, ay1] = o.map(0, y1);
        if (!spec.bare) { // (on axes, it has theirs)
          el("line", { x1: ax0, y1: ay, x2: ax1, y2: ay, stroke: "var(--m-muted)", "stroke-width": 4 }, o.inner);
          el("line", { x1: axx, y1: ay0, x2: axx, y2: ay1, stroke: "var(--m-muted)", "stroke-width": 4 }, o.inner);
        }
        // past the top or bottom of the chart the curve runs on along the edge, dashed, thin, and
        // gray: drawn solid in the curve's color it read as part of the curve (n² seemed to go flat)
        o.over = el("path", { fill: "none", stroke: "var(--m-muted)", "stroke-width": 4, "stroke-dasharray": "14 12", "stroke-linecap": "round", opacity: 0.6 }, o.inner);
        o.curve = el("path", { fill: "none", stroke: colorVar(c || "c1"), "stroke-width": 7, "stroke-linecap": "round", "stroke-linejoin": "round" }, o.inner);
        this._halo(o, "rect");
        this._drawPlot(o);
        return [o];
      }
      case "code": {
        const o = this._base(spec, p);
        o.c = { ...p };
        o.lines = [];
        const size = TEXT[spec.size] || TEXT.S;
        const lines = spec.lines || [];
        o.w = Math.max(...lines.map((l) => this._textWidth(l, size, 500, "var(--m-mono)")), 200) + 60;
        o.h = lines.length * size * 1.45 + 40;
        // a panel wider than its place moves clear of what it would cover (it hid a matrix's last column)
        if (W > H) {
          const hit = [...this.objs.values()].filter((q) => q !== o && !q.removed && q.g && !q.hud && !q.three && q.scene === this.scene && ["box", "node", "text", "icon"].includes(q.type)).map((q) => this._home(q)).filter((h) => h && h.y1 > p.y - o.h / 2 && h.y0 < p.y + o.h / 2 && h.x1 > p.x - o.w / 2 - 30 && h.x0 < p.x + o.w / 2 + 30);
          const left = hit.filter((h) => (h.x0 + h.x1) / 2 < p.x), right = hit.filter((h) => (h.x0 + h.x1) / 2 >= p.x);
          const by = !hit.length || left.length && right.length ? 0 : left.length ? Math.max(...left.map((h) => h.x1)) + 50 - (p.x - o.w / 2) : Math.min(...right.map((h) => h.x0)) - 50 - (p.x + o.w / 2);
          if (by && Math.abs(by) < o.w * 0.5) { p.x += by; o.c.x = p.x; gsap.set(o.g, { x: p.x }); }
        }
        el("rect", { x: -o.w / 2, y: -o.h / 2, width: o.w, height: o.h, rx: 18, fill: "var(--m-code-bg)" }, o.inner);
        this._halo(o, "rect");
        const made = [o];
        lines.forEach((line, i) => {
          const ly = -o.h / 2 + 20 + size * 1.45 * (i + 0.5);
          const lo = this._base({ id: `${spec.id}:${i + 1}`, type: "line" }, { x: p.x, y: p.y + ly });
          lo.w = o.w - 20; lo.h = size * 1.4;
          this._halo(lo, "rect");
          const t = centerText(el("text", { x: -o.w / 2 + 30 - 0, y: 0, fill: "var(--m-code-ink)", style: `font: 500 ${size}px var(--m-mono); white-space: pre` }, lo.inner), size);
          t.textContent = line;
          t.setAttribute("x", -lo.w / 2 + 20);
          this._trackLabel(t, 0, o);
          lo.text = t;
          lo.isLine = true;
          made.push(lo);
          o.lines.push(lo.id);
        });
        return made;
      }
      default:
        return [];
    }
  }

  _textWidth(text, size, weight = 650, font = "var(--m-font)", italic = false) {
    this.measure.style.font = `${italic ? "italic " : ""}${this._weight(weight)} ${size}px ${getComputedStyle(this.svg).getPropertyValue(font.slice(4, -1)) || "sans-serif"}`;
    text = plainOf(text);
    this.measure.textContent = String(text).replace(/ /g, "\u00a0"); // (runs of spaces closed up, so a code line with two ran to its box's edge)
    return this.measure.getBoundingClientRect().width || text.length * size * 0.55;
  }

  _mathWidth(tex, size) {
    const m = texSvg(tex, size);
    if (m) return { w: m.w, h: m.h };
    this.measure.style.font = `${size}px serif`;
    if (window.katex) {
      try { window.katex.render(tex, this.measure, { throwOnError: false }); } catch { this.measure.textContent = tex; }
    } else this.measure.textContent = tex;
    const r = this.measure.getBoundingClientRect();
    return { w: r.width || tex.length * size * 0.5, h: r.height || size * 1.3 };
  }

  // Lay math terms out left to right around the equation's center. Existing terms keep their
  // element and glide to their new slot; new terms are created hidden and enter on the action.
  _mathLayout(o, terms, initial) {
    terms = spaceOps(terms);
    // no gap where a term starts with punctuation that hugs the term before it (", y = 3", ")"), or
    // where TeX itself spaces the operator between them (spaceOps)
    const gaps = terms.map((t, i) => (i === 0 || t.tight || /^\s*(?:[,;.:!)\]]|\\[})]|\\right)/.test(t.tex) ? 0 : o.size * 0.22));
    const sizes = terms.map((t) => this._mathWidth(t.tex, o.size));
    const wide = sizes.reduce((a, s) => a + s.w, 0) + gaps.reduce((a, g) => a + g, 0);
    // an equation wider than the frame is scaled down to fit (a long sum ran off both edges)
    const fit = Math.min(1, (W - 200) / Math.max(1, wide));
    sizes.forEach((s) => { s.w *= fit; }); gaps.forEach((g, i) => { gaps[i] = g * fit; });
    const total = wide * fit;
    // where the equation stands now: after a move its build-time position is still the old one (a
    // term added after it came over from another scene was laid out back there, off screen)
    const base = o.home || this.pos(o.id) || { x: 0, y: 0 };
    let cx = -total / 2;
    const plan = [];
    plan.fit = fit;
    terms.forEach((t, i) => {
      const tid = `${o.id}.${t.id}`;
      cx += gaps[i];
      const dx = cx + sizes[i].w / 2;
      const x = base.x + dx, y = base.y;
      cx += sizes[i].w;
      let term = this.objs.get(tid);
      if (term && term.removed) term = null;
      const fresh = !term;
      if (!fresh && term.tex !== t.tex) plan.retex = (plan.retex || []).concat([{ term, tex: t.tex, color: t.color, size: sizes[i] }]);
      if (fresh) {
        term = this._base({ id: tid, type: "term" }, { x, y });
        gsap.set(term.g, { scale: fit }); // the whole equation shrinks together to fit the frame
        term.fit = fit;
        term.tex = t.tex;
        term.w = sizes[i].w; term.h = sizes[i].h;
        const m = texSvg(t.tex, o.size);
        if (m) {
          term.svg = m.svg;
          m.svg.style.color = colorVar(t.color || "ink");
          term.inner.append(m.svg);
          this._trackLabel(term.inner, 1, o);
          term.size = o.size;
          this._halo(term, "rect");
          term.inner.parentNode.append(term.halo);
          o.terms.set(tid, term);
          plan.push({ term, x, y, fresh, fx: () => (this.pos(o.id)?.x ?? x - dx) + dx, fy: () => this.pos(o.id)?.y ?? y });
          return;
        }
        const fo = el("foreignObject", { x: -sizes[i].w / 2 - 10, y: -sizes[i].h / 2 - 6, width: sizes[i].w + 20, height: sizes[i].h + 12 }, term.inner);
        const div = document.createElement("div");
        div.className = "m-math";
        div.style.cssText = `font-size:${o.size}px; color:${colorVar(t.color || "ink")}; text-align:center; line-height:${sizes[i].h + 12}px`;
        if (window.katex) { try { window.katex.render(t.tex, div, { throwOnError: false }); } catch { div.textContent = t.tex; } }
        else div.textContent = t.tex;
        fo.append(div);
        this._trackLabel(term.inner, 1, o);
        term.w = sizes[i].w; term.h = sizes[i].h;
        term.tex = t.tex; term.fo = fo; term.div = div;
        this._halo(term, "rect");
        term.inner.parentNode.append(term.halo);
        o.terms.set(tid, term);
      }
      plan.push({ term, x, y, fresh, fx: () => (this.pos(o.id)?.x ?? x - dx) + dx, fy: () => this.pos(o.id)?.y ?? y });
    });
    o.w = total + 40; o.h = Math.max(...sizes.map((s) => s.h), o.size) + 20;
    return plan;
  }

  _drawPlot(o) {
    const [x0, x1] = o.spec.x_range || [-5, 5], [y0, y1] = o.spec.y_range || [-5, 5];
    let d = "", over = "", pen = false, offPen = false, last = null;
    const pt = (px, py) => `${px.toFixed(1)},${py.toFixed(1)}`;
    for (let i = 0; i <= 240; i++) {
      const x = x0 + ((x1 - x0) * i) / 240, y = o.fn(x, o.params);
      if (!Number.isFinite(y) || y < y0 - (y1 - y0) || y > y1 + (y1 - y0)) { pen = offPen = false; last = null; continue; }
      const out = y > y1 || y < y0;
      const [px, py] = o.map(x, Math.max(y0, Math.min(y1, y)));
      if (out) {
        if (pen) d += `L${pt(px, py)}`; // the curve reaches the edge, and the dashes take over from there
        over += `${offPen ? "L" : "M"}${pt(px, py)}`;
        pen = false; offPen = true;
      } else {
        if (offPen && last) d += `M${pt(...last)}`; // back on the chart: the curve picks up at the edge
        if (offPen) over += `L${pt(px, py)}`;
        d += `${pen || (offPen && last) ? "L" : "M"}${pt(px, py)}`;
        pen = true; offPen = false;
      }
      last = [px, py];
    }
    o.curve.setAttribute("d", d);
    o.over?.setAttribute("d", over);
  }

  _treeLayout(spec) {
    const nodes = [], edges = [];
    let leaf = 0, depthMax = 0;
    const walk = (n, depth, parent) => {
      if (!n) return null;
      const node = { id: String(n.id ?? n.label), label: String(n.label ?? n.id), depth, color: n.color };
      nodes.push(node);
      depthMax = Math.max(depthMax, depth);
      if (parent) edges.push({ from: parent.id, to: node.id });
      const kids = (n.children || []).filter(Boolean);
      if (!kids.length) node.lx = leaf++;
      else {
        const placed = kids.map((k) => walk(k, depth + 1, node));
        node.lx = placed.reduce((a, m) => a + m.lx, 0) / placed.length;
      }
      return node;
    };
    walk(spec.root, 0, null);
    const w = spec.w || 1200, h = spec.h || 640;
    for (const n of nodes) {
      n.x = (spec.x ?? W / 2) + (leaf <= 1 ? 0 : (n.lx / (leaf - 1) - 0.5) * w);
      n.y = (spec.y ?? H / 2) + (depthMax === 0 ? 0 : (n.depth / depthMax - 0.5) * h);
    }
    return { nodes, edges };
  }

  // ------------------------------------------------------------ tweens

  _enter(tl, objs, t, big = false) {
    objs = objs.filter((o) => o && o.type !== "treeref");
    // an array builds box by box and a tree node by node, slow enough that each is its own step (and
    // its own click); a box's value lands with its box; everything else lands in a quick stagger
    const nodes = objs.filter((o) => o.type === "node").length;
    const listed = listOf(objs);
    const blocks = objs.filter((o) => o.type === "block").length, wave = blocks > 9 ? 0.6 / blocks : 0; // a crowd of blocks lands as one quick wave, however many: the voice waits for the last one
    let next = t;
    for (const o of objs) {
      const value = /^(.*)#(\d+)$/.exec(o.id);
      const stepped = /\[\d+\]$/.test(o.id) || (o.type === "node" && nodes >= 3) || listed.has(o);
      const at = value ? (this.objs.get(`${value[1]}[${value[2]}]`)?.enterAt ?? next) : next;
      o.enterAt = at;
      if (!value) next = at + (stepped ? STEP : STAGGER);
      if (o.three) { const after = this._enter3d(tl, o, at, objs); next = wave && o.type === "block" ? at + wave : Math.max(next, after); continue; }
      if (wave && o.type === "row3") { next = at; continue; } // (the row itself draws nothing)
      if (o.type === "counter") { this._enterCounter(tl, o, at); continue; }
      if (o.type === "edge" || o.type === "arrow") {
        // the arrowhead is a marker, which the dash doesn't hide: the path stays invisible until it draws
        tl.fromTo(o.path, { opacity: 0 }, { opacity: 1, duration: FR, immediateRender: false }, at + STAGGER);
        tl.fromTo(o.path, { attr: { "stroke-dashoffset": 1 } }, { attr: { "stroke-dashoffset": 0 }, duration: DUR.standard, ease: "power2.out", immediateRender: false }, at + STAGGER);
        if (o.type === "arrow" && o.text) tl.fromTo(o.text, { opacity: 0 }, { opacity: 1, duration: DUR.small, immediateRender: false }, at + DUR.standard * 0.6);
        if (o.label) tl.fromTo(o.label, { opacity: 0 }, { opacity: 1, duration: DUR.small, immediateRender: false }, at + DUR.standard * 0.6);
      } else if (o.type === "icon") {
        // drawn, not popped: the lines trace themselves on as it settles, then it does what it is
        const d = big ? DUR.big : DUR.standard * 1.4;
        tl.fromTo(o.inner, { scale: 0.92, opacity: 1 }, { scale: 1, opacity: 1, duration: d, ease: EASE.enter, immediateRender: false }, at);
        if (o.text) tl.fromTo(o.text, { opacity: 0, y: 18 }, { opacity: 1, y: 0, duration: DUR.standard, ease: EASE.enter, immediateRender: false }, at + d * 0.5);
        this._traceIcon(tl, o, at, d);
        o.enterEnd = at + d; o.enterTl = tl;
      } else if (o.type === "caption") { // eases up into place, unhurried
        tl.fromTo(o.inner, { opacity: 0, y: 18, scale: 1 }, { opacity: 1, y: 0, scale: 1, duration: DUR.big, ease: EASE.enter, immediateRender: false }, at);
      } else if (o.words?.length > 1 || o.type === "title") {
        tl.set(o.inner, { opacity: 1, scale: 1 }, at);
        o.words.forEach((w, i) => tl.fromTo(w, { opacity: 0, y: 44, transformOrigin: "50% 50%" },
          { opacity: 1, y: 0, duration: big ? DUR.big * 0.8 : DUR.standard, ease: EASE.enter, immediateRender: false }, at + i * STAGGER * 1.4));
        o.enterEnd = at + (o.words.length - 1) * STAGGER * 1.4 + (big ? DUR.big * 0.8 : DUR.standard); o.enterTl = tl;
      } else if (o.shape && !o.dot && (o.type === "box" || o.type === "node")) {
        // traced, then filled: the outline draws itself around, the fill washes in behind it and the
        // label settles last, so the eye follows the shape being made rather than a pop
        const d = big ? DUR.big : DUR.standard;
        const rest = [...o.inner.children].filter((x) => x !== o.shape);
        tl.fromTo(o.inner, { scale: 0.94, opacity: 1 }, { scale: 1, opacity: 1, duration: d, ease: EASE.enter, immediateRender: false }, at);
        tl.set(o.shape, { attr: { "stroke-dasharray": 1, "fill-opacity": 0 } }, at);
        rest.forEach((x) => { const was = Number(gsap.getProperty(x, "opacity")) || 1; tl.set(x, { opacity: 0 }, at);
          tl.to(x, { opacity: was, duration: DUR.small, ease: "power1.out" }, at + d * 0.55); });
        tl.fromTo(o.shape, { attr: { "stroke-dashoffset": 1 } }, { attr: { "stroke-dashoffset": 0 }, duration: d * 0.8, ease: "power2.inOut", immediateRender: false }, at);
        tl.fromTo(o.shape, { attr: { "fill-opacity": 0 } }, { attr: { "fill-opacity": 1 }, duration: d * 0.6, ease: "power1.out", immediateRender: false }, at + d * 0.45);
        tl.set(o.shape, { attr: { "stroke-dasharray": "none" } }, at + d * 0.8); // solid again: later strokes and highlights aren't dashed
        o.enterEnd = at + d; o.enterTl = tl;
      } else {
        tl.fromTo(o.inner, { scale: 0.6, opacity: 0 }, { scale: 1, opacity: 1, duration: big ? DUR.big * 0.7 : DUR.standard, ease: EASE.enter, immediateRender: false }, at);
        if (o.dot && o.spec?.on != null) this._ripple(tl, o, at);
        o.enterEnd = at + (big ? DUR.big * 0.7 : DUR.standard); o.enterTl = tl;
      }
    }
    return next + DUR.standard;
  }

  // A plotted point lands with one ring spreading out from it and fading, so the eye finds it on the
  // graph the moment the narration names it (a dot just fading in was easy to miss).
  _ripple(tl, o, t) {
    const ring = el("circle", { r: o.r, fill: "none", stroke: o.shape.getAttribute("fill"), "stroke-width": 4, opacity: 0 }, this.fxLayer);
    tl.call(() => { const p = this.pos(o.id); if (p) ring.setAttribute("transform", `translate(${p.x},${p.y})`); }, null, t);
    tl.set(ring, { opacity: 0.7 }, t);
    tl.fromTo(ring, { attr: { r: o.r } }, { attr: { r: o.r * 3.2 }, duration: 0.6, ease: "power2.out", immediateRender: false }, t);
    tl.to(ring, { opacity: 0, duration: 0.6, ease: "power1.in" }, t);
    o.marks = [...(o.marks || []), ring];
  }

  // Travel along an arc and land (a spring for swaps). The start is read when the tween starts.
  // x, y may be functions: they're read when the move starts, so targets that depend on where
  // things are at that moment (an equation's current spot) stay correct when a whole stretch
  // is built ahead of playback.
  _arcMove(tl, o, x0, y0, t, dur, lift = 0.22, ease = EASE.move) {
    const st = { k: 0 };
    let from = null, x = 0, y = 0;
    const begin = () => {
      from = { x: gsap.getProperty(o.g, "x"), y: gsap.getProperty(o.g, "y") };
      x = typeof x0 === "function" ? x0() : x0; y = typeof y0 === "function" ? y0() : y0;
    };
    tl.fromTo(st, { k: 0 }, {
      k: 1, duration: dur, ease, immediateRender: false,
      onStart: begin,
      onUpdate: () => {
        if (!from) begin();
        const k = st.k, dx = x - from.x, dy = y - from.y, len = Math.hypot(dx, dy);
        const cx = (from.x + x) / 2 + (-dy / (len || 1)) * len * lift, cy = (from.y + y) / 2 + (dx / (len || 1)) * len * lift - len * 0.05;
        const u = 1 - k;
        gsap.set(o.g, { x: u * u * from.x + 2 * u * k * cx + k * k * x, y: u * u * from.y + 2 * u * k * cy + k * k * y });
      },
    }, t);
    return t + dur;
  }

  // One thing becoming another (an exit and an add on the same word): the new one starts where the
  // old one is, at its size, and travels and grows into its own place while the old one travels
  // with it and dissolves, a single transform rather than a leaving and an arrival. Returns when
  // it's done.
  _grow(tl, from, to, t) {
    if (!from || !to) return 0;
    const d = DUR.standard * 1.4;
    const size = (o) => [o.w || (o.r ? o.r * 2 : 120), o.h || (o.r ? o.r * 2 : 80)];
    const [fw, fh] = size(from), [tw, th] = size(to);
    const k = Math.max(0.35, Math.min(2.5, Math.min(fw / tw, fh / th))); // the old one's size, as a scale of the new
    // where each is, read as the change starts (the timeline is built ahead of playback)
    const gap = () => { const a = this.pos(from.id) || { x: 0, y: 0 }, b = this.pos(to.id) || a; return { x: a.x - b.x, y: a.y - b.y }; };
    let off = { x: 0, y: 0 };
    this._cutShort(tl, from.inner, t);
    tl.call(() => { off = gap(); }, null, t);
    tl.fromTo(to.inner, { opacity: 0, scale: k, x: () => off.x, y: () => off.y, transformOrigin: "50% 50%" },
      { opacity: 1, scale: 1, x: 0, y: 0, duration: d, ease: EASE.move, immediateRender: false }, t);
    tl.to(from.inner, { opacity: 0, scale: 1 / k, x: () => -off.x, y: () => -off.y, transformOrigin: "50% 50%", duration: d * 0.75, ease: EASE.move }, t);
    if (from.marks?.length) tl.to(from.marks, { opacity: 0, duration: 8 * FR, ease: "power1.in" }, t);
    to.enterAt = t; to.enterEnd = t + d; to.enterTl = tl;
    return t + d;
  }

  // A label turning into new text flips like a split-flap display: the old text folds shut (squashed
  // flat as it rolls away) and the new text snaps open in its place, rolling up for a value that
  // rises and down for one that falls (dir 1 / -1). Nothing fades: the change reads as a mechanism
  // turning over, not one thing dissolving into another. (The old text is a copy laid over it.)
  _squashLabel(tl, textEl, text, t, dir = 1) {
    if (!textEl) return;
    const before = textEl.__said ?? textEl.textContent; // what it reads just before this change
    textEl.__said = text;
    const ghost = textEl.cloneNode(false);
    textEl.parentNode.insertBefore(ghost, textEl);
    this._rich(ghost, before);
    ghost.classList.add("m-ghost");
    gsap.set(ghost, { opacity: 0 });
    const lift = (Number(textEl.getAttribute("font-size")) || TEXT.M) * 0.42;
    tl.set(ghost, { opacity: 1, y: 0, scaleY: 1, transformOrigin: "50% 50%" }, t);
    tl.to(ghost, { scaleY: 0, y: -dir * lift, duration: FLIP.fold, ease: "power2.in" }, t);
    tl.set(ghost, { opacity: 0 }, t + FLIP.fold);
    tl.set(textEl, { scaleY: 0, transformOrigin: "50% 50%" }, t);
    tl.call(() => this._rich(textEl, text), null, t + FLIP.fold * 0.8);
    tl.fromTo(textEl, { opacity: 1, scaleY: 0, y: dir * lift, transformOrigin: "50% 50%" },
      { opacity: 1, scaleY: 1, y: 0, duration: FLIP.open, ease: EASE.flip, immediateRender: false }, t + FLIP.fold * 0.8);
  }

  // A text or title turning into new text keeps the words the two share: those slide to their new
  // places, the words that go dissolve, and the new ones rise in, so "compare every pair" becomes
  // "compare only neighbors" with "compare" never leaving (the way an equation's terms carry over).
  _morphWords(tl, o, text, t) {
    const [size, weight, font] = o.font;
    const marked = text.split(KEY).filter(Boolean).flatMap((p) => {
      const key = /^\*\*[^*]+\*\*$/.test(p);
      return (key ? p.slice(2, -2) : p).split(/\s+/).filter(Boolean).map((w) => ({ w, key }));
    });
    const widths = marked.map((m) => this._textWidth(m.w, size, weight, font));
    const space = size * 0.3, total = widths.reduce((x, y) => x + y, 0) + space * Math.max(0, marked.length - 1);
    let cursor = 0;
    const xs = widths.map((w) => { const x = -total / 2 + cursor + w / 2; cursor += w + space; return x; });
    // the longest run of words the two texts share, in order (a word-level diff)
    const old = o.words.map((w) => norm(w.__said ?? w.textContent)), now = marked.map((m) => norm(m.w));
    const L = old.map(() => new Array(now.length + 1).fill(0)).concat([new Array(now.length + 1).fill(0)]);
    for (let i = old.length - 1; i >= 0; i--) for (let j = now.length - 1; j >= 0; j--)
      L[i][j] = old[i] && old[i] === now[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    const keep = new Map(); // new index -> old element
    for (let i = 0, j = 0; i < old.length && j < now.length;) {
      if (old[i] && old[i] === now[j]) { keep.set(j, o.words[i]); i++; j++; }
      else if (L[i + 1][j] >= L[i][j + 1]) i++; else j++;
    }
    const kept = new Set(keep.values());
    const d = DUR.standard * 1.2;
    for (const w of o.words) if (!kept.has(w)) { // a word that goes folds shut, like a flap turning over
      tl.to(w, { scaleY: 0, y: -18, transformOrigin: "50% 50%", duration: FLIP.fold, ease: "power2.in" }, t);
      tl.set(w, { display: "none" }, t + FLIP.fold);
    }
    const group = o.words[0].parentNode, words = [];
    marked.forEach((m, j) => {
      const fill = colorVar(m.key ? o.spec?.accent || "c2" : o.spec?.color || "ink");
      let w = keep.get(j);
      if (w) {
        tl.to(w, { attr: { x: xs[j] }, duration: d, ease: EASE.move }, t);
        if ((w.__said ?? w.textContent) !== m.w) { const el = w; tl.call(() => this._rich(el, m.w), null, t + FLIP.fold); } // "n" is "n)" in "O(log n)"
        if (w.getAttribute("fill") !== fill) tl.to(w, { attr: { fill }, duration: d * 0.6 }, t);
      } else {
        w = this._free(this._label(group, m.w, size, fill, weight, font));
        w.setAttribute("x", xs[j]);
        gsap.set(w, { opacity: 0 });
        tl.fromTo(w, { opacity: 1, scaleY: 0, y: 18, transformOrigin: "50% 50%" }, { opacity: 1, scaleY: 1, y: 0, duration: FLIP.open, ease: EASE.flip, immediateRender: false }, t + d * 0.3);
      }
      w.__said = m.w;
      words.push(w);
    });
    o.words = words;
    // longer than it was, beside a circle or a box: it grows away from it ("waits 0" becoming "waits for none" ran back over the 0)
    const p = o.home || this.pos(o.id), more = (total + 30 - o.w) / 2;
    if (more > 4 && p && !o.hud && o.type === "text") {
      const by = [...this.objs.values()].filter((q) => ["node", "box", "icon"].includes(q.type) && !q.removed && q.scene === this.scene).map((q) => this._home(q)).filter((h) => h && h.y1 > p.y - o.h / 3 && h.y0 < p.y + o.h / 3);
      const left = by.some((h) => h.x1 < p.x - o.w / 2 + 24 && h.x1 > p.x - o.w / 2 - more - 10), right = by.some((h) => h.x0 > p.x + o.w / 2 - 24 && h.x0 < p.x + o.w / 2 + more + 10);
      if (left !== right) { const dx = left ? more : -more; o.home = { x: p.x + dx, y: p.y }; tl.to(o.g, { x: `+=${dx}`, duration: d, ease: EASE.move }, t); }
    }
    o.w = total + 30;
  }

  _pulse(tl, o, t, k = 1.1) {
    if (o.enterTl === tl) t = Math.max(t, o.enterEnd ?? 0); // once it has landed: begun while it was still at no size, it left the box hanging off its row for good
    tl.to(o.inner, { scale: k, duration: 6 * FR, ease: "power2.out", transformOrigin: "50% 50%" }, t);
    tl.to(o.inner, { scale: 1, duration: 14 * FR, ease: "power2.out" }, t + 6 * FR);
  }

  // A composite object's parts and center (build-time bookkeeping for group moves).
  _group(id) {
    const o = this.objs.get(id);
    if (!o || o.removed) return null;
    const live = (ids) => ids.map((m) => this.objs.get(m)).filter((m) => m && !m.removed && m.type !== "edge");
    if (o.type === "treeref") return {
      parts: live(o.members), c: o.c,
      set: (x, y, lx, ly) => { o.c = { x, y }; o.spec = { ...o.spec, x: lx, y: ly }; },
    };
    if (o.type === "row3") return { parts: [o, ...live(o.slots)], c: o.c, set: (x, y) => { o.c = { x, y }; } };
    if (o.type === "array") return { parts: [o, ...live(o.slots), ...live(o.vals)], c: o.c, set: (x, y) => { o.c = { x, y }; } };
    if (o.type === "math") return { parts: [o, ...o.terms.values()], c: o.c, set: (x, y) => { o.c = { x, y }; } };
    if (o.type === "code") return { parts: [o, ...live(o.lines || [])], c: o.c, set: (x, y) => { o.c = { x, y }; } };
    return null;
  }

  _resolve(id) {
    const direct = this.objs.get(id);
    if (direct && !direct.removed) return [direct];
    const o = this.objs.get(String(id).split(/[[#:.]/)[0]);
    if (o?.type === "treeref") return o.members.map((m) => this.objs.get(m)).filter((m) => m && !m.removed);
    return [];
  }

  // Dim everything in view except the targets (~30%), ring the targets.
  _focus(tl, ids, t) {
    this.focusIds = [...(ids || [])]; // what the storyboard last singled out (a pointer moving on lets go of it)
    const targets = new Set(), quiet = new Set(); // quiet: lit but no pulse or glow of their own
    const glowing = new Set(); // quiet but glowing: an equation glows in its terms' shapes (its own group is empty)
    for (const id of ids || []) for (const o of this._resolve(id)) {
      targets.add(o);
      if (o.type === "row3") o.slots.forEach((s) => targets.add(this.objs.get(s)));
      if (o.type === "array") o.slots.concat(o.vals).forEach((s) => targets.add(this.objs.get(s)));
      if (o.type === "math") { quiet.add(o); o.terms.forEach((m) => { targets.add(m); quiet.add(m); glowing.add(m); }); }
      if (o.type === "edge") { targets.add(this.objs.get(o.from)); targets.add(this.objs.get(o.to)); }
    }
    // a focused code line keeps its block's dark ground at full strength, or its text loses contrast
    for (const o of [...targets]) if (o?.isLine) { const block = this.objs.get(o.id.replace(/:\d+$/, "")); if (block) { targets.add(block); quiet.add(block); } }
    // array slots light up their value too, and the other way round
    for (const o of [...targets]) {
      const m = /^(.*)\[(\d+)\]$/.exec(o?.id || "");
      if (m) { const arr = this.objs.get(m[1]); const v = arr?.vals?.[Number(m[2])]; if (v) targets.add(this.objs.get(v)); }
    }
    for (const o of this.objs.values()) {
      if (!o.g || o.type === "treeref" || o.type === "array" || o.type === "row3" || o.removed) continue;
      // the caption is the words on screen for what's being said: never dimmed, or the viewer
      // loses it for as long as something else is in focus
      if (o.type === "caption") { tl.to(o.g, { opacity: 1, duration: 9 * FR, ease: "power2.out" }, t); continue; }
      const on = targets.has(o);
      if (o.aside && !on) continue; // faded out for a low shot (see _setAside)
      const edgeOn = (o.type === "edge") && targets.has(this.objs.get(o.from)) && targets.has(this.objs.get(o.to));
      tl.to(o.g, { opacity: !targets.size || on || edgeOn ? 1 : this.dim, duration: 9 * FR, ease: "power2.out" }, t);
      // a text's glow is a blurred copy of its letters: at full strength it smeared small type
      if (o.halo) this._glowTo(tl, o, on && (!quiet.has(o) || glowing.has(o)) ? (o.words ? GLOW * 0.4 : o.type === "axes" || o.type === "plot" ? GLOW * 0.35 : GLOW) : 0, t);
      if (o.type === "edge") tl.to(o.path, { attr: { "stroke-width": edgeOn ? 8 : 5 }, duration: 9 * FR }, t);
    }
    let k = 0;
    for (const o of targets) if (o?.inner && o.type !== "edge" && o.type !== "array" && !quiet.has(o) && k < 8) this._pulse(tl, o, t + STAGGER * k++, 1.08);
    this.focused = targets;
    return t + 20 * FR;
  }

  _camTo(tl, x, y, s, t, dur = DUR.big, ease = EASE.cam) {
    // function values are evaluated when the move starts (GSAP's lazy init)
    tl.to(this.cam, { x, y, s, duration: dur, ease, onUpdate: () => this.applyCam() }, t);
    return t + dur;
  }

  _bbox(ids) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    for (const id of ids) for (const o of this._resolve(id)) {
      if (o.type === "arrow") { // drawn in world coordinates: frame its two ends, not its group's origin
        const dx = gsap.getProperty(o.g, "x") || 0, dy = gsap.getProperty(o.g, "y") || 0;
        for (const q of [o.a, o.b]) { x0 = Math.min(x0, q.x + dx - 40); x1 = Math.max(x1, q.x + dx + 40); y0 = Math.min(y0, q.y + dy - 40); y1 = Math.max(y1, q.y + dy + 40); }
        continue;
      }
      const p = this._burstAt(o);
      if (!p) continue;
      const w = (o.w || o.r * 2 || 120) / 2, h = (o.h || o.r * 2 || 120) / 2;
      x0 = Math.min(x0, p.x - w); x1 = Math.max(x1, p.x + w); y0 = Math.min(y0, p.y - h); y1 = Math.max(y1, p.y + h);
    }
    return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null;
  }

  // Where the ripple lands. Arrows and edges draw in world coordinates inside an untranslated
  // group, so their group's position is the world origin (the first scene's top-left corner),
  // not the line: an arrow ripples at its tip, an edge at its midpoint.
  _burstAt(o) {
    if (o.type === "arrow") {
      const dx = gsap.getProperty(o.g, "x") || 0, dy = gsap.getProperty(o.g, "y") || 0;
      return { x: o.b.x + dx, y: o.b.y + dy };
    }
    if (o.type === "edge") {
      const a = this.pos(o.from), b = this.pos(o.to);
      return a && b ? { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } : null;
    }
    return this.pos(o.id);
  }

  // The payoff's accent mark, one pen stroke in the accent color drawn in, held, and faded, shaped to
  // what it marks: words (text, titles, equations, a term) are underlined; a line (an arrow, an
  // edge) is traced along its own length; a shape (a node, a box, an array or one of its slots) has
  // its outline traced around it. An underline only reads under words: under a circle it sat on the
  // ring, under an array it ran into the index numbers, and under a diagonal arrow it floated off
  // on its own.
  _mark(tl, o, c, t) {
    const n = this.fxLayer.childElementCount;
    this._markOf(tl, o, c, t);
    o.marks = [...(o.marks || []), ...[...this.fxLayer.children].slice(n)]; // so it can leave with its object (_exit)
  }

  _markOf(tl, o, c, t) {
    if (o.type === "arrow" || o.type === "edge") return this._traceLine(tl, o, c, t);
    if (o.type === "node" || o.type === "box" || o.type === "array") return this._traceShape(tl, o, c, t);
    return this._underline(tl, o, c, t);
  }

  // A stroke drawn in over and fading from `mark` (already in the effects layer), like the underline.
  // It writes on with a pen's ease (quick off the mark, settling into the end), holds, then lifts
  // off the way it was drawn, its tail following its head, as it fades.
  // The opacity is its own keyframe, not riding in the draw's from-values: GSAP leaves a property
  // that's only in the from-values behind on a seek backward, so after a scrub back the stroke drew
  // in fully transparent.
  _stroke(tl, mark, t) {
    tl.set(mark, { opacity: 0.95 }, t);
    tl.fromTo(mark, { attr: { "stroke-dashoffset": 1 } }, { attr: { "stroke-dashoffset": 0 }, duration: 0.55, ease: "power3.out", immediateRender: false }, t);
    // lifting off: the dash slides on past the end (2 -> 1 is the same as 0 -> -1, one dash-and-gap
    // later, but kept positive: a negative offset is where browsers disagree)
    tl.fromTo(mark, { attr: { "stroke-dashoffset": 2 } }, { attr: { "stroke-dashoffset": 1 }, duration: 0.6, ease: "power2.inOut", immediateRender: false }, t + 1.8);
    tl.to(mark, { opacity: 0, duration: 0.6, ease: "power1.in" }, t + 1.8);
  }

  _traceLine(tl, o, c, t) {
    const mark = el("path", { fill: "none", stroke: real(colorVar(c)), "stroke-width": 11, "stroke-linecap": "round", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1, opacity: 0 }, this.fxLayer);
    const along = o.type === "arrow" && o.g; // it goes where the arrow goes: one highlighted as it moved left its trace behind, across its own name
    if (along) o.path.after(mark);
    tl.call(() => { // read the line where it stands now (an edge follows its nodes, an arrow may have moved)
      mark.setAttribute("d", o.path.getAttribute("d") || "");
      if (along) return;
      const dx = gsap.getProperty(o.g, "x") || 0, dy = gsap.getProperty(o.g, "y") || 0;
      mark.setAttribute("transform", `translate(${dx},${dy})`);
    }, null, t);
    this._stroke(tl, mark, t);
  }

  _traceShape(tl, o, c, t) {
    const pad = o.type === "array" ? 14 : o.id.includes("[") ? 5 : 10; // an array slot has neighbors close by
    const mark = o.type === "node"
      ? el("circle", { r: o.r + pad })
      : el("rect", { x: -o.w / 2 - pad, y: -o.h / 2 - pad, width: o.w + 2 * pad, height: o.h + 2 * pad, rx: 18 + pad });
    for (const [k, v] of Object.entries({ fill: "none", stroke: real(colorVar(c)), "stroke-width": o.dot ? 4 : 6, pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1, opacity: 0 })) mark.setAttribute(k, v);
    this.fxLayer.appendChild(mark);
    tl.call(() => {
      const p = this.pos(o.id);
      if (!p) return;
      // a circle's trace starts at the top and runs clockwise, like a pen ringing it
      mark.setAttribute("transform", `translate(${p.x},${p.y})` + (o.type === "node" ? " rotate(-90)" : ""));
    }, null, t);
    this._stroke(tl, mark, t);
  }

  // Where an object's ink actually is, in the effects layer's coordinates: measured from what the
  // browser drew, not from the object's nominal size (that was a guess for text and equation terms,
  // so an underline could sit off to one side of the words). An equation is the union of its terms.
  _drawnBox(o) {
    const parts = o.type === "math" ? [...o.terms.values()].filter((m) => !m.removed) : [o];
    const into = this.fxLayer.getScreenCTM?.();
    if (!into) return null;
    const inv = into.inverse();
    let b = null;
    for (const m of parts) {
      const n = m.text || m.inner || m.g;
      let r;
      try { r = n.getBBox(); } catch { continue; }
      if (!r.width) continue;
      const M = inv.multiply(n.getScreenCTM());
      for (const [x, y] of [[r.x, r.y], [r.x + r.width, r.y], [r.x, r.y + r.height], [r.x + r.width, r.y + r.height]]) {
        const q = new DOMPoint(x, y).matrixTransform(M);
        b = b ? { x0: Math.min(b.x0, q.x), x1: Math.max(b.x1, q.x), y0: Math.min(b.y0, q.y), y1: Math.max(b.y1, q.y) } : { x0: q.x, x1: q.x, y0: q.y, y1: q.y };
      }
    }
    return b;
  }

  // An accent underline drawn in under an object (read where it stands when it draws), held, faded.
  _underline(tl, o, c, t) {
    // a round-capped stroke drawn on like a pen (stretching a rounded bar from nothing squashed its
    // ends while it grew, and read as a jitter)
    const bar = el("line", { stroke: real(colorVar(c)), "stroke-width": 7, "stroke-linecap": "round", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1, opacity: 0 }, o.hud ? this.overlay : this.fxLayer);
    if (o.hud) (o.marks ||= []).push(bar); // (words up on the screen: drawn on the ground, it lay at a slant somewhere under them)
    tl.call(() => {
      // measured at rest: the payoff's lift is under way when this runs (and at another point of it
      // on a seek back), so the bar came out a few percent too wide, and in a new place every time
      const s = gsap.getProperty(o.inner, "scale");
      gsap.set(o.inner, { scale: 1 });
      let box = this._drawnBox(o) || this._bbox([o.id]);
      if (o.hud) { const x = Number(gsap.getProperty(o.g, "x")) || 0, y = Number(gsap.getProperty(o.g, "y")) || 0, w = o.w - 30, h = o.words && o.font ? o.font[0] * 0.9 : o.h; box = { x0: x - w / 2, x1: x + w / 2, y0: y - h / 2, y1: y + h / 2 }; }
      gsap.set(o.inner, { scale: s });
      if (!box) return;
      const w = Math.max(48, box.x1 - box.x0 - 12);
      const gap = o.type === "line" ? 4 : 9.5; // a code line has the next one close below
      const x = (box.x0 + box.x1) / 2, y = box.y1 + gap;
      for (const [k, v] of Object.entries({ x1: x - w / 2 + 3.5, x2: x + w / 2 - 3.5, y1: y, y2: y })) bar.setAttribute(k, v);
    }, null, t);
    this._stroke(tl, bar, t);
  }


  // ------------------------------------------------------------ staging

  // An object's storyboard footprint, as a box in world coordinates. A staged object's own position
  // may or may not include its offset yet (that depends on how far the timeline has played), so it
  // goes by the spot recorded when it was staged.
  // How much smaller a word is set so it fits beside the ones on its line: "under 5", "5 to 7" and "over 7"
  // under three boxes were too wide together, and the middle one was pushed onto its box. All of a line
  // get the same answer, whichever came first.
  _besideWords(spec) {
    if (spec.on != null || spec.type !== "text" || !spec.text) return 1;
    const live = new Map(), lines = [];
    for (const a of (this.video?.scenes?.[this.scene]?.beats || []).flatMap((b) => b.actions || [])) {
      if (a.do === "exit" || a.do === "move" || a.do === "morph") live.delete(a.id);
      if (a.do === "add") for (const o of a.objs || [a.obj]) if (o?.type === "text" && o.on == null && o.text && !o.px) {
        live.set(o.id, o);
        const line = [...live.values()].filter((q) => Math.abs(q.y - o.y) < 40 && q.size === o.size);
        if (line.length > 1) lines.push(line);
      }
    }
    const px = TEXT[spec.size] || TEXT.M, wide = (o) => this._textWidth(plainOf(o.text), px), fit = (line) => {
      const row = [...line].sort((p, q) => p.x - q.x);
      return Math.min(1, ...row.slice(1).map((q, i) => (q.x - row[i].x - 44) / ((wide(q) + wide(row[i])) / 2)));
    };
    const k = Math.min(1, ...lines.filter((line) => line.some((o) => o.id === spec.id && o.text === spec.text)).map(fit));
    return k >= 0.6 ? k : 1; // (further off than that, they weren't meant to stand side by side)
  }

  _home(o) {
    if (o.type === "arrow") { // (with its name: "height h" beside a tall one was cut off by a short's edge)
      const xs = [o.a.x, o.b.x], ys = [o.a.y, o.b.y], n = o.named;
      if (n) { xs.push(o.a.x + n.x - n.half, o.a.x + n.x + n.half); ys.push(o.a.y + n.y - TEXT.S * 0.6, o.a.y + n.y + TEXT.S * 0.6); }
      return { x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys) };
    }
    const p = o.home || this.pos(o.id);
    if (!p) return null;
    if (o.span) return { x0: p.x + o.span.x0, x1: p.x + o.span.x1, y0: p.y + o.span.y0, y1: p.y + o.span.y1 };
    const w = (o.w || o.r * 2 || 120) / 2, h = (o.h || o.r * 2 || 120) / 2;
    // the small label under a shape (an array's index) is part of its footprint
    return { x0: p.x - w, x1: p.x + w, y0: p.y - h, y1: p.y + h + (o.tagEl ? 56 : 0) };
  }

  _union(objs) {
    let b = null;
    for (const o of objs) {
      const h = this._home(o);
      if (h) b = b ? { x0: Math.min(b.x0, h.x0), y0: Math.min(b.y0, h.y0), x1: Math.max(b.x1, h.x1), y1: Math.max(b.y1, h.y1) } : h;
    }
    return b;
  }

  // Send every staged group in the current scene (or all, on a scene change) to its storyboard spot.
  // Returns when the new element can start entering (the old ones are still landing, which reads
  // as making room).
  _settle(tl, t, all = false) {
    const going = this.floating.filter((f) => all || f.scene === this.scene);
    if (!going.length) return t;
    this.floating = this.floating.filter((f) => !going.includes(f));
    let k = 0;
    for (const f of going) for (const o of f.parts) {
      if (o.removed) continue;
      this._arcMove(tl, o, () => this._posOr(o.id, o).x - f.dx, () => this._posOr(o.id, o).y - f.dy, t + Math.min(k++, 6) * FR, DUR.standard * 1.3, 0.12);
    }
    return t + DUR.small;
  }

  // Shift a just-made object onto its group's staged offset when it enters at `at`.
  // An object built relative to a staged anchor (a term of a staged equation, a point on staged axes)
  // was placed from the anchor's position at build time, which may already include the offset: it
  // only needs the rest of the way.
  _float(tl, f, o, at, anchor = null) {
    const x = o.type === "arrow" ? 0 : this.pos(o.id).x, y = o.type === "arrow" ? 0 : this.pos(o.id).y;
    const a = anchor?.home && this.pos(anchor.id);
    const nx = a ? anchor.home.x + f.dx - a.x : f.dx, ny = a ? anchor.home.y + f.dy - a.y : f.dy;
    if (o.type !== "arrow") o.home = { x: x + nx - f.dx, y: y + ny - f.dy };
    tl.set(o.g, { x: x + nx, y: y + ny }, at);
    f.parts.add(o);
  }

  // An action that moves things: their recorded spots no longer apply.
  _unhome(a) {
    for (const id of [a.id, a.a, a.b, a.array].filter(Boolean))
      for (const o of this._resolve(id)) for (const m of this._group(o.id)?.parts || [o]) delete m.home;
  }

  // The offset that puts footprint `b` at the center of the frame, raised just enough to stay clear
  // of the scene's caption band (a caption sits low in the frame; centering a tall thing over it
  // used to cancel the centering altogether).
  _centerOffset(b) {
    const r = region(this.scene);
    const m = this._mid(r), dx = m.x - (b.x0 + b.x1) / 2;
    let dy = m.y - (b.y0 + b.y1) / 2;
    const caps = [...this.objs.values()].filter((o) => o.type === "caption" && !o.removed && o.scene === this.scene).map((o) => this._home(o)).filter(Boolean);
    const capTop = Math.min(...caps.map((c) => c.y0));
    if (Number.isFinite(capTop) && b.y1 + dy > capTop - STAGE_GAP) dy = Math.max(r.y + 40 - b.y0, capTop - STAGE_GAP - b.y1);
    return { dx, dy };
  }

  // Whether `made` is part of a layout rather than standing alone: a caption is on screen with it,
  // or the storyboard adds more to the scene (a pointer aside) while it's still there. Then the
  // storyboard's spot already balances the frame.
  _joinedLater(made) {
    if ([...this.objs.values()].some((o) => o.type === "caption" && !o.removed && o.scene === this.scene)) return true;
    const sc = this.video?.scenes?.[this.scene], b = this._beat;
    const bi = sc?.beats?.indexOf(b?.src) ?? -1;
    if (bi < 0) return true; // no storyboard to read ahead in: keep its spot, as before
    const left = new Set(made.map((o) => o.id));
    for (let k = bi; k < sc.beats.length; k++) {
      const acts = sc.beats[k].actions || [];
      for (let i = k === bi ? b.ai + 1 : 0; i < acts.length; i++) {
        const a = acts[i];
        if (a.do === "exit") { left.delete(a.id); if (!left.size) return false; }
        if (a.do !== "add") continue;
        const objs = a.objs || (a.obj ? [a.obj] : []);
        if (objs.some((x) => x.type !== "pointer" && x.on == null)) return true;
      }
    }
    return false;
  }

  // A storyboard label that names an axis right beside the axes' own name for it ("x: across" next
  // to "x") would say it twice, crowded together: the axes' own name fades and the label takes over.
  _dedupeAxisLabels(tl, made, t) {
    for (const m of made) {
      if (m.type !== "text" || !m.words || m.spec?.x == null || m.spec?.y == null) continue;
      const said = m.words.map((w) => w.textContent).join(" ").trim().toLowerCase();
      for (const ax of this.objs.values()) {
        if (ax.type !== "axes" || ax.removed || ax.scene !== this.scene || !ax.axisNames) continue;
        for (const [el, name, x, y] of ax.axisNames) {
          const n = name.trim().toLowerCase();
          const esc = n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          const names = n && new RegExp(`(^|[\\s:=(])${esc}($|[\\s:=)])`).test(said); // "x: across", "input size n", "cost = time"
          // the old name goes as the new label's first word appears (said phrase by phrase, it appears
          // after the add): any later and the label solver shoves the old name aside to make room
          const at = m.revealTl === tl && m.revealStart != null ? m.revealStart : t;
          if (names && Math.hypot(m.spec.x - x, m.spec.y - y) < 260) tl.to(el, { opacity: 0, duration: 0.15, ease: "power1.out" }, at);
        }
      }
    }
  }

  // A new add: things that take up space clear the stage and enter at its center; small additions
  // (a label, an arrow, something placed on staged axes) ride along with the staged group they sit by.
  _stageAdd(tl, made, t) {
    // the camera frames what's there (direction.js), so things stay where the storyboard put them:
    // centering a group by moving it, then moving it back as the next piece came, was a jump each time
    if (this.stage.ok) return t;
    const own = made.filter((o) => o.g && RIDES.has(o.type));
    // text is a new element of its own unless it sits by something already on screen (then it's
    // that thing's label, and stays with it)
    const near = (h, b, m = 260) => b && h.x1 > b.x0 - m && h.x0 < b.x1 + m && h.y1 > b.y0 - m && h.y0 < b.y1 + m;
    const onScreen = [...this.objs.values()].filter((o) => !o.removed && o.g && o.scene === this.scene && !made.includes(o) && RIDES.has(o.type) && !["term", "line"].includes(o.type));
    const label = (o) => { const h = this._home(o); return !h || onScreen.some((x) => near(h, this._home(x), 160)); };
    const space = made.some((o) => o.spec?.on == null && (STAGED.has(o.type) || (o.type === "text" && !label(o))));
    if (!space) {
      for (const o of own) {
        const h = this._home(o);
        const anchor = o.spec?.on != null ? this.objs.get(o.spec.on) : null;
        const f = h && this.floating.find((g) => {
          if (g.scene !== this.scene) return false;
          if (anchor) return g.parts.has(anchor);
          return near(h, this._union(g.parts));
        });
        if (!f) continue;
        // riding along would put it on top of something placed (a label pushed up into a code block):
        // the centered group goes home now instead, and the label lands where it belongs
        const lift = { x0: h.x0 + f.dx, x1: h.x1 + f.dx, y0: h.y0 + f.dy, y1: h.y1 + f.dy };
        const hits = [...this.objs.values()].some((x) => !x.removed && x !== o && !f.parts.has(x) && x.scene === this.scene && (RIDES.has(x.type) || x.type === "caption")
          && !["term", "line", "arrow"].includes(x.type) && !made.includes(x) && (() => { const b = this._home(x); return b && b.x1 > lift.x0 && b.x0 < lift.x1 && b.y1 > lift.y0 && b.y0 < lift.y1; })());
        if (hits) { t = this._settle(tl, t); continue; }
        this._float(tl, f, o, t, anchor);
      }
      return t;
    }
    t = this._settle(tl, t);
    if (this.camAimed) return t; // the camera is looking somewhere on purpose: enter where it looks
    // a title or caption is placed on purpose, and an edge to something already placed ties the new
    // element to that spot: those enter where the storyboard put them
    if (made.some((o) => o.type === "title" || o.type === "caption")) return t;
    const ids = new Set(made.map((o) => o.id));
    if (made.some((o) => o.type === "edge" && !(ids.has(o.from) && ids.has(o.to)))) return t;
    const b = this._union(own);
    if (!b || b.x1 - b.x0 > W - 160 || b.y1 - b.y0 > H - 160) return t; // it fills the frame anyway
    // Every staged element goes to the exact center, however close its spot already is: a thing
    // 60 px below center reads as a mistake, not a choice (this used to let anything within 120 px
    // enter in place, which left lone items visibly low)
    const { dx, dy } = this._centerOffset(b);
    // a storyboard that adds more around it later laid the scene out as a whole (a title above,
    // lines below): moving the first piece to the center pushed all of it off balance, and moved it
    // back to its spot (a visible jump) as soon as the next piece came
    if (this._joinedLater(made)) return t;
    // only if the center is free: anything already in place there keeps the new element at its spot
    const at = { x0: b.x0 + dx - 50, x1: b.x1 + dx + 50, y0: b.y0 + dy - 50, y1: b.y1 + dy + 50 };
    for (const o of this.objs.values()) {
      if (o.removed || ids.has(o.id) || o.scene !== this.scene || !RIDES.has(o.type) || ["term", "line", "arrow"].includes(o.type)) continue;
      const h = this._home(o);
      if (h && h.x1 > at.x0 && h.x0 < at.x1 && h.y1 > at.y0 && h.y0 < at.y1) return t;
    }
    const f = { scene: this.scene, dx, dy, parts: new Set() };
    for (const o of own) this._float(tl, f, o, t);
    this.floating.push(f);
    return t;
  }

  // ------------------------------------------------------------ text in step with the voice

  // A text whose words are spoken in its beat appears word by word as each is said ("31 years": 31
  // at "thirty-one", years at "years"), each spoken word rising in with a soft tick. The words are
  // matched in order through the narration, so a word said twice lands on the right one. A word the
  // voice doesn't say on its own (a symbol like "≠", "of", one said before the text arrives) comes in
  // with the said word before it, or the one after if none came before. Returns false (the text
  // enters as usual) when nothing would wait for a word.
  _revealSpoken(tl, o, t, a) {
    const b = this._beat;
    if (!b || !o.words?.length || (o.type !== "text" && o.type !== "title") || !o.spec?.text) return false;
    const plain = plainOf(o.spec.text).split(/\s+/).filter(Boolean);
    if (plain.length !== o.words.length) return false;
    const start = Math.max(0, b.at);
    // a voice that times "thirty" and "one" as two words still says "31"
    const says = (i, key) => sameWord(spokenKey(b.words[i]), key) || spokenKey(b.words[i]) + spokenKey(b.words[i + 1] ?? "") === key;
    const find = (key, lo) => { for (let i = lo; i < b.words.length; i++) if (says(i, key)) return i; return -1; };
    let from = start;
    const groups = plain.map((p, gi) => {
      const key = spokenKey(p);
      // in order after the last said word; failing that anywhere in the beat (a label read out of order)
      const idx = key && !SKIP_WORDS.has(key) ? (find(key, from) >= 0 ? find(key, from) : find(key, start)) : -1;
      if (idx >= from) from = idx + 1;
      const at = idx >= 0 ? Math.max(t, b.offset + (b.starts[idx] ?? 0)) : t;
      return { at, words: [o.words[gi]], said: p, spoken: idx >= 0 };
    });
    if (!groups.some((g) => g.at > t + 0.2)) return false;
    // a word that isn't said comes in with the said one before it, so "guard: i ≠ j" doesn't show
    // "guard: ≠" first; one before every said word ("the cost") comes in with the first said one
    let prev = null;
    for (const g of groups) { if (g.spoken) prev = g; else if (prev) g.at = prev.at; }
    const first = groups.find((g) => g.spoken);
    for (const g of groups) { if (g === first) break; g.at = first.at; }
    // the label stays hidden as a whole until its first word is due: with only its words transparent,
    // the label solver made room for it early and shoved its neighbors aside before it showed
    tl.set(o.inner, { opacity: 0, scale: 1 }, t);
    tl.set(o.inner, { opacity: 1 }, Math.min(...groups.map((g) => g.at)));
    o.words.forEach((w) => tl.set(w, { opacity: 0 }, t));
    let lastAt = -1, n = 0, said = 0;
    for (const g of groups) {
      n = g.at === lastAt ? n + 1 : 0; lastAt = g.at; // words landing together still ripple in, left to right
      g.words.forEach((w) => tl.fromTo(w, { opacity: 0, y: 26, transformOrigin: "50% 50%" },
        { opacity: 1, y: 0, duration: DUR.standard, ease: EASE.enter, immediateRender: false }, g.at + n * STAGGER));
      if (!g.spoken) continue; // only a word landing as it's said chimes
      // a soft chime, each said word of the label a note higher up the key (C D E G A), from C again
      // on the next label: the words of "31 years" rise as two notes
      const r = WORD_NOTES[Math.min(said++, WORD_NOTES.length - 1)], glide = [r, r];
      if (this.sfx) tl.call(this.sfx, ["reveal", "word", glide], g.at);
      this.events.push({ at: g.at, end: g.at + DUR.standard, beat: b.index, do: "reveal", kind: "word", ids: [o.id], word: g.said, glide });
    }
    o.revealEnd = Math.max(...groups.map((g) => g.at)) + DUR.standard; o.revealTl = tl;
    o.revealStart = Math.min(...groups.map((g) => g.at));
    this._quiet.add(a);
    return true;
  }

  // The pitch for a move by (dy, dx): up rises, down falls, mostly sideways stays level.
  _direction(dy, dx) {
    if (Math.abs(dy) < 30 || Math.abs(dy) < Math.abs(dx) * 0.5) return PITCH.level;
    return dy < 0 ? PITCH.up : PITCH.down;
  }

  // Move an object and its parts off their names, keeping them on screen where they are (see create).
  _retire(id) {
    const tag = `~${Math.random().toString(36).slice(2, 7)}`;
    const parts = new RegExp(`^${id.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:\\[\\d+\\]|#\\d+|\\.[^.]+|:\\d+)?$`);
    for (const [key, o] of [...this.objs]) {
      if (!parts.test(key)) continue;
      this.objs.delete(key);
      this.objs.set(key + tag, o); o.renamed = true;
    }
  }

  // ------------------------------------------------------------ what couldn't be shown

  _warn(a, why) {
    const w = { scene: this.scene + 1, do: a.do, id: a.id ?? a.array ?? "", at: a.at || "", why };
    this.warnings.push(w);
    if (typeof console !== "undefined") console.warn(`engram video: scene ${w.scene}, ${w.do} ${w.id}${w.at ? ` ("${w.at}")` : ""}: ${why}`);
  }

  // Recolor any object to a concept color (or ink / muted): shapes take the soft tint and the line
  // color, lines and arrows their stroke and arrowhead, text and math their ink. Composites recolor
  // every part. Returns false when there's nothing on it to color.
  _recolor(tl, o, c, t) {
    const stroke = real(colorVar(c));
    if (o.type === "array") { let any = false; for (const id of [...o.slots, ...o.vals]) { const m = this.objs.get(id); if (m && !m.removed) any = this._recolor(tl, m, c, t) || any; } return any; }
    if (o.type === "math") { let any = false; for (const m of o.terms.values()) any = this._recolor(tl, m, c, t) || any; return any; }
    if (o.type === "term") {
      tl.call(() => { if (o.svg) o.svg.style.color = colorVar(c); if (o.div) o.div.style.color = colorVar(c); }, null, t);
      this._pulse(tl, o, t, 1.06);
      return true;
    }
    if (o.type === "arrow" || o.type === "edge") {
      tl.to(o.path, { attr: { stroke }, duration: DUR.standard, ease: "power2.out" }, t);
      if (o.path.getAttribute("marker-end")) tl.set(o.path, { attr: { "marker-end": `url(#${this._marker(c)})` } }, t);
      return true;
    }
    if (o.type === "plot") { tl.to(o.curve, { attr: { stroke }, duration: DUR.standard, ease: "power2.out" }, t); return true; }
    if (o.type === "icon") { o.c = c; tl.to(o.artGrid, { attr: { stroke }, duration: DUR.standard, ease: "power2.out" }, t); this._pulse(tl, o, t, 1.06); return true; }
    if (o.type === "pointer") {
      tl.to(o.inner.querySelector("path"), { attr: { fill: stroke }, duration: DUR.standard }, t);
      if (o.text) tl.to(o.text, { attr: { fill: stroke }, duration: DUR.standard }, t);
      return true;
    }
    if (o.shape) {
      const fill = o.dot ? colorVar(c) : tint(c); // a dot is its color; a card gets the soft tint
      tl.fromTo(o.shape, { attr: realAttr({ fill: o.shape.getAttribute("fill"), stroke: o.shape.getAttribute("stroke") }) }, { attr: realAttr({ fill, stroke: colorVar(c) }), duration: DUR.standard, ease: "power2.out", immediateRender: false }, t);
      o.shape.dataset.fill = fill;
      return true;
    }
    if (o.words) { o.words.forEach((w) => tl.to(w, { attr: { fill: stroke }, duration: DUR.standard }, t)); return true; }
    return false;
  }

  // ------------------------------------------------------------ actions

  // Build one beat's actions into `tl`. `times[i]` is when action i fires (seconds, beat-relative).
  // `offset` places the beat on a longer timeline (the filmstrip); live playback uses 0.
  // `starts` (each narration word's start, s) lets text appear word by word as it's spoken.
  addActions(tl, beat, times, beatIndex = 0, offset = 0, starts = null) {
    let t = offset, end = offset, payoff = false;
    const narration = beat.narration || ""; // a beat with no words still runs its actions
    const words = narration.split(/\s+/).filter(Boolean);
    this._beat = { words: words.map(norm), starts: starts || spokenStarts(narration, null), offset, index: beatIndex, src: beat, ai: -1 };
    // an exit and an add on the same word, one simple thing each: the new thing grows out of the old
    // one instead of one leaving and another arriving (a box that becomes a label, a term that
    // becomes a node), the way one picture flows into the next
    this._into = new Map(); // add action -> the id it grows out of
    const intoFrom = new Set(); // exit actions whose leaving is drawn by that add
    for (const e of beat.actions || []) {
      if (e.do !== "exit" || !e.at) continue;
      const old = this.objs.get(e.id);
      const add = (beat.actions || []).find((x) => x.do === "add" && x.at === e.at && (x.offset || 0) === (e.offset || 0) && !this._into.has(x) && (x.obj || x.objs?.length === 1));
      const spec = add && (add.obj || add.objs[0]);
      if (!old || old.removed || !MORPHS.has(old.type) || !spec || !MORPHS.has(spec.type) || spec.on != null || spec.id === e.id) continue;
      this._into.set(add, e.id); intoFrom.add(e);
    }
    this._intoExits = intoFrom;
    // a scene opens on its picture: what the first cue brings is there as the camera lands, not a
    // second later on empty ground
    if (![...this.objs.values()].some((o) => o.scene === this.scene && !o.removed)) {
      const acts = beat.actions || [], k = acts.findIndex((a) => a.do === "add");
      const first = k >= 0 ? times[k] : NaN;
      if (Number.isFinite(first) && first > 0.1 && first < 6) { times = [...times]; for (let i = 0; i < times.length; i++) if (times[i] <= first + 0.01) times[i] = 0.05; }
    }
    (beat.actions || []).forEach((a, i) => {
      t = Number.isFinite(times[i]) ? offset + times[i] : t;
      this._beat.at = a.at ? atIndex(this._beat.words, a.at) : -1;
      this._beat.ai = i;
      this._glide = PITCH.level;
      this._steps = null;
      this._kind = null; // an action can name its own sound kind (a focus that's a traversal step)
      // one step the engine can't draw is skipped and reported (video.py asks for a fix): it used to
      // take the whole video down, and a repaired script was thrown out for the broken one before it
      let done = t;
      try { done = this.act(tl, a, t); } catch (e) { this._warn(a, `the engine couldn't draw it (${e.message})`); this.warnings.at(-1).broke = true; }
      const glide = this._glide;
      if (this._steps) { // one click per step, each where that step lands
        this._steps.forEach((at) => {
          // every tick the same: a run is even and steady, like a watch's second hand
          const glide = PITCH.level;
          if (this.sfx) tl.call(this.sfx, ["step", "click", glide], at);
          this.events.push({ at, end: at + 0.05, beat: beatIndex, do: "step", kind: "click", ids: [], word: a.at || "", glide });
        });
        this._quiet.add(a);
      }
      // what it acts on (an added arrow draws, a shape lands, a label appears), so its sound can differ
      const made = a.obj || a.objs?.[0]; // (a solid thing sounds like what it is, as its picture does)
      const kind = this._kind || (a.do === "add" && made?.type === "prop" && made.model ? `icon:${made.model}` : "") || a.obj?.type || a.objs?.[0]?.type || this.objs.get(a.id)?.type || "";
      // an add whose text appears as it's spoken makes its own sounds, one per phrase (_revealSpoken)
      const quiet = this._quiet.has(a);
      // a sound on the action's moment (live playback sets this.sfx; seeking and the filmstrip don't)
      if (this.sfx && !quiet) tl.call(this.sfx, [a.do, kind, glide], t);
      const ids = a.ids || (a.objs || []).map((o) => o.id).concat([a.id, a.obj?.id, a.a, a.b, a.array].filter(Boolean));
      this.events.push({ at: t, end: done, beat: beatIndex, do: a.do, kind, ids, word: a.at || "", glide, ...(quiet ? { quiet: true } : {}) });
      if (a.do === "payoff") payoff = true;
      end = Math.max(end, done);
      t = Math.max(t, done - (done - t) * 0.3); // the next unanchored move starts before this one finishes
    });
    this._frameUp(tl, beat, times, offset);
    return { payoff, end };
  }

  act(tl, a, t) {
    // "swap row[2] row[7]" is the row's spots 2 and 7 trading what they hold (taken as two boxes changing places,
    // an array's numbers stayed where they were and only its index labels moved)
    if (a.do === "swap" && a.array == null) {
      const [p, q] = [a.a, a.b].map((id) => /^(.+)[[#](\d+)\]?$/.exec(String(id ?? ""))), row = p && q && p[1] === q[1] && this.objs.get(p[1]);
      if (row && (row.type === "array" || row.type === "row3" && this.objs.get(row.slots[0])?.type !== "bar")) a = { ...a, array: p[1], i: Number(p[2]), j: Number(q[2]) };
    }
    // a row making room or closing a gap finishes before its next change starts: serving a queue's front and putting
    // two more at its back on the same word, all at once, left a number stuck between two boxes
    const row = ["insert", "remove", "swap", "set"].includes(a.do) && this.objs.get(a.array), shifts = a.do === "insert" || a.do === "remove";
    if (!row) return this._do(tl, a, t);
    if (row.busy?.tl === tl && (shifts || row.busy.shifts)) t = Math.max(t, row.busy.until);
    const end = this._do(tl, a, t);
    row.busy = { tl, shifts, until: end };
    return end;
  }

  _do(tl, a, t) {
    const size = DUR[a.size] || DUR.standard;
    const directed = this.direct(tl, a, t); // shots, light and the 3D things' own actions (direction.js)
    if (directed != null) return directed;
    switch (a.do) {
      case "add": {
        const specs = (a.objs || (a.obj ? [a.obj] : [])).map((s) => ({ ...s }));
        const t0 = t;
        if (!this.stage.ok) t = this._extendRow(tl, specs, t); // (the camera keeps a growing row balanced)
        const extended = t !== t0;
        for (const s of specs) this._stepAside(tl, s, t);
        const made = specs.flatMap((s) => this.create(s));
        this._standUp(tl, made, t, a);
        // a picture brings its own sound (a clock ticks, a coin drops): "icon:<name>" (sfx.py ICON_SOUNDS)
        const pic = made.find((o) => o.type === "icon");
        if (pic) this._kind = `icon:${pic.icon}`;
        if (!extended) t = this._stageAdd(tl, made, t); // a row that grew is already balanced
        // text the narration says appears as it's said, phrase by phrase, each with a soft sound
        this._glide = made.every((o) => o.type === "edge" || o.type === "arrow") ? PITCH.level : PITCH.arrive; // a line draws out; a shape rises in
        const spoken = made.filter((o) => this._revealSpoken(tl, o, t, a));
        const from = this._into?.get(a), grown = from && made.length === 1 && !spoken.length ? this._grow(tl, this.objs.get(from), made[0], t) : 0;
        // it couldn't grow out of the old one (its words appear as they're said instead): the old one
        // still has to go, the usual way (its exit action left that to this add)
        if (from && !grown) { const old = this.objs.get(from); if (old) this._exit(tl, old, t); }
        const rest = made.filter((o) => !spoken.includes(o) && !(grown && o === made[0]));
        const done = Math.max(grown, this._enter(tl, rest, t, this.video?.scenes?.[this.scene]?.kind === "hook"));
        this._dedupeAxisLabels(tl, made, t);
        // built in steps (an array's boxes, a tree's nodes): a click as each one lands, not one sound
        const listed = listOf(rest);
        const steps = rest.filter((o) => /\[\d+\]$/.test(o.id) || (o.type === "node" && rest.filter((x) => x.type === "node").length >= 3) || listed.has(o));
        if (steps.length >= 2) this._steps = steps.map((o) => o.enterAt);
        return Math.max(done, ...spoken.map((o) => o.revealEnd || t));
      }
      case "move": {
        t = this._settle(tl, t); // (a move records where its things end up: see below)
        a = this._onAxes(this._sameAxes(a));
        const group = this._group(a.id);
        const p = this.toWorld(a.x, a.y);
        const line = this._resolve(a.id)[0];
        if (line?.type === "arrow") { // drawn where it is, so it's slid by how far its tail goes (its group stands at
          // the canvas's corner: measured from there, one low in the frame counted as another scene's and was thrown out of view)
          const dx = p.x - line.a.x, dy = p.y - line.a.y, far = Math.hypot(dx, dy) > W; line.a = { x: p.x, y: p.y }; line.b = { x: line.b.x + dx, y: line.b.y + dy };
          line.scene = this.scene;
          if (far) tl.set(line.g, { x: p.x - line.tail.x, y: p.y - line.tail.y }, t);
          else tl.to(line.g, { x: p.x - line.tail.x, y: p.y - line.tail.y, duration: size, ease: EASE.move }, t);
          return t + size;
        }
        const from = group?.c || line?.home || this.pos(line?.id); // (where it was last sent: measured from where it was made, it went too far by that much)
        for (const s of this.objs.values()) { // put into a slot: what the slot showed (its number) makes way
          const m = !s.removed && s.type === "box" && s.scene === this.scene && /^(.*)\[(\d+)\]$/.exec(s.id), at = m && this._home(s);
          if (!at || Math.hypot((at.x0 + at.x1) / 2 - p.x, (at.y0 + at.y1 - (s.tagEl ? 56 : 0)) / 2 - p.y) > 24 || String(a.id).startsWith(m[1])) continue;
          const v = this.objs.get(`${m[1]}#${m[2]}`); if (v && !v.removed) tl.to(v.inner, { opacity: 0, duration: DUR.small }, t + DUR.standard * 0.5);
        }
        if (from) this._glide = this._direction(p.y - from.y, p.x - from.x);
        // brought over from another scene's part of the canvas: it appears where it's going (flying
        // across the whole world swept it in from the edge of the frame)
        const far = from && Math.hypot(p.x - from.x, p.y - from.y) > W && (group?.parts[0] || line)?.scene !== this.scene;
        if (far) {
          const dx = p.x - from.x, dy = p.y - from.y;
          const parts = group ? group.parts : this._resolve(a.id).slice(0, 1);
          for (const m of parts) {
            const at = m.home || this.pos(m.id); // its last recorded spot (the build-time one can be stale)
            if (at) m.home = { x: at.x + dx, y: at.y + dy }; // where it stands now, for layout checks
            m.scene = this.scene; // it lives in this scene from here on
            tl.set(m.g, { x: () => this._posOr(m.id, m).x + dx, y: () => this._posOr(m.id, m).y + dy }, t);
            tl.fromTo(m.inner, { scale: 0.85, opacity: 0 }, { scale: 1, opacity: 1, duration: DUR.standard, ease: EASE.enter, immediateRender: false }, t);
          }
          if (group) group.set(p.x, p.y, a.x, a.y);
          this._glide = PITCH.arrive;
          return t + DUR.standard;
        }
        if (group) {
          // the whole tree / array / equation / code block travels, keeping its layout
          const dx = p.x - group.c.x, dy = p.y - group.c.y;
          group.parts.forEach((m) => { const at = m.home || this.pos(m.id); if (at) m.home = { x: at.x + dx, y: at.y + dy }; m.scene = this.scene; });
          group.parts.forEach((m, k) => this._arcMove(tl, m, () => this._posOr(m.id, m).x + dx, () => this._posOr(m.id, m).y + dy, t + Math.min(k, 6) * FR, DUR.big * 0.9, a.arc ?? 0.15));
          group.set(p.x, p.y, a.x, a.y);
          return t + DUR.big;
        }
        const o = this._resolve(a.id)[0];
        if (!o) { this._warn(a, "nothing by that id is on screen"); return t; }
        o.home = { x: p.x, y: p.y }; // where it stands after the move, for layout checks
        if (o.type === "node") this._makeRoom(tl, o, t);
        if (o.type === "icon") this._stackIcons(tl, o, t);
        return this._arcMove(tl, o, p.x, p.y, t, size, a.arc ?? 0.22);
      }
      case "swap": {
        t = this._settle(tl, t);
        const stood = a.array == null ? [a.a, a.b].map((id) => { const o = this._resolve(id)[0]; return o && { ...(o.home || this.pos(o.id)) }; }) : [];
        const rows = a.array == null && this._group(a.a) && this._group(a.b); // (whole groups keep their recorded spots and move them)
        if (a.array == null && !rows) this._unhome(a);
        if (a.array != null) {
          const arr = this.objs.get(a.array);
          if (!arr) { this._warn(a, "no array by that id"); return t; }
          const i = Number(a.i), j = Number(a.j);
          const vi = this.objs.get(arr.vals[i]), vj = this.objs.get(arr.vals[j]);
          const si = arr.slots[i], sj = arr.slots[j];
          if (!vi || !vj || !this.pos(si) || !this.pos(sj)) { this._warn(a, `no boxes ${a.i} and ${a.j} in ${a.array}`); return t; }
          const oi = this.objs.get(si), oj = this.objs.get(sj); // held, in case the slots are gone when it plays
          // a value still on its way from another swap on the same word lands first: moved by both at once,
          // it came down between two boxes and left one empty
          for (const v of [vi, vj]) if (v.swapTl === tl) t = Math.max(t, v.swapEnd);
          for (const v of [vi, vj]) { v.swapTl = tl; v.swapEnd = t + DUR.big * 0.8 + 3 * FR; }
          this._arcMove(tl, vi, () => this._posOr(sj, oj).x, () => this._posOr(sj, oj).y, t, DUR.big * 0.8, 0.35, EASE.spring);
          this._arcMove(tl, vj, () => this._posOr(si, oi).x, () => this._posOr(si, oi).y, t + 2 * FR, DUR.big * 0.8, 0.35, EASE.spring);
          [arr.vals[i], arr.vals[j]] = [arr.vals[j], arr.vals[i]];
          // the boxes stay where they are, and the two values stand in each other's (forgetting where the row
          // had been moved to, the camera framed its old place and cut the row off)
          for (const [v, o] of [[vi, oj], [vj, oi]]) if (o.home) v.home = { ...o.home }; else delete v.home;
          return t + DUR.big;
        }
        // two arrays (rows of a matrix), equations, code blocks or trees: every part travels, like a
        // move. Swapping only their own elements moved nothing you could see: an array's group holds
        // just its halo, so "swap R1 and R2" left both rows in place and every later step read wrong.
        const GA = this._group(a.a), GB = this._group(a.b);
        if (GA && GB) {
          const ca = { ...GA.c }, cb = { ...GB.c }, dx = cb.x - ca.x, dy = cb.y - ca.y;
          const travel = (G, sx, sy) => G.parts.forEach((m, k) => {
            const at = m.home || this.pos(m.id);
            if (at) m.home = { x: at.x + sx, y: at.y + sy };
            this._arcMove(tl, m, () => gsap.getProperty(m.g, "x") + sx, () => gsap.getProperty(m.g, "y") + sy, t + Math.min(k, 6) * FR, DUR.big * 0.8, 0.35, EASE.spring);
          });
          travel(GA, dx, dy);
          travel(GB, -dx, -dy);
          const sa = this.objs.get(a.a)?.spec, sb = this.objs.get(a.b)?.spec;
          GA.set(cb.x, cb.y, sb?.x, sb?.y);
          GB.set(ca.x, ca.y, sa?.x, sa?.y);
          return t + DUR.big;
        }
        const A = this._resolve(a.a)[0], B = this._resolve(a.b)[0];
        if (!A || !B) { this._warn(a, `not on screen: ${[!A && a.a, !B && a.b].filter(Boolean).join(", ")}`); return t; }
        // each stands where the other did (unrecorded, the camera framed where they'd been lines ago, and cut one off)
        if (!this._group(A.id) && !this._group(B.id) && Number.isFinite(stood[0]?.x) && Number.isFinite(stood[1]?.x)) { A.home = { x: stood[1].x, y: stood[1].y }; B.home = { x: stood[0].x, y: stood[0].y }; }
        let pa = null, pb = null;
        tl.call(() => { pa = this.pos(A.id); pb = this.pos(B.id); }, null, t);
        const st = { k: 0 };
        tl.fromTo(st, { k: 0 }, {
          k: 1, duration: DUR.big * 0.8, ease: EASE.spring, immediateRender: false,
          onUpdate: () => {
            if (!pa) { pa = this.pos(A.id); pb = this.pos(B.id); }
            const k = st.k, u = 1 - k, mx = (pa.x + pb.x) / 2, my = (pa.y + pb.y) / 2, lift = Math.hypot(pb.x - pa.x, pb.y - pa.y) * 0.35;
            gsap.set(A.g, { x: u * u * pa.x + 2 * u * k * mx + k * k * pb.x, y: u * u * pa.y + 2 * u * k * (my - lift) + k * k * pb.y });
            gsap.set(B.g, { x: u * u * pb.x + 2 * u * k * mx + k * k * pa.x, y: u * u * pb.y + 2 * u * k * (my + lift) + k * k * pa.y });
          },
        }, t);
        return t + DUR.big;
      }
      case "set": {
        const arr = this.objs.get(a.array);
        const v = arr && this.objs.get(arr.vals[Number(a.i)]);
        if (!v) { this._warn(a, arr ? `no box ${a.i} in ${a.array}` : "no array by that id"); return t; }
        const i = Number(a.i), now = plainOf(a.value);
        const valueAt = (k) => { const x = this.objs.get(arr.vals[k]); return x ? String(x.value ?? plainOf(x.spec?.text)) : null; };
        const was = valueAt(i);
        // a shift (the value next door moving over, as in making room or closing a gap) slides that
        // value into this slot, so the learner watches everything move over one, never a row of flips:
        // the neighbor holds the same value and is written over afterward (slidesFrom)
        const later = (this._beat?.src?.actions || []).slice((this._beat?.ai ?? 0) + 1);
        const beats = this.video?.scenes?.[this.scene]?.beats || [], bi = beats.indexOf(this._beat?.src);
        const writes = (acts) => new Set(acts.filter((x) => x.do === "set" && x.array === a.array).map((x) => Number(x.i)));
        const from = slidesFrom(arr.vals.map((_, k) => valueAt(k)), i, now, writes(later),
          writes([...later, ...(bi < 0 ? [] : beats.slice(bi + 1).flatMap((b) => b.actions || []))]));
        if (from != null) {
          this._glide = from < i ? PITCH.up : PITCH.down;
          this._kind = "slide";
          return this._slideValue(tl, arr, from, i, t);
        }
        // counting up rises, counting down falls (the value as it stands at this point in the video)
        const wn = Number(was), nn = Number(now);
        if (Number.isFinite(wn) && Number.isFinite(nn) && was !== "" && wn !== nn) this._glide = nn > wn ? PITCH.up : PITCH.down;
        v.value = a.value;
        { // a longer word than the row was made for ("deleted") is set smaller, not across its neighbors
          const px = this._fit(plainOf(a.value), arr.valuePx || TEXT.M, (arr.cell || 124) - 24), texts = [...v.g.querySelectorAll("text")];
          tl.call(() => texts.forEach((n) => { n.style.fontSize = `${px}px`; }), null, t + (was === "" ? 0 : 0.12));
        }
        if (was === "") return this._dropValue(tl, v, String(a.value), t) + DUR.standard; // written into an empty slot: it drops in
        this._squashLabel(tl, v.words[0], String(a.value), t, Number.isFinite(wn) && Number.isFinite(nn) && nn < wn ? -1 : 1);
        this._pulse(tl, this.objs.get(arr.slots[i]), t, 1.12);
        return t + DUR.standard;
      }
      case "insert":
      case "remove": {
        // an array making room (insert) or closing a gap (remove): every value past the spot slides
        // over one slot, in a quick wave from the far end, and the new value drops in (or the removed
        // one lifts out first). A full array grows a slot for an insert, re-centering as it grows.
        const arr = this.objs.get(a.array);
        const i = Number(a.i);
        if (!arr || !arr.vals || !(i >= 0 && i <= arr.vals.length - (a.do === "remove" ? 1 : 0))) { this._warn(a, arr ? `no box ${a.i} in ${a.array}` : "no array by that id"); return t; }
        t = this._settle(tl, t);
        const blank = (k) => { const x = this.objs.get(arr.vals[k]); return !x || String(x.value ?? plainOf(x.spec?.text)) === ""; };
        const wave = 4 * FR;
        if (a.do === "insert") {
          if (i >= arr.vals.length || !blank(arr.vals.length - 1)) t = this._growArray(tl, arr, t); // (put past the end, it needs a slot of its own)
          const last = arr.vals.length - 1;
          let k = 0;
          for (let j = last; j > i; j--) this._slideValue(tl, arr, j - 1, j, t + wave * k++);
          const at = t + wave * k + DUR.small;
          const landed = this._dropValue(tl, this.objs.get(arr.vals[i]), String(a.value ?? ""), at);
          this.objs.get(arr.vals[i]).value = a.value ?? "";
          this._steps = Array.from({ length: k }, (_, n) => t + wave * n);
          return landed + DUR.standard;
        }
        const gone = this.objs.get(arr.vals[i]);
        tl.to(gone.inner, { y: -70, opacity: 0, duration: DUR.small, ease: "power2.in" }, t);
        gone.value = "";
        let at = t + DUR.small, k = 0;
        for (let j = i + 1; j < arr.vals.length; j++) this._slideValue(tl, arr, j, j - 1, at + wave * k++);
        this._steps = Array.from({ length: k }, (_, n) => at + wave * n);
        return at + wave * k + DUR.standard;
      }
      case "morph": {
        const o = this._resolve(a.id)[0];
        if (!o) { this._warn(a, "nothing by that id is on screen"); return t; }
        // new subtitle words aren't something moving: no sound (a blip on every caption change grated)
        if (o.type === "caption") this._quiet.add(a);
        const size = o.type === "box" ? o.w * o.h : o.type === "node" ? o.r : 0;
        const bigger = (a.w || a.h) && o.type === "box" ? (a.w || o.w) * (a.h || o.h) : a.r && o.type === "node" ? a.r : size;
        if (bigger !== size) this._glide = bigger > size ? PITCH.grow : PITCH.shrink;
        if (a.x != null || a.y != null) { const here = this.pos(o.id), there = this.toWorld(a.x ?? (here.x - region(this.scene).x), a.y ?? (here.y - region(this.scene).y)); this._glide = this._direction(there.y - here.y, there.x - here.x); }
        // an equation's new text is a new equation: the math action lays it out
        if (a.text != null && o.type === "math") {
          const tex = /\\/.test(a.text) ? String(a.text) : `\\text{${String(a.text).replace(/([{}%&#$_])/g, "\\$1")}}`;
          t = this.act(tl, { do: "math", id: o.id, terms: [{ id: "morphed", tex, color: a.color }] }, t);
          a = { ...a, text: undefined };
        }
        if (a.x != null || a.y != null) { t = this._settle(tl, t); this._unhome(a); }
        // a line's label lives on the line (o.label): it's created when missing, then renamed
        if (a.label != null && o.type === "edge") {
          if (!o.label) { o.label = this._free(this._label(o.g, "", TEXT.S * 0.85, "var(--m-muted)", 700)); this._trackLabel(o.label, 2); this._syncEdge(o); }
          this._squashLabel(tl, o.label, String(a.label), t);
          a = { ...a, label: undefined };
        }
        if (a.label != null && !o.text && o.type === "icon") {
          o.text = this._label(o.inner, "", TEXT.S, "var(--m-ink)", 650);
          o.text.setAttribute("y", o.size / 2 + 44);
          this._trackLabel(o.text, 1);
          o.span = { ...o.span, y1: o.size / 2 + 70 };
        }
        if (a.label != null && !o.text && (o.type === "node" || o.type === "box")) {
          o.text = this._label(o.inner, "", Math.round((o.r || o.h / 2 || 50) * 0.8));
          this._trackLabel(o.text, 0);
        }
        // a caption under a number is what a new label renames, unless it's what the number itself becomes ("15" to "under 2n")
        if (a.label != null && o.type === "counter" && o.sub && renames(o.spec.label, a.label)) { this._squashLabel(tl, o.sub, String(a.label), t); a = { ...a, label: undefined }; }
        if (a.label != null && o.text) {
          this._squashLabel(tl, o.text, String(a.label), t);
          if (o.shape && !o.dot && (o.type === "box" || o.type === "node")) { // it's set to fit its shape again, as it was when made ("35 | 60" growing to four keys ran out both sides)
            const px = o.type === "box" ? this._fit(a.label, Math.min(TEXT.M, (a.h || o.h) * 0.5), (a.w || o.w) - 26) : this._fit(a.label, Math.round((a.r || o.r) * 0.8), (a.r || o.r) * 1.72);
            const was = o.px || parseFloat(getComputedStyle(o.text).fontSize) || px, dy = o.dy ??= (Number(o.text.getAttribute("dy")) || was * 0.33) / was; o.px = px;
            if (px !== was) tl.set(o.text, { fontSize: px, attr: { dy: dy * px } }, t + FLIP.fold * 0.8);
          }
        }
        // a number standing beside the picture that becomes words ("15" to "under 2n") keeps to its side:
        // at the number's size they ran back over the picture and out to the frame's edge
        if (a.label != null && o.type === "counter" && o.hud && o.side) {
          const { w: W } = this.frame, px = { S: 58, M: 96, L: 150, XL: 220 }[o.spec.size] || 150, w = this._textWidth(String(a.label), px, 750, "var(--m-display)"), room = W * 0.18;
          if (w > room) {
            const k = Math.max(0.36, room / w), cx = o.side < 0 ? W * 0.05 + (w * k) / 2 : W * 0.95 - (w * k) / 2;
            tl.set(o.text, { fontSize: Math.round(px * k) }, t + FLIP.fold);
            tl.to(o.g, { x: cx, duration: DUR.small, ease: EASE.move }, t);
            o.w = w * k + 20; o.home = { ...o.home, x: cx };
          }
        }
        // and one in the middle of the frame is set no wider than words are ("3" to "height: log n" ran from edge to edge)
        else if (a.label != null && o.type === "counter") {
          const px = { S: 58, M: 96, L: 150, XL: 220 }[o.spec.size] || 150, w = this._textWidth(String(a.label), px, 750, "var(--m-display)"), room = this.frame.w * 0.4;
          if (w > room) tl.set(o.text, { fontSize: Math.round((px * room) / w) }, t + FLIP.fold * 0.8);
        }
        // an icon turning into another (a lock opening, a clock becoming an hourglass) flips over
        // like a split-flap card, and brings the new picture's sound
        if (a.icon != null && o.type === "icon") {
          if (!ICONS[a.icon]) this._warn(a, `no icon called ${a.icon}`);
          else {
            const old = o.art, art = this._drawIcon(o, a.icon);
            gsap.set(art, { opacity: 0 });
            tl.to(old, { scaleY: 0, transformOrigin: "50% 50%", duration: FLIP.fold * 1.4, ease: "power2.in" }, t);
            tl.set(old, { opacity: 0 }, t + FLIP.fold * 1.4);
            tl.fromTo(art, { opacity: 1, scaleY: 0, transformOrigin: "50% 50%" }, { opacity: 1, scaleY: 1, duration: FLIP.open * 1.4, ease: EASE.flip, immediateRender: false }, t + FLIP.fold * 1.2);
            this._gesture(tl, o, t + FLIP.fold * 1.2 + FLIP.open);
            this._kind = `icon:${a.icon}`;
          }
        }
        if (a.text != null && o.words?.length && (o.type === "text" || o.type === "title") && o.font) {
          this._morphWords(tl, o, String(a.text), t);
          o.enterEnd = Math.max(o.enterTl === tl ? o.enterEnd ?? 0 : 0, t + DUR.standard * 1.35); o.enterTl = tl; // a payoff on it waits for the new text
        } else if (a.text != null && o.words?.[0]) {
          this._squashLabel(tl, o.words[0], String(a.text), t);
          // the words after the first fade, then leave the layout: still there at no opacity, they
          // counted in the text's measured width (a payoff's underline ran on past the new text)
          o.words.slice(1).forEach((w) => { tl.to(w, { scaleY: 0, transformOrigin: "50% 50%", duration: FLIP.fold, ease: "power2.in" }, t); tl.set(w, { display: "none" }, t + FLIP.fold); });
          o.enterEnd = Math.max(o.enterTl === tl ? o.enterEnd ?? 0 : 0, t + 15 * FR); o.enterTl = tl; // a payoff on it waits for the new text (see "payoff")
          // the new text goes in the first word's element, which sat left of center: center it, and
          // its glow follows (it's a copy of the object)
          o.w = (o.font ? this._textWidth(String(a.text), ...o.font) : o.w - 30) + 30;
          tl.set(o.words[0], { attr: { x: 0 } }, t + 5 * FR);
        }
        if (a.color && !o.isLine && !this._recolor(tl, o, a.color, t)) this._warn(a, `a ${o.type} can't be recolored`);
        if (a.color && o.isLine) {
          // a code line lights up in the concept color: a translucent band of it slides in behind the
          // line, and the text stays the block's light ink so it reads on the dark ground. "ink" or
          // "muted" turns the highlight off.
          if (!o.band) { o.band = el("rect", { x: -o.w / 2, y: -o.h / 2, width: o.w, height: o.h, rx: 8, opacity: 0 }, o.inner); o.inner.prepend(o.band); }
          if (a.color === "ink" || a.color === "muted") tl.to(o.band, { opacity: 0, duration: DUR.small }, t);
          else {
            tl.set(o.band, { attr: { fill: real(colorVar(a.color)) } }, t);
            tl.fromTo(o.band, { attr: { width: 0 }, opacity: 0.38 }, { attr: { width: o.w }, opacity: 0.38, duration: DUR.standard, ease: "power3.out", immediateRender: false }, t);
          }
        }
        if ((a.w || a.h) && o.type === "box") {
          o.w = a.w || o.w; o.h = a.h || o.h;
          tl.to(o.shape, { attr: { x: -o.w / 2, y: -o.h / 2, width: o.w, height: o.h }, duration: DUR.standard, ease: EASE.move }, t);
        } else if ((a.w || a.h) && o.type !== "box") this._warn(a, `only a box takes a new width or height, not a ${o.type}`);
        if (a.r && o.type === "node") { o.r = a.r; tl.to(o.shape, { attr: { r: a.r }, duration: DUR.standard, ease: EASE.move }, t); }
        // the small label under a node or box: made when it has none yet, and kept just under the
        // shape when the shape changes size
        if (a.tag != null && !o.tagEl && String(a.tag) !== "" && (o.type === "node" || o.type === "box")) this._tag(o, "\u00a0");
        if (o.tagEl && (a.r || a.w || a.h)) tl.to(o.tagEl, { attr: { y: (o.h || o.r * 2 || 80) / 2 + 34 }, duration: DUR.standard, ease: EASE.move }, t);
        if (a.tag != null && o.tagEl) this._squashLabel(tl, o.tagEl, String(a.tag), t);
        else if (a.tag != null && String(a.tag) !== "") this._warn(a, `a ${o.type} has no small label under it`);
        if (a.x != null || a.y != null) { const p = this.toWorld(a.x ?? (this.pos(o.id).x - region(this.scene).x), a.y ?? (this.pos(o.id).y - region(this.scene).y)); this._arcMove(tl, o, p.x, p.y, t, size); }
        return t + DUR.standard;
      }
      case "focus": {
        // a part of an equation that isn't there any more (its term was rewritten) falls back to the
        // whole equation, the nearest thing to what was meant
        const ids = (a.ids || [a.id]).filter((id) => id != null).map((id) => {
          if (this._resolve(id).length) return id;
          const whole = String(id).split(".")[0];
          if (whole !== String(id) && this._resolve(whole).length) { this._warn(a, `${id} isn't on screen; focused ${whole} instead`); return whole; }
          return id;
        });
        const missing = ids.filter((id) => !this._resolve(id).length);
        if (missing.length) this._warn(a, `not on screen: ${missing.join(", ")}`);
        // none of them there: keep the focus as it is (focusing nothing would light everything up,
        // the opposite of singling something out)
        if (ids.length && missing.length === ids.length) return t;
        // landing on one item of a list (an array cell, a tree node, or the next box in a row of them)
        // is a step of a traversal: it ticks like the rest of the run (MAP "focus:item")
        const here = ids.filter((id) => !missing.includes(id));
        const one = here.length === 1 ? this._resolve(here[0])[0] : null;
        const item = one && (/\[\d+\]$/.test(here[0]) || one.type === "node" || (one.type === "box" && this._lastFocusBox));
        this._lastFocusBox = one?.type === "box";
        if (item) this._kind = "item";
        return this._focus(tl, here, t);
      }
      case "unfocus":
        return this._focus(tl, [], t);
      case "camera": {
        this.camAimed = !(a.reset || a.scene != null);
        this._glide = a.scene != null ? PITCH.level : a.reset ? PITCH.zoomOut : PITCH.zoomIn;
        if (a.reset || a.scene != null) {
          // "scene" is the 1-based scene number, as storyboards count them
          const r = region(a.scene != null ? Math.max(0, Number(a.scene) - 1) : this.scene);
          this.framed = null;
          const to = H > W ? this._flatSeat(this._extent(null, t + 0.4)) : { ...this._mid(r), s: 1 };
          return this._camTo(tl, to.x, to.y, to.s, t, a.scene != null ? DUR.big : DUR.big * 0.8);
        }
        const ids = a.focus || a.ids || [];
        if (!ids.some((id) => this._resolve(id).length)) { this._warn(a, `not on screen: ${ids.join(", ")}`); return t; }
        let b = null;
        const box = () => (b = this._bbox(ids) || b || { x0: this.cam.x - 200, x1: this.cam.x + 200, y0: this.cam.y - 200, y1: this.cam.y + 200 });
        return this._camTo(tl,
          () => { box(); return (b.x0 + b.x1) / 2; },
          () => (b.y0 + b.y1) / 2,
          () => Math.max(1, Math.min(a.zoom || 2.2, W / (b.x1 - b.x0 + 160), H / (b.y1 - b.y0 + 160))),
          t, DUR.big * 0.9);
      }
      case "math": {
        const o = this.objs.get(a.id);
        if (o && !o.removed && o.words && (a.terms || []).length) // a text block: it takes the new words as text
          return this.act(tl, { do: "morph", id: o.id, text: (a.terms || []).map((x) => plainTex(oneSlash(x.tex))).join(" ").replace(/\s+/g, " ").trim(), at: a.at }, t);
        if (!o || o.type !== "math") { this._warn(a, o ? `a ${o.type} isn't an equation` : "nothing by that id is on screen"); return t; }
        const keep = new Set((a.terms || []).map((x) => `${o.id}.${x.id}`));
        const plan = this._mathLayout(o, a.terms || [], false);
        for (const [tid, term] of o.terms) if (!keep.has(tid)) { this._exit(tl, term, t); term.removed = true; o.terms.delete(tid); }
        let k = 0;
        const staged = this.floating.find((f) => f.parts.has(o));
        for (const p of plan) {
          if (p.fresh && o.hud) { p.term.hud = true; this.overlay.append(p.term.g); } // up on the screen with the rest of it (on the ground it hid behind what stood there)
          if (p.fresh && staged) this._float(tl, staged, p.term, t + DUR.small + STAGGER * k); // laid out from the home spot: the plain offset
          if (p.fresh) this._enter(tl, [p.term], t + DUR.small + STAGGER * k++);
          else {
            if (p.term.fit !== plan.fit) { tl.to(p.term.g, { scale: plan.fit, duration: DUR.big * 0.8, ease: EASE.move }, t + STAGGER * k); p.term.fit = plan.fit; }
            this._arcMove(tl, p.term, p.fx, p.fy, t + STAGGER * k++, DUR.big * 0.8, 0.3);
          }
        }
        for (const r of plan.retex || []) {
          // same term, new content (c becomes 13): squash, swap the glyphs, spring back
          const { term, tex, size } = r;
          term.tex = tex;
          tl.to(term.inner, { scaleY: 0, duration: 5 * FR, ease: "power2.in", transformOrigin: "50% 50%" }, t);
          tl.call(() => {
            if (term.svg) {
              const m = texSvg(tex, term.size);
              if (m) { m.svg.style.color = r.color ? colorVar(r.color) : term.svg.style.color; term.svg.replaceWith(m.svg); term.svg = m.svg; }
              return;
            }
            if (window.katex) { try { window.katex.render(tex, term.div, { throwOnError: false }); } catch { term.div.textContent = tex; } }
            else term.div.textContent = tex;
            if (r.color) term.div.style.color = colorVar(r.color);
            term.fo.setAttribute("x", -size.w / 2 - 10); term.fo.setAttribute("y", -size.h / 2 - 6);
            term.fo.setAttribute("width", size.w + 20); term.fo.setAttribute("height", size.h + 12);
            term.div.style.lineHeight = `${size.h + 12}px`;
          }, null, t + 5 * FR);
          tl.to(term.inner, { scaleY: 1, duration: 12 * FR, ease: EASE.enter }, t + 5 * FR);
          term.w = size.w; term.h = size.h;
        }
        return t + DUR.big;
      }
      case "param": {
        const o = this.objs.get(a.id);
        if (!o || o.type !== "plot") { this._warn(a, o ? `a ${o.type} isn't a plot` : "nothing by that id is on screen"); return t; }
        const { fn: next, ...params } = a.params || {}, dur = a.duration || DUR.big * 1.4;
        if (next) { // another formula: every point of the curve slides to where the new one puts it
          const from = o.fnLast || o.fn, to = o.fnLast = compileFn(next, o.params), b = { k: 0 };
          const mix = (x, p) => { const u = from(x, p), v = to(x, p); return b.k <= 0 || !Number.isFinite(v) ? u : b.k >= 1 || !Number.isFinite(u) ? v : u + (v - u) * b.k; };
          tl.to(b, { k: 1, duration: dur, ease: "power2.inOut", onUpdate: () => { o.fn = mix; this._drawPlot(o); } }, t);
          if (!Object.keys(params).length) return t + dur;
        }
        tl.to(o.params, { ...params, duration: a.duration || DUR.big * 1.4, ease: "power2.inOut", onUpdate: () => this._drawPlot(o) }, t);
        return t + (a.duration || DUR.big * 1.4);
      }
      case "relayout": {
        t = this._settle(tl, t);
        for (const m of this.objs.get(a.id)?.members || []) if (this.objs.get(m)) delete this.objs.get(m).home;
        const ref = this.objs.get(a.id);
        if (!ref) { this._warn(a, "no tree by that id"); return t; }
        const spec = { ...ref.spec, root: a.root };
        const L = this._treeLayout(spec);
        const want = new Set(L.nodes.map((n) => n.id));
        const wantEdges = new Set(L.edges.map((e) => `${e.from}-${e.to}`));
        let k = 0;
        for (const n of L.nodes) {
          const ex = this.objs.get(n.id);
          if (ex && !ex.removed) {
            const p = this.toWorld(n.x, n.y);
            this._arcMove(tl, ex, p.x, p.y, t + STAGGER * k++, DUR.big * 0.85, 0.25);
            ex.home = { x: p.x, y: p.y }; // where it's going: a shot of the tree was framed on where its dots had been
            if (ex.text && ex.text.textContent !== plainOf(n.label)) this._squashLabel(tl, ex.text, n.label, t);
          } else this._enter(tl, this.create({ type: "node", id: n.id, x: n.x, y: n.y, label: n.label, color: n.color || spec.color }), t + DUR.small);
        }
        for (const m of ref.members) {
          const o = this.objs.get(m);
          if (!o) continue;
          if (!o.removed && ((o.type === "node" && !want.has(m)) || (o.type === "edge" && !wantEdges.has(m)))) { this._exit(tl, o, t); o.removed = true; }
        }
        const made = [];
        for (const e of L.edges) { const id = `${e.from}-${e.to}`; const ex = this.objs.get(id); if (!ex || ex.removed) made.push(...this.create({ type: "edge", id, from: e.from, to: e.to })); }
        this._enter(tl, made, t + DUR.big * 0.6);
        ref.spec = spec;
        ref.c = this.toWorld(spec.x, spec.y);
        ref.members = [...want, ...wantEdges];
        return t + DUR.big;
      }
      case "pointer": {
        const p = this.objs.get(a.id);
        if (p && !p.removed && p.type !== "pointer") { this._warn(a, `a ${p.type} isn't a pointer`); return t; }
        this._slotPast(tl, a.target, t);
        if (!this._resolve(a.target).length) this._warn(a, `its target ${a.target} isn't on screen`);
        // its first use, or it left with what it pointed at, or it's still back in another scene: it
        // arrives here (told only to move, a pointer nobody had added never showed at all)
        const there = this._resolve(a.target)[0];
        if (!p || p.removed || there && there.scene !== p.scene) {
          const was = p?.type === "pointer" ? p.spec : {};
          return this._enter(tl, this.create({ type: "pointer", id: a.id, target: a.target, label: a.label ?? was.label, side: a.side ?? was.side, color: a.color ?? was.color }), t);
        }
        // its label goes along unless it's told a new one; "root" is true of one node only, so it stays behind
        const said = p.text.__said ?? p.text.textContent, tree = [...this.objs.values()].find((o) => o.type === "treeref" && !o.removed && o.members.includes(a.target));
        // "index 0" says which slot it's at, so its number goes along
        const slot = /\[(\d+)\]$/.exec(a.target)?.[1], was = /\[(\d+)\]$/.exec(p.at ?? p.target)?.[1], named = /^(index|slot|spot|locker) (\d+)$/i.exec(said);
        const count = /^(check|guess|try|probe) (\d+)$/i.exec(said); // "check 1" moved on is check 2
        const label = a.label ?? (count ? `${count[1]} ${Number(count[2]) + 1}` : named && slot != null && named[2] === was ? `${named[1]} ${slot}` : /^(the )?root$/i.test(said) && tree && tree.members[0] !== a.target ? "" : said);
        if (String(label) !== said) this._squashLabel(tl, p.text, String(label), t);
        this._movePointer(tl, p, a.target, t);
        // a pointer that follows this one ("j follows i, one to the right") moves with it, the pair
        // side by side, even off the end of the array (where it points at an empty slot)
        const cell = /^(.*)\[(-?\d+)\]$/.exec(a.target);
        if (cell) for (const q of this.objs.values()) {
          if (q.type !== "pointer" || q.removed || q.spec?.follow !== p.id) continue;
          const to = `${cell[1]}[${Number(cell[2]) + (Number(q.spec.offset) || 1)}]`;
          this._slotPast(tl, to, t);
          if (this._resolve(to).length) this._movePointer(tl, q, to, t);
        }
        return t + DUR.standard;
      }
      case "payoff": {
        const o = this._resolve(a.id)[0];
        if (!o) { this._warn(a, "nothing by that id is on screen"); return t; }
        this._glide = PITCH.level;
        // The point lands: the thing lifts a touch and settles, its glow comes up, and an accent stroke
        // draws in (an underline under words, a trace around a shape or along a line: see _mark), then
        // fades. (Two expanding rings and a 32% swell read as noise, not emphasis.)
        const pc = COLOR_KEYS.includes(a.color) ? a.color : "c3";
        // a payoff on something still arriving waits until it has landed: its entrance, the lift, and
        // the settle all ran into each other (grow, grow, shrink in half a second), and read as the
        // animation restarting
        // (a time counts only on the timeline it was recorded on: the player builds each beat on its own
        // timeline from 0, but a seek rebuilds everything before it on one long one, and a recap's payoff on
        // an object from scene 3 waited five minutes into a beat for its scene-3 entrance)
        const landed = Math.max(...(o.type === "math" ? [o, ...o.terms.values()] : [o]).map((m) =>
          Math.max(m.enterTl === tl ? m.enterEnd ?? 0 : 0, m.revealTl === tl ? m.revealEnd ?? 0 : 0)));
        t = Math.max(t, landed - 9 * FR); // an entrance eases out: by here it has visibly settled
        tl.to(o.inner, { scale: 1.06, duration: 0.28, ease: "sine.out", transformOrigin: "50% 50%" }, t);
        tl.to(o.inner, { scale: 1, duration: 0.5, ease: "sine.inOut" }, t + 0.28);
        if (o.shape) tl.to(o.shape, { attr: { fill: real(o.dot ? colorVar(pc) : `var(--m-${pc}-soft)`) }, duration: 0.35, ease: "power2.out" }, t);
        if (o.type === "icon") { o.c = pc; tl.to(o.artGrid, { attr: { stroke: real(colorVar(pc)) }, duration: 0.35, ease: "power2.out" }, t); this._gesture(tl, o, t); }
        for (const m of o.type === "math" ? [...o.terms.values()] : [o]) if (m.halo) this._glowTo(tl, m, GLOW, t, 0.3);
        this._mark(tl, o, pc, t + 0.08);
        return t + 0.65; // the narration may go on once the mark is drawn (it holds and fades over what follows)
      }
      case "exit": {
        // a composite's parts are objects of their own (an equation's terms, an array's slots and
        // values, a code block's lines, a tree's nodes and edges): exiting only the container
        // left them on screen, under whatever came next
        const ref = this.objs.get(a.id);
        const os = ref?.type === "treeref" && !ref.removed
          ? [ref, ...ref.members.map((m) => this.objs.get(m)).filter((m) => m && !m.removed)]
          : this._resolve(a.id).flatMap((o) => this._group(o.id)?.parts || [o]);
        if (!os.length) { this._warn(a, "nothing by that id is on screen"); return t; }
        this._glide = PITCH.leave; // it shrinks away
        const drawn = this._intoExits?.has(a); // the add on this word turns it into the new thing (_grow)
        for (const o of new Set(os)) {
          if (o.type !== "treeref" && !drawn) this._exit(tl, o, t); // its g is its first node's, exited with the members
          o.removed = true; o.goneAt = t;
        }
        // what was attached to them goes too: a pointer at a removed box, a line to a removed node
        // (left behind, it pointed at empty space)
        for (const x of this.objs.values()) {
          if (x.removed) continue;
          const gone = (id) => this.objs.get(id)?.removed;
          if ((x.type === "pointer" && gone(x.at ?? x.target)) || (x.type === "edge" && (gone(x.from) || gone(x.to)))) { this._exit(tl, x, t); x.removed = true; }
        }
        return t + DUR.standard;
      }
      default:
        this._warn(a, `the engine has no "${a.do}" action`);
        return t;
    }
  }

  // What `target` was still doing at `t` ends there. An entrance outlasts an exit that starts just after
  // it, so an equation's "= 2", replaced on the next word, came back once it had left and stayed.
  _cutShort(tl, target, t) {
    for (const tw of tl.getTweensOf(target)) {
      if (tw.targets().length > 1) continue; // it moves other things too
      const at = tw.startTime();
      if (at >= t) tw.kill();
      else if (at + tw.duration() > t) tw.duration(t - at);
    }
  }

  _exit(tl, o, t) {
    if (o.marks?.length) tl.to(o.marks, { opacity: 0, duration: 8 * FR, ease: "power1.in" }, t); // its payoff mark goes with it
    const target = o.type === "edge" || o.type === "arrow" ? o.g : o.inner;
    // its words stop holding their place as they go: "30 bytes", put where "10 + 20" was leaving, was pushed down into the folder
    const said = this.labels.filter((x) => target?.contains?.(x.content));
    if (said.length) tl.set(said, { going: 1 }, t);
    this._cutShort(tl, target, t);
    tl.to(target, { scale: 1.06, duration: 4 * FR, ease: "power1.out", transformOrigin: "50% 50%" }, t); // anticipation
    tl.to(target, { scale: 0, opacity: 0, duration: 10 * FR, ease: EASE.exit }, t + 4 * FR);
  }

  // ------------------------------------------------------------ scenes

  // The camera moves to the scene's region. With a heading, it's a section break: the heading
  // whips through in kinetic type while parallax layers slide. Returns the timeline end time.
  // Once the camera has left a scene, its objects are off screen for good (a later scene makes its
  // own, see _retire), but they were still drawn every frame, glow filters and all: by the end of a
  // long video, or after a jump there, thousands of elements, and playback stuttered. They're hidden
  // on the timeline itself, so seeking back (a rebuild) and the export's frame-by-frame seek still
  // see them where they belong; visibility, not display, keeps their geometry for the layout check.
  _stowBehind(tl, si, at) {
    // an object a later scene still refers to (moves, focuses, morphs) stays as it is
    this._refs ||= sceneRefs(this.video || { scenes: [] });
    const uses = this._refs.slice(si), named = (id) => uses.some((r) => mentions(r.used, id));
    // a tree's nodes go by their own ids, so naming the tree names them all
    const kept = new Set([...this.objs.values()].filter((o) => o.type === "treeref" && !o.removed && named(o.id)).flatMap((o) => o.members || []));
    const later = (o) => kept.has(o.id) || named(o.id);
    const behind = [...this.objs.values()].filter((o) => o.g && o.scene < si && o.type !== "treeref" && !o.stowed && !later(o));
    if (!behind.length) return;
    for (const o of behind) o.stowed = true;
    tl.set(behind.map((o) => o.g), { visibility: "hidden" }, at);
  }

  // Seek a timeline to `time` in one jump (the player's skip). Every glow that came on along the way
  // used to fit its region as it started, each a layout read between writes: over seven hundred in a
  // long video. Here they wait, and only the glows still lit at `time` are fitted.
  seekQuietly(tl, time) {
    this._deferGlow = new Set();
    try { tl.seek(time, false); }
    finally {
      const lit = [...this._deferGlow].filter((o) => o.halo && getComputedStyle(o.halo).visibility !== "hidden");
      this._deferGlow = null;
      for (const o of lit) this._fitGlow(o);
    }
  }

  enterScene(tl, si, t = 0, { instant = false } = {}) {
    this._settle(tl, t, true);
    this.camAimed = false;
    const prev = this.scene;
    this.scene = si;
    const r = region(si);
    // the focus state belongs to the scene that's ending (objects stowed behind earlier scenes are out
    // of sight for good: resetting each of them at every scene grew as objects times scenes)
    for (const o of this.objs.values()) if (o.g && o.type !== "treeref" && !o.stowed) tl.set(o.g, { opacity: 1 }, t);
    for (const o of this.objs.values()) if (o.halo && !o.stowed) this._glowTo(tl, o, 0, t, 0);
    this.focused.clear(); this.focusIds = [];
    if (instant || si === 0 && prev === 0) {
      const { seat, view } = this._opening(si);
      this.aim = seat; this.shotView = view; this.shotIds = []; this.framed = null; this.camAimed = view !== "top"; this.dove = null; this.sunAt = null;
      this._dress(tl, si, t, 0);
      tl.set(this.cam, { ...seat, onComplete: () => this.applyCam() }, t);
      tl.call(() => this.applyCam(), null, t);
      this._stowBehind(tl, si, t);
      return t;
    }
    const heading = this.video?.scenes?.[si]?.heading || "";
    this.events.push({ at: t, beat: -1, do: "section", ids: [], word: heading });
    if (this.sfx) tl.call(this.sfx, ["section"], t);
    if (this.lower) this._dropLower(tl, t);
    this.dove = null; this.sunAt = null;
    const land = this._flight(tl, si, t, heading);
    this._stowBehind(tl, si, land - 0.35); // the last drawing is in sight, lying on the ground, until we land
    return land;
  }
}

// ---------------------------------------------------------------- what refers to what

// Per scene, the ids its actions make (an add's object and the ids nested in it, a math action's
// terms) and the ids they name: the fields that point at an object (id, ids, on, from, to, target,
// array, objs, a camera's focus). Text, colors and sizes are never read as ids ("c1" is a color).
const REF_KEYS = ["id", "ids", "on", "array", "objs", "focus", "target", "from", "to", "obj"];
export function sceneRefs(video) {
  const strings = (v, out) => { if (typeof v === "string") out.add(v); else if (Array.isArray(v)) v.forEach((x) => strings(x, out)); };
  const nestedIds = (v, out) => {
    if (Array.isArray(v)) v.forEach((x) => nestedIds(x, out));
    else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) k === "id" && typeof x === "string" ? out.add(x) : nestedIds(x, out);
  };
  return (video.scenes || []).map((sc) => {
    const made = new Set(), used = new Set();
    for (const b of sc.beats || []) for (const a of b.actions || []) {
      if (a.do === "add" && a.obj && typeof a.obj === "object") {
        nestedIds(a.obj, made);
        for (const k of ["on", "from", "to", "target"]) strings(a.obj[k], used);
        for (const k of REF_KEYS) if (k !== "obj") strings(a[k], used);
      } else {
        for (const k of REF_KEYS) strings(a[k], used);
        nestedIds(a.terms, made);
      }
    }
    return { made, used };
  });
}
// whether an id is among the strings used, or another part of the same thing is: "m6.rhs" of "m6", and
// "row[5]" when only "row" or "row[4]" is named (the blocks nobody named were hidden from a row that went on)
export function mentions(used, id) {
  const whole = (x) => String(x).split(/[[#:.]/)[0], base = whole(id);
  for (const u of used) if (u === id || whole(u) === base) return true;
  return false;
}
// Whether the picture in scene `si` can be built from that scene on: no object an earlier scene made
// is named again from here (and not made anew here). One that is stays drawn where it was, and can
// still show at the edge of the frame (_stowBehind keeps it), so then the whole video is built.
export function standsAlone(video, si) {
  if (si <= 0) return true;
  const refs = sceneRefs(video), earlier = new Set();
  refs.slice(0, si).forEach((r) => r.made.forEach((id) => earlier.add(id)));
  const remade = refs[si].made;
  for (const id of earlier) if (!remade.has(id) && refs.slice(si).some((r) => mentions(r.used, id))) return false;
  return true;
}

// ---------------------------------------------------------------- timing helpers

// Does a counter's new label rename its caption ("levels, 2 ways" to "levels, 100 ways", "cost" to
// "objective"), rather than say what the number becomes ("15" steps to "under 2n", "30" to "V(V−1)")?
export function renames(was, now) {
  const words = (s) => String(s).toLowerCase().match(/\p{L}{2,}/gu) || [];
  return words(now).some((w) => words(was).includes(w)) || !/[\d()^²×+−=≤≥<>]|(^|\s)[a-z](\s|$)/iu.test(now);
}
const norm = (w) => w.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");

// An equation is laid out as separate terms so they can move, and a term like "+1" or "T(n)=" was
// typeset on its own: TeX read the + as a sign stuck to the 1 and gave = no space after it, while
// the fixed gap between terms fell on the other side ("1 +1 +n"). A term that starts with an
// operator after a finished term gets "{}" before it, one that ends with an operator before the next
// term gets "{}" after it, so TeX spaces the operator evenly on both sides, and the gap there goes
// (tight). A minus right after another operator ("= -3") stays a sign.
const OP = "[+\\-=<>−]|\\\\(?:cdot|times|pm|mp|le|leq|ge|geq|ne|neq|approx|equiv|in|notin|to|div|sim|cup|cap|subset|subseteq|lt|gt)(?![A-Za-z])";
const LEADS = new RegExp(`^\\s*(?:${OP})`), ENDS = new RegExp(`(?:${OP})\\s*$`), ONLY = new RegExp(`^\\s*(?:${OP})\\s*$`);
function spaceOps(terms) {
  terms = terms.map((t) => ({ ...t, tex: oneSlash(t.tex ?? "") }));
  const out = terms.map((t) => ({ ...t }));
  out.forEach((t, i) => {
    const tex = String(t.tex ?? "");
    if (ONLY.test(tex)) return; // a bare "=" or "+": the gaps on either side space it
    const next = terms[i + 1];
    if (i > 0 && LEADS.test(tex) && !ENDS.test(String(terms[i - 1].tex ?? ""))) { t.tex = `{}${tex}`; t.tight = true; }
    if (next && ENDS.test(tex) && !LEADS.test(String(next.tex ?? ""))) { t.tex = `${t.tex}{}`; out[i + 1].tight = true; }
  });
  return out;
}

// things simple enough to turn into one another (an exit and an add on the same word: _grow)
const MORPHS = new Set(["box", "node", "text", "title"]);

// A list being shown: three or more things of one kind added together (boxes, labels, dots). They
// come in one at a time, each with the step tik, like an array building. Lines and the values that
// ride inside a box ("a#0") aren't items of their own.
function listOf(objs) {
  const items = objs.filter((o) => o && !["edge", "arrow", "treeref", "pointer", "caption", "title"].includes(o.type) && !/#\d+$/.test(o.id));
  const count = {};
  for (const o of items) count[o.type] = (count[o.type] || 0) + 1;
  return new Set(items.filter((o) => count[o.type] >= 3));
}

// Matching words on screen to words in the narration: numbers as the narrator says them ("4" is
// "four"), and a word matches its plural or other simple endings ("input" in "inputs").
const NUMBER_WORDS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(" ");
const TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split(" ");
const SKIP_WORDS = new Set(["a", "an", "the", "of", "to", "and", "or", "in", "on", "is", "are", "by", "for", "with"]);
// up to 99, run together the way norm() leaves a spoken "thirty-one": "31" is "thirtyone"
function spokenKey(w) {
  const k = norm(String(w));
  if (!/^\d+$/.test(k) || Number(k) > 99) return k;
  const n = Number(k);
  return n < 20 ? NUMBER_WORDS[n] : TENS[Math.floor(n / 10)] + (n % 10 ? NUMBER_WORDS[n % 10] : "");
}
function sameWord(said, shown) {
  if (!said || !shown) return false;
  if (said === shown) return true;
  const [short, long] = said.length < shown.length ? [said, shown] : [shown, said];
  return short.length >= 4 && long.startsWith(short) && long.length - short.length <= 3;
}

// Word start times (s) for a narration when the voice gave none: ~150 words/min, longer words
// and punctuation take longer.
export function estimateWords(narration, wpm = 150) {
  const words = narration.split(/\s+/).filter(Boolean);
  const weight = (w) => 1 + w.length * 0.35 + (/[.!?]["')]?$/.test(w) ? 2.2 : /[,;:—]$/.test(w) ? 1.1 : 0);
  const total = words.reduce((a, w) => a + weight(w), 0) || 1;
  const duration = (words.length / wpm) * 60 + 0.25;
  let acc = 0;
  const starts = words.map((w) => { const s = (acc / total) * duration; acc += weight(w); return s; });
  return { starts, duration };
}

// The index of the narration word an `at` phrase starts on (-1 when it isn't there).
export function atIndex(words, at) {
  const phrase = String(at || "").split(/\s+/).map(norm).filter(Boolean);
  for (let i = 0; phrase.length && i + phrase.length <= words.length; i++) if (phrase.every((p, k) => words[i + k] === p)) return i;
  return phrase.length ? words.indexOf(phrase[0]) : -1;
}

// When each narration word starts, in seconds: the voice's own timings when it gave them, else an
// estimate stretched over the clip's real length. (Qwen and a VoiceStudio line not yet timed give
// none; an empty list made every action fire at the start of its line.)
export function spokenStarts(narration, timing) {
  narration = narration || "";
  const n = narration.split(/\s+/).filter(Boolean).length;
  if (timing?.starts?.length === n) return timing.starts;
  const est = estimateWords(narration);
  const k = timing?.duration ? timing.duration / est.duration : 1;
  return est.starts.map((s) => s * k);
}

// When each action fires: the first word of its `at` phrase, plus an optional offset.
export function actionTimes(beat, starts) {
  const words = (beat.narration || "").split(/\s+/).filter(Boolean).map(norm);
  return (beat.actions || []).map((a) => {
    if (!a.at) return NaN;
    let at = atIndex(words, a.at);
    if (at < 0) return NaN;
    // emphasis lands when the point is made: on the last word of its phrase, not the first
    if (a.do === "payoff") at = Math.min(words.length - 1, at + String(a.at).split(/\s+/).filter(Boolean).length - 1);
    return Math.max(0, (starts[at] ?? 0) + Number(a.offset || 0));
  });
}

export const POST_REVEAL = 0.3; // a breath after the payoff's mark is drawn, before the next line
export const SCENE_GAP = 0.25;
