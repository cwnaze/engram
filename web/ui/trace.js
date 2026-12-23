// The trace: every lesson's own figure, plotted like a harmonograph's and seeded by the lesson's id,
// so a lesson looks the same everywhere it appears. It is inked in three passes, one per phase
// finished and each in its own color; while the lesson's practice cards are due, the inked line thins, and in the large figure
// breaks up into dashes. Nothing about it is decorative data: passes come from the lesson's finished
// phases, wear from its cards.

const NS = "http://www.w3.org/2000/svg";
const TAU = Math.PI * 2;
const PERIODS = 3; // turns of the slow oscillator per pass: each pass is a band of three strands
const REACH = [1, 0.75, 0.5]; // how far out each pass swings
export const PASSES = 3;

// [a, b, c]: the frequencies across, down and in depth. Small whole ratios close into figures.
// Never one to one: that's a plain ring, and the weave is the point.
const RATIOS = [[1, 2, 1], [2, 3, 1], [3, 2, 2], [1, 3, 2], [2, 1, 3], [3, 4, 1], [3, 1, 2], [1, 2, 3], [4, 3, 1], [2, 3, 3], [3, 2, 3], [3, 2, 1]];

function hash(s) {
  let h = 2166136261;
  for (const c of String(s)) { h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); }
  h ^= h >>> 15; h = Math.imul(h, 2246822507); h ^= h >>> 13;
  return h >>> 0;
}

const specs = new Map();
function spec(seed) {
  let s = specs.get(seed);
  if (!s) {
    const n = hash(seed), r = (k) => ((n >>> k) % 997) / 997;
    const [a, b, c] = RATIOS[n % RATIOS.length];
    // Every pi/b of phase the figure folds onto a single stroke; rest it well away from there.
    const fold = Math.PI / b, flat = Math.PI / 2 - (a * Math.PI) / (2 * b);
    s = { a, b, c, phase: flat + fold * (0.3 + r(5) * 0.3), depth: r(9) * TAU, spread: fold * (0.03 + r(13) * 0.03), band: 0.055 + r(17) * 0.035,
      turn: (0.07 + r(19) * 0.07) * (n & 1 ? 1 : -1) };
    specs.set(seed, s);
  }
  return s;
}

const D = (v) => Math.round(v * 10) / 10;

// One pass as path data in a 0..200 box. `yaw` and `pitch` turn the figure in space (radians); at
// 0, 0 it lies flat, seen from straight above. `upto` (0..1) plots only the first part of the pass.
export function passPath(seed, pass, { yaw = 0, pitch = 0, upto = 1, reach = 94 } = {}) {
  const s = spec(seed);
  const total = PERIODS * TAU, whole = upto >= 1;
  const steps = Math.max(3, Math.round(PERIODS * Math.max(28, 13 * Math.max(s.a, s.b)) * upto)); // curves join the points, so a few per swing do
  const ct = Math.cos(s.turn * (pass - 1)), st = Math.sin(s.turn * (pass - 1)); // each band sits a few degrees on from the last
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  let d = "", px = 0, py = 0, nx = 0, ny = 0;
  for (let i = 0; i <= steps; i++) {
    // The swing and the phase breathe once over the pass and come back, so the line ends where it began.
    const u = (i / steps) * upto, t = u * total, breath = u * TAU;
    const amp = REACH[pass] * (1 - (s.band * (1 - Math.cos(breath))) / 2);
    const x0 = amp * Math.sin(s.a * t + s.phase + s.spread * Math.sin(breath)), y0 = amp * Math.sin(s.b * t);
    const x = x0 * ct - y0 * st, y = x0 * st + y0 * ct, z = 0.8 * amp * Math.cos(s.c * t + s.depth);
    const x1 = x * cy + z * sy, z1 = z * cy - x * sy;
    const X = 100 + reach * x1, Y = 100 + reach * (y * cp - z1 * sp);
    if (!i) { if (!whole) d = `M${D(X)} ${D(Y)}`; }
    else if (whole && i === 1) d = `M${D((px + X) / 2)} ${D((py + Y) / 2)}`; // a whole pass is one closed loop
    else if (i === 1) d += `L${D((px + X) / 2)} ${D((py + Y) / 2)}`;
    else d += `Q${D(px)} ${D(py)} ${D((px + X) / 2)} ${D((py + Y) / 2)}`;
    if (i === 1) { nx = X; ny = Y; }
    px = X; py = Y;
  }
  if (whole) return d + `Q${D(px)} ${D(py)} ${D((px + nx) / 2)} ${D((py + ny) / 2)}Z`; // (the last point is the first)
  return d + `L${D(px)} ${D(py)}`;
}

export const figure = (seed, opts) => Array.from({ length: PASSES }, (_, k) => passPath(seed, k, opts));

const svg = (tag, attrs) => { const el = document.createElementNS(NS, tag); for (const k in attrs) if (attrs[k] != null) el.setAttribute(k, attrs[k]); return el; };

// What a lesson's trace shows: passes inked (phases finished), and how much of it holds (the share of
// its cards that aren't due). Until its cards have been practiced there is nothing to fade.
export function traceOf(lesson, phases = ["visualize", "guided", "practice"]) {
  const done = phases.map((p) => (lesson.done || []).includes(p));
  const passes = lesson.youtube ? 0 : done.filter(Boolean).length;
  const cards = lesson.srs?.cards || 0;
  return { done, passes, hold: done[2] && cards ? 1 - (lesson.srs.due || 0) / cards : 1 };
}

