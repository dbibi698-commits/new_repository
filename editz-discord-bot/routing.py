# -*- coding: utf-8 -*-
"""
Pure routing logic — no discord import, so the test harness can check it
offline. Rules (user's rule): ONLY the agent called BY NAME answers,
in its own style. The full agent name is the wake word — a bare word
like "research" alone does NOT wake anyone.
"""

import re

from personas import AGENTS, BY_NAME


def _normalize(text):
    return re.sub(r"[-_]+", " ", (text or "").lower())


def detect_agent(text, reply_to_name=None):
    """
    Return the Agent called by name in `text`, or None.
    - reply_to_name: if the message replies to an agent's message, that
      agent answers the follow-up (checked first).
    - Otherwise the FIRST full agent name mentioned wins.
    """
    if reply_to_name:
        cleaned = re.sub(r"^[^\w]*", "", reply_to_name.strip()).strip().lower()
        agent = BY_NAME.get(cleaned)
        if agent:
            return agent
    norm = _normalize(text)
    best = None
    best_pos = None
    for agent in AGENTS:
        m = re.search(r"\b" + re.escape(agent.name.lower()) + r"\b", norm)
        if m and (best_pos is None or m.start() < best_pos):
            best, best_pos = agent, m.start()
    return best


def clean_question(text, agent):
    """Remove the agent's name from the question; '' means 'just say hi'."""
    if not agent:
        return (text or "").strip()
    norm = _normalize(text)
    # Find the name in the ORIGINAL text (case-insensitive).
    m = re.search(re.escape(agent.name), text or "", re.IGNORECASE)
    if not m:
        m = re.search(agent.name.replace(" ", r"[-_ ]"), text or "", re.IGNORECASE)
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
        "",
        "Commands: `!agents` • `!reel <topic>` • `!greet` • `!help`",
    ]
    return "\n".join(lines)


# One-Reel Flow chain: (agent_key, prompt template).
# {topic} = user's topic, {prev} = previous agent's output.
REEL_CHAIN = [
    ("research",
     "Topic/niche: '{topic}'. Is niche ke top creators study karo, pattern "
     "nikalo (hook, length, CTA, kya chal raha hai / kya flop), aur 5 reel "
     "ideas do."),
    ("script",
     "Best idea pe 25 sec ki Hinglish reel script likho: viewer ke dard wala "
     "hook, 1 seekh, comment keyword CTA. Output: Hook, Script, Caption.\n"
     "Research: {prev}"),
    ("voice",
     "Is script ko ElevenLabs-ready voice script banao — female, Bangla, "
     "sahi pronunciation, [pause] aur tone marks ke saath.\nScript: {prev}"),
    ("visual",
     "Is reel ke liye Google Flow-ready prompts do: model shots + 8 sec video "
     "prompts, credits estimate, aur 'AI info' label reminder.\nScript: {prev}"),
    ("editor",
     "Is reel ka full edit plan banao: captions, effects, music, cuts + "
     "Instagram + YouTube export settings.\nScript: {prev}"),
    ("dm",
     "Is reel ke liye keyword DM setup likho: keyword, auto-reply text, DM "
     "text + safety rules.\nReel: {prev}"),
]
