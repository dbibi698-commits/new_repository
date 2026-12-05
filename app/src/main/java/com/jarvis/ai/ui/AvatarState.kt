package com.jarvis.ai.ui

/**
 * AvatarState — pure face logic for the JARVIS NOVA home-screen AI
 * figure (v1.9.11). No Android imports: compiles on the plain JVM
 * harness.
 *
 * The figure is the face of the assistant: it speaks replies in the
 * agent's own Jarvis voice, with a speaking animation while talking,
 * mood expressions (happy/thinking/listening/working — moods are TONE
 * settings from the existing mood system, not real emotion), breathing
 * / idle animation, and tap-to-talk. It is drawn with lightweight 2D
 * vector/canvas animation (AvatarView) — no heavy 3D engine, no APK
 * bloat (no new assets, no new dependencies).
 *
 * HONESTY: the figure is clearly an AI character, never a real
 * person — the home screen carries the label [HONEST_LABEL] under the
 * figure, and the figure itself has robot cues (antenna, ear discs,
 * glass orb head) so nobody mistakes it for a human.
 */
object AvatarState {

    /** What the face is doing right now. */
    enum class AvatarExpression {
        /** At rest: breathing, slow blink, mood face. */
        IDLE,
        /** Mic open, user speaking: wide eyes, small "o" mouth. */
        LISTENING,
        /** Brain working: eyes glance side to side, flat mouth. */
        THINKING,
        /** Reply speaking out loud: mouth opens/closes with voice level. */
        SPEAKING,
        /** A tool/agent task is running: focused eyes, sparkles. */
        WORKING,
        /** Playful mood at rest: happy ^ ^ eyes, open smile. */
        HAPPY
    }

    /** Eye shapes the canvas view can draw. */
    enum class EyeShape { OVAL, HAPPY_ARC, WIDE, HALF_CLOSED, FOCUSED }

    /** Mouth shapes the canvas view can draw. */
    enum class MouthShape { SMILE, OPEN_SMILE, SMALL_O, FLAT, SMIRK, TALK }

    /** The mood's face: eye + mouth shape, blush, brow tilt, accent tint. */
    data class MoodFace(
        val eyeShape: EyeShape,
        val mouthShape: MouthShape,
        val blush: Boolean,
        /** -1 = lowered/flat, 0 = neutral, +1 = raised. */
        val browRaise: Float,
        /** Hex accent tint for this mood. */
        val tint: String
    )

    /** Mood (Prefs.jarvisMood) → face. Moods are tone settings only. */
    fun moodFace(mood: String): MoodFace = when (mood.lowercase().trim()) {
        "playful" -> MoodFace(EyeShape.HAPPY_ARC, MouthShape.OPEN_SMILE, blush = true, browRaise = 0.6f, tint = "#FF7A1A")
        "caring" -> MoodFace(EyeShape.OVAL, MouthShape.SMILE, blush = true, browRaise = 0.2f, tint = "#F472B6")
        "serious" -> MoodFace(EyeShape.FOCUSED, MouthShape.FLAT, blush = false, browRaise = -0.4f, tint = "#A78BFA")
        "boss" -> MoodFace(EyeShape.HALF_CLOSED, MouthShape.SMIRK, blush = false, browRaise = 0.8f, tint = "#FACC15")
        else -> MoodFace(EyeShape.OVAL, MouthShape.SMILE, blush = false, browRaise = 0.1f, tint = "#22D3EE") // friendly
    }

    /**
     * Session state + working flag → expression. The live session
     * state wins (speaking/listening/thinking are what the user sees
     * moment to moment); a running tool task shows WORKING; at rest
     * the mood face shows (playful → HAPPY, everything else → IDLE).
     */
    fun expressionFor(mood: String, sessionState: String, working: Boolean): AvatarExpression {
        if (working) return AvatarExpression.WORKING
        return when (sessionState.uppercase().trim()) {
            "SPEAKING" -> AvatarExpression.SPEAKING
            "LISTENING" -> AvatarExpression.LISTENING
            "THINKING", "CONNECTING" -> AvatarExpression.THINKING
            else -> if (mood.lowercase().trim() == "playful") AvatarExpression.HAPPY else AvatarExpression.IDLE
        }
    }

    /** Honest label shown under the figure on the home screen. */
    const val HONEST_LABEL = "AI character — asol manush na"

    /** Tap hint shown under the figure. */
    const val TAP_HINT = "Tap kore kotha bolo"
}
