package com.jarvis.ai.tools.closepaw

/**
 * ScreenVision — pure-Kotlin screen understanding for the ClosePaw engine.
 *
 * Adapted from ClosePaw (Apache-2.0, github.com/imoonkey/closepaw):
 *  - platform/AccessibilityNodeFinder.kt — point-based node lookup
 *    (findNodeAtLocation / findClickableNodeAtLocation) is the model for
 *    [nearestNode]: a VLM-grounded point is cross-checked against the
 *    nearest accessibility-tree node bounds before tapping.
 *  - agent/cognition/prompt/TurnObservation.kt + PromptBuilder.kt — the
 *    compact observation idea: only visible, bounded, de-duplicated nodes
 *    are sent to the brain. [toCompactJson] is Jarvis's version of it.
 *  - agent/AgentTurnRunner.kt + TurnExecutionPhaseRunner.kt — the
 *    re-read-the-screen-after-every-action pattern; [fingerprint] and
 *    [verifyChange] are the pure, testable core of that verification.
 *  - assets/security/app_tiers.json — the BLOCKED-package idea behind
 *    [detectBlocked] (banking / trading / crypto / payments / password
 *    managers / authenticators are never driven by the agent).
 *
 * No Android imports: this file compiles on the plain JVM harness.
 * Honest limits (see ClosePawLimits): the tree is missing or empty in
 * games, canvas views and many WebViews — that is when the engine falls
 * back to real screenshot + VLM grounding (VisionGrounding.kt).
 */
object ScreenVision {

    /** One visible element of the current screen. Coordinates are pixels. */
    data class UiElement(
        val id: String,          // view id ("" when the app gives none)
        val text: String,
        val contentDesc: String,
        val className: String,
        val left: Int, val top: Int, val right: Int, val bottom: Int,
        val clickable: Boolean,
        val editable: Boolean = false,
        val scrollable: Boolean = false
    ) {
        val centerX: Int get() = (left + right) / 2
        val centerY: Int get() = (top + bottom) / 2
        val width: Int get() = right - left
        val height: Int get() = bottom - top
        /** Stable identity for the tried-actions set: class + label + bounds bucket. */
        val stableId: String
            get() {
                val label = (text.ifBlank { contentDesc }).take(40)
                return "$className|$label|${left / 20},${top / 20},${right / 20},${bottom / 20}"
            }
    }

    /** How well a candidate matched the target. Lower rank = better. */
    enum class MatchRank { EXACT_TEXT, EXACT_DESC, STARTS_TEXT, STARTS_DESC, CONTAINS_TEXT, CONTAINS_DESC }

    data class Match(val element: UiElement, val rank: MatchRank)

    /**
     * Compact tree → JSON, ClosePaw-shaped: only visible, bounded nodes,
     * de-duplicated, capped. Coordinates are normalised to 0–1000 so the
     * brain's answer is independent of the phone's pixel size.
     * Field names are short on purpose — fewer tokens per step.
     */
    fun toCompactJson(elements: List<UiElement>, screenW: Int, screenH: Int, cap: Int = 120): String {
        val seen = HashSet<String>()
        val kept = ArrayList<UiElement>()
        for (e in elements) {
            if (kept.size >= cap) break
            if (e.width <= 0 || e.height <= 0) continue
            val label = (e.text.ifBlank { e.contentDesc }).trim()
            if (label.isEmpty() && !e.editable && !e.scrollable) continue
            val key = "$label|${e.left},${e.top},${e.right},${e.bottom}"
            if (!seen.add(key)) continue
            kept.add(e)
        }
        val sb = StringBuilder()
        sb.append("{\"w\":").append(screenW).append(",\"h\":").append(screenH).append(",\"n\":[")
        for ((i, e) in kept.withIndex()) {
            if (i > 0) sb.append(',')
            val nx1 = (e.left * 1000 / screenW.coerceAtLeast(1)).coerceIn(0, 1000)
            val ny1 = (e.top * 1000 / screenH.coerceAtLeast(1)).coerceIn(0, 1000)
            val nx2 = (e.right * 1000 / screenW.coerceAtLeast(1)).coerceIn(0, 1000)
            val ny2 = (e.bottom * 1000 / screenH.coerceAtLeast(1)).coerceIn(0, 1000)
            val shortClass = e.className.substringAfterLast('.')
            sb.append("{\"i\":").append(i)
            sb.append(",\"t\":").append(jsonStr(e.text.take(80)))
            sb.append(",\"d\":").append(jsonStr(e.contentDesc.take(80)))
            sb.append(",\"c\":").append(jsonStr(shortClass))
            sb.append(",\"b\":[").append(nx1).append(',').append(ny1).append(',').append(nx2).append(',').append(ny2).append(']')
            if (e.clickable) sb.append(",\"k\":1")
            if (e.editable) sb.append(",\"e\":1")
            if (e.scrollable) sb.append(",\"s\":1")
            if (e.id.isNotBlank()) sb.append(",\"id\":").append(jsonStr(e.id))
            sb.append('}')
        }
        sb.append("]}")
        return sb.toString()
    }

