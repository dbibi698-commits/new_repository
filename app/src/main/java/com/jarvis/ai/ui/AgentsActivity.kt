package com.jarvis.ai.ui

import android.app.AlertDialog
import android.content.ContentValues
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.graphics.Typeface
import android.media.AudioManager
import android.media.MediaRecorder
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.telephony.SmsManager
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.NotificationManagerCompat
import androidx.lifecycle.lifecycleScope
import com.jarvis.ai.core.AgentBoard
import com.jarvis.ai.core.BackendClient
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.Memory
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.core.UiTheme
import com.jarvis.ai.service.JarvisAccessibilityService
import com.jarvis.ai.service.JarvisNotificationListener
import com.jarvis.ai.service.ScreenCapture
import com.jarvis.ai.tools.AgentFlow
import com.jarvis.ai.tools.BrowserControlLogic
import com.jarvis.ai.tools.BrowserControlRunner
import com.jarvis.ai.tools.SocialAutoLogic
import com.jarvis.ai.tools.SocialUploadLogic
import com.jarvis.ai.tools.VideoEditLogic
import com.jarvis.ai.tools.AgentRegistry
import com.jarvis.ai.tools.AgoraLive
import com.jarvis.ai.tools.ApkBuilder
import com.jarvis.ai.tools.AppFinder
import com.jarvis.ai.tools.BackupManager
import com.jarvis.ai.tools.Calculator
import com.jarvis.ai.tools.DriveConnect
import com.jarvis.ai.tools.GradleBuildRunner
import com.jarvis.ai.tools.LiveScreen
import com.jarvis.ai.tools.LiveScreenStream
import com.jarvis.ai.tools.LocationLogic
import com.jarvis.ai.tools.LocationTrack
import com.jarvis.ai.tools.PasswordGen
import com.jarvis.ai.tools.PcRelay
import com.jarvis.ai.tools.RenderDeploy
import com.jarvis.ai.tools.Scheduler
import com.jarvis.ai.tools.SoftwareBuild
import com.jarvis.ai.tools.ToolExecutor
import com.jarvis.ai.tools.UnitConverter
import com.jarvis.ai.tools.WorldClock
import com.jarvis.ai.tools.YouTubeLogic
import org.json.JSONObject
import com.jarvis.ai.tools.SoftwareBuildRunner
import com.jarvis.ai.tools.Translator
import com.jarvis.ai.tools.WallpaperChanger
import kotlinx.coroutines.launch
import okhttp3.Request
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * v1.7.0: Agents live dashboard — office-er moto sob agent ek screen-e.
 * Protteker card-e: status dot, ki korche, kotokhon dhore korche, kotota sesh,
 * last result, done/failed count. 1 sec-e auto-refresh.
 *
 * v1.9.7: + 25 agent CARDS (ONE Main Agent + 24 workers) — protteker
 * Run button asol kaj kore (Drive upload, APK build, Render deploy,
 * direct browser control, WhatsApp auto-reply/call, live screen,
 * ...). Jekono card jeta korte pare na, seta card-ei likhe dey ki lagbe.
 */
class AgentsActivity : AppCompatActivity() {

    private val main = Handler(Looper.getMainLooper())
    private val cards = mutableListOf<Card>()
    private var header: TextView? = null

    private data class Card(
        val root: LinearLayout,
        val title: TextView,
        val task: TextView,
        val meta: TextView,
        val bar: ProgressBar,
        val result: TextView
    )

    // ---- v1.9.7: agent cards ----
    private data class AgentCardViews(
        val status: TextView,
        val result: TextView,
        val runBtn: Button,
        val extras: LinearLayout,
        val urlField: EditText?
    )
    private val agentViews = mutableMapOf<String, AgentCardViews>()
    private var pendingPick: AgentFlow? = null
    private var voiceRecorder: MediaRecorder? = null
    private var voiceFile: File? = null
    private var lastLat = 0.0
    private var lastLng = 0.0

