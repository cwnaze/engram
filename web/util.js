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

export function toast(msg, ms = 4200) {
  const el = h("div", { class: "toast", role: "status" }, msg);
  document.body.append(el);
  requestAnimationFrame(() => el.classList.add("in"));
  setTimeout(() => { el.classList.remove("in"); setTimeout(() => el.remove(), 300); }, ms);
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
    try { window.renderMathInElement(el, { delimiters: [{ left: "$$", right: "$$", display: true }, { left: "$", right: "$", display: false }], throwOnError: false }); } catch {}
  }
  return el;
}
