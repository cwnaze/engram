// Phase 1 player for motion-graphics lessons: voice and GSAP timeline play together, each
// action fires on its word (exact when the voice reports word timings), scenes end with a check.
/* global gsap */
import { Motion, estimateWords, actionTimes, spokenStarts, POST_REVEAL, standsAlone } from "./motion.js";
import { buildFilm, checkOverlay } from "./film.js";
import { choiceLook } from "./ui/pics.js";
import { sfx, loadSfx, playSound, soundFor, cardSound, lift } from "./sfx.js";
import { toSpeech } from "./speech.js";
import { heldAt, markTyped } from "./asking.js";
import { api, ask, toast } from "./util.js";

// the one music bed playing: a new player silences any earlier one, even one whose page re-rendered
// without tearing it down (it would otherwise keep playing where no pause button reaches it)
let liveBgm = null;

// One volume for everything the player plays (the voice, the sound effects and the music), kept between visits.
export function setVolume(narrator, v, save = true) {
  narrator.volume = v;
  sfx.volume = narrator.volume;
  if (save) try { localStorage.setItem("engram.volume", String(narrator.volume)); } catch {}
}
export function savedVolume() {
  try { const v = parseFloat(localStorage.getItem("engram.volume")); return Number.isFinite(v) ? v : 1; } catch { return 1; }
}
export function volumeSlider(h, narrator) {
  const show = () => { const pct = Math.round(narrator.volume * 100); slider.setAttribute("aria-valuetext", `${pct}%`); slider.style.setProperty("--fill", `${pct}%`); };
  const slider = h("input", { type: "range", class: "vol-slider", min: 0, max: 100, step: 5, value: Math.round(narrator.volume * 100), "aria-label": "Volume",
    onkeydown: (e) => { if (e.key !== "Escape") e.stopPropagation(); }, // its arrow keys turn it up and down, they don't change the scene
    oninput: (e) => { setVolume(narrator, Number(e.target.value) / 100); show(); } });
  show();
  return slider;
}

