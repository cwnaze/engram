"""Read-only bridge to the claude-secretary plugin's calendar.

When the secretary is set up (~/.claude-secretary.json), study sessions live on its calendar. A
session's event carries engram's deep link (`#/session/<plan>/<session>`) in its description, so
engram finds it there and uses the event's time. Moving the event moves the session.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

CONFIG = Path.home() / ".claude-secretary.json"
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
    s = settings()
    if not s:
        return {"connected": False}
    cal = s.get("calendar_file")
    return {
        "connected": True,
        "timezone": s.get("timezone", "UTC"),
        "calendar": bool(cal and Path(cal).exists()),
        "backend": s.get("calendar_backend", ""),
    }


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
    """Events in the secretary's own calendar file (not the read-only feeds)."""
    s = settings()
    if not s or not s.get("calendar_file"):
        return []
    try:
        text = Path(s["calendar_file"]).read_text(errors="replace", encoding="utf-8")
    except OSError:
        return []
    tz = ZoneInfo(s.get("timezone") or "UTC")
    out, cur = [], None
    for line in _unfold(text):
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            if "start" in cur:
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
            elif name == "DTSTART":
                cur["start"] = _parse_dt(prop, value, tz)
            elif name == "DTEND":
                cur["end"] = _parse_dt(prop, value, tz)
    return out


def session_events() -> dict[tuple[str, str], Event]:
    """(plan_id, session_id) -> calendar event, found by the deep link in the description."""
    found = {}
    for ev in events():
        for m in SESSION_LINK.finditer(ev.description):
            found[(m.group(1), m.group(2))] = ev
    return found


def by_uid() -> dict[str, Event]:
    return {e.uid: e for e in events() if e.uid}
