# -*- coding: utf-8 -*-
"""
Surprise Brain (Part A) — trendradar: morning radar, viral score,
competitor watch, weekly plan.

NEVER invent: radar sudhu je item-gulo dewa holo segulo-i dekhay,
number sudhu item-e thakle tobei dekhay. Score-er formula fixed ar
public — kono hidden magic na.
"""

import json
from datetime import date, datetime, timedelta


def _next_monday(ref=None):
    """Oi week-er Monday (week-start) — !calendar cache key-er jonno.

    ref: date/datetime/None (None = aaj). Monday hole sei din-i ferot.
    """
    if ref is None:
        ref = date.today()
    if isinstance(ref, datetime):
        ref = ref.date()
    return ref - timedelta(days=ref.weekday())


def _views_text(item):
    """Views thakle tobei dekhay — na thakle kichu na (invent na)."""
    views = item.get("views")
    if views is None or str(views).strip() == "":
        return ""
    return f" ({views} views)"


def morning_radar(trending_items, web_items, niche):
    """Sokaler radar post (top 5) — sudhu dewa item diye.

    trending_items: [{"title", "channel", "views"}] (YouTube Trending)
    web_items: [{"title", "url", "snippet"}] (webbrain.web_search)
    niche: user-er niche (jemon "fitness").
    Khali hole plainly bole kichu pelam na — fake trend na.
    """
    niche = (niche or "").strip() or "tomar niche"
    lines = [f"🔥 **Morning Radar — {niche}**"]
    picked = []
    for item in (trending_items or [])[:5]:
        if isinstance(item, dict) and item.get("title"):
            picked.append(("📺 YouTube Trending", item))
    for item in (web_items or []):
        if len(picked) >= 5:
            break
        if isinstance(item, dict) and item.get("title"):
            picked.append(("🌐 Web", item))
    if not picked:
        lines.append("Aj kono trend pelam na — YouTube Trending ba web "
                     "theke kichu elo na. Ektu pore abar try koro.")
        return "\n".join(lines)
    for i, (source, item) in enumerate(picked[:5], 1):
        title = item.get("title", "")
        if source.startswith("📺"):
            channel = item.get("channel", "")
            extra = f" — {channel}" if channel else ""
            lines.append(f"{i}. {title}{extra}{_views_text(item)} "
                         f"[{source}]")
        else:
            url = item.get("url", "")
            extra = f" — {url}" if url else ""
            lines.append(f"{i}. {title}{extra} [{source}]")
    lines.append("Idea lagle naam dhore dako — Research Agent! 🔍")
    return "\n".join(lines)


def viral_score(idea_text, trend_fit, hook_strength, novelty):
    """Viral score 0-100 + 3-ta reason.

    Formula (fixed): round((0.40*trend_fit + 0.35*hook_strength
    + 0.25*novelty) * 10). Input 0-10, range-er baire hole clamp.
    Returns (score, [reason1, reason2, reason3]).
    """
    def _clamp(value):
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = 5
        return max(0.0, min(10.0, value))

    trend_fit = _clamp(trend_fit)
    hook_strength = _clamp(hook_strength)
    novelty = _clamp(novelty)
    score = round((0.40 * trend_fit + 0.35 * hook_strength
                   + 0.25 * novelty) * 10)
    idea = (idea_text or "").strip()[:80] or "ei idea-ta"

    def _verdict(label, value):
        if value >= 8:
            return f"{label} khub strong ({value:.0f}/10) — eta-i main jor."
        if value >= 5:
            return (f"{label} motamuti ({value:.0f}/10) — ektu polish "
                    "korle bhalo hobe.")
        return (f"{label} weak ({value:.0f}/10) — ekhane-i sobcheye "
                "beshi kaj lagbe.")

    reasons = [
        _verdict("Trend fit", trend_fit),
        _verdict("Hook", hook_strength),
        _verdict("Novelty", novelty),
    ]
    return score, reasons


