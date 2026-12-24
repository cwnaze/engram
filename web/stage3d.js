// The video engine's 3D stage. The flat canvas motion.js draws on becomes the ground of a real space:
// at tilt 0 the camera looks straight down and the frame is exactly the 2D frame, pixel for pixel; tilt
// it and the same drawing lies in perspective with physical things standing on it. So going from a thing
// to its diagram is one unbroken camera move, never a cut.
//
// Three layers, back to front, all driven by motion.cam:
//   back   a WebGL ground and sky (the set: table, space, field, city, stage)
//   svg    motion.js's drawing, laid on the ground with a CSS matrix3d
//   front  a WebGL layer of the 3D things and the shadows they cast on the drawing
// with motion's HUD (titles, names, labels) over the top, in screen space.
//
// Every 3D thing has an ordinary (empty) SVG group in motion.objs and follows it, so the engine's own
// actions (move, swap, focus, exit, pointers, edges, camera focus) work on it unchanged.
// Units: 100 canvas px = 1. World x is canvas x, world z is canvas y, up is y.
// Everything is a function of the timeline and `clock`, never of real time or chance: an export seeks
// to a frame and gets the same picture as the player.
/* global gsap */
import * as T from "./vendor/three.min.js";
import { buildModel, modelOf } from "./props3d.js";

const U = 100, FOV = 30, TAN = Math.tan((FOV * Math.PI) / 360), RAD = Math.PI / 180;
export const SETS = ["table", "space", "field", "city", "stage"];
const FACES = new Set(["text", "term", "caption", "title", "counter"]);
const STANDS = new Set(["prop", "solid", "block", "bar", "vector3"]); // what stands on a surface it's put on
export const TYPES_3D = new Set(["prop", "blocks", "bars3", "surface", "space", "vector3", "point3", "plane3", "curve3", "solid", "swarm"]);

const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const col = (v, fallback = "#888888") => { const c = new T.Color(); const s = v && !/^transparent$/.test(v) ? v : fallback; try { c.set(s.replace(/\s*\/\s*[\d.]+%?/, "")); } catch { c.set(fallback); } return c; };
const mix = (a, b, k) => a.clone().lerp(b, k);
const luma = (c) => 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b; // linear
const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const smooth = (x) => { x = clamp(x); return x * x * (3 - 2 * x); };
// a repeatable "random" number in 0..1 for index i
const rnd = (i, s = 0) => { const x = Math.sin(i * 127.1 + s * 311.7) * 43758.5453; return x - Math.floor(x); };

const NOISE = `
float hash(vec2 p){ p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f);
  return mix(mix(hash(i), hash(i+vec2(1,0)), f.x), mix(hash(i+vec2(0,1)), hash(i+vec2(1,1)), f.x), f.y); }
float fbm(vec2 p){ float a = .5, s = 0.; for (int i = 0; i < 4; i++) { s += a * noise(p); p = p * 2.03 + 7.1; a *= .5; } return s; }`;

const GROUND = {
  vertexShader: "varying vec3 vP; void main(){ vec4 w = modelMatrix * vec4(position, 1.); vP = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }",
  fragmentShader: `
varying vec3 vP;
uniform vec3 uA, uB, uLine, uFar, uWarm; uniform vec2 uAt; uniform float uLamp, uTilt, uZoom, uDark;
uniform float uTable, uSpace, uField, uCity, uStage;
${NOISE}
float line(float v, float w){ float d = abs(fract(v - .5) - .5), f = fwidth(v); return 1. - smoothstep(w * .5, w * .5 + f * 1.5, d); }
void main(){
  vec2 p = vP.xz; float d = length((p - uAt) * vec2(.72, 1.));
  float R = 11. * uLamp / uZoom;
  float pool = exp(-pow(d / R, 2.) * .9);                       // the lamp's pool of light
  vec3 c = mix(uB, uA, clamp(pool * 1.05, 0., 1.));
  c += uWarm * pool * pool * mix(.004, .010, uDark) * (1. - uSpace);
  float near = 1. - smoothstep(R * 1.3, R * 3.4, d);
  // the table: small faint dots, far apart. Enough to see the ground lean and slide, never a grid behind the work
  vec2 q = (fract(p / 1.2 + .5) - .5) * 1.2; float s = length(q), sw = fwidth(s);
  c = mix(c, uLine, (1. - smoothstep(.018, .018 + sw * 1.5, s)) * mix(.11, .19, uTilt) * uTable * near * near);
  float h = fbm(p * .16 + 3.) * 9.;                              // a field: contour lines, as on a survey map
  c = mix(c, uLine, line(h, .02) * mix(.035, .11, uTilt) * uField * near);

  vec2 b = abs(fract(p / 3.2) - .5); float road = smoothstep(.405, .412, max(b.x, b.y)); // city blocks
  c = mix(c, mix(c, uLine, .075), road * uCity * near * mix(.22, .8, uTilt));
  float dash = step(.5, fract((b.x > b.y ? p.y : p.x) * 1.6)) * smoothstep(.492, .496, max(b.x, b.y));
  c = mix(c, uLine, dash * mix(.03, .2, uTilt) * uCity * near);
  float r = length(p - uAt);                                     // deep space: the faintest orbits
  c = mix(c, uLine, line(r / 2.7, .006) * mix(.0, .085, uTilt) * uSpace * near);
  c = mix(c, uB * .55, uStage * (1. - pool) * mix(.35, .9, uDark));
  float fog = smoothstep(16., 74., d * uZoom) ;
  c = mix(c, uFar, fog * uTilt);
  c += (hash(gl_FragCoord.xy) - .5) / 255.;                      // no banding in the dark
  float a = 1. - uSpace * uTilt * smoothstep(R * .9, R * 2.2, d);
  gl_FragColor = vec4(c, a);
  #include <colorspace_fragment>
}`,
};
const SKY = {
  vertexShader: "varying vec2 vUv; void main(){ vUv = position.xy; gl_Position = vec4(position.xy, 1., 1.); }",
  fragmentShader: `
varying vec2 vUv; uniform vec3 uFar, uTop, uStar; uniform mat3 uCam; uniform vec2 uTan; uniform float uSpace;
${NOISE}
void main(){
  vec3 v = normalize(uCam * vec3(vUv * uTan, -1.));
  vec3 c = mix(uFar, uTop, smoothstep(-.05, .55, v.y));
  vec2 q = vec2(atan(v.x, -v.z) * 9., asin(clamp(v.y, -1., 1.)) * 9.);
  float n = fbm(q * .35 + 11.); c += uStar * .07 * uSpace * smoothstep(.45, .85, n);
  for (int i = 0; i < 2; i++) { vec2 g = q * (i == 0 ? 3.1 : 6.3) + float(i) * 17., id = floor(g), f = fract(g) - .5;
    float h = hash(id); vec2 o = (vec2(hash(id + 3.1), hash(id + 9.7)) - .5) * .7;
    c = mix(c, uStar, uSpace * step(.80, h) * smoothstep(.085 * h, .0, length(f - o)) * (.35 + .65 * hash(id + 5.))); }
  c += (hash(gl_FragCoord.xy) - .5) / 255.;
  gl_FragColor = vec4(c, 1.);
  #include <colorspace_fragment>
}`,
};

export class Stage3D {
  constructor(motion, host) {
    this.m = motion; this.host = host;
    this.clock = 0;       // film time: idle motion (a gear turning) and the camera's drift read it
    this.running = () => false; // the live player says when time passes; a film sets `clock` itself
    this.things = new Map();
    this.look = { table: 1, space: 0, field: 0, city: 0, stage: 0 }; // how much of each set is up
    this.light = { az: -38, el: 52 };
    this.quality = Math.min(1.5, window.devicePixelRatio || 1);
    this.sig = "";
    if (getComputedStyle(host).position === "static") host.style.position = "relative";
    const layer = (cls) => { const c = document.createElement("canvas"); c.className = `m-gl ${cls}`; c.setAttribute("aria-hidden", "true"); return c; };
    this.backEl = layer("m-gl-back"); this.frontEl = layer("m-gl-front");
    host.insertBefore(this.backEl, motion.svg);
    motion.svg.after(this.frontEl);
    try { this.back = new T.WebGLRenderer({ canvas: this.backEl, antialias: false, alpha: false, preserveDrawingBuffer: true, powerPreference: "low-power" }); }
    catch { this.ok = false; this.backEl.remove(); this.frontEl.remove(); return; } // no WebGL: motion.js keeps its flat ground
    this.ok = true;
    this.cam3 = new T.PerspectiveCamera(FOV, 16 / 9, 0.1, 600);
    this.cam3.matrixAutoUpdate = false;
    this.backScene = new T.Scene(); this.scene = new T.Scene();
    const un = (o) => Object.fromEntries(Object.entries(o).map(([k, value]) => [k, { value }]));
    this.sky = new T.Mesh(new T.PlaneGeometry(2, 2), new T.ShaderMaterial({ ...SKY, depthTest: false, depthWrite: false,
      uniforms: un({ uFar: new T.Color(), uTop: new T.Color(), uStar: new T.Color(), uCam: new T.Matrix3(), uTan: new T.Vector2(), uSpace: 0 }) }));
    this.sky.frustumCulled = false; this.sky.renderOrder = -2;
    this.ground = new T.Mesh(new T.PlaneGeometry(1, 1), new T.ShaderMaterial({ ...GROUND, transparent: true, depthTest: false,
      uniforms: un({ uA: new T.Color(), uB: new T.Color(), uLine: new T.Color(), uFar: new T.Color(), uWarm: new T.Color(), uAt: new T.Vector2(),
        uLamp: 1, uTilt: 0, uZoom: 1, uDark: 1, uTable: 1, uSpace: 0, uField: 0, uCity: 0, uStage: 0 }) }));
    this.ground.rotation.x = -Math.PI / 2; this.ground.scale.set(1600, 1600, 1); this.ground.renderOrder = -1;
    this.backScene.add(this.sky, this.ground);
    this.palette();
    this._size = () => { this.sig = ""; };
    this.watch = new ResizeObserver(this._size); this.watch.observe(host);
  }

