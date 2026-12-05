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

## Six agent bots (multi-client)

Text-er jonno Aigent-i main bot thakbe. Tar pashe prottek agent-er NIJER
Discord bot account ache (6-ta alada token): prottek agent voice-e NIJER
tile niye boshe, NIJER voice-e bole, ar onno agent-er kotha shune uttor
dey. Ekjon agent arekjon-ke voice-e dakte pare — `!crosstest` diye test
koro (server owner only).

- Token: `DISCORD_TOKEN_RESEARCH`, `DISCORD_TOKEN_SCRIPT`,
  `DISCORD_TOKEN_VOICE`, `DISCORD_TOKEN_VISUAL`, `DISCORD_TOKEN_EDITOR`,
  `DISCORD_TOKEN_DM` (Render env vars, `render.yaml` + `.env.example` dekho).
  Token banate Step 2-er moto kore prottek agent-er jonno alada bot app
  banao (naam: Research Agent, Script Agent, …) — intents + invite
  ek-i rokom.
- Token na thakle oi agent-er voice bot off thake — Aigent ar baki agents
  choltei thake; token boshalei se online hoye jay.
- Agent-ra manush na thakle nijeder modhye majhe-majhe kotha bole
  (ambient talk, 10 min-er beshi gap-e, 2 min user-quiet-er pore) —
  manush voice-e dhuklei thambe, ar join greeting nebe.
- 24h best-effort: Render free + UptimeRobot-ei cholbe; Render restart
  hole bot 1–2 min offline theke nije theke fire ashe.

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
4. **Social research + captions:** `!viral fitness` → trending topics,
   hooks, keno viral hobe, kon format best. `!caption fitness tips` →
   YouTube Shorts / Instagram Reels / Facebook-er title, description,
   hashtags + on-video captions. `!music motivational` → Short-er jonno
   FREE YouTube Audio Library track + Shorts editor / CapCut-e add
   korar steps. Voice-e bolleo cholbe — agent choto summary bolbe,
   ar puro kaj-ta text channel-e pathabe.
5. **Upload:** video attach kore `!upload youtube <title>` (ba
   `instagram` / `facebook` / `all`) → Script Agent title/description/
   tags baniye dekhabe → tumi `!upload confirm <id>` likhle tobei
   upload hobe. Confirm chara kichu upload hoy na. `!upload` likhle
   kon platform connected dekhabe. `!mux` (video + audio attach kore)
   → ffmpeg diye mix kore file ferot debe.

---

## Social connect (YouTube / Instagram / Facebook)

Upload-er jonno token lagbe — token chara `!upload` plainly bolbe
"not connected yet", kokhono fake success dekhabe na.

- **YouTube:** Google Cloud Console-e YouTube Data API v3 enable koro →
  OAuth client (Web application, redirect URI:
  `https://editz-agents-privacy.onrender.com/privacy-policy.html`) →
  authorize koro → refresh token + client id/secret Render env vars-e
  boshao: `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`,
  `YOUTUBE_REFRESH_TOKEN`. (Default quota ~10,000 units/day ≈ 6 uploads/day.)
- **Instagram:** Instagram Business/Creator account Facebook Page-er
  sathe link thakte hobe. Meta app theke long-lived token nao
  (`instagram_basic` + `instagram_content_publish` + comment/DM reply-er
  jonno `instagram_manage_comments` + `instagram_manage_messages`) →
  Render env vars: `INSTAGRAM_USER_ID`, `INSTAGRAM_ACCESS_TOKEN`. Video-ta public URL-e
  lagbe — bot nijer URL-e serve kore dey (`/uploads/<random>.mp4`,
  1 ghonta TTL), kono third party lage na.
- **Facebook:** Page-er long-lived Page token nao → Render env vars:
  `FACEBOOK_PAGE_ID`, `FACEBOOK_PAGE_ACCESS_TOKEN`.

Token renew: Instagram/Facebook long-lived token ~60 din pore expire
hoy — tokhon abar token setup korte hobe. YouTube refresh token
long-lived (revoke na korle).

