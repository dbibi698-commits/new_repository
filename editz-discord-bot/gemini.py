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
import os

import requests

API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
TEXT_MODELS = ["gemini-3.8-flash", "gemini-3.5-flash-lite"]
TTS_MODELS = ["gemini-3.8-flash-tts", "gemini-3.1-flash-tts-preview"]
TIMEOUT = 60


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
