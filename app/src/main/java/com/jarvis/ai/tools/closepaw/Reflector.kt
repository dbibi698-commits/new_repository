package com.jarvis.ai.tools.closepaw

/**
 * Reflector — the Mobile-Agent-v2 Reflection Agent, ported to Kotlin.
 *
 * Source: X-PLUG/MobileAgent (MIT, 9,427 stars), Mobile-Agent-v2
 * (NeurIPS 2024): the Reflection Agent compares the before/after
 * screenshots and classifies each action as erroneous / ineffective /
 * correct. Erroneous actions revert the page; ineffective ones are
 * re-executed (with a different strategy — see AgentLoop).
 *
 * This is a PORT of the logic, not a line-by-line translation:
 * Mobile-Agent is Python + ADB + pure vision (screenshots + OCR).
 * Jarvis runs in-app: the "screenshots" here are the accessibility
 * tree (fingerprint + visible texts) plus, when the pure signals are
 * ambiguous, one Gemini vision verdict on a real screenshot
 * ([reflectPrompt] / [VisionGrounding.buildVerifyPrompt]).
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object Reflector {

    enum class Verdict {
        /** The expected change happened — move on to the next step. */
        CORRECT,
        /** The screen did not change at all — retry with a different strategy. */
        INEFFECTIVE,
        /** The screen changed, but WRONGLY (wrong app, wrong page, error
         *  dialog, tapped the wrong thing) — revert (BACK) and re-plan. */
        ERRONEOUS,
        /** Pure signals cannot decide — ask the vision brain once. */
        UNCERTAIN
    }

    /** What the reflection concluded, plus the evidence in plain words. */
    data class Reflection(
        val verdict: Verdict,
        val evidence: String,
        /** True when the engine should press BACK once before re-planning. */
        val revert: Boolean = false
    )

    private val ERROR_WORDS = listOf(
        "error", "failed", "something went wrong", "try again", "oops",
        "not found", "couldn't", "could not", "invalid", "denied",
        "ভুল", "ব্যর্থ", "ত্রুটি", "পাওয়া যায়নি", "হয়নি"
    )

    /**
     * Pure reflection from tree signals only (no model call — fast path).
     *
     * [beforeFp]/[afterFp] are [ScreenVision.fingerprint] values,
     * [beforeTexts]/[afterTexts] the visible texts, [expectedTarget] the
     * text the action was meant to act on (may be null), [beforePkg]/
     * [afterPkg] the foreground package before/after.
     */
    fun reflect(
        beforeFp: String,
        afterFp: String,
        beforeTexts: List<String>,
        afterTexts: List<String>,
        expectedTarget: String?,
        beforePkg: String,
        afterPkg: String
    ): Reflection {
        // 1. Nothing changed at all → ineffective, full stop.
        if (beforeFp == afterFp) {
            return Reflection(
                Verdict.INEFFECTIVE,
                "Screen bodlayni — tap-ta kaj koreni."
            )
        }
        val joinedAfter = afterTexts.joinToString(" ").lowercase()
        // 2. Landed in a different app than the task was in → wrong tap.
        if (beforePkg.isNotBlank() && afterPkg.isNotBlank() && beforePkg != afterPkg) {
            // Opening a new app CAN be the expected outcome (OPEN_APP / a link).
            // It is only erroneous when the new package has nothing to do
            // with the expected target.
            val target = expectedTarget?.lowercase().orEmpty()
            if (target.isBlank() || !joinedAfter.contains(target)) {
                return Reflection(
                    Verdict.ERRONEOUS,
                    "Onno app khule gelo ($beforePkg → $afterPkg) — vul tap hoyeche, pichone jachhi.",
                    revert = true
                )
            }
        }
        // 3. An error dialog / error page appeared → the action went wrong.
        if (ERROR_WORDS.any { joinedAfter.contains(it) }) {
            return Reflection(
                Verdict.ERRONEOUS,
                "Screen-e error dekhachhe — step-ta vul pothe gelo, pichone jachhi.",
                revert = true
            )
        }
        // 4. The expected target is gone from the screen AND no new
        //    expected content appeared → ambiguous, let vision decide.
        //    (e.g. a tap that opened a loading spinner: changed, but
        //    nothing meaningful yet — not yet wrong, not yet right.)
        val target = expectedTarget?.lowercase().orEmpty()
        if (target.isNotBlank()) {
            val beforeHas = beforeTexts.joinToString(" ").lowercase().contains(target)
            val afterHas = joinedAfter.contains(target)
            if (beforeHas && !afterHas) {
                // Target was there, now gone, and nothing errored:
                // most likely CORRECT (tapped it and moved on), unless the
                // screen looks like a dead end — vision decides below.
                return Reflection(Verdict.UNCERTAIN, "Target screen theke gelo, kintu ki holo bujhte parchi na.")
            }
        }
        // 5. Screen changed, no error, no wrong app → correct.
        return Reflection(Verdict.CORRECT, "Screen bodleche, jemon asha korechilam.")
    }

    /**
     * Prompt for the one Gemini vision verdict used when [reflect] returns
     * UNCERTAIN. The engine asks the vision brain (screenshot + this
     * prompt) and parses the answer with
     * [VisionGrounding.parseVerifyResponse] — one extra model call only
     * on the ambiguous path, never on every step (fast requirement).
     */
    fun reflectPrompt(task: String, actionDesc: String, beforeDesc: String, afterDesc: String): String =
        VisionGrounding.buildVerifyPrompt(task, actionDesc, beforeDesc, afterDesc)

    /** Maps a vision verdict onto a [Verdict] (used after the vision call). */
    fun fromVision(changed: Boolean, expectedSeen: Boolean): Verdict = when {
        !changed -> Verdict.INEFFECTIVE
        changed && expectedSeen -> Verdict.CORRECT
        else -> Verdict.UNCERTAIN
    }
}
