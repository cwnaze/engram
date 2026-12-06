// Phase 1 player for motion-graphics lessons: voice and GSAP timeline play together, each
// action fires on its word (exact when the voice reports word timings), scenes end with a check.
/* global gsap */
import { Motion, estimateWords, actionTimes, spokenStarts, POST_REVEAL } from "./motion.js";
import { buildFilm, checkOverlay } from "./film.js";
import { sfx, loadSfx, playSound, soundFor, cardSound } from "./sfx.js";
import { toSpeech } from "./speech.js";
import { api, toast } from "./util.js";

// One volume for everything the player plays (the voice and the sound effects), kept between visits.
export function setVolume(narrator, v, save = true) {
  narrator.volume = v;
  sfx.volume = narrator.volume;
  if (save) try { localStorage.setItem("engram.volume", String(narrator.volume)); } catch {}
}
export function savedVolume() {
  try { const v = localStorage.getItem("engram.volume"); return v == null ? 1 : Number(v); } catch { return 1; }
}
export function volumeControl(h, narrator) {
  const pct = () => Math.round(narrator.volume * 100);
  const icon = h("span", { class: "vol-icon", "aria-hidden": "true" });
  let before = 1; // what the speaker button goes back to after muting
  const show = () => {
    icon.textContent = narrator.volume === 0 ? "🔇" : narrator.volume < 0.5 ? "🔉" : "🔊";
    slider.value = String(pct());
    slider.title = `Volume ${pct()}%`;
    slider.style.setProperty("--fill", `${pct()}%`);
  };
  const slider = h("input", { type: "range", class: "vol-slider", min: 0, max: 100, step: 5, "aria-label": "Volume",
    oninput: (e) => { setVolume(narrator, Number(e.target.value) / 100); show(); } });
  const btn = h("button", { class: "vol-btn", "aria-label": "Mute or unmute", onclick: () => {
    if (narrator.volume > 0) { before = narrator.volume; setVolume(narrator, 0); } else setVolume(narrator, before || 1);
    show();
  } }, icon);
  show();
  return h("div", { class: "vol" }, btn, slider);
}

