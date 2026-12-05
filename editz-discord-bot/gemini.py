# -*- coding: utf-8 -*-
"""
Gemini client (plain REST, no extra SDK).

Models (same as the Editz Agents Android app v1.1.0):
  Text: gemini-3.8-flash  -> fallback gemini-3.5-flash-lite
  Voice understand: gemini-3.5-flash-lite FIRST (fastest — speed matters
    for a live voice turn) -> fallback gemini-3.8-flash
  TTS:  gemini-3.1-flash-tts-preview -> gemini-2.5-flash-preview-tts ->
    gemini-3.8-flash-tts -> ElevenLabs (OPTIONAL: only when
    ELEVENLABS_API_KEY + a voice id are set; skipped cleanly
    otherwise — never asked for) -> Edge TTS (free, no key, Bengali
    SSML with human-like pauses; fallback when the shared-project
    Gemini TTS quota 429s on every model — see generate_speech and
    edge_tts_fallback.py) -> device TTS (local engine probe, last
    resort — see device_tts.py). Full chain in generate_speech; the
    per-agent Jarvis voice set lives in jarvis_voices.py.

IMPORTANT: gemini-3.8-flash REJECTS temperature / top_p / top_k — the
request body contains ONLY maxOutputTokens (plus responseModalities /
speechConfig for TTS). The old gemini-2.0-flash is retired (404).

SEPARATE BRAIN PER AGENT: each agent has its OWN Gemini API key, from
env GEMINI_API_KEY_<AGENT> (RESEARCH, SCRIPT, VOICE, VISUAL, EDITOR,
DM). Every call that produces an agent's words — text replies, reply
generation for voice turns, TTS — uses ONLY that agent's key. A missing
per-agent key falls back to the shared GEMINI_API_KEY so nothing breaks.
The voice-understand call is the one exception: it is the bot's EARS
(transcribe + route), run before any agent is known, so it uses the
shared key; the reply itself is always generated with the called
agent's own key. Keys come from env only — never baked in, never logged.
"""

import base64
import json
import os
import re
import time

import requests

from device_tts import device_tts_speak as _device_tts_speak
from edge_tts_fallback import edge_speak as _edge_speak
from edge_tts_fallback import edge_voice_for as _edge_voice_for
from edge_tts_fallback import edge_voice_spec_for as _edge_voice_spec_for
from elevenlabs_tts import elevenlabs_speak as _elevenlabs_speak
from elevenlabs_tts import is_configured as _elevenlabs_configured

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
TEXT_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
VOICE_UNDERSTAND_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash"]
TTS_MODELS = ["gemini-3.1-flash-tts-preview", "gemini-2.5-flash-preview-tts",
              "gemini-3.8-flash-tts"]
IMAGE_MODEL = "gemini-2.0-flash-preview-image-generation"
# NOTE: the documented Gemini TTS models are gemini-3.1-flash-tts-preview
# and gemini-2.5-flash-preview-tts (checked 2026-12-04) — they go FIRST.
# gemini-3.8-flash-tts is NOT in any Google documentation; it stays last
# in case it exists. (The old order tried the unverified model first on
# every TTS call, so every greeting/ack/reply wasted a failed request.)
TIMEOUT = 60
AUDIO_TIMEOUT = 90

# agent key -> its own API-key env var (falls back to GEMINI_API_KEY).
AGENT_KEY_ENV = {
    "research": "GEMINI_API_KEY_RESEARCH",
    "script": "GEMINI_API_KEY_SCRIPT",
    "voice": "GEMINI_API_KEY_VOICE",
    "visual": "GEMINI_API_KEY_VISUAL",
    "editor": "GEMINI_API_KEY_EDITOR",
    "dm": "GEMINI_API_KEY_DM",
}


class GeminiError(Exception):
    pass


