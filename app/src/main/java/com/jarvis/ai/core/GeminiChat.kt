package com.jarvis.ai.core

import android.content.Context
import android.util.Base64
import com.jarvis.ai.tools.ChatModelPolicy
import com.jarvis.ai.tools.FallbackBrains
import com.jarvis.ai.tools.ToolDefs
import com.jarvis.ai.tools.ToolExecutor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/** Text chat agent: Gemini (latest model) with function calling, loops until the phone task is done. */
class GeminiChat(private val ctx: Context) {
    companion object {
        val http: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(30, TimeUnit.SECONDS).readTimeout(60, TimeUnit.SECONDS).writeTimeout(60, TimeUnit.SECONDS)
            .pingInterval(20, TimeUnit.SECONDS).build()
        /** v1.9.9: hard 30 s timeouts for one-shot calls (quick) — never hang the user. */
        val quickHttp: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(10, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).writeTimeout(30, TimeUnit.SECONDS).build()
        const val BASE = "https://generativelanguage.googleapis.com/v1beta"
        private const val MAX_STEPS = 30

        /** One-shot text generation (used for auto replies). */
        fun quick(prompt: String, system: String, model: String = Prefs.DEFAULT_FAST_MODEL): String? {
            val gemini = runCatching {
                val useModel = ChatModelPolicy.resolveChatModel(model)
                val body = JSONObject()
                    .put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", system))))
                    .put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", JSONArray().put(JSONObject().put("text", prompt)))))
                val req = Request.Builder().url("$BASE/models/$useModel:generateContent")
                    .header("x-goog-api-key", Prefs.apiKey)
                    .post(body.toString().toRequestBody("application/json".toMediaType())).build()
                quickHttp.newCall(req).execute().use { r -> // v1.9.9: quickHttp (30 s hard timeout) — quick() never hangs
                    // v1.9.11 BUG B: an HTTP error body is not a reply — never parse it as one.
                    if (!r.isSuccessful) return@use null
                    val j = JSONObject(r.body!!.string())
                    j.getJSONArray("candidates").getJSONObject(0).getJSONObject("content").getJSONArray("parts")
                        .let { p -> (0 until p.length()).mapNotNull { p.getJSONObject(it).optString("text").takeIf { t -> t.isNotBlank() && !p.getJSONObject(it).optBoolean("thought") } }.joinToString("") }
                }
            }.getOrNull()?.takeIf { it.isNotBlank() }
            if (gemini != null) return gemini
            return null
        }

        /**
         * v1.8.7: coding-er jonno one-shot generation — sudhu Gemini (sob provider sorano).
         * SelfImprove (nijer code lekha) eitai use kore.
         */
        fun quickCoding(prompt: String, system: String): String? {
            return quick(prompt, system)
        }
    }

    private val tools = ToolExecutor(ctx)
    private val contents = JSONArray()

    init {
        // Seed with recent history so Jarvis remembers the conversation across restarts.
        // v1.3: skip consecutive duplicate texts (old history may contain repeats).
        var last = ""
        var lastText = ""
        Memory.history().filter { it.mode == "chat" || it.mode == "voice" }.takeLast(12).forEach {
            val role = if (it.role == "user") "user" else "model"
            if (it.text == lastText) return@forEach
            lastText = it.text
            if (role == last) {
                val parts = contents.getJSONObject(contents.length() - 1).getJSONArray("parts")
                parts.put(JSONObject().put("text", it.text))
            } else contents.put(JSONObject().put("role", role).put("parts", JSONArray().put(JSONObject().put("text", it.text))))
            last = role
        }
        while (contents.length() > 0 && contents.getJSONObject(0).getString("role") != "user") contents.remove(0)
        if (contents.length() > 0 && contents.getJSONObject(contents.length() - 1).getString("role") == "user") contents.remove(contents.length() - 1)
    }

    fun reset() { while (contents.length() > 0) contents.remove(0) }

