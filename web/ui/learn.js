// Learn anything: a topic, the official sources found for it, and the course made from them. The page
// follows one course through its steps: searching, looking it over, writing. Then it's a course like
// any other, with its own page.
import { api, h } from "../util.js";
import { icon } from "./icons.js";

const SIZES = [["quick", "Quick start", "About 5 lectures"], ["full", "Full course", "About 12 lectures"], ["deep", "In depth", "About 22 lectures"]];
const plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;
const STAGE = { searching: "Finding sources", review: "Ready to look over", writing: "Being written" };

export async function learnView(ctx, id, topic) {
  return id ? courseInTheMaking(ctx, id) : startPage(ctx, topic);
}

async function startPage(ctx, topic) {
  const { setMain, strip, head, toast, watchJobs } = ctx, here = location.hash;
  const what = h("input", { class: "input learn-topic", type: "text", value: topic || "", maxlength: 200, required: true, placeholder: "e.g. How vaccines work, or Kubernetes", id: "learn-topic" });
  const goal = h("input", { class: "input", type: "text", maxlength: 500, placeholder: "Optional, e.g. enough to run my own website on it", id: "learn-goal" });
  let size = "full";
  const go = h("button", { class: "btn primary", type: "submit" }, "Find sources", icon("arrow-right"));
  const form = h("form", { class: "learn-form", onsubmit: async (e) => {
    e.preventDefault();
    if (!what.value.trim()) return what.focus();
    go.disabled = true;
    try {
      const { id } = await api("/api/learn", { method: "POST", body: { topic: what.value, goal: goal.value, size } });
      watchJobs();
      if (location.hash === here) location.hash = `#/learn/${id}`;
    } catch (e) { toast(e.message, 6000); go.disabled = false; }
  } },
    h("label", { class: "field" }, h("span", {}, "What do you want to learn?"), what),
    h("label", { class: "field" }, h("span", {}, "What do you want to be able to do with it?"), goal),
    h("fieldset", { class: "learn-sizes" }, h("legend", { class: "field-label" }, "How far do you want to go?"), SIZES.map(([k, name, text]) =>
      h("label", { class: "learn-size" }, h("input", { type: "radio", name: "size", value: k, checked: k === size, onchange: () => { size = k; } }), h("span", {}, h("strong", {}, name), h("span", { class: "muted small" }, text))))),
    h("div", { class: "row gap" }, go));
  const waiting = h("div", {});
  setMain(h("section", { class: "page learn-view" }, strip(["Learn something new"]),
    head("Learn something new", "Name a topic. engram finds official sources on it, reads them, and plans a course for you to look over. Then it writes the course into your vault, ready to make into lessons."),
    form,
    h("p", { class: "muted small learn-rule" }, "Only official documentation, standards, government agencies, universities, open textbooks, peer-reviewed research, professional societies and edited references count. Blogs, forums, Wikipedia and tutorial sites don't."),
    waiting));
  if (!topic) what.focus({ preventScroll: true }); else go.focus({ preventScroll: true });
  const drafts = await api("/api/learn").catch(() => []);
  if (location.hash !== here || !drafts.length) return;
  waiting.replaceChildren(h("section", { class: "learn-drafts" }, h("h2", {}, "Not finished yet"), h("div", { class: "wait-list" }, drafts.map((c) =>
    h("a", { class: "wait-row", href: `#/learn/${c.id}` }, h("span", { class: "wait-mark" }, icon("compass")),
      h("span", { class: "wait-text" }, h("strong", {}, c.name || c.topic), h("span", { class: "muted small" }, c.busy || c.status === "review" ? STAGE[c.status] : "Stopped partway")), icon("arrow-right", "go"))))));
}

