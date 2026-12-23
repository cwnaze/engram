// Practice, drawn. A run is one line with a segment per card: heavy for right the first time, broken
// for missed, orange where you are. At the end, the cards sit on a line of days: when each comes back.
import { h } from "../util.js";
import { reduced, OUT } from "./moves.js";

// "in under 10 minutes", "tomorrow", "in 6 days", "in 3 weeks"
export function backIn(days) {
  if (days < 0.02) return "in a few minutes";
  if (days < 1) return "later today";
  if (days < 1.5) return "tomorrow";
  if (days < 14) return `in ${Math.round(days)} days`;
  if (days < 60) return `in ${Math.round(days / 7)} weeks`;
  return `in ${Math.round(days / 30)} months`;
}

export function runLine(cards) {
  const segs = new Map(cards.map((c) => [c.id, h("i", {})])), first = new Set();
  const said = h("span", { class: "run-said muted small", role: "status" });
  const line = h("div", { class: "run-line", role: "img", "aria-label": `${cards.length} cards` }, [...segs.values()]);
  return {
    el: h("div", { class: "run" }, line, said),
    at(id) { for (const [k, s] of segs) s.classList.toggle("now", k === id); },
    grade(id, right) {
      const s = segs.get(id);
      if (!s) return;
      if (!first.has(id)) s.classList.add(right ? "right" : "missed"); // the first try is what's kept
      else if (right) s.classList.add("retried");
      first.add(id);
      line.setAttribute("aria-label", `${first.size} of ${cards.length} cards answered`);
    },
    say(text) { said.textContent = text; if (!reduced()) said.animate?.([{ opacity: 0, transform: "translateX(-6px)" }, { opacity: 1, transform: "none" }], { duration: 260, easing: OUT }); },
  };
}

// Each card a dot over the day it returns, dots for the same day stacked. The scale is logarithmic,
// since a missed card is minutes away and an easy one weeks.
const MARKS = [[0, "Today"], [1, "1 day"], [3, "3 days"], [7, "1 week"], [30, "1 month"], [120, "4 months"]];
export function returnsChart(days) {
  if (!days.length) return null;
  const top = Math.max(7, ...days), W = 520, x = (d) => 12 + (Math.log1p(Math.max(0, d)) / Math.log1p(top)) * (W - 44);
  const cols = new Map();
  for (const d of [...days].sort((a, b) => a - b)) { const k = Math.round(x(d) / 12); cols.set(k, [...(cols.get(k) || []), d]); }
  const tall = Math.max(...[...cols.values()].map((c) => c.length)), step = Math.min(11, 90 / tall), H = Math.max(28, tall * step + 14);
  const dots = [...cols].flatMap(([k, c]) => c.map((d, i) => `<circle cx="${k * 12}" cy="${(H - 9 - i * step).toFixed(1)}" r="${Math.min(4, step / 2.4).toFixed(1)}" class="${d < 1 ? "soon" : ""}"><title>Back ${backIn(d)}</title></circle>`)).join("");
  const marks = MARKS.filter(([d]) => d <= top * 1.02).map(([d, t]) => `<path class="tick" d="M${x(d).toFixed(1)} ${H}v5"/><text x="${x(d).toFixed(1)}" y="${H + 18}" text-anchor="${d ? "middle" : "start"}">${t}</text>`).join("");
  const soon = days.filter((d) => d < 1).length;
  const el = h("figure", { class: "returns", html: `<figcaption>When these cards come back</figcaption><svg viewBox="0 0 ${W} ${H + 24}" role="img" aria-label="${soon} of ${days.length} cards come back today, the furthest ${backIn(Math.max(...days))}"><path class="axis" pathLength="1" d="M4 ${H}H${W - 4}"/>${marks}${dots}</svg>` });
  if (!reduced()) {
    el.querySelectorAll("circle").forEach((c, i) => c.animate?.([{ opacity: 0, transform: "translateY(-16px)" }, { opacity: 1, transform: "none" }], { duration: 380, delay: 200 + Math.min(i * 22, 700), easing: OUT, fill: "backwards" }));
    el.querySelector(".axis").animate?.([{ strokeDasharray: 1, strokeDashoffset: 1 }, { strokeDasharray: 1, strokeDashoffset: 0 }], { duration: 600, easing: OUT });
  }
  return el;
}
