// Speaks narration through the chosen provider and drives karaoke-style captions.
// Server providers (elevenlabs, kokoro, say) return an audio URL; "browser" uses speechSynthesis.
// Any server failure falls back to the browser voice so a lesson never stalls.

import { api, toast } from "./util.js";

export class Narrator {
  constructor() {
    this.audio = new Audio();
    this.audio.preload = "auto";
    this.urls = new Map(); // `${provider}|${text}` -> Promise<url|null>
    this.provider = "browser";
    this.gender = "female";
    this.voices = {}; // the chosen voice id per provider with a menu of voices (VoiceStudio, Qwen); the rest go by gender
    // VoiceStudio only plays lines rendered ahead (narration.py). Until one is, it's spoken with this
    // fast provider ("kokoro" or "browser") and asked for again next time, in case it's ready by then.
    this.fast = "browser";
    this.onMissing = () => {};
    this.timings = new Map(); // `${provider}|${voice or gender}|${text}` -> {starts, duration} from the voice
    this.rate = 1;
    this.muted = false;
    this.token = 0;
    this.paused = false;
  }

  get voice() { return this.voices[this.provider] || ""; }
  set voice(id) { this.voices[this.provider] = id; }

  _key(text) {
    return `${this.provider}|${this.voice || this.gender}|${text}`;
  }

  _ask(text, key, provider) {
    return api("/api/tts", { method: "POST", body: { text, provider, gender: this.gender, voice: this.voices[provider] || "" } })
      .then((r) => { if (r.timing) this.timings.set(key, r.timing); return r.url || null; });
  }

  _fetch(text) {
    const key = this._key(text);
    if (!this.urls.has(key)) {
      const p = this.provider === "browser"
        ? Promise.resolve(null)
        : this._ask(text, key, this.provider).catch((e) => {
            if (e.status === 409 && this.provider === "voicestudio") {
              // not rendered in this voice yet: speak it with the fast voice, don't remember that
              this.onMissing(text);
              setTimeout(() => { if (this.urls.get(key) === p) { this.urls.delete(key); this.timings.delete(key); } }, 15000);
              return this.fast === "browser" ? null : this._ask(text, key, this.fast).catch(() => null);
            }
            this.urls.delete(key); throw e;
          });
      this.urls.set(key, p);
    }
    return this.urls.get(key);
  }

  // Synthesize ahead and return the voice's word timings ({starts, duration}), or null when the
  // provider doesn't report them (macOS say, browser voice, captions only).
  async prepare(text) {
    if (this.muted || this.provider === "browser") return null;
    try { await this._fetch(text); } catch { return null; }
    return this.timings.get(this._key(text)) || null;
  }

  // Play a sample line in the chosen voice (the sidebar's preview button). onPlaying() fires when the
  // audio is made and starts; the promise resolves when it ends or is stopped.
  async preview(text, onPlaying = () => {}) {
    this.stop();
    const token = ++this.token, alive = () => token === this.token, words = text.split(/\s+/);
    if (this.provider === "browser") { onPlaying(); return this._browser(text, words, () => {}, alive); }
    const r = await api("/api/tts", { method: "POST", body: { text, provider: this.provider, gender: this.gender, voice: this.voice, preview: true } });
    if (!alive() || !r.url) return;
    onPlaying();
    return this._playAudio(r.url, words, () => {}, alive, null);
  }

  // A line heard misread: record it again on the server (logging what was wrong) and drop the old
  // take here, so the next speak() plays the new one.
  async redo(text, { caption = "", words = [], lesson = "" } = {}) {
    const key = this._key(text);
    const r = await api("/api/tts/redo", { method: "POST", body: { text, provider: this.provider, gender: this.gender, voice: this.voice, caption, words, lesson } });
    this.urls.set(key, Promise.resolve(r.url || null));
    if (r.timing) this.timings.set(key, r.timing); else this.timings.delete(key);
    return r;
  }

  prefetch(texts) {
    for (const t of texts) if (t) this._fetch(t).catch(() => {});
  }

  // Resolves when the line finishes (or is interrupted by stop()). onWord(i) fires as words are spoken.
  async speak(text, onWord = () => {}) {
    this.stop();
    const token = ++this.token;
    const words = text.split(/\s+/).filter(Boolean);
    const alive = () => token === this.token;

    if (this.muted) return this._timed(words, onWord, alive);

    let url = null;
    if (this.provider !== "browser") {
      try { url = await this._fetch(text); }
      catch (e) {
        toast(`Voice "${this.provider}" failed, using the browser voice. ${e.message}`);
        this.provider = "browser";
    this.gender = "female";
    this.timings = new Map(); // `${provider}|${gender}|${text}` -> {starts, duration} from the voice
        document.dispatchEvent(new CustomEvent("voicechange", { detail: "browser" }));
      }
      if (!alive()) return;
    }
    if (url) return this._playAudio(url, words, onWord, alive, this.timings.get(this._key(text)));
    if ("speechSynthesis" in window) return this._browser(text, words, onWord, alive);
    return this._timed(words, onWord, alive);
  }

