// Home answers one question first: what do I do next? Its lesson's figure is plotted beside the answer.
// Under it, what else is waiting; then every unit as a route of figures, faint to firm; then the rest.
import { api, h } from "../util.js";
import { icon } from "./icons.js";
import { traceOf, traceLabel, traceSvg, TraceFigure } from "./trace.js";
import { settle, onScroll, reduced } from "./moves.js";

const PHASES = [["visualize", "See it"], ["guided", "Do it with me"], ["practice", "On your own"]];
const MARKS = { visualize: "play", guided: "pencil", practice: "layers" };
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const started = (l) => !l.youtube && l.done.length > 0;
const finished = (l) => PHASES.every(([k]) => l.done.includes(k));
const nextPhase = (l) => (PHASES.find(([k]) => !l.done.includes(k)) || PHASES[2])[0];
const detail = new Map(); // plan id -> its page's data, so coming home again draws the routes at once
let greeted = false; // the long arrival plays once per visit

const soon = (p, ms) => Promise.race([p, new Promise((r) => setTimeout(r, ms, null))]).catch(() => null);

export function homeView(ctx) {
  let alive = true;
  const offs = [];
  build(ctx, () => alive, offs);
  return () => { alive = false; offs.forEach((f) => f()); };
}

async function build(ctx, alive, offs) {
  const { state, main, setMain, sessionRow } = ctx;
  const day = new Date(); day.setHours(0, 0, 0, 0);
  const end = new Date(day); end.setDate(end.getDate() + 1);
  const [sessions, exam] = await Promise.all([
    soon(api(`/api/sessions?start=${encodeURIComponent(day.toISOString())}&end=${encodeURIComponent(end.toISOString())}`), 700),
    soon(openExam(), 700)]);
  if (!alive()) return;
  const today = (sessions || []).filter((s) => s.status !== "done" || (s.start && new Date(s.start) >= day));
  const mine = state.lessons.filter((l) => !l.youtube);
  const next = pickNext(ctx, mine, today, exam);
  if (!next) return setMain(firstRun(ctx, offs));
  if (next.kind === "session") {
    await withLesson(next, state);
    if (!alive()) return;
  }

  const due = mine.filter((l) => started(l) && l.srs?.due), dueCards = due.reduce((a, l) => a + l.srs.due, 0);
  const waiting = [
    exam && next.kind !== "exam" ? wait("clock", exam.title, "Exam in progress. Its timer is still running.", `#/exam/${exam.id}`) : null,
    dueCards && next.kind !== "review" ? wait("layers", `Review ${plural(dueCards, "card")}`, `Due from ${plural(due.length, "lesson")} you've started`, "#/review") : null,
    ...mine.filter((l) => started(l) && !finished(l) && l.id !== next.lesson?.id).slice(0, 3)
      .map((l) => wait(null, l.title, `${PHASES.find(([k]) => k === nextPhase(l))[1]} is next`, `#/lesson/${l.id}/${nextPhase(l)}`, l)),
  ].filter(Boolean);
  const rest = today.filter((s) => s !== next.session);

  const hero = heroFor(next, offs, main);
  const units = state.plans.length ? h("section", { class: "home-units", "data-still": "" }, h("h2", {}, "Units and plans"), state.plans.map((p) => unitRoute(p, state, alive))) : null;
  setMain(h("section", { class: "page home" }, hero.el,
    rest.length ? h("section", { class: "home-today" }, h("h2", {}, "Today"), h("div", { class: "session-list" }, rest.map((s) => sessionRow(s, s.plan_id, true)))) : null,
    waiting.length ? h("section", { class: "home-waiting" }, h("h2", {}, "Also waiting"), h("div", { class: "wait-list" }, waiting)) : null,
    units, library(ctx)));
  hero.play();
}

// A session on one lecture is about that lecture's lesson: its figure and its phases are shown.
async function withLesson(next, state) {
  const plan = detail.get(next.plan) || await soon(api(`/api/plans/${next.plan}`), 700);
  const s = plan?.sessions?.find((x) => x.id === next.sid);
  if (s?.phase !== "learn" || s.lessons?.length !== 1) return;
  const id = plan.lessons.find((l) => l.key === s.lessons[0])?.lesson_id, lesson = state.lessons.find((l) => l.id === id);
  if (lesson) Object.assign(next, { lesson, seed: id, tail: plan.kind === "unit" ? `/in/${next.plan}/${next.sid}` : "" });
}

