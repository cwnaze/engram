import { Stage } from "./stage.js";
import { Narrator } from "./narrator.js";
import { runVideo } from "./video.js";
import { mathReady } from "./motion.js";
import { toSpeech } from "./speech.js";
import { api, waitJob, h, toast, checkLocal, shuffle, rich, THEMES, applyTheme, themeFonts } from "./util.js";

const narrator = new Narrator();
const main = document.getElementById("main");
const state = { status: null, tree: [], lessons: [], plans: [], jobs: [], filter: "", open: new Set(JSON.parse(safeGet("open") || "[]")) };
let cleanup = () => {};

// The sidebar's width (drag its right edge; double-click resets) and the split of its three
// sections (drag a divider between two; double-click makes them equal again), remembered here.
// the video look: "night" (dark, serif, glowing pastels) or "paper" (light, sans); videos only
// the theme styles the app and the videos together (and the MP4 an export renders)
function videoTheme() { return THEMES[safeGet("vtheme")] ? safeGet("vtheme") : "night"; }
// light or dark, remembered per theme (switching Notebook to dark leaves Night as it was)
function themeMode(t = videoTheme()) { const m = safeGet(`vmode.${t}`); return m === "light" || m === "dark" ? m : THEMES[t].mode; }
function setVideoTheme(t) { safeSet("vtheme", applyTheme(t, themeMode(t))); }
function setThemeMode(m) { safeSet(`vmode.${videoTheme()}`, m); applyTheme(videoTheme(), m); }
// what an export renders in: the theme and its mode
const exportTheme = () => `${videoTheme()}-${themeMode()}`;
applyTheme(videoTheme(), themeMode());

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

  // Plans, Lessons and Notes: one list at a time, full height, remembered
  for (const tab of side.querySelectorAll(".side-tab")) tab.addEventListener("click", () => setTab(tab.dataset.tab));
  side.querySelector(".side-tabs").addEventListener("keydown", (e) => {
    const tabs = [...side.querySelectorAll(".side-tab:not([hidden])")];
    const i = tabs.findIndex((t) => t.dataset.tab === state.tab);
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault(); const next = tabs[(i + step + tabs.length) % tabs.length]; setTab(next.dataset.tab); next.focus();
  });
  setTab(safeGet("side.tab") || "lessons", false);
}

const TAB_HINT = { plans: "Filter plans…", lessons: "Filter lessons…", notes: "Filter notes…" };
function setTab(tab, remember = true) {
  if (tab === "plans" && !state.plans.length) tab = "lessons";
  state.tab = tab;
  if (remember) safeSet("side.tab", tab);
  document.querySelectorAll(".side-tab").forEach((t) => {
    const on = t.dataset.tab === tab;
    t.classList.toggle("on", on); t.setAttribute("aria-selected", String(on)); t.tabIndex = on ? 0 : -1;
  });
  document.querySelectorAll(".side-panel").forEach((p) => { p.hidden = p.dataset.panel !== tab; });
  const search = document.getElementById("search");
  search.placeholder = TAB_HINT[tab];
  document.getElementById("import-lessons").hidden = tab === "notes";
}

// a lesson's three phases as a small ring: empty, a third, two thirds, then a check
function progressRing(n) {
  if (n >= 3) return h("span", { class: "ring done", title: "All three phases done", "aria-label": "Done", html: '<svg viewBox="0 0 16 16"><circle cx="8" cy="8" r="7"/><path d="m5 8.3 2.1 2.1L11.2 6"/></svg>' });
  const c = 2 * Math.PI * 6;
  return h("span", { class: "ring", title: `${n} of 3 phases done`, "aria-label": `${n} of 3 phases done`,
    html: `<svg viewBox="0 0 16 16"><circle class="track" cx="8" cy="8" r="6"/>${n ? `<circle class="arc" cx="8" cy="8" r="6" stroke-dasharray="${(c * n / 3).toFixed(2)} ${c.toFixed(2)}" transform="rotate(-90 8 8)"/>` : ""}</svg>` });
}

// what's open, marked in the sidebar: the nav item, and the lesson, plan or note link
function markActive() {
  const parts = location.hash.replace(/^#\/?/, "").split("/");
  const nav = !parts[0] ? "home" : parts[0] === "review" ? "review" : "";
  document.querySelectorAll(".nav-item").forEach((a) => a.classList.toggle("active", a.dataset.nav === nav));
  const here = parts[1] ? `#/${parts[0]}/${parts[1]}` : "";
  document.querySelectorAll("#lesson-list a, #plan-list a").forEach((a) => a.classList.toggle("active", !!here && a.getAttribute("href") === here));
}

// the player's music choice for videos and for shorts (null: not chosen, so each kind's default)
const musicChoice = () => { const v = (k) => { const x = safeGet(k); return x === null ? null : x === "1"; }; return { music: v("music"), music_shorts: v("music.short") }; };
function safeGet(k) { try { return localStorage.getItem(`engram.${k}`); } catch { return null; } }
function safeSet(k, v) { try { localStorage.setItem(`engram.${k}`, v); } catch {} }

const PHASES = [
  { key: "visualize", n: 1, label: "See it", blurb: "Narrated motion graphics" },
  { key: "guided", n: 2, label: "Do it with me", blurb: "Step-by-step with a coach" },
  { key: "practice", n: 3, label: "On your own", blurb: "Spaced retrieval practice" },
];

// ---------------------------------------------------------------- boot + sidebar

async function boot() {
  state.status = await api("/api/status");
  // "voice.provider" (not the old "voice" key) so the better default is picked up once Kokoro is installed
  narrator.provider = state.status.tts.includes(safeGet("voice.provider")) ? safeGet("voice.provider") : state.status.tts_default;
  narrator.gender = safeGet("voice.gender") === "male" ? "male" : "female";
  for (const p of ["voicestudio", "qwen"]) narrator.voices[p] = safeGet(`voice.${p}`) || "";
  // what reads a line VoiceStudio hasn't rendered yet: the quickest good local voice
  narrator.fast = ["qwen", "kokoro"].find((p) => state.status.tts.includes(p)) || "browser";
  warmVoice();
  let missedAt = 0;
  narrator.onMissing = () => {
    if (Date.now() - missedAt < 60000) return;
    missedAt = Date.now();
    toast(`Some lines aren't rendered in ${voiceName() || "this voice"} yet, so ${VOICE_NAMES[narrator.fast].split(" (")[0]} reads them for now.`, 3600);
  };
  // unless a speed was picked, the player matches the exported video's (a touch faster than 1×)
  narrator.rate = Number(safeGet("rate")) || voiceSpeed();
  renderStatus();
  setupSidebar();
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
  document.getElementById("search").addEventListener("input", (e) => { state.filter = e.target.value.toLowerCase(); renderTree(); renderLessonList(); renderPlanList(); });
  document.addEventListener("voicechange", renderStatus);
  window.addEventListener("hashchange", route);
  route();
}

async function loadTree() {
  if (state.status?.setup) { state.tree = []; document.getElementById("tree").replaceChildren(h("p", { class: "muted small pad" }, "Set up your vault to see your notes.")); return; }
  try { state.tree = await api("/api/vault/tree"); }
  catch (e) { state.tree = []; document.getElementById("tree").replaceChildren(h("p", { class: "muted small" }, e.message)); return; }
  renderTree();
}

async function loadLessons() {
  state.lessons = await api("/api/lessons");
  renderLessonList();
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
      errors.push(`${file.name} — ${e instanceof SyntaxError ? "Invalid JSON." : e.message}`);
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
    h("div", { class: "foot-row" },
      h("select", { class: "foot-select", "aria-label": "Theme", title: "Theme", onchange: (e) => { setVideoTheme(e.target.value); renderStatus(); route(); } },
        Object.entries(THEMES).map(([k, t]) => h("option", { value: k, selected: k === videoTheme() }, `${t.name} theme`))),
      modeButton(),
      h("a", { class: "ctl foot-icon", href: "#/settings", title: "Settings", "aria-label": "Settings", html: GEAR })),
    h("div", { class: "foot-status" },
      footDot("#/setup", s.vault_ok && !s.setup, s.setup ? "Set up vault" : s.vault_ok ? s.vault_name : "Vault missing", `${s.vault || "No vault yet"} · change how engram reads it`),
      s.secretary?.connected ? footDot(null, true, "Calendar", "Secretary calendar connected") : null,
      footDot("#/settings", s.llm !== "none", llm, s.llm === "none" ? "Set up a model in Settings" : `${llm}${s.model ? ` · ${s.model}` : ""} · change in Settings`)),
  );
}

// the theme's light / dark switch: shows the mode it switches to
// the footer's icons: one family on a 24-unit grid with a 2-unit round stroke
const GEAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/></svg>';
const STOP_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect class="solid" x="6" y="6" width="12" height="12" rx="2"/></svg>';
const SUN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>';
const MOON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/></svg>';
function modeButton() {
  const dark = themeMode() === "dark";
  return h("button", { class: "ctl foot-icon mode-switch", type: "button", title: dark ? "Light mode" : "Dark mode",
    "aria-label": dark ? "Switch to light mode" : "Switch to dark mode", html: dark ? SUN : MOON,
    onclick: () => { setThemeMode(dark ? "light" : "dark"); renderStatus(); route(); } });
}

