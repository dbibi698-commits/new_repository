# -*- coding: utf-8 -*-
"""
Surprise Brain (Part A) — integration: work-question helpers + bot.py
paste blocks.

LIVE HELPERS (ei file theke import kora jay — discord lage na):
  is_work_question(transcript) -> bool
  handle_work_question(transcript, agent_key) -> Bangla reply
  reply_system_for(transcript, agent_system) -> system prompt

BOT_PY_PASTE: bot.py-te paste korar exact block-gulo, prottek-ta
"# --- SURPRISE-A: <name> ---" diye mark kora. Paste block-gulo
STRING hisebe ache — ei file import korle bot.py change hoy na.

KAJER PROSHNO (work question) mane: user jante chaiche agent-ta ki
kaj koreche — jemon Roman-Banglish-e "tumi ki kaj korecho?". Er
uttor BANGLA-e dite hoy, English-e na — user Banglish-e jiggesh
koreche, tai uttor-tao Bangla. Uttor sudhu WORKLOG-er log kora kaj
theke ase — log-e ja nei ta invent kora hoy na.

KNOWN GAP — VERIFY KORO, GUESS KORO NA:
  Voice-e "Aigent" (bot-er naam) diye dakle _answer_as_bot() chole,
  _respond_to_turn() na. Tai "Aigent, tumi ki kaj korecho?" proshno-ta
  voice-hook block-e dhukbe na. Integration-er somoy _process_turn-er
  routing check kore dekho — ei file seita guess kore na.

Env vars (paste block-e use hoy):
  COMPETITOR_CHANNEL_IDS — comma-separated channel id (jemon
    "UCxxxx,UCyyyy"); na thakle !competitors bole dibe.
  NICHE — optional (jemon "fitness"); na thakle !radar/!calendar
    niche chaibe.
"""

import re

# ---------------------------------------------------------------- work questions

# Roman-Banglish + English work-question pattern. "tumi ki kaj
# korecho?" — ei rokom proshno dhorte hobe; "kaj" shobdo-ta sudhu
# thaklei hobe na (jemon "kaj-ta kemon" proshno na).
_WORK_PATTERNS = [
    re.compile(r"ki\s+kaj\b", re.I),                    # ki kaj korecho?
    re.compile(r"\bkaj\s+(korecho|korle|korechis|korcho|korle\?)", re.I),
    re.compile(r"\btumi\s+ki\s+(korecho|korle|korechis)\b", re.I),
    re.compile(r"\btomar\s+kaj\b", re.I),               # tomar kaj ki?
    re.compile(r"\baaj\s+(ki\s+)?kaj\b", re.I),         # aaj ki kaj korle?
    re.compile(r"\bwhat\s+(did|have)\s+you\s+(do|done)\b", re.I),
    re.compile(r"\bwhat\s+work\b", re.I),
    re.compile(r"\bwhat\s+have\s+you\s+done\b", re.I),
]


def is_work_question(transcript):
    """True jokhon user jante chaiche agent-ta ki kaj koreche."""
    text = (transcript or "").strip()
    if not text:
        return False
    return any(p.search(text) for p in _WORK_PATTERNS)


def handle_work_question(transcript, agent_key, log_dir="logs"):
    """Work-question-er uttor — BANGLA-e, sudhu log kora kaj diye.

    agent_key: "research"/"script"/... (None hole sob agent-er kaj).
    Kokhono raise kore na; log khali hole plainly bole dey.
    """
    try:
        import worklog
        items, _counts = worklog.today(agent=agent_key, log_dir=log_dir)
    except Exception as exc:
        return ("⚠️ Ajker kaj-er log dekhte parlam na "
                f"({exc}) — ektu pore abar bolo.")
    if not items:
        return ("Aaj ami ekhono kono kaj log kori ni — kichu korle "
                "ekhane dekhabe. Ki kaj korabo bolo!")
    lines = ["Aaj ami ei kaj-gulo korechi:"]
    for item in items:
        time_part = (item.get("time_ist", "") or "")[11:16] or "??:??"
        who = item.get("agent", "") or "ami"
        lines.append(f"• {time_part} — {who}: {item.get('what', '')} "
                     f"→ {item.get('result', '')}")
    return "\n".join(lines)


def reply_system_for(transcript, agent_system):
    """Work question hole system prompt-e Bangla + log-only rule jode.

    Normal proshno hole agent_system jemon ache temon-i ferot.
    """
    if not is_work_question(transcript):
        return agent_system
    return (agent_system +
            "\n\n[WORK QUESTION: user jante chaiche tumi ki kaj korecho. "
            "Uttor BANGLA-e dao, English-e na. Sudhu ajker LOG kora kaj "
            "bolo — log-e ja nei ta invent koro na; kono kaj log kora na "
            "thakle plainly bolo ekhono kichu kori ni.]")


