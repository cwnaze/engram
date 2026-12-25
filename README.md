<div align="center">

# Engram

**Turn the notes in your Obsidian vault into lessons you watch, work through and remember.**

Narrated motion-graphics videos, guided problems and spaced repetition, made from your own notes
and run from your own computer.

![Python](https://img.shields.io/badge/python-3.11%2B-5a7d6a)
![Runs locally](https://img.shields.io/badge/app-runs%20locally-c08552)
[![Obsidian](https://img.shields.io/badge/works%20with-Obsidian-7c6bb0)](https://obsidian.md)

[Quick start](#quick-start) · [Features](#features) · [A lesson](#a-lesson) · [Voices](#voices) · [Models](#models) · [Configuration](#configuration) · [Docs](#documentation)

<img src="docs/images/video.png" alt="A lesson playing in Engram: a globe and a satellite standing in open space, with the lesson's three phases above and the player's controls below" width="900">

<sub>Every screenshot uses a made-up demo vault (<code>scripts/screenshots.py</code>), never real data.</sub>

</div>

---

## Why Engram

Rereading notes feels like studying, but little of it stays. Engram takes the notes you already have and
makes you do something with them: work it out before the answer appears, solve the problem a step at a time,
then recall it days later with nothing to lean on.

- **Made from your notes.** A lesson covers what your lecture covered. Engram reads the vault and never
  edits the notes in it.
- **Pictures that explain.** Things move, open up and rearrange as the narrator names them, in a 3D space
  that settles into a flat diagram when the diagram is the point.
- **Yours to run.** The app, your lessons and your progress live on your computer. Bring the model you
  already have (Claude, ChatGPT, Gemini or a local one) and a free local voice, or a paid one.

## Features

| | |
|---|---|
| **Videos** | A narrated video per lesson, with a question to work out before each reveal and a quick check after it. Long ones come in parts of about five or six minutes. |
| **Guided problems** | Worked one step at a time, with hints that go from a nudge to nearly the answer, and a picture that updates as you go. |
| **Review** | Practice cards from every lesson, scheduled with spaced repetition. A miss comes back in minutes, an easy one in days or weeks. |
| **Learn something new** | Name a topic and Engram finds official sources, plans a course for you to approve, and adds it to your vault with every source linked. |
| **Study plans** | Dated sessions toward an exam: learn, reps, a timed practice exam and a debrief on what you missed. Move the block on your calendar and the session moves too. |
| **Voices** | ElevenLabs, or free voices that run on your computer: Phonon, Qwen3-TTS, Kokoro, VoiceStudio and the macOS voice. |
| **YouTube** | Export a 1080p video or shorts with captions, chapters and a description, or publish them on a schedule. Three thumbnails per video, ready for YouTube's A/B tests. |
| **Sharing** | Send a lesson or a whole unit as one file that opens in someone else's Engram. |
| **Themes** | Eight, each in light and dark, that style the app and its videos together. |

## Quick start

You need [uv](https://docs.astral.sh/uv/) and a vault (any folder of Markdown works). Making lessons also
needs a model: Claude Code signed in, an Anthropic API key, or [another one](docs/models.md).

```bash
git clone https://github.com/cwnaze/engram.git
cd engram
./engram.sh
```

The first run installs Python and the dependencies, then opens <http://127.0.0.1:8765>. Pick your vault,
and Engram works out your courses, units and lectures from its folders, headings and links. A demo lesson
on heap insertion is ready to play.

To make your own, open a course, pick the lectures you want, and press **Make**.

<details>
<summary>Optional extras</summary>

| For | Install |
|---|---|
| Exporting MP4s | [ffmpeg](https://ffmpeg.org) (`brew install ffmpeg`) |
| The best free voice on an Apple Silicon Mac | `./scripts/get-phonon.sh` |
| A free voice on any computer | `./scripts/get-kokoro.sh` |

</details>

## A lesson

| | |
|---|---|
| <img src="docs/images/home.png" alt="Home: the next thing to do, with the courses beside it"> | <img src="docs/images/course.png" alt="A course page: its units and lectures along a branching line"> |
| **Home** answers one question, what to do next, and starts it in one click. | **A course** shows its units and lectures, and what's been made for each. |
| <img src="docs/images/guided.png" alt="A guided problem with its steps, a hint and a picture"> | <img src="docs/images/review.png" alt="A practice card waiting for an answer"> |
| **Do it with me** checks every step and hints when you're stuck. | **Review** mixes the cards that are due from every lesson. |

1. **See it.** A narrated video: a hook, a scene per concept, and a recap. It stops before each reveal so
   you work it out first.
2. **Do it with me.** Problems broken into the steps an expert would take.
3. **On your own.** Recall with no hints, on a schedule that spreads out as you improve.

[How a lesson teaches](docs/learning.md) covers the reasoning, and [Videos](docs/videos.md) how one is
written, drawn and checked.

## Learn something new

<img src="docs/images/learn.png" alt="The Learn page, asking what you want to learn" width="900">

Engram accepts only official sources: documentation, standards, government agencies, universities, open
textbooks and peer-reviewed research. You see the sources and the outline before anything is written to
your vault. A model writes the notes, so check anything that matters against the links under each one.

## Voices

ElevenLabs costs money. The others are free and run on your computer.

| Voice | Good for |
|---|---|
| **ElevenLabs** | The most natural read, with Eleven v4 |
| **Phonon** | The best free choice on an Apple Silicon Mac |
| **Kokoro** | The best free choice elsewhere; runs on the CPU |
| **Qwen3-TTS** | Cloning your own narrator, best on an NVIDIA GPU |
| **VoiceStudio** | A separate free app; narration is made ahead of time |

Setup, voice picking and what each one costs to run are in [Voices](docs/voices.md).

## Models

| `ENGRAM_LLM` | Runs on |
|---|---|
| `cli` | Your Claude subscription, through Claude Code |
| `api` | An Anthropic API key |
| `codex` | Your ChatGPT plan, through the Codex CLI |
| `agy` | Your Google AI plan, through the Antigravity CLI |
| `openai` | Any OpenAI-compatible server, including local ones |

List several (`cli,codex,agy`) and Engram moves to the next when one reaches its usage limit. You can also
send each kind of work to its own model. See [Models](docs/models.md).

## Configuration

Everything is in **Settings** in the app, which saves to `.env`. The ones people change most:

| Setting | Default | What it does |
|---|---|---|
| `ENGRAM_VAULT` | picked in setup | The vault to read |
| `ENGRAM_LLM` | `auto` | The model, or several in order |
| `ENGRAM_TTS` | `auto` | The narration voice |
| `ENGRAM_JOBS` | `3` | Lessons made at once for a study plan |
| `ENGRAM_CALENDAR_URL` | none | A private calendar address, for study sessions |
| `ENGRAM_PORT` | `8765` | Where the app opens |

The rest are in [Configuration](docs/configuration.md) and [`.env.example`](.env.example).

## Privacy

Engram listens only on your computer unless you change `ENGRAM_HOST`. What leaves it is what you set up:
note text goes to the model you chose, narration to ElevenLabs if you use it, and videos to YouTube if you
publish them. Keys stay in `.env`, which git ignores.

## Documentation

| | |
|---|---|
| [How a lesson teaches](docs/learning.md) | The three phases, breaks, guesses, checks, video stats, and learning a new topic |
| [Videos](docs/videos.md) | How they're written, drawn and checked; pictures, sound and themes |
| [Voices](docs/voices.md) | Every voice, its setup, and getting the best from ElevenLabs |
| [Models](docs/models.md) | Backends, fallbacks and sending each step to its own model |
| [YouTube and sharing](docs/youtube.md) | Exporting, publishing on a schedule, and sharing lessons |
| [Study plans](docs/study-plans.md) | Plans, practice exams, the calendar and the command line |
| [Configuration](docs/configuration.md) | Settings and where they're kept |
| [Architecture](docs/architecture.md) | What each file does, and the tests |

## Development

```bash
uv run --group dev pytest
node --test tests/
```

The app is a FastAPI server and plain JavaScript, with no build step. Start with
[Architecture](docs/architecture.md).

## License

[MIT](LICENSE). Bundled third-party files keep their own licenses, such as
[three.js](web/vendor/three-LICENSE.txt) and the [icons](web/icons-LICENSE.txt).
