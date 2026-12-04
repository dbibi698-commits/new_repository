# -*- coding: utf-8 -*-
"""
Real-human VOICE system for the Editz Agents Discord bot.

The bot JOINS the server's General voice channel on startup and STAYS
there all the time (auto-rejoin on disconnect/kick with backoff), LISTENS
to real speech, and REPLIES BY VOICE like a real human:
  hear speech -> Gemini transcribes + drafts a short reply (one call)
  -> ONLY the agent whose name was called speaks, in their own voice
  -> short replies (1-3 sentences), no blabbering.

Voice is ON by default; only an explicit VOICE_ENABLED=0 env var turns
it off. Needs on the host: ffmpeg (speaking), libopus (voice receive +
send) and PyNaCl (discord.py voice). On Render those come from the
build command (apt-get install ffmpeg libopus0).

Robustness rule: EVERY voice operation is wrapped in try/except. A
voice error must NEVER crash the bot or break text replies — it is
logged, the bot stays in the channel, and text keeps working.
"""

import array
import asyncio
import io
import os
import shutil
import tempfile
import threading
import time
import wave

import discord

from gemini import GeminiError, generate_speech, generate_text, understand_voice
from keepalive import set_status as set_health_status
from personas import AGENTS
from routing import detect_agent

# ---------------------------------------------------------------- constants

VOICE_CHANNEL_NAME = "general"       # join this voice channel (case-insensitive)
SILENCE_SECONDS = 1.0                # end of speech: no audio for this long
MIN_UTTERANCE_SECONDS = 0.4          # ignore blips shorter than this
MAX_UTTERANCE_SECONDS = 30.0         # force-finalize a very long utterance
DEAF_SECONDS = 0.5                   # ignore audio right after we stop speaking
FRAME_BYTES = 3840                   # 20ms of 48kHz stereo s16le PCM
BYTES_PER_SECOND = 192000            # 48kHz * 2 channels * 2 bytes
MIN_PEAK = 300                       # max |sample| below this = silence/noise
WATCHDOG_SECONDS = 30                # rejoin check interval
REJOIN_DELAY_SECONDS = 5             # wait before rejoining after a kick
MAX_QUEUE = 3                        # max voice turns waiting (drop extras)

_AGENT_LINES = [f"{a.name} — {a.role}" for a in AGENTS]
_VOICE_SHORT = (
    " Keep the voice reply to 1-3 short sentences, under ~600 characters, "
    "warm and natural like a real friend talking — no lecture, no lists."
)


def voice_enabled():
    """Voice is ON by default; only VOICE_ENABLED=0 turns it off."""
    return os.environ.get("VOICE_ENABLED", "1") != "0"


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
        self._ffmpeg_ok = shutil.which("ffmpeg") is not None

    # -- status ------------------------------------------------------
    def status(self):
        """For /health: is the bot in a voice channel, and which one?"""
        for vc in self._vcs.values():
            try:
                if vc.is_connected() and vc.channel is not None:
                    return {"voice_connected": True,
                            "voice_channel": vc.channel.name}
            except Exception:
                continue
        return {"voice_connected": False, "voice_channel": None}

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
        self._push_status()
        print("[voice] voice chat started (General voice, always on)")

    def _check_audio_libs(self):
        try:
            if not discord.opus.is_loaded():
                discord.opus.load_opus("opus")
            self._opus_ok = discord.opus.is_loaded()
        except Exception as exc:
            self._opus_ok = False
            print(f"[voice] opus could not be loaded ({exc}) — "
                  "voice receive/send will not work")
        if not self._ffmpeg_ok:
            print("[voice] ffmpeg NOT found — speaking will not work "
                  "(listening still can)")
        print(f"[voice] audio libs: opus={self._opus_ok} "
              f"ffmpeg={self._ffmpeg_ok}")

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

    async def _rejoin_soon(self, guild):
        await asyncio.sleep(REJOIN_DELAY_SECONDS)
        self._rejoin_pending.discard(guild.id)
        try:
            await self.ensure_connected(guild)
        except Exception as exc:
            print(f"[voice] rejoin failed in {guild.name}: {exc}")

    async def _watchdog(self):
        """Every 30s: make sure we are still in General voice."""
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
        """One spoken turn: understand -> route -> speak (or stay silent)."""
        guild = self.bot.get_guild(guild_id)
        if guild is None:
            return
        member = guild.get_member(user_id)
        if member is None or member.bot:
            return
        try:
            transcript, gemini_agent, reply = await asyncio.to_thread(
                understand_voice, wav_bytes, _AGENT_LINES)
        except GeminiError as exc:
            print(f"[voice] understand failed: {exc}")
            return
        except Exception as exc:
            print(f"[voice] understand error: {exc}")
            return
        if not transcript:
            return
        agent = detect_agent(transcript)
        if agent is None:
            # Nobody called an agent by name — stay silent, do not butt in.
            print(f"[voice] heard {member.display_name}: "
                  f"'{transcript[:80]}' — no agent called, staying silent")
            return
        print(f"[voice] heard {member.display_name}: '{transcript[:80]}' "
              f"-> {agent.name}")
        if gemini_agent and gemini_agent != agent.name:
            # The audio call picked a different agent — regenerate as the
            # locally-detected (authoritative) agent so the reply fits.
            try:
                reply, _model = await asyncio.to_thread(
                    generate_text, transcript,
                    agent.system + _VOICE_SHORT)
            except GeminiError as exc:
                print(f"[voice] reply regen failed: {exc}")
                reply = reply or ""
        if not reply:
            return
        reply = reply.strip()[:600]
        await self._speak(guild, reply, agent.voice)

    # -- speaking ----------------------------------------------------
    async def _speak(self, guild, text, voice):
        """Speak `text` in `voice` on the guild's voice client."""
        vc = self._vcs.get(guild.id)
        if vc is None:
            return False
        try:
            if not vc.is_connected():
                return False
        except Exception:
            return False
        if not self._ffmpeg_ok:
            print("[voice] cannot speak — ffmpeg missing")
            return False
        try:
            audio, _model = await asyncio.to_thread(generate_speech,
                                                    text, voice)
        except Exception as exc:
            print(f"[voice] TTS failed: {exc}")
            return False
        if not audio:
            print("[voice] TTS returned no audio")
            return False
        async with self._speak_lock:
            # Deaf while speaking: drop anything buffered (echo guard).
            for sink in list(self._sinks.values()):
                sink.clear()
            tmp_path = None
            try:
                with tempfile.NamedTemporaryFile(suffix=".mp3",
                                                 delete=False) as tmp:
                    tmp.write(audio)
                    tmp_path = tmp.name
                source = discord.FFmpegPCMAudio(tmp_path)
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

    async def play_text(self, guild, text, voice):
        """Play a short text (e.g. a join greeting) on the voice client."""
        if not voice_enabled() or not text:
            return False
        try:
            return await self._speak(guild, text, voice)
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
    """Voice part of /health: {"voice_connected": bool, "voice_channel": str|None}."""
    if _manager is None:
        return {"voice_connected": False, "voice_channel": None}
    return _manager.status()
