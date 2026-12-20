"""Motion-graphics videos for phase 1: storyboard with Claude, render a filmstrip, verify
against the production rules, repair, repeat.

Process (the rules' section 0): the narration script comes first, broken into beats with
estimated timestamps; then a motion plan per beat; then the engine actions. The verifier renders
the video in a headless browser (web/film.html), checks the section 9 fail conditions it can
measure, and has Claude review contact sheets for the ones it can't. Failures go back to Claude
for a revised storyboard, up to `rounds` times.
"""

from __future__ import annotations

import json
import re
import shutil
import socket
import threading
import time
import uuid
from pathlib import Path

from pydantic import ValidationError

from . import icons, llm
from .config import settings
from .lessons import _ask_json, _norm_words
from .schema import Lesson, MotionBeat, MotionScene, Part, SceneCheck, Video
from .writing import WRITING

FILM = settings.data / "film"
DRAFTS = settings.data / "drafts"
MINOR = "(minor) "  # polish only: reported and passed to repair, but doesn't hold the video back

ENGINE_SPEC = """\
THE CANVAS. One continuous 1920x1080 canvas per scene; every scene gets its own region of a big
world and scene changes are camera whip-pans (the engine does them, with the heading as kinetic
type). Coordinates are scene-local: x 0-1920, y 0-1080, origin top-left. Keep focal content inside
the 5% safe margins (x 96-1824, y 54-1026) and on a rule-of-thirds point or dead center, on purpose.
Compose each scene around the center of the frame (960, 540), not from the top-left like a page:
the whole layout's bounding box should sit roughly centered, using the full height, not just the
top half. The background is a plain dot grid drawn by the engine; don't add backdrop shapes.
Objects persist across beats AND scenes, but they stay in the scene where they were made: to use
an object in a later scene, `move` it there first (move a tree/array/equation by its own id and the
whole thing comes along). Never rebuild something that already exists; transform it. The recap
shows earlier objects by visiting their scenes with camera {scene: n}.

OBJECTS (created with {"do": "add", "obj": {...}} or several at once, staggered, with "objs": [...]):
- node   {type, id, x, y, label, r?=58, color?, tag?}          circle with a label; tag = small label under it
- box    {type, id, x, y, w?=170, h?=120, label, color?, tag?} rounded box
- icon   {type, id, x, y, icon, size?=180, label?, color?}    a picture of a real thing: a line drawing from the
         Lucide icon set, by its lucide.dev name ("clock", "coins", "lock", "server", "user", "book-open").
         label is its name, small under it (leave it off when the picture says it plainly). Some pictures
         move as they arrive (a clock's hands sweep round, a bell rings, an hourglass turns over, a gear
         turns), and each brings its own sound (a clock ticks, a coin drops, a lock clicks, a page turns).
- text   {type, id, x, y, text, size?: S|M|L|XL, color?}       a key term or label, at most 5 words
- caption {type, id, x, y, text, size?: S|M, color?, accent?}  one quiet italic line under or beside
         the picture, at most 12 words, lowercase like a margin note ("regions that share a border
         must differ", "is this right?"); wrap its key words in **double stars** to color them
         with accent (default c2). A credit is a caption too ("Bernhard Riemann, 1859").
- title  {type, id, x, y, text, size?: L|XL, color?}           kinetic type, hook / recap only
- math   {type, id, x, y, terms: [{id, tex, color?}], size?: M|L|XL}
         an equation as separately movable terms (KaTeX, no $). Term ids are addressed as "<id>.<termId>".
- array  {type, id, x, y, values: [...], cell?=124, color?, indices?=true}
         slots are "<id>[i]", the values inside them "<id>#i" (values travel when you swap)
- tree   {type, id, x, y, w, h, root: {id, label, children: [...]}}
         creates one node per tree node (ids from the root spec) and edges "<parent>-<child>"
- edge   {type, id, from, to, label?, directed?, bend?, color?}  attaches to two objects and follows them
- arrow  {type, id, x1, y1, x2, y2, color?}                     a free arrow
- axes   {type, id, x, y, unit?=90, x_range?=[-4, 4], y_range?=[-3, 3], step?=1, labels?=["x₁", "x₂"], grid?=true}
         a coordinate plane: x, y is where its origin goes; labeled axes, numbered ticks, faint grid.
         It names its own axes at their arrow ends (labels): never add a text there too. To say
         more than the letter ("x: across"), put it in labels or leave it to the narration.
         Any object (and a move) can take "on": "<axes id>": its x, y (or x1, y1, x2, y2) are then
         coordinates in that plane, not pixels: {"type": "arrow", "id": "v", "on": "ax", "x1": 0, "y1": 0,
         "x2": 1, "y2": -1} is the vector (1, -1); {"type": "node", "id": "p", "on": "ax", "x": 1, "y": -1, "r": 10}
         is the point (1, -1). A line like x₂ = -x₁ is an arrow across the plane: "x1": -3, "y1": 3, "x2": 3, "y2": -3.
- pointer {type, id, target, label, side?: top|bottom, color?, follow?, offset?=1}  a labeled marker that
         rides on its target. "follow": "<pointer id>" makes it move with that pointer, "offset" slots
         to its right (negative: left), so a pair (i and j) always moves together; move only the leader.
         A pointer can go one slot past either end of an array ("a[8]" of an 8-box array): it points
         at an empty dashed slot, an index out of bounds made visible. Aimed at a line of code
         ("<code id>:2") it sits at the line's left, pointing at it: walking through code, move one
         pointer line to line (and focus the line) instead of putting labels above the block.
- plot   {type, id, x, y, w?=900, h?=520, x_range, y_range, fn, params, color?}
         fn is an expression in x and the param names (sin, cos, exp, log, sqrt, abs, pow, pi, e, ^)
- code   {type, id, x, y, lines: [...], size?: S|M}             lines are "<id>:1", "<id>:2", ...
Text sizes: S 44px, M 58px, L 86px, XL 132px (S is the smallest readable size; use it for labels). Sizes are
JSON strings: "size": "S", never a bare S.

ACTIONS (each beat has a list; each action has "at": a 1-6 word phrase copied exactly from the
beat's narration, and fires on the first word of that phrase; optional "offset" in seconds):
- add      {obj | objs}                    springs in (overshoot, 3-frame stagger, edges draw on)
- move     {id, x, y, arc?=0.22, size?}    travels along an arc and settles. Given a tree, array, math, or
                                           code id it carries the WHOLE thing, layout intact (x, y = its new
                                           center). This is how objects come along into a new scene.
- swap     {a, b} | {array, i, j}          two objects (or two array values) trade places on arcs
- set      {array, i, value}               an array value changes in place: it flips like a split-flap display
                                           (rolling up for a rise, down for a fall); written into an empty slot
                                           (give the array "" for empty slots) it drops in
- insert   {array, i, value}               make room and put a value in: every value from i on SLIDES one slot
                                           right (a wave from the far end), then the new value drops in at i.
                                           A full array grows a slot and stays centered. Use this, never a run
                                           of sets, whenever the narration says things shift, slide or move over.
- remove   {array, i}                      take a value out: it lifts away and every value after it slides one
                                           slot left to close the gap
- morph    {id, label?, text?, color?, tag?, w?, h?, r?, x?, y?, icon?}   the object turns into its new role
                                           (labels and text flip over to the new words; an icon given a new
                                           "icon" flips over into that picture: "lock" -> "lock-open")
- relayout {id, root}                      a tree restructures; nodes glide, new ones spring in, gone ones exit
- math     {id, terms: [...]}              rearrange or rewrite an equation: terms with the same id
                                           move to their new spots, new ids enter, missing ids exit
- param    {id, params: {...}, duration?}  a plot's parameters change and the curve morphs live
- pointer  {id, target}                    a pointer slides to a new target
- focus    {ids: [...]}                    highlight these (ring + pulse), dim everything else to 30%
- unfocus  {}                              everything back to full strength
- camera   {focus: [ids], zoom?} | {reset: true} | {scene: n}   push in on detail / pull back to this scene's
                                           framing / visit scene n (1-based: the hook is scene 1). Objects live
                                           where they were made, so the recap visits their scenes to show them.
- payoff   {id, color?}                    the snap when a result lands: overshoot, burst, color fill
- exit     {id}                            anticipation, then away (for objects the explanation is done with)
Colors: "c1".."c4" (one concept each, declared in the palette), "ink", "muted".
Durations are built in (small 12f, standard 20f, big 34f at 30fps); "size": small|standard|big on
move/morph picks one. Easing, staggers, overlap, arcs, anticipation and follow-through are automatic."""

