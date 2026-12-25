"""The script format models write videos in: a screenplay, not JSON.

    == concept | set=city | part=1 | An array is a street
    wrong: Adding at the front is as cheap as adding at the back.
    (curious) These [1]blocks sit side by side, with no [2]gap.
    1 shot table
    1 add blocks row 960 540 values=[2,5,6] cell=150 color=c3
    2 focus row
    ask: How many blocks have to move? / = 3
    ask: What has to move? / Nothing / *Every block after it / Only the first      (one or the other)
    check: ... / a / *b / c / why: ...
    again: ... / a / *b / c / why: ...
    pics: tree a(b,c) | graph a>b b>a      (the choices above it, drawn: see pictures.py)

A cue ([1]) sits inside the sentence at the word it fires on, so an action can't point at a word that
isn't there (it was the most common mistake in the JSON), and a beat takes about half the tokens:
a video is one reply. `parse` turns a script into the storyboard the engine and the player read
(schema.Video); `write` turns a storyboard back into script, for repairs.
"""

from __future__ import annotations

import re

from pydantic import ValidationError

from .schema import MotionBeat, MotionScene, Part, Predict, SceneCheck, Video

DELIVERY = ("hook", "calm", "curious", "warm", "reveal", "wry", "grave")
KINDS = ("hook", "concept", "recap", "short")

# what the bare words after a verb mean, in order; everything else is key=value
POS: dict[str, tuple[str, ...]] = {
    "move": ("id", "x", "y"), "aim": ("id", "x", "y"), "morph": ("id",), "set": ("array", "i", "value"), "insert": ("array", "i", "value"),
    "remove": ("array", "i"), "swap": ("array", "i", "j"), "pointer": ("id", "target"), "payoff": ("id",),
    "math": ("id",), "relayout": ("id",), "param": ("id",), "count": ("id", "to"), "form": ("id",),
    "become": ("id",), "cut": ("id", "to"), "spin": ("id", "by"), "lift": ("id", "by"), "stretch": ("id", "to"), "explode": ("id",),
    "assemble": ("id",), "flatten": ("id",), "raise": ("id",), "trace": ("id",), "light": ("from",),
    "lower": ("name", "detail"), "dive": ("id",),
}
LISTS = {"focus": "ids", "shot": "focus", "camera": "focus", "exit": "ids"}  # verbs that take any number of ids
PLAIN = {"unfocus"}
VERBS = {"add", *POS, *LISTS, *PLAIN}
# what add makes; "1 caption ..." without its add is read as if it were there
TYPES = {"prop", "blocks", "bars3", "surface", "space", "vector3", "point3", "plane3", "curve3", "solid", "swarm", "node", "box", "icon",
         "text", "caption", "title", "counter", "array", "tree", "axes", "plot", "code", "edge", "arrow"}
ENDS = {"edge": ("from", "to"), "pointer": ("target",)}  # objects placed by what they join, not by x and y
FREE = {"arrow": ("x1", "y1", "x2", "y2")}


# the line that has the viewer answer before the reveal, as a repair is told to write it
ASK_FORM = ('"ask: the question / = 4" when the answer is a number or one to three words that can be worked out from what\'s '
            'on screen, else "ask: the question / one choice / *the right one / another" (2-4 choices, one of them the natural wrong idea)')


class ScriptError(ValueError):
    pass


# ---------------------------------------------------------------- values

def _split(s: str) -> list[str]:
    """Words of a command line; quotes and brackets hold together."""
    out, cur, depth, quote = [], "", 0, False
    for i, ch in enumerate(s):
        if quote:
            cur += ch
            if ch == '"' and not _escaped(s, i):
                quote = False
        elif ch == '"':
            quote = True
            cur += ch
        elif ch in "[{(":
            depth += 1
            cur += ch
        elif ch in "]})":
            depth -= 1
            cur += ch
        elif ch.isspace() and depth <= 0:
            if cur:
                out.append(cur)
            cur = ""
        else:
            cur += ch
    if cur:
        out.append(cur)
    if quote or depth > 0:
        raise ScriptError(f"unclosed {'quote' if quote else 'bracket'} in: {s[:120]}")
    return out


