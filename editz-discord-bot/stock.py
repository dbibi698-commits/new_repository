# -*- coding: utf-8 -*-
"""
Stock video search (Surprise B) — Pexels + Pixabay.

RULES:
- Key na thakle plainly bolo "not configured" — kokhono fake URL
  banano hobe na, kokhono raise kora hobe na.
- Shudhu REAL provider response shape theke URL neoa hoy.
  Pexels: videos[].video_files[] (link/height) + duration + user.name
  Pixabay: hits[].videos.{large,medium,small,tiny}.url + duration + user
- File pick: ≤1080p-er modhye sobcheye boro (1080p prefer, tarpor 720p...).
- download_stock() downloader_fn inject kora jay; default requests.get.
  Kokhono raise kore na.
"""

import os

import requests

PEXELS_SEARCH_URL = "https://api.pexels.com/videos/search"
PIXABAY_SEARCH_URL = "https://pixabay.com/api/videos/"
MAX_HEIGHT = 1080


def _env(name):
    return os.environ.get(name, "").strip()


def _pick_file_picos(files):
    """Pexels video_files list theke ≤1080p-er best file-ta nao.

    Returns (url, height) ba (None, None).
    """
    best = None
    for f in files or []:
        if not isinstance(f, dict):
            continue
        link = str(f.get("link") or "").strip()
        if not link:
            continue
        try:
            height = int(f.get("height") or 0)
        except (TypeError, ValueError):
            height = 0
        if height and height > MAX_HEIGHT:
            continue
        if best is None or height > best[1]:
            best = (link, height)
    return best or (None, None)


def _pick_file_pixabay(videos):
    """Pixabay videos dict theke ≤1080p-er best size-ta nao.

    videos: {"large": {"url","height"}, "medium": {...}, ...}
    Returns (url, height) ba (None, None).
    """
    best = None
    for _size, f in (videos or {}).items():
        if not isinstance(f, dict):
            continue
        link = str(f.get("url") or "").strip()
        if not link:
            continue
        try:
            height = int(f.get("height") or 0)
        except (TypeError, ValueError):
            height = 0
        if height and height > MAX_HEIGHT:
            continue
        if best is None or height > best[1]:
            best = (link, height)
    return best or (None, None)


def search_pexels(query, api_get_fn=None, api_key=None):
    """Pexels video search. Returns ([{url, duration, photographer}], reason).

    api_get_fn(url, headers) -> dict (injected, test-er jonno).
    Key na thakle ([], "not configured — set PEXELS_API_KEY/PIXABAY_API_KEY").
    Kokhono raise kore na.
    """
    query = (query or "").strip()
    key = (api_key or "").strip() or _env("PEXELS_API_KEY")
    if not key:
        return [], "not configured — set PEXELS_API_KEY/PIXABAY_API_KEY"
    if not query:
        return [], "search query dao"
    try:
        if api_get_fn is not None:
            data = api_get_fn(
                f"{PEXELS_SEARCH_URL}?query={query}&per_page=10",
                {"Authorization": key})
        else:
            resp = requests.get(
                PEXELS_SEARCH_URL,
                params={"query": query, "per_page": 10},
                headers={"Authorization": key}, timeout=30)
            if resp.status_code != 200:
                return [], f"Pexels search fail korlo (HTTP {resp.status_code})"
            data = resp.json()
        out = []
        for video in (data or {}).get("videos", []) or []:
            if not isinstance(video, dict):
                continue
            url, _h = _pick_file_picos(video.get("video_files"))
            if not url:
                continue
            user = video.get("user") or {}
            try:
                duration = float(video.get("duration") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            out.append({
                "url": url,
                "duration": duration,
                "photographer": str(user.get("name") or ""),
            })
        if not out:
            return [], "Pexels-e ei query-r kono usable video pelam na"
        return out, ""
    except Exception as exc:
        return [], f"Pexels search-e error ({exc})"


def search_pixabay(query, api_get_fn=None, api_key=None):
    """Pixabay video search. Returns ([{url, duration, photographer}], reason).

    api_get_fn(url, params) -> dict (injected, test-er jonno).
    Key na thakle ([], "not configured — set PEXELS_API_KEY/PIXABAY_API_KEY").
    Kokhono raise kore na.
    """
    query = (query or "").strip()
    key = (api_key or "").strip() or _env("PIXABAY_API_KEY")
    if not key:
        return [], "not configured — set PEXELS_API_KEY/PIXABAY_API_KEY"
    if not query:
        return [], "search query dao"
    try:
        if api_get_fn is not None:
            data = api_get_fn(
                PIXABAY_SEARCH_URL,
                {"key": key, "q": query, "per_page": 10})
        else:
            resp = requests.get(
                PIXABAY_SEARCH_URL,
                params={"key": key, "q": query, "per_page": 10},
                timeout=30)
            if resp.status_code != 200:
                return [], f"Pixabay search fail korlo (HTTP {resp.status_code})"
            data = resp.json()
        out = []
        for hit in (data or {}).get("hits", []) or []:
            if not isinstance(hit, dict):
                continue
            url, _h = _pick_file_pixabay(hit.get("videos"))
            if not url:
                continue
            try:
                duration = float(hit.get("duration") or 0)
            except (TypeError, ValueError):
                duration = 0.0
            out.append({
                "url": url,
                "duration": duration,
                "photographer": str(hit.get("user") or ""),
            })
        if not out:
            return [], "Pixabay-e ei query-r kono usable video pelam na"
        return out, ""
    except Exception as exc:
        return [], f"Pixabay search-e error ({exc})"


def search_stock(query, api_get_fn=None):
    """Duto provider-ei search koro, result jora dao.

    Returns ([results], reason) — ekta provider fail korleo onnota
    cholbe; dutoi not configured hole not-configured reason.
    Kokhono raise kore na.
    """
    pex, pex_reason = search_pexels(query, api_get_fn=api_get_fn)
    pix, pix_reason = search_pixabay(query, api_get_fn=api_get_fn)
    results = list(pex) + list(pix)
    if results:
        return results, ""
    if "not configured" in pex_reason and "not configured" in pix_reason:
        return [], "not configured — set PEXELS_API_KEY/PIXABAY_API_KEY"
    return [], pex_reason or pix_reason or "kono stock video pelam na"


def _default_downloader(url):
    resp = requests.get(url, timeout=300)
    if resp.status_code != 200:
        raise RuntimeError(f"stock download fail korlo (HTTP {resp.status_code})")
    return resp.content


def download_stock(url, downloader_fn=None):
    """Stock video URL theke bytes nao. Returns (bytes|None, reason).

    Kokhono raise kore na.
    """
    url = (url or "").strip()
    if not url:
        return None, "download-er URL dao ni"
    fn = downloader_fn or _default_downloader
    try:
        data = fn(url)
    except Exception as exc:
        return None, f"stock download fail korlo ({exc})"
    if not data:
        return None, "stock download khali file dilo"
    return data, "download hoyeche"
