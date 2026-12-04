# -*- coding: utf-8 -*-
"""
Social-media uploads for the Editz Agents bot.

Platforms (env var names are FIXED — the tokens are set up separately
and land on the next deploy; do NOT rename these):
  YouTube:   YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET,
             YOUTUBE_REFRESH_TOKEN
  Instagram: INSTAGRAM_USER_ID, INSTAGRAM_ACCESS_TOKEN
  Facebook:  FACEBOOK_PAGE_ID, FACEBOOK_PAGE_ACCESS_TOKEN

RULES (never fake these):
- An upload happens ONLY when the user attaches a video file AND
  explicitly confirms that video + its title/description (see the
  !upload confirm flow in bot.py). Nothing here uploads on its own.
- A platform whose tokens are missing is reported as "not connected
  yet" — never a fake success.
- Instagram's Graph API needs the video at a PUBLIC URL. When the
  user attaches a video, the bot serves it from its own public URL
  (keepalive.py /uploads/<random-token>.mp4, 1-hour TTL) — no third
  party involved.
- The bot NEVER downloads music/audio from YouTube and NEVER bakes
  audio into video files on its own. mux_video_audio() only mixes
  files the USER supplies (video + audio attachments).

YouTube quota: videos.insert costs ~1,600 units of the default
10,000 units/day — about 6 uploads a day on the free quota.
Instagram/Facebook long-lived tokens last ~60 days and then need
renewing (re-run the token setup); the YouTube refresh token is
long-lived unless revoked.
"""

import json
import os
import re
import secrets
import subprocess
import tempfile
import time

import requests

YOUTUBE_API = "https://www.googleapis.com/upload/youtube/v3/videos"
YOUTUBE_VIDEOS_API = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_THUMBS_API = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
YOUTUBE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GRAPH_API = "https://graph.facebook.com/v21.0"
GRAPH_VIDEO_API = "https://graph-video.facebook.com/v21.0"

# Discord's own attachment limit for the user is 25 MB; the bot caps
# uploads at 100 MB so a huge file never hangs the bot.
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
# What the bot may send back to Discord as a file (Discord limit).
MAX_DISCORD_FILE_BYTES = 25 * 1024 * 1024
# Instagram container polling: wait this long between status checks.
_IG_POLL_SLEEP_SECONDS = 5

PLATFORM_ALIASES = {
    "youtube": "youtube", "yt": "youtube",
    "instagram": "instagram", "ig": "instagram", "insta": "instagram",
    "facebook": "facebook", "fb": "facebook",
    "all": "all",
}

UPLOAD_ENV = {
    "youtube": ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
                "YOUTUBE_REFRESH_TOKEN"),
    "instagram": ("INSTAGRAM_USER_ID", "INSTAGRAM_ACCESS_TOKEN"),
    "facebook": ("FACEBOOK_PAGE_ID", "FACEBOOK_PAGE_ACCESS_TOKEN"),
}

DISPLAY = {"youtube": "YouTube", "instagram": "Instagram",
           "facebook": "Facebook"}

# Last successful upload per platform (video ids only — never tokens).
LAST_UPLOAD = {}


def last_youtube_upload():
    """Video id of the most recent successful YouTube upload ("" if none)."""
    return LAST_UPLOAD.get("youtube", "")


class UploadError(Exception):
    """An upload (or token step) failed — message is user-facing."""


def _env(name):
    return os.environ.get(name, "").strip()


def platform_status():
    """Which platforms have their tokens (env presence only).

    Returns {"youtube": bool, "instagram": bool, "facebook": bool}.
    Values are never read or logged — presence only.
    """
    return {p: all(_env(v) for v in vars_)
            for p, vars_ in UPLOAD_ENV.items()}


def missing_platforms(platforms):
    """Platforms (from a list) whose tokens are missing."""
    status = platform_status()
    return [p for p in platforms if not status.get(p)]


# ---------------------------------------------------------------- parsing