---

## Video maker + post-upload edit (`!makevideo`, `!ytedit`, `!igcomments`, `!igdm`)

- **`!makevideo <topic> [--veo | --veo-fast] [seconds]`** (server owner only) —
  Editor Agent video banay: Script Agent script likhe → Voice Agent voiceover
  kore → Visual Agent visuals dey → Editor Agent ffmpeg-e assemble kore
  (1080x1920, captions, transitions) → video-ta channel-e post kore, ar
  `!upload confirm <id>`-te upload hoy (YouTube + Instagram).
- **Track A (default, free):** stills/clips + AI voiceover + captions diye REAL
  video assemble — AI-generated motion NA. Photo/clip attach korle segulo
  visuals hisebe use hoy. **Google Flow (tomar PRO account) primary
  source:** flow.google.com (Veo 3.1 Lite) — 8s clip = 10 credit;
  mashe 1,000 credit (reset Dec 17) + din-e 50 credit; 1-min video ≈
  8 clip = 80 credit → din-e ~1-ta 1-min video sustained, monthly pool
  diye ek dine 3–4-tao sombhob. Flow clip MP4 attach korle bot stitch
  kore dey. Kling free DEAD (mashe 10 credit, cheapest clip 18) — Flow
  na hole fallback: PixVerse, Dreamina, Hailuo (free daily credits).
- **Track B (paid, `--veo` / `--veo-fast`):** Veo 3.1 Lite/Fast via Gemini API —
  8s clip, 60s video-er jonno ~8 clip chain korte hoy. Billing-enabled Gemini
  key lagbe: Render env var `GEMINI_API_KEY_VEO` (na thakle bot plainly bolbe
  ar Track A use korbe). Lite 720p $0.05/sec ≈ $3.20/min; Fast $0.10/sec
  ≈ $6.40/min.
- **`!ytedit <video-id|last-upload> [title=...] [description=...] [tags=...] [privacy=...]`**
  — upload-er pore YouTube video edit (owner only). **`!ytthumb <video-id|last-upload>`**
  + image attach — thumbnail bodlao.
- **`!igcomments`** — IG post-er comment list + Gemini draft + `!igcomments reply <n> [text]`.
  **`!igautoreply on/off`** — auto-reply (default OFF). **`!igdm` / `!igdmautoreply on/off`**
  — IG DM-ei rokom (reply sudhu 24h window-er modhye). **`!igedit`** — profile
  pic/bio/caption kibhabe app-e edit korbe (API diye hoy na, bot sudhu guide kore).
- **`!trending`** — YouTube Trending (India) ekhon ki cholche (Research Agent-er real source).

---

## Surprise Brain (Phase 2 — agents-er vetorer brain)

- **Live web brain (Research):** `webbrain.py` — DuckDuckGo search +
  page-reading, kono key lage na. `!radar <niche>` sokaler top-5 trend
  dekhay (YouTube Trending India + live web). Live data na pele plainly
  bole — kokhono fake trending number banay na.
- **Viral score:** `!viralscore <idea> [trend=8 hook=7 novelty=6]` —
  0–100 score + 2–3-ta reason (formula public: 40% trend fit + 35%
  hook + 25% novelty). Default value dile ROUGH bole flag hoy.
- **Competitor watch:** `!competitors` — COMPETITOR_CHANNEL_IDS env
  var-e dewa channel-gulo-r latest video 2x views pelei alert. Prothom
  dekha-y baseline set hoy, alert na.
- **Content calendar:** `!calendar <niche>` — 7 din-er plan (topic +
  format + hook), week-start Monday onujayi memory-te cache thake.
- **Daily work log:** prottek agent-er kaj `logs/<agent>-YYYY-MM-DD.jsonl`-e
  joma hoy. Voice-e "tumi ki kaj korecho?" / "Aigent, ki kaj korecho?"
  jiggesh korle mukhe choto summary + text-e puro list. `!today`
  (sobar) ar `!report <agent> [date]` — log-e ja nei ta "korechi" bola
  hoy na. **Note:** Render free filesystem deploy-er por wipe hoy —
  log/memory ek deploy-er modhyei thake (restart-e thake, redeploy-e na).
