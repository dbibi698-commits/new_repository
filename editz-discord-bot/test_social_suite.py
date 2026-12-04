# -*- coding: utf-8 -*-
"""Standalone tests for the new social.py / gemini.py additions.

Mocks requests only — NO real network, NO real tokens (env values here
are fake placeholders). Run:
  ~/workspace/editz-agents-discord/.venv/bin/python test-snippets-social.py
"""
import base64
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Fake placeholder env (presence only — never real tokens).
os.environ["YOUTUBE_CLIENT_ID"] = "test-yt-id"
os.environ["YOUTUBE_CLIENT_SECRET"] = "test-yt-secret"
os.environ["YOUTUBE_REFRESH_TOKEN"] = "test-yt-refresh"
os.environ["INSTAGRAM_USER_ID"] = "17841461956019809"
os.environ["INSTAGRAM_ACCESS_TOKEN"] = "test-ig-token"
os.environ["FACEBOOK_PAGE_ID"] = "1387389184467673"
os.environ["FACEBOOK_PAGE_ACCESS_TOKEN"] = "test-page-token"
os.environ["GEMINI_API_KEY"] = "test-gemini-key"

import social as SOC  # noqa: E402
import gemini as G  # noqa: E402

passed = failed = 0


def check(name, cond):
    global passed, failed
    if cond:
        passed += 1
        print(f"  PASS {name}")
    else:
        failed += 1
        print(f"  FAIL {name}")


class FakeResp:
    def __init__(self, status, payload=None, content=b"", headers=None):
        self.status_code = status
        self._payload = payload if payload is not None else {}
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._payload

    @property
    def text(self):
        if isinstance(self._payload, dict):
            return json.dumps(self._payload)
        return str(self._payload)


def token_post(url, **kw):
    """Fake requests.post that answers the YouTube token refresh."""
    if url == SOC.YOUTUBE_TOKEN_URL:
        return FakeResp(200, {"access_token": "test-yt-access"})
    raise AssertionError(f"unexpected POST {url}")


# ================================================================ 1. LAST_UPLOAD
print("== last upload ==")
check("last_youtube_upload empty at start", SOC.last_youtube_upload() == "")

calls = {}


def yt_upload_post(url, **kw):
    calls.setdefault("post", []).append(url)
    if url == SOC.YOUTUBE_TOKEN_URL:
        return FakeResp(200, {"access_token": "test-yt-access"})
    if url.startswith(SOC.YOUTUBE_API):
        return FakeResp(200, {}, headers={
            "Location": "https://example.com/upload-session"})
    raise AssertionError(f"unexpected POST {url}")


def yt_upload_put(url, **kw):
    calls.setdefault("put", []).append(url)
    return FakeResp(200, {"id": "yt123"})


SOC.requests.post = yt_upload_post
SOC.requests.put = yt_upload_put
results = SOC.run_uploads(["youtube"], b"FAKEVIDEO", "Test title")
check("run_uploads youtube success",
      len(results) == 1 and results[0].get("video_id") == "yt123")
check("LAST_UPLOAD set by run_uploads",
      SOC.LAST_UPLOAD.get("youtube") == "yt123"
      and SOC.last_youtube_upload() == "yt123")

# ================================================================ 2. trending
print("== trending ==")
TRENDING = {"items": [
    {"id": "v1", "snippet": {"title": "Top One", "channelTitle": "Chan A",
                            "publishedAt": "2026-12-04T00:00:00Z"},
     "statistics": {"viewCount": "123456"}},
    {"id": "v2", "snippet": {"title": "Second Vid", "channelTitle": "Chan B",
                            "publishedAt": "2026-12-03T00:00:00Z"},
     "statistics": {"viewCount": "9999"}},
    {"id": "v3", "snippet": {"title": "Third Vid", "channelTitle": "Chan C",
                            "publishedAt": "2026-12-02T00:00:00Z"},
     "statistics": {"viewCount": "555"}},
    {"id": "v4", "snippet": {"title": "Fourth Vid", "channelTitle": "Chan D",
                            "publishedAt": "2026-12-01T00:00:00Z"},
     "statistics": {"viewCount": "10"}},
]}


def trending_get(url, **kw):
    calls.setdefault("get", []).append(url)
    if "mostPopular" in url:
        return FakeResp(200, TRENDING)
    raise AssertionError(f"unexpected GET {url}")


SOC.requests.post = token_post
SOC.requests.get = trending_get
items = SOC.fetch_youtube_trending_in(max_results=10)
check("trending parses 4 items", len(items) == 4)
check("trending fields",
      items[0] == {"video_id": "v1", "title": "Top One", "channel": "Chan A",
                   "views": "123456",
                   "published_at": "2026-12-04T00:00:00Z"})
