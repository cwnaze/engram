"""The settings page: every option engram reads from the environment, described for the app to edit.

Values are saved to .env at the repo root (comments and order kept) and applied at once through
config.reload(). A key set in the shell that started engram wins over .env, so the page shows it
locked. Options marked restart are read at import (paths, host, port, model tuning) and take effect
the next time engram starts.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from . import config

TTS = ["auto", "elevenlabs", "voicestudio", "phonon", "qwen", "kokoro", "say", "browser"]
BACKEND_HELP = "Add a fallback to keep going when the first one hits its usage limit."


def _f(key, label, kind="text", default="", help="", options=None, restart=False, placeholder="", builtin=""):
    """builtin: what engram does when the field is left alone, for an override that's off until
    switched on (the generation limits)."""
    return {"key": key, "label": label, "kind": kind, "default": default, "help": help,
            "options": options, "restart": restart, "placeholder": placeholder, "builtin": builtin}


SECTIONS = [
    {"id": "voice", "title": "Narration voice", "intro": "Which text-to-speech service reads the lessons. "
     "On auto, engram uses the first one that's set up, in this order: ElevenLabs, VoiceStudio, Phonon, Qwen, Kokoro, macOS, the browser.",
     "fields": [_f("ENGRAM_TTS", "Default voice provider", "select", "auto", options=TTS,
                   help="The voice a new browser starts with. Each browser remembers the one picked in the sidebar.")]},
    {"id": "elevenlabs", "title": "ElevenLabs", "link": "https://elevenlabs.io/app/settings/api-keys",
     "intro": "Paid, the most natural voices, fast. Create an API key with Text to Speech and Voices (read) access.",
     "fields": [
         _f("ELEVENLABS_API_KEY", "API key", "secret", placeholder="sk_…"),
         _f("ELEVENLABS_MODEL", "Model", "select", "eleven_v4",
            options=["eleven_v4", "eleven_multilingual_v2", "eleven_v3", "eleven_turbo_v2_5", "eleven_flash_v2_5"],
            help="v4: the newest and most natural, and it's best with a professional voice clone. Multilingual v2: the older one, "
                 "at the same price (1 credit per character). Turbo and Flash: faster and half the credits, a little flatter. "
                 "Changing this records lines again, which uses credits."),
         _f("ELEVENLABS_VOICE_FEMALE", "Female voice", "elevenlabs-voice", "EXAVITQu4vr4xnSDxMaL", help="Default: Sarah. ElevenLabs retires its Default voices on December 31, 2026, so pick one you've added from its Voice Library."),
         _f("ELEVENLABS_VOICE_MALE", "Male voice", "elevenlabs-voice", "JBFqnCBsd6RMkjVDRZzb", help="Default: George, which retires with them. For teaching, look for a professional clone described as e-learning or narration."),
         _f("ELEVENLABS_STABILITY", "Stability", "number", "", builtin="0.5 on v4, 0.7 on Multilingual v2",
            help="Higher is steadier and flatter; lower reads with more expression and varies more (0 to 1)."),
         _f("ELEVENLABS_STYLE", "Style", "number", "0", builtin="0", help="Added style, which also swings the pitch (0 to 1). v4 has no style setting."),
         _f("ELEVENLABS_SIMILARITY", "Similarity", "number", "", builtin="0.75 on v4, 0.8 on Multilingual v2", help="How closely it keeps to the voice; higher can sound less natural (0 to 1)."),
         _f("ENGRAM_WARM_VOICE", "Warmer read (experiment)", "bool", "false",
            help="Not used by v4. A little more expression (stability 0.55, style 0.2) for a warmer, more positive narrator. Lines are recorded again in the new read, which uses credits. Video stats compare viewings with it on and off."),
         _f("ELEVENLABS_DIRECTED", "Follow the script's delivery", "bool", "false",
            help="Not used by v4, which takes it from the words. Reads a hook, a question or a reveal differently, and a little slower throughout. Replaces the warmer read. Lines are recorded again, which uses credits."),
         _f("ELEVENLABS_CHECK", "Re-record lines that sound wrong", "bool", "false",
            help="Transcribes each new line on this computer and records it again (up to twice) if a word seems wrong. Off by default: it mishears about one line in five, and each of those costs three recordings. Use the player's Misread button instead."),
     ]},
    {"id": "voicestudio", "title": "VoiceStudio", "link": "https://github.com/debpalash/VoiceStudio",
     "intro": "Free, runs locally as a separate app. Slow on a small machine.",
     "fields": [
         _f("VOICESTUDIO_URL", "Server address", default="http://127.0.0.1:3900"),
         _f("VOICESTUDIO_API_KEY", "API key", "secret", help="Only if your VoiceStudio asks for one."),
         _f("VOICESTUDIO_MODEL", "Engine", default="tts-1", help="tts-1 is VoiceStudio's active engine; or name one (omnivoice, voxcpm2, …)."),
         _f("VOICESTUDIO_VOICE_FEMALE", "Female voice", default="default"),
         _f("VOICESTUDIO_VOICE_MALE", "Male voice", default="default"),
     ]},
    {"id": "local", "title": "Local voices", "intro": "Free voices that run on this computer.",
     "fields": [
         _f("PHONON_VOICE_FEMALE", "Phonon female voice", "select", "maeve", options=["maeve", "imogen", "marlowe", "delia"]),
         _f("PHONON_VOICE_MALE", "Phonon male voice", "select", "sterling", options=["sterling", "russell", "easton", "miles", "hugh", "spencer"]),
         _f("QWEN_VOICE_FEMALE", "Qwen female voice", default="serena", help="A Qwen3-TTS speaker, or clone:<name> for data/voices/<name>.wav."),
         _f("QWEN_VOICE_MALE", "Qwen male voice", default="ryan"),
         _f("QWEN_TEMPERATURE", "Qwen temperature", "number", "0.5", restart=True),
         _f("KOKORO_VOICE_FEMALE", "Kokoro female voice", default="af_heart"),
         _f("KOKORO_VOICE_MALE", "Kokoro male voice", default="am_fenrir"),
         _f("SAY_VOICE_FEMALE", "macOS female voice", default="Samantha", help="Any name from `say -v ?`."),
         _f("SAY_VOICE_MALE", "macOS male voice", default="Eddy (English (US))"),
     ]},
    {"id": "llm", "title": "AI models", "intro": "What writes the lessons and videos. "
     "On auto, engram uses the Claude API when it has a key, otherwise Claude Code on your subscription.",
     "fields": [
         _f("ENGRAM_LLM", "Backend", "backend", "auto", help=BACKEND_HELP),
         _f("ANTHROPIC_API_KEY", "Claude API key", "secret", placeholder="sk-ant-…",
            help="Billed per token. With a key and the backend on auto, engram uses the API instead of your Claude Code subscription."),
         _f("ENGRAM_MODEL", "Claude API model", default="claude-opus-5-5"),
         _f("ENGRAM_CLI_MODEL", "Claude Code model", default="claude-opus-5-5"),
         _f("ENGRAM_MODEL_VIDEO", "Video model", placeholder="Same as the bulk model", help="A stronger Claude for a video's script and its visual review."),
         _f("ENGRAM_MODEL_BULK", "Bulk model", default="claude-sonnet-5-6", help="Storyboards, repairs, practice questions."),
         _f("ENGRAM_MODEL_LIGHT", "Light model", default="claude-haiku-5-5", help="Pronunciation, read-throughs, grading."),
         _f("ENGRAM_EFFORT", "Effort", "select", "medium", options=["low", "medium", "high", "max"]),
     ]},
    {"id": "routes", "title": "Backend per step", "intro": "Send each kind of work to its own backend. Only backends set up on this computer are listed; each step uses the main one unless you pick another (repairs follow the video's).",
     "fields": [
         _f("ENGRAM_LLM_VIDEO", "Video outlines and storyboards", "backend", placeholder="Same as Backend"),
         _f("ENGRAM_LLM_REPAIR", "Storyboard repairs", "backend", placeholder="Same as video"),
         _f("ENGRAM_LLM_WRITING", "Lesson text and practice", "backend", placeholder="Same as Backend"),
         _f("ENGRAM_LLM_CHECKS", "Small checks and grading", "backend", placeholder="Same as Backend"),
     ]},
    {"id": "openai", "title": "OpenAI-compatible server", "intro": "A local llama.cpp, LM Studio or Ollama, OpenRouter, or Gemini's API. Use it as the openai backend.",
     "fields": [
         _f("ENGRAM_OPENAI_URL", "Base URL", placeholder="http://127.0.0.1:1234/v1"),
         _f("ENGRAM_OPENAI_KEY", "API key", "secret"),
         _f("ENGRAM_OPENAI_MODEL", "Model"),
         _f("ENGRAM_OPENAI_MODEL_BULK", "Bulk model", placeholder="same as Model"),
         _f("ENGRAM_OPENAI_MODEL_LIGHT", "Light model", placeholder="same as Model"),
         _f("ENGRAM_OPENAI_VISION", "The model can see images", "bool", "false", help="Lets it do the video's visual review."),
     ]},
    {"id": "other-models", "title": "Codex and Antigravity", "intro": "Models for the codex and agy backends. Empty uses the tool's default.",
     "fields": [
         _f("ENGRAM_CODEX_MODEL", "Codex model"),
         _f("ENGRAM_CODEX_MODEL_BULK", "Codex bulk model", placeholder="same as Codex model"),
         _f("ENGRAM_CODEX_MODEL_LIGHT", "Codex light model", placeholder="same as Codex model"),
         _f("ENGRAM_AGY_MODEL", "Antigravity model", default="gemini-4-neon-high"),
         _f("ENGRAM_AGY_MODEL_BULK", "Antigravity bulk model", default="gemini-4-neon-medium"),
         _f("ENGRAM_AGY_MODEL_LIGHT", "Antigravity light model", default="gemini-4-hydrogen-medium"),
     ]},
    {"id": "generation", "title": "Generation", "intro": "engram's own values are the ones lessons have been made with. Switch one on only to override it.",
     "fields": [
        _f("ENGRAM_JOBS", "Lessons made at once", "int", "3", builtin="3 at a time"),
        _f("ENGRAM_VIDEO_BUDGET", "Video budget (dollars)", "number", "1.0", builtin="$1.00 per video",
           help="API-equivalent spend per video before optional review and repair are skipped."),
        _f("ENGRAM_WORD_GAP", "Word gap", "int", "22", builtin="22 words",
           help="Most spoken words without something new on screen. Higher means fewer repairs."),
        _f("ENGRAM_VIDEO_SPEED", "Video speed", "number", "1.07", restart=True, builtin="1.07×",
           help="How fast videos play with the free voices."),
        _f("ENGRAM_ELEVENLABS_SPEED", "Video speed with ElevenLabs", "number", "1.0", restart=True, builtin="1×",
           help="ElevenLabs already reads at a natural pace."),
    ]},
    {"id": "youtube", "title": "YouTube", "link": "https://console.cloud.google.com/apis/credentials",
     "intro": "Publishing straight to your channel through the YouTube Data API. In Google Cloud, turn on the YouTube Data API v3, "
              "create an OAuth client of type Desktop app, and paste its ID and secret here; then connect your channel below.",
     "fields": [
         _f("YOUTUBE_CLIENT_ID", "OAuth client ID", placeholder="…apps.googleusercontent.com"),
         _f("YOUTUBE_CLIENT_SECRET", "OAuth client secret", "secret", placeholder="GOCSPX-…"),
     ]},
    {"id": "calendar", "title": "Study calendar", "link": "https://calendar.google.com/calendar/u/0/r/settings",
     "intro": "Lets engram see when your study blocks are, so moving a block in your calendar moves its session here. "
              "In Google Calendar's settings, pick the calendar, find Integrate calendar, and copy the Secret address in iCal format.",
     "fields": [
         _f("ENGRAM_CALENDAR_URL", "Secret iCal address", "secret", placeholder="https://calendar.google.com/…/basic.ics",
            help="Treat it like a password: anyone who has it can read the calendar. engram only reads, and keeps only the blocks that link to a session. A move can take a while to show here, because Google updates this address on its own schedule."),
     ]},
    {"id": "server", "title": "Server and files", "intro": "These take effect when engram restarts.", "fields": [
        _f("ENGRAM_HOST", "Host", default="127.0.0.1", restart=True, help="127.0.0.1 keeps engram on this computer only."),
        _f("ENGRAM_PORT", "Port", "int", "8765", restart=True),
        _f("ENGRAM_DATA", "Data folder", default=str(config.ROOT / "data"), restart=True),
        _f("KOKORO_DIR", "Kokoro model folder", restart=True, placeholder="data/models"),
        _f("ENGRAM_FFMPEG", "ffmpeg path", restart=True, placeholder="found on PATH"),
    ]},
]
FIELDS = {f["key"]: f for s in SECTIONS for f in s["fields"]}


def _mask(value: str) -> str:
    return f"…{value[-4:]}" if len(value) > 8 else "set"


def describe() -> dict:
    """Every section and field with its current value; secrets only say whether they're set."""
    from . import llm, secretary, tts

    saved = config.read_dotenv()
    sections = []
    for s in SECTIONS:
        fields = []
        for f in s["fields"]:
            k = f["key"]
            locked = k in config.SHELL_KEYS
            value = os.environ.get(k, "") if locked else saved.get(k, "")
            item = {**f, "source": "shell" if locked else "file" if k in saved else "default"}
            if f["kind"] == "secret":
                item.update(value="", set=bool(value), hint=_mask(value) if value else "")
            else:
                item["value"] = value
            fields.append(item)
        sections.append({**s, "fields": fields})
    return {
        "sections": sections,
        "env_file": str(config.ENV_FILE),
        "calendar": secretary.overview(),
        "available": {"tts": tts.available(), "tts_default": tts.default_provider(),
                      "llm": {b: llm.available(b) for b in llm.BACKENDS}, "llm_now": llm.backend_name()},
    }


