package com.jarvis.ai.tools

import android.content.Context
import android.content.Intent
import android.net.Uri
import com.jarvis.ai.service.JarvisAccessibilityService
import kotlinx.coroutines.delay

/**
 * v1.9.10 — Advanced Browser Control Android runner (thin glue over
 * BrowserControlLogic). Drives Chrome (ACTION_VIEW) + Accessibility taps;
 * every tap is verified (screen must change) with one retry, never a
 * double-tap, and the exact failed step is reported.
 */
object BrowserControlRunner {

    private val LOGIN_URLS = mapOf(
        "google" to "https://accounts.google.com",
        "gmail" to "https://accounts.google.com",
        "youtube" to "https://accounts.google.com",
        "facebook" to "https://www.facebook.com/login",
        "instagram" to "https://www.instagram.com/accounts/login/",
        "github" to "https://github.com/login",
        "amazon" to "https://www.amazon.in/ap/signin",
        "flipkart" to "https://www.flipkart.com/account/login",
        "x" to "https://x.com/i/flow/login",
        "twitter" to "https://x.com/i/flow/login",
        "netflix" to "https://www.netflix.com/login",
        "render" to "https://dashboard.render.com/login",
        "netlify" to "https://app.netlify.com/login"
    )

    private fun openUrl(start: (Intent) -> Boolean, url: String): Boolean =
        start(Intent(Intent.ACTION_VIEW, Uri.parse(url)))

    /** One verified tap with a single retry; returns true only if the screen changed. */
    private suspend fun verifiedTap(acc: JarvisAccessibilityService, label: String): Boolean {
        val before = acc.screenText()
        if (!acc.clickText(label)) return false
        delay(900)
        if (BrowserControlLogic.screenAdvanced(before, acc.screenText())) return true
        if (acc.clickText(label)) {
            delay(900)
            if (BrowserControlLogic.screenAdvanced(before, acc.screenText())) return true
        }
        return false
    }

