---
name: engram
description: A course atlas on a lit drafting table, where each lesson is a plotted figure inked by the work done on it.
colors:
  paper: "#0f2a2e"
  paper-2: "#0a2024"
  card: "#15363b"
  stage: "#12323a"
  ink: "#f3ead9"
  ink-2: "#b9c7c1"
  ink-3: "#93a7a2"
  line: "#2a4a4e"
  accent: "#ff7d45"
  accent-ink: "#1d0f07"
  teal: "#97d8a8"
  bad: "#ff929b"
  paper-light: "#e4ebe7"
  paper-2-light: "#d6dfda"
  card-light: "#f7f9f7"
  stage-light: "#f1f5f2"
  ink-light: "#12282b"
  ink-2-light: "#3d5457"
  ink-3-light: "#4e6468"
  line-light: "#c2cfca"
  accent-light: "#c04416"
  accent-ink-light: "#ffffff"
  teal-light: "#1d6e42"
  bad-light: "#b0243f"
typography:
  display:
    fontFamily: "National Park, Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "44px"
    fontWeight: 660
    lineHeight: 1.08
    letterSpacing: "-.012em"
  headline:
    fontFamily: "National Park, Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "38px"
    fontWeight: 660
    lineHeight: 1.08
    letterSpacing: "-.012em"
  title:
    fontFamily: "National Park, Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "24px"
    fontWeight: 640
    lineHeight: 1.2
  subtitle:
    fontFamily: "National Park, Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "19px"
    fontWeight: 620
    lineHeight: 1.25
  lede:
    fontFamily: "Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "18px"
    fontWeight: 400
    lineHeight: 1.5
  body:
    fontFamily: "Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "Atkinson Hyperlegible Next, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 600
  mono:
    fontFamily: "Atkinson Hyperlegible Mono, ui-monospace, monospace"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
rounded:
  inner: "4px"
  control: "6px"
  sheet: "8px"
spacing:
  tight: "8px"
  control: "12px"
  heading: "16px"
  hero: "24px"
  section: "56px"
  gutter: "clamp(16px, 3.6vw, 48px)"
components:
  button-primary:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.accent-ink}"
    rounded: "{rounded.control}"
    padding: "8px 18px"
  button-primary-big:
    backgroundColor: "{colors.accent}"
    textColor: "{colors.accent-ink}"
    rounded: "{rounded.control}"
    padding: "10px 24px"
  button-secondary:
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "8px 18px"
  button-danger:
    backgroundColor: "{colors.bad}"
    textColor: "{colors.paper}"
    rounded: "{rounded.control}"
    padding: "8px 18px"
  icon-button:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.control}"
    size: "34px"
  input:
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
  nav-item:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.control}"
    padding: "6px 10px"
  chip:
    textColor: "{colors.ink-2}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    padding: "3px 10px"
  sheet:
    backgroundColor: "{colors.card}"
    rounded: "{rounded.sheet}"
  choice:
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    padding: "9px 14px"
---

# Design System: engram

## Overview

**Creative North Star: "The Lit Drafting Table"**

engram is a course atlas on a drafting table. The ground is petrol with a few faint contour lines and one lamp's falloff, the ink is bone, and signal orange marks the next thing to do. Each lesson is a plotted figure whose passes are inked as its phases are finished.

The interface is flat and quiet. Lists are ruled rows, not grids of cards. Sheets are used for things picked up and worked on: a step, a question, a dialog. Surfaces are neutral steps of the theme's own ground. When a lesson plays, the interface steps back.

The frontmatter holds the default theme, Atlas: dark values under their CSS names, light values with a `-light` suffix. The CSS is the source for all eight themes.

**Key Characteristics:**
- One accent, spent on the next action.
- Hairlines and spacing before boxes.
- Icons, marks and figures are drawn strokes.
- Progress pictures come from real progress.
- The same layout and typefaces in every theme.

### Where Things Live

| File | Holds | Loaded by |
| --- | --- | --- |
| `web/app.css` | Theme tokens, base elements, lesson pictures, base stage styles, all video palettes except Atlas | `index.html`, `film.html` |
| `web/ui/ui.css` | The interface: derived tokens, controls, rail, pages, breakpoints | `index.html` |
| `web/ui/player.css` | Player controls and the overlays around the picture | `index.html` |
| `web/ui/settings.css` | Settings, vault setup, checkboxes, the YouTube queue | `index.html` |
| `web/film.css` | Video layers and the Atlas video palette | `index.html`, `film.html` |

