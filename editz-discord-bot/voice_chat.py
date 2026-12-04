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
import tempfile
import threading
import time
import wave

import discord

from gemini import GeminiError, generate_speech, generate_text, understand_voice
from keepalive import set_status as set_health_status
from personas import AGENTS
from routing import clean_question, detect_agent
from scheduler import is_schedule_request as _is_schedule

# ---------------------------------------------------------------- constants

VOICE_CHANNEL_NAME = "general"       # join this voice channel (case-insensitive)
SILENCE_SECONDS = 0.7                # end of speech: no audio for this long
MIN_UTTERANCE_SECONDS = 0.4          # ignore blips shorter than this
MAX_UTTERANCE_SECONDS = 30.0         # force-finalize a very long utterance
DEAF_SECONDS = 0.5                   # ignore audio right after we stop speaking
FRAME_BYTES = 3840                   # 20ms of 48kHz stereo s16le PCM
BYTES_PER_SECOND = 192000            # 48kHz * 2 channels * 2 bytes
MIN_PEAK = 300                       # max |sample| below this = silence/noise
WATCHDOG_SECONDS = 30                # rejoin check interval
REJOIN_DELAY_SECONDS = 5             # wait before rejoining after a kick
MAX_QUEUE = 3                        # max voice turns waiting (drop extras)
GREET_COOLDOWN_SECONDS = 600         # one spoken greeting per user per 10 min

_AGENT_LINES = [f"{a.name} — {a.role}" for a in AGENTS]
_VOICE_SHORT = (
    " Keep the voice reply to 1-3 short sentences, under ~600 characters, "
    "warm and natural like a real friend talking — no lecture, no lists."
)