def _api_key(agent_key=None):
    """The key for one agent (its own), else the shared key.

    agent_key is the agent's key ("research", "script", ...). A missing
    or empty per-agent key falls back to GEMINI_API_KEY.
    """
    if agent_key:
        env_name = AGENT_KEY_ENV.get(agent_key)
        if env_name:
            own = os.environ.get(env_name, "").strip()
            if own:
                return own
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiError(
            "GEMINI_API_KEY set kora nei — hosting-er env vars-e tomar free "
            "Gemini key boshao (Google AI Studio theke)."
        )
    return key


def count_agent_keys_set():
    """How many per-agent keys are set (count only, never values)."""
    return sum(1 for env in AGENT_KEY_ENV.values()
               if os.environ.get(env, "").strip())


def _post(model, body, agent_key=None, timeout=TIMEOUT):
    url = f"{API_BASE}/{model}:generateContent?key={_api_key(agent_key)}"
    resp = requests.post(url, json=body, timeout=timeout)
    return resp


def _extract_text(resp_json):
    try:
        parts = resp_json["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, TypeError):
        return ""


def generate_text(prompt, system_prompt="", agent_key=None):
    """Return (text, model_used). Raises GeminiError on failure.

    agent_key: the agent whose brain answers ("research", ...). Its own
    key is used; missing per-agent key falls back to the shared key.
    """
    full_prompt = (system_prompt + "\n\nUser: " + prompt) if system_prompt else prompt
    body = {
        "contents": [{"parts": [{"text": full_prompt}]}],
        # NOTE: no temperature / top_p / top_k — 3.8 Flash rejects them.
        "generationConfig": {"maxOutputTokens": 1000},
    }
    last_error = "unknown error"
    for model in TEXT_MODELS:
        try:
            resp = _post(model, body, agent_key=agent_key)
        except requests.RequestException as exc:
            last_error = f"network error: {exc}"
            continue
        if resp.status_code in (404, 400):
            # Retired model / bad request for this model -> try fallback.
            last_error = f"{model}: HTTP {resp.status_code}"
            continue
        if resp.status_code != 200:
            # A 429 (or 5xx) on the FIRST model must NOT abort the call:
            # live 2026-12-04 the reply path died on a 3.8-flash 429
            # while the second model (3.5-flash-lite) was never tried,
            # so every turn fell into the "try again later" fallback.
            # Try the next model; raise only when all have failed.
            last_error = f"{model}: HTTP {resp.status_code}"
            continue
        text = _extract_text(resp.json())
        if text:
            return text, model
        last_error = f"{model}: empty reply"
    raise GeminiError(
        "Gemini reply dite parlo na (" + last_error + ")."
    )


def understand_voice(audio_wav_bytes, agent_lines):
    """EARS ONLY: transcribe voice audio AND say which agent was called.

    `agent_lines` is a list of "Name — one-line job" strings for the 6
    agents. Returns (transcript, agent_name_or_None).
    - transcript: exactly what the person said ("" if unintelligible).
    - agent_name: the full agent name the person called, or None.
    The REPLY is deliberately NOT drafted here: it is generated
    afterwards with the called agent's OWN key (separate brain per
    agent), using the local detect_agent() result as authoritative.
    Uses the shared key (no agent is known yet at this step) and the
    fastest model first (3.5-flash-lite -> 3.8-flash) for a quick turn.
    On any failure returns ("", None) — the caller then stays silent
    instead of guessing. Raises GeminiError only when the key is missing
    or every model rejects the request (so the caller can log it).
    """
    b64 = base64.b64encode(audio_wav_bytes).decode()
    agents_text = "\n".join(f"- {line}" for line in agent_lines)
    instruction = (
        "You hear one person speaking in a Discord voice channel. "
        "First transcribe EXACTLY what they said (same language as spoken, "
        "usually Hinglish/Bangla). Then check whether they called one of "
        "these agents by name:\n" + agents_text + "\n"
        "Return ONLY this JSON, no other text: "
        '{"transcript": "...", "agent": "Research Agent" or null}'
    )
    body = {
        "contents": [{"parts": [
            {"inlineData": {"mimeType": "audio/wav", "data": b64}},
            {"text": instruction},
        ]}],
        "generationConfig": {"maxOutputTokens": 300},
    }
    last_error = "unknown error"
    for model in VOICE_UNDERSTAND_MODELS:
        try:
            url = f"{API_BASE}/{model}:generateContent?key={_api_key()}"
            resp = requests.post(url, json=body, timeout=AUDIO_TIMEOUT)
        except requests.RequestException as exc:
            last_error = f"network error: {exc}"
            continue
        if resp.status_code in (404, 400):
            last_error = f"{model}: HTTP {resp.status_code}"
            continue
        if resp.status_code != 200:
            # Same rule as generate_text: a 429 on the first model must
            # not abort the call — try the next model first. (Live
            # 2026-12-04: a lite 429 would have killed understanding
            # even though 3.8-flash was never tried.)
            last_error = f"{model}: HTTP {resp.status_code}"
            continue
        text = _extract_text(resp.json())
        transcript, agent_name = _parse_voice_json(text)
        if transcript:
            return transcript, agent_name
        last_error = f"{model}: empty/unparseable reply"
    # All models failed or gave nothing usable — stay silent, don't guess.
    print(f"[gemini] voice understand failed ({last_error})")
    if "HTTP" in last_error or "network error" in last_error:
        # Every model rejected the request (quota/down) — fail LOUD so
        # the caller posts the diagnostic instead of silent nothing.
        raise GeminiError(last_error)
    return "", None


def _parse_voice_json(text):
    """Parse {"transcript":..., "agent":...} from model text.

    Returns (transcript, agent_name_or_None). Lenient: strips ```json
    fences and falls back to regex field extraction.
    """
    if not text:
        return "", None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        if isinstance(data, dict):
            return (
                str(data.get("transcript") or "").strip(),
                (str(data.get("agent")).strip()
                 if data.get("agent") else None),
            )
    except (ValueError, TypeError, AttributeError):
        pass
    # Regex fallback for partially-broken JSON.
    def _field(name):
        m = re.search(r'"' + name + r'"\s*:\s*"((?:[^"\\]|\\.)*)"',
                      cleaned, re.DOTALL)
        if not m:
            return ""
        try:
            return json.loads('"' + m.group(1) + '"')
        except ValueError:
            return m.group(1)
    transcript = _field("transcript")
    agent_raw = _field("agent")
    agent_name = agent_raw.strip() if agent_raw and agent_raw != "null" else None
    return transcript, agent_name


def generate_speech(text, voice="Aoede", agent_key=None, timeout=TIMEOUT):
    """Text -> spoken audio bytes (MP3). Returns (bytes, model_used) or (None, error).

    agent_key: the agent speaking — its own key is used for the TTS call.
    timeout: per-model-attempt cap (default 60s — a live reply is worth
    waiting for; the ack-clip warm-up passes a shorter cap so a slow
    endpoint cannot stall the whole warm-up for minutes).
    """
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}
            },
        },
    }
    # EVERY attempt is reported, not just the last one: live /health
    # showed only "gemini-3.8-flash-tts: HTTP 429" and nobody could tell
    # whether the first two models 404'd (unavailable) or also 429'd
    # (quota) — that distinction decides the fix.
    # Each model is tried TWICE before moving on (retry once): a single
    # transient failure must not kill the agent's own Gemini voice.
    # A 429 is retried once too — the quota window may just have
    # reopened, and the retry costs one fast round-trip. After all
    # retries the Bengali Edge fallback below takes over.
    attempts = []
    for model in TTS_MODELS:
        for attempt_no in (1, 2):
            try:
                resp = _post(model, body, agent_key=agent_key,
                             timeout=timeout)
            except requests.RequestException as exc:
                attempts.append(f"{model}#{attempt_no}: {exc}")
                continue
            if resp.status_code in (404, 400):
                attempts.append(
                    f"{model}#{attempt_no}: HTTP {resp.status_code}")
                break  # retired/bad model — retrying cannot help
            if resp.status_code != 200:
                attempts.append(
                    f"{model}#{attempt_no}: HTTP {resp.status_code}")
                continue
            try:
                parts = resp.json()["candidates"][0]["content"]["parts"]
                for part in parts:
                    data = part.get("inlineData", {}).get("data")
                    if data:
                        return base64.b64decode(data), model
                attempts.append(f"{model}#{attempt_no}: 200 but no audio")
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                attempts.append(
                    f"{model}#{attempt_no}: bad response ({exc})")
                continue
            break  # 200 without audio — retrying the same model is futile
    # All three Gemini models failed — usually HTTP 429: the free-tier
    # TTS quota is per-PROJECT, and all six per-agent keys live in one
    # project, so they exhaust together. The chain continues in
    # Jarvis's own order (Round 4):
    #   (2) ElevenLabs — Jarvis's premium voice, OPTIONAL: only when
    #       its env key + a voice id are set. Unconfigured means one
    #       note in the reason and the chain moves on; the bot works
    #       perfectly without it, and the user is never asked for a key.
    if _elevenlabs_configured(agent_key):
        audio, el_reason = _elevenlabs_speak(
            text, agent_key=agent_key, timeout=timeout)
        if audio:
            return audio, "elevenlabs"
        attempts.append(el_reason)
    else:
        attempts.append("elevenlabs: not configured (no key)")
    #   (3) Edge TTS (free, no key) — the called agent's own mapped
    #       BENGALI voice (bn-IN/bn-BD only, with rate/pitch to
    #       distinguish the two shared voices) spoken as SSML with
    #       human-like pauses (see edge_tts_fallback.ssml_for) —
    #       never a Marathi/Hindi/English voice, which reads Bengali
    #       text as gibberish (live 2026-12-04).
    edge_voice, edge_rate, edge_pitch = _edge_voice_spec_for(
        agent_key, voice)
    audio, edge_reason = _edge_speak(
        text, edge_voice, timeout=timeout, rate=edge_rate,
        pitch=edge_pitch)
    if audio:
        return audio, f"edge-tts:{edge_voice}"
    attempts.append(edge_reason)
    #   (4) Device TTS — the last resort (a local engine probe:
    #       pyttsx3 / espeak). On Render no local engine exists, so
    #       this returns instantly and the turn fails LOUD below with
    #       the full chain reason; the caller posts the reply as text
    #       instead of staying silent or speaking a canned line.
    audio, dev_reason = _device_tts_speak(text, agent_key=agent_key)
    if audio:
        return audio, dev_reason
    attempts.append(dev_reason)
    return None, "; ".join(attempts) if attempts else "TTS failed on all models"


