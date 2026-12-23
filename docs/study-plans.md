# Study plans and practice exams

A **plan** strings lessons into dated sessions toward an exam (or a self-study topic):

| Session | What happens in engram |
|---|---|
| **Learn** | the session's lessons, phases 1 and 2 |
| **Reps** | the due practice cards from those lessons |
| **Practice exam** | a timed exam: auto-saved answers, objective questions checked locally, written answers graded by Claude against a rubric, a by-topic score with links to the lessons to redo |
| **Debrief** | the last practice exam's weak topics, and the lessons to redo |

Cards from a plan's lessons first come due at their Reps session. Their intervals are capped so every
card comes back at least once more before the exam.

Plans are made by the `/study-plan` and `/learn` Claude Code skills, through the CLI below.

## Study calendar

If the [secretary](https://github.com/cwnaze/claude-secretary) plugin is set up (`~/.claude-secretary.json`),
engram reads its calendar file. If your calendar is kept online instead (the secretary's `connector` backend,
or no secretary at all), paste its private iCal address in **Settings > Calendar** (`ENGRAM_CALENDAR_URL`). In Google
Calendar that's *Settings > your calendar > Integrate calendar > Secret address in iCal format*. It opens the whole
calendar to anyone who has it, so engram stores it like a key and saves only the events that link to a session.
It's read again every two minutes while engram is in use, but Google decides how fresh that address is, so a move can
take a while to arrive.

A study block whose description contains a session's deep link
(`http://127.0.0.1:8765/#/session/<plan>/<session>`) **is** that session: its time comes from the calendar,
so moving the block in your calendar moves the session in engram. Clicking the link in your calendar
app opens the session. engram never writes to the calendar; the skills book blocks through the secretary.

## Command line

```
./engram.sh status [--json]
./engram.sh plan create --file plan.json      # prints plan id + every session's deep link
./engram.sh plan generate <plan> [--jobs N]   # make the plan's lessons, ENGRAM_JOBS (3) at a time; re-runnable
./engram.sh plan attach <plan> <key> <lesson-id>
./engram.sh plan show|delete <plan>  ·  plan list
./engram.sh sessions [--from today] [--to +7d] [--json]
./engram.sh exam import --file exam.json [--plan P] [--session S]
./engram.sh lesson generate --note N [--section S] [--focus F] [--context C]
./engram.sh lesson import --file lesson.json
./engram.sh lesson upgrade [<lesson-id> ...]    # add checks and re-storyboard lessons whose pictures sit still
```

Every run writes `~/.engram.json` (`home`, `url`, `data`) so skills and other tools can find this install.
The plan and exam formats are the Pydantic models in `engram/schema.py`.

---

[Back to the README](../README.md)
