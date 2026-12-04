# -*- coding: utf-8 -*-
"""
Pure routing logic — no discord import, so the test harness can check it
offline. Rules (user's rule): ONLY the agent called BY NAME answers,
in its own style.

Wake words — an agent wakes when ANY of its aliases appears in the
message (first-mentioned wins):
  * the full name ("Research Agent")
  * the short key word ("research", "script", "voice", "visual",
    "editor", "dm")
  * the Bangla-script name ("রিসার্চ", "স্ক্রিপ্ট", "ভয়েস", "ভিজুয়াল",
    "এডিটর", "ডিএম"), with or without "এজেন্ট"

A message with no agent name gets no agent reply. Replying to an
agent's message routes the follow-up to that same agent.
"""

import re

from personas import AGENTS, BY_KEY, BY_NAME

# agent key -> wake-word aliases (lowercase; Bangla has no case).
# Longest first inside each list so the full name wins over the short
# word when both start at the same position.
ALIASES = {
    "research": ["research agent", "research", "রিসার্চ এজেন্ট", "রিসার্চ"],
    "script": ["script agent", "script", "স্ক্রিপ্ট এজেন্ট", "স্ক্রিপ্ট"],
    "voice": ["voice agent", "voice", "ভয়েস এজেন্ট", "ভয়েস"],
    "visual": ["visual agent", "visual", "ভিজুয়াল এজেন্ট", "ভিজুয়াল"],
    "editor": ["editor agent", "editor", "এডিটর এজেন্ট", "এডিটর"],
    "dm": ["dm agent", "dm", "ডিএম এজেন্ট", "ডিএম"],
}

# Flat list of (alias, agent), longest alias first (tie-break so a full
# name beats its short word at the same position).
_ALIAS_LIST = sorted(
    ((alias, agent) for agent in AGENTS for alias in ALIASES[agent.key]),
    key=lambda pair: -len(pair[0]),
)


def _normalize(text):
    # One char -> one space, so match spans in the normalized text line
    # up exactly with the original text (clean_question strips by span).
    return re.sub(r"[-_]", " ", (text or "").lower())


def _find_wake(text):
    """Return (agent, alias, start, end) for the first wake word in text.

    The match is found on the normalized text; start/end are positions in
    that normalized text (same length as the original for the aliases we
    use, because normalization only lowercases and turns [-_] into spaces
    of the same length — so the span also works on the original text).
    Returns None when no wake word is present.
    """
    norm = _normalize(text)
    best = None  # (pos, -len(alias), agent, alias, end)
    for alias, agent in _ALIAS_LIST:
        # The space inside an alias matches one-or-more whitespace, so
        # "Voice--Agent" / "Voice  Agent" still match "voice agent".
        pattern = (r"\b" + re.escape(alias).replace(r"\ ", r"\s+") + r"\b")
        m = re.search(pattern, norm)
        if m:
            cand = (m.start(), -len(alias), agent, alias, m.end())
            if best is None or cand[:2] < best[:2]:
                best = cand
    if best is None:
        return None
    _pos, _neglen, agent, alias, end = best
    return agent, alias, _pos, end


def detect_agent(text, reply_to_name=None):
    """
    Return the Agent called by name in `text`, or None.
    - reply_to_name: if the message replies to an agent's message, that
      agent answers the follow-up (checked first).
    - Otherwise the FIRST wake word mentioned wins.
    """
    if reply_to_name:
        cleaned = re.sub(r"^[^\w]*", "", reply_to_name.strip()).strip().lower()
        agent = BY_NAME.get(cleaned)
        if agent:
            return agent
    found = _find_wake(text)
    return found[0] if found else None


def clean_question(text, agent):
    """Remove the agent's wake word from the question; '' means 'just say hi'."""
    if not agent:
        return (text or "").strip()
    found = _find_wake(text)
    if found and found[0] is agent:
        _agent, _alias, start, end = found
        text = text[:start] + text[end:]
    else:
        # Fallback: strip the full name (old behavior) if present.
        m = re.search(re.escape(agent.name), text or "", re.IGNORECASE)
        if not m:
            m = re.search(agent.name.replace(" ", r"[-_ ]"), text or "",
                          re.IGNORECASE)
        if m:
            text = text[:m.start()] + text[m.end():]
    text = re.sub(r"^[\s:,\-–—]+", "", text.strip())
    text = re.sub(r"[\s:,\-–—]+$", "", text.strip())
    return text.strip()


