// The interface's icons: Lucide's, from the set the videos already load (icons.js), at one weight.
import { ICONS } from "../icons.js";

export function iconHtml(name, cls = "") {
  const parts = (ICONS[name] || []).map(([tag, attrs]) => `<${tag} ${Object.entries(attrs).map(([k, v]) => `${k}="${v}"`).join(" ")}/>`).join("");
  return `<svg class="ico${cls ? ` ${cls}` : ""}" viewBox="0 0 24 24" aria-hidden="true">${parts}</svg>`;
}

export function icon(name, cls = "") {
  const t = document.createElement("template");
  t.innerHTML = iconHtml(name, cls);
  return t.content.firstChild;
}

// Two marks are drawn by hand, stroke by stroke, because they answer the learner: a check for right,
// and the red strike a teacher makes for wrong.
export function mark(kind) {
  const t = document.createElement("template");
  t.innerHTML = kind === "right"
    ? '<svg class="mark right" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M3.500 13.200c1.900 1.300 3.700 3.400 5 5.900C11 12.800 14.700 7.600 20.800 3.900"/></svg>'
    : kind === "wrong"
      ? '<svg class="mark wrong" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M4.200 4.800c5.300 4.300 10.500 9.300 15.200 14.700"/><path pathLength="1" d="M19.300 4.200C13.900 9 8.900 14.400 4.600 20"/></svg>'
      : '<svg class="mark shown" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M3.500 12.400c3-1 5.800 1 8.700.4 2.900-.6 5.400-1.300 8.300-.5"/></svg>';
  return t.content.firstChild;
}
