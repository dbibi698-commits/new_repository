# -*- coding: utf-8 -*-
"""
Scheduling for the Editz Agents bot: `!schedule` + voice scheduling.

The user sets a time + a task; at that time the assigned agent prepares
the result and posts it in the Discord channel, then DMs the boss (the
user who scheduled it) that it is ready.

HONEST LIMITS (never fake these):
- The bot CANNOT auto-upload videos to Instagram/Facebook/YouTube —
  uploads need the user's own login. A scheduled "upload" task means:
  prepare everything (script, caption, checklist) + post it in Discord
  + DM the boss, and say plainly the upload itself is theirs to do.
- The bot CANNOT generate video (region restriction).
- Schedules persist in schedules.json next to this file — they survive
  bot restarts and sleep/wake within a deploy, but NOT a redeploy
  (Render free filesystem is ephemeral across deploys).

Times are parsed in Asia/Calcutta (IST, the user's timezone).
"""

import asyncio
import json
import os
import re
import uuid
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
SCHEDULE_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "schedules.json")

# ---------------------------------------------------------------- time parsing

_HOUR_MIN = r"(\d{1,2})[:.](\d{2})\s*([AaPp][Mm])?"
_HOUR_ONLY = r"(\d{1,2})\s*([AaPp][Mm])?"


def _apply_ampm(hour, ampm):
    if not ampm:
        return hour
    ampm = ampm.lower()
    if ampm == "pm" and hour < 12:
        return hour + 12
    if ampm == "am" and hour == 12:
        return 0
    return hour


def _at_today_or_tomorrow(hour, minute, now):
    """Today at HH:MM if still ahead, else tomorrow (IST)."""
    cand = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if cand <= now:
        cand = cand + timedelta(days=1)
    return cand


def parse_time_spec(text, now=None):
    """Parse a leading time spec from `text`.

    Returns (run_at_utc_datetime, remaining_task_text), or (None, text)
    when no time spec is found at the start. Supported (IST):
      "in 30m" / "in 2h" / "in 1h 30m"
      "tomorrow 10:00" / "tomorrow 10am" / "kal 10ta" / "kal sokal 10"
      "today 18:30" / "aj 18:30"
      "2026-12-05 10:00" / "10:00" / "10am" (today else tomorrow)
    """
    now = now or datetime.now(IST)
    text = (text or "").strip()
    low = text.lower()

    m = re.match(r"in\s+(\d+)\s*h(?:ours?|rs?)?\s*(\d+)\s*m(?:in(?:ute)?s?)?\b\s*",
                 low)
    if m:
        return (now + timedelta(hours=int(m.group(1)),
                                minutes=int(m.group(2))),
                text[m.end():].strip(" ,-"))
    m = re.match(r"in\s+(\d+)\s*h(?:ours?|rs?)?\b\s*", low)
    if m:
        return now + timedelta(hours=int(m.group(1))), text[m.end():].strip(" ,-")
    m = re.match(r"in\s+(\d+)\s*m(?:in(?:ute)?s?)?\b\s*", low)
    if m:
        return now + timedelta(minutes=int(m.group(1))), text[m.end():].strip(" ,-")

    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})\s*", low)
    if m:
        year, mo, day, hour, minute = (int(g) for g in m.groups())
        run = datetime(year, mo, day, hour, minute, tzinfo=IST)
        return run, text[m.end():].strip(" ,-")

    m = re.match(r"(tomorrow|kal)\s+(?:sokal\s+|bikal\s+|rat\s+|morning\s+|"
                 r"evening\s+|night\s+)?" + _HOUR_MIN + r"\s*", low)
    if m:
        day = m.group(1)
        hour, minute, ampm = int(m.group(2)), int(m.group(3)), m.group(4)
        hour = _apply_ampm(hour, ampm)
        base = now + timedelta(days=1)
        run = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return run, text[m.end():].strip(" ,-")
    m = re.match(r"(tomorrow|kal)\s+(?:sokal\s+|bikal\s+|rat\s+|morning\s+|"
                 r"evening\s+|night\s+)?" + _HOUR_ONLY +
                 r"\s*(?:-?tay|-?ta)?\s*",
                 low)
    if m:
        hour, ampm = int(m.group(2)), m.group(3)
        hour = _apply_ampm(hour, ampm)
        base = now + timedelta(days=1)
        run = base.replace(hour=hour, minute=0, second=0, microsecond=0)
        return run, text[m.end():].strip(" ,-")
    m = re.match(r"(tomorrow|kal)\s*", low)
    if m:
        run = (now + timedelta(days=1)).replace(
            hour=10, minute=0, second=0, microsecond=0)
        return run, text[m.end():].strip(" ,-")

    m = re.match(r"(today|aj)\s+" + _HOUR_MIN + r"\s*", low)
    if m:
        hour, minute, ampm = int(m.group(2)), int(m.group(3)), m.group(4)
        hour = _apply_ampm(hour, ampm)
        run = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return run, text[m.end():].strip(" ,-")

    m = re.match(_HOUR_MIN + r"\s*", low)
    if m:
        hour, minute, ampm = int(m.group(1)), int(m.group(2)), m.group(3)
        hour = _apply_ampm(hour, ampm)
        return _at_today_or_tomorrow(hour, minute, now), \
            text[m.end():].strip(" ,-")
    return None, text


def is_schedule_request(text):
    """True when the user wants to schedule something (voice or text)."""
    return bool(re.search(r"\bschedule\b", (text or ""), re.IGNORECASE))


# ---------------------------------------------------------------- store (JSON file)

