# YouTube and sharing

## Exporting a video

Choosing **Export → YouTube** on a lesson (or running `./engram.sh lesson export <lesson-id> [--voice voicestudio] [--gender male]`)
renders its video to a 1080p MP4 with the narration mixed in. Each quick check becomes a
pause-and-think card: the question and choices stay up for 10 seconds with a countdown, then the
answer is revealed and the narrator says why it's right and why each other choice isn't. Next to
the MP4 in `data/exports/<lesson>/` are captions (`.srt`, to upload with the video) and a
description with chapter timestamps, ending with a credit that links to this repository. The voice is VoiceStudio while it's running, otherwise the
default narrator. Exporting needs ffmpeg (`brew install ffmpeg`).

On a unit page, **Export → YouTube** renders every lecture in order and offers one ZIP download with numbered MP4s, captions, and descriptions.

A video holds about nine minutes, so a note with more lectures than that becomes several videos, one topic each.
engram reads the whole note, puts every lecture in exactly one of them, checks each script for lectures it left out,
and lists the videos not made yet under the note's first one. For videos made before it did this, **Find missing
lectures** (the course's ⋯ menu, or `engram plan fill PLAN`) reads what they teach and lists a video for whatever they leave out.

**YouTube video only** (the "What to make" menu on a note) makes just the video, skipping the guided
problems and practice. Its page is the video, playing exactly as it will publish (each quick
check counts down, then the answer is narrated), with **Upload** right under it. Three rows below open when you need them: **Change it** (say what should change, in plain words, for the
whole video or one scene), **Rendered file and voice** (watch the MP4, change its voice) and **Shorts**.
**Cancel**, on anything being made here or in the sidebar, stops it right away, even while the model is writing;
the video and the render you had stay as they were. Publishing can't be cancelled once it has started.

The **Upload** row is always there, even while something is being made. **Upload to YouTube** sends the video and its
shorts to your channel (see below). **Download everything** is for uploading them yourself: one ZIP with the video, its shorts,
thumbnails, captions, descriptions and a checklist with every title. Whatever isn't rendered yet is rendered first, and the download starts by itself.
Under it, **Render the video** makes only the video, and **Render the shorts** makes only the shorts that aren't rendered or have changed.
Once they're up to date, both buttons stay, to render them again.

## Thumbnails

Each thumbnail is drawn on its own (`engram/covers.py`, `web/thumb.js`) rather than taken from a frame: one idea, a
bright ground, one or two big things and at most a few words, so it still reads at the size a phone shows it. One small model call
thinks up a video's and its shorts' together. They're on the video's page under **Thumbnails and upload details**,
where **Think of new ones** starts over without touching the video.

A video gets three, each on a different idea, for the two experiments YouTube Studio offers under
**Thumbnail › Experiments** (on a computer, with [advanced features](https://support.google.com/youtube/answer/9890437) on):

- [**A/B testing**](https://support.google.com/youtube/answer/13861714) ends within two weeks and keeps the one with the most watch time.
- [**Dynamic thumbnails**](https://support.google.com/youtube/answer/18997321) keeps running and shows each viewer the one likeliest to keep them watching.

A video can run one at a time. Neither works on shorts or on a private video, and YouTube's API can't start either, so
that step is by hand. Publishing sets the first thumbnail.

## Education fields

YouTube Studio's Education category also asks for a type, problems, academic system, level, and exam or course. The API
has no way to send them, so engram works them out and lists them on the video's page and in `UPLOAD.md`. **Problems** is
each quick check with the time its explanation starts, ready to paste.

## Publishing

A YouTube video's page has **Upload to YouTube**: it renders the video and its shorts (reusing renders
that are up to date), makes their thumbnails, and uploads each one through the YouTube Data API v3,
private, with a `publishAt` time. YouTube itself makes it public at that time, so engram doesn't have to be
running then. Each upload takes the next free slot on the **posting schedule** (Settings › YouTube): days
of the week and times, one set for videos and one for shorts. The default is videos on Sundays at 10:00 and
one short a day Monday to Saturday at noon. A video's shorts always go after the video, and each short's
description links to it. A short's page publishes just that short.

Each short answers its own question, then its last line opens a new one that the full lesson answers, so a viewer
has a reason to follow the link. Set the video as each short's **Related video** in YouTube Studio. For shorts made
before this, `./engram.sh lesson endings <video-id>` rewrites only that last line and its picture; the lines before
it, and their recorded voice, stay as they were. Render a short again after changing it.

Every upload is marked as made with AI (`containsSyntheticMedia`), because
[YouTube asks for that](https://blog.youtube/news-and-events/disclosing-ai-generated-content/) when a person's voice
is generated to narrate a video. If you upload an exported file yourself, answer **Yes** to **AI use** in YouTube Studio.

Setup: in Google Cloud, turn on the YouTube Data API v3, make an OAuth client of type **Desktop app**, paste
its ID and secret into Settings › YouTube, and press **Connect a YouTube channel**. Upcoming posts are listed
there and on each video's page. A post that hasn't uploaded yet can be removed, and deleting one that has
also deletes it on YouTube.

Each upload costs about 1,600 of the API's default 10,000 daily quota units, so a video with six shorts
won't all upload in one day. What's left waits on the queue (`data/youtube/queue.json`) and engram tries
again every half hour. The quota resets at midnight Pacific. A post whose slot passed while it waited moves
to the next free one. (Since November 2, 2026, YouTube no longer keeps uploads from unverified API projects private.)
While the OAuth consent screen is in Testing, the sign-in
also expires after 7 days, so publish the app (it can stay unverified for your own use).

## Sharing lessons with another engram

Open **Export** on a lesson and choose **Engram** to download a JSON
file with the interactive video, guided exercises, and practice cards. On the receiving
installation, use **Import lessons or units** in the sidebar and select one or more lesson JSON
files. Imported videos use the receiving installation's narration settings.

Use **Export → Engram** on a unit page to share its ordered lessons, sessions, and linked exams in one Engram file. Import it with the same sidebar control.

---

[Back to the README](../README.md)
