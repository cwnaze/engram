import test from "node:test";
import assert from "node:assert/strict";
globalThis.window = { matchMedia: () => ({ matches: false }) };
const { noise, contour } = await import("../web/ui/ground.js");

// every way a cell can be crossed: lines stay inside it, and end only on edges the level really crosses
test("contour lines cross exactly the edges the level crosses", () => {
  for (let k = 0; k < 16; k++) {
    for (const [hi, lo] of [[1, -.4], [.4, -1]]) {
      const f = [k & 8, k & 4, k & 1, k & 2].map((on) => (on ? hi : lo)), ends = [];
      contour(f, 2, 2, 0, (...l) => ends.push([l[0], l[1]], [l[2], l[3]]));
      const edges = [f[0] * f[1] < 0, f[1] * f[3] < 0, f[2] * f[3] < 0, f[0] * f[2] < 0];
      const on = ends.map(([x, y]) => (y === 0 ? 0 : x === 1 ? 1 : y === 1 ? 2 : x === 0 ? 3 : -1));
      assert.deepEqual([...on].sort(), [0, 1, 2, 3].filter((e) => edges[e]), `case ${k}`);
      assert.ok(ends.every(([x, y]) => x >= 0 && x <= 1 && y >= 0 && y <= 1));
    }
  }
});

test("the field changes smoothly", () => {
  for (let i = 0; i < 400; i++) assert.ok(Math.abs(noise(i * .37, i * .21, i * .05) - noise(i * .37, i * .21, i * .05 + .001)) < .01);
});
