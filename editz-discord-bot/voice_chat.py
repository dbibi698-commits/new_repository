# -*- coding: utf-8 -*-
"""
Real-human VOICE system for the Editz Agents Discord bot.

The bot JOINS the server's General voice channel on startup and STAYS
there all the time (auto-rejoin on disconnect/kick with backoff), LISTENS
to real speech, and REPLIES BY VOICE like a real human:
  hear speech -> Gemini transcribes + routes (ears, shared key)
  -> INSTANT ack in the called agent's own voice (cached clip, <1s)
  -> reply generated with THAT agent's OWN Gemini key (separate brain)
  -> spoken in that agent's OWN voice (Kore/Aoede/Sulafat/Leda/
     Callirrhoe/Zephyr — six different voices, one per agent)
  -> short spoken summary; the FULL work product goes to the agents
     text channel as well (voice does the REAL work, not just chat).

SPEED: end-of-speech silence is 0.7s, voice-understand runs on the
fastest model first (gemini-3.5-flash-lite), and the cached ack clip
plays the moment a turn finalizes — the user hears a response in
under a second while the full reply is generated.

AUDIO ON RENDER (pip-only, NEVER apt-get — apt fails on Render's
native Python build): ffmpeg comes from imageio-ffmpeg (static binary,
requirements.txt); libopus comes from build_opus.py (Debian .deb
downloaded + extracted at build time, with a startup-download fallback
if the build step was skipped). Without libopus the bot cannot listen
or speak — /health reports opus_loaded + ffmpeg so this is provable.

Robustness rule: EVERY voice operation is wrapped in try/except. A
voice error must NEVER crash the bot or break text replies — it is
logged, the bot stays in the channel, and text keeps working.
"""

import array
import asyncio
import io
import os
import re
import shutil
import struct
import tempfile
import threading
import time
import wave

import discord

try:
    # CryptoError is what the ext reader's callback swallows on a bad
    # packet — the DAVE decryptor raises it so one failed decrypt drops
    # one packet instead of killing the reader.
    from nacl.exceptions import CryptoError as _CryptoError
except Exception:  # pragma: no cover - pynacl is a hard voice dep
    class _CryptoError(Exception):
        pass

try:
    # davey (Discord DAVE / MLS) — discord.py imports it lazily, so do
    # we: when it is missing, DAVE is simply unavailable (classic only).
    import davey as _davey
except Exception:  # pragma: no cover
    _davey = None

from gemini import (GeminiError, generate_speech, generate_text,
                    get_tts_status, tts_all_cooling_down, understand_voice)
from jarvis_voices import shorten_for_speech
from keepalive import set_status as set_health_status
from personas import AGENTS, BY_KEY
from routing import clean_question, detect_agent
from scheduler import is_schedule_request as _is_schedule

# ---------------------------------------------------------------- constants

VOICE_CHANNEL_NAME = "general"       # join this voice channel (case-insensitive)
SILENCE_SECONDS = 0.7                # end of speech: no audio for this long
MIN_UTTERANCE_SECONDS = 0.4          # ignore blips shorter than this
MAX_UTTERANCE_SECONDS = 15.0         # force-finalize a very long utterance
DEAF_SECONDS = 0.5                   # ignore audio right after we stop speaking
FRAME_BYTES = 3840                   # 20ms of 48kHz stereo s16le PCM
BYTES_PER_SECOND = 192000            # 48kHz * 2 channels * 2 bytes
MIN_PEAK = 300                       # max |sample| below this = silence/noise
WATCHDOG_SECONDS = 30                # rejoin check interval
REJOIN_DELAY_SECONDS = 5             # wait before rejoining after a kick
MAX_QUEUE = 3                        # max voice turns waiting (drop extras)
GREET_COOLDOWN_SECONDS = 600         # one spoken greeting per user per 10 min
UDP_KEEPALIVE_SECONDS = 5            # our own UDP keepalive (see below)
FULL_RECONNECT_COOLDOWN = 60         # at most one full reconnect per guild per 60s
SINK_DEATH_WINDOW = 300              # sink deaths inside this window count together
SINK_DEATH_LIMIT = 2                 # ... this many deaths -> full reconnect
PLAYBACK_MIN_SECONDS = 0.2           # a real playback must run at least this long
WS_LATENCY_DEAD_AFTER = 60           # voice-WS heartbeat dead this long -> reconnect
# discord-ext-voice-recv's UDPKeepAlive sleeps `delay` SECONDS (5000!) between
# keepalives, so after its first packet it is silent for ~83 minutes. Discord
# voice servers need a UDP keepalive every ~5s or the NAT/session mapping
# expires and inbound RTP simply stops arriving. We send our own keepalive
# (same 8-byte counter packet format) every UDP_KEEPALIVE_SECONDS.

_AGENT_LINES = [f"{a.name} — {a.role}" for a in AGENTS]
_VOICE_SHORT = (
    " Keep the voice reply to 1-3 short sentences, under ~600 characters, "
    "warm and natural like a real friend talking — no lecture, no lists."
)

# The bot's own name, as the user speaks it: "Aigent" sounds like
# "AI Agent" when spoken, and often transcribes as a bare "agent".
# A turn addressing the BOT (not an agent) must NEVER stay silent —
# it gets a short greeting asking which agent they want.
# The user speaks Bangla: Gemini transcribes "Aigent" as Bangla-script
# "এজেন্ট" (or "আইজেন্ট") just as often as Roman "Aigent" — the
# Bangla form MUST match too, or a Bangla name-call stays silent
# (live 2026-12-04: 3 turns understood, 0 replies — the transcripts
# never matched a Roman-only name). Mis-transcriptions "ajent" /
# "aijent" are covered as well.
_BOT_NAME_RE = re.compile(r"\baigent\b|\bai\s+agent\b|\baiagent\b"
                          r"|\bajent\b|\baijent\b",
                          re.IGNORECASE)
_BOT_GREET_LINE = (
    "Hey {name}! Ami Aigent — kon agent-ke chao? Research, Script, "
    "Voice, Visual, Editor, DM — naam dhore dako!"
)


def addresses_bot(transcript):
    """True when a spoken/text turn addresses the BOT itself ("Aigent").

    Spoken "Aigent" transcribes as "Aigent", "AI Agent", or a bare
    "agent" at the start ("Agent, ..."). A bare "agent" elsewhere in
    the sentence ("I need an agent") does NOT count — only the bot's
    name, or "agent" as the addressee at the start / after "hey".
    The same rule in Bangla script: "এজেন্ট" at the start (or after
    "হেই") addresses the bot — "আমার এজেন্ট" mid-sentence does not.
    """
    text = (transcript or "").lower()
    if _BOT_NAME_RE.search(text):
        return True
    if re.match(r"\s*agent\b", text):
        return True
    if re.search(r"\bhey\s+agent\b", text):
        return True
    # Bangla-script forms of the bot's name (see _BOT_NAME_RE note).
    stripped = text.strip()
    if stripped.startswith("এজেন্ট") or stripped.startswith("আইজেন্ট"):
        return True
    if re.search(r"\bহেই\s+এজেন্ট", text):
        return True
    if re.search(r"\bআইজেন্ট\b|\bআই\s+এজেন্ট\b", text):
        return True
    return False


def ist_time_greeting(now=None):
    """Time-of-day greeting in IST ("Good morning/afternoon/evening sir").

    IST = UTC + 5:30. Morning is before noon, afternoon noon–5pm,
    evening from 5pm. `now` is an epoch override (tests).
    """
    epoch = time.time() if now is None else now
    ist = time.gmtime(epoch + 5 * 3600 + 30 * 60)
    if ist.tm_hour < 12:
        return "Good morning sir"
    if ist.tm_hour < 17:
        return "Good afternoon sir"
    return "Good evening sir"


def research_trending_context():
    """Real YouTube Trending (India) titles for the Research Agent.

    Returns a short prompt-ready string with the real trending titles,
    or "" when the API call fails — the caller then falls back to
    knowledge-based angles and says so plainly. Never raises, never
    invents data.
    """
    try:
        import social as _social
        items = _social.fetch_youtube_trending_in(max_results=10)
    except Exception as exc:
        print(f"[voice] trending fetch failed ({exc}) — knowledge only")
        return ""
    if not items:
        return ""
    lines = ["Real YouTube Trending (India) RIGHT NOW — use these real "
             "titles, do not invent trending data:"]
    for i, item in enumerate(items, 1):
        lines.append(f"{i}. {item.get('title', '?')} — "
                     f"{item.get('channel', '?')} "
                     f"({item.get('views', '?')} views)")
    return "\n".join(lines)


def generate_text_retry(prompt, system, agent_key=None):
    """generate_text with ONE retry on transient failure.

    Returns (text, error): text is "" when both attempts failed, and
    error is the plain failure reason ("" on success). Never raises.
    Every agent step uses this — retry once, then fail LOUD.
    """
    last_error = ""
    for attempt in range(2):
        try:
            text, _model = generate_text(prompt, system,
                                         agent_key=agent_key)
        except Exception as exc:
            last_error = str(exc)
            text = ""
        if text and text.strip():
            return text.strip(), ""
        if not last_error:
            last_error = "empty reply"
        print(f"[voice] generate_text attempt {attempt + 1}/2 failed "
              f"({last_error})")
    return "", last_error


# ---------------------------------------------------------------- turn hub
# Part 1 of the 6-bot build: ONE server, ALL agents in General voice.
# Each agent runs its own bot (own VoiceChat) in the same channel, so
# turns, greetings and bot-to-bot speech need hub-level coordination
# in this module — not per-manager state, which each bot has its own
# copy of. The main (Aigent) manager registers as "aigent" too (see
# get_manager()); agent bots register under their own key.

_AGENT_MANAGERS = {}   # agent_key ("aigent"/"research"/...) -> VoiceChat
_TURN_CLAIMS = {}      # guild_id -> (claimed_at_epoch, claimer_key)
# Per-user "the hub heard this user" timestamps (ROUND 6): set when a
# manager claims a turn for (guild, user) — i.e. that user's audio
# reached a manager and is being processed. The guild-wide
# _TURN_CLAIMS cannot serve this: it records ANY turn in the guild,
# so one user's turn would suppress another user's deaf-escalation.
_TURNS_HEARD = {}      # (guild_id, user_id) -> claimed_at_epoch
_BOT_TURNS_ALLOWED = {}  # guild_id -> until_epoch (agent bots may speak)
_BOT_USER_IDS = set()  # discord user ids of the agent bots
_BOT_USER_BY_KEY = {}  # agent_key -> discord user id
_GREET_COOLDOWNS = {}  # (guild_id, user_id) -> epoch of last greeting
_HANDSHAKE_PATCHED = False
# Handshake-patch call counts (module-level: the patch is shared by
# all managers; VoiceChat.status() merges these into its counters).
_HANDSHAKE_STATS = {"dave_prepare_calls": 0, "dave_prepare_ok": 0,
                    "dave_execute_calls": 0, "dave_execute_ok": 0}


def register_manager(agent_key, manager):
    """Register a VoiceChat manager under its agent key (hub-level)."""
    _AGENT_MANAGERS[agent_key] = manager


def get_agent_manager(key):
    """The VoiceChat registered for `key`, or None."""
    return _AGENT_MANAGERS.get(key)


def all_managers():
    """A copy of the registered managers (agent_key -> VoiceChat)."""
    return dict(_AGENT_MANAGERS)


def set_bot_turns_allowed(guild_id, seconds):
    """Open the bot-turn window in `guild_id` for `seconds` seconds."""
    _BOT_TURNS_ALLOWED[guild_id] = time.time() + float(seconds)


def bot_turns_allowed(guild_id):
    """True while the bot-turn window is open in `guild_id`."""
    return time.time() < _BOT_TURNS_ALLOWED.get(guild_id, 0)


def register_bot_user(agent_key, user_id):
    """Remember a bot account's discord user id (for the turn gate)."""
    _BOT_USER_IDS.add(user_id)
    _BOT_USER_BY_KEY[agent_key] = user_id


# ---------------------------------------------------------------- Round 5 — babble fix
# Live 2026-12-05 (video + /health): hearing WORKS (user "Hello Bhai"
# understood, DAVE epoch 28) — the babble is routing/prompt/junk, not
# deafness. Three proven causes, all hub-level (shared by all 7
# managers in this process — per-manager state is why each bot acted
# alone):
#   * one speaking session finalized by several managers minutes
#     apart -> each claimed + replied (claim window was 3s);
#   * junk transcripts ("00:00" from a beep/tone) got spoken prompts;
#   * a plain "Hello Bhai" got only the agent-picker prompt, never an
#     answer — the user experienced it as "no reply".
CLAIM_WINDOW_SECONDS = 10.0   # turn-claim window (was 3.0s — too short)
DEDUPE_WINDOW_SECONDS = 60.0  # near-identical transcript dedupe window
VOICE_ERROR_POST_THROTTLE_SECONDS = 300  # one fail-loud post / 5 min
_SILENT_SPEAKING_CLAIM_SECONDS = 60  # one manager owns a recovery
_RECENT_TURNS = {}  # (guild_id, user_id) -> [(epoch, normalized)]
_VOICE_ERROR_POSTS = {}  # (guild_id, signature) -> epoch of last post
_SILENT_SPEAKING_CLAIMS = {}  # guild_id -> (epoch, claimer_key)

_JUNK_TIMESTAMP_RE = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")
_GREETING_WORDS = {
    # Roman Banglish / Hindi / English (lowercased, punctuation-free).
    "hello", "hi", "hey", "hola", "salam", "salaam", "assalamu",
    "alaikum", "waleikum", "nomoshkar", "namaste", "namaskar",
    "good", "morning", "afternoon", "evening", "night", "kemon",
    "khobor", "kemonacho", "kikobor", "kikorcho", "kikoro",
    "whatsup", "whats", "up", "sup", "yo", "kaise", "ho", "kya",
    "haal", "haalchaal", "acho", "achen", "valo", "bhalo",
    # Bangla script.
    "হ্যালো", "হাই", "সালাম", "আসসালামু", "আলাইকুম", "নমস্কার",
    "কেমন", "খবর", "কিখবর", "কেমনআছো", "কিকরছো", "শুভ", "সকাল",
    "বিকাল", "সন্ধ্যা", "ভালো",
}
_ADDRESS_WORDS = {
    "bhai", "boss", "dada", "sir", "jan", "vai", "bhaiya",
    "ভাই", "বস", "দাদা", "স্যার", "জান",
}
_BOT_NAME_WORDS = {
    "aigent", "agent", "aijent", "ajent", "aigentt",
    "এজেন্ট", "আইজেন্ট",
}


def _normalize_transcript(text):
    """Lowercase, strip punctuation, collapse spaces (for dedupe).

    Punctuation is stripped by Unicode CATEGORY (P*), not by \\w:
    Bangla vowel signs / viramas are category Mn (marks), so a \\w
    regex would shred "এজেন্ট, হ্যালো" into "এজ ন ট হ য ল" and no
    Bangla word would ever match. Letters AND marks survive here.
    """
    try:
        lowered = (text or "").lower()
        import unicodedata
        cleaned = "".join(
            ch if not unicodedata.category(ch).startswith("P") else " "
            for ch in lowered)
        return re.sub(r"\s+", " ", cleaned).strip()
    except Exception:
        return ""


def _transcripts_similar(a, b):
    """True when two transcripts are the same utterance (echo /
    re-finalization of one speaking session).

    Near-identical = normalized-equal, one contains the other (min
    3 chars), or difflib ratio >= 0.85. Never raises.
    """
    try:
        na = _normalize_transcript(a)
        nb = _normalize_transcript(b)
        if not na or not nb:
            return False
        if na == nb:
            return True
        if len(na) >= 3 and len(nb) >= 3 and (na in nb or nb in na):
            return True
        import difflib
        return difflib.SequenceMatcher(None, na, nb).ratio() >= 0.85
    except Exception:
        return False


def is_duplicate_turn(guild_id, user_id, transcript, now=None):
    """True when a near-identical transcript was already processed
    for this (guild, user) within DEDUPE_WINDOW_SECONDS.

    The claim window (10s) only dedupes managers that finalize
    together; echo re-finalizations arrive staggered over a minute,
    so similarity + a longer window is the second layer. Never raises.
    """
    try:
        now = now if now is not None else time.time()
        key = (int(guild_id), int(user_id))
        entries = _RECENT_TURNS.get(key, [])
        fresh = [(t, n) for t, n in entries
                 if now - t < DEDUPE_WINDOW_SECONDS]
        _RECENT_TURNS[key] = fresh
        return any(_transcripts_similar(transcript, n) for _t, n in fresh)
    except Exception:
        return False


def record_turn(guild_id, user_id, transcript, now=None):
    """Remember a processed turn's transcript (for dedupe)."""
    try:
        now = now if now is not None else time.time()
        key = (int(guild_id), int(user_id))
        norm = _normalize_transcript(transcript)
        if not norm:
            return
        entries = _RECENT_TURNS.get(key, [])
        entries = [(t, n) for t, n in entries
                   if now - t < DEDUPE_WINDOW_SECONDS]
        entries.append((now, norm))
        _RECENT_TURNS[key] = entries
    except Exception:
        pass


def _hub_heard_user_recently(guild_id, user_id, seconds=60):
    """True when the hub already heard THIS user recently.

    A manager whose own sink missed the user's frames must not
    conclude "deaf" and nuke its connection when ANOTHER manager
    already heard the same user — the hub-level turn record (or an
    in-flight turn claim) is the proof. Used by
    _check_speaking_frames before escalating to a full reconnect
    (live 2026-12-05: the user spoke once, Visual claimed the turn,
    and a "lagalam" reconnect still fired for a manager whose own
    sink had no frames). Per-USER only: a guild-wide claim would
    let one user's turn suppress a different user's escalation.
    Never raises.
    """
    try:
        now = time.time()
        key = (int(guild_id), int(user_id))
        for epoch, _norm in _RECENT_TURNS.get(key, []):
            if now - epoch < seconds:
                return True
        heard_at = _TURNS_HEARD.get(key)
        if heard_at is not None and now - heard_at < seconds:
            return True
    except Exception:
        pass
    return False


def _is_junk_transcript(transcript):
    """True when a transcript is ASR junk, not speech: a timestamp
    ("00:00" — a beep/tone passing MIN_PEAK), digits only ("0",
    "00", "123"), punctuation only, or a single character.

    Live 2026-12-05: two managers finalized "00:00" and each spoke
    a prompt aloud — junk must be discarded SILENTLY (counted, never
    spoken, never posted). Never raises.
    """
    try:
        text = (transcript or "").strip()
        if not text:
            return True
        if _JUNK_TIMESTAMP_RE.match(text):
            return True
        alnum = re.sub(r"[^\w]", "", text, flags=re.UNICODE)
        if not alnum:
            return True
        if alnum.isdigit():
            return True
        return len(alnum) < 2
    except Exception:
        return False


def _is_greeting(transcript):
    """True when the turn is a plain greeting / small-talk, not a
    request: after stripping the bot name + address words (bhai /
    boss / ...), every remaining word is a greeting word and the
    whole thing is short (<= 5 words).

    "Hello Bhai" / "hi" / "kemon acho" / "good morning" / "এজেন্ট,
    হ্যালো" -> greeting. "Hello, video upload koro" / "Research
    Agent, idea dao" -> NOT (request words / agent named — those
    never reach here anyway, detect_agent routes them first).
    Never raises.
    """
    try:
        norm = _normalize_transcript(transcript)
        if not norm:
            return False
        words = [w for w in norm.split(" ") if w]
        words = [w for w in words if w not in _BOT_NAME_WORDS]
        words = [w for w in words if w not in _ADDRESS_WORDS]
        if not words or len(words) > 5:
            return False
        return all(w in _GREETING_WORDS for w in words)
    except Exception:
        return False


def _greeting_reply(transcript):
    """Short conversational answer to a greeting, in the user's own
    language — the user's own spec (2026-12-04): "Hello boss, ki
    holo, bolo boss". Bangla script -> Bangla; Banglish markers ->
    Banglish; otherwise English. Always names the six agents once,
    so the user knows to call one by name — but as a natural
    sentence, never the picker prompt.
    """
    try:
        text = transcript or ""
        if re.search(r"[\u0980-\u09FF]", text):
            return ("হ্যালো বস, কি হলো, বলো বস! Research, Script, "
                    "Voice, Visual, Editor, DM — কাকে ডাকবে?")
        lowered = _normalize_transcript(text)
        banglish = ("kemon", "khobor", "kikobor", "kikorcho", "kikoro",
                    "bhai", "boss", "dada", "acho", "korcho", "bhalo",
                    "valo")
        if any(w in lowered for w in banglish):
            return ("Hello boss, ki holo, bolo boss! Research, Script, "
                    "Voice, Visual, Editor, DM — kaake dakbe?")
        return ("Hello boss! What can I do for you? Call any agent "
                "by name — Research, Script, Voice, Visual, Editor, "
                "or DM.")
    except Exception:
        return "Hello boss, ki holo, bolo boss!"


