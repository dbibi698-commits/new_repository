# -*- coding: utf-8 -*-
"""
Standalone test suite for Surprise B (no real API calls, no network).

Run:  python3 test-snippets-surprise-b.py
Pattern: check(name, condition) + summary at the end. Exit code 0
only when EVERY check passes.
"""

import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import autopost
import bossmode
import crosspost
import dmfunnels
import livevoice
import repurpose
import reuse
import stock

PASSED = 0
FAILED = 0
FAILURES = []


def check(name, condition):
    global PASSED, FAILED
    if condition:
        PASSED += 1
        print(f"  PASS {name}")
    else:
        FAILED += 1
        FAILURES.append(name)
        print(f"  FAIL {name}")


def summary():
    total = PASSED + FAILED
    print(f"\n{PASSED}/{total} passed")
    if FAILED:
        print("FAILED:")
        for name in FAILURES:
            print(f"  - {name}")
        sys.exit(1)
    print("ALL GREEN ✅")
    sys.exit(0)


# ---------------------------------------------------------------- fake Gemini

def fake_gen_ok(prompt):
    return ('{"safe": true, "reasons": []}', "gemini-3.8-flash")


def fake_gen_unsafe(prompt):
    return ('{"safe": false, "reasons": ["stolen content lagche"]}',
            "gemini-3.8-flash")


def fake_gen_garbage(prompt):
    return ("eta kono JSON na, just kotha", "gemini-3.8-flash")


def fake_gen_raises(prompt):
    raise RuntimeError("Gemini down")


def fake_gen_plan(prompt):
    return ("research: Trending fitness topic ber koro\n"
            "script: 60s script likho hook soho\n"
            "voice: Voiceover banao\n"
            "visual: Visual ready koro\n"
            "editor: Video assemble koro\n"
            "dm: Post + DM funnel ready koro", "gemini-3.8-flash")


def fake_gen_funnel(prompt):
    return ("Sure! Details pathacchi, ektu wait koro.\n"
            "Link-ta ekhane — ar kichu lagle bolo!", "gemini-3.8-flash")


def fake_gen_package(prompt):
    return (json.dumps({
        "instagram": {"title": "IG title", "description": "IG caption #fun",
                      "hashtags": ["#fun", "#reel"]},
        "youtube": {"title": "YT title", "description": "YT full desc",
                    "hashtags": ["#fun"]},
        "facebook": {"title": "FB title", "description": "FB post, kemon laglo?",
                     "hashtags": ["#fun"]},
    }), "gemini-3.8-flash")


# ================================================================ autopost
print("\n== autopost ==")
check("cap is 5", autopost.AUTOPOST_DAILY_CAP == 5)
today = autopost.today_ist()
st = {"enabled": False, "posted_today": 0, "date": today}
ok, reason = autopost.can_autopost(st, today)
check("default OFF blocks", ok is False and "OFF" in reason)
st2 = {"enabled": True, "posted_today": 5, "date": today}
ok, reason = autopost.can_autopost(st2, today)
check("cap 5 blocks 6th", ok is False and "cap" in reason.lower())
st3 = {"enabled": True, "posted_today": 4, "date": today}
ok, _ = autopost.can_autopost(st3, today)
check("4/5 allows", ok is True)
st_old = {"enabled": True, "posted_today": 5, "date": "2000-01-01"}
ok, _ = autopost.can_autopost(st_old, today)
check("new day auto-reset allows", ok is True)
ok, _ = autopost.can_autopost(None, today)
check("None state safe (OFF)", ok is False)

ok, reasons = autopost.self_check("Nice reel", "desc", "cap", fake_gen_ok)
check("self_check safe passes", ok is True)
ok, reasons = autopost.self_check("Nice reel", "desc", "cap", fake_gen_unsafe)
check("self_check unsafe fails", ok is False and "stolen" in reasons[0])
ok, _ = autopost.self_check("Nice reel", "desc", "cap", fake_gen_garbage)
check("self_check garbage fails closed", ok is False)
ok, _ = autopost.self_check("Nice reel", "desc", "cap", fake_gen_raises)
check("self_check Gemini error fails closed", ok is False)
ok, _ = autopost.self_check("", "desc", "cap", fake_gen_ok)
check("self_check empty title fails", ok is False)
ok, reasons = autopost.self_check("Free movie download now", "desc", "cap",
                                  fake_gen_ok)
check("self_check risky word fails", ok is False)
ok, _ = autopost.self_check("Title", "desc", "cap", None)
check("self_check no generate_fn fails closed", ok is False)

