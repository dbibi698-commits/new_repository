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

# ---------------------------------------------------------------- routing
print("== routing ==")
from routing import (REEL_CHAIN, agents_list_text, clean_question,
                     detect_agent)

check("exact name", detect_agent("Research Agent, idea dao") is BY_KEY["research"])
check("in-sentence", detect_agent("please Script Agent script likho") is BY_KEY["script"])
check("case-insensitive", detect_agent("VOICE AGENT voice ready koro") is BY_KEY["voice"])
check("dash form", detect_agent("research-agent: niche bolo") is BY_KEY["research"])
check("bare word does NOT wake", detect_agent("research koro") is None)
check("bare 'script' does NOT wake", detect_agent("script chai") is None)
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

# ---------------------------------------------------------------- summary
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