def parse_upload_command(text):
    """Parse "!upload <platform> <title>" text (without the "!upload").

    Returns {"platforms": [...], "title": "..."} or None when the text
    does not parse. Platform may be youtube/yt, instagram/ig,
    facebook/fb, or "all". Title is required.
    """
    text = (text or "").strip()
    if not text:
        return None
    parts = text.split(None, 1)
    key = parts[0].lower()
    if key not in PLATFORM_ALIASES:
        return None
    if len(parts) < 2 or not parts[1].strip():
        return None
    target = PLATFORM_ALIASES[key]
    platforms = (["youtube", "instagram", "facebook"] if target == "all"
                 else [target])
    return {"platforms": platforms, "title": parts[1].strip()[:100]}


def is_video_attachment(attachment):
    """True when a Discord attachment looks like a video file."""
    name = (getattr(attachment, "filename", "") or "").lower()
    ctype = (getattr(attachment, "content_type", "") or "").lower()
    if ctype.startswith("video/"):
        return True
    return name.endswith((".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"))


def is_audio_attachment(attachment):
    """True when a Discord attachment looks like an audio file."""
    name = (getattr(attachment, "filename", "") or "").lower()
    ctype = (getattr(attachment, "content_type", "") or "").lower()
    if ctype.startswith("audio/"):
        return True
    return name.endswith((".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac"))


# ---------------------------------------------------------------- YouTube