  destroy() {
    this.watch?.disconnect();
    for (const r of [this.back, this.front]) if (r) { r.dispose(); r.forceContextLoss?.(); }
    this.backEl.remove(); this.frontEl.remove();
  }

  // The theme's colors as what things are made of.
  palette() {
    const v = (n, f) => col(css(n), f);
    const A = v("--m-bg-a", "#12151c"), B = v("--m-bg-b", "#0a0c10"), ink = v("--m-ink", "#ece8e1"), muted = v("--m-muted", "#8d929c");
    const dark = this.dark = luma(A) < 0.2;
    const pale = dark ? mix(ink, muted, 0.3) : mix(col("#ffffff"), A, 0.35);
    const deep = dark ? mix(B, muted, 0.22) : mix(ink, muted, 0.35);
    this.c = { A, B, ink, muted, far: dark ? mix(B, new T.Color(0, 0, 0), 0.35) : mix(B, ink, 0.1),
      bone: pale, paper: dark ? mix(ink, col("#ffffff"), 0.45) : col("#ffffff"), dark: deep, metal: mix(muted, pale, 0.35),
      gold: v("--m-c2", "#fdc135"), glow: v("--m-c2", "#fdc135"), light: v("--m-c2", "#fdc135"), screen: dark ? mix(B, v("--m-c3", "#86cdf2"), 0.14) : mix(ink, v("--m-c3", "#12689b"), 0.25),
      glass: mix(pale, v("--m-c3", "#86cdf2"), 0.3) };
    for (const k of ["c1", "c2", "c3", "c4"]) this.c[k] = v(`--m-${k}`, "#ff7d45");
    const g = this.ground?.material.uniforms, s = this.sky?.material.uniforms;
    if (g) {
      g.uA.value = A; g.uB.value = B; g.uLine.value = mix(muted, ink, 0.3); g.uFar.value = this.c.far; g.uWarm.value = this.c.c2; g.uDark.value = dark ? 1 : 0;
      s.uFar.value = this.c.far; s.uTop.value = dark ? mix(this.c.far, A, 0.5) : A; s.uStar.value = ink;
    }
  }

  // ------------------------------------------------------------ the front layer, made when it's needed

  _front() {
    if (this.front) return;
    const r = this.front = new T.WebGLRenderer({ canvas: this.frontEl, antialias: true, alpha: true, preserveDrawingBuffer: true });
    r.setClearColor(0, 0); r.shadowMap.enabled = true; r.localClippingEnabled = true;
    r.toneMapping = T.NeutralToneMapping; r.toneMappingExposure = this.dark ? 1.05 : 1.0;
    const pm = new T.PMREMGenerator(r);
    this.scene.environment = pm.fromScene(new T.RoomEnvironment(), 0.04).texture; this.scene.environmentIntensity = this.dark ? 0.32 : 0.55;
    pm.dispose();
    this.sun = new T.DirectionalLight(mix(col("#ffffff"), this.c.c2, 0.16), this.dark ? 1.95 : 2.1);
    this.sun.castShadow = true; this.sun.shadow.mapSize.set(2048, 2048); this.sun.shadow.bias = -0.0004; this.sun.shadow.normalBias = 0.03; this.sun.shadow.radius = 5;
    this.rim = new T.DirectionalLight(mix(col("#ffffff"), this.c.c3, 0.4), this.dark ? 0.9 : 0.35);
    this.scene.add(this.sun, this.sun.target, this.rim, this.rim.target, new T.HemisphereLight(col("#ffffff"), this.c.A, this.dark ? 0.35 : 0.8));
    // the ground the shadows land on: only the shadow is drawn, so the ink shows through it
    this.catcher = new T.Mesh(new T.PlaneGeometry(400, 400), new T.ShadowMaterial({ opacity: this.dark ? 0.5 : 0.2, transparent: true, depthWrite: false }));
    this.catcher.rotation.x = -Math.PI / 2; this.catcher.receiveShadow = true; this.catcher.renderOrder = -1;
    this.scene.add(this.catcher);
    // the soft dark where a thing meets the ground
    const c = document.createElement("canvas"); c.width = c.height = 128;
    const x = c.getContext("2d"), g = x.createRadialGradient(64, 64, 6, 64, 64, 64);
    g.addColorStop(0, "rgba(0,0,0,.75)"); g.addColorStop(0.5, "rgba(0,0,0,.28)"); g.addColorStop(1, "rgba(0,0,0,0)");
    x.fillStyle = g; x.fillRect(0, 0, 128, 128);
    this.blob = new T.MeshBasicMaterial({ map: new T.CanvasTexture(c), transparent: true, depthWrite: false, opacity: this.dark ? 0.8 : 0.34, toneMapped: false });
    this.around = {}; // what stands around a set, past the edge of the frame
  }

  // One material per role per thing, so focusing one thing can dim another.
  _paint(th, main) {
    const c = this.c, made = new Map();
    const key = ["c1", "c2", "c3", "c4", "muted"].includes(main) ? main : null;
    const of = { main: key ? c[key] : c.bone, bone: key ? c.bone : c.metal, accent: key === "c2" ? c.c1 : c.c2, gold: key === "c2" ? c.c2 : c.gold };
    th.mats = [];
    return th.paint = (role) => {
      if (made.has(role)) return made.get(role);
      const base = (of[role] || c[role] || c.bone).clone();
      const lit = role === "glow" || role === "light";
      const m = new T.MeshStandardMaterial({ color: base, roughness: { metal: 0.38, gold: 0.34, screen: 0.25, glass: 0.12 }[role] ?? 0.72, metalness: { metal: 0.55, gold: 0.5 }[role] ?? 0.02,
        ...(lit ? { emissive: base, emissiveIntensity: role === "light" ? 1.4 : 0.55 } : {}), ...(role === "screen" ? { emissive: base, emissiveIntensity: 0.5 } : {}),
        ...(role === "glass" ? { transparent: true, opacity: 0.3, side: T.DoubleSide, depthWrite: false } : {}) });
      m.userData = { base, glow: m.emissiveIntensity };
      made.set(role, m); th.mats.push(m);
      return m;
    };
  }

  _dim(th, on) { // 1: as made, 0: sunk into the ground's color (never see-through: that shows its insides)
    if (th.lit === on) return;
    th.lit = on;
    for (const m of th.mats) { if (m.userData.base) m.color.copy(m.userData.base).lerp(this.c.A, 1 - on); if (m.emissive) m.emissiveIntensity = m.userData.glow * on; }
  }

  _face(text, w, h, ink, ground = null, px = 256) { // words painted on a face
    const c = document.createElement("canvas"); c.width = Math.round((px * w) / h); c.height = px;
    const x = c.getContext("2d");
    if (ground) { x.fillStyle = ground; x.fillRect(0, 0, c.width, c.height); }
    let size = px * 0.5;
    const font = () => { x.font = `600 ${size}px ${css("--m-font") || "sans-serif"}`; };
    font();
    while (x.measureText(text).width > c.width * 0.84 && size > 12) { size *= 0.92; font(); }
    x.fillStyle = ink; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(text, c.width / 2, c.height / 2 + size * 0.04);
    const t = new T.CanvasTexture(c); t.colorSpace = T.SRGBColorSpace; t.anisotropy = 8;
    return t;
  }

  // ------------------------------------------------------------ making things

