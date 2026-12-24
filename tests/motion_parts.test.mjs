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