function footDot(href, ok, label, title) {
  return h(href ? "a" : "span", { class: "foot-dot", href, title }, h("span", { class: `dot ${ok ? "ok" : "bad"}` }), h("span", { class: "truncate" }, label));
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

// Qwen3-TTS loads its model on first use (a few seconds): start that as soon as it's picked.
function warmVoice() {
  if (narrator.provider === "qwen") api("/api/tts/qwen/warm", { method: "POST", body: { voice: narrator.voice } }).catch(() => {});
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
const SHORT = { elevenlabs: "ElevenLabs", voicestudio: "VoiceStudio", qwen: "Qwen", kokoro: "Kokoro", say: "macOS", browser: "Browser" };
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

const VOICE_NAMES = { elevenlabs: "ElevenLabs", voicestudio: "VoiceStudio (free, local)", qwen: "Qwen3-TTS (free, local)", kokoro: "Kokoro (free, open source)", say: "macOS voice (free)", browser: "Browser voice (free)" };

function renderTree() {
  const el = document.getElementById("tree");
  const f = state.filter;
  const groups = state.tree.map((g) => {
    const notes = g.notes.filter((n) => !f || n.name.toLowerCase().includes(f) || g.label.toLowerCase().includes(f));
    if (f && !notes.length) return null;
    const isOpen = f || state.open.has(g.key);
    return h("div", { class: `group${isOpen ? " open" : ""}` },
      h("button", { class: "group-head", "aria-expanded": String(!!isOpen), onclick: () => {
        state.open.has(g.key) ? state.open.delete(g.key) : state.open.add(g.key);
        safeSet("open", JSON.stringify([...state.open])); renderTree();
      } }, h("span", { class: "chev" }, "›"), h("span", { class: "truncate" }, g.label), h("span", { class: "count" }, notes.length)),
      isOpen ? h("ul", {}, [
        g.hub ? h("li", {}, noteLink(g.hub, "hub")) : null,
        ...notes.map((n) => h("li", {}, noteLink(n.name, n.type))),
      ]) : null);
  });
  el.replaceChildren(...groups.filter(Boolean));
}

function noteLink(name, type) {
  const active = decodeURIComponent(location.hash) === `#/note/${name}`;
  return h("a", { href: `#/note/${encodeURIComponent(name)}`, class: `note-link t-${type}${active ? " active" : ""}`, title: name }, name);
}

function renderLessonList() {
  const el = document.getElementById("lesson-list");
  const due = state.lessons.reduce((a, l) => a + (l.srs?.due || 0), 0);
  document.getElementById("review-count").textContent = due ? String(due) : "";
  if (!state.lessons.length) { el.replaceChildren(h("p", { class: "muted small pad" }, "Open a note in Notes to make your first lesson.")); return; }
  const shown = state.lessons.filter((l) => !l.short_of && (!state.filter || l.title.toLowerCase().includes(state.filter)));
  if (!shown.length) { el.replaceChildren(h("p", { class: "muted small pad" }, "No lessons match.")); return; }
  el.replaceChildren(...shown.map((l) =>
    h("a", { class: "lesson-link", href: `#/lesson/${l.id}`, title: l.title },
      h("span", { class: "truncate" }, l.title),
      l.youtube ? h("span", { class: "yt-tag" }, "YouTube") : progressRing(PHASES.filter((p) => l.done.includes(p.key)).length))));
  markActive();
}

// ---------------------------------------------------------------- jobs in progress

// Lessons and units keep generating on the server whatever page is open; the sidebar shows them
// with a progress bar, and announces each one when it's ready.
const jobSeen = new Map();
let jobTimer = null;

function progressBar(pct, running = true) {
  return h("div", { class: `progress${running ? " running" : ""}`, role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": pct },
    h("i", { style: `width: ${Math.max(3, pct)}%` }));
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
  if (finished) await Promise.all([loadLessons(), loadPlans()]);
  renderJobs();
  document.dispatchEvent(new CustomEvent("jobs"));
  if (state.jobs.some((j) => j.status === "running")) jobTimer = setTimeout(watchJobs, 3000);
}

function jobHref(j) {
  if (j.plan) return `#/plan/${j.plan}`;
  if (j.lesson) return `#/lesson/${j.lesson}`;
  if (j.status === "done" && j.result?.id) return `#/lesson/${j.result.id}`;
  return `#/note/${encodeURIComponent(j.note)}`;
}

const fmtElapsed = (s) => (s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`);

function jobStage(j) {
  if (j.status === "done") return "Ready";
  if (j.status === "error") return "Failed";
  if (j.lessons_total) return `${j.lessons_ready} of ${j.lessons_total} lessons ready${/paused/.test(j.stage) ? " · paused for the usage limit" : ""}`;
  return `${j.stage || "Starting"} · ${fmtElapsed(j.elapsed)}`;
}

function renderJobs() {
  const shown = state.jobs.filter((j) => j.status === "running" || j.status === "error");
  document.getElementById("jobs-section").hidden = !shown.length;
  document.getElementById("job-list").replaceChildren(...shown.map((j) =>
    h("a", { class: `lesson-link job-link st-${j.status}`, href: jobHref(j) },
      h("span", { class: "job-top" }, h("span", { class: "truncate" }, j.title), h("span", { class: "muted small" }, j.status === "running" ? `${j.progress}%` : "")),
      j.status === "running" ? progressBar(j.progress, !/paused/.test(j.stage)) : null,
      h("span", { class: "muted small truncate job-stage" }, jobStage(j)),
      // the usage limit was reset early: stop waiting and carry on from what's saved
      j.status === "running" && /paused for the usage limit/.test(j.stage) ? h("button", { class: "btn ghost small job-wake", title: "Your usage limit was reset: carry on now", onclick: async (e) => {
        e.preventDefault(); e.stopPropagation();
        await api("/api/jobs/wake", { method: "POST" }).catch(() => {});
        toast("Resuming.");
        watchJobs();
      } }, "Resume now") : null,
      j.status === "error" ? h("button", { class: "job-dismiss", "aria-label": "Dismiss", title: "Dismiss", onclick: async (e) => {
        e.preventDefault(); e.stopPropagation();
        await api(`/api/jobs/${j.id}`, { method: "DELETE" }).catch(() => {});
        watchJobs();
      } }, "✕") : null)));
}

// ---------------------------------------------------------------- vault setup

// The first thing a new install shows (and "Vault" after): pick the vault, let engram work out how
// it's organized from its structure (folders, frontmatter, headings, links; never what the notes
// say), choose what to include, adjust how it reads the vault, save. Every change previews live.
async function viewSetup() {
  let info;
  try { info = await api("/api/setup"); } catch (e) { return setMain(h("p", { class: "error" }, e.message)); }
  const first = !info.saved;
  const here = location.hash;
  let profile = info.profile ? structuredClone(info.profile) : null;
  let pv = null; // what `profile` makes of the vault
  let dirty = false;

  let phase = profile ? "loading" : "empty"; // empty (nothing analyzed) · loading · ready · error
  let problem = "";
  let choosing = !profile; // step 1 shows the vault picker, else a one-line summary of the vault in use
  const fill = (r) => ({ list: [], folders: [], keys: [], types: [], lecture_examples: [], unit_examples: [], ...r });

  const path = h("input", { class: "input", type: "text", placeholder: "/Users/you/Documents/My Vault", spellcheck: "false",
    value: profile?.vault || "", "aria-label": "Vault folder", onkeydown: (e) => { if (e.key === "Enter") analyze(); } });
  const go = h("button", { class: "btn", onclick: () => analyze() }, "Analyze");
  const working = h("div", { class: "setup-working" });
  const vaultEl = h("div", { class: "panel setup-step" });
  const includeEl = h("div", { class: "panel setup-step", id: "setup-include" });
  const rulesEl = h("div", { class: "panel setup-step", id: "setup-rules" });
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
          h("span", { class: "vault-icon", "aria-hidden": "true" }),
          h("span", { class: "vault-text" }, h("strong", {}, name(profile.vault)), h("span", { class: "muted small truncate", title: profile.vault }, prettyPath(profile.vault))),
          h("button", { class: "btn ghost small", disabled: phase === "loading", onclick: () => analyze(profile.vault) }, "Analyze again"),
          h("button", { class: "btn ghost small", onclick: () => { choosing = true; drawVault(); } }, "Change")),
        working);
      return;
    }
    const known = info.known;
    if (known.includes(path.value)) path.value = ""; // it has a card: the field is for somewhere else
    vaultEl.replaceChildren(
      stepHead(1, "Choose your vault", known.length ? "Pick one of the vaults Obsidian has opened on this computer, or point engram at another folder." : "The folder your Obsidian vault lives in."),
      known.length ? h("div", { class: "vault-cards" }, known.map((k) => h("button", {
        class: `vault-card${profile?.vault === k ? " on" : ""}`, type: "button", title: k, onclick: () => analyze(k),
      }, h("span", { class: "vault-icon", "aria-hidden": "true" }),
        h("span", { class: "vault-text" }, h("strong", {}, name(k)), h("span", { class: "muted small truncate" }, prettyPath(k)))))) : null,
      h("div", { class: "vault-other" }, h("span", { class: "muted small" }, known.length ? "Somewhere else?" : "Folder"),
        h("div", { class: "row gap vault-path" }, path, go)),
      profile ? h("button", { class: "linkish", onclick: () => { choosing = false; drawVault(); } }, "Keep the current vault") : null,
      working);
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
    } catch (e) { phase = profile ? "ready" : "error"; problem = e.message; if (!pv) phase = "error"; toast(e.message, 6000); }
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
      phase === "loading" && n === 2 ? h("div", { class: "setup-loading" }, h("div", { class: "orbit", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
        h("div", {}, h("strong", {}, "Reading how your vault is organized…"), h("p", { class: "muted small" }, "Folders, frontmatter, headings and links only, never what your notes say. ", h("span", { class: "elapsed" }))))
      : phase === "error" && n === 2 ? h("p", { class: "error-text" }, `Couldn't read the vault: ${problem}`) : null);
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
      h("div", { class: "stats" }, stat(pv.groups, pv.groups === 1 ? "group" : "groups"), stat(pv.notes, "notes"), stat(pv.units, "units"), stat(pv.lecture_notes, "split by lecture")),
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

  setMain(h("section", { class: "lesson setup-view" },
    h("header", { class: "lesson-head" }, h("div", {},
      h("h1", { class: "display sm" }, first ? "Set up your vault" : "Your vault"),
      h("p", { class: "muted" }, first ? "engram turns your Obsidian notes into lessons, organized the way you already organize them."
        : "Changes save as you make them."))),
    vaultEl, includeEl, rulesEl, finish));
  drawAll();
  if (profile) {
    try { const r = await api("/api/setup/preview", { method: "POST", body: { profile } }); pv = fill(r.preview); profile = r.profile; phase = "ready"; }
    catch (e) { phase = "error"; problem = e.message; }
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
        list.map((v, i) => h("span", { class: "chip-tag" }, v, h("button", { type: "button", "aria-label": `Remove ${v}`, onclick: () => { list.splice(i, 1); commit(); } }, "×"))),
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
        if (!confirm(p.video_id ? `Delete "${p.title}" from YouTube and the schedule?` : `Take "${p.title}" off the schedule?`)) return;
        try { await api(`/api/youtube/posts/${p.id}`, { method: "DELETE" }); onChange(); } catch (e) { toast(e.message, 5000); }
      } }, p.video_id ? "Delete" : "Remove") : null))));
}

// ---------------------------------------------------------------- settings

// Everything engram reads from .env, editable here: voices and their keys, model backends, generation.
// Saved to .env; most changes apply at once, the rest (marked) when engram restarts.
const BACKEND_NAMES = { cli: "Claude Code", api: "Claude API", codex: "Codex", agy: "Antigravity", openai: "OpenAI-compatible server" };
const PLAY_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path class="solid" d="M8 5.6v12.8a1 1 0 0 0 1.53.85l10.2-6.4a1 1 0 0 0 0-1.7L9.53 4.75A1 1 0 0 0 8 5.6z"/></svg>';

// Settings in four pages; a provider that isn't set up folds away with its status
const SETTING_GROUPS = [
  { id: "voice", title: "Voice", sections: ["voice", "elevenlabs", "voicestudio", "local"] },
  { id: "models", title: "Models", sections: ["llm", "routes", "openai", "other-models"] },
  { id: "generation", title: "Generation", sections: ["generation"] },
  { id: "youtube", title: "YouTube", sections: ["youtube"] },
  { id: "advanced", title: "Advanced", sections: ["server"] },
];

async function viewSettings(tab) {
  // back from Google's sign-in: #/settings/youtube?yt=connected (or the reason it didn't work)
  const [tabName, query] = (tab || "").split("?");
  tab = tabName;
  const ytResult = new URLSearchParams(query || "").get("yt");
  if (ytResult) {
    history.replaceState(null, "", "#/settings/youtube");
    toast(ytResult === "connected" ? "Your YouTube channel is connected." : ytResult === "cancelled" || ytResult === "access_denied" ? "YouTube wasn't connected." : ytResult, 6000);
  }
  let info;
  try { info = await api("/api/settings"); } catch (e) { return setMain(h("p", { class: "error" }, e.message)); }
  let yt = tab === "youtube" ? await api("/api/youtube").catch(() => null) : null;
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
        f.options.map((o) => h("option", { value: o, selected: o === (current || f.default) }, o + (o === f.default ? " (default)" : ""))));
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
    if (s.id === "local") { const on = ["qwen", "kokoro", "say"].filter((p) => a.tts.includes(p)); return on.length ? ["ok", on.map((p) => VOICE_NAMES[p].split(" (")[0].replace(/ voice$/, "")).join(", ")] : ["off", "None installed"]; }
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
      s.link ? h("a", { class: "set-link", href: s.link, target: "_blank", rel: "noopener" }, s.id === "elevenlabs" ? "Get an API key" : "Website") : null);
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
        if (!confirm("Disconnect this channel? Posts already on YouTube stay scheduled; waiting uploads wait until you connect again.")) return;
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
      h("p", { class: "set-intro" }, "Each upload takes the next free slot of its kind. A video's shorts always come after the video, so the link in each short works on day one. Times are this computer's time zone."),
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
        : h("p", { class: "set-intro" }, "Nothing scheduled. Open a YouTube video and press Publish to YouTube."),
      done.length ? [h("h3", { class: "yt-sub" }, "Recently live"), postList(done, { onChange: ytReload })] : null);
  }

  function draw() {
    panels.clear();
    const group = SETTING_GROUPS.find((g) => g.id === tab) || SETTING_GROUPS[0];
    const list = group.sections.map((id) => info.sections.find((x) => x.id === id)).filter(Boolean)
      .map((s) => { const el = section(s); panels.set(s.id, el); return el; });
    setMain(h("section", { class: "settings-view" },
      h("header", { class: "settings-top" }, h("h1", { class: "display sm" }, "Settings"),
        h("p", { class: "muted" }, "Changes save as you make them.")),
      h("div", { class: "settings-layout" },
        h("nav", { class: "settings-nav", "aria-label": "Settings pages" },
          SETTING_GROUPS.map((g) => h("a", { href: `#/settings/${g.id}`, class: g === group ? "active" : "", "aria-current": g === group ? "page" : null }, g.title)),
          h("a", { href: "#/setup", class: "nav-out" }, "Vault setup")),
        h("div", { class: "settings-pane" }, list,
          group.id === "youtube" && yt ? [ytSchedule(), ytQueue()] : null,
          group.id === "advanced" ? h("p", { class: "set-note env-file" }, "Saved to ", h("code", {}, info.env_file)) : null))));
  }
  draw();
  if (panels.has("elevenlabs") && elKeySet()) loadVoices();
  cleanup = () => { if (preview) preview.pause(); };
}

// ---------------------------------------------------------------- routing

function route() {
  cleanup(); cleanup = () => {};
  narrator.stop();
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  markActive();
  const tab = { note: "notes", lesson: "lessons", plan: "plans", session: "plans" }[parts[0]];
  if (tab && tab !== state.tab && !(tab === "plans" && !state.plans.length)) setTab(tab, false);
  document.querySelectorAll(".note-link").forEach((a) => a.classList.toggle("active", a.getAttribute("href") === location.hash));
  if (parts[0] === "note" && parts[1]) return viewNote(parts.slice(1).join("/"));
  if (parts[0] === "lesson" && parts[1]) return viewLesson(parts[1], parts[2] || "", parts[3] === "in" ? { planId: parts[4], sid: parts[5] } : null);
  if (parts[0] === "review") return viewReview();
  if (parts[0] === "settings") return viewSettings(parts[1]);
  if (parts[0] === "setup" || state.status?.setup) return viewSetup();
  if (parts[0] === "plan" && parts[1]) return viewPlan(parts[1]);
  if (parts[0] === "session" && parts[1] && parts[2]) return viewSession(parts[1], parts[2]);
  if (parts[0] === "exam" && parts[1]) return viewExam(parts[1], parts[2]);
  return viewHome();
}

// A new page starts at the top; the same page redrawing itself (a live progress refresh) keeps the
// reader where they scrolled.
let shownHash = null;
function setMain(...kids) {
  const same = shownHash === location.hash, y = main.scrollTop;
  main.replaceChildren(...kids);
  main.scrollTop = same ? y : 0;
  shownHash = location.hash;
}

// ---------------------------------------------------------------- home

