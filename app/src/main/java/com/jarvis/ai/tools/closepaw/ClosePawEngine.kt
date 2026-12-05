package com.jarvis.ai.tools.closepaw

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.util.Base64
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.core.Prefs
import com.jarvis.ai.service.JarvisAccessibilityService
import com.jarvis.ai.tools.AppFinder
import com.jarvis.ai.tools.ToolExecutor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

/**
 * ClosePawEngine — thin Android orchestrator for the ClosePaw agent engine.
 *
 * Wiring (adapted from ClosePaw, Apache-2.0):
 *  - AccessibilityService → compact tree JSON → ReAct loop → dispatchGesture
 *    (ClosePaw: platform/AccessibilityPlatform.kt, agent/AgentTurnRunner.kt).
 *    Jarvis's service already IS that platform: JarvisAccessibilityService
 *    (dumpScreen / screenText / clickText / tap / swipe / typeText /
 *    screenshotJpeg) — this engine only ADAPTS it, never modifies it.
 *  - Deterministic escapes FIRST (research report §8.5): intent / deep
 *    link / app API / file & shell tools beat GUI-driving every time.
 *    Only when no escape exists does the engine drive the GUI.
 *  - Cloud VLM brain: Gemini-only (Prefs.apiKey). Text planning reuses
 *    GeminiChat.quick; vision grounding uses [groundWithVision] below
 *    (multimodal generateContent + inlineData base64 JPEG, same header
 *    style as GeminiChat: x-goog-api-key).
 *  - Screenshot path: JarvisAccessibilityService.screenshotJpeg() —
 *    API 30+ AccessibilityService.takeScreenshot FIRST, falling back to
 *    ScreenCapture.latestJpeg (MediaProjection) when that fails or on
 *    Android < 11. No new screenshot code was needed.
 *
 * MOODS / FEELINGS: moods are tone settings only (Persona.moodBlock /
 * EmotionalMode / MoodDetector) — the engine never claims the app truly
 * feels anything. Human-like behaviour here means: never give up within
 * the retry budget, verify each step, retry differently, speak a short
 * natural progress line per step.
 *
 * SCOPE: Google/Chrome search, opening apps, Maps, download AND upload
 * flows, scheduling — via intent/deep link first, GUI fallback second.
 * NEVER: CAPTCHA / 2FA / biometrics / payments / banking / FLAG_SECURE
 * (hard block in ScreenVision.detectBlocked + AgentLoop.criticCheck).
 *
 * This file is the ONLY Android file in the package; the other four are
 * pure Kotlin and JVM-tested. It does NOT modify JarvisAccessibilityService
 * — see the wiring patch in the Job B report (parent applies it).
 */
