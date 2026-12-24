"""engram's command line. No subcommand starts the app; the rest are for skills and scripts.

    ./engram.sh                                  start the server and open the browser
    ./engram.sh status [--json]
    ./engram.sh plan create --file plan.json     prints the plan with session ids and deep links
    ./engram.sh plan generate <plan> [--jobs N]  make every lesson in the plan that isn't ready
    ./engram.sh plan attach <plan> <key> <lesson-id>
    ./engram.sh plan show <plan> | plan list | plan delete <plan>
    ./engram.sh sessions [--from today] [--to +7d] [--json]
    ./engram.sh exam import --file exam.json [--plan P] [--session S]
    ./engram.sh lesson generate --note N [--section S] [--focus F] [--context C] [--no-video]
    ./engram.sh lesson import --file lesson.json
    ./engram.sh lesson upgrade [<lesson-id> ...] [--overwrite]   add scene checks + narration cues
    ./engram.sh lesson export <lesson-id> [--voice voicestudio] [--gender female|male]
                                                 the video as an MP4 for YouTube (+ .srt, chapters)
    ./engram.sh lesson endings <id> ...    give a video's shorts (or one short) a last line that opens a question the full lesson answers
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

from .config import ROOT, settings

DISCOVERY = Path.home() / ".engram.json"


def _advertise() -> None:
    """Let other tools (the secretary, skills) find this install."""
    info = {"home": str(ROOT), "url": f"http://{settings.host}:{settings.port}", "data": str(settings.data)}
    try:
        if not DISCOVERY.exists() or json.loads(DISCOVERY.read_text(encoding="utf-8")) != info:
            DISCOVERY.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError):
        pass


def _out(obj, as_json: bool = True) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str) if as_json else obj)


def _when(text: str | None, plans) -> datetime | None:
    """today | tomorrow | now | +3d | +12h | YYYY-MM-DD[THH:MM]"""
    if not text:
        return None
    base = plans.now()
    if text == "now":
        return base
    if text in ("today", "tomorrow"):
        d = base.replace(hour=0, minute=0, second=0, microsecond=0)
        return d + timedelta(days=1) if text == "tomorrow" else d
    m = re.fullmatch(r"\+(\d+)([dh])", text)
    if m:
        n = int(m.group(1))
        return base + (timedelta(days=n) if m.group(2) == "d" else timedelta(hours=n))
    return plans.parse_time(text)


def serve(args) -> None:
    import uvicorn

    url = f"http://{settings.host}:{args.port}"
    from . import profile

    print(f"engram: vault {profile.vault_path() or '(not set up yet: open the app to choose one)'}\nengram: {url}")
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run("engram.server:app", host=settings.host, port=args.port, log_level="warning")


def main(argv: list[str] | None = None) -> None:
    _advertise()
    p = argparse.ArgumentParser(prog="engram", description="Learn from your Obsidian vault.")
    p.add_argument("--port", type=int, default=settings.port)
    p.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    sub = p.add_subparsers(dest="cmd")

    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")

    plan = sub.add_parser("plan").add_subparsers(dest="action", required=True)
    pc = plan.add_parser("create"); pc.add_argument("--file", required=True)
    pg = plan.add_parser("generate"); pg.add_argument("plan"); pg.add_argument("--jobs", type=int, default=None)
    pa = plan.add_parser("attach"); pa.add_argument("plan"); pa.add_argument("key"); pa.add_argument("lesson")
    ps = plan.add_parser("show"); ps.add_argument("plan")
    pf = plan.add_parser("fill", help="add videos for the lectures no video of the plan teaches"); pf.add_argument("plan"); pf.add_argument("key", nargs="?", help="just this lesson's note")
    plan.add_parser("list")
    pd = plan.add_parser("delete"); pd.add_argument("plan")

    ss = sub.add_parser("sessions")
    ss.add_argument("--from", dest="start", default="today")
    ss.add_argument("--to", dest="end", default="+7d")
    ss.add_argument("--json", action="store_true")

    ex = sub.add_parser("exam").add_subparsers(dest="action", required=True)
    ei = ex.add_parser("import"); ei.add_argument("--file", required=True); ei.add_argument("--plan", default=""); ei.add_argument("--session", default="")

    le = sub.add_parser("lesson").add_subparsers(dest="action", required=True)
    lg = le.add_parser("generate")
    lg.add_argument("--note", required=True); lg.add_argument("--section", default="")
    lg.add_argument("--focus", default=""); lg.add_argument("--context", default="")
    lg.add_argument("--no-video", action="store_true", help="guided problems and practice only")
    li = le.add_parser("import"); li.add_argument("--file", required=True)
    lv = le.add_parser("video", help="(re)make the motion-graphics video for lessons, from their source notes")
    lv.add_argument("lessons", nargs="+")
    lv.add_argument("--rounds", type=int, default=2, help="repair rounds after verification")
    lv.add_argument("--no-review", action="store_true", help="skip Claude's look at the contact sheets")
    lv.add_argument("--resume", action="store_true", help="keep repairing the last saved storyboard instead of starting over")
    lx = le.add_parser("export", help="render a lesson's video to an MP4 for YouTube, with captions and chapters")
    lx.add_argument("lesson"); lx.add_argument("--voice", default=None); lx.add_argument("--gender", default="female", choices=["female", "male"])
    le_ = le.add_parser("endings", help="rewrite only the last line of a video's shorts, so it opens a question the full lesson answers")
    le_.add_argument("ids", nargs="+")
    ln = le.add_parser("narrate", help="render lessons' narration ahead in a Qwen3-TTS voice, several lines at a time")
    ln.add_argument("lessons", nargs="*", help="lesson ids"); ln.add_argument("--plan", default="", help="every lesson of this plan")
    ln.add_argument("--voice", default="", help="a Qwen3-TTS voice id: ryan, aiden, ... or clone:<name>")
    ln.add_argument("--gender", default="male", choices=["female", "male"], help="the default voice when --voice is empty")
    lc = le.add_parser("upgrade", help="add scene checks and re-storyboard lessons whose pictures sit still")
    lc.add_argument("lessons", nargs="*", help="lesson ids (default: every lesson missing checks)")
    lc.add_argument("--overwrite", action="store_true")

    lp = le.add_parser("pictures", help="draw the choices of questions that are answered by looking, in lessons and tests made without them")
    lp.add_argument("lessons", nargs="*", help="lesson ids (default: every lesson and unit test)")
    ly = le.add_parser("clarity", help="read lessons and tests once more and fix the lines that don't make sense")
    ly.add_argument("lessons", nargs="*", help="lesson ids (default: every lesson and unit test)")

    args = p.parse_args(argv)
    if args.cmd is None:
        return serve(args)

    # Imported here so `engram` (serve) starts fast and errors print cleanly.
    from . import llm, lessons, plans, secretary, tts
    from .schema import Exam, Lesson, Plan
    from .srs import srs
    from .vault import Vault

    try:
        if args.cmd == "status":
            from .profile import vault_path as _vp

            vault_path = _vp()
            info = {
                "home": str(ROOT), "url": f"http://{settings.host}:{settings.port}",
                "vault": str(vault_path or ""), "vault_ok": bool(vault_path and vault_path.is_dir()),
                "llm": llm.backend_name(), "tts": tts.available(),
                "secretary": secretary.status(),
                "plans": [plans.summary(pl) for pl in plans.all_plans()],
            }
            if args.json:
                return _out(info)
            print(f"engram {info['home']}\n  vault     {info['vault']} ({'ok' if info['vault_ok'] else 'missing'})")
            print(f"  claude    {info['llm']}\n  voices    {', '.join(info['tts'])}")
            print(f"  secretary {'connected' if info['secretary']['connected'] else 'not set up'}")
            for pl in info["plans"]:
                print(f"  plan      {pl['id']}  {pl['title']}  {pl['done']}/{pl['sessions']} sessions, {pl['lessons_ready']}/{pl['lessons_total']} lessons")
            return

        if args.cmd == "plan":
            if args.action == "create":
                created = plans.create(Plan.model_validate_json(Path(args.file).read_text(encoding="utf-8")))
                r = plans.resolve(created)
                return _out({"id": created.id, "url": f"{plans.BASE_URL}/#/plan/{created.id}",
                             "lessons": [{"key": l.key, "note": l.note, "section": l.section} for l in created.lessons],
                             "sessions": [{"id": s["id"], "phase": s["phase"], "title": s["title"], "start": s["start"], "url": s["url"]} for s in r["sessions"]]})
            if args.action == "generate":
                if plans.get(args.plan) is None:
                    raise KeyError(args.plan)
                result = plans.build(args.plan, jobs=args.jobs or settings.jobs, log=lambda m: print(m, file=sys.stderr, flush=True))
                return _out(result)
            if args.action == "fill":
                say = lambda m: print(m, file=sys.stderr, flush=True)
                new = plans.fill(args.plan, args.key, log=say) if args.key else plans.fill_plan(args.plan, log=say)
                return _out([{"key": l.key, "title": l.section, "teaches": l.teaches} for l in plans.get(args.plan).lessons if l.key in new])
            if args.action == "attach":
                plans.attach_lesson(args.plan, args.key, args.lesson)
                return _out({"ok": True})
            if args.action == "show":
                pl = plans.get(args.plan)
                if pl is None:
                    raise KeyError(args.plan)
                return _out(plans.resolve(pl))
            if args.action == "list":
                return _out([plans.summary(pl) for pl in plans.all_plans()])
            if args.action == "delete":
                plans.delete(args.plan)
                return _out({"ok": True})

        if args.cmd == "sessions":
            rows = plans.sessions_between(_when(args.start, plans), _when(args.end, plans))
            if args.json:
                return _out(rows)
            for r in rows:
                print(f"{(r['start'] or 'unscheduled')[:16]:16}  {r['status']:11} {r['plan_title']} · {r['title']}  {r['url']}")
            return

        if args.cmd == "exam" and args.action == "import":
            exam = plans.import_exam(Exam.model_validate_json(Path(args.file).read_text(encoding="utf-8")), args.plan, args.session)
            n = sum(len(s.questions) for s in exam.sections)
            pts = sum(q.points for s in exam.sections for q in s.questions)
            return _out({"id": exam.id, "questions": n, "points": pts, "minutes": exam.minutes, "url": f"{plans.BASE_URL}/#/exam/{exam.id}"})

        if args.cmd == "lesson" and args.action == "video":
            from . import video as video_mod
            from .vault import material

            vault = Vault()
            out = []
            for lid in args.lessons:
                lesson = lessons.store.get(lid)
                if lesson is None:
                    raise KeyError(lid)
                note = vault.read(lesson.source_note) if lesson.source_note else None
                if note:
                    body = material(note["body"], lesson.source_section, lesson.teaches)
                else:  # no source note: teach from the lesson's own script and practice
                    body = "\n".join(b.narration for sc in lesson.visualize for b in sc.beats)
                log = lambda m, lid=lid: print(f"{lid[:32]}  {m}", file=sys.stderr, flush=True)
                vid, report = video_mod.make_video(lesson, lesson.source_note or lesson.title, body,
                                                   rounds=args.rounds, log=log, visual_review=False if args.no_review else None, resume=args.resume)
                lesson = lessons.store.get(lid)  # reread: practice may have changed meanwhile
                lesson.video = vid
                lessons.store.save(lesson)
                out.append({"id": lid, "scenes": len(vid.scenes), "beats": sum(len(s.beats) for s in vid.scenes),
                            "duration_s": report.get("duration"), "failures_left": len(report.get("failures", [])),
                            "report": str(video_mod.FILM / lid / "report.md")})
            return _out(out)

        if args.cmd == "lesson" and args.action == "narrate":
            import time

            from .narration import directed_lines

            ids = list(args.lessons)
            if args.plan:
                pl = plans.get(args.plan)
                if pl is None:
                    raise KeyError(args.plan)
                ids += [l.lesson_id for l in pl.lessons if l.lesson_id]
            if not ids:
                raise ValueError("name lesson ids or --plan")
            out = []
            for lid in dict.fromkeys(ids):
                lesson = lessons.store.get(lid)
                if lesson is None:
                    raise KeyError(lid)
                start = time.time()
                counts = tts.render_qwen(directed_lines(lesson), args.voice, args.gender,
                                         log=lambda m, lid=lid: print(f"{lid[:32]}  {m}", file=sys.stderr, flush=True))
                out.append({"id": lid, **counts, "seconds": round(time.time() - start, 1)})
            return _out(out)

        if args.cmd == "lesson" and args.action == "upgrade":
            ids = args.lessons or [l["id"] for l in lessons.store.list()]
            done = []
            for lid in ids:
                lesson = lessons.store.get(lid)
                if lesson is None:
                    raise KeyError(lid)
                need_checks = args.overwrite or not all(sc.check for sc in lesson.visualize)
                problems = lessons.storyboard_problems(lesson)
                if need_checks:
                    lesson = lessons.add_checks(lesson, args.overwrite)
                if problems or args.overwrite:
                    lesson = lessons.choreograph(lesson, problems)
                if need_checks or problems or args.overwrite:
                    lessons.store.save(lesson)
                    beats = [b for sc in lesson.visualize for b in sc.beats]
                    left = len(lessons.storyboard_problems(lesson))
                    print(f"upgraded  {lid}  ({len(beats)} beats, {sum(len(b.cues) for b in beats)} cues, "
                          f"{sum(1 for sc in lesson.visualize if sc.check)} checks, {left} storyboard issues left)", file=sys.stderr)
                    done.append(lid)
            return _out({"updated": done})

        if args.cmd == "lesson" and args.action in ("pictures", "clarity"):
            from . import clarity, pictures

            ids = args.lessons or [l["id"] for l in lessons.store.list()]
            found = [lessons.store.get(i) for i in ids]
            if None in found:
                raise KeyError(ids[found.index(None)])
            exams = [] if args.lessons else plans.all_exams()
            if args.action == "clarity":
                edits = clarity.sweep([*found, *exams], pictures.save, log=lambda m: print(m, file=sys.stderr))
                return _out({"edits": [{"lesson": s.id, "id": e.id, "why": e.why, "was": e.old, "now": e.new} for s, e in edits]})
            drawn = pictures.backfill([*found, *exams])
            for i in drawn:
                pictures.save([*found, *exams][i])
            return _out({"pictures": {(ids[i] if i < len(ids) else exams[i - len(ids)].id): n for i, n in drawn.items()}})

        if args.cmd == "lesson" and args.action == "endings":
            from .lessons import store
            from .shorts import new_endings

            for i in args.ids:
                item = store.get(i)
                video = store.get(item.short_of) if item and item.short_of else item
                if not video or not video.video or not video.shorts:
                    raise ValueError(f"{i} isn't a video with shorts, or one of its shorts")
                made = new_endings(video, log=lambda m: print(m, file=sys.stderr, flush=True), only=i if item is not video else "")
                print(json.dumps({"video": video.id, "shorts": made}, ensure_ascii=False))
            return 0

        if args.cmd == "lesson" and args.action == "export":
            from . import export as exporter

            try:
                return _out(exporter.export(args.lesson, args.voice, args.gender, log=lambda m: print(m, file=sys.stderr)))
            except exporter.ExportError as e:
                print(f"engram: {e}", file=sys.stderr)
                sys.exit(1)

        if args.cmd == "lesson":
            if args.action == "generate":
                lesson = lessons.store.save(lessons.generate(Vault(), args.note, args.section, args.focus, args.context, video=not args.no_video))
                srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice])
            else:
                lesson = Lesson.model_validate_json(Path(args.file).read_text(encoding="utf-8"))
                lesson.id = lesson.id or lessons.slug(lesson.title)
                lessons.store.save(lesson)
                srs.add_cards(lesson.id, [c.model_dump() for c in lesson.practice])
            return _out({"id": lesson.id, "title": lesson.title, "url": f"{plans.BASE_URL}/#/lesson/{lesson.id}"})
    except KeyError as e:
        print(f"engram: not found: {e}", file=sys.stderr)
        sys.exit(2)
    except (ValueError, llm.LLMError) as e:
        print(f"engram: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
