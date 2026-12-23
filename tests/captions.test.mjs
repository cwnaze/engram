import assert from "node:assert/strict";
import { test } from "node:test";
import { captionGroups } from "../web/captions.js";

const say = (text, beat = 0, t0 = 0, each = 0.3) => {
  const w = text.split(" ");
  return w.map((x, i) => ({ w: x, t: t0 + i * each, beat, end: t0 + w.length * each }));
};
const lines = (g) => g.map((x) => x.words.map((w) => w.w).join(" "));

test("every spoken word is on screen while it's said", () => {
  const words = [...say("Loop two also has five rounds, but its steps keep halving."), ...say("Sixteen, eight, four, two, one. Guess the total.", 1, 3.5)];
  const g = captionGroups(words);
  for (const w of words) {
    const on = g.find((x) => w.t >= x.start && w.t < x.end);
    assert.ok(on?.words.some((x) => x.t === w.t), `"${w.w}" at ${w.t}`);
  }
  for (const x of g) assert.ok(x.end > x.start && x.words.length <= 3);
});

test("a group stays until the next one, across lines too", () => {
  const g = captionGroups([...say("Each item costs five steps."), ...say("Plus two more.", 1, 1.9)]);
  for (let i = 1; i < g.length; i++) assert.equal(g[i - 1].end, g[i].start);
});

test("groups break at pauses, keep a name whole, and drop the punctuation that isn't said", () => {
  const got = lines(captionGroups(say("But Big O asks how that grows, right?", 0, 0, 0.5)));
  assert.ok(got.some((x) => x.includes("Big O")), got.join(" / "));
  assert.ok(got.at(-1).endsWith("right?") && !got.some((x) => /grows right/.test(x)), got.join(" / "));
  assert.ok(!got.join(" ").includes(","));
  assert.ok(lines(captionGroups(say("So that's O(n), growing."))).join(" ").includes("O(n)"));
});
