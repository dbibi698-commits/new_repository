package com.jarvis.ai.ui

import android.Manifest
import android.animation.ObjectAnimator
import android.animation.PropertyValuesHolder
import android.animation.ValueAnimator
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.net.Uri
import android.graphics.Typeface
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.text.InputType
import android.text.method.LinkMovementMethod
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.inputmethod.EditorInfo
import android.widget.EditText
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import com.jarvis.ai.R
import com.jarvis.ai.core.AccessWatchdog
import com.jarvis.ai.core.AdaptiveLearning
import com.jarvis.ai.core.EmotionalMode
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.LiveSession
import com.jarvis.ai.core.Memory
import com.jarvis.ai.core.MoodDetector
import com.jarvis.ai.core.OfflineMode
import com.jarvis.ai.core.OwnerFace
import com.jarvis.ai.core.PassLock
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.core.QuickAnswer
import com.jarvis.ai.core.UiAnim
import com.jarvis.ai.core.UiTheme
import com.jarvis.ai.core.CrashLog
import com.jarvis.ai.core.SessionContext
import com.jarvis.ai.core.VoiceCommands
import com.jarvis.ai.tools.AttachLogic
import com.jarvis.ai.tools.ElevenLabsTts
import com.jarvis.ai.service.AssistantService
import com.jarvis.ai.service.JarvisAccessibilityService
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.util.Locale

class MainActivity : AppCompatActivity(), LiveSession.Listener {

    private lateinit var avatar: AvatarView
    private lateinit var status: TextView
    private lateinit var caption: TextView
    // v1.4.1: owner-er announcement banner (backend theke asa)
    private lateinit var announceBar: TextView
    private lateinit var chat: LinearLayout
    private lateinit var suggestRow: LinearLayout

