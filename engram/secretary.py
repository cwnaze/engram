"""Read-only bridge to the calendar study sessions are booked on.

A session's event carries engram's deep link (`#/session/<plan>/<session>`) in its description, so
engram finds it there and uses the event's time. Moving the event moves the session. The events come
from the claude-secretary plugin's calendar file (~/.claude-secretary.json), and, when the calendar is
kept online instead (Google Calendar), from its private iCal address (ENGRAM_CALENDAR_URL). That
address opens the whole calendar to anyone who has it, so it's never logged, shown or put in an error.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

import yaml

from . import config

CONFIG = Path.home() / ".claude-secretary.json"
FEED = config.settings.data / "calendar.json"  # the online calendar's study sessions, as last read
REFRESH = 120  # seconds between reads of the online calendar
MAX_BYTES = 30_000_000
log = logging.getLogger("engram.calendar")
SESSION_LINK = re.compile(r"#/session/([a-z0-9-]+)/([a-z0-9-]+)")


@dataclass
class Event:
    uid: str
    summary: str
    description: str
    start: datetime
    end: datetime


def settings() -> dict | None:
    """The secretary's resolved settings, or None when it isn't set up."""
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        root = Path(cfg["vault"]) / cfg.get("root", "Secretary")
        text = (root / "Settings.md").read_text(encoding="utf-8")
    except (OSError, KeyError, ValueError):
        return None
    if not text.startswith("---"):
        return None
    try:
        meta = yaml.safe_load(text[3 : text.find("\n---", 3)]) or {}
    except yaml.YAMLError:
        return None
    meta["_vault"] = cfg["vault"]
    meta["_root"] = str(root)
    return meta


def status() -> dict:
    """`calendar` is whether engram can really read a calendar, not just whether the secretary is there."""
    s = settings()
    out: dict = {"connected": bool(s)}
    if s:
        out.update(timezone=s.get("timezone", "UTC"), backend=s.get("calendar_backend", ""))
    cal = (s or {}).get("calendar_file")
    readable = bool(cal and Path(cal).is_file())
    out["feed"] = bool(config.settings.calendar_url)
    if out["feed"]:
        got = _feed()
        out["calendar_error"] = got["error"]
        readable = readable or not got["error"]
    out["calendar"] = readable
    return out


def overview() -> dict:
    """status(), and how many study blocks were found, for the settings page."""
    return {**status(), "blocks": len(session_events())}


def _zone() -> ZoneInfo | timezone:
    try:
        return ZoneInfo((settings() or {}).get("timezone") or "")
    except Exception:
        return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


def _unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    return lines


def _unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _parse_dt(prop: str, value: str, tz: ZoneInfo) -> datetime:
    params = dict(p.split("=", 1) for p in prop.split(";")[1:] if "=" in p)
    if params.get("VALUE") == "DATE" or len(value) == 8:
        d = date(int(value[:4]), int(value[4:6]), int(value[6:8]))
        return datetime(d.year, d.month, d.day, tzinfo=tz)
    dt = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return dt.replace(tzinfo=timezone.utc).astimezone(tz)
    zone = params.get("TZID")
    try:
        return dt.replace(tzinfo=ZoneInfo(zone)).astimezone(tz) if zone else dt.replace(tzinfo=tz)
    except Exception:
        return dt.replace(tzinfo=tz)


def events() -> list[Event]:
    """Events in the secretary's own calendar file (not its read-only feeds), then the online calendar's
    study sessions."""
    s, out = settings(), []
    if s and s.get("calendar_file"):
        try:
            out = parse(Path(s["calendar_file"]).read_text(errors="replace", encoding="utf-8"), _zone())
        except OSError:
            pass
    return out + (_feed()["events"] if config.settings.calendar_url else [])


def parse(text: str, tz) -> list[Event]:
    out, cur, inner = [], None, 0
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur, inner = {}, 0
        elif cur is not None and line.startswith("BEGIN:"):
            inner += 1  # a reminder inside the event, whose own description isn't the event's
        elif inner and line.startswith("END:"):
            inner -= 1
        elif inner:
            continue
        elif line == "END:VEVENT" and cur is not None:
            if "start" in cur and cur.get("status") != "CANCELLED":
                start = cur["start"]
                out.append(Event(cur.get("uid", ""), cur.get("summary", ""), cur.get("description", ""), start, cur.get("end") or start + timedelta(hours=1)))
            cur = None
        elif cur is not None and ":" in line:
            prop, _, value = line.partition(":")
            name = prop.split(";")[0].upper()
            if name == "UID":
                cur["uid"] = value
            elif name == "SUMMARY":
                cur["summary"] = _unescape(value)
            elif name == "DESCRIPTION":
                cur["description"] = _unescape(value)
            elif name == "STATUS":
                cur["status"] = value.strip().upper()
            elif name == "DTSTART":
                cur["start"] = _parse_dt(prop, value, tz)
            elif name == "DTEND":
                cur["end"] = _parse_dt(prop, value, tz)
    return out


def session_events() -> dict[tuple[str, str], Event]:
    """(plan_id, session_id) -> calendar event, found by the deep link in the description."""
    found = {}
    for ev in events():
        for m in SESSION_LINK.finditer(unquote(ev.description)):
            found[(m.group(1), m.group(2))] = ev
    return found


def by_uid() -> dict[str, Event]:
    evs = [e for e in events() if e.uid]
    # Google names an event "<id>" to the tools that book it and "<id>@google.com" in its iCal feed
    return {**{e.uid.removesuffix("@google.com"): e for e in evs}, **{e.uid: e for e in evs}}


# ---------------------------------------------------------------- a calendar kept online

_lock = threading.Lock()  # one read at a time
_state: dict = {}  # {"key", "at", "events", "error"}: the last read of the address with that key


class CalendarError(ValueError):
    """Why the address can't be used, in words for the settings page. Never holds the address."""


