package com.jarvis.ai.tools

import org.json.JSONArray
import org.json.JSONObject

/**
 * FallbackBrains — free fallback brains for when Gemini is
 * quota-exhausted (429) or down (5xx). PURE request builders +
 * response parsers (no Android imports, JVM-testable); the caller
 * (GeminiChat) executes them with OkHttp.
 *
 * VERDICT (free-API research, verified live 2026-12-05,
 * ~/workspace/research_notes/best-free-llm-apis-20261205-0522/report.md):
 *  - PRIMARY stays Google Gemini (4 Hydrogen first, 3.8 Flash fallback).
 *  - GROQ — `openai/gpt-oss-120b`, OpenAI-compatible
 *    (https://api.groq.com/openai/v1), free tier 30 RPM / 1,000 RPD /
 *    8k TPM / 200k TPD, no card, free-account key. TEXT ONLY (no vision
 *    chat model on the free tier). Fast text fallback.
 *  - OPENROUTER :free — `nvidia/nemotron-3.5-super-vl:free`,
 *    OpenAI-compatible (https://openrouter.ai/api/v1), 50 requests/day
 *    total across all :free models, 20 RPM, no card. VISION fallback
 *    (screenshots/documents/video, 1M ctx). Lineup ROTATES every few
 *    weeks — if this model id stops working, check the live models API.
 *
 * NEVER primary, NEVER when their keys are blank (dormant). NEVER:
 * Mistral (free API gone Nov 2026), Together/Hugging Face (no free
 * tier), DeepSeek API (paid). Honest limits: Groq 200k tokens/day ≈
 * 50–100 short turns; OpenRouter 50 requests/day is a hard wall — a
 * normal day of chatting exceeds it, so it is an emergency fallback,
 * not a second primary.
 */
object FallbackBrains {

    // ---------- Groq (fast text fallback) ----------

    const val GROQ_BASE = "https://api.groq.com/openai/v1"
    const val GROQ_MODEL = "openai/gpt-oss-120b"

    /** OpenAI-compatible chat-completions body for Groq (text only). */
    fun groqRequestBody(messages: List<Pair<String, String>>): String {
        val arr = JSONArray()
        for ((role, content) in messages) {
            arr.put(JSONObject().put("role", role).put("content", content))
        }
        return JSONObject()
            .put("model", GROQ_MODEL)
            .put("messages", arr)
            .put("temperature", 0.7)
            .put("max_tokens", 2048)
            .toString()
    }

    // ---------- OpenRouter :free (vision fallback) ----------

    const val OPENROUTER_BASE = "https://openrouter.ai/api/v1"
    const val OPENROUTER_VISION_MODEL = "nvidia/nemotron-3.5-super-vl:free"

    /**
     * OpenAI-compatible chat-completions body for OpenRouter vision:
     * text + base64 JPEG image parts. [imageBase64] may be null (text-only).
     */
    fun openRouterRequestBody(messages: List<Pair<String, String>>, imageBase64: String?): String {
        val arr = JSONArray()
        for ((role, content) in messages) {
            val parts = JSONArray().put(JSONObject().put("type", "text").put("text", content))
            if (role == "user" && imageBase64 != null) {
                parts.put(
                    JSONObject().put("type", "image_url").put("image_url",
                        JSONObject().put("url", "data:image/jpeg;base64,$imageBase64"))
                )
            }
            arr.put(JSONObject().put("role", role).put("content", parts))
        }
        return JSONObject()
            .put("model", OPENROUTER_VISION_MODEL)
            .put("messages", arr)
            .put("temperature", 0.7)
            .put("max_tokens", 2048)
            .toString()
    }

    // ---------- shared response parsing ----------

    /** Extracts choices[0].message.content from an OpenAI-compatible reply; null when absent/malformed. */
    fun parseChatCompletionsResponse(body: String?): String? {
        if (body.isNullOrBlank()) return null
        return runCatching {
            val choices = JSONObject(body).optJSONArray("choices") ?: return null
            if (choices.length() == 0) return null
            val content = choices.optJSONObject(0)?.optJSONObject("message")?.optString("content")
            content?.takeIf { it.isNotBlank() }
        }.getOrNull()
    }

    /** True when this HTTP status means "try the next fallback" (rate-limit / server / overload). */
    fun isRetryableStatus(code: Int): Boolean = code == 429 || code >= 500

    /** Plain-words label for a fallback reply (the user must know it did not come from Gemini). */
    fun fallbackNote(provider: String): String = when (provider) {
        "groq" -> "(Groq fallback — Gemini quota sesh chilo, tai Groq diye uttor dilam. Tool use ei reply-te nei.)"
        "openrouter" -> "(OpenRouter fallback — Gemini quota sesh chilo, tai OpenRouter vision diye dekhlam. Tool use ei reply-te nei.)"
        else -> "(Fallback brain diye uttor dilam.)"
    }
}
