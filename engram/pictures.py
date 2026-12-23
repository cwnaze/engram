"""Answer choices as pictures. Some questions are answered by looking: which of these is a tree, which
graph grows fastest. Their choices carry one line each saying what to draw (web/ui/pics.js draws it); the
choice's words stay as its name, shown once the learner has answered. The words are the answer key too, so
nothing that shuffles, grades or schedules a question has to know about its picture."""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, model_validator

LANGUAGE = """\
tree 8(3(1,6),10(_,14))         children in brackets, left to right; _ a missing child; . a node with no name
graph a>b b>c c>a               a>b an arrow, a-b a plain link; "graph bare ..." hides the names; a@0,1 places a node
array 4 *8 2 _                  a row of cells; * marks one, _ is empty
bars 3 5 2 8                    a bar chart
plot x=-3..3; y=-1..9; x^2      a graph on axes. Its pieces, split by ";": a formula in x (add " dashed"), a curve
                                (cos(t), sin(t)) t=0..2*pi, dot 1,1, open 1,1 (a hole in a curve), arrow 0,0 2,1,
                                line 0,0 1,2 3,1, poly 0,0 4,0 2,3, area x^2 0..2 (under a curve), text 1,2 word
draw disc 0,0 2; hole 0,0 .1    the same pieces with no axes, for shapes and regions: also disc x,y r and hole x,y r
field -y, x                     a vector field's arrows
surface x^2-y^2                 z over the plane; or three formulas of u and v: surface cos(u), sin(u), v; u=0..2*pi; v=-1..1
Formulas are typed with * for every product, and with abs(), sqrt(), exp(), ln(), pi."""

WHEN = """\
Picture the choices when they're things a person tells apart by looking: shapes, structures, graphs, curves,
regions, fields, surfaces, arrangements. "Which of these is a tree?" is answered by looking at three drawings,
never by reading three descriptions. Keep words for reasons, definitions, claims, steps, numbers and formulas
the question is testing the learner's reading of. It's all of a question's choices or none. The right one must
be right as drawn, each wrong one must show its mistake, and nothing else may differ: same kind, same ranges,
about the same size, names only if the question needs them. The question has to read right with only the
pictures under it: "Which graph shows this?", never "Which statement is true?". The choice's words stay, naming
what its picture shows in at most 12 words; they appear after the answer."""

RULES = f"""\
PICTURES. {WHEN}
One line per picture:
{LANGUAGE}"""

JSON_RULES = RULES + """
Give such a question "pictures": [str], one line per choice in the same order. Leave it out of the others.
When an idea has a look, ask at least one question about it this way."""

SCRIPT_RULES = RULES + """
Under such an ask:, check: or again: line put its pictures, in its choices' order, split by |
pics: tree a(b,c) | graph a>b b>c c>a | graph a>c b>c"""

_NAMES = {"x", "y", "t", "u", "v", "pi", "e", "sin", "cos", "tan", "asin", "acos", "atan", "sinh", "cosh", "tanh", "exp", "ln", "log",
          "log2", "log10", "sqrt", "abs", "sign", "pow", "min", "max", "floor", "ceil"}
_PIECES = {"dot", "open", "arrow", "line", "poly", "disc", "hole", "field", "area", "dashed"}


def drawable(line: str) -> bool:
    """Whether a line is in the language. The drawing has the last word: it puts a question back in words
    when a picture won't draw."""
    m = re.match(r"^([a-z]+)\s+(\S.*)$", str(line).strip(), re.S)
    if not m or len(line) > 400:
        return False
    kind, body = m.groups()
    if kind == "tree":
        depth = 0
        for ch in body:
            depth += (ch == "(") - (ch == ")")
            if depth < 0:
                return False
        return depth == 0 and not re.search(r"\(\s*[,)]|,\s*[,)]|^\s*[(_]", body)
    if kind == "graph":
        words = re.sub(r"^bare\s+", "", body).split()
        return bool(words) and all(re.fullmatch(r"\w+(@-?[\d.]+,-?[\d.]+|<?[>-]\w+)?", w) for w in words)
    if kind == "array":
        return len(re.split(r"[\s,]+", body)) <= 12
    if kind == "bars":
        return all(re.fullmatch(r"\d*\.?\d+", v) for v in re.split(r"[\s,]+", body))
    if kind in ("plot", "draw", "field", "surface"):
        body = re.sub(r"(^|;)\s*text\s[^;]*", r"\1", body)
        names = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", body))
        return "\\" not in body and body.count("(") == body.count(")") and names <= _NAMES | (_PIECES if kind != "surface" else set())
    return False


