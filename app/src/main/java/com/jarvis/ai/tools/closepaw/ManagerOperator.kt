package com.jarvis.ai.tools.closepaw

/**
 * ManagerOperator — the Mobile-Agent-v3 / Mobile-Agent-E multi-agent
 * structure, ported to Kotlin.
 *
 * Source: X-PLUG/MobileAgent (MIT, 9,427 stars).
 *  - Mobile-Agent-v2 (NeurIPS 2024): Planning / Decision / Reflection
 *    agents. The Planning agent decomposes the task; the Decision agent
 *    picks ONE action per step; the Reflection agent judges it.
 *  - Mobile-Agent-v3/v3.5: the same multi-agent loop over the GUI-Owl
 *    VLM brain (73.3% AndroidWorld for v3, 71.6% for GUI-Owl-1.5).
 *  - Mobile-Agent-E: Manager / Operator / Tips / Shortcuts — the
 *    self-evolving variant. Evolution (learned Tips + Shortcuts) lifts
 *    satisfaction 75.1% → 86.9% and cuts termination errors 32% → 12%
 *    on Mobile-Eval-E (25 multi-app tasks).
 *
 * PORT (not a literal translation — Mobile-Agent is Python + ADB, which
 * cannot run inside a Kotlin APK):
 *  - MANAGER: [decomposePrompt] asks Gemini (the app's only brain) to
 *    split the task into subgoals; [ManagerState] tracks which subgoal
 *    the Operator is on. The Operator is [AgentLoop.Run] — one action
 *    per step, same as Mobile-Agent's Decision/Operator agent.
 *  - BRAIN HONESTY: the brain here is Gemini (Gemini-only rule for this
 *    app). GUI-Owl-1.5 is the REFERENCE brain Mobile-Agent-v3 runs on
 *    (71.6% AndroidWorld); it is a 7B VLM that needs server GPU or a
 *    hosted API — it does NOT run inside this APK. What is ported is
 *    its ROLE (screenshot → grounded action), implemented by
 *    [VisionGrounding] with Gemini VLM. The single swap point, if the
 *    user ever provides a GUI-Owl-compatible endpoint, is
 *    ClosePawEngine.groundWithVision — nothing else would change.
 *  - MULTITASKING: one screen, one foreground app — true parallel GUI
 *    driving of two apps is impossible on one phone. Multitasking here
 *    means [TaskQueue]: the Manager queues tasks, the Operator works
 *    them one at a time in priority order, and screen-free steps
 *    (downloads, API uploads, scheduling) run in the background without
 *    blocking the screen. A task waiting on a download yields the
 *    Operator instead of holding the screen.
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object ManagerOperator {

    /** One subgoal from the Manager's decomposition. */
    data class Subgoal(val title: String, var done: Boolean = false)

    /** Gemini prompt: split a task into small, ordered, verifiable subgoals. */
    fun decomposePrompt(task: String): String = buildString {
        append("You are the MANAGER of a phone-use agent (Mobile-Agent style). ")
        append("Split this task into small subgoals, each doable in 1-4 screen steps, in order. ")
        append("Reply with ONE JSON object only, no other text: ")
        append("{\"subgoals\": [\"first subgoal\", \"second subgoal\"]}. ")
        append("At most 5 subgoals. If the task is already one small step, return exactly one subgoal — the task itself. ")
        append("Never add a subgoal for CAPTCHA, OTP/2FA, fingerprint/face, payment or banking — those need the user. ")
        append("Task: ").append(task)
    }

    /** Strict parse of the decomposition reply; null when malformed (caller falls back to one subgoal = the task). */
    fun parseSubgoals(raw: String?): List<Subgoal>? {
        if (raw.isNullOrBlank()) return null
        val obj = VisionGrounding.extractJsonObject(raw) ?: return null
        // Find the "subgoals" array and pull its string items.
        val arrStart = obj.indexOf("\"subgoals\"")
        if (arrStart < 0) return null
        val open = obj.indexOf('[', arrStart)
        val close = obj.indexOf(']', open)
        if (open < 0 || close < 0 || close <= open) return null
        val body = obj.substring(open + 1, close)
        val items = ArrayList<String>()
        val strRe = Regex("\"((?:[^\"\\\\]|\\\\.)*)\"")
        for (m in strRe.findAll(body)) {
            val s = VisionGrounding.extractString("{\"v\":\"${m.groupValues[1]}\"}", "v") ?: continue
            if (s.isNotBlank()) items.add(s.trim())
            if (items.size >= 5) break
        }
        if (items.isEmpty()) return null
        return items.map { Subgoal(it) }
    }

    /** Tracks the Manager's subgoals for one task. */
    class ManagerState(task: String, subgoals: List<Subgoal>? = null) {
        val task: String = task
        val subgoals: List<Subgoal> = (subgoals?.takeIf { it.isNotEmpty() } ?: listOf(Subgoal(task)))
        private var index: Int = 0

        /** The subgoal the Operator is working on now. */
        fun current(): Subgoal = subgoals[index.coerceIn(subgoals.indices)]

        fun currentIndex(): Int = index

        fun total(): Int = subgoals.size

        /** True when the current subgoal is done AND there is a next one. */
        fun advance(): Boolean {
            subgoals[index].done = true
            if (index + 1 < subgoals.size) {
                index++
                return true
            }
            return false
        }

        fun allDone(): Boolean = subgoals.all { it.done }

        fun progressText(): String = "Subgoal ${index + 1}/${subgoals.size}: ${current().title}"
    }

    /** One queued background/foreground task for multitasking. */
    data class QueuedTask(
        val task: String,
        val priority: Int = 0,
        val mode: AgentMode = AgentMode.VISIBLE_TAP
    )

    /**
     * The Manager's queue: tasks wait in priority order (higher first,
     * FIFO inside a priority). The Operator takes one at a time — one
     * screen, one foreground app. Screen-free work (downloads, API
     * uploads, scheduling) does not block the queue.
     */
    class TaskQueue {
        private val tasks = ArrayDeque<QueuedTask>()

        fun add(task: QueuedTask) {
            // Insert after all tasks with priority >= the new one (stable FIFO per priority).
            var at = tasks.size
            for (i in tasks.indices) {
                if (tasks[i].priority < task.priority) {
                    at = i
                    break
                }
            }
            tasks.add(at, task)
        }

        fun next(): QueuedTask? = if (tasks.isEmpty()) null else tasks.removeFirst()

        fun peek(): QueuedTask? = tasks.firstOrNull()

        fun pending(): Int = tasks.size

        fun clear() = tasks.clear()
    }
}
