"""The lesson format. One lesson = three phases: visualize, guided, practice.

Visuals are kept loose (a `kind` plus fields) on purpose: the renderer ignores what it doesn't
know, so a slightly-off field from the model degrades one animation instead of failing the lesson.
"""

from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .pictures import Pictured

VisualKind = Literal["title", "text", "list", "equation", "code", "array", "tree", "graph", "compare", "callout"]


class Visual(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: VisualKind
    # A visual with the same ref as one already on stage updates it in place (nodes move,
    # cells change, highlights shift) instead of adding a new element. This is how
    # algorithms get animated step by step.
    ref: Optional[str] = None


class Cue(BaseModel):
    """Something that happens on stage at the moment the narration says a phrase."""
    at: str  # a phrase copied exactly from the beat's narration; the cue fires when it's spoken
    # focus: spotlight `items` of visual `ref`. reveal: list items appear as they're named.
    # show: `visual` enters the stage, or updates the visual with the same ref (nodes move, cells change).
    style: Literal["focus", "reveal", "show"] = "focus"
    ref: str = ""
    # what inside it: node ids (tree/graph), cell indices or pointer names (array), item indices
    # (list, 0-based), line numbers (code), "left"/"right" (compare). Empty means the whole visual.
    items: list[str | int] = []
    visual: Optional["Visual"] = None


Cue.model_rebuild()


class Beat(BaseModel):
    narration: str
    visual: Optional[Visual] = None
    clear: bool = False
    cues: list[Cue] = []


class SceneCheck(Pictured):
    """A quick multiple-choice question shown when a scene ends, to confirm it landed."""
    question: str
    choices: list[str] = Field(min_length=2)
    answer: str  # exact text of the correct choice
    explanation: str = ""
    # a second question on the same idea, asked after a miss and a replay of the scene's key part
    # (a new question is retrieval; the same one again is only recognition)
    variant: Optional["SceneCheck"] = None


SceneCheck.model_rebuild()


class Scene(BaseModel):
    heading: str
    beats: list[Beat] = Field(min_length=1)
    check: Optional[SceneCheck] = None


class GuidedStep(Pictured):
    instruction: str  # what the guide says before the learner acts
    question: str
    answer_type: Literal["mcq", "numeric", "short"]
    choices: list[str] = []
    answer: str
    hints: list[str] = []
    explanation: str
    visual: Optional[Visual] = None


class GuidedExercise(BaseModel):
    title: str
    setup: str  # the problem statement, read aloud
    visual: Optional[Visual] = None
    steps: list[GuidedStep] = Field(min_length=1)


class Card(Pictured):
    id: str = ""
    type: Literal["mcq", "numeric", "short"]
    prompt: str
    choices: list[str] = []
    answer: str
    explanation: str = ""


class Predict(Pictured):
    """The learner works the answer out before a scene's reveal: the player pauses after the beat that
    carries it and asks. No feedback then; the reveal is the feedback."""
    prompt: str
    # 2-4 options, one of them the natural wrong idea; empty means the answer is typed
    choices: list[str] = []
    # the exact text of the right choice, or what a typed answer should be: a number, which is marked, or one
    # to three words, shown beside what was typed (older lessons have typed questions with no answer)
    answer: str = ""


class MotionBeat(BaseModel):
    """One idea, usually one sentence. Actions are engine instructions anchored to words
    (see web/motion.js); they stay loosely typed so the verifier, not the parser, judges them."""
    model_config = ConfigDict(extra="allow")
    narration: str
    # what the voice reads when it differs from the caption ("Ay reflects…" for "A reflects…");
    # always the same word count as narration, so word timings line up with the caption
    say: str = ""
    teach: str = ""  # what is being taught during this beat (the verification table's column)
    plan: str = ""  # the motion plan: what builds, transforms, highlights, and on which word
    actions: list[dict] = []
    # how the line is read aloud (script.DELIVERY); voices that can't act on it ignore it
    delivery: str = ""
    # set on the beat that asks the scene's key question out loud, before its payoff
    predict: Optional[Predict] = None


class MotionScene(BaseModel):
    heading: str
    # short: the one scene of a vertical short (see engram/shorts.py)
    kind: Literal["hook", "concept", "recap", "short"] = "concept"
    beats: list[MotionBeat] = Field(min_length=1)
    check: Optional[SceneCheck] = None
    # the ~5-6 minute part this scene belongs to (1-based; 0: not planned, engram/parts.py groups it)
    part: int = 0
    # a concept scene's natural wrong idea, stated so it sounds right: the scene shows it, then breaks it
    misconception: str = ""
    # where it's staged when the camera tilts (web/stage3d.js SETS): table, space, field, city, stage
    set: str = ""


class Part(BaseModel):
    """A ~5-6 minute stretch of a video (2-3 concept scenes). The player stops after each part for a
    short cumulative quiz, the part's key frames, and a self-explanation prompt."""
    title: str = ""
    prompt: str = ""  # the self-explanation question: "In a sentence or two, why does ...?"
    rubric: str = ""  # what a good answer says, for the grader


_LISTED = re.compile(r'\["([^"\[\]]*\s[^"\[\]]*)"\]')
_SAID = re.compile(r"\{([^{}|\s][^{}|]*)\|([A-Za-z][A-Za-z' -]*)\}")


def _shown_words(scenes: list[MotionScene]) -> None:
    """"{O(n)|O-of-n}" is how a script tells the voice to say a symbol. On screen it's the symbol alone: a label
    written that way showed its braces. (A set, "{x|x is even}", names the same letter on both sides and stays.) In place."""
    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return _SAID.sub(lambda m: m[0] if m[1].isalpha() else m[1], v) if isinstance(v, str) and "|" in v else v

    for sc in scenes:
        for b in sc.beats:
            b.actions = [clean(a) for a in b.actions]
            # words quoted as a one-item list ('inside ["has a man."]') showed the brackets in the captions
            b.narration, b.say = _LISTED.sub(r'"\1"', b.narration), _LISTED.sub(r'"\1"', b.say)


def _tree_names(scenes: list[MotionScene]) -> None:
    """The engine knows a tree's nodes by their own ids ("a"). A script that says "t.a", the way an equation's
    parts are named, pointed at nothing: the pointer walking the tree never showed, and one node's highlight lit
    the whole tree. Every such name becomes the node's own. In place."""
    acts = [a for sc in scenes for b in sc.beats for a in b.actions if isinstance(a, dict)]
    objs = {id(a): [o for o in [a.get("obj"), *(a.get("objs") or [])] if isinstance(o, dict)] for a in acts}
    nodes: dict[str, set[str]] = {}

    def walk(tree, node):
        if isinstance(node, dict):
            nodes.setdefault(str(tree), set()).add(str(node.get("id", node.get("label"))))
            for c in node.get("children") or []:
                walk(tree, c)

    for a in acts:
        for o in objs[id(a)]:
            if o.get("type") == "tree":
                walk(o.get("id"), o.get("root"))
        if a.get("do") == "relayout":
            walk(a.get("id"), a.get("root"))
    if not nodes:
        return

    def own(tree, n):  # a node renamed for its scene is "a_9" (video.scope_ids)
        return n if n in nodes[tree] else next((x for x in sorted(nodes[tree]) if x.startswith(f"{n}_") and x[len(n) + 1:].isdigit()), None)

    def name(v):
        tree, dot, part = v.partition(".") if isinstance(v, str) else ("", "", "")
        if not dot or tree not in nodes:
            return v
        if whole := own(tree, part):
            return whole
        x, dash, y = part.partition("-")  # an edge, "parent-child"
        x, y = own(tree, x), own(tree, y.removeprefix(f"{tree}."))
        return f"{x}-{y}" if dash and x and y else v

    for a in acts:
        for d, keys in [(a, ("id", "a", "b", "target", "on")), *((o, ("from", "to", "on", "follow", "target")) for o in objs[id(a)])]:
            for k in keys:
                if isinstance(d.get(k), str):
                    d[k] = name(d[k])
        for k in ("ids", "focus"):
            if isinstance(a.get(k), list):
                a[k] = [name(x) for x in a[k]]


class Video(BaseModel):
    """A lesson's motion-graphics video: one continuous canvas, one region per scene."""
    palette: dict[str, str] = {}  # c1..c4 -> the concept each color means, for the whole video
    scenes: list[MotionScene] = Field(min_length=1)
    # landscape: a 1920x1080 lesson video. vertical: a 1080x1920 short (YouTube Shorts, Reels)
    format: Literal["landscape", "vertical"] = "landscape"
    parts: list[Part] = []  # by part number - 1 (see MotionScene.part)

    @model_validator(mode="after")
    def _node_names(self):
        _shown_words(self.scenes)
        _tree_names(self.scenes)
        return self

    @property
    def frame(self) -> tuple[int, int]:
        return (1080, 1920) if self.format == "vertical" else (1920, 1080)


class CoverPart(BaseModel):
    text: str = Field(max_length=16)
    cut: bool = False  # struck out


class CoverCurve(BaseModel):
    y: str  # a formula of x
    tag: str = Field("", max_length=12)


class CoverArt(BaseModel):
    """One thing on a thumbnail (web/thumb.js draws it)."""
    kind: Literal["prop", "blocks", "bars", "curves", "text", "code", "draw"]
    tag: str = Field("", max_length=14)
    crossed: bool = False
    model: str = ""  # prop
    values: list[str | float] = Field([], max_length=8)  # blocks, bars
    hot: list[int] = []  # blocks, bars, code: the ones that stand out
    curves: list[CoverCurve] = Field([], max_length=3)
    parts: list[CoverPart] = Field([], max_length=4)  # text
    lines: list[str] = Field([], max_length=5)  # code
    draw: str = ""  # a picture line (engram/pictures.py): a tree or a graph

    @model_validator(mode="after")
    def _has_its_part(self):
        need = {"prop": "model", "blocks": "values", "bars": "values", "text": "parts", "code": "lines"}.get(self.kind, self.kind)
        if not getattr(self, need):
            raise ValueError(f"a {self.kind} picture needs {need}")
        return self


class Cover(BaseModel):
    """A YouTube thumbnail's idea (engram/covers.py)."""
    words: str = Field("", max_length=28)
    hot: str = ""  # the part of `words` to highlight
    art: list[CoverArt] = Field(min_length=1, max_length=2)
    join: Literal["", "vs", "arrow"] = ""  # between two things
    ground: str = "sun"


class Listing(BaseModel):
    """YouTube Studio's Education fields for a video, and two more titles to test (engram/covers.py)."""
    titles: list[str] = []
    type: Literal["Concept overview", "Problem walkthrough", "How-to", "Lecture", "Real life application", "Science experiment", "Tips"] = "Concept overview"
    system: str = ""  # the country whose schooling it follows, when the note shows one
    level: str = ""  # who it's for: "Undergraduate", "Grade 9"
    exam: str = ""  # an exam, course or standard to search YouTube's list for


class Lesson(BaseModel):
    id: str = ""
    title: str
    summary: str
    source_note: str = ""
    source_section: str = ""
    # the lectures (## headings) of its note this video teaches, when the note holds more than one video's
    # worth (lessons.split_note). Empty: the whole note, or nobody has checked yet (plans.fill does)
    teaches: list[str] = []
    video: Optional[Video] = None  # when present, phase 1 plays this instead of `visualize`
    visualize: list[Scene] = []
    # a video made only to publish on YouTube: no guided problems or practice (see lessons.generate_youtube)
    youtube: bool = False
    # shorts: a YouTube video's six vertical shorts (lesson ids), made alongside it to promote it.
    # short_of: on a short, the video it promotes; its angle (surprise, mistake, puzzle, ...)
    shorts: list[str] = []
    short_of: str = ""
    angle: str = ""
    thumbnail: str = ""  # before covers: the words that were set on a frame of the video
    covers: list[Cover] = []  # its thumbnails: three ideas for a YouTube video, to test against each other; one for a short
    listing: Optional[Listing] = None  # what YouTube Studio asks about a video that its API can't be told
    guided: list[GuidedExercise] = []
    practice: list[Card] = []

    @model_validator(mode="after")
    def _has_questions(self):
        if not self.youtube and (not self.guided or not self.practice):
            raise ValueError("a lesson needs at least one guided problem and one practice card")
        return self


# ---------------------------------------------------------------- study plans

PhaseKind = Literal["learn", "reps", "exam", "debrief"]


class PlanLesson(BaseModel):
    key: str = ""  # stable id inside the plan, e.g. "l3"
    note: str
    section: str = ""  # a heading of the note; with `teaches`, the name of this video among the note's
    teaches: list[str] = []  # the note's lectures this video is for, when the note takes several videos
    focus: str = ""
    lesson_id: str = ""
    status: Literal["pending", "generating", "ready", "error"] = "pending"
    error: str = ""
    # the last failure, kept while a retry runs (`error` is cleared then) and gone once it's made. On a
    # ready YouTube video: why its shorts weren't made
    last_error: str = ""
    # what to make: "full" (lesson + video), "questions" (no video), "youtube" (only the video);
    # empty means the plan's choice (Plan.make)
    make: str = ""


class Session(BaseModel):
    id: str = ""
    phase: PhaseKind
    title: str
    start: Optional[str] = None  # ISO local time; the calendar event wins when one is linked
    minutes: int = 60
    lessons: list[str] = []  # PlanLesson keys covered (learn) or drilled (reps)
    exam_id: str = ""
    calendar_uid: str = ""


class ExamInfo(BaseModel):
    title: str
    date: Optional[str] = None
    format: str = ""
    materials: str = ""


class Plan(BaseModel):
    id: str = ""
    title: str
    course: str = ""
    # unit: one note split into a lesson per lecture, ending in a unit test (see plans.create_unit)
    kind: Literal["exam", "topic", "unit"] = "exam"
    exam: Optional[ExamInfo] = None
    # Conventions, traps, and calibration notes passed into every lesson this plan generates.
    context: str = ""
    videos: bool = True  # False: its lessons are made with questions only (a video can be added later)
    make: str = ""  # "full" | "questions" | "youtube" for every lesson; empty means by `videos`
    lessons: list[PlanLesson] = []
    sessions: list[Session] = []
    created: str = ""


# ---------------------------------------------------------------- practice exams


class ExamQuestion(Pictured):
    id: str = ""
    type: Literal["mcq", "select", "numeric", "short", "long"]
    prompt: str
    choices: list[str] = []
    # mcq/numeric/short/long: one string. select: every correct choice.
    answer: str | list[str]
    points: float = 1
    rubric: str = ""  # how partial credit is earned (short/long, and anything over 2 points)
    explanation: str = ""
    topic: str = ""
    lesson: str = ""  # PlanLesson key to redo if missed


class ExamSection(BaseModel):
    title: str
    questions: list[ExamQuestion] = Field(min_length=1)


class Exam(BaseModel):
    id: str = ""
    title: str
    course: str = ""
    minutes: int = 60
    instructions: str = ""
    materials: str = ""
    plan_id: str = ""
    sections: list[ExamSection] = Field(min_length=1)