def generate_image(prompt, agent_key=None, timeout=60):
    """Text -> image bytes (PNG/JPEG). Returns (bytes, model_used) or
    (None, reason) — NEVER raises, and there is no fallback model.

    NOTE: this model may 403 in this region — that is EXPECTED and the
    caller handles it; do not work around it.
    """
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    try:
        resp = _post(IMAGE_MODEL, body, agent_key=agent_key, timeout=timeout)
    except GeminiError as exc:
        return None, f"{IMAGE_MODEL}: {exc}"
    except requests.RequestException as exc:
        return None, f"{IMAGE_MODEL}: network error: {exc}"
    if resp.status_code != 200:
        return None, f"{IMAGE_MODEL}: HTTP {resp.status_code}"
    try:
        parts = resp.json()["candidates"][0]["content"]["parts"]
        for part in parts:
            data = part.get("inlineData", {}).get("data")
            if data:
                return base64.b64decode(data), IMAGE_MODEL
        return None, f"{IMAGE_MODEL}: 200 but no image part"
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        return None, f"{IMAGE_MODEL}: bad response ({exc})"


# ---------------------------------------------------------------- Veo 3.1 video (paid Track B)

# Veo is an OPTIONAL PAID track: it works ONLY with a billing-enabled
# key in GEMINI_API_KEY_VEO. There is NO fallback to the shared key —
# if GEMINI_API_KEY_VEO is absent, Track B is simply unavailable.
VEO_MODELS = {"lite": "veo-3.1-generate-preview",
              "fast": "veo-3.1-fast-generate-preview"}
