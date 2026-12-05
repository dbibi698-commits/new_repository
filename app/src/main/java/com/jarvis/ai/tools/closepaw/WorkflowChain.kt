package com.jarvis.ai.tools.closepaw

/**
 * WorkflowChain — cross-app workflows in ONE command.
 *
 * Example: "search Sheru → download the video → edit trim 10s →
 * caption 'Sheru entry' → upload youtube → gallery-te pathao"
 * becomes a typed step list: SEARCH → DOWNLOAD → EDIT → CAPTION →
 * UPLOAD → GALLERY. Each step runs in the mode it needs: background
 * steps (download, edit, API upload) run invisibly; screen steps
 * (in-app posting, picking a file) go through the visible-tap loop.
 *
 * Copyright boundary (standing): download → upload only for
 * CC-licensed or explicitly-permitted videos, attribution mandatory,
 * never a raw re-upload; Instagram original content only. The chain
 * carries the [ChainStep.permission] flag — a DOWNLOAD step for a
 * re-upload must be permission-checked BEFORE it runs (the reuse
 * rules from the Editz bot: YouTube license == creativeCommon, or an
 * explicit permission phrase; otherwise the step stops plainly).
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object WorkflowChain {

    enum class StepKind { SEARCH, DOWNLOAD, EDIT, CAPTION, UPLOAD, GALLERY, SCHEDULE, OTHER }

    data class Step(
        val kind: StepKind,
        /** Free text of the step (query / URL / edit command / caption / site / file name). */
        val arg: String,
        /** True when this step needs the screen (in-app flow, file picker). */
        val needsScreen: Boolean,
        /** For DOWNLOAD→UPLOAD reuse: permission proven (CC / explicit phrase) or not. */
        val permissionChecked: Boolean = false
    ) {
        fun describe(): String = when (kind) {
            StepKind.SEARCH -> "Search: $arg"
            StepKind.DOWNLOAD -> "Download: $arg"
            StepKind.EDIT -> "Edit: $arg"
            StepKind.CAPTION -> "Caption: $arg"
            StepKind.UPLOAD -> "Upload (${arg.ifBlank { "youtube" }})"
            StepKind.GALLERY -> "Gallery-te pathao: $arg"
            StepKind.SCHEDULE -> "Schedule: $arg"
            StepKind.OTHER -> arg
        }
    }

    data class Chain(val steps: List<Step>) {
        val size: Int get() = steps.size
    }

    private val SEPARATORS = listOf("→", "->", " then ", " tarpor ", " tarpor, ", " and then ")

    /**
     * Parses a one-command chain. Returns null when the text is a single
     * step (not a chain) — the caller then runs it as a normal task.
     * Splits on → / "then" / "tarpor"; each part is classified by keyword.
     */
    fun parse(text: String): Chain? {
        val low = text.lowercase()
        var parts: List<String>? = null
        for (sep in SEPARATORS) {
            if (low.contains(sep)) {
                parts = text.split(sep).map { it.trim() }.filter { it.isNotBlank() }
                break
            }
        }
        // Also: comma-separated imperative lists with 3+ verbs.
        if (parts == null) {
            val comma = text.split(",").map { it.trim() }.filter { it.isNotBlank() }
            if (comma.size >= 3 && comma.count { looksLikeStep(it) } >= 3) parts = comma
        }
        if (parts == null || parts.size < 2) return null
        return Chain(parts.map { classify(it) })
    }

    private fun looksLikeStep(part: String): Boolean {
        val l = part.lowercase()
        return l.contains("search") || l.contains("download") || l.contains("upload") ||
            l.contains("edit") || l.contains("caption") || l.contains("gallery") ||
            l.contains("schedule") || l.contains("khujo")
    }

    /** Classifies one chain part into a typed step. */
    fun classify(part: String): Step {
        val low = part.lowercase()
        val url = Regex("https?://\\S+").find(part)?.value ?: ""
        return when {
            low.contains("gallery") || low.contains("gallery-te") ->
                Step(StepKind.GALLERY, part, needsScreen = false)
            low.contains("upload") || low.contains("post") -> {
                val site = when {
                    low.contains("instagram") -> "instagram"
                    low.contains("facebook") -> "facebook"
                    else -> "youtube"
                }
                // API upload is background; in-app posting needs the screen.
                Step(StepKind.UPLOAD, site, needsScreen = site != "youtube")
            }
            low.contains("download") ->
                Step(StepKind.DOWNLOAD, url.ifBlank { part }, needsScreen = false)
            low.contains("search") || low.contains("khujo") || low.contains("google") ->
                Step(StepKind.SEARCH, part, needsScreen = false)
            low.contains("edit") || low.contains("trim") || low.contains("caption") && low.contains("burn") ->
                Step(StepKind.EDIT, part, needsScreen = false)
            low.contains("caption") ->
                Step(StepKind.CAPTION, part.substringAfter("caption", "").trim().ifBlank { part }, needsScreen = false)
            low.contains("schedule") || low.contains("remind") || low.contains("mone koriye") ->
                Step(StepKind.SCHEDULE, part, needsScreen = false)
            else -> Step(StepKind.OTHER, part, needsScreen = true)
        }
    }

    /** Serialises a chain to one line (for scheduled-chain storage). */
    fun serialize(chain: Chain): String =
        chain.steps.joinToString(" → ") { "${it.kind.name}:${it.arg.replace("→", "/").replace("\n", " ")}" }

    /** Parses [serialize] output back. Returns null when malformed. */
    fun deserialize(s: String): Chain? {
        if (s.isBlank()) return null
        val steps = ArrayList<Step>()
        for (part in s.split("→")) {
            val p = part.trim()
            if (p.isBlank()) continue
            val colon = p.indexOf(':')
            if (colon < 0) return null
            val kind = runCatching { StepKind.valueOf(p.substring(0, colon).trim()) }.getOrNull() ?: return null
            val arg = p.substring(colon + 1).trim()
            steps.add(classify(arg).copy(kind = kind))
        }
        if (steps.size < 2) return null
        return Chain(steps)
    }
}
