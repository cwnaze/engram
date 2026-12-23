# engram

Turn any note in your Obsidian vault into a short lesson you watch, work through, and then
practice until it sticks.

Every lesson runs in three phases:

| Phase | What happens |
|---|---|
| **1 · See it** | A narrated **motion-graphics video** played live on one continuous canvas: a hook, one scene per concept (setup → build → transform → payoff), and a recap. The picture is a real 3D space: a scene can open on solid things seen from the side, then the camera rises until the same ground is a flat 2D diagram. Objects persist and transform instead of being swapped out, scene changes fly the camera to the next scene's ground, equations rearrange term by term, graphs morph as parameters change, and every visual event lands on the word that names it (the voice reports word timings). Whatever is being discussed is highlighted and the rest dims. Before each concept's reveal the video stops and you **commit to a guess** (no feedback: the reveal is the answer, and afterward it shows what you guessed). Each concept ends with a **quick check**, and every answer becomes a practice card (a miss comes back in minutes); miss it and the key part replays, then a different question on the same idea is asked. Leave partway and the lesson resumes where you stopped. |
| **2 · Do it with me** | Guided problems broken into the steps an expert would take. You do each step. Hints go from a nudge to nearly the answer, every step is checked, and the picture updates as you go. |
| **3 · On your own** | Retrieval practice with no hints. Cards are graded and scheduled with spaced repetition (SM-2): misses come back in minutes, easy ones in days or weeks. **Review** mixes due cards from every lesson. |

## Run it

```bash
cd ~/Desktop/engram
./engram.sh            # opens http://127.0.0.1:8765
```

Requires [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 and the dependencies on first run).
The first screen sets up your vault: pick it, and engram works out how it's organized from its structure
(folders, frontmatter, headings, links; never what the notes say). Turn off any course, project or folder you
don't want in engram, adjust how groups, hubs, units and lectures are found (the counts and example headings
update as you go), then pick a narrator voice and a model in Settings. Reopen it any time from the vault name
in the sidebar.
The sidebar lists your **courses** (each hub note). A course's page shows its units, a unit's page its lessons, and
you pick there which lectures to make. To make a lesson from a single note or one section of it, search for the note in
the sidebar, choose what it should cover, and press **Make lesson**.
A built-in demo lesson on heap insertion is ready to play right away.

## Learn anything

**Learn something new** in the sidebar (or a search for something you have no notes on) turns a topic into a course:

1. A model with web search finds pages from official sources: a project's own documentation, standards, government
   agencies, universities, open textbooks, peer-reviewed research, professional societies and edited references.
   Blogs, forums, Wikipedia and tutorial sites are refused, whatever the model says about them.
2. engram downloads those pages itself (respecting robots.txt) and plans units and lectures from the ones it could read.
3. You look over the sources and the outline, and leave out what you don't want. Nothing is in your vault yet.
4. Each lecture is written from its own sources, with links to them, and the course is added to your vault: a hub note
   with its units, and a note per lecture. It then works like any other course.

Searching needs Claude Code or an Anthropic API key. The notes are written by a model from the pages it read, so check
anything that matters against the links at the foot of each note. The pages stay in `data/learn/`.

## The look

The app opens in **Atlas**: a drafting table under a lamp, bone ink on petrol, and orange kept for the
next thing to do. Home answers one question, what to do next, and starts it in one click. Beside it is
that lesson's **trace**, a figure plotted from the lesson's own id, so each one is different: every phase
you finish inks another pass of it, and once its cards come due the line thins until you review them.
A unit is a route of these figures, from faint to firm.

Seven more themes come with it (Night, Paper, Chalkboard, Blueprint, Notebook, Studio, and Warm, an
experiment), each with a light and a dark mode that styles the app and its videos together. Pick the theme
at the foot of the sidebar and flip it with the sun/moon button beside it; each theme remembers its own
mode. The YouTube export renders in whichever theme and mode you're watching. With "reduce motion" on in
your system settings, the app shows the finished drawings instead of drawing them.

