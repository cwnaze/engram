// Video sound effects (made by engram/sfx.py): loaded once, then played on the engine's events,
// a few takes of each so repeats don't sound mechanical. The YouTube export mixes the same files
// at the same events, so the preview sounds like the MP4.

let ctx = null, manifest = null, loading = null;
const buffers = new Map(); // sound name -> [AudioBuffer]
const last = new Map(); // sound name -> when it last played (ms), so a burst of adds is one tick

function enabledSaved() { try { return localStorage.getItem("engram.sfx") !== "0"; } catch { return true; } }

export const sfx = {
  enabled: enabledSaved(),
  setEnabled(on) { this.enabled = on; try { localStorage.setItem("engram.sfx", on ? "1" : "0"); } catch {} },
};

// Browsers only let audio start inside a click or keypress, and Safari holds to that strictly: a
// context made or resumed anywhere else (on page load, in an animation callback) stays silent. So
// the context is woken inside every tap and key on the page, and the first one also plays a
// one-sample silent sound, which is what Safari needs to let the context make noise at all.
function ensureCtx() {
  const AC = window.AudioContext || window.webkitAudioContext;
  if (!ctx && AC) ctx = new AC();
  return ctx;
}

let primed = false;
export function unlockSfx() {
  const c = ensureCtx();
  if (!c) return;
  if (c.state !== "running") c.resume().catch(() => {});
  if (!primed) {
    const src = c.createBufferSource();
    src.buffer = c.createBuffer(1, 1, 22050);
    src.connect(c.destination);
    src.start(0);
    primed = true;
  }
}
for (const ev of ["pointerdown", "keydown", "touchend"]) document.addEventListener(ev, unlockSfx, { capture: true, passive: true });

// Each take loads on its own: one file that fails (mid-regeneration, a dropped request) silences
// only itself, and a load that got nothing is tried again the next time a video starts.
export function loadSfx() {
  if (loading) return loading;
  loading = (async () => {
    if (!ensureCtx()) return;
    const m = await (await fetch("/api/sfx")).json();
    buffers.clear();
    await Promise.all(Object.entries(m.sounds).map(async ([name, urls]) => {
      const got = await Promise.allSettled(urls.map(async (u) => {
        const r = await fetch(u);
        if (!r.ok) throw new Error(`${u}: ${r.status}`);
        return ctx.decodeAudioData(await r.arrayBuffer());
      }));
      const takes = got.filter((g) => g.status === "fulfilled").map((g) => g.value);
      if (takes.length) buffers.set(name, takes);
    }));
    manifest = m;
    if (!buffers.size) throw new Error("no sounds loaded");
  })().catch(() => { loading = null; }); // try again next time
  return loading;
}

// Play a named sound now (if loaded and on). `rate` follows the player's speed a little; `talking`
// ducks it under the narration (full level in a pause, a subtle pointer while the voice speaks).
export function playSound(name, rate = 1, talking = false) {
  if (!sfx.enabled || !ctx || !manifest) return;
  const takes = buffers.get(name);
  if (!takes?.length) return;
  const now = performance.now();
  if (now - (last.get(name) || -1e9) < 1000 * (manifest.cooldown?.[name] ?? 0.06)) return;
  last.set(name, now);
  if (ctx.state !== "running") ctx.resume().catch(() => {}); // only works after a tap; unlockSfx handles that
  const src = ctx.createBufferSource();
  src.buffer = takes[Math.floor(Math.random() * takes.length)];
  src.playbackRate.value = Math.min(1.25, Math.max(0.85, rate)) * (0.97 + Math.random() * 0.06);
  const gain = ctx.createGain();
  gain.gain.value = (manifest.gain[name] ?? 0.15) * (talking ? (manifest.duck ?? 0.65) : 1);
  src.connect(gain).connect(ctx.destination);
  src.start();
}

// The sound an engine action makes on a kind of object ("add" an arrow -> "draw"), or none.
export function soundFor(action, kind = "") { return manifest?.map?.[`${action}:${kind}`] || manifest?.map?.[action] || null; }
export function cardSound(cue) { return manifest?.card?.[cue] || null; }
