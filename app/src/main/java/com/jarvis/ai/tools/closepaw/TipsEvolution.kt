package com.jarvis.ai.tools.closepaw

/**
 * TipsEvolution — the Mobile-Agent-E self-evolution layer, ported to Kotlin.
 *
 * Source: X-PLUG/MobileAgent (MIT), Mobile-Agent-E (Manager / Operator /
 * Tips / Shortcuts): after each task the agent records TIPS (lessons from
 * what failed and what worked instead) and SHORTCUTS (evolved high-level
 * action sequences). On Mobile-Eval-E, evolution lifts satisfaction
 * 75.1% → 86.9% and cuts termination errors 32% → 12%.
 *
 * Ported here as two pure stores:
 *  - [TipsStore]: failure lessons. When a step fails and a LATER retry
 *    with a different strategy succeeds, the lesson ("X didn't work
 *    here, Y did") is recorded under the task signature and injected
 *    into the next plan prompt for similar tasks.
 *  - [ShortcutStats]: evolution bookkeeping for [AgentLoop.ShortcutStore]
 *    entries. A shortcut is PROMOTED after 2 successful replays and
 *    RETIRED after 2 failed replays — a stale shortcut (app UI changed)
 *    stops being tried instead of failing forever.
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object TipsEvolution {

    data class Tip(val trigger: String, val lesson: String)

    /** Serializable Tips store (cap 50, oldest evicted; malformed JSON loads nothing). */
    class TipsStore(val maxEntries: Int = 50) {
        private val tips = ArrayList<Tip>()

        fun record(trigger: String, lesson: String) {
            if (trigger.isBlank() || lesson.isBlank()) return
            tips.removeAll { it.trigger == trigger }
            tips.add(Tip(trigger, lesson))
            while (tips.size > maxEntries) tips.removeAt(0)
        }

        /**
         * Builds ONE lesson from a run's history: for every step that
         * failed (UNCHANGED) and was later followed by a CHANGED step
         * with a different strategy, record "tried X, did Y instead".
         * Returns the new tips (may be empty — no invention).
         */
        fun recordFromHistory(history: List<AgentLoop.StepRecord>): List<Tip> {
            val made = ArrayList<Tip>()
            for (i in history.indices) {
                val failed = history[i]
                if (failed.verification != ScreenVision.ScreenChange.UNCHANGED) continue
                val later = history.subList(i + 1, history.size)
                    .firstOrNull { it.verification == ScreenVision.ScreenChange.CHANGED }
                    ?: continue
                if (later.action.strategy == failed.action.strategy &&
                    later.action.elementId == failed.action.elementId
                ) continue
                val trigger = failed.action.targetText.ifBlank { failed.action.type.name }
                val lesson = "“$trigger” tap-e kaj hoy ni; “${later.action.targetText.ifBlank { later.action.type.name }}” (${later.action.strategy}) diye hoyeche — prothome ota try koro."
                record(trigger, lesson)
                made.add(Tip(trigger, lesson))
            }
            return made
        }

        /** Tips whose trigger appears in the task (or vice versa) — injected into the plan prompt. */
        fun relevantTips(task: String): List<Tip> {
            val low = task.lowercase()
            return tips.filter { low.contains(it.trigger.lowercase()) || it.trigger.lowercase().contains(low.trim()) }
        }

        fun size(): Int = tips.size

        fun toJson(): String {
            val sb = StringBuilder("[")
            for ((i, t) in tips.withIndex()) {
                if (i > 0) sb.append(',')
                sb.append("{\"t\":").append(ScreenVision.jsonStr(t.trigger))
                sb.append(",\"l\":").append(ScreenVision.jsonStr(t.lesson)).append('}')
            }
            return sb.append(']').toString()
        }

        fun fromJson(json: String) {
            tips.clear()
            if (json.isBlank()) return
            val objRe = Regex("\\{([^}]*)\\}")
            for (m in objRe.findAll(json)) {
                val o = "{${m.groupValues[1]}}"
                val trigger = VisionGrounding.extractString(o, "t") ?: continue
                val lesson = VisionGrounding.extractString(o, "l") ?: continue
                if (trigger.isNotBlank() && lesson.isNotBlank()) {
                    tips.add(Tip(trigger, lesson))
                    while (tips.size > maxEntries) tips.removeAt(0)
                }
            }
        }
    }

    /** Evolution bookkeeping for one shortcut signature. */
    data class ShortcutStats(val signature: String, var successes: Int = 0, var failures: Int = 0) {
        /** Promoted after 2 successful replays — trusted, tried first. */
        val isPromoted: Boolean get() = successes >= 2
        /** Retired after 2 failed replays — stale (app UI changed), stop trying it. */
        val isRetired: Boolean get() = failures >= 2
    }

    /** Per-signature success/failure counts for the shortcut store. */
    class EvolutionTracker {
        private val stats = LinkedHashMap<String, ShortcutStats>()

        fun noteReplay(signature: String, success: Boolean): ShortcutStats {
            val s = stats.getOrPut(signature) { ShortcutStats(signature) }
            if (success) s.successes++ else s.failures++
            return s
        }

        fun statsFor(signature: String): ShortcutStats? = stats[signature]

        fun retiredSignatures(): List<String> = stats.values.filter { it.isRetired }.map { it.signature }

        fun shouldTryShortcut(signature: String): Boolean {
            val s = stats[signature] ?: return true
            return !s.isRetired
        }
    }
}