  _playAudio(url, words, onWord, alive, timing) {
    return new Promise((resolve) => {
      const a = this.audio;
      a.src = url;
      a.playbackRate = this.rate;
      // Word starts as fractions of the clip: exact from the voice when it reports them,
      // otherwise estimated (longer words take longer, punctuation adds a pause).
      const starts = timing?.starts?.length === words.length && timing.duration
        ? timing.starts.map((s) => s / timing.duration) : wordStarts(words);
      let raf = 0, last = -1;
      const tick = () => {
        if (!alive()) return;
        if (a.duration) {
          const frac = a.currentTime / a.duration;
          let i = last < 0 ? 0 : last;
          while (i + 1 < starts.length && starts[i + 1] <= frac) i++;
          if (i !== last) { last = i; onWord(i); }
        }
        raf = requestAnimationFrame(tick);
      };
      const done = () => { cleanup(); if (alive()) onWord(words.length); resolve(); };
      const cleanup = () => { cancelAnimationFrame(raf); a.removeEventListener("ended", done); this._stopCurrent = null; };
      raf = requestAnimationFrame(tick);
      a.addEventListener("ended", done);
      this._stopCurrent = () => { cleanup(); resolve(); };
      a.play().catch(() => {
        // Autoplay blocked or decode error: fall back to timed captions so the lesson moves on.
        cleanup();
        this._timed(words, onWord, alive).then(resolve);
      });
    });
  }

  _browser(text, words, onWord, alive) {
    return new Promise((resolve) => {
      const u = new SpeechSynthesisUtterance(text);
      u.rate = this.rate;
      const voice = pickVoice(this.gender);
      if (voice) u.voice = voice;
      const starts = [];
      text.replace(/\S+/g, (_, i) => starts.push(i));
      u.onboundary = (e) => { if (alive() && e.name === "word") onWord(Math.max(0, starts.findIndex((s) => s >= e.charIndex))); };
      const done = () => { this._stopCurrent = null; if (alive()) onWord(words.length); resolve(); };
      u.onend = done;
      u.onerror = done;
      this._stopCurrent = () => { u.onend = u.onerror = null; speechSynthesis.cancel(); resolve(); };
      speechSynthesis.speak(u);
    });
  }

  _timed(words, onWord, alive) {
    return new Promise((resolve) => {
      let i = 0;
      const step = () => {
        if (!alive()) return resolve();
        if (this.paused) { this._timer = setTimeout(step, 100); return; }
        onWord(i);
        if (i >= words.length) return resolve();
        const w = words[i++] || "";
        this._timer = setTimeout(step, (150 + w.length * 32 + (/[.!?]$/.test(w) ? 260 : /[,;:]$/.test(w) ? 130 : 0)) / this.rate);
      };
      this._stopCurrent = () => { clearTimeout(this._timer); resolve(); };
      step();
    });
  }

  pause() {
    this.paused = true;
    if (!this.audio.paused) this.audio.pause();
    if ("speechSynthesis" in window && speechSynthesis.speaking) speechSynthesis.pause();
  }

  resume() {
    this.paused = false;
    if (this.audio.src && this.audio.paused && this.audio.currentTime > 0 && !this.audio.ended) this.audio.play().catch(() => {});
    if ("speechSynthesis" in window && speechSynthesis.paused) speechSynthesis.resume();
  }

  stop() {
    this.token++;
    this.paused = false;
    this.audio.pause();
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    const s = this._stopCurrent;
    this._stopCurrent = null;
    if (s) s();
  }
}

export function wordStarts(words) {
  const weight = (w) => 1 + w.length + (/[.!?]["')]?$/.test(w) ? 6 : /[,;:—]$/.test(w) ? 3 : 0);
  const total = words.reduce((a, w) => a + weight(w), 0) || 1;
  let acc = 0;
  return words.map((w) => { const s0 = acc / total; acc += weight(w); return s0; });
}

function pickVoice(gender = "female") {
  const voices = speechSynthesis.getVoices().filter((v) => v.lang?.startsWith("en"));
  const prefer = gender === "male"
    ? ["Eddy", "Daniel", "Aaron", "Arthur", "Google UK English Male", "Microsoft Guy", "Microsoft David", "Fred"]
    : ["Samantha", "Ava", "Zoe", "Flo", "Google US English", "Google UK English Female", "Microsoft Aria", "Microsoft Zira"];
  for (const name of prefer) {
    const v = voices.find((x) => x.name.includes(name));
    if (v) return v;
  }
  return voices.find((v) => v.localService) || voices[0] || null;
}
