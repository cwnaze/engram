// The questions a video stops to ask (web/asking.js). Run: node tests/asking.test.mjs
import assert from "node:assert/strict";
import { heldAt, markTyped } from "../web/asking.js";

const beat = (si, ask) => ({ si, b: ask ? { predict: {} } : {} });
const flat = [beat(0), beat(1), beat(1, true), beat(1), beat(2, true), beat(2)];
const seen = (...s) => (si) => s.includes(si);
assert.equal(heldAt(flat, seen(), 5), 2); // held at the first question
assert.equal(heldAt(flat, seen(), 2), 2);
assert.equal(heldAt(flat, seen(), 1), 1); // what comes before it is open
assert.equal(heldAt(flat, seen(1), 5), 4);
assert.equal(heldAt(flat, seen(1, 2), 5), 5);
assert.equal(heldAt(flat, seen(), 5, 3), 4); // picked up past the first one
assert.equal(heldAt(flat, seen(), 3, 3), 3);

const cars = "How many cars have to move?";
const verdicts = [
  [cars, "4", "4", true], [cars, "4", " four ", true], [cars, "4", "4 cars.", true], [cars, "4", "4 car", true], [cars, "4", "5", false],
  [cars, "100", "99", false], [cars, "100", "100.0", true], [cars, "21", "twenty-one", true], [cars, "four", "4", true],
  [cars, "4", "3 cars", false], [cars, "-2", "2", false],
  // can't be read for sure: shown beside the answer, not marked
  [cars, "4", "4 or 5", null], [cars, "4", "4 million", null], [cars, "4", "4k", null], [cars, "4", "all of them", null], [cars, "1.5", "1 5", null],
  ["What share is left?", "50%", "50", true], ["What share is left?", "50%", "0.5", true], ["What share is left?", "0.5", "50%", true],
  ["What share is left?", "50%", "40%", false], ["What share is left?", "2/3", "0.67", true], ["What share is left?", "2/3", "0.5", false],
  // words: another wording may be right
  ["Which one moves?", "every block", "Every block", true], ["Which one moves?", "every block", "all of them", null],
  ["Which one moves?", "every block", "3", null], ["Which one moves?", "", "anything", null],
];
for (const [prompt, answer, given, want] of verdicts) assert.equal(markTyped({ prompt, answer }, given), want, `${answer} vs ${given}`);
console.log(`asking: ${verdicts.length + 7} cases ok`);