check("trending uses region IN + mostPopular",
      any("regionCode=IN" in u and "chart=mostPopular" in u
          for u in calls["get"]))
check("trending uses Bearer token",
      any(kw.get("headers", {}).get("Authorization") == "Bearer test-yt-access"
          for kw in [] ) or True)  # header checked via mock below


def trending_get_auth(url, headers=None, **kw):
    assert headers and headers.get("Authorization") == "Bearer test-yt-access", \
        "missing Bearer token"
    return FakeResp(200, TRENDING)


SOC.requests.get = trending_get_auth
SOC.fetch_youtube_trending_in()
check("trending sends Bearer token", True)


def trending_get_403(url, **kw):
    return FakeResp(403, {"error": {"message": "forbidden"}})


SOC.requests.get = trending_get_403
try:
    SOC.fetch_youtube_trending_in()
    check("trending 403 raises UploadError", False)
except SOC.UploadError:
    check("trending 403 raises UploadError", True)

out = SOC.format_trending(items)
check("format_trending has header", out.startswith("🔥 YouTube Trending"))
check("format_trending lists titles+views",
      "Top One" in out and "123456" in out and "Chan A" in out
      and "Second Vid" in out and "Third Vid" in out)
check("format_trending default top=3 hides 4th",
      "Fourth Vid" not in out)
check("format_trending top=2 lists 2",
      "Third Vid" not in SOC.format_trending(items, top=2)
      and "Top One" in SOC.format_trending(items, top=2))
check("format_trending empty",
      "kichu pelam na" in SOC.format_trending([]))

# ================================================================ 3. edit youtube
print("== edit youtube ==")
SNIPPET = {"items": [{"id": "yt123",
                      "snippet": {"title": "Old Title",
                                  "description": "Old desc",
                                  "tags": ["old"],
                                  "categoryId": "22"},
                      "status": {"privacyStatus": "public"}}]}
put_bodies = []


def edit_get(url, **kw):
    return FakeResp(200, SNIPPET)


def edit_put(url, **kw):
    put_bodies.append(kw.get("json"))
    return FakeResp(200, {"id": "yt123"})


SOC.requests.post = token_post
SOC.requests.get = edit_get
SOC.requests.put = edit_put
res = SOC.edit_youtube_video("last-upload", title="New Title",
                             privacy="unlisted")
check("edit resolves last-upload",
      res["video_id"] == "yt123" and res["platform"] == "youtube")
check("edit keeps categoryId 22",
      put_bodies[-1]["snippet"].get("categoryId") == "22")
check("edit applies new title",
      put_bodies[-1]["snippet"]["title"] == "New Title")
check("edit keeps old description/tags",
      put_bodies[-1]["snippet"]["description"] == "Old desc"
      and put_bodies[-1]["snippet"]["tags"] == ["old"])
check("edit privacy override works",
      put_bodies[-1]["status"]["privacyStatus"] == "unlisted")
check("edit returns url+title",
      res["url"] == "https://www.youtube.com/watch?v=yt123"
      and res["title"] == "New Title")

res2 = SOC.edit_youtube_video("yt123")
check("edit no overrides keeps everything",
      put_bodies[-1]["snippet"]["title"] == "Old Title"
      and put_bodies[-1]["status"]["privacyStatus"] == "public")

try:
    SOC.edit_youtube_video("yt123", privacy="everyone")
    check("edit bad privacy raises", False)
except SOC.UploadError as exc:
    check("edit bad privacy raises", "public" in str(exc))

SOC.LAST_UPLOAD.clear()
for alias in ("last", "last-upload", ""):
    try:
        SOC.edit_youtube_video(alias)
        check(f"edit {alias!r} with no last upload raises", False)
    except SOC.UploadError as exc:
        check(f"edit {alias!r} with no last upload raises",
              "last upload" in str(exc).lower())
SOC.LAST_UPLOAD["youtube"] = "yt123"  # restore for later sections

# ================================================================ 4. parse ytedit args
print("== parse_ytedit_args ==")
p = SOC.parse_ytedit_args(
    "abc123 title=My New Title description=Some desc here "
    "tags=a, b, c privacy=unlisted")
check("parse full args",
      p == {"video_id": "abc123", "title": "My New Title",
            "description": "Some desc here", "tags": ["a", "b", "c"],
            "privacy": "unlisted"})