RULES = """\
PRODUCTION RULES (from the brief; they are requirements):
Stand-alone
- The video stands on its own for any viewer. Never name or hint at a course, course code, school,
  instructor, exam, or grading ("this course", "COP3530", "UF", "on the exam", "worth points"),
  in narration or on screen, even though the note and its conventions come from one. Say "we" or
  state the convention plainly. Example data (words, names, labels) is everyday, never a course code.
Spacing and balance (an uncluttered frame reads at a glance)
- At most about six things on screen at once: exit what's done before adding the next idea.
- Leave clear space: at least 60 px between unrelated objects, 40 px between a label and anything
  that isn't the thing it labels, and 70 px between stacked lines of text.
- One name per thing: axes name themselves (give them "labels"), so don't add a second label at an
  axis end; a point gets one label, not a coordinate plus a name plus an angle on top of each other.
- Balance the frame: the content as a whole sits near the center, not crammed to one side with half
  the frame empty. A diagram with notes beside it: diagram left of center, notes right of center,
  the pair centered together.
Structure and pacing
- Scene 1 is a HOOK (kind "hook", under 10 seconds): a question, a surprising visual, or the payoff
  shown first. Bold kinetic type is allowed here.
- Then one concept per scene (kind "concept"), 60-150 seconds each, following setup -> build ->
  transform/reveal -> payoff. Exactly ONE payoff action per concept scene, when its result lands.
Depth (the whole video runs 14-18 minutes, about 2,100-2,700 spoken words; take the time to teach)
- Cover every idea in the note, not only the core one, in the order that builds understanding.
- Each concept goes: the intuition in plain words (what it means, why it matters) -> a fully worked
  example with real numbers, every step shown on screen and said out loud -> a second example that
  varies the case, or a common mistake and why it's wrong.
- Before a new concept, say in one sentence how it connects to the one before.
- The concept scenes come in PARTS of 2-3 scenes, about five or six minutes each (the plan gives each
  scene's "part"). The player stops between parts for a short quiz and a break, so a part's first
  scene opens by reconnecting in one sentence ("we just saw ...; now ..."), and a part's last scene
  ends on a settled result, not a cliffhanger.
- The last scene is a RECAP (kind "recap") that replays the key transforms in quick succession:
  camera {scene: n} back to earlier scenes, focus and payoff on the objects that mattered.
- The picture stays alive, but what matters gets room to breathe. Narration runs ~150 words/min;
  plan about ONE ACTION FOR EVERY 6-9 SPOKEN WORDS: a 20-word sentence needs 2-3 actions, each on
  its own word. Spread them through the sentence, not all at its start. Fewer, meaningful motions
  beat many small ones.
- Let it land. After a reveal or a payoff, the next beat holds the result still while the narration
  says what it means and why it matters (one quiet focus at most); stillness after a big moment is
  what makes the moment feel big. Good fillers that still teach: shift
  the focus to the next thing named, slide a pointer, morph a label or color, push the camera in
  on the detail being described, pull back when the sentence widens out, build the next piece.
- Hold only while the narration is still explaining what's on screen. Vary the rhythm.
Story (teach it as a discovery, the way the best math explainers do)
- Motivate before you define. Open each concept on the problem it solves or a question the viewer
  can feel; work a concrete case first, the general rule after. A term's name arrives as the label
  for something the viewer already understands ("this shape has a name: ..."), not as a definition
  to memorize.
- Let the viewer almost get there first. Before the key step, ask it out loud ("so what would have
  to be true for these to match?"), then answer it with the picture. The player stops after that
  beat and the learner commits to a guess (the beat's "predict"), so the beat ends on the question
  and the next beat starts the answer; don't say "pause and think", the player does that.
- After the payoff, name the tempting wrong guess and say why it feels right and where it breaks
  ("if you guessed ..., that's the natural first thought, but ...").
- Show why, not just that. When a rule or formula appears, the picture shows the reason it holds
  (the area that matches, the step that cancels), so the viewer could rebuild it.
- Every concept scene confronts its MISCONCEPTION (the plan gives it: the wrong idea a beginner
  actually holds, stated so it sounds right). It is one of the predict choices, the picture tries it
  plausibly on screen, and the scene shows exactly where it breaks before fixing it. Learners can't
  feel the difference between a smooth video and one that breaks their wrong idea, so it is required.
- The narration points at the picture ("watch the second term", "notice the gap closing") instead
  of reading equations aloud symbol by symbol.
- Close the loop: the hook's question comes back near the end and is answered with what was built.

Continuity (no slideshow)
- One continuous canvas; objects persist and change role. Never remove-and-replace; transform.
- Points, vectors, and lines in the plane always sit on an axes object (labeled as the note labels
  them, x₁ and x₂ or x and y) and are placed with "on" coordinates, so the learner can see where
  (1, -1) is. Build the axes before the first vector, and say what they are the first time.
- Clean up as you go: when an object has served its purpose and won't be used again, exit it.
- Lines follow their ends: before moving an object into another scene, exit every edge attached
  to it (or move the whole tree/graph by its id), or the line stretches across the canvas.
  Don't leave a pile of dimmed leftovers on screen; at any moment the frame holds only what the
  current idea needs (plus what the next beat transforms).
- Whatever the narration names is on screen and labeled while it's named: "multiply A by p" needs
  A (as a term or tag "A =" beside the matrix, not a bare grid of numbers) and p (a labeled arrow
  or term) in view during that beat. Don't exit or move away a matrix, vector, or eigenvalue the
  next sentences still talk about; bring it back (or move it into the scene) before naming it again.
- When a new idea relates to an old one, reuse the old object (move it into the new scene, morph it).
- Equations: rearrange with the math action so terms move; keep a term's color the same throughout.
- Diagrams build piece by piece in the order they're explained. Never show a finished diagram at once.
- Pointers that work as a pair (i and j comparing neighbors, a window's two ends) move together,
  side by side: give the second one "follow" (and "offset") so it rides along, and move only the
  first. Never move one of a pair and leave the other behind, never let them pass each other or
  land on the same cell unless the narration says that's the point, and step them one position at
  a time unless the narration says they skip. A loop that checks a[i] and a[i+1] walks i and i+1
  together; to show it running off the end, step them until the follower points past the last box.
- Graphs: change parameters with param so the curve morphs; don't add a new plot.
Sync with narration
- Each visual event's "at" is the word that names it. Visuals and narration happen together.
- On-screen text is key terms, labels, and short equations (at most 5 words), plus at most one
  caption at a time: a short italic line that names what the picture is doing or asks the
  question it raises, never a copy of the narration.
- A payoff is followed by a short pause automatically; don't stack another reveal right after it.
Attention
- Whenever the narration discusses something on screen, focus it (others dim to 30%). Use camera
  focus to push in on detail and camera reset to pull back to context.
- Labels sit on or next to their object (tags, pointers, edge labels). No distant legends.
- A label for a line or arrow sits beside it, about 40px off to one side, never on top of the
  line or where another line crosses. Place text where no line, arrow, or edge passes under it.
- One color per concept for the whole video: declare it in "palette" and use it consistently.
Design
- Limited palette: c1-c4 at most. Flat, clean shapes; nothing that doesn't support the explanation.
- Quiet and spacious, like a well-made math explainer: one focal object near the middle with lots of
  empty space around it, a caption under it, and a small legend or credit off to the side. When
  the story moves on, the old picture doesn't vanish: it dims to a ghost (unfocus) or shrinks to a
  corner while the new idea builds beside it, so the viewer sees where it came from.
- Make the comparison visible: two bars racing ("finding" vs "checking"), a curve outgrowing
  another, the same shape before and after. Prefer a picture the viewer could redraw from memory.
- Leave room around focal elements; don't crowd objects. Keep at least 48px between any two things
  (shapes, labels, equations), 64px around the object the scene is about, and spread a scene's
  objects over the frame's thirds instead of packing them in the middle. Leave a label's own
  object clear: a tag sits beside its node or arrow, never touching it.
- Color is scarce so it means something. Most objects are "ink" or "muted"; a palette color goes
  only on the objects that ARE the concept it names (the pivot, the visited set, the new term), and
  in any one moment usually just one thing carries the accent. If everything is colored, nothing is
  marked. The picture's hierarchy should still read in grayscale.
Every motion the narration describes happens on screen, as that motion (visual reinforcement)
- When the narration says things slide, shift, move over, grow, shrink, fall, hop, swap, or fill up,
  the picture does exactly that, at the same moment, in the same direction: an array making room uses
  insert (the values visibly slide), closing a gap uses remove, a walk along a chain moves a pointer
  one hop per step. A value that changes in place flips; a value that moves travels. Never stand in
  a different motion (a row of flips for a shift, a jump for a slide).
- The engine keeps a growing row balanced: add the next node of a chain one step past its end at the
  row's own spacing and the row slides over to stay centered; don't move it yourself.
Easy to follow, always (a first-time viewer should never be lost)
- One new idea per beat, said in plain everyday words, with the picture showing only that idea.
  Never introduce two things at once (two analogies, two structures, a term and its use).
- Name what's on screen before using it: say what the picture is the first time it appears ("this
  row of boxes is an array: each box holds one number").
- At most one analogy per idea, and only one that maps exactly onto the picture; drop it once the
  real thing is on screen rather than switching between the analogy and the real thing.
- The hook asks one concrete question with one picture; it doesn't preview several ideas at once.
- Prefer short sentences; after a dense step, one beat says plainly what just happened.

Show the thing, not its name (the picture and its sound say what the words say)
- When the narration names a concrete thing or a familiar stand-in for an idea (a clock, money, a lock,
  a server, a letter, a person, a book, a light bulb for an idea), DRAW it as an icon, not a box or a
  word with its name. A box reading "clock" is a label to decode; a clock face whose hands sweep while
  it ticks is understood before the word is finished, by eye and ear at once.
- Keep using that picture for that thing for the whole video (the same icon each time it comes back),
  and change it with morph icon when the thing changes state (lock -> lock-open, hourglass -> timer-off).
- Boxes, nodes and arrays stay for abstract parts of a structure (an array slot, a graph vertex, a step
  in a process). When those parts ARE things (servers in a network, people in a queue, files in a
  folder), make them icons, with edges between them like nodes.
- Don't decorate: an icon goes where the thing is being talked about, not beside every term. Abstract
  ideas with no honest picture (a theorem, a variable) stay as text or math.
- Icons worth reaching for first: {ICON_LIST}. Any other Lucide icon name works too.

Direction (what makes it look designed rather than generated)
- Each concept scene answers one question. The answer is one change the learner watches happen
  (the array splits, the term crosses the equals sign, the path relaxes), not a list of facts.
- Pick the object that carries the scene and move IT through the steps; the motion is the
  explanation. Every action should be nameable by a verb: gather, split, align, connect, filter,
  compare, swap, reveal. An action you can't name that way is decoration; cut it.
- Land on the word. The word in "at" is when the learner should SEE the result. A big move takes
  about a second, so for one that travels (move, swap, relayout, camera) give "offset": -0.4 so it
  lands as the word is said rather than starting there.
- Contrast between stretches, not one even tempo. Within a scene, vary shot scale (camera push in
  on the detail being explained, then pull back to show the whole it belongs to), move size (quick
  small moves while building, one big move at the reveal), and density (one object alone, then the
  whole structure). At each scene change, change at least two of these. Don't give every scene the
  same grammar (build, focus, payoff); the densest stretch sits around the middle of the scene, the
  payoff after it, then it settles.
- Every camera move has a reason: push in to pull evidence out of a detail, pull back to show which
  system it belongs to. Don't pull out and push back in for nothing; neighboring details are a pan.
- Reading time. On-screen text needs about 0.3s per word (at least 1s) before anything covers or
  replaces it, and a finished shape holds at least 1s so it reads. Fast actions, slow meanings: keep
  the key fact still while it's read and let the motion happen around it (a focus shift, a pointer).""" + "\n\n" + WRITING
RULES = RULES.replace("{ICON_LIST}", ", ".join(f'"{name}"' for name in icons.SUGGESTED))

PROCESS = """\
PROCESS. Work in this order:
1. Write the narration script first and break it into beats: one idea per beat, usually one
   sentence of at most ~22 words, written to be spoken (numbers and symbols the way they're said,
   no markdown or LaTeX). Talk to the learner directly, plainly.
   Write every line the way a person talking out loud would say it, so it sounds like a human, not
   text read aloud: natural English grammar and rhythm, contractions, and lists said the way people
   say them ("three, eight, and five"; "insert, remove, or look up"), never a bare string of items.
   Read each line in your head; if a person wouldn't say it that way, rewrite it.
   Say coordinates the way a teacher would, never as a bare list ("v, one, negative one"): "the
   vector v at one, negative one", and the first time, where that is: "one step right and one step
   down". Name a point or vector before its numbers.
2. For every beat write "teach" (what is being taught right now, at most six words), and decide the
   motion: what builds, what transforms, what gets highlighted, and on which word. Think it through;
   don't write the plan out, the actions are the plan.
3. Then write "actions" that carry it out, each anchored to its word with "at".
Each concept scene has one "predict" on the beat that asks its key question out loud, before the
payoff: {"prompt": the question in at most 15 words, "choices": 2-4 short options, one of them the
natural wrong guess a beginner would make, "answer": exact text of the right choice}. It tests the
idea the payoff reveals, so a learner who guesses wrong sees exactly where their idea breaks. Use
"choices": [] only when the answer can't be put as options (then it's a one-line free answer). Write
it with math as inline LaTeX in $…$, like the check.
Each concept scene ends with a "check": one multiple-choice question about what that scene showed
(test understanding, not wording), 3-4 choices with real misconceptions as distractors, "answer"
= exact text of the right choice, "explanation" = two or three sentences that say why, in plain
words. Hook and recap have no check.
Each concept scene carries its plan's "misconception" (copy it as given, or sharpen it), and its
predict choices include it.
The check also carries "variant": a second question on the same idea from another angle (other
numbers, another case, the idea run backward), same fields, asked only if the learner misses the
first one, so it must not be answerable by remembering the first question's answer.
The check is shown on the page, not spoken in the video: write its question, choices, answer, and
explanation with math as inline LaTeX in $…$ (e.g. "$A\\mathbf{x} = \\lambda\\mathbf{x}$",
"$\\begin{bmatrix} 1 & 2 \\\\ 3 & 4 \\end{bmatrix}$"); the narration itself stays in spoken words.

OUTPUT: one JSON object and nothing else:
{"palette": {"c1": "<concept>", "c2": "...", ...},
 "scenes": [{"heading": str, "kind": "hook"|"concept"|"recap", "misconception": str,
             "beats": [{"narration": str, "teach": str, "actions": [...],
                        "predict"?: {"prompt": str, "choices": [str], "answer": str}}],
             "check": {"question": str, "choices": [str], "answer": str, "explanation": str,
                       "variant": {"question": str, "choices": [str], "answer": str, "explanation": str}} | null}]}"""

STORYBOARD_SYSTEM = f"""\
You make the video part of a lesson: an educational motion-graphics video in the style of a great
animated explainer, built on a live animation engine. Teach the material in the note so a learner
watching once understands it. Use American English.

{RULES}

{ENGINE_SPEC}

{PROCESS}"""

REPAIR_SYSTEM = f"""\
You fix a storyboard for an educational motion-graphics video. You get the storyboard and the list
of failures from rendering and verifying it. Change what the failures require and keep everything
that works. Use American English.

{RULES}

{ENGINE_SPEC}

{PROCESS}

OUTPUT FOR A FIX: return ONLY the scenes you change, each whole (every beat, as it should now be)
with its 1-based "index"; scenes you leave out stay exactly as they are. Ids you use must exist in
the storyboard as it will be after your changes. Include "palette" only if it changes. One JSON
object and nothing else:
{{"palette"?: {{...}}, "scenes": [{{"index": int, "heading": str, "kind": "hook"|"concept"|"recap",
             "beats": [...], "check": {{...}} | null}}]}}"""

BEAT_REPAIR_SYSTEM = f"""\
You fix broken frames in an educational motion-graphics video. You get the scenes that have them,
the objects already on the canvas, and the failures measured on the rendered frames. Change as
little as you can: fix each failure in the beat where it happens (move, resize, recolor, or exit an
object; exit what's done before something new takes its place) and keep everything else exactly as
it is, narration included. Use American English.

{RULES}

{ENGINE_SPEC}

OUTPUT FOR A FIX: return ONLY the beats you change, each whole (narration, say, teach, plan and
every action, as it should now be), with its 1-based scene and beat number. Beats you leave out stay
exactly as they are. Ids you use must exist on the canvas at that point. One JSON object and nothing
else:
{{"beats": [{{"scene": int, "beat": int, "narration": str, "say": str, "teach": str, "plan": str,
             "actions": [...], "predict"?: {{...}}}}],
 "checks"?: [{{"scene": int, "check": {{...}}}}]}}   (only when a failure asks for a scene's check question)"""