- **Auto-post:** `!autopost on/off/status` (owner only, default OFF) —
  SUDHU bot-er nijer banano ORIGINAL video, dine max 5-ta, age Gemini
  self-check (fail = post hobe na, boss-ke DM). `!autopost off`
  kill-switch. Manual `!upload confirm` flow jemon chilo temon-i ache.
- **Permission-checked re-use:** `!reuse <youtube-id-or-url>` — age
  YouTube license check: SUDHU Creative Commons (CC-BY) ba description-e
  sposhto "free to use" lekha thaklei download; standard license hole
  SKIP. Attribution (creator + original URL) badhyotamulok, ar age edit
  (cuts/captions/voiceover) korte hobe — raw copy kokhono post hoy na.
  Instagram theke kokhono download na. Prottek decision
  `reuse-decisions.jsonl`-e log hoy. `!reuseconfirm <id>` diye download.
- **Repurpose:** `!repurpose` (+ video attach) — lomba video theke 3-ta
  Shorts (hook + 2 peak, 1080x1920). Duration ashol video theke probe
  kora hoy.
- **Boss Mode:** `!aajkerkaaj [niche]` — 6-step din-er plan (research →
  script → voice → visual → editor → dm). Plan dekhano hoy; step
  chalate `!reel` / `!makevideo` use koro (runner plug kora baki — plan
  chalano hoyeche bole fake claim kora hoy na).
- **Stock video:** `!stock <query>` — Pexels/Pixabay (key thakle).
  Key na thakle "not configured" bole.
- **DM funnels:** `!dmfunnel list|add <keyword>|on|off` — keyword-e
  auto-reply chain; auto-send SUDHU funnel ON + 24h window-er modhye.
- **Cross-post:** `!upload`-e caption package ekhon prottek platform-er
  jonno tune hoy (YouTube full description, IG short caption +
  hashtags, FB conversational).
- **Live voice (prepare-only):** `LIVE_VOICE=1` dile Gemini Live
  streaming path (`livevoice.py`) try korbe; default OFF ba live fail
  korle ekhonkar request/response TTS path-e cholbe — kokhono crash na.
  Ack clip instant, full reply ~1–2s-e stream hoy; millisecond-e full
  reply kokhono claim kora hoy na.
- **Style mirroring:** agent-ra tomar bhasha/style-e uttor dey
  (Bangla/Banglish/Hindi/Hinglish/English), 1–3-ta choto sentence.

## Honest limits (age theke jene rakho)

- **Voice (General voice, 24/7):** Aigent + 6 agent bots — protteke NIJER
  bot account niye General voice channel-e boshe, shone + bole — pip-only
  audio (imageio-ffmpeg + build_opus.py theke libopus, apt-get lagena).
  Prottek agent NIJER voice-e (Kore/Aoede/Sulafat/Leda/Callirrhoe/Zephyr)
  bole. Voice-e bolle choto summary shonabe, ar asol kaj-ta (idea/script/
  prompt/plan/DM setup) text channel-e pathabe. `/health`-e
  `opus_loaded` + `ffmpeg` + `voice_selftest` dekhe voice-er obostha
  check kora jay; `!voice`-e prottek agent bot-er status-o dekhay.
- **24h online = host-er upor:** Render free + UptimeRobot-e bot jagiye
  thake; Render kokhono restart korle bot 1–2 min-er jonno offline jete
  pare, tarpor nije theke abar online hoy. 100% guarantee chaile Render
  paid plan ($7/mo) ba onno always-on host lagbe.
- **Bot-er jonno tomar server + token lagbei** — token chara bot online
  hote parbe na. Token kauke dio na; keu pele bot-ta tomar server theke
  control korte parbe.