    /** JSON string literal with escaping (hand-rolled: no org.json on the JVM harness). */
    fun jsonStr(raw: String): String {
        val sb = StringBuilder("\"")
        for (ch in raw) {
            when (ch) {
                '"' -> sb.append("\\\"")
                '\\' -> sb.append("\\\\")
                '\n' -> sb.append("\\n")
                '\r' -> sb.append("\\r")
                '\t' -> sb.append("\\t")
                else -> if (ch.code < 0x20) sb.append(String.format("\\u%04x", ch.code)) else sb.append(ch)
            }
        }
        return sb.append('"').toString()
    }

    /**
     * Exact-match-first finder (the precision rule, same ordering as
     * JarvisAccessibilityService.clickText / NodeScorer): exact text >
     * exact description > starts-with text > starts-with description >
     * contains text > contains description. "Install" never hits
     * "Uninstall". Clickable nodes and short labels rank first inside a rank.
     */
    fun findMatches(elements: List<UiElement>, target: String): List<Match> {
        val q = target.trim()
        if (q.isEmpty()) return emptyList()
        val qLow = q.lowercase()
        val out = ArrayList<Match>()
        for (e in elements) {
            val t = e.text.trim()
            val d = e.contentDesc.trim()
            val rank = when {
                t.equals(q, ignoreCase = true) -> MatchRank.EXACT_TEXT
                d.equals(q, ignoreCase = true) -> MatchRank.EXACT_DESC
                t.lowercase().startsWith(qLow) -> MatchRank.STARTS_TEXT
                d.lowercase().startsWith(qLow) -> MatchRank.STARTS_DESC
                t.lowercase().contains(qLow) -> MatchRank.CONTAINS_TEXT
                d.lowercase().contains(qLow) -> MatchRank.CONTAINS_DESC
                else -> null
            } ?: continue
            out.add(Match(e, rank))
        }
        // Rank, then clickable first, then shortest label (least ambiguous).
        return out.sortedWith(
            compareBy<Match> { it.rank.ordinal }
                .thenByDescending { it.element.clickable }
                .thenBy { (it.element.text.ifBlank { it.element.contentDesc }).length }
        )
    }

    /**
     * NEXT-match selection — the no-double-tap invariant. Given the ranked
     * matches and the ids already tried, returns the first UNTRIED match,
     * or null when every candidate has been tried. The same element is
     * never returned twice.
     */
    fun nextMatch(matches: List<Match>, triedStableIds: Set<String>): UiElement? =
        matches.firstOrNull { it.element.stableId !in triedStableIds }?.element

    /**
     * Fingerprint of the visible screen: a hash over visible texts +
     * bounds. Cheap (no screenshot) and the basis of verify-after-every-tap.
     */
    fun fingerprint(elements: List<UiElement>): String {
        var h = 2166136261L // FNV-1a 32-bit, deterministic on every JVM
        fun mix(s: String) {
            for (ch in s) {
                h = h xor ch.code.toLong()
                h = (h * 16777619L) and 0xFFFFFFFFL
            }
            h = h xor 0x2FL; h = (h * 16777619L) and 0xFFFFFFFFL
        }
        val sorted = elements
            .filter { it.text.isNotBlank() || it.contentDesc.isNotBlank() }
            .sortedWith(compareBy({ it.top }, { it.left }, { it.text }, { it.contentDesc }))
        for (e in sorted) {
            mix(e.text); mix(e.contentDesc)
            mix("${e.left},${e.top},${e.right},${e.bottom}")
        }
        return h.toString(16)
    }

    enum class ScreenChange { CHANGED, UNCHANGED, AMBIGUOUS }