async function openExam() {
  let id = "";
  try { for (let i = 0; i < localStorage.length; i++) { const m = localStorage.key(i).match(/^engram\.exam\.(.+)\.started$/); if (m) id = m[1]; } } catch {}
  if (!id) return null;
  const e = await api(`/api/exams/${encodeURIComponent(id)}`);
  return { id, title: e.title };
}

// One thing to do: an exam that's running, today's session, the lesson left open, cards coming due, the
// next lecture of a unit under way, then anything not started.
function pickNext({ state, safeGet }, mine, today, exam) {
  if (exam) return { kind: "exam", title: exam.title, why: "You started this exam and its timer is still running. Your answers so far are saved.", cta: "Resume the exam", href: `#/exam/${exam.id}`, seed: exam.id };
  const s = today.find((x) => x.status !== "done");
  if (s) return { kind: "session", session: s, title: s.title, why: `${s.status === "overdue" ? "Missed, and still worth doing" : "On your plan for today"}${s.plan_title ? `, in ${s.plan_title}` : ""}.`, cta: "Start the session", href: `#/session/${s.plan_id}/${s.id}`, seed: s.id, plan: s.plan_id, sid: s.id };
  const going = mine.filter((l) => started(l) && !finished(l)), last = mine.find((l) => l.id === safeGet("last"));
  const l = (last && !finished(last) ? last : null) || going[0];
  if (l) return lessonNext(l, l.done.length ? { visualize: "You've worked this one but not watched it yet.", guided: "You've watched it. Work the problems while it's fresh, with a coach beside you.", practice: "You've worked it with help. Now see what you can recall without any." }[nextPhase(l)] : "You opened this one last. Pick it up where you left it.");
  const due = mine.filter((x) => started(x) && x.srs?.due).sort((a, b) => b.srs.due - a.srs.due);
  if (due.length) {
    const n = due.reduce((a, x) => a + x.srs.due, 0);
    return { kind: "review", lesson: due[0], title: `Review ${plural(n, "card")}`, why: `From ${plural(due.length, "lesson")}, starting to fade. Recalling them now is what makes them last.`, cta: "Start the review", href: "#/review", seed: due[0].id };
  }
  const fresh = mine.filter((x) => !started(x));
  const plan = state.plans.find((p) => p.next && p.lessons_ready);
  if (plan) return { kind: "session", title: plan.next.title || plan.title, why: `Next in ${plan.title}.`, cta: "Start", href: plan.next.id ? `#/session/${plan.id}/${plan.next.id}` : `#/plan/${plan.id}`, seed: plan.next.id || plan.id, plan: plan.id, sid: plan.next.id };
  if (fresh.length) return lessonNext(fresh[0], "Made from your notes and not started yet.");
  return mine.length ? { kind: "done", title: "Nothing is waiting", why: "Every lesson is finished and every card is holding.", cta: "See the library", href: `#/lesson/${mine[0].id}`, seed: mine[0].id, lesson: mine[0] } : null;
}
const lessonNext = (l, why) => ({ kind: "lesson", lesson: l, title: l.title, why, seed: l.id, href: `#/lesson/${l.id}/${nextPhase(l)}`,
  cta: { visualize: "Watch the lesson", guided: "Work through it", practice: "Practice it" }[nextPhase(l)] });

