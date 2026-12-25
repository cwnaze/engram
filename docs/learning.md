# How a lesson teaches

Every lesson runs in three phases:

| Phase | What happens |
|---|---|
| **1 · See it** | A narrated **motion-graphics video** played live on one continuous canvas: a hook, one scene per concept (setup → build → transform → payoff), and a recap. The picture is a real 3D space: a scene can open on solid things seen from the side, then the camera rises until the same ground is a flat 2D diagram. Objects persist and transform instead of being swapped out, scene changes fly the camera to the next scene's ground, equations rearrange term by term, graphs morph as parameters change, and every visual event lands on the word that names it (the voice reports word timings). Whatever is being discussed is highlighted and the rest dims. Before each concept's reveal the video stops and has you **work it out first**: you type a number or a few words, or pick when the choices are the point (no feedback: the reveal is the answer, and afterward it shows what you said beside it). Each concept ends with a **quick check**, and every answer becomes a practice card (a miss comes back in minutes); miss it and the key part replays, then a different question on the same idea is asked. Leave partway and the lesson resumes where you stopped. |
| **2 · Do it with me** | Guided problems broken into the steps an expert would take. You do each step. Hints go from a nudge to nearly the answer, every step is checked, and the picture updates as you go. |
| **3 · On your own** | Retrieval practice with no hints. Cards are graded and scheduled with spaced repetition (SM-2): misses come back in minutes, easy ones in days or weeks. Getting one right again before it's due leaves its date alone. **Review** mixes due cards from every lesson. |

## Attention and memory

Each choice here follows the research collected in [issue #4](https://github.com/cwnaze/engram/issues/4), and the stats below exist to check it:

- **Parts.** A long video comes in parts of about five or six minutes (2-3 concept scenes; older videos
  are grouped by their spoken words, `engram/parts.py`). After each part the player stops for a break:
  the part's key frames as stills, a short review (each scene's other question plus one from an earlier
  part, all becoming practice cards), a one-question **self-explanation** graded against the part's
  rubric, then **Continue** or **Stop here** (it resumes at the next part). Everything at the break is
  optional.
- **Misconceptions.** Every concept scene names the wrong idea a beginner holds, offers it among the
  choices when there are any, and shows it breaking on screen; the verifier fails a scene without one.
- **No way past a question.** Next, the arrow key and the timeline stop at the first question you haven't
  answered ("I don't know yet" is an answer), since the reveal after it would give it away. Pause as it's being
  asked and the line plays again first. Once you've watched a lesson through, you can go anywhere in it.
- **Typed answers.** A number is marked right or wrong ("four", "4 cars" and "4" are the same). Words are shown
  beside the answer and never marked wrong, since another wording may be right (`web/asking.js`). The new-student
  read-through of a draft tries every question, and sends back one whose answer was already said or that can't be
  worked out from what's on screen.
- **Asking first.** A lesson isn't released with a concept scene that gives its answer away unasked. After
  the usual repairs, a scene that still doesn't ask goes back on its own; if that doesn't do it, the lesson
  stops with its script saved, and trying again goes on from there. (YouTube videos and shorts don't stop to ask.)
- **Quiet by default.** In the player, a video's music is off unless turned on; an exported video and a
  short have it on unless turned off. It's one very quiet bed under the whole thing (about 24 dB below the
  voice), swelling a little in a quick check's thinking time. The tracks are light, curious pieces in
  `assets/music/` (CC BY, credited in the description; see its SOURCES.md), with a dip in the voice's range. The repetitive
  sounds (the camera swoosh, ticks, bells) are spaced out, and sounds tied to an event stay.
  Captions under the picture are **off** by default, with **Key terms** (what the beat teaches) and
  **Full** as options; with the voice off they're always full.
- **Speed** goes up to 2×, and reps and practice-exam sessions offer **Rewatch at 2× first** for their
  lessons (that one viewing only).
- **Skip-ahead.** A learner who called the reveal and got the last check right on the first try can skip
  the rest of the scene to its check. **Replay the key moments** (on the finish screen) plays each
  concept's question and reveal, then the recap.
- **Video stats** (under the player) show, per scene, how many viewings reached it, pauses, rewinds,
  answers before the reveal, first-try checks, and recall of those checks' cards a day or more later; then the same by
  setting (music, captions, theme, speed, voice, a warmer ElevenLabs read), so those choices are made on
  what learners remember. Events are kept in `data/engram.db` (`engram/watch.py`); the debrief session
  shows the learner's self-explanations.

## Learn something new

**Learn something new** in the sidebar (or a search for something you have no notes on) turns a topic into a course:

1. A model with web search finds pages from official sources: a project's own documentation, standards, government
   agencies, universities, open textbooks, peer-reviewed research, professional societies and edited references.
   Blogs, forums, Wikipedia and tutorial sites are refused, whatever the model says about them.
2. engram downloads those pages itself (respecting robots.txt) and plans units and lectures from the ones it could read.
3. You look over the sources and the outline, and leave out what you don't want. Nothing is in your vault yet.
4. Each lecture is written from its own sources, with links to them, and the course is added to your vault: a hub note
   with its units, and a note per lecture. It then works like any other course.

Searching needs Claude Code or an Anthropic API key. The notes are written by a model from the pages it read, so check
anything that matters against the links at the foot of each note. The pages stay in `data/learn/`.

## Keyboard

In **See it**: `space` plays and pauses, `←` and `→` step between beats.
In practice: press `Enter` to check an answer (`⌘Enter` for written answers), and `1`–`4` to rate Again, Hard, Good, or Easy.

---

[Back to the README](../README.md)
