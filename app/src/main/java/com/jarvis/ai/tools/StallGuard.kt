package com.jarvis.ai.tools

/**
 * v1.9.10 — THINKING-HANG fix. Pure, JVM-testable stall logic.
 *
 * ROOT CAUSE (found by auditing every stuck path, 2026-11-18): the v1.9.9
 * "fast reply" fix put 30 s / 60 s timeouts on Gemini's OWN HTTP clients,
 * but it never touched the TOOL path — and that is where Jarvis actually
 * hangs:
 *  - ToolExecutor.run() ran EVERY tool on Dispatchers.Main, and tools do
 *    blocking network I/O (OkHttp execute(), 60 s each) plus Thread.sleep
 *    poll loops (ApkBuilder polls GitHub Actions up to ~4 min). While a
 *    tool runs, the Main thread is blocked — so the MainActivity 60 s
 *    watchdog (lifecycleScope = Main) can NEVER run: no fallback, no
 *    cancel, "…" stays on screen forever, then ANR / "stops entirely"
 *    after 1–2 min (sometimes 5–10 min on long tool chains: up to 30
 *    Gemini steps x blocking tools).
 *  - Live sendText() silently dropped text when the socket was not ready.
 *  - A quiet-but-dead Live WebSocket (no onFailure/onClosed) left
 *    ready=true while the mic streamed into the void — no reply, no error.
 *  - The TTS stuck watchdog's identity check was defeated by onStart()
 *    overwriting ttsSpeakingSince, and the ElevenLabs callback could
 *    never fire, leaving voice silent with no fallback.
 *
 * THE FIX (wired in ToolExecutor / GeminiChat / LiveSession /
 * AssistantService / MainActivity):
 *  1. Tools run on Dispatchers.IO (only run_javascript stays on Main —
 *     it creates a WebView, which Android requires on the UI thread).
 *     The Main thread is NEVER blocked by a tool again, so the watchdog
 *     can always fire.
 *  2. Hard per-tool timeout (60 s; 300 s for the build/deploy tools
 *     that legitimately poll for minutes).
 *  3. Stall speaker: 15 s with no output -> speak "bujhechi, ektu somoy
 *     lagche" aloud + retry once, then a plain fallback reply.
 *  4. Live dead-socket guard: mic hears voice but the server sends
 *     nothing for 15 s -> reconnect + notify.
 *  5. TTS stuck recovery fixed (per-utterance token) + ElevenLabs
 *     no-callback fallback (25 s) + speak() ERROR immediate retry.
 *  6. A cancelled Gemini job rethrows CancellationException instead of
 *     delivering a stale reply after the watchdog already answered.
 *  7. SSE stream gets an absolute 90 s deadline (a trickling stream
 *     must not stall forever even though each read has a 60 s timeout).
 *
 * NEVER leave the user with silence — always show or speak SOMETHING.
 */
object StallGuard {

    /** No output for this long -> speak the stall line aloud. */
    const val STALL_SPEAK_MS = 15_000L

    /** Normal tools get this long, total, before the tool call is cut off. */
    const val TOOL_TIMEOUT_MS = 60_000L

    /** Build/deploy tools legitimately poll for minutes — they get this long. */
    const val LONG_TOOL_TIMEOUT_MS = 300_000L

    /** Tools that poll remote builds/deploys (up to ~4 min by design). */
    val LONG_TOOLS: Set<String> = setOf(
        "build_apk", "build_bundle", "build_exe", "build_gradle_apk",
        "build_ios", "check_build", "gradle_build", "render_deploy",
        "agent_task", "build_project"
    )

    /** ElevenLabs voice: no callback in this long -> fall back to phone TTS. */
    const val ELEVEN_TIMEOUT_MS = 25_000L

    /** SSE stream: absolute deadline for one Gemini call, even if it trickles. */
    const val SSE_DEADLINE_MS = 90_000L

    /** How long the server may stay silent after the mic heard the user speak. */
    const val LIVE_SOCKET_SILENCE_MS = 15_000L

    /** Hard timeout for one tool call (long tools get the longer budget). */
    fun toolTimeoutMs(toolName: String): Long =
        if (toolName in LONG_TOOLS) LONG_TOOL_TIMEOUT_MS else TOOL_TIMEOUT_MS

    /** Plain-words message when a tool call is cut off by its timeout. */
    fun toolTimeoutMessage(toolName: String): String =
        "⏱ '$toolName' ${toolTimeoutMs(toolName) / 1000} second-e sesh holo na — timeout hoye geche. " +
            "Abar try koro; build/deploy hole PC-te ba pore abar koro."

    /** Spoken stall line — Jarvis tells the user it heard them and is retrying. */
    fun stallSpeakLine(mode: String): String = when (mode) {
        "girlfriend" -> "Bujhechi jaan, ektu somoy lagche — abar try korchi, ektu dhoirjo dharo."
        "comedy" -> "Bujhechi, ektu somoy lagche — magic-ta ektu deri hocche, abar try korchi."
        "boss" -> "Bujhechi, boss — ektu somoy lagche, abar try korchi."
        else -> "Bujhechi, ektu somoy lagche — abar try korchi, ektu dhoirjo dharo."
    }

    /** Stall #attempt (0-based) gets one retry; after that, give the plain fallback. */
    fun shouldRetryStall(attempt: Int): Boolean = attempt == 0

    /**
     * True when the Live socket is dead-quiet: the mic heard the user speak
     * (lastVoiceAt) but the server has sent NOTHING since that speech.
     * Normal case is false — the server transcribes/replies within seconds.
     * When the user is silent (lastVoiceAt == 0) it is never dead: an idle
     * Live session legitimately receives nothing for minutes.
     */
    fun isLiveSocketDead(lastVoiceAtMs: Long, lastServerMsgAtMs: Long, nowMs: Long): Boolean {
        if (lastVoiceAtMs <= 0L) return false
        if (nowMs - lastVoiceAtMs < LIVE_SOCKET_SILENCE_MS) return false
        return lastServerMsgAtMs < lastVoiceAtMs
    }

    /** True when the TTS engine may be retried (only once per utterance). */
    fun ttsShouldRetry(alreadyRetried: Boolean): Boolean = !alreadyRetried

    /** True when an SSE stream has run past its absolute deadline. */
    fun sseExceeded(startedAtMs: Long, nowMs: Long): Boolean =
        nowMs - startedAtMs > SSE_DEADLINE_MS
}
