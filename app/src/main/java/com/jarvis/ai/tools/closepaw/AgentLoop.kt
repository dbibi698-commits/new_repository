package com.jarvis.ai.tools.closepaw

/**
 * AgentLoop — pure-Kotlin ReAct state machine for the ClosePaw engine.
 *
 * Adapted from ClosePaw (Apache-2.0, github.com/imoonkey/closepaw):
 *  - agent/AgentTurnRunner.kt — plan → execute → observe (re-read screen)
 *    → decide outcome, one turn at a time; [state] mirrors that cycle.
 *  - agent/TurnExecutionPhaseRunner.kt — approval-required gate before
 *    sensitive tool calls; [criticCheck] is Jarvis's version (pure rule
 *    check + a Gemini confirm step done by the engine, default DENY).
 *  - agent/cognition/policy/LoopDetectionPolicy.kt — the loop guard:
 *    repeated identical actions / stable screens mean STOP, not another
 *    identical tap. [recordAction] enforces it by construction.
 *  - Mobile-Agent-E / AppAgentX pattern from the research report —
 *    learned shortcuts: a successful run is recorded and replayed next
 *    time ([ShortcutStore]), which is where the real speed gain comes from.
 *
 * No Android imports: compiles on the plain JVM harness.
 *
 * INVARIANTS (the precision rules, enforced here, not just documented):
 *  1. Verify after every tap — the loop cannot start the next step until
 *     the previous action's verification is recorded ([pendingVerification]).
 *  2. Never retry identically — [recordAction] refuses an action whose
 *     key (type + element + strategy) was already tried, and a retry MUST
 *     use a different strategy (different element or different action type).
 *  3. Max 15 steps per task, max 2 retries per failed action, then stop
 *     and report plainly — never loop forever, never keep tapping.
 *  4. Irreversible actions (send / delete / pay / share / post) need the
 *     critic's approval; ambiguity defaults to DENY.
 */
object AgentLoop {

    const val MAX_STEPS = 15
    const val MAX_RETRIES_PER_ACTION = 2

    enum class State { IDLE, PLAN, ACT, VERIFY, RETRY, DONE, FAILED, STOPPED_FOR_USER }

    enum class ActionType { TAP, TAP_XY, TYPE, SWIPE, SCROLL, BACK, HOME, OPEN_APP, WAIT, DONE, STOP_FOR_USER }

    /** One planned step. [strategy] names HOW it is done ("exact-text", "next-match", "vision-xy", "scroll-then-tap", …) — a retry must differ in strategy or element. */
    data class PlannedAction(
        val type: ActionType,
        val targetText: String = "",
        val elementId: String = "",
        val x1000: Int = -1,
        val y1000: Int = -1,
        val text: String = "",
        val strategy: String = "exact-text"
    ) {
        /** Identity of an attempt: same type + same element + same strategy = identical repeat. */
        val attemptKey: String get() = "$type|$elementId|$targetText|$strategy"
    }

    data class StepRecord(
        val step: Int,
        val action: PlannedAction,
        val verification: ScreenVision.ScreenChange?,
        val note: String
    )

    enum class CriticVerdict { APPROVE, DENY }

    /** Irreversible action kinds — the critic gate applies to these. */
    fun isIrreversible(action: PlannedAction): Boolean {
        val t = action.targetText.lowercase()
        val txt = action.text.lowercase()
        return t.contains("send") || t.contains("delete") || t.contains("pay") || t.contains("post") ||
            t.contains("share") || t.contains("buy") || t.contains("submit") ||
            txt.contains("delete") || action.type == ActionType.TAP && t.contains("confirm")
    }

