// The ground's contour lines, flowing: the lines of a height field that slowly changes, so they bend,
// and rings open and close. Until this runs, and always for someone who asked for less motion, the
// ground is the still contours.svg (ui.css), which this fades out as it takes over.
import { reduced } from "./moves.js";

const CELL = 10;               // px between samples of the field; the lines are straight inside a cell
const SCALE = 1 / 430;         // hills are about this many px across
const LEVELS = [-.42, -.28, -.14, 0, .14, .28, .42];
const DRIFT = 5, CHANGE = .022; // px a second it slides, and how fast the hills themselves change
const FRAME = 1000 / 30;

// Perlin's gradient noise in 3D, always the same field: the third axis is time.
const P = new Uint8Array(512);
{
  let s = 7;
  const a = Uint8Array.from({ length: 256 }, (_, i) => i);
  for (let i = 255; i > 0; i--) { s = (s * 16807) % 2147483647; const j = s % (i + 1); [a[i], a[j]] = [a[j], a[i]]; }
  for (let i = 0; i < 512; i++) P[i] = a[i & 255];
}
const ease = (t) => t * t * t * (t * (t * 6 - 15) + 10);
const grad = (h, x, y, z) => { h &= 15; const u = h < 8 ? x : y, v = h < 4 ? y : h === 12 || h === 14 ? x : z; return (h & 1 ? -u : u) + (h & 2 ? -v : v); };
export function noise(x, y, z) {
  const fx = Math.floor(x), fy = Math.floor(y), fz = Math.floor(z), X = fx & 255, Y = fy & 255, Z = fz & 255;
  x -= fx; y -= fy; z -= fz;
  const u = ease(x), v = ease(y), w = ease(z), mix = (a, b, t) => a + (b - a) * t;
  const A = P[X] + Y, B = P[X + 1] + Y, AA = P[A] + Z, AB = P[A + 1] + Z, BA = P[B] + Z, BB = P[B + 1] + Z;
  return mix(
    mix(mix(grad(P[AA], x, y, z), grad(P[BA], x - 1, y, z), u), mix(grad(P[AB], x, y - 1, z), grad(P[BB], x - 1, y - 1, z), u), v),
    mix(mix(grad(P[AA + 1], x, y, z - 1), grad(P[BA + 1], x - 1, y, z - 1), u), mix(grad(P[AB + 1], x, y - 1, z - 1), grad(P[BB + 1], x - 1, y - 1, z - 1), u), v), w);
}

// Where a level crosses each cell of the grid (marching squares), as [x1, y1, x2, y2] to `line`.
export function contour(f, cols, rows, level, line) {
  for (let r = 0; r < rows - 1; r++) for (let c = 0; c < cols - 1; c++) {
    const i = r * cols + c, a = f[i] - level, b = f[i + 1] - level, d = f[i + cols] - level, e = f[i + cols + 1] - level;
    const k = (a > 0 ? 8 : 0) | (b > 0 ? 4 : 0) | (e > 0 ? 2 : 0) | (d > 0 ? 1 : 0);
    if (k === 0 || k === 15) continue;
    const top = c + a / (a - b), right = r + b / (b - e), bottom = c + d / (d - e), left = r + a / (a - d);
    if (k === 5 || k === 10) { // a saddle: the middle says which corners are joined
      if ((a + b + d + e > 0) === (k === 10)) { line(top, r, c + 1, right); line(c, left, bottom, r + 1); }
      else { line(c, left, top, r); line(bottom, r + 1, c + 1, right); }
    } else if (k === 1 || k === 14) line(c, left, bottom, r + 1);
    else if (k === 2 || k === 13) line(bottom, r + 1, c + 1, right);
    else if (k === 3 || k === 12) line(c, left, c + 1, right);
    else if (k === 4 || k === 11) line(top, r, c + 1, right);
    else if (k === 6 || k === 9) line(top, r, bottom, r + 1);
    else line(c, left, top, r);
  }
}

export function flowGround() {
  const still = window.matchMedia("(prefers-reduced-motion: reduce)"), root = document.documentElement;
  const canvas = document.createElement("canvas"), ctx = canvas.getContext("2d");
  if (!ctx) return;
  canvas.className = "ground";
  canvas.setAttribute("aria-hidden", "true");
  document.body.prepend(canvas);
  let cols = 0, rows = 0, dpr = 1, field = null, raf = 0, last = 0, t = 0, pace = 0, busy = false, looked = 0;

  function size() {
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(innerWidth * dpr); canvas.height = Math.round(innerHeight * dpr);
    cols = Math.ceil(innerWidth / CELL) + 2; rows = Math.ceil(innerHeight / CELL) + 2;
    field = new Float32Array(cols * rows);
    draw();
  }
  function draw() {
    const ox = t * DRIFT * SCALE, z = t * CHANGE, k = CELL * SCALE;
    for (let r = 0, i = 0; r < rows; r++) for (let c = 0; c < cols; c++, i++) {
      const x = c * k + ox, y = r * k + ox * .4;
      field[i] = noise(x, y, z) + .22 * noise(x * 2.1 + 9, y * 2.1 + 4, z * 1.6 + 5);
    }
    ctx.setTransform(dpr * CELL, 0, 0, dpr * CELL, 0, 0);
    ctx.clearRect(0, 0, cols, rows);
    ctx.lineWidth = 1.25 / CELL;
    ctx.lineCap = "round";
    ctx.strokeStyle = getComputedStyle(canvas).color; // the theme's, so a new one shows at the next frame
    ctx.beginPath();
    for (const level of LEVELS) contour(field, cols, rows, level, (x1, y1, x2, y2) => { ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); });
    ctx.stroke();
  }
  function tick(now) {
    raf = requestAnimationFrame(tick);
    if (now - last < FRAME - 2) return;
    const dt = Math.min(now - last, 100) / 1000;
    last = now;
    // it comes to rest while a lesson's video plays, so nothing moves beside it
    if (now - looked > 400) { looked = now; busy = !!document.querySelector(".is-playing"); }
    pace += ((busy ? 0 : 1) - pace) * Math.min(1, dt * 1.6);
    if (busy && pace < .01) { pace = 0; return; }
    t += dt * pace;
    draw();
  }
  function set() {
    cancelAnimationFrame(raf);
    root.classList.toggle("flowing", !reduced());
    if (!reduced()) { size(); last = performance.now(); raf = requestAnimationFrame(tick); }
  }
  window.addEventListener("resize", () => { if (!reduced()) size(); });
  still.addEventListener("change", set);
  set();
}
