// Video sound effects (Wyzowl SFX Kit recordings, listed in engram/sfx.py): loaded once, then played
// on the engine's events, a couple of takes of each so repeats don't sound mechanical. The YouTube export mixes the same files
// at the same events, so the preview sounds like the MP4.

let ctx = null, manifest = null, loading = null;
const buffers = new Map(); // sound name -> [AudioBuffer]
const raw = new Map(); // sound name -> [ArrayBuffer]: downloaded on page load, decoded once audio is unlocked
const last = new Map(); // sound name -> when it last played (ms), so a burst of adds is one tick
let lastAny = null; // the last sound of any kind, {at, name}

function enabledSaved() { try { return localStorage.getItem("engram.sfx") !== "0"; } catch { return true; } }

export const sfx = {
  volume: 1, // the player's volume, on top of each sound's own level
  enabled: enabledSaved(),
  setEnabled(on) { this.enabled = on; try { localStorage.setItem("engram.sfx", on ? "1" : "0"); } catch {} },
};

// Browsers only let audio start inside a click or keypress, and Safari holds to that strictly: a
// context made or resumed anywhere else (on page load, in an animation callback) stays silent. So
// the context is woken inside every tap and key on the page, and the first one also plays a
// one-sample silent sound, which is what Safari needs to let the context make noise at all.
function ensureCtx() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (ctx?.state === "closed") { ctx = null; buffers.clear(); } // Safari can close it (audio device change)
  if (!ctx && AC) ctx = new AC();
  return ctx;
}

// A one-sample silent sound played inside the gesture: what Safari needs to let a context make
// noise. Done again on any tap while the context isn't running, because Safari "interrupts" it
// (tab hidden, sleep, headphones swapped, back/forward) and a plain resume() then stays silent.
function prime(c) {
  const src = c.createBufferSource();
  src.buffer = c.createBuffer(1, 1, 22050);
  src.connect(c.destination);
  src.start(0);
}

export function unlockSfx() {
  const fresh = !ctx;
  const c = ensureCtx(); // only ever made here, inside a tap or key (see loadSfx)
  if (!c) return;
  if (!manifest) loadSfx(); // the page loaded while the server was down: fetch again now
  else if (fresh || !buffers.size) decodeAll();
  if (fresh || c.state !== "running") {
    prime(c);
    c.resume().catch(() => {});
  }
}
// every kind of press: which of them Safari counts as the gesture that may start audio varies
for (const ev of ["pointerdown", "mousedown", "pointerup", "click", "keydown", "touchend"]) document.addEventListener(ev, unlockSfx, { capture: true, passive: true });

// Each take loads on its own: one file that fails (mid-regeneration, a dropped request) silences
// only itself, and a load that got nothing is tried again the next time a video starts.
// Download the sounds when a video opens, but don't touch audio: the AudioContext is only made in a
// tap or key (unlockSfx). Made here, on page load, Safari kept it silent for good, even after later
// taps: the sounds played when you'd clicked your way to a video and never after reloading it.
export function loadSfx() {
  if (loading) return loading;
  loading = (async () => {
    const m = await (await fetch("/api/sfx")).json();
    raw.clear();
    await Promise.all(Object.entries(m.sounds).map(async ([name, urls]) => {
      const got = await Promise.allSettled(urls.map(async (u) => {
        const r = await fetch(u);
        if (!r.ok) throw new Error(`${u}: ${r.status}`);
        return r.arrayBuffer();
      }));
      const takes = got.filter((g) => g.status === "fulfilled").map((g) => g.value);
      if (takes.length) raw.set(name, takes);
    }));
    manifest = m;
    if (!raw.size) throw new Error("no sounds loaded");
    if (ctx) await decodeAll(); // already unlocked (a tap came first)
  })().catch(() => { loading = null; }); // try again next time
  return loading;
}

// Decode every downloaded take into playable buffers (needs the AudioContext, so after a tap).
async function decodeAll() {
  if (!ctx) return;
  buffers.clear();
  await Promise.all([...raw].map(async ([name, takes]) => {
    const got = await Promise.allSettled(takes.map((t) => ctx.decodeAudioData(t.slice(0)))); // decoding uses up its input
    const ok = got.filter((g) => g.status === "fulfilled").map((g) => g.value);
    if (ok.length) buffers.set(name, ok);
  }));
}

