# Models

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
check: `ENGRAM_WORD_GAP` (default 22) is the most spoken words allowed without something new on screen (twice that in the beat right after a payoff, which holds the result still). Raising it spends fewer repairs on pacing.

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

A plan makes `ENGRAM_JOBS` lessons at once (default 3). Each is saved to `data/lessons/`, so you only generate it once. [Videos](videos.md) has measured times.

---

[Back to the README](../README.md)