async function courseInTheMaking(ctx, id) {
  const { setMain, strip, head, lost, watchJobs, paintJob, state, loadTree, hubHref, ask, toast } = ctx, here = location.hash;
  let c;
  try { c = await api(`/api/learn/${id}`); } catch (e) { return void lost("That course didn't open", e, () => learnView(ctx, id)); }
  if (location.hash !== here) return;
  if (c.status === "done") { await loadTree(); return void location.replace(hubHref(c.hub)); }
  const again = () => { if (location.hash === here) ctx.route(); };
  const remove = h("button", { class: "btn small", type: "button", onclick: async () => {
    if (!await ask({ title: `Delete “${c.name || c.topic}”?`, body: "Its sources and outline are forgotten. Nothing of it is in your vault yet.", yes: "Delete it", danger: true })) return;
    await api(`/api/learn/${id}`, { method: "DELETE" }).catch((e) => toast(e.message));
    location.hash = "#/learn";
  } }, "Delete");
  const page = (title, text, ...body) => setMain(h("section", { class: "page learn-view" }, strip([["Learn something new", "#/learn"], STAGE[c.status]], [remove], title), head(title, text), ...body));
  const retry = async (path, body) => { try { await api(`/api/learn/${id}/${path}`, { method: "POST", body: body || {} }); await watchJobs(); again(); } catch (e) { toast(e.message, 6000); } };

  if (c.status !== "review" || c.busy) {
    const writing = c.status === "writing";
    if (!c.busy) {
      return void page(c.name || c.topic, "", h("div", { class: "problem", role: "alert" }, h("div", {},
        h("h2", {}, writing ? "It stopped before every lecture was written" : "The search stopped"),
        h("p", { class: "muted" }, c.error || "engram was closed while it was working.", writing ? " What's written is kept." : ""),
        h("button", { class: "btn primary", type: "button", onclick: () => retry(writing ? "write" : "search") }, icon("rotate-ccw"), writing ? "Carry on" : "Search again"))));
    }
    const host = h("div", {});
    page(c.name || c.topic, writing ? "Each lecture is written from its own sources. The course goes into your vault once all of them are done." : "Finding official pages, then reading each one.", host, writing ? outline(c) : null);
    const paint = async () => {
      if (!host.isConnected) return;
      const j = state.jobs.find((x) => x.learn === id && x.status === "running");
      if (j) return paintJob(host, j, writing ? "Writing the course" : "Finding sources", "You can leave this page. The sidebar shows how far along it is.");
      stop(); await loadTree(); again();
    };
    const stop = () => document.removeEventListener("jobs", paint);
    document.addEventListener("jobs", paint);
    watchJobs();
    return stop;
  }

  // ---- looking it over: the outline and its sources, and what to leave out
  const readable = c.sources.filter((s) => s.file), unread = c.sources.filter((s) => !s.file);
  const kept = new Set(readable.map((s) => s.id)), lectures = new Set(c.units.flatMap((u, ui) => u.lectures.map((_, li) => `${ui}.${li}`)));
  const boxes = new Map();
  const name = h("input", { class: "input", type: "text", value: c.name, maxlength: 50 });
  const go = h("button", { class: "btn primary", type: "button", onclick: async () => {
    go.disabled = true;
    await retry("write", { name: name.value, sources: [...kept], lectures: [...lectures] });
    go.disabled = false;
  } });
  const has = (l) => l.sources.some((s) => kept.has(s));
  const count = () => {
    let n = 0;
    for (const [k, { box, l, row }] of boxes) { const ok = has(l); box.disabled = !ok; row.classList.toggle("off", !ok); if (ok && lectures.has(k)) n++; }
    go.disabled = !n; go.textContent = n ? `Write ${plural(n, "lecture")}` : "Pick a lecture";
  };
  const units = c.units.map((u, ui) => h("section", { class: "learn-unit" }, h("h3", {}, `Unit ${ui + 1} — ${u.title}`), u.lectures.map((l, li) => {
    const k = `${ui}.${li}`, box = h("input", { type: "checkbox", checked: true, onchange: () => { box.checked ? lectures.add(k) : lectures.delete(k); count(); } });
    const row = h("label", { class: "learn-pick" }, box, h("span", {}, h("strong", {}, l.title), h("span", { class: "muted small" }, l.covers)));
    boxes.set(k, { box, l, row });
    return row;
  })));
  const used = new Set(c.units.flatMap((u) => u.lectures.flatMap((l) => l.sources)));
  const sourceRow = (s) => h("div", { class: "learn-pick" }, h("input", { type: "checkbox", checked: true, "aria-label": `Use ${s.title}`, onchange: (e) => { e.target.checked ? kept.add(s.id) : kept.delete(s.id); count(); } }),
    h("span", {}, h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.title), h("span", { class: "muted small" }, `${c.kinds[s.kind]}, ${s.publisher}. ${s.why}`)));
  page(c.subtitle ? `${c.name} — ${c.subtitle}` : c.name, c.about,
    c.error ? h("p", { class: "error-text", role: "alert" }, c.error) : null,
    h("div", { class: "make" },
      h("div", { class: "make-cover" }, h("h2", {}, "The course"), units, c.gaps ? h("p", { class: "muted small" }, `Not covered by these sources: ${c.gaps.replace(/\.$/, "")}.`) : null),
      h("div", { class: "make-side sheet" }, h("label", { class: "field" }, h("span", {}, "Course name"), name), go,
        h("p", { class: "muted small" }, "This adds one note per lecture and a course note to your vault. Making videos comes after, from the course's page."),
        h("button", { class: "btn", type: "button", onclick: () => retry("search") }, icon("rotate-ccw"), "Search again"))),
    h("section", { class: "learn-sources" }, h("h2", {}, "Written from these sources"), readable.filter((s) => used.has(s.id)).map(sourceRow),
      unread.length ? h("details", { class: "learn-unread" }, h("summary", {}, h("span", {}, `${plural(unread.length, "page")} couldn't be read`), icon("chevron-down", "chev")),
        h("ul", {}, unread.map((s) => h("li", {}, h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.title || s.url), h("span", { class: "muted small" }, s.problem))))) : null));
  count();
}

function outline(c) {
  let n = 0;
  return h("div", { class: "learn-outline" }, c.units.map((u, ui) => h("section", { class: "learn-unit" }, h("h3", {}, `Unit ${ui + 1} — ${u.title}`),
    h("ol", { start: n + 1 }, u.lectures.map((l) => { n++; return h("li", {}, h("strong", {}, l.title), h("span", { class: "muted small" }, l.covers)); })))));
}