def _check(f: dict, value: str) -> str:
    if "\n" in value or "\r" in value:
        raise ValueError(f"{f['label']}: one line only")
    v = value.strip()
    if not v:
        return v
    if f["kind"] == "int":
        if not re.fullmatch(r"\d+", v):
            raise ValueError(f"{f['label']}: a whole number")
    elif f["kind"] == "number":
        try:
            float(v)
        except ValueError:
            raise ValueError(f"{f['label']}: a number") from None
    elif f["kind"] == "bool":
        v = "true" if v.lower() in ("1", "true", "yes", "on") else "false"
    elif f["kind"] == "select" and v not in f["options"]:
        raise ValueError(f"{f['label']}: one of {', '.join(f['options'])}")
    if f["key"] in ("ENGRAM_LLM", "ENGRAM_LLM_VIDEO", "ENGRAM_LLM_REPAIR", "ENGRAM_LLM_WRITING", "ENGRAM_LLM_CHECKS"):
        from .llm import BACKENDS

        names = [n.strip().lower() for n in v.split(",") if n.strip()]
        bad = [n for n in names if n not in (*BACKENDS, "auto")]
        if bad:
            raise ValueError(f"{f['label']}: unknown backend {bad[0]!r}; use auto or {', '.join(BACKENDS)}")
        v = ",".join(names)
    return v


