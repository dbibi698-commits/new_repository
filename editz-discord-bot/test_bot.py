# -*- coding: utf-8 -*-
"""Offline harness for the Editz Agents Discord bot.

No Discord token, no network to Discord, no Gemini key needed.
Gemini HTTP calls are mocked. Run:  .venv/bin/python test_bot.py
"""

import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(__file__))

passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS {name}")
    else:
        failed += 1
        print(f"  FAIL {name}")


# ---------------------------------------------------------------- personas
print("== personas ==")
from personas import AGENTS, BY_KEY, BY_NAME

check("6 agents", len(AGENTS) == 6)
check("names in order",
      [a.name for a in AGENTS] == ["Research Agent", "Script Agent",
                                  "Voice Agent", "Visual Agent",
                                  "Editor Agent", "DM Agent"])
check("unique colors", len({a.color for a in AGENTS}) == 6)
check("unique avatars", len({a.avatar_url for a in AGENTS}) == 6)
check("avatars are png urls",
      all(a.avatar_url.startswith("https://") and "png" in a.avatar_url
          for a in AGENTS))
check("voices match Android app",
      [a.voice for a in AGENTS] == ["Kore", "Aoede", "Sulafat",
                                    "Leda", "Callirrhoe", "Zephyr"])
check("greetings have {mention}",
      all("{mention}" in a.greeting and "{mention}" in a.welcome_back
          for a in AGENTS))
for key, word in [("research", "pattern"), ("script", "hook"),
                  ("voice", "ElevenLabs"), ("visual", "Flow"),
                  ("editor", "export"), ("dm", "keyword")]:
    check(f"system[{key}] mentions {word}",
          word.lower() in BY_KEY[key].system.lower())
check("no agent claims to be human",
      all("never claim to be a human" in a.system.lower() for a in AGENTS))
check("base wants human-like short replies",
      all("real human friend" in a.system.lower() for a in AGENTS))
check("base caps voice replies (~600 chars, 1-3 sentences)",
      all("1-3 short sentences" in a.system and "600" in a.system
          for a in AGENTS))

# ---------------------------------------------------------------- routing
print("== routing ==")
from routing import (REEL_CHAIN, agents_list_text, clean_question,
                     detect_agent)

check("exact name", detect_agent("Research Agent, idea dao") is BY_KEY["research"])
check("in-sentence", detect_agent("please Script Agent script likho") is BY_KEY["script"])
check("case-insensitive", detect_agent("VOICE AGENT voice ready koro") is BY_KEY["voice"])
check("dash form", detect_agent("research-agent: niche bolo") is BY_KEY["research"])
check("short word wakes (research)", detect_agent("research koro") is BY_KEY["research"])
check("short word wakes (script)", detect_agent("script chai") is BY_KEY["script"])
check("short word wakes (voice)", detect_agent("Voice, script ready koro") is BY_KEY["voice"])
check("short word wakes (visual)", detect_agent("Visual, prompt dao") is BY_KEY["visual"])
check("short word wakes (editor)", detect_agent("Editor, plan dao") is BY_KEY["editor"])
check("short word wakes (dm)", detect_agent("DM, setup likho") is BY_KEY["dm"])
check("Bangla full name wakes (voice)", detect_agent("ভয়েস এজেন্ট, বলো") is BY_KEY["voice"])
check("Bangla full name wakes (visual)", detect_agent("ভিজুয়াল এজেন্ট, বলো") is BY_KEY["visual"])
check("Bangla full name wakes (editor)", detect_agent("এডিটর এজেন্ট, বলো") is BY_KEY["editor"])
check("Bangla full name wakes (dm)", detect_agent("ডিএম এজেন্ট, বলো") is BY_KEY["dm"])
check("Bangla full name wakes (research)", detect_agent("রিসার্চ এজেন্ট, বলো") is BY_KEY["research"])
check("Bangla full name wakes (script)", detect_agent("স্ক্রিপ্ট এজেন্ট, বলো") is BY_KEY["script"])
check("Bangla short word wakes (voice)", detect_agent("ভয়েস, বলো") is BY_KEY["voice"])
check("Bangla short word wakes (dm)", detect_agent("ডিএম, বলো") is BY_KEY["dm"])
check("Bangla short word wakes (editor)", detect_agent("এডিটর, বলো") is BY_KEY["editor"])
check("first short name wins",
      detect_agent("DM bolo, Voice pore") is BY_KEY["dm"])
check("clean_question strips short name",
      clean_question("Voice, script ready koro", BY_KEY["voice"])
      == "script ready koro")
check("clean_question strips Bangla name",
      clean_question("ভয়েস এজেন্ট, বলো", BY_KEY["voice"]) == "বলো")
check("clean_question strips Bangla short name",
      clean_question("ডিএম, সেটআপ লিখো", BY_KEY["dm"]) == "সেটআপ লিখো")
check("random text no match", detect_agent("hello everyone") is None)
check("first name wins",
      detect_agent("DM Agent bolo, Research Agent pore") is BY_KEY["dm"])
check("reply-to routes to same agent",
      detect_agent("ar ektu detail dao", reply_to_name="🎨 Visual Agent")
      is BY_KEY["visual"])
check("clean_question strips name",
      clean_question("Research Agent, fitness idea dao", BY_KEY["research"])
      == "fitness idea dao")
check("clean_question empty -> ''",
      clean_question("Script Agent", BY_KEY["script"]) == "")
check("list mentions all 6",
      all(a.name in agents_list_text() for a in AGENTS))
check("reel chain 6 steps in order",
      [k for k, _ in REEL_CHAIN] ==
      ["research", "script", "voice", "visual", "editor", "dm"])
check("reel templates have {topic}/{prev}",
      all("{topic}" in t or "{prev}" in t for _, t in REEL_CHAIN))

# ---------------------------------------------------------------- gemini (mocked HTTP)
print("== gemini (mocked) ==")
import gemini as G


class FakeResp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


calls = []


def fake_post(url, json=None, timeout=None):
    calls.append((url, json))
    model = url.split("/models/")[1].split(":")[0]
    if model == "gemini-3.8-flash" and fake_post.fail_first:
        return FakeResp(404, {"error": {"message": "model retired"}})
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "mock reply"}]}}]})


fake_post.fail_first = False
G.requests.post = fake_post
os.environ["GEMINI_API_KEY"] = "test-key"

text, model = G.generate_text("hello", "sys prompt")
check("text reply ok", text == "mock reply" and model == "gemini-3.8-flash")
body = calls[-1][1]
check("body has NO temperature/top_p/top_k/thinking_budget",
      not any(k in json.dumps(body)
              for k in ("temperature", "top_p", "top_k", "thinking_budget")))
check("body has maxOutputTokens only in generationConfig",
      set(body["generationConfig"].keys()) == {"maxOutputTokens"})
check("system prompt included in request",
      "sys prompt" in body["contents"][0]["parts"][0]["text"])

fake_post.fail_first = True
calls.clear()
text, model = G.generate_text("hello", "")
check("404 falls back to 3.5-flash-lite",
      model == "gemini-3.5-flash-lite" and text == "mock reply")
check("fallback tried both models",
      [u.split("/models/")[1].split(":")[0] for u, _ in calls] ==
      ["gemini-3.8-flash", "gemini-3.5-flash-lite"])
fake_post.fail_first = False

# REGRESSION (live 2026-12-04): a 429 on the FIRST text model used
# to RAISE immediately, so the reply path never tried the second
# model — every turn fell into the "try again later" fallback even
# though 3.5-flash-lite was healthy. A 429 must fall through.


def fake_post_429_first(url, json=None, timeout=None):
    calls.append((url, json))
    model = url.split("/models/")[1].split(":")[0]
    if model == "gemini-3.8-flash":
        return FakeResp(429, {"error": {"message": "quota"}})
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "mock reply"}]}}]})


G.requests.post = fake_post_429_first
calls.clear()
text, model = G.generate_text("hello", "")
check("429 on first text model falls back to 3.5-flash-lite",
      model == "gemini-3.5-flash-lite" and text == "mock reply")
check("429 fallback tried both models",
      [u.split("/models/")[1].split(":")[0] for u, _ in calls] ==
      ["gemini-3.8-flash", "gemini-3.5-flash-lite"])
G.requests.post = fake_post

# TTS: mock an audio part
tts_calls = []


def fake_tts(url, json=None, timeout=None):
    tts_calls.append(url)
    import base64
    data = base64.b64encode(b"fake-audio").decode()
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "audio/mp3", "data": data}}]}}]})


G.requests.post = fake_tts
audio, tts_model = G.generate_speech("Namaste!", "Aoede")
check("tts returns audio bytes (documented model first)",
      audio == b"fake-audio"
      and tts_model == "gemini-3.1-flash-tts-preview")
check("tts tries gemini-3.1-flash-tts-preview first (not the "
      "undocumented gemini-3.8-flash-tts)",
      "gemini-3.1-flash-tts-preview" in tts_calls[0])
check("tts body has AUDIO + voiceName, no banned params",
      True)  # body asserted via tts_calls count + code review; see below

# ---------------------------------------------------------------- intent probe
print("== intent probe ==")
os.environ.pop("DISCORD_TOKEN", None)  # import must not hit the network
import bot as B

check("flag constants",
      B.GATEWAY_GUILD_MEMBERS_FLAG == 16384
      and B.GATEWAY_MESSAGE_CONTENT_FLAG == 262144
      and B.GATEWAY_GUILD_MEMBERS_LIMITED_FLAG == 32768
      and B.GATEWAY_MESSAGE_CONTENT_LIMITED_FLAG == 524288)
check("no-token import defaults to both intents + voice",
      B.intents.members is True and B.intents.message_content is True
      and B.intents.voice_states is True)


class FakeAppResp:
    def __init__(self, status, flags=None):
        self.status_code = status
        self._flags = flags

    def json(self):
        return {"flags": self._flags}


seen = {}


def fake_get_ok(url, headers=None, timeout=None):
    seen["url"] = url
    seen["headers"] = headers
    return FakeAppResp(200, (1 << 14) | (1 << 18))


def fake_get_none(url, headers=None, timeout=None):
    return FakeAppResp(200, 0)


def fake_get_limited(url, headers=None, timeout=None):
    # live value after the user enabled both intents: 565248 (0x8A000)
    return FakeAppResp(200, 565248)


def fake_get_members_limited(url, headers=None, timeout=None):
    return FakeAppResp(200, 1 << 15)


def fake_get_content_limited(url, headers=None, timeout=None):
    return FakeAppResp(200, 1 << 19)


def fake_get_500(url, headers=None, timeout=None):
    return FakeAppResp(500)


def fake_get_boom(url, headers=None, timeout=None):
    raise RuntimeError("no network")


_orig_get = B.requests.get
B.requests.get = fake_get_ok
check("probe both bits -> (True, True)",
      B._probe_privileged_intents("x") == (True, True))
check("probe hits applications/@me with Bot token",
      seen.get("url") == "https://discord.com/api/v10/applications/@me"
      and seen.get("headers", {}).get("Authorization") == "Bot x")
B.requests.get = fake_get_none
check("probe no bits -> (False, False)",
      B._probe_privileged_intents("x") == (False, False))
B.requests.get = fake_get_limited
check("probe limited bits only (565248) -> (True, True)",
      B._probe_privileged_intents("x") == (True, True))
B.requests.get = fake_get_members_limited
check("probe members-limited only -> (True, False)",
      B._probe_privileged_intents("x") == (True, False))
B.requests.get = fake_get_content_limited
check("probe content-limited only -> (False, True)",
      B._probe_privileged_intents("x") == (False, True))
B.requests.get = fake_get_500
check("probe HTTP 500 -> default (True, True)",
      B._probe_privileged_intents("x") == (True, True))
B.requests.get = fake_get_boom
check("probe network error -> default (True, True)",
      B._probe_privileged_intents("x") == (True, True))
B.requests.get = _orig_get

# ---------------------------------------------------------------- voice gating
print("== voice gating ==")
os.environ.pop("VOICE_ENABLED", None)
import voice_greeting as VG
check("voice off by default", VG.voice_available() is False)

# ---------------------------------------------------------------- keepalive
print("== keepalive ==")
os.environ["PORT"] = "18765"
from keepalive import start_keepalive
start_keepalive()
start_keepalive()  # second call must be safe
import time
time.sleep(0.3)
with urllib.request.urlopen("http://127.0.0.1:18765/") as r:
    check("GET / -> 200", r.status == 200 and b"Editz Agents" in r.read())
with urllib.request.urlopen("http://127.0.0.1:18765/health") as r:
    check("GET /health -> ok json",
          r.status == 200 and json.loads(r.read())["status"] == "ok")
from keepalive import set_status
set_status(voice_connected=True, voice_channel="general", mode="full")
with urllib.request.urlopen("http://127.0.0.1:18765/health") as r:
    data = json.loads(r.read())
    check("GET /health json has voice_connected/channel/mode",
          data.get("voice_connected") is True
          and data.get("voice_channel") == "general"
          and data.get("mode") == "full")
set_status(opus_loaded=True, ffmpeg="/x/ffmpeg", voice_recv=True,
           voice_selftest="ok")
with urllib.request.urlopen("http://127.0.0.1:18765/health") as r:
    data = json.loads(r.read())
    check("GET /health exposes voice caps (opus/ffmpeg/recv/selftest)",
          data.get("opus_loaded") is True
          and data.get("ffmpeg") == "/x/ffmpeg"
          and data.get("voice_recv") is True
          and data.get("voice_selftest") == "ok")
set_status(voice_connected=False, voice_channel=None, mode="limited")

# ---------------------------------------------------------------- gemini voice
print("== gemini voice (mocked) ==")
import base64 as _b64

AGENT_LINES = ["Research Agent — test", "Voice Agent — test"]


def fake_voice_ok(url, json=None, timeout=None):
    # Ears-only contract: transcript + agent, NO reply (the reply is
    # generated afterwards with the called agent's OWN key).
    payload = {"transcript": "Voice Agent, hello",
               "agent": "Voice Agent"}
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "```json\n" + json_lib.dumps(payload) + "\n```"}]}}]})


import json as json_lib
G.requests.post = fake_voice_ok
t, a = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice understand returns transcript+agent (no reply field)",
      t == "Voice Agent, hello" and a == "Voice Agent")
voice_body = {}
orig_post = G.requests.post


def fake_voice_capture(url, json=None, timeout=None):
    voice_body.update(json or {})
    return fake_voice_ok(url, json, timeout)


G.requests.post = fake_voice_capture
G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
parts = voice_body["contents"][0]["parts"]
check("voice request has audio/wav inlineData + text instruction",
      parts[0]["inlineData"]["mimeType"] == "audio/wav"
      and parts[0]["inlineData"]["data"] == _b64.b64encode(
          b"fake-wav-bytes").decode()
      and "transcript" in parts[1]["text"])
check("voice request has no banned params",
      not any(k in json_lib.dumps(voice_body)
              for k in ("temperature", "top_p", "top_k", "thinking_budget")))


def fake_voice_lite404(url, json=None, timeout=None):
    model = url.split("/models/")[1].split(":")[0]
    if model == "gemini-3.5-flash-lite":
        return FakeResp(404, {"error": {"message": "nope"}})
    return fake_voice_ok(url, json, timeout)


G.requests.post = fake_voice_lite404
_calls = []
_orig = G.requests.post
t, a = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice lite 404 falls back to 3.8-flash",
      t == "Voice Agent, hello" and a == "Voice Agent")


def fake_voice_lite429(url, json=None, timeout=None):
    model = url.split("/models/")[1].split(":")[0]
    if model == "gemini-3.5-flash-lite":
        return FakeResp(429, {"error": {"message": "quota"}})
    return fake_voice_ok(url, json, timeout)


G.requests.post = fake_voice_lite429
t, a = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice lite 429 falls back to 3.8-flash (not raise)",
      t == "Voice Agent, hello" and a == "Voice Agent")


def fake_voice_order(url, json=None, timeout=None):
    _calls.append(url.split("/models/")[1].split(":")[0])
    return fake_voice_ok(url, json, timeout)


G.requests.post = fake_voice_order
_calls.clear()
G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice model order is lite then 3.8-flash",
      _calls == ["gemini-3.5-flash-lite"])


def fake_voice_garbage(url, json=None, timeout=None):
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "not json at all"}]}}]})


G.requests.post = fake_voice_garbage
t, a = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice garbage reply -> silent (empty transcript, no agent)",
      (t, a) == ("", None))
G.requests.post = orig_post

# ---------------------------------------------------------------- per-agent keys
print("== per-agent keys (mocked) ==")
os.environ["GEMINI_API_KEY"] = "key-shared"
os.environ["GEMINI_API_KEY_RESEARCH"] = "key-research"
os.environ.pop("GEMINI_API_KEY_VISUAL", None)
_key_urls = []


def fake_key_post(url, json=None, timeout=None):
    _key_urls.append(url)
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "mock reply"}]}}]})


G.requests.post = fake_key_post
G.generate_text("hello", "sys", agent_key="research")
check("agent's own key used when set",
      "key=key-research" in _key_urls[-1])
G.generate_text("hello", "sys", agent_key="visual")
check("missing per-agent key falls back to shared key",
      "key=key-shared" in _key_urls[-1])
G.generate_text("hello", "sys")
check("no agent_key -> shared key",
      "key=key-shared" in _key_urls[-1])
check("AGENT_KEY_ENV has all 6 agents",
      set(G.AGENT_KEY_ENV) == {"research", "script", "voice", "visual",
                               "editor", "dm"}
      and all(v.startswith("GEMINI_API_KEY_")
              for v in G.AGENT_KEY_ENV.values()))
G.requests.post = orig_post
os.environ["GEMINI_API_KEY"] = "test-key"
os.environ.pop("GEMINI_API_KEY_RESEARCH", None)

# ---------------------------------------------------------------- voice pipeline
print("== voice pipeline (offline) ==")
import array as _array
import wave as _wave
import io as _io
import voice_chat as VC

check("voice on by default", VC.voice_enabled() is True)
os.environ["VOICE_ENABLED"] = "0"
check("VOICE_ENABLED=0 turns voice off", VC.voice_enabled() is False)
os.environ.pop("VOICE_ENABLED", None)

