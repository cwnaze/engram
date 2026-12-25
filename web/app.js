import { Stage } from "./stage.js";
import { Narrator } from "./narrator.js";
import { runVideo, volumeSlider, setVolume, savedVolume } from "./video.js";
import { mathReady } from "./motion.js";
import { toSpeech } from "./speech.js";
import { api, waitJob, h, toast, ask, checkLocal, shuffle, rich, THEMES, applyTheme, themeFonts } from "./util.js";
import { icon, iconHtml, mark } from "./ui/icons.js";
import { traceSvg, traceOf, traceLabel, TraceFigure } from "./ui/trace.js";
import { settle, reveal, watchTraces, landTrace, relight, watchHead, onScroll, reduced } from "./ui/moves.js";
import { flowGround } from "./ui/ground.js";
import { choiceLook, picturesOf, pictureEl } from "./ui/pics.js";
import { runLine, returnsChart, backIn } from "./ui/returns.js";
import { learnView } from "./ui/learn.js";
import { homeView } from "./ui/home.js";

const narrator = new Narrator();
const main = document.getElementById("main");
const state = { status: null, tree: [], lessons: [], plans: [], jobs: [], filter: "", treeError: "", open: new Set(JSON.parse(safeGet("open") || "[]")) };
let cleanup = () => {};

// The sidebar's width (drag its right edge; double-click resets), remembered here.
// the theme styles the app and the videos together (and the MP4 an export renders). It has its own key
// since Atlas became the default: someone with an older theme saved is shown Atlas once, and what they
// pick after that is kept (index.html reads the same keys before the first paint)
function videoTheme() { return THEMES[safeGet("theme.v2")] ? safeGet("theme.v2") : "atlas"; }
// light or dark, remembered per theme (switching Notebook to dark leaves Atlas as it was)
function themeMode(t = videoTheme()) { const m = safeGet(`vmode.${t}`); return m === "light" || m === "dark" ? m : THEMES[t].mode; }
function setVideoTheme(t) { safeSet("theme.v2", applyTheme(t, themeMode(t))); }
function setThemeMode(m) { safeSet(`vmode.${videoTheme()}`, m); applyTheme(videoTheme(), m); }
// what an export renders in: the theme and its mode
const exportTheme = () => `${videoTheme()}-${themeMode()}`;
applyTheme(videoTheme(), themeMode());
flowGround();

