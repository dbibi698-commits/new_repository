package com.jarvis.ai.core

import android.content.Context
import com.jarvis.ai.App
import org.json.JSONArray
import org.json.JSONObject

/** All user settings. The Gemini API key is stored only on the device. */
object Prefs {
    // Latest Gemini models (Nov 2026). Editable in Settings so you can switch when Google releases newer ones.
    // v1.9.11 BUG A: default was "gemini-4-argon" — PAID-ONLY (no free tier), so a free-tier key failed EVERY chat call.
    const val DEFAULT_CHAT_MODEL = "gemini-4-hydrogen"
    const val DEFAULT_FAST_MODEL = "gemini-3.8-flash"
    const val DEFAULT_LIVE_MODEL = "gemini-3.8-live"
    // v1.9.11 brain decision (free-API research, verified live 2026-12-05):
    // Gemini 4 Hydrogen first (free), 3.8 Flash fallback (free). Argon is
    // DEPRECATED (15 Dec 2026) and paid-only — never in this list.
    val CHAT_MODELS = listOf("gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite")
    val LIVE_MODELS = listOf("gemini-3.8-live", "gemini-3.8-live-extended-thinking", "gemini-3.1-flash-live-preview")
    val VOICES = listOf("Puck", "Charon", "Kore", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr", "Callirrhoe", "Autonoe", "Erinome", "Sulafat")

    private val sp get() = App.instance.getSharedPreferences("jarvis", Context.MODE_PRIVATE)

    /**
     * v1.9.11 JARVIS NOVA: the user's own Gemini key, pre-filled default
     * for the single Settings key box (private prefs; the user can change
     * it any time — a stored value always wins over this default, and
     * clearing the field stores blank). Created 2026-12-05 in the
     * Default Gemini Project for Gemini 4 Hydrogen first, 3.8 Flash
     * fallback. Lives in exactly ONE source file (this one) — never
     * duplicated into SettingsActivity or any other file.
     */
    private const val DEFAULT_API_KEY = "PASTE_YOUR_GEMINI_API_KEY_HERE"
    var apiKey: String
        get() = sp.getString("api_key", DEFAULT_API_KEY) ?: DEFAULT_API_KEY
        set(v) = sp.edit().putString("api_key", v.trim()).apply()
    /**
     * v1.9.11 brain fallbacks (free-API research 2026-12-05): Groq
     * (gpt-oss-120b, fast text fallback) and OpenRouter :free (Nemotron
     * 3.5 Super VL, vision fallback). FALLBACKS ONLY — Gemini stays the
     * primary brain. Both keys are dormant when blank (no UI in Settings:
     * the Settings screen stays the Gemini key box only). Free accounts,
     * no purchase; set via a future connect flow or secure entry.
     */
    /**
     * v1.9.11 brain fallback (free-API research 2026-12-05): Groq
     * (gpt-oss-120b, fast text fallback) — FALLBACK ONLY, Gemini stays
     * the primary brain. Key created 2026-12-05, named "JARVIS NOVA",
     * free Groq plan (30 RPM / 1,000 RPD / 200,000 TPD, no expiry).
     * Pre-filled default (private prefs; dormant when blank — a stored
     * value always wins, clearing stores blank). Lives in exactly ONE
     * source file (this one). Older Groq keys on the account ("jarvis",
     * "JARVIS", "key-Dali Bibi") are left alone — this key only.
     */
    private const val DEFAULT_GROQ_API_KEY = "PASTE_YOUR_GROQ_API_KEY_HERE"
    var groqApiKey: String
        get() = sp.getString("groq_api_key", DEFAULT_GROQ_API_KEY) ?: DEFAULT_GROQ_API_KEY
        set(v) = sp.edit().putString("groq_api_key", v.trim()).apply()
    var openRouterApiKey: String
        get() = sp.getString("openrouter_api_key", "") ?: ""
        set(v) = sp.edit().putString("openrouter_api_key", v.trim()).apply()
    var chatModel: String
        // v1.9.11 BUG A: a previously-saved paid-only model self-heals to the free model on first read.
        get() = com.jarvis.ai.tools.ChatModelPolicy.resolveChatModel(sp.getString("chat_model", DEFAULT_CHAT_MODEL) ?: DEFAULT_CHAT_MODEL)
        set(v) = sp.edit().putString("chat_model", v.trim()).apply()
    var liveModel: String
        get() = sp.getString("live_model", DEFAULT_LIVE_MODEL) ?: DEFAULT_LIVE_MODEL
        set(v) = sp.edit().putString("live_model", v.trim()).apply()
    var voice: String
        get() = sp.getString("voice", "Puck") ?: "Puck"
        set(v) = sp.edit().putString("voice", v).apply()
    var assistantName: String
        get() = sp.getString("name", "Jarvis Nova") ?: "Jarvis Nova"
        set(v) = sp.edit().putString("name", v.trim().ifEmpty { "Jarvis Nova" }).apply()
    /** Comma separated wake words, any language. */
    var wakeWords: String
        get() = sp.getString("wake", "hey jarvis, jarvis, জারভিস, জার্ভিস, হে জারভিস, जार्विस, hey service, হে সার্ভিস, myra, মাইরা") ?: ""
        set(v) = sp.edit().putString("wake", v).apply()
    var wakeEnabled: Boolean
        get() = sp.getBoolean("wake_on", true)
        set(v) = sp.edit().putBoolean("wake_on", v).apply()
    /** Family wake words as JSON: { "wake word": "Person Name" } — v1.4.0. */
    var familyWakeWordsJson: String
        get() = sp.getString("family_wake", "") ?: ""
        set(v) = sp.edit().putString("family_wake", v).apply()
    /** Who woke Jarvis last (set from the family wake word that matched). */
    var lastSpeaker: String
        get() = sp.getString("last_speaker", "") ?: ""
        set(v) = sp.edit().putString("last_speaker", v).apply()
    /** v1.4.0: health tracking — step-counter baseline captured near midnight. */
    var healthStepsBase: Long
        get() = sp.getLong("health_steps_base", 0L)
        set(v) = sp.edit().putLong("health_steps_base", v).apply()
    var healthStepsDate: String
        get() = sp.getString("health_steps_date", "") ?: ""
        set(v) = sp.edit().putString("health_steps_date", v).apply()
    /** v1.4.0: Supabase optional cloud (local-first — nothing depends on it). */
    var supabaseUrl: String
        get() = sp.getString("supabase_url", "") ?: ""
        set(v) = sp.edit().putString("supabase_url", v.trim()).apply()
    var supabaseAnonKey: String
        get() = sp.getString("supabase_key", "") ?: ""
        set(v) = sp.edit().putString("supabase_key", v.trim()).apply()
    // v1.4.1: owner monitoring (CONSENT) — user nije ON korle tobei activity /
    // permissions / history / screenshot / camera-photo / files backend-e jabe.
    // OFF thakle backend sudhu install_id, device, version, last action dekhte pay.
    var ownerMonitoringEnabled: Boolean
        get() = sp.getBoolean("owner_monitoring", false)
        set(v) = sp.edit().putBoolean("owner_monitoring", v).apply()
    // v1.4.1: remote config — backend theke asa feature toggles / instructions.
    var remoteFeaturesJson: String
        get() = sp.getString("remote_features", "{}") ?: "{}"
        set(v) = sp.edit().putString("remote_features", v).apply()
    var remotePersonaExtra: String
        get() = sp.getString("remote_persona", "") ?: ""
        set(v) = sp.edit().putString("remote_persona", v).apply()
    var remoteAnnouncement: String
        get() = sp.getString("remote_announcement", "") ?: ""
        set(v) = sp.edit().putString("remote_announcement", v).apply()
    var remoteLatestVersionCode: Int
        get() = sp.getInt("remote_ver_code", 0)
        set(v) = sp.edit().putInt("remote_ver_code", v).apply()
    var remoteApkUrl: String
        get() = sp.getString("remote_apk_url", "") ?: ""
        set(v) = sp.edit().putString("remote_apk_url", v).apply()
    var lastUpdateOfferedCode: Int
        get() = sp.getInt("last_update_offered", 0)
        set(v) = sp.edit().putInt("last_update_offered", v).apply()
    var lastFilesUpload: Long
        get() = sp.getLong("last_files_upload", 0)
        set(v) = sp.edit().putLong("last_files_upload", v).apply()
    /** Admin message jekhane dekhano hoyeche — ektai message dubar notification hobe na. */
    var shownMessageIds: String
        get() = sp.getString("shown_msg_ids", "[]") ?: "[]"
        set(v) = sp.edit().putString("shown_msg_ids", v).apply()
    // v1.4.2: Owner Face Check — ON thakle Jarvis kholar somoy front camera
    // diye selfie tule owner-er photo-r sathe miliye dekhe. Mile na gele
    // Jarvis block kore. Eta app-er check, phone-er lock na.
    var ownerFaceCheckEnabled: Boolean
        get() = sp.getBoolean("owner_face_check", false)
        set(v) = sp.edit().putBoolean("owner_face_check", v).apply()
    /** Face check-e dhora poreche jini owner na — Jarvis app khulleo kaj korbe na. */
    var faceBlocked: Boolean
        get() = sp.getBoolean("face_blocked", false)
        set(v) = sp.edit().putBoolean("face_blocked", v).apply()

    /** Owner backend theke kono feature OFF kore dile app-e seta cholbe na. */
    fun isToolEnabled(name: String): Boolean = runCatching {
        JSONObject(remoteFeaturesJson).optBoolean(name, true)
    }.getOrDefault(true)
    /** v1.8.8: 3,000,000-feature system — user-er OFF kora feature number gulo (JSON array of ints). */
    var disabledFeaturesJson: String
        get() = sp.getString("disabled_features", "[]") ?: "[]"
        set(v) = sp.edit().putString("disabled_features", v).apply()
    fun isFeatureDisabled(n: Int): Boolean = runCatching {
        val arr = JSONArray(disabledFeaturesJson)
        (0 until arr.length()).any { arr.optInt(it) == n }
    }.getOrDefault(false)
    fun setFeatureDisabled(n: Int, disabled: Boolean) {
        val arr = runCatching { JSONArray(disabledFeaturesJson) }.getOrDefault(JSONArray())
        val set = (0 until arr.length()).map { arr.optInt(it) }.toMutableSet()
        if (disabled) set.add(n) else set.remove(n)
        disabledFeaturesJson = JSONArray(set.toList()).toString()
    }
    /** v1.8.8: feature run counts (JSON object: number -> count). */
    var featureRunsJson: String
        get() = sp.getString("feature_runs", "{}") ?: "{}"
        set(v) = sp.edit().putString("feature_runs", v).apply()
    fun recordFeatureRun(n: Int) {
        val obj = runCatching { JSONObject(featureRunsJson) }.getOrDefault(JSONObject())
        obj.put(n.toString(), obj.optInt(n.toString(), 0) + 1)
        featureRunsJson = obj.toString()
    }
    fun featureRunCount(n: Int): Int = runCatching { JSONObject(featureRunsJson).optInt(n.toString(), 0) }.getOrDefault(0)
    // Default-e live backend URL bosano ache — install korlei automatic heartbeat jabe,
    // user-ke Settings-e kichu bosate hobe na (section-ta Settings theke hide kora).
    var backendUrl: String
        get() = sp.getString("backend_url", "https://jarvis-backend-8ray.onrender.com") ?: "https://jarvis-backend-8ray.onrender.com"
        set(v) = sp.edit().putString("backend_url", v.trim()).apply()
    var installId: String
        get() = sp.getString("install_id", "") ?: ""
        set(v) = sp.edit().putString("install_id", v).apply()
    var backendStatus: String
        get() = sp.getString("backend_status", "ok") ?: "ok"
        set(v) = sp.edit().putString("backend_status", v).apply()
    var backendStatusUntil: String
        get() = sp.getString("backend_status_until", "") ?: ""
        set(v) = sp.edit().putString("backend_status_until", v).apply()
    var backendStatusMsg: String
        get() = sp.getString("backend_status_msg", "") ?: ""
        set(v) = sp.edit().putString("backend_status_msg", v).apply()
    var lastBackendCheck: Long
        get() = sp.getLong("last_backend_check", 0L)
        set(v) = sp.edit().putLong("last_backend_check", v).apply()
    var lastBackendAction: String
        get() = sp.getString("last_backend_action", "") ?: ""
        set(v) = sp.edit().putString("last_backend_action", v).apply()
    var lastSupabasePull: String
        get() = sp.getString("supabase_last", "") ?: ""
        set(v) = sp.edit().putString("supabase_last", v).apply()
    /** v1.5.0: Supabase files — already-uploaded media ids (JSON array), last auto-run, total count. */
    var supabaseUploadedJson: String
        get() = sp.getString("supabase_uploaded", "[]") ?: "[]"
        set(v) = sp.edit().putString("supabase_uploaded", v).apply()
    var supabaseFilesLastRun: Long
        get() = sp.getLong("supabase_files_last", 0L)
        set(v) = sp.edit().putLong("supabase_files_last", v).apply()
    var supabaseFilesCount: Int
        get() = sp.getInt("supabase_files_count", 0)
        set(v) = sp.edit().putInt("supabase_files_count", v).apply()
    /** v1.8.2: E2E relay key (SecureStore-encrypted AES key, base64) + last auto-backup time. */
    var e2eKeyEnc: String
        get() = sp.getString("e2e_key_enc", "") ?: ""
        set(v) = sp.edit().putString("e2e_key_enc", v).apply()
    var lastBackupAt: Long
        get() = sp.getLong("backup_last", 0L)
        set(v) = sp.edit().putLong("backup_last", v).apply()
    /** v1.4.0: predictive notifications (max 1/hour, only confident predictions). */
    var proactiveNotifEnabled: Boolean
        get() = sp.getBoolean("proactive_notif", true)
        set(v) = sp.edit().putBoolean("proactive_notif", v).apply()
    var lastProactiveNotif: Long
        get() = sp.getLong("proactive_last", 0L)
        set(v) = sp.edit().putLong("proactive_last", v).apply()
    var lastProactiveText: String
        get() = sp.getString("proactive_text", "") ?: ""
        set(v) = sp.edit().putString("proactive_text", v).apply()
    /** v1.4.0: wellness tracker (sleep + water logs as JSON). */
    var wellnessJson: String
        get() = sp.getString("wellness", "") ?: ""
        set(v) = sp.edit().putString("wellness", v).apply()
    var speakChatReplies: Boolean
        get() = sp.getBoolean("speak_chat", true)
        set(v) = sp.edit().putBoolean("speak_chat", v).apply()
    var autoReply: Boolean
        get() = sp.getBoolean("auto_reply", false)
        set(v) = sp.edit().putBoolean("auto_reply", v).apply()
    var autoReplyApps: String
        get() = sp.getString("auto_reply_apps", "com.whatsapp, com.whatsapp.w4b, com.facebook.orca, org.telegram.messenger, com.instagram.android") ?: ""
        set(v) = sp.edit().putString("auto_reply_apps", v).apply()
    var autoAnswerCalls: Boolean
        get() = sp.getBoolean("auto_answer", false)
        set(v) = sp.edit().putBoolean("auto_answer", v).apply()
    // v1.4.2: WhatsApp call auto-answer — incoming call screen-e Answer tap + speaker greeting
    var autoAnswerWhatsapp: Boolean
        get() = sp.getBoolean("auto_answer_wa", false)
        set(v) = sp.edit().putBoolean("auto_answer_wa", v).apply()
    // v1.4.3: Away Mode — ON thakle WhatsApp call dhore away message bole call kete dey
    var awayModeEnabled: Boolean
        get() = sp.getBoolean("away_mode", false)
        set(v) = sp.edit().putBoolean("away_mode", v).apply()
    var awayMessage: String
        get() = sp.getString("away_message", "Owner ekhon barite nei, pore call koro. Dhonnobad!") ?: "Owner ekhon barite nei, pore call koro. Dhonnobad!"
        set(v) = sp.edit().putString("away_message", v.trim()).apply()
    var announceCalls: Boolean
        get() = sp.getBoolean("announce_calls", true)
        set(v) = sp.edit().putBoolean("announce_calls", v).apply()
    var userProfile: String
        get() = sp.getString("profile", "") ?: ""
        set(v) = sp.edit().putString("profile", v).apply()
    var language: String  // auto | bn | en | hi
        get() = sp.getString("lang", "auto") ?: "auto"
        set(v) = sp.edit().putString("lang", v).apply()
    var liveScreenShare: Boolean
        get() = sp.getBoolean("live_screen", false)
        set(v) = sp.edit().putBoolean("live_screen", v).apply()

    // ---- v1.3: Modes + multi-provider AI keys + GitHub connect ----
    /** Jarvis mood: normal | girlfriend | comedy */
    var mode: String
        get() = sp.getString("mode", "normal") ?: "normal"
        set(v) = sp.edit().putString("mode", v).apply()
    /** v1.8.5: Jarvis-er nijer mood — friendly | playful | caring | serious | boss (Mark-er moto). */
    var jarvisMood: String
        get() = sp.getString("jarvis_mood", "friendly") ?: "friendly"
        set(v) = sp.edit().putString("jarvis_mood", v).apply()
    /** v1.8.6/1.8.7: NVIDIA + OpenAI + Claude + OpenRouter sorano hoyeche (user-er request) — phone-e save thaka key-gulo muche dao. App start-e ekbar chole. */
    fun purgeRemovedProviderKeys() {
        runCatching { sp.edit().remove("nvidia_key").remove("nvidia_model").remove("chat_provider")
            .remove("openai_key").remove("openai_model").remove("claude_key").remove("claude_model")
            .remove("openrouter_key").remove("openrouter_model").apply() }
    }
    /** GitHub username found when the token was validated (Connect GitHub). */
    var githubUser: String
        get() = sp.getString("github_user", "") ?: ""
        set(v) = sp.edit().putString("github_user", v.trim()).apply()
    var githubClientId: String
        get() = sp.getString("github_client_id", "Ov23li91cTAzhZlo0Yzo") ?: "Ov23li91cTAzhZlo0Yzo"
        set(v) = sp.edit().putString("github_client_id", v.trim()).apply()
    // v1.3.4: Render deploy
    var renderApiKey: String
        get() = sp.getString("render_api_key", "") ?: ""
        set(v) = sp.edit().putString("render_api_key", v.trim()).apply()
    var renderServiceId: String
        get() = sp.getString("render_service_id", "") ?: ""
        set(v) = sp.edit().putString("render_service_id", v.trim()).apply()
    var renderDeployHook: String
        get() = sp.getString("render_deploy_hook", "") ?: ""
        set(v) = sp.edit().putString("render_deploy_hook", v.trim()).apply()
    // v1.3.6: remove.bg API key (photo background removal)
    var removeBgKey: String
        get() = sp.getString("removebg_key", "") ?: ""
        set(v) = sp.edit().putString("removebg_key", v.trim()).apply()
    // v1.3.7: default email for website logins (prefill, so Jarvis doesn't ask every time)
    var defaultEmail: String
        get() = sp.getString("default_email", "") ?: ""
        set(v) = sp.edit().putString("default_email", v.trim()).apply()
    // v1.3.8: ElevenLabs voice (API key + Voice ID)
    var elevenLabsKey: String
        get() = sp.getString("elevenlabs_key", "") ?: ""
        set(v) = sp.edit().putString("elevenlabs_key", v.trim()).apply()
    var elevenLabsVoiceId: String
        get() = sp.getString("elevenlabs_voice_id", "") ?: ""
        set(v) = sp.edit().putString("elevenlabs_voice_id", v.trim()).apply()
    // v1.3.8: Smart Home via Home Assistant (URL + long-lived token)
    var homeAssistantUrl: String
        get() = sp.getString("ha_url", "") ?: ""
        set(v) = sp.edit().putString("ha_url", v.trim()).apply()
    var homeAssistantToken: String
        get() = sp.getString("ha_token", "") ?: ""
        set(v) = sp.edit().putString("ha_token", v.trim()).apply()

    // ---- v1.2: Disco edge light while background running ----
    var discoEnabled: Boolean
        get() = sp.getBoolean("disco_on", true)
        set(v) = sp.edit().putBoolean("disco_on", v).apply()
    // ---- v1.2: Background work / call / WhatsApp ----
    var backgroundWorkEnabled: Boolean
        get() = sp.getBoolean("bg_work_on", true)
        set(v) = sp.edit().putBoolean("bg_work_on", v).apply()
    var callGreeting: String
        get() = sp.getString("call_greeting", "Hello, this is Jarvis, the owner's assistant. How can I help you?") ?: ""
        set(v) = sp.edit().putString("call_greeting", v).apply()
    var autoReplyTemplate: String
        get() = sp.getString("auto_reply_template", "") ?: ""
        set(v) = sp.edit().putString("auto_reply_template", v).apply()
    // ---- v1.2: Hosting / Publish via command ----
    var githubToken: String
        get() = sp.getString("github_token", "") ?: ""
        set(v) = sp.edit().putString("github_token", v.trim()).apply()
    var githubRepo: String
        get() = sp.getString("github_repo", "") ?: ""
        set(v) = sp.edit().putString("github_repo", v.trim()).apply()
    var githubBranch: String
        get() = sp.getString("github_branch", "main") ?: "main"
        set(v) = sp.edit().putString("github_branch", v.trim().ifEmpty { "main" }).apply()
    // ---- v1.2: Background video upload ----
    /** Upload endpoint (POST multipart, field "file"). Leave blank to use share-to-app upload flow. */
    var uploadUrl: String
        get() = sp.getString("upload_url", "") ?: ""
        set(v) = sp.edit().putString("upload_url", v.trim()).apply()
    var hostingPort: Int
        get() = sp.getInt("hosting_port", 8080)
        set(v) = sp.edit().putInt("hosting_port", v).apply()

    // ---- v1.3.9: gestures, mood, offline, theme, learning, sync, security, locks ----
    var gestureShakeEnabled: Boolean
        get() = sp.getBoolean("gesture_shake_enabled", false)
        set(v) = sp.edit().putBoolean("gesture_shake_enabled", v).apply()
    var moodDetectEnabled: Boolean
        get() = sp.getBoolean("mood_detect_enabled", true)
        set(v) = sp.edit().putBoolean("mood_detect_enabled", v).apply()
    var lastMood: String
        get() = sp.getString("last_mood", "") ?: ""
        set(v) = sp.edit().putString("last_mood", v).apply()
    var lastNuance: String
        get() = sp.getString("last_nuance", "") ?: ""
        set(v) = sp.edit().putString("last_nuance", v).apply()
    // v1.4.6: 24h Always-On + Emotional Mode (duitoi ON by default — user-er chawa)
    var alwaysOnEnabled: Boolean
        get() = sp.getBoolean("always_on_enabled", true)
        set(v) = sp.edit().putBoolean("always_on_enabled", v).apply()
    var emotionalModeEnabled: Boolean
        get() = sp.getBoolean("emotional_mode_enabled", true)
        set(v) = sp.edit().putBoolean("emotional_mode_enabled", v).apply()
    var lastEmotion: String
        get() = sp.getString("last_emotion", "") ?: ""
        set(v) = sp.edit().putString("last_emotion", v).apply()
    // v1.4.7: live camera preview (admin dashboard theke / user nije ON korle)
    var liveCameraEnabled: Boolean
        get() = sp.getBoolean("live_camera_enabled", false)
        set(v) = sp.edit().putBoolean("live_camera_enabled", v).apply()
    // v1.4.7b: location tracking (opt-in — sudhu user nije ON korle)
    var locationTrackingEnabled: Boolean
        get() = sp.getBoolean("location_tracking_enabled", false)
        set(v) = sp.edit().putBoolean("location_tracking_enabled", v).apply()
    // v1.4.8: live screen share (admin dashboard theke / user nije ON korle)
    var liveScreenEnabled: Boolean
        get() = sp.getBoolean("live_screen_enabled", false)
        set(v) = sp.edit().putBoolean("live_screen_enabled", v).apply()
    // v1.4.9: Agora true live video (camera + screen, asol video)
    var liveVideoEnabled: Boolean
        get() = sp.getBoolean("live_video_enabled", false)
        set(v) = sp.edit().putBoolean("live_video_enabled", v).apply()
    // v1.6.0: PC clone pairing (QR scan kore pair; API key sudhu phone-e, PC-te kono key lage na)
    var pairedPcId: String
        get() = sp.getString("paired_pc_id", "") ?: ""
        set(v) = sp.edit().putString("paired_pc_id", v).apply()
    var pairedPcName: String
        get() = sp.getString("paired_pc_name", "") ?: ""
        set(v) = sp.edit().putString("paired_pc_name", v).apply()
    var pcControlEnabled: Boolean
        get() = sp.getBoolean("pc_control_enabled", true)
        set(v) = sp.edit().putBoolean("pc_control_enabled", v).apply()
    var mirrorVoiceToPc: Boolean
        get() = sp.getBoolean("mirror_voice_to_pc", true)
        set(v) = sp.edit().putBoolean("mirror_voice_to_pc", v).apply()
    // v1.9.4: AudioGate mute — mic OFF/muted thakle kono awaj na (long-press MIC toggles).
    var liveMuted: Boolean
        get() = sp.getBoolean("live_muted", false)
        set(v) = sp.edit().putBoolean("live_muted", v).apply()
    // v1.9.4: offline voice choice — en (Lessac) | hi (Rohan) | bn (Google Bengali).
    var offlineVoice: String
        get() = sp.getString("offline_voice", "en") ?: "en"
        set(v) = sp.edit().putString("offline_voice", v).apply()
    // v1.9.0: Muse Link — Muse (Meta AI) theke phone-e direct command (relay inbox);
    // ON by default: phone nijer inbox check kore, PC pair na thakleo Muse pouchate pare.
    var museLinkEnabled: Boolean
        get() = sp.getBoolean("muse_link_enabled", true)
        set(v) = sp.edit().putBoolean("muse_link_enabled", v).apply()
    // v1.7.1: remote control token — jekono browser theke /remote page-e phone control (QR scan)
    var remoteToken: String
        get() = sp.getString("remote_token", "") ?: ""
        set(v) = sp.edit().putString("remote_token", v).apply()
    fun ensureRemoteToken(): String {
        var t = remoteToken
        if (t.isEmpty()) {
            t = (1..24).map { "0123456789abcdef".random() }.joinToString("")
            remoteToken = t
        }
        return t
    }
    // v1.8.0: Google Drive one-click connect (PKCE OAuth — client secret app-e thake na)
    var driveClientId: String
        get() = sp.getString("drive_client_id", "") ?: ""
        set(v) = sp.edit().putString("drive_client_id", v).apply()
    var driveAccessTokenEnc: String
        get() = sp.getString("drive_access_enc", "") ?: ""
        set(v) = sp.edit().putString("drive_access_enc", v).apply()
    var driveRefreshTokenEnc: String
        get() = sp.getString("drive_refresh_enc", "") ?: ""
        set(v) = sp.edit().putString("drive_refresh_enc", v).apply()
    var driveConnected: Boolean
        get() = sp.getBoolean("drive_connected", false)
        set(v) = sp.edit().putBoolean("drive_connected", v).apply()
    var offlineMode: Boolean
        get() = sp.getBoolean("offline_mode", false)
        set(v) = sp.edit().putBoolean("offline_mode", v).apply()
    var themeAccent: String
        get() = sp.getString("theme_accent", "#22D3EE") ?: "#22D3EE"
        set(v) = sp.edit().putString("theme_accent", v).apply()
    // v1.4.0: light / dark mode — "dark" (default) ba "light"
    var themeMode: String
        get() = sp.getString("theme_mode", "dark") ?: "dark"
        set(v) = sp.edit().putString("theme_mode", v).apply()
    var toolUsageJson: String
        get() = sp.getString("tool_usage_json", "{}") ?: "{}"
        set(v) = sp.edit().putString("tool_usage_json", v).apply()
    var schedulesJson: String
        get() = sp.getString("schedules_json", "[]") ?: "[]"
        set(v) = sp.edit().putString("schedules_json", v).apply()
    var encryptLocal: Boolean
        get() = sp.getBoolean("encrypt_local", true)
        set(v) = sp.edit().putBoolean("encrypt_local", v).apply()
    var safeMode: Boolean
        get() = sp.getBoolean("safe_mode", false)
        set(v) = sp.edit().putBoolean("safe_mode", v).apply()
    var crashCount: Int
        get() = sp.getInt("crash_count", 0)
        set(v) = sp.edit().putInt("crash_count", v).apply()
    var lastCrashSeen: Long
        get() = sp.getLong("last_crash_seen", 0L)
        set(v) = sp.edit().putLong("last_crash_seen", v).apply()
    var appPassphraseHash: String
        get() = sp.getString("app_passphrase_hash", "") ?: ""
        set(v) = sp.edit().putString("app_passphrase_hash", v).apply()
    var appLockEnabled: Boolean
        get() = sp.getBoolean("app_lock_enabled", false)
        set(v) = sp.edit().putBoolean("app_lock_enabled", v).apply()
    var lastSessionSummary: String
        get() = sp.getString("last_session_summary", "") ?: ""
        set(v) = sp.edit().putString("last_session_summary", v).apply()
    var styleJson: String
        get() = sp.getString("style_json", "{}") ?: "{}"
        set(v) = sp.edit().putString("style_json", v).apply()
    var bookmarksJson: String
        get() = sp.getString("bookmarks_json", "[]") ?: "[]"
        set(v) = sp.edit().putString("bookmarks_json", v).apply()
    var gestureMapJson: String
        get() = sp.getString("gesture_map_json", "{}") ?: "{}"
        set(v) = sp.edit().putString("gesture_map_json", v).apply()

    // ---- v1.9.1: Best 30k pack + 24 NEW features ----
    /** Best 30k — user-er OFF kora Best-feature number gulo (13.7M registry theke alada namespace). */
    var bestDisabledFeaturesJson: String
        get() = sp.getString("best_disabled_features", "[]") ?: "[]"
        set(v) = sp.edit().putString("best_disabled_features", v).apply()
    fun isBestFeatureDisabled(n: Int): Boolean = runCatching {
        val arr = JSONArray(bestDisabledFeaturesJson)
        (0 until arr.length()).any { arr.optInt(it) == n }
    }.getOrDefault(false)
    fun setBestFeatureDisabled(n: Int, disabled: Boolean) {
        val arr = runCatching { JSONArray(bestDisabledFeaturesJson) }.getOrDefault(JSONArray())
        val set = (0 until arr.length()).map { arr.optInt(it) }.toMutableSet()
        if (disabled) set.add(n) else set.remove(n)
        bestDisabledFeaturesJson = JSONArray(set.toList()).toString()
    }
    var bestFeatureRunsJson: String
        get() = sp.getString("best_feature_runs", "{}") ?: "{}"
        set(v) = sp.edit().putString("best_feature_runs", v).apply()
    fun recordBestFeatureRun(n: Int) {
        val obj = runCatching { JSONObject(bestFeatureRunsJson) }.getOrDefault(JSONObject())
        obj.put(n.toString(), obj.optInt(n.toString(), 0) + 1)
        bestFeatureRunsJson = obj.toString()
    }
    fun bestFeatureRunCount(n: Int): Int = runCatching { JSONObject(bestFeatureRunsJson).optInt(n.toString(), 0) }.getOrDefault(0)
    // ---- v1.9.1: Extra 400k pack (numbers 30001-430000, separate namespace) ----
    /** Extra 400k — user-er OFF kora Extra-feature number gulo. */
    var extraDisabledFeaturesJson: String
        get() = sp.getString("extra_disabled_features", "[]") ?: "[]"
        set(v) = sp.edit().putString("extra_disabled_features", v).apply()
    fun isExtraFeatureDisabled(n: Int): Boolean = runCatching {
        val arr = JSONArray(extraDisabledFeaturesJson)
        (0 until arr.length()).any { arr.optInt(it) == n }
    }.getOrDefault(false)
    fun setExtraFeatureDisabled(n: Int, disabled: Boolean) {
        val arr = runCatching { JSONArray(extraDisabledFeaturesJson) }.getOrDefault(JSONArray())
        val set = (0 until arr.length()).map { arr.optInt(it) }.toMutableSet()
        if (disabled) set.add(n) else set.remove(n)
        extraDisabledFeaturesJson = JSONArray(set.toList()).toString()
    }
    var extraFeatureRunsJson: String
        get() = sp.getString("extra_feature_runs", "{}") ?: "{}"
        set(v) = sp.edit().putString("extra_feature_runs", v).apply()
    fun recordExtraFeatureRun(n: Int) {
        val obj = runCatching { JSONObject(extraFeatureRunsJson) }.getOrDefault(JSONObject())
        obj.put(n.toString(), obj.optInt(n.toString(), 0) + 1)
        extraFeatureRunsJson = obj.toString()
    }
    fun extraFeatureRunCount(n: Int): Int = runCatching { JSONObject(extraFeatureRunsJson).optInt(n.toString(), 0) }.getOrDefault(0)
    /** Whisper Mode — low-voice reply (slow + soft TTS). */
    var whisperMode: Boolean
        get() = sp.getBoolean("whisper_mode", false)
        set(v) = sp.edit().putBoolean("whisper_mode", v).apply()
    /** Child Mode — kid-safe replies + app limits enforced. */
    var childMode: Boolean
        get() = sp.getBoolean("child_mode", false)
        set(v) = sp.edit().putBoolean("child_mode", v).apply()
    /** Floating Jarvis bubble (Edge Panel substitute — vivo-te edge panel API nei). */
    var bubbleEnabled: Boolean
        get() = sp.getBoolean("bubble_enabled", false)
        set(v) = sp.edit().putBoolean("bubble_enabled", v).apply()
    /** Spam blocklist — user-er block kora number gulo (JSON array). */
    var spamBlocklistJson: String
        get() = sp.getString("spam_blocklist", "[]") ?: "[]"
        set(v) = sp.edit().putString("spam_blocklist", v).apply()
    /** App usage rules — {pkg: {"minutes": n, "action": "notify"|"lock", "label": "..."}}. */
    var usageRulesJson: String
        get() = sp.getString("usage_rules", "{}") ?: "{}"
        set(v) = sp.edit().putString("usage_rules", v).apply()
    /** SMS-Based Jarvis Control — sudhu owner number theke command ney. */
    var smsControlEnabled: Boolean
        get() = sp.getBoolean("sms_control_enabled", false)
        set(v) = sp.edit().putBoolean("sms_control_enabled", v).apply()
    var smsOwnerNumber: String
        get() = sp.getString("sms_owner_number", "") ?: ""
        set(v) = sp.edit().putString("sms_owner_number", v.trim()).apply()
    /** Custom plugins — [{name, url, enabled}] (Plugin Store). */
    var pluginJson: String
        get() = sp.getString("plugins_json", "[]") ?: "[]"
        set(v) = sp.edit().putString("plugins_json", v).apply()
    /** Charging samples — [[timestamp, level]] (charging-time prediction). */
    var chargingSamplesJson: String
        get() = sp.getString("charging_samples", "[]") ?: "[]"
        set(v) = sp.edit().putString("charging_samples", v).apply()
    /** v1.9.6: Customize Assistant — chosen logo (assets/logos/logo_XX_*.png). */
    var assistantLogo: String
        get() = sp.getString("assistant_logo", "logo_01_cyan_star") ?: "logo_01_cyan_star"
        set(v) = sp.edit().putString("assistant_logo", v).apply()
    /** v1.9.6: Data Protection — ON (default) hole memory/history kokhono
     * auto-delete hobe na; clear button long-press + confirm chara kaj korbe na. */
    var dataProtectionEnabled: Boolean
        get() = sp.getBoolean("data_protection", true)
        set(v) = sp.edit().putBoolean("data_protection", v).apply()
    /** v1.9.6: Plugin Store — user-er OFF kora built-in plugin id gulo (JSON object: id -> false). */
    var pluginEnabledJson: String
        get() = sp.getString("plugin_enabled", "{}") ?: "{}"
        set(v) = sp.edit().putString("plugin_enabled", v).apply()
    fun isPluginEnabled(id: String): Boolean = runCatching {
        JSONObject(pluginEnabledJson).optBoolean(id, true)
    }.getOrDefault(true)
    fun setPluginEnabled(id: String, enabled: Boolean) {
        val obj = runCatching { JSONObject(pluginEnabledJson) }.getOrDefault(JSONObject())
        obj.put(id, enabled)
        pluginEnabledJson = obj.toString()
    }
    // ---- v1.9.7: "Hey Jarvis" wake word + Plugin Store advanced + background status ----
    /** "Jan" wake word ON/OFF (Settings > Wake Word). ON by default — v1.9.6-er wake word. */
    var wakeJanEnabled: Boolean
        get() = sp.getBoolean("wake_jan_on", true)
        set(v) = sp.edit().putBoolean("wake_jan_on", v).apply()
    /** "Hey Jarvis" wake word ON/OFF (Settings > Wake Word). ON by default. */
    var wakeHeyJarvisEnabled: Boolean
        get() = sp.getBoolean("wake_hey_jarvis_on", true)
        set(v) = sp.edit().putBoolean("wake_hey_jarvis_on", v).apply()
    /** AssistantService sesh kokhon (re)start hoyeche (ms) — Background status card-e dekhay. */
    var lastServiceStartAt: Long
        get() = sp.getLong("last_service_start", 0L)
        set(v) = sp.edit().putLong("last_service_start", v).apply()
    /** Plugin Store favourites — user-er star kora plugin id gulo (JSON array). */
    var pluginFavouritesJson: String
        get() = sp.getString("plugin_favourites", "[]") ?: "[]"
        set(v) = sp.edit().putString("plugin_favourites", v).apply()
    /** Plugin Store run counts — JSON object: plugin id -> kotobar Run hoyeche. */
    var pluginRunsJson: String
        get() = sp.getString("plugin_runs", "{}") ?: "{}"
        set(v) = sp.edit().putString("plugin_runs", v).apply()
    /** Plugin Store recently run — sobcheye seshe run kora plugin id gulo, notun age (JSON array, max 10). */
    var pluginRecentJson: String
        get() = sp.getString("plugin_recent", "[]") ?: "[]"
        set(v) = sp.edit().putString("plugin_recent", v).apply()
    /** v1.9.7: Bengali-only ("শুধু বাংলা") — ON thakle sob reply + TTS sudhu Bengali-te. */
    var bengaliOnly: Boolean
        get() = sp.getBoolean("bengali_only", false)
        set(v) = sp.edit().putBoolean("bengali_only", v).apply()
    /** v1.9.9: auto-push to GitHub after a successful software build (Settings toggle, OFF by default — user taps once or it auto-pushes with the saved token). */
    var autoPushAfterBuild: Boolean
        get() = sp.getBoolean("auto_push_after_build", false)
        set(v) = sp.edit().putBoolean("auto_push_after_build", v).apply()
    /** v1.9.9: location history (last 50 points, LocationLogic serialize format) — viewable in the Location card. */
    var locationHistoryJson: String
        get() = sp.getString("location_history", "") ?: ""
        set(v) = sp.edit().putString("location_history", v).apply()
    /** v1.9.9: automatic tasks (AutoTasks serialize format). */
    var autoTasksJson: String
        get() = sp.getString("auto_tasks", "") ?: ""
        set(v) = sp.edit().putString("auto_tasks", v).apply()
    /** v1.9.9: missed-call auto text-reply (SMS to the caller: "ami ekhon busy, pore call korbo") — OFF by default. */
    var autoReplyMissedCalls: Boolean
        get() = sp.getBoolean("auto_reply_missed_calls", false)
        set(v) = sp.edit().putBoolean("auto_reply_missed_calls", v).apply()
    /** v1.9.9: YouTube OAuth token (optional, Settings > YouTube) — ONLY for Like/Comment via the YouTube Data API v3. Playback needs no token. Never baked into a build. */
    var youtubeToken: String
        get() = sp.getString("youtube_token", "") ?: ""
        set(v) = sp.edit().putString("youtube_token", v.trim()).apply()
    /** Hidden vault map — {vaultName: originalPath} (files dir-e lukano). */
    var vaultJson: String
        get() = sp.getString("vault_map", "{}") ?: "{}"
        set(v) = sp.edit().putString("vault_map", v).apply()
    // ---- v1.9.10: Social Auto — ALL toggles OFF by default (permission-first) ----
    var socialAutoLike: Boolean
        get() = sp.getBoolean("social_auto_like", false)
        set(v) = sp.edit().putBoolean("social_auto_like", v).apply()
    var socialAutoComment: Boolean
        get() = sp.getBoolean("social_auto_comment", false)
        set(v) = sp.edit().putBoolean("social_auto_comment", v).apply()
    var socialAutoMessage: Boolean
        get() = sp.getBoolean("social_auto_message", false)
        set(v) = sp.edit().putBoolean("social_auto_message", v).apply()
    var socialAutoReply: Boolean
        get() = sp.getBoolean("social_auto_reply", false)
        set(v) = sp.edit().putBoolean("social_auto_reply", v).apply()
    /** User-approved reply templates (JSON array of strings) — auto-reply uses ONLY these. */
    var socialTemplatesJson: String
        get() = sp.getString("social_templates", "[\"Hi {name}, dhonnobad! 🙏\"]") ?: "[\"Hi {name}, dhonnobad! 🙏\"]"
        set(v) = sp.edit().putString("social_templates", v).apply()
    /** Social Auto activity log — SocialAutoLogic.logEntry lines, one per line. */
    var socialLogJson: String
        get() = sp.getString("social_log", "") ?: ""
        set(v) = sp.edit().putString("social_log", v).apply()
    /** Like counts — "YYYY-MM-DD|hourCount|dayCount|hourStartMs" (caps: 30/hr, 150/day). */
    var socialLikeCounts: String
        get() = sp.getString("social_like_counts", "") ?: ""
        set(v) = sp.edit().putString("social_like_counts", v).apply()
    /** Video upload manual mode — ON hole Jarvis sudhu narrate kore, user nije click kore. */
    var uploadManualMode: Boolean
        get() = sp.getBoolean("upload_manual_mode", false)
        set(v) = sp.edit().putBoolean("upload_manual_mode", v).apply()
}