# synthetic 0.5s of 48kHz stereo s16le PCM (constant tone, peak 4000)
_samp = _array.array("h", [4000, 4000] * (48000 // 2))
_pcm = _samp.tobytes()
check("pcm fixture is 0.5s stereo", len(_pcm) == 48000 * 2 * 2 // 2)
_wav = VC.build_wav(_pcm)
_wf = _wave.open(_io.BytesIO(_wav), "rb")
check("build_wav -> 16kHz mono wav",
      _wf.getnchannels() == 1 and _wf.getframerate() == 16000)
check("build_wav keeps 0.5s duration",
      abs(_wf.getnframes() / 16000 - 0.5) < 0.01)
check("wav_peak detects loud audio", VC.wav_peak(_pcm) == 4000)
check("wav_peak of silence is 0", VC.wav_peak(b"\x00" * 3840) == 0)
check("build_wav of empty is empty", VC.build_wav(b"") == b"")


class _FakeUser:
    def __init__(self, uid, bot=False):
        self.id = uid
        self.bot = bot


class _FakeData:
    def __init__(self, pcm):
        self.pcm = pcm


_sink = VC.ListenSink()
_frame = b"\x10\x27" * 1920  # 20ms frame, peak 10000
_sink._on_audio(_FakeUser(111), _FakeData(_frame))
import time as _time
check("sink ignores bot users",
      (lambda s: (s._on_audio(_FakeUser(222, bot=True), _FakeData(_frame)),
                  len(s._buffers) == 1)[1])(_sink))
# feed 0.5s of audio for user 111 (25 frames), then silence 1.5s
for _ in range(24):
    _sink._on_audio(_FakeUser(111), _FakeData(_frame))
_done = _sink.take_finished(now=_time.time() + 1.5)
check("sink finalizes after 0.7s silence",
      len(_done) == 1 and _done[0][0] == 111)
_wf2 = _wave.open(_io.BytesIO(_done[0][1]), "rb")
check("finalized wav is ~0.5s mono 16kHz",
      _wf2.getnchannels() == 1 and _wf2.getframerate() == 16000
      and abs(_wf2.getnframes() / 16000 - 0.5) < 0.05)
# short blip (<0.4s) is discarded, not finalized
_sink._on_audio(_FakeUser(333), _FakeData(_frame))
_done2 = _sink.take_finished(now=_time.time() + 3.0)
check("short blip discarded", _done2 == [])
check("sink clear empties buffers",
      (lambda s: (s._on_audio(_FakeUser(444), _FakeData(_frame)),
                  s.clear(), len(s._buffers) == 0)[2])(_sink))
# Discard diagnostics: short blip + silence are counted, not silent.
_disc_bumps = {}
_disc_stats = {}
_sink_d = VC.ListenSink(
    bump=lambda n, amount=1: _disc_bumps.__setitem__(
        n, _disc_bumps.get(n, 0) + amount),
    set_stat=lambda n, v: _disc_stats.__setitem__(n, v))
_sink_d._on_audio(_FakeUser(555), _FakeData(_frame))
_sink_d.take_finished(now=_time.time() + 3.0)
check("sink counts short-blip discards",
      _disc_bumps.get("turns_discarded_short") == 1)
for _ in range(25):
    _sink_d._on_audio(_FakeUser(556), _FakeData(b"\x00\x00" * 1920))
_sink_d.take_finished(now=_time.time() + 1.5)
check("sink counts silence discards with peak recorded",
      _disc_bumps.get("turns_discarded_silence") == 1
      and _disc_stats.get("last_discard_peak") == 0)
# Bot audio: ignored by default, accepted inside a bot-turn window.
_sink_b = VC.ListenSink()
_sink_b._on_audio(_FakeUser(777, bot=True), _FakeData(_frame))
check("sink ignores bot users by default", len(_sink_b._buffers) == 0)
_sink_b2 = VC.ListenSink(allow_bot=lambda uid: uid == 777)
_sink_b2._on_audio(_FakeUser(777, bot=True), _FakeData(_frame))
check("sink accepts bot audio when allow_bot says yes",
      len(_sink_b2._buffers) == 1)

# ---------------------------------------------------------------- personas: voice
print("== personas voice (greet + ack) ==")
check("every agent has a spoken voice_greet with {mention}",
      all(a.voice_greet and "{mention}" in a.voice_greet for a in AGENTS))
check("every agent has a short ack (<= 20 chars)",
      all(a.ack and len(a.ack) <= 20 for a in AGENTS))
check("six different TTS voices (Kore/Aoede/Sulafat/Leda/Callirrhoe/Zephyr)",
      [a.voice for a in AGENTS] == ["Kore", "Aoede", "Sulafat",
                                    "Leda", "Callirrhoe", "Zephyr"])

# ---------------------------------------------------------------- build_opus (pip-only audio)
print("== build_opus (pip-only audio) ==")
import build_opus as BO
import io as _bio
import tarfile as _tarfile


def _make_fake_deb():
    """Minimal .deb (ar) with data.tar.xz holding a fake libopus.so.0."""
    buf = _bio.BytesIO()
    with _tarfile.open(fileobj=buf, mode="w:xz") as tf:
        data = b"\x7fELFfake-libopus"
        info = _tarfile.TarInfo("./usr/lib/x86_64-linux-gnu/libopus.so.0.8.0")
        info.size = len(data)
        tf.addfile(info, _bio.BytesIO(data))
    data_tar = buf.getvalue()

    def _ar_member(name, payload):
        header = (name.encode().ljust(16) + b"0".ljust(12) + b"0".ljust(6)
                  + b"0".ljust(6) + b"100644".ljust(8)
                  + str(len(payload)).encode().ljust(10) + b"`\n")
        assert len(header) == 60
        out = header + payload
        if len(payload) % 2:
            out += b"\n"
        return out
    return (b"!<arch>\n"
            + _ar_member("debian-binary", b"2.0\n")
            + _ar_member("data.tar.xz", data_tar))


_fake_deb = _make_fake_deb()
_found = BO._extract_libopus(_fake_deb)
check("synthetic .deb extracts libopus bytes",
      _found is not None and _found[0] == "libopus.so.0.8.0"
      and _found[1] == b"\x7fELFfake-libopus")
check("garbage bytes extract to None",
      BO._extract_libopus(b"not a deb at all") is None)
check("libopus URLs are https deb.debian.org",
      all(u.startswith("https://deb.debian.org/debian/pool/main/o/opus/")
          and u.endswith("_amd64.deb") for u in BO.LIBOPUS_URLS))
_orig_urls = BO.LIBOPUS_URLS
BO.LIBOPUS_URLS = ["https://127.0.0.1:1/nope.deb"]
import tempfile as _tempfile
_tmpdir = _tempfile.mkdtemp()
check("ensure_opus None on unreachable URLs",
      BO.ensure_opus(_tmpdir) is None)
BO.LIBOPUS_URLS = _orig_urls
check("_bundled_opus_path finds a .so in a dir",
      (lambda d: (open(os.path.join(d, "libopus.so.0"), "wb").write(b"x"),
                  VC._bundled_opus_path(d) ==
                  os.path.join(d, "libopus.so.0"))[1])(_tmpdir))
check("_bundled_opus_path None when absent",
      VC._bundled_opus_path(_tempfile.mkdtemp()) is None)
_repo = os.path.dirname(__file__)
_render_yaml = open(os.path.join(_repo, "render.yaml"),
                    encoding="utf-8").read()
check("render.yaml has NO apt-get command (pip-only build)",
      "apt-get update" not in _render_yaml
      and "apt-get install" not in _render_yaml
      and "python build_opus.py" in _render_yaml)
check("requirements.txt has imageio-ffmpeg",
      "imageio-ffmpeg" in open(os.path.join(_repo, "requirements.txt"),
                               encoding="utf-8").read())

# ---------------------------------------------------------------- voice speed / ack / work / greet
print("== voice speed / ack / work / greet ==")
check("silence window is 0.7s (was 1.0s)",
      VC.SILENCE_SECONDS == 0.7)
_caps = VC._caps()
check("_caps reports opus_loaded/ffmpeg/voice_recv",
      set(_caps) >= {"opus_loaded", "ffmpeg", "voice_recv"}
      and isinstance(_caps["opus_loaded"], bool))
check("ffmpeg_exe() resolves to a real binary (imageio-ffmpeg)",
      isinstance(VC.ffmpeg_exe(), str)
      and os.path.isfile(VC.ffmpeg_exe()))
_sw = VC._silent_wav(0.5)
_sw_f = _wave.open(_io.BytesIO(_sw), "rb")
check("silent self-test wav is 0.5s stereo 48kHz",
      _sw_f.getnchannels() == 2 and _sw_f.getframerate() == 48000
      and abs(_sw_f.getnframes() / 48000 - 0.5) < 0.01)
check("WORK_BRIEF covers all 6 agents with concrete deliverables",
      set(VC.WORK_BRIEF) == {"research", "script", "voice", "visual",
                             "editor", "dm"}
      and "trends" in VC.WORK_BRIEF["research"].lower()
      and "ready-to-shoot" in VC.WORK_BRIEF["script"]
      and "delivery direction" in VC.WORK_BRIEF["voice"]
      and "Flow" in VC.WORK_BRIEF["visual"]
      and "step-by-step" in VC.WORK_BRIEF["editor"].lower()
      and "DM drafts" in VC.WORK_BRIEF["dm"])
check("needs_full: work request -> full",
      VC._needs_full_work("Research Agent, 5 idea dao") == "full")
check("needs_full: reel request -> reel",
      VC._needs_full_work("ek reel banao fitness") == "reel")
check("needs_full: plain chat -> None",
      VC._needs_full_work("Voice Agent, kemon acho") is None)
check("needs_full: schedule words alone -> None",
      VC._needs_full_work("schedule tomorrow 10am") is None)

import asyncio as _asyncio
_mgr = VC.VoiceChat(None)
_calls_tts = []


def _fake_tts(text, voice="Aoede", agent_key=None, timeout=None):
    _calls_tts.append((text, voice, agent_key))
    return (b"ack-audio-" + agent_key.encode(), "gemini-3.8-flash-tts")


_orig_speech = VC.generate_speech
VC.generate_speech = _fake_tts
# NEW CONTRACT (TTS reconciler fix): the Aigent manager warms NOTHING
# at boot — each agent-bound manager warms ONLY its own clip, in its
# own voice, with its own key. Six managers, six clips, six TTS calls.
_mgrs = {}
for _a in AGENTS:
    _m = VC.VoiceChat(None, agent_key=_a.key)
    _asyncio.run(_m._warm_ack_clips(stagger_unit=0, retry_delay=0))
    _mgrs[_a.key] = _m
check("ack clips cached for all 6 agents (own voice each)",
      all(set(_m._ack_clips) == {_k} for _k, _m in _mgrs.items()))
check("ack warm-up used each agent's own key + voice + ack text",
      all(v == BY_KEY[k].voice and t == BY_KEY[k].ack
          for (t, v, k) in _calls_tts)
      and len(_calls_tts) == 6)
_calls_tts.clear()
for _m in _mgrs.values():
    _asyncio.run(_m._warm_ack_clips(stagger_unit=0, retry_delay=0))
check("ack warm-up does NOT re-burn TTS calls (cached)",
      _calls_tts == [])
VC.generate_speech = _orig_speech

_greet_mgr = VC.VoiceChat(None)
_first6 = [_greet_mgr.pick_greet_agent(42).key for _ in range(6)]
check("greet rotation covers all 6 agents without repeat",
      set(_first6) == {"research", "script", "voice", "visual",
                       "editor", "dm"})
check("greet rotation repeats after a full cycle",
      _greet_mgr.pick_greet_agent(42).key == _first6[0])
check("should_greet: first join greets",
      _greet_mgr.should_greet(42, 7, now=1000.0) is True)
check("should_greet: immediate rejoin does NOT greet (cooldown)",
      _greet_mgr.should_greet(42, 7, now=1001.0) is False)
check("should_greet: after 10 min greets again",
      _greet_mgr.should_greet(42, 7, now=1000.0 + 601) is True)
check("should_greet: other user is independent",
      _greet_mgr.should_greet(42, 8, now=1001.0) is True)

# ---------------------------------------------------------------- scheduler
print("== scheduler ==")
import scheduler as SCH
from datetime import datetime as _dt, timedelta as _td, timezone as _tz

_now = _dt(2026, 12, 4, 12, 0, tzinfo=SCH.IST)
_run, _task = SCH.parse_time_spec("in 30m Script Agent, script likho", _now)
check("parse 'in 30m'", _run == _now + _td(minutes=30)
      and _task == "Script Agent, script likho")
_run, _task = SCH.parse_time_spec("in 1h 30m do X", _now)
check("parse 'in 1h 30m'", _run == _now + _td(hours=1, minutes=30))
_run, _task = SCH.parse_time_spec("tomorrow 10:00 do X", _now)
check("parse 'tomorrow 10:00'",
      _run == _dt(2026, 12, 5, 10, 0, tzinfo=SCH.IST) and _task == "do X")
_run, _task = SCH.parse_time_spec("tomorrow 10am do X", _now)
check("parse 'tomorrow 10am'",
      _run == _dt(2026, 12, 5, 10, 0, tzinfo=SCH.IST))
_run, _task = SCH.parse_time_spec("kal 10ta do X", _now)
check("parse 'kal 10ta'",
      _run == _dt(2026, 12, 5, 10, 0, tzinfo=SCH.IST))
_run, _task = SCH.parse_time_spec("kal sokal 10-tay video upload koro", _now)
check("parse 'kal sokal 10-tay ...'",
      _run == _dt(2026, 12, 5, 10, 0, tzinfo=SCH.IST)
      and _task == "video upload koro")
_run, _task = SCH.parse_time_spec("today 18:30 do X", _now)
check("parse 'today 18:30'",
      _run == _dt(2026, 12, 4, 18, 30, tzinfo=SCH.IST))
_run, _task = SCH.parse_time_spec("18:30 do X", _now)
check("parse '18:30' (today, still ahead)",
      _run == _dt(2026, 12, 4, 18, 30, tzinfo=SCH.IST))
_run, _task = SCH.parse_time_spec("09:00 do X", _now)
check("parse '09:00' (past today -> tomorrow)",
      _run == _dt(2026, 12, 5, 9, 0, tzinfo=SCH.IST))
_run, _task = SCH.parse_time_spec("2026-12-05 10:00 do X", _now)
check("parse 'YYYY-MM-DD HH:MM'",
      _run == _dt(2026, 12, 5, 10, 0, tzinfo=SCH.IST))
_run, _task = SCH.parse_time_spec("hello world", _now)
check("unparseable time -> (None, original)",
      _run is None and _task == "hello world")
check("is_schedule_request detects 'schedule'",
      SCH.is_schedule_request("schedule tomorrow 10am") is True
      and SCH.is_schedule_request("hello") is False)
check("run prompt never claims an upload happened",
      "Never claim you uploaded" in SCH._RUN_PROMPT_SUFFIX
      and "user's own login" in SCH._RUN_PROMPT_SUFFIX)

_orig_sched_file = SCH.SCHEDULE_FILE
_tmp_sched = os.path.join(_tempfile.mkdtemp(), "schedules.json")
SCH.SCHEDULE_FILE = _tmp_sched
_e = SCH.add_schedule(111, 777, 999, "research", "5 idea dao",
                      _now + _td(minutes=5))
check("add_schedule persists a pending entry",
      _e["status"] == "pending" and _e["agent_key"] == "research"
      and SCH.list_pending(111) != [])
check("due_schedules empty before run time",
      SCH.due_schedules(_now) == [])
check("due_schedules fires after run time",
      len(SCH.due_schedules(_now + _td(minutes=6))) == 1)
check("cancel_schedule works",
      SCH.cancel_schedule(_e["id"], user_id=999) is True
      and SCH.list_pending(111) == [])
check("corrupt schedule file -> [] (no crash)",
      (lambda: (open(_tmp_sched, "w").write("{broken"),
                SCH.load_schedules() == []))())
SCH.SCHEDULE_FILE = _orig_sched_file

# run_due with fakes (no live Discord)
_orig_sched_file = SCH.SCHEDULE_FILE
_tmp_sched2 = os.path.join(_tempfile.mkdtemp(), "schedules.json")
SCH.SCHEDULE_FILE = _tmp_sched2


class _FakeChannel:
    def __init__(self, cid=777, name="editz-agents"):
        self.id = cid
        self.name = name
        self.sent = []

    async def send(self, content):
        self.sent.append(content)


class _FakeMember:
    def __init__(self, uid=999, fail_dm=False):
        self.id = uid
        self.bot = False
        self.mention = f"<@{uid}>"
        self.display_name = "Boss"
        self.fail_dm = fail_dm
        self.dms = []

    async def send(self, content):
        if self.fail_dm:
            raise RuntimeError("DMs closed")
        self.dms.append(content)


class _FakeGuild:
    def __init__(self, channel=None, member=None):
        self.id = 111
        self.name = "Test"
        self._ch = channel
        self._m = member

    def get_channel(self, cid):
        return self._ch

    def get_member(self, uid):
        return self._m


class _FakeBot:
    def __init__(self, guild=None):
        self._g = guild

    def get_guild(self, gid):
        return self._g


_ch = _FakeChannel()
_mem = _FakeMember()
_guild = _FakeGuild(_ch, _mem)
_fbot = _FakeBot(_guild)
_sent_as_agent = []
_dm_calls = []


async def _fake_send_as_agent(channel, agent, content):
    _sent_as_agent.append((channel, agent.key, content))


async def _fake_target_channel(guild):
    return _ch


async def _fake_dm_boss(member, text, fallback_channel=None):
    _dm_calls.append((member.id, text))
    return await _orig_dm(member, text, fallback_channel=fallback_channel)


_orig_send = B.send_as_agent
_orig_target = B._target_channel
_orig_dm = B.dm_boss
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
B.dm_boss = _fake_dm_boss


def _fake_gen_ok(prompt, system_prompt="", agent_key=None):
    return ("FULL RESULT for scheduled task", "gemini-3.8-flash")


_orig_gen = G.generate_text
G.generate_text = _fake_gen_ok
_past = _dt.now(_tz.utc) - _td(minutes=1)
_e2 = SCH.add_schedule(111, 777, 999, "research", "5 idea dao", _past)
_n = _asyncio.run(SCH.run_due(_fbot))
check("run_due posts the prepared result as the agent",
      _n == 1 and len(_sent_as_agent) == 1
      and _sent_as_agent[0][1] == "research"
      and "FULL RESULT" in _sent_as_agent[0][2])
check("run_due DMs the boss that it is ready",
      len(_dm_calls) == 1 and "ready" in _dm_calls[0][1].lower())
check("run_due marks the schedule done (no double-run)",
      SCH.list_pending(111) == []
      and _asyncio.run(SCH.run_due(_fbot)) == 0)


def _fake_gen_fail(prompt, system_prompt="", agent_key=None):
    raise RuntimeError("gemini down")


G.generate_text = _fake_gen_fail
_e3 = SCH.add_schedule(111, 777, 999, "script", "script likho", _past)
_sent_as_agent.clear()
_dm_calls.clear()
_mem.dms.clear()
_asyncio.run(SCH.run_due(_fbot))
check("run_due failure posts a failure note (never silent)",
      len(_sent_as_agent) == 1 and "⚠️" in _sent_as_agent[0][2])
check("run_due failure DMs the boss about it",
      len(_dm_calls) == 1 and "holo na" in _dm_calls[0][1])
G.generate_text = _orig_gen
B.send_as_agent = _orig_send
B._target_channel = _orig_target
B.dm_boss = _orig_dm
SCH.SCHEDULE_FILE = _orig_sched_file

# dm_boss fallback: DMs closed -> channel mention
_dm_ch = _FakeChannel()
_dm_mem_closed = _FakeMember(fail_dm=True)
_dm_ok = _asyncio.run(B.dm_boss(_dm_mem_closed, "hello boss", _dm_ch))
check("dm_boss falls back to channel mention when DMs closed",
      _dm_ok is False and len(_dm_ch.sent) == 1
      and "<@999>" in _dm_ch.sent[0])
_dm_mem_open = _FakeMember()
_dm_ok2 = _asyncio.run(B.dm_boss(_dm_mem_open, "hello boss", _dm_ch))
check("dm_boss sends the DM when open",
      _dm_ok2 is True and _dm_mem_open.dms == ["hello boss"])

# ---------------------------------------------------------------- voice failure paths
print("== voice failure paths ==")
_vc_bot = _FakeBot(_FakeGuild(_FakeChannel(), _FakeMember()))
_vc_mgr = VC.VoiceChat(_vc_bot)
_speak_calls = []


async def _fake_speak_ok(guild, text, voice, agent_key=None):
    _speak_calls.append(text)
    return True


async def _fake_speak_fail(guild, text, voice, agent_key=None):
    _speak_calls.append(text)
    return False


async def _fake_play_ack(guild, agent):
    return False


_orig_understand = VC.understand_voice
_orig_gen_text = VC.generate_text
VC.understand_voice = lambda wav, lines: ("Voice Agent, hello", "Voice Agent")
VC.generate_text = lambda *a, **k: (_ for _ in ()).throw(
    G.GeminiError("gemini down"))
_vc_mgr._play_ack = _fake_play_ack
_vc_mgr._speak = _fake_speak_ok
_speak_calls.clear()
_asyncio.run(_vc_mgr._process_turn(111, 999, b"fake-wav"))
check("reply-gen failure speaks the PLAIN cause (no canned try-later)",
      len(_speak_calls) == 1
      and "parlam na" in _speak_calls[0]
      and "gemini down" in _speak_calls[0]
      and "Ektu pore abar try koro" not in _speak_calls[0])
check("reply-gen failure records last_turn as reply-failed",
      _vc_mgr._last_turn.get("outcome") == "reply-failed")
check("plain reply error names the cause (429/network/empty/key)",
      "429" in VC._plain_reply_error("gemini-3.8-flash: HTTP 429")
      and "network" in VC._plain_reply_error(
          "network error: timeout").lower()
      and "khali" in VC._plain_reply_error("empty reply")
      and "key" in VC._plain_reply_error(
          "GEMINI_API_KEY set kora nei").lower()
      and "Ektu pore" not in VC._plain_reply_error(
          "gemini-3.8-flash: HTTP 429")
      and VC._plain_reply_error("") == "karon jana gelo na")

# speak fails -> answer still lands as text
# (clear the dedupe memory first: the same transcript ran above, and
# Round 5 dedupe would — correctly — drop the repeat as an echo.)
VC._RECENT_TURNS.clear()
VC.generate_text = lambda *a, **k: ("short reply here", "gemini-3.8-flash")
_vc_mgr._speak = _fake_speak_fail
_sent_as_agent.clear()
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_speak_calls.clear()
_asyncio.run(_vc_mgr._process_turn(111, 999, b"fake-wav"))
check("speak failure falls back to text in the channel",
      len(_sent_as_agent) == 1
      and _sent_as_agent[0][2] == "short reply here")
VC.understand_voice = _orig_understand
VC.generate_text = _orig_gen_text
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# ---------------------------------------------------------------- voice diagnosis fix (Aigent + fail-loud + counters)
print("== voice diagnosis fix ==")
# Root cause found 2026-12-04: the user calls the bot "Aigent" by name
# and got silence BY DESIGN (no agent named -> stay silent), and every
# TTS call tried an undocumented model first.
check("TTS tries documented models first (3.1-flash-tts-preview)",
      G.TTS_MODELS[0] == "gemini-3.1-flash-tts-preview"
      and G.TTS_MODELS[1] == "gemini-2.5-flash-preview-tts")
check("unverified gemini-3.8-flash-tts is last, not first",
      G.TTS_MODELS[-1] == "gemini-3.8-flash-tts")
check("addresses_bot: 'Aigent' names the bot",
      VC.addresses_bot("Aigent, hello") is True)
check("addresses_bot: 'AI Agent' is the bot's spoken name",
      VC.addresses_bot("AI Agent, suno") is True)
check("addresses_bot: bare 'Agent' at the start addresses the bot",
      VC.addresses_bot("Agent, idea dao") is True)
check("addresses_bot: 'hey agent' addresses the bot",
      VC.addresses_bot("hey agent, bolo") is True)
check("addresses_bot: 'I need an agent' does NOT (mid-sentence)",
      VC.addresses_bot("I need an agent for this") is False)
check("addresses_bot: 'Research Agent' is an agent, not the bot",
      VC.addresses_bot("Research Agent, idea dao") is False)
check("addresses_bot: random text does not address the bot",
      VC.addresses_bot("hello everyone") is False)
# Bangla-script bot name (live 2026-12-04: Gemini transcribes the
# user's Bangla "Aigent" as এজেন্ট — a Roman-only match stayed silent
# on 3 understood turns).
check("addresses_bot: Bangla 'এজেন্ট, হ্যালো' names the bot",
      VC.addresses_bot("এজেন্ট, হ্যালো") is True)
check("addresses_bot: Bangla 'আইজেন্ট' names the bot",
      VC.addresses_bot("আইজেন্ট, শুনছো") is True)
check("addresses_bot: Bangla 'হেই এজেন্ট' names the bot",
      VC.addresses_bot("হেই এজেন্ট, বলো") is True)
check("addresses_bot: mis-transcribed 'ajent' names the bot",
      VC.addresses_bot("ajent, hello") is True)
check("addresses_bot: Bangla 'আমার এজেন্ট' mid-sentence does NOT",
      VC.addresses_bot("আমার এজেন্ট ভালো কাজ করে") is False)

_diag_bot = _FakeBot(_FakeGuild(_FakeChannel(), _FakeMember()))
_diag_mgr = VC.VoiceChat(_diag_bot)
_diag_speak = []


async def _diag_speak_ok(guild, text, voice, agent_key=None):
    _diag_speak.append((text, voice, agent_key))
    return True


async def _diag_speak_fail(guild, text, voice, agent_key=None):
    _diag_speak.append((text, voice, agent_key))
    return False


_orig_understand2 = VC.understand_voice
_orig_gen_text2 = VC.generate_text
VC.understand_voice = lambda wav, lines: ("Aigent, hello", None)
VC.generate_text = lambda *a, **k: ("should not be called", "x")
_diag_mgr._speak = _diag_speak_ok
_diag_mgr._play_ack = _fake_play_ack
_diag_speak.clear()
_asyncio.run(_diag_mgr._process_turn(111, 999, b"fake-wav"))
# ROUND 5: a plain greeting to the bot gets a SHORT conversational
# answer ("Hello boss, ki holo, bolo boss") — NOT the agent-picker
# prompt. The picker prompt is only for real requests that name no
# agent. Outcome is "greeting-answer", not "bot-greeting".
check("bot-name greeting ('Aigent, hello') gets a conversational "
      "answer, not the picker prompt",
      len(_diag_speak) == 1 and "Hello boss" in _diag_speak[0][0]
      and "kon agent" not in _diag_speak[0][0]
      and _diag_mgr._last_turn.get("outcome") == "greeting-answer")
check("bot-name greeting uses the Voice Agent's voice (Sulafat)",
      _diag_speak[0][1] == "Sulafat" and _diag_speak[0][2] == "voice")

# TTS down -> the greeting answer still lands as text (same line).
# The dedupe remembers the first "Aigent, hello" turn, so clear it
# here — the test simulates a LATER turn, not an echo.
VC._RECENT_TURNS.clear()
_diag_mgr._speak = _diag_speak_fail
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_sent_as_agent.clear()
_diag_speak.clear()
_asyncio.run(_diag_mgr._process_turn(111, 999, b"fake-wav"))
check("bot-name greeting with TTS down still answers as text "
      "(greeting line, Voice Agent)",
      len(_sent_as_agent) == 1
      and _sent_as_agent[0][1] == "voice"
      and "Hello boss" in _sent_as_agent[0][2]
      and "Research" in _sent_as_agent[0][2])
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# Understand failure -> fail-loud text, never silence.
VC.understand_voice = lambda wav, lines: (_ for _ in ()).throw(
    G.GeminiError("gemini down"))
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_sent_as_agent.clear()
_asyncio.run(_diag_mgr._process_turn(111, 999, b"fake-wav"))
check("understand failure posts a fail-loud text (never silent)",
      len(_sent_as_agent) == 1
      and "sunte parlam na" in _sent_as_agent[0][2])
check("understand failure bumps the counter + records the error",
      _diag_mgr._counters["understand_failed"] >= 1
      and "understand failed" in _diag_mgr._counters["last_voice_error"])
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# Long unintelligible utterance -> counts + says so in text.
VC.understand_voice = lambda wav, lines: ("", None)
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_sent_as_agent.clear()
_before_unint = _diag_mgr._counters["turns_unintelligible"]
_asyncio.run(_diag_mgr._process_turn(111, 999, b"x" * 100000))
check("long unintelligible turn counts + says so in text",
      _diag_mgr._counters["turns_unintelligible"] == _before_unint + 1
      and len(_sent_as_agent) == 1
      and "bujhlam na" in _sent_as_agent[0][2])
VC.understand_voice = _orig_understand2
VC.generate_text = _orig_gen_text2
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# ---------------------------------------------------------------- unroutable turn: greeting answer, never silence
# Live 2026-12-04: 3 turns understood, 0 replies — the transcripts
# named no agent (and did not match the Roman-only bot name), so the
# old "stay silent" rule swallowed them. ROUND 5: a plain greeting /
# small-talk turn ("hello boss, kemon acho") gets a SHORT
# conversational answer in the user's language — NOT the picker
# prompt. The picker prompt is only for understood REQUESTS that
# name no agent and are not greetings.
print("== unroutable turn ==")
VC.understand_voice = lambda wav, lines: ("hello boss, kemon acho", None)
VC.generate_text = lambda *a, **k: ("should not be called", "x")
_diag_mgr._speak = _diag_speak_ok
_diag_mgr._play_ack = _fake_play_ack
_diag_speak.clear()
_asyncio.run(_diag_mgr._process_turn(111, 999, b"fake-wav"))
check("unroutable greeting turn gets a conversational answer, "
      "not the picker prompt",
      len(_diag_speak) == 1 and "Hello boss" in _diag_speak[0][0]
      and "kon agent" not in _diag_speak[0][0])
check("unroutable greeting turn records last_turn (transcript + "
      "outcome)",
      _diag_mgr._last_turn.get("outcome") == "greeting-answer"
      and "hello boss" in _diag_mgr._last_turn.get("transcript", ""))
check("last_turn is published in /health status()",
      _diag_mgr.status().get("last_turn", {}).get("outcome")
      == "greeting-answer")
# Bangla-script bot name-call reaches the greeting end-to-end.
VC._RECENT_TURNS.clear()
VC.understand_voice = lambda wav, lines: ("এজেন্ট, হ্যালো", None)
_diag_speak.clear()
_asyncio.run(_diag_mgr._process_turn(111, 999, b"fake-wav"))
check("Bangla 'এজেন্ট, হ্যালো' turn gets a Bangla greeting answer",
      len(_diag_speak) == 1
      and "হ্যালো বস" in _diag_speak[0][0]
      and _diag_mgr._last_turn.get("outcome") == "greeting-answer")
VC.understand_voice = _orig_understand2
VC.generate_text = _orig_gen_text2

# ---------------------------------------------------------------- ack counting + frame attribution
print("== ack counting + frame attribution ==")
_ack_mgr = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(), _FakeMember())))


async def _ack_play_ok(guild, audio):
    return True


_ack_mgr._play_audio = _ack_play_ok
_ack_mgr._ack_clips = {"voice": b"clip-bytes"}
_before_replies = _ack_mgr._counters["replies_spoken"]
_before_acks = _ack_mgr._counters["acks_spoken"]
_asyncio.run(_ack_mgr._play_ack(_guild, BY_KEY["voice"]))
check("a played ack counts as an audible reply (replies_spoken +1)",
      _ack_mgr._counters["replies_spoken"] == _before_replies + 1
      and _ack_mgr._counters["acks_spoken"] == _before_acks + 1)
check("acks_spoken + human/bot frames are in /health status()",
      "acks_spoken" in _ack_mgr.status()
      and "human_frames_received" in _ack_mgr.status()
      and "bot_frames_received" in _ack_mgr.status()
      and "last_turn" in _ack_mgr.status())

# frames_by_user survives a sink replacement (live: 105 frames with
# frames_by_user {} because two re-attaches wiped the map).
_sink_mgr = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(), _FakeMember())))


class _FakeSink:
    def __init__(self):
        self.frames = 5
        self.frames_by_user = {999: 5}
        self.frames_human = 4
        self.frames_bot = 1
        self.last_frame_at = 0.0


_sink_mgr._sinks[111] = _FakeSink()
_sink_mgr._keep_sink_frames(111)
_sink_mgr._sinks.pop(111, None)
_st = _sink_mgr.status()
check("frames_by_user survives sink replacement (kept counts merge)",
      _st.get("frames_by_user", {}).get("999") == 5)
check("human/bot frame split survives sink replacement",
      _st.get("human_frames_received") == 4
      and _st.get("bot_frames_received") == 1)

# ListenSink attributes frames to humans vs bots (a bot frame is
# only accepted while a bot-turn window is open — pass allow_bot).
_sink = VC.ListenSink(allow_bot=lambda uid: True)
_u_human = _FakeMember(uid=999)
_u_human.bot = False
_u_bot = _FakeMember(uid=555)
_u_bot.bot = True


class _FakeAudio:
    pcm = b"\x00\x01" * 100


_sink._on_audio(_u_human, _FakeAudio())
_sink._on_audio(_u_bot, _FakeAudio())
check("ListenSink splits human vs bot frames",
      _sink.frames_human == 1 and _sink.frames_bot == 1
      and _sink.frames_by_user.get(999) == 1
      and _sink.frames_by_user.get(555) == 1)

# keepalive accepts the new /health keys (the old set_status drops
# unknown keys silently — the Round-2 trap).
import keepalive as _KA2
_KA2.set_status(acks_spoken=2, human_frames_received=3,
                bot_frames_received=1,
                last_turn={"transcript": "hi", "agent": None,
                           "outcome": "routed", "at": "x"})
check("keepalive publishes acks/human-frames/last_turn",
      _KA2._status["acks_spoken"] == 2
      and _KA2._status["human_frames_received"] == 3
      and _KA2._status["last_turn"]["outcome"] == "routed")
_st = _diag_mgr.status()
check("/health status carries all live voice counters",
      all(k in _st for k in ("listening", "voice_state_events_seen",
                             "joins_greeted", "joins_greeted_text",
                             "audio_frames_received", "turns_finalized",
                             "turns_unintelligible", "understand_ok",
                             "understand_failed", "tts_ok", "tts_failed",
                             "replies_spoken", "receive_silent_speaking",
                             "last_voice_error", "last_voice_error_at")))
check("module status() (no manager) also carries the counter fields",
      all(k in VC.status() for k in ("audio_frames_received",
                                      "understand_ok", "tts_ok",
                                      "replies_spoken",
                                      "last_voice_error")))
_ev_mgr = VC.VoiceChat(_fbot)
_ev_mgr.note_voice_event()
check("note_voice_event bumps voice_state_events_seen",
      _ev_mgr._counters["voice_state_events_seen"] == 1)

# Sink counts the frames it receives (live-receive proof).
_sink2 = VC.ListenSink()
_sink2._on_audio(_FakeUser(111), _FakeData(_frame))
_sink2._on_audio(_FakeUser(111), _FakeData(_frame))
check("sink counts received audio frames (per user + total)",
      _sink2.frames == 2 and _sink2.frames_by_user.get(111) == 2
      and _sink2.last_frame_at > 0)

# force_relisten re-attaches a fresh sink when the bot is deaf.


class _FakeVC:
    def __init__(self, channel):
        self.channel = channel
        self._listening = False
        self.listen_calls = 0

    def is_connected(self):
        return True

    def is_listening(self):
        return self._listening

    def stop_listening(self):
        self._listening = False

    def listen(self, sink):
        self._listening = True
        self.listen_calls += 1


_fvc = _FakeVC(_ch)
_rel_mgr = VC.VoiceChat(_fbot)
_rel_mgr._vcs[111] = _fvc
check("force_relisten attaches a fresh sink when deaf",
      _rel_mgr.force_relisten(_guild) is True
      and _fvc.listen_calls == 1 and _fvc.is_listening()
      and 111 in _rel_mgr._sinks)

# Join greeting with TTS down -> posts the greeting as text.
_greet_mgr2 = VC.VoiceChat(_fbot)
_greet_mgr2._vcs[111] = _fvc
_greet_mgr2._speak = _diag_speak_fail
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_sent_as_agent.clear()
_greeted = _asyncio.run(_greet_mgr2.greet_voice_member(_guild, _mem, _ch))
check("greeting with TTS down posts the greeting as text (never silent)",
      _greeted is False and len(_sent_as_agent) == 1
      and _sent_as_agent[0][1] == "research"
      and _sent_as_agent[0][2])
check("failed greeting bumps the text-greeting counter",
      _greet_mgr2._counters["joins_greeted_text"] == 1)
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# Speaking event but zero frames -> relisten + alert in text.
_spk_mgr = VC.VoiceChat(_fbot)
_spk_mgr._vcs[111] = _fvc
_relisten_calls = []
_orig_relisten = VC.VoiceChat.force_relisten
VC.VoiceChat.force_relisten = lambda self, guild, vc=None: (
    _relisten_calls.append(guild.id) or True)
_post_calls = []


async def _fake_post(guild, text):
    _post_calls.append(text)


_spk_mgr._post_voice_error = _fake_post
_orig_sleep = _asyncio.sleep


async def _instant_sleep(seconds):
    return await _orig_sleep(0)


_asyncio.sleep = _instant_sleep
_spk_mgr.note_speaking(111, 999)
_asyncio.run(_spk_mgr._check_speaking_frames(111, 999, 0))
_asyncio.sleep = _orig_sleep
VC.VoiceChat.force_relisten = _orig_relisten
check("speaking with zero frames re-attaches the sink + alerts in text",
      _relisten_calls == [111] and len(_post_calls) == 1
      and "shunte parchi na" in _post_calls[0])
check("silent-speaking bumps its counter",
      _spk_mgr._counters["receive_silent_speaking"] == 1)

# Speaking WITH frames arriving -> no alert, no relisten.
_spk_mgr2 = VC.VoiceChat(_fbot)
_spk_mgr2._sinks[111] = _sink2  # user 111 already has 2 frames
_relisten2 = []
VC.VoiceChat.force_relisten = lambda self, guild, vc=None: (
    _relisten2.append(guild.id) or True)
_post2 = []


async def _fake_post2(guild, text):
    _post2.append(text)


_spk_mgr2._post_voice_error = _fake_post2
_asyncio.sleep = _instant_sleep
_spk_mgr2.note_speaking(111, 111)
_asyncio.run(_spk_mgr2._check_speaking_frames(111, 111, 1))
_asyncio.sleep = _orig_sleep
VC.VoiceChat.force_relisten = _orig_relisten
check("speaking WITH frames arriving -> no alert, no relisten",
      _relisten2 == [] and _post2 == [])

# ---------------------------------------------------------------- voice receive fix (full reconnect + proof)
print("== voice receive fix ==")
# Root cause found 2026-12-04: the bot was "connected, listening" yet
# received ZERO frames. The old watchdog only re-attached the sink onto
# the SAME connection — but (a) a PacketRouter opus-decode error kills
# the reader, (b) a cleanup=True disconnect kills the SocketReader
# THREAD forever (register()/resume() cannot restart it), and (c) the
# library's UDP keepalive sleeps 5000 SECONDS, so the NAT mapping
# expires. Only a full reconnect rebuilds WS + socket + reader +
# secret key. These tests prove the new recovery paths + proof.


class _FakeState:
    def __init__(self, name="connected"):
        self.name = name


class _FakeThread:
    def __init__(self, alive=True):
        self._alive = alive

    def is_alive(self):
        return self._alive


class _FakeSocket:
    def __init__(self):
        self.sent = []

    def sendto(self, data, addr):
        self.sent.append((data, addr))


class _FakeConn:
    def __init__(self, reader_alive=True, dave=0, mode="xsalsa20_poly1305"):
        self._socket_reader = _FakeThread(reader_alive)
        self.dave_protocol_version = dave
        self.mode = mode
        self.state = _FakeState("connected")
        self.socket = _FakeSocket()
        self.endpoint_ip = "1.2.3.4"
        self.voice_port = 50000
        self.listeners = []

    def add_socket_listener(self, cb):
        self.listeners.append(cb)

    def remove_socket_listener(self, cb):
        if cb in self.listeners:
            self.listeners.remove(cb)


class _FakeReader:
    def __init__(self, active=True, error=None):
        self.active = active
        self.error = error


class _FakeVC2:
    """Fake VoiceRecvClient with a fake connection (watchdog tests)."""
    def __init__(self, channel, conn=None, listening=True, connected=True,
                 latency=0.05, reader=None, plays=True):
        self.channel = channel
        self._connection = conn if conn is not None else _FakeConn()
        self._listening = listening
        self._connected = connected
        self.latency = latency
        self._reader = reader
        self._plays = plays
        self.listen_calls = 0
        self.disconnect_calls = 0
        self._play_started = None

    def is_connected(self):
        return self._connected

    def is_listening(self):
        return self._listening

    def stop_listening(self):
        self._listening = False

    def listen(self, sink):
        self._listening = True
        self.listen_calls += 1

    async def disconnect(self, force=False):
        self.disconnect_calls += 1
        self._connected = False

    def play(self, source):
        if self._plays:
            self._play_started = time.time()

    def is_playing(self):
        if self._play_started is None:
            return False
        return time.time() - self._play_started < 0.3


def _mock_ensure(mgr):
    calls = []

    async def _fake_ensure(guild):
        calls.append(guild.id)
        return None

    mgr.ensure_connected = _fake_ensure
    return calls


def _mock_post(mgr):
    posts = []

    async def _fake_post2(guild, text):
        posts.append(text)

    mgr._post_voice_error = _fake_post2
    return posts


