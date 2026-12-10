"""First-run setup: work out how a vault is organized so engram can index it.

The scan reads structure only (folder names, frontmatter keys and values, heading titles and their
patterns, filenames, and which notes link to many others), never note text, so it stays small,
cheap to send to Claude, and doesn't ship anyone's notes around. Claude turns the scan into a vault
profile; without Claude, heuristics do. preview() shows what a profile would make of the vault, so
the person can check it before engram uses it.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import llm
from .profile import LECTURE, UNIT, Profile
from .vault import ANY_HEADING, WIKILINK, Vault, hub_units, lectures, link_name, natural_key, split_frontmatter

NOISE_DIRS = {"attachments", "attachment", "assets", "templates", "template", "daily", "journal",
              "daily notes", "excalidraw", "archive", "_archive", "trash", "media", "images", "files"}
HUB_WORDS = {"hub", "moc", "index", "map", "overview", "home"}
HIDE_WORDS = {"daily", "journal", "template", "credentials", "secret"}
# frontmatter keys that name what a note belongs to ("module"/"unit"/"chapter" are structure inside
# a course, not groups of their own)
GROUP_WORDS = ["course", "class", "subject", "certification", "cert", "project", "topic", "client", "area"]


def _pattern(text: str) -> str:
    """A heading or filename reduced to its shape: "L3 — AVL Insert" -> "LN —", "Unit 2: Energy" -> "Unit N:"."""
    head = re.split(r"\s[—–-]\s|:\s|\.\s", text, maxsplit=1)[0] if re.search(r"\d", text[:12]) else text.split(" ")[0]
    return re.sub(r"\d+", "N", head).strip()[:30]


def _short(v) -> str:
    if isinstance(v, list):
        v = ", ".join(map(str, v[:3]))
    return str(v)[:40]


def scan(root: Path) -> dict:
    """The vault's structure, without note text."""
    files = []
    for path in root.rglob("*.md"):
        rel = path.relative_to(root)
        if any(p.startswith(".") for p in rel.parts[:-1]):
            continue
        files.append((path, rel))
    folders: Counter = Counter()
    sub: dict[str, Counter] = defaultdict(Counter)
    keys: Counter = Counter()
    values: dict[str, Counter] = defaultdict(Counter)
    tags: Counter = Counter()
    heads = {2: Counter(), 3: Counter(), 4: Counter()}
    head_examples: dict[str, str] = {}
    names: Counter = Counter()
    lecture_notes = 0
    folder_notes = 0
    hubs = []
    stems = {p.stem for p, _ in files}
    lecture_rx = re.compile(LECTURE, re.I)
    for path, rel in files:
        top = rel.parts[0] if len(rel.parts) > 1 else "(root)"
        folders[top] += 1
        if len(rel.parts) > 2:
            sub[top][rel.parts[1]] += 1
        if path.parent.name == path.stem:
            folder_notes += 1
        names[_pattern(path.stem)] += 1
        try:
            text = path.read_text(errors="replace", encoding="utf-8")
        except OSError:
            continue
        meta, body = split_frontmatter(text)
        for k, v in meta.items():
            keys[k] += 1
            if isinstance(v, (str, int, float)) or (isinstance(v, list) and v and isinstance(v[0], str)):
                values[k][_short(v)] += 1
            if k == "tags":
                for t in v if isinstance(v, list) else [v]:
                    tags[str(t)[:30]] += 1
        level2 = []
        for m in ANY_HEADING.finditer(body):
            level = len(m.group(1))
            if level in heads:
                pat = _pattern(m.group(2))
                heads[level][pat] += 1
                head_examples.setdefault(f"{level}:{pat}", m.group(2)[:60])
            if level == 2:
                level2.append(m.group(2))
        if sum(1 for t in level2 if lecture_rx.match(t)) >= 2:
            lecture_notes += 1
        links = [link_name(l) for l in WIKILINK.findall(body)]
        resolved = [l for l in dict.fromkeys(links) if l in stems]
        if len(resolved) >= 4:
            outline = []
            for m in ANY_HEADING.finditer(body):
                seg_end = next((n.start() for n in ANY_HEADING.finditer(body, m.end())), len(body))
                n_links = len([l for l in WIKILINK.findall(body[m.end():seg_end]) if link_name(l) in stems])
                outline.append(f"{'#' * len(m.group(1))} {m.group(2)[:60]}" + (f"  [{n_links} links]" if n_links else ""))
            hubs.append({"name": path.stem, "folder": "/".join(rel.parts[:-1]) or "(root)", "links": len(resolved),
                         "frontmatter": {k: _short(v) for k, v in list(meta.items())[:8]}, "outline": outline[:40]})
    hubs.sort(key=lambda h: -h["links"])
    return {
        "notes": len(files),
        "folders": [{"folder": f, "notes": n, "subfolders": dict(sub[f].most_common(12))} for f, n in folders.most_common(25)],
        "frontmatter": [{"key": k, "notes": n, "distinct": len(values[k]),
                         "top": dict(values[k].most_common(40 if k in ("type", "kind", "category") else 12))}
                        for k, n in keys.most_common(30)],
        "tags": dict(tags.most_common(20)),
        "headings": {f"h{lvl}": [{"pattern": p, "count": n, "example": head_examples.get(f"{lvl}:{p}", "")}
                                 for p, n in c.most_common(25)] for lvl, c in heads.items()},
        "filenames": dict(names.most_common(25)),
        "notes_with_lecture_headings": lecture_notes,
        "folder_notes": folder_notes,
        "link_hubs": hubs[:15],
    }


