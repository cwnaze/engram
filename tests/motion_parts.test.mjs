// Naming one part of a thing names the whole of it: a row that went on into the next scene lost the
// blocks the script hadn't mentioned one by one.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../web/motion.js", import.meta.url), "utf8");
const mentions = new Function(`return ${src.match(/export (function mentions[\s\S]*?\n\})/)[1]}`)();

test("one block named keeps the whole row", () => {
  assert.ok(mentions(new Set(["row[4]"]), "row[7]") && mentions(new Set(["row"]), "row#2") && mentions(new Set(["row[4]"]), "row"));
  assert.ok(mentions(new Set(["m6.rhs"]), "m6") && mentions(new Set(["c:2"]), "c:5"));
});

test("a thing with a longer name is another thing", () => {
  assert.ok(!mentions(new Set(["row_2[4]", "rows"]), "row[7]") && !mentions(new Set(), "row"));
});

test("a counter's new label renames its caption, unless it's what the number becomes", () => {
  const renames = new Function(`return ${src.match(/export (function renames[\s\S]*?\n\})/)[1]}`)();
  assert.ok(renames("levels, 2 ways", "levels, 100 ways") && renames("cost", "objective") && renames("cents needed", "cents left"));
  assert.ok(!renames("steps", "under 2n") && !renames("most one-way", "V(V−1)") && !renames("settings", "2 to the n"));
});