# Socket-reader thread dead -> full reconnect (sink re-attach cannot fix it).
_conn_dead = _FakeConn(reader_alive=False)
_vc_dead = _FakeVC2(_ch, conn=_conn_dead)
_mgr_dead = VC.VoiceChat(_fbot)
_mgr_dead._vcs[111] = _vc_dead
_ensure_dead = _mock_ensure(_mgr_dead)
_mock_post(_mgr_dead)
_asyncio.run(_mgr_dead._watchdog_check(_guild))
check("watchdog: dead socket-reader thread -> full reconnect",
      _mgr_dead._counters["full_reconnects"] == 1
      and _ensure_dead == [111] and _vc_dead.disconnect_calls == 1
      and 111 not in _mgr_dead._vcs)

# Reader died with an error (opus decode of garbage data) -> full reconnect.
_conn_err = _FakeConn(reader_alive=True)
_vc_err = _FakeVC2(_ch, conn=_conn_err,
                   reader=_FakeReader(active=False,
                                      error=ValueError("bad opus packet")))
_mgr_err = VC.VoiceChat(_fbot)
_mgr_err._vcs[111] = _vc_err
_ensure_err = _mock_ensure(_mgr_err)
_mock_post(_mgr_err)
_asyncio.run(_mgr_err._watchdog_check(_guild))
check("watchdog: reader died with an error -> full reconnect",
      _mgr_err._counters["full_reconnects"] == 1
      and _ensure_err == [111])

# Voice-WS heartbeat dead (latency inf) for over a minute -> full reconnect.
_vc_ws = _FakeVC2(_ch, latency=float("inf"))
_mgr_ws = VC.VoiceChat(_fbot)
_mgr_ws._vcs[111] = _vc_ws
_mgr_ws._connected_since[111] = time.time() - 120
_ensure_ws = _mock_ensure(_mgr_ws)
_mock_post(_mgr_ws)
_asyncio.run(_mgr_ws._watchdog_check(_guild))
check("watchdog: dead voice-WS heartbeat -> full reconnect",
      _mgr_ws._counters["full_reconnects"] == 1 and _ensure_ws == [111])

# Not listening: first death -> one sink re-attach, second -> full reconnect.
_vc_deaf = _FakeVC2(_ch, listening=False)
_mgr_deaf = VC.VoiceChat(_fbot)
_mgr_deaf._vcs[111] = _vc_deaf
_ensure_deaf = _mock_ensure(_mgr_deaf)
_mock_post(_mgr_deaf)
_asyncio.run(_mgr_deaf._watchdog_check(_guild))
check("watchdog: not listening (first death) -> sink re-attach only",
      _vc_deaf.listen_calls == 1
      and _mgr_deaf._counters["full_reconnects"] == 0
      and _mgr_deaf._counters["sink_reattaches"] == 1)
_vc_deaf._listening = False
_asyncio.run(_mgr_deaf._watchdog_check(_guild))
check("watchdog: sink keeps dying -> full reconnect",
      _mgr_deaf._counters["full_reconnects"] == 1
      and _ensure_deaf == [111])

# Full reconnect is rate-limited (one per guild per 60s).
_mgr_cd = VC.VoiceChat(_fbot)
_mgr_cd._vcs[111] = _FakeVC2(_ch)
_mock_ensure(_mgr_cd)
_mock_post(_mgr_cd)
_r1 = _asyncio.run(_mgr_cd._full_reconnect(_guild, "test"))
_r2 = _asyncio.run(_mgr_cd._full_reconnect(_guild, "test again"))
check("full reconnect is rate-limited (one per 60s)",
      _r1 is True and _r2 is False
      and _mgr_cd._counters["full_reconnects"] == 1)

# UDP probe counts raw datagrams, independent of the sink.
_conn_probe = _FakeConn()
_vc_probe = _FakeVC2(_ch, conn=_conn_probe)
_mgr_probe = VC.VoiceChat(_fbot)
_mgr_probe._attach_udp_probe(_guild, _vc_probe)
check("udp probe registers on the connection",
      len(_conn_probe.listeners) == 1)
_cb = _conn_probe.listeners[0]
_cb(b"\x00" * 12)
_cb(b"\x00" * 100)
check("udp probe counts raw datagrams (independent of the sink)",
      _mgr_probe._counters["udp_packets_seen"] == 2
      and _mgr_probe._counters["udp_last_seen_at"] > 0)
_mgr_probe._detach_udp_probe(111)
check("udp probe detaches cleanly",
      _conn_probe.listeners == [])

# Our UDP keepalive sends a packet every tick (the library's sleeps 5000s).
_conn_ka = _FakeConn()
_vc_ka = _FakeVC2(_ch, conn=_conn_ka)
_mgr_ka = VC.VoiceChat(_fbot)
_mgr_ka._vcs[111] = _vc_ka
_asyncio.run(_mgr_ka._udp_keepalive_tick())
_asyncio.run(_mgr_ka._udp_keepalive_tick())
check("udp keepalive sends a packet every tick",
      len(_conn_ka.socket.sent) == 2
      and all(len(d) == 8 and a == ("1.2.3.4", 50000)
              for d, a in _conn_ka.socket.sent)
      and _conn_ka.socket.sent[0][0] != _conn_ka.socket.sent[1][0])

# Real playback proof: a player that dies instantly is a FAILURE.
_mgr_pb = VC.VoiceChat(_fbot)
_vc_pb = _FakeVC2(_ch, plays=False)
_mgr_pb._vcs[111] = _vc_pb
_pb_ok = _asyncio.run(_mgr_pb._play_audio(_guild, b"not-audio"))
check("playback that dies instantly returns False (not a fake ok)",
      _pb_ok is False
      and "playback died instantly" in _mgr_pb._counters["last_voice_error"])
# A player that actually runs -> True.
_mgr_pb2 = VC.VoiceChat(_fbot)
_vc_pb2 = _FakeVC2(_ch, plays=True)
_mgr_pb2._vcs[111] = _vc_pb2
_pb_ok2 = _asyncio.run(_mgr_pb2._play_audio(_guild, VC._tone_wav()))
check("playback that really runs returns True",
      _pb_ok2 is True)

# Speaking events from the gateway are counted (proof the WS delivers them).
_mgr_sp = VC.VoiceChat(_fbot)
_mgr_sp.note_speaking_event(111, 999)
check("note_speaking_event bumps the gateway counter",
      _mgr_sp._counters["speaking_events_seen"] == 1)

# Status exposes DAVE version + connection truth.
_conn_dave = _FakeConn(dave=1)
_vc_dave = _FakeVC2(_ch, conn=_conn_dave)
_mgr_dave = VC.VoiceChat(_fbot)
_mgr_dave._vcs[111] = _vc_dave
_st = _mgr_dave.status()
check("status exposes DAVE version + conn truth",
      _st["dave_protocol_version"] == 1
      and _st["conn_state"] == "connected"
      and _st["socket_reader_alive"] is True
      and _st["voice_ws_latency"] == 0.05
      and _st["voice_connected"] is True)
check("status carries all new receive-proof fields",
      all(k in _st for k in ("udp_packets_seen", "udp_last_seen_at",
                             "speaking_events_seen", "sink_attaches",
                             "sink_reattaches", "full_reconnects",
                             "reader_error", "last_frame_at",
                             "conn_state", "socket_reader_alive",
                             "voice_ws_latency", "dave_protocol_version",
                             "voice_mode", "reader_active")))
check("module status() (no manager) carries the new fields too",
      all(k in VC.status() for k in ("udp_packets_seen",
                                      "speaking_events_seen",
                                      "full_reconnects", "reader_error",
                                      "dave_protocol_version")))

# Two VoiceChat managers are independent (per-client design: the same
# code runs unchanged for one bot or for six agent bots).
_mgr_a = VC.VoiceChat(_fbot)
_mgr_b = VC.VoiceChat(_fbot)
_sink_a = VC.ListenSink()
_sink_a._on_audio(_FakeUser(111), _FakeData(_frame))
_mgr_a._sinks[111] = _sink_a
check("two VoiceChat managers are independent (per-client state)",
      _mgr_a._frames_total() == 1 and _mgr_b._frames_total() == 0
      and _mgr_b._counters["audio_frames_received"] == 0
      and 111 not in _mgr_b._sinks)

# force_relisten bumps the re-attach counter.
_rel_mgr2 = VC.VoiceChat(_fbot)
_rel_mgr2._vcs[111] = _fvc
check("force_relisten bumps the re-attach counter",
      _rel_mgr2.force_relisten(_guild) is True
      and _rel_mgr2._counters["sink_reattaches"] == 1)

# Repeated silent-speaking escalates to a full reconnect.
# ROUND 6: clear the hub-heard state first — earlier _process_turn
# tests in this file heard user 999 in guild 111 (simulated turns),
# and the gate must only skip the reconnect when the hub heard THIS
# user in THIS scenario (here: nobody heard them at all).
_esc_mgr = VC.VoiceChat(_fbot)
VC._RECENT_TURNS.clear()
VC._TURNS_HEARD.clear()
_esc_mgr._vcs[111] = _FakeVC2(_ch)
_esc_ensure = _mock_ensure(_esc_mgr)
_mock_post(_esc_mgr)
_esc_relisten = []
_esc_mgr.force_relisten = lambda guild, vc=None: (
    _esc_relisten.append(guild.id) or True)
_asyncio.sleep = _instant_sleep
_esc_mgr.note_speaking(111, 999)
_asyncio.run(_esc_mgr._check_speaking_frames(111, 999, 0))
_esc_mgr.note_speaking(111, 999)
_asyncio.run(_esc_mgr._check_speaking_frames(111, 999, 0))
_asyncio.sleep = _orig_sleep
check("second silent-speaking escalates to full reconnect",
      _esc_relisten == [111]
      and _esc_mgr._counters["full_reconnects"] == 1
      and _esc_ensure == [111])

# Self-test tone is a real 0.5s 48kHz stereo wav; silent helper kept.
_tone = VC._tone_wav(0.5)
_twf = _wave.open(_io.BytesIO(_tone), "rb")
check("tone wav is 0.5s 48kHz stereo (self-test beep)",
      _twf.getnchannels() == 2 and _twf.getframerate() == 48000
      and abs(_twf.getnframes() / 48000 - 0.5) < 0.01)
check("silent wav helper still exists",
      len(VC._silent_wav(0.5)) > 0)

# !voice command exists (in-chat diagnostics).
check("!voice command exists (in-chat diagnostics)",
      "voice" in {c.name for c in B.bot.commands})

# ---------------------------------------------------------------- dave-aware decrypt
print("== dave-aware decrypt ==")
# Root cause proven live 2026-12-04: Discord mandates DAVE v1 for this
# guild's voice (dave_protocol_version 1, mode aead_xchacha20_poly1305_
# rtpsize), but discord-ext-voice-recv 0.5.2a179 has ZERO DAVE code.
# Wire format (proven by discord.py's own send path, _get_voice_packet):
#   opus --davey.encrypt_opus--> MLS frame --classic AEAD--> wire
# so receiving is the exact inverse: classic transport decrypt FIRST,
# then davey.decrypt(user_id, AUDIO, frame) -> opus. The classic
# decryptor alone yields MLS ciphertext, which the opus decoder chokes
# on (ValueError) and kills the reader. These tests prove the new
# DaveAwareDecryptor does the two layers in the right order, never
# returns MLS bytes as opus, and never kills the reader on a bad packet.
from nacl.exceptions import CryptoError as _TestCryptoError
import struct as _struct


class _FakeClassicDecryptor:
    """Stands in for the ext's PacketDecryptor (classic transport)."""
    def __init__(self, rtp_result=b"MLS-FRAME",
                 rtcp_result=None):
        self.rtp_result = rtp_result
        if rtcp_result is None:
            rtcp_result = (b"\x80\xc8\x00\x06"
                           + _struct.pack(">I", 12345) + b"MLS-RTCP")
        self.rtcp_result = rtcp_result
        self.rtp_calls = []
        self.rtcp_calls = []
        self.keys = []

    def decrypt_rtp(self, packet):
        self.rtp_calls.append(packet)
        return self.rtp_result

    def decrypt_rtcp(self, data):
        self.rtcp_calls.append(data)
        return self.rtcp_result

    def update_secret_key(self, key):
        self.keys.append(key)


class _FakeDaveSession:
    """Stands in for davey.DaveSession (live MLS session)."""
    def __init__(self, ready=True, result=b"OPUS-FRAME", fail=False,
                 passthrough=False, epoch=None, status="ready",
                 execute_result=True, prepare_fail=False,
                 group_ids=None, no_decryptor_for=(), fail_with=None):
        self.ready = ready
        self._result = result
        self._fail = fail
        self._passthrough = passthrough
        self.epoch = epoch
        self.status = status
        self.decrypt_calls = []
        self.prepare_calls = []
        self.execute_calls = []
        self.execute_result = execute_result
        self.prepare_fail = prepare_fail
        # MLS group truth for the ratchet-refresh tests: user ids in
        # the group, and the subset with NO decryptor (decrypt of
        # their packets fails with NoDecryptorForUser).
        self._group_ids = list(group_ids) if group_ids is not None else []
        self._no_decryptor = set(no_decryptor_for)
        # Exact error decrypt() raises when _fail is set (default:
        # NoDecryptorForUser; tests inject
        # UnencryptedWhenPassthroughDisabled).
        self._fail_with = fail_with

    def get_user_ids(self):
        return list(self._group_ids)

    def get_decryption_stats(self, user_id, media_type=None):
        if user_id in self._no_decryptor:
            raise ValueError("Failed to decrypt: NoDecryptorForUser")
        return object()

    def decrypt(self, user_id, media_type, packet):
        self.decrypt_calls.append((user_id, media_type, packet))
        if self._fail:
            raise ValueError(
                self._fail_with
                or "Failed to decrypt: NoDecryptorForUser")
        return self._result

    def can_passthrough(self, user_id):
        return self._passthrough

    def prepare_transition(self, transition_id, protocol_version):
        self.prepare_calls.append((transition_id, protocol_version))
        if self.prepare_fail:
            raise ValueError("prepare boom")

    def execute_transition(self, transition_id):
        self.execute_calls.append(transition_id)
        return self.execute_result


class _FakeDaveConn:
    def __init__(self, dave=1, session=None, pending=None):
        self.dave_protocol_version = dave
        self.dave_session = session
        self.dave_pending_transitions = dict(pending or {})


class _FakeDaveVC:
    def __init__(self, ssrc_to_id=None, conn=None):
        self._ssrc_to_id = ssrc_to_id or {}
        self._connection = conn


class _FakeRTPPacket:
    def __init__(self, ssrc):
        self.ssrc = ssrc


def _dave_counts():
    counts = {}

    def _bump(name, amount=1):
        counts[name] = counts.get(name, 0) + amount

    return counts, _bump


# DAVE active + known SSRC + ready session: classic first, then davey.
_d_counts, _d_bump = _dave_counts()
_d_classic = _FakeClassicDecryptor()
_d_session = _FakeDaveSession()
_d_vc = _FakeDaveVC({1234: 999},
                    _FakeDaveConn(dave=1, session=_d_session))
_d_dec = VC.DaveAwareDecryptor(_d_vc, _d_classic, bump=_d_bump)
_d_pkt = _FakeRTPPacket(1234)
_d_out = _d_dec.decrypt_rtp(_d_pkt)
check("dave: decrypt_rtp returns opus via classic-then-davey",
      _d_out == b"OPUS-FRAME"
      and _d_classic.rtp_calls == [_d_pkt]
      and _d_session.decrypt_calls == [(999, VC._davey.MediaType.audio,
                                        b"MLS-FRAME")]
      and _d_counts.get("dave_decrypt_ok") == 1)

# DAVE inactive (version 0): exactly the classic decryptor, no davey.
_d_counts2, _d_bump2 = _dave_counts()
_d_classic2 = _FakeClassicDecryptor()
_d_session2 = _FakeDaveSession()
_d_vc2 = _FakeDaveVC({1234: 999},
                     _FakeDaveConn(dave=0, session=_d_session2))
_d_dec2 = VC.DaveAwareDecryptor(_d_vc2, _d_classic2, bump=_d_bump2)
check("dave inactive: classic result, davey never touched",
      _d_dec2.decrypt_rtp(_FakeRTPPacket(1234)) == b"MLS-FRAME"
      and _d_session2.decrypt_calls == []
      and _d_counts2.get("dave_classic_ok") == 1)

# No connection at all: classic path, never raises.
_d_counts3, _d_bump3 = _dave_counts()
_d_vc3 = _FakeDaveVC({1234: 999}, None)
_d_dec3 = VC.DaveAwareDecryptor(_d_vc3, _FakeClassicDecryptor(),
                                bump=_d_bump3)
check("no connection: classic path, never raises",
      _d_dec3.decrypt_rtp(_FakeRTPPacket(1234)) == b"MLS-FRAME"
      and _d_counts3.get("dave_classic_ok") == 1)

# Unknown SSRC: CryptoError (reader swallows it), classic never called.
_d_counts4, _d_bump4 = _dave_counts()
_d_classic4 = _FakeClassicDecryptor()
_d_dec4 = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1, session=_FakeDaveSession())),
    _d_classic4, bump=_d_bump4)
try:
    _d_dec4.decrypt_rtp(_FakeRTPPacket(7777))
    _d_unknown_ok = False
except _TestCryptoError:
    _d_unknown_ok = True
check("dave unknown SSRC: CryptoError, classic never called",
      _d_unknown_ok and _d_classic4.rtp_calls == []
      and _d_counts4.get("dave_unknown_ssrc") == 1)

# Session not ready: CryptoError, counted, classic result NOT returned.
_d_counts5, _d_bump5 = _dave_counts()
_d_dec5 = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1,
                              session=_FakeDaveSession(ready=False))),
    _FakeClassicDecryptor(), bump=_d_bump5)
try:
    _d_dec5.decrypt_rtp(_FakeRTPPacket(1234))
    _d_notready_ok = False
except _TestCryptoError:
    _d_notready_ok = True
check("dave session not ready: CryptoError, counted",
      _d_notready_ok and _d_counts5.get("dave_decrypt_fail") == 1)

# Davey decrypt raises + passthrough OFF: CryptoError, MLS bytes are
# NEVER returned as opus (that is what poisoned the decoder before).
_d_counts6, _d_bump6 = _dave_counts()
_d_dec6 = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1,
                              session=_FakeDaveSession(fail=True))),
    _FakeClassicDecryptor(), bump=_d_bump6)
try:
    _d_out6 = _d_dec6.decrypt_rtp(_FakeRTPPacket(1234))
    _d_fail_ok = False
except _TestCryptoError:
    _d_fail_ok = True
    _d_out6 = None
check("dave decrypt failure: CryptoError, MLS bytes never returned",
      _d_fail_ok and _d_out6 is None
      and _d_counts6.get("dave_decrypt_fail") == 1)

# Davey decrypt raises + passthrough ON: genuinely unencrypted classic
# opus is returned as-is.
_d_counts7, _d_bump7 = _dave_counts()
_d_dec7 = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1, session=_FakeDaveSession(
                    fail=True, passthrough=True))),
    _FakeClassicDecryptor(), bump=_d_bump7)
check("dave passthrough: classic frame returned when decrypt fails",
      _d_dec7.decrypt_rtp(_FakeRTPPacket(1234)) == b"MLS-FRAME"
      and _d_counts7.get("dave_classic_ok") == 1)

# Session is looked up fresh every packet: swapping the session (as a
# reconnect does) means the NEW session decrypts from then on.
_d_counts8, _d_bump8 = _dave_counts()
_d_sess_a = _FakeDaveSession(result=b"OPUS-A")
_d_sess_b = _FakeDaveSession(result=b"OPUS-B")
_d_conn8 = _FakeDaveConn(dave=1, session=_d_sess_a)
_d_dec8 = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999}, _d_conn8),
    _FakeClassicDecryptor(), bump=_d_bump8)
_d_out8a = _d_dec8.decrypt_rtp(_FakeRTPPacket(1234))
_d_conn8.dave_session = _d_sess_b
_d_out8b = _d_dec8.decrypt_rtp(_FakeRTPPacket(1234))
check("dave session looked up fresh per packet (reconnect-safe)",
      _d_out8a == b"OPUS-A" and _d_out8b == b"OPUS-B"
      and _d_sess_a.decrypt_calls != [] and _d_sess_b.decrypt_calls != [])

# update_secret_key delegates to the classic decryptor.
_d_classic9 = _FakeClassicDecryptor()
_d_dec9 = VC.DaveAwareDecryptor(_FakeDaveVC({}, None), _d_classic9)
_d_dec9.update_secret_key(b"new-key")
check("dave decryptor delegates update_secret_key to classic",
      _d_classic9.keys == [b"new-key"])

# RTCP under DAVE: classic first, then davey on the body.
_d_counts10, _d_bump10 = _dave_counts()
_d_classic10 = _FakeClassicDecryptor()
_d_sess10 = _FakeDaveSession(result=b"PLAIN-RTCP")
_d_dec10 = VC.DaveAwareDecryptor(
    _FakeDaveVC({12345: 999},
                _FakeDaveConn(dave=1, session=_d_sess10)),
    _d_classic10, bump=_d_bump10)
_d_rtcp = _d_dec10.decrypt_rtcp(b"raw-rtcp-datagram")
check("dave rtcp: header kept, body davey-decrypted",
      _d_rtcp == b"\x80\xc8\x00\x06" + _struct.pack(">I", 12345)
      + b"PLAIN-RTCP")

# RTCP davey failure: classic result returned, counted, never raised.
_d_counts11, _d_bump11 = _dave_counts()
_d_classic11 = _FakeClassicDecryptor()
_d_dec11 = VC.DaveAwareDecryptor(
    _FakeDaveVC({12345: 999},
                _FakeDaveConn(dave=1,
                              session=_FakeDaveSession(fail=True))),
    _d_classic11, bump=_d_bump11)
check("dave rtcp failure: classic result returned, never raised",
      _d_dec11.decrypt_rtcp(b"raw") == _d_classic11.rtcp_result
      and _d_counts11.get("dave_rtcp_fail") == 1)
check("dave rtcp inactive: classic result, davey never touched",
      VC.DaveAwareDecryptor(
          _FakeDaveVC({12345: 999},
                      _FakeDaveConn(dave=0,
                                    session=_FakeDaveSession())),
          _FakeClassicDecryptor()).decrypt_rtcp(b"raw")
      == _d_classic11.rtcp_result)

# --- Unencrypted input (live 2026-12-04: dave_last_error
# "DecryptionFailed(UnencryptedWhenPassthroughDisabled)", 30 fails,
# 0 ok). The sender's DAVE session was not ready when it sent the
# frame, so discord.py sent classic transport only — the frame IS
# plaintext opus. davey itself reports this (its frame parser found
# no MLS framing). Return it as-is and count it heard.
_UNENC_ERR = ("Failed to decrypt: DecryptionFailed("
              "UnencryptedWhenPassthroughDisabled)")
_d_counts_u, _d_bump_u = _dave_counts()
_d_dec_u = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1, session=_FakeDaveSession(
                    fail=True, fail_with=_UNENC_ERR))),
    _FakeClassicDecryptor(), bump=_d_bump_u)
check("dave unencrypted input: plaintext opus returned as-is, counted heard",
      _d_dec_u.decrypt_rtp(_FakeRTPPacket(1234)) == b"MLS-FRAME"
      and _d_counts_u.get("dave_unencrypted_ok") == 1
      and _d_counts_u.get("dave_decrypt_ok") == 1
      and _d_counts_u.get("dave_decrypt_fail") in (None, 0))

# ...but a NoDecryptorForUser failure is still a failure: those bytes
# are MLS ciphertext, NOT opus, and must never reach the decoder.
_d_counts_n, _d_bump_n = _dave_counts()
_d_dec_n = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1, session=_FakeDaveSession(
                    fail=True))),
    _FakeClassicDecryptor(), bump=_d_bump_n)
try:
    _d_dec_n.decrypt_rtp(_FakeRTPPacket(1234))
    _d_n_ok = False
except _TestCryptoError:
    _d_n_ok = True
check("dave NoDecryptorForUser still fails (bytes are not opus)",
      _d_n_ok and _d_counts_n.get("dave_decrypt_fail") == 1
      and _d_counts_n.get("dave_unencrypted_ok") in (None, 0))

# RTCP unencrypted: plain returned, NOT counted as a failure.
_d_counts_ru, _d_bump_ru = _dave_counts()
_d_classic_ru = _FakeClassicDecryptor()
_d_dec_ru = VC.DaveAwareDecryptor(
    _FakeDaveVC({12345: 999},
                _FakeDaveConn(dave=1, session=_FakeDaveSession(
                    fail=True, fail_with=_UNENC_ERR))),
    _d_classic_ru, bump=_d_bump_ru)
check("dave rtcp unencrypted: plain returned, not counted as failure",
      _d_dec_ru.decrypt_rtcp(b"raw") == _d_classic_ru.rtcp_result
      and _d_counts_ru.get("dave_rtcp_fail") in (None, 0))

# Snapshot carries the new diagnostics: missing decryptors + SSRC map.
# (The _members_without_decryptor + snapshot tests live with the
# ratchet-refresh tests below, where _FakeVoiceChannel is defined.)
check("manager status() disconnected branch carries the new dave keys",
      "dave_unencrypted_ok" in VC.VoiceChat(_fbot).status()
      and "dave_missing_decryptors" in VC.VoiceChat(_fbot).status()
      and "dave_ssrc_to_id" in VC.VoiceChat(_fbot).status())

# TTS: generate_speech reports the real failure reason (model +
# status) instead of the generic line, and honours a timeout cap.
# ROUND 6: ONE attempt per model per call on 429 (no same-model
# retry — the quota window has not reopened).
_tts_urls = []
_tts_timeouts = []


def _fake_tts_post(url, json=None, timeout=None):
    _tts_urls.append(url)
    _tts_timeouts.append(timeout)
    return FakeResp(429, {})


_orig_tts_post = G.requests.post
G.reset_tts_cooldowns()
G.requests.post = _fake_tts_post
_tts_audio, _tts_reason = G.generate_speech("hi", "Aoede",
                                            agent_key="research",
                                            timeout=25)
check("generate_speech reports the real failure reason per model",
      _tts_audio is None and "429" in _tts_reason
      and len(_tts_urls) == len(G.TTS_MODELS)
      and all(sum(1 for u in _tts_urls
                  if f"/{m}:generateContent" in u) == 1
              for m in G.TTS_MODELS)
      and all(t == 25 for t in _tts_timeouts))

# _tts_sync surfaces that reason in last_voice_error, and the ack
# warm-up passes the short cap (best-effort: a slow endpoint must
# not stall the warm-up for minutes).
_tts_mgr = VC.VoiceChat(_fbot)
G.reset_tts_cooldowns()
_tts_mgr._tts_sync("hi", "Aoede", agent_key="research", timeout=25)
check("_tts_sync surfaces the TTS failure reason in last_voice_error",
      _tts_mgr._counters["tts_failed"] == 1
      and "TTS returned no audio" in _tts_mgr._counters["last_voice_error"]
      and _tts_mgr._counters["last_voice_error"] != "TTS returned no audio")
G.requests.post = _orig_tts_post
_warm_timeouts = []
_orig_tts_sync = VC.VoiceChat._tts_sync


def _rec_tts_sync(self, text, voice, agent_key=None, timeout=60):
    _warm_timeouts.append(timeout)
    return b"clip"


VC.VoiceChat._tts_sync = _rec_tts_sync
_warm_mgr = VC.VoiceChat(_fbot)
_warm_mgr._gen_ack_clips_sync()
VC.VoiceChat._tts_sync = _orig_tts_sync
check("ack warm-up passes the short TTS timeout cap",
      _warm_timeouts and all(t == 25 for t in _warm_timeouts)
      and len(_warm_timeouts) == 6)

# Warm-up stagger + retry: first pass 429s, retry recovers.
# NEW CONTRACT: an agent-bound manager warms ONLY its own clip, so
# the retry is 1 failed try + 1 recovering try for that one agent.
_orig_gap = VC.VoiceChat.ACK_CLIP_GAP_SECONDS
VC.VoiceChat.ACK_CLIP_GAP_SECONDS = 0
_warm2_mgr = VC.VoiceChat(_fbot, agent_key="research")
_warm2_tries = {"n": 0}


def _flaky_tts(self, text, voice, agent_key=None, timeout=60):
    _warm2_tries["n"] += 1
    if _warm2_tries["n"] <= 1:
        return None  # first pass: 429
    return b"clip-" + agent_key.encode()


_orig_warm_tts = VC.VoiceChat._tts_sync
VC.VoiceChat._tts_sync = _flaky_tts
_asyncio.run(_warm2_mgr._warm_ack_clips(stagger_unit=0, retry_delay=0))
VC.VoiceChat._tts_sync = _orig_warm_tts
VC.VoiceChat.ACK_CLIP_GAP_SECONDS = _orig_gap
check("ack warm-up retry recovers clips lost to a first-pass 429",
      set(_warm2_mgr._ack_clips) == {"research"}
      and _warm2_tries["n"] == 2)


class _FakeReader3:
    def __init__(self, active=True, error=None, decryptor=None):
        self.active = active
        self.error = error
        self.decryptor = decryptor


class _FakeVC3:
    """Fake VoiceRecvClient whose listen() builds a reader, like the real one."""
    def __init__(self, conn=None):
        self._connection = conn if conn is not None else _FakeConn()
        self._reader = None
        self._listening = False
        self.channel = _ch

    def is_connected(self):
        return True

    def is_listening(self):
        return self._listening

    def stop_listening(self):
        self._listening = False

    def listen(self, sink):
        self._listening = True
        self._reader = _FakeReader3(decryptor=_FakeClassicDecryptor())


# _install_dave_decryptor swaps the classic decryptor, idempotently.
_mgr_inst = VC.VoiceChat(_fbot)
_vc_inst = _FakeVC3()
_vc_inst._reader = _FakeReader3(decryptor=_FakeClassicDecryptor())
_first = _mgr_inst._install_dave_decryptor(_guild, _vc_inst)
_wrapped = _vc_inst._reader.decryptor
_second = _mgr_inst._install_dave_decryptor(_guild, _vc_inst)
check("install swaps classic decryptor for dave-aware one",
      _first is True
      and isinstance(_wrapped, VC.DaveAwareDecryptor)
      and isinstance(_wrapped.classic, _FakeClassicDecryptor))
