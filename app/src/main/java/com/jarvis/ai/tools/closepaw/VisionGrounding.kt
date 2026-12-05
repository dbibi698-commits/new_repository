package com.jarvis.ai.tools.closepaw

/**
 * VisionGrounding — pure-Kotlin Gemini VLM prompt builders + strict-JSON
 * response parsers for real screen vision.
 *
 * The agent REALLY SEES the screen: when the accessibility tree has no
 * exact match for the target, or verification failed, the engine takes a
 * screenshot and asks Gemini (multimodal generateContent, inlineData
 * base64 JPEG — see ClosePawEngine.groundWithVision) where the target is.
 * The tap point is the VLM-grounded point, cross-checked against the
 * nearest tree node bounds when one exists (ScreenVision.nearestNode).
 *
 * No network code here, no Android imports, no org.json (the JVM harness
 * has no org.json on its classpath) — prompts are plain strings and
 * parsers are hand-rolled, and they REJECT malformed or empty responses
 * with a plain error instead of crashing.
 *
 * Adapted from the ClosePaw pattern (PromptBuilder.kt builds a text
 * observation + an image user message for the same turn; the VLM answers
 * with a tool call). Here the contract is stricter: the model must answer
 * with one JSON object only, so the engine can trust the coordinates.
 */
object VisionGrounding {

    // ---------- grounding ----------

    /**
     * Grounding prompt: screenshot + target description → normalised
     * x,y in 0–1000 + element label + confidence. [treeJson] (compact,
     * from ScreenVision.toCompactJson) is included so the model can
     * anchor on the tree when the element IS there, and still find
     * icon-only / WebView elements that the tree missed.
     */
    fun buildGroundingPrompt(target: String, screenW: Int, screenH: Int, treeJson: String): String {
        return """
You are grounding one UI element on an Android phone screenshot.
Screen size: ${screenW}x${screenH} pixels. Coordinates are normalised 0-1000 (0,0 = top-left, 1000,1000 = bottom-right).

TARGET: "$target"

Accessibility tree (compact JSON, may be incomplete — icons, WebView and canvas elements are often missing from it):
$treeJson

Rules:
- Find the ONE element the user would tap to achieve the target. Prefer an exact text match from the tree when it is there.
- If the element is not visible on this screen, return x=-1 and y=-1 with confidence 0.
- Never guess a point outside the element's visible bounds. If two elements look the same, pick the one whose label matches the target best and say so in "label".
- Answer with ONE JSON object only. No markdown fences, no extra text.
{"x": <0-1000 or -1>, "y": <0-1000 or -1>, "label": "<what the element says or looks like>", "confidence": <0.0-1.0>}
""".trimIndent()
    }

    data class Grounding(val x: Int, val y: Int, val label: String, val confidence: Double) {
        /** -1,-1 means "not visible on this screen". */
        val found: Boolean get() = x >= 0 && y >= 0
    }

    sealed class GroundResult {
        data class Ok(val grounding: Grounding) : GroundResult()
        data class Bad(val reason: String) : GroundResult()
    }

    /** Strict parser: rejects empty, non-JSON, out-of-range or missing-field replies. */
    fun parseGroundingResponse(raw: String?): GroundResult {
        if (raw.isNullOrBlank()) return GroundResult.Bad("Empty reply from vision model")
        val json = extractJsonObject(raw) ?: return GroundResult.Bad("No JSON object in vision reply")
        val x = extractInt(json, "x") ?: return GroundResult.Bad("Vision reply has no \"x\"")
        val y = extractInt(json, "y") ?: return GroundResult.Bad("Vision reply has no \"y\"")
        if ((x != -1 && x !in 0..1000) || (y != -1 && y !in 0..1000)) {
            return GroundResult.Bad("Vision coordinates out of range: x=$x y=$y (must be 0-1000 or -1)")
        }
        if ((x == -1) != (y == -1)) return GroundResult.Bad("Vision reply has only one coordinate set to -1")
        val label = extractString(json, "label") ?: ""
        val confidence = extractDouble(json, "confidence") ?: 0.0
        if (confidence !in 0.0..1.0) return GroundResult.Bad("Vision confidence out of range: $confidence")
        if (x >= 0 && confidence < 0.3) {
            return GroundResult.Bad("Vision confidence too low ($confidence) for point ($x,$y) — not trusting it")
        }
        return GroundResult.Ok(Grounding(x, y, label, confidence))
    }

