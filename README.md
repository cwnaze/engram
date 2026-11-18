# engram

Turn any note in your Obsidian vault into a short lesson you watch, work through, and then
practice until it sticks.

Every lesson runs in three phases:

| Phase | What happens |
|---|---|
| **1 · See it** | Narrated motion graphics. Short spoken beats, each paired with an animated visual: trees whose nodes glide when they swap, arrays with sliding pointers, equations, code with moving highlights, comparisons. Lessons are storyboarded one sentence at a time, and **every sentence moves the picture**. **Cues** time the motion to the words: the swap happens on "swap", a new node appears on "insert", whatever the narration names lights up while the rest dims, and lists fill in as they're spoken. Captions follow the voice word by word. Every scene ends with a **quick check** question; miss it and you can rewatch the scene. |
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

## Study plans and practice exams

A **plan** strings lessons into dated sessions toward an exam (or a self-study topic):

| Session | What happens in engram |
|---|---|
| **Learn** | the session's lessons, phases 1 and 2 |
| **Reps** | the due practice cards from those lessons |
| **Practice exam** | a timed exam: auto-saved answers, objective questions checked locally, written answers graded by Claude against a rubric, a by-topic score with links to the lessons to redo |
| **Debrief** | the last practice exam's weak topics, and the lessons to redo |

Cards from a plan's lessons first come due at their Reps session. Their intervals are capped so every
card comes back at least once more before the exam.

Plans are made by the `/study-plan` and `/learn` Claude Code skills, through the CLI below.

### Secretary calendar

If the [secretary](https://github.com/cwnaze/claude-secretary) plugin is set up (`~/.claude-secretary.json`),
engram reads its calendar file. A study block whose description contains a session's deep link
(`http://127.0.0.1:8765/#/session/<plan>/<session>`) **is** that session: its time comes from the calendar,
so moving the block in your calendar moves the session in engram. Clicking the link in your calendar
app opens the session. engram never writes to the calendar; the skills book blocks through the secretary.

### CLI

```
./engram.sh status [--json]
./engram.sh plan create --file plan.json      # prints plan id + every session's deep link
./engram.sh plan generate <plan> [--jobs 2]   # make the plan's lessons (re-runnable)
./engram.sh plan attach <plan> <key> <lesson-id>
./engram.sh plan show|delete <plan>  ·  plan list
./engram.sh sessions [--from today] [--to +7d] [--json]
./engram.sh exam import --file exam.json [--plan P] [--session S]
./engram.sh lesson generate --note N [--section S] [--focus F] [--context C]
./engram.sh lesson import --file lesson.json
./engram.sh lesson upgrade [<lesson-id> ...]    # add checks and re-storyboard lessons whose pictures sit still
```

Every run writes `~/.engram.json` (`home`, `url`, `data`) so skills and other tools can find this install.
The plan and exam formats are the Pydantic models in `engram/schema.py`.

## Claude

Lessons are written by Claude from the note's text. Two backends; `auto` picks the first that works:

- **Anthropic API**: set `ANTHROPIC_API_KEY` in `.env`. Uses `claude-opus-5-5` with adaptive thinking.
- **Claude Code**: if there's no key, engram runs `claude -p` and uses whatever subscription
  Claude Code is logged into. No API key needed.

A lesson takes about 1–3 minutes to generate. It's saved to `data/lessons/`, so you only generate it once.

## Voices

Choose a voice from the menu at the bottom of the sidebar, and switch between a **female and a male
narrator** with the toggle there or in the lesson player's controls. Audio is cached per sentence and
voice in `data/audio/`.

| Voice | Cost | Setup |
|---|---|---|
| **ElevenLabs** | paid | `ELEVENLABS_API_KEY=...` in `.env` (optional: `ELEVENLABS_VOICE_ID`) |
| **Kokoro** | free, open source (Apache-2.0), runs locally | `./scripts/get-kokoro.sh` (about 350 MB). Female `af_heart`, male `am_michael` by default |
| **macOS voice** | free, built in | nothing; uses `say` |
| **Browser voice** | free | nothing; uses the browser's speech engine |

Kokoro is the best free option: an 82M-parameter neural TTS model that sounds close to the paid voices
and runs on the CPU. If a voice fails mid-lesson, the player falls back to the browser voice.

## Configuration

Copy `.env.example` to `.env`. The main settings:

- `ENGRAM_VAULT`: vault path (defaults to the iCloud vault `Notes`)
- `ENGRAM_LLM`: `auto` | `api` | `cli`
- `ENGRAM_TTS`: default voice provider
- `KOKORO_VOICE_FEMALE` / `KOKORO_VOICE_MALE` (and the same pair for `SAY_` and `ELEVENLABS_`): which
  voice the female/male toggle uses for each provider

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
  srs.py       SM-2 scheduling (exam-aware), progress, sessions, exam attempts in SQLite
  plans.py     study plans, session resolution against the calendar, practice exam grading
  secretary.py read-only bridge to the secretary's calendar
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