function setupSidebar() {
  const side = document.querySelector(".sidebar"), root = document.documentElement;
  const W = { min: 220, max: 640, base: 300 };
  const setWidth = (w) => root.style.setProperty("--side-w", `${Math.round(Math.max(W.min, Math.min(W.max, w)))}px`);
  const savedW = Number(safeGet("side.width"));
  if (savedW) setWidth(savedW);
  const grip = side.querySelector(".side-resize");
  grip.addEventListener("pointerdown", (e) => {
    e.preventDefault(); grip.setPointerCapture(e.pointerId);
    grip.classList.add("dragging"); document.body.classList.add("resizing");
    const move = (ev) => setWidth(ev.clientX);
    const up = () => {
      grip.removeEventListener("pointermove", move); grip.classList.remove("dragging"); document.body.classList.remove("resizing");
      safeSet("side.width", String(side.getBoundingClientRect().width));
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", up, { once: true });
  });
  grip.addEventListener("dblclick", () => { root.style.removeProperty("--side-w"); safeSet("side.width", ""); });
  grip.addEventListener("keydown", (e) => {
    const step = e.key === "ArrowRight" ? 24 : e.key === "ArrowLeft" ? -24 : 0;
    if (!step) return;
    e.preventDefault(); setWidth(side.getBoundingClientRect().width + step); safeSet("side.width", String(side.getBoundingClientRect().width));
  });

}

// On a narrow window the sidebar is a drawer over the page.
function setupDrawer() {
  const side = document.getElementById("sidebar"), open = document.getElementById("menu-open"), scrim = document.getElementById("scrim");
  const narrow = window.matchMedia("(max-width: 900px)");
  const set = (on) => {
    document.body.classList.toggle("drawer", on);
    open.setAttribute("aria-expanded", String(on));
    scrim.hidden = !on;
    side.inert = narrow.matches && !on;
    if (on) { side.querySelector(".nav-item").focus({ preventScroll: true }); }
  };
  open.addEventListener("click", () => set(true));
  scrim.addEventListener("click", () => { set(false); open.focus(); });
  side.addEventListener("click", (e) => { if (narrow.matches && e.target.closest("a[href]")) set(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && document.body.classList.contains("drawer")) { set(false); open.focus(); } });
  narrow.addEventListener("change", () => set(false));
  set(false);
  openDrawer = () => { if (narrow.matches) set(true); };
}
let openDrawer = () => {};

const isStarted = (l) => !l.youtube && l.done.length > 0;

// a lesson's three phases as three short strokes, one inked per phase done
function strokes(done) {
  const n = PHASES.filter((p) => done.includes(p.key)).length;
  return h("span", { class: `strokes${n >= 3 ? " all" : ""}`, role: "img", title: n >= 3 ? "All three phases done" : `${n} of 3 phases done`, "aria-label": n >= 3 ? "Done" : `${n} of 3 phases done` },
    PHASES.map((p) => h("i", { class: done.includes(p.key) ? "on" : "" })));
}

// ---- where things belong: a course (its hub note) holds units (plans), a unit holds lectures
const hubOf = (plan) => (state.tree || []).find((g) => g.hub && (plan.title.startsWith(`${g.hub} · `) || g.hub.toLowerCase() === (plan.course || "").toLowerCase()))?.hub || "";
const hubOfNote = (name) => (state.tree || []).find((g) => g.hub && (g.hub === name || g.notes.some((n) => n.name === name)))?.hub || "";
const hubHref = (hub) => `#/note/${encodeURIComponent(hub)}`;
// a note no unit lists has no page: its link opens what can be made from it, over the page you're on
const noteLink = (name, attrs, ...kids) => h("a", { ...attrs, href: hubHref(name), title: name, onclick: (e) => { if (e.metaKey || e.ctrlKey || e.shiftKey) return; e.preventDefault(); makeFrom(name); } }, ...kids);
async function openInObsidian(name) {
  try { location.href = (await api(`/api/vault/note?name=${encodeURIComponent(name)}`)).obsidian_url; } catch (e) { toast(e.message); }
}
const hasUnits = new Set(); // hubs seen to list real units
// A course with no units has one plan holding all of it. The course's own page shows that plan, so
// everything that would open the plan opens the course.
const wholeCourse = (plan, hub = hubOf(plan)) => plan.kind === "unit" && !!hub && plan.title === `${hub} · All lessons` && !hasUnits.has(hub);
const planHref = (plan) => { const hub = hubOf(plan); return wholeCourse(plan, hub) ? hubHref(hub) : `#/plan/${plan.id}`; };
// a unit's or lecture's name where its course is already plain from the page: "L10 — First Order Applications"
const unitName = (plan) => { const hub = hubOf(plan); return wholeCourse(plan, hub) ? hub : hub && plan.title.startsWith(`${hub} · `) ? plan.title.slice(hub.length + 3) : plan.title; };
const brief = (title, hub) => (hub && title.startsWith(`${hub} `) && title.length > hub.length + 3 ? title.slice(hub.length + 1).replace(/^[·—–-]\s*/, "") : title);
const planCrumbs = (plan) => { const hub = hubOf(plan); return [hub ? [hub, hubHref(hub)] : plan.course || null, wholeCourse(plan, hub) ? null : [unitName(plan), planHref(plan)]]; };

// the course the open page belongs to, or the link of a plan that belongs to none
function whereIs([page, id, , into, unit]) {
  if (page === "note" || page === "unit") return [hubOfNote(id)];
  const plan = state.plans.find((p) => p.id === (page === "lesson" ? into === "in" && unit : id));
  if (plan) return [hubOf(plan), `#/plan/${plan.id}`];
  return [page === "lesson" ? hubOfNote(state.lessons.find((l) => l.id === id)?.source_note || "") : ""];
}

// what's open, marked in the sidebar: the nav item, and the course it's in
function markActive() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const nav = !parts[0] ? "home" : ["review", "learn"].includes(parts[0]) ? parts[0] : "";
  document.querySelectorAll(".nav-item").forEach((a) => { const on = a.dataset.nav === nav; a.classList.toggle("active", on); on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"); });
  const here = parts[1] ? `#/${parts[0]}/${parts[1]}` : "";
  const [hub, other] = whereIs(parts.map(decodeURIComponent));
  document.querySelectorAll("#courses a").forEach((a) => {
    const to = a.getAttribute("href"), exact = to === location.hash || to === here, on = exact || !!hub && a.dataset.hub === hub || !!other && to === other;
    a.classList.toggle("active", on); on ? a.setAttribute("aria-current", exact ? "page" : "true") : a.removeAttribute("aria-current");
  });
}

// the player's music choice for videos and for shorts (null: not chosen, so each kind's default)
const musicChoice = () => { const v = (k) => { const x = safeGet(k); return x === null ? null : x === "1"; }; return { music: v("music"), music_shorts: v("music.short") }; };
function safeGet(k) { try { return localStorage.getItem(`engram.${k}`); } catch { return null; } }
function safeSet(k, v) { try { localStorage.setItem(`engram.${k}`, v); } catch {} }

const PHASES = [
  { key: "visualize", n: 1, label: "See it", blurb: "The narrated video" },
  { key: "guided", n: 2, label: "Do it with me", blurb: "Problems with a coach" },
  { key: "practice", n: 3, label: "On your own", blurb: "Recall, no hints" },
];

// ---------------------------------------------------------------- boot + sidebar

async function boot() {
  state.status = await api("/api/status");
  // "voice.provider" (not the old "voice" key) so the better default is picked up once Kokoro is installed
  narrator.provider = state.status.tts.includes(safeGet("voice.provider")) ? safeGet("voice.provider") : state.status.tts_default;
  narrator.gender = safeGet("voice.gender") === "male" ? "male" : "female";
  for (const p of ["voicestudio", "phonon", "qwen"]) narrator.voices[p] = safeGet(`voice.${p}`) || "";
  // what reads a line VoiceStudio hasn't rendered yet: the quickest good local voice
  narrator.fast = ["phonon", "qwen", "kokoro"].find((p) => state.status.tts.includes(p)) || "browser";
  warmVoice();
  let missedAt = 0;
  narrator.onMissing = () => {
    if (Date.now() - missedAt < 60000) return;
    missedAt = Date.now();
    toast(`Some lines aren't rendered in ${voiceName() || "this voice"} yet, so ${VOICE_NAMES[narrator.fast].split(" (")[0]} reads them for now.`, 3600);
  };
  // unless a speed was picked, the player matches the exported video's (a touch faster than 1×)
  narrator.rate = Number(safeGet("rate")) || voiceSpeed();
  setVolume(narrator, savedVolume(), false);
  renderStatus();
  setupSidebar();
  setupDrawer();
  watchTraces();
  await Promise.all([loadTree(), loadLessons(), loadPlans()]);
  watchJobs();
  const lessonFiles = document.getElementById("lesson-files");
  const importBtn = document.getElementById("import-lessons");
  importBtn.addEventListener("click", () => lessonFiles.click());
  lessonFiles.addEventListener("change", async () => {
    const files = [...lessonFiles.files];
    if (!files.length) return;
    importBtn.disabled = true;
    importBtn.classList.add("busy");
    try { await importLessons(files); }
    catch (e) { toast(e.message); }
    finally {
      lessonFiles.value = "";
      importBtn.disabled = false;
      importBtn.classList.remove("busy");
    }
  });
  importBtn.disabled = false;
  document.getElementById("search").addEventListener("input", (e) => { state.filter = e.target.value.trim().toLowerCase(); renderSide(); });
  document.getElementById("search").addEventListener("keydown", (e) => {
    if (e.key === "Escape" && e.target.value) { e.stopPropagation(); clearSearch(); }
    else if (e.key === "Enter") document.querySelector("#courses a[href]")?.click();
  });
  document.getElementById("courses").addEventListener("click", (e) => { if (state.filter && e.target.closest("a[href]")) clearSearch(); });
  document.addEventListener("voicechange", renderStatus);
  window.addEventListener("hashchange", route);
  route();
  arrived();
}

// The first page of a visit: the sidebar settles in beside it. Someone whose saved theme was an older
// one is told, once, where it went.
function arrived() {
  let first = true;
  try { first = !sessionStorage.getItem("engram.arrived"); sessionStorage.setItem("engram.arrived", "1"); } catch {}
  if (first) settle(document.querySelectorAll(".sidebar > :not(.side-resize)"), { y: 8, step: 45 });
  const old = safeGet("vtheme");
  if (safeGet("theme.v2") === null) {
    safeSet("theme.v2", "atlas");
    if (THEMES[old]) setTimeout(() => toast(`engram has a new look, Atlas. ${THEMES[old].name} is still in the theme menu.`, 7000), 1400);
  }
}

async function loadTree() {
  if (state.status?.setup) { state.tree = []; renderSide(); return; }
  try { state.tree = await api("/api/vault/tree"); }
  catch (e) { state.tree = []; state.treeError = e.message; renderSide(); return; }
  state.treeError = "";
  renderSide();
}

async function loadLessons() {
  state.lessons = await api("/api/lessons");
  renderSide();
}

async function importLessons(files) {
  const imported = [];
  const errors = [];
  for (const file of files) {
    try {
      const lesson = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      if (!lesson || typeof lesson !== "object" || Array.isArray(lesson)) throw new Error("Expected an Engram lesson.");
      const unit = lesson.format === "engram-unit-v1";
      const result = await api(unit ? "/api/units/import" : "/api/lessons/import", { method: "POST", body: lesson });
      imported.push({ ...result, route: unit ? "plan" : "lesson" });
    } catch (e) {
      errors.push(`${file.name}: ${e instanceof SyntaxError ? "Invalid JSON." : e.message}`);
    }
  }
  if (imported.length) await loadLessons();
  if (imported.some((item) => item.route === "plan")) await loadPlans();
  if (files.length === 1 && imported.length) location.hash = `#/${imported[0].route}/${imported[0].id}`;
  const created = imported.filter((lesson) => lesson.created).length;
  const existing = imported.length - created;
  const messages = [];
  if (created) messages.push(`Imported ${created} ${created === 1 ? "file" : "files"}.`);
  if (existing) messages.push(`${existing} already imported.`);
  if (errors.length) messages.push(errors[0]);
  if (errors.length > 1) messages.push(`${errors.length - 1} more files could not be imported.`);
  toast(messages.join(" "), errors.length ? 7500 : 4200);
}

// The sidebar's foot: the narrator (one menu of every voice, grouped by provider) with its sample
// button, the theme beside settings, then one quiet line of what's connected.
function renderStatus() {
  const s = state.status;
  const llm = s.llm === "api" ? "Claude API" : s.llm === "cli" ? "Claude Code" : s.llm === "none" ? "No model" : s.llm;
  document.getElementById("status").replaceChildren(
    h("div", { class: "side-label" }, "Narrator"),
    h("div", { class: "foot-row" }, narratorMenu(), previewButton()),
    h("div", { id: "voice-load", class: "voice-load", role: "status", "aria-live": "polite", hidden: true }),
    h("div", { class: "foot-row" },
      h("select", { class: "foot-select", "aria-label": "Theme", title: "Theme", onchange: (e) => { const t = e.target.value; relight(() => { setVideoTheme(t); renderStatus(); route(); }, e.target); } },
        Object.entries(THEMES).map(([k, t]) => h("option", { value: k, selected: k === videoTheme() }, `${t.name} theme`))),
      modeButton(),
      h("a", { class: "ctl foot-icon", href: "#/settings", title: "Settings", "aria-label": "Settings", html: GEAR })),
    h("div", { class: "foot-status" },
      footDot("#/setup", s.vault_ok && !s.setup, s.setup ? "Set up vault" : s.vault_ok ? s.vault_name : "Vault missing", `${s.vault || "No vault yet"} · change how engram reads it`),
      calendarDot(s.secretary),
      footDot("#/settings", s.llm !== "none", llm, s.llm === "none" ? "Set up a model in Settings" : `${llm}${s.model ? ` · ${s.model}` : ""} · change in Settings`)),
  );
  renderVoiceLoad();
}

// the theme's light / dark switch: shows the mode it switches to
const GEAR = iconHtml("settings"), SUN = iconHtml("sun"), MOON = iconHtml("moon");
const STOP_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect class="solid" x="6" y="6" width="12" height="12" rx="2"/></svg>';
function modeButton() {
  const dark = themeMode() === "dark";
  return h("button", { class: "ctl foot-icon mode-switch", type: "button", title: dark ? "Light mode" : "Dark mode",
    "aria-label": dark ? "Switch to light mode" : "Switch to dark mode", html: dark ? SUN : MOON,
    onclick: (e) => relight(() => { setThemeMode(dark ? "light" : "dark"); renderStatus(); route(); document.querySelector(".mode-switch")?.focus({ preventScroll: true }); }, e.currentTarget) });
}

// green only while engram can really read the calendar the study blocks are on
function calendarDot(c) {
  if (!c || !(c.connected || c.feed)) return null;
  if (c.calendar) return footDot("#/settings/calendar", true, "Calendar", c.calendar_error || "Study sessions follow your calendar");
  return footDot("#/settings/calendar", c.feed ? false : null, c.feed ? "Calendar" : "Link calendar",
    c.calendar_error || "engram can't see your study blocks yet. Link the calendar in Settings");
}

// ok: true (working), false (broken), null (not set up)
function footDot(href, ok, label, title) {
  return h(href ? "a" : "span", { class: "foot-dot", href, title }, h("span", { class: `dot ${ok ? "ok" : ok === null ? "" : "bad"}` }), h("span", { class: "truncate" }, label));
}

// a provider's female or male voice by name where its id is one (Kokoro's af_heart, macOS's Samantha)
function genderName(provider, g) {
  const v = state.status.voices?.[provider]?.[g];
  if (!v || !["kokoro", "say"].includes(provider)) return g === "male" ? "Male" : "Female";
  return v.replace(/^(af|am|bf|bm)_/, "").replace(/\s*\(.*\)$/, "").replace(/^\w/, (c) => c.toUpperCase());
}

function voiceName() {
  if (studioVoices()) return studioVoices().find((v) => v.id === narrator.voice)?.name || "";
  return genderName(narrator.provider, narrator.gender);
}

// The voice menu of the current provider, for one with more than a female and a male voice:
// VoiceStudio (its own voice, your profiles, each engine's presets) or Qwen (presets, cloned voices).
function studioVoices() {
  const list = state.status.voice_options?.[narrator.provider];
  return list?.length ? list : null;
}

// Qwen3-TTS loads its model on first use (and a new preset voice first makes its reference clip):
// start that as soon as it's picked, and show how far along it is under the voice menu.
let voiceLoad = null, voiceLoadTimer = null;
function warmVoice() {
  clearTimeout(voiceLoadTimer);
  if (narrator.provider !== "qwen") { voiceLoad = null; renderVoiceLoad(); return; }
  api("/api/tts/qwen/warm", { method: "POST", body: { voice: narrator.voice } }).then(trackVoiceLoad).catch(() => {});
}

function trackVoiceLoad(s) {
  voiceLoad = s;
  renderVoiceLoad();
  clearTimeout(voiceLoadTimer);
  if (s.state === "waiting" || s.state === "loading") {
    voiceLoadTimer = setTimeout(() => api("/api/tts/qwen/warm").then(trackVoiceLoad).catch(() => {}), 600);
  } else if (s.state === "ready" || s.state === "error") {
    voiceLoadTimer = setTimeout(() => { voiceLoad = null; renderVoiceLoad(); }, s.state === "ready" ? 2500 : 8000);
  }
}

function renderVoiceLoad() {
  const el = document.getElementById("voice-load");
  if (!el) return;
  const s = voiceLoad;
  // nothing to show: no load running, or the voice was already loaded (no steps to wait for)
  if (!s || s.state === "idle" || (s.state === "ready" && !s.expected)) { el.hidden = true; el.replaceChildren(); return; }
  el.hidden = false;
  const name = studioVoices()?.find((v) => v.id === s.voice)?.name || "the voice";
  const pct = s.state === "ready" ? 100 : Math.round(Math.min(0.97, s.progress || 0) * 100);
  const left = Math.round(Math.max(0, s.expected - s.elapsed));
  const label = s.state === "waiting" ? `Waiting for the GPU to finish a line before loading ${name}…`
    : s.state === "loading" ? `${s.step}: ${left > 1 ? `about ${left}s left` : "almost done"}`
    : s.state === "ready" ? `${name} is ready.`
    : `${name} didn't load: ${s.error || "unknown error"}. The next line will try again.`;
  el.replaceChildren(
    h("div", { class: "voice-load-text" }, label),
    s.state === "error" ? null : h("div", { class: `voice-load-bar${s.state === "waiting" ? " waiting" : ""}`, role: "progressbar",
      "aria-label": `Loading ${name}`, "aria-valuemin": "0", "aria-valuemax": "100", "aria-valuenow": String(pct) },
      h("i", { style: `width:${s.state === "waiting" ? 100 : pct}%` })),
  );
}

// Hear the chosen voice: a sample line, made on the spot (VoiceStudio's take is slow, and cached after).
const PREVIEW_LINE = "Here's how I sound. Same question, same data: one method takes thirty-one years, the other takes thirty-one seconds.";
function previewButton() {
  const btn = h("button", { class: "ctl small voice-preview", title: "Hear this voice", "aria-label": "Hear this voice", onclick: async () => {
    if (btn.classList.contains("playing")) { narrator.stop(); return; }
    // a spinning ring while the sample is made, a stop square while it plays
    btn.classList.add("playing", "loading"); btn.replaceChildren(h("i", { class: "preview-spin", "aria-hidden": "true" }));
    btn.setAttribute("aria-label", "Loading the voice sample, press to cancel");
    if (narrator.provider === "voicestudio") toast("VoiceStudio takes up to a minute to make the sample the first time.", 3600);
    try {
      await narrator.preview(PREVIEW_LINE, () => {
        btn.classList.remove("loading"); btn.innerHTML = STOP_ICON; btn.setAttribute("aria-label", "Stop the voice sample");
      });
    } catch (e) { toast(`Couldn't play that voice: ${e.message}`); }
    finally { btn.classList.remove("playing", "loading"); btn.innerHTML = PLAY_ICON; btn.setAttribute("aria-label", "Hear this voice"); }
  }, html: PLAY_ICON });
  return btn;
}

// The narrator, in the sidebar (the one place it's picked): every voice of every provider set up here,
// grouped by provider. A provider with a menu of voices (VoiceStudio, Qwen) lists them; the rest a
// female and a male one. An option's value is provider|v|voice-id or provider|g|gender.
const SHORT = { elevenlabs: "ElevenLabs", voicestudio: "VoiceStudio", phonon: "Phonon", qwen: "Qwen", kokoro: "Kokoro", say: "macOS", browser: "Browser" };
function narratorMenu() {
  const s = state.status;
  const list = studioVoices();
  if (list && !list.some((v) => v.id === narrator.voice)) {
    // nothing picked yet (or it's gone): the configured default narrator, else the first voice
    const preset = s.voices?.[narrator.provider]?.[narrator.gender];
    narrator.voice = list.some((v) => v.id === preset) ? preset : list[0].id;
  }
  return h("select", { class: "foot-select", "aria-label": "Narrator voice", title: `${voiceName()} · ${VOICE_NAMES[narrator.provider] || narrator.provider}`,
    onchange: (e) => pickVoice(e.target.value) }, voiceOptions(currentVoiceValue()));
}

// the sidebar's voice as a menu value: provider|v|voice-id or provider|g|gender
function currentVoiceValue() {
  return studioVoices() ? `${narrator.provider}|v|${narrator.voice}` : `${narrator.provider}|g|${narrator.gender}`;
}
// every voice set up here, grouped by provider (the browser's own can't be recorded: `recordable`)
function voiceOptions(current, { recordable = false } = {}) {
  const s = state.status;
  return s.tts.filter((p) => !recordable || p !== "browser").map((p) => {
    const voices = s.voice_options?.[p]?.length ? s.voice_options[p].map((v) => [`${p}|v|${v.id}`, v.name])
      : ["female", "male"].map((g) => [`${p}|g|${g}`, genderName(p, g)]);
    return h("optgroup", { label: VOICE_NAMES[p] || p },
      voices.map(([value, name]) => h("option", { value, selected: value === current }, `${name} · ${SHORT[p] || p}`)));
  });
}

// An exported MP4's voice, changed in place: pick any voice set up here and only the audio is redone
// (the picture is copied as it is). Starts on the sidebar's voice.
function revoiceRow(base, file, onStarted = () => {}) {
  if (!file.revoice) return h("p", { class: "muted small revoice-row" }, "This video was rendered before its voice could be changed. Render it once more, and after that its voice can be swapped without rendering the picture again.");
  const current = currentVoiceValue();
  const pick = h("select", { class: "input revoice-pick", "aria-label": "New voice for this video" },
    voiceOptions(current.startsWith("browser|") ? "" : current, { recordable: true }));
  const go = h("button", { class: "btn small", onclick: async () => {
    const [p, kind, ...rest] = pick.value.split("|"), id = rest.join("|");
    go.disabled = true;
    try {
      const body = { voice: p, gender: kind === "g" ? id : "female", voicestudio_voice: kind === "v" ? id : "" };
      const r = await api(`${base}/exports/${encodeURIComponent(file.name)}/revoice`, { method: "POST", body });
      jobSeen.set(r.job, "running");
      toast(`Changing the voice to ${pick.selectedOptions[0]?.textContent || p}. Only the audio is redone.`, 4200);
      await watchJobs();
      onStarted();
    } catch (err) { toast(err.message, 5000); go.disabled = false; }
  } }, "Change voice");
  return h("div", { class: "revoice-row" }, h("label", { class: "revoice-label" }, "Voice"), pick, go);
}

function pickVoice(value) {
  const [p, kind, ...rest] = value.split("|");
  const id = rest.join("|");
  narrator.provider = p;
  safeSet("voice.provider", p);
  if (!Number(safeGet("rate"))) narrator.rate = voiceSpeed(); // no speed picked: the voice's own
  if (kind === "v") { narrator.voice = id; safeSet(`voice.${p}`, id); }
  else { narrator.gender = id === "male" ? "male" : "female"; safeSet("voice.gender", narrator.gender); }
  warmVoice();
  renderStatus();
  document.dispatchEvent(new CustomEvent("narratorchange"));
  toast(p === "voicestudio" ? `Narrator: ${voiceName()}. Lines already rendered in it play right away; the rest render in the background.`
    : `Narrator: ${voiceName()} (${SHORT[p] || p}). The next line uses it.`, 2800);
}

// The lines the player rewrites for speech, which the server can't name: quick-check questions and
// answers, and the guided walkthrough. Rendered with the lesson's own narration.
function narrationLines(lesson) {
  const out = [];
  const checks = [...(lesson.video?.scenes || []), ...(lesson.visualize || [])].map((sc) => sc.check).filter(Boolean);
  for (const c of checks) {
    const why = c.explanation || "";
    out.push(toSpeech(c.question), toSpeech(`Right. ${why}`), toSpeech(`Not quite. ${why}`));
  }
  for (const ex of lesson.guided || []) {
    out.push(toSpeech(ex.setup));
    for (const st of ex.steps || []) out.push(toSpeech(st.instruction), toSpeech(st.explanation));
  }
  return out.filter((t) => t && t.trim());
}

// Under a lesson's title while VoiceStudio narrates: how far the chosen voice has rendered it.
// Opening the lesson (or picking a voice) queues whatever isn't rendered yet.
function narrationBadge(lesson) {
  const el = h("div", { class: "narration-badge" });
  const text = h("p", { class: "muted small" }), bar = progressBar(0, true);
  let asked = "";
  const tick = async () => {
    if (!el.isConnected && asked) return;
    const voice = narrator.provider === "voicestudio" ? narrator.voice : "";
    if (!voice) { el.replaceChildren(); return; }
    let st = {};
    try {
      st = (await api(`/api/lessons/${lesson.id}/narration`))[voice] || {};
      const busy = ["queued", "speaking", "timing"].includes(st.status);
      if (!busy && asked !== voice) {
        asked = voice;
        st = (await api(`/api/lessons/${lesson.id}/narration`, { method: "POST", body: { voice, lines: narrationLines(lesson) } }))[voice] || {};
      }
    } catch (e) { el.replaceChildren(h("p", { class: "muted small" }, `Narration: ${e.message}`)); return; }
    const name = voiceName() || voice;
    const fast = VOICE_NAMES[narrator.fast].split(" (")[0];
    // speech is most of the work; timing the words is the quick last stretch
    const total = st.total || 0;
    const pct = !total ? 0 : st.status === "timing" ? 85 + Math.round(15 * (st.timed || 0) / total)
      : st.status === "speaking" ? Math.round(85 * (st.spoken || 0) / total) : 0;
    const label = st.status === "ready" ? `Narrated by ${name}`
      : st.status === "failed" ? `Rendering ${name} stopped: ${st.error || "unknown error"}. ${fast} reads the lesson meanwhile.`
      : st.status === "timing" ? `Rendering ${name}: timing the words, ${st.timed || 0} of ${st.total || "?"}`
      : st.status === "speaking" ? `Rendering ${name}: ${st.spoken || 0} of ${st.total || "?"} lines. ${fast} reads the rest until they're done.`
      : st.status === "queued" ? `${name} is queued to render. ${fast} reads the lesson meanwhile.` : "";
    const busy = ["queued", "speaking", "timing"].includes(st.status);
    // the bar stays the same element between polls, so its width glides instead of jumping
    text.textContent = busy ? `${label} · ${pct}%` : label;
    bar.hidden = !busy;
    bar.setAttribute("aria-valuenow", pct);
    bar.firstChild.style.width = `${Math.max(3, pct)}%`;
    if (!el.contains(text)) el.replaceChildren(text, bar);
    if (busy) setTimeout(tick, 4000);
  };
  const again = () => {
    if (el.isConnected) return tick();
    document.removeEventListener("narratorchange", again);
    document.removeEventListener("voicechange", again);
  };
  document.addEventListener("narratorchange", again);
  document.addEventListener("voicechange", again);
  setTimeout(tick, 0);
  return el;
}

// The sidebar's voice, for an export (the browser's own voice can't be recorded: the server picks then).
// (the gender too: without it the server took its default, and a male narrator exported female)
function exportVoice() {
  const gender = narrator.gender === "male" ? "male" : "female";
  return narrator.provider === "browser" ? { gender, voicestudio_voice: narrator.voices.voicestudio || "" } : { voice: narrator.provider, gender, voicestudio_voice: narrator.voice };
}

// the player's speeds, with the exported video's own among them
// up to 2x: 1.5x and 2x cost nothing on tests a week later (Murphy et al. 2022), though 1x stays the default
function speeds() { return [...new Set([0.8, 1, voiceSpeed(), 1.15, 1.3, 1.5, 1.75, 2])].sort((a, b) => a - b); }
// the narrator's own pace: ElevenLabs reads naturally at 1x, the other voices play a little faster
function voiceSpeed(p = narrator.provider) { return state.status.video_speeds?.[p] || state.status.video_speed || 1; }

const VOICE_NAMES = { elevenlabs: "ElevenLabs", voicestudio: "VoiceStudio (free, local)", phonon: "Phonon (free, local)", qwen: "Qwen3-TTS (free, local)", kokoro: "Kokoro (free, open source)", say: "macOS voice (free)", browser: "Browser voice (free)" };

// The sidebar lists the courses; a course's page has its units, and a unit's page its lessons. Notes
// that belong to no course are folded under their folder, and typing in the search finds anything.
function renderSide() {
  const due = state.lessons.reduce((a, l) => a + (isStarted(l) ? l.srs?.due || 0 : 0), 0); // a lesson nobody has opened has nothing to remember yet
  const badge = document.getElementById("review-count");
  badge.textContent = due ? String(due) : "";
  badge.title = due ? `${due} card${due === 1 ? "" : "s"} due` : "";
  const el = document.getElementById("courses");
  if (state.filter) { el.replaceChildren(...searchResults(state.filter)); return markActive(); }
  const courses = state.tree.filter((g) => g.hub), folders = state.tree.filter((g) => !g.hub && g.notes.length), loose = state.plans.filter((p) => !hubOf(p));
  const when = (plans) => {
    const late = plans.reduce((a, p) => a + (p.overdue || 0), 0), days = plans.map((p) => p.exam_days).filter((d) => d != null && d >= 0).sort((a, b) => a - b)[0];
    return late ? h("span", { class: "badge" }, `${late} late`) : days == null ? null : h("span", { class: "muted small", title: "Until the exam" }, days === 0 ? "today" : `${days}d`);
  };
  const full = courseName;
  el.replaceChildren(...[
    courses.length ? h("div", { class: "side-label" }, "Courses") : [],
    courses.map((g) => h("a", { class: "course-link", href: hubHref(g.hub), "data-hub": g.hub },
      h("span", { class: "course-name" }, h("strong", { class: "truncate" }, g.hub), full(g) !== g.hub ? h("span", { class: "muted small truncate", title: g.title }, full(g)) : null),
      when(state.plans.filter((p) => hubOf(p) === g.hub)))),
    loose.length ? [h("div", { class: "side-label" }, "Other plans"), loose.map((p) => h("a", { class: "lesson-link", href: `#/plan/${p.id}`, title: p.title }, h("span", { class: "truncate" }, p.title), when([p])))] : [],
    folders.length ? [h("div", { class: "side-label" }, courses.length ? "Other notes" : "Notes"), folders.map((g) => h("details", { class: "group", open: state.open.has(g.key), ontoggle: (e) => {
      e.target.open ? state.open.add(g.key) : state.open.delete(g.key); safeSet("open", JSON.stringify([...state.open]));
    } }, h("summary", { class: "group-head" }, icon("chevron-right", "chev"), h("span", { class: "truncate" }, g.label), h("span", { class: "count" }, g.notes.length)),
      g.notes.map((n) => noteLink(n.name, { class: "lesson-link" }, h("span", { class: "truncate" }, n.name)))))] : [],
    courses.length || loose.length || folders.length ? [] : h("p", { class: "muted small pad" }, state.status?.setup ? "Set up your vault to see your courses." : state.treeError || "No courses yet. Learn something new to have one written, or make a hub note that links to your lecture notes."),
  ].flat(3));
  markActive();
}

function clearSearch() { document.getElementById("search").value = ""; state.filter = ""; renderSide(); }

// Everything whose name holds all the words typed: courses, then units, lessons and notes.
function searchResults(q) {
  const words = q.split(/\s+/), hit = (...t) => { const text = t.join(" ").toLowerCase(); return words.every((w) => text.includes(w)); };
  const row = (href, title, sub = "") => h("a", { class: "lesson-link found", href, title }, h("span", { class: "truncate" }, title), sub ? h("span", { class: "muted small truncate" }, sub) : null);
  const kinds = [
    ["Courses", state.tree.filter((g) => g.hub && hit(g.hub, g.title || "")).map((g) => row(hubHref(g.hub), g.title || g.hub))],
    ["Units", state.plans.filter((p) => !wholeCourse(p) && hit(p.title)).map((p) => row(planHref(p), unitName(p), hubOf(p)))],
    ["Lessons", state.lessons.filter((l) => !l.short_of && hit(l.title, l.source_note || "")).map((l) => row(`#/lesson/${l.id}`, l.title, l.youtube ? "YouTube video" : l.source_note))],
    ["Notes", state.tree.flatMap((g) => g.notes).filter((n) => hit(n.name)).map((n) => row(hubHref(n.name), n.name))],
  ].filter(([, rows]) => rows.length);
  const typed = document.getElementById("search").value.trim();
  const learn = h("a", { class: "lesson-link learn-this", href: `#/learn/new/${encodeURIComponent(typed)}` }, icon("compass"), h("span", {}, `Learn “${typed}” from official sources`));
  if (!kinds.length) return [h("p", { class: "muted small pad" }, "Nothing you have matches that."), learn];
  return [...kinds.flatMap(([name, rows]) => [h("div", { class: "side-label" }, name), ...rows.slice(0, 12), rows.length > 12 ? h("p", { class: "muted small pad" }, `${rows.length - 12} more. Keep typing to narrow it down.`) : null].filter(Boolean)), learn];
}

// ---------------------------------------------------------------- jobs in progress

// Lessons and units keep generating on the server whatever page is open; the sidebar shows them
// with a progress bar, and announces each one when it's ready.
const jobSeen = new Map();
let jobTimer = null;

function progressBar(pct, running = true, label = "Progress") {
  return h("div", { class: `progress${running ? " running" : ""}`, role: "progressbar", "aria-label": label, "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": pct },
    h("i", { style: `width: ${Math.max(3, pct)}%` }));
}

// Something being made: what it is, how far along, the stage it's at. A running one keeps its place on
// the page between polls (`paint` moves its bar and words), so nothing restarts every few seconds.
function makingPanel(title, note = "", cls = "", cancel = null) {
  const head = h("strong", {}), pct = h("span", { class: "making-pct" }), bar = progressBar(0), stage = h("span", { class: "muted small making-stage" });
  const el = h("div", { class: `making ${cls}`.trim() }, plotter(), h("div", { class: "making-main" },
    h("div", { class: "making-top" }, head, pct), bar, h("div", { class: "making-foot" }, stage, cancel), note ? h("p", { class: "muted small" }, note) : null));
  const paint = (name, p, text, paused = false) => {
    head.textContent = name; pct.textContent = `${p}%`; stage.textContent = text;
    bar.classList.toggle("running", !paused); el.classList.toggle("paused", paused);
    bar.setAttribute("aria-valuenow", p); bar.firstChild.style.width = `${Math.max(3, p)}%`;
  };
  paint(title, 0, "");
  return { el, paint };
}
const pausedStage = (j) => /paused/.test(j.stage || "");
// The panel for a job inside `host`: made on its first tick, moved after that.
const panels = new WeakMap();
function paintJob(host, j, title, note, stage = jobStage(j)) {
  let p = panels.get(host);
  if (!p || p.id !== j.id || !host.contains(p.el)) { p = { id: j.id, ...makingPanel(title, note, "", j.can_cancel ? h("button", { class: "btn small making-cancel", type: "button", onclick: () => cancelJob(p.job) }, "Cancel") : null) }; panels.set(host, p); host.replaceChildren(p.el); }
  p.job = j;
  const stop = p.el.querySelector(".making-cancel");
  if (stop) stop.hidden = !!j.stopping;
  p.paint(title, j.progress, stage, pausedStage(j));
}

// Stop something being made. What it would have replaced is still there.
async function cancelJob(j) {
  const stays = { video: "The video you have now stays as it is.", export: "Your last finished render, if there is one, stays.", "unit-export": "Files you've already exported stay.",
    regen: "Videos already finished stay new, and the rest keep their old ones.", unit: "Lessons already made stay.", "plan-lesson": "Lessons already made stay.", shorts: "Shorts already finished are kept for next time." }[j.kind] || "";
  if (!await ask({ title: "Stop this?", body: `${j.title}. ${stays}${["video", "export"].includes(j.kind) ? " What it's done so far is lost." : ""}`, yes: "Stop it", no: "Keep going", danger: true })) return;
  try { await api(`/api/jobs/${j.id}/cancel`, { method: "POST" }); toast("Stopped."); } catch (e) { toast(e.message); }
  watchJobs();
}

// A pen going round a figure: something is working.
function plotter(cls = "") {
  const t = document.createElement("template");
  t.innerHTML = `<svg class="plotter ${cls}" viewBox="0 0 32 32" aria-hidden="true"><path class="track" d="M5 9C5 2 27 2 27 9S5 16 5 23s22 7 22 0S5 16 5 9z"/><path class="pen" pathLength="1" d="M5 9C5 2 27 2 27 9S5 16 5 23s22 7 22 0S5 16 5 9z"/></svg>`;
  return t.content.firstChild;
}
const loadingView = (text) => h("div", { class: "loading", role: "status" }, plotter(), h("span", {}, text));

// Something that didn't load or didn't work, and what to do about it.
function problem(title, message, retry = null, label = "Try again") {
  const t = document.createElement("template");
  t.innerHTML = '<svg class="broken" viewBox="0 0 120 40" aria-hidden="true"><path pathLength="1" d="M3 30c12-1 18-22 30-21 9 1 11 12 17 17"/><path pathLength="1" d="M66 13c6 5 9 17 18 18 13 1 17-19 33-20"/></svg>';
  return h("div", { class: "problem", role: "alert" }, t.content.firstChild, h("div", {}, h("h2", {}, title), h("p", { class: "muted" }, message),
    retry ? h("button", { class: "btn", type: "button", onclick: retry }, label === "Go home" ? icon("arrow-left") : icon("rotate-ccw"), label) : null));
}

// A whole page that couldn't be shown. Something that's gone can't be tried again, so it offers the way home.
function lost(title, e, retry) {
  const gone = e.status === 404;
  const el = problem(title, gone ? "It isn't here anymore. It may have been deleted or renamed." : e.message, gone ? () => { location.hash = "#/"; } : retry, gone ? "Go home" : "Try again");
  return setMain(h("section", { class: "page" }, strip([]), el));
}

async function watchJobs() {
  clearTimeout(jobTimer);
  try { state.jobs = await api("/api/jobs"); } catch { state.jobs = []; }
  let finished = false;
  for (const j of state.jobs) {
    if (jobSeen.get(j.id) === "running" && j.status !== "running") {
      finished = true;
      toast(j.status === "done" ? `Ready: ${j.result?.title || j.title}` : `Couldn't make ${j.title}: ${j.error}`);
    }
    jobSeen.set(j.id, j.status);
  }
  if (finished) await Promise.all([loadLessons(), loadPlans(), state.jobs.some((j) => j.learn) ? loadTree() : null]);
  renderJobs();
  document.dispatchEvent(new CustomEvent("jobs"));
  if (state.jobs.some((j) => j.status === "running")) jobTimer = setTimeout(watchJobs, 3000);
}

function jobHref(j) {
  if (j.learn) return j.result?.note ? hubHref(j.result.note) : `#/learn/${j.learn}`;
  if (j.plan) return `#/plan/${j.plan}`;
  if (j.lesson) return `#/lesson/${j.lesson}${j.kind === "video" ? "/visualize" : ""}`;
  if (j.status === "done" && j.result?.id) return `#/lesson/${j.result.id}`;
  const hub = hubOfNote(j.note || "");
  return hub ? hubHref(hub) : "#/";
}

const fmtElapsed = (s) => (s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`);

function jobStage(j) {
  if (j.status === "done") return "Ready";
  if (j.status === "error") return "Failed";
  if (j.stopping) return "Stopping";
  if (j.lessons_total) return `${j.lessons_ready} of ${j.lessons_total} lessons ready${/paused/.test(j.stage) ? " · paused for the usage limit" : ""}`;
  return `${j.stage || "Starting"}${j.elapsed == null ? "" : ` · ${fmtElapsed(j.elapsed)}`}`; // a build the command line runs has no clock here
}

const jobRows = new Map(); // job id -> its row, kept between polls so its bar glides and nothing blinks
function renderJobs() {
  const shown = state.jobs.filter((j) => j.status === "running" || j.status === "error");
  const list = document.getElementById("job-list");
  document.getElementById("jobs-section").hidden = !shown.length;
  for (const [id, row] of jobRows) if (!shown.some((j) => j.id === id)) { row.el.remove(); jobRows.delete(id); }
  for (const j of shown) {
    let row = jobRows.get(j.id);
    if (!row || row.status !== j.status) {
      const fresh = jobRow(j);
      row ? row.el.replaceWith(fresh.el) : (list.append(fresh.el), settle([fresh.el], { y: 6 }));
      jobRows.set(j.id, row = fresh);
    }
    row.paint(j);
  }
}

function jobRow(j) {
  const pct = h("span", { class: "job-pct" }), bar = progressBar(j.progress), stage = h("span", { class: "muted small truncate job-stage" });
  const running = j.status === "running";
  // the usage limit was reset early: stop waiting and carry on from what's saved
  const wake = h("button", { class: "btn small job-wake", hidden: true, title: "Your usage limit was reset: carry on now", onclick: async (e) => {
    e.preventDefault(); e.stopPropagation();
    await api("/api/jobs/wake", { method: "POST" }).catch(() => {});
    toast("Resuming.");
    watchJobs();
  } }, "Resume now");
  const el = h("a", { class: `job-link st-${j.status}${j.can_cancel ? " can-cancel" : ""}`, href: jobHref(j) },
    h("span", { class: "job-top" }, h("span", { class: "truncate" }, j.title), running ? pct : null), running ? bar : null, stage, wake,
    running ? (j.can_cancel ? h("button", { class: "job-dismiss", "aria-label": `Cancel ${j.title}`, title: "Cancel", onclick: (e) => { e.preventDefault(); e.stopPropagation(); cancelJob(j); }, html: iconHtml("x") }) : null) : h("button", { class: "job-dismiss", "aria-label": "Dismiss", title: "Dismiss", onclick: async (e) => {
      e.preventDefault(); e.stopPropagation();
      await api(`/api/jobs/${j.id}`, { method: "DELETE" }).catch(() => {});
      watchJobs();
    }, html: iconHtml("x") }));
  const paint = (now) => {
    el.setAttribute("href", jobHref(now));
    pct.textContent = `${now.progress}%`; stage.textContent = jobStage(now); stage.title = now.error || "";
    bar.classList.toggle("running", !pausedStage(now));
    bar.setAttribute("aria-valuenow", now.progress); bar.firstChild.style.width = `${Math.max(3, now.progress)}%`;
    wake.hidden = !(running && /paused for the usage limit/.test(now.stage));
  };
  return { el, status: j.status, paint };
}

// ---------------------------------------------------------------- vault setup

// The first thing a new install shows (and "Vault" after): pick the vault, let engram work out how
// it's organized from its structure (folders, frontmatter, headings, links; never what the notes
// say), choose what to include, adjust how it reads the vault, save. Every change previews live.
async function viewSetup() {
  const left = leaving();
  let info;
  try { info = await api("/api/setup"); } catch (e) { return left() ? undefined : setMain(problem("Your vault settings didn't load", e.message, () => viewSetup())); }
  if (left()) return;
  const first = !info.saved;
  const here = location.hash;
  let profile = info.profile ? structuredClone(info.profile) : null;
  let pv = null; // what `profile` makes of the vault
  let dirty = false;

  let phase = profile ? "loading" : "empty"; // empty (nothing analyzed) · loading · ready · error
  let trouble = "";
  let choosing = !profile; // step 1 shows the vault picker, else a one-line summary of the vault in use
  const fill = (r) => ({ list: [], folders: [], keys: [], types: [], lecture_examples: [], unit_examples: [], ...r });

  const path = h("input", { class: "input", type: "text", placeholder: "/Users/you/Documents/My Vault", spellcheck: "false",
    value: profile?.vault || "", "aria-label": "Vault folder", onkeydown: (e) => { if (e.key === "Enter") analyze(); } });
  const go = h("button", { class: "btn", onclick: () => analyze() }, "Analyze");
  const working = h("div", { class: "setup-working" });
  const vaultEl = h("div", { class: "sheet setup-step" });
  const includeEl = h("div", { class: "sheet setup-step", id: "setup-include" });
  const rulesEl = h("div", { class: "sheet setup-step", id: "setup-rules" });
  const finish = h("div", { class: "setup-finish" }); // first run: the one button that finishes setup; after, save status
  let rulesOpen = false;
  const live = { lecture: h("div", { class: "pattern-examples" }), unit: h("div", { class: "pattern-examples" }) };

  // ---- step 1: the vault
  function drawVault() {
    const name = (k) => k.replace(/\/+$/, "").split("/").pop();
    if (!choosing && profile) {
      vaultEl.replaceChildren(
        stepHead(1, "Your vault", ""),
        h("div", { class: "vault-chosen" },
          icon("folder", "vault-icon"),
          h("span", { class: "vault-text" }, h("strong", {}, name(profile.vault)), h("span", { class: "muted small truncate", title: profile.vault }, prettyPath(profile.vault))),
          h("button", { class: "btn ghost small", disabled: phase === "loading", onclick: () => analyze(profile.vault) }, "Analyze again"),
          h("button", { class: "btn ghost small", onclick: () => { choosing = true; drawVault(); } }, "Change")),
        working);
      return;
    }
    const known = info.known;
    if (known.includes(path.value)) path.value = ""; // it has a card: the field is for somewhere else
    vaultEl.replaceChildren(...[
      stepHead(1, "Choose your vault", known.length ? "Pick one of the vaults Obsidian has opened on this computer, or point engram at another folder." : "The folder your Obsidian vault lives in."),
      known.length ? h("div", { class: "vault-cards" }, known.map((k) => h("button", {
        class: `vault-card${profile?.vault === k ? " on" : ""}`, type: "button", title: k, onclick: () => analyze(k),
      }, icon("folder", "vault-icon"),
        h("span", { class: "vault-text" }, h("strong", {}, name(k)), h("span", { class: "muted small truncate" }, prettyPath(k)))))) : null,
      h("div", { class: "vault-other" }, h("span", { class: "muted small" }, known.length ? "Somewhere else?" : "Folder"),
        h("div", { class: "row gap vault-path" }, path, go)),
      profile ? h("button", { class: "linkish", onclick: () => { choosing = false; drawVault(); } }, "Keep the current vault") : null,
      working].filter(Boolean));
  }

  async function analyze(folder) {
    if (folder) path.value = folder;
    if (!path.value.trim()) return toast("Pick or type your vault's folder first.");
    go.disabled = true;
    choosing = false;
    phase = "loading"; drawVault(); drawInclude(); drawRules(); drawBar();
    const tick = (t) => { const e = includeEl.querySelector(".elapsed"); if (e) e.textContent = `${t}s`; };
    try {
      const { job } = await api("/api/setup/analyze", { method: "POST", body: { path: path.value } });
      const r = await waitJob(job, tick);
      if (location.hash !== here) return;
      profile = r.profile; pv = fill(r.preview); dirty = true; phase = "ready";
    } catch (e) { phase = profile ? "ready" : "error"; trouble = e.message; if (!pv) phase = "error"; toast(e.message, 6000); }
    go.disabled = false;
    drawAll();
  }

  // ---- live preview: every change re-reads the vault with the new rules (debounced)
  let timer = 0, seq = 0;
  function changed() {
    dirty = true; drawBar();
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const n = ++seq;
      try {
        const r = await api("/api/setup/preview", { method: "POST", body: { profile } });
        if (n !== seq || location.hash !== here) return;
        pv = fill(r.preview); drawInclude(); drawExamples();
        if (!first) await persist(); // once a vault is set up, changes save as they're made
      } catch (e) { toast(e.message); }
    }, 250);
  }

  // ---- step 2: what to include
  // before there's anything to show: the step, dimmed, saying what it will hold
  function placeholder(el, n, title, text) {
    el.classList.toggle("locked", phase !== "error");
    el.replaceChildren(stepHead(n, title, text),
      phase === "loading" && n === 2 ? h("div", { class: "setup-loading" }, plotter(),
        h("div", {}, h("strong", {}, "Reading how your vault is organized…"), h("p", { class: "muted small" }, "Folders, frontmatter, headings and links only, never what your notes say. ", h("span", { class: "elapsed" }))))
      : phase === "error" && n === 2 ? h("p", { class: "error-text" }, `Couldn't read the vault: ${trouble}`) : "");
  }

  function drawInclude() {
    if (phase !== "ready" || !pv) return placeholder(includeEl, 2, "Choose what to include", "The courses, projects and folders engram finds, to keep or turn off.");
    includeEl.classList.remove("locked");
    const hidden = new Set(profile.hidden_groups || []);
    const skip = new Set(profile.skip_dirs || []);
    // a server older than this page sends groups without their keys: every one would look the same,
    // so turning one off turned them all off. Lock the switches until engram is restarted.
    const stale = pv.list.some((g) => !g.key);
    const setGroups = (keys) => { profile.hidden_groups = keys; changed(); drawInclude(); };
    const row = (g) => h("li", { class: `include-row${hidden.has(g.key) ? " off" : ""}` },
      h("label", { class: "include-main" },
        h("input", { type: "checkbox", class: "toggle", checked: !hidden.has(g.key), disabled: stale, "aria-label": `Include ${g.label}`, onchange: (e) => {
          const next = new Set(hidden); e.target.checked ? next.delete(g.key) : next.add(g.key); setGroups([...next]);
        } }),
        h("span", { class: "include-text" }, h("strong", { class: "truncate" }, g.label),
          h("span", { class: "muted small" }, [`${g.notes} note${g.notes === 1 ? "" : "s"}`, g.hub ? "hub" : "no hub", g.units.length ? `${g.units.length} unit${g.units.length === 1 ? "" : "s"}` : ""].filter(Boolean).join(" · ")))),
      g.units.length ? h("details", { class: "include-units" }, h("summary", {}, "Units"),
        h("ul", {}, g.units.map((u) => h("li", {}, h("span", { class: "truncate" }, u.title), h("span", { class: "muted small" }, `${u.lessons} lesson${u.lessons === 1 ? "" : "s"}`))))) : null);
    includeEl.replaceChildren(...[
      stepHead(2, "Choose what to include", "Turn off anything you don't want in engram. Its notes stay in your vault; engram just won't show them or make lessons from them."),
      facts([pv.groups, pv.groups === 1 ? "group" : "groups"], [pv.notes, "notes"], [pv.units, "units"], [pv.lecture_notes, "split by lecture"]),
      stale ? h("p", { class: "error-text flush" }, "Restart engram to turn courses on or off: the server running now is older than this page.") : null,
      h("div", { class: "include-head" }, h("h4", {}, "Courses and projects"),
        h("div", { class: "row gap tight" },
          h("button", { class: "btn ghost small", disabled: stale, onclick: () => setGroups([]) }, "All"),
          h("button", { class: "btn ghost small", disabled: stale, onclick: () => setGroups(pv.list.map((g) => g.key)) }, "None"))),
      h("ul", { class: "include-list" }, pv.list.map(row)),
      pv.folders.length ? h("div", {},
        h("div", { class: "include-head" }, h("h4", {}, "Folders")),
        h("p", { class: "muted small" }, "Folders engram reads. Turn off attachments, templates, daily notes and anything else that isn't material."),
        h("div", { class: "folder-grid" }, pv.folders.map((f) => h("label", { class: `folder-chip${skip.has(f.name) ? " off" : ""}` },
          h("input", { type: "checkbox", class: "toggle", checked: !skip.has(f.name), onchange: (e) => {
            const next = new Set(skip); e.target.checked ? next.delete(f.name) : next.add(f.name);
            profile.skip_dirs = [...next]; changed(); drawInclude();
          } }),
          h("span", { class: "truncate" }, f.name), h("span", { class: "muted small" }, f.notes))))) : null].filter(Boolean));
  }

  // ---- step 3: how the vault is organized, as controls rather than rules to type
  // step 3, folded away by default: most vaults never need it. Closed, it says in one line what
  // engram found; open, each rule is a label and its control, nothing else.
  function drawRules() {
    if (phase !== "ready" || !pv) return placeholder(rulesEl, 3, "How engram reads your vault", "How it finds courses, hubs, units and lectures.");
    rulesEl.classList.remove("locked");
    const keys = pv.keys.map((k) => k.key);
    const types = pv.types.map((t) => t.value);
    const set = (k) => (v) => { profile[k] = v; changed(); };
    const list = (a) => a.length > 2 ? `${a.slice(0, 2).join(", ")} and ${a.length - 2} more` : a.join(" and ");
    const gist = [profile.group_keys.length ? `Grouped by ${list(profile.group_keys)}` : `Grouped by ${profile.group_fallback === "folder" ? "folder" : profile.group_fallback}`,
      profile.hub_types.length ? `hubs have type ${list(profile.hub_types)}` : "no hub type"].join(" · ");
    const fold = h("details", { class: "rules-fold", ontoggle: (e) => { rulesOpen = e.target.open; } },
      h("summary", {}, stepHead(3, "How engram reads your vault", gist), h("span", { class: "fold-hint" }, "Adjust")),
      h("div", { class: "rules-body" },
        profile.explanation ? h("p", { class: "muted small rules-explain" }, profile.explanation) : null,
        ruleGroup("Courses and projects",
          rule("Group notes by", "First field a note has wins", chips(profile.group_keys, set("group_keys"), keys, "Add a field")),
          rule("Otherwise by", "", h("select", { class: "input", onchange: (e) => set("group_fallback")(e.target.value) },
            [["folder", "Top-level folder"], ...keys.filter((k) => k !== "folder").map((k) => [k, `The “${k}” field`])]
              .map(([v, l]) => h("option", { value: v, selected: v === profile.group_fallback }, l))))),
        ruleGroup("Hubs",
          rule("Note type field", "", h("select", { class: "input", onchange: (e) => set("type_key")(e.target.value) },
            h("option", { value: "", selected: !profile.type_key }, "None"),
            [...new Set([profile.type_key, ...keys].filter(Boolean))].map((k) => h("option", { value: k, selected: k === profile.type_key }, k)))),
          rule("Hub types", "", chips(profile.hub_types, set("hub_types"), types, "Add a type")),
          toggleRule("A note named like its folder is that folder's hub", profile.folder_hubs, set("folder_hubs"))),
        ruleGroup("Units and lectures",
          rule("Unit headings", "In a hub", pattern(profile.unit_heading, set("unit_heading"), live.unit)),
          toggleRule("No unit headings: use sub-folders as units", profile.unit_folders, set("unit_folders")),
          rule("Lecture headings", "Splits a note into lessons", pattern(profile.lecture_heading, set("lecture_heading"), live.lecture))),
        ruleGroup("Leave out",
          rule("Note types", "", chips(profile.hidden_types, set("hidden_types"), types, "Add a type")),
          rule("Headings", "Not material", chips(profile.ignore_sections, set("ignore_sections"), ["related", "references", "attachment", "formulas", "see also"], "Add a heading")),
          rule("Cut for the model", "This heading and after", chips(profile.strip_sections, set("strip_sections"), ["Attachment", "Related", "References"], "Add a heading")))));
    fold.open = rulesOpen;
    rulesEl.replaceChildren(fold);
    drawExamples();
  }

  function drawExamples() {
    if (!pv) return;
    const show = (el, list, none) => el.replaceChildren(...(list.length
      ? [h("span", { class: "muted small" }, "Matches"), ...list.slice(0, 3).map((t) => h("span", { class: "example", title: t }, t))]
      : [h("span", { class: "muted small" }, none)]));
    show(live.unit, pv.unit_examples, "No hub headings match yet.");
    show(live.lecture, pv.lecture_examples, "No note headings match yet.");
  }

  function drawBar() {
    const ready = phase === "ready" && profile && pv;
    if (!first) { finish.replaceChildren(); return; }
    finish.replaceChildren(...(ready ? [
      h("button", { class: "btn primary", onclick: save }, "Use this vault"),
      h("span", { class: "muted small" }, "Next, pick a narrator voice and a model.")] : []));
  }

  let saving = Promise.resolve();
  function persist() {
    saving = saving.then(() => api("/api/setup/save", { method: "POST", body: { profile } }))
      .then(async () => { dirty = false; await loadTree(); })
      .catch((e) => toast(`Couldn't save: ${e.message}`, 6000));
    return saving;
  }

  async function save(e) {
    e.target.disabled = true;
    try {
      await api("/api/setup/save", { method: "POST", body: { profile } });
      state.status = await api("/api/status"); renderStatus();
      await loadTree(); await loadLessons();
      dirty = false;
      toast("Vault set up. Now pick a narrator voice and a model.", 4200);
      location.hash = "#/settings";
    } catch (err) { toast(err.message); e.target.disabled = false; }
  }

  function drawAll() { drawVault(); drawInclude(); drawRules(); drawBar(); }

  // the first run is its own page; after that the vault is one of the settings pages
  setMain(first ? h("section", { class: "page setup-view" }, strip(["Setup"]),
    head("Set up your vault", "engram turns your Obsidian notes into lessons, organized the way you already organize them."), vaultEl, includeEl, rulesEl, finish)
    : h("section", { class: "page settings-view setup-view" }, strip([["Settings", "#/settings"], "Vault"]), head("Settings", "Changes save as you make them."),
      h("div", { class: "settings-layout" }, settingsNav("vault"), h("div", { class: "settings-pane" }, vaultEl, includeEl, rulesEl, finish))));
  drawAll();
  if (profile) {
    try { const r = await api("/api/setup/preview", { method: "POST", body: { profile } }); pv = fill(r.preview); profile = r.profile; phase = "ready"; }
    catch (e) { phase = "error"; trouble = e.message; }
  }
  drawAll();
}

// a vault's folder, readable: iCloud's Obsidian folder by name, the home folder as ~
function prettyPath(k) {
  return k.replace(/^\/Users\/[^/]+\/Library\/Mobile Documents\/iCloud~md~obsidian\/Documents/, "iCloud/Obsidian")
    .replace(/^\/Users\/[^/]+\/Library\/Mobile Documents\/com~apple~CloudDocs/, "iCloud Drive")
    .replace(/^\/Users\/[^/]+/, "~").split("/").filter(Boolean).join(" › ");
}

function stepHead(n, title, text) {
  return h("div", { class: "step-head" }, h("span", { class: "step-num", "aria-hidden": "true" }, n),
    h("div", {}, h("h3", {}, title), text ? h("p", { class: "muted small" }, text) : null));
}
function ruleGroup(title, ...rules) {
  return h("fieldset", { class: "rule-group" }, h("legend", {}, title), ...rules);
}
function rule(label, help, control) {
  return h("div", { class: "rule" }, h("div", { class: "rule-label" }, h("span", {}, label), help ? h("span", { class: "muted small" }, help) : null), control);
}
function toggleRule(label, on, onChange) {
  return h("label", { class: "rule rule-toggle" }, h("span", { "aria-hidden": "true" }),
    h("span", { class: "rule-check" }, h("input", { type: "checkbox", class: "toggle", checked: !!on, onchange: (e) => onChange(e.target.checked) }), h("span", {}, label)));
}

// An editable list of chips: remove with ×, add by typing (Enter or comma) or from the suggestions
// the vault offers.
function chips(values, onChange, suggestions = [], placeholder = "Add") {
  let list = [...(values || [])];
  const el = h("div", { class: "chips-edit" });
  const commit = () => { onChange([...list]); draw(); };
  function draw() {
    const input = h("input", { class: "chip-input", type: "text", placeholder, spellcheck: "false", "aria-label": placeholder,
      onkeydown: (e) => {
        const v = e.target.value.trim().replace(/,$/, "");
        if ((e.key === "Enter" || e.key === ",") && v) { e.preventDefault(); if (!list.includes(v)) { list.push(v); commit(); el.querySelector(".chip-input")?.focus(); } }
        else if (e.key === "Backspace" && !e.target.value && list.length) { list.pop(); commit(); el.querySelector(".chip-input")?.focus(); }
      } });
    const extra = suggestions.filter((s) => !list.includes(s)).slice(0, 8);
    el.replaceChildren(
      h("div", { class: "chips-box", onclick: (e) => { if (e.target === e.currentTarget) input.focus(); } },
        list.map((v, i) => h("span", { class: "chip-tag" }, v, h("button", { type: "button", "aria-label": `Remove ${v}`, onclick: () => { list.splice(i, 1); commit(); }, html: iconHtml("x") }))),
        input),
      ...(extra.length ? [h("div", { class: "chip-suggest" }, extra.map((s) => h("button", { type: "button", class: "chip-add", onclick: () => { list.push(s); commit(); } }, `+ ${s}`)))] : []));
  }
  draw();
  return el;
}

// A heading pattern as words: "Unit, Module, Week" then a number, and optionally numbered headings
// ("1. Limits"). A pattern that isn't of that shape is edited as a regular expression.
function parsePattern(src) {
  const plain = (w) => w.split("|").every((x) => /^[A-Za-z][A-Za-z ]*$/.test(x));
  let m = src.match(/^\^\(\?:\(\?:([^()]*)\)\\s\*\\d\+(?:\\b)?\|\\d\+\\\.\\s\)$/);
  if (m && plain(m[1])) return { words: m[1].split("|"), numbered: true };
  m = src.match(/^\^\(\?:([^()]*)\)\\s\*\\d\+(?:\\b)?$/);
  if (m && plain(m[1])) return { words: m[1].split("|"), numbered: false };
  if (src === "^\\d+\\.\\s") return { words: [], numbered: true };
  return null;
}
function buildPattern(words, numbered) {
  const w = words.join("|");
  if (w && numbered) return `^(?:(?:${w})\\s*\\d+\\b|\\d+\\.\\s)`;
  if (w) return `^(?:${w})\\s*\\d+\\b`;
  return numbered ? "^\\d+\\.\\s" : "^(?!)";
}
function pattern(src, onChange, examples) {
  const el = h("div", { class: "pattern" });
  let parsed = parsePattern(src), raw = src;
  function draw() {
    if (!parsed) {
      const input = h("input", { class: "input mono", type: "text", value: raw, spellcheck: "false", "aria-label": "Pattern (regular expression)",
        oninput: (e) => { raw = e.target.value; try { new RegExp(raw.replace(/\(\?i\)/g, "")); e.target.classList.remove("bad"); onChange(raw); } catch { e.target.classList.add("bad"); } } });
      el.replaceChildren(input, h("p", { class: "muted small" }, "A custom pattern (a regular expression matched at the start of the heading)."), examples);
      return;
    }
    el.replaceChildren(
      chips(parsed.words, (words) => { parsed.words = words; raw = buildPattern(parsed.words, parsed.numbered); onChange(raw); }, [], "Add a word"),
      h("label", { class: "rule-toggle small" }, h("input", { type: "checkbox", class: "toggle", checked: parsed.numbered,
        onchange: (e) => { parsed.numbered = e.target.checked; raw = buildPattern(parsed.words, parsed.numbered); onChange(raw); } }),
        h("span", {}, "Also count numbered headings like “1. Limits”")),
      examples,
      h("button", { type: "button", class: "linkish small", onclick: () => { parsed = null; draw(); } }, "Edit as a regular expression"));
  }
  draw();
  return el;
}

// ---------------------------------------------------------------- YouTube posts

const fmtSlot = (d) => new Date(d).toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
// "Sun at 10:00 AM", "Mon–Sat at 12:00 PM", "Tue, Thu at 9:00 AM and 5:00 PM"
function dayList(rule) {
  const names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const d = [...rule.days].sort();
  const run = d.length > 2 && d.every((x, i) => !i || x === d[i - 1] + 1);
  const days = d.length === 7 ? "daily" : run ? `${names[d[0]]}–${names[d[d.length - 1]]}` : d.map((x) => names[x]).join(", ");
  const times = rule.times.map((t) => { const [hh, mm] = t.split(":").map(Number); return new Date(2000, 0, 1, hh, mm).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" }); });
  return `${days} at ${times.length > 1 ? `${times.slice(0, -1).join(", ")} and ${times[times.length - 1]}` : times[0]}`;
}
const POST_STATES = { queued: "Waiting to upload", uploading: "Uploading", scheduled: "Scheduled", published: "Live", error: "Failed" };

// a list of posts on the YouTube queue: what it is, when it goes live, where it stands
function postList(posts, { onChange = () => {}, manage = false } = {}) {
  return h("ul", { class: "post-list" }, posts.map((p) => h("li", { class: `post st-${p.status}` },
    h("span", { class: "post-kind" }, p.kind === "video" ? "Video" : "Short"),
    h("div", { class: "post-main" },
      h("a", { class: "post-title", href: `#/lesson/${p.lesson_id}` }, p.title),
      p.error || p.note ? h("p", { class: "post-detail" }, p.error || p.note) : null),
    h("time", { class: "post-when", datetime: p.publish_at }, fmtSlot(p.publish_at)),
    h("span", { class: `post-state ${p.status}` }, POST_STATES[p.status] || p.status),
    h("span", { class: "post-actions" },
      p.video_id ? h("a", { href: `https://studio.youtube.com/video/${p.video_id}/edit`, target: "_blank", rel: "noopener" }, "Studio") : null,
      manage && p.status !== "uploading" && p.status !== "published" ? h("button", { class: "linkish", onclick: async () => {
        if (!await ask(p.video_id ? { title: "Delete this post?", body: `"${p.title}" is removed from YouTube and from the schedule.`, yes: "Delete it", danger: true }
          : { title: "Take this off the schedule?", body: `"${p.title}" won't be uploaded.`, yes: "Take it off" })) return;
        try { await api(`/api/youtube/posts/${p.id}`, { method: "DELETE" }); onChange(); } catch (e) { toast(e.message, 5000); }
      } }, p.video_id ? "Delete" : "Remove") : null))));
}

// ---------------------------------------------------------------- settings

// Everything engram reads from .env, editable here: voices and their keys, model backends, generation.
// Saved to .env; most changes apply at once, the rest (marked) when engram restarts.
const BACKEND_NAMES = { cli: "Claude Code", api: "Claude API", codex: "Codex", agy: "Antigravity", openai: "OpenAI-compatible server" };
const PLAY_ICON = '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path class="solid" d="M8 5.6v12.8a1 1 0 0 0 1.53.85l10.2-6.4a1 1 0 0 0 0-1.7L9.53 4.75A1 1 0 0 0 8 5.6z"/></svg>';

// Settings in four pages; a provider that isn't set up folds away with its status
const optionName = (f, o) => (f.key === "ENGRAM_TTS" ? { auto: "Automatic", ...VOICE_NAMES }[o] || o : f.key.startsWith("PHONON_VOICE") ? o[0].toUpperCase() + o.slice(1) : o);
const settingsNav = (now) => h("nav", { class: "settings-nav", "aria-label": "Settings pages" },
  [...SETTING_GROUPS.map((g) => [g.id, g.title, `#/settings/${g.id}`]), ["vault", "Vault", "#/setup"]].map(([id, title, href]) =>
    h("a", { href, class: id === now ? "active" : "", "aria-current": id === now ? "page" : null }, title)));
const SETTING_GROUPS = [
  { id: "voice", title: "Voice", sections: ["voice", "elevenlabs", "voicestudio", "local"] },
  { id: "models", title: "Models", sections: ["llm", "routes", "openai", "other-models"] },
  { id: "generation", title: "Generation", sections: ["generation"] },
  { id: "youtube", title: "YouTube", sections: ["youtube"] },
  { id: "calendar", title: "Calendar", sections: ["calendar"] },
  { id: "advanced", title: "Advanced", sections: ["server"] },
];

async function viewSettings(tab) {
  const left = leaving();
  // back from Google's sign-in: #/settings/youtube?yt=connected (or the reason it didn't work)
  const [tabName, query] = (tab || "").split("?");
  tab = tabName;
  const ytResult = new URLSearchParams(query || "").get("yt");
  if (ytResult) {
    history.replaceState(null, "", "#/settings/youtube");
    toast(ytResult === "connected" ? "Your YouTube channel is connected." : ytResult === "cancelled" || ytResult === "access_denied" ? "YouTube wasn't connected." : ytResult, 6000);
  }
  let info;
  try { info = await api("/api/settings"); } catch (e) { return left() ? undefined : setMain(problem("Settings didn't load", e.message, () => viewSettings(tab))); }
  if (left()) return;
  let yt = tab === "youtube" ? await api("/api/youtube").catch(() => null) : null;
  if (left()) return;
  const here = location.hash;
  let elVoices = null; // the ElevenLabs account's voices, once loaded
  let elState = "idle", elError = ""; // idle · loading · ready · error
  const panels = new Map(); // section id -> its panel, redrawn alone after a save
  const overriding = new Set(); // generation limits switched on here but not given a value yet
  function redraw(key, saved) {
    const sec = info.sections.find((x) => x.fields.some((y) => y.key === key));
    const fresh = section(sec, saved);
    panels.get(sec.id).replaceWith(fresh); panels.set(sec.id, fresh);
    return fresh;
  }

  // Each field saves on its own when it changes (a typed value once you leave it or press Enter);
  // only the section it's in redraws, with the field marked saved.
  async function set(f, value) {
    if (f.kind !== "secret" && value === (f.value || "")) return;
    const before = state.status.tts_default;
    const focus = document.activeElement?.id;
    try {
      const r = await api("/api/settings", { method: "POST", body: { values: { [f.key]: value } } });
      info = r;
      state.status = await api("/api/status");
      // a new key or a new default provider: switch the narrator to it, else the browser's old pick sticks
      if (state.status.tts_default !== before || !state.status.tts.includes(narrator.provider)) {
        narrator.provider = state.status.tts_default; safeSet("voice.provider", narrator.provider);
        document.dispatchEvent(new CustomEvent("narratorchange"));
      }
      renderStatus();
      if (r.restart?.length) toast(`Saved. Restart engram to apply ${r.restart.join(", ")}.`, 6000);
      if (location.hash !== here) return;
      if (!value) overriding.delete(f.key);
      redraw(f.key, f.key);
      if (f.key.startsWith("YOUTUBE_")) ytReload();
      if (f.key === "ELEVENLABS_API_KEY") { if (value) loadVoices(); else { elVoices = null; elState = "idle"; redraw(f.key, f.key); } }
      if (focus) document.getElementById(focus)?.focus();
    } catch (err) {
      toast(err.message, 6000);
      document.getElementById(`set-${f.key}`)?.classList.add("bad");
    }
  }

  // the account's voices, fetched as soon as there's a key (and again when a new one is saved), so
  // the voice fields are menus rather than places to paste an id
  async function loadVoices() {
    elState = "loading"; elError = "";
    if (panels.has("elevenlabs")) redraw("ELEVENLABS_API_KEY");
    try {
      elVoices = (await api("/api/settings/elevenlabs/voices", { method: "POST", body: {} })).voices;
      elState = "ready";
    } catch (err) { elVoices = null; elState = "error"; elError = err.message; }
    if (location.hash === here && panels.has("elevenlabs")) redraw("ELEVENLABS_API_KEY");
  }
  const elKeySet = () => info.sections.find((x) => x.id === "elevenlabs")?.fields.find((f) => f.key === "ELEVENLABS_API_KEY")?.set;

  let preview = null;
  function play(url, btn) {
    if (preview) { preview.pause(); preview = null; }
    if (!url) return;
    preview = new Audio(url); preview.play().catch(() => toast("Couldn't play that sample"));
    btn?.blur();
  }

  function control(f) {
    const locked = f.source === "shell";
    const current = f.value;
    const id = `set-${f.key}`;
    if (f.kind === "secret") {
      const input = h("input", { id, class: "input mono", type: "password", autocomplete: "off", spellcheck: "false", disabled: locked,
        placeholder: f.set ? `Saved, ending ${f.hint.replace("…", "")}. Paste a new one to replace it` : f.placeholder || "Not set",
        onchange: (e) => { if (e.target.value.trim()) set(f, e.target.value.trim()); } });
      return h("div", { class: "row gap tight" }, input, f.set && !locked
        ? h("button", { class: "btn ghost small", title: "Remove this key", onclick: () => set(f, "") }, "Remove") : null);
    }
    if (f.kind === "select") {
      return h("select", { id, class: "input", disabled: locked, onchange: (e) => set(f, e.target.value === f.default ? "" : e.target.value) },
        f.options.map((o) => h("option", { value: o, selected: o === (current || f.default) }, optionName(f, o) + (o === f.default ? " (default)" : ""))));
    }
    if (f.kind === "bool") {
      const on = (current || f.default) === "true";
      // saved only when it differs from the default, so an on-by-default switch can be turned off
      return h("input", { id, type: "checkbox", class: "toggle", checked: on, disabled: locked,
        onchange: (e) => set(f, String(e.target.checked) === f.default ? "" : String(e.target.checked)) });
    }
    if (f.kind === "elevenlabs-voice") {
      // a key that can't list voices (no Voices permission): the id can still be pasted
      if (elState === "error") return h("input", { id, class: "input mono", type: "text", spellcheck: "false", disabled: locked,
        placeholder: `Voice ID (default ${f.default})`, value: current, onchange: (e) => set(f, e.target.value.trim()) });
      if (!elVoices) return h("select", { id, class: "input", disabled: true, "aria-label": f.label },
        h("option", {}, elState === "loading" ? "Loading your voices…" : "Add your API key first"));
      const chosen = current || f.default;
      const pick = h("select", { id, class: "input", disabled: locked, "aria-label": f.label, onchange: (e) => {
        set(f, e.target.value === f.default ? "" : e.target.value);
        play(elVoices.find((v) => v.id === e.target.value)?.preview);
      } },
        elVoices.some((v) => v.id === chosen) ? null : h("option", { value: chosen, selected: true }, chosen),
        ["cloned", "generated", "professional", "premade"].concat([...new Set(elVoices.map((v) => v.category))])
          .filter((c, i, a) => a.indexOf(c) === i && elVoices.some((v) => v.category === c))
          .map((c) => h("optgroup", { label: c === "premade" ? "ElevenLabs voices" : c[0].toUpperCase() + c.slice(1) },
            elVoices.filter((v) => v.category === c).map((v) => h("option", { value: v.id, selected: v.id === chosen },
              [v.name, v.labels.accent, v.labels.description || v.labels.descriptive].filter(Boolean).join(" · "))))));
      const hear = h("button", { class: "icon-btn", title: "Hear a sample", "aria-label": "Hear a sample", html: PLAY_ICON,
        onclick: (e) => play(elVoices.find((v) => v.id === pick.value)?.preview, e.currentTarget) });
      return h("div", { class: "row gap tight" }, pick, hear);
    }
    if (f.kind === "backend") return backendChain(f, id, locked);
    const input = (value) => h("input", { id, class: "input", type: "text",
      inputmode: f.kind === "int" ? "numeric" : f.kind === "number" ? "decimal" : null, spellcheck: "false", disabled: locked,
      placeholder: f.placeholder || f.default, value, onchange: (e) => set(f, e.target.value.trim()),
      onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); } });
    if (f.builtin) {
      // a limit that's off until switched on: off, engram uses its own value (said beside the switch)
      const on = !!f.value || overriding.has(f.key);
      const sw = h("label", { class: "override" },
        h("input", { type: "checkbox", checked: on, disabled: locked, "aria-label": `Set my own ${f.label.toLowerCase()}`, onchange: (e) => {
          if (e.target.checked) { overriding.add(f.key); redraw(f.key); document.getElementById(id)?.focus(); }
          else { overriding.delete(f.key); f.value ? set(f, "") : redraw(f.key); }
        } }),
        h("span", {}, on ? "My own value" : h("span", {}, "engram's own: ", h("strong", {}, f.builtin))));
      return on ? h("div", { class: "override-on" }, sw, input(current || f.default)) : sw;
    }
    return input(current);
  }

  // the model backend (or a step's): a menu of the backends set up here, and after one is picked, a
  // "then" menu for the one that takes over when it hits its usage limit
  function backendChain(f, id, locked) {
    const avail = info.available.llm;
    const chain = (f.value || "").split(",").map((x) => x.trim()).filter((x) => x && x !== "auto");
    const select = (i) => {
      const before = chain.slice(0, i);
      const opts = Object.keys(BACKEND_NAMES).filter((b) => (avail[b] || chain[i] === b) && !before.includes(b));
      const none = i ? "No fallback" : f.key === "ENGRAM_LLM" ? "Auto" : f.placeholder;
      return h("select", { id: i ? `${id}-${i}` : id, class: "input", disabled: locked, "aria-label": i ? `${f.label}: fallback ${i}` : f.label,
        onchange: (e) => {
          const b = e.target.value;
          set(f, (b ? [...before, b, ...chain.slice(i + 1).filter((x) => x !== b)] : before).join(","));
        } },
        h("option", { value: "", selected: !chain[i] }, none),
        opts.map((b) => h("option", { value: b, selected: chain[i] === b }, BACKEND_NAMES[b] + (avail[b] ? "" : " (not set up)"))));
    };
    const parts = [select(0)];
    for (let i = 1; i <= chain.length && i < 4; i++) {
      const left = Object.keys(BACKEND_NAMES).filter((b) => avail[b] && !chain.slice(0, i).includes(b));
      if (i === chain.length && !left.length) break;
      parts.push(h("span", { class: "chain-then muted small" }, "then"), select(i));
    }
    return h("div", { class: "backend-chain" }, parts);
  }

  function field(f, saved) {
    return h("div", { class: "set-row" },
      h("div", { class: "set-label" },
        h("label", { for: `set-${f.key}` }, f.label,
          f.restart ? h("span", { class: "setting-tag" }, "restart") : null,
          f.source === "shell" ? h("span", { class: "setting-tag" }, "set in shell") : null,
          saved === f.key ? h("span", { class: "setting-saved", role: "status" }, "Saved") : null),
        f.help ? h("p", {}, f.help) : null),
      h("div", { class: "set-control" }, control(f)));
  }

  // what a section reports about itself: a line under the voice and model choices, and for a
  // provider, whether it's set up (it folds away when it isn't)
  function extras(s) {
    const a = info.available;
    const names = (list) => list.join(", ");
    if (s.id === "voice") return h("p", { class: "set-note" }, "Ready on this computer: ", h("strong", {}, names(a.tts.map((p) => VOICE_NAMES[p]?.split(" (")[0] || p))));
    if (s.id === "llm") return h("p", { class: "set-note" }, "Set up here: ", h("strong", {}, names(Object.keys(BACKEND_NAMES).filter((b) => a.llm[b]).map((b) => BACKEND_NAMES[b])) || "none"));
    if (s.id === "youtube") return ytConnection();
    if (s.id === "calendar") {
      const c = info.calendar, n = c.blocks;
      const found = n ? `${n} study block${n === 1 ? "" : "s"} found` : "No study blocks on it yet";
      return h("p", { class: "set-note" }, h("span", { class: `dot ${c.calendar_error ? "bad" : c.calendar ? "ok" : ""}` }),
        c.calendar_error ? `${c.calendar_error}${n ? " Using the times from the last read." : ""}` : c.calendar ? `Linked · ${found}` : "Not linked, so sessions don't follow your calendar");
    }
    if (s.id === "elevenlabs") {
      if (elState === "ready") return h("p", { class: "set-note" }, h("span", { class: "dot ok" }), `Connected · ${elVoices.length} voices on your account`);
      if (elState === "loading") return h("p", { class: "set-note" }, "Checking your key…");
      if (elState === "error") return h("p", { class: "set-note" }, h("span", { class: "dot bad" }), elError,
        h("button", { class: "linkish", onclick: () => loadVoices() }, "Try again"));
      return null;
    }
    return null;
  }
  function status(s) {
    const a = info.available;
    const keySet = s.fields.find((f) => f.kind === "secret")?.set;
    if (s.id === "elevenlabs") return keySet ? ["ok", a.tts.includes("elevenlabs") && elState !== "error" ? "Connected" : "Key saved"] : ["off", "Not set up"];
    if (s.id === "voicestudio") return a.tts.includes("voicestudio") ? ["ok", "Running"] : ["off", "Not running"];
    if (s.id === "local") { const on = ["phonon", "qwen", "kokoro", "say"].filter((p) => a.tts.includes(p)); return on.length ? ["ok", on.map((p) => VOICE_NAMES[p].split(" (")[0].replace(/ voice$/, "")).join(", ")] : ["off", "None installed"]; }
    if (s.id === "openai") return a.llm.openai ? ["ok", "Set up"] : ["off", "Not set up"];
    if (s.id === "youtube") return null;
    if (s.id === "other-models") { const on = ["codex", "agy"].filter((b) => a.llm[b]); return on.length ? ["ok", on.map((b) => BACKEND_NAMES[b]).join(", ")] : ["off", "Not installed"]; }
    return null;
  }
  const opened = new Set(); // provider sections opened (or set up) on this visit

  function section(s, saved) {
    const st = status(s);
    const head = h("div", { class: "set-head" },
      h("h2", {}, s.title),
      st ? h("span", { class: `set-status ${st[0]}` }, st[1]) : null,
      s.link ? h("a", { class: "set-link", href: s.link, target: "_blank", rel: "noopener" }, s.id === "elevenlabs" ? "Get an API key" : s.id === "calendar" ? "Google Calendar settings" : s.id === "youtube" ? "Google Cloud console" : "Website") : null);
    const body = [s.intro ? h("p", { class: "set-intro" }, s.intro) : null, extras(s), h("div", { class: "set-rows" }, s.fields.map((f) => field(f, saved)))];
    if (!st) return h("section", { class: "set-section", id: `sec-${s.id}` }, head, ...body);
    if (st[0] === "ok") opened.add(s.id);
    const d = h("details", { class: "set-section fold", id: `sec-${s.id}`, ontoggle: (e) => { e.target.open ? opened.add(s.id) : opened.delete(s.id); } },
      h("summary", {}, head, h("span", { class: "fold-chevron", "aria-hidden": "true" })), ...body);
    d.open = opened.has(s.id) || saved && s.fields.some((f) => f.key === saved);
    return d;
  }

  // ---- YouTube: the channel, the weekly schedule, and the posts on the queue
  async function ytReload() {
    yt = await api("/api/youtube").catch(() => yt);
    if (location.hash.startsWith("#/settings/youtube")) draw();
  }
  function ytConnection() {
    if (!yt) return null;
    if (!yt.configured) return h("p", { class: "set-note" }, "Add the client ID and secret, then connect your channel here. In the OAuth client, ",
      h("code", {}, yt.redirect_uri), " is where Google sends you back.");
    if (!yt.connected) return h("div", { class: "yt-connect" },
      h("p", { class: "set-note" }, h("span", { class: "dot bad" }), "No channel connected"),
      h("a", { class: "btn primary small", href: "/api/youtube/connect" }, "Connect a YouTube channel"));
    return h("div", { class: "yt-connect" },
      h("p", { class: "set-note" }, h("span", { class: "dot ok" }), "Connected to ", h("strong", {}, yt.channel || "your channel")),
      h("button", { class: "btn ghost small", onclick: async () => {
        if (!await ask({ title: "Disconnect this channel?", body: "Posts already on YouTube stay scheduled. Waiting uploads wait until you connect again.", yes: "Disconnect" })) return;
        await api("/api/youtube/disconnect", { method: "POST" }).catch((e) => toast(e.message));
        ytReload();
      } }, "Disconnect"));
  }

  function ytSchedule() {
    const sched = structuredClone(yt.schedule);
    const note = h("span", { role: "status" }); // "Saved", fading, after each change
    async function save() {
      try { yt.schedule = await api("/api/youtube/schedule", { method: "PUT", body: sched }); note.replaceChildren(h("span", { class: "setting-saved" }, "Saved")); next.replaceChildren(...nextSlots()); }
      catch (e) { toast(e.message, 5000); note.replaceChildren(); }
    }
    const next = h("div", { class: "yt-next" });
    function nextSlots() {
      // the next few slots of each kind, worked out here the way the server does (local time)
      const out = [];
      for (const kind of ["video", "short"]) {
        const r = sched[kind]; const got = []; const d = new Date(); d.setHours(0, 0, 0, 0);
        const soon = Date.now() + 30 * 60e3;
        for (let i = 0; i < 60 && got.length < 3 && r.days.length && r.times.length; i++, d.setDate(d.getDate() + 1)) {
          const wd = (d.getDay() + 6) % 7; // Monday = 0, as the server counts
          if (!r.days.includes(wd)) continue;
          for (const t of r.times) { const [hh, mm] = t.split(":").map(Number); const at = new Date(d); at.setHours(hh, mm); if (at > soon && got.length < 3) got.push(at); }
        }
        out.push(h("p", {}, h("strong", {}, kind === "video" ? "Next video slots" : "Next short slots"), " ", got.map(fmtSlot).join(" · ") || "none"));
      }
      return out;
    }
    next.replaceChildren(...nextSlots());
    function kindRow(kind, label, help) {
      const r = sched[kind];
      const days = h("div", { class: "day-picks", role: "group", "aria-label": `${label}: days` },
        ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d, i) => h("button", { type: "button", class: "day-pick",
          "aria-pressed": String(r.days.includes(i)), onclick: (e) => {
            if (r.days.length === 1 && r.days[0] === i) return toast("Keep at least one day.");
            r.days = r.days.includes(i) ? r.days.filter((x) => x !== i) : [...r.days, i].sort();
            e.currentTarget.setAttribute("aria-pressed", String(r.days.includes(i)));
            save();
          } }, d)));
      const times = h("div", { class: "time-picks" });
      function paintTimes() {
        times.replaceChildren(...r.times.map((t, i) => h("span", { class: "time-pick" },
          h("input", { type: "time", class: "input", value: t, "aria-label": `${label}: time ${i + 1}`, onchange: (e) => {
            if (!e.target.value) return; r.times[i] = e.target.value; r.times = [...new Set(r.times)].sort(); paintTimes(); save();
          } }),
          r.times.length > 1 ? h("button", { type: "button", class: "btn ghost small", "aria-label": `Remove ${t}`, onclick: () => {
            r.times.splice(i, 1); paintTimes(); save();
          } }, "Remove") : null)),
          h("button", { type: "button", class: "btn ghost small", onclick: () => {
            const last = r.times[r.times.length - 1] || "12:00";
            const hh = (Number(last.slice(0, 2)) + 4) % 24;
            r.times = [...new Set([...r.times, `${String(hh).padStart(2, "0")}:${last.slice(3)}`])].sort(); paintTimes(); save();
          } }, "Add a time"));
      }
      paintTimes();
      return h("div", { class: "set-row" },
        h("div", { class: "set-label" }, h("label", {}, label), h("p", {}, help)),
        h("div", { class: "set-control yt-rule" }, days, times));
    }
    const privacy = h("select", { class: "input", id: "yt-privacy", onchange: (e) => { sched.privacy = e.target.value; save(); } },
      h("option", { value: "public", selected: sched.privacy === "public" }, "Public at its time (default)"),
      h("option", { value: "unlisted", selected: sched.privacy === "unlisted" }, "Unlisted as soon as it uploads"));
    return h("section", { class: "set-section" },
      h("div", { class: "set-head" }, h("h2", {}, "Posting schedule"), note),
      h("p", { class: "set-intro" }, "Each upload takes the next free slot of its kind. A video's shorts always come after the video, so the link in each short works on day one. Times are this computer's time zone. Every upload is marked as made with AI, which YouTube asks for when a narrator's voice is generated."),
      h("div", { class: "set-rows" },
        kindRow("video", "Videos", "Days and times a full lesson goes live."),
        kindRow("short", "Shorts", "One time is one short that day."),
        h("div", { class: "set-row" },
          h("div", { class: "set-label" }, h("label", { for: "yt-privacy" }, "When a post goes live"),
            h("p", {}, "Uploads stay private until their slot, then YouTube makes them public. Unlisted skips the schedule.")),
          h("div", { class: "set-control" }, privacy))),
      next);
  }

  function ytQueue() {
    const posts = [...yt.queue].sort((a, b) => a.publish_at.localeCompare(b.publish_at));
    const live = posts.filter((p) => p.status !== "published");
    const done = posts.filter((p) => p.status === "published").slice(-5).reverse();
    const waiting = posts.some((p) => p.status === "queued" || (p.status === "error" && !p.video_id));
    return h("section", { class: "set-section" },
      h("div", { class: "set-head" }, h("h2", {}, "Upcoming posts"),
        waiting && yt.connected ? h("button", { class: "btn ghost small set-link", onclick: async (e) => {
          e.currentTarget.disabled = true;
          await api("/api/youtube/retry", { method: "POST" }).catch((err) => toast(err.message));
          toast("Uploading what's waiting.");
          setTimeout(ytReload, 4000);
        } }, "Upload waiting posts now") : null),
      live.length ? postList(live, { onChange: ytReload, manage: true })
        : h("p", { class: "set-intro" }, "Nothing scheduled. Open a YouTube video and press Upload to YouTube."),
      done.length ? [h("h3", { class: "yt-sub" }, "Recently live"), postList(done, { onChange: ytReload })] : null);
  }

  function draw() {
    panels.clear();
    const group = SETTING_GROUPS.find((g) => g.id === tab) || SETTING_GROUPS[0];
    const list = group.sections.map((id) => info.sections.find((x) => x.id === id)).filter(Boolean)
      .map((s) => { const el = section(s); panels.set(s.id, el); return el; });
    setMain(h("section", { class: "page settings-view" },
      strip(["Settings", group.title]),
      head("Settings", "Changes save as you make them."),
      h("div", { class: "settings-layout" },
        settingsNav(group.id),
        h("div", { class: "settings-pane" }, list,
          group.id === "youtube" && yt ? [ytSchedule(), ytQueue()] : null,
          group.id === "advanced" ? h("p", { class: "set-note env-file" }, "Saved to ", h("code", {}, info.env_file)) : null))));
  }
  draw();
  if (panels.has("elevenlabs") && elKeySet()) loadVoices();
  cleanup = () => { if (preview) preview.pause(); };
}