def heuristic(root: Path, s: dict) -> Profile:
    """A profile from the scan alone, used when Claude isn't available (and as Claude's starting point)."""
    p = Profile(vault=str(root), source="heuristic")
    p.skip_dirs = [f["folder"] for f in s["folders"] if f["folder"].lower() in NOISE_DIRS]
    fm = {f["key"]: f for f in s["frontmatter"]}
    p.type_key = next((k for k in ("type", "kind", "category") if k in fm), "type")
    kinds = {v.lower(): v for v in fm.get(p.type_key, {}).get("top", {})}
    p.hub_types = [kinds[w] for w in kinds if w in HUB_WORDS]
    p.hidden_types = [kinds[w] for w in kinds if w in HIDE_WORDS]
    p.folder_hubs = s["folder_notes"] >= 2
    usable = [k for k in GROUP_WORDS if k in fm and fm[k]["distinct"] <= 60 and k != "area"]
    p.group_keys = usable
    p.group_fallback = "area" if "area" in fm else "folder"
    if not usable and "area" not in fm:
        p.group_fallback = "folder"
    # sub-folders as units only matter for hubs without unit headings, so it's safe to allow
    p.unit_folders = any(f["subfolders"] for f in s["folders"])
    return p


PROFILE_SYSTEM = f"""\
You set up engram, a study app, for a person's Obsidian vault. engram turns notes into lessons and
groups them the way the vault does: notes group into courses/projects; a group can have a hub note
that lists its units; a unit is a run of lecture notes, or one note whose ## headings are lectures.

You get a structure-only scan of the vault (folders, frontmatter keys with their common values,
heading patterns with digits shown as N, filename patterns, and the notes that link to many others
with their heading outlines) and a heuristic first guess. Return the profile that indexes this
vault best. Fields:
- skip_dirs: top-level folders that aren't study material (attachments, templates, daily notes)
- type_key: the frontmatter key that says what kind of note it is ("" if none)
- hub_types: values of type_key that mark a hub/index/MOC note ([] if none)
- hidden_types: values of type_key never shown (daily notes, credentials, templates)
- folder_hubs: true when hubs are folder notes (a note named like its folder)
- group_keys: frontmatter keys whose value names the course/project a note belongs to, in priority order
- group_fallback: another frontmatter key, or "folder" to group by top-level folder
- lecture_heading: a Python regex (matched at the start of a ## heading, case-insensitive) for
  headings that each hold one lecture inside a note; default {LECTURE!r}
- unit_heading: a regex for headings in a hub that each start a unit (the notes linked under it are
  the unit's lectures); default {UNIT!r}
- unit_folders: true when a hub's units are its sub-folders rather than headings
- ignore_sections: heading titles (lowercase) that aren't material, e.g. related, references
- strip_sections: ## headings to drop from text sent to Claude along with everything after them
- explanation: two or three plain sentences to the person on how their vault is organized and how
  engram will read it (what a group is, what a hub is, how units and lectures are found)
Prefer the defaults when the vault fits them. Keep regexes simple and anchored with ^.
Reply with one JSON object with exactly those fields and nothing else."""