def clean_url(url: str) -> str:
    url = re.sub(r"^webcals?://", "https://", url.strip(), flags=re.I)
    try:
        parts = urlsplit(url)
        ok = parts.scheme == "https" and bool(parts.hostname) and not re.search(r"\s", url)
    except ValueError:
        ok = False
    if not ok:
        raise CalendarError("Paste the whole iCal address. It starts with https://")
    return url


def _key(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def _download(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "engram", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise CalendarError("That address doesn't open a calendar. Copy the secret address again: it changes when it's reset."
                            if e.code in (401, 403, 404, 410) else f"The calendar's server answered with an error ({e.code}).") from None
    except Exception:
        raise CalendarError("Couldn't reach the calendar. Check the internet connection.") from None
    if len(raw) > MAX_BYTES:
        raise CalendarError("That calendar is too big to read.")
    text = raw.decode("utf-8-sig", errors="replace")
    if not text.lstrip().startswith("BEGIN:VCALENDAR"):
        raise CalendarError("That address opens a web page, not a calendar. Use the one ending in .ics")
    return text


def read_online(url: str) -> dict:
    """Read the calendar now and keep only its study sessions; the rest of it isn't engram's business.
    Raises CalendarError."""
    evs = [e for e in parse(_download(url), _zone()) if SESSION_LINK.search(unquote(e.description))]
    _state.clear()
    _state.update(key=_key(url), at=time.time(), events=evs, error="")
    try:
        FEED.parent.mkdir(parents=True, exist_ok=True)
        tmp = FEED.with_suffix(".tmp")
        tmp.write_text(json.dumps({"key": _state["key"], "at": _state["at"], "events": [
            {**e.__dict__, "start": e.start.isoformat(), "end": e.end.isoformat()} for e in evs]}), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(FEED)
    except OSError as e:
        log.warning("couldn't save the calendar's sessions: %s", e.strerror)
    return dict(_state)


def _reread(url: str) -> None:
    """Read it again, keeping the sessions already known if it can't be reached."""
    if not _lock.acquire(blocking=False):
        return
    try:
        read_online(url)
    except Exception as e:
        why = str(e) if isinstance(e, CalendarError) else "Couldn't read that calendar."
        if _state.get("error") != why:
            log.warning("study calendar: %s", why)
        known = _state.get("events", []) if _state.get("key") == _key(url) else []
        _state.update(key=_key(url), at=time.time(), events=known, error=why)
    finally:
        _lock.release()


def _feed() -> dict:
    """The online calendar's sessions as last read, asking for a fresh copy in the background when that
    was a while ago. Only the very first read of an address is waited for."""
    url = config.settings.calendar_url
    if _state.get("key") != _key(url):
        try:
            saved = json.loads(FEED.read_text(encoding="utf-8"))
            if saved["key"] == _key(url):
                _state.update(key=saved["key"], at=0, error="", events=[
                    Event(**{**e, "start": datetime.fromisoformat(e["start"]), "end": datetime.fromisoformat(e["end"])}) for e in saved["events"]])
        except (OSError, KeyError, TypeError, ValueError):
            pass
    if _state.get("key") != _key(url):
        _reread(url)
    elif time.time() - _state["at"] > REFRESH:
        threading.Thread(target=_reread, args=(url,), daemon=True).start()
    if _state.get("key") != _key(url):  # another request is doing the first read
        return {"events": [], "error": ""}
    return {"events": list(_state["events"]), "error": _state["error"]}
