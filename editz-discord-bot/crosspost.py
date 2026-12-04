# -*- coding: utf-8 -*-
"""
Cross-post tuning (Surprise B) — ekta video-r package-ke prottek
platform-er moto kore sajano.

- tune_package(title, description, hashtags, generate_fn)
  -> (packages, missing):
    packages: {"instagram": {...}, "youtube": {...}, "facebook": {...}}
    prottek-ta {"title", "description", "hashtags"}.
    missing: [platform names jader package banano jayni].
- Gemini fail korle LOCAL-RULES fallback (kokhono khali return na).
- Khali title hole tin platform-i missing.
- Platform-er style:
    IG: short caption + hashtags (2200 char cap).
    YT: full description + tags (5000 char cap).
    FB: conversational post (khub formal na).

generate_fn(prompt) -> (text, model) — gemini.generate_text-er moto.
Kokhono raise kore na.
"""

import json
import re

PLATFORMS = ("instagram", "youtube", "facebook")

IG_CAPTION_MAX = 2200
YT_DESC_MAX = 5000
FB_DESC_MAX = 5000


def _split_hashtags(hashtags):
    """Hashtag input (list ba string) -> ['#tag', ...] (clean)."""
    if not hashtags:
        return []
    if isinstance(hashtags, str):
        raw = re.split(r"[,\s]+", hashtags)
    else:
        raw = []
        for item in hashtags:
            raw.extend(re.split(r"[,\s]+", str(item)))
    out = []
    for tag in raw:
        tag = tag.strip().lstrip("#")
        if tag and re.fullmatch(r"[\w\u0980-\u09FF]+", tag):
            out.append("#" + tag)
    # Duplicate soriye order rakho.
    seen = set()
    clean = []
    for tag in out:
        if tag.lower() not in seen:
            seen.add(tag.lower())
            clean.append(tag)
    return clean


def _local_package(title, description, hashtags):
    """Gemini chara local rules-e 3 platform-er package banao."""
    tags = _split_hashtags(hashtags)
    tag_text = " ".join(tags)
    desc = (description or "").strip()
    ig_caption = title.strip()
    if desc:
        ig_caption += "\n\n" + desc
    if tag_text:
        ig_caption += "\n\n" + tag_text
    ig_caption = ig_caption[:IG_CAPTION_MAX]
    yt_desc = title.strip()
    if desc:
        yt_desc += "\n\n" + desc
    if tag_text:
        yt_desc += "\n\n" + tag_text
    yt_desc = yt_desc[:YT_DESC_MAX]
    fb_text = title.strip()
    if desc:
        fb_text += "\n\n" + desc
    fb_text += ("\n\nKemon laglo? Comment-e janio 👇"
                + (f"\n\n{tag_text}" if tag_text else ""))
    fb_text = fb_text[:FB_DESC_MAX]
    return {
        "instagram": {"title": title.strip()[:100],
                      "description": ig_caption,
                      "hashtags": tags},
        "youtube": {"title": title.strip()[:100],
                    "description": yt_desc,
                    "hashtags": tags},
        "facebook": {"title": title.strip()[:100],
                     "description": fb_text,
                     "hashtags": tags},
    }


def _parse_gemini_package(text):
    """Gemini reply theke per-platform package parse koro.

    Expected JSON: {"instagram": {"title","description","hashtags"},
    "youtube": {...}, "facebook": {...}}. hashtags string ba list hote
    pare. Returns dict (partial-o hote pare) ba None.
    """
    if not text:
        return None
    cleaned = str(text).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    out = {}
    for platform in PLATFORMS:
        entry = data.get(platform)
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or "").strip()
        desc = str(entry.get("description") or "").strip()
        if not title and not desc:
            continue
        out[platform] = {
            "title": title[:100],
            "description": desc,
            "hashtags": _split_hashtags(entry.get("hashtags")),
        }
    return out or None


def tune_package(title, description, hashtags, generate_fn):
    """Ekta video-r package-ke 3 platform-er jonno tune koro.

    Returns (packages, missing). Khali title hole ({}, all 3 missing).
    Gemini fail/unparseable hole local-rules fallback — tokhon missing
    khali (3-ta platform-i local rules-e banano hoy).
    Kokhono raise kore na.
    """
    title = (title or "").strip()
    description = (description or "").strip()
    if not title:
        return {}, list(PLATFORMS)
    local = _local_package(title, description, hashtags)
    if generate_fn is None:
        return local, []
    prompt = (
        "Tumi ekta social media tuner. Nicher video-r jonno 3 platform-er "
        "package banao — Instagram (short caption + hashtags), YouTube "
        "(full description + tags), Facebook (conversational post).\n"
        "Return ONLY this JSON, no other text:\n"
        '{"instagram": {"title": "...", "description": "...", '
        '"hashtags": ["#a", "#b"]}, "youtube": {...}, "facebook": {...}}\n\n'
        f"Title: {title}\nDescription: {description}\n"
        f"Hashtags: {', '.join(_split_hashtags(hashtags))}"
    )
    try:
        text, _model = generate_fn(prompt)
    except Exception:
        return local, []
    parsed = _parse_gemini_package(text)
    if not parsed:
        return local, []
    packages = {}
    missing = []
    for platform in PLATFORMS:
        if platform in parsed:
            entry = parsed[platform]
            # Khali entry hole local rules diye bharo.
            if not entry.get("title") and not entry.get("description"):
                packages[platform] = local[platform]
            else:
                if not entry.get("title"):
                    entry["title"] = local[platform]["title"]
                if not entry.get("description"):
                    entry["description"] = local[platform]["description"]
                if not entry.get("hashtags"):
                    entry["hashtags"] = local[platform]["hashtags"]
                packages[platform] = entry
        else:
            packages[platform] = local[platform]
    return packages, missing