def _escaped(s: str, i: int) -> bool:
    """A quote inside a string is written \\"; every other backslash is TeX and stays as it is."""
    return i > 0 and s[i - 1] == "\\" and not (i > 1 and s[i - 2] == "\\")


class _Reader:
    """Relaxed JSON: bare words and keys, TeX backslashes as written."""

    def __init__(self, s: str):
        self.s, self.i = s, 0

    def ws(self):
        while self.i < len(self.s) and self.s[self.i] in " \t\n,":
            self.i += 1

    def value(self):
        self.ws()
        if self.i >= len(self.s):
            return ""
        ch = self.s[self.i]
        if ch == '"':
            return self.string()
        if ch == "[":
            self.i += 1
            out = []
            while True:
                self.ws()
                if self.i >= len(self.s):
                    raise ScriptError(f"unclosed [ in: {self.s[:100]}")
                if self.s[self.i] == "]":
                    self.i += 1
                    return out
                out.append(self.value())
        if ch == "{":
            self.i += 1
            out = {}
            while True:
                self.ws()
                if self.i >= len(self.s):
                    raise ScriptError(f"unclosed {{ in: {self.s[:100]}")
                if self.s[self.i] == "}":
                    self.i += 1
                    return out
                m = re.compile(r'\s*("[^"]*"|[\w.\-#\[\]]+)\s*[:=]\s*').match(self.s, self.i)
                if not m:
                    raise ScriptError(f"expected key:value at: {self.s[self.i:self.i + 40]}")
                self.i = m.end()
                out[m.group(1).strip('"')] = self.value()
        m = re.compile(r"(?:[^,\[\]{}\"]|\[[^\[\]{},]*\])+").match(self.s, self.i)
        if not m:
            raise ScriptError(f"can't read: {self.s[self.i:self.i + 40]}")
        self.i = m.end()
        return _bare(m.group(0).strip())

    def string(self) -> str:
        j = self.i + 1
        while j < len(self.s) and (self.s[j] != '"' or _escaped(self.s, j)):
            j += 1
        out = self.s[self.i + 1 : j].replace('\\"', '"')
        self.i = j + 1
        return out


def _bare(s: str):
    if s in ("true", "false"):
        return s == "true"
    if s == "null":
        return None
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+)", s):
        return float(s)
    return s


def _val(s: str):
    if s[:1] in "[{\"":
        r = _Reader(s)
        v = r.value()
        r.ws()
        return v if r.i >= len(s) else s.strip('"')
    return _bare(s)


KEY = re.compile(r"^([A-Za-z_][\w]*)=(.*)$", re.S)


def _args(words: list[str]) -> tuple[list, dict]:
    pos, kw = [], {}
    for w in words:
        m = KEY.match(w)
        if m:
            kw[m.group(1)] = _val(m.group(2)) if m.group(2) else ""
        else:
            pos.append(_val(w))
    return pos, kw


# ---------------------------------------------------------------- reading a script

def _action(line: str) -> dict:
    words = _split(line)
    do, rest = words[0], words[1:]
    if do not in VERBS:
        raise ScriptError(f"no action called {do!r}")
    if do == "add":
        if not rest:
            raise ScriptError("add needs a type and an id")
        if rest[0].startswith("{"):
            return {"do": "add", "objs": [_val(w) for w in rest]}
        return {"do": "add", "objs": [_object(rest)]}
    pos, kw = _args(rest)
    if do == "dive" and pos[:1] == ["out"]:
        return {"do": do, "out": True, **kw}
    if do == "shot":
        views = ("top", "high", "table", "low", "close", "wide")
        view = pos.pop(0) if pos and pos[0] in views else kw.pop("view", "table")
        return {"do": do, "view": view, **({"focus": [str(p) for p in pos]} if pos else {}), **kw}
    if do == "camera":
        if pos == ["reset"]:
            return {"do": do, "reset": True, **kw}
        return {"do": do, **({"focus": [str(p) for p in pos]} if pos else {}), **kw}
    if do in LISTS:
        return {"do": do, LISTS[do]: [str(p) for p in pos], **kw}
    if do in PLAIN:
        return {"do": do}
    if do == "swap" and len(pos) == 2:
        return {"do": do, "a": pos[0], "b": pos[1], **kw}
    if do == "become":
        if len(pos) < 3:
            raise ScriptError("become needs: old id, new type, new id")
        stay = {k: kw.pop(k) for k in ("stay", "view", "wide") if k in kw}
        return {"do": do, "id": pos[0], "obj": {"type": pos[1], "id": pos[2], **_xy(pos[3:]), **kw}, **stay}
    if do == "param":
        params = kw.pop("params", None) or {k: v for k, v in kw.items() if k != "duration"}
        return {"do": do, "id": pos[0] if pos else "", "params": params, **({"duration": kw["duration"]} if "duration" in kw else {})}
    names = POS[do]
    if len(pos) > len(names):
        raise ScriptError(f"{do} takes {', '.join(names)} and then key=value, got: {line[:100]}")
    out = {"do": do, **dict(zip(names, pos)), **kw}
    for k in ("value", "name", "detail"):
        if k in out and not (k == "value" and do == "set"):
            out[k] = str(out[k])
    return out


