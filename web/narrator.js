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
    this.rate = 1;
    this.muted = false;
    this.token = 0;
    this.paused = false;
  }

  _fetch(text) {
    const key = `${this.provider}|${this.gender}|${text}`;
    if (!this.urls.has(key)) {
      const p = this.provider === "browser"
        ? Promise.resolve(null)
        : api("/api/tts", { method: "POST", body: { text, provider: this.provider, gender: this.gender } })
            .then((r) => r.url || null)
            .catch((e) => { this.urls.delete(key); throw e; });
      this.urls.set(key, p);
    }
    return this.urls.get(key);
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
        document.dispatchEvent(new CustomEvent("voicechange", { detail: "browser" }));
      }
      if (!alive()) return;
    }
    if (url) return this._playAudio(url, words, onWord, alive);
    if ("speechSynthesis" in window) return this._browser(text, words, onWord, alive);
    return this._timed(words, onWord, alive);
  }

  _playAudio(url, words, onWord, alive) {
    return new Promise((resolve) => {
      const a = this.audio;
      a.src = url;
      a.playbackRate = this.rate;
      const tick = () => {
        if (!alive()) return;
        if (a.duration) onWord(Math.min(words.length - 1, Math.floor((a.currentTime / a.duration) * words.length)));
      };
      const done = () => { cleanup(); if (alive()) onWord(words.length); resolve(); };
      const cleanup = () => { a.removeEventListener("timeupdate", tick); a.removeEventListener("ended", done); this._stopCurrent = null; };
      a.addEventListener("timeupdate", tick);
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
      const per = 380 / this.rate;
      let i = 0;
      const step = () => {
        if (!alive()) return resolve();
        if (this.paused) { this._timer = setTimeout(step, 100); return; }
        onWord(i++);
        if (i > words.length) return resolve();
        this._timer = setTimeout(step, per);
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