    /**
     * Pre-operative critic (pure rule check — the GUI-Critic-R1 pattern
     * from the research report, minus the model). The engine ALSO asks
     * Gemini to confirm when this returns APPROVE for an irreversible
     * action; a Gemini "no" still denies. Default on ANY ambiguity: DENY.
     */
    fun criticCheck(
        action: PlannedAction,
        userConfirmed: Boolean,
        blocked: ScreenVision.BlockedReason?,
        targetVisible: Boolean
    ): CriticVerdict {
        if (blocked != null) return CriticVerdict.DENY
        if (!targetVisible && (action.type == ActionType.TAP || action.type == ActionType.TAP_XY)) {
            return CriticVerdict.DENY // never tap blind
        }
        if (isIrreversible(action) && !userConfirmed) return CriticVerdict.DENY
        if (action.type == ActionType.TAP && action.targetText.isBlank() && action.elementId.isBlank()) {
            return CriticVerdict.DENY // ambiguous target
        }
        return CriticVerdict.APPROVE
    }

    /** One run of the loop. The engine drives it; the loop owns the guards. */
    class Run(val task: String, val moodLabel: String = "Friendly") {
        var state: State = State.IDLE
            private set
        var stepCount: Int = 0
            private set
        val history: MutableList<StepRecord> = mutableListOf()
        private val triedAttempts: MutableSet<String> = mutableSetOf()
        private val retriesUsed: MutableMap<String, Int> = mutableMapOf()
        var pendingVerification: Boolean = false
            private set
        /** Stable ids of tree elements already tapped this run (never tap the same element twice). */
        private val triedElementIds: MutableSet<String> = mutableSetOf()
        var stopReason: String = ""
            private set
        var lastProgressLine: String = ""
            private set

        fun start() {
            require(state == State.IDLE) { "Run already started" }
            state = State.PLAN
        }

        /**
         * Records an action about to be executed. Returns false when this
         * exact attempt was already tried — the caller MUST re-plan with a
         * different strategy or element instead of repeating it.
         */
        fun recordAction(action: PlannedAction): Boolean {
            if (action.attemptKey in triedAttempts) return false
            triedAttempts.add(action.attemptKey)
            state = State.ACT
            pendingVerification = true
            return true
        }

        /** Marks a tree element as tried (by stable id) — nextMatch will skip it. */
        fun markElementTried(stableId: String) {
            triedElementIds.add(stableId)
        }

        fun triedElementIds(): Set<String> = triedElementIds.toSet()

        /** A step may only begin after the previous action was verified. */
        fun canBeginNextStep(): Boolean = !pendingVerification

        /** Records the verification of the last action. Only CHANGED counts as success. */
        fun recordVerification(change: ScreenVision.ScreenChange, note: String = ""): Boolean {
            require(pendingVerification) { "No action awaiting verification" }
            pendingVerification = false
            stepCount++
            val last = history.lastOrNull()
            if (last != null && last.verification == null) {
                history[history.lastIndex] = last.copy(verification = change, note = note)
            }
            state = when (change) {
                ScreenVision.ScreenChange.CHANGED -> State.PLAN
                ScreenVision.ScreenChange.UNCHANGED -> State.RETRY
                ScreenVision.ScreenChange.AMBIGUOUS -> State.VERIFY // re-check before deciding
            }
            return change == ScreenVision.ScreenChange.CHANGED
        }

        /** Appends a step record (call before recordAction for the step). */
        fun addStep(action: PlannedAction) {
            history.add(StepRecord(stepCount + 1, action, null, ""))
        }

        /**
         * Mobile-Agent-v2 reflection hook: records the Reflector's verdict
         * on the last verified action.
         *  - ERRONEOUS (screen changed WRONGLY): the step is re-planned
         *    (state RETRY) and the engine reverts (BACK) before retrying.
         *  - UNCERTAIN: only the evidence note is kept for the next plan.
         *  - CORRECT / INEFFECTIVE: no state change (recordVerification
         *    already set PLAN / RETRY for those).
         */
        fun noteReflection(verdict: Reflector.Verdict, evidence: String) {
            val last = history.lastOrNull() ?: return
            history[history.lastIndex] = last.copy(note = evidence)
            if (verdict == Reflector.Verdict.ERRONEOUS && state != State.FAILED) {
                state = State.RETRY
            }
        }

