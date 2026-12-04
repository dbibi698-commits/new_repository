# -*- coding: utf-8 -*-
"""
Editz Agents — multi-client runner (Part 2 of the 6-bot build).

Aigent (the main bot in bot.py) stays the TEXT bot: it answers by name
through webhooks. On top of it, EACH agent runs as its OWN Discord bot
account in voice — its own tile in General voice, its own voice, hearing
the other agents and answering when called.

  DISCORD_TOKEN_RESEARCH / _SCRIPT / _VOICE / _VISUAL / _EDITOR / _DM
  (one token per agent; see render.yaml / .env.example)

An agent whose token is missing simply stays off — Aigent and the other
agents keep working, and the agent starts as soon as its token lands
(no code change, no redeploy of logic — just the env var).

Voice routing between the bots lives in voice_chat.py (hub registry:
register_manager / get_agent_manager / all_managers, turn claiming,
bot-turn windows). This module only creates the per-agent clients and
runs them all together. It never touches the browser tasks or the APK.

NOTE on the hook APIs: voice_chat.py is gaining the multi-client hooks
(VoiceChat(bot, agent_key=...), register_manager, register_bot_user)
from a parallel worker. Until those land, this module degrades
gracefully: VoiceChat(bot) + manager.agent_key = key, and managers are
also kept in voice_hub's local registry so aggregate status and
ambient talk work either way. Nothing here edits voice_chat.py.
"""

import asyncio
import os

import discord
from discord.ext import commands

from keepalive import start_keepalive
from personas import AGENTS
import voice_chat

# agent key -> its own Discord bot token env var. Token VALUES never
# appear in code, logs or reports — only these env var names.
AGENT_TOKEN_ENV = {
    "research": "DISCORD_TOKEN_RESEARCH",
    "script": "DISCORD_TOKEN_SCRIPT",
    "voice": "DISCORD_TOKEN_VOICE",
    "visual": "DISCORD_TOKEN_VISUAL",
    "editor": "DISCORD_TOKEN_EDITOR",
    "dm": "DISCORD_TOKEN_DM",
}


def _make_manager(bot_obj, agent):
    """VoiceChat bound to one agent (own ack clip, own greet voice).

    Uses VoiceChat(bot, agent_key=...) when the hook has landed;
    falls back to VoiceChat(bot) + .agent_key on the current code.
    """
    try:
        manager = voice_chat.VoiceChat(bot_obj, agent_key=agent.key)
    except TypeError:
        # Old signature (hook not landed yet) — plain manager, then bind.
        manager = voice_chat.VoiceChat(bot_obj)
    manager.agent_key = agent.key
    return manager


def _lookup_manager(agent_key):
    """This agent's manager: voice_chat hub first, local fallback."""
    getter = getattr(voice_chat, "get_agent_manager", None)
    if callable(getter):
        try:
            manager = getter(agent_key)
            if manager is not None:
                return manager
        except Exception:
            pass
    try:
        import voice_hub
        return voice_hub.get_manager_for(agent_key)
    except Exception:
        return None


