# -*- coding: utf-8 -*-
"""
Editz Agents — voice hub (Part 2 of the 6-bot build).

Three jobs, all read-only against the voice_chat hub:

  1. aggregate_agent_status() — per-agent health for /health + !voice,
     published into keepalive via set_status(agents=...) every 30s.
  2. ambient_loop() — when NO human is in a voice channel and >=2 agent
     bots sit in the same channel, the agents chat among themselves
     (one short Gemini exchange, round-robin speakers, 10-min gap).
     The moment a human joins, ambient stops for that guild.
  3. run_crosstest() — the !crosstest helper: Voice Agent speaks a
     trigger line, the target agent's counters prove it heard + replied.

Nothing here raises out of its public functions: a failure skips that
tick / returns a negative result, never a crash loop. Token VALUES never
appear here — only env var names, via agents_bot.AGENT_TOKEN_ENV.
"""

import asyncio
import json
import os
import re
import time

import voice_chat
from agents_bot import AGENT_TOKEN_ENV
from gemini import generate_text
from keepalive import set_status as set_health_status
from personas import AGENTS, BY_KEY

# Ambient talk cadence.
AMBIENT_TICK_SECONDS = 60       # one eligibility pass per minute
AMBIENT_MIN_INTERVAL = 600      # >= 10 min between exchanges per guild
AMBIENT_USER_QUIET_SECONDS = 120  # >= 2 min since last user activity
STATUS_REFRESH_SECONDS = 30     # /health agents refresh

# Local manager registry — fallback until voice_chat's hub registry
# (register_manager / all_managers) lands. agents_bot registers here
# on every agent on_ready; the hub wins whenever it exists.
_LOCAL_MANAGERS = {}        # agent_key -> VoiceChat manager
_LAST_USER_ACTIVITY = {}    # guild_id -> epoch of last human voice activity
_LAST_AMBIENT = {}          # guild_id -> epoch of last ambient exchange
_AMBIENT_INDEX = {}         # guild_id -> round-robin speaker index
# ROUND 5 — hub human presence: guild_id -> {user_id: last_seen_epoch}.
# Join/leave events (bot.py) + speaking events keep it fresh; the
# ambient gate consults it ALONGSIDE the channel member list, because
# a stale member list alone let ambient talk fire while the user sat
# in the channel (live 2026-12-05 video). Entries older than
# _HUMAN_PRESENT_MAX_AGE are stale (a restart / missed leave must
# never silence ambient forever); the live member list is the other
# half of the gate, so a quiet-but-present user still blocks it.
_HUMAN_PRESENT = {}         # guild_id -> {user_id: last_seen_epoch}
_HUMAN_PRESENT_MAX_AGE = 600  # seconds


def note_human_join(guild_id, user_id):
    """A human joined voice in this guild (bot.py join event)."""
    try:
        _HUMAN_PRESENT.setdefault(int(guild_id), {})[int(user_id)] = \
            time.time()
    except Exception:
        pass


def note_human_leave(guild_id, user_id):
    """A human left voice in this guild (bot.py leave event)."""
    try:
        members = _HUMAN_PRESENT.get(int(guild_id))
        if members is not None:
            members.pop(int(user_id), None)
    except Exception:
        pass


def note_human_voice_activity(guild_id, user_id):
    """A human spoke in this guild — refresh their presence stamp."""
    try:
        members = _HUMAN_PRESENT.get(int(guild_id))
        if members is not None and int(user_id) in members:
            members[int(user_id)] = time.time()
        else:
            note_human_join(guild_id, user_id)
    except Exception:
        pass


def human_present_in(guild_id, now=None):
    """True when a human is (recently) in voice in this guild.

    Presence entries older than _HUMAN_PRESENT_MAX_AGE do not count
    (missed leave / restart). Never raises.
    """
    try:
        now = now if now is not None else time.time()
        members = _HUMAN_PRESENT.get(int(guild_id), {})
        return any(now - ts < _HUMAN_PRESENT_MAX_AGE
                   for ts in members.values())
    except Exception:
        return False


def register_local_manager(agent_key, manager):
    """Remember a manager locally (fallback registry). Never raises."""
    try:
        _LOCAL_MANAGERS[agent_key] = manager
    except Exception:
        pass


