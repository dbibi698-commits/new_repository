# -*- coding: utf-8 -*-
"""Microsoft Edge TTS (free, no API key) — the speaking fallback.

WHY THIS EXISTS: Gemini TTS is rate-limited per-PROJECT, and all six
per-agent keys live in the same Default Gemini Project — so when the
free-tier TTS quota is exhausted, EVERY Gemini TTS model 429s at once
(live /health 2026-12-04: "gemini-3.1-flash-tts-preview: HTTP 429;
gemini-2.5-flash-preview-tts: HTTP 429; gemini-3.8-flash-tts: HTTP 429")
and the bots go completely silent even though they hear fine. Edge TTS
is Microsoft's free read-aloud service: no key, no account, no quota
that we have ever hit. It runs from Render with a plain websocket to
speech.platform.bing.com.

CHAIN: gemini.generate_speech tries the three Gemini TTS models first
(per-agent key), and ONLY when all three fail does it call edge_speak.
Gemini stays first, so it resumes automatically the moment its quota
recovers — Edge is a fallback, not a replacement.

VOICES: one distinct female Edge voice per agent, matching the six
Gemini voices (all female). en-IN-NeerjaNeural first for the Hinglish /
Bangla delivery the agents speak; GB/US/AU voices for distinctness.

FORMAT: Edge returns MP3 bytes, the same format Gemini TTS returns,
so the playback path (ffmpeg -> opus -> Discord) is unchanged.

NAME WARNING: this file is deliberately NOT called edge_tts.py.
A module named edge_tts.py in the project root SHADOWS the installed
edge-tts package (the project root is first on sys.path), so the
`import edge_tts` inside _synth_async would import THIS module and
fail with "module 'edge_tts' has no attribute 'Communicate'" — that
exact bug shipped in commit a839c6db and silenced the fallback on
Render (live /health: "edge-tts:...: AttributeError: module 'edge_tts'
h..."). Never rename this file back to edge_tts.py; the regression
test in test_bot.py guards it.

VM NOTE: the dev VM's egress proxy MITMs TLS and aiohttp does not
honour the proxy CA for websocket upgrades, so a live Edge synthesis
cannot be proven from the VM (SSLCertVerificationError). Render has
direct internet, so plain defaults are correct in production — the live
proof is /health tts_ok / ack_clips_cached climbing after deploy.
Unit tests mock the edge_tts module.
"""

import asyncio
import threading

# agent key -> Edge voice (Gemini voice in brackets). All six are
# Microsoft NEURAL voices (not robotic concatenative voices), all
# Indian-region — the user speaks Bangla/Hinglish, so an Indian
# English / Hindi / Bengali neural voice reads their mixed Roman-script
# Hinglish-Banglish far more naturally than a US/GB voice. Every name
# below was verified against Microsoft's published neural voice list
# (2026-12-04). A wrong voice name fails the synthesis for that agent,
# so never change a name without re-verifying it.
EDGE_VOICE_BY_AGENT = {
    "research": "en-IN-NeerjaNeural",   # Kore
    "script": "hi-IN-SwaraNeural",      # Aoede
    "voice": "bn-IN-TanishaaNeural",    # Sulafat
    "visual": "en-GB-SoniaNeural",      # Leda — was hi-IN-KavyaNeural:
    # Kavya failed twice live (ConnectionClosedBeforeAudio) while the
    # other five Edge voices worked, so it is not on the Edge
    # read-aloud endpoint even though it is in Microsoft's list.
    # Sonia is a standard Edge voice, proven on the endpoint.
    "editor": "bn-BD-NabanitaNeural",   # Callirrhoe
    "dm": "mr-IN-AarohiNeural",         # Zephyr
}
EDGE_VOICE_DEFAULT = "en-IN-NeerjaNeural"

# Gemini voice name -> agent key (for callers that only know the voice).
_GEMINI_VOICE_TO_AGENT = {
    "Kore": "research",
    "Aoede": "script",
    "Sulafat": "voice",
    "Leda": "visual",
    "Callirrhoe": "editor",
    "Zephyr": "dm",
}


def edge_voice_for(agent_key=None, gemini_voice=None):
    """The Edge voice for an agent. Never raises, never returns empty."""
    if agent_key and agent_key in EDGE_VOICE_BY_AGENT:
        return EDGE_VOICE_BY_AGENT[agent_key]
    if gemini_voice and gemini_voice in _GEMINI_VOICE_TO_AGENT:
        return EDGE_VOICE_BY_AGENT[_GEMINI_VOICE_TO_AGENT[gemini_voice]]
    return EDGE_VOICE_DEFAULT


async def _synth_async(text, voice):
    """Collect the MP3 bytes for one utterance. Raises on failure."""
    import edge_tts  # lazy: the bot still imports without the package
    comm = edge_tts.Communicate(text, voice)
    buf = bytearray()
    async for chunk in comm.stream():
        if chunk.get("type") == "audio":
            buf.extend(chunk["data"])
    return bytes(buf)


def edge_speak(text, voice, timeout=60):
    """Synthesise `text` with Edge TTS. Returns (mp3_bytes|None, reason).

    Runs the async client on a worker thread with its own event loop,
    so it is safe to call from any thread — including a thread that
    already has a running asyncio loop (the voice path calls TTS from
    asyncio.to_thread workers). Never raises; a timeout or any error
    returns (None, reason) so the caller can fail loud.
    """
    if not text or not text.strip():
        return None, "edge-tts: empty text"
    result = {}

    def _target():
        try:
            loop = asyncio.new_event_loop()
            try:
                result["out"] = loop.run_until_complete(
                    _synth_async(text, voice))
            finally:
                loop.close()
        except Exception as exc:  # noqa: BLE001 — surfaced as reason
            result["err"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join(timeout if timeout and timeout > 0 else 60)
    if thread.is_alive():
        return None, f"edge-tts:{voice}: timeout after {timeout}s"
    if "err" in result:
        exc = result["err"]
        return None, (f"edge-tts:{voice}: {type(exc).__name__}: {exc}")
    out = result.get("out") or b""
    if not out:
        return None, f"edge-tts:{voice}: no audio"
    return out, f"edge-tts:{voice}"
