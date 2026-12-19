"""Pictures for the videos: the Lucide icon set (lucide.dev, ISC license; the icons derived from
Feather are MIT), one consistent line weight, drawn by the engine as an "icon" object. A storyboard
draws the thing the narration names (a clock face, a coin, a lock) instead of a box with its name
in it, and each picture can carry its own sound (engram/sfx.py ICON_SOUNDS): visual and audio
reinforcement of the same idea.

`python -m engram.icons build <lucide-static package folder>` writes web/icons.js (the drawings,
for the engine) and engram/icons.json (each icon's name and search tags, for the verifier).
"""

from __future__ import annotations

import difflib
import json
import shutil
from functools import lru_cache
from pathlib import Path

from .config import ROOT

DATA = ROOT / "engram" / "icons.json"
WEB = ROOT / "web" / "icons.js"

# The icons the storyboard prompt suggests by name: concrete things a lesson tends to talk about.
# Any Lucide icon name works; these are the ones worth reaching for first.
SUGGESTED = [
    # time
    "clock", "alarm-clock", "timer", "hourglass", "calendar", "watch",
    # money and trade
    "coins", "dollar-sign", "banknote", "wallet", "credit-card", "piggy-bank", "shopping-cart", "receipt", "scale", "store",
    # security
    "lock", "lock-open", "key", "shield", "shield-check", "fingerprint-pattern", "eye", "eye-off",
    # computing
    "cpu", "server", "database", "hard-drive", "memory-stick", "monitor", "laptop", "smartphone", "keyboard", "mouse-pointer",
    "terminal", "code", "bug", "cloud", "wifi", "globe", "network", "router", "file", "file-text", "folder", "image", "camera",
    # people and communication
    "user", "users", "mail", "message-circle", "phone", "send", "bell", "megaphone", "inbox",
    # ideas and results
    "lightbulb", "brain", "sparkles", "star", "trophy", "award", "flag", "target", "check", "x", "circle-check", "circle-x",
    "thumbs-up", "thumbs-down", "heart", "zap", "flame", "rocket",
    # reading and writing
    "book", "book-open", "notebook", "pencil", "pen", "scroll", "newspaper", "library", "graduation-cap", "clipboard",
    # tools and machines
    "wrench", "hammer", "settings", "cog", "gauge", "magnet", "plug", "battery", "battery-charging", "power",
    # places and travel
    "house", "building", "factory", "school", "map", "map-pin", "compass", "car", "truck", "plane", "ship", "train-front",
    # nature and science
    "sun", "moon", "cloud-rain", "snowflake", "droplet", "leaf", "tree-pine", "flower", "mountain", "waves-horizontal", "wind",
    "atom", "flask-conical", "microscope", "dna", "telescope", "thermometer", "activity", "heart-pulse", "pill", "apple",
    # everyday objects
    "package", "gift", "box", "trash", "scissors", "paperclip", "link", "ruler", "dice-5", "puzzle", "keyboard-music", "palette",
    "shopping-bag", "cup-soda", "utensils", "door-open", "door-closed", "lamp", "ticket", "search", "list-filter", "layers",
    "list", "table", "chart-bar", "chart-line", "chart-pie", "trending-up", "trending-down", "arrow-right-left", "repeat",
    "shuffle", "split", "merge", "infinity", "sigma", "calculator", "hash", "percent",
]


@lru_cache(maxsize=1)
def catalog() -> dict[str, list[str]]:
    """Every icon's name and its search tags."""
    return json.loads(DATA.read_text(encoding="utf-8"))


def exists(name: str) -> bool:
    return name in catalog()


def suggest(name: str, n: int = 4) -> list[str]:
    """Icons for a name that isn't one: those tagged with its words first (the suggested ones
    ahead), then close spellings."""
    words = set(name.replace("_", "-").split("-"))
    tagged = [k for k, tags in catalog().items() if words & set(tags) or words & set(k.split("-"))]
    tagged.sort(key=lambda k: (k not in SUGGESTED, len(k)))
    close = [k for k in difflib.get_close_matches(name, list(catalog()), n=n, cutoff=0.6) if k not in tagged]
    return (tagged + close)[:n]


def build(package: Path) -> None:
    """Write web/icons.js and engram/icons.json from a lucide-static package folder."""
    nodes = json.loads((package / "icon-nodes.json").read_text(encoding="utf-8"))
    tags = json.loads((package / "tags.json").read_text(encoding="utf-8"))
    drawn = {name: [[tag, {k: v for k, v in attrs.items() if k != "key"}] for tag, attrs in parts]
             for name, parts in sorted(nodes.items())}
    missing = [s for s in SUGGESTED if s not in drawn]
    if missing:
        raise ValueError(f"suggested icons missing from Lucide: {', '.join(missing)}")
    WEB.write_text(
        "// Lucide icons (lucide.dev; ISC license, Feather-derived icons MIT: see icons-LICENSE.txt), each\n"
        "// as [tag, attributes] parts on a 24x24 grid, stroked. Written by `python -m engram.icons build`.\n"
        "export const ICONS = " + json.dumps(drawn, separators=(",", ":")) + ";\n", encoding="utf-8")
    DATA.write_text(json.dumps({name: tags.get(name, []) for name in drawn}, separators=(",", ":")), encoding="utf-8")
    shutil.copy(package / "LICENSE", ROOT / "web" / "icons-LICENSE.txt")
    catalog.cache_clear()


if __name__ == "__main__":
    import sys

    if sys.argv[1:2] == ["build"] and len(sys.argv) == 3:
        build(Path(sys.argv[2]).expanduser())
    print(f"{len(catalog())} icons")