def load_schedules():
    """Pending + done schedules from disk (missing/corrupt -> [])."""
    try:
        with open(SCHEDULE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
    except (OSError, ValueError):
        pass
    return []


def save_schedules(items):
    """Atomic save (tmp file + rename). Returns True on success."""
    tmp = SCHEDULE_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SCHEDULE_FILE)
        return True
    except OSError:
        return False


def add_schedule(guild_id, channel_id, user_id, agent_key, task, run_at):
    """Create + persist a schedule. Returns the entry dict."""
    entry = {
        "id": uuid.uuid4().hex[:8],
        "guild_id": guild_id,
        "channel_id": channel_id,
        "user_id": user_id,
        "agent_key": agent_key,
        "task": task,
        "run_at": run_at.astimezone(timezone.utc).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "pending",
    }
    items = load_schedules()
    items.append(entry)
    save_schedules(items)
    return entry


def cancel_schedule(schedule_id, user_id=None):
    """Cancel a pending schedule. Returns True when one was cancelled."""
    items = load_schedules()
    changed = False
    for entry in items:
        if (entry.get("id") == schedule_id
                and entry.get("status") == "pending"
                and (user_id is None or entry.get("user_id") == user_id)):
            entry["status"] = "cancelled"
            changed = True
    if changed:
        save_schedules(items)
    return changed


def list_pending(guild_id=None):
    """Pending schedules (optionally for one guild), soonest first."""
    items = [e for e in load_schedules() if e.get("status") == "pending"]
    if guild_id is not None:
        items = [e for e in items if e.get("guild_id") == guild_id]
    items.sort(key=lambda e: e.get("run_at", ""))
    return items


def due_schedules(now=None):
    """Pending schedules whose time has come."""
    now = now or datetime.now(timezone.utc)
    out = []
    for entry in list_pending():
        try:
            run_at = datetime.fromisoformat(entry["run_at"])
        except (KeyError, ValueError):
            continue
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=timezone.utc)
        if run_at <= now:
            out.append(entry)
    return out


def format_run_at(entry):
    """'05 Dec, 10:00 IST' for display."""
    try:
        run = datetime.fromisoformat(entry["run_at"])
        return run.astimezone(IST).strftime("%d %b, %H:%M IST")
    except (KeyError, ValueError):
        return entry.get("run_at", "?")

# ---------------------------------------------------------------- running

_RUN_PROMPT_SUFFIX = (
    "\n\nPrepare the complete result now — structured, copy-paste ready. "
    "Never claim you uploaded anything to Instagram, Facebook or YouTube: "
    "uploads need the user's own login, so end with one short line saying "
    "what the user still needs to do themselves (e.g. upload/post it)."
)


async def run_due(bot, now=None):
    """Run every due schedule: post the result + DM the boss.

    Never raises — a failed schedule is marked done with a failure note
    posted + DM'd, so nothing silently disappears.
    """
    from gemini import generate_text
    due = due_schedules(now)
    if not due:
        return 0
    try:
        from bot import _target_channel, dm_boss, send_as_agent
        from personas import BY_KEY
    except Exception as exc:
        print(f"[schedule] imports failed: {exc}")
        return 0
    done = 0
    for entry in due:
        # Mark done FIRST so a crash/restart never double-runs it.
        items = load_schedules()
        for e in items:
            if e.get("id") == entry["id"]:
                e["status"] = "done"
        save_schedules(items)
        done += 1
        guild = bot.get_guild(entry.get("guild_id"))
        if guild is None:
            continue
        agent = BY_KEY.get(entry.get("agent_key") or "research")
        try:
            channel = guild.get_channel(entry.get("channel_id"))
            if channel is None:
                channel = await _target_channel(guild)
        except Exception:
            channel = None
        task = entry.get("task", "")
        result = ""
        error = ""
        try:
            result, _m = await asyncio.to_thread(
                generate_text,
                f"Scheduled task: {task}" + _RUN_PROMPT_SUFFIX,
                agent.system, agent_key=agent.key)
        except Exception as exc:
            error = str(exc)
            print(f"[schedule] {entry['id']} generation failed: {exc}")
        if channel is not None:
            try:
                if result:
                    await send_as_agent(channel, agent, result)
                else:
                    await send_as_agent(
                        channel, agent,
                        "⚠️ Scheduled kaj-ta banate parlam na — "
                        "ektu pore abar bolo.")
            except Exception as exc:
                print(f"[schedule] {entry['id']} post failed: {exc}")
        # DM the boss (the user who scheduled it) — short, once.
        member = None
        try:
            member = guild.get_member(entry.get("user_id"))
        except Exception:
            member = None
        summary = (task[:90] + "…") if len(task) > 90 else task
        if result:
            dm_text = (f"✅ Scheduled kaj ready — {agent.name} "
                       f"#{channel.name if channel else 'channel'}-e post "
                       f"koreche: {summary} Upload/post-ta tumi koro.")
        else:
            dm_text = (f"⚠️ Scheduled kaj-ta holo na ({summary}) — "
                       f"{error[:100] if error else 'ektu pore abar try koro.'}")
        try:
            if member is not None:
                await dm_boss(member, dm_text, fallback_channel=channel)
            elif channel is not None:
                await channel.send(f"<@{entry.get('user_id')}> {dm_text}")
        except Exception as exc:
            print(f"[schedule] {entry['id']} DM failed: {exc}")
    return done


async def scheduler_loop(bot, interval_seconds=30):
    """Background loop: check for due schedules every 30s. Never exits."""
    while True:
        await asyncio.sleep(interval_seconds)
        try:
            await run_due(bot)
        except Exception as exc:
            print(f"[schedule] loop error (kept going): {exc}")
