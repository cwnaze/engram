# Configuration

Open **Settings** in the sidebar to set everything below in the app: voice providers and their keys (ElevenLabs can check a key and list your account's voices to pick from), model backends, per-step routing and generation limits. It saves to `.env` and applies most changes at once; the few marked *restart* take effect when engram restarts. A key set in the shell that starts engram wins over `.env` and shows as locked. `ENGRAM_ENV_FILE` points engram at a different settings file (a test run, or a second
profile), so the page writes there instead of `.env`. The page only answers requests from the computer engram runs on.

Or copy `.env.example` to `.env` and edit it. The main settings:

- `ENGRAM_VAULT`: vault path (defaults to the iCloud vault `Notes`)
- `ENGRAM_LLM`: `auto` | `api` | `cli` | `codex` | `agy` | `openai`, or several in order (see [Models](models.md))
- `ENGRAM_TTS`: default voice provider
- `KOKORO_VOICE_FEMALE` / `KOKORO_VOICE_MALE` (and the same pair for `SAY_`, `ELEVENLABS_` and `VOICESTUDIO_`): which
  female and male voice each provider offers in the sidebar's narrator menu

engram never edits your existing notes. The one thing it adds to the vault is a course you make with
**Learn something new**, after you approve its outline. Folders and groups turned off in vault setup
(saved to `data/vault.json`) are skipped.

---

[Back to the README](../README.md)