function heroFor(next, offs, scroller) {
  const l = next.lesson, st = l ? traceOf(l) : { done: [false, false, false], passes: 0, hold: 1 };
  const fig = new TraceFigure(next.seed, st, { label: l ? `The trace of ${l.title}: ${traceLabel(st).toLowerCase()}` : "A trace" });
  const go = h("a", { class: "btn primary big", href: next.href, onpointerenter: () => fig.previewNext(true), onpointerleave: () => fig.previewNext(false),
    onfocus: () => fig.previewNext(true), onblur: () => fig.previewNext(false) }, next.cta, icon("arrow-right"));
  const learning = l && (next.kind === "lesson" || next.kind === "session");
  const upTo = learning ? nextPhase(l) : "";
  // the three phases, as the three passes of the figure: what each inks, and which is next
  const track = learning ? h("ol", { class: "track" }, PHASES.map(([k, label], i) => h("li", { class: st.done[i] ? "done" : k === upTo ? "next" : "" },
    h("a", { href: `#/lesson/${l.id}/${k}${next.tail || ""}` }, icon(st.done[i] ? "check" : MARKS[k]), h("span", {}, label))))) : null;
  const marks = l ? callouts(fig, st) : null;
  const words = h("div", { class: "hero-text" }, h("h1", {}, next.title), h("p", { class: "lede" }, next.why),
    h("div", { class: "row gap" }, go, learning && l.source_note ? h("a", { class: "btn", href: `#/note/${encodeURIComponent(l.source_note)}` }, "Open its note") : null), track);
  const plot = h("div", { class: "hero-figure" }, fig.el, marks);
  offs.push(() => fig.stop());
  return {
    el: h("header", { class: "hero", "data-still": "", "data-carries": "" }, words, plot),
    play() {
      if (reduced()) return;
      const first = !greeted;
      greeted = true;
      settle(words.children, first ? { y: 12, step: 70, delay: 80, duration: 440 } : {});
      // the names wait for the figure to lie flat, when their lines have something to point at
      const tl = first ? fig.arrive({ duration: 1.7 }) : null;
      if (tl && marks) {
        const show = () => marks.classList.remove("waiting");
        marks.classList.add("waiting");
        tl.eventCallback("onComplete", show);
        setTimeout(show, 2600); // whatever happens to the animation, they're shown
      }
      // the table tips away as the page scrolls past it, and the names let go of it first
      offs.push(onScroll(scroller, (y) => {
        if (y < 620) fig.lean(Math.min(1, y / 460));
        if (marks) marks.style.opacity = y > 0 ? Math.max(0, 1 - y / 80).toFixed(2) : "";
      }));
    },
  };
}

// Each pass named, in the order they're done, with a level line in to it. Drawn on the figure's own
// 200-unit grid, with a margin for the names.
function callouts(fig, st) {
  const at = PHASES.map(([, label], i) => { const y = 78 + i * 22; return { i, label, y, x: fig.anchor(i, y) }; });
  const cls = (i) => `callout b${i}${st.done[i] ? " done" : i === st.done.indexOf(false) ? " next" : ""}`;
  const lines = at.map((a) => `<path class="${cls(a.i)}" d="M${(a.x + 2).toFixed(1)} ${a.y}H209"/>`).join("");
  return h("div", { class: "callouts", "aria-hidden": "true" }, h("div", { html: `<svg viewBox="0 0 272 200">${lines}</svg>` }),
    at.map((a) => h("span", { class: cls(a.i), style: `top:${a.y / 2}%` }, a.label)));
}

function wait(mark, title, text, href, l = null) {
  return h("a", { class: "wait-row", href }, l ? traceSvg(l.id, traceOf(l), { next: true }) : h("span", { class: "wait-mark" }, icon(mark)),
    h("span", { class: "wait-text" }, h("strong", {}, title), h("span", { class: "muted small" }, text)), icon("arrow-right", "go"));
}