def install_dave_handshake_patch():
    """Complete the DAVE handshake discord.py starts but never finishes.

    ROOT CAUSE (proven live 2026-12-04): discord.py 2.7.1's voice
    gateway processes DAVE welcome/commit (MLS_WELCOME op 30 /
    MLS_ANNOUNCE_COMMIT_TRANSITION op 29 -> process_welcome /
    process_commit, then send_transition_ready op 23) but NEVER calls
    dave_session.prepare_transition() or execute_transition(). In
    davey 0.2.0, is_ready is set True ONLY inside update_ratchets(),
    called ONLY by prepare_transition(); decrypt() looks up
    self.decryptors[user_id], populated ONLY by update_ratchets(). So
    the session stayed not-ready forever: outbound sent unencrypted
    (user hears nothing) and inbound decrypt failed (137 fails).

    The fix wraps two discord.py methods (idempotent, module-level
    flag; safe to call repeatedly):
    - DiscordVoiceWebSocket.send_transition_ready: BEFORE the original
      sends op 23, call session.prepare_transition(transition_id,
      protocol_version) — the ratchets must exist before the server
      treats the transition as ready.
    - VoiceConnectionState._execute_transition: AFTER the original
      (which pops the pending transition and sets the new protocol
      version), call session.execute_transition(transition_id); if it
      returns False, prepare first, then execute again.
    Every session call is wrapped in try/except and NEVER raises — a
    failed prepare/execute must never break the voice websocket.
    Returns True when the patch is installed (or already was).
    """
    global _HANDSHAKE_PATCHED
    if _HANDSHAKE_PATCHED:
        return True
    try:
        from discord.gateway import DiscordVoiceWebSocket as _DVWS
        from discord.voice_state import VoiceConnectionState as _VCS
    except Exception as exc:
        print(f"[voice] dave handshake patch unavailable: {exc}")
        return False
    orig_send_ready = getattr(_DVWS, "send_transition_ready", None)
    orig_execute = getattr(_VCS, "_execute_transition", None)
    if orig_send_ready is None or orig_execute is None:
        print("[voice] dave handshake patch: discord.py methods missing")
        return False
    if (getattr(orig_send_ready, "_dave_handshake_wrapped", False)
            and getattr(orig_execute, "_dave_handshake_wrapped", False)):
        _HANDSHAKE_PATCHED = True
        return True

    async def send_transition_ready(self, transition_id):
        try:
            conn = getattr(self, "_connection", None)
            session = (getattr(conn, "dave_session", None)
                       if conn is not None else None)
            version = 0
            if conn is not None:
                try:
                    version = int(
                        getattr(conn, "dave_protocol_version", 0) or 0)
                except Exception:
                    version = 0
            if session is not None and version > 0:
                _HANDSHAKE_STATS["dave_prepare_calls"] += 1
                try:
                    session.prepare_transition(transition_id, version)
                    _HANDSHAKE_STATS["dave_prepare_ok"] += 1
                    print(f"[voice] dave prepare_transition("
                          f"{transition_id}, v{version}) before "
                          f"transition-ready")
                except Exception as exc:
                    print(f"[voice] dave prepare_transition failed: {exc}")
        except Exception as exc:
            print(f"[voice] dave handshake (send_transition_ready) "
                  f"error: {exc}")
        await orig_send_ready(self, transition_id)

    async def _execute_transition(self, transition_id):
        await orig_execute(self, transition_id)
        try:
            session = getattr(self, "dave_session", None)
            try:
                version = int(
                    getattr(self, "dave_protocol_version", 0) or 0)
            except Exception:
                version = 0
            if session is None or version <= 0:
                return
            _HANDSHAKE_STATS["dave_execute_calls"] += 1
            try:
                ok = session.execute_transition(transition_id)
            except Exception as exc:
                print(f"[voice] dave execute_transition failed: {exc}")
                return
            if ok:
                _HANDSHAKE_STATS["dave_execute_ok"] += 1
            if ok is False:
                try:
                    _HANDSHAKE_STATS["dave_prepare_calls"] += 1
                    session.prepare_transition(transition_id, version)
                    _HANDSHAKE_STATS["dave_prepare_ok"] += 1
                    _HANDSHAKE_STATS["dave_execute_calls"] += 1
                    ok2 = session.execute_transition(transition_id)
                    if ok2:
                        _HANDSHAKE_STATS["dave_execute_ok"] += 1
                    print(f"[voice] dave prepare+execute retry for "
                          f"transition {transition_id}")
                except Exception as exc:
                    print(f"[voice] dave prepare+execute retry failed: "
                          f"{exc}")
        except Exception as exc:
            print(f"[voice] dave handshake (_execute_transition) "
                  f"error: {exc}")

    send_transition_ready._dave_handshake_wrapped = True
    _execute_transition._dave_handshake_wrapped = True
    _DVWS.send_transition_ready = send_transition_ready
    _VCS._execute_transition = _execute_transition
    _HANDSHAKE_PATCHED = True
    print("[voice] dave handshake patch installed")
    return True


# /health counter fields with their zero values (also used when the
# voice manager does not exist yet, so the fields are always present).
_ZERO_COUNTERS = {
    "listening": False, "voice_state_events_seen": 0, "joins_greeted": 0,
    "joins_greeted_text": 0, "audio_frames_received": 0,
    "turns_finalized": 0, "turns_unintelligible": 0,
    "understand_ok": 0, "understand_failed": 0,
    "tts_ok": 0, "tts_failed": 0, "replies_spoken": 0,
    # Audible ack clips played (instant <1s responses): counted in
    # replies_spoken too — a user who hears an ack heard a reply,
    # and the counter must say so (live 2026-12-04: the user heard
    # the bot speak twice while replies_spoken stayed 0, because
    # only _speak bumped it and acks go through _play_ack).
    "acks_spoken": 0,
    # Human vs bot frames (ListenSink): the total cannot say whether
    # the frames were the user or bot audio — a HUMAN turn is the
    # only proof the user was heard.
    "human_frames_received": 0, "bot_frames_received": 0,
    # Last understood turn (transcript snippet + routing outcome):
    # the only way to diagnose "understood but no reply" from
    # /health without Render logs (live 2026-12-04: 3 turns
    # understood, 0 replies, and no record of WHY).
    "last_turn": {},
    "receive_silent_speaking": 0, "last_voice_error": "",
    "last_voice_error_at": "",
    # Receive-path proof (added with the full-reconnect fix): raw UDP
    # datagrams at the socket (layer 0, independent of the reader /
    # decrypt / decode), speaking events from the voice gateway,
    # sink attach/re-attach counts, and full-reconnect count.
    "udp_packets_seen": 0, "udp_last_seen_at": 0.0,
    "speaking_events_seen": 0,
    "sink_attaches": 0, "sink_reattaches": 0, "full_reconnects": 0,
    "join_failures": 0,
    "reader_error": "", "last_frame_at": 0.0,
    # DAVE-aware decrypt (see DaveAwareDecryptor): how many RTP packets
    # were MLS-decrypted, how many failed, how many arrived for an
    # SSRC the gateway has not mapped to a user yet, how many went
    # through the classic path (DAVE not negotiated), and RTCP
    # decrypt failures (RTCP is best-effort, never on the audio path).
    "dave_decrypt_ok": 0, "dave_decrypt_fail": 0,
    "dave_unknown_ssrc": 0, "dave_classic_ok": 0,
    "dave_rtcp_fail": 0,
    # Frames that arrived UNENCRYPTED (the sender's DAVE session
    # was not ready when it sent them, so discord.py sent classic
    # transport only) and were accepted as plaintext opus — see
    # DaveAwareDecryptor.decrypt_rtp. These also bump
    # dave_decrypt_ok: the bot heard the audio.
    "dave_unencrypted_ok": 0,
    # DAVE ratchet refreshes (see _refresh_dave_ratchets): how many
    # times the decryptor map was re-derived from the current group
    # because a member had no decryptor.
    "dave_ratchet_refreshes": 0,
    # DAVE decrypt-fail breakdown (the three sum to dave_decrypt_fail):
    # session not ready, unknown SSRC, real decrypt error.
    "dave_fail_not_ready": 0, "dave_fail_unknown_ssrc": 0,
    "dave_fail_decrypt": 0,
    # Turn-discard diagnostics (ListenSink.take_finished): utterances
    # dropped as short noise blips or as silence, and the peak /
    # seconds of the most recent discard.
    "turns_discarded_short": 0, "turns_discarded_silence": 0,
    "last_discard_peak": 0, "last_discard_seconds": 0.0,
    # Round 5 — junk + duplicate turns (see _is_junk_transcript /
    # is_duplicate_turn): ASR junk ("00:00" from a beep) discarded
    # silently, and echo re-finalizations of one speaking session
    # dropped as duplicates. Both counted, never spoken.
    "turns_discarded_junk": 0, "turns_duplicate_dropped": 0,
    # DAVE handshake patch (see install_dave_handshake_patch): how many
    # prepare/execute calls the patch made and how many succeeded.
    "dave_prepare_calls": 0, "dave_prepare_ok": 0,
    "dave_execute_calls": 0, "dave_execute_ok": 0,
    # Voice-WS observer (see _install_dave_ws_observer): DAVE-related
    # websocket messages actually seen, and binary MLS errors.
    "dave_ws_ready": 0, "dave_ws_session_desc": 0,
    "dave_ws_prepare_transition": 0, "dave_ws_execute_transition": 0,
    "dave_ws_prepare_epoch": 0, "dave_ws_mls_proposals": 0,
    "dave_ws_mls_proposals_error": 0, "dave_ws_mls_commit": 0,
    "dave_ws_mls_commit_error": 0, "dave_ws_mls_welcome": 0,
    "dave_ws_mls_welcome_error": 0, "dave_ws_mls_external_sender": 0,
    "dave_ws_last_error": "",
    # Stuck-session re-init (_reconcile_dave_session): fresh key
    # packages sent to kick a handshake that never completes.
    "dave_reinit_calls": 0, "dave_reinit_ok": 0,
    # SSRC repair (see _repair_ssrc / _heuristic_ssrc_repair): the
    # gateway SPEAKING op is the ONLY thing that maps a speaker's
    # SSRC to their user id, and a reconnect / missed op / CLIENT_
    # DISCONNECT wipes it — every packet from that speaker then
    # fails as unknown-SSRC (live 2026-12-04: 56 fails, user
    # speaking, zero frames). Repairs from a speaking event (the
    # event carries the exact SSRC) or from unknown-SSRC traffic
    # (sole human in the channel) are counted here.
    "ssrc_repaired": 0, "ssrc_repaired_heuristic": 0,
    "ssrc_repair_failed": 0,
    # A sink re-attach that could NOT get the reader listening again.
    "sink_reattach_failed": 0,
    # A HUMAN in the channel whose mapped packets fail to decrypt
    # (NoDecryptorForUser): they are not in the DAVE group, so a
    # ratchet refresh cannot help — only a rejoin can.
    "no_decryptor_human": 0,
    # Per-user frame counts + unknown SSRCs seen + per-voice-client
    # truth (computed in status()): zero values here so the
    # no-manager module status() carries the fields too.
    "frames_by_user": {}, "dave_unknown_ssrcs": {}, "voice_clients": [],
}

# What "do the REAL work" means per agent: the concrete work product
# the full output (posted to the text channel) must contain.
WORK_BRIEF = {
    "research": (
        "Give REAL researched ideas: current trends in this niche, topics, "
        "hooks, and 5 reel ideas — each with a reason why it will work. "
        "For viral research: trending topics and angles, hooks that work "
        "on Shorts/Reels, WHY each could go viral, and which format fits "
        "best. Label knowledge-based trends honestly — never invent fake "
        "live trend numbers."
    ),
    "script": (
        "Give a FULL ready-to-shoot script: hook (first 2 seconds), body "
        "with timing, CTA, and caption. Also give ready-to-post titles, "
        "descriptions, hashtags and on-video captions for YouTube Shorts, "
        "Instagram Reels and Facebook, labelled per platform."
    ),
    "voice": (
        "Give a voice-ready script WITH delivery direction: tone, pace, "
        "and [pause] marks."
    ),
    "visual": (
        "Give ready-to-use Google Flow / image prompts PLUS thumbnail and "
        "cover ideas. Also advise which topic/format will perform best "
        "and why, with the first-3-seconds visual hook spelled out."
    ),
    "editor": (
        "Give a STEP-BY-STEP edit plan: cuts, transitions, captions, "
        "music cues, and export settings. Say HOW to edit it — the "
        "first-3-seconds hook, cuts, pacing, transitions and text "
        "overlays, each with a reason. Suggest the right music too: a "
        "FREE YouTube Audio Library track for this mood + the exact "
        "steps to add it in the Shorts editor or CapCut. Never claim to "
        "download music."
    ),
    "dm": (
        "Give ready-to-send DM drafts PLUS a keyword auto-reply setup."
    ),
}

_REEL_WORDS = ("reel banao", "reel banau", "ek reel", "reel chai",
               "reel baniye", "reel banabo")
_WORK_WORDS = ("idea", "script", "prompt", "plan", "setup", "caption",
               "hook", "likho", "likhe", "banao", "banau", "baniye",
               "tips", "flow", "export", "keyword", "reel", "thumbnail",
               "cover", "dm setup", "research", "music", "gaan", "song",
               "viral", "trending", "description", "hashtag", "title",
               "upload")


def _needs_full_work(transcript):
    """Does this voice turn ask for a real work product?

    Returns "reel" (full One-Reel Flow), "full" (this agent's work
    product), or None (just chat — short spoken reply is enough).
    """
    text = (transcript or "").lower()
    if any(w in text for w in _REEL_WORDS):
        return "reel"
    if any(w in text for w in _WORK_WORDS):
        return "full"
    return None


def voice_enabled():
    """Voice is ON by default; only VOICE_ENABLED=0 turns it off."""
    return os.environ.get("VOICE_ENABLED", "1") != "0"


def ffmpeg_exe():
    """Path to a usable ffmpeg binary, or None.

    imageio-ffmpeg (pip) ships a static binary — the primary source on
    Render. Falls back to a system ffmpeg if one exists.
    """
    try:
        import imageio_ffmpeg
        path = imageio_ffmpeg.get_ffmpeg_exe()
        if path and os.path.isfile(path):
            return path
    except Exception:
        pass
    return shutil.which("ffmpeg")


def _bundled_opus_path(base_dir=None):
    """libopus.so.0 placed next to this file by build_opus.py (or None)."""
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    for name in ("libopus.so.0", "libopus.so.0.8.0"):
        path = os.path.join(base, name)
        if os.path.isfile(path):
            return path
    return None


def ensure_opus_loaded():
    """Load libopus however we can. Returns True when voice can work.

    Tries, in order: already loaded -> system "opus" -> the bundled
    libopus.so.0 from build_opus.py -> download it now (startup
    fallback, pure-Python .deb extraction). Never raises.
    """
    try:
        if discord.opus.is_loaded():
            return True
    except Exception:
        return False
    for candidate in ("opus", _bundled_opus_path()):
        if not candidate:
            continue
        try:
            discord.opus.load_opus(candidate)
            if discord.opus.is_loaded():
                print(f"[voice] opus loaded from {candidate}")
                return True
        except Exception:
            continue
    try:
        import build_opus
        path = build_opus.ensure_opus()
        if path:
            discord.opus.load_opus(path)
            if discord.opus.is_loaded():
                print(f"[voice] opus loaded from downloaded {path}")
                return True
    except Exception as exc:
        print(f"[voice] opus download fallback failed ({exc})")
    print("[voice] opus NOT available — listen + speak disabled "
          "(ffmpeg/libopus missing on this host)")
    return False


# ---------------------------------------------------------------- audio utils

def build_wav(pcm_bytes):
    """48kHz stereo s16le PCM -> 16kHz mono WAV bytes (for Gemini)."""
    pcm_bytes = pcm_bytes[:len(pcm_bytes) - (len(pcm_bytes) % 2)]
    if not pcm_bytes:
        return b""
    arr = array.array("h")
    arr.frombytes(pcm_bytes)
    mono = arr[0::6]  # left channel, every 3rd frame -> 16kHz
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(mono.tobytes())
    return buf.getvalue()


def wav_peak(pcm_bytes):
    """Peak |sample| of 48kHz stereo s16le PCM (0 when empty)."""
    pcm_bytes = pcm_bytes[:len(pcm_bytes) - (len(pcm_bytes) % 2)]
    if not pcm_bytes:
        return 0
    arr = array.array("h")
    arr.frombytes(pcm_bytes)
    return max(abs(min(arr)), abs(max(arr))) if arr else 0


