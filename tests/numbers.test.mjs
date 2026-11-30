// Numeric answers (web/util.js): fractions and decimals. Run: node tests/numbers.test.mjs
import assert from "node:assert/strict";
import { toNumber, checkLocal } from "../web/util.js";

const values = [
  ["2", 2], ["-0.5", -0.5], [".75", 0.75], ["1,200", 1200], ["2/3", 2 / 3], ["-3/4", -0.75], ["- 3 / 4", -0.75],
  ["1 1/2", 1.5], ["-1 1/2", -1.5], ["\\frac{2}{3}", 2 / 3], ["$-\\tfrac12$", -0.5], ["\\frac{-1}{2}", -0.5],
  ["½", 0.5], ["1½", 1.5], ["−2", -2], ["(2/3)", 2 / 3], ["1/0", null], ["2x", null], ["1/2/3", null], ["", null],
];
for (const [s, want] of values) {
  const got = toNumber(s);
  if (want === null) assert.equal(got, null, s);
  else assert.ok(Math.abs(got - want) < 1e-12, `${s}: ${got}`);
}

const num = (answer) => ({ type: "numeric", answer });
const verdicts = [
  [num("2/3"), "0.6667", true], [num("2/3"), "0.67", true], [num("2/3"), "4/6", true], [num("0.6667"), "2/3", true],
  [num("2/3"), "0.6", false], [num("2/3"), "0.7", false], [num("1/2"), "1", false], [num("-3/4"), "-0.75", true],
  [num("\\frac{1}{3}"), ".333", true], [num("1.5"), "3/2", true], [num("1.5"), "1 1/2", true], [num("7"), "7.0", true],
  [num("7"), "8", false], [num("none"), "None", true],
];
let bad = 0;
for (const [item, given, want] of verdicts) {
  const got = checkLocal(item, given);
  if (got !== want) { bad++; console.log(`✗ ${item.answer} vs ${given}: got ${got}, want ${want}`); }
}
if (bad) { console.log(`${bad} of ${verdicts.length} failed`); process.exit(1); }
console.log(`numbers: ${values.length + verdicts.length} cases ok`);
