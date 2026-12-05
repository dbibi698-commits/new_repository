package com.jarvis.ai.tools

/**
 * v1.9.11 — chat-attachment policy (pure, JVM-testable).
 *
 * The main chat had NO way to attach a file at all (audit 2026-12-05):
 * no attach button in MainActivity and no ACTION_SEND intent filter, so
 * "ei paper-ta dekho" could never reach Gemini. This file is the pure
 * half — how an attached file is classified and folded into the prompt.
 * The Android half (picker + ContentResolver reads) lives in MainActivity.
 */
object AttachLogic {

    /** Max text taken from one attached text file into the prompt. */
    const val MAX_TEXT_CHARS = 60_000

    /** Max image bytes sent to Gemini in one message. */
    const val MAX_IMAGE_BYTES = 4 * 1024 * 1024

    enum class Kind { IMAGE, TEXT, OTHER }

    /** Classify by MIME type, falling back to the file name. */
    fun classify(mimeType: String?, name: String): Kind {
        val m = (mimeType ?: "").lowercase()
        if (m.startsWith("image/")) return Kind.IMAGE
        if (m.startsWith("text/") || m == "application/json" || m == "application/pdf" ||
            m == "application/msword" || m == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ) return Kind.TEXT
        val lower = name.lowercase()
        if (lower.endsWith(".jpg") || lower.endsWith(".jpeg") || lower.endsWith(".png") ||
            lower.endsWith(".webp") || lower.endsWith(".gif") || lower.endsWith(".bmp")
        ) return Kind.IMAGE
        if (lower.endsWith(".txt") || lower.endsWith(".md") || lower.endsWith(".csv") ||
            lower.endsWith(".json") || lower.endsWith(".py") || lower.endsWith(".kt") ||
            lower.endsWith(".java") || lower.endsWith(".js") || lower.endsWith(".html") ||
            lower.endsWith(".css") || lower.endsWith(".log")
        ) return Kind.TEXT
        return Kind.OTHER
    }

    /** True when this MIME type is readable as plain text. */
    fun isTextMime(mimeType: String?): Boolean {
        val m = (mimeType ?: "").lowercase()
        return m.startsWith("text/") || m == "application/json"
    }

    /** Cut long attached text to the prompt budget, saying so plainly. */
    fun truncateText(text: String, maxChars: Int = MAX_TEXT_CHARS): String {
        if (text.length <= maxChars) return text
        return text.take(maxChars) + "\n\n[...file-er prothom $maxChars character dekhano holo, baki-ta kata holo...]"
    }

    /** The note appended to the user's message for an attached text file. */
    fun textAttachmentNote(name: String, text: String): String =
        "\n\n[Attached file: $name]\n${truncateText(text)}"

    /** Plain-words message when the attached file cannot be used. */
    fun unsupportedMessage(name: String): String =
        "File-ta attach holo na — '$name' ei type-ta ami porte pari na (photo ba text file dao)."
}
