// A curve on axes is drawn in those axes' coordinates (it used to be centered on them, so a wave that
// starts at time 0 began left of the graph).
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("a plot placed on axes takes their unit, origin and range", () => {
  const src = readFileSync(new URL("../web/motion.js", import.meta.url), "utf8");
  const body = src.match(/ {2}_onAxes\(spec\) \{[\s\S]*?\n {2}\}\n/)[0];
  const onAxes = new Function("region", `return ({ ${body.trim()} })._onAxes`)(() => ({ x: 0, y: 0 }));
  const ctx = { scene: 0, pos: () => ({ x: 500, y: 600 }), objs: new Map([["ax", { id: "ax", type: "axes", unit: 100, spec: { x_range: [0, 6], y_range: [-2, 2] } }]]) };
  const p = onAxes.call(ctx, { type: "plot", on: "ax", fn: "cos(x)", x: 0, y: 0, x_range: [0, 9] });
  assert.deepEqual([p.x - p.w / 2, p.x + p.w / 2], [500, 1100]); // from the origin to the end of the axis
  assert.deepEqual([p.y - p.h / 2, p.y + p.h / 2], [400, 800]);
  assert.deepEqual(p.x_range, [0, 6]);
  assert.equal(onAxes.call(ctx, { type: "node", on: "ax", x: 1, y: 1 }).x, 600);
});