export function traceLabel({ passes, hold }) {
  if (!passes) return "Not started";
  const n = passes === PASSES ? "All three phases done" : `${passes} of 3 phases done`;
  return hold >= 1 ? n : hold > 0 ? `${n}, some cards due` : `${n}, all its cards are due`;
}

const mini = new Map(); // seed -> three paths, for the many small figures on a page

// A still figure. `next` marks the first pass not yet inked as the one to do.
export function traceSvg(seed, state, { cls = "", label = "", next = false } = {}) {
  let paths = mini.get(seed);
  if (!paths) mini.set(seed, paths = figure(seed));
  const el = svg("svg", { class: `trace ${cls}`.trim(), viewBox: "0 0 200 200", "data-trace": seed, ...(label ? { role: "img", "aria-label": label } : { "aria-hidden": "true" }) });
  const first = state.done.indexOf(false);
  for (let k = PASSES - 1; k >= 0; k--) {
    const inked = state.done[k];
    if (!inked && !(k === first)) continue; // passes further off aren't drawn at all in a small figure
    el.append(svg("path", { d: paths[k], class: `pass b${k} ${inked ? "inked" : next ? "next" : "open"}`, pathLength: inked ? 1 : null,
      style: inked ? `--hold:${state.hold.toFixed(2)};--k:${k}` : null }));
  }
  return el;
}

// The table's large figure: plotted live, turning in space until it settles flat.
export class TraceFigure {
  constructor(seed, state, { label = "" } = {}) {
    this.seed = seed; this.state = state;
    this.view = { yaw: 0, pitch: 0 };
    this.ink = state.done.map((d) => (d ? 1 : 0));
    this.el = svg("svg", { class: "trace trace-lg", viewBox: "0 0 200 200", "data-trace": seed, role: "img", "aria-label": label || traceLabel(state) });
    this.first = state.done.indexOf(false);
    this.ghosts = []; this.inks = [];
    for (let k = PASSES - 1; k >= 0; k--) {
      this.ghosts[k] = svg("path", { class: `pass b${k} ${k === this.first ? "next" : "open"}` });
      this.inks[k] = svg("path", { class: `pass b${k} inked`, style: `--hold:${state.hold.toFixed(2)};--k:${k}`, "data-fading": state.done[k] && state.hold < 1 ? "" : null });
      this.el.append(this.ghosts[k], this.inks[k]);
    }
    this.preview = svg("path", { class: `pass b${Math.max(0, this.first)} preview` });
    this.el.append(this.preview);
    this.shown = 0; // how much of the next pass the preview has plotted
    this.draw();
  }

  draw() {
    const { yaw, pitch } = this.view;
    for (let k = 0; k < PASSES; k++) {
      const upto = this.ink[k];
      this.ghosts[k].setAttribute("d", upto >= 1 ? "" : passPath(this.seed, k, { yaw, pitch }));
      this.inks[k].setAttribute("d", upto > 0 ? passPath(this.seed, k, { yaw, pitch, upto }) : "");
    }
    this.preview.setAttribute("d", this.shown > 0 && this.first >= 0 ? passPath(this.seed, this.first, { yaw, pitch, upto: this.shown }) : "");
  }

  // Arriving: stood up on the table, plotted pass by pass, then the eye rises until it lies flat.
  arrive({ duration = 1.5 } = {}) {
    const g = window.gsap;
    if (!g) return;
    this.tl?.kill();
    const want = this.state.done.map((d) => (d ? 1 : 0));
    this.view = { yaw: -1.15, pitch: -1.05 }; this.ink = want.map(() => 0);
    this.draw();
    const tl = this.tl = g.timeline({ onUpdate: () => this.draw() });
    tl.to(this.view, { yaw: 0, pitch: 0, duration, ease: "power3.inOut" }, 0);
    want.forEach((w, k) => { if (w) tl.to(this.ink, { [k]: 1, duration: duration * 0.62, ease: "power2.out" }, k * duration * 0.17); });
    return tl;
  }

  // A pass is finished: ink it.
  layPass(k, { duration = 1.1 } = {}) {
    const g = window.gsap;
    this.shown = 0; this.state.done[k] = true;
    if (!g) { this.ink[k] = 1; return this.draw(); }
    this.ink[k] = 0;
    return g.to(this.ink, { [k]: 1, duration, ease: "power2.inOut", onUpdate: () => this.draw() });
  }

  // What the next session adds, shown while the button that starts it is pointed at.
  previewNext(on) {
    const g = window.gsap;
    if (this.first < 0 || !g || (this.tl && this.tl.progress() < 1)) return;
    this.pv?.kill();
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { this.shown = on ? 1 : 0; return this.draw(); }
    this.pv = g.to(this, { shown: on ? 1 : 0, duration: on ? 0.75 : 0.25, ease: on ? "power2.out" : "power2.in", onUpdate: () => this.draw() });
  }

  // Leaning away as the page scrolls past it (0 at rest, 1 gone).
  lean(p) {
    if (this.tl && this.tl.progress() < 1) return; // still arriving
    this.view.pitch = -0.95 * p; this.view.yaw = 0.5 * p;
    this.draw();
  }

  // Where a pass can be pointed at from the right along the row `y` (0..200): the farthest it reaches there.
  anchor(k, y) {
    const pts = [...passPath(this.seed, k).matchAll(/([\d.-]+) ([\d.-]+)/g)].map((m) => [Number(m[1]), Number(m[2])]);
    let far = 100;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1], [x1, y1] = pts[i];
      if ((y0 - y) * (y1 - y) <= 0 && y0 !== y1) far = Math.max(far, x0 + ((x1 - x0) * (y - y0)) / (y1 - y0));
    }
    return far;
  }

  stop() { this.tl?.kill(); this.pv?.kill(); }
}
