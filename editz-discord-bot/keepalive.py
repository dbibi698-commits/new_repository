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
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_started = False
# NOTE: set_status() only accepts keys already present here — new /health
# fields must be added to this dict first (voice capability flags are
# published by voice_chat via set_status).
_status = {"voice_connected": False, "voice_channel": None, "mode": "limited",
           "opus_loaded": False, "ffmpeg": None, "voice_recv": False,
           "voice_selftest": "not_run", "agent_keys_set": 0}
_status_lock = threading.Lock()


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