with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "autopost.json")
    check("load missing file = OFF default",
          autopost.load_state(path)["enabled"] is False)
    s = autopost.enable_autopost(path)
    check("enable works + persists",
          s["enabled"] is True and autopost.load_state(path)["enabled"] is True)
    s = autopost.log_post(s, path)
    check("log_post increments", s["posted_today"] == 1)
    s = autopost.disable_autopost(path)
    check("disable kill-switch works",
          s["enabled"] is False and autopost.load_state(path)["enabled"] is False)
    with open(path, "w") as fh:
        fh.write("{corrupt json")
    check("corrupt state file never raises, default OFF",
          autopost.load_state(path)["enabled"] is False)
    status = autopost.format_status({"enabled": True, "posted_today": 2,
                                     "date": today}, today)
    check("format_status mentions count", "2/5" in status)

# ================================================================ reuse
print("\n== reuse ==")


def yt_cc(video_id):
    return {"items": [{"status": {"license": "creativeCommon"},
                       "snippet": {"channelTitle": "Creator One",
                                   "description": "My video"}}]}


def yt_standard(video_id):
    return {"items": [{"status": {"license": "youtube"},
                       "snippet": {"channelTitle": "Creator Two",
                                   "description": "My video"}}]}


def yt_free_desc(video_id):
    return {"items": [{"status": {"license": "youtube"},
                       "snippet": {"channelTitle": "Creator Three",
                                   "description": "Free to use, no copyright!"}}]}


def yt_missing(video_id):
    return {"items": []}


def yt_raises(video_id):
    raise RuntimeError("API down")


p = reuse.check_permission("abc123", yt_cc)
check("CC license allowed", p["allowed"] is True)
check("CC creator captured", p["creator_name"] == "Creator One")
check("CC original url", p["original_url"] == "https://www.youtube.com/watch?v=abc123")
p = reuse.check_permission("abc123", yt_standard)
check("standard license denied", p["allowed"] is False)
check("standard reason says skip", "standard license" in p["reason"])
p = reuse.check_permission("abc123", yt_free_desc)
check("free-to-use description allowed", p["allowed"] is True)
p = reuse.check_permission("abc123", yt_missing)
check("missing video denied", p["allowed"] is False)
p = reuse.check_permission("abc123", yt_raises)
check("API error = doubt = skip", p["allowed"] is False)
p = reuse.check_permission("", yt_cc)
check("empty id denied", p["allowed"] is False)

called = []
def spy_downloader(video_id):
    called.append(video_id)
    return b"FAKEVIDEO"

data, reason = reuse.download_cc_video(
    "abc123", {"allowed": False, "reason": "standard license — skip"},
    downloader_fn=spy_downloader)
check("downloader NEVER called when not allowed",
      data is None and called == [])
data, reason = reuse.download_cc_video(
    "abc123", {"allowed": True, "reason": "CC"}, downloader_fn=spy_downloader)
check("downloader called when allowed",
      data == b"FAKEVIDEO" and called == ["abc123"])
data, reason = reuse.download_cc_video(
    "abc123", {"allowed": True}, downloader_fn=lambda vid: (_ for _ in ()).throw(RuntimeError("boom")))
check("downloader failure returns None, no raise", data is None)

refusal = reuse.refuse_instagram()
check("refuse_instagram plain refusal",
      "download kora jabe na" in refusal and "Instagram" in refusal)
attr = reuse.build_attribution({"creator_name": "Creator One",
                                "original_url": "https://www.youtube.com/watch?v=abc123"})
check("attribution has creator + url",
      "Creator One" in attr and "youtube.com/watch?v=abc123" in attr)

with tempfile.TemporaryDirectory() as tmp:
    log = os.path.join(tmp, "reuse-decisions.jsonl")
    ok = reuse.log_decision("abc123", {"license": "creativeCommon",
                                       "downloaded": True,
                                       "why": "CC — allowed"}, log_path=log)
    check("log_decision writes", ok is True)
    with open(log) as fh:
        entry = json.loads(fh.readline())
    check("log entry fields",
          entry["video_id"] == "abc123" and entry["license"] == "creativeCommon"
          and entry["downloaded"] is True and "time_ist" in entry)

# ================================================================ stock
print("\n== stock ==")