    suspend fun send(userText: String, image: ByteArray? = null, audio: ByteArray? = null, onStep: (String) -> Unit = {}, onToken: (String) -> Unit = {}): String = withContext(Dispatchers.IO) {
        // v1.8.7: sudhu Gemini — sob provider sorano hoyeche.
        if (Prefs.apiKey.isBlank()) return@withContext "Settings-এ গিয়ে আপনার Gemini API key দিন। (Settings → Gemini API Key)"
        // v1.9.11 BUG A: Prefs.chatModel getter already resolves a stored
        // paid-only model to the free model — this is the model we call with.
        var model = Prefs.chatModel
        val parts = JSONArray().put(JSONObject().put("text", userText))
        image?.let { parts.put(inline(it)) }
        audio?.let { parts.put(inlineAudio(it)) }
        contents.put(JSONObject().put("role", "user").put("parts", parts))

        var step = 0
        while (step++ < MAX_STEPS) {
            val resp = try { call(model, onToken) } catch (e: Exception) { return@withContext "Network error: ${e.message}" }
            val err = resp.optJSONObject("error")
            if (err != null) {
                val apiErr = ChatModelPolicy.ApiError(err.optInt("code"), err.optString("message"), err.optString("status"))
                // v1.9.11 BUG B: 400/403/404 (model not available for this
                // key) → ONE retry with the fallback free model (Hydrogen → Flash).
                if (ChatModelPolicy.shouldFallbackToFree(apiErr, model)) {
                    model = ChatModelPolicy.FREE_FALLBACK_MODEL
                    Prefs.chatModel = model
                    continue
                }
                // v1.9.11 brain fallbacks: Gemini quota/server failure (429/5xx)
                // → free Groq (text) / OpenRouter (vision) when their keys
                // exist. The fallback reply is TEXT ONLY (no phone tools).
                if (ChatModelPolicy.isQuotaOrServerError(apiErr)) {
                    val fb = tryFallbackBrains(userText, image)
                    if (fb != null) {
                        contents.remove(contents.length() - 1)
                        return@withContext fb
                    }
                }
                contents.remove(contents.length() - 1)
                return@withContext ChatModelPolicy.errorText(apiErr)
            }
            val cand = resp.optJSONArray("candidates")?.optJSONObject(0)
                ?: return@withContext "No response (${resp.optJSONObject("promptFeedback")?.optString("blockReason") ?: "empty"})"
            val content = cand.optJSONObject("content") ?: JSONObject().put("role", "model").put("parts", JSONArray())
            if (!content.has("role")) content.put("role", "model")
            contents.put(content) // keep all parts (incl. thought signatures) exactly as returned
            val mParts = content.optJSONArray("parts") ?: JSONArray()

            val calls = (0 until mParts.length()).mapNotNull { mParts.getJSONObject(it).optJSONObject("functionCall") }
            if (calls.isEmpty()) {
                val text = (0 until mParts.length()).map { mParts.getJSONObject(it) }
                    .filter { !it.optBoolean("thought") }.joinToString("") { it.optString("text") }.trim()
                stripOldImages()
                // v1.9.11 BUG B: a failed call must NEVER answer with a bare
                // "✓" — say plainly that the reply came back empty.
                return@withContext text.ifEmpty { "Gemini khali uttor dilo — abar bolo, ami shunchi." }
            }

            val respParts = JSONArray()
            val images = mutableListOf<ByteArray>()
            for (c in calls) {
                val name = c.getString("name")
                onStep(name)
                val r = tools.run(name, c.optJSONObject("args") ?: JSONObject())
                val fr = JSONObject().put("name", name).put("response", r.data)
                c.optString("id").takeIf { it.isNotEmpty() }?.let { fr.put("id", it) }
                respParts.put(JSONObject().put("functionResponse", fr))
                r.imageJpeg?.let { images.add(it) }
            }
            images.forEach { respParts.put(inline(it)) }
            contents.put(JSONObject().put("role", "user").put("parts", respParts))
        }
        "I stopped after $MAX_STEPS steps. Tell me if I should continue."
    }

