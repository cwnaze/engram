// Build a whole lesson video on one GSAP timeline. Used by the filmstrip renderer (frame-exact
// seeking for verification) and by the player to fast-forward to a beat.
/* global gsap */
import { Motion, estimateWords, actionTimes, mathReady, POST_REVEAL, SCENE_GAP } from "./motion.js";
import { layoutFindings } from "./layout.js";

// timings: optional { "si.bi": {starts, duration} } from the voice; otherwise ~150 wpm estimates.
export function buildFilm(motion, video, timings = {}, { until = null } = {}) {
  const tl = gsap.timeline({ paused: true });
  let t = 0, n = 0;
  const beats = [];
  for (const [si, scene] of video.scenes.entries()) {
    if (until && si > until.scene) break;
    t = motion.enterScene(tl, si, t, { instant: si === 0 });
    for (const [bi, beat] of scene.beats.entries()) {
      if (until && si === until.scene && bi >= until.beat) return { tl, beats, duration: t };
      const timing = timings[`${si}.${bi}`] || estimateWords(beat.narration);
      const times = actionTimes(beat, timing.starts);
      const { payoff, end } = motion.addActions(tl, beat, times, n, t);
      const stop = Math.max(t + timing.duration, end) + (payoff ? POST_REVEAL : 0.12);
      beats.push({ n: n++, scene: si, beat: bi, start: t, speech_end: t + timing.duration, end: stop, payoff,
        teach: beat.teach || "", narration: beat.narration, kind: scene.kind || "concept",
        moves: (beat.actions || []).map((a, i) => ({ do: a.do, at: a.at || "", t: t + (Number.isFinite(times[i]) ? times[i] : 0) })) });
      t = stop;
    }
    t += SCENE_GAP;
  }
  tl.set({}, {}, t);
  return { tl, beats, duration: t };
}

// film.html entry: render a lesson for frame-by-frame capture.
export async function mountFilm() {
  const id = decodeURIComponent(location.hash.slice(1));
  const url = id.startsWith("draft-") ? `/api/drafts/${encodeURIComponent(id.slice(6))}` : `/api/lessons/${encodeURIComponent(id)}`;
  const lesson = await (await fetch(url)).json();
  await document.fonts.ready;
  await mathReady();
  for (let i = 0; i < 50 && !window.katex && !window.MathJax?.tex2svg; i++) await new Promise((r) => setTimeout(r, 50));
  const host = document.getElementById("film");
  const motion = new Motion(host, lesson.video);
  gsap.ticker.remove(motion._tick); // frames are driven by seek(), not the clock
  const film = buildFilm(motion, lesson.video);
  window.__film = {
    duration: film.duration, beats: film.beats, events: motion.events,
    texts: [...motion.objs.values()].filter((o) => o.words).map((o) => ({ id: o.id, text: o.words.map((w) => w.textContent).join(" "), scene: o.scene })),
    seek(time) { film.tl.seek(time, false); motion.sync(); },
    layout: () => layoutFindings(motion),
    ready: true,
  };
}
