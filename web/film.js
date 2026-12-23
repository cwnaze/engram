// Build a whole lesson video on one GSAP timeline. Used by the filmstrip renderer (frame-exact
// seeking for verification) and by the player to fast-forward to a beat.
/* global gsap */
import { Motion, estimateWords, actionTimes, spokenStarts, mathReady, POST_REVEAL, SCENE_GAP } from "./motion.js";
import { layoutFindings } from "./layout.js";
import { applyTheme, themeFonts } from "./util.js";
import { picturesOf } from "./ui/pics.js";

const ASK_DELAY = 0.4; // the card settles before the question is read
const ASK_BREATH = 0.4; // between the question and the countdown

// timings: optional { "si.bi": {starts, duration} } from the voice; otherwise ~150 wpm estimates.
// checks (an export): { si: {hold, ask_dur, reveal_dur} } puts a pause-and-think window after each
// of those scenes: the card comes up and the question is read (`ask_dur`), then the countdown runs
// for `hold` seconds, then the answer for `reveal_dur`. Each gets its window's {start, ask_at,
// timer_at, reveal_at, end} filled in.
// `from` (a scene) starts the build there, the camera already on it: the player's seek uses it, since
// nothing from an earlier scene is on screen once the camera has left it (motion._stowBehind).
export function buildFilm(motion, video, timings = {}, { until = null, checks = null, from = 0 } = {}) {
  const tl = gsap.timeline({ paused: true });
  let t = 0, n = 0;
  const beats = [];
  const words = []; // every spoken word on the film's clock {t, w, beat}: a short burns them in as captions
  for (const [si, scene] of video.scenes.entries()) {
    if (until && si > until.scene) break;
    if (si < from) { n += scene.beats.length; continue; }
    t = motion.enterScene(tl, si, t, { instant: si === from });
    for (const [bi, beat] of scene.beats.entries()) {
      if (until && si === until.scene && bi >= until.beat) return { tl, beats, duration: t };
      const timing = timings[`${si}.${bi}`] || estimateWords(beat.narration);
      // the voice's word timings, or an estimate over the clip when it gave none (Qwen)
      const starts = spokenStarts(beat.narration, timing);
      const times = actionTimes(beat, starts);
      const { payoff, end } = motion.addActions(tl, beat, times, n, t, starts);
      beat.narration.split(/\s+/).filter(Boolean).forEach((w, i) => { if (w !== "\u2060") words.push({ t: t + (starts[i] || 0), w, beat: n, end: t + timing.duration }); });
      const stop = Math.max(t + timing.duration, end) + (payoff ? POST_REVEAL : 0.12);
      beats.push({ n: n++, scene: si, beat: bi, start: t, speech_end: t + timing.duration, end: stop, payoff,
        teach: beat.teach || "", narration: beat.narration, kind: scene.kind || "concept",
        moves: (beat.actions || []).map((a, i) => ({ do: a.do, at: a.at || "", t: t + (Number.isFinite(times[i]) ? times[i] : 0) })) });
      t = stop;
    }
    const ck = checks?.[si];
    if (ck) {
      // the countdown starts once the question has been read: started with the card, it ran while
      // the narrator was still asking, and a long question ran on into the answer
      ck.start = t; ck.ask_at = t + ASK_DELAY; ck.timer_at = ck.ask_at + (ck.ask_dur || 0) + ASK_BREATH;
      ck.reveal_at = ck.timer_at + ck.hold; ck.end = ck.reveal_at + ck.reveal_dur;
      t = ck.end;
    }
    t += SCENE_GAP;
  }
  tl.set({}, {}, t);
  return { tl, beats, words, duration: t };
}

// A short's burned-in captions: two or three words at a time, big, low in the frame above YouTube's
// title, the word being said in the accent color. Most of a feed watches with the sound off.
// Driven by the film's clock (every frame is a seek), so no CSS animation.
export function captionOverlay(host, words) {
  const groups = [];
  let cur = null;
  for (const w of words) {
    const full = cur && (cur.words.length >= 3 || cur.beat !== w.beat || /[.,;:?!]$/.test(cur.words.at(-1).w));
    if (!cur || full) { cur = { beat: w.beat, words: [] }; groups.push(cur); }
    cur.words.push(w);
  }
  groups.forEach((g, i) => {
    g.start = g.words[0].t;
    const next = groups[i + 1];
    g.end = next && next.beat === g.beat ? next.start : g.words.at(-1).end + 0.15;
  });
  const root = document.createElement("div");
  root.className = "short-captions";
  host.append(root);
  let shown = null;
  return {
    at(t) {
      const g = groups.find((x) => t >= x.start && t < x.end) || null;
      if (g !== shown) {
        shown = g;
        root.replaceChildren(...(g ? g.words.map((w) => Object.assign(document.createElement("span"), { textContent: w.w.replace(/\*\*/g, "") })) : []));
      }
      if (g) g.words.forEach((w, i) => root.children[i]?.classList.toggle("on", t >= w.t && (i === g.words.length - 1 || t < g.words[i + 1].t)));
    },
  };
}

