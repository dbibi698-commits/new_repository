# -*- coding: utf-8 -*-
"""
Auto-post (Surprise B) — daily auto-post of BOT-CREATED videos only.

RULES (kokhono bhanga jabe na):
- Auto-post hoy SUDHU bot-er nijer banano ORIGINAL video, ba
  permission-checked + EDIT kora CC video (reuse.py) — third-party raw
  content kokhono auto-post hobe na.
- Daily cap: AUTOPOST_DAILY_CAP = 5. Cap sesh hole ar post hobe na.
- Default OFF. `!autopost on` na korle kichu post hobe na.
- self_check() fail-closed: Gemini error / unparseable reply / khali
  title / risky word thakle post hobe NA.
- Notun din-e count auto-reset hoy. Kichu-i kokhono raise kore na —
  file corrupt holeo fresh state niye cholbe.

State file (autopost.json):
  {"enabled": false, "posted_today": 0, "date": "2026-12-04"}
"""

import json
import os
import re
from datetime import datetime, timezone, timedelta

AUTOPOST_DAILY_CAP = 5
DEFAULT_STATE_PATH = "autopost.json"

# Risky words — egulo title/description/caption-e thakle post korbo na.
# (Fail-closed: doubt hole skip.)
RISKY_WORDS = (
    "copyright", "stolen", "leaked", "piracy", "pirated", "torrent",
    "hack", "crack", "free movie download", "download free movie",
    "full movie", "camrip", "webrip download", "stolen video",
    "someone else", "re-uploaded", "reuploaded",
)

_IST = timezone(timedelta(hours=5, minutes=30))


def today_ist():
    """Aajker date IST-e, 'YYYY-MM-DD'."""
    return datetime.now(_IST).strftime("%Y-%m-%d")


def default_state():
    """Fresh state — default OFF."""
    return {"enabled": False, "posted_today": 0, "date": today_ist()}


def load_state(path=DEFAULT_STATE_PATH):
    """State file poro; na thakle / corrupt hole fresh state dao.

    Notun din hole posted_today auto-reset hoy. Kokhono raise kore na.
    """
    try:
        if not path or not os.path.isfile(path):
            return default_state()
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        if not isinstance(state, dict):
            return default_state()
        state = {
            "enabled": bool(state.get("enabled", False)),
            "posted_today": int(state.get("posted_today", 0) or 0),
            "date": str(state.get("date", "") or ""),
        }
    except Exception:
        return default_state()
    today = today_ist()
    if state["date"] != today:
        # Notun din — count reset, enabled thakbe jemon chilo.
        state["date"] = today
        state["posted_today"] = 0
        try:
            save_state(state, path)
        except Exception:
            pass
    return state


def save_state(state, path=DEFAULT_STATE_PATH):
    """State file-e likho. Kokhono raise kore na (False return kore)."""
    try:
        if not path:
            return False
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def can_autopost(state, today=None):
    """(bool, reason) — ekhon auto-post kora jabe kina.

    `state` dict ba None (None hole fresh state). `today` override
    kora jay test-er jonno; na dile aajker IST date.
    """
    try:
        state = state or default_state()
        today = today or today_ist()
        if not state.get("enabled"):
            return False, "autopost OFF ache — `!autopost on` likho"
        posted = int(state.get("posted_today", 0) or 0)
        if state.get("date") and state.get("date") != today:
            # Notun din — count reset dhore nao.
            posted = 0
        if posted >= AUTOPOST_DAILY_CAP:
            return False, (f"daily cap sesh ({AUTOPOST_DAILY_CAP}/"
                           f"{AUTOPOST_DAILY_CAP}) — kal abar hobe")
        return True, (f"post kora jabe ({posted}/{AUTOPOST_DAILY_CAP} "
                      "aajke hoyeche)")
    except Exception as exc:
        return False, f"state check korte parlam na ({exc}) — post korbo na"


def self_check(title, description, caption, generate_fn):
    """Post-er age safety self-check (fail-closed).

    generate_fn(prompt) -> (text, model) — gemini.generate_text-er moto.
    Gemini-ke bola hoy JSON-e {"safe": true/false, "reasons": [...]}
    dite. Returns (passed: bool, reasons: [str]).

    FAIL-CLOSED: Gemini error / unparseable / khali title / safe=false /
    risky word — sob khetrei (False, reasons). Doubt hole post NOY.
    """
    reasons = []
    title = (title or "").strip()
    description = (description or "").strip()
    caption = (caption or "").strip()
    if not title:
        return False, ["title khali — post korbo na"]
    haystack = f"{title}\n{description}\n{caption}".lower()
    for word in RISKY_WORDS:
        if word in haystack:
            reasons.append(f"risky word ache: '{word}'")
    if reasons:
        return False, reasons
    if generate_fn is None:
        return False, ["self-check-er jonno Gemini generate_fn dao ni"]
    prompt = (
        "Tumi ekta content safety checker. Nicher video-ta auto-post "
        "korar age check koro: eta ki original / permission-checked "
        "content? Title/description/caption-e ki copyrighted, stolen, "
        "leaked, ba onner content-er kono sign ache? "
        "Return ONLY this JSON, no other text: "
        '{"safe": true/false, "reasons": ["..."]}\n\n'
        f"Title: {title}\nDescription: {description}\nCaption: {caption}"
    )
    try:
        text, _model = generate_fn(prompt)
    except Exception as exc:
        return False, [f"Gemini self-check fail korlo ({exc}) — post korbo na"]
    if not text or not str(text).strip():
        return False, ["Gemini self-check khali reply dilo — post korbo na"]
    cleaned = str(text).strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except (ValueError, TypeError):
        return False, ["Gemini self-check-er reply bujhte parlam na — post korbo na"]
    if not isinstance(data, dict) or "safe" not in data:
        return False, ["Gemini self-check thik JSON dilo na — post korbo na"]
    if not data.get("safe"):
        got = data.get("reasons") or ["Gemini unsafe bollo"]
        return False, [str(r) for r in got if str(r).strip()] or [
            "Gemini unsafe bollo"]
    return True, [str(r) for r in (data.get("reasons") or []) if str(r).strip()]


def log_post(state, path=DEFAULT_STATE_PATH):
    """Ekta successful auto-post log koro (count +1). State return kore.

    Kokhono raise kore na.
    """
    try:
        state = dict(state or default_state())
        today = today_ist()
        if state.get("date") != today:
            state["date"] = today
            state["posted_today"] = 0
        state["posted_today"] = int(state.get("posted_today", 0) or 0) + 1
        save_state(state, path)
        return state
    except Exception:
        return state or default_state()


def enable_autopost(path=DEFAULT_STATE_PATH):
    """Auto-post ON koro. Updated state return kore."""
    state = load_state(path)
    state["enabled"] = True
    if state.get("date") != today_ist():
        state["date"] = today_ist()
        state["posted_today"] = 0
    save_state(state, path)
    return state


def disable_autopost(path=DEFAULT_STATE_PATH):
    """Auto-post OFF koro — eta-i KILL-SWITCH. Updated state return kore."""
    state = load_state(path)
    state["enabled"] = False
    save_state(state, path)
    return state


def format_status(state, today=None):
    """Human-readable status line (Banglish, bot-er reply-er jonno)."""
    ok, reason = can_autopost(state, today=today)
    state = state or default_state()
    posted = int(state.get("posted_today", 0) or 0)
    status = "ON ✅" if state.get("enabled") else "OFF ⛔"
    return (f"🤖 **Auto-post:** {status}\n"
            f"Aajke post hoyeche: {posted}/{AUTOPOST_DAILY_CAP}\n"
            f"{reason}")