    /**
     * Verify-after-every-tap. Compares the tree before vs after an action.
     * - UNCHANGED: fingerprint identical — the tap did nothing; retry the
     *   NEXT matching element, never the same tap again.
     * - CHANGED: the target disappeared, or new text appeared.
     * - AMBIGUOUS: the screen differs only in clock/battery-like text or
     *   tiny bounds shifts — treat as "probably unchanged", re-check.
     * The agent never assumes a tap worked; only CHANGED counts as success.
     */
    fun verifyChange(
        before: List<UiElement>,
        after: List<UiElement>,
        targetText: String? = null
    ): ScreenChange {
        val beforeFp = fingerprint(before)
        val afterFp = fingerprint(after)
        if (beforeFp == afterFp) return ScreenChange.UNCHANGED
        val beforeTexts = before.map { it.text.ifBlank { it.contentDesc } }.filter { it.isNotBlank() }.toSet()
        val afterTexts = after.map { it.text.ifBlank { it.contentDesc } }.filter { it.isNotBlank() }.toSet()
        val targetGone = targetText != null && targetText.isNotBlank() &&
            beforeTexts.any { it.equals(targetText, ignoreCase = true) } &&
            afterTexts.none { it.equals(targetText, ignoreCase = true) }
        val newTexts = (afterTexts - beforeTexts).filter { !isVolatileText(it) }
        if (targetGone || newTexts.isNotEmpty()) return ScreenChange.CHANGED
        return ScreenChange.AMBIGUOUS
    }

    /** Clock / battery / signal text changes all the time — not a real change. */
    fun isVolatileText(text: String): Boolean {
        val t = text.trim()
        if (t.matches(Regex("\\d{1,2}:\\d{2}(:\\d{2})?\\s*([AP]M)?"))) return true
        if (t.matches(Regex("\\d{1,3}%"))) return true
        if (t.matches(Regex("\\d{1,2}:\\d{2}"))) return true
        return false
    }

    /**
     * Nearest tree node containing (or closest to) a normalised 0–1000
     * point — the cross-check for a VLM-grounded tap point. Returns null
     * when the nearest node centre is further than [maxDistance1000]
     * away, so a wild VLM point is never trusted blindly.
     */
    fun nearestNode(
        elements: List<UiElement>,
        x1000: Int, y1000: Int,
        screenW: Int, screenH: Int,
        maxDistance1000: Int = 120
    ): UiElement? {
        if (elements.isEmpty() || screenW <= 0 || screenH <= 0) return null
        val px = x1000 * screenW / 1000
        val py = y1000 * screenH / 1000
        var best: UiElement? = null
        var bestDist = Int.MAX_VALUE
        for (e in elements) {
            if (e.width <= 0 || e.height <= 0) continue
            // Inside the bounds: distance 0 — best possible cross-check.
            if (px in e.left..e.right && py in e.top..e.bottom) {
                val d = 0
                if (d < bestDist) { best = e; bestDist = d }
                continue
            }
            val dx = when {
                px < e.left -> e.left - px
                px > e.right -> px - e.right
                else -> 0
            }
            val dy = when {
                py < e.top -> e.top - py
                py > e.bottom -> py - e.bottom
                else -> 0
            }
            val dist1000 = ((kotlin.math.sqrt((dx * dx + dy * dy).toDouble()) / kotlin.math.max(screenW, screenH)) * 1000).toInt()
            if (dist1000 < bestDist) { best = e; bestDist = dist1000 }
        }
        if (best == null) return null
        // If the point is inside a node, bestDist is 0. Otherwise compare.
        return if (bestDist <= maxDistance1000) best else null
    }

    // ---------- blocked screens ----------

    enum class BlockCategory { BANKING, PAYMENT, CAPTCHA, TWO_FACTOR, BIOMETRIC, PASSWORD, SECURE_SCREEN }

    data class BlockedReason(val category: BlockCategory, val userMessage: String)

    /**
     * Blocked-package list, adapted from ClosePaw's
     * assets/security/app_tiers.json (BLOCKED tier): banking, trading /
     * crypto, payments, password managers, authenticators. The agent
     * never opens or drives these apps — it stops and tells the user.
     */
    val BLOCKED_PACKAGES: Set<String> = setOf(
        // banking
        "com.chase.sig.android", "com.bankofamerica.cashpromobile", "com.wf.wellsfargomobile",
        "com.citi.citimobile", "com.usaa.mobile.android.usaa", "com.schwab.mobile",
        "com.ally.MobileBanking", "com.capitalone.mobile", "com.discover.mobile",
        "com.tdameritrade.android",
        // trading / crypto
        "com.robinhood.android", "com.etrade.mobilepro.activity", "com.fidelity.android",
        "com.coinbase.android", "com.binance.dev", "piuk.blockchain.android",
        "com.kraken.trade", "io.metamask", "com.phantom",
        // payments
        "com.paypal.android.p2pmobile", "com.venmo", "com.squareup.cash",
        "com.zellepay.zelle", "com.google.android.apps.walletnfcrel", "com.samsung.android.spay",
        // password managers
        "com.onepassword.android", "com.lastpass.lpandroid", "com.bitwarden.android", "com.dashlane",
        // authenticators
        "com.google.android.apps.authenticator2", "com.authy.authy",
        "com.duosecurity.duomobile", "com.microsoft.msa.authenticator"
    )

