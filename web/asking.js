// The questions a video stops to ask before its reveals.

// Where a skip to `to` really lands: the first question on the way that hasn't been answered holds it, since
// the reveal after it would answer it. `flat` is the video's beats ({si, b}), `answered(si)` says whether that
// scene's question was, and questions before `from` (where a saved viewing picked up) were met last time.
export function heldAt(flat, answered, to, from = 0) {
  const k = flat.findIndex((x, i) => i >= from && x.b.predict && !answered(x.si));
  return k >= 0 && k < to ? k : to;
}
