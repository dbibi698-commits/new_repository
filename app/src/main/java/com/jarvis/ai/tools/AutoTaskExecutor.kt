package com.jarvis.ai.tools

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.ContactsContract
import android.provider.MediaStore
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.Prefs
import org.json.JSONObject
import java.io.File

/**
 * v1.9.9 — Automatic Tasks executor (phone-side).
 * Runs on the PHONE at the scheduled time even when the PC is off.
 * Every branch returns a plain-words result that says WHICH channel ran:
 * SMS vs WhatsApp, Drive vs YouTube, dialled (user talks) vs failed.
 * Never claims a task ran when it did not.
 */
object AutoTaskExecutor {

    /** Runs one task. Blocking (call from a background thread). */
    fun execute(ctx: Context, task: AutoTasks.Task): String {
        val a = task.action.lowercase()
        // v1.9.11 JARVIS NOVA: cross-app chains (search → download → edit
        // → caption → upload → gallery) run in the background via the
        // ChainWorker; a chain step that needs the screen stops plainly.
        val chain = com.jarvis.ai.tools.closepaw.WorkflowChain.parse(task.action)
        if (chain != null && chain.steps.size >= 2) {
            return com.jarvis.ai.tools.closepaw.ChainWorker(ctx).runChainNow(chain)
        }
        return when {
            // scheduled video upload — Drive (configured path). YouTube upload needs OAuth.
            a.contains("upload") && (a.contains("video") || a.contains("photo") || a.contains("file") || a.contains("backup")) ->
                uploadNewestVideo(ctx)
            // scheduled message — WhatsApp only when asked; otherwise SMS (background-safe)
            // ("janio" alone is NOT a message — "weather janio" means "tell ME the weather".)
            a.contains("whatsapp") && (a.contains("message") || a.contains("msg") || a.contains("sms") || a.contains("patha") || a.contains("bolo")) ->
                sendMessage(ctx, task.action, whatsapp = true)
            a.contains("message") || a.contains("sms") || a.contains("patha") || (a.contains("-ke") && a.contains("janio")) ->
                sendMessage(ctx, task.action, whatsapp = false)
            // scheduled call — dial; the USER talks (Jarvis cannot be an audio participant in a WhatsApp call)
            a.contains("call") -> placeCall(ctx, task.action)
            // morning briefing / weather — "weather janio" = tell ME the weather, not a message
            a.contains("briefing") || a.contains("weather") || a.contains("khobor") ->
                runTool(ctx, "daily_briefing", JSONObject())
            // anything else: one-shot Gemini (30 s timeout via quickHttp) — needs internet (checked by the caller)
            else -> {
                val ans = GeminiChat.quick(task.action, "You are Jarvis. Answer briefly, in the user's language (Bengali/Banglish/English as they wrote).")
                ans ?: "❌ Gemini-r uttor pelam na — internet/Gemini key check koro."
            }
        }
    }

    /** Upload the newest gallery video to Drive. Says plainly what it needs. */
    private fun uploadNewestVideo(ctx: Context): String {
        if (!DriveConnect.isConnected()) {
            return "❌ Video upload holo na — Drive login lagbe (Settings > Google Drive-e login koro). YouTube upload-er jonno YouTube OAuth lagbe (Settings > YouTube)."
        }
        val file = newestVideoFile(ctx)
            ?: return "❌ Gallery-te kono video pelam na — upload korar moto video nei."
        return DriveConnect.uploadFile(ctx, file) + " (Drive-e upload holo — YouTube-e upload korte chaile YouTube OAuth lagbe.)"
    }

    private fun newestVideoFile(ctx: Context): File? = runCatching {
        val uri = MediaStore.Video.Media.EXTERNAL_CONTENT_URI
        ctx.contentResolver.query(uri, arrayOf(MediaStore.Video.Media.DATA, MediaStore.Video.Media.DATE_ADDED), null, null, "${MediaStore.Video.Media.DATE_ADDED} DESC")?.use { c ->
            if (c.moveToFirst()) {
                val f = File(c.getString(0))
                if (f.exists() && f.length() > 0) f else null
            } else null
        }
    }.getOrNull()