// ---------------------------------------------------------------- routing

// Every page fetches before it draws. One that loads slowly must not draw over the page opened since:
// it takes `const left = leaving()` when it starts, and stops if left() once its answer is in.
let visit = 0;
const leaving = () => { const v = visit; return () => v !== visit; };
function route() {
  visit++;
  cleanup(); cleanup = () => {};
  narrator.stop();
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  markActive();
  if (parts[0] === "note" && parts[1]) return viewNote(parts.slice(1).join("/"));
  if (parts[0] === "lesson" && parts[1]) return viewLesson(parts[1], parts[2] || "", parts[3] === "in" ? { planId: parts[4], sid: parts[5] } : null);
  if (parts[0] === "review") return viewReview();
  if (parts[0] === "settings") return viewSettings(parts[1]);
  if (parts[0] === "setup" || state.status?.setup) return viewSetup();
  if (parts[0] === "plan" && parts[1]) return viewPlan(parts[1]);
  if (parts[0] === "learn") return viewLearn(parts[1] === "new" ? "" : parts[1], parts[1] === "new" ? parts.slice(2).join("/") : "");
  if (parts[0] === "unit" && parts[1]) return viewUnit(parts[1], Number(parts[2]) - 1);
  if (parts[0] === "session" && parts[1] && parts[2]) return viewSession(parts[1], parts[2]);
  if (parts[0] === "exam" && parts[1]) return viewExam(parts[1], parts[2]);
  return viewHome();
}