// Play a named sound now (if loaded and on). `rate` follows the player's speed a little; `talking`
// ducks it under the narration (full level in a pause, a subtle pointer while the voice speaks).
// `glide` [from, to] bends its pitch over the sound to match the motion: rising for something going
// up or arriving, falling for something going down or leaving (the engine works it out).
export function playSound(name, rate = 1, talking = false, glide = null, voice = "") {
  if (!sfx.enabled || !sfx.volume || !manifest) return;
  // a bell shows direction with its notes (a rising or falling pair), never by sliding in pitch
  if ((manifest.bells || []).includes(name)) {
    const [a, b] = glide || [1, 1];
    name = b > a * 1.02 ? `${name}-up` : b < a * 0.98 ? `${name}-down` : name;
    glide = null;
  }
  const urls = manifest.sounds?.[name] || [];
  const takes = buffers.get(name);
  // Web Audio not running (Safari keeps it suspended until it counts a press as the gesture, and
  // sometimes not even then): play the take through an <audio> element instead, the way the
  // narration plays, which Safari doesn't hold back. Only the pitch glide is lost.
  const viaElement = !ctx || ctx.state !== "running" || !takes?.length;
  if (viaElement ? !urls.length : !takes?.length) return;
  const now = performance.now();
  if (now - (last.get(name) || -1e9) < 1000 * (manifest.cooldown?.[name] ?? 0.06)) return;
  // two sounds at nearly the same moment blur into noise: only the more important plays. Coming second,
  // it cuts the first one off (a chime and a tock together read as one muddle: just the chime)
  const rank = (n) => manifest.priority?.[n] ?? 5;
  if (lastAny && now - lastAny.at < 1000 * (manifest.gap ?? 0.15)) {
    if (rank(name) >= rank(lastAny.name)) return;
    try { lastAny.stop?.(); } catch {}
  }
  lastAny = { at: now, name };
  last.set(name, now);
  const level = (manifest.gain[name] ?? 0.15) * (talking ? (manifest.duck ?? 0.65) : 1) * lift(voice) * sfx.volume;
  // a pitched sound on a note of the key stays on it: no random detune, and it doesn't follow the
  // player's speed (1.15x would pull it sharp, off the key the other sounds are in)
  const steady = (manifest.steady || []).includes(name);
  const base = steady ? 1 : Math.min(1.25, Math.max(0.85, rate)) * (0.97 + Math.random() * 0.06);
  if (viaElement) {
    ctx?.resume?.().catch(() => {}); // and try to wake Web Audio for the next one
    const a = new Audio(urls[Math.floor(Math.random() * urls.length)]);
    a.volume = Math.min(1, level); a.preservesPitch = false; a.playbackRate = base * ((glide || [1, 1])[0]);
    a.play().catch(() => {});
    lastAny.stop = () => a.pause();
    return;
  }
  const src = ctx.createBufferSource();
  src.buffer = takes[Math.floor(Math.random() * takes.length)];
  const [from, to] = glide || [1, 1];
  src.playbackRate.setValueAtTime(base * from, ctx.currentTime);
  if (to !== from) src.playbackRate.linearRampToValueAtTime(base * to, ctx.currentTime + src.buffer.duration / (base * (from + to) / 2));
  const gain = ctx.createGain();
  gain.gain.value = level;
  src.connect(gain).connect(ctx.destination);
  src.start();
  lastAny.stop = () => src.stop();
}

// Some voices' clips are levelled louder than the rest (engram/delivery.py): with those, sounds and
// music go up as much, so the balance the mix was set for holds.
export function lift(voice) { return manifest?.levelled?.includes(voice) ? manifest.lift || 1 : 1; }

// The sound an engine action makes on a kind of object ("add" an arrow -> "draw"), or none.
// An empty name in the map is deliberate silence (not every change is worth a sound).
export function soundFor(action, kind = "") {
  const map = manifest?.map || {}, key = `${action}:${kind}`;
  return (key in map ? map[key] : map[action]) || null;
}
export function cardSound(cue) { return manifest?.card?.[cue] || null; }

// Coming back to the tab (or out of the back/forward cache), try to wake the context. Safari may
// refuse outside a gesture; the next tap or key then does it (unlockSfx).
for (const ev of ["visibilitychange", "pageshow"]) {
  window.addEventListener(ev, () => { if (ctx && !document.hidden && ctx.state !== "running") ctx.resume().catch(() => {}); });
}
