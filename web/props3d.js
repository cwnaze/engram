// The 3D prop library: physical models built in code, in one matte clay style, for the video engine's
// 3D stage (stage3d.js). Every model stands on y = 0, faces +z, and is about 1 unit across; the stage
// scales it to the size the storyboard asks for.
//
// A model is colored by role, not by hue, so it belongs to whatever theme is playing: `main` is the
// object's own color (a concept color, or bone), and the rest support it. Any name that isn't here but
// is a Lucide icon (icons.js) is sculpted from its line drawing: see `sculpt`.
import * as T from "./vendor/three.min.js";
import { ICONS } from "./icons.js";

const PI = Math.PI, TAU = PI * 2;

// What a model is built with. Each call adds one part to the group and returns it, so a part that moves
// can be kept (g.userData.idle(t) runs every frame with the film's clock; never random, so an export
// renders the same frame twice).
export class Kit {
  constructor(material) { this.material = material; this.g = new T.Group(); }
  put(geo, role, { x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0, s = null, parent = null } = {}) {
    const m = new T.Mesh(geo, this.material(role));
    m.position.set(x, y, z); m.rotation.set(rx, ry, rz);
    if (s != null) Array.isArray(s) ? m.scale.set(...s) : m.scale.setScalar(s);
    m.castShadow = m.receiveShadow = true;
    (parent || this.g).add(m);
    return m;
  }
  // y is the bottom of a box, cylinder or cone, so parts stack without halving anything
  box(w, h, d, role = "main", o = {}) { return this.put(new T.RoundedBoxGeometry(w, h, d, 3, Math.min(o.r ?? 0.035, w / 2.1, h / 2.1, d / 2.1)), role, { ...o, y: (o.y || 0) + h / 2 }); }
  cyl(rt, rb, h, role = "main", o = {}) { return this.put(new T.CylinderGeometry(rt, rb, h, o.n || 40), role, { ...o, y: (o.y || 0) + h / 2 }); }
  cone(r, h, role = "main", o = {}) { return this.put(new T.ConeGeometry(r, h, o.n || 40), role, { ...o, y: (o.y || 0) + h / 2 }); }
  ball(r, role = "main", o = {}) { return this.put(new T.SphereGeometry(r, 36, 24), role, o); }
  ring(R, r, role = "main", o = {}) { return this.put(new T.TorusGeometry(R, r, 14, 48, o.arc || TAU), role, o); }
  tube(pts, r, role = "main", o = {}) {
    const c = new T.CatmullRomCurve3(pts.map((p) => new T.Vector3(...p)), !!o.closed, "catmullrom", o.tension ?? 0.5);
    return this.put(new T.TubeGeometry(c, o.n || pts.length * 8, r, 10, !!o.closed), role, o);
  }
  // a flat outline (points in x, y) given thickness d
  slab(points, d, role = "main", o = {}) {
    const s = new T.Shape(points.map((p) => new T.Vector2(...p)));
    const b = Math.min(0.02, d * 0.2);
    return this.put(new T.ExtrudeGeometry(s, { depth: d - 2 * b, bevelEnabled: true, bevelSize: b, bevelThickness: b, bevelSegments: 2, curveSegments: 24 }), role, { ...o, z: (o.z || 0) - d / 2 + b });
  }
  lathe(profile, role = "main", o = {}) { return this.put(new T.LatheGeometry(profile.map((p) => new T.Vector2(...p)), 48), role, o); }
  // a rod from a to b (each [x, y, z])
  rod(a, b, r = 0.03, role = "metal") {
    const A = new T.Vector3(...a), B = new T.Vector3(...b), d = B.clone().sub(A);
    const m = this.put(new T.CylinderGeometry(r, r, d.length(), 16), role);
    m.position.copy(A).addScaledVector(d, 0.5);
    m.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), d.normalize());
    return m;
  }
  sub(x = 0, y = 0, z = 0) { const g = new T.Group(); g.position.set(x, y, z); this.g.add(g); return g; }
  idle(f) { this.g.userData.idle = f; }
}

const gearShape = (R, teeth, depth) => {
  const pts = [];
  for (let i = 0; i < teeth; i++) for (const [f, r] of [[0, R - depth], [0.22, R], [0.5, R], [0.72, R - depth]]) {
    const a = ((i + f) / teeth) * TAU; pts.push([Math.cos(a) * r, Math.sin(a) * r]);
  }
  return pts;
};
const starShape = (R, r, n = 5) => Array.from({ length: n * 2 }, (_, i) => { const a = PI / 2 + (i * PI) / n, q = i % 2 ? r : R; return [Math.cos(a) * q, Math.sin(a) * q]; });
const person = (k, x = 0, z = 0, role = "main", s = 1) => {
  k.cyl(0.075 * s, 0.17 * s, 0.46 * s, role, { x, z });
  k.ball(0.125 * s, role, { x, y: 0.58 * s, z });
};
const wheel = (k, x, y, z, r = 0.12, d = 0.08) => { k.cyl(r, r, d, "dark", { x, y: y - d / 2, z, rx: PI / 2 }); k.cyl(r * 0.45, r * 0.45, d * 1.15, "bone", { x, y: y - d * 0.575, z, rx: PI / 2 }); };