def _xy(pos: list) -> dict:
    return dict(zip(("x", "y"), pos))


def _object(words: list[str]) -> dict:
    pos, kw = _args(words)
    if pos and pos[0] in ("text", "caption", "title") and "text" not in kw and any(" " in str(p) for p in pos[1:]):
        i = next(i for i, p in enumerate(pos) if i and " " in str(p))  # its words given bare
        kw["text"] = str(pos.pop(i))
        if len(pos) < 2 or isinstance(pos[1], (int, float)):
            pos.insert(1, re.sub(r"[^a-z]+", "", kw["text"].lower())[:14] or "words")
    if len(pos) < 2:
        raise ScriptError(f"add needs a type and an id: {' '.join(words)[:100]}")
    kind, oid, rest = str(pos[0]), str(pos[1]), pos[2:]
    names = ENDS.get(kind) or FREE.get(kind) or ("x", "y")
    if len(rest) > len(names) and kind in ("text", "caption", "title") and "text" not in kw:
        kw["text"], rest = " ".join(map(str, rest[len(names):])), rest[: len(names)]
    if len(rest) > len(names):
        raise ScriptError(f"add {kind} {oid} takes {', '.join(names)} and then key=value")
    return _axes({"type": kind, "id": oid, **dict(zip(names, rest)), **kw})


def _axes(o: dict) -> dict:
    """A writer puts axes where their picture goes; the engine wants where their zero goes. The place is
    turned into the zero here, and a unit that leaves the picture tiny or too big for the frame is put right. `origin=true` marks a
    place that already is the zero (how `write_action` gives an older storyboard's axes)."""
    if o.get("type") != "axes" or o.pop("origin", False):
        return o
    num = lambda v, d: v if isinstance(v, (int, float)) else d
    try:
        (x0, x1), (y0, y1) = [[float(v) for v in o.get(k) or d] for k, d in (("x_range", (-4, 4)), ("y_range", (-3, 3)))]
    except (TypeError, ValueError):
        return o
    unit = num(o.get("unit"), 90) or 90
    w, h = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    unit = round(min(max(unit, min(1000 / w, 620 / h)), 1150 / w, 720 / h), 2)
    mid = [num(o.get("x"), 960), num(o.get("y"), 540)]
    return {**o, "unit": unit, "x": round(mid[0] - unit * (x0 + x1) / 2), "y": round(mid[1] + unit * (y0 + y1) / 2), "mid": mid}


CUE = re.compile(r"\s*\[(\d+)\]\s*")
SAY = re.compile(r"\{([^{}|]+)\|([^{}|]+)\}")
TAG = re.compile(r"^\((" + "|".join(DELIVERY) + r")\)\s*", re.I)
_norm = lambda w: re.sub(r"[^\w]+", "", w.lower())