    private val CAPTCHA_WORDS = listOf("captcha", "i'm not a robot", "i am not a robot", "verify you are human", "select all images", "select the images")
    private val TWO_FACTOR_WORDS = listOf("enter the code", "verification code", "6-digit code", "otp", "one-time password", "one time password", "2-step verification", "two-factor", "two factor", "verify it's you", "confirm it's you")
    private val BIOMETRIC_WORDS = listOf("fingerprint", "use fingerprint", "touch the sensor", "face id", "face unlock", "biometric", "scan your finger", "place your finger")
    private val PAYMENT_WORDS = listOf("upi pin", "enter upi", "card number", "cvv", "pay now", "confirm payment", "payment", "enter pin to pay", "proceed to pay")
    private val PASSWORD_WORDS = listOf("enter your password", "type your password", "password required", "re-enter password")

    /**
     * Blocked-screen detector. Returns a plain-language reason the user
     * must do this step themselves — the agent never attempts it.
     * Fingerprint / biometrics are ALWAYS the user's own job.
     */
    fun detectBlocked(
        packageName: String,
        screenTexts: List<String>,
        isSecureWindow: Boolean = false
    ): BlockedReason? {
        if (isSecureWindow) return BlockedReason(
            BlockCategory.SECURE_SCREEN,
            "This screen is protected (secure window) — I cannot see or tap it. Please do this step yourself."
        )
        if (packageName in BLOCKED_PACKAGES) {
            val cat = when {
                packageName.contains("authenticator", ignoreCase = true) ||
                    packageName in setOf("com.authy.authy", "com.duosecurity.duomobile", "com.microsoft.msa.authenticator") -> BlockCategory.TWO_FACTOR
                packageName.contains("paypal", ignoreCase = true) || packageName.contains("venmo", ignoreCase = true) ||
                    packageName.contains("cash", ignoreCase = true) || packageName.contains("zelle", ignoreCase = true) ||
                    packageName.contains("wallet", ignoreCase = true) || packageName.contains("spay", ignoreCase = true) -> BlockCategory.PAYMENT
                packageName.contains("password", ignoreCase = true) || packageName.contains("keepass", ignoreCase = true) ||
                    packageName.contains("bitwarden", ignoreCase = true) || packageName.contains("lastpass", ignoreCase = true) ||
                    packageName.contains("dashlane", ignoreCase = true) || packageName.contains("onepassword", ignoreCase = true) -> BlockCategory.PASSWORD
                else -> BlockCategory.BANKING
            }
            return BlockedReason(cat, blockedMessage(cat, packageName))
        }
        val joined = screenTexts.joinToString(" ").lowercase()
        fun hits(words: List<String>) = words.any { joined.contains(it) }
        return when {
            hits(BIOMETRIC_WORDS) -> BlockedReason(
                BlockCategory.BIOMETRIC,
                "This step needs your fingerprint or face — only you can do it. Please unlock / confirm with your finger or face, then tell me to continue."
            )
            hits(CAPTCHA_WORDS) -> BlockedReason(
                BlockCategory.CAPTCHA,
                "There is a CAPTCHA on this screen — I cannot solve it. Please solve it yourself, then tell me to continue."
            )
            hits(TWO_FACTOR_WORDS) -> BlockedReason(
                BlockCategory.TWO_FACTOR,
                "This step needs a verification code (OTP / 2FA) — only you have it. Please enter the code yourself, then tell me to continue."
            )
            hits(PAYMENT_WORDS) -> BlockedReason(
                BlockCategory.PAYMENT,
                "This is a payment step — I never pay or enter payment details on my own. Please complete the payment yourself."
            )
            hits(PASSWORD_WORDS) -> BlockedReason(
                BlockCategory.PASSWORD,
                "This step asks for a password — I will not type passwords on a secure screen. Please enter it yourself, then tell me to continue."
            )
            else -> null
        }
    }

    private fun blockedMessage(cat: BlockCategory, pkg: String): String = when (cat) {
        BlockCategory.BANKING -> "This is a banking app ($pkg) — I never drive banking apps. Please do this step yourself in the app."
        BlockCategory.PAYMENT -> "This is a payment app ($pkg) — I never make payments on my own. Please do this step yourself."
        BlockCategory.TWO_FACTOR -> "This is an authenticator app ($pkg) — verification codes are yours only. Please do this step yourself."
        BlockCategory.PASSWORD -> "This is a password manager ($pkg) — I never open password vaults. Please do this step yourself."
        else -> "This app ($pkg) is blocked for the on-screen agent. Please do this step yourself."
    }
}
