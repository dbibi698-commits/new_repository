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

CHAIN (Round 4): gemini.generate_speech tries, in order — (1) the
three Gemini TTS models (per-agent key), (2) ElevenLabs when its key
+ voice id are set (optional, skipped cleanly otherwise), (3) Edge
TTS here, (4) device TTS. Gemini stays first, so it resumes
automatically the moment its quota recovers — Edge is a fallback,
not a replacement.

HUMAN-LIKE (Round 4): Edge synthesis now sends SSML (ssml_for) —
natural 350ms pauses between sentences (450ms after ! / ?), short
150ms breaths at commas, the agent's rate/pitch as SSML prosody.
If Edge rejects the SSML, plain text is retried once with the same
voice, so a malformed SSML can never silence an agent.

VOICES: one distinct BENGALI Edge voice per agent (bn-IN / bn-BD
only — NEVER a non-Bengali voice). The agents speak Bangla, so a
Bengali neural voice reads their Bengali text intelligibly; a
Marathi/Hindi/English voice reading the same Bengali text is
gibberish (live 2026-12-04: the DM agent's mr-IN-AarohiNeural
fallback made its Bengali incomprehensible, and the user heard
"Voice Agent spoke twice but the Bengali could not be understood").
Microsoft's Bengali neural list has exactly FOUR voices, so two are
shared — pitch/rate variations make all six distinguishable:
  research (Kore)   bn-IN-TanishaaNeural  F  +0%  +0Hz
  script (Aoede)    bn-BD-NabanitaNeural  F  +0%  +0Hz
  voice (Sulafat)   bn-IN-BashkarNeural   M  +0%  +0Hz
  visual (Leda)     bn-BD-PradeepNeural   M  +0%  +0Hz
  editor (Callirrhoe) bn-IN-TanishaaNeural F +5% +6Hz (higher+faster)
  dm (Zephyr)       bn-BD-NabanitaNeural  F  -5%  -4Hz (lower+slower)
Every name below was verified against Microsoft's published neural
voice list (2026-12-04). A wrong voice name fails the synthesis for
that agent, so never change a name without re-verifying it. The
test harness asserts every fallback voice starts with "bn-".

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

from jarvis_voices import clean_speech_text, split_sentences