export const MODELS = {
  // ---- things that hold things
  crate: (k) => { k.box(0.86, 0.8, 0.86, "main"); for (const y of [0.04, 0.66]) k.box(0.92, 0.1, 0.92, "bone", { y }); },
  box: (k) => { k.box(0.9, 0.62, 0.9, "main"); k.box(0.16, 0.012, 0.91, "bone", { y: 0.615, r: 0.004 }); k.box(0.16, 0.2, 0.012, "bone", { y: 0.42, z: 0.452, r: 0.004 }); },
  "open-box": (k) => {
    for (const [x, z, ry] of [[0, 0.42, 0], [0, -0.42, 0], [0.42, 0, PI / 2], [-0.42, 0, PI / 2]]) k.box(0.88, 0.56, 0.05, "main", { x, z, ry });
    k.box(0.86, 0.05, 0.86, "dark");
    for (const [x, z, ry] of [[0, 0.56, 0], [0, -0.56, PI], [0.56, 0, PI / 2], [-0.56, 0, -PI / 2]]) { const f = k.sub(x, 0.55, z); f.rotation.y = ry; k.box(0.84, 0.03, 0.32, "bone", { parent: f, rx: 0.5, r: 0.01 }); }
  },
  lockers: (k) => { for (let i = 0; i < 4; i++) { const x = -0.45 + i * 0.3; k.box(0.28, 1, 0.36, i % 2 ? "bone" : "main", { x }); for (const y of [0.78, 0.83, 0.88]) k.box(0.15, 0.015, 0.01, "dark", { x, y, z: 0.182, r: 0.004 }); k.ball(0.022, "metal", { x: x + 0.09, y: 0.5, z: 0.19 }); } },
  shelf: (k) => { for (const x of [-0.48, 0.48]) k.box(0.05, 1.1, 0.32, "bone", { x }); for (const y of [0.05, 0.4, 0.75, 1.06]) k.box(0.96, 0.04, 0.32, "bone", { y }); const w = [0.09, 0.12, 0.07, 0.1, 0.13, 0.08, 0.1]; for (const y of [0.09, 0.44, 0.79]) { let x = -0.4; w.forEach((q, i) => { k.box(q - 0.012, 0.18 + ((i * 7 + y * 10) % 4) * 0.022, 0.22, ["main", "dark", "bone", "accent"][Math.floor(i + y * 10) % 4], { x: x + q / 2, y, r: 0.01 }); x += q + 0.012; }); } },
  drawer: (k) => { k.box(0.8, 1, 0.6, "bone"); for (const [y, z] of [[0.06, 0.3], [0.37, 0.3], [0.68, 0.48]]) { k.box(0.7, 0.27, 0.06, "main", { y, z }); k.box(0.2, 0.03, 0.05, "metal", { y: y + 0.13, z: z + 0.05, r: 0.012 }); if (z > 0.4) { k.box(0.66, 0.03, 0.4, "dark", { y: y + 0.01, z: 0.26 }); } } },
  bucket: (k) => { k.lathe([[0, 0.02], [0.3, 0.02], [0.42, 0.7], [0.45, 0.72], [0.45, 0.76], [0.4, 0.76], [0.28, 0.07], [0, 0.07]], "main"); k.ring(0.43, 0.014, "metal", { y: 0.74, arc: PI, rx: -0.5 }); },
  basket: (k) => { k.lathe([[0, 0], [0.34, 0], [0.48, 0.5], [0.45, 0.5], [0.31, 0.05], [0, 0.05]], "main"); for (const y of [0.12, 0.25, 0.38]) k.ring(0.36 + y * 0.27, 0.016, "bone", { y, rx: PI / 2 }); },
  jar: (k) => { k.lathe([[0, 0], [0.32, 0], [0.36, 0.05], [0.36, 0.66], [0.26, 0.78], [0.26, 0.84], [0, 0.84]], "glass"); k.cyl(0.28, 0.28, 0.1, "main", { y: 0.84 }); },
  safe: (k) => { k.box(0.9, 0.9, 0.7, "dark"); k.box(0.76, 0.76, 0.06, "main", { y: 0.07, z: 0.35 }); const d = k.sub(0, 0.45, 0.42); for (let i = 0; i < 3; i++) k.box(0.36, 0.035, 0.035, "metal", { parent: d, rz: (i * PI) / 3, y: -0.0175 }); k.cyl(0.09, 0.09, 0.06, "metal", { parent: d, rx: PI / 2, y: -0.03 }); k.idle((t) => { d.rotation.z = Math.sin(t * 0.5) * 0.8; }); },
  // ---- paper, money, everyday
  book: (k) => { k.box(0.72, 0.03, 0.96, "main", { r: 0.012 }); k.box(0.66, 0.13, 0.9, "bone", { y: 0.03, x: 0.015, r: 0.01 }); k.box(0.72, 0.03, 0.96, "main", { y: 0.16, r: 0.012 }); k.box(0.035, 0.19, 0.96, "main", { x: -0.345, r: 0.015 }); },
  books: (k) => { [["main", 0.05], ["bone", -0.12], ["accent", 0.09], ["dark", -0.04]].forEach(([role, ry], i) => { const g = k.sub(0, i * 0.17, 0); g.rotation.y = ry; k.box(0.92 - i * 0.05, 0.16, 0.66, role, { parent: g, r: 0.02 }); k.box(0.9 - i * 0.05, 0.11, 0.62, "paper", { parent: g, y: 0.025, x: 0.025, r: 0.01 }); }); },
  "open-book": (k) => { for (const s of [-1, 1]) { const g = k.sub(0, 0.03, 0); g.rotation.z = s * 0.16; k.box(0.52, 0.06, 0.76, "paper", { parent: g, x: s * 0.27, r: 0.02 }); k.box(0.55, 0.02, 0.8, "main", { parent: g, x: s * 0.28, y: -0.025, r: 0.008 }); for (let i = 0; i < 5; i++) k.box(0.36, 0.006, 0.02, "dark", { parent: g, x: s * 0.28, y: 0.058, z: -0.24 + i * 0.11, r: 0.002 }); } },
  paper: (k) => { k.box(0.74, 0.015, 0.98, "paper", { r: 0.005 }); for (let i = 0; i < 6; i++) k.box(i === 5 ? 0.3 : 0.54, 0.006, 0.022, "dark", { x: i === 5 ? -0.12 : 0, y: 0.013, z: -0.32 + i * 0.12, r: 0.002 }); },
  papers: (k) => { for (let i = 0; i < 9; i++) k.box(0.74, 0.02, 0.98, i % 4 === 2 ? "main" : "paper", { y: i * 0.022, ry: Math.sin(i * 5.3) * 0.12, r: 0.005 }); },
  envelope: (k) => { k.box(0.96, 0.05, 0.64, "main", { r: 0.02 }); k.slab([[-0.46, 0], [0.46, 0], [0, 0.36]], 0.02, "bone", { y: 0.06, z: -0.3, rx: PI / 2 }); k.cyl(0.07, 0.07, 0.03, "accent", { y: 0.055, z: 0.04 }); },
  mailbox: (k) => { k.box(0.1, 0.6, 0.1, "bone"); const g = k.sub(0, 0.6, 0); k.box(0.42, 0.24, 0.72, "main", { parent: g }); k.cyl(0.21, 0.21, 0.72, "main", { parent: g, rx: PI / 2, y: -0.12, z: 0 }); k.box(0.03, 0.26, 0.05, "accent", { x: 0.24, y: 0.78, z: 0.1, r: 0.01 }); k.box(0.03, 0.1, 0.15, "accent", { x: 0.24, y: 0.96, z: 0.15, r: 0.01 }); },
  coin: (k) => { const g = k.sub(0, 0.5, 0); k.cyl(0.46, 0.46, 0.08, "gold", { parent: g, rx: PI / 2, y: -0.04 }); k.ring(0.4, 0.025, "gold", { parent: g, z: 0.045 }); k.ring(0.4, 0.025, "gold", { parent: g, z: -0.045 }); k.idle((t) => { g.rotation.y = t * 0.9; }); },
  coins: (k) => { [[-0.28, 0, 7], [0.1, -0.14, 11], [0.3, 0.2, 4], [-0.05, 0.28, 2]].forEach(([x, z, n]) => { for (let i = 0; i < n; i++) k.cyl(0.17, 0.17, 0.052, "gold", { x: x + Math.sin(i * 3.1 + x) * 0.012, y: i * 0.056, z: z + Math.cos(i * 2.3) * 0.012 }); }); },
  cash: (k) => { for (let i = 0; i < 4; i++) { k.box(0.92, 0.09, 0.44, "main", { y: i * 0.095, ry: Math.sin(i * 4) * 0.05, r: 0.012 }); k.box(0.16, 0.094, 0.45, "bone", { y: i * 0.095, ry: Math.sin(i * 4) * 0.05, r: 0.012 }); } },
  "shopping-cart": (k) => { k.box(0.72, 0.36, 0.5, "main", { y: 0.42 }); k.box(0.64, 0.02, 0.42, "dark", { y: 0.775 }); k.rod([-0.36, 0.7, 0.2], [-0.56, 0.92, 0.2]); k.rod([-0.36, 0.7, -0.2], [-0.56, 0.92, -0.2]); k.rod([-0.56, 0.92, 0.24], [-0.56, 0.92, -0.24], 0.035, "accent"); for (const [x, z] of [[0.26, 0.2], [0.26, -0.2], [-0.26, 0.2], [-0.26, -0.2]]) { k.rod([x, 0.42, z], [x, 0.12, z], 0.02); wheel(k, x, 0.08, z, 0.08, 0.05); } },
  cup: (k) => { k.lathe([[0, 0], [0.24, 0], [0.32, 0.6], [0.29, 0.6], [0.22, 0.05], [0, 0.05]], "main"); k.cyl(0.275, 0.27, 0.02, "dark", { y: 0.5 }); k.ring(0.15, 0.035, "main", { x: 0.34, y: 0.32 }); },
  plates: (k) => { for (let i = 0; i < 7; i++) k.lathe([[0, 0], [0.26, 0], [0.48, 0.07], [0.48, 0.09], [0.25, 0.03], [0, 0.03]], i === 6 ? "main" : "bone", { y: i * 0.055 }); },
  cards: (k) => { for (let i = 0; i < 5; i++) { const g = k.sub(0, 0.02 + i * 0.012, 0.3); g.rotation.y = (2 - i) * 0.24; k.box(0.42, 0.012, 0.62, i === 4 ? "main" : "paper", { parent: g, z: -0.35, r: 0.006 }); } },
  dice: (k) => { const pip = (x, y, z) => k.ball(0.055, "dark", { x, y, z, s: [Math.abs(x) > 0.39 ? 0.4 : 1, Math.abs(y - 0.4) > 0.39 ? 0.4 : 1, Math.abs(z) > 0.39 ? 0.4 : 1] }); k.box(0.8, 0.8, 0.8, "main", { r: 0.1 }); for (const [a, b] of [[-0.2, -0.2], [0.2, 0.2], [0.2, -0.2], [-0.2, 0.2], [0, 0]]) pip(a, 0.8, b); for (const [a, b] of [[-0.2, -0.2], [0, 0], [0.2, 0.2]]) pip(a, 0.4 + b, 0.4); for (const [a, b] of [[-0.18, 0.18], [0.18, -0.18]]) pip(0.4, 0.4 + a, b); },
  domino: (k) => { k.box(0.42, 0.86, 0.14, "main", { r: 0.03 }); k.box(0.34, 0.014, 0.01, "dark", { y: 0.42, z: 0.072, r: 0.004 }); for (const [x, y] of [[0, 0.65], [-0.1, 0.12], [0.1, 0.3], [-0.1, 0.3], [0.1, 0.12]]) k.ball(0.036, "dark", { x, y, z: 0.07, s: [1, 1, 0.35] }); },
  chair: (k) => { k.box(0.6, 0.07, 0.6, "main", { y: 0.45 }); k.box(0.6, 0.55, 0.07, "main", { y: 0.52, z: -0.27 }); for (const x of [-0.25, 0.25]) for (const z of [-0.25, 0.25]) k.cyl(0.03, 0.022, 0.46, "bone", { x, z }); },
  bed: (k) => { k.box(0.72, 0.2, 1.1, "bone", { y: 0.08 }); k.box(0.7, 0.12, 0.8, "main", { y: 0.27, z: 0.14 }); k.box(0.5, 0.12, 0.22, "paper", { y: 0.28, z: -0.38, r: 0.05 }); k.box(0.74, 0.55, 0.06, "dark", { z: -0.56 }); },
  scissors: (k) => { for (const s of [-1, 1]) { const g = k.sub(0, 0.05 + s * 0.012, 0); g.rotation.y = s * 0.3; k.box(0.07, 0.02, 0.6, "metal", { parent: g, z: -0.28, r: 0.008 }); k.ring(0.12, 0.03, "main", { parent: g, z: 0.32, rx: PI / 2 }); k.box(0.05, 0.02, 0.24, "main", { parent: g, z: 0.1, r: 0.008 }); } },
  // ---- machines
  server: (k) => { k.box(0.7, 1.16, 0.62, "dark"); for (let i = 0; i < 6; i++) { k.box(0.62, 0.145, 0.03, i === 2 ? "main" : "metal", { y: 0.07 + i * 0.175, z: 0.31, r: 0.012 }); k.box(0.22, 0.02, 0.01, "dark", { x: -0.12, y: 0.13 + i * 0.175, z: 0.33, r: 0.004 }); } const leds = [0, 1, 2, 3, 4, 5].map((i) => k.ball(0.018, "light", { x: 0.23, y: 0.142 + i * 0.175, z: 0.33 })); k.idle((t) => leds.forEach((l, i) => l.scale.setScalar(Math.sin(t * (3 + i * 1.7) + i * 2) > 0 ? 1.25 : 0.55))); },
  laptop: (k) => { k.box(0.98, 0.045, 0.68, "metal", { r: 0.02 }); k.box(0.84, 0.01, 0.3, "dark", { y: 0.042, z: -0.1, r: 0.004 }); k.box(0.26, 0.008, 0.16, "bone", { y: 0.042, z: 0.2, r: 0.003 }); const g = k.sub(0, 0.04, -0.33); g.rotation.x = -0.3; k.box(0.98, 0.64, 0.035, "metal", { parent: g, r: 0.016 }); k.box(0.88, 0.54, 0.01, "screen", { parent: g, y: 0.05, z: 0.017, r: 0.004 }); for (let i = 0; i < 4; i++) k.box([0.4, 0.55, 0.3, 0.46][i], 0.035, 0.006, i === 1 ? "main" : "bone", { parent: g, x: [-0.18, -0.105, -0.23, -0.15][i], y: 0.45 - i * 0.09, z: 0.023, r: 0.003 }); },
  monitor: (k) => { k.box(0.4, 0.03, 0.26, "metal"); k.box(0.07, 0.26, 0.05, "metal"); k.box(1.04, 0.64, 0.06, "dark", { y: 0.24 }); k.box(0.96, 0.56, 0.01, "screen", { y: 0.28, z: 0.03, r: 0.004 }); k.tube([[-0.42, 0.42, 0.045], [-0.2, 0.5, 0.045], [0, 0.46, 0.045], [0.2, 0.66, 0.045], [0.42, 0.74, 0.045]], 0.014, "main"); },
  phone: (k) => { const g = k.sub(0, 0.02, 0); g.rotation.x = -0.18; k.box(0.46, 0.94, 0.05, "dark", { parent: g, r: 0.024 }); k.box(0.41, 0.86, 0.01, "screen", { parent: g, y: 0.04, z: 0.024, r: 0.004 }); for (let i = 0; i < 3; i++) k.box(0.3, 0.12, 0.008, i ? "bone" : "main", { parent: g, y: 0.68 - i * 0.18, z: 0.03, r: 0.003 }); },
  chip: (k) => { k.box(0.84, 0.05, 0.84, "main", { r: 0.02 }); k.box(0.46, 0.08, 0.46, "dark", { y: 0.05, r: 0.015 }); for (let i = 0; i < 7; i++) for (const [x, z] of [[-0.33 + i * 0.11, 0.45], [-0.33 + i * 0.11, -0.45], [0.45, -0.33 + i * 0.11], [-0.45, -0.33 + i * 0.11]]) k.box(0.05, 0.03, 0.05, "gold", { x, z, r: 0.008 }); },
  database: (k) => { for (let i = 0; i < 3; i++) { k.cyl(0.42, 0.42, 0.26, i === 1 ? "main" : "bone", { y: i * 0.3 }); k.cyl(0.38, 0.38, 0.04, "dark", { y: i * 0.3 + 0.26 }); } },
  robot: (k) => { k.box(0.5, 0.42, 0.36, "main", { y: 0.2 }); k.box(0.42, 0.3, 0.32, "bone", { y: 0.68 }); for (const x of [-0.1, 0.1]) k.ball(0.045, "light", { x, y: 0.85, z: 0.16 }); k.cyl(0.05, 0.05, 0.06, "metal", { y: 0.62 }); k.rod([0, 0.98, 0], [0, 1.1, 0], 0.015); k.ball(0.04, "accent", { y: 1.12 }); for (const x of [-0.14, 0.14]) k.box(0.12, 0.2, 0.16, "dark", { x }); for (const s of [-1, 1]) k.rod([s * 0.27, 0.52, 0], [s * 0.38, 0.26, 0.08], 0.045, "metal"); },
  clock: (k) => { const g = k.sub(0, 0.5, 0); k.cyl(0.48, 0.48, 0.14, "main", { parent: g, rx: PI / 2, y: -0.07 }); k.cyl(0.41, 0.41, 0.02, "paper", { parent: g, rx: PI / 2, y: -0.01, z: 0.075 }); for (let i = 0; i < 12; i++) k.box(0.02, i % 3 ? 0.04 : 0.08, 0.01, "dark", { parent: g, x: Math.sin((i * PI) / 6) * 0.35, y: Math.cos((i * PI) / 6) * 0.35 - 0.03, z: 0.088, rz: -(i * PI) / 6, r: 0.003 }); const hand = (l, w, role) => { const h = new T.Group(); h.position.z = 0.1; g.add(h); k.box(w, l, 0.015, role, { parent: h, r: 0.006 }); return h; }; const m = hand(0.33, 0.026, "dark"), hr = hand(0.21, 0.04, "accent"); k.idle((t) => { m.rotation.z = -t * 0.9; hr.rotation.z = -1 - t * 0.075; }); },
  hourglass: (k) => { for (const y of [0, 0.92]) k.cyl(0.34, 0.34, 0.08, "main", { y }); k.lathe([[0.27, 0.08], [0.27, 0.28], [0.04, 0.5], [0.27, 0.72], [0.27, 0.92]], "glass"); for (let i = 0; i < 3; i++) { const a = (i * TAU) / 3 + 0.5; k.cyl(0.02, 0.02, 0.86, "bone", { x: Math.cos(a) * 0.3, y: 0.07, z: Math.sin(a) * 0.3 }); } const top = k.cone(0.2, 0.2, "gold", { y: 0, rx: PI }), low = k.cone(0.24, 0.24, "gold", { y: 0 }); k.idle((t) => { const f = (t % 24) / 24; top.scale.setScalar(Math.max(0.05, 1 - f)); top.position.y = 0.52 + 0.1 * (1 - f); low.scale.set(1, Math.max(0.05, f), 1); low.position.y = 0.085 + 0.12 * f; }); },
  gear: (k) => { const g = k.sub(0, 0.5, 0); const s = new T.Shape(gearShape(0.48, 12, 0.1).map((p) => new T.Vector2(...p))); const hole = new T.Path(); hole.absarc(0, 0, 0.14, 0, TAU, true); s.holes.push(hole); k.put(new T.ExtrudeGeometry(s, { depth: 0.14, bevelEnabled: true, bevelSize: 0.012, bevelThickness: 0.012, bevelSegments: 2 }), "main", { parent: g, z: -0.07 }); k.idle((t) => { g.rotation.z = t * 0.5; }); },
  gears: (k) => { const make = (x, y, R, n, role) => { const g = k.sub(x, y, 0); k.slab(gearShape(R, n, R * 0.2), 0.14, role, { parent: g }); k.cyl(R * 0.28, R * 0.28, 0.18, "dark", { parent: g, rx: PI / 2, y: -0.09 }); return g; }; const a = make(-0.24, 0.42, 0.38, 12, "main"), b = make(0.33, 0.66, 0.24, 8, "bone"), c = make(0.36, 0.22, 0.2, 7, "accent"); k.idle((t) => { a.rotation.z = t * 0.4; b.rotation.z = -t * 0.6 + 0.2; c.rotation.z = -t * 0.69; }); },
  lever: (k) => { k.cone(0.16, 0.26, "bone", { n: 4, ry: PI / 4 }); const g = k.sub(0, 0.28, 0); k.box(1.2, 0.05, 0.2, "main", { parent: g, y: -0.025 }); k.idle((t) => { g.rotation.z = Math.sin(t * 0.9) * 0.16; }); },
  scale: (k) => { k.cyl(0.22, 0.28, 0.07, "bone"); k.cyl(0.03, 0.04, 0.86, "bone", { y: 0.06 }); const b = k.sub(0, 0.9, 0); k.box(1, 0.035, 0.05, "main", { parent: b, y: -0.018 }); const pans = [-0.46, 0.46].map((x) => { const p = k.sub(x, 0.9, 0); for (const a of [0, 2.1, 4.2]) { const q = k.rod([0, 0, 0], [Math.cos(a) * 0.19, -0.42, Math.sin(a) * 0.19], 0.006, "metal"); p.add(q); } k.lathe([[0, 0], [0.12, 0.012], [0.22, 0.06], [0.22, 0.075], [0.1, 0.03], [0, 0.02]], "main", { parent: p, y: -0.48 }); return p; }); k.idle((t) => { const a = Math.sin(t * 0.7) * 0.12; b.rotation.z = a; pans.forEach((p, i) => { const s = i ? 1 : -1; p.position.set(s * 0.46 * Math.cos(a), 0.9 + s * 0.46 * Math.sin(a), 0); }); }); },
  pendulum: (k) => { k.box(0.8, 0.05, 0.4, "bone"); for (const x of [-0.36, 0.36]) k.rod([x, 0.05, 0], [x, 1.05, 0], 0.022); k.rod([-0.38, 1.05, 0], [0.38, 1.05, 0], 0.022); const g = k.sub(0, 1.05, 0); const r = k.rod([0, 0, 0], [0, -0.72, 0], 0.008); g.add(r); k.ball(0.12, "main", { parent: g, y: -0.8 }); k.idle((t) => { g.rotation.z = Math.sin(t * 2.2) * 0.5; }); },
  spring: (k) => { const pts = Array.from({ length: 90 }, (_, i) => [Math.cos(i * 0.5) * 0.24, 0.12 + i * 0.008, Math.sin(i * 0.5) * 0.24]); const c = k.tube(pts, 0.028, "main", { n: 360 }); k.cyl(0.32, 0.32, 0.08, "bone"); const top = k.cyl(0.32, 0.32, 0.08, "bone"); k.idle((t) => { const s = 0.85 + Math.sin(t * 2.4) * 0.15; c.scale.y = s; top.position.y = 0.88 * s + 0.02; }); },
  magnet: (k) => { const g = k.sub(0, 0.5, 0); k.ring(0.3, 0.12, "main", { parent: g, arc: PI }); for (const x of [-0.3, 0.3]) { k.cyl(0.12, 0.12, 0.26, "main", { parent: g, x, y: -0.26 }); k.cyl(0.12, 0.12, 0.16, "bone", { parent: g, x, y: -0.42 }); } },
  battery: (k) => { k.cyl(0.27, 0.27, 0.66, "dark"); k.cyl(0.272, 0.272, 0.24, "main", { y: 0.62 }); k.cyl(0.1, 0.1, 0.07, "metal", { y: 0.86 }); },
  lightbulb: (k) => { k.lathe([[0, 0], [0.13, 0], [0.15, 0.05], [0.15, 0.24], [0, 0.24]], "metal"); for (const y of [0.07, 0.13, 0.19]) k.ring(0.152, 0.012, "metal", { y, rx: PI / 2 }); k.lathe([[0.14, 0.24], [0.17, 0.36], [0.31, 0.56], [0.34, 0.72], [0.28, 0.92], [0.14, 1.03], [0, 1.06]], "glow"); },
  lamp: (k) => { k.cyl(0.24, 0.26, 0.05, "main"); k.rod([0, 0.05, 0], [-0.22, 0.5, 0], 0.022); k.rod([-0.22, 0.5, 0], [0.12, 0.92, 0], 0.022); k.ball(0.04, "metal", { x: -0.22, y: 0.5 }); const g = k.sub(0.12, 0.92, 0); g.rotation.z = 0.7; k.lathe([[0.05, 0.08], [0.09, 0.06], [0.24, -0.2], [0.22, -0.2], [0.06, 0.03]], "main", { parent: g }); k.ball(0.07, "glow", { parent: g, y: -0.12 }); },
  camera: (k) => { k.box(0.86, 0.54, 0.34, "dark"); k.box(0.86, 0.16, 0.345, "main", { y: 0.38 }); k.cyl(0.21, 0.21, 0.2, "metal", { y: 0.16, z: 0.26, rx: PI / 2 }); k.cyl(0.15, 0.15, 0.03, "screen", { y: 0.245, z: 0.36, rx: PI / 2 }); k.cyl(0.07, 0.07, 0.06, "accent", { x: 0.26, y: 0.54 }); },
  "record-player": (k) => { k.box(1, 0.16, 0.8, "main"); const d = k.sub(-0.12, 0.17, 0); k.cyl(0.33, 0.33, 0.02, "dark", { parent: d }); k.cyl(0.11, 0.11, 0.022, "accent", { parent: d }); k.box(0.05, 0.004, 0.02, "bone", { parent: d, x: 0.06, y: 0.021, r: 0.001 }); k.cyl(0.05, 0.05, 0.1, "metal", { x: 0.36, y: 0.16, z: -0.24 }); k.rod([0.36, 0.25, -0.24], [0.12, 0.22, 0.12], 0.014); k.idle((t) => { d.rotation.y = -t * 2; }); },
  key: (k) => { const g = k.sub(0, 0.5, 0); k.ring(0.17, 0.055, "gold", { parent: g, y: 0.26 }); k.box(0.08, 0.6, 0.08, "gold", { parent: g, y: -0.5 }); for (const [y, w] of [[-0.48, 0.17], [-0.34, 0.13]]) k.box(w, 0.075, 0.07, "gold", { parent: g, x: w / 2, y }); },
  lock: (k) => { k.box(0.68, 0.52, 0.28, "main", { r: 0.06 }); k.ring(0.21, 0.05, "metal", { y: 0.66, arc: PI }); for (const x of [-0.21, 0.21]) k.cyl(0.05, 0.05, 0.18, "metal", { x, y: 0.5 }); k.cyl(0.055, 0.055, 0.03, "dark", { y: 0.28, z: 0.14, rx: PI / 2 }); k.box(0.045, 0.14, 0.03, "dark", { y: 0.14, z: 0.14, r: 0.01 }); },
  funnel: (k) => { k.lathe([[0.05, 0], [0.07, 0.3], [0.46, 0.8], [0.46, 0.86], [0.42, 0.86], [0.035, 0.32], [0.02, 0]], "main"); },
  pipe: (k) => { k.tube([[-0.5, 0.22, 0], [-0.15, 0.22, 0], [0.05, 0.3, 0], [0.12, 0.5, 0], [0.12, 0.9, 0]], 0.13, "main", { n: 60 }); k.cyl(0.18, 0.18, 0.08, "bone", { x: 0.12, y: 0.86 }); k.cyl(0.18, 0.18, 0.08, "bone", { x: -0.48, y: 0.18, rz: PI / 2 }); },
  valve: (k) => { k.rod([-0.55, 0.3, 0], [0.55, 0.3, 0], 0.14, "main"); k.cyl(0.05, 0.05, 0.36, "metal", { y: 0.38 }); const w = k.sub(0, 0.76, 0); k.ring(0.24, 0.035, "accent", { parent: w, rx: PI / 2 }); for (let i = 0; i < 3; i++) k.box(0.46, 0.03, 0.03, "accent", { parent: w, ry: (i * PI) / 3, y: -0.015 }); k.idle((t) => { w.rotation.y = Math.sin(t * 0.5) * 1.5; }); },
  switch: (k) => { k.box(0.5, 0.8, 0.1, "bone", { r: 0.04 }); const g = k.sub(0, 0.4, 0.06); g.rotation.x = -0.5; k.box(0.13, 0.26, 0.09, "main", { parent: g }); },
  // ---- buildings and places
  house: (k) => { k.box(0.8, 0.5, 0.66, "bone"); k.slab([[-0.5, 0], [0.5, 0], [0, 0.42]], 0.76, "main", { y: 0.49 }); k.box(0.16, 0.3, 0.03, "dark", { y: 0, z: 0.33 }); for (const x of [-0.25, 0.25]) k.box(0.15, 0.15, 0.02, "glow", { x, y: 0.22, z: 0.33, r: 0.01 }); k.box(0.11, 0.3, 0.11, "dark", { x: 0.24, y: 0.66, z: -0.12 }); },
  building: (k) => { k.box(0.56, 1.3, 0.56, "main"); for (let r = 0; r < 7; r++) for (let c = 0; c < 3; c++) k.box(0.1, 0.1, 0.014, (r * 5 + c * 3) % 4 ? "glow" : "dark", { x: -0.16 + c * 0.16, y: 0.16 + r * 0.16, z: 0.278, r: 0.006 }); k.box(0.3, 0.09, 0.3, "bone", { y: 1.29 }); },
  city: (k) => { [[-0.36, -0.2, 0.24, 0.7], [-0.08, -0.26, 0.26, 1.15], [0.24, -0.18, 0.22, 0.86], [-0.3, 0.16, 0.22, 0.42], [0.02, 0.12, 0.2, 0.6], [0.32, 0.16, 0.24, 0.34]].forEach(([x, z, w, h], i) => { k.box(w, h, w, ["bone", "main", "dark", "bone", "accent", "main"][i], { x, z }); for (let y = 0.1; y < h - 0.08; y += 0.12) k.box(w * 0.7, 0.03, 0.01, "glow", { x, y, z: z + w / 2 + 0.002, r: 0.003 }); }); },
  factory: (k) => { k.box(1, 0.44, 0.6, "main"); for (let i = 0; i < 3; i++) k.slab([[-0.16, 0], [0.16, 0], [-0.16, 0.22]], 0.6, "bone", { x: -0.32 + i * 0.32, y: 0.44 }); k.cyl(0.07, 0.09, 0.95, "dark", { x: 0.4, z: -0.18 }); for (let i = 0; i < 4; i++) k.box(0.14, 0.12, 0.02, "glow", { x: -0.34 + i * 0.22, y: 0.16, z: 0.3, r: 0.006 }); const puffs = [0, 1, 2].map(() => k.ball(0.09, "bone", { x: 0.4, y: 1, z: -0.18 })); k.idle((t) => puffs.forEach((p, i) => { const f = ((t * 0.3 + i / 3) % 1); p.position.set(0.4 + f * 0.2, 1 + f * 0.5, -0.18); p.scale.setScalar(Math.sin(f * PI) * (0.5 + f)); })); },
  temple: (k) => { k.box(1.1, 0.08, 0.7, "bone"); k.box(1, 0.07, 0.62, "bone", { y: 0.08 }); for (let i = 0; i < 5; i++) for (const z of [-0.22, 0.22]) k.cyl(0.05, 0.058, 0.5, "main", { x: -0.4 + i * 0.2, y: 0.15, z }); k.box(1, 0.07, 0.62, "bone", { y: 0.65 }); k.slab([[-0.54, 0], [0.54, 0], [0, 0.26]], 0.62, "main", { y: 0.72 }); },
  lighthouse: (k) => { k.cyl(0.42, 0.5, 0.12, "dark"); k.cyl(0.16, 0.24, 0.9, "bone", { y: 0.12 }); for (const y of [0.3, 0.64]) k.cyl(0.215 - y * 0.05, 0.23 - y * 0.05, 0.14, "main", { y: y }); k.cyl(0.12, 0.12, 0.16, "glow", { y: 1.02 }); k.cone(0.17, 0.16, "main", { y: 1.18 }); },
  bridge: (k) => { k.box(1.5, 0.06, 0.34, "bone", { y: 0.36 }); for (const x of [-0.42, 0.42]) for (const z of [-0.14, 0.14]) k.box(0.06, 0.95, 0.05, "main", { x, z }); for (const z of [-0.14, 0.14]) { k.tube([[-0.75, 0.42, z], [-0.42, 0.93, z], [0, 0.5, z], [0.42, 0.93, z], [0.75, 0.42, z]], 0.014, "metal", { n: 60 }); for (const x of [-0.25, -0.12, 0, 0.12, 0.25]) k.rod([x, 0.42, z], [x, 0.5 + 3.2 * x * x, z], 0.006); } },
  door: (k) => { k.box(0.72, 1.1, 0.08, "bone"); const g = k.sub(-0.29, 0, 0.03); g.rotation.y = -0.7; k.box(0.58, 1.02, 0.05, "main", { parent: g, x: 0.29 }); k.ball(0.035, "gold", { parent: g, x: 0.5, y: 0.5, z: 0.05 }); k.box(0.58, 1.02, 0.02, "dark", { z: 0.035, r: 0.005 }); },
  stairs: (k) => { for (let i = 0; i < 6; i++) k.box(0.6, 0.14 * (i + 1), 0.17, i === 5 ? "main" : "bone", { z: 0.42 - i * 0.165, r: 0.015 }); },
  ladder: (k) => { const g = k.sub(0, 0, 0); g.rotation.x = -0.2; for (const x of [-0.2, 0.2]) k.box(0.06, 1.3, 0.06, "main", { parent: g, x }); for (let i = 0; i < 6; i++) k.box(0.4, 0.045, 0.05, "bone", { parent: g, y: 0.12 + i * 0.21 }); },
  road: (k) => { k.box(1.6, 0.03, 0.5, "dark", { r: 0.01 }); for (let i = 0; i < 5; i++) k.box(0.18, 0.006, 0.03, "bone", { x: -0.6 + i * 0.3, y: 0.028, r: 0.002 }); },
  signpost: (k) => { k.cyl(0.035, 0.04, 1.1, "bone"); k.slab([[-0.32, -0.09], [0.26, -0.09], [0.38, 0], [0.26, 0.09], [-0.32, 0.09]], 0.05, "main", { x: 0.12, y: 0.92, z: 0.04 }); k.slab([[0.32, -0.09], [-0.26, -0.09], [-0.38, 0], [-0.26, 0.09], [0.32, 0.09]], 0.05, "accent", { x: -0.12, y: 0.66, z: 0.04 }); },
  flag: (k) => { k.cyl(0.14, 0.17, 0.05, "bone"); k.cyl(0.018, 0.018, 1.15, "metal", { y: 0.04 }); const n = 7, bits = Array.from({ length: n }, (_, i) => k.box(0.092, 0.36, 0.016, "main", { x: 0.06 + i * 0.086, y: 0.78, r: 0.006 })); k.idle((t) => bits.forEach((b, i) => { b.position.z = Math.sin(t * 3 - i * 0.8) * 0.018 * i; b.rotation.y = Math.cos(t * 3 - i * 0.8) * 0.05 * i; })); },
  pin: (k) => { const g = k.sub(0, 0, 0); k.cone(0.2, 0.5, "main", { parent: g, rx: PI, y: -0.02 }); k.ball(0.25, "main", { parent: g, y: 0.62 }); k.ball(0.1, "paper", { parent: g, y: 0.64, z: 0.18 }); k.idle((t) => { g.position.y = Math.abs(Math.sin(t * 1.6)) * 0.05; }); },
  // ---- transport
  car: (k) => { k.box(1.1, 0.24, 0.5, "main", { y: 0.12, r: 0.07 }); k.box(0.58, 0.22, 0.44, "bone", { x: -0.04, y: 0.34, r: 0.07 }); k.box(0.5, 0.13, 0.445, "dark", { x: -0.04, y: 0.37, r: 0.03 }); for (const x of [-0.34, 0.34]) for (const z of [-0.24, 0.24]) wheel(k, x, 0.13, z, 0.13, 0.08); for (const z of [-0.16, 0.16]) k.ball(0.04, "glow", { x: 0.55, y: 0.25, z }); },
  truck: (k) => { k.box(0.86, 0.56, 0.5, "bone", { x: -0.2, y: 0.16 }); k.box(0.34, 0.42, 0.48, "main", { x: 0.44, y: 0.14, r: 0.05 }); k.box(0.02, 0.16, 0.4, "dark", { x: 0.61, y: 0.34, r: 0.006 }); for (const x of [-0.44, -0.1, 0.42]) for (const z of [-0.24, 0.24]) wheel(k, x, 0.12, z, 0.12, 0.08); },
  train: (k) => { k.box(1.2, 0.5, 0.46, "main", { y: 0.14, r: 0.06 }); k.box(1.16, 0.05, 0.4, "bone", { y: 0.63 }); for (let i = 0; i < 4; i++) k.box(0.18, 0.18, 0.47, "glow", { x: -0.42 + i * 0.28, y: 0.34, r: 0.02 }); for (const x of [-0.42, -0.2, 0.2, 0.42]) for (const z of [-0.2, 0.2]) wheel(k, x, 0.1, z, 0.1, 0.06); k.box(0.12, 0.05, 0.08, "metal", { x: 0.65, y: 0.16 }); k.box(0.12, 0.05, 0.08, "metal", { x: -0.65, y: 0.16 }); },
  ship: (k) => { k.slab([[-0.6, 0.3], [0.66, 0.34], [0.46, 0], [-0.46, 0]], 0.36, "main"); k.box(0.5, 0.18, 0.26, "bone", { x: -0.12, y: 0.32 }); k.box(0.26, 0.14, 0.2, "bone", { x: -0.16, y: 0.5 }); k.cyl(0.055, 0.055, 0.26, "accent", { x: -0.2, y: 0.62 }); k.idle((t) => { k.g.children.forEach((c) => { c.userData.y0 ??= c.position.y; c.position.y = c.userData.y0 + Math.sin(t * 1.3) * 0.015; }); }); },
  rocket: (k) => { k.lathe([[0, 0.14], [0.17, 0.14], [0.21, 0.4], [0.2, 0.75], [0.1, 1.05], [0, 1.2]], "bone"); k.lathe([[0.135, 0.98], [0.1, 1.055], [0, 1.21]], "main"); for (let i = 0; i < 3; i++) { const g = k.sub(0, 0, 0); g.rotation.y = (i * TAU) / 3; k.slab([[0.17, 0.16], [0.36, 0], [0.36, 0.2], [0.19, 0.46]], 0.04, "main", { parent: g }); } k.cyl(0.075, 0.075, 0.03, "screen", { y: 0.7, z: 0.19, rx: PI / 2 }); const f = k.cone(0.1, 0.26, "glow", { rx: PI, y: -0.1 }); k.idle((t) => { f.scale.set(1, 0.8 + Math.sin(t * 21) * 0.2, 1); }); },
  plane: (k) => { const g = k.sub(0, 0.4, 0); k.tube([[-0.55, 0.02, 0], [-0.3, 0, 0], [0.3, 0, 0], [0.55, -0.02, 0]], 0.1, "bone", { parent: g }); k.ball(0.1, "bone", { parent: g, x: 0.55, y: -0.02 }); k.box(0.26, 0.025, 1.2, "main", { parent: g, y: -0.03 }); k.box(0.14, 0.02, 0.42, "main", { parent: g, x: -0.5, y: 0.03 }); k.slab([[-0.6, 0.05], [-0.42, 0.05], [-0.56, 0.32], [-0.64, 0.32]], 0.025, "accent", { parent: g }); k.idle((t) => { g.position.y = 0.45 + Math.sin(t) * 0.03; g.rotation.x = Math.sin(t * 0.7) * 0.06; }); },
  satellite: (k) => { const g = k.sub(0, 0.55, 0); k.box(0.26, 0.34, 0.26, "bone", { parent: g, y: -0.17 }); for (const s of [-1, 1]) { k.box(0.44, 0.02, 0.28, "main", { parent: g, x: s * 0.4, rx: 0.4 }); } k.lathe([[0, 0], [0.1, 0.02], [0.18, 0.1], [0.17, 0.11], [0, 0.03]], "metal", { parent: g, y: 0.18 }); k.idle((t) => { g.rotation.y = t * 0.3; }); },
  // ---- people
  person: (k) => { person(k, 0, 0, "main", 1.45); },
  people: (k) => { [[-0.34, 0.1], [0.36, 0.08], [-0.16, -0.24], [0.18, -0.26], [0, 0.26]].forEach(([x, z], i) => person(k, x, z, i === 4 ? "main" : "bone", 1 + (i % 3) * 0.08)); },
  crowd: (k) => { for (let i = 0; i < 25; i++) person(k, -0.52 + (i % 5) * 0.26 + Math.sin(i * 7) * 0.03, -0.52 + Math.floor(i / 5) * 0.26 + Math.cos(i * 5) * 0.03, i === 12 ? "main" : i % 3 ? "bone" : "dark", 0.68 + (i % 4) * 0.03); },
  queue: (k) => { for (let i = 0; i < 6; i++) person(k, 0.75 - i * 0.3, Math.sin(i * 4) * 0.03, i === 0 ? "main" : "bone", 0.95 + (i % 3) * 0.05); },
  // ---- nature and science
  tree: (k) => { k.cyl(0.05, 0.08, 0.4, "dark"); k.ball(0.3, "main", { y: 0.66 }); k.ball(0.22, "main", { x: 0.18, y: 0.52, z: 0.08 }); k.ball(0.2, "main", { x: -0.17, y: 0.55, z: 0.05 }); },
  pine: (k) => { k.cyl(0.05, 0.06, 0.2, "dark"); [[0.36, 0.42, 0.16], [0.29, 0.38, 0.4], [0.2, 0.34, 0.64]].forEach(([r, h, y]) => k.cone(r, h, "main", { y, n: 18 })); },
  plant: (k) => { k.lathe([[0, 0], [0.18, 0], [0.24, 0.3], [0.27, 0.3], [0.27, 0.36], [0, 0.34]], "bone"); for (let i = 0; i < 6; i++) { const a = (i * TAU) / 6; k.tube([[0, 0.34, 0], [Math.cos(a) * 0.1, 0.66, Math.sin(a) * 0.1], [Math.cos(a) * 0.34, 0.8 + (i % 2) * 0.12, Math.sin(a) * 0.34]], 0.032, "main"); k.ball(0.09, "main", { x: Math.cos(a) * 0.36, y: 0.82 + (i % 2) * 0.12, z: Math.sin(a) * 0.36, s: [1, 0.5, 1] }); } },
  mountain: (k) => { k.cone(0.62, 0.92, "main", { n: 7 }); k.cone(0.215, 0.32, "paper", { y: 0.605, n: 7 }); k.cone(0.4, 0.55, "dark", { x: 0.44, z: 0.16, n: 6 }); },
  island: (k) => { k.cyl(0.6, 0.66, 0.1, "gold", { n: 24 }); k.cone(0.42, 0.34, "main", { y: 0.08, n: 9 }); k.tube([[0.2, 0.2, 0.1], [0.26, 0.5, 0.1], [0.36, 0.7, 0.1]], 0.03, "dark"); for (let i = 0; i < 5; i++) { const a = (i * TAU) / 5; k.tube([[0.36, 0.7, 0.1], [0.36 + Math.cos(a) * 0.14, 0.75, 0.1 + Math.sin(a) * 0.14], [0.36 + Math.cos(a) * 0.26, 0.64, 0.1 + Math.sin(a) * 0.26]], 0.024, "accent"); } },
  globe: (k) => { k.cyl(0.22, 0.27, 0.06, "bone"); k.cyl(0.025, 0.025, 0.14, "metal", { y: 0.05 }); k.ring(0.46, 0.018, "metal", { y: 0.62, arc: PI, rz: -PI / 2 + 0.4 }); const g = k.sub(0, 0.62, 0); g.rotation.z = -0.4; const w = new T.Group(); g.add(w); k.ball(0.4, "main", { parent: w }); for (const [la, lo, s] of [[0.5, 0, 0.2], [0.1, 0.5, 0.17], [-0.4, 0.3, 0.13], [0.6, 1.9, 0.26], [0, 2.4, 0.15], [-0.4, 3.3, 0.14], [0.4, 4.1, 0.18]]) k.ball(s, "bone", { parent: w, x: Math.cos(la) * Math.cos(lo) * 0.345 * (1.02 - s * 0.45), y: Math.sin(la) * 0.345 * (1.02 - s * 0.45), z: Math.cos(la) * Math.sin(lo) * 0.345 * (1.02 - s * 0.45) }); k.idle((t) => { w.rotation.y = t * 0.35; }); },
  planet: (k) => { const g = k.sub(0, 0.55, 0); g.rotation.z = 0.35; k.ball(0.34, "main", { parent: g }); k.put(new T.RingGeometry(0.44, 0.64, 64), "bone", { parent: g, rx: -PI / 2 }).material.side = T.DoubleSide; k.idle((t) => { g.rotation.y = t * 0.3; }); },
  sun: (k) => { const g = k.sub(0, 0.55, 0); k.ball(0.32, "glow", { parent: g }); for (let i = 0; i < 10; i++) { const a = (i * TAU) / 10; k.cone(0.055, 0.16, "gold", { parent: g, x: Math.cos(a) * 0.45, y: Math.sin(a) * 0.45 - 0.08, rz: a - PI / 2 }); } k.idle((t) => { g.rotation.z = t * 0.12; }); },
  cloud: (k) => { const g = k.sub(0, 0.45, 0); for (const [x, y, r] of [[-0.34, 0, 0.2], [-0.08, 0.1, 0.29], [0.2, 0.05, 0.24], [0.42, -0.03, 0.16]]) k.ball(r, "main", { parent: g, x, y }); k.idle((t) => { g.position.x = Math.sin(t * 0.4) * 0.05; }); },
  ball: (k) => { k.ball(0.42, "main", { y: 0.42 }); },
  flask: (k) => { k.lathe([[0, 0.02], [0.4, 0.02], [0.43, 0.08], [0.12, 0.62], [0.12, 0.92], [0.16, 0.95], [0.16, 0.98]], "glass"); k.lathe([[0, 0.05], [0.37, 0.05], [0.385, 0.1], [0.24, 0.36], [0, 0.36]], "main"); const b = [0, 1, 2, 3].map((i) => k.ball(0.03 + i * 0.006, "bone")); k.idle((t) => b.forEach((q, i) => { const f = (t * 0.35 + i * 0.27) % 1; q.position.set(Math.sin(i * 9) * 0.12 * (1 - f), 0.1 + f * 0.6, Math.cos(i * 7) * 0.1); q.scale.setScalar(Math.sin(f * PI)); })); },
  atom: (k) => { const g = k.sub(0, 0.55, 0); for (const [x, y, z, r] of [[0.05, 0.03, 0, "main"], [-0.06, 0.02, 0.04, "accent"], [0.01, -0.06, -0.03, "main"], [0, 0.04, -0.07, "accent"]]) k.ball(0.085, r, { parent: g, x, y, z }); const e = [0, 1, 2].map((i) => { const o = new T.Group(); o.rotation.set(PI / 2, (i * PI) / 3, 0, "YXZ"); g.add(o); k.ring(0.46, 0.008, "bone", { parent: o }); return k.ball(0.045, "light", { parent: o }); }); k.idle((t) => e.forEach((q, i) => { const a = t * (1.8 + i * 0.35) + i * 2; q.position.set(Math.cos(a) * 0.46, Math.sin(a) * 0.46, 0); })); },
  dna: (k) => { const g = k.sub(0, 0, 0), n = 18, P = (i, s) => { const a = i * 0.42 + s * PI; return [Math.cos(a) * 0.24, 0.05 + i * 0.066, Math.sin(a) * 0.24]; }; for (const s of [0, 1]) k.tube(Array.from({ length: n }, (_, i) => P(i, s)), 0.034, s ? "main" : "bone", { parent: g, n: 120 }); for (let i = 1; i < n - 1; i += 2) g.add(k.rod(P(i, 0), P(i, 1), 0.018, i % 4 === 1 ? "accent" : "metal")); k.idle((t) => { g.rotation.y = t * 0.5; }); },
  molecule: (k) => { const A = [[0, 0.5, 0, 0.17, "main"], [-0.34, 0.3, 0.05, 0.11, "bone"], [0.34, 0.32, 0.08, 0.11, "bone"], [0.05, 0.88, -0.1, 0.11, "accent"], [0.02, 0.36, -0.36, 0.1, "bone"]]; A.forEach(([x, y, z, r, role], i) => { k.ball(r, role, { x, y, z }); if (i) k.rod([0, 0.5, 0], [x, y, z], 0.032, "metal"); }); },
  cell: (k) => { k.ball(0.48, "glass", { y: 0.42, s: [1, 0.8, 1] }); k.ball(0.17, "main", { x: 0.05, y: 0.4 }); for (const [x, y, z] of [[-0.24, 0.36, 0.1], [0.24, 0.3, 0.16], [-0.1, 0.55, -0.2], [0.1, 0.25, -0.22]]) k.ball(0.065, "accent", { x, y, z, s: [1.6, 0.8, 0.8], ry: x * 9 }); },
  heart: (k) => { k.slab(Array.from({ length: 48 }, (_, i) => { const a = (i / 48) * TAU; return [0.028 * 16 * Math.sin(a) ** 3, 0.028 * (13 * Math.cos(a) - 5 * Math.cos(2 * a) - 2 * Math.cos(3 * a) - Math.cos(4 * a))]; }), 0.24, "main", { y: 0.5 }); const m = k.g.children[0]; k.idle((t) => { const p = (t * 1.1) % 1; m.scale.setScalar(1 + Math.exp(-p * 9) * Math.sin(p * 20) * 0.09); }); },
  thermometer: (k) => { k.cyl(0.075, 0.075, 0.86, "glass", { y: 0.2 }); k.ball(0.15, "main", { y: 0.15 }); const m = k.cyl(0.04, 0.04, 0.6, "main", { y: 0.2 }); k.idle((t) => { const s = 0.6 + Math.sin(t * 0.5) * 0.35; m.scale.y = s; m.position.y = 0.2 + 0.3 * s; }); },
  telescope: (k) => { for (let i = 0; i < 3; i++) { const a = (i * TAU) / 3; k.rod([0, 0.6, 0], [Math.cos(a) * 0.36, 0, Math.sin(a) * 0.36], 0.024, "bone"); } const g = k.sub(0, 0.66, 0); g.rotation.z = 0.5; k.cyl(0.1, 0.1, 0.66, "main", { parent: g, rz: -PI / 2, y: -0.33, x: 0.05 }); k.cyl(0.125, 0.125, 0.12, "dark", { parent: g, rz: -PI / 2, y: -0.06, x: 0.38 }); k.cyl(0.06, 0.06, 0.18, "metal", { parent: g, rz: -PI / 2, y: -0.09, x: -0.34 }); },
  magnifier: (k) => { const g = k.sub(0, 0.62, 0); k.ring(0.3, 0.045, "main", { parent: g }); k.cyl(0.28, 0.28, 0.02, "glass", { parent: g, rx: PI / 2, y: -0.01 }); k.cyl(0.05, 0.06, 0.42, "dark", { parent: g, y: -0.76 }); },
  // ---- tokens
  arrow: (k) => { k.slab([[-0.5, -0.1], [0.1, -0.1], [0.1, -0.26], [0.5, 0], [0.1, 0.26], [0.1, 0.1], [-0.5, 0.1]], 0.16, "main", { y: 0.34 }); },
  star: (k) => { k.slab(starShape(0.48, 0.21), 0.18, "main", { y: 0.46 }); },
  trophy: (k) => { k.box(0.36, 0.14, 0.36, "dark"); k.cyl(0.05, 0.1, 0.2, "gold", { y: 0.14 }); k.lathe([[0, 0.32], [0.12, 0.34], [0.28, 0.62], [0.31, 0.92], [0.28, 0.92], [0.1, 0.42], [0, 0.4]], "gold"); for (const s of [-1, 1]) k.ring(0.13, 0.025, "gold", { x: s * 0.33, y: 0.7 }); },
  target: (k) => { const g = k.sub(0, 0.5, 0); [[0.48, "main"], [0.36, "paper"], [0.24, "main"], [0.12, "paper"]].forEach(([r, role], i) => k.cyl(r, r, 0.06 + i * 0.014, role, { parent: g, rx: PI / 2, y: -0.03 - i * 0.007 })); },
  puzzle: (k) => { const p = (x, z, role) => { k.box(0.42, 0.14, 0.42, role, { x, z, r: 0.02 }); }; p(-0.23, -0.23, "bone"); p(0.23, -0.23, "bone"); p(-0.23, 0.23, "bone"); const g = k.sub(0.27, 0.22, 0.27); g.rotation.set(0.12, 0.25, 0.1); k.box(0.42, 0.14, 0.42, "main", { parent: g, r: 0.02 }); },
  chess: (k) => { k.lathe([[0, 0], [0.28, 0], [0.28, 0.08], [0.18, 0.16], [0.12, 0.3], [0.1, 0.56], [0.2, 0.62], [0.1, 0.68], [0.17, 0.92], [0.12, 0.98], [0, 1]], "main"); k.ball(0.06, "main", { y: 1.03 }); },
  chain: (k) => { for (let i = 0; i < 5; i++) k.ring(0.13, 0.04, i === 2 ? "main" : "metal", { x: -0.44 + i * 0.22, y: 0.2, rx: i % 2 ? PI / 2 : 0, s: [1.25, 1, 1] }); },
};