def all_agent_managers():
    """All registered agent managers, keyed by agent key.

    Merges the voice_chat hub (when it exists — authoritative) over the
    local fallback registry. Only the six agent keys, never "aigent".
    """
    managers = dict(_LOCAL_MANAGERS)
    all_managers = getattr(voice_chat, "all_managers", None)
    if callable(all_managers):
        try:
            hub = all_managers() or {}
            managers.update({k: v for k, v in hub.items() if k in BY_KEY})
        except Exception:
            pass
    return {k: v for k, v in managers.items() if k in BY_KEY}


def get_manager_for(agent_key):
    """One agent's manager: voice_chat hub first, local fallback."""
    getter = getattr(voice_chat, "get_agent_manager", None)
    if callable(getter):
        try:
            manager = getter(agent_key)
            if manager is not None:
                return manager
        except Exception:
            pass
    return all_agent_managers().get(agent_key)


def note_user_activity(guild_id):
    """A human did something voice-y in this guild (join / turn).

    Called from bot.py's on_voice_state_update on a human join; the
    ambient loop also reads the managers' own _last_greet timestamps,
    so a greeting counts as activity too. Never raises.
    """
    try:
        _LAST_USER_ACTIVITY[int(guild_id)] = time.time()
    except Exception:
        pass


# ---------------------------------------------------------------- status

def _manager_status(manager):
    """A manager's status dict (status() when available, else counters)."""
    fn = getattr(manager, "status", None)
    if callable(fn):
        try:
            result = fn()
            if isinstance(result, dict):
                return dict(result)
        except Exception:
            pass
    # Fallback: raw counters + sink frames (old / fake managers).
    out = dict(getattr(manager, "_counters", None) or {})
    try:
        out["audio_frames_received"] = sum(
            getattr(s, "frames", 0)
            for s in (getattr(manager, "_sinks", None) or {}).values())
    except Exception:
        pass
    return out


def _bot_user_id(manager):
    """The manager's bot user id, or None when not logged in yet."""
    try:
        return getattr(getattr(manager, "bot", None), "user", None) and \
            getattr(getattr(manager, "bot").user, "id", None)
    except Exception:
        return None


def aggregate_agent_status():
    """Per-agent health, keyed by agent key.

    Managers missing -> token_present from env, everything else
    off / zero / None. Shape is stable so /health + !voice can rely
    on every field being present.
    """
    managers = all_agent_managers()
    out = {}
    for agent in AGENTS:
        key = agent.key
        entry = {
            "token_present": bool(
                os.environ.get(AGENT_TOKEN_ENV[key], "").strip()),
            "bot_online": False,
            "voice_connected": False,
            "voice_channel": None,
            "listening": False,
            "audio_frames_received": 0,
            "dave_decrypt_ok": 0,
            "dave_decrypt_fail": 0,
            "turns_finalized": 0,
            "replies_spoken": 0,
            "acks_spoken": 0,
            "human_frames_received": 0,
            # ROUND 6 — per-agent TTS + reconnect truth (the top-level
            # counters are the Aigent manager's only; an agent whose
            # TTS keeps failing was invisible in /health before this).
            "tts_ok": 0,
            "tts_failed": 0,
            "full_reconnects": 0,
            "last_reconnect_reason": "",
            "last_turn": {},
            "dave_session_ready": None,
            "dave_epoch": None,
            "dave_session_status": None,
            "last_error": "",
            "guilds": [],
        }
        manager = managers.get(key)
        if manager is not None:
            status = _manager_status(manager)
            entry["bot_online"] = _bot_user_id(manager) is not None
            try:
                entry["guilds"] = sorted(
                    g.name for g in list(manager.bot.guilds))
            except Exception:
                entry["guilds"] = []
            entry["voice_connected"] = bool(status.get("voice_connected"))
            entry["voice_channel"] = status.get("voice_channel")
            entry["listening"] = bool(status.get("listening"))
            for field in ("audio_frames_received", "dave_decrypt_ok",
                          "dave_decrypt_fail", "turns_finalized",
                          "replies_spoken", "acks_spoken",
                          "human_frames_received", "tts_ok", "tts_failed",
                          "full_reconnects"):
                try:
                    entry[field] = int(status.get(field) or 0)
                except (TypeError, ValueError):
                    entry[field] = 0
            entry["last_reconnect_reason"] = (
                status.get("last_reconnect_reason") or "")
            try:
                entry["last_turn"] = dict(status.get("last_turn") or {})
            except (TypeError, ValueError):
                entry["last_turn"] = {}
            entry["last_error"] = status.get("last_voice_error") or ""
            entry["dave_session_ready"] = status.get("dave_session_ready")
            entry["dave_epoch"] = status.get("dave_epoch")
            entry["dave_session_status"] = status.get("dave_session_status")
        out[key] = entry
    return out


