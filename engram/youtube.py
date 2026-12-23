"""Publishing to YouTube through the YouTube Data API v3, on a posting schedule.

Each upload goes up private with a `publishAt` time: YouTube itself makes it public then, so engram
doesn't have to be running when a post goes live. The schedule gives each kind (the long videos and
the shorts) its days of the week and the times it posts on those days; every new upload takes the
next free slot of its kind. A video's shorts take slots after the video's own, so the full lesson
is already up when a short points viewers to it.

The queue (data/youtube/queue.json) keeps every post: rendered and waiting to upload, uploaded and
scheduled, or failed. Uploads use a lot of the API's daily quota (about 1,600 of the default 10,000
units each), so a video with six shorts can run out partway: what's left waits in the queue and a
background loop tries again every half hour (the quota resets at midnight Pacific). A post whose
slot passed while it waited takes the next free one.

Signing in: an OAuth client of type "Desktop app" from Google Cloud (YOUTUBE_CLIENT_ID and
YOUTUBE_CLIENT_SECRET in Settings), redirected back to engram on 127.0.0.1. The refresh token is
kept in data/youtube/token.json, readable only by this user.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import settings

DIR = settings.data / "youtube"
TOKEN = DIR / "token.json"
SCHEDULE = DIR / "schedule.json"
QUEUE = DIR / "queue.json"

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
# upload, plus force-ssl for captions; readonly to name the channel that's connected
SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.force-ssl",
          "https://www.googleapis.com/auth/youtube.readonly"]
EDUCATION = "27"  # YouTube's category id
CHUNK = 8 * 1024 * 1024  # resumable upload chunk (a multiple of 256 KiB)
LEAD = timedelta(minutes=30)  # the soonest a slot can be: time for the upload and YouTube's processing
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]  # datetime.weekday() order

# Sundays for the videos, one short a day Monday to Saturday
DEFAULT_SCHEDULE = {
    "video": {"days": [6], "times": ["10:00"]},
    "short": {"days": [0, 1, 2, 3, 4, 5], "times": ["12:00"]},
    "privacy": "public",  # what a post becomes at its slot: public or unlisted
}

# queued: rendered, waiting to upload · uploading · scheduled: on YouTube, private until its slot ·
# error: the upload failed for a reason a retry won't fix (the message says why)
THUMB_TRIES = 6  # runs (half an hour apart) a short's thumbnail is tried on
_lock = threading.RLock()  # the queue file
_run = threading.Lock()  # one uploader at a time
_pending_states: dict[str, float] = {}  # OAuth state -> when it was issued


class YouTubeError(Exception):
    pass


class QuotaError(YouTubeError):
    """The API's daily quota (or the channel's upload limit) is used up: try again later."""


# ---------------------------------------------------------------- files


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path: Path, data, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid.uuid4().hex[:6]}.tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    if private:
        os.chmod(tmp, 0o600)  # it holds a refresh token
    tmp.replace(path)


# ---------------------------------------------------------------- the schedule


def _clean_kind(raw, fallback: dict) -> dict:
    if not isinstance(raw, dict):
        return dict(fallback)
    days = sorted({int(d) for d in raw.get("days") or [] if str(d).lstrip("-").isdigit() and 0 <= int(d) <= 6})
    times = []
    for t in raw.get("times") or []:
        try:
            hh, mm = (int(x) for x in str(t).split(":"))
        except ValueError:
            raise ValueError(f"{t!r} isn't a time (use HH:MM)") from None
        if not (0 <= hh < 24 and 0 <= mm < 60):
            raise ValueError(f"{t!r} isn't a time (use HH:MM)")
        times.append(f"{hh:02d}:{mm:02d}")
    return {"days": days, "times": sorted(set(times))}


def schedule() -> dict:
    raw = _read(SCHEDULE, {})
    return {"video": _clean_kind(raw.get("video"), DEFAULT_SCHEDULE["video"]),
            "short": _clean_kind(raw.get("short"), DEFAULT_SCHEDULE["short"]),
            "privacy": raw.get("privacy") if raw.get("privacy") in ("public", "unlisted") else "public"}


def save_schedule(raw: dict) -> dict:
    clean = {"video": _clean_kind(raw.get("video"), DEFAULT_SCHEDULE["video"]),
             "short": _clean_kind(raw.get("short"), DEFAULT_SCHEDULE["short"]),
             "privacy": raw.get("privacy") if raw.get("privacy") in ("public", "unlisted") else "public"}
    for kind in ("video", "short"):
        if not clean[kind]["days"] or not clean[kind]["times"]:
            raise ValueError(f"Give the {kind}s at least one day and one time")
    _write(SCHEDULE, clean)
    return clean


def slots(rule: dict, after: datetime, taken: set[datetime], count: int = 1) -> list[datetime]:
    """The next `count` free slots of a kind's rule that are later than `after` (local time, so a
    10:00 slot stays 10:00 across a daylight-saving change)."""
    out: list[datetime] = []
    if not rule["days"] or not rule["times"]:
        return out
    day = after.astimezone().date()
    for _ in range(800):
        if day.weekday() in rule["days"]:
            for t in rule["times"]:
                hh, mm = (int(x) for x in t.split(":"))
                at = datetime(day.year, day.month, day.day, hh, mm).astimezone()
                if at > after and at not in taken:
                    out.append(at)
                    taken.add(at)
                    if len(out) == count:
                        return out
        day += timedelta(days=1)
    return out


def _when(entry: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(entry["publish_at"]).astimezone()
    except (KeyError, TypeError, ValueError):
        return None


def _taken(entries: list[dict], kind: str, skip: str = "") -> set[datetime]:
    return {w for e in entries if e["kind"] == kind and e["id"] != skip and e["status"] != "error"
            and (w := _when(e)) is not None}


# ---------------------------------------------------------------- the queue


def queue() -> list[dict]:
    with _lock:
        return _read(QUEUE, [])


def _save_queue(entries: list[dict]) -> None:
    _write(QUEUE, entries)


def _update(entry_id: str, **changes) -> dict | None:
    with _lock:
        entries = queue()
        for e in entries:
            if e["id"] == entry_id:
                e.update(changes)
                _save_queue(entries)
                return e
    return None


def for_lessons(ids: list[str]) -> list[dict]:
    """The posts of these lessons, latest first per lesson."""
    wanted = set(ids)
    return [e for e in queue() if e["lesson_id"] in wanted]


def posted(lesson_id: str) -> dict | None:
    """The lesson's live post (queued, uploading or scheduled), if it has one."""
    return next((e for e in queue() if e["lesson_id"] == lesson_id and e["status"] != "error"), None)


