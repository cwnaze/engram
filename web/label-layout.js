// The on-screen box of an element, the same in every browser. An equation term is a nested <svg>
// (MathJax's) with a viewBox, and Firefox reports its client rect several times too wide (614 px
// for a term Chrome measures at 90): terms pushed apart to clear that phantom width ran off the
// frame. So a nested svg is measured from its own x/y/width/height through its parent's matrix.
export function screenRect(el) {
  if (el?.ownerSVGElement && el.tagName.toLowerCase() === "svg") {
    const m = el.parentNode?.getScreenCTM?.();
    const x = parseFloat(el.getAttribute("x")) || 0, y = parseFloat(el.getAttribute("y")) || 0;
    const w = parseFloat(el.getAttribute("width")) || 0, h = parseFloat(el.getAttribute("height")) || 0;
    if (m && w && h) {
      const pts = [[x, y], [x + w, y], [x, y + h], [x + w, y + h]].map(([px, py]) => [m.a * px + m.c * py + m.e, m.b * px + m.d * py + m.f]);
      const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
      const left = Math.min(...xs), top = Math.min(...ys), right = Math.max(...xs), bottom = Math.max(...ys);
      return { left, top, right, bottom, width: right - left, height: bottom - top };
    }
  }
  return el.getBoundingClientRect();
}

// Position visible text in screen coordinates, then convert the displacement back to SVG
// coordinates. Animation owns the content transforms; layout owns only the enclosing group.
export function placeLabels(labels, frame, gap) {
  const groups = new Map();
  const visible = new Map();
  function shown(el) {
    if (!el || el.tagName === "BODY") return true;
    if (!visible.has(el)) visible.set(el, el.style?.opacity !== "0" && el.style?.visibility !== "hidden" && shown(el.parentElement));
    return visible.get(el);
  }
  for (const item of labels) {
    const { layer, content, key, priority } = item;
    if (item.going || !shown(content)) continue; // one on its way out stays put, and holds no place
    const visual = key.type === "math" ? content.querySelector(".m-math") : content;
    const r = visual ? screenRect(visual) : content.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const m = layer.parentNode.getScreenCTM();
    if (!m || Math.abs(m.a * m.d - m.b * m.c) < 1e-8) continue;
    const x = r.left - m.a * item.dx - m.c * item.dy;
    const y = r.top - m.b * item.dx - m.d * item.dy;
    if (x >= frame.right || x + r.width <= frame.left || y >= frame.bottom || y + r.height <= frame.top) continue;
    let group = groups.get(key);
    if (!group) {
      group = { left: x, top: y, right: x + r.width, bottom: y + r.height, priority, code: key.type === "code", parts: [] };
      groups.set(key, group);
    }
    group.left = Math.min(group.left, x);
    group.top = Math.min(group.top, y);
    group.right = Math.max(group.right, x + r.width);
    group.bottom = Math.max(group.bottom, y + r.height);
    group.parts.push({ item, m, x, y, width: r.width, height: r.height, shift: 0 });
  }

  const occupied = [];
  for (const box of [...groups.values()].sort((a, b) => (b.code - a.code) || a.priority - b.priority)) {
    if (box.parts[0].item.key.type === "math" && box.parts.length > 1) {
      // During a rearrangement, or when a changed glyph overhangs its advance,
      // keep terms on their own baseline and reserve their actual painted width.
      const ordered = [...box.parts].sort((a, b) => a.x - b.x);
      for (let i = 1; i < ordered.length; i++) {
        const part = ordered[i];
        for (const prev of ordered.slice(0, i)) {
          if (prev.y + prev.height <= part.y || part.y + part.height <= prev.y) continue;
          part.shift = Math.max(part.shift, prev.x + prev.shift + prev.width - part.x);
        }
        box.right = Math.max(box.right, part.x + part.shift + part.width);
      }
    }
    const width = box.right - box.left, height = box.bottom - box.top;
    // (two set at one size and laid out closer than the gap, but clear of each other, are a list: they keep their
    // own spacing; pushed a little further apart each time, a column's last letter ended up out beside it)
    const clear = (b) => {
      if (Math.abs(b.height - height) > height * 0.15 || b.priority !== box.priority) return gap;
      return Math.min(gap, Math.max(-0.2 * height, Math.abs(box.top - b.y0) - height - 0.5)); // (half a pixel for rounding)
    };
    const fits = (x, y) => occupied.every((b) => x >= b.right + gap || x + width <= b.left - gap ||
      y >= b.bottom + clear(b) || y + height <= b.top - clear(b));
    let left = box.left, top = box.top, best = 0;
    // (a block of code stays on its dark ground, which doesn't move: other labels make way for it)
    if (box.parts[0].item.key.type !== "code" && !fits(left, top)) {
      // A nearest free rectangle touches an obstacle or the frame on at least one axis.
      const xs = [left, frame.left, frame.right - width], ys = [top, frame.top, frame.bottom - height];
      for (const b of occupied) {
        xs.push(b.left - gap - width, b.right + gap);
        ys.push(b.top - gap - height, b.bottom + gap);
      }
      best = Infinity;
      for (const x of xs) {
        if (x !== box.left && (x < frame.left || x + width > frame.right + 0.01)) continue;
        for (const y of ys) {
          if (y < frame.top || y + height > frame.bottom + 0.01) continue;
          const cost = (x - box.left) ** 2 + (y - box.top) ** 2;
          if (cost < best && fits(x, y)) { left = x; top = y; best = cost; }
        }
      }
    }
    // an index number that can't stay by its own box goes unshown: "0 1 2" ended up scattered around the row
    const only = box.parts[0].item;
    if (only.index) {
      const hide = best > (height * 0.7) ** 2;
      if (hide !== !!only.hidden) { only.hidden = hide; only.layer.setAttribute("opacity", hide ? "0" : "1"); }
      if (hide) continue;
    }
    occupied.push({ left, top, right: left + width, bottom: top + height, height, y0: box.top, priority: box.priority });
    for (const { item, m, shift } of box.parts) {
      const x = left - box.left + shift, y = top - box.top, det = m.a * m.d - m.b * m.c;
      const dx = (m.d * x - m.c * y) / det, dy = (m.a * y - m.b * x) / det;
      if (Math.abs(dx - item.dx) + Math.abs(dy - item.dy) < 0.001) continue;
      item.layer.setAttribute("transform", `translate(${dx} ${dy})`);
      item.dx = dx; item.dy = dy;
    }
  }
}
