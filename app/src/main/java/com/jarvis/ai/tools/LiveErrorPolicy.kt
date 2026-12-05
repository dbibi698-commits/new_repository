package com.jarvis.ai.tools

import org.json.JSONObject

/**
 * v1.9.11 — Gemini Live error policy (pure, JVM-testable).
 *
 * Two voice-path bugs found by code audit 2026-12-05:
 *  1. a bad/expired API key made the Live WebSocket handshake fail with
 *     HTTP 401 — and LiveSession treated it like any network flap: it
 *     reconnected forever ("Connection lost, reconnecting…"), never
 *     telling the user the key itself is the problem;
 *  2. a server-side setup rejection arrives as a JSON `{"error": ...}`
 *     message, which handle() silently dropped (no serverContent) — the
 *     mic streamed into the void while the UI said LISTENING.
 * This file decides, from a code / error body, whether to reconnect and
 * what plain-words message the user must hear. No network here.
 */
object LiveErrorPolicy {

    /** Auth failures (bad / expired / revoked key) must NEVER reconnect —
     * retrying them is a pointless loop. Anything else may retry. */
    fun shouldReconnect(httpCode: Int?): Boolean =
        httpCode != 401 && httpCode != 403

    /** Plain-words message for an auth failure, or null when it is not one. */
    fun authErrorMessage(httpCode: Int?): String? = when (httpCode) {
        401 -> "Gemini API key-ta thik noy ba expire hoye geche (401) — Settings-e shudhu Gemini API key box-e notun key bosao, tarpor abar bolo."
        403 -> "Gemini API key diye Live voice cholbe na (403) — key-ta thik ache kina dekho, ba notun free key banao Settings-e."
        else -> null
    }

    /** Parse a Live server `{"error":{"code":...,"message":"..."}}` message. */
    fun parseServerError(raw: String?): Pair<Int, String>? {
        if (raw.isNullOrBlank()) return null
        return runCatching {
            val err = JSONObject(raw).optJSONObject("error") ?: return null
            val code = err.optInt("code", 0)
            val msg = err.optString("message").ifBlank { return null }
            code to msg
        }.getOrNull()
    }

    /** Plain-words text for a Live server error. */
    fun serverErrorText(code: Int, message: String): String =
        "Gemini Live error ($code): $message"
}
