# How it fits together

A local FastAPI server and a plain JavaScript frontend, with no build step. Lessons are JSON files in
`data/lessons/`; progress and card schedules are in `data/engram.db`.

```
engram/
  vault.py     reads notes, frontmatter, sections, wikilinks
  lessons.py   prompt + validation for lesson generation, grading, fresh practice
  schema.py    the lesson format (visualize → guided → practice)
  llm.py       Anthropic API or `claude -p`
  tts.py       ElevenLabs / VoiceStudio / Phonon / Qwen3-TTS / Kokoro / say, cached
  delivery.py  pace, pauses and mastering for the local voices
  narration.py VoiceStudio narration rendered ahead in the background, one lesson at a time
  srs.py       SM-2 scheduling (exam-aware), progress, sessions, exam attempts in SQLite
  plans.py     study plans, session resolution against the calendar, practice exam grading
  secretary.py read-only bridge to the study calendar (the secretary's file, or a private iCal address)
  covers.py    YouTube thumbnails and the details YouTube Studio asks for
  video.py     storyboard → filmstrip → verify → repair for the motion-graphics videos
  server.py    FastAPI: JSON API + static frontend
web/
  motion.js    the motion engine: one canvas, camera, objects, word-anchored actions (GSAP)
  video.js     the phase 1 player (voice + timeline in sync, checks, seeking)
  asking.js    the questions before a reveal: how far a skip may go, marking a typed answer
  thumb.js     draws a YouTube thumbnail
  film.js      builds a whole video on one timeline (filmstrip renderer, seeking)
  layout.js    text checks on a rendered frame (cut off, colliding, too small)
  stage.js     the simpler renderer used for guided-practice step pictures
  narrator.js  voice playback + word-synced captions
  app.js       library, lesson player, guided coach, practice + review
examples/      the demo lesson, also a reference for the lesson format
```

Visuals that share a `ref` update in place instead of stacking, so a sequence of beats becomes
an animation: a tree re-laid out after a swap tweens every node to its new position. See
`examples/demo-heap-insertion.json` for the format.

## Tests

```bash
uv run --group dev pytest
node --test tests/
```

`uv run python scripts/screenshots.py` retakes the README's screenshots from a made-up vault.

---

[Back to the README](../README.md)
