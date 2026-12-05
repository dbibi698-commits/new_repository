package com.jarvis.ai.tools

import android.content.Context
import android.content.Intent
import android.net.Uri
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.service.JarvisAccessibilityService
import com.jarvis.ai.service.JarvisNotificationListener
import kotlinx.coroutines.delay

/**
 * v1.9.10 — Social upload + social auto Android runner (thin glue over the
 * pure logic files). All decisions (caps, permission gates, warning-stop,
 * step lists, messages) live in SocialUploadLogic / SocialAutoLogic —
 * this file only drives Chrome + Accessibility and reads/writes Prefs.
 */
object SocialRunner {

    private fun openUrl(start: (Intent) -> Boolean, url: String): Boolean =
        start(Intent(Intent.ACTION_VIEW, Uri.parse(url)))

    /** Verified tap: exact-match first (clickText already ranks), screen must change; retry once. */
    private suspend fun verifiedTap(
        acc: JarvisAccessibilityService, candidates: List<String>
    ): Boolean {
        for (label in candidates) {
            val before = acc.screenText()
            if (!acc.clickText(label)) continue
            delay(900)
            val after = acc.screenText()
            if (BrowserControlLogic.screenAdvanced(before, after)) return true
            // tap holo kintu screen bodlay ni — ekbar retry
            if (acc.clickText(label)) {
                delay(900)
                if (BrowserControlLogic.screenAdvanced(before, acc.screenText())) return true
            }
        }
        return false
    }

    private fun warningStop(acc: JarvisAccessibilityService): String? =
        SocialAutoLogic.shouldStop(acc.screenText())

    private fun appendLog(action: String, who: String, site: String) {
        val lines = Prefs.socialLogJson.lines().filter { it.isNotBlank() }.toMutableList()
        lines.add(SocialAutoLogic.logEntry(action, who, site, System.currentTimeMillis()))
        Prefs.socialLogJson = lines.takeLast(100).joinToString("\n")
    }

    // ---------- video upload (Instagram / Facebook / YouTube) ----------

    suspend fun upload(
        acc: JarvisAccessibilityService?,
        start: (Intent) -> Boolean,
        site: SocialUploadLogic.UploadSite,
        caption: String?,
        manual: Boolean
    ): String {
        val info = SocialUploadLogic.siteInfo(site)
        openUrl(start, info.uploadUrl)
        delay(2000)
        if (manual) {
            return "📤 ${info.label} upload page khule dilam (manual mode).\n" +
                "Limits: ${info.sizeLimit}, ${info.lengthLimit} — login thakte hobe (tomar account).\n" +
                SocialUploadLogic.manualNarrate(info.steps[1])
        }
        if (acc == null) {
            return "📤 ${info.label} upload page khule dilam, kintu Accessibility OFF — ami tap korte parbo na. " +
                "Nije Create → video select → caption → Share koro, ba Settings > Accessibility-te JARVIS NOVA ON koro.\n" +
                "Limits: ${info.sizeLimit}, ${info.lengthLimit}."
        }
        val done = mutableListOf(info.steps[0])
        for ((i, step) in info.steps.withIndex()) {
            if (i == 0) continue
            warningStop(acc)?.let { return it }
            when {
                step.contains("Caption") || step.contains("Title/description") -> {
                    val cap = SocialUploadLogic.captionOrDefault(caption)
                    if (cap.isNotBlank()) {
                        runCatching { acc.clickText("Caption") || acc.clickText("Title") || acc.clickText("Description") }
                        delay(500)
                        acc.typeText(cap)
                        delay(500)
                    }
                    done.add(step)
                }
                step.contains("Video select") || step.contains("Files select") -> {
                    val ok = verifiedTap(acc, listOf("Select files", "Select", "Gallery", "Videos", "Files"))
                    if (!ok) {
                        // file picker = fragile step — soja bole dao + 2 asol upay
                        return SocialUploadLogic.filePickerFailedMessage(site) +
                            "\n\nEkhon porjonto:\n" + SocialUploadLogic.stepReport(site, done, step)
                    }
                    done.add(step)
                }
                else -> {
                    val targets = when {
                        step.contains("Create") -> listOf("Create", "+")
                        step.contains("Photo/video") -> listOf("Photo/video", "Photo", "Video")
                        step.contains("Share") -> listOf("Share")
                        step.contains("Post") -> listOf("Post", "Share")
                        step.contains("Publish") -> listOf("Publish")
                        else -> listOf(step)
                    }
                    if (!verifiedTap(acc, targets)) {
                        return SocialUploadLogic.uploadFailedMessage(site, step) +
                            "\n\nEkhon porjonto:\n" + SocialUploadLogic.stepReport(site, done, step)
                    }
                    done.add(step)
                }
            }
        }
        return SocialUploadLogic.uploadSuccessMessage(site, caption) +
            "\n\n" + SocialUploadLogic.stepReport(site, done, null)
    }