class ClosePawEngine(
    private val ctx: Context,
    private val acc: JarvisAccessibilityService,
    private val tools: ToolExecutor,
    private val moodLabel: String = "Friendly"
) : ClosePawEngine.TaskRunner {

    /** Small interface the service / ToolExecutor can call — no service change needed. */
    interface TaskRunner {
        suspend fun runAgentTask(taskText: String, onProgress: (String) -> Unit = {}): AgentTaskResult
        suspend fun runAgentTask(taskText: String, mode: AgentMode, onProgress: (String) -> Unit = {}): AgentTaskResult =
            runAgentTask(taskText, onProgress)
    }

    data class AgentTaskResult(
        val success: Boolean,
        val summary: String,
        val stepsDone: Int,
        val stoppedForUser: Boolean,
        val needsUserMessage: String = ""
    )

    override suspend fun runAgentTask(taskText: String, onProgress: (String) -> Unit): AgentTaskResult =
        runTask(taskText, AgentMode.VISIBLE_TAP, onProgress)

    override suspend fun runAgentTask(taskText: String, mode: AgentMode, onProgress: (String) -> Unit): AgentTaskResult =
        runTask(taskText, mode, onProgress)

    companion object {
        private const val GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
        private const val VISION_MODEL = "gemini-3.8-flash" // fast model for grounding (Prefs.DEFAULT_FAST_MODEL)
        private const val SHORTCUTS_PREFS = "closepaw_shortcuts"
        private const val SHORTCUTS_KEY = "shortcuts_json_v1"
        private const val TIPS_PREFS = "closepaw_tips"
        private const val TIPS_KEY = "tips_json_v1"
        private const val SETTLE_MS = 700L
        private const val LONG_SETTLE_MS = 1500L
    }

    private val shortcuts = AgentLoop.ShortcutStore().also { store ->
        val saved = ctx.getSharedPreferences(SHORTCUTS_PREFS, Context.MODE_PRIVATE)
            .getString(SHORTCUTS_KEY, "") ?: ""
        store.fromJson(saved)
    }

    private fun saveShortcuts() {
        ctx.getSharedPreferences(SHORTCUTS_PREFS, Context.MODE_PRIVATE).edit()
            .putString(SHORTCUTS_KEY, shortcuts.toJson()).apply()
    }

    private val tips = TipsEvolution.TipsStore().also { store ->
        val saved = ctx.getSharedPreferences(TIPS_PREFS, Context.MODE_PRIVATE)
            .getString(TIPS_KEY, "") ?: ""
        store.fromJson(saved)
    }

    private fun saveTips() {
        ctx.getSharedPreferences(TIPS_PREFS, Context.MODE_PRIVATE).edit()
            .putString(TIPS_KEY, tips.toJson()).apply()
    }

    /**
     * Self-improvement memory (never in Settings): appends one outcome
     * line to agent storage (task_memory.jsonl). Best-effort — a failed
     * write never fails the task itself.
     */
    private fun recordOutcome(
        task: String, success: Boolean, steps: Int, millis: Long,
        shortcutUsed: Boolean, tipUsed: Boolean, failReason: String = ""
    ) {
        runCatching {
            AgentStorage(ctx).appendLine(
                "task_memory.jsonl",
                SelfImprovement.TaskMemory.toJsonLine(
                    SelfImprovement.TaskOutcome(
                        signature = task, success = success, steps = steps,
                        millis = millis, brainId = "gemini-flash",
                        tipUsed = tipUsed, shortcutUsed = shortcutUsed,
                        failReason = failReason
                    )
                )
            )
        }
    }

    /** Current screen as pure UiElements, mapped from the service's UiNode. */
    private fun readElements(): List<ScreenVision.UiElement> {
        val (w, h) = acc.screenSize()
        return acc.dumpScreen().map { n ->
            // UiNode carries centre x/y only; rebuild a small box around the centre
            // for bounds checks (exact bounds live in the service's findNodes path).
            val half = 24
            ScreenVision.UiElement(
                id = n.id, text = n.text.substringBefore(" | "),
                contentDesc = if (n.text.contains(" | ")) n.text.substringAfter(" | ") else "",
                className = "", left = (n.x - half).coerceAtLeast(0), top = (n.y - half).coerceAtLeast(0),
                right = (n.x + half).coerceAtMost(w), bottom = (n.y + half).coerceAtMost(h),
                clickable = n.clickable, editable = n.editable, scrollable = n.scrollable
            )
        }
    }

    private fun screenTexts(elements: List<ScreenVision.UiElement>): List<String> =
        elements.mapNotNull { (it.text.ifBlank { it.contentDesc }).takeIf { s -> s.isNotBlank() } }

    // ---------- entry point ----------

    suspend fun runTask(
        taskText: String,
        mode: AgentMode = AgentMode.VISIBLE_TAP,
        onProgress: (String) -> Unit = {}
    ): AgentTaskResult =
        withContext(Dispatchers.IO) {
            val task = taskText.trim()
            if (task.isEmpty()) return@withContext AgentTaskResult(false, "Khali kaj dilam na — ki korte hobe bolo.", 0, false)
            if (Prefs.apiKey.isBlank()) {
                return@withContext AgentTaskResult(false, ClosePawLimits.NO_API_KEY, 0, true, ClosePawLimits.NO_API_KEY)
            }
            // BACKGROUND mode: no screen reads, no Accessibility, no taps.
            if (mode == AgentMode.BACKGROUND) {
                val startedAt = System.currentTimeMillis()
                val bg = BackgroundRunner(ctx, tools).runBackground(task, onProgress)
                recordOutcome(task, bg.success, 0, System.currentTimeMillis() - startedAt, shortcutUsed = false, tipUsed = false)
                return@withContext AgentTaskResult(bg.success, bg.summary, 0, bg.needsScreen, if (bg.needsScreen) bg.summary else "")
            }
            val run = AgentLoop.Run(task, moodLabel)
            run.start()
            onProgress(run.progressLine())
            val startedAt = System.currentTimeMillis()

            // Manager (Mobile-Agent-v3): decompose into ≤5 subgoals once.
            // A failed parse is NOT fatal — the whole task becomes one subgoal.
            val manager = ManagerOperator.ManagerState(
                task,
                ManagerOperator.parseSubgoals(
                    GeminiChat.quick(
                        ManagerOperator.decomposePrompt(task),
                        "You are JARVIS, a phone-use agent. Answer with JSON only."
                    )
                )
            )
            // Tips (Mobile-Agent-v3): what this app learned from earlier runs of similar tasks.
            val tipLines = tips.relevantTips(task)

            // 0. Blocked screen check FIRST — never drive banking/payment/CAPTCHA/2FA/biometric.
            val blocked0 = ScreenVision.detectBlocked(JarvisAccessibilityService.currentPackage, screenTexts(readElements()))
            if (blocked0 != null) {
                run.stopForUser(blocked0.userMessage)
                return@withContext AgentTaskResult(false, blocked0.userMessage, 0, true, blocked0.userMessage)
            }

            // 1. Deterministic escapes FIRST (intent / deep link / tool) — no GUI needed.
            val escape = tryDeterministicEscape(task, onProgress)
            if (escape != null) return@withContext escape

            // 2. Learned shortcut: replay a previously successful run for this exact task.
            val shortcut = shortcuts.lookup(task)
            if (shortcut != null) {
                val replayed = replayShortcut(run, shortcut, onProgress)
                if (replayed != null) {
                    recordOutcome(task, replayed.success, replayed.stepsDone, System.currentTimeMillis() - startedAt, shortcutUsed = true, tipUsed = tipLines.isNotEmpty())
                    return@withContext replayed
                }
                // Shortcut no longer matches the screen — fall through to the normal loop.
            }

            // 3. ReAct loop: tree-first, vision only on miss / verify-fail, one brain call per step.
            var shortcutUsed = false
            while (!run.isFinished() && run.stepCount < AgentLoop.MAX_STEPS) {
                if (!run.canBeginNextStep()) {
                    // Invariant 1: never start a step with an unverified action pending.
                    run.finish(false, "Verification pending — thamlam.")
                    break
                }
                val elements = readElements()
                val pkgBefore = JarvisAccessibilityService.currentPackage
                val (w, h) = acc.screenSize()
                val blocked = ScreenVision.detectBlocked(JarvisAccessibilityService.currentPackage, screenTexts(elements))
                if (blocked != null) {
                    run.stopForUser(blocked.userMessage)
                    break
                }
                val treeJson = ScreenVision.toCompactJson(elements, w, h)
                val historyText = run.history.joinToString("\n") {
                    "step ${it.step}: ${it.action.type} ${it.action.targetText} -> ${it.verification ?: "?"}"
                }.ifBlank { "(nothing done yet)" }
                val triedText = if (run.stepCount > 0) "Already tried and failed — do NOT repeat these: ${run.history.joinToString { it.action.attemptKey }}." else ""
                // Manager focus + learned tips ride in the plan prompt (no extra brain call).
                val managerText = "\nCurrent subgoal (${manager.progressText()}): ${manager.current().title}. " +
                    "If THIS subgoal is complete, answer done — the next subgoal will follow."
                val tipsText = if (tipLines.isNotEmpty()) {
                    "\nLearned tips from earlier runs of similar tasks:\n" + tipLines.joinToString("\n") { "- ${it.lesson}" }
                } else ""
                val planRaw = GeminiChat.quick(
                    VisionGrounding.buildPlanPrompt(task, treeJson, historyText, triedText) + managerText + tipsText,
                    "You are JARVIS, a phone-use agent. Answer with one JSON object only."
                )
                val planned = when (val p = VisionGrounding.parsePlanResponse(planRaw)) {
                    is VisionGrounding.PlanResult.Ok -> p.action
                    is VisionGrounding.PlanResult.Bad -> {
                        run.finish(false, "Brain-er reply bujhlam na (${p.reason}) — thamlam.")
                        break
                    }
                }
                if (planned.action == "done") {
                    // Subgoal done → advance the Manager; only when ALL
                    // subgoals are done is the whole task done.
                    manager.current().done = true
                    if (manager.allDone()) {
                        run.finish(true, "Done.")
                        break
                    }
                    manager.advance()
                    onProgress("Subgoal sesh — porer-ta korchi.")
                    continue
                }
                if (planned.action == "stop_for_user") {
                    run.stopForUser(planned.reason.ifBlank { "Ami thamlam — ei step-ta tumi nije koro." })
                    break
                }
                val action = toPlannedAction(planned)
                val ok = run.recordAction(action)
                if (!ok) {
                    // Invariant 2: identical repeat refused by construction — re-plan next loop.
                    run.noteFailure(action)
                    onProgress("Ota agei try korechi — onno bhabe dekhchi.")
                    continue
                }
                run.addStep(action)
                onProgress(run.progressLine())
                val executed = executeAction(action, elements, w, h, run, onProgress)
                if (!executed) {
                    val canRetry = run.noteFailure(action)
                    if (!canRetry) {
                        run.finish(false, ClosePawLimits.GAVE_UP_AFTER_RETRIES)
                        break
                    }
                    onProgress(run.progressLine())
                    continue
                }
                // Verify after EVERY action (invariant 1) — re-read the screen.
                // AMBIGUOUS gets ONE vision re-check BEFORE the verification is
                // recorded (recording twice would break the state machine).
                delay(SETTLE_MS)
                val after = readElements()
                var change = ScreenVision.verifyChange(elements, after, action.targetText.ifBlank { null })
                if (change == ScreenVision.ScreenChange.AMBIGUOUS) {
                    when (visionRecheck(task, action, after)) {
                        true -> change = ScreenVision.ScreenChange.CHANGED
                        false -> change = ScreenVision.ScreenChange.UNCHANGED
                        null -> { /* keep AMBIGUOUS — counts as a step, loop re-plans */ }
                    }
                }
                val verified = run.recordVerification(change)
                // Reflection (Mobile-Agent-v2): compare before/after screens.
                // ERRONEOUS = wrong app / error dialog appeared → BACK once and re-plan.
                val reflection = Reflector.reflect(
                    ScreenVision.fingerprint(elements), ScreenVision.fingerprint(after),
                    screenTexts(elements), screenTexts(after),
                    action.targetText.ifBlank { null },
                    pkgBefore, JarvisAccessibilityService.currentPackage
                )
                if (reflection.verdict == Reflector.Verdict.ERRONEOUS) {
                    run.noteReflection(reflection.verdict, reflection.evidence)
                    if (reflection.revert) {
                        acc.global("back")
                        delay(SETTLE_MS)
                    }
                } else if (reflection.verdict == Reflector.Verdict.UNCERTAIN) {
                    run.noteReflection(reflection.verdict, reflection.evidence)
                }
                if (!verified) {
                    val canRetry = run.noteFailure(action)
                    if (!canRetry) {
                        run.finish(false, ClosePawLimits.GAVE_UP_AFTER_RETRIES)
                        break
                    }
                    onProgress(run.progressLine())
                }
            }
            if (!run.isFinished()) run.finish(false, ClosePawLimits.TASK_TOO_LONG)
            if (run.state == AgentLoop.State.DONE) {
                // Record the shortcut only on a full success.
                val actions = run.history.map { it.action }
                if (actions.isNotEmpty()) {
                    shortcuts.record(task, actions)
                    saveShortcuts()
                }
                // Learn tips from this successful run for next time.
                if (tips.recordFromHistory(run.history).isNotEmpty()) saveTips()
            }
            // Self-improvement memory: every run is recorded (success or
            // failure) so the agent learns which tasks fail and why.
            recordOutcome(
                task, run.state == AgentLoop.State.DONE, run.stepCount,
                System.currentTimeMillis() - startedAt,
                shortcutUsed = shortcutUsed, tipUsed = tipLines.isNotEmpty(),
                failReason = if (run.state == AgentLoop.State.DONE) "" else run.finalReport()
            )
            val summary = run.finalReport()
            AgentTaskResult(
                success = run.state == AgentLoop.State.DONE,
                summary = summary,
                stepsDone = run.stepCount,
                stoppedForUser = run.state == AgentLoop.State.STOPPED_FOR_USER,
                needsUserMessage = if (run.state == AgentLoop.State.STOPPED_FOR_USER) run.stopReason else ""
            )
        }

    // ---------- deterministic escapes (intent / deep link / tool first) ----------

    /**
     * Tries the deterministic route before any GUI driving. Returns a
     * result when the task was fully handled, null when GUI driving is needed.
     * Scope: open app, Google/Chrome search, Maps, download/upload, scheduling.
     */
    private suspend fun tryDeterministicEscape(task: String, onProgress: (String) -> Unit): AgentTaskResult? {
        val low = task.lowercase()
        // Open an app: "open YouTube" / "YouTube kholo"
        val openPrefix = Regex("^(open|launch|kholo|khol)\\s+(.+)$").find(low)
        val openSuffix = if (openPrefix == null) Regex("^(.+?)\\s+(kholo|open koro|khol)$").find(low) else null
        val appName = when {
            openPrefix != null -> openPrefix.groupValues[2].trim()
            openSuffix != null -> openSuffix.groupValues[1].trim()
            else -> ""
        }
        if (appName.isNotBlank()) {
            val app = AppFinder.find(ctx, appName)
            if (app != null && AppFinder.launch(ctx, app.pkg)) {
                delay(LONG_SETTLE_MS)
                return AgentTaskResult(true, "Khullam: ${app.label}.", 1, false)
            }
        }
        // Google / Chrome search: "google <query>" / "search <query>"
        val searchMatch = Regex("^(google|search|chrome-?e? (?:search|khujo)|khujo)\\s+(.+)$").find(low)
        if (searchMatch != null) {
            val q = searchMatch.groupValues[2].trim()
            if (q.isNotBlank()) {
                val r = tools.run("google_search", JSONObject().put("query", q))
                if (r.data.optBoolean("ok", false)) {
                    return AgentTaskResult(true, "Google-e khujlam: \"$q\".", 1, false)
                }
            }
        }
        // Maps: "maps <place>" / "directions to <place>" / "navigate to <place>"
        val mapsMatch = Regex("(maps|directions?|navigate|rashta|location)\\s+(?:to\\s+)?(.+)$").find(low)
        if (mapsMatch != null && (low.contains("map") || low.contains("direction") || low.contains("navigate") || low.contains("rashta"))) {
            val place = mapsMatch.groupValues[2].trim()
            if (place.isNotBlank()) {
                val uri = Uri.parse("geo:0,0?q=" + URLEncoder.encode(place, "UTF-8"))
                val i = Intent(Intent.ACTION_VIEW, uri).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    setPackage("com.google.android.apps.maps")
                }
                val started = runCatching { ctx.startActivity(i); true }.getOrDefault(false) ||
                    runCatching {
                        ctx.startActivity(Intent(Intent.ACTION_VIEW, uri).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }); true
                    }.getOrDefault(false)
                if (started) {
                    delay(LONG_SETTLE_MS)
                    return AgentTaskResult(true, "Maps-e dekhachhi: $place.", 1, false)
                }
            }
        }
        // Scheduling: "remind me ..." / "schedule ..." — Scheduler tool, no GUI.
        if (low.contains("remind") || low.contains("schedule") || low.startsWith("mone koriye")) {
            val r = tools.run("schedule_task", JSONObject().put("text", task).put("time", task))
            if (r.data.optBoolean("ok", false)) {
                return AgentTaskResult(true, "Reminder set kore dilam.", 1, false)
            }
            // Fall through to GUI if the tool could not parse the time.
        }
        // Upload flow: share latest media into an app (YouTube/Instagram/Facebook) — then GUI finishes the post flow.
        val uploadMatch = Regex("(upload|post|share).*(youtube|instagram|facebook|tiktok)").find(low)
        if (uploadMatch != null) {
            val app = uploadMatch.groupValues[2]
            val r = tools.run("share_media_to_app", JSONObject().put("app", app).put("media_type", "video"))
            if (r.data.optBoolean("ok", false)) {
                // Share sheet opened — the ReAct loop below finishes the in-app post flow.
                return null
            }
        }
        return null
    }

    // ---------- shortcut replay ----------

    /** Replays a learned shortcut; returns null when the screen no longer matches (loop takes over). */
    private suspend fun replayShortcut(
        run: AgentLoop.Run,
        actions: List<AgentLoop.PlannedAction>,
        onProgress: (String) -> Unit
    ): AgentTaskResult? {
        for (a in actions) {
            if (run.stepCount >= AgentLoop.MAX_STEPS) break
            val elements = readElements()
            if (a.type == AgentLoop.ActionType.TAP && a.targetText.isNotBlank()) {
                val matches = ScreenVision.findMatches(elements, a.targetText)
                if (matches.isEmpty()) return null // screen changed — shortcut is stale
            }
            if (!run.recordAction(a)) return null
            run.addStep(a)
            onProgress(run.progressLine())
            val before = elements
            if (!executeAction(a, elements, acc.screenSize().first, acc.screenSize().second, run, onProgress)) return null
            delay(SETTLE_MS)
            val change = ScreenVision.verifyChange(before, readElements(), a.targetText.ifBlank { null })
            if (!run.recordVerification(change)) return null
        }
        run.finish(true, "Shortcut diye hoye gelo.")
        return AgentTaskResult(true, run.finalReport(), run.stepCount, false)
    }

    // ---------- action execution ----------

    private fun toPlannedAction(p: VisionGrounding.PlannedActionJson): AgentLoop.PlannedAction {
        val type = when (p.action) {
            "tap" -> AgentLoop.ActionType.TAP
            "tap_xy" -> AgentLoop.ActionType.TAP_XY
            "type" -> AgentLoop.ActionType.TYPE
            "scroll" -> AgentLoop.ActionType.SCROLL
            "back" -> AgentLoop.ActionType.BACK
            "home" -> AgentLoop.ActionType.HOME
            "open_app" -> AgentLoop.ActionType.OPEN_APP
            "wait" -> AgentLoop.ActionType.WAIT
            "done" -> AgentLoop.ActionType.DONE
            else -> AgentLoop.ActionType.STOP_FOR_USER
        }
        return AgentLoop.PlannedAction(
            type = type, targetText = p.target,
            text = if (p.action == "scroll") p.direction.ifBlank { "down" } else p.text,
            x1000 = p.x, y1000 = p.y,
            elementId = p.target, strategy = "exact-text"
        )
    }

    /**
     * Executes ONE action. Tree-first: TAP uses exact-match from the tree
     * (acc.clickText already ranks exact-first, tries up to 3 candidates
     * and verifies); only when the tree has NO match does it fall back to
     * real screenshot + VLM grounding ([groundWithVision]).
     */
    private suspend fun executeAction(
        action: AgentLoop.PlannedAction,
        elements: List<ScreenVision.UiElement>,
        screenW: Int, screenH: Int,
        run: AgentLoop.Run,
        onProgress: (String) -> Unit
    ): Boolean {
        return when (action.type) {
            AgentLoop.ActionType.TAP -> {
                val matches = ScreenVision.findMatches(elements, action.targetText)
                // NEXT-match invariant: skip every element already tapped this run.
                val next = ScreenVision.nextMatch(matches, run.triedElementIds())
                if (next != null) {
                    run.markElementTried(next.stableId)
                    // Exact-match tap via the service (verified internally too).
                    acc.clickText(action.targetText)
                } else {
                    // No tree match, or all candidates tried — REAL SCREEN VISION.
                    visionTap(action.targetText, screenW, screenH)
                }
            }
            AgentLoop.ActionType.TAP_XY -> {
                if (action.x1000 in 0..1000 && action.y1000 in 0..1000) {
                    val px = action.x1000 * screenW / 1000f
                    val py = action.y1000 * screenH / 1000f
                    acc.tap(px, py)
                } else false
            }
            AgentLoop.ActionType.TYPE -> acc.typeText(action.text)
            AgentLoop.ActionType.SCROLL -> acc.scroll(action.text.ifBlank { "down" }.let {
                if (it.contains("up", true)) "up" else "down"
            })
            AgentLoop.ActionType.BACK -> acc.global("back")
            AgentLoop.ActionType.HOME -> acc.global("home")
            AgentLoop.ActionType.OPEN_APP -> {
                val app = AppFinder.find(ctx, action.targetText.ifBlank { action.text })
                app != null && AppFinder.launch(ctx, app.pkg)
            }
            AgentLoop.ActionType.WAIT -> {
                delay(1000)
                true
            }
            else -> false
        }
    }

    /** Screenshot + VLM grounding, then tap the grounded point (cross-checked vs the tree). */
    private suspend fun visionTap(target: String, screenW: Int, screenH: Int): Boolean {
        val jpeg = acc.screenshotJpeg() ?: return false
        val treeJson = ScreenVision.toCompactJson(readElements(), screenW, screenH)
        val raw = groundWithVision(VisionGrounding.buildGroundingPrompt(target, screenW, screenH, treeJson), jpeg)
            ?: return false
        return when (val g = VisionGrounding.parseGroundingResponse(raw)) {
            is VisionGrounding.GroundResult.Bad -> false
            is VisionGrounding.GroundResult.Ok -> {
                if (!g.grounding.found) return false
                // Cross-check: the VLM point should land on (or near) a tree node.
                val node = ScreenVision.nearestNode(readElements(), g.grounding.x, g.grounding.y, screenW, screenH)
                val px: Float
                val py: Float
                if (node != null) {
                    px = node.centerX.toFloat(); py = node.centerY.toFloat()
                } else {
                    px = g.grounding.x * screenW / 1000f
                    py = g.grounding.y * screenH / 1000f
                }
                acc.tap(px, py)
            }
        }
    }

    /** One vision re-check for an AMBIGUOUS verification (not a blind retry). */
    private suspend fun visionRecheck(task: String, action: AgentLoop.PlannedAction, after: List<ScreenVision.UiElement>): Boolean? {
        val jpeg = acc.screenshotJpeg() ?: return null
        val beforeDesc = "(tree fingerprint check was ambiguous)"
        val afterDesc = screenTexts(after).take(40).joinToString("\n")
        val raw = groundWithVision(
            VisionGrounding.buildVerifyPrompt(task, "${action.type} ${action.targetText}", beforeDesc, afterDesc),
            jpeg
        ) ?: return null
        return when (val v = VisionGrounding.parseVerifyResponse(raw)) {
            is VisionGrounding.VerifyResult.Bad -> null
            is VisionGrounding.VerifyResult.Ok -> v.answer.changed
        }
    }

    /**
     * Multimodal Gemini call: prompt + inlineData base64 JPEG.
     * Gemini-only, x-goog-api-key header, same style as GeminiChat.
     * Returns the model's raw text reply, or null on any failure
     * (the engine then falls back to the tree / stops — never crashes).
     */
    private fun groundWithVision(prompt: String, jpeg: ByteArray): String? {
        if (Prefs.apiKey.isBlank()) return null
        return runCatching {
            val body = JSONObject()
                .put("contents", org.json.JSONArray().put(
                    JSONObject().put("parts", org.json.JSONArray()
                        .put(JSONObject().put("text", prompt))
                        .put(JSONObject().put("inlineData", JSONObject()
                            .put("mimeType", "image/jpeg")
                            .put("data", Base64.encodeToString(jpeg, Base64.NO_WRAP))))
                    )
                ))
                .put("generationConfig", JSONObject()
                    .put("responseMimeType", "application/json")
                    .put("temperature", 0.2))
            val conn = (URL("$GEMINI_BASE/models/$VISION_MODEL:generateContent").openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = 30_000
                readTimeout = 60_000
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
                setRequestProperty("x-goog-api-key", Prefs.apiKey)
            }
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(body.toString()) }
            val text = BufferedReader(InputStreamReader(
                if (conn.responseCode in 200..299) conn.inputStream else conn.errorStream, Charsets.UTF_8
            )).use { it.readText() }
            conn.disconnect()
            val j = JSONObject(text)
            j.optJSONArray("candidates")?.optJSONObject(0)?.optJSONObject("content")
                ?.optJSONArray("parts")?.let { parts ->
                    (0 until parts.length()).mapNotNull { parts.optJSONObject(it)?.optString("text") }
                        .joinToString("").takeIf { it.isNotBlank() }
                }
        }.getOrNull()
    }
}
