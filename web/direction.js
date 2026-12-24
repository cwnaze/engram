// Direction for the video engine: the camera work, lighting and staging that make a video feel shot
// rather than laid out. motion.js draws and moves the flat things; stage3d.js renders the 3D ones; this
// decides how they're seen and how one turns into the other. Motion extends it, so `this` is the engine.
//
// The shots exist to teach. A physical thing comes first and its diagram grows out of it (concrete to
// abstract, one continuous move), a section or a shadow shows where a drawing comes from, a crowd shows
// how many. The rules for when to use which are in engram/video.py.
/* global gsap */
import { TYPES_3D, SETS } from "./stage3d.js";

const FR = 1 / 30, U = 100;
const FLAT = { tilt: 0, az: 0, roll: 0, h: 0, dist: 1, lamp: 1 };
const NS = "http://www.w3.org/2000/svg";
const el = (tag, attrs, parent) => { const n = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs)) if (v != null) n.setAttribute(k, v); parent?.append(n); return n; };
const num = (v, d) => (Number.isFinite(Number(v)) && v !== "" && v != null ? Number(v) : d);
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));

// Where the camera can stand. tilt: 0 is straight down, 90 is along the ground. fill: how much of the
// frame what it's looking at takes up.
export const VIEWS = {
  top: { tilt: 0, fill: 0.74 },
  high: { tilt: 36, fill: 0.8, turn: -8 },
  table: { tilt: 57, fill: 0.78, turn: -16 },
  low: { tilt: 75, fill: 0.8, turn: 13, lamp: 0.85 },
  close: { tilt: 62, fill: 1, turn: 21, lamp: 0.7 },
  wide: { tilt: 66, fill: 0.44, turn: -24, lamp: 1.4 },
};
// each set's own light: long evening shadows in a field, a spot from overhead on a stage
const LIGHT = { table: [-38, 52], space: [-70, 34], field: [-64, 25], city: [-48, 36], stage: [-14, 70] };
// a short: the middle its storyboard is written around, and the clear space its pictures have (engram/shorts.py)
const TALL = { x: 480, y: 760, top: 130, bottom: 1310 };
const CLEAR = 1350; // the lowest a short's picture reaches before the camera makes room (its captions start at 1385)
const FROM = { left: -90, right: 90, back: 0, front: 180, top: null };

export class Direction {
  // ------------------------------------------------------------ small tools for the stage

  c4Name(c) { return ["c1", "c2", "c3", "c4", "muted", "bone", "ink"].includes(c) ? c : null; }
  hudLabel(text, o) {
    const g = el("g", { class: "m-name", "data-name": o.id }, this.names);
    g.style.visibility = "hidden";
    this._free(this._label(g, String(text), 40, "var(--m-ink)", 650));
    return g;
  }
  _set3(o, tl, t, vars, duration = 0.6, ease = "power3.out") { tl.to(o.k3, { ...vars, duration, ease }, t); return t + duration; }
  _solo(id) { return this._resolve(id)[0] || null; }
  _threes(o) { return o?.type === "row3" ? o.slots.map((s) => this.objs.get(s)).filter((x) => x && !x.removed) : o?.three ? [o] : []; }

  // ------------------------------------------------------------ making the 3D things

  _create3d(spec, p) {
    if (spec.type === "blocks" || spec.type === "bars3") return this._createRow(spec, p);
    const sp = spec.on != null ? this.objs.get(spec.on) : null;
    if (sp?.type === "space") { // coordinates in those axes, z up; the thing's stand-in sits where it meets the ground
      const w = this.pos(sp.id);
      p = { x: w.x, y: w.y };
      if (spec.type === "point3") { const a = spec.at3 || spec.xyz || [spec.x, spec.y, spec.z]; p = { x: w.x + num(a[0], 0) * sp.unit, y: w.y - num(a[1], 0) * sp.unit }; spec = { ...spec, z3: (num(a[2], 0) * sp.unit) / U }; }
    }
    if (!sp) p = this._besideProps(spec, p);
    const o = this._base(spec, p);
    o.z3 = spec.z3 || 0;
    this.stage.create(o);
    if (spec.up != null && o.k3) o.k3.up = o.up3 = num(spec.up, 0); // held or hung this high off the ground
    if (spec.label) o.name3 = this.hudLabel(spec.label, o);
    if (o.name3) o.k3.name = 0;
    if (!this.stage.ok) this._flatStandIn(o, spec);
    return [o];
  }

  // Two props laid out one below the other in a tall frame stand one behind the other once the camera leans, and
  // the near one hid the far one's feet and name (a wallet sat on a safe). The far one goes left, the near one right.
  _besideProps(spec, p) {
    const { w: W, h: H } = this.frame;
    if (H <= W || spec.type !== "prop" || spec.x == null || spec.y == null || spec.up != null) return p;
    const live = new Map(); let shift = 0;
    for (const a of (this.video?.scenes?.[this.scene]?.beats || []).flatMap((b) => b.actions || [])) {
      if (a.do === "exit" || a.do === "move" || a.do === "become") live.delete(a.id);
      if (a.do !== "add") continue;
      for (const o of a.objs || [a.obj]) if (o?.type === "prop" && o.x != null && o.y != null && o.on == null && o.up == null) live.set(o.id, o);
      const all = [...live.values()];
      if (all.length < 2 || all.length > 3 || !all.some((o) => o.id === spec.id && o.x === spec.x && o.y === spec.y)) continue;
      const row = all.sort((q, s) => q.y - s.y), far = row[0], near = row.at(-1), size = (num(far.size, 300) + num(near.size, 300)) / 2;
      if (row.some((o) => Math.abs(o.x - far.x) > size * 0.3) || near.y - far.y < size * 0.8 || near.y - far.y > size * 2.4) continue;
      const by = Math.min(size * 0.56, W / 2 - size / 2 - 20);
      if (spec.id === far.id) shift = -by; else if (spec.id === near.id) shift = by;
    }
    return shift ? { ...p, x: p.x + shift } : p;
  }

  // No WebGL on this machine: its picture or its name, drawn flat, so the lesson still makes sense.
  _flatStandIn(o, spec) {
    const r = Math.min(o.w, o.h, 260) / 2;
    o.shape = el("rect", { x: -r, y: -r, width: r * 2, height: r * 2, rx: 20, fill: "var(--m-card)", stroke: "var(--m-muted)", "stroke-width": 4 }, o.inner);
    this._label(o.inner, String(spec.label || spec.model || spec.type).slice(0, 18), 34);
  }

  // A short name in a circle or a box, put among solid things seen from low down, lay flat on the ground
  // behind them and was never seen ("drop in cat"). It stands there as a block with the name on it.
  _stands(spec) {
    if (!["node", "box"].includes(spec.type) || !this.stage.ok || spec.on != null || !spec.label || String(spec.label).length > 5 || this._tilt() < 50) return false;
    const here = [...this.objs.values()].filter((o) => o.scene === this.scene && !o.removed && !o.hud && o.g && o.type !== "pointer");
    return spec.up != null || here.length > 0 && here.every((o) => o.three);
  }
  _standing(spec, p) {
    let w = Math.max(120, Math.min(200, spec.w || (spec.r || 60) * 2));
    // dropped into a basket or a box, it goes inside: at the spot it was given it stuck out through the side
    const into = spec.up != null && [...this.objs.values()].find((o) => o.type === "prop" && o.scene === this.scene && !o.removed && /basket|bowl|bag|bucket|bin|box|crate/.test(o.spec.model || "") && Math.hypot(p.x - this.pos(o.id).x, p.y - this.pos(o.id).y) < o.w * 0.75);
    if (into) { const c = this.pos(into.id); w = Math.min(w, into.w * 0.27); p = { x: c.x + Math.sign(p.x - c.x) * w * 0.62, y: c.y }; }
    const b = this._base({ ...spec, type: "block", w, value: spec.label, high: null }, p);
    this.stage.create(b);
    if (spec.up != null) b.k3.up = b.up3 = num(spec.up, 0);
    return [b];
  }

  _createRow(spec, p) {
    const bars = spec.type === "bars3", vals = spec.values || [], n = vals.length || 1;
    const cell = num(spec.cell, bars ? 110 : 124), gap = num(spec.gap, bars ? 70 : cell < 60 ? 2 : 14), step = cell + gap, w = n * cell + (n - 1) * gap;
    const o = this._base({ ...spec, type: "row3" }, p);
    Object.assign(o, { c: { ...p }, w, h: cell, cell, step, slots: [], vals: vals.map(String), kind3: spec.type, high: 0 });
    const top = Math.max(1e-9, ...vals.map((v) => Math.abs(num(v, 0)))), tall = num(spec.h, 420);
    o.scale3 = tall / top;
    const made = [o];
    vals.forEach((v, i) => {
      const x = spec.x - w / 2 + cell / 2 + i * step, id = `${spec.id}[${i}]`;
      const color = spec.colors?.[i] || spec.color;
      const b = this._base({ type: bars ? "bar" : "block", id, x, y: spec.y, w: cell, value: v, color, high: bars ? Math.max(4, Math.abs(num(v, 0)) * o.scale3) : num(spec.high, null) }, { x: p.x - w / 2 + cell / 2 + i * step, y: p.y });
      this.stage.create(b);
      if (bars) { const t = spec.labels?.[i]; if (t != null && t !== "") { b.name3 = this.hudLabel(t, b); b.k3.name = 0; } }
      o.high = Math.max(o.high, b.high || 0);
      o.slots.push(id); made.push(b);
    });
    o.inner.style.display = "none";
    return made;
  }

  // A flat box to `k` times its own length, about its middle: a bar halving (it used to stay as it was).
  _stretchBox(tl, o, k, t) {
    o.long ||= o.w;
    const w = Math.max(12, o.long * k), h = o.h;
    tl.to(o.shape, { attr: { x: -w / 2, width: w, rx: Math.min(18, w / 3, h / 3) }, duration: 0.67, ease: "power4.out", onUpdate: () => this._fitGlow(o) }, t); // (a move's own time and ease: shrinking as it slides, it stays in frame)
    o.w = w;
    return t + 0.67;
  }