def _silent_wav(seconds=0.5):
    """0.5s of silent 48kHz stereo WAV bytes (for the voice self-test)."""
    frames = int(48000 * seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(b"\x00\x00" * frames * 2)
    return buf.getvalue()


def _tone_wav(seconds=0.5, freq=660.0, amplitude=6000):
    """Short quiet sine tone, 48kHz stereo WAV (for the voice self-test).

    The old self-test played SILENCE, which proves nothing — a dead
    player "plays" silence instantly and reports ok. A tone only counts
    as played when the player actually runs for ~its duration (see
    _play_audio), and a user in the channel hears a soft beep at
    (re)connect — real proof the speaker path works.
    """
    import math
    frames = int(48000 * seconds)
    samples = array.array("h")
    for i in range(frames):
        v = int(amplitude * math.sin(2 * math.pi * freq * i / 48000))
        samples.append(v)
        samples.append(v)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(samples.tobytes())
    return buf.getvalue()


def _maybe_force_classic():
    """FORCE_CLASSIC_VOICE=1: offer DAVE protocol version 0 (classic mode).

    Off by default — and PROVEN NOT TO WORK for this guild: on
    2026-12-04 the server REFUSED the voice connect entirely with
    DAVE version 0 offered (bot stayed out of voice for 90s), so DAVE
    is mandatory here and classic is not an option. The real fix is
    the DAVE-aware decryptor (DaveAwareDecryptor) below, which reads
    MLS-encrypted media through the live dave_session. This switch
    stays only as a dead escape hatch in case Discord ever allows
    classic again; a server that requires DAVE fails the connect
    loudly (visible in /health), never silently.
    """
    if os.environ.get("FORCE_CLASSIC_VOICE", "0") != "1":
        return False
    try:
        from discord.voice_state import VoiceConnectionState as _VCS
        _VCS.max_dave_protocol_version = property(lambda self: 0)
        print("[voice] FORCE_CLASSIC_VOICE=1 — offering DAVE version 0")
        return True
    except Exception as exc:
        print(f"[voice] classic-mode switch failed: {exc}")
        return False


class DaveAwareDecryptor:
    """Drop-in replacement for the ext's PacketDecryptor that understands DAVE.

    Wire format — proven by discord.py's own send path
    (VoiceClient._get_voice_packet): the opus frame is MLS-encrypted
    FIRST (dave_session.encrypt_opus), THEN transport-encrypted with
    the classic voice key (AEAD rtpsize). Receiving is the exact
    inverse: classic transport decrypt FIRST, then davey MLS decrypt.
    So decrypt_rtp() = classic.decrypt_rtp(packet) -> MLS frame
    -> dave_session.decrypt(user_id, MediaType.audio, frame) -> opus.
    (The davey docs say the same: decrypt is used "after transport
    decryption".)

    Why the classic decryptor alone can never hear under DAVE: its
    AEAD transport decrypt SUCCEEDS (the transport layer is intact)
    and yields MLS ciphertext — which the opus decoder then chokes on
    (ValueError), killing the reader. The failure is invisible to the
    old watchdog because the reader reports "listening" until the
    router thread dies.

    Failure policy (the reader must NEVER die on a bad packet):
    - DAVE not negotiated -> exactly the classic decryptor, zero
      behavior change.
    - DAVE active, SSRC not yet mapped to a user -> CryptoError
      (the ext reader's callback swallows it; the packet is dropped,
      the reader lives; the mapping arrives with the gateway speaking
      event, so only the first packet(s) of a new speaker are lost).
    - DAVE active, session not ready / decrypt raises -> CryptoError
      (same swallow). The MLS bytes are NEVER returned as opus — that
      is what poisoned the decoder before. The one exception is
      passthrough mode: if the sender's decryptor is in passthrough,
      the frame is genuinely unencrypted classic opus and is returned
      as-is.
    - RTCP is best-effort (never on the audio path): classic decrypt,
      then DAVE-decrypt the body when possible; on failure the classic
      result is returned and the failure is counted, never raised.

    The dave_session object is looked up FRESH on every packet from
    vc._connection (it is recreated on every reconnect), never cached.
    All state is per-voice-client, so the same code runs unchanged for
    one bot or for six agent bots. Counters go to the manager via the
    bump callback (thread-safe there); last_error is kept locally for
    debugging and is also visible via the fail counter in /health.
    """

    def __init__(self, voice_client, classic, bump=None,
                 on_decrypt_fail=None):
        self.vc = voice_client
        self.classic = classic
        self._bump = bump or (lambda name, amount=1: None)
        # Called (no args, never raises, never blocks) when a REAL
        # DAVE decrypt fails — the manager uses it to flag this guild
        # for a forced ratchet refresh (see _flag_ratchet_refresh):
        # a stale decryptor (member rejoined / epoch changed since
        # the last prepare) fails every packet until update_ratchets
        # re-runs, and the missing-decryptor check alone cannot see
        # it because the stale entry still EXISTS in the map.
        self._on_decrypt_fail = on_decrypt_fail
        self._lock = threading.Lock()
        self._last_error = ""
        # Unknown SSRCs seen on the wire: {ssrc: (count, last_seen)}.
        # The decryptor is the ONLY place that sees a speaker's SSRC
        # before any mapping exists — when the gateway SPEAKING op
        # that should have mapped it never arrived (or was wiped by a
        # reconnect), every packet from that speaker lands here. The
        # manager's heuristic repair reads this to map the SSRC to the
        # sole human in the channel. Never grows unbounded: entries
        # older than an hour are pruned on read.
        self._unknown_ssrcs = {}
        self._unknown_lock = threading.Lock()

    # -- session lookup (fresh every packet) ------------------------
    def _conn(self):
        try:
            return getattr(self.vc, "_connection", None)
        except Exception:
            return None

    def _dave_session(self):
        conn = self._conn()
        if conn is None:
            return None
        try:
            return getattr(conn, "dave_session", None)
        except Exception:
            return None

    def _dave_active(self):
        """DAVE negotiated for this connection (version > 0 + session)."""
        if _davey is None:
            return False
        conn = self._conn()
        if conn is None:
            return False
        try:
            if int(getattr(conn, "dave_protocol_version", 0) or 0) <= 0:
                return False
            return getattr(conn, "dave_session", None) is not None
        except Exception:
            return False

    def _note(self, name, error=None):
        if error is not None:
            with self._lock:
                self._last_error = str(error)[:200]
        try:
            self._bump(name)
        except Exception:
            pass

    def _clear_error(self):
        """A successful decrypt clears the sticky last error.

        ROUND 5 (DAVE-coordinator finding): _last_error was never
        cleared, so dave_last_error showed a stale "NoDecryptorForUser"
        forever and made a healthy session look broken. Any decrypt
        that returns opus proves the error is stale.
        """
        with self._lock:
            self._last_error = ""

    @property
    def last_error(self):
        with self._lock:
            return self._last_error

    def unknown_ssrcs(self, limit=5, recent_seconds=None):
        """Unknown SSRCs seen: {ssrc: count}, most traffic first.

        recent_seconds narrows to SSRCs heard within that window
        (the heuristic repair only trusts fresh traffic). Entries
        older than an hour are pruned. Never raises.
        """
        try:
            now = time.time()
            with self._unknown_lock:
                for _ssrc in [k for k, v in self._unknown_ssrcs.items()
                             if now - v[1] > 3600]:
                    del self._unknown_ssrcs[_ssrc]
                items = [(k, v) for k, v in self._unknown_ssrcs.items()
                         if recent_seconds is None
                         or now - v[1] <= recent_seconds]
            items.sort(key=lambda kv: -kv[1][0])
            return {str(int(k)): int(v[0]) for k, v in items[:limit]}
        except Exception:
            return {}

    def update_secret_key(self, secret_key):
        """Rekey the classic transport layer (delegated, never raises)."""
        try:
            self.classic.update_secret_key(secret_key)
        except Exception:
            pass

    # -- RTP (the audio path) ---------------------------------------
    def decrypt_rtp(self, packet):
        """Transport-decrypt, then MLS-decrypt -> opus frame bytes."""
        if not self._dave_active():
            self._note("dave_classic_ok")
            self._clear_error()
            return self.classic.decrypt_rtp(packet)
        try:
            user_id = self.vc._ssrc_to_id.get(packet.ssrc)
        except Exception:
            user_id = None
        if user_id is None:
            # Record the SSRC before dropping: this is the ONLY
            # evidence of a speaker the gateway never mapped (a
            # reconnect wiped the map, or the SPEAKING op was lost).
            # The manager's heuristic repair uses it to map the SSRC
            # to the sole human in the channel.
            try:
                with self._unknown_lock:
                    _ent = self._unknown_ssrcs.get(packet.ssrc, (0, 0.0))
                    self._unknown_ssrcs[packet.ssrc] = (
                        _ent[0] + 1, time.time())
            except Exception:
                pass
            self._note("dave_unknown_ssrc")
            self._note("dave_decrypt_fail")
            self._note("dave_fail_unknown_ssrc")
            raise _CryptoError("dave: unknown ssrc %s" % packet.ssrc)
        session = self._dave_session()
        if session is None or not getattr(session, "ready", False):
            self._note("dave_decrypt_fail", "dave session not ready")
            self._note("dave_fail_not_ready")
            raise _CryptoError("dave: session not ready")
        # Layer 1: classic transport decrypt -> MLS-encrypted frame.
        frame = self.classic.decrypt_rtp(packet)
        # Layer 2: MLS decrypt -> opus frame.
        try:
            plain = session.decrypt(user_id, _davey.MediaType.audio,
                                    frame)
        except Exception as exc:
            # Unencrypted input: the sender's DAVE session was not
            # ready when it sent this frame (discord.py only
            # MLS-encrypts when the session is ready), so the frame
            # is genuine plaintext opus, not MLS ciphertext — davey
            # itself reports this ("UnencryptedWhenPassthroughDisabled":
            # its frame parser found no MLS framing in the input).
            # Return it as opus instead of failing every packet.
            # Any OTHER decrypt error (no decryptor, bad key,
            # corrupt) still fails — those bytes are NOT opus and
            # must never reach the decoder.
            if "UnencryptedWhenPassthroughDisabled" in str(exc):
                self._note("dave_unencrypted_ok")
                self._note("dave_decrypt_ok")
                self._clear_error()
                return frame
            # Passthrough: this sender's frames are genuinely
            # unencrypted classic opus — return them as-is.
            try:
                if session.can_passthrough(user_id):
                    self._note("dave_classic_ok")
                    self._clear_error()
                    return frame
            except Exception:
                pass
            self._note("dave_decrypt_fail", exc)
            self._note("dave_fail_decrypt")
            # A real decrypt failure (not unknown-SSRC, not
            # session-not-ready — those are separate branches above)
            # means this sender's decryptor is missing OR stale.
            # Flag the guild for a forced ratchet refresh: the
            # watchdog reconciler re-runs update_ratchets from the
            # CURRENT group, which rebuilds the map for rejoined /
            # rekeyed members. The flag is just a timestamp — the
            # refresh itself stays on the watchdog's async path, never
            # on this hot reader thread. The user id goes with it so
            # the manager can tell a HUMAN with no decryptor (not in
            # the DAVE group — a refresh cannot help them, only a
            # rejoin can) from a stale bot decryptor.
            try:
                if self._on_decrypt_fail is not None:
                    try:
                        self._on_decrypt_fail(user_id)
                    except TypeError:
                        # Legacy zero-arg callback (tests / older
                        # installs): the flag still matters, the user
                        # id is a bonus.
                        self._on_decrypt_fail()
            except Exception:
                pass
            raise _CryptoError("dave decrypt failed: %s" % exc) from exc
        self._note("dave_decrypt_ok")
        self._clear_error()
        return plain

    # -- RTCP (best-effort, never on the audio path) -----------------
    def decrypt_rtcp(self, data):
        """Classic transport decrypt, then DAVE-decrypt the body if any.

        Returns the full RTCP datagram (8-byte header + body), matching
        what the ext expects. On any DAVE failure the classic result is
        returned and the failure counted — RTCP never kills the reader.
        """
        plain = self.classic.decrypt_rtcp(data)
        if not self._dave_active():
            return plain
        try:
            ssrc = struct.unpack_from(">I", plain, 4)[0]
            user_id = self.vc._ssrc_to_id.get(ssrc)
            session = self._dave_session()
            if user_id is None or session is None:
                return plain
            body = session.decrypt(user_id, _davey.MediaType.audio,
                                   plain[8:])
            return plain[:8] + body
        except Exception as exc:
            # Unencrypted RTCP body (sender's session not ready) is
            # expected plaintext, not a failure — return it without
            # counting it. Any other decrypt error is counted.
            if "UnencryptedWhenPassthroughDisabled" not in str(exc):
                self._note("dave_rtcp_fail", exc)
            return plain


def _plain_reply_error(reason):
    """Short plain-Bangla cause for a reply-gen failure (spoken aloud).

    The reason comes from generate_text_retry (a Gemini error string).
    Never returns the dead-end "try again later" phrasing — the user
    must hear WHAT failed, not a loop of the same line.
    """
    r = (reason or "").strip()
    if not r:
        return "karon jana gelo na"
    low = r.lower()
    if "429" in low:
        return "Gemini ekhon 429 dicche — rate limit-e pore geche"
    if "network" in low:
        return "network-e golmal holo"
    if "empty" in low:
        return "Gemini khali uttor dilo"
    if "key" in low and ("set kora nei" in low or "missing" in low
                         or "not set" in low):
        return "Gemini key-ta bosano nei"
    return r[:80]


# ---------------------------------------------------------------- listen sink

class ListenSink:
    """Thread-safe per-user audio buffer fed by discord-ext-voice-recv.

    The sink callback runs in the voice reader thread — it only appends
    bytes under a lock, never touches asyncio. The event loop polls
    take_finished() for utterances ended by silence.
    """

    def __init__(self, on_frame=None, bump=None, set_stat=None,
                 allow_bot=None):
        from discord.ext.voice_recv import BasicSink
        self._lock = threading.Lock()
        self._on_frame = on_frame  # manager callback: a frame arrived
        self._bump = bump or (lambda name, amount=1: None)
        self._set_stat = set_stat or (lambda name, value: None)
        # (user_id) -> bool: accept bot audio while a bot-turn window
        # is open (crosstest / ambient talk). None = never accept bots.
        self._allow_bot = allow_bot
        self._buffers = {}  # user_id -> {"pcm": bytearray, "last": float}
        self._sink = BasicSink(self._on_audio)
        # Live-receive proof: every audio frame that reaches the sink.
        # If the bot is in voice and a user speaks but `frames` stays 0,
        # the receive path is broken — /health shows it.
        self.frames = 0
        self.frames_by_user = {}
        # Human vs bot frames: the sink drops bot audio UNLESS a
        # bot-turn window is open, so an accepted bot frame is real
        # bot speech (crosstest/ambient) and an accepted human frame
        # is the user. The split is the proof of WHO was heard.
        self.frames_human = 0
        self.frames_bot = 0
        self.last_frame_at = 0.0

    @property
    def sink(self):
        return self._sink

    def _on_audio(self, user, data):
        try:
            if user is None:
                return
            # Bot or not: the resolved user object is not the only
            # truth — a stale SSRC map can hand us a bot's frames
            # under a human-looking user. A known agent-bot id is
            # ALWAYS a bot, even when user.bot is False, so bot audio
            # can never inflate human_frames_received.
            user_id = getattr(user, "id", None)
            is_bot = bool(getattr(user, "bot", False)) or (
                user_id in _BOT_USER_IDS)
            if is_bot:
                # Agent bots are ignored UNLESS a bot-turn window is open
                # (crosstest / ambient talk) and this id is a known agent
                # bot — otherwise one bot's speech would loop the others.
                if not (self._allow_bot is not None
                        and self._allow_bot(user.id)):
                    return
            pcm = getattr(data, "pcm", b"")
            if not pcm:
                return
            now = time.time()
            with self._lock:
                self.frames += 1
                self.frames_by_user[user.id] = \
                    self.frames_by_user.get(user.id, 0) + 1
                if is_bot:
                    self.frames_bot += 1
                else:
                    self.frames_human += 1
                self.last_frame_at = now
                # Hearing proof: tell the manager a frame arrived, so
                # a stale "connected, not listening" error clears.
                if self._on_frame is not None:
                    try:
                        self._on_frame()
                    except Exception:
                        pass
                buf = self._buffers.get(user.id)
                if buf is None:
                    buf = self._buffers[user.id] = {
                        "pcm": bytearray(), "last": now}
                buf["pcm"].extend(pcm)
                buf["last"] = now
        except Exception:
            pass  # never let the audio thread die on a bad frame

    def take_finished(self, now=None):
        """Return [(user_id, wav_bytes)] for utterances ended by silence.

        Also force-finalizes over-long utterances and discards short
        noise blips that have gone quiet.
        """
        now = now if now is not None else time.time()
        ready = []
        with self._lock:
            for user_id, buf in list(self._buffers.items()):
                pcm = buf["pcm"]
                age = now - buf["last"]
                seconds = len(pcm) / BYTES_PER_SECOND
                if seconds >= MAX_UTTERANCE_SECONDS:
                    pass  # force-finalize below
                elif age < SILENCE_SECONDS:
                    continue
                elif seconds < MIN_UTTERANCE_SECONDS:
                    del self._buffers[user_id]  # noise blip
                    self._bump("turns_discarded_short")
                    self._set_stat("last_discard_seconds", seconds)
                    continue
                del self._buffers[user_id]
                ready.append((user_id, bytes(pcm)))
        out = []
        for user_id, pcm in ready:
            peak = wav_peak(pcm)
            if peak < MIN_PEAK:
                self._bump("turns_discarded_silence")
                self._set_stat("last_discard_peak", peak)
                self._set_stat("last_discard_seconds",
                               len(pcm) / BYTES_PER_SECOND)
                continue  # silence / background noise only
            wav = build_wav(pcm)
            if wav:
                out.append((user_id, wav))
        return out

    def clear(self):
        with self._lock:
            self._buffers.clear()

    def cleanup(self):
        self.clear()


def _caps():
    """What the host actually provides for voice (for /health).

    opus_loaded: libopus is loaded — needed to listen (decode) AND to
        speak (encode). ffmpeg: path to the ffmpeg binary — needed to
        play TTS audio. voice_recv: the receive extension imported OK.
    """
    try:
        opus = bool(discord.opus.is_loaded())
    except Exception:
        opus = False
    return {
        "opus_loaded": opus,
        "ffmpeg": ffmpeg_exe(),
        "voice_recv": True,  # reaching this code means the import worked
    }


# ---------------------------------------------------------------- voice chat manager

class VoiceChat:
    """Joins General voice, listens, and speaks like a human."""

    def __init__(self, bot, agent_key=None):
        self.bot = bot
        # agent_key None = Aigent (the main manager: all agents, greets,
        # rotation). Set (research/script/voice/visual/editor/dm) = an
        # agent-bound manager: only that agent's ack clip, no rotation,
        # no greet-on-restart (Aigent's manager greets instead).
        self.agent_key = agent_key
        self._vcs = {}          # guild_id -> VoiceRecvClient
        self._sinks = {}        # guild_id -> ListenSink
        self._queue = asyncio.Queue(maxsize=MAX_QUEUE)
        self._consumer_task = None
        self._watchdog_task = None
        self._finalize_task = None
        self._speak_lock = asyncio.Lock()
        # Serialises channel.connect() for this manager: two
        # concurrent ensure_connected calls (watchdog + a join/greet
        # path, or a full-reconnect racing the watchdog) both saw
        # "no client" and both called connect() — the second raised
        # "Already connected to a voice channel" from discord.py's
        # voice-client cache (live: Voice Agent, 2026-12-04). The
        # lock makes the check-then-connect atomic per manager.
        self._connect_lock = asyncio.Lock()
        self._deaf_until = 0.0
        self._rejoin_pending = set()  # guild_ids with a rejoin scheduled
        self._opus_ok = None
        self._ffmpeg_path = ffmpeg_exe()
        self._ffmpeg_ok = self._ffmpeg_path is not None
        self._ack_clips = {}    # agent key -> cached ack audio bytes
        self._ack_task = None
        self._ack_reconciler_task = None
        self._ack_reconcile_idx = 0  # round-robin over missing clips
        self._greet_index = {}  # guild_id -> next greeting agent index
        self._last_greet = {}   # (guild_id, user_id) -> timestamp
        self._selftest = "not_run"
        # Which TTS engine spoke last (Gemini model name, "elevenlabs"
        # or "device-tts") — /health shows it. Edge-TTS is GONE
        # (strict Jarvis-voice-only rule, user 2026-12-05): the engine
        # string can never be an Edge voice again.
        self._tts_engine = ""
        # Live counters for /health (see _ZERO_COUNTERS for the fields).
        # Counters reset on restart; that is fine — they prove the LIVE
        # path since this process started, which is what matters.
        self._counters = dict(_ZERO_COUNTERS)
        self._counter_lock = threading.Lock()
        self._speaking_at = {}  # (guild_id, user_id) -> (time, frames)
        self._silent_alert_at = {}  # (guild_id, user_id) -> timestamp
        # --- receive-path recovery state (ALL per-manager / per-guild:
        # this class never assumes one global voice client, so the same
        # code runs unchanged for one bot or for six agent bots, each
        # with its own VoiceChat instance and its own voice client).
        self._udp_probes = {}   # guild_id -> (connection, callback)
        self._udp_last_seen = {}  # guild_id -> epoch of last UDP datagram
        self._speaking_last = {}  # guild_id -> epoch of last speaking event
        self._sink_deaths = {}  # guild_id -> [epoch, ...] reader died
        self._silent_speaking_log = {}  # guild_id -> [epoch, ...]
        self._last_full_reconnect_at = {}  # guild_id -> epoch
        self._connected_since = {}  # guild_id -> epoch of last connect
        self._udp_keepalive_counter = {}  # guild_id -> int
        self._udp_keepalive_task = None
        self._last_dave_reconcile = {}  # guild_id -> epoch of last attempt
        self._last_dave_reinit = {}  # guild_id -> epoch of last re-init
        self._dave_reinit_needed = {}  # guild_id -> epoch flag (NoGroup)
        self._last_ratchet_refresh = {}  # guild_id -> epoch of last refresh
        # Guilds whose DAVE decryptor failed a real packet since the
        # last refresh (guild_id -> epoch). Set on the reader thread
        # by the decryptor's on_decrypt_fail callback; consumed by
        # the watchdog reconciler, which force-refreshes the ratchets.
        self._ratchet_refresh_needed = {}
        # Guilds where a HUMAN in the channel has no DAVE decryptor
        # (guild_id -> epoch). A ratchet refresh cannot fix them —
        # they are not in the MLS group — so silent-speaking for
        # that guild escalates straight to a full reconnect.
        self._no_decryptor_human = {}
        # Frames kept across sink re-attaches (guild_id -> int): a
        # re-attach replaces the ListenSink, whose frame counter
        # starts at 0 — without this, /health shows frames 0 even
        # after the user WAS heard (live: turns finalized, frames 0).
        self._frames_kept = {}
        # Per-user frames kept across sink re-attaches
        # (guild_id -> {user_id: count}): the total above saves the
        # COUNT, but a re-attach wipes frames_by_user — live
        # 2026-12-04: 105 frames with frames_by_user {} because the
        # sink was replaced twice. WHO was heard must survive too.
        self._frames_by_user_kept = {}
        # Human/bot frame totals kept across sink re-attaches
        # (guild_id -> (human, bot)): same wipe problem, same fix.
        self._frames_split_kept = {}
        # Last understood turn, for /health diagnosis (see
        # _note_turn): {transcript, agent, outcome, at}.
        self._last_turn = {}

    # -- counters ----------------------------------------------------
    def _bump(self, name, amount=1):
        """Increment a live counter (thread-safe, never raises)."""
        try:
            with self._counter_lock:
                self._counters[name] = self._counters.get(name, 0) + amount
        except Exception:
            pass

    def _set_counter(self, name, value):
        """Set a counter to an exact value (last-seen diagnostics)."""
        try:
            with self._counter_lock:
                self._counters[name] = value
        except Exception:
            pass

    def _set_error(self, msg):
        """Remember the last voice error for /health (never raises)."""
        try:
            with self._counter_lock:
                self._counters["last_voice_error"] = (msg or "")[:200]
                self._counters["last_voice_error_at"] = time.strftime(
                    "%Y-%m-%d %H:%M:%S", time.gmtime())
        except Exception:
            pass

    def _clear_error(self, *prefixes):
        """Clear a STALE last_voice_error (never raises).

        The error field is sticky by design (last error wins), but a
        stale error lies: live, /health kept showing "watchdog:
        connected, not listening" AFTER hearing had recovered
        (audio_frames_received was climbing). Callers clear only the
        error class they just proved wrong — a TTS success must not
        hide a receive error and vice versa.
        """
        try:
            with self._counter_lock:
                cur = self._counters.get("last_voice_error") or ""
                if cur and any(cur.startswith(p) for p in prefixes):
                    self._counters["last_voice_error"] = ""
                    self._counters["last_voice_error_at"] = ""
        except Exception:
            pass

    def _clear_hearing_error(self):
        """A real audio frame just arrived — hearing works.

        Called from the sink (audio thread) on every frame; clears
        only receive-side errors the frame disproves. Never raises.
        """
        self._clear_error("watchdog:",
                          "speaking seen but zero audio frames")

    def _note_turn(self, transcript, agent_key, outcome):
        """Remember the last understood turn for /health diagnosis.

        transcript: what was heard (truncated); agent_key: the agent
        routed to (or None); outcome: where the turn ENDED —
        "bot-greeting", "unrouted-prompt", "routed", "reply-spoken",
        "reply-text-fallback", "reply-failed", "schedule",
        "work-question", "understand-failed", "unintelligible".
        Live 2026-12-04, 3 turns were understood and 0 replies
        spoken, and NOTHING recorded why — this is the record.
        Never raises.
        """
        try:
            self._last_turn = {
                "transcript": (transcript or "")[:120],
                "agent": agent_key,
                "outcome": outcome,
                "at": time.strftime("%Y-%m-%d %H:%M:%S",
                                    time.gmtime()),
            }
        except Exception:
            pass

    def _keep_sink_frames(self, guild_id):
        """Fold a dying sink's per-user + human/bot frames into the
        kept totals, so a re-attach / reconnect never wipes WHO was
        heard (frames_by_user {} with 105 frames, live 2026-12-04).
        Never raises.
        """
        try:
            sink = self._sinks.get(guild_id)
            if sink is None:
                return
            kept = self._frames_by_user_kept.setdefault(guild_id, {})
            try:
                for uid, n in dict(
                        getattr(sink, "frames_by_user", {}) or {}).items():
                    kept[int(uid)] = kept.get(int(uid), 0) + int(n or 0)
            except Exception:
                pass
            try:
                human, bot = self._frames_split_kept.get(
                    guild_id, (0, 0))
                self._frames_split_kept[guild_id] = (
                    human + int(getattr(sink, "frames_human", 0) or 0),
                    bot + int(getattr(sink, "frames_bot", 0) or 0))
            except Exception:
                pass
        except Exception:
            pass

    def note_voice_event(self):
        """A voice-state event arrived (someone joined/left voice)."""
        self._bump("voice_state_events_seen")

    def note_speaking_event(self, guild_id, user_id, ssrc=None):
        """A SPEAKING op arrived on the voice gateway (any state).

        Counted separately from note_speaking(): this proves the voice
        WEBSOCKET is delivering speaking events at all. If a user speaks
        and this counter never moves, the voice gateway path is dead —
        no sink re-attach can fix that, only a full reconnect.

        The event ALSO carries the speaker's SSRC — the second,
        independent mapping path (the ext's gateway hook is the
        first). A reconnect wipes vc._ssrc_to_id, and a missed op
        leaves it empty, so every repair chance counts: map it here.
        """
        try:
            self._bump("speaking_events_seen")
            self._speaking_last[guild_id] = time.time()
            if ssrc is not None:
                self._repair_ssrc(guild_id, user_id, ssrc,
                                  source="speaking-event")
        except Exception:
            pass

    # -- SSRC repair -----------------------------------------------
    def _decryptor_for(self, guild_id):
        """The DAVE-aware decryptor on a guild's reader (or None)."""
        try:
            vc = self._vcs.get(guild_id)
            if vc is None:
                return None
            reader = getattr(vc, "_reader", None)
            if reader is None:
                return None
            dec = getattr(reader, "decryptor", None)
            if isinstance(dec, DaveAwareDecryptor):
                return dec
            return None
        except Exception:
            return None

    def _repair_ssrc(self, guild_id, user_id, ssrc, source=""):
        """Map (ssrc -> user_id) on the guild's voice client.

        The voice gateway SPEAKING op is the only thing that maps a
        speaker's SSRC — and it is a single point of failure: a
        reconnect creates a brand-new client with an EMPTY map, a
        CLIENT_DISCONNECT removes the entry, and a lost op never
        adds it. Without the mapping, DaveAwareDecryptor drops
        EVERY packet from that speaker as unknown-SSRC before the
        sink ever sees it (live 2026-12-04: 56 drops, user speaking,
        zero frames). _add_ssrc also tells the packet router which
        user the SSRC belongs to, so the sink callback gets a real
        user instead of None. Idempotent; never raises.
        """
        try:
            ssrc = int(ssrc)
            user_id = int(user_id)
        except (TypeError, ValueError):
            return False
        try:
            vc = self._vcs.get(guild_id)
            if vc is None:
                return False
            try:
                if vc._ssrc_to_id.get(ssrc) == user_id:
                    return True  # already mapped
            except Exception:
                pass
            try:
                vc._add_ssrc(user_id, ssrc)
            except Exception as exc:
                self._bump("ssrc_repair_failed")
                print(f"[voice] ssrc repair failed in guild {guild_id}: "
                      f"{exc}")
                return False
            self._bump("ssrc_repaired")
            print(f"[voice] ssrc repaired: user {user_id} ssrc {ssrc} "
                  f"in guild {guild_id} ({source})")
            return True
        except Exception as exc:
            self._bump("ssrc_repair_failed")
            print(f"[voice] ssrc repair error: {exc}")
            return False

    def _heuristic_ssrc_repair(self, guild_id, user_id):
        """Map the speaker's SSRC from unknown-SSRC traffic.

        Used when a speaking event arrived but the SSRC is missing
        (no event carried it — e.g. the user was mid-utterance when
        the bot reconnected, so no fresh SPEAKING op ever comes).
        Sound ONLY when the channel holds exactly ONE human (the
        speaker) and exactly ONE unknown SSRC has fresh traffic
        (last 10s): with one human and one mystery SSRC, they must
        be the same speaker. Anything ambiguous -> no repair, the
        fail-loud path runs instead. Never raises.
        """
        try:
            vc = self._vcs.get(guild_id)
            if vc is None:
                return False
            try:
                channel = getattr(vc, "channel", None)
                members = list(getattr(channel, "members", []) or [])
            except Exception:
                return False
            try:
                self_id = getattr(getattr(self.bot, "user", None),
                                  "id", None)
            except Exception:
                self_id = None
            humans = [m for m in members
                      if not getattr(m, "bot", False)
                      and getattr(m, "id", None) != self_id]
            if len(humans) != 1:
                return False
            try:
                if int(getattr(humans[0], "id", 0) or 0) != int(user_id):
                    return False
            except (TypeError, ValueError):
                return False
            dec = self._decryptor_for(guild_id)
            if dec is None:
                return False
            try:
                unknown = dec.unknown_ssrcs(limit=5, recent_seconds=10)
            except Exception:
                return False
            if len(unknown) != 1:
                return False
            ssrc = next(iter(unknown))
            ok = self._repair_ssrc(guild_id, user_id, ssrc,
                                   source="heuristic-unknown-ssrc")
            if ok:
                self._bump("ssrc_repaired_heuristic")
            return ok
        except Exception as exc:
            print(f"[voice] heuristic ssrc repair error: {exc}")
            return False

    # -- connection health snapshot ---------------------------------
    def _conn_snapshot(self, vc):
        """Ground truth about ONE voice client (never raises).

        conn_state: the connection state machine (connected/disconnected)
        socket_reader_alive: the UDP reader THREAD still running? After
            any cleanup=True disconnect this thread is DEAD FOREVER for
            that VoiceConnectionState — register()/resume() cannot
            restart a finished thread, so a sink re-attach on such a
            client reports listening=True while zero datagrams can ever
            arrive. Only a brand-new VoiceClient fixes it.
        voice_ws_latency: voice-websocket heartbeat latency (None = the
            WS is gone / never heartbeated — SPEAKING ops cannot arrive)
        dave_protocol_version: >0 means DAVE (E2EE) media, which only
            the DAVE-aware decryptor can read (dave_decryptor below);
            the classic decryptor yields MLS ciphertext under DAVE.
        reader_error: the AudioReader/PacketRouter died with this error
            (usually an opus-decode failure on garbage decrypted data)
        dave_decryptor: True when the reader's decryptor is the
            DAVE-aware one (DaveAwareDecryptor) rather than the ext's
            classic PacketDecryptor.
        """
        snap = {"conn_state": None, "socket_reader_alive": None,
                "voice_ws_latency": None, "dave_protocol_version": 0,
                "voice_mode": None, "reader_error": "",
                "reader_active": None, "dave_decryptor": None,
                "dave_session_ready": None, "dave_session_status": None,
                "dave_epoch": None, "dave_pending_transitions": [],
                "dave_group_members": [], "dave_last_error": "",
                "dave_missing_decryptors": [], "dave_ssrc_to_id": {}}
        try:
            conn = getattr(vc, "_connection", None)
            if conn is not None:
                state = getattr(conn, "state", None)
                snap["conn_state"] = (getattr(state, "name", None)
                                      or str(state)) if state is not None \
                    else None
                reader_thread = getattr(conn, "_socket_reader", None)
                if reader_thread is not None:
                    try:
                        snap["socket_reader_alive"] = bool(
                            reader_thread.is_alive())
                    except Exception:
                        pass
                snap["dave_protocol_version"] = int(
                    getattr(conn, "dave_protocol_version", 0) or 0)
                mode = getattr(conn, "mode", None)
                if mode is not None and str(mode) != "MISSING":
                    snap["voice_mode"] = str(mode)
                # DAVE session truth: ready only after the handshake
                # (prepare_transition) ran; pending transitions are the
                # ones the gateway announced but we have not executed.
                try:
                    pending = getattr(conn, "dave_pending_transitions",
                                      None)
                    if pending:
                        snap["dave_pending_transitions"] = sorted(
                            int(k) for k in pending.keys())
                except Exception:
                    pass
                try:
                    session = getattr(conn, "dave_session", None)
                    if session is not None:
                        try:
                            ready = getattr(session, "ready", None)
                            snap["dave_session_ready"] = (
                                bool(ready) if ready is not None else None)
                        except Exception:
                            pass
                        try:
                            snap["dave_session_status"] = str(
                                session.status)
                        except Exception:
                            pass
                        try:
                            epoch = getattr(session, "epoch", None)
                            snap["dave_epoch"] = (
                                int(epoch) if epoch is not None else None)
                        except Exception:
                            pass
                        # Group members (user ids) the session knows
                        # about. Compare with the voice channel's
                        # member list: a speaker in the channel but
                        # NOT in this list has no decryptor either
                        # (the gateway has not announced them yet).
                        try:
                            members = session.get_user_ids()
                            if members:
                                snap["dave_group_members"] = [
                                    int(u) for u in members]
                        except Exception:
                            pass
                        # Members in the channel + group but WITHOUT
                        # a decryptor — the exact condition the
                        # ratchet refresh fixes. Non-empty + zero
                        # refreshes means the refresh never fired.
                        try:
                            snap["dave_missing_decryptors"] = (
                                self._members_without_decryptor(
                                    vc, session))
                        except Exception:
                            pass
                        # SSRC -> user id map the decryptor uses to
                        # pick the decryptor for each packet. If a
                        # packet's SSRC maps to an id with no
                        # decryptor, decrypt fails NoDecryptorForUser
                        # even when the real speaker has one.
                        try:
                            ssrc_map = getattr(vc, "_ssrc_to_id", None)
                            if ssrc_map:
                                snap["dave_ssrc_to_id"] = {
                                    str(int(k)): int(v)
                                    for k, v in dict(ssrc_map).items()}
                        except Exception:
                            pass
                except Exception:
                    pass
        except Exception:
            pass
        try:
            lat = vc.latency
            if lat is not None and lat != float("inf"):
                snap["voice_ws_latency"] = round(float(lat), 3)
        except Exception:
            pass
        try:
            reader = getattr(vc, "_reader", None)
            if reader is not None:
                snap["reader_active"] = bool(getattr(reader, "active",
                                                     False))
                err = getattr(reader, "error", None)
                if err is not None:
                    snap["reader_error"] = str(err)[:200]
                snap["dave_decryptor"] = isinstance(
                    getattr(reader, "decryptor", None),
                    DaveAwareDecryptor)
                decryptor = getattr(reader, "decryptor", None)
                if isinstance(decryptor, DaveAwareDecryptor):
                    try:
                        snap["dave_last_error"] = (
                            decryptor.last_error or "")
                    except Exception:
                        pass
        except Exception:
            pass
        return snap

    # -- UDP probe (layer-0 proof) -----------------------------------
    def _attach_udp_probe(self, guild, vc):
        """Count raw UDP datagrams arriving at the voice socket.

        Registered directly on the connection's SocketReader, so it is
        independent of the AudioReader / decrypt / decode chain: if the
        probe counts datagrams but frames stay 0, decrypt/decode is the
        failure; if the probe counts 0, nothing reaches the bot at all
        (dead socket / NAT mapping expired / zombie session).
        """
        try:
            conn = getattr(vc, "_connection", None)
            if conn is None:
                return
            self._detach_udp_probe(guild.id)

            def _cb(data, _gid=guild.id):
                try:
                    with self._counter_lock:
                        self._counters["udp_packets_seen"] = \
                            self._counters.get("udp_packets_seen", 0) + 1
                        self._counters["udp_last_seen_at"] = time.time()
                    self._udp_last_seen[_gid] = time.time()
                except Exception:
                    pass

            conn.add_socket_listener(_cb)
            self._udp_probes[guild.id] = (conn, _cb)
        except Exception as exc:
            print(f"[voice] udp probe attach failed: {exc}")

    def _detach_udp_probe(self, guild_id):
        """Remove this guild's UDP probe listener (never raises)."""
        try:
            entry = self._udp_probes.pop(guild_id, None)
            if entry is None:
                return
            conn, cb = entry
            try:
                conn.remove_socket_listener(cb)
            except Exception:
                pass
        except Exception:
            pass

    def _udp_last_seen(self, guild_id):
        return self._udp_last_seen.get(guild_id, 0.0)

    # -- sink-death bookkeeping --------------------------------------
    def _note_sink_death(self, guild_id):
        """Remember that the listen sink died (for escalation)."""
        try:
            now = time.time()
            log = self._sink_deaths.setdefault(guild_id, [])
            log.append(now)
            self._sink_deaths[guild_id] = [
                t for t in log if now - t < SINK_DEATH_WINDOW]
        except Exception:
            pass

    def _sink_deaths_recent(self, guild_id):
        """Sink deaths inside the window (0 when none)."""
        try:
            now = time.time()
            return len([t for t in self._sink_deaths.get(guild_id, [])
                        if now - t < SINK_DEATH_WINDOW])
        except Exception:
            return 0

    def _frames_total(self):
        total = 0
        try:
            total += sum(int(v or 0)
                         for v in self._frames_kept.values())
        except Exception:
            pass
        for sink in list(self._sinks.values()):
            try:
                total += sink.frames
            except Exception:
                pass
        return total

    def _frames_for_user(self, guild_id, user_id):
        sink = self._sinks.get(guild_id)
        if sink is None:
            return 0
        try:
            return sink.frames_by_user.get(user_id, 0)
        except Exception:
            return 0

    def _vc_status(self, guild_id, vc):
        """One voice client's truth for /health (never raises).

        The old status() snapshotted ONE client — when the bot sits
        in two servers' Generals, the deaf client was invisible.
        """
        try:
            snap = self._conn_snapshot(vc)
        except Exception:
            snap = {}
        out = {"guild_id": guild_id}
        try:
            guild = getattr(vc, "guild", None)
            out["guild_name"] = getattr(guild, "name", None)
        except Exception:
            out["guild_name"] = None
        try:
            channel = getattr(vc, "channel", None)
            out["channel"] = getattr(channel, "name", None)
        except Exception:
            out["channel"] = None
        try:
            out["listening"] = bool(vc.is_listening())
        except Exception:
            out["listening"] = False
        try:
            sink = self._sinks.get(guild_id)
            out["frames"] = int(getattr(sink, "frames", 0) or 0) + int(
                self._frames_kept.get(guild_id, 0) or 0)
            out["last_frame_at"] = float(
                getattr(sink, "last_frame_at", 0.0) or 0.0)
            _fbu = {}
            for _uid, _n in dict(
                    self._frames_by_user_kept.get(guild_id, {}) or {}
                    ).items():
                _fbu[str(int(_uid))] = (
                    _fbu.get(str(int(_uid)), 0) + int(_n or 0))
            for _uid, _n in dict(
                    getattr(sink, "frames_by_user", {}) or {}).items():
                _fbu[str(int(_uid))] = (
                    _fbu.get(str(int(_uid)), 0) + int(_n or 0))
            out["frames_by_user"] = _fbu
        except Exception:
            out["frames"] = 0
            out["last_frame_at"] = 0.0
            out["frames_by_user"] = {}
        out["dave_ssrc_to_id"] = snap.get("dave_ssrc_to_id", {})
        out["dave_group_members"] = snap.get("dave_group_members", [])
        out["dave_missing_decryptors"] = snap.get(
            "dave_missing_decryptors", [])
        out["dave_session_ready"] = snap.get("dave_session_ready")
        out["dave_epoch"] = snap.get("dave_epoch")
        out["voice_ws_latency"] = snap.get("voice_ws_latency")
        out["socket_reader_alive"] = snap.get("socket_reader_alive")
        out["reader_active"] = snap.get("reader_active")
        try:
            dec = self._decryptor_for(guild_id)
            out["dave_unknown_ssrcs"] = (
                dec.unknown_ssrcs(limit=5) if dec is not None else {})
        except Exception:
            out["dave_unknown_ssrcs"] = {}
        return out

    # -- status ------------------------------------------------------
    def status(self):
        """For /health: is the bot in a voice channel, and which one?

        Includes the live counters — they are the only proof the bot
        actually hears and speaks on real turns (the static opus/ffmpeg
        flags only prove the host libraries exist).
        """
        caps = _caps()
        caps["voice_selftest"] = self._selftest
        listening = False
        for vc in self._vcs.values():
            try:
                if vc.is_listening():
                    listening = True
            except Exception:
                pass
        with self._counter_lock:
            counters = dict(self._counters)
        # Handshake-patch counts are module-level (the patch is shared
        # by all managers) — merge them in so every status() shows them.
        for _key, _value in _HANDSHAKE_STATS.items():
            counters[_key] = counters.get(_key, 0) + _value
        counters["ack_clips_cached"] = len(self._ack_clips)
        counters["tts_engine"] = self._tts_engine
        # ROUND 6 — per-model 429/cooldown truth: which limit is hit
        # (rate-limit vs daily-quota), how long each model stays cool,
        # and the last reconnect reason (which manager reconnected is
        # in the Render logs; the reason is here in /health).
        try:
            _tts = get_tts_status(getattr(self, "agent_key", None))
            counters["tts_last_429"] = _tts["models"]
            counters["tts_cooldowns"] = {
                m: v["cooldown_remaining_seconds"]
                for m, v in _tts["models"].items() if v["cooling_down"]}
            counters["tts_quota_state"] = _tts["quota_state"]
        except Exception:
            counters["tts_last_429"] = {}
            counters["tts_cooldowns"] = {}
            counters["tts_quota_state"] = "unknown"
        counters["last_reconnect_reason"] = getattr(
            self, "_last_reconnect_reason", "")
        counters["listening"] = listening
        counters["audio_frames_received"] = self._frames_total()
        # Last audio frame received (any user) — 0 means never.
        try:
            counters["last_frame_at"] = max(
                [s.last_frame_at for s in self._sinks.values()] + [0.0])
        except Exception:
            counters["last_frame_at"] = 0.0
        # Per-user frame counts: whose audio actually reached a sink
        # (the total above cannot say whether the 29 frames were bot
        # tones or the user). Kept counts from replaced sinks are
        # merged in — a re-attach must not wipe WHO was heard.
        try:
            _fbu = {}
            for _gid, _kept in dict(
                    self._frames_by_user_kept).items():
                for _uid, _n in dict(_kept or {}).items():
                    _fbu[str(int(_uid))] = (
                        _fbu.get(str(int(_uid)), 0) + int(_n or 0))
            for sink in list(self._sinks.values()):
                for _uid, _n in dict(
                        getattr(sink, "frames_by_user", {}) or {}).items():
                    _fbu[str(int(_uid))] = (
                        _fbu.get(str(int(_uid)), 0) + int(_n or 0))
            counters["frames_by_user"] = _fbu
        except Exception:
            counters["frames_by_user"] = {}
        # Human vs bot frames (live sinks + kept): the only proof
        # the USER was heard, not just bot audio.
        try:
            _human = _bot = 0
            for _gid, (_h, _b) in dict(
                    self._frames_split_kept).items():
                _human += int(_h or 0)
                _bot += int(_b or 0)
            for sink in list(self._sinks.values()):
                _human += int(getattr(sink, "frames_human", 0) or 0)
                _bot += int(getattr(sink, "frames_bot", 0) or 0)
            counters["human_frames_received"] = _human
            counters["bot_frames_received"] = _bot
        except Exception:
            counters["human_frames_received"] = 0
            counters["bot_frames_received"] = 0
        # Last understood turn (transcript + routing outcome).
        try:
            counters["last_turn"] = dict(self._last_turn)
        except Exception:
            counters["last_turn"] = {}
        # Unknown SSRCs (whose packets the decryptor dropped).
        try:
            _unk = {}
            for _gid in list(self._vcs.keys()):
                _dec = self._decryptor_for(_gid)
                if _dec is not None:
                    for _s, _c in _dec.unknown_ssrcs(limit=5).items():
                        _unk[_s] = _unk.get(_s, 0) + int(_c)
            counters["dave_unknown_ssrcs"] = _unk
        except Exception:
            counters["dave_unknown_ssrcs"] = {}
        # Per-voice-client truth (one entry per guild — the old
        # single-vc snapshot hid which guild's client was deaf).
        try:
            counters["voice_clients"] = [
                self._vc_status(_gid, _vc)
                for _gid, _vc in list(self._vcs.items())]
        except Exception:
            counters["voice_clients"] = []
        for vc in self._vcs.values():
            try:
                if vc.is_connected() and vc.channel is not None:
                    out = {"voice_connected": True,
                           "voice_channel": vc.channel.name}
                    out.update(caps)
                    out.update(counters)
                    # Per-client connection truth (see _conn_snapshot):
                    # state machine, UDP reader thread, WS heartbeat,
                    # DAVE version, reader error. These are what prove
                    # the LIVE path — the static flags cannot.
                    try:
                        out.update(self._conn_snapshot(vc))
                    except Exception:
                        pass
                    return out
            except Exception:
                continue
        out = {"voice_connected": False, "voice_channel": None}
        out.update(caps)
        out.update(counters)
        out.update({"conn_state": None, "socket_reader_alive": None,
                    "voice_ws_latency": None, "dave_protocol_version": 0,
                    "voice_mode": None, "reader_error": "",
                    "reader_active": None, "dave_decryptor": None,
                    "dave_session_ready": None, "dave_session_status": None,
                    "dave_epoch": None, "dave_pending_transitions": [],
                    "dave_group_members": [], "dave_last_error": "",
                    "dave_missing_decryptors": [], "dave_ssrc_to_id": {}})
        return out

    def _push_status(self):
        """Publish the current voice state to /health (never raises).

        ONLY the Aigent manager publishes the top-level status: the
        six agent managers have their own counters, and if they
        pushed too, /health's top-level numbers would be whichever
        manager pushed last (live: dave_decrypt_ok flickering
        6 -> 49 -> 6 -> 42 between reads, rtcp_fail jumping
        87 -> 52 -> 112). Agent state reaches /health through
        voice_hub's per-agent aggregate instead (30s loop).
        """
        if self.agent_key is not None:
            return
        try:
            set_health_status(**self.status())
        except Exception:
            pass

    # -- startup -----------------------------------------------------
    async def start(self):
        """Join General voice in every guild + start background tasks."""
        install_dave_handshake_patch()
        if not voice_enabled():
            print("[voice] voice disabled (VOICE_ENABLED=0)")
            return
        self._check_audio_libs()
        _maybe_force_classic()
        for guild in list(self.bot.guilds):
            try:
                await self.ensure_connected(guild)
            except Exception as exc:
                print(f"[voice] join failed in {guild.name}: {exc}")
        if self._consumer_task is None:
            self._consumer_task = asyncio.create_task(self._consumer())
        if self._finalize_task is None:
            self._finalize_task = asyncio.create_task(self._finalize_loop())
        if self._watchdog_task is None:
            self._watchdog_task = asyncio.create_task(self._watchdog())
        if self._ack_task is None:
            self._ack_task = asyncio.create_task(self._warm_ack_clips())
        if self._ack_reconciler_task is None:
            self._ack_reconciler_task = asyncio.create_task(
                self._ack_reconciler_loop())
        if self._udp_keepalive_task is None:
            # Our own UDP keepalive (the library's sleeps ~83 min) —
            # keeps the NAT/session mapping alive so inbound RTP keeps
            # flowing. One task for this manager, per-client sends.
            self._udp_keepalive_task = asyncio.create_task(
                self._udp_keepalive_loop())
        # One silent self-test: proves the whole play path (ffmpeg spawn
        # -> opus encode -> send) without making any audible sound. It
        # plays only AFTER the startup ratchet refresh (see
        # _startup_refresh_and_selftest): the tone is the cross-bot
        # hearing proof — if it played first, it would be exactly the
        # traffic that fails (members who joined after the last
        # prepare have no decryptor; live: 30 fails, 0 ok).
        try:
            asyncio.create_task(self._startup_refresh_and_selftest())
        except Exception:
            pass
        self._push_status()
        print("[voice] voice chat started (General voice, always on)")

    async def _startup_refresh_and_selftest(self, refresh_delay=6,
                                            tone_delay=2):
        """Refresh DAVE ratchets, then play the self-test tone.

        Waits `refresh_delay` seconds after start() (the gateway
        needs a moment to announce group membership), refreshes the
        decryptor map in every connected guild, waits `tone_delay`
        more seconds (so the OTHER bot's refresh has landed too),
        then plays the tone in the first connected guild. The tone
        is the cross-bot hearing proof: the other bot's
        dave_decrypt_ok must rise when it plays. Never raises.
        """
        try:
            await asyncio.sleep(refresh_delay)
            for guild in list(self.bot.guilds):
                try:
                    vc = self._vcs.get(guild.id)
                    if vc is not None and vc.is_connected():
                        self._refresh_dave_ratchets(
                            guild, reason="startup")
                except Exception:
                    continue
            await asyncio.sleep(tone_delay)
            for guild in list(self.bot.guilds):
                vc = self._vcs.get(guild.id)
                if vc is not None and vc.is_connected():
                    await self.run_selftest(guild)
                    break
        except Exception as exc:
            print(f"[voice] startup self-test error: {exc}")

    def _check_audio_libs(self):
        self._opus_ok = ensure_opus_loaded()
        if not self._ffmpeg_ok:
            print("[voice] ffmpeg NOT found — speaking will not work "
                  "(imageio-ffmpeg missing?)")
        print(f"[voice] audio libs: opus={self._opus_ok} "
              f"ffmpeg={self._ffmpeg_ok}")

    # -- instant ack -------------------------------------------------
    # Gap between ack-clip Gemini calls: seven managers warming at
    # once 429s the shared Gemini project (live: every clip failed
    # HTTP 429 at boot), so the calls are spread out.
    ACK_CLIP_GAP_SECONDS = 3

    async def _warm_ack_clips(self, stagger_unit=10, retry_delay=45):
        """Pre-generate one short ack clip per agent (own voice each).

        Runs once in the background at startup. Each clip is generated
        with that agent's OWN key and cached — later acks cost NO Gemini
        call, they just play the cached bytes. Any failure is silent:
        that agent simply gets no ack clip.

        Staggered on purpose: seven managers warming at once 429s the
        shared Gemini project (live: every clip failed HTTP 429 at
        boot). Agent-bound managers wait their turn (agent index x
        stagger_unit seconds) and warm ONLY their own clip. The Aigent
        manager warms NOTHING at boot — it only needs the clips as a
        fallback when an agent manager is missing, and warming all six
        at once was the biggest single 429 contributor. The persistent
        reconciler (_ack_reconciler_loop) fills every missing clip at
        one per minute, forever, so a 429 at boot is a delay, not a
        permanent loss. One retry pass retry_delay seconds later
        recovers clips lost to a 429.
        """
        if self.agent_key is None:
            # Aigent manager: bulk warm-up skipped by design (see above).
            print("[voice] ack warm-up skipped (Aigent manager — "
                  "reconciler fills clips 1/min)")
            return
        try:
            if self.agent_key is not None and stagger_unit:
                try:
                    idx = [a.key for a in AGENTS].index(self.agent_key)
                except ValueError:
                    idx = 0
                await asyncio.sleep(idx * stagger_unit)
            clips = await asyncio.to_thread(self._gen_ack_clips_sync)
            self._ack_clips.update(clips)
            if clips:
                print(f"[voice] ack clips ready for: "
                      f"{', '.join(sorted(clips))}")
            missing = [a.key for a in AGENTS
                       if (self.agent_key is None
                           or a.key == self.agent_key)
                       and a.key not in self._ack_clips]
            if missing:
                if retry_delay:
                    await asyncio.sleep(retry_delay)
                clips = await asyncio.to_thread(self._gen_ack_clips_sync)
                self._ack_clips.update(clips)
                if clips:
                    print(f"[voice] ack clips retry ready for: "
                          f"{', '.join(sorted(clips))}")
        except Exception as exc:
            print(f"[voice] ack warm-up failed ({exc})")

    def _reconcile_one_ack_clip(self):
        """Generate ONE missing ack clip (sync, one TTS call chain).

        Returns True when a clip was cached. The reconciler loop calls
        this once a minute: if the clip 429s, the next minute tries the
        NEXT missing clip (round-robin), so one bad key/model can never
        starve the others. Never raises.
        """
        try:
            missing = [a for a in AGENTS
                       if (self.agent_key is None
                           or a.key == self.agent_key)
                       and a.key not in self._ack_clips]
            if not missing:
                return False
            agent = missing[self._ack_reconcile_idx % len(missing)]
            self._ack_reconcile_idx += 1
            audio = self._tts_sync(agent.ack, agent.voice,
                                   agent_key=agent.key, timeout=25)
            if audio:
                self._ack_clips[agent.key] = audio
                print(f"[voice] ack clip recovered for {agent.key}")
                return True
            return False
        except Exception as exc:
            print(f"[voice] ack reconcile failed: {exc}")
            return False

    async def _ack_reconciler_loop(self):
        """Persistent ack-clip reconciler: one missing clip per minute.

        The boot warm-up is one-shot — live it 429'd all 12 clips and
        NOTHING retried for 19 minutes (tts_ok stayed 1, tts_failed 11),
        so the bots could not ack at all until the next deploy. This
        loop converges instead: one TTS call chain per minute, forever,
        until every clip is cached. One call a minute cannot 429 the
        project the way seven managers at boot did.

        ROUND 6 — the loop start is staggered across managers (agent
        index x 8s) so the seven loops do not fire in the same second,
        and a minute where every model is cooling down costs nothing
        (_tts_sync returns without an HTTP call or a tts_failed bump).
        """
        # Stagger: agent index x 8s (Aigent last) so the seven
        # reconciler loops never align on the same second.
        try:
            _idx = ([a.key for a in AGENTS].index(self.agent_key)
                    if self.agent_key else 6)
        except ValueError:
            _idx = 6
        await asyncio.sleep(60 + _idx * 8)
        while True:
            try:
                await asyncio.to_thread(self._reconcile_one_ack_clip)
            except Exception as exc:
                print(f"[voice] ack reconciler loop failed: {exc}")
            await asyncio.sleep(60)

    def _tts_sync(self, text, voice, agent_key=None, timeout=60):
        """generate_speech with tts_ok/tts_failed counting (sync).

        Returns audio bytes or None. Never raises. `timeout` is the
        per-model-attempt cap — the ack-clip warm-up passes a short
        one (best-effort: a slow endpoint must not stall the whole
        warm-up for minutes); live replies use the full 60s.
        """
        # ROUND 6 — when every Gemini TTS model is cooling down after
        # 429s, there is NO attempt to make: generate_speech would
        # return instantly with "cooling down" for each model, and
        # counting that as a tts_failed would pollute the counter
        # (live 2026-12-05 the ack reconciler's 1/min retries kept
        # tts_failed climbing with no user turn at all). The caller
        # treats this exactly like a TTS failure (text fallback) —
        # the /health tts_* fields say WHY (quota state + cooldowns).
        try:
            if tts_all_cooling_down(agent_key):
                print("[voice] TTS skipped — all models cooling down "
                      "(see /health tts_quota_state)")
                return None
        except Exception:
            pass
        try:
            audio, reason = generate_speech(text, voice,
                                            agent_key=agent_key,
                                            timeout=timeout)
        except Exception as exc:
            self._bump("tts_failed")
            self._set_error(f"TTS error: {exc}")
            return None
        if audio:
            self._bump("tts_ok")
            # Record which engine spoke (Gemini model, elevenlabs or
            # device-tts) — /health publishes it so the next check
            # shows which Jarvis voice source spoke. Edge is gone.
            self._tts_engine = reason
            # A success proves the TTS path is healthy again — clear
            # any stale TTS error (it must not hide behind the
            # last-failure text while the bot is speaking fine).
            self._clear_error("TTS")
            return audio
        self._bump("tts_failed")
        # Surface the real reason (model + status/timeout) instead of
        # the generic line — /health is the only TTS diagnostic. The
        # agent KEY NAME (never the key value) is appended so a 429 can
        # be traced to one agent's key vs the shared project quota.
        self._set_error(
            f"TTS returned no audio ({reason}) [key={agent_key or 'shared'}]")
        return None

    async def _tts(self, text, voice, agent_key=None):
        """generate_speech with tts_ok/tts_failed counting (async)."""
        return await asyncio.to_thread(self._tts_sync, text, voice,
                                       agent_key)

    def _gen_ack_clips_sync(self):
        clips = {}
        attempted = 0
        for agent in AGENTS:
            if (self.agent_key is not None
                    and agent.key != self.agent_key):
                continue  # agent-bound: only this agent's clip
            if agent.key in self._ack_clips:
                continue  # already cached — never burn a TTS call twice
            if attempted:
                # Spread the Gemini calls (see ACK_CLIP_GAP_SECONDS).
                time.sleep(self.ACK_CLIP_GAP_SECONDS)
            attempted += 1
            # Best-effort warm-up: 25s per model attempt, so a slow
            # endpoint cannot stall the whole warm-up for minutes
            # (live: 1 clip in 5 min at the 60s cap). Live replies
            # still use the full timeout via _tts().
            audio = self._tts_sync(agent.ack, agent.voice,
                                   agent_key=agent.key, timeout=25)
            if audio:
                clips[agent.key] = audio
        return clips

    async def _play_ack(self, guild, agent):
        """Play the cached ack clip for `agent` (instant response).

        Returns True when a clip played. No network, no Gemini call —
        this is what makes the bot answer in under a second. A played
        ack IS an audible reply: it bumps acks_spoken AND
        replies_spoken, so the counter tells the truth about what the
        user heard (live 2026-12-04: the user heard the bot speak
        twice while replies_spoken stayed 0).
        """
        clip = self._ack_clips.get(agent.key)
        if not clip:
            return False
        try:
            played = await self._play_audio(guild, clip)
        except Exception as exc:
            print(f"[voice] ack play failed ({exc})")
            return False
        if played:
            self._bump("acks_spoken")
            self._bump("replies_spoken")
        return played

    # -- greet rotation ----------------------------------------------
    def pick_greet_agent(self, guild_id):
        """Next agent to greet by voice (round-robin per guild).

        Only ONE agent greets per join, each in its own voice — the
        rotation makes the greeting feel different every time.
        An agent-bound manager always greets as its own agent.
        """
        if self.agent_key is not None:
            agent = BY_KEY.get(self.agent_key)
            if agent is not None:
                return agent
        idx = self._greet_index.get(guild_id, 0)
        agent = AGENTS[idx % len(AGENTS)]
        self._greet_index[guild_id] = idx + 1
        return agent

    def should_greet(self, guild_id, user_id, now=None):
        """At most one spoken greeting per user per 10 minutes.

        Stops greeting spam when someone's connection flaps (join/leave
        repeatedly). Returns True only when this join gets a greeting.
        The hub-level cooldown (_GREET_COOLDOWNS) is checked FIRST so
        different managers (Aigent + agent bots) never greet the same
        user separately; the per-manager dict is kept as well.
        """
        now = now if now is not None else time.time()
        key = (guild_id, user_id)
        hub_last = _GREET_COOLDOWNS.get(key, 0)
        if now - hub_last < GREET_COOLDOWN_SECONDS:
            return False
        last = self._last_greet.get(key, 0)
        if now - last < GREET_COOLDOWN_SECONDS:
            return False
        self._last_greet[key] = now
        _GREET_COOLDOWNS[key] = now
        return True

    # -- self-test ---------------------------------------------------
    async def run_selftest(self, guild):
        """Play a short quiet TONE on the voice client.

        Proves ffmpeg spawns, opus encodes, and audio reaches Discord —
        and, unlike the old silent self-test, proves the player actually
        RAN: _play_audio now verifies the player was observed playing
        for a real duration (a dead player "plays" silence instantly).
        A user in the channel hears a soft beep at (re)connect.
        """
        try:
            ok = await self._play_audio(guild, _tone_wav(), suffix=".wav")
            self._selftest = "ok" if ok else "fail"
        except Exception as exc:
            print(f"[voice] self-test error: {exc}")
            self._selftest = "fail"
        self._push_status()
        print(f"[voice] self-test: {self._selftest}")
        return self._selftest == "ok"

    # -- join / stay -------------------------------------------------
    def find_voice_channel(self, guild):
        """General voice channel, else the first joinable voice channel."""
        forced = os.environ.get("VOICE_CHANNEL_ID", "").strip()
        if forced:
            try:
                ch = guild.get_channel(int(forced))
                if ch is not None and isinstance(ch, discord.VoiceChannel):
                    return ch
            except (ValueError, TypeError):
                pass
        for ch in guild.voice_channels:
            if ch.name.lower() == VOICE_CHANNEL_NAME:
                return ch
        me = guild.me
        for ch in guild.voice_channels:
            try:
                perms = ch.permissions_for(me)
                if perms.connect and perms.speak:
                    return ch
            except Exception:
                continue
        return None

    async def ensure_connected(self, guild):
        """Connect to the guild's General voice + start listening.

        Serialised by _connect_lock: without it, two concurrent
        callers both see "no client" and both call channel.connect(),
        and the second raises "Already connected to a voice channel".
        """
        async with self._connect_lock:
            return await self._ensure_connected_inner(guild)

    async def _ensure_connected_inner(self, guild):
        if not voice_enabled():
            return None
        vc = self._vcs.get(guild.id)
        if vc is not None:
            try:
                if vc.is_connected():
                    self._ensure_listening(guild, vc)
                    self._attach_udp_probe(guild, vc)
                    self._connected_since.setdefault(guild.id, time.time())
                    return vc
            except Exception:
                pass
            # DISCONNECT FIRST: discord.py keeps a voice client in its
            # voice-client cache until disconnect()/cleanup() runs —
            # dropping our reference without it leaves a zombie in the
            # cache, and the next channel.connect() raises
            # "Already connected to a voice channel" forever (live:
            # Voice + Editor stranded out of voice while the watchdog
            # retried every 30s). Best-effort, never raises.
            try:
                res = vc.disconnect(force=True)
                if asyncio.iscoroutine(res):
                    await res
            except Exception:
                try:
                    vc.cleanup()
                except Exception:
                    pass
            self._detach_udp_probe(guild.id)
            self._vcs.pop(guild.id, None)
            self._sinks.pop(guild.id, None)
        channel = self.find_voice_channel(guild)
        if channel is None:
            print(f"[voice] no joinable voice channel in {guild.name}")
            self._set_error("voice join failed: no joinable voice "
                            "channel")
            self._bump("join_failures")
            return None
        try:
            from discord.ext.voice_recv import VoiceRecvClient
            vc = await channel.connect(cls=VoiceRecvClient,
                                       timeout=20, reconnect=True)
        except Exception as exc:
            print(f"[voice] connect failed #{channel.name} "
                  f"in {guild.name}: {exc}")
            # Fail-loud in /health: a bot stuck out of voice must say
            # WHY, or the next diagnosis is blind again.
            self._set_error(f"voice join failed: {exc}")
            self._bump("join_failures")
            return None
        self._vcs[guild.id] = vc
        self._connected_since[guild.id] = time.time()
        # A successful join proves the stale join/reconnect errors
        # wrong — clear them so /health stops showing "voice join
        # failed: Already connected" while the bot IS connected.
        self._clear_error("voice join failed", "full reconnect")
        self._ensure_listening(guild, vc)
        self._attach_udp_probe(guild, vc)
        try:
            snap = self._conn_snapshot(vc)
            print(f"[voice] joined #{channel.name} in {guild.name} — "
                  f"listening (dave={snap['dave_protocol_version']} "
                  f"mode={snap['voice_mode']} "
                  f"ws_latency={snap['voice_ws_latency']})")
        except Exception:
            print(f"[voice] joined #{channel.name} in {guild.name} — "
                  "listening")
        # Members already sitting in the channel never fire a join
        # event for us (e.g. bot restarted while the user was in
        # voice) — greet them now, in the background, never blocking.
        asyncio.create_task(self._greet_present(guild))
        self._push_status()
        return vc

    def _ensure_listening(self, guild, vc):
        """Start the listen sink on an already-connected voice client."""
        try:
            if vc.is_listening():
                # Reader already running — make sure it has the
                # DAVE-aware decryptor (a failed install on the first
                # attempt must not leave it classic forever).
                self._install_dave_decryptor(guild, vc)
                return
        except Exception:
            pass
        try:
            sink = ListenSink(
                on_frame=self._clear_hearing_error,
                bump=self._bump, set_stat=self._set_counter,
                allow_bot=lambda uid, gid=guild.id:
                bot_turns_allowed(gid) and uid in _BOT_USER_IDS)
            vc.listen(sink.sink)
            self._sinks[guild.id] = sink
            self._bump("sink_attaches")
            self._install_dave_decryptor(guild, vc)
        except Exception as exc:
            print(f"[voice] listen failed in {guild.name}: {exc}")

    def _install_dave_decryptor(self, guild, vc):
        """Swap the reader's classic decryptor for the DAVE-aware one.

        The ext builds a classic PacketDecryptor in AudioReader.__init__;
        under DAVE that decryptor yields MLS ciphertext, which kills the
        reader at opus-decode. Installing here (right after listen())
        covers fresh connects, force_relisten, and full reconnects —
        every path funnels through _ensure_listening. Idempotent: a
        reader that already has one keeps it. Returns True when the
        reader has a DAVE-aware decryptor afterwards.
        """
        try:
            reader = getattr(vc, "_reader", None)
            if reader is None:
                return False
            old = getattr(reader, "decryptor", None)
            if old is None:
                return False
            if isinstance(old, DaveAwareDecryptor):
                self._install_dave_ws_observer(guild, vc)
                return True
            reader.decryptor = DaveAwareDecryptor(
                vc, old, bump=lambda name: self._bump(name),
                on_decrypt_fail=lambda user_id, vc=vc:
                self._flag_ratchet_refresh(vc, user_id))
            self._install_dave_ws_observer(guild, vc)
            return True
        except Exception as exc:
            print(f"[voice] dave decryptor install failed: {exc}")
            return False

    def _install_dave_ws_observer(self, guild, vc):
        """Observe (never block) the voice websocket's DAVE traffic.

        discord.py 2.7.1 processes DAVE welcome/commit on the voice WS
        but the handshake patch can only fire when those messages
        ARRIVE — live, the session stays pending with epoch 0, so we
        need proof of whether the server sends anything at all. This
        wraps (per voice client, idempotent):
        - ws._hook: counts JSON DAVE ops (READY 2, SESSION_DESCRIPTION
          4, PREPARE_TRANSITION 21, EXECUTE_TRANSITION 22,
          PREPARE_EPOCH 24) — the hook is chained, the original still
          runs.
        - ws.received_binary_message: counts binary MLS ops (25
          external sender, 27 proposals, 29 commit, 30 welcome) and
          CATCHES their exceptions — discord.py has no try/except
          there, so a process_proposals NoGroup raise would kill the
          WS poll task while UDP keeps flowing (connected but deaf).
          A NoGroup error flags the guild for a session re-init (see
          _reconcile_dave_session). Never raises, never blocks the WS.
        """
        try:
            ws = getattr(vc, "ws", None)
            if ws is None:
                return False
            if getattr(ws, "_dave_observer_installed", False):
                return True
            orig_hook = getattr(ws, "_hook", None)

            async def _hook(_ws, msg):
                try:
                    op = msg.get("op") if isinstance(msg, dict) else None
                    if op == 2:
                        self._bump("dave_ws_ready")
                    elif op == 4:
                        self._bump("dave_ws_session_desc")
                    elif op == 21:
                        self._bump("dave_ws_prepare_transition")
                    elif op == 22:
                        self._bump("dave_ws_execute_transition")
                    elif op == 24:
                        self._bump("dave_ws_prepare_epoch")
                except Exception:
                    pass
                if orig_hook is not None:
                    try:
                        await orig_hook(_ws, msg)
                    except Exception:
                        pass

            ws._hook = _hook
            orig_rbm = getattr(ws, "received_binary_message", None)
            if orig_rbm is not None:
                async def _rbm(msg):
                    op = None
                    try:
                        op = msg[2] if len(msg) > 2 else None
                        if op == 25:
                            self._bump("dave_ws_mls_external_sender")
                        elif op == 27:
                            self._bump("dave_ws_mls_proposals")
                        elif op == 29:
                            self._bump("dave_ws_mls_commit")
                        elif op == 30:
                            self._bump("dave_ws_mls_welcome")
                    except Exception:
                        pass
                    try:
                        return await orig_rbm(msg)
                    except Exception as exc:
                        # NEVER let a DAVE binary error kill the WS
                        # poll task — see docstring.
                        try:
                            text = str(exc)
                            if op == 27:
                                self._bump(
                                    "dave_ws_mls_proposals_error")
                            elif op == 29:
                                self._bump("dave_ws_mls_commit_error")
                            elif op == 30:
                                self._bump("dave_ws_mls_welcome_error")
                            self._set_counter("dave_ws_last_error",
                                              text[:200])
                            if "NoGroup" in text:
                                self._dave_reinit_needed[guild.id] = \
                                    time.time()
                        except Exception:
                            pass
                        return None

                ws.received_binary_message = _rbm
            ws._dave_observer_installed = True
            return True
        except Exception as exc:
            print(f"[voice] dave ws observer install failed: {exc}")
            return False

    def force_relisten(self, guild, vc=None):
        """Stop the current reader (if any) and attach a fresh sink.

        Used when the bot is connected but deaf: the reader thread can
        die silently (router error, reconnect) while is_connected()
        stays True — the watchdog and the speaking check call this to
        get hearing back. Returns True when a fresh sink is attached.
        """
        try:
            vc = vc or self._vcs.get(guild.id)
            if vc is None:
                return False
            try:
                if vc.is_listening():
                    vc.stop_listening()
            except Exception:
                pass
            # Keep the old sink's frame count: a re-attach replaces
            # the ListenSink (counter restarts at 0), so without this
            # /health shows frames 0 even after the user WAS heard
            # (live: turns finalized, frames 0, because the watchdog
            # re-attached mid-utterance). Frames are proof of hearing
            # — they must survive the re-attach.
            old_sink = self._sinks.get(guild.id)
            if old_sink is not None:
                try:
                    self._frames_kept[guild.id] = \
                        self._frames_kept.get(guild.id, 0) + \
                        int(getattr(old_sink, "frames", 0) or 0)
                except Exception:
                    pass
                # Keep WHO was heard, not just how much (see
                # _keep_sink_frames): the per-user map wipes with
                # the sink, and /health showed frames 105 with
                # frames_by_user {} because of it.
                self._keep_sink_frames(guild.id)
            self._sinks.pop(guild.id, None)
            self._ensure_listening(guild, vc)
            try:
                ok = bool(vc.is_listening())
            except Exception:
                ok = False
            if not ok:
                # A re-attach that leaves the reader not-listening
                # is worthless — and the old code reported success
                # anyway (listening=False at 17:48 IST while the
                # watchdog believed it had fixed hearing). One retry,
                # then admit failure so the watchdog escalates to a
                # full reconnect instead of looping re-attaches.
                try:
                    time.sleep(1)
                    self._ensure_listening(guild, vc)
                    ok = bool(vc.is_listening())
                except Exception:
                    ok = False
            if ok:
                self._bump("sink_reattaches")
            else:
                self._bump("sink_reattach_failed")
                self._set_error("sink re-attach failed (not listening)")
            print(f"[voice] force relisten in {guild.name}: "
                  f"listening={ok}")
            return ok
        except Exception as exc:
            print(f"[voice] force relisten failed: {exc}")
            return False

    async def greet_voice_member(self, guild, member, channel):
        """Spoken greeting for a member who joined the bot's voice channel.

        Returns True when the greeting was SPOKEN. When speaking fails
        (TTS/playback), the greeting is posted as TEXT in the agents
        channel instead — the bot NEVER stays silent on a join. The
        10-minute per-user cooldown still applies.
        """
        if member is None or getattr(member, "bot", False):
            return False
        if channel is None or not self.is_in_channel(guild, channel):
            return False
        if not self.should_greet(guild.id, member.id):
            return False
        agent = self.pick_greet_agent(guild.id)
        # Time-of-day greeting in IST, then the agent's own line — ONE
        # agent greets (round-robin), never all six at once.
        day_greet = ist_time_greeting()
        spoken = False
        try:
            spoken = await self.play_text(
                guild,
                f"{day_greet}! " + agent.voice_greet.format(
                    mention=member.display_name),
                agent.voice,
                agent_key=agent.key,
            )
        except Exception as exc:
            print(f"[voice-greet] play failed: {exc}")
        if spoken:
            self._bump("joins_greeted")
            print(f"[voice-greet] spoken greeting by {agent.name} "
                  f"for {member.display_name}")
            return True
        # Spoken greeting failed — text fallback, never silence.
        try:
            from bot import _target_channel, send_as_agent
            ch = await _target_channel(guild)
            if ch is not None:
                await send_as_agent(
                    ch, agent,
                    f"{day_greet}! " + agent.welcome_back.format(
                        mention=member.mention))
                self._bump("joins_greeted_text")
                print(f"[voice-greet] text fallback greeting by "
                      f"{agent.name}")
        except Exception as exc:
            print(f"[voice-greet] text fallback failed: {exc}")
            self._set_error("greet failed (voice + text)")
        return False

    async def _greet_present(self, guild):
        """Greet non-bot members already in the bot's voice channel.

        Covers restarts: if Render restarts the bot while the user is
        already sitting in General voice, their join event happened
        before the bot was there — without this they would never get a
        greeting. At most 3 members, cooldown respected.
        Agent-bound managers never greet on restart — Aigent's manager
        greets; agent bots must not each greet on restart.
        """
        if self.agent_key is not None:
            return
        try:
            vc = self._vcs.get(guild.id)
            if vc is None or vc.channel is None:
                return
            for member in list(vc.channel.members)[:3]:
                if getattr(member, "bot", False):
                    continue
                try:
                    await self.greet_voice_member(guild, member,
                                                  vc.channel)
                except Exception:
                    continue
        except Exception as exc:
            print(f"[voice] greet-present failed: {exc}")

    async def _post_voice_error(self, guild, text):
        """Post a short fail-loud message to the agents text channel.

        ROUND 5 — hub-level throttle: the SAME line is posted at most
        ONCE per guild per 5 minutes across ALL seven managers
        (shared _VOICE_ERROR_POSTS). Live 2026-12-05 every manager's
        watchdog posted "Voice connection-ta notun kore lagalam" on
        its own, so the user saw the same line again and again. A
        suppressed repeat is logged, never raised. The line is
        text-only by design — it is NEVER spoken (no second channel
        for the same event).
        """
        try:
            now = time.time()
            sig = re.sub(r"\s+", " ", (text or "").strip())[:40]
            key = (guild.id, sig)
            last = _VOICE_ERROR_POSTS.get(key, 0)
            if now - last < VOICE_ERROR_POST_THROTTLE_SECONDS:
                print(f"[voice] error post suppressed (hub throttle): "
                      f"'{sig}'")
                return False
            _VOICE_ERROR_POSTS[key] = now
            from bot import _target_channel, send_as_agent
            from personas import BY_KEY
            channel = await _target_channel(guild)
            if channel is not None:
                await send_as_agent(channel, BY_KEY["voice"], text)
                return True
            return False
        except Exception as exc:
            print(f"[voice] error post failed: {exc}")
            return False

    def note_speaking(self, guild_id, user_id, ssrc=None):
        """A Discord speaking event arrived for a user (gateway).

        The speaking event comes over the voice gateway; audio frames
        come over UDP. If frames do NOT follow a speaking event, the
        receive path is broken — that is exactly "the bot hears
        nothing". A background check proves it within seconds.

        Repair the SSRC mapping FIRST (the event carries the exact
        SSRC): if the map is empty, the frames check 5s later would
        fail even though the gateway path is fine — the packets were
        dropped as unknown-SSRC before the sink.
        """
        try:
            if ssrc is not None:
                self._repair_ssrc(guild_id, user_id, ssrc,
                                  source="speaking-start")
            key = (guild_id, user_id)
            frames_now = self._frames_for_user(guild_id, user_id)
            self._speaking_at[key] = (time.time(), frames_now)
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is not None:
                loop.create_task(
                    self._check_speaking_frames(guild_id, user_id,
                                                frames_now))
        except Exception:
            pass

    async def _check_speaking_frames(self, guild_id, user_id, frames_then):
        """5s after a speaking event: did any audio frames arrive?

        If not, the bot is connected but deaf — re-attach the sink and
        say so in text (fail-loud). Alert at most once per user per
        5 minutes.
        """
        await asyncio.sleep(5)
        try:
            key = (guild_id, user_id)
            started, _ = self._speaking_at.get(key, (0, 0))
            if time.time() - started > 30:
                return  # a newer speaking event took over
            frames_now = self._frames_for_user(guild_id, user_id)
            if frames_now > frames_then:
                return  # audio IS flowing — all good
            # ROUND 5 — hub-level recovery claim: all seven managers
            # see the same speaking event and would EACH re-attach /
            # reconnect / post. The FIRST manager to claim this guild
            # owns the recovery for 60s; the others skip silently
            # (their logs stay per-manager, the ACTIONS are once).
            now = time.time()
            _claim_key = getattr(self, "agent_key", None) or "aigent"
            _prev_claim = _SILENT_SPEAKING_CLAIMS.get(guild_id)
            if _prev_claim is not None \
                    and now - _prev_claim[0] < _SILENT_SPEAKING_CLAIM_SECONDS \
                    and _prev_claim[1] != _claim_key:
                print(f"[voice] silent-speaking recovery already "
                      f"claimed by {_prev_claim[1]} — skipping")
                return
            _SILENT_SPEAKING_CLAIMS[guild_id] = (now, _claim_key)
            # Log EVERY occurrence (for escalation) even when the text
            # alert is suppressed by the cooldown below.
            log = self._silent_speaking_log.setdefault(guild_id, [])
            log.append(now)
            self._silent_speaking_log[guild_id] = [
                t for t in log if now - t < 600]
            last_alert = self._silent_alert_at.get(key, 0)
            alert_due = now - last_alert >= 300
            if alert_due:
                self._silent_alert_at[key] = now
                self._bump("receive_silent_speaking")
            self._set_error("speaking seen but zero audio frames")
            print(f"[voice] SILENT-SPEAKING "
                  f"[{getattr(self, 'agent_key', None) or 'aigent'}]: "
                  f"user {user_id} in guild {guild_id} spoke but no "
                  f"frames arrived")
            guild = self.bot.get_guild(guild_id) if self.bot else None
            if guild is None:
                return
            # FIRST: try to repair the SSRC mapping from the
            # unknown-SSRC traffic (the user may have been
            # mid-utterance when the bot reconnected, so no fresh
            # SPEAKING op ever re-mapped them). If it works, the
            # next utterance flows — no re-attach, no alert spam.
            try:
                if self._heuristic_ssrc_repair(guild_id, user_id):
                    print(f"[voice] silent-speaking: SSRC repaired "
                          f"for user {user_id} — waiting for frames")
                    return
            except Exception as exc:
                print(f"[voice] heuristic repair error: {exc}")
            # A sink re-attach fixes a dead reader. But if speaking
            # keeps arriving with zero frames, the CONNECTION is the
            # problem (zombie session / dead socket) — a second
            # silent-speaking within 10 min escalates to a FULL
            # reconnect instead of another useless re-attach. Same
            # escalation on the FIRST occurrence when a human in the
            # channel has no DAVE decryptor: they are not in the MLS
            # group, so no re-attach or ratchet refresh can ever
            # hear them — only a rejoin (fresh welcome with the
            # current group) can.
            _no_dec = self._no_decryptor_human.get(guild_id, 0)
            _no_dec_recent = bool(_no_dec and now - _no_dec < 300)
            if len(self._silent_speaking_log[guild_id]) >= 2 \
                    or _no_dec_recent:
                # ROUND 6 — the hub may already have heard this user
                # (another manager claimed the turn): a local sink
                # with no frames is not proof the user is unheard,
                # so a full reconnect here would be a false alarm.
                if _hub_heard_user_recently(guild_id, user_id):
                    print(f"[voice] silent-speaking but the hub "
                          f"already heard user {user_id} — skipping "
                          f"reconnect")
                    return
                await self._full_reconnect(
                    guild, "speaking but zero frames (repeated)"
                    if len(self._silent_speaking_log[guild_id]) >= 2
                    else "human speaker has no DAVE decryptor",
                    notify=True)
            elif alert_due:
                self.force_relisten(guild)
                await self._post_voice_error(
                    guild,
                    "⚠️ Ami tomake shunte parchi na — voice receive-e "
                    "problem hocche. Sink-ta abar lagalam, abar bolo.")
        except Exception as exc:
            print(f"[voice] speaking check error: {exc}")

    async def on_bot_voice_state(self, member, before, after):
        """The bot itself moved / got disconnected — rejoin if kicked."""
        if member.id != self.bot.user.id:
            return
        guild = member.guild
        if after.channel is None and before.channel is not None:
            print(f"[voice] disconnected from #{before.channel.name} "
                  f"in {guild.name} — will rejoin")
            self._detach_udp_probe(guild.id)
            _old_vc = self._vcs.pop(guild.id, None)
            self._sinks.pop(guild.id, None)
            # Same zombie-cache rule as ensure_connected: a dropped
            # vc must be disconnected/cleaned up, or the rejoin's
            # channel.connect() raises "Already connected" forever.
            if _old_vc is not None:
                try:
                    res = _old_vc.disconnect(force=True)
                    if asyncio.iscoroutine(res):
                        await res
                except Exception:
                    try:
                        _old_vc.cleanup()
                    except Exception:
                        pass
            self._push_status()
            if guild.id not in self._rejoin_pending:
                self._rejoin_pending.add(guild.id)
                asyncio.create_task(self._rejoin_soon(guild))
        elif after.channel is not None:
            vc = self._vcs.get(guild.id)
            if vc is not None:
                self._ensure_listening(guild, vc)
                # Bot moved into a channel — members already there never
                # fire a join event for us. Greet them (background).
                asyncio.create_task(self._greet_present(guild))

    async def _rejoin_soon(self, guild):
        await asyncio.sleep(REJOIN_DELAY_SECONDS)
        self._rejoin_pending.discard(guild.id)
        try:
            await self.ensure_connected(guild)
        except Exception as exc:
            print(f"[voice] rejoin failed in {guild.name}: {exc}")

    async def _watchdog(self):
        """Every 30s: make sure the bot is in General voice AND HEARING.

        Tiered recovery (see _watchdog_check): a dead sink gets ONE
        re-attach, but a dead SOCKET READER THREAD, a reader killed by a
        packet error, a dead voice-WS heartbeat, or a sink that keeps
        dying all mean the CONNECTION itself is bad — only a full
        reconnect (brand-new VoiceClient: new WS, socket, reader thread,
        secret key, DAVE session) can fix those. Re-attaching a sink
        onto a zombie connection just loops forever, which is exactly
        what the old watchdog did.
        """
        while True:
            await asyncio.sleep(WATCHDOG_SECONDS)
            try:
                if not voice_enabled():
                    continue
                for guild in list(self.bot.guilds):
                    try:
                        await self._watchdog_check(guild)
                    except Exception as exc:
                        print(f"[voice] watchdog check error "
                              f"in {guild.name}: {exc}")
                self._push_status()
            except Exception as exc:
                print(f"[voice] watchdog error: {exc}")

    async def _watchdog_check(self, guild):
        """One watchdog pass for one guild (also directly testable)."""
        vc = self._vcs.get(guild.id)
        connected = False
        try:
            connected = bool(vc and vc.is_connected())
        except Exception:
            connected = False
        if not connected:
            await self.ensure_connected(guild)
            return
        snap = self._conn_snapshot(vc)
        # 1. UDP reader thread dead -> this client object can NEVER
        # receive again (the thread cannot be restarted). Full reconnect.
        if snap["socket_reader_alive"] is False:
            self._note_sink_death(guild.id)
            await self._full_reconnect(
                guild, "UDP socket-reader thread dead")
            return
        # 2. Reader died with an error (usually opus decode of garbage
        # decrypted data) -> re-attaching the same sink onto the same
        # connection dies again on the next packet. Full reconnect.
        if snap["reader_error"]:
            self._note_sink_death(guild.id)
            await self._full_reconnect(
                guild, f"reader error: {snap['reader_error'][:80]}")
            return
        # 3. Connected but not listening -> one sink re-attach; if the
        # sink keeps dying, the connection is the problem.
        try:
            listening = bool(vc.is_listening())
        except Exception:
            listening = False
        if not listening:
            self._note_sink_death(guild.id)
            if self._sink_deaths_recent(guild.id) >= SINK_DEATH_LIMIT:
                await self._full_reconnect(guild, "sink keeps dying")
                return
            print(f"[voice] watchdog: connected but NOT "
                  f"listening in {guild.name} — re-attaching")
            self._set_error("watchdog: connected, not listening")
            self.force_relisten(guild, vc)
            return
        # 4. Voice-WS heartbeat dead (latency inf) for over a minute
        # while "connected" -> the gateway path that carries SPEAKING
        # events is gone. Full reconnect.
        since = self._connected_since.get(guild.id, 0)
        if (snap["voice_ws_latency"] is None and since
                and time.time() - since > WS_LATENCY_DEAD_AFTER):
            await self._full_reconnect(
                guild, "voice websocket heartbeat dead")
            return
        # 5. DAVE handshake reconciler: a session that never became
        # ready means inbound decrypt fails and outbound goes out
        # unencrypted. Only runs when connected (all checks above
        # passed); never raises.
        try:
            await self._reconcile_dave_session(guild)
        except Exception as exc:
            print(f"[voice] dave reconcile error: {exc}")
        # Healthy pass: connection + sink + reader + WS all good —
        # clear any stale watchdog error (it must not linger after
        # the problem it named is gone).
        self._clear_error("watchdog:")

    def _members_without_decryptor(self, vc, session):
        """Channel members in the MLS group but WITHOUT a decryptor.

        Returns a list of user ids. Empty means every current speaker
        has a decryptor (or there is no group / no channel members).
        The check is get_decryption_stats(uid): it raises
        NoDecryptorForUser exactly when the decryptor map has no
        entry for that user — the same map decrypt() looks up, so
        this cannot disagree with the live decrypt path. Shared by
        _refresh_dave_ratchets (the fix) and _conn_snapshot (the
        /health diagnostic). Never raises.
        """
        try:
            group_ids = set(int(u) for u in (
                session.get_user_ids() or []))
        except Exception:
            return []
        if not group_ids:
            return []
        try:
            channel = getattr(vc, "channel", None)
            members = list(getattr(channel, "members", []) or [])
        except Exception:
            return []
        self_id = None
        try:
            self_id = getattr(getattr(self.bot, "user", None),
                              "id", None)
        except Exception:
            pass
        missing = []
        for member in members:
            try:
                uid = int(getattr(member, "id", 0) or 0)
            except Exception:
                continue
            if not uid or uid == self_id or uid not in group_ids:
                continue
            try:
                session.get_decryption_stats(uid)
            except Exception:
                # Any failure for a group member means no usable
                # decryptor for them (the documented failure is
                # NoDecryptorForUser).
                missing.append(uid)
        return missing

    def _flag_ratchet_refresh(self, vc, user_id=None):
        """Mark a guild for a FORCED ratchet refresh (reader-thread safe).

        Called by the DAVE decryptor when a real packet fails to
        decrypt. Only records a timestamp — the refresh itself runs
        on the watchdog reconciler's async path. Never raises.

        When the failing sender is a HUMAN currently in the channel,
        a second flag is set: they are not in the DAVE group (a
        ratchet refresh rebuilds decryptors only for group members),
        so the watchdog escalates to a full reconnect instead — a
        rejoin gets a fresh welcome carrying the CURRENT group.
        """
        try:
            guild = getattr(vc, "guild", None)
            if guild is None:
                return
            self._ratchet_refresh_needed[guild.id] = time.time()
            if user_id is None:
                return
            try:
                member = guild.get_member(int(user_id))
            except Exception:
                member = None
            if member is None or getattr(member, "bot", False):
                return
            try:
                self_id = getattr(getattr(self.bot, "user", None),
                                  "id", None)
                if int(user_id) == self_id:
                    return
            except Exception:
                pass
            self._no_decryptor_human[guild.id] = time.time()
            self._bump("no_decryptor_human")
            print(f"[voice] human {user_id} in {guild.name} has no "
                  f"DAVE decryptor (not in group) — rejoin will be "
                  f"needed, not just a ratchet refresh")
        except Exception:
            pass

    def _refresh_dave_ratchets(self, guild, reason="", force=False):
        """Re-derive DAVE decryptors from the session's CURRENT group.

        The decryptor map is built by update_ratchets() inside
        prepare_transition(). If members joined after the last
        prepare — e.g. two bots racing into the channel at startup,
        when the group forms with one bot and the second is added
        without a new prepare — the group includes them but NO
        decryptor exists for them, and every one of their packets
        fails with NoDecryptorForUser even though the session is
        ready and the epoch is current (live: 30 fails, 0 ok,
        epoch 1, status active). prepare_transition(0, version)
        re-runs update_ratchets() from the current group and applies
        immediately (transition_id 0 = apply now), rebuilding the
        decryptor map without touching the handshake. Only runs when
        a channel member who IS in the group has no decryptor
        (checked via get_decryption_stats); when the member is not
        in the group at all the gateway has not announced them yet
        and a refresh cannot help — the next real transition will.
        Rate-limited to one attempt per guild per 10s. Returns True
        when a refresh was attempted. Never raises.

        force=True skips the missing-decryptor check and rebuilds the
        map unconditionally: a STALE decryptor (member rejoined or
        the epoch changed since the last prepare) still EXISTS in the
        map, so get_decryption_stats does not raise for it — but
        every packet from that member fails to decrypt. Only the
        decrypt-failure flag (see _flag_ratchet_refresh) can see that
        case, and it calls this with force=True.
        """
        try:
            now = time.time()
            vc = self._vcs.get(guild.id)
            if vc is None:
                return False
            conn = getattr(vc, "_connection", None)
            if conn is None:
                return False
            session = getattr(conn, "dave_session", None)
            if session is None:
                return False
            try:
                version = int(
                    getattr(conn, "dave_protocol_version", 0) or 0)
            except Exception:
                return False
            if version <= 0:
                return False
            try:
                if not getattr(session, "ready", False):
                    return False
            except Exception:
                return False
            # Who is in this voice channel right now (excluding the
            # bot itself)? A member in the group but WITHOUT a
            # decryptor is the stale-ratchet case this fixes. With
            # force=True (decrypt-failure flag) the map is rebuilt
            # regardless — a stale entry still exists, so the check
            # below cannot see it.
            missing = self._members_without_decryptor(vc, session)
            if not missing and not force:
                return False
            last = self._last_ratchet_refresh.get(guild.id, 0)
            if now - last < 10:
                return False
            self._last_ratchet_refresh[guild.id] = now
            try:
                session.prepare_transition(0, version)
            except Exception as exc:
                print(f"[voice] dave ratchet refresh failed in "
                      f"{guild.name}: {exc}")
                return False
            self._bump("dave_ratchet_refreshes")
            print(f"[voice] dave ratchet refresh in {guild.name} "
                  f"({reason}): prepare_transition(0, v{version}) "
                  f"for {len(missing)} member(s) without a decryptor"
                  + (" (forced: stale decryptor suspected)"
                     if force and not missing else ""))
            return True
        except Exception as exc:
            print(f"[voice] dave ratchet refresh error: {exc}")
            return False

    async def _reconcile_dave_session(self, guild):
        """Retry a stuck DAVE handshake (watchdog safety net).

        If the connection has a DAVE session (protocol_version > 0)
        that is NOT ready: prepare every pending transition; if there
        is none pending but the session has a REAL group (>1 member),
        prepare transition 0 as a last resort. If the session has NO
        usable group at all (nobody in it but ourselves, nothing
        pending), re-init it so a fresh MLS key package is sent — the
        server only creates the group (and sends the welcome that
        triggers prepare) after it sees our key package. Rate-limited
        to one attempt per guild per 30s (prepare) / 60s (re-init).
        Logs every action. Never raises.
        """
        try:
            now = time.time()
            vc = self._vcs.get(guild.id)
            if vc is None:
                return
            conn = getattr(vc, "_connection", None)
            if conn is None:
                return
            session = getattr(conn, "dave_session", None)
            if session is None:
                return
            try:
                version = int(
                    getattr(conn, "dave_protocol_version", 0) or 0)
            except Exception:
                return
            if version <= 0:
                return
            try:
                ready = bool(getattr(session, "ready", False))
            except Exception:
                return
            if ready:
                # Session ready but decryptors may be stale (see
                # _refresh_dave_ratchets): members who joined after
                # the last prepare have no decryptor, so every one
                # of their packets fails with NoDecryptorForUser.
                self._refresh_dave_ratchets(guild, reason="reconcile")
                # A real decrypt failure since the last pass means a
                # decryptor is STALE (not missing — the entry exists
                # but its key material is from an old epoch). Rebuild
                # the map unconditionally; the flag re-arms itself on
                # the next failure if the problem persists.
                if self._ratchet_refresh_needed.pop(guild.id, None) \
                        is not None:
                    self._refresh_dave_ratchets(
                        guild, reason="decrypt-failure", force=True)
                return
            try:
                pending = getattr(conn, "dave_pending_transitions", None)
                tids = sorted(int(k) for k in pending.keys()) \
                    if pending else []
            except Exception:
                tids = []
            try:
                members = session.get_user_ids()
            except Exception:
                members = []
            # A group of only ourselves (or none) cannot hear anyone:
            # the handshake never completed for the other channel
            # members. Live (2026-12-04): epoch 0, group [self], status
            # pending, prepare ran 18x but ready stays False — epoch 0
            # is NOT an established group (epoch is None only before
            # ANY welcome; 0 means a group was started but never became
            # usable). The last-resort prepare(0) below is only for a
            # REAL group (>1 member) that is not ready yet.
            group_ok = len(members or []) > 1
            if not tids and not group_ok:
                # STUCK HANDSHAKE (proven live 2026-12-04): the session
                # has no usable group and no pending transition,
                # so prepare_transition is a no-op and the session can
                # NEVER become ready on its own — the server only
                # creates the group (and sends the welcome that
                # triggers prepare) after it sees our MLS key package.
                # Send a FRESH key package via reinit_dave_session():
                # the server then creates the group and welcomes us.
                # Fires only once the normal welcome has had 60s to
                # arrive (or immediately when the WS observer flagged
                # a NoGroup proposals error), rate-limited to one
                # re-init per guild per 60s. Never disturbs a ready
                # session (ready returns above); a groupless session
                # has nothing to lose.
                last_reinit = self._last_dave_reinit.get(guild.id, 0)
                flagged = self._dave_reinit_needed.get(guild.id, 0)
                since_conn = now - self._connected_since.get(guild.id, 0)
                if now - last_reinit < 60:
                    return
                if not flagged and since_conn <= 60:
                    return
                self._last_dave_reinit[guild.id] = now
                self._dave_reinit_needed.pop(guild.id, None)
                self._bump("dave_reinit_calls")
                try:
                    await conn.reinit_dave_session()
                    self._bump("dave_reinit_ok")
                    print(f"[voice] dave re-init: fresh key package "
                          f"sent in {guild.name} "
                          f"(flagged={bool(flagged)})")
                except Exception as exc:
                    print(f"[voice] dave re-init failed: {exc}")
                return
            last = self._last_dave_reconcile.get(guild.id, 0)
            if now - last < 30:
                return
            self._last_dave_reconcile[guild.id] = now
            if tids:
                for tid in tids:
                    try:
                        session.prepare_transition(tid, version)
                        print(f"[voice] dave reconcile: "
                              f"prepare_transition({tid}, v{version}) "
                              f"in {guild.name}")
                    except Exception as exc:
                        print(f"[voice] dave reconcile prepare({tid}) "
                              f"failed: {exc}")
            else:
                try:
                    session.prepare_transition(0, version)
                    print(f"[voice] dave reconcile: last-resort "
                          f"prepare_transition(0, v{version}) "
                          f"in {guild.name}")
                except Exception as exc:
                    print(f"[voice] dave reconcile prepare(0) "
                          f"failed: {exc}")
        except Exception as exc:
            print(f"[voice] dave reconcile error: {exc}")

    async def _full_reconnect(self, guild, reason, notify=False):
        """Drop the voice client entirely and join fresh.

        A sink re-attach keeps the same VoiceConnectionState (same WS,
        UDP socket, reader thread, secret key, DAVE session). A full
        reconnect throws all of that away: vc.disconnect() unregisters
        the client from the guild cache, then ensure_connected() builds
        a brand-new VoiceRecvClient with a fresh connection state,
        socket reader thread, socket, websocket, secret key and DAVE
        session. Rate-limited to one per guild per 60s so a broken
        network cannot flap the bot in and out of voice.
        Returns True when a reconnect was attempted.

        notify: only a HUMAN receive failure (the speaking check
        escalating) posts the user-facing "lagalam" line. Watchdog-
        internal reconnects (dead reader, dead WS, dying sink) log
        loudly but stay silent in chat — the user cannot act on them
        and the line reads as spam when the connection was fine
        (live 2026-12-05: a "lagalam" post fired with no human
        present and no silent-speaking event).
        """
        now = time.time()
        last = self._last_full_reconnect_at.get(guild.id, 0)
        if now - last < FULL_RECONNECT_COOLDOWN:
            return False
        self._last_full_reconnect_at[guild.id] = now
        self._bump("full_reconnects")
        _key = getattr(self, "agent_key", None) or "aigent"
        self._last_reconnect_reason = reason
        print(f"[voice] FULL reconnect [{_key}] in {guild.name}: "
              f"{reason}")
        self._set_error(f"full reconnect: {reason}")
        vc = self._vcs.pop(guild.id, None)
        # Keep WHO was heard before the sink is dropped (see
        # force_relisten): a reconnect wipes the per-user map.
        self._keep_sink_frames(guild.id)
        self._sinks.pop(guild.id, None)
        self._detach_udp_probe(guild.id)
        if vc is not None:
            try:
                res = vc.disconnect(force=True)
                if asyncio.iscoroutine(res):
                    await res
            except Exception as exc:
                print(f"[voice] full-reconnect disconnect failed: {exc}")
        await self.ensure_connected(guild)
        # Fail-loud, hub-throttled: _post_voice_error posts this line
        # at most once per guild per 5 minutes across ALL managers
        # (Round 5 — the per-manager 60s throttle let seven managers
        # post the same line seven times). Text only, never spoken.
        # Only when notify (see docstring): a watchdog-internal
        # reconnect is not a user-facing event.
        if not notify:
            return True
        try:
            await self._post_voice_error(
                guild, "🔄 Voice connection-ta notun kore lagalam — "
                "abar bolo, ami shunchi.")
        except Exception:
            pass
        return True

    # -- UDP keepalive (ours, the library's is broken) ---------------
    async def _udp_keepalive_loop(self):
        """Send a UDP keepalive to each voice server every 5s."""
        while True:
            await asyncio.sleep(UDP_KEEPALIVE_SECONDS)
            try:
                await self._udp_keepalive_tick()
            except Exception as exc:
                print(f"[voice] udp keepalive error: {exc}")

    async def _udp_keepalive_tick(self):
        """One keepalive round (also directly testable)."""
        for guild_id, vc in list(self._vcs.items()):
            try:
                if not vc.is_connected():
                    continue
                conn = getattr(vc, "_connection", None)
                if conn is None:
                    continue
                sock = getattr(conn, "socket", None)
                ip = getattr(conn, "endpoint_ip", None)
                port = getattr(conn, "voice_port", None)
                if sock is None or not ip or not port:
                    continue
                counter = self._udp_keepalive_counter.get(guild_id, 0) + 1
                self._udp_keepalive_counter[guild_id] = counter
                sock.sendto(counter.to_bytes(8, "big"), (ip, port))
            except Exception:
                continue

    # -- listen loop -------------------------------------------------
    async def _finalize_loop(self):
        """Poll the sinks for utterances ended by silence."""
        while True:
            await asyncio.sleep(0.25)
            try:
                if time.time() < self._deaf_until:
                    # We (just) spoke — drop anything buffered (echo).
                    for sink in list(self._sinks.values()):
                        sink.clear()
                    continue
                for guild_id, sink in list(self._sinks.items()):
                    for user_id, wav in sink.take_finished():
                        try:
                            self._queue.put_nowait((guild_id, user_id, wav))
                            self._bump("turns_finalized")
                        except asyncio.QueueFull:
                            print("[voice] turn queue full — dropping a turn")
            except Exception as exc:
                print(f"[voice] finalize loop error: {exc}")

    async def _consumer(self):
        """Process voice turns one at a time, in order."""
        while True:
            turn = await self._queue.get()
            try:
                await self._process_turn(*turn)
            except Exception as exc:
                print(f"[voice] turn error (kept going): {exc}")
            finally:
                self._queue.task_done()

    def _claim_turn(self, guild_id, now=None):
        """Claim this guild's turn for this manager (hub-level, 10s).

        First manager to claim a turn owns it; a claim by another
        manager inside CLAIM_WINDOW_SECONDS loses. The claiming
        manager itself may re-claim (retries / sequential turns).
        Returns True when this manager owns the turn. Never raises.

        The window was 3.0s (Round 3) — too short: managers finalize
        the same speaking session seconds apart, so turns >3s apart
        were each claimed + processed and several agents replied to
        one session (live 2026-12-05). The transcript-similarity
        dedupe (is_duplicate_turn, 60s) is the second layer for
        re-finalizations that arrive even later.
        """
        try:
            now = now if now is not None else time.time()
            key = getattr(self, "agent_key", None) or "aigent"
            prev = _TURN_CLAIMS.get(guild_id)
            if prev is not None:
                claimed_at, claimer = prev
                if now - claimed_at < CLAIM_WINDOW_SECONDS \
                        and claimer != key:
                    return False
            _TURN_CLAIMS[guild_id] = (now, key)
            return True
        except Exception:
            return True

    async def _process_turn(self, guild_id, user_id, wav_bytes):
        """One spoken turn: ears -> route -> ack -> reply -> speak.

        1. understand_voice (shared key, fastest model first): transcribe
           + which agent was called. Local detect_agent is authoritative.
        2. INSTANT ack in the called agent's own voice (cached clip).
        3. Reply generated with THAT agent's OWN key, spoken in THAT
           agent's own voice — short (1-3 sentences).
        4. If the turn asked for real work, the FULL work product is
           generated with the agent's own key and posted to the agents
           text channel (background task — voice never waits for it).
        Nobody called -> stay silent, do not butt in.
        """
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return
        member = guild.get_member(user_id)
        if member is None:
            return
        # Bot authors (agent bots talking among themselves) are dropped
        # UNLESS the bot-turn window is open AND this id is a known
        # agent bot — otherwise one bot's speech would loop the others.
        if member.bot and not (bot_turns_allowed(guild_id)
                               and user_id in _BOT_USER_IDS):
            return
        # Turn claim (hub-level): only the claiming manager processes
        # this turn — the other five managers drop it silently.
        if not self._claim_turn(guild_id):
            return
        # Per-user "heard" proof for the silent-speaking gate: this
        # user's audio reached the hub and is being processed, so a
        # manager whose own sink missed the frames must not conclude
        # the user is unheard and nuke its connection.
        try:
            _TURNS_HEARD[(int(guild_id), int(user_id))] = time.time()
        except Exception:
            pass
        try:
            transcript, gemini_agent = await asyncio.to_thread(
                understand_voice, wav_bytes, _AGENT_LINES)
        except GeminiError as exc:
            # FAIL-LOUD: an understand error used to return silently —
            # the user spoke and got nothing. Say so in text instead.
            print(f"[voice] understand failed: {exc}")
            self._bump("understand_failed")
            self._set_error(f"understand failed: {exc}")
            self._note_turn("", None, "understand-failed")
            await self._post_voice_error(
                guild, "⚠️ Voice Agent sunte parlam na — abar bolo.")
            return
        except Exception as exc:
            print(f"[voice] understand error: {exc}")
            self._bump("understand_failed")
            self._set_error(f"understand error: {exc}")
            self._note_turn("", None, "understand-failed")
            await self._post_voice_error(
                guild, "⚠️ Voice Agent sunte parlam na — abar bolo.")
            return
        if not transcript:
            # The model heard noise it could not transcribe. Count it;
            # only bother the user in text when the utterance was long
            # enough to be real speech (> ~1.5s of audio).
            self._bump("turns_unintelligible")
            self._note_turn("", None, "unintelligible")
            if len(wav_bytes) > 48000:
                await self._post_voice_error(
                    guild, "⚠️ Sunlam kintu bujhlam na — abar ektu "
                    "jore bolo.")
            return
        # ROUND 5 — junk transcripts ("00:00" from a beep/tone,
        # digits-only, punctuation-only) are ASR noise, not speech:
        # discard SILENTLY — no prompt, no text post, just count it.
        # Live 2026-12-05 two managers finalized "00:00" and each
        # spoke a prompt aloud.
        if _is_junk_transcript(transcript):
            self._bump("turns_discarded_junk")
            self._note_turn(transcript, None, "junk-discarded")
            print(f"[voice] junk transcript discarded: "
                  f"'{transcript[:40]}'")
            return
        self._bump("understand_ok")
        # ROUND 5 — echo dedupe: a speaking session re-finalized by
        # another manager minutes later (or the user's mic echo of
        # bot speech) must not become a second reply. Near-identical
        # transcripts within 60s for the same (guild, user) are one
        # turn — drop silently, count it. Recorded BEFORE routing so
        # the next re-finalization sees it.
        if is_duplicate_turn(guild_id, user_id, transcript):
            self._bump("turns_duplicate_dropped")
            self._note_turn(transcript, None, "duplicate-dropped")
            print(f"[voice] duplicate turn dropped: "
                  f"'{transcript[:60]}'")
            return
        record_turn(guild_id, user_id, transcript)
        # Scheduling by voice ("schedule ... tomorrow 10am") is handled
        # before the name-call rule — a schedule request may not name an
        # agent at all. Handled -> done; "need_time" -> asked already.
        if _is_schedule(transcript):
            try:
                if await self._handle_schedule_voice(guild, member,
                                                     transcript):
                    self._note_turn(transcript, None, "schedule")
                    return
            except Exception as exc:
                print(f"[voice] schedule voice error: {exc}")
        agent = detect_agent(transcript)
        if agent is None:
            if addresses_bot(transcript):
                # The user called the BOT by name ("Aigent") — the old
                # rule stayed silent here because no AGENT was named,
                # which is exactly "called by name, no reply". Never
                # silence: greet + ask which agent they want. The
                # Voice Agent's manager answers when it exists.
                print(f"[voice] heard {member.display_name}: "
                      f"'{transcript[:80]}' -> bot itself (Aigent)")
                # SURPRISE-A: "Aigent, tumi ki kaj korecho?" — the
                # bot-name path never reaches _respond_to_turn, so the
                # work question is answered here (whole-team summary).
                from bot import _surprise_is_work_question as _is_wq
                if _is_wq(transcript):
                    self._note_turn(transcript, None, "bot-greeting")
                    voice_mgr = get_agent_manager("voice")
                    target = (voice_mgr if voice_mgr is not None
                              else self)
                    await target._answer_work_question_as_bot(
                        guild, member, transcript)
                    return
                # ROUND 5 — a plain greeting to the bot ("Aigent,
                # hello") gets a SHORT conversational answer in the
                # user's language, NOT the agent-picker prompt. The
                # picker prompt is only for real requests that name
                # no agent.
                if _is_greeting(transcript):
                    self._note_turn(transcript, None, "greeting-answer")
                    voice_mgr = get_agent_manager("voice")
                    if voice_mgr is not None and voice_mgr is not self:
                        await voice_mgr._answer_greeting(
                            guild, member, transcript)
                    else:
                        await self._answer_greeting(
                            guild, member, transcript)
                    return
                self._note_turn(transcript, None, "bot-greeting")
                voice_mgr = get_agent_manager("voice")
                if voice_mgr is not None and voice_mgr is not self:
                    await voice_mgr._answer_as_bot(guild, member)
                else:
                    await self._answer_as_bot(guild, member)
                return
            # ROUND 5 — a plain greeting / small-talk with no agent
            # named ("Hello Bhai", "hi", "kemon acho") gets a SHORT
            # conversational answer — live 2026-12-05 "Hello Bhai"
            # got only the picker prompt and the user experienced it
            # as "no reply". The picker prompt is only for understood
            # REQUESTS that name no agent and are not greetings.
            if _is_greeting(transcript):
                print(f"[voice] heard {member.display_name}: "
                      f"'{transcript[:80]}' — greeting, answering "
                      f"(not the picker prompt)")
                self._note_turn(transcript, None, "greeting-answer")
                voice_mgr = get_agent_manager("voice")
                if voice_mgr is not None and voice_mgr is not self:
                    await voice_mgr._answer_greeting(
                        guild, member, transcript)
                else:
                    await self._answer_greeting(
                        guild, member, transcript)
                return
            # Nobody called an agent by name — the OLD rule stayed
            # silent here ("do not butt in"). Live 2026-12-04 that
            # silence was the bug: 3 turns understood, 0 replies,
            # the user speaking to the bot and getting nothing —
            # usually because the transcript missed the name (Bangla
            # script, mis-transcription). A real understood utterance
            # from a human gets a SHORT spoken prompt asking which
            # agent they want (same line as the bot-name greeting),
            # never silence. The Voice Agent's manager answers when
            # it exists, else this manager.
            print(f"[voice] heard {member.display_name}: "
                  f"'{transcript[:80]}' — no agent called, asking "
                  f"which agent (spoken prompt, not silence)")
            self._note_turn(transcript, None, "unrouted-prompt")
            voice_mgr = get_agent_manager("voice")
            if voice_mgr is not None and voice_mgr is not self:
                await voice_mgr._answer_as_bot(guild, member)
            else:
                await self._answer_as_bot(guild, member)
            return
        # Routing handoff: the called agent's own manager answers (its
        # own voice + key). Scheduling stays on the claiming manager
        # (handled above; it is agent-agnostic).
        self._note_turn(transcript, agent.key, "routed")
        target = get_agent_manager(agent.key)
        if target is not None and target is not self:
            await target._respond_to_turn(guild, member, transcript, agent)
            return
        await self._respond_to_turn(guild, member, transcript, agent)

    async def _respond_to_turn(self, guild, member, transcript, agent):
        """Ack + reply + full work for one routed turn.

        Extracted from _process_turn: instant ack in the called
        agent's own voice (cached clip), reply generated with THAT
        agent's OWN key and spoken in THAT agent's own voice, and the
        FULL work product posted to the agents text channel in the
        background when the turn asked for real work.
        """
        print(f"[voice] heard {member.display_name}: '{transcript[:80]}' "
              f"-> {agent.name}")
        work_kind = _needs_full_work(transcript)
        # Instant ack FIRST — the user hears a response in under a second.
        try:
            await self._play_ack(guild, agent)
        except Exception as exc:
            print(f"[voice] ack error (kept going): {exc}")
        # SURPRISE-A: work question ("tumi ki kaj korecho?") — answer
        # in Bangla from the work log only, never invent work. The
        # ack already spoke; this returns before any reply generation.
        from bot import _surprise_is_work_question as _is_wq
        if _is_wq(transcript):
            await self._answer_work_question(guild, member, transcript,
                                            agent)
            return
        # Progress narration (text): the ack already spoke, but the user
        # also sees WHAT is being worked on — no silent gap while the
        # full reply is generated (seconds, never literal milliseconds).
        if work_kind:
            try:
                from bot import _target_channel, send_as_agent
                _ch = await _target_channel(guild)
                if _ch is not None:
                    _label = {"reel": "reel banacche",
                              "full": "kaj korche"}.get(work_kind,
                                                       "kaj korche")
                    await send_as_agent(
                        _ch, agent, f"⏳ {agent.name} {_label}…")
            except Exception as exc:
                print(f"[voice] progress post failed: {exc}")
        # Research "ekhon ki cholche": REAL YouTube Trending (India)
        # titles go into the reply prompt — never invented live data.
        trend_ctx = ""
        if agent.key == "research" and (
                work_kind or any(w in transcript.lower() for w in
                                ("trend", "viral", "ekhon", "cholche"))):
            try:
                trend_ctx = await asyncio.to_thread(
                    research_trending_context)
            except Exception as exc:
                print(f"[voice] trending context failed: {exc}")
        # Reply from the agent's OWN brain (own key), short + human-like.
        # generate_text_retry: ONE retry on transient failure (the old
        # direct generate_text call died on a single 3.8-flash 429
        # without ever trying 3.5-flash-lite — every turn then fell
        # into the canned "try again later" fallback, live 2026-12-04).
        question = clean_question(transcript, agent) or transcript
        if trend_ctx:
            question = (trend_ctx + "\n\nUser: " + question + "\n\nShort "
                        "spoken reply: the top-3 trending topics + why "
                        "each could go viral — concise, 1-3 sentences. "
                        "The full list goes to the text channel.")
        reply, reply_error = await asyncio.to_thread(
            generate_text_retry, question, agent.system + _VOICE_SHORT,
            agent_key=agent.key)
        if not reply:
            self._set_error(f"reply-gen failed: {reply_error}")
            await self._reply_fallback(guild, agent, transcript,
                                       reply_error)
            return
        reply = reply.strip()[:600]
        if work_kind and len(reply) < 520:
            reply += " Puro-ta text channel-e pathiye dicchi."
        # Full work product -> text channel (background, never blocks voice).
        if work_kind:
            try:
                asyncio.create_task(
                    self._deliver_full_work(guild, agent, transcript,
                                            work_kind))
            except Exception as exc:
                print(f"[voice] full-work scheduling failed: {exc}")
        spoken = await self._speak(guild, reply, agent.voice,
                                   agent_key=agent.key)
        if spoken:
            self._note_turn(transcript, agent.key, "reply-spoken")
        if not spoken:
            # Voice failed — the answer still reaches the user as text.
            self._note_turn(transcript, agent.key,
                            "reply-text-fallback")
            self._set_error("reply TTS/playback failed — posted as text")
            try:
                from bot import _target_channel, send_as_agent
                channel = await _target_channel(guild)
                if channel is not None:
                    await send_as_agent(channel, agent, reply)
            except Exception as exc:
                print(f"[voice] text fallback failed: {exc}")

    async def _answer_work_question(self, guild, member, transcript, agent):
        """Work-question reply for a NAMED agent turn (Surprise-A).

        Spoken: concise summary (counts). Text: the full log list.
        Never invents work — an empty log says so plainly.
        """
        from bot import (_surprise_handle_work_question as _handle_wq,
                         _target_channel, send_as_agent)
        try:
            import worklog as _worklog
            items, counts = _worklog.today(agent=agent.key)
        except Exception as exc:
            print(f"[voice] work-question log read failed: {exc}")
            items, counts = [], {}
        if not items:
            line = ("Aaj ami ekhono kono kaj log kori ni — kichu korle "
                    "ekhane dekhabe. Ki kaj korabo bolo!")
            spoken = await self._speak(guild, line, agent.voice,
                                       agent_key=agent.key)
            if not spoken:
                try:
                    channel = await _target_channel(guild)
                    if channel is not None:
                        await send_as_agent(channel, agent, line)
                except Exception as exc:
                    print(f"[voice] work-question text fallback failed: "
                          f"{exc}")
            return
        total = sum(counts.values()) if counts else len(items)
        spoken_line = (f"Aaj ami {total}-ta kaj korechi. "
                       + ", ".join(f"{a} {c}-ta"
                                   for a, c in counts.items())
                       + ". Puro list text channel-e dilam.")
        await self._speak(guild, spoken_line[:600], agent.voice,
                          agent_key=agent.key)
        # Full list always goes to text, even when speaking worked.
        try:
            full = _handle_wq(transcript, agent.key)
            channel = await _target_channel(guild)
            if channel is not None:
                await send_as_agent(channel, agent, full)
        except Exception as exc:
            print(f"[voice] work-question list post failed: {exc}")

    async def _answer_work_question_as_bot(self, guild, member, transcript):
        """Whole-team work summary for the Aigent path (Surprise-A).

        The bot-name path never reaches _respond_to_turn, so the
        work question is answered here: spoken concise team summary
        in the Voice Agent's voice + full list in text.
        """
        from bot import (_surprise_handle_work_question as _handle_wq,
                         _target_channel)
        from personas import BY_KEY
        voice_agent = BY_KEY["voice"]
        try:
            import worklog as _worklog
            items, counts = _worklog.today(agent=None)
        except Exception as exc:
            print(f"[voice] team work-question log read failed: {exc}")
            items, counts = [], {}
        if not items:
            line = ("Aaj team ekhono kono kaj log kore ni — kichu korle "
                    "ekhane dekhabe. Ki kaj korabo bolo!")
            spoken = await self._speak(guild, line, voice_agent.voice,
                                       agent_key="voice")
            if not spoken:
                try:
                    channel = await _target_channel(guild)
                    if channel is not None:
                        await channel.send(line)
                except Exception as exc:
                    print(f"[voice] team work-question fallback failed: "
                          f"{exc}")
            return
        total = sum(counts.values()) if counts else len(items)
        spoken_line = (f"Aaj team mot {total}-ta kaj koreche. "
                       + ", ".join(f"{a} {c}-ta"
                                   for a, c in counts.items())
                       + ". Puro list text channel-e dilam.")
        await self._speak(guild, spoken_line[:600], voice_agent.voice,
                          agent_key="voice")
        try:
            full = _handle_wq(transcript, None)
            channel = await _target_channel(guild)
            if channel is not None:
                await channel.send(full)
        except Exception as exc:
            print(f"[voice] team work-question list post failed: {exc}")

    async def _answer_as_bot(self, guild, member):
        """Reply when the user called the BOT itself ("Aigent").

        Short spoken greeting asking which agent they want, in the
        bot's voice (Sulafat — the Voice Agent's voice). If speaking
        fails, post the team list as text instead — never silence.
        """
        from personas import BY_KEY
        voice_agent = BY_KEY["voice"]
        line = _BOT_GREET_LINE.format(name=member.display_name)
        spoken = False
        try:
            spoken = await self._speak(guild, line, voice_agent.voice,
                                       agent_key="voice")
        except Exception as exc:
            print(f"[voice] bot-name greeting failed: {exc}")
            self._set_error(f"bot-name greeting failed: {exc}")
        if spoken:
            return
        try:
            from bot import _target_channel
            from routing import agents_list_text
            channel = await _target_channel(guild)
            if channel is not None:
                await channel.send(
                    f"👋 Hey {member.mention}! Ami **Aigent** — kon "
                    f"agent-ke chao?\n" + agents_list_text())
        except Exception as exc:
            print(f"[voice] bot-name text fallback failed: {exc}")

    async def _answer_greeting(self, guild, member, transcript):
        """Short conversational answer to a plain greeting / small-talk
        turn ("Hello Bhai", "hi", "kemon acho", "Aigent, hello").

        ROUND 5: the user hears a REAL answer in their own language
        ("Hello boss, ki holo, bolo boss" — their own spec), not the
        agent-picker prompt. Spoken in the Voice Agent's voice
        (Sulafat); if speaking fails (e.g. Gemini TTS 429 with no
        Jarvis voice left), the line is posted as text instead —
        never silence, never a foreign voice.
        """
        from personas import BY_KEY
        voice_agent = BY_KEY["voice"]
        line = _greeting_reply(transcript)
        spoken = False
        try:
            spoken = await self._speak(guild, line, voice_agent.voice,
                                       agent_key="voice")
        except Exception as exc:
            print(f"[voice] greeting answer failed: {exc}")
            self._set_error(f"greeting answer failed: {exc}")
        if spoken:
            return
        try:
            from bot import _target_channel, send_as_agent
            channel = await _target_channel(guild)
            if channel is not None:
                await send_as_agent(channel, voice_agent, line)
        except Exception as exc:
            print(f"[voice] greeting text fallback failed: {exc}")

    async def _reply_fallback(self, guild, agent, transcript="",
                              reason=""):
        """Reply generation failed — never leave the user hanging, and
        never repeat the dead-end canned line.

        Live 2026-12-04 the user heard "Ektu pore abar try koro" on
        EVERY turn: reply-gen died on a single 3.8-flash 429 (the
        second model was never tried, and there was no retry), and the
        fallback spoke the same line every time without saying what
        actually failed. Now the line names the failure plainly, in
        Bangla, and the turn is recorded as reply-failed so /health
        shows it (last_turn) instead of hiding it.
        """
        line = f"Uttor dite parlam na — {_plain_reply_error(reason)}."
        self._note_turn(transcript, agent.key, "reply-failed")
        try:
            if await self._speak(guild, line, agent.voice,
                                 agent_key=agent.key):
                return
        except Exception:
            pass
        try:
            from bot import _target_channel, send_as_agent
            channel = await _target_channel(guild)
            if channel is not None:
                await send_as_agent(channel, agent, f"⚠️ {line}")
        except Exception as exc:
            print(f"[voice] text fallback failed: {exc}")

    async def _handle_schedule_voice(self, guild, member, transcript):
        """Voice scheduling: create the schedule, confirm by voice+text.

        Returns True when the turn was a schedule request (handled or
        asked-for-time); False when it was not a schedule request.
        """
        from scheduler import (add_schedule, format_run_at,
                               is_schedule_request, parse_time_spec)
        if not is_schedule_request(transcript):
            return False
        # The word "schedule" can sit anywhere in speech ("schedule
        # tomorrow 10am ..." / "... schedule koro") — drop it, then the
        # agent name, then parse the time from what is left.
        cleaned = re.sub(r"\bschedule\b", "", transcript,
                         flags=re.IGNORECASE)
        # STRICT NAME-CALL (Update 8): no agent named -> NO agent speaks.
        # The schedule is still created (scheduling is agent-agnostic and
        # handled before the name-call rule), with Research as the
        # default WORKER — but the confirmation is spoken by AIGENT
        # (Voice Agent's voice, the bot itself), never by Research as
        # if it had been called. The line names the worker explicitly,
        # so the user always knows who will do the work.
        from personas import BY_KEY
        named_agent = detect_agent(transcript)
        agent = named_agent if named_agent is not None else AGENTS[0]
        speak_agent = agent if named_agent is not None else BY_KEY["voice"]
        cleaned = clean_question(cleaned, agent) if agent else cleaned
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,-")
        run_at, task = parse_time_spec(cleaned)
        if run_at is None or not task:
            await self._speak(
                guild,
                "Kokhon schedule korbo? Time-ta bolo — jemon "
                "'tomorrow 10am' ba 'in 30m'.",
                speak_agent.voice, agent_key=speak_agent.key)
            return True
        try:
            from bot import _target_channel, send_as_agent
            channel = await _target_channel(guild)
            channel_id = channel.id if channel is not None else 0
        except Exception:
            channel = None
            channel_id = 0
        entry = add_schedule(guild.id, channel_id, member.id, agent.key,
                             task, run_at)
        confirm = (f"Schedule kore dilam — {format_run_at(entry)} "
                   f"{agent.name} kaj-ta prepare kore text channel-e post "
                   f"korbe, ar tomake DM korbe.")
        await self._speak(guild, confirm, speak_agent.voice,
                          agent_key=speak_agent.key)
        try:
            if channel is not None:
                if named_agent is not None:
                    await send_as_agent(channel, agent,
                                        f"✅ {confirm} (id: `{entry['id']}`)")
                else:
                    # No agent named: the bot itself confirms (plain
                    # message, not Research's webhook identity).
                    await channel.send(
                        f"✅ {confirm} (id: `{entry['id']}`)")
        except Exception as exc:
            print(f"[voice] schedule confirm post failed: {exc}")
        return True

    async def _speak_or_post(self, guild, agent, line):
        """Speak `line` in the agent's voice; if speaking fails, post it
        as text instead. Returns True when the user got it either way.
        Used for handoff / progress lines — the user must never face a
        silent gap because TTS had a bad minute.
        """
        try:
            if await self._speak(guild, line, agent.voice,
                                 agent_key=agent.key):
                return True
        except Exception as exc:
            print(f"[voice] speak-or-post speak failed: {exc}")
        try:
            from bot import _target_channel, send_as_agent
            channel = await _target_channel(guild)
            if channel is not None:
                await send_as_agent(channel, agent, line)
                return True
        except Exception as exc:
            print(f"[voice] speak-or-post text failed: {exc}")
        return False

    async def _editor_handoff(self, guild, channel, script_text, result):
        """Editor's edit plan, started the instant Script finishes.

        Runs in the background while Voice/Visual continue. Posts the
        plan to the text channel when done and stores it in
        result["plan"] so the DM step can use it. Retry once, then a
        LOUD plain failure post — never a silent skip.
        """
        from personas import BY_KEY
        from routing import REEL_CHAIN
        editor = BY_KEY["editor"]
        template = dict(REEL_CHAIN)["editor"]
        prompt = template.format(topic="", prev=script_text)
        text, err = await asyncio.to_thread(
            generate_text_retry, prompt, editor.system,
            agent_key=editor.key)
        if not text:
            try:
                from bot import send_as_agent
                await send_as_agent(
                    channel, editor,
                    f"⚠️ Editor Agent edit plan banate parlo na: "
                    f"{err or 'kono uttor pelam na'}. Script-ta ready "
                    f"ache — `Editor Agent, edit plan dao` bole abar dako.")
            except Exception:
                pass
            return
        result["plan"] = text
        try:
            from bot import send_as_agent
            await send_as_agent(channel, editor, text)
        except Exception as exc:
            print(f"[voice] editor handoff post failed: {exc}")

    async def _deliver_full_work(self, guild, agent, transcript, kind):
        """Generate the agent's REAL work product and post it to text.

        kind="reel": run the full One-Reel Flow (6 agents, each with its
        own key) and post all 6 steps. kind="full": this agent's work
        product (see WORK_BRIEF) in full, copy-paste ready. Spoken reply
        already gave the short summary; this is the complete output.

        PER-AGENT OWNERSHIP: each step does ONLY its own named work,
        with ONE retry on transient failure, then a LOUD plain failure
        message — never a silent skip, never a fake success. A failed
        SCRIPT step aborts the chain (nothing downstream can run without
        a script); other failed steps are reported loudly and the chain
        continues with the rest.
        """
        try:
            from bot import _target_channel, send_as_agent
            from personas import BY_KEY
            from routing import REEL_CHAIN
        except Exception as exc:
            print(f"[voice] full-work imports failed: {exc}")
            return
        try:
            channel = await _target_channel(guild)
            if channel is None:
                print("[voice] full-work: no text channel found")
                return
            if kind == "reel":
                topic = clean_question(transcript, agent) or transcript
                script_text = ""
                editor_result = {"plan": None}
                editor_task = None
                for key, template in REEL_CHAIN:
                    step_agent = BY_KEY[key]
                    if key == "editor" and editor_task is not None:
                        # Editor already ran via the Script handoff —
                        # never run the same step twice.
                        continue
                    # Every step after Research works from the SCRIPT
                    # itself (Voice/Visual/Editor/DM all need the
                    # script, not a telephone-game chain of outputs).
                    prev = script_text if key != "research" else ""
                    if key == "dm" and editor_result["plan"]:
                        prev = (script_text + "\n\nEdit plan:\n"
                                + editor_result["plan"])
                    prompt = template.format(topic=topic, prev=prev)
                    text, err = await asyncio.to_thread(
                        generate_text_retry, prompt, step_agent.system,
                        agent_key=step_agent.key)
                    if not text:
                        fail = (f"⚠️ {step_agent.name} step fail korlo: "
                                f"{err or 'kono uttor pelam na'}. Ektu "
                                f"pore abar bolo, ba niche-ta abar dao.")
                        try:
                            await send_as_agent(channel, step_agent, fail)
                        except Exception:
                            pass
                        if key == "script":
                            # Without a script nothing downstream can run.
                            await self._speak_or_post(
                                guild, agent,
                                "Script banate parlam na — reel-ta ekhon "
                                "complete korte parbo na. Ektu pore abar "
                                "bolo.")
                            return
                        continue
                    if key == "script":
                        script_text = text
                        await send_as_agent(channel, step_agent, text)
                        # SCRIPT → EDITOR INSTANT HANDOFF: the moment
                        # the script is ready it goes to Editor — no
                        # waiting for the user to ask again. Editor
                        # starts its edit plan right away, in the
                        # background, while Voice/Visual continue.
                        await self._speak_or_post(
                            guild, step_agent,
                            "Script ready, Editor-er kache pathiye dilam.")
                        editor_task = asyncio.create_task(
                            self._editor_handoff(guild, channel,
                                                 script_text, editor_result))
                        continue
                    await send_as_agent(channel, step_agent, text)
                if editor_task is not None:
                    try:
                        await asyncio.wait_for(editor_task, timeout=120)
                    except Exception:
                        pass  # the handoff posts its own failure note
                await self._speak_or_post(
                    guild, agent,
                    "Reel ready! Step-gulo text channel-e pathiye "
                    "dilam — check koro.")
                return
            question = clean_question(transcript, agent) or transcript
            brief = WORK_BRIEF.get(agent.key, "")
            if agent.key == "research":
                trend_ctx = await asyncio.to_thread(
                    research_trending_context)
                if trend_ctx:
                    question = trend_ctx + "\n\n" + question
            full, err = await asyncio.to_thread(
                generate_text_retry,
                question + "\n\n" + brief + "\n\nGive the FULL work "
                "product now — complete, structured, copy-paste ready. "
                "Do not shorten it.",
                agent.system, agent_key=agent.key)
            if full:
                await send_as_agent(channel, agent, full)
                print(f"[voice] full work posted for {agent.name}")
            else:
                # Retry already spent inside generate_text_retry — say
                # so plainly instead of a silent gap.
                try:
                    await send_as_agent(
                        channel, agent,
                        f"⚠️ {agent.name} puro kaj-ta banate parlo na: "
                        f"{err or 'kono uttor pelam na'}. Ektu pore "
                        f"abar bolo.")
                except Exception:
                    pass
        except Exception as exc:
            print(f"[voice] full-work failed (voice kept going): {exc}")
            try:
                from bot import _target_channel, send_as_agent
                channel = await _target_channel(guild)
                if channel is not None:
                    await send_as_agent(
                        channel, agent,
                        "⚠️ Puro kaj-ta banate parlam na — "
                        "ektu pore abar bolo.")
            except Exception:
                pass

    # -- speaking ----------------------------------------------------
    async def _play_audio(self, guild, audio_bytes, suffix=".mp3"):
        """Play raw audio bytes on the guild's voice client.

        The shared playback core for TTS replies, ack clips, and the
        silent self-test. Returns True when the audio played through.
        """
        vc = self._vcs.get(guild.id)
        if vc is None:
            return False
        try:
            if not vc.is_connected():
                return False
        except Exception:
            return False
        if not self._ffmpeg_ok or not self._ffmpeg_path:
            print("[voice] cannot play audio — ffmpeg missing")
            return False
        if not audio_bytes:
            return False
        async with self._speak_lock:
            # Deaf while speaking: drop anything buffered (echo guard).
            for sink in list(self._sinks.values()):
                sink.clear()
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(suffix=suffix,
                                                 delete=False) as tmp:
                    tmp.write(audio_bytes)
                    tmp_path = tmp.name
                source = discord.FFmpegPCMAudio(
                    tmp_path, executable=self._ffmpeg_path)
                # REAL playback proof: vc.play() only queues the player.
                # If the player thread dies instantly (dead UDP socket,
                # ffmpeg failure) is_playing() is False right away and
                # the old code returned True without sending a single
                # packet — that is why replies_spoken/selftest said ok
                # while the user heard nothing. Require the player to be
                # OBSERVED playing, and a minimum elapsed time.
                started = time.monotonic()
                vc.play(source)
                played = False
                while True:
                    await asyncio.sleep(0.05)
                    try:
                        playing = bool(vc.is_playing())
                    except Exception:
                        playing = False
                    if playing:
                        played = True
                    elif played:
                        break  # finished after having played
                    elif time.monotonic() - started > 0.5:
                        break  # never started within 0.5s
                elapsed = time.monotonic() - started
                if not played or elapsed < PLAYBACK_MIN_SECONDS:
                    print(f"[voice] playback died instantly "
                          f"(played={played} elapsed={elapsed:.2f}s)")
                    self._set_error(
                        "playback died instantly (no audio sent)")
                    return False
                self._deaf_until = time.time() + DEAF_SECONDS
                for sink in list(self._sinks.values()):
                    sink.clear()
                return True
            except Exception as exc:
                print(f"[voice] playback failed: {exc}")
                return False
            finally:
                if tmp_path:
                    try:
                        os.unlink(tmp_path)
                    except OSError:
                        pass

    async def _speak(self, guild, text, voice, agent_key=None):
        """Speak `text` in `voice` on the guild's voice client.

        Spoken replies stay human-short: at most 3 sentences / 600
        chars (jarvis_voices.shorten_for_speech) — a human answers in
        a sentence or two, not a lecture. The FULL reply is already
        posted as text, so nothing is lost. Device TTS returns WAV,
        everything else MP3 — the suffix follows the engine that
        spoke (self._tts_engine is set by _tts_sync).
        """
        if not text:
            return False
        text = shorten_for_speech(text)
        if not text:
            return False
        audio = await self._tts(text, voice, agent_key=agent_key)
        if not audio:
            print("[voice] TTS returned no audio")
            return False
        suffix = ".wav" if self._tts_engine.startswith("device-tts") \
            else ".mp3"
        played = await self._play_audio(guild, audio, suffix=suffix)
        if played:
            self._bump("replies_spoken")
        else:
            self._set_error("playback failed (ffmpeg/vc)")
        return played

    async def play_text(self, guild, text, voice, agent_key=None):
        """Play a short text (e.g. a join greeting) on the voice client."""
        if not voice_enabled() or not text:
            return False
        try:
            return await self._speak(guild, text, voice,
                                     agent_key=agent_key)
        except Exception as exc:
            print(f"[voice] play_text failed: {exc}")
            return False

    def is_in_channel(self, guild, channel):
        """True when the bot's voice client is connected in `channel`."""
        try:
            vc = self._vcs.get(guild.id)
            return bool(vc is not None and vc.is_connected()
                        and vc.channel is not None
                        and vc.channel.id == channel.id)
        except Exception:
            return False


# ---------------------------------------------------------------- module state

_manager = None


def get_manager(bot=None):
    """The single VoiceChat for this bot (created on first start)."""
    global _manager
    if _manager is None and bot is not None:
        _manager = VoiceChat(bot)
        register_manager("aigent", _manager)
    return _manager


async def start(bot):
    """Start the voice system (safe to call once from on_ready)."""
    manager = get_manager(bot)
    if manager is not None:
        await manager.start()


def status():
    """Voice part of /health: connection + host capability flags."""
    if _manager is None:
        out = {"voice_connected": False, "voice_channel": None,
               "voice_selftest": "not_run"}
        out.update(_caps())
        out.update(_ZERO_COUNTERS)
        out.update({"conn_state": None, "socket_reader_alive": None,
                    "voice_ws_latency": None, "dave_protocol_version": 0,
                    "voice_mode": None, "reader_active": None,
                    "dave_session_ready": None, "dave_session_status": None,
                    "dave_epoch": None, "dave_pending_transitions": [],
                    "dave_group_members": [], "dave_last_error": "",
                    "dave_missing_decryptors": [], "dave_ssrc_to_id": {}})
        return out
    return _manager.status()


def refresh_ratchets_for_guild(guild_id, reason=""):
    """Refresh DAVE ratchets on EVERY manager in this guild.

    Called a few seconds after a member joins a voice channel, so a
    newly-joined speaker has a decryptor on every bot before they
    talk (the watchdog reconciler also does this every 30s; this
    just makes it fast). Each manager finds the guild through its
    own voice client. Never raises.
    """
    try:
        for manager in list(all_managers().values()):
            try:
                vc = manager._vcs.get(guild_id) if hasattr(
                    manager, "_vcs") else None
                if vc is None:
                    continue
                guild = getattr(vc, "guild", None)
                if guild is None:
                    continue
                manager._refresh_dave_ratchets(guild, reason=reason)
            except Exception:
                continue
    except Exception:
        pass