def enqueue(items: list[dict]) -> list[dict]:
    """Add rendered posts to the queue and give each a slot. items: {lesson_id, kind ("video" or
    "short"), parent (a short's video lesson id), title, description, mp4, srt, thumbnail}, the
    video before its shorts. A short whose video is posted (now or before) goes after it."""
    rule = schedule()
    now = datetime.now().astimezone()
    with _lock:
        entries = [e for e in queue() if not (e["status"] == "error" and e["lesson_id"] in {i["lesson_id"] for i in items})]
        added = []
        for item in items:
            if any(e["lesson_id"] == item["lesson_id"] and e["status"] != "error" for e in entries):
                continue  # already queued or posted
            after = now + LEAD
            if item["kind"] == "short":
                parent = next((e for e in entries if e["lesson_id"] == item.get("parent") and e["status"] != "error"), None)
                if parent and _when(parent):
                    after = max(after, _when(parent))
            got = slots(rule[item["kind"]], after, _taken(entries, item["kind"]))
            if not got:
                raise YouTubeError(f"The schedule has no slot for {item['kind']}s: give them a day and a time.")
            entry = {"id": uuid.uuid4().hex[:12], "status": "queued", "publish_at": got[0].isoformat(),
                     "created": now.isoformat(), "video_id": "", "error": "", "note": "", **item}
            entries.append(entry)
            added.append(entry)
        _save_queue(entries)
    return added