function viewHome() {
  const due = state.lessons.reduce((a, l) => a + (l.srs?.due || 0), 0);
  setMain(h("section", { class: "home" },
    h("h1", { class: "display" }, "Learn it so it ", h("em", {}, "sticks"), "."),
    h("p", { class: "lede" }, "Choose any note from your vault. Engram turns it into a short lesson in three phases."),
    h("ol", { class: "phase-cards" }, PHASES.map((p) => h("li", { class: `phase-card p${p.n}` },
      h("span", { class: "phase-n" }, p.n), h("strong", {}, p.label), h("span", {}, p.blurb)))),
    todayPanel(),
    due ? h("a", { class: "btn primary", href: "#/review" }, `Review ${due} due card${due === 1 ? "" : "s"}`) : null,
    state.lessons.length ? h("div", { class: "lesson-grid" }, h("h2", {}, "Your lessons"), state.lessons.filter((l) => !l.short_of).map(lessonCard)) : null,
  ));
}

function lessonCard(l) {
  return h("a", { class: "lesson-card", href: `#/lesson/${l.id}` },
    h("strong", {}, l.title), h("span", { class: "muted card-summary" }, l.summary),
    h("span", { class: "card-foot" },
      l.youtube ? h("span", { class: "yt-tag" }, "YouTube") : progressRing(PHASES.filter((p) => l.done.includes(p.key)).length),
      h("span", { class: "muted small truncate card-source", title: l.source_note || "" }, l.source_note || ""),
      l.srs?.due ? h("span", { class: "due-pill", title: `${l.srs.due} review card${l.srs.due === 1 ? "" : "s"} due` }, `${l.srs.due} due`) : null));
}

// ---------------------------------------------------------------- note → lesson

