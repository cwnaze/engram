// How things move. Lines are drawn, sheets settle, nothing bounces. Everything here starts from content
// that's already on the page and visible: an animation that never runs hides nothing.

export const reduced = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
export const OUT = "cubic-bezier(.16, 1, .3, 1)";

// A few things settling into place, quickly and together: this runs on every page change.
export function settle(els, { y = 6, step = 0, cap = 260, duration = 200, delay = 0 } = {}) {
  if (reduced()) return;
  [...els].forEach((el, i) => {
    if (!el?.animate) return;
    el.animate([{ opacity: 0, transform: `translateY(${y}px)` }, { opacity: 1, transform: "none" }],
      { duration, delay: delay + Math.min(i * step, cap), easing: OUT, fill: "backwards" });
  });
}

// [data-reveal] pieces settle as the page scrolls to them, once; the figures in them are plotted then.
// The observer looks a little below the fold, so a piece starts before it's seen, never after.
// A figure is plotted the first time it's met in a visit, then it's simply there.
let io = null;
const plotted = new Set();
export function reveal(root, scroller) {
  io?.disconnect();
  io = null;
  if (reduced()) return;
  const items = root.querySelectorAll("[data-reveal]");
  if (!items.length) return;
  io = new IntersectionObserver((entries, obs) => {
    const now = entries.filter((e) => e.isIntersecting);
    now.sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top || a.boundingClientRect.left - b.boundingClientRect.left);
    settle(now.map((e) => e.target), { y: 10, step: 18, cap: 90, duration: 240 });
    for (const e of now) {
      obs.unobserve(e.target);
      const traces = e.target.matches(".trace") ? [e.target] : e.target.querySelectorAll(".trace:not(.trace-lg)");
      [...traces].filter((t) => !plotted.has(t.dataset.trace)).forEach((t, i) => { plotted.add(t.dataset.trace); t.style.setProperty("--d", `${Math.min(i * 40, 320)}ms`); t.classList.add("plot"); });
    }
  }, { root: scroller, rootMargin: "0px 0px 48px 0px" });
  items.forEach((el) => io.observe(el));
}

// A lesson's figure travels with it: from the list it was picked in to the page it opens.
let left = null;
export function watchTraces() {
  document.addEventListener("click", (e) => {
    const a = e.target.closest?.("a[href]");
    const t = a?.querySelector("[data-trace]") || a?.closest("[data-carries]")?.querySelector("[data-trace]");
    left = t ? { seed: t.dataset.trace, rect: t.getBoundingClientRect(), at: performance.now() } : null;
  }, true);
}
export function landTrace(root) {
  const from = left;
  left = null;
  if (!from || reduced() || performance.now() - from.at > 2500) return false;
  const el = root.querySelector(`.head [data-trace="${CSS.escape(from.seed)}"]`);
  if (!el) return false;
  const to = el.getBoundingClientRect();
  if (!to.width || !from.rect.width) return false;
  const k = from.rect.width / to.width;
  el.animate([
    { transform: `translate(${from.rect.left - to.left}px, ${from.rect.top - to.top}px) scale(${k})`, transformOrigin: "0 0" },
    { transform: "none", transformOrigin: "0 0" },
  ], { duration: 560, easing: "cubic-bezier(.3, .9, .25, 1)" });
  return true;
}

// Changing the light: the new theme spreads from the switch that was pressed.
export function relight(change, from) {
  if (!document.startViewTransition || reduced() || document.visibilityState !== "visible") return change();
  const r = from?.getBoundingClientRect?.();
  const x = r ? r.left + r.width / 2 : innerWidth / 2, y = r ? r.top + r.height / 2 : innerHeight / 2;
  const far = Math.hypot(Math.max(x, innerWidth - x), Math.max(y, innerHeight - y));
  const vt = document.startViewTransition(change);
  vt.ready.then(() => document.documentElement.animate(
    { clipPath: [`circle(0 at ${x}px ${y}px)`, `circle(${far}px at ${x}px ${y}px)`] },
    { duration: 520, easing: "cubic-bezier(.4, 0, .2, 1)", pseudoElement: "::view-transition-new(root)" })).catch(() => {});
}

// Work tied to how far the page has scrolled, at most once a frame.
export function onScroll(scroller, fn) {
  let queued = false;
  const run = () => { queued = false; fn(scroller.scrollTop); };
  const h = () => { if (!queued) { queued = true; requestAnimationFrame(run); } };
  scroller.addEventListener("scroll", h, { passive: true });
  window.addEventListener("resize", h);
  fn(scroller.scrollTop);
  return () => { scroller.removeEventListener("scroll", h); window.removeEventListener("resize", h); };
}

// A page's strip keeps the title in reach once the heading has scrolled past it.
export function watchHead(root, scroller) {
  const strip = root.querySelector(".strip"), h1 = root.querySelector(".head h1, .hero h1");
  if (!strip || !h1) return () => {};
  const io2 = new IntersectionObserver(([e]) => {
    strip.classList.toggle("past", !e.isIntersecting && e.boundingClientRect.top < 120);
  }, { root: scroller, rootMargin: "-58px 0px 0px 0px" });
  io2.observe(h1);
  const off = onScroll(scroller, (y) => strip.classList.toggle("stuck", y > 6));
  return () => { io2.disconnect(); off(); };
}