**The Engine Boundary Rule.** `web/film.css`, `web/video.js`, `web/motion.js` and every `--m-*` token belong to the video engine. Don't change them to restyle the interface. `film.html` renders exports with `app.css` and `film.css` only, so a change to `app.css` can change exported videos. Interface-only styles go in `web/ui/`. Tokens defined there, such as `--rule`, don't exist in the renderer.

The player may read `--m-*` where its chrome sits on the picture, as the start screen, stills and short tiles do.

### Motion

Lines are drawn and sheets settle. Shared easing is `--out`, `cubic-bezier(.16, 1, .3, 1)`; most hover and state changes use `--t`, 180ms.

- **First arrival:** the first page's pieces settle over 440ms, staggered. On Home, the figure also stands up, plots its finished passes and turns until flat (1.7s).
- **Later pages:** pieces settle by 6px over 200ms.
- **On scroll:** `[data-reveal]` pieces settle over 240ms, once. The observer starts 48px below the fold. A small figure is plotted (900ms) the first time it is met.
- **Longer drawings that carry meaning:** a new pass is inked (1.1s; 1.5s after practice), a figure travels to the page it opens (560ms), and finished cards land on a line of days. Pointing at or focusing Home's main button plots the next pass (750ms in, 250ms out).
- **Theme change:** the new theme spreads from the control that was used (520ms).

**The One Arrival Rule.** The long arrival plays once per visit. A live refresh or a theme change redraws the page in place and keeps the scroll position.

**The Visible By Default Rule.** Content is on the page and visible before anything animates. Animate from an offset with `settle()`; don't hide content in CSS and wait for a script to show it. Home's callouts do wait for the figure to lie flat, with a 2.6s timer that shows them regardless.

**The Finished Drawing Rule.** Under reduced motion, show the end state. CSS animations collapse to one instant run globally in `app.css`, but script animations don't: check `reduced()` from `web/ui/moves.js` before `element.animate` or GSAP.

## Colors

A deep petrol ground, bone ink and one signal orange. Roles are CSS variables, so a component written with them works in all eight themes.

### Primary
- **Signal Orange** (`--accent`, with `--accent-ink` for text on it): the next action. It fills the primary button and draws the next pass, its callout line, the next phase's ring and the next session's node.

The accent also marks the current position inside a task (the current card or step, the wet end of a running progress line), focus outlines, the caret, text selection, and the inner loop of the logo.

### Secondary
- **Right Green** (`--teal`): right, done, connected. Used for marks, status words and small dots.
- **Wrong Red** (`--bad`): wrong, failed, overdue, low exam time, and destructive buttons.

### Neutral
- **Table** (`--paper`): the page ground.
- **Rail** (`--paper-2`): the sidebar, the narrow top bar and quiet insets.
- **Sheet** (`--card`): raised work surfaces, menus and dialogs.
- **Stage** (`--stage`): the ground of the lesson pictures.
- **Ink** (`--ink`): main text, inked passes, and selected or filled controls.
- **Second Ink** (`--ink-2`): supporting text and resting controls.
- **Faint Ink** (`--ink-3`): counts, crumbs, placeholders, and phases not reached.
- **Line** (`--line`): the theme's solid divider, used in settings and on the player's overlays.

`ui.css` derives the rest from ink: `--rule` (17%) for hairlines, `--rule-2` (9%) for lighter dividers, `--hover` (5.5%), `--sel` (9%) for selection, and `--contour` (5%) for the ground's contour lines. `--lamp` is 62% of the card color.

### Themes

| Theme | Opens in | Accent, light / dark | App ground | Video type |
| --- | --- | --- | --- | --- |
| Atlas (default) | dark | `#c04416` / `#ff7d45` | Petrol; pale gray-green in light | National Park, Atkinson Hyperlegible Next |
| Night | dark | `#2d5be3` / `#7c9bf7` | Same app palette as Paper | KaTeX serif |
| Paper | light | `#2d5be3` / `#7c9bf7` | Cool gray; near-black in dark | Manrope |
| Chalkboard | dark | `#2c6a4d` / `#f2d57a` | Dark green; whiteboard in light | Patrick Hand |
| Blueprint | dark | `#1c5fb8` / `#7cc4ff` | Deep blue; whiteprint in light | Space Grotesk |
| Notebook | light | `#2b4fa8` / `#93b1ff` | Cream; charcoal in dark | Literata, Caveat titles |
| Studio | light | `#c2410c` / `#ff6a2b` | Neutral gray | Manrope |
| Warm | light | `#b8471a` / `#ffa36b` | Apricot; dark brown in dark | Manrope |