def remove(entry_id: str) -> None:
    """Take a post off the queue. One already on YouTube is deleted there too."""
    entry = next((e for e in queue() if e["id"] == entry_id), None)
    if entry is None:
        raise YouTubeError("No such post.")
    if entry["status"] == "uploading":
        raise YouTubeError("It's uploading right now: try again when it's done.")
    if entry.get("video_id"):
        try:
            _call("DELETE", f"{API}/videos?id={entry['video_id']}")
        except YouTubeError as e:
            if "404" not in str(e) and "notFound" not in str(e):
                raise
    with _lock:
        _save_queue([e for e in queue() if e["id"] != entry_id])


def reschedule(entry_id: str, when: str) -> dict:
    """Move a post to another time (ISO, local if it has no zone). One already on YouTube moves there too."""
    entry = next((e for e in queue() if e["id"] == entry_id), None)
    if entry is None:
        raise YouTubeError("No such post.")
    try:
        at = datetime.fromisoformat(when)
    except ValueError:
        raise YouTubeError("That isn't a date and time.") from None
    at = at.astimezone()
    if at < datetime.now().astimezone() + timedelta(minutes=15):
        raise YouTubeError("Pick a time at least 15 minutes from now.")
    if entry.get("video_id") and entry["status"] == "scheduled":
        _set_publish(entry["video_id"], at)
    return _update(entry_id, publish_at=at.isoformat())


# ---------------------------------------------------------------- OAuth


def configured() -> bool:
    return bool(os.environ.get("YOUTUBE_CLIENT_ID", "").strip() and os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip())


def _client() -> tuple[str, str]:
    if not configured():
        raise YouTubeError("Add the YouTube OAuth client ID and secret in Settings › YouTube first.")
    return os.environ["YOUTUBE_CLIENT_ID"].strip(), os.environ["YOUTUBE_CLIENT_SECRET"].strip()


def redirect_uri() -> str:
    # Desktop-app OAuth clients accept any port on the loopback address
    return f"http://127.0.0.1:{settings.port}/api/youtube/callback"


def auth_url() -> str:
    cid, _ = _client()
    state = secrets.token_urlsafe(24)
    now = time.time()
    for s, t in list(_pending_states.items()):
        if now - t > 900:
            _pending_states.pop(s, None)
    _pending_states[state] = now
    return AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": redirect_uri(), "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent", "include_granted_scopes": "true", "state": state})


def _post_form(url: str, fields: dict) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(fields).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read()[:400].decode(errors="replace")
        if "invalid_grant" in detail:
            TOKEN.unlink(missing_ok=True)
            raise YouTubeError("YouTube signed engram out (the sign-in expired or was revoked): connect again in Settings › YouTube.") from e
        raise YouTubeError(f"Google sign-in failed ({e.code}): {detail}") from e
    except urllib.error.URLError as e:
        raise YouTubeError(f"Couldn't reach Google: {e.reason}") from e


def finish_auth(code: str, state: str) -> dict:
    if _pending_states.pop(state, None) is None:
        raise YouTubeError("That sign-in link is stale: start again from Settings › YouTube.")
    cid, secret = _client()
    tok = _post_form(TOKEN_URL, {"code": code, "client_id": cid, "client_secret": secret,
                                  "redirect_uri": redirect_uri(), "grant_type": "authorization_code"})
    if not tok.get("refresh_token"):
        raise YouTubeError("Google didn't give engram a refresh token: remove engram's access at "
                           "myaccount.google.com/permissions and connect again.")
    data = {"refresh_token": tok["refresh_token"], "access_token": tok["access_token"],
            "expires": time.time() + int(tok.get("expires_in", 3600)) - 60, "channel": ""}
    _write(TOKEN, data, private=True)
    try:
        got = _call("GET", f"{API}/channels?part=snippet&mine=true")
        items = got.get("items") or []
        data["channel"] = items[0]["snippet"]["title"] if items else ""
        data["channel_id"] = items[0]["id"] if items else ""
        _write(TOKEN, data, private=True)
    except YouTubeError:
        pass
    wake()
    return status()


def disconnect() -> None:
    tok = _read(TOKEN, {})
    if tok.get("refresh_token"):
        try:  # best effort: revoke it at Google too
            urllib.request.urlopen(urllib.request.Request(
                "https://oauth2.googleapis.com/revoke?" + urllib.parse.urlencode({"token": tok["refresh_token"]}),
                method="POST"), timeout=10)
        except (urllib.error.URLError, OSError):
            pass
    TOKEN.unlink(missing_ok=True)