  // o is the thing's stand-in in motion.objs: {id, spec, g, inner}. Its size (px) comes back on it.
  create(o) {
    const s = o.spec, th = { o, group: new T.Group(), k: { rise: 1, lift: 0, up: 0, stretch: 1, turn: 0, explode: 0, cut: 0, form: 1, draw: 1, dx: 0, name: 1, ...(o.k3 || {}) } };
    o.k3 = th.k; o.three = th;
    if (!this.ok) { o.w = o.h = Number(s.size) || 200; return th; }
    this._front();
    this._paint(th, s.color);
    const inner = th.body = new T.Group();
    th.group.add(inner);
    (this[`_make_${s.type}`] || this._make_prop).call(this, th, s, o);
    if (th.shadow) {
      const b = new T.Mesh(new T.PlaneGeometry(1, 1), this.blob);
      b.rotation.x = -Math.PI / 2; b.position.y = 0.006; b.scale.set(th.shadow[0] * 1.45, th.shadow[1] * 1.45, 1); b.renderOrder = -0.5;
      th.group.add(b); th.blob = b;
    }
    th.group.visible = false;
    this.scene.add(th.group);
    this.things.set(o.g, th);
    this.sig = "";
    return th;
  }

  drop(o) { const th = o.three; if (th) { this.scene.remove(th.group); this.things.delete(o.g); } }
  reset() { for (const th of this.things.values()) this.scene.remove(th.group); this.things.clear(); this.look = { table: 1, space: 0, field: 0, city: 0, stage: 0 }; Object.assign(this.light, { az: -38, el: 52 }); this.sig = ""; }

  _make_prop(th, s, o) {
    const size = (Number(s.size) || 260) / U;
    const g = buildModel(s.model || s.icon || "crate", th.paint), z = g.userData.size;
    // `size` is its longest side, so a coin and a train asked for at the same size balance each other
    const k = size / Math.max(z.w, z.h, z.d * 0.8, 0.01);
    g.scale.setScalar(k);
    g.rotation.y = -(Number(s.turn) || 0) * RAD;
    th.body.add(g); th.model = g; th.idle = g.userData.idle; th.high = z.h * k; th.scale = k;
    th.shadow = [z.w * k, z.d * k];
    o.w = z.w * k * U; o.h = Math.max(z.d * k * U, o.w * 0.5); o.high = th.high * U;
    // (a clock or a phone too: from straight above, a standing one is only its top edge)
    if (["clock", "phone"].includes(modelOf(s.model || s.icon || ""))) { g.rotation.order = "YXZ"; th.lies = { h: z.h * k }; }
    else if (modelOf(s.model || s.icon || "")?.startsWith("icon:")) { g.rotation.order = "YXZ"; th.lies = { foot: g.children.at(-1), h: z.h * k }; }
    th.parts = g.children.map((c) => ({ c, at: c.position.clone() }));
    const mid = new T.Vector3(0, z.h / 2, 0);
    for (const p of th.parts) { const q = new T.Box3().setFromObject(p.c).getCenter(new T.Vector3()).divideScalar(k); q.applyAxisAngle(new T.Vector3(0, 1, 0), -g.rotation.y); p.out = q.clone().sub(mid); p.out.y = Math.max(0, q.y) * 0.8; p.out.x *= 0.9; p.out.z *= 0.9; }
  }

  // one of a row's blocks (motion.js lays the row out, a block per value: see its "blocks")
  _make_block(th, s, o) {
    const w = s.w / U, h = (s.high || s.w * 0.62) / U;
    const main = th.paint("main"), top = main.clone(), front = main.clone();
    const mesh = th.box = new T.Mesh(new T.RoundedBoxGeometry(w, h, w, 4, 0.09), main);
    mesh.position.y = h / 2; mesh.castShadow = mesh.receiveShadow = true;
    th.body.add(mesh);
    const lum = luma(main.color), ink = `#${(lum > 0.3 ? mix(col("#000000"), this.c.B, 0.6) : col("#ffffff")).getHexString()}`;
    const face = (px) => { const f = new T.Mesh(new T.PlaneGeometry(w * 0.9, px * 0.9), new T.MeshBasicMaterial({ transparent: true, depthWrite: false, toneMapped: false })); th.body.add(f); return f; };
    const a = face(w), b = face(h); a.rotation.x = -Math.PI / 2; a.position.y = h + 0.004; b.position.set(0, h / 2, w / 2 + 0.004);
    th.faces = [a, b]; void top; void front;
    th.say = (text) => { a.material.map?.dispose(); b.material.map?.dispose(); a.material.map = this._face(text, 1, 1, ink); b.material.map = this._face(text, w, h, ink); a.material.needsUpdate = b.material.needsUpdate = true; this.sig = ""; };
    th.say(String(s.value ?? ""));
    th.high = h; th.shadow = [w, w]; o.w = o.h = s.w; o.high = h * U;
  }

  _make_bar(th, s, o) { // a column that grows out of the ground
    const w = s.w / U; th.full = 1;
    const mesh = new T.Mesh(new T.RoundedBoxGeometry(w, 1, w, 3, 0.05), th.paint("main"));
    mesh.castShadow = mesh.receiveShadow = true; th.body.add(mesh); th.bar = mesh;
    th.k.tall = s.high / U; th.high = s.high / U; th.shadow = [w, w]; o.w = o.h = s.w; o.high = s.high;
  }