export function runVideo(lesson, root, d) {
  const { h, rich, shuffle, stripMd, narrator, onFinish, markDone, safeSet, VOICE_NAMES, resume, savePosition, videoTheme, setVideoTheme } = d;
  // youtube: {reveals, hold} plays each quick check the way the exported video does (a countdown,
  // then the narrated answer) instead of asking the viewer to pick
  const yt = d.youtube || null;
  const video = lesson.video;
  const flat = [];
  video.scenes.forEach((sc, si) => sc.beats.forEach((b, bi) => flat.push({ si, bi, b })));
  const timings = {}; // "si.bi" -> voice timings, so seeking rebuilds with the real spacing

  const stage = h("div", { class: "video-stage" });
  const motion = new Motion(stage, video);
  // the live player pulls back when something runs off the frame; the YouTube preview plays as exported
  motion.autoFit = !yt;
  // sound effects on the engine's events while it plays (never while it fast-forwards to a seek)
  loadSfx();
  // under speech the sounds duck to a subtle pointer; in a pause they carry the moment
  const talking = () => !narrator.muted && !!narrator.audio && !narrator.audio.paused;
  const liveSfx = (action, kind, glide) => { const s = soundFor(action, kind); if (s) playSound(s, narrator.rate, talking(), glide); };
  motion.sfx = liveSfx;
  const sfxBtn = h("button", { class: "ctl small", "aria-pressed": String(sfx.enabled), title: "Sound effects", onclick: () => {
    sfx.setEnabled(!sfx.enabled); sfxBtn.setAttribute("aria-pressed", String(sfx.enabled)); sfxBtn.textContent = sfx.enabled ? "♪ Sounds" : "♪ Off";
  } }, sfx.enabled ? "♪ Sounds" : "♪ Off");
  const caption = h("p", { class: "caption", "aria-live": "polite" });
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
  // the video's look (Night: dark serif; Paper: light sans). Switching redraws the page, and the
  // saved watch position brings the learner back to where they were.
  const themeBtn = videoTheme ? h("button", { class: "ctl small", title: "Switch the video's look", onclick: () => {
    setVideoTheme(videoTheme() === "night" ? "paper" : "night");
    d.onTheme?.();
  } }, videoTheme() === "night" ? "☾ Night" : "☀ Paper") : null;
  // fullscreen takes the whole player (stage, captions, controls). iPhone Safari only fullscreens
  // <video> elements, so there the player fills the window instead.
  const fsBtn = h("button", { class: "ctl", "aria-label": "Full screen", title: "Full screen (F)", onclick: () => toggleFullscreen() }, "⛶");
  // Fix notes: pause on a problem (N or the button), say what's wrong, and it's saved with the scene,
  // the line and the time, so whoever fixes the storyboard can find the exact spot.
  const noteBtn = h("button", { class: "ctl small", title: "Note a problem here (N)", onclick: () => openNote() }, "📝 Note");
  const notesPanel = h("section", { class: "fix-notes", "aria-label": "Fix notes" });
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
      h("div", { class: "note-where" }, h("strong", {}, "📝 " + where), h("span", { class: "muted small" }, video.scenes[cur.si].heading || "")),
      h("p", { class: "note-line muted small" }, `“${cur.b.narration}”`),
      box,
      h("div", { class: "row gap" }, save, h("button", { class: "btn ghost small", onclick: close }, "Cancel"),
        h("span", { class: "muted small" }, "Enter saves · Shift+Enter new line · Esc cancels")));
    player.append(noteForm);
    setTimeout(() => box.focus({ preventScroll: true }), 30);
  }
  function paintNotes() {
    const open = notes.filter((n) => !n.resolved).length;
    if (!notes.length) { notesPanel.replaceChildren(h("p", { class: "muted small" }, "Spot something off in the animation? Press N (or 📝 Note) to pin a note to that moment.")); return; }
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
          h("button", { class: "note-stamp", title: "Go to this moment", disabled: jumpTo < 0, onclick: () => { jump(jumpTo, false); player.scrollIntoView({ block: "nearest", behavior: "smooth" }); } },
            `S${n.scene + 1} · L${n.beat + 1} · ~${clock(n.at)}`),
          h("span", { class: "note-text" }, n.text),
          h("button", { class: "note-del", "aria-label": "Delete note", title: "Delete", onclick: async () => {
            if (!confirm("Delete this note?")) return;
            try { await api(`/api/lessons/${encodeURIComponent(lesson.id)}/notes/${n.id}`, { method: "DELETE" }); notes = notes.filter((x) => x.id !== n.id); paintNotes(); }
            catch (err) { toast(err.message); }
          } }, "✕"));
      })));
  }
  api(`/api/lessons/${encodeURIComponent(lesson.id)}/notes`).then((list) => { notes = list; paintNotes(); }).catch(() => paintNotes());

  const player = h("div", { class: "player" }, stage, caption,
    h("div", { class: "controls" }, prevBtn, playBtn, nextBtn, scrub, volumeControl(h, narrator), rate, mute, sfxBtn, noteBtn, themeBtn, fsBtn));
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

  let idx = 0, playing = false, finished = false, token = 0, tl = null, entered = -1, speaking = false, resumeAt = 0, closeCheck = null, started = false;
  const checked = new Map(Object.entries(resumeBeat ? resume.checks || {} : {}).map(([k, v]) => [Number(k), v]));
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
      caption.replaceChildren(...text.split(/\s+/).filter(Boolean).flatMap((w) => [h("span", {}, w), " "]));
    }
    curWord = upto;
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
    await wait(payoff ? POST_REVEAL : 0.12);
    if (my !== token || !playing) return;
    const sceneEnds = flat[i + 1]?.si !== si;
    const check = video.scenes[si].check;
    if (sceneEnds && check && yt) {
      const outcome = await youtubeCheck(si);
      if (outcome !== "continue" || !playing) return;
    } else if (sceneEnds && check && !checked.has(si)) {
      const outcome = await askCheck(si, check);
      if (outcome === "rewatch") return jump(flat.findIndex((x) => x.si === si), true);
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
    const ff = buildFilm(motion, video, timings, { until: { scene: target.si, beat: target.bi } });
    ff.tl.seek(ff.tl.duration(), false);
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

  // The exported video's pause-and-think segment, played live: the card holds for the countdown
  // while the question is read, then the reveal is narrated. It runs on its own clock that stops
  // while paused, and follows the speed setting.
  function youtubeCheck(si) {
    return new Promise((resolve) => {
      const r = yt.reveals?.[si];
      if (!r) return resolve("continue");
      const c = { ...r, hold: yt.hold, start: 0, reveal_at: yt.hold, end: Infinity };
      const card = checkOverlay(stage, { [si]: c });
      let t = 0, last = performance.now(), raf = 0, revealed = false, over = false, counted = 99;
      const cue = (k) => { const s = cardSound(k); if (s) playSound(s, 1, talking()); };
      cue("appear");
      caption.replaceChildren(); caption.dataset.text = "";
      narrator.speak(r.ask, (w) => showCaption(r.ask, w));
      const finish = (outcome) => {
        if (over) return;
        over = true; cancelAnimationFrame(raf); card.remove(); closeCheck = null; narrator.stop(); resolve(outcome);
      };
      const tick = (now) => {
        if (over) return;
        if (playing) t += ((now - last) / 1000) * narrator.rate;
        last = now;
        const left = Math.ceil(c.reveal_at - t);
        if (!revealed && left <= 3 && left < counted) { counted = left; cue("count"); } // the last seconds tick down
        if (!revealed && t >= c.reveal_at) {
          revealed = true;
          cue("reveal");
          narrator.stop();
          narrator.speak(r.reveal, (w) => showCaption(r.reveal, w)).then(() => { if (!over) c.end = t + 1.2; });
        }
        card.at(t);
        if (t >= c.end) return finish("continue");
        raf = requestAnimationFrame(tick);
      };
      closeCheck = () => finish("closed");
      raf = requestAnimationFrame(tick);
    });
  }

  function askCheck(si, check) {
    return new Promise((resolve) => {
      const choices = check._order || (check._order = shuffle(check.choices));
      const feedback = h("div", { class: "feedback", "aria-live": "polite" });
      const done = (outcome) => { box.remove(); closeCheck = null; document.removeEventListener("keydown", keys, true); narrator.stop(); resolve(outcome); };
      const buttons = choices.map((c, k) => h("button", { class: "choice", "data-value": c, onclick: () => pick(c) }, h("span", { class: "key" }, String.fromCharCode(65 + k)), rich(c)));
      const box = h("div", { class: "stage-check", role: "dialog", "aria-label": "Quick check" },
        h("div", { class: "check-card" }, h("div", { class: "eyebrow" }, `Quick check · scene ${si + 1} of ${video.scenes.length}`),
          h("p", { class: "question" }, rich(check.question)), h("div", { class: "choices" }, buttons), feedback));
      stage.append(box);
      caption.replaceChildren(); caption.dataset.text = "";
      if (!narrator.muted) narrator.speak(checkLines(check)[0]);
      setTimeout(() => buttons[0]?.focus({ preventScroll: true }), 60);
      function pick(c) {
        if (checked.has(si)) return;
        const right = c === check.answer;
        checked.set(si, right);
        for (const b of buttons) { b.disabled = true; if (b.dataset.value === check.answer) b.classList.add("correct"); else if (b.dataset.value === c) b.classList.add("wrong"); }
        const cont = h("button", { class: "btn primary", onclick: () => done("continue") }, si + 1 < video.scenes.length ? "Next scene →" : "Finish →");
        feedback.replaceChildren(h("div", { class: `fb ${right ? "good" : "bad"}` }, h("strong", {}, right ? "Right. " : "Not quite. "), rich(check.explanation || "")),
          h("div", { class: "row gap" }, right ? null : h("button", { class: "btn", onclick: () => { checked.delete(si); done("rewatch"); } }, "↺ Rewatch this scene"), cont));
        if (!narrator.muted && check.explanation) narrator.speak(checkLines(check)[right ? 1 : 2]);
        cont.focus({ preventScroll: true });
        cont.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
      function keys(e) {
        if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.("input, textarea, select")) return; // Ctrl+C, a note being typed
        const k = "1234".indexOf(e.key) >= 0 ? "1234".indexOf(e.key) : "abcd".indexOf(e.key.toLowerCase());
        if (!checked.has(si) && k >= 0 && buttons[k] && e.key.length === 1) { e.preventDefault(); e.stopPropagation(); pick(buttons[k].dataset.value); }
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
    token++; playing = false; closeCheck?.(); narrator.stop(); tl?.kill(); motion.destroy(); document.removeEventListener("keydown", onKey);
    document.removeEventListener("fullscreenchange", paintFs); document.removeEventListener("webkitfullscreenchange", paintFs);
    if (fsElement() === player) (document.exitFullscreen || document.webkitExitFullscreen)?.call(document)?.catch?.(() => {});
    document.body.classList.remove("player-filled");
  };
}