def clean(pictures, choices) -> list[str]:
    """The pictures if they can stand in for the choices: one each, all drawable, no two alike. Else none."""
    got = [str(p or "").strip().strip("`") for p in pictures] if isinstance(pictures, list) else []
    alike = {re.sub(r"\s+", "", p) for p in got}
    ok = got and len(got) == len(choices or []) and len(alike) == len(got) and all(map(drawable, got))
    return got if ok else []


class Pictured(BaseModel):
    """A question with choices, which may be pictures."""
    pictures: list[str] = []  # one line per choice, in the same order; empty when they're words

    @model_validator(mode="before")
    @classmethod
    def _pictures(cls, data):
        if isinstance(data, dict) and data.get("pictures") is not None:
            data = {**data, "pictures": clean(data["pictures"], data.get("choices"))}
        elif isinstance(data, dict):
            data = {k: v for k, v in data.items() if k != "pictures"}
        return data


# ---------------------------------------------------------------- questions made before there were pictures

BACKFILL_SYSTEM = f"""\
You get multiple-choice questions, each with an id. Pick the ones whose choices should be pictures, and draw them.

{RULES}

The words of a question and its choices stay as they are, so draw exactly what each choice says, and skip a
question when that can't be drawn faithfully, when its words are what it's testing, or when a picture would
only decorate it. Most questions are left alone.
Reply with one JSON object and nothing else: {{"pictures": {{"<id>": [one line per choice, in order]}}}}"""


def _questions(lesson) -> list:
    out = []
    for sc in lesson.video.scenes if lesson.video else []:
        out += [b.predict for b in sc.beats if b.predict]
        out += [q for q in (sc.check, sc.check and sc.check.variant) if q]
    out += [sc.check for sc in lesson.visualize if sc.check]
    out += [st for ex in lesson.guided for st in ex.steps]
    return [q for q in [*out, *lesson.practice] if len(q.choices) > 1 and not q.pictures]


def backfill(sources: list, batch: int = 90) -> dict[int, int]:
    """Draw the choices of questions that already exist, in place. `sources` are lessons or exams. Returns
    {index of a source: how many of its questions now have pictures}, for the ones that changed."""
    from . import llm
    from .lessons import _ask_json

    todo = []
    for i, s in enumerate(sources):
        qs = _questions(s) if hasattr(s, "practice") else [q for sec in s.sections for q in sec.questions if len(q.choices) > 1 and not q.pictures]
        todo += [(i, q) for q in qs]
    parts = [{f"q{k}": pair for k, pair in enumerate(todo[at : at + batch], 1)} for at in range(0, len(todo), batch)]

    def ask(part: dict) -> dict:
        asked = {k: {"question": getattr(q, "question", None) or q.prompt, "choices": q.choices, "answer": q.answer} for k, (_, q) in part.items()}
        return _ask_json(BACKFILL_SYSTEM, json.dumps(asked, ensure_ascii=False), effort="medium", tier="bulk", step="pictures").get("pictures") or {}

    drawn: dict[int, int] = {}
    with ThreadPoolExecutor(3) as pool:
        for part, got in zip(parts, pool.map(llm.carry(ask), parts)):
            for k, lines in got.items():
                if k in part and (pics := clean(lines, part[k][1].choices)):
                    part[k][1].pictures = pics
                    drawn[part[k][0]] = drawn.get(part[k][0], 0) + 1
    return drawn


def save(source) -> None:
    """Save a lesson or exam whose questions changed (pictures, or clearer words), and its review cards with it.
    Its file keeps its date: lists show the newest first, and this isn't a new lesson."""
    import os

    from . import lessons, plans
    from .srs import srs

    lesson = hasattr(source, "practice")
    path = lessons.store.root / f"{source.id}.json" if lesson else plans.EXAMS / f"{source.id}.json"
    was = path.stat()
    if lesson:
        lessons.store.save(source)
    else:
        plans.import_exam(source)
    os.utime(path, (was.st_atime, was.st_mtime))
    if not lesson:
        return
    cards = [c.model_dump() for c in source.practice]
    for si, sc in enumerate(source.video.scenes if source.video else []):  # as server.answer_check makes them
        for ck, end in ((sc.check, ""), (sc.check and sc.check.variant, "-v")):
            if ck:
                cards.append({"id": f"{source.id}-check-{si}{end}", "type": "mcq", "prompt": ck.question, "choices": ck.choices,
                              "pictures": ck.pictures, "answer": ck.answer, "explanation": ck.explanation})
    srs.update_card_data(cards)