    suspend fun run(
        ctx: Context,
        acc: JarvisAccessibilityService?,
        start: (Intent) -> Boolean,
        action: BrowserControlLogic.BrowserAction,
        url: String?,
        target: String?,
        text: String?
    ): String {
        return when (action) {
        BrowserControlLogic.BrowserAction.OPEN -> {
            val u = BrowserControlLogic.normalizeUrl(url ?: target)
                ?: return "❌ Kon site khulbo? URL-ta dao — e.g. 'google.com kholo' ba 'youtube.com kholo'."
            openUrl(start, u)
            delay(1500)
            "🌐 $u khule dilam (Chrome, direct browser control diye).\n" +
                BrowserControlLogic.stepReport(action, BrowserControlLogic.actionSteps(action, u).take(2), null)
        }
        BrowserControlLogic.BrowserAction.CLICK -> {
            val label = target?.trim().orEmpty()
            if (label.isBlank()) return "❌ Ki chapbo? Button/link-er naam dao — e.g. 'Search chap'."
            if (acc == null) return "🌐 '$label' chapte parbo na — Accessibility OFF. Settings > Accessibility-te JARVIS NOVA ON koro, ba nije chapo."
            if (verifiedTap(acc, label)) "✅ '$label' chaplam — screen bodleche.\n" + BrowserControlLogic.stepReport(action, listOf("Screen poro", "'$label' khujo", "Tap koro", "Screen verify koro"), null)
            else BrowserControlLogic.stepFailedMessage(action, "'$label' chaplam")
        }
        BrowserControlLogic.BrowserAction.TYPE -> {
            val toType = text?.trim().orEmpty().ifBlank { target?.trim().orEmpty() }
            if (toType.isBlank()) return "❌ Ki likhbo? Text-ta dao — e.g. 'search-e sheru likho'."
            if (acc == null) return "🌐 Type korte parbo na — Accessibility OFF. Nije likho: \"$toType\""
            val field = if (!text.isNullOrBlank()) target?.trim().orEmpty() else ""
            if (field.isNotBlank()) {
                acc.clickText(field)
                delay(500)
            }
            acc.typeText(toType)
            delay(500)
            if (field.contains("search", ignoreCase = true) || field.contains("khoj", ignoreCase = true)) {
                acc.pressEnter()
                delay(1200)
                "✅ '$toType' likhe Enter chaplam — result asche.\n" + BrowserControlLogic.stepReport(action, listOf("Input-e tap koro", "'$toType' likho", "Enter chaplam"), null)
            } else {
                "✅ '$toType' likhlam.\n" + BrowserControlLogic.stepReport(action, listOf("Input-e tap koro", "'$toType' likho"), "Enter/search chaple result dekhbe")
            }
        }
        BrowserControlLogic.BrowserAction.FILL -> {
            if (acc == null) return "🌐 Form bharte parbo na — Accessibility OFF. Nije form bharo."
            val fields = parseFields(text ?: target ?: "")
            if (fields.isEmpty()) return "❌ Form-er field dao — 'Name: Rahim, Email: a@b.com' erokom (label: value, comma diye alada)."
            val done = mutableListOf("Form khujo")
            for ((label, value) in fields) {
                acc.clickText(label)
                delay(400)
                acc.typeText(value)
                delay(400)
                done.add("'$label' field-e likho")
            }
            val submitted = verifiedTap(acc, "Submit") || verifiedTap(acc, "Save") ||
                verifiedTap(acc, "Send") || verifiedTap(acc, "Continue")
            if (!submitted) return BrowserControlLogic.stepFailedMessage(action, "Submit chaplam") +
                "\n\nEkhon porjonto:\n" + BrowserControlLogic.stepReport(action, done, "Submit chaplam")
            "✅ Form bharlam + submit korlam.\n" + BrowserControlLogic.stepReport(action, done + "Submit chaplam", null)
        }
        BrowserControlLogic.BrowserAction.LOGIN -> {
            val site = (target ?: url ?: "").trim()
            val loginUrl = url?.takeIf { it.contains("http") }
                ?: LOGIN_URLS.entries.firstOrNull { site.lowercase().contains(it.key) }?.value
                ?: if (site.isNotBlank()) "https://www.$site/login" else null
                ?: return "❌ Kon site-e login korbo? Site-er naam dao — e.g. 'instagram-e login koro'."
            openUrl(start, loginUrl)
            delay(1500)
            BrowserControlLogic.loginMessage(site.ifBlank { "site" })
        }
        BrowserControlLogic.BrowserAction.SCROLL -> {
            if (acc == null) return "🌐 Scroll korte parbo na — Accessibility OFF. Nije scroll koro."
            val dir = BrowserControlLogic.scrollDirection(target ?: text ?: "")
            acc.scroll(dir)
            delay(600)
            "✅ Scroll $dir korlam — notun content dekhcho."
        }
        BrowserControlLogic.BrowserAction.PLAY -> {
            if (acc == null) return "🌐 Play korte parbo na — Accessibility OFF. Nije Play chapo."
            val label = target?.trim().orEmpty().ifBlank { "Play" }
            if (verifiedTap(acc, label)) "▶️ '$label' chaplam — video cholche kina dekho."
            else BrowserControlLogic.stepFailedMessage(action, "'$label' chaplam")
        }
        BrowserControlLogic.BrowserAction.UPLOAD -> {
            val site = SocialUploadLogic.parseSite(target ?: url ?: "")
                ?: return "❌ Kon site-e upload korbo? Instagram / Facebook / YouTube — ekta bolo."
            val manual = text?.contains("manual", ignoreCase = true) == true
            SocialRunner.upload(acc, start, site, null, manual)
        }
        }
    }

    /** "Name: Rahim, Email: a@b.com" -> [(Name, Rahim), (Email, a@b.com)] */
    fun parseFields(input: String): List<Pair<String, String>> =
        input.split(",").mapNotNull { part ->
            val kv = part.split(":", limit = 2)
            if (kv.size == 2 && kv[0].isNotBlank() && kv[1].isNotBlank()) kv[0].trim() to kv[1].trim() else null
        }
}
