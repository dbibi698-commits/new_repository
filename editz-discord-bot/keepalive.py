# -*- coding: utf-8 -*-
"""
Tiny keep-alive web server (stdlib only, no Flask needed).

Render free web services need an HTTP port, and they sleep after ~15 min
with no traffic. This serves:
  GET /       -> 200 "Editz Agents bot is running"
  GET /health -> 200 JSON {"status": "ok", "bot": ..., "voice_connected": ...,
                          "voice_channel": ..., "mode": "full"|"limited",
                          "opus_loaded": ..., "ffmpeg": ..., "voice_recv": ...,
                          "voice_selftest": "ok"|"fail"|"not_run"}

Point a free UptimeRobot monitor at this URL every 5 minutes to keep the
bot awake on the free tier. Runs in a background thread next to the bot.
The bot updates the status via set_status() (thread-safe).
"""

import json
import os
import secrets
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_started = False
# NOTE: set_status() only accepts keys already present here — new /health
# fields must be added to this dict first (voice capability flags are
# published by voice_chat via set_status).
_status = {"voice_connected": False, "voice_channel": None, "mode": "limited",
           "opus_loaded": False, "ffmpeg": None, "voice_recv": False,
           "voice_selftest": "not_run", "agent_keys_set": 0,
           # Live voice counters (published by voice_chat via set_status).
           # These prove the LIVE audio path by curl — the static flags
           # above only prove the host has opus/ffmpeg, not that the bot
           # hears or speaks on a real turn.
           "listening": False,
           "voice_state_events_seen": 0, "joins_greeted": 0,
           "joins_greeted_text": 0, "audio_frames_received": 0,
           "turns_finalized": 0, "turns_unintelligible": 0,
           "understand_ok": 0, "understand_failed": 0,
           "tts_ok": 0, "tts_failed": 0, "replies_spoken": 0,
           "acks_spoken": 0, "human_frames_received": 0,
           "bot_frames_received": 0, "last_turn": {},
           "tts_engine": "",
           # ROUND 6 — per-model TTS 429/cooldown truth (gemini.py):
           # which limit is hit (rate-limit vs daily-quota), how long
           # each model stays cool, and the last reconnect reason.
           "tts_last_429": {}, "tts_cooldowns": {},
           "tts_quota_state": "ok", "last_reconnect_reason": "",
           "ack_clips_cached": 0,
           "receive_silent_speaking": 0,
           "last_voice_error": "", "last_voice_error_at": "",
           # Receive-path proof (full-reconnect fix): raw UDP at the
           # socket, speaking events from the voice gateway, sink and
           # reconnect counts, and per-client connection truth.
           "udp_packets_seen": 0, "udp_last_seen_at": 0.0,
           "speaking_events_seen": 0,
           "sink_attaches": 0, "sink_reattaches": 0,
           "full_reconnects": 0, "join_failures": 0, "reader_error": "",
           "last_frame_at": 0.0,
           # DAVE-aware decrypt (voice_chat DaveAwareDecryptor).
           "dave_decrypt_ok": 0, "dave_decrypt_fail": 0,
           "dave_unknown_ssrc": 0, "dave_classic_ok": 0,
           "dave_rtcp_fail": 0,
           "conn_state": None, "socket_reader_alive": None,
           "voice_ws_latency": None, "dave_protocol_version": 0,
           "voice_mode": None, "reader_active": None,
           "dave_decryptor": None,
           # DAVE session truth (voice_chat _conn_snapshot).
           "dave_session_ready": None, "dave_session_status": None,
           "dave_epoch": None, "dave_pending_transitions": [],
           "dave_group_members": [], "dave_last_error": "",
           "dave_ratchet_refreshes": 0, "dave_unencrypted_ok": 0,
           "dave_missing_decryptors": [], "dave_ssrc_to_id": {},
           # DAVE decrypt-fail breakdown (voice_chat DaveAwareDecryptor).
           "dave_fail_not_ready": 0, "dave_fail_unknown_ssrc": 0,
           "dave_fail_decrypt": 0,
           # Turn-discard diagnostics (voice_chat ListenSink).
           "turns_discarded_short": 0, "turns_discarded_silence": 0,
           "last_discard_peak": 0, "last_discard_seconds": 0.0,
           # Round 5 — junk + duplicate turns (voice_chat): counted,
           # never spoken. set_status() only accepts keys listed here,
           # so these must be present or /health never shows them.
           "turns_discarded_junk": 0, "turns_duplicate_dropped": 0,
           # DAVE handshake patch counts (voice_chat _HANDSHAKE_STATS).
           "dave_prepare_calls": 0, "dave_prepare_ok": 0,
           "dave_execute_calls": 0, "dave_execute_ok": 0,
           # Voice-WS observer (voice_chat _install_dave_ws_observer).
           "dave_ws_ready": 0, "dave_ws_session_desc": 0,
           "dave_ws_prepare_transition": 0, "dave_ws_execute_transition": 0,
           "dave_ws_prepare_epoch": 0, "dave_ws_mls_proposals": 0,
           "dave_ws_mls_proposals_error": 0, "dave_ws_mls_commit": 0,
           "dave_ws_mls_commit_error": 0, "dave_ws_mls_welcome": 0,
           "dave_ws_mls_welcome_error": 0, "dave_ws_mls_external_sender": 0,
           "dave_ws_last_error": "",
           # Stuck-session re-init (voice_chat _reconcile_dave_session).
           "dave_reinit_calls": 0, "dave_reinit_ok": 0,
           # SSRC repair (voice_chat _repair_ssrc / _heuristic_ssrc_repair).
           "ssrc_repaired": 0, "ssrc_repaired_heuristic": 0,
           "ssrc_repair_failed": 0, "sink_reattach_failed": 0,
           "no_decryptor_human": 0,
           # Per-user frames + unknown SSRCs + per-voice-client truth.
           "frames_by_user": {}, "dave_unknown_ssrcs": {},
           "voice_clients": [],
           # Per-agent bots (voice_hub aggregate_agent_status): one
           # entry per agent key with token/voice/counter truth.
           "agents": {},
           # Latest permanent invite URL (set by !invite, owner only).
           "server_invite": ""}