def _narration(line: str) -> tuple[str, str, str, dict[int, str]]:
    """(caption, spoken, delivery, cue -> its phrase) of a narration line."""
    m = TAG.match(line)
    delivery = m.group(1).lower() if m else ""
    line = line[m.end():] if m else line
    # a cue in the middle of a word or its punctuation goes before that word
    toks = re.sub(r"(\S*?)\[(\d+)\](\S*)", lambda k: f" \x00{k[2]} {k[1]}{k[3]}", line)
    words, spoken, at = [], [], {}
    pending: list[int] = []
    # "{x sub one|ex one}" may hold spaces: held together while the line is split
    held = re.sub(r"\{[^{}]*\}", lambda k: k.group(0).replace(" ", "\x01"), toks)
    for w in held.split():
        if w[0] == "\x00":
            pending.append(int(w[1:]))
            continue
        w = w.replace("\x01", " ")
        cap, say = SAY.sub(r"\1", w), SAY.sub(lambda k: k[2].strip().replace(" ", "-"), w)
        for q in pending:
            at[q] = len(words)
        pending = []
        for i, c in enumerate(cap.split()):
            words.append(c)
            spoken.append(say if i == 0 and len(cap.split()) == 1 else c)
    for q in pending:  # a cue after the last word fires on it
        at[q] = max(0, len(words) - 1)
    normed = [_norm(w) for w in words]
    phrases = {}
    for q, i in at.items():
        while i < len(words) - 1 and not normed[i]:  # a dash has no sound to land on
            i += 1
        n = 1
        # as many words as it takes for the engine to find this spot and no earlier one
        while i + n < len(words) and any(normed[j : j + n] == normed[i : i + n] for j in range(i)):
            n += 1
        phrases[q] = " ".join(words[i : i + n])
    text, say = " ".join(words), " ".join(spoken)
    return text, "" if say == text else say, delivery, phrases


def _choices(s: str) -> tuple[str, list[str], str, str]:
    """question / a / *b / why: ... -> (question, choices, answer, explanation)"""
    parts = [p.strip() for p in re.split(r"\s+/\s+", s)]
    why = ""
    for i, p in enumerate(parts):
        if p.lower().startswith("why:"):
            why = " / ".join([p[4:].strip(), *parts[i + 1 :]])
            parts = parts[:i]
            break
    q, *opts = parts
    answer = next((o[1:].strip() for o in opts if o.startswith("*")), "")
    return q, [o.lstrip("*").strip() for o in opts], answer, why


def _beats(lines: list[tuple[int, str]], dropped: list[str] | None = None) -> tuple[list[MotionBeat], dict]:
    """The beats of a scene's lines, and its labeled lines (wrong, check, again)."""
    beats: list[MotionBeat] = []
    extra: dict[str, str] = {}
    cues: dict[int, str] = {}
    last: tuple[int, dict] | None = None
    errors = []
    asked = ""
    for n, raw in lines:
        line = raw.strip()
        if not line or line.startswith(("#", "```")):
            continue
        try:
            m = re.match(r"^(wrong|check|again|ask|note|pics):\s*(.*)$", line, re.S)  # lowercase only: a line may open "Check: ..."
            if m:
                key, text = m.group(1).lower(), m.group(2).strip()
                if key == "ask":
                    if not beats:
                        raise ScriptError("ask: comes after the line that asks it")
                    q, choices, answer, _ = _choices(text)
                    if choices and choices[0].startswith("=") and not answer:  # typed: "/ = 4" (or "/ = 1 / 2")
                        choices, answer = [], " / ".join(choices)[1:].strip()
                    beats[-1].predict = Predict(prompt=q, choices=choices, answer=answer or (choices[0] if len(choices) == 1 else ""))
                elif key == "pics":
                    drawn = [p.strip() for p in text.split("|")]
                    if asked == "ask":
                        beats[-1].predict = Predict.model_validate({**beats[-1].predict.model_dump(), "pictures": drawn})
                    elif asked:
                        extra[f"{asked} pics"] = drawn
                elif key != "note":
                    extra[key] = text
                asked = key if key in ("ask", "check", "again") else asked
                continue
            m = re.match(r"^\[?(\d+)\]?(?:([+-]\d*\.?\d+)s?)?[.:]?\s+([a-z]+3?)\b", line)
            if m and (m.group(3) in VERBS or m.group(3) in TYPES and not re.search(r"\[\d+\]", line[m.end():])):
                if not beats:
                    raise ScriptError("an action comes after the line it belongs to")
                cue = int(m.group(1))
                if cue not in cues:  # a cue it forgot to put in the line: the nearest one before it
                    if not cues:
                        raise ScriptError(f"cue {cue} isn't in its line: \"{beats[-1].narration[:60]}\"")
                    cue = max((c for c in cues if c < cue), default=min(cues))
                a = _action(("" if m.group(3) in VERBS else "add ") + line[m.start(3):])
                more = [{**a, "id": i} for i in a.pop("ids")] if a["do"] == "exit" else [a]
                for a in more:
                    a = {k: v for k, v in a.items()}
                    if m.group(2):
                        a["offset"] = float(m.group(2))
                    # things added on the same word arrive together, staggered
                    if a["do"] == "add" and last and last[0] == cue and last[1]["do"] == "add" and "offset" not in a:
                        last[1]["objs"] += a["objs"]
                        continue
                    a = {"do": a.pop("do"), "at": cues[cue], **a}
                    beats[-1].actions.append(a)
                    last = (cue, a)
                continue
            # "1 wobble row 700": an action, by its cue, whose name isn't one. Never a line to be read aloud.
            if m and int(m.group(1)) in cues and not re.search(r"\[\d+\]", line) and not re.search(r"[.?!][\"')]*$", line):
                raise ScriptError(f"no action called {m.group(3)!r}")
            text, say, delivery, cues = _narration(line)
            last = None
            b = MotionBeat(narration=text, say=say)
            if delivery:
                b.delivery = delivery
            beats.append(b)
        except (ScriptError, ValidationError) as e:
            msg = f"line {n}: {str(e).splitlines()[0]}"
            # one action nobody can read costs that action, not the whole script again
            (dropped if dropped is not None and re.match(r"^\[?\d+\]?\S*\s+[a-z]", line) else errors).append(msg)
    if errors:
        raise ScriptError("; ".join(errors[:12]))
    return beats, extra