def fake_pexels(url, headers=None):
    assert "pexels" in url
    assert headers and headers.get("Authorization") == "PEXELSKEY"
    return {"videos": [
        {"duration": 12,
         "user": {"name": "Pexels Photog"},
         "video_files": [
             {"link": "https://pexels.test/2160.mp4", "height": 2160},
             {"link": "https://pexels.test/1080.mp4", "height": 1080},
             {"link": "https://pexels.test/720.mp4", "height": 720},
         ]},
        {"duration": 8, "user": {"name": "Second"},
         "video_files": [{"link": "https://pexels.test/720b.mp4", "height": 720}]},
    ]}


def fake_pixabay(url, params=None):
    assert "pixabay" in url
    assert params and params.get("key") == "PIXABAYKEY"
    return {"hits": [
        {"duration": 10, "user": "Pixabay User",
         "videos": {"large": {"url": "https://pixabay.test/large.mp4", "height": 1920},
                    "medium": {"url": "https://pixabay.test/med.mp4", "height": 720},
                    "small": {"url": "https://pixabay.test/small.mp4", "height": 360}}},
    ]}


old_env = dict(os.environ)
os.environ.pop("PEXELS_API_KEY", None)
os.environ.pop("PIXABAY_API_KEY", None)
res, reason = stock.search_pexels("city", api_get_fn=fake_pexels)
check("pexels missing key -> not configured",
      res == [] and "not configured" in reason)
res, reason = stock.search_pixabay("city", api_get_fn=fake_pixabay)
check("pixabay missing key -> not configured",
      res == [] and "not configured" in reason)
res, reason = stock.search_stock("city", api_get_fn=fake_pexels)
check("search_stock both missing -> not configured",
      res == [] and "not configured" in reason)
os.environ["PEXELS_API_KEY"] = "PEXELSKEY"
os.environ["PIXABAY_API_KEY"] = "PIXABAYKEY"
res, reason = stock.search_pexels("city", api_get_fn=fake_pexels)
check("pexels picks <=1080p file (1080, not 2160)",
      len(res) == 2 and res[0]["url"] == "https://pexels.test/1080.mp4")
check("pexels result fields",
      res[0]["duration"] == 12 and res[0]["photographer"] == "Pexels Photog")
res, reason = stock.search_pixabay("city", api_get_fn=fake_pixabay)
check("pixabay picks <=1080p file (720, not 1920)",
      len(res) == 1 and res[0]["url"] == "https://pixabay.test/med.mp4")
check("pixabay result fields",
      res[0]["duration"] == 10 and res[0]["photographer"] == "Pixabay User")
res, reason = stock.search_stock("city", api_get_fn=lambda *a, **k: (
    fake_pexels(*a, **k) if "pexels" in a[0] else fake_pixabay(*a, **k)))
check("search_stock combines both providers", len(res) == 3)
data, reason = stock.download_stock(
    "https://pexels.test/1080.mp4",
    downloader_fn=lambda url: b"STOCKBYTES")
check("download_stock injected downloader", data == b"STOCKBYTES")
data, reason = stock.download_stock(
    "https://x.test/v.mp4",
    downloader_fn=lambda url: (_ for _ in ()).throw(RuntimeError("net down")))
check("download_stock failure no raise", data is None)
data, reason = stock.download_stock("", downloader_fn=lambda url: b"x")
check("download_stock empty url", data is None)
os.environ.clear()
os.environ.update(old_env)

# ================================================================ repurpose
print("\n== repurpose ==")
segs = repurpose.pick_segments(90, [{"time": 28, "text": "big moment"},
                                    {"time": 62, "text": "final twist"}])
check("pick_segments returns 3", len(segs) == 3)
check("hook is first 15s", segs[0]["start"] == 0 and segs[0]["end"] == 15
      and segs[0]["label"] == "hook")
check("peaks spread across video",
      segs[1]["start"] >= 15 and segs[2]["start"] > segs[1]["start"])
check("peak snapped near cue", abs(segs[1]["start"] - 28) <= 1
      or abs(segs[2]["start"] - 62) <= 1)
check("segments sorted by start",
      [s["start"] for s in segs] == sorted(s["start"] for s in segs))
segs_short = repurpose.pick_segments(30, [])
check("short video still 3 segments", len(segs_short) == 3)
try:
    repurpose.pick_segments(0, [])
    check("zero duration raises", False)
except ValueError:
    check("zero duration raises", True)


def fake_ffmpeg(video_bytes, segment, caption):
    assert video_bytes == b"VIDEOBYTES"
    return b"SHORT:" + str(segment["start"]).encode()


out = repurpose.cut_shorts(b"VIDEOBYTES", segs, ffmpeg_fn=fake_ffmpeg)
check("cut_shorts returns 3 (bytes, caption)",
      len(out) == 3 and out[0][0].startswith(b"SHORT:")
      and isinstance(out[0][1], str))
