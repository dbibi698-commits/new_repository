package com.jarvis.ai.tools

import org.json.JSONObject

/**
 * v1.9.11 — chat-model policy (pure, JVM-testable).
 *
 * ROOT CAUSE of "Jarvis thinks, then never answers" (found by code audit
 * 2026-12-05): the default chat model was `gemini-4-argon`, and Google's
 * own pricing page says plainly: "Gemini 4 Argon is not available on the
 * Free tier." The user's key is a free-tier AI Studio key, so EVERY chat
 * call failed — and GeminiChat swallowed the HTTP error (see the
 * isSuccessful fix in GeminiChat.call), so the user only ever saw "✓".
 *
 * BRAIN DECISION (free-API research, verified live 2026-12-05,
 * ~/workspace/research_notes/best-free-llm-apis-20261205-0522/report.md):
 * Google Gemini stays the brain — `gemini-4-hydrogen` FIRST (verified
 * "Free of charge" on Google's pricing page), `gemini-3.8-flash` as the
 * fallback. Gemini 4 Argon is DEPRECATED (from 15 Dec 2026 requests
 * auto-route to Carbon at Carbon rates) — never call it. Carbon/Neon
 * and 3.1 Pro Preview are paid-only. Groq (gpt-oss-120b) and OpenRouter
 * :free (Nemotron 3.5 Super VL) are TEXT/VISION FALLBACKS ONLY, used
 * when Gemini is quota-exhausted AND their free keys are stored
 * (see FallbackBrains) — never the primary brain.
 *
 * The fix has four layers:
 *  1. the default is now a free-tier model (gemini-4-hydrogen);
 *  2. a stored paid-only model self-heals to the free model on first use;
 *  3. a 400/403/404 from the API retries once with the fallback free model;
 *  4. a 429/5xx (quota/server) tries the free fallbacks (Groq/OpenRouter)
 *     when their keys exist, instead of failing outright.
 * Nothing here touches the network — only names, sets and JSON parsing.
 */
object ChatModelPolicy {

    /** Default chat model — free tier, so a free key always works. */
    const val FREE_CHAT_MODEL = "gemini-4-hydrogen"

    /** Fallback free model when the primary is refused (400/403/404). */
    const val FREE_FALLBACK_MODEL = "gemini-3.8-flash"

    /** Models Google lists as paid-only (no free tier). Kept in sync with
     * the Gemini API pricing page (checked 2026-12-05). Argon is also
     * DEPRECATED from 15 Dec 2026 (auto-routes to Carbon at Carbon rates). */
    val PAID_ONLY_MODELS: Set<String> = setOf(
        "gemini-4-argon",
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-argon-cyber-permissive",
        "gemini-4-carbon-cyber-permissive",
        "gemini-3.1-pro-preview"
    )

    /** True when this model needs a billing account (no free tier). */
    fun isPaidOnly(model: String): Boolean =
        PAID_ONLY_MODELS.contains(model.trim().lowercase())

    /**
     * The model to actually call: blank or paid-only stored values heal to
     * the free model; anything else is used exactly as stored (the user
     * may have a billing account and want Argon on purpose).
     */
    fun resolveChatModel(stored: String): String {
        val m = stored.trim()
        if (m.isEmpty()) return FREE_CHAT_MODEL
        if (isPaidOnly(m)) return FREE_CHAT_MODEL
        return m
    }

    /** Plain-words line for the Settings "Test key" toast. */
    fun chatModelStatus(model: String): String {
        val m = model.trim()
        return if (m.isEmpty()) "Chat model: (khali) — $FREE_CHAT_MODEL use hobe."
        else if (isPaidOnly(m)) "⚠️ Chat model '$m' PAID-ONLY — free key-te cholbe na; $FREE_CHAT_MODEL use hobe."
        else "Chat model: $m"
    }

    /** One parsed Gemini API error body (or null when it is not one). */
    data class ApiError(val code: Int, val message: String, val status: String)

    /** Parse `{"error":{"code":400,"message":"...","status":"..."}}`. */
    fun parseErrorBody(body: String?): ApiError? {
        if (body.isNullOrBlank()) return null
        return runCatching {
            val err = JSONObject(body).optJSONObject("error") ?: return null
            val code = err.optInt("code", 0)
            if (code == 0) return null
            ApiError(code, err.optString("message").ifBlank { "Unknown error" }, err.optString("status"))
        }.getOrNull()
    }

    /**
     * True when this failure is worth one retry with the fallback free
     * model: the API refused the call (bad key for this model / model
     * not available / model not found) and we were not already on the
     * fallback model.
     */
    fun shouldFallbackToFree(error: ApiError?, model: String): Boolean {
        if (error == null) return false
        if (model.trim() == FREE_FALLBACK_MODEL) return false
        return error.code == 400 || error.code == 403 || error.code == 404
    }

    /** The Gemini fallback for [model] (hydrogen → flash; flash → none). */
    fun fallbackModelFor(model: String): String? = when (model.trim()) {
        FREE_CHAT_MODEL -> FREE_FALLBACK_MODEL
        else -> null
    }

    /** True for quota/server failures (429/5xx): retrying Gemini right now
     * will not help — the caller should try the free fallbacks (Groq /
     * OpenRouter) when their keys exist, else surface the error. */
    fun isQuotaOrServerError(error: ApiError?): Boolean {
        if (error == null) return false
        return error.code == 429 || error.code >= 500
    }

    /** Plain-words text for a surfaced API error (never a bare "✓"). */
    fun errorText(error: ApiError?): String =
        if (error == null) "Gemini error: karon jana gelo na — abar bolo."
        else "Gemini error (${error.code}): ${error.message}"
}