_status_lock = threading.Lock()

# Public files for Instagram uploads: Instagram's API only accepts a
# PUBLIC video URL, so the bot serves an attached video from its own
# URL (/uploads/<random-token>.mp4). Token names are unguessable and
# each file expires after its TTL (default 1 hour) and is deleted.
# {name: (path, expires_at)}
_public_files = {}
_public_lock = threading.Lock()


def register_public_file(data, suffix=".mp4", ttl_seconds=3600):
    """Save `data` as a publicly-servable temp file.

    Returns the URL path (e.g. "/uploads/AbC123.mp4") — the caller
    prefixes it with the bot's public base URL (RENDER_EXTERNAL_URL).
    Never raises.
    """
    try:
        name = secrets.token_urlsafe(16) + (suffix or ".mp4")
        path = os.path.join(tempfile.gettempdir(), "editz_upload_" + name)
        with open(path, "wb") as f:
            f.write(data)
        with _public_lock:
            _public_files[name] = (path, time.time() + ttl_seconds)
        return "/uploads/" + name
    except OSError:
        return ""


def _serve_public_file(name):
    """Return (path, content_type) for a live public file, else None."""
    with _public_lock:
        entry = _public_files.get(name)
        if entry is None:
            return None
        path, expires = entry
        if time.time() > expires:
            del _public_files[name]
            try:
                os.unlink(path)
            except OSError:
                pass
            return None
        return path


def _cleanup_public_files():
    """Delete expired public files (lazy, runs on each /uploads hit)."""
    now = time.time()
    with _public_lock:
        for name, (path, expires) in list(_public_files.items()):
            if now > expires:
                del _public_files[name]
                try:
                    os.unlink(path)
                except OSError:
                    pass


def set_status(**kwargs):
    """Update /health fields from the bot (voice state, intents mode)."""
    with _status_lock:
        _status.update({k: v for k, v in kwargs.items() if k in _status})


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            with _status_lock:
                body = json.dumps({"status": "ok", "bot": "editz-agents",
                                   **_status}).encode()
            self._send(200, "application/json", body)
        elif self.path.startswith("/uploads/"):
            # Public video files for Instagram uploads (see above).
            # Token names are random; unknown/expired names get a 404.
            _cleanup_public_files()
            name = self.path[len("/uploads/"):].split("?", 1)[0].split("/")[0]
            found = _serve_public_file(name)
            if found is None:
                self._send(404, "text/plain", b"not found")
                return
            try:
                with open(found, "rb") as f:
                    data = f.read()
            except OSError:
                self._send(404, "text/plain", b"not found")
                return
            self._send(200, "video/mp4", data)
        else:
            body = b"Editz Agents bot is running - 6 agents online"
            self._send(200, "text/plain", body)

    def _send(self, code, content_type, body):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep Render logs clean
        pass


def start_keepalive():
    """Start the HTTP server in a daemon thread. Safe to call twice."""
    global _started
    if _started:
        return
    _started = True
    port = int(os.environ.get("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"[keepalive] HTTP server on port {port} (GET /health)")