    // ---------- social auto: like / comment / message ----------

    suspend fun like(
        ctx: Context,
        acc: JarvisAccessibilityService?,
        start: (Intent) -> Boolean,
        siteText: String,
        target: String,
        sessionApproved: Boolean
    ): String {
        val site = SocialUploadLogic.parseSite(siteText) ?: SocialUploadLogic.UploadSite.INSTAGRAM
        if (!SocialAutoLogic.likeAllowed(Prefs.socialAutoLike, sessionApproved)) {
            return "👍 Like korar age approval dao — 'ei reel-ta like koro' bolo, ba Settings > Social Auto-te Auto-Like ON koro. Bina approval-e like hobe na (permission-first)."
        }
        val now = System.currentTimeMillis()
        val (hour, day) = SocialAutoLogic.parseLikeCounts(Prefs.socialLikeCounts, now)
        SocialAutoLogic.likeBlockedReason(hour, day)?.let { return it }
        val url = profileUrl(site, target)
        openUrl(start, url)
        delay(2000)
        if (acc == null) {
            return "👍 '$target' khule dilam, kintu Accessibility OFF — Like button-e ami tap korte parbo na. Nije Like chapo, ba Accessibility ON koro."
        }
        warningStop(acc)?.let { return it }
        val ok = verifiedTap(acc, listOf("Like"))
        if (!ok) return "👍 '$target' khullam, kintu Like button pelam na — nije Like chapo. (Page-ta khula ache.)"
        Prefs.socialLikeCounts = SocialAutoLogic.recordLike(Prefs.socialLikeCounts, now)
        appendLog("like", target, SocialUploadLogic.siteInfo(site).label)
        val (h2, d2) = SocialAutoLogic.parseLikeCounts(Prefs.socialLikeCounts, System.currentTimeMillis())
        return "👍 '$target' like korlam (${SocialUploadLogic.siteInfo(site).label}). " +
            "Ei ghontay $h2/${SocialAutoLogic.MAX_LIKES_PER_HOUR}, ajke $d2/${SocialAutoLogic.MAX_LIKES_PER_DAY}. " +
            "Porer action-er age 20–60 second wait korbo (human-like)."
    }

    suspend fun comment(
        acc: JarvisAccessibilityService?,
        start: (Intent) -> Boolean,
        siteText: String,
        target: String,
        approvedText: String?
    ): String {
        val site = SocialUploadLogic.parseSite(siteText) ?: SocialUploadLogic.UploadSite.INSTAGRAM
        if (!SocialAutoLogic.commentAllowed(approvedText)) {
            return "💬 Comment-er EXACT TEXT-ta age dao — tumi ja likhe debe, sudhu setai post hobe. Ami nije theke comment likhbo na (permission-first)."
        }
        val text = approvedText!!.trim()
        openUrl(start, profileUrl(site, target))
        delay(2000)
        if (acc == null) {
            return "💬 '$target' khule dilam, kintu Accessibility OFF — comment likhte parbo na. Nije comment-e giye likho: \"$text\""
        }
        warningStop(acc)?.let { return it }
        if (!verifiedTap(acc, listOf("Comment", "Add a comment"))) {
            return "💬 '$target' khullam, kintu Comment button pelam na — nije comment-e giye likho: \"$text\""
        }
        delay(500)
        acc.typeText(text)
        delay(500)
        if (!verifiedTap(acc, listOf("Post", "Share"))) {
            return "💬 Comment likhlam kintu Post button pelam na — nije Post chapo. Text: \"$text\""
        }
        appendLog("comment", target, SocialUploadLogic.siteInfo(site).label)
        return "💬 '$target'-e comment post korlam: \"$text\""
    }

