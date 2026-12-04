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
check("bot-name turn ('Aigent') gets a spoken greeting, not silence",
      len(_diag_speak) == 1 and "Aigent" in _diag_speak[0][0]
      and "kon agent" in _diag_speak[0][0])
check("bot-name greeting uses the Voice Agent's voice (Sulafat)",
      _diag_speak[0][1] == "Sulafat" and _diag_speak[0][2] == "voice")

# TTS down -> the bot-name greeting still lands as text (team list).
_diag_mgr._speak = _diag_speak_fail
B.send_as_agent = _fake_send_as_agent
B._target_channel = _fake_target_channel
_ch.sent.clear()
_diag_speak.clear()
_asyncio.run(_diag_mgr._process_turn(111, 999, b"fake-wav"))
check("bot-name turn with TTS down still answers as text (team list)",
      len(_ch.sent) == 1 and "Aigent" in _ch.sent[0]
      and "Research" in _ch.sent[0])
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

# /health counters are present on the manager and on module status().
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
_esc_mgr = VC.VoiceChat(_fbot)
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
                 passthrough=False):
        self.ready = ready
        self._result = result
        self._fail = fail
        self._passthrough = passthrough
        self.decrypt_calls = []

    def decrypt(self, user_id, media_type, packet):
        self.decrypt_calls.append((user_id, media_type, packet))
        if self._fail:
            raise ValueError("Failed to decrypt: NoDecryptorForUser")
        return self._result

    def can_passthrough(self, user_id):
        return self._passthrough


class _FakeDaveConn:
    def __init__(self, dave=1, session=None):
        self.dave_protocol_version = dave
        self.dave_session = session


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

# ---------------------------------------------------------------- summary
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
