# -*- coding: utf-8 -*-
"""
Editz Agents — Discord bot (ONE bot, 6 personas).

Setup for the user is ONE bot app + ONE token. Each agent answers through
its OWN webhook, so in the channel every agent has its own name + avatar.

FIRST-CLASS FEATURE — JOIN GREETING:
  1. A member JOINS the server  -> all 6 agents greet them by name in the
     agents text channel (each in its own voice, staggered like a team).
  2. A member JOINS a voice channel -> the agents greet them in the text
     channel again ("welcome back"), and — if they joined the channel
     the bot is sitting in — the bot also SPEAKS a greeting there (the
     bot lives in General voice, see voice_chat.py).
  3. `!greet` replays the greeting any time (for testing).

CALLING: type the agent's FULL name, e.g.
  "Research Agent, fitness niche-e 5-ta reel idea dao"
Only THAT agent replies, in its own style. Replying to an agent's message
also routes to that same agent. `!reel <topic>` runs the full One-Reel Flow
(research -> script -> voice -> visual -> editor -> dm).
Short names ("Voice", "DM") and Bangla names ("ভয়েস", "ডিএম") also wake
their agent. A message with no agent name gets no agent reply.

VOICE (real-human voice chat, see voice_chat.py): the bot JOINS the
server's General voice channel on startup and STAYS there, listens to
real speech and replies BY VOICE — only the agent whose name is called
speaks, in their OWN voice (Kore/Aoede/Sulafat/Leda/Callirrhoe/Zephyr —
six different voices), with an instant cached ack first (<1s) and a
short spoken summary; the FULL work product goes to the agents text
channel too. Each agent answers with its OWN Gemini key (separate
brain). Voice is ON by default; only VOICE_ENABLED=0 turns it off.
Audio on Render is pip-only (imageio-ffmpeg + build_opus.py) — NEVER
apt-get, it fails on Render's native Python build.

Env vars (see .env.example):
  DISCORD_TOKEN   (required)  bot token from discord.com/developers
  GEMINI_API_KEY  (required)  user's own free Gemini key (AI Studio) —
                              shared key: voice-understand (ears) + fallback
  GEMINI_API_KEY_<AGENT> (optional, one per agent: RESEARCH, SCRIPT,
                              VOICE, VISUAL, EDITOR, DM) — each agent's own
                              key (separate brain); falls back to the shared
                              key when not set
  CHANNEL_ID      (optional)  text channel id for the agents (else auto)
  VOICE_ENABLED   (optional)  "0" = voice off (default: on)
  VOICE_CHANNEL_ID (optional) pin a voice channel id (else #general)
"""

import asyncio
import io
import os
import re
import requests
import secrets
import time

import discord
from discord.ext import commands

from gemini import GeminiError, count_agent_keys_set, generate_text
from keepalive import set_status as set_health_status, start_keepalive
from personas import AGENTS, BY_KEY
from routing import (CAPTION_BRIEF, MUSIC_BRIEF, REEL_CHAIN, VIRAL_BRIEF,
                     agents_list_text, clean_question, detect_agent)
import scheduler
import social
import voice_chat
import voice_hub

# --- SURPRISE-A: imports ---
# Live web brain + memory + work log + trend radar (Part A).
import webbrain
import worklog
import trendradar
from memory import Memory

_SURPRISE_MEMORY = Memory("memory.json")
_SURPRISE_NICHE = os.environ.get("NICHE", "").strip()
_SURPRISE_COMPETITORS = [c.strip() for c in
                         os.environ.get("COMPETITOR_CHANNEL_IDS", "").split(",")
                         if c.strip()]

# --- SURPRISE-B: imports ---
# Auto-post + reuse + repurpose + boss mode + DM funnels + stock +
# cross-post + live voice (prepare-only, flag OFF by default).
import autopost
import bossmode
import crosspost
import dmfunnels
import livevoice
import repurpose
import reuse
import stock
import videomaker  # !repurpose probes the real video duration with it

# ---------------------------------------------------------------- config

def _load_dotenv():
    """Tiny .env loader for local runs (no python-dotenv dependency)."""
    path = os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.isfile(path):
        return
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv()

TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
CHANNEL_ID = int(os.environ.get("CHANNEL_ID", "0") or 0)
COOLDOWN_SECONDS = 8  # per user, between agent replies

# --- SURPRISE-B: state ---
AUTOPOST_STATE_PATH = "autopost.json"
REUSE_LOG_PATH = "reuse-decisions.jsonl"
DM_FUNNELS = []  # list[dmfunnels.KeywordFunnel] — restart-e khali hoy;
                 # funnel gulo pore JSON file-e save kora jabe.
PENDING_REUSE = {}  # entry_id -> {"video_id", "permission", "title"}
                    # !upload-er PENDING_UPLOADS-er moto, 10 min expiry.

# ---------------------------------------------------------------- intents
# Privileged gateway intents (members + message_content) must be enabled in
# the developer portal (Bot -> Privileged Gateway Intents) AND requested
# here. If the portal has them OFF, discord.py raises
# PrivilegedIntentsRequired at login and the process exits -> crash loop
# (Render /health 502, bot never shows online). So BEFORE building the bot
# we ask Discord which intents this application actually has enabled
# (applications/@me flags bitfield) and request only those. Result: the bot
# comes ONLINE even with intents off (limited mode: voice-join greetings
# still work; name-call + member-join greetings need the intents). If the
# probe fails for any reason, fall back to requesting BOTH intents (the
# previous behavior) and let discord.py raise clearly if the portal
# really has them off.

# NOTE: for an unverified app Discord reports enabled intents via the
# LIMITED bits (GATEWAY_*_LIMITED), not the base bits — live check after
# the user enabled both intents returned flags 565248 (0x8A000) with only
# the limited bits set, while the gateway still accepts full intents.
# So an intent counts as enabled when EITHER its base bit OR its limited
# bit is set; checking base bits only would wrongly downgrade to limited.

GATEWAY_GUILD_MEMBERS_FLAG = 1 << 14           # 16384
GATEWAY_GUILD_MEMBERS_LIMITED_FLAG = 1 << 15   # 32768
GATEWAY_MESSAGE_CONTENT_FLAG = 1 << 18         # 262144
GATEWAY_MESSAGE_CONTENT_LIMITED_FLAG = 1 << 19  # 524288


def _probe_privileged_intents(token):
    """Return (members_enabled, message_content_enabled) for this app.

    Reads the application's own flags via Discord's API. Any failure
    (network, non-200, bad payload) -> (True, True): request both intents,
    i.e. the previous behavior. Never logs the token.
    """
    try:
        resp = requests.get(
            "https://discord.com/api/v10/applications/@me",
            headers={"Authorization": f"Bot {token}"},
            timeout=10,
        )
        if resp.status_code != 200:
            print(f"[intents] probe HTTP {resp.status_code} — "
                  "defaulting to both intents")
            return True, True
        flags = int(resp.json().get("flags", 0))
        # Enabled = base bit OR limited bit (see note above).
        return (
            bool(flags & GATEWAY_GUILD_MEMBERS_FLAG)
            or bool(flags & GATEWAY_GUILD_MEMBERS_LIMITED_FLAG),
            bool(flags & GATEWAY_MESSAGE_CONTENT_FLAG)
            or bool(flags & GATEWAY_MESSAGE_CONTENT_LIMITED_FLAG),
        )
    except Exception as exc:  # network error, bad JSON, ...
        print(f"[intents] probe failed ({exc}) — defaulting to both intents")
        return True, True


intents = discord.Intents.default()
if TOKEN:
    _members_ok, _message_ok = _probe_privileged_intents(TOKEN)
else:
    _members_ok, _message_ok = True, True  # no token (tests): defaults
intents.members = _members_ok        # needed for the join greeting
intents.message_content = _message_ok  # needed to read names in messages
intents.voice_states = True          # needed for the voice-join greeting
MODE = "full" if (_members_ok and _message_ok) else "limited"
if _members_ok and _message_ok:
    print("[intents] privileged intents ON — full features")
else:
    print("[intents] privileged intents OFF in portal — limited mode: "
          "online, voice-join greetings only; enable Server Members + "
          "Message Content intents in discord.com/developers for name-call "
          "+ join greetings")
set_health_status(mode=MODE)
# How many per-agent keys are set (count only — values never leave env).
set_health_status(agent_keys_set=count_agent_keys_set())

bot = commands.Bot(command_prefix="!", intents=intents, help_command=None)
bot.remove_command("help")

_webhooks = {}   # channel_id -> discord.Webhook
_last_call = {}  # user_id -> timestamp (cooldown)

# Pending uploads: id -> entry. An upload runs ONLY after the user
# attaches a video AND confirms that exact video + title/description
# with `!upload confirm <id>`. Entries expire after 10 minutes.
_pending_uploads = {}
UPLOAD_CONFIRM_TTL = 600  # seconds

# Instagram engagement state (in-memory, within a deploy only — same
# as schedules.json and _pending_uploads). Auto-reply is OFF by
# default; the user enables it explicitly with !igautoreply /
# !igdmautoreply. Nothing auto-posts without that explicit enable.
_IG_AUTO = {"comments": False, "dm": False}
_ig_replied_comments = set()  # comment ids already replied to
_ig_pending_comments = []     # [{n, comment_id, username, text, draft}]
_ig_replied_dms = set()       # conversation ids already replied to
_ig_pending_dms = []          # [{n, conv_id, psid, name, last_message, draft}]
_IG_POLLER_STARTED = False
IG_POLLER_INTERVAL = 900      # seconds (15 min)


def _extract_tags(package_text):
    """Hashtags from a caption package -> YouTube tags (max 15)."""
    tags = re.findall(r"#([\w\u0980-\u09FF]+)", package_text or "")
    seen = set()
    out = []
    for tag in tags:
        if tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out[:15]


# ---------------------------------------------------------------- helpers

def _in_agents_channel(message):
    if CHANNEL_ID and message.channel.id != CHANNEL_ID:
        return False
    return True


async def _target_channel(guild):
    """Where greetings go: CHANNEL_ID, else #editz-agents, else system/first."""
    if CHANNEL_ID:
        ch = guild.get_channel(CHANNEL_ID)
        if ch is not None:
            return ch
    for ch in guild.text_channels:
        if ch.name == "editz-agents":
            return ch
    if guild.system_channel is not None:
        return guild.system_channel
    for ch in guild.text_channels:
        if ch.permissions_for(guild.me).send_messages:
            return ch
    return None


async def _webhook_for(channel):
    """Get-or-create the shared webhook for a channel (cached)."""
    wh = _webhooks.get(channel.id)
    if wh is not None:
        return wh
    try:
        for existing in await channel.webhooks():
            if existing.name == "Editz Agents":
                _webhooks[channel.id] = existing
                return existing
        wh = await channel.create_webhook(name="Editz Agents")
        _webhooks[channel.id] = wh
        return wh
    except discord.Forbidden:
        print(f"[webhook] no Manage Webhooks permission in #{channel.name} — "
              "using embed fallback (enable Manage Webhooks for real names/avatars)")
        return None


async def send_as_agent(channel, agent, content):
    """Send `content` as the agent: own name + avatar via webhook.

    Fallback (no webhook permission): an embed from the bot with the
    agent's name, colour and avatar — still clearly that agent.
    Last resort: a plain message. A send failure must NEVER raise —
    it is logged and the bot keeps going.
    """
    content = (content or "")[:1900]  # keep under Discord's 2000-char limit
    try:
        wh = await _webhook_for(channel)
        if wh is not None:
            try:
                await wh.send(content, username=agent.display_name,
                              avatar_url=agent.avatar_url)
                return
            except discord.HTTPException:
                pass
        embed = discord.Embed(description=content, color=agent.color)
        embed.set_author(name=agent.display_name, icon_url=agent.avatar_url)
        await channel.send(embed=embed)
    except Exception as exc:
        print(f"[send] {agent.name} reply failed ({exc}) — plain fallback")
        try:
            await channel.send(f"{agent.display_name}: {content}")
        except Exception as exc2:
            print(f"[send] plain fallback also failed ({exc2})")