    private fun inline(jpeg: ByteArray) = JSONObject().put("inlineData",
        JSONObject().put("mimeType", "image/jpeg").put("data", Base64.encodeToString(jpeg, Base64.NO_WRAP)))

    // v1.6.0: PC theke asa voice command — WAV audio Gemini-ke pathano hoy,
    // Gemini nijei shune command bujhe execute kore (API key sudhu phone-e).
    private fun inlineAudio(wav: ByteArray) = JSONObject().put("inlineData",
        JSONObject().put("mimeType", "audio/wav").put("data", Base64.encodeToString(wav, Base64.NO_WRAP)))

    /** Keep only the most recent screenshot to stay fast and cheap. */
    private fun stripOldImages() {
        for (i in 0 until contents.length() - 2) {
            val p = contents.getJSONObject(i).optJSONArray("parts") ?: continue
            for (k in 0 until p.length()) if (p.getJSONObject(k).has("inlineData")) p.put(k, JSONObject().put("text", "[screenshot]"))
        }
        while (contents.length() > 60) { contents.remove(0); while (contents.length() > 0 && contents.getJSONObject(0).getString("role") != "user") contents.remove(0) }
    }

    /** Recent chat history as messages (deduped, last 12). */
    private fun recentMessages(userText: String): JSONArray {
        val msgs = JSONArray()
        var lastText = ""
        Memory.history().filter { it.mode == "chat" || it.mode == "voice" }.takeLast(12).forEach {
            if (it.text == lastText) return@forEach
            lastText = it.text
            val role = if (it.role == "user") "user" else "assistant"
            if (msgs.length() > 0) {
                val prev = msgs.getJSONObject(msgs.length() - 1)
                if (prev.getString("role") == role) { prev.put("content", prev.getString("content") + "\n" + it.text); return@forEach }
            }
            msgs.put(JSONObject().put("role", role).put("content", it.text))
        }
        msgs.put(JSONObject().put("role", "user").put("content", userText))
        while (msgs.length() > 0 && msgs.getJSONObject(0).getString("role") != "user") msgs.remove(0)
        return msgs
    }

    /**
     * v1.9.11 brain fallbacks (free-API research 2026-12-05): when Gemini
     * is quota-exhausted/down, try the free fallbacks — OpenRouter Super
     * VL first when an image is attached (Groq is text-only), else Groq
     * first (fast), then OpenRouter text. Dormant when their keys are
     * blank. Returns the fallback TEXT reply (labelled), or null.
     */
    private suspend fun tryFallbackBrains(userText: String, image: ByteArray?): String? {
        val imageB64 = image?.let { Base64.encodeToString(it, Base64.NO_WRAP) }
        if (imageB64 != null && Prefs.openRouterApiKey.isNotBlank()) {
            callOpenAiCompatible(
                FallbackBrains.OPENROUTER_BASE, Prefs.openRouterApiKey,
                FallbackBrains.openRouterRequestBody(listOf("user" to userText), imageB64),
                "openrouter"
            )?.let { return it }
        }
        if (Prefs.groqApiKey.isNotBlank()) {
            callOpenAiCompatible(
                FallbackBrains.GROQ_BASE, Prefs.groqApiKey,
                FallbackBrains.groqRequestBody(listOf("user" to userText)),
                "groq"
            )?.let { return it }
        }
        if (imageB64 == null && Prefs.openRouterApiKey.isNotBlank()) {
            callOpenAiCompatible(
                FallbackBrains.OPENROUTER_BASE, Prefs.openRouterApiKey,
                FallbackBrains.openRouterRequestBody(listOf("user" to userText), null),
                "openrouter"
            )?.let { return it }
        }
        return null
    }

    private fun callOpenAiCompatible(base: String, key: String, bodyJson: String, provider: String): String? {
        return runCatching {
            val req = Request.Builder().url("$base/chat/completions")
                .header("Authorization", "Bearer $key")
                .post(bodyJson.toRequestBody("application/json".toMediaType())).build()
            http.newCall(req).execute().use { r ->
                val body = r.body?.string()
                if (!r.isSuccessful) return null
                FallbackBrains.parseChatCompletionsResponse(body)
                    ?.let { "$it\n${FallbackBrains.fallbackNote(provider)}" }
            }
        }.getOrNull()
    }