// film.html entry: render a lesson for frame-by-frame capture.
export async function mountFilm() {
  const id = decodeURIComponent(location.hash.slice(1));
  const url = id.startsWith("draft-") ? `/api/drafts/${encodeURIComponent(id.slice(6))}` : `/api/lessons/${encodeURIComponent(id)}`;
  const lesson = await (await fetch(url)).json();
  applyTheme(lesson.theme);
  await document.fonts.ready;
  await mathReady();
  for (let i = 0; i < 50 && !window.katex && !window.MathJax?.tex2svg; i++) await new Promise((r) => setTimeout(r, 50));
  const host = document.getElementById("film");
  if (lesson.video?.format === "vertical") host.style.height = "177.78vw"; // a 9:16 short
  await themeFonts(); // text is measured as the video builds: in its own font, not a fallback
  const motion = new Motion(host, lesson.video);
  gsap.ticker.remove(motion._tick); // frames are driven by seek(), not the clock
  const ex = lesson.export;
  const timings = ex ? exportTimings(lesson.video, ex.timings) : {};
  const film = buildFilm(motion, lesson.video, timings, { checks: ex?.checks || null });
  const card = ex ? checkOverlay(host, ex.checks || {}) : null;
  const captions = lesson.video?.format === "vertical" ? captionOverlay(host, film.words) : null;
  window.__film = { motion,
    duration: film.duration, beats: film.beats, events: motion.events, checks: ex?.checks || null,
    warnings: motion.warnings, // storyboard actions the engine couldn't show (the export lists them)
    texts: [...motion.objs.values()].filter((o) => o.words).map((o) => ({ id: o.id, text: o.words.map((w) => w.textContent).join(" "), scene: o.scene })),
    seek(time) { motion.stage.clock = time; film.tl.seek(time, false); motion.sync(); card?.at(time); captions?.at(time); },
    layout: () => layoutFindings(motion),
    // the video's thumbnail: its strongest frame (a reveal), the picture eased aside, the words big
    thumbnail(text) {
      const t = thumbTime(film.beats);
      motion.stage.clock = t; film.tl.seek(t, false); motion.sync(); card?.at(-1); captions?.at(-1);
      const vertical = lesson.video?.format === "vertical";
      document.body.classList.add("thumb", vertical ? "thumb-v" : "thumb-h");
      // make room for the words by moving the camera, not the drawing: the world's own ground
      // still fills the frame (a CSS shrink showed the page's black around it)
      const { w, h } = motion.frame, cam = motion.cam;
      if (vertical) { cam.y -= (h * 0.12) / cam.s; cam.s *= 0.84; }
      else { cam.x -= (w * 0.2) / cam.s; cam.s *= 0.72; }
      motion.applyCam(); motion.stage.render();
      const words = String(text || "").trim().split(/\s+/);
      const el = document.createElement("div");
      el.className = "thumb-text";
      // the last word carries the accent: the hook of the phrase ("Matrices STRETCH")
      words.forEach((w, i) => el.append(Object.assign(document.createElement("span"), { textContent: w, className: i === words.length - 1 && words.length > 1 ? "accent" : "" }), " "));
      host.append(el);
      return t;
    },
    ready: true,
  };
}

// The moment a thumbnail shows: the end of the first reveal after the hook (the first concept's
// payoff, a short's one payoff), when the picture is at its fullest; else the middle of the video.
function thumbTime(beats) {
  const pay = beats.find((b) => b.payoff && b.kind !== "hook" && b.kind !== "recap") || beats.find((b) => b.payoff);
  if (pay) return Math.max(pay.start, pay.end - 0.05);
  const last = beats.at(-1);
  return last ? last.end / 2 : 0;
}

// ---------------------------------------------------------------- export: voice timings and quick-check cards

// A voice that reports no word starts (macOS say) gets the estimate stretched over its real length.
function exportTimings(video, given) {
  const out = {};
  video.scenes.forEach((sc, si) => sc.beats.forEach((b, bi) => {
    const t = given[`${si}.${bi}`];
    if (!t) return;
    if (t.starts?.length === b.narration.split(/\s+/).filter(Boolean).length) { out[`${si}.${bi}`] = t; return; }
    const est = estimateWords(b.narration), k = t.duration / (est.duration || 1);
    out[`${si}.${bi}`] = { starts: est.starts.map((s) => s * k), duration: t.duration };
  }));
  return out;
}