async def dm_boss(member, text, fallback_channel=None):
    """DM the boss (the user) — short, only when actually needed.

    Used when an agent needs something: a scheduled task is due/ready,
    or a scheduled task failed. Returns True when the DM was sent.
    If DMs are closed, tags them in fallback_channel instead (no spam —
    one message either way). Never raises.
    """
    try:
        await member.send(text)
        return True
    except Exception as exc:
        print(f"[dm] DM to {member} failed ({exc}) — channel fallback")
        if fallback_channel is not None:
            try:
                await fallback_channel.send(f"{member.mention} {text}")
            except Exception as exc2:
                print(f"[dm] channel fallback also failed ({exc2})")
        return False


async def ask_agent(channel, agent, question):
    """Ask Gemini with the agent's persona, reply as that agent.

    Uses the agent's OWN key (separate brain per agent).
    """
    question = question or "Introduce yourself briefly and ask what I need."
    try:
        async with channel.typing():
            reply, _model = await asyncio.to_thread(
                generate_text, question, agent.system, agent_key=agent.key)
    except GeminiError as exc:
        reply = f"⚠️ {exc}"
    except Exception as exc:
        print(f"[ask] {agent.name} failed ({exc})")
        reply = "⚠️ Ektu pore abar try koro — ami ekhon uttor dite parlam na."
    await send_as_agent(channel, agent, reply)
    return reply


# ---------------------------------------------------------------- join greeting (first-class)

async def greet_member(guild, member, kind="join"):
    """Greet `member` in the agents channel.

    kind="join"        -> member just joined the server (all 6 agents)
    kind="voice"       -> member just joined a voice channel (ONE line)
    kind="replay"      -> !greet command

    ROUND 5: a VOICE join posts ONE short line only. The old code
    posted the header + all six agents' welcome_back texts (7
    messages) on EVERY voice join — text-channel babble on top of
    the spoken greeting. The spoken greeting (one agent, hub
    cooldown) already welcomes the member by voice.
    """
    try:
        channel = await _target_channel(guild)
    except Exception as exc:
        print(f"[greet] no target channel ({exc})")
        return
    if channel is None:
        return
    mention = member.mention
    try:
        if kind == "voice":
            await channel.send(
                f"🎧 {mention} voice channel-e elo! Team ready — naam dhore dako! 👇")
            return
        elif kind == "join":
            await channel.send(
                f"🎉 {mention} server-e elo! **Editz Agents** team tomake welcome janacche 👇")
    except Exception as exc:
        print(f"[greet] header send failed ({exc}) — still greeting")
    for agent in AGENTS:
        text = (agent.greeting if kind != "voice" else agent.welcome_back)
        await send_as_agent(channel, agent, text.format(mention=mention))
        await asyncio.sleep(1.0)


@bot.event
async def on_member_join(member):
    print(f"[join] {member} joined {member.guild.name} — greeting...")
    await greet_member(member.guild, member, kind="join")


@bot.event
async def on_voice_state_update(member, before, after):
    # The bot itself moved / got disconnected -> voice_chat rejoins.
    if member.id == bot.user.id:
        try:
            manager = voice_chat.get_manager(bot)
            if manager is not None:
                await manager.on_bot_voice_state(member, before, after)
        except Exception as exc:
            print(f"[voice] bot voice-state error: {exc}")
        return
    # Only a fresh JOIN (was in no voice channel, now in one).
    if before.channel is None and after.channel is not None:
        print(f"[voice-join] {member} joined voice #{after.channel.name}")
        try:
            voice_hub.note_user_activity(member.guild.id)
        except Exception:
            pass
        # ROUND 5 — hub human presence (for the ambient gate): a
        # human in voice must silence ambient talk even if the
        # channel member list is stale. Bots never count.
        try:
            if not getattr(member, "bot", False):
                voice_hub.note_human_join(member.guild.id, member.id)
        except Exception:
            pass
        manager = voice_chat.get_manager(bot)
        if manager is not None:
            # Live counter: every join event is observable in /health.
            manager.note_voice_event()
        # DAVE ratchet refresh: a member who joins after the bots'
        # last prepare has no decryptor on the bots (their packets
        # fail with NoDecryptorForUser). Refresh every manager's
        # ratchets a few seconds after the join, once the gateway
        # has announced the new member. The watchdog reconciler
        # also does this every 30s; this just makes it fast.
        try:
            _join_guild_id = member.guild.id

            async def _delayed_ratchet_refresh():
                await asyncio.sleep(5)
                voice_chat.refresh_ratchets_for_guild(
                    _join_guild_id, reason="member-join")

            asyncio.create_task(_delayed_ratchet_refresh())
        except Exception:
            pass
        await greet_member(member.guild, member, kind="voice")
        # Spoken greeting — only if the member joined the channel the bot
        # is sitting in, and at most once per user per 10 minutes (no
        # spam on connection flaps). ONE agent greets, rotating, in its
        # OWN voice — the bot stays in General voice, never chases.
        # The greeting goes through the PICKED agent's OWN manager (its
        # own bot, its own voice); when that manager is missing or not
        # in this channel, the Aigent manager greets as today. On
        # failure greet_voice_member posts the greeting as TEXT —
        # the bot never stays silent on a join.
        try:
            if manager is not None:
                picked = manager.pick_greet_agent(member.guild.id)
                target_mgr = voice_hub.get_manager_for(picked.key)
                use_target = False
                if target_mgr is not None:
                    is_in = getattr(target_mgr, "is_in_channel", None)
                    if callable(is_in):
                        try:
                            use_target = bool(is_in(
                                member.guild, after.channel))
                        except Exception:
                            use_target = False
                    else:
                        use_target = True
                if use_target:
                    await target_mgr.greet_voice_member(
                        member.guild, member, after.channel)
                else:
                    await manager.greet_voice_member(
                        member.guild, member, after.channel)
        except Exception as exc:
            print(f"[voice-greet] error: {exc}")
    # A LEAVE (was in a voice channel, now in none) clears the hub
    # human-presence flag, so ambient talk may resume for the guild.
    # ROUND 5 — without this the presence set never empties and
    # ambient would stay off forever after one visit.
    elif before.channel is not None and after.channel is None:
        try:
            if not getattr(member, "bot", False):
                voice_hub.note_human_leave(member.guild.id, member.id)
        except Exception:
            pass


@bot.event
async def on_voice_member_speaking_state(member, ssrc, state):
    """A member started/stopped speaking (voice gateway event).

    Only the START matters here: if the gateway says a user is
    speaking but no audio frames arrive, the receive path is broken —
    the manager re-attaches the sink and says so in text.
    """
    try:
        if member is None or member.bot or member.id == bot.user.id:
            return
        # ROUND 5 — a human speaking refreshes the hub presence
        # stamp, so ambient stays off while they talk even if the
        # join event was missed.
        try:
            voice_hub.note_human_voice_activity(member.guild.id,
                                                member.id)
        except Exception:
            pass
        manager = voice_chat.get_manager(bot)
        if manager is not None:
            # Count EVERY speaking event (start or stop): this proves
            # the voice gateway delivers SPEAKING ops at all. If a user
            # speaks and this counter never moves, the voice gateway
            # path is dead — only a full reconnect can fix it.
            # The SSRC rides along: the event is the second mapping
            # path for (ssrc -> user) — a reconnect wipes the map,
            # and without it every packet from the speaker is
            # dropped as unknown-SSRC before the sink ever sees it.
            manager.note_speaking_event(member.guild.id, member.id, ssrc)
        # state is a SpeakingState bitmask: voice=1 (mic), soundshare=2.
        val = getattr(state, "value", state)
        try:
            val = int(val)
        except Exception:
            val = 0
        if val & 1:
            if manager is not None:
                manager.note_speaking(member.guild.id, member.id, ssrc)
    except Exception as exc:
        print(f"[voice] speaking-state error: {exc}")


@bot.event
async def on_ready():
    print(f"[ready] logged in as {bot.user} (id {bot.user.id})")
    print(f"[ready] in {len(bot.guilds)} server(s)")
    print(f"[ready] per-agent Gemini keys set: "
          f"{count_agent_keys_set()}/6 (shared key fallback when missing)")
    set_health_status(agent_keys_set=count_agent_keys_set())
    await bot.change_presence(activity=discord.Game(
        name="6 agents • naam dhore dako 🎙️"))
    # Aigent's own id belongs in the bot-user set too: the sink's
    # human/bot split uses it as a second opinion (a known bot id is
    # always a bot, even when the resolved user object lacks the flag).
    try:
        voice_chat.register_bot_user("aigent", bot.user.id)
    except Exception as exc:
        print(f"[ready] aigent bot-user register failed: {exc}")
    # Join General voice and stay there. Voice must never break startup
    # or text replies, so this is fully guarded.
    try:
        await voice_chat.start(bot)
        set_health_status(**voice_chat.status())
    except Exception as exc:
        print(f"[voice] start failed (text still works): {exc}")
    # Scheduler loop (due schedules -> post + DM the boss). Guarded.
    try:
        if not getattr(bot, "_scheduler_started", False):
            bot._scheduler_started = True
            asyncio.create_task(scheduler.scheduler_loop(bot))
            print("[schedule] scheduler loop started")
    except Exception as exc:
        print(f"[schedule] loop start failed: {exc}")
    # IG engagement poller (auto-replies when enabled). Guarded.
    try:
        global _IG_POLLER_STARTED
        if not _IG_POLLER_STARTED:
            _IG_POLLER_STARTED = True
            asyncio.create_task(ig_poller_loop(bot))
            print("[ig] poller loop started")
    except Exception as exc:
        print(f"[ig] poller start failed: {exc}")


# ---------------------------------------------------------------- messages: call by name

@bot.event
async def on_message(message):
    if message.author.bot or message.guild is None:
        return  # ignore bots/webhooks + DMs (server bot only)
    if not _in_agents_channel(message):
        return
    text = message.content or ""

    # Reply-to-an-agent routes to that same agent.
    reply_to_name = None
    if message.reference and message.reference.resolved:
        ref = message.reference.resolved
        if isinstance(ref, discord.Message) and ref.webhook_id:
            reply_to_name = re.sub(r"^[^\w]*", "", ref.author.display_name).strip()

    agent = detect_agent(text, reply_to_name=reply_to_name)
    if agent is not None and not text.strip().startswith("!"):
        now = time.time()
        last = _last_call.get(message.author.id, 0)
        if now - last < COOLDOWN_SECONDS:
            await message.channel.send(
                f"⏳ Ektu wait koro {message.author.mention} — {agent.name} "
                "reply likhche…")
            return
        _last_call[message.author.id] = now
        question = clean_question(text, agent)
        try:
            await ask_agent(message.channel, agent, question)
        except Exception as exc:
            # A reply failure must never kill the event loop.
            print(f"[on_message] reply failed ({exc})")
            try:
                await message.channel.send(
                    "⚠️ Ektu pore abar try koro — ami ekhon uttor dite "
                    "parlam na.")
            except Exception:
                pass
        return

    # Calling the BOT itself by name ("Aigent") with no agent name ->
    # same rule as voice (Round 5): never stay silent, and answer
    # conversationally in the user's own language ("Hello boss, ki
    # holo, bolo boss" — their spec), not just the picker prompt.
    # ROUND 6: the text path gets the same conversational greeting the
    # voice path got. Aigent answers it, deterministically — agent
    # bots have no on_message, so there is no first-claimer-wins
    # text path. (The live 2026-12-05 "Visual answered Aigent,
    # hello" was the VOICE turn's text fallback for the spoken
    # "Visual agent, tumi ki acho ekhane?" — not a text-routing bug.)
    if agent is None and voice_chat.addresses_bot(text):
        await message.channel.send(
            f"👋 {voice_chat._greeting_reply(text)}\n"
            + agents_list_text())

    # @-mention the bot with no agent name -> show the team list.
    if bot.user in message.mentions and agent is None:
        await message.channel.send(agents_list_text())

    await bot.process_commands(message)


