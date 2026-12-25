# Videos

How a video is written, drawn and checked, and what it looks and sounds like.

## How they're made

A video is one reply. Claude writes the whole thing as a **screenplay** (`engram/script.py`): each line of
narration with cue marks at the words where something happens, and under it the few actions they fire.
That takes about half the tokens the same storyboard took as JSON, and the voice, the picture and the
questions are written together. `engram/direct.py` holds the brief: one example carried from start to
finish, a real thing first and the symbols after it, plain spoken sentences, a question to work out before each answer,
and nothing on screen that isn't being explained.

The engine (`web/motion.js`, GSAP) draws on a canvas that is the ground of a 3D space
(`web/stage3d.js`, three.js). Seen from straight above it is an exact 2D diagram; tilted, things stand
on it, cast shadows, and can be lifted, cut open, or laid flat into their own diagram. A scene is set on a table,
in open space, in a field, in a city or on a dark stage. There are 109 modeled things (`web/props3d.js`),
and any other Lucide icon is sculpted from its drawing. `web/direction.js` does the camera work: it frames what's there, follows
what moves, and keeps labels upright and readable.

Before a video ships it's **checked**. `web/film.html` draws the moments where the picture rests in a
headless browser, and the checker measures them: text cut off, colliding, too small or too faint, a stretch
where nothing happens, an action that points at something that isn't there. Meanwhile a second model reads the narration alone, as a
student new to the topic, and marks where it got lost and any line that doesn't hold up ("sometimes three always
does it"). Only the lines with problems go back to be fixed, and only
the scenes that changed are drawn again. The report lands in `data/film/<lesson>/report.md`. Once no
repair will touch it again, the finished script gets one last read that asks only whether every line makes sense
(`engram/clarity.py`); so do the lesson's questions, hints and explanations.

Questions you answer by looking ("Which of these is a tree?") have **drawn choices** instead of worded ones
(`engram/pictures.py`, `web/ui/pics.js`): trees, graphs, arrays, curves, fields and surfaces. The words come with the answer.

On an 8 GB M2 with the default models, three 7 to 8 minute videos took 3 to 4.5 minutes each to write and check, with about 17,000
to 30,000 tokens of output. Rendering an MP4 took a little longer than the video runs.

```
./engram.sh lesson video <lesson-id> [--rounds 2] [--no-review]   # (re)make a lesson's video
./engram.sh lesson clarity [lesson-id ...]    # reread lessons and tests, and fix lines that don't make sense
./engram.sh lesson pictures [lesson-id ...]   # draw the choices of questions answered by looking
```

## Pictures and sound

Videos **show the thing, not its name**: when the narration names something concrete (a clock, money,
a lock, a server, a person), the storyboard draws it as an icon from the [Lucide](https://lucide.dev)
set (ISC license, bundled in `web/icons.js`; `python -m engram.icons build <lucide-static>` refreshes
it), and the picture brings its own motion and sound: a clock's hands sweep as it ticks, a coin drops,
a lock clicks, a bell rings. An icon can flip into another as the thing changes (a lock opening).
Every motion the narration describes happens on screen as that motion: values that shift slide
into the next slot (an array's insert and remove, or a run of sets that copies a neighbor), a value
written into an empty slot drops in, and only a value changing in place flips like a split-flap
display. A row that grows (a node added at either end of a chain, a slot added to a full array)
slides over first so it stays centered.

Videos also have **sound effects**, recordings from the [Wyzowl SFX Kit](https://github.com/wyzowl/sfx-kit)
(CC0: free for anything, no credit required) kept in `assets/sfx/`, chosen by what's happening on screen:
a soft whoosh on scene changes and camera moves, a swish as something moves or rearranges (a zip in or
out when it goes up or down), a small pop as a shape appears, a keypress as code appears, a tick as a
value steps, a marimba note per word said, a marimba chord on the payoff, and in a YouTube video's
quick checks a tick-down and a two-bell chime on the answer. `engram/sfx.py`'s `LIBRARY` says which
recording plays for which sound; `python -m engram.sfx build <sfx-kit checkout>` re-prepares them.
They play at full level in pauses and duck under the narration to a subtle pointer at the visual
it's describing. **♪ Sounds / ♪ Off** in the player turns them off; the export follows the same
setting.

## Themes

The app opens in **Atlas**: a drafting table under a lamp, bone ink on petrol, and orange kept for the
next thing to do. Home answers one question, what to do next, and starts it in one click. Beside it is
that lesson's **trace**, a figure plotted from the lesson's own id, so each one is different: every phase
you finish inks another pass of it, and once its cards come due the line thins until you review them.
A unit is a route of these figures, from faint to firm.

Seven more themes come with it (Night, Paper, Chalkboard, Blueprint, Notebook, Studio, and Warm, an
experiment), each with a light and a dark mode that styles the app and its videos together. Pick the theme
at the foot of the sidebar and flip it with the sun/moon button beside it; each theme remembers its own
mode. The YouTube export renders in whichever theme and mode you're watching. With "reduce motion" on in
your system settings, the app shows the finished drawings instead of drawing them.

---

[Back to the README](../README.md)