// other names a storyboard is likely to use for what's here
const ALIAS = { package: "box", "package-open": "open-box", boxes: "crate", "book-open": "open-book", library: "shelf", bookshelf: "shelf", file: "paper", document: "paper", note: "paper", files: "papers", mail: "envelope", letter: "envelope",
  money: "coins", "piggy-bank": "coins", banknote: "cash", dollar: "coin", cart: "shopping-cart", coffee: "cup", mug: "cup", plate: "plates", die: "dice", dominoes: "domino", computer: "laptop", screen: "monitor", smartphone: "phone", cpu: "chip", processor: "chip",
  memory: "chip", bot: "robot", watch: "clock", timer: "hourglass", settings: "gear", cog: "gear", bulb: "lightbulb", idea: "lightbulb", vault: "safe", tower: "building", skyscraper: "building", bank: "temple", museum: "temple", landmark: "temple",
  home: "house", "map-pin": "pin", vehicle: "car", "train-front": "train", boat: "ship", airplane: "plane", user: "person", users: "people", team: "people", line: "queue", forest: "pine", hill: "mountain", earth: "globe", world: "globe", "flask-conical": "flask",
  beaker: "flask", "test-tube": "flask", search: "magnifier", award: "trophy", bullseye: "target", sphere: "ball", link: "chain", balance: "scale", pawn: "chess", street: "road", cabinet: "drawer", filter: "funnel" };

