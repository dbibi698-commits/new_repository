# -*- coding: utf-8 -*-
"""Surprise Brain Part A — standalone test suite.

Kono real API call na, kono Discord token/Gemini key lage na.
requests + Gemini mock kora. Run:  python3 test-snippets-surprise-a.py
"""

import importlib.util
import json
import os
import sys
import tempfile
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS {name}")
    else:
        failed += 1
        print(f"  FAIL {name}")


def load_hyphenated(path, mod_name):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- webbrain
print("== webbrain ==")
import webbrain

DDG_HTML = """
<html><body>
<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Ffitness&amp;rut=x">Fitness <b>Tips</b></a>
<a class="result__snippet" href="#">Best fitness tips for <b>beginners</b>.</a>
<a class="result__a" href="https://direct.example.com/reel">Reel Hooks</a>
<a class="result__snippet" href="#">Hooks that work.</a>
</body></html>
"""


class FakeResp:
    def __init__(self, status_code=200, text="", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json = json_data or {}

    def json(self):
        return self._json


_real_get = webbrain.requests.get


def _fake_get_ok(url, **kwargs):
    return FakeResp(200, DDG_HTML)


webbrain.requests.get = _fake_get_ok
results, reason = webbrain.web_search("fitness tips", 5)
check("search returns 2 results", len(results) == 2)
check("search decodes uddg redirect",
      results[0]["url"] == "https://example.com/fitness")
check("search strips tags from title", results[0]["title"] == "Fitness Tips")
check("search snippet cleaned",
      results[0]["snippet"] == "Best fitness tips for beginners.")
check("search keeps direct url",
      results[1]["url"] == "https://direct.example.com/reel")
check("search success reason None", reason is None)
webbrain.requests.get = lambda url, **kw: FakeResp(200, DDG_HTML)
results, reason = webbrain.web_search("x", max_results=1)
check("search respects max_results", len(results) == 1)


def _fake_get_empty(url, **kw):
    return FakeResp(200, "<html><body>no results here</body></html>")


webbrain.requests.get = _fake_get_empty
results, reason = webbrain.web_search("zzzzqqq")
check("search no results -> empty + reason",
      results == [] and isinstance(reason, str) and reason != "")


def _fake_get_500(url, **kw):
    return FakeResp(500, "boom")


webbrain.requests.get = _fake_get_500
results, reason = webbrain.web_search("x")
check("search HTTP 500 -> empty + reason, no raise",
      results == [] and "500" in (reason or ""))


def _fake_get_raise(url, **kw):
    raise webbrain.requests.RequestException("net down")


webbrain.requests.get = _fake_get_raise
results, reason = webbrain.web_search("x")
check("search network error -> empty + reason, no raise",
      results == [] and "network" in (reason or "").lower())
results, reason = webbrain.web_search("   ")
check("search empty query -> empty + reason", results == [] and reason)
webbrain.requests.get = _real_get

PAGE_HTML = ("<html><head><style>.x{color:red}</style>"
             "<script>var a = 1;</script></head><body>"
             "<h1>Hello World</h1><p>  Real   content here. </p></body></html>")
webbrain.requests.get = lambda url, **kw: FakeResp(200, PAGE_HTML)
text, reason = webbrain.fetch_page("https://example.com")
check("fetch strips script/style/tags",
      text == "Hello World Real content here." and reason is None)
check("fetch truncates to max_chars",
      webbrain.fetch_page("https://example.com", max_chars=5)[0] == "Hello")
webbrain.requests.get = lambda url, **kw: FakeResp(404, "nope")
text, reason = webbrain.fetch_page("https://example.com/missing")
check("fetch 404 -> empty + reason, no raise",
      text == "" and "404" in (reason or ""))
webbrain.requests.get = _fake_get_raise
text, reason = webbrain.fetch_page("https://example.com")
check("fetch network error -> empty + reason, no raise",
      text == "" and reason)
text, reason = webbrain.fetch_page("")
check("fetch empty url -> empty + reason", text == "" and reason)
webbrain.requests.get = _real_get

# ---------------------------------------------------------------- memory
print("== memory ==")
from memory import Memory

with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "memory.json")
    mem = Memory(path)
    check("memory missing file starts empty", mem.recent("x") == [])
    mem.record("note", "research", {"text": "fitness trend"})
    mem.record("note", "script", {"text": "hook idea"})
    mem.record("other", "research", {"text": "unrelated"})
    check("recent returns newest first",
          [e["agent"] for e in mem.recent("note", 2)] == ["script", "research"])
    check("recent respects n", len(mem.recent("note", 1)) == 1)
    check("search finds text (case-insensitive)",
          len(mem.search("FITNESS")) == 1)
    check("search empty -> []", mem.search("") == [])
    check("get_pref default when missing",
          mem.get_pref("nope", "dflt") == "dflt")
    mem.set_pref("niche", "fitness")
    check("set/get pref", mem.get_pref("niche") == "fitness")
    mem.set_pref("niche", "cooking")
    check("pref latest wins", mem.get_pref("niche") == "cooking")
    mem2 = Memory(path)
    check("memory persists across instances",
          mem2.get_pref("niche") == "cooking")
    # corrupt file -> empty, no crash
    with open(path, "w", encoding="utf-8") as f:
        f.write("{not json!!!")
    mem3 = Memory(path)
    check("corrupt file starts empty", mem3.recent("note") == [])
    check("corrupt file still recordable",
          mem3.record("note", "research", {"text": "again"})["kind"] == "note")

    # videos / best performing
    mem4 = Memory(os.path.join(tmp, "m2.json"))
    top, summary = mem4.best_performing()
    check("best_performing empty -> ([], summary)",
          top == [] and "kono video" in summary)
    mem4.record_video("v1", "Gym myth", "youtube", 1000, 50)
    mem4.record_video("v2", "Diet hack", "instagram", 5000, 200)
    mem4.record_video("v3", "Morning routine", "youtube", 3000, 120)
    top, summary = mem4.best_performing(2)
    check("best_performing engagement-ranked",
          [v["video_id"] for v in top] == ["v2", "v3"])
    check("best_performing summary names top video",
          "Diet hack" in summary and "\n" not in summary)
    check("best_performing respects n", len(mem4.best_performing(1)[0]) == 1)

