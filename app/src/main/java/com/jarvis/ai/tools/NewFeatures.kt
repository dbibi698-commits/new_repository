package com.jarvis.ai.tools

import android.app.NotificationManager
import android.app.usage.UsageStatsManager
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMuxer
import android.media.MediaPlayer
import android.media.MediaRecorder
import android.media.RingtoneManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.CallLog
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.telephony.SmsManager
import android.telephony.TelephonyManager
import com.jarvis.ai.core.BackgroundWorker
import com.jarvis.ai.core.FamilyWakeWords
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.service.LockHelper
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.security.MessageDigest
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.math.abs
import kotlin.math.sin

/**
 * v1.9.1: the 24 NEW features from the 250-feature mapping — the feasible ones,
 * built as real tools. Honest limits are stated in each function's reply:
 * call recording can only capture the owner's side (Android 16 blocks
 * VOICE_CALL audio for third-party apps), drone needs a Tello on the same
 * Wi-Fi, image generation needs a Gemini key, song maker is lyrics + a
 * generated melody (no human singer). Face Unlock + App Lock by Fingerprint
 * are deliberately NOT here — both were removed at the user's request because
 * they crashed the vivo.
 */
object NewFeatures {

    // ---------------- Whisper Mode (#7) ----------------
    /** Low-voice reply: slow + soft phone TTS. Live Gemini voice follows media volume. */
    object WhisperMode {
        fun set(enabled: Boolean): String {
            Prefs.whisperMode = enabled
            return if (enabled) "🤫 Whisper Mode ON — ami ekhon aste, dheere bolbo (chat reply). Live voice-er volume media volume diye komao."
            else "🔊 Whisper Mode OFF — normal voice-e fire elam."
        }

        /** TTS params for MainActivity.speakTts: (rate, pitch, volume 0..1). */
        fun ttsParams(): Triple<Float, Float, Float> =
            if (Prefs.whisperMode) Triple(0.85f, 0.7f, 0.25f) else Triple(1.0f, 1.0f, 1.0f)
    }

    // ---------------- Multi-User Voice Recognition (#9) ----------------
    /**
     * Voice profiles on top of the existing family wake-word system: each person
     * gets a wake phrase ("ami Rahim" -> Rahim). Honest limit: this matches the
     * SPOKEN phrase, not a biometric voiceprint — Android gives no speaker-ID API.
     */
    object VoiceProfiles {
        fun add(name: String, phrase: String): String {
            if (name.isBlank() || phrase.isBlank()) return "Naam ar phrase dao — jemon add_voice_profile name=Rahim phrase='ami Rahim'."
            return FamilyWakeWords.add(phrase.trim().lowercase(), name.trim())
        }

        fun list(): String = FamilyWakeWords.listText()

        fun match(text: String): String? {
            val person = FamilyWakeWords.matchPerson(text) ?: return null
            Prefs.lastSpeaker = person
            return person
        }
    }

    // ---------------- Call Recording (#23) ----------------
    /**
     * Records the OWNER's side of a call (mic). Android 16 blocks VOICE_CALL
     * audio for third-party apps, so the other side cannot be captured — the
     * reply says this plainly. Requires an active call + RECORD_AUDIO.
     */
    object CallRecorder {
        private var recorder: MediaRecorder? = null
        private var outFile: File? = null

        fun start(ctx: Context): String {
            if (recorder != null) return "Call recording age thekei cholche: ${outFile?.name}"
            val tm = ctx.getSystemService(TelephonyManager::class.java)
            if (tm?.callState != TelephonyManager.CALL_STATE_OFFHOOK) {
                return "Call recording: ekhon kono call cholche na. Call dhore tarpor 'record_call start' bolo. (Sotyi kotha: Android 16-e sudhu tomar dik-er audio record hoy — opor dik-er audio kono app nite pare na.)"
            }
            val dir = File(ctx.getExternalFilesDir(null), "recordings").apply { mkdirs() }
            val file = File(dir, "call-${SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ENGLISH).format(Date())}.m4a")
            return runCatching {
                val mr = if (Build.VERSION.SDK_INT >= 31) MediaRecorder(ctx) else @Suppress("DEPRECATION") MediaRecorder()
                mr.setAudioSource(MediaRecorder.AudioSource.MIC)
                mr.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4)
                mr.setAudioEncoder(MediaRecorder.AudioEncoder.AAC)
                mr.setOutputFile(file.absolutePath)
                mr.prepare()
                mr.start()
                recorder = mr; outFile = file
                "🎙️ Call recording shuru — sudhu tomar dik-er audio record hocche (Android 16-e opor dik-er audio neoa jay na). Stop korte 'record_call stop' bolo."
            }.getOrElse { "Call recording shuru korte parlam na: ${it.message} (mic permission ache kina dekho)." }
        }