async function viewNote(name) {
  setMain(h("div", { class: "loading" }, "Opening note…"));
  let note;
  try { note = await api(`/api/vault/note?name=${encodeURIComponent(name)}`); }
  catch (e) { return setMain(h("p", { class: "error" }, e.message)); }

  // A note holding lectures (## L1, ## L2 …) is a module: one lesson by default (its class's unit
  // has it as one lesson too), or split into a unit of a lesson per lecture plus a unit test.
  const UNIT = "\u0000unit";
  const n = note.lectures.length;
  let section = "";
  const existing = state.lessons.filter((l) => l.source_note === name);
  const focus = h("input", { type: "text", placeholder: "Optional: anything to focus on, e.g. \"sift-up with duplicates\"", class: "input" });
  // what to make: a full lesson, its questions only, or just a video to publish on YouTube
  const make = makeSelect(() => label());
  const narr = narratorSelect();
  const label = () => {
    go.textContent = section === UNIT ? "Make unit" : make.value === "youtube" ? "Make video" : "Make lesson";
  };
  const sectionList = h("div", { class: "sections", role: "radiogroup", "aria-label": "What to learn" },
    sectionOption("", n ? "One lesson on the whole note" : "The whole note", "Claude picks the core idea", true),
    n ? sectionOption(UNIT, "Split it into a unit", `${n} lessons, one per lecture, then a unit test`, false) : null,
    note.sections.map((s) => sectionOption(s.title, s.title, `${s.lines} lines`, false, s.level)));
  function sectionOption(value, title, sub, checked, level = 2) {
    return h("label", { class: `section-opt lvl${level}` },
      h("input", { type: "radio", name: "section", value, checked, onchange: () => { section = value; label(); } }),
      h("span", {}, title), h("span", { class: "muted small" }, sub));
  }

  const go = h("button", { class: "btn primary", onclick: async () => {
    go.disabled = true;
    if (section === UNIT) {
      try {
        const { plan } = await api("/api/units", { method: "POST", body: { note: name, focus: focus.value, make: make.value, video: make.value !== "questions", generate: false, narrator: narr?.value || "" } });
        await loadPlans(); watchJobs();
        location.hash = `#/plan/${plan}`;
      } catch (e) { toast(e.message); go.disabled = false; }
      return;
    }
    try {
      const { job } = make.value === "youtube"
        ? await api("/api/youtube", { method: "POST", body: { note: name, section, focus: focus.value, narrator: narr?.value || "" } })
        : await api("/api/lessons", { method: "POST", body: { note: name, section, focus: focus.value, video: make.value !== "questions", narrator: narr?.value || "" } });
      jobSeen.set(job, "running");
      await watchJobs();
      showJob(job);
    } catch (e) {
      panel.replaceChildren(h("p", { class: "error" }, e.message), h("button", { class: "btn", onclick: () => viewNote(name) }, "Try again"));
    }
  } }, section === UNIT ? "Make unit" : "Make lesson");
  label();

  const panel = note.units ? hubPanel(name, note.units) : h("div", { class: "panel" },
    h("h3", {}, "What should this lesson cover?"), sectionList, focus, h("div", { class: "row gap" }, go, make, narr));

  // A lesson from this note that's generating: follow it here (it keeps going if you leave).
  const here = location.hash;
  function showJob(id) {
    const draw = () => {
      if (location.hash !== here) return document.removeEventListener("jobs", draw);
      const j = state.jobs.find((x) => x.id === id);
      if (!j) return;
      if (j.status === "done") {
        document.removeEventListener("jobs", draw);
        return panel.replaceChildren(h("div", { class: "gen-progress" }, h("strong", {}, `Ready: ${j.result?.title || j.title}`),
          h("a", { class: "btn primary", href: `#/lesson/${j.result.id}` }, "Start the lesson")));
      }
      if (j.status === "error") {
        document.removeEventListener("jobs", draw);
        return panel.replaceChildren(h("p", { class: "error" }, j.error), h("button", { class: "btn", onclick: () => viewNote(name) }, "Try again"));
      }
      panel.replaceChildren(h("div", { class: "gen-progress" },
        h("div", { class: "orbit", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
        h("strong", {}, `Making “${j.title}”… ${j.progress}%`),
        progressBar(j.progress, !/paused/.test(j.stage)),
        h("span", { class: "muted" }, jobStage(j)),
        h("span", { class: "muted small" }, "Usually 5–15 minutes. It keeps going if you open other pages; the sidebar shows its progress.")));
    };
    document.addEventListener("jobs", draw);
    draw();
  }
  const meta = note.meta || {};
  setMain(h("section", { class: "note-view" },
    h("div", { class: "eyebrow" }, [meta.course, meta.certification, meta.module, meta.type].filter(Boolean).join(" · ").toUpperCase()),
    h("h1", { class: "display sm" }, note.name),
    h("div", { class: "row gap" },
      h("a", { class: "btn ghost", href: note.obsidian_url }, "Open in Obsidian"),
      existing.length ? h("span", { class: "muted small" }, `${existing.length} lesson${existing.length > 1 ? "s" : ""} already made from this note`) : null),
    existing.length ? h("div", { class: "lesson-grid compact" }, existing.map(lessonCard)) : null,
    panel));
  const running = state.jobs.find((j) => j.kind === "lesson" && j.note === name && j.status === "running");
  if (running) showJob(running.id);
}

// A hub lists units; making one builds a lesson per lecture plus a unit test.
// A class's lessons to pick from: every unit with every lesson under it (a class with no units is
// one flat list). Tick a unit for all its lessons, or just the lessons you want; one "what to make"
// and one Make cover the whole pick. Each unit's lessons are made in that unit's plan (reused).
function hubPanel(hub, units) {
  if (!units.length) return h("div", { class: "panel" }, h("p", { class: "muted" }, "This hub doesn't list any units (headings like \"### Unit 1\" with lecture notes under them)."));
  const panel = h("div", { class: "panel" }, h("p", { class: "muted" }, "Loading…"));
  const flat = units.length === 1 && units[0].flat;
  const titleOf = (u) => `${hub} · ${u.title}`;
  Promise.all(units.map((u) => {
    const plan = state.plans.find((p) => p.title === titleOf(u));
    return plan ? api(`/api/plans/${plan.id}`).catch(() => null) : null;
  })).then((plans) => {
    const picked = new Set(); // "unit index:lesson index"
    const boxes = []; // every lesson box, with its unit
    const make = makeSelect();
    const narr = narratorSelect();
    const go = h("button", { class: "btn primary", onclick: () => submit() });
    const groups = units.map((u, ui) => {
      const plan = plans[ui];
      const status = new Map((plan?.lessons || []).map((l) => [`${l.note}\u0000${l.section}`, l]));
      const mine = [];
      const rows = u.lessons.map((l, li) => {
        const made = status.get(`${l.note}\u0000${l.section}`);
        const label = l.section || l.note;
        if (made?.status === "ready") {
          return h("a", { class: "section-opt lvl3 made", href: `#/lesson/${made.lesson_id}` },
            h("span", { class: "made-mark" }, "✓"), h("span", {}, label), h("span", { class: "muted small" }, "Made · open"));
        }
        if (made?.status === "generating") return h("div", { class: "section-opt lvl3" }, h("span", {}, ""), h("span", {}, label), h("span", { class: "muted small" }, "Being made…"));
        const box = h("input", { type: "checkbox", onchange: () => { box.checked ? picked.add(`${ui}:${li}`) : picked.delete(`${ui}:${li}`); paint(); } });
        box.dataset.key = `${ui}:${li}`;
        mine.push(box); boxes.push(box);
        return h("label", { class: "section-opt lvl3" }, box, h("span", {}, label), h("span", { class: "muted small" }, made?.status === "error" ? "Failed last time" : ""));
      });
      if (flat) return { rows, mine };
      const all = h("input", { type: "checkbox", disabled: !mine.length, "aria-label": `All of ${u.title}`, onchange: () => {
        mine.forEach((b) => { b.checked = all.checked; all.checked ? picked.add(b.dataset.key) : picked.delete(b.dataset.key); }); paint();
      } });
      const done = u.lessons.length - mine.length;
      const list = h("div", { class: "unit-lessons" }, rows);
      const setOpen = (open) => { list.hidden = !open; fold.setAttribute("aria-expanded", String(open)); };
      const fold = h("button", { class: "unit-fold", "aria-expanded": "true", "aria-label": `Show or hide the lessons of ${u.title}`, onclick: (e) => {
        e.preventDefault(); e.stopPropagation(); setOpen(list.hidden);
      } }, "▾");
      // the whole header folds the unit, except its checkbox (which picks every lesson in it)
      const head = h("div", { class: "unit-head", onclick: (e) => { if (!e.target.closest("input")) setOpen(list.hidden); } },
        h("span", { class: "unit-pick" }, all, h("strong", {}, u.title)),
        h("span", { class: "muted small" }, `${u.lessons.length} lesson${u.lessons.length === 1 ? "" : "s"}${done ? ` · ${done} made` : ""}`), fold);
      return { el: h("div", { class: "unit-group" }, head, list), all, mine, setOpen };
    });
    const everything = h("input", { type: "checkbox", onchange: () => {
      boxes.forEach((b) => { b.checked = everything.checked; everything.checked ? picked.add(b.dataset.key) : picked.delete(b.dataset.key); }); paint();
    } });
    function paint() {
      everything.checked = boxes.length > 0 && picked.size === boxes.length;
      everything.indeterminate = picked.size > 0 && picked.size < boxes.length;
      for (const g of groups) {
        if (!g.all) continue;
        const n = g.mine.filter((b) => b.checked).length;
        g.all.checked = n > 0 && n === g.mine.length; g.all.indeterminate = n > 0 && n < g.mine.length;
      }
      const unitsPicked = new Set([...picked].map((k) => k.split(":")[0])).size;
      go.disabled = !picked.size;
      go.textContent = !picked.size ? "Make selected" : `Make ${picked.size} lesson${picked.size > 1 ? "s" : ""}${unitsPicked > 1 ? ` in ${unitsPicked} units` : ""}`;
    }
    async function submit() {
      go.disabled = true;
      const byUnit = new Map();
      for (const k of picked) { const [ui, li] = k.split(":").map(Number); if (!byUnit.has(ui)) byUnit.set(ui, []); byUnit.get(ui).push(units[ui].lessons[li]); }
      const ids = [];
      try {
        for (const [ui, want] of byUnit) {
          const u = units[ui];
          const { plan: id } = await api("/api/units", { method: "POST", body: { note: hub, unit: u.title, make: make.value, video: make.value !== "questions", generate: false } });
          const plan = await api(`/api/plans/${id}`);
          const keys = plan.lessons.filter((l) => want.some((w) => w.note === l.note && w.section === l.section)).map((l) => l.key);
          await api(`/api/plans/${id}/make`, { method: "POST", body: { keys, make: make.value, narrator: narr?.value || "" } });
          ids.push(id);
        }
        await loadPlans(); watchJobs();
        if (ids.length === 1) location.hash = `#/plan/${ids[0]}`;
        else { toast(`Making ${picked.size} lessons in ${ids.length} units. Each unit is in the sidebar.`, 4000); viewNote(hub); }
      } catch (e) { toast(e.message); paint(); }
    }
    paint();
    panel.replaceChildren(...[
      h("h3", {}, flat ? "Which lessons?" : "Which units and lessons?"),
      h("p", { class: "muted small" }, flat ? "This class has no units, so every lesson is listed. Pick the ones to make, or all of them."
        : "Tick a unit for all of its lessons, or open it and pick just the lessons you want. Making all of a unit's remaining lessons also writes its unit test."),
      boxes.length || !flat ? h("div", { class: "row gap pick-row" },
        boxes.length ? h("label", { class: "pick-all" }, everything, h("span", {}, `Select all ${boxes.length}${flat ? "" : " in every unit"}`)) : null,
        flat ? null : h("button", { class: "btn ghost small", onclick: (e) => {
          const open = e.target.textContent === "Expand all";
          groups.forEach((g) => g.setOpen(open)); e.target.textContent = open ? "Collapse all" : "Expand all";
        } }, "Collapse all")) : null,
      flat ? h("div", { class: "sections" }, groups[0].rows) : h("div", { class: "unit-groups" }, groups.map((g) => g.el)),
      boxes.length ? h("div", { class: "row gap" }, go, make, narr) : h("p", { class: "muted small" }, "Every lesson here is made."),
    ].filter(Boolean));
  });
  return panel;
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
    h("summary", { class: "btn ghost small" }, "Export"), h("div", {}, youtube, engram));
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
  const panel = h("div", { class: "chat-panel", hidden: true, role: "dialog", "aria-label": "Ask about this lesson" },
    h("div", { class: "chat-head" }, h("strong", {}, "Ask about this lesson"),
      h("button", { class: "ctl small", "aria-label": "Close", onclick: () => toggle(false) }, "✕")),
    log, h("div", { class: "chat-input" }, input, h("div", { class: "row gap", style: "margin-top: 0" }, sendBtn, clear)));
  // the button sits in the lesson's header (a floating one covered the video's controls)
  const fab = h("button", { class: "btn small chat-open", onclick: () => toggle() }, "Ask about this lesson");
  function toggle(open = panel.hidden) {
    panel.hidden = !open; fab.setAttribute("aria-expanded", String(open));
    if (open) { paint(); setTimeout(() => input.focus(), 30); }
  }
  function paint(thinking = false) {
    log.replaceChildren(...[
      messages.length ? null : h("p", { class: "muted small" }, "Questions about anything in this lesson: the video, a step in a guided problem, why an answer is right. In practice it gives hints, not answers."),
      ...messages.map((m) => { const d = h("div", { class: `chat-msg ${m.role}` }); d.innerHTML = chatHtml(m.text); return d; }),
      thinking ? h("div", { class: "chat-msg assistant thinking" }, "Thinking…") : null].filter(Boolean));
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
// here, and download it with its captions and description.
async function viewStudio(lesson) {
  const id = lesson.id;
  const isShort = !!lesson.short_of;
  const parent = isShort ? state.lessons.find((l) => l.id === lesson.short_of) : null;
  const busy = () => state.jobs.find((j) => j.lesson === id && j.status === "running" && ["video", "export", "publish"].includes(j.kind));
  const shortsJob = () => state.jobs.find((j) => j.lesson === id && j.kind === "shorts" && j.status === "running");
  const stage = h("div", { class: "studio-player" }, h("p", { class: "muted pad" }, "Loading the preview…"));
  const changes = h("div", { class: "panel studio-panel" });
  const render = h("div", { class: "panel studio-panel" });
  const nShorts = lesson.shorts?.length || 0;
  const del = h("button", { class: "btn ghost small", onclick: async () => {
    if (!confirm(nShorts ? `Delete "${lesson.title}" and its ${nShorts} short${nShorts === 1 ? "" : "s"}?` : `Delete "${lesson.title}"?`)) return;
    await api(`/api/lessons/${id}`, { method: "DELETE" });
    await loadLessons();
    location.hash = isShort ? `#/lesson/${lesson.short_of}` : "#/";
  } }, "Delete");
  const shelf = isShort ? null : h("div", { class: "panel studio-panel" });
  // the same regenerate as a lesson's, up top where it's found (its progress shows under Request changes)
  const headRegen = !isShort && lesson.source_note ? regenVideoControl(lesson, null) : null;
  setMain(h("section", { class: `lesson studio${isShort ? " studio-short" : ""}` },
    h("header", { class: "lesson-head" },
      h("div", {},
        h("div", { class: "eyebrow" }, isShort
          ? ["Short", lesson.angle ? ` · ${lesson.angle}` : "", parent ? [" · for ", h("a", { href: `#/lesson/${parent.id}` }, parent.title)] : ""]
          : ["YouTube video", lesson.source_note ? ` · ${lesson.source_note}${lesson.source_section ? ` › ${lesson.source_section}` : ""}` : ""]),
        h("h1", { class: "display sm" }, lesson.title),
        h("p", { class: "muted" }, lesson.summary), narrationBadge(lesson)),
      h("div", { class: "lesson-actions" }, headRegen?.button, del)),
    h("h2", { class: "sub" }, "1 · Preview"),
    h("p", { class: "muted small" }, isShort
      ? "This plays as the exported short will. The export also burns the spoken words in as big captions, for viewers watching with the sound off."
      : "This plays exactly as the exported video will: each quick check is read out, counts down 10 seconds, then the answer is revealed."),
    stage,
    h("h2", { class: "sub" }, "2 · Request changes"), changes,
    h("h2", { class: "sub" }, "3 · Render and download"), render,
    shelf ? [h("h2", { class: "sub" }, "4 · Shorts"), shelf] : null));

  // the preview: the player in YouTube mode, with the reveals the export will narrate
  // the reveals are written by Claude the first time (a minute or two after the checks change): the
  // preview waits for them on its own, and the rest of the page fills in meanwhile
  if (lesson.video) (async () => {
    await mathReady();
    await themeFonts();
    stage.replaceChildren(h("p", { class: "muted pad" }, "Writing the quick-check reveals. This takes a minute or two after the checks change; the rest of the page works meanwhile."));
    const reveals = await api(`/api/lessons/${id}/reveals`).catch(() => ({}));
    if (location.hash.split("/")[2] !== id || !stage.isConnected) return;
    cleanup(); // a render that finished while this one waited left a player running: stop it first
    cleanup = runVideo(lesson, stage, { h, rich, shuffle, stripMd, narrator, speeds, onFinish: () => render.scrollIntoView({ behavior: "smooth" }),
      markDone: () => {}, safeSet, VOICE_NAMES, videoTheme, setVideoTheme, onTheme: route, youtube: { reveals, hold: 10 } });
  })();
  else stage.replaceChildren(h("p", { class: "muted pad" }, "The video isn't made yet."));

  // changes: plain notes, for the whole video or one scene; the storyboard is rewritten, then
  // rendered and checked again like a new video
  const notes = h("textarea", { class: "input", rows: 4, placeholder: "What should change? e.g. \"Slow down the part where the gradient is computed\", \"Label both axes\", \"The recap repeats itself\"" });
  const scene = h("select", { class: "make-what", "aria-label": "Which scene" },
    h("option", { value: "" }, "Whole video"),
    (lesson.video?.scenes || []).map((s, i) => h("option", { value: String(i + 1) }, `Scene ${i + 1}: ${s.heading}`)));
  const send = h("button", { class: "btn primary", onclick: async () => {
    if (!notes.value.trim()) return toast("Say what should change.");
    send.disabled = true;
    try {
      await api(`/api/lessons/${id}/revise`, { method: "POST", body: { notes: notes.value, scene: scene.value ? Number(scene.value) : null } });
      await watchJobs(); paint();
    } catch (e) { toast(e.message); send.disabled = false; }
  } }, "Change the video");
  const studioRegen = !isShort && lesson.source_note ? regenVideoControl(lesson, () => route(), { cls: "btn", label: "Regenerate this video" }) : null;
  // redraw: the pictures drawn again under today's rules (pictures of the things it names, with their
  // motion and sounds), every word kept, so a new render reuses the recorded voice
  const redrawBtn = h("button", { class: "btn", onclick: async () => {
    redrawBtn.disabled = true;
    try { await api(`/api/lessons/${id}/redraw`, { method: "POST" }); await watchJobs(); paint(); }
    catch (e) { toast(e.message); redrawBtn.disabled = false; }
  } }, isShort ? "Redraw the pictures" : "Redraw the pictures and shorts");
  const changeForm = h("div", { class: "studio-form" }, notes, h("div", { class: "row gap", style: "margin-top: 0" }, send, (lesson.video?.scenes.length || 0) > 1 ? scene : null),
    h("div", { class: "row gap" }, redrawBtn,
      h("span", { class: "muted small" }, "Draws the pictures again with today's icons, motion and sounds. The words stay exactly the same, so the next render reuses the recorded voice.")),
    studioRegen ? h("div", { class: "row gap" }, studioRegen.button,
      h("span", { class: "muted small" }, "Writes the whole video again from its note, words included, under today's rules. The next render records the new narration.")) : null);

  // render: the MP4, played here from the file itself before it's downloaded
  const renderBtn = h("button", { class: "btn primary", onclick: async () => {
    renderBtn.disabled = true;
    try { const r = await api(`/api/lessons/${id}/export`, { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } }); toast(`Rendering with the ${VOICE_NAMES[r.voice] || r.voice} voice.`); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); renderBtn.disabled = false; }
  } }, "Render the MP4");
  // the video, its shorts, thumbnails, captions and descriptions: one ZIP ready to upload
  const everythingBtn = isShort ? null : h("button", { class: "btn", onclick: async () => {
    everythingBtn.disabled = true;
    try { const r = await api(`/api/lessons/${id}/export/everything`, { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } }); toast(`Exporting everything with the ${VOICE_NAMES[r.voice] || r.voice} voice.`); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); everythingBtn.disabled = false; }
  } }, "Export everything for YouTube");
  // publish: render what isn't yet, then upload each to the channel in its slot on the schedule
  const ytInfo = await api("/api/youtube").catch(() => null);
  const postIds = [id, ...(isShort ? [] : lesson.shorts || [])];
  let posts = await api(`/api/youtube/posts?lessons=${postIds.join(",")}`).catch(() => []);
  const unposted = () => postIds.filter((x) => (x === id || state.lessons.find((l) => l.id === x)) && !posts.some((p) => p.lesson_id === x && p.status !== "error"));
  const publishBtn = h("button", { class: "btn", onclick: async () => {
    publishBtn.disabled = true;
    try { const r = await api(`/api/lessons/${id}/publish`, { method: "POST", body: { theme: exportTheme(), sound_effects: safeGet("sfx") !== "0", ...musicChoice(), ...exportVoice() } }); toast(`Publishing with the ${VOICE_NAMES[r.voice] || r.voice} voice.`); await watchJobs(); paint(); }
    catch (e) { toast(e.message, 5000); publishBtn.disabled = false; }
  } }, "Publish to YouTube");
  let files = await api(`/api/lessons/${id}/exports`).catch(() => []);
  let shownMp4 = "";
  function paint() {
    if (!render.isConnected) return document.removeEventListener("jobs", onJobs);
    const j = busy();
    const changing = j?.kind === "video", rendering = j?.kind === "export";
    if (changing) changes.replaceChildren(h("div", { class: "gen-progress" },
      h("strong", {}, `${/^Redrawing/.test(j.title) ? "Redrawing the pictures" : /^New video/.test(j.title) ? "Making a new video" : "Changing the video"}… ${j.progress}%`), progressBar(j.progress, !/paused/.test(j.stage)),
      h("span", { class: "muted" }, jobStage(j)), h("span", { class: "muted small" }, "The preview above updates when it's done.")));
    else { send.disabled = false; redrawBtn.disabled = false; changes.replaceChildren(changeForm); }
    const mp4 = files.find((f) => f.name.endsWith(".mp4"));
    const kids = [];
    const publishing = j?.kind === "publish";
    if (rendering || publishing) kids.push(h("div", { class: "gen-progress" }, h("strong", {}, `${publishing ? "Publishing to YouTube" : /^New voice/.test(j.title) ? "Changing the voice" : /^Exporting everything/.test(j.title) ? "Exporting the video, shorts and thumbnails" : "Rendering"}… ${j.progress}%`), progressBar(j.progress), h("span", { class: "muted" }, jobStage(j))));
    else {
      renderBtn.disabled = changing;
      if (everythingBtn) everythingBtn.disabled = changing || !!shortsJob();
      const left = unposted();
      publishBtn.disabled = changing || !!shortsJob() || !ytInfo?.connected || !left.length;
      publishBtn.textContent = !left.length ? "On the YouTube schedule" : posts.some((p) => p.status !== "error") ? "Publish the rest to YouTube" : "Publish to YouTube";
      kids.push(h("div", { class: "row gap", style: "margin-top: 0" }, renderBtn, everythingBtn, publishBtn,
        mp4?.stale ? h("span", { class: "muted small" }, "The video changed since this render: render it again.") : null));
      if (everythingBtn) kids.push(h("p", { class: "muted small" }, (lesson.shorts?.length
        ? `Export everything renders the video and its ${lesson.shorts.length === 1 ? "short" : `${lesson.shorts.length} shorts`} (reusing renders that are up to date), makes a thumbnail for each, and zips them with every caption file, description and an upload checklist.`
        : "Export everything renders the video, makes its thumbnail, and zips it with the captions, description and an upload checklist.")
        + (shortsJob() ? " Wait for the shorts to finish first." : "")));
      kids.push(publishNote(left));
    }

    if (mp4) {
      const player = mp4.url === shownMp4 ? render.querySelector("video") : h("video", { class: "studio-mp4", controls: true, preload: "metadata", src: `${mp4.url}?v=${mp4.bytes}` });
      shownMp4 = mp4.url;
      kids.push(h("p", { class: "muted small" }, "This is the rendered file. Watch it before you download."), player,
        h("div", { class: "export-files" }, "Download: ", ...files.flatMap((f, i) => [i ? " · " : "", h("a", { href: f.url, download: f.name }, f.label)])),
        revoiceRow(`/api/lessons/${id}`, mp4, paint));
    } else if (!rendering) kids.push(h("p", { class: "muted small" }, isShort
      ? "Renders a vertical 1080×1920 MP4 for Shorts and Reels with the captions burned in, plus a description that points to the full lesson."
      : "Renders a 1080p MP4 with narration, plus captions (.srt) and a description with chapter timestamps."));
    if (isShort && parent) kids.push(h("p", { class: "muted small" }, "When you upload it, set ", h("strong", {}, parent.title),
      " as the short's Related Video in YouTube Studio. That link, shown on the short itself, is what sends viewers to the full lesson."));
    if (posts.length) kids.push(h("div", { class: "yt-posts" }, h("h3", { class: "yt-sub" }, "On YouTube"), postList(posts, { onChange: refreshPosts })));
    render.replaceChildren(...kids);
    paintShelf();
  }

  function publishNote(left) {
    if (!ytInfo) return null;
    if (!ytInfo.connected) return h("p", { class: "muted small" }, "To publish straight to your channel, ",
      h("a", { href: "#/settings/youtube" }, "connect YouTube in Settings"), ".");
    if (!left.length) return null;
    const sched = ytInfo.schedule;
    const n = left.filter((x) => x !== id).length, shorts = n === 1 ? "short" : `${n} shorts`;
    const what = isShort ? "this short" : !left.includes(id) ? `the ${shorts} not yet posted` : n ? `the video and its ${shorts}` : "the video";
    return h("p", { class: "muted small" }, `Publish renders ${what}, uploads ${left.length === 1 ? "it" : "them"} to `, h("strong", {}, ytInfo.channel || "your channel"),
      ` and schedules each for the next free slot (videos ${dayList(sched.video)}, shorts ${dayList(sched.short)}). `,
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
        h("strong", { class: "short-title" }, s.title)))));
    if (job) kids.push(h("div", { class: "gen-progress" }, h("strong", {}, `Making the shorts… ${job.progress}%`),
      progressBar(job.progress, !/paused/.test(job.stage)), h("span", { class: "muted" }, jobStage(job))));
    else if (!items.length) kids.push(
      h("p", { class: "muted small" }, "Six vertical shorts, 30 to 45 seconds each. Each one teaches a single idea from this video in its own way and points viewers to the full lesson."),
      h("div", { class: "row gap", style: "margin-top: 0" }, h("button", { class: "btn primary", disabled: !lesson.video, onclick: async (e) => {
        e.currentTarget.disabled = true;
        try { await api(`/api/lessons/${id}/shorts`, { method: "POST" }); await watchJobs(); paint(); }
        catch (err) { toast(err.message, 5000); e.currentTarget.disabled = false; }
      } }, "Make the shorts")));
    shelf.replaceChildren(...kids);
  }
  let shortsWere = !!shortsJob();
  let was = busy()?.kind;
  async function onJobs() {
    if (!render.isConnected) return document.removeEventListener("jobs", onJobs);
    const now = busy()?.kind;
    if (shortsWere && !shortsJob()) return viewLesson(id, ""); // the shorts are in: show them
    shortsWere = !!shortsJob();
    if (was && !now) {
      // a change or render just finished: a changed video reloads the page, a render shows its file
      if (was === "video") return viewLesson(id, "");
      files = await api(`/api/lessons/${id}/exports`).catch(() => files);
      if (was === "publish") posts = await api(`/api/youtube/posts?lessons=${postIds.join(",")}`).catch(() => posts);
    }
    was = now;
    paint();
  }
  document.addEventListener("jobs", onJobs);
  paint();
}