def save(changes: dict[str, str | None]) -> dict:
    """Write the changed keys to .env ("" or None removes one, so its default applies) and reload."""
    clean: dict[str, str] = {}
    for k, value in changes.items():
        f = FIELDS.get(k)
        if f is None:
            raise ValueError(f"{k} isn't a setting")
        if k in config.SHELL_KEYS:
            raise ValueError(f"{f['label']} is set in the shell that started engram, so it can't be changed here")
        clean[k] = _check(f, value or "")
    if url := clean.get("ENGRAM_CALENDAR_URL"):  # opened once before it's saved, so a wrong one is refused here
        from . import secretary

        url = clean["ENGRAM_CALENDAR_URL"] = secretary.clean_url(url)
        secretary.read_online(url)

    lines = config.ENV_FILE.read_text(encoding="utf-8").splitlines() if config.ENV_FILE.exists() else []
    out, done = [], set()
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in clean:
            if key not in done and clean[key]:
                out.append(f"{key}={clean[key]}")
            done.add(key)
            continue
        out.append(line)
    out += [f"{k}={v}" for k, v in clean.items() if k not in done and v]
    tmp = config.ENV_FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)  # it holds API keys
    tmp.replace(config.ENV_FILE)
    config.reload()
    return {"restart": [FIELDS[k]["label"] for k in clean if FIELDS[k]["restart"]]}


def elevenlabs_voices(key: str = "") -> list[dict]:
    """The voices on an ElevenLabs account (a key just typed, else the saved one); doubles as a key check."""
    key = key.strip() or config.settings.elevenlabs_key
    if not key:
        raise ValueError("Add an ElevenLabs API key first")
    req = urllib.request.Request("https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode(errors="replace")
        if e.code == 401 and "missing_permissions" in detail:
            raise ValueError("The key works, but it can't list voices: give it Voices (read) access in ElevenLabs") from e
        raise ValueError("ElevenLabs didn't accept that key" if e.code == 401 else f"ElevenLabs error {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise ValueError(f"Couldn't reach ElevenLabs: {e.reason}") from e
    voices = [{"id": v["voice_id"], "name": v.get("name") or v["voice_id"], "category": v.get("category") or "",
               "labels": v.get("labels") or {}, "preview": v.get("preview_url") or ""} for v in data.get("voices") or []]
    return sorted(voices, key=lambda v: (v["category"] == "premade", v["name"].lower()))
