# -*- coding: utf-8 -*-
"""
Gemini client (plain REST, no extra SDK).

Models (same as the Editz Agents Android app v1.1.0):
  Text: gemini-3.8-flash  -> fallback gemini-3.5-flash-lite
  TTS:  gemini-3.8-flash-tts -> fallback gemini-3.1-flash-tts-preview

IMPORTANT: gemini-3.8-flash REJECTS temperature / top_p / top_k — the
request body contains ONLY maxOutputTokens (plus responseModalities /
speechConfig for TTS). The old gemini-2.0-flash is retired (404).

Key comes from env GEMINI_API_KEY only — never baked in, never logged.
"""

import base64
import json
import os
import re

import requests

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
TEXT_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"]
TIMEOUT = 60
AUDIO_TIMEOUT = 90


class GeminiError(Exception):
    pass


def _api_key():
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiError(
            "GEMINI_API_KEY set kora nei — hosting-er env vars-e tomar free "
            "Gemini key boshao (Google AI Studio theke)."
        )
    return key


def _post(model, body):
    url = f"{API_BASE}/{model}:generateContent?key={_api_key()}"
    resp = requests.post(url, json=body, timeout=TIMEOUT)
    return resp


def _extract_text(resp_json):
    try:
        parts = resp_json["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
    except (KeyError, IndexError, TypeError):
        return ""


def generate_text(prompt, system_prompt=""):
    """Return (text, model_used). Raises GeminiError on failure."""
    full_prompt = (system_prompt + "\n\nUser: " + prompt) if system_prompt else prompt
    body = {
        "contents": [{"parts": [{"text": full_prompt}]}],
        # NOTE: no temperature / top_p / top_k — 3.8 Flash rejects them.
        "generationConfig": {"maxOutputTokens": 1000},
    }
    last_error = "unknown error"
    for model in TEXT_MODELS:
        try:
            resp = _post(model, body)
        except requests.RequestException as exc:
            last_error = f"network error: {exc}"
            continue
        if resp.status_code in (404, 400):
            # Retired model / bad request for this model -> try fallback.
            last_error = f"{model}: HTTP {resp.status_code}"
            continue
        if resp.status_code != 200:
            last_error = f"{model}: HTTP {resp.status_code}"
            raise GeminiError(last_error)
        text = _extract_text(resp.json())
        if text:
            return text, model
        last_error = f"{model}: empty reply"
    raise GeminiError(
        "Gemini reply dite parlo na (" + last_error + "). "
        "Key-ta check koro, ar ektu pore abar try koro."
    )


def understand_voice(audio_wav_bytes, agent_lines):
    """One call: transcribe voice audio AND draft the reply.

    `agent_lines` is a list of "Name — one-line job" strings for the 6
    agents. Returns (transcript, agent_name_or_None, reply_text).
    - transcript: exactly what the person said ("" if unintelligible).
    - agent_name: the full agent name the person called, or None.
    - reply_text: a SHORT reply (1-3 sentences) as that agent, "" if no
      agent was called.
    On any failure returns ("", None, "") — the caller then stays silent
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
        "If they called one by name, reply AS that agent: 1-3 short "
        "sentences, warm and natural like a real friend talking, in the "
        "same language the person spoke. No lecture, no lists, no blabber. "
        "If they did NOT call any agent by name, set agent to null and "
        "reply to an empty string. "
        "Return ONLY this JSON, no other text: "
        '{"transcript": "...", "agent": "Research Agent" or null, '
        '"reply": "..."}'
    )
    body = {
        "contents": [{"parts": [
            {"inlineData": {"mimeType": "audio/wav", "data": b64}},
            {"text": instruction},
        ]}],
        "generationConfig": {"maxOutputTokens": 600},
    }
    last_error = "unknown error"
    for model in TEXT_MODELS:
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
            last_error = f"{model}: HTTP {resp.status_code}"
            raise GeminiError(last_error)
        text = _extract_text(resp.json())
        transcript, agent_name, reply = _parse_voice_json(text)
        if transcript or reply:
            return transcript, agent_name, reply
        last_error = f"{model}: empty/unparseable reply"
    # All models failed or gave nothing usable — stay silent, don't guess.
    print(f"[gemini] voice understand failed ({last_error})")
    return "", None, ""


def _parse_voice_json(text):
    """Parse {"transcript":..., "agent":..., "reply":...} from model text.

    Returns (transcript, agent_name_or_None, reply). Lenient: strips
    ```json fences and falls back to regex field extraction.
    """
    if not text:
        return "", None, ""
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
                str(data.get("reply") or "").strip(),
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
    return transcript, agent_name, _field("reply")


def generate_speech(text, voice="Aoede"):
    """Text -> spoken audio bytes (MP3). Returns (bytes, model_used) or (None, error)."""
    body = {
        "contents": [{"parts": [{"text": text}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}
            },
        },
    }
    for model in TTS_MODELS:
        try:
            resp = _post(model, body)
        except requests.RequestException:
            continue
        if resp.status_code in (404, 400):
            continue
        if resp.status_code != 200:
            continue
        try:
            parts = resp.json()["candidates"][0]["content"]["parts"]
            for part in parts:
                data = part.get("inlineData", {}).get("data")
                if data:
                    return base64.b64decode(data), model
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    return None, "TTS failed on all models"