async function viewLesson(id, phase, unit = null) {
  let lesson;
  try { lesson = await api(`/api/lessons/${id}`); }
  catch (e) { return setMain(h("p", { class: "error" }, e.message)); }
  if (lesson.youtube) return viewStudio(lesson);
  const meta = state.lessons.find((l) => l.id === id) || { done: [] };
  const tail = unit ? `/in/${unit.planId}/${unit.sid}` : "";
  // made with questions only: it opens on the walkthrough, and its video tab offers to make one
  const noVideo = !lesson.video && !lesson.visualize?.length;
  phase = phase || (noVideo ? "guided" : "visualize");

  const tabs = h("nav", { class: "phase-tabs", "aria-label": "Lesson phases" }, PHASES.map((p) =>
    h("a", { href: `#/lesson/${id}/${p.key}${tail}`, class: `phase-tab${p.key === phase ? " active" : ""}${meta.done.includes(p.key) ? " done" : ""}${noVideo && p.key === "visualize" ? " missing" : ""}`, "aria-current": p.key === phase ? "step" : null },
      h("span", { class: "phase-n" }, meta.done.includes(p.key) ? "✓" : p.n), h("span", {}, p.label))));

  const del = h("button", { class: "btn ghost small", onclick: async () => {
    if (!confirm(`Delete "${lesson.title}" and its review cards?`)) return;
    await api(`/api/lessons/${id}`, { method: "DELETE" });
    await loadLessons();
    location.hash = "#/";
  } }, "Delete");

  const { menu, downloads } = exportControls(id, false, !!lesson.video);
  const regen = lesson.video && lesson.source_note ? regenVideoControl(lesson, () => viewLesson(id, phase, unit)) : null;
  const body = h("div", { class: "phase-body" });
  const chat = lessonChat(lesson, phase, body);
  setMain(h("section", { class: "lesson" },
    h("header", { class: "lesson-head" },
      h("div", {},
        h("div", { class: "eyebrow" }, unit ? h("a", { href: `#/plan/${unit.planId}` }, "Back to the unit") : lesson.source_note ? h("a", { href: `#/note/${encodeURIComponent(lesson.source_note)}` }, lesson.source_note + (lesson.source_section ? ` › ${lesson.source_section}` : "")) : "Lesson"),
        h("h1", { class: "display sm" }, lesson.title),
        h("p", { class: "muted" }, lesson.summary), narrationBadge(lesson), downloads),
      h("div", { class: "lesson-actions" },
        chat.button, regen?.button, menu, del)),
    tabs, body, chat.panel));

  const next = (p) => () => markDone(id, phase).then(() => { location.hash = `#/lesson/${id}/${p}${tail}`; });
  // the lecture's last phase closes its unit session and goes on to the next one
  const finish = unit ? async () => {
    await api(`/api/plans/${unit.planId}/sessions/${unit.sid}/done`, { method: "POST", body: { done: true } }).catch(() => {});
    location.hash = `#/plan/${unit.planId}`;
  } : null;
  if (phase === "guided") cleanup = runGuided(lesson, body, next("practice"));
  else if (phase === "practice") cleanup = runPractice(body, { lesson, onDone: finish, doneLabel: "Next lecture" });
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
    const stop = runVideo(lesson, body, { h, rich, shuffle, stripMd, narrator, speeds, onFinish: next("guided"), markDone, safeSet, VOICE_NAMES, videoTheme, setVideoTheme, onTheme: route, resume, savePosition, rate,
      warmVoice: narrator.provider === "elevenlabs" ? !!state.status?.warm_voice : undefined });
    const stats = videoStats(lesson);
    body.append(stats.el);
    cleanup = () => { stop(); stats.stop(); };
  }
  else cleanup = runVisualize(lesson, body, next("guided"));
}

// How the video has been watched (engram/watch.py): who got how far, where they paused and rewound,
// how guesses and first-try checks went, and how those checks were recalled later; then the same
// split by the settings each viewing ran with, so music, captions, theme, speed and voice can be
// compared on what learners remember rather than on how the video feels.
const SETTING_NAMES = { music: "Music", captions: "Captions", theme: "Theme", rate: "Speed", voice: "Voice", warm_voice: "Warmer read", sfx: "Sound effects" };
function videoStats(lesson) {
  const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);
  const body = h("div", { class: "stats-body" }, h("p", { class: "muted small" }, "Loading…"));
  const el = h("details", { class: "video-stats panel", ontoggle: (e) => { if (e.target.open) load(); } },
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
          h("th", { class: "num", title: "Guesses before the reveal that were right" }, "Guess"),
          h("th", { class: "num", title: "Quick checks right on the first try" }, "First try"),
          h("th", { class: "num", title: "Reviews of the check's card later, graded Good or Easy" }, "Later recall"))),
        h("tbody", {}, st.scenes.map((r, i) => h("tr", { class: i && r.part !== st.scenes[i - 1].part ? "part-row" : "" },
          h("th", { scope: "row" }, h("span", { class: "muted" }, `${i + 1} `), r.heading),
          h("td", {}, h("span", { class: "bar" }, h("i", { style: `width:${Math.round((r.reached / n) * 100)}%` })), h("span", { class: "num" }, ` ${r.reached}`)),
          h("td", { class: "num" }, String(r.pauses)), h("td", { class: "num" }, String(r.rewinds)),
          cell(r.predict, r.predicts), cell(r.check, r.checks), cell(r.recall, r.recalls)))))),
      Object.keys(st.settings).length ? h("div", { class: "stats-split" },
        h("h4", {}, "By setting"),
        h("p", { class: "muted small" }, "Compare on first-try checks and finishing, not on how a version feels. Small groups say little: wait for a few viewings each."),
        h("div", { class: "stats-scroll" }, h("table", { class: "stats-table" },
          h("thead", {}, h("tr", {}, h("th", {}, "Setting"), h("th", {}, "Value"), h("th", { class: "num" }, "Viewings"), h("th", { class: "num" }, "Finished"), h("th", { class: "num" }, "First try"))),
          h("tbody", {}, Object.entries(st.settings).flatMap(([k, rows]) => rows.map((r, j) => h("tr", { class: j === 0 ? "part-row" : "" },
            h("th", { scope: "row" }, j === 0 ? SETTING_NAMES[k] || k : ""), h("td", {}, VOICE_NAMES[r.value]?.split(" (")[0] || r.value),
            h("td", { class: "num" }, String(r.sessions)), h("td", { class: "num" }, pct(r.finished)), cell(r.check, r.checks)))))))) : null);
  }
  return { el, stop: () => { alive = false; } };
}

