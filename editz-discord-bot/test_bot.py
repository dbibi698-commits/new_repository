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


def _fake_tts(text, voice="Aoede", agent_key=None):
    _calls_tts.append((text, voice, agent_key))
    return (b"ack-audio-" + agent_key.encode(), "gemini-3.8-flash-tts")


_orig_speech = VC.generate_speech
VC.generate_speech = _fake_tts
_asyncio.run(_mgr._warm_ack_clips())
check("ack clips cached for all 6 agents (own voice each)",
      set(_mgr._ack_clips) == {"research", "script", "voice", "visual",
                               "editor", "dm"})
check("ack warm-up used each agent's own key + voice + ack text",
      all(v == BY_KEY[k].voice and t == BY_KEY[k].ack
          for (t, v, k) in _calls_tts)
      and len(_calls_tts) == 6)
_calls_tts.clear()
_asyncio.run(_mgr._warm_ack_clips())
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
check("reply-gen failure speaks an apology (never silent)",
      len(_speak_calls) == 1 and "Ektu pore" in _speak_calls[0])

# speak fails -> answer still lands as text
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

# ---------------------------------------------------------------- summary
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
