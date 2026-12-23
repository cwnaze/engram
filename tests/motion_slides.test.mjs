// Writing a value into an array: it slides over from next door only when that neighbor is really
// being moved. Filling a table with 0, 1, 1 used to slide the first 1 over and leave its box blank.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../web/motion.js", import.meta.url), "utf8");
const slidesFrom = new Function(`return ${src.match(/export (function slidesFrom[\s\S]*?\n\})/)[1]}`)();
const none = new Set();

test("a new answer equal to its neighbor is written, not moved", () => {
  assert.equal(slidesFrom(["0", "1", "", ""], 2, "1", none, new Set([3])), undefined);
});

test("making room slides each value over, into the free slot first", () => {
  assert.equal(slidesFrom(["4", "8", "2", "6", ""], 4, "6", new Set([3]), new Set([3])), 3);
  assert.equal(slidesFrom(["4", "8", "2", "6", "6"], 3, "2", new Set([2]), new Set([2])), 2);
  assert.equal(slidesFrom(["4", ""], 1, "4", none, new Set([0])), 0); // the new value lands lines later
});

test("clearing a slot moves nothing", () => {
  assert.equal(slidesFrom(["", "", "3"], 1, "", new Set([0]), new Set([0])), undefined);
});

test("what's leaving stops arriving: an entrance is cut where the exit starts", () => {
  const cut = new Function(`return ({ ${src.match(/ {2}(_cutShort\(tl, target, t\) \{[\s\S]*?\n {2}\})\n/)[1]} })._cutShort`)();
  const tween = (at, d, n = 1) => ({ at, d, dead: false, targets: () => Array(n).fill(0), startTime() { return this.at; }, duration(v) { if (v === undefined) return this.d; this.d = v; }, kill() { this.dead = true; } });
  const done = tween(0, 0.3), arriving = tween(0.5, 0.6), later = tween(1.2, 0.3), shared = tween(0.6, 0.5, 3);
  cut({ getTweensOf: () => [done, arriving, later, shared] }, {}, 0.75);
  assert.deepEqual([done.d, arriving.d, shared.d, done.dead, arriving.dead, later.dead], [0.3, 0.25, 0.5, false, false, true]);
});