// Regenerate this lesson's video from its note: a whole new storyboard under today's rules (new
// words and pictures; the narration is recorded again on the next render). It runs in the background
// like a new lesson, and the old video keeps playing until the new one replaces it. Returns the
// button and a progress panel that shows while it runs (and the error if it failed).
function regenVideoControl(lesson, onDone, { cls = "btn ghost small", label = "↻ Regenerate video" } = {}) {
  const job = (st) => state.jobs.find((j) => j.kind === "video" && j.lesson === lesson.id && /^New video/.test(j.title || "") && (!st || j.status === st));
  const panel = h("div", {});
  const btn = h("button", { class: cls, title: "Write this video again from its note: new storyboard, new narration", onclick: async () => {
    if (!confirm(`Regenerate "${lesson.title}" from its note?\n\nThe storyboard and narration are written again under today's rules (10–20 minutes). The old video plays until the new one replaces it. The next render records the new narration.`)) return;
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
    panel.replaceChildren(j ? h("div", { class: "panel gen-progress" },
      h("strong", {}, `Making a new video… ${j.progress}%`), progressBar(j.progress, !/paused/.test(j.stage)),
      h("span", { class: "muted" }, jobStage(j)),
      h("span", { class: "muted small" }, "The video below is the old one until this finishes. It keeps going if you leave."))
      : failed ? h("p", { class: "error" }, `Regenerating failed: ${failed.error}`) : "");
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
      return body.replaceChildren(h("div", { class: "panel gen-progress" },
        h("strong", {}, `Making the video… ${j.progress}%`), progressBar(j.progress, !/paused/.test(j.stage)),
        h("span", { class: "muted" }, jobStage(j)),
        h("span", { class: "muted small" }, "Usually 10–20 minutes. The walkthrough and practice work meanwhile; it keeps going if you leave.")));
    }
    const btn = h("button", { class: "btn primary", onclick: async () => {
      btn.disabled = true;
      try { await api(`/api/lessons/${lesson.id}/video`, { method: "POST" }); await watchJobs(); draw(); }
      catch (e) { toast(e.message); btn.disabled = false; }
    } }, "Make the video");
    body.replaceChildren(h("div", { class: "panel" },
      h("h3", {}, "This lesson was made without its video"),
      h("p", { class: "muted" }, "The walkthrough and on-your-own questions are ready. Make the narrated video whenever you want it."),
      j?.status === "error" ? h("p", { class: "error" }, `The last try failed: ${j.error}`) : null,
      h("div", { class: "row gap" }, btn, h("a", { class: "btn ghost", href: walkthrough }, "Go to the walkthrough"))));
  };
  document.addEventListener("jobs", draw);
  draw();
  return () => document.removeEventListener("jobs", draw);
}

async function markDone(id, phase) {
  const r = await api(`/api/lessons/${id}/progress`, { method: "POST", body: { phase } }).catch(() => null);
  await loadLessons();
  if (r?.closed?.length) { await loadPlans(); toast("Session done ✓"); } // the lesson's last phase closed its session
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
    h("button", { class: "btn primary", onclick: onFinish }, "Continue to guided practice →"),
    h("button", { class: "btn ghost", onclick: () => { finish.hidden = true; jump(0); play(); } }, "Watch again"));
  stageEl.append(overlay, finish);

  root.replaceChildren(h("div", { class: "player" }, stageEl, caption,
    h("div", { class: "controls" }, prevBtn, playBtn, nextBtn, scrub, rate, mute)));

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
      const choices = check._order || (check._order = shuffle(check.choices));
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const done = (outcome) => { el.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); narrator.stop(); resolve(outcome); };
      const buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => pick(c) },
        h("span", { class: "key" }, String.fromCharCode(65 + k)), rich(c)));
      const el = h("div", { class: "stage-check", role: "dialog", "aria-label": "Quick check" },
        h("div", { class: "check-card" },
          h("div", { class: "eyebrow" }, `Quick check · scene ${si + 1} of ${lesson.visualize.length}`),
          h("p", { class: "question" }, rich(check.question)),
          h("div", { class: "choices" }, buttons), feedback));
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
        const cont = h("button", { class: "btn primary", onclick: () => done("continue") }, si + 1 < lesson.visualize.length ? "Next scene →" : "Finish →");
        feedback.replaceChildren(h("div", { class: `fb ${right ? "good" : "bad"}` },
          h("strong", {}, right ? "Right. " : "Not quite. "), rich(check.explanation || "")),
          h("div", { class: "row gap" }, right ? null : h("button", { class: "btn", onclick: () => { checked.delete(si); done("rewatch"); } }, "↺ Rewatch this scene"), cont));
        if (!narrator.muted && check.explanation) narrator.speak(toSpeech((right ? "Right. " : "Not quite. ") + check.explanation));
        cont.focus({ preventScroll: true });
        cont.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
      function keys(e) {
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
    const exTabs = h("div", { class: "ex-tabs" }, lesson.guided.map((g, i) =>
      h("button", { class: `chip${i === ex ? " active" : ""}`, onclick: () => { ex = i; narrator.stop(); renderExercise(); } }, `${i + 1}. ${g.title}`)));

    root.replaceChildren(h("div", { class: "guided" },
      h("div", { class: "guided-left" }, exTabs,
        h("div", { class: "setup" }, h("div", { class: "eyebrow" }, "Problem"), rich(exercise.setup), speakBtn(exercise.setup)),
        log, work),
      h("div", { class: "guided-right" }, stageEl, h("p", { class: "muted small center" }, "The picture updates as you complete each step."))));
    if (voiceOn()) narrator.speak(toSpeech(exercise.setup));
    renderStep();

    function renderStep() {
      if (!alive) return;
      if (step >= exercise.steps.length) return exerciseDone();
      const s = exercise.steps[step];
      let hintsShown = 0, misses = 0;
      const hintBox = h("div", { class: "hints" });
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const hintBtn = h("button", { class: "btn ghost small", onclick: () => {
        if (hintsShown >= s.hints.length) return;
        hintBox.append(h("div", { class: "hint" }, h("span", { class: "hint-n" }, `Hint ${hintsShown + 1}`), rich(s.hints[hintsShown])));
        hintsShown++;
        if (hintsShown >= s.hints.length) hintBtn.disabled = true;
      } }, "Hint");
      if (!s.hints.length) hintBtn.disabled = true;

      const input = answerInput(s, (val) => submit(val));
      const showMe = h("button", { class: "btn ghost small", hidden: true, onclick: () => resolveStep(false) }, "Show me");

      work.replaceChildren(h("div", { class: "step-card in" },
        h("div", { class: "eyebrow" }, `Step ${step + 1} of ${exercise.steps.length}`),
        h("p", { class: "instruction" }, rich(s.instruction), speakBtn(s.instruction)),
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
        feedback.replaceChildren(h("div", { class: "fb bad" }, h("strong", {}, "Not quite. "), verdict === false ? (hintsShown < s.hints.length ? "Try a hint, then go again." : "Check the hints and try once more.") : ""));
        if (misses >= 2) showMe.hidden = false;
        input.shake();
      }

      function resolveStep(correct) {
        input.lock();
        feedback.replaceChildren(h("div", { class: `fb ${correct ? "good" : "shown"}` },
          h("strong", {}, correct ? "Yes. " : h("span", {}, "Answer: ", rich(s.answer), ". ")), rich(s.explanation)));
        if (s.visual) stage.show(s.visual);
        if (voiceOn()) narrator.speak(toSpeech(s.explanation));
        // a short answer (a number, a vector) sits beside its question; a sentence goes on its own line
        // below, in the text face (set in mono and kept on one line, it ran off the card)
        const long = String(s.answer || "").replace(/\$[^$]*\$/g, "xxxx").length > 28;
        log.append(h("li", { class: `${correct ? "ok" : "shown"}${long ? " long" : ""}` }, h("span", {}, rich(s.question)), h("strong", {}, rich(s.answer))));
        const nextBtn = h("button", { class: "btn primary", onclick: () => { step++; narrator.stop(); renderStep(); } }, step + 1 < exercise.steps.length ? "Next step →" : "Finish problem →");
        feedback.append(h("div", { class: "row" }, nextBtn));
        nextBtn.focus();
      }
    }

    function exerciseDone() {
      const last = ex === lesson.guided.length - 1;
      work.replaceChildren(h("div", { class: "step-card done in" },
        h("strong", {}, `Problem ${ex + 1} solved.`),
        h("p", { class: "muted" }, last ? "You've worked every guided problem. Time to try it with no help." : "Next one is a little harder."),
        h("button", { class: "btn primary", onclick: () => { if (last) onFinish(); else { ex++; renderExercise(); } } }, last ? "Continue to practice on your own →" : "Next problem →")));
    }
  }

  renderExercise();
  return () => { alive = false; narrator.stop(); };
}

function stripMd(t) { return String(t).replace(/\*\*|`|\$/g, ""); }

function speakBtn(text) {
  return h("button", { class: "speak", "aria-label": "Read aloud", title: "Read aloud", onclick: (e) => { e.stopPropagation(); narrator.speak(toSpeech(text)); } }, "🔊");
}

// Builds the right input for mcq / numeric / short and exposes submit/lock/shake/focus.
function answerInput(item, onSubmit) {
  const type = item.answer_type || item.type;
  let el, getVal, focusEl;
  if (type === "mcq" && item.choices?.length) {
    const choices = item._shuffled || (item._shuffled = shuffle(item.choices));
    el = h("div", { class: "choices", role: "group" }, choices.map((c, i) =>
      h("button", { class: "choice", "data-value": c, onclick: (e) => { if (el.classList.contains("locked")) return; el.querySelectorAll(".choice").forEach((b) => b.classList.remove("picked")); e.currentTarget.classList.add("picked"); onSubmit(c); } },
        h("span", { class: "key" }, String.fromCharCode(65 + i)), rich(c))));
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
      if (el.classList.contains("choices")) el.querySelectorAll(".choice").forEach((b) => { if (checkLocal({ answer: item.answer }, b.dataset.value)) b.classList.add("correct"); }); },
    shake: () => { el.classList.remove("shake"); void el.offsetWidth; el.classList.add("shake"); },
  };
}

// true / false for a verdict; null when the learner must self-grade (shown inline).
async function judge(item, val, feedbackEl) {
  const type = item.answer_type || item.type;
  if (type !== "short") return checkLocal(item, val);
  feedbackEl.replaceChildren(h("div", { class: "fb pending" }, "Checking your answer…"));
  try {
    const r = await api("/api/grade", { method: "POST", body: { question: item.question || item.prompt, expected: item.answer, answer: val } });
    feedbackEl.replaceChildren(h("div", { class: `fb ${r.correct ? "good" : "bad"}` }, r.feedback));
    return r.correct;
  } catch {
    return new Promise((resolve) => {
      feedbackEl.replaceChildren(h("div", { class: "fb shown" },
        h("div", {}, h("strong", {}, "Compare with: "), rich(item.answer)),
        h("div", { class: "row gap" },
          h("button", { class: "btn small", onclick: () => resolve(true) }, "I had it"),
          h("button", { class: "btn ghost small", onclick: () => resolve(false) }, "I missed it"))));
    });
  }
}

// ---------------------------------------------------------------- phase 3: practice + review

function runPractice(root, { lesson = null, cards = null, title = "", onDone = null, doneLabel = "Mark session done" } = {}) {
  let alive = true;
  let queue, results = { right: 0, wrong: 0 }, checking = false;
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
    results = { right: 0, wrong: 0 };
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

    root.replaceChildren(h("div", { class: "practice" },
      h("div", { class: "practice-top" }, h("span", { class: "eyebrow" }, title || "On your own: no hints"),
        h("span", { class: "row gap" }, h("span", { class: "muted small" }, `${remaining} left after this`),
          h("button", { class: "btn ghost small", title: "Start the questions over from the beginning", onclick: () => start(true) }, "↺ Start over"))),
      h("div", { class: "card-q in" },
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
      feedback.append(h("div", { class: `fb ${correct ? "good" : "bad"}` },
        h("strong", {}, correct ? "Correct. " : h("span", {}, "Answer: ", rich(card.answer), ". ")), rich(card.explanation || "")));
      rate.hidden = false;
      if (!correct) {
        // a miss isn't rated like a success: it's recorded as "again" (so review brings it back soon)
        // and goes back into this run's pool, so the count doesn't drop until it's answered right
        api(`/api/review/${encodeURIComponent(card.id)}`, { method: "POST", body: { grade: "again" } }).catch((e) => toast(e.message));
        requeue(card);
        const go = h("button", { class: "btn primary", onclick: () => next() }, "Next question");
        rate.replaceChildren(h("span", { class: "muted small" }, "This one goes back into the pool. You'll see it again before you finish."), go);
        go.focus();
        return;
      }
      const buttons = [
        ["again", "Again", "<10m"], ["hard", "Hard", ""], ["good", "Good", ""], ["easy", "Easy", ""],
      ].map(([g, label, sub]) => h("button", { class: `rate-btn r-${g}`, onclick: () => grade(g) }, h("strong", {}, label), sub ? h("span", {}, sub) : null));
      rate.replaceChildren(h("span", { class: "muted small" }, "How did that feel?"), ...buttons);
      buttons[2].focus();
      rate.onkeydown = (e) => { const i = "1234".indexOf(e.key); if (i >= 0) grade(["again", "hard", "good", "easy"][i]); };
    }

    async function grade(g) {
      rate.onkeydown = null;
      try { await api(`/api/review/${encodeURIComponent(card.id)}`, { method: "POST", body: { grade: g } }); }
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
    root.replaceChildren(h("div", { class: "practice-done in" },
      h("div", { class: "score" }, h("strong", {}, total ? `${Math.round((results.right / total) * 100)}%` : "—"), h("span", { class: "muted" }, `${results.right} of ${total} right on first try`)),
      h("p", {}, "Cards come back on a spaced schedule: the ones you missed return soon, the easy ones in days or weeks."),
      h("div", { class: "row gap" },
        onDone ? h("button", { class: "btn primary", onclick: onDone }, doneLabel) : null,
        h("button", { class: onDone ? "btn" : "btn primary", onclick: start }, "Practice again"), more,
        h("a", { class: "btn ghost", href: "#/review" }, "All due reviews"))));
    loadLessons();
  }

  start();
  return () => { alive = false; narrator.stop(); };
}

async function viewReview() {
  const due = await api("/api/review");
  const body = h("div", { class: "phase-body" });
  setMain(h("section", { class: "lesson" },
    h("header", { class: "lesson-head" }, h("div", {}, h("div", { class: "eyebrow" }, "Spaced review"), h("h1", { class: "display sm" }, "Due today"),
      h("p", { class: "muted" }, due.length ? `${due.length} card${due.length > 1 ? "s" : ""} from all your lessons, mixed together.` : "Nothing due. Come back later, or practice a lesson."))),
    body));
  if (due.length) cleanup = runPractice(body, { cards: due, title: "Mixed review" });
}

// ---------------------------------------------------------------- study plans

const PHASE_INFO = {
  learn: { label: "Learn", blurb: "Watch the lessons, then work the guided problems." },
  reps: { label: "Reps", blurb: "Spaced retrieval practice on what you've learned. No hints." },
  exam: { label: "Practice exam", blurb: "Timed, at the real exam's length. No notes beyond what's allowed." },
  debrief: { label: "Debrief", blurb: "Go over what the practice exam showed and redo the weak spots." },
};

const UNIT_LEARN = { label: "Lecture", blurb: "Watch the lecture, work the guided problems, then answer the practice questions." };

async function loadPlans() {
  try { state.plans = await api("/api/plans"); } catch { state.plans = []; }
  document.getElementById("tab-plans").hidden = !state.plans.length;
  if (state.tab === "plans" && !state.plans.length) setTab("lessons", false);
  // the plans tab was the one open last time: it can only show once the plans have loaded
  else if (state.plans.length && state.tab !== "plans" && safeGet("side.tab") === "plans" && !/^#\/(lesson|note)\//.test(location.hash)) setTab("plans", false);
  renderPlanList();
}

function renderPlanList() {
  const shown = state.plans.filter((p) => !state.filter || p.title.toLowerCase().includes(state.filter));
  document.getElementById("plan-list").replaceChildren(...(shown.length ? shown.map((p) =>
    h("a", { class: "lesson-link", href: `#/plan/${p.id}`, title: p.title },
      h("span", { class: "truncate" }, p.title),
      p.overdue ? h("span", { class: "badge" }, `${p.overdue} late`)
        : p.exam_days != null && p.exam_days >= 0 ? h("span", { class: "muted small" }, p.exam_days === 0 ? "today" : `${p.exam_days}d`) : null))
    : [h("p", { class: "muted small pad" }, "No plans match.")]));
  markActive();
}

const fmtDay = (iso) => new Date(iso).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
const fmtTime = (iso) => new Date(iso).toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });

