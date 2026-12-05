# -*- coding: utf-8 -*-
"""Device TTS — the LAST resort in the speaking chain.

Jarvis on the phone ends its chain at Android's built-in TextToSpeech
(device TTS). A Render server has no Android TTS, so this module
probes for whatever local engine exists on the host, in order:

  1. pyttsx3 (cross-platform Python TTS, any installed voice) — rate
     from the agent's own Jarvis prosody (AGENT_PROSODY rate x 200 wpm).
  2. `espeak` / `espeak-ng` CLI — Bengali voice when available,
     default voice otherwise; WAV bytes out.

On Render neither engine exists (no apt-get on the build), so this
stage returns (None, "device-tts: no local engine on this host")
instantly and the caller fails LOUD with the full chain reason and
posts the reply as text — never silent, never a canned line. The
stage exists so the chain is complete and honest: Gemini -> ElevenLabs
-> device, exactly like Jarvis. (Edge TTS was removed 2026-12-05:
strict Jarvis-voice-only rule — no foreign voice, ever.)

Returns WAV bytes on success (the playback path sniffs the format —
voice_chat._speak passes suffix=".wav" for this engine). Never
raises, never blocks past `timeout`.
"""

import os
import shutil
import subprocess
import tempfile
import threading

from jarvis_voices import AGENT_PROSODY


def _pyttsx3_speak(text, rate_wpm, timeout=30):
    """pyttsx3 -> WAV bytes. (None, reason) when unavailable."""
    try:
        import pyttsx3
    except Exception:
        return None, "device-tts: pyttsx3 not installed"
    result = {}

    def _target():
        try:
            engine = pyttsx3.init()
            try:
                engine.setProperty("rate", rate_wpm)
                fd, path = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                result["path"] = path
                engine.save_to_file(text, path)
                engine.runAndWait()
            finally:
                try:
                    engine.stop()
                except Exception:
                    pass
        except Exception as exc:  # noqa: BLE001 — surfaced as reason
            result["err"] = exc

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join(timeout if timeout and timeout > 0 else 30)
    if thread.is_alive():
        return None, "device-tts: pyttsx3 timeout"
    if "err" in result:
        exc = result["err"]
        return None, "device-tts: pyttsx3 %s" % type(exc).__name__
    path = result.get("path")
    if not path or not os.path.exists(path) \
            or os.path.getsize(path) == 0:
        return None, "device-tts: pyttsx3 no audio"
    with open(path, "rb") as handle:
        data = handle.read()
    try:
        os.unlink(path)
    except OSError:
        pass
    return data, "device-tts:pyttsx3"


def _espeak_speak(text, timeout=30):
    """espeak/espeak-ng CLI -> WAV bytes. (None, reason) when absent."""
    exe = shutil.which("espeak-ng") or shutil.which("espeak")
    if not exe:
        return None, "device-tts: no espeak"
    for voice in ("bn", None):
        fd, path = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        cmd = [exe, "-w", path]
        if voice:
            cmd += ["-v", voice]
        cmd += [text]
        try:
            proc = subprocess.run(cmd, timeout=timeout,
                                  capture_output=True)
        except (subprocess.SubprocessError, OSError) as exc:
            try:
                os.unlink(path)
            except OSError:
                pass
            return None, "device-tts: espeak %s" % type(exc).__name__
        ok = proc.returncode == 0 and os.path.exists(path) \
            and os.path.getsize(path) > 0
        if ok:
            with open(path, "rb") as handle:
                data = handle.read()
            try:
                os.unlink(path)
            except OSError:
                pass
            return data, "device-tts:espeak"
        try:
            os.unlink(path)
        except OSError:
            pass
    return None, "device-tts: espeak failed"


def device_tts_speak(text, agent_key=None, timeout=30):
    """Last-resort local TTS. Returns (wav_bytes, engine) or
    (None, reason). Never raises."""
    if not text or not text.strip():
        return None, "device-tts: empty text"
    _, prosody_rate = AGENT_PROSODY.get(agent_key or "", (1.0, 1.0))
    audio, reason = _pyttsx3_speak(
        text, rate_wpm=int(200 * prosody_rate), timeout=timeout)
    if audio:
        return audio, reason
    pyttsx3_reason = reason
    audio, reason = _espeak_speak(text, timeout=timeout)
    if audio:
        return audio, reason
    if "not installed" in pyttsx3_reason and "no espeak" in reason:
        return None, "device-tts: no local engine on this host"
    return None, "%s; %s" % (pyttsx3_reason, reason)