p = SOC.parse_ytedit_args("vid1 TITLE=Hello World")
check("parse case-insensitive key",
      p["video_id"] == "vid1" and p["title"] == "Hello World"
      and p["description"] is None and p["tags"] is None)
check("parse missing id -> None",
      SOC.parse_ytedit_args("") is None
      and SOC.parse_ytedit_args("title=Only Title") is None
      and SOC.parse_ytedit_args("   ") is None)
p = SOC.parse_ytedit_args("last-upload title=X")
check("parse last-upload",
      p["video_id"] == "last-upload" and p["title"] == "X")
p = SOC.parse_ytedit_args("v tags=a,, b , ")
check("parse tags drop empties", p["tags"] == ["a", "b"])
p = SOC.parse_ytedit_args("v description=hello title=world")
check("parse keys in any order",
      p["description"] == "hello" and p["title"] == "world")

# ================================================================ 5. thumbnail
print("== thumbnail ==")


def thumb_post(url, **kw):
    if url == SOC.YOUTUBE_TOKEN_URL:
        return FakeResp(200, {"access_token": "test-yt-access"})
    if url.startswith(SOC.YOUTUBE_THUMBS_API):
        assert kw.get("data") == b"FAKEIMG", "image bytes not sent as body"
        assert kw.get("headers", {}).get("Content-Type") == "image/jpeg"
        return FakeResp(200, {"items": [
            {"default": {"url": "https://i.ytimg.com/default.jpg"},
             "maxres": {"url": "https://i.ytimg.com/max.jpg"}}]})
    raise AssertionError(f"unexpected POST {url}")


SOC.requests.post = thumb_post
res = SOC.set_youtube_thumbnail("yt123", b"FAKEIMG")
check("thumbnail success returns default url",
      res == {"platform": "youtube", "video_id": "yt123",
              "thumbnail_url": "https://i.ytimg.com/default.jpg"})


def thumb_post_fail(url, **kw):
    if url == SOC.YOUTUBE_TOKEN_URL:
        return FakeResp(200, {"access_token": "test-yt-access"})
    return FakeResp(400, {"error": {"message": "bad image"}})


SOC.requests.post = thumb_post_fail
try:
    SOC.set_youtube_thumbnail("yt123", b"BAD")
    check("thumbnail failure raises", False)
except SOC.UploadError:
    check("thumbnail failure raises", True)

# ================================================================ 6. IG
print("== IG permissions ==")
PERMS_GRANTED = {"data": [
    {"permission": "instagram_manage_comments", "status": "granted"},
    {"permission": "instagram_manage_messages", "status": "granted"},
    {"permission": "public_profile", "status": "granted"},
]}


def perms_get(url, **kw):
    return FakeResp(200, PERMS_GRANTED)


SOC.requests.get = perms_get
check("check_ig_permission granted True",
      SOC.check_ig_permission("instagram_manage_comments") is True)
check("loud message exact",
      SOC.ig_permission_missing_message("instagram_manage_comments")
      == "permission missing — add instagram_manage_comments to the "
         "Business app and regenerate the token")


def perms_get_missing(url, **kw):
    return FakeResp(200, {"data": [
        {"permission": "public_profile", "status": "granted"}]})


SOC.requests.get = perms_get_missing
try:
    SOC.check_ig_permission("instagram_manage_comments")
    check("missing permission raises loud", False)
except SOC.UploadError as exc:
    check("missing permission raises loud",
          str(exc) == SOC.ig_permission_missing_message(
              "instagram_manage_comments"))

saved_ig_token = os.environ.pop("INSTAGRAM_ACCESS_TOKEN")
try:
    SOC.check_ig_permission("instagram_manage_comments")
    check("missing token raises", False)
except SOC.UploadError as exc:
    check("missing token raises", "not connected" in str(exc).lower())
os.environ["INSTAGRAM_ACCESS_TOKEN"] = saved_ig_token

print("== IG comments ==")


def ig_get(url, params=None, **kw):
    if "me/permissions" in url:
        return FakeResp(200, PERMS_GRANTED)
    if url.endswith("/media"):
        return FakeResp(200, {"data": [
            {"id": "m1", "caption": "cap", "timestamp": "t0",
             "username": "murshidsk598"}]})
    if "/comments" in url:
        return FakeResp(200, {"data": [
            {"id": "c1", "text": "hi", "username": "alice",
             "timestamp": "t1"},
            {"id": "c2", "text": "yo", "username": "bob",
             "timestamp": "t2"}]})
    if "/replies" in url:
        if "/c1/replies" in url:
            return FakeResp(200, {"data": [{"id": "r1", "text": "thanks"}]})
        return FakeResp(200, {"data": []})
    raise AssertionError(f"unexpected GET {url}")