Videos **show the thing, not its name**: when the narration names something concrete (a clock, money,
a lock, a server, a person), the storyboard draws it as an icon from the [Lucide](https://lucide.dev)
set (ISC license, bundled in `web/icons.js`; `python -m engram.icons build <lucide-static>` refreshes
it), and the picture brings its own motion and sound: a clock's hands sweep as it ticks, a coin drops,
a lock clicks, a bell rings. An icon can flip into another as the thing changes (a lock opening).
Every motion the narration describes happens on screen as that motion: values that shift slide
into the next slot (an array's insert and remove, or a run of sets that copies a neighbor), a value
written into an empty slot drops in, and only a value changing in place flips like a split-flap
display. A row that grows (a node added at either end of a chain, a slot added to a full array)
slides over first so it stays centered.

Videos also have **sound effects**, recordings from the [Wyzowl SFX Kit](https://github.com/wyzowl/sfx-kit)
(CC0: free for anything, no credit required) kept in `assets/sfx/`, chosen by what's happening on screen:
a soft whoosh on scene changes and camera moves, a swish as something moves or rearranges (a zip in or
out when it goes up or down), a small pop as a shape appears, a keypress as code appears, a tick as a
value steps, a marimba note per word said, a marimba chord on the payoff, and in a YouTube video's
quick checks a tick-down and a two-bell chime on the answer. `engram/sfx.py`'s `LIBRARY` says which
recording plays for which sound; `python -m engram.sfx build <sfx-kit checkout>` re-prepares them.
They play at full level in pauses and duck under the narration to a subtle pointer at the visual
it's describing. **♪ Sounds / ♪ Off** in the player turns them off; the export follows the same
setting.

## Built for attention and memory

Each choice here follows the research collected in issue #4, and the stats below exist to check it:

- **Parts.** A long video comes in parts of about five or six minutes (2-3 concept scenes; older videos
  are grouped by their spoken words, `engram/parts.py`). After each part the player stops for a break:
  the part's key frames as stills, a short review (each scene's other question plus one from an earlier
  part, all becoming practice cards), a one-question **self-explanation** graded against the part's
  rubric, then **Continue** or **Stop here** (it resumes at the next part). Everything at the break is
  optional.
- **Misconceptions.** Every concept scene names the wrong idea a beginner holds, offers it among the
  guesses, and shows it breaking on screen; the verifier fails a scene without one.
- **Quiet by default.** Music never plays under an explanation. In a video it's off unless turned on, and
  then plays only where no one has spoken for a few seconds (the opening, a quick check's thinking
  time, the end); a short has a quiet bed under it, on unless turned off. The tracks are calm CC0
  ambient pieces in `assets/music/` (sources in its SOURCES.md), with a dip in the voice's range. The repetitive
  sounds (the camera swoosh, ticks, bells) are spaced out, and sounds tied to an event stay.
  Captions under the picture are **off** by default, with **Key terms** (what the beat teaches) and
  **Full** as options; with the voice off they're always full.
- **Speed** goes up to 2×, and reps and practice-exam sessions offer **Rewatch at 2× first** for their
  lessons (that one viewing only).
- **Skip-ahead.** A learner who called the reveal and got the last check right on the first try can skip
  the rest of the scene to its check. **Replay the key moments** (on the finish screen) plays each
  concept's question and reveal, then the recap.
- **Video stats** (under the player) show, per scene, how many viewings reached it, pauses, rewinds,
  first-try guesses and checks, and recall of those checks' cards a day or more later; then the same by
  setting (music, captions, theme, speed, voice, a warmer ElevenLabs read), so those choices are made on
  what learners remember. Events are kept in `data/engram.db` (`engram/watch.py`); the debrief session
  shows the learner's self-explanations.

## How the videos are made

A video is one reply. Claude writes the whole thing as a **screenplay** (`engram/script.py`): each line of
narration with cue marks at the words where something happens, and under it the few actions they fire.
That takes about half the tokens the same storyboard took as JSON, and the voice, the picture and the
questions are written together. `engram/direct.py` holds the brief: one example carried from start to
finish, a real thing first and the symbols after it, plain spoken sentences, a guess before each answer,
and nothing on screen that isn't being explained.

The engine (`web/motion.js`, GSAP) draws on a canvas that is the ground of a 3D space
(`web/stage3d.js`, three.js). Seen from straight above it is an exact 2D diagram; tilted, things stand
on it, cast shadows, and can be lifted, cut open, or laid flat into their own diagram. A scene is set on a table,
in open space, in a field, in a city or on a dark stage. There are 109 modeled things (`web/props3d.js`),
and any other Lucide icon is sculpted from its drawing. `web/direction.js` does the camera work: it frames what's there, follows
what moves, and keeps labels upright and readable.

Before a video ships it's **checked**. `web/film.html` draws the moments where the picture rests in a
headless browser, and the checker measures them: text cut off, colliding, too small or too faint, a stretch
where nothing happens, an action that points at something that isn't there. Meanwhile a second model reads the narration alone, as a
student new to the topic, and marks where it got lost and any line that doesn't hold up ("sometimes three always
does it"). Only the lines with problems go back to be fixed, and only
the scenes that changed are drawn again. The report lands in `data/film/<lesson>/report.md`. Once no
repair will touch it again, the finished script gets one last read that asks only whether every line makes sense
(`engram/clarity.py`); so do the lesson's questions, hints and explanations.

Questions you answer by looking ("Which of these is a tree?") have **drawn choices** instead of worded ones
(`engram/pictures.py`, `web/ui/pics.js`): trees, graphs, arrays, curves, fields and surfaces. The words come with the answer.

On an 8 GB M2 with the default models, three 7 to 8 minute videos took 3 to 4.5 minutes each to write and check, with about 17,000
to 30,000 tokens of output. Rendering an MP4 took a little longer than the video runs.

```
./engram.sh lesson video <lesson-id> [--rounds 2] [--no-review]   # (re)make a lesson's video
./engram.sh lesson clarity [lesson-id ...]    # reread lessons and tests, and fix lines that don't make sense
./engram.sh lesson pictures [lesson-id ...]   # draw the choices of questions answered by looking
```

## Publishing to YouTube

A YouTube video's page has **Publish to YouTube**: it renders the video and its shorts (reusing renders
that are up to date), makes their thumbnails, and uploads each one through the YouTube Data API v3,
private, with a `publishAt` time. YouTube itself makes it public at that time, so engram doesn't have to be
running then. Each upload takes the next free slot on the **posting schedule** (Settings › YouTube): days
of the week and times, one set for videos and one for shorts. The default is videos on Sundays at 10:00 and
one short a day Monday to Saturday at noon. A video's shorts always go after the video, and each short's
description links to it. A short's page publishes just that short.

Setup: in Google Cloud, turn on the YouTube Data API v3, make an OAuth client of type **Desktop app**, paste
its ID and secret into Settings › YouTube, and press **Connect a YouTube channel**. Upcoming posts are listed
there and on each video's page. A post that hasn't uploaded yet can be removed, and deleting one that has
also deletes it on YouTube.

Each upload costs about 1,600 of the API's default 10,000 daily quota units, so a video with six shorts
won't all upload in one day. What's left waits on the queue (`data/youtube/queue.json`) and engram tries
again every half hour. The quota resets at midnight Pacific. A post whose slot passed while it waited moves
to the next free one. Google keeps uploads from an unaudited API project private, so to post publicly the
project must pass YouTube's API compliance audit. While the OAuth consent screen is in Testing, the sign-in
also expires after 7 days, so publish the app (it can stay unverified for your own use).

## Sharing lessons

Open **Export** on a lesson and choose **Engram** to download a JSON
file with the interactive video, guided exercises, and practice cards. On the receiving
installation, use **Import lessons or units** in the sidebar and select one or more lesson JSON
files. Imported videos use the receiving installation's narration settings.

Use **Export → Engram** on a unit page to share its ordered lessons, sessions, and linked exams in one Engram file. Import it with the same sidebar control.

### Exporting for YouTube

Choosing **Export → YouTube** on a lesson (or running `./engram.sh lesson export <lesson-id> [--voice voicestudio] [--gender male]`)
renders its video to a 1080p MP4 with the narration mixed in. Each quick check becomes a
pause-and-think card: the question and choices stay up for 10 seconds with a countdown, then the
answer is revealed and the narrator says why it's right and why each other choice isn't. Next to
the MP4 in `data/exports/<lesson>/` are captions (`.srt`, to upload with the video) and a
description with chapter timestamps. The voice is VoiceStudio while it's running, otherwise the
default narrator. Exporting needs ffmpeg (`brew install ffmpeg`).

On a unit page, **Export → YouTube** renders every lecture in order and offers one ZIP download with numbered MP4s, captions, and descriptions.

**YouTube video only** (the "What to make" menu on a note) makes just the video, skipping the guided
problems and practice. Its page is the video, playing exactly as it will publish (each quick
check counts down, then the answer is narrated), with **Render the video** under it, or **Download** once
it's rendered. Three rows below open when you need them: **Change it** (say what should change, in plain words, for the
whole video or one scene), **Files and YouTube** (the rendered file, captions, its voice, publishing) and **Shorts**.
**Cancel**, on anything being made here or in the sidebar, stops it right away, even while the model is writing;
the video and the render you had stay as they were. Publishing can't be cancelled once it has started.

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

