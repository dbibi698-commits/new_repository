# -*- coding: utf-8 -*-
"""
Live voice (Surprise B) — PREPARE-ONLY, Gemini Live API.

STATUS: eta shudhu prostuti (prepare-only). Asli live voice chalano
hobe pore, jokhon LIVE_VOICE=1 kora hobe. Default OFF.

FALLBACK RULE (docstring + code — duto jaigatei):
  LIVE_VOICE flag OFF thakle, BA live connection-er kono step fail
  korle, bot SILENTLY crash korbe NA — ekhonkar request/response
  TTS path-e (voice_chat.py) fire jabe. Live voice kokhono bot-ke
  bondho korbe na.

HONEST TIMING: ack instant (cached ack clip, <1s), kintu FULL reply
stream hote ~1-2s lage. Kokhono millisecond-scale-e full reply-er
claim kora hobe na — na ekhane, na bot-er kothao.

`websockets` import kora hoy SUDHU connect()-er somoy (lazy) — module
import-er somoy na. websockets install na thakle connect() RuntimeError
dey ("websockets not installed"), kintu import kokhono fail kore na.
"""

import os

LIVE_VOICE_ENV = "LIVE_VOICE"
GEMINI_LIVE_URL = (
    "wss://generativelanguage.googleapis.com/ws/"
    "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
)
LIVE_MODEL = "gemini-2.0-flash-exp"


def live_voice_enabled():
    """LIVE_VOICE=1 hole True, na hole False (default OFF)."""
    return os.environ.get(LIVE_VOICE_ENV, "0").strip() == "1"


class LiveVoiceSession:
    """Ekta Gemini Live session (websockets sync client).

    connect() -> None (raises RuntimeError on failure).
    send_audio_chunk(pcm_bytes) -> None.
    receive_audio() -> bytes|None (ekta audio chunk, na thakle None).
    close() -> None (kokhono raise kore na).
    """

    def __init__(self, api_key=None, model=LIVE_MODEL):
        self.api_key = (api_key or "").strip()
        self.model = model or LIVE_MODEL
        self._ws = None
        self.connected = False

    def connect(self):
        """Live session kholo. `websockets` ekhanei import hoy (lazy).

        Raises RuntimeError: websockets missing / key missing /
        connection fail. Caller-ke fallback-e jete hobe.
        """
        if self.connected:
            return
        try:
            from websockets.sync.client import connect as ws_connect
        except ImportError:
            raise RuntimeError(
                "websockets not installed — live voice chalano jabe na. "
                "Current request/response TTS path use hocche.")
        if not self.api_key:
            raise RuntimeError(
                "Gemini key nei — live voice chalano jabe na. "
                "Current request/response TTS path use hocche.")
        url = f"{GEMINI_LIVE_URL}?key={self.api_key}"
        try:
            self._ws = ws_connect(url, max_size=10 * 1024 * 1024)
            self._ws.send(
                '{"setup": {"model": "models/' + self.model + '", '
                '"generation_config": {"response_modalities": ["AUDIO"]}}}')
            self.connected = True
        except Exception as exc:
            self._ws = None
            self.connected = False
            raise RuntimeError(
                f"Live voice connect fail korlo ({exc}) — current "
                "request/response TTS path use hocche.")

    def send_audio_chunk(self, pcm_bytes):
        """Mic-er ekta audio chunk Live-e pathao.

        Connected na thakle RuntimeError. Kokhono silent drop na —
        caller error-ta dekhte pabe.
        """
        if not self.connected or self._ws is None:
            raise RuntimeError("live voice connected nei — chunk pathano jayni")
        if not pcm_bytes:
            return
        import base64
        import json
        payload = json.dumps({
            "realtime_input": {
                "media_chunks": [{
                    "mime_type": "audio/pcm",
                    "data": base64.b64encode(pcm_bytes).decode(),
                }]
            }
        })
        self._ws.send(payload)

    def receive_audio(self):
        """Live theke ekta audio chunk nao (bytes), na thakle None.

        Connected na thakle RuntimeError. Text-only reply ashle None.
        """
        if not self.connected or self._ws is None:
            raise RuntimeError("live voice connected nei — audio neoa jayni")
        import base64
        import json
        try:
            message = self._ws.recv(timeout=2)
        except Exception:
            return None
        try:
            data = json.loads(message)
        except (ValueError, TypeError):
            return None
        try:
            parts = (data.get("serverContent", {})
                     .get("modelTurn", {}).get("parts", []))
            for part in parts:
                audio = part.get("inlineData", {}).get("data")
                if audio:
                    return base64.b64decode(audio)
        except Exception:
            return None
        return None

    def close(self):
        """Session bondho koro. Kokhono raise kore na."""
        try:
            if self._ws is not None:
                self._ws.close()
        except Exception:
            pass
        self._ws = None
        self.connected = False


def start_live_voice(api_key=None):
    """Live voice session start koro — (session|None, reason).

    Flag OFF hole (None, reason) — current TTS path cholbe.
    Connect fail holeo (None, reason) — bot crash korbe na, current
    request/response TTS path-e fire jabe. Kokhono raise kore na.
    """
    if not live_voice_enabled():
        return None, ("LIVE_VOICE off ache (default) — current "
                      "request/response TTS path use hocche")
    key = (api_key or "").strip() or os.environ.get(
        "GEMINI_API_KEY", "").strip()
    session = LiveVoiceSession(api_key=key)
    try:
        session.connect()
    except RuntimeError as exc:
        return None, (f"{exc} Current request/response TTS path "
                      "use hocche.")
    except Exception as exc:
        return None, (f"live voice start korte parlam na ({exc}) — "
                      "current request/response TTS path use hocche.")
    return session, "live voice connected"