def refresh_youtube_token():
    """Exchange the stored refresh token for a fresh access token.

    Raises UploadError when the tokens are missing or Google refuses.
    """
    if not all(_env(v) for v in UPLOAD_ENV["youtube"]):
        raise UploadError(
            "YouTube not connected yet — YouTube token setup ekhono "
            "complete hoy ni. Setup hoye gele abar try koro.")
    try:
        resp = requests.post(YOUTUBE_TOKEN_URL, data={
            "grant_type": "refresh_token",
            "refresh_token": _env("YOUTUBE_REFRESH_TOKEN"),
            "client_id": _env("YOUTUBE_CLIENT_ID"),
            "client_secret": _env("YOUTUBE_CLIENT_SECRET"),
        }, timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube token refresh-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube token refresh fail korlo (HTTP "
            f"{resp.status_code}) — token-ta expire/revoke hoye thakte "
            "pare; YouTube setup abar korte hobe.")
    token = resp.json().get("access_token")
    if not token:
        raise UploadError("YouTube token refresh-e access token pelam na.")
    return token


def upload_youtube(video_bytes, title, description="", tags=None,
                   privacy="public", content_type="video/mp4"):
    """Upload a video as a YouTube Short (public). Returns a result dict.

    Uses the resumable upload protocol: create a session, then PUT the
    bytes. Raises UploadError on any failure.
    """
    if len(video_bytes) > MAX_UPLOAD_BYTES:
        raise UploadError(
            f"Video-ta beshi boro ({len(video_bytes) // 1024 // 1024} MB) "
            "— 100 MB-er niche file dao.")
    token = refresh_youtube_token()
    headers = {"Authorization": f"Bearer {token}"}
    metadata = {
        "snippet": {
            "title": title[:100],
            "description": (description or "")[:5000],
            "tags": (tags or [])[:15],
            "categoryId": "22",  # People & Blogs — fits Shorts
        },
        "status": {"privacyStatus": privacy},
    }
    try:
        resp = requests.post(
            YOUTUBE_API + "?uploadType=resumable&part=snippet,status",
            json=metadata, headers={
                **headers,
                "Content-Type": "application/json",
                "X-Upload-Content-Type": content_type,
                "X-Upload-Content-Length": str(len(video_bytes)),
            }, timeout=60)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube upload start-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube upload session banate parlam na (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    session_url = resp.headers.get("Location")
    if not session_url:
        raise UploadError("YouTube upload session URL pelam na.")
    try:
        resp = requests.put(session_url, data=video_bytes, headers={
            "Content-Type": content_type,
            "Content-Length": str(len(video_bytes)),
        }, timeout=600)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube video upload-e network error: {exc}")
    if resp.status_code not in (200, 201):
        raise UploadError(
            "YouTube upload fail korlo (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    video_id = resp.json().get("id")
    if not video_id:
        raise UploadError("YouTube upload holo kintu video id pelam na.")
    return {"platform": "youtube", "video_id": video_id,
            "url": f"https://www.youtube.com/shorts/{video_id}"}


# ---------------------------------------------------------------- Instagram

def prepare_instagram_video_url(video_bytes, filename="video.mp4"):
    """Serve the attached video from the bot's own public URL.

    Instagram's API only accepts a public video URL, so the bot serves
    the file itself (keepalive /uploads/<random>.mp4, 1-hour TTL).
    Returns the full public URL. Raises UploadError when the bot has
    no public URL (RENDER_EXTERNAL_URL missing).
    """
    base = os.environ.get("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if not base:
        raise UploadError(
            "Instagram upload-er jonno video-ta public link-e lagbe, "
            "kintu bot-er public URL set kora nei (RENDER_EXTERNAL_URL) "
            "— host-er env check koro.")
    from keepalive import register_public_file
    suffix = os.path.splitext(filename or "video.mp4")[1] or ".mp4"
    path = register_public_file(video_bytes, suffix=suffix, ttl_seconds=3600)
    return base + path


def upload_instagram(video_url, caption=""):
    """Publish a Reel: container -> wait FINISHED -> publish.

    `video_url` must be a public URL (see prepare_instagram_video_url).
    Returns {"platform": "instagram", "media_id": ..., "url": permalink}.
    Raises UploadError on any failure.
    """
    if not all(_env(v) for v in UPLOAD_ENV["instagram"]):
        raise UploadError(
            "Instagram not connected yet — Instagram token setup ekhono "
            "complete hoy ni. Setup hoye gele abar try koro.")
    ig_id = _env("INSTAGRAM_USER_ID")
    token = _env("INSTAGRAM_ACCESS_TOKEN")
    try:
        resp = requests.post(
            f"{GRAPH_API}/{ig_id}/media",
            data={"media_type": "REEL", "video_url": video_url,
                  "caption": (caption or "")[:2200],
                  "access_token": token},
            timeout=60)
    except requests.RequestException as exc:
        raise UploadError(f"Instagram container-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "Instagram media container banate parlam na (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    container_id = resp.json().get("id")
    if not container_id:
        raise UploadError("Instagram container id pelam na.")
    # Wait for the container to finish processing (up to ~60s).
    status = ""
    for _ in range(12):
        time.sleep(_IG_POLL_SLEEP_SECONDS)
        try:
            resp = requests.get(
                f"{GRAPH_API}/{container_id}",
                params={"fields": "status_code", "access_token": token},
                timeout=30)
        except requests.RequestException as exc:
            raise UploadError(f"Instagram status check-e network error: {exc}")
        if resp.status_code != 200:
            raise UploadError(
                "Instagram container status dekhte parlam na (HTTP "
                f"{resp.status_code}).")
        status = resp.json().get("status_code", "")
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise UploadError(
                f"Instagram video process korte parlo na (status {status}) "
                "— video format/length check koro.")
    if status != "FINISHED":
        raise UploadError(
            "Instagram video ekhono process hocche — ektu pore abar "
            "try koro (container id: " + str(container_id) + ").")
    try:
        resp = requests.post(
            f"{GRAPH_API}/{ig_id}/media_publish",
            data={"creation_id": container_id, "access_token": token},
            timeout=60)
    except requests.RequestException as exc:
        raise UploadError(f"Instagram publish-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "Instagram publish fail korlo (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    media_id = resp.json().get("id")
    if not media_id:
        raise UploadError("Instagram publish holo kintu media id pelam na.")
    permalink = ""
    try:
        resp = requests.get(
            f"{GRAPH_API}/{media_id}",
            params={"fields": "permalink", "access_token": token},
            timeout=30)
        if resp.status_code == 200:
            permalink = resp.json().get("permalink", "")
    except requests.RequestException:
        pass
    return {"platform": "instagram", "media_id": media_id,
            "url": permalink or f"https://www.instagram.com/reel/{media_id}/"}


# ---------------------------------------------------------------- Facebook

def upload_facebook(video_bytes, title="", description="",
                    content_type="video/mp4"):
    """Post a video to the Facebook Page. Returns a result dict.

    Raises UploadError on any failure.
    """
    if not all(_env(v) for v in UPLOAD_ENV["facebook"]):
        raise UploadError(
            "Facebook not connected yet — Facebook token setup ekhono "
            "complete hoy ni. Setup hoye gele abar try koro.")
    if len(video_bytes) > MAX_UPLOAD_BYTES:
        raise UploadError(
            f"Video-ta beshi boro ({len(video_bytes) // 1024 // 1024} MB) "
            "— 100 MB-er niche file dao.")
    page_id = _env("FACEBOOK_PAGE_ID")
    token = _env("FACEBOOK_PAGE_ACCESS_TOKEN")
    try:
        resp = requests.post(
            f"{GRAPH_VIDEO_API}/{page_id}/videos",
            data={"title": (title or "")[:255],
                  "description": (description or "")[:5000],
                  "access_token": token},
            files={"file": ("video.mp4", video_bytes, content_type)},
            timeout=600)
    except requests.RequestException as exc:
        raise UploadError(f"Facebook upload-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "Facebook upload fail korlo (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    video_id = resp.json().get("id")
    if not video_id:
        raise UploadError("Facebook upload holo kintu video id pelam na.")
    return {"platform": "facebook", "video_id": video_id,
            "url": f"https://www.facebook.com/watch/?v={video_id}"}


# ---------------------------------------------------------------- music mux (user-supplied files only)

def ffmpeg_path():
    """The ffmpeg binary (imageio-ffmpeg, pip) or None."""
    try:
        import imageio_ffmpeg
        path = imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.isfile(path):
            return path
    except Exception:
        pass
    import shutil
    return shutil.which("ffmpeg")


def mux_video_audio(video_bytes, audio_bytes):
    """Mix a USER-supplied video + audio file into one video.

    Uses ffmpeg: video stream copied, audio re-encoded to AAC, cut to
    the shorter of the two (-shortest). Returns (output_bytes, None)
    on success, or (None, reason) when it cannot be done — including
    when the output is too big to send back on Discord (>25 MB).
    The bot NEVER downloads audio from YouTube; both files must come
    from the user as attachments.
    """
    exe = ffmpeg_path()
    if not exe:
        return None, "ffmpeg pelam na — music mux ekhon kora jabe na."
    if len(video_bytes) > MAX_UPLOAD_BYTES or len(audio_bytes) > MAX_UPLOAD_BYTES:
        return None, "File-ta beshi boro — 100 MB-er niche file dao."
    tmpdir = tempfile.mkdtemp(prefix="mux_")
    v_path = os.path.join(tmpdir, "in_video.mp4")
    a_path = os.path.join(tmpdir, "in_audio")
    o_path = os.path.join(tmpdir, "out.mp4")
    try:
        with open(v_path, "wb") as f:
            f.write(video_bytes)
        with open(a_path, "wb") as f:
            f.write(audio_bytes)
        proc = subprocess.run(
            [exe, "-y", "-i", v_path, "-i", a_path,
             "-map", "0:v:0", "-map", "1:a:0",
             "-c:v", "copy", "-c:a", "aac", "-shortest", o_path],
            capture_output=True, timeout=300)
        if proc.returncode != 0 or not os.path.isfile(o_path):
            err = proc.stderr.decode(errors="ignore")[-300:]
            return None, ("Music mix korte parlam na — file format "
                          f"check koro. ({err.strip()[:120]})")
        size = os.path.getsize(o_path)
        if size > MAX_DISCORD_FILE_BYTES:
            return None, (f"Muxed video {size // 1024 // 1024} MB hoye "
                          "geche — Discord-e 25 MB-er beshi file pathano "
                          "jay na.")
        with open(o_path, "rb") as f:
            return f.read(), None
    except subprocess.TimeoutExpired:
        return None, "Music mix-e beshi somoy lagche — chhoto file dao."
    except OSError as exc:
        return None, f"Music mix korte parlam na ({exc})."
    finally:
        for p in (v_path, a_path, o_path):
            try:
                os.unlink(p)
            except OSError:
                pass
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass


# ---------------------------------------------------------------- upload dispatch

def run_uploads(platforms, video_bytes, title, description="", tags=None,
                content_type="video/mp4", caption="", filename="video.mp4"):
    """Upload to each platform in `platforms` (sequential, independent).

    Returns a list of result dicts — success:
    {"platform", "video_id"/"media_id", "url"}; failure:
    {"platform", "error"}. One platform failing never blocks the others.
    """
    results = []
    ig_url = None
    for platform in platforms:
        try:
            if platform == "youtube":
                res = upload_youtube(
                    video_bytes, title, description, tags,
                    content_type=content_type)
                if res.get("video_id"):
                    LAST_UPLOAD["youtube"] = res["video_id"]
                results.append(res)
            elif platform == "instagram":
                if ig_url is None:
                    ig_url = prepare_instagram_video_url(
                        video_bytes, filename=filename)
                results.append(upload_instagram(
                    ig_url, caption or description))
            elif platform == "facebook":
                results.append(upload_facebook(
                    video_bytes, title, description,
                    content_type=content_type))
            else:
                results.append({"platform": platform,
                                "error": "Unknown platform."})
        except UploadError as exc:
            results.append({"platform": platform, "error": str(exc)})
        except Exception as exc:
            results.append({"platform": platform,
                            "error": f"Unexpected error: {exc}"})
    return results


def format_upload_results(results):
    """One short human-readable summary of upload results."""
    lines = []
    for r in results:
        name = DISPLAY.get(r.get("platform", ""), r.get("platform", "?"))
        if r.get("url"):
            lines.append(f"✅ {name}: {r['url']}")
        else:
            lines.append(f"❌ {name}: {r.get('error', 'upload holo na')}")
    return "\n".join(lines)


# ---------------------------------------------------------------- YouTube trending

def fetch_youtube_trending_in(max_results=10):
    """Most-popular YouTube videos in India right now.

    Returns a list of {"video_id", "title", "channel", "views",
    "published_at"} — only what the API returned, never invented.
    Raises UploadError on any failure.
    """
    token = refresh_youtube_token()
    url = (f"{YOUTUBE_VIDEOS_API}?part=snippet,statistics"
           f"&chart=mostPopular&regionCode=IN&maxResults={max_results}")
    try:
        resp = requests.get(
            url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube trending dekhte network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube trending ante parlam na (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    try:
        items = resp.json().get("items", [])
        out = []
        for item in items:
            snippet = item["snippet"]
            stats = item.get("statistics", {})
            out.append({
                "video_id": item["id"],
                "title": snippet.get("title", ""),
                "channel": snippet.get("channelTitle", ""),
                "views": str(stats.get("viewCount", "0")),
                "published_at": snippet.get("publishedAt", ""),
            })
        return out
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise UploadError(f"YouTube trending-er reply bujhte parlam na ({exc}).")


def format_trending(items, top=3):
    """Human-readable trending list (rank, title, channel, views)."""
    if not items:
        return "🔥 YouTube Trending (India) ekhon: kichu pelam na."
    lines = ["🔥 YouTube Trending (India) ekhon:"]
    for i, item in enumerate(items[:top], 1):
        lines.append(f"{i}. {item.get('title', '')} — "
                     f"{item.get('channel', '')} "
                     f"({item.get('views', '0')} views)")
    return "\n".join(lines)


# ---------------------------------------------------------------- YouTube edit / thumbnail

def fetch_youtube_video_meta(video_id):
    """YouTube videos.list (snippet,status) for one video id.

    Returns the videos.list reply dict ({"items": [...]}). Raises
    UploadError on any failure. Used by the CC permission check
    (!reuse) — the license lives in items[0]["status"]["license"].
    """
    video_id = (video_id or "").strip()
    if not video_id:
        raise UploadError("Video id dao ni.")
    token = refresh_youtube_token()
    url = (f"{YOUTUBE_VIDEOS_API}?part=snippet,status&id={video_id}")
    try:
        resp = requests.get(url, headers={"Authorization": f"Bearer {token}"},
                            timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube video dekhte network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube video-ta dekhte parlam na (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    return resp.json()


def edit_youtube_video(video_id_or_last, title=None, description=None,
                       tags=None, privacy=None):
    """Edit a YouTube video's title/description/tags/privacy.

    `video_id_or_last` may be a video id, or "last"/"last-upload"/""
    to mean the most recent successful upload. videos.update REPLACES
    the whole snippet, so the current snippet is fetched first and
    only the given fields are overridden. Returns {"platform",
    "video_id", "url", "title"}. Raises UploadError on any failure.
    """
    video_id = (video_id_or_last or "").strip()
    if video_id.lower() in ("last", "last-upload", ""):
        video_id = last_youtube_upload()
    if not video_id:
        raise UploadError(
            "Last upload-er video id pelam na — age ekta video upload "
            "koro, tarpor edit koro (ba video id dao).")
    if privacy is not None and privacy not in ("public", "unlisted",
                                               "private"):
        raise UploadError(
            "Privacy public, unlisted ba private hote hobe — "
            f"'{privacy}' cholbe na.")
    token = refresh_youtube_token()
    headers = {"Authorization": f"Bearer {token}"}
    get_url = (f"{YOUTUBE_VIDEOS_API}?part=snippet,status"
               f"&id={video_id}")
    try:
        resp = requests.get(get_url, headers=headers, timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube video dekhte network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube video-ta dekhte parlam na (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    try:
        items = resp.json().get("items", [])
        if not items:
            raise UploadError(
                "YouTube-e ei video id-ta pelam na — id-ta check koro.")
        current = items[0]
        snippet = current.get("snippet", {})
        status = current.get("status", {})
    except UploadError:
        raise
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise UploadError(f"YouTube video-er reply bujhte parlam na ({exc}).")
    merged_snippet = {
        "title": title if title is not None else snippet.get("title", ""),
        "description": (description if description is not None
                        else snippet.get("description", "")),
        "tags": tags if tags is not None else snippet.get("tags", []),
    }
    if snippet.get("categoryId"):
        merged_snippet["categoryId"] = snippet["categoryId"]
    merged_status = {
        "privacyStatus": (privacy if privacy is not None
                          else status.get("privacyStatus", "public")),
    }
    body = {"id": video_id, "snippet": merged_snippet,
            "status": merged_status}
    try:
        resp = requests.put(
            f"{YOUTUBE_VIDEOS_API}?part=snippet,status",
            json=body, headers=headers, timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube edit-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube edit fail korlo (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    return {"platform": "youtube", "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": merged_snippet["title"]}


def parse_ytedit_args(args):
    """Parse "<video-id|last-upload> [title=...] [description=...]
    [tags=a,b,c] [privacy=...]".

    Values may contain spaces; a key=value pair ends where the next
    title=/description=/tags=/privacy= begins (case-insensitive key).
    Returns {"video_id", "title", "description", "tags", "privacy"}
    or None when the video id is missing/empty.
    """
    text = (args or "").strip()
    if not text:
        return None
    key_re = re.compile(r"(?i)(?:^|\s)(title|description|tags|privacy)=")
    matches = list(key_re.finditer(text))
    if matches:
        video_id = text[:matches[0].start(1)].strip()
    else:
        video_id = text.strip()
    if not video_id:
        return None
    values = {}
    for i, m in enumerate(matches):
        key = m.group(1).lower()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        values[key] = text[start:end].strip()
    tags = None
    if "tags" in values:
        tags = [t.strip() for t in values["tags"].split(",")
                if t.strip()]
    return {
        "video_id": video_id,
        "title": values.get("title"),
        "description": values.get("description"),
        "tags": tags,
        "privacy": values.get("privacy"),
    }


def set_youtube_thumbnail(video_id, image_bytes,
                          content_type="image/jpeg"):
    """Set a YouTube video's thumbnail from raw image bytes.

    Returns {"platform", "video_id", "thumbnail_url"}.
    Raises UploadError on any failure.
    """
    token = refresh_youtube_token()
    url = f"{YOUTUBE_THUMBS_API}?videoId={video_id}"
    try:
        resp = requests.post(
            url, data=image_bytes,
            headers={"Authorization": f"Bearer {token}",
                     "Content-Type": content_type},
            timeout=60)
    except requests.RequestException as exc:
        raise UploadError(f"YouTube thumbnail-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "YouTube thumbnail set korte parlam na (HTTP "
            f"{resp.status_code}) — {resp.text[:200]}")
    try:
        items = resp.json().get("items", [])
        thumb = items[0] if items else {}
        thumb_url = (thumb.get("default", {}).get("url", "")
                     or thumb.get("maxres", {}).get("url", ""))
    except (KeyError, TypeError, AttributeError, ValueError, IndexError):
        thumb_url = ""
    return {"platform": "youtube", "video_id": video_id,
            "thumbnail_url": thumb_url}


# ---------------------------------------------------------------- Instagram comments + DM

IG_PERM_COMMENTS = "instagram_manage_comments"
IG_PERM_MESSAGES = "instagram_manage_messages"


def ig_permission_missing_message(permission):
    return (f"permission missing — add {permission} to the Business app "
            "and regenerate the token")


def _graph_error_text(resp):
    """Short plain text for a failed Graph API response (no secrets)."""
    try:
        err = resp.json().get("error", {})
        msg = err.get("message", "")
        if msg:
            return f"HTTP {resp.status_code} — {msg}"[:200]
    except (ValueError, AttributeError):
        pass
    return f"HTTP {resp.status_code} — {resp.text[:200]}"


def check_ig_permission(permission, token=None):
    """True when `permission` is granted on the token.

    Raises UploadError when the token is missing, when the API call
    fails, or — loudly, never a silent False — when the permission is
    NOT granted.
    """
    token = token or _env("INSTAGRAM_ACCESS_TOKEN")
    if not token:
        raise UploadError(
            "Instagram not connected yet — Instagram token setup ekhono "
            "complete hoy ni. Setup hoye gele abar try koro.")
    try:
        resp = requests.get(
            f"{GRAPH_API}/me/permissions?access_token={token}",
            timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"Instagram permission check-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "Instagram permission check fail korlo ("
            f"{_graph_error_text(resp)}).")
    try:
        data = resp.json().get("data", [])
    except (ValueError, AttributeError):
        raise UploadError("Instagram permission-er reply bujhte parlam na.")
    for entry in data:
        if (entry.get("permission") == permission
                and entry.get("status") == "granted"):
            return True
    raise UploadError(ig_permission_missing_message(permission))


def _ig_get(url, params, what):
    """GET a Graph endpoint; raises UploadError on any failure."""
    try:
        resp = requests.get(url, params=params, timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"Instagram {what}-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            f"Instagram {what} fail korlo ({_graph_error_text(resp)}).")
    try:
        return resp.json()
    except ValueError:
        raise UploadError(f"Instagram {what}-er reply bujhte parlam na.")


def list_ig_comments(limit_media=5, limit_comments=10):
    """Recent comments on the IG account's recent media.

    Returns a list of {"media_id", "comment_id", "username", "text",
    "timestamp", "replied"}. Checks the comments permission first.
    Raises UploadError on any API failure.
    """
    check_ig_permission(IG_PERM_COMMENTS)
    token = _env("INSTAGRAM_ACCESS_TOKEN")
    ig_id = _env("INSTAGRAM_USER_ID")
    media = _ig_get(
        f"{GRAPH_API}/{ig_id}/media",
        {"fields": "id,caption,timestamp,username", "limit": limit_media,
         "access_token": token},
        "media list")
    out = []
    for item in media.get("data", []):
        media_id = item.get("id", "")
        comments = _ig_get(
            f"{GRAPH_API}/{media_id}/comments",
            {"fields": "id,text,username,timestamp",
             "limit": limit_comments, "access_token": token},
            "comments list")
        for c in comments.get("data", []):
            comment_id = c.get("id", "")
            replies = _ig_get(
                f"{GRAPH_API}/{comment_id}/replies",
                {"fields": "id,text,username", "access_token": token},
                "comment replies")
            out.append({
                "media_id": media_id,
                "comment_id": comment_id,
                "username": c.get("username", ""),
                "text": c.get("text", ""),
                "timestamp": c.get("timestamp", ""),
                "replied": bool(replies.get("data")),
            })
    return out


def reply_ig_comment(comment_id, message):
    """Reply to an IG comment. Returns {"comment_id", "reply_id"}.

    Checks the comments permission first. Raises UploadError on failure.
    """
    check_ig_permission(IG_PERM_COMMENTS)
    token = _env("INSTAGRAM_ACCESS_TOKEN")
    try:
        resp = requests.post(
            f"{GRAPH_API}/{comment_id}/replies",
            data={"message": message, "access_token": token},
            timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"Instagram reply-e network error: {exc}")
    if resp.status_code != 200:
        raise UploadError(
            "Instagram comment-e reply dite parlam na ("
            f"{_graph_error_text(resp)}).")
    return {"comment_id": comment_id,
            "reply_id": resp.json().get("id", "")}


def list_ig_conversations(limit=10):
    """Recent IG DMs (via the Page token).

    Returns a list of {"conversation_id", "psid", "name",
    "last_message", "last_from", "unread_count", "last_time"}.
    The messages permission is checked first, against the PAGE token.
    Raises UploadError on any failure.
    """
    page_token = _env("FACEBOOK_PAGE_ACCESS_TOKEN")
    page_id = _env("FACEBOOK_PAGE_ID")
    if not page_token or not page_id:
        raise UploadError(
            "Facebook not connected yet — Facebook token setup ekhono "
            "complete hoy ni. Setup hoye gele abar try koro.")
    check_ig_permission(IG_PERM_MESSAGES, token=page_token)
    convs = _ig_get(
        f"{GRAPH_API}/{page_id}/conversations",
        {"platform": "instagram",
         "fields": "id,participants,messages.limit(1)"
                   "{message,from,created_time},unread_count",
         "limit": limit, "access_token": page_token},
        "conversations list")
    out = []
    for c in convs.get("data", []):
        participants = c.get("participants", {}).get("data", [])
        other = None
        for p in participants:
            if p.get("id") != page_id:
                other = p
                break
        if other is None and participants:
            other = participants[0]
        msgs = c.get("messages", {}).get("data", [])
        last = msgs[0] if msgs else {}
        last_from = last.get("from", {})
        out.append({
            "conversation_id": c.get("id", ""),
            "psid": (other or {}).get("id", ""),
            "name": (other or {}).get("name", ""),
            "last_message": last.get("message", ""),
            "last_from": (last_from.get("name", "")
                          or last_from.get("id", "")),
            "unread_count": c.get("unread_count", 0),
            "last_time": last.get("created_time", ""),
        })
    return out


def send_ig_dm(psid, message):
    """Send an IG DM to a user (by their psid). Returns {"message_id"}.

    Raises UploadError on failure — including a plain message when the
    24-hour window has passed (the API cannot DM outside it).
    """
    page_token = _env("FACEBOOK_PAGE_ACCESS_TOKEN")
    page_id = _env("FACEBOOK_PAGE_ID")
    if not page_token or not page_id:
        raise UploadError(
            "Facebook not connected yet — Facebook token setup ekhono "
            "complete hoy ni. Setup hoye gele abar try koro.")
    try:
        resp = requests.post(
            f"{GRAPH_API}/{page_id}/messages",
            data={"recipient": json.dumps({"id": psid}),
                  "message": json.dumps({"text": message}),
                  "access_token": page_token},
            timeout=30)
    except requests.RequestException as exc:
        raise UploadError(f"Instagram DM pathate network error: {exc}")
    if resp.status_code != 200:
        try:
            err = resp.json().get("error", {})
            code = err.get("code")
            msg = str(err.get("message", ""))
        except (ValueError, AttributeError):
            code, msg = None, resp.text
        if code == 551 or "24 hour" in msg.lower():
            raise UploadError(
                "24-hour window sesh — ei user-ke IG app-e giye reply "
                "koro (API 24h-er baire DM pathate pare na).")
        raise UploadError(
            "Instagram DM pathate parlam na ("
            f"{_graph_error_text(resp)}).")
    return {"message_id": resp.json().get("message_id", "")}
