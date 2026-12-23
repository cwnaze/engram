import json
from engram.schema import Video
from engram.shorts import short_fails
from engram.video import MINOR, static_check

LINES = [
    "Why does this heap put three on top?",
    "Watch the new key land at the bottom.",
    "It sits below its parent, a bigger eight.",
    "So the two of them swap places now.",
    "Now it sits under five, still too small.",
    "Another swap, and it rises one more level.",
    "Then nothing above it is any smaller here.",
    "That is the whole trick, called heapify up.",
    "Smallest always floats up to the very top.",
    "Which is exactly why three sits on top.",
]


def short(**over):
    beats = []
    for i, line in enumerate(LINES):
        w = line.split()
        acts = [{"do": "add", "at": " ".join(w[:2]), "obj": {"type": "node", "id": f"n{i}", "x": 300 + 40 * i, "y": 400 + 60 * i, "label": str(i), "size": "L"}},
                {"do": "focus", "at": " ".join(w[4:6]), "ids": [f"n{i}"]}]
        if i == 7:
            acts.append({"do": "payoff", "at": w[-1], "id": f"n{i}"})
        if i == len(LINES) - 1:
            acts.append({"do": "add", "at": w[-2], "obj": {"type": "caption", "id": "cta", "x": 480, "y": 1300, "text": "full lesson linked below ↓"}})
        beats.append({"narration": line, "teach": "heapify up", "actions": acts})
    v = {"format": "vertical", "palette": {"c1": "the new key"},
         "scenes": [{"heading": "Why three is on top", "kind": "short", "beats": beats}]}
    v.update(over)
    return Video.model_validate(v)


def test_a_good_short_passes():
    v = short()
    assert short_fails(v) == []
    assert [f for f in static_check(v) if not f.startswith(MINOR)] == []


def test_short_rules_catch_slow_openings_and_long_shorts():
    d = short().model_dump()
    beats = d["scenes"][0]["beats"]
    beats[0]["narration"] = "Hey guys, today we are going to look at why this heap puts three on top"
    beats[0]["actions"] = [{"do": "add", "at": "three on top", "obj": {"type": "node", "id": "n0", "x": 1000, "y": 1700, "label": "0", "size": "S"}}]
    beats[-1]["actions"] = [a for a in beats[-1]["actions"] if a.get("obj", {}).get("type") != "caption"]
    fails = "\n".join(short_fails(Video.model_validate(d))).lower()
    for expect in ["the hook is at most 10", "nothing moves on its first two words", "hey guys", "no caption pointing",
                   "size s", "outside the short's safe area"]:
        assert expect in fails, expect


def test_short_wants_one_payoff_late_and_one_scene():
    d = short().model_dump()
    beats = d["scenes"][0]["beats"]
    beats[7]["actions"] = [a for a in beats[7]["actions"] if a["do"] != "payoff"]
    beats[1]["actions"].append({"do": "payoff", "at": "bottom", "id": "n1"})
    assert any("of the way through" in f for f in short_fails(Video.model_validate(d)))
    assert "exactly one scene" in short_fails(short(scenes=[d["scenes"][0], d["scenes"][0]]))[0]


def test_vertical_videos_skip_the_lesson_structure_rules():
    fails = static_check(short())
    assert not any("hook" in f.lower() and "kind" in f for f in fails)
    assert not any("recap" in f for f in fails)


def test_everything_for_youtube_bundles_the_video_and_its_shorts(tmp_path, monkeypatch):
    from zipfile import ZipFile

    from engram import covers, export
    from engram.lessons import LessonStore
    from engram.schema import Cover, Lesson

    store = LessonStore(tmp_path / "lessons")
    monkeypatch.setattr(export, "store", store)
    monkeypatch.setattr(export, "EXPORTS", tmp_path / "exports")
    from tests.test_video import GOOD
    main = store.save(Lesson(id="vid-1", title="Heaps: why the minimum sits on top", summary="s", youtube=True,
                             video=Video.model_validate(GOOD), shorts=["s-1"]))
    store.save(Lesson(id="s-1", title="Why three is on top", summary="d", youtube=True, short_of="vid-1", video=short()))
    made = []

    def fake_make(items, folder, again=False, log=None):
        made.append([l.id for l in items])
        out = {}
        for l in items:
            l.covers = [Cover(words="Smallest wins", art=[{"kind": "prop", "model": "trophy"}])] * (1 if l.short_of else 3)
            out[l.id] = [folder(l) / n for n in covers.names(l)]
            for p in out[l.id]:
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("jpg")
        return out

    monkeypatch.setattr(covers, "make", fake_make)
    rendered = []

    def fake_export(lesson_id, *a, **k):
        d = tmp_path / "exports" / lesson_id
        d.mkdir(parents=True, exist_ok=True)
        name = export._slug(store.get(lesson_id).title)
        for ext in ("mp4", "srt", "txt"):
            (d / f"{name}.{ext}").write_text(ext)
        # the real export's plan: which sounds it was mixed from and whether it has music (a short: on)
        (d / f"{name}.voice.json").write_text(json.dumps({"mix": export._mix(), "music": bool(store.get(lesson_id).short_of)}))
        rendered.append(lesson_id)
        return {"mp4": str(d / f"{name}.mp4"), "srt": str(d / f"{name}.srt"), "description": str(d / f"{name}.txt")}

    monkeypatch.setattr(export, "export", fake_export)
    job = {}
    zpath = export.export_youtube("vid-1", "say", "female", job)
    names = ZipFile(zpath).namelist()
    top = export._slug(main.title)
    for f in ("video/thumbnail.jpg", "video/thumbnail-b.jpg", "video/thumbnail-c.jpg", "video/captions.srt", "video/description.txt", "UPLOAD.md",
              "shorts/01-why-three-is-on-top/thumbnail.jpg", "shorts/01-why-three-is-on-top/captions.srt"):
        assert f"{top}/{f}" in names, f
    assert any(n.endswith(".mp4") and "/shorts/" in n for n in names)
    assert rendered == ["vid-1", "s-1"] and made == [["vid-1", "s-1"]]
    assert not any("/shorts/" in n and "thumbnail-b" in n for n in names)
    upload = ZipFile(zpath).read(f"{top}/UPLOAD.md").decode()
    assert "Related video" in upload and main.title in upload
    assert "Category: Education" in upload and "Dynamic thumbnails" in upload
    export.export_youtube("vid-1", "say", "female", {})  # up-to-date renders are reused, not rendered again
    assert rendered == ["vid-1", "s-1"]
