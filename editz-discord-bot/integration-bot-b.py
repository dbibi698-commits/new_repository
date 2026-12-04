# -*- coding: utf-8 -*-
"""
Surprise B — bot.py-te paste korar block gulo.

PASTE KORAR NIYOM:
- Prottek block-er upore "# --- SURPRISE-B: <name> ---" marker ache.
- Block gulo bot.py-r THIK jaigate boshao (comment-e lekha ache kothay).
- Eta nije theke chalano jay na — eta paste-ready code, bot.py-r
  vitorei cholbe (bot, ctx, social, _is_owner, generate_text egulo
  bot.py thekei asbe).
- Discord-native only — kono web UI nei.

⚠️ KNOWN GAP (coordinator-ke verify korte hobe):
  !reuse / !repurpose-er segment timing-e 60s duration dhora hoyeche
  (MAKEVIDEO_DEFAULT_SECONDS). Asli video-r duration alada hote pare.
  Integration-er somoy ashol duration-ta ffmpeg -i diye probe kore
  nite hobe (videomaker._parse_duration_seconds-er moto parse kore),
  tarpor pick_segments()-e sei duration pathate hobe. 60s dhore kata
  hole lomba/chhoto video-r peak segment vul jaigate porbe.

Env var names (notun, kokhono value likho na):
  LIVE_VOICE (0/1, default 0), PEXELS_API_KEY, PIXABAY_API_KEY.
  Autopost state file: autopost.json (bot-er working dir-e).
  Reuse decision log: reuse-decisions.jsonl.
"""

# --- SURPRISE-B: imports ---
# bot.py-r uporer import block-er seshe boshao (import voice_chat-er pore).
# import autopost
# import bossmode
# import crosspost
# import dmfunnels
# import livevoice
# import repurpose
# import reuse
# import stock
# from gemini import generate_text  # age thekei ache — notun kore lagbe na

# --- SURPRISE-B: state ---
# bot.py-r config section-e boshao (COOLDOWN_SECONDS-er kachhe).
# AUTOPOST_STATE_PATH = "autopost.json"
# REUSE_LOG_PATH = "reuse-decisions.jsonl"
# DM_FUNNELS = []  # list[dmfunnels.KeywordFunnel] — restart-e khali hoy;
#                 # funnel gulo pore JSON file-e save kora jabe.
# PENDING_REUSE = {}  # entry_id -> {"video_id", "permission", "title"}
#                     # !upload-er PENDING_UPLOADS-er moto, 10 min expiry.

# --- SURPRISE-B: _yt_videos_list helper ---
# social.py-teo rakha jete pare — ekhane bot.py-r helper hisebe dewa holo.
# videos.list part=snippet,status — reuse.py-r check_permission()-er jonno.
# def _yt_videos_list(video_id):
#     """YouTube videos.list (snippet,status) — ekta video-r jonno.
#
#     Returns videos.list-er reply dict. Raises social.UploadError on failure.
#     NOTE: eta social.py-te gele aro valo hoto — coordinator chaile
#     social.py-te move kore _yt_videos_list() hisebe rakhte pare.
#     """
#     token = social.refresh_youtube_token()
#     url = (f"{social.YOUTUBE_VIDEOS_API}?part=snippet,status"
#            f"&id={video_id}")
#     resp = requests.get(url, headers={"Authorization": f"Bearer {token}"},
#                         timeout=30)
#     if resp.status_code != 200:
#         raise social.UploadError(
#             f"YouTube video dekhte parlam na (HTTP {resp.status_code})")
#     return resp.json()