export const modelOf = (name) => { const n = String(name || "").toLowerCase().trim(); return MODELS[n] ? n : ALIAS[n] || (ICONS[n] ? `icon:${n}` : null); };

// Any Lucide line drawing as a standing sculpture: its strokes bent out of round bar, on a puck.
function sculpt(k, name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  Object.assign(svg.style, { position: "absolute", left: "-9999px", width: "24px", height: "24px" });
  document.body.append(svg);
  const S = 1 / 24;
  for (const [tag, attrs] of ICONS[name]) {
    const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [a, v] of Object.entries(attrs)) e.setAttribute(a, v);
    svg.append(e);
    let total = 0;
    try { total = e.getTotalLength(); } catch { continue; }
    if (total < 0.4) { const p = e.getPointAtLength(0); k.ball(0.05, "main", { x: (p.x - 12) * S, y: (24 - p.y) * S + 0.06, z: 0 }); continue; }
    // a path can lift its pen (several "M"s): a jump longer than the step starts a new bar
    const n = Math.max(4, Math.ceil(total / 0.7)), runs = [[]];
    let prev = null;
    for (let i = 0; i <= n; i++) {
      const p = e.getPointAtLength((i / n) * total);
      if (prev && Math.hypot(p.x - prev.x, p.y - prev.y) > (total / n) * 1.6) runs.push([]);
      runs.at(-1).push([(p.x - 12) * S, (24 - p.y) * S + 0.06, 0]);
      prev = p;
    }
    for (const r of runs) {
      if (r.length < 2) continue;
      k.tube(r, 0.042, "main", { n: r.length * 3, tension: 0.2 });
      k.ball(0.042, "main", { x: r[0][0], y: r[0][1] }); k.ball(0.042, "main", { x: r.at(-1)[0], y: r.at(-1)[1] });
    }
  }
  svg.remove();
  k.cyl(0.4, 0.43, 0.06, "bone");
}

export function buildModel(name, material) {
  const k = new Kit(material), m = modelOf(name);
  if (m?.startsWith("icon:")) sculpt(k, m.slice(5));
  else (MODELS[m] || MODELS.crate)(k);
  // how tall it stands and how wide it is, for framing, labels and exploded views
  const b = new T.Box3().setFromObject(k.g);
  k.g.userData.size = { w: b.max.x - b.min.x, h: b.max.y, d: b.max.z - b.min.z };
  return k.g;
}