HEAD = re.compile(r"^==\s*(.+?)\s*(?:==)?$")


def _check(extra: dict) -> SceneCheck:
    """The check of a scene's labeled lines, with its second question and either one's pictures."""
    def one(key: str) -> dict:
        q, choices, answer, why = _choices(extra[key])
        return {"question": q, "choices": choices, "answer": answer, "explanation": why, "pictures": extra.get(f"{key} pics", [])}
    return SceneCheck.model_validate({**one("check"), **({"variant": one("again")} if extra.get("again") else {})})


def parse(text: str, fmt: str = "landscape", dropped: list[str] | None = None) -> Video:
    """A whole script as a storyboard. Raises ScriptError naming every line it can't read; with a `dropped`
    list, actions it can't read are left out and named there instead."""
    palette: dict[str, str] = {}
    parts: list[Part] = []
    blocks: list[tuple[str, int, list[tuple[int, str]]]] = []
    for n, line in enumerate(text.replace("\r", "").split("\n"), 1):
        s = line.strip()
        m = HEAD.match(s)
        if m:
            blocks.append((m.group(1), n, []))
        elif blocks:
            blocks[-1][2].append((n, line))
        elif s.lower().startswith("palette:"):
            for k, v in re.findall(r"(c[1-4])\s*=\s*([^,;|]+)", s):
                palette[k] = v.strip()
        elif s.lower().startswith("part:"):
            bits = [b.strip() for b in s[5:].split("|")] + ["", "", ""]
            parts.append(Part(title=bits[0], prompt=bits[1], rubric=bits[2]))
    if not blocks:
        raise ScriptError("the script has no scenes (a scene starts with a line like: == concept | set=table | Heading)")
    scenes, errors = [], []
    for head, n, lines in blocks:
        try:
            bits = [b.strip() for b in head.split("|")]
            kind = bits[0].lower() if bits[0].lower() in KINDS else "concept"
            opts = dict(m.groups() for b in bits if (m := re.match(r"^(\w+)\s*=\s*(\S+)$", b)))
            heading = next((b for b in reversed(bits) if "=" not in b and b.lower() not in KINDS), "") or bits[-1]
            beats, extra = _beats(lines, dropped)
            if not beats:
                raise ScriptError(f"line {n}: the scene \"{heading}\" has no lines")
            for b in beats:
                b.teach = b.teach or heading
            sc = MotionScene(heading=heading, kind=kind, beats=beats, misconception=extra.get("wrong", ""),
                             part=int(opts["part"]) if opts.get("part", "").isdigit() else 0, set=opts.get("set", "table"))
            if extra.get("check"):
                sc.check = _check(extra)
            scenes.append(sc)
        except ScriptError as e:
            errors.append(str(e))
        except ValidationError as e:
            errors.append(f"line {n}: {e.errors()[0].get('msg', 'bad scene')}")
    if errors:
        raise ScriptError("; ".join(errors)[:1800])
    return Video(palette=palette, scenes=scenes, parts=parts, format=fmt)


