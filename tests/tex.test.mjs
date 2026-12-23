import test from "node:test";
import assert from "node:assert/strict";
import { oneSlash, texFix } from "../web/util.js";

// KaTeX can't parse a prime right after a spacing command (LaTeX can): the quick check showed
// "\int_a^b\vec F\cdot\vec r\,'(t)\,dt" as red source. texFix puts the prime on an empty group.
test("a prime after a spacing command gets an empty group to sit on", () => {
  assert.equal(texFix("\\vec r\\,'(t)"), "\\vec r\\,{}'(t)");
  assert.equal(texFix("|\\vec r\\,'|"), "|\\vec r\\,{}'|");
  assert.equal(texFix("\\vec{r}\\;'"), "\\vec{r}\\;{}'");
});

test("everything else is left alone", () => {
  for (const tex of ["f'(x)", "\\vec r'(t)", "x\\,dx", "\\int_a^b f(x)\\,dx", "y''"]) assert.equal(texFix(tex), tex);
});

// A short said "5times16 = 80" and "16rightarrow31": the script had written the backslashes twice.
test("a command written with a doubled backslash is still that command", () => {
  assert.equal(oneSlash("5 \\\\times 16 = 80"), "5 \\times 16 = 80");
  assert.equal(oneSlash("8\\\\,?"), "8\\,?");
  assert.equal(oneSlash("5 \\times 16"), "5 \\times 16");
  const rows = "\\begin{bmatrix} a \\\\ b \\\\c \\end{bmatrix}";
  assert.equal(oneSlash(rows), rows);
});