# ---------------------------------------------------------------- worklog
print("== worklog ==")
import worklog

with tempfile.TemporaryDirectory() as tmp:
    log_dir = os.path.join(tmp, "logs")
    items, counts = worklog.today(log_dir=log_dir)
    check("today empty -> ([], {})", items == [] and counts == {})
    items, counts = worklog.today(agent="research", log_dir=log_dir)
    check("today empty agent -> counts-of-0",
          items == [] and counts == {"research": 0})
    e = worklog.log_work("research", "5 idea dilam", "done",
                         log_dir=log_dir)
    check("log_work returns entry with fields",
          e["agent"] == "research" and e["what"] == "5 idea dilam"
          and e["result"] == "done" and "time_ist" in e)
    worklog.log_work("script", "script likhlam", "done", log_dir=log_dir)
    worklog.log_work("research", "trend dekhlam", "done", log_dir=log_dir)
    items, counts = worklog.today(log_dir=log_dir)
    check("today returns all logged work", len(items) == 3)
    check("today counts per agent",
          counts == {"research": 2, "script": 1})
    items, counts = worklog.today(agent="research", log_dir=log_dir)
    check("today(agent) filters", len(items) == 2
          and counts == {"research": 2})
    check("today items only logged work",
          all(i["what"] in ("5 idea dilam", "trend dekhlam",
                            "script likhlam") for i in items))
    from datetime import datetime
    today_str = datetime.now(worklog.IST).strftime("%Y-%m-%d")
    text, ritems = worklog.report("research", today_str, log_dir=log_dir)
    check("report lists logged work",
          "5 idea dilam" in text and "trend dekhlam" in text
          and len(ritems) == 2)
    text, ritems = worklog.report("dm", today_str, log_dir=log_dir)
    check("report empty day says so plainly, no fake list",
          "kono kaj log" in text and ritems == [])
    text, ritems = worklog.report("research", "2000-01-01", log_dir=log_dir)
    check("report other date empty", ritems == [])

# ---------------------------------------------------------------- trendradar
print("== trendradar ==")
import trendradar

