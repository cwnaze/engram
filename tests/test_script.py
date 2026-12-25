"""The script format (engram/script.py): what the writer sends, and what engram makes of it."""
import pytest

from engram import script

SCRIPT = """
palette: c1=the arrow, c2=the push
part: One | "Why?" | Because.

== hook | set=stage | The stuck bolt
(hook) There's a bolt [1]stuck in the wall, and you've got a [2]wrench.
1 add solid bolt 820 560 shape=cylinder size=180 label="stuck bolt"
2 add prop w 1080 560 model=wrench size=300 color=c1
== concept | set=table | part=1 | Which push counts
wrong: Any push counts the same.
(calm) Call the arrow {a|Ay} and [1]point it right.
1 add arrow a 700 620 1100 620 color=c1 label="handle: 2 ft"
(curious) Now [1]turn it. What's left?
1 aim a 700 200
ask: What's left? / Everything / *Nothing / Half
(reveal) [1]Nothing at all.
1 payoff a
check: Which counts? / *Across / Along / why: Only across turns it.
"""


def test_a_script_becomes_a_storyboard():
    v = script.parse(SCRIPT)
    hook, concept = v.scenes
    assert (hook.kind, hook.set, concept.part, concept.misconception) == ("hook", "stage", 1, "Any push counts the same.")
    first = hook.beats[0]
    assert first.narration == "There's a bolt stuck in the wall, and you've got a wrench." and first.delivery == "hook"
    # each action is anchored to the word its cue sits on
    assert [a["at"].split()[0] for a in first.actions] == ["stuck", "wrench."]
    said = concept.beats[0]
    assert "arrow a and" in said.narration and "arrow Ay and" in said.say  # shown one way, read another
    assert concept.beats[1].predict.answer == "Nothing" and concept.check.answer == "Across"


def test_writing_a_storyboard_back_gives_the_same_one():
    v = script.parse(SCRIPT)
    assert script.parse(script.write(v)) == v


def test_a_typed_question_keeps_its_answer_both_ways():
    ask = lambda line: script.parse(SCRIPT.replace("ask: What's left? / Everything / *Nothing / Half", line)).scenes[1].beats[1].predict
    p = ask("ask: How many are left? / = 4")
    assert (p.prompt, p.choices, p.answer) == ("How many are left?", [], "4")
    assert ask("ask: What share? / = 1 / 2").answer == "1 / 2"
    p = ask("ask: Which is it? / = 4 / *= 5")  # an equals sign inside choices is just part of them
    assert p.choices == ["= 4", "= 5"] and p.answer == "= 5"
    v = script.parse(SCRIPT.replace("/ Everything / *Nothing / Half", "/ = nothing"))
    assert "ask: What's left? / = nothing" in script.write(v) and script.parse(script.write(v)) == v


def test_axes_are_placed_by_the_middle_of_the_picture():
    v = script.parse("== concept | set=table | G\nSee the [1]graph.\n1 add axes ax 960 540 x_range=[0,10] y_range=[0,5] unit=100")
    ax = v.scenes[0].beats[0].actions[0]["objs"][0]
    left, right = ax["x"], ax["x"] + 10 * ax["unit"]
    assert (left + right) / 2 == pytest.approx(960, abs=2) and (ax["y"] + ax["y"] - 5 * ax["unit"]) / 2 == pytest.approx(540, abs=2)


def test_slips_are_read_as_meant():
    v = script.parse("""== concept | set=table | S
Here's a [1]box and nothing else.
1 box b 960 540 w=200 h=100 text="A"
2 focus b""")
    acts = v.scenes[0].beats[0].actions
    assert [a["do"] for a in acts] == ["add", "focus"]  # `add` was left out
    assert acts[1]["at"] == acts[0]["at"]  # there's no [2] in the line: the nearest earlier cue


def test_an_unreadable_action_is_dropped_only_when_asked():
    bad = SCRIPT.replace("1 aim a 700 200", "1 wobble a 700 200")
    with pytest.raises(script.ScriptError):
        script.parse(bad)
    dropped = []
    assert len(script.parse(bad, dropped=dropped).scenes) == 2 and len(dropped) == 1


def test_no_scenes_is_an_error():
    with pytest.raises(script.ScriptError):
        script.parse("I can't do that.")


def test_a_fix_with_one_bad_action_keeps_the_rest():
    fix = "@ 2.1\n(calm) Now [1]look here.\n1 focus a\n1 wobble a 3\n@ 2.3\n[1]Nothing at all.\n1 payoff a"
    dropped = []
    beats, _ = script.parse_fix(fix, dropped)
    assert set(beats) == {(2, 1), (2, 3)} and [a["do"] for a in beats[(2, 1)][0].actions] == ["focus"] and len(dropped) == 1


def test_a_fraction_split_over_parts_becomes_one_part():
    from engram.video import whole_terms
    v = script.parse(r'''palette: c1=a
== concept | set=table | Roots
(calm) The [1]roots come from [2]this.
1 add math f 960 500 terms=[{id:l,tex:"r="},{id:a,tex:"\frac{-b\pm"},{id:s,tex:"\sqrt{d}",color:c3},{id:z,tex:"}{2}"},{id:e,tex:"!"}]
2 focus f.s f.z''')
    acts = whole_terms(v).scenes[0].beats[0].actions
    terms = next(a for a in acts if a["do"] == "add")["objs"][0]["terms"]
    assert [t["id"] for t in terms] == ["l", "a", "e"] and terms[1]["tex"] == r"\frac{-b\pm \sqrt{d} }{2}"
    assert next(a for a in acts if a["do"] == "focus")["ids"] == ["f.a"]