def bad_ffmpeg(video_bytes, segment, caption):
    raise RuntimeError("ffmpeg exploded")
try:
    repurpose.cut_shorts(b"VIDEOBYTES", segs, ffmpeg_fn=bad_ffmpeg)
    check("cut_shorts failure raises VideoMakerError", False)
except repurpose.VideoMakerError:
    check("cut_shorts failure raises VideoMakerError", True)
try:
    repurpose.cut_shorts(b"", segs, ffmpeg_fn=fake_ffmpeg)
    check("cut_shorts empty video raises", False)
except repurpose.VideoMakerError:
    check("cut_shorts empty video raises", True)

# ================================================================ bossmode
print("\n== bossmode ==")
plan = bossmode.build_day_plan("fitness", fake_gen_plan)
check("build_day_plan 6 ordered steps",
      [s["step"] for s in plan["steps"]] == bossmode.DAY_STEPS)
check("build_day_plan uses Gemini tasks",
      "Trending fitness" in plan["steps"][0]["task"])
plan2 = bossmode.build_day_plan("fitness", fake_gen_raises)
check("Gemini failure -> default plan",
      len(plan2["steps"]) == 6 and plan2["steps"][0]["task"] == bossmode.DEFAULT_TASKS["research"])
plan3 = bossmode.build_day_plan("fitness", None)
check("no generate_fn -> default plan", len(plan3["steps"]) == 6)
plan4 = bossmode.build_day_plan("", fake_gen_plan)
check("empty niche defaults", plan4["niche"] == "general")

narrated = []
def runner(step):
    if step["step"] == "voice":
        return False, "TTS fail korlo"
    return True, "ok"
result = bossmode.run_day_plan(plan2, runner, narrate_fn=narrated.append)
check("run_day_plan continues after failure",
      len(result["done"]) == 5 and len(result["failed"]) == 1)
check("failed step recorded", result["failed"][0]["step"] == "voice")
check("narrate before each step + loud failure",
      len(narrated) == 12 and any("FAIL" in m for m in narrated))
check("narrate covers all 6 steps",
      sum(1 for m in narrated if m.startswith("⏳ Step")) == 6)
summary_text = bossmode.format_day_summary(result)
check("summary shows 5/6 + failure",
      "5/6" in summary_text and "voice" in summary_text.lower())
ok_plan = bossmode.run_day_plan(plan2, lambda s: (True, "ok"),
                                narrate_fn=lambda m: None)
check("all-done summary celebrates",
      "🎉" in bossmode.format_day_summary(ok_plan))

# ================================================================ dmfunnels
print("\n== dmfunnels ==")
f = dmfunnels.draft_funnel("LINK", "course link", fake_gen_funnel)
check("draft_funnel keyword lowercased", f.keyword == "link")
check("draft_funnel 2 replies from Gemini",
      len(f.replies) == 2 and "wait" in f.replies[0].lower())
f2 = dmfunnels.draft_funnel("price", "", fake_gen_raises)
check("draft_funnel Gemini fail -> default replies",
      len(f2.replies) == 2 and "price" in f2.replies[0].lower())
funnels = [dmfunnels.KeywordFunnel("link", ["r1", "r2"], enabled=True),
           dmfunnels.KeywordFunnel("price", ["p1", "p2"], enabled=False)]
check("match_funnel case-insensitive substring",
      dmfunnels.match_funnel("Can I get the LINK please?", funnels) is funnels[0])
check("match_funnel disabled funnel not matched",
      dmfunnels.match_funnel("what is the price?", funnels) is None)
check("match_funnel no match -> None",
      dmfunnels.match_funnel("hello there", funnels) is None)
ok, _ = dmfunnels.can_auto_send(funnels[0], 5)
check("can_auto_send within 24h", ok is True)
ok, reason = dmfunnels.can_auto_send(funnels[0], 25)
check("can_auto_send after 24h blocked", ok is False and "24" in reason)
ok, _ = dmfunnels.can_auto_send(funnels[1], 5)
check("can_auto_send disabled blocked", ok is False)
ok, _ = dmfunnels.can_auto_send(None, 5)
check("can_auto_send None funnel blocked", ok is False)
summ = dmfunnels.funnel_summary(funnels)
check("funnel_summary lists both", "link" in summ and "price" in summ)
check("funnel_summary empty", "Kono DM funnel" in dmfunnels.funnel_summary([]))