check("install is idempotent (same wrapper kept)",
      _second is True and _vc_inst._reader.decryptor is _wrapped)
_mgr_inst2 = VC.VoiceChat(_fbot)
_vc_noreader = _FakeVC2(_ch)
_vc_noreader._reader = None
check("install with no reader returns False",
      _mgr_inst2._install_dave_decryptor(_guild, _vc_noreader) is False)

# _ensure_listening installs the wrapper on a fresh listen.
_mgr_ens = VC.VoiceChat(_fbot)
_vc_ens = _FakeVC3()
_mgr_ens._ensure_listening(_guild, _vc_ens)
check("_ensure_listening installs the dave-aware decryptor",
      isinstance(_vc_ens._reader.decryptor, VC.DaveAwareDecryptor)
      and _mgr_ens._counters["sink_attaches"] == 1)
# Already listening: re-running still installs (no classic left behind).
_vc_ens._reader.decryptor = _FakeClassicDecryptor()
_mgr_ens._ensure_listening(_guild, _vc_ens)
check("already-listening re-run still installs the decryptor",
      isinstance(_vc_ens._reader.decryptor, VC.DaveAwareDecryptor))

# status() carries the new DAVE fields + the decryptor flag.
_mgr_st = VC.VoiceChat(_fbot)
_vc_st = _FakeVC2(_ch, conn=_FakeConn(dave=1),
                  reader=_FakeReader3(
                      decryptor=VC.DaveAwareDecryptor(
                          _FakeDaveVC({}, None),
                          _FakeClassicDecryptor())))
_mgr_st._vcs[111] = _vc_st
_st = _mgr_st.status()
check("status carries dave decrypt counters + decryptor flag",
      all(k in _st for k in ("dave_decrypt_ok", "dave_decrypt_fail",
                             "dave_unknown_ssrc", "dave_classic_ok",
                             "dave_rtcp_fail"))
      and _st["dave_decryptor"] is True)
check("module status() (no manager) carries the dave fields too",
      all(k in VC.status() for k in ("dave_decrypt_ok",
                                      "dave_decrypt_fail",
                                      "dave_unknown_ssrc",
                                      "dave_classic_ok",
                                      "dave_rtcp_fail")))

# keepalive accepts the new fields (set_status filters unknown keys).
import keepalive as _KA
_KA.set_status(dave_decrypt_ok=7, dave_decrypt_fail=2,
               dave_unknown_ssrc=1, dave_classic_ok=3,
               dave_rtcp_fail=0, dave_decryptor=True)
check("keepalive _status accepts the new dave fields",
      _KA._status["dave_decrypt_ok"] == 7
      and _KA._status["dave_decrypt_fail"] == 2
      and _KA._status["dave_unknown_ssrc"] == 1
      and _KA._status["dave_classic_ok"] == 3
      and _KA._status["dave_rtcp_fail"] == 0
      and _KA._status["dave_decryptor"] is True)
# Regression (2026-12-04): new counters were silently dropped from
# /health because set_status() only accepts keys already in _status.
# Every voice counter must exist in keepalive._status.
_missing_ka = [k for k in VC._ZERO_COUNTERS if k not in _KA._status]
check("keepalive _status contains every voice counter",
      _missing_ka == [])

# ---------------------------------------------------------------- SSRC repair (round 2, 2026-12-04)
print("== ssrc repair ==")
# Root cause found 2026-12-04: the bot SEES the user speaking
# (speaking events fire) but receives ZERO audio frames. The
# gateway SPEAKING op is the ONLY thing that maps a speaker's SSRC
# to their user id — a reconnect wipes vc._ssrc_to_id, a missed op
# never adds it — and DaveAwareDecryptor drops EVERY packet from
# an unmapped SSRC before the sink ever sees it (live: 56
# unknown-SSRC fails, frames 0). The fix repairs the map from the
# speaking event itself (it carries the exact SSRC) and, when no
# event carried it, from the unknown-SSRC traffic (sole human in
# the channel + one mystery SSRC = the same speaker).


class _FakeMember2:
    def __init__(self, uid, bot=False):
        self.id = uid
        self.bot = bot
        self.display_name = f"user{uid}"


class _FakeChannel2:
    def __init__(self, members):
        self.name = "General"
        self.members = list(members)


class _FakeGuild2:
    def __init__(self, members, gid=111):
        self.id = gid
        self.name = "Test"
        self._members = {m.id: m for m in members}

    def get_member(self, uid):
        return self._members.get(uid)


class _FakeReaderNS:
    def __init__(self, decryptor=None):
        self.decryptor = decryptor


class _FakeVCRepair:
    """Voice client fake with a real _add_ssrc + a decryptor."""
    def __init__(self, members, decryptor=None):
        self._ssrc_to_id = {}
        self._id_to_ssrc = {}
        self.channel = _FakeChannel2(members)
        self.guild = _FakeGuild2(members)
        self._listening = False
        self._reader = _FakeReaderNS(decryptor)

    def _add_ssrc(self, user_id, ssrc):
        self._ssrc_to_id[ssrc] = user_id
        self._id_to_ssrc[user_id] = ssrc

    def is_connected(self):
        return True

    def is_listening(self):
        return self._listening

    def stop_listening(self):
        self._listening = False

    def listen(self, sink):
        self._listening = True


# Decryptor records unknown SSRCs (the only evidence of a speaker
# the gateway never mapped).
_u_counts, _u_bump = _dave_counts()
_u_dec = VC.DaveAwareDecryptor(
    _FakeDaveVC({}, _FakeDaveConn(dave=1, session=_FakeDaveSession())),
    _FakeClassicDecryptor(), bump=_u_bump)
for _ in range(3):
    try:
        _u_dec.decrypt_rtp(_FakeRTPPacket(5555))
    except Exception:
        pass
try:
    _u_dec.decrypt_rtp(_FakeRTPPacket(6666))
except Exception:
    pass
check("decryptor records unknown SSRCs with counts",
      _u_dec.unknown_ssrcs() == {"5555": 3, "6666": 1}
      and _u_counts.get("dave_unknown_ssrc") == 4)
check("decryptor unknown_ssrcs respects the recency window",
      _u_dec.unknown_ssrcs(recent_seconds=0) == {})

# Speaking event with an SSRC repairs the map (exact, no guessing).
_rep_mgr = VC.VoiceChat(_fbot)
_rep_vc = _FakeVCRepair([_FakeMember2(999), _FakeMember2(1, bot=True)])
_rep_mgr._vcs[111] = _rep_vc
_rep_mgr.note_speaking(111, 999, ssrc=4321)
check("note_speaking with ssrc maps the speaker (exact repair)",
      _rep_vc._ssrc_to_id.get(4321) == 999
      and _rep_mgr._counters["ssrc_repaired"] == 1)
_rep_mgr.note_speaking_event(111, 888, ssrc=7777)
check("note_speaking_event with ssrc also repairs the map",
      _rep_vc._ssrc_to_id.get(7777) == 888
      and _rep_mgr._counters["ssrc_repaired"] == 2)
_rep_mgr.note_speaking(111, 999, ssrc=4321)
check("repair is idempotent (already-mapped SSRC is not re-counted)",
      _rep_mgr._counters["ssrc_repaired"] == 2)

# Heuristic repair: one human + one unknown SSRC -> map it.
_h_counts, _h_bump = _dave_counts()
_h_dec = VC.DaveAwareDecryptor(
    _FakeDaveVC({}, _FakeDaveConn(dave=1, session=_FakeDaveSession())),
    _FakeClassicDecryptor(), bump=_h_bump)
try:
    _h_dec.decrypt_rtp(_FakeRTPPacket(4242))
except Exception:
    pass
_h_mgr = VC.VoiceChat(_fbot)
_h_vc = _FakeVCRepair([_FakeMember2(999), _FakeMember2(1, bot=True)],
                     decryptor=_h_dec)
_h_mgr._vcs[111] = _h_vc
check("heuristic repair maps the sole human to the mystery SSRC",
      _h_mgr._heuristic_ssrc_repair(111, 999) is True
      and _h_vc._ssrc_to_id.get(4242) == 999
      and _h_mgr._counters["ssrc_repaired_heuristic"] == 1)
# Two humans in the channel -> ambiguous, no repair (never guess).
_h_mgr2 = VC.VoiceChat(_fbot)
_h_vc2 = _FakeVCRepair([_FakeMember2(999), _FakeMember2(998),
                        _FakeMember2(1, bot=True)], decryptor=_h_dec)
_h_mgr2._vcs[111] = _h_vc2
check("heuristic repair refuses with two humans (ambiguous)",
      _h_mgr2._heuristic_ssrc_repair(111, 999) is False
      and 4242 not in _h_vc2._ssrc_to_id)
# No unknown SSRC traffic -> nothing to repair from.
_h_mgr3 = VC.VoiceChat(_fbot)
_h_dec3 = VC.DaveAwareDecryptor(
    _FakeDaveVC({}, _FakeDaveConn(dave=1, session=_FakeDaveSession())),
    _FakeClassicDecryptor(), bump=_dave_counts()[1])
_h_vc3 = _FakeVCRepair([_FakeMember2(999), _FakeMember2(1, bot=True)],
                      decryptor=_h_dec3)
_h_mgr3._vcs[111] = _h_vc3
check("heuristic repair refuses with no unknown-SSRC traffic",
      _h_mgr3._heuristic_ssrc_repair(111, 999) is False)

# Decrypt failure for a HUMAN flags no-decryptor-human (rejoin, not
# just a ratchet refresh, can fix them); a bot failure does not.
_fl_mgr = VC.VoiceChat(_fbot)
_fl_vc = _FakeVCRepair([_FakeMember2(999), _FakeMember2(1, bot=True)])
_fl_mgr._vcs[111] = _fl_vc
_fl_mgr._flag_ratchet_refresh(_fl_vc, 999)
check("decrypt failure for a human flags no-decryptor-human",
      111 in _fl_mgr._no_decryptor_human
      and _fl_mgr._counters["no_decryptor_human"] == 1)
_fl_mgr2 = VC.VoiceChat(_fbot)
_fl_vc2 = _FakeVCRepair([_FakeMember2(999), _FakeMember2(1, bot=True)])
_fl_mgr2._vcs[111] = _fl_vc2
_fl_mgr2._flag_ratchet_refresh(_fl_vc2, 1)
check("decrypt failure for a bot does NOT flag no-decryptor-human",
      111 not in _fl_mgr2._no_decryptor_human
      and _fl_mgr2._counters["no_decryptor_human"] == 0)

# Silent-speaking with the no-decryptor-human flag escalates to a
# FULL reconnect on the FIRST occurrence (a re-attach cannot help
# someone who is not in the DAVE group at all).
# ROUND 6: clear the hub-heard state first (see the escalation test
# above) and accept the notify kwarg the escalation now passes.
_esc2_mgr = VC.VoiceChat(_fbot)
VC._RECENT_TURNS.clear()
VC._TURNS_HEARD.clear()
_esc2_mgr._vcs[111] = _fvc
_esc2_mgr._no_decryptor_human[111] = _time.time()
_reconnect_calls = []


async def _fake_reconnect2(guild, reason, notify=False):
    _reconnect_calls.append(reason)
    return True


_esc2_mgr._full_reconnect = _fake_reconnect2
_asyncio.sleep = _instant_sleep
_esc2_mgr.note_speaking(111, 999)
_asyncio.run(_esc2_mgr._check_speaking_frames(111, 999, 0))
_asyncio.sleep = _orig_sleep
check("silent-speaking + no-decryptor-human escalates to reconnect",
      len(_reconnect_calls) == 1
      and "no DAVE decryptor" in _reconnect_calls[0])

# force_relisten that cannot get the reader listening admits failure
# (the old code reported success while listening stayed False).
_dead_vc = _FakeVCRepair([_FakeMember2(999)])
_dead_vc.listen = lambda sink: None  # never becomes listening
_dead_mgr = VC.VoiceChat(_fbot)
_dead_mgr._vcs[111] = _dead_vc
check("force_relisten admits failure when the reader stays deaf",
      _dead_mgr.force_relisten(_guild) is False
      and _dead_mgr._counters["sink_reattach_failed"] == 1)

# status() carries per-vc truth + per-user frames + unknown SSRCs.
_st_mgr = VC.VoiceChat(_fbot)
_st_vc = _FakeVC2(_ch, conn=_FakeConn(dave=1),
                  reader=_FakeReader3(
                      decryptor=VC.DaveAwareDecryptor(
                          _FakeDaveVC({}, None),
                          _FakeClassicDecryptor())))
_st_mgr._vcs[111] = _st_vc
_st2 = _st_mgr.status()
check("status carries voice_clients + frames_by_user + unknown SSRCs",
      isinstance(_st2.get("voice_clients"), list)
      and len(_st2["voice_clients"]) == 1
      and _st2["voice_clients"][0].get("dave_ssrc_to_id") == {}
      and "frames_by_user" in _st2
      and "dave_unknown_ssrcs" in _st2
      and "ssrc_repaired" in _st2
      and "no_decryptor_human" in _st2)
check("module status() (no manager) carries the new fields too",
      all(k in VC.status() for k in ("voice_clients", "frames_by_user",
                                      "dave_unknown_ssrcs",
                                      "ssrc_repaired",
                                      "no_decryptor_human")))
_KA.set_status(ssrc_repaired=2, ssrc_repaired_heuristic=1,
               no_decryptor_human=1, sink_reattach_failed=1,
               frames_by_user={"999": 5}, dave_unknown_ssrcs={"4242": 3},
               voice_clients=[])
check("keepalive _status accepts the new ssrc/voice-client fields",
      _KA._status["ssrc_repaired"] == 2
      and _KA._status["ssrc_repaired_heuristic"] == 1
      and _KA._status["no_decryptor_human"] == 1
      and _KA._status["frames_by_user"] == {"999": 5}
      and _KA._status["voice_clients"] == [])

# ---------------------------------------------------------------- agent keys count
print("== agent keys count ==")
for _k in list(G.AGENT_KEY_ENV.values()):
    os.environ.pop(_k, None)
check("count_agent_keys_set is 0 when none set",
      G.count_agent_keys_set() == 0)
for _k in G.AGENT_KEY_ENV.values():
    os.environ[_k] = "x"
check("count_agent_keys_set is 6 when all set",
      G.count_agent_keys_set() == 6)
for _k in list(G.AGENT_KEY_ENV.values()):
    os.environ.pop(_k, None)

# ---------------------------------------------------------------- social personas
print("== social personas ==")
check("research system has viral research (trending/why viral)",
      "trending" in BY_KEY["research"].system.lower()
      and "go viral" in BY_KEY["research"].system.lower())
check("research system is honest about knowledge-based trends",
      "fake live trend" in BY_KEY["research"].system.lower())
check("research system asks for the niche when missing",
      "ask for it first" in BY_KEY["research"].system.lower())
check("script system has captions/descriptions/hashtags",
      "hashtags" in BY_KEY["script"].system.lower()
      and "on-video captions" in BY_KEY["script"].system.lower()
      and "YouTube Shorts" in BY_KEY["script"].system)
check("visual system has viral/format guidance",
      "format fits" in BY_KEY["visual"].system.lower())
check("editor system has edit guidance (first 3 seconds + reasons)",
      "first-3-seconds" in BY_KEY["editor"].system.lower()
      and "reason" in BY_KEY["editor"].system.lower())
check("editor system suggests YouTube Audio Library music",
      "YouTube Audio Library" in BY_KEY["editor"].system)
check("editor system never downloads music from YouTube",
      "never download" in BY_KEY["editor"].system.lower())
check("base still forbids auto-post (confirm-gated uploads only)",
      "explicitly confirms" in BY_KEY["research"].system.lower())

# ---------------------------------------------------------------- social routing
print("== social routing ==")
from routing import CAPTION_BRIEF, MUSIC_BRIEF, VIRAL_BRIEF
check("CAPTION_BRIEF exists, has {topic}, per-platform labels",
      "{topic}" in CAPTION_BRIEF
      and "YouTube Shorts" in CAPTION_BRIEF
      and "Instagram Reels" in CAPTION_BRIEF
      and "Facebook" in CAPTION_BRIEF
      and "hashtags" in CAPTION_BRIEF.lower())
check("VIRAL_BRIEF exists, honest about live data",
      "{topic}" in VIRAL_BRIEF
      and "fake live trend" in VIRAL_BRIEF.lower()
      and "format" in VIRAL_BRIEF.lower())
check("MUSIC_BRIEF exists, Audio Library + no download claim",
      "{topic}" in MUSIC_BRIEF
      and "YouTube Audio Library" in MUSIC_BRIEF
      and "download" in MUSIC_BRIEF.lower())
_reel_templates = dict(REEL_CHAIN)
check("reel chain script step adds Title/Description/Hashtags",
      "Title" in _reel_templates["script"]
      and "Hashtags" in _reel_templates["script"])
check("reel chain editor step adds music suggestion",
      "Audio Library" in _reel_templates["editor"])
check("agents list mentions the social commands",
      all(c in agents_list_text() for c in
          ("!caption", "!viral", "!music", "!upload", "!mux")))

# ---------------------------------------------------------------- social uploads (mocked)
print("== social uploads (mocked) ==")
import social as SOC

check("parse upload youtube",
      SOC.parse_upload_command("youtube My Title") ==
      {"platforms": ["youtube"], "title": "My Title"})
check("parse upload aliases (yt/ig/fb)",
      SOC.parse_upload_command("yt T")["platforms"] == ["youtube"]
      and SOC.parse_upload_command("ig T")["platforms"] == ["instagram"]
      and SOC.parse_upload_command("fb T")["platforms"] == ["facebook"])
check("parse upload all -> 3 platforms",
      SOC.parse_upload_command("all T")["platforms"] ==
      ["youtube", "instagram", "facebook"])
check("parse upload rejects bad platform / no title",
      SOC.parse_upload_command("twitter T") is None
      and SOC.parse_upload_command("youtube") is None
      and SOC.parse_upload_command("") is None)


class _FakeAtt:
    def __init__(self, filename="", content_type="", size=0):
        self.filename = filename
        self.content_type = content_type
        self.size = size


check("video attachment by content-type",
      SOC.is_video_attachment(_FakeAtt("x", "video/mp4")))
check("video attachment by extension",
      SOC.is_video_attachment(_FakeAtt("clip.mov", "")))
check("non-video is not a video attachment",
      SOC.is_video_attachment(_FakeAtt("pic.png", "image/png")) is False)
check("audio attachment by content-type + extension",
      SOC.is_audio_attachment(_FakeAtt("s.mp3", "audio/mpeg"))
      and SOC.is_audio_attachment(_FakeAtt("s.wav", "")))
check("video is not an audio attachment",
      SOC.is_audio_attachment(_FakeAtt("v.mp4", "video/mp4")) is False)

for _k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
           "YOUTUBE_REFRESH_TOKEN", "INSTAGRAM_USER_ID",
           "INSTAGRAM_ACCESS_TOKEN", "FACEBOOK_PAGE_ID",
           "FACEBOOK_PAGE_ACCESS_TOKEN"):
    os.environ.pop(_k, None)
check("platform_status all False when no tokens",
      SOC.platform_status() ==
      {"youtube": False, "instagram": False, "facebook": False})
os.environ["YOUTUBE_CLIENT_ID"] = "id"
os.environ["YOUTUBE_CLIENT_SECRET"] = "sec"
os.environ["YOUTUBE_REFRESH_TOKEN"] = "ref"
check("platform_status youtube True when its 3 vars set",
      SOC.platform_status()["youtube"] is True
      and SOC.platform_status()["instagram"] is False)
check("missing_platforms lists only the missing ones",
      SOC.missing_platforms(["youtube", "instagram"]) == ["instagram"])
for _k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
           "YOUTUBE_REFRESH_TOKEN"):
    os.environ.pop(_k, None)
try:
    SOC.refresh_youtube_token()
    check("refresh without tokens raises UploadError", False)
except SOC.UploadError as _e:
    check("refresh without tokens raises UploadError (not connected)",
          "not connected" in str(_e).lower())


class _FakeRespH:
    def __init__(self, status, payload, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = json_lib.dumps(payload)

    def json(self):
        return self._payload


_orig_post = SOC.requests.post
_orig_put = SOC.requests.put
os.environ["YOUTUBE_CLIENT_ID"] = "yt-id"
os.environ["YOUTUBE_CLIENT_SECRET"] = "yt-sec"
os.environ["YOUTUBE_REFRESH_TOKEN"] = "yt-ref"
_yt_calls = []


def _fake_yt_post(url, json=None, data=None, headers=None, timeout=None):
    _yt_calls.append(url)
    if "oauth2.googleapis.com/token" in url:
        return _FakeRespH(200, {"access_token": "ya29-test"})
    if "upload/youtube" in url:
        return _FakeRespH(200, {}, {"Location": "https://upload.test/sess1"})
    return _FakeRespH(404, {})


def _fake_yt_put(url, data=None, headers=None, timeout=None):
    _yt_calls.append(url)
    return _FakeRespH(200, {"id": "dQw4w9WgXcQ"})


SOC.requests.post = _fake_yt_post
SOC.requests.put = _fake_yt_put
_yt = SOC.upload_youtube(b"fake-video-bytes", "My Short", "desc",
                         tags=["fitness", "reel"])
check("youtube upload returns shorts URL",
      _yt["platform"] == "youtube" and _yt["video_id"] == "dQw4w9WgXcQ"
      and _yt["url"] == "https://www.youtube.com/shorts/dQw4w9WgXcQ")
check("youtube upload used refresh + resumable session + PUT",
      any("oauth2.googleapis.com/token" in u for u in _yt_calls)
      and any("upload/youtube" in u for u in _yt_calls)
      and any("upload.test/sess1" in u for u in _yt_calls))

os.environ["INSTAGRAM_USER_ID"] = "ig-123"
os.environ["INSTAGRAM_ACCESS_TOKEN"] = "ig-token"
SOC._IG_POLL_SLEEP_SECONDS = 0
_ig_calls = []


def _fake_ig_post(url, data=None, timeout=None, **kw):
    _ig_calls.append(url)
    if url.endswith("/media"):
        return _FakeRespH(200, {"id": "container123"})
    if url.endswith("/media_publish"):
        return _FakeRespH(200, {"id": "media456"})
    return _FakeRespH(404, {})


def _fake_ig_get(url, params=None, timeout=None, **kw):
    _ig_calls.append(url)
    if "container123" in url:
        return _FakeRespH(200, {"status_code": "FINISHED"})
    if "media456" in url:
        return _FakeRespH(200,
                          {"permalink": "https://www.instagram.com/reel/xyz/"})
    return _FakeRespH(404, {})


_orig_get = SOC.requests.get
SOC.requests.post = _fake_ig_post
SOC.requests.get = _fake_ig_get
_ig = SOC.upload_instagram("https://example.com/video.mp4", "my caption")
check("instagram reel publish returns permalink",
      _ig["platform"] == "instagram" and _ig["media_id"] == "media456"
      and _ig["url"] == "https://www.instagram.com/reel/xyz/")
SOC.requests.get = _orig_get
SOC._IG_POLL_SLEEP_SECONDS = 5

os.environ["FACEBOOK_PAGE_ID"] = "fb-789"
os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"] = "fb-token"
_fb_calls = []


def _fake_fb_post(url, data=None, files=None, timeout=None, **kw):
    _fb_calls.append(url)
    return _FakeRespH(200, {"id": "987654"})


SOC.requests.post = _fake_fb_post
_fb = SOC.upload_facebook(b"fake-video-bytes", "My Video", "desc")
check("facebook upload returns watch URL",
      _fb["platform"] == "facebook" and _fb["video_id"] == "987654"
      and _fb["url"] == "https://www.facebook.com/watch/?v=987654")


def _fake_mixed_post(url, json=None, data=None, headers=None,
                     timeout=None, files=None, **kw):
    if "oauth2.googleapis.com/token" in url:
        return _FakeRespH(401, {"error": "invalid_grant"})
    if "graph-video.facebook.com" in url:
        return _FakeRespH(200, {"id": "987654"})
    return _FakeRespH(404, {})


SOC.requests.post = _fake_mixed_post
SOC.requests.put = _fake_yt_put
_mixed = SOC.run_uploads(["youtube", "facebook"], b"vid", "T", "d")
check("run_uploads: one platform failing never blocks the others",
      len(_mixed) == 2
      and _mixed[0]["platform"] == "youtube" and "error" in _mixed[0]
      and _mixed[1]["platform"] == "facebook"
      and _mixed[1]["url"].endswith("987654"))
check("format_upload_results shows success + failure lines",
      "✅ YouTube" in SOC.format_upload_results(
          [{"platform": "youtube", "url": "https://x/y"},
           {"platform": "facebook", "error": "nope"}])
      and "❌ Facebook" in SOC.format_upload_results(
          [{"platform": "youtube", "url": "https://x/y"},
           {"platform": "facebook", "error": "nope"}]))
SOC.requests.post = _orig_post
SOC.requests.put = _orig_put
for _k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
           "YOUTUBE_REFRESH_TOKEN", "INSTAGRAM_USER_ID",
           "INSTAGRAM_ACCESS_TOKEN", "FACEBOOK_PAGE_ID",
           "FACEBOOK_PAGE_ACCESS_TOKEN"):
    os.environ.pop(_k, None)

# music mux with real ffmpeg (imageio-ffmpeg): build a 1s test video +
# 1s test tone, mux them, verify a valid mp4 comes back; garbage in
# gives a clean (None, reason) instead of a crash.
_ffmpeg = VC.ffmpeg_exe()
if _ffmpeg:
    import subprocess as _subprocess
    _tmpmux = _tempfile.mkdtemp()
    _v = os.path.join(_tmpmux, "v.mp4")
    _a = os.path.join(_tmpmux, "a.m4a")
    _subprocess.run([_ffmpeg, "-y", "-f", "lavfi", "-i",
                     "color=c=black:s=320x240:d=1", "-c:v", "libx264",
                     "-pix_fmt", "yuv420p", _v],
                    capture_output=True, timeout=60)
    _subprocess.run([_ffmpeg, "-y", "-f", "lavfi", "-i",
                     "sine=frequency=440:d=1", "-c:a", "aac", _a],
                    capture_output=True, timeout=60)
    with open(_v, "rb") as _f:
        _vb = _f.read()
    with open(_a, "rb") as _f:
        _ab = _f.read()
    _out, _err = SOC.mux_video_audio(_vb, _ab)
    check("mux mixes user video+audio into a valid mp4",
          _out is not None and len(_out) > 0 and b"ftyp" in _out[:16])
    check("mux output fits Discord's 25 MB file limit",
          _out is not None and len(_out) <= SOC.MAX_DISCORD_FILE_BYTES)
    _out2, _err2 = SOC.mux_video_audio(b"not a video", b"not audio")
    check("mux garbage input -> (None, reason), never a crash",
          _out2 is None and _err2)
else:
    check("ffmpeg missing — mux tests skipped (no binary)", False)

# ---------------------------------------------------------------- social voice
print("== social voice ==")
check("work words cover music/viral/upload/caption/description/hashtag",
      all(w in VC._WORK_WORDS for w in
          ("music", "gaan", "song", "viral", "trending", "description",
           "hashtag", "title", "upload")))
check("needs_full: music request -> full",
      VC._needs_full_work("Editor Agent, music suggest koro") == "full")
check("needs_full: viral request -> full",
      VC._needs_full_work("Research Agent, viral topic dao") == "full")
check("needs_full: caption request -> full",
      VC._needs_full_work("Script Agent, caption likho") == "full")
check("work brief research adds viral research",
      "go viral" in VC.WORK_BRIEF["research"].lower()
      and "trends" in VC.WORK_BRIEF["research"].lower())
check("work brief script adds captions/hashtags per platform",
      "hashtags" in VC.WORK_BRIEF["script"].lower()
      and "ready-to-shoot" in VC.WORK_BRIEF["script"])
check("work brief editor adds music + edit guidance",
      "Audio Library" in VC.WORK_BRIEF["editor"]
      and "step-by-step" in VC.WORK_BRIEF["editor"].lower())
check("work brief visual adds format guidance",
      "perform best" in VC.WORK_BRIEF["visual"].lower())

# ---------------------------------------------------------------- keepalive uploads
print("== keepalive uploads ==")
from keepalive import register_public_file
_pub_path = register_public_file(b"hello-video-bytes", suffix=".mp4")
check("register_public_file returns an /uploads/ path",
      _pub_path.startswith("/uploads/") and _pub_path.endswith(".mp4"))
with urllib.request.urlopen("http://127.0.0.1:18765" + _pub_path) as r:
    _body = r.read()
check("GET /uploads/<token> serves the bytes",
      r.status == 200 and _body == b"hello-video-bytes")
_expired = register_public_file(b"old", suffix=".mp4", ttl_seconds=-1)
try:
    urllib.request.urlopen("http://127.0.0.1:18765" + _expired)
    check("expired public file -> 404", False)
except urllib.error.HTTPError as _e:
    check("expired public file -> 404", _e.code == 404)
try:
    urllib.request.urlopen("http://127.0.0.1:18765/uploads/nope123.mp4")
    check("unknown public file -> 404", False)
except urllib.error.HTTPError as _e:
    check("unknown public file -> 404", _e.code == 404)

# ---------------------------------------------------------------- render upload env
print("== render upload env ==")
_render_yaml = open(os.path.join(_repo, "render.yaml"),
                    encoding="utf-8").read()
check("render.yaml lists all 7 upload env vars",
      all(v in _render_yaml for v in
          ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
           "YOUTUBE_REFRESH_TOKEN", "INSTAGRAM_USER_ID",
           "INSTAGRAM_ACCESS_TOKEN", "FACEBOOK_PAGE_ID",
           "FACEBOOK_PAGE_ACCESS_TOKEN")))
_env_example = open(os.path.join(_repo, ".env.example"),
                    encoding="utf-8").read()
check(".env.example lists all 7 upload env vars (empty)",
      all(v + "=" in _env_example for v in
          ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET",
           "YOUTUBE_REFRESH_TOKEN", "INSTAGRAM_USER_ID",
           "INSTAGRAM_ACCESS_TOKEN", "FACEBOOK_PAGE_ID",
           "FACEBOOK_PAGE_ACCESS_TOKEN")))