    suspend fun message(
        ctx: Context,
        acc: JarvisAccessibilityService?,
        start: (Intent) -> Boolean,
        siteText: String,
        to: String,
        approvedText: String?
    ): String {
        val site = SocialUploadLogic.parseSite(siteText) ?: SocialUploadLogic.UploadSite.INSTAGRAM
        if (!SocialAutoLogic.messageAllowed(approvedText)) {
            return "✉️ Message-er EXACT TEXT-ta age dao — tumi ja likhe debe, sudhu setai jabe. Ami nije theke message likhbo na (permission-first)."
        }
        val text = approvedText!!.trim()
        // reliable path first: notification quick-reply (jodi oi manusher notification thake)
        if (JarvisNotificationListener.reply(ctx, to, text)) {
            appendLog("message", to, SocialUploadLogic.siteInfo(site).label)
            return "✉️ $to-ke message pathalam (notification reply): \"$text\""
        }
        val inbox = when (site) {
            SocialUploadLogic.UploadSite.INSTAGRAM -> "https://www.instagram.com/direct/inbox/"
            else -> "https://www.facebook.com/messages"
        }
        openUrl(start, inbox)
        delay(2000)
        if (acc == null) {
            return "✉️ Inbox khule dilam, kintu Accessibility OFF — message likhte parbo na. Nije $to-ke likho: \"$text\""
        }
        warningStop(acc)?.let { return it }
        if (!verifiedTap(acc, listOf(to))) {
            return "✉️ Inbox khullam, kintu '$to' pelam na — nije chat khule likho: \"$text\""
        }
        delay(500)
        acc.typeText(text)
        delay(500)
        if (!acc.clickSend()) {
            return "✉️ Message likhlam kintu Send pelam na — nije Send chapo. Text: \"$text\""
        }
        appendLog("message", to, SocialUploadLogic.siteInfo(site).label)
        return "✉️ $to-ke message pathalam: \"$text\""
    }

    /** Auto-reply ON/OFF toggle (Settings + Agents panel theke). */
    fun autoReplyToggle(enable: Boolean): String {
        Prefs.socialAutoReply = enable
        val t = SocialAutoLogic.Toggles(Prefs.socialAutoLike, Prefs.socialAutoComment, Prefs.socialAutoMessage, Prefs.socialAutoReply)
        return (if (enable) "💬 Social Auto-Reply ON — " else "💬 Social Auto-Reply OFF — ") +
            "Instagram/Facebook DM ele sudhu approved template-e reply debe; na parle escalate korbe, kokhono guess korbe na.\n\n" +
            SocialAutoLogic.togglesText(t)
    }

    private fun profileUrl(site: SocialUploadLogic.UploadSite, target: String): String {
        val t = target.trim()
        if (t.startsWith("http")) return t
        return when (site) {
            SocialUploadLogic.UploadSite.INSTAGRAM -> "https://www.instagram.com/${t.trimStart('@')}/"
            SocialUploadLogic.UploadSite.FACEBOOK -> "https://www.facebook.com/$t"
            SocialUploadLogic.UploadSite.YOUTUBE -> "https://www.youtube.com/results?search_query=${Uri.encode(t)}"
        }
    }
}