### Study calendar

If the [secretary](https://github.com/cwnaze/claude-secretary) plugin is set up (`~/.claude-secretary.json`),
engram reads its calendar file. If your calendar is kept online instead (the secretary's `connector` backend,
or no secretary at all), paste its private iCal address in **Settings > Calendar** (`ENGRAM_CALENDAR_URL`). In Google
Calendar that's *Settings > your calendar > Integrate calendar > Secret address in iCal format*. It opens the whole
calendar to anyone who has it, so engram stores it like a key and saves only the events that link to a session.
It's read again every two minutes while engram is in use, but Google decides how fresh that address is, so a move can
take a while to arrive.

A study block whose description contains a session's deep link
(`http://127.0.0.1:8765/#/session/<plan>/<session>`) **is** that session: its time comes from the calendar,
so moving the block in your calendar moves the session in engram. Clicking the link in your calendar
app opens the session. engram never writes to the calendar; the skills book blocks through the secretary.

### CLI

```
./engram.sh status [--json]
./engram.sh plan create --file plan.json      # prints plan id + every session's deep link
./engram.sh plan generate <plan> [--jobs N]   # make the plan's lessons, ENGRAM_JOBS (3) at a time; re-runnable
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

## Models

Lessons are written by a model from the note's text. `ENGRAM_LLM` picks the backend; `auto` uses the
Anthropic API if a key is set, else Claude Code:

| Backend | Runs on | Setup |
|---|---|---|
| `api` | Anthropic API key | `ANTHROPIC_API_KEY` in `.env`; `claude-opus-5-5` with adaptive thinking |
| `cli` | your Claude subscription | Claude Code installed and logged in (`claude`); `ENGRAM_CLI_MODEL` to change the model |
| `codex` | your ChatGPT plan | OpenAI's Codex CLI installed and logged in (`codex login`) |
| `agy` | your Google AI plan (Gemini) | Google's Antigravity CLI installed and logged in (run `agy` once) |
| `openai` | any OpenAI-compatible server | `ENGRAM_OPENAI_URL`: a local model (llama.cpp `http://127.0.0.1:8080/v1`, LM Studio, Ollama), OpenRouter, or Gemini's API, plus `ENGRAM_OPENAI_KEY` if it needs one |

**List several to keep going past a usage limit**: `ENGRAM_LLM=cli,codex,agy` writes with Claude
Code until its limit hits, then carries on with Codex, then Antigravity, and goes back to each one
when its limit resets. A lesson only pauses when every backend is out.

**Route each kind of work to its own models.** Every call belongs to one of four groups, and each
group can have its own list (a group without one uses `ENGRAM_LLM`; repairs without one follow the video's):

| Group | Steps | Setting |
|---|---|---|
| video | outline, storyboard, visual review | `ENGRAM_LLM_VIDEO` |
| repair | small fixes to a storyboard the checker flagged | `ENGRAM_LLM_REPAIR` |
| writing | lesson text, worked problems, practice, unit exam | `ENGRAM_LLM_WRITING` |
| checks | grading, read-throughs, pronunciation, small fix-ups | `ENGRAM_LLM_CHECKS` |

For example, keep the storyboards on Claude and hand the rest to Gemini first:
`ENGRAM_LLM_VIDEO=cli,agy`, `ENGRAM_LLM_WRITING=agy,cli`, `ENGRAM_LLM_CHECKS=agy,cli`.
Repairs are many short patches, so they can go to Gemini first too (`ENGRAM_LLM_REPAIR=agy,cli`)
while the storyboard and the visual review (Antigravity can't see images) stay on Claude.
`data/usage.jsonl` records each call's step and model, so you can see where the usage goes.
Storyboard repairs are the biggest cost after the storyboard itself, and most come from the pacing
check: `ENGRAM_WORD_GAP` (default 22) is the most spoken words allowed without something new on screen (twice that in the beat right after a payoff, which holds the result still).
Raising it to 12 spends fewer repairs on pacing.

Each backend has a model per tier: the video outline (`plan`), the bulk of the writing (`bulk`), and
small checks (`light`). Set them with `ENGRAM_CODEX_MODEL`, `ENGRAM_CODEX_MODEL_BULK`,
`ENGRAM_CODEX_MODEL_LIGHT` (the same for `AGY` and `OPENAI`); blank uses the tool's own default.
Antigravity defaults to Gemini 4 Neon (`gemini-4-neon-high`, `-medium`) with Hydrogen for checks.

The video's visual review needs a model that sees images: Claude, Codex, or an `openai` model with
`ENGRAM_OPENAI_VISION=1`. Antigravity can't take images headless, so with only `agy` left the
review is skipped and the pixel checks still run.

The prompts were tuned on Claude. Other models get engram's JSON repair and one retry with the error
attached, but expect more retries, and check a lesson or two before generating a whole unit.
Each service's own terms apply to using it from engram: using a subscription CLI from another
program is allowed by some and limited by others, so read the one you use.

A lesson takes about 20–30 minutes to generate, most of it the storyboard → render → repair rounds
for the video. A plan makes `ENGRAM_JOBS` lessons at once (default 3). It's saved to `data/lessons/`, so you only generate it once.

## Voices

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
ElevenLabs follows the delivery only with **Follow the script's delivery** on (`ELEVENLABS_DIRECTED=true`),
since that records every line again.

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
| **ElevenLabs** | paid | an API key in Settings (Text to Speech, and Voices read for the voice menus). Each new line is listened back to on this computer and re-recorded if a word came out wrong (`ELEVENLABS_CHECK`); its videos play at 1× |
| **VoiceStudio** | free, open source (AGPL-3.0), runs locally as a separate app | Not included with engram: download and install [VoiceStudio](https://github.com/debpalash/VoiceStudio/releases) yourself (Mac, Windows and Linux builds), then start it. Engram is compatible with it and adds it to the voice menu, within about 30 seconds, whenever it's running (`VOICESTUDIO_URL`, default `http://127.0.0.1:3900`); while it's closed, it isn't listed. Word timings come from transcribing each take, so its WhisperX recognizer should be active (`voicestudio engines select --type asr whisperx`). The first line after launch waits while its models load |
| **Phonon** | free, open source (Apache-2.0), runs locally on Apple Silicon | `./scripts/get-phonon.sh` (about 200 MB). [Gradium's 31M-parameter model](https://huggingface.co/gradium/phonon-31m-en), the first free voice engram picks on a Mac: on an 8 GB M2 it makes a line in about a tenth of its length, in under 1 GB of memory. Ten voices; female Maeve (British) and male Sterling (American) by default (`PHONON_VOICE_FEMALE`, `PHONON_VOICE_MALE`) |
| **Qwen3-TTS** | free, open source (Apache-2.0), runs locally on Apple Silicon or an NVIDIA GPU | Mac: `./scripts/get-qwen.sh` (two 0.6B models, about 1 GB each, through [mlx-audio](https://github.com/Blaizzy/mlx-audio)). Windows: `scripts\get-qwen.ps1`; Linux: `./scripts/get-qwen.sh` (Qwen's own [qwen-tts](https://github.com/QwenLM/Qwen3-TTS) on PyTorch CUDA 12.8, two 0.6B models, about 2.4 GB each, ~2.6 GB of VRAM; start engram with `uv run --extra qwen python -m engram`). Speaks live, faster than real time once loaded on a GPU (an RTX 5070 Ti at ~0.9x a line's length with CUDA graphs); on an 8 GB M2 it needs about 5 GB of memory and can fall behind, so use Phonon there. The first line after picking it waits a few seconds for the model. On a GPU, `./engram.sh lesson narrate <lesson-id ...> [--plan P] --voice ryan` renders a lesson's narration ahead, 8 lines at a time (`QWEN_BATCH`), at ~0.16x real time. A menu of its preset speakers (Ryan and Aiden are its native English ones) and of **cloned voices**: put a 5-15 second clip in `data/voices/<name>.wav` and what it says in `data/voices/<name>.txt`, and it's listed under "Your voices". Built for one consistent narrator across a whole video: each preset speaker gets one reference clip (made the first time it's used, in `data/voices/.anchors/`), every line is cloned from it with a fixed seed, a take whose pitch drifts is redone, and every line's pace is pulled part of the way toward ~160 words a minute (pitch kept) |
| **Kokoro** | free, open source (Apache-2.0), runs locally | `./scripts/get-kokoro.sh` (about 350 MB). Female `af_heart`, male `am_fenrir` by default. Reports word timings, so motion lands on the spoken word |
| **macOS voice** | free, built in | nothing; uses `say` |
| **Browser voice** | free | nothing; uses the browser's speech engine |

On a Mac, Phonon is the best free option; elsewhere it's Kokoro, an 82M-parameter model that runs on the
CPU. If a voice fails mid-lesson, the player falls back to the browser voice.

## Configuration

Open **Settings** in the sidebar to set everything below in the app: voice providers and their keys (ElevenLabs can check a key and list your account's voices to pick from), model backends, per-step routing and generation limits. It saves to `.env` and applies most changes at once; the few marked *restart* take effect when engram restarts. A key set in the shell that starts engram wins over `.env` and shows as locked. `ENGRAM_ENV_FILE` points engram at a different settings file (a test run, or a second
profile), so the page writes there instead of `.env`. The page only answers requests from the computer engram runs on.

Or copy `.env.example` to `.env` and edit it. The main settings:

- `ENGRAM_VAULT`: vault path (defaults to the iCloud vault `Notes`)
- `ENGRAM_LLM`: `auto` | `api` | `cli` | `codex` | `agy` | `openai`, or several in order (see Models)
- `ENGRAM_TTS`: default voice provider
- `KOKORO_VOICE_FEMALE` / `KOKORO_VOICE_MALE` (and the same pair for `SAY_`, `ELEVENLABS_` and `VOICESTUDIO_`): which
  female and male voice each provider offers in the sidebar's narrator menu

The vault is read-only to engram: it never writes to your notes. Folders and groups turned off in vault setup
(saved to `data/vault.json`) are skipped.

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
  tts.py       ElevenLabs / VoiceStudio / Phonon / Qwen3-TTS / Kokoro / say, cached
  delivery.py  pace, pauses and mastering for the local voices
  narration.py VoiceStudio narration rendered ahead in the background, one lesson at a time
  srs.py       SM-2 scheduling (exam-aware), progress, sessions, exam attempts in SQLite
  plans.py     study plans, session resolution against the calendar, practice exam grading
  secretary.py read-only bridge to the study calendar (the secretary's file, or a private iCal address)
  video.py     storyboard → filmstrip → verify → repair for the motion-graphics videos
  server.py    FastAPI: JSON API + static frontend
web/
  motion.js    the motion engine: one canvas, camera, objects, word-anchored actions (GSAP)
  video.js     the phase 1 player (voice + timeline in sync, checks, seeking)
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
```