    // ---------- verify prompt ----------

    /**
     * Verify prompt: given before/after screen descriptions, did the
     * expected change happen? Used only when the cheap tree fingerprint
     * (ScreenVision.verifyChange) is AMBIGUOUS — one extra brain call,
     * not one per step by default.
     */
    fun buildVerifyPrompt(task: String, expectedChange: String, beforeDesc: String, afterDesc: String): String {
        return """
You are checking whether a phone task step worked.
Task: "$task"
Expected change after this step: "$expectedChange"

Screen BEFORE the step:
$beforeDesc

Screen AFTER the step:
$afterDesc

Answer with ONE JSON object only. No markdown fences, no extra text.
{"changed": true or false, "what_changed": "<one short sentence describing what is different now, or 'nothing changed'>"}
""".trimIndent()
    }

    data class VerifyAnswer(val changed: Boolean, val whatChanged: String)

    sealed class VerifyResult {
        data class Ok(val answer: VerifyAnswer) : VerifyResult()
        data class Bad(val reason: String) : VerifyResult()
    }

    fun parseVerifyResponse(raw: String?): VerifyResult {
        if (raw.isNullOrBlank()) return VerifyResult.Bad("Empty reply from vision model")
        val json = extractJsonObject(raw) ?: return VerifyResult.Bad("No JSON object in verify reply")
        val changed = extractBool(json, "changed") ?: return VerifyResult.Bad("Verify reply has no \"changed\"")
        val what = extractString(json, "what_changed") ?: ""
        return VerifyResult.Ok(VerifyAnswer(changed, what))
    }

    // ---------- plan prompt (one brain call per step, max) ----------

    /**
     * Plan prompt: the ReAct brain call for one step. The model sees the
     * compact tree + short history and returns the single next action.
     * The engine calls this at most once per step; tree-first grounding
     * and shortcuts mean most steps need no vision call at all.
     */
    fun buildPlanPrompt(task: String, treeJson: String, history: String, triedSummary: String): String {
        return """
You are JARVIS, a phone-use agent doing a task on an Android phone like a human would.
Task: "$task"

Current screen (compact accessibility tree, coordinates 0-1000):
$treeJson

What has already happened:
$history
$triedSummary

Rules:
- Return the ONE next action as a single JSON object. No markdown fences, no extra text.
- Prefer actions on elements that exist in the tree above (use their "t" text or "id").
- NEVER repeat an action that already failed — pick a different element or a different action.
- NEVER tap anything related to payments, banking, passwords, OTP/2FA codes, CAPTCHA or fingerprint/face — if the screen asks for any of those, return action "stop_for_user" with the reason.
- If the task is complete, return action "done". If you cannot proceed, return action "stop_for_user" and say plainly what is left.
- Actions: "tap" (needs "target" text), "tap_xy" (needs "x","y" 0-1000 — only when the target is NOT in the tree), "type" (needs "text"), "scroll" (needs "direction": "up"|"down"), "back", "home", "open_app" (needs "app"), "wait", "done", "stop_for_user" (needs "reason").
{"action": "<tap|tap_xy|type|scroll|back|home|open_app|wait|done|stop_for_user>", "target": "<element text, if any>", "text": "<text to type, if any>", "x": <0-1000>, "y": <0-1000>, "direction": "<up|down>", "app": "<app name>", "reason": "<why done or stopped>"}
""".trimIndent()
    }

    data class PlannedActionJson(
        val action: String,
        val target: String = "",
        val text: String = "",
        val x: Int = -1,
        val y: Int = -1,
        val direction: String = "",
        val app: String = "",
        val reason: String = ""
    )

    sealed class PlanResult {
        data class Ok(val action: PlannedActionJson) : PlanResult()
        data class Bad(val reason: String) : PlanResult()
    }