def status() -> dict:
    tok = _read(TOKEN, {})
    return {"configured": configured(), "connected": bool(tok.get("refresh_token")), "channel": tok.get("channel", ""),
            "channel_id": tok.get("channel_id", ""), "redirect_uri": redirect_uri()}


def _access_token() -> str:
    tok = _read(TOKEN, {})
    if not tok.get("refresh_token"):
        raise YouTubeError("Connect a YouTube channel in Settings › YouTube first.")
    if tok.get("access_token") and tok.get("expires", 0) > time.time():
        return tok["access_token"]
    cid, secret = _client()
    fresh = _post_form(TOKEN_URL, {"refresh_token": tok["refresh_token"], "client_id": cid,
                                    "client_secret": secret, "grant_type": "refresh_token"})
    tok.update(access_token=fresh["access_token"], expires=time.time() + int(fresh.get("expires_in", 3600)) - 60)
    _write(TOKEN, tok, private=True)
    return tok["access_token"]


# ---------------------------------------------------------------- API calls


def _raise_for(e: urllib.error.HTTPError) -> None:
    body = e.read()[:2000].decode(errors="replace")
    reason, message = "", body[:300]
    try:
        err = json.loads(body).get("error") or {}
        reason = ((err.get("errors") or [{}])[0]).get("reason", "") or err.get("status", "")
        message = err.get("message") or message
    except (ValueError, AttributeError):
        pass
    if reason in ("quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded", "dailyLimitExceeded"):
        raise QuotaError(f"YouTube's {'upload limit' if reason == 'uploadLimitExceeded' else 'daily API quota'} is used up for today")
    if e.code == 401:
        raise YouTubeError("YouTube didn't accept engram's sign-in: connect again in Settings › YouTube.")
    raise YouTubeError(f"YouTube error {e.code}{f' ({reason})' if reason else ''}: {message}")


def _call(method: str, url: str, body: bytes | dict | None = None, headers: dict | None = None,
          raw: bool = False, timeout: int = 60):
    hdrs = {"Authorization": f"Bearer {_access_token()}", **(headers or {})}
    if isinstance(body, dict):
        body = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json; charset=UTF-8")
    req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        if raw and e.code == 308:
            return e  # resumable upload: "go on"
        _raise_for(e)
    except urllib.error.URLError as e:
        raise YouTubeError(f"Couldn't reach YouTube: {e.reason}") from e
    if raw:
        return resp
    with resp:
        data = resp.read()
    return json.loads(data) if data.strip() else {}