        fun stop(): String {
            val mr = recorder ?: return "Kono call recording cholche na."
            return runCatching {
                mr.stop(); mr.release(); recorder = null
                "⏹️ Call recording thamlo: ${outFile?.name} (${outFile?.length()?.let { it / 1024 } ?: 0} KB) — recordings folder-e ache."
            }.getOrElse {
                runCatching { mr.release() }
                recorder = null
                "Recording thamate giye problem: ${it.message}"
            }
        }
    }

    // ---------------- Missed Call Summary (#27) ----------------
    object MissedCalls {
        fun summary(ctx: Context): String {
            val rows = ArrayList<String>()
            return runCatching {
                val c = ctx.contentResolver.query(
                    CallLog.Calls.CONTENT_URI,
                    arrayOf(CallLog.Calls.NUMBER, CallLog.Calls.CACHED_NAME, CallLog.Calls.DATE),
                    "${CallLog.Calls.TYPE} = ${CallLog.Calls.MISSED_TYPE}",
                    null, "${CallLog.Calls.DATE} DESC"
                ) ?: return "Call log khulte parlam na."
                c.use {
                    var n = 0
                    while (it.moveToNext() && n < 10) {
                        val num = it.getString(0) ?: "unknown"
                        val name = it.getString(1) ?: num
                        val whenStr = SimpleDateFormat("dd MMM h:mm a", Locale.ENGLISH).format(Date(it.getLong(2)))
                        rows += "• $name ($num) — $whenStr"
                        n++
                    }
                }
                if (rows.isEmpty()) "📵 Kono missed call nei — shob dhora hoyeche. 👏"
                else "📵 Missed calls (${rows.size}ta, shesh 10ta):\n" + rows.joinToString("\n")
            }.getOrElse {
                if (it is SecurityException) "Missed call dekhte READ_CALL_LOG permission lagbe — Jarvis Settings > Permissions theke dao."
                else "Missed call summary banate parlam na: ${it.message}"
            }
        }
    }

    // ---------------- Spam Call Warning (#28) ----------------
    object SpamGuard {
        private fun blocklist(): MutableSet<String> = runCatching {
            val a = JSONArray(Prefs.spamBlocklistJson)
            (0 until a.length()).map { a.optString(it) }.toMutableSet()
        }.getOrDefault(mutableSetOf())

        private fun save(list: Set<String>) {
            Prefs.spamBlocklistJson = JSONArray(list.toList()).toString()
        }

        private fun norm(num: String) = num.filter { it.isDigit() }.takeLast(10)

        fun block(number: String): String {
            if (number.filter { it.isDigit() }.length < 6) return "Number dao — jemon block_number number=017XXXXXXXX."
            val set = blocklist()
            return if (set.add(norm(number))) {
                save(set)
                "🚫 $number blocklist-e dilam — ei number theke call ele ami sotorko korbo."
            } else "Ei number-ta age thekei blocklist-e ache."
        }

        fun check(ctx: Context, number: String): String {
            if (number.isBlank()) {
                val list = blocklist()
                return if (list.isEmpty()) "Blocklist khali — kono number block kora nei. Block korte 'block_number number=...' bolo."
                else "🚫 Blocklist (${list.size}ta):\n" + list.joinToString("\n") { "• $it" }
            }
            val n = norm(number)
            if (blocklist().contains(n)) return "🚫 $number — BLOCKLIST-e ache! Dhorar age bhalo kore bhabo, eta spam hote pare."
            val inContacts = runCatching {
                ctx.contentResolver.query(
                    ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                    arrayOf(ContactsContract.CommonDataKinds.Phone.NUMBER),
                    null, null, null
                )?.use { c ->
                    while (c.moveToNext()) {
                        if (norm(c.getString(0) ?: "") == n) return@runCatching true
                    }
                    false
                } ?: false
            }.getOrDefault(false)
            return if (inContacts) "✅ $number — tomar contacts-e ache, spam mone hocche na."
            else "⚠️ $number — contacts-e NEI, ar blocklist-eo nei. Ochena number — dhorar age sotorko thako. Block korte 'block_number number=$number' bolo."
        }
    }

    // ---------------- App Usage Automation (#39) + Kid Limits (#223) ----------------
    object UsageAutomation {
        data class Rule(val minutes: Int, val action: String, val label: String)

        fun rules(): Map<String, Rule> = runCatching {
            val o = JSONObject(Prefs.usageRulesJson)
            val map = mutableMapOf<String, Rule>()
            o.keys().forEach { pkg ->
                val r = o.optJSONObject(pkg) ?: return@forEach
                map[pkg] = Rule(r.optInt("minutes", 60), r.optString("action", "notify"), r.optString("label", pkg))
            }
            map
        }.getOrDefault(emptyMap())

        private fun saveRules(map: Map<String, Rule>) {
            val o = JSONObject()
            map.forEach { (pkg, r) -> o.put(pkg, JSONObject().put("minutes", r.minutes).put("action", r.action).put("label", r.label)) }
            Prefs.usageRulesJson = o.toString()
        }

        fun hasPermission(ctx: Context): Boolean = FocusWatch.hasPermission(ctx)

        fun usageTodayMin(ctx: Context, pkg: String): Long {
            val usm = ctx.getSystemService(UsageStatsManager::class.java) ?: return -1
            val cal = java.util.Calendar.getInstance().apply {
                set(java.util.Calendar.HOUR_OF_DAY, 0); set(java.util.Calendar.MINUTE, 0)
                set(java.util.Calendar.SECOND, 0); set(java.util.Calendar.MILLISECOND, 0)
            }
            val stats = usm.queryUsageStats(UsageStatsManager.INTERVAL_DAILY, cal.timeInMillis, System.currentTimeMillis())
            return (stats?.firstOrNull { it.packageName == pkg }?.totalTimeInForeground ?: 0L) / 60000
        }

        fun report(ctx: Context, appName: String?): String {
            if (!hasPermission(ctx)) {
                FocusWatch.openUsageSettings(ctx)
                return "Usage access ON nei — Settings khule dilam: Apps > Special app access > Usage access > JARVIS NOVA → Allow koro, tarpor abar bolo."
            }
            val apps = if (appName.isNullOrBlank()) {
                rules().keys.mapNotNull { pkg -> AppFinder.find(ctx, pkg)?.let { pkg to it.label } }
            } else {
                val app = AppFinder.find(ctx, appName) ?: return "'$appName' naam-e kono app pelam na."
                listOf(app.pkg to app.label)
            }
            if (apps.isEmpty()) return "Kono app usage rule set kora nei — 'set_usage_rule app=YouTube minutes=30' diye rule banao."
            val sb = StringBuilder("📊 Aajker app usage:\n")
            apps.forEach { (pkg, label) ->
                val mins = usageTodayMin(ctx, pkg)
                val rule = rules()[pkg]
                sb.append("• $label — ${if (mins < 0) "?" else "${mins}m"}")
                if (rule != null) sb.append(" (limit ${rule.minutes}m ${if (mins >= rule.minutes) "⛔ LIMIT CROSS!" else ""})")
                sb.append("\n")
            }
            return sb.toString().trim()
        }

        fun setRule(ctx: Context, appName: String, minutes: Int, action: String): String {
            if (minutes <= 0) return "Minute dao — jemon set_usage_rule app=YouTube minutes=30."
            val app = AppFinder.find(ctx, appName) ?: return "'$appName' naam-e kono app pelam na."
            val map = rules().toMutableMap()
            map[app.pkg] = Rule(minutes, if (action == "lock") "lock" else "notify", app.label)
            saveRules(map)
            return "⏱️ Rule set: ${app.label} — ${minutes} min hole ${if (action == "lock") "lock screen dekhabe (kids limit)" else "notification dibo"}. Jarvis chollei check hobe (app khulle / report chaile)."
        }

        /** Checks every rule; notifies (and locks for kid limits). Called when Jarvis runs. */
        fun checkRules(ctx: Context): String {
            if (!hasPermission(ctx)) return ""
            val map = rules()
            if (map.isEmpty()) return ""
            val hit = ArrayList<String>()
            map.forEach { (pkg, rule) ->
                val mins = usageTodayMin(ctx, pkg)
                if (mins >= rule.minutes) {
                    hit += "${rule.label} — ${mins}m (limit ${rule.minutes}m)"
                    BackgroundWorker.notifyDone(ctx, "⏱️ App limit: ${rule.label}", "${rule.label} ${mins} min khola hoyeche (limit ${rule.minutes}m).")
                    if (rule.action == "lock") {
                        runCatching {
                            ctx.startActivity(
                                Intent(ctx, com.jarvis.ai.ui.AppLockOverlayActivity::class.java)
                                    .putExtra("app", rule.label).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            )
                        }
                    }
                }
            }
            return if (hit.isEmpty()) "" else hit.joinToString("\n")
        }
    }

    // ---------------- Duplicate Photo Remover (#64) ----------------
    object DuplicatePhotos {
        data class Group(val key: String, val uris: List<Uri>, val names: List<String>, val size: Long)

        private fun md5Head(ctx: Context, uri: Uri): String? = runCatching {
            val md = MessageDigest.getInstance("MD5")
            ctx.contentResolver.openInputStream(uri)?.use { ins ->
                val buf = ByteArray(262144)
                val n = ins.read(buf)
                if (n > 0) md.update(buf, 0, n)
            }
            md.digest().joinToString("") { "%02x".format(it) }
        }.getOrNull()

        fun find(ctx: Context): List<Group> {
            val byKey = LinkedHashMap<String, MutableList<Triple<Uri, String, Long>>>()
            val c = ctx.contentResolver.query(
                MediaStore.Images.Media.EXTERNAL_CONTENT_URI,
                arrayOf(MediaStore.Images.Media._ID, MediaStore.Images.Media.SIZE, MediaStore.Images.Media.DISPLAY_NAME),
                null, null, null
            ) ?: return emptyList()
            c.use {
                val idI = it.getColumnIndexOrThrow(MediaStore.Images.Media._ID)
                val sizeI = it.getColumnIndexOrThrow(MediaStore.Images.Media.SIZE)
                val nameI = it.getColumnIndexOrThrow(MediaStore.Images.Media.DISPLAY_NAME)
                while (it.moveToNext()) {
                    val id = it.getLong(idI)
                    val size = it.getLong(sizeI)
                    val name = it.getString(nameI) ?: "photo"
                    val uri = ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, id)
                    val hash = md5Head(ctx, uri) ?: continue
                    byKey.getOrPut("$size:$hash") { mutableListOf() } += Triple(uri, name, size)
                }
            }
            return byKey.values.filter { it.size > 1 }.map {
                Group("${it[0].third}:${it.size}", it.map { t -> t.first }, it.map { t -> t.second }, it[0].third)
            }
        }

        fun findText(ctx: Context): String {
            val groups = runCatching { find(ctx) }.getOrElse { return "Duplicate photo khujte parlam na: ${it.message}" }
            if (groups.isEmpty()) return "✅ Kono duplicate photo pelam na — gallery clean!"
            val total = groups.sumOf { it.uris.size - 1 }
            val sb = StringBuilder("🖼️ Duplicate photo: ${groups.size}ta group, $total-ta extra copy:\n")
            groups.take(10).forEach { g ->
                sb.append("• ${g.names.first()} — ${g.uris.size}ta copy (${g.size / 1024} KB each)\n")
            }
            sb.append("Delete korte 'delete_duplicate_photos confirm=true' bolo (prothom copy-ta thakbe).")
            return sb.toString().trim()
        }

        fun delete(ctx: Context, confirm: Boolean): String {
            if (!confirm) return "Delete korte confirm=true dao — prothom copy-ta rekhe baki duplicate-gulo delete hobe."
            val groups = runCatching { find(ctx) }.getOrElse { return "Duplicate khujte parlam na: ${it.message}" }
            var deleted = 0
            var failed = 0
            groups.forEach { g ->
                g.uris.drop(1).forEach { uri ->
                    runCatching { if ((ctx.contentResolver.delete(uri, null, null) ?: 0) > 0) deleted++ else failed++ }
                        .getOrElse { failed++ }
                }
            }
            return if (failed == 0) "🗑️ $deleted-ta duplicate photo delete korlam — prothom copy-gulo roye geche."
            else "🗑️ $deleted-ta delete korlam, $failed-ta delete holo na (Android permission — ogulo Gallery theke manually delete koro)."
        }
    }

    // ---------------- Hidden App Vault (#72) ----------------
    /**
     * Hides FILES in the app-private vault dir (gallery / file manager / onno
     * app dekhte pay na). This is a file vault — app icon lukano Android-e
     * kono normal app korte pare na.
     */
    object FileVault {
        private fun vaultDir(ctx: Context) = File(ctx.filesDir, "vault").apply { mkdirs() }

        private fun mapping(): MutableMap<String, String> = runCatching {
            val o = JSONObject(Prefs.vaultJson)
            val m = mutableMapOf<String, String>()
            o.keys().forEach { k -> m[k] = o.optString(k) }
            m
        }.getOrDefault(mutableMapOf())

        private fun saveMapping(m: Map<String, String>) {
            val o = JSONObject()
            m.forEach { (k, v) -> o.put(k, v) }
            Prefs.vaultJson = o.toString()
        }

        private fun resolvePath(ctx: Context, path: String): File {
            val p = path.trim()
            return if (p.startsWith("/")) File(p)
            else File(ctx.getExternalFilesDir(null), "workspace/$p")
        }

        fun hide(ctx: Context, path: String): String {
            val src = resolvePath(ctx, path)
            if (!src.exists()) return "'$path' file-ta pelam na — workspace-er file naam dao (jemon notes.txt) ba full path."
            val ext = src.extension.let { if (it.isNotBlank()) ".$it" else "" }
            val vname = "v${System.currentTimeMillis()}${(1000..9999).random()}$ext"
            val dst = File(vaultDir(ctx), vname)
            return runCatching {
                src.copyTo(dst, overwrite = true)
                src.delete()
                val m = mapping(); m[vname] = src.absolutePath; saveMapping(m)
                "🔒 '${src.name}' vault-e lukiye dilam (vault name: $vname). Gallery / file manager theke ar dekhte pabe na."
            }.getOrElse { "Vault-e lukate parlam na: ${it.message}" }
        }

        fun list(ctx: Context): String {
            val m = mapping()
            if (m.isEmpty()) return "Vault khali — lukate 'vault_hide_file file=...' bolo."
            val sb = StringBuilder("🔒 Vault (${m.size}ta file):\n")
            m.forEach { (v, orig) -> sb.append("• $v  ←  ${File(orig).name}\n") }
            sb.append("Ferot pete 'vault_unhide file=<vault name>' bolo.")
            return sb.toString().trim()
        }

        fun unhide(ctx: Context, vaultName: String): String {
            val m = mapping()
            val orig = m[vaultName] ?: return "Vault-e '$vaultName' pelam na — 'vault_list' diye naam dekho."
            val src = File(vaultDir(ctx), vaultName)
            if (!src.exists()) return "Vault file-ta nei ($vaultName) — hoyto agei ferot neoa hoyeche."
            val dst = File(orig)
            return runCatching {
                dst.parentFile?.mkdirs()
                src.copyTo(dst, overwrite = true)
                src.delete()
                m.remove(vaultName); saveMapping(m)
                "🔓 '${dst.name}' ferot dilam: $orig"
            }.getOrElse { "Ferot dite parlam na: ${it.message}" }
        }
    }

    // ---------------- Charging Time Prediction (#89) ----------------
    /**
     * Estimates minutes to full charge from the recent charge rate (level samples
     * stored while charging). Honest: it is an estimate — the rate changes with
     * temperature and usage, and the first run has no history yet.
     */
    object ChargingPrediction {
        fun predict(ctx: Context): String {
            val bm = ctx.getSystemService(BatteryManager::class.java)
            val level = bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
            val intent = ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val plugged = intent?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0
            if (plugged == 0) {
                return if (level >= 0) "🔋 Charge hocche na — battery $level%. Charger lagale ami full hote kotokhon lagbe bolte parbo."
                else "Battery status pelam na."
            }
            if (level >= 100) return "🔋 Battery full (100%)! 🔋"
            // record a sample, then estimate from the last two samples >= 60s apart
            val samples = runCatching {
                val a = JSONArray(Prefs.chargingSamplesJson)
                (0 until a.length()).map { a.getJSONArray(it).getLong(0) to a.getJSONArray(it).getInt(1) }.toMutableList()
            }.getOrDefault(mutableListOf())
            val now = System.currentTimeMillis()
            samples += now to level
            val kept = samples.filter { now - it.first <= 30 * 60 * 1000L }.takeLast(4)
            Prefs.chargingSamplesJson = JSONArray(kept.map { JSONArray().put(it.first).put(it.second) }).toString()
            val old = kept.firstOrNull { now - it.first >= 60_000L }
            if (old != null && level > old.second) {
                val ratePerMin = (level - old.second).toDouble() / ((now - old.first) / 60000.0)
                if (ratePerMin > 0) {
                    val mins = ((100 - level) / ratePerMin).toInt()
                    val eta = SimpleDateFormat("h:mm a", Locale.ENGLISH).format(Date(now + mins * 60000L))
                    return "🔋 Battery $level% — full hote anumanik $mins min lagbe (~$eta). Rate: ${"%.1f".format(ratePerMin)}%/min. (Estimate — rate bodle gele somoy bodlabe.)"
                }
            }
            return "🔋 Battery $level% — charge hocche. Rate measure korchi — 2-3 min pore abar 'charging prediction' bolo, tokhon exact somoy bolte parbo."
        }
    }

    // ---------------- Ringtone Maker (#156) ----------------
    object RingtoneMaker {
        /** Trims [file] (mp4/m4a/aac) to [startSec]-[endSec] and sets it as the ringtone. */
        fun make(ctx: Context, file: String, startSec: Int, endSec: Int): String {
            if (!Settings.System.canWrite(ctx)) {
                runCatching {
                    ctx.startActivity(
                        Intent(Settings.ACTION_MANAGE_WRITE_SETTINGS, Uri.parse("package:${ctx.packageName}"))
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    )
                }
                return "Ringtone set korte 'Modify system settings' permission lagbe — screen khule dilam, Allow kore tarpor abar bolo."
            }
            val src = if (file.startsWith("/")) File(file)
            else File(ctx.getExternalFilesDir(null), "workspace/$file")
            if (!src.exists()) return "'$file' audio-ta pelam na — workspace-er audio file naam dao (mp3/m4a)."
            val out = File(ctx.cacheDir, "ringtone-${System.currentTimeMillis()}.m4a")
            val trimmed = runCatching { trimAudio(src, out, startSec, endSec) }.getOrDefault(false)
            val use = if (trimmed) out else src
            return runCatching {
                val values = android.content.ContentValues().apply {
                    put(MediaStore.Audio.Media.DISPLAY_NAME, "Jarvis Ringtone ${SimpleDateFormat("HHmmss", Locale.ENGLISH).format(Date())}")
                    put(MediaStore.Audio.Media.MIME_TYPE, "audio/mp4")
                    put(MediaStore.Audio.Media.IS_RINGTONE, true)
                    put(MediaStore.Audio.Media.IS_NOTIFICATION, false)
                    put(MediaStore.Audio.Media.IS_ALARM, false)
                    put(MediaStore.Audio.Media.IS_MUSIC, false)
                }
                val uri = ctx.contentResolver.insert(MediaStore.Audio.Media.EXTERNAL_CONTENT_URI, values)
                    ?: return "MediaStore-e insert korte parlam na."
                ctx.contentResolver.openOutputStream(uri)?.use { o -> use.inputStream().use { it.copyTo(o) } }
                RingtoneManager.setActualDefaultRingtoneUri(ctx, RingtoneManager.TYPE_RINGTONE, uri)
                val secs = if (trimmed) "$startSec-${endSec}s" else "full file"
                "🎵 Ringtone baniye dilam! ($secs — ${src.name}) Ekhon thekei etai tomar ringtone."
            }.getOrElse { "Ringtone set korte parlam na: ${it.message}" }
        }

        /** AAC passthrough trim with MediaExtractor/MediaMuxer. Returns false if it fails. */
        private fun trimAudio(src: File, out: File, startSec: Int, endSec: Int): Boolean {
            val ex = MediaExtractor()
            ex.setDataSource(src.absolutePath)
            var track = -1
            for (i in 0 until ex.trackCount) {
                if (ex.getTrackFormat(i).getString(MediaFormat.KEY_MIME)?.startsWith("audio/") == true) {
                    track = i; break
                }
            }
            if (track < 0) return false
            ex.selectTrack(track)
            val muxer = MediaMuxer(out.absolutePath, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
            val muxTrack = muxer.addTrack(ex.getTrackFormat(track))
            muxer.start()
            val startUs = startSec.coerceAtLeast(0) * 1_000_000L
            val endUs = if (endSec > startSec) endSec * 1_000_000L else Long.MAX_VALUE
            ex.seekTo(startUs, MediaExtractor.SEEK_TO_CLOSEST_SYNC)
            val buf = java.nio.ByteBuffer.allocate(256 * 1024)
            val info = android.media.MediaCodec.BufferInfo()
            while (true) {
                val n = ex.readSampleData(buf, 0)
                if (n < 0) break
                if (ex.sampleTime > endUs) break
                info.set(0, n, ex.sampleTime, ex.sampleFlags)
                muxer.writeSampleData(muxTrack, buf, info)
                ex.advance()
            }
            muxer.stop(); muxer.release(); ex.release()
            return out.length() > 0
        }
    }

    // ---------------- Drone Control (#249) ----------------
    /**
     * Tello-compatible UDP control (192.168.10.1:8889). NEEDS_DEVICE: a real
     * Tello drone on the same Wi-Fi. Without one the tool honestly says so —
     * nothing is faked. Untested without hardware (no drone here).
     */
    object DroneControl {
        private const val HOST = "192.168.10.1"
        private const val PORT = 8889

        fun send(command: String): String {
            val parts = command.trim().split(Regex("\\s+"))
            val cmd = parts.firstOrNull()?.lowercase() ?: ""
            val arg = parts.getOrNull(1)
            val allowed = setOf("status", "battery", "takeoff", "land", "up", "down", "left", "right", "forward", "back", "cw", "ccw", "flip", "stop", "emergency")
            if (cmd !in allowed) return "Drone command hote pare: status, battery, takeoff, land, up/down/left/right/forward/back <cm>, cw/ccw <deg>, flip <l|r|f|b>, stop, emergency."
            val wire = when (cmd) {
                "status" -> "battery?"
                "battery" -> "battery?"
                "flip" -> "flip ${arg ?: "l"}"
                "emergency" -> "emergency"
                else -> if (arg != null) "$cmd $arg" else cmd
            }
            return runCatching {
                DatagramSocket().use { sock ->
                    sock.soTimeout = 3000
                    val addr = InetAddress.getByName(HOST)
                    fun sendRecv(msg: String): String {
                        val out = msg.toByteArray()
                        sock.send(DatagramPacket(out, out.size, addr, PORT))
                        val buf = ByteArray(256)
                        val pkt = DatagramPacket(buf, buf.size)
                        sock.receive(pkt)
                        return String(pkt.data, 0, pkt.length).trim()
                    }
                    val hello = sendRecv("command")
                    if (hello != "ok") return "Drone 'command' mode-e gelo na (reply: $hello)."
                    val reply = sendRecv(wire)
                    when (cmd) {
                        "status", "battery" -> "🚁 Drone battery: $reply%"
                        "takeoff" -> "🚁 Drone takeoff! (reply: $reply)"
                        "land" -> "🚁 Drone land korche. (reply: $reply)"
                        else -> "🚁 Drone: $wire → $reply"
                    }
                }
            }.getOrElse {
                "🚁 Drone pelam na — Tello drone-er Wi-Fi-te connect koro (Tello-XXXXXX), tarpor abar bolo. (${it.message})"
            }
        }
    }

    // ---------------- AI Image Generator (#242) ----------------
    /** Gemini image generation — NEEDS_KEY (the user's Gemini key). */
    object ImageGen {
        suspend fun generate(ctx: Context, prompt: String): String = withContext(Dispatchers.IO) {
            val key = Prefs.apiKey
            if (key.isBlank()) return@withContext "🔑 Image banate Gemini API key lagbe — Settings > Gemini API key bosao."
            if (prompt.isBlank()) return@withContext "Ki image banabo bolo — jemon 'generate_image prompt=ekta sada singho'."
            runCatching {
                val client = OkHttpClient.Builder()
                    .connectTimeout(30, TimeUnit.SECONDS)
                    .readTimeout(120, TimeUnit.SECONDS).build()
                val body = JSONObject()
                    .put("contents", JSONArray().put(JSONObject().put("parts", JSONArray().put(JSONObject().put("text", prompt)))))
                    .put("generationConfig", JSONObject().put("responseModalities", JSONArray().put("TEXT").put("IMAGE")))
                    .toString().toRequestBody("application/json".toMediaType())
                val req = Request.Builder()
                    .url("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash-preview-image-generation:generateContent")
                    .header("x-goog-api-key", key).post(body).build()
                val resp = client.newCall(req).execute()
                val text = resp.body?.string() ?: return@withContext "Image API theke kono reply pelam na."
                if (!resp.isSuccessful) return@withContext "Image banate parlam na (HTTP ${resp.code}): ${text.take(200)}"
                val root = JSONObject(text)
                val parts = root.optJSONArray("candidates")?.optJSONObject(0)
                    ?.optJSONObject("content")?.optJSONArray("parts") ?: return@withContext "Image API theke image pelam na."
                for (i in 0 until parts.length()) {
                    val inline = parts.optJSONObject(i)?.optJSONObject("inlineData") ?: continue
                    val b64 = inline.optString("data")
                    if (b64.isBlank()) continue
                    val bytes = android.util.Base64.decode(b64, android.util.Base64.DEFAULT)
                    val values = android.content.ContentValues().apply {
                        put(MediaStore.Images.Media.DISPLAY_NAME, "Jarvis-AI-${System.currentTimeMillis()}.png")
                        put(MediaStore.Images.Media.MIME_TYPE, "image/png")
                        put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/JarvisAI")
                    }
                    val uri = ctx.contentResolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
                        ?: return@withContext "Gallery-te save korte parlam na."
                    ctx.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                    return@withContext "🎨 Image baniye Gallery-te save korlam: Pictures > JarvisAI. Prompt: $prompt"
                }
                "Image API theke image pelam na — onno prompt diye try koro."
            }.getOrElse { "Image banate parlam na: ${it.message}" }
        }
    }

    // ---------------- AI Song Maker (#243) ----------------
    /**
     * Lyrics by Gemini + a generated melody (sine-wave WAV) saved to
     * workspace/songs/. Honest limit: this is lyrics + a simple melody, not a
     * human singer — real sung audio needs a music API.
     */
    object SongMaker {
        private val NOTES = doubleArrayOf(261.63, 293.66, 329.63, 392.0, 440.0, 523.25, 587.33, 659.25) // C D E G A C D E

        suspend fun make(ctx: Context, topic: String): String {
            val t = topic.ifBlank { "Jarvis" }
            val lyrics = if (Prefs.apiKey.isBlank()) {
                "No Gemini key — lyrics banate parlam na. Melody-ta baniye dilam, lyrics-er jonno key bosao."
            } else {
                runCatching {
                    GeminiChat(ctx).send("Write original song lyrics (2 short verses + chorus, 8-12 lines total) about '$t', in the user's language (Bengali/Banglish if the user speaks Bengali). Keep it simple and singable.")
                }.getOrElse { "Lyrics banate parlam na: ${it.message}" }
            }
            val dir = File(ctx.getExternalFilesDir(null), "workspace/songs").apply { mkdirs() }
            val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.ENGLISH).format(Date())
            val safe = t.replace(Regex("[^A-Za-z0-9]+"), "-").take(20)
            val lyricFile = File(dir, "song-$safe-$stamp.txt").apply { writeText(lyrics) }
            val wavFile = File(dir, "song-$safe-$stamp.wav")
            runCatching { writeMelody(wavFile) }
            // v1.9.4 AudioGate: mic OFF/muted thakle melody bajbe na — file
            // save thakbe, user-ke sottita janiye dao.
            val played = if (com.jarvis.ai.core.AudioGate.canSpeak()) {
                runCatching {
                    val mp = MediaPlayer()
                    mp.setDataSource(wavFile.absolutePath)
                    mp.prepare()
                    mp.setOnCompletionListener { runCatching { mp.release() } }
                    mp.start()
                    true
                }.getOrDefault(false)
            } else false
            return "🎵 Gaan baniye dilam — '$t'!\nLyrics: workspace/songs/${lyricFile.name}\nMelody: workspace/songs/${wavFile.name} (${if (played) "bajche ekhon" else "mic OFF thakay bajai ni — file save ache, mic ON kore abar bolo"})\nSotyi kotha: eta lyrics + generated melody — manusher moto gaan gaite music API lagbe."
        }

        /** 16-note pentatonic melody, 22050 Hz 16-bit mono WAV. */
        private fun writeMelody(file: File) {
            val rate = 22050
            val noteLen = (rate * 0.32).toInt()
            val rnd = java.util.Random(42)
            val pcm = ShortArray(noteLen * 16)
            for (n in 0 until 16) {
                val freq = NOTES[rnd.nextInt(NOTES.size)]
                for (i in 0 until noteLen) {
                    val env = (1.0 - i.toDouble() / noteLen)
                    pcm[n * noteLen + i] = (sin(2.0 * Math.PI * freq * i / rate) * 12000 * env).toInt().toShort()
                }
            }
            val dataSize = pcm.size * 2
            FileOutputStream(file).use { o ->
                fun w(s: String) = o.write(s.toByteArray(Charsets.US_ASCII))
                fun wi(v: Int) {
                    o.write(byteArrayOf((v and 0xFF).toByte(), ((v shr 8) and 0xFF).toByte(), ((v shr 16) and 0xFF).toByte(), ((v shr 24) and 0xFF).toByte()))
                }
                fun ws(v: Int) = o.write(byteArrayOf((v and 0xFF).toByte(), ((v shr 8) and 0xFF).toByte()))
                w("RIFF"); wi(36 + dataSize); w("WAVE"); w("fmt "); wi(16); ws(1); ws(1); wi(rate); wi(rate * 2); ws(2); ws(16); w("data"); wi(dataSize)
                val bytes = ByteArray(dataSize)
                for (i in pcm.indices) {
                    bytes[i * 2] = (pcm[i].toInt() and 0xFF).toByte()
                    bytes[i * 2 + 1] = ((pcm[i].toInt() shr 8) and 0xFF).toByte()
                }
                o.write(bytes)
            }
        }
    }

    // ---------------- Remote commands (SMS + Tasker) ----------------
    /**
     * Small command set Jarvis executes from SMS (owner number only) or Tasker:
     * ring | location | lock | torch on | torch off | status.
     */
    object RemoteCommands {
        fun execute(ctx: Context, raw: String): String {
            val cmd = raw.trim().lowercase()
            return when {
                cmd == "ring" -> {
                    PhoneFinder.ring(ctx, 30) {}
                    "📱 Phone bajche (alarm + vibration + torch)!"
                }
                cmd == "location" -> {
                    val loc = LocationTrack.lastKnown(ctx)
                    if (loc == null) "Location pelam na — GPS on kore abar bolo."
                    else {
                        val lat = loc.optDouble("lat")
                        val lng = loc.optDouble("lng")
                        "📍 Location: https://maps.google.com/?q=$lat,$lng"
                    }
                }
                cmd == "lock" -> {
                    if (LockHelper.lockNow(ctx)) "🔒 Phone lock kore dilam."
                    else "Lock korte parlam na — Device Admin ON nei (Settings > Security > Device admin apps > Jarvis)."
                }
                cmd == "torch on" || cmd == "torch off" -> {
                    runCatching {
                        val cm = ctx.getSystemService(CameraManager::class.java)
                        val id = cm.cameraIdList.firstOrNull() ?: return "Camera pelam na."
                        cm.setTorchMode(id, cmd == "torch on")
                        if (cmd == "torch on") "🔦 Torch ON." else "🔦 Torch OFF."
                    }.getOrElse { "Torch korte parlam na: ${it.message}" }
                }
                cmd == "status" -> {
                    val bm = ctx.getSystemService(BatteryManager::class.java)
                    val level = bm?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) ?: -1
                    "📊 Jarvis ON. Battery: $level%. Mic always-on: ${if (Prefs.alwaysOnEnabled) "ON" else "OFF"}."
                }
                else -> "Command bujhlam na. Command hote pare: ring | location | lock | torch on | torch off | status."
            }
        }

        fun replySms(ctx: Context, to: String, text: String) {
            runCatching {
                val sms = if (Build.VERSION.SDK_INT >= 31) ctx.getSystemService(SmsManager::class.java)
                else @Suppress("DEPRECATION") SmsManager.getDefault()
                sms.sendTextMessage(to, null, text.take(600), null, null)
            }
        }
    }
}
