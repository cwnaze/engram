"""Read-only access to the Obsidian vault: notes, frontmatter, sections, and wikilinks.

How notes group, which are hubs, and which headings mark units and lectures come from the vault
profile (engram/profile.py), which setup infers from the vault's structure."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import profile as profile_mod
from .profile import Profile

WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")


def link_name(target: str) -> str:
    """The note a wikilink target names: Obsidian also links by path ("Course/Notes/Lesson 01" or
    "...Lesson 01.md"), and notes are known here by file name."""
    name = target.strip().replace("\\", "/").rsplit("/", 1)[-1]
    return name[:-3] if name.lower().endswith(".md") else name
HEADING = re.compile(r"^(#{2,3})\s+(.+?)\s*$", re.M)


H1 = re.compile(r"^#\s+(.+)$", re.M)


@dataclass
class Note:
    name: str
    path: Path
    meta: dict = field(default_factory=dict)
    profile: Profile | None = None
    folder: str = ""  # top-level folder inside the vault ("" at the root)
    title: str = ""  # its first "# " heading, when the listing read it

    @property
    def type(self) -> str:
        return str(self.meta.get(self.profile.type_key if self.profile else "type", "") or "")

    @property
    def is_hub(self) -> bool:
        p = self.profile
        if p is None:
            return self.type == "hub"
        return self.type in p.hub_types or (p.folder_hubs and self.path.parent.name == self.name)

    @property
    def group(self) -> str:
        """The group (course, project, …) this note belongs under."""
        return self._group()[0]

    def _group(self) -> tuple[str, str]:
        """(key, label): the first group key the note has in its frontmatter, else the fallback."""
        p = self.profile or Profile(vault="")
        for key in p.group_keys:
            if self.meta.get(key):
                return _key(self.meta[key]), _key(self.meta[key]).upper()
        if p.group_fallback == "folder":
            return (_key(self.folder), self.folder) if self.folder else ("other", "OTHER")
        v = self.meta.get(p.group_fallback) or "other"
        return _key(v), _key(v).upper()


def _key(value) -> str:
    v = value[0] if isinstance(value, list) and value else value
    v = str(v).strip()
    # Obsidian frontmatter often links the group note (`course: "[[MAC2313 — Calculus III]]"`):
    # group by the linked note's name, so it matches notes that name it as plain text.
    if m := WIKILINK.fullmatch(v):
        v = m.group(1).strip()
    return re.sub(r"[\s_]+", "-", v.lower())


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
    def __init__(self, root: Path | None = None, profile: Profile | None = None):
        self.profile = profile or profile_mod.current() or Profile(vault=str(root or ""))
        self.root = Path(root) if root else self.profile.root

    def exists(self) -> bool:
        return self.root.is_dir()

    def _files(self):
        skip = set(self.profile.skip_dirs)
        for path in self.root.rglob("*.md"):
            rel = path.relative_to(self.root)
            if any(part in skip or part.startswith(".") for part in rel.parts[:-1]):
                continue
            yield path

    def _note(self, path: Path, meta: dict) -> Note:
        rel = path.relative_to(self.root)
        return Note(name=path.stem, path=path, meta=meta, profile=self.profile, folder=rel.parts[0] if len(rel.parts) > 1 else "")

    def notes(self) -> list[Note]:
        out = []
        for path in self._files():
            try:
                head = path.read_text(errors="replace", encoding="utf-8")[:4000]
            except OSError:
                continue
            meta, body = split_frontmatter(head)
            note = self._note(path, meta)
            note.title = m.group(1).strip() if (m := H1.search(body)) else ""
            out.append(note)
        return out

    def find(self, name: str) -> Note | None:
        for path in self._files():
            if path.stem == name:
                meta, _ = split_frontmatter(path.read_text(errors="replace", encoding="utf-8"))
                return self._note(path, meta)
        return None

    def tree(self, include_hidden: bool = False) -> list[dict]:
        """Notes grouped under their hub, hubs first, study notes in module order. Groups the profile
        hides are left out unless include_hidden (setup shows them, to switch back on)."""
        groups: dict[str, dict] = {}
        for note in self.notes():
            if note.type and note.type in self.profile.hidden_types:
                continue
            key, label = note._group()
            g = groups.setdefault(key, {"key": key, "label": label, "hub": None, "notes": []})
            entry = {"name": note.name, "type": note.type or "note"}
            if note.is_hub:
                g["hub"] = note.name
                g["label"] = note.name
                g["title"] = note.title  # the course's full name, as its own note gives it
            else:
                g["notes"].append(entry)
        for g in groups.values():
            g["notes"].sort(key=lambda n: (n["type"] != "note", natural_key(n["name"])))
        hidden = set(self.profile.hidden_groups)
        shown = [g for g in groups.values() if include_hidden or g["key"] not in hidden]
        return sorted(shown, key=lambda g: (g["hub"] is None, natural_key(g["label"])))

    def read(self, name: str) -> dict | None:
        note = self.find(name)
        if note is None:
            return None
        meta, body = split_frontmatter(note.path.read_text(errors="replace", encoding="utf-8"))
        return {
            "name": note.name,
            "meta": _jsonable(meta),
            "body": body,
            "sections": sections(body, self.profile),
            "lectures": lectures(body, self.profile),
            "links": sorted(set(WIKILINK.findall(body))),
            "hub": note.is_hub,
        }


def _profile(p: Profile | None) -> Profile:
    return p or profile_mod.current() or Profile(vault="")


def sections(body: str, profile: Profile | None = None) -> list[dict]:
    """Top-level (##) and second-level (###) headings, with line counts so the UI can show size."""
    ignore = {s.lower() for s in _profile(profile).ignore_sections} | {"sources"}  # a note's list of links is never material
    out = []
    matches = list(HEADING.finditer(body))
    for i, m in enumerate(matches):
        level = len(m.group(1))
        end = next((n.start() for n in matches[i + 1 :] if len(n.group(1)) <= level), len(body))
        title = m.group(2)
        if title.lower() in ignore:
            continue
        out.append({"title": title, "level": level, "lines": body[m.start() : end].count("\n")})
    return out


def lectures(body: str, profile: Profile | None = None) -> list[str]:
    """The ## headings that each hold one lecture of a unit note ("L3 — AVL Tree Insert",
    "S7 — Service Scanning"). A note with fewer than two is a single lecture, not a unit."""
    p = _profile(profile)
    rx = p.lecture_re()
    found = [s["title"] for s in sections(body, p) if s["level"] == 2 and rx.match(s["title"])]
    return found if len(found) >= 2 else []


ANY_HEADING = re.compile(r"^(#{2,6})\s+(.+?)\s*$", re.M)


def hub_units(vault: Vault, body: str, hub: str = "") -> list[dict]:
    """The units a hub lists, each as the lessons it splits into, in order.

    A unit is a heading like "### Unit 1 — Kinematics" or "#### 2. Getting Started": every note
    linked under it (sub-headings included) is a lecture. With the profile's unit_folders, a hub's
    sub-folders are its units. Under a unit, a note that holds several lectures splits into one
    lesson per lecture. A hub with neither (a list of module notes, each holding its own lectures
    as ## L1, ## L2 …) is one unit, "All lessons" (flagged flat: the class has no units), with each
    module note as one lesson. (The patterns come from the profile.)"""
    files = {p.stem: p for p in vault._files()}
    unit_rx = vault.profile.unit_re()

    def note_lectures(name: str) -> list[str]:
        _, text = split_frontmatter(files[name].read_text(errors="replace", encoding="utf-8"))
        return lectures(text, vault.profile)

    def lessons_for(names: list[str]) -> list[dict]:
        out = []
        for name in names:
            parts = note_lectures(name)
            out += [{"note": name, "section": t} for t in parts] if parts else [{"note": name, "section": ""}]
        return out

    def linked(text: str) -> list[str]:
        # Obsidian links a note by name or by its path ("Course/Notes/Lesson 01"); both name the same note
        return [n for n in dict.fromkeys(link_name(l) for l in WIKILINK.findall(text)) if n in files]

    heads = list(ANY_HEADING.finditer(body))
    units = []
    for i, m in enumerate(heads):
        if not unit_rx.match(m.group(2)):
            continue
        level = len(m.group(1))
        end = next((n.start() for n in heads[i + 1 :] if len(n.group(1)) <= level), len(body))
        names = linked(body[m.end() : end])
        if names:
            units.append({"title": m.group(2), "lessons": lessons_for(names)})
    if not units and vault.profile.unit_folders and hub in files:
        home = files[hub].parent
        for sub in sorted((d for d in home.iterdir() if d.is_dir() and not d.name.startswith(".")), key=lambda d: natural_key(d.name)):
            names = sorted((n for n, f in files.items() if f.parent == sub and n != hub), key=natural_key)
            if names:
                units.append({"title": sub.name, "lessons": lessons_for(names)})
    if not units:
        # no units at all: the class is one unit, and each module note it links (a note holding
        # its own lectures) is one lesson. Linked notes that hold no lectures (a syllabus) stay out.
        modules = [name for name in linked(body) if name != hub and note_lectures(name)]
        if modules:
            units.append({"title": "All lessons", "flat": True, "lessons": [{"note": name, "section": ""} for name in modules]})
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


def strip_for_prompt(body: str, profile: Profile | None = None) -> str:
    """Drop the parts of a note that only matter inside Obsidian: embeds, and everything from a
    strip heading (e.g. "## Attachment") on."""
    for name in _profile(profile).strip_sections:
        body = re.sub(rf"^## {re.escape(name)}\b[\s\S]*$", "", body, flags=re.M)
    body = re.sub(r"!\[\[[^\]]+\]\]", "", body)
    return body.strip()


def material(body: str, section: str = "", teaches: list[str] = ()) -> str:
    """What a lesson teaches from: the lectures of its note it's for, else its section, else the whole note."""
    body = strip_for_prompt(body)
    if teaches:
        return "\n\n".join(extract_section(body, t) for t in teaches if any(m.group(2) == t for m in HEADING.finditer(body))) or body
    return extract_section(body, section) if section else body


def _jsonable(meta: dict) -> dict:
    return {k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in meta.items()}
