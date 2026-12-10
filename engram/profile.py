"""The vault profile: where the vault is and how its notes are organized.

engram indexes a vault by a handful of conventions: how notes group into courses or projects, which
notes are hubs, which headings in a hub mark units, and which headings in a note mark lectures.
Setup (engram/analyze.py) infers them from the vault's structure; this module holds the result in
data/vault.json. Without that file, an install that already points at a vault (ENGRAM_VAULT, or the
default location) keeps the conventions engram was built around, so nothing changes for it.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from pydantic import BaseModel, field_validator

from .config import DEFAULT_VAULT, settings

PATH = settings.data / "vault.json"

LECTURE = r"^(?:L|S|Lecture|Lesson|Section)\s*\d+\b"
UNIT = r"^(?:(?:Unit|Module|Chapter|Part|Week)\s*\d+|\d+\.\s)"


class Profile(BaseModel):
    vault: str
    # folders never indexed (dot-folders always are skipped)
    skip_dirs: list[str] = ["Attachments", "Templates", "Daily"]
    # frontmatter key holding a note's kind, and the kinds that matter
    type_key: str = "type"
    hub_types: list[str] = ["hub"]
    hidden_types: list[str] = ["daily", "credentials"]
    # a note named like its folder is that folder's hub (folder-note vaults)
    folder_hubs: bool = False
    # how notes group in the sidebar: the first of these frontmatter keys a note has, else the
    # fallback, which is another frontmatter key or "folder" (the note's top-level folder)
    group_keys: list[str] = ["course", "certification", "topic", "project", "client"]
    group_fallback: str = "area"
    # groups (by key) left out of engram: not in the sidebar, not offered for lessons
    hidden_groups: list[str] = []
    # ## headings inside a note that each hold one lecture (a note with two or more is a unit)
    lecture_heading: str = LECTURE
    # headings in a hub that each start a unit (the notes linked under one make up the unit)
    unit_heading: str = UNIT
    # with no unit headings, each sub-folder of the hub's folder is a unit
    unit_folders: bool = False
    # headings that aren't material: left out of section lists, and (strip) out of prompts
    ignore_sections: list[str] = ["related", "attachment", "formulas"]
    strip_sections: list[str] = ["Attachment"]
    # how this profile was made, for the setup screen
    source: str = "default"
    explanation: str = ""

    @field_validator("lecture_heading", "unit_heading")
    @classmethod
    def _regex(cls, v: str) -> str:
        re.compile(v)
        return v

    @field_validator("group_fallback")
    @classmethod
    def _fallback(cls, v: str) -> str:
        return v.strip() or "folder"

    @property
    def root(self) -> Path:
        return Path(self.vault).expanduser()

    def lecture_re(self) -> re.Pattern:
        return re.compile(self.lecture_heading, re.I)

    def unit_re(self) -> re.Pattern:
        return re.compile(self.unit_heading, re.I)


_cache: dict = {}


def current() -> Profile | None:
    """The saved profile; else the built-in conventions for a vault that's already configured;
    None when there's no vault yet (setup runs)."""
    if "p" in _cache:
        return _cache["p"]
    p = None
    if PATH.exists():
        try:
            p = Profile.model_validate_json(PATH.read_text(encoding="utf-8"))
        except ValueError:
            p = None
    if p is None:
        env = os.environ.get("ENGRAM_VAULT", "").strip()
        root = Path(env).expanduser() if env else DEFAULT_VAULT
        if root.is_dir():
            p = Profile(vault=str(root))
    _cache["p"] = p
    return p


def save(p: Profile) -> Profile:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(p.model_dump_json(indent=2), encoding="utf-8")
    tmp.replace(PATH)
    _cache.clear()
    return p


def reset_cache() -> None:
    _cache.clear()


def vault_path() -> Path | None:
    p = current()
    return p.root if p else None
