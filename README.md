# engram

Turn any note in your Obsidian vault into a short lesson you watch, work through, and then
practice until it sticks.

Every lesson runs in three phases:

| Phase | What happens |
|---|---|
| **1 · See it** | Narrated motion graphics. Short spoken beats, each paired with an animated visual: trees whose nodes glide when they swap, arrays with sliding pointers, equations, code with moving highlights, comparisons. Captions follow the voice word by word. |
| **2 · Do it with me** | Guided problems broken into the steps an expert would take. You do each step. Hints go from a nudge to nearly the answer, every step is checked, and the picture updates as you go. |
| **3 · On your own** | Retrieval practice with no hints. Cards are graded and scheduled with spaced repetition (SM-2): misses come back in minutes, easy ones in days or weeks. **Review** mixes due cards from every lesson. |

## Run it

```bash
cd ~/Desktop/engram
./engram.sh            # opens http://127.0.0.1:8765
```

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the dependencies on first run).
Pick a note in the sidebar, choose the whole note or one section, and press **Make lesson**.
A built-in demo lesson on heap insertion is ready to play right away.

## Claude

Lessons are written by Claude from the note's text. Two backends; `auto` picks the first that works:

- **Anthropic API**: set `ANTHROPIC_API_KEY` in `.env`. Uses `claude-opus-5-5` with adaptive thinking.
- **Claude Code**: if there's no key, engram runs `claude -p` and uses whatever subscription
  Claude Code is logged into. No API key needed.

A lesson takes about 1–3 minutes to generate. It's saved to `data/lessons/`, so you only generate it once.

## Voices

Choose a voice from the menu at the bottom of the sidebar. Audio is cached per sentence in `data/audio/`.

| Voice | Cost | Setup |
|---|---|---|
| **ElevenLabs** | paid | `ELEVENLABS_API_KEY=...` in `.env` (optional: `ELEVENLABS_VOICE_ID`) |
| **Kokoro** | free, open source (Apache-2.0), runs locally | `./scripts/get-kokoro.sh` (about 340 MB) |
| **macOS voice** | free, built in | nothing; uses `say` |
| **Browser voice** | free | nothing; uses the browser's speech engine |

Kokoro is the best free option: an 82M-parameter neural TTS model that sounds close to the paid voices
and runs on the CPU. If a voice fails mid-lesson, the player falls back to the browser voice.

## Configuration

Copy `.env.example` to `.env`. The main settings:

- `ENGRAM_VAULT`: vault path (defaults to the iCloud vault `Notes`)
- `ENGRAM_LLM`: `auto` | `api` | `cli`
- `ENGRAM_TTS`: default voice provider
- `KOKORO_VOICE`, `SAY_VOICE`, `ELEVENLABS_VOICE_ID`: voice choice per provider

The vault is read-only to engram: it never writes to your notes. `Daily/`, `Attachments/`, and
`Templates/` are skipped.

## Keyboard

In **See it**: `space` plays and pauses, `←` and `→` step between beats.
In practice: press `Enter` to check an answer (`⌘Enter` for written answers), and `1`–`4` to rate Again, Hard, Good, or Easy.

## How it fits together

```
engram/
  vault.py     reads notes, frontmatter, sections, wikilinks
  lessons.py   prompt + validation for lesson generation, grading, fresh practice
  schema.py    the lesson format (visualize → guided → practice)
  llm.py       Anthropic API or `claude -p`
  tts.py       ElevenLabs / Kokoro / say, cached
  srs.py       SM-2 scheduling + progress in SQLite
  server.py    FastAPI: JSON API + static frontend
web/
  stage.js     the motion-graphics renderer (visual kinds + in-place updates via `ref`)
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
```