def refresh_agent_status():
    """Publish the aggregate into keepalive (/health "agents" key)."""
    data = aggregate_agent_status()
    try:
        set_health_status(agents=data)
    except Exception:
        pass
    return data


async def refresh_status_loop():
    """Refresh /health's per-agent status every 30s, forever."""
    while True:
        try:
            refresh_agent_status()
        except Exception as exc:
            print(f"[agents] status refresh failed: {exc}")
        await asyncio.sleep(STATUS_REFRESH_SECONDS)


# ---------------------------------------------------------------- ambient talk

def _manager_channel(manager, guild_id):
    """The voice channel object a manager is connected in (or None).

    Needs the real channel object (for the member list) — a bare
    channel NAME from status() cannot prove "no human is here", so a
    manager without a channel object never qualifies for ambient.
    """
    try:
        vcs = getattr(manager, "_vcs", None) or {}
        vc = vcs.get(guild_id)
        if vc is None:
            return None
        if not vc.is_connected():
            return None
        return getattr(vc, "channel", None)
    except Exception:
        return None


def _last_user_activity_in(guild_id, managers):
    """Last human voice activity in this guild (any signal we have)."""
    last = _LAST_USER_ACTIVITY.get(guild_id, 0.0)
    for manager in managers:
        # Each manager's greet cooldown map: (guild_id, user_id) -> ts.
        greet_map = getattr(manager, "_last_greet", None) or {}
        try:
            for (gid, _uid), ts in greet_map.items():
                if gid == guild_id and ts > last:
                    last = ts
        except Exception:
            continue
    # A hub-level timestamp, if voice_chat ever exposes one.
    hub_ts = getattr(voice_chat, "last_user_activity", None)
    if isinstance(hub_ts, dict):
        try:
            ts = hub_ts.get(guild_id, 0.0)
            if ts > last:
                last = ts
        except Exception:
            pass
    return last


def _parse_exchange(text):
    """Parse the Gemini JSON {"speaker": ..., "responder": ...}.

    Returns (speaker_line, responder_line) or None when unparseable /
    empty. Tolerates fences / prose around the JSON object.
    """
    if not text:
        return None
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except (ValueError, TypeError):
            return None
    if not isinstance(data, dict):
        return None
    speaker = (data.get("speaker") or "").strip()
    responder = (data.get("responder") or "").strip()
    if not speaker or not responder:
        return None
    return speaker[:500], responder[:500]


def _guild_for(managers, guild_id):
    """A guild object for play_text (any manager's bot will do)."""
    for manager in managers:
        try:
            guild = manager.bot.get_guild(guild_id)
            if guild is not None:
                return guild
        except Exception:
            continue
    return None


def _human_present_now(guild_id, managers, channel):
    """True when a human is in voice in this guild — any signal.

    ROUND 5 — three layers; any one blocks ambient:
      (a) live channel member list (non-bot member in the channel);
      (b) hub presence (join/leave/speaking events, bot.py) — covers
          a stale member list;
      (c) a human frame heard in the last 300s on any manager —
          covers a missed join event entirely. (status() aggregates
          across guilds, so this is deliberately conservative: a
          human speaking anywhere recently silences ambient — ambient
          is non-essential chatter, silence is always safe.)
    Never raises.
    """
    try:
        for member in list(getattr(channel, "members", None) or []):
            if not getattr(member, "bot", False):
                return True
    except Exception:
        pass
    try:
        if human_present_in(guild_id):
            return True
    except Exception:
        pass
    try:
        _cutoff = time.time() - 300
        for manager in managers:
            st = (manager.status() or {})
            if int(st.get("human_frames_received", 0) or 0) > 0 \
                    and float(st.get("last_human_frame_at", 0)
                              or st.get("last_frame_at", 0) or 0) \
                    > _cutoff:
                return True
    except Exception:
        pass
    return False


