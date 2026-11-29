"""Claude access through either the Anthropic API or the local Claude Code CLI.

`api` uses the Anthropic SDK and needs an API key (or an `ant auth login` profile).
`cli` shells out to `claude -p`, so it runs on whatever Claude subscription Claude Code is logged
into, with no API key. `auto` picks api when credentials are present, cli otherwise.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from .config import settings


class LLMError(RuntimeError):
    pass


class LimitError(LLMError):
    """The Claude subscription hit its usage limit. `reset` is when it lifts (None if the
    message didn't say); work saved so far should be kept and resumed then."""

    def __init__(self, message: str, reset: datetime | None = None):
        super().__init__(message)
        self.reset = reset


LIMIT = re.compile(r"(usage|session|weekly|5-hour|rate)[ -]limit|limit reached|hit your( \w+)? limit|out of (extra )?usage", re.I)


def limit_reset(text: str, now: datetime | None = None) -> datetime | None:
    """When a limit message says the limit lifts: "…|1732482000" or "resets 6pm" / "resets 6:30 PM"
    / "resets Nov 25, 6pm" (local time; a clock time already past means tomorrow)."""
    now = now or datetime.now().astimezone()
    m = re.search(r"\|(\d{10})\b", text)
    if m:
        return datetime.fromtimestamp(int(m.group(1))).astimezone()
    m = re.search(r"resets?\s+(?:at\s+)?(?:([A-Z][a-z]{2})\s+(\d{1,2}),?\s+(?:at\s+)?)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)", text, re.I)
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


def _check_limit(text: str) -> None:
    if text and LIMIT.search(text):
        raise LimitError(f"Claude usage limit reached: {text.strip()[:200]}", limit_reset(text))


def _run_awake(cmd: list[str], stdin: str, timeout: int) -> subprocess.CompletedProcess:
    """Run a command with the Mac kept awake until it exits (`caffeinate -w` follows its pid), so
    a long Claude call isn't cut off by idle sleep. The screen can still turn off."""
    # long storyboard batches need room: let Claude Code write up to 64k tokens in one reply
    env = {**os.environ, "CLAUDE_CODE_MAX_OUTPUT_TOKENS": os.environ.get("CLAUDE_CODE_MAX_OUTPUT_TOKENS", "64000")}
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, cwd=settings.data, env=env)
    awake = None
    if shutil.which("caffeinate"):
        awake = subprocess.Popen(["caffeinate", "-i", "-w", str(proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        out, err = proc.communicate(stdin, timeout=timeout)
    except subprocess.TimeoutExpired:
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


def backend_name() -> str:
    if settings.llm in ("api", "cli"):
        return settings.llm
    if _has_api_credentials():
        return "api"
    if shutil.which("claude"):
        return "cli"
    return "none"


def complete(system: str, prompt: str, *, effort: str | None = None, max_tokens: int = 64000) -> str:
    backend = backend_name()
    if backend == "api":
        return _complete_api(system, prompt, effort or settings.effort, max_tokens)
    if backend == "cli":
        return _complete_cli(system, prompt, effort)
    raise LLMError("No Claude backend: set ANTHROPIC_API_KEY or install Claude Code (`claude`).")


def _complete_api(system: str, prompt: str, effort: str, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic()
    try:
        # Server-side fallback lets a refused request retry on another model instead of failing.
        with client.beta.messages.stream(
            model=settings.model,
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
    text = "".join(b.text for b in message.content if b.type == "text")
    if message.stop_reason == "max_tokens":
        raise LLMError("The lesson ran past the output limit; try a smaller section of the note.")
    return text


# A bare call: no tools, no MCP servers, no user/project settings or CLAUDE.md. Without these a
# plain `claude -p` carries ~18k tokens of tool definitions, connectors and memory on every call
# (measured: $0.084 vs $0.0016 for a one-word reply). `--bare` would also do it but skips OAuth,
# so it can't run on a subscription.
LEAN = ["--strict-mcp-config", "--setting-sources", ""]


def _cli_cmd(system: str, effort: str | None, tools: str = "") -> list[str]:
    cmd = ["claude", "-p", "--output-format", "json", "--no-session-persistence", "--system-prompt", system,
           "--tools", tools, *LEAN]
    if effort:
        cmd += ["--effort", effort]
    if settings.cli_model:
        cmd += ["--model", settings.cli_model]
    return cmd


def _complete_cli(system: str, prompt: str, effort: str | None = None) -> str:
    cmd = _cli_cmd(system, effort or settings.effort)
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
    if out.get("is_error"):
        _check_limit(str(out.get("result", "")))
        raise LLMError(f"Claude Code error: {out.get('result', '')[:500]}")
    return out.get("result", "")


def extract_json(text: str) -> dict:
    """Pull the outermost JSON object out of a reply that may carry prose or code fences."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    return json.loads(text[start : end + 1])


def complete_json_with_images(system: str, prompt: str, images: list[str]) -> dict:
    """One JSON reply to a prompt that includes images (contact sheets). The API backend sends
    them inline; the Claude Code backend gets read-only access to their folder and reads them."""
    backend = backend_name()
    if backend == "api":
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
                model=settings.model, max_tokens=16000, system=system, thinking={"type": "adaptive"},
                output_config={"effort": "medium"}, messages=[{"role": "user", "content": content}],
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            ) as stream:
                message = stream.get_final_message()
        except anthropic.APIError as e:
            raise LLMError(f"review failed: {e}") from e
        text = "".join(b.text for b in message.content if b.type == "text")
    elif backend == "cli":
        folders = sorted({str(Path(p).parent) for p in images})
        cmd = _cli_cmd(system, "medium", tools="Read")  # it reads the contact sheets, nothing else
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
        if out.get("is_error"):
            _check_limit(str(out.get("result", "")))
        text = out.get("result", "")
    else:
        raise LLMError("no Claude backend")
    try:
        return extract_json(text)
    except (ValueError, json.JSONDecodeError) as e:
        raise LLMError(f"review reply wasn't JSON: {e}") from e