def infer(root: Path, use_claude: bool = True) -> tuple[Profile, dict]:
    """Scan the vault and return (profile, scan). Falls back to heuristics if Claude fails."""
    s = scan(root)
    guess = heuristic(root, s)
    if not use_claude or llm.backend_name() == "none":
        return guess, s
    from .lessons import _ask_json

    prompt = ("Vault scan:\n" + json.dumps(s, ensure_ascii=False) +
              "\n\nHeuristic guess:\n" + guess.model_dump_json(exclude={"vault", "source", "explanation"}))
    try:
        data = _ask_json(PROFILE_SYSTEM, prompt, effort="medium", tier="light", step="profile")
        p = Profile.model_validate({**guess.model_dump(), **{k: v for k, v in data.items() if k in Profile.model_fields},
                                    "vault": str(root), "source": "claude"})
        return p, s
    except llm.LimitError:
        raise
    except Exception as e:  # a bad reply or no Claude: the heuristic profile still works
        guess.explanation = f"(Claude couldn't analyze the vault: {str(e)[:120]}. These rules come from simple heuristics.)"
        return guess, s


def preview(p: Profile, max_groups: int = 200) -> dict:
    """What engram would show with this profile (groups, hubs, units, lecture splits), every group
    included or not, and what the setup screen's controls offer: the vault's top-level folders, its
    frontmatter keys and note types, and headings the unit and lecture patterns match."""
    v = Vault(profile=p)
    hidden = set(p.hidden_groups)
    tree = v.tree(include_hidden=True)
    groups = []
    for g in tree[:max_groups]:
        entry = {"key": g["key"], "label": g["label"], "hub": g["hub"], "notes": len(g["notes"]) + (1 if g["hub"] else 0),
                 "hidden": g["key"] in hidden, "units": []}
        if g["hub"]:
            note = v.read(g["hub"])
            for u in hub_units(v, note["body"], g["hub"]):
                entry["units"].append({"title": u["title"], "lessons": len(u["lessons"])})
        groups.append(entry)
    shown = [g for g in groups if not g["hidden"]]
    keys: Counter = Counter()
    types: Counter = Counter()
    lecture_ex: list[str] = []
    unit_ex: list[str] = []
    split = 0
    lecture_rx, unit_rx = p.lecture_re(), p.unit_re()
    for n in v.notes():
        meta, body = split_frontmatter(n.path.read_text(errors="replace", encoding="utf-8"))
        keys.update(k for k in meta if isinstance(k, str))
        if p.type_key and isinstance(meta.get(p.type_key), str):
            types[meta[p.type_key]] += 1
        if n.group in hidden:
            continue
        split += bool(lectures(body, p))
        for m in ANY_HEADING.finditer(body):
            title = m.group(2).strip()
            if len(m.group(1)) == 2 and len(lecture_ex) < 6 and lecture_rx.match(title) and title not in lecture_ex:
                lecture_ex.append(title[:48])
            if n.is_hub and len(unit_ex) < 6 and unit_rx.match(title) and title not in unit_ex:
                unit_ex.append(title[:48])
    folders: Counter = Counter()
    for path in p.root.rglob("*.md"):
        rel = path.relative_to(p.root)
        if len(rel.parts) > 1 and not rel.parts[0].startswith("."):
            folders[rel.parts[0]] += 1
    return {
        "notes": sum(g["notes"] for g in shown),
        "groups": len(shown),
        "hubs": sum(1 for g in shown if g["hub"]),
        "units": sum(len(g["units"]) for g in shown),
        "lecture_notes": split,
        "list": sorted(groups, key=lambda g: (g["hub"] is None, natural_key(g["label"]))),
        "folders": [{"name": f, "notes": c} for f, c in sorted(folders.items(), key=lambda x: natural_key(x[0]))],
        "keys": [{"key": k, "notes": c} for k, c in keys.most_common(30)],
        "types": [{"value": t, "notes": c} for t, c in types.most_common(30)],
        "lecture_examples": lecture_ex,
        "unit_examples": unit_ex,
    }


def known_vaults() -> list[str]:
    """Vaults Obsidian has opened on this machine, so setup can offer them instead of a blank field."""
    out = []
    for cfg in (Path.home() / "Library/Application Support/obsidian/obsidian.json",
                Path.home() / ".config/obsidian/obsidian.json",
                Path.home() / "AppData/Roaming/obsidian/obsidian.json"):
        try:
            data = json.loads(cfg.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for v in (data.get("vaults") or {}).values():
            path = v.get("path") if isinstance(v, dict) else None
            if path and Path(path).is_dir() and path not in out:
                out.append(path)
    return out