// A unit as the route through it: its lessons' figures in order, joined by a line.
function unitRoute(p, state, alive) {
  const stops = h("div", { class: "stops" });
  const bits = [p.exam_days != null && p.exam_days >= 0 ? (p.exam_days === 0 ? "Exam today" : `Exam in ${plural(p.exam_days, "day")}`) : "", p.sessions ? `${p.done} of ${p.sessions} sessions done` : "", p.lessons_ready < p.lessons_total ? `${p.lessons_ready} of ${p.lessons_total} lessons made` : ""].filter(Boolean);
  const el = h("article", { class: "unit", "data-reveal": "" }, h("a", { class: "unit-head", href: `#/plan/${p.id}` }, h("h3", {}, p.title), h("span", { class: "muted small" }, bits.join(", ")), icon("arrow-right", "go")), stops);
  const draw = (plan) => stops.replaceChildren(...plan.lessons.map((l) => {
    const name = l.section || l.note;
    if (!l.lesson_id || l.status !== "ready") return h("span", { class: "stop empty", title: `${name}: not made yet` }, h("i", {}));
    const lesson = state.lessons.find((x) => x.id === l.lesson_id) || { done: l.done };
    return h("a", { class: "stop", href: `#/lesson/${l.lesson_id}`, title: name, "aria-label": `${name}. ${traceLabel(traceOf(lesson))}` }, traceSvg(l.lesson_id, traceOf(lesson)));
  }));
  const known = detail.get(p.id);
  if (known) draw(known);
  else stops.replaceChildren(...Array.from({ length: Math.min(p.lessons_total || 0, 24) }, () => h("span", { class: "stop empty" }, h("i", {})))); // the same space, so nothing moves when they land
  api(`/api/plans/${p.id}`).then((plan) => { const same = JSON.stringify(detail.get(p.id)?.lessons) === JSON.stringify(plan.lessons); detail.set(p.id, plan); if (alive() && !same) draw(plan); }).catch(() => {});
  return el;
}

// Everything made, by where it came from. YouTube videos sit apart: they aren't lessons to finish.
function library({ state, unitOf }) {
  const groups = new Map();
  for (const l of state.lessons) {
    if (l.short_of) continue;
    const g = l.youtube ? "YouTube videos" : unitOf(l) || "Other notes";
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(l);
  }
  const names = [...groups.keys()].sort((a, b) => (a === "YouTube videos") - (b === "YouTube videos") || (a === "Other notes") - (b === "Other notes") || a.localeCompare(b));
  const none = h("p", { class: "muted", hidden: true }, "No lesson matches that.");
  const blocks = names.map((g) => h("section", { class: "shelf" }, h("h3", {}, g), h("ul", { class: "shelf-list" }, groups.get(g).map((l) => {
    const t = traceOf(l);
    return h("li", { "data-reveal": "", "data-words": `${l.title} ${l.source_note} ${g}`.toLowerCase() }, h("a", { href: `#/lesson/${l.id}`, title: l.summary }, traceSvg(l.id, t),
      h("span", { class: "truncate" }, l.title), h("span", { class: "muted small" }, l.youtube ? "" : t.passes ? `${t.passes} of 3` : "New")));
  }))));
  const find = h("input", { class: "input find", type: "search", placeholder: "Find a lesson", "aria-label": "Find a lesson", oninput: () => {
    const q = find.value.trim().toLowerCase();
    let any = false;
    for (const b of blocks) {
      let some = false;
      b.querySelectorAll("li").forEach((li) => { const on = li.dataset.words.includes(q); li.hidden = !on; some ||= on; });
      b.hidden = !some; any ||= some;
    }
    none.hidden = any;
  } });
  return h("section", { class: "library", "data-still": "" }, h("div", { class: "section-head" }, h("h2", {}, "All lessons"), find), blocks, none);
}

function firstRun({ state, openNotes }, offs) {
  const fig = new TraceFigure("engram", { done: [true, true, true], passes: 3, hold: 1 }, { label: "A trace: the line a lesson leaves" });
  const notes = state.tree.reduce((a, g) => a + g.notes.length, 0);
  offs.push(() => fig.stop());
  if (!reduced()) requestAnimationFrame(() => fig.arrive({ duration: 1.8 }));
  return h("section", { class: "page home" }, h("header", { class: "hero" },
    h("div", { class: "hero-text" }, h("h1", {}, "Pick a note to learn from"),
      h("p", { class: "lede" }, "engram turns it into a narrated lesson, problems you work with a coach, and cards that come back before you'd forget them."),
      h("div", { class: "row gap" }, notes ? h("button", { class: "btn primary big", onclick: openNotes }, `Browse ${plural(notes, "note")}`, icon("arrow-right")) : h("a", { class: "btn primary big", href: "#/setup" }, "Set up your vault", icon("arrow-right")))),
    h("div", { class: "hero-figure" }, fig.el)));
}
