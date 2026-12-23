# Product

<!-- impeccable:product-schema 1 -->

<!-- Written from the README, the code and the user's own requests while the user was away. Facts marked
     (inferred) were not confirmed by them. -->

## Platform

web

## Users

One college student, on their own Mac, studying for their own courses (calculus, linear algebra,
differential equations, data structures) from notes they already keep in Obsidian. They open engram daily,
often between classes or at night, to do the next thing in a unit and to clear reviews before an exam.
Anyone who installs it from the repository is a secondary audience.

## Product Purpose

Engram turns a note into a lesson in three phases: watch it (a narrated motion-graphics video), work it
with a coach (guided problems, one step at a time), and recall it alone (practice cards on a spaced
schedule). Success is remembering the material weeks later, not time spent in the app.

## Positioning

The lessons are made from the learner's own notes, and what they get right or wrong decides what comes back
and when. The product's name is its claim: an engram is the trace a memory leaves, and it is strengthened
by retrieval.

## Operating Context

- Runs locally at 127.0.0.1:8765, in a desktop browser, sometimes in a half-width window.
- Units follow the vault's hubs: a session per lecture, then reps, a unit test and a debrief. Session times
  can come from the learner's calendar.
- Generating a lesson takes minutes and runs in the background while the learner does something else.
- Videos can also be rendered and published to the owner's YouTube channel.

## Capabilities and Constraints

- Vanilla JavaScript modules and CSS with no build step. GSAP is bundled. KaTeX and MathJax set the math.
- The video engine (motion, film, player markup) is separate from the interface and is styled through
  `--m-*` variables, one set per theme.
- Eight themes, each in light and dark, style the app and the videos together. `atlas` is the default.
- Terms used in the interface: lesson, unit, plan, session, card, due, "See it", "Do it with me",
  "On your own", narrator.

## Brand Commitments

- The name is engram, lowercase.
- The app and the videos share one world: a lit drafting table where things are drawn (set by the user's
  brief for the `atlas` theme, with its palette).
- The user has rejected results that "look a little AI": accent-tinted surfaces, colored borders and glows
  that don't belong to the app's own system.
- American spelling, plain copy, no invented numbers or claims.

## Evidence on Hand

- Real progress data: phases finished per lesson, cards and cards due per lesson, the next interval of each
  graded card, review accuracy per unit, exam attempts, video viewing stats.
- There are no testimonials, user counts or efficacy numbers. Do not write any.

## Product Principles

1. Say what to do next before anything else.
2. Every picture of progress is drawn from real progress.
3. Nothing makes the tenth visit slower than the first.
4. The lesson is the subject; the interface steps back when it plays.
5. Say what happened and what to do about it, in plain words.

## Accessibility & Inclusion

Keyboard use throughout, reduced-motion support, and text at WCAG AA contrast in every theme and mode.
Color never carries meaning alone.
