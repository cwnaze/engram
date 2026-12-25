# Voices

Choose a voice from the menu at the bottom of the sidebar, and switch between a **female and a male
narrator** with the toggle there or in the lesson player's controls. With VoiceStudio, a menu of
all its voices replaces the toggle: its default voice, the voice profiles you've made in it, and
the preset voices of each engine it has ready (an engine whose model fails to load drops out of the
menu until VoiceStudio restarts). Exports use the voice you picked. Audio is cached per sentence and
voice in `data/audio/`.

**Delivery.** The free local voices (Phonon, Qwen, Kokoro) follow the beat: a script marks a line `hook`, `calm`,
`curious`, `warm`, `reveal`, `wry` or `grave`, and that sets its pace, the pause between its sentences and how
long it's left to land (`engram/delivery.py`). It changes timing, not emotion. An unmarked question reads as
curious and anything else as calm. Every clip is then mastered the same way: rumble cut, a little presence,
light compression and de-essing, -16 LUFS with a -1.5 dBTP limit. Phonon and Qwen report no word timings, so
engram works them out by matching the pauses it hears to the punctuation (about 90 ms off on average).
ElevenLabs takes the delivery from the words themselves (see below).

VoiceStudio takes 20–45 seconds a line, far too slow to speak a lesson live, so its narration is
**rendered ahead**. Pick its voice in the **narrator menu next to "Make lesson"** (on a note, a class or a
unit page), and once the lesson is made, every line is rendered once in the background and reused from
then on. Opening a lesson in a VoiceStudio voice it hasn't been rendered in queues that voice, and
the line under the lesson's title shows the progress. Until a line is ready, Kokoro (or the browser
voice) reads it, so playback never waits. Switching between voices a lesson has been rendered in, or to
Kokoro or the browser voice, is instant. Rendering makes all the speech first and then times all the
words, so VoiceStudio keeps one model loaded per pass instead of swapping models on every line.

VoiceStudio is the one voice that needs another app: it doesn't come with engram, so install it
separately. Once it's installed and running, engram picks it up with no other setup.

| Voice | Cost | Setup |
|---|---|---|
| **ElevenLabs** | paid | an API key in Settings (Text to Speech, and Voices read for the voice menus). Its videos play at 1×. See [ElevenLabs](#elevenlabs) |
| **VoiceStudio** | free, open source (AGPL-3.0), runs locally as a separate app | Not included with engram: download and install [VoiceStudio](https://github.com/debpalash/VoiceStudio/releases) yourself (Mac, Windows and Linux builds), then start it. Engram is compatible with it and adds it to the voice menu, within about 30 seconds, whenever it's running (`VOICESTUDIO_URL`, default `http://127.0.0.1:3900`); while it's closed, it isn't listed. Word timings come from transcribing each take, so its WhisperX recognizer should be active (`voicestudio engines select --type asr whisperx`). The first line after launch waits while its models load |
| **Phonon** | free, open source (Apache-2.0), runs locally on Apple Silicon | `./scripts/get-phonon.sh` (about 200 MB). [Gradium's 31M-parameter model](https://huggingface.co/gradium/phonon-31m-en), the first free voice engram picks on a Mac: on an 8 GB M2 it makes a line in about a tenth of its length, in under 1 GB of memory. Ten voices; female Maeve (British) and male Sterling (American) by default (`PHONON_VOICE_FEMALE`, `PHONON_VOICE_MALE`) |
| **Qwen3-TTS** | free, open source (Apache-2.0), runs locally on Apple Silicon or an NVIDIA GPU | Mac: `./scripts/get-qwen.sh` (two 0.6B models, about 1 GB each, through [mlx-audio](https://github.com/Blaizzy/mlx-audio)). Windows: `scripts\get-qwen.ps1`; Linux: `./scripts/get-qwen.sh` (Qwen's own [qwen-tts](https://github.com/QwenLM/Qwen3-TTS) on PyTorch CUDA 12.8, two 0.6B models, about 2.4 GB each, ~2.6 GB of VRAM; start engram with `uv run --extra qwen python -m engram`). Speaks live, faster than real time once loaded on a GPU (an RTX 5070 Ti at ~0.9x a line's length with CUDA graphs); on an 8 GB M2 it needs about 5 GB of memory and can fall behind, so use Phonon there. The first line after picking it waits a few seconds for the model. On a GPU, `./engram.sh lesson narrate <lesson-id ...> [--plan P] --voice ryan` renders a lesson's narration ahead, 8 lines at a time (`QWEN_BATCH`), at ~0.16x real time. A menu of its preset speakers (Ryan and Aiden are its native English ones) and of **cloned voices**: put a 5-15 second clip in `data/voices/<name>.wav` and what it says in `data/voices/<name>.txt`, and it's listed under "Your voices". Built for one consistent narrator across a whole video: each preset speaker gets one reference clip (made the first time it's used, in `data/voices/.anchors/`), every line is cloned from it with a fixed seed, a take whose pitch drifts is redone, and every line's pace is pulled part of the way toward ~160 words a minute (pitch kept) |
| **Kokoro** | free, open source (Apache-2.0), runs locally | `./scripts/get-kokoro.sh` (about 350 MB). Female `af_heart`, male `am_fenrir` by default. Reports word timings, so motion lands on the spoken word |
| **macOS voice** | free, built in | nothing; uses `say` |
| **Browser voice** | free | nothing; uses the browser's speech engine |

On a Mac, Phonon is the best free option; elsewhere it's Kokoro, an 82M-parameter model that runs on the
CPU. If a line fails mid-lesson, the player tries it once more, then a voice on
this computer reads it (the browser's, if no other is set up). After two failed lines in a row that voice takes over.

## ElevenLabs

engram reads with **Eleven v4** (`ELEVENLABS_MODEL=eleven_v4`), ElevenLabs' newest model. A plan or a voice
that can't use it gets Multilingual v2 instead.

- **Settings.** v4 takes two: stability (0.5) and similarity (0.75), both ElevenLabs' own defaults. Higher
  stability is steadier and flatter; higher similarity can sound less natural. The style, warmer-read and
  delivery options only affect the older models.
- **Lines in context.** A sentence recorded alone starts cold. The player sends each line with the one before
  and the one after it, so the voice reads it as part of what's being said. An export records a whole scene
  in one take.
- **Choosing a voice.** The voice matters more than any setting. ElevenLabs says v4 follows professional
  voice clones most closely, so look in its Voice Library for one made for narration, e-learning or
  explainers. Add it to your account, then pick it in **Settings › ElevenLabs**.
- **Default voices are going away.** ElevenLabs retires its Default voices (Sarah, George, Matilda, Brian and
  the rest) on December 31, 2026. engram's own defaults are Sarah and George, so choose another before then.
- **Credits.** Recordings are cached, so a line is paid for once. Changing the voice, the model or a setting
  records lines again. **Re-record lines that sound wrong** (`ELEVENLABS_CHECK`) is off by default because its
  false alarms cost credits; use the player's **Misread** button instead.

---

[Back to the README](../README.md)

## Reading aloud for other apps

Anything on this computer that speaks OpenAI's speech API can use Engram's Kokoro: `POST /v1/audio/speech`
(mp3, wav, opus, flac, aac or pcm) and `GET /v1/audio/voices`. The voice `engram` is Engram's own, and a mix such as
`af_bella(2)+af_sky` blends voices by weight.