# ---------------------------------------------------------------- commands

@bot.command(name="agents")
async def cmd_agents(ctx):
    await ctx.send(agents_list_text())


@bot.command(name="voice")
async def cmd_voice(ctx):
    """Live voice diagnostics: connection, listening, frames, turns.

    Proves the LIVE audio path by chat — the /health counters in
    readable form, so the user can see whether the bot actually
    hears and speaks, not just that it is "connected".
    """
    try:
        manager = voice_chat.get_manager(bot)
        st = voice_chat.status() if manager is None else manager.status()
    except Exception as exc:
        await ctx.send(f"⚠️ Voice status pawa gelo na ({exc}).")
        return
    lines = ["🎙️ **Voice status:**"]
    if st.get("voice_connected"):
        lines.append(f"• Connected: ✅ {st.get('voice_channel')}")
    else:
        lines.append("• Connected: ❌ Not in voice")
    lines.append(f"• Listening: {'✅' if st.get('listening') else '❌'}")
    lines.append(
        f"• Audio frames: {st.get('audio_frames_received', 0)} | "
        f"Turns: {st.get('turns_finalized', 0)}")
    lines.append(
        f"• Understand: ✅ {st.get('understand_ok', 0)} / "
        f"❌ {st.get('understand_failed', 0)} | TTS: ✅ "
        f"{st.get('tts_ok', 0)} / ❌ {st.get('tts_failed', 0)}")
    lines.append(
        f"• Replies spoken: {st.get('replies_spoken', 0)} | "
        f"Greetings: {st.get('joins_greeted', 0)} "
        f"(text: {st.get('joins_greeted_text', 0)})")
    # Receive-path proof (full-reconnect fix): where exactly it breaks.
    import time as _time
    now = _time.time()

    def _ago(epoch):
        if not epoch:
            return "never"
        return f"{int(now - epoch)}s ago"

    lines.append(
        f"• UDP at socket: {st.get('udp_packets_seen', 0)} "
        f"(last {_ago(st.get('udp_last_seen_at'))}) | "
        f"Speaking events: {st.get('speaking_events_seen', 0)} | "
        f"silent-speaking: {st.get('receive_silent_speaking', 0)}")
    lines.append(
        f"• Conn: {st.get('conn_state')} | socket reader alive: "
        f"{st.get('socket_reader_alive')} | WS latency: "
        f"{st.get('voice_ws_latency')} | DAVE: "
        f"{st.get('dave_protocol_version')} | mode: {st.get('voice_mode')}")
    lines.append(
        f"• DAVE decrypt: ✅ {st.get('dave_decrypt_ok', 0)} / "
        f"❌ {st.get('dave_decrypt_fail', 0)} | unknown SSRC: "
        f"{st.get('dave_unknown_ssrc', 0)} | classic: "
        f"{st.get('dave_classic_ok', 0)} | decryptor: "
        f"{'DAVE-aware' if st.get('dave_decryptor') else 'classic'}")
    lines.append(
        f"• Reader error: {st.get('reader_error') or 'none'} | "
        f"full reconnects: {st.get('full_reconnects', 0)} | "
        f"self-test: {st.get('voice_selftest')}")
    err = st.get("last_voice_error") or ""
    if err:
        lines.append(f"• Last error: {err} "
                     f"({st.get('last_voice_error_at', '')})")
    # Per-agent bots (multi-client): one line per agent, same counters.
    try:
        agents_st = voice_hub.aggregate_agent_status()
        lines.append("")
        lines.append("🤖 **Agent bots:**")
        for agent in AGENTS:
            st_a = agents_st.get(agent.key, {})
            mark = "✅" if st_a.get("voice_connected") else "❌"
            ch = st_a.get("voice_channel") or "—"
            lines.append(
                f"• {agent.name}: {mark} {ch} | frames "
                f"{st_a.get('audio_frames_received', 0)} | DAVE ✅ "
                f"{st_a.get('dave_decrypt_ok', 0)} / ❌ "
                f"{st_a.get('dave_decrypt_fail', 0)} | turns "
                f"{st_a.get('turns_finalized', 0)}")
    except Exception as exc:
        lines.append(f"• Agent bots status pawa gelo na ({exc}).")
    await ctx.send("\n".join(lines))


@bot.command(name="crosstest")
async def cmd_crosstest(ctx):
    """Live cross-bot hearing test (server owner only).

    The Voice Agent speaks "Research Agent, 5 idea dao" in voice;
    the Research Agent's own bot should hear it and reply by voice.
    Reports whether it was heard and whether it replied, with the
    live frame / DAVE counters as proof.
    """
    if ctx.guild is None or ctx.author.id != ctx.guild.owner_id:
        await ctx.send("only the server owner can run this")
        return
    await ctx.send("🔁 Crosstest cholche — Voice Agent bolche, "
                   "Research Agent shunche kina dekhchi… ⏳")
    result = await voice_hub.run_crosstest(ctx.guild)
    await ctx.send(
        "🔁 **Crosstest result:**\n"
        f"• Heard: {'✅' if result.get('heard') else '❌'}\n"
        f"• Replied: {'✅' if result.get('replied') else '❌'}\n"
        f"• Frames: {result.get('frames', 0)} | DAVE ✅ "
        f"{result.get('dave_ok', 0)} / ❌ {result.get('dave_fail', 0)}")


NEW_SERVER_ID = 1578323384113045545  # "Editz Agents" server