def _rfc3339(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _status_body(at: datetime) -> dict:
    # private until publishAt, then YouTube makes it public; unlisted has no scheduled flip, so an
    # unlisted post goes up unlisted at once
    said = {"selfDeclaredMadeForKids": False,
            # YouTube's "AI use" answer: it asks for one when a person's voice is generated to narrate a
            # video. Sent on every write, since an update that leaves it out could clear it.
            "containsSyntheticMedia": True}
    if schedule()["privacy"] == "unlisted":
        return {"privacyStatus": "unlisted", **said}
    return {"privacyStatus": "private", "publishAt": _rfc3339(at), **said}


def _set_publish(video_id: str, at: datetime) -> None:
    _call("PUT", f"{API}/videos?part=status", {"id": video_id, "status": _status_body(at)})


def _title(text: str) -> str:
    # YouTube: at most 100 characters, no angle brackets
    clean = " ".join(text.replace("<", "").replace(">", "").split())
    return clean if len(clean) <= 100 else clean[:99].rstrip() + "…"


def _description(text: str) -> str:
    return text.replace("<", "‹").replace(">", "›")[:5000]


def upload_video(path: Path, title: str, description: str, at: datetime, tags: list[str] | None = None,
                 progress=lambda pct: None) -> str:
    """A resumable upload of the MP4, private until `at`. Returns the new video's id."""
    size = path.stat().st_size
    meta = {"snippet": {"title": _title(title), "description": _description(description), "categoryId": EDUCATION,
                        "tags": tags or [], "defaultLanguage": "en", "defaultAudioLanguage": "en"},
            "status": _status_body(at)}
    start = _call("POST", f"{UPLOAD}/videos?uploadType=resumable&part=snippet,status", meta,
                  headers={"X-Upload-Content-Length": str(size), "X-Upload-Content-Type": "video/mp4"}, raw=True)
    location = start.headers.get("Location")
    start.close()
    if not location:
        raise YouTubeError("YouTube didn't start the upload.")
    sent = 0
    with open(path, "rb") as f:
        while True:
            f.seek(sent)
            chunk = f.read(CHUNK)
            end = sent + len(chunk) - 1
            for attempt in range(5):
                try:
                    resp = _call("PUT", location, chunk, raw=True, timeout=300,
                                 headers={"Content-Type": "video/mp4", "Content-Range": f"bytes {sent}-{end}/{size}"})
                    break
                except YouTubeError as e:
                    if isinstance(e, QuotaError) or attempt == 4 or not any(c in str(e) for c in ("500", "502", "503", "504", "reach")):
                        raise
                    time.sleep(2 ** attempt * 3)
            if resp.status in (200, 201):
                with resp:
                    return json.loads(resp.read())["id"]
            rng = resp.headers.get("Range", "")  # 308: what it has so far
            resp.close()
            sent = int(rng.rsplit("-", 1)[1]) + 1 if rng else sent
            progress(round(100 * sent / size))


def set_thumbnail(video_id: str, path: Path) -> None:
    _call("POST", f"{UPLOAD}/thumbnails/set?videoId={video_id}&uploadType=media", path.read_bytes(),
          headers={"Content-Type": "image/jpeg"})


def _thumbnail(entry: dict, video_id: str) -> str:
    """Set a post's thumbnail, and return what to say about it when that didn't work. YouTube takes a short's only
    once it has processed the video, minutes after the upload, so a refused one is tried again on later runs."""
    path = Path(entry.get("thumbnail") or "")
    tries = 0
    note = ""
    if path.is_file():
        try:
            set_thumbnail(video_id, path)
        except YouTubeError as e:
            tries = entry.get("thumb_tries", 0) + 1
            if entry["kind"] == "short" and tries < THUMB_TRIES:
                note = "Its thumbnail goes on once YouTube has processed the short."
            else:
                tries = 0
                note = ("No custom thumbnail: verify the channel's phone number in YouTube Studio to allow them."
                        if "403" in str(e) else f"Thumbnail: {e}")
    _update(entry["id"], thumb_tries=tries)
    return note


def add_captions(video_id: str, srt_path: Path) -> None:
    boundary = uuid.uuid4().hex
    meta = json.dumps({"snippet": {"videoId": video_id, "language": "en", "name": "English", "isDraft": False}})
    body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
            f"--{boundary}\r\nContent-Type: application/x-subrip\r\n\r\n").encode() + srt_path.read_bytes() + f"\r\n--{boundary}--".encode()
    _call("POST", f"{UPLOAD}/captions?uploadType=multipart&part=snippet", body,
          headers={"Content-Type": f"multipart/related; boundary={boundary}"})


# ---------------------------------------------------------------- the uploader


def _short_description(entry: dict, entries: list[dict]) -> str:
    """A short's description, with a link to its video once that has an id."""
    parent = next((e for e in entries if e["lesson_id"] == entry.get("parent") and e.get("video_id")), None)
    text = entry["description"]
    if parent:
        link = f"Watch the full lesson: https://youtu.be/{parent['video_id']}"
        text = text.replace("#shorts", f"{link}\n\n#shorts") if "#shorts" in text else f"{text}\n{link}\n"
    return text