REVIEW_SYSTEM = """\
You review the filmstrip of an educational motion-graphics video. You get a beat-by-beat table
(time, what is being taught, what moves, synced word) and contact sheets: each scene's frames in
order, every frame labeled with its time and beat. Report only real, visible problems:
- objects overlapping or colliding, or text overlapping shapes
- anything cut off at the frame edge or crammed into a corner
- text too small to read on a phone, or sentences on screen
- the picture not showing what the narration says at that point
- a cluttered or unbalanced composition, or a finished diagram appearing all at once
- stretches that look like a static slideshow
- a concept scene that never shows its misconception (each scene's misconception is listed)
  being tried and breaking on screen: that is "major"
- where attention would drift: every scene built with the same grammar (build, focus, payoff), one
  shot scale throughout (the camera never pushes in on a detail or pulls back to the whole), every
  move the same size and speed, or color on everything so the accent marks nothing
Judge as a learner who hasn't seen the notes, not as the storyboard's author. Give each issue a
severity: "blocking" (wrong or unreadable: the picture contradicts the narration, text can't be
read, something is cut off), "major" (hurts understanding or reads as boring), "minor" (polish).
Reply with one JSON object and nothing else:
{"issues": [{"scene": int, "beat": int, "severity": "blocking"|"major"|"minor", "problem": str, "fix": str}]}
(scene and beat 1-based; an empty list means it passes)"""


# ---------------------------------------------------------------- storyboard


OUTLINE_SYSTEM = """\
You plan an educational motion-graphics video (14-18 minutes, about 2,100-2,700 spoken words) that
teaches a student everything in their note. Plan the scenes in order: scene 1 is a short hook, the
last is a recap, and between them 8-14 concept scenes of 60-150 seconds each. Cover every idea in
the note. For each concept scene give the plain-words intuition, the fully worked example (real
numbers, the steps it walks through), and the second example, and its "misconception": the wrong
idea a beginner actually holds about it, stated so it sounds right, which the scene will try on
screen and break. Group the concept scenes into PARTS of 2-3 scenes, about five or six minutes each
(give each scene its "part", 1, 2, 3, ...; the hook is in part 1 and the recap in the last), and
for each part write "parts": a short title, a self-explanation "prompt" ("In a sentence or two, why
does ...?", one question on the part's central why, answerable in two sentences), and a "rubric"
(what a good answer must say, in one or two sentences). Tell it as a
discovery: each concept scene opens on a question or small puzzle the viewer can feel ("question"),
reaches the idea through a concrete case before any definition, and names it only once the viewer
has seen why it's needed. The hook poses the video's big question; the recap answers it. Also pick
the palette: up to four concepts that each get one color for the whole video.

The video stands alone: never name or hint at a course, course code, school, instructor, exam, or
grading, though the note comes from one.

Before planning scenes, list every term, piece of notation, and picture convention the lesson
relies on, including the ones the note takes for granted from earlier lectures ("a reflection across
a line", "the x₁ and x₂ axes", "R²", "the identity matrix", "a free variable"). Assume the student
may have missed those lectures. For each, plan where it is first explained, in plain words and with
a picture, BEFORE any scene uses it: inside the first scene that needs it, or in a short "what you
need first" scene right after the hook when several basics are needed. Never open a scene with an
example built on a term that hasn't been explained yet.
Keep every field short (a phrase or one sentence); the plan is a brief, the storyboard comes later.
Reply with one JSON object and nothing else:
{"palette": {"c1": "<concept>", ...},
 "terms": [{"term": str, "scene": int, "explain": str}],
 "parts": [{"title": str, "prompt": str, "rubric": str}],
 "scenes": [{"heading": str, "kind": "hook"|"concept"|"recap", "part": int, "seconds": int, "question": str,
             "teaches": str, "misconception": str, "explains_first": [str], "intuition": str, "example": str,
             "second": str}]}
Use American English.""" + "\n\n" + WRITING

BATCH = 2  # concept scenes per storyboard call: a 15-minute video in one reply runs past the time and length limits


AUDIT_SYSTEM = """\
You are a student hearing a lesson video for the first time. You know only basic algebra and
whatever the narration itself has explained so far; you missed the earlier lectures this one builds
on. You get the narration, scene by scene. Find every place you'd be lost: a term, symbol, piece of
notation, or picture convention used before it was explained (what a "reflection" is, which axis is
"x one", what "R two" means, what a "pivot" is), a step that skips how it got its result, or a
sentence you couldn't picture. Don't report anything the narration already explained earlier.
Reply with one JSON object and nothing else:
{"gaps": [{"scene": int, "beat": int, "term": str, "problem": str, "fix": str}]}
where "fix" says what to add and where: one or two plain sentences that explain it with a picture
before it's used. An empty list if a new student could follow everything."""


def explain_audit(video: Video, note_name: str) -> list[str]:
    """Narration-only read-through by a "new student": terms used before they're explained become
    failures the repair round must fix (cheap: words only, no frames)."""
    lines = []
    for si, sc in enumerate(video.scenes, 1):
        lines.append(f"Scene {si} ({sc.heading}):")
        lines += [f"  beat {bi}: {b.narration}" for bi, b in enumerate(sc.beats, 1)]
    data = _ask_json(AUDIT_SYSTEM, f"Lesson from the note: {note_name}\n\n" + "\n".join(lines), effort="low", tier="light", step="audit")
    out = []
    for g in (data.get("gaps") or [])[:20]:
        if isinstance(g, dict) and g.get("term"):
            out.append(f"Scene {g.get('scene')} beat {g.get('beat')}: a new student is lost at \"{g.get('term')}\": "
                       f"{g.get('problem', '')} Explain it before it's used: {g.get('fix', '')}")
    return out


def _registry(scenes: list[MotionScene]) -> str:
    """What earlier scenes left on the canvas, compactly: so a later batch can reuse objects by id
    (moving them into its scene) without being sent every earlier action."""
    live: dict[str, dict] = {}
    for si, sc in enumerate(scenes, 1):
        for b in sc.beats:
            for a in b.actions:
                do = a.get("do")
                if do == "add":
                    for o in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
                        if isinstance(o, dict) and o.get("id"):
                            live[o["id"]] = {"type": o.get("type"), "scene": si, "x": o.get("x"), "y": o.get("y"),
                                             "shows": str(o.get("text") or o.get("label") or "")[:30]}
                elif do == "move" and a.get("id") in live:
                    live[a["id"]].update(scene=si, x=a.get("x"), y=a.get("y"))
                elif do == "exit":
                    live.pop(a.get("id"), None)
    return "\n".join(f"- {k}: {v['type']} in scene {v['scene']} at ({v['x']}, {v['y']}){' showing ' + repr(v['shows']) if v['shows'] else ''}"
                     for k, v in live.items())


def batch_scenes(data, n: int, first: int, last: int) -> dict:
    """A storyboard batch reply as {"scenes": [n scenes]}, or ValueError saying what's wrong (so
    _ask_json keeps it and asks again). Takes the near misses: one scene on its own, or the scenes
    under "scene"."""
    if isinstance(data, dict) and "scenes" not in data:
        if isinstance(data.get("scene"), (dict, list)):
            data = {**data, "scenes": data["scene"] if isinstance(data["scene"], list) else [data["scene"]]}
        elif "beats" in data:
            data = {"scenes": [data]}
    scenes = data.get("scenes") if isinstance(data, dict) else None
    if not isinstance(scenes, list) or len(scenes) != n:
        got = len(scenes) if isinstance(scenes, list) else 0
        raise ValueError(f"asked for scenes {first}-{last} ({n} scene{'s' if n != 1 else ''}) and got {got}. "
                         f"Reply with {{\"scenes\": [...]}} holding exactly those {n}, each whole.")
    for s in scenes:
        MotionScene.model_validate(s)  # a malformed scene is a bad reply too (ValidationError)
    return {**data, "scenes": scenes}


def storyboard(note_name: str, body: str, lesson: Lesson, context: str = "", log=lambda m: None, keep: Path | None = None) -> Video:
    """Outline the whole video, then storyboard it a couple of scenes at a time."""
    head = f"Lesson: {lesson.title}\nGoal: {lesson.summary}\nNote: {note_name}"
    if lesson.source_section:
        head += f"\nSection: {lesson.source_section}"
    if context:
        head += f"\n\nConventions for this course:\n{context}"
    head += f"\n\n<note>\n{body}\n</note>"
    # Sonnet at low effort: an Opus/high outline "thought" for ~37k tokens and cost most of a video
    # progress survives a usage limit: the outline and each finished batch are saved to `keep`, and a
    # resumed run continues from them instead of paying for them twice
    saved = json.loads(keep.read_text(encoding="utf-8")) if keep and keep.exists() else {}
    def full_outline(data):
        if not isinstance(data, dict) or len(data.get("scenes") or []) < 3:
            raise ValueError("the outline needs a \"scenes\" list: a hook, the concept scenes and a recap (at least three)")
        return data

    outline = saved.get("outline") or _ask_json(OUTLINE_SYSTEM, head + "\n\nPlan the video.", effort="low", tier="bulk", step="outline",
                                                 check=full_outline)
    if keep and not saved:
        keep.write_text(json.dumps({"outline": outline, "scenes": []}, ensure_ascii=False), encoding="utf-8")
    plan = outline.get("scenes") or []
    if len(plan) < 3:
        raise llm.LLMError("the video outline came back with fewer than three scenes")
    palette = outline.get("palette") or {}
    plan_text = json.dumps({"palette": palette, "scenes": plan}, ensure_ascii=False)
    scenes: list[MotionScene] = [MotionScene.model_validate(x) for x in saved.get("scenes", [])]
    i = len(scenes)
    if scenes:
        log(f"Storyboarding the video (resuming at scene {i + 1} of {len(plan)})")
    while i < len(plan):
        # the hook rides with the first concept; every other call writes BATCH scenes
        n = BATCH + (1 if i == 0 else 0)
        part = plan[i : i + n]
        first, last = i + 1, i + len(part)
        log(f"Storyboarding the video (scenes {first}-{last} of {len(plan)})")
        earlier = "\n".join(f"Scene {k} ({s.heading}): " + " ".join(b.narration for b in s.beats) for k, s in enumerate(scenes, 1))
        prompt = (f"{head}\n\nThe whole video's plan:\n{plan_text}\n\n"
                  + (f"Already written, scenes 1-{len(scenes)}. Narration so far:\n{earlier}\n\n"
                     f"Objects on the canvas now (reuse them by id; move one into your scene first):\n{_registry(scenes) or '(none)'}\n\n" if scenes else "")
                  + f"Write scenes {first}-{last} of the plan, following it (scene numbers count from 1 for the "
                  f"whole video, which matters for camera {{scene: n}}). Use the plan's palette. Reply with "
                  f"{{\"scenes\": [{len(part)} scenes]}} only.")
        # medium effort: the outline (high) already decided what each scene teaches and explains;
        # a batch carries that plan out, and high effort here made each lecture ~20 minutes slower
        data = _ask_json(STORYBOARD_SYSTEM, prompt, effort="low", tier="bulk", step="storyboard",
                         check=lambda d, n=len(part), first=first, last=last: batch_scenes(d, n, first, last))
        got = [MotionScene.model_validate(x) for x in data["scenes"]]
        scenes += got
        i += len(part)
        if keep:
            keep.write_text(json.dumps({"outline": outline, "scenes": [s.model_dump(exclude_none=True) for s in scenes]}, ensure_ascii=False), encoding="utf-8")
    for sc, planned in zip(scenes, plan):
        # the plan's part and misconception, where the storyboard didn't carry them
        if isinstance(planned, dict):
            if not sc.part and str(planned.get("part", "")).isdigit():
                sc.part = int(planned["part"])
            if sc.kind == "concept" and not sc.misconception:
                sc.misconception = str(planned.get("misconception") or "")
    parts = [Part.model_validate(p) for p in outline.get("parts") or [] if isinstance(p, dict)]
    video = Video(palette=palette, scenes=scenes, parts=parts)
    from .parts import fill

    fill(video)
    if keep:
        keep.unlink(missing_ok=True)  # the finished storyboard is saved by make_video from here on
    return video


SCENE_RX = re.compile(r"\b[Ss]cene (\d+)\b")
FROM_RX = re.compile(r"\bfrom (\d+(?:\.\d+)?)s\b")
REF_RX = re.compile(r"hasn't been added yet|isn't an axes object|not on screen")
VISIBLE_RX = re.compile(r"overlaps|collides|runs off the frame|contrast against|too small|now stretches from|nothing on screen shows")


def _scene_of(failure: str, beats: list[dict] | None) -> int | None:
    """The 1-based scene a failure is about, from its text or (for a time span) the film's beats."""
    if failure.removeprefix(MINOR).startswith("The hook runs"):
        return 1
    m = SCENE_RX.search(failure)
    if m:
        return int(m.group(1))
    m = FROM_RX.search(failure)
    if m and beats:
        t = float(m.group(1))
        b = next((b for b in beats if b["start"] <= t + 0.01 < b["end"] + 0.01), None)
        if b:
            return b["scene"] + 1
    return None


def _rank(failure: str) -> int:
    """Broken frames first (things a viewer sees wrong), then the other real failures, then minor."""
    return 2 if failure.startswith(MINOR) else 0 if VISIBLE_RX.search(failure) else 1


def _refs(video: Video) -> int:
    return sum(1 for f in static_check(video) if REF_RX.search(f))


