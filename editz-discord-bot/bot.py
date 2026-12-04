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
import os
import re
import requests
import time

import discord
from discord.ext import commands

from gemini import GeminiError, count_agent_keys_set, generate_text
from keepalive import set_status as set_health_status, start_keepalive
from personas import AGENTS, BY_KEY
from routing import REEL_CHAIN, agents_list_text, clean_question, detect_agent
import scheduler
import voice_chat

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
    """All 6 agents greet `member` in the agents channel.

    kind="join"        -> member just joined the server
    kind="voice"       -> member just joined a voice channel
    kind="replay"      -> !greet command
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
        await greet_member(member.guild, member, kind="voice")
        # Spoken greeting — only if the member joined the channel the bot
        # is sitting in, and at most once per user per 10 minutes (no
        # spam on connection flaps). ONE agent greets, rotating, in its
        # OWN voice — the bot stays in General voice, never chases.
        try:
            manager = voice_chat.get_manager(bot)
            if (manager is not None and manager.is_in_channel(
                    member.guild, after.channel)
                    and manager.should_greet(member.guild.id, member.id)):
                agent = manager.pick_greet_agent(member.guild.id)
                spoken = await manager.play_text(
                    member.guild,
                    agent.voice_greet.format(mention=member.display_name),
                    agent.voice,
                    agent_key=agent.key,
                )
                print(f"[voice-greet] spoken={spoken} by {agent.name}")
        except Exception as exc:
            print(f"[voice-greet] error: {exc}")


@bot.event
async def on_ready():
    print(f"[ready] logged in as {bot.user} (id {bot.user.id})")
    print(f"[ready] in {len(bot.guilds)} server(s)")
    print(f"[ready] per-agent Gemini keys set: "
          f"{count_agent_keys_set()}/6 (shared key fallback when missing)")
    set_health_status(agent_keys_set=count_agent_keys_set())
    await bot.change_presence(activity=discord.Game(
        name="6 agents • naam dhore dako 🎙️"))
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

    # @-mention the bot with no agent name -> show the team list.
    if bot.user in message.mentions and agent is None:
        await message.channel.send(agents_list_text())

    await bot.process_commands(message)


# ---------------------------------------------------------------- commands

@bot.command(name="agents")
async def cmd_agents(ctx):
    await ctx.send(agents_list_text())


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
        "`!schedule <time> <task>` — schedule koro (jemon: "
        "`!schedule tomorrow 10:00 Research Agent, 5 idea dao`)\n"
        "`!schedule list` — pending schedules\n"
        "`!schedule cancel <id>` — cancel koro\n"
        "`!greet` — team greeting abar\n"
        "`!help` — ei help-ta\n\n"
        "Server-e join korlei / voice channel-e dhuklei team nije theke "
        "greet korbe. 🎉"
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


# ---------------------------------------------------------------- main

if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit(
            "DISCORD_TOKEN set kora nei.\n"
            "discord.com/developers-e giye bot banao, token copy koro, "
            "ar env var DISCORD_TOKEN-e boshao (README.md dekho)."
        )
    start_keepalive()  # HTTP health endpoint for Render / UptimeRobot
    try:
        bot.run(TOKEN)
    except discord.PrivilegedIntentsRequired:
        # Genuine error state, NOT masked: log clearly, then exit.
        print("[intents] LOGIN FAILED: privileged intents requested but NOT "
              "enabled in discord.com/developers (Bot -> Privileged Gateway "
              "Intents). Enable Server Members + Message Content intents "
              "there and redeploy. (Or the startup probe could not reach "
              "Discord — see the [intents] line above.)")
        raise
