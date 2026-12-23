export async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw Object.assign(new Error(msg), { status: res.status });
  }
  return res.json();
}

// Poll a background job until it finishes. onTick(seconds) lets the UI show elapsed time.
export async function waitJob(id, onTick = () => {}) {
  const t0 = Date.now();
  for (;;) {
    await new Promise((r) => setTimeout(r, 1500));
    onTick(Math.round((Date.now() - t0) / 1000));
    const j = await api(`/api/jobs/${id}`);
    if (j.status === "done") return j.result;
    if (j.status === "error") throw new Error(j.error);
  }
}

export const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "html") el.innerHTML = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid != null && kid !== false) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
};

// Short notices, stacked at the foot of the page; each leaves on its own, or when it's clicked.
let toasts = null;
export function toast(msg, ms = 4200) {
  if (!toasts?.isConnected) document.body.append(toasts = h("div", { class: "toasts", role: "status", "aria-live": "polite" }));
  const el = h("div", { class: "toast", onclick: () => leave() }, msg);
  toasts.append(el);
  while (toasts.children.length > 4) toasts.firstChild.remove();
  requestAnimationFrame(() => el.classList.add("in"));
  const timer = setTimeout(() => leave(), ms);
  function leave() { clearTimeout(timer); el.classList.remove("in"); setTimeout(() => el.remove(), 260); }
}

// A question before something that can't be undone or takes long. Resolves true or false.
export function ask({ title, body = "", yes = "Continue", no = "Cancel", danger = false }) {
  return new Promise((resolve) => {
    const back = document.activeElement;
    const box = h("dialog", { class: "ask", "aria-labelledby": "ask-title" },
      h("h2", { id: "ask-title" }, title),
      body ? h("p", {}, body) : null,
      h("div", { class: "ask-actions" },
        h("button", { class: "btn", type: "button", onclick: () => box.close("no") }, no),
        h("button", { class: `btn ${danger ? "danger" : "primary"}`, type: "button", onclick: () => box.close("yes") }, yes)));
    box.addEventListener("click", (e) => { if (e.target === box) box.close("no"); });
    box.addEventListener("close", () => { box.remove(); back?.isConnected && back.focus({ preventScroll: true }); resolve(box.returnValue === "yes"); });
    document.body.append(box);
    box.showModal();
    box.querySelector(".ask-actions .btn:last-child").focus();
  });
}