VEO_COST_PER_SEC = {"lite": 0.05, "fast": 0.10}  # USD, 720p


def veo_key_present():
    """True when a Veo (billing-enabled) key is set."""
    return bool(os.environ.get("GEMINI_API_KEY_VEO", "").strip())


def _veo_key():
    """The Veo key ONLY — never _api_key() (no shared-key fallback)."""
    return os.environ.get("GEMINI_API_KEY_VEO", "").strip()


def generate_video_clip(prompt, duration_seconds=8, model="lite",
                        poll_interval=10, timeout=600):
    """Text -> short video clip bytes (MP4). Returns (bytes, model_used)
    or (None, reason) — NEVER raises.

    Veo only makes 4/6/8-second clips, 9:16. Flow: :predict (starts a
    long-running operation) -> poll the operation until done -> download
    the video uri. NOTE: Veo uses :predict, NOT :generateContent.
    """
    veo_model = VEO_MODELS.get(model)
    if veo_model is None:
        return None, (f"unknown Veo model '{model}' — "
                      "'lite' ba 'fast' dao.")
    if duration_seconds not in (4, 6, 8):
        return None, ("Veo clip 4, 6 ba 8 sec-er hoy — onno duration "
                      "cholbe na.")
    key = _veo_key()
    if not key:
        return None, ("GEMINI_API_KEY_VEO set kora nei — Veo (paid "
                      "Track B) er jonno billing-enabled Gemini key lagbe.")
    # Step 1: predict — start the long-running operation.
    try:
        resp = requests.post(
            f"{API_BASE}/{veo_model}:predict?key={key}",
            json={"instances": [{"prompt": prompt}],
                  "parameters": {"aspectRatio": "9:16",
                                 "durationSeconds": duration_seconds}},
            timeout=60)
    except requests.RequestException as exc:
        return None, f"network error: {exc}"
    if resp.status_code != 200:
        return None, f"{veo_model}: HTTP {resp.status_code}"
    try:
        op_name = resp.json().get("name")
    except (ValueError, AttributeError):
        op_name = None
    if not op_name:
        return None, f"{veo_model}: no operation name in predict reply."
    # Step 2: poll the operation until done (or timeout).
    op_url = ("https://generativelanguage.googleapis.com/v1beta/"
              f"{op_name}?key={key}")
    deadline = time.monotonic() + timeout
    video_uri = None
    while True:
        try:
            resp = requests.get(op_url, timeout=30)
        except requests.RequestException as exc:
            return None, f"network error: {exc}"
        if resp.status_code != 200:
            return None, f"{veo_model}: HTTP {resp.status_code}"
        try:
            data = resp.json()
        except ValueError:
            return None, f"{veo_model}: bad operation reply."
        if data.get("done"):
            if data.get("error"):
                err = data["error"]
                msg = (err.get("message", str(err))
                       if isinstance(err, dict) else str(err))
                return None, f"Veo operation failed: {msg}"
            try:
                video_uri = (data["response"]["generatedVideos"][0]
                             ["video"]["uri"])
            except (KeyError, IndexError, TypeError):
                return None, (f"{veo_model}: no video uri in "
                              "operation result.")
            break
        if time.monotonic() >= deadline:
            return None, ("Veo generation timeout (clip-ta toiri holo na) "
                          "— ektu pore abar try koro.")
        time.sleep(poll_interval)
    # Step 3: download the video bytes.
    sep = "&key=" if "?" in video_uri else "?key="
    try:
        resp = requests.get(video_uri + sep + key, timeout=120)
    except requests.RequestException as exc:
        return None, f"network error: {exc}"
    if resp.status_code != 200:
        return None, f"Veo download failed: HTTP {resp.status_code}"
    return resp.content, veo_model