def parse_fix(text: str, dropped: list[str] | None = None) -> tuple[dict[tuple[int, int], list[MotionBeat]], dict[int, SceneCheck]]:
    """A repair's reply: changed beats under "@ scene.beat" headers, each as the lines that replace it
    (one or more; none drops it), and "@ scene check" with a check line."""
    beats, checks = {}, {}
    blocks: list[tuple[str, int, list]] = []
    for n, line in enumerate(text.replace("\r", "").split("\n"), 1):
        if line.strip().startswith("@"):
            blocks.append((line.strip()[1:].strip(), n, []))
        elif blocks:
            blocks[-1][2].append((n, line))
    if not blocks:
        raise ScriptError("no changed beats (each starts with a line like: @ 3.2)")
    for head, n, lines in blocks:
        if m := re.match(r"^(\d+)\s+check", head):
            _, extra = _beats(lines, dropped)
            if extra.get("check"):
                checks[int(m[1])] = _check(extra)
        elif m := re.match(r"^(\d+)\.(\d+)", head):
            got, extra = _beats(lines, dropped)
            beats[(int(m[1]), int(m[2]))] = got
            if extra.get("check"):
                checks[int(m[1])] = _check(extra)
        else:
            raise ScriptError(f"line {n}: a changed beat starts with @ scene.beat, like @ 3.2")
    return beats, checks


# ---------------------------------------------------------------- writing a script