async function viewLearn(id, topic) {
  const here = location.hash;
  const stop = await learnView({ state, setMain, strip, head, toast, ask, lost, route, watchJobs, paintJob, loadTree, hubHref }, id, topic);
  if (!stop) return;
  if (location.hash === here) { const before = cleanup; cleanup = () => { before(); stop(); }; } else stop();
}

// ---------------------------------------------------------------- page furniture

// The strip across the top of every page: where this is (each crumb but the last a link), the page's
// title once its heading has scrolled away, and the page's own actions, always in reach.
function strip(crumbs, actions = [], title = "") {
  const list = crumbs.filter(Boolean).map((c) => (Array.isArray(c) ? c : [c]));
  return h("div", { class: "strip" },
    h("div", { class: "strip-where" },
      h("nav", { class: "crumbs", "aria-label": "Where you are" }, h("ol", {},
        h("li", {}, h("a", { href: "#/" }, "Home")),
        list.map(([label, href]) => h("li", {}, href ? h("a", { href, title: label }, label) : h("span", { title: label, "aria-current": "page" }, label))))),
      title ? h("span", { class: "strip-title", "aria-hidden": "true" }, title) : null),
    h("div", { class: "strip-actions" }, actions));
}

function head(title, text = "", { figure = null, extra = null } = {}) {
  return h("header", { class: `head${figure ? " with-figure" : ""}` }, figure,
    h("div", { class: "head-text" }, h("h1", {}, title), text ? h("p", { class: "lede" }, text) : null, extra));
}

// A few numbers as one line of plain words, the numbers in ink.
function facts(...items) {
  return h("p", { class: "facts" }, items.filter(Boolean).map(([big, label, warn]) => h("span", { class: warn ? "warn" : "" }, h("strong", {}, big), ` ${label}`)));
}

// Actions used rarely, folded behind one button.
// the course a lesson opened by itself belongs to, and the way to the note it came from
const courseCrumb = (l) => { const hub = hubOfNote(l.source_note || ""); return hub ? [hub, hubHref(hub)] : null; };
const sourceNote = (l) => (l.source_note ? h("button", { class: "btn small", type: "button", title: l.source_note, onclick: () => openInObsidian(l.source_note) }, "Open its note") : null);

function moreMenu(...items) {
  const kids = items.flat().filter(Boolean);
  if (!kids.length) return null;
  const menu = h("details", { class: "export-menu more-menu", onkeydown: (e) => { if (e.key === "Escape") { menu.open = false; menu.firstElementChild.focus(); } } },
    h("summary", { class: "icon-btn", title: "More", "aria-label": "More" , html: iconHtml("ellipsis") }), h("div", { onclick: (e) => { if (e.target.closest("button")) menu.open = false; } }, kids));
  return menu;
}

// A new page starts at the top; the same page redrawing itself (a live progress refresh) keeps the
// reader where they scrolled.
// It arrives (its pieces settling, a figure carried over from the page before) only when it's new;
// a live refresh or a theme change redraws it in place.
let shownHash = null, opened = false, leaveHead = () => {};
function setMain(...kids) {
  const same = shownHash === location.hash, y = main.scrollTop;
  leaveHead();
  main.replaceChildren(...kids.flat().filter(Boolean));
  main.scrollTop = same ? y : 0;
  shownHash = location.hash;
  document.title = `${main.querySelector("h1")?.textContent || "engram"} · engram`.replace(/^engram · /, "");
  leaveHead = watchHead(main, main);
  if (same) return;
  const page = main.firstElementChild;
  const carried = landTrace(main), slow = opened ? {} : { y: 10, step: 40, duration: 440 }; // the visit's first page takes its time
  opened = true;
  if (page?.classList.contains("page")) settle([...page.children].filter((el) => !el.matches(".strip, [data-still]") && !(carried && el.matches(".head"))), slow);
  if (carried) settle(main.querySelectorAll(".head-text"));
  reveal(main, main);
}

// ---------------------------------------------------------------- home

function viewHome() {
  cleanup = homeView({ state, main, setMain, safeGet, safeSet, sessionRow, byCourse, unitName, planHref, hubHref, hubOfNote, openInObsidian,
    courseName: (hub) => courseName(state.tree.find((g) => g.hub === hub) || { hub }), browse: () => { openDrawer(); document.getElementById("search")?.focus(); } }) || (() => {});
}

// ---------------------------------------------------------------- note → lesson

// `#/note/HUB` is a course's page. Any other note goes to what it became: its lesson, else the unit that
// lists it, else its course (or home) with the choice of what to make from it.
async function viewNote(name) {
  const here = location.hash, at = () => location.hash === here;
  if (shownHash !== here) setMain(loadingView("Opening"));
  const read = (n) => api(`/api/vault/note?name=${encodeURIComponent(n)}`);
  let note;
  try { note = await read(name); }
  catch (e) { return at() ? lost("That didn't open", e, () => viewNote(name)) : undefined; }
  if (!at()) return;
  shownHash = null; // the loading line was this page too: let the course itself arrive
  if (note.units?.length) return viewCourse(name, note);
  if (note.units) return setMain(h("section", { class: "page course-view" },
    strip([name, "Course"], h("a", { class: "btn small in-obsidian", href: note.obsidian_url, "aria-label": "Open in Obsidian", title: "Open in Obsidian" }, h("span", {}, "Open in Obsidian"), icon("external-link")), name),
    head(name, "This course doesn't list any units yet. Add headings like \"### Unit 1\" to its note, with lecture notes linked under them."), restOfCourse(name, [], [])));

  const made = state.lessons.filter((l) => l.source_note === name && !l.short_of && !l.youtube);
  if (made.length === 1) return location.replace(`#/lesson/${made[0].id}`);
  const hub = hubOfNote(name), units = hub ? (await read(hub).catch(() => null))?.units || [] : [];
  if (!at()) return;
  const ui = units.findIndex((u) => u.lessons.some((l) => l.note === name));
  if (ui >= 0) return location.replace(units[ui].flat ? hubHref(hub) : `#/unit/${encodeURIComponent(hub)}/${ui + 1}`);
  location.replace(hub ? hubHref(hub) : "#/");
  makeFrom(name, note);
}

// What to make from a note no unit lists: all of it, one section, or (when it holds lectures, as ## L1,
// ## L2 …) a unit of a lesson each.
async function makeFrom(name, note = null) {
  try { note ||= await api(`/api/vault/note?name=${encodeURIComponent(name)}`); } catch (e) { return toast(e.message); }
  const UNIT = "\u0000unit", n = note.lectures.length, back = document.activeElement;
  let section = "";
  const made = state.lessons.filter((l) => l.source_note === name && !l.short_of);
  const focus = h("input", { type: "text", placeholder: "Optional, e.g. \"sift-up with duplicates\"", class: "input" });
  const make = makeSelect(() => label()), narr = narratorSelect(), wrong = h("p", { class: "make-wrong", role: "alert" });
  const label = () => { go.textContent = section === UNIT ? "Make unit" : make.value === "youtube" ? "Make video" : "Make lesson"; };
  const option = (value, title, sub, checked, level = 2) => h("label", { class: `section-opt lvl${level}` },
    h("input", { type: "radio", name: "section", value, checked, onchange: () => { section = value; label(); } }), h("span", {}, rich(title)), h("span", { class: "muted small" }, sub));
  const go = h("button", { class: "btn primary", type: "button", onclick: async () => {
    go.disabled = true; wrong.textContent = "";
    const body = { note: name, focus: focus.value, narrator: narr?.value || "" };
    try {
      if (section === UNIT) {
        const { plan } = await api("/api/units", { method: "POST", body: { ...body, make: make.value, video: make.value !== "questions", generate: false } });
        await loadPlans(); watchJobs();
        location.hash = `#/plan/${plan}`;
      } else {
        const { job } = make.value === "youtube" ? await api("/api/youtube", { method: "POST", body: { ...body, section } })
          : await api("/api/lessons", { method: "POST", body: { ...body, section, video: make.value !== "questions" } });
        jobSeen.set(job, "running"); watchJobs();
        toast("Making it now, usually 5 to 15 minutes. The sidebar shows its progress.");
      }
      box.close();
    } catch (e) { wrong.textContent = e.message; go.disabled = false; }
  } });
  label();
  const box = h("dialog", { class: "ask make-from", "aria-labelledby": "make-title" }, h("h2", { id: "make-title" }, brief(name, hubOfNote(name))),
    made.length ? h("p", {}, "Already made: ", made.flatMap((l, i) => [i ? ", " : "", h("a", { href: `#/lesson/${l.id}` }, l.title)])) : null,
    h("div", { class: "sections", role: "radiogroup", "aria-label": "What the lesson covers" }, option("", n ? "One lesson on the whole note" : "The whole note", "", true),
      n ? option(UNIT, "Split it into a unit", `${n} lessons and a unit test`, false) : null, note.sections.map((x) => option(x.title, x.title, `${x.lines} lines`, false, x.level))),
    h("div", { class: "make-how" }, h("label", { class: "field" }, h("span", {}, "Make"), make), narr ? h("label", { class: "field" }, h("span", {}, "Narration"), narr) : null, h("label", { class: "field" }, h("span", {}, "Focus on"), focus)),
    wrong, h("div", { class: "ask-actions" }, h("a", { class: "make-open small", href: note.obsidian_url }, "Open in Obsidian"), h("button", { class: "btn", type: "button", onclick: () => box.close() }, "Cancel"), go));
  const gone = () => box.close(), listen = () => window.addEventListener("hashchange", gone);
  box.addEventListener("click", (e) => { if (e.target === box) box.close(); });
  box.addEventListener("close", () => { window.removeEventListener("hashchange", gone); box.remove(); back?.isConnected && back.focus({ preventScroll: true }); });
  document.body.append(box);
  box.showModal();
  box.querySelector("input:checked").focus(); // the choices, not the list they scroll in
  setTimeout(listen, 60); // not the hop from the note's own link to the page under this
}

// The VoiceStudio voice to render a new lesson's narration in (narration.py renders every line once
// in the background; VoiceStudio is far too slow to speak live). Null when VoiceStudio isn't running.
function narratorSelect() {
  const list = state.status.voice_options?.voicestudio;
  // only while VoiceStudio is the voice: the others speak live and need nothing rendered
  if (!list?.length || narrator.provider !== "voicestudio") return null;
  const saved = safeGet("narrator.render");
  const sel = h("select", { class: "make-what narrator-pick", "aria-label": "Narrator to render", title: "VoiceStudio voices are rendered once when the lesson is made, then play instantly. Kokoro and the browser voice need no rendering.",
    onchange: () => safeSet("narrator.render", sel.value) },
    h("option", { value: "" }, "No VoiceStudio narration"),
    [...new Set(list.map((v) => v.group))].map((g) => h("optgroup", { label: g },
      list.filter((v) => v.group === g).map((v) => h("option", { value: v.id }, `Render: ${v.name}`)))));
  sel.value = saved !== null && (saved === "" || list.some((v) => v.id === saved)) ? saved
    : list.some((v) => v.id === narrator.voices.voicestudio) && narrator.provider === "voicestudio" ? narrator.voices.voicestudio
    : list.some((v) => v.id === state.status.voices?.voicestudio?.male) ? state.status.voices.voicestudio.male : "";
  return sel;
}

// "Include the video": off makes the guided problems and practice only (minutes instead of most
// of the time and cost); the video can be made later from the lesson's page
function makeSelect(onchange = () => {}) {
  const sel = h("select", { class: "make-what", "aria-label": "What to make", onchange: () => { safeSet("makeWhat", sel.value); onchange(); } },
    h("option", { value: "full" }, "Lesson with video"),
    h("option", { value: "questions" }, "Lesson, questions only"),
    h("option", { value: "youtube" }, "YouTube video only"));
  sel.value = ["full", "questions", "youtube"].includes(safeGet("makeWhat")) ? safeGet("makeWhat") : "full";
  return sel;
}


// ---------------------------------------------------------------- lesson shell

document.addEventListener("pointerdown", (event) => {
  for (const menu of document.querySelectorAll("details.export-menu[open]")) {
    if (!menu.contains(event.target)) menu.open = false;
  }
});

// Older running servers already expose the lesson, plan, and exam readers.
async function readUnitForExport(base) {
  const saved = await api(base);
  const { id, title, course, kind, exam, context, videos, created } = saved;
  const lessons = saved.lessons.map(({ key, note, section, focus, lesson_id }) =>
    ({ key, note, section, focus, lesson_id, status: lesson_id ? "ready" : "pending", error: "" }));
  const sessions = saved.sessions.map(({ id, phase, title, start, minutes, lessons, exam_id }) =>
    ({ id, phase, title, start, minutes, lessons, exam_id, calendar_uid: "" }));
  const plan = { id, title, course, kind, exam, context, videos, created, lessons, sessions };
  const lessonIds = [...new Set(lessons.map((entry) => entry.lesson_id).filter(Boolean))];
  const examIds = [...new Set(sessions.map((session) => session.exam_id).filter(Boolean))];
  return { format: "engram-unit-v1", plan,
    lessons: await Promise.all(lessonIds.map((key) => api(`/api/lessons/${encodeURIComponent(key)}`))),
    exams: await Promise.all(examIds.map((key) => api(`/api/exams/${encodeURIComponent(key)}?reveal=true`))) };
}

function exportControls(id, unit, hasVideo) {
  const base = `/api/${unit ? "plans" : "lessons"}/${id}`;
  const downloads = h("div", { class: "export-files muted small" });
  const renderStatus = h("div", { class: "export-progress", hidden: true });
  let starting = false;
  const paint = (files) => {
    const mp4 = !unit && files.find((f) => f.name.endsWith(".mp4"));
    downloads.replaceChildren(...files.flatMap((file, index) => [index ? " · " : "", h("a", { href: file.url, download: file.name }, file.label)]),
      ...(mp4 ? [revoiceRow(base, mp4)] : []));
  };
  const youtube = h("button", { type: "button", disabled: !hasVideo, onclick: async () => {
    menu.open = false;
    starting = true;
    refresh();
    try {
      const result = await api(base + (unit ? "/export/youtube" : "/export"), { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } });
      jobSeen.set(result.job, "running");
      await watchJobs();
    } catch (e) { toast(e.message); }
    starting = false;
    refresh();
  } }, "YouTube");
  const transfer = h("div", { class: "export-progress", hidden: true },
    "Preparing Engram download…", h("progress", { "aria-label": "Preparing Engram download" }));
  const engram = h("button", { type: "button", onclick: async () => {
    menu.open = false;
    transfer.hidden = false;
    engram.disabled = true;
    try {
      const response = await fetch(base + "/export/engram");
      let data;
      if (response.status === 404) data = unit ? await readUnitForExport(base) : await api(base);
      else if (response.ok) data = await response.json();
      else throw new Error("Engram could not read the export.");
      if (unit ? data.format !== "engram-unit-v1" || data.plan?.id !== id : data.id !== id) {
        throw new Error("The server returned an invalid export.");
      }
      const url = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
      const link = h("a", { href: url, download: id + (unit ? ".unit.engram.json" : ".engram.json") });
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) { toast(e.message); }
    finally { transfer.hidden = true; engram.disabled = false; }
  } }, "Engram");
  const menu = h("details", { class: "export-menu", onkeydown: (e) => {
    if (e.key === "Escape") { menu.open = false; menu.firstElementChild.focus(); }
  } },
    h("summary", { class: "btn small" }, "Export", icon("chevron-down")), h("div", {}, youtube, engram));
  function refresh() {
    const matching = state.jobs.filter((j) => unit ? j.kind === "unit-export" && j.plan === id : j.kind === "export" && j.lesson === id);
    const active = matching.find((job) => job.status === "running");
    youtube.disabled = !hasVideo || starting || !!active;
    renderStatus.hidden = !starting && !active;
    if (!renderStatus.hidden) {
      const pct = active?.progress;
      const label = active?.stage || "Preparing YouTube export…";
      renderStatus.replaceChildren(h("span", {}, pct == null ? label : `${label} · ${pct}%`),
        h("progress", { max: 100, value: pct, "aria-label": "YouTube export progress" }));
    }
    const done = matching.find((j) => j.status === "done");
    if (done?.result?.files) paint(done.result.files);
  }
  refresh();
  api(base + "/exports").then(paint).catch(() => {});
  function onJobs() {
    if (!menu.isConnected) return document.removeEventListener("jobs", onJobs);
    refresh();
  }
  document.addEventListener("jobs", onJobs);
  return { menu, downloads: h("div", {}, renderStatus, transfer, downloads) };
}

// ---------------------------------------------------------------- lesson tutor

// Markdown-light with math, for the tutor's replies: **bold**, `code`, "- " lists, $…$ and $$…$$.
function chatHtml(text) {
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
  const tex = (src, display) => {
    try { return window.katex ? window.katex.renderToString(src, { displayMode: display, throwOnError: false }) : esc(src); } catch { return esc(src); }
  };
  return String(text ?? "").split(/(\$\$[\s\S]+?\$\$|\$[^$\n]+\$)/g).map((part) => {
    if (/^\$\$[\s\S]+\$\$$/.test(part)) return tex(part.slice(2, -2), true);
    if (/^\$[^$]+\$$/.test(part)) return tex(part.slice(1, -1), false);
    return esc(part).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/^- (.*)$/gm, "• $1").replace(/\n/g, "<br>");
  }).join("");
}

// "Ask about this lesson": a chat with a tutor that knows this lesson's note, video, problems and
// cards, and sees what's on the screen when you ask. Each lesson keeps its own conversation.
function lessonChat(lesson, phase, body) {
  const key = `chat.${lesson.id}`;
  let messages;
  try { messages = JSON.parse(safeGet(key) || "[]"); } catch { messages = []; }
  const log = h("div", { class: "chat-log", "aria-live": "polite" });
  const input = h("textarea", { class: "input", rows: 2, placeholder: "Ask anything about this lesson…", onkeydown: (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  } });
  const sendBtn = h("button", { class: "btn primary small", onclick: () => send() }, "Ask");
  const clear = h("button", { class: "btn ghost small", onclick: () => { messages = []; safeSet(key, "[]"); paint(); } }, "Clear");
  const panel = h("div", { class: "chat-panel", hidden: true, role: "dialog", "aria-label": "Ask about this lesson", onkeydown: (e) => { if (e.key === "Escape") { toggle(false); fab.focus(); } } },
    h("div", { class: "chat-head" }, h("strong", {}, "Ask about this lesson"),
      h("button", { class: "icon-btn", "aria-label": "Close", onclick: () => toggle(false), html: iconHtml("x") })),
    log, h("div", { class: "chat-input" }, input, h("div", { class: "row gap", style: "margin-top: 0" }, sendBtn, clear)));
  // the button sits in the lesson's header (a floating one covered the video's controls)
  const fab = h("button", { class: "btn small chat-open", "aria-expanded": "false", onclick: () => toggle() }, icon("message-circle"), h("span", {}, "Ask about this lesson"));
  function toggle(open = panel.hidden) {
    panel.hidden = !open; fab.setAttribute("aria-expanded", String(open));
    if (open) { paint(); settle([panel], { y: 14, duration: 280 }); setTimeout(() => input.focus(), 30); }
  }
  function paint(thinking = false) {
    log.replaceChildren(...[
      messages.length ? null : h("p", { class: "muted small" }, "Questions about anything in this lesson: the video, a step in a guided problem, why an answer is right. In practice it gives hints, not answers."),
      ...messages.map((m) => { const d = h("div", { class: `chat-msg ${m.role}` }); d.innerHTML = chatHtml(m.text); return d; }),
      thinking ? h("div", { class: "chat-msg assistant thinking" }, plotter(), "Thinking") : null].filter(Boolean));
    log.scrollTop = log.scrollHeight;
  }
  async function send() {
    const text = input.value.trim();
    if (!text || sendBtn.disabled) return;
    messages.push({ role: "user", text });
    input.value = ""; sendBtn.disabled = true; paint(true);
    // what's on screen: the caption under the video, or the problem or card being worked
    const screen = (body.querySelector(".caption")?.dataset.text || "") + "\n" + (body.innerText || "").slice(0, 2000);
    try {
      const { reply } = await api(`/api/lessons/${lesson.id}/chat`, { method: "POST", body: { messages, phase, screen } });
      messages.push({ role: "assistant", text: reply });
    } catch (e) {
      messages.push({ role: "assistant", text: `Sorry, I couldn't answer: ${e.message}` });
    }
    safeSet(key, JSON.stringify(messages.slice(-40)));
    sendBtn.disabled = false;
    if (panel.isConnected) paint();
  }
  return { button: fab, panel };
}

// ---------------------------------------------------------------- YouTube studio