def repair(video: Video, failures: list[str], beats: list[dict] | None = None, log=lambda m: None,
           broken_only: bool = False) -> Video:
    """Fix only the broken scenes: each batch of failing scenes goes out with just the canvas it
    starts from, and comes back to be patched into the storyboard. With `broken_only`, only scenes
    with broken frames (overlaps, cut-off or unreadable text, stretched lines) go. A whole-storyboard
    repair is kept for what can't be pinned to a scene (a failed render)."""
    by_scene: dict[int, list[str]] = {}
    loose = []
    for f in failures:
        n = _scene_of(f, beats)
        if n and 1 <= n <= len(video.scenes):
            by_scene.setdefault(n, []).append(f)
        else:
            loose.append(f)
    if not by_scene or any(not f.startswith(MINOR) and "failed to render" in f for f in loose):
        return _repair_whole(video, failures)
    # scenes whose only failures are minor aren't worth a call
    todo = sorted(n for n, fs in by_scene.items() if any(_rank(f) == 0 if broken_only else not f.startswith(MINOR) for f in fs))
    if not todo:
        return video
    batches = [todo[i : i + 3] for i in range(0, len(todo), 3)]

    def fix(batch: list[int]) -> dict:
        first = batch[0]
        later = {r for s in video.scenes[batch[-1]:] for b in s.beats for a in b.actions
                 for r in [a.get("id"), *(a.get("ids") or [])] if isinstance(r, str)}
        parts = []
        for n in batch:
            fs = sorted((f for f in by_scene[n] if not broken_only or _rank(f) == 0), key=_rank)[:15]
            scene = {"index": n, **video.scenes[n - 1].model_dump(exclude_none=True)}
            parts.append(f"Scene {n}:\n{json.dumps(scene, ensure_ascii=False)}\n\nFailures in scene {n} (minor ones last, "
                         f"fix those only where it's free):\n" + "\n".join(f"- {f}" for f in fs))
        prompt = (f"Palette: {json.dumps(video.palette)}\n\n"
                  f"Objects on the canvas when scene {first} starts (reuse them by id):\n{_registry(video.scenes[:first - 1]) or '(none)'}\n\n"
                  f"Later scenes use these ids, so keep any of them your scenes add or move: {', '.join(sorted(later)) or '(none)'}\n\n"
                  + "\n\n".join(parts)
                  + f"\n\nReturn only the beats you change, in scenes {', '.join(map(str, batch))}.")
        err = ""
        for _ in range(2):
            reply = _ask_json(_systems(video)[1], prompt + (f"\n\nYour last fix couldn't be applied: {err}\nReply again." if err else ""), effort="low", tier="bulk", step="repair")
            try:
                return _beat_patch(video, reply, batch)
            except llm.LimitError:
                raise
            except (llm.LLMError, ValidationError, ValueError, TypeError) as e:
                err = str(e)[:500]
        raise llm.LLMError(f"the repair of scenes {batch} couldn't be applied: {err}")

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [(b, pool.submit(fix, b)) for b in batches]
    out, base = video, _refs(video)
    for batch, fut in futures:
        try:
            patched = out.model_copy(deep=True)
            for (si, bi), part in fut.result().items():
                if bi:
                    patched.scenes[si - 1].beats[bi - 1] = part
                else:
                    patched.scenes[si - 1].check = part
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            log(f"repair of scenes {batch} skipped: {e}")
            continue
        # a scene that drops or renames an object another scene uses breaks that scene: keep the old one
        if _refs(patched) > base:
            log(f"repair of scenes {batch} dropped: it broke object references")
            continue
        out = patched
    return out


def _beat_patch(video: Video, reply: dict, scenes: list[int]) -> dict[tuple[int, int], MotionBeat | SceneCheck]:
    """A beat repair's reply as {(scene, beat): new beat}, every beat checked to exist; a scene's
    new check question is under (scene, 0)."""
    beats = reply.get("beats") if isinstance(reply, dict) else None
    if not isinstance(beats, list):
        raise llm.LLMError('reply with {"beats": [...]}')
    out = {}
    for b in beats:
        si, bi = int(b.get("scene", 0)), int(b.get("beat", 0))
        if si not in scenes or not 1 <= bi <= len(video.scenes[si - 1].beats):
            raise llm.LLMError(f"scene {si} beat {bi} isn't one of the beats you were sent (scenes {scenes})")
        out[(si, bi)] = MotionBeat.model_validate({k: v for k, v in b.items() if k not in ("scene", "beat")})
    for c in reply.get("checks") or []:
        si = int(c.get("scene", 0))
        if si not in scenes:
            raise llm.LLMError(f"a check for scene {si}, which you weren't sent (scenes {scenes})")
        out[(si, 0)] = SceneCheck.model_validate(c.get("check"))
    return out


def _keep_better(old: tuple, new: tuple, log=lambda m: None) -> Video:
    """After a repair is rendered: any scene with more real failures than before the repair goes
    back to its old version (unless that would break an object reference)."""
    (ov, of, ob), (nv, nf, nb) = old, new
    if len(ov.scenes) != len(nv.scenes):
        return nv
    def count(fails, beats):
        c: dict[int, int] = {}
        for f in fails:
            n = _scene_of(f, beats)
            if n and not f.startswith(MINOR):
                c[n] = c.get(n, 0) + 1
        return c
    was, now = count(of, ob), count(nf, nb)
    out = nv
    for n in range(1, len(nv.scenes) + 1):
        if now.get(n, 0) > was.get(n, 0) and nv.scenes[n - 1] != ov.scenes[n - 1]:
            trial = out.model_copy(deep=True)
            trial.scenes[n - 1] = ov.scenes[n - 1].model_copy(deep=True)
            if _refs(trial) <= _refs(out):
                log(f"scene {n}: the repair made it worse ({was.get(n, 0)} -> {now.get(n, 0)} failures); kept the old scene")
                out = trial
    return out


def revise(lesson: Lesson, note_name: str, body: str, notes: str, scene: int | None = None, log=lambda m: None) -> Video:
    """The creator's notes on a finished video ("scene 3 is too fast", "label the axes"): the
    storyboard is rewritten to apply them, saved as the newest storyboard, and then rendered,
    verified and repaired like a new video."""
    if not lesson.video:
        raise ValueError("this lesson has no video to revise")
    where = f"Scene {scene}: " if scene else ""
    asks = [f"{where}The video's creator watched it and wants this changed: {line.strip()}"
            for line in notes.splitlines() if line.strip()]
    if not asks:
        raise ValueError("say what should change")
    log("Revising the storyboard")
    video = _repair_whole(lesson.video, asks)
    out = FILM / lesson.id
    out.mkdir(parents=True, exist_ok=True)
    nums = [int(p.stem.split("-")[1]) for p in out.glob("storyboard-*.json") if p.stem.split("-")[1].isdigit()]
    (out / f"storyboard-{max(nums, default=0) + 1}.json").write_text(video.model_dump_json(indent=1, exclude_none=True), encoding="utf-8")
    # resume picks up the storyboard just saved and takes it through render, verify, repair
    work = lesson.model_copy(deep=True)
    work.video = video
    return make_video(work, note_name, body, log=log, resume=True)[0]


def _systems(video: Video) -> tuple[str, str]:
    """(whole-storyboard repair, beat repair) prompts: a vertical short has its own rules."""
    if video.format == "vertical":
        from . import shorts
        return shorts.REPAIR_SYSTEM, shorts.BEAT_REPAIR_SYSTEM
    return REPAIR_SYSTEM, BEAT_REPAIR_SYSTEM


def _repair_whole(video: Video, failures: list[str]) -> Video:
    failures = sorted(failures, key=_rank)  # the ones that matter first
    prompt = (f"Storyboard:\n{video.model_dump_json(exclude_none=True)}\n\nFailures to fix (minor ones last, "
              f"fix those only where it's free):\n" + "\n".join(f"- {f}" for f in failures[:60]))
    # the reply carries only the changed scenes (rewriting a ~30k-token storyboard to change two
    # scenes was most of a video's cost); medium effort, since the failures say what to fix
    err = ""
    for _ in range(2):
        patch = _ask_json(_systems(video)[0], prompt + (f"\n\nYour last fix couldn't be applied: {err}\nReply again." if err else ""), effort="low", tier="bulk", step="repair")
        try:
            return apply_patch(video, patch)
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            err = str(e)[:800]
    raise llm.LLMError(f"the repair couldn't be applied: {err[:300]}")


SAY_SYSTEM = """\
You prepare a lesson's narration for a text-to-speech voice. The captions keep the original text;
the voice reads your version. Change ONLY words the voice would say wrong, mostly math:
- a capital letter naming a matrix, set, or point: "A" -> "Ay" (the voice says the article "uh"
  for a bare "A"), "B" -> "Bee", "C" -> "See", "U" -> "You", "W" -> "Double-you", "I" -> "Eye"
  when it's the identity matrix (leave the pronoun "I" alone)
- a lowercase variable letter: "x" -> "ex", "u" -> "you", "v" -> "vee", "y" -> "why", "a" -> "ay"
  only when it's a variable (never the article "a")
- a letter-digit name: "R2" -> "R-two", "R4" -> "R-four", "x1" -> "ex-one", "v2" -> "vee-two"
- leave already-spoken forms ("x one", "lambda", "A transpose") and ordinary words as they are
A sentence-initial "A" is the matrix when a verb follows ("A reflects", "A has", "A times"), and
the article when a noun follows ("A matrix", "A vector").
Every replacement is ONE word (join with hyphens), so the line keeps exactly as many
space-separated words as the original; keep all punctuation attached as it was.
Reply with one JSON object and nothing else: {"say": {"<line number>": "<spoken line>", ...}}
listing only the lines you changed (an empty object if none need it)."""


def add_pronunciation(video: Video) -> int:
    """Fill each beat's `say` where the voice would mispronounce the caption. Returns how many
    lines changed. A spoken line that doesn't keep the caption's word count is dropped."""
    beats = [b for s in video.scenes for b in s.beats]
    lines = "\n".join(f"{i}: {b.narration}" for i, b in enumerate(beats, 1))
    data = _ask_json(SAY_SYSTEM, f"Narration, one numbered line per sentence:\n{lines}", effort="low", tier="light", step="say")
    changed = 0
    for k, spoken in (data.get("say") or {}).items():
        try:
            b = beats[int(k) - 1]
        except (ValueError, IndexError):
            continue
        spoken = str(spoken).strip()
        if spoken and spoken != b.narration and len(spoken.split()) == len(b.narration.split()):
            b.say = spoken
            changed += 1
    return changed


def apply_patch(video: Video, patch: dict) -> Video:
    """Merge a repair reply: scenes by 1-based index replace the originals. A reply that is a whole
    storyboard (every scene, no indexes) replaces it."""
    scenes = patch.get("scenes") if isinstance(patch, dict) else None
    if not isinstance(scenes, list) or not scenes:
        raise llm.LLMError("the repair changed no scenes")
    def keep(new: MotionScene, old: MotionScene) -> MotionScene:
        # a repair rewrites a scene's beats; its part and misconception stay unless it changes them
        new.part = new.part or old.part
        new.misconception = new.misconception or old.misconception
        return new

    if all("index" not in s for s in scenes) and len(scenes) == len(video.scenes):
        whole = Video.model_validate({"palette": patch.get("palette") or video.palette, "scenes": scenes,
                                      "parts": [p.model_dump() for p in video.parts], "format": video.format})
        whole.scenes = [keep(n, o) for n, o in zip(whole.scenes, video.scenes)]
        return whole
    out = video.model_copy(deep=True)
    for s in scenes:
        i = int(s.get("index", 0)) - 1
        if not 0 <= i < len(out.scenes):
            raise llm.LLMError(f"the repair named scene {i + 1}, but the storyboard has {len(out.scenes)}")
        out.scenes[i] = keep(MotionScene.model_validate({k: v for k, v in s.items() if k != "index"}), out.scenes[i])
    if isinstance(patch.get("palette"), dict) and patch["palette"]:
        out.palette = patch["palette"]
    return out


# ---------------------------------------------------------------- static checks


def _phrase_in(phrase: str, narration: str) -> bool:
    p, w = _norm_words(phrase), _norm_words(narration)
    return bool(p) and any(w[i : i + len(p)] == p for i in range(len(w) - len(p) + 1))


def _ids_made(obj: dict) -> list[str]:
    t, i = obj.get("type"), obj.get("id", "")
    out = [i]
    if t == "array":
        n = len(obj.get("values") or [])
        out += [f"{i}[{k}]" for k in range(n)] + [f"{i}#{k}" for k in range(n)]
    elif t == "tree":
        def walk(node, parent=None):
            if not node:
                return
            nid = str(node.get("id", node.get("label")))
            out.append(nid)
            if parent:
                out.append(f"{parent}-{nid}")
            for c in node.get("children") or []:
                walk(c, nid)
        walk(obj.get("root"))
    elif t == "math":
        out += [f"{i}.{term.get('id')}" for term in obj.get("terms") or []]
    elif t == "code":
        out += [f"{i}:{k + 1}" for k in range(len(obj.get("lines") or []))]
    return out


STRETCH = re.compile(r"^Scene (\d+) beat (\d+): the edge (\S+) now stretches")