# --- SURPRISE-B: !autopost ---
# bot.py-r command section-e boshao (!upload-er pore).
# @bot.command(name="autopost")
# async def cmd_autopost(ctx, *, args: str = ""):
#     """`!autopost on|off|status` (owner only).
#
#     Auto-post SUDHU bot-er nijer banano ORIGINAL video ba
#     permission-checked + EDIT kora CC video — third-party raw
#     content kokhono na. Daily cap 5. Default OFF.
#     """
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can change autopost")
#         return
#     low = (args or "").strip().lower()
#     if low == "on":
#         state = autopost.enable_autopost(AUTOPOST_STATE_PATH)
#         await ctx.send("🤖 Auto-post ON holo — dine max 5-ta, shudhu "
#                        "bot-er nijer banano / permission-checked CC video.")
#     elif low == "off":
#         # KILL-SWITCH — off korlei ar kono auto-post hobe na.
#         autopost.disable_autopost(AUTOPOST_STATE_PATH)
#         await ctx.send("⛔ Auto-post OFF holo (kill-switch).")
#     else:  # status (ba khali)
#         state = autopost.load_state(AUTOPOST_STATE_PATH)
#         await ctx.send(autopost.format_status(state))

# --- SURPRISE-B: !reuse ---
# bot.py-r command section-e boshao.
# @bot.command(name="reuse")
# async def cmd_reuse(ctx, *, args: str = ""):
#     """`!reuse <youtube-video-id-or-url>` (owner only).
#
#     Permission check kore: Creative Commons holei download + edit-er
#     prostuti; standard license hole SKIP. Instagram kokhono na.
#     Download-er age `!reuseconfirm <id>` lagbe — raw copy kokhono
#     re-post hobe na, age edit (cuts/captions/voiceover/thumbnail).
#     """
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can reuse videos")
#         return
#     text = (args or "").strip()
#     if not text:
#         await ctx.send("`!reuse <youtube-video-id-or-url>` likho — "
#                        "shudhu Creative Commons video re-use kora jay.")
#         return
#     if "instagram.com" in text.lower() or "instagr.am" in text.lower():
#         await ctx.send(reuse.refuse_instagram())
#         return
#     import re as _re
#     m = _re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", text)
#     video_id = m.group(1) if m else text.split()[0]
#     try:
#         permission = reuse.check_permission(video_id, _yt_videos_list)
#     except Exception as exc:
#         await ctx.send(f"❌ License check korte parlam na ({exc}) — skip.")
#         return
#     reuse.log_decision(video_id, {
#         "license": permission.get("license", ""),
#         "downloaded": False,
#         "why": permission.get("reason", ""),
#     }, log_path=REUSE_LOG_PATH)
#     if not permission.get("allowed"):
#         await ctx.send(f"⛔ Re-use kora jabe na: {permission['reason']}")
#         return
#     entry_id = secrets.token_hex(4)
#     PENDING_REUSE[entry_id] = {
#         "video_id": video_id, "permission": permission,
#         "title": permission.get("creator_name", ""),
#         "created_at": time.time(),
#     }
#     await ctx.send(
#         f"✅ CC permission ache ({permission['license']}) — "
#         f"creator: {permission.get('creator_name', '')}\n"
#         f"Attribution lagbe:\n{reuse.build_attribution(permission)}\n\n"
#         f"Download + edit korte: `!reuseconfirm {entry_id}`\n"
#         "Raw copy kokhono post hobe na — age cuts/captions/voiceover "
#         "diye edit kora hobe.")
#
# @bot.command(name="reuseconfirm")
# async def cmd_reuseconfirm(ctx, *, args: str = ""):
#     """`!reuseconfirm <id>` — CC video download + edit-er jonno ready koro."""
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can confirm reuse")
#         return
#     entry_id = (args or "").strip().split()[0] if (args or "").strip() else ""
#     entry = PENDING_REUSE.pop(entry_id, None)
#     if not entry:
#         await ctx.send("Ei reuse id-ta pelam na / expire hoye geche — "
#                        "`!reuse` diye abar banao (10 min-er modhye).")
#         return
#     video_id = entry["video_id"]
#     permission = entry["permission"]
#     await ctx.send(f"⬇️ CC video download hocche ({video_id})…")
#     data, reason = await asyncio.to_thread(
#         reuse.download_cc_video, video_id, permission)
#     reuse.log_decision(video_id, {
#         "license": permission.get("license", ""),
#         "downloaded": bool(data),
#         "why": reason,
#     }, log_path=REUSE_LOG_PATH)
#     if not data:
#         await ctx.send(f"❌ Download holo na: {reason}")
#         return
#     # Attribution + edit reminder — raw copy kokhono upload hobe na.
#     await ctx.send(
#         f"✅ Download hoyeche ({len(data) // 1024} KB).\n"
#         f"{reuse.build_attribution(permission)}\n\n"
#         "Ebar edit koro: `!repurpose` diye Shorts kato, caption/voiceover "
#         "dao, tarpor `!upload` diye confirm kore upload koro.")