# ---------------------------------------------------------------- bot.py paste blocks

BOT_PY_PASTE = r'''
# ============================================================
# SURPRISE-A PASTE BLOCKS — bot.py-te ei order-e boshao.
# Prottek block-er marker line ("# --- SURPRISE-A: <name> ---")
# soho paste koro, jate pore khuje pawa jay.
# File-gulo (webbrain.py, memory.py, worklog.py, trendradar.py)
# bot.py-r pashe rakhte hobe. Env vars: COMPETITOR_CHANNEL_IDS
# (comma-separated), NICHE (optional).
# ============================================================

# --- SURPRISE-A: imports ---
# (bot.py-r uporer import-gulo-r pashe boshao)
import webbrain
import worklog
import trendradar
from memory import Memory

_SURPRISE_MEMORY = Memory("memory.json")
_SURPRISE_NICHE = os.environ.get("NICHE", "").strip()
_SURPRISE_COMPETITORS = [c.strip() for c in
                         os.environ.get("COMPETITOR_CHANNEL_IDS", "").split(",")
                         if c.strip()]


# --- SURPRISE-A: helpers ---
# (bot.py-r helpers section-e boshao — _is_owner-er kache)
def _surprise_is_work_question(transcript):
    """User ki jante chaiche agent-ta ki kaj koreche? (Roman-Banglish)."""
    text = (transcript or "").lower()
    return bool(re.search(
        r"ki\s+kaj|kaj\s+(korecho|korle|korechis|korcho)|"
        r"tumi\s+ki\s+(korecho|korle)|tomar\s+kaj|aaj\s+(ki\s+)?kaj|"
        r"what\s+(did|have)\s+you\s+(do|done)|what\s+work",
        text))


def _surprise_handle_work_question(transcript, agent_key):
    """Work-question-er uttor BANGLA-e, sudhu log kora kaj diye."""
    try:
        items, _counts = worklog.today(agent=agent_key)
    except Exception as exc:
        return (f"⚠️ Ajker kaj-er log dekhte parlam na ({exc}) — "
                "ektu pore abar bolo.")
    if not items:
        return ("Aaj ami ekhono kono kaj log kori ni — kichu korle "
                "ekhane dekhabe. Ki kaj korabo bolo!")
    lines = ["Aaj ami ei kaj-gulo korechi:"]
    for item in items:
        time_part = (item.get("time_ist", "") or "")[11:16] or "??:??"
        lines.append(f"• {time_part} — {item.get('what', '')} "
                     f"→ {item.get('result', '')}")
    return "\n".join(lines)


def _surprise_parse_scores(args):
    """!viralscore arg theke trend=/hook=/novelty= poro.

    Returns (idea, trend, hook, novelty, used_defaults).
    Default 5 kore — ar default use hole seta ROUGH bole flag hoy.
    """
    text = (args or "").strip()
    vals = {}
    for key in ("trend", "hook", "novelty"):
        m = re.search(rf"(?i)\b{key}\s*=\s*(\d+(?:\.\d+)?)", text)
        if m:
            vals[key] = float(m.group(1))
            text = text[:m.start()] + text[m.end():]
    idea = re.sub(r"\s+", " ", text).strip(" ,-")
    used_defaults = [k for k in ("trend", "hook", "novelty")
                     if k not in vals]
    return (idea,
            vals.get("trend", 5), vals.get("hook", 5),
            vals.get("novelty", 5), used_defaults)


def _surprise_competitor_latest(channel_id):
    """Ekta competitor channel-er latest video (YouTube API).

    Returns {"video_id", "title", "views"} — fail korle raise
    (caller trendradar.check_competitors warning alert banay).
    """
    token = social.refresh_youtube_token()
    url = ("https://www.googleapis.com/youtube/v3/search"
           f"?part=snippet&channelId={channel_id}&order=date"
           "&maxResults=1&type=video")
    resp = requests.get(url, headers={"Authorization": f"Bearer {token}"},
                        timeout=30)
    if resp.status_code != 200:
        raise RuntimeError(f"YouTube API HTTP {resp.status_code}")
    items = resp.json().get("items", [])
    if not items:
        return None
    video_id = items[0]["id"].get("videoId", "")
    title = items[0]["snippet"].get("title", "")
    resp2 = requests.get(
        "https://www.googleapis.com/youtube/v3/videos"
        f"?part=statistics&id={video_id}",
        headers={"Authorization": f"Bearer {token}"}, timeout=30)
    views = 0
    if resp2.status_code == 200:
        vitems = resp2.json().get("items", [])
        if vitems:
            views = int(vitems[0].get("statistics", {})
                        .get("viewCount", 0) or 0)
    return {"video_id": video_id, "title": title, "views": views}


# --- SURPRISE-A: today ---
@bot.command(name="today")
async def cmd_today(ctx, *, agent: str = ""):
    """Aj agent-ra ki kaj korlo — sudhu log kora kaj. (Sobar jonno khola.)"""
    agent_key = (agent or "").strip().lower() or None
    try:
        items, counts = await asyncio.to_thread(worklog.today,
                                                agent_key)
    except Exception as exc:
        await ctx.send(f"⚠️ Ajker log dekhte parlam na ({exc}).")
        return
    if not items:
        who = f"{agent_key} — " if agent_key else ""
        await ctx.send(f"📋 Aj {who}kono kaj log kora hoy ni. Log-e ja "
                       "nei, ta ami 'korechi' bolbo na.")
        return
    lines = ["📋 **Ajker kaj:**"]
    for item in items:
        time_part = (item.get("time_ist", "") or "")[11:16] or "??:??"
        lines.append(f"• {time_part} — {item.get('agent', '')}: "
                     f"{item.get('what', '')} "
                     f"→ {item.get('result', '')}")
    lines.append(" | ".join(f"{a}: {c}-ta" for a, c in counts.items()))
    await ctx.send("\n".join(lines)[:1900])


# --- SURPRISE-A: report ---
@bot.command(name="report")
async def cmd_report(ctx, *, args: str = ""):
    """Ek din-er report: `!report <agent> [YYYY-MM-DD]`. (Sobar jonno khola.)"""
    parts = (args or "").split()
    if not parts:
        await ctx.send("Usage: `!report <agent> [YYYY-MM-DD]` — jemon: "
                       "`!report research 2026-12-04`")
        return
    agent_key = parts[0].lower()
    date_str = parts[1] if len(parts) > 1 else None
    if date_str is None:
        from datetime import datetime as _dt
        date_str = _dt.now(worklog.IST).strftime("%Y-%m-%d")
    try:
        text, _items = await asyncio.to_thread(worklog.report,
                                               agent_key, date_str)
    except Exception as exc:
        await ctx.send(f"⚠️ Report ante parlam na ({exc}).")
        return
    await ctx.send(text[:1900])


# --- SURPRISE-A: viralscore ---
@bot.command(name="viralscore")
async def cmd_viralscore(ctx, *, args: str = ""):
    """Idea-r viral score 0-100: `!viralscore <idea> [trend=8 hook=7 novelty=6]`.

    (Sobar jonno khola.) trend/hook/novelty na dile 5 kore dhora hoy —
    seta ROUGH estimate, asol value dile score bodlabe.
    """
    idea, trend, hook, novelty, used_defaults = \
        _surprise_parse_scores(args or "")
    if not idea:
        await ctx.send("Idea dao — jemon: "
                       "`!viralscore fitness myth trend=8 hook=7 novelty=6`")
        return
    score, reasons = trendradar.viral_score(idea, trend, hook, novelty)
    lines = [f"📊 **Viral score — {idea}: {score}/100**"]
    lines.extend(f"• {r}" for r in reasons)
    if used_defaults:
        lines.append("⚠️ Rough estimate — " +
                     ", ".join(used_defaults) +
                     " default 5 diyechi; asol value dile score bodlabe. "
                     "Jemon: `!viralscore " + idea + " trend=8 hook=7 novelty=6`")
    await ctx.send("\n".join(lines)[:1900])


# --- SURPRISE-A: radar ---
@bot.command(name="radar")
async def cmd_radar(ctx, *, niche: str = ""):
    """Sokaler trend radar — top 5 (YouTube Trending + web). (Owner only:
    YouTube API quota + Gemini khoroch hoy.)"""
    if not _is_owner(ctx):
        await ctx.send("only the server owner can run the radar")
        return
    niche = (niche or "").strip() or _SURPRISE_NICHE
    if not niche:
        await ctx.send("Niche dao — jemon: `!radar fitness`")
        return
    await ctx.send("🔥 Morning radar dekhchi… ⏳")
    try:
        trending = await asyncio.to_thread(
            social.fetch_youtube_trending_in, 10)
    except Exception as exc:
        print(f"[radar] trending fetch failed: {exc}")
        trending = []
    try:
        web_items, reason = await asyncio.to_thread(
            webbrain.web_search, f"{niche} trending reels", 5)
        if reason:
            print(f"[radar] web search: {reason}")
            web_items = []
    except Exception as exc:
        print(f"[radar] web search failed: {exc}")
        web_items = []
    text = trendradar.morning_radar(trending, web_items, niche)
    await ctx.send(text[:1900])


# --- SURPRISE-A: competitors ---
@bot.command(name="competitors")
async def cmd_competitors(ctx):
    """Competitor channel-ra viral gele alert. (Owner only: YouTube API
    quota khoroch hoy.) Channel id COMPETITOR_CHANNEL_IDS env var-e dao
    (comma-separated)."""
    if not _is_owner(ctx):
        await ctx.send("only the server owner can check competitors")
        return
    if not _SURPRISE_COMPETITORS:
        await ctx.send("⚠️ Kono competitor channel set kora nei — "
                       "COMPETITOR_CHANNEL_IDS env var-e channel id dao "
                       "(comma-separated).")
        return
    await ctx.send("👀 Competitor check korchi… ⏳")
    try:
        alerts = await asyncio.to_thread(
            trendradar.check_competitors, _SURPRISE_COMPETITORS,
            _surprise_competitor_latest, _SURPRISE_MEMORY)
    except Exception as exc:
        await ctx.send(f"⚠️ Competitor check holo na ({exc}).")
        return
    if not alerts:
        await ctx.send("✅ Competitor-ra aj shanto — karo video baseline-er "
                       "2x-er beshi views pay ni.")
        return
    await ctx.send("\n".join(alerts)[:1900])


# --- SURPRISE-A: calendar ---
@bot.command(name="calendar")
async def cmd_calendar(ctx, *, niche: str = ""):
    """7 din-er content calendar (Research Agent). (Owner only: Gemini
    khoroch hoy.) Week-start Monday onujayi memory-te cache thake — eki
    week-e abar chaile notun kore banabe na."""
    if not _is_owner(ctx):
        await ctx.send("only the server owner can make the calendar")
        return
    niche = (niche or "").strip() or _SURPRISE_NICHE
    if not niche:
        await ctx.send("Niche dao — jemon: `!calendar fitness`")
        return
    week_key = f"calendar_{trendradar._next_monday().isoformat()}_{niche}"
    cached = _SURPRISE_MEMORY.get_pref(week_key)
    if isinstance(cached, dict) and cached.get("text"):
        await ctx.send(cached["text"][:1900] +
                       "\n_(ei week-er cached calendar)_")
        return
    await ctx.send("📅 Week calendar banacchi… ⏳")

    def _generate(niche_text):
        prompt = (
            "7 din-er content calendar banaw (JSON list, sudhu JSON): "
            "prottek row {\"day\": \"Monday\", \"topic\": ..., "
            "\"format\": ..., \"hook\": ...}. Niche: " + niche_text)
        text, _model = generate_text(prompt, BY_KEY["research"].system,
                                     agent_key="research")
        import json as _json
        return _json.loads(text.strip().strip("```json").strip("```").strip())

    try:
        plan, reason = await asyncio.to_thread(trendradar.plan_week,
                                               niche, _generate)
    except Exception as exc:
        await ctx.send(f"⚠️ Calendar banate parlam na ({exc}).")
        return
    if not plan:
        await ctx.send(f"⚠️ Calendar holo na — {reason}")
        return
    text = trendradar.format_week_plan(plan, niche)
    _SURPRISE_MEMORY.set_pref(week_key, {"text": text})
    await ctx.send(text[:1900])


# --- SURPRISE-A: voice-hook ---
# (voice_chat.py — VoiceManager._respond_to_turn-er EKDOM UPORE boshao,
#  _play_ack()-er AGE. KNOWN GAP — VERIFY KORO, GUESS KORO NA:
#  "Aigent" (bot-er naam) diye dakle _answer_as_bot() chole,
#  _respond_to_turn() na — tai "Aigent, tumi ki kaj korecho?"
#  proshno-ta ei hook-e dhukbe na. Integration-er somoy
#  _process_turn-er routing check koro; ei hook sudhu agent-ke
#  naam dhore daka turn-er jonno.)
#  from bot import _surprise_is_work_question as _is_wq
#  from bot import _surprise_handle_work_question as _handle_wq
#        if _is_wq(transcript):
#            reply = _handle_wq(transcript, agent.key)
#            spoken = await self._speak(guild, reply, agent.voice,
#                                       agent_key=agent.key)
#            if not spoken:
#                from bot import _target_channel, send_as_agent
#                channel = await _target_channel(guild)
#                if channel is not None:
#                    await send_as_agent(channel, agent, reply)
#            return
'''