def create_agent_bot(agent, probe=None):
    """Build one agent's Discord client, or None when its token is missing.

    probe: _probe_privileged_intents (defaults to bot's — pass it in
    from the caller to avoid re-importing bot.py as a second module
    when this runs under `python bot.py`). No network beyond the probe,
    and the bot is NOT started here — run_all() starts it.
    """
    env_var = AGENT_TOKEN_ENV[agent.key]
    token = os.environ.get(env_var, "").strip()
    if not token:
        print(f"[agents] {agent.name} token not set — voice bot off, "
              "starts when token lands")
        return None
    if probe is None:
        from bot import _probe_privileged_intents as probe
    members_ok, message_ok = probe(token)
    intents = discord.Intents.default()
    intents.members = members_ok
    intents.message_content = message_ok
    intents.voice_states = True

    agent_bot = commands.Bot(command_prefix="!", intents=intents,
                             help_command=None)
    agent_bot.remove_command("help")
    agent_bot._agent = agent
    agent_bot._voice_manager = None

    @agent_bot.event
    async def on_ready():
        print(f"[agents] {agent.name} logged in as {agent_bot.user} "
              f"(id {agent_bot.user.id})")
        register_user = getattr(voice_chat, "register_bot_user", None)
        if callable(register_user):
            try:
                register_user(agent.key, agent_bot.user.id)
            except Exception as exc:
                print(f"[agents] register_bot_user failed: {exc}")
        manager = _make_manager(agent_bot, agent)
        agent_bot._voice_manager = manager
        register_manager = getattr(voice_chat, "register_manager", None)
        if callable(register_manager):
            try:
                register_manager(agent.key, manager)
            except Exception as exc:
                print(f"[agents] register_manager failed: {exc}")
        # Local fallback registry (voice_hub) until the hub lands.
        try:
            import voice_hub
            voice_hub.register_local_manager(agent.key, manager)
        except Exception as exc:
            print(f"[agents] local manager register failed: {exc}")
        try:
            await manager.start()
        except Exception as exc:
            print(f"[agents] {agent.name} voice start failed "
                  f"(text n/a, other bots keep going): {exc}")

    @agent_bot.event
    async def on_voice_state_update(member, before, after):
        # ONLY the bot's own state — rejoin on kick/disconnect. Other
        # members' joins are Aigent's job (greetings live there).
        if member.id != agent_bot.user.id:
            return
        manager = (getattr(agent_bot, "_voice_manager", None)
                   or _lookup_manager(agent.key))
        if manager is None:
            return
        try:
            await manager.on_bot_voice_state(member, before, after)
        except Exception as exc:
            print(f"[agents] {agent.name} voice-state error: {exc}")

    @agent_bot.event
    async def on_voice_member_speaking_state(member, ssrc, state):
        # Forward speaking events to THIS agent's manager only, so its
        # receive watchdog can tell hearing from deafness. Same logic
        # as bot.py's handler: skip bots and self.
        try:
            if member is None or member.bot:
                return
            if member.id == agent_bot.user.id:
                return
            manager = (getattr(agent_bot, "_voice_manager", None)
                       or _lookup_manager(agent.key))
            if manager is None:
                return
            guild_id = member.guild.id if member.guild is not None else 0
            note_event = getattr(manager, "note_speaking_event", None)
            if callable(note_event):
                # The SSRC rides along (see bot.py): the speaking
                # event is the second (ssrc -> user) mapping path.
                note_event(guild_id, member.id, ssrc)
            val = getattr(state, "value", state)
            try:
                val = int(val)
            except Exception:
                val = 0
            if val & 1:
                note_speaking = getattr(manager, "note_speaking", None)
                if callable(note_speaking):
                    note_speaking(guild_id, member.id, ssrc)
        except Exception as exc:
            print(f"[agents] {agent.name} speaking-state error: {exc}")

    # No text commands on agent bots, and no on_message: Aigent owns text.
    return agent_bot


async def _guarded_start(label, coro):
    """Start one agent bot; a login failure must NOT kill the others."""
    try:
        await coro
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[agents] {label} failed ({exc}) — other bots keep going")


async def run_all(aigent_bot=None, probe=None):
    """Start keepalive + Aigent + every agent bot that has a token.

    aigent_bot: bot.py's module-level `bot` (pass it in so this module
    never re-imports bot.py as a second module under `python bot.py`).
    probe: _probe_privileged_intents, same reason. Both default to a
    lazy import from bot when not passed.

    Returns the list of live agent keys. The Aigent token missing is a
    hard SystemExit (as today); an agent bot that fails to log in is
    logged and skipped, never fatal. Runs forever (until a bot exits
    or Aigent's login raises, e.g. PrivilegedIntentsRequired).
    """
    start_keepalive()
    if aigent_bot is None:
        import bot as bot_module
        aigent_bot = bot_module.bot
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "DISCORD_TOKEN set kora nei.\n"
            "discord.com/developers-e giye bot banao, token copy koro, "
            "ar env var DISCORD_TOKEN-e boshao (README.md dekho)."
        )
    live_keys = []
    agent_starts = []
    for agent in AGENTS:
        agent_bot = create_agent_bot(agent, probe=probe)
        if agent_bot is None:
            continue
        live_keys.append(agent.key)
        agent_token = os.environ.get(
            AGENT_TOKEN_ENV[agent.key], "").strip()
        agent_starts.append(_guarded_start(
            f"{agent.name} bot", agent_bot.start(agent_token)))
    print(f"[agents] starting: Aigent + {len(agent_starts)} agent bot(s)"
          + (f" ({', '.join(live_keys)})" if live_keys else " (none yet)"))

    # Background tasks: per-agent /health refresh + ambient agent talk.
    import voice_hub
    asyncio.create_task(voice_hub.refresh_status_loop())
    asyncio.create_task(voice_hub.ambient_loop())

    # Aigent starts UNWRAPPED: its login failure (e.g.
    # PrivilegedIntentsRequired) propagates to bot.py's __main__ guard,
    # which prints the guidance and exits — same as today.
    await asyncio.gather(aigent_bot.start(token), *agent_starts)
    return live_keys
