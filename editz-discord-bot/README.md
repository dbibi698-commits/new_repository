# Editz Agents — Discord System 🤖

**6 agents, tomar Discord server-e, 24 ghonta online.** Server-e join korlei
ba voice channel-e dhuklei team nije theke greet korbe. Naam dhore dakle **sei
agent-i** uttor dibe — nijer style-e, nijer naam + avatar diye.

- 🔍 **Research Agent** — trending reels-er pattern + 5 reel ideas
- ✍️ **Script Agent** — 25 sec Hinglish script (hook + script + caption)
- 🎙️ **Voice Agent** — script-ke voice-ready (pause + tone)
- 🎨 **Visual Agent** — Google Flow prompts (model shots + 8 sec video)
- 🎬 **Editor Agent** — full edit plan + IG/YT export
- 💬 **DM Agent** — keyword DM setup (keyword + auto-reply + DM text)

**Ki bhabe kaaj kore:** EKTAl bot app + EKTAl token. Prottek agent-er reply
jay tar NIJER webhook diye — tai channel-e prottek agent-er alada naam +
avatar dekhay. (6-ta alada bot banano jeto, kintu 6-ta token + 6-ta app
manage kora user-er jonno jhamela — tai ei 1-bot + 6-webhook design.)

---

## Tumi ja korbe (5-ta step, ~10 min)

> ⚠️ Ami (Muse) tomar Discord account-e login korte parbo na, ar korbo-o na.
> Token tumi nije banabe — password kothao dite hobe na, kauke pathate hobe na.

### Step 1 — Discord server + channel banao
1. Discord app kholo → **+ (Add a Server)** → **Create My Own** → naam dao
   (jemon `Editz Agents`) → Create.
2. Server-er modhye ekta text channel banao: naam **`editz-agents`**
   (right-click server → Create Channel → Text Channel).
3. Ekta voice channel-o banao (jemon `agents-voice`) — voice-join greeting-er jonno.

### Step 2 — Bot application banao (discord.com/developers)
1. Browser-e jao: **https://discord.com/developers/applications** → **New Application**
   → naam dao **`Editz Agents`** → Create.
2. Left menu → **Bot** → **Reset Token** → token-ta **copy** koro
   (kauke dekhao na, chat-e-o pathio na).
3. Oi Bot page-ei, **Privileged Gateway Intents**-er niche 3-ta ON koro:
   - ✅ **Server Members Intent** (join greeting-er jonno)
   - ✅ **Message Content Intent** (naam shonbar jonno)
   - ✅ **Presence Intent** (optional)
   → **Save Changes**.
4. Left menu → **OAuth2 → URL Generator** → Scopes: ✅ **bot** →
   Bot Permissions: ✅ **Send Messages**, **Manage Webhooks**, **Embed Links**,
   **Read Message History**, **Connect**, **Speak** (voice-er jonno),
   **Use Voice Activity** → nicher **Generated URL** copy kore browser-e kholo
   → tomar server select kore **Authorize** koro.
   (Bot-ta server-e dhuke jabe. Offline dekhabe — thik ache, hosting-er pore online hobe.)

### Step 3 — Gemini key nao (free)
1. **https://aistudio.google.com/apikey** → **Create API key** → copy koro.
   (Free, kono payment lage na.)

### Step 4 — Render-e host koro (free, 24h)
1. Ei folder-er code GitHub-e push koro (ba Render-e **New → Web Service →
   Build from GitHub** diye ei repo select koro).
   - **Build Command:** `pip install -r requirements.txt && python build_opus.py`
   - **Start Command:** `python bot.py`
   - **Plan:** Free
2. Render → **Environment**-e variable boshao:
   - `DISCORD_TOKEN` = Step 2-er token
   - `GEMINI_API_KEY` = Step 3-er key (shared key — voice-understand + fallback)
   - (Optional, recommended) prottek agent-er NIJER key — alada brain:
     `GEMINI_API_KEY_RESEARCH`, `GEMINI_API_KEY_SCRIPT`,
     `GEMINI_API_KEY_VOICE`, `GEMINI_API_KEY_VISUAL`,
     `GEMINI_API_KEY_EDITOR`, `GEMINI_API_KEY_DM`
     (jekono agent-er key na thakle shared key use hobe.)
   (Optional: `CHANNEL_ID` = #editz-agents channel-er ID — right-click
   channel → Copy Channel ID — ar `VOICE_ENABLED=1` voice-er jonno.)
