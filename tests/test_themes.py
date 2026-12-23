"""Every theme keeps its video readable: text on the ground, and the four concept colors (which
carry meaning across a lesson) readable and clearly different from each other. And every theme keeps
the app around it readable: its text, its buttons, and the marks for right and wrong."""
import itertools
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"
CSS = "\n".join((WEB / f).read_text(encoding="utf-8") for f in ("app.css", "film.css"))  # Atlas's video palette is in film.css
THEMES = ("atlas", "night", "paper", "chalkboard", "blueprint", "notebook", "studio", "warm")


def _vars(block: str) -> dict[str, str]:
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


MODES = ("light", "dark")
CASES = [(t, m) for t in THEMES for m in MODES]


def _blocks(selector: str) -> dict[str, str]:
    out = {}
    for block in re.findall(re.escape(selector) + r" \{[^}]*\}", CSS):
        out.update(_vars(block))
    return out


def palette(theme: str, mode: str) -> dict[str, str]:
    """A theme's colors in a mode, the app's and the videos': the base palette (Paper light), the base dark palette for
    dark mode, then the theme's own block for that mode. Paper has no block of its own."""
    base = _blocks(":root")
    if mode == "dark":
        base = {**base, **_blocks(':root[data-theme="dark"]')}
    if theme == "paper":
        return base
    own = _blocks(f':root[data-vtheme="{theme}"][data-theme="{mode}"]')
    assert own, f"no {mode} block for theme {theme}"
    return {**base, **own}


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


@pytest.mark.parametrize("theme,mode", CASES)
def test_theme_is_readable(theme, mode):
    p = palette(theme, mode)
    for ground in (p["--m-bg-a"], p["--m-bg-b"]):
        assert contrast(p["--m-ink"], ground) >= 7, f"{theme} {mode}: ink on {ground}"
        assert contrast(p["--m-muted"], ground) >= 4.5, f"{theme} {mode}: muted text on {ground}"
        # concept colors mark large canvas type and strokes: WCAG's 3:1 for large text and graphics
        for c in ("--m-c1", "--m-c2", "--m-c3", "--m-c4"):
            assert contrast(p[c], ground) >= 3, f"{theme} {mode}: {c} {p[c]} on {ground} is {contrast(p[c], ground):.2f}"


@pytest.mark.parametrize("theme,mode", CASES)
def test_concept_colors_are_distinct(theme, mode):
    p = palette(theme, mode)
    for a, b in itertools.combinations(("--m-c1", "--m-c2", "--m-c3", "--m-c4"), 2):
        assert distance(p[a], p[b]) >= 30, f"{theme} {mode}: {a} and {b} look alike ({distance(p[a], p[b]):.0f})"


@pytest.mark.parametrize("theme,mode", CASES)
def test_app_is_readable(theme, mode):
    p = palette(theme, mode)
    for ground in (p["--paper"], p["--paper-2"], p["--card"]):
        for text in ("--ink", "--ink-2"):
            assert contrast(p[text], ground) >= 4.5, f"{theme} {mode}: {text} on {ground} is {contrast(p[text], ground):.2f}"
        # faint text (counts, crumbs, placeholders), and the words that say right or wrong
        for text in ("--ink-3", "--teal", "--bad"):
            assert contrast(p[text], ground) >= 4.5, f"{theme} {mode}: {text} on {ground} is {contrast(p[text], ground):.2f}"
        assert contrast(p["--accent"], ground) >= 3, f"{theme} {mode}: the accent on {ground}"
    assert contrast(p["--accent-ink"], p["--accent"]) >= 4.5, f"{theme} {mode}: a primary button's label"


def test_every_theme_in_the_menu_is_checked():
    menu = re.search(r"export const THEMES = \{(.*?)\n\};", (WEB / "util.js").read_text(encoding="utf-8"), re.S).group(1)
    assert tuple(re.findall(r"^  (\w+):", menu, re.M)) and set(re.findall(r"^  (\w+):", menu, re.M)) == set(THEMES)