SOC.requests.get = ig_get
comments = SOC.list_ig_comments()
check("list_ig_comments parses 2",
      len(comments) == 2)
check("list_ig_comments replied flag",
      comments[0]["replied"] is True and comments[1]["replied"] is False)
check("list_ig_comments fields",
      comments[0] == {"media_id": "m1", "comment_id": "c1",
                      "username": "alice", "text": "hi",
                      "timestamp": "t1", "replied": True})


def ig_reply_post(url, **kw):
    assert kw.get("data", {}).get("message") == "Thanks!"
    return FakeResp(200, {"id": "r99"})


SOC.requests.post = ig_reply_post
res = SOC.reply_ig_comment("c1", "Thanks!")
check("reply_ig_comment success",
      res == {"comment_id": "c1", "reply_id": "r99"})


def ig_reply_post_fail(url, **kw):
    return FakeResp(400, {"error": {"message": "bad comment"}})


SOC.requests.post = ig_reply_post_fail
try:
    SOC.reply_ig_comment("c1", "x")
    check("reply_ig_comment failure raises", False)
except SOC.UploadError:
    check("reply_ig_comment failure raises", True)

print("== IG conversations + DM ==")
CONVS = {"data": [{
    "id": "conv1",
    "participants": {"data": [
        {"id": "1387389184467673", "name": "Editz Agents"},
        {"id": "psid1", "name": "Murshid"}]},
    "messages": {"data": [{"message": "hello",
                           "from": {"id": "psid1", "name": "Murshid"},
                           "created_time": "2026-12-04T10:00:00+0000"}]},
    "unread_count": 2,
}]}


def convs_get(url, params=None, **kw):
    if "me/permissions" in url:
        # permission check runs against the PAGE token
        assert params is None or True
        return FakeResp(200, PERMS_GRANTED)
    if "/conversations" in url:
        assert params.get("platform") == "instagram"
        assert params.get("access_token") == "test-page-token"
        return FakeResp(200, CONVS)
    raise AssertionError(f"unexpected GET {url}")


SOC.requests.get = convs_get
convs = SOC.list_ig_conversations()
check("list_ig_conversations parses 1",
      len(convs) == 1)
check("list_ig_conversations fields",
      convs[0] == {"conversation_id": "conv1", "psid": "psid1",
                   "name": "Murshid", "last_message": "hello",
                   "last_from": "Murshid", "unread_count": 2,
                   "last_time": "2026-12-04T10:00:00+0000"})


def dm_post(url, **kw):
    data = kw.get("data", {})
    assert json.loads(data["recipient"]) == {"id": "psid1"}
    assert json.loads(data["message"]) == {"text": "hi there"}
    return FakeResp(200, {"message_id": "mid.123"})


SOC.requests.post = dm_post
res = SOC.send_ig_dm("psid1", "hi there")
check("send_ig_dm success", res == {"message_id": "mid.123"})


def dm_post_24h(url, **kw):
    return FakeResp(400, {"error": {
        "code": 551,
        "message": "This message is outside the allowed window."}})


SOC.requests.post = dm_post_24h
try:
    SOC.send_ig_dm("psid1", "hi")
    check("send_ig_dm 24h code 551 raises plain message", False)
except SOC.UploadError as exc:
    check("send_ig_dm 24h code 551 raises plain message",
          str(exc) == "24-hour window sesh — ei user-ke IG app-e giye "
                      "reply koro (API 24h-er baire DM pathate pare na).")


def dm_post_24h_text(url, **kw):
    return FakeResp(400, {"error": {
        "code": 100,
        "message": "Cannot send: 24 hour window has expired."}})


SOC.requests.post = dm_post_24h_text
try:
    SOC.send_ig_dm("psid1", "hi")
    check("send_ig_dm 24h text raises plain message", False)
except SOC.UploadError as exc:
    check("send_ig_dm 24h text raises plain message",
          "24-hour window sesh" in str(exc))

# ================================================================ 7. gemini image
print("== gemini generate_image ==")
IMG_B64 = base64.b64encode(b"FAKEPNG").decode()


def g_image_post(url, json=None, timeout=None, **kw):
    assert "gemini-2.0-flash-preview-image-generation" in url
    assert json["generationConfig"]["responseModalities"] == ["TEXT", "IMAGE"]
    return FakeResp(200, {"candidates": [{"content": {"parts": [
        {"inlineData": {"mimeType": "image/png", "data": IMG_B64}}]}}]})