@bot.command(name="invite")
async def cmd_invite(ctx):
    """Permanent invite link for the Editz Agents server (owner only).

    Creates a never-expiring invite (max_age=0, max_uses=0) for the
    server's #general text channel and publishes the URL to /health
    ("server_invite") so it can be verified without opening Discord.
    The bot needs CREATE_INSTANT_INVITE permission in the server —
    without it the command says so plainly instead of failing
    silently.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can create the invite link")
        return
    guild = ctx.guild
    if guild is None or guild.id != NEW_SERVER_ID:
        await ctx.send("⚠️ Ei command-ta 'Editz Agents' server-e chalao — "
                       "onno server-er invite hobe na.")
        return
    channel = None
    try:
        for ch in (getattr(guild, "text_channels", None) or []):
            if getattr(ch, "name", "") == "general":
                channel = ch
                break
    except Exception:
        channel = None
    if channel is None:
        channel = ctx.channel
    try:
        invite = await channel.create_invite(max_age=0, max_uses=0,
                                             unique=True,
                                             reason="Editz Agents invite")
        url = str(invite.url)
    except Exception as exc:
        await ctx.send(f"⚠️ Invite banate parlam na ({exc}) — bot-er "
                       "CREATE_INSTANT_INVITE permission lagbe.")
        return
    try:
        from keepalive import set_status as _set_invite_status
        _set_invite_status(server_invite=url)
    except Exception:
        pass
    await ctx.send(f"🔗 **Editz Agents server invite (permanent):**\n{url}")


@bot.command(name="help")
async def cmd_help(ctx):
    await ctx.send(
        "**Editz Agents — Discord**\n\n"
        "👉 Agent-ke **naam dhore dako**, sei agent-i uttor dibe:\n"
        "`Research Agent, fitness niche-e 5-ta reel idea dao`\n"
        "`Script Agent, ei idea-ta 25 sec script koro`\n"
        "`Voice Agent, script-ta voice-ready koro`\n"
        "`Visual Agent, perfume-er Flow prompt dao`\n"
        "`Editor Agent, edit plan + export settings dao`\n"
        "`DM Agent, STYLE keyword-er DM setup likho`\n\n"
        "Commands:\n"
        "`!agents` — 6 agent-er list\n"
        "`!reel <topic>` — full One-Reel Flow (6 agents, ekbar-e)\n"
        "`!viral <niche>` — viral-topic research (Research Agent)\n"
        "`!caption <topic>` — title/description/hashtags/captions\n"
        "`!music <mood>` — Short-er music suggestion (Editor Agent)\n"
        "`!upload` — video upload (YouTube/Instagram/Facebook, "
        "confirm kore tobei upload hobe)\n"
        "`!mux` — video + audio file mix kore dao (2-ta attach koro)\n"
        "`!schedule <time> <task>` — schedule koro (jemon: "
        "`!schedule tomorrow 10:00 Research Agent, 5 idea dao`)\n"
        "`!schedule list` — pending schedules\n"
        "`!schedule cancel <id>` — cancel koro\n"
        "`!greet` — team greeting abar\n"
        "`!crosstest` — Voice Agent Research Agent-ke voice-e dakle se "
        "shune kina test (server owner only)\n"
        "`!trending` — YouTube Trending (India) ekhon ki cholche\n"
        "`!ytedit <video-id|last-upload> [title=...] [description=...] "
        "[tags=...] [privacy=...]` — upload-er pore video edit koro\n"
        "`!ytthumb <video-id|last-upload>` + image attach — thumbnail "
        "bodlao\n"
        "`!igcomments` — IG post-er comment dekho + reply koro\n"
        "`!igautoreply on/off` — IG comment auto-reply\n"
        "`!igdm` — IG DM dekho + reply koro\n"
        "`!igdmautoreply on/off` — IG DM auto-reply\n"
        "`!igedit` — IG profile pic/bio/caption kibhabe edit korbe "
        "(app-e korte hoy)\n"
        "`!makevideo <topic>` — Editor Agent video banabe: script + "
        "voiceover + visuals + captions, tarpor upload confirm\n"
        "`!help` — ei help-ta\n\n"
        "Upload-e sudhu confirm-er porei hoy — video attach kore "
        "`!upload youtube <title>` likho, package dekhe "
        "`!upload confirm <id>` likho. Token na thakle bot plainly "
        "bolbe 'not connected yet'. 🎉"
    )


@bot.command(name="schedule")
async def cmd_schedule(ctx, *, args: str = ""):
    """Schedule work: `!schedule tomorrow 10:00 <task>`.

    At that time the assigned agent prepares the result, posts it in
    the channel, and DMs the boss. `!schedule list` / `!schedule cancel
    <id>` manage pending schedules. Honest limit: the bot never
    auto-uploads to Instagram/Facebook/YouTube — it prepares + posts
    in Discord and reminds the boss; the upload is theirs to do.
    """
    args = (args or "").strip()
    low = args.lower()
    if low in ("list", "show", ""):
        pending = scheduler.list_pending(ctx.guild.id if ctx.guild else None)
        if not pending:
            await ctx.send("📅 Kono pending schedule nei. "
                           "Banao: `!schedule tomorrow 10:00 <task>`")
            return
        lines = ["📅 **Pending schedules:**"]
        for e in pending:
            lines.append(f"• `{e['id']}` — {scheduler.format_run_at(e)} — "
                         f"{e.get('agent_key', '?')} — {e.get('task', '')[:80]}")
        await ctx.send("\n".join(lines))
        return
    if low.startswith("cancel "):
        sid = args.split(None, 1)[1].strip()
        ok = scheduler.cancel_schedule(sid, user_id=ctx.author.id)
        await ctx.send("✅ Schedule cancel kore dilam." if ok else
                       "⚠️ Oi id-r kono pending schedule pelam na.")
        return
    run_at, task = scheduler.parse_time_spec(args)
    if run_at is None or not task:
        await ctx.send(
            "⏰ Time-ta bujhlam na — jemon:\n"
            "`!schedule tomorrow 10:00 Research Agent, 5 idea dao`\n"
            "`!schedule in 30m Script Agent, script likho`\n"
            "`!schedule 18:30 Visual Agent, Flow prompt dao`")
        return
    agent = detect_agent(task) or BY_KEY["research"]
    entry = scheduler.add_schedule(
        ctx.guild.id if ctx.guild else 0, ctx.channel.id, ctx.author.id,
        agent.key, task, run_at)
    await ctx.send(
        f"✅ Schedule kore dilam — **{scheduler.format_run_at(entry)}** "
        f"`{agent.name}` kaj-ta prepare kore ei channel-e post korbe, "
        f"ar tomake DM korbe. (id: `{entry['id']}`)\n"
        "Mone rakho: upload/post-ta tumi korbe — ami auto-upload kori na.")


@bot.command(name="greet")
async def cmd_greet(ctx):
    await greet_member(ctx.guild, ctx.author, kind="replay")


@bot.command(name="reel")
async def cmd_reel(ctx, *, topic: str = ""):
    if not topic.strip():
        await ctx.send("Topic dao — jemon: `!reel fitness tips`")
        return
    await ctx.send(f"🎬 **Ek Reel Banao** — topic: **{topic}**\n"
                   "6 agents ek-ek kore kaj korche… ⏳")
    prev = ""
    for key, template in REEL_CHAIN:
        agent = BY_KEY[key]
        prompt = template.format(topic=topic, prev=prev)
        prev = await ask_agent(ctx.channel, agent, prompt)
        await asyncio.sleep(0.5)
    await ctx.send("✅ Reel ready! Uporer 6-ta step check kore post koro. "
                   "(Auto-post hoy na — post tumi korbe.)")
    # SURPRISE-A: daily work log — only real completed work.
    try:
        worklog.log_work("dm", f"reel chain: {topic}", "6 steps done")
    except Exception:
        pass


@bot.command(name="viral")
async def cmd_viral(ctx, *, niche: str = ""):
    """Viral-topic research: `!viral <niche>` (Research Agent)."""
    niche = (niche or "").strip()
    if not niche:
        await ctx.send("Niche dao — jemon: `!viral fitness`")
        return
    # REAL trending titles first — never invent live trend data.
    trend_ctx = ""
    try:
        _items = await asyncio.to_thread(
            social.fetch_youtube_trending_in, 10)
        if _items:
            trend_ctx = social.format_trending(_items) + "\n\n"
    except Exception as exc:
        print(f"[viral] trending fetch failed: {exc}")
    await ask_agent(ctx.channel, BY_KEY["research"],
                    trend_ctx + VIRAL_BRIEF.format(topic=niche))


@bot.command(name="caption")
async def cmd_caption(ctx, *, topic: str = ""):
    """Ready-to-post captions: `!caption <topic>` (Script Agent)."""
    topic = (topic or "").strip()
    if not topic:
        await ctx.send("Topic dao — jemon: `!caption fitness tips`")
        return
    await ask_agent(ctx.channel, BY_KEY["script"],
                    CAPTION_BRIEF.format(topic=topic))


@bot.command(name="music")
async def cmd_music(ctx, *, mood: str = ""):
    """Music suggestion: `!music <mood/topic>` (Editor Agent)."""
    mood = (mood or "").strip()
    if not mood:
        await ctx.send("Mood/topic dao — jemon: `!music motivational`")
        return
    await ask_agent(ctx.channel, BY_KEY["editor"],
                    MUSIC_BRIEF.format(topic=mood))


@bot.command(name="mux")
async def cmd_mux(ctx):
    """Mix a user-supplied video + audio file into one video.

    Attach exactly 2 files: a video and an audio file. The bot muxes
    them with ffmpeg and sends the result back (<= 25 MB). The bot
    NEVER downloads audio from YouTube — both files must come from
    the user.
    """
    atts = list(getattr(ctx.message, "attachments", []) or [])
    video = next((a for a in atts if social.is_video_attachment(a)), None)
    audio = next((a for a in atts if social.is_audio_attachment(a)), None)
    if video is None or audio is None:
        await ctx.send(
            "🎵 2-ta file attach koro: **ekta video + ekta audio** — "
            "jemon: `!mux` (video.mp4 + song.mp3 attach kore). "
            "Ami ffmpeg diye mix kore file-ta ferot debo.")
        return
    if (video.size or 0) > social.MAX_UPLOAD_BYTES or \
            (audio.size or 0) > social.MAX_UPLOAD_BYTES:
        await ctx.send("⚠️ File-ta beshi boro — 100 MB-er niche file dao.")
        return
    await ctx.send("🎵 Music mix korchi… ⏳")
    try:
        video_bytes = await video.read()
        audio_bytes = await audio.read()
    except Exception as exc:
        await ctx.send(f"⚠️ File download korte parlam na ({exc}).")
        return
    try:
        out, err = await asyncio.to_thread(
            social.mux_video_audio, video_bytes, audio_bytes)
    except Exception as exc:
        await ctx.send(f"⚠️ Music mix korte parlam na ({exc}).")
        return
    if out is None:
        await ctx.send(f"⚠️ {err}")
        return
    await ctx.send(
        "✅ Music mix ready! Video + audio ek kore dilam — "
        "CapCut/Shorts editor-eo eki kaj kora jay.",
        file=discord.File(io.BytesIO(out), filename="muxed.mp4"))


@bot.command(name="upload")
async def cmd_upload(ctx, *, args: str = ""):
    """Upload a video — confirm-gated, never automatic.

    `!upload` -> connection status + usage
    `!upload youtube|instagram|facebook|all <title>` (+ video attachment)
        -> Script Agent writes the title/description/tags package,
           bot shows it and waits for `!upload confirm <id>`
    `!upload confirm <id>` -> upload to the chosen platforms
    `!upload cancel <id>` -> drop the pending upload
    """
    args = (args or "").strip()
    low = args.lower()
    status = social.platform_status()

    def _status_lines():
        lines = ["📤 **Upload status:**"]
        for p in ("youtube", "instagram", "facebook"):
            mark = "✅ Connected" if status[p] else "❌ Not connected yet"
            lines.append(f"• {social.DISPLAY[p]}: {mark}")
        return "\n".join(lines)

    if low in ("", "status", "help"):
        await ctx.send(
            _status_lines() + "\n\n"
            "Upload korte: video attach kore likho\n"
            "`!upload youtube <title>` / `!upload instagram <title>` /\n"
            "`!upload facebook <title>` / `!upload all <title>`\n"
            "Tarpor ami title/description/tags baniye dekhiye debo — "
            "tumi `!upload confirm <id>` likhle tobei upload hobe. "
            "Confirm chara kichu upload hoy na.")
        return
    if low.startswith("cancel "):
        sid = args.split(None, 1)[1].strip()
        entry = _pending_uploads.get(sid)
        if entry is None or entry.get("user_id") != ctx.author.id:
            await ctx.send("⚠️ Oi id-r kono pending upload pelam na.")
            return
        del _pending_uploads[sid]
        await ctx.send("✅ Pending upload cancel kore dilam.")
        return
    if low.startswith("confirm "):
        sid = args.split(None, 1)[1].strip()
        entry = _pending_uploads.pop(sid, None)
        if entry is None or entry.get("user_id") != ctx.author.id:
            await ctx.send("⚠️ Oi id-r kono pending upload pelam na.")
            return
        if time.time() - entry.get("created_at", 0) > UPLOAD_CONFIRM_TTL:
            await ctx.send("⏰ Confirm-er time sesh (10 min) — "
                           "`!upload` diye abar banao.")
            return
        await ctx.send(
            f"📤 Upload korchi — {', '.join(social.DISPLAY[p] for p in entry['platforms'])}… ⏳")
        try:
            results = await asyncio.to_thread(
                social.run_uploads,
                entry["platforms"], entry["video_bytes"], entry["title"],
                entry["description"], entry["tags"],
                entry["content_type"], entry["description"],
                entry["filename"])
        except Exception as exc:
            results = [{"platform": p, "error": f"Upload error: {exc}"}
                       for p in entry["platforms"]]
        summary = social.format_upload_results(results)
        await ctx.send(f"**Upload result — {entry['title']}**\n{summary}")
        # SURPRISE-A: daily work log — only real completed work.
        try:
            worklog.log_work(
                "dm", f"upload {entry['title']} → "
                f"{', '.join(entry['platforms'])}",
                (summary.splitlines()[0][:120] if summary else "done"))
        except Exception:
            pass
        try:
            await dm_boss(ctx.author,
                          f"📤 Upload done — {entry['title']}:\n{summary}",
                          fallback_channel=ctx.channel)
        except Exception:
            pass
        return
    parsed = social.parse_upload_command(args)
    if parsed is None:
        await ctx.send(
            "Usage: video attach kore likho\n"
            "`!upload youtube <title>` / `!upload instagram <title>` /\n"
            "`!upload facebook <title>` / `!upload all <title>`")
        return
    missing = social.missing_platforms(parsed["platforms"])
    if missing:
        names = ", ".join(social.DISPLAY[p] for p in missing)
        await ctx.send(
            f"⚠️ {names} not connected yet — token setup ekhono complete "
            "hoy ni. Setup hoye gele abar try koro.")
        return
    atts = list(getattr(ctx.message, "attachments", []) or [])
    video = next((a for a in atts if social.is_video_attachment(a)), None)
    if video is None:
        await ctx.send(
            "🎬 Video file attach koro — `!upload "
            f"{parsed['platforms'][0]} {parsed['title']}` (video attach kore).")
        return
    if (video.size or 0) > social.MAX_UPLOAD_BYTES:
        await ctx.send("⚠️ Video-ta beshi boro — 100 MB-er niche file dao.")
        return
    await ctx.send("📝 Title/description/tags banacchi… ⏳")
    try:
        video_bytes = await video.read()
    except Exception as exc:
        await ctx.send(f"⚠️ Video download korte parlam na ({exc}).")
        return
    package = ""
    try:
        package, _m = await asyncio.to_thread(
            generate_text,
            CAPTION_BRIEF.format(topic=parsed["title"]),
            BY_KEY["script"].system, agent_key="script")
    except Exception as exc:
        print(f"[upload] caption package failed ({exc}) — title only")
        package = ""
    tags = _extract_tags(package)
    description = package.strip()[:5000]
    # --- SURPRISE-B: platform-tuned packages (crosspost) ---
    # YouTube gets the full tuned description; Instagram/Facebook keep
    # theirs in the entry for the preview. A tune failure falls back
    # to the shared package — never blocks the upload prep.
    packages = {}
    try:
        def _tune_generate(prompt):
            return generate_text(prompt, BY_KEY["script"].system,
                                 agent_key="script")
        packages, _missing = await asyncio.to_thread(
            crosspost.tune_package, parsed["title"], description, tags,
            _tune_generate)
    except Exception as exc:
        print(f"[upload] tune_package failed ({exc}) — shared package")
        packages = {}
    if "youtube" in parsed["platforms"] and packages.get("youtube"):
        description = packages["youtube"].get("description") or description
        tags = packages["youtube"].get("hashtags") or tags
    entry_id = os.urandom(4).hex()
    _pending_uploads[entry_id] = {
        "user_id": ctx.author.id,
        "guild_id": ctx.guild.id if ctx.guild else 0,
        "channel_id": ctx.channel.id,
        "platforms": parsed["platforms"],
        "title": parsed["title"],
        "description": description,
        "tags": tags,
        "packages": packages,
        "video_bytes": video_bytes,
        "filename": video.filename or "video.mp4",
        "content_type": video.content_type or "video/mp4",
        "created_at": time.time(),
    }
    plat_names = ", ".join(social.DISPLAY[p] for p in parsed["platforms"])
    preview = description[:500] + ("…" if len(description) > 500 else "")
    tuned_line = ""
    if packages.get("instagram") and "instagram" in parsed["platforms"]:
        _ig = packages["instagram"].get("description", "")[:200]
        tuned_line = f"\nIG caption (tuned): {_ig}"
    await ctx.send(
        f"📤 **Upload ready to confirm** (id: `{entry_id}`)\n"
        f"Platform: {plat_names}\n"
        f"Title: {parsed['title']}\n"
        f"File: {video.filename or 'video'} "
        f"({len(video_bytes) // 1024} KB)\n"
        f"Description/tags:\n{preview if preview else '(title only)'}"
        f"{tuned_line}\n\n"
        f"Confirm korte likho: `!upload confirm {entry_id}`\n"
        f"Cancel korte: `!upload cancel {entry_id}` (10 min-er modhye)")


# ---------------------------------------------------------------- trending / YouTube edit / Instagram engagement / video maker

def _is_owner(ctx):
    """Server owner only (same gate as !crosstest)."""
    return ctx.guild is not None and ctx.author.id == ctx.guild.owner_id


# --- SURPRISE-A: helpers ---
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


# --- SURPRISE-B: _yt_videos_list helper ---
def _yt_videos_list(video_id):
    """YouTube videos.list (snippet,status) — ekta video-r jonno.

    Thin alias: the real fetch lives in social.fetch_youtube_video_meta
    (Surprise-B integration moved it there so !ytedit reuses it too).
    Returns videos.list-er reply dict. Raises social.UploadError.
    """
    return social.fetch_youtube_video_meta(video_id)


def _resolve_video_id(video_id):
    """'last' / 'last-upload' -> the last uploaded YouTube video id."""
    if (video_id or "").strip().lower() in ("last", "last-upload", ""):
        return social.last_youtube_upload()
    return (video_id or "").strip()


async def _draft_ig_reply(context_text):
    """Gemini-drafted reply in the creator's style (DM Agent's key).

    Returns "" on failure — the caller then asks for custom text.
    """
    system = ("You are the creator (Murshid) replying to a fan on "
              "Instagram. Reply in warm Hinglish/Bangla, 1-2 short "
              "sentences, natural and human, no hashtags, no robotic "
              "phrasing, no fake promises.")
    try:
        text, _m = await asyncio.to_thread(
            generate_text, context_text, system, agent_key="dm")
        return (text or "").strip()[:500]
    except Exception as exc:
        print(f"[ig] draft failed: {exc}")
        return ""


@bot.command(name="trending")
async def cmd_trending(ctx):
    """Real YouTube Trending (India), top 10 — Research Agent's source."""
    await ctx.send("🔥 YouTube Trending (India) dekhchi… ⏳")
    try:
        items = await asyncio.to_thread(social.fetch_youtube_trending_in,
                                        10)
    except Exception as exc:
        await ctx.send(f"⚠️ Trending ante parlam na: {exc}")
        return
    if not items:
        await ctx.send("⚠️ Trending list khali elo — YouTube API kichu "
                       "dilo na.")
        return
    await ctx.send(social.format_trending(items))