    companion object {
        /** App-entry lock state for this process lifetime. */
        @Volatile var unlocked = false
    }
    private lateinit var scroll: ScrollView
    private lateinit var input: EditText
    private lateinit var banner: TextView
    private lateinit var liveBtn: TextView
    private lateinit var modeBtn: TextView
    private val gemini by lazy { GeminiChat(this) }
    private var tts: TextToSpeech? = null
    private var busy = false
    /** v1.9.9: TTS stuck recovery — sesh utterance kokhon shuru hoyeche (0 = kichu bolche na). */
    private var ttsSpeakingSince = 0L
    /** v1.9.10 THINKING-HANG fix: in-flight Gemini job (Cancel button-er jonno)
     * + user Cancel koreche kina (watchdog jeno Cancel-er por retry na kore). */
    private var currentGeminiJob: kotlinx.coroutines.Job? = null
    private var cancelledByUser = false
    private lateinit var cancelBtn: TextView
    /** v1.9.10: TTS stuck watchdog token — onStart() ttsSpeakingSince bodle
     * dileo token-e bojha jay kon utterance-er watchdog cholche. */
    private var ttsUtteranceToken = 0
    // v1.9.11 BUG D: main chat had no attach button — a picked file waits
    // here until the next submit() folds it into the Gemini call.
    private var pendingAttachImage: ByteArray? = null
    private var pendingAttachText: String? = null
    private var pendingAttachName: String? = null
    private val attachPicker = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        uri?.let { onAttachPicked(it) }
    }

    // v1.3.9: accent colour follows the theme (Settings > Personalize)
    private val cyan get() = Color.parseColor(Prefs.themeAccent)
    private val orange = Color.parseColor("#FF7A1A")
    private val muted get() = UiTheme.muted
    // v1.4.0: light/dark mode — je theme-e toiri hoyeche seta mone rakhi, bodle gele recreate()
    private var appliedTheme = Prefs.themeMode
    // v1.4.0: full anime animation — aurora background + avatar breathing pulse
    private var bgAnim: android.graphics.drawable.AnimationDrawable? = null
    private var orbPulse: ObjectAnimator? = null
    // v1.4.2: sesh face check kokhon hoyeche (5 min-er beshi background-e thakle abar check)
    private var lastFaceCheckAt: Long = 0

    private fun startOrbPulse() {
        if (!::avatar.isInitialized) return
        orbPulse?.cancel()
        orbPulse = ObjectAnimator.ofPropertyValuesHolder(avatar,
            PropertyValuesHolder.ofFloat("scaleX", 1f, 1.03f, 1f),
            PropertyValuesHolder.ofFloat("scaleY", 1f, 1.03f, 1f)).apply {
            duration = 2400; repeatCount = ValueAnimator.INFINITE; start()
        }
    }

    // v1.4.1: owner-er announcement thakle banner dekhay, na thakle lukay
    private fun refreshAnnouncement() {
        if (!::announceBar.isInitialized) return
        val a = Prefs.remoteAnnouncement.trim()
        if (a.isBlank()) { announceBar.visibility = android.view.View.GONE; return }
        announceBar.text = "📢 $a"
        announceBar.visibility = android.view.View.VISIBLE
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        CrashLog.breadcrumb("MainActivity.onCreate start")
        super.onCreate(savedInstanceState)
        CrashLog.breadcrumb("super.onCreate ok")
        try {
            setContentView(buildUi())
            CrashLog.breadcrumb("setContentView ok")
        } catch (e: Exception) {
            CrashLog.breadcrumb("setContentView FAILED: $e")
            // Fallback: minimal UI so the app at least opens and the crash log is saved.
            runCatching {
                setContentView(TextView(this).apply {
                    text = "Jarvis UI load holo na. Crash log Downloads/JarvisAI folder-e save hoyeche — ota share koro."
                    setTextColor(Color.parseColor("#E6F1FF")); textSize = 16f
                    setPadding(48, 120, 48, 48)
                })
            }
        }
        tts = TextToSpeech(this) {}
        // v1.9.9: TTS stuck recovery — utterance sesh hole flag clear, atke gele watchdog dhorbe
        tts?.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
            override fun onStart(utteranceId: String?) { ttsSpeakingSince = System.currentTimeMillis() }
            override fun onDone(utteranceId: String?) { ttsSpeakingSince = 0L }
            override fun onError(utteranceId: String?) { ttsSpeakingSince = 0L }
        })
        Permissions.requestRuntime(this)
        // v1.2.1: hotword service starts only after the first frame AND only when
        // the mic permission is already granted — starting it in onCreate could
        // crash the very first launch before the user can grant anything.
        window.decorView.postDelayed({
            if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
                AssistantService.startHotwordIfEnabled(this)
            }
        }, 800)
        loadRecent()
        handleIntent(intent)
        // v1.9.6: Data Protection — kharap data thakle snapshot theke restore + aajker snapshot
        Thread {
            runCatching { com.jarvis.ai.core.DataProtection.restoreIfNeeded() }
            runCatching { com.jarvis.ai.core.DataProtection.ensureDailySnapshot() }
        }.start()
        // v1.3.9: optional app-entry lock (passphrase / biometric) — only if the user enabled it
        checkAppLock()
        CrashLog.breadcrumb("MainActivity.onCreate done")
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); handleIntent(intent) }

    private fun handleIntent(i: Intent?) {
        if (i?.action == Intent.ACTION_ASSIST || i?.action == Intent.ACTION_VOICE_COMMAND || i?.getBooleanExtra("live", false) == true)
            AssistantService.send(this, AssistantService.ACTION_LIVE)
        // v1.9.11 BUG D: shared from another app (Share → Jarvis) — a file
        // goes through the same attach path as the chat ATTACH button.
        if (i?.action == Intent.ACTION_SEND) {
            val uri = i.getParcelableExtra(Intent.EXTRA_STREAM) as? Uri
            val sharedText = i.getStringExtra(Intent.EXTRA_TEXT)
            if (uri != null) onAttachPicked(uri)
            else if (!sharedText.isNullOrBlank() && ::input.isInitialized) input.setText(sharedText)
            return
        }
        // v1.9.6: Plugin Store "Run" — trigger text input-e bosiye dao
        i?.getStringExtra("prefill_text")?.takeIf { it.isNotBlank() }?.let { if (::input.isInitialized) input.setText(it) }
    }

    // v1.9.11 BUG D: classify a picked/shared file and hold it for the next submit().
    private fun onAttachPicked(uri: Uri) {
        val name = runCatching {
            contentResolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME, android.provider.OpenableColumns.SIZE), null, null, null)?.use { c ->
                if (c.moveToFirst()) c.getString(0) else uri.lastPathSegment ?: "file"
            } ?: (uri.lastPathSegment ?: "file")
        }.getOrDefault(uri.lastPathSegment ?: "file")
        val mime = contentResolver.getType(uri)
        when (AttachLogic.classify(mime, name)) {
            AttachLogic.Kind.IMAGE -> {
                val size = runCatching {
                    contentResolver.query(uri, arrayOf(android.provider.OpenableColumns.SIZE), null, null, null)?.use { c ->
                        if (c.moveToFirst()) c.getLong(0) else -1L
                    } ?: -1L
                }.getOrDefault(-1L)
                if (size > AttachLogic.MAX_IMAGE_BYTES) { bubble(AttachLogic.unsupportedMessage(name), false); return }
                val bytes = runCatching { contentResolver.openInputStream(uri)?.use { it.readBytes() } }.getOrNull()
                if (bytes == null || bytes.size > AttachLogic.MAX_IMAGE_BYTES) { bubble(AttachLogic.unsupportedMessage(name), false); return }
                pendingAttachImage = bytes; pendingAttachText = null; pendingAttachName = name
                bubble("📎 '$name' attach holo — ekhon likhe pathao, Gemini chhobi-ta dekhbe.", false)
            }
            AttachLogic.Kind.TEXT -> {
                // Read at most the prompt budget (+1 chunk) — a huge log must never OOM the chat.
                val sb = StringBuilder()
                runCatching {
                    contentResolver.openInputStream(uri)?.bufferedReader()?.use { r ->
                        val buf = CharArray(8192)
                        while (sb.length <= AttachLogic.MAX_TEXT_CHARS) {
                            val n = r.read(buf); if (n <= 0) break
                            sb.append(buf, 0, n)
                        }
                    }
                }
                if (sb.isEmpty()) { bubble("File-ta khulte parlam na — abar try koro.", false); return }
                pendingAttachText = AttachLogic.textAttachmentNote(name, sb.toString())
                pendingAttachImage = null; pendingAttachName = name
                bubble("📎 '$name' attach holo — ekhon likhe pathao, file-er lekha-ta Gemini porbe.", false)
            }
            AttachLogic.Kind.OTHER -> bubble(AttachLogic.unsupportedMessage(name), false)
        }
    }

    override fun onResume() {
        super.onResume()
        // v1.4.0: Settings-e Light/Dark bodle thakle UI-ta abar toiri koro
        if (appliedTheme != Prefs.themeMode) { appliedTheme = Prefs.themeMode; recreate(); return }
        // v1.4.2: Owner Face Check — kholar somoy (ar 5 min-er beshi background-e thakle abar) mukh miliye dekho
        if (Prefs.ownerFaceCheckEnabled && OwnerFace.hasOwnerPhoto(this)) {
            val now = System.currentTimeMillis()
            if (now - lastFaceCheckAt > 5 * 60 * 1000L) {
                lastFaceCheckAt = now
                Prefs.faceBlocked = false
                status.text = "🔍 Face check hocche — camera-r dike takao…"
                OwnerFace.verify(this) { (isOwner, msg) ->
                    runOnUiThread {
                        if (isOwner) { status.text = msg; if (Prefs.faceBlocked) Prefs.faceBlocked = false }
                        else { Prefs.faceBlocked = true; status.text = msg; bubble(msg, false) }
                    }
                }
            } else if (Prefs.faceBlocked) {
                status.text = "🔒 Face mileni — sudhu owner-i Jarvis use korte pare."
            }
        }
        // v1.4.0: anime background + avatar pulse chalu
        bgAnim?.start(); startOrbPulse()
        // v1.4.4: app khullei backend heartbeat — device sathe sathe dashboard-e asbe
        com.jarvis.ai.core.BackendClient.maybeHeartbeat(this)
        // v1.5.0: Supabase files — notun photo/video auto upload (monitoring ON + permission + Supabase thakle)
        com.jarvis.ai.tools.SupabaseFiles.maybeUpload(this)
        // v1.6.0: PC clone — pair thakle PC theke asa command-er poller chalu
        com.jarvis.ai.tools.PcRelay.startPoller(this)
        // v1.4.7: live camera preview chalu thakle app khullei abar shuru koro
        if (Prefs.liveCameraEnabled && Prefs.ownerMonitoringEnabled) com.jarvis.ai.core.BackendClient.startLiveCamera(this)
        // v1.4.7b: mic-always-on guard — app khullei hotword abar chalu koro
        if (Prefs.alwaysOnEnabled && Prefs.wakeEnabled) com.jarvis.ai.service.AssistantService.startHotwordIfEnabled(this)
        // v1.4.8: instant live mode — 10 sec-e live-status check
        com.jarvis.ai.core.BackendClient.startLivePoller(this)
        if (::announceBar.isInitialized) refreshAnnouncement()
        AssistantService.uiListeners.add(this)
        onState(AssistantService.state.takeIf { AssistantService.live != null } ?: LiveSession.State.STOPPED)
        refreshModeBtn()
        refreshBanner()
        refreshSuggestions()
        // v1.3.9: cross-session continuity — greet with what the user last talked about
        SessionContext.openingNote()?.let { caption.text = it }
        // v1.4.0: accessibility watchdog — update/battery kill-er por bondho hoye gele sathe sathe janano
        if (!JarvisAccessibilityService.isOn) {
            status.text = "⚠️ Accessibility OFF — tap kore ON koro"
            status.setOnClickListener { AccessWatchdog.openAccessibilitySettings(this) }
            AccessWatchdog.checkAndNotify(this)
        } else {
            AccessWatchdog.reset()
            status.setOnClickListener(null)
        }
    }

    // v1.3.9: smart suggestion chips, rebuilt from the user's habits each time
    private fun refreshSuggestions() {
        if (!::suggestRow.isInitialized) return
        suggestRow.removeAllViews()
        AdaptiveLearning.suggestions(this).forEach { q ->
            suggestRow.addView(TextView(this).apply {
                text = "✨ $q"; setTextColor(UiTheme.chipText); textSize = 12f; setPadding(dp(12), dp(7), dp(12), dp(7))
                background = UiTheme.glassChip(this@MainActivity); setOnClickListener { submit(q) }
                UiAnim.press(this)
            }, LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(8) })
        }
    }

    // v1.4.0: fingerprint/biometric lock puropuri tule deoa hoyeche — user-er
    // onurodhe (vivo-te BiometricPrompt-e app bondho hoye jachhilo). Ekhon sudhu
    // optional passphrase lock ache, OFF by default. Eta sudhu JARVIS app-ke
    // lock kore; phone-er lock screen-ke noy (kono app phone-er lock khulte pare na).
    private fun checkAppLock() {
        if (unlocked) return
        if (!Prefs.appLockEnabled) { unlocked = true; return }
        if (PassLock.isSet()) showPassphraseDialog()
        else unlocked = true
    }

    private fun showPassphraseDialog(tries: Int = 0) {
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            hint = "Passphrase"
        }
        AlertDialog.Builder(this).setTitle("Jarvis locked").setMessage("App khulte tomar passphrase dao.")
            .setView(input).setCancelable(false)
            .setPositiveButton("Unlock") { _, _ ->
                if (PassLock.verify(input.text.toString())) unlocked = true
                else if (tries + 1 >= 3) { Toast.makeText(this, "3 bar bhul — app bondho korchi.", Toast.LENGTH_LONG).show(); finish() }
                else { Toast.makeText(this, "Bhulo passphrase — abar dao.", Toast.LENGTH_SHORT).show(); showPassphraseDialog(tries + 1) }
            }
            .setNegativeButton("Close") { _, _ -> finish() }
            .show()
    }

    // v1.3: show current mode (Normal / Girlfriend / Comedy) in the header chip
    private fun refreshModeBtn() {
        if (!::modeBtn.isInitialized) return
        val label = com.jarvis.ai.core.Persona.modeLabel()
        modeBtn.text = when (Prefs.mode) {
            "girlfriend" -> "💕 $label"
            "comedy" -> "😂 $label"
            "boss" -> "👑 $label"
            else -> "🤖 $label"
        }
        modeBtn.setTextColor(if (Prefs.mode == "normal") cyan else orange)
    }

    override fun onPause() { super.onPause(); bgAnim?.stop(); orbPulse?.cancel(); AssistantService.uiListeners.remove(this) }
    override fun onDestroy() { SessionContext.saveSessionSummary(); tts?.shutdown(); super.onDestroy() }

    // ------------------------------------------------------------------ UI
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun buildUi(): View {
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; background = UiTheme.animatedBg(this@MainActivity).also { bgAnim = it }; setPadding(dp(14), dp(10), dp(14), dp(10)) }

        // header
        val header = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL }
        // v1.9.6: Customize Assistant logo — Settings-e beche neoa logo
        val logoView = android.widget.ImageView(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(40)).apply { marginEnd = dp(8) }
            val bmp = runCatching { assets.open("logos/${Prefs.assistantLogo}.png").use { android.graphics.BitmapFactory.decodeStream(it) } }.getOrNull()
            if (bmp != null) setImageBitmap(bmp)
        }
        header.addView(logoView)
        header.addView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            // v1.9.11 RENAME: render the name as-is ("JARVIS NOVA") — the old
            // toCharArray().joinToString(".") turned the space into a dot.
            addView(TextView(context).apply { text = Prefs.assistantName.uppercase(); setTextColor(cyan); textSize = 20f; typeface = Typeface.create("monospace", Typeface.BOLD); letterSpacing = 0.15f })
            status = TextView(context).apply { text = "OFFLINE"; setTextColor(muted); textSize = 11f; typeface = Typeface.MONOSPACE; letterSpacing = 0.2f }
            addView(status)
        }, LinearLayout.LayoutParams(0, -2, 1f))
        header.addView(iconBtn("HISTORY") { startActivity(Intent(this, HistoryActivity::class.java)) })
        header.addView(iconBtn("AGENTS") { startActivity(Intent(this, AgentsActivity::class.java)) })
        // v1.9.9: TASKS — Automatic Tasks screen (live status: queued / running / done / failed)
        header.addView(iconBtn("TASKS") { startActivity(Intent(this, TasksActivity::class.java)) })
        // v1.9.9: VIDEO — Jarvis-er nijer Video screen (YouTube embed + local video, kono key lage na)
        header.addView(iconBtn("VIDEO") { startActivity(Intent(this, VideoPlayerActivity::class.java)) })
        // v1.9.8: COMMANDER — Main Agent-i Commander; live command chain panel
        header.addView(iconBtn("COMMANDER") { startActivity(Intent(this, CommanderActivity::class.java)) })
        header.addView(iconBtn("FEATURES") { startActivity(Intent(this, FeaturesActivity::class.java)) })
        header.addView(iconBtn("DASHBOARD") { startActivity(Intent(this, DashboardActivity::class.java)) })
        // v1.9.7: Control Panel — Wi-Fi, Bluetooth, torch, brightness, DND + Jarvis toggles
        header.addView(iconBtn("PANEL") { startActivity(Intent(this, ControlPanelActivity::class.java)) })
        header.addView(iconBtn("SETTINGS") { startActivity(Intent(this, SettingsActivity::class.java)) })
        // v1.3: mode chip — tap to cycle Normal → Girlfriend → Comedy
        modeBtn = TextView(this).apply {
            textSize = 11f; typeface = Typeface.create("monospace", Typeface.BOLD)
            setPadding(dp(10), dp(10), dp(10), dp(10)); background = UiTheme.glassChip(this@MainActivity)
            UiAnim.press(this)
            setOnClickListener {
                Prefs.mode = com.jarvis.ai.core.Persona.nextMode()
                refreshModeBtn()
                android.widget.Toast.makeText(this@MainActivity, "Mode: ${com.jarvis.ai.core.Persona.modeLabel()}", android.widget.Toast.LENGTH_SHORT).show()
            }
        }
        header.addView(modeBtn)
        root.addView(header)

        banner = TextView(this).apply {
            setTextColor(UiTheme.warnText); textSize = 13f; setPadding(dp(12), dp(8), dp(12), dp(8))
            background = UiTheme.glassChip(this@MainActivity); visibility = View.GONE
            UiAnim.press(this)
            setOnClickListener { startActivity(Intent(this@MainActivity, SettingsActivity::class.java)) }
        }
        root.addView(banner, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(8) })

        avatar = AvatarView(this).apply { setOnClickListener { AssistantService.send(this@MainActivity, AssistantService.ACTION_TOGGLE_LIVE) } }
        // v1.3.9: gesture control — swipe UP on the avatar to start talking, swipe DOWN to stop (tap still toggles)
        run {
            var flung = false
            val gd = GestureDetector(this, object : GestureDetector.SimpleOnGestureListener() {
                override fun onFling(e1: MotionEvent?, e2: MotionEvent, vx: Float, vy: Float): Boolean {
                    val dy = e2.y - (e1?.y ?: 0f)
                    if (kotlin.math.abs(dy) > 120 && kotlin.math.abs(vy) > 200) {
                        flung = true
                        if (dy < 0) AssistantService.send(this@MainActivity, AssistantService.ACTION_LIVE)
                        else AssistantService.send(this@MainActivity, AssistantService.ACTION_STOP_LIVE)
                        return true
                    }
                    return false
                }
            })
            avatar.setOnTouchListener { _, ev -> gd.onTouchEvent(ev); val r = flung; flung = false; r }
        }
        root.addView(avatar, LinearLayout.LayoutParams(-1, dp(250)))

        // v1.9.11 JARVIS NOVA: the figure is an AI character — honest label, never a real person.
        root.addView(TextView(this).apply {
            setTextColor(UiTheme.subText); textSize = 12f; gravity = Gravity.CENTER
            text = AvatarState.HONEST_LABEL
        }, LinearLayout.LayoutParams(-1, -2))

        caption = TextView(this).apply { setTextColor(UiTheme.subText); textSize = 14f; gravity = Gravity.CENTER; text = "Tap the core or say \"Hey ${Prefs.assistantName}\""; maxLines = 3 }
        root.addView(caption, LinearLayout.LayoutParams(-1, -2))

        // v1.4.1: owner-er announcement (backend theke) — thakle dekhabe, na thakle lukano
        announceBar = TextView(this).apply {
            setTextColor(UiTheme.text); textSize = 13f; gravity = Gravity.CENTER; maxLines = 3
            background = UiTheme.glassChip(this@MainActivity); setPadding(dp(12), dp(8), dp(12), dp(8))
            visibility = android.view.View.GONE
        }
        root.addView(announceBar, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6); bottomMargin = dp(2) })
        refreshAnnouncement()

        scroll = ScrollView(this)
        chat = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(0, dp(6), 0, dp(6)) }
        scroll.addView(chat)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))

        // quick actions
        val chips = LinearLayout(this)
        listOf("আমার স্ক্রিনে কী আছে?", "YouTube-এ গান চালাও", "WhatsApp খোলো", "Google-e news search koro", "Browser kholo", "Screen lock koro", "🎬 Screen record koro", "সকাল ৭টায় অ্যালার্ম", "একটা ওয়েবসাইট বানাও", "Battery কত?")
            .forEach { q -> chips.addView(TextView(this).apply {
                text = q; setTextColor(UiTheme.warmChipText); textSize = 12f; setPadding(dp(12), dp(7), dp(12), dp(7))
                background = UiTheme.glassChip(this@MainActivity); setOnClickListener { submit(q) }
                UiAnim.press(this)
            }, LinearLayout.LayoutParams(-2, -2).apply { marginEnd = dp(8) }) }
        root.addView(HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(chips) }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })

        // v1.3.9: smart suggestions — predicted from the user's own habits (AdaptiveLearning)
        suggestRow = LinearLayout(this)
        root.addView(HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(suggestRow) }, LinearLayout.LayoutParams(-1, -2).apply { bottomMargin = dp(8) })
        refreshSuggestions()

        // input row
        val row = LinearLayout(this).apply { gravity = Gravity.CENTER_VERTICAL; background = UiTheme.glassCard(this@MainActivity); setPadding(dp(14), dp(4), dp(6), dp(4)) }
        input = EditText(this).apply {
            hint = "বাংলা / English / हिन्दी তে লিখুন…"; background = null; setTextColor(UiTheme.text); textSize = 15f; maxLines = 4
            imeOptions = EditorInfo.IME_ACTION_SEND; setSingleLine(false)
            setOnEditorActionListener { _, id, _ -> if (id == EditorInfo.IME_ACTION_SEND) { submit(text.toString()); true } else false }
        }
        row.addView(input, LinearLayout.LayoutParams(0, -2, 1f))
        row.addView(iconBtn("SCREEN") { startActivity(Intent(this, ScreenShareActivity::class.java)) })
        liveBtn = iconBtn("MIC") { AssistantService.send(this, AssistantService.ACTION_TOGGLE_LIVE) }
        // v1.9.4 AudioGate: MIC long-press = mute toggle (mic OFF thakle ar
        // kono awaj hobe na; abar long-press korle unmute).
        liveBtn.setOnLongClickListener { toggleMute(); true }
        row.addView(liveBtn)
        // v1.9.11 BUG D: ATTACH — file picker (any type); images go to
        // Gemini as image context, text files as prompt text.
        row.addView(iconBtn("ATTACH") { attachPicker.launch("*/*") })
        row.addView(iconBtn("SEND", orange) { submit(input.text.toString()) })
        // v1.9.10: visible Cancel — thinking cholakalin tap korle Gemini
        // job cancel hobe; kokhono atke thaka "…" dekhe boshe thakte hobe na.
        cancelBtn = TextView(this).apply {
            text = "✕ CANCEL"; setTextColor(Color.parseColor("#FF6B6B")); textSize = 11f; typeface = Typeface.create("monospace", Typeface.BOLD)
            setPadding(dp(10), dp(10), dp(10), dp(10)); visibility = View.GONE
            setOnClickListener { cancelThinking() }
            UiAnim.press(this)
        }
        row.addView(cancelBtn)
        root.addView(row, LinearLayout.LayoutParams(-1, -2))
        return root
    }

    private fun iconBtn(label: String, color: Int = cyan, click: () -> Unit) = TextView(this).apply {
        text = label; setTextColor(color); textSize = 11f; typeface = Typeface.create("monospace", Typeface.BOLD)
        setPadding(dp(10), dp(10), dp(10), dp(10)); setOnClickListener { click(); overridePendingTransition(android.R.anim.fade_in, android.R.anim.fade_out) }
        UiAnim.press(this)
    }

    private fun bubble(text: String, user: Boolean, save: Boolean = false): TextView {
        val tv = TextView(this).apply {
            this.text = text; setTextColor(if (user) Color.WHITE else UiTheme.aiText); textSize = 15f
            setPadding(dp(14), dp(10), dp(14), dp(10)); background = UiTheme.bubbleBg(this@MainActivity, user)
            setTextIsSelectable(true); movementMethod = LinkMovementMethod.getInstance()
        }
        chat.addView(tv, LinearLayout.LayoutParams(-2, -2).apply {
            gravity = if (user) Gravity.END else Gravity.START; topMargin = dp(6)
            if (user) marginStart = dp(48) else marginEnd = dp(32)
        })
        // v1.4.0: notun bubble halka uthe fade-in hoy (purono history load-e noy)
        if (save) UiAnim.fadeIn(tv)
        scroll.post { scroll.fullScroll(View.FOCUS_DOWN) }
        if (save) Memory.add(if (user) "user" else "assistant", text, "chat")
        return tv
    }

    private fun loadRecent() = Memory.history().takeLast(12).forEach { bubble(it.text, it.role == "user") }

    private fun refreshBanner() {
        val missing = mutableListOf<String>()
        // v1.8.7: sudhu Gemini — Gemini API key check.
        val keyMissing = Prefs.apiKey.isBlank()
        if (keyMissing) missing += "Gemini API key"
        if (!JarvisAccessibilityService.isOn) missing += "Accessibility (phone control)"
        if (!android.provider.Settings.canDrawOverlays(this)) missing += "Display over apps"
        banner.visibility = if (missing.isEmpty()) View.GONE else View.VISIBLE
        banner.text = "Setup needed: ${missing.joinToString(", ")} — tap here"
    }

    // ------------------------------------------------------------------ chat
    private fun submit(raw: String) {
        val q = raw.trim(); if (q.isEmpty() || busy) return
        // v1.4.0: owner backend block kore thakle Jarvis kaj korbe na — karon-ta janabe
        if (com.jarvis.ai.core.BackendClient.isBlocked()) {
            bubble(com.jarvis.ai.core.BackendClient.blockedMessage(), false); return
        }
        // v1.4.2: face check-e dhora poreche jini owner na — Jarvis kaj korbe na
        if (Prefs.faceBlocked) {
            bubble("🔒 Face mileni — sudhu owner-i Jarvis use korte pare. Tumi owner hole Settings > Owner Face Check theke notun photo dao.", false); return
        }
        Prefs.lastBackendAction = q.take(100)
        input.setText("")
        // v1.9.11 BUG D: a pending attachment rides with THIS message only.
        // hasAttach skips the live socket (no image support there) and the
        // local fast paths — the file must reach Gemini, not be swallowed.
        val attachImage = pendingAttachImage
        val attachText = pendingAttachText
        val attachName = pendingAttachName
        val hasAttach = attachImage != null || attachText != null
        if (hasAttach) { pendingAttachImage = null; pendingAttachText = null; pendingAttachName = null }
        val geminiText = if (attachText != null) q + attachText else q
        // v1.9.10 THINKING-HANG fix: live socket ready na thakle sendText
        // false dey — tokhon chup kore harabo na; niche text path-e uttor debo.
        val live = AssistantService.live
        if (live != null && !hasAttach && live.sendText(q)) { bubble(q, true); return }
        if (live != null) caption.text = "Live connect hoyni — text-e uttor dichhi…"
        // v1.3.5: learn from corrections — save them so Jarvis never repeats the mistake
        learnFromCorrection(q)
        // v1.3.9: real-time mood + nuance detection (Bengali + English) — Jarvis answers with matching warmth
        if (Prefs.moodDetectEnabled) {
            val mood = MoodDetector.detect(q)
            val nu = MoodDetector.nuance(q)
            Prefs.lastMood = mood.key
            Prefs.lastNuance = "urgent=${nu.urgent},question=${nu.isQuestion},grateful=${nu.grateful}"
            caption.text = "${mood.emoji} Mood: ${mood.label} — Tap the core or say \"Hey ${Prefs.assistantName}\""
        }
        // v1.4.6: Emotional Mode — user-er emotion dhoro, reply + voice tone bodle jabe
        if (Prefs.emotionalModeEnabled) Prefs.lastEmotion = EmotionalMode.detect(q)
        // v1.3.9: dynamic personality adaptation — learn the user's interaction style
        AdaptiveLearning.recordMessageStyle(q)
        // v1.3.5 Turbo: instant local answers first (no network, no waiting)
        QuickAnswer.tryAnswer(this, q)?.let { ans ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            bubble(ans, false, save = true)
            if (Prefs.speakChatReplies) speak(ans)
            return
        }
        // v1.9.9: mode switch by voice — "girlfriend mode on koro", "comedy mode", "boss mode", "normal mode"
        com.jarvis.ai.tools.ReplyModes.parseModeCommand(q)?.let { newMode ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            Prefs.mode = newMode
            refreshModeBtn()
            val msg = "Mode: ${com.jarvis.ai.tools.ReplyModes.label(newMode)} ${com.jarvis.ai.tools.ReplyModes.emoji(newMode)} — ekhon theke ei style-e kotha bolbo. ${com.jarvis.ai.tools.ReplyModes.description(newMode)}"
            bubble(msg, false, save = true)
            if (Prefs.speakChatReplies) speak(msg)
            return
        }
        // v1.9.9: YouTube — "YouTube-e Sheru video chalao" plays on Jarvis's OWN Video screen (no key needed)
        com.jarvis.ai.tools.YouTubeLogic.parseSearchCommand(q)?.let { query ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            startActivity(Intent(this, VideoPlayerActivity::class.java).putExtra("query", query))
            bubble("YouTube-e '$query' khulchi — Jarvis-er nijer Video screen-e cholbe. YouTube app-e khulte chaile Video screen-er 'YouTube app' button tap koro.", false, save = true)
            return
        }
        // v1.9.9: automatic task by voice/text — task keywords thakle-i parse kore, normal chat kokhono hijack kore na
        if (!hasAttach && listOf("protidin", "prottek din", "proti ", "task", "mone kor", "janio", "backup", "upload", "message", "sms patha", "call koro", "pore amake", "reminder", "schedule").any { q.lowercase().contains(it) }) {
            com.jarvis.ai.tools.AutoTasks.parseTaskCommand(q, System.currentTimeMillis())?.let { parsed ->
                bubble(q, true, save = true)
                val task = com.jarvis.ai.tools.AutoTasks.Task(
                    id = "task-${System.currentTimeMillis()}",
                    action = parsed.action, kind = parsed.kind, dayOfWeek = parsed.dayOfWeek,
                    hour = parsed.hour, minute = parsed.minute,
                    target = com.jarvis.ai.tools.AutoTasks.routeTarget(parsed.action),
                    needsInternet = com.jarvis.ai.tools.AutoTasks.needsInternet(parsed.action),
                    nextRunAt = parsed.nextRunAt, createdAt = System.currentTimeMillis()
                )
                Prefs.autoTasksJson = com.jarvis.ai.tools.AutoTasks.serialize(com.jarvis.ai.tools.AutoTasks.deserialize(Prefs.autoTasksJson) + task)
                com.jarvis.ai.tools.Scheduler.scheduleAutoTask(this, task)
                val queueNote = com.jarvis.ai.tools.AutoTasks.queueReason(task, com.jarvis.ai.tools.PcRelay.isPaired(), !com.jarvis.ai.core.OfflineMode.isOffline(this))
                val msg = "✅ Task set: '${task.action}' — ${com.jarvis.ai.tools.AutoTasks.scheduleText(task)}. " +
                    (queueNote ?: "Somoy hole phone nije theke complete korbe (PC off thakleo phone-side task cholbe).") +
                    " Tasks screen-e live status dekhte parbe."
                bubble(msg, false, save = true)
                if (Prefs.speakChatReplies) speak(msg)
                return
            }
        }
        // v1.3.9: instant voice-activated accessibility commands (scroll/back/home/tap) — no AI round-trip
        VoiceCommands.tryHandle(this, q)?.let { ans ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            bubble(ans, false, save = true)
            if (Prefs.speakChatReplies) speak(ans)
            return
        }
        // v1.8.8: "feature 123456 chalao" — local fast path, no AI round-trip
        com.jarvis.ai.tools.FeatureRunner.parseFeatureCommand(q)?.let { number ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            busy = true
            lifecycleScope.launch {
                val res = runCatching { com.jarvis.ai.tools.FeatureRunner(this@MainActivity).handle(org.json.JSONObject().put("action", "run").put("number", number)) }.getOrElse { "Error: ${it.message}" }
                bubble(res, false, save = true)
                if (Prefs.speakChatReplies) speak(res)
                busy = false
            }
            return
        }
        // v1.9.1: "best feature 123 chalao" — Best 30k pack (alada namespace; 6.7M path opore, oita unchanged)
        com.jarvis.ai.core.Best30kRegistry.parseBestFeatureCommand(q)?.let { number ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            busy = true
            lifecycleScope.launch {
                val res = runCatching { com.jarvis.ai.tools.Best30kRunner(this@MainActivity).handle(org.json.JSONObject().put("action", "run").put("number", number)) }.getOrElse { "Error: ${it.message}" }
                bubble(res, false, save = true)
                if (Prefs.speakChatReplies) speak(res)
                busy = false
            }
            return
        }
        // v1.9.1: "extra feature 30001 chalao" — Extra 400k pack (third namespace; 30001-430000)
        com.jarvis.ai.core.Extra400kRegistry.parseExtraFeatureCommand(q)?.let { number ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            busy = true
            lifecycleScope.launch {
                val res = runCatching { com.jarvis.ai.tools.Extra400kRunner(this@MainActivity).handle(org.json.JSONObject().put("action", "run").put("number", number)) }.getOrElse { "Error: ${it.message}" }
                bubble(res, false, save = true)
                if (Prefs.speakChatReplies) speak(res)
                busy = false
            }
            return
        }
        // v1.3.9: zero-latency local fast path — torch/lock/open app/call/volume/alarm run on the phone itself
        OfflineMode.handleOffline(this, q)?.let { ans ->
            if (hasAttach) return@let
            bubble(q, true, save = true)
            bubble(ans, false, save = true)
            if (Prefs.speakChatReplies) speak(ans)
            return
        }
        // v1.3.9: offline mode — no internet means basic features only, said clearly
        if (Prefs.offlineMode || OfflineMode.isOffline(this)) {
            bubble(q, true, save = true)
            bubble("📵 Internet nei — offline mode-e ami sudhu basic kaj korte pari (time, battery, torch, lock, app khola, call, alarm, scroll/back). Net ele abar full Jarvis pabe.", false, save = true)
            return
        }
        bubble(if (attachName != null) "📎 $attachName\n$q" else q, true, save = true)
        busy = true
        cancelledByUser = false
        val thinking = bubble("…", false)
        avatar.state = LiveSession.State.THINKING; status.text = "THINKING"
        cancelBtn.visibility = View.VISIBLE
        // v1.9.9: instant voice ack while the full reply generates — FEELS instant.
        // Honest limit (UI-teo bola ache): Gemini-r full reply-te network + model lage — millisecond-e hobe na.
        if (Prefs.speakChatReplies) speak(com.jarvis.ai.tools.FastReply.ack(Prefs.mode, System.currentTimeMillis() / 1000))
        // v1.9.10 THINKING-HANG fix: stall speaker + retry once + Cancel.
        // Cancel kora job kokhono stale reply debe na — CancellationException
        // rethrow kora hoy, runCatching-e gile fela hoy na.
        var attempt = 0
        fun runOnce() {
            val steps = mutableListOf<String>()
            var lastProgressAt = System.currentTimeMillis()
            var stallSpoken = false
            val geminiJob = lifecycleScope.launch {
                val reply = runCatching {
                    // v1.9.11 BUG D: the pending attachment rides here — text
                    // file content is inside geminiText, an image as bytes.
                    gemini.send(geminiText, image = attachImage,
                        onStep = { step -> runOnUiThread { lastProgressAt = System.currentTimeMillis(); steps += step; thinking.text = "⚙ " + steps.joinToString(" → "); if (::avatar.isInitialized) avatar.working = true } },
                        onToken = { text -> runOnUiThread { lastProgressAt = System.currentTimeMillis(); if (steps.isEmpty()) thinking.text = text } })
                }.getOrElse { e -> if (e is kotlinx.coroutines.CancellationException) throw e; com.jarvis.ai.tools.FastReply.networkFallback(e.message ?: "network error") }
                thinking.text = if (steps.isEmpty()) reply else "$reply\n\n⚙ ${steps.joinToString(" → ")}"
                Memory.add("assistant", reply, "chat")
                busy = false
                cancelBtn.visibility = View.GONE
                avatar.state = LiveSession.State.STOPPED; avatar.working = false; status.text = "READY"
                if (Prefs.speakChatReplies) speak(reply)
            }
            currentGeminiJob = geminiJob
            lifecycleScope.launch {
                while (geminiJob.isActive && !cancelledByUser) {
                    delay(5000)
                    val now = System.currentTimeMillis()
                    // 15 s kono output nei — age mukhe bolo je shunechi, abar try korchi.
                    if (!stallSpoken && now - lastProgressAt > com.jarvis.ai.tools.StallGuard.STALL_SPEAK_MS) {
                        stallSpoken = true
                        val line = com.jarvis.ai.tools.StallGuard.stallSpeakLine(Prefs.mode)
                        thinking.text = "⏳ $line"
                        speakSystem(line)
                    }
                    // v1.9.9: inactivity watchdog — 60 s kono progress na hole
                    // job cancel + ekbar retry, tarpor local fallback. "…"
                    // dekhe thaka noy — kokhono chup thakbe na.
                    if (com.jarvis.ai.tools.FastReply.isStalled(lastProgressAt, now)) {
                        geminiJob.cancel()
                        if (!cancelledByUser && com.jarvis.ai.tools.StallGuard.shouldRetryStall(attempt)) {
                            attempt++
                            thinking.text = "⏳ Abar try korchi…"
                            runOnce()
                        } else if (!cancelledByUser) {
                            val fb = com.jarvis.ai.tools.FastReply.timeoutFallback()
                            thinking.text = fb
                            Memory.add("assistant", fb, "chat")
                            busy = false
                            cancelBtn.visibility = View.GONE
                            avatar.state = LiveSession.State.STOPPED; avatar.working = false; status.text = "READY"
                            speakSystem(fb)
                        }
                    }
                }
            }
        }
        runOnce()
    }

    /** v1.9.10: user-er Cancel — job cancel + plain kotha; watchdog-er
     * retry-o thambe (cancelledByUser flag). */
    private fun cancelThinking() {
        cancelledByUser = true
        currentGeminiJob?.cancel()
        currentGeminiJob = null
        busy = false
        if (::cancelBtn.isInitialized) cancelBtn.visibility = View.GONE
        if (::status.isInitialized) { status.text = "READY"; avatar.state = LiveSession.State.STOPPED; avatar.working = false }
        bubble("✕ Cancel kora holo — abar bolo, ami shunchi.", false, save = true)
    }

    /** v1.3.5: when the user corrects Jarvis, remember it as a lasting lesson. */
    private fun learnFromCorrection(q: String) {
        val low = q.lowercase()
        val isCorrection = listOf("na, ", "na eta", "bhul", "eta na", "ota na", "wrong", "not that", "thik na", "eita na", "ami bolini").any { low.contains(it) }
        if (isCorrection) Memory.remember("User correction: $q")
    }

    // v1.9.4 AudioGate: mute toggle (long-press MIC). Prefs-e save hoy,
    // tai rotation / restart-eo mute thake.
    private fun toggleMute() {
        Prefs.liveMuted = !Prefs.liveMuted
        AssistantService.send(this, AssistantService.ACTION_MUTE, android.os.Bundle().apply { putBoolean("muted", Prefs.liveMuted) })
        liveBtn.text = if (Prefs.liveMuted) "MUTED" else if (AssistantService.live != null) "STOP" else "MIC"
        caption.text = if (Prefs.liveMuted) "🔇 Muted — Jarvis shunbe na, bolbeo na (abar long-press korle unmute)" else "🔊 Unmuted"
    }

    private fun speak(text: String) {
        // v1.9.4 AudioGate: mic OFF/muted thakle kono awaj na — reply sudhu
        // text hishebe dekhabe (chat bubble-e), bola hobe na. speakChatReplies
        // dwitiyo, swadhin switch — duitoi allow korte hobe.
        if (!com.jarvis.ai.core.AudioGate.canSpeak() || !Prefs.speakChatReplies) return
        val clean = text.replace(Regex("```[\\s\\S]*?```"), " code saved. ").replace(Regex("[*#`_>]"), "").take(1200)
        // v1.6.0: PC clone — phone-e ja bollo, setai PC-teo bajbe (voice mirror, pair thakle)
        com.jarvis.ai.tools.PcRelay.mirrorTts(this, clean)
        // v1.3.8: ElevenLabs voice first (if API key + Voice ID are set), else phone TTS
        // v1.9.1 Whisper Mode: ElevenLabs skip — phone TTS diye aste bolbe
        if (!Prefs.whisperMode && ElevenLabsTts.isConfigured()) {
            var elevenDone = false
            ElevenLabsTts.speak(this, clean) { ok ->
                if (elevenDone) {
                    // v1.9.10: fallback already spoke (25 s timeout) — late
                    // ElevenLabs player-ke thamiye dao, double audio noy.
                    ElevenLabsTts.stop()
                } else {
                    elevenDone = true
                    if (!ok) runOnUiThread { speakTts(clean) }
                }
            }
            // v1.9.10: ElevenLabs callback kokhono na ele (network hang)
            // 25 s-e phone TTS-e fallback — voice kokhono chup thakbe na.
            window.decorView.postDelayed({
                if (!elevenDone) { elevenDone = true; ElevenLabsTts.stop(); speakTts(clean) }
            }, com.jarvis.ai.tools.StallGuard.ELEVEN_TIMEOUT_MS)
            return
        }
        speakTts(clean)
    }

    /** v1.9.10: system status voice (stall / timeout) — mute-ke somman kore
     * (AudioGate), kintu speakChatReplies OFF thakleo bole: user-ke janatei
     * hobe je Jarvis atke nei. Phone TTS-i use kore (ElevenLabs network
     * lage — setai slow hote pare). */
    private fun speakSystem(text: String) {
        if (!com.jarvis.ai.core.AudioGate.canSpeak()) return
        val clean = text.replace(Regex("```[\\s\\S]*?```"), " code saved. ").replace(Regex("[*#`_>]"), "").take(1200)
        if (clean.isBlank()) return
        speakTts(clean)
    }

    /** v1.9.10: TTS stuck recovery — 20 s-e utterance sesh na hole queue clear + ekbar abar bolo.
     * Token-based: onStart() ttsSpeakingSince bodle dileo (purono bug: identity
     * check more jeto, watchdog kokhono fire korto na) token-e bojha jay ei
     * utterance-er-i watchdog cholche. */
    private fun armTtsStuckWatchdog(clean: String, retry: Boolean) {
        val id = ++ttsUtteranceToken
        ttsSpeakingSince = System.currentTimeMillis()
        window.decorView.postDelayed({
            if (ttsUtteranceToken == id && com.jarvis.ai.tools.FastReply.isTtsStuck(ttsSpeakingSince, System.currentTimeMillis(), true)) {
                tts?.stop()
                ttsSpeakingSince = 0L
                if (!retry) runOnUiThread { speakTts(clean, retry = true) }
            }
        }, com.jarvis.ai.tools.FastReply.TTS_STUCK_MS)
    }

    private fun speakTts(clean: String, retry: Boolean = false) {
        // v1.9.7: "শুধু বাংলা" ON thakle sobsomoy Bengali voice — script jai hok na keno.
        val loc = if (Prefs.bengaliOnly) Locale("bn", "IN") else when {
            clean.any { it in '\u0980'..'\u09FF' } -> Locale("bn", "IN")
            clean.any { it in '\u0900'..'\u097F' } -> Locale("hi", "IN")
            else -> Locale("en", "IN")
        }
        tts?.language = loc
        // v1.9.1 Whisper Mode: aste + dheere + kom volume-e bolbe (Emotional Mode-ke override kore)
        if (Prefs.whisperMode) {
            val (rate, pitch, vol) = com.jarvis.ai.tools.NewFeatures.WhisperMode.ttsParams()
            tts?.setSpeechRate(rate)
            tts?.setPitch(pitch)
            val params = android.os.Bundle().apply { putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, vol) }
            armTtsStuckWatchdog(clean, retry)
            // v1.9.10: speak() ERROR dile (engine more geche) sathe sathe
            // ekbar abar bolo — 20 s wait koro na; text bubble-e uttor emnitei ache.
            val r1 = tts?.speak(clean, TextToSpeech.QUEUE_FLUSH, params, "reply")
            if (r1 == TextToSpeech.ERROR && com.jarvis.ai.tools.StallGuard.ttsShouldRetry(retry)) { tts?.stop(); speakTts(clean, retry = true) }
            return
        }
        // v1.4.6: Emotional Mode — emotion onujayi voice-er speed + pitch bodle jay
        if (Prefs.emotionalModeEnabled) {
            tts?.setSpeechRate(EmotionalMode.ttsRate(Prefs.lastEmotion))
            tts?.setPitch(EmotionalMode.ttsPitch(Prefs.lastEmotion))
        } else { tts?.setSpeechRate(1.0f); tts?.setPitch(1.0f) }
        armTtsStuckWatchdog(clean, retry)
        // v1.9.10: speak() ERROR dile (engine more geche) sathe sathe ekbar abar bolo.
        val r2 = tts?.speak(clean, TextToSpeech.QUEUE_FLUSH, null, "reply")
        if (r2 == TextToSpeech.ERROR && com.jarvis.ai.tools.StallGuard.ttsShouldRetry(retry)) { tts?.stop(); speakTts(clean, retry = true) }
    }

    // ------------------------------------------------------------------ live callbacks
    override fun onState(state: LiveSession.State) {
        avatar.state = state
        if (state == LiveSession.State.STOPPED) avatar.working = false
        status.text = when (state) {
            LiveSession.State.STOPPED -> if (Prefs.wakeEnabled) (if (Prefs.alwaysOnEnabled) "🟢 24H ONLINE — SAY \"HEY ${Prefs.assistantName.uppercase()}\"" else "STANDBY — SAY \"HEY ${Prefs.assistantName.uppercase()}\"") else "READY"
            else -> state.name
        }
        status.setTextColor(if (state == LiveSession.State.STOPPED) muted else if (state == LiveSession.State.SPEAKING) orange else cyan)
        liveBtn.text = if (Prefs.liveMuted) "MUTED" else if (state == LiveSession.State.STOPPED) "MIC" else "STOP"
        liveBtn.setTextColor(if (state == LiveSession.State.STOPPED) cyan else orange)
    }
    override fun onUserText(text: String) { caption.text = "You: $text" }
    override fun onModelText(text: String) { caption.text = text }
    override fun onLevel(level: Float) { avatar.level = level }
    override fun onError(msg: String) { caption.text = msg }
}