# --- SURPRISE-B: !repurpose ---
# bot.py-r command section-e boshao.
# @bot.command(name="repurpose")
# async def cmd_repurpose(ctx, *, args: str = ""):
#     """`!repurpose` (+ video attachment, owner only).
#
#     Lomba video theke 3-ta Shorts kate (hook + 2 peak, 1080x1920,
#     caption burn). Fail hole LOUDLY janano hoy — silent skip na.
#     """
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can repurpose videos")
#         return
#     atts = [a for a in (getattr(ctx.message, "attachments", []) or [])
#             if social.is_video_attachment(a)]
#     if not atts:
#         await ctx.send("🎬 Video file attach koro — `!repurpose` diye "
#                        "3-ta Shorts katbo (hook + 2 peak).")
#         return
#     await ctx.send("✂️ 3-ta Shorts katchi (hook + 2 peak, 1080x1920)…")
#     video_bytes = await atts[0].read()
#     # ⚠️ KNOWN GAP: ekhane 60s dhora hoyeche. Coordinator-ke ashol
#     # duration ffmpeg -i diye probe kore nite hobe (videomaker-er
#     # _parse_duration_seconds-er moto), tarpor pick_segments()-e
#     # sei duration pathate hobe — na hole peak segment vul jaigate porbe.
#     duration = MAKEVIDEO_DEFAULT_SECONDS
#     try:
#         segments = repurpose.pick_segments(duration, [])
#         shorts = await asyncio.to_thread(
#             repurpose.cut_shorts, video_bytes, segments)
#     except Exception as exc:
#         await ctx.send(f"❌ Shorts kata jayni: {exc}")
#         return
#     for i, (clip, caption) in enumerate(shorts, 1):
#         await ctx.send(
#             f"✂️ Short {i}/3 — {caption}",
#             file=discord.File(io.BytesIO(clip),
#                               filename=f"short_{i}.mp4"))
#     await ctx.send("Upload korte `!upload` diye confirm koro.")

# --- SURPRISE-B: !aajkerkaaj (Boss Mode) ---
# bot.py-r command section-e boshao.
# @bot.command(name="aajkerkaaj")
# async def cmd_aajkerkaaj(ctx, *, args: str = ""):
#     """`!aajkerkaaj [niche]` (owner only) — Boss Mode: aajker 6-step plan.
#
#     research -> script -> voice -> visual -> editor -> dm.
#     Prottek step-er age narrate kora hoy; fail kora step LOUDLY
#     janano hoy, plan cholte thake — fake-done kokhono na.
#     """
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can run boss mode")
#         return
#     niche = (args or "").strip() or "general"
#     await ctx.send(f"📋 Aajker kaaj banacchi — niche: **{niche}**…")
#     plan = await asyncio.to_thread(
#         bossmode.build_day_plan, niche, generate_text)
#     lines = [f"📋 **Aajker Kaaj** ({niche}) — 6 step:"]
#     for i, step in enumerate(plan["steps"], 1):
#         lines.append(f"{i}. {step['title']}: {step['task']}")
#     await ctx.send("\n".join(lines))
#     # NOTE: step chalano (run_day_plan) ekhane plug korte hobe — prottek
#     # step-er runner holo bot-er ashol flow (!reel / !makevideo-er moto).
#     # Runner na thakle plan-ta shudhu dekhano hoy, chalano hoy na —
#     # fake-done bolbo na.
#     await ctx.send("Plan ready. Step chalate `!reel <topic>` / "
#                    "`!makevideo <topic>` use koro.")