    private val VALID_ACTIONS = setOf(
        "tap", "tap_xy", "type", "scroll", "back", "home", "open_app", "wait", "done", "stop_for_user"
    )

    fun parsePlanResponse(raw: String?): PlanResult {
        if (raw.isNullOrBlank()) return PlanResult.Bad("Empty reply from brain model")
        val json = extractJsonObject(raw) ?: return PlanResult.Bad("No JSON object in plan reply")
        val action = extractString(json, "action") ?: return PlanResult.Bad("Plan reply has no \"action\"")
        if (action !in VALID_ACTIONS) return PlanResult.Bad("Unknown plan action: \"$action\"")
        val x = extractInt(json, "x") ?: -1
        val y = extractInt(json, "y") ?: -1
        if (action == "tap_xy" && (x !in 0..1000 || y !in 0..1000)) {
            return PlanResult.Bad("tap_xy needs x and y in 0-1000, got x=$x y=$y")
        }
        if (action == "tap" && extractString(json, "target").isNullOrBlank()) {
            return PlanResult.Bad("tap needs a \"target\"")
        }
        if (action == "type" && extractString(json, "text").isNullOrBlank()) {
            return PlanResult.Bad("type needs \"text\"")
        }
        if (action == "open_app" && extractString(json, "app").isNullOrBlank()) {
            return PlanResult.Bad("open_app needs an \"app\"")
        }
        return PlanResult.Ok(
            PlannedActionJson(
                action = action,
                target = extractString(json, "target") ?: "",
                text = extractString(json, "text") ?: "",
                x = x, y = y,
                direction = extractString(json, "direction") ?: "",
                app = extractString(json, "app") ?: "",
                reason = extractString(json, "reason") ?: ""
            )
        )
    }

    // ---------- tiny hand-rolled JSON helpers (no org.json on the JVM harness) ----------

    /** Finds the first {...} object in the reply, tolerating surrounding prose / fences. */
    fun extractJsonObject(raw: String): String? {
        val start = raw.indexOf('{')
        if (start < 0) return null
        var depth = 0
        var inStr = false
        var esc = false
        for (i in start until raw.length) {
            val ch = raw[i]
            if (inStr) {
                if (esc) esc = false else if (ch == '\\') esc = true else if (ch == '"') inStr = false
                continue
            }
            when (ch) {
                '"' -> inStr = true
                '{' -> depth++
                '}' -> {
                    depth--
                    if (depth == 0) return raw.substring(start, i + 1)
                }
            }
        }
        return null
    }

    fun extractString(json: String, key: String): String? {
        val m = Regex("\"$key\"\\s*:\\s*\"((?:[^\"\\\\]|\\\\.)*)\"").find(json) ?: return null
        return unescape(m.groupValues[1])
    }

    fun extractInt(json: String, key: String): Int? {
        val m = Regex("\"$key\"\\s*:\\s*(-?\\d+)").find(json) ?: return null
        return m.groupValues[1].toIntOrNull()
    }

    fun extractDouble(json: String, key: String): Double? {
        val m = Regex("\"$key\"\\s*:\\s*(-?\\d+(?:\\.\\d+)?)").find(json) ?: return null
        return m.groupValues[1].toDoubleOrNull()
    }

    fun extractBool(json: String, key: String): Boolean? {
        val m = Regex("\"$key\"\\s*:\\s*(true|false)").find(json) ?: return null
        return m.groupValues[1] == "true"
    }

    private fun unescape(s: String): String {
        val sb = StringBuilder()
        var i = 0
        while (i < s.length) {
            val ch = s[i]
            if (ch == '\\' && i + 1 < s.length) {
                when (s[i + 1]) {
                    'n' -> sb.append('\n')
                    'r' -> sb.append('\r')
                    't' -> sb.append('\t')
                    '"' -> sb.append('"')
                    '\\' -> sb.append('\\')
                    '/' -> sb.append('/')
                    else -> sb.append(s[i + 1])
                }
                i += 2
            } else {
                sb.append(ch)
                i++
            }
        }
        return sb.toString()
    }
}