export function runVideo(lesson, root, d) {
  const { h, rich, shuffle, stripMd, narrator, onFinish, markDone, safeSet, VOICE_NAMES, resume, savePosition } = d;
  // a one-off speed for this viewing ("rewatch at 2x" before reps or an exam); the learner's own comes back after
  const rateBefore = narrator.rate;
  if (d.rate) narrator.rate = d.rate;
  // youtube: {reveals, hold} plays each quick check the way the exported video does (a countdown,
  // then the narrated answer) instead of asking the viewer to pick
  const yt = d.youtube || null;
  const video = lesson.video;
  const flat = [];
  video.scenes.forEach((sc, si) => sc.beats.forEach((b, bi) => flat.push({ si, bi, b })));
  const timings = {}; // "si.bi" -> voice timings, so seeking rebuilds with the real spacing

  const stage = h("div", { class: "video-stage" });
  const motion = new Motion(stage, video);
  // idle motion and the camera's drift run only while the video does, at its speed
  motion.reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  motion.stage.still = motion.reduced;
  const drift = (time, ms) => { if (playing && !motion.reduced) motion.stage.clock += (Math.min(ms, 100) / 1000) * narrator.rate; };
  gsap.ticker.add(drift);
  // sound effects on the engine's events while it plays (never while it fast-forwards to a seek)
  loadSfx();
  // under speech the sounds duck to a subtle pointer; in a pause they carry the moment
  const talking = () => !narrator.muted && !!narrator.audio && !narrator.audio.paused;
  const liveSfx = (action, kind, glide) => { const s = soundFor(action, kind); if (s) playSound(s, narrator.rate, talking(), glide, narrator.provider); };
  motion.sfx = liveSfx;
  // the settings under one button: each a row that's on or off
  const flip = (label, on, onclick) => {
    const said = h("span", { class: "pm-state" }), row = h("button", { class: "pm-row", type: "button", role: "switch", onclick }, h("span", {}, label), said);
    row.show = (v, text = v ? "On" : "Off") => { row.setAttribute("aria-checked", String(!!v)); said.textContent = text; };
    row.show(on);
    return row;
  };
  const sfxBtn = flip("Sound effects", sfx.enabled, () => { sfx.setEnabled(!sfx.enabled); sfxBtn.show(sfx.enabled); });
  // the music (assets/music, see engram/music.py): the track the export would mix for this lesson.
  // A quiet, steady bed under it all; a video's swells a little in a long quiet. (Music under an
  // explanation can cost learning, Moreno & Mayer 2000, so a video starts with it off.)
  const short = !!lesson.short_of;
  const musicKey = short ? "engram.music.short" : "engram.music";
  const bgm = new Audio();
  bgm.loop = true; bgm.preload = "auto"; bgm.volume = 0;
  liveBgm?.pause(); liveBgm = bgm;
  // a short starts with it on, a video with it off, until turned the other way
  let musicOn = (() => { try { const v = localStorage.getItem(musicKey); return v === null ? short : v === "1"; } catch { return short; } })();
  let musicRaf = 0;
  fetch("/api/music").then((r) => r.json()).then(({ tracks }) => {
    if (!tracks?.length) return noMusic();
    const seed = [...new TextEncoder().encode(lesson.id)].reduce((a, b) => a + b, 0); // music.pick's choice
    bgm.src = tracks[seed % tracks.length];
  }).catch(() => noMusic());
  const noMusic = () => {
    musicBtn.disabled = true; musicBtn.show(false, "None added");
    musicBtn.title = "No music tracks in assets/music";
  };
  // the levels are engram/music.py's (SHORT, UNDER, GAP). The player can't see the voice coming, so the
  // swell waits out the pauses the export skips, and settles under the first words; pressing pause
  // stops the music sooner (a pause should sound like a pause)
  const LOW = short ? 0.055 : 0.045, HIGH = short ? 0.055 : 0.11, QUIET = 4.2, RISE = 3.5, FALL = 1.6;
  let last = 0, level = 0, up = 0, quietSince = 0; // level, up: 0..1 along the fade in and the swell
  const swell = (x) => ((1 - Math.cos(Math.PI * x)) / 2) ** 2;
  const music = (now) => {
    // this player was replaced or taken off the page: its music stops for good
    if (liveBgm !== bgm || (player && !player.isConnected)) { bgm.pause(); return; }
    const dt = Math.min(0.1, (now - (last || now)) / 1000); last = now;
    if (talking()) quietSince = 0; else if (!quietSince) quietSince = now;
    const quiet = quietSince && now - quietSince >= QUIET * 1000, want = musicOn && playing ? 1 : 0;
    up = quiet ? Math.min(1, up + dt / RISE) : Math.max(0, up - dt / FALL);
    level = want > level ? Math.min(1, level + dt / 2.5) : Math.max(0, level - dt / 0.6);
    bgm.volume = Math.min(1, (LOW + (HIGH - LOW) * swell(up)) * lift(narrator.provider) * swell(level)) * narrator.volume; // the export's curves
    if (want > 0 && bgm.paused && bgm.src) bgm.play().catch(() => {});
    if (want === 0 && level === 0 && !bgm.paused) bgm.pause();
    musicRaf = requestAnimationFrame(music);
  };
  musicRaf = requestAnimationFrame(music);
  const musicBtn = flip("Music", musicOn, () => {
    musicOn = !musicOn;
    try { localStorage.setItem(musicKey, musicOn ? "1" : "0"); } catch {}
    musicBtn.show(musicOn);
  });
  const caption = h("p", { class: "caption", "aria-live": "polite" });
  // Captions under the picture: off by default, since verbatim text on top of narration and a moving
  // picture splits attention (the redundancy principle; Adesope & Nesbit 2012 found key terms, not
  // full text, carry what benefit there is). "Key terms" shows what the beat teaches; "Full" every
  // word. With the voice off, or in a YouTube preview, they're always full.
  const CAPTION_MODES = { off: "Off", key: "Key terms", full: "Every word" };
  let capChoice = (() => { try { const v = localStorage.getItem("engram.captions"); return v in CAPTION_MODES ? v : "off"; } catch { return "off"; } })();
  const capMode = () => (yt || narrator.muted ? "full" : capChoice);
  let beatTeach = "";
  const capSelect = h("select", { class: "rate cc", "aria-label": "Captions", title: "Captions", onchange: (e) => {
    capChoice = e.target.value;
    try { localStorage.setItem("engram.captions", capChoice); } catch {}
    paintCaptionMode();
  } }, Object.entries(CAPTION_MODES).map(([k, v]) => h("option", { value: k, selected: k === capChoice }, v)));
  function paintCaptionMode() {
    const mode = capMode();
    caption.classList.toggle("cap-off", mode === "off");
    caption.classList.toggle("cap-key", mode === "key");
    capSelect.disabled = !!yt || narrator.muted;
    capSelect.value = mode; // "every word" when that's forced, whatever was chosen
    if (mode === "key") { caption.dataset.text = ""; caption.replaceChildren(beatTeach ? h("span", { class: "said" }, beatTeach) : ""); }
  }
  // a line read wrong: point at the words, and it's recorded again and replayed (and logged, so a
  // word that keeps coming out wrong can get a lasting spelling)
  const misread = h("div", { class: "misread", hidden: true, role: "group", "aria-label": "Report a misread line" });
  const misreadBtn = h("button", { class: "pm-row", type: "button", title: "Record this line again",
    "aria-expanded": "false", onclick: () => { settings.open = false; misread.hidden ? openMisread() : closeMisread(); } }, h("span", {}, "A word was read wrong"));
  const playBtn = h("button", { class: "ctl play", "aria-label": "Play", onclick: () => toggle() }, "▶");
  const prevBtn = h("button", { class: "ctl", "aria-label": "Previous", onclick: () => userJump(idx - 1) }, "⏮");
  const nextBtn = h("button", { class: "ctl", "aria-label": "Next", onclick: () => userJump(idx + 1) }, "⏭");
  const rate = h("select", { class: "rate", "aria-label": "Speed", onchange: (e) => {
    narrator.rate = Number(e.target.value); tl?.timeScale(narrator.rate);
    if (!d.rate) safeSet("rate", e.target.value); // a one-off speed doesn't become the learner's own
    logEv("rate", { data: { rate: narrator.rate } });
  } },
    [...new Set([...(d.speeds?.() || [0.8, 1, 1.15, 1.3, 1.5, 1.75, 2]), narrator.rate])].sort((a, b) => a - b)
      .map((r) => h("option", { value: r, selected: r === narrator.rate }, `${r}×`)));
  const voiceBtn = flip("Voice", !narrator.muted, () => { narrator.muted = !narrator.muted; voiceBtn.show(!narrator.muted); paintCaptionMode(); });
  const noteBtn = h("button", { class: "pm-row", type: "button", title: "Pin a note to this moment", onclick: () => { settings.open = false; openNote(); } },
    h("span", {}, "Note a problem here"), h("kbd", {}, "N"));
  const settings = h("details", { class: "player-menu", onkeydown: (e) => { if (e.key === "Escape" && settings.open) { e.stopPropagation(); settings.open = false; settings.firstElementChild.focus(); } } },
    h("summary", { class: "ctl", title: "Captions, voice and sound", "aria-label": "Video settings" }),
    h("div", { class: "pm-list" }, h("label", { class: "pm-row" }, h("span", {}, "Captions"), capSelect),
      h("label", { class: "pm-row" }, h("span", {}, "Volume"), volumeSlider(h, narrator)), voiceBtn, sfxBtn, musicBtn, misreadBtn, noteBtn));
  const elsewhere = (e) => { if (!settings.isConnected) return document.removeEventListener("pointerdown", elsewhere); if (!settings.contains(e.target)) settings.open = false; };
  setTimeout(() => document.addEventListener("pointerdown", elsewhere));
  // parts: a ~5-6 minute stretch of scenes, with a break after it (engram/parts.py)
  const partOf = (si) => video.scenes[si]?.part || 1;
  const partCount = Math.max(1, ...video.scenes.map((sc) => sc.part || 1));
  const scrub = h("div", { class: "scrub" }, video.scenes.map((sc, si) =>
    h("button", { class: `scrub-seg${si && partOf(si) !== partOf(si - 1) ? " part-start" : ""}`, style: `flex:${sc.beats.length}`, title: partCount > 1 ? `Part ${partOf(si)}: ${sc.heading}` : sc.heading, "aria-label": `Scene ${si + 1}: ${sc.heading}`, onclick: () => userJump(flat.findIndex((x) => x.si === si)) }, h("i"))));
  // a lesson left partway through picks up at the beat it was on, quick-check answers included
  const resumeBeat = resume?.beat > 0 && resume.beat < flat.length ? resume.beat : 0;
  const overlay = h("button", { class: "stage-start", onclick: () => toggle() },
    h("span", { class: "big-play" }, "▶"), h("span", {}, resumeBeat ? (flat[resumeBeat].si ? `Resume at scene ${flat[resumeBeat].si + 1} of ${video.scenes.length}` : "Pick up where you left off") : yt ? "Play the preview" : "Start the lesson"),
    resumeBeat || video.scenes.length < 2 ? null : h("span", { class: "muted small" }, `${video.scenes.length} scenes`));
  const restart = resumeBeat ? h("button", { class: "btn ghost small stage-restart", onclick: () => { savePosition?.(0); jump(0, true); } }, "Start over") : null;
  const checkScore = h("span", { class: "check-score" });
  const finish = h("div", { class: "stage-finish", hidden: true },
    h("strong", {}, yt ? "That's the whole video." : "You've seen it. Now do it."), checkScore,
    onFinish ? h("button", { class: "btn primary", onclick: onFinish }, yt ? "Render it for YouTube →" : "Continue to guided practice →") : null,
    h("button", { class: "btn ghost", onclick: () => { finish.hidden = true; keyMode = false; jump(0); play(); } }, "Watch again"),
    yt ? null : h("button", { class: "btn ghost", title: "Each concept's question and reveal, then the recap", onclick: () => startKeyMoments() }, "Replay the key moments"));
  stage.append(overlay, finish);
  if (restart) stage.append(restart);
  // fullscreen takes the whole player (stage, captions, controls). iPhone Safari only fullscreens
  // <video> elements, so there the player fills the window instead.
  const fsBtn = h("button", { class: "ctl", "aria-label": "Full screen", title: "Full screen (F)", onclick: () => toggleFullscreen() }, "⛶");
  // Fix notes: pause on a problem (N, or the settings menu), say what's wrong, and it's saved with the scene,
  // the line and the time, so whoever fixes the storyboard can find the exact spot.
  const notesPanel = h("section", { class: "fix-notes", "aria-label": "Fix notes", hidden: true });
  let notes = [], noteForm = null, curWord = -1;
  const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
  // seconds into the lesson: the beats before this one at their voiced (or estimated) length, plus
  // how far the voice is into this one. Close, not exact (scene moves and checks aren't counted).
  function lessonTime(i) {
    let t = 0;
    for (let k = 0; k < i && k < flat.length; k++) t += (timings[`${flat[k].si}.${flat[k].bi}`] || estimateWords(flat[k].b.narration))?.duration || 0;
    const a = narrator.audio;
    return t + (a && a.src && !a.ended && i === idx ? a.currentTime || 0 : 0);
  }
  function openNote() {
    if (noteForm) { noteForm.querySelector("textarea").focus(); return; }
    if (playing) pause();
    const cur = flat[idx];
    if (!cur) return;
    const at = lessonTime(idx);
    const where = `Scene ${cur.si + 1} · line ${cur.bi + 1} · ~${clock(at)}`;
    const box = h("textarea", { class: "input", rows: 3, placeholder: "What's wrong here? (an arrow lands in the wrong place, a label overlaps, the voice is ahead of the picture…)" });
    const save = h("button", { class: "btn primary small", onclick: () => submit() }, "Save note");
    const close = () => { noteForm?.remove(); noteForm = null; };
    async function submit() {
      const text = box.value.trim();
      if (!text) { box.focus(); return; }
      save.disabled = true;
      try {
        const n = await api(`/api/lessons/${encodeURIComponent(lesson.id)}/notes`, { method: "POST",
          body: { text, scene: cur.si, beat: cur.bi, at, heading: video.scenes[cur.si].heading || "", narration: cur.b.narration, word: curWord } });
        notes.push(n); paintNotes(); close(); toast("Note saved.", 1800);
      } catch (e) { save.disabled = false; toast(e.message); }
    }
    box.addEventListener("keydown", (e) => {
      e.stopPropagation(); // typing here never drives the player
      if (e.key === "Escape") { e.preventDefault(); close(); }
      else if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
    });
    noteForm = h("div", { class: "note-form", role: "dialog", "aria-label": "Note a problem" },
      h("div", { class: "note-where" }, h("strong", {}, where), h("span", { class: "muted small" }, video.scenes[cur.si].heading || "")),
      h("p", { class: "note-line muted small" }, `“${cur.b.narration}”`),
      box,
      h("div", { class: "row gap" }, save, h("button", { class: "btn ghost small", onclick: close }, "Cancel"),
        h("span", { class: "muted small" }, "Enter saves · Shift+Enter new line · Esc cancels")));
    player.append(noteForm);
    setTimeout(() => box.focus({ preventScroll: true }), 30);
  }
  function paintNotes() {
    const open = notes.filter((n) => !n.resolved).length;
    notesPanel.hidden = !notes.length;
    notesPanel.replaceChildren(
      h("div", { class: "row gap fix-notes-head" }, h("strong", {}, "Fix notes"), h("span", { class: "muted small" }, `${open} open · ${notes.length - open} fixed`)),
      h("ol", { class: "fix-notes-list" }, notes.map((n) => {
        const jumpTo = flat.findIndex((x) => x.si === n.scene && x.bi === n.beat);
        const done = h("input", { type: "checkbox", title: "Fixed", "aria-label": "Mark fixed", onchange: async (e) => {
          try { Object.assign(n, await api(`/api/lessons/${encodeURIComponent(lesson.id)}/notes/${n.id}`, { method: "PATCH", body: { resolved: e.target.checked } })); paintNotes(); }
          catch (err) { toast(err.message); }
        } });
        done.checked = !!n.resolved;
        return h("li", { class: `fix-note${n.resolved ? " resolved" : ""}` },
          done,
          h("button", { class: "note-stamp", title: "Go to this moment", disabled: jumpTo < 0, onclick: () => { jump(held(jumpTo), false); player.scrollIntoView({ block: "nearest", behavior: "smooth" }); } },
            `S${n.scene + 1} · L${n.beat + 1} · ~${clock(n.at)}`),
          h("span", { class: "note-text" }, n.text),
          h("button", { class: "btn ghost small", type: "button", "aria-label": "Delete this note", onclick: async () => {
            if (!await ask({ title: "Delete this note?", body: n.text, yes: "Delete", no: "Keep it", danger: true })) return;
            try { await api(`/api/lessons/${encodeURIComponent(lesson.id)}/notes/${n.id}`, { method: "DELETE" }); notes = notes.filter((x) => x.id !== n.id); paintNotes(); }
            catch (err) { toast(err.message); }
          } }, "Delete"));
      })));
  }
  api(`/api/lessons/${encodeURIComponent(lesson.id)}/notes`).then((list) => { notes = list; paintNotes(); }).catch(() => paintNotes());

  const player = h("div", { class: `player${video.format === "vertical" ? " vertical" : ""}` }, stage, caption,
    misread, h("div", { class: "controls" }, prevBtn, playBtn, nextBtn, scrub, rate, settings, fsBtn));
  paintCaptionMode();
  root.replaceChildren(player, notesPanel);
  const fsElement = () => document.fullscreenElement || document.webkitFullscreenElement;
  const isFull = () => fsElement() === player || player.classList.contains("filled");
  function paintFs() {
    fsBtn.setAttribute("aria-label", isFull() ? "Exit full screen" : "Full screen");
    fsBtn.title = isFull() ? "Exit full screen (F)" : "Full screen (F)";
    document.body.classList.toggle("player-filled", player.classList.contains("filled"));
  }
  function toggleFullscreen() {
    if (isFull()) {
      if (player.classList.contains("filled")) player.classList.remove("filled");
      else (document.exitFullscreen || document.webkitExitFullscreen)?.call(document)?.catch?.(() => {});
    } else {
      const req = player.requestFullscreen || player.webkitRequestFullscreen;
      const fill = () => player.classList.add("filled");
      if (!req) fill();
      else Promise.resolve(req.call(player)).catch(fill);
    }
    setTimeout(paintFs, 50);
  }
  document.addEventListener("fullscreenchange", paintFs);
  document.addEventListener("webkitfullscreenchange", paintFs);

  let idx = 0, playing = false, finished = false, token = 0, tl = null, entered = -1, voicedScene = -1, speaking = false, resumeAt = 0, closeCheck = null, started = false;
  let loggedScene = -1;
  let keyMode = false, keyBeats = new Set(); // replaying only the key moments (see startKeyMoments)
  let skipBtn = null; // "Skip to the check", offered after a reveal the learner already called

  // ---- how this viewing goes, logged for the lesson's video stats (engram/watch.py); a YouTube
  // preview isn't a learner watching
  const logging = !yt && !lesson.youtube;
  const sessionId = Math.random().toString(36).slice(2, 12);
  const pending = [];
  function logEv(type, extra = {}) {
    if (!logging) return;
    pending.push({ type, at: new Date().toISOString(), ...extra });
    if (pending.length >= 25) flushEv();
  }
  function flushEv() {
    if (!pending.length) return;
    const events = pending.splice(0);
    fetch(`/api/lessons/${lesson.id}/events`, { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
      body: JSON.stringify({ session: sessionId, events }) }).catch(() => {});
  }
  const flushTimer = setInterval(flushEv, 15000);
  const flushOnHide = () => { if (document.visibilityState === "hidden") flushEv(); };
  document.addEventListener("visibilitychange", flushOnHide);
  let logStarted = false;
  function logStart() {
    if (logStarted) return;
    logStarted = true;
    logEv("start", { data: { rate: narrator.rate, music: musicOn, captions: capMode(), sfx: sfx.enabled,
      theme: d.videoTheme?.() || "", voice: narrator.provider || "", resumed: resumeBeat > 0,
      ...(d.warmVoice !== undefined ? { warm_voice: d.warmVoice } : {}) } });
  }
  const checked = new Map(Object.entries(resumeBeat ? resume.checks || {} : {}).map(([k, v]) => [Number(k), v]));
  // scene index -> the answer given before its reveal ({pick, right}; right is null when it can't be marked)
  const guessed = new Map();
  const told = new Set(); // scenes whose answer has been shown back after the payoff
  let watched = !!d.watched; // seen to the end, now or on an earlier visit: free to go anywhere
  // scene index -> a promise of the second question, for a check missed and now being replayed
  const retry = new Map();
  let savedBeat = -1;
  function savePos(i) {
    if (i === savedBeat) return;
    savedBeat = i;
    savePosition?.(i, Object.fromEntries(checked));
  }

  function paintScrub() {
    const cur = flat[idx];
    [...scrub.children].forEach((seg, si) => {
      const n = video.scenes[si].beats.length;
      seg.firstChild.style.width = `${!cur ? 0 : si < cur.si ? 100 : si > cur.si ? 0 : ((cur.bi + 1) / n) * 100}%`;
    });
  }

  function showCaption(text, upto) {
    curWord = upto;
    if (capMode() !== "full") return; // off, or key terms (set per beat in paintCaptionMode)
    if (caption.dataset.text !== text) {
      caption.dataset.text = text;
      // "\u2060" is a spoken word that shows as nothing ("cap" of "cap F"): its slot keeps the timing
      caption.replaceChildren(...text.split(/\s+/).filter(Boolean).flatMap((w) => w === "\u2060" ? [h("span", {})] : [h("span", {}, w), " "]));
    }
    [...caption.querySelectorAll("span")].forEach((s, i) => s.classList.toggle("said", i <= upto));
  }

  const runTl = (t) => new Promise((resolve) => {
    tl = t;
    t.timeScale(narrator.rate);
    t.eventCallback("onComplete", resolve);
    t.play();
  });

  async function playFrom(i) {
    if (i >= flat.length) return end();
    const my = ++token;
    idx = i; resumeAt = i;
    const { si, bi, b } = flat[i];
    paintScrub();
    if (!keyMode) savePos(i); // a key-moments replay doesn't move where the lesson resumes
    if (keyMode && !keyBeats.has(i)) { // the key moments: on to the next one, or the end
      const nx = flat.findIndex((x, k) => k > i && keyBeats.has(k));
      return nx < 0 ? end() : jump(nx, true);
    }
    if (!keyMode && loggedScene !== si) { loggedScene = si; logEv("scene", { scene: si }); } // reached, by playing or by a seek
    if (localVoice() && voicedScene !== si) {
      voicedScene = si;
      await voiceScene(si, i, my);
      if (my !== token || !playing) return;
    }
    if (entered !== si) {
      const t = gsap.timeline({ paused: true });
      motion.enterScene(t, si, 0, { instant: si === 0 });
      entered = si;
      hideSkip();
      caption.replaceChildren(); caption.dataset.text = "";
      await runTl(t);
      if (my !== token || !playing) return;
    }
    // the next lines are asked for before waiting on this one, so the voice works ahead meanwhile
    // (this line is asked for first and made first)
    const voicing = narrator.prepare(spoken(b), i);
    if (!localVoice()) narrator.prefetch(flat.slice(i + 1, i + 5).map((x) => spoken(x.b)), i + 1);
    const voiced = localVoice() ? await voiceNote([voicing], my).then(() => voicing) : await voicing;
    if (my !== token) return;
    const timing = voiced || estimateWords(b.narration);
    timings[`${si}.${bi}`] = timing;
    // record the scene's quiz audio (the question and both replies) while its last lines play,
    // so the answer is spoken the moment it's picked instead of after a fresh recording
    const ck = video.scenes[si].check;
    // (filed after the scene's last line, where the check plays, so it doesn't take the voice's time
    // from lines that come first)
    const lastOfScene = flat.findLastIndex((x) => x.si === si);
    if (ck && lastOfScene - i < 3 && !localVoice()) narrator.prefetch(checkLines(ck), lastOfScene + 0.5, 0.1);
    beatTeach = b.teach || "";
    if (capMode() === "key") paintCaptionMode();
    const t = gsap.timeline({ paused: true });
    // the voice's word timings, or an estimate over the clip when it gave none (Qwen)
    const starts = spokenStarts(b.narration, timing);
    const { payoff } = motion.addActions(t, b, actionTimes(b, starts), i, 0, starts);
    speaking = true;
    const done = runTl(t);
    await narrator.speak(spoken(b), (w) => showCaption(b.narration, w));
    if (my !== token) return;
    await done;
    speaking = false;
    if (my !== token) return;
    resumeAt = asksAt(i) ? i : i + 1; // paused before its question came up: the line plays again, then asks
    if (!playing) return;
    if (payoff && guessed.get(si) && !told.has(si)) { told.add(si); showGuess(guessed.get(si), predictOf(si)); }
    if (payoff && !keyMode) offerSkip(si);
    await wait(payoff ? POST_REVEAL : 0.12);
    if (my !== token || !playing) return;
    if (asksAt(i)) {
      const outcome = await askPredict(si, b.predict);
      if (outcome !== "continue") return;
      resumeAt = i + 1;
      if (!playing) return;
    }
    if (flat[i + 1]?.si !== si && !(await afterScene(si, my))) return;
    playFrom(i + 1);
  }

  // whether the video stops after beat i to ask (a replay after a missed check doesn't ask again)
  const asksAt = (i) => !!flat[i]?.b.predict && !yt && !keyMode && !guessed.has(flat[i].si) && !retry.has(flat[i].si);

  // What follows a scene: its quick check, and at the end of a part, the break. False when the
  // video shouldn't go on by itself (paused, replaying the key part, stopped at a break).
  async function afterScene(si, my) {
    hideSkip();
    if (keyMode) return true;
    const check = video.scenes[si].check;
    if (check && yt) {
      const outcome = await youtubeCheck(si);
      if (outcome !== "continue" || !playing) return false;
    } else if (check && retry.has(si)) {
      const second = await retry.get(si);
      retry.delete(si);
      if (my !== token || !playing) return false;
      if (second) {
        const outcome = await askCheck(si, second, true);
        if (outcome !== "continue" || !playing) return false;
      }
    } else if (check && !checked.has(si)) {
      const outcome = await askCheck(si, check);
      if (outcome === "rewatch") { jump(keyPart(si), true); return false; }
      if (outcome !== "continue" || !playing) return false;
    }
    const next = video.scenes[si + 1];
    if (!yt && next && partOf(si + 1) !== partOf(si) && my === token) {
      const outcome = await partBreak(partOf(si), si);
      if (outcome === "stop") {
        const at = flat.findIndex((x) => x.si === si + 1);
        pause(); savePos(at); resumeAt = at;
        stage.append(stopNote(partOf(si + 1)));
        return false;
      }
      if (outcome !== "continue" || !playing) return false;
    }
    return my === token;
  }

  // the voice reads `say` (pronunciation-fixed, same word count) and the caption shows narration
  const spoken = (b) => (b.say && b.say.split(/\s+/).length === b.narration.split(/\s+/).length ? b.say : b.narration);

  flat.forEach((x, i) => {
    narrator.deliveries.set(spoken(x.b), x.b.delivery || "");
    narrator.contexts.set(spoken(x.b), [flat[i - 1], flat[i + 1]].map((n) => (n ? spoken(n.b) : "")));
  });
  const wait = (s) => new Promise((r) => setTimeout(r, (s * 1000) / narrator.rate));

  // the play button always shows what a press will do (pause while playing, play while not)
  function paintPlay() {
    playBtn.classList.toggle("is-playing", playing && !finished); // ground.js holds still meanwhile
    if (finished) { playBtn.textContent = "↺"; playBtn.setAttribute("aria-label", "Replay"); return; }
    playBtn.textContent = playing ? "❚❚" : "▶";
    playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
  }

  function play() {
    if (!started && resumeBeat) jump(resumeBeat, false); // first play of a lesson left partway: rebuild up to that beat
    overlay.hidden = true; finish.hidden = true; started = true; restart?.remove();
    stage.querySelector(".part-stopped")?.remove();
    playing = true; finished = false;
    logStart();
    paintPlay();
    // Safari only lets audio start inside a click: start the bed here (silent; it rises in the loop)
    if (musicOn && bgm.src && bgm.paused) { bgm.play().catch(() => {}); }
    if (closeCheck) { if (yt) narrator.resume(); return; }
    if (asksAt(resumeAt)) jump(resumeAt, true); // the line that asks plays again from its start, then the question
    else if (speaking && tl && tl.paused()) { tl.resume(); narrator.resume(); }
    else playFrom(resumeAt);
  }
  function pause() {
    if (playing) logEv("pause", { scene: flat[idx]?.si, beat: idx });
    playing = false;
    paintPlay();
    tl?.pause(); narrator.pause();
  }
  function toggle() { playing ? pause() : finished ? (finished = false, keyMode = false, jump(0), play()) : play(); }
  const held = (i) => (yt || watched ? i : heldAt(flat, (si) => guessed.has(si), i, resumeBeat));
  // a jump the learner asked for (a rewind or a skip ahead), logged as a seek. A skip ahead stops at the
  // first question not answered yet
  function userJump(i) {
    const want = Math.max(0, Math.min(flat.length - 1, i)), to = held(want);
    if (to < want) {
      if (to === idx && started) return askNow();
      if (to > idx) toast("There's a question to answer first.", 2600);
    }
    if (to !== idx) logEv("seek", { scene: flat[idx]?.si, beat: idx, data: { from: idx, to } });
    jump(to);
  }

  // a skip pressed while its question is what's next: the question comes up now
  function askNow() {
    const card = stage.querySelector(".stage-predict .check-card");
    if (card) {
      card.classList.remove("shake"); void card.offsetWidth; card.classList.add("shake");
      card.querySelector("input, .choice")?.focus({ preventScroll: true });
    } else if (!playing) play();
    else if (speaking) { // cut the line short, its picture finished
      const sound = motion.sfx;
      motion.sfx = null;
      tl?.progress(1);
      motion.sfx = sound;
      narrator.stop();
    }
  }

  // Seek: rebuild the canvas as it stands just before beat i, without animating.
  function jump(i, keepPlaying = playing) {
    i = Math.max(0, Math.min(flat.length - 1, i));
    token++;
    narrator.newRun?.(); // the voice makes the new position's lines before the old one's leftovers
    voicedScene = -1; headStarted = false; // a local voice gets a head start again from the new position
    closeCheck?.();
    hideSkip();
    stage.querySelector(".part-stopped")?.remove();
    narrator.stop();
    tl?.kill();
    motion.reset();
    const target = flat[i];
    motion.sfx = null; // rebuilding up to the beat is silent
    // the canvas from the target's scene on: earlier scenes are off screen once it's entered (and
    // rebuilding a long video from the start took about a second); the whole video when this scene
    // reaches back to something an earlier one made
    const from = standsAlone(video, target.si) ? target.si : 0;
    const ff = buildFilm(motion, video, timings, { until: { scene: target.si, beat: target.bi }, from });
    motion.seekQuietly(ff.tl, ff.tl.duration());
    ff.tl.kill();
    motion.sfx = liveSfx;
    motion.sync();
    entered = target.si;
    idx = resumeAt = i; speaking = false; finished = false;
    overlay.hidden = true; finish.hidden = true; started = true; restart?.remove();
    paintScrub();
    beatTeach = target.b.teach || "";
    showCaption(target.b.narration, -1);
    playing = keepPlaying;
    paintPlay();
    if (playing) playFrom(i);
  }

  function closeMisread() {
    misread.hidden = true; misread.replaceChildren(); misreadBtn.setAttribute("aria-expanded", "false");
  }
  function openMisread() {
    const cur = flat[idx];
    if (!cur) return;
    pause();
    misreadBtn.setAttribute("aria-expanded", "true");
    if (narrator.provider === "browser" || narrator.muted) {
      misread.replaceChildren(h("p", { class: "misread-status" }, narrator.muted ? "The voice is off, so there's nothing to record again." :
        "The browser's own voice can't be recorded again. Pick another voice in the sidebar."),
        h("button", { class: "btn ghost small", onclick: closeMisread }, "Close"));
      misread.hidden = false;
      return;
    }
    const shown = cur.b.narration.split(/\s+/).filter(Boolean);
    const said = spoken(cur.b).split(/\s+/).filter(Boolean);
    const picked = new Set();
    const status = h("p", { class: "misread-status" }, "Tap the words that came out wrong, if you can tell which, then record the line again.");
    const go = h("button", { class: "btn primary small", onclick: async () => {
      go.disabled = true; status.textContent = "Recording the line again…";
      const words = [...picked].sort((a, b) => a - b).map((i) => shown[i] + (said[i] && said[i] !== shown[i] ? ` (sent as "${said[i]}")` : ""));
      try {
        await narrator.redo(spoken(cur.b), { caption: cur.b.narration, words, lesson: lesson.id });
        if (flat[idx] !== cur) return closeMisread();
        closeMisread(); jump(idx, false); play();
      } catch (e) { status.textContent = `Couldn't record it again: ${e.message}`; go.disabled = false; }
    } }, "Record it again");
    misread.replaceChildren(
      h("div", { class: "misread-words" }, shown.map((w, i) => w === "\u2060" ? null : h("button", { type: "button", class: "misread-word", "aria-pressed": "false",
        onclick: (e) => { picked.has(i) ? picked.delete(i) : picked.add(i); e.currentTarget.setAttribute("aria-pressed", String(picked.has(i))); } }, w))),
      status,
      h("div", { class: "misread-actions" }, go, h("button", { class: "btn ghost small", onclick: closeMisread }, "Cancel")));
    misread.hidden = false;
    misread.querySelector(".misread-word")?.focus();
  }
  misread.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closeMisread(); settings.firstElementChild.focus(); } });

  function end() {
    const wasKey = keyMode;
    keyMode = false; stage.querySelector(".key-badge")?.remove();
    if (!wasKey) logEv("end");
    playing = false; finished = true;
    paintPlay();
    finish.hidden = false;
    checkScore.textContent = checked.size ? `Quick checks: ${[...checked.values()].filter(Boolean).length} of ${checked.size} right` : "";
    if (wasKey) return;
    watched = true;
    savedBeat = 0; savePosition?.(0); // watched to the end: next time starts fresh
    markDone(lesson.id, "visualize");
  }

  // exactly what the voice says for a quiz: [question, reply if right, reply if wrong]
  function checkLines(check) {
    const why = check.explanation || "";
    return [toSpeech(check.question), toSpeech(`Right. ${why}`), toSpeech(`Not quite. ${why}`)];
  }

  // A voice that runs on this computer (Qwen, Kokoro, the Mac's voice) makes a line in about the time
  // it takes to say, so it can't keep up line by line: each scene's lines (its quick check and reveal
  // too) are asked for when the scene starts, with the next scene's behind them, and the first few are
  // waited for behind a "Loading your voice" note. ElevenLabs answers faster than it plays and keeps
  // looking a few lines ahead.
  const localVoice = () => ["qwen", "kokoro", "say"].includes(narrator.provider) && !narrator.muted;
  function sceneVoice(si, from = 0) {
    const out = [];
    flat.forEach((x, k) => { if (x.si === si && k >= from) out.push([spoken(x.b), k]); });
    const last = flat.findLastIndex((x) => x.si === si);
    const extra = yt ? [yt.reveals?.[si]?.ask, yt.reveals?.[si]?.reveal] : video.scenes[si]?.check ? checkLines(video.scenes[si].check) : [];
    extra.filter(Boolean).forEach((t, j) => out.push([t, last + 0.5 + j * 0.1]));
    return out;
  }
  function loadScene(si, from = 0) {
    if (si < 0 || si >= video.scenes.length) return [];
    return sceneVoice(si, from).map(([t, at]) => narrator.load(t, at));
  }
  // Before the first line plays, about HEAD_START_WORDS of narration is made (past a short hook into
  // the next scene: waiting per scene stopped the video for half a minute after an 8-second hook);
  // then each scene asks for all its lines and the next scene's, in order, and the voice, working
  // faster than playback, stays ahead. If a line still isn't ready, the note shows instead of silence.
  const HEAD_START_WORDS = 50; // about 20 seconds of speech
  let headStarted = false;
  function voiceNote(promises, my) {
    let done = 0, shown = null;
    const count = h("span", { class: "muted small" });
    const bar = h("i", { style: "width:0%" });
    const note = h("div", { class: "stage-loading", role: "status" },
      h("strong", {}, "Loading your voice"), h("div", { class: "progress" }, bar), count);
    const paint = () => {
      count.textContent = promises.length > 1 ? `${done} of ${promises.length} lines ready` : "Almost there";
      bar.style.width = `${Math.round((done / Math.max(1, promises.length)) * 100)}%`;
    };
    shown = setTimeout(() => { if (my === token) { paint(); stage.append(note); } }, 400);
    promises.forEach((p) => p.finally(() => { done++; paint(); }));
    return Promise.all(promises.map((p) => p.catch(() => null))).then(() => { clearTimeout(shown); note.remove(); });
  }
  async function voiceScene(si, from, my) {
    const lines = loadScene(si, from);
    loadScene(si + 1);
    let need = lines.slice(0, 1);
    if (!headStarted) { // the first play (or a skip): enough speech in hand to stay ahead
      headStarted = true;
      need = [];
      let words = 0;
      for (let k = from; k < flat.length && (words < HEAD_START_WORDS || need.length < 2); k++) {
        need.push(narrator.load(spoken(flat[k].b), k));
        words += flat[k].b.narration.split(/\s+/).length;
      }
    }
    await voiceNote(need, my);
  }

  // The exported video's pause-and-think segment, played live: the question is read, then the
  // countdown runs, then the reveal is narrated. It runs on its own clock that stops
  // while paused, and follows the speed setting.
  function youtubeCheck(si) {
    return new Promise((resolve) => {
      const r = yt.reveals?.[si];
      if (!r) return resolve("continue");
      // the countdown is set once the question has been read (it ran during the question, and a long
      // one was cut off by the reveal)
      const c = { ...r, hold: yt.hold, start: 0, timer_at: Infinity, reveal_at: Infinity, end: Infinity };
      const card = checkOverlay(stage, { [si]: c });
      let t = 0, last = performance.now(), raf = 0, revealed = false, over = false, counted = 99;
      const cue = (k) => { const s = cardSound(k); if (s) playSound(s, 1, talking()); };
      cue("appear");
      caption.replaceChildren(); caption.dataset.text = "";
      narrator.speak(r.ask, (w) => showCaption(r.ask_caption || r.ask, w)).then(() => {
        if (over || revealed) return;
        c.timer_at = t + 0.4; c.reveal_at = c.timer_at + c.hold;
      });
      const finish = (outcome) => {
        if (over) return;
        over = true; cancelAnimationFrame(raf); card.remove(); closeCheck = null; narrator.stop(); resolve(outcome);
      };
      const tick = (now) => {
        if (over) return;
        if (playing) t += ((now - last) / 1000) * narrator.rate;
        last = now;
        const left = Math.ceil(c.reveal_at - t);
        // the last seconds tick down: 3, 2, 1 (the frame it reaches zero is the reveal's chime, alone)
        if (!revealed && left >= 1 && left <= 3 && left < counted) { counted = left; cue("count"); }
        if (!revealed && t >= c.reveal_at) {
          revealed = true;
          cue("reveal");
          narrator.stop();
          narrator.speak(r.reveal, (w) => showCaption(r.reveal_caption || r.reveal, w)).then(() => { if (!over) c.end = t + 1.2; });
        }
        card.at(t);
        if (t >= c.end) return finish("continue");
        raf = requestAnimationFrame(tick);
      };
      closeCheck = () => finish("closed");
      raf = requestAnimationFrame(tick);
    });
  }

  const predictOf = (si) => video.scenes[si].beats.find((x) => x.predict)?.predict;

  // where a replay after a missed check starts: the scene's question (its predict beat), else a
  // couple of beats before its payoff, else the scene's start
  function keyPart(si) {
    const beats = video.scenes[si].beats;
    const pay = beats.findIndex((b) => (b.actions || []).some((a) => a.do === "payoff"));
    const ask = beats.findIndex((b) => b.predict);
    const bi = ask >= 0 && (pay < 0 || ask < pay) ? ask : pay > 0 ? Math.max(0, pay - 2) : 0;
    return flat.findIndex((x) => x.si === si && x.bi === bi);
  }

  // every answer is recorded as a practice card (a miss comes back in minutes); a YouTube preview isn't practice
  function record(si, right, variant = false) {
    if (yt || lesson.youtube) return;
    api(`/api/lessons/${lesson.id}/checks`, { method: "POST", body: { scene: si, right, variant } }).catch(() => {});
  }

  // Before a scene's reveal the learner works its answer out: typed, or picked where the choices are the
  // point. Nothing says whether it's right: the reveal does. The picture stays in view above the card, since that's what they reason from.
  function askPredict(si, p) {
    return new Promise((resolve) => {
      const free = !p.choices?.length;
      const done = (outcome) => { box.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); resolve(outcome); };
      const commit = (pick) => {
        const right = pick == null ? null : free ? markTyped(p, pick) : pick === p.answer; // pick null: "I don't know yet"
        guessed.set(si, { pick, right });
        logEv("predict", { scene: si, data: { right, skipped: pick == null } });
        done("continue");
      };
      let buttons = [], field = null, body;
      if (free) {
        field = h("input", { class: "input", type: "text", maxlength: "140", "aria-label": "Your answer", placeholder: "Your answer", autocomplete: "off",
          onkeydown: (e) => { if (e.key === "Enter" && field.value.trim()) { e.preventDefault(); commit(field.value.trim()); } } });
        body = h("form", { class: "guess-free", onsubmit: (e) => { e.preventDefault(); if (field.value.trim()) commit(field.value.trim()); } },
          field, h("button", { class: "btn primary", type: "submit" }, "Lock it in"));
      } else {
        const choices = p._order || (p._order = shuffle(p.choices)), look = choiceLook(p, rich);
        buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => choose(k) },
          h("span", { class: "key" }, String.fromCharCode(65 + k)), look.body(c)));
        body = h("div", { class: `choices ${look.cls}` }, buttons);
      }
      const box = h("div", { class: "stage-check stage-predict", role: "dialog", "aria-label": "Work it out first" },
        h("div", { class: "check-card" },
          h("p", { class: "question" }, rich(p.prompt)),
          body,
          h("div", { class: "guess-foot" },
            h("span", {}, "Work it out first", h("span", { class: "guess-next" }, ". The answer comes next.")),
            h("button", { class: "guess-skip", type: "button", onclick: () => { if (!box.dataset.locked) commit(null); } }, "I don't know yet"))));
      stage.append(box);
      setTimeout(() => (field || buttons[0])?.focus({ preventScroll: true }), 60);
      // a pick shows for a moment before the video moves on, so the click registers
      function choose(k) {
        if (box.dataset.locked) return;
        box.dataset.locked = "1";
        buttons.forEach((b, j) => { b.disabled = true; b.classList.toggle("chosen", j === k); });
        setTimeout(() => commit(buttons[k].dataset.value), 380);
      }
      function keys(e) {
        if (free || e.target === field || e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select")) return; // Ctrl+C, a note being typed
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (k >= 0 && buttons[k] && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); choose(k); }
        else if (e.code === "Space") e.stopPropagation();
      }
      document.addEventListener("keydown", keys, true);
      closeCheck = () => done("closed");
    });
  }

  // after the payoff, what they answered comes back for a few seconds beside the answer (the next beat explains
  // the tempting wrong one)
  function showGuess(g, p) {
    stage.querySelector(".guess-note")?.remove();
    if (g.pick == null && !p?.answer) return;
    const verdict = g.right === true ? h("span", { class: "verdict good" }, "Right")
      : p?.answer ? h("span", { class: "guess-line" }, h("span", { class: "guess-label" }, "Answer"), h("span", { class: "guess-pick" }, rich(p?.answer || ""))) : null;
    const note = h("div", { class: `guess-note${g.right === true ? " good" : ""}`, role: "status" },
      g.pick == null ? null : h("span", { class: "guess-line" }, h("span", { class: "guess-label" }, "You said"), h("span", { class: "guess-pick" }, rich(g.pick)),
        g.right === true ? verdict : g.right === false ? h("span", { class: "verdict bad" }, "Not quite") : null),
      g.right === true ? null : verdict);
    stage.append(note);
    setTimeout(() => { note.classList.add("leaving"); setTimeout(() => note.remove(), 400); }, 5000 / narrator.rate);
  }

  // second: the other question on the same idea, after a miss and a replay. Only the first try
  // counts toward the score; both become practice cards.
  function askCheck(si, check, second = false) {
    return new Promise((resolve) => {
      let answered = false;
      const choices = check._order || (check._order = shuffle(check.choices)), look = choiceLook(check, rich);
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const done = (outcome) => { box.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); narrator.stop(); resolve(outcome); };
      const buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => pick(c) }, h("span", { class: "key" }, String.fromCharCode(65 + k)), look.body(c)));
      const box = h("div", { class: "stage-check", role: "dialog", "aria-label": "Quick check" },
        h("div", { class: `check-card${look.pics ? " wide" : ""}` }, h("div", { class: "eyebrow" }, second ? "One more, from another angle" : `Quick check · scene ${si + 1} of ${video.scenes.length}`),
          h("p", { class: "question" }, rich(check.question)), h("div", { class: `choices ${look.cls}` }, buttons), feedback));
      stage.append(box);
      caption.replaceChildren(); caption.dataset.text = "";
      if (!narrator.muted) narrator.speak(checkLines(check)[0]);
      setTimeout(() => buttons[0]?.focus({ preventScroll: true }), 60);
      function pick(c) {
        if (answered) return;
        answered = true;
        const right = c === check.answer;
        if (!second) checked.set(si, right);
        record(si, right, second);
        logEv("check", { scene: si, data: { right, first: !second } });
        // the second question is fetched (or written, for an older video) while the key part replays
        const again = !right && !second && !yt;
        for (const b of buttons) { b.disabled = true; if (b.dataset.value === check.answer) b.classList.add("correct"); else if (b.dataset.value === c) b.classList.add("wrong"); }
        const cont = h("button", { class: "btn primary", onclick: () => done("continue") }, si + 1 < video.scenes.length ? "Next scene →" : "Finish →");
        feedback.replaceChildren(h("div", { class: `fb ${right ? "good" : "bad"}` }, h("strong", {}, right ? "Right. " : "Not quite. "), rich(check.explanation || "")),
          h("div", { class: "row gap" }, again ? h("button", { class: "btn", onclick: () => {
            retry.set(si, api(`/api/lessons/${lesson.id}/checks/${si}/variant`, { method: "POST" }).catch(() => null));
            done("rewatch");
          } }, "↺ Replay the key part, then try another") : null, cont));
        if (!narrator.muted && check.explanation) narrator.speak(checkLines(check)[right ? 1 : 2]);
        cont.focus({ preventScroll: true });
        cont.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
      function keys(e) {
        if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select")) return; // Ctrl+C, a note being typed
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (!answered && k >= 0 && buttons[k] && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); pick(buttons[k].dataset.value); }
        else if (e.code === "Space") e.stopPropagation();
      }
      document.addEventListener("keydown", keys, true);
      closeCheck = () => done("closed");
    });
  }

  // ---- skip-ahead: a learner who called the reveal and got the last check right on the first try
  // already knows this; what's left of the scene (the second example, the mistake) is theirs to skip
  // (the expertise reversal effect: help that novices need slows down those who don't)
  function offerSkip(si) {
    if (yt || skipBtn || guessed.get(si)?.right !== true || !video.scenes[si].check || checked.has(si)) return;
    const before = video.scenes.slice(0, si).map((sc, k) => k).filter((k) => video.scenes[k].check).pop();
    if (before != null && checked.get(before) !== true) return;
    const last = flat.findLastIndex((x) => x.si === si);
    if (last <= idx) return;
    skipBtn = h("button", { class: "btn small stage-skip", onclick: () => {
      logEv("skip", { scene: si, beat: idx });
      hideSkip();
      token++; narrator.stop(); tl?.kill(); speaking = false;
      const my = token;
      afterScene(si, my).then((go) => { if (go && my === token && playing) last + 1 < flat.length ? jump(last + 1, true) : end(); });
    } }, "You've got this: skip to the check");
    stage.append(skipBtn);
  }
  function hideSkip() { skipBtn?.remove(); skipBtn = null; }

  // ---- the key moments: each concept's question and reveal, then the recap, for a quick review
  function keyMoments() {
    const keep = new Set();
    video.scenes.forEach((sc, si) => {
      if (sc.kind === "recap") flat.forEach((x, k) => { if (x.si === si) keep.add(k); });
      if (sc.kind !== "concept") return;
      const pay = sc.beats.findIndex((b) => (b.actions || []).some((a) => a.do === "payoff"));
      const from = keyPart(si);
      const to = flat.findIndex((x) => x.si === si && x.bi === Math.min(sc.beats.length - 1, (pay < 0 ? 0 : pay) + 1));
      for (let k = from; k >= 0 && k <= to; k++) keep.add(k);
    });
    return keep;
  }
  function startKeyMoments() {
    keyBeats = keyMoments();
    if (!keyBeats.size) return;
    keyMode = true; finish.hidden = true; finished = false;
    stage.querySelector(".key-badge")?.remove();
    stage.append(h("div", { class: "key-badge", role: "status" }, h("span", {}, "Key moments"),
      h("button", { class: "linkish", onclick: () => { keyMode = false; stage.querySelector(".key-badge")?.remove(); } }, "Watch it all")));
    jump(Math.min(...keyBeats), false);
    play();
  }

  // ---- the break between parts: the part's key frames, a short cumulative quiz, one question to
  // explain in their own words, then on or stop here. All of it optional; none of it blocks.
  // (Segmenting: Rey et al. 2019; interpolated tests: Szpunar et al. 2013; self-explanation: Bisra et al. 2018)
  const stills = new Map(); // scene index -> the picture right after its payoff

  // the canvas just after a scene's payoff, built off screen the way a seek rebuilds it
  async function still(si) {
    if (stills.has(si)) return stills.get(si);
    const sc = video.scenes[si];
    const pay = sc.beats.findIndex((b) => (b.actions || []).some((a) => a.do === "payoff"));
    const bi = Math.min(sc.beats.length, (pay < 0 ? sc.beats.length - 1 : pay) + 1);
    const host = h("div", { class: "still-host", "aria-hidden": "true" });
    player.append(host);
    let svg = null;
    try {
      await new Promise((r) => requestAnimationFrame(r));
      const m = new Motion(host, video);
      const ff = buildFilm(m, video, timings, { until: { scene: si, beat: bi }, from: standsAlone(video, si) ? si : 0 });
      m.seekQuietly(ff.tl, ff.tl.duration());
      ff.tl.kill(); m.sync();
      // the frame's layers at the size they were drawn, scaled to wherever the still is put
      const [back, front] = m.stage.stills(), shot = (src) => src && h("img", { class: "m-shot", src, alt: "" });
      svg = h("div", { class: "still-frame" }, shot(back), m.svg.cloneNode(true), shot(front), m.hud.cloneNode(true));
      const { clientWidth: w, clientHeight: ht } = host;
      Object.assign(svg.style, { width: `${w}px`, height: `${ht}px` });
      svg.fit = (box) => new ResizeObserver(() => { svg.style.transform = `scale(${box.clientWidth / w})`; }).observe(box);
      m.destroy();
    } catch { svg = null; }
    host.remove();
    stills.set(si, svg);
    return svg;
  }

  function partBreak(part, lastScene) {
    return new Promise((resolve) => {
      logEv("break", { data: { part } });
      const scenes = video.scenes.map((sc, k) => k).filter((k) => partOf(k) === part && video.scenes[k].kind === "concept");
      const title = video.parts?.[part - 1]?.title || "";
      const board = h("div", { class: "part-board" }, scenes.map((k) => {
        const frame = h("div", { class: "still" });
        still(k).then((svg) => { if (svg) { frame.replaceChildren(svg); svg.fit(frame); } else frame.classList.add("none"); });
        return h("figure", {}, frame, h("figcaption", {}, video.scenes[k].heading));
      }));
      // the quiz: each scene's other question (a new angle on what was just checked), plus one from
      // an earlier part, at most three
      const pool = scenes.filter((k) => video.scenes[k].check).map((k) => ({ si: k, ck: video.scenes[k].check.variant || video.scenes[k].check, variant: !!video.scenes[k].check.variant }));
      const earlier = video.scenes.map((sc, k) => k).filter((k) => partOf(k) < part && video.scenes[k].check);
      const qs = shuffle(pool).slice(0, earlier.length ? 2 : 3);
      if (earlier.length) { const k = earlier[Math.floor(Math.random() * earlier.length)]; qs.push({ si: k, ck: video.scenes[k].check, variant: false, earlier: true }); }
      const step = h("div", { class: "part-step" });
      let qi = 0, right = 0;
      const continueBtn = h("button", { class: "btn primary", onclick: () => done("continue") }, `Continue to part ${part + 1}`);
      const stopBtn = h("button", { class: "btn ghost", onclick: () => done("stop") }, "Stop here for now");
      const box = h("div", { class: "stage-check part-break", role: "dialog", "aria-label": `Break after part ${part}` },
        h("div", { class: "check-card part-card" },
          h("div", { class: "part-head" },
            h("h3", {}, `Part ${part} of ${partCount} done`),
            title ? h("p", { class: "part-title" }, title) : null),
          board, step,
          h("div", { class: "part-actions" }, continueBtn, stopBtn)));
      function done(outcome) {
        box.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); narrator.stop();
        logEv(outcome === "stop" ? "stop" : outcome === "continue" ? "continue" : "leave", { data: { part } });
        resolve(outcome);
      }
      function question() {
        if (qi >= qs.length) return reflectStep();
        const { si, ck, variant, earlier: old } = qs[qi];
        const choices = shuffle(ck.choices), look = choiceLook(ck, rich);
        const fb = h("div", { class: "feedback", "aria-live": "polite" });
        let answered = false;
        const buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => pick(c) }, h("span", { class: "key" }, String.fromCharCode(65 + k)), look.body(c)));
        function pick(c) {
          if (answered) return;
          answered = true;
          const ok = c === ck.answer;
          right += ok;
          record(si, ok, variant);
          logEv("quiz", { scene: si, data: { right: ok, earlier: !!old } });
          for (const b of buttons) { b.disabled = true; if (b.dataset.value === ck.answer) b.classList.add("correct"); else if (b.dataset.value === c) b.classList.add("wrong"); }
          const next = h("button", { class: "btn", onclick: () => { qi++; question(); } }, qi + 1 < qs.length ? "Next question" : "Next");
          fb.replaceChildren(h("div", { class: `fb ${ok ? "good" : "bad"}` }, h("strong", {}, ok ? "Right. " : "Not quite. "), rich(ck.explanation || "")), h("div", { class: "row gap" }, next));
          next.focus({ preventScroll: true });
          next.scrollIntoView({ block: "nearest", behavior: "smooth" });
        }
        step.replaceChildren(
          h("p", { class: "part-label" }, `Quick review · ${qi + 1} of ${qs.length}${old ? " · from earlier" : ""}`),
          h("p", { class: "question" }, rich(ck.question)), h("div", { class: `choices ${look.cls}` }, buttons), fb);
        step._pick = (k) => buttons[k] && !answered && pick(buttons[k].dataset.value);
        buttons[0]?.focus({ preventScroll: true });
      }
      function reflectStep() {
        step._pick = null;
        const score = qs.length ? h("p", { class: "part-score" }, `Review: ${right} of ${qs.length} right.`) : null;
        const field = h("textarea", { class: "input", rows: 3, maxlength: "1000", "aria-label": "Your explanation", placeholder: "In your own words…" });
        const fb = h("div", { class: "feedback", "aria-live": "polite" });
        const send = h("button", { class: "btn", onclick: async () => {
          if (!field.value.trim()) return field.focus();
          send.disabled = true; send.textContent = "Checking…";
          try {
            const r = await api(`/api/lessons/${lesson.id}/parts/${part}/reflect`, { method: "POST", body: { answer: field.value } });
            logEv("reflect", { data: { part, right: r.correct } });
            fb.replaceChildren(h("div", { class: `fb ${r.correct ? "good" : "bad"}` }, h("strong", {}, r.correct ? "Yes. " : "Almost. "), r.feedback));
            fb.scrollIntoView({ block: "nearest", behavior: "smooth" });
            send.textContent = "Checked";
          } catch (e) { fb.replaceChildren(h("p", { class: "muted small" }, `Couldn't check it: ${e.message}`)); send.disabled = false; send.textContent = "Check my answer"; }
        } }, "Check my answer");
        const prompt = h("p", { class: "question" }, "…");
        step.replaceChildren(score || "", h("p", { class: "part-label" }, "Explain it"), prompt, field, h("div", { class: "row gap" }, send), fb);
        api(`/api/lessons/${lesson.id}/parts/${part}`).then((r) => { prompt.replaceChildren(rich(r.prompt)); })
          .catch(() => { prompt.textContent = "In a sentence or two, what was the key idea of this part, and why does it work?"; });
        continueBtn.focus({ preventScroll: true });
      }
      function keys(e) {
        if (e.target.closest("textarea, input")) return;
        if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select")) return; // Ctrl+C, a note being typed
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (k >= 0 && step._pick && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); step._pick(k); }
        else if (e.code === "Space") e.stopPropagation();
      }
      document.addEventListener("keydown", keys, true);
      stage.append(box);
      caption.replaceChildren(); caption.dataset.text = "";
      closeCheck = () => done("closed");
      question();
    });
  }

  function stopNote(next) {
    return h("div", { class: "part-stopped", role: "status" },
      h("strong", {}, "Saved. A good place to stop."),
      h("span", {}, `Next time this lesson opens at part ${next}.`),
      h("button", { class: "btn primary small", onclick: () => play() }, `Go on to part ${next}`));
  }

  const onKey = (e) => {
    if (e.target.closest("input, textarea, select")) return;
    if (e.code === "Space") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowRight") userJump(idx + 1);
    else if (e.key === "ArrowLeft") userJump(idx - 1);
    else if (e.key.toLowerCase() === "f" && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); toggleFullscreen(); }
    else if (e.key.toLowerCase() === "n" && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); openNote(); }
    else if (e.key === "Escape" && player.classList.contains("filled")) toggleFullscreen();
  };
  document.addEventListener("keydown", onKey);
  // first frame: the opening scene's camera, nothing built yet
  const t0 = gsap.timeline({ paused: true });
  motion.enterScene(t0, 0, 0, { instant: true });
  t0.seek(t0.duration(), false);
  entered = 0;
  paintScrub();
  return () => {
    if (started && !finished) logEv("leave", { scene: flat[idx]?.si, beat: idx });
    flushEv(); clearInterval(flushTimer); document.removeEventListener("visibilitychange", flushOnHide);
    if (d.rate) narrator.rate = rateBefore;
    token++; playing = false; closeCheck?.(); narrator.stop(); tl?.kill(); gsap.ticker.remove(drift); motion.destroy();
    cancelAnimationFrame(musicRaf); bgm.pause(); bgm.removeAttribute("src"); bgm.load(); document.removeEventListener("keydown", onKey);
    document.removeEventListener("fullscreenchange", paintFs); document.removeEventListener("webkitfullscreenchange", paintFs);
    if (fsElement() === player) (document.exitFullscreen || document.webkitExitFullscreen)?.call(document)?.catch?.(() => {});
    document.body.classList.remove("player-filled");
  };
}