def _out(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:g}" if isinstance(v, float) else str(v)
    if v is None:
        return "null"
    if isinstance(v, list):
        return "[" + ",".join(_out(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ",".join(f"{k}:{_out(x)}" for k, x in v.items()) + "}"
    s = str(v)
    if re.fullmatch(r"[A-Za-z_][\w\-]*(\[-?\d+\]|[.#:]\w+)?", s) and s not in ("true", "false", "null"):
        return s
    return '"' + s.replace('"', '\\"') + '"'


def _kv(d: dict, skip: set) -> str:
    return "".join(f" {k}={_out(v)}" for k, v in d.items() if k not in skip and v is not None and v != "")


def _action_lines(a: dict) -> list[str]:
    do = a.get("do", "")
    skip = {"do", "at", "offset"}
    if do == "add":
        out = []
        for o in a.get("objs") or ([a["obj"]] if a.get("obj") else []):
            if o.get("type") == "axes":  # back to where the picture goes (see _axes)
                mid = o.get("mid")
                o = {**{k: v for k, v in o.items() if k != "mid"}, **({"x": mid[0], "y": mid[1]} if mid else {"origin": True})}
            names = ENDS.get(o.get("type")) or FREE.get(o.get("type")) or ("x", "y")
            lead = ""
            used = {"type", "id"}
            for k in names:
                if k not in o:
                    break
                lead += f" {_out(o[k])}"
                used.add(k)
            out.append(f"add {o.get('type')} {_out(o.get('id'))}{lead}{_kv(o, used)}")
        return out
    if do == "shot":
        return [f"shot {a.get('view', 'table')}" + "".join(f" {_out(i)}" for i in a.get("focus") or a.get("ids") or []) + _kv(a, skip | {"view", "focus", "ids"})]
    if do == "camera" and a.get("reset"):
        return ["camera reset"]
    if do == "dive" and a.get("out"):
        return ["dive out"]
    if do == "become":
        o = a.get("obj") or {}
        return [f"become {_out(a.get('id'))} {o.get('type')} {_out(o.get('id'))}{_kv(o, {'type', 'id'})}{_kv(a, skip | {'id', 'obj'})}"]
    if do == "param":
        return [f"param {_out(a.get('id'))}{_kv(a.get('params') or {}, set())}{_kv(a, skip | {'id', 'params'})}"]
    if do == "swap" and a.get("a"):
        return [f"swap {_out(a['a'])} {_out(a.get('b'))}{_kv(a, skip | {'a', 'b'})}"]
    if do == "exit":
        return [f"exit {_out(a.get('id'))}"]
    if do in LISTS:
        k = LISTS[do]
        return [do + "".join(f" {_out(i)}" for i in a.get(k) or []) + _kv(a, skip | {k})]
    lead, used = "", set(skip)
    for k in POS.get(do, ()):
        if k not in a:
            break
        lead += f" {_out(a[k])}"
        used.add(k)
    return [f"{do}{lead}{_kv(a, used)}"]


def write_beat(b: MotionBeat) -> str:
    words, normed = b.narration.split(), [_norm(w) for w in b.narration.split()]
    said = b.say.split() if b.say and len(b.say.split()) == len(words) else words
    spot: dict[int, int] = {}  # word index -> cue number
    where = []
    for a in b.actions:
        ph = [_norm(w) for w in str(a.get("at", "")).split() if _norm(w)]
        i = next((i for i in range(len(normed) - len(ph) + 1) if ph and normed[i : i + len(ph)] == ph), None)
        where.append(i if i is not None else (where[-1] if where else 0))
    for i in sorted(set(where)):
        spot[i] = len(spot) + 1
    line = " ".join((f"[{spot[i]}]" if i in spot else "") + (w if w == s else f"{{{w}|{s}}}") for i, (w, s) in enumerate(zip(words, said)))
    tag = getattr(b, "delivery", "")
    out = [(f"({tag}) " if tag else "") + line]
    for a, i in zip(b.actions, where):
        off = f"{a['offset']:+g}" if isinstance(a.get("offset"), (int, float)) and a["offset"] else ""
        out += [f"{spot[i]}{off} {x}" for x in _action_lines(a)]
    if b.predict:
        out.append(write_ask(b.predict))
        out += _pics_line(b.predict)
    return "\n".join(out)


def write_ask(p: Predict) -> str:
    typed = [f"= {p.answer}"] if p.answer and not p.choices else []
    return "ask: " + " / ".join([p.prompt, *(("*" if c == p.answer else "") + c for c in p.choices), *typed])


def drawn(beats: list[MotionBeat]) -> str:
    """What these lines put on screen and did to it, as actions (the camera and the light left out)."""
    skip = {"shot", "camera", "light", "focus", "unfocus", "spin", "payoff"}
    return "; ".join(x for b in beats for a in b.actions if a.get("do") not in skip for x in _action_lines(a))


def _check_line(key: str, c) -> str:
    return f"{key}: " + " / ".join([c.question, *(("*" if x == c.answer else "") + x for x in c.choices), f"why: {c.explanation}"]) + "".join("\n" + p for p in _pics_line(c))


def _pics_line(q) -> list[str]:
    return ["pics: " + " | ".join(q.pictures)] if q.pictures else []


def write_scene(sc: MotionScene, n: int | None = None) -> str:
    """A scene as script; with `n` (its number) every beat gets its "@ n.beat" header, for a repair."""
    out = [f"== {sc.kind} | set={getattr(sc, 'set', '') or 'table'} | part={sc.part} | {sc.heading}"]
    if sc.misconception:
        out.append(f"wrong: {sc.misconception}")
    for i, b in enumerate(sc.beats, 1):
        if n is not None:
            out.append(f"@ {n}.{i}")
        out.append(write_beat(b))
    if sc.check:
        if n is not None:
            out.append(f"@ {n} check")
        out.append(_check_line("check", sc.check))
        if sc.check.variant:
            out.append(_check_line("again", sc.check.variant))
    return "\n".join(out)


def write(video: Video) -> str:
    head = ["palette: " + ", ".join(f"{k}={v}" for k, v in video.palette.items())] if video.palette else []
    head += [f"part: {p.title} | {p.prompt} | {p.rubric}" for p in video.parts if p.title or p.prompt]
    return "\n".join(head + ["\n" + write_scene(s) for s in video.scenes])


def tokens(text: str) -> int:
    """Roughly (4 characters each), for the logs."""
    return len(text) // 4


__all__ = ["ScriptError", "parse", "parse_fix", "write", "write_scene", "write_beat", "tokens", "DELIVERY"]