def _unique_ids(video: Video) -> list[str]:
    """An object added under an id that's still on screen (two equations both called "m") gets its
    own id, and the later references move to it: otherwise the engine takes the old object over and
    the parts they share leave the old picture. A reference made while the camera is in the old
    object's scene (a recap visiting it) still means the old one. Changes `video` in place."""
    done = []
    split = re.compile(r"^([^.\[#:]+)(.*)$")  # "m.t4" -> "m", ".t4"; "a[3]" -> "a", "[3]"
    versions: dict[str, list[list]] = {}  # storyboard id -> [[actual id, home scene], ...], newest last
    live: set[str] = set()  # actual ids on screen (every copy, not just the newest)
    taken = {o.get("id") for sc in video.scenes for b in sc.beats for a in b.actions
             for o in (a.get("objs") or ([a["obj"]] if a.get("obj") else [])) if isinstance(o, dict)}

    def pick(base, view):
        vs = versions.get(base)
        if not vs:
            return None
        here = [v for v in vs if v[1] == view]
        return (here or vs)[-1]

    def resolve(ref, view):
        if not isinstance(ref, str) or not (m := split.match(ref)):
            return ref
        v = pick(m[1], view)
        return v[0] + m[2] if v else ref

    for si, sc in enumerate(video.scenes, 1):
        view = si
        for b in sc.beats:
            for a in b.actions:
                do = a.get("do")
                if do == "camera":
                    view = a["scene"] if isinstance(a.get("scene"), int) else si if a.get("reset") else view
                for k in ("id", "a", "b", "array", "target", "on"):
                    if do != "add" and k in a:
                        a[k] = resolve(a[k], view)
                for k in ("ids", "focus"):
                    if isinstance(a.get(k), list):
                        a[k] = [resolve(x, view) for x in a[k]]
                if do == "add":
                    for o in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
                        if not isinstance(o, dict):
                            continue
                        for k in ("from", "to", "on", "follow", "target"):
                            if k in o:
                                o[k] = resolve(o[k], view)
                        oid = o.get("id")
                        if any(v[0] in live for v in versions.get(oid, [])):
                            n = 2
                            while f"{oid}_{n}" in taken:
                                n += 1
                            new = f"{oid}_{n}"
                            taken.add(new)
                            o["id"] = new
                            versions[oid].append([new, si])
                            live.add(new)
                            done.append(f"scene {si}: a second {oid!r} added while the first was on screen is now {new!r}")
                        elif oid:
                            versions[oid] = [[oid, si]]
                            live.add(oid)
                if do == "exit" and isinstance(a.get("id"), str):
                    live.discard(a["id"])
                if do == "move" and isinstance(a.get("id"), str):
                    for vs in versions.values():
                        for v in vs:
                            if v[0] == a["id"]:
                                v[1] = si
    return done


def auto_fix(video: Video) -> tuple[Video, list[str]]:
    """Mechanical fixes applied before a video ships, whatever the repair rounds left behind.
    An object added under an id that's still on screen gets its own id (_unique_ids). A line whose
    ends end up in different scenes would streak across the canvas between them, so it exits on the
    same word that moves its end away."""
    video = video.model_copy(deep=True)
    done = _unique_ids(video)
    for _ in range(20):  # each exit can expose the next stretched line
        hit = next((m for f in static_check(video) for m in [STRETCH.match(f)] if m), None)
        if not hit:
            break
        si, bi, eid = int(hit.group(1)), int(hit.group(2)), hit.group(3)
        beat = video.scenes[si - 1].beats[bi - 1]
        k = next((i for i, a in enumerate(beat.actions) if a.get("do") == "move" and a.get("at")), None)
        if k is None:
            k = next((i for i, a in enumerate(beat.actions) if a.get("at")), None)
        if k is None:
            break
        # the line leaves on the same word, just before its end starts to travel
        beat.actions.insert(k, {"do": "exit", "id": eid, "at": beat.actions[k]["at"]})
        done.append(f"scene {si} beat {bi}: line {eid} exits as its end moves to another scene")
    return video, done


# what narration calls a symbol on screen: a matrix (capital letter), a vector or scalar (these
# lowercase letters; "a" is the article), lambda
SYMBOL_LOWER = set("bcpquvwxyk")
# after a sentence-initial "A", these mean A is the matrix ("A has…"), not the article ("A matrix…")
MATRIX_VERBS = {"has", "is", "times", "equals", "maps", "sends", "reflects", "rotates", "stretches", "acts", "and", "or",
                "must", "can", "would", "will", "does", "gives", "becomes", "transpose", "inverse", "squared", "minus", "plus"}
NOT_MATRIX = {"am", "will", "think", "have", "know", "said", "can", "need", "want", "mean", "was", "had"}  # "I" the pronoun


def _narrated_symbols(narration: str) -> set[str]:
    words = narration.split()
    out = set()
    for i, raw in enumerate(words):
        w = re.sub(r"^[^\w]+|[^\w]+$", "", raw)
        nxt = re.sub(r"[^\w]", "", words[i + 1]).lower() if i + 1 < len(words) else ""
        start = i == 0 or words[i - 1][-1:] in ".?!:"
        if w.lower() == "lambda":
            out.add("λ")
        elif len(w) == 1 and w.isupper():
            if w == "A" and start and nxt.isalpha() and len(nxt) > 1 and nxt not in MATRIX_VERBS:
                continue  # "A matrix is…": the article
            if w == "I" and nxt in NOT_MATRIX:
                continue
            out.add(w)
        elif len(w) == 1 and w in SYMBOL_LOWER:
            out.add(w)
    return out


def _shown_symbols(text: str) -> set[str]:
    """The letters an on-screen label or equation shows: "A", "\\mathbf x", "x_1", "Ax", "λ = 2"."""
    t = re.sub(r"\\lambda\b", " λ ", str(text)).replace("ℝ", " R ").replace("\\mathbb{R}", " R ")
    t = re.sub(r"\\(?:mathbf|vec|hat|bar|boldsymbol|mathrm|text)\b", " ", t)
    t = re.sub(r"\\[A-Za-z]+", " ", t)
    out = set("λ" if "λ" in t else "")
    for tok in re.findall(r"[A-Za-z]+", t):
        if len(tok) == 1:
            out.add(tok)
        elif len(tok) <= 3 and all(c in SYMBOL_LOWER or c.isupper() for c in tok):
            out.update(tok)  # Ax, APx, cu: a product of symbols
    return out


def _unshown(video: Video) -> list[str]:
    """Beats whose narration names a symbol (A, x, λ…) that nothing on screen shows during the beat:
    a viewer can't follow "multiply A by x" with no A in sight."""
    shows: dict[str, set[str]] = {}  # live object id -> symbols it shows
    home: dict[str, int] = {}
    parts: dict[str, list[str]] = {}
    fails = []

    def gone(i):
        for m in parts.pop(i, [i]):
            shows.pop(m, None)
        shows.pop(i, None)

    for si, sc in enumerate(video.scenes, 1):
        view = si
        for bi, b in enumerate(sc.beats, 1):
            seen: set[str] = set()

            def look():
                seen.update(*(v for k, v in shows.items() if home.get(k) == view))

            look()
            for a in b.actions:
                do = a.get("do")
                if do == "add":
                    for o in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
                        if not isinstance(o, dict) or not o.get("id"):
                            continue
                        i = o["id"]
                        if o.get("type") == "math":
                            parts[i] = [f"{i}.{t.get('id')}" for t in o.get("terms") or []]
                            for t in o.get("terms") or []:
                                shows[f"{i}.{t.get('id')}"] = _shown_symbols(t.get("tex", ""))
                                home[f"{i}.{t.get('id')}"] = si
                        elif o.get("type") == "axes":
                            shows[i] = _shown_symbols(" ".join(map(str, o.get("labels") or [])))
                        else:
                            shows[i] = _shown_symbols(" ".join(str(o.get(k) or "") for k in ("text", "label", "tag"))
                                                      + " " + " ".join(map(str, o.get("values") or [])))
                        home[i] = si
                elif do == "math" and a.get("id"):
                    i = a["id"]
                    gone(i)
                    parts[i] = [f"{i}.{t.get('id')}" for t in a.get("terms") or []]
                    for t in a.get("terms") or []:
                        shows[f"{i}.{t.get('id')}"] = _shown_symbols(t.get("tex", ""))
                        home[f"{i}.{t.get('id')}"] = home.get(i, si)
                    shows[i] = set()
                elif do == "morph" and a.get("id") in shows and (a.get("text") is not None or a.get("label") is not None):
                    shows[a["id"]] = shows[a["id"]] | _shown_symbols(str(a.get("text") or a.get("label") or ""))
                elif do == "exit" and a.get("id"):
                    look()  # it was on screen until it left
                    gone(a["id"])
                elif do == "move" and a.get("id"):
                    for m in parts.get(a["id"], []) + [a["id"]]:
                        home[m] = si
                elif do == "camera":
                    if a.get("scene") is not None and isinstance(a.get("scene"), int):
                        view = a["scene"]
                    elif a.get("reset"):
                        view = si
                look()
            missing = _narrated_symbols(b.narration) - seen
            if missing:
                names = ", ".join(sorted(missing))
                fails.append(f"Scene {si} beat {bi}: the narration names {names} but nothing on screen shows or labels "
                             f"{'it' if len(missing) == 1 else 'them'}, so a viewer can't tell what it means. While it's talked "
                             f"about, keep {names} on screen and labeled (a matrix gets an \"A =\" term or tag beside it; "
                             f"don't exit it yet, or move it into this scene).")
    return fails


def _pointer_pairs(video: Video) -> list[str]:
    """Two pointers on one array that have moved together (the same step in the same beat, or one
    following the other) work as a pair (i and i+1 checking neighbors) and must keep moving together
    (RULES: pointers that work as a pair): one moving while its partner stays behind, or the two
    passing each other, looks like a mistake; landing on one box is noted. Pointers that move
    independently (j sweeping past i in a nested loop, lo and mid in a binary search) aren't checked."""
    fails = []
    cell = re.compile(r"^(.*)\[(-?\d+)\]$")
    where_at: dict[str, tuple[str, int]] = {}  # pointer id -> (array, index)
    follows: dict[str, tuple[str, int]] = {}  # follower id -> (leader id, offset)
    paired: set[tuple[str, str]] = set()

    def same_array(state):
        ids = sorted(state)
        return [(x, y) for x in ids for y in ids if x < y and state[x][0] == state[y][0]]

    for si, sc in enumerate(video.scenes, 1):
        for bi, b in enumerate(sc.beats, 1):
            start = dict(where_at)
            moved: set[str] = set()
            groups: list[list[dict]] = []  # actions on the same word fire together
            for a in b.actions:
                if groups and a.get("at") and a.get("at") == groups[-1][0].get("at"):
                    groups[-1].append(a)
                else:
                    groups.append([a])
            for group in groups:
                before = dict(where_at)
                for a in group:
                    objs = a.get("objs") or ([a["obj"]] if a.get("obj") else [])
                    for o in objs if a.get("do") == "add" else []:
                        if isinstance(o, dict) and o.get("type") == "pointer" and (m := cell.match(str(o.get("target", "")))):
                            where_at[o["id"]] = (m[1], int(m[2]))
                            if o.get("follow"):
                                follows[o["id"]] = (o["follow"], int(o.get("offset") or 1))
                                paired.add(tuple(sorted((o["id"], o["follow"]))))
                    if a.get("do") == "pointer" and (m := cell.match(str(a.get("target", "")))):
                        where_at[a["id"]] = (m[1], int(m[2]))
                        moved.add(a["id"])
                        for f, (lead, off) in follows.items():
                            if lead == a["id"] and f in where_at:
                                where_at[f] = (m[1], int(m[2]) + off)
                                moved.add(f)
                    if a.get("do") == "exit" and a.get("id") in where_at:
                        where_at.pop(a["id"])
                for x, y in same_array(where_at):
                    if (x, y) not in paired or x not in before or y not in before:
                        continue
                    i0, j0, i1, j1 = before[x][1], before[y][1], where_at[x][1], where_at[y][1]
                    if (i0, j0) == (i1, j1):
                        continue
                    tag = f"Scene {si} beat {bi}: the pair {x!r} and {y!r} on {where_at[x][0]!r} (\"{group[0].get('at', '')}\")"
                    if (i0 - j0) * (i1 - j1) < 0:
                        fails.append(f"{tag} pass each other ({i0},{j0} -> {i1},{j1}). Move them together on the same word, "
                                     f"or give one \"follow\" so it rides along.")
                    elif i1 == j1:
                        fails.append(f"{MINOR}{tag} land on the same box ({i1}) for a moment. Unless that's the point, move "
                                     f"them together on the same word, or give one \"follow\".")
            for x, y in same_array(where_at):
                if x not in start or y not in start or start[x][0] != start[y][0]:
                    continue
                dx, dy = where_at[x][1] - start[x][1], where_at[y][1] - start[y][1]
                if (x, y) in paired and (x in moved) != (y in moved):
                    left = y if x in moved else x
                    fails.append(f"Scene {si} beat {bi}: {x!r} and {y!r} move as a pair on {where_at[x][0]!r}, but only one moved "
                                 f"and {left!r} was left behind (now {where_at[x][1]},{where_at[y][1]}). Move both, or give "
                                 f"{left!r} \"follow\" so it rides along.")
                    paired.discard((x, y))  # reported once; it's no longer moving as a pair
                elif x in moved and y in moved:
                    if dx == dy != 0:
                        paired.add((x, y))  # the same step together: a pair from here on
                    else:
                        paired.discard((x, y))
    return fails