    private val pickFile = registerForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        val flow = pendingPick
        pendingPick = null
        if (flow == null) return@registerForActivityResult
        if (uri == null) { setResult(flow.name.lowercase(), "Pick koro ni — cancel holo."); return@registerForActivityResult }
        when (flow) {
            AgentFlow.VIDEO_UPLOAD -> doVideoUpload(uri)
            AgentFlow.WALLPAPER -> doWallpaper(uri)
            AgentFlow.FILE_TRANSFER -> doFileTransfer(uri)
            else -> {}
        }
    }

    private val tick = object : Runnable {
        override fun run() {
            refresh()
            refreshAgentStatuses()
            main.postDelayed(this, 1000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val root = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(14), dp(14), dp(14), dp(14)); setBackgroundColor(UiTheme.bg) }
        header = TextView(this).apply {
            text = "🤖 Agents — Live Dashboard"
            setTextColor(Color.parseColor("#22D3EE")); textSize = 20f
            typeface = Typeface.create("monospace", Typeface.BOLD)
        }
        root.addView(header)
        root.addView(TextView(this).apply {
            text = "Main agent tomar sathe kotha bole — worker-ra pichone kaj kore. Office-er moto sob ekbare dekhte pabe."
            setTextColor(Color.GRAY); textSize = 13f
        })
        val scroll = ScrollView(this)
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        for (a in AgentBoard.agents) {
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(12), dp(10), dp(12), dp(10))
                setBackgroundColor(Color.parseColor("#141C2E"))
            }
            val title = TextView(this).apply { textSize = 16f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.WHITE) }
            val task = TextView(this).apply { textSize = 14f; setTextColor(Color.parseColor("#E2E8F0")) }
            val meta = TextView(this).apply { textSize = 12f; setTextColor(Color.GRAY) }
            val bar = ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal).apply {
                max = 100; progress = 0
                layoutParams = LinearLayout.LayoutParams(-1, dp(6)).apply { topMargin = dp(6) }
            }
            val result = TextView(this).apply { textSize = 12f; setTextColor(Color.parseColor("#94A3B8")) }
            card.addView(title)
            card.addView(task)
            card.addView(bar)
            card.addView(meta)
            card.addView(result)
            list.addView(card, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
            cards.add(Card(card, title, task, meta, bar, result))
        }
        // ---- v1.9.7: 25 agent cards (Main + 24 workers) ----
        list.addView(TextView(this).apply {
            text = "🤖 Agent Cards — ${AgentRegistry.count} (Run chaple asol kaj hobe)"
            setTextColor(Color.parseColor("#FF7A1A")); textSize = 16f
            typeface = Typeface.create("monospace", Typeface.BOLD)
            setPadding(0, dp(18), 0, dp(4))
        })
        list.addView(TextView(this).apply {
            text = "Main Agent sob kaj vag kore — worker card-e Run chaple sei kaj-ta ekhuni hobe. Jeta korte parbe na, card-ei likhe debe ki lagbe."
            setTextColor(Color.GRAY); textSize = 13f
        })
        for (ac in AgentRegistry.cards) list.addView(agentCard(ac), LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(10) })
        scroll.addView(list)
        root.addView(scroll, LinearLayout.LayoutParams(-1, 0, 1f))
        root.addView(TextView(this).apply {
            text = "Tip: kono agent-ke kaj dite bolo — 'Builder, ekta APK banao' — Main agent kaj vag kore dibe."
            setTextColor(Color.GRAY); textSize = 12f; gravity = Gravity.CENTER
        })
        setContentView(root)
        refresh()
        refreshAgentStatuses()
        main.post(tick)
    }

    private fun refresh() {
        val working = AgentBoard.workingCount()
        header?.text = "🤖 Agents — Live Dashboard" + if (working > 0) " ($working working…)" else ""
        AgentBoard.agents.forEachIndexed { i, a ->
            val c = cards.getOrNull(i) ?: return@forEachIndexed
            val dot = when (a.status) {
                AgentBoard.Status.IDLE -> "⚪"
                AgentBoard.Status.WORKING -> "🟢"
                AgentBoard.Status.DONE -> "✅"
                AgentBoard.Status.FAILED -> "❌"
            }
            c.title.text = "$dot ${a.emoji} ${a.name} — ${a.status}"
            c.task.text = if (a.status == AgentBoard.Status.WORKING) "🔧 ${a.currentTask}" else a.job
            c.bar.progress = a.progress
            c.bar.visibility = if (a.status == AgentBoard.Status.WORKING) View.VISIBLE else View.GONE
            val elapsed = if (a.status == AgentBoard.Status.WORKING) " • ${a.elapsedMs() / 1000}s cholche" else ""
            c.meta.text = "Done: ${a.tasksDone} • Failed: ${a.tasksFailed}$elapsed"
            c.result.text = if (a.lastResult.isNotBlank()) "↳ ${a.lastResult}" else ""
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        main.removeCallbacks(tick)
        // Recording cholte thakle thamiye file-ta save koro (leak hobe na).
        runCatching { voiceRecorder?.stop(); voiceRecorder?.release() }
        voiceRecorder = null
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()

    // ------------------------------------------------------------------ agent cards

    private fun agentCard(ac: com.jarvis.ai.tools.AgentCard): LinearLayout {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(12), dp(10), dp(12), dp(10))
            background = UiTheme.glassCard(this@AgentsActivity)
        }
        root.addView(TextView(this).apply {
            text = "${ac.emoji} ${ac.name}"
            textSize = 16f; typeface = Typeface.DEFAULT_BOLD; setTextColor(Color.WHITE)
        })
        root.addView(TextView(this).apply {
            text = ac.job; textSize = 14f; setTextColor(Color.parseColor("#E2E8F0"))
        })
        ac.needs?.let { needs ->
            root.addView(TextView(this).apply {
                text = "Needs: $needs"; textSize = 12f; setTextColor(Color.parseColor("#FBBF24"))
            })
        }
        val status = TextView(this).apply { textSize = 12f; setTextColor(Color.GRAY) }
        root.addView(status)
        var urlField: EditText? = null
        if (ac.flow == AgentFlow.BROWSER) {
            urlField = EditText(this).apply {
                setText("https://www.google.com")
                setTextColor(UiTheme.text); textSize = 14f
                background = UiTheme.glassCard(this@AgentsActivity)
                setPadding(dp(12), dp(10), dp(12), dp(10))
            }
            root.addView(urlField, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
        }
        val btnRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val runBtn = Button(this).apply {
            text = if (ac.flow == AgentFlow.VOICE_NOTES) "▶ Record" else "▶ Run"
            setOnClickListener { runAgent(ac) }
        }
        btnRow.addView(runBtn)
        val extras = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        btnRow.addView(extras)
        root.addView(btnRow, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
        val result = TextView(this).apply { textSize = 12f; setTextColor(Color.parseColor("#94A3B8")) }
        root.addView(result)
        agentViews[ac.id] = AgentCardViews(status, result, runBtn, extras, urlField)
        // Flow-specific extra buttons (static ones — dynamic ones are added by Run).
        when (ac.flow) {
            AgentFlow.BROWSER -> {
                addExtra(ac.id, "🌐 Open") { openBrowser() }
                addExtra(ac.id, "👆 Tap") { browserTap() }
                addExtra(ac.id, "⌨️ Type") { browserType() }
                addExtra(ac.id, "⬇️ Scroll") { browserScroll() }
                addExtra(ac.id, "⬅️ Back") { browserBack() }
            }
            AgentFlow.WA_AUTO_REPLY -> {
                addExtra(ac.id, "⚙️ Setup") {
                    startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
                    toast("Notification access page khullam — 'JARVIS NOVA'-ke ON koro")
                }
                addExtra(ac.id, "✏️ Template") {
                    inputDialog("Auto-reply template", "{name} {message} {app} use kora jay", Prefs.autoReplyTemplate) { t ->
                        Prefs.autoReplyTemplate = t
                        setResult(ac.id, "Template save holo: $t")
                    }
                }
            }
            else -> {}
        }
        return root
    }

    /** Live statuses (1 sec-e refresh hoy tick theke). */
    private fun refreshAgentStatuses() {
        agentViews["live_screen"]?.status?.text = LiveScreen.statusLine()
        val notifOn = NotificationManagerCompat.getEnabledListenerPackages(this).contains(packageName)
        agentViews["wa_auto_reply"]?.status?.text =
            "Auto-reply: ${if (Prefs.autoReply) "ON ✅" else "OFF"} • Notification access: ${if (notifOn) "✅" else "❌"} • Listener: ${if (JarvisNotificationListener.connected) "connected ✅" else "not connected"}"
        agentViews["wa_call"]?.status?.text =
            "WhatsApp: ${if (AppFinder.installed(this, "com.whatsapp")) "installed ✅" else "not installed ❌"} • Accessibility: ${if (JarvisAccessibilityService.isOn) "ON ✅" else "OFF ❌"}"
        agentViews["browser"]?.status?.text =
            "Accessibility: ${if (JarvisAccessibilityService.isOn) "ON ✅" else "OFF ❌ — browser control-e lagbe"}"
        agentViews["video_upload"]?.status?.text =
            if (DriveConnect.isConnected()) "Drive: connected ✅" else "Drive: ${DriveConnect.statusText()}"
        agentViews["apk_build"]?.status?.text =
            if (Prefs.githubToken.isNotBlank() && Prefs.githubRepo.isNotBlank()) "GitHub: token + repo set ✅" else "GitHub: token/repo lagbe ❌"
        agentViews["render_deploy"]?.status?.text =
            if (Prefs.renderApiKey.isNotBlank() && Prefs.renderServiceId.isNotBlank()) "Render: key + service set ✅" else "Render: API key/service ID lagbe ❌"
        agentViews["file_transfer"]?.status?.text =
            if (PcRelay.isPaired()) "PC paired ✅" else "PC pair kora nei — QR scan koro"
        agentViews["voice_notes"]?.status?.text =
            if (voiceRecorder != null) "🎙️ Recording cholche…" else "Ready"
    }

    // ---- view helpers (thread-safe — jekono thread theke call kora jay) ----
    private fun setResult(id: String, text: String) = main.post { agentViews[id]?.result?.text = text }
    private fun appendResult(id: String, text: String) = main.post {
        val v = agentViews[id]?.result ?: return@post
        v.text = ((v.text.toString() + text).take(1200))
    }
    private fun setStatus(id: String, text: String) = main.post { agentViews[id]?.status?.text = text }
    private fun addExtra(id: String, label: String, action: () -> Unit) = main.post {
        val row = agentViews[id]?.extras ?: return@post
        row.addView(Button(this).apply { text = label; setOnClickListener { action() } })
    }
    private fun clearExtras(id: String) = main.post { agentViews[id]?.extras?.removeAllViews() }

    private fun inputDialog(title: String, hint: String, initial: String = "", onOk: (String) -> Unit) {
        val input = EditText(this).apply { setText(initial); this.hint = hint; setTextColor(UiTheme.text); textSize = 15f }
        AlertDialog.Builder(this).setTitle(title).setView(input)
            .setPositiveButton("OK") { _, _ -> onOk(input.text.toString()) }
            .setNegativeButton("Cancel", null).show()
    }

    private fun twoFieldDialog(title: String, hint1: String, hint2: String, onOk: (String, String) -> Unit) {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(16), dp(8), dp(16), dp(8)) }
        val f1 = EditText(this).apply { hint = hint1; setTextColor(UiTheme.text); textSize = 15f }
        val f2 = EditText(this).apply { hint = hint2; setTextColor(UiTheme.text); textSize = 15f }
        col.addView(f1); col.addView(f2)
        AlertDialog.Builder(this).setTitle(title).setView(col)
            .setPositiveButton("OK") { _, _ -> onOk(f1.text.toString(), f2.text.toString()) }
            .setNegativeButton("Cancel", null).show()
    }

    private fun copyUriToFile(uri: Uri, name: String): File? = runCatching {
        val bytes = contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return null
        File(cacheDir, name).apply { writeBytes(bytes) }
    }.getOrNull()

    /** Name ba number — contact name hole number khuje dey. */
    private fun resolveNumber(input: String): String? {
        val t = input.trim()
        if (t.isEmpty()) return null
        if (t.matches(Regex("[+0-9][0-9 ()-]*"))) return t.replace(" ", "")
        return runCatching {
            contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                arrayOf(ContactsContract.CommonDataKinds.Phone.NUMBER),
                "${ContactsContract.Contacts.DISPLAY_NAME} LIKE ?", arrayOf("%$t%"), null
            )?.use { c -> if (c.moveToFirst()) c.getString(0) else null }
        }.getOrNull()
    }

    private fun saveJpegToDownloads(bytes: ByteArray, name: String): String? = runCatching {
        if (Build.VERSION.SDK_INT >= 29) {
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, "image/jpeg")
                put(MediaStore.Downloads.RELATIVE_PATH, "Download/JarvisAI")
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values) ?: return null
            contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
            values.clear(); values.put(MediaStore.Downloads.IS_PENDING, 0)
            contentResolver.update(uri, values, null, null)
            "Downloads/JarvisAI/$name"
        } else {
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "JarvisAI").apply { mkdirs() }
            File(dir, name).apply { writeBytes(bytes) }.absolutePath
        }
    }.getOrNull()

    private fun findNewestDownloadedApk(): Uri? = runCatching {
        contentResolver.query(
            MediaStore.Downloads.EXTERNAL_CONTENT_URI,
            arrayOf(MediaStore.Downloads._ID, MediaStore.Downloads.DISPLAY_NAME),
            "${MediaStore.Downloads.DISPLAY_NAME} LIKE ?", arrayOf("app-debug-%"),
            "${MediaStore.Downloads.DATE_ADDED} DESC"
        )?.use { c ->
            if (c.moveToFirst()) Uri.withAppendedPath(MediaStore.Downloads.EXTERNAL_CONTENT_URI, c.getLong(0).toString()) else null
        }
    }.getOrNull()

    private fun installApk(uri: Uri) {
        runCatching {
            startActivity(Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
            })
        }.getOrElse { toast("Install khulte parlam na: ${it.message}") }
    }

    // ------------------------------------------------------------------ Run dispatch

    private fun runAgent(ac: com.jarvis.ai.tools.AgentCard) {
        when (ac.flow) {
            AgentFlow.MAIN -> {
                // v1.9.8: Main Agent IS the Commander — open the Commander panel.
                startActivity(Intent(this, CommanderActivity::class.java))
                toast("👑 Commander panel — order dao, Commander worker-der command dibe")
            }
            AgentFlow.VIDEO_UPLOAD -> {
                // v1.9.10: Drive vs Social (Instagram/Facebook/YouTube) — user picks.
                setResult(ac.id, "🎬 Video upload — kothay?\n• Drive: Google Drive-e upload + share link\n• Social: Instagram/Facebook/YouTube — browser control-e upload (manual mode-o ache; login lagbe)")
                clearExtras(ac.id)
                addExtra(ac.id, "☁️ Drive-e upload") {
                    if (!DriveConnect.isConnected()) {
                        setResult(ac.id, "❌ Drive connect kora nei — Settings > Google Drive theke connect koro, tarpor abar Run chapo.")
                        return@addExtra
                    }
                    pendingPick = AgentFlow.VIDEO_UPLOAD
                    pickFile.launch("video/*")
                    setResult(ac.id, "Video pick koro — upload hobe Drive-e…")
                }
                addExtra(ac.id, "📱 Social-e upload (IG/FB/YT)") {
                    inputDialog("Social upload — kon site?", "instagram / facebook / youtube", "") { site ->
                        val s = SocialUploadLogic.parseSite(site)
                        if (s == null) { setResult(ac.id, "❌ Site bujhlam na — instagram / facebook / youtube bolo."); return@inputDialog }
                        val info = SocialUploadLogic.siteInfo(s)
                        setResult(ac.id, "📤 ${info.label} upload cholche… (login thakte hobe; limits: ${info.sizeLimit}, ${info.lengthLimit})")
                        lifecycleScope.launch {
                            val res = runCatching { ToolExecutor(this@AgentsActivity).run("upload_video_social", JSONObject().put("site", site)) }.getOrNull()
                            setResult(ac.id, res?.data?.optString("result")?.takeIf { it.isNotBlank() } ?: res?.data?.toString() ?: "❌ Error")
                        }
                    }
                }
            }
            AgentFlow.APK_BUILD -> {
                if (Prefs.githubToken.isBlank() || Prefs.githubRepo.isBlank()) {
                    setResult(ac.id, "❌ GitHub token ba owner/repo nei — Settings > Hosting / Publish-e bosao.")
                    clearExtras(ac.id)
                    addExtra(ac.id, "⚙️ Settings kholo") { startActivity(Intent(this, SettingsActivity::class.java)) }
                    return
                }
                setResult(ac.id, "📦 Build dispatch korchi… (4 min porjonto lagte pare)")
                ApkBuilder.build(this) { msg ->
                    runOnUiThread {
                        setResult(ac.id, msg)
                        if (msg.contains("APK build hoyeche") || msg.contains("APK ready")) {
                            findNewestDownloadedApk()?.let { uri ->
                                addExtra(ac.id, "📲 Install") { installApk(uri) }
                            }
                        }
                    }
                }
            }
            AgentFlow.RENDER_DEPLOY -> {
                if (Prefs.renderApiKey.isBlank() || Prefs.renderServiceId.isBlank()) {
                    setResult(ac.id, "❌ Render API key ba service ID nei — Settings > Hosting / Publish-e bosao.")
                    clearExtras(ac.id)
                    addExtra(ac.id, "⚙️ Settings kholo") { startActivity(Intent(this, SettingsActivity::class.java)) }
                    return
                }
                setResult(ac.id, "🚀 Deploy trigger korchi…")
                RenderDeploy.deploy { msg ->
                    runOnUiThread {
                        setResult(ac.id, msg)
                        main.postDelayed({
                            RenderDeploy.status { s -> runOnUiThread { appendResult(ac.id, "\n$s") } }
                        }, 3000)
                    }
                }
            }
            AgentFlow.BROWSER -> openBrowser()
            AgentFlow.SOCIAL_AUTO -> {
                val tg = SocialAutoLogic.Toggles(Prefs.socialAutoLike, Prefs.socialAutoComment, Prefs.socialAutoMessage, Prefs.socialAutoReply)
                setResult(ac.id, SocialAutoLogic.togglesText(tg) + "\n\n" + SocialAutoLogic.limitsText() + socialLogText())
                clearExtras(ac.id)
                addExtra(ac.id, "👍 Auto-Like: ${if (Prefs.socialAutoLike) "ON" else "OFF"}") { Prefs.socialAutoLike = !Prefs.socialAutoLike; runAgent(ac) }
                addExtra(ac.id, "💬 Auto-Comment: ${if (Prefs.socialAutoComment) "ON" else "OFF"}") { Prefs.socialAutoComment = !Prefs.socialAutoComment; runAgent(ac) }
                addExtra(ac.id, "✉️ Auto-Message: ${if (Prefs.socialAutoMessage) "ON" else "OFF"}") { Prefs.socialAutoMessage = !Prefs.socialAutoMessage; runAgent(ac) }
                addExtra(ac.id, "🤖 Auto-Reply: ${if (Prefs.socialAutoReply) "ON" else "OFF"}") { Prefs.socialAutoReply = !Prefs.socialAutoReply; runAgent(ac) }
                addExtra(ac.id, "👍 Like koro") {
                    twoFieldDialog("Like — kake?", "Profile/post (e.g. rahim_99)", "Site (instagram/facebook)") { target, site ->
                        runSocialTool(ac, "social_like", JSONObject().put("target", target).put("site", site.ifBlank { "instagram" }))
                    }
                }
                addExtra(ac.id, "💬 Comment koro") {
                    twoFieldDialog("Comment — kake?", "Profile/post", "Site (instagram/facebook)") { target, site ->
                        inputDialog("Comment-er EXACT text (tumi approve korcho)", "Ja likhbe, sudhu setai post hobe", "") { text ->
                            runSocialTool(ac, "social_comment", JSONObject().put("target", target).put("site", site.ifBlank { "instagram" }).put("text", text))
                        }
                    }
                }
                addExtra(ac.id, "✉️ Message koro") {
                    twoFieldDialog("Message — kake?", "Contact/profile", "Site (instagram/facebook)") { to, site ->
                        inputDialog("Message-er EXACT text (tumi approve korcho)", "Ja likhbe, sudhu setai jabe", "") { text ->
                            runSocialTool(ac, "social_message", JSONObject().put("to", to).put("site", site.ifBlank { "instagram" }).put("text", text))
                        }
                    }
                }
            }
            AgentFlow.VIDEO_EDITOR -> {
                val installed = runCatching { packageManager.getInstalledApplications(0).map { it.packageName }.toSet() }.getOrDefault(emptySet())
                val editors = VideoEditLogic.detectEditors(installed)
                if (editors.isEmpty()) {
                    setResult(ac.id, VideoEditLogic.noEditorMessage())
                    clearExtras(ac.id)
                    addExtra(ac.id, "💻 PC-te edit koro") { setResult(ac.id, VideoEditLogic.pcRelayOffer() + "\n\nPC pair kora thakle Agents > File Transfer diye video-ta pathao.") }
                } else {
                    twoFieldDialog("Video Editor (${editors.joinToString { it.name }}) — ki edit korbo?", "e.g. 10 second trim, text lagao \"Sheru\"", "Video file (khali = newest)") { cmd, file ->
                        val args = JSONObject().put("command", cmd)
                        if (file.isNotBlank()) args.put("file", file)
                        setResult(ac.id, "🎬 ${editors.first().name}-e edit korchi…")
                        lifecycleScope.launch {
                            val res = runCatching { ToolExecutor(this@AgentsActivity).run("edit_video", args) }.getOrNull()
                            val text = res?.data?.optString("result")?.takeIf { it.isNotBlank() } ?: res?.data?.toString() ?: "❌ Error"
                            setResult(ac.id, text)
                            if (text.contains("export holo")) {
                                addExtra(ac.id, "📤 Instagram-e upload koro") {
                                    lifecycleScope.launch {
                                        val r2 = runCatching { ToolExecutor(this@AgentsActivity).run("upload_video_social", JSONObject().put("site", "instagram")) }.getOrNull()
                                        setResult(ac.id, r2?.data?.optString("result")?.takeIf { it.isNotBlank() } ?: "❌ Error")
                                    }
                                }
                            }
                        }
                    }
                }
            }
            AgentFlow.ADVANCED_BROWSER -> {
                inputDialog("Advanced Browser — ki korbo?", "open google.com / click Search / type sheru / fill Name: Rahim / login instagram / scroll down / play / upload", "") { input ->
                    val cmd = BrowserControlLogic.parseCommand(input)
                    if (cmd == null) { setResult(ac.id, "❌ Bujhlam na — open/click/type/fill/login/scroll/play/upload diye bolo.\n\n" + BrowserControlLogic.actionsText()); return@inputDialog }
                    setResult(ac.id, "🌐 ${cmd.action.name.lowercase()} cholche…")
                    lifecycleScope.launch {
                        val acc = JarvisAccessibilityService.instance
                        val startFn: (Intent) -> Boolean = { i ->
                            runCatching { i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); startActivity(i); true }.getOrDefault(false)
                        }
                        val res = runCatching {
                            BrowserControlRunner.run(this@AgentsActivity, acc, startFn, cmd.action, cmd.url, cmd.target, cmd.text)
                        }.getOrElse { "❌ ${it.message}" }
                        setResult(ac.id, res)
                    }
                }
                clearExtras(ac.id)
                addExtra(ac.id, "📋 Actions dekho") { setResult(ac.id, BrowserControlLogic.actionsText()) }
            }
            AgentFlow.WA_AUTO_REPLY -> {
                Prefs.autoReply = !Prefs.autoReply
                setResult(ac.id, if (Prefs.autoReply) "💬 Auto-reply ON — WhatsApp/Messenger message ele nijei reply debe." else "💬 Auto-reply OFF korlam.")
                refreshAgentStatuses()
            }
            AgentFlow.WA_CALL -> {
                inputDialog("WhatsApp call — kake?", "Contact name ba number (+880…)", "") { who ->
                    val number = resolveNumber(who)
                    if (number == null) { setResult(ac.id, "❌ Number pelam na — contact name ba number dao."); return@inputDialog }
                    runCatching {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/${number.trimStart('+').replace(" ", "")}")))
                    }.getOrElse { setResult(ac.id, "WhatsApp khulte parlam na: ${it.message}"); return@inputDialog }
                    setResult(ac.id, "📞 WhatsApp chat khulchi… call button-e tap korchi…")
                    main.postDelayed({
                        val acc = JarvisAccessibilityService.instance
                        if (acc == null) {
                            setResult(ac.id, "WhatsApp chat khullam — Accessibility OFF, tai call button-e tap korte parlam na. Nije call button chapo. (TUMI kotha bolbe — Jarvis WhatsApp call-e kotha bolte pare na.)")
                            return@postDelayed
                        }
                        val ok = acc.clickText("Voice call") || acc.clickText("Call")
                        setResult(ac.id, if (ok) "📞 Call button-e tap korlam — ekhon TUMI kotha bolo. (Jarvis WhatsApp call-e kotha bolte pare na.)"
                        else "WhatsApp chat khullam, kintu call button pelam na — nije call button chapo. (TUMI kotha bolbe.)")
                    }, 2500)
                }
            }
            AgentFlow.LIVE_SCREEN -> toggleLiveScreen(ac)
            AgentFlow.FILE_TRANSFER -> {
                if (!PcRelay.isPaired()) {
                    setResult(ac.id, "❌ PC pair kora nei — age QR scan kore PC pair koro, tarpor abar Run chapo.")
                    return
                }
                pendingPick = AgentFlow.FILE_TRANSFER
                pickFile.launch("*/*")
                setResult(ac.id, "File pick koro — PC-te pathabo (2 MB porjonto)…")
            }
            AgentFlow.LOCATION -> {
                setResult(ac.id, "📍 Location nichhi…")
                Thread {
                    val loc = runCatching { LocationTrack.fresh(this) }.getOrNull()
                        ?: runCatching { LocationTrack.lastKnown(this) }.getOrNull()
                    if (loc == null) {
                        setResult(ac.id, "❌ Location pelam na — Location permission + GPS ON koro.")
                        return@Thread
                    }
                    lastLat = loc.optDouble("lat"); lastLng = loc.optDouble("lng")
                    val addr = loc.optString("address").takeIf { it.isNotBlank() }?.let { "\n$it" } ?: ""
                    setResult(ac.id, "📍 Lat $lastLat, Lng $lastLng (±${loc.optInt("accuracy_m")} m)$addr")
                    addExtra(ac.id, "🗺️ Maps-e kholo") {
                        runCatching {
                            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("geo:$lastLat,$lastLng?q=$lastLat,$lastLng")))
                        }
                    }
                    // v1.9.9: history (last 50, locally) + PC-te pathao (Mark-er map-e dekhabe)
                    LocationTrack.recordAndSend(this, loc)
                    addExtra(ac.id, "📍 History dekho") {
                        val hist = LocationLogic.deserialize(Prefs.locationHistoryJson)
                        setResult(ac.id, "📍 Location history (notun age):\n" + LocationLogic.historyText(hist))
                    }
                    addExtra(ac.id, "💻 PC-te pathao") {
                        if (!PcRelay.isPaired()) { setResult(ac.id, "❌ PC pair kora nei — age PC pair koro."); return@addExtra }
                        LocationTrack.recordAndSend(this, loc)
                        setResult(ac.id, "✅ Location PC-te pathalam — Mark-er map-e dekhabe (GPS + location permission + Owner monitoring ON thakte hobe).")
                    }
                }.start()
            }
            AgentFlow.WALLPAPER -> {
                pendingPick = AgentFlow.WALLPAPER
                pickFile.launch("image/*")
                setResult(ac.id, "Chobi pick koro — home + lock screen wallpaper hobe…")
            }
            AgentFlow.MUSIC -> {
                val am = getSystemService(AudioManager::class.java)
                runCatching {
                    am?.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                    am?.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE))
                    setResult(ac.id, "🎵 Play/pause toggle korlam (jekhane gaan cholchilo).")
                }.getOrElse { setResult(ac.id, "Music toggle holo na: ${it.message}") }
            }
            AgentFlow.ALARM -> {
                twoFieldDialog("Alarm / Reminder", "Ki mone korabo? (e.g. Oshudh khao)", "Kokhon? (e.g. in 30 minutes / 18:30)") { text, time ->
                    if (text.isBlank() || time.isBlank()) { setResult(ac.id, "❌ Text + time — dutoi dao."); return@twoFieldDialog }
                    setResult(ac.id, Scheduler.scheduleReminder(this, text, time, false))
                }
            }
            AgentFlow.SMS -> {
                twoFieldDialog("SMS pathao", "Kake? (name ba number)", "Message") { to, msg ->
                    val number = resolveNumber(to)
                    if (number == null || msg.isBlank()) { setResult(ac.id, "❌ Number + message — dutoi dao."); return@twoFieldDialog }
                    runCatching {
                        SmsManager.getDefault().sendTextMessage(number, null, msg, null, null)
                        setResult(ac.id, "✉️ SMS pathalam: $number")
                    }.getOrElse { setResult(ac.id, "SMS gelo na: ${it.message} (SMS permission ache kina dekho)") }
                }
            }
            AgentFlow.APP_OPENER -> {
                inputDialog("Kon app khulbo?", "App-er name (e.g. YouTube)", "") { name ->
                    if (name.isBlank()) { setResult(ac.id, "❌ App-er name dao."); return@inputDialog }
                    val app = AppFinder.find(this, name)
                    if (app == null) { setResult(ac.id, "❌ '$name' app-ta pelam na."); return@inputDialog }
                    if (AppFinder.launch(this, app.pkg)) setResult(ac.id, "📱 ${app.label} khullam.")
                    else setResult(ac.id, "❌ ${app.label} khulte parlam na.")
                }
            }
            AgentFlow.MEMORY -> {
                inputDialog("Ki mone rakhbo?", "Fact likho (e.g. Ammu-r birthday 12 May)", "") { fact ->
                    if (fact.isBlank()) { setResult(ac.id, "❌ Fact-ta likho."); return@inputDialog }
                    Memory.remember(fact)
                    setResult(ac.id, "🧠 Mone rakhlam — ekhon ${Memory.facts().size}ta fact ache.")
                }
            }
            AgentFlow.WEATHER -> {
                setResult(ac.id, "🌤️ Weather nichhi…")
                Thread {
                    val loc = runCatching { LocationTrack.fresh(this) }.getOrNull()
                        ?: runCatching { LocationTrack.lastKnown(this) }.getOrNull()
                    if (loc == null) { setResult(ac.id, "❌ Location pelam na — Location permission + GPS ON koro."); return@Thread }
                    val lat = loc.optDouble("lat"); val lon = loc.optDouble("lng")
                    val url = "https://api.open-meteo.com/v1/forecast?latitude=$lat&longitude=$lon&current=temperature_2m,relative_humidity_2m,weather_code,wind_speed_10m"
                    val body = runCatching {
                        GeminiChat.http.newCall(Request.Builder().url(url).build()).execute().use { it.body?.string() }
                    }.getOrNull()
                    val cur = runCatching { JSONObject(body ?: "").optJSONObject("current") }.getOrNull()
                    if (cur == null) { setResult(ac.id, "❌ Weather pelam na — internet dekho."); return@Thread }
                    val desc = weatherCodeDesc(cur.optInt("weather_code", -1))
                    setResult(ac.id, "🌤️ ${cur.optDouble("temperature_2m")}°C, $desc • Humidity ${cur.optInt("relative_humidity_2m")}% • Wind ${cur.optDouble("wind_speed_10m")} km/h")
                }.start()
            }
            AgentFlow.NEWS -> {
                runCatching {
                    val i = Intent(Intent.ACTION_VIEW, Uri.parse("https://news.google.com"))
                    i.setPackage("com.android.chrome")
                    startActivity(i)
                    setResult(ac.id, "📰 Google News khullam Chrome-e.")
                }.getOrElse {
                    runCatching {
                        startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://news.google.com")))
                        setResult(ac.id, "📰 Google News khullam browser-e.")
                    }.getOrElse { setResult(ac.id, "News khulte parlam na: ${it.message}") }
                }
            }
            AgentFlow.TRANSLATOR -> {
                twoFieldDialog("Translate koro", "Text likho", "Kon bhashay? (Bengali / English / Hindi)") { text, target ->
                    if (text.isBlank()) { setResult(ac.id, "❌ Text dao."); return@twoFieldDialog }
                    setResult(ac.id, "🌍 Translate korchi…")
                    Translator.translate(text, target.ifBlank { "Bengali" }) { out -> setResult(ac.id, "🌍 $out") }
                }
            }
            AgentFlow.PHOTO_BACKUP -> {
                setResult(ac.id, "☁️ Backup nichhi…")
                BackupManager.backupNow(this) { msg -> runOnUiThread { setResult(ac.id, msg) } }
            }
            AgentFlow.SCREENSHOT -> {
                setResult(ac.id, "📸 Screenshot nichhi…")
                lifecycleScope.launch {
                    val bytes = JarvisAccessibilityService.instance?.screenshotJpeg(1024)
                        ?: ScreenCapture.latestJpeg(1024)
                    if (bytes == null) {
                        setResult(ac.id, "❌ Screenshot pelam na — Accessibility ON koro, ba screen share chalu koro.")
                        return@launch
                    }
                    val name = "screenshot-${System.currentTimeMillis()}.jpg"
                    val where = saveJpegToDownloads(bytes, name)
                    setResult(ac.id, if (where != null) "📸 Screenshot save holo: $where" else "❌ Screenshot save holo na.")
                }
            }
            AgentFlow.BATTERY -> {
                val bm = getSystemService(BatteryManager::class.java)
                val pct = bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
                val batt = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
                val status = batt?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
                val charging = status == BatteryManager.BATTERY_STATUS_CHARGING || status == BatteryManager.BATTERY_STATUS_FULL
                val temp = (batt?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0) ?: 0) / 10f
                setResult(ac.id, "🔋 Battery: $pct% — ${if (charging) "charging ✅" else "discharging"} • Temp ${temp}°C")
            }
            AgentFlow.PHONE_CALL -> {
                inputDialog("Kake call korbo?", "Contact name ba number", "") { who ->
                    val number = resolveNumber(who)
                    if (number == null) { setResult(ac.id, "❌ Number pelam na — contact name ba number dao."); return@inputDialog }
                    runCatching {
                        startActivity(Intent(Intent.ACTION_CALL, Uri.parse("tel:$number")))
                        setResult(ac.id, "☎️ Call korchi: $number — TUMI kotha bolbe.")
                    }.getOrElse { setResult(ac.id, "Call holo na: ${it.message}") }
                }
            }
            AgentFlow.VOICE_NOTES -> toggleVoiceNote(ac)
            AgentFlow.CALCULATOR -> {
                inputDialog("Hisab koro", "e.g. (2+3)*4", "") { expr ->
                    val v = Calculator.evaluate(expr)
                    setResult(ac.id, if (v != null) "🧮 $expr = ${Calculator.format(v)}" else "❌ Hisab-ta bujhlam na — + - × ÷ % ^ ( ) diye likho.")
                }
            }
            // v1.9.8: Python Run — code editor kholo (PC-te run hobe, phone-e runtime nei)
            AgentFlow.PYTHON_RUN -> {
                startActivity(Intent(this, PythonActivity::class.java))
                setResult(ac.id, "🐍 Python editor khullam — code likhe 'Run on PC' chapo. PC pair na thakle age Settings > PC Pairing theke QR scan koro.")
            }
            // v1.9.8: Photo Editor — editor kholo; one-shot sheet Gemini tool diyeo chole.
            AgentFlow.PHOTO_EDITOR -> {
                startActivity(Intent(this, PhotoEditorActivity::class.java))
                setResult(ac.id, "📸 Photo Editor khullam — photo pick kore edit koro, ba 'A4 Sheet banao' diye 6-copy sheet banao. Voice-e 'ei photo-ta 6 copy A4 kore dao' bollei ekbare hoye jabe.")
            }
            // v1.9.8: Gradle Build — repo + app name dao, default starter project build hobe (self-healing, max 3 attempt)
            AgentFlow.GRADLE_BUILD -> {
                if (Prefs.githubToken.isBlank()) {
                    setResult(ac.id, "❌ GitHub token nei — Settings > Hosting / Publish-e token bosao.")
                    clearExtras(ac.id)
                    addExtra(ac.id, "⚙️ Settings kholo") { startActivity(Intent(this, SettingsActivity::class.java)) }
                    return
                }
                twoFieldDialog("Gradle Build — repo + app name", "owner/repo (e.g. dbibi698-commits/my-app)", "App name (e.g. MyApp)") { repo, appName ->
                    if (!repo.contains("/")) { setResult(ac.id, "❌ Repo owner/repo akare dao — jemon dbibi698-commits/my-app."); return@twoFieldDialog }
                    setResult(ac.id, "🛠️ Gradle project likhchi + build dispatch korchi… (2-5 min lagte pare, fail hole nijei fix kore abar try korbe)")
                    GradleBuildRunner.buildDefaultProject(this, repo, appName.ifBlank { "MyApp" }, "") { msg ->
                        runOnUiThread {
                            setResult(ac.id, msg)
                            if (msg.contains("Gradle build success") && msg.contains("Downloads > JarvisAI >")) {
                                findNewestDownloadedApk()?.let { uri ->
                                    addExtra(ac.id, "📲 Install") { installApk(uri) }
                                }
                            }
                        }
                    }
                }
            }
            // v1.9.8: Software Builder — spec + kind dialog, PC builds + runs it.
            AgentFlow.SOFTWARE_BUILD -> {
                if (!PcRelay.isPaired()) {
                    setResult(ac.id, SoftwareBuild.offlineMessage())
                    return
                }
                twoFieldDialog("Software Builder — ki banabe?", "Spec likho (e.g. ekta dashboard banao)", "Kind: desktop / web / tool / dashboard") { spec, kind ->
                    val k = kind.trim().ifBlank { "tool" }
                    if (spec.isBlank()) { setResult(ac.id, "❌ Spec likho — ki banate chao bolo."); return@twoFieldDialog }
                    setResult(ac.id, "🏗️ Commander → Builder agent (PC): \"$spec\" banacche… localhost-e run kore result pathabe (2 min porjonto lagte pare).")
                    SoftwareBuildRunner.sendBuild(this, k, spec) { msg ->
                        runOnUiThread {
                            setResult(ac.id, msg)
                            // v1.9.9: build success-er por AUTO-PUSH offer (toggle ON thakle nije theke push command pathabe)
                            if (msg.contains("success", true) || msg.contains("✅")) {
                                if (Prefs.autoPushAfterBuild) {
                                    PcRelay.sendToPc(this, "commander_cmd", "Software build complete — GitHub-e push koro (repo: ${Prefs.githubRepo}).")
                                    setResult(ac.id, "$msg\n\n📤 Auto-push ON — PC-ke GitHub-e push korte bole dilam.")
                                } else {
                                    addExtra(ac.id, "📤 GitHub-e Push koro") {
                                        PcRelay.sendToPc(this, "commander_cmd", "Software build complete — GitHub-e push koro (repo: ${Prefs.githubRepo}).")
                                        setResult(ac.id, "📤 PC-ke GitHub-e push korte bole dilam — Mark push kore result pathabe.")
                                    }
                                }
                            }
                        }
                    }
                }
            }
            // ---- v1.9.9: 50 new cards — generic tool runner + local flows ----
            AgentFlow.TOOL -> runToolCard(ac)
            AgentFlow.STOPWATCH -> showStopwatch(ac)
            AgentFlow.UNIT_CONVERTER -> {
                inputDialog("Unit Converter", "e.g. 100 km to miles / 37 C to F") { expr ->
                    val res = UnitConverter.convert(expr)
                    setResult(ac.id, res ?: "❌ '$expr' bujhlam na — '100 km to miles' / '5 kg to lb' / '37 C to F' erokom likho. (Phone-ei instant, kono net lage na.)")
                }
            }
            AgentFlow.PASSWORD_GEN -> {
                inputDialog("Password Generator — koy character?", "16", "16") { len ->
                    val n = (len.toIntOrNull() ?: 16).coerceIn(8, 64)
                    val pw = PasswordGen.generate(n)
                    setResult(ac.id, "🔑 $pw\n(Phone-ei banano — kichu baire jay ni. Copy korte 'Copy' tap koro.)")
                    addExtra(ac.id, "📋 Copy") {
                        (getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager)
                            .setPrimaryClip(android.content.ClipData.newPlainText("password", pw))
                        toast("Password copy holo")
                    }
                }
            }
            AgentFlow.CLIPBOARD -> {
                val cm = getSystemService(android.content.Context.CLIPBOARD_SERVICE) as android.content.ClipboardManager
                val clip = cm.primaryClip?.getItemAt(0)?.text?.toString().orEmpty()
                if (clip.isBlank()) setResult(ac.id, "📋 Clipboard khali.")
                else {
                    setResult(ac.id, "📋 Clipboard:\n$clip")
                    addExtra(ac.id, "💻 PC-te pathao") {
                        if (!PcRelay.isPaired()) { setResult(ac.id, "❌ PC pair kora nei — age PC pair koro."); return@addExtra }
                        PcRelay.sendToPc(this, "clipboard", clip)
                        setResult(ac.id, "✅ Clipboard PC-te pathalam.")
                    }
                }
            }
            AgentFlow.WORLD_CLOCK -> {
                setResult(ac.id, WorldClock.timesText(System.currentTimeMillis()))
            }
            AgentFlow.YOUTUBE -> {
                inputDialog("YouTube — ki chalabe?", "Sheru video") { query ->
                    if (query.isBlank()) { setResult(ac.id, "❌ Ki chalabo likho."); return@inputDialog }
                    startActivity(Intent(this, VideoPlayerActivity::class.java).putExtra("query", query))
                    setResult(ac.id, "▶️ YouTube-e '$query' — Jarvis-er nijer Video screen-e cholche (kono key lage na).\nLike/Comment korte YouTube login lagbe (Settings > YouTube) — bina login-e kokhono fake Like/Comment hobe na.")
                    addExtra(ac.id, "👍 Like (login lagbe)") { likeYouTube(ac, query) }
                    addExtra(ac.id, "💬 Comment (login lagbe)") { commentYouTube(ac) }
                }
            }
        }
    }

    // ---- v1.9.10: social tool runner + activity log ----
    private fun runSocialTool(ac: com.jarvis.ai.tools.AgentCard, tool: String, args: JSONObject) {
        setResult(ac.id, "⚙ '$tool' cholche…")
        lifecycleScope.launch {
            val res = runCatching { ToolExecutor(this@AgentsActivity).run(tool, args) }.getOrNull()
            setResult(ac.id, res?.data?.optString("result")?.takeIf { it.isNotBlank() } ?: res?.data?.toString() ?: "❌ Error")
        }
    }

    private fun socialLogText(): String {
        val lines = Prefs.socialLogJson.lines().filter { it.isNotBlank() }.takeLast(10)
        if (lines.isEmpty()) return "\nLog: ekhono kichu kori ni."
        return "\nLog (notun 10-ta):\n" + lines.joinToString("\n") { line ->
            val p = SocialAutoLogic.parseLogEntry(line)
            if (p.size == 4) "• ${p[1]}: ${p[2]} → ${p[3]}" else "• $line"
        }
    }

    // ---- v1.9.9: generic TOOL-flow card runner ----
    private fun runToolCard(ac: com.jarvis.ai.tools.AgentCard) {
        val tool = ac.toolName ?: return
        fun run(args: JSONObject) {
            setResult(ac.id, "⚙ '$tool' cholche…")
            lifecycleScope.launch {
                val res = runCatching { ToolExecutor(this@AgentsActivity).run(tool, args) }.getOrNull()
                val text = res?.data?.optString("result")?.takeIf { it.isNotBlank() } ?: res?.data?.toString() ?: "❌ Error"
                setResult(ac.id, text)
            }
        }
        if (ac.argName == null) { run(JSONObject()); return }
        if (ac.argName2 != null) {
            twoFieldDialog(ac.name, ac.argHint ?: ac.argName, ac.argHint2 ?: ac.argName2) { v1, v2 ->
                val args = JSONObject()
                putArg(args, ac.argName, ac.argKind, v1, ac.presetArg)
                if (v2.isNotBlank()) args.put(ac.argName2, v2)
                run(args)
            }
        } else {
            inputDialog(ac.name, ac.argHint ?: ac.argName, ac.presetArg ?: "") { v ->
                val args = JSONObject()
                putArg(args, ac.argName, ac.argKind, v, ac.presetArg)
                run(args)
            }
        }
    }

    private fun putArg(args: JSONObject, name: String, kind: String, value: String, preset: String?) {
        val v = if (value.isBlank()) preset ?: "" else value
        if (v.isBlank()) return // optional arg — omit it
        when (kind) {
            "int" -> args.put(name, v.toIntOrNull() ?: 0)
            "bool" -> args.put(name, v.trim().lowercase() in listOf("on", "true", "1", "chalu", "yes", "ha"))
            else -> args.put(name, v)
        }
    }

    // ---- v1.9.9: stopwatch (phone-ei, kono net lage na) ----
    private var stopwatchStartMs = 0L
    private var stopwatchAccumMs = 0L
    private var stopwatchRunning = false
    private val stopwatchHandler = Handler(Looper.getMainLooper())

    private fun showStopwatch(ac: com.jarvis.ai.tools.AgentCard) {
        val tv = TextView(this).apply { textSize = 28f; gravity = Gravity.CENTER; setTextColor(UiTheme.text); setPadding(0, 24, 0, 24) }
        val tick = object : Runnable {
            override fun run() {
                val ms = stopwatchAccumMs + if (stopwatchRunning) System.currentTimeMillis() - stopwatchStartMs else 0L
                val s = ms / 1000
                tv.text = "%02d:%02d.%d".format(s / 60, s % 60, (ms % 1000) / 100)
                stopwatchHandler.postDelayed(this, 100)
            }
        }
        val d = AlertDialog.Builder(this).setTitle("⏱️ Stopwatch").setView(tv)
            .setPositiveButton(if (stopwatchRunning) "Stop" else "Start") { _, _ ->
                if (stopwatchRunning) { stopwatchAccumMs += System.currentTimeMillis() - stopwatchStartMs; stopwatchRunning = false }
                else { stopwatchStartMs = System.currentTimeMillis(); stopwatchRunning = true }
                stopwatchHandler.removeCallbacks(tick)
                setResult(ac.id, "⏱️ Stopwatch: ${if (stopwatchRunning) "cholche…" else "thamlo — ${tv.text}"}")
            }
            .setNeutralButton("Reset") { _, _ ->
                stopwatchRunning = false; stopwatchAccumMs = 0L; stopwatchStartMs = 0L
                stopwatchHandler.removeCallbacks(tick)
                setResult(ac.id, "⏱️ Stopwatch reset — 00:00.0")
            }
            .setNegativeButton("Close", null)
            .setOnDismissListener { stopwatchHandler.removeCallbacks(tick) }
            .show()
        tick.run()
        d
    }

    // ---- v1.9.9: YouTube Like/Comment — login chara kokhono fake hobe na ----
    private fun likeYouTube(ac: com.jarvis.ai.tools.AgentCard, input: String) {
        val vid = YouTubeLogic.extractVideoId(input)
        if (vid == null) { setResult(ac.id, "❌ Like dite video-r link ba id dao (search query diye Like hobe na)."); return }
        if (Prefs.youtubeToken.isBlank()) {
            setResult(ac.id, "YouTube login lagbe — Like dite tomar Google/YouTube OAuth login lagbe (Settings > YouTube-e login koro). Bina login-e Like fake kora hobe na.")
            addExtra(ac.id, "⚙️ Settings > YouTube kholo") { startActivity(Intent(this, SettingsActivity::class.java)) }
            return
        }
        setResult(ac.id, "👍 Like dicchi…")
        lifecycleScope.launch {
            val r = runCatching { ToolExecutor(this@AgentsActivity).run("youtube_like", JSONObject().put("video_id", vid)) }.getOrNull()
            setResult(ac.id, r?.data?.optString("result") ?: "❌ Like dite parlam na.")
        }
    }

    private fun commentYouTube(ac: com.jarvis.ai.tools.AgentCard) {
        inputDialog("YouTube Comment — video-r link/id + comment", "Video link ba id") { input ->
            val vid = YouTubeLogic.extractVideoId(input)
            if (vid == null) { setResult(ac.id, "❌ Comment dite video-r link ba id dao."); return@inputDialog }
            if (Prefs.youtubeToken.isBlank()) {
                setResult(ac.id, "YouTube login lagbe — Comment dite tomar Google/YouTube OAuth login lagbe (Settings > YouTube-e login koro). Bina login-e Comment fake kora hobe na.")
                addExtra(ac.id, "⚙️ Settings > YouTube kholo") { startActivity(Intent(this, SettingsActivity::class.java)) }
                return@inputDialog
            }
            inputDialog("Comment-ta likho", "Nice video!") { text ->
                if (text.isBlank()) { setResult(ac.id, "❌ Comment-ta likho."); return@inputDialog }
                setResult(ac.id, "💬 Comment dicchi…")
                lifecycleScope.launch {
                    val r = runCatching { ToolExecutor(this@AgentsActivity).run("youtube_comment", JSONObject().put("video_id", vid).put("text", text)) }.getOrNull()
                    setResult(ac.id, r?.data?.optString("result") ?: "❌ Comment dite parlam na.")
                }
            }
        }
    }

    // ---- picker results ----
    private fun doVideoUpload(uri: Uri) {
        val id = "video_upload"
        setResult(id, "🎬 Video upload korchi Drive-e…")
        Thread {
            val file = copyUriToFile(uri, "upload-${System.currentTimeMillis()}.mp4")
            if (file == null) { setResult(id, "❌ Video-ta porte parlam na."); return@Thread }
            val msg = DriveConnect.uploadFile(this, file)
            runCatching { file.delete() }
            setResult(id, msg)
            val link = Regex("https://drive\\.google\\.com/file/d/[^\\s]+").find(msg)?.value
            if (link != null) addExtra(id, "🔗 Link kholo") {
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link))) }
            }
        }.start()
    }

    private fun doWallpaper(uri: Uri) {
        val id = "wallpaper"
        setResult(id, "🖼️ Wallpaper bodlachi…")
        Thread {
            val dir = File(getExternalFilesDir(null), "workspace/wallpapers").apply { mkdirs() }
            val file = File(dir, "picked-${System.currentTimeMillis()}.jpg")
            val ok = runCatching {
                contentResolver.openInputStream(uri)?.use { input -> file.outputStream().use { out -> input.copyTo(out) } }
                file.exists() && file.length() > 0
            }.getOrDefault(false)
            if (!ok) { setResult(id, "❌ Chobi-ta porte parlam na."); return@Thread }
            WallpaperChanger.setWallpaper(this, "wallpapers/${file.name}", "both") { msg ->
                runOnUiThread { setResult(id, msg) }
            }
        }.start()
    }

    private fun doFileTransfer(uri: Uri) {
        val id = "file_transfer"
        setResult(id, "📁 File pathachi PC-te…")
        Thread {
            val file = copyUriToFile(uri, "transfer-${System.currentTimeMillis()}")
            if (file == null) { setResult(id, "❌ File-ta porte parlam na."); return@Thread }
            if (file.length() > 2 * 1024 * 1024) {
                setResult(id, "❌ File-ta ${file.length() / 1024 / 1024} MB — relay-e 2 MB porjonto jay, boro file ekhon pathano jabe na.")
                return@Thread
            }
            PcRelay.sendFileToPc(this, file) { ok, msg ->
                runOnUiThread { setResult(id, if (ok) "📁 $msg" else "❌ $msg") }
            }
        }.start()
    }

    // ---- voice notes ----
    private fun toggleVoiceNote(ac: com.jarvis.ai.tools.AgentCard) {
        if (voiceRecorder != null) {
            runCatching {
                voiceRecorder?.stop(); voiceRecorder?.release()
                val f = voiceFile
                setResult(ac.id, "🎙️ Voice note save holo: ${f?.name} (${(f?.length() ?: 0) / 1024} KB) — voice-notes folder-e.")
            }.getOrElse { setResult(ac.id, "Voice note thamate giye problem: ${it.message}") }
            voiceRecorder = null; voiceFile = null
            agentViews[ac.id]?.runBtn?.text = "▶ Record"
            return
        }
        val dir = File(getExternalFilesDir(null), "voice-notes").apply { mkdirs() }
        val file = File(dir, "voice-${SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ENGLISH).format(Date())}.m4a")
        runCatching {
            val mr = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(this) else @Suppress("DEPRECATION") MediaRecorder()
            mr.setAudioSource(MediaRecorder.AudioSource.MIC)
            mr.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
            mr.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
            mr.setOutputFile(file.absolutePath)
            mr.prepare(); mr.start()
            voiceRecorder = mr; voiceFile = file
            agentViews[ac.id]?.runBtn?.text = "⏹️ Stop"
            setResult(ac.id, "🎙️ Recording cholche… thamate abar chap.")
        }.getOrElse { setResult(ac.id, "Record korte parlam na: ${it.message} (mic permission ache kina dekho)") }
    }

    // ---- browser control (direct — Accessibility) ----
    private fun openBrowser() {
        val url = agentViews["browser"]?.urlField?.text?.toString()?.trim().takeIf { it?.isNotBlank() == true } ?: "https://www.google.com"
        runCatching {
            val i = Intent(Intent.ACTION_VIEW, Uri.parse(if (url.startsWith("http")) url else "https://$url"))
            i.setPackage("com.android.chrome")
            startActivity(i)
            setResult("browser", "🌐 Chrome-e khullam: $url")
        }.getOrElse {
            runCatching {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(if (url.startsWith("http")) url else "https://$url")))
                setResult("browser", "🌐 Browser-e khullam: $url")
            }.getOrElse { setResult("browser", "Browser khulte parlam na: ${it.message}") }
        }
    }

    private fun browserTap() {
        inputDialog("Kothay tap korbo?", "Button/link-er text (e.g. Sign up)", "") { text ->
            val acc = JarvisAccessibilityService.instance
            if (acc == null) { setResult("browser", "❌ Accessibility OFF — browser control-e lagbe."); return@inputDialog }
            Thread {
                val ok = acc.clickText(text)
                setResult("browser", if (ok) "👆 '$text'-e tap korlam ✅" else "❌ '$text' pelam na screen-e.")
            }.start()
        }
    }

    private fun browserType() {
        inputDialog("Ki likhbo?", "Text (e.g. email ba search)", "") { text ->
            val acc = JarvisAccessibilityService.instance
            if (acc == null) { setResult("browser", "❌ Accessibility OFF — browser control-e lagbe."); return@inputDialog }
            Thread {
                val ok = acc.typeText(text)
                if (ok) acc.pressEnter()
                setResult("browser", if (ok) "⌨️ Likhe dilam: $text" else "❌ Kono text field pelam na — age field-e tap koro.")
            }.start()
        }
    }

    private fun browserScroll() {
        val acc = JarvisAccessibilityService.instance
        if (acc == null) { setResult("browser", "❌ Accessibility OFF — browser control-e lagbe."); return }
        Thread { setResult("browser", if (acc.scroll("down")) "⬇️ Scroll korlam." else "❌ Scroll holo na.") }.start()
    }

    private fun browserBack() {
        val acc = JarvisAccessibilityService.instance
        if (acc == null) { setResult("browser", "❌ Accessibility OFF — browser control-e lagbe."); return }
        Thread { setResult("browser", if (acc.global("back")) "⬅️ Back gelam." else "❌ Back holo na.") }.start()
    }

    // ---- live screen ----
    private fun toggleLiveScreen(ac: com.jarvis.ai.tools.AgentCard) {
        if (LiveScreen.isOn()) {
            LiveScreen.stopAll()
            setResult(ac.id, "📺 Live screen OFF korlam.")
            return
        }
        if (!Prefs.ownerMonitoringEnabled) {
            setResult(ac.id, "❌ Live screen: Owner monitoring ON koro age (Settings > Owner Monitoring).")
            return
        }
        setResult(ac.id, "📺 Live screen chalu korchi… (Agora try korchi, na hole frame stream)")
        Thread {
            var started = false
            runCatching {
                BackendClient.startAgoraLive(this)
                Thread.sleep(4000)
                if (AgoraLive.live) started = true
            }
            if (!started) {
                val r = LiveScreenStream.start(this)
                if (r == "NEED_PROJECTION") {
                    runOnUiThread {
                        setResult(ac.id, "Screen permission dao — 'Start now' chap, tarpor abar Run chapo.")
                        startActivity(Intent(this, ScreenShareActivity::class.java))
                    }
                    return@Thread
                }
                if (r != "STARTED") { setResult(ac.id, r); return@Thread }
            }
            setResult(ac.id, LiveScreen.statusLine())
        }.start()
    }

    private fun weatherCodeDesc(code: Int): String = when (code) {
        0 -> "porishkar akash ☀️"
        1, 2, 3 -> "meghla ☁️"
        45, 48 -> "kuasha 🌫️"
        51, 53, 55 -> "halka brishti 🌦️"
        61, 63, 65 -> "brishti 🌧️"
        71, 73, 75 -> "tusharpat ❄️"
        95 -> "bojropat ⛈️"
        else -> "weather code $code"
    }
}
