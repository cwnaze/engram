export async function api(path, { method = "GET", body } = {}) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let msg = res.statusText;
    try { msg = (await res.json()).detail || msg; } catch {}
    throw new Error(msg);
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

// mcq and numeric answers are checked locally; short answers go to Claude (or self-grading).
export function checkLocal(item, given) {
  if (item.answer_type === "numeric" || item.type === "numeric") {
    const a = parseFloat(String(item.answer).replace(/,/g, "")), g = parseFloat(String(given).replace(/,/g, ""));
    if (!Number.isNaN(a) && !Number.isNaN(g)) return Math.abs(a - g) <= 1e-6 + Math.abs(a) * 0.01;
    return norm(item.answer) === norm(given);
  }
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