function todayPanel() {
  const el = h("section", { class: "today", hidden: true });
  const start = new Date(); start.setHours(0, 0, 0, 0);
  const end = new Date(start); end.setDate(end.getDate() + 1);
  api(`/api/sessions?start=${encodeURIComponent(start.toISOString())}&end=${encodeURIComponent(end.toISOString())}`).then((rows) => {
    rows = rows.filter((r) => r.status !== "done" || (r.start && new Date(r.start) >= start));
    if (!rows.length) return;
    el.hidden = false;
    el.replaceChildren(h("h2", {}, "Today"), h("div", { class: "session-list" }, rows.map((r) => sessionRow(r, r.plan_id, true))));
  }).catch(() => {});
  return el;
}

function sessionRow(s, planId, showPlan = false) {
  return h("a", { class: `session-row st-${s.status}`, href: `#/session/${planId}/${s.id}` },
    h("span", { class: "s-dot", "aria-hidden": "true" }),
    h("span", { class: "s-time" }, s.start ? fmtTime(s.start) : "—", s.minutes ? h("small", {}, `${s.minutes} min`) : null),
    h("span", { class: `chip-phase ph-${s.phase}` }, PHASE_INFO[s.phase]?.label || s.phase),
    h("span", { class: "s-title" }, showPlan ? h("small", { class: "muted" }, s.plan_title) : null, s.title),
    h("span", { class: "s-status" },
      s.status === "done" ? "Done ✓" : s.status === "overdue" ? "Missed" : s.status === "today" ? "Today" : "",
      s.source === "calendar" ? h("span", { class: "cal-badge", title: "Time comes from your secretary calendar" }, "📅") : null));
}

async function viewPlan(id) {
  let plan;
  try { plan = await api(`/api/plans/${id}`); } catch (e) { return setMain(h("p", { class: "error" }, e.message)); }
  const pending = plan.lessons.filter((l) => l.status !== "ready");
  const unit = plan.kind === "unit";
  const share = unit ? exportControls(id, true, plan.lessons.length > 0 && plan.lessons.every((l) => l.lesson_id && l.has_video)) : null;
  const testSession = unit ? plan.sessions.find((s) => s.phase === "exam") : null;
  const regen = plan.regen;
  if (plan.building || regen) {
    // lessons, the unit test, or new videos are being made in the background; refresh until done
    const timer = setTimeout(() => { if (location.hash === `#/plan/${id}`) { loadLessons(); viewPlan(id); } }, 5000);
    cleanup = () => clearTimeout(timer);
  }
  const writeTest = unit && testSession && !testSession.exam_id && !plan.building ? h("button", { class: "btn small", onclick: async () => {
    writeTest.disabled = true; writeTest.textContent = "Writing the unit test…";
    try {
      const { job } = await api(`/api/plans/${id}/exam`, { method: "POST" });
      await waitJob(job, (t) => { writeTest.textContent = `Writing the unit test… ${t}s`; });
      viewPlan(id);
    } catch (e) { toast(e.message); writeTest.disabled = false; writeTest.textContent = "Retry writing the unit test"; }
  } }, "Write the unit test") : null;
  // stop: each lesson in progress stops at its next step (its saved work is kept for next time)
  const stopBtn = plan.building ? h("button", { class: "btn ghost small", onclick: async () => {
    stopBtn.disabled = true; stopBtn.textContent = "Stopping…";
    try { await api(`/api/plans/${id}/stop`, { method: "POST" }); toast("Stopping: each lesson stops at its next step. Nothing made so far is lost."); }
    catch (e) { toast(e.message); stopBtn.disabled = false; stopBtn.textContent = "Stop generating"; }
  } }, "Stop generating") : null;
  const progress = plan.building ? h("div", { class: "row gap", style: "margin-top: 0" }, h("p", { class: "muted small", style: "margin: 0" },
    `Making ${pending.length} of ${plan.lessons.length} lessons${testSession && !testSession.exam_id ? " and the unit test" : ""}. Lessons open as soon as each is ready; this page refreshes on its own.`), stopBtn) : null;

  const picker = lessonPicker(plan);

  const byDay = new Map();
  for (const s of plan.sessions) {
    const key = s.start ? fmtDay(s.start) : "Unscheduled";
    if (!byDay.has(key)) byDay.set(key, []);
    byDay.get(key).push(s);
  }
  const done = plan.sessions.filter((s) => s.status === "done").length;
  const c = plan.cards;
  setMain(h("section", { class: "lesson plan-view" },
    h("header", { class: "lesson-head" },
      h("div", {},
        h("div", { class: "eyebrow" }, [plan.course, plan.kind === "exam" ? "Study plan" : unit ? "Unit" : "Learning plan"].filter(Boolean).join(" · ")),
        h("h1", { class: "display sm" }, plan.title),
        plan.exam ? h("p", { class: "muted" }, `${plan.exam.title}${plan.exam.date ? ` · ${fmtDay(plan.exam.date)} ${fmtTime(plan.exam.date)}` : ""}${plan.exam.format ? ` · ${plan.exam.format}` : ""}`) : null),
      h("div", { class: "row gap" },
        share?.menu,
        !regen && !plan.building && plan.lessons.some((l) => l.status === "ready") ? h("button", { class: "btn small", onclick: () => regenVideos(id, plan.lessons.filter((l) => l.status === "ready")) }, "↻ Regenerate videos") : null,
      h("button", { class: "btn ghost small", onclick: async () => {
        if (!confirm(`Delete the plan "${plan.title}"? Its lessons and calendar events stay.`)) return;
        await api(`/api/plans/${id}`, { method: "DELETE" }); await loadPlans(); location.hash = "#/";
      } }, "Delete plan"))),
    share?.downloads,
    h("div", { class: "stats" },
      plan.exam_days != null ? stat(plan.exam_days < 0 ? "past" : plan.exam_days === 0 ? "today" : `${plan.exam_days} days`, "until the exam", plan.exam_days <= 3 && plan.exam_days >= 0) : null,
      stat(`${done}/${plan.sessions.length}`, "sessions done"),
      stat(`${plan.lessons.length - pending.length}/${plan.lessons.length}`, "lessons ready"),
      stat(c.accuracy == null ? "—" : `${Math.round(c.accuracy * 100)}%`, `review accuracy · ${c.due} due`)),
    regen ? regenPanel(plan, regen) : null,
    plan.secretary ? h("p", { class: "muted small" }, "📅 Times follow your secretary calendar: move a block there and it moves here.") : null,
    progress,
    writeTest ? h("div", { class: "row gap" }, writeTest) : null,
    h("div", { class: "timeline" }, [...byDay].map(([day, rows]) =>
      h("div", { class: "day" }, h("div", { class: "day-label" }, day), h("div", { class: "session-list" }, rows.map((s) => sessionRow(s, id)))))),
    h("h2", { class: "sub" }, unit ? "Lectures in this unit" : "Lessons in this plan"),
    picker.bar,
    h("div", { class: "plan-lessons" }, plan.lessons.map((l) => planLessonRow(l, regen, id, picker)))));
}

function stat(big, label, warn = false) {
  return h("div", { class: `stat${warn ? " warn" : ""}` }, h("strong", {}, big), h("span", {}, label));
}

// New videos for a plan's lessons, made one at a time in order (each replaces its old video when done).
async function regenVideos(planId, lessons) {
  const n = lessons.length;
  const what = n === 1 ? `the video for "${lessons[0].section || lessons[0].note}"` : `all ${n} videos, one at a time in order`;
  if (!confirm(`Remake ${what}? Each new video is long and uses a lot of your Claude usage. Lessons keep their old video until the new one is ready.`)) return;
  try {
    await api(`/api/plans/${planId}/regen-videos`, { method: "POST", body: { keys: lessons.map((l) => l.key) } });
    watchJobs();
    viewPlan(planId);
  } catch (e) { toast(e.message); }
}

function regenPanel(plan, r) {
  const total = r.order.length || 1, k = r.order.indexOf(r.current);
  const overall = Math.round(((r.done.length + (r.current && !r.done.includes(r.current) ? (r.progress || 0) / 100 : 0)) / total) * 100);
  const cur = plan.lessons.find((l) => l.key === r.current);
  return h("div", { class: "panel regen-panel" },
    h("div", { class: "row gap" }, h("strong", {}, "Making new videos"), h("span", { class: "muted small" }, `${r.done.length} of ${total} done · ${overall}%`)),
    progressBar(overall, !/paused/.test(r.stage || "")),
    cur ? h("span", { class: "muted small" }, `Lecture ${k + 1} of ${total}, ${cur.section || cur.note}: ${r.stage || "starting"}`) : null,
    h("span", { class: "muted small" }, "Lectures keep their old video until the new one is ready, so you can keep going."));
}

// Pick which of a unit's lessons to make (or all of them), and what to make them as.
function lessonPicker(plan) {
  const open = plan.lessons.filter((l) => l.status === "pending" || l.status === "error");
  const picked = new Set();
  const boxes = new Map();
  const all = h("input", { type: "checkbox", onchange: () => { for (const [k, b] of boxes) { b.checked = all.checked; all.checked ? picked.add(k) : picked.delete(k); } paint(); } });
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
  function paint() {
    all.checked = picked.size > 0 && picked.size === open.length;
    all.indeterminate = picked.size > 0 && picked.size < open.length;
    go.disabled = !picked.size;
    go.textContent = !picked.size ? "Make selected" : picked.size === plan.lessons.length ? `Make all ${picked.size}` : `Make ${picked.size} lesson${picked.size > 1 ? "s" : ""}`;
  }
  const box = (l) => {
    const b = h("input", { type: "checkbox", "aria-label": `Pick ${l.section || l.note}`, onchange: () => { b.checked ? picked.add(l.key) : picked.delete(l.key); paint(); } });
    boxes.set(l.key, b);
    return b;
  };
  paint();
  const bar = open.length ? h("div", { class: "lesson-picker" },
    h("label", { class: "pick-all" }, all, h("span", {}, `Select all ${open.length} not made yet`)), make, narr, go) : null;
  return { bar, box };
}

function planLessonRow(l, regen = null, planId = "", picker = null) {
  const title = l.section || l.note;
  if (l.status !== "ready") {
    // not made yet: a box to pick it (the bar above the list makes what's picked)
    const pick = picker && l.status !== "generating";
    return h(pick ? "label" : "div", { class: `plan-lesson st-${l.status}${pick ? " pickable" : ""}` },
      h("span", { class: "truncate" }, pick ? picker.box(l) : null, " ", title),
      h("span", { class: "muted small" }, l.status === "error" ? `Error: ${l.error}` : l.status === "generating" ? `${l.stage || "Generating"}… ${l.progress || 0}%` : "Not generated yet"),
      l.status === "generating" ? progressBar(l.progress || 0, !/paused/.test(l.stage || "")) : null);
  }
  const inRegen = regen && regen.order.includes(l.key);
  const state = !inRegen ? null : regen.done.includes(l.key) ? "done" : regen.current === l.key ? "now" : "waiting";
  const remake = planId && !regen ? h("button", { class: "btn ghost small remake", title: "Make a new video for this lecture",
    onclick: (e) => { e.preventDefault(); e.stopPropagation(); regenVideos(planId, [l]); } }, "↻") : null;
  return h("a", { class: `plan-lesson${state ? ` regen-${state}` : ""}`, href: `#/lesson/${l.lesson_id}` },
    h("span", { class: "truncate" }, title),
    h("span", { class: "row gap" }, l.make === "youtube" ? h("span", { class: "yt-tag" }, "YouTube")
      : h("span", { class: "pips" }, PHASES.map((p) => h("i", { class: l.done.includes(p.key) ? "on" : "" }))), remake),
    state === "done" ? h("span", { class: "muted small regen-note" }, "New video ✓")
      : state === "now" ? h("span", { class: "muted small regen-note" }, `${regen.stage || "Starting"}… ${regen.progress || 0}%`)
      : state === "waiting" ? h("span", { class: "muted small regen-note" }, "New video coming")
      : h("span", { class: "muted small truncate" }, l.note),
    state === "now" ? progressBar(regen.progress || 0, !/paused/.test(regen.stage || "")) : null);
}