// A video made only for YouTube: preview it exactly as it will publish (quick checks count down,
// then the narrator reveals the answer), ask for changes, then render the MP4, watch that file
// here, and upload it or download everything an upload needs.
async function viewStudio(lesson) {
  const id = lesson.id;
  const isShort = !!lesson.short_of;
  const parent = isShort ? state.lessons.find((l) => l.id === lesson.short_of) : null;
  const busy = () => state.jobs.find((j) => j.lesson === id && j.status === "running" && ["video", "export", "publish"].includes(j.kind));
  const thumbsJob = () => state.jobs.find((j) => j.lesson === id && j.kind === "thumbnails" && j.status === "running");
  const shortsJob = () => state.jobs.find((j) => j.lesson === id && j.kind === "shorts" && j.status === "running");
  const stage = h("div", { class: "studio-player" }, loadingView("Loading the preview"));
  const changes = h("div", { class: "studio-panel" });
  const render = h("div", { class: "studio-panel" });
  const nShorts = lesson.shorts?.length || 0;
  const del = h("button", { type: "button", onclick: async () => {
    if (!await ask({ title: "Delete this video?", body: nShorts ? `"${lesson.title}" and its ${nShorts} short${nShorts === 1 ? "" : "s"} are removed from engram.` : `"${lesson.title}" is removed from engram.`, yes: "Delete it", danger: true })) return;
    await api(`/api/lessons/${id}`, { method: "DELETE" });
    await loadLessons();
    location.hash = isShort ? `#/lesson/${lesson.short_of}` : "#/";
  } }, "Delete");
  const shelf = isShort ? null : h("div", { class: "studio-panel" });
  const upload = h("div", { class: "studio-panel" });
  // the video first and what it needs next right under it; everything else is a row that opens
  const fold = (name, panel) => {
    const state = h("span", { class: "muted small" });
    const el = h("details", { class: "studio-fold" }, h("summary", {}, h("h2", {}, name), state, h("span", { class: "fold-chevron", "aria-hidden": "true" })), panel);
    el.say = (text) => { state.textContent = text; };
    return el;
  };
  const doNow = h("div", { class: "studio-makes" });
  const changeFold = fold("Change it", changes), filesFold = fold("Rendered file and voice", render), uploadFold = fold(isShort ? "Thumbnail" : "Thumbnails and upload details", upload), shortsFold = shelf ? fold("Shorts", shelf) : null;
  setMain(h("section", { class: `page studio${isShort ? " studio-short" : ""}` },
    strip(isShort ? [parent ? [parent.title, `#/lesson/${parent.id}`] : null, "Short"]
      : [courseCrumb(lesson), "YouTube video"],
      [moreMenu(sourceNote(lesson), del)], lesson.title),
    head(lesson.title, "", { extra: narrationBadge(lesson) }),
    stage, doNow, h("div", { class: "studio-folds" }, changeFold, filesFold, uploadFold, shortsFold)));

  // the preview: the player in YouTube mode, with the reveals the export will narrate
  // the reveals are written by Claude the first time (a minute or two after the checks change): the
  // preview waits for them on its own, and the rest of the page fills in meanwhile
  if (lesson.video) (async () => {
    await mathReady();
    await themeFonts();
    stage.replaceChildren(loadingView("Getting the preview ready. The first time takes a minute or two."));
    const reveals = await api(`/api/lessons/${id}/reveals`).catch(() => ({}));
    if (location.hash.split("/")[2] !== id || !stage.isConnected) return;
    cleanup(); // a render that finished while this one waited left a player running: stop it first
    cleanup = runVideo(lesson, stage, { h, rich, shuffle, stripMd, narrator, speeds, onFinish: () => { doNow.scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "center" }); doNow.querySelector(".btn")?.focus({ preventScroll: true }); },
      markDone: () => {}, safeSet, VOICE_NAMES, videoTheme, setVideoTheme, onTheme: route, youtube: { reveals, hold: 10 } });
  })();
  else stage.replaceChildren(h("p", { class: "muted pad" }, "The video isn't made yet."));

  // changes: plain notes, for the whole video or one scene; the storyboard is rewritten, then
  // rendered and checked again like a new video
  const notes = h("textarea", { class: "input", rows: 3, "aria-label": "What should change?", placeholder: "What should change? e.g. \"Label both axes\"" });
  const scene = h("select", { class: "make-what", "aria-label": "Which scene" },
    h("option", { value: "" }, "Whole video"),
    (lesson.video?.scenes || []).map((s, i) => h("option", { value: String(i + 1) }, `Scene ${i + 1}: ${s.heading}`)));
  const send = h("button", { class: "btn", onclick: async () => {
    if (!notes.value.trim()) return toast("Say what should change.");
    send.disabled = true;
    try {
      await api(`/api/lessons/${id}/revise`, { method: "POST", body: { notes: notes.value, scene: scene.value ? Number(scene.value) : null } });
      await watchJobs(); paint();
    } catch (e) { toast(e.message); send.disabled = false; }
  } }, "Change the video");
  const studioRegen = !isShort && lesson.source_note ? regenVideoControl(lesson, () => route(), { cls: "btn small", label: "Write it again" }) : null;
  // redraw: the pictures drawn again under today's rules (pictures of the things it names, with their
  // motion and sounds), every word kept, so a new render reuses the recorded voice
  const redrawBtn = h("button", { class: "btn small", title: "Draws the pictures again with today's icons, motion and sounds. Every word stays, so the recorded voice is reused.", onclick: async () => {
    redrawBtn.disabled = true;
    try { await api(`/api/lessons/${id}/redraw`, { method: "POST" }); await watchJobs(); paint(); }
    catch (e) { toast(e.message); redrawBtn.disabled = false; }
  } }, "Redraw the pictures");
  const changeForm = h("div", { class: "studio-form" }, notes, h("div", { class: "row gap" }, (lesson.video?.scenes.length || 0) > 1 ? scene : null, send),
    h("div", { class: "studio-again" }, h("span", { class: "muted small" }, studioRegen ? "Or start over. Redrawing keeps every word; writing it again starts from the note." : "Or keep every word and draw it again."), h("div", { class: "row gap" }, redrawBtn, studioRegen?.button)));

  // render: the MP4, played here from the file itself before it's downloaded
  const renderBtn = h("button", { class: "btn primary", onclick: async () => {
    renderBtn.disabled = true;
    try { const r = await api(`/api/lessons/${id}/export`, { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } }); toast(`Rendering with the ${VOICE_NAMES[r.voice] || r.voice} voice.`); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); renderBtn.disabled = false; }
  } }, "Render the video");
  // the shorts not rendered yet, or changed since; all of them again once they're done. The video itself is left alone
  const shortsBtn = h("button", { class: "btn", onclick: async () => {
    shortsBtn.disabled = true;
    try { const r = await api(`/api/lessons/${id}/export/shorts`, { method: "POST", body: { again: !!made && Object.values(made.shorts).every((s) => s === "ready"), theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } }); toast(`Rendering the shorts with the ${VOICE_NAMES[r.voice] || r.voice} voice.`); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); shortsBtn.disabled = false; }
  } }, "Render the shorts");
  // for uploading by hand: the video, its shorts, thumbnails, captions and descriptions in one ZIP.
  // Whatever isn't rendered yet is rendered first, and the download starts on its own
  let zipWanted = false;
  const zipFile = () => (made?.zip ? files.find((f) => f.name.endsWith(".zip")) : null);
  const save = (f) => { const a = h("a", { href: f.url, download: f.name }); document.body.append(a); a.click(); a.remove(); };
  const downloadBtn = h("button", { class: "btn", onclick: async () => {
    const ready = isShort ? files.find((f) => f.name.endsWith(".mp4") && !f.stale) : zipFile();
    if (ready) return save(ready);
    downloadBtn.disabled = true;
    try {
      const v = await api(`/api/lessons/${id}/export/everything`, { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } });
      zipWanted = true;
      toast(`Getting everything ready. Anything not rendered yet uses the ${VOICE_NAMES[v.voice] || v.voice} voice.`);
      await watchJobs(); paint();
    } catch (e) { toast(e.message, 5000); downloadBtn.disabled = false; }
  } }, isShort ? "Download the short" : "Download everything");
  // publish: render what isn't yet, then upload each to the channel in its slot on the schedule
  const ytInfo = await api("/api/youtube").catch(() => null);
  const postIds = [id, ...(isShort ? [] : lesson.shorts || [])];
  let posts = await api(`/api/youtube/posts?lessons=${postIds.join(",")}`).catch(() => []);
  const unposted = () => postIds.filter((x) => (x === id || state.lessons.find((l) => l.id === x)) && !posts.some((p) => p.lesson_id === x && p.status !== "error"));
  const publishBtn = h("button", { class: "btn", onclick: async () => {
    publishBtn.disabled = true;
    try { const r = await api(`/api/lessons/${id}/publish`, { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } }); toast(`Uploading to YouTube with the ${VOICE_NAMES[r.voice] || r.voice} voice.`); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); publishBtn.disabled = false; }
  } }, "Upload to YouTube");
  let files = await api(`/api/lessons/${id}/exports`).catch(() => []);
  // which shorts are rendered and whether the ZIP is today's; null when the server running is older than this page
  const loadRenders = async () => (isShort ? null : api(`/api/lessons/${id}/renders${musicChoice().music_shorts === null ? "" : `?music_shorts=${musicChoice().music_shorts}`}`).catch(() => null));
  let made = await loadRenders();
  let shownMp4 = "";
  const renderJob = h("div", {}), shelfJob = h("div", {}); // what's running, kept between polls
  function paint() {
    if (!render.isConnected) return document.removeEventListener("jobs", onJobs);
    const j = busy();
    const changing = j?.kind === "video", rendering = j?.kind === "export";
    if (changing) { paintJob(changes, j, /^Redrawing/.test(j.title) ? "Redrawing the pictures" : /^New video/.test(j.title) ? "Making a new video" : "Changing the video", "The preview above updates when it's done."); changeFold.open = true; }
    else { send.disabled = false; redrawBtn.disabled = false; changes.replaceChildren(changeForm); }
    changeFold.say(changing ? "Being changed" : "");
    const mp4 = files.find((f) => f.name.endsWith(".mp4"));
    const kids = [], publishing = j?.kind === "publish", current = mp4 && !mp4.stale;
    if (rendering || publishing) {
      paintJob(renderJob, j, publishing ? "Uploading to YouTube" : /^New voice/.test(j.title) ? "Changing the voice" : /^Exporting everything/.test(j.title) ? "Getting everything ready" : /^Rendering the shorts/.test(j.title) ? "Rendering the shorts" : isShort ? "Rendering this short" : "Rendering the video", "");
      if (!makes.contains(renderJob)) makes.replaceChildren(renderJob);
    } else {
      renderBtn.disabled = changing;
      renderBtn.className = "btn";
      renderBtn.textContent = `Render the ${isShort ? "short" : "video"}${mp4 ? " again" : ""}`;
      makes.replaceChildren(...makeRows(mp4, current));
    }
    paintUploadRow(current, j);
    filesFold.say(rendering ? "Rendering" : publishing ? "Uploading" : current ? "Up to date" : mp4 ? "Out of date" : "Not rendered yet");

    if (mp4) {
      const player = mp4.url === shownMp4 ? render.querySelector("video") : h("video", { class: "studio-mp4", controls: true, preload: "metadata", src: `${mp4.url}?v=${mp4.bytes}` });
      shownMp4 = mp4.url;
      kids.push(player,
        revoiceRow(`/api/lessons/${id}`, mp4, paint));
    }
    else kids.push(h("p", { class: "muted small" }, `Once the ${isShort ? "short" : "video"} is rendered, watch the file here and change its voice.`));
    if (isShort && parent) kids.push(h("p", { class: "muted small" }, "When you upload it, set ", h("strong", {}, parent.title),
      " as the short's Related Video in YouTube Studio. That link, shown on the short itself, is what sends viewers to the full lesson."));
    if (posts.length) kids.push(h("div", { class: "yt-posts" }, h("h3", { class: "yt-sub" }, "On YouTube"), postList(posts, { onChange: refreshPosts })));
    render.replaceChildren(...kids.filter(Boolean));
    paintShelf();
    paintUpload();
  }

  const makeRow = (name, says, ...actions) => h("div", { class: "studio-make" },
    h("div", {}, h("h2", {}, name), h("p", { class: "muted small" }, says)),
    h("div", { class: "row gap" }, ...actions.filter(Boolean)));

  // getting it out, first and always in sight, even while something is being made: engram uploads it,
  // or everything an upload by hand needs is downloaded. The row is made once and only its words
  // change, so its buttons never leave the page
  const uploadSays = h("div", {}), makes = h("div", {});
  doNow.replaceChildren(h("div", { class: "studio-make" }, h("div", {}, h("h2", {}, "Upload"), uploadSays), h("div", { class: "row gap" },
    ytInfo && !ytInfo.connected ? h("a", { class: "btn", href: "#/settings/youtube" }, "Connect YouTube to upload") : ytInfo ? publishBtn : null, downloadBtn)), makes);
  function paintUploadRow(current, job) {
    const left = unposted(), waiting = !!busy() || !!shortsJob(), online = !!ytInfo?.connected;
    const states = Object.values(made?.shorts || {}), todo = states.filter((s) => s !== "ready").length;
    const shorts = (k) => (k === 1 ? "short" : `${k} shorts`);
    const first = [current ? "" : "the video", todo ? `the ${shorts(todo)}` : ""].filter(Boolean).join(" and ");
    const holds = `the video, ${nShorts ? `${nShorts === 1 ? "its" : "all"} ${shorts(nShorts)}, ` : ""}thumbnails, captions, titles and descriptions`;
    publishBtn.disabled = waiting || !left.length;
    publishBtn.className = online && left.length ? "btn primary" : "btn";
    publishBtn.textContent = !left.length ? "On the YouTube schedule" : posts.some((p) => p.status !== "error") ? "Upload the rest to YouTube" : "Upload to YouTube";
    downloadBtn.disabled = isShort ? !current : (waiting && !zipFile()) || !lesson.video;
    downloadBtn.className = online && left.length ? "btn" : "btn primary";
    const says = isShort ? (!current ? "Render the short to download it." : parent ? h("p", { class: "muted small" }, "Its title, description and captions come with ", h("a", { href: `#/lesson/${parent.id}` }, "the full video"), "'s download.") : null)
      : job && zipWanted ? "The download starts by itself when this is done."
      : downloadBtn.disabled && waiting ? "You can download everything once this is done."
      : `The download has ${holds}.${made && first && !zipFile() ? ` It renders ${first} first.` : ""}`;
    uploadSays.replaceChildren(...[typeof says === "string" ? h("p", { class: "muted small" }, says) : says, publishNote(left)].filter(Boolean));
  }

  // then a row for each thing to make, with how it stands and the button that makes just that
  function makeRows(mp4, current) {
    const says = current ? "Rendered and up to date" : mp4 ? "Changed since it was rendered" : "Not rendered yet";
    const rows = [makeRow(isShort ? "Short" : "Video", says, renderBtn)];
    if (isShort || !nShorts) return rows;
    const states = made ? Object.values(made.shorts) : [], n = made ? states.length : nShorts;
    const left = states.filter((s) => s !== "ready").length, changed = states.filter((s) => s === "changed").length;
    const count = (k) => (k === 1 ? "short" : `${k} shorts`);
    shortsBtn.disabled = busy()?.kind === "video" || !!shortsJob();
    shortsBtn.textContent = !left || changed === n ? `Render the ${count(n)} again` : left === n ? `Render the ${count(n)}` : `Render the ${left === 1 ? "last short" : `other ${left} shorts`}`;
    return [...rows, makeRow("Shorts", !made ? "Restart engram to render the shorts on their own" : !left ? (n === 1 ? "Rendered and up to date" : `All ${n} rendered and up to date`)
      : changed === n ? "Changed since they were rendered" : left === n ? (n === 1 ? "Not rendered yet" : `None of the ${n} rendered yet`) : `${n - left} of ${n} rendered`, made ? shortsBtn : null)];
  }

  // the thumbnails (three for a video, to test against each other) and what YouTube Studio asks that
  // engram can't send: its API has no Education fields and can't start a thumbnail experiment
  let details = await api(`/api/lessons/${id}/youtube`).catch(() => ({ thumbnails: [], listing: null, problems: "" }));
  const thumbJob = h("div", {});
  function paintUpload() {
    const job = thumbsJob(), { thumbnails: made, listing, problems } = details;
    uploadFold.say(job ? "Being made" : !made.length ? "Not made yet" : isShort ? "Ready" : `${made.length} to test`);
    if (job) { paintJob(thumbJob, job, "Making the thumbnails", ""); return upload.replaceChildren(thumbJob); }
    const make = h("button", { class: made.length ? "btn small" : "btn", disabled: !lesson.video || !!busy(), onclick: async () => {
      make.disabled = true;
      try { await api(`/api/lessons/${id}/thumbnails${made.length ? "?again=true" : ""}`, { method: "POST" }); await watchJobs(); paintUpload(); }
      catch (e) { toast(e.message, 5000); make.disabled = false; }
    } }, made.length ? "Think of new ones" : isShort ? "Make the thumbnail" : "Make three thumbnails");
    const letter = (i) => (made.length > 1 ? `Thumbnail ${i + 1}` : "Thumbnail");
    const kids = [];
    if (made.length) kids.push(h("div", { class: `thumb-set${isShort ? " tall" : ""}` }, made.map((t, i) =>
      h("figure", {}, h("img", { src: `${t.url}?v=${t.made}`, alt: `${letter(i)} for ${lesson.title}`, loading: "lazy" }),
        h("figcaption", {}, h("span", {}, letter(i)), h("a", { href: t.url, download: t.name }, "Download"))))));
    else kids.push(h("p", { class: "muted small" }, isShort ? "A cover drawn for this short." : "Three different ideas for the same video, to test against each other on YouTube."));
    kids.push(h("div", { class: "row gap", style: "margin-top: 0" }, make));
    if (made.length > 1) kids.push(h("p", { class: "muted small" }, "To test them, open the video in YouTube Studio on a computer once it's public or unlisted, then Thumbnail, then Experiments. ",
      h("strong", {}, "A/B testing"), " ends within two weeks and keeps the winner. ", h("strong", {}, "Dynamic thumbnails"), " keeps running and picks one for each viewer. A video can run one at a time."));
    if (listing && !isShort) {
      const row = (name, value, note) => (value ? [h("dt", {}, name), h("dd", {}, value, note ? h("span", { class: "muted small" }, note) : null)] : []);
      const copy = h("button", { class: "btn small", onclick: async () => {
        try { await navigator.clipboard.writeText(problems); toast("Copied the problems."); } catch { toast("Your browser wouldn't copy it. Select the text instead."); }
      } }, "Copy the problems");
      kids.push(h("h3", { class: "yt-sub" }, "To fill in on YouTube"),
        h("dl", { class: "yt-fields" }, row("Category", "Education"), row("Type", listing.type), row("Academic system", listing.system),
          row("Level", listing.level, "or the closest one listed"), row("Exam, course, or standard", listing.exam, "if YouTube's search finds it"),
          listing.titles.length ? [h("dt", {}, "Titles to test"), h("dd", {}, listing.titles.map((t) => h("span", {}, t)))] : [],
          problems ? [h("dt", {}, "Problems"), h("dd", {}, h("pre", {}, problems), copy)] : []));
      if (!problems) kids.push(h("p", { class: "muted small" }, "Render the video to get the list for YouTube's Problems box."));
    }
    upload.replaceChildren(...kids);
  }

  function publishNote(left) {
    if (!ytInfo) return null;
    if (!ytInfo.connected) return null; // (the button says so)
    if (!left.length) return null;
    const sched = ytInfo.schedule;
    const n = left.filter((x) => x !== id).length, shorts = n === 1 ? "short" : `${n} shorts`;
    const what = isShort ? "this short" : !left.includes(id) ? `the ${shorts} not yet posted` : n ? `the video and its ${shorts}` : "the video";
    return h("p", { class: "muted small" }, `Uploading sends ${what} to `, h("strong", {}, ytInfo.channel || "your channel"),
      isShort ? `, in the next free slot (${dayList(sched.short)}). ` : `, each in its next free slot (videos ${dayList(sched.video)}, shorts ${dayList(sched.short)}). `,
      h("a", { href: "#/settings/youtube" }, "Change the schedule"), ".");
  }
  async function refreshPosts() {
    posts = await api(`/api/youtube/posts?lessons=${postIds.join(",")}`).catch(() => posts);
    paint();
  }

  // the video's shorts: a shelf of vertical tiles, each opening its own studio page
  function paintShelf() {
    if (!shelf) return;
    const items = (lesson.shorts || []).map((sid) => state.lessons.find((l) => l.id === sid)).filter(Boolean);
    const job = shortsJob();
    const kids = [];
    if (items.length) kids.push(h("div", { class: "short-shelf" }, items.map((s) =>
      h("a", { class: "short-tile", href: `#/lesson/${s.id}` },
        s.angle ? h("span", { class: "short-angle" }, s.angle) : null,
        h("strong", { class: "short-title" }, s.title),
        made?.shorts[s.id] ? h("span", { class: "short-state" }, { ready: "Rendered", changed: "Changed since it was rendered", none: "Not rendered yet" }[made.shorts[s.id]]) : null))));
    shortsFold.say(job ? "Being made" : items.length ? String(items.length) : "None yet");
    if (job) { shortsFold.open = true; paintJob(shelfJob, job, "Making the shorts", ""); kids.push(shelfJob); }
    else if (!items.length) kids.push(
      h("p", { class: "muted small" }, "Six vertical videos of 30 to 45 seconds, each on one idea from this one."),
      h("div", { class: "row gap", style: "margin-top: 0" }, h("button", { class: "btn", disabled: !lesson.video, onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { await api(`/api/lessons/${id}/shorts`, { method: "POST" }); await watchJobs(); paint(); }
        catch (err) { toast(err.message, 5000); e.currentTarget.disabled = false; }
      } }, "Make the shorts")));
    shelf.replaceChildren(...kids);
  }
  let shortsWere = !!shortsJob();
  let was = busy()?.kind, thumbsWere = !!thumbsJob();
  async function onJobs() {
    if (!render.isConnected) return document.removeEventListener("jobs", onJobs);
    const now = busy()?.kind;
    if (shortsWere && !shortsJob()) return viewLesson(id, ""); // the shorts are in: show them
    shortsWere = !!shortsJob();
    if ((thumbsWere && !thumbsJob()) || (was && !now)) details = await api(`/api/lessons/${id}/youtube`).catch(() => details);
    thumbsWere = !!thumbsJob();
    if (was && !now) {
      // a change or render just finished: a changed video reloads the page, a render shows its file
      if (was === "video") return viewLesson(id, "");
      files = await api(`/api/lessons/${id}/exports`).catch(() => files);
      made = await loadRenders();
      if (zipWanted && zipFile()) save(zipFile());
      zipWanted = false;
      if (was === "publish") posts = await api(`/api/youtube/posts?lessons=${postIds.join(",")}`).catch(() => posts);
    }
    was = now;
    paint();
  }
  document.addEventListener("jobs", onJobs);
  paint();
}

async function viewLesson(id, phase, unit = null) {
  const left = leaving();
  let lesson;
  try { lesson = await api(`/api/lessons/${id}`); }
  catch (e) { return left() ? undefined : lost("That lesson didn't open", e, () => viewLesson(id, phase, unit)); }
  if (left()) return;
  safeSet("last", id); // home picks up here
  if (lesson.youtube) return viewStudio(lesson);
  const meta = state.lessons.find((l) => l.id === id) || { done: [] };
  const tail = unit ? `/in/${unit.planId}/${unit.sid}` : "";
  // made with questions only: it opens on the walkthrough, and its video tab offers to make one
  const noVideo = !lesson.video && !lesson.visualize?.length;
  const steps = PHASES.map((p) => p.key).filter((k) => !(noVideo && k === "visualize"));
  const upTo = steps.find((k) => !meta.done.includes(k)) || "";
  if (!phase) {
    // it opens where the learner is up to, and the address says so: a phase finished while the page
    // is open must not move them on when the page redraws
    phase = upTo || "practice";
    history.replaceState(null, "", `#/lesson/${encodeURIComponent(id)}/${phase}`);
  }

  const tabs = h("nav", { class: "phase-tabs", "aria-label": "Lesson phases" }, PHASES.map((p) =>
    h("a", { href: `#/lesson/${id}/${p.key}${tail}`, class: `phase-tab${p.key === phase ? " active" : ""}${meta.done.includes(p.key) ? " done" : ""}${p.key === upTo ? " next" : ""}${noVideo && p.key === "visualize" ? " missing" : ""}`, "aria-current": p.key === phase ? "step" : null },
      h("span", { class: "phase-n" }, meta.done.includes(p.key) ? icon("check") : p.n), h("span", { class: "phase-name" }, p.label), h("span", { class: "phase-blurb" }, p.blurb))));

  const del = h("button", { type: "button", onclick: async () => {
    if (!await ask({ title: "Delete this lesson?", body: `"${lesson.title}" and its review cards are removed from engram. Your note stays.`, yes: "Delete it", danger: true })) return;
    await api(`/api/lessons/${id}`, { method: "DELETE" });
    await loadLessons();
    location.hash = "#/";
  } }, "Delete");

  const { menu, downloads } = exportControls(id, false, !!lesson.video);
  const regen = lesson.video && lesson.source_note ? regenVideoControl(lesson, () => viewLesson(id, phase, unit), { cls: "", label: "Regenerate video" }) : null;
  const body = h("div", { class: "phase-body" });
  const chat = lessonChat(lesson, phase, body);
  const plan = unit && state.plans.find((p) => p.id === unit.planId);
  setMain(h("section", { class: `page lesson${phase === "visualize" ? " seeing" : ""}${meta.done.includes(phase) ? " revisit" : ""}` },
    strip([...(plan ? planCrumbs(plan) : unit ? [["The unit", `#/plan/${unit.planId}`]] : [courseCrumb(lesson)]),
      PHASES.find((p) => p.key === phase)?.label], [chat.button, menu, moreMenu(sourceNote(lesson), regen?.button, del)], lesson.title),
    head(lesson.title, phase === "visualize" ? "" : lesson.summary, { figure: headFigure(id, meta), extra: [narrationBadge(lesson), downloads] }), // under the video there, so it sits high
    tabs, body, chat.panel));

  const next = (p) => () => markDone(id, phase).then(() => { location.hash = `#/lesson/${id}/${p}${tail}`; });
  // the lecture's last phase closes its unit session and goes on to the next one that's ready, or back
  // to the unit when there isn't one
  const finish = unit ? async () => {
    await api(`/api/plans/${unit.planId}/sessions/${unit.sid}/done`, { method: "POST", body: { done: true } }).catch(() => {});
    const now = await api(`/api/plans/${unit.planId}`).catch(() => null), at = now?.sessions.findIndex((s) => s.id === unit.sid) ?? -1;
    const after = at < 0 ? null : [...now.sessions.slice(at + 1), ...now.sessions.slice(0, at)].find((s) => s.status !== "done" && s.phase === "learn" && s.lessons.every((k) => now.lessons.find((l) => l.key === k)?.status === "ready"));
    location.hash = after ? `#/session/${unit.planId}/${after.id}` : now ? planHref(now) : `#/plan/${unit.planId}`;
  } : null;
  if (phase === "guided") cleanup = runGuided(lesson, body, next("practice"));
  else if (phase === "practice") cleanup = runPractice(body, { lesson, onDone: finish, doneLabel: "Go on" });
  else if (noVideo) cleanup = makeVideoPanel(lesson, body, `#/lesson/${id}/guided${tail}`, () => viewLesson(id, "visualize", unit));
  else if (lesson.video) {
    await mathReady(); // equations are drawn by MathJax; build the video once it can typeset
    await themeFonts(); // and once the theme's fonts are in, or text is measured in the wrong font
    const resume = await api(`/api/lessons/${id}/position`).catch(() => null);
    if (location.hash.split("/")[2] !== id) return; // the learner left while it loaded
    const savePosition = (beat, checks) => api(`/api/lessons/${id}/position`, { method: "PUT", body: { beat, checks } }).catch(() => {});
    // "rewatch at 2x" from a study session: this viewing only
    let rate = 0;
    try { rate = Number(sessionStorage.getItem(`engram.rate-once.${id}`)) || 0; sessionStorage.removeItem(`engram.rate-once.${id}`); } catch {}
    if (regen) body.before(regen.panel);
    // starting it brings the whole player into view: picture, captions and controls together
    body.addEventListener("click", (e) => {
      const player = e.target.closest?.(".stage-start") && body.querySelector(".player");
      if (player && !document.fullscreenElement && player.getBoundingClientRect().bottom > innerHeight) player.scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "end" });
    }, true);
    const stop = runVideo(lesson, body, { h, rich, shuffle, stripMd, narrator, speeds, onFinish: next("guided"), markDone, safeSet, VOICE_NAMES, videoTheme, setVideoTheme, onTheme: route, resume, savePosition, rate, watched: meta.done.includes("visualize"),
      warmVoice: narrator.provider === "elevenlabs" ? !!state.status?.warm_voice : undefined });
    const stats = videoStats(lesson);
    if (lesson.summary) body.append(h("p", { class: "seeing-for" }, lesson.summary));
    body.append(stats.el);
    cleanup = () => { stop(); stats.stop(); };
  }
  else cleanup = runVisualize(lesson, body, next("guided"));
}

// The lesson's figure beside its title. If a phase was finished since it was last drawn, its pass is
// inked now, in front of the learner.
const drawnDone = new Map();
function headFigure(id, meta) {
  const now = traceOf(meta), before = drawnDone.get(id);
  drawnDone.set(id, [...now.done]);
  const k = before ? now.done.findIndex((d, i) => d && !before[i]) : -1;
  const fig = new TraceFigure(id, k >= 0 ? { ...now, done: now.done.map((d, i) => d && i !== k) } : now, { label: traceLabel(now) });
  if (k >= 0) { if (reduced()) fig.layPass(k, { duration: 0 }); else setTimeout(() => fig.layPass(k), 420); }
  return h("div", { class: "head-figure", title: traceLabel(now) }, fig.el);
}

// How the video has been watched (engram/watch.py): who got how far, where they paused and rewound,
// how the answers before a reveal and first-try checks went, and how those checks were recalled later; then the same
// split by the settings each viewing ran with, so music, captions, theme, speed and voice can be
// compared on what learners remember rather than on how the video feels.
const SETTING_NAMES = { music: "Music", captions: "Captions", theme: "Theme", rate: "Speed", voice: "Voice", warm_voice: "Warmer read", sfx: "Sound effects" };
function videoStats(lesson) {
  const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);
  const body = h("div", { class: "stats-body" }, loadingView("Adding up the viewings"));
  const el = h("details", { class: "video-stats", ontoggle: (e) => { if (e.target.open) load(); } },
    h("summary", {}, h("span", {}, "Video stats"), h("span", { class: "fold-chevron", "aria-hidden": "true" })), body);
  let alive = true;
  async function load() {
    let st;
    try { st = await api(`/api/lessons/${lesson.id}/stats`); } catch (e) { body.replaceChildren(h("p", { class: "error-text" }, e.message)); return; }
    if (!alive) return;
    if (!st.sessions) return body.replaceChildren(h("p", { class: "muted small" }, "No viewings logged yet. Stats start with the next time the video plays."));
    const n = st.sessions;
    const cell = (v, count) => h("td", { class: "num", title: count != null ? `${count} answered` : null }, count === 0 ? "–" : pct(v));
    body.replaceChildren(
      h("p", { class: "stats-line" }, `${n} viewing${n === 1 ? "" : "s"} · ${st.finished} finished`,
        st.breaks.reached ? ` · at breaks: ${st.breaks.continued} went on, ${st.breaks.stopped} stopped` : "",
        st.quiz != null ? ` · break reviews ${pct(st.quiz)} right` : ""),
      h("div", { class: "stats-scroll" }, h("table", { class: "stats-table" },
        h("thead", {}, h("tr", {}, h("th", {}, "Scene"), h("th", {}, "Reached"), h("th", { class: "num" }, "Pauses"), h("th", { class: "num" }, "Rewinds"),
          h("th", { class: "num", title: "Answers worked out before the reveal that were right" }, "Worked out"),
          h("th", { class: "num", title: "Quick checks right on the first try" }, "First try"),
          h("th", { class: "num", title: "Reviews of the check's card later, graded Good or Easy" }, "Later recall"))),
        h("tbody", {}, st.scenes.map((r, i) => h("tr", { class: i && r.part !== st.scenes[i - 1].part ? "part-row" : "" },
          h("th", { scope: "row" }, h("span", { class: "muted" }, `${i + 1} `), r.heading),
          h("td", {}, h("span", { class: "bar" }, h("i", { style: `width:${Math.round((r.reached / n) * 100)}%` })), h("span", { class: "num" }, ` ${r.reached}`)),
          h("td", { class: "num" }, String(r.pauses)), h("td", { class: "num" }, String(r.rewinds)),
          cell(r.predict, r.predicts), cell(r.check, r.checks), cell(r.recall, r.recalls)))))),
      ...(!Object.keys(st.settings).length ? [] : [h("div", { class: "stats-split" },
        h("h4", {}, "By setting"),
        h("p", { class: "muted small" }, "Compare on first-try checks and finishing, not on how a version feels. Small groups say little: wait for a few viewings each."),
        h("div", { class: "stats-scroll" }, h("table", { class: "stats-table" },
          h("thead", {}, h("tr", {}, h("th", {}, "Setting"), h("th", {}, "Value"), h("th", { class: "num" }, "Viewings"), h("th", { class: "num" }, "Finished"), h("th", { class: "num" }, "First try"))),
          h("tbody", {}, Object.entries(st.settings).flatMap(([k, rows]) => rows.map((r, j) => h("tr", { class: j === 0 ? "part-row" : "" },
            h("th", { scope: "row" }, j === 0 ? SETTING_NAMES[k] || k : ""), h("td", {}, VOICE_NAMES[r.value]?.split(" (")[0] || r.value),
            h("td", { class: "num" }, String(r.sessions)), h("td", { class: "num" }, pct(r.finished)), cell(r.check, r.checks))))))))]));
  }
  return { el, stop: () => { alive = false; } };
}

// Regenerate this lesson's video from its note: a whole new storyboard under today's rules (new
// words and pictures; the narration is recorded again on the next render). It runs in the background
// like a new lesson, and the old video keeps playing until the new one replaces it. Returns the
// button and a progress panel that shows while it runs (and the error if it failed).
function regenVideoControl(lesson, onDone, { cls = "btn small", label = "Regenerate video" } = {}) {
  const job = (st) => state.jobs.find((j) => j.kind === "video" && j.lesson === lesson.id && /^New video/.test(j.title || "") && (!st || j.status === st));
  const panel = h("div", {});
  const btn = h("button", { class: cls, title: "Write this video again from its note: new storyboard, new narration", onclick: async () => {
    if (!await ask({ title: "Make this video again?", body: "Its storyboard and narration are written again from the note, which takes 10 to 20 minutes. The old video plays until the new one replaces it, and the next render records the new narration.", yes: "Regenerate video" })) return;
    btn.disabled = true;
    try { await api(`/api/lessons/${lesson.id}/video`, { method: "POST" }); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); btn.disabled = false; }
  } }, label);
  let seen = false, running = null; // running: the id of the job this page watched run
  function paint() {
    if (!btn.isConnected && seen) return document.removeEventListener("jobs", paint);
    seen = seen || btn.isConnected;
    const j = job("running"), failed = !j && job("error");
    btn.disabled = !!j;
    if (j) running = j.id;
    // the new video is in: show it (only for a run this page watched, not one that ended earlier)
    if (!j && running && state.jobs.some((x) => x.id === running && x.status === "done")) {
      document.removeEventListener("jobs", paint);
      return onDone?.();
    }
    if (j) paintJob(panel, j, "Making a new video", "The video below is the old one until this finishes. It keeps going if you leave.");
    else panel.replaceChildren(failed ? h("p", { class: "error-line" }, `Regenerating failed: ${failed.error}`) : "");
  }
  document.addEventListener("jobs", paint);
  queueMicrotask(paint);
  return { button: btn, panel };
}

// The video tab of a lesson made with questions only: make the video now (it runs in the background
// like a new lesson; the sidebar shows it), and play it here once it's ready.
function makeVideoPanel(lesson, body, walkthrough, onReady) {
  const job = () => state.jobs.find((j) => j.kind === "video" && j.lesson === lesson.id && j.status !== "done");
  const draw = () => {
    if (!document.body.contains(body)) return document.removeEventListener("jobs", draw);
    const j = job();
    const done = state.jobs.find((x) => x.kind === "video" && x.lesson === lesson.id && x.status === "done");
    if (done && !j) { document.removeEventListener("jobs", draw); return onReady(); }
    if (j?.status === "running") {
      return paintJob(body, j, "Making the video", "Usually 10 to 20 minutes. The walkthrough and practice work meanwhile; it keeps going if you leave.");
    }
    const btn = h("button", { class: "btn primary", onclick: async () => {
      btn.disabled = true;
      try { await api(`/api/lessons/${lesson.id}/video`, { method: "POST" }); await watchJobs(); draw(); }
      catch (e) { toast(e.message); btn.disabled = false; }
    } }, "Make the video");
    body.replaceChildren(h("div", { class: "empty" },
      h("h2", {}, "This lesson was made without its video"),
      h("p", { class: "muted" }, "The walkthrough and on-your-own questions are ready. Make the narrated video whenever you want it."),
      j?.status === "error" ? h("p", { class: "error-line" }, `The last try failed: ${j.error}`) : null,
      h("div", { class: "row gap" }, btn, h("a", { class: "btn", href: walkthrough }, "Go to the walkthrough"))));
  };
  document.addEventListener("jobs", draw);
  draw();
  return () => document.removeEventListener("jobs", draw);
}

async function markDone(id, phase) {
  const r = await api(`/api/lessons/${id}/progress`, { method: "POST", body: { phase } }).catch(() => null);
  await loadLessons();
  if (r?.closed?.length) { await loadPlans(); toast("Session done."); } // the lesson's last phase closed its session
}

// ---------------------------------------------------------------- phase 1: visualize