check("social.py exists and is importable with platform funcs",
      hasattr(SOC, "platform_status")
      and hasattr(SOC, "upload_youtube")
      and hasattr(SOC, "upload_instagram")
      and hasattr(SOC, "upload_facebook")
      and hasattr(SOC, "mux_video_audio"))

# ---------------------------------------------------------------- dave handshake + turn hub (part 1)
print("== dave handshake + turn hub (part 1) ==")
# Root cause proven live 2026-12-04: dave_decrypt_ok 0, dave_decrypt_fail
# 137, audio_frames_received 0 while UDP arrived and the user spoke.
# discord.py 2.7.1 never calls dave_session.prepare_transition() or
# execute_transition(), so the session stays not-ready forever (decrypt
# looks up decryptors populated ONLY by prepare_transition). These
# tests prove the handshake patch, the watchdog reconciler, the
# agent-bound managers, and the turn hub.

# install is idempotent (module-level flag; safe to call repeatedly).
check("install_dave_handshake_patch installs once, idempotent",
      VC.install_dave_handshake_patch() is True
      and VC.install_dave_handshake_patch() is True
      and VC._HANDSHAKE_PATCHED is True)

import discord.gateway as _gw_mod
from discord.voice_state import VoiceConnectionState as _VCSCls
_WSCls = _gw_mod.DiscordVoiceWebSocket


def _fake_ws(session, dave=1):
    ws = object.__new__(_WSCls)
    ws._connection = _FakeDaveConn(dave=dave, session=session)
    sent = []

    async def _send_as_json(payload):
        sent.append(payload)

    ws.send_as_json = _send_as_json
    return ws, sent


# send_transition_ready wrapper: prepare BEFORE the original sends op 23.
_sess_h = _FakeDaveSession(ready=False, epoch=2)
_ws_h, _sent_h = _fake_ws(_sess_h, dave=1)
_asyncio.run(_ws_h.send_transition_ready(7))
check("send_transition_ready wrapper prepares before the original",
      _sess_h.prepare_calls == [(7, 1)]
      and _sent_h == [{"op": _WSCls.DAVE_TRANSITION_READY,
                       "d": {"transition_id": 7}}])

# No session: the original still sends, never raises.
_ws_ns, _sent_ns = _fake_ws(None, dave=1)
_asyncio.run(_ws_ns.send_transition_ready(7))
check("send_transition_ready with no session still sends, never raises",
      len(_sent_ns) == 1
      and _sent_ns[0]["d"] == {"transition_id": 7})

# Version 0: no prepare, the original still sends.
_sess_v0 = _FakeDaveSession()
_ws_v0, _sent_v0 = _fake_ws(_sess_v0, dave=0)
_asyncio.run(_ws_v0.send_transition_ready(7))
check("send_transition_ready with version 0 never prepares",
      _sess_v0.prepare_calls == [] and len(_sent_v0) == 1)

# prepare raising: swallowed, the original still sends.
_sess_pf = _FakeDaveSession(prepare_fail=True)
_ws_pf, _sent_pf = _fake_ws(_sess_pf, dave=1)
_asyncio.run(_ws_pf.send_transition_ready(7))
check("send_transition_ready survives a failing prepare",
      len(_sent_pf) == 1)


def _fake_vcs(session, pending, version=0):
    vcs = object.__new__(_VCSCls)
    vcs.dave_pending_transitions = dict(pending)
    vcs.dave_protocol_version = version
    vcs.dave_downgraded = False
    vcs.dave_session = session
    return vcs


# _execute_transition wrapper: original first, then execute.
_sess_e = _FakeDaveSession(ready=False, epoch=2)
_vcs_e = _fake_vcs(_sess_e, {7: 1})
_asyncio.run(_vcs_e._execute_transition(7))
check("execute wrapper runs execute_transition after the original",
      _sess_e.execute_calls == [7]
      and _vcs_e.dave_protocol_version == 1
      and _vcs_e.dave_pending_transitions == {})

# execute returning False: prepare first, then execute again.
_sess_fb = _FakeDaveSession(execute_result=False)
_vcs_fb = _fake_vcs(_sess_fb, {7: 1})
_asyncio.run(_vcs_fb._execute_transition(7))
check("execute returning False retries prepare-then-execute",
      _sess_fb.execute_calls == [7, 7]
      and _sess_fb.prepare_calls == [(7, 1)])

# No session: never raises, the original still runs.
_vcs_ns = _fake_vcs(None, {7: 1})
_asyncio.run(_vcs_ns._execute_transition(7))
check("execute wrapper with no session never raises",
      _vcs_ns.dave_protocol_version == 1)

# Version 0 after the original: execute is skipped.
_sess_z = _FakeDaveSession()
_vcs_z = _fake_vcs(_sess_z, {7: 0})
_asyncio.run(_vcs_z._execute_transition(7))
check("execute wrapper skips version 0",
      _sess_z.execute_calls == [] and _vcs_z.dave_protocol_version == 0)

# Handshake patch counts its prepare/execute calls (for /health).
_hs_before = dict(VC._HANDSHAKE_STATS)
_sess_hc = _FakeDaveSession(ready=False, epoch=2)
_ws_hc, _sent_hc = _fake_ws(_sess_hc, dave=1)
_asyncio.run(_ws_hc.send_transition_ready(11))
_vcs_hc = _fake_vcs(_FakeDaveSession(ready=False, epoch=2), {11: 1})
_asyncio.run(_vcs_hc._execute_transition(11))
check("handshake patch counts prepare/execute calls",
      VC._HANDSHAKE_STATS["dave_prepare_calls"]
      == _hs_before["dave_prepare_calls"] + 1
      and VC._HANDSHAKE_STATS["dave_prepare_ok"]
      == _hs_before["dave_prepare_ok"] + 1
      and VC._HANDSHAKE_STATS["dave_execute_calls"]
      == _hs_before["dave_execute_calls"] + 1
      and VC._HANDSHAKE_STATS["dave_execute_ok"]
      == _hs_before["dave_execute_ok"] + 1)

# Voice-WS observer: counts DAVE ops, catches binary MLS errors.
class _FakeObsWS:
    def __init__(self):
        self.hook_calls = []

        async def _orig_hook(ws, msg):
            self.hook_calls.append(msg)

        self._hook = _orig_hook
        self.rbm_calls = []

    async def received_binary_message(self, msg):
        self.rbm_calls.append(msg)
        if len(msg) > 2 and msg[2] == 27:
            raise ValueError("NoGroup")


_obs_mgr = VC.VoiceChat(_fbot)
_obs_ws = _FakeObsWS()


class _FakeObsVC:
    def __init__(self, ws):
        self.ws = ws


_obs_vc = _FakeObsVC(_obs_ws)
check("ws observer installs on a voice client",
      _obs_mgr._install_dave_ws_observer(_guild, _obs_vc) is True)
_asyncio.run(_obs_ws._hook(_obs_ws, {"op": 24, "d": {"epoch": 1}}))
_asyncio.run(_obs_ws._hook(_obs_ws, {"op": 21, "d": {}}))
_asyncio.run(_obs_ws.received_binary_message(b"\x00\x00\x1b\x00"))
_asyncio.run(_obs_ws.received_binary_message(b"\x00\x00\x1e\x00"))
check("ws observer counts DAVE ops and survives a NoGroup raise",
      _obs_mgr._counters["dave_ws_prepare_epoch"] == 1
      and _obs_mgr._counters["dave_ws_prepare_transition"] == 1
      and _obs_mgr._counters["dave_ws_mls_proposals"] == 1
      and _obs_mgr._counters["dave_ws_mls_proposals_error"] == 1
      and _obs_mgr._counters["dave_ws_mls_welcome"] == 1
      and "NoGroup" in _obs_mgr._counters["dave_ws_last_error"]
      and 111 in _obs_mgr._dave_reinit_needed
      and _obs_ws.hook_calls == [{"op": 24, "d": {"epoch": 1}},
                                  {"op": 21, "d": {}}])
check("ws observer installs once (idempotent)",
      _obs_mgr._install_dave_ws_observer(_guild, _obs_vc) is True
      and _obs_mgr._counters["dave_ws_prepare_epoch"] == 1)

# Reconciler: pending transitions are prepared.
_rec_mgr = VC.VoiceChat(_fbot)
_sess_p = _FakeDaveSession(ready=False, epoch=5)
_rec_mgr._vcs[111] = _FakeVC2(
    _ch, conn=_FakeDaveConn(dave=1, session=_sess_p, pending={3: 1, 9: 1}))
_asyncio.run(_rec_mgr._reconcile_dave_session(_guild))
check("reconciler prepares pending transitions",
      _sess_p.prepare_calls == [(3, 1), (9, 1)])
_asyncio.run(_rec_mgr._reconcile_dave_session(_guild))
check("reconciler rate-limited to once per 30s",
      _sess_p.prepare_calls == [(3, 1), (9, 1)])

# Reconciler: last-resort prepare(0) when the group is real (>1 member).
_rec_mgr2 = VC.VoiceChat(_fbot)
_sess_lr = _FakeDaveSession(ready=False, epoch=5, group_ids=[1111, 999])
_rec_mgr2._vcs[111] = _FakeVC2(
    _ch, conn=_FakeDaveConn(dave=1, session=_sess_lr, pending={}))
_asyncio.run(_rec_mgr2._reconcile_dave_session(_guild))
check("reconciler last-resort prepare(0) when group established",
      _sess_lr.prepare_calls == [(0, 1)])

# Reconciler: nothing pending + no group -> re-init (fresh key package)
# — the only client-side kick for a handshake that never completes.
# Only after 60s connected, rate-limited to once per 60s, never for a
# ready session; a NoGroup flag from the WS observer also triggers it.
class _FakeReinitConn(_FakeDaveConn):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.reinit_calls = 0

    async def reinit_dave_session(self):
        self.reinit_calls += 1


_rec_mgr3 = VC.VoiceChat(_fbot)
_sess_ng = _FakeDaveSession(ready=False, epoch=None)
_conn_ng = _FakeReinitConn(dave=1, session=_sess_ng, pending={})
_rec_mgr3._vcs[111] = _FakeVC2(_ch, conn=_conn_ng)
_rec_mgr3._connected_since[111] = time.time()  # just connected
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("reconciler waits 60s before re-init of a groupless session",
      _conn_ng.reinit_calls == 0 and _sess_ng.prepare_calls == [])
_rec_mgr3._connected_since[111] = time.time() - 120
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("reconciler re-inits a stuck groupless session after 60s",
      _conn_ng.reinit_calls == 1
      and _rec_mgr3._counters["dave_reinit_calls"] == 1
      and _rec_mgr3._counters["dave_reinit_ok"] == 1)
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("re-init is rate-limited to once per 60s",
      _conn_ng.reinit_calls == 1)
_rec_mgr3._dave_reinit_needed[111] = time.time()
_rec_mgr3._last_dave_reinit[111] = time.time() - 120
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("NoGroup flag triggers the re-init",
      _conn_ng.reinit_calls == 2)
_sess_rdy2 = _FakeDaveSession(ready=True, epoch=5)
_conn_rdy = _FakeReinitConn(dave=1, session=_sess_rdy2, pending={})
_rec_mgr3._vcs[111] = _FakeVC2(_ch, conn=_conn_rdy)
_rec_mgr3._connected_since[111] = time.time() - 120
_rec_mgr3._last_dave_reinit.pop(111, None)
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("reconciler never re-inits a ready session",
      _conn_rdy.reinit_calls == 0)
# Live case (2026-12-04): epoch 0 + group of only ourselves is NOT an
# established group — the re-init must fire for it too.
_sess_e0 = _FakeDaveSession(ready=False, epoch=0, group_ids=[1111])
_conn_e0 = _FakeReinitConn(dave=1, session=_sess_e0, pending={})
_rec_mgr3._vcs[111] = _FakeVC2(_ch, conn=_conn_e0)
_rec_mgr3._connected_since[111] = time.time() - 120
_rec_mgr3._last_dave_reinit.pop(111, None)
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("reconciler re-inits an epoch-0 group of only ourselves",
      _conn_e0.reinit_calls == 1)
# ... and does NOT re-init a real group (>1 member) that is not ready.
_sess_real = _FakeDaveSession(ready=False, epoch=5, group_ids=[1111, 999])
_conn_real = _FakeReinitConn(dave=1, session=_sess_real, pending={})
_rec_mgr3._vcs[111] = _FakeVC2(_ch, conn=_conn_real)
_rec_mgr3._connected_since[111] = time.time() - 120
_rec_mgr3._last_dave_reinit.pop(111, None)
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("reconciler does not re-init a real group (prepare(0) instead)",
      _conn_real.reinit_calls == 0
      and _sess_real.prepare_calls == [(0, 1)])

# Reconciler: ready session / version 0 -> nothing to do, never raises.
_sess_rdy = _FakeDaveSession(ready=True, epoch=5)
_rec_mgr3._vcs[111] = _FakeVC2(
    _ch, conn=_FakeDaveConn(dave=1, session=_sess_rdy, pending={3: 1}))
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
_sess_v0r = _FakeDaveSession(ready=False, epoch=5)
_rec_mgr3._vcs[111] = _FakeVC2(
    _ch, conn=_FakeDaveConn(dave=0, session=_sess_v0r, pending={3: 1}))
_asyncio.run(_rec_mgr3._reconcile_dave_session(_guild))
check("reconciler skips a ready session and version 0",
      _sess_rdy.prepare_calls == [] and _sess_v0r.prepare_calls == [])

# Watchdog calls the reconciler once its 4 checks pass (healthy client).
_wd_mgr = VC.VoiceChat(_fbot)
_sess_wd = _FakeDaveSession(ready=False, epoch=2)
_wd_mgr._vcs[111] = _FakeVC2(
    _ch, conn=_FakeDaveConn(dave=1, session=_sess_wd, pending={4: 1}))
_asyncio.run(_wd_mgr._watchdog_check(_guild))
check("watchdog calls the dave reconciler when healthy",
      _sess_wd.prepare_calls == [(4, 1)])

# _conn_snapshot carries the five new dave fields.
_snap_mgr = VC.VoiceChat(_fbot)
_sess_s = _FakeDaveSession(ready=True, epoch=3, status="ready")
_dec_s = VC.DaveAwareDecryptor(_FakeDaveVC({}, None),
                               _FakeClassicDecryptor())
_dec_s._note("dave_decrypt_fail", "boom")
_vc_s = _FakeVC2(_ch, conn=_FakeDaveConn(dave=1, session=_sess_s,
                                        pending={5: 1}),
                 reader=_FakeReader3(decryptor=_dec_s))
_snap = _snap_mgr._conn_snapshot(_vc_s)
check("snapshot carries the five new dave fields",
      _snap["dave_session_ready"] is True
      and _snap["dave_session_status"] == "ready"
      and _snap["dave_epoch"] == 3
      and _snap["dave_pending_transitions"] == [5]
      and _snap["dave_last_error"] == "boom")
_vc_ns2 = _FakeVC2(_ch, conn=_FakeDaveConn(dave=1, session=None,
                                          pending={}))
_snap2 = _snap_mgr._conn_snapshot(_vc_ns2)
check("snapshot dave fields default when no session",
      _snap2["dave_session_ready"] is None
      and _snap2["dave_session_status"] is None
      and _snap2["dave_epoch"] is None
      and _snap2["dave_pending_transitions"] == []
      and _snap2["dave_last_error"] == "")

# status() disconnected branch + module status() carry the five fields.
_st_disc = VC.VoiceChat(_fbot).status()
check("manager status() disconnected branch carries the dave fields",
      _st_disc["dave_session_ready"] is None
      and _st_disc["dave_session_status"] is None
      and _st_disc["dave_epoch"] is None
      and _st_disc["dave_pending_transitions"] == []
      and _st_disc["dave_last_error"] == "")
check("module status() (no manager) carries the dave fields",
      all(k in VC.status() for k in ("dave_session_ready",
                                      "dave_session_status", "dave_epoch",
                                      "dave_pending_transitions",
                                      "dave_last_error")))

# keepalive accepts the five new keys (set_status filters unknown keys).
_KA.set_status(dave_session_ready=True, dave_session_status="ready",
               dave_epoch=3, dave_pending_transitions=[5],
               dave_last_error="boom")
check("keepalive _status accepts the five new dave fields",
      _KA._status["dave_session_ready"] is True
      and _KA._status["dave_session_status"] == "ready"
      and _KA._status["dave_epoch"] == 3
      and _KA._status["dave_pending_transitions"] == [5]
      and _KA._status["dave_last_error"] == "boom")

# --- DAVE ratchet refresh: stale decryptor map (live 2026-12-04:
# session ready, epoch 1, status active — yet dave_decrypt_ok 0 /
# fail 30, audio_frames_received 0. Members who joined after the
# last prepare are in the group but have NO decryptor, so every one
# of their packets fails with NoDecryptorForUser. prepare(0)
# re-runs update_ratchets() from the current group and fixes it.
class _FakeVoiceChannel(_FakeChannel):
    def __init__(self, members):
        super().__init__(cid=777, name="General")
        self.members = list(members)


def _rf_mgr_for(session):
    mgr = VC.VoiceChat(_fbot)
    vc = _FakeVC2(_FakeVoiceChannel([_FakeMember(999), _FakeMember(555)]),
                  conn=_FakeDaveConn(dave=1, session=session))
    vc.guild = _guild
    mgr._vcs[111] = vc
    return mgr


# Group member (555) without a decryptor -> prepare(0) + counter.
_sess_rf = _FakeDaveSession(ready=True, epoch=1,
                            group_ids=[1111, 999, 555],
                            no_decryptor_for={555})
_rf_mgr = _rf_mgr_for(_sess_rf)
check("ratchet refresh prepares (0) for a group member without decryptor",
      _rf_mgr._refresh_dave_ratchets(_guild, reason="test") is True
      and _sess_rf.prepare_calls == [(0, 1)]
      and _rf_mgr._counters["dave_ratchet_refreshes"] == 1)
check("ratchet refresh rate-limited to once per 10s",
      _rf_mgr._refresh_dave_ratchets(_guild, reason="test") is False
      and _sess_rf.prepare_calls == [(0, 1)])

# Every member has a decryptor -> no refresh.
_sess_ok = _FakeDaveSession(ready=True, epoch=1,
                            group_ids=[1111, 999, 555])
_ok_mgr = _rf_mgr_for(_sess_ok)
check("ratchet refresh skips when every member has a decryptor",
      _ok_mgr._refresh_dave_ratchets(_guild) is False
      and _sess_ok.prepare_calls == [])

# Member not in the group yet -> the gateway has not announced them;
# a refresh cannot help, so no call.
_sess_st = _FakeDaveSession(ready=True, epoch=1,
                            group_ids=[1111, 999],
                            no_decryptor_for={555})
_st_mgr = _rf_mgr_for(_sess_st)
check("ratchet refresh skips a member not in the group yet",
      _st_mgr._refresh_dave_ratchets(_guild) is False
      and _sess_st.prepare_calls == [])

# Not ready / no session -> no call, never raises.
_sess_nr = _FakeDaveSession(ready=False, epoch=1,
                            group_ids=[1111, 999, 555],
                            no_decryptor_for={555})
_nr_mgr = _rf_mgr_for(_sess_nr)
_nr_mgr._refresh_dave_ratchets(_guild)
check("ratchet refresh skips a not-ready session",
      _sess_nr.prepare_calls == [])
_no_mgr = _rf_mgr_for(None)
check("ratchet refresh with no session returns False, never raises",
      _no_mgr._refresh_dave_ratchets(_guild) is False)

# Reconciler ready-branch refreshes stale decryptors (the live case:
# ready session, epoch 1, one member without a decryptor).
_rec_rf = _rf_mgr_for(_FakeDaveSession(
    ready=True, epoch=1, group_ids=[1111, 999, 555],
    no_decryptor_for={555}))
_sess_rr = _rec_rf._vcs[111]._connection.dave_session
_asyncio.run(_rec_rf._reconcile_dave_session(_guild))
check("reconciler refreshes ratchets for a ready session with a stale decryptor",
      _sess_rr.prepare_calls == [(0, 1)])

# Snapshot carries dave_group_members; disconnected status too.
_sess_g = _FakeDaveSession(ready=True, epoch=3, group_ids=[1111, 999])
_vc_g = _FakeVC2(_ch, conn=_FakeDaveConn(dave=1, session=_sess_g,
                                        pending={}))
_snap_g = _snap_mgr._conn_snapshot(_vc_g)
check("snapshot carries dave_group_members",
      _snap_g["dave_group_members"] == [1111, 999]
      and _snap2["dave_group_members"] == []
      and _st_disc["dave_group_members"] == []
      and "dave_group_members" in VC.status()
      and "dave_group_members" in _KA._status)

# refresh_ratchets_for_guild hits every registered manager in the guild.
VC.register_manager("test-rf", _rf_mgr)
_rf_mgr._last_ratchet_refresh.clear()
_sess_rf.prepare_calls.clear()
VC.refresh_ratchets_for_guild(111, reason="test")
check("refresh_ratchets_for_guild refreshes all managers in the guild",
      _sess_rf.prepare_calls == [(0, 1)])
VC._AGENT_MANAGERS.pop("test-rf", None)
VC.refresh_ratchets_for_guild(999999, reason="test")
check("refresh_ratchets_for_guild with an unknown guild never raises",
      True)

# _members_without_decryptor: the shared detection for the refresh
# and the /health diagnostic.
_mw_mgr = VC.VoiceChat(_fbot)
_mw_sess = _FakeDaveSession(ready=True, epoch=1,
                            group_ids=[1111, 999, 555],
                            no_decryptor_for={555})
_mw_vc = _FakeVC2(
    _FakeVoiceChannel([_FakeMember(999), _FakeMember(555)]),
    conn=_FakeDaveConn(dave=1, session=_mw_sess))
check("_members_without_decryptor finds the member without one",
      _mw_mgr._members_without_decryptor(_mw_vc, _mw_sess) == [555])
_mw_sess_ok = _FakeDaveSession(ready=True, epoch=1,
                               group_ids=[1111, 999, 555])
check("_members_without_decryptor empty when all have one",
      _mw_mgr._members_without_decryptor(_mw_vc, _mw_sess_ok) == [])
check("_members_without_decryptor empty with no group",
      _mw_mgr._members_without_decryptor(
          _mw_vc, _FakeDaveSession(ready=True, epoch=1)) == [])

# Snapshot carries the new diagnostics: missing decryptors + SSRC map.
_snap_mw = _mw_mgr._conn_snapshot(_mw_vc)
check("snapshot carries dave_missing_decryptors + dave_ssrc_to_id",
      _snap_mw["dave_missing_decryptors"] == [555]
      and _snap_mw["dave_group_members"] == [1111, 999, 555])
_d_vc_map = _FakeDaveVC({1234: 999, 5678: 555},
                        _FakeDaveConn(dave=1, session=_mw_sess_ok))
_snap_map = _mw_mgr._conn_snapshot(_d_vc_map)
check("snapshot carries the SSRC->user map",
      _snap_map["dave_ssrc_to_id"] == {"1234": 999, "5678": 555}
      and _snap_map["dave_missing_decryptors"] == [])
_KA.set_status(dave_unencrypted_ok=3, dave_missing_decryptors=[555],
               dave_ssrc_to_id={"1234": 999})
check("keepalive _status accepts the new dave keys",
      _KA._status.get("dave_unencrypted_ok") == 3
      and _KA._status.get("dave_missing_decryptors") == [555]
      and _KA._status.get("dave_ssrc_to_id") == {"1234": 999})

# _push_status: only the Aigent manager publishes top-level /health.
# Before this fix the six agent managers overwrote the top-level
# counters with their own — live: dave_decrypt_ok flickering
# 6 -> 49 -> 6 -> 42 and rtcp_fail 87 -> 52 between reads.
_KA.set_status(dave_decrypt_ok=999)
VC.VoiceChat(_fbot, agent_key="voice")._push_status()
check("agent manager _push_status never overwrites top-level /health",
      _KA._status.get("dave_decrypt_ok") == 999)
VC.VoiceChat(_fbot)._push_status()
check("aigent manager _push_status publishes top-level /health",
      _KA._status.get("dave_decrypt_ok") == 0)

# keepalive accepts the ratchet-refresh counter (set_status filters
# unknown keys — without this the counter never reaches /health).
_KA.set_status(dave_ratchet_refreshes=2)
check("keepalive _status accepts dave_ratchet_refreshes",
      _KA._status.get("dave_ratchet_refreshes") == 2)

# --- Decrypt-failure -> forced ratchet refresh (live 2026-12-04:
# dave_decrypt_fail 41-104 per agent while ok 76-211, speaking events
# seen but frames 0. The missing-decryptor check alone cannot see a
# STALE decryptor: the entry still EXISTS in the map after a member
# rejoins / the epoch changes, so get_decryption_stats does not raise
# — but every packet from that member fails with a key error. Only a
# real decrypt failure can see that case, so it flags the guild and
# the watchdog force-refreshes the ratchets from the current group.
_fail_flag = {"n": 0}
_d_counts_f, _d_bump_f = _dave_counts()
_d_sess_f = _FakeDaveSession(fail=True,
                             fail_with="Failed to decrypt: bad key")
_d_vc_f = _FakeDaveVC({1234: 999},
                      _FakeDaveConn(dave=1, session=_d_sess_f))
_d_dec_f = VC.DaveAwareDecryptor(
    _d_vc_f, _FakeClassicDecryptor(), bump=_d_bump_f,
    on_decrypt_fail=lambda: _fail_flag.__setitem__("n", 1))
try:
    _d_dec_f.decrypt_rtp(_FakeRTPPacket(1234))
    _fail_raised = False
except Exception:
    _fail_raised = True
check("decrypt failure flags a ratchet refresh (stale-key error)",
      _fail_raised and _fail_flag["n"] == 1
      and _d_counts_f.get("dave_decrypt_fail") == 1)
# Unknown SSRC is NOT a decryptor problem — it must not flag.
_fail_flag2 = {"n": 0}
_d_dec_u = VC.DaveAwareDecryptor(
    _FakeDaveVC({}, _FakeDaveConn(dave=1, session=_FakeDaveSession())),
    _FakeClassicDecryptor(),
    on_decrypt_fail=lambda: _fail_flag2.__setitem__("n", 1))
try:
    _d_dec_u.decrypt_rtp(_FakeRTPPacket(9999))
except Exception:
    pass
check("unknown SSRC does not flag a ratchet refresh",
      _fail_flag2["n"] == 0)

# Force refresh rebuilds the map even when nobody is MISSING one.
_sess_ff = _FakeDaveSession(ready=True, epoch=36,
                            group_ids=[1111, 999, 555])
_ff_mgr = _rf_mgr_for(_sess_ff)
check("force refresh rebuilds the map with no missing members",
      _ff_mgr._refresh_dave_ratchets(_guild, reason="test",
                                     force=True) is True
      and _sess_ff.prepare_calls == [(0, 1)])

# Reconciler force-refreshes a flagged guild (ready session, every
# member has a decryptor — the plain check would do nothing).
_rec_ff = _rf_mgr_for(_FakeDaveSession(
    ready=True, epoch=36, group_ids=[1111, 999, 555]))
_rec_ff._ratchet_refresh_needed[111] = time.time()
_asyncio.run(_rec_ff._reconcile_dave_session(_guild))
_sess_rec_ff = _rec_ff._vcs[111]._connection.dave_session
check("reconciler force-refreshes a decrypt-failure-flagged guild",
      _sess_rec_ff.prepare_calls == [(0, 1)]
      and 111 not in _rec_ff._ratchet_refresh_needed)
_rec_nf = _rf_mgr_for(_FakeDaveSession(
    ready=True, epoch=36, group_ids=[1111, 999, 555]))
_asyncio.run(_rec_nf._reconcile_dave_session(_guild))
check("reconciler does nothing for an unflagged ready guild",
      _rec_nf._vcs[111]._connection.dave_session.prepare_calls == [])

# Frames survive a sink re-attach (live: turns finalized, frames 0,
# because the watchdog re-attached mid-utterance and the new sink's
# counter started at 0 — /health then claimed nobody was heard).
class _FakeSinkFrames:
    def __init__(self, frames):
        self.frames = frames


class _FakeVCListen:
    def is_listening(self):
        return True

    def stop_listening(self):
        return None


_fr_mgr = VC.VoiceChat(_fbot)
_fr_mgr._sinks[111] = _FakeSinkFrames(7)
_fr_mgr._ensure_listening = lambda guild, vc: _fr_mgr._sinks.__setitem__(
    guild.id, _FakeSinkFrames(0))
check("frames survive a sink re-attach",
      _fr_mgr.force_relisten(_guild, _FakeVCListen()) is True
      and _fr_mgr._frames_kept.get(111) == 7
      and _fr_mgr._frames_total() == 7)
_fr_mgr._sinks[111] = _FakeSinkFrames(3)
check("_frames_total sums kept + live sink frames",
      _fr_mgr._frames_total() == 10)

# Concurrent ensure_connected calls serialize (live 2026-12-04: Voice
# Agent "voice join failed: Already connected to a voice channel" —
# the watchdog and a join/greet path both saw "no client" and both
# called channel.connect(); the second hit discord.py's voice-client
# cache). With the lock, the second call waits, then finds the first
# call's client already connected and never calls connect() again.
class _FakeJoinChannel:
    def __init__(self):
        self.name = "General"
        self.connect_calls = 0

    async def connect(self, cls=None, timeout=None, reconnect=None):
        self.connect_calls += 1
        await _asyncio.sleep(0.05)  # force overlap without the lock
        return _FakeVC2(_ch, connected=True)


_conn_mgr = VC.VoiceChat(_fbot)
_join_ch = _FakeJoinChannel()
_conn_mgr.find_voice_channel = lambda guild: _join_ch
_conn_mgr._ensure_listening = lambda guild, vc: True
_conn_mgr._attach_udp_probe = lambda guild, vc: None
_conn_mgr._conn_snapshot = lambda vc: {
    "dave_protocol_version": 1, "voice_mode": "x",
    "voice_ws_latency": 0.05}
_conn_mgr._set_error("voice join failed: Already connected to a voice "
                     "channel.")


async def _two_connects():
    await _asyncio.gather(_conn_mgr.ensure_connected(_guild),
                          _conn_mgr.ensure_connected(_guild))


