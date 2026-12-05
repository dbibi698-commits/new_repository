package com.jarvis.ai.tools

/**
 * v1.9.8 — Python run protocol (pure Kotlin, no Android imports).
 *
 * HONEST FACT: the phone has NO full Python runtime — no CPython in the
 * APK, and no Kotlin Python-subset interpreter is pretending to be one.
 * The REAL Python path is the PAIRED PC (Mark-LVII, which IS Python):
 * the phone sends the code through the existing relay
 * (kind = "python_run"), Mark runs it, and the result comes back as a
 * relay "result" whose text starts with "PYRUN:<runId>\n". If no PC is
 * paired or the PC is offline, the card and the result say so plainly
 * instead of faking a run.
 *
 * Code travels as plaintext relay text (like results): the PC must run
 * it as-is, and only kind="text" is E2E-encrypted on this relay.
 */
object PythonRun {

    /** Relay kind the phone sends to the paired PC. */
    const val RELAY_KIND = "python_run"

    /** Result prefix the PC must echo: "PYRUN:<runId>\n<output>". */
    const val RESULT_PREFIX = "PYRUN:"

    /** How long the phone waits for the PC's result before giving up.
     * v1.9.11 BUG F: was 60_000 — exactly the generic tool timeout, so the
     * generic timeout won the race and the plain relay message never showed.
     * 55 s lets the relay message win. */
    const val RESULT_TIMEOUT_MS = 55_000L

    /** Relay file cap — a project zip bigger than this cannot be sent. */
    const val RELAY_FILE_MAX_BYTES = 2L * 1024 * 1024

    /** Max code size in one run (relay message limit). */
    const val MAX_CODE_CHARS = 100_000

    /** New run id: "py" + base36 millis + 3 random digits. */
    fun newRunId(): String =
        "py" + System.currentTimeMillis().toString(36) +
            (0..999).random().toString().padStart(3, '0')

    /** JSON payload for a single code run: {"run_id","mode":"code","code"}. */
    fun buildCodePayload(runId: String, code: String): String =
        "{\"run_id\":\"${jsonEscape(runId)}\",\"mode\":\"code\",\"code\":\"${jsonEscape(code)}\"}"

    /** JSON payload for a project run: {"run_id","mode":"project","file","entry"}. */
    fun buildProjectPayload(runId: String, fileName: String, entry: String): String =
        "{\"run_id\":\"${jsonEscape(runId)}\",\"mode\":\"project\",\"file\":\"${jsonEscape(fileName)}\",\"entry\":\"${jsonEscape(entry)}\"}"

    /** Output from a "PYRUN:<runId>\n<output>" result, or null if it is not this run's result. */
    fun parseResult(text: String, runId: String): String? {
        val prefix = "$RESULT_PREFIX$runId\n"
        return if (text.startsWith(prefix)) text.removePrefix(prefix) else null
    }

    /** True when a relay result text is a Python run result (any run). */
    fun isPythonResult(text: String): Boolean = text.startsWith(RESULT_PREFIX)

    /** The run id inside a "PYRUN:<runId>\n..." result, or null. */
    fun resultRunId(text: String): String? {
        if (!text.startsWith(RESULT_PREFIX)) return null
        return text.removePrefix(RESULT_PREFIX).substringBefore("\n").trim().takeIf { it.isNotBlank() }
    }

    /** Plain-words message when no PC is paired/online. */
    fun offlineMessage(): String =
        "💻 PC connected nei — Python PC-te run hobe; phone-e direct Python runtime nei. " +
            "Age Settings > PC Pairing theke PC app-er QR scan koro, PC online rakho, tarpor abar Run chapo."

    /** Code must be non-blank and within the relay size limit. */
    fun isValidCode(code: String): Boolean = code.isNotBlank() && code.length <= MAX_CODE_CHARS

    /** A runnable first example for the editor. */
    fun sampleCode(): String =
        "print('Hello from Jarvis PC!')\n" +
            "for i in range(1, 6):\n" +
            "    print(i, i * i)\n"

    /** Plain-words note shown in the Python section (how the run works). */
    fun aboutText(): String =
        "Python phone-e direct cholbe na — phone-er kono CPython runtime nei. " +
            "Code-ta pair kora PC-te (Mark-LVII) pathano hoy, PC-te Python run hoy, ar result ekhane fire ase. " +
            "PC offline thakle run hobe na. Project: ZIP (2 MB porjonto) pathiye main.py run korano jay."

    /** Timeout message when the PC never answers. */
    fun timeoutMessage(): String =
        "⏳ PC theke uttor elo na (55s) — PC online ache kina dekho, ar Mark-LVII-te Python run handler cholche kina. " +
            "PC-te code pouchay ni ba run hoy ni."

    internal fun jsonEscape(s: String): String {
        val sb = StringBuilder()
        for (c in s) {
            when (c) {
                '"' -> sb.append("\\\"")
                '\\' -> sb.append("\\\\")
                '\n' -> sb.append("\\n")
                '\r' -> sb.append("\\r")
                '\t' -> sb.append("\\t")
                '\b' -> sb.append("\\b")
                '\u000C' -> sb.append("\\f")
                else -> if (c.code < 0x20) sb.append(String.format("\\u%04x", c.code)) else sb.append(c)
            }
        }
        return sb.toString()
    }
}