  // How each arrives says what it is: a thing is put down, a column grows, a surface rises out of the
  // ground, a vector is drawn from its tail, a crowd gathers.
  _enter3d(tl, o, at, objs) {
    if (!o.three) return at;
    const k = o.k3, type = o.type, set = this.set || "table";
    let d = 0.62, next = at + 3 * FR;
    tl.set(o.inner, { opacity: 1, scale: 1 }, at);
    const go = (from, to, dur, ease, when = at) => tl.fromTo(k, from, { ...to, duration: dur, ease, immediateRender: false }, when);
    if (type === "block") { next = at + 0.13; go({ lift: 300 }, { lift: 0 }, 0.36, "power2.in"); go({ rise: 1 }, { rise: 0.86 }, 0.06, "none", at + 0.36); go({ rise: 0.86 }, { rise: 1 }, 0.26, "back.out(3)", at + 0.42); }
    else if (type === "bar") { next = at + 0.14; const h = k.tall; go({ tall: 0.02 }, { tall: h }, d = 1.05, "expo.out"); }
    else if (type === "surface" || type === "space") go({ rise: 0.002 }, { rise: 1 }, d = 1.5, "power3.inOut");
    else if (type === "vector3" || type === "curve3") go({ draw: 0 }, { draw: 1 }, d = type === "curve3" ? 1.8 : 0.8, "power2.inOut");
    else if (type === "swarm") go({ form: 0 }, { form: 1 }, d = 1.9, "none");
    else if (type === "point3" || type === "plane3" || set === "space" || o.spec.enter === "grow") { tl.fromTo(o.inner, { scale: 0.02 }, { scale: 1, duration: d = 0.8, ease: "back.out(1.5)", immediateRender: false }, at); }
    else {
      // set down with a little weight: it falls, gives, and turns the last few degrees to face us
      next = at + 0.16;
      go({ lift: 420 }, { lift: 0 }, 0.42, "power2.in"); go({ turn: -38 }, { turn: 0 }, 1.0, "power3.out");
      go({ rise: 1 }, { rise: 0.88 }, 0.07, "none", at + 0.42); go({ rise: 0.88 }, { rise: 1 }, 0.36, "back.out(3.2)", at + 0.49);
      d = 0.86;
    }
    if (o.name3) go({ name: 0 }, { name: 1 }, 0.4, "power1.out", at + d * 0.7);
    o.enterAt = at; o.enterEnd = at + d; o.enterTl = tl;
    return next;
  }

  // A row of blocks put down where something solid stands by one of its ends: that steps to the row's side
  // (the coin the row was about stayed there, stuck through the first block).
  _stepAside(tl, spec, t) {
    if (spec.type !== "blocks" || spec.on != null || spec.up != null) return;
    const n = (spec.values || []).length || 1, cell = num(spec.cell, 124), w = n * cell + (n - 1) * num(spec.gap, cell < 60 ? 2 : 14), c = this.toWorld(spec.x, spec.y);
    for (const o of [...this.objs.values()]) {
      if (o.type !== "prop" || o.scene !== this.scene || o.removed || o.away || !o.g || o.up3) continue;
      const p = o.home || this.pos(o.id), dx = p.x - c.x, side = Math.sign(dx), x = num(spec.x, 0) + side * (w / 2 + o.w / 2 + 40);
      if (Math.abs(dx) < w * 0.25 || Math.abs(dx) > (w + o.w) / 2 - 20 || Math.abs(p.y - c.y) > (cell + o.w * 0.5) / 2 || x < 0 || x > this.frame.w) continue;
      this.direct(tl, { do: "move", id: o.id, x, y: num(spec.y, 0) + p.y - c.y }, t);
    }
  }

  // How far over the camera is leaning, counting a shot this beat has asked for but not framed yet.
  _tilt() { if (this._goingFlat) return 0; const next = this._shots?.at(-1)?.[0]; return next ? num(next.tilt, (VIEWS[this._viewOf(next)] || VIEWS.table).tilt) : this.aim?.tilt || 0; }

  // The view a shot gets. In a short, a drawing with nothing solid in it (and nothing solid still to come) is
  // looked at straight on: leaning over it turned its circles into flat ovals on a dark floor.
  _viewOf(a) {
    const view = VIEWS[a.view] ? a.view : "table";
    if (view === "top" || this.frame.h <= this.frame.w) return view;
    const ids = a.focus || a.ids || [], seen = ids.length ? ids.flatMap((id) => this._resolve(id)) : [...this.objs.values()].filter((o) => o.scene === this.scene && !o.removed && !o.hud);
    const flat = seen.length > 0 && seen.every((o) => !o?.three && o?.type !== "row3"), beats = this.video?.scenes?.[this.scene]?.beats || [], bi = beats.findIndex((b) => b.actions?.includes(a));
    return flat && bi >= 0 && !beats.slice(bi).some((b) => (b.actions || []).some((x) => (x.do === "add" ? x.objs || [x.obj] : x.do === "become" ? [x.obj] : []).some((o) => TYPES_3D.has(o?.type)))) ? "top" : view;
  }

  // Words added while the camera is low would lie on the ground, foreshortened, behind whatever stands
  // on it. They go up on the screen instead, in a stack at the top, and stay readable.
  // So do words the camera leans away from later in the same line: in on something else, it left them
  // lying at its feet, huge and cut off ("calls?").
  _standUp(tl, made, t, a = null) {
    const low = this._tilt() > 20, acts = this._beat?.src?.actions || [], next = acts.includes(a) ? acts.slice(acts.indexOf(a) + 1).find((x) => x.do === "shot") : null;
    const on = next?.focus || next?.ids || [], leans = on.length > 0 && num(next.tilt, (VIEWS[this._viewOf(next)] || VIEWS.table).tilt) > 20;
    if (!low && !leans) return;
    const { w: W, h: H } = this.frame;
    this.up = (this.up || []).filter((o) => !o.removed && o.scene === this.scene);
    // (what's too wide for one side stands in the middle, over everything: "500,000,000,000" ran across the phone beside it)
    const tall = H > W, side = (o) => { const x = num(o.spec.x, W / 2); return tall || (o.w || 0) > W * 0.3 ? 0 : x < W * 0.4 ? -1 : x > W * 0.6 ? 1 : 0; };
    // with nothing standing there and nothing solid still to come, they're the picture: in the middle, not up over an empty floor
    const WORDS = ["text", "caption", "title", "counter", "math"], beats = this.video?.scenes?.[this.scene]?.beats || [], bi = beats.findIndex((b) => b.actions?.includes(a));
    const later = bi < 0 ? [] : [...beats[bi].actions.slice(beats[bi].actions.indexOf(a)), ...beats.slice(bi + 1).flatMap((b) => b.actions || [])];
    const bare = low && bi >= 0 && ![...this.objs.values()].some((o) => o.scene === this.scene && !o.removed && !made.includes(o) && o.g && !WORDS.includes(o.type)) && !later.some((x) => x.do === "become" || x.do === "add" && (x.objs || [x.obj]).some((o) => o && !WORDS.includes(o.type)));
    for (const o of made) {
      if (!WORDS.includes(o.type) || o.spec?.on != null || (!low && on.includes(o.id))) continue;
      // the first gap down from the top that it fits in (counted as if they were packed, it landed on one that
      // had stayed lower down when the word above it left)
      let y = H * (bare ? 0.36 : H > W ? 0.13 : 0.11) + (o.h || 80) / 2;
      for (const x of this.up.filter((x) => x.side === side(o) && x.home).sort((p, q) => p.home.y - q.home.y)) if (Math.abs(x.home.y - y) < ((x.h || 80) + (o.h || 80)) / 2 + 20) y = x.home.y + ((x.h || 80) + (o.h || 80)) / 2 + 26;
      o.hud = true; o.side = side(o); this.up.push(o); this.wordy ||= !o.side;
      const cx = o.side ? (o.side < 0 ? 1 : -1) * Math.max(W * 0.17, (o.w || 200) / 2 + W * 0.05) + (o.side < 0 ? 0 : W) : W / 2;
      this.overlay.append(o.g);
      for (const x of this._group(o.id)?.parts || []) if (x !== o && x.g) { const p = this.pos(x.id), c = this.pos(o.id); x.hud = true; this.overlay.append(x.g); gsap.set(x.g, { x: cx + p.x - c.x, y: y + p.y - c.y }); }
      gsap.set(o.g, { x: cx, y }); o.home = { x: cx, y };
    }
  }

  // ------------------------------------------------------------ a number that counts

