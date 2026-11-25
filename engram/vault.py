"""Read-only access to the Obsidian vault: notes, frontmatter, sections, and wikilinks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

SKIP_DIRS = {".obsidian", ".trash", ".git", "Attachments", "Templates", "Daily"}
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
HEADING = re.compile(r"^(#{2,3})\s+(.+?)\s*$", re.M)


@dataclass
class Note:
    name: str
    path: Path
    meta: dict = field(default_factory=dict)

    @property
    def type(self) -> str:
        return str(self.meta.get("type", ""))

    @property
    def group(self) -> str:
        """The hub this note belongs under: course, certification, project, or area."""
        for key in ("course", "certification", "topic", "project", "client"):
            if self.meta.get(key):
                return _key(self.meta[key])
        return _key(self.meta.get("area") or "other")


def _key(value) -> str:
    v = value[0] if isinstance(value, list) and value else value
    return re.sub(r"[\s_]+", "-", str(v).strip().lower())


def split_frontmatter(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    try:
        meta = yaml.safe_load(text[3:end]) or {}
    except yaml.YAMLError:
        meta = {}
    body = text[end + 4 :].lstrip("\n")
    return (meta if isinstance(meta, dict) else {}), body


def natural_key(s: str) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


class Vault:
    def __init__(self, root: Path):
        self.root = root

    def exists(self) -> bool:
        return self.root.is_dir()

    def _files(self):
        for path in self.root.rglob("*.md"):
            rel = path.relative_to(self.root)
            if any(part in SKIP_DIRS or part.startswith(".") for part in rel.parts[:-1]):
                continue
            yield path

    def notes(self) -> list[Note]:
        out = []
        for path in self._files():
            try:
                head = path.read_text(errors="replace")[:4000]
            except OSError:
                continue
            meta, _ = split_frontmatter(head)
            out.append(Note(name=path.stem, path=path, meta=meta))
        return out

    def find(self, name: str) -> Note | None:
        for path in self._files():
            if path.stem == name:
                meta, _ = split_frontmatter(path.read_text(errors="replace"))
                return Note(name=path.stem, path=path, meta=meta)
        return None

    def tree(self) -> list[dict]:
        """Notes grouped under their hub, hubs first, study notes in module order."""
        groups: dict[str, dict] = {}
        for note in self.notes():
            if note.type in ("daily", "credentials"):
                continue
            g = groups.setdefault(note.group, {"key": note.group, "label": note.group.upper(), "hub": None, "notes": []})
            entry = {"name": note.name, "type": note.type or "note"}
            if note.type == "hub":
                g["hub"] = note.name
                g["label"] = note.name
            else:
                g["notes"].append(entry)
        for g in groups.values():
            g["notes"].sort(key=lambda n: (n["type"] != "note", natural_key(n["name"])))
        return sorted(groups.values(), key=lambda g: (g["hub"] is None, natural_key(g["label"])))

    def read(self, name: str) -> dict | None:
        note = self.find(name)
        if note is None:
            return None
        meta, body = split_frontmatter(note.path.read_text(errors="replace"))
        return {
            "name": note.name,
            "meta": _jsonable(meta),
            "body": body,
            "sections": sections(body),
            "lectures": lectures(body),
            "links": sorted(set(WIKILINK.findall(body))),
        }


def sections(body: str) -> list[dict]:
    """Top-level (##) and second-level (###) headings, with line counts so the UI can show size."""
    out = []
    matches = list(HEADING.finditer(body))
    for i, m in enumerate(matches):
        level = len(m.group(1))
        end = next((n.start() for n in matches[i + 1 :] if len(n.group(1)) <= level), len(body))
        title = m.group(2)
        if title.lower() in ("related", "attachment", "formulas"):
            continue
        out.append({"title": title, "level": level, "lines": body[m.start() : end].count("\n")})
    return out


LECTURE = re.compile(r"^(?:L|S|Lecture|Lesson|Section)\s*\d+\b", re.I)


def lectures(body: str) -> list[str]:
    """The ## headings that each hold one lecture of a unit note ("L3 — AVL Tree Insert",
    "S7 — Service Scanning"). A note with fewer than two is a single lecture, not a unit."""
    found = [s["title"] for s in sections(body) if s["level"] == 2 and LECTURE.match(s["title"])]
    return found if len(found) >= 2 else []


ANY_HEADING = re.compile(r"^(#{2,6})\s+(.+?)\s*$", re.M)
UNIT_HEADING = re.compile(r"^(?:(?:Unit|Module|Chapter|Part|Week)\s*\d+|\d+\.\s)", re.I)


def hub_units(vault: Vault, body: str) -> list[dict]:
    """The units a hub lists, each as the lessons it splits into, in order.

    A unit is a heading like "### Unit 1 — Kinematics" or "#### 2. Getting Started": every note
    linked under it (sub-headings included) is a lecture. A hub without such headings (a list of
    module notes) makes each linked note that holds several lectures (## L1, ## L2 …) a unit.
    A note that holds several lectures splits into one lesson per lecture either way."""
    files = {p.stem: p for p in vault._files()}

    def note_lectures(name: str) -> list[str]:
        _, text = split_frontmatter(files[name].read_text(errors="replace"))
        return lectures(text)

    def lessons_for(names: list[str]) -> list[dict]:
        out = []
        for name in names:
            parts = note_lectures(name)
            out += [{"note": name, "section": t} for t in parts] if parts else [{"note": name, "section": ""}]
        return out

    def linked(text: str) -> list[str]:
        return [n for n in dict.fromkeys(l.strip() for l in WIKILINK.findall(text)) if n in files]

    heads = list(ANY_HEADING.finditer(body))
    units = []
    for i, m in enumerate(heads):
        if not UNIT_HEADING.match(m.group(2)):
            continue
        level = len(m.group(1))
        end = next((n.start() for n in heads[i + 1 :] if len(n.group(1)) <= level), len(body))
        names = linked(body[m.end() : end])
        if names:
            units.append({"title": m.group(2), "lessons": lessons_for(names)})
    if not units:
        for name in linked(body):
            parts = note_lectures(name)
            if parts:
                units.append({"title": name, "lessons": [{"note": name, "section": t} for t in parts]})
    return units


def extract_section(body: str, title: str) -> str:
    """The text under a heading, through to the next heading of the same or higher level."""
    matches = list(HEADING.finditer(body))
    for i, m in enumerate(matches):
        if m.group(2) != title:
            continue
        level = len(m.group(1))
        end = len(body)
        for n in matches[i + 1 :]:
            if len(n.group(1)) <= level:
                end = n.start()
                break
        return body[m.start() : end].strip()
    return body


def strip_for_prompt(body: str) -> str:
    """Drop the parts of a note that only matter inside Obsidian."""
    body = re.sub(r"^## Attachment[\s\S]*$", "", body, flags=re.M)
    body = re.sub(r"!\[\[[^\]]+\]\]", "", body)
    return body.strip()


def _jsonable(meta: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in meta.items()}
