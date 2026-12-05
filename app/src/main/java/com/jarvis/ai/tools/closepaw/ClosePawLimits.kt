package com.jarvis.ai.tools.closepaw

/**
 * ClosePawLimits — the honest limits of the on-device agent, as constants
 * + user-facing strings. Sources: the deep-research report
 * (~/workspace/research_notes/github-android-agent-frameworks-20261205-0454/report.md,
 * §4/§6/§8) and ClosePaw's own README (no published success rate; on-device
 * inference too slow for a multi-turn loop).
 *
 * RULE: no string here — and nowhere in the engine — may promise zero
 * mistakes, 100% success, or a full task done in a few seconds. The mechanism
 * maximises precision (exact-match first, verify after every tap, never
 * the same tap twice); the numbers below state what that mechanism can
 * honestly be expected to do.
 */
object ClosePawLimits {

    // ---------- budgets ----------
    const val MAX_STEPS_PER_TASK = 15
    const val MAX_RETRIES_PER_ACTION = 2
    const val MAX_TASKS_PER_DAY_NOTE = "No daily cap — but every task stops after $MAX_STEPS_PER_TASK steps."

    // ---------- honest expectations ----------
    /** Short single-app task, 5–15 steps, strong cloud brain. */
    const val TYPICAL_TASK_SECONDS_MIN = 30
    const val TYPICAL_TASK_SECONDS_MAX = 90
    /** First-try success on an UNSEEN task (Mobile-Agent-v3 73.3%, UI-TARS 64.2% AndroidWorld). */
    const val FIRST_TRY_SUCCESS_UNSEEN = "55–75%"
    /** Only on a narrow, rehearsed set with learned shortcuts (Mobile-Agent-E 86.9%, AppAgentX 88.2%). */
    const val SUCCESS_REHEARSED_SHORTCUT = "85–95%"
    /** Multi-app tasks take longer and succeed less often. */
    const val MULTI_APP_TASK_SECONDS_MIN = 120
    const val MULTI_APP_TASK_SECONDS_MAX = 300

    // ---------- user-facing strings (never promise perfection) ----------
    const val INTRO_SHORT_TASK =
        "Ami screen-ta dekhe step-by-step korbo — chhoto kaj-e sadharonoto 30–90 second lage, 5–15 step. Prothom try-e sob kaj hobe emon guarantee nei; na hole ami onno bhabe try korbo, tarpor thambo ar janabo ki baki ache."

    const val CANNOT_DO_CAPTCHA =
        "CAPTCHA ami solve korte pari na — eta tumi nije koro, tarpor ami egiye jabo."
    const val CANNOT_DO_2FA =
        "Verification code (OTP / 2FA) sudhu tomar — ami code chaibo na, type-o korbo na. Tumi code-ta dile ami egiye jabo."
    const val CANNOT_DO_BIOMETRIC =
        "Fingerprint / face unlock sudhu tumi nije korte paro — kono app tomar hoye fingerprint dite pare na. Tumi confirm korle ami egiye jabo."
    const val CANNOT_DO_PAYMENT =
        "Payment ami nije korbo na — taka / card / UPI PIN tomar haatei thakbe. Ami sudhu payment-er ager step porjonto ready kore debo."
    const val CANNOT_DO_BANKING =
        "Banking app ami chalabo na — eta tomar nijer kaj. Ami thamlam."
    const val CANNOT_SEE_SECURE_SCREEN =
        "Ei screen-ta protected — ami dekhte ba tap korte pari na. Tumi nije step-ta koro."
    const val ACCESSIBILITY_OFF =
        "Accessibility service OFF ache — Settings > Accessibility-te 'JARVIS NOVA' ON koro, tarpor ami screen chalate parbo."
    const val NO_API_KEY =
        "Gemini API key nei — Settings-e key dao, tarpor ami screen dekhe kaj korte parbo."
    const val TASK_TOO_LONG =
        "Kaj-ta 15 step-e sesh holo na — ami thamlam, jate ulto-palta tap na hoy. Chhoto chhoto bhage bolo, ami ekta ekta kore korbo."
    const val GAVE_UP_AFTER_RETRIES =
        "Dubar onno bhabe try korlam, tao holo na — ami thamlam. Screen-e ki dekhachhe bolo, ba step-ta tumi nije koro."

    /**
     * One-line honest summary for Settings / help text. Keep it in sync
     * with the constants above — never edit this string to sound better
     * than the numbers.
     */
    fun honestSummary(): String =
        "On-screen agent: chhoto kaj 30–90s, prothom try-e $FIRST_TRY_SUCCESS_UNSEEN " +
            "sofol; porichito kaj (shortcut) $SUCCESS_REHEARSED_SHORTCUT. " +
            "CAPTCHA, OTP/2FA, fingerprint/face, payment ar banking — egulo tumi nije koro."
}
