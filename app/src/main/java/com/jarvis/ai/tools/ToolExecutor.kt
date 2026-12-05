package com.jarvis.ai.tools

import android.annotation.SuppressLint
import android.content.ContentUris
import android.content.ContentValues
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.os.StatFs
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.telecom.TelecomManager
import android.telephony.SmsManager
import android.telephony.TelephonyManager
import android.view.KeyEvent
import android.webkit.WebView
import androidx.core.content.FileProvider
import com.jarvis.ai.App
import com.jarvis.ai.core.ActivityLog
import com.jarvis.ai.core.AdaptiveLearning
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.IntegrityChain
import com.jarvis.ai.core.Memory
import com.jarvis.ai.core.OfflineMode
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.core.ResourceManager
import com.jarvis.ai.core.SelfHeal
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.MultipartBody
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import com.jarvis.ai.service.BackgroundUploadService
import com.jarvis.ai.service.DiscoLight
import com.jarvis.ai.service.LockHelper
import com.jarvis.ai.ui.BrowserActivity
import com.jarvis.ai.service.JarvisAccessibilityService
import com.jarvis.ai.service.JarvisNotificationListener
import com.jarvis.ai.ui.DashboardActivity
import com.jarvis.ai.ui.WebPreviewActivity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.coroutines.resume

class ToolResult(val data: JSONObject, val imageJpeg: ByteArray? = null)

/** Executes every tool Gemini can call. */
class ToolExecutor(private val ctx: Context) {

    private val acc get() = JarvisAccessibilityService.instance
    val workspace: File get() = File(ctx.getExternalFilesDir(null), "workspace").apply { mkdirs() }

    private fun ok(msg: String = "done") = ToolResult(JSONObject().put("ok", true).put("result", msg))
    private fun err(msg: String) = ToolResult(JSONObject().put("ok", false).put("error", msg))
    private fun needAcc() = err("Accessibility service is OFF. Ask the user to enable 'JARVIS NOVA' in Settings > Accessibility (Jarvis Settings > Permissions).")

    // v1.9.11 BUG E: the old code read tool args with getString/getInt/
    // getLong — a missing arg threw JSONException ("No value for path")
    // straight to the user. req*() reads with opt* and throws a plain
    // IllegalArgumentException instead; run() turns it into a plain message.
    private fun req(a: JSONObject, key: String): String =
        a.optString(key).takeIf { it.isNotEmpty() }
            ?: throw IllegalArgumentException("'$key' lagbe — Gemini arg-ta pathay ni, abar bolo.")
    private fun reqInt(a: JSONObject, key: String): Int =
        if (a.has(key)) a.optInt(key) else throw IllegalArgumentException("'$key' lagbe — Gemini arg-ta pathay ni, abar bolo.")
    private fun reqLong(a: JSONObject, key: String): Long =
        if (a.has(key)) a.optLong(key) else throw IllegalArgumentException("'$key' lagbe — Gemini arg-ta pathay ni, abar bolo.")

    /** Verified tap (v1.9.10): exact-match first via clickText, screen must change; one retry, never a blind double-tap. */
    private suspend fun verifiedTap(acc: JarvisAccessibilityService, labels: List<String>): Boolean {
        for (label in labels) {
            val before = acc.screenText()
            if (!acc.clickText(label)) continue
            delay(900)
            if (BrowserControlLogic.screenAdvanced(before, acc.screenText())) return true
            if (acc.clickText(label)) {
                delay(900)
                if (BrowserControlLogic.screenAdvanced(before, acc.screenText())) return true
            }
        }
        return false
    }