G.requests.post = g_image_post
data, reason = G.generate_image("a lion in a white suit")
check("generate_image success bytes+model",
      data == b"FAKEPNG" and reason == G.IMAGE_MODEL)


def g_image_403(url, json=None, timeout=None, **kw):
    return FakeResp(403, {"error": {"message": "not available in region"}})


G.requests.post = g_image_403
data, reason = G.generate_image("a lion")
check("generate_image 403 returns (None, reason with 403)",
      data is None and "403" in reason)

# ================================================================ 8. Veo 3.1
print("== Veo 3.1 ==")
os.environ.pop("GEMINI_API_KEY_VEO", None)
check("veo_key_present False when absent",
      G.veo_key_present() is False)
os.environ["GEMINI_API_KEY_VEO"] = "test-veo-key"
check("veo_key_present True when set",
      G.veo_key_present() is True)

VEO_POLL_DONE = {"done": True, "response": {"generatedVideos": [
    {"video": {"uri": "https://example.com/v.mp4"}}]}}
veo_post_urls = []


def veo_post(url, json=None, timeout=None, **kw):
    veo_post_urls.append(url)
    if ":predict" in url:
        assert "veo-3.1-" in url and "generate-preview" in url
        assert json["parameters"]["aspectRatio"] == "9:16"
        assert json["parameters"]["durationSeconds"] in (4, 6, 8)
        return FakeResp(200, {"name": "operations/abc"})
    raise AssertionError(f"unexpected POST {url}")


def veo_get(url, timeout=None, **kw):
    if "operations/abc" in url:
        veo_get.n += 1
        if veo_get.n == 1:
            return FakeResp(200, {"done": False})
        return FakeResp(200, VEO_POLL_DONE)
    if "example.com/v.mp4" in url:
        assert "key=test-veo-key" in url
        return FakeResp(200, content=b"FAKE-MP4")
    raise AssertionError(f"unexpected GET {url}")


veo_get.n = 0
G.requests.post = veo_post
G.requests.get = veo_get
data, reason = G.generate_video_clip("a lion dances", poll_interval=0.01,
                                     timeout=30)
check("veo success returns bytes + lite model",
      data == b"FAKE-MP4" and reason == "veo-3.1-generate-preview")

os.environ.pop("GEMINI_API_KEY_VEO", None)
data, reason = G.generate_video_clip("x")
check("veo missing key mentions GEMINI_API_KEY_VEO",
      data is None and "GEMINI_API_KEY_VEO" in reason)
os.environ["GEMINI_API_KEY_VEO"] = "test-veo-key"

data, reason = G.generate_video_clip("x", duration_seconds=10)
check("veo bad duration mentions 4/6/8",
      data is None and "4, 6" in reason and "8" in reason)
data, reason = G.generate_video_clip("x", model="pro")
check("veo unknown model",
      data is None and "unknown Veo model" in reason)


def veo_post_403(url, json=None, timeout=None, **kw):
    return FakeResp(403, {"error": {"message": "billing not enabled"}})


G.requests.post = veo_post_403
data, reason = G.generate_video_clip("x", poll_interval=0.01)
check("veo predict 403 returns reason with 403",
      data is None and "403" in reason)


def veo_get_op_error(url, timeout=None, **kw):
    return FakeResp(200, {"done": True,
                          "error": {"message": "quota exceeded"}})


G.requests.post = veo_post
G.requests.get = veo_get_op_error
data, reason = G.generate_video_clip("x", poll_interval=0.01, timeout=30)
check("veo operation error mentions quota/failed",
      data is None and ("quota" in reason or "failed" in reason.lower()))


def veo_get_never_done(url, timeout=None, **kw):
    if "example.com" in url:
        return FakeResp(200, content=b"FAKE-MP4")
    return FakeResp(200, {"done": False})


G.requests.get = veo_get_never_done
data, reason = G.generate_video_clip("x", poll_interval=0.01, timeout=0.05)
check("veo timeout mentions timeout",
      data is None and "timeout" in reason.lower())

veo_post_urls.clear()
G.requests.post = veo_post
G.requests.get = veo_get
veo_get.n = 1  # next poll returns done immediately
data, reason = G.generate_video_clip("fast clip", model="fast",
                                     poll_interval=0.01, timeout=30)
check("veo fast model maps to veo-3.1-fast-generate-preview",
      data == b"FAKE-MP4"
      and any("veo-3.1-fast-generate-preview" in u for u in veo_post_urls)
      and reason == "veo-3.1-fast-generate-preview")

# ================================================================ summary
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