function runVisualize(lesson, root, onFinish) {
  const beats = [];
  lesson.visualize.forEach((scene, si) => scene.beats.forEach((b, bi) => beats.push({ ...b, si, bi, heading: scene.heading })));
  let idx = 0, playing = false, started = false, finished = false;
  let shownIdx = -1, speaking = false, resumeAt = 0;
  const checked = new Map(); // scene index -> answered correctly?
  let closeCheck = null;

  const stageEl = h("div", { class: "stage", "aria-live": "off" });
  const stage = new Stage(stageEl);
  const caption = h("p", { class: "caption", "aria-live": "polite" });
  const playBtn = h("button", { class: "ctl play", "aria-label": "Play", onclick: () => toggle() }, "▶");
  const prevBtn = h("button", { class: "ctl", "aria-label": "Previous", onclick: () => jump(idx - 1) }, "⏮");
  const nextBtn = h("button", { class: "ctl", "aria-label": "Next", onclick: () => jump(idx + 1) }, "⏭");
  const rate = h("select", { class: "rate", "aria-label": "Speed", onchange: (e) => { narrator.rate = Number(e.target.value); safeSet("rate", e.target.value); } },
    speeds().map((r) => h("option", { value: r, selected: r === narrator.rate }, `${r}×`)));
  const mute = h("button", { class: "ctl small", "aria-pressed": String(narrator.muted), onclick: () => { narrator.muted = !narrator.muted; mute.setAttribute("aria-pressed", String(narrator.muted)); mute.textContent = narrator.muted ? "Captions only" : "Voice on"; } }, narrator.muted ? "Captions only" : "Voice on");
  const scrub = h("div", { class: "scrub" }, lesson.visualize.map((sc, si) => {
    const count = sc.beats.length;
    return h("button", { class: "scrub-seg", style: `flex:${count}`, title: sc.heading, "aria-label": `Scene ${si + 1}: ${sc.heading}`, onclick: () => jump(beats.findIndex((b) => b.si === si)) }, h("i"));
  }));
  const overlay = h("button", { class: "stage-start", onclick: () => toggle() },
    h("span", { class: "big-play" }, "▶"), h("span", {}, "Start the lesson"), h("span", { class: "muted small" }, `${lesson.visualize.length} scenes · ${VOICE_NAMES[narrator.provider] || narrator.provider}`));
  const checkScore = h("span", { class: "check-score" });
  const finish = h("div", { class: "stage-finish", hidden: true },
    h("strong", {}, "You've seen it. Now do it."),
    checkScore,
    h("button", { class: "btn primary", onclick: onFinish }, "Continue to guided practice"),
    h("button", { class: "btn", onclick: () => { finish.hidden = true; jump(0); play(); } }, "Watch again"));
  stageEl.append(overlay, finish);

  root.replaceChildren(h("div", { class: "player" }, stageEl, caption,
    h("div", { class: "controls" }, prevBtn, playBtn, nextBtn, scrub, h("label", { class: "vol-inline" }, h("span", {}, "Volume"), volumeSlider(h, narrator)), rate, mute)));

  function paintScrub() {
    const cur = beats[idx];
    [...scrub.children].forEach((seg, si) => {
      const sb = lesson.visualize[si].beats.length;
      const pct = !cur ? 0 : si < cur.si ? 100 : si > cur.si ? 0 : ((cur.bi + 1) / sb) * 100;
      seg.firstChild.style.width = `${pct}%`;
      seg.classList.toggle("current", cur && si === cur.si);
    });
  }

  // Rebuild the stage as it would look just before beat i, without animation.
  function rebuild(i) {
    const b = beats[i];
    stage.reset(b.heading);
    for (let k = beats.findIndex((x) => x.si === b.si); k < i; k++) {
      if (beats[k].clear) stage.clear();
      stage.show(beats[k].visual, { instant: true });
      for (const c of beats[k].cues || []) if (c.style === "show") stage.show(c.visual, { instant: true });
    }
    stage.revealAll();
  }

  // Where in the narration (word index) each cue fires: the first word of its phrase.
  const norm = (w) => w.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
  function cueTimes(b) {
    const words = b.narration.split(/\s+/).filter(Boolean).map(norm);
    return (b.cues || []).map((c) => {
      const phrase = String(c.at || "").split(/\s+/).map(norm).filter(Boolean);
      let at = -1;
      for (let i = 0; phrase.length && i + phrase.length <= words.length && at < 0; i++) {
        if (phrase.every((p, k) => words[i + k] === p)) at = i;
      }
      if (at < 0 && phrase.length) at = words.indexOf(phrase[0]);
      return { ...c, word: Math.max(0, at) };
    }).sort((a, b) => a.word - b.word);
  }

  function showCaption(text, upto) {
    if (caption.dataset.text !== text) {
      caption.dataset.text = text;
      caption.replaceChildren(...text.split(/\s+/).filter(Boolean).flatMap((w) => [h("span", {}, w), " "]));
    }
    [...caption.querySelectorAll("span")].forEach((s, i) => s.classList.toggle("said", i <= upto));
  }

  async function playFrom(i) {
    if (i >= beats.length) return end();
    idx = i;
    const b = beats[i];
    const prev = beats[i - 1];
    const cues = cueTimes(b);
    const revealRefs = new Set(cues.filter((c) => c.style === "reveal").map((c) => c.ref));
    if (shownIdx !== i) {
      if (!prev || prev.si !== b.si) stage.reset(b.heading);
      else if (b.clear) stage.clear();
      stage.clearCues();
      stage.show(b.visual, { pending: revealRefs.has(b.visual?.ref) });
      shownIdx = i;
    }
    paintScrub();
    narrator.prefetch(beats.slice(i + 1, i + 5).map((x) => x.narration));
    resumeAt = i;
    speaking = true;
    let fired = 0;
    const fire = (w) => {
      while (fired < cues.length && cues[fired].word <= w) {
        const c = cues[fired++];
        if (c.style === "show") { stage.clearCues(); stage.show(c.visual, { pending: revealRefs.has(c.visual?.ref) }); }
        else stage.cue(c.ref, c.items || [], c.style);
      }
    };
    const spoken = narrator.speak(b.narration, (w) => { showCaption(b.narration, w); fire(w); });
    const token = narrator.token;
    await spoken;
    if (narrator.token !== token) return;
    fire(Infinity);
    speaking = false;
    resumeAt = i + 1;
    if (!playing) return;
    const sceneEnds = beats[i + 1]?.si !== b.si;
    const check = lesson.visualize[b.si].check;
    if (sceneEnds && check && !checked.has(b.si)) {
      await new Promise((r) => setTimeout(r, 500));
      if (!playing || narrator.token !== token) return;
      const outcome = await askCheck(b.si, check);
      if (outcome === "rewatch") { jump(beats.findIndex((x) => x.si === b.si)); return; }
      if (outcome !== "continue" || !playing) return;
      return playFrom(i + 1);
    }
    await new Promise((r) => setTimeout(r, sceneEnds ? 700 : 140));
    if (playing && narrator.token === token) playFrom(i + 1);
  }

  // The end-of-scene check. Resolves "continue", "rewatch", or "closed" (the user jumped away).
  function askCheck(si, check) {
    return new Promise((resolve) => {
      const choices = check._order || (check._order = shuffle(check.choices)), look = choiceLook(check, rich);
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const done = (outcome) => { el.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); narrator.stop(); resolve(outcome); };
      const buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => pick(c) },
        h("span", { class: "key" }, String.fromCharCode(65 + k)), look.body(c)));
      const el = h("div", { class: "stage-check", role: "dialog", "aria-label": "Quick check" },
        h("div", { class: "check-card" },
          h("p", { class: "check-where" }, `Quick check, scene ${si + 1} of ${lesson.visualize.length}`),
          h("p", { class: "question" }, rich(check.question)),
          h("div", { class: `choices ${look.cls}` }, buttons), feedback));
      stageEl.append(el);
      caption.replaceChildren(); caption.dataset.text = "";
      if (!narrator.muted) narrator.speak(toSpeech(check.question));
      setTimeout(() => buttons[0]?.focus({ preventScroll: true }), 60);

      function pick(c) {
        if (checked.has(si)) return;
        const right = c === check.answer;
        checked.set(si, right);
        for (const b of buttons) {
          b.disabled = true;
          if (b.dataset.value === check.answer) b.classList.add("correct");
          else if (b.dataset.value === c) b.classList.add("wrong");
        }
        const cont = h("button", { class: "btn primary", onclick: () => done("continue") }, si + 1 < lesson.visualize.length ? "Next scene" : "Finish");
        feedback.replaceChildren(h("div", { class: `fb ${right ? "good" : "bad"}` }, mark(right ? "right" : "wrong"),
          h("strong", {}, right ? "Right. " : "Not quite. "), rich(check.explanation || "")),
          h("div", { class: "row gap" }, right ? null : h("button", { class: "btn", onclick: () => { checked.delete(si); done("rewatch"); } }, "Rewatch this scene"), cont));
        if (!narrator.muted && check.explanation) narrator.speak(toSpeech((right ? "Right. " : "Not quite. ") + check.explanation));
        cont.focus({ preventScroll: true });
        cont.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
      function keys(e) {
        if (e.ctrlKey || e.metaKey || e.altKey) return; // leave Ctrl+C and the other shortcuts alone
        if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select")) return; // Ctrl+C, an answer being typed
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (!checked.has(si) && k >= 0 && buttons[k] && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); pick(buttons[k].dataset.value); }
        else if (e.code === "Space") { e.stopPropagation(); }
      }
      document.addEventListener("keydown", keys, true);
      closeCheck = () => done("closed");
    });
  }

  function play() {
    overlay.hidden = true;
    finish.hidden = true;
    if (!started) { started = true; narrator.prefetch(beats.slice(0, 5).map((b) => b.narration)); }
    playing = true;
    playBtn.textContent = "❚❚"; playBtn.setAttribute("aria-label", "Pause");
    if (closeCheck) return; // a check is waiting for an answer; it resumes playback itself
    if (speaking && narrator.paused) narrator.resume();
    else playFrom(resumeAt);
  }
  function pause() {
    playing = false;
    playBtn.textContent = "▶"; playBtn.setAttribute("aria-label", "Play");
    narrator.pause();
  }
  function toggle() { playing ? pause() : (finished ? (finished = false, jump(0), play()) : play()); }
  function jump(i) {
    i = Math.max(0, Math.min(beats.length - 1, i));
    closeCheck?.();
    narrator.stop();
    stage.clearCues();
    overlay.hidden = true;
    finish.hidden = true;
    finished = false;
    rebuild(i);
    if (beats[i].clear) stage.clear();
    stage.show(beats[i].visual, { instant: true });
    idx = shownIdx = resumeAt = i;
    speaking = false;
    paintScrub();
    showCaption(beats[i].narration, -1);
    if (playing) playFrom(i);
  }
  function end() {
    playing = false; finished = true;
    playBtn.textContent = "↺"; playBtn.setAttribute("aria-label", "Replay");
    finish.hidden = false;
    const asked = checked.size;
    checkScore.textContent = asked ? `Quick checks: ${[...checked.values()].filter(Boolean).length} of ${asked} right` : "";
    markDone(lesson.id, "visualize");
  }

  const onKey = (e) => {
    if (e.target.closest("input, textarea, select")) return;
    if (e.code === "Space") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowRight") jump(idx + 1);
    else if (e.key === "ArrowLeft") jump(idx - 1);
  };
  document.addEventListener("keydown", onKey);
  rebuild(0);
  paintScrub();
  return () => { playing = false; closeCheck?.(); narrator.stop(); document.removeEventListener("keydown", onKey); };
}

// ---------------------------------------------------------------- phase 2: guided

function runGuided(lesson, root, onFinish) {
  let ex = 0, alive = true;
  const solved = new Set();
  const voiceOn = () => !narrator.muted;

  function renderExercise() {
    const exercise = lesson.guided[ex];
    let step = 0;
    const stageEl = h("div", { class: "stage small" });
    const stage = new Stage(stageEl);
    stage.reset(exercise.title);
    if (exercise.visual) stage.show(exercise.visual);
    else stage.show({ kind: "text", text: exercise.title });

    const log = h("ol", { class: "step-log" });
    const work = h("div", { class: "step-work" });
    const exTabs = h("div", { class: "ex-tabs", role: "group", "aria-label": "Problems" }, lesson.guided.map((g, i) =>
      h("button", { class: `ex-tab${i === ex ? " active" : ""}${solved.has(i) ? " solved" : ""}`, title: g.title, "aria-current": i === ex ? "step" : null, onclick: () => { ex = i; narrator.stop(); renderExercise(); } },
        h("span", { class: "ex-n" }, solved.has(i) ? icon("check") : i + 1), h("span", { class: "ex-title" }, g.title))));

    root.replaceChildren(h("div", { class: "guided" },
      h("div", { class: "guided-left" }, exTabs,
        h("div", { class: "setup" }, h("div", { class: "setup-text" }, rich(exercise.setup)), speakBtn(exercise.setup)),
        log, work),
      h("div", { class: "guided-right" }, stageEl, h("p", { class: "muted small" }, "The picture updates as you complete each step."))));
    if (voiceOn()) narrator.speak(toSpeech(exercise.setup));
    renderStep();

    function renderStep() {
      if (!alive) return;
      if (step >= exercise.steps.length) return exerciseDone();
      const s = exercise.steps[step];
      let hintsShown = 0, misses = 0;
      const hintBox = h("div", { class: "hints" });
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const hintBtn = h("button", { class: "btn", onclick: () => {
        if (hintsShown >= s.hints.length) return;
        hintBox.append(h("div", { class: "hint" }, h("span", { class: "hint-n" }, `Hint ${hintsShown + 1}`), h("span", {}, rich(s.hints[hintsShown]))));
        hintsShown++;
        if (hintsShown >= s.hints.length) hintBtn.disabled = true;
      } }, "Hint");
      if (!s.hints.length) hintBtn.disabled = true;

      const input = answerInput(s, (val) => submit(val));
      const showMe = h("button", { class: "btn", hidden: true, onclick: () => resolveStep(false) }, "Show me");

      work.replaceChildren(h("div", { class: "step-card in" },
        h("div", { class: "step-where" }, h("span", {}, `Step ${step + 1} of ${exercise.steps.length}`),
          h("span", { class: "step-ticks", "aria-hidden": "true" }, exercise.steps.map((_, i) => h("i", { class: i < step ? "on" : i === step ? "now" : "" }))), speakBtn(s.instruction)),
        h("p", { class: "instruction" }, rich(s.instruction)),
        h("p", { class: "question" }, rich(s.question)),
        input.el, h("div", { class: "row gap" }, input.submit, hintBtn, showMe), hintBox, feedback));
      input.focus();
      if (voiceOn() && step > 0) narrator.speak(toSpeech(s.instruction));

      async function submit(val) {
        if (!String(val).trim()) return;
        const verdict = await judge(s, val, feedback);
        if (verdict === null) return;
        if (verdict) return resolveStep(true);
        misses++;
        feedback.replaceChildren(h("div", { class: "fb bad" }, mark("wrong"), h("strong", {}, "Not quite. "), verdict === false ? (hintsShown < s.hints.length ? "Try a hint, then go again." : "Check the hints and try once more.") : ""));
        if (misses >= 2) showMe.hidden = false;
        input.shake();
      }

      function resolveStep(correct) {
        input.lock();
        feedback.replaceChildren(h("div", { class: `fb ${correct ? "good" : "shown"}` }, mark(correct ? "right" : "shown"),
          h("strong", {}, correct ? "Yes. " : h("span", {}, "Answer: ", rich(s.answer), ". ")), rich(s.explanation)));
        if (s.visual) stage.show(s.visual);
        if (voiceOn()) narrator.speak(toSpeech(s.explanation));
        // a short answer (a number, a vector) sits beside its question; a sentence goes on its own line
        // below, in the text face (set in mono and kept on one line, it ran off the card)
        const long = String(s.answer || "").replace(/\$[^$]*\$/g, "xxxx").length > 28;
        log.append(h("li", { class: `${correct ? "ok" : "shown"}${long ? " long" : ""}` }, mark(correct ? "right" : "shown"), h("span", {}, rich(s.question)), h("strong", {}, rich(s.answer))));
        const nextBtn = h("button", { class: "btn primary", onclick: () => { step++; narrator.stop(); renderStep(); } }, step + 1 < exercise.steps.length ? "Next step" : "Finish the problem", icon("arrow-right"));
        feedback.append(h("div", { class: "row" }, nextBtn));
        nextBtn.focus();
      }
    }

    function exerciseDone() {
      const last = ex === lesson.guided.length - 1;
      solved.add(ex);
      const tab = root.querySelectorAll(".ex-tab")[ex];
      tab?.classList.add("solved"); tab?.querySelector(".ex-n").replaceChildren(icon("check"));
      const next = h("button", { class: "btn primary", onclick: () => { if (last) onFinish(); else { ex++; renderExercise(); } } }, last ? "Practice on your own" : "Next problem", icon("arrow-right"));
      work.replaceChildren(h("div", { class: "step-card done in" }, mark("right"),
        h("div", {}, h("h2", {}, `Problem ${ex + 1} solved`),
          h("p", { class: "muted" }, last ? "You've worked every guided problem. Time to try it with no help." : "The next one is a little harder."), next)));
      next.focus({ preventScroll: true });
    }
  }

  renderExercise();
  return () => { alive = false; narrator.stop(); };
}

function stripMd(t) { return String(t).replace(/\*\*|`|\$/g, ""); }

function speakBtn(text) {
  return h("button", { class: "speak", "aria-label": "Read aloud", title: "Read aloud", onclick: (e) => { e.stopPropagation(); narrator.speak(toSpeech(text)); }, html: iconHtml("volume-2") });
}

// Builds the right input for mcq / numeric / short and exposes submit/lock/shake/focus.
function answerInput(item, onSubmit) {
  const type = item.answer_type || item.type;
  let el, getVal, focusEl;
  if (type === "mcq" && item.choices?.length) {
    const choices = item._shuffled || (item._shuffled = shuffle(item.choices)), look = choiceLook(item, rich);
    el = h("div", { class: `choices ${look.cls}`, role: "group" }, choices.map((c, i) =>
      h("button", { class: "choice", "data-value": c, onclick: (e) => { if (el.classList.contains("locked")) return; el.querySelectorAll(".choice").forEach((b) => b.classList.remove("picked")); e.currentTarget.classList.add("picked"); onSubmit(c); } },
        h("span", { class: "key" }, String.fromCharCode(65 + i)), look.body(c))));
    getVal = () => el.querySelector(".picked")?.dataset.value ?? "";
    focusEl = el.querySelector("button");
  } else {
    const input = type === "short"
      ? h("textarea", { class: "input", rows: 3, placeholder: "Answer in your own words…" })
      : h("input", { class: "input", type: "text", inputmode: "text", placeholder: type === "numeric" ? "A number or fraction" : "Your answer" }); // no "/" on a decimal keypad
    input.addEventListener("keydown", (e) => { if (e.key === "Enter" && (type !== "short" || e.metaKey || e.ctrlKey)) { e.preventDefault(); onSubmit(input.value); } });
    el = input; getVal = () => input.value; focusEl = input;
  }
  const submit = type === "mcq" && item.choices?.length ? null : h("button", { class: "btn primary", onclick: () => onSubmit(getVal()) }, "Check");
  return {
    el, submit,
    focus: () => setTimeout(() => focusEl?.focus({ preventScroll: true }), 50),
    lock: () => { el.classList.add("locked"); if (el.tagName !== "DIV") el.disabled = true; if (submit) submit.disabled = true;
      if (el.classList.contains("choices")) el.querySelectorAll(".choice").forEach((b) => { if (checkLocal({ answer: item.answer }, b.dataset.value)) { b.classList.add("correct"); if (!b.querySelector(".mark")) b.append(mark("right")); } else if (b.classList.contains("picked") && !b.querySelector(".mark")) b.append(mark("wrong")); }); },
    shake: () => { el.classList.remove("shake"); void el.offsetWidth; el.classList.add("shake"); },
  };
}

// true / false for a verdict; null when the learner must self-grade (shown inline).
async function judge(item, val, feedbackEl) {
  const type = item.answer_type || item.type;
  if (type !== "short") return checkLocal(item, val);
  feedbackEl.replaceChildren(h("div", { class: "fb pending" }, plotter(), "Checking your answer"));
  try {
    const r = await api("/api/grade", { method: "POST", body: { question: item.question || item.prompt, expected: item.answer, answer: val } });
    feedbackEl.replaceChildren(h("div", { class: `fb ${r.correct ? "good" : "bad"}` }, mark(r.correct ? "right" : "wrong"), r.feedback));
    return r.correct;
  } catch {
    return new Promise((resolve) => {
      feedbackEl.replaceChildren(h("div", { class: "fb shown" },
        h("div", {}, h("strong", {}, "Compare with: "), rich(item.answer)),
        h("div", { class: "row gap" },
          h("button", { class: "btn small", onclick: () => resolve(true) }, "I had it"),
          h("button", { class: "btn small", onclick: () => resolve(false) }, "I missed it"))));
    });
  }
}

// ---------------------------------------------------------------- phase 3: practice + review

function runPractice(root, { lesson = null, cards = null, title = "", onDone = null, doneLabel = "Mark session done" } = {}) {
  let alive = true;
  let queue, results = { right: 0, wrong: 0 }, checking = false;
  let run = null, returns = new Map(); // the run's line, and when each card graded in it comes back (days)
  const was = lesson ? traceOf(state.lessons.find((l) => l.id === lesson.id) || {}) : null;
  // a grade goes to the schedule; what it answers (when the card comes back) goes on the run's line
  async function send(card, g) {
    const r = await api(`/api/review/${encodeURIComponent(card.id)}`, { method: "POST", body: { grade: g } });
    if (r?.interval_days != null) { returns.set(card.id, r.interval_days); run?.say(`${g === "again" ? "Missed: back" : "Back"} ${backIn(r.interval_days)}`); }
  }
  // back into this run's pool for a retry: once, however many times it's missed or rated "again"
  const requeue = (card) => { if (!queue.some((c) => c.id === card.id)) queue.push(card); };

  // full: every question in the lesson (the restart button), not only the ones due
  async function start(full = false) {
    if (cards) queue = shuffle(cards);
    else if (full) queue = shuffle(lesson.practice);
    else {
      const due = await api(`/api/review?lesson=${encodeURIComponent(lesson.id)}`);
      const dueIds = new Set(due.map((c) => c.id));
      // In a lesson, practice everything that's due; if nothing is due, run the full deck anyway.
      queue = shuffle(due.length ? lesson.practice.filter((c) => dueIds.has(c.id)) : lesson.practice);
    }
    results = { right: 0, wrong: 0 }; returns = new Map();
    run = runLine(queue);
    next();
  }

  function next() {
    if (!alive) return;
    if (!queue.length) return summary();
    const card = queue.shift();
    const feedback = h("div", { class: "feedback", "aria-live": "polite" });
    const rate = h("div", { class: "rate-row", hidden: true });
    const input = answerInput(card, submit);
    const remaining = queue.length;

    run.at(card.id);
    root.replaceChildren(h("div", { class: "practice" },
      h("div", { class: "practice-top" }, title ? h("h2", {}, title) : null,
        h("span", { class: "muted small" }, remaining ? `${remaining} left after this` : "Last one"),
        h("button", { class: "btn small", title: "Start the questions over from the beginning", onclick: () => start(true) }, icon("rotate-ccw"), "Start over")),
      run.el,
      h("div", { class: "card-q sheet in" },
        h("p", { class: "question big" }, rich(card.prompt)),
        input.el, input.submit ? h("div", { class: "row" }, input.submit) : null,
        feedback, rate)));
    input.focus();

    async function submit(val) {
      // one answer at a time: grading a typed answer takes a few seconds, and a second submit in that
      // time (Enter, then a click) graded it twice, so a miss went back into the pool twice and the
      // card came back again after it was answered right on the retry
      if (!String(val).trim() || !rate.hidden || checking) return;
      checking = true;
      let correct;
      try { correct = await judge(card, val, feedback); } finally { checking = false; }
      if (correct === null) return;
      input.lock();
      results[correct ? "right" : "wrong"]++;
      run.grade(card.id, correct);
      feedback.append(h("div", { class: `fb ${correct ? "good" : "bad"}` }, mark(correct ? "right" : "wrong"),
        h("strong", {}, correct ? "Correct. " : h("span", {}, "Answer: ", rich(card.answer), ". ")), rich(card.explanation || "")));
      rate.hidden = false;
      if (!correct) {
        // a miss isn't rated like a success: it's recorded as "again" (so review brings it back soon)
        // and goes back into this run's pool, so the count doesn't drop until it's answered right
        send(card, "again").catch((e) => toast(e.message));
        requeue(card);
        const go = h("button", { class: "btn primary", onclick: () => next() }, "Next question");
        rate.replaceChildren(h("span", { class: "muted small" }, "This one goes back into the pool. You'll see it again before you finish."), go);
        go.focus();
        return;
      }
      const buttons = [
        ["again", "Again", 1], ["hard", "Hard", 2], ["good", "Good", 3], ["easy", "Easy", 4],
      ].map(([g, label, sub]) => h("button", { class: `rate-btn r-${g}`, title: g === "again" ? "Back in under 10 minutes" : null, onclick: () => grade(g) }, h("strong", {}, label), h("kbd", {}, sub)));
      rate.replaceChildren(h("span", { class: "muted small" }, "How did that feel?"), ...buttons);
      buttons[2].focus();
      rate.onkeydown = (e) => { const i = "1234".indexOf(e.key); if (i >= 0) grade(["again", "hard", "good", "easy"][i]); };
    }

    async function grade(g) {
      rate.onkeydown = null;
      try { await send(card, g); }
      catch (e) { toast(e.message); }
      if (g === "again") requeue(card);
      else queue = queue.filter((c) => c.id !== card.id); // answered right: no copy of it is left waiting
      next();
    }
  }

  function summary() {
    const total = results.right + results.wrong;
    const more = lesson ? h("button", { class: "btn", onclick: async () => {
      more.disabled = true; more.textContent = "Writing fresh questions…";
      try {
        const { job } = await api(`/api/lessons/${lesson.id}/more-practice`, { method: "POST" });
        const r = await waitJob(job);
        toast(`Added ${r.added} new cards.`);
        lesson = await api(`/api/lessons/${lesson.id}`);
        start();
      } catch (e) { toast(e.message); more.disabled = false; more.textContent = "Generate fresh questions"; }
    } }, "Generate fresh questions") : null;
    if (lesson) markDone(lesson.id, "practice");
    // the lesson's figure takes the pass this practice earned, the first time it's finished
    let fig = null;
    if (lesson) {
      fig = new TraceFigure(lesson.id, { ...was, done: [...was.done], hold: 1 }, { label: "The lesson's trace" });
      if (!was.done[2]) {
        drawnDone.set(lesson.id, [was.done[0], was.done[1], true]);
        if (reduced()) fig.layPass(2, { duration: 0 }); else setTimeout(() => fig.layPass(2, { duration: 1.5 }), 250);
        was.done[2] = true;
      }
    }
    // what's left of the lesson, or else what's next anywhere
    const noVideo = lesson && !lesson.video && !lesson.visualize?.length;
    const left = lesson && PHASES.find((p, i) => !was.done[i] && !(noVideo && p.key === "visualize"));
    const onward = onDone ? h("button", { class: "btn primary", onclick: onDone }, doneLabel)
      : left ? h("a", { class: "btn primary", href: `#/lesson/${lesson.id}/${left.key}` }, left.key === "visualize" ? "Watch the lesson" : "Work through it", icon("arrow-right"))
        : h("a", { class: "btn primary", href: "#/" }, "See what's next", icon("arrow-right"));
    root.replaceChildren(h("div", { class: `practice-done${fig ? " with-figure" : ""}` },
      fig ? h("div", { class: "done-figure" }, fig.el) : null,
      h("div", { class: "done-main" },
        h("h2", {}, !total ? "Nothing to practice here yet" : results.wrong ? `${results.right} of ${total} answers right` : `All ${total} right on the first try`),
        h("p", { class: "muted" }, "Cards come back on a spaced schedule: the ones you missed return soon, the easy ones in days or weeks."),
        returnsChart([...returns.values()]),
        h("div", { class: "row gap" },
          onward,
          h("button", { class: "btn", onclick: () => start(true) }, "Practice again"), more,
          h("a", { class: "btn", href: "#/review" }, "All due reviews")))));
    loadLessons();
  }

  start();
  return () => { alive = false; narrator.stop(); };
}

async function viewReview() {
  const left = leaving();
  // Review is for what's been learned: due cards from lessons that have been started, and any card
  // practiced before. The rest of what's due hasn't been met yet, so it's offered, not mixed in.
  let due, unmet;
  try {
    const known = state.lessons.filter((l) => isStarted(l) && l.srs?.due), ids = new Set(known.map((l) => l.id));
    const [all, ...mine] = await Promise.all([api("/api/review"), ...known.map((l) => api(`/api/review?lesson=${encodeURIComponent(l.id)}`))]);
    const other = all.filter((c) => !ids.has(c.lesson_id));
    due = [...mine.flat(), ...other.filter((c) => c.reps > 0)].slice(0, 50);
    unmet = other.filter((c) => !c.reps);
  } catch (e) { return left() ? undefined : setMain(problem("Your due cards didn't load", e.message, () => viewReview())); }
  if (left()) return;
  const body = h("div", { class: "phase-body" });
  const go = (cards, title) => { cleanup(); cleanup = runPractice(body, { cards, title }); };
  const meet = unmet.length ? h("button", { class: due.length ? "btn small" : "btn", title: "Due cards from lessons you haven't started", onclick: (e) => { e.currentTarget.remove(); go(unmet, "Cards you haven't met"); } }, `Meet ${unmet.length} new card${unmet.length === 1 ? "" : "s"}`) : null;
  setMain(h("section", { class: "page review" },
    strip(["Review"], due.length ? meet : null),
    head(due.length ? "Due now" : "Nothing is due", due.length ? `${due.length} card${due.length > 1 ? "s" : ""} from what you've learned so far, mixed together.` : "Everything you've learned is holding. Come back later, or start a lesson."),
    body));
  if (due.length) go(due, "Mixed review");
  else body.replaceChildren(h("div", { class: "row gap" }, h("a", { class: "btn primary", href: "#/" }, "See what's next"), meet));
}

// ---------------------------------------------------------------- study plans

const PHASE_INFO = {
  learn: { label: "Learn", blurb: "Watch the lessons, then work the guided problems." },
  reps: { label: "Reps", blurb: "Spaced retrieval practice on what you've learned. No hints." },
  exam: { label: "Practice exam", blurb: "Timed, at the real exam's length. No notes beyond what's allowed." },
  debrief: { label: "Debrief", blurb: "Go over what the practice exam showed and redo the weak spots." },
};