# --- SURPRISE-B: !stock ---
# bot.py-r command section-e boshao.
# @bot.command(name="stock")
# async def cmd_stock(ctx, *, args: str = ""):
#     """`!stock <query>` (owner only) — Pexels/Pixabay stock video search.
#
#     Key na thakle plainly 'not configured' bolbe — fake URL kokhono na.
#     """
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can search stock videos")
#         return
#     query = (args or "").strip()
#     if not query:
#         await ctx.send("`!stock <query>` likho — jemon `!stock city night`.")
#         return
#     results, reason = await asyncio.to_thread(stock.search_stock, query)
#     if not results:
#         await ctx.send(f"❌ Stock video pelam na: {reason}")
#         return
#     lines = [f"🎞️ **Stock videos** — '{query}' ({len(results)}-ta):"]
#     for i, r in enumerate(results[:5], 1):
#         lines.append(f"{i}. {r['duration']:.0f}s — "
#                      f"{r.get('photographer') or 'unknown'} — {r['url']}")
#     await ctx.send("\n".join(lines))

# --- SURPRISE-B: !dmfunnel ---
# bot.py-r command section-e boshao.
# @bot.command(name="dmfunnel")
# async def cmd_dmfunnel(ctx, *, args: str = ""):
#     """`!dmfunnel list|add <keyword>|on <keyword>|off <keyword>` (owner only).
#
#     Keyword funnel: keu DM/comment-e keyword likhle bot auto-reply dey —
#     SUDHU 24h window-er modhye, funnel ON thakle.
#     """
#     if not _is_owner(ctx):
#         await ctx.send("only the server owner can manage DM funnels")
#         return
#     parts = (args or "").strip().split(None, 1)
#     action = parts[0].lower() if parts else "list"
#     rest = parts[1].strip() if len(parts) > 1 else ""
#     if action == "list" or not action:
#         await ctx.send(dmfunnels.funnel_summary(DM_FUNNELS))
#         return
#     if action == "add":
#         if not rest:
#             await ctx.send("`!dmfunnel add <keyword>` likho.")
#             return
#         funnel = await asyncio.to_thread(
#             dmfunnels.draft_funnel, rest, "", generate_text)
#         DM_FUNNELS.append(funnel)
#         await ctx.send(f"✅ Funnel banano holo: `{funnel.keyword}`\n"
#                        f"Reply 1: {funnel.replies[0]}\n"
#                        f"Reply 2: {funnel.replies[1]}")
#         return
#     if action in ("on", "off"):
#         keyword = rest.lower()
#         found = None
#         for f in DM_FUNNELS:
#             if f.keyword == keyword:
#                 found = f
#                 break
#         if not found:
#             await ctx.send(f"`{keyword}` funnel-ta pelam na — "
#                            "`!dmfunnel list` dekho.")
#             return
#         found.enabled = (action == "on")
#         await ctx.send(f"`{keyword}` funnel "
#                        f"{'ON ✅' if found.enabled else 'OFF ⛔'} holo.")
#         return
#     await ctx.send("`!dmfunnel list` / `!dmfunnel add <keyword>` / "
#                    "`!dmfunnel on|off <keyword>`")

# --- SURPRISE-B: !makevideo Track-A note ---
# MAKEVIDEO_HELP-er Track A section-er pore jog koro (bot.py, MAKEVIDEO_HELP):
#     "• Track A (Flow clip): Flow-e banano clip attach korle bot stitch + "
#     "voiceover + captions korbe. Clip na thakle stock video (`!stock "
#     "<query>`) ba CC video (`!reuse <id>`) use kora jay — kintu CC video "
#     "age edit korte hobe, raw copy kokhono upload hobe na.\\n"
#     "• Live voice (LIVE_VOICE=1) ekhono prepare-only — default OFF; "
#     "OFF thakle ba live fail korle ekhonkar request/response TTS path-e "
#     "cholbe, bot kokhono crash korbe na.\\n"