def agents_list_text():
    lines = ["**🤖 Editz Agents — 6 agents, 24h online**", ""]
    for a in AGENTS:
        lines.append(f"{a.emoji} **{a.name}** — {a.role}")
    lines += [
        "",
        "👉 Naam dhore dako, sei agent-i uttor dibe — jemon:",
        "`Research Agent, fitness niche-e 5-ta reel idea dao`",
        "`Voice Agent, script-ta voice-ready koro`",
        "`DM Agent, STYLE keyword-er DM setup likho`",
        "",
        "Commands: `!agents` • `!reel <topic>` • `!viral <niche>` • "
    "`!caption <topic>` • `!music <mood>` • `!upload` • `!mux` • "
    "`!greet` • `!help`",
    ]
    return "\n".join(lines)


# Social briefs — prompt templates for the caption / viral / music
# commands (and voice turns that ask for the same work). {topic} is
# filled in by the caller.
CAPTION_BRIEF = (
    "Write ready-to-post captions for this topic, in the user's language "
    "(Bangla/Hinglish/Hindi/English as they speak). Give, labelled per "
    "platform: (1) YouTube Shorts — title (under 100 chars), description, "
    "tags; (2) Instagram Reels — caption + hashtags; (3) Facebook — "
    "caption + hashtags. Plus 3 on-video caption lines (short, punchy, "
    "for the first 3 seconds). Public-ready, copy-paste ready. "
    "Topic: {topic}"
)

VIRAL_BRIEF = (
    "Do viral-topic research for this niche. Give: 5 trending topics "
    "with the angle for each, hooks that work on Shorts/Reels, WHY each "
    "topic could go viral, and which format fits it best (talking-head, "
    "demo, story, list, before-after). Be honest: your trends come from "
    "training knowledge, not live data — say so plainly and never invent "
    "fake live trend numbers. If no niche is given, ask for it first. "
    "Niche: {topic}"
)

MUSIC_BRIEF = (
    "Suggest the right song/music for a Short on this topic. Give: the "
    "mood/genre that fits, 2-3 FREE tracks from the YouTube Audio "
    "Library by mood/genre (track name + artist when you know one — "
    "never invent a track name; if unsure, name the mood/genre and say "
    "to search it in the Audio Library), and the exact steps to add it "
    "in the YouTube Shorts editor or CapCut. Never claim to download "
    "music — the user adds it in their editor. Topic/mood: {topic}"
)


# One-Reel Flow chain: (agent_key, prompt template).
# {topic} = user's topic, {prev} = previous agent's output.
REEL_CHAIN = [
    ("research",
     "Topic/niche: '{topic}'. Is niche ke top creators study karo, pattern "
     "nikalo (hook, length, CTA, kya chal raha hai / kya flop), aur 5 reel "
     "ideas do."),
    ("script",
     "Best idea pe 25 sec ki Hinglish reel script likho: viewer ke dard wala "
     "hook, 1 seekh, comment keyword CTA. Output: Hook, Script, Caption, "
     "aur Title + Description + Hashtags (YouTube Shorts, Instagram Reels "
     "aur Facebook — alag-alag labelled).\n"
     "Research: {prev}"),
    ("voice",
     "Is script ko ElevenLabs-ready voice script banao — female, Bangla, "
     "sahi pronunciation, [pause] aur tone marks ke saath.\nScript: {prev}"),
    ("visual",
     "Is reel ke liye Google Flow-ready prompts do: model shots + 8 sec video "
     "prompts, credits estimate, aur 'AI info' label reminder.\nScript: {prev}"),
    ("editor",
     "Is reel ka full edit plan banao: captions, effects, music, cuts + "
     "Instagram + YouTube export settings. Edit guidance: first-3-seconds "
     "hook, cuts, pacing, transitions aur text overlays — har ek ke saath "
     "reason. Music: mood ke hisaab se ek FREE YouTube Audio Library "
     "track suggest karo (track + artist) aur Shorts editor / CapCut me "
     "add karne ke exact steps do. Music download mat karo — sirf "
     "suggest karo.\nScript: {prev}"),
    ("dm",
     "Is reel ke liye keyword DM setup likho: keyword, auto-reply text, DM "
     "text + safety rules.\nReel: {prev}"),
]