async def _ambient_for_guild(guild_id, managers, now):
    """One ambient exchange in one guild, when every condition holds.

    Conditions: >=2 agent managers voice-connected in the SAME channel,
    NO non-bot human in that channel, >=10 min since the last ambient
    exchange here, >=2 min since the last user activity here.
    Any failure -> skip silently (logged, never raised).
    """
    # Group connected managers by channel id.
    by_channel = {}
    for key, manager in managers.items():
        channel = _manager_channel(manager, guild_id)
        if channel is None:
            continue
        by_channel.setdefault(getattr(channel, "id", None), []).append(
            (key, manager, channel))
    group = None
    for members in by_channel.values():
        if len(members) >= 2:
            group = members
            break
    if group is None:
        return
    channel = group[0][2]
    # NEVER with a human in the channel — the join greeting owns that.
    # ROUND 5: three-layer check (member list + hub presence +
    # recent human frames), not the member list alone.
    if _human_present_now(guild_id, [m for _k, m, _c in group], channel):
        return
    if now - _LAST_AMBIENT.get(guild_id, 0.0) < AMBIENT_MIN_INTERVAL:
        return
    if now - _last_user_activity_in(
            guild_id, [m for _k, m, _c in group]) < AMBIENT_USER_QUIET_SECONDS:
        return
    # Round-robin speaker + responder over the connected agents, in
    # AGENTS order (stable, so the rotation is fair, not random).
    connected_keys = [a.key for a in AGENTS
                      if a.key in {k for k, _m, _c in group}]
    if len(connected_keys) < 2:
        return
    idx = _AMBIENT_INDEX.get(guild_id, 0)
    speaker_key = connected_keys[idx % len(connected_keys)]
    responder_key = connected_keys[(idx + 1) % len(connected_keys)]
    speaker = BY_KEY[speaker_key]
    responder = BY_KEY[responder_key]
    speaker_mgr = dict((k, m) for k, m, _c in group)[speaker_key]
    responder_mgr = dict((k, m) for k, m, _c in group)[responder_key]
    guild = _guild_for([m for _k, m, _c in group], guild_id)
    if guild is None:
        return
    # ONE Gemini call on the speaker's key: pitch + reply together.
    prompt = (
        f"You are {speaker.name} chatting with {responder.name} in the "
        "Editz Agents Discord voice channel. Pitch a quick idea or ask a "
        "quick question in 1-2 short Hinglish sentences, and write "
        f"{responder.name}'s reply in 1 short sentence. Keep it in "
        "character, fun, no spam. Return ONLY JSON: "
        '{"speaker": "...", "responder": "..."}'
    )
    try:
        text, _model = await asyncio.to_thread(
            generate_text, prompt, "", agent_key=speaker.key)
    except Exception as exc:
        print(f"[agents] ambient gen failed: {exc}")
        return
    parsed = _parse_exchange(text)
    if parsed is None:
        print("[agents] ambient gen unparseable — skipped")
        return
    # Re-check BEFORE playing: a human may have joined while Gemini
    # was generating. Ambient stops the moment the user joins — never
    # play agent chatter over a human's arrival. ROUND 5: the same
    # three-layer check as the entry gate (member list + hub
    # presence + recent human frames), and line 2 is re-checked
    # again after line 1 finishes.
    if _human_present_now(guild_id, [m for _k, m, _c in group], channel):
        print("[agents] ambient aborted — human joined mid-gen")
        return
    line1, line2 = parsed
    try:
        if not await speaker_mgr.play_text(guild, line1, speaker.voice,
                                           agent_key=speaker.key):
            return
        if _human_present_now(guild_id, [m for _k, m, _c in group],
                              channel):
            print("[agents] ambient aborted — human joined mid-line-1")
            return
        await responder_mgr.play_text(guild, line2, responder.voice,
                                      agent_key=responder.key)
    except Exception as exc:
        print(f"[agents] ambient play failed: {exc}")
        return
    _AMBIENT_INDEX[guild_id] = idx + 1
    _LAST_AMBIENT[guild_id] = now
    print(f"[agents] ambient: {speaker.name} -> {responder.name} "
          f"(guild {guild_id})")