  _format(o, v) {
    const s = o.spec, dec = num(s.decimals, 0);
    const n = Number(v).toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec });
    return `${s.prefix || ""}${/^-[0.]+$/.test(n) ? n.slice(1) : n}${s.suffix || ""}`; // (on its way up from -1 it read "-0")
  }
  _createCounter(spec, p) {
    const o = this._base(spec, p), sized = (s) => ({ S: 58, M: 96, L: 150, XL: 220 }[s.size] || 150);
    // as wide as it will get: "8" placed at the side counted up to 1,073,741,824 and ran out of the frame
    const acts = (this.video?.scenes?.[this.scene]?.beats || []).flatMap((b) => b.actions || []);
    const widest = (s) => Math.max(...[num(s.to ?? s.value, 0), ...acts.filter((x) => x.do === "count" && x.id === s.id).map((x) => num(x.to, 0))].map((v) => this._textWidth(this._format({ spec: s }, v), sized(s), 750, "var(--m-display)"))) + 20;
    // two side by side are both set small enough to stand apart (it read "100,000,000997,823")
    const beside = this._tilt() > 20 ? [] : acts.flatMap((x) => x.do === "add" ? x.objs || [x.obj] : []).filter((s) => s?.type === "counter" && s.id !== spec.id && s.on == null && spec.on == null && Math.abs(num(s.y, 0) - num(spec.y, 0)) < 80 && s.x !== spec.x);
    // and one beside a circle is set small enough to stand clear of it ("60" covered half of A)
    const tall = sized(spec) * 1.15 / 2, near = this._tilt() > 20 || spec.on != null ? [] : [...this.objs.values()].filter((q) => q.type === "node" && !q.removed && !q.three && q.scene === this.scene).map((q) => {
      const h = this._home(q), dx = h ? Math.abs((h.x0 + h.x1) / 2 - p.x) : 0;
      return !h || h.y1 < p.y - tall || h.y0 > p.y + tall ? 1 : (dx - q.r - 24) / (widest(spec) / 2);
    }).filter((k) => k >= 0.55);
    const size = sized(spec) * Math.max(0.55, Math.min(1, ...near, ...beside.map((s) => (Math.abs(num(s.x, 0) - num(spec.x, 0)) - 90) / ((widest(s) + widest(spec)) / 2))));
    o.count = { v: num(spec.from, 0) }; o.to = num(spec.to ?? spec.value, 0);
    o.text = this._free(this._label(o.inner, this._format(o, o.to), size, `var(--m-${this.c4Name(spec.color) || "ink"})`, 750, "var(--m-display)"));
    o.text.classList.add("m-tabular"); // (set on its style, the font wouldn't survive being copied into a still)
    o.w = widest(spec) * size / sized(spec); o.h = size * 1.15;
    if (spec.label) { const t = this._label(o.inner, spec.label, 44, "var(--m-muted)", 600); t.setAttribute("y", size * 0.44 + 40); o.h += 60; o.sub = t; }
    o.say = () => { o.text.textContent = this._format(o, o.count.v); };
    return [o];
  }
  _countTo(tl, o, to, t, from = null) {
    const d = 1.5, vars = { v: to, duration: d, ease: "power3.out", onUpdate: o.say };
    if (from != null) tl.fromTo(o.count, { v: from }, { ...vars, immediateRender: false }, t); else tl.to(o.count, vars, t);
    o.to = to;
    return t + d;
  }
  _enterCounter(tl, o, at) {
    tl.fromTo(o.inner, { opacity: 0, scale: 0.9 }, { opacity: 1, scale: 1, duration: 0.5, ease: "expo.out", immediateRender: false }, at);
    o.enterEnd = this._countTo(tl, o, o.to, at, num(o.spec.from, 0)); o.enterTl = tl; o.enterAt = at;
  }

  // ------------------------------------------------------------ the camera

  // Things in the scene now, as the storyboard placed them (staged offsets included), framed together.
  _extent(ids = null, since = Infinity) {
    let b = null;
    const add = (x0, y0, x1, y1, high = 0, low = 0) => { b = b ? { x0: Math.min(b.x0, x0), y0: Math.min(b.y0, y0), x1: Math.max(b.x1, x1), y1: Math.max(b.y1, y1), high: Math.max(b.high, high), low: Math.min(b.low, low), named: b.named, tips: b.tips } : { x0, y0, x1, y1, high, low, named: false }; };
    const list = ids?.length ? ids.flatMap((id) => { const os = this._resolve(id); return os.flatMap((o) => this._group(o.id)?.parts || [o]); }) : [...this.objs.values()].filter((o) => o.scene === this.scene);
    const gone = (o) => o.removed && !(o.goneAt > since); // what leaves later in this beat is still in the picture
    for (const o of list) {
      if (!o || o.hud || gone(o) || o.away || !o.g || ["treeref", "pointer", "math", "array", "code", "row3"].includes(o.type) && !["code"].includes(o.type)) continue;
      if (o.type === "edge") continue; // between two things that count already
      const h = this._home(o); if (!h) continue;
      const f = this.floating.find((q) => q.scene === this.scene && q.parts.has(o)), dx = f?.dx || 0, dy = f?.dy || 0;
      const up = o.type !== "surface" && this.stage.ok && o.three ? (this.stage.groundAt((h.x0 + h.x1) / 2, (h.y0 + h.y1) / 2) || 0) * U + (o.up3 || 0) : 0;
      const slim = o.type === "space" || o.type === "vector3"; // tall only at one point, not over its whole footprint
      add(h.x0 + dx, h.y0 + dy, h.x1 + dx, h.y1 + dy, slim ? up : up + (o.high || 0), up);
      if (slim) { const p = o.home || this.pos(o.id); (b.tips ||= []).push([p.x + (o.type === "vector3" && Array.isArray(o.tip) ? num(o.tip[0], 0) * 100 : 0), up + (o.high || 0) + 40, p.y]); }
      if (o.name3) b.named = true;
    }
    return b;
  }

  // How much of the top of the frame the words standing there take up: things are framed below them.
  _wordRoom() {
    const up = (this.up || []).filter((o) => !o.removed && !o.side && o.scene === this.scene), H = this.frame.h;
    return up.length ? Math.min(H * 0.42, Math.max(...up.map((o) => (o.home?.y ?? 0) + (o.h || 80) / 2 + 26))) : 0;
  }

  // The camera's place for a view of `b` (or the whole scene's frame).
  _seat(view, b, a = {}) {
    const V = VIEWS[view] || VIEWS.table, { w: W, h: H } = this.frame, r = this.home(this.scene);
    const tilt = num(a.tilt, V.tilt), sin = Math.sin((tilt * Math.PI) / 180), cos = Math.cos((tilt * Math.PI) / 180), az = tilt ? num(a.turn, V.turn || 0) : 0;
    if (!b) return { ...this._mid(r), s: tilt ? V.fill * 1.45 : 1, tilt, az, roll: 0, h: 0, dist: 1, lamp: V.lamp || 1 };
    // Solved, not guessed: the box the things stand in is projected, and the camera is moved until that
    // fills the shot and sits in the middle. A tall thing close to the lens can't lose its top.
    const T1 = Math.tan((15 * Math.PI) / 180), phi = (az * Math.PI) / 180, sinA = Math.sin(phi), cosA = Math.cos(phi), f = H / 2 / T1;
    const dir = [sin * sinA, cos, sin * cosA], up = [-cos * sinA, sin, -cos * cosA], right = [cosA, 0, -sinA], dot = (p, q) => p[0] * q[0] + p[1] * q[1] + p[2] * q[2];
    const m = tilt ? 34 : 24, box = []; // a little air, and room for a name under it
    for (const x of [b.x0 - m, b.x1 + m]) for (const z of [b.y0 - m, b.y1 + m + (b.named ? 60 : 0)]) { box.push([x, b.low || 0, z]); if (b.high) box.push([x, b.high, z]); }
    box.push(...(b.tips || []));
    const at = [(b.x0 + b.x1) / 2, (b.high + (b.low || 0)) / 2, (b.y0 + b.y1) / 2], fw = W * Math.min(0.94, V.fill * 1.08), room = tilt ? this._wordRoom() : 0, fh = Math.min(H * Math.min(0.9, V.fill), H > W ? TALL.bottom - (room ? room + 40 : TALL.top) : H - room - 70), zoom = num(a.zoom, 1);
    const lo = tilt ? 0.3 : 0.8, hi = tilt ? 3.2 : 2.4; let s = 1, tall = 0;
    for (let i = 0; i < 14; i++) {
      const dist = H / s / (2 * T1); let u0 = 1e9, u1 = -1e9, v0 = 1e9, v1 = -1e9;
      for (const p of box) { const q = [p[0] - at[0], p[1] - at[1], p[2] - at[2]], w = Math.max(dist * 0.12, dist - dot(q, dir)), u = (dot(q, right) / w) * f, v = (dot(q, up) / w) * f; u0 = Math.min(u0, u); u1 = Math.max(u1, u); v0 = Math.min(v0, v); v1 = Math.max(v1, v); }
      tall = v1 - v0;
      const cu = (u0 + u1) / 2 / s, cv = (v0 + v1) / 2 / s;
      for (let k = 0; k < 3; k++) at[k] += right[k] * cu + up[k] * cv;
      s = clamp(s * Math.min(fw / (u1 - u0), fh / (v1 - v0)) ** 0.8, lo, hi);
    }
    let [ax, ay] = this._anchor(tall, room);
    // a shot of some of what's on the ground, with more of it nearer to us: held higher in a short, so the rest stays above the captions
    if (H > W && (a.focus || a.ids || []).length && (this._extent()?.y1 ?? b.y1) > b.y1 + 40) ay = Math.min(ay, -200);
    for (let k = 0; k < 3; k++) at[k] += (-right[k] * ax + up[k] * ay) / s;
    return { x: at[0], y: at[2], h: at[1], s: clamp(s * zoom, lo, hi * 1.4), tilt, az, roll: 0, dist: 1, lamp: V.lamp || 1 };
  }

  // Where in the frame a picture `h` px tall is centered, as an offset from the middle (px), under `room`
  // px of words. A short's picture sits in the true middle, and rises only as far as it must to stay
  // clear of the burned-in captions: held up and to the left for YouTube's buttons, all of it looked
  // like a mistake.
  _anchor(h = 0, room = 0) {
    const { w: W, h: H } = this.frame;
    if (H <= W) return [0, room / 2];
    const lo = (room ? room + 40 : TALL.top) + h / 2, hi = TALL.bottom - h / 2;
    return [0, (lo > hi ? (lo + hi) / 2 : clamp(H / 2, lo, hi)) - H / 2];
  }

  // A short, as each frame is drawn: whatever would reach down into the burned-in captions (a thing on its
  // way somewhere, one near the lens beside what the shot is of, a camera still catching up) has the
  // camera hold the picture that much higher, and a little further back when there's no room above.
  // Only this frame's camera changes: gives back a function that puts it as it was.
  _clearCaptions() {
    const { w: W, h: H } = this.frame, c = this.cam;
    if (H <= W || !this.stage.ok) return null;
    const m = this.svg.getScreenCTM(); if (!m || !(m.a > 0)) return null;
    const pose = this.stage._pose(), fit = { W, H }, get = gsap.getProperty, V = pose.at.constructor;
    const seen = (o) => { // how much of it can be seen now: 0 before it arrives and once it has left
      if (!o.g?.isConnected) return 0;
      const shape = o.words?.[0] || o.shape || o.inner || o.g; let k = getComputedStyle(shape).visibility === "hidden" ? 0 : 1;
      for (let n = shape; k && n && n !== this.world && n !== this.hud; n = n.parentElement) k *= Number(getComputedStyle(n).opacity);
      if (o.three?.group) k *= o.three.group.visible ? clamp(o.three.group.scale.x * 2, 0, 1) : 0;
      return clamp(k * 3, 0, 1);
    };
    let low = CLEAR, high = H / 2, words = 90;
    for (const o of this.objs.values()) {
      if (["edge", "row3", "caption"].includes(o.type)) continue;
      const k = seen(o); if (!k) continue;
      const r = (o.shape || o.inner || o.g).getBoundingClientRect(), flat = r.width && r.height;
      let x0 = (r.left - m.e) / m.a, x1 = (r.right - m.e) / m.a, y0 = (r.top - m.f) / m.d, y1 = (r.bottom - m.f) / m.d;
      if (o.hud) { if (flat && y1 < H * 0.42) words = Math.max(words, 90 + (y1 + 16 - 90) * k); continue; } // the words standing at the top
      // where it is on the ground: the drawing is measured lying flat
      if (flat) { x0 = c.x + (x0 - W / 2) / c.s; x1 = c.x + (x1 - W / 2) / c.s; y0 = c.y + (y0 - H / 2) / c.s; y1 = c.y + (y1 - H / 2) / c.s; }
      else if (o.three) { const x = Number(get(o.g, "x")) || 0, y = Number(get(o.g, "y")) || 0, w = (o.w || 120) / 2, h = (o.h || 120) / 2; x0 = x - w; x1 = x + w; y0 = y - h; y1 = y + h + (o.name3 ? 60 : 0); }
      else continue;
      const at = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(([x, y]) => this.stage.project(new V(x / U, 0, y / U), pose, fit));
      if (at.some((p) => !p)) continue;
      const xs = at.map((p) => p.x), ys = at.map((p) => p.y), top = Math.min(...ys), under = Math.max(...ys);
      if (Math.max(...xs) < 0 || Math.min(...xs) > W || top > H || under < 0) continue; // out of the picture
      const in_ = k * clamp((H - top) / 200, 0, 1); // (coming in from below, it counts bit by bit)
      const deep = CLEAR + (under - CLEAR) * in_; if (deep > low) { low = deep; this.lowest = o; } high = Math.min(high, H / 2 + (top - H / 2) * in_);
    }
    const over = low - CLEAR; if (over <= 0) return null;
    let lift = Math.min(420, over < 40 ? (over * over) / 80 : over - 20), k = 1; // eased in, so the picture never jerks
    words = Math.min(words, high);
    if (lift > high - words) { k = clamp((low - lift - words) / (low - high), 0.6, 1); lift = H / 2 + (low - H / 2) * k - (low - lift); }
    const was = { x: c.x, y: c.y, h: c.h, s: c.s }, by = lift / (c.s * k);
    c.s *= k; c.x -= pose.up.x * by; c.y -= pose.up.z * by; if (!pose.flat) c.h = (c.h || 0) - pose.up.y * by;
    this.lifted = lift; this.applyCam();
    return () => Object.assign(c, was);
  }

  // The middle of a scene as storyboards lay it out: a short's is written around (480, 760).
  _mid(r = this.home(this.scene)) { const { w: W, h: H } = this.frame; return H > W ? { x: r.x + TALL.x, y: r.y + TALL.y } : { x: r.x + W / 2, y: r.y + H / 2 }; }

  // Straight down, framed to what's there.
  _flatSeat(b) {
    const { w: W, h: H } = this.frame, r = this.home(this.scene);
    if (!b) return { ...FLAT, s: 1, ...this._mid(r) };
    const pad = 90, s = clamp(Math.min((W * 0.82) / (b.x1 - b.x0 + pad), (H * (H > W ? 0.58 : 0.78)) / (b.y1 - b.y0 + pad)), 0.55, 1.8);
    const [ax, ay] = this._anchor((b.y1 - b.y0) * s);
    if (H > W) return { ...FLAT, s, x: (b.x0 + b.x1) / 2 - ax / s, y: (b.y0 + b.y1) / 2 - ay / s }; // what's there is what's centered
    // the wider the shot, the nearer to the scene's own frame, as long as everything is in it
    const f = this.frame, r0 = { x0: r.x + 70, x1: r.x + f.w - 70, y0: r.y + 50, y1: r.y + f.h - 50 }, inside = b.x0 >= r0.x0 && b.x1 <= r0.x1 && b.y0 >= r0.y0 && b.y1 <= r0.y1;
    const k = inside ? clamp((s - 1) / 0.3, 0, 1) : 1;
    return { ...FLAT, s, x: r.x + W / 2 + ((b.x0 + b.x1) / 2 - ax / s - r.x - W / 2) * k, y: r.y + H / 2 + ((b.y0 + b.y1) / 2 - ay / s - r.y - H / 2) * k };
  }

  _flushShots(tl) { const wait = this._shots || []; this._shots = null; for (const [a, t] of wait) this._shot(tl, a, t, true); }

  _shot(tl, a, t, now = false) {
    if (!now) this._flushShots(tl);
    // a shot of things this beat is still adding is framed once they're there to be framed
    const acts = this._beat?.src?.actions || [], mine = acts.indexOf(a);
    if (!now && mine >= 0 && acts.slice(mine + 1).some((x) => x.do === "add")) { (this._shots ||= []).push([a, t]); return t + 0.3; }
    let view = this._viewOf(a); const ids = (a.focus || a.ids || []).filter((id) => this._resolve(id).length);
    if ((a.focus || a.ids || []).length && !ids.length) this._warn(a, `not on screen: ${(a.focus || a.ids).join(", ")}`);
    if (view === "top" && a.view !== "top") a = { ...a, tilt: 0, turn: 0 };
    if (view === "low" && a.tilt == null && this._rowBehind(ids)) view = "table";
    const b = this._extent(ids, t + 0.4), to = view === "top" && !ids.length ? this._flatSeat(b) : this._seat(view, b, a);
    const from = this.aim || { tilt: 0 }, swing = Math.abs(to.tilt - from.tilt) / 57 + Math.abs(to.az - (from.az || 0)) / 90;
    const d = this.reduced ? 0.01 : num(a.duration, clamp(1.05 + swing * 0.95, 1.0, 2.6));
    if (this._shotIn !== this._beat) this._moves = []; // this beat's camera moves
    this.aim = to; this.shotView = view; this.shotIds = ids; this._shotIn = this._beat;
    this.camAimed = view !== "top" || ids.length > 0; this.framed = view === "top" ? to : null;
    this._setAside(tl, ids, to, t + (to.tilt ? 0.1 : d * (from.tilt ? 0.6 : 0.3)));
    this._glide = view === "top" ? [1.08, 0.95] : [0.95, 1.1];
    // one that set off with this one and takes longer goes to the same place (it pulled the camera back to its own at the end)
    for (const m of this._moves) if (m.startTime() >= t - 0.1 && m.startTime() + m.duration() > t + d) Object.assign(m.vars, to);
    this._moves.push(tl.to(this.cam, { ...to, duration: d, ease: "power3.inOut", onUpdate: () => this.applyCam() }, t).recent());
    return t + d * 0.82; // it's settled enough to go on
  }

  // Whether one row of blocks stands so close behind another that from low down only its top edge shows
  // (the short path's two blocks were hidden by the long path's).
  _rowBehind(ids) {
    const rows = (ids.length ? ids.flatMap((id) => this._resolve(id)) : [...this.objs.values()]).filter((o) => o?.type === "row3" && o.c && !o.removed && o.scene === this.scene && o.kind3 === "blocks");
    return rows.some((p) => rows.some((q) => q.c.y > p.c.y + p.h / 2 && Math.abs(q.c.x - p.c.x) < (p.w + q.w) / 2 && (q.c.y - p.c.y - (p.h + q.h) / 2) * 0.27 < q.h * 0.5));
  }

  // What a shot of particular things leaves out of the picture fades out for it, and comes back with the next
  // shot. Seen from overhead: whatever the frame's edge would cut through (a code panel standing half in view
  // over the tree being shown). In a short, from low down: a row lying flat behind the solid thing being shown
  // (unreadable, hidden behind it with one box sticking out at the side).
  _setAside(tl, ids, to, t) {
    const { w: W, h: H } = this.frame, named = new Set(ids.flatMap((id) => this._resolve(id)).flatMap((o) => this._group(o.id)?.parts || [o]));
    for (const o of this.aside || []) if (!o.removed) { o.aside = false; tl.to(o.g, { opacity: 1, duration: 0.4, ease: "power1.out" }, t); }
    this.aside = []; if (!named.size) return;
    const mine = [...this.objs.values()].filter((o) => o.g && o.type !== "treeref" && o.scene === this.scene && !o.removed && !o.three && !o.hud && !o.away && o.type !== "caption");
    const out = new Set();
    if (to.tilt >= 60 && H > W && [...named].every((o) => o.three)) mine.forEach((o) => out.add(o));
    else if (!to.tilt) {
      const x0 = to.x - W / 2 / to.s, x1 = to.x + W / 2 / to.s, y0 = to.y - H / 2 / to.s, y1 = to.y + H / 2 / to.s;
      for (const o of mine) {
        if (named.has(o) || out.has(o) || ["edge", "pointer", "arrow"].includes(o.type)) continue;
        const h = this._home(o); if (!h || h.x0 >= x0 && h.x1 <= x1 && h.y0 >= y0 && h.y1 <= y1) continue;
        const whole = /^(.*?)(\[\d+\]|#\d+|:\d+)$/.exec(o.id)?.[1] ?? o.id; // a row, or a block of code, goes as one
        for (const m of this._group(whole)?.parts || [o]) if (!named.has(m)) out.add(m);
      }
      // joined things go or stay together: a tree standing apart goes whole, and one we're in close on keeps its edges
      const joined = mine.filter((o) => o.type === "edge").map((e) => [this._held(e.from, e.A), this._held(e.to, e.B)]), seen = new Set();
      for (const o of [...out]) {
        if (seen.has(o)) continue;
        const all = new Set([o]);
        for (let n = 0; n !== all.size;) { n = all.size; for (const [p, q] of joined) if (all.has(p) || all.has(q)) { all.add(p); all.add(q); } }
        const close = all.size > 1 && [...all].some((x) => named.has(x));
        for (const x of all) { seen.add(x); if (close) out.delete(x); else if (all.size > 1 && mine.includes(x)) out.add(x); }
      }
      const gone = new Set([...out].map((o) => o.id));
      for (const o of mine) if (!named.has(o) && (o.type === "edge" ? gone.has(o.from) || gone.has(o.to) : o.type === "pointer" && gone.has(o.at ?? o.target))) out.add(o);
    }
    this.aside = [...out].filter((o) => !named.has(o));
    for (const o of this.aside) { o.aside = true; tl.to(o.g, { opacity: 0, duration: 0.35, ease: "power1.in" }, t); }
  }

  // After each beat's actions: the picture is framed to what's in it. Small things in a big empty frame
  // are what made these videos look unfinished; now the camera comes in on them, and eases back as the
  // picture grows. It moves only for a real change, and never against a shot the storyboard asked for.
  _frameUp(tl, beat, times, offset) {
    const acts = beat.actions || [], wordy = this.wordy; this.wordy = false;
    if (this.lower && (this.lower.beats -= 1) < 0) this._dropLower(tl, offset);
    this._flushShots(tl);
    const tall = this.frame.h > this.frame.w, shot = this._shotIn === this._beat; // (a flat thing becoming another moves no camera: a short's picture is still centered)
    // (a shot of everything, taken as one thing becomes another, was framed before what comes after it moved in: that's framed again)
    const turned = acts.findIndex((a) => a.do === "become"), more = turned >= 0 && !this.camAimed && acts.slice(turned + 1).some((a) => a.do === "add" || a.do === "move") && !acts.some((a) => a.do === "camera" || a.do === "shot" && (a.focus || a.ids || []).length);
    // columns put down while the camera looks straight down show only their tops (two white squares for "29 against 40"): it leans
    // over to see how tall they are, unless something flat is lying there with them
    if (!this.aim?.tilt && acts.some((a) => a.do === "add" && (a.objs || [a.obj]).some((o) => o?.type === "bars3")) && !acts.some((a) => ["camera", "shot"].includes(a.do)) && [...this.objs.values()].every((o) => o.removed || o.scene !== this.scene || o.hud || !o.g || o.three || o.type === "row3")) {
      const i = acts.findIndex((a) => a.do === "add" && (a.objs || [a.obj]).some((o) => o?.type === "bars3"));
      this._shot(tl, { do: "shot", view: "table" }, offset + Math.max(0, Number.isFinite(times[i]) ? times[i] - 0.2 : 0), true);
      return;
    }
    if (!more && acts.some((a) => ["camera", "shot"].includes(a.do) || (a.do === "become" && (!tall || shot)) || (a.do === "dive" && a.out))) return;
    // a shot of particular things goes with them when they move, and takes in what's added beside them
    let on = null;
    if (this.shotIds?.length && this.aim) {
      const moved = acts.some((a) => a.do === "move" && this.shotIds.includes(a.id)), more = acts.flatMap((a) => a.do === "add" ? (a.objs || [a.obj]).map((o) => o?.id) : []).filter((id) => id && !this.objs.get(id)?.hud && this._resolve(id).length);
      if (!moved && !more.length && !wordy) return;
      on = this.shotIds = [...new Set([...this.shotIds, ...more])].filter((id) => this._resolve(id).length);
      if (!on.length) return;
    } else if (this.camAimed && !(this.shotView && this.shotView !== "top")) return;
    const cues = times.filter(Number.isFinite), start = offset + (cues.length ? Math.max(0, Math.min(...cues) - 0.1) : 0);
    const b = this._extent(on, start + 0.4); if (!b) return;
    const { w: W, h: H } = this.frame, tilted = this.aim?.tilt > 0;
    let to;
    if (tilted) to = this._seat(this.shotView, b, { turn: this.aim.az, ids: on || [] });
    else to = on ? this._seat("top", b) : this._flatSeat(b);
    const f = this.framed || (tilted ? this.aim : { ...FLAT, s: 1, ...this._mid() });
    const out = !tilted && [[b.x0, f.x - W / 2 / f.s], [b.y0, f.y - H / 2 / f.s]].some(([v, e]) => v < e + 40) || !tilted && [[b.x1, f.x + W / 2 / f.s], [b.y1, f.y + H / 2 / f.s]].some(([v, e]) => v > e - 40);
    // (off to one side shows sooner than off in height, and in a narrow frame sooner still)
    // (and looking further up counts as moving: columns growing where low blocks had been lost their tops)
    const moved = Math.max(H > W ? Math.max(Math.abs(to.x - f.x) * 5, Math.abs(to.y - f.y) * 1.6) * f.s : Math.hypot(to.x - f.x, to.y - f.y) * f.s, tilted ? Math.abs((to.h || 0) - (f.h || 0)) * f.s : 0);
    const low = H > W && !tilted && H / 2 + (b.y1 - f.y) * f.s > TALL.bottom + 12; // down into a short's captions
    // (words that went up over the picture want their room however little that is: balls stood in "routes, 30 stations")
    const under = wordy && tilted && this._wordRoom() > 0;
    if (!out && !low && !under && Math.abs(Math.log(to.s / f.s)) < 0.13 && moved < 130) return;
    this.framed = to; if (tilted) this.aim = to;
    // the moves already on their way go there instead (a second one would play under them, and they'd end last)
    if (more && shot && !tilted) { this.aim = to; for (const m of this._moves) Object.assign(m.vars, to); this._dove = null; return; }
    let at = Math.max(start, this._dove != null ? this._dove + 1.05 : 0), d = 1.25;
    if (H > W && this._dove == null) { // a short: nothing is behind the captions while the camera catches up
      const go = (k) => acts.map((a, i) => (k(a) && Number.isFinite(times[i]) ? times[i] : Infinity)).reduce((m, x) => Math.min(m, x), Infinity);
      const add = go((a) => a.do === "add"), shift = go((a) => a.do === "move");
      if (low && add < Infinity) { d = 0.9; at = Math.max(this._camEnd || 0, offset - 0.5, offset + add - 0.7); } // it makes room first, then the thing lands
      else if (shift < add) at = Math.max(at, offset + shift - 0.1); // and goes with what moves, not ahead of it
    }
    this._dove = null; this._camEnd = at + d;
    tl.to(this.cam, { ...to, duration: this.reduced ? 0.01 : d, ease: "power2.inOut", onUpdate: () => this.applyCam() }, at);
  }

  // The first look at a scene: what its opening shot asks for, else straight down.
  _opening(si) {
    const acts = this.video?.scenes?.[si]?.beats?.[0]?.actions || [], solid = acts.some((x) => x.do === "add" && (x.objs || [x.obj]).some((o) => TYPES_3D.has(o?.type)));
    const a = acts.slice(0, 3).find((x) => x.do === "shot") || (solid ? { view: this.video.scenes[si].set === "stage" ? "low" : "table" } : null); // solid things aren't met from overhead
    const was = this.scene; this.scene = si;
    const seat = this._seat(a && VIEWS[a.view] ? a.view : "top", null, a ? { turn: a.turn } : {});
    this.scene = was;
    return { seat, view: a?.view || "top" };
  }

  _dress(tl, si, t, d) { // the set and its light
    const want = SETS.includes(this.video?.scenes?.[si]?.set) ? this.video.scenes[si].set : "table";
    this.set = want;
    tl.to(this.stage.look, { ...Object.fromEntries(SETS.map((s) => [s, s === want ? 1 : 0])), duration: d, ease: "power1.inOut" }, t);
    const [az, elv] = LIGHT[want];
    tl.to(this.stage.light, { az, el: elv, duration: d, ease: "power1.inOut" }, t);
  }

  // From one scene to the next the camera lifts off, flies over the ground with the last drawing still
  // lying on it, and comes down on the next, with the chapter's title over the flight.
  _flight(tl, si, t, heading) {
    const { w: W, h: H } = this.frame, { seat, view } = this._opening(si), d = this.reduced ? 0.02 : 2.05, half = d * 0.5;
    const cam = this.cam, go = () => this.applyCam();
    const up = [...this.objs.values()].filter((o) => o.hud && o.g && o.scene !== si); // words up on the screen don't fly along
    if (up.length) tl.to(up.map((o) => o.g), { opacity: 0, duration: 0.3 }, t);
    this._dress(tl, si, t, d);
    this.aim = seat; this.shotView = view; this.shotIds = []; this.framed = null;
    this.camAimed = view !== "top";
    tl.to(cam, { x: seat.x, y: seat.y, duration: d, ease: "power2.inOut", onUpdate: go }, t);
    tl.to(cam, { keyframes: [{ tilt: Math.max(52, seat.tilt), az: si % 2 ? -15 : 15, s: 0.66, h: 0, lamp: 1.3, duration: half, ease: "sine.inOut" }, { tilt: seat.tilt, az: seat.az, s: seat.s, h: seat.h, lamp: seat.lamp, roll: 0, dist: 1, duration: d - half, ease: "sine.inOut" }], onUpdate: go }, t);
    const n = (this.video?.scenes || []).slice(0, si + 1).filter((s) => s.kind === "concept").length, chapter = this.video?.scenes?.[si]?.kind === "concept" ? String(n) : "";
    const card = el("g", { opacity: 0 }, this.overlay), tall = H > W, x = W * 0.075;
    let size = tall ? 84 : 104; const fits = W * (tall ? 0.84 : 0.72);
    size = Math.min(size, (size * fits) / Math.max(1, this._textWidth(heading, size, 700, "var(--m-display)")));
    const y = H * (tall ? 0.62 : 0.8), left = (n_) => { n_.setAttribute("text-anchor", "start"); n_.setAttribute("x", x); return this._free(n_); };
    const label = left(this._label(card, heading, size, "var(--m-ink)", 700, "var(--m-display)")); label.setAttribute("y", y);
    const no = chapter ? left(this._label(card, chapter, size * 0.92, "var(--m-c1)", 700, "var(--m-display)")) : null; if (no) no.setAttribute("y", y - size * 1.12);
    const rule = el("path", { d: `M${x},${y + size * 0.82} H${x + Math.min(fits, this._textWidth(heading, size, 700, "var(--m-display)"))}`, stroke: "var(--m-c1)", "stroke-width": 6, "stroke-linecap": "round", fill: "none", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1 }, card);
    const inAt = t + d * 0.2, off = t + d + 0.25;
    tl.set(card, { opacity: 1 }, inAt);
    tl.fromTo([no, label].filter(Boolean), { y: 46, opacity: 0 }, { y: 0, opacity: 1, duration: 0.7, stagger: 0.08, ease: "expo.out", immediateRender: false }, inAt);
    tl.fromTo(rule, { attr: { "stroke-dashoffset": 1 } }, { attr: { "stroke-dashoffset": 0 }, duration: 1.0, ease: "power3.inOut", immediateRender: false }, inAt + 0.1);
    tl.to(card, { opacity: 0, duration: 0.35, ease: "power1.in" }, off - 0.35);
    return t + d + 0.25;
  }

  // ------------------------------------------------------------ names on screen

  // Who, where, when: a real person or place, named once in the corner the way a documentary does it.
  _lower(tl, a, t) {
    this._dropLower(tl, t);
    const { w: W, h: H } = this.frame, x = W * 0.055, y = H * 0.86, g = el("g", { opacity: 0 }, this.overlay);
    const put = (text, size, fill, weight, yy) => { const n = this._free(this._label(g, String(text), size, fill, weight, "var(--m-display)")); n.setAttribute("text-anchor", "start"); n.setAttribute("x", x + 26); n.setAttribute("y", yy); return n; };
    const bar = el("rect", { x, y: y - 34, width: 7, height: a.detail ? 118 : 66, rx: 3.5, fill: "var(--m-c2)" }, g);
    const lines = [put(a.name || a.text || "", 56, "var(--m-ink)", 700, y), a.detail ? put(a.detail, 38, "var(--m-muted)", 500, y + 58) : null].filter(Boolean);
    tl.set(g, { opacity: 1 }, t);
    tl.fromTo(bar, { scaleY: 0, transformOrigin: "50% 0%" }, { scaleY: 1, duration: 0.5, ease: "expo.out", immediateRender: false }, t);
    tl.fromTo(lines, { x: -30, opacity: 0 }, { x: 0, opacity: 1, duration: 0.55, stagger: 0.09, ease: "expo.out", immediateRender: false }, t + 0.12);
    this.lower = { g, beats: 1 };
    return t + 0.7;
  }
  _dropLower(tl, t) { if (!this.lower) return; const { g } = this.lower; this.lower = null; tl.to(g, { opacity: 0, x: -24, duration: 0.35, ease: "power2.in" }, t); }

  // ------------------------------------------------------------ the actions this adds

  // Handles an action, returning when it's done; null leaves it to the rest of the engine.
  direct(tl, a, t) {
    const o = a.id != null ? this._solo(a.id) : null, need = () => { if (o) return true; this._warn(a, "nothing by that id is on screen"); return false; };
    const row = a.array != null ? this.objs.get(a.array) : o?.type === "row3" ? o : null;
    switch (a.do) {
      case "shot": return this._shot(tl, a, t);
      case "lower": return this._lower(tl, a, t);
      case "light": {
        const az = a.from in FROM ? FROM[a.from] : null, elv = { low: 20, mid: 46, high: 72 }[a.height] ?? (a.from === "top" ? 86 : 40);
        if (a.spot != null) tl.to(this.cam, { lamp: a.spot ? 0.5 : 1, duration: 1.2, ease: "power2.inOut" }, t);
        const from = this.sunAt ?? LIGHT[this.set || "table"][0]; let to = az ?? from; while (to - from > 180) to -= 360; while (to - from < -180) to += 360; this.sunAt = to;
        tl.to(this.stage.light, { az: to, el: elv, duration: num(a.duration, 1.6), ease: "power2.inOut" }, t);
        return t + 1.2;
      }
      case "count": if (!need() || !o.count) return t; return this._countTo(tl, o, num(a.to ?? a.value, 0), t);
      case "form": {
        if (!need() || o.type !== "swarm") { if (o) this._warn(a, "isn't a swarm"); return t; }
        const i = this.stage.reform(o, { ...a, id: o.id, do: undefined }); o.w = num(a.w, o.w); o.h = num(a.h, o.h);
        const d = num(a.duration, 1.7);
        tl.to(o.k3, { form: i, duration: d, ease: "none" }, t);
        return t + d;
      }
      case "explode": case "assemble": if (!need()) return t; return this._set3(o, tl, t, { explode: a.do === "assemble" ? 0 : num(a.to, 1) }, 1.2, "power3.inOut");
      case "cut": if (!need()) return t; for (const x of this._threes(o)) this._set3(x, tl, t, { cut: num(a.to, 0.5) }, 1.5, "power2.inOut"); return t + 1.4;
      case "spin": if (!need()) return t; return this._set3(o, tl, t, { turn: (o.spun = (o.spun || 0) + num(a.by, 360)) }, num(a.duration, 1.8), "power2.inOut");
      case "stretch":
        this._glide = num(a.to, 1.5) >= 1 ? [1, 1.15] : [1.1, 1];
        if (o?.type === "box" && o.shape && !o.three) return this._stretchBox(tl, o, num(a.to, 1.5), t);
        if (!need()) return t; for (const x of this._threes(o)) this._set3(x, tl, t, { stretch: Math.max(0.1, num(a.to, 1.5)) }, 0.95, "power2.inOut"); return t + 0.95;
      case "lift": if (!need()) return t; for (const x of this._threes(o)) this._set3(x, tl, t, { lift: num(a.by, 180) }, 0.8, "power3.out"); return t + 0.8;
      case "flatten": case "raise": {
        if (!need()) return t;
        const xs = this._threes(o); this._glide = a.do === "raise" ? [0.9, 1.22] : [1.15, 0.85];
        for (const [i, x] of xs.entries()) this._set3(x, tl, t + i * 0.05, { rise: a.do === "raise" ? 1 : 0.004 }, 1.3, "power3.inOut");
        return t + 1.3 + xs.length * 0.05;
      }
      case "aim": return this._aim(tl, a, o, t);
      case "become": return this._become(tl, a, o, t);
      case "dive": return this._dive(tl, a, o, t);
      case "trace": return this._trace(tl, a, o, t);
      case "param":
        if (o?.type !== "surface" || !o.three?.redraw) return null;
        tl.to(o.three.params, { ...a.params, duration: num(a.duration, 1.6), ease: "power2.inOut", onUpdate: o.three.redraw }, t);
        return t + num(a.duration, 1.6);
      case "payoff": {
        const xs = this._threes(o); if (!xs.length) return null;
        // the thing hops, the light closes in on it, and a ring is inked on the ground around it (once it has
        // landed: a hop begun mid-fall was measured from there, and left a block hanging in the air)
        t = Math.max(t, ...xs.map((x) => (x.enterTl === tl ? (x.enterEnd ?? 0) - 0.1 : 0)));
        const c = this.c4Name(a.color) || "c3", p = this._home(o);
        for (const [i, x] of xs.slice(0, 12).entries()) { tl.to(x.k3, { lift: "+=46", duration: 0.2, ease: "power2.out" }, t + i * 0.04); tl.to(x.k3, { lift: "-=46", duration: 0.34, ease: "bounce.out" }, t + 0.2 + i * 0.04); }
        if (p) { const rx = Math.max(90, (p.x1 - p.x0) / 2 + 46), ry = Math.max(80, (p.y1 - p.y0) / 2 + 46);
          const ring = el("ellipse", { cx: (p.x0 + p.x1) / 2, cy: (p.y0 + p.y1) / 2, rx, ry, fill: "none", stroke: `var(--m-${c})`, "stroke-width": 8, "stroke-linecap": "round", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1, opacity: 0 }, this.fxLayer);
          tl.set(ring, { opacity: 1 }, t + 0.1); tl.to(ring, { opacity: 0, duration: 0.6 }, t + 3); tl.fromTo(ring, { attr: { "stroke-dashoffset": 1 } }, { attr: { "stroke-dashoffset": 0 }, duration: 0.7, ease: "power2.inOut", immediateRender: false }, t + 0.1);
          o.marks = [...(o.marks || []), ring]; }
        this._glide = [1, 1];
        return t + 0.8;
      }
      case "move": { // a 3D thing is picked up and put down, not slid along an arc on the ground
        const xs = this._threes(o); if (!xs.length || o.type === "row3" && !o.c) return null;
        if (a.up != null && xs[0].k3) { // raised or lowered where it is
          for (const x of xs) { x.up3 = num(a.up, 0); tl.to(x.k3, { up: x.up3, duration: 0.95, ease: "power2.inOut" }, t); }
          this._glide = [1, 1.1]; if (a.x == null) return t + 0.95;
        }
        const p = this.toWorld(a.x, a.y), from = (Number.isFinite(o.c?.x) && o.c) || o.home || this.pos(o.id), dx = p.x - from.x, dy = p.y - from.y;
        const far = Math.hypot(dx, dy) > this.frame.w, hop = far ? 0 : clamp(Math.hypot(dx, dy) * 0.22, 30, 170), d = 0.95;
        for (const x of o.type === "row3" ? [o, ...xs] : xs) {
          const at = x.home || this.pos(x.id); x.home = { x: at.x + dx, y: at.y + dy }; x.scene = this.scene;
          if (far) tl.set(x.g, { x: x.home.x, y: x.home.y }, t); else tl.to(x.g, { x: x.home.x, y: x.home.y, duration: d, ease: "power3.inOut" }, t);
          if (hop && x.k3) { tl.to(x.k3, { lift: hop, duration: d * 0.45, ease: "power2.out" }, t); tl.to(x.k3, { lift: 0, duration: d * 0.4, ease: "power2.in" }, t + d * 0.5); }
        }
        if (o.c) o.c = { x: p.x, y: p.y };
        return t + d;
      }
      case "morph": {
        if (!o?.three) return null;
        if (a.label != null && o.type === "block") tl.call(() => { o.three.say?.(a.label); }, null, t + 0.2);
        else if (a.label != null) { if (o.name3) { const n = o.name3.querySelector("text"); tl.to(o.k3, { name: 0, duration: 0.15 }, t); tl.call(() => { n.textContent = a.label; }, null, t + 0.16); tl.to(o.k3, { name: 1, duration: 0.25 }, t + 0.18); } else { o.name3 = this.hudLabel(a.label, o); o.k3.name = 0; tl.to(o.k3, { name: 1, duration: 0.4 }, t + 0.1); } }
        if (a.model || a.color || a.size) { // it whips round and is the new thing when it faces us again
          const spec = { ...o.spec, ...Object.fromEntries(["model", "color", "size"].filter((k) => a[k] != null).map((k) => [k, a[k]])) }; o.spec = spec;
          const old = o.three, name = o.name3;
          if (old && this.stage.ok) { this.stage.things.delete(o.g); const now = this.stage.create(o); this.stage.things.set(o.g, old); o.three = now; o.name3 = name;
            const k0 = old.k, k1 = now.k; void k0; void k1;
            tl.to(old.k, { turn: "+=180", duration: 0.32, ease: "power2.in" }, t);
            tl.call(() => { old.group.visible = false; this.stage.scene.remove(old.group); this.stage.things.set(o.g, now); this.stage.sig = ""; }, null, t + 0.32);
            tl.to(old.k, { turn: "+=180", duration: 0.5, ease: "back.out(1.6)" }, t + 0.33); }
        }
        return t + 0.85;
      }
      case "set": case "insert": case "remove": case "swap": return row?.type === "row3" ? this._rowAct(tl, row, a, t) : null;
      default: return null;
    }
  }

  // A row of blocks changing: they're pushed along, lifted out, dropped in. The blocks keep their places
  // and hand their values on when the move is over, so a name like "row[2]" always means the third one.
  _rowAct(tl, row, a, t) {
    const at = (i) => this.objs.get(row.slots[i]), i = Number(a.i), n = row.slots.length, say = (vals) => vals.forEach((v, k) => { const b = this.objs.get(row.slots[k]); b?.three?.say?.(v); });
    const commit = (vals, when) => { const list = [...vals]; row.vals = list; const bs = row.slots.map((s) => this.objs.get(s)); tl.call(() => { say.call(this, list); bs.forEach((b) => { if (b) Object.assign(b.k3, { dx: 0, lift: 0 }); }); }, null, when); };
    const bad = () => { this._warn(a, `no block ${a.i} in ${row.id}`); return t; };
    if (a.do === "set") {
      const b = at(i); if (!b) return bad();
      row.vals[i] = String(a.value);
      if (b.type === "bar") { const v = num(a.value, 0); this._glide = v * row.scale3 > b.high ? [0.9, 1.22] : [1.15, 0.85]; b.high = Math.max(4, Math.abs(v) * row.scale3); return this._set3(b, tl, t, { tall: b.high / U }, 1, "power3.inOut"); }
      tl.to(b.k3, { lift: 90, turn: "+=180", duration: 0.26, ease: "power2.in" }, t); tl.call(() => b.three?.say?.(String(a.value)), null, t + 0.26); tl.to(b.k3, { lift: 0, turn: "+=180", duration: 0.4, ease: "power2.out" }, t + 0.27);
      return t + 0.7;
    }
    if (a.do === "swap") {
      const j = Number(a.j), A = at(i), B = at(j); if (!A || !B) return bad();
      const d = (j - i) * row.step, dur = 0.9;
      for (const [b, dx, h] of [[A, d, 230], [B, -d, 110]]) { tl.to(b.k3, { dx, duration: dur, ease: "power2.inOut" }, t); tl.to(b.k3, { lift: h, duration: dur / 2, ease: "power2.out" }, t); tl.to(b.k3, { lift: 0, duration: dur / 2, ease: "power2.in" }, t + dur / 2); }
      const v = [...row.vals]; [v[i], v[j]] = [v[j], v[i]]; commit(v, t + dur + 0.01);
      return t + dur + 0.05;
    }
    const wave = 0.09, shift = (dx, when) => { for (const s of [row.id, ...row.slots]) { const b = this.objs.get(s); if (!b) continue; const p = b.home || this.pos(b.id); b.home = { x: p.x + dx, y: p.y }; tl.to(b.g, { x: b.home.x, duration: 0.6, ease: "power3.inOut" }, when); } };
    if (a.do === "insert") {
      if (!(i >= 0 && i <= n)) return bad();
      const last = at(n - 1), p = last.home || this.pos(last.id), id = `${row.id}[${n}]`;
      const b = this._base({ ...last.spec, id, value: a.value, color: a.color || last.spec.color }, { x: p.x + row.step, y: p.y });
      b.home = { x: p.x + row.step, y: p.y }; this.stage.create(b); row.slots.push(id); row.w += row.step;
      shift(-row.step / 2, t);
      const steps = []; let k = 0;
      for (let j = n - 1; j >= i; j--) { steps.push(t + 0.3 + wave * k); tl.to(at(j).k3, { dx: row.step, duration: 0.42, ease: "power3.inOut" }, t + 0.3 + wave * k++); }
      const drop = t + 0.3 + wave * k + 0.25;
      tl.set(b.k3, { dx: (i - n) * row.step, lift: 420 }, drop - 0.01); tl.set(b.inner, { opacity: 1, scale: 1 }, drop);
      tl.to(b.k3, { lift: 0, duration: 0.4, ease: "power2.in" }, drop); tl.to(b.k3, { rise: 0.86, duration: 0.06 }, drop + 0.4); tl.to(b.k3, { rise: 1, duration: 0.25, ease: "back.out(3)" }, drop + 0.46);
      const v = [...row.vals]; v.splice(i, 0, String(a.value ?? "")); commit(v, drop + 0.75);
      this._steps = steps;
      return drop + 0.8;
    }
    const gone = at(i); if (!gone) return bad();
    tl.to(gone.k3, { lift: 320, duration: 0.45, ease: "power2.in" }, t); tl.to(gone.inner, { scale: 0, opacity: 0, duration: 0.2, ease: "power2.in" }, t + 0.32);
    let k = 0; const steps = [];
    for (let j = i + 1; j < n; j++) { steps.push(t + 0.5 + wave * k); tl.to(at(j).k3, { dx: -row.step, duration: 0.42, ease: "power3.inOut" }, t + 0.5 + wave * k++); }
    const done = t + 0.5 + wave * k + 0.42, end = at(n - 1), v = [...row.vals]; v.splice(i, 1);
    tl.set(gone.inner, { scale: 1, opacity: 1 }, done + 0.005); tl.set(end.inner, { scale: 0, opacity: 0 }, done + 0.006);
    row.slots.pop(); end.removed = true; commit(v, done); row.w -= row.step;
    tl.set(gone.k3, { lift: 0 }, done);
    shift(row.step / 2, done + 0.02);
    this._steps = steps;
    return done + 0.4;
  }

  // An arrow swings to point somewhere new, its tail staying put.
  _aim(tl, a, o, t) {
    if (!o) { this._warn(a, "nothing by that id is on screen"); return t; }
    const d = num(a.duration, 1.2), ease = "power2.inOut"; this._glide = [1, 1.12];
    if (o.type === "vector3" && o.k3 && !o.spec.along) {
      const b = a.to || o.tip; tl.to(o.k3, { tx: num(b[0], 0), ty: num(b[1], 0), tz: num(b[2], 0), duration: d, ease }, t); o.tip = b;
      return t + d;
    }
    const at = this._onAxes({ on: o.spec?.on, ...a, ...(Array.isArray(a.to) ? { x: a.to[0], y: a.to[1] } : {}) }), p = this.toWorld(at.x, at.y);
    if (o.type === "vector3") { // one lying on the ground turns about its tail
      const c = o.home || this.pos(o.id), [ax, ay] = o.spec.along; let yaw = Math.atan2(ay, ax) - Math.atan2(p.y - c.y, p.x - c.x);
      const was = o.yaw || 0; while (yaw - was > Math.PI) yaw -= 2 * Math.PI; while (yaw - was < -Math.PI) yaw += 2 * Math.PI; o.yaw = yaw;
      tl.to(o.k3, { yaw, long: Math.hypot(p.x - c.x, p.y - c.y) / (Math.hypot(ax, ay) || 1), duration: d, ease }, t);
      return t + d;
    }
    if (o.type !== "arrow") { this._warn(a, "only an arrow can be aimed"); return t; }
    // turned by its angle and length, so the tip sweeps round instead of cutting across
    const A = o.a, len = (q) => Math.hypot(q.x - A.x, q.y - A.y), ang = (q) => Math.atan2(q.y - A.y, q.x - A.x), was = o.b;
    let to = ang(p); const from = len(was) > 1 ? ang(was) : to; while (to - from > Math.PI) to -= 2 * Math.PI; while (to - from < -Math.PI) to += 2 * Math.PI;
    const st = { r: len(was), q: from };
    tl.fromTo(st, { r: len(was), q: from }, { r: len(p), q: to, duration: d, ease, immediateRender: false, onUpdate: () => o.draw(st.r * Math.cos(st.q), st.r * Math.sin(st.q)) }, t);
    o.b = p;
    return t + d;
  }

  // One thing turning into the other kind of thing. A solid sinks into the ground and its drawing is
  // there; a drawing stands up as a solid. The camera goes with it (overhead for a drawing, down beside a
  // solid), so the viewer sees they are the same thing. A row of blocks and an array inherit each other.
  _become(tl, a, o, t) {
    if (!o) { this._warn(a, "nothing by that id is on screen"); return t; }
    const parts = this._group(o.id)?.parts || [o], at = (Number.isFinite(o.c?.x) && o.c) || o.home || this.pos(o.id), r = this.home(this.scene); // (an icon's c is its color)
    const spec = { x: at.x - r.x, y: at.y - r.y, color: o.spec?.color, ...(a.obj || {}) };
    if (o.type === "row3" && spec.type === "array") Object.assign(spec, { values: spec.values || [...o.vals], cell: spec.cell || o.cell });
    if (o.type === "array" && spec.type === "blocks") Object.assign(spec, { values: spec.values || o.vals.map((v) => { const x = this.objs.get(v); return String(x?.value ?? x?.spec?.text ?? ""); }), cell: spec.cell || o.cell });
    if (!spec.type || !spec.id) { this._warn(a, "needs an obj with a type and a new id"); return t; }
    const solid = TYPES_3D.has(spec.type), was = this._threes(o);
    if (spec.type === "arrow" && spec.x1 == null) { const w = Math.max(160, o.w || 300) / 2; Object.assign(spec, { x1: spec.x - w, y1: spec.y, x2: spec.x + w, y2: spec.y }); } // it lies where the thing lay
    this._flushShots(tl);
    this._goingFlat = !solid && was.length > 0 && !a.stay;
    const made = this.create(spec);
    this._goingFlat = false;
    for (const p of parts) p.removed = true;
    if (o.type === "row3") o.removed = true;
    let done = t;
    if (was.length && !solid) {
      this._glide = [1.15, 0.85];
      // seen from overhead already, there's no camera to wait for: the flat one is there on its word
      const lag = !this.aim?.tilt && !this.reduced ? 0.4 : 1;
      done = a.stay ? t : this._shot(tl, { do: "shot", view: "top", focus: a.focus || [] }, t);
      for (const x of was) { this._set3(x, tl, t + 0.35 * lag, { rise: 0.004, name: 0, explode: 0, lift: 0 }, 1.15 * lag, "power2.inOut"); tl.to(x.inner, { opacity: 0, duration: 0.02 }, t + 1.5 * lag); }
      this._enter(tl, made, t + 0.95 * lag);
      if (!a.stay && !a.focus) this.camAimed = false;
      return Math.max(lag < 1 ? t : done, t + 2.1 * lag);
    }
    if (solid && !was.length) {
      this._glide = [0.9, 1.22];
      for (const m of made) { if (!m.k3) { tl.set(m.inner, { opacity: 1, scale: 1 }, t); continue; } tl.set(m.inner, { opacity: 1, scale: 1 }, t + 0.25); tl.fromTo(m.k3, { rise: 0.004 }, { rise: 1, duration: 1.2, ease: "power3.inOut", immediateRender: false }, t + 0.25); if (m.name3) tl.to(m.k3, { name: 1, duration: 0.4 }, t + 1.2); m.enterEnd = t + 1.45; m.enterTl = tl; }
      for (const p of parts) if (p.inner) tl.to(p.inner, { opacity: 0, duration: 0.45, ease: "power1.in" }, t + 0.45);
      // several turning solid in one beat are looked at together (each took the camera to itself, and the last one kept it)
      if (this._risen?.beat !== this._beat) this._risen = { beat: this._beat, ids: [] };
      this._risen.ids.push(spec.id);
      if (!a.stay) done = this._shot(tl, { do: "shot", view: a.view || "table", focus: this._risen.ids.filter((id) => this._resolve(id).some((x) => !x.removed)) }, t);
      return Math.max(done, t + 1.6);
    }
    for (const p of parts) this._exit(tl, p, t);
    this._enter(tl, made, t + 0.2);
    return t + 1.1;
  }

  // Into a thing: the camera pushes in until it fills the frame, and what's inside is a fresh, flat page
  // (the memory in a server, the cells in a leaf). `out` pulls back to the outside, still as it was.
  _dive(tl, a, o, t) {
    const cam = this.cam, go = () => this.applyCam(), { w: W, h: H } = this.frame, r = this.home(this.scene), mine = [...this.objs.values()].filter((x) => x.g && x.scene === this.scene && !x.removed);
    const home = { ...this._mid(r), ...FLAT }, set = (vars, when) => { tl.set(cam, { ...vars, onComplete: go }, when); };
    const fill = (k, d, when, ease) => tl.to(this.scrim, { attr: { opacity: k }, duration: d, ease }, when);
    if (a.out) {
      const d = this.dove; if (!d) { this._warn(a, "nothing to come back out of"); return t; }
      this.dove = null; this._glide = [1.08, 0.95];
      tl.to(cam, { s: 0.3, duration: 0.7, ease: "power3.in", onUpdate: go }, t); fill(1, 0.3, t + 0.42, "power1.in");
      const cut = t + 0.74, inside = mine.filter((x) => !x.away);
      tl.set(inside.map((x) => x.g), { visibility: "hidden" }, cut); inside.forEach((x) => { x.removed = true; });
      tl.set(d.were.map((x) => x.g), { visibility: "visible" }, cut); d.were.forEach((x) => { x.away = false; });
      set({ ...d.near }, cut + 0.01); fill(0, 0.4, cut + 0.03, "power1.out");
      tl.to(cam, { ...d.seat, duration: 1.3, ease: "expo.out", onUpdate: go }, cut + 0.03);
      this.aim = d.seat; this.shotView = d.view; this.shotIds = []; this.camAimed = d.seat.tilt > 0; this.framed = null;
      return cut + 1.0;
    }
    if (!o) { this._warn(a, "nothing by that id is on screen"); return t; }
    const b = this._extent([o.id]) || { x0: home.x - 100, x1: home.x + 100, y0: home.y - 100, y1: home.y + 100, high: 0 };
    const near = { x: (b.x0 + b.x1) / 2, y: (b.y0 + b.y1) / 2, s: clamp((W / Math.max(80, b.x1 - b.x0)) * 2.6, 3, 11), tilt: this.aim?.tilt ? 58 : 0, az: 0, roll: 0, h: b.high * 0.5, dist: 1, lamp: 1 };
    this.dove = { near, seat: this.aim || { ...home, s: 1 }, view: this.shotView || "top", were: mine };
    this._glide = [0.95, 1.2];
    tl.to(cam, { ...near, duration: 1.05, ease: "power3.in", onUpdate: go }, t); fill(1, 0.32, t + 0.72, "power1.in");
    const cut = t + 1.08;
    tl.set(mine.map((x) => x.g), { visibility: "hidden" }, cut); mine.forEach((x) => { x.away = true; });
    this.floating = this.floating.filter((f) => f.scene !== this.scene);
    this._dove = cut;
    set({ ...home, s: 0.5 }, cut + 0.01); fill(0, 0.45, cut + 0.03, "power1.out");
    tl.to(cam, { s: 1, duration: 1.0, ease: "expo.out", onUpdate: go }, cut + 0.03);
    this.aim = { ...home, s: 1 }; this.shotView = "top"; this.shotIds = []; this.camAimed = false; this.framed = null;
    return cut + 0.55;
  }

  // A thing's own outline drawn on the ground: its shadow, its footprint, or its front laid flat. The
  // drawing stays when the thing is lifted away: this is where a diagram comes from.
  _trace(tl, a, o, t) {
    if (!o?.three) { this._warn(a, o ? "only a 3D thing can be traced" : "nothing by that id is on screen"); return t; }
    const id = a.as || `${a.id}-trace`, c = this.c4Name(a.color) || "c2", shape = { d: "" };
    const p = this.pos(o.id), g = this._base({ type: "outline", id, color: c }, { x: 0, y: 0 });
    const path = g.shape = el("path", { fill: `var(--m-${c})`, "fill-opacity": 0, stroke: `var(--m-${c})`, "stroke-width": 7, "stroke-linejoin": "round", "stroke-linecap": "round", pathLength: 1, "stroke-dasharray": 1, "stroke-dashoffset": 1 }, g.inner);
    g.w = o.w; g.h = o.h; g.home = o.home || p; g.three = null;
    tl.set(g.inner, { opacity: 1, scale: 1 }, t);
    tl.call(() => { const pts = this.stage.outline(o, a.how === "front" ? "front" : a.how === "footprint" ? "footprint" : "shadow"); if (pts) { shape.d = `M${pts.map((q) => q.map((v) => v.toFixed(1)).join(",")).join(" L")} Z`; path.setAttribute("d", shape.d); } }, null, t);
    tl.to(path, { attr: { "stroke-dashoffset": 0 }, duration: 1.3, ease: "power2.inOut" }, t + 0.02);
    tl.to(path, { attr: { "fill-opacity": 0.16 }, duration: 0.5 }, t + 1.0);
    return t + 1.35;
  }
}