VARIANT_SYSTEM = """\
A learner just missed a quick check in a lesson video, then rewatched the part of the scene that
answers it. Write ONE new multiple-choice question on the same idea from another angle (other
numbers, another case, or the idea run backward) so that remembering the first question's answer
doesn't answer it. 3-4 choices, the wrong ones real misconceptions; "answer" is the exact text of
the right choice; "explanation" is two or three plain sentences saying why. Math as inline LaTeX in
$…$. Use American English. Reply with one JSON object and nothing else:
{"question": str, "choices": [str], "answer": str, "explanation": str}"""


def check_variant(lesson: Lesson, si: int) -> SceneCheck:
    """The second question for scene `si`'s check (written by the storyboard, or now for an older video)."""
    sc = lesson.video.scenes[si]
    if sc.check.variant:
        return sc.check.variant
    first = sc.check.model_dump(exclude={"variant"})
    prompt = (f"Lesson: {lesson.title}\nScene: {sc.heading}\nWhat the scene says:\n"
              + "\n".join(b.narration for b in sc.beats) + f"\n\nThe question they missed:\n{json.dumps(first, ensure_ascii=False)}")
    for _ in range(2):
        got = SceneCheck.model_validate(_ask_json(VARIANT_SYSTEM, prompt, effort="low", tier="light", step="checks"))
        if got.answer in got.choices and got.question.strip() != sc.check.question.strip():
            return got.model_copy(update={"variant": None})
    raise llm.LLMError("the new question didn't hold together (its answer isn't one of its choices)")


def _predict_fails(si: int, sc: MotionScene) -> list[str]:
    """A concept scene asks the learner to commit to a guess before its payoff (see schema.Predict)."""
    where = f"Scene {si} ({sc.heading})"
    asks = [bi for bi, b in enumerate(sc.beats) if b.predict]
    pay = next((bi for bi, b in enumerate(sc.beats) if any(a.get("do") == "payoff" for a in b.actions)), None)
    fails = []
    if len(asks) > 1:
        fails.append(f"{where} has {len(asks)} predict prompts; give it one, on the beat that asks the key question.")
    if sc.kind != "concept":
        if asks:
            fails.append(f"{where}: only concept scenes have a predict prompt.")
        return fails
    if pay is None:
        return fails  # the payoff count is reported on its own
    if not asks:
        fails.append(f"{where} has no predict prompt. Before its payoff, the beat that asks the key question out "
                     f"loud gets \"predict\" (prompt, 2-4 choices with the natural wrong guess, answer), so the "
                     f"learner commits to a guess before the reveal.")
    elif asks[0] >= pay:
        fails.append(f"{where}: the predict prompt is on beat {asks[0] + 1}, but the payoff lands on beat {pay + 1}. "
                     f"Put it on the beat that asks the question, before the payoff.")
    for bi in asks:
        p = sc.beats[bi].predict
        if p.choices and p.answer not in p.choices:
            fails.append(f"Scene {si} beat {bi + 1}: the predict answer isn't one of its choices.")
        if p.choices and not 2 <= len(p.choices) <= 4:
            fails.append(f"Scene {si} beat {bi + 1}: a predict prompt has 2-4 choices, not {len(p.choices)}.")
    return fails


def static_check(video: Video) -> list[str]:
    """The rules that can be checked from the storyboard alone."""
    fails = _pointer_pairs(video)
    scenes = video.scenes
    if video.format == "vertical":
        from .shorts import short_fails
        fails += short_fails(video)
    else:
        if scenes[0].kind != "hook":
            fails.append("Scene 1 must be the hook (kind \"hook\").")
        if scenes[-1].kind != "recap":
            fails.append("The last scene must be a recap (kind \"recap\") replaying the key transforms.")
    known: set[str] = set()
    home: dict[str, int] = {}  # object id -> the scene (1-based) whose region it's in
    groups: dict[str, list[str]] = {}
    edges: dict[str, tuple[str, str]] = {}  # edge id -> (from, to)
    stretched: set[str] = set()
    axes_ids: dict[str, dict] = {}  # axes object id -> its spec (for placing things on it)
    live: dict[str, int] = {}  # added object id -> the scene it was added in, until it exits
    palette = set(video.palette)
    for si, sc in enumerate(scenes, 1):
        view = si  # the scene region the camera is showing
        payoffs = sum(1 for b in sc.beats for a in b.actions if a.get("do") == "payoff")
        if sc.kind == "concept" and payoffs != 1:
            fails.append(f"Scene {si} ({sc.heading}) has {payoffs} payoffs; a concept scene has exactly one.")
        if sc.kind == "concept" and not sc.check:
            fails.append(f"Scene {si} ({sc.heading}) needs a check question.")
        if sc.kind == "concept" and not sc.misconception.strip():
            fails.append(f"Scene {si} ({sc.heading}) has no \"misconception\": give it the wrong idea a beginner "
                         f"holds about it (stated so it sounds right), offer it among the predict choices, and "
                         f"show it tried on screen and breaking before the fix.")
        if sc.check and sc.check.answer not in sc.check.choices:
            fails.append(f"Scene {si} check: the answer isn't one of the choices.")
        if sc.check and sc.check.variant and sc.check.variant.answer not in sc.check.variant.choices:
            fails.append(f"Scene {si} check: the variant's answer isn't one of its choices.")
        fails += _predict_fails(si, sc)
        added = [o for b in sc.beats for a in b.actions if a.get("do") == "add"
                 for o in (a.get("objs") or ([a["obj"]] if a.get("obj") else [])) if isinstance(o, dict)
                 and o.get("type") not in ("edge", "arrow", "title")]
        for o in added:  # a picture by a name the icon set doesn't have would draw a question mark
            if o.get("type") == "icon" and not icons.exists(str(o.get("icon", ""))):
                fails.append(f"Scene {si}: no icon called \"{o.get('icon')}\" (icon {o.get('id')}). "
                             f"Close ones: {', '.join(icons.suggest(str(o.get('icon', '')))) or 'none'}.")
        for b in sc.beats:
            for a in b.actions:
                if a.get("do") == "morph" and a.get("icon") is not None and not icons.exists(str(a["icon"])):
                    fails.append(f"Scene {si}: morph {a.get('id')} into icon \"{a['icon']}\": there's no icon by that name. "
                                 f"Close ones: {', '.join(icons.suggest(str(a['icon']))) or 'none'}.")
        colored = [o for o in added if o.get("color") in palette]
        if len(added) >= 5 and len(colored) / len(added) > 0.6:
            fails.append(f"{MINOR}Scene {si} ({sc.heading}): {len(colored)} of {len(added)} objects carry a palette color, so "
                         f"the accent marks nothing. Make most of them ink or muted and color only the ones that are the concept.")
        for bi, b in enumerate(sc.beats, 1):
            where = f"Scene {si} beat {bi}"
            if not b.teach.strip():
                fails.append(f"{where}: 'teach' is empty (say what is being taught).")
            if len(b.narration.split()) > 30:
                fails.append(f"{where}: narration is {len(b.narration.split())} words; split it into one-idea beats.")
            if not b.actions:
                fails.append(f"{where}: nothing moves. Every beat needs at least one action.")
            # spoken-word gaps between actions (ENGRAM_WORD_GAP words). The beat after a payoff may hold
            # twice as long: the result sits still while the narration says what it means
            landed = bi > 1 and any(a.get("do") == "payoff" for a in sc.beats[bi - 2].actions)
            # a short moves faster: something new every few words, like a feed expects
            gap = (5 if video.format == "vertical" else settings.word_gap) * (2 if landed else 1)
            words = b.narration.split()
            normed = [re.sub(r"[^\w]+", "", w.lower()) for w in words]
            anchors = []
            for a in b.actions:
                ph = _norm_words(str(a.get("at", "")))
                for i in range(len(normed) - len(ph) + 1):
                    if ph and normed[i : i + len(ph)] == ph:
                        anchors.append(i)
                        break
            marks = sorted(set(anchors)) + [len(words)]
            prev = 0
            for m in marks:
                if m - prev > gap:
                    fails.append(f"{where}: {m - prev} words with nothing new: \"{' '.join(words[prev:m])}\". "
                                 f"Anchor an action inside that stretch (a focus shift, a build step, a morph, a camera move).")
                prev = m
            for a in b.actions:
                do = a.get("do")
                if a.get("at") and not _phrase_in(a["at"], b.narration):
                    fails.append(f"{where}: 'at' phrase {a['at']!r} isn't in the narration.")
                if do == "add":
                    for obj in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
                        if not isinstance(obj, dict):
                            continue
                        if obj.get("type") in ("text", "title") and len(str(obj.get("text", "")).split()) > 5:
                            fails.append(f"{where}: on-screen text {obj.get('text')!r} is a sentence; keep labels to 5 words (a caption can hold a short line).")
                        if obj.get("type") == "caption" and len(str(obj.get("text", "")).replace("**", "").split()) > 12:
                            fails.append(f"{where}: caption {obj.get('text')!r} is too long; keep captions to 12 words.")
                        if obj.get("type") == "title" and sc.kind == "concept":
                            fails.append(f"{where}: kinetic titles belong in the hook or recap, not an explanation scene.")
                        # objects are made in list order, so axes earlier in this same add already count
                        ax = axes_ids.get(obj["on"]) if obj.get("on") is not None else None
                        if obj.get("on") is not None and ax is None:
                            fails.append(f"{where}: {obj.get('id')!r} is placed on {obj['on']!r}, which isn't an axes object added before it.")
                        fw, fh = video.frame
                        for k, lo, hi in (("x", round(fw * 0.05), round(fw * 0.95)), ("y", round(fh * 0.05), round(fh * 0.95))):
                            v = obj.get(k)
                            if not isinstance(v, (int, float)):
                                continue
                            if obj.get("on") is not None:
                                # x, y are plane coordinates: check where they land in pixels
                                o_ = ax.get(k) if ax else None
                                if not isinstance(o_, (int, float)):
                                    continue
                                u = ax.get("unit") if isinstance(ax.get("unit"), (int, float)) and ax.get("unit") else 90
                                v = o_ + v * u if k == "x" else o_ - v * u
                            if not lo <= v <= hi:
                                shown = f"{k}={obj.get(k)} (pixel {v:g})" if obj.get("on") is not None else f"{k}={v}"
                                fails.append(f"{where}: {obj.get('id')} {shown} is outside the safe area ({lo}-{hi}).")
                        if obj.get("type") == "axes":
                            axes_ids[obj.get("id")] = obj
                        c = obj.get("color")
                        if c and c not in ("ink", "muted") and c not in palette:
                            fails.append(f"{where}: color {c!r} isn't in the palette.")
                        made = _ids_made(obj)
                        # an id that's still on screen can't be added again: the engine takes the old
                        # object over, and terms it shares with the new one leave the scene they were in
                        # (8 x 8 = 64 lost its 8 x 8 to a later equation also called "m")
                        if obj.get("id") in live:
                            fails.append(f"{where}: adds {obj.get('id')!r}, but the {obj.get('id')!r} added in scene "
                                         f"{live[obj.get('id')]} is still there. Give the new object its own id (or "
                                         f"exit the old one first, or transform the old one instead of adding).")
                        live[obj.get("id")] = si
                        known.update(made)
                        groups[obj.get("id")] = made
                        if obj.get("type") == "edge":
                            edges[obj.get("id")] = (obj.get("from"), obj.get("to"))
                        for m in made:
                            if "-" in m and obj.get("type") == "tree":
                                a_, _, b_ = m.partition("-")
                                edges[m] = (a_, b_)
                        for m in made:
                            home[m] = si
                refs = list(a.get("ids") or []) + [a.get(k) for k in ("id", "a", "b", "array", "target") if a.get(k)]
                if do == "move" and a.get("on") is not None and axes_ids.get(a["on"]) is None:
                    fails.append(f"{where}: {a.get('id')!r} is placed on {a['on']!r}, which isn't an axes object added before it.")
                if do == "camera":
                    refs = list(a.get("focus") or [])
                    n = a.get("scene")
                    if n is not None and not (isinstance(n, int) and 1 <= n <= si):
                        fails.append(f"{where}: camera scene {n!r} must be an earlier-or-current scene number, 1 to {si}.")
                    elif n is not None:
                        view = n
                    elif a.get("reset"):
                        view = si
                for r in refs:
                    # a pointer may step one slot past either end of an array (an index out of bounds,
                    # drawn as an empty slot): "a[8]" of an 8-box array is fine, "a[12]" isn't
                    past = re.match(r"^(.*)\[(-?\d+)\]$", str(r)) if do in ("pointer", "focus") else None
                    if past and f"{past[1]}[0]" in known and (int(past[2]) == -1 or f"{past[1]}[{int(past[2]) - 1}]" in known):
                        continue
                    if do != "add" and r not in known:
                        fails.append(f"{where}: {do} refers to {r!r}, which hasn't been added yet.")
                    elif do not in ("add", "move", "relayout") and r in home and home[r] != view:
                        fails.append(f"{where}: {do} uses {r!r}, which is in scene {home[r]}'s region, not on screen. "
                                     f"Move it into this scene first (move a whole tree/array/equation by its id), "
                                     f"or in the recap visit it with camera {{scene: {home[r]}}}.")
                if do == "exit" and a.get("id"):
                    edges.pop(a["id"], None)  # an exited line no longer follows its ends
                    live.pop(a["id"], None)
                if do == "move" and a.get("id"):
                    for m in groups.get(a["id"], [a["id"]]):
                        home[m] = si
                if do == "relayout" and a.get("root"):
                    made = _ids_made({"type": "tree", "id": a.get("id"), "root": a["root"]})
                    known.update(made)
                    for old_id in groups.get(a.get("id"), []):
                        edges.pop(old_id, None)
                    groups[a.get("id")] = made
                    for m in made:
                        if "-" in m:
                            x_, _, y_ = m.partition("-")
                            edges[m] = (x_, y_)
                    for m in made:
                        home[m] = si
                for eid, (x, y) in edges.items():
                    if eid not in stretched and x in home and y in home and home[x] != home[y]:
                        stretched.add(eid)
                        fails.append(f"{where}: the edge {eid} now stretches from scene {home[x]} to scene {home[y]}. "
                                     f"Move the whole tree/graph (by its id) instead of single nodes.")
                if do == "math":
                    terms = [f"{a.get('id')}.{t.get('id')}" for t in a.get("terms") or []]
                    known.update(terms)
                    for m in terms:
                        home[m] = home.get(a.get("id"), si)
                    groups[a.get("id")] = [a.get("id"), *terms]
    return fails + _unshown(video)