async def ambient_tick(now=None):
    """One ambient pass over every guild with connected agent bots.

    Never raises — a failed guild is skipped, a failed tick is logged.
    """
    now = now if now is not None else time.time()
    try:
        managers = all_agent_managers()
        guild_ids = set()
        for manager in managers.values():
            for gid in (getattr(manager, "_vcs", None) or {}):
                guild_ids.add(gid)
        for guild_id in sorted(guild_ids):
            try:
                await _ambient_for_guild(guild_id, managers, now)
            except Exception as exc:
                print(f"[agents] ambient guild {guild_id} failed: {exc}")
    except Exception as exc:
        print(f"[agents] ambient tick failed: {exc}")


async def ambient_loop():
    """Ambient talk forever: one eligibility pass per minute."""
    while True:
        await asyncio.sleep(AMBIENT_TICK_SECONDS)
        try:
            await ambient_tick()
        except Exception as exc:
            print(f"[agents] ambient loop failed: {exc}")


# ---------------------------------------------------------------- crosstest

def _turn_counters(manager):
    """(turns_finalized, replies_spoken, audio_frames_received)."""
    if manager is None:
        return 0, 0, 0
    status = _manager_status(manager)
    try:
        return (int(status.get("turns_finalized") or 0),
                int(status.get("replies_spoken") or 0),
                int(status.get("audio_frames_received") or 0))
    except (TypeError, ValueError):
        return 0, 0, 0


def _dave_ok(manager):
    """dave_decrypt_ok from a manager's status (0 when unknown)."""
    if manager is None:
        return 0
    status = _manager_status(manager)
    try:
        return int(status.get("dave_decrypt_ok") or 0)
    except (TypeError, ValueError):
        return 0


async def run_crosstest(guild, target_key="research", max_wait=20.0,
                        poll_interval=1.0):
    """Live cross-bot hearing test (used by !crosstest).

    Opens a 60s bot-turn window, has the VOICE agent speak
    "Research Agent, 5 idea dao", then polls the target manager's
    counters for up to `max_wait` seconds. Returns
    {"heard", "replied", "frames", "dave_ok", "dave_fail"}.
    Never raises — a missing manager / failed speak is a negative
    result, not an exception.
    """
    result = {"heard": False, "replied": False, "frames": 0,
              "dave_ok": 0, "dave_fail": 0}
    try:
        guild_id = guild.id
        target = get_manager_for(target_key)
        voice_mgr = get_manager_for("voice")
        base_turns, base_replies, base_frames = _turn_counters(target)
        base_dave_ok = _dave_ok(target)
        allow = getattr(voice_chat, "set_bot_turns_allowed", None)
        if callable(allow):
            try:
                allow(guild_id, 60)
            except Exception as exc:
                print(f"[agents] crosstest bot-turn window failed: {exc}")
        if voice_mgr is not None:
            try:
                await voice_mgr.play_text(
                    guild, "Research Agent, 5 idea dao",
                    BY_KEY["voice"].voice, agent_key="voice")
            except Exception as exc:
                print(f"[agents] crosstest speak failed: {exc}")
        else:
            print("[agents] crosstest: voice agent manager missing")
        if target is None:
            return result
        deadline = time.time() + max_wait
        while time.time() < deadline:
            turns, replies, frames = _turn_counters(target)
            # Heard = the listener DECRYPTED the speaker's packets
            # (decrypt happens before the sink's bot filter, so it is
            # the only proof for bot-to-bot audio) OR it buffered
            # frames / finalized a turn from the speaker.
            if (_dave_ok(target) > base_dave_ok
                    or turns > base_turns or frames > base_frames):
                result["heard"] = True
            if replies > base_replies:
                result["replied"] = True
            if result["heard"] and result["replied"]:
                break
            await asyncio.sleep(poll_interval)
        _turns, _replies, frames = _turn_counters(target)
        status = _manager_status(target)
        result["frames"] = frames
        try:
            result["dave_ok"] = int(status.get("dave_decrypt_ok") or 0)
            result["dave_fail"] = int(status.get("dave_decrypt_fail") or 0)
        except (TypeError, ValueError):
            pass
        return result
    except Exception as exc:
        print(f"[agents] crosstest failed: {exc}")
        return result