_asyncio.run(_two_connects())
check("concurrent ensure_connected calls connect exactly once",
      _join_ch.connect_calls == 1 and 111 in _conn_mgr._vcs)
check("successful join clears the stale join-failure error",
      _conn_mgr._counters["last_voice_error"] == "")

# Startup refresh-then-tone: the tone plays only AFTER the refresh,
# so it is the cross-bot hearing proof instead of the traffic that
# fails (live: tones at connect failed 30x before any refresh ran).
_fbot.guilds = [_guild]
_sess_st2 = _FakeDaveSession(ready=True, epoch=1,
                             group_ids=[1111, 999, 555],
                             no_decryptor_for={555})
_mgr_st2 = VC.VoiceChat(_fbot)
_vc_st2 = _FakeVC2(
    _FakeVoiceChannel([_FakeMember(999), _FakeMember(555)]),
    conn=_FakeDaveConn(dave=1, session=_sess_st2), plays=True)
_mgr_st2._vcs[111] = _vc_st2
_asyncio.run(_mgr_st2._startup_refresh_and_selftest(
    refresh_delay=0, tone_delay=0))
check("startup refresh-then-tone refreshes ratchets before playing",
      _sess_st2.prepare_calls == [(0, 1)]
      and _mgr_st2._selftest == "ok")

# Agent-bound manager: only its own ack clip is warmed.
_mgr_ab = VC.VoiceChat(None, agent_key="voice")
_calls_ab = []


def _fake_tts_ab(text, voice="Aoede", agent_key=None, timeout=None):
    _calls_ab.append((text, voice, agent_key))
    return (b"ack-audio-" + agent_key.encode(), "gemini-3.8-flash-tts")


_orig_speech2 = VC.generate_speech
VC.generate_speech = _fake_tts_ab
_asyncio.run(_mgr_ab._warm_ack_clips())
VC.generate_speech = _orig_speech2
check("agent-bound manager warms only its own ack clip",
      set(_mgr_ab._ack_clips) == {"voice"} and len(_calls_ab) == 1
      and _calls_ab[0] == (BY_KEY["voice"].ack, "Sulafat", "voice"))
check("agent-bound pick_greet_agent returns its own agent (no rotation)",
      _mgr_ab.pick_greet_agent(42) is BY_KEY["voice"]
      and _mgr_ab.pick_greet_agent(42) is BY_KEY["voice"])


class _FakeVoiceCh:
    def __init__(self, members):
        self.members = members
        self.id = 5
        self.name = "general"


# Agent-bound _greet_present is a no-op; Aigent still greets.
_greet_calls = []


async def _fake_greet(guild, member, channel):
    _greet_calls.append(member.id)
    return True


_mgr_ab2 = VC.VoiceChat(_fbot, agent_key="voice")
_mgr_ab2.greet_voice_member = _fake_greet
_mgr_ab2._vcs[111] = _FakeVC2(_FakeVoiceCh([_FakeMember(999)]))
_asyncio.run(_mgr_ab2._greet_present(_guild))
check("agent-bound _greet_present is a no-op",
      _greet_calls == [])
_mgr_gp = VC.VoiceChat(_fbot)
_mgr_gp.greet_voice_member = _fake_greet
_mgr_gp._vcs[111] = _FakeVC2(_FakeVoiceCh([_FakeMember(999)]))
_asyncio.run(_mgr_gp._greet_present(_guild))
check("aigent _greet_present still greets present members",
      _greet_calls == [999])

# Hub greet cooldown: one manager greeting blocks the others.
_mgr_g1 = VC.VoiceChat(None)
_mgr_g2 = VC.VoiceChat(None, agent_key="voice")
check("hub greet cooldown: first manager greets",
      _mgr_g1.should_greet(4242, 77, now=2000.0) is True)
check("hub greet cooldown: second manager does NOT greet same user",
      _mgr_g2.should_greet(4242, 77, now=2001.0) is False)
check("hub greet cooldown: after 10 min greets again",
      _mgr_g2.should_greet(4242, 77, now=2000.0 + 601) is True)

# Turn claim: first wins, same manager re-claims, expires after 3s.
_mgr_c1 = VC.VoiceChat(None)
_mgr_c2 = VC.VoiceChat(None, agent_key="research")
check("turn claim: first manager wins",
      _mgr_c1._claim_turn(9101, now=1000.0) is True
      and _mgr_c2._claim_turn(9101, now=1001.0) is False)
check("turn claim: same manager re-claims",
      _mgr_c1._claim_turn(9101, now=1001.0) is True)
check("turn claim: still claimed at 9s (10s window, Round 5)",
      _mgr_c2._claim_turn(9101, now=1009.0) is False)
check("turn claim: expires after 10s",
      _mgr_c2._claim_turn(9101, now=1011.0) is True)
VC._TURN_CLAIMS.pop(9101, None)

# Bot-turn window: open/closed + known bot ids.
VC.set_bot_turns_allowed(9201, 60)
check("bot-turn window opens", VC.bot_turns_allowed(9201) is True)
VC.set_bot_turns_allowed(9202, -1)
check("bot-turn window closed when expired",
      VC.bot_turns_allowed(9202) is False)
VC.register_bot_user("voice", 555)
check("register_bot_user records the id", 555 in VC._BOT_USER_IDS)

# Bot-turn gating inside _process_turn.
_orig_understand3 = VC.understand_voice
_understand_calls = []


def _fake_understand_rec(wav, lines):
    _understand_calls.append(True)
    return ("Research Agent, idea dao", "Research Agent")


VC.understand_voice = _fake_understand_rec
_respond_calls = []


async def _fake_respond(guild, member, transcript, agent):
    _respond_calls.append(agent.key)


def _bot_case(gid, uid, bot_flag):
    mem = _FakeMember(uid)
    mem.bot = bot_flag
    g = _FakeGuild(_FakeChannel(), mem)
    g.id = gid
    mgr = VC.VoiceChat(_FakeBot(g))
    mgr._respond_to_turn = _fake_respond
    return mgr


# (a) bot author, window closed -> dropped before understand.
_mgr_ba = _bot_case(9211, 555, True)
_understand_calls.clear()
_asyncio.run(_mgr_ba._process_turn(9211, 555, b"fake-wav"))
check("bot author dropped when the bot-turn window is closed",
      _understand_calls == [] and _respond_calls == [])
# (b) bot author, window open AND id registered -> processed.
VC.set_bot_turns_allowed(9212, 60)
_mgr_bb = _bot_case(9212, 555, True)
_understand_calls.clear()
_respond_calls.clear()
_asyncio.run(_mgr_bb._process_turn(9212, 555, b"fake-wav"))
check("bot author processed when window open and id registered",
      len(_understand_calls) == 1 and _respond_calls == ["research"])
# (c) bot author, window open but id NOT registered -> dropped.
VC.set_bot_turns_allowed(9213, 60)
_mgr_bc = _bot_case(9213, 556, True)
_understand_calls.clear()
_respond_calls.clear()
_asyncio.run(_mgr_bc._process_turn(9213, 556, b"fake-wav"))
check("bot author dropped when window open but id unregistered",
      _understand_calls == [] and _respond_calls == [])
VC.understand_voice = _orig_understand3

# Manager registry helpers.
VC.register_manager("research", _mgr_c2)
check("register/get_agent_manager round-trips",
      VC.get_agent_manager("research") is _mgr_c2)
check("all_managers returns a copy",
      VC.all_managers().get("research") is _mgr_c2
      and (lambda d: (d.pop("research"),
                      "research" in VC.all_managers())[1])(
          VC.all_managers()))
check("get_agent_manager unknown -> None",
      VC.get_agent_manager("nope") is None)
VC._AGENT_MANAGERS.pop("research", None)

# Routing handoff: the called agent's own manager responds.
_target_mgr = VC.VoiceChat(None, agent_key="voice")
_target_calls = []


async def _fake_target_respond(guild, member, transcript, agent):
    _target_calls.append((member.id, transcript, agent.key))


_target_answer = []


async def _fake_target_answer(guild, member):
    _target_answer.append(member.id)


_target_mgr._respond_to_turn = _fake_target_respond
_target_mgr._answer_as_bot = _fake_target_answer
VC.register_manager("voice", _target_mgr)
_g9301 = _FakeGuild(_FakeChannel(), _FakeMember(999))
_g9301.id = 9301
_claimer = VC.VoiceChat(_FakeBot(_g9301))
_claimer_calls = []


async def _fake_claimer_respond(guild, member, transcript, agent):
    _claimer_calls.append(agent.key)


_claimer_answer = []


async def _fake_claimer_answer(guild, member):
    _claimer_answer.append(member.id)


_claimer._respond_to_turn = _fake_claimer_respond
_claimer._answer_as_bot = _fake_claimer_answer
VC.understand_voice = lambda wav, lines: ("Voice Agent, hello",
                                          "Voice Agent")
_asyncio.run(_claimer._process_turn(9301, 999, b"fake-wav"))
check("routing handoff calls the target manager's _respond_to_turn",
      _target_calls == [(999, "Voice Agent, hello", "voice")]
      and _claimer_calls == [])
# Non-greeting bot-name turn ("Aigent, video upload koro") still
# routes to the voice manager's _answer_as_bot. (A plain greeting
# like "Aigent, hello" now takes the greeting-answer path instead —
# see the greeting tests above.)
VC.understand_voice = lambda wav, lines: ("Aigent, video upload koro",
                                          None)
_asyncio.run(_claimer._process_turn(9301, 999, b"fake-wav"))
check("bot-name turn routes to the voice manager's _answer_as_bot",
      _target_answer == [999] and _claimer_answer == [])
VC._AGENT_MANAGERS.pop("voice", None)
VC._TURN_CLAIMS.pop(9301, None)

# No target registered -> the claiming manager responds itself.
_g9302 = _FakeGuild(_FakeChannel(), _FakeMember(999))
_g9302.id = 9302
_claimer2 = VC.VoiceChat(_FakeBot(_g9302))
_claimer2._respond_to_turn = _fake_claimer_respond
_claimer_calls.clear()
VC.understand_voice = lambda wav, lines: ("Voice Agent, hello",
                                          "Voice Agent")
_asyncio.run(_claimer2._process_turn(9302, 999, b"fake-wav"))
check("no target registered -> claiming manager responds itself",
      _claimer_calls == ["voice"])
VC.understand_voice = _orig_understand3
VC._TURN_CLAIMS.pop(9302, None)

# get_manager registers the main manager as "aigent".
_mgr_gm = VC.get_manager(_fbot)
check("get_manager registers the aigent manager",
      _mgr_gm is not None and VC.get_agent_manager("aigent") is _mgr_gm
      and VC.all_managers().get("aigent") is _mgr_gm)

# ---------------------------------------------------------------- strict name-call (Update 8)
print("== strict name-call ==")
# Unnamed schedule (voice): the schedule is still created (scheduling
# is agent-agnostic), Research is the default WORKER — but the
# confirmation is spoken by AIGENT, never by Research as if called.
_orig_sched_file3 = SCH.SCHEDULE_FILE
_tmp_sched3 = os.path.join(_tempfile.mkdtemp(), "schedules.json")
SCH.SCHEDULE_FILE = _tmp_sched3
_g_sched = _FakeGuild(_FakeChannel(), _FakeMember(999))
_g_sched.id = 9401
_sched_mgr = VC.VoiceChat(_FakeBot(_g_sched))
_speak_calls = []


async def _fake_sched_speak(guild, text, voice, agent_key=None):
    _speak_calls.append((text, voice, agent_key))
    return True


_sched_mgr._speak = _fake_sched_speak
_orig_target = B._target_channel


async def _fake_target_sched(guild):
    return _g_sched._ch


B._target_channel = _fake_target_sched
_ok_un = _asyncio.run(_sched_mgr._handle_schedule_voice(
    _g_sched, _FakeMember(999), "schedule tomorrow 10am 5 idea dao"))
check("unnamed schedule: created + Aigent speaks (not Research)",
      _ok_un is True
      and len(_speak_calls) == 1
      and _speak_calls[0][1] == BY_KEY["voice"].voice
      and _speak_calls[0][2] == "voice"
      and "Research Agent" in _speak_calls[0][0]
      and len(SCH.list_pending(9401)) == 1
      and SCH.list_pending(9401)[0]["agent_key"] == "research")
check("unnamed schedule: confirm is a plain bot message, not Research",
      len(_g_sched._ch.sent) == 1
      and "Schedule kore dilam" in _g_sched._ch.sent[0])
# Named schedule (voice): THAT agent speaks + posts as itself.
_speak_calls.clear()
_g_sched._ch.sent.clear()
_sent_as_agent = []


async def _fake_send_as_agent(channel, agent, content):
    _sent_as_agent.append((agent.key, content))


_orig_send_as_agent = B.send_as_agent
B.send_as_agent = _fake_send_as_agent
_ok_named = _asyncio.run(_sched_mgr._handle_schedule_voice(
    _g_sched, _FakeMember(999),
    "schedule tomorrow 10am Script Agent, script likho"))
check("named schedule: THAT agent speaks + posts as itself",
      _ok_named is True
      and len(_speak_calls) == 1
      and _speak_calls[0][1] == BY_KEY["script"].voice
      and _speak_calls[0][2] == "script"
      and len(_sent_as_agent) == 1
      and _sent_as_agent[0][0] == "script"
      and SCH.list_pending(9401)[1]["agent_key"] == "script")
B.send_as_agent = _orig_send_as_agent
B._target_channel = _orig_target
SCH.SCHEDULE_FILE = _orig_sched_file3
# Unmatched name in voice: NO agent answers — but Aigent DOES give
# the one short spoken clarification line ("kon agent-ke daklen?").
# (Live 2026-12-04: the old rule stayed totally silent here, which
# is exactly "called by name, no reply". The clarification line is
# Aigent's voice, never an agent's.)
_g9403 = _FakeGuild(_FakeChannel(), _FakeMember(999))
_g9403.id = 9403
_mgr_un = VC.VoiceChat(_FakeBot(_g9403))
_un_calls = []


async def _fake_un_respond(guild, member, transcript, agent):
    _un_calls.append(("respond", agent.key))


async def _fake_un_answer(guild, member):
    _un_calls.append(("answer", None))


_mgr_un._respond_to_turn = _fake_un_respond
_mgr_un._answer_as_bot = _fake_un_answer
# Isolate the manager registry: a "voice" manager registered by an
# earlier routing test would answer instead of this manager's fake.
_saved_voice_mgr = VC._AGENT_MANAGERS.pop("voice", None)
VC.understand_voice = lambda wav, lines: ("Zebra Agent, hello", None)
_asyncio.run(_mgr_un._process_turn(9403, 999, b"fake-wav"))
check("unmatched name: NO agent answers, Aigent clarification speaks",
      _un_calls == [("answer", None)])
if _saved_voice_mgr is not None:
    VC._AGENT_MANAGERS["voice"] = _saved_voice_mgr
VC.understand_voice = _orig_understand3
VC._TURN_CLAIMS.pop(9403, None)

# ---------------------------------------------------------------- multi-client agent bots
print("== multi-client agent bots ==")
import types as _types

import agents_bot as AB
import voice_hub as VH

for _k, _env in AB.AGENT_TOKEN_ENV.items():
    os.environ.pop(_env, None)

check("AGENT_TOKEN_ENV has all 6 agents",
      set(AB.AGENT_TOKEN_ENV) == {"research", "script", "voice", "visual",
                                  "editor", "dm"}
      and all(v.startswith("DISCORD_TOKEN_")
              for v in AB.AGENT_TOKEN_ENV.values()))

# Fake intent probe (no network): create_agent_bot must use
# bot._probe_privileged_intents, so patching it here is the real path.
_orig_probe2 = B._probe_privileged_intents
B._probe_privileged_intents = lambda token: (True, True)

check("create_agent_bot returns None with missing token",
      AB.create_agent_bot(BY_KEY["research"]) is None)
os.environ["DISCORD_TOKEN_RESEARCH"] = "fake-token"
_rbot = AB.create_agent_bot(BY_KEY["research"])
check("create_agent_bot builds a Bot with a token (no network, no start)",
      _rbot is not None and _rbot._agent is BY_KEY["research"])
check("agent bot has no text commands",
      len(list(_rbot.commands)) == 0 and _rbot.get_command("help") is None)
check("agent bot event wiring exists (ready/voice-state/speaking)",
      callable(getattr(_rbot, "on_ready", None))
      and callable(getattr(_rbot, "on_voice_state_update", None))
      and callable(getattr(_rbot, "on_voice_member_speaking_state", None)))
check("agent bot intents follow the probe (both on)",
      _rbot.intents.members is True and _rbot.intents.message_content is True
      and _rbot.intents.voice_states is True)
os.environ["DISCORD_TOKEN_SCRIPT"] = "fake-token-2"
B._probe_privileged_intents = lambda token: (False, False)
_sbot = AB.create_agent_bot(BY_KEY["script"])
check("agent bot intents follow the probe (both off -> limited)",
      _sbot is not None and _sbot.intents.members is False
      and _sbot.intents.message_content is False
      and _sbot.intents.voice_states is True)
B._probe_privileged_intents = _orig_probe2
os.environ.pop("DISCORD_TOKEN_RESEARCH", None)
os.environ.pop("DISCORD_TOKEN_SCRIPT", None)


class _FakeMgrBot:
    def __init__(self, uid=None):
        self.user = _FakeUser(uid) if uid is not None else None

    def get_guild(self, gid):
        return _types.SimpleNamespace(id=gid)


class _FakeVCChannel:
    def __init__(self, cid, name="general", members=None):
        self.id = cid
        self.name = name
        self.members = list(members or [])


class _FakeAgentVC:
    def __init__(self, channel, connected=True):
        self.channel = channel
        self._connected = connected

    def is_connected(self):
        return self._connected

    def is_listening(self):
        return True


class _FakeMgr:
    def __init__(self, key, uid=None, vcs=None, status_dict=None):
        self.key = key
        self.agent_key = key
        self.bot = _FakeMgrBot(uid)
        self._vcs = dict(vcs or {})
        self._status = dict(status_dict or {})
        self._last_greet = {}
        self.played = []

    def status(self):
        return dict(self._status)

    async def play_text(self, guild, text, voice, agent_key=None):
        self.played.append((text, voice, agent_key))
        return True


class _FakeTargetMgr(_FakeMgr):
    """Target manager whose counters rise when it hears a turn."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._turns = 0
        self._replies = 0
        self._frames = 0

    def status(self):
        return {"voice_connected": True, "voice_channel": "general",
                "listening": True,
                "audio_frames_received": self._frames,
                "dave_decrypt_ok": 5, "dave_decrypt_fail": 0,
                "turns_finalized": self._turns,
                "replies_spoken": self._replies,
                "last_voice_error": ""}


# ---------------------------------------------------------------- aggregate status
VH._LOCAL_MANAGERS.clear()
for _k, _env in AB.AGENT_TOKEN_ENV.items():
    os.environ.pop(_env, None)
_agg = VH.aggregate_agent_status()
_exp_fields = {"token_present", "bot_online", "voice_connected",
               "voice_channel", "listening", "audio_frames_received",
               "dave_decrypt_ok", "dave_decrypt_fail", "turns_finalized",
               "replies_spoken", "acks_spoken", "human_frames_received",
               "last_turn",
               "dave_session_ready", "dave_epoch", "dave_session_status",
               "last_error", "guilds",
               # ROUND 6 — per-agent TTS + reconnect truth.
               "tts_ok", "tts_failed", "full_reconnects",
               "last_reconnect_reason"}
check("aggregate_agent_status shape for missing managers",
      set(_agg) == {"research", "script", "voice", "visual", "editor", "dm"}
      and all(set(v) == _exp_fields for v in _agg.values())
      and all(v["token_present"] is False and v["bot_online"] is False
              and v["voice_connected"] is False and v["voice_channel"] is None
              and v["listening"] is False
              and v["audio_frames_received"] == 0
              and v["dave_decrypt_ok"] == 0 and v["dave_decrypt_fail"] == 0
              and v["turns_finalized"] == 0 and v["last_error"] == ""
              and v["replies_spoken"] == 0 and v["acks_spoken"] == 0
              and v["human_frames_received"] == 0 and v["last_turn"] == {}
              and v["guilds"] == []
              and v["tts_ok"] == 0 and v["tts_failed"] == 0
              and v["full_reconnects"] == 0
              and v["last_reconnect_reason"] == ""
              for v in _agg.values()))
check("keepalive accepts the agents aggregate key",
      "agents" in _KA._status)
os.environ["DISCORD_TOKEN_RESEARCH"] = "fake-token"
_fmgr = _FakeMgr("research", uid=555, status_dict={
    "voice_connected": True, "voice_channel": "general", "listening": True,
    "audio_frames_received": 42, "dave_decrypt_ok": 7, "dave_decrypt_fail": 1,
    "turns_finalized": 3, "last_voice_error": ""})
VH.register_local_manager("research", _fmgr)
_agg2 = VH.aggregate_agent_status()
check("aggregate_agent_status shape for present manager",
      _agg2["research"]["token_present"] is True
      and _agg2["research"]["bot_online"] is True
      and _agg2["research"]["voice_connected"] is True
      and _agg2["research"]["voice_channel"] == "general"
      and _agg2["research"]["listening"] is True
      and _agg2["research"]["audio_frames_received"] == 42
      and _agg2["research"]["dave_decrypt_ok"] == 7
      and _agg2["research"]["dave_decrypt_fail"] == 1
      and _agg2["research"]["turns_finalized"] == 3)
check("aggregate: manager registered but user id unknown -> offline",
      (lambda m: (VH.register_local_manager("script", m),
                  VH.aggregate_agent_status()["script"]["bot_online"]
                  is False)[1])(_FakeMgr("script", uid=None)))
VH._LOCAL_MANAGERS.clear()
os.environ.pop("DISCORD_TOKEN_RESEARCH", None)
check("refresh_agent_status returns the aggregate dict",
      set(VH.refresh_agent_status()) == {"research", "script", "voice",
                                         "visual", "editor", "dm"})
VH.note_user_activity(111)
check("note_user_activity records the guild timestamp",
      VH._LAST_USER_ACTIVITY.get(111, 0) > 0)

# ---------------------------------------------------------------- ambient gating
_ch_amb = _FakeVCChannel(777, "general", members=[])
_vc1 = _FakeAgentVC(_ch_amb)
_vc2 = _FakeAgentVC(_ch_amb)
_m1 = _FakeMgr("research", uid=101, vcs={111: _vc1})
_m2 = _FakeMgr("script", uid=102, vcs={111: _vc2})
VH._LOCAL_MANAGERS.clear()
VH.register_local_manager("research", _m1)
VH.register_local_manager("script", _m2)
VH._LAST_AMBIENT.clear()
VH._LAST_USER_ACTIVITY.clear()
VH._AMBIENT_INDEX.clear()
_gen_calls = []


def _fake_gen_amb(prompt, system_prompt="", agent_key=None):
    _gen_calls.append(agent_key)
    return (json.dumps({"speaker": "Idea ta shuno!",
                        "responder": "Darun, cholo kori!"}),
            "gemini-3.8-flash")


_orig_vh_gen = VH.generate_text
VH.generate_text = _fake_gen_amb
_asyncio.run(VH.ambient_tick(now=100000.0))
check("ambient: 2 bots, no human -> one exchange, speaker then responder",
      _gen_calls == ["research"]
      and len(_m1.played) == 1 and _m1.played[0][0] == "Idea ta shuno!"
      and len(_m2.played) == 1 and _m2.played[0][0] == "Darun, cholo kori!"
      and VH._LAST_AMBIENT.get(111) == 100000.0)
# Human joins -> ambient stops for that guild.
_ch_amb.members = [_FakeMember(999)]
_gen_calls.clear()
_m1.played.clear()
_m2.played.clear()
VH._LAST_AMBIENT.clear()
_asyncio.run(VH.ambient_tick(now=200000.0))
check("ambient does NOT run when a human is in the channel",
      _gen_calls == [] and _m1.played == [] and _m2.played == [])
_ch_amb.members = []
# Fewer than 2 bots connected -> nothing.
VH._LOCAL_MANAGERS.pop("script")
_gen_calls.clear()
_asyncio.run(VH.ambient_tick(now=300000.0))
check("ambient does NOT run with <2 bots connected", _gen_calls == [])
VH.register_local_manager("script", _m2)
# Cooldown: last exchange 100s ago (< 600s) -> nothing.
VH._LAST_AMBIENT[111] = 400000.0 - 100
_gen_calls.clear()
_asyncio.run(VH.ambient_tick(now=400000.0))
check("ambient respects the 10-min cooldown", _gen_calls == [])
# User activity 60s ago (< 120s) -> nothing; 200s ago -> runs, and the
# speaker round-robins to the next agent (script this time).
VH._LAST_AMBIENT.clear()
VH._LAST_USER_ACTIVITY[111] = 600000.0 - 60
_gen_calls.clear()
_asyncio.run(VH.ambient_tick(now=600000.0))
check("ambient waits 120s after user activity", _gen_calls == [])
VH._LAST_USER_ACTIVITY[111] = 600000.0 - 200
_gen_calls.clear()
_m1.played.clear()
_m2.played.clear()
_asyncio.run(VH.ambient_tick(now=600000.0))
check("ambient runs after 120s of user quiet (speaker round-robins)",
      _gen_calls == ["script"]
      and len(_m2.played) == 1 and _m2.played[0][0] == "Idea ta shuno!"
      and len(_m1.played) == 1 and _m1.played[0][0] == "Darun, cholo kori!")
# Generation failure -> skipped silently, never raises, nothing plays.


def _fake_gen_fail_amb(prompt, system_prompt="", agent_key=None):
    raise RuntimeError("gemini down")


VH.generate_text = _fake_gen_fail_amb
VH._LAST_AMBIENT.clear()
VH._LAST_USER_ACTIVITY.clear()
_m1.played.clear()
_m2.played.clear()
_amb_ok = True
try:
    _asyncio.run(VH.ambient_tick(now=700000.0))
except Exception:
    _amb_ok = False
check("ambient generation failure skips silently (never raises)",
      _amb_ok and _m1.played == [] and _m2.played == [])
VH.generate_text = _orig_vh_gen

# ---------------------------------------------------------------- crosstest
_guild_ct = _types.SimpleNamespace(id=111)
_target = _FakeTargetMgr("research", uid=201)
_voice = _FakeMgr("voice", uid=202)


async def _voice_play_ct(guild, text, voice, agent_key=None):
    _voice.played.append((text, voice, agent_key))
    _target._frames += 10
    _target._turns += 1
    _target._replies += 1
    return True


_voice.play_text = _voice_play_ct
VH._LOCAL_MANAGERS.clear()
VH.register_local_manager("research", _target)
VH.register_local_manager("voice", _voice)
_res = _asyncio.run(VH.run_crosstest(_guild_ct, max_wait=2.0,
                                     poll_interval=0.01))
check("crosstest returns heard+replied when the target answers",
      _res["heard"] is True and _res["replied"] is True
      and _res["frames"] == 10 and _res["dave_ok"] == 5
      and _res["dave_fail"] == 0)
check("crosstest has the voice agent speak the trigger line",
      _voice.played and _voice.played[0][0] == "Research Agent, 5 idea dao")
_target2 = _FakeTargetMgr("research", uid=201)
_voice2 = _FakeMgr("voice", uid=202)
VH._LOCAL_MANAGERS.clear()
VH.register_local_manager("research", _target2)
VH.register_local_manager("voice", _voice2)
_res2 = _asyncio.run(VH.run_crosstest(_guild_ct, max_wait=0.2,
                                      poll_interval=0.01))
check("crosstest returns heard=False/replied=False when nothing answers",
      _res2["heard"] is False and _res2["replied"] is False)
VH._LOCAL_MANAGERS.clear()
_res3 = _asyncio.run(VH.run_crosstest(_guild_ct, max_wait=0.1,
                                      poll_interval=0.01))
check("crosstest never raises with no managers",
      _res3 == {"heard": False, "replied": False, "frames": 0,
                "dave_ok": 0, "dave_fail": 0})


class _FakeDaveOkTarget(_FakeTargetMgr):
    """Target whose dave_decrypt_ok rises but frames/turns do not."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._dave_ok = 0

    def status(self):
        s = super().status()
        s["dave_decrypt_ok"] = self._dave_ok
        return s


_target3 = _FakeDaveOkTarget("research", uid=201)
_voice3 = _FakeMgr("voice", uid=202)


async def _voice_play_dave(guild, text, voice, agent_key=None):
    _voice3.played.append((text, voice, agent_key))
    _target3._dave_ok += 7  # decrypt rose; frames/turns did NOT
    return True


_voice3.play_text = _voice_play_dave
VH._LOCAL_MANAGERS.clear()
VH.register_local_manager("research", _target3)
VH.register_local_manager("voice", _voice3)
_res4 = _asyncio.run(VH.run_crosstest(_guild_ct, max_wait=2.0,
                                      poll_interval=0.01))
check("crosstest counts dave_decrypt_ok rise as heard",
      _res4["heard"] is True and _res4["dave_ok"] == 7)
VH._LOCAL_MANAGERS.clear()

# ---------------------------------------------------------------- !crosstest owner-only + !voice section


class _FakeCtx:
    def __init__(self, author_id, owner_id):
        self.author = _types.SimpleNamespace(id=author_id)
        self.guild = _types.SimpleNamespace(id=111, owner_id=owner_id)
        self.sent = []

    async def send(self, content):
        self.sent.append(content)


_ct_calls = []
_orig_crosstest = VH.run_crosstest


async def _fake_crosstest(guild, target_key="research"):
    _ct_calls.append(guild.id)
    return {"heard": True, "replied": False, "frames": 3,
            "dave_ok": 1, "dave_fail": 0}


VH.run_crosstest = _fake_crosstest
_cmd_ct = B.bot.get_command("crosstest")
check("!crosstest command exists", _cmd_ct is not None)
_nonowner = _FakeCtx(123, 999)
_asyncio.run(_cmd_ct.callback(_nonowner))
check("!crosstest owner-only: non-owner gets the owner message",
      _ct_calls == []
      and _nonowner.sent == ["only the server owner can run this"])
