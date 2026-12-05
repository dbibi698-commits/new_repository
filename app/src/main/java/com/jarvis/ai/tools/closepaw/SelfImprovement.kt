package com.jarvis.ai.tools.closepaw

/**
 * SelfImprovement — the autonomous self-improvement loop.
 *
 * What it does, all by itself, in background mode, nothing on screen
 * unless the user asks to see it:
 *  1. LEARN from every completed task: [TaskMemory] records the
 *     outcome (task signature, success, steps, time, brain used,
 *     which tip/shortcut helped). The next similar task reuses it.
 *  2. IMPROVE ROUTINES automatically (data-level, safe): promote
 *     shortcuts that keep working, retire stale ones, record new
 *     tips from failed-then-fixed steps, and re-pick the best brain
 *     from measured stats (see BrainRouter). These are data changes —
 *     they apply immediately and can never break the build.
 *  3. FIX ITS OWN CODE through the EXISTING self-fix path
 *     (SelfImprove.improveSelf → draft → GitHub repo → Actions build):
 *     only when there is a RECORDED crash/failure with a CLEAR
 *     diagnosis, at most once per analysis, and the result is
 *     reported. Code is never hot-swapped in the running app (Android
 *     cannot do that) — a fix ships as a new build, like every other
 *     update. No fix is attempted without a diagnosis.
 *
 * HONEST LIMIT (standing): this does NOT train a frontier LLM on the
 * phone — that needs data-centre compute no phone has. What the agent
 * builds by itself is a BETTER AGENT: better routines, better code,
 * better task memory, better model choices.
 *
 * State lives in the agent's own storage (JSONL in agent_storage/),
 * never in Settings (no new Settings rows — the Settings screen stays
 * the API-key box only).
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object SelfImprovement {

    /** One completed task's outcome, for learning. */
    data class TaskOutcome(
        val signature: String,
        val success: Boolean,
        val steps: Int,
        val millis: Long,
        val brainId: String,
        val tipUsed: Boolean,
        val shortcutUsed: Boolean,
        val failReason: String = ""
    )

    /** Append-only task memory (JSONL, one outcome per line). */
    object TaskMemory {
        fun toJsonLine(o: TaskOutcome): String {
            val sb = StringBuilder("{")
            sb.append("\"s\":").append(ScreenVision.jsonStr(o.signature))
            sb.append(",\"ok\":").append(o.success)
            sb.append(",\"steps\":").append(o.steps)
            sb.append(",\"ms\":").append(o.millis)
            sb.append(",\"brain\":").append(ScreenVision.jsonStr(o.brainId))
            sb.append(",\"tip\":").append(o.tipUsed)
            sb.append(",\"cut\":").append(o.shortcutUsed)
            sb.append(",\"why\":").append(ScreenVision.jsonStr(o.failReason))
            return sb.append('}').toString()
        }

        fun fromJsonLine(line: String): TaskOutcome? {
            if (line.isBlank()) return null
            val sig = VisionGrounding.extractString(line, "s") ?: return null
            val ok = VisionGrounding.extractBool(line, "ok") ?: false
            val steps = VisionGrounding.extractInt(line, "steps") ?: 0
            val ms = (VisionGrounding.extractInt(line, "ms") ?: 0).toLong()
            val brain = VisionGrounding.extractString(line, "brain") ?: ""
            val tip = VisionGrounding.extractBool(line, "tip") ?: false
            val cut = VisionGrounding.extractBool(line, "cut") ?: false
            val why = VisionGrounding.extractString(line, "why") ?: ""
            return TaskOutcome(sig, ok, steps, ms, brain, tip, cut, why)
        }

        fun parseAll(jsonl: String): List<TaskOutcome> =
            jsonl.lines().mapNotNull { fromJsonLine(it) }
    }

    /** What the periodic analysis found. */
    data class Analysis(
        val totalTasks: Int,
        val successRate: Double,
        val avgSteps: Double,
        val avgMs: Long,
        /** Signatures failing most often (top 3) — candidates for new tips / routine fixes. */
        val topFailures: List<Pair<String, Int>>,
        /** Whether shortcuts/tips are actually helping (success rate with vs without). */
        val shortcutHelps: Boolean,
        /** Code-fix candidates: recorded crash/failure reasons worth a self-fix draft (max 1 per analysis). */
        val fixCandidates: List<String>
    )

    /** Analyses recorded outcomes. Pure; the caller decides what to apply. */
    fun analyze(outcomes: List<TaskOutcome>): Analysis {
        if (outcomes.isEmpty()) {
            return Analysis(0, 1.0, 0.0, 0L, emptyList(), false, emptyList())
        }
        val total = outcomes.size
        val ok = outcomes.count { it.success }
        val avgSteps = outcomes.sumOf { it.steps }.toDouble() / total
        val avgMs = outcomes.sumOf { it.millis } / total
        val fails = outcomes.filter { !it.success }
            .groupingBy { it.signature }.eachCount()
            .entries.sortedByDescending { it.value }.take(3)
            .map { it.key to it.value }
        val withHelp = outcomes.filter { it.tipUsed || it.shortcutUsed }
        val withoutHelp = outcomes.filter { !it.tipUsed && !it.shortcutUsed }
        val helpRate = if (withHelp.isNotEmpty()) withHelp.count { it.success }.toDouble() / withHelp.size else 1.0
        val noHelpRate = if (withoutHelp.isNotEmpty()) withoutHelp.count { it.success }.toDouble() / withoutHelp.size else 1.0
        val fixCandidates = fails
            .filter { it.second >= 2 }
            .map { it.first }
            .take(1)
        return Analysis(
            totalTasks = total,
            successRate = ok.toDouble() / total,
            avgSteps = avgSteps,
            avgMs = avgMs,
            topFailures = fails,
            shortcutHelps = helpRate >= noHelpRate,
            fixCandidates = fixCandidates
        )
    }

    /** Plain-words summary of an analysis (for the occasional report — background, only when asked). */
    fun report(a: Analysis): String {
        if (a.totalTasks == 0) return "Ekhono kono kaj-er record nei — prothom kaj sesh holei shikhte shuru korbo."
        val sb = StringBuilder()
        sb.append("Ami ${a.totalTasks} kaj theke shikhlam: sofol ${"%.0f".format(a.successRate * 100)}%, ")
        sb.append("gore ${"%.1f".format(a.avgSteps)} step, ${a.avgMs}ms. ")
        if (a.shortcutHelps) sb.append("Shortcut/tips kaj korche — aro valo hoche. ")
        if (a.topFailures.isNotEmpty()) {
            sb.append("Sobcheye beshi fail: ${a.topFailures.joinToString { "${it.first} (${it.second} bar)" }}. ")
        }
        if (a.fixCandidates.isNotEmpty()) {
            sb.append("Etar fix draft korbo: ${a.fixCandidates[0]}.")
        }
        return sb.toString().trim()
    }
}
