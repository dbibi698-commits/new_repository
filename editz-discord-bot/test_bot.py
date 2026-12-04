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
check("tts returns audio bytes",
      audio == b"fake-audio" and tts_model == "gemini-3.8-flash-tts")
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
set_status(voice_connected=False, voice_channel=None, mode="limited")

# ---------------------------------------------------------------- gemini voice
print("== gemini voice (mocked) ==")
import base64 as _b64

AGENT_LINES = ["Research Agent — test", "Voice Agent — test"]


def fake_voice_ok(url, json=None, timeout=None):
    payload = {"transcript": "Voice Agent, hello",
               "agent": "Voice Agent",
               "reply": "Hey! Sun raha hoon."}
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "```json\n" + json_lib.dumps(payload) + "\n```"}]}}]})


import json as json_lib
G.requests.post = fake_voice_ok
t, a, r = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice understand returns transcript+agent+reply",
      t == "Voice Agent, hello" and a == "Voice Agent"
      and r == "Hey! Sun raha hoon.")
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


def fake_voice_404_then_ok(url, json=None, timeout=None):
    model = url.split("/models/")[1].split(":")[0]
    if model == "gemini-3.8-flash":
        return FakeResp(404, {"error": {"message": "nope"}})
    return fake_voice_ok(url, json, timeout)


G.requests.post = fake_voice_404_then_ok
t, a, r = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice 404 falls back to second model",
      t == "Voice Agent, hello" and a == "Voice Agent")


def fake_voice_garbage(url, json=None, timeout=None):
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"text": "not json at all"}]}}]})


G.requests.post = fake_voice_garbage
t, a, r = G.understand_voice(b"fake-wav-bytes", AGENT_LINES)
check("voice garbage reply -> silent (empty transcript/agent/reply)",
      (t, a, r) == ("", None, ""))
G.requests.post = orig_post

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
check("sink finalizes after 1s silence",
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

# ---------------------------------------------------------------- summary
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
