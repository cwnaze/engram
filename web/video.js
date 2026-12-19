// Phase 1 player for motion-graphics lessons: voice and GSAP timeline play together, each
// action fires on its word (exact when the voice reports word timings), scenes end with a check.
/* global gsap */
import { Motion, estimateWords, actionTimes, spokenStarts, POST_REVEAL, standsAlone } from "./motion.js";
import { buildFilm, checkOverlay } from "./film.js";
import { sfx, loadSfx, playSound, soundFor, cardSound } from "./sfx.js";
import { toSpeech } from "./speech.js";
import { api } from "./util.js";

// the one music bed playing: a new player silences any earlier one, even one whose page re-rendered
// without tearing it down (it would otherwise keep playing where no pause button reaches it)
let liveBgm = null;

export function runVideo(lesson, root, d) {
  const { h, rich, shuffle, stripMd, narrator, onFinish, markDone, safeSet, VOICE_NAMES, resume, savePosition } = d;
  // youtube: {reveals, hold} plays each quick check the way the exported video does (a countdown,
  // then the narrated answer) instead of asking the viewer to pick
  const yt = d.youtube || null;
  const video = lesson.video;
  const flat = [];
  video.scenes.forEach((sc, si) => sc.beats.forEach((b, bi) => flat.push({ si, bi, b })));
  const timings = {}; // "si.bi" -> voice timings, so seeking rebuilds with the real spacing

  const stage = h("div", { class: "video-stage" });
  const motion = new Motion(stage, video);
  // sound effects on the engine's events while it plays (never while it fast-forwards to a seek)
  loadSfx();
  // under speech the sounds duck to a subtle pointer; in a pause they carry the moment
  const talking = () => !narrator.muted && !!narrator.audio && !narrator.audio.paused;
  const liveSfx = (action, kind, glide) => { const s = soundFor(action, kind); if (s) playSound(s, narrator.rate, talking(), glide); };
  motion.sfx = liveSfx;
  const sfxBtn = h("button", { class: "ctl small", "aria-pressed": String(sfx.enabled), title: "Sound effects", onclick: () => {
    sfx.setEnabled(!sfx.enabled); sfxBtn.setAttribute("aria-pressed", String(sfx.enabled)); sfxBtn.textContent = sfx.enabled ? "♪ Sounds" : "♪ Off";
  } }, sfx.enabled ? "♪ Sounds" : "♪ Off");
  // the music (data/music, see engram/music.py): the track the export would mix for this lesson, solo
  // jazz piano, very quiet and steady while the video plays (no ducking around the voice)
  const bgm = new Audio();
  bgm.loop = true; bgm.preload = "auto"; bgm.volume = 0;
  bgm.preservesPitch = true; bgm.playbackRate = 0.9; // a little slower, same pitch (music.TEMPO)
  liveBgm?.pause(); liveBgm = bgm;
  let musicOn = (() => { try { return localStorage.getItem("engram.music") !== "0"; } catch { return true; } })();
  let musicRaf = 0;
  fetch("/api/music").then((r) => r.json()).then(({ tracks }) => {
    if (!tracks?.length) return noMusic();
    const seed = [...new TextEncoder().encode(lesson.id)].reduce((a, b) => a + b, 0); // music.pick's choice
    bgm.src = tracks[seed % tracks.length];
  }).catch(() => noMusic());
  const noMusic = () => {
    musicBtn.disabled = true; musicBtn.textContent = "♫ No music";
    musicBtn.title = "Add music files to data/music in the engram folder, then restart engram";
  };
  // it eases in when the video plays and out when it pauses, on an S-curve: in slowly, out quickly
  // (a pause should sound like a pause)
  const LEVEL = 0.03, RISE = 3, FALL = 0.35; // LEVEL as engram/music.py
  let last = 0, level = 0; // level: 0..1 along the fade, eased into the volume
  const music = (now) => {
    // this player was replaced or taken off the page: its music stops for good
    if (liveBgm !== bgm || (player && !player.isConnected)) { bgm.pause(); return; }
    const dt = Math.min(0.1, (now - (last || now)) / 1000); last = now;
    const want = musicOn && playing ? 1 : 0;
    level = want > level ? Math.min(1, level + dt / RISE) : Math.max(0, level - dt / FALL);
    bgm.volume = LEVEL * (1 - Math.cos(Math.PI * level)) / 2; // the same S-curve as the export
    if (want > 0 && bgm.paused && bgm.src) bgm.play().catch(() => {});
    if (want === 0 && level === 0 && !bgm.paused) bgm.pause();
    musicRaf = requestAnimationFrame(music);
  };
  musicRaf = requestAnimationFrame(music);
  const musicBtn = h("button", { class: "ctl small", "aria-pressed": String(musicOn), title: "Background music", onclick: () => {
    musicOn = !musicOn;
    try { localStorage.setItem("engram.music", musicOn ? "1" : "0"); } catch {}
    musicBtn.setAttribute("aria-pressed", String(musicOn)); musicBtn.textContent = musicOn ? "♫ Music" : "♫ Off";
  } }, musicOn ? "♫ Music" : "♫ Off");
  const caption = h("p", { class: "caption", "aria-live": "polite" });
  // a line read wrong: point at the words, and it's recorded again and replayed (and logged, so a
  // word that keeps coming out wrong can get a lasting spelling)
  const misread = h("div", { class: "misread", hidden: true, role: "group", "aria-label": "Report a misread line" });
  const misreadBtn = h("button", { class: "ctl small misread-btn", title: "A word was read wrong: record this line again",
    "aria-expanded": "false", onclick: () => (misread.hidden ? openMisread() : closeMisread()),
    html: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 22V4a1 1 0 0 1 .4-.8A6 6 0 0 1 8 2c3 0 5 2 8 2a6 6 0 0 0 3.6-1.2 1 1 0 0 1 1.4.8v10a1 1 0 0 1-.4.8A6 6 0 0 1 16 16c-3 0-5-2-8-2a6 6 0 0 0-4 1.5"/></svg><span>Misread?</span>' });
  const playBtn = h("button", { class: "ctl play", "aria-label": "Play", onclick: () => toggle() }, "▶");
  const prevBtn = h("button", { class: "ctl", "aria-label": "Previous", onclick: () => jump(idx - 1) }, "⏮");
  const nextBtn = h("button", { class: "ctl", "aria-label": "Next", onclick: () => jump(idx + 1) }, "⏭");
  const rate = h("select", { class: "rate", "aria-label": "Speed", onchange: (e) => { narrator.rate = Number(e.target.value); safeSet("rate", e.target.value); tl?.timeScale(narrator.rate); } },
    (d.speeds?.() || [0.8, 1, 1.15, 1.3, 1.5]).map((r) => h("option", { value: r, selected: r === narrator.rate }, `${r}×`)));
  const mute = h("button", { class: "ctl small", "aria-pressed": String(narrator.muted), onclick: () => { narrator.muted = !narrator.muted; mute.setAttribute("aria-pressed", String(narrator.muted)); mute.textContent = narrator.muted ? "Captions only" : "Voice on"; } }, narrator.muted ? "Captions only" : "Voice on");
  const scrub = h("div", { class: "scrub" }, video.scenes.map((sc, si) =>
    h("button", { class: "scrub-seg", style: `flex:${sc.beats.length}`, title: sc.heading, "aria-label": `Scene ${si + 1}: ${sc.heading}`, onclick: () => jump(flat.findIndex((x) => x.si === si)) }, h("i"))));
  // a lesson left partway through picks up at the beat it was on, quick-check answers included
  const resumeBeat = resume?.beat > 0 && resume.beat < flat.length ? resume.beat : 0;
  const overlay = h("button", { class: "stage-start", onclick: () => toggle() },
    h("span", { class: "big-play" }, "▶"), h("span", {}, resumeBeat ? `Resume at scene ${flat[resumeBeat].si + 1} of ${video.scenes.length}` : yt ? "Play the preview" : "Start the lesson"),
    h("span", { class: "muted small" }, `${video.scenes.length} scenes · ${VOICE_NAMES[narrator.provider] || narrator.provider}`));
  const restart = resumeBeat ? h("button", { class: "btn ghost small stage-restart", onclick: () => { savePosition?.(0); jump(0, true); } }, "Start over") : null;
  const checkScore = h("span", { class: "check-score" });
  const finish = h("div", { class: "stage-finish", hidden: true },
    h("strong", {}, yt ? "That's the whole video." : "You've seen it. Now do it."), checkScore,
    onFinish ? h("button", { class: "btn primary", onclick: onFinish }, yt ? "Render it for YouTube →" : "Continue to guided practice →") : null,
    h("button", { class: "btn ghost", onclick: () => { finish.hidden = true; jump(0); play(); } }, "Watch again"));
  stage.append(overlay, finish);
  if (restart) stage.append(restart);
  // fullscreen takes the whole player (stage, captions, controls). iPhone Safari only fullscreens
  // <video> elements, so there the player fills the window instead.
  const fsBtn = h("button", { class: "ctl", "aria-label": "Full screen", title: "Full screen (F)", onclick: () => toggleFullscreen() }, "⛶");
  const player = h("div", { class: `player${video.format === "vertical" ? " vertical" : ""}` }, stage, caption,
    misread, h("div", { class: "controls" }, prevBtn, playBtn, nextBtn, scrub, rate, mute, misreadBtn, sfxBtn, musicBtn, fsBtn));
  root.replaceChildren(player);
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

  let idx = 0, playing = false, finished = false, token = 0, tl = null, entered = -1, speaking = false, resumeAt = 0, closeCheck = null, started = false;
  const checked = new Map(Object.entries(resumeBeat ? resume.checks || {} : {}).map(([k, v]) => [Number(k), v]));
  // scene index -> the guess made before its reveal ({pick, right}; right is null for a free answer)
  const guessed = new Map();
  const told = new Set(); // scenes whose guess has been shown back after the payoff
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
    savePos(i);
    if (entered !== si) {
      const t = gsap.timeline({ paused: true });
      motion.enterScene(t, si, 0, { instant: si === 0 });
      entered = si;
      caption.replaceChildren(); caption.dataset.text = "";
      await runTl(t);
      if (my !== token || !playing) return;
    }
    const voiced = await narrator.prepare(spoken(b));
    if (my !== token) return;
    const timing = voiced || estimateWords(b.narration);
    timings[`${si}.${bi}`] = timing;
    narrator.prefetch(flat.slice(i + 1, i + 5).map((x) => spoken(x.b)));
    // record the scene's quiz audio (the question and both replies) while its last lines play,
    // so the answer is spoken the moment it's picked instead of after a fresh recording
    const ck = video.scenes[si].check;
    if (ck && flat[i + 3]?.si !== si) narrator.prefetch(checkLines(ck));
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
    if (my !== token || !playing) { resumeAt = i + 1; return; }
    resumeAt = i + 1;
    if (payoff && guessed.get(si) && !told.has(si)) { told.add(si); showGuess(guessed.get(si), predictOf(si)); }
    await wait(payoff ? POST_REVEAL : 0.12);
    if (my !== token || !playing) return;
    if (b.predict && !yt && !guessed.has(si) && !retry.has(si)) { // a replay after a missed check doesn't ask again
      const outcome = await askPredict(si, b.predict);
      if (outcome !== "continue" || !playing) return;
    }
    const sceneEnds = flat[i + 1]?.si !== si;
    const check = video.scenes[si].check;
    if (sceneEnds && check && yt) {
      const outcome = await youtubeCheck(si);
      if (outcome !== "continue" || !playing) return;
    } else if (sceneEnds && check && retry.has(si)) {
      const second = await retry.get(si);
      retry.delete(si);
      if (my !== token || !playing) return;
      if (second) {
        const outcome = await askCheck(si, second, true);
        if (outcome !== "continue" || !playing) return;
      }
    } else if (sceneEnds && check && !checked.has(si)) {
      const outcome = await askCheck(si, check);
      if (outcome === "rewatch") return jump(keyPart(si), true);
      if (outcome !== "continue" || !playing) return;
    }
    playFrom(i + 1);
  }

  // the voice reads `say` (pronunciation-fixed, same word count) and the caption shows narration
  const spoken = (b) => (b.say && b.say.split(/\s+/).length === b.narration.split(/\s+/).length ? b.say : b.narration);

  const wait = (s) => new Promise((r) => setTimeout(r, (s * 1000) / narrator.rate));

  // the play button always shows what a press will do (pause while playing, play while not)
  function paintPlay() {
    if (finished) { playBtn.textContent = "↺"; playBtn.setAttribute("aria-label", "Replay"); return; }
    playBtn.textContent = playing ? "❚❚" : "▶";
    playBtn.setAttribute("aria-label", playing ? "Pause" : "Play");
  }

  function play() {
    if (!started && resumeBeat) jump(resumeBeat, false); // first play of a lesson left partway: rebuild up to that beat
    overlay.hidden = true; finish.hidden = true; started = true; restart?.remove();
    playing = true; finished = false;
    paintPlay();
    // Safari only lets audio start inside a click: start the bed here (silent; it rises in the loop)
    if (musicOn && bgm.src && bgm.paused) { bgm.playbackRate = 0.9; bgm.play().catch(() => {}); }
    if (closeCheck) { if (yt) narrator.resume(); return; }
    if (speaking && tl && tl.paused()) { tl.resume(); narrator.resume(); }
    else playFrom(resumeAt);
  }
  function pause() {
    playing = false;
    paintPlay();
    tl?.pause(); narrator.pause();
  }
  function toggle() { playing ? pause() : finished ? (finished = false, jump(0), play()) : play(); }

  // Seek: rebuild the canvas as it stands just before beat i, without animating.
  function jump(i, keepPlaying = playing) {
    i = Math.max(0, Math.min(flat.length - 1, i));
    token++;
    closeCheck?.();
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
  misread.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); closeMisread(); misreadBtn.focus(); } });

  function end() {
    playing = false; finished = true;
    paintPlay();
    finish.hidden = false;
    checkScore.textContent = checked.size ? `Quick checks: ${[...checked.values()].filter(Boolean).length} of ${checked.size} right` : "";
    savedBeat = 0; savePosition?.(0); // watched to the end: next time starts fresh
    markDone(lesson.id, "visualize");
  }

  // exactly what the voice says for a quiz: [question, reply if right, reply if wrong]
  function checkLines(check) {
    const why = check.explanation || "";
    return [toSpeech(check.question), toSpeech(`Right. ${why}`), toSpeech(`Not quite. ${why}`)];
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

  // Before a scene's reveal the learner commits to a guess. Nothing says whether it's right: the
  // reveal does. The picture stays in view above the card, since that's what they reason from.
  function askPredict(si, p) {
    return new Promise((resolve) => {
      const free = !p.choices?.length;
      const done = (outcome) => { box.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); resolve(outcome); };
      const commit = (pick) => {
        guessed.set(si, pick == null ? null : { pick, right: free ? null : pick === p.answer });
        done("continue");
      };
      let buttons = [], field = null, body;
      if (free) {
        field = h("input", { class: "input", type: "text", maxlength: "140", "aria-label": "Your guess", placeholder: "Your guess",
          onkeydown: (e) => { if (e.key === "Enter" && field.value.trim()) { e.preventDefault(); commit(field.value.trim()); } } });
        body = h("form", { class: "guess-free", onsubmit: (e) => { e.preventDefault(); if (field.value.trim()) commit(field.value.trim()); } },
          field, h("button", { class: "btn primary", type: "submit" }, "Lock it in"));
      } else {
        const choices = p._order || (p._order = shuffle(p.choices));
        buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => choose(k) },
          h("span", { class: "key" }, String.fromCharCode(65 + k)), rich(c)));
        body = h("div", { class: "choices" }, buttons);
      }
      const box = h("div", { class: "stage-check stage-predict", role: "dialog", "aria-label": "Make a guess before the answer" },
        h("div", { class: "check-card" },
          h("p", { class: "question" }, rich(p.prompt)),
          body,
          h("div", { class: "guess-foot" },
            h("span", {}, "Commit to a guess. The answer comes next."),
            h("button", { class: "guess-skip", type: "button", onclick: () => commit(null) }, "Skip"))));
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
        if (free || e.target === field) return;
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (k >= 0 && buttons[k] && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); choose(k); }
        else if (e.code === "Space") e.stopPropagation();
      }
      document.addEventListener("keydown", keys, true);
      closeCheck = () => done("closed");
    });
  }

  // after the payoff, the guess comes back for a few seconds (the next beat explains the tempting wrong one)
  function showGuess(g, p) {
    stage.querySelector(".guess-note")?.remove();
    const verdict = g.right === true ? h("span", { class: "verdict good" }, "Right")
      : g.right === false ? h("span", { class: "guess-line" }, h("span", { class: "guess-label" }, "Answer"), h("span", { class: "guess-pick" }, rich(p?.answer || ""))) : null;
    const note = h("div", { class: `guess-note${g.right === true ? " good" : ""}`, role: "status" },
      h("span", { class: "guess-line" }, h("span", { class: "guess-label" }, "You guessed"), h("span", { class: "guess-pick" }, rich(g.pick)),
        g.right === true ? verdict : null),
      g.right === false ? verdict : null);
    stage.append(note);
    setTimeout(() => { note.classList.add("leaving"); setTimeout(() => note.remove(), 400); }, 5000 / narrator.rate);
  }

  // second: the other question on the same idea, after a miss and a replay. Only the first try
  // counts toward the score; both become practice cards.
  function askCheck(si, check, second = false) {
    return new Promise((resolve) => {
      let answered = false;
      const choices = check._order || (check._order = shuffle(check.choices));
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const done = (outcome) => { box.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); narrator.stop(); resolve(outcome); };
      const buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => pick(c) }, h("span", { class: "key" }, String.fromCharCode(65 + k)), rich(c)));
      const box = h("div", { class: "stage-check", role: "dialog", "aria-label": "Quick check" },
        h("div", { class: "check-card" }, h("div", { class: "eyebrow" }, second ? "One more, from another angle" : `Quick check · scene ${si + 1} of ${video.scenes.length}`),
          h("p", { class: "question" }, rich(check.question)), h("div", { class: "choices" }, buttons), feedback));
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
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (!answered && k >= 0 && buttons[k] && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); pick(buttons[k].dataset.value); }
        else if (e.code === "Space") e.stopPropagation();
      }
      document.addEventListener("keydown", keys, true);
      closeCheck = () => done("closed");
    });
  }

  const onKey = (e) => {
    if (e.target.closest("input, textarea, select")) return;
    if (e.code === "Space") { e.preventDefault(); toggle(); }
    else if (e.key === "ArrowRight") jump(idx + 1);
    else if (e.key === "ArrowLeft") jump(idx - 1);
    else if (e.key.toLowerCase() === "f" && !e.metaKey && !e.ctrlKey && !e.altKey) { e.preventDefault(); toggleFullscreen(); }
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
    token++; playing = false; closeCheck?.(); narrator.stop(); tl?.kill(); motion.destroy();
    cancelAnimationFrame(musicRaf); bgm.pause(); bgm.removeAttribute("src"); bgm.load(); document.removeEventListener("keydown", onKey);
    document.removeEventListener("fullscreenchange", paintFs); document.removeEventListener("webkitfullscreenchange", paintFs);
    if (fsElement() === player) (document.exitFullscreen || document.webkitExitFullscreen)?.call(document)?.catch?.(() => {});
    document.body.classList.remove("player-filled");
  };
}