// the same steps in a unit, which has lectures and its own test rather than an exam to practice for
const UNIT_INFO = { ...PHASE_INFO,
  learn: { label: "Lecture", blurb: "Watch the lecture, work the guided problems, then answer the practice questions." },
  exam: { label: "Unit test", blurb: "Timed, with questions from every lecture in the unit." },
  debrief: { label: "Debrief", blurb: "Go over what the unit test showed and redo the weak spots." },
};
const phaseInfo = (phase, plan) => (plan?.kind === "unit" ? UNIT_INFO : PHASE_INFO)[phase] || {};

async function loadPlans() {
  try { state.plans = await api("/api/plans"); } catch { state.plans = []; }
  renderSide();
}

// Plans under the courses they belong to, in the vault's order; ones with no course come last. `whole`
// is the one plan of a course without units. `all`: courses with nothing made yet too.
// A course's name without its code or "(Fall 2026)", which its page says.
function courseName(g) { return brief(g.title || g.hub, g.hub).replace(/\s*\([^)]*\)$/, ""); }

function byCourse(plans, all = false) {
  const groups = new Map((state.tree || []).filter((g) => g.hub).map((g) => [g.hub, { hub: g.hub, whole: null, plans: [] }]));
  groups.set("", { hub: "", whole: null, plans: [] });
  for (const p of plans) { const hub = hubOf(p), g = groups.get(hub); if (wholeCourse(p, hub)) g.whole = p; else g.plans.push(p); }
  for (const g of groups.values()) g.plans.sort((a, b) => a.title.localeCompare(b.title, undefined, { numeric: true }));
  return [...groups.values()].filter((g) => g.whole || g.plans.length || all && g.hub);
}