trending = [
    {"title": "Gym fail", "channel": "FitIndia", "views": "1200000"},
    {"title": "Diet myth", "channel": "HealthHub", "views": "800000"},
]
web_items = [{"title": "Protein trend 2026",
              "url": "https://example.com/protein", "snippet": "x"}]
text = trendradar.morning_radar(trending, web_items, "fitness")
check("radar shows given items only",
      "Gym fail" in text and "Diet myth" in text and "Protein trend" in text)
check("radar shows views only when given",
      "1200000 views" in text and "800000 views" in text)
check("radar caps at top 5",
      trendradar.morning_radar(trending * 4, web_items * 4, "fitness")
      .count("\n") <= 6)
text = trendradar.morning_radar([], [], "fitness")
check("radar empty says so, invents nothing",
      "pelam na" in text and "Gym" not in text)
no_views = [{"title": "Mystery trend", "channel": "X"}]
text = trendradar.morning_radar(no_views, [], "fitness")
check("radar never invents views numbers",
      "views" not in text.replace("Morning Radar", ""))

score, reasons = trendradar.viral_score("idea", 10, 10, 10)
check("viral_score max = 100", score == 100)
score, reasons = trendradar.viral_score("idea", 0, 0, 0)
check("viral_score min = 0", score == 0)
score, reasons = trendradar.viral_score("idea", 8, 6, 4)
check("viral_score formula 0.40/0.35/0.25",
      score == round((0.40 * 8 + 0.35 * 6 + 0.25 * 4) * 10) == 63)
check("viral_score returns exactly 3 reasons", len(reasons) == 3)
score, _r = trendradar.viral_score("idea", 99, -5, 5)
check("viral_score clamps inputs 0-10",
      score == round((0.40 * 10 + 0.35 * 0 + 0.25 * 5) * 10) == 52)

mem = Memory(os.path.join(tempfile.mkdtemp(), "m.json"))


def fake_api(channel_id):
    return {"video_id": "abc", "title": "New hit", "views": 1000}


alerts = trendradar.check_competitors(["UC1"], fake_api, mem)
check("competitors first sight sets baseline, no alert", alerts == [])
alerts = trendradar.check_competitors(["UC1"], fake_api, mem)
check("competitors same views -> no alert", alerts == [])


def fake_api_boom(channel_id):
    return {"video_id": "xyz", "title": "Viral hit", "views": 3000}


alerts = trendradar.check_competitors(["UC1"], fake_api_boom, mem)
check("competitors >2x baseline alerts",
      len(alerts) == 1 and "3000" in alerts[0] and "1000" in alerts[0])


def fake_api_small(channel_id):
    return {"video_id": "q9", "title": "Normal", "views": 1500}


alerts = trendradar.check_competitors(["UC1"], fake_api_small, mem)
check("competitors below 2x -> no alert", alerts == [])


def fake_api_fail(channel_id):
    raise RuntimeError("api down")


alerts = trendradar.check_competitors(["UC9"], fake_api_fail, mem)
check("competitors api failure -> loud warning, no crash",
      len(alerts) == 1 and "parlam na" in alerts[0])


def good_gen(niche):
    return [{"day": d, "topic": f"{niche} {d}", "format": "talking-head",
             "hook": f"hook {d}"}
            for d in ("Monday", "Tuesday", "Wednesday", "Thursday",
                      "Friday", "Saturday", "Sunday")]


plan, reason = trendradar.plan_week("fitness", good_gen)
check("plan_week 7 complete rows",
      len(plan) == 7 and plan[0]["day"] == "Monday"
      and plan[6]["day"] == "Sunday" and reason is None)
plan, reason = trendradar.plan_week("fitness",
                                    lambda n: good_gen(n)[:5])
check("plan_week short list -> ([], reason)",
      plan == [] and isinstance(reason, str) and reason != "")
plan, reason = trendradar.plan_week(
    "fitness", lambda n: good_gen(n)[:6] +
    [{"day": "Sunday", "topic": "", "format": "x", "hook": "y"}])
check("plan_week incomplete row -> ([], reason)",
      plan == [] and "incomplete" in (reason or ""))
plan, reason = trendradar.plan_week("fitness",
                                    lambda n: (_ for _ in ()).throw(
                                        RuntimeError("gemini down")))
check("plan_week generate_fn raises -> ([], reason)",
      plan == [] and "gemini down" in (reason or ""))