3. **Deploy** → log-e `logged in as Editz Agents` dekhlei bot **online** ✅
   (Discord-e bot-er status green hobe.)

### Step 5 — UptimeRobot diye jagiye rakho (free tier ghumay!)
Render free plan ~15 min kono traffic na pele ghumiye jay. Tai:
1. **https://uptimerobot.com** (free account) → **Add New Monitor**
   → Type **HTTP(s)** → URL: tomar Render service-er URL
   (jemon `https://editz-agents-discord.onrender.com/health`)
   → Interval **5 minutes** → Create.
2. Eta proti 5 min-e bot-ke jagabe — bot 24h online thakbe. ✅

---

## Test koro (Discord-e)

1. **Join greeting:** Server theke beriye abar join koro (ba onno kauke invite
   koro) → 6 agents ek-ek kore greet korbe. 🎉
2. **Voice-join greeting:** voice channel-e dhoko → text channel-e team
   greet korbe, ar bot voice-e-o ekta agent greet korbe (rotate kore,
   nijer voice-e).
3. **Voice chat:** General voice channel-e dhoko — bot okhane boshe ache.
   Mukhe naam dhore dako (`Voice Agent, script-ta voice-ready koro`) →
   sei agent-i voice-e uttor dibe (nijer voice-e), ar asol kaj-ta
   (script/prompt/plan) text channel-e-o pathiye dibe.
3. **Naam dhore dako:** `#editz-agents`-e likho:
   `Research Agent, fitness niche-e 5-ta reel idea dao`
   → sudhu Research Agent uttor dibe, nijer naam + avatar diye.
4. **`!agents`** → 6 agent-er list. **`!reel fitness tips`** → full One-Reel
   Flow (6 agents ekbar-e). **`!greet`** → greeting abar.

---

## Honest limits (age theke jene rakho)

- **Voice (General voice, 24/7):** bot General voice channel-e boshe
  shone + bole — pip-only audio (imageio-ffmpeg + build_opus.py theke
  libopus, apt-get lagena). **Discord-er niyom: 1-ta bot-i voice-e dhukte
  pare** — 6 agents alada kore voice-e dhukte pare na; 1-ta bot-i prottek
  agent-er NIJER voice-e (Kore/Aoede/Sulafat/Leda/Callirrhoe/Zephyr)
  bole. Voice-e bolle choto summary shonabe, ar asol kaj-ta (idea/script/
  prompt/plan/DM setup) text channel-e pathabe. `/health`-e
  `opus_loaded` + `ffmpeg` + `voice_selftest` dekhe voice-er obostha
  check kora jay.
- **24h online = host-er upor:** Render free + UptimeRobot-e bot jagiye
  thake; Render kokhono restart korle bot 1–2 min-er jonno offline jete
  pare, tarpor nije theke abar online hoy. 100% guarantee chaile Render
  paid plan ($7/mo) ba onno always-on host lagbe.
- **Bot-er jonno tomar server + token lagbei** — token chara bot online
  hote parbe na. Token kauke dio na; keu pele bot-ta tomar server theke
  control korte parbe.
- **Intents ON kortei hobe** (Step 2.3) — na korle join greeting ar naam
  shona kaj korbe na.
- **No auto-post / no auto-DM:** agents sudhu text dey — post ar DM tumi
  nije korbe (app-er motoi niyom).
- **Gemini key chara** agents reply dite parbe na — key boshanor age bot
  plainly bolbe key missing.
- **Per-agent alada account noy:** 6 agents 1-ta bot-er webhook diye ashe —
  channel-e naam/avatar alada dekhay, kintu Discord-er member list-e 1-tai
  bot dekhabe (6-ta noy). 6-ta asol bot account chaile 6-ta token lagbe —
  chaile pore oi version-o banano jabe.