@bot.command(name="ytedit")
async def cmd_ytedit(ctx, *, args: str = ""):
    """Edit an uploaded YouTube video (owner only).

    `!ytedit <video-id|last-upload> [title=...] [description=...]
    [tags=a,b] [privacy=public|unlisted|private]`
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can edit YouTube videos")
        return
    parsed = social.parse_ytedit_args(args or "")
    if parsed is None or not any([parsed.get("title"),
                                  parsed.get("description"),
                                  parsed.get("tags") is not None,
                                  parsed.get("privacy")]):
        await ctx.send(
            "Usage: `!ytedit <video-id|last-upload> [title=...] "
            "[description=...] [tags=a,b] [privacy=public|unlisted|"
            "private]`")
        return
    await ctx.send("✏️ YouTube video edit korchi… ⏳")
    try:
        result = await asyncio.to_thread(
            social.edit_youtube_video, parsed["video_id"],
            parsed.get("title"), parsed.get("description"),
            parsed.get("tags"), parsed.get("privacy"))
    except Exception as exc:
        await ctx.send(f"⚠️ Edit holo na: {exc}")
        return
    await ctx.send(f"✅ YouTube edit done — {result.get('title', '')}\n"
                   f"{result.get('url', '')}")


@bot.command(name="ytthumb")
async def cmd_ytthumb(ctx, *, args: str = ""):
    """Change a YouTube thumbnail (owner only).

    `!ytthumb <video-id|last-upload>` + image attachment (JPG/PNG).
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can change YouTube "
                       "thumbnails")
        return
    raw_id = (args or "").strip().split(None, 1)[0] if (args or "").strip() \
        else ""
    video_id = _resolve_video_id(raw_id)
    if not video_id:
        await ctx.send("Usage: image attach kore likho "
                       "`!ytthumb <video-id|last-upload>`")
        return
    atts = list(getattr(ctx.message, "attachments", []) or [])
    image = next((a for a in atts
                  if (a.content_type or "").startswith("image/")
                  or (a.filename or "").lower().endswith(
                      (".jpg", ".jpeg", ".png"))), None)
    if image is None:
        await ctx.send("🖼️ Thumbnail image attach koro (JPG/PNG) — "
                       "`!ytthumb <video-id>` (image attach kore).")
        return
    try:
        image_bytes = await image.read()
    except Exception as exc:
        await ctx.send(f"⚠️ Image download korte parlam na ({exc}).")
        return
    await ctx.send("🖼️ Thumbnail bodlacchi… ⏳")
    try:
        result = await asyncio.to_thread(
            social.set_youtube_thumbnail, video_id, image_bytes,
            image.content_type or "image/jpeg")
    except Exception as exc:
        await ctx.send(f"⚠️ Thumbnail bodlano holo na: {exc}")
        return
    await ctx.send("✅ Thumbnail bodle geche — "
                   f"{result.get('thumbnail_url') or result.get('video_id', '')}")


@bot.command(name="igcomments")
async def cmd_igcomments(ctx, *, args: str = ""):
    """Review + reply to Instagram comments.

    `!igcomments` -> list fresh comments with Gemini drafts.
    `!igcomments reply <n> [custom text]` -> post the draft (or text).
    """
    args = (args or "").strip()
    if args.lower().startswith("reply "):
        rest = args[6:].strip()
        parts = rest.split(None, 1)
        try:
            n = int(parts[0])
        except (ValueError, IndexError):
            await ctx.send("Usage: `!igcomments reply <number> [custom text]`")
            return
        entry = next((e for e in _ig_pending_comments if e["n"] == n),
                     None)
        if entry is None:
            await ctx.send("⚠️ Oi number-er kono pending comment pelam na — "
                           "`!igcomments` diye list dekho.")
            return
        message = parts[1].strip() if len(parts) > 1 \
            else entry.get("draft", "")
        if not message:
            await ctx.send("⚠️ Reply text nei — custom text dao: "
                           "`!igcomments reply <number> <text>`")
            return
        try:
            await asyncio.to_thread(social.reply_ig_comment,
                                    entry["comment_id"], message)
        except Exception as exc:
            await ctx.send(f"⚠️ Reply pathate parlam na: {exc}")
            return
        _ig_replied_comments.add(entry["comment_id"])
        _ig_pending_comments[:] = [e for e in _ig_pending_comments
                                   if e["n"] != n]
        await ctx.send(f"✅ Reply pathiye dilam — @{entry['username']}: "
                       f"{message[:200]}")
        return
    await ctx.send("💬 IG comment dekhchi… ⏳")
    try:
        comments = await asyncio.to_thread(social.list_ig_comments, 5, 10)
    except Exception as exc:
        await ctx.send(f"⚠️ Comment ante parlam na: {exc}")
        return
    fresh = [c for c in comments
             if c["comment_id"] not in _ig_replied_comments
             and not c.get("replied")]
    if not fresh:
        await ctx.send("✅ Notun kono comment nei — sob reply kora hoye "
                       "geche (ba comment khali).")
        return
    _ig_pending_comments.clear()
    lines = ["💬 **Instagram comments — reply korte:**"]
    for i, c in enumerate(fresh[:5], 1):
        draft = await _draft_ig_reply(
            f"Instagram comment from @{c['username']}: \"{c['text']}\" — "
            f"reply in the creator's voice.")
        _ig_pending_comments.append(
            {"n": i, "comment_id": c["comment_id"],
             "username": c["username"], "text": c["text"], "draft": draft})
        lines.append(f"\n**{i}. @{c['username']}:** {c['text'][:200]}")
        lines.append(f"   Draft: {draft or '(draft holo na — custom text dao)'}")
    lines.append("\nReply korte: `!igcomments reply <number>` (draft) ba "
                 "`!igcomments reply <number> <custom text>`")
    lines.append("Auto-reply chalu korte: `!igautoreply on`")
    await ctx.send("\n".join(lines))


@bot.command(name="igautoreply")
async def cmd_igautoreply(ctx, *, args: str = ""):
    """`!igautoreply on/off` — auto-reply to new IG comments."""
    val = (args or "").strip().lower()
    if val == "on":
        _IG_AUTO["comments"] = True
        await ctx.send("✅ IG comment auto-reply ON — notun comment-e "
                       "Gemini-drafted reply nije theke jabe. Bondho "
                       "korte: `!igautoreply off`")
    elif val == "off":
        _IG_AUTO["comments"] = False
        await ctx.send("✅ IG comment auto-reply OFF — ekhon sudhu "
                       "`!igcomments` diye review kore reply koro.")
    else:
        await ctx.send(f"IG comment auto-reply ekhon "
                       f"{'ON' if _IG_AUTO['comments'] else 'OFF'} — "
                       f"chalu/bondho korte: `!igautoreply on/off`")


@bot.command(name="igdm")
async def cmd_igdm(ctx, *, args: str = ""):
    """Review + reply to Instagram DMs.

    `!igdm` -> list unread conversations with Gemini drafts.
    `!igdm reply <n> [custom text]` -> send the draft (or text).
    Replies only work inside the 24-hour window after the user's last
    message — outside it the API refuses and the bot says so plainly.
    """
    args = (args or "").strip()
    if args.lower().startswith("reply "):
        rest = args[6:].strip()
        parts = rest.split(None, 1)
        try:
            n = int(parts[0])
        except (ValueError, IndexError):
            await ctx.send("Usage: `!igdm reply <number> [custom text]`")
            return
        entry = next((e for e in _ig_pending_dms if e["n"] == n), None)
        if entry is None:
            await ctx.send("⚠️ Oi number-er kono pending DM pelam na — "
                           "`!igdm` diye list dekho.")
            return
        message = parts[1].strip() if len(parts) > 1 \
            else entry.get("draft", "")
        if not message:
            await ctx.send("⚠️ Reply text nei — custom text dao: "
                           "`!igdm reply <number> <text>`")
            return
        try:
            await asyncio.to_thread(social.send_ig_dm, entry["psid"],
                                    message)
        except Exception as exc:
            await ctx.send(f"⚠️ DM pathate parlam na: {exc}")
            return
        _ig_replied_dms.add(entry["conv_id"])
        _ig_pending_dms[:] = [e for e in _ig_pending_dms if e["n"] != n]
        await ctx.send(f"✅ DM pathiye dilam — {entry['name']}: "
                       f"{message[:200]}")
        return
    await ctx.send("📩 IG DM dekhchi… ⏳")
    try:
        convs = await asyncio.to_thread(social.list_ig_conversations, 10)
    except Exception as exc:
        await ctx.send(f"⚠️ DM ante parlam na: {exc}")
        return
    unread = [c for c in convs
              if c.get("unread_count")
              and c["conversation_id"] not in _ig_replied_dms]
    if not unread:
        await ctx.send("✅ Notun kono unread DM nei.")
        return
    _ig_pending_dms.clear()
    lines = ["📩 **Instagram DMs — reply korte:**"]
    for i, c in enumerate(unread[:5], 1):
        draft = await _draft_ig_reply(
            f"Instagram DM from {c.get('name', '')}: "
            f"\"{c.get('last_message', '')}\" — reply in the creator's voice.")
        _ig_pending_dms.append(
            {"n": i, "conv_id": c["conversation_id"],
             "psid": c["psid"], "name": c.get("name", "?"),
             "last_message": c.get("last_message", ""), "draft": draft})
        lines.append(f"\n**{i}. {c.get('name', '?')}:** "
                     f"{c.get('last_message', '')[:200]}")
        lines.append(f"   Draft: {draft or '(draft holo na — custom text dao)'}")
    lines.append("\nReply korte: `!igdm reply <number>` (draft) ba "
                 "`!igdm reply <number> <custom text>`")
    lines.append("Auto-reply chalu korte: `!igdmautoreply on`")
    await ctx.send("\n".join(lines))