plan, reason = trendradar.plan_week(
    "fitness", lambda n: json.dumps(good_gen(n)))
check("plan_week accepts JSON string rows",
      len(plan) == 7 and reason is None)
plan, reason = trendradar.plan_week("", good_gen)
check("plan_week empty niche -> ([], reason)", plan == [] and reason)
check("_next_monday Monday returns itself",
      trendradar._next_monday(date(2026, 12, 7)) == date(2026, 12, 7))
check("_next_monday Wednesday returns that Monday",
      trendradar._next_monday(date(2026, 12, 9)) == date(2026, 12, 7))

# ---------------------------------------------------------------- integration
print("== integration-bot-a ==")
integ = load_hyphenated(os.path.join(HERE, "integration-bot-a.py"),
                        "integration_bot_a")

check("work q: 'tumi ki kaj korecho?'",
      integ.is_work_question("tumi ki kaj korecho?"))
check("work q: 'Tumi ki kaj korle?'",
      integ.is_work_question("Tumi ki kaj korle?"))
check("work q: 'what did you do today?'",
      integ.is_work_question("what did you do today?"))
check("work q: 'tomar kaj ki?'",
      integ.is_work_question("tomar kaj ki?"))
check("not work q: normal idea request",
      not integ.is_work_question("Research Agent, fitness idea dao"))
check("not work q: empty", not integ.is_work_question(""))
check("not work q: 'kaj-ta kemon' (no question)",
      not integ.is_work_question("kaj-ta kemon?"))

with tempfile.TemporaryDirectory() as tmp:
    log_dir = os.path.join(tmp, "logs")
    reply = integ.handle_work_question("tumi ki kaj korecho?",
                                       "research", log_dir=log_dir)
    check("work answer empty log -> Bangla, says none logged",
          "kono kaj log" in reply and "Aaj ami" in reply)
    worklog.log_work("research", "5 idea dilam", "done", log_dir=log_dir)
    reply = integ.handle_work_question("tumi ki kaj korecho?",
                                       "research", log_dir=log_dir)
    check("work answer lists logged work in Bangla",
          "5 idea dilam" in reply and "Aaj ami" in reply)
    check("work answer never English 'I did'",
          "I did" not in reply and "I have done" not in reply)

sys_prompt = "You are Research Agent."
check("reply_system_for normal -> unchanged",
      integ.reply_system_for("fitness idea dao", sys_prompt) == sys_prompt)
changed = integ.reply_system_for("tumi ki kaj korecho?", sys_prompt)
check("reply_system_for work q adds Bangla+log-only rule",
      "BANGLA" in changed and "invent" in changed.lower()
      and changed.startswith(sys_prompt))

paste = integ.BOT_PY_PASTE
for marker in ("imports", "helpers", "today", "report", "viralscore",
               "radar", "competitors", "calendar", "voice-hook"):
    check(f"paste marker SURPRISE-A: {marker}",
          f"# --- SURPRISE-A: {marker} ---" in paste)
for snippet in ("@bot.command", "asyncio.to_thread", "_is_owner",
                "_next_monday", "COMPETITOR_CHANNEL_IDS", "NICHE",
                'name="today"', 'name="report"', 'name="viralscore"',
                'name="radar"', 'name="competitors"', 'name="calendar"'):
    check(f"paste contains {snippet}", snippet in paste)
check("paste viralscore defaults flagged rough",
      "rough" in paste.lower() and "trend=" in paste)
check("paste flags Aigent/_answer_as_bot gap as needing verification",
      "_answer_as_bot" in paste and "VERIFY" in paste)
check("paste radar/competitors/calendar owner-gated",
      paste.count("_is_owner(ctx)") >= 3)
try:
    compile(paste, "BOT_PY_PASTE", "exec")
    check("paste blocks compile as Python", True)
except SyntaxError as exc:
    check(f"paste blocks compile as Python ({exc})", False)

# ---------------------------------------------------------------- summary
print()
print(f"Surprise-A tests: {passed} passed, {failed} failed, "
      f"{passed + failed} total")
if failed:
    print("❌ Kichu test fail korlo — age fix koro, tarpor integration.")
    sys.exit(1)
print("✅ Sob test pass — integration-er jonno ready.")