// text with $…$ math, as HTML
function texHtml(text) {
  const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c]);
  return String(text ?? "").split(/(\$[^$]+\$)/g).map((part) => {
    if (/^\$[^$]+\$$/.test(part) && window.katex) {
      try { return window.katex.renderToString(part.slice(1, -1), { throwOnError: false }); } catch {}
    }
    return esc(part.replace(/\*\*/g, ""));
  }).join("");
}

// The pause-and-think card for an exported video, drawn over the canvas and driven by the film's
// clock (no CSS animation: every frame is a seek). Up for the hold with a countdown, then the right
// choice turns green and each wrong one dims with its reason.
export function checkOverlay(host, checks) {
  const root = document.createElement("div");
  root.className = "x-check";
  if (getComputedStyle(host).position === "static") host.style.position = "relative";
  host.append(root);
  let shown = null;
  const ease = (x) => 1 - Math.pow(1 - Math.min(1, Math.max(0, x)), 3);
  function build(si, c) {
    const letter = (k) => String.fromCharCode(65 + k);
    const right = c.order.indexOf(c.answer);
    const long = c.order.some((x) => x.length > 34), pics = picturesOf({ choices: c.order, pictures: c.pictures });
    root.innerHTML = `
      <div class="x-card">
        <div class="x-eyebrow">Pause and think</div>
        <div class="x-q">${texHtml(c.question)}</div>
        <div class="x-choices${pics ? ` x-pics x-pics-${c.order.length}` : long ? " one" : ""}">${c.order.map((x, k) => `
          <div class="x-choice" data-k="${k}"><span class="x-key">${letter(k)}</span>
            ${pics ? `<span class="pic-box">${pics.get(x)}</span>` : ""}<span class="x-body"><span class="x-words">${texHtml(x)}</span><span class="x-why">${k === right ? "" : texHtml(c.why?.[letter(k)] || "")}</span></span></div>`).join("")}
        </div>
        <div class="x-timer"><div class="x-bar"><i></i></div><b></b></div>
      </div>`;
    shown = { si, c, right, card: root.firstElementChild, bar: root.querySelector(".x-bar i"), num: root.querySelector(".x-timer b"),
      timer: root.querySelector(".x-timer"), items: [...root.querySelectorAll(".x-choice")] };
  }
  // A long question with long choices ran off the bottom of the frame, more so once the reveal added a
  // reason under each wrong choice. The card is measured at its tallest (every reason showing) and
  // zoomed to fit the frame, once, so it doesn't change size at the reveal. (Zoom, not a scale
  // transform: a transform shrinks only the picture, and the full-size box overflowed and sat low.)
  function fit(card) {
    root.classList.add("x-measure");
    const h = card.offsetHeight, w = card.offsetWidth;
    root.classList.remove("x-measure");
    const cs = getComputedStyle(root);
    const roomH = 1080 - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom);
    const roomW = 1920 - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    return Math.min(1, roomH / (h || 1), roomW / (w || 1));
  }
  return {
    remove() { root.remove(); },
    at(t) {
      const hit = Object.entries(checks).find(([, c]) => t >= c.start && t < c.end);
      if (!hit) { root.style.display = "none"; return; }
      const [si, c] = hit;
      if (shown?.si !== si) build(si, c);
      root.style.display = "";
      if (shown.fit == null) { shown.fit = fit(shown.card); shown.card.style.zoom = String(shown.fit); }
      root.style.setProperty("--x-scale", String(host.clientWidth / 1920 || 1));
      const k = ease((t - c.start) / 0.45), out = ease((c.end - t) / 0.35);
      root.style.opacity = String(Math.min(k, out));
      shown.card.style.transform = `translateY(${(1 - k) * 40}px)`;
      // the timer waits, full, while the question is read, and fades in as the countdown starts
      const timerAt = c.timer_at ?? c.start;
      const left = Math.max(0, Math.min(c.hold, c.reveal_at - t));
      const revealed = t >= c.reveal_at;
      shown.bar.style.transform = `scaleX(${left / c.hold})`;
      shown.num.textContent = revealed ? "" : String(Math.ceil(left));
      shown.timer.style.opacity = revealed ? "0" : String(ease((t - timerAt + 0.3) / 0.3));
      const r = ease((t - c.reveal_at) / 0.3);
      shown.items.forEach((el, i) => {
        el.classList.toggle("right", revealed && i === shown.right);
        el.classList.toggle("wrong", revealed && i !== shown.right);
        el.style.setProperty("--shown", revealed ? String(r) : "0"); // a picture's words wait for the answer
        el.style.opacity = revealed && i !== shown.right ? String(1 - 0.45 * r) : "1";
      });
    },
  };
}
