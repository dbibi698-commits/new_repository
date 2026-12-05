# -*- coding: utf-8 -*-
"""Jarvis voice inventory — mirrored from the JARVIS Android app source.

The user asked for REAL human-like voices "using ALL the voice types
that exist inside JARVIS". This module is the single source of truth
for what Jarvis has, so the Discord bots speak with the same voices
Jarvis itself uses. Sources (all read from the APK source, 2026-12-05):

  * 29 Gemini prebuilt TTS voices — Editz Agents app
    app/src/main/java/com/editz/agents/ProVoices.kt (Voice Pro v1.2.0,
    "All Gemini prebuilt voices (Google's list, 2026)"). Jarvis's own
    change_voice list is a 12-voice subset of the same 29
    (jarvis-v2/JarvisAI/.../core/Persona.kt:167).
  * Per-agent defaults + pitch/rate — Editz Agents app
    app/src/main/java/com/editz/agents/Agents.kt (voiceName, ttsPitch,
    ttsRate per agent). The 6 defaults never change:
    Research=Kore, Script=Aoede, Voice=Sulafat, Visual=Leda,
    Editor=Callirrhoe, DM=Zephyr.
  * ElevenLabs — jarvis-v2/JarvisAI/.../tools/ElevenLabsTts.kt (v1.3.8):
    model eleven_multilingual_v2, stability 0.5, similarity_boost 0.75,
    API key + Voice ID from Settings; unconfigured = falls back to
    device TTS automatically. Mirrored in elevenlabs_tts.py.
  * Offline Piper voices — jarvis-v2/JarvisAI/.../tools/OfflineVoice.kt
    (v1.9.4): en_US-lessac, hi_IN-rohan, bn_BD-google (Sherpa-ONNX
    VITS). Android-only — the Render server cannot run them, so they
    are documented here, not executed; the server's last resort is
    device_tts.py (pyttsx3 / espeak probe).
  * Device TTS — Android TextToSpeech with the per-agent pitch/rate
    below (Jarvis Prefs.offline_voice: en/hi/bn).

No secrets live here — only public voice names and prosody numbers.
"""

import re

# ---------------------------------------------------------------- Gemini voices
# (name, gender) — all 29 prebuilt Gemini TTS voices, exactly as in
# ProVoices.kt. NOTE: Kore is "M" in Google's list (the APK's
# ProVoices table says so); the agents still use it as the Research
# voice, as they always have.
GEMINI_VOICES = [
    ("Aoede", "F"), ("Autonoe", "F"), ("Callirrhoe", "F"),
    ("Despina", "F"), ("Erinome", "F"), ("Leda", "F"),
    ("Pulcherrima", "F"), ("Sulafat", "F"), ("Zephyr", "F"),
    ("Achird", "M"), ("Algenib", "M"), ("Algieba", "M"),
    ("Alnilam", "M"), ("Charon", "M"), ("Enceladus", "M"),
    ("Fenrir", "M"), ("Gacrux", "M"), ("Iapetus", "M"),
    ("Kore", "M"), ("Laomedeia", "M"), ("Orus", "M"),
    ("Puck", "M"), ("Rasalgethi", "M"), ("Schedar", "M"),
    ("Sadachbia", "M"), ("Sadaltager", "M"), ("Umbriel", "M"),
    ("Vindemiatrix", "M"), ("Zubenelgenubi", "M"),
]

GEMINI_VOICE_NAMES = [name for name, _ in GEMINI_VOICES]
_GEMINI_VOICE_GENDER = dict(GEMINI_VOICES)


def is_valid_gemini_voice(name):
    """True when `name` is one of the 29 real Gemini prebuilt voices."""
    return name in _GEMINI_VOICE_GENDER


def gemini_voice_gender(name):
    """'F' / 'M' for a real Gemini voice, '' otherwise."""
    return _GEMINI_VOICE_GENDER.get(name, "")


