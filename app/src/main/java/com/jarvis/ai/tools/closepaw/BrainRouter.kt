package com.jarvis.ai.tools.closepaw

/**
 * BrainRouter — picks the best available brain per task, and learns
 * which one is actually best from measured results.
 *
 * BRAIN DECISION (free-API research, verified live 2026-12-05,
 * ~/workspace/research_notes/best-free-llm-apis-20261205-0522/report.md):
 * Google Gemini stays the brain — Gemini 4 Hydrogen FIRST (verified
 * "Free of charge" on Google's pricing page), Gemini 3.8 Flash as the
 * fallback. Groq (gpt-oss-120b) is the fast TEXT fallback and OpenRouter
 * :free (Nemotron 3.5 Super VL) the VISION fallback — fallbacks ONLY,
 * used when Gemini is quota-exhausted AND their free keys are stored.
 * NEVER primary. NEVER: Mistral (free API gone Nov 2026), Together /
 * Hugging Face (no free tier), DeepSeek API (paid), Gemini 4 Argon
 * (deprecated 15 Dec 2026), Carbon / Neon / 3.1 Pro Preview (paid-only).
 *
 * HONEST LIMIT (standing): this does NOT train a frontier LLM on the
 * phone — that needs data-centre compute no phone has. What it does
 * is choose, per task, among the brains the app can already call, and
 * remember which one was fastest + most reliable for which kind of
 * task. No free model beats the December 2026 frontier overall — free
 * Gemini 3.8 Flash beats the 2025 frontier generation (GPT-5, Claude
 * Sonnet 4.5, Gemini 3 Pro) on several same-table benchmarks, and
 * trails the Dec 2026 top tier (Carbon, Opus 5.5, GPT-5.4/5.6/6).
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object BrainRouter {

    /** One callable brain. */
    data class Brain(
        val id: String,
        /** Gemini model name, or the provider model id for fallbacks. */
        val model: String,
        val enabled: Boolean,
        /** What it is best at: fast | reasoning | vision | text-fallback. */
        val strength: String,
        /** True when a stored free key is required before this brain can be picked. */
        val needsKey: Boolean = false,
        val notes: String = ""
    )

    /** The registry: only ENABLED brains with their key present (if needed) are ever picked. */
    object BrainRegistry {
        val GEMINI_HYDROGEN = Brain(
            id = "gemini-hydrogen",
            model = "gemini-4-hydrogen",
            enabled = true,
            strength = "reasoning",
            notes = "PRIMARY (verified free Dec 2026). Frontier-class, native multimodal + tool calling, 1M ctx."
        )
        val GEMINI_FLASH = Brain(
            id = "gemini-flash",
            model = "gemini-3.8-flash",
            enabled = true,
            strength = "fast",
            notes = "FALLBACK (verified free). Fast grounding, planning, code. Beats GPT-5 / Sonnet 4.5 on several boards."
        )
        val GROQ_GPT_OSS = Brain(
            id = "groq-gpt-oss",
            model = "openai/gpt-oss-120b",
            enabled = true,
            strength = "text-fallback",
            needsKey = true,
            notes = "FALLBACK ONLY (free Groq tier: 30 RPM / 1,000 RPD / 200k TPD). Text-only, no vision. Fast."
        )
        val OPENROUTER_SUPER_VL = Brain(
            id = "openrouter-super-vl",
            model = "nvidia/nemotron-3.5-super-vl:free",
            enabled = true,
            strength = "vision",
            needsKey = true,
            notes = "FALLBACK ONLY (OpenRouter :free: 50 requests/day shared, 20 RPM). Vision. Lineup rotates — check live models API."
        )
        val GUI_OWL_REFERENCE = Brain(
            id = "gui-owl-1.5",
            model = "gui-owl-1.5",
            enabled = false,
            strength = "vision",
            notes = "REFERENCE brain (Mobile-Agent-v3, 71.6% AndroidWorld). Does NOT run in the APK (7B VLM, server GPU/API). Its grounding role is done by Gemini VLM."
        )

        /** Brains that must NEVER be picked: paid-only / deprecated / no free tier. */
        val NEVER_PICK = listOf(
            "gemini-4-argon", "gemini-4-carbon", "gemini-4-neon", "gemini-3.1-pro-preview",
            "mistral", "together", "huggingface", "deepseek"
        )

        fun enabledBrains(keysPresent: Set<String> = emptySet()): List<Brain> =
            listOf(GEMINI_HYDROGEN, GEMINI_FLASH, GROQ_GPT_OSS, OPENROUTER_SUPER_VL, GUI_OWL_REFERENCE)
                .filter { it.enabled && (!it.needsKey || it.id in keysPresent) }
    }

    /** Kind of work, for routing. */
    enum class TaskKind { FAST_GROUNDING, CHAT, PLANNING, CODE, VISION }

    /** Classifies a task for routing (keyword-based, pure). */
    fun kindFor(task: String, needsVision: Boolean = false): TaskKind {
        val low = task.lowercase()
        return when {
            needsVision -> TaskKind.VISION
            low.contains("code") || low.contains("app banao") || low.contains("build") || low.contains("project") -> TaskKind.CODE
            low.contains("plan") || low.contains("research") || low.contains("compare") -> TaskKind.PLANNING
            low.contains("tap") || low.contains("screen") || low.contains("kholo") || low.contains("open") -> TaskKind.FAST_GROUNDING
            else -> TaskKind.CHAT
        }
    }

    /** Measured result of one brain call (recorded by the caller). */
    data class CallStats(var calls: Int = 0, var ok: Int = 0, var totalMs: Long = 0L) {
        val successRate: Double get() = if (calls == 0) 1.0 else ok.toDouble() / calls
        val avgMs: Long get() = if (calls == 0) 0 else totalMs / calls
    }

    /**
     * Picks the brain for a task. Primary is Gemini 4 Hydrogen for
     * everything except fast grounding (Flash). If the primary's
     * MEASURED success rate is poor (< 50% over ≥ 3 calls) and another
     * enabled brain is available, the best-measured alternative wins —
     * that is the "best brain" learning. Never picks a disabled brain,
     * never picks a paid-only model, never picks a key-gated fallback
     * whose key is absent.
     */
    fun pickBrain(
        kind: TaskKind,
        keysPresent: Set<String> = emptySet(),
        stats: Map<String, CallStats> = emptyMap()
    ): Brain {
        val enabled = BrainRegistry.enabledBrains(keysPresent)
        if (enabled.isEmpty()) return BrainRegistry.GEMINI_HYDROGEN // fail-safe: verified-free default
        val primary = when (kind) {
            TaskKind.FAST_GROUNDING -> BrainRegistry.GEMINI_FLASH
            else -> BrainRegistry.GEMINI_HYDROGEN
        }
        val primaryStats = stats[primary.id]
        val primaryFailing = primaryStats != null && primaryStats.calls >= 3 && primaryStats.successRate < 0.5
        if (!primaryFailing) return primary
        val alternatives = enabled.filter { it.id != primary.id }
        if (alternatives.isEmpty()) return primary
        return alternatives.sortedWith(
            compareByDescending<Brain> { stats[it.id]?.successRate ?: 1.0 }
                .thenBy { stats[it.id]?.avgMs ?: 0L }
        ).first()
    }
}
