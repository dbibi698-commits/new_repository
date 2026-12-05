package com.jarvis.ai.tools.closepaw

/**
 * AgentMode — the two execution modes (user-chosen per task).
 *
 *  - VISIBLE_TAP: the agent taps on the screen at exact places and the
 *    user watches it work (ClosePaw engine: tree + vision, verify after
 *    every tap). This is the default.
 *  - BACKGROUND: NOTHING shows on the screen at all. The work happens
 *    invisibly — downloads, API uploads, video editing, file work,
 *    scheduling. The engine never reads the screen and never taps in
 *    this mode; a step that needs the screen stops with a plain message
 *    telling the user to say "screen-e tap kore koro".
 *
 * The user picks per task ("screen-e tap kore koro" vs "background-e
 * koro"); Gemini passes the choice as the `mode` arg of `agent_task`.
 * No Android imports: compiles on the plain JVM harness.
 */
enum class AgentMode {
    VISIBLE_TAP,
    BACKGROUND;

    companion object {
        /**
         * Parses the mode from the tool arg first, then from the user's
         own words in the task text. Defaults to VISIBLE_TAP.
         * Bangla + English phrases, matching how the user actually says it.
         */
        fun parseMode(toolArg: String?, taskText: String): AgentMode {
            val arg = (toolArg ?: "").trim().lowercase()
            if (arg == "background" || arg == "bg" || arg == "invisible" || arg == "hidden") return BACKGROUND
            if (arg == "visible" || arg == "tap" || arg == "screen" || arg == "foreground") return VISIBLE_TAP
            val low = taskText.lowercase()
            if (low.contains("background") || low.contains("background-e") || low.contains("background e") ||
                low.contains("pichone") || low.contains("lukiye") || low.contains("na dekhiye") ||
                low.contains("screen na") || low.contains("screen-e na")
            ) return BACKGROUND
            // "screen-e tap kore koro" / "screen-e dekhiye koro" → visible (also the default).
            return VISIBLE_TAP
        }

        /** Short label for the final report / progress lines. */
        fun label(mode: AgentMode): String = when (mode) {
            VISIBLE_TAP -> "screen-e tap kore"
            BACKGROUND -> "background-e (screen-e kichu na dekhiye)"
        }
    }
}