def _escape_xml(text):
    """Escape text for SSML (never speak raw markup)."""
    return (text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;"))


def ssml_for(text, voice, rate=None, pitch=None):
    """Human-like SSML for one utterance (pure function, never raises).

    A flat TTS read sounds robotic; real humans pause. Sentences get
    a 350ms break (450ms after ! / ? — excitement and questions hang
    in the air a beat longer), commas get a short 150ms breath. The
    voice's own rate/pitch ride inside <prosody> (never also passed
    as Communicate kwargs — that would double-apply them). Markdown
    and emoji are stripped first (clean_speech_text) so the voice
    never reads asterisks aloud. xml:lang follows the voice's locale
    (bn-IN vs bn-BD). Returns "" for empty text.
    """
    clean = clean_speech_text(text)
    if not clean:
        return ""
    lang = "bn-BD" if voice.startswith("bn-BD") else "bn-IN"
    sentences = split_sentences(clean)
    body = []
    for idx, sent in enumerate(sentences):
        chunks = [_escape_xml(c.strip()) for c in sent.split(",")]
        chunks = [c for c in chunks if c]
        body.append('<break time="150ms"/>'.join(chunks))
        if idx < len(sentences) - 1:
            last = sent.strip()[-1:] if sent.strip() else ""
            if last in ("!", "?"):
                body.append('<break time="450ms"/>')
            else:
                body.append('<break time="350ms"/>')
    inner = "".join(body)
    attrs = []
    if rate:
        attrs.append('rate="%s"' % rate)
    if pitch:
        attrs.append('pitch="%s"' % pitch)
    if attrs:
        inner = '<prosody %s>%s</prosody>' % (" ".join(attrs), inner)
    return ('<speak version="1.0" '
            'xmlns="http://www.w3.org/2001/10/synthesis" '
            'xml:lang="%s"><voice name="%s">%s</voice></speak>'
            % (lang, voice, inner))

# agent key -> (Edge voice, rate, pitch). ALL voices are Bengali
# (bn-IN / bn-BD) — see the VOICES note above. Two voices are shared
# (Tanishaa, Nabanita) with pitch/rate variations so all six agents
# still sound distinct.
EDGE_VOICE_SPEC_BY_AGENT = {
    "research": ("bn-IN-TanishaaNeural", "+0%", "+0Hz"),    # Kore
    "script": ("bn-BD-NabanitaNeural", "+0%", "+0Hz"),      # Aoede
    "voice": ("bn-IN-BashkarNeural", "+0%", "+0Hz"),        # Sulafat
    "visual": ("bn-BD-PradeepNeural", "+0%", "+0Hz"),       # Leda
    "editor": ("bn-IN-TanishaaNeural", "+5%", "+6Hz"),      # Callirrhoe
    "dm": ("bn-BD-NabanitaNeural", "-5%", "-4Hz"),          # Zephyr
}
# agent key -> Edge voice name (derived from the specs above; kept
# for callers that only need the name).
EDGE_VOICE_BY_AGENT = {
    key: spec[0] for key, spec in EDGE_VOICE_SPEC_BY_AGENT.items()
}
EDGE_VOICE_DEFAULT = "bn-IN-TanishaaNeural"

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


def edge_voice_spec_for(agent_key=None, gemini_voice=None):
    """The (voice, rate, pitch) Edge spec for an agent.

    Rate/pitch distinguish the two agents that share a Bengali voice
    (editor shares Tanishaa with research, dm shares Nabanita with
    script). Never raises; defaults to the research spec.
    """
    if agent_key and agent_key in EDGE_VOICE_SPEC_BY_AGENT:
        return EDGE_VOICE_SPEC_BY_AGENT[agent_key]
    if gemini_voice and gemini_voice in _GEMINI_VOICE_TO_AGENT:
        return EDGE_VOICE_SPEC_BY_AGENT[
            _GEMINI_VOICE_TO_AGENT[gemini_voice]]
    return EDGE_VOICE_SPEC_BY_AGENT["research"]


async def _synth_async(text, voice, rate=None, pitch=None, ssml=False):
    """Collect the MP3 bytes for one utterance. Raises on failure.

    ssml=True: `text` is already SSML (built by ssml_for, prosody
    inside it) — rate/pitch must NOT also be passed as Communicate
    kwargs, or Edge would apply them twice.
    """
    import edge_tts  # lazy: the bot still imports without the package
    kwargs = {}
    if not ssml:
        if rate:
            kwargs["rate"] = rate
        if pitch:
            kwargs["pitch"] = pitch
    comm = edge_tts.Communicate(text, voice, **kwargs)
    buf = bytearray()
    async for chunk in comm.stream():
        if chunk.get("type") == "audio":
            buf.extend(chunk["data"])
    return bytes(buf)


def _edge_synth(text, voice, timeout=60, rate=None, pitch=None,
                ssml=False):
    """One synthesis attempt on a worker thread. Returns
    (mp3_bytes|None, reason). Never raises."""
    result = {}

    def _target():
        try:
            loop = asyncio.new_event_loop()
            try:
                result["out"] = loop.run_until_complete(
                    _synth_async(text, voice, rate=rate, pitch=pitch,
                                 ssml=ssml))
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


def edge_speak(text, voice, timeout=60, rate=None, pitch=None,
               ssml=True):
    """Synthesise `text` with Edge TTS. Returns (mp3_bytes|None, reason).

    Human-like first: the text is sent as SSML (ssml_for) with
    natural pauses between sentences and the agent's rate/pitch as
    prosody. If Edge rejects the SSML for any reason, plain text is
    retried ONCE with the same voice/rate/pitch — a malformed SSML
    must never silence an agent that plain text could have spoken.
    Runs the async client on a worker thread with its own event loop,
    so it is safe to call from any thread — including a thread that
    already has a running asyncio loop (the voice path calls TTS from
    asyncio.to_thread workers). Never raises; a timeout or any error
    returns (None, reason) so the caller can fail loud.
    """
    if not text or not text.strip():
        return None, "edge-tts: empty text"
    if ssml:
        ssml_text = ssml_for(text, voice, rate=rate, pitch=pitch)
        if ssml_text:
            audio, reason = _edge_synth(ssml_text, voice,
                                        timeout=timeout, ssml=True)
            if audio:
                return audio, reason
            plain_audio, plain_reason = _edge_synth(
                text, voice, timeout=timeout, rate=rate, pitch=pitch)
            if plain_audio:
                return plain_audio, plain_reason
            return None, "%s; plain retry: %s" % (reason, plain_reason)
    return _edge_synth(text, voice, timeout=timeout, rate=rate,
                       pitch=pitch)