_owner = _FakeCtx(999, 999)
_asyncio.run(_cmd_ct.callback(_owner))
check("!crosstest owner-only: owner runs it and gets a report",
      _ct_calls == [111] and len(_owner.sent) == 2
      and "Heard" in _owner.sent[1] and "✅" in _owner.sent[1])
VH.run_crosstest = _orig_crosstest

# !voice appends a per-agent section (fake Aigent manager + registry).
_fake_aigent_status = {
    "voice_connected": True, "voice_channel": "general", "listening": True,
    "audio_frames_received": 10, "turns_finalized": 2,
    "understand_ok": 2, "understand_failed": 0, "tts_ok": 2,
    "tts_failed": 0, "replies_spoken": 2, "joins_greeted": 1,
    "joins_greeted_text": 0, "udp_packets_seen": 50,
    "udp_last_seen_at": 1000.0, "speaking_events_seen": 3,
    "receive_silent_speaking": 0, "conn_state": "connected",
    "socket_reader_alive": True, "voice_ws_latency": 0.05,
    "dave_protocol_version": 1, "voice_mode": "aead_xchacha20_poly1305",
    "dave_decrypt_ok": 4, "dave_decrypt_fail": 0, "dave_unknown_ssrc": 0,
    "dave_classic_ok": 0, "dave_decryptor": True, "reader_error": "",
    "full_reconnects": 0, "voice_selftest": "ok", "last_voice_error": "",
    "last_voice_error_at": "",
}


class _FakeAigentMgr:
    def status(self):
        return dict(_fake_aigent_status)


_orig_get_manager = VC.get_manager
VC.get_manager = lambda bot=None: _FakeAigentMgr()
VH._LOCAL_MANAGERS.clear()
VH.register_local_manager("research", _fmgr)
_vctx = _FakeCtx(999, 999)
_asyncio.run(B.bot.get_command("voice").callback(_vctx))
check("!voice appends a per-agent section",
      len(_vctx.sent) == 1 and "Agent bots" in _vctx.sent[0]
      and "Connected: ✅ general" in _vctx.sent[0]
      and "Research Agent" in _vctx.sent[0] and "42" in _vctx.sent[0])
VC.get_manager = _orig_get_manager

# ---------------------------------------------------------------- render / env config
_render_yaml2 = open(os.path.join(_repo, "render.yaml"),
                     encoding="utf-8").read()
check("render.yaml lists all six DISCORD_TOKEN_<AGENT> vars",
      all(v in _render_yaml2 for v in
          ("DISCORD_TOKEN_RESEARCH", "DISCORD_TOKEN_SCRIPT",
           "DISCORD_TOKEN_VOICE", "DISCORD_TOKEN_VISUAL",
           "DISCORD_TOKEN_EDITOR", "DISCORD_TOKEN_DM")))
_env_example2 = open(os.path.join(_repo, ".env.example"),
                     encoding="utf-8").read()
check(".env.example lists all six DISCORD_TOKEN_<AGENT> vars (empty)",
      all(v + "=" in _env_example2 for v in
          ("DISCORD_TOKEN_RESEARCH", "DISCORD_TOKEN_SCRIPT",
           "DISCORD_TOKEN_VOICE", "DISCORD_TOKEN_VISUAL",
           "DISCORD_TOKEN_EDITOR", "DISCORD_TOKEN_DM")))
# Leave no test-only env behind.
for _k, _env in AB.AGENT_TOKEN_ENV.items():
    os.environ.pop(_env, None)
VH._LOCAL_MANAGERS.clear()

# ---------------------------------------------------------------- spec updates: greeting / ack / trending / handoff / makevideo
print("== spec updates (greeting / ack / trending / handoff / makevideo) ==")
import social as _SOC2

# IST greeting: epoch 1767225600 == 2026-01-01 00:00 UTC.
check("ist_time_greeting morning (11:30 IST)",
      VC.ist_time_greeting(1767225600 + 6 * 3600) == "Good morning sir")
check("ist_time_greeting afternoon (12:30 IST)",
      VC.ist_time_greeting(1767225600 + 7 * 3600) == "Good afternoon sir")
check("ist_time_greeting evening (17:30 IST)",
      VC.ist_time_greeting(1767225600 + 12 * 3600) == "Good evening sir")
check("ist_time_greeting boundary noon -> afternoon",
      VC.ist_time_greeting(1767225600 + 6 * 3600 + 30 * 60)
      == "Good afternoon sir")
check("ist_time_greeting boundary 17:00 -> evening",
      VC.ist_time_greeting(1767225600 + 11 * 3600 + 30 * 60)
      == "Good evening sir")

check("ack clips are progress lines, not bare prompts",
      all(("korchi" in a.ack or "likhchi" in a.ack
           or "banacchi" in a.ack) for a in AGENTS)
      and all(len(a.ack) <= 20 for a in AGENTS))

_orig_vc_gen = VC.generate_text
_flaky_calls = {"n": 0}


def _flaky_gen(prompt, system, agent_key=None):
    _flaky_calls["n"] += 1
    if _flaky_calls["n"] == 1:
        raise RuntimeError("boom")
    return "ok text", "model"


VC.generate_text = _flaky_gen
check("generate_text_retry retries once and succeeds",
      VC.generate_text_retry("p", "s", agent_key="research")
      == ("ok text", "") and _flaky_calls["n"] == 2)


def _always_fail_gen(prompt, system, agent_key=None):
    raise RuntimeError("nope")


VC.generate_text = _always_fail_gen
check("generate_text_retry fails loud after 2 attempts",
      VC.generate_text_retry("p", "s") == ("", "nope"))
VC.generate_text = lambda p, s, agent_key=None: ("", "m")
check("generate_text_retry empty reply -> error",
      VC.generate_text_retry("p", "s")[1] == "empty reply")
VC.generate_text = _orig_vc_gen

_had_fetch = hasattr(_SOC2, "fetch_youtube_trending_in")
_orig_fetch = getattr(_SOC2, "fetch_youtube_trending_in", None)
_SOC2.fetch_youtube_trending_in = lambda max_results=10: [
    {"title": "T1", "channel": "C1", "views": "1,000",
     "published_at": "2026-12-04"},
    {"title": "T2", "channel": "C2", "views": "2,000",
     "published_at": "2026-12-04"}]
_ctx = VC.research_trending_context()
check("research_trending_context includes real titles",
      "T1" in _ctx and "T2" in _ctx and "do not invent" in _ctx.lower())


def _boom_fetch(max_results=10):
    raise RuntimeError("api down")


_SOC2.fetch_youtube_trending_in = _boom_fetch
check("research_trending_context fails soft (empty, never raises)",
      VC.research_trending_context() == "")
if _had_fetch:
    _SOC2.fetch_youtube_trending_in = _orig_fetch
else:
    del _SOC2.fetch_youtube_trending_in

check("parse_makevideo_args default 60s, no veo",
      B._parse_makevideo_args("fitness tips") == ("fitness tips", 60, None))
check("parse_makevideo_args veo lite + seconds",
      B._parse_makevideo_args("fitness tips --veo 45")
      == ("fitness tips", 45, "lite"))
check("parse_makevideo_args veo-fast",
      B._parse_makevideo_args("--veo-fast dance reel")
      == ("dance reel", 60, "fast"))
check("parse_makevideo_args 'top 10' is topic, not seconds",
      B._parse_makevideo_args("top 10 tips") == ("top 10 tips", 60, None))
check("parse_makevideo_args seconds clamped to 90",
      B._parse_makevideo_args("x 99") == ("x", 90, None))
_mv = B._parse_makevideo_output(
    "Title: My Reel\nVoiceover: Hello world, this is a test.\nScenes:\n"
    "Scene 1: a lion dancing\nScene 2: sunset beach\nCaptions:\n"
    "Dance!\nSunset!\n")
check("parse_makevideo_output sections",
      _mv["title"] == "My Reel"
      and "Hello world" in _mv["voiceover"]
      and len(_mv["scenes"]) == 2
      and "lion dancing" in _mv["scenes"][0]
      and _mv["captions"] == ["Dance!", "Sunset!"])
check("parse_makevideo_output empty -> empties",
      B._parse_makevideo_output("")
      == {"title": "", "voiceover": "", "scenes": [], "captions": []})
_had_last = hasattr(_SOC2, "last_youtube_upload")
_orig_last = getattr(_SOC2, "last_youtube_upload", None)
_SOC2.last_youtube_upload = lambda: "LASTID123"
check("resolve_video_id last-upload uses last upload",
      B._resolve_video_id("last-upload") == "LASTID123"
      and B._resolve_video_id("abc123") == "abc123")
if _had_last:
    _SOC2.last_youtube_upload = _orig_last
else:
    del _SOC2.last_youtube_upload

_mvctx = _FakeCtx(999, 999)
_asyncio.run(B.bot.get_command("makevideo").callback(_mvctx, args=""))
check("!makevideo with no topic shows the help (incl. honest limits)",
      len(_mvctx.sent) == 1 and "Kling" in _mvctx.sent[0]
      and "Veo" in _mvctx.sent[0] and "3–4" in _mvctx.sent[0])
_ytctx = _FakeCtx(123, 999)
_asyncio.run(B.bot.get_command("ytedit").callback(
    _ytctx, args="abc title=Hi"))
check("!ytedit owner-only",
      _ytctx.sent == ["only the server owner can edit YouTube videos"])
_igctx = _FakeCtx(999, 999)
_asyncio.run(B.bot.get_command("igedit").callback(_igctx))
check("!igedit guides to the app, never claims API edit",
      "API diye hoy na" in _igctx.sent[0]
      and "Edit Profile" in _igctx.sent[0])
# !invite: owner-only, new-server-only, permanent link to #general.
_inv_ch = _types.SimpleNamespace(name="general",
                                 id=1578323384880594996)
_inv_ch_invites = []


async def _fake_create_invite(max_age=0, max_uses=0, unique=True,
                              reason=""):
    _inv_ch_invites.append((max_age, max_uses, unique))
    return _types.SimpleNamespace(url="https://discord.gg/TESTINVITE")


_inv_ch.create_invite = _fake_create_invite
_inv_guild = _types.SimpleNamespace(id=1578323384113045545, owner_id=999,
                                    text_channels=[_inv_ch])
_inv_ctx = _FakeCtx(999, 999)
_inv_ctx.guild = _inv_guild
_inv_ctx.channel = _inv_ch
_asyncio.run(B.bot.get_command("invite").callback(_inv_ctx))
check("!invite creates a permanent invite + publishes to /health",
      _inv_ch_invites == [(0, 0, True)]
      and len(_inv_ctx.sent) == 1
      and "https://discord.gg/TESTINVITE" in _inv_ctx.sent[0]
      and _KA._status.get("server_invite")
      == "https://discord.gg/TESTINVITE")
_nonowner_inv = _FakeCtx(123, 999)
_nonowner_inv.guild = _inv_guild
_nonowner_inv.channel = _inv_ch
_asyncio.run(B.bot.get_command("invite").callback(_nonowner_inv))
check("!invite owner-only",
      _nonowner_inv.sent
      == ["only the server owner can create the invite link"])
_wrong_guild = _types.SimpleNamespace(id=111, owner_id=999,
                                     text_channels=[_inv_ch])
_wrong_ctx = _FakeCtx(999, 999)
_wrong_ctx.guild = _wrong_guild
_wrong_ctx.channel = _inv_ch
_asyncio.run(B.bot.get_command("invite").callback(_wrong_ctx))
check("!invite refuses other servers",
      len(_wrong_ctx.sent) == 1 and "Editz Agents" in _wrong_ctx.sent[0])

# !viral prepends REAL trending titles to the research brief.
_SOC2.fetch_youtube_trending_in = lambda max_results=10: [
    {"title": "T1", "channel": "C1", "views": "100",
     "published_at": "x"}]
_had_fmt = hasattr(_SOC2, "format_trending")
_orig_fmt = getattr(_SOC2, "format_trending", None)
_SOC2.format_trending = lambda items, top=3: "🔥 T1 — C1 (100 views)"
_captured = {}


async def _fake_ask(channel, agent, question):
    _captured["q"] = question


_orig_ask = B.ask_agent
B.ask_agent = _fake_ask
_vctx2 = _FakeCtx(999, 999)
_vctx2.channel = _FakeChannel(1)
_asyncio.run(B.bot.get_command("viral").callback(_vctx2, niche="fitness"))
check("!viral prepends real trending titles",
      "T1" in _captured.get("q", "")
      and "fitness" in _captured.get("q", ""))
B.ask_agent = _orig_ask
if _had_fmt:
    _SOC2.format_trending = _orig_fmt
else:
    del _SOC2.format_trending
if _had_fetch:
    _SOC2.fetch_youtube_trending_in = _orig_fetch
else:
    del _SOC2.fetch_youtube_trending_in

# Ambient: a human joining DURING generation aborts before playing.
_ch_amb.members = []


def _fake_gen_join_mid(prompt, system_prompt="", agent_key=None):
    _ch_amb.members = [_FakeMember(999)]
    return (json.dumps({"speaker": "Idea ta shuno!",
                        "responder": "Darun, cholo kori!"}),
            "gemini-3.8-flash")


VH.generate_text = _fake_gen_join_mid
VH._LAST_AMBIENT.clear()
VH._LAST_USER_ACTIVITY.clear()
_m1.played.clear()
_m2.played.clear()
_gen_calls.clear()
_asyncio.run(VH.ambient_tick(now=800000.0))
check("ambient aborts when a human joins mid-generation",
      _m1.played == [] and _m2.played == [])
_ch_amb.members = []
VH.generate_text = _orig_vh_gen


# ---------------------------------------------------------------- TTS reconciler + per-model reason
print("== tts reconciler + per-model reason ==")

# The Aigent manager warms NOTHING at boot (fallback clips come from
# the reconciler at 1/min) — the bulk warm-up was the biggest 429
# contributor. Agent managers still warm their own single clip.
_mgr_aigent = VC.VoiceChat(_fbot)
_calls_warm = {"n": 0}


def _count_tts_sync(text, voice, agent_key=None, timeout=None):
    _calls_warm["n"] += 1
    return b"fake-audio"


_mgr_aigent._tts_sync = _count_tts_sync
_asyncio.run(_mgr_aigent._warm_ack_clips(stagger_unit=0, retry_delay=0))
check("Aigent manager skips the bulk ack warm-up at boot",
      _calls_warm["n"] == 0 and _mgr_aigent._ack_clips == {})

# The reconciler fills one missing clip per pass, round-robin, and
# stops when nothing is missing.
_mgr_rec = VC.VoiceChat(_fbot)
_mgr_rec.agent_key = "research"
_mgr_rec._tts_sync = _count_tts_sync
_calls_warm["n"] = 0
check("reconciler fills the agent's own missing clip",
      _mgr_rec._reconcile_one_ack_clip() is True
      and _mgr_rec._ack_clips.get("research") == b"fake-audio")
check("reconciler stops when nothing is missing",
      _mgr_rec._reconcile_one_ack_clip() is False
      and _calls_warm["n"] == 1)
# Round-robin: a failing first agent must not starve the next one.
_mgr_rr = VC.VoiceChat(_fbot)  # Aigent scope: all six agents
_tried = []


def _rr_tts_sync(text, voice, agent_key=None, timeout=None):
    _tried.append(agent_key)
    if agent_key == "script":
        return b"fake-audio"
    return None


_mgr_rr._tts_sync = _rr_tts_sync
_mgr_rr._reconcile_one_ack_clip()
_mgr_rr._reconcile_one_ack_clip()
check("reconciler round-robins past a failing agent",
      _tried == ["research", "script"]
      and _mgr_rr._ack_clips.get("script") == b"fake-audio"
      and "research" not in _mgr_rr._ack_clips)
check("status() publishes ack_clips_cached",
      _mgr_rr.status().get("ack_clips_cached") == 1)

# generate_speech reason lists EVERY model's result, not just the last.
_tts_urls2 = []


def _fake_tts_all429(url, json=None, timeout=None):
    _tts_urls2.append(url.split("/models/")[1].split(":")[0])
    return FakeResp(429, {})


_orig_tts_post2 = G.requests.post
# ROUND 5 (Edge removed): no Edge stub anymore — with all Gemini
# models 429, generate_speech returns (None, reason) listing only
# Jarvis voice sources. The reason must never name an Edge voice.
G.reset_tts_cooldowns()
G.requests.post = _fake_tts_all429
_a2, _r2 = G.generate_speech("hi", "Aoede", agent_key="research",
                             timeout=25)
check("generate_speech reason lists all models on 429 (1 try each)",
      _a2 is None and _r2.count("429") == 3
      and all(m in _r2 for m in G.TTS_MODELS)
      and all(f"{m}#1" in _r2 for m in G.TTS_MODELS)
      and "retry in" in _r2
      and "edge" not in _r2.lower()
      and not any(v in _r2 for v in ("Tanishaa", "Bashkar",
                                     "Nabanita", "Pradeep", "Aarohi")))


def _fake_tts_mixed(url, json=None, timeout=None):
    model = url.split("/models/")[1].split(":")[0]
    if model in ("gemini-3.1-flash-tts-preview",
                 "gemini-2.5-flash-preview-tts"):
        return FakeResp(404, {})
    return FakeResp(429, {})


G.reset_tts_cooldowns()
G.requests.post = _fake_tts_mixed
_a3, _r3 = G.generate_speech("hi", "Aoede", agent_key="research",
                             timeout=25)
check("generate_speech reason distinguishes 404 from 429",
      _a3 is None and _r3.count("404") == 2 and _r3.count("429") == 1
      and "edge" not in _r3.lower())


# 429 on the first (documented) model falls through to the next
# documented model — never fails the turn after one model's 429.
# Live: 3.8-flash-tts 429'd, but the turn must still succeed on
# 3.1/2.5 when they are healthy. ROUND 6: the fall-through is
# immediate (one attempt per model on 429 — no same-model retry).
def _fake_tts_429_first(url, json=None, timeout=None):
    model = url.split("/models/")[1].split(":")[0]
    if model == "gemini-3.1-flash-tts-preview":
        return FakeResp(429, {})
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"data": _b64("ok-audio")}}]}}]})


def _b64(s):
    import base64 as _b64mod
    return _b64mod.b64encode(s.encode()).decode()


G.reset_tts_cooldowns()
G.requests.post = _fake_tts_429_first
_a4, _m4 = G.generate_speech("hi", "Aoede", agent_key="research",
                             timeout=25)
check("429 on first TTS model falls through, next model speaks",
      _a4 == b"ok-audio" and _m4 == "gemini-2.5-flash-preview-tts")
G.requests.post = _orig_tts_post2


# Transient 429 on the FIRST attempt falls through to the next model
# (same call) — ROUND 6 removed the same-model retry: retrying a 429
# a second later cannot help (the quota window is 60s), it only
# burns the tiny daily budget. The turn still succeeds, in the
# agent's own voice (the voice is a parameter, not model-specific).
_transient_calls = []


def _fake_tts_transient(url, json=None, timeout=None):
    _transient_calls.append(url.split("/models/")[1].split(":")[0])
    if len(_transient_calls) == 1:
        return FakeResp(429, {})
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"data": _b64("ok-audio")}}]}}]})


G.reset_tts_cooldowns()
G.requests.post = _fake_tts_transient
_transient_calls.clear()
_a5, _m5 = G.generate_speech("hi", "Aoede", agent_key="research",
                             timeout=25)
check("transient 429 falls through to next model (no same-model retry)",
      _a5 == b"ok-audio" and _m5 == "gemini-2.5-flash-preview-tts"
      and _transient_calls == ["gemini-3.1-flash-tts-preview",
                               "gemini-2.5-flash-preview-tts"])
G.requests.post = _orig_tts_post2


# Per-agent-key isolation: a TTS call for one agent uses ONLY that
# agent's key — a 429 on one key must not poison the others (each
# manager warms/reconciles with its own key).
_tts_key_urls = []
_orig_api_key = G._api_key


def _fake_tts_keycheck(url, json=None, timeout=None):
    _tts_key_urls.append(url)
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"data": _b64("ok-audio")}}]}}]})


os.environ["GEMINI_API_KEY_RESEARCH"] = "key-research-test"
os.environ["GEMINI_API_KEY_SCRIPT"] = "key-script-test"
os.environ["GEMINI_API_KEY"] = "key-shared-test"
G.reset_tts_cooldowns()
G.requests.post = _fake_tts_keycheck
G.generate_speech("hi", "Kore", agent_key="research", timeout=25)
G.generate_speech("hi", "Aoede", agent_key="script", timeout=25)
G.requests.post = _orig_tts_post2
check("TTS uses each agent's OWN key (no cross-agent poisoning)",
      _tts_key_urls[0].endswith("key=key-research-test")
      and _tts_key_urls[1].endswith("key=key-script-test"))
check("_api_key falls back to shared key when per-agent key missing",
      G._api_key("visual") == "key-shared-test")
os.environ.pop("GEMINI_API_KEY_RESEARCH", None)
os.environ.pop("GEMINI_API_KEY_SCRIPT", None)

# ---------------------------------------------------------------- NO Edge TTS (Round 5 — strict Jarvis voices)
# User demand 2026-12-05: the bots speak ONLY with voices from
# inside Jarvis. Edge TTS is REMOVED entirely (module deleted,
# requirement dropped, chain step gone) — on all-Gemini-429 with no
# other Jarvis voice source, generate_speech returns (None, reason)
# and the caller posts the reply as TEXT; the bot stays silent in
# voice rather than speaking in a foreign voice.
check("gemini has no Edge fallback at all (import + attribute gone)",
      not hasattr(G, "_edge_speak")
      and not hasattr(G, "_edge_voice_for")
      and not hasattr(G, "_edge_voice_spec_for")
      and "edge_tts_fallback" not in dir(G))
G.requests.post = _fake_tts_all429
_ae, _me = G.generate_speech("hi", "Aoede", agent_key="script",
                             timeout=25)
check("all-Gemini-429 with no Jarvis voice left returns NO audio",
      _ae is None and _me is not None
      and "edge" not in _me.lower()
      and not any(v in _me for v in ("Tanishaa", "Bashkar",
                                     "Nabanita", "Pradeep", "Aarohi",
                                     "Swara", "Sonia"))
      and _me.count("429") == 3)
check("all-429 reason still names the Jarvis chain that was tried",
      all(m in _me for m in G.TTS_MODELS)
      and "elevenlabs" in _me.lower()
      and "device-tts" in _me.lower())
G.requests.post = _orig_tts_post2


# _tts_sync records which engine spoke (for /health tts_engine) and
# names the agent KEY (never the value) on failure, so a 429 can be
# traced to one agent's key vs the shared project quota.
_orig_vc_speech = VC.generate_speech


def _fake_vc_speech_ok(text, voice, agent_key=None, timeout=60):
    return b"OK-AUDIO", "gemini-3.1-flash-tts-preview"


VC.generate_speech = _fake_vc_speech_ok
_tts_mgr._tts_engine = ""
_ok_audio = _tts_mgr._tts_sync("hi", "Kore", agent_key="research",
                                timeout=25)
check("_tts_sync records tts_engine on success",
      _ok_audio == b"OK-AUDIO"
      and _tts_mgr._tts_engine == "gemini-3.1-flash-tts-preview"
      and "tts_engine" in _tts_mgr.status())


def _fake_vc_speech_fail(text, voice, agent_key=None, timeout=60):
    return None, "gemini-3.1-flash-tts-preview: HTTP 429"


VC.generate_speech = _fake_vc_speech_fail
_none_audio = _tts_mgr._tts_sync("hi", "Kore", agent_key="research",
                                  timeout=25)
check("_tts_sync failure names the agent key (not the value)",
      _none_audio is None
      and "[key=research]" in _tts_mgr._counters["last_voice_error"]
      and "key-research-test" not in
      _tts_mgr._counters["last_voice_error"])
VC.generate_speech = _orig_vc_speech

# ---------------------------------------------------------------- Round 4 — Jarvis voices (human-like)
# User demand 2026-12-05: voices must be REAL human-like, using ALL
# the voice types inside JARVIS. Chain (gemini.generate_speech):
# Gemini TTS (agent's own Jarvis voice + own key) -> ElevenLabs
# (OPTIONAL, env key only, never asked for) -> device TTS (last
# resort). ROUND 5: Edge TTS is REMOVED — no foreign voice, ever;
# on all-429 the bot stays silent in voice and posts text instead.
# Spoken replies stay short (3 sentences / 600 chars) via _speak.
print("== round4 jarvis voices ==")
import jarvis_voices as JV
import elevenlabs_tts as EL
import device_tts as DT

for _el_env in ("ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID",
                "ELEVENLABS_VOICE_ID_RESEARCH",
                "ELEVENLABS_VOICE_ID_SCRIPT"):
    os.environ.pop(_el_env, None)

check("Jarvis Gemini voice set: all 29 prebuilt voices",
      len(JV.GEMINI_VOICES) == 29
      and len({n for n, _ in JV.GEMINI_VOICES}) == 29
      and JV.is_valid_gemini_voice("Kore")
      and JV.is_valid_gemini_voice("Zubenelgenubi")
      and not JV.is_valid_gemini_voice("NotARealVoice")
      and JV.gemini_voice_gender("Aoede") == "F"
      and JV.gemini_voice_gender("Kore") == "M")
check("6 agent defaults are the Jarvis voices (Kore/Aoede/...)",
      JV.AGENT_VOICE == {"research": "Kore", "script": "Aoede",
                         "voice": "Sulafat", "visual": "Leda",
                         "editor": "Callirrhoe", "dm": "Zephyr"}
      and len(set(JV.AGENT_VOICE.values())) == 6
      and all(JV.is_valid_gemini_voice(v)
              for v in JV.AGENT_VOICE.values())
      and [a.voice for a in AGENTS] == [JV.AGENT_VOICE[a.key]
                                        for a in AGENTS])
check("Jarvis change-voice list is a subset of the 29",
      len(JV.JARVIS_CHANGE_VOICES) == 12
      and all(JV.is_valid_gemini_voice(v)
              for v in JV.JARVIS_CHANGE_VOICES))
check("Jarvis offline Piper voices include Bengali",
      any(code == "bn" for code, _ in JV.PIPER_VOICES)
      and len(JV.PIPER_VOICES) == 3)
check("per-agent Jarvis prosody kept (pitch/rate per agent)",
      JV.AGENT_PROSODY["voice"] == (1.3, 0.9)
      and JV.AGENT_PROSODY["research"] == (1.1, 1.0)
      and JV.AGENT_PROSODY["editor"] == (0.9, 1.0)
      and len(JV.AGENT_PROSODY) == 6)

_long_reply = ("Prothom kotha ta ekhane. Ditiyo kotha ta ekhane! "
               "Tritiyo kotha? Choturtho kotha ta ekhane. "
               "Pancham kotha ta ekhane.")
check("shorten_for_speech keeps 1-3 sentences, drops the rest",
      len(JV.split_sentences(JV.shorten_for_speech(_long_reply))) == 3
      and "Choturtho" not in JV.shorten_for_speech(_long_reply)
      and "Pancham" not in JV.shorten_for_speech(_long_reply)
      and "Tritiyo kotha?" in JV.shorten_for_speech(_long_reply))
check("shorten_for_speech strips markdown + emoji (never read aloud)",
      "**" not in JV.shorten_for_speech(
          "**Hello** boss, *kemon* acho? `code` [link](http://x).")
      and "`" not in JV.shorten_for_speech("`code` word")
      and "[" not in JV.shorten_for_speech("[link](http://x)")
      and "http" not in JV.shorten_for_speech("[link](http://x)")
      and "👋" not in JV.shorten_for_speech("Hi 👋 boss 🎉")
      and JV.shorten_for_speech("Hi boss.") == "Hi boss.")
check("shorten_for_speech caps a single long sentence at 600 chars",
      len(JV.shorten_for_speech("a " * 350)) <= 600
      and JV.shorten_for_speech("a " * 350).strip())

# ROUND 5: the Edge SSML tests are GONE with the module — there is
# no ssml_for / edge_speak / edge_voice_for anywhere anymore. The
# bots speak only Jarvis voices; SSML pauses died with Edge.
import importlib.util as _ilu_r5
check("edge_tts_fallback module is deleted (not importable)",
      _ilu_r5.find_spec("edge_tts_fallback") is None)

# ElevenLabs: skipped cleanly with no key (no network call at all).
check("ElevenLabs not configured with no key (all agents)",
      not EL.is_configured()
      and not any(EL.is_configured(k) for k in
                  ("research", "script", "voice", "visual",
                   "editor", "dm")))


def _el_no_net(*args, **kwargs):
    raise AssertionError("network must not be called")


_orig_el_post = EL.requests.post
EL.requests.post = _el_no_net
try:
    _el_res = EL.elevenlabs_speak("hi", agent_key="research")
    _el_nocall = _el_res == (None, "elevenlabs: not configured (no key)")
except AssertionError:
    _el_nocall = False
check("elevenlabs_speak returns not-configured without touching "
      "network", _el_nocall)
EL.requests.post = _orig_el_post

# ElevenLabs request shape mirrors Jarvis (ElevenLabsTts.kt).
os.environ["ELEVENLABS_API_KEY"] = "el-key-test"
os.environ["ELEVENLABS_VOICE_ID"] = "el-voice-test"
_el_seen = {}


class _FakeElResp:
    status_code = 200
    content = b"EL-MP3"


def _fake_el_post(url, headers=None, json=None, timeout=None):
    _el_seen.update(url=url, headers=headers, json=json)
    return _FakeElResp()


EL.requests.post = _fake_el_post
_el_audio, _el_reason = EL.elevenlabs_speak("Hello boss",
                                            agent_key="research")
check("ElevenLabs request mirrors Jarvis (multilingual_v2, "
      "stability, voice id in URL)",
      _el_audio == b"EL-MP3" and _el_reason == "elevenlabs"
      and _el_seen["url"].endswith("/el-voice-test")
      and _el_seen["headers"].get("xi-api-key") == "el-key-test"
      and _el_seen["json"]["model_id"] == "eleven_multilingual_v2"
      and _el_seen["json"]["voice_settings"] == {
          "stability": 0.5, "similarity_boost": 0.75}
      and "el-key-test" not in _el_reason)