- `data-vtheme` on the root picks the theme and `data-theme` picks light or dark. Mode is remembered per theme.
- Paper is the base palette in `:root` and has no block of its own. Night has video tokens only, so its interface matches Paper's.
- A theme changes color and shadow in the interface, never layout, radius or typeface. The type in the table is for videos.
- To add a theme, write a block for each mode, then update `THEMES` in `web/util.js`, the `native` map in the head of `web/index.html`, and `THEMES` in `tests/test_themes.py`. Load any new video font in both `index.html` and `film.html`.

### Contrast Floors

`tests/test_themes.py` enforces these for every theme in both modes:

| Pair | Minimum |
| --- | --- |
| `--ink`, `--ink-2`, `--ink-3`, `--teal`, `--bad` on `--paper`, `--paper-2`, `--card` | 4.5:1 |
| `--accent` on those three grounds | 3:1 |
| `--accent-ink` on `--accent` | 4.5:1 |
| `--m-ink` on both video grounds | 7:1 |
| `--m-muted` on both video grounds | 4.5:1 |
| `--m-c1` to `--m-c4` on both video grounds | 3:1 |
| Any two of `--m-c1` to `--m-c4`, Lab distance | 30 |

The accent is only held to 3:1, so it is safe for strokes and large shapes, not for small text. The tests don't check translucent mixes or opacity; check those yourself.

### Named Rules

**The Next Action Rule.** Accent means "do this next" or "you are here". It is not for headings, decoration, selected tabs, ordinary links or finished progress. Those use ink.

**The Neutral Surface Rule.** Interface surfaces come from `--paper`, `--paper-2`, `--card` and the ink mixes. The `-soft` colors and `--gold` belong to the lesson pictures. No accent-tinted panels, colored borders or glows.

**The Second Signal Rule.** Color never carries meaning alone. Right and wrong get a drawn check or strike, a status gets words, and a missed card in the run line is broken as well as red.

## Typography

**Display Font:** National Park (with Atkinson Hyperlegible Next)
**Body Font:** Atkinson Hyperlegible Next (with system-ui)
**Label/Mono Font:** Atkinson Hyperlegible Mono (with ui-monospace)

**Character:** National Park reads like routed trail-sign lettering, one even stroke. Atkinson Hyperlegible keeps long reading and small labels clear.

### Hierarchy
- **Display** (660, 44px, 1.08): the title on Home. 38px at 1180px and below, 34px at 640px and below.
- **Headline** (660, 38px, 1.08): page titles. 34px on a lesson page, so the player sits high. On small screens, 30px and 26px.
- **Title** (640, 24px, 1.2): sections. 22px on small screens.
- **Subtitle** (620, 19px, 1.25): units, shelves and other subsections.
- **Lede** (400, 18px, 1.5): one sentence under a title, up to 62ch, or 44ch on Home.
- **Body** (400, 16px, 1.5): running text. Rows and compact controls use 15px.
- **Label** (600, 14px): field labels, captions and table heads. Secondary text is 14px at regular weight.
- **Mono** (400, 15px, 1.5): code and paths. Answer keys use it at 14px, weight 600.

Practice questions use the display face at 600, 25px. Exam scores use it at 64px. Counts, times and scores use tabular numerals.

### Named Rules

**The Sentence Case Rule.** Interface labels are sentence case with normal tracking. No uppercase eyebrows.

**The Fourteen Pixel Rule.** Use 14px as the floor for new interface text. Settings and the player still have older text between 11.5px and 13.5px; don't copy it.

## Layout

A rail and a table. The rail is 292px wide by default and can be resized; the main pane scrolls on its own. Page content is centered in a column of up to 1120px with fluid gutters (`--gut`). Work and reading areas are narrower: practice 760px, exams 820px, session routes 900px.

Home puts the next lesson's words beside its figure (1 to 1.25), then what else is waiting, then each course with its units as routes of figures, then the lessons and videos that belong to no course. Major Home sections are 56px apart.

There is no spacing scale in the CSS. Common gaps are 8, 12 and 14px inside components, 16 to 28px between related blocks, and 36 to 56px between sections.