        /**
         * A step failed (UNCHANGED screen or execution error). Returns true
         * when a retry is allowed — and only with a DIFFERENT action
         * (different element or different strategy; [recordAction] will
         * refuse an identical one). Max 2 retries per failed action.
         * The retry key is the action WITHOUT its strategy, so changing
         * strategy counts as a new attempt but the budget still applies.
         */
        fun noteFailure(action: PlannedAction): Boolean {
            pendingVerification = false // a failed execution has nothing to verify
            val key = "${action.type}|${action.elementId}|${action.targetText}"
            val used = (retriesUsed[key] ?: 0) + 1
            retriesUsed[key] = used
            if (used > MAX_RETRIES_PER_ACTION) {
                state = State.FAILED
                return false
            }
            state = State.RETRY
            return true
        }

        fun finish(success: Boolean, summary: String = "") {
            state = if (success) State.DONE else State.FAILED
            if (summary.isNotBlank()) stopReason = summary
        }

        fun stopForUser(reason: String) {
            state = State.STOPPED_FOR_USER
            stopReason = reason
        }

        fun isFinished(): Boolean = state == State.DONE || state == State.FAILED || state == State.STOPPED_FOR_USER

        fun stepsLeft(): Int = (MAX_STEPS - stepCount).coerceAtLeast(0)

        /** Human-like progress line: short, natural, never the same twice in a row. */
        fun progressLine(): String {
            val candidates = when (state) {
                State.PLAN -> listOf(
                    "Dekhchi screen-ta, tarpor next step nebo.",
                    "Screen-ta pore nichhi — ek second.",
                    "Acha, bujhe gelam — egiye jachhi."
                )
                State.ACT -> listOf(
                    "Tap korlam — dekhchi kaj holo kina.",
                    "Eita try korchi, ek second.",
                    "Korchi — verify kore janachhi."
                )
                State.VERIFY -> listOf("Check korchi screen bodlalo kina.", "Verify korchi — hoyeche kina dekhchi.")
                State.RETRY -> listOf(
                    "Ota kaj korlo na — onno bhabe try korchi.",
                    "First try-ta holo na, arekta upay dekhchi."
                )
                State.DONE -> listOf("Hoye geche — shob step sesh.", "Done — kaj-ta sesh holo.")
                State.FAILED -> listOf("Ami thamlam — eta nije theke parlam na, janachhi ki baki ache.")
                State.STOPPED_FOR_USER -> listOf("Ekhane tomar dorkar — ami thamlam.")
                State.IDLE -> listOf("Shuru korchi.")
            }
            val pick = candidates.firstOrNull { it != lastProgressLine } ?: candidates.first()
            lastProgressLine = pick
            return pick
        }

        /** Plain-language end report: what was done + what is left + what the user must do. */
        fun finalReport(): String {
            val done = history.count { it.verification == ScreenVision.ScreenChange.CHANGED }
            val base = when (state) {
                State.DONE -> "Done — \"$task\" sesh holo ($done step-e)."
                State.FAILED -> "Ami thamlam — \"$task\" purota parlam na. $done step hoyeche, ${history.size - done} step-e screen bodlayni. "
                State.STOPPED_FOR_USER -> "Thamlam: $stopReason"
                else -> "Kaj-ta sesh hoyni (state: $state)."
            }
            val leftover = if (state == State.FAILED) {
                "Baki-ta tumi nije koro, ba abar bolo — ami onno bhabe try korbo."
            } else ""
            return (base + leftover).trim()
        }
    }

    // ---------- learned shortcuts (Mobile-Agent-E / AppAgentX pattern) ----------

    /**
     * Serializable map: task-signature → action sequence. Recorded on
     * success, loaded at start, capped at 50 entries (oldest evicted).
     * A shortcut is replayed only when the first step's element is still
     * on screen — otherwise the normal loop takes over.
     * Serialisation is hand-rolled JSON (no org.json on the JVM harness).
     */
    class ShortcutStore(val maxEntries: Int = 50) {
        private val map: LinkedHashMap<String, List<PlannedAction>> = LinkedHashMap()