# ---------------------------------------------------------------- rendering


def _server_url() -> tuple[str, object | None]:
    """The running engram server, or a temporary one in this process."""
    import urllib.request

    url = f"http://{settings.host}:{settings.port}"
    try:
        urllib.request.urlopen(f"{url}/api/status", timeout=2)
        return url, None
    except Exception:
        pass
    import uvicorn

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config("engram.server:app", host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    return f"http://127.0.0.1:{port}", server


# filmstrip sampling: 3 frames a second. The checks look for 3-second stills and measure rest
# frames, which 3 fps resolves; 6 fps doubled the render time of a 15-minute video for nothing.
FRAME_STEP = 10 / 30


def render(video: Video, title: str, out: Path) -> dict:
    """Render the filmstrip (every 10th frame at 30fps) and measure it."""
    from PIL import Image, ImageChops, ImageDraw, ImageStat
    from playwright.sync_api import sync_playwright

    DRAFTS.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:12]
    (DRAFTS / f"{token}.json").write_text(json.dumps({"id": f"draft-{token}", "title": title, "summary": "", "video": video.model_dump(exclude_none=True)}), encoding="utf-8")
    if out.exists():
        shutil.rmtree(out)
    (out / "frames").mkdir(parents=True)
    base, server = _server_url()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            fw, fh = video.frame
            small = {"width": fw // 3, "height": fh // 3}  # the filmstrip: a third of the frame
            page = browser.new_page(viewport=small)
            page.goto(f"{base}/film.html#draft-{token}")
            page.wait_for_function("window.__film?.ready || window.__filmError", timeout=60000)
            err = page.evaluate("window.__filmError")
            if err:
                raise llm.LLMError(f"the film page failed: {err[:300]}")
            info = page.evaluate("({duration: __film.duration, beats: __film.beats, events: __film.events, texts: __film.texts})")
            step, t, frames = FRAME_STEP, 0.0, []
            rests = _rest_frames(info["beats"], step)
            layout = []
            while t <= info["duration"] + 1e-6:
                page.evaluate(f"__film.seek({t})")
                path = out / "frames" / f"{len(frames):05d}.png"
                page.screenshot(path=str(path))
                if len(frames) in rests:
                    # measured at full size: thin glyphs blur into the ground at filmstrip size. The
                    # measurement is advisory, so a frame that hangs is skipped, not a failed render.
                    try:
                        page.set_viewport_size({"width": fw, "height": fh})
                        page.evaluate(f"__film.seek({t})")
                        full = out / "rest" / f"{len(frames):05d}.png"
                        full.parent.mkdir(exist_ok=True)
                        page.screenshot(path=str(full), timeout=10000)
                        layout.append({"t": round(t, 3), "file": str(full), **page.evaluate("__film.layout()")})
                    except Exception:
                        pass
                    finally:
                        page.set_viewport_size(small)
                        page.evaluate(f"__film.seek({t})")
                frames.append({"t": round(t, 3), "file": str(path)})
                t += step
            browser.close()
    finally:
        (DRAFTS / f"{token}.json").unlink(missing_ok=True)
        if server is not None:
            server.should_exit = True

    # frame-to-frame change
    prev = None
    for f in frames:
        im = Image.open(f["file"]).convert("L").resize((fw // 12, fh // 12))
        f["diff"] = 0.0 if prev is None else ImageStat.Stat(ImageChops.difference(im, prev)).mean[0]
        prev = im

    # contact sheets: one per scene, a frame at each event (+0.4s) and each beat's end
    sheets = []
    by_scene: dict[int, list[tuple[float, str]]] = {}
    for b in info["beats"]:
        marks = [(m["t"] + 0.4, f"s{b['scene'] + 1} b{b['beat'] + 1} · {m['do']} \"{m['at']}\"") for m in b["moves"]]
        marks.append((b["end"] - 0.1, f"s{b['scene'] + 1} b{b['beat'] + 1} · end"))
        by_scene.setdefault(b["scene"], []).extend(marks)
    for si, marks in sorted(by_scene.items()):
        cells = []
        for tm, label in marks[:24]:
            k = min(len(frames) - 1, max(0, round(tm / step)))
            cells.append((frames[k]["file"], f"{frames[k]['t']:.1f}s {label}"))
        cw, ch = small["width"], small["height"]
        cols = 4 if fw > fh else 6  # a vertical short's tall frames: more to a row
        rows = (len(cells) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cw, rows * (ch + 30)), "white")
        draw = ImageDraw.Draw(sheet)
        for n, (file, label) in enumerate(cells):
            x, y = (n % cols) * cw, (n // cols) * (ch + 30)
            sheet.paste(Image.open(file).convert("RGB"), (x, y))
            draw.text((x + 8, y + ch + 4), label[: 90 if fw > fh else 50], fill=(20, 20, 20))
        path = out / f"scene-{si + 1:02d}.png"
        sheet.save(path)
        sheets.append(str(path))
    return {**info, "frames": frames, "sheets": sheets, "layout": layout}


def _rest_frames(beats: list[dict], step: float) -> set[int]:
    """Filmstrip frames where the picture should be at rest: each beat's end, and ~1.2s after
    each move that isn't already near it (the big moves settle in 34 frames)."""
    out = set()
    for b in beats:
        out.add(max(0, int((b["end"] - 0.12) / step)))
        for m in b["moves"]:
            if m["t"] + 1.2 < b["end"] - 0.4:
                out.add(int((m["t"] + 1.2) / step))
    return out


def _contrast(file: str, box: list[float]) -> float | None:
    """WCAG contrast inside a text box: the glyphs are one end of the luminance range, the ground
    the other (after motion-skills' check.js, MIT)."""
    from PIL import Image

    im = Image.open(file).convert("RGB")
    x, y, w, h = box
    x0, y0, x1, y1 = max(0, int(x)), max(0, int(y)), min(im.width, int(x + w + 1)), min(im.height, int(y + h + 1))
    if x1 - x0 < 3 or y1 - y0 < 3:
        return None
    lin = lambda v: v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    lum = sorted(0.2126 * lin(r / 255) + 0.7152 * lin(g / 255) + 0.0722 * lin(b / 255)
                 for r, g, b in im.crop((x0, y0, x1, y1)).get_flattened_data())
    # thin glyphs ("=", "-") cover only a few percent of their box, so take the extremes
    lo, hi = lum[int(len(lum) * 0.005)], lum[int(len(lum) * 0.995)]
    return (hi + 0.05) / (lo + 0.05)


def layout_check(film: dict) -> list[str]:
    """Text cut off by the frame, colliding with another object, too small, or low in contrast,
    measured on the filmstrip's rest frames. One finding per problem, at its first time."""
    fails, seen = [], set()
    beats = film["beats"]
    what = {"cut": "runs off the frame", "overlap-text": "overlaps the text of", "overlap-shape": "collides with"}
    for rest in film.get("layout", []):
        t = rest["t"]
        beat = next((b for b in beats if b["start"] <= t < b["end"] + 0.01), None)
        where = f"Scene {beat['scene'] + 1} beat {beat['beat'] + 1} ({t:.1f}s)" if beat else f"At {t:.1f}s"
        for f in rest["findings"]:
            key = (f["code"], f["id"], f.get("other"))
            if key in seen:
                continue
            seen.add(key)
            label = f"{f['id']} \"{f['text']}\""
            if f["code"] == "crowd":
                fails.append(f"{MINOR}{where}: {label} sits {max(f['gap'], 0)}px from {f['other']}; give them ~48px so they read as separate.")
            elif f["code"] == "small":
                fails.append(f"{where}: {label} is {f['px']}px tall at 1080p, too small to read on a phone; use size S (44px) or larger, or a bigger node/box.")
            elif f["code"] == "cut":
                fails.append(f"{where}: {label} {what['cut']}; keep it inside x 96-1824, y 54-1026 (or move the camera).")
            else:
                fails.append(f"{where}: {label} {what[f['code']]} {f['other']}; move one of them so ~48px separates them.")
        for tx in rest.get("texts", []):
            key = ("contrast", tx["id"])
            ratio = _contrast(rest["file"], tx["box"])
            if key in seen or ratio is None or not 1.15 < ratio < 3.0:  # ~1:1 is masked or not drawn yet
                continue
            seen.add(key)
            fails.append(f"{where}: {tx['id']} \"{tx['text']}\" has {ratio:.1f}:1 contrast against what's behind it (needs 3:1); "
                         f"change its color or what it sits on.")
    return fails


# ---------------------------------------------------------------- verification (section 9)


def verify(video: Video, film: dict) -> tuple[list[str], str]:
    """Measured fail conditions, plus the beat-by-beat table as markdown."""
    fails = []
    beats, events = film["beats"], sorted(film["events"], key=lambda e: e["at"])
    rows = ["| Time | What is being taught | What moves | Synced word |", "|---|---|---|---|"]
    for b in beats:
        moves = ", ".join(m["do"] for m in b["moves"]) or "—"
        words = ", ".join(f"\"{m['at']}\"" for m in b["moves"] if m["at"]) or "—"
        rows.append(f"| {b['start']:.1f}–{b['end']:.1f}s | {b['teach'] or '**(empty)**'} | {moves} | {words} |")
    table = "\n".join(rows)

    # the holds after a payoff: the payoff beat's end through the next beat of its scene, where the
    # result sits still while the narration says what it means (RULES: "Let it land")
    holds = []
    for i, b in enumerate(beats):
        if b["payoff"]:
            after = beats[i + 1] if i + 1 < len(beats) and beats[i + 1]["scene"] == b["scene"] else None
            holds.append((b["speech_end"], after["end"] if after else b["end"]))
    held = lambda t0, t1: any(h0 - 0.2 <= t0 and t1 <= h1 + 0.2 for h0, h1 in holds) or \
        any(h0 <= t1 and t0 <= h1 and t1 - t0 <= 5.0 for h0, h1 in holds)
    # any 4-second window with nothing new, outside a hold
    times = [e["at"] for e in events]
    for a, b in zip(times, times[1:]):
        if b - a > 4.0 and not held(a, b):
            beat = next((x for x in beats if x["start"] <= a + 0.01 < x["end"] + 0.01), None)
            where = f" (scene {beat['scene'] + 1} beat {beat['beat'] + 1}: \"{beat['narration'][:70]}\")" if beat else ""
            fails.append(f"Nothing new happens from {a:.1f}s to {b:.1f}s{where}; add a build step, transform, highlight, or camera move.")
    for b in beats:
        if not b["teach"]:
            fails.append(f"Scene {b['scene'] + 1} beat {b['beat'] + 1}: 'teach' is empty.")

    # adjacent filmstrip frames that look the same for more than 1.5s, outside post-reveal pauses
    frames, run = film["frames"], []
    # the intentional pause after a payoff: from the snap until the pause after it ends
    snaps = [e["at"] for e in events if e["do"] == "payoff"]
    pauses = [(t, t + 2.2) for t in snaps] + [(b["speech_end"], b["end"]) for b in beats if b["payoff"]] + holds
    def flush():
        if len(run) * FRAME_STEP > 3.0:  # holds are allowed while narration explains what is on screen; ~3.5s max
            t0, t1 = run[0]["t"], run[-1]["t"]
            if not any(p0 - 0.2 <= t0 and t1 <= p1 + 0.2 for p0, p1 in pauses):
                fails.append(f"The picture doesn't change from {t0:.1f}s to {t1:.1f}s; give that stretch motion tied to the narration.")
    for f in frames[1:]:
        if f["diff"] < 0.25:
            run.append(f)
        else:
            flush()
            run = []
    flush()

    # on-screen sentences duplicating narration
    narr = " ".join(b["narration"] for b in beats)
    for tx in film.get("texts", []):
        if len(tx["text"].split()) >= 4 and _phrase_in(tx["text"], narr):
            fails.append(f"On-screen text {tx['text']!r} repeats the narration; use a key term instead.")

    # pacing per scene
    for si, sc in enumerate(video.scenes):
        span = [b for b in beats if b["scene"] == si]
        if not span:
            continue
        dur = span[-1]["end"] - span[0]["start"]
        if sc.kind == "hook" and dur > 12:
            fails.append(f"The hook runs {dur:.0f}s; keep it under 10.")
        if sc.kind == "concept" and dur > 95:
            fails.append(f"Scene {si + 1} ({sc.heading}) runs {dur:.0f}s; split it (concept scenes are 30-90s).")
        if sc.kind == "short" and not 25 <= dur <= 55:
            fails.append(f"The short runs {dur:.0f}s; it must be 30-45 seconds (never over 55): "
                         + ("cut beats or words." if dur > 55 else "add a beat or two."))
    return fails, table


def review(video: Video, film: dict, table: str) -> list[str]:
    """Claude looks at the contact sheets for the problems pixels-and-timestamps can't catch."""
    wrong = "\n".join(f"Scene {si} ({sc.heading}): {sc.misconception}" for si, sc in enumerate(video.scenes, 1)
                      if sc.kind == "concept" and sc.misconception)
    prompt = (f"Beat-by-beat table:\n{table}\n\n" + (f"Each concept scene's misconception:\n{wrong}\n\n" if wrong else "")
              + "Contact sheets, one per scene, in order:\n" + "\n".join(film["sheets"]))
    data = llm.complete_json_with_images(REVIEW_SYSTEM, prompt, film["sheets"])
    out = []
    for i in data.get("issues", []) if isinstance(data, dict) else []:
        minor = MINOR if i.get("severity") == "minor" else ""
        out.append(f"{minor}Scene {i.get('scene')} beat {i.get('beat')}: {i.get('problem')} Fix: {i.get('fix')}")
    return out


# ---------------------------------------------------------------- the whole loop


LOCKED = ("(minor) The words are locked: keep every beat's narration and say, and each scene's check, exactly "
          "as they are (they're already recorded). Fix the picture only: actions, objects, palette.")

REDRAW_SYSTEM = f"""\
You redraw the pictures of a finished educational motion-graphics video. Its narration is already
recorded, so the words are fixed: keep every beat's "narration", "say", "teach" and "predict", and
the scene's "heading", "kind", "check", "part" and "misconception", exactly as given, with the same
beats in the same order. Rewrite each beat's "plan" and "actions" so the picture follows the rules
below as well as it can, above all: show the thing, not its name (an icon for every concrete thing
the narration names, with its own motion and sound), and keep what already works. Use American English.

{RULES}

{ENGINE_SPEC}

OUTPUT: {{"palette"?: {{...}}, "scenes": [the scenes you were given, each whole, same order]}}.
Include "palette" only if it changes. One JSON object and nothing else."""


def lock_words(new: Video, words: Video, fallback: Video | None = None) -> Video:
    """`new` with `words`' narration, pronunciation and quick checks put back, scene by scene. A
    scene whose beats no longer line up (added, dropped or merged) takes `fallback`'s version (the
    one before this change) or `words`' own; a changed number of scenes takes the fallback whole."""
    back = fallback if fallback is not None and len(fallback.scenes) == len(words.scenes) else words
    if len(new.scenes) != len(words.scenes):
        return back
    scenes = []
    for sc, old, prev in zip(new.scenes, words.scenes, back.scenes):
        if len(sc.beats) != len(old.beats):
            sc = prev
        sc = sc.model_copy(deep=True)
        for nb, ob in zip(sc.beats, old.beats):
            nb.narration, nb.say, nb.predict = ob.narration, ob.say, ob.predict
        sc.heading, sc.kind, sc.check, sc.part, sc.misconception = old.heading, old.kind, old.check, old.part, old.misconception
        scenes.append(sc)
    return new.model_copy(update={"scenes": scenes, "parts": words.parts, "format": words.format})


def redraw_board(lesson: Lesson, log=lambda m: None) -> Video:
    """The lesson's video with its pictures drawn again under today's rules and its words unchanged:
    a couple of scenes per call, each told what earlier scenes left on the canvas."""
    old = lesson.video
    if old is None:
        raise llm.LLMError("this lesson has no video to redraw")
    vertical = old.format == "vertical"
    if vertical:
        from . import shorts
        system = REDRAW_SYSTEM.replace(RULES, shorts.RULES).replace(ENGINE_SPEC, shorts.SHORT_ENGINE)
    else:
        system = REDRAW_SYSTEM
    palette = dict(old.palette)
    done: list[MotionScene] = []
    i, n = 0, len(old.scenes)
    while i < n:
        part = old.scenes[i : i + BATCH]
        first, last = i + 1, i + len(part)
        log(f"Redrawing the pictures (scenes {first}-{last} of {n})")
        prompt = (f"Lesson: {lesson.title}\nPalette: {json.dumps(palette, ensure_ascii=False)}\n\n"
                  + (f"Objects on the canvas after the earlier scenes (reuse them by id; move one into a scene first):\n"
                     f"{_registry(done) or '(none)'}\n\n" if done else "")
                  + f"Scenes {first}-{last} of {n} as they are now (scene numbers count from 1 for the whole video):\n"
                  + json.dumps([s.model_dump(exclude_none=True) for s in part], ensure_ascii=False)
                  + f"\n\nRedraw them. Reply with {{\"scenes\": [{len(part)} scenes]}} only.")
        data = _ask_json(system, prompt, effort="low", tier="bulk", step="redraw",
                         check=lambda d, k=len(part), a=first, b=last: batch_scenes(d, k, a, b))
        palette.update(data.get("palette") or {})
        got = Video(palette=palette, scenes=[MotionScene.model_validate({**x, "kind": p.kind}) for x, p in zip(data["scenes"], part)],
                    format=old.format)
        done += lock_words(got, old.model_copy(update={"scenes": list(part)})).scenes
        i += len(part)
    return Video(palette=palette, scenes=done, parts=old.parts, format=old.format)


def redraw(lesson: Lesson, note_name: str, body: str, log=lambda m: None) -> Video:
    """Redraw a finished video's pictures, then render, verify and repair it with its words locked."""
    return make_video(lesson, note_name, body, log=log, board=lambda: redraw_board(lesson, log), audit=False,
                      visual_review=lesson.video.format != "vertical", lock=lesson.video)[0]


def make_video(lesson: Lesson, note_name: str, body: str, context: str = "", rounds: int = 1,
               log=lambda m: None, visual_review: bool = True, resume: bool = False,
               board=None, audit: bool = True, lock: Video | None = None) -> tuple[Video, dict]:
    """Storyboard → render → verify → repair, until it passes or rounds run out. With `resume`,
    start from the newest saved storyboard (or the lesson's current video) instead of a new one.
    `board` writes the storyboard instead of `storyboard` (a short's); `audit` runs the new-student
    read-through of the first draft. With `lock` (the video as it was), every repair keeps its words:
    the narration and the quick checks stay exactly as recorded, so its voice is reused (redraw)."""
    def mend(video, failures, *a, **k):  # with a lock, a repair keeps the words
        fixed = repair(video, failures + ([LOCKED] if lock is not None else []), *a, **k)
        return fixed if lock is None else lock_words(fixed, lock, video)
    out = FILM / (lesson.id or "draft")
    out.mkdir(parents=True, exist_ok=True)
    saved = sorted((p for p in out.glob("storyboard-*.json") if p.stem.split("-")[1].isdigit()), key=lambda p: int(p.stem.split("-")[1]))
    first = int(saved[-1].stem.split("-")[1]) + 1 if saved else 1
    if resume and saved:
        video = Video.model_validate_json(saved[-1].read_text(encoding="utf-8"))
        log(f"resuming from {saved[-1].name}")
        try:
            prior = json.loads((out / "report.json").read_text(encoding="utf-8")).get("failures", [])
        except (OSError, ValueError):
            prior = []
        video = mend(video, static_check(video) + [f for f in prior if not f.removeprefix(MINOR).startswith("Scene")])
    elif resume and lesson.video:
        video = lesson.video
    else:
        log("Storyboarding the video")
        video = board() if board else storyboard(note_name, body, lesson, context, log=log, keep=out / "storyboard-partial.json")
        first = 1
    report: dict = {}
    before = None  # (video, failures, beats) the last repair started from
    for attempt in range(rounds + 1):
        # keep every storyboard: the expensive part shouldn't be lost to a render problem
        (out / f"storyboard-{first + attempt}.json").write_text(video.model_dump_json(indent=1, exclude_none=True), encoding="utf-8")
        fails = static_check(video)
        # the first draft also gets a new student's read-through of its narration, run while it renders
        audit = None
        if attempt == 0 and audit:
            from concurrent.futures import ThreadPoolExecutor

            pool = ThreadPoolExecutor(max_workers=1)
            audit = pool.submit(explain_audit, video, note_name)
            pool.shutdown(wait=False)
        log(f"Rendering and checking the video (round {attempt + 1})")
        try:
            film = render(video, lesson.title, out / "film")
        except Exception as e:  # the engine choked on something in the storyboard
            msg = str(e).split("\n")[0][:300]
            fails.append(f"The video failed to render ({msg}). Check every action's fields against the engine reference.")
            log(f"attempt {attempt + 1}: render failed: {msg}")
            if audit is not None:  # keep the read-through even when the render failed
                try:
                    fails += audit.result()
                except llm.LimitError:
                    raise
                except (llm.LLMError, ValidationError):
                    pass
                audit = None
            if before is not None:  # the repair broke the render: ship the version that rendered
                log("the repaired video didn't render; keeping the version before the repair")
                video = before[0]
                break
            if attempt == rounds:
                raise llm.LLMError(f"the video didn't render after {rounds + 1} attempts: {msg}")
            log(f"Fixing the video (round {attempt + 1})")
            video = mend(video, fails)
            continue
        if audit is not None:
            try:
                fails += audit.result()
            except llm.LimitError:
                raise
            except (llm.LLMError, ValidationError) as e:
                log(f"clarity read-through skipped: {e}")
            audit = None
        measured, table = verify(video, film)
        fails += measured + layout_check(film)
        checked = list(fails)  # measured the same way every round (the optional review isn't), so rounds compare
        over = llm.spent() > settings.video_budget
        if over:
            log(f"Over the video budget (${llm.spent():.2f} of ${settings.video_budget:.2f}): skipping the optional review"
                + (" and further repair" if attempt > 0 else "; one fix round of the broken scenes still runs"))
        if visual_review and len(fails) <= 5 and not over:
            try:
                fails += review(video, film, table)
            except llm.LimitError:
                raise  # stop here; the storyboard is saved and the lesson resumes after the reset
            except llm.LLMError as e:
                log(f"visual review skipped: {e}")
        report = {"attempt": attempt + 1, "failures": fails, "table": table, "duration": round(film["duration"], 1),
                  "frames": len(film["frames"]), "sheets": film["sheets"]}
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        (out / "report.md").write_text(f"# {lesson.title}\n\n{table}\n\n## Failures (attempt {attempt + 1})\n\n" + "\n".join(f"- {f}" for f in fails) + "\n", encoding="utf-8")
        log(f"attempt {attempt + 1}: {film['duration']:.0f}s, {len(film['frames'])} frames, {len(fails)} failures")
        if before is not None:
            video = _keep_better(before, (video, checked, film["beats"]), log)
        # the first fix round always runs (it sends only the broken scenes, so it's cheap); the
        # budget stops the rounds after it
        if all(f.startswith(MINOR) for f in fails) or attempt == rounds or (attempt > 0 and llm.spent() > settings.video_budget):
            break
        log(f"Fixing the video (round {attempt + 1})")
        before = (video, checked, film["beats"])
        try:
            video = mend(video, fails, film["beats"], log=log, broken_only=over)
        except llm.LimitError:
            raise
        except (llm.LLMError, ValidationError) as e:
            log(f"repair failed: {e}")
            break
    video, fixed = auto_fix(video)
    for f in fixed:
        log(f"auto-fixed: {f}")
    log("Fixing pronunciation for the voice")
    try:
        add_pronunciation(video)
    except llm.LimitError:
        raise
    except (llm.LLMError, ValidationError) as e:  # captions still read right; only the voice suffers
        log(f"pronunciation pass skipped: {e}")
    return video, report