The rail lists courses and nothing below them. The path is always course, unit, lesson, one page each: a course's page is a route of its units, a unit's page a route of its sessions, built from the same parts (`routeWrap`, `facts`, `lessonTrace`), and a course with no units is its own single unit, so it has one page. Making lessons happens on the route too: on its line a circle is a place, and a square is a lecture (or a unit's lectures) you can pick to have made, with the controls at the head of the line. Never list the same lectures again below it. A vault note has no page of its own: its address goes to its lesson, unit or course, and a note no unit lists opens a dialog of what to make from it. A unit's test has one page too, its session's. Search in the rail finds anything by name, and offers to learn what it doesn't find. Learn (`web/ui/learn.js`) is one page that follows a new course through searching, review and writing, then gives way to the course's own page.

Prefer full-width ruled rows to cards. Rows have 8 to 14px of vertical padding and a hairline beneath.

- **1180px and below:** Home's columns become equal and the phase track tightens.
- **900px and below:** the rail becomes a drawer behind a top bar. Guided practice, note setup and settings become one column.
- **640px and below:** Home stacks, page heads stack with a 64px figure beside the title, and the main Home button is full width.

A page's strip is sticky. Once the heading scrolls past, the page title replaces the crumbs.

## Elevation & Depth

The table is flat. Depth comes from neutral steps (`--paper-2`, `--paper`, `--card`), hairlines, and a shadow under sheets. The page background is a lamp gradient over sparse contour lines that thin out down the page and flow slowly, like terrain changing (`web/ui/ground.js`, a few pixels a second at 30 fps). They come to rest while a lesson's video plays, and with reduced motion they're the still `web/ui/contours.svg`. No ruled grid: the owner found it too much.

### Shadow Vocabulary
- **Sheet** (`box-shadow: var(--shadow)`): work sheets, the player's cards and toasts. Each theme sets its own. Atlas dark is `0 1px 1px rgb(2 12 14 / 34%), 0 12px 28px -16px rgb(2 12 14 / 80%)`.
- **Menu** (`box-shadow: 0 0 0 1px var(--rule), 0 18px 36px -16px rgb(0 0 0 / 60%)`): menus over the page.
- **Dialog** (`box-shadow: 0 0 0 1px var(--rule), 0 30px 60px -24px rgb(0 0 0 / 70%)`): dialogs and the chat panel.

### Named Rules

**The Sheet Rule.** Use a sheet for something being worked on or floating over the page. Lists and page sections stay on the table, separated by hairlines.

## Shapes

Corners are slight: 8px for sheets, menus, dialogs and the video; 6px for buttons, fields and rows; 4px for small parts inside them, such as answer keys and segments. Full circles are for numbered phases, session nodes, radio buttons, status dots and play buttons.

Rules are 1px. Solid lines join things that exist; a dashed circle holds the place of a lesson not made yet.

Icons are Lucide, 18px on a 24-unit grid, with a 2-unit round stroke in the current color. The check, the strike and the wavy "shown" mark are hand-drawn paths in `web/ui/icons.js`.

## Components

### Trace Figure

The signature. `web/ui/trace.js` plots a harmonograph curve seeded by the lesson's id, so a lesson has the same figure everywhere.

- **Passes:** three, each a band of three strands. From the outside in: See it (bone ink), Do it with me (accent), On your own (`--m-c3`, blue). Each is one closed line whose strands run close together, turned a few degrees on from the band outside it, so the three weave through each other and still read apart. A pass is inked at full strength when its phase is finished.
- **Hold:** the share of the lesson's cards that aren't due, `1 - due / cards`. It stays 1 until practice is finished, and for a lesson with no cards.
- **Weight:** inked lines run from 70% of full weight when every card is due to 100% when none are. Opacity falls too: to 60% in the large figure and 86% in small ones.
- **Dashes:** only the large figure breaks up, and only while cards are due. Dashes are `8 + 46 × hold` long with gaps of `5 + 9 × (1 - hold)`.
- **Next pass:** its own color, thinner and a little fainter. A small figure shows it that strongly only where the lesson is being offered as something to do; elsewhere it is faint.
- **Later passes:** faint, in their own colors, in the large figure; left out of small ones.
- **Sizes:** 36 to 52px in lists, 132px in page heads (112px on lessons), about 426px on Home at full width.

**The Real Progress Rule.** Finished phases and due cards are the only things that change a trace. Don't draw one with invented state, and give it a text label unless the text beside it already says the same thing. The first-run screen's figure is the one example, labeled as a trace and not as a lesson.

### Buttons
- **Shape:** 6px corners, 42px minimum height, weight 600. Big is 50px, small is 34px.
- **Primary:** accent fill with `--accent-ink`. Hover mixes in 12% ink.
- **Secondary:** hairline border on a translucent sheet color. Hover fills it and firms the border.
- **Danger:** `--bad` fill, for confirming something destructive.
- **Press and focus:** press moves down 1px and shrinks to .985. Focus is a 2px accent outline, offset 2px. Disabled is 50% opacity.
- **Icon buttons:** 34px with no border; hover uses `--sel`. Give each an `aria-label`.

### Inputs / Fields
- **Style:** 42px minimum height, hairline border, 6px corners, on a mix of card and paper.
- **Focus:** a 2px accent outline replaces the border.
- **Error:** `--bad` border with a message in words.
- **Checkboxes and radios:** drawn, 18px, filled with ink when checked. Never accent.
- **Segmented control:** the chosen segment is ink with paper-colored text.

### Navigation
- **Rail items:** 38px minimum height, second ink at rest. Hover uses `--hover`; the current page uses `--sel` and full ink.
- **Tabs:** an ink underline, 2px in the rail and 3px for lesson phases. The next phase gets an accent ring on its number; the open one is filled with ink.
- **Lesson progress in the rail:** three slanted strokes, one inked per phase, green when all three are done.

### Rows
- **Style:** a figure or icon, a 600-weight title over 14px muted text, and an arrow at the end.
- **Hover:** a `--hover` wash. The arrow moves 4px.

### Cards / Containers
- **Sheet:** card color, 8px corners, `--shadow`, no border. Padding is about 20 to 30px.
- **Dialogs and menus:** the same surface with a hairline ring and a deeper shadow.
- **Toasts:** ink with paper-colored text, 6px corners, bottom center.

### Chips
- **Style:** 14px second ink, hairline border, 6px corners, no fill.

### Answers and Practice
- **Choice:** a 48px minimum row with a hairline border and a lettered key. The correct answer gets an ink border, filled key and check; a wrong pick gets a red border and strike.
- **Picture choices:** two to four equal cards, each a line drawing in ink with its letter in the corner. The choice's words are read to screen readers but stay hidden until it's answered. Two columns on a phone.
- **Feedback:** the drawn mark, then words. Only the verdict is colored; there is no tinted panel.
- **Run line:** one segment per card. Ink for right the first time, broken red for missed, broken second ink once a missed card is got right, accent and taller for the current one.
- **Return chart:** each card is a dot above the day it comes back. Cards due within a day are red.

### Progress and Loading
- **Progress:** a 4px ink line with an accent end while running.
- **Waiting:** a line that keeps drawing a closed loop, beside words that say what is happening.
- **Empty and failed:** left-aligned text that says what happened and what to do.

### Player
- **Controls:** the scrub bar is full width with one segment per scene. The round play control is ink. The large start button is accent the first time and ink on a revisit. Only play, speed, settings and full screen sit in the bar; captions, voice, sounds, music and reporting a misread word are rows in the settings menu.
- **Size:** the picture is as wide as leaves its controls in the window. A lesson's goal and its stats sit under the player.
- **YouTube page:** the player, then the Upload row (upload to YouTube, download everything), always in sight and holding the page's one accent; a row for each thing to make (video, shorts) with how it stands and a button that makes just that; then rows that open (`.studio-fold`), each with its state at the right.
- **Overlays:** sheets on a translucent ground. A guess made before a reveal sits low, so the picture stays clear.

## Do's and Don'ts

### Do:
- **Do** keep `--accent` for the next action, the current position and focus.
- **Do** use role variables, never a theme's hex value, in interface CSS.
- **Do** separate lists with `--rule` and `--rule-2` hairlines.
- **Do** draw progress from finished phases and due cards.
- **Do** pair every color signal with a mark or words.
- **Do** put interface styles in `web/ui/` and check a video export after changing shared styles in `app.css`.
- **Do** guard script animation with `reduced()` and leave the finished state on the page.
- **Do** check new work in light and dark, and run `tests/test_themes.py` after changing a palette.

### Don't:
- **Don't** tint surfaces with the accent or add colored borders and glows.
- **Don't** use accent for link hovers or other small text.
- **Don't** turn lists into grids of equal cards.
- **Don't** set uppercase, letterspaced labels above headings.
- **Don't** give a theme its own interface font, radius or layout.
- **Don't** restyle the interface through `--m-*`, `web/film.css`, `web/video.js` or `web/motion.js`.
- **Don't** replay the long arrival on navigation or refresh.
- **Don't** use bouncing or overshooting easing for new interface motion.
- **Don't** mix icon sets or stroke weights, or use emoji and text glyphs as icons.