    /**
     * Scheduled message. Parses "rahim-ke message pathao: ami aschi" —
     * recipient = "<name>-ke" or a phone number, text = after ":" or after
     * "pathao/bolo/janio". Returns the channel that actually ran.
     */
    private fun sendMessage(ctx: Context, action: String, whatsapp: Boolean): String {
        val to = parseRecipient(action)
            ?: return "❌ Message-ta kar kache pathabo bujhlam na — task-e naam/number dao (jemon: 'rahim-ke message pathao: ami aschi')."
        val text = parseMessageText(action)
            ?: return "❌ Ki message pathabo bujhlam na — task-e message-ta likho (jemon: 'rahim-ke message pathao: ami aschi')."
        return if (whatsapp) {
            // WhatsApp auto-send: opens WhatsApp + taps Send (Accessibility).
            // Needs WhatsApp + Accessibility; if it cannot tap Send, it says so.
            val res = runTool(ctx, "send_whatsapp", JSONObject().put("to", to).put("message", text))
            "$res (Channel: WhatsApp)"
        } else {
            Scheduler.sendSmsNow(ctx, to, text) + " (Channel: SMS)"
        }
    }

    /** Scheduled call — dials the number. The USER talks. */
    private fun placeCall(ctx: Context, action: String): String {
        val to = parseRecipient(action)
            ?: return "❌ Kake call korbo bujhlam na — task-e naam/number dao."
        val res = runTool(ctx, "make_call", JSONObject().put("to", to))
        return "$res — TUMI kotha bolbe (Jarvis WhatsApp call-e audio participant hote pare na — Android kono app-ke onno app-er call-e audio dhokate dey na)."
    }

    private fun runTool(ctx: Context, name: String, args: JSONObject): String {
        return try {
            val r = kotlinx.coroutines.runBlocking { ToolExecutor(ctx).run(name, args) }
            val out = r.data.optString("result")
            if (out.isNotBlank()) out else r.data.toString()
        } catch (e: Exception) {
            "❌ '$name' korte parlam na: ${e.message}"
        }
    }

    /** "<name>-ke" (Bengali) or a phone number (10+ digits). */
    fun parseRecipient(action: String): String? {
        Regex("""([A-Za-z\u0980-\u09FF0-9_]+)-ke\b""", RegexOption.IGNORE_CASE).find(action)?.let { return it.groupValues[1] }
        Regex("""\+?\d[\d ]{9,}""").find(action)?.let { return it.value.replace(" ", "") }
        return null
    }

    /** Message text: after ":" first, else after "pathao"/"bolo"/"janio". */
    fun parseMessageText(action: String): String? {
        val afterColon = action.substringAfter(":", "").trim()
        if (afterColon.isNotBlank()) return afterColon
        val m = Regex("""(?:pathao|bolo|janio|send koro)\s+(.+)""", RegexOption.IGNORE_CASE).find(action)
        return m?.groupValues?.get(1)?.trim()?.takeIf { it.isNotBlank() }
    }

    @Suppress("unused")
    private fun resolveNumber(ctx: Context, to: String): String? {
        val digits = to.filter { it.isDigit() || it == '+' }
        if (digits.length >= 6) return digits
        return ctx.contentResolver.query(
            ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
            arrayOf(ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME, ContactsContract.CommonDataKinds.Phone.NUMBER),
            "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?", arrayOf("%$to%"), null
        )?.use { c -> if (c.moveToFirst()) c.getString(1).replace(" ", "") else null }
    }

    @Suppress("unused")
    private fun dial(ctx: Context, number: String) {
        ctx.startActivity(Intent(Intent.ACTION_CALL, Uri.parse("tel:" + Uri.encode(number))).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        })
    }
}
