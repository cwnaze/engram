import test from "node:test";
import assert from "node:assert/strict";
const { picture, picturesOf } = await import("../web/ui/pics.js");
const count = (s, re) => (s.match(re) || []).length;

test("each kind draws what it says", () => {
  const tree = picture("tree 8(3(1,6),10(_,14))");
  assert.equal(count(tree, /p-node/g), 6); assert.equal(count(tree, /p-line/g), 5);
  assert.equal(count(picture("graph a>b b>c c>a"), /p-line/g), 6); // a shaft and a head each
  assert.equal(count(picture("array 4 *8 2"), /<rect/g), 3);
  assert.equal(count(picture("bars 1 2 3"), /<rect/g), 3);
  assert.equal(count(picture("plot x^2; 2*x+1 dashed; dot 1,1"), /p-curve/g), 2);
  assert.ok(picture("draw disc 0,0 2; hole 0,0 .1").includes("<mask"));
  assert.ok(count(picture("field -y, x"), /p-line/g) > 30);
  assert.ok(count(picture("surface 3*cos(u), 3*sin(u), v"), /p-face/g) > 200);
});

test("nothing drawn has a broken number, and names can't carry markup", () => {
  for (const s of ["plot 1/x", "plot ln(x)", "plot tan(x)", "surface 1/(x^2+y^2)", "field x/(x^2+y^2), y/(x^2+y^2)", "tree a", "graph a", "plot 3", "bars 0 0"]) {
    const svg = picture(s);
    assert.ok(svg, s); assert.ok(!/NaN|Infinity|undefined/.test(svg), s);
  }
  assert.ok(!picture("tree <script>").includes("<script>"));
  assert.ok(!picture("plot x; text 0,0 <img onerror=x>").includes("<img"));
});

test("a line it can't read draws nothing, and one such puts the question back in words", () => {
  for (const s of ["tree a(b", "graph a=>b", "plot foo(x)", "cat 3", "", null, "surface x, y", "plot x=3..1; x"]) assert.equal(picture(s), "", String(s));
  assert.equal(picturesOf({ choices: ["a", "b"], pictures: ["tree a", "cat 3"] }), null);
  assert.equal(picturesOf({ choices: ["a", "b"], pictures: ["tree a"] }), null);
  assert.equal(picturesOf({ choices: ["a", "b"] }), null);
  assert.deepEqual([...picturesOf({ choices: ["a", "b"], pictures: ["tree a", "tree a(b)"] }).keys()], ["a", "b"]);
});
