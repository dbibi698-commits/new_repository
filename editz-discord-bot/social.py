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
                results.append(upload_youtube(
                    video_bytes, title, description, tags,
                    content_type=content_type))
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
