package com.jarvis.ai.ui

import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.core.UiAnim
import com.jarvis.ai.core.UiTheme
import com.jarvis.ai.tools.ChatModelPolicy
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject

/**
 * v1.9.11 (JARVIS NOVA) — Settings screen, stripped to ONE thing only:
 * the Gemini API key. Every other section, toggle, field and helper from
 * the old ~1333-line screen was deleted here. The key is still the single
 * source of truth (Prefs.apiKey) — load and save paths are unchanged,
 * and SAVE writes ONLY Prefs.apiKey.
 */
class SettingsActivity : AppCompatActivity() {
    private val cyan = Color.parseColor("#22D3EE")
    private val orange = Color.parseColor("#FF7A1A")
    private lateinit var col: LinearLayout
    private lateinit var sv: ScrollView

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(18), dp(18), dp(18), dp(40)) }
        sv = ScrollView(this).apply { setBackgroundColor(UiTheme.bg); addView(col) }
        setContentView(sv)

        title("SETTINGS")

        section("Gemini API Key")
        val key = field(Prefs.apiKey, "Paste your Gemini API key (AIza…)", password = true)
        row(button("Get free key ↗") { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://aistudio.google.com/apikey"))) },
            button("Test key") { test(key.text.toString()) })

        col.addView(button("SAVE", orange) {
            Prefs.apiKey = key.text.toString()
            Toast.makeText(this, "Saved", Toast.LENGTH_SHORT).show()
        }, LinearLayout.LayoutParams(-1, dp(52)).apply { topMargin = dp(18) })
    }

    /**
     * v1.9.11: test the key with a REAL generateContent probe on the chat
     * model that will actually be used (resolved free model via
     * ChatModelPolicy). The old test only LISTED models and said
     * "✓ Key works" even when the stored chat model was paid-only
     * (gemini-4-argon — no free tier), so a key could "pass" while chat
     * still never answered. That false-positive is gone: the result line
     * names the model probed and reports the probe's real reply (or the
     * API's real error).
     */
    private fun test(k: String) = lifecycleScope.launch {
        val model = ChatModelPolicy.resolveChatModel(Prefs.chatModel)
        val msg = withContext(Dispatchers.IO) {
            runCatching {
                if (k.trim().isBlank()) return@runCatching "❌ Key dao age — khali key-te test hobe na."
                val body = JSONObject()
                    .put("contents", JSONArray().put(JSONObject().put("role", "user").put("parts", JSONArray().put(JSONObject().put("text", "Say OK")))))
                val req = Request.Builder().url("${GeminiChat.BASE}/models/$model:generateContent")
                    .header("x-goog-api-key", k.trim())
                    .post(body.toString().toRequestBody("application/json".toMediaType())).build()
                GeminiChat.http.newCall(req).execute().use { r ->
                    val j = JSONObject(r.body!!.string())
                    val err = j.optJSONObject("error")
                    if (err != null) "❌ Key test fail ($model): ${err.optString("message")}"
                    else {
                        val reply = j.optJSONArray("candidates")?.optJSONObject(0)?.optJSONObject("content")
                            ?.optJSONArray("parts")?.optJSONObject(0)?.optString("text")?.trim().orEmpty()
                        "✓ Key works — chat model: $model — probe reply: \"${reply.take(40)}\""
                    }
                }
            }.getOrElse { "❌ ${it.message}" }
        }
        toast(msg)
    }

    // ------------------------------------------------------------------ tiny UI helpers
    private fun toast(s: String) = Toast.makeText(this, s, Toast.LENGTH_LONG).show()
    private fun title(s: String) = col.addView(TextView(this).apply { text = s; setTextColor(cyan); textSize = 22f; typeface = Typeface.create("monospace", Typeface.BOLD); letterSpacing = 0.2f })
    private fun section(s: String): TextView = TextView(this).apply {
        text = s; setTextColor(orange); textSize = 13f; typeface = Typeface.MONOSPACE; setPadding(0, dp(18), 0, dp(6))
    }.also { col.addView(it) }
    private fun field(v: String, hint: String, password: Boolean = false) = EditText(this).apply {
        setText(v); this.hint = hint; setTextColor(UiTheme.text); textSize = 15f; background = UiTheme.glassCard(this@SettingsActivity); setPadding(dp(16), dp(12), dp(16), dp(12))
        if (password) inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
        col.addView(this, LinearLayout.LayoutParams(-1, -2))
    }
    private fun button(s: String, color: Int = cyan, click: () -> Unit) = TextView(this).apply {
        text = s; setTextColor(color); gravity = Gravity.CENTER; textSize = 14f; typeface = Typeface.create("monospace", Typeface.BOLD)
        background = UiTheme.glassCard(this@SettingsActivity); setPadding(dp(14), dp(12), dp(14), dp(12)); setOnClickListener { click() }
        UiAnim.press(this)
    }
    private fun row(vararg v: View) = col.addView(LinearLayout(this).apply {
        v.forEach { addView(it, LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(0, dp(8), dp(8), 0) }) }
    })
}