    private fun start(i: Intent): Boolean = runCatching {
        i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK); ctx.startActivity(i); true
    }.getOrDefault(false)

    suspend fun run(name: String, a: JSONObject): ToolResult {
        // v1.4.1: owner backend theke feature OFF thakle seta cholbe na
        if (!Prefs.isToolEnabled(name)) return err("Owner '$name' feature-ta backend theke bondho kore diyeche.")
        return try {
            ActivityLog.record(name) // v1.4.1: activity log (monitoring ON thakle backend-e jay)
            AdaptiveLearning.recordTool(name) // v1.3.9: learn usage habits for predictions
            // v1.7.0: multi-agent board — matching agent working hoy, sesh hole done/failed
            val agentId = com.jarvis.ai.core.AgentBoard.agentForTool(name)
            com.jarvis.ai.core.AgentBoard.startTask(agentId, name)
            // v1.9.10 THINKING-HANG fix (ROOT CAUSE): tools used to run on
            // Dispatchers.Main, and they do blocking network I/O (60 s each)
            // + Thread.sleep poll loops (ApkBuilder up to ~4 min) — so the
            // Main thread froze, the MainActivity watchdog could never run,
            // and "…" stayed on screen forever. Tools now run on IO; only
            // run_javascript stays on Main (it creates a WebView, which
            // Android requires on the UI thread). Each tool also gets a
            // hard timeout — a hung tool ends in a plain message, never
            // in silence. (WithTimeoutOrNull returns null on timeout; the
            // blocked IO thread dies quietly on its own socket timeout.)
            val dispatcher = if (name == "run_javascript") Dispatchers.Main else Dispatchers.IO
            val res = withTimeoutOrNull(StallGuard.toolTimeoutMs(name)) {
                withContext(dispatcher) { exec(name, a) }
            } ?: err(StallGuard.toolTimeoutMessage(name))
            val ok = res.data.optBoolean("ok", false)
            val msg = res.data.optString("result", res.data.optString("error", ""))
            com.jarvis.ai.core.AgentBoard.finishTask(agentId, ok, msg)
            res
        } catch (e: IllegalArgumentException) {
            // v1.9.11 BUG E: a missing tool arg is a plain message, never a raw JSONException.
            err(e.message ?: "Argument missing.")
        } catch (e: SecurityException) {
            err("Permission missing: ${e.message}. Ask user to grant it in Jarvis Settings > Permissions.")
        } catch (e: Exception) {
            err("${e.javaClass.simpleName}: ${e.message}")
        }
    }

    @SuppressLint("MissingPermission")
    private suspend fun exec(name: String, a: JSONObject): ToolResult {
        when (name) {
            // ---------------- apps & screen ----------------
            "open_app" -> {
                val app = AppFinder.find(ctx, a.optString("name")) ?: return err("App '${a.optString("name")}' not found. Use list_apps.")
                return if (AppFinder.launch(ctx, app.pkg)) { delay(1200); ok("Opened ${app.label} (${app.pkg})") } else err("Cannot launch ${app.label}")
            }
            // v1.9.11 JARVIS NOVA: ClosePaw agent engine — multi-step task.
            // Mode: "visible" (default) taps on screen; "background" runs
            // invisibly and does NOT need Accessibility — the acc gate is
            // bypassed for background mode. Progress lines have no live
            // channel through run() yet, so the engine's per-step
            // narration is dropped here; the final summary is returned.
            "agent_task" -> {
                val taskText = req(a, "task")
                val mode = com.jarvis.ai.tools.closepaw.AgentMode.parseMode(a.optString("mode"), taskText)
                if (mode == com.jarvis.ai.tools.closepaw.AgentMode.BACKGROUND) {
                    val bg = com.jarvis.ai.tools.closepaw.BackgroundRunner(ctx, this).runBackground(taskText) { }
                    return if (bg.success) ok(bg.summary) else err(bg.summary)
                }
                val s = acc ?: return needAcc()
                val engine = com.jarvis.ai.tools.closepaw.ClosePawEngine(ctx, s, this)
                val r = engine.runTask(taskText, mode) { }
                return if (r.success) ok(r.summary) else err(r.summary)
            }
            // v1.9.11 JARVIS NOVA: autonomous project builder (Commander).
            // User describes a project → agents plan, write code, build,
            // test, deliver — all in BACKGROUND mode, nothing in Settings.
            "build_project" -> {
                val runner = com.jarvis.ai.tools.closepaw.BuilderRunner(ctx, this)
                val r = runner.buildProject(req(a, "brief"), a.optString("kind")) { }
                return if (r.success) ok(r.summary) else err(r.summary)
            }
            // v1.4.6: talk to ANY app — kholo, message type koro, Send tap koro
            "talk_to_app" -> {
                val appName = a.optString("app"); val msg = a.optString("message")
                if (appName.isBlank() || msg.isBlank()) return err("talk_to_app korte app-er naam + message lagbe.")
                val s = acc ?: return needAcc()
                val target = AppFinder.find(ctx, appName) ?: return err("App pelam na: $appName — list_apps diye naam dekho.")
                if (!AppFinder.launch(ctx, target.pkg)) return err("${target.label} khulte parlam na.")
                delay(2500)
                if (!s.typeText(msg)) return ok("⚠️ ${target.label} khullam, kintu type korar jayga pelam na — app-er vitore message/search box-e tap kore tarpor abar bolo.")
                delay(800)
                val sent = s.clickText("Send") || s.clickText("➤") || s.clickText("Search") || s.clickText("পাঠান") || s.clickText("খুঁজুন")
                return ok(if (sent) "✓ ${target.label}-e message pathiye dilam: \"$msg\"" else "✓ ${target.label}-e message-ta type kore dilam — Send button khuje pelam na, tumi Send tap koro: \"$msg\"")
            }
            "set_emotional_mode" -> {
                Prefs.emotionalModeEnabled = a.optBoolean("enabled", true)
                return ok(if (Prefs.emotionalModeEnabled) "💛 Emotional Mode ON — ekhon theke ami tomar moner obostha bujhe sevabe kotha bolbo (mon kharap hole santona, khushi hole anondo share). Voice-er tone-o bodle jabe." else "Emotional Mode OFF — ekhon theke ami normal tone-e kotha bolbo.")
            }
            "set_always_on" -> {
                Prefs.alwaysOnEnabled = a.optBoolean("enabled", true)
                if (Prefs.alwaysOnEnabled) com.jarvis.ai.service.AssistantService.startHotwordIfEnabled(ctx)
                return ok(if (Prefs.alwaysOnEnabled) "🟢 24h Always-On ON — mic kokhono off hobe na, 'Hey Jarvis' 24 ghonta cholbe (reboot / update / system kill-er poro nijei abar chalu hobe)." else "24h Always-On OFF — ekhon theke mic sudhu app khola thakle cholbe.")
            }
            "list_apps" -> {
                val f = a.optString("filter").lowercase()
                val list = AppFinder.all(ctx).filter { f.isEmpty() || it.label.lowercase().contains(f) || it.pkg.contains(f) }
                return ToolResult(JSONObject().put("count", list.size).put("apps", JSONArray(list.map { "${it.label} = ${it.pkg}" })))
            }
            // v1.4.0: install apps by touching the screen like a human
            "install_app" -> {
                return suspendCancellableCoroutine { cont ->
                    AppInstaller.install(ctx, a.optString("app")) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: WhatsApp Web link, object recognition, mood recommendations, phone finder
            "whatsapp_web" -> {
                start(Intent(ctx, BrowserActivity::class.java).putExtra("url", "https://web.whatsapp.com"))
                return ok("📱 WhatsApp Web khullam — WhatsApp-e Settings > Linked devices > Link a device diye QR scan koro (ekbar). Tarpor Jarvis browser diye WhatsApp porte ar pathate parbe. Official WhatsApp API third-party app-er jonno nei — tai eta-i asol rasta.")
            }
            "identify_object" -> {
                val s = acc ?: return needAcc()
                return ok(ObjectVision.identify(ctx, s))
            }
            "recommend" -> {
                return suspendCancellableCoroutine { cont ->
                    MoodRecommend.recommend(ctx, a.optString("mood")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "find_phone" -> {
                PhoneFinder.ring(ctx, a.optInt("seconds", 30)) {}
                return ok("📱 Phone bajche (jore alarm + vibration + torch)! \"stop\" bolle thambe.")
            }
            "stop_ringing" -> return ok(PhoneFinder.stop(ctx))
            "read_screen" -> {
                val s = acc ?: return needAcc()
                val img = if (a.optBoolean("with_image", true)) s.screenshotJpeg() else null
                return ToolResult(JSONObject().put("screen", s.screenText()), img)
            }
            "tap_text" -> {
                val s = acc ?: return needAcc()
                val r = s.clickText(req(a, "text"), a.optBoolean("long_press")); delay(700)
                return if (r) ok("Tapped '${req(a, "text")}'") else err("Element '${req(a, "text")}' not found. Use read_screen.")
            }
            "tap" -> {
                val s = acc ?: return needAcc()
                s.tap(reqInt(a, "x").toFloat(), reqInt(a, "y").toFloat(), if (a.optBoolean("long_press")) 700L else 60L); delay(700)
                return ok()
            }
            "swipe" -> {
                val s = acc ?: return needAcc()
                s.swipe(reqInt(a, "x1").toFloat(), reqInt(a, "y1").toFloat(), reqInt(a, "x2").toFloat(), reqInt(a, "y2").toFloat(), a.optLong("duration_ms", 350)); delay(600)
                return ok()
            }
            "scroll" -> {
                val s = acc ?: return needAcc()
                repeat(a.optInt("times", 1).coerceIn(1, 20)) { s.scroll(a.optString("direction", "down")); delay(700) }
                return ok("Scrolled ${a.optString("direction")}")
            }
            "type_text" -> {
                val s = acc ?: return needAcc()
                if (!s.typeText(req(a, "text"), a.optBoolean("append"))) return err("No input field found. Tap the field first.")
                if (a.optBoolean("press_enter")) { delay(200); s.pressEnter() }
                delay(300); return ok("Typed")
            }
            "press_key" -> {
                val s = acc ?: return needAcc()
                val k = req(a, "key")
                val r = if (k == "send") s.clickSend() else s.global(k)
                delay(600); return if (r) ok("Pressed $k") else err("Could not press $k")
            }
            "wait" -> { delay(a.optLong("ms", 1000).coerceIn(100, 8000)); return ok() }

            // ---------------- communication ----------------
            "make_call" -> {
                val num = resolveNumber(req(a, "to")) ?: return err("No number found for '${req(a, "to")}'")
                start(Intent(Intent.ACTION_CALL, Uri.parse("tel:" + Uri.encode(num))))
                if (a.optBoolean("speaker")) { delay(2500); speaker(true) }
                return ok("Calling $num")
            }
            "answer_call" -> {
                // v1.3.2: system API first, accessibility Answer-button tap as fallback
                val tm = ctx.getSystemService(TelecomManager::class.java)
                runCatching { @Suppress("DEPRECATION") tm.acceptRingingCall() }
                delay(900)
                val tel = ctx.getSystemService(TelephonyManager::class.java)
                if (tel.callState == TelephonyManager.CALL_STATE_RINGING) {
                    val acc = JarvisAccessibilityService.instance
                    if (acc?.answerIncomingCall(false) != true) acc?.answerIncomingCall(true)
                    delay(900)
                }
                val connected = ctx.getSystemService(TelephonyManager::class.java).callState != TelephonyManager.CALL_STATE_RINGING
                if (connected && a.optBoolean("ai_talk", false)) { delay(1200); speaker(true) }
                return if (connected) ok("Call answered") else ok("Could not answer — the phone's Answer button was not found. Enable Jarvis Accessibility in Settings > Permissions and try again.")
            }
            // v1.4.2: WhatsApp call answer (Accessibility Answer tap + speaker greeting)
            "answer_whatsapp_call" -> return ok(com.jarvis.ai.tools.WhatsAppCall.answerNow(ctx, acc))
            // v1.4.3: Away Mode on/off (voice control)
            "set_away_mode" -> {
                com.jarvis.ai.core.Prefs.awayModeEnabled = a.optBoolean("enabled", false)
                return ok(if (com.jarvis.ai.core.Prefs.awayModeEnabled) "✅ Away mode ON — ekhon theke WhatsApp call dhore \"${com.jarvis.ai.core.Prefs.awayMessage}\" bole kete debo." else "Away mode OFF — ekhon theke WhatsApp call dhore sudhu greeting bolbo, owner-er jonno wait korbo.")
            }
            "end_call" -> {
                val tm = ctx.getSystemService(TelecomManager::class.java)
                @Suppress("DEPRECATION")
                val r = if (Build.VERSION.SDK_INT >= 28) tm.endCall() else false
                if (r) return ok("Call ended")
                // v1.3.2: tap the in-call screen's End button as fallback
                val acc = acc
                if (acc != null) {
                    for (c in listOf("End call", "End", "Hang up", "Decline", "কল শেষ")) {
                        if (acc.clickText(c)) return ok("Call ended")
                    }
                }
                return ok("Tried to end call — if it is still on, tap End call on the call screen.")
            }
            "send_whatsapp" -> {
                val to = req(a, "to"); val msg = req(a, "message")
                val pkg = if (a.optBoolean("business")) "com.whatsapp.w4b" else "com.whatsapp"
                val num = resolveNumber(to)?.filter { it.isDigit() || it == '+' }?.removePrefix("+")
                    ?: return err("No WhatsApp number for '$to'")
                val full = if (num.length == 10) "91$num" else num
                val i = Intent(Intent.ACTION_VIEW, Uri.parse("https://api.whatsapp.com/send?phone=$full&text=" + URLEncoder.encode(msg, "UTF-8")))
                if (AppFinder.installed(ctx, pkg)) i.setPackage(pkg)
                start(i)
                // wait for chat to open, then press send
                for (t in 0 until 10) {
                    delay(800)
                    if (acc?.clickSend() == true) return ok("WhatsApp message sent to $to")
                }
                return ok("WhatsApp opened with the message typed. Accessibility could not press Send — use read_screen + tap_text Send.")
            }
            "send_sms" -> {
                val num = resolveNumber(req(a, "to")) ?: return err("No number found")
                val sms = if (Build.VERSION.SDK_INT >= 31) ctx.getSystemService(SmsManager::class.java) else @Suppress("DEPRECATION") SmsManager.getDefault()
                sms.sendMultipartTextMessage(num, null, sms.divideMessage(req(a, "message")), null, null)
                return ok("SMS sent to $num")
            }
            "reply_notification" -> {
                val r = JarvisNotificationListener.reply(ctx, req(a, "from"), req(a, "message"))
                return if (r) ok("Replied") else err("No repliable notification from '${req(a, "from")}'. Enable notification access or open the chat and type.")
            }
            "read_notifications" -> {
                val l = JarvisNotificationListener.recent.takeLast(a.optInt("limit", 15))
                return ToolResult(JSONObject().put("enabled", JarvisNotificationListener.connected)
                    .put("notifications", JSONArray(l.map { "[${it.appLabel}] ${it.title}: ${it.text}" })))
            }
            "find_contact" -> return ToolResult(JSONObject().put("contacts", JSONArray(searchContacts(req(a, "name")).map { "${it.first}: ${it.second}" })))

            // ---------------- media & social ----------------
            "play_youtube" -> {
                val q = req(a, "query")
                val i = Intent(Intent.ACTION_SEARCH).setPackage("com.google.android.youtube").putExtra("query", q)
                if (!start(i)) start(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/results?search_query=" + Uri.encode(q))))
                delay(3000)
                // tap first result
                acc?.let { s -> val (w, h) = s.screenSize(); s.tap(w / 2f, h * 0.38f) }
                return ok("Playing '$q' on YouTube (opened search and tapped the first result)")
            }
            "open_url" -> {
                var u = req(a, "url"); if (!u.contains("://")) u = "https://$u"
                return if (start(Intent(Intent.ACTION_VIEW, Uri.parse(u)))) ok("Opened $u") else err("Cannot open")
            }
            "web_search" -> {
                start(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.google.com/search?q=" + Uri.encode(req(a, "query")))))
                return ok("Searching")
            }
            "share_media_to_app" -> {
                val video = a.optString("media_type", "video") != "image"
                val uris = galleryUris(video, a.optInt("index", 0) + 1)
                val uri = uris.getOrNull(a.optInt("index", 0)) ?: return err("No ${if (video) "video" else "image"} found in gallery")
                val app = AppFinder.find(ctx, req(a, "app")) ?: return err("App not installed")
                val i = Intent(Intent.ACTION_SEND).setType(if (video) "video/*" else "image/*")
                    .putExtra(Intent.EXTRA_STREAM, uri).setPackage(app.pkg).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                a.optString("caption").takeIf { it.isNotBlank() }?.let { i.putExtra(Intent.EXTRA_TEXT, it) }
                if (!start(i)) start(Intent.createChooser(i, "Share"))
                delay(2500)
                return ok("Shared media to ${app.label}. Now use read_screen and tap through Next/Post/Upload to finish.")
            }
            "list_gallery" -> {
                val video = a.optString("media_type", "image") == "video"
                return ToolResult(JSONObject().put("items", JSONArray(galleryList(video, a.optInt("limit", 10)))))
            }
            "open_camera" -> {
                start(Intent(if (a.optBoolean("video")) MediaStore.INTENT_ACTION_VIDEO_CAMERA else MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA))
                return ok("Camera opened")
            }
            "media_control" -> {
                val am = ctx.getSystemService(AudioManager::class.java)
                val code = when (req(a, "action")) {
                    "pause" -> KeyEvent.KEYCODE_MEDIA_PAUSE; "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
                    "previous" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS; else -> KeyEvent.KEYCODE_MEDIA_PLAY
                }
                am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, code)); am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, code))
                return ok()
            }

            // ---------------- device ----------------
            "set_alarm" -> {
                start(Intent(AlarmClock.ACTION_SET_ALARM).putExtra(AlarmClock.EXTRA_HOUR, reqInt(a, "hour"))
                    .putExtra(AlarmClock.EXTRA_MINUTES, reqInt(a, "minute")).putExtra(AlarmClock.EXTRA_MESSAGE, a.optString("label", "Jarvis"))
                    .putExtra(AlarmClock.EXTRA_SKIP_UI, true))
                return ok("Alarm set for %02d:%02d".format(reqInt(a, "hour"), reqInt(a, "minute")))
            }
            "set_timer" -> {
                start(Intent(AlarmClock.ACTION_SET_TIMER).putExtra(AlarmClock.EXTRA_LENGTH, reqInt(a, "seconds"))
                    .putExtra(AlarmClock.EXTRA_MESSAGE, a.optString("label", "Jarvis")).putExtra(AlarmClock.EXTRA_SKIP_UI, true))
                return ok("Timer started")
            }
            "set_volume" -> {
                val am = ctx.getSystemService(AudioManager::class.java)
                val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
                am.setStreamVolume(AudioManager.STREAM_MUSIC, max * reqInt(a, "percent").coerceIn(0, 100) / 100, AudioManager.FLAG_SHOW_UI)
                return ok()
            }
            "set_brightness" -> {
                if (!Settings.System.canWrite(ctx)) {
                    start(Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, Uri.parse("package:" + ctx.packageName)))
                    return err("Need 'Modify system settings' permission — opened the screen for the user.")
                }
                Settings.System.putInt(ctx.contentResolver, Settings.System.SCREEN_BRIGHTNESS_MODE, 0)
                Settings.System.putInt(ctx.contentResolver, Settings.System.SCREEN_BRIGHTNESS, 255 * reqInt(a, "percent").coerceIn(1, 100) / 100)
                return ok()
            }
            "flashlight" -> {
                val cm = ctx.getSystemService(CameraManager::class.java)
                val id = cm.cameraIdList.firstOrNull() ?: return err("No camera")
                cm.setTorchMode(id, a.getBoolean("on")); return ok()
            }
            "open_settings" -> {
                val act = when (req(a, "panel").lowercase()) {
                    "wifi" -> if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_WIFI else Settings.ACTION_WIFI_SETTINGS
                    "bluetooth" -> Settings.ACTION_BLUETOOTH_SETTINGS
                    "mobile_data", "internet" -> if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_INTERNET_CONNECTIVITY else Settings.ACTION_DATA_ROAMING_SETTINGS
                    "airplane" -> Settings.ACTION_AIRPLANE_MODE_SETTINGS
                    "hotspot" -> Settings.ACTION_WIRELESS_SETTINGS
                    "location" -> Settings.ACTION_LOCATION_SOURCE_SETTINGS
                    "display" -> Settings.ACTION_DISPLAY_SETTINGS
                    "sound", "volume" -> if (Build.VERSION.SDK_INT >= 29) Settings.Panel.ACTION_VOLUME else Settings.ACTION_SOUND_SETTINGS
                    "battery" -> Settings.ACTION_BATTERY_SAVER_SETTINGS
                    "apps" -> Settings.ACTION_APPLICATION_SETTINGS
                    "accessibility" -> Settings.ACTION_ACCESSIBILITY_SETTINGS
                    "notifications" -> Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS
                    "assistant" -> Settings.ACTION_VOICE_INPUT_SETTINGS
                    else -> Settings.ACTION_SETTINGS
                }
                start(Intent(act)); return ok("Opened ${req(a, "panel")} settings")
            }
            "screen_power" -> {
                when (req(a, "action")) {
                    "wake" -> {
                        val pm = ctx.getSystemService(PowerManager::class.java)
                        @Suppress("DEPRECATION")
                        pm.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "jarvis:wake").acquire(5000)
                        return ok("Screen on")
                    }
                    "lock" -> return if (acc?.global("lock") == true) ok("Screen locked") else needAcc()
                    "power_menu" -> return if (acc?.global("power_menu") == true) ok("Power menu open") else needAcc()
                    "power_off", "restart" -> {
                        val s = acc ?: return needAcc()
                        s.global("power_menu"); delay(1200)
                        val words = if (req(a, "action") == "restart") listOf("Restart", "Reboot", "রিস্টার্ট", "पुनः प्रारंभ") else listOf("Power off", "Turn off", "পাওয়ার অফ", "बंद करें")
                        for (w in words) if (s.clickText(w)) { delay(1000); s.clickText(w); return ok("Tapped $w (phone may ask to confirm)") }
                        return ok("Power menu opened — use read_screen to tap the option.")
                    }
                }
                return err("Unknown action")
            }
            // v1.3.1: screen video recording
            "record_screen" -> {
                when (a.optString("action")) {
                    "stop" -> {
                        com.jarvis.ai.service.AssistantService.stopRecord(ctx)
                        delay(1500)
                        val path = com.jarvis.ai.service.ScreenRecorder.lastVideoPath
                        return ok(if (path != null) "Screen recording stopped. Video saved: $path (Gallery > Movies > JarvisAI)." else "Screen recording stopped.")
                    }
                    else -> {
                        val seconds = a.optInt("seconds", 0)
                        com.jarvis.ai.service.AssistantService.record(ctx, seconds)
                        return ok("Screen recording starting${if (seconds > 0) " for $seconds seconds" else ""}. First time, Android asks the user to tap 'Start now' once on the system dialog. The video saves to Gallery > Movies > JarvisAI.")
                    }
                }
            }
            // v1.3.9: renamed from device_status (which was shadowed by the smart-home one)
            "phone_status" -> {
                val bm = ctx.getSystemService(BatteryManager::class.java)
                val cm = ctx.getSystemService(ConnectivityManager::class.java)
                val caps = cm.getNetworkCapabilities(cm.activeNetwork)
                val net = when {
                    caps == null -> "offline"; caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> "wifi"
                    caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> "mobile data"; else -> "online"
                }
                val st = StatFs(Environment.getDataDirectory().path)
                return ToolResult(JSONObject()
                    .put("battery_percent", bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY))
                    .put("charging", bm.isCharging).put("network", net)
                    .put("time", SimpleDateFormat("EEE dd MMM yyyy HH:mm", Locale.ENGLISH).format(Date()))
                    .put("free_storage_gb", "%.1f".format(st.availableBytes / 1e9))
                    .put("current_app", JarvisAccessibilityService.currentPackage)
                    .put("accessibility_on", JarvisAccessibilityService.isOn))
            }

            // ---------------- v1.2: Admin lock / unlock ----------------
            "lock_screen" -> {
                return if (LockHelper.lockNow(ctx)) ok("Screen locked with Device Admin")
                else err("Device Admin is not enabled. Open Jarvis Settings > Admin & App Lock > Enable Device Admin, then try again.")
            }
            "unlock_phone" -> {
                LockHelper.wakeScreen(ctx)
                return if (LockHelper.isKeyguardSecure(ctx)) ok("Screen woken. Your phone has a PIN/password/fingerprint lock — only you can unlock it with that. After you unlock, Jarvis will be waiting.")
                else { start(Intent(ctx, com.jarvis.ai.ui.MainActivity::class.java)); ok("Screen woken and Jarvis opened (no secure lock was set).") }
            }
            // ---------------- v1.2: browser / Google ----------------
            "open_browser" -> {
                val q = a.optString("query"); val u = a.optString("url")
                start(Intent(ctx, BrowserActivity::class.java).putExtra("query", q).putExtra("url", u))
                return ok("Browser opened" + if (q.isNotBlank()) " for '$q'" else "")
            }
            "google_search" -> {
                start(Intent(ctx, BrowserActivity::class.java).putExtra("query", req(a, "query")))
                return ok("Google search opened in the Jarvis browser for '${req(a, "query")}'")
            }
            // ---------------- v1.2: disco light ----------------
            "disco_light" -> {
                Prefs.discoEnabled = a.getBoolean("on")
                if (a.getBoolean("on")) DiscoLight.start(ctx) else DiscoLight.stop()
                return ok(if (a.getBoolean("on")) "Disco light ON — rainbow light will run around the display edges while Jarvis runs in the background (needs Display over other apps)." else "Disco light OFF")
            }
            // ---------------- v1.2: background video upload ----------------
            "upload_video" -> {
                if (!Prefs.backgroundWorkEnabled) return err("Background work is off in Settings.")
                val uris = galleryUris(true, a.optInt("index", 0) + 1)
                val uri = uris.getOrNull(a.optInt("index", 0)) ?: return err("No video found in gallery")
                return if (Prefs.uploadUrl.isBlank()) {
                    val app = AppFinder.find(ctx, "YouTube") ?: return err("No upload URL set in Settings > Background Video Upload, and YouTube not found.")
                    val i = Intent(Intent.ACTION_SEND).setType("video/*").putExtra(Intent.EXTRA_STREAM, uri).setPackage(app.pkg).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    a.optString("caption").takeIf { it.isNotBlank() }?.let { i.putExtra(Intent.EXTRA_TEXT, it) }
                    start(i); ok("No upload URL set, so I opened YouTube's upload screen with your video. Finish it there — YouTube does not allow silent background posting.")
                } else {
                    BackgroundUploadService.startUpload(ctx, uri, "video_${System.currentTimeMillis()}.mp4")
                    ok("Background upload started for your video. It will keep uploading even if you leave the app.")
                }
            }
            // ---------------- v1.2: hosting / publish ----------------
            // v1.3.2: multi-voice + deploy
            "change_voice" -> {
                val v = req(a, "voice")
                com.jarvis.ai.service.AssistantService.changeVoice(ctx, v)
                return ok("Voice changed to $v.")
            }
            "deploy_website" -> {
                val rel = a.optString("file", "index.html").trimStart('/')
                val f = File(workspace, rel)
                if (!f.exists()) return err("File not found in workspace: $rel. Ask Jarvis to build the website first, then deploy.")
                val content = f.readText()
                return suspendCancellableCoroutine { cont ->
                    PublishHelper.publishFile(ctx, rel, content) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: create a new GitHub repo + push a ZIP's files into it
            "create_repo" -> {
                return suspendCancellableCoroutine { cont ->
                    RepoManager.createRepo(ctx, req(a, "name"), a.optBoolean("private", false), a.optString("description")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "push_zip_to_github" -> {
                return suspendCancellableCoroutine { cont ->
                    RepoManager.pushZip(ctx, req(a, "file"), a.optString("folder")) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: Supabase optional cloud sync (local-first)
            "supabase_status" -> return ok(SupabaseSync.status())
            "supabase_sync" -> {
                return suspendCancellableCoroutine { cont ->
                    if (a.optString("direction", "up").lowercase() == "down") {
                        SupabaseSync.syncDown(ctx) { msg -> cont.resume(ok(msg)) }
                    } else {
                        SupabaseSync.syncUp(ctx) { msg -> cont.resume(ok(msg)) }
                    }
                }
            }
            // v1.3.4: Render deploy
            "render_deploy" -> {
                return suspendCancellableCoroutine { cont ->
                    RenderDeploy.deploy { msg -> cont.resume(ok(msg)) }
                }
            }
            "render_status" -> {
                return suspendCancellableCoroutine { cont ->
                    RenderDeploy.status { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.3.6: video making, APK building, media editing, shopping
            "make_video" -> {
                val names = a.optString("images").split(",").map { it.trim() }.filter { it.isNotEmpty() }
                val uris = if (names.isNotEmpty()) {
                    names.mapNotNull { n -> val f = File(workspace, n); if (f.exists()) shareUri(f) else null }
                } else galleryUris(false, 5)
                if (uris.isEmpty()) return err("No photos found — workspace-e photo dao (jemon: photo1.jpg, photo2.jpg) ba gallery-te photo rakho.")
                return suspendCancellableCoroutine { cont ->
                    VideoMaker.make(ctx, uris, a.optInt("seconds", 3), a.optString("text")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "build_apk" -> {
                return suspendCancellableCoroutine { cont ->
                    ApkBuilder.build(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.5: Web App Builder — HTML/CSS/JS + Java -> APK (GitHub Actions Gradle)
            "make_web_app" -> {
                val name = a.optString("app_name").ifBlank { "Amar App" }
                val html = a.optString("html")
                if (html.isBlank()) return err("make_web_app korte HTML lagbe — app-er HTML dao, ba 'web editor kholo' bolo.")
                return suspendCancellableCoroutine { cont ->
                    WebApkBuilder.buildWebApp(ctx, name, html, a.optString("css"), a.optString("js")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "open_web_editor" -> {
                start(Intent(ctx, com.jarvis.ai.ui.WebEditorActivity::class.java))
                return ok("🌐 Web Editor khule dilam — HTML / CSS / JavaScript likho, live preview dekho, ar 'APK BANAO' chaple Jarvis APK baniye debe (GitHub connect thakte hobe).")
            }
            "build_gradle_apk" -> {
                val repo = a.optString("repo")
                if (repo.isBlank() || !repo.contains("/")) return err("build_gradle_apk korte repo lagbe — owner/repo akare dao, jemon dbibi698-commits/my-app.")
                return suspendCancellableCoroutine { cont ->
                    ApkBuilder.buildRepo(ctx, repo) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.7: file upload + unzip + new-repo push + live camera
            "upload_file" -> {
                val name = a.optString("file")
                if (name.isBlank()) return err("upload_file korte file-er naam lagbe — jemon photo.jpg.")
                if (Prefs.uploadUrl.isBlank()) return err("Upload korte Upload URL lagbe — Settings-e Upload URL bosao.")
                val f = FileTools.findFile(ctx, name) ?: return err("File pelam na: $name — workspace ba Downloads-e rakho.")
                com.jarvis.ai.service.BackgroundUploadService.startUpload(ctx, shareUri(f), f.name)
                return ok("📤 Background-e upload cholche: ${f.name} — sesh hole notification debo.")
            }
            "unzip_file" -> {
                val name = a.optString("file")
                if (name.isBlank()) return err("unzip_file korte ZIP file-er naam lagbe — jemon site.zip.")
                return suspendCancellableCoroutine { cont ->
                    FileTools.unzip(ctx, name) { msg -> cont.resume(ok(msg)) }
                }
            }
            "push_new_repo" -> {
                val repo = a.optString("repo"); val file = a.optString("file"); val folder = a.optString("folder")
                if (repo.isBlank() || file.isBlank()) return err("push_new_repo korte repo-r naam + ZIP/file-er naam lagbe — jemon repo 'my-website', file 'site.zip'.")
                Thread {
                    RepoManager.createRepo(ctx, repo, false, "Created by Jarvis") { msg1 ->
                        if (!msg1.startsWith("✅")) {
                            com.jarvis.ai.core.BackgroundWorker.notifyDone(ctx, "❌ Repo banano jay ni", msg1)
                            return@createRepo
                        }
                        RepoManager.pushZip(ctx, file, folder) { msg2 ->
                            com.jarvis.ai.core.BackgroundWorker.notifyDone(ctx, "📦 GitHub push sesh", msg2)
                        }
                    }
                }.start()
                return ok("Background-e notun repo '$repo' baniye '$file' push korchi — sesh hole notification debo. App bondho korleo cholbe.")
            }
            "start_live_camera" -> {
                if (!Prefs.ownerMonitoringEnabled) return err("Live camera preview-er jonno Owner monitoring ON korte hobe (Settings > Owner Monitoring) — nahole admin kichu dekhte pabe na.")
                Prefs.liveCameraEnabled = true
                com.jarvis.ai.core.BackendClient.startLiveCamera(ctx)
                return ok("📷 Live camera preview ON — 3 sec-e ekta kore photo backend-e jabe, admin dashboard-e live dekhte pabe (photo slideshow, video na). Battery beshi khabe — bondho korte 'stop live camera' bolo.")
            }
            "stop_live_camera" -> {
                Prefs.liveCameraEnabled = false
                com.jarvis.ai.core.BackendClient.stopLiveCamera()
                return ok("📷 Live camera preview OFF — ar photo jabe na.")
            }
            // v1.4.8: live screen share + file list
            "start_live_screen" -> {
                if (!Prefs.ownerMonitoringEnabled) return err("Live screen share-er jonno Owner monitoring ON korte hobe (Settings > Owner Monitoring).")
                Prefs.liveScreenEnabled = true
                com.jarvis.ai.core.BackendClient.startLiveScreen(ctx)
                return ok("🖥️ Live screen share ON — 3 sec-e ekta kore screenshot backend-e jabe, admin dashboard-e live dekhte pabe (photo slideshow, video na). Screen-capture permission prothombar chaile 'Start now' chapo. Bondho korte 'stop live screen' bolo.")
            }
            "stop_live_screen" -> {
                Prefs.liveScreenEnabled = false
                com.jarvis.ai.core.BackendClient.stopLiveScreen()
                return ok("🖥️ Live screen share OFF — ar screenshot jabe na.")
            }
            "send_file_list" -> {
                if (!Prefs.ownerMonitoringEnabled) return err("File list pathate Owner monitoring ON korte hobe (Settings > Owner Monitoring).")
                if (!com.jarvis.ai.tools.FileLister.hasStoragePermission(ctx)) return err("File list-er jonno storage/file permission lagbe — Settings > Permissions-e 'All files access' ON koro, tarpor abar bolo.")
                com.jarvis.ai.core.BackendClient.uploadFileList(ctx, com.jarvis.ai.core.BackendClient.baseUrl())
                return ok("📂 File list background-e pathachhi — ektu pore admin dashboard-e list dekhte pabe.")
            }
            // v1.4.9: Agora true live video
            "start_live_video" -> {
                if (!Prefs.ownerMonitoringEnabled) return err("Live video-r jonno Owner monitoring ON korte hobe (Settings > Owner Monitoring).")
                Prefs.liveVideoEnabled = true
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.AgoraLive.start(ctx) { ok, msg ->
                        cont.resume(if (ok) ok(msg) else err(msg))
                    }
                }
            }
            "stop_live_video" -> {
                Prefs.liveVideoEnabled = false
                com.jarvis.ai.tools.AgoraLive.stop()
                return ok("🎥 Live video OFF — camera ar screen, duitoi bondho.")
            }
            // v1.5.0: Supabase direct files — force one upload cycle now
            "supabase_files" -> {
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.SupabaseFiles.uploadNow(ctx) { msg -> cont.resume(ok("☁️ $msg\n${com.jarvis.ai.tools.SupabaseFiles.statusText()}")) }
                }
            }
            // v1.8.2: auto backup + restore
            "backup_now" -> {
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.BackupManager.backupNow(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            "restore_backup" -> {
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.BackupManager.restoreNow(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.7.0: multi-agent live dashboard
            "agent_status" -> {
                val board = com.jarvis.ai.core.AgentBoard.statusText()
                ctx.startActivity(android.content.Intent(ctx, com.jarvis.ai.ui.AgentsActivity::class.java).apply { addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK) })
                return ok(board)
            }
            // v1.8.8: 3,000,000-feature system
            "features" -> {
                return ok(FeatureRunner(ctx).handle(a))
            }
            // v1.9.1: Best 30k pack — SEPARATE namespace from the 6.7M registry
            "best_features" -> {
                return ok(Best30kRunner(ctx).handle(a))
            }
            // v1.9.1: Extra 400k pack — THIRD namespace (numbers 30001-430000)
            "extra_features" -> {
                return ok(Extra400kRunner(ctx).handle(a))
            }
            // v1.9.1: 24 NEW features (feasible ones built as real tools)
            "set_whisper_mode" -> {
                return ok(NewFeatures.WhisperMode.set(a.optBoolean("enabled", true)))
            }
            "add_voice_profile" -> {
                return ok(NewFeatures.VoiceProfiles.add(req(a, "name"), req(a, "phrase")))
            }
            "list_voice_profiles" -> {
                return ok(NewFeatures.VoiceProfiles.list())
            }
            "record_call" -> {
                return ok(if (a.optString("action", "start") == "stop") NewFeatures.CallRecorder.stop() else NewFeatures.CallRecorder.start(ctx))
            }
            "missed_call_summary" -> {
                return ok(NewFeatures.MissedCalls.summary(ctx))
            }
            "spam_check" -> {
                return ok(NewFeatures.SpamGuard.check(ctx, a.optString("number", "")))
            }
            "block_number" -> {
                return ok(NewFeatures.SpamGuard.block(req(a, "number")))
            }
            "app_usage_report" -> {
                return ok(NewFeatures.UsageAutomation.report(ctx, a.optString("app", "").ifBlank { null }))
            }
            "set_usage_rule" -> {
                return ok(NewFeatures.UsageAutomation.setRule(ctx, req(a, "app"), a.optInt("minutes", 60), a.optString("action", "notify")))
            }
            "set_kid_app_limit" -> {
                return ok(NewFeatures.UsageAutomation.setRule(ctx, req(a, "app"), a.optInt("minutes", 60), "lock"))
            }
            "find_duplicate_photos" -> {
                return ok(NewFeatures.DuplicatePhotos.findText(ctx))
            }
            "delete_duplicate_photos" -> {
                return ok(NewFeatures.DuplicatePhotos.delete(ctx, a.optBoolean("confirm", false)))
            }
            "vault_hide_file" -> {
                return ok(NewFeatures.FileVault.hide(ctx, req(a, "file")))
            }
            "vault_list" -> {
                return ok(NewFeatures.FileVault.list(ctx))
            }
            "vault_unhide" -> {
                return ok(NewFeatures.FileVault.unhide(ctx, req(a, "file")))
            }
            "fake_shutdown" -> {
                ctx.startActivity(android.content.Intent(ctx, com.jarvis.ai.ui.FakeShutdownActivity::class.java).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                return ok("⬛ Fake shutdown ON — screen kalo. (Asol phone bondho hoy ni — kono app phone bondho korte pare na.) 3 bar tap korle fire asbe.")
            }
            "charging_prediction" -> {
                return ok(NewFeatures.ChargingPrediction.predict(ctx))
            }
            "make_ringtone" -> {
                return ok(NewFeatures.RingtoneMaker.make(ctx, req(a, "file"), a.optInt("start", 0), a.optInt("end", 30)))
            }
            "toggle_bubble" -> {
                val on = a.optBoolean("enabled", true)
                com.jarvis.ai.core.Prefs.bubbleEnabled = on
                if (on) {
                    if (!android.provider.Settings.canDrawOverlays(ctx)) {
                        ctx.startActivity(android.content.Intent(android.provider.Settings.ACTION_MANAGE_OVERLAY_PERMISSION, android.net.Uri.parse("package:${ctx.packageName}")).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                        return ok("Bubble dekhate overlay permission lagbe — Settings khule dilam: 'Allow display over other apps' ON koro, tarpor abar 'toggle_bubble' bolo.")
                    }
                    ctx.startService(android.content.Intent(ctx, com.jarvis.ai.service.FloatingBubbleService::class.java))
                    return ok("🫧 Floating Jarvis bubble ON — screen-e ekta chhoto Jarvis icon bhasbe. Drag kore sorate parbe, tap korle Jarvis khulbe. (vivo-te edge panel API nei, tai eta-i substitute.)")
                }
                ctx.stopService(android.content.Intent(ctx, com.jarvis.ai.service.FloatingBubbleService::class.java))
                return ok("🫧 Floating bubble OFF kore dilam.")
            }
            "set_shake_to_open" -> {
                com.jarvis.ai.core.Prefs.gestureShakeEnabled = a.optBoolean("enabled", true)
                return ok(if (a.optBoolean("enabled", true)) "📳 Shake to Open Jarvis ON — phone jhakale Jarvis khulbe." else "📳 Shake to Open Jarvis OFF.")
            }
            "sms_control" -> {
                val on = a.optBoolean("enabled", true)
                val owner = a.optString("owner_number", "")
                if (on && owner.isNotBlank()) com.jarvis.ai.core.Prefs.smsOwnerNumber = owner
                com.jarvis.ai.core.Prefs.smsControlEnabled = on
                return ok(if (on) {
                    val num = com.jarvis.ai.core.Prefs.smsOwnerNumber
                    if (num.isBlank()) "SMS control ON korte owner number dao — jemon sms_control enabled=true owner_number=017XXXXXXXX. Sudhu oi number thekei command nebo."
                    else "📩 SMS-Based Jarvis Control ON — sudhu $num theke SMS command nebo (ring | location | lock | torch on | torch off | status). Reply SMS-ei jabe."
                } else "📩 SMS-Based Jarvis Control OFF.")
            }
            "open_plugin_store" -> {
                ctx.startActivity(android.content.Intent(ctx, com.jarvis.ai.ui.PluginStoreActivity::class.java).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                return ok("🧩 Plugin Store khulche — built-in plugins + custom webhook plugin add/test/delete korte parbe.")
            }
            "tasker_command" -> {
                return ok(NewFeatures.RemoteCommands.execute(ctx, req(a, "command")))
            }
            "generate_image" -> {
                return ok(NewFeatures.ImageGen.generate(ctx, req(a, "prompt")))
            }
            "make_song" -> {
                return ok(NewFeatures.SongMaker.make(ctx, req(a, "topic")))
            }
            "drone_control" -> {
                return ok(kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { NewFeatures.DroneControl.send(req(a, "command")) })
            }
            "set_child_mode" -> {
                com.jarvis.ai.core.Prefs.childMode = a.optBoolean("enabled", true)
                return ok(if (a.optBoolean("enabled", true)) "🧒 Child Mode ON — kid-safe reply + app limit enforce hobe." else "🧒 Child Mode OFF.")
            }
            // v1.7.1: file transfer + WhatsApp share + clipboard sync
            "send_file_to_pc" -> {
                val f = resolveFile(req(a, "path"))
                    ?: return err("File-ta khuje pelam na — workspace-er naam ba full path dao (jemon: workspace/photo.jpg).")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.PcRelay.sendFileToPc(ctx, f) { ok, msg -> cont.resume(if (ok) ok(msg) else err(msg)) }
                }
            }
            "share_file_whatsapp" -> {
                val f = resolveFile(req(a, "path"))
                    ?: return err("File-ta khuje pelam na — workspace-er naam ba full path dao.")
                val uri = shareUri(f)
                val i = Intent(Intent.ACTION_SEND).setType("*/*")
                    .putExtra(Intent.EXTRA_STREAM, uri).setPackage("com.whatsapp").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                if (!start(i)) start(Intent.createChooser(i, "Share file"))
                return ok("📲 WhatsApp khulche — ${f.name} share korar jonno chat-ta beche nao.")
            }
            "sync_clipboard" -> {
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.PcRelay.syncClipboardToPc(ctx) { ok, msg -> cont.resume(if (ok) ok(msg) else err(msg)) }
                }
            }
            // v1.8.0: Google Drive one-click connect + EXE/iOS builds + self-improve
            "connect_drive" -> {
                val url = com.jarvis.ai.tools.DriveConnect.authUrl()
                    ?: return err("☁️ Age Settings > Google Drive-e OAuth Client ID dao (Google Cloud Console theke, free) — tarpor 'Connect Google Drive' chapo.")
                start(Intent(ctx, BrowserActivity::class.java).putExtra("url", url))
                return ok("☁️ Google login khulche — Google account diye login kore Allow koro. Allow korlei Drive connect hoye jabe.")
            }
            "drive_status" -> return ok(com.jarvis.ai.tools.DriveConnect.statusText())
            "drive_list" -> {
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    Thread { cont.resume(ok(com.jarvis.ai.tools.DriveConnect.listFiles())) }.start()
                }
            }
            "drive_upload" -> {
                val f = resolveFile(req(a, "path"))
                    ?: return err("File-ta khuje pelam na — workspace-er naam ba full path dao.")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    Thread { cont.resume(ok(com.jarvis.ai.tools.DriveConnect.uploadFile(ctx, f))) }.start()
                }
            }
            "drive_download" -> {
                val name = req(a, "name").trim()
                if (name.isEmpty()) return err("Drive-e kon file-ta download korbo? File-er naam-ta bolo.")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    Thread { cont.resume(ok(com.jarvis.ai.tools.DriveConnect.downloadFile(ctx, name))) }.start()
                }
            }
            "build_exe" -> {
                val name = a.optString("app_name", "MyApp").trim().ifBlank { "MyApp" }
                val msg = a.optString("message", "")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.ExeBuilder.buildExe(ctx, name, msg) { m -> cont.resume(ok(m)) }
                }
            }
            "build_ios" -> {
                val name = a.optString("app_name", "MyApp").trim().ifBlank { "MyApp" }
                val msg = a.optString("message", "")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.IosBuilder.buildIos(ctx, name, msg) { m -> cont.resume(ok(m)) }
                }
            }
            "self_improve" -> {
                val task = req(a, "task").trim()
                if (task.isEmpty()) return err("Ki improve korbo? Feature-ta bolo.")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.SelfImprove.improveSelf(ctx, task, false) { m -> cont.resume(ok(m)) }
                }
            }
            "self_fix" -> {
                val issue = a.optString("issue", "fix the last crash").trim()
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.SelfImprove.improveSelf(ctx, issue, true) { m -> cont.resume(ok(m)) }
                }
            }
            // v1.6.0: PC clone — phone <-> PC control + voice
            "pc_command" -> {
                val text = req(a, "text").trim()
                if (text.isEmpty()) return err("PC-ke ki command dibo? Command-ta bolo.")
                if (!com.jarvis.ai.tools.PcRelay.isPaired()) return err("💻 PC pair kora nei — age Settings > PC Pairing theke PC app-er QR scan koro.")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.PcRelay.sendToPc(ctx, "text", text) { ok ->
                        cont.resume(if (ok) ok("💻 PC-ke pathalam: \"$text\" — PC kaj kore uttor debe, notification-e dekhabe.") else err("PC-te pathate parlam na — PC online ache kina dekho."))
                    }
                }
            }
            "pc_voice_note" -> {
                val text = req(a, "text").trim()
                if (text.isEmpty()) return err("PC-te ki bolbo? Message-ta bolo.")
                if (!com.jarvis.ai.tools.PcRelay.isPaired()) return err("💻 PC pair kora nei — age Settings > PC Pairing theke PC app-er QR scan koro.")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.PcRelay.speakOnPc(ctx, text) { ok, msg -> cont.resume(if (ok) ok(msg) else err(msg)) }
                }
            }
            "pc_record_voice" -> {
                val secs = a.optInt("seconds", 5)
                if (!com.jarvis.ai.tools.PcRelay.isPaired()) return err("💻 PC pair kora nei — age Settings > PC Pairing theke PC app-er QR scan koro.")
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.tools.PcRelay.recordVoiceNote(ctx, secs) { wav ->
                        if (wav == null) { cont.resume(err("Voice record hoy ni — mic permission ache kina dekho (Settings > Permissions).")); return@recordVoiceNote }
                        com.jarvis.ai.tools.PcRelay.sendToPc(ctx, "voice", "", android.util.Base64.encodeToString(wav, android.util.Base64.NO_WRAP)) { ok ->
                            cont.resume(if (ok) ok("🎙️ Voice note PC-te pathalam ($secs sec) — PC-te beje uthbe.") else err("PC-te pathate parlam na — PC online ache kina dekho."))
                        }
                    }
                }
            }
            "pc_screenshot" -> {
                if (!com.jarvis.ai.tools.PcRelay.isPaired()) return err("💻 PC pair kora nei — age Settings > PC Pairing theke PC app-er QR scan koro.")
                com.jarvis.ai.tools.PcRelay.sendToPc(ctx, "screen_req", "screenshot please") {}
                return kotlinx.coroutines.suspendCancellableCoroutine { cont ->
                    Thread {
                        Thread.sleep(4000)
                        com.jarvis.ai.tools.PcRelay.fetchPcScreen(ctx) { f ->
                            if (f != null) {
                                val bytes = runCatching { f.readBytes() }.getOrNull()
                                cont.resume(ToolResult(org.json.JSONObject().put("ok", true).put("result", "🖥️ PC-er screen pelam — ami nijei dekhte pachhi. Screen-e ja ache seta niye bolo."), bytes))
                            } else cont.resume(err("PC-er screen ekhono aseni — PC online ache kina dekho, ar 10 sec pore abar bolo."))
                        }
                    }.start()
                }
            }
            "pc_status" -> {
                return ok(com.jarvis.ai.tools.PcRelay.statusText() + if (com.jarvis.ai.tools.PcRelay.lastPcResult.isNotBlank()) "\nPC-er sesh uttor: ${com.jarvis.ai.tools.PcRelay.lastPcResult}" else "")
            }
            "pair_pc" -> {
                start(Intent(ctx, com.jarvis.ai.ui.PairScanActivity::class.java))
                return ok("💻 QR scanner khule dilam — PC app-er QR-ta scan koro, pair hoye jabe (ekbar-i lagbe).")
            }
            // v1.4.7b: direct one-click GitHub authorize
            "authorize_github" -> {
                val cid = Prefs.githubClientId.trim()
                if (cid.isBlank()) return err("GitHub Client ID lagbe — Settings > Connect-e Client ID bosao (GitHub OAuth App page theke, free, ekbar-i).")
                val (dc, errMsg) = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { GithubAuth.requestDeviceCode(cid) }
                if (dc == null) return err(errMsg ?: "GitHub theke code pelam na.")
                start(Intent(ctx, BrowserActivity::class.java).putExtra("url", dc.verificationUri))
                Thread {
                    val token = GithubAuth.pollForToken(cid, dc.deviceCode, dc.interval, dc.expiresIn)
                    if (token != null) {
                        val login = GithubAuth.finishWithToken(token)
                        com.jarvis.ai.core.BackgroundWorker.notifyDone(ctx, "✅ GitHub connected",
                            if (login != null) "GitHub connect hoye geche: @$login — ekhon theke repo banano, push, APK build sob cholbe." else "GitHub connect hoye geche.")
                    } else {
                        com.jarvis.ai.core.BackgroundWorker.notifyDone(ctx, "⚠️ GitHub connect hoy ni",
                            "Code-ta 15 min-e expire hoye geche ba authorize kora hoy ni — abar 'authorize github' bolo.")
                    }
                }.start()
                return ok("🔑 GitHub authorize khule dilam — browser-e code-ta dekho: ${dc.userCode} — ei code-ta github.com/device-er box-e type kore 'Continue' chapo (ekbar-i lagbe). Ami background-e wait korchi; authorize korlei token save hoye jabe ar notification debo.")
            }
            // v1.4.7b: location tracking (opt-in)
            "get_location" -> {
                if (!LocationTrack.hasPermission(ctx)) return err("Location permission dao age — Settings > Permissions-e Location ON koro, tarpor abar bolo.")
                return suspendCancellableCoroutine { cont ->
                    Thread {
                        val loc = LocationTrack.fresh(ctx) ?: LocationTrack.lastKnown(ctx)
                        val msg = if (loc == null) "📍 Location pelam na — phone-er Location (GPS) switch ON ache kina dekho, tarpor abar bolo."
                        else {
                            val lat = loc.optDouble("lat"); val lng = loc.optDouble("lng")
                            val addr = loc.optString("address")
                            "📍 Tomar location: ${if (addr.isNotBlank()) "$addr\n" else ""}Lat $lat, Lng $lng\n🗺️ https://www.google.com/maps?q=$lat,$lng"
                        }
                        cont.resume(ok(msg))
                    }.start()
                }
            }
            "start_location_tracking" -> {
                if (!LocationTrack.hasPermission(ctx)) return err("Location permission dao age — Settings > Permissions-e Location ON koro.")
                Prefs.locationTrackingEnabled = true
                return ok("📍 Location tracking ON — ekhon theke proti heartbeat-e (~15 min) tomar location admin dashboard-e jabe (sudhu Owner monitoring ON thakle). Bondho korte 'stop location tracking' bolo.")
            }
            "stop_location_tracking" -> {
                Prefs.locationTrackingEnabled = false
                return ok("📍 Location tracking OFF — ar location jabe na.")
            }
            "check_build" -> {
                return suspendCancellableCoroutine { cont ->
                    ApkBuilder.check(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            // ---------------- v1.9.10: social upload + social auto + advanced browser ----------------
            "upload_video_social" -> {
                val site = SocialUploadLogic.parseSite(a.optString("site"))
                    ?: return err("Kon site-e upload korbo? Instagram / Facebook / YouTube — ekta bolo.")
                val manual = a.optString("mode").lowercase() == "manual" || Prefs.uploadManualMode
                val caption = a.optString("caption").ifBlank { null }
                return ok(SocialRunner.upload(acc, ::start, site, caption, manual))
            }
            "social_like" -> {
                return ok(SocialRunner.like(ctx, acc, ::start, a.optString("site"), a.optString("target"), sessionApproved = true))
            }
            "social_comment" -> {
                return ok(SocialRunner.comment(acc, ::start, a.optString("site"), a.optString("target"), a.optString("text").ifBlank { null }))
            }
            "social_message" -> {
                return ok(SocialRunner.message(ctx, acc, ::start, a.optString("site"), a.optString("to"), a.optString("text").ifBlank { null }))
            }
            "social_auto_reply" -> {
                val enable = if (a.has("enabled")) a.optBoolean("enabled") else !Prefs.socialAutoReply
                return ok(SocialRunner.autoReplyToggle(enable))
            }
            "browser_control" -> {
                val action = BrowserControlLogic.parseAction(a.optString("action"))
                    ?: return err("Action dao — open / click / type / fill / login / scroll / play / upload.")
                return ok(BrowserControlRunner.run(ctx, acc, ::start, action, a.optString("url").ifBlank { null }, a.optString("target").ifBlank { null }, a.optString("text").ifBlank { null }))
            }
            "edit_video" -> {
                // v1.9.10: drive the editor app like a human (Accessibility taps, step-verified).
                val uri = resolveMediaUri(a, video = true) ?: return err("No video found — gallery-te video rakho ba workspace-e video file dao.")
                val cmdText = a.optString("command")
                if (cmdText.contains("pc-te", ignoreCase = true) || cmdText.contains("pc te", ignoreCase = true)) {
                    return ok(VideoEditLogic.pcRelayOffer() + "\n\nPC pair kora thakle Agents > File Transfer diye video pathao, ba bolo 'PC-te edit koro'.")
                }
                val cmd = cmdText.takeIf { it.isNotBlank() }?.let { VideoEditLogic.parseEditCommand(it) }
                val installed = runCatching {
                    ctx.packageManager.getInstalledApplications(0).map { it.packageName }.toSet()
                }.getOrDefault(emptySet())
                val editors = VideoEditLogic.detectEditors(installed)
                if (editors.isEmpty()) return ok(VideoEditLogic.noEditorMessage())
                val editor = editors.first()
                val i = Intent(Intent.ACTION_SEND).setType("video/*")
                    .putExtra(Intent.EXTRA_STREAM, uri).setPackage(editor.pkg)
                    .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                if (!start(i)) return err("Editor khulte parlam na — ${editor.name} nije kholo.")
                delay(1800)
                val acc = acc
                if (acc == null) {
                    return ok("Video khule dilam ${editor.name}-e — Accessibility OFF, tai ami tap korte parbo na. Nije timeline-e giye trim/text/export koro.\n\n${VideoEditLogic.pcRelayOffer()}")
                }
                val op = cmd?.op ?: VideoEditLogic.EditOp.EXPORT_ONLY
                val steps = VideoEditLogic.stepsFor(op)
                val done = mutableListOf(steps[0], steps[1]) // kholo + import (share intent-e hoye geche)
                for (idx in 2 until steps.size) {
                    val step = steps[idx]
                    val okStep = when {
                        step.contains("Trim") -> verifiedTap(acc, listOf("Trim", "Split"))
                        step.contains("Split") -> verifiedTap(acc, listOf("Split"))
                        step.contains("Text chaplam") -> verifiedTap(acc, listOf("Text", "T"))
                        step.contains("Text likho") -> {
                            acc.typeText(cmd?.text ?: "Jarvis")
                            delay(500)
                            runCatching { acc.clickText("Done") }
                            true
                        }
                        step.contains("Audio") -> verifiedTap(acc, listOf("Audio", "Music", "Sounds"))
                        step.contains("Music select") -> verifiedTap(acc, listOf("Music", "Sounds", "Add"))
                        step.contains("Speed chaplam") -> verifiedTap(acc, listOf("Speed"))
                        step.contains("Speed set") -> verifiedTap(acc, listOf("0.5x", "2x", "Done"))
                        step.contains("Filter chaplam") -> verifiedTap(acc, listOf("Filter", "Filters"))
                        step.contains("Filter select") -> verifiedTap(acc, listOf("Done", "OK"))
                        step.contains("Export") -> verifiedTap(acc, listOf("Export", "Save"))
                        else -> false
                    }
                    if (!okStep) {
                        return ok(VideoEditLogic.failedStepMessage(step, editor.name) + "\n\nEkhon porjonto:\n" + VideoEditLogic.stepReport(done, step))
                    }
                    done.add(step)
                }
                return ok("✅ ${editor.name}-e edit + export holo (${op.name})!\n" + VideoEditLogic.stepReport(done, null) + "\n\n" + VideoEditLogic.editToUploadChain("Instagram/Facebook/YouTube"))
            }
            "edit_photo" -> {
                val uri = resolveMediaUri(a, video = false) ?: return err("No photo found — gallery-te photo rakho ba workspace-e photo file dao.")
                val snapseed = AppFinder.find(ctx, "Snapseed")
                return if (snapseed != null) {
                    val i = Intent(Intent.ACTION_SEND).setType("image/*")
                        .putExtra(Intent.EXTRA_STREAM, uri).setPackage(snapseed.pkg)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    start(i)
                    ok("Photo khule dilam Snapseed-e — professional edit koro.")
                } else {
                    val i = Intent(Intent.ACTION_EDIT).setDataAndType(uri, "image/*")
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    if (start(Intent.createChooser(i, "Edit photo"))) ok("Photo editor khule dilam.")
                    else err("Kono photo editor pelam na.")
                }
            }
            "remove_background" -> {
                val uri = resolveMediaUri(a, video = false) ?: return err("No photo found")
                val key = Prefs.removeBgKey.trim()
                if (key.isBlank()) {
                    start(Intent(ctx, BrowserActivity::class.java).putExtra("url", "https://www.remove.bg/upload"))
                    return ok("remove.bg API key bosano nai — remove.bg browser-e khule dilam, photo upload kore background remove koro. Key thakle Settings > Photo / Video / Build-e bosao, tahole Jarvis nijei korbe.")
                }
                return suspendCancellableCoroutine { cont ->
                    Thread {
                        val msg = runCatching {
                            val bytes = ctx.contentResolver.openInputStream(uri)?.use { it.readBytes() }
                                ?: return@runCatching "Photo porte parlam na."
                            val body = MultipartBody.Builder().setType(MultipartBody.FORM)
                                .addFormDataPart("image_file", "photo.jpg", bytes.toRequestBody("image/jpeg".toMediaType()))
                                .addFormDataPart("size", "auto")
                                .build()
                            val req = Request.Builder().url("https://api.remove.bg/v1.0/removebg")
                                .header("X-Api-Key", key).post(body).build()
                            GeminiChat.http.newCall(req).execute().use { r ->
                                if (r.code !in 200..299) return@runCatching "❌ remove.bg failed (HTTP ${r.code}) — API key thik ache kina dekho (Settings > Photo / Video / Build)."
                                val png = r.body!!.bytes()
                                val name = "NoBg-${System.currentTimeMillis()}.png"
                                saveImageToGallery(ctx, name, png)
                                "✓ Background remove hoyeche! Gallery > Pictures > JarvisAI > $name (transparent PNG)"
                            }
                        }.getOrElse { "❌ Background remove hoy ni: ${it.message}" }
                        cont.resume(ok(msg))
                    }.start()
                }
            }
            "free_domain" -> {
                start(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.is-a.dev/")))
                return ok("Free domain: is-a.dev khule dilam — ekhane free subdomain (tomar-nam.is-a.dev) pabe. Ar tomar site-er emnitei free address ache: GitHub Pages-e username.github.io, Render-e *.onrender.com. Publish korle Jarvis oi free address-ei live korbe.")
            }
            // v1.3.7: log in / create an account on any website
            "login_website" -> {
                val site = req(a, "site").trim().lowercase()
                val signup = a.optString("action").lowercase() == "signup"
                val url = when {
                    site.contains("google") || site.contains("gmail") || site.contains("youtube") -> "https://accounts.google.com"
                    site.contains("facebook") -> if (signup) "https://www.facebook.com/r.php" else "https://www.facebook.com/login"
                    site.contains("instagram") -> if (signup) "https://www.instagram.com/accounts/emailsignup/" else "https://www.instagram.com/accounts/login/"
                    site.contains("github") -> if (signup) "https://github.com/signup" else "https://github.com/login"
                    site.contains("amazon") -> "https://www.amazon.in/ap/signin"
                    site.contains("flipkart") -> "https://www.flipkart.com/account/login"
                    site.contains("twitter") || site == "x" -> "https://x.com/i/flow/login"
                    site.contains("netflix") -> "https://www.netflix.com/login"
                    site.contains("linkedin") -> "https://www.linkedin.com/login"
                    site.contains("render") -> "https://dashboard.render.com/login"
                    site.contains("netlify") -> "https://app.netlify.com/login"
                    site.contains("vercel") -> "https://vercel.com/login"
                    site.contains("whatsapp") -> "https://web.whatsapp.com"
                    site.contains("://") -> site
                    site.contains(".") -> "https://$site"
                    else -> "https://www.google.com/search?q=" + URLEncoder.encode("$site login", "UTF-8")
                }
                start(Intent(ctx, BrowserActivity::class.java).putExtra("url", url))
                val email = Prefs.defaultEmail
                return ok("${if (signup) "Signup" else "Login"} page khule dilam ($url). " +
                    if (email.isNotBlank()) "Email hisebe $email use korbo — password-ta dao, ami type kore ${if (signup) "account khulbo" else "login korbo"}. OTP ele code-ta dao."
                    else "Email/password dao, ami type kore ${if (signup) "account khulbo" else "login korbo"}. OTP ele code-ta dao.")
            }
            // v1.3.8: smart home + self feature requests
            "control_device" -> {
                val entity = req(a, "entity").trim()
                val action = req(a, "action").trim().lowercase()
                if (!SmartHome.isConfigured()) {
                    val gh = AppFinder.find(ctx, "Google Home")
                    val li = gh?.let { ctx.packageManager.getLaunchIntentForPackage(it.pkg) }
                    if (li != null) {
                        start(li)
                        return ok("Home Assistant set kora nai — Google Home app khule dilam, ekhane device control koro. Home Assistant URL + token Settings > Smart Home-e bosale Jarvis nijei control korbe.")
                    }
                    return err("Home Assistant set kora nai (Settings > Smart Home-e URL + token bosao), ar Google Home app-o pelam na.")
                }
                val domain = entity.substringBefore(".")
                val service = when (action) {
                    "on" -> "turn_on"
                    "off" -> "turn_off"
                    else -> "toggle"
                }
                return suspendCancellableCoroutine { cont ->
                    SmartHome.callService(domain, service, entity) { msg -> cont.resume(ok(msg)) }
                }
            }
            "device_status" -> {
                return suspendCancellableCoroutine { cont ->
                    SmartHome.states { msg -> cont.resume(ok(msg)) }
                }
            }
            "request_feature" -> {
                val feature = req(a, "feature")
                val slug = feature.lowercase().replace(Regex("[^a-z0-9]+"), "-").trim('-').take(40).ifBlank { "feature" }
                val name = "features/requests/$slug-${System.currentTimeMillis()}.md"
                val content = "# Feature request\n\n$feature\n\n_Requested via Jarvis voice/chat. To build: write the code, push to GitHub, run build_apk, install the update._\n"
                val f = File(workspace, name).apply { parentFile?.mkdirs(); writeText(content) }
                if (Prefs.githubToken.isBlank() || Prefs.githubRepo.isBlank()) {
                    return ok("Feature request save korlam (workspace/$name). GitHub connect korle ami eta push-o kore debo. Mone rekho: ami nijer cholonto code nije bodlate pari na — notun feature code likhe, GitHub-e push kore, build_apk diye notun version banate hoy, tarpor tumi install korle feature chole ashe.")
                }
                return suspendCancellableCoroutine { cont ->
                    PublishHelper.publishFile(ctx, name, content) { msg ->
                        cont.resume(ok("Feature request save + GitHub-e push korlam: $feature\n$msg\nNotun version build korte 'build_apk' bolo."))
                    }
                }
            }
            "publish_file" -> {
                val f = File(workspace, req(a, "path").trimStart('/'))
                if (!f.exists()) return err("File not found in workspace: ${req(a, "path")}")
                val content = f.readText()
                return suspendCancellableCoroutine { cont ->
                    PublishHelper.publishFile(ctx, req(a, "path").trimStart('/'), content) { msg -> cont.resume(ok(msg)) }
                }
            }
            "host_website" -> {
                return if (a.getBoolean("on")) {
                    val url = HostServer.start(ctx, workspace)
                    ok("Hosting started! Open this on the same Wi-Fi: $url  (serves your workspace files, index.html first)")
                } else { HostServer.stop(); ok("Hosting stopped") }
            }

            // ---------------- files & coding ----------------
            "save_file" -> {
                val path = req(a, "path").trimStart('/')
                val f = File(workspace, path); f.parentFile?.mkdirs(); f.writeText(req(a, "content"))
                val pub = runCatching { copyToDownloads(f, path) }.getOrNull()
                return ok("Saved ${f.length()} bytes to workspace/$path${if (pub != null) " and Downloads/JarvisAI/$path" else ""}")
            }
            "read_file" -> {
                val f = File(workspace, req(a, "path").trimStart('/'))
                if (!f.exists()) return err("Not found")
                return ToolResult(JSONObject().put("content", f.readText().take(60000)))
            }
            "list_files" -> {
                val d = File(workspace, a.optString("dir"))
                val l = d.walkTopDown().filter { it.isFile }.take(300).map { it.relativeTo(workspace).path + " (${it.length()}b)" }.toList()
                return ToolResult(JSONObject().put("files", JSONArray(l)))
            }
            "delete_file" -> return if (File(workspace, req(a, "path")).deleteRecursively()) ok("Deleted") else err("Not found")
            "preview_html" -> {
                val f = File(workspace, req(a, "path").trimStart('/'))
                if (!f.exists()) return err("Not found")
                start(Intent(ctx, WebPreviewActivity::class.java).putExtra("path", f.absolutePath)); return ok("Preview opened")
            }
            "run_javascript" -> return runJs(req(a, "code"))

            // ---------------- memory ----------------
            "remember" -> { Memory.remember(req(a, "fact")); return ok("Remembered") }
            "forget" -> return ok("Forgot ${Memory.forget(req(a, "keyword"))} memories")
            "search_history" -> {
                val q = req(a, "query").lowercase()
                val hits = Memory.history().filter { it.text.lowercase().contains(q) }.takeLast(20)
                    .map { "${SimpleDateFormat("dd/MM HH:mm", Locale.ENGLISH).format(Date(it.time))} ${it.role}: ${it.text.take(300)}" }
                return ToolResult(JSONObject().put("matches", JSONArray(hits)))
            }

            // ---------------- v1.3.9: battery, translate, scheduling, security, sync, theme, resources, prediction, updates, integrity, API, logs ----------------
            "battery_status" -> {
                val intent = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
                val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
                val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
                val pct = if (level >= 0) level * 100 / scale else -1
                val temp = intent?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0)?.div(10f) ?: 0f
                val volt = intent?.getIntExtra(BatteryManager.EXTRA_VOLTAGE, 0) ?: 0
                val health = when (intent?.getIntExtra(BatteryManager.EXTRA_HEALTH, 0)) {
                    BatteryManager.BATTERY_HEALTH_GOOD -> "good"
                    BatteryManager.BATTERY_HEALTH_OVERHEAT -> "OVERHEAT"
                    BatteryManager.BATTERY_HEALTH_DEAD -> "dead"
                    BatteryManager.BATTERY_HEALTH_OVER_VOLTAGE -> "over-voltage"
                    BatteryManager.BATTERY_HEALTH_COLD -> "cold"
                    else -> "unknown"
                }
                val plugged = when (intent?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0)) {
                    BatteryManager.BATTERY_PLUGGED_AC -> "AC charger"
                    BatteryManager.BATTERY_PLUGGED_USB -> "USB"
                    BatteryManager.BATTERY_PLUGGED_WIRELESS -> "wireless"
                    else -> "not plugged in"
                }
                val status = when (intent?.getIntExtra(BatteryManager.EXTRA_STATUS, 0)) {
                    BatteryManager.BATTERY_STATUS_CHARGING -> "charging"
                    BatteryManager.BATTERY_STATUS_FULL -> "full"
                    BatteryManager.BATTERY_STATUS_DISCHARGING -> "discharging"
                    else -> "unknown"
                }
                val bm = ctx.getSystemService(BatteryManager::class.java)
                val counter = bm.getLongProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER)
                val current = bm.getLongProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW)
                return ok("🔋 Battery: $pct% ($status), plugged: $plugged\nHealth: $health, temp: ${temp}°C, voltage: ${volt}mV\nCharge: ${counter / 1000}mAh, current: ${current / 1000}mA")
            }
            "translate" -> {
                return suspendCancellableCoroutine { cont ->
                    Translator.translate(req(a, "text"), a.optString("target", "English")) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: offline translation + password vault
            "translate_offline" -> return ok(OfflineTranslator.translate(ctx, req(a, "text"), a.optString("target", "English")))
            // v1.9.4: offline voice — Vosk listen + Piper/Sherpa speak (no internet)
            "offline_listen" -> return ok(OfflineVoice.listen(ctx, a.optString("language", "").ifBlank { Prefs.offlineVoice }, a.optInt("seconds", 8)))
            "offline_speak" -> return ok(OfflineVoice.speak(ctx, req(a, "text"), a.optString("language", "").ifBlank { Prefs.offlineVoice }))
            "save_password" -> return ok(PasswordVault.savePassword(ctx, req(a, "site"), a.optString("username"), req(a, "password")))
            "get_password" -> return ok(PasswordVault.getPassword(ctx, req(a, "site")))
            "list_passwords" -> return ok(PasswordVault.listPasswords(ctx))
            "delete_password" -> return ok(PasswordVault.deletePassword(ctx, req(a, "site")))
            // v1.4.0: family wake words
            "add_wake_word" -> return ok(com.jarvis.ai.core.FamilyWakeWords.add(req(a, "word"), req(a, "person")))
            "list_wake_words" -> return ok(com.jarvis.ai.core.FamilyWakeWords.listText())
            "remove_wake_word" -> return ok(com.jarvis.ai.core.FamilyWakeWords.remove(req(a, "word")))
            // v1.4.0: health tracking (on-device sensors + Health Connect onboarding)
            "health_status" -> {
                return suspendCancellableCoroutine { cont ->
                    HealthTrack.summary(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            "health_permissions" -> return ok(HealthTrack.openHealthConnectSettings(ctx))
            // v1.4.0: wellness tracker (sleep + hydration)
            "log_sleep" -> return ok(WellnessTracker.logSleep(req(a, "bed"), req(a, "wake")))
            "log_water" -> return ok(WellnessTracker.logWater(req(a, "amount")))
            "wellness_status" -> return ok(WellnessTracker.status())
            "schedule_task" -> return ok(Scheduler.scheduleReminder(ctx, req(a, "text"), req(a, "time"), a.optBoolean("daily", false)))
            "list_schedules" -> return ok(Scheduler.listAll())
            // v1.4.0: smart calendar sync
            "list_events" -> return ok(CalendarSync.listEvents(ctx, a.optString("when", "today")))
            "add_event" -> return ok(CalendarSync.addEvent(ctx, req(a, "title"), req(a, "start"), a.optInt("duration", 60), a.optString("description"), a.optString("location")))
            // v1.4.0: daily summary briefing
            "daily_briefing" -> {
                return suspendCancellableCoroutine { cont ->
                    DailyBriefing.briefing(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: meme auto-sort + focus (work-slacking) report
            "sort_memes" -> {
                return suspendCancellableCoroutine { cont ->
                    MemeSorter.sort(ctx, a.optString("folder", "memes"), a.optBoolean("dry_run", false)) { msg -> cont.resume(ok(msg)) }
                }
            }
            "focus_report" -> {
                return suspendCancellableCoroutine { cont ->
                    FocusWatch.report(ctx, a.optString("date", "today"), a.optString("work_start", "10:00"), a.optString("work_end", "18:00")) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: auto online/offline switch status
            "network_status" -> return ok(com.jarvis.ai.core.OfflineMode.statusText(ctx))
            // v1.4.0: Control Panel (Quick Settings) access
            "open_control_panel" -> return ok(ControlPanel.openPanel(acc))
            "toggle_setting" -> {
                return suspendCancellableCoroutine { cont ->
                    ControlPanel.toggle(ctx, acc, req(a, "setting"), a.optInt("level", -1)) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.0: wallpaper changer (background, home/lock/both) + automatic messaging + wake screen
            "set_wallpaper" -> {
                return suspendCancellableCoroutine { cont ->
                    WallpaperChanger.setWallpaper(ctx, a.optString("source", "random"), a.optString("screen", "both")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "schedule_message" -> return ok(Scheduler.scheduleMessage(ctx, req(a, "to"), req(a, "message"), req(a, "time"), a.optBoolean("daily", false)))
            "wake_screen" -> return ok(ControlPanel.wakeScreen(ctx))
            // v1.4.0: owner backend status (heartbeat check)
            "backend_status" -> {
                return suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.core.BackendClient.heartbeat(ctx, null) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.4.2: owner face check — selfie vs owner photo (Gemini Vision)
            "verify_owner" -> {
                return suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.core.OwnerFace.verify(ctx) { (_, msg) -> cont.resume(ok(msg)) }
                }
            }
            "save_owner_photo" -> {
                return suspendCancellableCoroutine { cont ->
                    com.jarvis.ai.core.OwnerFace.captureSelfie(ctx) { bytes ->
                        if (bytes == null) cont.resume(err("Camera khulte pareni — camera permission dao ba camera busy kina dekho."))
                        else if (com.jarvis.ai.core.OwnerFace.saveOwnerPhoto(ctx, bytes)) cont.resume(ok("✅ Owner photo save hoyeche — ekhon theke face check ei photo-r sathe milabe."))
                        else cont.resume(err("Owner photo save korte pareni."))
                    }
                }
            }
            "cancel_schedule" -> return ok(Scheduler.cancel(ctx, req(a, "id")))
            "create_routine" -> return ok(Scheduler.createRoutine(ctx, req(a, "name"), req(a, "trigger"), req(a, "action")))
            "list_routines" -> return ok(Scheduler.listAll())
            "delete_routine" -> return ok(Scheduler.cancel(ctx, req(a, "id")))
            "security_scan" -> return ok(SecurityScan.scan(ctx))
            "diagnostics" -> return ok(Diagnostics.report(ctx))
            "troubleshoot" -> return ok(Troubleshooter.diagnoseAndFix(ctx))
            "sync_upload" -> {
                return suspendCancellableCoroutine { cont -> SyncManager.upload(ctx, false) { msg -> cont.resume(ok(msg)) } }
            }
            "sync_download" -> {
                return suspendCancellableCoroutine { cont -> SyncManager.download(ctx, false) { msg -> cont.resume(ok(msg)) } }
            }
            "backup_preferences" -> {
                return suspendCancellableCoroutine { cont -> SyncManager.upload(ctx, true) { msg -> cont.resume(ok(msg)) } }
            }
            "restore_preferences" -> {
                return suspendCancellableCoroutine { cont -> SyncManager.download(ctx, true) { msg -> cont.resume(ok(msg)) } }
            }
            "session_handoff" -> {
                return suspendCancellableCoroutine { cont -> SyncManager.handoff(ctx) { msg -> cont.resume(ok(msg)) } }
            }
            "change_theme" -> {
                val hex = when (req(a, "color").lowercase()) {
                    "orange" -> "#FF7A1A"; "pink" -> "#EC4899"; "green" -> "#22C55E"; "purple" -> "#A78BFA"
                    else -> "#22D3EE"
                }
                Prefs.themeAccent = hex
                return ok("🎨 Theme ${req(a, "color")} kore dilam — orb-er rong ekhuni bodle geche, baki UI app restart-er por bodlabe.")
            }
            "resource_status" -> return ok(ResourceManager.report(ctx))
            "clean_cache" -> return ok("Cache clean — ${ResourceManager.cleanCache(ctx)}MB khali holo.")
            "predict_next" -> {
                val preds = AdaptiveLearning.predictNext()
                val hint = AdaptiveLearning.proactiveHint()
                return ok(buildString {
                    appendLine("🔮 Predictive AI — tomar habit theke:")
                    if (preds.isEmpty()) appendLine("- Ekhono kono strong pattern nei — koyekdin use korle ami tomar routine shikhe nebo.")
                    else preds.forEach { (tool, n) -> appendLine("- \"${AdaptiveLearning.toolToCommand(tool)}\" ($n bar ei somoy korecho)") }
                    hint?.let { appendLine("\n$it") }
                    appendLine("\nTop tools: ${AdaptiveLearning.topTools(3).joinToString(", ")}")
                })
            }
            "check_update" -> {
                return suspendCancellableCoroutine { cont -> UpdateChecker.check(ctx) { msg -> cont.resume(ok(msg)) } }
            }
            "check_models" -> {
                return suspendCancellableCoroutine { cont -> ModelUpdater.checkModels { msg -> cont.resume(ok(msg)) } }
            }
            "verify_integrity" -> return ok(IntegrityChain.verify())
            "api_call" -> {
                return suspendCancellableCoroutine { cont ->
                    ApiConnector.call(req(a, "method"), req(a, "url"), a.optString("headers", "{}"), a.optString("body", "")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "view_logs" -> {
                val startup = runCatching { File(App.instance.filesDir, "startup.log").readText().takeLast(2000) }.getOrDefault("(no startup log)")
                val crash = runCatching { File(App.instance.filesDir, "crash-last.txt").readText().take(2000) }.getOrDefault("(no crash recorded)")
                return ok("📋 Startup log (last):\n$startup\n\n💥 Last crash:\n$crash")
            }
            "self_heal" -> {
                val note = SelfHeal.onAppStart(ctx)
                return ok(note ?: "✅ Self-healing check: kono problem pelam na — crash history clean, memory thik ache.")
            }
            "build_bundle" -> {
                return suspendCancellableCoroutine { cont ->
                    ApkBuilder.buildBundle(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            "dashboard" -> {
                start(Intent(ctx, DashboardActivity::class.java))
                return ok("📊 Dashboard khullam — battery, memory, storage, mood, top tools, schedules, security — 5 second-e refresh hoy.")
            }
            "network_audit" -> return ok(NetworkAudit.audit(ctx))
            "export_memory" -> return ok(MemoryExport.export(ctx))
            "set_gesture" -> return ok(GestureMapper.set(req(a, "gesture"), req(a, "action")))
            "delegate_task" -> {
                return suspendCancellableCoroutine { cont ->
                    TaskDelegator.delegate(ctx, req(a, "task")) { msg -> cont.resume(ok(msg)) }
                }
            }
            "fix_build" -> {
                return suspendCancellableCoroutine { cont ->
                    ApkBuilder.selfCorrect(ctx) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.9.8: Python run on the paired PC + Gradle/Kotlin self-healing build
            "python_run" -> {
                val code = a.optString("code")
                if (code.isBlank()) return err("python_run korte Python code lagbe — code dao, jemon: print('hello'). Phone-e Python runtime nei — code PC-te run hobe.")
                return suspendCancellableCoroutine { cont ->
                    PythonRunner.runCode(ctx, code) { msg -> cont.resume(ok(msg)) }
                }
            }
            "gradle_build" -> {
                val repo = a.optString("repo")
                if (repo.isBlank() || !repo.contains("/")) return err("gradle_build korte repo lagbe — owner/repo akare dao, jemon dbibi698-commits/my-app.")
                val gradleKts = a.optString("gradle_kts")
                val kotlinCode = a.optString("kotlin_code")
                val appName = a.optString("app_name").ifBlank { "MyApp" }
                val pkg = a.optString("package_name")
                return suspendCancellableCoroutine { cont ->
                    if (gradleKts.isBlank() && kotlinCode.isBlank()) {
                        GradleBuildRunner.buildDefaultProject(ctx, repo, appName, pkg) { msg -> cont.resume(ok(msg)) }
                    } else {
                        val files = mutableMapOf<String, String>()
                        if (kotlinCode.isNotBlank()) {
                            val pkgPath = pkg.ifBlank { "com.example.${appName.lowercase().filter { it.isLetterOrDigit() }.ifBlank { "app" }}" }.replace('.', '/')
                            files["app/src/main/java/$pkgPath/MainActivity.kt"] = kotlinCode
                        }
                        GradleBuildRunner.buildProject(ctx, repo, gradleKts, files) { msg -> cont.resume(ok(msg)) }
                    }
                }
            }
            // v1.9.8: Software Builder — big software via the paired PC (Mark-LVII builds + runs it).
            "software_build" -> {
                val spec = a.optString("spec")
                val kind = a.optString("kind").ifBlank { "tool" }
                if (spec.isBlank()) return err("software_build korte spec lagbe — ki banate chao bolo, jemon: 'ekta dashboard banao'.")
                return suspendCancellableCoroutine { cont ->
                    SoftwareBuildRunner.sendBuild(ctx, kind, spec) { msg -> cont.resume(ok(msg)) }
                }
            }
            // v1.9.8: 6-copy A4 photo sheet — one-shot pipeline (basic bg remove + border + sheet PNG).
            "photo_6copy_a4" -> {
                val uri = resolveMediaUri(a, video = false)
                    ?: return err("Photo pelam na — age gallery-te ekta photo rakho, ba file dao. Tarpor 'ei photo-ta 6 copy A4 kore dao' bolo.")
                val parsed = PhotoSheetCommand.parse(a.optString("command"))
                val topText = a.optString("top_text").ifBlank { null } ?: parsed?.topText
                val sizeName = a.optString("size").ifBlank { parsed?.sizeName ?: "" }
                val borderPx = if (a.has("border_width")) a.optInt("border_width", PhotoSheetLayout.DEFAULT_BORDER_PX) else PhotoSheetLayout.DEFAULT_BORDER_PX
                val borderColor = when (a.optString("border_color").trim().lowercase()) {
                    "black" -> android.graphics.Color.BLACK
                    "blue" -> android.graphics.Color.BLUE
                    "red" -> android.graphics.Color.RED
                    else -> android.graphics.Color.WHITE
                }
                return suspendCancellableCoroutine { cont ->
                    Thread {
                        val msg = runCatching {
                            val bmp = PhotoEditor.readBitmap(ctx, uri) ?: return@runCatching "Photo porte parlam na."
                            val (cut, note) = PhotoEditor.removeBackgroundBasic(bmp)
                            val size = if (sizeName.isNotBlank()) PhotoSheetLayout.sizeByName(sizeName) else PhotoSheetLayout.SIZES[0]
                            val layout = PhotoSheetLayout.layout(size, borderPx, PhotoSheetLayout.DEFAULT_COPIES, topText)
                            val sheet = PhotoEditor.composeA4Sheet(cut, layout, borderColor)
                            val name = "jarvis-sheet-${System.currentTimeMillis()}.png"
                            val saved = PhotoEditor.savePngToDownloads(ctx, sheet, name)
                            if (saved == null) "❌ Sheet save holo na — storage permission dekho."
                            else "✅ 6-copy A4 sheet ready! A4 2480×3508 px (300 DPI), 6 copy × ${size.wPx}×${size.hPx} px (${size.name}) + border, top line: ${topText ?: "(khali)"}.\n$note\n📁 Downloads/JarvisAI/$name — Photo Editor theke Share / Print korte parbe."
                        }.getOrElse { "❌ Sheet banate parlam na: ${it.message}" }
                        cont.resume(ok(msg))
                    }.start()
                }
            }
            // v1.9.9: file edit — two-step (diff preview first, confirm=true saves).
            "edit_file" -> {
                val path = req(a, "path")
                val oldText = req(a, "old_text")
                val newText = req(a, "new_text")
                val repo = a.optString("repo")
                val errPath = FileEditLogic.validatePath(path)
                if (errPath != null) return err(errPath)
                if (repo.isNotBlank()) {
                    val errRepo = FileEditLogic.validateRepo(repo)
                    if (errRepo != null) return err(errRepo)
                    if (Prefs.githubToken.isBlank()) return err("GitHub token lagbe — Settings > Hosting / Publish-e GitHub token field-e token bosao.")
                    val current = RepoManager.readRepoFile(repo, path)
                        ?: return err("Repo file pelam na: $repo/$path — path-ta thik ache kina dekho.")
                    val edited = FileEditLogic.applyEdit(current, oldText, newText)
                        ?: return err("'$oldText' pelam na ba ekadhik bar ache — aro specific kore dao (diff preview dekhte 'confirm' chara abar chesta koro).")
                    if (!a.optBoolean("confirm", false)) {
                        return ok("📝 DIFF PREVIEW ($repo/$path) — save korte 'confirm=true' diye abar bolo:\n" + FileEditLogic.diffPreview(current, edited))
                    }
                    val saved = RepoManager.updateRepoFile(repo, path, edited)
                    return ok(saved)
                }
                val f = File(workspace, path)
                if (!f.exists()) return err("File pelam na: workspace/$path — age save_file diye file-ta banao.")
                val current = runCatching { f.readText() }.getOrNull() ?: return err("File-ta porte parlam na: $path")
                val edited = FileEditLogic.applyEdit(current, oldText, newText)
                    ?: return err("'$oldText' pelam na ba ekadhik bar ache — aro specific kore dao.")
                if (!a.optBoolean("confirm", false)) {
                    return ok("📝 DIFF PREVIEW (workspace/$path) — save korte 'confirm=true' diye abar bolo:\n" + FileEditLogic.diffPreview(current, edited))
                }
                runCatching { f.writeText(edited) }.onFailure { return err("Save holo na: ${it.message}") }
                return ok("✅ Saved workspace/$path — '${oldText.take(40)}' → '${newText.take(40)}'.")
            }
            // v1.9.9: mode switch — persistent, actually changes reply style + TTS tone.
            "set_mode" -> {
                val mode = req(a, "mode").lowercase().trim()
                if (!ReplyModes.isValid(mode)) return err("Mode-ta bujhlam na — normal, girlfriend, comedy, ba boss bolo.")
                Prefs.mode = mode
                return ok("Mode: ${ReplyModes.label(mode)} ${ReplyModes.emoji(mode)} — ${ReplyModes.description(mode)}")
            }
            // v1.9.9: automatic tasks.
            "create_task" -> {
                val parsed = AutoTasks.parseTaskCommand(req(a, "time") + " " + req(a, "text"), System.currentTimeMillis())
                    ?: AutoTasks.parseTaskCommand(req(a, "text") + " " + req(a, "time"), System.currentTimeMillis())
                    ?: return err("Task-er somoy bujhlam na — 'in 30 minutes', '18:30', 'tomorrow 9:00', 'protidin sokal 8-tay' erokom bolo.")
                val task = AutoTasks.Task(
                    id = "task-${System.currentTimeMillis()}",
                    action = parsed.action, kind = parsed.kind, dayOfWeek = parsed.dayOfWeek,
                    hour = parsed.hour, minute = parsed.minute,
                    target = AutoTasks.routeTarget(parsed.action),
                    needsInternet = AutoTasks.needsInternet(parsed.action),
                    nextRunAt = parsed.nextRunAt, createdAt = System.currentTimeMillis()
                )
                Prefs.autoTasksJson = AutoTasks.serialize(AutoTasks.deserialize(Prefs.autoTasksJson) + task)
                Scheduler.scheduleAutoTask(ctx, task)
                val queueNote = AutoTasks.queueReason(task, PcRelay.isPaired(), !OfflineMode.isOffline(ctx))
                return ok("✅ Task set: '${task.action}' — ${AutoTasks.scheduleText(task)}. " +
                    (queueNote ?: "Somoy hole phone nije theke complete korbe (PC off thakleo phone-side task cholbe).") +
                    " Tasks screen-e live status dekhte parbe.")
            }
            "list_tasks" -> {
                val tasks = AutoTasks.deserialize(Prefs.autoTasksJson)
                if (tasks.isEmpty()) return ok("Kono automatic task nei — 'protidin sokal 8-tay amake weather janio' bole ekta banao.")
                return ok(tasks.joinToString("\n") { t -> "[${t.id}] ${AutoTasks.statusLine(t)} — '${t.action}'" })
            }
            "cancel_task" -> {
                val id = req(a, "id")
                val tasks = AutoTasks.deserialize(Prefs.autoTasksJson)
                if (tasks.none { it.id == id }) return err("Oi task id-ta pelam na: $id — list_tasks diye id dekho.")
                Prefs.autoTasksJson = AutoTasks.serialize(tasks.filter { it.id != id })
                Scheduler.cancelAutoTask(ctx, id)
                return ok("✅ Task cancel kore dilam: $id")
            }
            // v1.9.9: YouTube agent — playback needs NO key; Like/Comment need the user's OAuth token.
            "youtube_search" -> {
                val q = req(a, "query")
                start(Intent(ctx, com.jarvis.ai.ui.VideoPlayerActivity::class.java).putExtra("query", q))
                return ok("YouTube-e '$q' khulchi — Jarvis-er nijer Video screen-e cholbe (kono key lage na).")
            }
            "youtube_open" -> {
                val vid = YouTubeLogic.extractVideoId(a.optString("video_id"))
                val query = a.optString("query")
                if (a.optBoolean("in_app", true)) {
                    val i = Intent(ctx, com.jarvis.ai.ui.VideoPlayerActivity::class.java).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                    if (vid != null) i.putExtra("video_id", vid) else if (query.isNotBlank()) i.putExtra("query", query) else return err("Video id ba search query dao.")
                    start(i)
                    return ok("Jarvis-er Video screen-e khulchi${if (vid != null) " — video $vid" else " — '$query' search"}.")
                }
                val url = when {
                    vid != null -> YouTubeLogic.watchUrl(vid)
                    query.isNotBlank() -> YouTubeLogic.searchUrl(query)
                    else -> return err("Video id ba search query dao.")
                }
                start(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                return ok("YouTube app-e khulchi: $url")
            }
            "youtube_play" -> {
                val vid = YouTubeLogic.extractVideoId(a.optString("video_id"))
                val query = a.optString("query")
                val i = Intent(ctx, com.jarvis.ai.ui.VideoPlayerActivity::class.java).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                if (vid != null) i.putExtra("video_id", vid)
                else if (query.isNotBlank()) i.putExtra("query", query)
                else return err("Video id ba search query dao.")
                start(i)
                return ok("▶️ Video chalacchi — Jarvis-er nijer Video screen-e${if (vid != null) " ($vid)" else " ('$query' search-er prothom video)"}.")
            }
            "youtube_like" -> {
                val vid = YouTubeLogic.extractVideoId(req(a, "video_id")) ?: return err("Video id-ta bujhlam na — YouTube link ba 11-char id dao.")
                val blocked = YouTubeLogic.likeBlockedReason(Prefs.youtubeToken.isNotBlank())
                if (blocked != null) return err(blocked)
                return suspendCancellableCoroutine { cont ->
                    Thread {
                        val msg = runCatching {
                            val conn = (java.net.URL(YouTubeLogic.likeEndpoint(vid)).openConnection() as java.net.HttpURLConnection).apply {
                                requestMethod = "POST"; doOutput = true
                                setRequestProperty("Authorization", "Bearer ${Prefs.youtubeToken}")
                                setRequestProperty("Content-Length", "0")
                                connectTimeout = 15000; readTimeout = 15000
                            }
                            val code = conn.responseCode
                            if (code in 200..299) "👍 Like dilam video-ta ($vid) — YouTube-e count hoyeche."
                            else if (code == 401) "❌ YouTube token EXPIRED/invalid (HTTP 401) — Settings > YouTube-e notun kore login koro, tarpor abar bolo."
                            else "❌ Like dite parlam na (YouTube HTTP $code) — token/login check koro."
                        }.getOrElse { "❌ Like dite parlam na: ${it.message}" }
                        cont.resume(ok(msg))
                    }.start()
                }
            }
            "youtube_comment" -> {
                val vid = YouTubeLogic.extractVideoId(req(a, "video_id")) ?: return err("Video id-ta bujhlam na — YouTube link ba 11-char id dao.")
                val text = req(a, "text")
                val blocked = YouTubeLogic.likeBlockedReason(Prefs.youtubeToken.isNotBlank())
                if (blocked != null) return err(blocked)
                return suspendCancellableCoroutine { cont ->
                    Thread {
                        val msg = runCatching {
                            val body = JSONObject().put("snippet", JSONObject()
                                .put("videoId", vid)
                                .put("topLevelComment", JSONObject().put("snippet", JSONObject().put("textOriginal", text)))).toString()
                            val conn = (java.net.URL(YouTubeLogic.commentEndpoint()).openConnection() as java.net.HttpURLConnection).apply {
                                requestMethod = "POST"; doOutput = true
                                setRequestProperty("Authorization", "Bearer ${Prefs.youtubeToken}")
                                setRequestProperty("Content-Type", "application/json")
                                connectTimeout = 15000; readTimeout = 15000
                            }
                            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
                            val code = conn.responseCode
                            if (code in 200..299) "💬 Comment dilam video-ta ($vid): \"$text\""
                            else if (code == 401) "❌ YouTube token EXPIRED/invalid (HTTP 401) — Settings > YouTube-e notun kore login koro, tarpor abar bolo."
                            else "❌ Comment dite parlam na (YouTube HTTP $code) — token/login check koro."
                        }.getOrElse { "❌ Comment dite parlam na: ${it.message}" }
                        cont.resume(ok(msg))
                    }.start()
                }
            }
            "keep_alive" -> {
                val pm = ctx.getSystemService(PowerManager::class.java)
                val ignored = pm.isIgnoringBatteryOptimizations(ctx.packageName)
                return if (ignored) ok("✅ Jarvis battery optimization theke exempted — background-e choltei thakbe, mic-o sobsomoy cholbe (hotword listener error hole nijei restart hoy).")
                else {
                    start(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:" + ctx.packageName)))
                    ok("🔋 Battery optimization exemption-er screen khullam — 'Allow' chapo, tahole Android Jarvis-ke background-e marbe na, ar mic sobsomoy cholbe.")
                }
            }
        }
        return err("Unknown tool $name")
    }

    // ---------------- helpers ----------------
    private fun speaker(on: Boolean) {
        val am = ctx.getSystemService(AudioManager::class.java)
        if (Build.VERSION.SDK_INT >= 31) {
            if (on) am.availableCommunicationDevices.firstOrNull { it.type == android.media.AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }?.let { am.setCommunicationDevice(it) }
            else am.clearCommunicationDevice()
        } else @Suppress("DEPRECATION") { am.isSpeakerphoneOn = on }
    }

    private fun resolveNumber(to: String): String? {
        val digits = to.filter { it.isDigit() || it == '+' }
        if (digits.length >= 6) return digits
        return searchContacts(to).firstOrNull()?.second
    }

    // v1.7.1: path resolve — absolute path, workspace/<name>, ba Downloads/JarvisAI/<name>
    private fun resolveFile(path: String): java.io.File? {
        val p = path.trim()
        if (p.isEmpty()) return null
        val abs = java.io.File(p)
        if (abs.isAbsolute && abs.exists()) return abs
        val w = java.io.File(workspace, p.removePrefix("workspace/"))
        if (w.exists()) return w
        val dl = java.io.File(android.os.Environment.getExternalStoragePublicDirectory(android.os.Environment.DIRECTORY_DOWNLOADS), "JarvisAI/" + p.substringAfterLast('/'))
        if (dl.exists()) return dl
        return null
    }

    fun searchContacts(name: String): List<Pair<String, String>> {
        val out = mutableListOf<Pair<String, String>>()
        ctx.contentResolver.query(ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
            arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER),
            "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?", arrayOf("%$name%"), null)?.use { c ->
            while (c.moveToNext() && out.size < 10) out.add(c.getString(0) to c.getString(1).replace(" ", ""))
        }
        return out.distinctBy { it.second }
    }

    private fun galleryUris(video: Boolean, limit: Int): List<Uri> {
        val base = if (video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI else MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        val out = mutableListOf<Uri>()
        ctx.contentResolver.query(base, arrayOf(MediaStore.MediaColumns._ID), null, null, "${MediaStore.MediaColumns.DATE_ADDED} DESC")?.use { c ->
            while (c.moveToNext() && out.size < limit) out.add(ContentUris.withAppendedId(base, c.getLong(0)))
        }
        return out
    }

    private fun galleryList(video: Boolean, limit: Int): List<String> {
        val base = if (video) MediaStore.Video.Media.EXTERNAL_CONTENT_URI else MediaStore.Images.Media.EXTERNAL_CONTENT_URI
        val out = mutableListOf<String>()
        ctx.contentResolver.query(base, arrayOf(MediaStore.MediaColumns.DISPLAY_NAME, MediaStore.MediaColumns.DATE_ADDED, MediaStore.MediaColumns.SIZE),
            null, null, "${MediaStore.MediaColumns.DATE_ADDED} DESC")?.use { c ->
            var i = 0
            while (c.moveToNext() && i < limit) {
                out.add("#$i ${c.getString(0)} ${SimpleDateFormat("dd MMM HH:mm", Locale.ENGLISH).format(Date(c.getLong(1) * 1000))} ${c.getLong(2) / 1024}KB"); i++
            }
        }
        return out
    }

    private fun copyToDownloads(f: File, rel: String): Uri? {
        if (Build.VERSION.SDK_INT < 29) {
            val d = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS), "JarvisAI/$rel")
            d.parentFile?.mkdirs(); f.copyTo(d, true); return Uri.fromFile(d)
        }
        val cv = ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, f.name)
            put(MediaStore.MediaColumns.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/JarvisAI/" + (File(rel).parent ?: ""))
        }
        val uri = ctx.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, cv) ?: return null
        ctx.contentResolver.openOutputStream(uri)?.use { o -> f.inputStream().use { it.copyTo(o) } }
        return uri
    }

    fun shareUri(f: File): Uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", f)

    /** v1.3.6: resolve a media file — workspace filename if given, else newest gallery item. */
    private fun resolveMediaUri(a: JSONObject, video: Boolean): Uri? {
        val file = a.optString("file").trim()
        if (file.isNotBlank()) {
            val f = File(workspace, file.trimStart('/'))
            if (f.exists()) return shareUri(f)
        }
        val uris = galleryUris(video, a.optInt("index", 0) + 1)
        return uris.getOrNull(a.optInt("index", 0))
    }

    /** v1.3.6: save a PNG to Gallery > Pictures > JarvisAI. */
    private fun saveImageToGallery(ctx: Context, name: String, png: ByteArray) {
        if (Build.VERSION.SDK_INT >= 29) {
            val values = ContentValues().apply {
                put(MediaStore.Images.Media.DISPLAY_NAME, name)
                put(MediaStore.Images.Media.MIME_TYPE, "image/png")
                put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/JarvisAI")
                put(MediaStore.Images.Media.IS_PENDING, 1)
            }
            val uri = ctx.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)!!
            ctx.contentResolver.openOutputStream(uri)?.use { it.write(png) }
            values.clear(); values.put(MediaStore.Images.Media.IS_PENDING, 0)
            ctx.contentResolver.update(uri, values, null, null)
        } else {
            val dir = File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), "JarvisAI").apply { mkdirs() }
            File(dir, name).writeBytes(png)
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private suspend fun runJs(code: String): ToolResult {
        val wv = WebView(ctx); wv.settings.javaScriptEnabled = true
        val wrapped = """(function(){var __l=[];var console={log:function(){__l.push(Array.prototype.slice.call(arguments).map(String).join(' '))},error:function(){__l.push('ERR '+Array.prototype.slice.call(arguments).join(' '))}};
            try{var __r=(function(){ $code })();return JSON.stringify({result:String(__r),logs:__l});}catch(e){return JSON.stringify({error:String(e),logs:__l});}})()"""
        val r = withTimeoutOrNull(10000) {
            suspendCancellableCoroutine<String> { c -> wv.evaluateJavascript(wrapped) { if (c.isActive) c.resume(it ?: "null") } }
        }
        wv.destroy()
        return ToolResult(JSONObject().put("output", r ?: "timeout"))
    }
}