    private fun call(model: String, onToken: (String) -> Unit = {}): JSONObject {
        val body = JSONObject()
            .put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", Persona.systemPrompt(false)))))
            .put("contents", contents)
            .put("tools", JSONArray().put(JSONObject().put("functionDeclarations", ToolDefs.declarations)))
        // v1.3.5 Turbo: streaming (alt=sse) — words arrive as Gemini generates them.
        val req = Request.Builder().url("$BASE/models/$model:streamGenerateContent?alt=sse")
            .header("x-goog-api-key", Prefs.apiKey)
            .post(body.toString().toRequestBody("application/json".toMediaType())).build()
        val merged = JSONObject()
        val parts = JSONArray()
        val textSoFar = StringBuilder()
        val callsByName = LinkedHashMap<String, JSONObject>()
        // v1.9.10 THINKING-HANG fix: absolute SSE deadline — a trickling
        // stream (bytes keep arriving, no tokens) must not stall forever
        // even though each socket read has a 60 s timeout.
        val sseDeadline = System.currentTimeMillis() + com.jarvis.ai.tools.StallGuard.SSE_DEADLINE_MS
        http.newCall(req).execute().use { r ->
            // v1.9.11 BUG B: never stream an HTTP error as if it were a
            // reply — on 401/429/404 the SSE loop skipped every line and
            // send() answered "✓". Parse the error body and surface it.
            if (!r.isSuccessful) {
                val apiErr = ChatModelPolicy.parseErrorBody(runCatching { r.body?.string() }.getOrNull())
                val code = apiErr?.code ?: r.code
                val msg = apiErr?.message ?: "HTTP $code"
                return JSONObject().put("error", JSONObject().put("code", code).put("message", msg).put("status", apiErr?.status ?: ""))
            }
            val src = r.body?.source() ?: return JSONObject()
            try {
                while (!src.exhausted()) {
                    if (System.currentTimeMillis() > sseDeadline) break
                    val line = src.readUtf8Line() ?: break
                    if (!line.startsWith("data:")) continue
                    val data = line.removePrefix("data:").trim()
                    if (data.isEmpty() || data == "[DONE]") continue
                    val j = runCatching { JSONObject(data) }.getOrNull() ?: continue
                    j.optJSONObject("error")?.let { merged.put("error", it) }
                    val cand = j.optJSONArray("candidates")?.optJSONObject(0) ?: continue
                    val content = cand.optJSONObject("content") ?: continue
                    val ps = content.optJSONArray("parts") ?: continue
                    for (i in 0 until ps.length()) {
                        val p = ps.getJSONObject(i)
                        val fc = p.optJSONObject("functionCall")
                        if (fc != null) {
                            // merge streamed function-call args by name (later chunks complete them)
                            val name = fc.optString("name")
                            val prev = callsByName[name]
                            if (prev == null) callsByName[name] = fc
                            else {
                                val args = fc.optJSONObject("args")
                                if (args != null) {
                                    val pa = prev.optJSONObject("args") ?: JSONObject()
                                    val keys = args.keys()
                                    while (keys.hasNext()) { val k = keys.next(); pa.put(k, args.get(k)) }
                                    prev.put("args", pa)
                                }
                            }
                            continue
                        }
                        if (p.has("text") && !p.optBoolean("thought")) {
                            textSoFar.append(p.optString("text"))
                            onToken(textSoFar.toString())
                        }
                        parts.put(p)
                    }
                }
            } catch (e: Exception) {
                if (parts.length() == 0 && callsByName.isEmpty()) throw e
                // stream cut off mid-reply — return what we have
            }
        }
        callsByName.values.forEach { fc -> parts.put(JSONObject().put("functionCall", fc)) }
        val content = JSONObject().put("role", "model").put("parts", parts)
        merged.put("candidates", JSONArray().put(JSONObject().put("content", content)))
        return merged
    }
}