@bot.command(name="igdmautoreply")
async def cmd_igdmautoreply(ctx, *, args: str = ""):
    """`!igdmautoreply on/off` — auto-reply to new IG DMs."""
    val = (args or "").strip().lower()
    if val == "on":
        _IG_AUTO["dm"] = True
        await ctx.send("✅ IG DM auto-reply ON — notun DM-e Gemini-drafted "
                       "reply nije theke jabe (24h window-er modhye). "
                       "Bondho korte: `!igdmautoreply off`")
    elif val == "off":
        _IG_AUTO["dm"] = False
        await ctx.send("✅ IG DM auto-reply OFF — ekhon sudhu `!igdm` diye "
                       "review kore reply koro.")
    else:
        await ctx.send(f"IG DM auto-reply ekhon "
                       f"{'ON' if _IG_AUTO['dm'] else 'OFF'} — "
                       f"chalu/bondho korte: `!igdmautoreply on/off`")


@bot.command(name="igedit")
async def cmd_igedit(ctx):
    """Instagram profile/bio/caption editing — NOT possible via API.

    The bot only guides the user to do it in the IG app (plain truth).
    """
    await ctx.send(
        "📸 **Instagram profile / caption edit — API diye hoy na.**\n\n"
        "• **Profile pic / bio:** Instagram app-e giye Profile → Edit "
        "Profile theke bodlao — Graph API-te ei endpoint nei, bot korte "
        "pare na.\n"
        "• **Post-er caption (publish-er pore):** API diye bodlano jay na "
        "— Instagram app-e post-ta khulo → ••• → Edit, ba delete kore "
        "abar upload koro.\n\n"
        "Bot ja pare: comment/DM reply (`!igcomments`, `!igdm`), video "
        "upload (`!upload instagram`), ar caption package banano "
        "(`!caption`).")


async def ig_poller_loop(bot):
    """Every 15 min: auto-reply to new IG comments/DMs when enabled.

    Never raises — a failed tick is logged and the loop continues.
    """
    await asyncio.sleep(60)  # let startup settle
    while True:
        try:
            if _IG_AUTO.get("comments"):
                try:
                    comments = await asyncio.to_thread(
                        social.list_ig_comments, 5, 10)
                except Exception as exc:
                    print(f"[ig-poller] comments fetch failed: {exc}")
                    comments = []
                for c in comments:
                    if (c["comment_id"] in _ig_replied_comments
                            or c.get("replied")):
                        continue
                    draft = await _draft_ig_reply(
                        f"Instagram comment from @{c['username']}: "
                        f"\"{c['text']}\"")
                    if not draft:
                        continue
                    try:
                        await asyncio.to_thread(
                            social.reply_ig_comment, c["comment_id"], draft)
                        _ig_replied_comments.add(c["comment_id"])
                        print(f"[ig-poller] auto-replied @{c['username']}")
                    except Exception as exc:
                        print(f"[ig-poller] auto-reply failed: {exc}")
            if _IG_AUTO.get("dm"):
                try:
                    convs = await asyncio.to_thread(
                        social.list_ig_conversations, 10)
                except Exception as exc:
                    print(f"[ig-poller] dm fetch failed: {exc}")
                    convs = []
                for cv in convs:
                    if not cv.get("unread_count"):
                        continue
                    if cv["conversation_id"] in _ig_replied_dms:
                        continue
                    draft = await _draft_ig_reply(
                        f"Instagram DM from {cv.get('name', '')}: "
                        f"\"{cv.get('last_message', '')}\"")
                    if not draft:
                        continue
                    try:
                        await asyncio.to_thread(
                            social.send_ig_dm, cv["psid"], draft)
                        _ig_replied_dms.add(cv["conversation_id"])
                        print(f"[ig-poller] auto-replied DM "
                              f"{cv.get('name', '')}")
                    except Exception as exc:
                        print(f"[ig-poller] auto-dm failed: {exc}")
        except Exception as exc:
            print(f"[ig-poller] tick failed: {exc}")
        await asyncio.sleep(IG_POLLER_INTERVAL)


# ---------------------------------------------------------------- Surprise Brain commands (Part A + B)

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


# --- SURPRISE-B: !autopost ---
@bot.command(name="autopost")
async def cmd_autopost(ctx, *, args: str = ""):
    """`!autopost on|off|status` (owner only).

    Auto-post SUDHU bot-er nijer banano ORIGINAL video ba
    permission-checked + EDIT kora CC video — third-party raw
    content kokhono na. Daily cap 5. Default OFF.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can change autopost")
        return
    low = (args or "").strip().lower()
    if low == "on":
        autopost.enable_autopost(AUTOPOST_STATE_PATH)
        await ctx.send("🤖 Auto-post ON holo — dine max 5-ta, shudhu "
                       "bot-er nijer banano / permission-checked CC video.")
    elif low == "off":
        # KILL-SWITCH — off korlei ar kono auto-post hobe na.
        autopost.disable_autopost(AUTOPOST_STATE_PATH)
        await ctx.send("⛔ Auto-post OFF holo (kill-switch).")
    else:  # status (ba khali)
        state = autopost.load_state(AUTOPOST_STATE_PATH)
        await ctx.send(autopost.format_status(state))


# --- SURPRISE-B: !reuse ---
@bot.command(name="reuse")
async def cmd_reuse(ctx, *, args: str = ""):
    """`!reuse <youtube-video-id-or-url>` (owner only).

    Permission check kore: Creative Commons holei download + edit-er
    prostuti; standard license hole SKIP. Instagram kokhono na.
    Download-er age `!reuseconfirm <id>` lagbe — raw copy kokhono
    re-post hobe na, age edit (cuts/captions/voiceover/thumbnail).
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can reuse videos")
        return
    text = (args or "").strip()
    if not text:
        await ctx.send("`!reuse <youtube-video-id-or-url>` likho — "
                       "shudhu Creative Commons video re-use kora jay.")
        return
    if "instagram.com" in text.lower() or "instagr.am" in text.lower():
        await ctx.send(reuse.refuse_instagram())
        return
    m = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", text)
    video_id = m.group(1) if m else text.split()[0]
    try:
        permission = reuse.check_permission(video_id, _yt_videos_list)
    except Exception as exc:
        await ctx.send(f"❌ License check korte parlam na ({exc}) — skip.")
        return
    reuse.log_decision(video_id, {
        "license": permission.get("license", ""),
        "downloaded": False,
        "why": permission.get("reason", ""),
    }, log_path=REUSE_LOG_PATH)
    if not permission.get("allowed"):
        await ctx.send(f"⛔ Re-use kora jabe na: {permission['reason']}")
        return
    entry_id = secrets.token_hex(4)
    PENDING_REUSE[entry_id] = {
        "video_id": video_id, "permission": permission,
        "title": permission.get("creator_name", ""),
        "created_at": time.time(),
    }
    await ctx.send(
        f"✅ CC permission ache ({permission['license']}) — "
        f"creator: {permission.get('creator_name', '')}\n"
        f"Attribution lagbe:\n{reuse.build_attribution(permission)}\n\n"
        f"Download + edit korte: `!reuseconfirm {entry_id}`\n"
        "Raw copy kokhono post hobe na — age cuts/captions/voiceover "
        "diye edit kora hobe.")


# --- SURPRISE-B: !reuseconfirm ---
@bot.command(name="reuseconfirm")
async def cmd_reuseconfirm(ctx, *, args: str = ""):
    """`!reuseconfirm <id>` — CC video download + edit-er jonno ready koro."""
    if not _is_owner(ctx):
        await ctx.send("only the server owner can confirm reuse")
        return
    entry_id = (args or "").strip().split()[0] if (args or "").strip() else ""
    entry = PENDING_REUSE.pop(entry_id, None)
    if not entry:
        await ctx.send("Ei reuse id-ta pelam na / expire hoye geche — "
                       "`!reuse` diye abar banao (10 min-er modhye).")
        return
    video_id = entry["video_id"]
    permission = entry["permission"]
    await ctx.send(f"⬇️ CC video download hocche ({video_id})…")
    data, reason = await asyncio.to_thread(
        reuse.download_cc_video, video_id, permission)
    reuse.log_decision(video_id, {
        "license": permission.get("license", ""),
        "downloaded": bool(data),
        "why": reason,
    }, log_path=REUSE_LOG_PATH)
    if not data:
        await ctx.send(f"❌ Download holo na: {reason}")
        return
    # Attribution + edit reminder — raw copy kokhono upload hobe na.
    await ctx.send(
        f"✅ Download hoyeche ({len(data) // 1024} KB).\n"
        f"{reuse.build_attribution(permission)}\n\n"
        "Ebar edit koro: `!repurpose` diye Shorts kato, caption/voiceover "
        "dao, tarpor `!upload` diye confirm kore upload koro.")


