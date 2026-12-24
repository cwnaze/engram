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

test("the last thing on screen stays until the next one arrives", () => {
  const hold = new Function(`return ${src.match(/export (function holdForNext[\s\S]*?\n\})/)[1]}`)();
  const scene = (gap) => [{ beats: [
    { narration: "One two three.", actions: [{ do: "add", at: "One", objs: [{ id: "a" }, { id: "b" }] }] },
    { narration: `Now it goes ${gap}`, actions: [{ do: "exit", at: "Now", id: "b" }, { do: "exit", at: "goes", id: "a" }] },
    { narration: "And here is more.", actions: [{ do: "add", at: "more.", objs: [{ id: "c" }] }] },
  ] }];
  const long = scene("away for a long while yet."), short = scene("");
  hold(long); hold(short);
  assert.deepEqual(long[0].beats[1].actions.map((a) => a.id), ["b"]); // it left before the screen emptied
  assert.deepEqual(long[0].beats[2].actions.map((a) => [a.do, a.at]), [["exit", "more."], ["add", "more."]]);
  assert.equal(short[0].beats[1].actions.length, 2);
  const again = JSON.stringify(long); hold(long); assert.equal(JSON.stringify(long), again);
});
