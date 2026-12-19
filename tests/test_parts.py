from engram.parts import TARGET, fill, numbers
from engram.schema import Video


def scene(kind, words, part=0):
    return {"heading": f"{kind} {words}", "kind": kind, "part": part,
            "beats": [{"narration": " ".join(["word"] * words), "actions": []}]}


def test_planned_parts_are_kept_and_renumbered():
    v = Video.model_validate({"scenes": [scene("hook", 20), scene("concept", 300, 2), scene("concept", 300, 2),
                                         scene("concept", 300, 5), scene("recap", 100)]})
    assert numbers(v) == [1, 1, 1, 2, 2]


def test_an_older_video_is_grouped_into_parts_of_about_five_minutes():
    v = Video.model_validate({"scenes": [scene("hook", 30)] + [scene("concept", 300) for _ in range(9)] + [scene("recap", 120)]})
    nums = numbers(v)
    assert nums[0] == 1 and nums[-1] == nums[-2]
    for p in set(nums):
        words = sum(300 for s, n in zip(v.scenes, nums) if n == p and s.kind == "concept")
        assert 2 <= words // 300 <= 4 and words <= TARGET + 300
    fill(v)
    assert len(v.parts) == max(nums) and all(s.part for s in v.scenes)


def test_a_short_is_one_part():
    v = Video.model_validate({"format": "vertical", "scenes": [scene("short", 90)]})
    assert numbers(v) == [1]


def test_a_lone_short_last_scene_joins_the_part_before():
    v = Video.model_validate({"scenes": [scene("hook", 20), scene("concept", 400), scene("concept", 400),
                                         scene("concept", 100), scene("recap", 50)]})
    assert max(numbers(v)) == 1