# --- SURPRISE-B: !repurpose ---
@bot.command(name="repurpose")
async def cmd_repurpose(ctx, *, args: str = ""):
    """`!repurpose` (+ video attachment, owner only).

    Lomba video theke 3-ta Shorts kate (hook + 2 peak, 1080x1920,
    caption burn). Fail hole LOUDLY janano hoy — silent skip na.
    Duration ashol video theke probe kora hoy (videomaker) — 60s
    dhore kata hoy na.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can repurpose videos")
        return
    atts = [a for a in (getattr(ctx.message, "attachments", []) or [])
            if social.is_video_attachment(a)]
    if not atts:
        await ctx.send("🎬 Video file attach koro — `!repurpose` diye "
                       "3-ta Shorts katbo (hook + 2 peak).")
        return
    await ctx.send("✂️ 3-ta Shorts katchi (hook + 2 peak, 1080x1920)…")
    video_bytes = await atts[0].read()
    duration = await asyncio.to_thread(
        videomaker.probe_video_seconds, video_bytes)
    if not duration:
        duration = MAKEVIDEO_DEFAULT_SECONDS
    try:
        segments = repurpose.pick_segments(duration, [])
        shorts = await asyncio.to_thread(
            repurpose.cut_shorts, video_bytes, segments)
    except Exception as exc:
        await ctx.send(f"❌ Shorts kata jayni: {exc}")
        return
    for i, (clip, caption) in enumerate(shorts, 1):
        await ctx.send(
            f"✂️ Short {i}/3 — {caption}",
            file=discord.File(io.BytesIO(clip),
                              filename=f"short_{i}.mp4"))
    await ctx.send("Upload korte `!upload` diye confirm koro.")


# --- SURPRISE-B: !aajkerkaaj (Boss Mode) ---
@bot.command(name="aajkerkaaj")
async def cmd_aajkerkaaj(ctx, *, args: str = ""):
    """`!aajkerkaaj [niche]` (owner only) — Boss Mode: aajker 6-step plan.

    research -> script -> voice -> visual -> editor -> dm.
    Prottek step-er age narrate kora hoy; fail kora step LOUDLY
    janano hoy, plan cholte thake — fake-done kokhono na.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can run boss mode")
        return
    niche = (args or "").strip() or "general"
    await ctx.send(f"📋 Aajker kaaj banacchi — niche: **{niche}**…")

    def _boss_generate(prompt):
        return generate_text(prompt, BY_KEY["research"].system,
                             agent_key="research")

    plan = await asyncio.to_thread(
        bossmode.build_day_plan, niche, _boss_generate)
    lines = [f"📋 **Aajker Kaaj** ({niche}) — 6 step:"]
    for i, step in enumerate(plan["steps"], 1):
        lines.append(f"{i}. {step['title']}: {step['task']}")
    await ctx.send("\n".join(lines))
    # NOTE: step chalano (run_day_plan) ekhane plug korte hobe — prottek
    # step-er runner holo bot-er ashol flow (!reel / !makevideo-er moto).
    # Runner na thakle plan-ta shudhu dekhano hoy, chalano hoy na —
    # fake-done bolbo na.
    await ctx.send("Plan ready. Step chalate `!reel <topic>` / "
                   "`!makevideo <topic>` use koro.")


# --- SURPRISE-B: !stock ---
@bot.command(name="stock")
async def cmd_stock(ctx, *, args: str = ""):
    """`!stock <query>` (owner only) — Pexels/Pixabay stock video search.

    Key na thakle plainly 'not configured' bolbe — fake URL kokhono na.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can search stock videos")
        return
    query = (args or "").strip()
    if not query:
        await ctx.send("`!stock <query>` likho — jemon `!stock city night`.")
        return
    results, reason = await asyncio.to_thread(stock.search_stock, query)
    if not results:
        await ctx.send(f"❌ Stock video pelam na: {reason}")
        return
    lines = [f"🎞️ **Stock videos** — '{query}' ({len(results)}-ta):"]
    for i, r in enumerate(results[:5], 1):
        lines.append(f"{i}. {r['duration']:.0f}s — "
                     f"{r.get('photographer') or 'unknown'} — {r['url']}")
    await ctx.send("\n".join(lines))


# --- SURPRISE-B: !dmfunnel ---
@bot.command(name="dmfunnel")
async def cmd_dmfunnel(ctx, *, args: str = ""):
    """`!dmfunnel list|add <keyword>|on <keyword>|off <keyword>` (owner only).

    Keyword funnel: keu DM/comment-e keyword likhle bot auto-reply dey —
    SUDHU 24h window-er modhye, funnel ON thakle.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can manage DM funnels")
        return
    parts = (args or "").strip().split(None, 1)
    action = parts[0].lower() if parts else "list"
    rest = parts[1].strip() if len(parts) > 1 else ""
    if action == "list" or not action:
        await ctx.send(dmfunnels.funnel_summary(DM_FUNNELS))
        return
    if action == "add":
        if not rest:
            await ctx.send("`!dmfunnel add <keyword>` likho.")
            return

        def _dm_generate(prompt):
            return generate_text(prompt, BY_KEY["dm"].system,
                                 agent_key="dm")

        funnel = await asyncio.to_thread(
            dmfunnels.draft_funnel, rest, "", _dm_generate)
        DM_FUNNELS.append(funnel)
        await ctx.send(f"✅ Funnel banano holo: `{funnel.keyword}`\n"
                       f"Reply 1: {funnel.replies[0]}\n"
                       f"Reply 2: {funnel.replies[1]}")
        return
    if action in ("on", "off"):
        keyword = rest.lower()
        found = None
        for f in DM_FUNNELS:
            if f.keyword == keyword:
                found = f
                break
        if not found:
            await ctx.send(f"`{keyword}` funnel-ta pelam na — "
                           "`!dmfunnel list` dekho.")
            return
        found.enabled = (action == "on")
        await ctx.send(f"`{keyword}` funnel "
                       f"{'ON ✅' if found.enabled else 'OFF ⛔'} holo.")
        return
    await ctx.send("`!dmfunnel list` / `!dmfunnel add <keyword>` / "
                   "`!dmfunnel on|off <keyword>`")


# ---------------------------------------------------------------- video maker (!makevideo)

MAKEVIDEO_DEFAULT_SECONDS = 60
MAKEVIDEO_MIN_SECONDS = 15
MAKEVIDEO_MAX_SECONDS = 90
MAKEVIDEO_HELP = (
    "🎬 **!makevideo <topic> [--veo | --veo-fast] [seconds]**\n\n"
    "Editor Agent video banabe: Script likhbe → Voice Agent voiceover "
    "korbe → Visuals (photo/clip attach koro, ba AI image/Veo clip) → "
    "ffmpeg-e assemble (1080x1920, captions) → upload-er jonno ready.\n\n"
    "**Honest limits — age pore nao:**\n"
    "• AI motion-video: bot NIJER API diye motion banate pare na "
    "(text-to-video API ei account-er region-e nei). Motion ashe "
    "Flow/Veo clip theke (tumi attach koro) — stills diye assemble kora "
    "video-ke bot kokhono AI motion-video bolbe na.\n"
    "• Track A (default) — Google Flow (tomar PRO account): Flow-e "
    "(flow.google.com, Veo 3.1 Lite) 8s clip = 10 credit. Tomar account-e "
    "mashe 1,000 credit (reset Dec 17) + din-e 50 credit — 1-min video "
    "≈ 8 clip = 80 credit. Mane: din-e ~1-ta 1-min video, ar monthly "
    "pool khoroch kore ek dine 3–4-tao sombhob. Clip Flow-e baniye MP4 "
    "attach koro — bot stitch + voiceover + captions korbe. Kling free "
    "DEAD (mashe 10 credit, cheapest clip 18) — Kling-e kichu banano "
    "jay na. Flow na hole fallback: PixVerse, Dreamina, Hailuo (free "
    "daily credits). Free clip-e watermark thakte pare.\n"
    "• Track B (paid, --veo): Veo 3.1 Lite 8s clip ≈ $0.40, 1-min video "
    "≈ $3.20; Fast ≈ $6.40/min. Billing-enabled Gemini key "
    "(GEMINI_API_KEY_VEO) lagbe — key na thakle bot plainly bolbe ar "
    "Track A use korbe.\n"
    "• Track A (Flow clip): Flow-e banano clip attach korle bot stitch + "
    "voiceover + captions korbe. Clip na thakle stock video (`!stock "
    "<query>`) ba CC video (`!reuse <id>`) use kora jay — kintu CC video "
    "age edit korte hobe, raw copy kokhono upload hobe na.\n"
    "• Live voice (LIVE_VOICE=1) ekhono prepare-only — default OFF; "
    "OFF thakle ba live fail korle ekhonkar request/response TTS path-e "
    "cholbe, bot kokhono crash korbe na.\n"
    "• Upload sudhu `!upload confirm <id>`-te hobe — video age dekhe "
    "tarpor confirm koro."
)
MAKEVIDEO_SCRIPT_PROMPT = (
    "Topic: '{topic}'. {seconds} sec-er vertical reel-er jonno script likho.\n"
    "Output EXACTLY these sections, in this order:\n"
    "Title: <reel title>\n"
    "Script: hook (first 2 sec, viewer-er dard), body with timing, CTA (comment keyword).\n"
    "Voiceover: <the EXACT narration text to speak, {seconds} sec-er moto, 1 sentence per ~3 sec>\n"
    "Scenes: numbered list, one line per scene: 'Scene 1: <visual description for image/video generation, 9:16 vertical>' — {nscenes} scenes.\n"
    "Captions: <short on-screen lines, one per scene>\n"
    "Hashtags: <10 hashtags>\n"
)


def _parse_makevideo_args(args):
    """-> (topic, seconds, veo_mode) where veo_mode is None|'lite'|'fast'.

    A trailing 15–90 number is the length in seconds ("top 10 tips"
    keeps its 10 — below 15 is never a length).
    """
    text = (args or "").strip()
    veo_mode = None
    if "--veo-fast" in text:
        veo_mode = "fast"
        text = text.replace("--veo-fast", " ")
    elif "--veo" in text:
        veo_mode = "lite"
        text = text.replace("--veo", " ")
    seconds = MAKEVIDEO_DEFAULT_SECONDS
    m = re.search(r"\b(1[5-9]|[2-9][0-9])\s*$", text)
    if m:
        try:
            seconds = max(MAKEVIDEO_MIN_SECONDS,
                          min(MAKEVIDEO_MAX_SECONDS, int(m.group(1))))
            text = text[:m.start()].strip()
        except ValueError:
            pass
    return text.strip(), seconds, veo_mode


def _parse_makevideo_output(text):
    """Script output -> {title, voiceover, scenes[], captions[]}.

    Tolerant section parsing: lines under Title:/Voiceover:/Scenes:/
    Captions: headers. Script:/Hashtags: lines are kept as the
    voiceover fallback.
    """
    out = {"title": "", "voiceover": "", "scenes": [], "captions": []}
    if not text:
        return out
    buckets = {"title": [], "voiceover": [], "scenes": [],
               "captions": [], "script": []}
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        m = re.match(r"(?i)^(title|voiceover|scenes?|captions?|script|"
                     r"hashtags?)\s*:\s*(.*)$", line)
        if m:
            name = m.group(1).lower()
            if name.startswith("scene"):
                current = "scenes"
            elif name.startswith("caption"):
                current = "captions"
            elif name == "title":
                current = "title"
            elif name == "voiceover":
                current = "voiceover"
            elif name == "script":
                current = "script"
            else:
                current = None
            rest = m.group(2).strip()
            if rest and current:
                buckets[current].append(rest)
            continue
        if current and line:
            buckets[current].append(line)
    out["title"] = " ".join(buckets["title"]).strip()[:100]
    out["voiceover"] = " ".join(buckets["voiceover"]).strip()
    if not out["voiceover"]:
        out["voiceover"] = " ".join(buckets["script"]).strip()
    for line in buckets["scenes"]:
        desc = re.sub(r"^(scene\s*\d+\s*:\s*|\d+\s*[.)]\s*|[-•]\s*)",
                      "", line, flags=re.I).strip()
        if desc:
            out["scenes"].append(desc)
    out["captions"] = [c for c in buckets["captions"] if c][:12]
    return out


async def _narrate_progress(guild, line, agent_key="editor"):
    """Speak a progress line in the agent's voice; text fallback.

    The makevideo flow narrates every step in voice so the user never
    faces a silent gap while minutes of work run. TTS failing falls
    back to a text post — never silence.
    """
    try:
        mgr = voice_hub.get_manager_for(agent_key)
        if mgr is not None:
            if await mgr.play_text(guild, line, BY_KEY[agent_key].voice,
                                   agent_key=agent_key):
                return True
    except Exception as exc:
        print(f"[makevideo] narrate failed: {exc}")
    try:
        channel = await _target_channel(guild)
        if channel is not None:
            await send_as_agent(channel, BY_KEY[agent_key], line)
            return True
    except Exception:
        pass
    return False