# The bot's own name, as the user speaks it: "Aigent" sounds like
# "AI Agent" when spoken, and often transcribes as a bare "agent".
# A turn addressing the BOT (not an agent) must NEVER stay silent —
# it gets a short greeting asking which agent they want.
_BOT_NAME_RE = re.compile(r"\baigent\b|\bai\s+agent\b|\baiagent\b",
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
    """
    text = (transcript or "").lower()
    if _BOT_NAME_RE.search(text):
        return True
    if re.match(r"\s*agent\b", text):
        return True
    if re.search(r"\bhey\s+agent\b", text):
        return True
    return False


# /health counter fields with their zero values (also used when the
# voice manager does not exist yet, so the fields are always present).
_ZERO_COUNTERS = {
    "listening": False, "voice_state_events_seen": 0, "joins_greeted": 0,
    "joins_greeted_text": 0, "audio_frames_received": 0,
    "turns_finalized": 0, "turns_unintelligible": 0,
    "understand_ok": 0, "understand_failed": 0,
    "tts_ok": 0, "tts_failed": 0, "replies_spoken": 0,
    "receive_silent_speaking": 0, "last_voice_error": "",
    "last_voice_error_at": "",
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


# ---------------------------------------------------------------- listen sink

class ListenSink:
    """Thread-safe per-user audio buffer fed by discord-ext-voice-recv.

    The sink callback runs in the voice reader thread — it only appends
    bytes under a lock, never touches asyncio. The event loop polls
    take_finished() for utterances ended by silence.
    """

    def __init__(self):
        from discord.ext.voice_recv import BasicSink
        self._lock = threading.Lock()
        self._buffers = {}  # user_id -> {"pcm": bytearray, "last": float}
        self._sink = BasicSink(self._on_audio)
        # Live-receive proof: every audio frame that reaches the sink.
        # If the bot is in voice and a user speaks but `frames` stays 0,
        # the receive path is broken — /health shows it.
        self.frames = 0
        self.frames_by_user = {}
        self.last_frame_at = 0.0

    @property
    def sink(self):
        return self._sink

    def _on_audio(self, user, data):
        try:
            if user is None or getattr(user, "bot", False):
                return
            pcm = getattr(data, "pcm", b"")
            if not pcm:
                return
            now = time.time()
            with self._lock:
                self.frames += 1
                self.frames_by_user[user.id] = \
                    self.frames_by_user.get(user.id, 0) + 1
                self.last_frame_at = now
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
                    continue
                del self._buffers[user_id]
                ready.append((user_id, bytes(pcm)))
        out = []
        for user_id, pcm in ready:
            if wav_peak(pcm) < MIN_PEAK:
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

    def __init__(self, bot):
        self.bot = bot
        self._vcs = {}          # guild_id -> VoiceRecvClient
        self._sinks = {}        # guild_id -> ListenSink
        self._queue = asyncio.Queue(maxsize=MAX_QUEUE)
        self._consumer_task = None
        self._watchdog_task = None
        self._finalize_task = None
        self._speak_lock = asyncio.Lock()
        self._deaf_until = 0.0
        self._rejoin_pending = set()  # guild_ids with a rejoin scheduled
        self._opus_ok = None
        self._ffmpeg_path = ffmpeg_exe()
        self._ffmpeg_ok = self._ffmpeg_path is not None
        self._ack_clips = {}    # agent key -> cached ack audio bytes
        self._ack_task = None
        self._greet_index = {}  # guild_id -> next greeting agent index
        self._last_greet = {}   # (guild_id, user_id) -> timestamp
        self._selftest = "not_run"
        # Live counters for /health (see _ZERO_COUNTERS for the fields).
        # Counters reset on restart; that is fine — they prove the LIVE
        # path since this process started, which is what matters.
        self._counters = dict(_ZERO_COUNTERS)
        self._counter_lock = threading.Lock()
        self._speaking_at = {}  # (guild_id, user_id) -> (time, frames)
        self._silent_alert_at = {}  # (guild_id, user_id) -> timestamp

    # -- counters ----------------------------------------------------
    def _bump(self, name, amount=1):
        """Increment a live counter (thread-safe, never raises)."""
        try:
            with self._counter_lock:
                self._counters[name] = self._counters.get(name, 0) + amount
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

    def note_voice_event(self):
        """A voice-state event arrived (someone joined/left voice)."""
        self._bump("voice_state_events_seen")

    def _frames_total(self):
        total = 0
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
        counters["listening"] = listening
        counters["audio_frames_received"] = self._frames_total()
        for vc in self._vcs.values():
            try:
                if vc.is_connected() and vc.channel is not None:
                    out = {"voice_connected": True,
                           "voice_channel": vc.channel.name}
                    out.update(caps)
                    out.update(counters)
                    return out
            except Exception:
                continue
        out = {"voice_connected": False, "voice_channel": None}
        out.update(caps)
        out.update(counters)
        return out

    def _push_status(self):
        """Publish the current voice state to /health (never raises)."""
        try:
            set_health_status(**self.status())
        except Exception:
            pass

    # -- startup -----------------------------------------------------
    async def start(self):
        """Join General voice in every guild + start background tasks."""
        if not voice_enabled():
            print("[voice] voice disabled (VOICE_ENABLED=0)")
            return
        self._check_audio_libs()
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
        # One silent self-test: proves the whole play path (ffmpeg spawn
        # -> opus encode -> send) without making any audible sound.
        try:
            for guild in list(self.bot.guilds):
                vc = self._vcs.get(guild.id)
                if vc is not None and vc.is_connected():
                    asyncio.create_task(self.run_selftest(guild))
                    break
        except Exception:
            pass
        self._push_status()
        print("[voice] voice chat started (General voice, always on)")

    def _check_audio_libs(self):
        self._opus_ok = ensure_opus_loaded()
        if not self._ffmpeg_ok:
            print("[voice] ffmpeg NOT found — speaking will not work "
                  "(imageio-ffmpeg missing?)")
        print(f"[voice] audio libs: opus={self._opus_ok} "
              f"ffmpeg={self._ffmpeg_ok}")

    # -- instant ack -------------------------------------------------
    async def _warm_ack_clips(self):
        """Pre-generate one short ack clip per agent (own voice each).

        Runs once in the background at startup. Each clip is generated
        with that agent's OWN key and cached — later acks cost NO Gemini
        call, they just play the cached bytes. Any failure is silent:
        that agent simply gets no ack clip.
        """
        try:
            clips = await asyncio.to_thread(self._gen_ack_clips_sync)
            self._ack_clips.update(clips)
            if clips:
                print(f"[voice] ack clips ready for: "
                      f"{', '.join(sorted(clips))}")
        except Exception as exc:
            print(f"[voice] ack warm-up failed ({exc})")

    def _tts_sync(self, text, voice, agent_key=None):
        """generate_speech with tts_ok/tts_failed counting (sync).

        Returns audio bytes or None. Never raises.
        """
        try:
            audio, _model = generate_speech(text, voice,
                                            agent_key=agent_key)
        except Exception as exc:
            self._bump("tts_failed")
            self._set_error(f"TTS error: {exc}")
            return None
        if audio:
            self._bump("tts_ok")
            return audio
        self._bump("tts_failed")
        self._set_error("TTS returned no audio")
        return None

    async def _tts(self, text, voice, agent_key=None):
        """generate_speech with tts_ok/tts_failed counting (async)."""
        return await asyncio.to_thread(self._tts_sync, text, voice,
                                       agent_key)

    def _gen_ack_clips_sync(self):
        clips = {}
        for agent in AGENTS:
            if agent.key in self._ack_clips:
                continue  # already cached — never burn a TTS call twice
            audio = self._tts_sync(agent.ack, agent.voice,
                                   agent_key=agent.key)
            if audio:
                clips[agent.key] = audio
        return clips

    async def _play_ack(self, guild, agent):
        """Play the cached ack clip for `agent` (instant response).

        Returns True when a clip played. No network, no Gemini call —
        this is what makes the bot answer in under a second.
        """
        clip = self._ack_clips.get(agent.key)
        if not clip:
            return False
        try:
            return await self._play_audio(guild, clip)
        except Exception as exc:
            print(f"[voice] ack play failed ({exc})")
            return False

    # -- greet rotation ----------------------------------------------
    def pick_greet_agent(self, guild_id):
        """Next agent to greet by voice (round-robin per guild).

        Only ONE agent greets per join, each in its own voice — the
        rotation makes the greeting feel different every time.
        """
        idx = self._greet_index.get(guild_id, 0)
        agent = AGENTS[idx % len(AGENTS)]
        self._greet_index[guild_id] = idx + 1
        return agent

    def should_greet(self, guild_id, user_id, now=None):
        """At most one spoken greeting per user per 10 minutes.

        Stops greeting spam when someone's connection flaps (join/leave
        repeatedly). Returns True only when this join gets a greeting.
        """
        now = now if now is not None else time.time()
        key = (guild_id, user_id)
        last = self._last_greet.get(key, 0)
        if now - last < GREET_COOLDOWN_SECONDS:
            return False
        self._last_greet[key] = now
        return True

    # -- self-test ---------------------------------------------------
    async def run_selftest(self, guild):
        """Play 0.5s of SILENCE on the voice client.

        Proves ffmpeg spawns, opus encodes, and audio reaches Discord —
        without any audible sound. Result lands in /health as
        voice_selftest: ok / fail / not_run.
        """
        try:
            ok = await self._play_audio(guild, _silent_wav(), suffix=".wav")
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
        """Connect to the guild's General voice + start listening."""
        if not voice_enabled():
            return None
        vc = self._vcs.get(guild.id)
        if vc is not None:
            try:
                if vc.is_connected():
                    self._ensure_listening(guild, vc)
                    return vc
            except Exception:
                pass
            self._vcs.pop(guild.id, None)
            self._sinks.pop(guild.id, None)
        channel = self.find_voice_channel(guild)
        if channel is None:
            print(f"[voice] no joinable voice channel in {guild.name}")
            return None
        try:
            from discord.ext.voice_recv import VoiceRecvClient
            vc = await channel.connect(cls=VoiceRecvClient,
                                       timeout=20, reconnect=True)
        except Exception as exc:
            print(f"[voice] connect failed #{channel.name} "
                  f"in {guild.name}: {exc}")
            return None
        self._vcs[guild.id] = vc
        self._ensure_listening(guild, vc)
        print(f"[voice] joined #{channel.name} in {guild.name} — listening")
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
                return
        except Exception:
            pass
        try:
            sink = ListenSink()
            vc.listen(sink.sink)
            self._sinks[guild.id] = sink
        except Exception as exc:
            print(f"[voice] listen failed in {guild.name}: {exc}")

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
            self._sinks.pop(guild.id, None)
            self._ensure_listening(guild, vc)
            try:
                ok = bool(vc.is_listening())
            except Exception:
                ok = False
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
        spoken = False
        try:
            spoken = await self.play_text(
                guild,
                agent.voice_greet.format(mention=member.display_name),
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
                    agent.welcome_back.format(mention=member.mention))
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
        """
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
        """Post a short fail-loud message to the agents text channel."""
        try:
            from bot import _target_channel, send_as_agent
            from personas import BY_KEY
            channel = await _target_channel(guild)
            if channel is not None:
                await send_as_agent(channel, BY_KEY["voice"], text)
        except Exception as exc:
            print(f"[voice] error post failed: {exc}")

    def note_speaking(self, guild_id, user_id):
        """A Discord speaking event arrived for a user (gateway).

        The speaking event comes over the voice gateway; audio frames
        come over UDP. If frames do NOT follow a speaking event, the
        receive path is broken — that is exactly "the bot hears
        nothing". A background check proves it within seconds.
        """
        try:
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
            last_alert = self._silent_alert_at.get(key, 0)
            if time.time() - last_alert < 300:
                return  # already alerted recently
            self._silent_alert_at[key] = time.time()
            self._bump("receive_silent_speaking")
            self._set_error("speaking seen but zero audio frames")
            print(f"[voice] SILENT-SPEAKING: user {user_id} in guild "
                  f"{guild_id} spoke but no frames arrived — "
                  "re-attaching sink")
            guild = self.bot.get_guild(guild_id)
            if guild is not None:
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
            self._vcs.pop(guild.id, None)
            self._sinks.pop(guild.id, None)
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
        """Every 30s: make sure we are still in General voice AND listening.

        The old watchdog only checked is_connected() — a dead reader
        thread leaves the bot "connected" but deaf forever. Now it also
        checks is_listening() and re-attaches the sink when needed.
        """
        while True:
            await asyncio.sleep(WATCHDOG_SECONDS)
            try:
                if not voice_enabled():
                    continue
                for guild in list(self.bot.guilds):
                    vc = self._vcs.get(guild.id)
                    connected = False
                    try:
                        connected = bool(vc and vc.is_connected())
                    except Exception:
                        connected = False
                    if not connected:
                        await self.ensure_connected(guild)
                        continue
                    try:
                        listening = bool(vc.is_listening())
                    except Exception:
                        listening = False
                    if not listening:
                        print(f"[voice] watchdog: connected but NOT "
                              f"listening in {guild.name} — re-attaching")
                        self._set_error("watchdog: connected, not listening")
                        self.force_relisten(guild, vc)
                self._push_status()
            except Exception as exc:
                print(f"[voice] watchdog error: {exc}")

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
        if member is None or member.bot:
            return
        try:
            transcript, gemini_agent = await asyncio.to_thread(
                understand_voice, wav_bytes, _AGENT_LINES)
        except GeminiError as exc:
            # FAIL-LOUD: an understand error used to return silently —
            # the user spoke and got nothing. Say so in text instead.
            print(f"[voice] understand failed: {exc}")
            self._bump("understand_failed")
            self._set_error(f"understand failed: {exc}")
            await self._post_voice_error(
                guild, "⚠️ Voice Agent sunte parlam na — abar bolo.")
            return
        except Exception as exc:
            print(f"[voice] understand error: {exc}")
            self._bump("understand_failed")
            self._set_error(f"understand error: {exc}")
            await self._post_voice_error(
                guild, "⚠️ Voice Agent sunte parlam na — abar bolo.")
            return
        if not transcript:
            # The model heard noise it could not transcribe. Count it;
            # only bother the user in text when the utterance was long
            # enough to be real speech (> ~1.5s of audio).
            self._bump("turns_unintelligible")
            if len(wav_bytes) > 48000:
                await self._post_voice_error(
                    guild, "⚠️ Sunlam kintu bujhlam na — abar ektu "
                    "jore bolo.")
            return
        self._bump("understand_ok")
        # Scheduling by voice ("schedule ... tomorrow 10am") is handled
        # before the name-call rule — a schedule request may not name an
        # agent at all. Handled -> done; "need_time" -> asked already.
        if _is_schedule(transcript):
            try:
                if await self._handle_schedule_voice(guild, member,
                                                     transcript):
                    return
            except Exception as exc:
                print(f"[voice] schedule voice error: {exc}")
        agent = detect_agent(transcript)
        if agent is None:
            if addresses_bot(transcript):
                # The user called the BOT by name ("Aigent") — the old
                # rule stayed silent here because no AGENT was named,
                # which is exactly "called by name, no reply". Never
                # silence: greet + ask which agent they want.
                print(f"[voice] heard {member.display_name}: "
                      f"'{transcript[:80]}' -> bot itself (Aigent)")
                await self._answer_as_bot(guild, member)
                return
            # Nobody called an agent by name — stay silent, do not butt in.
            print(f"[voice] heard {member.display_name}: "
                  f"'{transcript[:80]}' — no agent called, staying silent")
            return
        print(f"[voice] heard {member.display_name}: '{transcript[:80]}' "
              f"-> {agent.name}")
        work_kind = _needs_full_work(transcript)
        # Instant ack FIRST — the user hears a response in under a second.
        try:
            await self._play_ack(guild, agent)
        except Exception as exc:
            print(f"[voice] ack error (kept going): {exc}")
        # Reply from the agent's OWN brain (own key), short + human-like.
        question = clean_question(transcript, agent) or transcript
        try:
            reply, _model = await asyncio.to_thread(
                generate_text, question, agent.system + _VOICE_SHORT,
                agent_key=agent.key)
        except Exception as exc:
            print(f"[voice] reply failed: {exc}")
            self._set_error(f"reply-gen failed: {exc}")
            await self._reply_fallback(guild, agent)
            return
        if not reply:
            self._set_error("reply-gen returned empty")
            await self._reply_fallback(guild, agent)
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
        if not spoken:
            # Voice failed — the answer still reaches the user as text.
            self._set_error("reply TTS/playback failed — posted as text")
            try:
                from bot import _target_channel, send_as_agent
                channel = await _target_channel(guild)
                if channel is not None:
                    await send_as_agent(channel, agent, reply)
            except Exception as exc:
                print(f"[voice] text fallback failed: {exc}")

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

    async def _reply_fallback(self, guild, agent):
        """Reply generation failed — never leave the user hanging.

        Speak a short apology in the agent's own voice; if speaking
        fails too, post it as text in the agents channel.
        """
        line = "Ektu pore abar try koro — ami ekhon uttor dite parlam na."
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
        agent = detect_agent(transcript) or AGENTS[0]  # research default
        cleaned = clean_question(cleaned, agent) if agent else cleaned
        cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,-")
        run_at, task = parse_time_spec(cleaned)
        if run_at is None or not task:
            await self._speak(
                guild,
                "Kokhon schedule korbo? Time-ta bolo — jemon "
                "'tomorrow 10am' ba 'in 30m'.",
                agent.voice, agent_key=agent.key)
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
        await self._speak(guild, confirm, agent.voice, agent_key=agent.key)
        try:
            if channel is not None:
                await send_as_agent(channel, agent,
                                    f"✅ {confirm} (id: `{entry['id']}`)")
        except Exception as exc:
            print(f"[voice] schedule confirm post failed: {exc}")
        return True

    async def _deliver_full_work(self, guild, agent, transcript, kind):
        """Generate the agent's REAL work product and post it to text.

        kind="reel": run the full One-Reel Flow (6 agents, each with its
        own key) and post all 6 steps. kind="full": this agent's work
        product (see WORK_BRIEF) in full, copy-paste ready. Spoken reply
        already gave the short summary; this is the complete output.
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
                prev = ""
                for key, template in REEL_CHAIN:
                    step_agent = BY_KEY[key]
                    prompt = template.format(topic=topic, prev=prev)
                    try:
                        prev, _m = await asyncio.to_thread(
                            generate_text, prompt, step_agent.system,
                            agent_key=step_agent.key)
                    except Exception as exc:
                        print(f"[voice] reel step {key} failed: {exc}")
                        prev = ""
                    if prev:
                        await send_as_agent(channel, step_agent, prev)
                try:
                    await self._speak(
                        guild, "Reel ready! 6-ta step text channel-e "
                        "pathiye dilam — check koro.",
                        agent.voice, agent_key=agent.key)
                except Exception:
                    pass
                return
            question = clean_question(transcript, agent) or transcript
            brief = WORK_BRIEF.get(agent.key, "")
            full, _m = await asyncio.to_thread(
                generate_text,
                question + "\n\n" + brief + "\n\nGive the FULL work "
                "product now — complete, structured, copy-paste ready. "
                "Do not shorten it.",
                agent.system, agent_key=agent.key)
            if full:
                await send_as_agent(channel, agent, full)
                print(f"[voice] full work posted for {agent.name}")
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
                vc.play(source)
                while vc.is_playing():
                    await asyncio.sleep(0.3)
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
        """Speak `text` in `voice` on the guild's voice client."""
        if not text:
            return False
        audio = await self._tts(text, voice, agent_key=agent_key)
        if not audio:
            print("[voice] TTS returned no audio")
            return False
        played = await self._play_audio(guild, audio)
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
        return out
    return _manager.status()