const fmtDay = (iso) => new Date(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
const fmtTime = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

// One session as a row: when, what, where it stands. `figure` is its lesson's trace, for a lecture.
function sessionRow(s, planId, showPlan = false, figure = null) {
  const plan = state.plans.find((p) => p.id === planId), kind = phaseInfo(s.phase, plan).label || s.phase, title = showPlan ? s.title : brief(s.title, plan && hubOf(plan));
  const label = s.status === "done" ? "Done" : s.status === "overdue" ? "Missed" : s.status === "today" ? "Today" : "";
  return h("a", { class: `session-row st-${s.status} ph-${s.phase}`, href: `#/session/${planId}/${s.id}` },
    h("span", { class: "s-node", "aria-hidden": "true" }, s.status === "done" ? icon("check") : null),
    figure || h("span", { class: "s-kind", "aria-hidden": "true" }, s.phase === "learn" && !showPlan ? h("i", {}) : icon({ learn: "play", reps: "rotate-ccw", exam: "clock", debrief: "list" }[s.phase] || "file-text")),
    h("span", { class: "s-title" }, h("strong", {}, title),
      h("span", { class: "muted small" }, [showPlan ? s.plan_title : "", kind === title ? "" : kind, s.minutes ? `${s.minutes} min` : ""].filter(Boolean).join(", "))),
    s.start ? h("span", { class: "s-time" }, s.source === "calendar" ? h("span", { class: "s-cal", title: "Time comes from your calendar" }, icon("calendar")) : null, fmtTime(s.start)) : null,
    label ? h("span", { class: "s-status" }, label) : null);
}

// The next session to do in a plan: anything scheduled first (they're in time order).
const sessionReady = (plan, s) => s.lessons.every((k) => plan.lessons.find((l) => l.key === k)?.status === "ready");
// a lecture that isn't made yet can't be started, only picked on the route
const startable = (plan, s) => !!s && (s.phase !== "learn" || sessionReady(plan, s));
// what's booked soonest, else the first one whose lessons exist
const nextSession = (plan) => plan.sessions.find((s) => ["today", "overdue", "upcoming"].includes(s.status)) || plan.sessions.find((s) => s.status !== "done" && sessionReady(plan, s));

// `bar`: what makes the lectures ticked on the route, at the head of its line
const routeWrap = (stops, bar = null) => h("div", { class: "route-wrap" }, h("i", { class: "route-line", "aria-hidden": "true" }), h("i", { class: "route-ink", "aria-hidden": "true" }), bar, h("ol", { class: "route" }, stops));
const lessonTrace = (l, opts) => traceSvg(l.lesson_id, traceOf(state.lessons.find((x) => x.id === l.lesson_id) || { done: l.done }), opts);

// A plan's sessions as stops on its route, under the day each is booked for. A lecture's shows its lesson's figure.
function sessionStops(plan, next, picker) {
  const byKey = new Map(plan.lessons.map((l) => [l.key, l])), shown = new Set();
  let day = "";
  const stops = plan.sessions.flatMap((s) => {
    const mine = s.phase === "learn" ? s.lessons.map((k) => byKey.get(k)).filter(Boolean) : [];
    const on = s.start ? fmtDay(s.start) : "", first = on && on !== day;
    day = on;
    mine.forEach((l) => shown.add(l.key));
    return [first ? h("li", { class: "route-day" }, on) : null, mine.length === 1 ? lectureStop(mine[0], { plan, s, next: s === next, picker })
      : h("li", { class: s === next ? "is-next" : "", "data-reveal": "" }, sessionRow(s, plan.id),
        mine.length ? h("div", { class: "plan-lessons" }, mine.map((l) => planLessonRow(l, plan.regen, plan.id, picker))) : null)];
  });
  return [...plan.lessons.filter((l) => !shown.has(l.key)).map((l) => lectureStop(l, { plan, picker })), ...stops]; // a plan with nothing booked still has its lessons
}

// One lecture as a stop. Not made yet, its place on the line is the box that picks it; made, the row
// opens it, and can make its video again.
function lectureStop(l, { plan = null, s = null, next = false, picker = null }) {
  const title = brief(s?.title || l.section || l.note, hubOfNote(l.note)), news = lectureNews(l, plan?.regen);
  const when = s?.start ? h("span", { class: "s-time" }, s.source === "calendar" ? h("span", { class: "s-cal", title: "Time comes from your calendar" }, icon("calendar")) : null, fmtTime(s.start)) : null;
  const label = s?.status === "done" ? "Done" : s?.status === "overdue" ? "Missed" : s?.status === "today" ? "Today" : "";
  const status = label ? h("span", { class: "s-status" }, label) : null, words = (name, text) => h("span", { class: "s-title" }, name, text ? h("span", { class: "muted small" }, text) : null);
  const li = (row) => h("li", { class: next ? "is-next" : "", "data-reveal": "" }, row);
  if (l.status !== "ready") {
    const pick = picker && l.status !== "generating";
    return li(h(pick ? "label" : "div", { class: `session-row st-${s?.status || "none"} is-${l.status}${pick ? " pickable" : ""}` },
      pick ? picker.box(l) : h("span", { class: "s-node", "aria-hidden": "true" }),
      h("span", { class: "s-kind", "aria-hidden": "true" }, l.status === "generating" ? plotter() : h("i", {})), words(h("strong", {}, title), news.text), when, status));
  }
  const kind = s ? phaseInfo("learn", plan).label : "", tag = l.make === "youtube" ? h("span", { class: "yt-tag" }, "YouTube") : null;
  const remake = plan && !plan.regen ? h("button", { class: "icon-btn remake", type: "button", title: "Make a new video for this lecture", "aria-label": `Make a new video for ${title}`, onclick: () => regenVideos(plan.id, [l]), html: iconHtml("refresh-cw") }) : null;
  return li(h("div", { class: `session-row st-${s?.status || "none"}${news.state ? ` regen-${news.state}` : ""}` },
    h("span", { class: "s-node", "aria-hidden": "true" }, s?.status === "done" ? icon("check") : null), lessonTrace(l, { next, cls: "s-trace" }),
    words(h("a", { class: "s-link", href: s ? `#/session/${plan.id}/${s.id}` : `#/lesson/${l.lesson_id}` }, h("strong", {}, title)), news.text || [kind, s?.minutes ? `${s.minutes} min` : ""].filter(Boolean).join(", ")),
    tag, when, remake, status));
}

// where making a lecture, or its new video, stands
function lectureNews(l, regen) {
  if (l.status !== "ready") return { state: null, text: l.status === "error" ? `Failed: ${l.error}` : l.status === "generating" ? `${l.stage || "Being made"}, ${l.progress || 0}% of this lesson` : "Not made yet" };
  const state = !regen?.order.includes(l.key) ? null : regen.done.includes(l.key) ? "done" : regen.skipped?.includes(l.key) ? "skipped" : regen.current === l.key ? "now" : "waiting";
  return { state, text: state === "done" ? "New video is in" : state === "skipped" ? "New video skipped, the old one stays" : state === "now" ? `${regen.stage || "Starting"}, ${regen.progress || 0}% of this video`
    : state === "waiting" ? "New video coming" : l.last_error || "" };
}

// cards due from the lessons that have been started, the same count Review and Home give
function dueIn(lessons) {
  const met = new Set(lessons.map((l) => l.lesson_id).filter(Boolean));
  return state.lessons.reduce((a, l) => a + (met.has(l.id) && isStarted(l) ? l.srs?.due || 0 : 0), 0);
}

// ---- A course: its hub note, read as one long plan. The same page as a unit's, one level up: a route
// with a stop per unit, then every lecture in the course to open or to make. A class with no units is
// one flat list, so its route is its sessions.
const grown = new Set(); // courses whose units were brought up to date with their hubs this visit

// What a course holds outside its units: lessons made from a note on its own, and notes no unit lists.
function restOfCourse(name, units, plans) {
  const inUnits = new Set(plans.flatMap((p) => p.lessons.map((l) => l.lesson_id))), listed = new Set(units.flatMap((u) => u.lessons.map((l) => l.note)));
  const lessons = state.lessons.filter((l) => !l.youtube && !l.short_of && !inUnits.has(l.id) && hubOfNote(l.source_note) === name);
  const notes = (state.tree.find((g) => g.hub === name)?.notes || []).filter((n) => !listed.has(n.name));
  return [
    lessons.length ? h("section", { class: "course-rest" }, h("h2", {}, units[0]?.flat ? "Other lessons in this course" : "Lessons outside the units"), h("ul", { class: "shelf-list" }, lessons.map((l) => h("li", {}, h("a", { href: `#/lesson/${l.id}`, title: l.summary }, traceSvg(l.id, traceOf(l)), h("span", { class: "truncate" }, l.title)))))) : null,
    notes.length ? h("section", { class: "course-rest" }, h("h2", {}, units.length ? "Other notes in this course" : "Notes in this course"), h("ul", { class: "shelf-list" }, notes.map((n) => h("li", {}, noteLink(n.name, {}, h("span", { class: "truncate" }, brief(n.name, name))))))) : null,
  ];
}

// A unit nothing has been made for yet: its lectures, to pick what to make. Once something is, the
// unit has its own page (viewPlan) and this address leads there.
async function viewUnit(hub, ui) {
  const left = leaving();
  const here = location.hash;
  if (shownHash !== here) setMain(loadingView("Opening the unit"));
  let note;
  try { note = await api(`/api/vault/note?name=${encodeURIComponent(hub)}`); }
  catch (e) { return left() ? undefined : lost("That unit didn't open", e, () => viewUnit(hub, ui)); }
  if (left()) return;
  if (location.hash !== here) return;
  shownHash = null;
  const u = note.units?.[ui];
  if (!u || u.flat) return location.replace(hubHref(hub));
  const plan = state.plans.find((p) => p.title === `${hub} · ${u.title}`);
  if (plan) return location.replace(`#/plan/${plan.id}`);
  const rows = u.lessons.map((l) => ({ ...l, key: "", status: "pending", done: [] }));
  const picker = coursePicker(hub, [u], [rows], () => { if (location.hash === here) viewUnit(hub, ui); }, `unit:${hub}:${ui}`);
  setMain(h("section", { class: "page plan-view" },
    strip([[hub, hubHref(hub)], "Unit"], [], u.title),
    head(u.title, "Nothing is made for this unit yet. Pick the lectures to turn into lessons; when all of them are made, engram writes the unit test too.", { extra: facts([rows.length, `lecture${rows.length === 1 ? "" : "s"}`]) }),
    routeWrap(rows.map((l) => lectureStop(l, { picker })), picker.bar)));
}

async function viewCourse(name, note) {
  const here = `#/note/${name}`, at = () => decodeURIComponent(location.hash) === here;
  const units = note.units, flat = units.length === 1 && units[0].flat;
  if (!flat) hasUnits.add(name);
  const titleOf = (u) => `${name} · ${u.title}`;
  const readPlans = () => Promise.all(units.map((u) => {
    const known = state.plans.find((p) => p.title === titleOf(u));
    return known ? api(`/api/plans/${known.id}`).catch(() => null) : null;
  }));
  const plans = await readPlans();
  if (!at()) return;
  // a unit made before its hub listed some of its lectures gains them, so its page has them too
  const short = units.filter((u, ui) => plans[ui] && u.lessons.some((l) => !plans[ui].lessons.some((x) => x.note === l.note && x.section === l.section)));
  if (short.length && !grown.has(name)) {
    grown.add(name);
    await Promise.all(short.map((u) => api("/api/units", { method: "POST", body: { note: name, unit: u.title, generate: false } }).catch(() => null)));
    await loadPlans();
    return at() ? viewCourse(name, note) : undefined;
  }
  cleanup();
  // each lecture the hub lists: its lesson in the unit's plan, or a stand-in until there is one
  const rows = units.map((u, ui) => {
    const made = new Map((plans[ui]?.lessons || []).map((l) => [`${l.note}\u0000${l.section}`, l]));
    // a long note's other videos follow it: they're in the plan, not on the hub
    const split = (l) => (l.section ? [] : (plans[ui]?.lessons || []).filter((x) => x.note === l.note && x.section && x.teaches?.length));
    return u.lessons.flatMap((l) => [made.get(`${l.note}\u0000${l.section}`) || { ...l, key: "", status: "pending", done: [] }, ...split(l)]);
  });
  const all = rows.flat(), have = plans.filter(Boolean);
  const live = have.some((p) => p.building || p.regen);

  // what's being made anywhere in the course, each with its own panel, the same number the sidebar shows
  const making = h("div", { class: "course-making" });
  const jobFor = (p) => state.jobs.find((j) => j.plan === p.id && j.status === "running" && ["regen", "unit", "plan", "plan-lesson", "test"].includes(j.kind))
    || (p.building || p.regen ? { id: `plan-${p.id}`, kind: p.regen ? "regen" : "plan", stage: p.regen?.stage || "", progress: (p.regen ? p.regen.overall : p.progress) ?? 0, plan: p.id } : null);
  function paintMaking() {
    const hosts = have.map((p) => {
      const j = jobFor(p);
      if (!j) return null;
      if (!makings.has(p.id)) makings.set(p.id, h("div", { class: "plan-making" }));
      const host = makings.get(p.id), unit = flat ? "" : units[plans.indexOf(p)].title;
      if (j.kind === "regen") regenPanel(host, p, p.regen, j, unit);
      else paintJob(host, j, `${j.kind === "test" ? "Writing the unit test" : "Making lessons"}${unit ? `: ${unit}` : ""}`, "Lessons open as soon as each is ready. This page refreshes on its own.");
      return host;
    }).filter(Boolean);
    if (hosts.length !== making.children.length || hosts.some((x, i) => making.children[i] !== x)) making.replaceChildren(...hosts);
    return hosts.length > 0;
  }
  let busy = paintMaking(), fetching = false;
  const redraw = async () => { await loadLessons(); if (at()) viewCourse(name, note); };
  const onJobs = async () => {
    if (!making.isConnected) return;
    const has = paintMaking(), look = has || busy;
    busy = has;
    if (!look || fetching) return;
    fetching = true;
    try { if (JSON.stringify(await readPlans()) !== JSON.stringify(plans) && at()) await redraw(); } catch {} finally { fetching = false; }
  };
  document.addEventListener("jobs", onJobs);
  const poll = live ? setInterval(() => { if (!state.jobs.some((j) => j.status === "running")) watchJobs(); }, 5000) : 0; // the command line's builds have no job to follow
  const stop = () => { document.removeEventListener("jobs", onJobs); clearInterval(poll); };

  // The next thing to do: what's booked soonest, else the first session, in course order, whose lessons exist.
  const ready = (p, s) => s.lessons.length > 0 && sessionReady(p, s);
  const booked = have.flatMap((p) => p.sessions.filter((s) => s.start && ["today", "overdue", "upcoming"].includes(s.status)).map((s) => ({ p, s })))
    .sort((a, b) => new Date(a.s.start) - new Date(b.s.start))[0];
  let next = booked || null;
  const canStart = () => !!next && startable(next.p, next.s);
  for (const p of next ? [] : have) { const s = p.sessions.find((x) => x.status !== "done" && ready(p, x)); if (s) { next = { p, s }; break; } }

  const sessions = have.flatMap((p) => p.sessions), doneN = sessions.filter((s) => s.status === "done").length;
  const isDone = (p) => !!p && p.sessions.length > 0 && p.sessions.every((s) => s.status === "done");
  const readyN = all.filter((l) => l.status === "ready").length, cardsDue = dueIn(all);
  const seen = have.map((p) => p.cards).filter((c) => c.accuracy != null && c.reviews), reviews = seen.reduce((a, c) => a + c.reviews, 0);
  const right = reviews ? seen.reduce((a, c) => a + c.accuracy * c.reviews, 0) / reviews : null;

  const picker = coursePicker(name, units, rows, () => { if (at()) redraw(); }, `course:${name}`, have.find((p) => p.make));
  const stops = flat ? (plans[0] ? sessionStops(plans[0], next?.s, picker) : rows[0].map((l) => lectureStop(l, { picker })))
    : units.map((u, ui) => h("li", { class: plans[ui] && plans[ui] === next?.p ? "is-next" : "", "data-reveal": "" }, unitStop(u, rows[ui], plans[ui], isDone(plans[ui]), `#/unit/${encodeURIComponent(name)}/${ui + 1}`, picker.unitBox(ui))));
  // a course that is one plan has that plan's tools here; a course with units keeps them on each unit
  const tools = flat && plans[0] ? planTools(plans[0], () => { if (at()) redraw(); }) : null;
  const own = new Set(units.map(titleOf)), others = state.plans.filter((p) => hubOf(p) === name && !own.has(p.title));
  const title = note.body?.match(/^#\s+(.+)$/m)?.[1].trim() || name;
  setMain(h("section", { class: "page plan-view course-view" },
    strip([name, "Course"], [h("a", { class: "btn small in-obsidian", href: note.obsidian_url, "aria-label": "Open in Obsidian", title: "Open in Obsidian" }, h("span", {}, "Open in Obsidian"), icon("external-link")), tools?.share?.menu, tools?.more], title),
    head(title, "", { extra: [
      facts(flat ? null : [`${plans.filter(isDone).length} of ${units.length}`, "units done"], sessions.length ? [`${doneN} of ${sessions.length}`, "sessions done"] : null,
        [`${readyN} of ${all.length}`, "lessons ready"], right == null ? null : [`${Math.round(right * 100)}%`, "right in review"], cardsDue ? [cardsDue, `card${cardsDue === 1 ? "" : "s"} due`] : null),
      canStart() || tools?.writeTest || tools?.stopBtn ? h("div", { class: "row gap" }, canStart() ? h("a", { class: "btn primary", href: `#/session/${next.p.id}/${next.s.id}` },
        h("span", { class: "truncate" }, `${doneN ? "Next" : "Start"}: ${next.s.phase === "learn" || flat ? brief(next.s.title, name) : `${next.s.title}, ${units[plans.indexOf(next.p)].title}`}`), icon("arrow-right")) : null, tools?.writeTest, tools?.stopBtn) : null,
      tools?.share?.downloads] }),
    making,
    routeWrap(stops, picker.bar),
    others.length ? h("section", { class: "course-others" }, h("h2", {}, "Other plans for this course"), h("div", { class: "wait-list" }, others.map((p) => h("a", { class: "wait-row", href: planHref(p) },
      h("span", { class: "wait-mark" }, icon(p.kind === "exam" ? "clock" : "list")), h("span", { class: "wait-text" }, h("strong", {}, unitName(p)),
        h("span", { class: "muted small" }, [p.exam_days == null ? "" : p.exam_days < 0 ? "Past" : p.exam_days === 0 ? "Exam today" : `Exam in ${p.exam_days} day${p.exam_days === 1 ? "" : "s"}`, `${p.done} of ${p.sessions} sessions done`].filter(Boolean).join(", "))),
      icon("arrow-right", "go"))))) : null,
    restOfCourse(name, units, have)));
  const off = inkRoute(main.querySelector(".route-wrap"));
  cleanup = () => { stop(); off(); };
}

// A unit as one stop on its course's route: where it stands, and a figure for each of its lectures. `box`
// picks all of its lectures that aren't made yet, when there are any.
function unitStop(u, lessons, plan, done, unmade, box) {
  const readyN = lessons.filter((l) => l.status === "ready").length, late = plan ? plan.sessions.filter((s) => s.status === "overdue").length : 0;
  const sessionsDone = plan ? plan.sessions.filter((s) => s.status === "done").length : 0;
  const label = done ? "Done" : plan?.building || plan?.regen ? "Being made" : late ? `${late} missed` : "";
  return h("div", { class: `session-row unit-stop${done ? " st-done" : late ? " st-overdue" : ""}` }, box || h("span", { class: "s-node", "aria-hidden": "true" }, done ? icon("check") : null),
    h("span", { class: "s-title" }, h("a", { class: "s-link", href: plan ? `#/plan/${plan.id}` : unmade }, h("strong", {}, u.title)),
      h("span", { class: "muted small" }, [`${lessons.length} lecture${lessons.length === 1 ? "" : "s"}`, readyN ? `${readyN} ready` : "none made yet", sessionsDone && !done ? `${sessionsDone} of ${plan.sessions.length} sessions done` : ""].filter(Boolean).join(", "))),
    h("span", { class: "u-figs", "aria-hidden": "true" }, lessons.map((l) => (l.lesson_id ? lessonTrace(l, { cls: "s-trace" }) : h("i", {})))),
    label ? h("span", { class: "s-status" }, label) : null);
}

// Pick lectures anywhere in the course and make them in one go, each in its own unit's plan (set up if it isn't yet).
function coursePicker(hub, units, rows, redraw, key = `course:${hub}`, plan = null) {
  const idOf = (l) => `${l.note}\u0000${l.section}`;
  const open = rows.map((ls) => ls.filter((l) => l.status === "pending" || l.status === "error")), every = open.flat();
  const picked = new Set(every.map(idOf).filter((k) => picks.get(key)?.has(k)));
  picks.set(key, picked);
  const boxes = new Map(), unitBoxes = [];
  const tick = (ls, on) => { for (const l of ls) { const k = idOf(l); on ? picked.add(k) : picked.delete(k); const b = boxes.get(k); if (b) b.checked = on; } paint(); };
  const all = h("input", { type: "checkbox", class: "s-box", onchange: () => tick(every, all.checked) });
  const make = makeSelect(), narr = narratorSelect();
  if (plan?.make) make.value = plan.make; // a course made as videos goes on as videos
  const go = h("button", { class: "btn primary small", onclick: async () => {
    go.disabled = true;
    const n = picked.size;
    let made = 0;
    try {
      for (const [ui, u] of units.entries()) {
        const want = open[ui].filter((l) => picked.has(idOf(l)));
        if (!want.length) continue;
        const { plan: id } = await api("/api/units", { method: "POST", body: { note: hub, unit: u.title, make: make.value, video: make.value !== "questions", generate: false } });
        const plan = await api(`/api/plans/${id}`), ids = new Set(want.map(idOf));
        await api(`/api/plans/${id}/make`, { method: "POST", body: { keys: plan.lessons.filter((l) => ids.has(idOf(l))).map((l) => l.key), make: make.value, narrator: narr?.value || "" } });
        for (const k of ids) picked.delete(k);
        made += want.length;
      }
      toast(`Making ${n} lesson${n === 1 ? "" : "s"}.`);
    } catch (e) { toast(made ? `${made} of ${n} started. ${e.message}` : e.message, 6000); }
    await loadPlans(); await watchJobs();
    redraw();
  } });
  function mark(box, ls) {
    const n = ls.filter((l) => picked.has(idOf(l))).length;
    box.checked = n > 0 && n === ls.length; box.indeterminate = n > 0 && n < ls.length;
  }
  let bar = null;
  function paint() {
    mark(all, every);
    unitBoxes.forEach((b, i) => b && mark(b, open[i]));
    go.disabled = !picked.size;
    bar?.classList.toggle("has-picks", picked.size > 0);
    go.textContent = picked.size ? `Make ${picked.size} lesson${picked.size > 1 ? "s" : ""}` : "Make selected";
  }
  const box = (l) => {
    const k = idOf(l), b = h("input", { type: "checkbox", class: "s-box", checked: picked.has(k), "aria-label": `Pick ${l.section || l.note}`, onchange: () => { b.checked ? picked.add(k) : picked.delete(k); paint(); } });
    boxes.set(k, b);
    return b;
  };
  const unitBox = (ui) => {
    if (!open[ui].length) return null;
    const n = open[ui].length, b = unitBoxes[ui] = h("input", { type: "checkbox", class: "s-box", title: `Pick the ${n} lesson${n === 1 ? "" : "s"} not made yet`, "aria-label": `Pick the ${n} not made yet in ${units[ui].title}`, onchange: () => tick(open[ui], b.checked) });
    mark(b, open[ui]);
    return b;
  };
  bar = every.length ? h("div", { class: "lesson-picker" },
    h("label", { class: "pick-all" }, all, h("span", {}, `Select all ${every.length} not made yet`)), make, narr, go) : null;
  paint();
  return { bar, box, unitBox };
}

// What can be done to a whole plan: export it, write its test, stop what's being made, make its videos again, delete it.
function planTools(plan, redraw) {
  const id = plan.id, unit = plan.kind === "unit", regen = plan.regen;
  const share = unit ? exportControls(id, true, plan.lessons.length > 0 && plan.lessons.every((l) => l.lesson_id && l.has_video)) : null;
  const testSession = unit ? plan.sessions.find((s) => s.phase === "exam") : null;
  const writeTest = unit && testSession && !testSession.exam_id && !plan.building ? h("button", { class: "btn", onclick: async () => {
    writeTest.disabled = true; writeTest.textContent = "Writing the unit test…";
    try {
      const { job } = await api(`/api/plans/${id}/exam`, { method: "POST" });
      await waitJob(job, (t) => { writeTest.textContent = `Writing the unit test… ${t}s`; });
      redraw();
    } catch (e) { toast(e.message); writeTest.disabled = false; writeTest.textContent = "Retry writing the unit test"; }
  } }, "Write the unit test") : null;
  // stop: each lesson in progress stops at its next step (its saved work is kept for next time)
  const stopBtn = plan.building ? h("button", { class: "btn", onclick: async () => {
    stopBtn.disabled = true; stopBtn.textContent = "Stopping…";
    try { await api(`/api/plans/${id}/stop`, { method: "POST" }); toast("Stopping: each lesson stops at its next step. Nothing made so far is lost."); }
    catch (e) { toast(e.message); stopBtn.disabled = false; stopBtn.textContent = "Stop generating"; }
  } }, "Stop generating") : null;

  const del = h("button", { type: "button", onclick: async () => {
    if (!await ask({ title: "Delete this plan?", body: `"${plan.title}" is removed. Its lessons and calendar events stay.`, yes: "Delete the plan", danger: true })) return;
    await api(`/api/plans/${id}`, { method: "DELETE" }); await loadPlans(); wholeCourse(plan) ? redraw() : (location.hash = "#/");
  } }, "Delete plan");
  const remakeAll = !regen && !plan.building && plan.lessons.some((l) => l.status === "ready")
    ? h("button", { type: "button", onclick: () => regenVideos(id, plan.lessons.filter((l) => l.status === "ready"), redraw) }, "Regenerate videos") : null;
  // a long note takes several videos: read what its videos teach, and list one for whatever they leave out
  const findMissing = !regen && !plan.building && plan.lessons.some((l) => l.status === "ready" && l.make === "youtube" && !l.section)
    ? h("button", { type: "button", onclick: async () => {
      toast("Checking which lectures your videos leave out. This takes a minute or so.", 6000);
      try {
        const { job } = await api(`/api/plans/${id}/fill`, { method: "POST" });
        const { added } = await waitJob(job);
        toast(added.length ? `Added ${added.length} video${added.length === 1 ? "" : "s"} to make: ${added.join(", ")}.` : "Every lecture is in a video.", 8000);
        await loadPlans(); redraw();
      } catch (e) { toast(e.message, 6000); }
    } }, "Find missing lectures") : null;
  return { share, more: moreMenu(findMissing, remakeAll, del), writeTest, stopBtn };
}

const picks = new Map(); // plan id, or "course:" and its hub -> the lessons ticked to make, kept while the page refreshes itself
const makings = new Map(); // plan id -> its progress panel's host, kept across those refreshes too
async function viewPlan(id) {
  const left = leaving();
  const here = `#/plan/${id}`;
  let plan;
  try { plan = await api(`/api/plans/${id}`); } catch (e) { return left() ? undefined : lost("That unit didn't open", e, () => viewPlan(id)); }
  if (left()) return;
  if (decodeURIComponent(location.hash) !== here) return;
  if (wholeCourse(plan)) return location.replace(planHref(plan));
  cleanup();
  cleanup = () => {};
  const pending = plan.lessons.filter((l) => l.status !== "ready");
  const unit = plan.kind === "unit";
  const regen = plan.regen, live = plan.building || !!regen;

  // While lessons, the test or new videos are being made, this page and the sidebar show the same
  // number: the job's own progress from /api/jobs, repainted on the event the sidebar repaints on. A
  // build the command line runs has no job here, so the plan's own number (worked out the same way) stands in.
  if (!makings.has(id)) makings.set(id, h("div", { class: "plan-making" }));
  const making = makings.get(id);
  const planJob = () => state.jobs.find((j) => j.plan === id && j.status === "running" && ["regen", "unit", "plan", "plan-lesson", "test"].includes(j.kind));
  function paintMaking() {
    const j = planJob() || (live ? { id: `plan-${id}`, kind: regen ? "regen" : "plan", stage: regen?.stage || "", progress: (regen ? regen.overall : plan.progress) ?? 0, plan: id } : null);
    if (!j) { making.replaceChildren(); return false; }
    if (j.kind === "regen") regenPanel(making, plan, regen, j);
    else paintJob(making, j, j.kind === "test" ? "Writing the unit test" : j.kind === "plan-lesson" && j.keys?.length ? `Making ${j.keys.length} lesson${j.keys.length > 1 ? "s" : ""}` : "Making this unit's lessons",
      "Lessons open as soon as each is ready. This page refreshes on its own.");
    return true;
  }
  let busy = paintMaking(), fetching = false;
  // the rows follow the same event, so a lesson opens as soon as it's ready; nothing is redrawn unless something changed
  const refresh = async () => {
    if (fetching) return;
    fetching = true;
    try {
      const now = await api(`/api/plans/${id}`);
      if (location.hash === here && JSON.stringify(now) !== JSON.stringify(plan)) { await loadLessons(); if (location.hash === here) viewPlan(id); }
    } catch {} finally { fetching = false; }
  };
  const onJobs = () => {
    if (!making.isConnected) return;
    const has = paintMaking();
    if (has || busy) refresh();
    busy = has;
  };
  document.addEventListener("jobs", onJobs);
  // being made, but not by a job this page knows of: another tab's (watchJobs finds it and follows it),
  // or the command line's (nothing to follow, so look again every few seconds)
  if (live && !planJob()) watchJobs();
  const poll = live && !planJob() ? setInterval(() => { if (!planJob()) watchJobs(); }, 5000) : 0;
  cleanup = () => { document.removeEventListener("jobs", onJobs); clearInterval(poll); };

  const { share, more, writeTest, stopBtn } = planTools(plan, () => { if (location.hash === here) viewPlan(id); });
  const picker = lessonPicker(plan);

  const done = plan.sessions.filter((s) => s.status === "done").length;
  const c = plan.cards, next = nextSession(plan);
  const cardsDue = dueIn(plan.lessons);
  const exam = plan.exam ? `${plan.exam.title}${plan.exam.date ? `, ${fmtDay(plan.exam.date)} at ${fmtTime(plan.exam.date)}` : ""}${plan.exam.format ? `. ${plan.exam.format}` : ""}` : "";
  const days = plan.exam_days;
  setMain(h("section", { class: "page plan-view" },
    strip([planCrumbs(plan)[0], unit ? "Unit" : plan.kind === "exam" ? "Study plan" : "Learning plan"], [share?.menu, more], plan.title),
    head(unitName(plan), exam, { extra: [
      facts(days == null ? null : days < 0 ? ["Past", "the exam"] : days === 0 ? ["Today", "is the exam", true] : [`${days} day${days === 1 ? "" : "s"}`, "until the exam", days <= 3],
        [`${done} of ${plan.sessions.length}`, "sessions done"], [`${plan.lessons.length - pending.length} of ${plan.lessons.length}`, "lessons ready"],
        c.accuracy == null ? null : [`${Math.round(c.accuracy * 100)}%`, "right in review"], cardsDue ? [cardsDue, `card${cardsDue === 1 ? "" : "s"} due`] : null),
      h("div", { class: "row gap" }, startable(plan, next) ? h("a", { class: "btn primary", href: `#/session/${id}/${next.id}` }, h("span", { class: "truncate" }, `${done ? "Next" : "Start"}: ${brief(next.title, hubOf(plan))}`), icon("arrow-right")) : null, writeTest, stopBtn),
      share?.downloads] }),
    making,
    routeWrap(sessionStops(plan, next, picker), picker.bar),
    plan.secretary && plan.sessions.some((s) => s.source === "calendar") ? h("p", { class: "muted small with-icon" }, icon("calendar"), "Times follow your calendar: move a block there and it moves here.") : null));
  const off = inkRoute(main.querySelector(".route-wrap")), stop = cleanup;
  cleanup = () => { stop(); off(); };
}

// The route through a unit: a hairline past every session, inked from the top as the page scrolls down
// it, as far as the last session done and no further.
function inkRoute(wrap) {
  const ink = wrap?.querySelector(".route-ink");
  const last = wrap && [...wrap.querySelectorAll(".session-row.st-done")].pop();
  if (!last) { if (ink) ink.hidden = true; return () => {}; }
  let far = 0;
  return onScroll(main, () => {
    const box = wrap.getBoundingClientRect(), node = last.querySelector(".s-node").getBoundingClientRect();
    const top = box.top + 30, full = node.top + node.height / 2 - top; // the line starts 30px down, at the first stop
    const seen = reduced() ? full : main.getBoundingClientRect().bottom - 140 - top;
    far = Math.max(far, Math.min(full, seen), 0); // ink stays down
    ink.style.transform = `scaleY(${(far / Math.max(1, box.height - 60)).toFixed(4)})`;
  });
}

// New videos for a plan's lessons, made one at a time in order (each replaces its old video when done).
async function regenVideos(planId, lessons, redraw = route) {
  const n = lessons.length;
  const what = n === 1 ? `the video for "${lessons[0].section || lessons[0].note}"` : `all ${n} videos, one at a time in order`;
  if (!await ask({ title: n === 1 ? "Make this video again?" : `Make ${n} videos again?`, body: `This remakes ${what}. Each new video is long and uses a lot of your Claude usage. Lessons keep their old video until the new one is ready.`, yes: "Regenerate" })) return;
  try {
    await api(`/api/plans/${planId}/regen-videos`, { method: "POST", body: { keys: lessons.map((l) => l.key) } });
    watchJobs();
    redraw();
  } catch (e) { toast(e.message); }
}

// New videos for a unit. The percentage is the job's own, the one the sidebar shows; the words say
// which lecture it's on.
function regenPanel(host, plan, r, job, unit = "") {
  const total = r?.order?.length || 0, k = total ? r.order.indexOf(r.current) : -1;
  const cur = r && plan.lessons.find((l) => l.key === r.current);
  const words = [total ? `${r.done.length} of ${total} done` : "", r?.skipped?.length ? `${r.skipped.length} skipped` : "",
    cur ? `lecture ${k + 1}, ${cur.section || cur.note}: ${r.stage || "starting"}` : ""].filter(Boolean).join(", ");
  paintJob(host, job, `Making new videos${unit ? `: ${unit}` : ""}`, "Lectures keep their old video until the new one is ready, so you can keep going.", words || jobStage(job));
}

// Pick which of a unit's lessons to make (or all of them), and what to make them as.
function lessonPicker(plan) {
  const open = plan.lessons.filter((l) => l.status === "pending" || l.status === "error");
  const picked = new Set(open.filter((l) => picks.get(plan.id)?.has(l.key)).map((l) => l.key));
  picks.set(plan.id, picked);
  const boxes = new Map();
  const all = h("input", { type: "checkbox", class: "s-box", onchange: () => { for (const [k, b] of boxes) { b.checked = all.checked; all.checked ? picked.add(k) : picked.delete(k); } paint(); } });
  const make = makeSelect();
  const narr = narratorSelect();
  if (plan.make) make.value = plan.make;
  const go = h("button", { class: "btn primary small", onclick: async () => {
    go.disabled = true;
    try {
      await api(`/api/plans/${plan.id}/make`, { method: "POST", body: { keys: [...picked], make: make.value, narrator: narr?.value || "" } });
      watchJobs(); viewPlan(plan.id);
    } catch (e) { toast(e.message); paint(); }
  } });
  let bar = null;
  function paint() {
    all.checked = picked.size > 0 && picked.size === open.length;
    all.indeterminate = picked.size > 0 && picked.size < open.length;
    go.disabled = !picked.size;
    bar?.classList.toggle("has-picks", picked.size > 0);
    go.textContent = !picked.size ? "Make selected" : picked.size === plan.lessons.length ? `Make all ${picked.size}` : `Make ${picked.size} lesson${picked.size > 1 ? "s" : ""}`;
  }
  const box = (l) => {
    const b = h("input", { type: "checkbox", class: "s-box", checked: picked.has(l.key), "aria-label": `Pick ${l.section || l.note}`, onchange: () => { b.checked ? picked.add(l.key) : picked.delete(l.key); paint(); } });
    boxes.set(l.key, b);
    return b;
  };
  bar = open.length ? h("div", { class: "lesson-picker" },
    h("label", { class: "pick-all" }, all, h("span", {}, `Select all ${open.length} not made yet`)), make, narr, go) : null;
  paint();
  return { bar, box };
}

function planLessonRow(l, regen = null, planId = "", picker = null) {
  const title = l.section || brief(l.note, hubOfNote(l.note));
  if (l.status !== "ready") {
    // not made yet: a box to pick it (the bar above the list makes what's picked)
    const pick = picker && l.status !== "generating";
    return h(pick ? "label" : "div", { class: `plan-lesson st-${l.status}${pick ? " pickable" : ""}` },
      pick ? picker.box(l) : plotter(),
      h("span", { class: "pl-text" }, h("span", { class: "truncate" }, title),
        h("span", { class: "muted small" }, lectureNews(l, regen).text)));
  }
  const news = lectureNews(l, regen), state = news.state;
  const remake = planId && !regen ? h("button", { class: "icon-btn remake", title: "Make a new video for this lecture", "aria-label": `Make a new video for ${title}`,
    onclick: (e) => { e.preventDefault(); e.stopPropagation(); regenVideos(planId, [l]); }, html: iconHtml("refresh-cw") }) : null;
  const note = news.text || (l.section ? l.note : "");
  return h("a", { class: `plan-lesson${state ? ` regen-${state}` : ""}`, href: `#/lesson/${l.lesson_id}` },
    l.make === "youtube" ? h("span", { class: "yt-tag" }, "YouTube") : strokes(l.done),
    h("span", { class: "pl-text" }, h("span", { class: "truncate" }, title), note ? h("span", { class: "muted small truncate", title: note }, note) : null),
    remake);
}

async function viewSession(planId, sid) {
  const left = leaving();
  let plan;
  try { plan = await api(`/api/plans/${planId}`); } catch (e) { return left() ? undefined : lost("That session didn't open", e, () => viewSession(planId, sid)); }
  if (left()) return;
  const s = plan.sessions.find((x) => x.id === sid);
  if (!s) return setMain(problem("That session isn't in this plan", "It may have been moved or removed.", () => { location.hash = `#/plan/${planId}`; }, "Open the plan"));
  const unit = plan.kind === "unit";
  // a learn session that is one lesson IS that lesson: open it at the next phase to do (replacing
  // this URL, so Back returns to the unit), instead of a page with one more button to click
  if (s.phase === "learn") {
    const only = plan.lessons.filter((l) => s.lessons.includes(l.key));
    if (only.length === 1 && only[0].status === "ready" && only[0].lesson_id) {
      const l = only[0], phases = (unit ? ["visualize", "guided", "practice"] : ["visualize", "guided"]).filter((p) => p !== "visualize" || l.has_video);
      const next = phases.find((p) => !l.done.includes(p)) || phases[0];
      location.replace(`#/lesson/${l.lesson_id}/${next}${unit ? `/in/${planId}/${sid}` : ""}`);
      return;
    }
    if (only.length < 2) return location.replace(planHref(plan)); // not made yet: its unit is where it can be
  }
  const info = phaseInfo(s.phase, plan), test = unit ? "unit test" : "practice exam";
  const markDoneBtn = h("button", { class: "btn small", onclick: async () => {
    await api(`/api/plans/${planId}/sessions/${sid}/done`, { method: "POST", body: { done: s.status !== "done" } });
    await loadPlans();
    s.status === "done" ? viewSession(planId, sid) : (location.hash = planHref(plan));
  } }, s.status === "done" ? "Mark not done" : "Mark session done");
  const body = h("div", { class: "phase-body" });
  setMain(h("section", { class: "page session-view" },
    strip([...planCrumbs(plan), info.label || s.phase], markDoneBtn, s.title),
    head(s.title, info.blurb, { extra: h("p", { class: "facts" }, h("span", {}, s.start ? `${fmtDay(s.start)}, ${fmtTime(s.start)}${s.source === "calendar" ? ", from your calendar" : ""}` : "Not scheduled"), s.minutes ? h("span", {}, `${s.minutes} min`) : null) }),
    body));
  const here = location.hash;

  const lessonsFor = () => plan.lessons.filter((l) => s.lessons.includes(l.key));
  if (s.phase === "learn") {
    const ls = lessonsFor();
    body.replaceChildren(h("div", { class: "learn-list" }, ls.map((l, i) => {
      if (l.status !== "ready") return planLessonRow(l);
      const next = !l.done.includes("visualize") ? "visualize" : !l.done.includes("guided") ? "guided" : "practice";
      return h("div", { class: "learn-item" },
        traceSvg(l.lesson_id, traceOf(state.lessons.find((x) => x.id === l.lesson_id) || { done: l.done }), { next: true }),
        h("div", { class: "learn-main" }, h("strong", {}, l.section || l.note), h("span", { class: "muted small" }, l.note)),
        h("div", { class: "learn-actions" }, PHASES.slice(0, unit ? 3 : 2).map((p) =>
          h("a", { class: `btn small${p.key === next ? " primary" : ""}${l.done.includes(p.key) ? " done" : ""}`, href: `#/lesson/${l.lesson_id}/${p.key}${unit ? `/in/${planId}/${sid}` : ""}` }, l.done.includes(p.key) ? icon("check") : null, p.label))));
    })));
  } else if (s.phase === "reps") {
    body.append(rewatchFast(lessonsFor(), unit ? `/in/${planId}/${sid}` : ""));
    const cards = await api(`/api/review?plan=${planId}&session=${sid}`);
    if (location.hash !== here) return;
    const deck = h("div", {});
    body.append(deck);
    if (!cards.length) deck.replaceChildren(h("div", { class: "empty" }, h("h2", {}, "Nothing is due here"), h("p", { class: "muted" }, "Every card from these lessons is still holding."), s.status === "done" ? null : h("button", { class: "btn primary", onclick: () => markDoneBtn.click() }, "Mark session done")));
    else cleanup = runPractice(deck, { cards, title: `${cards.length} cards due`, onDone: () => markDoneBtn.click() });
  } else if (s.phase === "exam") {
    if (!s.exam_id) body.replaceChildren(h("div", { class: "empty" }, h("p", {}, unit
      ? (plan.building ? "The unit test is still being written. Check back in a few minutes." : "The unit test isn't written yet. Write it from the unit page.")
      : "No practice exam is attached to this session yet. Run /study-plan again (or `engram.sh exam import`) to add one."),
      unit ? h("a", { class: "btn", href: planHref(plan) }, "Back to the unit") : null));
    else {
      const rewatch = rewatchFast(plan.lessons.filter((l) => l.status === "ready"), "");
      const root = h("div", {});
      body.replaceChildren(rewatch, root);
      return viewExam(s.exam_id, "", { planId, sid, root });
    }
  } else if (s.phase === "debrief") {
    const examSession = plan.sessions.find((x) => x.phase === "exam" && x.exam_id);
    const attempts = examSession ? await api(`/api/exams/${examSession.exam_id}/attempts`) : [];
    const index = plan.lesson_index || {};
    if (!attempts.length) {
      body.replaceChildren(h("div", { class: "empty" }, h("p", {}, `Take the ${test} first; the debrief is built from what it shows.`),
        examSession ? h("a", { class: "btn primary", href: `#/session/${planId}/${examSession.id}` }, `Open the ${test}`) : null));
    } else {
      const last = attempts[0];
      const mine = await api(`/api/plans/${planId}/reflections`).catch(() => []);
      body.replaceChildren(h("div", { class: "debrief" },
        h("p", {}, `Your last ${test}: `, h("strong", {}, `${last.score} / ${last.total}`), ` (${Math.round((last.score / last.total) * 100)}%).`),
        topicTable(last.results, index),
        h("div", { class: "row gap" },
          h("a", { class: "btn", href: `#/exam/${examSession.exam_id}/results` }, "Review every question"),
          h("a", { class: "btn primary", href: `#/review` }, "Do due reviews")),
        mine.length ? h("section", { class: "explained" },
          h("h2", {}, "What you explained at the breaks"),
          h("p", { class: "muted small" }, "Your own words after each part of the videos. Read the ones marked to revisit out loud, then fix them."),
          h("ul", { class: "explained-list" }, mine.map((r) => h("li", { class: r.correct ? "" : "revisit" },
            h("p", { class: "explained-q" }, h("span", { class: "muted small" }, `${r.title}, part ${r.part}`), rich(r.prompt || "")),
            h("blockquote", {}, r.answer),
            h("p", { class: "explained-fb" }, h("strong", {}, r.correct ? "Got it. " : "Revisit. "), r.feedback))))) : null));
    }
  }
}

// Watching a lesson again quickly before reps or an exam: at 2x a second viewing costs half the time
// and loses nothing for most learners (Murphy et al. 2022; older adults did lose some, so it's offered, not set)
function rewatchFast(lessons, tail) {
  const ready = lessons.filter((l) => l.lesson_id && l.has_video && l.status === "ready");
  if (!ready.length) return h("span");
  return h("details", { class: "rewatch sheet" },
    h("summary", {}, h("span", {}, `Rewatch at 2× first (${ready.length} video${ready.length === 1 ? "" : "s"})`), icon("chevron-down", "chev")),
    h("p", { class: "muted small" }, "A second, fast viewing right before you practice. It plays at 2× this once; your usual speed stays as it is."),
    h("ul", { class: "rewatch-list" }, ready.map((l) => h("li", {},
      h("a", { href: `#/lesson/${l.lesson_id}/visualize${tail}`, onclick: () => { try { sessionStorage.setItem(`engram.rate-once.${l.lesson_id}`, "2"); } catch {} } },
        l.section || l.note), h("span", { class: "muted small" }, l.note)))));
}

function topicTable(results, lessonIndex) {
  const topics = new Map();
  for (const r of Object.values(results || {})) {
    const k = r.topic || "General";
    const t = topics.get(k) || { awarded: 0, points: 0, lessons: new Set() };
    t.awarded += r.awarded; t.points += r.points;
    if (r.lesson && r.awarded < r.points) t.lessons.add(r.lesson);
    topics.set(k, t);
  }
  const rows = [...topics].sort((a, b) => a[1].awarded / a[1].points - b[1].awarded / b[1].points);
  return h("table", { class: "topic-table" },
    h("thead", {}, h("tr", {}, h("th", {}, "Topic"), h("th", {}, "Score"), h("th", {}, "Redo"))),
    h("tbody", {}, rows.map(([name, t]) => {
      const pct = t.points ? t.awarded / t.points : 1;
      return h("tr", { class: pct < 0.7 ? "weak" : "" },
        h("td", {}, name),
        h("td", {}, h("span", { class: "bar" }, h("i", { style: `width:${Math.round(pct * 100)}%` })), ` ${Math.round(pct * 100)}%`),
        h("td", {}, [...t.lessons].map((k) => lessonIndex[k] ? h("a", { class: "chip", href: `#/lesson/${lessonIndex[k]}/guided` }, "Lesson", icon("arrow-right")) : null)));
    })));
}

// ---------------------------------------------------------------- practice exam

async function viewExam(id, sub = "", ctx = null) {
  const left = leaving();
  let exam, attempts;
  try { [exam, attempts] = await Promise.all([api(`/api/exams/${id}`), api(`/api/exams/${id}/attempts`)]); }
  catch (e) { return left() ? undefined : lost("That exam didn't open", e, () => viewExam(id, sub, ctx)); }
  if (left()) return;
  let root = ctx?.root;
  const plan = state.plans.find((p) => p.id === exam.plan_id);
  // a unit's test is one page, its session's; this address is for its results and tests of no plan
  if (!root && plan && !(sub === "results" && attempts.length)) {
    const s = (await api(`/api/plans/${plan.id}`).catch(() => null))?.sessions.find((x) => x.exam_id === id);
    if (left()) return;
    if (s) return location.replace(`#/session/${plan.id}/${s.id}`);
  }
  if (!root) {
    root = h("div", { class: "phase-body" });
    setMain(h("section", { class: "page exam-view" },
      strip([...(plan ? planCrumbs(plan) : [exam.course || null]), sub === "results" ? "Results" : phaseInfo("exam", plan).label], [], exam.title),
      head(exam.title), root));
  }
  if (sub === "results" && attempts.length) return examResults(root, exam, attempts[0]);
  const qs = exam.sections.flatMap((s) => s.questions);
  const points = qs.reduce((a, q) => a + q.points, 0);
  root.replaceChildren(h("div", { class: "exam-intro sheet" },
    facts([`${exam.minutes} min`, "time limit"], [qs.length, "questions"], [points, "points"]),
    exam.materials ? h("p", {}, h("strong", {}, "Allowed: "), exam.materials) : null,
    exam.instructions ? h("div", { class: "instructions" }, rich(exam.instructions)) : null,
    h("p", { class: "muted small" }, "The timer starts when you press Start and keeps running if you leave the page. Answers save as you go. It submits automatically when time runs out."),
    h("div", { class: "row gap" },
      h("button", { class: "btn primary", onclick: () => takeExam(root, exam, ctx) }, `${safeGet(`exam.${id}.started`) ? "Resume" : "Start"} the ${phaseInfo("exam", plan).label.toLowerCase()}`),
      attempts.length ? h("a", { class: "btn", href: `#/exam/${id}/results` }, `Last result: ${attempts[0].score}/${attempts[0].total}`) : null)));
}

function takeExam(root, exam, ctx) {
  const key = `exam.${exam.id}`;
  let started = safeGet(`${key}.started`);
  if (!started) { started = new Date().toISOString(); safeSet(`${key}.started`, started); }
  const answers = JSON.parse(safeGet(`${key}.answers`) || "{}");
  const flags = new Set(JSON.parse(safeGet(`${key}.flags`) || "[]"));
  const save = () => { safeSet(`${key}.answers`, JSON.stringify(answers)); safeSet(`${key}.flags`, JSON.stringify([...flags])); count(); };
  const qs = exam.sections.flatMap((s) => s.questions);
  const deadline = new Date(started).getTime() + exam.minutes * 60000;
  const timer = h("strong", { class: "timer" });
  const answered = h("span", { class: "muted small" });
  const submitBtn = h("button", { class: "btn primary small", onclick: () => submit(false) }, "Submit");
  // one cell per question: empty, answered, or flagged, each a link to its question
  const cells = qs.map((q, i) => h("button", { class: "q-cell", type: "button", onclick: () => {
    const el = document.getElementById(`q-${q.id}`);
    el.scrollIntoView({ behavior: reduced() ? "auto" : "smooth", block: "start" });
    el.querySelector("input, textarea")?.focus({ preventScroll: true });
  } }, i + 1));
  const bar = h("div", { class: "exam-bar" }, timer, h("nav", { class: "q-cells", "aria-label": "Questions" }, cells), answered, submitBtn);
  let n = 0;
  const body = h("div", { class: "exam-body" }, exam.sections.map((sec) => h("section", { class: "exam-section" },
    h("h2", {}, sec.title),
    sec.questions.map((q) => { n++; return examQuestion(q, n); }))));
  root.replaceChildren(bar, body);
  count();

  function count() {
    const has = (q) => { const a = answers[q.id]; return Array.isArray(a) ? a.length > 0 : !!String(a ?? "").trim(); };
    qs.forEach((q, i) => {
      cells[i].classList.toggle("on", has(q)); cells[i].classList.toggle("flagged", flags.has(q.id));
      cells[i].setAttribute("aria-label", `Question ${i + 1}, ${has(q) ? "answered" : "blank"}${flags.has(q.id) ? ", flagged" : ""}`);
    });
    answered.textContent = `${qs.filter(has).length} of ${qs.length} answered${flags.size ? `, ${flags.size} flagged` : ""}`;
  }

  function examQuestion(q, num) {
    const flag = h("button", { class: `flag${flags.has(q.id) ? " on" : ""}`, type: "button", title: "Flag for review", "aria-label": `Flag question ${num} for review`, "aria-pressed": String(flags.has(q.id)), onclick: () => { flags.has(q.id) ? flags.delete(q.id) : flags.add(q.id); flag.classList.toggle("on", flags.has(q.id)); flag.setAttribute("aria-pressed", String(flags.has(q.id))); save(); }, html: iconHtml("flag") });
    let input;
    if (q.type === "mcq" || q.type === "select") {
      const multi = q.type === "select", look = choiceLook(q, rich);
      input = h("div", { class: `exam-choices ${look.cls}` }, q.choices.map((c, i) => {
        const checked = multi ? (answers[q.id] || []).includes(c) : answers[q.id] === c;
        return h("label", { class: "exam-choice" },
          h("input", { type: multi ? "checkbox" : "radio", name: q.id, checked, onchange: (e) => {
            if (multi) { const set = new Set(answers[q.id] || []); e.target.checked ? set.add(c) : set.delete(c); answers[q.id] = [...set]; }
            else answers[q.id] = c;
            save();
          } }),
          h("span", { class: "key" }, String.fromCharCode(65 + i)), look.body(c));
      }));
    } else {
      const long = q.type === "long";
      input = h(long || q.type === "short" ? "textarea" : "input", {
        class: `input${long ? " mono" : ""}`, rows: long ? 9 : 3, type: q.type === "numeric" ? "text" : null, "aria-label": `Answer to question ${num}`,
        placeholder: q.type === "numeric" ? "A number or fraction" : long ? "Show your work…" : "Your answer", spellcheck: long ? "false" : null,
      });
      input.value = answers[q.id] || "";
      input.addEventListener("input", () => { answers[q.id] = input.value; save(); });
    }
    return h("article", { class: "exam-q", id: `q-${q.id}` },
      h("header", {}, h("span", { class: "q-num" }, `${num}.`), h("span", { class: "q-pts" }, `${q.points} pt${q.points === 1 ? "" : "s"}${q.type === "select" ? ", select all that apply" : ""}`), flag),
      h("div", { class: "q-prompt" }, rich(q.prompt)), input);
  }

  const showTime = () => {
    const left = Math.max(0, deadline - Date.now());
    const m = Math.floor(left / 60000), sec = Math.floor((left % 60000) / 1000);
    timer.textContent = `${m}:${String(sec).padStart(2, "0")}`;
    timer.classList.toggle("low", left < 5 * 60000);
    if (left <= 0) { clearInterval(tick); submit(true); }
  };
  const tick = setInterval(showTime, 500);
  if (deadline > Date.now()) showTime();
  const prev = cleanup;
  cleanup = () => { clearInterval(tick); prev?.(); };

  let submitting = false;
  async function submit(auto) {
    if (submitting) return;
    const blank = qs.length - qs.filter((q) => { const a = answers[q.id]; return Array.isArray(a) ? a.length : String(a ?? "").trim(); }).length;
    if (!auto && !await ask({ title: "Submit the exam?", body: blank ? `${blank} question${blank > 1 ? "s are" : " is"} still blank.` : "Every question has an answer.", yes: "Submit", no: "Keep working" })) return;
    if (submitting) return; // time ran out while that was open
    document.querySelector("dialog.ask")?.close("no");
    submitting = true;
    clearInterval(tick);
    root.replaceChildren(h("div", { class: "grading", role: "status" }, plotter(), h("div", {},
      h("h2", {}, auto ? "Time's up. Grading your answers" : "Grading your answers"), h("p", { class: "muted elapsed" }, "Written answers are graded by Claude against the rubric."))));
    try {
      const { job } = await api(`/api/exams/${exam.id}/submit`, { method: "POST", body: { answers, started } });
      const attempt = await waitJob(job, (t) => { const el = root.querySelector(".elapsed"); if (el) el.textContent = `${t}s. Written answers are graded by Claude against the rubric.`; });
      for (const k of ["started", "answers", "flags"]) { try { localStorage.removeItem(`${key}.${k}`); } catch {} }
      if (ctx?.planId) await api(`/api/plans/${ctx.planId}/sessions/${ctx.sid}/done`, { method: "POST", body: { done: true } }).catch(() => {});
      loadPlans();
      examResults(root, exam, attempt);
    } catch (e) {
      submitting = false;
      root.replaceChildren(problem("Your exam wasn't graded", `${e.message}. Your answers are saved.`, () => submit(true), "Try grading again"));
    }
  }
}

// answers that were pictures, as the pictures that were picked, with their words
function seen(q, picked) {
  const pics = picturesOf(q), all = [picked].flat().filter((c) => pics?.has(c));
  return all.length ? h("div", { class: "pics-seen" }, all.map((c) => h("figure", {}, pictureEl(pics.get(c)), h("figcaption", {}, rich(c))))) : null;
}

async function examResults(root, examLite, attempt) {
  const exam = await api(`/api/exams/${examLite.id}?reveal=true`);
  let index = {};
  if (exam.plan_id) { try { index = (await api(`/api/plans/${exam.plan_id}`)).lesson_index || {}; } catch {} }
  const pct = attempt.total ? Math.round((attempt.score / attempt.total) * 100) : 0;
  const used = attempt.started ? Math.round((new Date(attempt.submitted) - new Date(attempt.started)) / 60000) : null;
  let n = 0;
  root.replaceChildren(h("div", { class: "exam-results" },
    h("div", { class: "score" }, h("strong", {}, `${pct}%`), h("span", { class: "muted" }, `${attempt.score} of ${attempt.total} points${used != null ? `, in ${used} of ${exam.minutes} minutes` : ""}`)),
    h("p", { class: "lede" }, pct >= 85 ? "Ready. Keep your reviews going until the exam." : pct >= 70 ? "Close. Redo the lessons for your weakest topics below, then do your reviews." : "Not there yet. Work the guided problems for the weak topics below before the exam."),
    h("h2", {}, "By topic, weakest first"),
    topicTable(attempt.results, index),
    h("h2", {}, "Every question"),
    exam.sections.map((sec) => h("section", {}, h("h3", {}, sec.title), sec.questions.map((q) => {
      n++;
      const r = attempt.results[q.id] || {};
      const given = attempt.answers[q.id];
      return h("article", { class: `exam-q graded ${r.awarded >= q.points ? "ok" : r.awarded > 0 ? "part" : "miss"}` },
        h("header", {}, mark(r.awarded >= q.points ? "right" : r.awarded > 0 ? "shown" : "wrong"), h("span", { class: "q-num" }, `${n}.`), h("span", { class: "q-pts" }, `${r.awarded ?? 0} of ${q.points}`)),
        h("div", { class: "q-prompt" }, rich(q.prompt)),
        h("div", { class: "q-answer" }, h("span", { class: "muted small" }, "Your answer"), h("div", { class: "given" }, seen(q, given) || (Array.isArray(given) ? given.join("; ") || "Left blank" : given || "Left blank"))),
        r.awarded < q.points ? h("div", { class: "q-answer" }, h("span", { class: "muted small" }, "Answer"), seen(q, q.answer) || rich(Array.isArray(q.answer) ? q.answer.join("; ") : q.answer)) : null,
        r.feedback ? h("div", { class: "fb shown" }, rich(r.feedback)) : null,
        q.explanation ? h("p", { class: "muted small" }, rich(q.explanation)) : null);
    }))),
    h("div", { class: "row gap" }, h("button", { class: "btn", onclick: () => viewExam(exam.id) }, "Retake"),
      exam.plan_id ? h("a", { class: "btn", href: `#/plan/${exam.plan_id}` }, "Back to the plan") : null)));
}

boot().catch((e) => setMain(problem("engram couldn't start", `${e.message}. Check that the engram server is running, then reload.`, () => location.reload(), "Reload")));
