# -*- coding: utf-8 -*-
"""
Optional VOICE greeting: when a user joins a voice channel, the bot can
join too and SPEAK a short greeting (Gemini TTS, Script Agent's voice Aoede).

This is OPTIONAL and OFF by default:
  - Needs env VOICE_ENABLED=1
  - Needs ffmpeg on the host (Render free native env does NOT ship ffmpeg,
    so on Render this stays off unless you deploy with Docker + ffmpeg)
  - Needs PyNaCl (in requirements.txt)

If anything is missing, speak_greeting() returns False and the bot simply
does the TEXT greeting in the channel instead — never an error, never silence.
"""

import asyncio
import os
import shutil
import tempfile

VOICE_ENABLED = os.environ.get("VOICE_ENABLED", "0") == "1"


def voice_available():
    """True only when voice greeting can actually run on this host."""
    if not VOICE_ENABLED:
        return False
    if shutil.which("ffmpeg") is None:
        return False
    try:
        import nacl  # noqa: F401  (discord.py voice needs PyNaCl)
    except ImportError:
        return False
    return True


async def speak_greeting(bot, voice_channel, text, voice="Aoede"):
    """
    Join voice_channel, play the greeting, leave.
    Returns True if the greeting was spoken, False otherwise.
    """
    if not voice_available():
        return False
    try:
        import discord
        from gemini import generate_speech
    except ImportError:
        return False

    audio_bytes, _model = await asyncio.to_thread(generate_speech, text, voice)
    if not audio_bytes:
        return False

    voice_client = None
    tmp_path = None
    try:
        voice_client = await voice_channel.connect(timeout=15)
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name
        source = discord.FFmpegPCMAudio(tmp_path)
        voice_client.play(source)
        while voice_client.is_playing():
            await asyncio.sleep(0.5)
        return True
    except Exception:
        return False
    finally:
        try:
            if voice_client is not None:
                await voice_client.disconnect()
        except Exception:
            pass
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