# ================================================================ livevoice
print("\n== livevoice ==")
check("livevoice module imports without websockets crash", True)
os.environ.pop("LIVE_VOICE", None)
check("LIVE_VOICE default OFF", livevoice.live_voice_enabled() is False)
sess, reason = livevoice.start_live_voice(api_key="x")
check("flag OFF -> None session + fallback reason",
      sess is None and "request/response TTS" in reason)
os.environ["LIVE_VOICE"] = "1"
sess, reason = livevoice.start_live_voice(api_key="")
check("flag ON + no key -> None + fallback, no crash",
      sess is None and "request/response TTS" in reason)
os.environ.pop("LIVE_VOICE", None)
s2 = livevoice.LiveVoiceSession(api_key="")
try:
    s2.connect()
    check("connect without key/websockets raises RuntimeError", False)
except RuntimeError as exc:
    check("connect without key/websockets raises RuntimeError",
          "websockets not installed" in str(exc) or "key" in str(exc).lower())
try:
    s2.send_audio_chunk(b"\x00\x01")
    check("send without connect raises", False)
except RuntimeError:
    check("send without connect raises", True)
s2.close()
check("close never raises", True)
src = open(os.path.join(HERE, "livevoice.py")).read()
check("no millisecond full-reply claim in livevoice",
      "20ms" not in src and "30ms" not in src and "40ms" not in src)
check("fallback rule in docstring",
      "request/response" in src and "FALLBACK" in src)

# ================================================================ crosspost
print("\n== crosspost ==")
pkgs, missing = crosspost.tune_package("", "desc", ["#a"], fake_gen_package)
check("empty title -> all 3 missing",
      pkgs == {} and sorted(missing) == ["facebook", "instagram", "youtube"])
pkgs, missing = crosspost.tune_package("My Reel", "A great reel",
                                       ["fun", "reel"], fake_gen_package)
check("Gemini package parsed for all 3",
      set(pkgs) == {"instagram", "youtube", "facebook"} and missing == [])
check("IG package from Gemini",
      pkgs["instagram"]["title"] == "IG title" and "#fun" in pkgs["instagram"]["hashtags"])
pkgs, missing = crosspost.tune_package("My Reel", "A great reel",
                                       ["fun"], fake_gen_raises)
check("Gemini failure -> local fallback all 3",
      set(pkgs) == {"instagram", "youtube", "facebook"} and missing == [])
check("local fallback IG has hashtags",
      "#fun" in pkgs["instagram"]["description"])
check("local fallback YT full description",
      "A great reel" in pkgs["youtube"]["description"])
check("local fallback FB conversational",
      "Comment" in pkgs["facebook"]["description"])
pkgs, missing = crosspost.tune_package("My Reel", "desc", "#a, #b",
                                       fake_gen_garbage)
check("Gemini garbage -> local fallback",
      set(pkgs) == {"instagram", "youtube", "facebook"})
pkgs, missing = crosspost.tune_package("My Reel", "desc", [], None)
check("no generate_fn -> local fallback", len(pkgs) == 3 and missing == [])

# ================================================================ integration file
print("\n== integration-bot-b ==")
import py_compile
path = os.path.join(HERE, "integration-bot-b.py")
py_compile.compile(path, doraise=True)
check("integration file compiles", True)
itext = open(path).read()
for marker in ("SURPRISE-B: imports", "SURPRISE-B: !autopost",
               "SURPRISE-B: !reuse", "SURPRISE-B: !repurpose",
               "SURPRISE-B: !aajkerkaaj", "SURPRISE-B: !stock",
               "SURPRISE-B: !dmfunnel", "SURPRISE-B: !makevideo"):
    check(f"marker present: {marker}", marker in itext)
check("integration has _yt_videos_list helper", "_yt_videos_list" in itext)
check("integration flags 60s duration gap",
      "60s" in itext and "ffmpeg -i" in itext)
check("integration has reuseconfirm", "!reuseconfirm" in itext)
check("integration has kill-switch note",
      "kill-switch" in itext.lower() or "KILL-SWITCH" in itext)
check("integration no web UI/CSS", "css" not in itext.lower()
      and "<html" not in itext.lower())

# Cross-module: no ms claims anywhere in the package.
all_src = ""
for fn in ("autopost.py", "reuse.py", "stock.py", "repurpose.py",
           "bossmode.py", "dmfunnels.py", "livevoice.py", "crosspost.py"):
    all_src += open(os.path.join(HERE, fn)).read()
check("no 20/30/40ms full-reply claim anywhere",
      "20ms" not in all_src and "30ms" not in all_src and "40ms" not in all_src)

summary()
