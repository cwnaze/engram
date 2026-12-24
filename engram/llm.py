"""The model behind every lesson, storyboard and check. Backends:

`api` uses the Anthropic SDK and needs an API key (or an `ant auth login` profile).
`cli` shells out to `claude -p`, so it runs on whatever Claude subscription Claude Code is logged
into, with no API key. `auto` picks api when credentials are present, cli otherwise.
`codex` runs OpenAI's Codex CLI (`codex exec`) on the ChatGPT plan it's logged into.
`agy` runs Google's Antigravity CLI (`agy -p`) on the Google AI plan it's logged into.
`openai` calls any OpenAI-compatible server: a local model (llama.cpp, LM Studio, Ollama),
OpenRouter, or Gemini's API, at ENGRAM_OPENAI_URL.

ENGRAM_LLM can list several in order ("cli,codex,agy"): when one hits its usage limit, it rests
until its reset and the next one carries on, so a lesson only pauses when every one is out.
Each backend has its own model per tier (config.py). The prompts were written against Claude; the
JSON repair below and _ask_json's retry absorb most of what other models get wrong.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from .config import settings


class LLMError(RuntimeError):
    pass


def model_for(tier: str | None) -> str | None:
    """The model for a tier: "bulk" and "light" have their own; "plan" (and None) is the default."""
    return {"bulk": settings.model_bulk, "light": settings.model_light}.get(tier or "") or None


# What each call cost, so a video's spend is a number, not a guess: one JSON line per call in
# data/usage.jsonl, tagged with what it was for (set by the job running it).
USAGE = settings.data / "usage.jsonl"
_tag = threading.local()


@contextmanager
def usage_tag(tag: str):
    prev = getattr(_tag, "v", "")
    _tag.v = tag
    try:
        yield
    finally:
        _tag.v = prev


def current_tag() -> str:
    return getattr(_tag, "v", "")


class Stopped(BaseException):
    """Someone stopped this generation (Cancel on a job, or a unit's Stop button). Not an Exception, so a step
    that shrugs off its own failures ("one bad short never costs the others") doesn't shrug this off."""


# The stop flag of the work running on this thread (set by the job or the plan running it): checked by the
# stage log, by the usage-limit wait, and while a model is writing, whose process is ended at once.
_stop = threading.local()


def stop_with(event: threading.Event | None) -> None:
    _stop.event = event


def check_stop() -> None:
    event = getattr(_stop, "event", None)
    if event is not None and event.is_set():
        raise Stopped("stopped")


def carry(fn):
    """`fn` for another thread, with this one's usage tag and stop flag (both are kept per thread)."""
    tag, event = current_tag(), getattr(_stop, "event", None)

    def run(*a, **k):
        before = getattr(_stop, "event", None)
        stop_with(event)
        try:
            with usage_tag(tag):
                check_stop()
                return fn(*a, **k)
        finally:
            stop_with(before)
    return run


_spent: dict[str, float] = {}  # tag -> API-equivalent dollars so far this run


def spent(tag: str | None = None) -> float:
    """What calls under a tag (default: the current one) have cost so far."""
    return _spent.get(getattr(_tag, "v", "") if tag is None else tag, 0.0)


def reset_spent(tag: str) -> None:
    _spent.pop(tag, None)


def _log_usage(model: str, usage: dict, cost) -> None:
    t = getattr(_tag, "v", "")
    _spent[t] = _spent.get(t, 0.0) + (cost or 0)
    try:
        rec = {"at": datetime.now().isoformat(timespec="seconds"), "tag": getattr(_tag, "v", ""),
               "step": getattr(_tag, "step", "") or "", "model": model,
               "in": usage.get("input_tokens", 0), "cache_read": usage.get("cache_read_input_tokens", 0),
               "cache_write": usage.get("cache_creation_input_tokens", 0), "out": usage.get("output_tokens", 0),
               "cost": cost}
        USAGE.parent.mkdir(parents=True, exist_ok=True)
        with USAGE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


class LimitError(LLMError):
    """The Claude subscription hit its usage limit. `reset` is when it lifts (None if the
    message didn't say); work saved so far should be kept and resumed then."""

    def __init__(self, message: str, reset: datetime | None = None):
        super().__init__(message)
        self.reset = reset


LIMIT = re.compile(r"(usage|session|weekly|5-hour|rate)[ -]limit|limit reached|hit your( \w+)? limit|out of (extra )?usage"
                   r"|quota (exceeded|exhausted|reached)|exceeded your( current)? quota|resource[_ ]exhausted"
                   r"|insufficient (credits|quota)", re.I)


def limit_reset(text: str, now: datetime | None = None) -> datetime | None:
    """When a limit message says the limit lifts: "…|1732482000" or "resets 6pm" / "resets 6:30 PM"
    / "resets Nov 25, 6pm" (local time; a clock time already past means tomorrow)."""
    now = now or datetime.now().astimezone()
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return datetime.fromtimestamp(int(m.group(1))).astimezone()
    # "try again in 2 hours 5 minutes" / "resets in 3 days" (Codex and Gemini word it this way)
    m = re.search(r"(?:try again|resets?|available again)\s+in\s+((?:\d+\s*(?:days?|d|hours?|hrs?|h|minutes?|mins?|m)\b[\s,and]*)+)", text, re.I)
    if m:
        span = timedelta()
        for n, unit in re.findall(r"(\d+)\s*([dhm])", m.group(1).lower()):
            span += {"d": timedelta(days=int(n)), "h": timedelta(hours=int(n)), "m": timedelta(minutes=int(n))}[unit]
        if span:
            return now + span
    m = re.search(r"(?:resets?|try again)\s+(?:at\s+)?(?:([A-Z][a-z]{2})\s+(\d{1,2}),?\s+(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)", text, re.I)
    if not m:
        return None
    hour = int(m.group(3)) % 12 + (12 if m.group(5).lower() == "pm" else 0)
    at = now.replace(hour=hour, minute=int(m.group(4) or 0), second=0, microsecond=0)
    if m.group(1):
        try:
            month = datetime.strptime(m.group(1), "%b").month
        except ValueError:
            month = now.month
        at = at.replace(month=month, day=int(m.group(2)))
        if at < now - timedelta(days=1):
            at = at.replace(year=at.year + 1)
    elif at <= now:
        at += timedelta(days=1)
    return at


def _check_limit(text: str, who: str = "Claude") -> None:
    if text and LIMIT.search(text):
        raise LimitError(f"{who} usage limit reached: {text.strip()[:200]}", limit_reset(text))


def _run_awake(cmd: list[str], stdin: str, timeout: int, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run a command with the Mac kept awake until it exits (`caffeinate -w` follows its pid), so
    a long Claude call isn't cut off by idle sleep. The screen can still turn off."""
    # long storyboard batches need room: let Claude Code write up to 64k tokens in one reply
    env = {**os.environ, "CLAUDE_CODE_MAX_OUTPUT_TOKENS": os.environ.get("CLAUDE_CODE_MAX_OUTPUT_TOKENS", "64000")}
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", cwd=cwd or settings.data, env=env)
    awake = None
    if shutil.which("caffeinate"):
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        until, sent = time.monotonic() + timeout, stdin
        while True:
            try:
                out, err = proc.communicate(sent, timeout=min(0.5, max(0.01, until - time.monotonic())))
                break
            except subprocess.TimeoutExpired:
                sent = None  # it has it all already
                check_stop()
                if time.monotonic() >= until:
                    raise subprocess.TimeoutExpired(cmd, timeout) from None
    except (subprocess.TimeoutExpired, Stopped):
        proc.kill()
        proc.communicate()
        raise
    finally:
        if awake:
            awake.terminate()
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _has_api_credentials() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    return (Path.home() / ".config/anthropic").is_dir()


BACKENDS = ("api", "cli", "codex", "agy", "openai")


def _agy_path() -> str | None:
    return shutil.which("agy") or next((str(p) for p in [Path(os.environ.get("LOCALAPPDATA", "")) / "agy/bin/agy.exe"]
                                        if os.environ.get("LOCALAPPDATA") and p.is_file()), None)


def available(name: str) -> bool:
    """Whether a backend can run here at all (installed, or configured)."""
    if name == "api":
        return _has_api_credentials()
    if name == "cli":
        return bool(shutil.which("claude"))
    if name == "codex":
        return bool(shutil.which("codex"))
    if name == "agy":
        return bool(_agy_path())
    if name == "openai":
        return bool(settings.openai_url)
    return False


# Every call names its step; steps fall in groups, and each group can have its own backend list
# (ENGRAM_LLM_VIDEO / _REPAIR / _WRITING / _CHECKS), so the hard work stays on the strongest model and
# the rest goes wherever there's quota. A group without its own list uses its parent's (repairs follow
# the video's), then ENGRAM_LLM.
STEP_GROUP = {
    # the video: long structured JSON that has to fit the engine exactly
    "outline": "video", "storyboard": "video", "script": "video", "review": "video",
    # small patches to a storyboard the checker flagged: many calls, each a short fix
    "repair": "repair",
    # the lesson's text, worked problems and practice
    "lesson": "writing", "practice": "writing", "choreo": "writing", "clarity": "writing", "exam": "writing",
    # a course from official sources (learn.py)
    "research": "writing", "course": "writing", "note": "writing",
    # small checks and fix-ups
    "checks": "checks", "grade": "checks", "audit": "checks", "say": "checks", "latexify": "checks",
    "profile": "checks", "chat": "checks", "reveal": "checks", "youtube": "checks", "pictures": "checks",
}
GROUP_PARENT = {"repair": "video"}


def chain(step: str | None = None) -> list[str]:
    """The backends to use for a step, in order. "auto" keeps the original rule: api with
    credentials, else cli."""
    group = STEP_GROUP.get(step or "", "")
    raw = (settings.routes.get(group) or settings.routes.get(GROUP_PARENT.get(group, "")) or settings.llm or "auto").strip().lower()
    if raw == "auto":
        return ["api"] if _has_api_credentials() else (["cli"] if shutil.which("claude") else [])
    names = [n.strip() for n in raw.split(",") if n.strip()]
    for n in names:
        if n not in BACKENDS:
            raise LLMError(f"ENGRAM_LLM names an unknown backend {n!r}; use {', '.join(BACKENDS)}")
    return [n for n in names if available(n)]


# backend -> when its usage limit lifts. A resting backend is skipped until then.
_resting: dict[str, datetime] = {}
_rest_lock = threading.Lock()


def backend_name(step: str | None = None) -> str:
    """The backend the next call (for a step) goes to: the first in its chain that isn't resting."""
    names = chain(step)
    if not names:
        return "none"
    now = datetime.now().astimezone()
    with _rest_lock:
        return next((n for n in names if _resting.get(n, now) <= now), names[0])


def _model(backend: str, tier: str | None, step: str | None = None) -> str | None:
    t = tier if tier in ("bulk", "light") else "plan"
    if backend in ("api", "cli"):
        # the video's own steps (not its repairs) can run on a stronger Claude: ENGRAM_MODEL_VIDEO
        if settings.model_video and STEP_GROUP.get(step or "") == "video":
            return settings.model_video
        return model_for(tier)
    table = {"codex": settings.codex_models, "agy": settings.agy_models, "openai": settings.openai_models}[backend]
    return table.get(t) or None


def model_label() -> str:
    """What the next call runs on, for the status line."""
    b = backend_name()
    if b == "api":
        return settings.model
    if b == "cli":
        return settings.cli_model or "claude code default"
    if b == "none":
        return ""
    return f"{b}: {_model(b, None) or 'its default'}"


def _run_chain(call, names: list[str] | None = None):
    """call(backend) on the first backend that isn't resting; on a usage limit, rest it until its
    reset and go on to the next. Raises LimitError (earliest reset) once every one is resting."""
    names = chain() if names is None else names
    if not names:
        raise LLMError("No model backend: install Claude Code (`claude`), Codex (`codex`) or Antigravity (`agy`), "
                       "set ANTHROPIC_API_KEY, or point ENGRAM_OPENAI_URL at a model server.")
    resets, last = [], None
    for name in names:
        now = datetime.now().astimezone()
        with _rest_lock:
            until = _resting.get(name)
        if until and until > now:
            resets.append(until)
            continue
        try:
            return call(name)
        except LimitError as e:
            until = e.reset or now + timedelta(minutes=30)
            with _rest_lock:
                _resting[name] = until
            resets.append(until)
            last = e
            if name != names[-1]:
                import sys

                print(f"[engram] {name} hit its usage limit (until {until.strftime('%I:%M %p').lstrip('0')}); "
                      "carrying on with the next model", file=sys.stderr, flush=True)
    soonest = min(resets) if resets else None
    raise LimitError(str(last) if last and len(names) == 1 else
                     f"every model backend ({', '.join(names)}) is at its usage limit", soonest)


@contextmanager
def _at_step(step: str | None):
    prev = getattr(_tag, "step", "")
    _tag.step = step or ""
    try:
        yield
    finally:
        _tag.step = prev


def complete(system: str, prompt: str, *, effort: str | None = None, max_tokens: int = 64000, tier: str | None = None,
             step: str | None = None) -> str:
    def call(backend: str) -> str:
        model = _model(backend, tier, step)
        if backend == "api":
            return _complete_api(system, prompt, effort or settings.effort, max_tokens, model)
        if backend == "cli":
            return _complete_cli(system, prompt, effort, model)
        if backend == "codex":
            return _complete_codex(system, prompt, effort or settings.effort, model)
        if backend == "agy":
            return _complete_agy(system, prompt, model)
        return _complete_openai(system, prompt, model)

    check_stop()
    with _at_step(step):
        return _run_chain(call, chain(step))


def _complete_api(system: str, prompt: str, effort: str, max_tokens: int, model: str | None = None) -> str:
    import anthropic

    client = anthropic.Anthropic()
    try:
        # Server-side fallback lets a refused request retry on another model instead of failing.
        with client.beta.messages.stream(
            model=model or settings.model,
            max_tokens=max_tokens,
            system=system,
            thinking={"type": "adaptive"},
            output_config={"effort": effort},
            messages=[{"role": "user", "content": prompt}],
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            message = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise LLMError(f"Anthropic API rejected the credentials: {e}") from e
    except anthropic.RateLimitError as e:
        raise LLMError("Rate limited by the Anthropic API; try again in a minute.") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"Anthropic API error {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError(f"Could not reach the Anthropic API: {e}") from e

    if message.stop_reason == "refusal":
        raise LLMError("Claude declined to generate this lesson.")
    _log_usage(model or settings.model, getattr(message.usage, "model_dump", lambda: {})(), None)
    text = "".join(b.text for b in message.content if b.type == "text")
    if message.stop_reason == "max_tokens":
        raise LLMError("The lesson ran past the output limit; try a smaller section of the note.")
    return text


# A bare call: no tools, no MCP servers, no user/project settings or CLAUDE.md. Without these a
# plain `claude -p` carries ~18k tokens of tool definitions, connectors and memory on every call
# (measured: $0.084 vs $0.0016 for a one-word reply). `--bare` would also do it but skips OAuth,
# so it can't run on a subscription.
LEAN = ["--strict-mcp-config", "--setting-sources", ""]


def _cli_cmd(system: str, effort: str | None, tools: str = "", model: str | None = None) -> list[str]:
    cmd = ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--system-prompt", system,
           "--tools", tools, *LEAN]
    if effort:
        cmd += ["--effort", effort]
    if model or settings.cli_model:
        cmd += ["--model", model or settings.cli_model]
    return cmd


def _cli_usage(out: dict, model: str | None) -> None:
    _log_usage(model or settings.cli_model or "default", out.get("usage") or {}, out.get("total_cost_usd"))


def _complete_cli(system: str, prompt: str, effort: str | None = None, model: str | None = None) -> str:
    cmd = _cli_cmd(system, effort or settings.effort, model=model)
    try:
        proc = _run_awake(cmd, prompt, timeout=900)
    except subprocess.TimeoutExpired as e:
        raise LLMError("Claude Code took longer than 15 minutes.") from e
    if proc.returncode != 0:
        _check_limit(proc.stdout + proc.stderr)
        raise LLMError(f"claude -p failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout
    _cli_usage(out, model)
    if out.get("is_error"):
        _check_limit(str(out.get("result", "")))
        raise LLMError(f"Claude Code error: {out.get('result', '')[:500]}")
    return out.get("result", "")


# ---------------------------------------------------------------- web search

def research(system: str, prompt: str, blocked: list[str] | None = None) -> str:
    """A reply from a model that can search the web (and nothing else). Claude does it, through Claude
    Code or the API, whichever the writing steps use; without either it can't be done."""
    names = [n for n in chain("research") if n in ("api", "cli")] or [n for n in ("cli", "api") if available(n)]
    if not names:
        raise LLMError("Finding sources needs web search: install Claude Code (`claude`) or set ANTHROPIC_API_KEY.")

    def call(backend: str) -> str:
        model = _model(backend, "bulk")
        return _research_api(system, prompt, model, blocked or []) if backend == "api" else _research_cli(system, prompt, model)

    with _at_step("research"):
        return _run_chain(call, names)


def _research_cli(system: str, prompt: str, model: str | None) -> str:
    cmd = [*_cli_cmd(system, "medium", tools="WebSearch,WebFetch", model=model), "--allowedTools", "WebSearch,WebFetch"]
    try:
        proc = _run_awake(cmd, prompt, timeout=1200)
    except subprocess.TimeoutExpired as e:
        raise LLMError("The search for sources took longer than 20 minutes.") from e
    if proc.returncode != 0:
        _check_limit(proc.stdout + proc.stderr)
        raise LLMError(f"claude -p failed: {(proc.stderr or proc.stdout).strip()[:300]}")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return proc.stdout
    _cli_usage(out, model)
    if out.get("is_error"):
        _check_limit(str(out.get("result", "")))
        raise LLMError(f"Claude Code error: {str(out.get('result', ''))[:300]}")
    return out.get("result", "")


def _research_api(system: str, prompt: str, model: str | None, blocked: list[str]) -> str:
    import anthropic

    client, messages = anthropic.Anthropic(), [{"role": "user", "content": prompt}]
    # called directly, so any model can use it; the newer versions filter through code execution by default
    tool = {"type": "web_search_20250305", "name": "web_search", "max_uses": 14, **({"blocked_domains": blocked} if blocked else {})}
    try:
        for _ in range(6):  # a long search pauses its turn; sending it back carries on
            with client.messages.stream(model=model or settings.model, max_tokens=24000, system=system, messages=messages, tools=[tool]) as stream:
                message = stream.get_final_message()
            _log_usage(model or settings.model, getattr(message.usage, "model_dump", lambda: {})(), None)
            if message.stop_reason != "pause_turn":
                break
            messages = [messages[0], *messages[1:], {"role": "assistant", "content": message.content}]
    except anthropic.RateLimitError as e:
        raise LLMError("Rate limited by the Anthropic API; try again in a minute.") from e
    except anthropic.APIError as e:
        raise LLMError(f"The Anthropic API couldn't search: {e}") from e
    return "".join(b.text for b in message.content if b.type == "text")


# ---------------------------------------------------------------- Codex, Antigravity, OpenAI-compatible

# The agent CLIs have no system-prompt flag (Codex, Antigravity), so the instructions ride in the
# prompt. They run in an empty folder of their own, read-only, so they find no project files or
# AGENTS.md to act on and have nothing to edit.
RUN_DIR = settings.data / ".llm-run"


def _as_task(system: str, prompt: str) -> str:
    return ("Follow the instructions below for the task that comes after them. Give your whole answer in your "
            "reply: don't run commands, open or write files, or use any other tool unless the task asks you to "
            "look at attached images.\n\n<instructions>\n" + system + "\n</instructions>\n\n<task>\n" + prompt + "\n</task>")


def _run_dir() -> Path:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    return RUN_DIR


def _codex_effort(effort: str | None) -> str | None:
    # Codex takes minimal | low | medium | high | xhigh
    return {"max": "xhigh"}.get(effort or "", effort) or None


def _complete_codex(system: str, prompt: str, effort: str | None = None, model: str | None = None,
                    images: list[str] | tuple = ()) -> str:
    import tempfile

    exe = shutil.which("codex")
    if not exe:
        raise LLMError("Codex CLI isn't installed (`codex`).")
    fd, last = tempfile.mkstemp(prefix="codex-", suffix=".txt", dir=_run_dir())
    os.close(fd)
    cmd = [exe, "exec", "--json", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "-o", last]
    if model:
        cmd += ["-m", model]
    if e := _codex_effort(effort):
        cmd += ["-c", f"model_reasoning_effort={e}"]
    cmd += [f"--image={i}" for i in images]
    cmd.append("-")  # the prompt comes on stdin: lesson prompts are far past Windows' command-line limit
    try:
        try:
            proc = _run_awake(cmd, _as_task(system, prompt), timeout=900, cwd=_run_dir())
        except subprocess.TimeoutExpired as e:
            raise LLMError("Codex took longer than 15 minutes.") from e
        text = Path(last).read_text(encoding="utf-8", errors="replace").strip()
    finally:
        Path(last).unlink(missing_ok=True)
    errors, usage = [], {}
    for line in proc.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        kind = ev.get("type", "")
        if kind == "turn.completed":
            usage = ev.get("usage") or usage
        elif kind == "error":
            errors.append(str(ev.get("message", "")))
        elif kind == "turn.failed":
            errors.append(str((ev.get("error") or {}).get("message", "")))
        elif not text and kind == "item.completed" and (ev.get("item") or {}).get("type") == "agent_message":
            text = (ev["item"].get("text") or "").strip()
    _log_usage(f"codex:{model or 'default'}", {"input_tokens": usage.get("input_tokens", 0),
                                                "cache_read_input_tokens": usage.get("cached_input_tokens", 0),
                                                "output_tokens": usage.get("output_tokens", 0)}, None)
    if proc.returncode != 0 or errors or not text:
        detail = " ".join(errors) + " " + proc.stderr
        _check_limit(detail, "Codex")
        if text and proc.returncode == 0:
            return text  # a warning event on an otherwise good run
        raise LLMError(f"codex exec failed: {detail.strip()[:500] or 'no reply'}")
    return text


def _complete_agy(system: str, prompt: str, model: str | None = None) -> str:
    exe = _agy_path()
    if not exe:
        raise LLMError("Antigravity CLI isn't installed (`agy`).")
    task = _as_task(system, prompt)
    # strict asks before every tool action, even a file read; headless, nobody answers, so the
    # request is denied and the run stays a plain writing turn. Never saved to settings.json.
    cmd = [exe, "--settings", json.dumps({"toolPermission": "strict"}), "--disable-slash-commands"]
    if model:
        cmd += ["--model", model]
    if len(task) < 24000:
        cmd += ["--output-format", "json", "-p", task]
        stdin = ""
    else:
        # past Windows' 32k command-line limit: hand the prompt over as one stream-json event (stream
        # input needs stream output; its final "result" event has the same fields as the json reply)
        cmd += ["--input-format", "stream-json", "--output-format", "stream-json", "-p", ""]  # -p needs a value; empty = read stdin
        stdin = json.dumps({"event": "user", "message": {"content": task}}) + "\n"
    try:
        proc = _run_awake(cmd, stdin, timeout=900, cwd=_run_dir())
    except subprocess.TimeoutExpired as e:
        raise LLMError("Antigravity took longer than 15 minutes.") from e
    out = None
    for line in reversed(proc.stdout.strip().splitlines()):
        try:
            cand = json.loads(line)
        except ValueError:
            continue
        if isinstance(cand, dict) and isinstance(cand.get("result"), dict):
            cand = cand["result"]  # stream-json's final {"event": "result", "result": {...}}
        if isinstance(cand, dict) and "status" in cand:
            out = cand
            break
    if out is None:
        try:
            out = json.loads(proc.stdout)
        except ValueError:
            out = {}
    usage = out.get("usage") or {}
    _log_usage(f"agy:{model or 'default'}", {"input_tokens": usage.get("input_tokens", 0),
                                             "cache_read_input_tokens": usage.get("cache_read_tokens", 0),
                                             "output_tokens": usage.get("output_tokens", 0)}, None)
    if out.get("status") == "SUCCESS" and out.get("response"):
        return out["response"]
    detail = f"{out.get('error') or ''} {proc.stderr}".strip()
    _check_limit(detail, "Gemini")
    if "authentication required" in detail.lower():
        raise LLMError("Antigravity isn't logged in: run `agy` once and sign in with your Google account.")
    raise LLMError(f"agy failed ({out.get('status') or f'exit {proc.returncode}'}): {detail[:500] or 'no reply'}")


_THINK = re.compile(r"<think>.*?</think>", re.S)


def _complete_openai(system: str, prompt: str, model: str | None = None, images: list[str] | tuple = ()) -> str:
    import base64
    import urllib.error
    import urllib.request

    if not settings.openai_url:
        raise LLMError("ENGRAM_OPENAI_URL isn't set.")
    content = prompt
    if images:
        content = [{"type": "text", "text": prompt}] + [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(Path(i).read_bytes()).decode()}}
            for i in images]
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": content}]}
    if model:
        body["model"] = model
    headers = {"Content-Type": "application/json"}
    if settings.openai_key:
        headers["Authorization"] = f"Bearer {settings.openai_key}"
    req = urllib.request.Request(f"{settings.openai_url}/chat/completions", data=json.dumps(body).encode("utf-8"), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=1800) as r:  # a local model on a long storyboard is slow
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        text = e.read().decode("utf-8", errors="replace")[:500]
        if e.code in (402, 429) or LIMIT.search(text):
            wait = e.headers.get("Retry-After", "")
            reset = datetime.now().astimezone() + timedelta(seconds=int(wait)) if wait.isdigit() else limit_reset(text)
            raise LimitError(f"{settings.openai_url} is out of quota or rate limited ({e.code}): {text}", reset) from e
        raise LLMError(f"model server error {e.code}: {text}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise LLMError(f"Could not reach the model server at {settings.openai_url}: {e}") from e
    choice = (data.get("choices") or [{}])[0]
    text = _THINK.sub("", (choice.get("message") or {}).get("content") or "").strip()
    u = data.get("usage") or {}
    _log_usage(f"openai:{model or data.get('model') or 'default'}",
               {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0)}, None)
    if choice.get("finish_reason") == "length":
        raise LLMError("The reply ran past the model's output limit; try a smaller section of the note.")
    if not text:
        raise LLMError("The model server sent an empty reply.")
    return text


# LaTeX commands whose first letter is also a JSON escape (\t, \n, \b, \f, \r, \u): written with a
# single backslash they parse as a tab or newline and silently mangle the math (\theta -> tab+"heta"),
# so inside strings these are always kept as LaTeX
_TEX = ("theta|times|text|textbf|tau|to|top|tilde|tan|tanh|triangle|therefore|nabla|neq|ne|not|nu|newline|ni|nleq|ngeq|"
        "beta|bar|begin|bmatrix|boldsymbol|big|Big|bigg|binom|bot|bullet|frac|forall|flat|rho|right|rangle|rightarrow|"
        "rVert|rvert|uparrow|underline|underbrace|upsilon|cup|cap|cdot|cdots|ldots|left|lambda|langle|leq|le|lVert|lvert|"
        "mathbf|mathbb|mathrm|mid|mu|operatorname|pm|perp|pi|phi|psi|partial|quad|qquad|sqrt|sum|sigma|sin|cos|"
        "vec|vdots|ddots|varepsilon|epsilon|in|infty|int|det|dim|hat|widehat|alpha|gamma|delta|Delta|omega|Omega|end|"
        "approx|ge|geq|dots|dfrac|tfrac|ker|lim|log|ln|max|min|mapsto|implies|iff|equiv|sim|circ|prime|ell|emptyset|subset|subseteq")
_TEX_RX = re.compile(r'(?<!\\)\\(?=(?:' + _TEX + r')(?![A-Za-z]))')


def _tex_safe(raw: str) -> str:
    """Inside JSON strings, double the backslash of every LaTeX command (\theta -> \\theta)."""
    out, i, n, in_str = [], 0, len(raw), False
    while i < n:
        c = raw[i]
        if in_str and c == "\\":
            if _TEX_RX.match(raw, i) and not (i + 1 < n and raw[i + 1] == "\\"):
                out.append("\\\\"); i += 1; continue
            out.append(raw[i : i + 2]); i += 2; continue
        if c == '"':
            in_str = not in_str
        out.append(c); i += 1
    return "".join(out)


def _repair_json(s: str) -> str:
    """The near-misses models write in long JSON: numbers without a leading zero (-.4, .5), stray
    backslashes that aren't JSON escapes, trailing commas, and bare word values ("size": S). Fixed
    outside strings only where it can't change a valid value."""
    out, i, n, in_str = [], 0, len(s), False
    while i < n:
        c = s[i]
        if in_str:
            if c == "\\":
                nxt = s[i + 1] if i + 1 < n else ""
                if nxt in '"\\/bfnrtu':
                    out.append(s[i : i + 2]); i += 2; continue
                out.append("\\\\"); i += 1; continue  # a stray backslash: keep it literally
            if c == '"':
                in_str = False
            out.append(c); i += 1; continue
        if c == '"':
            in_str = True; out.append(c); i += 1; continue
        if c == "." and i + 1 < n and s[i + 1].isdigit() and (not out or not out[-1][-1:].isdigit()):
            out.append("0."); i += 1; continue  # .5 / -.4 -> 0.5 / -0.4
        if c == ",":
            j = i + 1
            while j < n and s[j] in " \t\r\n":
                j += 1
            if j < n and s[j] in "]}":
                i += 1; continue  # trailing comma
        if (c.isalpha() or c == "_") and not (out and out[-1][-1:].isalnum()):  # not the e in 1e5
            j = i
            while j < n and (s[j].isalnum() or s[j] == "_"):
                j += 1
            word = s[i:j]
            if word not in ("true", "false", "null"):
                out.append(f'"{word}"'); i = j; continue  # "size": S -> "size": "S"
        out.append(c); i += 1
    return "".join(out)


def extract_json(text: str) -> dict:
    """Pull the outermost JSON object out of a reply that may carry prose or code fences, repairing
    the usual near-misses when it doesn't parse as written."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    raw = _tex_safe(text[start : end + 1])
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            return json.loads(_repair_json(raw))
        except json.JSONDecodeError as e:
            err = e
        fixed = _fix_brackets(_repair_json(raw))
        if fixed is not None:
            return fixed
    # more than one object: a reply that broke off and started over ("Wait, corrected output:")
    # means the last one that parses
    for a, b in reversed(_top_objects(text)):
        piece = _tex_safe(text[a:b])
        for attempt in (piece, _repair_json(piece)):
            try:
                return json.loads(attempt)
            except json.JSONDecodeError:
                continue
    raise err


def _fix_brackets(raw: str, tries: int = 300):  # one reply repeated the same slip ~20 times
    """Parse JSON with misplaced closing brackets, as long storyboard replies sometimes have: an action
    closed with } before its "at" key, then a stray ] later. At each parse error, try deleting the
    nearest } or ] just before it, or inserting } or ] at it, and keep the edit that gets the parse
    furthest. None when that doesn't lead to valid JSON, or when the reply simply stops: closing what a
    cut-off reply left open would pass off half an answer as a whole one."""
    def err_at(s: str):
        try:
            return json.loads(s), None
        except json.JSONDecodeError as e:
            return None, e.pos

    data, pos = err_at(raw)
    for _ in range(tries):
        if pos is None:
            return data
        if pos >= len(raw.rstrip()):
            return None
        cands = []
        back = raw[max(0, pos - 80):pos]
        for k in range(len(back) - 1, -1, -1):
            if back[k] in "}]":
                i = pos - len(back) + k
                cands.append(raw[:i] + raw[i + 1:])
                break
        cands += [raw[:pos] + c + raw[pos:] for c in "}]"]
        best = None
        for c in cands:
            d, p = err_at(c)
            if p is None:
                return d
            if p > pos and (best is None or p > best[1]):
                best = (c, p)
        if best is None:
            return None
        raw, pos = best
    return None


def _top_objects(text: str) -> list[tuple[int, int]]:
    """The spans of the reply's top-level {...} objects (braces inside strings don't count)."""
    spans, depth, start, in_str, esc = [], 0, -1, False, False
    for i, c in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"' and depth:
            in_str = True
        elif c == "{":
            if not depth:
                start = i
            depth += 1
        elif c == "}" and depth:
            depth -= 1
            if not depth:
                spans.append((start, i + 1))
    return spans


def complete_json_with_images(system: str, prompt: str, images: list[str], tier: str | None = "bulk") -> dict:
    """One JSON reply to a prompt that includes images (contact sheets). The API and OpenAI-style
    backends send them inline, Codex attaches them, and Claude Code gets read-only access to their
    folder. Antigravity has no headless image input, so it's skipped (as is a local model unless
    ENGRAM_OPENAI_VISION says it sees)."""

    def call(backend: str) -> str:
        model = _model(backend, tier, "review")
        if backend == "api":
            return _images_api(system, prompt, images, model)
        if backend == "cli":
            return _images_cli(system, prompt, images, model)
        if backend == "codex":
            return _complete_codex(system, prompt, "low", model, images=images)
        return _complete_openai(system, prompt, model, images=images)

    seeing = [n for n in chain("review") if n in ("api", "cli", "codex") or (n == "openai" and settings.openai_vision)]
    if not seeing:
        raise LLMError("no backend for the video steps can look at images")
    try:
        with _at_step("review"):
            text = _run_chain(call, seeing)
    except LimitError:
        now = datetime.now().astimezone()
        with _rest_lock:
            free = [n for s in (None, "storyboard", "lesson", "checks") for n in chain(s)
                    if n not in seeing and _resting.get(n, now) <= now]
        if free:
            # the models that can see are resting but another can still write: skip just this review
            raise LLMError("the models that can look at images are at their usage limit") from None
        raise
    try:
        return extract_json(text)
    except (ValueError, json.JSONDecodeError) as e:
        raise LLMError(f"review reply wasn't JSON: {e}") from e


def _images_api(system: str, prompt: str, images: list[str], model: str | None) -> str:
    import base64

    import anthropic

    content = []
    for path in images:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                     "data": base64.b64encode(Path(path).read_bytes()).decode()}})
    content.append({"type": "text", "text": prompt})
    client = anthropic.Anthropic()
    try:
        with client.beta.messages.stream(
            model=model or settings.model, max_tokens=16000, system=system, thinking={"type": "adaptive"},
            output_config={"effort": "medium"}, messages=[{"role": "user", "content": content}],
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        ) as stream:
            message = stream.get_final_message()
    except anthropic.APIError as e:
        raise LLMError(f"review failed: {e}") from e
    return "".join(b.text for b in message.content if b.type == "text")


def _images_cli(system: str, prompt: str, images: list[str], model: str | None) -> str:
    folders = sorted({str(Path(p).parent) for p in images})
    cmd = _cli_cmd(system, "low", tools="Read", model=model)  # it reads the contact sheets, nothing else
    for f in folders:
        cmd += ["--add-dir", f]
    full = prompt + "\n\nRead every contact sheet image listed above with the Read tool before answering."
    try:
        proc = _run_awake(cmd, full, timeout=900)
    except subprocess.TimeoutExpired as e:
        raise LLMError("the visual review took longer than 15 minutes") from e
    if proc.returncode != 0:
        _check_limit(proc.stdout + proc.stderr)
        raise LLMError(f"claude -p failed: {(proc.stderr or proc.stdout).strip()[:300]}")
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        out = {"result": proc.stdout}
    _cli_usage(out, model)
    if out.get("is_error"):
        _check_limit(str(out.get("result", "")))
    return out.get("result", "")