export const norm = (s) => String(s ?? "").toLowerCase().replace(/[\s.,;:!?'"`()]+/g, " ").trim();

const VULGAR = { "½": "1/2", "⅓": "1/3", "⅔": "2/3", "¼": "1/4", "¾": "3/4", "⅕": "1/5", "⅛": "1/8" };
const NUM = String.raw`\d+(?:\.\d*)?|\.\d+`;

// A number as a learner or a lesson writes it: 2, -0.5, .75, 1,200, 2/3, -3/4, 1 1/2, \frac{2}{3},
// $-\tfrac12$, ½. null when it isn't one number (parseFloat read "1/2" as 1).
export function toNumber(s) {
  let t = String(s ?? "").trim().replace(/^\$+|\$+$/g, "").replace(/[−–]/g, "-").replace(/(\d),(?=\d{3}\b)/g, "$1")
    .replace(/[½⅓⅔¼¾⅕⅛]/g, (c) => ` ${VULGAR[c]}`).replace(/\\[dt]?frac\s*\{?\s*(-?\d+)\s*\}?\s*\{?\s*(\d+)\s*\}?/g, "$1/$2")
    .replace(/\\(?:left|right)|[()\s]+$/g, "").trim();
  let m = new RegExp(`^([+-]?)(${NUM})$`).exec(t);
  if (m) return Number(m[1] + m[2]);
  m = new RegExp(`^([+-]?)\\(?\\s*(${NUM})\\s*/\\s*(${NUM})\\s*\\)?$`).exec(t);
  if (m && Number(m[3]) !== 0) return (m[1] === "-" ? -1 : 1) * Number(m[2]) / Number(m[3]);
  m = new RegExp(`^([+-]?)(\\d+)\\s+(\\d+)\\s*/\\s*(\\d+)$`).exec(t); // mixed: 1 1/2
  if (m && Number(m[4]) !== 0) return (m[1] === "-" ? -1 : 1) * (Number(m[2]) + Number(m[3]) / Number(m[4]));
  return null;
}

// Same value: within 1%, or a decimal correctly rounded to 2+ places (0.67 for 2/3).
export function sameNumber(want, given) {
  const a = toNumber(want), g = toNumber(given);
  if (a == null || g == null) return null;
  if (Math.abs(a - g) <= 1e-6 + Math.abs(a) * 0.01) return true;
  const places = (/\.(\d+)\s*$/.exec(String(given).trim()) || ["", ""])[1].length;
  return places >= 2 && Math.abs(a - g) <= 0.5 * 10 ** -places + 1e-9;
}

// mcq and numeric answers are checked locally; short answers go to Claude (or self-grading).
export function checkLocal(item, given) {
  if (item.answer_type === "numeric" || item.type === "numeric") return sameNumber(item.answer, given) ?? norm(item.answer) === norm(given);
  return norm(item.answer) === norm(given);
}

export function shuffle(arr) {
  const a = [...arr];
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return a;
}

// Light inline markdown for prompts and explanations: **bold**, `code`, $math$.
export function rich(text) {
  const el = document.createElement("span");
  const esc = String(text ?? "").replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
  el.innerHTML = esc
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\n/g, "<br>");
  if (window.renderMathInElement) {
    fixKatex();
    try { window.renderMathInElement(el, { delimiters: [{ left: "$$", right: "$$", display: true }, { left: "$", right: "$", display: false }], throwOnError: false }); } catch {}
  }
  return el;
}

// The themes: each styles the whole app and the videos (and the exported MP4) together, in a light
// and a dark mode. `mode` is the one it comes in; the other is a switch away.
export const THEMES = {
  atlas: { name: "Atlas", mode: "dark" },
  night: { name: "Night", mode: "dark" },
  paper: { name: "Paper", mode: "light" },
  chalkboard: { name: "Chalkboard", mode: "dark" },
  blueprint: { name: "Blueprint", mode: "dark" },
  notebook: { name: "Notebook", mode: "light" },
  studio: { name: "Studio", mode: "light" },
  warm: { name: "Warm", mode: "light" },
};

// Put a theme on the page: data-vtheme picks the colors, data-theme light or dark. A theme is a key
// ("notebook") in its own mode, or key-mode ("notebook-dark"), the form an export carries.
export function applyTheme(t, mode) {
  const [name, suffix] = String(t || "").split("-");
  const key = THEMES[name] ? name : "atlas";
  const m = ["light", "dark"].includes(mode) ? mode : ["light", "dark"].includes(suffix) ? suffix : THEMES[key].mode;
  document.documentElement.dataset.vtheme = key;
  document.documentElement.dataset.theme = m;
  return key;
}

// Load the theme's video fonts before a video is built: the engine measures text as it builds, and
// a font the browser hasn't fetched yet measured as the fallback, so words came out spaced wrong.
// A font that doesn't arrive within 3 s is skipped (the video still builds, in the fallback).
export async function themeFonts() {
  const css = getComputedStyle(document.documentElement);
  const fams = [css.getPropertyValue("--m-font"), css.getPropertyValue("--m-display")].map((f) => f.split(",")[0].trim()).filter(Boolean);
  const loads = [...new Set(fams)].flatMap((f) => [400, 650, 750].map((w) => document.fonts.load(`${w} 40px ${f}`)));
  await Promise.race([Promise.allSettled(loads), new Promise((r) => setTimeout(r, 3000))]);
}

// A command written with its backslash doubled ("16 \\rightarrow 31", escaped as if for JSON) is a line
// break and then plain letters: it was drawn as "16rightarrow31". One line of math has no line breaks,
// so the pair is one backslash; in an environment (a matrix's rows) it means what it says.
export const oneSlash = (tex) => (/\\begin/.test(tex) ? String(tex) : String(tex).replace(/\\\\(?=[A-Za-z,;:!])/g, "\\"));

// TeX that KaTeX can't parse though LaTeX can: a prime straight after a spacing command
// ("\vec r\,'(t)") failed as "Got group of unknown type", and the card showed the raw source in red.
// The prime goes on an empty group instead ("\vec r\,{}'(t)"), which looks the same.
export const texFix = (tex) => String(tex).replace(/(\\[,;:!> ])(\s*)(?=')/g, "$1$2{}");

// Every KaTeX call in the app goes through texFix: its two entry points are wrapped once, here (the
// auto-render that rich() uses calls katex.render too).
export function fixKatex() {
  const k = typeof window === "undefined" ? null : window.katex;
  if (!k || k.__fixed) return;
  const render = k.render, toString = k.renderToString;
  k.render = (tex, ...rest) => render.call(k, texFix(tex), ...rest);
  k.renderToString = (tex, ...rest) => toString.call(k, texFix(tex), ...rest);
  k.__fixed = true;
}
fixKatex();
if (typeof window !== "undefined") window.addEventListener?.("load", fixKatex);
