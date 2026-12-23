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

**YouTube video only** (the "What to make" menu on a note) makes just the video, skipping the guided
problems and practice. Its page is the video, playing exactly as it will publish (each quick
check counts down, then the answer is narrated), with **Render the video** under it, or **Download** once
it's rendered. Three rows below open when you need them: **Change it** (say what should change, in plain words, for the
whole video or one scene), **Files and YouTube** (the rendered file, captions, its voice, publishing) and **Shorts**.
**Cancel**, on anything being made here or in the sidebar, stops it right away, even while the model is writing;
the video and the render you had stay as they were. Publishing can't be cancelled once it has started.

## Publishing

A YouTube video's page has **Publish to YouTube**: it renders the video and its shorts (reusing renders
that are up to date), makes their thumbnails, and uploads each one through the YouTube Data API v3,
private, with a `publishAt` time. YouTube itself makes it public at that time, so engram doesn't have to be
running then. Each upload takes the next free slot on the **posting schedule** (Settings › YouTube): days
of the week and times, one set for videos and one for shorts. The default is videos on Sundays at 10:00 and
one short a day Monday to Saturday at noon. A video's shorts always go after the video, and each short's
description links to it. A short's page publishes just that short.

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
to the next free one. Google keeps uploads from an unaudited API project private, so to post publicly the
project must pass YouTube's API compliance audit. While the OAuth consent screen is in Testing, the sign-in
also expires after 7 days, so publish the app (it can stay unverified for your own use).

## Sharing lessons with another engram

Open **Export** on a lesson and choose **Engram** to download a JSON
file with the interactive video, guided exercises, and practice cards. On the receiving
installation, use **Import lessons or units** in the sidebar and select one or more lesson JSON
files. Imported videos use the receiving installation's narration settings.

Use **Export → Engram** on a unit page to share its ordered lessons, sessions, and linked exams in one Engram file. Import it with the same sidebar control.

---

[Back to the README](../README.md)
