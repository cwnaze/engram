import assert from "node:assert/strict";
import test from "node:test";
import { placeLabels } from "../web/label-layout.js";

const frame = { left: 0, top: 0, right: 500, bottom: 300 };
function label(left, top, width, key, priority = 1) {
  const matrix = { a: 2, b: 0, c: 0, d: 2 };
  const layer = { parentNode: { getScreenCTM: () => matrix }, setAttribute() {} };
  const content = {
    style: {}, querySelector: () => null,
    getBoundingClientRect() {
      return { left: left + item.dx * 2, top: top + item.dy * 2, width, height: 25 };
    },
  };
  const item = { content, layer, priority, key, dx: 0, dy: 0 };
  return item;
}

test("tags clear anchored text and retain their position across repeated seeks", () => {
  const fixed = label(100, 100, 176, {}, 0);
  const tag = label(110, 100, 105, {}, 2);
  placeLabels([tag, fixed], frame, 8);
  const displacement = tag.dy;
  assert.equal(Math.abs(displacement * 2), 33);
  assert.equal(fixed.dy, 0);
  placeLabels([tag, fixed], frame, 8);
  assert.equal(tag.dy, displacement);
  fixed.content.style.opacity = "0";
  placeLabels([tag, fixed], frame, 8);
  assert.equal(tag.dy, 0);
});

test("overhanging math terms retain a common baseline and clear adjacent captions", () => {
  const equation = { type: "math" };
  const first = label(70, 80, 60, equation);
  const next = label(120, 80, 30, equation);
  const caption = label(140, 80, 70, {}, 2);
  placeLabels([first, next, caption], frame, 8);
  assert.equal(next.dx * 2, 10);
  assert.equal(next.dy, first.dy);
  assert.ok(caption.dx || caption.dy);
});

test("code stays on its ground, and a label over it makes way", () => {
  const src = { type: "code" };
  const lines = [label(100, 80, 200, src, 0), label(100, 110, 200, src, 0)];
  const name = label(120, 80, 60, {}, 0);
  placeLabels([name, ...lines], frame, 8);
  assert.ok(lines.every((l) => l.dx === 0 && l.dy === 0));
  assert.ok(name.dx || name.dy);
});

test("an index number that can't stay by its box is hidden, and comes back", () => {
  const word = label(100, 100, 176, {}, 0), index = label(110, 100, 20, {}, 2);
  index.index = true;
  placeLabels([word, index], frame, 8);
  assert.equal(index.hidden, true);
  assert.equal(index.dy, 0);
  word.content.style.opacity = "0";
  placeLabels([word, index], frame, 8);
  assert.equal(index.hidden, false);
});

test("what replaces words that are leaving takes their place", () => {
  const old = label(100, 100, 176, {}, 1), next = label(110, 100, 105, {}, 1);
  old.going = 1;
  placeLabels([old, next], frame, 8);
  assert.equal(next.dx, 0);
  assert.equal(next.dy, 0);
});

test("a column of letters keeps its own even spacing", () => {
  const letters = Array.from({ length: 6 }, (_, i) => label(100, 10.1 + i * 27.3, 20, {}, 1));
  placeLabels(letters, frame, 12);
  for (const l of letters) assert.deepEqual([l.dx, l.dy], [0, 0]);
});