  // z = f(x, y) over a rectangle, colored by height, with contour lines. Pressed flat (rise 0) it is its
  // own contour map, which is the point: looking straight down, height becomes color and rings.
  _make_surface(th, s, o) {
    const unit = Number(s.unit) || 90, [x0, x1] = s.x_range || [-3, 3], [y0, y1] = s.y_range || [-3, 3], n = 72;
    th.unit = unit / U; th.params = { ...(s.params || {}) };
    const zs = (Number(s.z_scale) || 1) * th.unit;
    const geo = new T.PlaneGeometry(1, 1, n, n), pos = geo.attributes.position, colors = new Float32Array(pos.count * 3);
    geo.setAttribute("color", new T.BufferAttribute(colors, 3));
    const lo = mix(this.c.c3, this.c.B, 0.25), hi = this.c[s.color] || this.c.c1, top = mix(this.c.c2, col("#ffffff"), 0.1);
    const mat = new T.MeshStandardMaterial({ vertexColors: true, roughness: 0.62, side: T.DoubleSide }); mat.userData = { base: new T.Color(1, 1, 1), glow: 0 };
    th.mats.push(mat);
    const mesh = new T.Mesh(geo, mat); mesh.castShadow = mesh.receiveShadow = true;
    const lines = new T.LineSegments(new T.BufferGeometry(), new T.LineBasicMaterial({ color: this.dark ? this.c.ink : this.c.dark, transparent: true, opacity: 0.55 }));
    th.body.add(mesh, lines);
    const f = (x, y) => { const v = this.m.fnOf(s.fn, th.params)(x, y); return Number.isFinite(v) ? clamp(v, -60, 60) : 0; };
    th.redraw = () => {
      const val = []; let a = Infinity, b = -Infinity;
      for (let j = 0; j <= n; j++) for (let i = 0; i <= n; i++) { const v = f(x0 + ((x1 - x0) * i) / n, y1 - ((y1 - y0) * j) / n); val.push(v); a = Math.min(a, v); b = Math.max(b, v); }
      const c = new T.Color();
      for (let q = 0; q < val.length; q++) {
        const i = q % (n + 1), j = Math.floor(q / (n + 1)), k = (val[q] - a) / (b - a || 1);
        pos.setXYZ(q, (x0 + ((x1 - x0) * i) / n) * th.unit, val[q] * zs, -(y1 - ((y1 - y0) * j) / n) * th.unit);
        c.copy(lo).lerp(hi, smooth(k * 1.5)).lerp(top, smooth((k - 0.62) * 2.4)); colors.set([c.r, c.g, c.b], q * 3);
      }
      pos.needsUpdate = geo.attributes.color.needsUpdate = true; geo.computeVertexNormals();
      // marching squares: where the surface crosses each level
      const seg = [], L = Number(s.levels) || 9;
      for (let l = 1; l < L; l++) {
        const h = a + ((b - a) * l) / L;
        for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
          const q = j * (n + 1) + i, ids = [q, q + 1, q + n + 2, q + n + 1], pts = [];
          for (let e = 0; e < 4; e++) { const A = ids[e], B = ids[(e + 1) % 4]; if ((val[A] < h) !== (val[B] < h)) { const k = (h - val[A]) / (val[B] - val[A]); pts.push([pos.getX(A) + (pos.getX(B) - pos.getX(A)) * k, h * zs + 0.012, pos.getZ(A) + (pos.getZ(B) - pos.getZ(A)) * k]); } }
          for (let p = 0; p + 1 < pts.length; p += 2) seg.push(...pts[p], ...pts[p + 1]);
        }
      }
      lines.geometry.dispose(); lines.geometry = new T.BufferGeometry(); lines.geometry.setAttribute("position", new T.Float32BufferAttribute(seg, 3));
      th.high = Math.max(0.2, b * zs); th.low = a * zs; this.sig = "";
    };
    th.redraw();
    if (th.low < 0) th.body.position.y = s.on != null ? 0 : -th.low + 0.02; // nothing sinks under the ground, unless its axes say where 0 is
    if (s.on != null && th.low < 0) this.catcher.material.depthWrite = false;
    const base = th.body.position.y;
    if (s.on == null) { // its sides, down to the ground: a hill, not a sheet hanging in the air
      const m = 4 * (n + 1), sg = new T.BufferGeometry(), sp = new Float32Array(m * 6), ix = [];
      for (let e = 0; e < 4; e++) for (let i = 0; i < n; i++) { const q = (e * (n + 1) + i) * 2; ix.push(q, q + 1, q + 2, q + 1, q + 3, q + 2); }
      sg.setAttribute("position", new T.BufferAttribute(sp, 3)); sg.setIndex(ix);
      const edge = (e, i) => [i, n * (n + 1) + i, i * (n + 1), i * (n + 1) + n][e];
      const walls = () => {
        for (let e = 0; e < 4; e++) for (let i = 0; i <= n; i++) { const q = edge(e, i), k = (e * (n + 1) + i) * 6; sp.set([pos.getX(q), pos.getY(q), pos.getZ(q), pos.getX(q), Math.min(pos.getY(q), -base), pos.getZ(q)], k); }
        sg.attributes.position.needsUpdate = true; sg.computeVertexNormals(); sg.computeBoundingSphere();
      };
      const sm = new T.MeshStandardMaterial({ color: mix(lo, this.c.A, 0.55), roughness: 0.85, side: T.DoubleSide, flatShading: true }); sm.userData = { base: sm.color.clone(), glow: 0 }; th.mats.push(sm);
      const wall = new T.Mesh(sg, sm); wall.castShadow = wall.receiveShadow = true; th.body.add(wall);
      const draw = th.redraw; th.redraw = () => { draw(); walls(); }; walls();
    }
    // how high it is at a place on the canvas (px), or null off its edge
    th.heightAt = (X, Y) => {
      const get = gsap.getProperty, x = (X - Number(get(o.g, "x"))) / unit, y = -(Y - Number(get(o.g, "y"))) / unit;
      return x < x0 || x > x1 || y < y0 || y > y1 ? null : base + f(x, y) * zs;
    };
    o.w = (x1 - x0) * unit; o.h = (y1 - y0) * unit; o.high = (th.high + base) * U;
  }

  // three axes; things placed "on" it use its coordinates (z up)
  _make_space(th, s, o) {
    const unit = o.unit = Number(s.unit) || 100, u = unit / U, X = s.x_range || [-3, 3], Y = s.y_range || [-3, 3], Z = s.z_range || [0, 3];
    th.unit = u;
    const g = th.body, mat = th.paint("metal");
    const axis = (from, to) => { const a = new T.Vector3(...from), b = new T.Vector3(...to), d = b.clone().sub(a), L = d.length(); const r = new T.Mesh(new T.CylinderGeometry(0.018, 0.018, L, 10), mat); r.position.copy(a).addScaledVector(d, 0.5); r.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), d.clone().normalize()); const c = new T.Mesh(new T.ConeGeometry(0.07, 0.2, 18), mat); c.position.copy(b); c.quaternion.copy(r.quaternion); g.add(r, c); };
    axis([X[0] * u, 0, 0], [X[1] * u + 0.25, 0, 0]); axis([0, 0, -Y[0] * u], [0, 0, -Y[1] * u - 0.25]); axis([0, Z[0] * u, 0], [0, Z[1] * u + 0.25, 0]);
    const seg = [];
    for (let i = Math.ceil(X[0]); i <= X[1]; i++) seg.push(i * u, 0.004, -Y[0] * u, i * u, 0.004, -Y[1] * u);
    for (let j = Math.ceil(Y[0]); j <= Y[1]; j++) seg.push(X[0] * u, 0.004, -j * u, X[1] * u, 0.004, -j * u);
    const lg = new T.BufferGeometry(); lg.setAttribute("position", new T.Float32BufferAttribute(seg, 3));
    g.add(new T.LineSegments(lg, new T.LineBasicMaterial({ color: this.c.muted, transparent: true, opacity: 0.35 })));
    const names = s.labels || ["x", "y", "z"];
    th.tags = [[names[0], [X[1] * u + 0.55, 0, 0]], [names[1], [0, 0, -Y[1] * u - 0.55]], [names[2], [0, Z[1] * u + 0.55, 0]]];
    th.high = Z[1] * u; o.w = (X[1] - X[0]) * unit; o.h = (Y[1] - Y[0]) * unit; o.high = th.high * U;
  }

  _u(s) { const sp = s.on != null ? this.m.objs.get(s.on) : null; return (sp?.unit || Number(s.unit) || 100) / U; }
  _make_vector3(th, s, o) {
    if (s.along) return this._drape(th, s, o);
    const u = this._u(s), a = s.from || [0, 0, 0], b = s.to || [1, 1, 1], P = (p) => new T.Vector3(p[0] * u, p[2] * u, -p[1] * u);
    const A = P(a), B = P(b), d = B.clone().sub(A), L = d.length() || 0.01, q = new T.Quaternion().setFromUnitVectors(new T.Vector3(0, 1, 0), d.clone().normalize());
    const g = new T.Group(); g.position.copy(A); g.quaternion.copy(q);
    const head = Math.min(0.34, L * 0.4), rod = new T.Mesh(new T.CylinderGeometry(0.045, 0.045, L - head, 20), th.paint("main")), tip = new T.Mesh(new T.ConeGeometry(0.12, head, 24), th.paint("main"));
    rod.position.y = (L - head) / 2; tip.position.y = L - head / 2; for (const m of [rod, tip]) m.castShadow = true;
    g.add(rod, tip); th.body.add(g); th.grow = g; th.high = Math.max(A.y, B.y); th.anchor = B.toArray();
    o.w = o.h = Math.max(60, L * U * 0.6); o.high = th.high * U; o.tip = b; o.tail = a;
    // aimed somewhere else, it's the same arrow at another angle and length
    let now = String(b); Object.assign(th.k, { tx: b[0], ty: b[1], tz: b[2] });
    th.aim = () => {
      const to = [th.k.tx, th.k.ty, th.k.tz], key = String(to); if (key === now) return; now = key;
      const e = P(to), v = e.clone().sub(A), n = Math.max(0.02, v.length()), hd = Math.min(head, n * 0.6);
      g.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), v.normalize());
      rod.scale.y = (n - hd) / (L - head); rod.position.y = (n - hd) / 2; tip.scale.setScalar(hd / head); tip.position.y = n - hd / 2; th.anchor = e.toArray();
    };
  }
  _make_point3(th, s, o) { const m = new T.Mesh(new T.SphereGeometry((Number(s.r) || 12) / U, 24, 16), th.paint("main")); m.castShadow = true; th.body.add(m); th.high = 0.2; th.anchor = [0, 0.05, 0]; o.w = o.h = 40; }
  _make_plane3(th, s, o) { // through `point` with `normal`, in its axes' coordinates
    const u = this._u(s), n = s.normal || [0, 0, 1], p = s.point || [0, 0, 0], size = (Number(s.size) || 5) * u;
    const mat = th.paint("main"); mat.transparent = true; mat.opacity = 0.62; mat.side = T.DoubleSide;
    const m = new T.Mesh(new T.PlaneGeometry(size, size), mat);
    m.position.set(p[0] * u, p[2] * u, -p[1] * u); m.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), new T.Vector3(n[0], n[2], -n[1]).normalize());
    m.castShadow = true; th.body.add(m); th.high = p[2] * u + size / 3; o.w = o.h = size * U; o.high = th.high * U;
  }
  _make_curve3(th, s, o) { // x, y, z as expressions in t
    const u = this._u(s), [a, b] = s.t_range || [0, 6.283], n = 160, F = [s.fx, s.fy, s.fz].map((f) => this.m.fnOf(String(f ?? "0").replace(/\bt\b/g, "x"), {}));
    const pts = Array.from({ length: n + 1 }, (_, i) => { const t = a + ((b - a) * i) / n; const [x, y, z] = F.map((f) => { const v = f(t, 0); return Number.isFinite(v) ? v : 0; }); return new T.Vector3(x * u, z * u, -y * u); });
    const geo = new T.TubeGeometry(new T.CatmullRomCurve3(pts), 320, 0.045, 10), m = new T.Mesh(geo, th.paint("main")); m.castShadow = true;
    th.body.add(m); th.drawn = geo; th.high = Math.max(...pts.map((p) => p.y)); o.w = o.h = 300; o.high = th.high * U;
  }
  _make_solid(th, s, o) { // a sphere, cylinder, cone, cube or torus, for volumes and sections
    const w = (Number(s.w) || Number(s.size) || 300) / U, h = (Number(s.h) || Number(s.size) || 300) / U, r = w / 2;
    const geo = { sphere: () => new T.SphereGeometry(r, 48, 32), cylinder: () => new T.CylinderGeometry(r, r, h, 56), cone: () => new T.ConeGeometry(r, h, 56), torus: () => new T.TorusGeometry(r * 0.72, r * 0.28, 24, 64).rotateX(Math.PI / 2), cube: () => new T.RoundedBoxGeometry(w, h, w, 3, 0.05) }[s.shape || "cube"] || (() => new T.RoundedBoxGeometry(w, h, w, 3, 0.05));
    const m = new T.Mesh(geo(), th.paint("main")), tall = s.shape === "sphere" ? w : s.shape === "torus" ? w * 0.28 : h;
    m.position.y = tall / 2; m.castShadow = m.receiveShadow = true;
    th.body.add(m); th.high = tall; th.shadow = [w, w]; o.w = o.h = w * U; o.high = tall * U; th.model = th.body;
    th.parts = [];
  }

  // A crowd of small things that re-forms: a grid of people becomes a bar chart, a curve, a word. It
  // shows how many, and what share, better than any number does.
  _make_swarm(th, s, o) {
    const n = th.n = clamp(Math.round(Number(s.count) || 400), 8, 6000);
    const r = th.dot = (Number(s.dot) || clamp(260 / Math.sqrt(n), 4, 26)) / U;
    const geo = s.unit === "cube" ? new T.RoundedBoxGeometry(r * 1.7, r * 1.7, r * 1.7, 2, r * 0.25) : s.unit === "person" ? new T.LatheGeometry([[0, 0], [r * 0.8, 0], [r * 0.42, r * 1.7], [r * 0.3, r * 1.8], [r * 0.62, r * 2.3], [r * 0.5, r * 2.9], [0, r * 3.1]].map((p) => new T.Vector2(...p)), 14) : new T.IcosahedronGeometry(r, 1);
    const mat = new T.MeshStandardMaterial({ roughness: 0.6 }); mat.userData = { base: new T.Color(1, 1, 1), glow: 0 };
    th.mats.push(mat);
    const mesh = th.mesh = new T.InstancedMesh(geo, mat, n);
    mesh.castShadow = n <= 2500; mesh.receiveShadow = true; mesh.frustumCulled = false; mesh.instanceMatrix.setUsage(T.DynamicDrawUsage);
    th.body.add(mesh);
    o.w = Number(s.w) || 900; o.h = Number(s.h) || 520; 
    const rest = this.m.c4Name(s.rest) || (s.color ? "bone" : "bone");
    th.forms = [{ at: Array.from({ length: n }, (_, i) => [(rnd(i) - 0.5) * 16, 5 + rnd(i, 2) * 5, (rnd(i, 1) - 0.5) * 10]), tint: this._tints(n, s, rest) }];
    th.forms.push({ at: this.formation(n, s, o), tint: this._tints(n, s, rest) });
    th.high = Math.max(...th.forms[1].at.map((p) => p[1])) + r * 2; o.high = th.high * U;
    th.k.form = 0; // which formation it's in, tweened from one to the next (1: the first one asked for)
  }
  _tints(n, s, rest = "bone") {
    const main = this.c[s.color] || this.c.bone, other = this.c[rest] || this.c.bone, share = s.share == null ? 1 : clamp(Number(s.share));
    const cut = Math.round(n * share), groups = s.colors;
    return Array.from({ length: n }, (_, i) => groups ? this.c[groups[Math.floor((i / n) * groups.length)]] || main : i < cut ? main : other);
  }
  reform(o, s) {
    const th = o.three; if (!th?.forms) return 0;
    const spec = { ...o.spec, ...s, w: s.w || o.spec.w, h: s.h || o.spec.h };
    th.forms.push({ at: this.formation(th.n, spec, { w: spec.w || o.w, h: spec.h || o.h }), tint: this._tints(th.n, spec, spec.rest) });
    th.high = Math.max(...th.forms.at(-1).at.map((p) => p[1])) + th.dot * 2; o.high = th.high * U;
    o.spec = spec;
    return th.forms.length - 1;
  }
  // where n dots stand, as [x, y, z] about the swarm's own center
  formation(n, s, o) {
    const w = (o.w || 900) / U, h = (o.h || 520) / U, shape = String(s.shape || "grid"), up = !!s.up, r = this.dotOf(n, s);
    const flat = (x, y) => (up ? [x, h / 2 - y + r, 0] : [x, r, y]);
    const fill = (pts) => Array.from({ length: n }, (_, i) => pts[Math.floor((i * pts.length) / n)] || pts[0]);
    if (shape === "sphere" || shape === "cloud") { const R = Math.min(w, h) / 2; return Array.from({ length: n }, (_, i) => { const y = 1 - (2 * (i + 0.5)) / n, a = i * 2.39996, q = Math.sqrt(1 - y * y), k = shape === "cloud" ? Math.cbrt(rnd(i)) : 1; return [Math.cos(a) * q * R * k, R + y * R * k, Math.sin(a) * q * R * k]; }); }
    if (shape === "cube") { const m = Math.ceil(Math.cbrt(n)), g = Math.min(w, h) / m; return Array.from({ length: n }, (_, i) => [((i % m) - (m - 1) / 2) * g, r + Math.floor(i / (m * m)) * g, ((Math.floor(i / m) % m) - (m - 1) / 2) * g]); }
    if (shape === "disc") return Array.from({ length: n }, (_, i) => { const a = i * 2.39996, q = Math.sqrt((i + 0.5) / n) * Math.min(w, h) / 2; return flat(Math.cos(a) * q, Math.sin(a) * q); });
    if (shape === "ring") return Array.from({ length: n }, (_, i) => { const a = (i / n) * Math.PI * 2, q = Math.min(w, h) / 2 - (i % 3) * r * 2.6; return flat(Math.cos(a) * q, Math.sin(a) * q); });
    if (shape === "line") return Array.from({ length: n }, (_, i) => flat((i / Math.max(1, n - 1) - 0.5) * w, 0));
    if (shape === "scatter") return Array.from({ length: n }, (_, i) => flat((rnd(i, 4) - 0.5) * w, (rnd(i, 5) - 0.5) * h));
    if (shape === "bars" || shape === "clusters") {
      const vals = (s.values || [1, 2, 3]).map((v) => Math.max(0, Number(v) || 0)), sum = vals.reduce((a, b) => a + b, 0) || 1, gap = w / vals.length, out = [];
      let left = n;
      vals.forEach((v, k) => {
        const c = k === vals.length - 1 ? left : Math.min(left, Math.round((n * v) / sum)); left -= c;
        const x0 = (k + 0.5) * gap - w / 2;
        if (shape === "clusters") { for (let i = 0; i < c; i++) { const a = i * 2.39996, q = Math.sqrt((i + 0.5) / n) * Math.min(gap * 0.95, h) * 0.62; out.push(flat(x0 + Math.cos(a) * q, Math.sin(a) * q)); } return; }
        const most = Math.round((n * Math.max(...vals)) / sum), across = Math.max(1, Math.ceil(Math.sqrt((most * gap * 0.62) / h))), step = Math.min((gap * 0.7) / across, h / Math.ceil(most / across));
        for (let i = 0; i < c; i++) out.push(flat(x0 + ((i % across) - (across - 1) / 2) * step, h / 2 - (Math.floor(i / across) + 0.5) * step));
      });
      return out;
    }
    if (shape === "curve") { const f = this.m.fnOf(s.fn || "x", s.params || {}), [x0, x1] = s.x_range || [0, 10], [y0, y1] = s.y_range || [0, 10]; return Array.from({ length: n }, (_, i) => { const x = x0 + ((x1 - x0) * i) / Math.max(1, n - 1), y = clamp(f(x, 0), y0, y1); return flat(((x - x0) / (x1 - x0) - 0.5) * w, h / 2 - ((y - y0) / (y1 - y0)) * h); }); }
    if (shape === "word" || shape === "icon") { // read off a drawing of the word
      const c = document.createElement("canvas"), W = 420, H = Math.round((420 * h) / w); c.width = W; c.height = H;
      const x = c.getContext("2d", { willReadFrequently: true }); let px = H * 0.9;
      const font = () => { x.font = `800 ${px}px ${css("--m-display") || "sans-serif"}`; }; font();
      const text = String(s.text || "?"); while (x.measureText(text).width > W * 0.98 && px > 8) { px *= 0.94; font(); }
      x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(text, W / 2, H / 2 + px * 0.04);
      const d = x.getImageData(0, 0, W, H).data, on = [];
      for (let j = 0; j < H; j += 2) for (let i = 0; i < W; i += 2) if (d[(j * W + i) * 4 + 3] > 120) on.push([(i / W - 0.5) * w, (j / H - 0.5) * h]);
      if (!on.length) return this.formation(n, { ...s, shape: "disc" }, o);
      on.sort((a, b) => a[0] - b[0]);
      return fill(on).map(([a, b], i) => flat(a + (rnd(i) - 0.5) * 0.03, b + (rnd(i, 1) - 0.5) * 0.03));
    }
    const cols = Math.ceil(Math.sqrt((n * w) / h)), rows = Math.ceil(n / cols), g = Math.min(w / cols, h / rows);
    return Array.from({ length: n }, (_, i) => flat(((i % cols) - (cols - 1) / 2) * g, (Math.floor(i / cols) - (rows - 1) / 2) * g));
  }
  dotOf(n, s) { return s.unit === "person" ? 0 : (Number(s.dot) || clamp(260 / Math.sqrt(n), 4, 26)) / U; }

  // The outline of a thing seen flat, as canvas points: its shadow on the ground (along the light), its
  // footprint (from above) or its front (as if laid on its back). The hull of its corners.
  outline(o, how = "footprint") {
    const th = o.three; if (!this.ok || !th) return null;
    this._place(th, this._pose()); th.group.updateMatrixWorld(true);
    const L = this._sun(), at = th.group.position, pts = [], v = new T.Vector3();
    th.body.traverse((m) => {
      if (!m.isMesh || m.isInstancedMesh) return;
      const p = m.geometry.attributes.position, step = Math.max(1, Math.floor(p.count / 240));
      for (let i = 0; i < p.count; i += step) {
        v.fromBufferAttribute(p, i).applyMatrix4(m.matrixWorld);
        if (how === "shadow") pts.push([(v.x - (v.y * L.x) / L.y) * U, (v.z - (v.y * L.z) / L.y) * U]);
        else if (how === "front") pts.push([v.x * U, (at.z + th.high / 2 - v.y) * U]);
        else pts.push([v.x * U, v.z * U]);
      }
    });
    if (pts.length < 3) return null;
    pts.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const cross = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    const half = (P) => { const H = []; for (const p of P) { while (H.length > 1 && cross(H.at(-2), H.at(-1), p) <= 0) H.pop(); H.push(p); } H.pop(); return H; };
    return [...half(pts), ...half([...pts].reverse())];
  }

  // ------------------------------------------------------------ the camera

  // How the frame sits in the host (letterboxed when the shapes differ), in css px.
  _fit() {
    const { w: W, h: H } = this.m.frame, cw = this.host.clientWidth || W, ch = this.host.clientHeight || H, k = Math.min(cw / W, ch / H);
    return { W, H, cw, ch, k, ox: (cw - W * k) / 2, oy: (ch - H * k) / 2 };
  }
  _pose() {
    const c = this.m.cam, H = this.m.frame.h, live = Math.sin((c.tilt || 0) * RAD);
    // a held shot is never dead still: the camera drifts a couple of degrees, less the flatter it is
    const drift = this.still ? 0 : live;
    const tilt = ((c.tilt || 0) + Math.sin(this.clock * 0.21) * 0.9 * drift) * RAD, az = ((c.az || 0) + Math.sin(this.clock * 0.16 + 0.6) * 2.6 * drift) * RAD;
    const dir = new T.Vector3(Math.sin(tilt) * Math.sin(az), Math.cos(tilt), Math.sin(tilt) * Math.cos(az));
    const up = new T.Vector3(-Math.cos(tilt) * Math.sin(az), Math.sin(tilt), -Math.cos(tilt) * Math.cos(az));
    const right = new T.Vector3().crossVectors(up, dir);
    if (c.roll) { const q = new T.Quaternion().setFromAxisAngle(dir, c.roll * RAD); up.applyQuaternion(q); right.applyQuaternion(q); }
    const dist = (H / U / c.s / (2 * TAN)) * (c.dist || 1);
    const at = new T.Vector3(c.x / U, (c.h || 0) / U, c.y / U);
    return { dir, up, right, at, eye: at.clone().addScaledVector(dir, dist), dist, flat: Math.abs(tilt) < 1e-4 && Math.abs(az) < 1e-4 && !c.roll && !c.h && (c.dist || 1) === 1 };
  }
  _sun() { const a = this.light.az * RAD, e = this.light.el * RAD; return new T.Vector3(Math.sin(a) * Math.cos(e), Math.sin(e), Math.cos(a) * Math.cos(e) * -1).normalize(); }
  // world (units) -> the frame's own px
  project(p, pose, fit) {
    const v = p.clone().sub(pose.eye), w = -v.dot(pose.dir), f = (fit.H / 2) / TAN;
    return w <= 0.01 ? null : { x: fit.W / 2 + (v.dot(pose.right) / w) * f, y: fit.H / 2 - (v.dot(pose.up) / w) * f, w };
  }
  // the CSS matrix that lays the svg (whose own viewBox already carries x, y, s) on the ground
  _lay(pose, fit) {
    const c = this.m.cam, f = (fit.H / 2) / TAN, E = pose.eye;
    // canvas point under css px (u, v): X = a u + b, Z = a v + d
    const a = 1 / (fit.k * c.s * U), b = (c.x - (fit.W / 2 + fit.ox / fit.k) / c.s) / U, d = (c.y - (fit.H / 2 + fit.oy / fit.k) / c.s) / U;
    const row = (n) => [n.x * a, n.z * a, n.x * (b - E.x) - n.y * E.y + n.z * (d - E.z)];
    const X = row(pose.right), Y = row(pose.up), D = row(pose.dir).map((q) => -q);
    const k = fit.k, cx = fit.cw / 2, cy = fit.ch / 2;
    const h1 = X.map((q, i) => q * f * k + D[i] * cx), h2 = Y.map((q, i) => -q * f * k + D[i] * cy), n = D[2] || 1;
    const q = (z) => (z / n).toFixed(9);
    return `matrix3d(${q(h1[0])},${q(h2[0])},0,${q(D[0])},${q(h1[1])},${q(h2[1])},0,${q(D[1])},0,0,1,0,${q(h1[2])},${q(h2[2])},0,1)`;
  }

  // ------------------------------------------------------------ a frame

  // The top of whatever solid ground is at a place (px in, stage units out), or null on the flat. `live`
  // follows a surface as it rises; without it, how high it will be.
  groundAt(X, Y, live = false, but = null) {
    let top = null;
    for (const th of this.things.values()) {
      if (!th.heightAt || th === but || (live ? !th.group.visible : th.o.removed)) continue;
      const h = th.heightAt(X, Y); if (h != null) top = Math.max(top ?? 0, live ? h * th.k.rise * th.group.scale.x : h);
    }
    return top;
  }

  // An arrow over a hill lies on the hill.
  _drape(th, s, o) {
    const n = 24, [dx, dy] = s.along, at = this.m.pos(o.id), g0 = this.groundAt(at.x, at.y) || 0, L = Math.hypot(dx, dy) || 1, cut = 1 - Math.min(34, L * 0.4) / L;
    const P = (k) => new T.Vector3((dx * k) / U, (this.groundAt(at.x + dx * k, at.y + dy * k) || 0) - g0 + 0.08, (dy * k) / U);
    const pts = Array.from({ length: n + 1 }, (_, i) => P((i / n) * cut)), g = new T.Group(), a = P(cut), b = P(1), d = b.clone().sub(a);
    const rod = new T.Mesh(new T.TubeGeometry(new T.CatmullRomCurve3(pts), 48, 0.05, 12), th.paint("main")), tip = new T.Mesh(new T.ConeGeometry(0.14, d.length(), 24), th.paint("main"));
    tip.position.copy(a).addScaledVector(d, 0.5); tip.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), d.clone().normalize());
    for (const m of [rod, tip]) m.castShadow = true;
    g.add(rod, tip); th.body.add(g); th.grow = g; th.anchor = b.toArray(); th.yaws = b.toArray(); Object.assign(th.k, { yaw: 0, long: 1 }); th.high = Math.max(0.1, b.y);
    o.w = o.h = Math.max(60, L); o.high = th.high * U;
    o.span = { x0: Math.min(0, dx), x1: Math.max(0, dx), y0: Math.min(0, dy), y1: Math.max(0, dy) };
  }

  _place(th, pose) {
    const { o, k } = th, g = o.g, get = gsap.getProperty;
    const x = Number(get(g, "x")) || 0, y = Number(get(g, "y")) || 0, sc = Number(get(o.inner, "scale")) || 0, op = Number(get(o.inner, "opacity"));
    const shown = sc > 0.01 && op > 0.02 && g.style.visibility !== "hidden";
    th.group.visible = shown;
    if (!shown) return false;
    th.group.position.set((x + (k.dx || 0)) / U, (o.z3 || 0) + (k.lift + k.up - (o.spec.hang ? (k.stretch - 1) * (o.high || 0) : 0)) / U + (STANDS.has(o.type) && o.spec.on == null ? this.groundAt(x, y, true, th) || 0 : 0), y / U);
    th.group.scale.setScalar(sc);
    if (th.blob) { th.blob.position.y = 0.006 - (th.group.position.y - (this.groundAt(x, y, true, th) || 0)) / sc; th.blob.material === this.blob && (th.blob.visible = k.lift + k.up < 260); }
    th.body.rotation.y = -k.turn * RAD;
    th.body.scale.y = Math.max(0.0008, k.rise * k.stretch);
    if (th.bar) { th.bar.scale.y = Math.max(0.001, k.tall); th.bar.position.y = k.tall / 2; }
    th.aim?.();
    if (th.lies) { // a cut-out seen from above would be an edge on a disk: it lies back to show its face
      const f = Math.min(1, Math.max(0, 1 - (this.m.cam.tilt || 0) / 32)), e = f * f * (3 - 2 * f), g = th.model;
      g.rotation.x = -e * Math.PI / 2; g.position.set(0, e * 0.045 * th.scale, (e * th.lies.h) / 2); th.lies.e = e; th.lies.foot?.scale.setScalar(Math.max(0.001, 1 - e));
    }
    if (th.grow) th.grow.scale.setScalar(Math.max(0.001, (k.draw ?? 1) * (k.long ?? 1)));
    if (th.yaws) { th.grow.rotation.y = k.yaw; const [ax, ay, az] = th.yaws, c = Math.cos(k.yaw), s = Math.sin(k.yaw); th.anchor = [(ax * c + az * s) * k.long, ay, (az * c - ax * s) * k.long]; }
    if (th.drawn) th.drawn.setDrawRange(0, Math.floor((th.drawn.index.count * clamp(k.draw ?? 1)) / 3) * 3);
    if (th.model && th.parts?.length) { if (k.explode > 0.001 || th.idle || th.burst) { for (const p of th.parts) p.c.position.copy(p.at); } }
    if (th.idle) th.idle(this.clock);
    if (th.parts?.length && k.explode > 0.001) { for (const p of th.parts) p.c.position.addScaledVector(p.out, k.explode); th.burst = true; }
    if (th.mesh) this._swarm(th);
    this._cutaway(th);
    this._dim(th, 0.12 + 0.88 * clamp((Number(get(g, "opacity")) - 0.12) / 0.88));
    void pose;
    return true;
  }

  // sliced open: a plane sweeps through it, and the cut shows its inside in its own flat color
  _cutaway(th) {
    const c = th.k.cut;
    if (c < 0.001 && !th.sliced) return;
    if (!th.sliced) {
      th.sliced = new T.Plane(new T.Vector3(0, 0, -1), 0);
      const caps = [];
      th.body.traverse((m) => { if (m.isMesh && !m.userData.cap) caps.push(m); });
      for (const m of caps) {
        const mat = new T.MeshBasicMaterial({ color: mix(m.material.userData?.base || m.material.color, this.c.c2, 0.35), side: T.BackSide, clippingPlanes: [th.sliced], toneMapped: false });
        const b = new T.Mesh(m.geometry, mat); b.userData.cap = true; m.add(b);
      }
      const flat = []; th.body.traverse((m) => { if (m.isLineSegments) flat.push(m.material); });
      for (const m of [...th.mats, ...flat]) { m.clippingPlanes = [th.sliced]; m.clipShadows = true; m.needsUpdate = true; }
    }
    const d = (th.shadow?.[1] || (th.o.h || 200) / U) / 2 + 0.05;
    th.sliced.constant = th.group.position.z + d - c * 2 * d; // keeps what's behind the plane
  }

  _swarm(th) {
    const k = clamp(th.k.form, 0, th.forms.length - 1), i0 = Math.min(Math.floor(k), th.forms.length - 2), f = k - i0, A = th.forms[i0], B = th.forms[i0 + 1];
    if (th.at === k) return;
    th.at = k;
    const m = new T.Matrix4(), c = new T.Color(), n = th.n, arc = f > 0 && f < 1;
    for (let i = 0; i < n; i++) {
      // each sets off a little after the one before, and hops on the way: a crowd moving, not a morph
      const q = arc ? smooth((f * 1.55 - rnd(i, 7) * 0.55)) : f, a = A.at[i], b = B.at[i], hop = i0 === 0 ? 0 : Math.sin(q * Math.PI) * (0.35 + rnd(i, 3) * 0.7);
      m.makeTranslation(a[0] + (b[0] - a[0]) * q, a[1] + (b[1] - a[1]) * q + hop, a[2] + (b[2] - a[2]) * q);
      th.mesh.setMatrixAt(i, m); th.mesh.setColorAt(i, c.copy(A.tint[i]).lerp(B.tint[i], q));
    }
    th.mesh.instanceMatrix.needsUpdate = true; if (th.mesh.instanceColor) th.mesh.instanceColor.needsUpdate = true;
  }

  // what stands around the frame in a set (seen only when the camera tilts)
  _surround(name, on, at) {
    const have = this.around?.[name];
    if (on < 0.02) { if (have) have.visible = false; return; }
    if (!have) {
      const g = this.around[name] = new T.Group(), th = { mats: [] }; this._paint(th, "muted");
      if (name === "city") {
        const N = 190, mesh = new T.InstancedMesh(new T.BoxGeometry(1, 1, 1), new T.MeshStandardMaterial({ roughness: 0.8 }), N), M = new T.Matrix4(), c = new T.Color(); let k = 0;
        for (let i = -9; i <= 9 && k < N; i++) for (let j = -12; j <= 1 && k < N; j++) {
          if (Math.abs(i) < 4 && j > -4) continue; // the frame's own ground stays clear
          const h = 0.8 + rnd(i * 31 + j, 1) ** 2 * 6.5 * smooth((Math.hypot(i, j) - 3) / 5), w = 1.5 + rnd(i * 17 + j, 2) * 0.7;
          M.makeScale(w, h, w); M.setPosition(i * 3.2 + 1.6, h / 2, j * 3.2 + 1.6); mesh.setMatrixAt(k, M); mesh.setColorAt(k, c.copy(this.c.A).lerp(this.c.metal, 0.08 + rnd(k, 3) * 0.2)); k++;
        }
        mesh.count = k; mesh.castShadow = mesh.receiveShadow = true; g.add(mesh);
      } else if (name === "field") {
        for (let i = 0; i < 26; i++) {
          const far = i < 9, a = -Math.PI / 2 + (far ? (i / 8 - 0.5) * 2.1 : (rnd(i, 1) - 0.5) * 3.4), R = far ? 26 + rnd(i) * 9 : 11.5 + rnd(i, 2) * 8;
          const m = buildModel(far ? "mountain" : i % 3 ? "pine" : "tree", th.paint); m.scale.setScalar(far ? 9 + rnd(i, 4) * 6 : 1.3 + rnd(i, 5));
          m.position.set(Math.cos(a) * R, 0, Math.sin(a) * R); m.rotation.y = rnd(i, 6) * 6; g.add(m);
        }
      }
      for (const m of th.mats) { m.color.lerp(this.c.A, 0.62); if (m.emissive) m.emissiveIntensity *= 0.3; } // scenery: it says where we are and stays out of the way
      this.scene.add(g); g.userData.at = at.clone();
    }
    const g = this.around[name]; g.visible = this.m.cam.tilt > 6; g.position.set(g.userData.home?.x ?? at.x, 0, g.userData.home?.z ?? at.z);
    g.scale.y = Math.max(0.01, smooth(on) * smooth((this.m.cam.tilt - 6) / 26));
    if (g.scale.y <= 0.02) g.visible = false;
  }

  render() {
    if (!this.ok) return;
    const c = this.m.cam, fit = this._fit(), L = this.look;
    const pose = this._pose();
    let live = false, sig = `${fit.cw},${fit.ch},${c.x},${c.y},${c.s},${c.tilt},${c.az},${c.h},${c.dist},${c.roll},${c.lamp},${Object.values(L)},${this.light.az},${this.light.el}`;
    for (const th of this.things.values()) if (this._place(th, pose)) { live = true; const k = th.k; sig += `|${th.group.position.x},${th.group.position.y},${th.group.position.z},${th.group.scale.x},${k.rise},${k.lift},${k.stretch},${k.turn},${k.explode},${k.cut},${k.form},${k.tall},${k.draw},${k.tx},${k.ty},${k.tz},${k.yaw},${k.long},${th.lit}`; }
    if ((c.tilt || 0) > 0.01 || live) sig += `@${this.clock.toFixed(3)}`;
    this.m.svg.style.transform = pose.flat ? "" : this._lay(pose, fit);
    this._faceUs(pose, fit);
    this._names(pose, fit);
    if (sig === this.sig) return; // nothing moved: the last frame stands
    this.sig = sig;
    const px = `${fit.cw}x${fit.ch}`;
    if (px !== this.px) { this.px = px; this.back.setPixelRatio(this.quality); this.back.setSize(fit.cw, fit.ch, false); this.front?.setPixelRatio(this.quality); this.front?.setSize(fit.cw, fit.ch, false); this.frontPx = this.front ? px : null; }
    if (this.front && this.frontPx !== px) { this.front.setPixelRatio(this.quality); this.front.setSize(fit.cw, fit.ch, false); this.frontPx = px; }
    const cam = this.cam3, vt = (TAN * fit.ch) / (fit.H * fit.k); // the frame keeps its field of view however the host is shaped
    cam.fov = (Math.atan(vt) * 2) / RAD; cam.aspect = fit.cw / fit.ch; cam.near = Math.max(0.05, pose.dist * 0.05); cam.far = pose.dist + 400; cam.updateProjectionMatrix();
    cam.matrix.makeBasis(pose.right, pose.up, pose.dir).setPosition(pose.eye); cam.matrixWorldNeedsUpdate = true;
    const g = this.ground.material.uniforms, s = this.sky.material.uniforms, tilt = smooth((c.tilt || 0) / 40);
    this.ground.position.set(pose.at.x, 0, pose.at.z);
    g.uAt.value.set(pose.at.x, pose.at.z); g.uLamp.value = (c.lamp || 1) * (1 - 0.42 * L.stage); g.uTilt.value = tilt; g.uZoom.value = Math.max(0.6, c.s);
    g.uTable.value = L.table; g.uSpace.value = L.space; g.uField.value = L.field; g.uCity.value = L.city; g.uStage.value = L.stage;
    s.uCam.value.setFromMatrix4(cam.matrix); s.uTan.value.set(vt * cam.aspect, vt); s.uSpace.value = L.space;
    this.back.render(this.backScene, cam);
    const wants = live || (tilt > 0.02 && (L.city > 0.02 || L.field > 0.02));
    if (wants && !this.front) { this._front(); this.front.setPixelRatio(this.quality); this.front.setSize(fit.cw, fit.ch, false); this.frontPx = px; }
    this.frontEl.style.visibility = wants ? "" : "hidden";
    if (!wants) return;
    this._surround("city", L.city, pose.at); this._surround("field", L.field, pose.at);
    const reach = clamp(11 / c.s, 5, 26), sun = this._sun(), S = this.sun;
    S.target.position.copy(pose.at); S.position.copy(pose.at).addScaledVector(sun, 40);
    const sc = S.shadow.camera; sc.left = sc.bottom = -reach; sc.right = sc.top = reach; sc.near = 1; sc.far = 90; sc.updateProjectionMatrix();
    this.rim.target.position.copy(pose.at); this.rim.position.copy(pose.at).add(new T.Vector3(-sun.x * 20, 12, -sun.z * 20 - 6));
    this.catcher.position.set(pose.at.x, 0, pose.at.z); this.catcher.visible = L.space < 0.5;
    // distance fades things into the horizon, except in space
    this.scene.fog ||= new T.Fog(this.c.far, 1, 100);
    this.scene.fog.color.copy(this.c.far); this.scene.fog.near = pose.dist * (1.25 + L.space * 6); this.scene.fog.far = pose.dist * (1.25 + L.space * 6) + 42;
    this.front.render(this.scene, cam);
  }

  // names of 3D things, in the HUD: always facing the viewer, always readable, whatever the camera does
  // Words on the drawing turn to face us as the camera leans over, standing where they were written:
  // lying on the ground they'd be squashed and slanted. Each is undone by the ground's own slant there.
  _faceUs(pose, fit) {
    if (pose.flat) return;
    const P = (x, y) => this.project(new T.Vector3(x / U, 0, y / U), pose, fit);
    for (const o of this.m.objs.values()) {
      if (!FACES.has(o.type) || o.hud || !o.inner || !o.g?.isConnected || o.g.style.visibility === "hidden") continue;
      const get = gsap.getProperty, x = Number(get(o.g, "x")) || 0, y = Number(get(o.g, "y")) || 0;
      const c = o.type === "term" ? this.m._group(o.id.slice(0, o.id.lastIndexOf(".")))?.c || { x, y } : { x, y };
      const q = P(c.x, c.y), qx = P(c.x + 10, c.y), qy = P(c.x, c.y + 10); if (!q || !qx || !qy) continue;
      const a = (qx.x - q.x) / 10, b = (qx.y - q.y) / 10, e = (qy.x - q.x) / 10, d = (qy.y - q.y) / 10, det = a * d - b * e; if (Math.abs(det) < 1e-4) continue;
      const k = Math.max(0.7, Math.hypot(a, b)), m = [(d * k) / det, (-b * k) / det, (-e * k) / det, (a * k) / det], dx = x - c.x, dy = y - c.y;
      if (!o.face) { o.face = document.createElementNS("http://www.w3.org/2000/svg", "g"); o.inner.parentNode.insertBefore(o.face, o.inner); o.face.append(o.inner); }
      o.face.setAttribute("transform", `matrix(${m.join(" ")} ${m[0] * dx + m[2] * dy - dx} ${m[1] * dx + m[3] * dy - dy})`);
      (this.faced ||= new Set()).add(o);
    }
  }
  unface() { if (!this.faced?.size) return; for (const o of this.faced) o.face.removeAttribute("transform"); this.faced.clear(); }

  _names(pose, fit) {
    for (const th of this.things.values()) {
      const o = th.o, tags = [];
      if (o.name3) tags.push([o.name3, th.anchor ? new T.Vector3(...th.anchor) : new T.Vector3(0, 0, Math.max((o.h / 2 || 60) / U, ((th.lies?.e || 0) * (th.lies?.h || 0)) / 2)), th.anchor ? [26, -26] : [0, 46]]);
      if (th.tags && !th.tagEls) th.tagEls = th.tags.map(([text]) => this.m.hudLabel(text, o));
      th.tagEls?.forEach((el, i) => tags.push([el, new T.Vector3(...th.tags[i][1]), [0, 0]]));
      for (const [el, at, [dx, dy]] of tags) {
        const put = (v) => this.project(v.multiplyScalar(th.group.scale.x || 1).add(new T.Vector3(th.group.position.x, th.group.position.y - (th.anchor ? 0 : th.k.lift / U), th.group.position.z)), pose, fit);
        const top = el === o.name3 && !th.anchor && !th.lies?.e && o.high && (this.m.cam.tilt || 0) < 40 ? at.clone().setY((o.high / U) * (th.k.rise ?? 1)) : null;
        const vis = th.group.visible, p = vis && put(at);
        if (p && top) { const q = put(top); if (q) p.y = Math.max(p.y, q.y); } // from overhead a tall thing's top hangs over its foot: its name goes below both
        // a sheet lying flat (or floating) at an angle to us: its name goes below its nearest corner, not on it
        if (p && el === o.name3 && o.type === "prop" && !th.anchor && !th.lies && (o.high || 0) < o.w * 0.2) {
          const r = -((Number(o.spec?.turn) || 0) + (th.k.turn || 0)) * RAD, cos = Math.cos(r), sin = Math.sin(r), hw = o.w / 2 / U, hd = o.h / 2 / U;
          for (const [x, z] of [[-hw, hd], [hw, hd], [hw, -hd], [-hw, -hd]]) for (const y of [0, (th.k.lift || 0) / U]) { const q = put(new T.Vector3(x * cos + z * sin, y, z * cos - x * sin)); if (q) p.y = Math.max(p.y, q.y + 8); }
        }
        if (!p) { el.style.visibility = "hidden"; continue; }
        el.style.visibility = ""; el.setAttribute("transform", `translate(${p.x + dx},${p.y + dy})`);
        el.style.opacity = String((Number(gsap.getProperty(o.g, "opacity")) || 0) * (th.k.name ?? 1) * clamp((th.group.scale.x - 0.5) * 2));
      }
    }
  }

  // this frame as pictures (a part's stills on the break screen): [back, front] data URLs
  stills() { return this.ok ? [this.backEl, ...(this.frontEl.style.visibility === "hidden" || !this.front ? [] : [this.frontEl])].map((c) => c.toDataURL("image/jpeg".replace("jpeg", c === this.backEl ? "jpeg" : "png"), 0.85)) : []; }
}
export { modelOf };
