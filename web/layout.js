// Layout checks on a settled frame: text that runs off the frame, text that collides with another
// object's text or shape, and text too small to read. The renderer (engram/video.py) calls this at
// rest points in the filmstrip and measures contrast on the same frame's pixels.
//
// After the page checks in motion-skills' `mo check` (cli/lib/check.js, MIT, (c) 2026 Motion
// Skills): judge text only at rest and fully drawn, hit-test what paints over it, and treat a
// full-frame layer as ground, not as a cover.

const opacity = (el) => {
  let o = 1;
  for (let e = el; e && e.nodeType === 1; e = e.parentElement) o *= Number(getComputedStyle(e).opacity);
  return o;
};

// Objects that are one thing on screen share a group: an array's slots and values, an equation's
// terms, a code block's lines.
const group = (id) => String(id || "").replace(/(\[\d+\]|#\d+|:\d+|\.[^.]+)$/, "");

function owner(el) {
  const o = el.closest("[data-id]");
  return o ? o.getAttribute("data-id") : "";
}

export function layoutFindings(motion) {
  const svg = motion.svg, frame = svg.getBoundingClientRect();
  const unit = motion.frame.h / frame.height; // screen px -> canvas px
  const W = frame.right, H = frame.bottom;
  const zoomed = motion.cam.s > 1.05;
  const focused = new Set([...motion.focused].map((o) => o?.id).filter(Boolean));
  const texts = [];
  for (const el of motion.world.querySelectorAll("text, .m-math")) {
    const words = el.dataset?.tex || el.textContent; // MathJax math is paths; its source rides in data-tex
    if (!words.trim()) continue;
    const op = opacity(el);
    if (motion.labels?.some((l) => l.going && l.content.contains(el))) continue; // on its way out as something takes its place
    if (op < 0.2 || getComputedStyle(el).visibility === "hidden") continue;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    if (r.right <= frame.left || r.bottom <= frame.top || r.left >= W || r.top >= H) continue; // another scene's region
    const id = owner(el);
    const shown = el.querySelector?.(".katex-html") || el; // KaTeX also carries hidden MathML and the TeX source
    texts.push({ el, r, id, g: group(id), text: (el.dataset?.tex || shown.textContent).trim().slice(0, 40), opaque: op >= 0.95 });
  }
  const out = [];
  const style = document.createElement("style");
  style.textContent = "*{pointer-events:auto!important}";
  document.head.append(style);
  for (const t of texts) {
    const { r } = t;
    const off = r.left < frame.left - 2 || r.top < frame.top - 2 || r.right > W + 2 || r.bottom > H + 2;
    // while the camera pushes in or a focus is on, cropping what isn't in focus is the framing's choice
    if (off && !((zoomed || focused.size) && !focused.has(t.id))) out.push({ code: "cut", id: t.id, text: t.text });
    if (t.opaque && r.height * unit < 34) out.push({ code: "small", id: t.id, text: t.text, px: Math.round(r.height * unit) });
    // what paints inside the text, other than its own object: the middle and, so a shape that
    // only clips a corner or an end counts too, points out near the edges
    const hits = new Map();
    for (const [fx, fy] of [[0.5, 0.5], [0.2, 0.3], [0.8, 0.3], [0.2, 0.7], [0.8, 0.7],
      [0.04, 0.5], [0.96, 0.5], [0.5, 0.12], [0.5, 0.88], [0.06, 0.15], [0.94, 0.15], [0.06, 0.85], [0.94, 0.85]]) {
      const x = r.left + r.width * fx, y = r.top + r.height * fy;
      if (x < frame.left || y < frame.top || x >= W || y >= H) continue;
      for (const hit of document.elementsFromPoint(x, y)) {
        if (hit === t.el || t.el.contains(hit) || hit.contains(t.el)) continue;
        if (!motion.world.contains(hit)) continue; // ground, parallax decor, overlay band
        const hid = owner(hit);
        if (!hid || group(hid) === t.g || hid === t.id) continue;
        if (hit.classList?.contains("m-halo")) continue; // the focus glow sits behind its object by design
        if (opacity(hit) < 0.15) continue; // an exited ghost
        const hb = hit.getBoundingClientRect();
        // a container (a bucket, a memory region) holding this label is not a collision
        if (hb.left <= r.left && hb.top <= r.top && hb.right >= r.right && hb.bottom >= r.bottom && hb.width * hb.height > 6 * r.width * r.height) continue;
        if (!hits.has(hid)) hits.set(hid, hit.tagName.toLowerCase() === "text" || hit.closest(".m-math") ? "text" : "shape");
      }
    }
    for (const [hid, kind] of hits) out.push({ code: kind === "text" ? "overlap-text" : "overlap-shape", id: t.id, text: t.text, other: hid });
  }
  // text that doesn't touch other text but sits too close to it to read as separate (under CROWD
  // canvas px apart), reported once per pair
  const CROWD = 28;
  const solid = texts.filter((t) => t.opaque);
  for (let i = 0; i < solid.length; i++) {
    for (let j = i + 1; j < solid.length; j++) {
      const a = solid[i], b = solid[j];
      if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
      const gx = Math.max(a.r.left - b.r.right, b.r.left - a.r.right) * unit;
      const gy = Math.max(a.r.top - b.r.bottom, b.r.top - a.r.bottom) * unit;
      if (gx < -1 && gy < -1) {
        if (a.id === b.id && motion.objs.get(a.id)?.type === "counter") continue; // a number and its own name
        // Hit-testing skips a common owner and can miss thin glyphs. Two different
        // labels on the same axes or equation can still cover one another.
        if (!out.some((f) => f.code === "overlap-text" && f.id === a.id && f.other === b.id && f.text === a.text))
          out.push({ code: "overlap-text", id: a.id, text: a.text, other: b.id });
        continue;
      }
      if (a.g === b.g || a.id === b.id || gx >= CROWD || gy >= CROWD) continue;
      out.push({ code: "crowd", id: a.id, text: a.text, other: b.id, gap: Math.round(Math.max(gx, gy)) });
    }
  }
  style.remove();
  return { // (contrast isn't judged on a drawing lying on the ground: its box is mostly ground)
    texts: texts.filter((t) => t.opaque && !(motion.cam.tilt > 12)).map((t) => ({ id: t.id, text: t.text, box: [t.r.left - frame.left, t.r.top - frame.top, t.r.width, t.r.height] })),
    findings: out,
  };
}