def check_competitors(channel_ids, api_get_fn, memory):
    """Competitor channel-er latest video baseline-er 2x-er beshi
    views pele alert dao.

    channel_ids: list of channel id (ba naam).
    api_get_fn(channel_id) -> {"video_id", "title", "views"} ba None
      (fail korle raise korte pare — tokhon warning alert hoy, chup na).
    memory: Memory instance — baseline ekhane thake
      (key: f"competitor_baseline_{channel_id}").
    Prothombar dekha hole baseline set hoy, alert NA — age kono
    baseline chilo na, tai "2x" bolar kichu nei.
    Returns [alert string, ...] (khali = sob thik).
    """
    alerts = []
    for channel_id in (channel_ids or []):
        channel_id = str(channel_id).strip()
        if not channel_id:
            continue
        try:
            latest = api_get_fn(channel_id)
        except Exception as exc:
            alerts.append(f"⚠️ {channel_id}: latest video check korte "
                          f"parlam na ({exc}) — pore abar dekhbo.")
            continue
        if not latest or not isinstance(latest, dict):
            alerts.append(f"⚠️ {channel_id}: latest video pelam na — "
                          "channel id-ta check koro.")
            continue
        try:
            views = int(latest.get("views") or 0)
        except (TypeError, ValueError):
            views = 0
        key = f"competitor_baseline_{channel_id}"
        baseline = memory.get_pref(key)
        record = {"video_id": latest.get("video_id", ""),
                  "title": latest.get("title", ""),
                  "views": views}
        if not baseline or not isinstance(baseline, dict):
            memory.set_pref(key, record)
            continue  # prothom dekha — baseline set, alert na
        try:
            base_views = int(baseline.get("views") or 0)
        except (TypeError, ValueError):
            base_views = 0
        if base_views > 0 and views > 2 * base_views:
            alerts.append(
                f"🚨 **{channel_id}** viral jacche! "
                f"'{latest.get('title', '')}' — {views} views, "
                f"baseline {base_views}-er 2x-er beshi! Dekho ki "
                "baniyeche.")
            memory.set_pref(key, record)
        elif latest.get("video_id") and \
                latest.get("video_id") != baseline.get("video_id"):
            # Notun video, kintu 2x na — baseline update kore rakho.
            memory.set_pref(key, record)
    return alerts


def plan_week(niche, generate_fn):
    """7 din-er content plan. Returns (plan, reason).

    generate_fn(niche) -> 7-ta row-er list:
      [{"day", "topic", "format", "hook"}] (ba oi list-er JSON string).
    7-ta complete row na hole ([], reason) — half plan dekhano hoy na.
    """
    niche = (niche or "").strip()
    if not niche:
        return [], "Niche dao — kon niche-er week plan chai bolo."
    try:
        rows = generate_fn(niche)
    except Exception as exc:
        return [], f"Week plan banate parlam na ({exc})."
    if isinstance(rows, str):
        try:
            rows = json.loads(rows)
        except ValueError:
            return [], ("Week plan-er reply bujhte parlam na — JSON list "
                       "pelam na.")
    if not isinstance(rows, list) or len(rows) != 7:
        got = len(rows) if isinstance(rows, list) else "list-i na"
        return [], (f"Week plan 7 din-er holo na ({got} pelam) — "
                    "abar try koro.")
    plan = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            return [], f"Week plan-er {i} no. row-ta thik na — abar try koro."
        day = str(row.get("day") or "").strip()
        topic = str(row.get("topic") or "").strip()
        fmt = str(row.get("format") or "").strip()
        hook = str(row.get("hook") or "").strip()
        if not (day and topic and fmt and hook):
            return [], (f"Week plan-er {i} no. row incomplete "
                        "(day/topic/format/hook — ekta khali) — abar try koro.")
        plan.append({"day": day, "topic": topic, "format": fmt,
                     "hook": hook})
    return plan, None


def format_week_plan(plan, niche):
    """7-day plan -> Discord post text."""
    niche = (niche or "").strip() or "tomar niche"
    lines = [f"📅 **Week Plan — {niche}**"]
    for row in plan:
        lines.append(f"• **{row['day']}** — {row['topic']} "
                     f"({row['format']}) — hook: {row['hook']}")
    return "\n".join(lines)