- **Intents ON kortei hobe** (Step 2.3) — na korle join greeting ar naam
  shona kaj korbe na.
- **Uploads (confirm-gated):** `!upload` sudhu tokhon-i upload kore
  jokhon tumi video attach korecho AND `!upload confirm <id>` diye
  confirm korecho. Token na thakle "not connected yet" bole. YouTube
  default quota ≈ 6 uploads/day. Instagram Reels-er jonno video-ta
  public URL-e lagbe — bot nijer Render URL-e serve kore (random
  token, 1 ghonta TTL). **Bot kokhono YouTube theke music download
  kore na, ar video-te audio bake kore na** — music suggest kore
  (YouTube Audio Library free tracks), ar `!mux` sudhu tomar dewa
  video + audio file mix kore.
- **No auto-post / no auto-DM (default):** agents sudhu text dey — post ar DM tumi
  nije korbe (app-er motoi niyom). Upload-o sudhu tomar confirm-er
  porei hoy. IG comment/DM auto-reply SUDHU tokhon-i chole jokhon tumi
  nije `!igautoreply on` / `!igdmautoreply on` likhe chalu koro — default OFF.
  `!autopost on` dile SUDHU bot-er nijer banano original video dine max
  5-ta auto-post hoy (self-check soho); `!autopost off` kill-switch.
- **Gemini key chara** agents reply dite parbe na — key boshanor age bot
  plainly bolbe key missing.
- **Speaking — Jarvis voices, human-like (Round 4):** prottek agent NIJER
  Jarvis voice-e bole (Research=Kore, Script=Aoede, Voice=Sulafat,
  Visual=Leda, Editor=Callirrhoe, DM=Zephyr — 29-ta Gemini voice-er
  moddhe theke), NIJER Gemini key diye (3-ta model: 3.1-flash-tts-preview →
  2.5-flash-preview-tts → 3.8-flash-tts, prottek-ta 2-bar try). Kintu 6-ta key EKI Gemini
  project-e, tai free-tier TTS quota sesh hole 3-ta model-i ek sathe
  429 dey — tokhon chain cholte thake: (2) ElevenLabs (Jarvis-er premium
  voice, SUDHU tokhon-i jokhon env-e key + voice id bosano ache — na
  thakle cleanly skip, kokhono key chawa hoy na), (3) Edge TTS
  (Microsoft, free, key lage na) — prottek agent NIJER Bengali neural
  voice-e (bn-IN/bn-BD sudhu, kokhono mr-IN na), SSML-e manush-er moto
  pause diye (sentence-er majhe 350ms, !/?-er pore 450ms, comma-te 150ms),
  (4) device TTS (local engine, last resort). Bola reply choto rakha hoy
  (max 3 sentence / 600 char) — full reply text-e post hoy. Gemini quota
  fire ele bot nije theke Gemini-te fire jay. `/health`-e `tts_engine`
  dekhay kon engine-e bolche, ar `last_voice_error`-e kon model/key 429
  diyeche lekha thake.
- **Per-agent alada account:** ekhon 6 agents-er NIJER Discord bot
  account ache (6-ta token, "Six agent bots" section dekho) — channel-e
  naam/avatar alada, ar voice-e 6-ta alada tile dekhabe. Text reply ekhono
  Aigent-er webhook diye ashe.
- **Video (`!makevideo`):** Google Flow PRO account-e: 8s Veo 3.1 Lite
  clip = 10 credit; mashe 1,000 credit + din-e 50 credit; 1-min video
  ≈ 8 clip = 80 credit → din-e ~1-ta 1-min video sustained, monthly
  pool diye ek dine 3–4-ta sombhob. Oi volume-er upore paid Veo Track B
  lagbe (~$3/min Lite). Free clip-e watermark thakte pare.
  Stills diye assemble kora video-ke bot kokhono AI-generated motion bole
  na. AI motion-video generation (text-to-video) ei account-er
  country/region-e available na — tai motion sudhu Flow/Veo clip theke ase.
