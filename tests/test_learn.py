"""A topic becomes a course in the vault, from official sources only (engram/learn.py)."""
import re

import pytest

from engram import learn, llm
from engram.profile import Profile
from engram.vault import Vault, hub_units

NOTE = """> [!important] Where this fits
> A pod is the smallest thing Kubernetes runs.

## What a pod is
---
> [!definition] Pod
> One or more containers that share an address. """ + "It is scheduled as one unit. " * 70 + """

## Why containers share one
| kind | shares |
|---|---|
| pod | network |
See [the docs](https://evil.example/x) and [[Someone Else's Note|this]].

## Check Yourself
> [!question]- Why?
> Because.

> [!question]- How?
> So.

> [!question]- What if?
> Then.

## Formulas
---
$$a=b$$
"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    root.mkdir()
    (root / "Home.md").write_text("---\ntype: hub\n---\n# Areas\n- [[MAC2313]] — school\n  - [[CPTS]] — cert\n\n# Browse\n- [[Concepts]]\n", encoding="utf-8")
    monkeypatch.setattr(learn, "ROOT", tmp_path / "learn")
    monkeypatch.setattr(learn.time, "sleep", lambda s: None)
    found = {"sources": [
        {"url": "https://kubernetes.io/docs/pods/#top", "title": "Pods", "publisher": "Kubernetes", "kind": "official", "why": "The project's own docs"},
        {"url": "https://kubernetes.io/docs/services/", "title": "Services", "publisher": "Kubernetes", "kind": "official", "why": "Its own docs"},
        {"url": "https://kubernetes.io/docs/gone/", "title": "Gone", "publisher": "Kubernetes", "kind": "official", "why": "x"},
        {"url": "https://medium.com/k8s", "title": "A blog", "publisher": "Medium", "kind": "official", "why": "says so"},
        {"url": "https://en.wikipedia.org/wiki/Kubernetes", "title": "W", "publisher": "W", "kind": "reference", "why": "x"},
        {"url": "https://blog.example.com/k8s", "title": "B", "publisher": "B", "kind": "blog", "why": "x"}]}
    monkeypatch.setattr(llm, "research", lambda *a, **k: "Here you go: " + __import__("json").dumps(found))
    monkeypatch.setattr(learn, "_public", lambda url: None)
    monkeypatch.setattr(learn, "_robots", lambda origin: type("R", (), {"can_fetch": lambda self, a, b: True})())

    def page(url):
        if "gone" in url:
            raise learn.urllib.error.HTTPError(url, 404, "no", {}, None)
        return "T", "# Heading\n\n" + "words about pods " * 100

    monkeypatch.setattr(learn, "read_page", page)
    plan = {"name": "Kube: rnetes", "subtitle": "Running Containers", "about": "It runs containers.", "gaps": "Billing.", "units": [
        {"title": "Basics", "lectures": [{"title": "Pods", "covers": "pods", "sources": ["s1"]}, {"title": "Pod Life", "covers": "life", "sources": ["s1", "s2"]}]},
        {"title": "Network", "lectures": [{"title": "Services", "covers": "services", "sources": ["s2", "s3"]}, {"title": "Made up", "covers": "x", "sources": ["s9"]}]}]}
    monkeypatch.setattr(learn.lessons_mod, "_ask_json", lambda *a, check=None, **k: check(plan))
    monkeypatch.setattr(llm, "complete", lambda *a, **k: NOTE)
    return Vault(profile=Profile(vault=str(root)))


def test_a_topic_becomes_a_course_like_a_class(world):
    c = learn.start("kubernetes", size="quick")
    learn.research(c.id)
    c = learn.get(c.id)
    assert c.status == "review" and not (world.root / "Kube rnetes.md").exists()  # nothing written before the learner says so
    assert [s.url for s in c.sources] == ["https://kubernetes.io/docs/pods/", "https://kubernetes.io/docs/services/", "https://kubernetes.io/docs/gone/"]
    assert c.sources[2].problem == "The page doesn't exist" and not c.sources[2].file
    assert [l.title for u in c.units for l in u.lectures] == ["Pods", "Pod Life", "Services"]  # a lecture with no page behind it is dropped
    assert c.units[1].lectures[0].sources == ["s2"]  # as is a page that couldn't be read

    learn.choose(c, world, name="Kubernetes")
    out = learn.write(c.id, world)
    assert out["note"] == "Kubernetes" and learn.get(c.id).status == "done"
    hub = world.read("Kubernetes")
    units = hub_units(world, hub["body"], "Kubernetes")
    assert [(u["title"], [l["note"] for l in u["lessons"]]) for u in units] == [
        ("Unit 1 — Basics", ["Kubernetes L1 — Pods", "Kubernetes L2 — Pod Life"]), ("Unit 2 — Network", ["Kubernetes L3 — Services"])]
    group = next(g for g in world.tree() if g["hub"] == "Kubernetes")
    assert group["title"] == "Kubernetes — Running Containers" and len(group["notes"]) == 3
    note = world.read("Kubernetes L2 — Pod Life")["body"]
    assert "[Pods](https://kubernetes.io/docs/pods/)" in note and "Prev: [[Kubernetes L1 — Pods]]" in note and "[[Kubernetes L3 — Services]] — the next lecture" in note
    for n in ("L1 — Pods", "L3 — Services"):  # the vault's standard: three related notes at least
        assert world.read(f"Kubernetes {n}")["body"].split("## Related")[1].count("- [[") >= 3
    assert "Sources" not in [x["title"] for x in world.read("Kubernetes L1 — Pods")["sections"]]
    assert "evil.example" not in note and "[[Someone" not in note
    assert note.rstrip().endswith("$$a=b$$")  # formulas stay last
    home = (world.root / "Home.md").read_text(encoding="utf-8")
    assert "  - [[CPTS]] — cert\n- [[Kubernetes]] — learn (Running Containers)\n\n# Browse" in home


def test_the_learners_choices_shape_the_course(world):
    c = learn.start("kubernetes")
    learn.research(c.id)
    (world.root / "Taken.md").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="already has a note"):
        learn.choose(learn.get(c.id), world, name="Taken")
    assert learn.get(c.id).status == "review"
    c = learn.choose(learn.get(c.id), world, sources=["s2"], lectures=["0.0", "0.1", "1.0"])
    assert [l.title for u in c.units for l in u.lectures] == ["Pod Life", "Services"]  # "Pods" had only the dropped source


def test_a_run_that_fails_partway_goes_on_from_what_it_wrote(world, monkeypatch):
    c = learn.start("kubernetes")
    learn.research(c.id)
    learn.choose(learn.get(c.id), world, name="K8s")
    calls = []

    def flaky(system, prompt, **k):
        title = re.search(r"Write (L\d+)", prompt).group(1)
        calls.append(title)
        if title == "L2" and calls.count("L2") <= 1:
            raise llm.LLMError("network down")
        return NOTE

    monkeypatch.setattr(llm, "complete", flaky)
    with pytest.raises(llm.LLMError, match="1 of 3"):
        learn.write(c.id, world)
    assert "network down" in learn.get(c.id).error and not (world.root / "K8s.md").exists()  # never half a course in the vault
    learn.write(c.id, world)
    assert sorted(calls) == ["L1", "L2", "L2", "L3"] and (world.root / "K8s.md").exists()


def test_deleting_one_stops_it(world):
    c = learn.start("kubernetes")
    learn.research(c.id)
    learn.choose(learn.get(c.id), world, name="K8s")
    learn.delete(c.id)
    with pytest.raises(KeyError):
        learn.write(c.id, world)
    assert learn.all_courses() == []
    with pytest.raises(KeyError):
        learn.delete("../vault")


def test_only_the_open_web_is_read():
    for url in ("http://127.0.0.1:8765/api/settings", "http://localhost/x", "http://169.254.169.254/", "http://10.0.0.1/", "file:///etc/passwd", "http://[::1]/"):
        with pytest.raises((ValueError, OSError)):
            learn._public(url)
    assert learn.allowed("https://docs.python.org/3/") and not learn.allowed("https://someone.medium.com/x") and not learn.allowed("ftp://a.org/x")


def test_a_page_keeps_its_text_and_formulas_and_loses_its_menus():
    title, md = learn.html_to_text("""<html><title>Site | X</title><body><nav>Menu</nav><main><h1>Waves</h1><p>Speed is
      <span class="katex"><math><semantics><mi>v</mi><annotation encoding="application/x-tex">v=f\\lambda</annotation></semantics></math><span aria-hidden="true">v=fλ</span></span>.</p>
      <h2>Next</h2><a href="/b">b</a></main><footer>F</footer></body></html>""", "https://x.org/a/")
    assert title == "Waves" and "$v=f\\lambda$" in md and "## Next" in md and "https://x.org/b" in md
    assert "Menu" not in md and "fλ" not in md


def test_a_note_is_cleaned_before_it_reaches_the_vault():
    md = learn.tidy("```markdown\n# Title\nIntro\n## Lesson 2: Pods\ntext\n| a | b |\n|---|---|\n<script>x</script>![p](https://t.co/i.png)\n```sh\n# a comment\n[x](https://a.b)\n```\n```",
                    set(), Profile(vault="").lecture_re())
    assert "# Title" not in md and "## Pods\n---\ntext\n\n| a | b |" in md
    assert "script" not in md and "t.co" not in md
    assert "# a comment\n[x](https://a.b)" in md  # code is left alone


def test_a_long_source_gives_the_parts_about_the_lecture(world):
    c = learn.start("x")
    c.sources = [learn.Source(id="s1", url="https://a.org", title="Book", file="s1.md")]
    pages = learn.ROOT / c.id / "pages"
    pages.mkdir()
    filler = "\n\n".join("nothing relevant here at all " * 40 for _ in range(200))
    (pages / "s1.md").write_text(f"<!-- u -->\n{filler}\n\nThe photosystem captures light energy.\n\n{filler}", encoding="utf-8")
    text = learn.material(c, learn.Lecture(title="The Photosystem", covers="how light energy is captured", sources=["s1"]))
    assert "photosystem captures" in text and len(text) < learn.MATERIAL + 500
