"""Every theme keeps its video readable: text on the ground, and the four concept colors (which
carry meaning across a lesson) readable and clearly different from each other."""
import itertools
import re
from pathlib import Path

import pytest

CSS = (Path(__file__).resolve().parent.parent / "web" / "app.css").read_text(encoding="utf-8")
THEMES = ("night", "paper", "chalkboard", "blueprint", "notebook", "studio")


def _vars(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--m-[\w-]+):\s*([^;]+);", block))


def palette(theme: str) -> dict[str, str]:
    """A theme's video colors: Paper is the base palette (light app); the rest are their own block."""
    base = _vars(re.search(r":root \{[^}]*--m-bg-a[^}]*\}", CSS).group(0))
    if theme == "paper":
        return base
    block = re.search(r':root\[data-vtheme="%s"\] \{[^}]*\}' % theme, CSS)
    assert block, f"no block for theme {theme}"
    return {**base, **_vars(block.group(0))}


def _rgb(hex_: str) -> tuple[float, float, float]:
    h = hex_.strip().lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _lum(c) -> float:
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(_rgb(a)), _lum(_rgb(b))), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _lab(hex_: str):
    r, g, b = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in _rgb(hex_)]
    x, y, z = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, 0.2126 * r + 0.7152 * g + 0.0722 * b, (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
    f = lambda t: t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116
    return 116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))


def distance(a: str, b: str) -> float:
    return sum((p - q) ** 2 for p, q in zip(_lab(a), _lab(b))) ** 0.5


@pytest.mark.parametrize("theme", THEMES)
def test_theme_is_readable(theme):
    p = palette(theme)
    for ground in (p["--m-bg-a"], p["--m-bg-b"]):
        assert contrast(p["--m-ink"], ground) >= 7, f"{theme}: ink on {ground}"
        assert contrast(p["--m-muted"], ground) >= 4.5, f"{theme}: muted text on {ground}"
        # concept colors mark large canvas type and strokes: WCAG's 3:1 for large text and graphics
        for c in ("--m-c1", "--m-c2", "--m-c3", "--m-c4"):
            assert contrast(p[c], ground) >= 3, f"{theme}: {c} {p[c]} on {ground} is {contrast(p[c], ground):.2f}"


@pytest.mark.parametrize("theme", THEMES)
def test_concept_colors_are_distinct(theme):
    p = palette(theme)
    for a, b in itertools.combinations(("--m-c1", "--m-c2", "--m-c3", "--m-c4"), 2):
        assert distance(p[a], p[b]) >= 30, f"{theme}: {a} and {b} look alike ({distance(p[a], p[b]):.0f})"