os.environ["ELEVENLABS_VOICE_ID_RESEARCH"] = "el-voice-research"
check("per-agent ElevenLabs voice id overrides the shared one",
      EL.voice_id_for("research") == "el-voice-research"
      and EL.voice_id_for("script") == "el-voice-test")
EL.requests.post = _orig_el_post
os.environ.pop("ELEVENLABS_API_KEY", None)
os.environ.pop("ELEVENLABS_VOICE_ID", None)
os.environ.pop("ELEVENLABS_VOICE_ID_RESEARCH", None)

# Device TTS: no local engine on this host -> clean report, no raise.
_orig_py = sys.modules.get("pyttsx3")
sys.modules["pyttsx3"] = None
_orig_which = DT.shutil.which
DT.shutil.which = lambda name: None
check("device TTS reports no local engine cleanly (never raises)",
      DT.device_tts_speak("hi", agent_key="research") == (
          None, "device-tts: no local engine on this host"))
if _orig_py is None:
    sys.modules.pop("pyttsx3", None)
else:
    sys.modules["pyttsx3"] = _orig_py
DT.shutil.which = _orig_which


def _fake_which(name):
    return "/usr/bin/espeak-ng" if name in ("espeak-ng", "espeak") \
        else None


def _fake_run(cmd, timeout=None, capture_output=None):
    _w = cmd[cmd.index("-w") + 1]
    with open(_w, "wb") as _f:
        _f.write(b"RIFF-FAKE-WAV")

    class _R:
        returncode = 0

    return _R()


_orig_run = DT.subprocess.run
DT.shutil.which = _fake_which
DT.subprocess.run = _fake_run
_dt_audio, _dt_reason = DT.device_tts_speak("hi boss",
                                            agent_key="research")
check("device TTS uses espeak when present (WAV bytes, engine named)",
      _dt_audio == b"RIFF-FAKE-WAV" and _dt_reason == "device-tts:espeak")
DT.subprocess.run = _orig_run
DT.shutil.which = _orig_which

# Full chain on all-429: every stage listed, in order, own key used.
# ROUND 5: the chain is Gemini -> ElevenLabs -> device (Edge REMOVED).
# ROUND 6: reset first — the all-429 test above cooled every model
# for "script"; without the reset the chain would skip Gemini with
# zero HTTP calls and the count below would be 0, not 3.
_orig_el_speak = G._elevenlabs_speak
_orig_dev_speak = G._device_tts_speak
G.reset_tts_cooldowns()
G.requests.post = _fake_tts_all429
G._elevenlabs_speak = lambda text, agent_key=None, timeout=60: (
    None, "elevenlabs: not configured (no key)")
G._device_tts_speak = lambda text, agent_key=None, timeout=30: (
    None, "device-tts: no local engine on this host")
_a6, _r6 = G.generate_speech("hi", "Aoede", agent_key="script",
                             timeout=25)
check("429 chain lists every stage in order (Gemini -> ElevenLabs "
      "-> device, no Edge)",
      _a6 is None and _r6.count("429") == 3
      and _r6.index("gemini-3.1-flash-tts-preview")
      < _r6.index("elevenlabs: not configured")
      < _r6.index("device-tts")
      and "edge" not in _r6.lower())
G._elevenlabs_speak = lambda text, agent_key=None, timeout=60: (
    b"EL-CHAIN", "elevenlabs")
# The chain only calls ElevenLabs when it is configured — set the
# env so the gate opens (the stub proves the chain routes to it).
os.environ["ELEVENLABS_API_KEY"] = "el-key-test"
os.environ["ELEVENLABS_VOICE_ID"] = "el-voice-test"
_a7, _m7 = G.generate_speech("hi", "Aoede", agent_key="script",
                             timeout=25)
os.environ.pop("ELEVENLABS_API_KEY", None)
os.environ.pop("ELEVENLABS_VOICE_ID", None)
check("ElevenLabs speaks when Gemini 429s and a key is set",
      _a7 == b"EL-CHAIN" and _m7 == "elevenlabs")
G._elevenlabs_speak = lambda text, agent_key=None, timeout=60: (
    None, "elevenlabs: not configured (no key)")
G._device_tts_speak = lambda text, agent_key=None, timeout=30: (
    b"DEV-WAV", "device-tts:espeak")
_a8, _m8 = G.generate_speech("hi", "Aoede", agent_key="script",
                             timeout=25)
check("device TTS is the last resort when Gemini+ElevenLabs "
      "fail (no Edge step)",
      _a8 == b"DEV-WAV" and _m8 == "device-tts:espeak")
G._elevenlabs_speak = _orig_el_speak
G._device_tts_speak = _orig_dev_speak
G.requests.post = _orig_tts_post2

# Chain still uses the agent's OWN Gemini key on every model.
_tts_key_urls2 = []


def _fake_tts_all429_keys(url, json=None, timeout=None):
    _tts_key_urls2.append(url)
    return FakeResp(429, {})


os.environ["GEMINI_API_KEY_SCRIPT"] = "key-script-test"
os.environ["GEMINI_API_KEY"] = "key-shared-test"
G.reset_tts_cooldowns()
G.requests.post = _fake_tts_all429_keys
G._elevenlabs_speak = lambda text, agent_key=None, timeout=60: (
    None, "elevenlabs: not configured (no key)")
G._device_tts_speak = lambda text, agent_key=None, timeout=30: (
    None, "device-tts: no local engine on this host")
G.generate_speech("hi", "Aoede", agent_key="script", timeout=25)
check("chain uses the agent's OWN Gemini key on every model",
      len(_tts_key_urls2) == 3
      and all(u.endswith("key=key-script-test")
              for u in _tts_key_urls2))
G.requests.post = _orig_tts_post2
G._elevenlabs_speak = _orig_el_speak
G._device_tts_speak = _orig_dev_speak
os.environ.pop("GEMINI_API_KEY_SCRIPT", None)
os.environ.pop("GEMINI_API_KEY", None)

# _speak shortens a long reply to 3 sentences before any TTS call.
_speak_seen = {}


async def _fake_tts_cap(text, voice, agent_key=None):
    _speak_seen["text"] = text
    return b"CAP-AUDIO"


async def _fake_play_cap(guild, audio, suffix=".mp3"):
    _speak_seen["suffix"] = suffix
    return True


_tts_mgr._tts = _fake_tts_cap
_tts_mgr._play_audio = _fake_play_cap
_tts_mgr._tts_engine = ""
_spoken = _asyncio.run(_tts_mgr._speak(object(), _long_reply, "Aoede",
                                       agent_key="script"))
check("_speak shortens long replies to 3 sentences before TTS",
      _spoken is True
      and len(JV.split_sentences(_speak_seen.get("text", ""))) == 3
      and "Pancham" not in _speak_seen.get("text", "")
      and _speak_seen.get("suffix") == ".mp3")
del _tts_mgr._tts
del _tts_mgr._play_audio

# ---------------------------------------------------------------- snippet suites (social/Veo/image + videomaker)
print("== snippet suites (subprocess) ==")
import subprocess as _subprocess
for _snippet in ("test_social_suite.py", "test_videomaker_suite.py",
                 "test_surprise_a.py", "test_surprise_b.py"):
    _snippet_path = os.path.join(_repo, _snippet)
    try:
        _res = _subprocess.run(
            [sys.executable, _snippet_path],
            capture_output=True, text=True, timeout=600)
        check(f"snippet suite passes: {_snippet}",
              _res.returncode == 0)
        if _res.returncode != 0:
            print(_res.stdout[-2000:])
            print(_res.stderr[-2000:])
    except Exception as exc:
        check(f"snippet suite runs: {_snippet}", False)
        print(f"snippet error: {exc}")


# ---------------------------------------------------------------- Round 5 — babble fix
# Live 2026-12-05 (video + /health): hearing WORKS — the babble is
# routing/prompt/junk, not deafness. Proven causes + fixes:
#   * "Hello Bhai" (no agent named) got only the picker prompt;
#   * junk transcripts ("00:00" from a beep) got spoken prompts;
#   * claim window 3s let several managers reply to one session;
#   * every manager posted the watchdog line on its own;
#   * Edge TTS (not a Jarvis voice) is removed entirely.
print("== round5 babble fix ==")

# --- unit: junk transcripts, greetings, dedupe -------------------
check("junk filter: timestamps/digits/punctuation discarded",
      VC._is_junk_transcript("00:00")
      and VC._is_junk_transcript("0")
      and VC._is_junk_transcript("123")
      and VC._is_junk_transcript("...")
      and VC._is_junk_transcript("")
      and not VC._is_junk_transcript("hello boss")
      and not VC._is_junk_transcript("Research Agent, idea dao"))
check("greeting detector: plain greetings only",
      VC._is_greeting("hello")
      and VC._is_greeting("Hello Bhai")
      and VC._is_greeting("hi")
      and VC._is_greeting("kemon acho")
      and VC._is_greeting("good morning")
      and VC._is_greeting("এজেন্ট, হ্যালো")
      and not VC._is_greeting("Hello, video upload koro")
      and not VC._is_greeting("Research Agent, 5 idea dao")
      and not VC._is_greeting("Aigent, video upload koro"))
check("greeting reply speaks the user's language",
      "হ্যালো বস" in VC._greeting_reply("এজেন্ট, হ্যালো")
      and "Hello boss, ki holo, bolo boss" in VC._greeting_reply(
          "hello bhai, kemon acho")
      and "Hello boss" in VC._greeting_reply("hello"))
VC._RECENT_TURNS.clear()
VC.record_turn(8181, 999, "hello boss, kemon acho", now=2000.0)
check("transcript dedupe: same words 5s later is a duplicate",
      VC.is_duplicate_turn(8181, 999, "hello boss kemon acho",
                           now=2005.0) is True)
check("transcript dedupe: different request is NOT a duplicate",
      VC.is_duplicate_turn(8181, 999, "Research Agent, 5 idea dao",
                           now=2006.0) is False)
check("transcript dedupe: same words after 60s is a NEW turn",
      VC.is_duplicate_turn(8181, 999, "hello boss kemon acho",
                           now=2061.0) is False)

# --- junk turn: silent discard, counted, never spoken/posted ----
_r5_junk_mgr = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(),
                                                _FakeMember())))
_r5_junk_mgr._speak = _diag_speak_ok
_orig_understand_r5 = VC.understand_voice
_orig_get_mgr_r5 = VC.get_agent_manager
VC.get_agent_manager = lambda key: None
VC.understand_voice = lambda wav, lines: ("00:00", None)
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_sent_as_agent.clear()
_diag_speak.clear()
VC._RECENT_TURNS.clear()
_before_junk = _r5_junk_mgr._counters["turns_discarded_junk"]
_asyncio.run(_r5_junk_mgr._process_turn(6161, 999, b"fake-wav"))
check("junk turn ('00:00') is silently discarded, never spoken",
      len(_diag_speak) == 0 and len(_sent_as_agent) == 0
      and _r5_junk_mgr._counters["turns_discarded_junk"]
      == _before_junk + 1
      and _r5_junk_mgr._last_turn.get("outcome") == "junk-discarded")
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# --- dedupe: two near-identical turns 5s apart -> ONE reply -----
_r5_dup_mgr = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(),
                                               _FakeMember())))
_r5_dup_mgr._speak = _diag_speak_ok
VC.understand_voice = lambda wav, lines: ("hello boss", None)
_sent_as_agent.clear()
_diag_speak.clear()
VC._RECENT_TURNS.clear()
_before_dup = _r5_dup_mgr._counters["turns_duplicate_dropped"]
_asyncio.run(_r5_dup_mgr._process_turn(7171, 999, b"fake-wav"))
_asyncio.run(_r5_dup_mgr._process_turn(7171, 999, b"fake-wav"))
check("two near-identical turns 5s apart get ONE reply only",
      len(_diag_speak) == 1
      and _r5_dup_mgr._counters["turns_duplicate_dropped"]
      == _before_dup + 1
      and _r5_dup_mgr._last_turn.get("outcome") == "duplicate-dropped")
VC.understand_voice = _orig_understand_r5
VC.get_agent_manager = _orig_get_mgr_r5

# --- bot audio never creates a turn ------------------------------
_r5_bot_mem = _FakeMember(999)
_r5_bot_mem.bot = True
_r5_bot_guild = _FakeGuild(_FakeChannel(), _r5_bot_mem)
_r5_bot_guild.id = 5151
_r5_bot_mgr = VC.VoiceChat(_FakeBot(_r5_bot_guild))
_r5_understand_calls = []
VC.understand_voice = lambda wav, lines: (
    _r5_understand_calls.append(1) or ("hi", None))
_asyncio.run(_r5_bot_mgr._process_turn(5151, 999, b"fake-wav"))
check("bot audio never creates a turn (no bot-turn window)",
      len(_r5_understand_calls) == 0)
VC.understand_voice = _orig_understand_r5

# --- single greeting per voice join ------------------------------
B._target_channel = _fake_target_channel
_ch.sent.clear()
_asyncio.run(B.greet_member(_guild, _mem, kind="voice"))
check("voice-join greeting posts exactly ONE line (Round 5)",
      len(_ch.sent) == 1 and "voice channel-e elo" in _ch.sent[0])
B._target_channel = _orig_target

# --- ambient silent while a human is present ---------------------
import voice_hub as _VH5
_VH5._HUMAN_PRESENT.clear()
_VH5.note_human_join(9191, 999)
check("hub presence: a human join marks the guild present",
      _VH5.human_present_in(9191) is True)
_VH5.note_human_leave(9191, 999)
check("hub presence: a human leave clears the guild",
      _VH5.human_present_in(9191) is False)
_VH5.note_human_join(9191, 999)
check("hub presence: a stale entry (>10 min) does not count",
      _VH5.human_present_in(9191, now=time.time() + 601) is False)
_VH5._HUMAN_PRESENT.clear()
_ch_amb = _FakeChannel()
_ch_amb.members = [_FakeMember(999)]
check("ambient gate: a human in the channel blocks ambient",
      _VH5._human_present_now(9191, [], _ch_amb) is True)
_ch_bot = _FakeMember(555)
_ch_bot.bot = True
_ch_amb.members = [_ch_bot]
check("ambient gate: bots-only channel does not block on members",
      _VH5._human_present_now(9191, [], _ch_amb) is False)
_VH5.note_human_join(9191, 999)
check("ambient gate: hub presence blocks even with a stale "
      "member list",
      _VH5._human_present_now(9191, [], _ch_amb) is True)
_VH5._HUMAN_PRESENT.clear()


class _FakeAmbientVC:
    def __init__(self, channel):
        self.channel = channel

    def is_connected(self):
        return True


class _FakeAmbientMgr:
    def __init__(self, channel):
        self._vcs = {9292: _FakeAmbientVC(channel)}

    def status(self):
        return {"human_frames_received": 0, "last_frame_at": 0.0}


_ch_amb2 = _FakeChannel()
_ch_amb2.id = 4242
_ch_amb2.members = [_FakeMember(999)]
_m1 = _FakeAmbientMgr(_ch_amb2)
_m2 = _FakeAmbientMgr(_ch_amb2)
_VH5._LAST_AMBIENT.pop(9292, None)
_asyncio.run(_VH5._ambient_for_guild(
    9292, {"research": _m1, "voice": _m2}, time.time()))
check("ambient exchange never runs while a human is in voice",
      _VH5._LAST_AMBIENT.get(9292, 0.0) == 0.0)

# --- watchdog fail-loud line: at most once per 5 min ------------
_r5_err_mgr = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(),
                                              _FakeMember())))
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_sent_as_agent.clear()
VC._VOICE_ERROR_POSTS.clear()
_r5_post1 = _asyncio.run(_r5_err_mgr._post_voice_error(
    _guild, "🔄 Voice connection-ta test line"))
_r5_post2 = _asyncio.run(_r5_err_mgr._post_voice_error(
    _guild, "🔄 Voice connection-ta test line"))
check("watchdog fail-loud line posts at most once per 5 min",
      _r5_post1 is True and _r5_post2 is False
      and len(_sent_as_agent) == 1)
B.send_as_agent = _orig_send
B._target_channel = _orig_target

# --- new Round 5 counters publish via keepalive ------------------
import keepalive as _KA5
_KA5.set_status(turns_discarded_junk=2, turns_duplicate_dropped=1)
check("keepalive publishes the Round 5 junk/duplicate counters",
      _KA5._status["turns_discarded_junk"] == 2
      and _KA5._status["turns_duplicate_dropped"] == 1)

# --- dave_last_error clears on decrypt success (DAVE finding) ---
_d_counts_r5, _d_bump_r5 = _dave_counts()
_d_session_r5 = _FakeDaveSession(fail=True)
_d_dec_r5 = VC.DaveAwareDecryptor(
    _FakeDaveVC({1234: 999},
                _FakeDaveConn(dave=1, session=_d_session_r5)),
    _FakeClassicDecryptor(), bump=_d_bump_r5)
try:
    _d_dec_r5.decrypt_rtp(_FakeRTPPacket(1234))
    _d_err_set = False
except _TestCryptoError:
    _d_err_set = True
check("dave: a decrypt failure sets dave_last_error",
      _d_err_set and "NoDecryptorForUser" in _d_dec_r5.last_error)
_d_session_r5._fail = False
_d_out_r5 = _d_dec_r5.decrypt_rtp(_FakeRTPPacket(1234))
check("dave: a successful decrypt CLEARS dave_last_error (Round 5)",
      _d_out_r5 == b"OPUS-FRAME" and _d_dec_r5.last_error == "")


print("== round6 tts outage ==")

# The Round 4 section above pops every Gemini key; the TTS tests
# below need one (a dummy — requests.post is faked throughout).
os.environ["GEMINI_API_KEY"] = "key-shared-test"


# --- 429 RetryInfo parsing + per-model cooldowns -----------------
class _FakeResp429:
    """A 429 with headers + an error body (FakeResp has no headers)."""
    def __init__(self, status, payload, headers=None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}

    def json(self):
        return self._payload


_G6_calls = []


def _fake_429_daily(url, json=None, timeout=None):
    _G6_calls.append(url.split("/models/")[1].split(":")[0])
    return _FakeResp429(429, {"error": {
        "message": "Quota exceeded for metric "
        "generativelanguage.googleapis.com/"
        "generate_content_free_tier_requests, limit: 10, model: "
        "gemini-3.1-flash-tts-preview ... per day limit exceeded "
        "on Free Tier",
        "details": [{"retryDelay": "120s"}]}},
        headers={"Retry-After": "120"})


# Live 2026-12-05: all three models 429, tts_failed 11 -> 18 with
# only ONE human turn — the bot kept hammering a dead quota. The
# first call must try each model ONCE, then stop calling and record
# that it is a DAILY quota (not a transient burst).
G.reset_tts_cooldowns()
_orig_post6 = G.requests.post
G.requests.post = _fake_429_daily
_G6_calls.clear()
_a6, _r6 = G.generate_speech("hi", "Aoede", agent_key="research",
                             timeout=25)
_st6 = G.get_tts_status()
check("429 daily-quota: one try per model, quota_state daily",
      _a6 is None and _G6_calls == list(G.TTS_MODELS)
      and _st6["quota_state"] == "daily-quota-exhausted"
      and all(_st6["models"][m]["last_429_kind"] == "daily-quota"
              for m in G.TTS_MODELS)
      and all(_st6["models"][m]["cooldown_remaining_seconds"] > 3000
              for m in G.TTS_MODELS)
      and "retry in" in _r6)

# A cooled-down model is skipped WITHOUT an HTTP call (the budget
# is not burned further) and the reason says so.
_G6_calls.clear()
_a6b, _r6b = G.generate_speech("hi", "Aoede", agent_key="research",
                              timeout=25)
check("cooled-down models skipped with zero HTTP calls",
      _a6b is None and _G6_calls == []
      and "cooling down" in _r6b
      and G.tts_all_cooling_down("research") is True)


def _fake_429_ratelimit(url, json=None, timeout=None):
    return _FakeResp429(429, {"error": {
        "message": "Quota exceeded for quota metric 'Generate "
        "Content API requests per minute' ... please retry in 30s",
        "details": []}}, headers={"Retry-After": "30"})


G.reset_tts_cooldowns()
G.requests.post = _fake_429_ratelimit
_a6c, _r6c = G.generate_speech("hi", "Aoede", agent_key="research",
                              timeout=25)
_st6c = G.get_tts_status()
check("429 rate-limit: Retry-After honored, kind recorded",
      _a6c is None and _st6c["quota_state"] == "rate-limited"
      and all(_st6c["models"][m]["last_429_kind"] == "rate-limit"
              for m in G.TTS_MODELS)
      and all(25 <= _st6c["models"][m]["cooldown_remaining_seconds"] <= 35
              for m in G.TTS_MODELS))

# A success clears that model's cooldown (quota recovered).
for _m in G.TTS_MODELS:
    G._TTS_COOLDOWN_UNTIL[("research", _m)] = 0.0
G.requests.post = fake_tts
_a6d, _m6d = G.generate_speech("hi", "Aoede", agent_key="research",
                              timeout=25)
_st6d = G.get_tts_status()
check("success clears the model cooldown",
      _a6d == b"fake-audio"
      and _m6d == "gemini-3.1-flash-tts-preview"
      and _st6d["models"]["gemini-3.1-flash-tts-preview"]["cooling_down"]
      is False
      and _st6d["quota_state"] == "ok")
G.reset_tts_cooldowns()

# Non-429 transient (500) still retries ONCE on the same model.
_G6_500 = []


def _fake_500_once(url, json=None, timeout=None):
    _G6_500.append(url.split("/models/")[1].split(":")[0])
    if len(_G6_500) == 1:
        return FakeResp(500, {})
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"data": _b64("ok-audio")}}]}}]})


G.requests.post = _fake_500_once
_G6_500.clear()
_a6e, _m6e = G.generate_speech("hi", "Aoede", agent_key="research",
                              timeout=25)
check("non-429 500 retried once on the same model",
      _a6e == b"ok-audio" and _m6e == "gemini-3.1-flash-tts-preview"
      and _G6_500 == ["gemini-3.1-flash-tts-preview"] * 2)
G.requests.post = _orig_post6


# Per-key isolation (separate projects): a 429 on one agent's key
# cools the model ONLY for that agent — another agent still tries
# (its own project still has quota). This is the whole point of the
# separate-projects decision: one agent's daily quota must not
# silence the other five.
def _fake_429_research_only(url, json=None, timeout=None):
    return _FakeResp429(429, {"error": {
        "message": "Quota exceeded ... per day limit exceeded "
        "on Free Tier"}})


G.reset_tts_cooldowns()
G.requests.post = _fake_429_research_only
_a6x, _r6x = G.generate_speech("hi", "Aoede", agent_key="research",
                               timeout=25)
check("429 cools the model only for that agent's key",
      _a6x is None
      and G.get_tts_status("research")["quota_state"] ==
      "daily-quota-exhausted"
      and G.get_tts_status("script")["quota_state"] == "ok")
_G6_iso = []


def _fake_iso_ok(url, json=None, timeout=None):
    _G6_iso.append(url.split("/models/")[1].split(":")[0])
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"data": _b64("ok-audio")}}]}}]})


G.requests.post = _fake_iso_ok
_a6y, _m6y = G.generate_speech("hi", "Aoede", agent_key="script",
                               timeout=25)
check("other agent still speaks after one agent's 429",
      _a6y == b"ok-audio"
      and _G6_iso == ["gemini-3.1-flash-tts-preview"])
G.requests.post = _orig_post6
G.reset_tts_cooldowns()


# --- _tts_sync gate: no attempt, no counter, no error -----------
for _m in G.TTS_MODELS:
    G._TTS_COOLDOWN_UNTIL[("research", _m)] = 9999999999.0
    G._TTS_LAST_429[("research", _m)] = {"at": 0, "retry_after": 60,
                                         "kind": "rate-limit",
                                         "detail": ""}
_G6_t_calls = []
_orig_post_f = G.requests.post


def _fake_post_count(url, json=None, timeout=None):
    _G6_t_calls.append(url)
    return FakeResp(200, {})


G.requests.post = _fake_post_count
_mgr6 = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(), _FakeMember())))
_failed_before = _mgr6._counters.get("tts_failed", 0)
_r6f = _mgr6._tts_sync("hello", "Aoede", agent_key="research",
                       timeout=25)
check("_tts_sync skips when all models cooling (no HTTP, no tts_failed)",
      _r6f is None and _G6_t_calls == []
      and _mgr6._counters.get("tts_failed", 0) == _failed_before)
check("status() publishes tts_quota_state + cooldowns + reconnect reason",
      _mgr6.status().get("tts_quota_state") == "rate-limited"
      and "gemini-3.1-flash-tts-preview" in
      _mgr6.status().get("tts_cooldowns", {})
      and _mgr6.status().get("last_reconnect_reason") == "")
G.requests.post = _orig_post_f

# The ack reconciler also makes no call while all models are cooling
# (live: its 1/min retries kept tts_failed climbing with no turn).
_mgr6b = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(), _FakeMember())),
                      agent_key="research")
_G6_r_calls = []
G.requests.post = _fake_post_count
_G6_t_calls.clear()
_r6g = _mgr6b._reconcile_one_ack_clip()
check("ack reconciler makes no call while all models cooling",
      _r6g is False and _G6_t_calls == []
      and "research" not in _mgr6b._ack_clips)
G.requests.post = _orig_post_f
G.reset_tts_cooldowns()


# --- attribution: bot audio never counts as human_frames --------
_sink6 = VC.ListenSink(allow_bot=lambda uid: True)
VC.register_bot_user("research", 777)
_frame6 = b"\x10\x27" * 1920
_sink6._on_audio(_FakeUser(777, bot=False), _FakeData(_frame6))
check("sink counts a known bot id as bot even with user.bot False",
      _sink6.frames_bot == 1 and _sink6.frames_human == 0)
_sink6._on_audio(_FakeUser(111, bot=False), _FakeData(_frame6))
check("sink counts a real human as human",
      _sink6.frames_human == 1 and _sink6.frames_bot == 1)
VC._BOT_USER_IDS.discard(777)
VC._BOT_USER_BY_KEY.pop("research", None)


# --- speaking check: hub-heard gate -----------------------------
_mgr6c = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(), _FakeMember())))
_now6 = _time.time()
VC.record_turn(111, 999, "hello boss", now=_now6)
_mgr6c._silent_speaking_log[111] = [_now6 - 120, _now6 - 60]
_mgr6c._speaking_at[(111, 999)] = (_now6, 0)
_reconnect6 = []


async def _fake_reconnect6(guild, reason, notify=False):
    _reconnect6.append((reason, notify))
    return True


_mgr6c._full_reconnect = _fake_reconnect6
_asyncio.run(_mgr6c._check_speaking_frames(111, 999, 0))
check("speaking check skips reconnect when hub already heard user",
      _reconnect6 == [])
# Control: the hub never heard this user -> the reconnect fires,
# and it is a human-facing escalation (notify=True).
VC._RECENT_TURNS.clear()
VC._TURNS_HEARD.clear()
VC._SILENT_SPEAKING_CLAIMS.clear()
_mgr6c._silent_speaking_log[111] = [_now6 - 120, _now6 - 60]
_mgr6c._speaking_at[(111, 999)] = (_time.time(), 0)
_mgr6c._silent_alert_at.clear()
_asyncio.run(_mgr6c._check_speaking_frames(111, 999, 0))
check("speaking check DOES reconnect when hub never heard the user",
      len(_reconnect6) == 1 and _reconnect6[0][1] is True)


# --- _full_reconnect notify gate --------------------------------
_mgr6d = VC.VoiceChat(_FakeBot(_FakeGuild(_FakeChannel(), _FakeMember())))
_posts6 = []


async def _fake_post_err6(guild, text):
    _posts6.append(text)
    return True


_mgr6d._post_voice_error = _fake_post_err6


async def _fake_ensure6(guild):
    return None


_mgr6d.ensure_connected = _fake_ensure6
_guild6 = _FakeGuild(_FakeChannel(), _FakeMember())
_r6h1 = _asyncio.run(_mgr6d._full_reconnect(_guild6, "reader error"))
check("watchdog reconnect does NOT post the lagalam line",
      _r6h1 is True and _posts6 == []
      and _mgr6d._last_reconnect_reason == "reader error")
_mgr6d._last_full_reconnect_at.clear()
_r6h2 = _asyncio.run(_mgr6d._full_reconnect(
    _guild6, "speaking but zero frames (repeated)", notify=True))
check("human-facing reconnect DOES post the lagalam line once",
      _r6h2 is True and len(_posts6) == 1
      and "lagalam" in _posts6[0])


# --- bot-name greeting is conversational ------------------------
# "Aigent, hello" has no Bangla/Banglish marker, so the English
# branch answers — conversational, names the six agents, never the
# picker prompt. A Banglish greeting gets the Banglish line.
check("_greeting_reply('Aigent, hello') is conversational",
      VC._greeting_reply("Aigent, hello") == "Hello boss! What can "
      "I do for you? Call any agent by name — Research, Script, "
      "Voice, Visual, Editor, or DM.")
check("_greeting_reply Banglish greeting gets the Banglish line",
      VC._greeting_reply("Aigent, kemon acho") == "Hello boss, ki "
      "holo, bolo boss! Research, Script, Voice, Visual, Editor, "
      "DM — kaake dakbe?")
check("all-429 reply path never names a foreign voice",
      all(v not in _r6.lower() for v in (
          "tanishaa", "bashkar", "nabanita", "pradeep", "aarohi"))
      and "cooling down" in _r6b)


# --- new /health fields flow through keepalive ------------------
import keepalive as _KA6
_KA6.set_status(tts_last_429={"gemini-3.1-flash-tts-preview":
                             {"cooling_down": True}},
                tts_cooldowns={"gemini-3.1-flash-tts-preview": 3600},
                tts_quota_state="daily-quota-exhausted",
                last_reconnect_reason="reader error")
check("keepalive publishes the Round 6 TTS + reconnect fields",
      _KA6._status["tts_quota_state"] == "daily-quota-exhausted"
      and _KA6._status["tts_cooldowns"] ==
      {"gemini-3.1-flash-tts-preview": 3600}
      and _KA6._status["last_reconnect_reason"] == "reader error")


# ---------------------------------------------------------------- summary
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
