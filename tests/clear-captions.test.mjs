// A short's picture never slides behind its burned-in captions: the camera holds it higher for the
// frames where it would (web/direction.js _clearCaptions).
import assert from "node:assert/strict";
import { test } from "node:test";
import { Direction } from "../web/direction.js";

globalThis.gsap = { getProperty: () => 0 };
const px = (n) => ({ getBoundingClientRect: () => n.rect });
function scene({ rects, w = 1080, h = 1920, opacity = 1 }) {
  globalThis.getComputedStyle = () => ({ visibility: "visible", opacity });
  class V { constructor(x, y, z) { Object.assign(this, { x, y, z }); } }
  const cam = { x: 540, y: 960, s: 1, h: 0 }, objs = new Map();
  rects.forEach(([top, bottom], i) => { const shape = { ...px({ rect: { left: 400, right: 600, top, bottom, width: 200, height: bottom - top } }), parentElement: null }; objs.set(`o${i}`, { id: `o${i}`, type: "box", g: { isConnected: true }, shape }); });
  // looking straight down at scale 1, a place on the ground is where it is in the frame
  const stage = { ok: true, _pose: () => ({ at: new V(0, 0, 0), up: { x: 0, y: 0, z: -1 }, flat: true }), project: (p) => ({ x: p.x * 100, y: p.z * 100, w: 1 }) };
  return Object.assign(Object.create(Direction.prototype), { frame: { w, h }, cam, objs, stage, svg: { getScreenCTM: () => ({ a: 1, d: 1, e: 0, f: 0 }) }, applyCam() {} });
}
const bottomOf = (m, y) => 960 + (y - m.cam.y) * m.cam.s;

test("a thing reaching into the captions is held above them, for that frame only", () => {
  const m = scene({ rects: [[600, 800], [1300, 1500]] }), back = m._clearCaptions();
  assert.ok(bottomOf(m, 1500) < 1385, `${bottomOf(m, 1500)}`);
  assert.equal(m.cam.s, 1); // there was room above: no zooming out
  back(); assert.deepEqual([m.cam.x, m.cam.y, m.cam.s], [540, 960, 1]);
});

test("with no room above, the picture is held further back instead of leaving at the top", () => {
  const m = scene({ rects: [[120, 300], [1300, 1500]] }); m._clearCaptions();
  assert.ok(m.cam.s < 1 && bottomOf(m, 1500) < 1385 && bottomOf(m, 120) >= 89, `${m.cam.s} ${bottomOf(m, 120)}`);
});

test("what's clear already, can't be seen, or is in a wide video moves nothing", () => {
  for (const o of [{ rects: [[600, 1300]] }, { rects: [[1300, 1500]], opacity: 0 }, { rects: [[900, 1070]], w: 1920, h: 1080 }]) {
    const m = scene(o); assert.equal(m._clearCaptions(), null); assert.equal(m.cam.y, 960);
  }
});