async function viewSession(planId, sid) {
  let plan;
  try { plan = await api(`/api/plans/${planId}`); } catch (e) { return setMain(h("p", { class: "error" }, e.message)); }
  const s = plan.sessions.find((x) => x.id === sid);
  if (!s) return setMain(h("p", { class: "error" }, "Session not found."));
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
  }
  const info = unit && s.phase === "learn" ? UNIT_LEARN : PHASE_INFO[s.phase] || {};
  const markDoneBtn = h("button", { class: `btn ${s.status === "done" ? "ghost" : "primary"} small`, onclick: async () => {
    await api(`/api/plans/${planId}/sessions/${sid}/done`, { method: "POST", body: { done: s.status !== "done" } });
    await loadPlans();
    s.status === "done" ? viewSession(planId, sid) : (location.hash = `#/plan/${planId}`);
  } }, s.status === "done" ? "Mark not done" : "Mark session done");
  const body = h("div", { class: "phase-body" });
  setMain(h("section", { class: "lesson" },
    h("header", { class: "lesson-head" },
      h("div", {},
        h("div", { class: "eyebrow" }, h("a", { href: `#/plan/${planId}` }, plan.title), ` › ${info.label || s.phase}`),
        h("h1", { class: "display sm" }, s.title),
        h("p", { class: "muted" }, s.start ? `${fmtDay(s.start)}, ${fmtTime(s.start)} · ${s.minutes} min` : "Not scheduled", s.source === "calendar" ? " · from your calendar" : "", ". ", info.blurb)),
      markDoneBtn),
    body));

  const lessonsFor = () => plan.lessons.filter((l) => s.lessons.includes(l.key));
  if (s.phase === "learn") {
    const ls = lessonsFor();
    body.replaceChildren(h("div", { class: "learn-list" }, ls.map((l, i) => {
      if (l.status !== "ready") return planLessonRow(l);
      const next = !l.done.includes("visualize") ? "visualize" : !l.done.includes("guided") ? "guided" : "practice";
      return h("div", { class: "learn-item" },
        h("span", { class: "learn-n" }, i + 1),
        h("div", { class: "learn-main" }, h("strong", {}, l.section || l.note), h("span", { class: "muted small" }, l.note)),
        h("div", { class: "learn-actions" }, PHASES.slice(0, unit ? 3 : 2).map((p) =>
          h("a", { class: `btn small ${p.key === next ? "primary" : "ghost"}${l.done.includes(p.key) ? " done" : ""}`, href: `#/lesson/${l.lesson_id}/${p.key}${unit ? `/in/${planId}/${sid}` : ""}` }, l.done.includes(p.key) ? `✓ ${p.label}` : p.label))));
    })));
  } else if (s.phase === "reps") {
    body.append(rewatchFast(lessonsFor(), unit ? `/in/${planId}/${sid}` : ""));
    const cards = await api(`/api/review?plan=${planId}&session=${sid}`);
    const deck = h("div", {});
    body.append(deck);
    if (!cards.length) deck.replaceChildren(h("div", { class: "panel" }, h("p", {}, "Nothing is due for these lessons right now. That's a good sign."), h("div", { class: "row gap" }, markDoneBtn.cloneNode(true))));
    else cleanup = runPractice(deck, { cards, title: `${cards.length} cards due`, onDone: () => markDoneBtn.click() });
  } else if (s.phase === "exam") {
    if (!s.exam_id) body.replaceChildren(h("div", { class: "panel" }, h("p", {}, unit
      ? (plan.building ? "The unit test is still being written. Check back in a few minutes." : "The unit test isn't written yet. Write it from the unit page.")
      : "No practice exam is attached to this session yet. Run /study-plan again (or `engram.sh exam import`) to add one."),
      unit ? h("a", { class: "btn", href: `#/plan/${planId}` }, "Back to the unit") : null));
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
      body.replaceChildren(h("div", { class: "panel" }, h("p", {}, "Take the practice exam first; the debrief is built from what it shows."),
        examSession ? h("a", { class: "btn primary", href: `#/exam/${examSession.exam_id}` }, "Open the practice exam") : null));
    } else {
      const last = attempts[0];
      const mine = await api(`/api/plans/${planId}/reflections`).catch(() => []);
      body.replaceChildren(h("div", { class: "debrief" },
        h("p", {}, `Your last practice exam: `, h("strong", {}, `${last.score} / ${last.total}`), ` (${Math.round((last.score / last.total) * 100)}%).`),
        topicTable(last.results, index),
        h("div", { class: "row gap" },
          h("a", { class: "btn", href: `#/exam/${examSession.exam_id}/results` }, "Review every question"),
          h("a", { class: "btn primary", href: `#/review` }, "Do due reviews")),
        mine.length ? h("section", { class: "explained" },
          h("h3", {}, "What you explained at the breaks"),
          h("p", { class: "muted small" }, "Your own words after each part of the videos. Read the ones marked to revisit out loud, then fix them."),
          h("ul", { class: "explained-list" }, mine.map((r) => h("li", { class: r.correct ? "" : "revisit" },
            h("p", { class: "explained-q" }, h("span", { class: "muted small" }, `${r.title} · part ${r.part}`), rich(r.prompt || "")),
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
  return h("details", { class: "rewatch panel" },
    h("summary", {}, h("span", {}, `Rewatch at 2× first (${ready.length} video${ready.length === 1 ? "" : "s"})`), h("span", { class: "fold-chevron", "aria-hidden": "true" })),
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
        h("td", {}, [...t.lessons].map((k) => lessonIndex[k] ? h("a", { class: "chip", href: `#/lesson/${lessonIndex[k]}/guided` }, "Lesson ↗") : null)));
    })));
}

// ---------------------------------------------------------------- practice exam

async function viewExam(id, sub = "", ctx = null) {
  let exam, attempts;
  try { [exam, attempts] = await Promise.all([api(`/api/exams/${id}`), api(`/api/exams/${id}/attempts`)]); }
  catch (e) { return setMain(h("p", { class: "error" }, e.message)); }
  let root = ctx?.root;
  if (!root) {
    root = h("div", { class: "phase-body" });
    setMain(h("section", { class: "lesson" },
      h("header", { class: "lesson-head" }, h("div", {},
        h("div", { class: "eyebrow" }, exam.plan_id ? h("a", { href: `#/plan/${exam.plan_id}` }, `${exam.course || "Practice"} · study plan`) : "Practice exam"),
        h("h1", { class: "display sm" }, exam.title))),
      root));
  }
  if (sub === "results" && attempts.length) return examResults(root, exam, attempts[0]);
  const qs = exam.sections.flatMap((s) => s.questions);
  const points = qs.reduce((a, q) => a + q.points, 0);
  root.replaceChildren(h("div", { class: "exam-intro panel" },
    h("div", { class: "stats" }, stat(`${exam.minutes} min`, "time limit"), stat(String(qs.length), "questions"), stat(String(points), "points")),
    exam.materials ? h("p", {}, h("strong", {}, "Allowed: "), exam.materials) : null,
    exam.instructions ? h("div", { class: "instructions" }, rich(exam.instructions)) : null,
    h("p", { class: "muted small" }, "The timer starts when you press Start and keeps running if you leave the page. Answers save as you go. It submits automatically when time runs out."),
    h("div", { class: "row gap" },
      h("button", { class: "btn primary", onclick: () => takeExam(root, exam, ctx) }, safeGet(`exam.${id}.started`) ? "Resume exam" : "Start exam"),
      attempts.length ? h("a", { class: "btn ghost", href: `#/exam/${id}/results` }, `Last result: ${attempts[0].score}/${attempts[0].total}`) : null)));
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
  const bar = h("div", { class: "exam-bar" }, timer, answered, submitBtn);
  let n = 0;
  const body = h("div", { class: "exam-body" }, exam.sections.map((sec) => h("section", { class: "exam-section" },
    h("h2", { class: "sub" }, sec.title),
    sec.questions.map((q) => { n++; return examQuestion(q, n); }))));
  root.replaceChildren(bar, body);
  count();

  function count() {
    const k = qs.filter((q) => { const a = answers[q.id]; return Array.isArray(a) ? a.length : String(a ?? "").trim(); }).length;
    answered.textContent = `${k}/${qs.length} answered${flags.size ? ` · ${flags.size} flagged` : ""}`;
  }

  function examQuestion(q, num) {
    const flag = h("button", { class: `flag${flags.has(q.id) ? " on" : ""}`, title: "Flag for review", onclick: () => { flags.has(q.id) ? flags.delete(q.id) : flags.add(q.id); flag.classList.toggle("on"); save(); } }, "⚑");
    let input;
    if (q.type === "mcq" || q.type === "select") {
      const multi = q.type === "select";
      input = h("div", { class: "exam-choices" }, q.choices.map((c, i) => {
        const checked = multi ? (answers[q.id] || []).includes(c) : answers[q.id] === c;
        return h("label", { class: "exam-choice" },
          h("input", { type: multi ? "checkbox" : "radio", name: q.id, checked, onchange: (e) => {
            if (multi) { const set = new Set(answers[q.id] || []); e.target.checked ? set.add(c) : set.delete(c); answers[q.id] = [...set]; }
            else answers[q.id] = c;
            save();
          } }),
          h("span", { class: "key" }, String.fromCharCode(65 + i)), rich(c));
      }));
    } else {
      const long = q.type === "long";
      input = h(long || q.type === "short" ? "textarea" : "input", {
        class: `input${long ? " mono" : ""}`, rows: long ? 9 : 3, type: q.type === "numeric" ? "text" : null,
        placeholder: q.type === "numeric" ? "A number or fraction" : long ? "Show your work…" : "Your answer", spellcheck: long ? "false" : null,
      });
      input.value = answers[q.id] || "";
      input.addEventListener("input", () => { answers[q.id] = input.value; save(); });
    }
    return h("article", { class: "exam-q", id: `q-${q.id}` },
      h("header", {}, h("span", { class: "q-num" }, `${num}.`), h("span", { class: "q-pts" }, `${q.points} pt${q.points === 1 ? "" : "s"}${q.type === "select" ? " · select all that apply" : ""}`), flag),
      h("div", { class: "q-prompt" }, rich(q.prompt)), input);
  }

  const tick = setInterval(() => {
    const left = Math.max(0, deadline - Date.now());
    const m = Math.floor(left / 60000), sec = Math.floor((left % 60000) / 1000);
    timer.textContent = `${m}:${String(sec).padStart(2, "0")}`;
    timer.classList.toggle("low", left < 5 * 60000);
    if (left <= 0) { clearInterval(tick); submit(true); }
  }, 500);
  const prev = cleanup;
  cleanup = () => { clearInterval(tick); prev?.(); };

  let submitting = false;
  async function submit(auto) {
    if (submitting) return;
    const blank = qs.length - qs.filter((q) => { const a = answers[q.id]; return Array.isArray(a) ? a.length : String(a ?? "").trim(); }).length;
    if (!auto && !confirm(blank ? `${blank} question${blank > 1 ? "s are" : " is"} blank. Submit anyway?` : "Submit the exam?")) return;
    submitting = true;
    clearInterval(tick);
    root.replaceChildren(h("div", { class: "gen-progress" }, h("div", { class: "orbit" }, h("i"), h("i"), h("i")),
      h("strong", {}, auto ? "Time's up. Grading…" : "Grading…"), h("span", { class: "muted elapsed" }, "Written answers are graded by Claude against the rubric.")));
    try {
      const { job } = await api(`/api/exams/${exam.id}/submit`, { method: "POST", body: { answers, started } });
      const attempt = await waitJob(job, (t) => { root.querySelector(".elapsed").textContent = `${t}s. Written answers are graded by Claude against the rubric.`; });
      for (const k of ["started", "answers", "flags"]) { try { localStorage.removeItem(`${key}.${k}`); } catch {} }
      if (ctx?.planId) await api(`/api/plans/${ctx.planId}/sessions/${ctx.sid}/done`, { method: "POST", body: { done: true } }).catch(() => {});
      loadPlans();
      examResults(root, exam, attempt);
    } catch (e) {
      submitting = false;
      root.replaceChildren(h("p", { class: "error" }, `Grading failed: ${e.message}. Your answers are saved.`),
        h("button", { class: "btn primary", onclick: () => submit(true) }, "Try grading again"));
    }
  }
}

async function examResults(root, examLite, attempt) {
  const exam = await api(`/api/exams/${examLite.id}?reveal=true`);
  let index = {};
  if (exam.plan_id) { try { index = (await api(`/api/plans/${exam.plan_id}`)).lesson_index || {}; } catch {} }
  const pct = attempt.total ? Math.round((attempt.score / attempt.total) * 100) : 0;
  const used = attempt.started ? Math.round((new Date(attempt.submitted) - new Date(attempt.started)) / 60000) : null;
  let n = 0;
  root.replaceChildren(h("div", { class: "exam-results" },
    h("div", { class: "score" }, h("strong", {}, `${pct}%`), h("span", { class: "muted" }, `${attempt.score} of ${attempt.total} points${used != null ? ` · ${used} of ${exam.minutes} min` : ""}`)),
    h("p", {}, pct >= 85 ? "Ready. Keep your reviews going until the exam." : pct >= 70 ? "Close. Redo the lessons for your weakest topics below, then do your reviews." : "Not there yet. Work the guided problems for the weak topics below before the exam."),
    h("h2", { class: "sub" }, "By topic, weakest first"),
    topicTable(attempt.results, index),
    h("h2", { class: "sub" }, "Every question"),
    exam.sections.map((sec) => h("section", {}, h("h3", {}, sec.title), sec.questions.map((q) => {
      n++;
      const r = attempt.results[q.id] || {};
      const given = attempt.answers[q.id];
      return h("article", { class: `exam-q graded ${r.awarded >= q.points ? "ok" : r.awarded > 0 ? "part" : "miss"}` },
        h("header", {}, h("span", { class: "q-num" }, `${n}.`), h("span", { class: "q-pts" }, `${r.awarded ?? 0} / ${q.points}`)),
        h("div", { class: "q-prompt" }, rich(q.prompt)),
        h("div", { class: "q-answer" }, h("span", { class: "muted small" }, "Your answer"), h("div", { class: "given" }, Array.isArray(given) ? given.join("; ") || "—" : given || "—")),
        r.awarded < q.points ? h("div", { class: "q-answer" }, h("span", { class: "muted small" }, "Answer"), rich(Array.isArray(q.answer) ? q.answer.join("; ") : q.answer)) : null,
        r.feedback ? h("div", { class: "fb shown" }, rich(r.feedback)) : null,
        q.explanation ? h("p", { class: "muted small" }, rich(q.explanation)) : null);
    }))),
    h("div", { class: "row gap" }, h("button", { class: "btn", onclick: () => viewExam(exam.id) }, "Retake"),
      exam.plan_id ? h("a", { class: "btn ghost", href: `#/plan/${exam.plan_id}` }, "Back to the plan") : null)));
}

boot().catch((e) => setMain(h("p", { class: "error" }, `Couldn't start: ${e.message}`)));