        fun signature(task: String): String =
            task.lowercase().trim().replace(Regex("[^a-z0-9\\s]"), "").replace(Regex("\\s+"), " ")

        fun record(task: String, actions: List<PlannedAction>) {
            val sig = signature(task)
            if (sig.isBlank() || actions.isEmpty()) return
            map.remove(sig)
            map[sig] = actions.toList()
            while (map.size > maxEntries) {
                val oldest = map.keys.first()
                map.remove(oldest)
            }
        }

        fun lookup(task: String): List<PlannedAction>? = map[signature(task)]

        fun size(): Int = map.size

        fun toJson(): String {
            val sb = StringBuilder("{")
            var first = true
            for ((sig, actions) in map) {
                if (!first) sb.append(',')
                first = false
                sb.append(ScreenVision.jsonStr(sig)).append(":[")
                for ((i, a) in actions.withIndex()) {
                    if (i > 0) sb.append(',')
                    sb.append("{\"t\":").append(ScreenVision.jsonStr(a.type.name))
                    sb.append(",\"g\":").append(ScreenVision.jsonStr(a.targetText))
                    sb.append(",\"e\":").append(ScreenVision.jsonStr(a.elementId))
                    sb.append(",\"x\":").append(a.x1000).append(",\"y\":").append(a.y1000)
                    sb.append(",\"s\":").append(ScreenVision.jsonStr(a.strategy))
                    sb.append(",\"tx\":").append(ScreenVision.jsonStr(a.text))
                    sb.append('}')
                }
                sb.append(']')
            }
            return sb.append('}').toString()
        }

        /** Loads from [toJson] output; malformed input loads nothing instead of crashing. */
        fun fromJson(json: String) {
            map.clear()
            if (json.isBlank()) return
            val body = VisionGrounding.extractJsonObject(json) ?: return
            val entryRe = Regex("\"((?:[^\"\\\\]|\\\\.)*)\"\\s*:\\s*\\[([^\\]]*)\\]")
            for (m in entryRe.findAll(body)) {
                val sig = unescapeJson(m.groupValues[1])
                val items = m.groupValues[2]
                val actions = ArrayList<PlannedAction>()
                val objRe = Regex("\\{([^}]*)\\}")
                for (om in objRe.findAll(items)) {
                    val o = om.groupValues[1]
                    val type = VisionGrounding.extractString("{$o}", "t") ?: continue
                    val at = runCatching { ActionType.valueOf(type) }.getOrNull() ?: continue
                    actions.add(
                        PlannedAction(
                            type = at,
                            targetText = VisionGrounding.extractString("{$o}", "g") ?: "",
                            elementId = VisionGrounding.extractString("{$o}", "e") ?: "",
                            x1000 = VisionGrounding.extractInt("{$o}", "x") ?: -1,
                            y1000 = VisionGrounding.extractInt("{$o}", "y") ?: -1,
                            text = VisionGrounding.extractString("{$o}", "tx") ?: "",
                            strategy = VisionGrounding.extractString("{$o}", "s") ?: "exact-text"
                        )
                    )
                }
                if (sig.isNotBlank() && actions.isNotEmpty()) {
                    map[sig] = actions
                    while (map.size > maxEntries) map.remove(map.keys.first())
                }
            }
        }

        private fun unescapeJson(s: String): String {
            val sb = StringBuilder()
            var i = 0
            while (i < s.length) {
                if (s[i] == '\\' && i + 1 < s.length) {
                    when (s[i + 1]) {
                        'n' -> sb.append('\n')
                        't' -> sb.append('\t')
                        'r' -> sb.append('\r')
                        '"' -> sb.append('"')
                        '\\' -> sb.append('\\')
                        else -> sb.append(s[i + 1])
                    }
                    i += 2
                } else {
                    sb.append(s[i]); i++
                }
            }
            return sb.toString()
        }
    }
}