# ---------------------------------------------------------------- agent defaults
# The 6 per-agent Gemini voices — NEVER change without the user saying
# so (they corrected this explicitly on 2026-12-04: six DIFFERENT
# voices, one per agent).
AGENT_VOICE = {
    "research": "Kore",
    "script": "Aoede",
    "voice": "Sulafat",
    "visual": "Leda",
    "editor": "Callirrhoe",
    "dm": "Zephyr",
}

# Per-agent device-TTS prosody from Agents.kt (pitch, rate). Gemini
# TTS takes only the voice name; these numbers drive the device-TTS
# fallback and the local-engine last resort (device_tts.py).
AGENT_PROSODY = {
    "research": (1.1, 1.0),   # Kore
    "script": (1.2, 0.95),    # Aoede
    "voice": (1.3, 0.9),      # Sulafat
    "visual": (1.0, 1.0),     # Leda
    "editor": (0.9, 1.0),     # Callirrhoe
    "dm": (1.0, 1.05),        # Zephyr
}

# Jarvis's own change_voice list (Persona.kt) — the 12 voices the
# phone app offers. A subset of the 29 above.
JARVIS_CHANGE_VOICES = [
    "Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda",
    "Orus", "Zephyr", "Callirrhoe", "Autonoe", "Erinome", "Sulafat",
]

# Jarvis offline Piper voices (OfflineVoice.kt) — Android-only.
PIPER_VOICES = [
    ("en", "English — Lessac (Piper)"),
    ("hi", "Hindi — Rohan (Piper)"),
    ("bn", "Bengali — Google (Piper)"),
]

# ---------------------------------------------------------------- ElevenLabs
# Mirrors ElevenLabsTts.kt exactly: model + voice settings.
ELEVENLABS_MODEL = "eleven_multilingual_v2"
ELEVENLABS_STABILITY = 0.5
ELEVENLABS_SIMILARITY_BOOST = 0.75

# ---------------------------------------------------------------- speech text
# Spoken replies must sound like a human, not a lecture: 1-3 short
# sentences, ~600 chars max (the personas already promise this).
# Markdown/emoji must never be READ ALOUD ("asterisk asterisk" is not
# human-like), so they are stripped before any TTS call.
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2190-\u21FF"
    "\u2300-\u23FF\u2B00-\u2BFF\uFE0F\u200D]")
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_SENTENCE_RE = re.compile(r"[^।.!?]+[।.!?]+|[^।.!?]+$", re.DOTALL)


def clean_speech_text(text):
    """Strip markdown + emoji + extra whitespace from speakable text.

    Pure function, never raises. Returns "" for empty input.
    """
    if not text:
        return ""
    out = str(text)
    out = _LINK_RE.sub(r"\1", out)          # [label](url) -> label
    out = out.replace("**", "").replace("__", "")
    out = out.replace("`", "").replace("*", "").replace("_", "")
    out = re.sub(r"(^|\s)#{1,6}\s", r"\1", out)  # headings
    out = re.sub(r"(^|\n)>\s?", r"\1", out)      # quotes
    out = _EMOJI_RE.sub("", out)
    out = re.sub(r"[ \t]+", " ", out)
    out = re.sub(r"\n\s*\n+", "\n", out)
    return out.strip()


def split_sentences(text):
    """Split cleaned text into sentences (Bangla danda counts too)."""
    text = (text or "").strip()
    if not text:
        return []
    return [s.strip() for s in _SENTENCE_RE.findall(text) if s.strip()]


def shorten_for_speech(text, max_chars=600, max_sentences=3):
    """Human-short spoken text: at most `max_sentences` sentences and
    `max_chars` chars, cut at a sentence (then word) boundary.

    The full reply is always posted as text — voice only ever speaks
    the short version. Pure function, never raises.
    """
    clean = clean_speech_text(text)
    if not clean:
        return ""
    sentences = split_sentences(clean)
    picked = sentences[:max_sentences]
    out = " ".join(picked)
    while len(out) > max_chars and len(picked) > 1:
        picked = picked[:-1]
        out = " ".join(picked)
    if len(out) > max_chars:
        cut = out[:max_chars]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        out = cut
    return out.strip()
