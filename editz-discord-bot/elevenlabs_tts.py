# -*- coding: utf-8 -*-
"""ElevenLabs TTS — Jarvis's premium voice (OPTIONAL, never required).

Mirrors the phone app exactly (jarvis-v2/JarvisAI/.../tools/
ElevenLabsTts.kt, v1.3.8): model eleven_multilingual_v2, stability
0.5, similarity_boost 0.75, POST
/api.elevenlabs.io/v1/text-to-speech/{voice_id} with the xi-api-key
header, MP3 back.

OPTIONAL means optional: the key + voice id come ONLY from env vars
(ELEVENLABS_API_KEY + ELEVENLABS_VOICE_ID, or per-agent
ELEVENLABS_VOICE_ID_<AGENT> which overrides the shared one). The
user is NEVER asked for a key — without it, is_configured() is False
and the TTS chain in gemini.py skips this stage with one short note
in the reason and moves on. The bot works perfectly without it.

The key / voice id are NEVER logged and NEVER appear in any reason
string — only the engine name "elevenlabs" is reported (that is what
/health tts_engine shows).
"""

import os

import requests

from jarvis_voices import (ELEVENLABS_MODEL,
                           ELEVENLABS_SIMILARITY_BOOST,
                           ELEVENLABS_STABILITY)

ELEVENLABS_API_URL = "https://api.elevenlabs.io/v1/text-to-speech"


def voice_id_for(agent_key=None):
    """The ElevenLabs voice id for one agent (per-agent override,
    else the shared id, else ''). Never raises."""
    if agent_key:
        own = os.environ.get(
            "ELEVENLABS_VOICE_ID_%s" % agent_key.upper(), "").strip()
        if own:
            return own
    return os.environ.get("ELEVENLABS_VOICE_ID", "").strip()


def is_configured(agent_key=None):
    """True only when BOTH the API key and a voice id are set."""
    return bool(os.environ.get("ELEVENLABS_API_KEY", "").strip()) \
        and bool(voice_id_for(agent_key))


def elevenlabs_speak(text, agent_key=None, timeout=60):
    """Text -> MP3 bytes via ElevenLabs. Returns (bytes, "elevenlabs")
    or (None, reason). Never raises, never logs the key or voice id.

    Unconfigured (no key / no voice id) returns immediately with NO
    network call — the caller treats it as a skipped stage.
    """
    if not text or not text.strip():
        return None, "elevenlabs: empty text"
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice_id = voice_id_for(agent_key)
    if not key or not voice_id:
        return None, "elevenlabs: not configured (no key)"
    try:
        resp = requests.post(
            "%s/%s" % (ELEVENLABS_API_URL, voice_id),
            headers={"xi-api-key": key, "Accept": "audio/mpeg"},
            json={"text": text,
                  "model_id": ELEVENLABS_MODEL,
                  "voice_settings": {
                      "stability": ELEVENLABS_STABILITY,
                      "similarity_boost": ELEVENLABS_SIMILARITY_BOOST}},
            timeout=timeout if timeout and timeout > 0 else 60)
    except requests.RequestException as exc:
        return None, "elevenlabs: %s: %s" % (type(exc).__name__, exc)
    if resp.status_code != 200:
        return None, "elevenlabs: HTTP %d" % resp.status_code
    audio = resp.content or b""
    if not audio:
        return None, "elevenlabs: no audio"
    return audio, "elevenlabs"
