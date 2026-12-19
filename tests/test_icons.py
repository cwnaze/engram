from engram import icons, sfx
from engram.schema import Video


def test_every_suggested_and_sounded_icon_exists():
    assert all(icons.exists(n) for n in icons.SUGGESTED)
    assert all(icons.exists(n) for names in sfx.ICON_SOUNDS.values() for n in names)
    assert set(sfx.ICON_SOUNDS) <= set(sfx.SOUNDS)  # every picture sound is a prepared file


def test_a_picture_plays_what_it_is():
    """A clock ticks, a coin drops; an icon with no sound of its own makes the ordinary appear sound."""
    assert sfx.sound_for("add", "icon:clock") == "clock"
    assert sfx.sound_for("add", "icon:coins") == "coin"
    assert sfx.sound_for("morph", "icon:lock-open") == "lock"
    assert sfx.sound_for("add", "icon:shapes") == sfx.sound_for("add", "box")


def test_an_unknown_icon_name_fails_with_suggestions():
    from engram.video import static_check

    beat = {"narration": "Every request races a clock and costs money.", "teach": "t",
            "actions": [{"do": "add", "at": "clock", "obj": {"type": "icon", "id": "c", "x": 900, "y": 500, "icon": "stopwatch"}},
                        {"do": "morph", "at": "money", "id": "c", "icon": "money"}]}
    v = Video.model_validate({"palette": {}, "scenes": [{"heading": "h", "kind": "hook", "beats": [beat]}]})
    fails = [f for f in static_check(v) if "icon" in f]
    assert any('"stopwatch"' in f and "timer" in f for f in fails)
    assert any('"money"' in f and "coins" in f for f in fails)


def test_suggestions_find_the_picture_for_a_word():
    assert icons.suggest("money")[0] in {"coins", "wallet", "banknote", "dollar-sign", "piggy-bank"}
    assert "clock" in icons.suggest("clock-face")