def process(log=lambda m: None, progress=lambda pct: None) -> dict:
    """Upload every queued post, videos before their shorts. Stops at the quota and leaves the rest
    queued for the next run. Returns counts."""
    if not _run.acquire(blocking=False):
        return {"uploaded": 0, "waiting": len([e for e in queue() if e["status"] == "queued"]), "busy": True}
    uploaded, waiting = 0, 0
    try:
        if not status()["connected"]:
            return {"uploaded": 0, "waiting": len([e for e in queue() if e["status"] == "queued"]), "connected": False}
        for e in queue():  # a short's, sent before YouTube had processed it
            if e.get("thumb_tries") and e.get("video_id"):
                _update(e["id"], note=_thumbnail(e, e["video_id"]))
        # a run that died mid-upload left its post "uploading": it starts over
        for e in queue():
            if e["status"] == "uploading":
                _update(e["id"], status="queued")
        todo = sorted((e for e in queue() if e["status"] == "queued"), key=lambda e: (e["kind"] != "video", e["publish_at"]))
        for n, entry in enumerate(todo):
            entries = queue()
            if entry["kind"] == "short" and entry.get("parent"):
                parent = next((e for e in entries if e["lesson_id"] == entry["parent"] and e["status"] != "error"), None)
                if parent and not parent.get("video_id"):
                    waiting += 1  # its video goes first, so the short can link to it
                    continue
            # a slot that passed while it waited: the next free one (after its video's, for a short)
            at = _when(entry)
            now = datetime.now().astimezone()
            if at is None or at < now + LEAD:
                after = now + LEAD
                parent = next((e for e in entries if e["lesson_id"] == entry.get("parent") and e["status"] != "error"), None)
                if parent and _when(parent):
                    after = max(after, _when(parent))
                got = slots(schedule()[entry["kind"]], after, _taken(entries, entry["kind"], skip=entry["id"]))
                if not got:
                    _update(entry["id"], status="error", error="The schedule has no slot for this kind of post.")
                    continue
                at = got[0]
                _update(entry["id"], publish_at=at.isoformat(), note="Moved to the next slot: the one it had passed while it waited.")
            mp4 = Path(entry["mp4"])
            if not mp4.is_file():
                _update(entry["id"], status="error", error="Its rendered MP4 is gone: publish it again to render it.")
                continue
            _update(entry["id"], status="uploading", error="")
            label = f"{'Video' if entry['kind'] == 'video' else 'Short'}: {entry['title']}"
            log(f"Uploading {label}")
            try:
                desc = _short_description(entry, entries) if entry["kind"] == "short" else entry["description"]
                vid = upload_video(mp4, entry["title"], desc, at, tags=entry.get("tags") or [],
                                   progress=lambda pct, n=n: progress(round((n * 100 + pct) / max(1, len(todo)))))
            except QuotaError as e:
                _update(entry["id"], status="queued", error=f"{e}: engram tries again every half hour.")
                waiting += len(todo) - n
                break
            except YouTubeError as e:
                transient = any(s in str(e) for s in ("reach", " 500", " 502", " 503", " 504"))
                _update(entry["id"], status="queued" if transient else "error", error=str(e))
                if "sign-in" in str(e) or "connect" in str(e).lower():
                    break
                continue
            _update(entry["id"], status="scheduled", video_id=vid, uploaded=datetime.now().astimezone().isoformat())
            uploaded += 1
            notes = []
            if (why := _thumbnail(entry, vid)):
                notes.append(why)
            srt_path = Path(entry.get("srt") or "")
            if entry["kind"] == "video" and srt_path.is_file():  # shorts have theirs burned in
                try:
                    add_captions(vid, srt_path)
                except YouTubeError as e:
                    notes.append(f"Captions: {e}")
            if notes:
                _update(entry["id"], note=" ".join(notes))
        return {"uploaded": uploaded, "waiting": waiting}
    finally:
        _run.release()


def refresh_published() -> None:
    """Mark scheduled posts whose time has come as published (no API call: YouTube flips them)."""
    now = datetime.now().astimezone()
    with _lock:
        entries = queue()
        changed = False
        for e in entries:
            if e["status"] == "scheduled" and (w := _when(e)) and w <= now:
                e["status"] = "published"
                changed = True
        if changed:
            _save_queue(entries)


_wake = threading.Event()


def wake() -> None:
    _wake.set()


def _loop() -> None:
    while True:
        try:
            refresh_published()
            if any(e["status"] == "queued" or e.get("thumb_tries") for e in queue()) and status()["connected"]:
                process()
        except Exception:  # the loop must outlive one bad run
            import traceback

            traceback.print_exc()
        _wake.wait(1800)
        _wake.clear()


def start() -> None:
    threading.Thread(target=_loop, daemon=True, name="youtube-uploads").start()
