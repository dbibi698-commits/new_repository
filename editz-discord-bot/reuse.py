# -*- coding: utf-8 -*-
"""
Permission-checked CC re-use (Surprise B) — YouTube ONLY.

HARD RULES (kokhono bhanga jabe na):
- Standard-license YouTube video KOKHONO download kora jabe na.
- Instagram theke KICHU download kora jabe na — refuse_instagram()
  shudhu plain refusal dey, download-er kono poth-i nei.
- Raw untouched copy KOKHONO re-post kora jabe na — age edit korte
  hobe (cuts / captions / voiceover / thumbnail), tarpor upload.
- CC re-upload-e attribution line BADHYOTAMULOK (build_attribution).
- Doubt hole SKIP — permission prove na hole download NOY.
- download_cc_video() permission na thakle downloader-ke CALL-O
  kore na (test-e eta check kora hoy).

Allowed SUDHU jokhon:
  YouTube Data API videos.list -> status.license == "creativeCommon",
  BA description-e sposhto lekha thake free to re-use
  ("free to use" / "free to download" / "no copyright" /
  "free to re-upload" / "free to reuse" / "creative commons").
"""

import json
import os
import subprocess
from datetime import datetime, timezone, timedelta

FREE_REUSE_PHRASES = (
    "free to use",
    "free to download",
    "no copyright",
    "free to re-upload",
    "free to reupload",
    "free to reuse",
    "free for reuse",
    "creative commons",
    "cc by",
)

_IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_LOG_PATH = "reuse-decisions.jsonl"


def _now_ist():
    return datetime.now(_IST).strftime("%Y-%m-%d %H:%M:%S IST")


def _extract_item(api_result):
    """videos.list reply theke prothom item-ta nao (dict ba None)."""
    if not api_result:
        return None
    if isinstance(api_result, dict):
        items = api_result.get("items")
        if isinstance(items, list) and items:
            return items[0]
        # Direct item-o hote pare (tests / onno caller).
        if "snippet" in api_result or "status" in api_result:
            return api_result
        return None
    return None


def check_permission(video_id, yt_api_get_fn):
    """Ekta YouTube video re-use kora jabe kina check koro.

    yt_api_get_fn(video_id) -> videos.list-er moto dict
    ({"items": [{"status": {"license": ...}, "snippet": {...}}]})
    ba raise kore. Returns:
      {"allowed": bool, "license": str, "creator_name": str,
       "original_url": str, "reason": str}

    Kokhono raise kore na — doubt / error hole allowed=False.
    """
    video_id = (video_id or "").strip()
    url = (f"https://www.youtube.com/watch?v={video_id}"
           if video_id else "")
    base = {"allowed": False, "license": "", "creator_name": "",
            "original_url": url, "reason": ""}
    if not video_id:
        base["reason"] = "video id dao ni — skip"
        return base
    if yt_api_get_fn is None:
        base["reason"] = "YouTube API check dao ni — skip"
        return base
    try:
        result = yt_api_get_fn(video_id)
    except Exception as exc:
        base["reason"] = (f"license check korte parlam na ({exc}) "
                          "— doubt hole skip")
        return base
    item = _extract_item(result)
    if not item:
        base["reason"] = "YouTube-e ei video-ta pelam na — skip"
        return base
    snippet = item.get("snippet") or {}
    status = item.get("status") or {}
    license_ = str(status.get("license") or "").strip()
    creator = str(snippet.get("channelTitle") or "").strip()
    description = str(snippet.get("description") or "")
    base["license"] = license_ or "unknown"
    base["creator_name"] = creator
    desc_low = description.lower()
    phrase = next((p for p in FREE_REUSE_PHRASES if p in desc_low), "")
    if license_ == "creativeCommon":
        base["allowed"] = True
        base["reason"] = "Creative Commons license — re-use allowed"
        return base
    if phrase:
        base["allowed"] = True
        base["reason"] = (f"description-e sposhto lekha: '{phrase}' "
                          "— re-use allowed")
        return base
    if license_ == "youtube":
        base["reason"] = "standard license — skip"
        return base
    base["reason"] = ("license clear na — doubt hole skip "
                      f"(license: {base['license']})")
    return base


def _default_downloader(video_id):
    """yt-dlp diye download (mp4, max 1080p). Returns bytes.

    yt-dlp na thakle RuntimeError. Eta SUDHU allowed video-r jonnoi
    call hoy (download_cc_video gate kore).
    """
    url = f"https://www.youtube.com/watch?v={video_id}"
    proc = subprocess.run(
        ["yt-dlp", "-f", "mp4[height<=1080]/best[height<=1080]",
         "--no-playlist", "-o", "-", url],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600)
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode(errors="ignore")[-200:].strip()
        raise RuntimeError(f"yt-dlp download fail korlo. {err}")
    return proc.stdout


def download_cc_video(video_id, permission, downloader_fn=None):
    """Permission-checked CC video download.

    Returns (bytes|None, reason). Permission allowed na hole
    downloader-ke CALL-O kora hoy na — (None, reason) return kore.
    Default downloader yt-dlp (mp4, max 1080p). Kokhono raise kore na.
    """
    permission = permission or {}
    if not permission.get("allowed"):
        reason = permission.get("reason") or "permission nei — skip"
        return None, f"download korbo na: {reason}"
    fn = downloader_fn or _default_downloader
    try:
        data = fn(video_id)
    except Exception as exc:
        return None, f"download fail korlo ({exc})"
    if not data:
        return None, "download khali file dilo — skip"
    return data, "download hoyeche (CC, permission-checked)"


def refuse_instagram():
    """Instagram theke download — SORRY, kokhono na.

    Plain refusal, kono download-er poth nei.
    """
    return ("Instagram theke video download kora jabe na — Instagram-er "
            "content re-use/download bot kore na. Instagram-er jonno "
            "shudhu nijer banano original video upload kora jay.")


def build_attribution(permission):
    """Mandatory credit line for a CC re-upload.

    Creator name + original URL — duto-i thakte hobe. Permission-e
    creator/url na thakle placeholder diye LOUDLY janano hoy, kintu
    line-ta khali rakha hoy na.
    """
    permission = permission or {}
    creator = (permission.get("creator_name") or "").strip() or "unknown creator"
    url = (permission.get("original_url") or "").strip() or "original URL not available"
    return (f"🎬 Credit: {creator}\n"
            f"🔗 Original video: {url}\n"
            "Licensed under Creative Commons — re-used with attribution.")


def log_decision(video_id, decision, log_path=DEFAULT_LOG_PATH):
    """Ekta re-use decision JSONL-e append koro.

    decision: {"allowed": bool, "license": str, "downloaded": bool,
    "why": str} — missing field-er default boshano hoy.
    Kokhono raise kore na; success hole True.
    """
    try:
        decision = decision or {}
        entry = {
            "time_ist": _now_ist(),
            "video_id": (video_id or "").strip(),
            "license": str(decision.get("license") or ""),
            "downloaded": bool(decision.get("downloaded", False)),
            "why": str(decision.get("why")
                       or decision.get("reason") or ""),
        }
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False
