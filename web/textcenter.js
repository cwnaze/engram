// Vertical centering for SVG text that comes out the same in Safari, Chrome and Firefox.
//
// dominant-baseline="central" is placed from each engine's own reading of the font's metrics, and
// Safari's put text visibly off the middle (array values sat low in their boxes). So the text keeps
// its plain alphabetic baseline and is moved by a measured amount instead: the middle of the font's
// em box (its ascent and descent from the canvas text API, which all three browsers report the same
// way), which is what Chrome's "central" draws. Measured once per font.

const cache = new Map();
let ctx = null;

// How far below the wanted center line the baseline goes, in px, for a CSS font shorthand.
export function centerShift(font, size) {
  if (cache.has(font)) return cache.get(font);
  ctx ||= document.createElement("canvas").getContext("2d");
  let shift = size * 0.35; // what the old em guess did, if the font can't be measured
  if (ctx) {
    ctx.font = font;
    const m = ctx.measureText("Hxgy");
    const up = m.fontBoundingBoxAscent, down = m.fontBoundingBoxDescent;
    if (up > 0 && down >= 0) shift = (up - down) / 2;
    else if (m.actualBoundingBoxAscent > 0) shift = m.actualBoundingBoxAscent / 2; // older engines: half the capital height
  }
  // remember it only once the web font is in: a fallback font's numbers would stick otherwise
  if (!document.fonts?.check || document.fonts.check(font)) cache.set(font, shift);
  return shift;
}

// Center an SVG <text> (already in the page, so its font is known) on its y.
export function centerText(t, size) {
  const cs = getComputedStyle(t);
  const px = parseFloat(cs.fontSize) || size || 16;
  const font = cs.fontFamily ? `${cs.fontStyle} ${cs.fontWeight} ${px}px ${cs.fontFamily}` : "";
  t.removeAttribute("dominant-baseline");
  t.setAttribute("dy", font ? centerShift(font, px).toFixed(2) : `${(px * 0.35).toFixed(2)}`);
  return t;
}