async def _run_makevideo(ctx, topic, seconds, veo_mode, attachments):
    """The !makevideo flow (background task — takes minutes).

    Owned by Editor Agent, using the other agents for their own work
    only: Script writes, Voice voices, Visual supplies visuals, Editor
    assembles. Every step retries once, then fails LOUD and plainly.
    """
    from gemini import (generate_image, generate_speech,
                        generate_video_clip, veo_key_present)
    import videomaker
    guild = ctx.guild
    channel = ctx.channel
    nscenes = max(3, min(8, seconds // 8))
    # --- Step 1: Script (Script Agent only).
    await _narrate_progress(guild, "Video banacchi — Script Agent script "
                                   "likhche…")
    try:
        from voice_chat import generate_text_retry
        script_text, err = await asyncio.to_thread(
            generate_text_retry,
            MAKEVIDEO_SCRIPT_PROMPT.format(topic=topic, seconds=seconds,
                                           nscenes=nscenes),
            BY_KEY["script"].system, agent_key="script")
    except Exception as exc:
        script_text, err = "", str(exc)
    if not script_text:
        await ctx.send(f"⚠️ Video banate parlam na — Script Agent script "
                       f"likhte parlo na: {err or 'kono uttor pelam na'}. "
                       f"Ektu pore `!makevideo {topic}` abar chalao.")
        return
    parsed = _parse_makevideo_output(script_text)
    title = parsed["title"] or topic[:100]
    voiceover = parsed["voiceover"] or script_text[:2000]
    scenes = parsed["scenes"] or [f"{topic} — vertical reel visual"
                                  for _ in range(nscenes)]
    scenes = scenes[:nscenes]
    await ctx.send(f"📝 **Script ready — {title}**\n{script_text[:1500]}"
                   f"{'…' if len(script_text) > 1500 else ''}")
    # --- Attached media: images/clips are visuals, audio is music.
    segments = []
    music_bytes = None
    for att in attachments or []:
        try:
            if (att.size or 0) > social.MAX_UPLOAD_BYTES:
                continue
            data = await att.read()
        except Exception:
            continue
        ctype = (att.content_type or "").lower()
        fname = (att.filename or "").lower()
        if ctype.startswith("image/") or fname.endswith(
                (".jpg", ".jpeg", ".png", ".webp")):
            segments.append({"kind": "image", "data": data,
                             "duration": None})
        elif ctype.startswith("video/") or fname.endswith(
                (".mp4", ".mov", ".webm")):
            segments.append({"kind": "clip", "data": data,
                             "duration": None})
        elif ctype.startswith("audio/") or fname.endswith(
                (".mp3", ".wav", ".m4a", ".ogg")):
            if music_bytes is None:
                music_bytes = data
    # --- Step 2: Voiceover (Voice Agent only).
    await _narrate_progress(guild, "Script ready — Voice Agent voiceover "
                                   "korche…")
    audio_bytes = None
    try:
        audio_bytes, _reason = await asyncio.to_thread(
            generate_speech, voiceover, "Sulafat", agent_key="voice",
            timeout=90)
    except Exception as exc:
        audio_bytes = None
        print(f"[makevideo] voiceover failed: {exc}")
    if not audio_bytes:
        # ONE retry after a short pause (quota often recovers).
        await asyncio.sleep(30)
        try:
            audio_bytes, _reason = await asyncio.to_thread(
                generate_speech, voiceover, "Sulafat", agent_key="voice",
                timeout=90)
        except Exception as exc:
            print(f"[makevideo] voiceover retry failed: {exc}")
    voiceover_note = ""
    if not audio_bytes:
        voiceover_note = ("⚠️ Voiceover holo na (TTS fail) — captions "
                          "diye video banacchi, voiceover chara.")
    # --- Step 3: Visuals (Visual Agent only).
    remaining = max(0, nscenes - len(segments))
    use_veo = False
    veo_cost = 0.0
    if veo_mode and remaining:
        if veo_key_present():
            use_veo = True
            from gemini import VEO_COST_PER_SEC
            veo_cost = remaining * 8 * VEO_COST_PER_SEC.get(veo_mode, 0.05)
            await ctx.send(f"🎥 Track B (Veo {veo_mode}): ~{remaining} "
                           f"clips × 8s ≈ ${veo_cost:.2f} — banacchi…")
            await _narrate_progress(
                guild, f"Veo {veo_mode} diye {remaining}-ta clip banacchi…")
        else:
            await ctx.send("⚠️ Track B (Veo) er jonno billing-enabled "
                           "Gemini key (GEMINI_API_KEY_VEO) set kora nei — "
                           "Track A (stills) use korchi.")
    if remaining:
        if use_veo:
            sem = asyncio.Semaphore(3)

            async def _one_veo(desc):
                async with sem:
                    try:
                        return await asyncio.to_thread(
                            generate_video_clip, desc, 8, veo_mode,
                            10, 600)
                    except Exception as exc:
                        return None, str(exc)

            results = await asyncio.gather(
                *[_one_veo(scenes[len(segments) + i])
                  for i in range(remaining)])
            made = 0
            for clip_bytes, reason in results:
                if clip_bytes:
                    segments.append({"kind": "clip", "data": clip_bytes,
                                     "duration": None})
                    made += 1
                else:
                    print(f"[makevideo] Veo clip failed: {reason}")
            if made < remaining:
                await ctx.send(f"⚠️ Veo {remaining - made}-ta clip banate "
                               f"parlo na — oi scene-gulo stills diye "
                               f"cover korchi.")
                for desc in scenes[len(segments):nscenes]:
                    try:
                        img, _r = await asyncio.to_thread(
                            generate_image, desc + " — 9:16 vertical, "
                            "cinematic, high detail", agent_key="visual",
                            timeout=60)
                    except Exception:
                        img = None
                    if img:
                        segments.append({"kind": "image", "data": img,
                                         "duration": None})
        else:
            await _narrate_progress(guild, "Voiceover ready — Visual Agent "
                                           "visuals banacche…")
            made = 0
            fail_reason = ""
            for desc in scenes[len(segments):nscenes]:
                img = None
                for _attempt in range(2):  # retry once
                    try:
                        img, fail_reason = await asyncio.to_thread(
                            generate_image, desc + " — 9:16 vertical, "
                            "cinematic, high detail", agent_key="visual",
                            timeout=60)
                    except Exception as exc:
                        img, fail_reason = None, str(exc)
                    if img:
                        break
                if img:
                    segments.append({"kind": "image", "data": img,
                                     "duration": None})
                    made += 1
            if made == 0 and not segments:
                await ctx.send(
                    f"⚠️ Video banate parlam na — visuals banano holo na "
                    f"(image API: {fail_reason or 'kono image pelam na'}). "
                    f"Photo/clip attach kore `!makevideo {topic}` abar "
                    f"chalao. Script + voiceover ready ache:\n"
                    f"{script_text[:1000]}")
                return
            if made < remaining:
                await ctx.send(f"⚠️ {remaining - made}-ta scene-er image "
                               f"holo na — baki visuals diye video "
                               f"banacchi.")
    if not segments:
        await ctx.send("⚠️ Video banate parlam na — kono visual nei "
                       "(photo/clip attach koro, ba image API check koro).")
        return
    # --- Step 4: Assemble (Editor Agent only).
    await _narrate_progress(guild, "Visuals ready — Editor assemble "
                                   "korche…")
    per_segment = seconds / len(segments)
    for seg in segments:
        seg["duration"] = per_segment
    captions = videomaker.build_captions_from_script(
        voiceover or title, seconds)
    try:
        video_bytes, captions_burned = await asyncio.to_thread(
            videomaker.assemble_video, segments, audio_bytes, captions,
            music_bytes, seconds)
    except Exception as exc:
        await ctx.send(f"⚠️ Video assemble korte parlam na (Editor): "
                       f"{exc}. Ektu pore abar try koro.")
        return
    if not captions_burned:
        await ctx.send("ℹ️ Captions burn kora holo na (ffmpeg captions "
                       "support kore na ei build-e) — video-ta captions "
                       "chara ready.")
    if voiceover_note:
        await ctx.send(voiceover_note)
    # --- Step 5: Show the video + hand to the !upload flow.
    if len(video_bytes) <= social.MAX_DISCORD_FILE_BYTES:
        try:
            await channel.send(
                file=discord.File(io.BytesIO(video_bytes),
                                  filename="editz-video.mp4"))
        except Exception as exc:
            print(f"[makevideo] video post failed: {exc}")
    else:
        await ctx.send("ℹ️ Video-ta 25 MB-er beshi — Discord-e preview "
                       "pathate parlam na, kintu upload-er jonno ready ache.")
    tags = _extract_tags(script_text)
    entry_id = os.urandom(4).hex()
    _pending_uploads[entry_id] = {
        "user_id": ctx.author.id,
        "guild_id": ctx.guild.id if ctx.guild else 0,
        "channel_id": ctx.channel.id,
        "platforms": ["youtube", "instagram"],
        "title": title,
        "description": (script_text[:4000]),
        "tags": tags,
        "video_bytes": video_bytes,
        "filename": "editz-video.mp4",
        "content_type": "video/mp4",
        "created_at": time.time(),
    }
    await _narrate_progress(
        guild, "Video ready! Upload-er jonno confirm koro.")
    # SURPRISE-A: daily work log — only real completed work.
    try:
        worklog.log_work("editor", f"makevideo {title} ({seconds}s)",
                         f"{len(video_bytes) // 1024} KB, upload pending")
    except Exception:
        pass
    await ctx.send(
        f"🎬 **Video ready — {title}** ({seconds}s, "
        f"{len(video_bytes) // 1024} KB)\n"
        f"Upload korte (YouTube + Instagram): "
        f"`!upload confirm {entry_id}` (10 min-er modhye)\n"
        f"Cancel korte: `!upload cancel {entry_id}`")


@bot.command(name="makevideo")
async def cmd_makevideo(ctx, *, args: str = ""):
    """`!makevideo <topic> [--veo|--veo-fast] [seconds]` (owner only).

    Editor Agent makes a video: Script + Voiceover + Visuals + ffmpeg
    assemble + captions, then hands it to the !upload flow.
    """
    if not _is_owner(ctx):
        await ctx.send("only the server owner can make videos")
        return
    topic, seconds, veo_mode = _parse_makevideo_args(args or "")
    if not topic:
        await ctx.send(MAKEVIDEO_HELP)
        return
    atts = list(getattr(ctx.message, "attachments", []) or [])
    await ctx.send(f"🎬 Video banacchi — **{topic}** ({seconds}s)"
                   + (" — Track B (Veo) 🎥" if veo_mode
                      else " — Track A (stills/clips + voiceover) 🎞️")
                   + "…")
    asyncio.create_task(_run_makevideo(ctx, topic, seconds, veo_mode, atts))

# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit(
            "DISCORD_TOKEN set kora nei.\n"
            "discord.com/developers-e giye bot banao, token copy koro, "
            "ar env var DISCORD_TOKEN-e boshao (README.md dekho)."
        )
    try:
        # Multi-client runner: Aigent + one bot per agent (agents_bot).
        # Lazy import so `python bot.py` does not re-import this module.
        # run_all() starts keepalive itself.
        from agents_bot import run_all
        asyncio.run(run_all(bot, probe=_probe_privileged_intents))
    except discord.PrivilegedIntentsRequired:
        # Genuine error state, NOT masked: log clearly, then exit.
        print("[intents] LOGIN FAILED: privileged intents requested but NOT "
              "enabled in discord.com/developers (Bot -> Privileged Gateway "
              "Intents). Enable Server Members + Message Content intents "
              "there and redeploy. (Or the startup probe could not reach "
              "Discord — see the [intents] line above.)")
        raise
