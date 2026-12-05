package com.jarvis.ai.ui

import android.content.Context
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.os.SystemClock
import android.view.View
import com.jarvis.ai.core.LiveSession
import com.jarvis.ai.core.Prefs
import kotlin.math.cos
import kotlin.math.min
import kotlin.math.sin

/**
 * AvatarView — the JARVIS NOVA home-screen AI figure (v1.9.11).
 *
 * A lightweight 2D vector/canvas character drawn inside a liquid-glass
 * orb head: antenna + ear discs + anime face, so it is clearly an AI
 * character, never a real person (the home screen also labels it
 * "AI character — asol manush na"). No bitmaps, no 3D engine, no new
 * dependencies — one View, same cost class as the OrbView it replaces
 * on the home screen (the AssistantService overlay keeps the plain
 * OrbView).
 *
 * Animation (all frame-driven, no extra timers):
 *  - breathing/idle: gentle scale pulse + slow blink (~every 3.4 s);
 *  - LISTENING: wide eyes, small "o" mouth, ripple ring;
 *  - THINKING: pupils glance side to side, flat mouth, slow bob;
 *  - SPEAKING: mouth opens/closes with [level] (the live voice level
 *    the app already feeds the orb — Jarvis voice, same as before);
 *  - WORKING: focused eyes + 4 rotating sparkles while a tool task runs;
 *  - mood face (Prefs.jarvisMood → AvatarState.moodFace): playful
 *    happy eyes + grin, caring blush, serious flat brows, boss smirk.
 * Tap / swipe handling stays in MainActivity (tap = toggle live talk,
 * swipe up = talk, swipe down = stop) — this view only draws.
 */
class AvatarView(ctx: Context) : View(ctx) {

    /** Live session state — same property OrbView had (drop-in wiring). */
    var state: LiveSession.State = LiveSession.State.STOPPED

    /** Voice level 0..1, smoothed — drives the speaking mouth. */
    var level = 0f
        set(v) { field = field * 0.6f + v * 0.4f }

    /** True while a tool/agent task is running (MainActivity onStep sets it). */
    var working: Boolean = false

    private val cyan get() = Color.parseColor(Prefs.themeAccent)
    private val orange = Color.parseColor("#FF7A1A")
    private val violet = Color.parseColor("#A78BFA")
    private val pink = Color.parseColor("#F472B6")
    private val gold = Color.parseColor("#FACC15")

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }
    private val glow = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; maskFilter = BlurMaskFilter(16f, BlurMaskFilter.Blur.NORMAL) }
    private val dark = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#0B1220") }
    private var t = 0f
    private val rect = RectF()

    init { setLayerType(LAYER_TYPE_SOFTWARE, null) }

    override fun onDraw(c: Canvas) {
        super.onDraw(c)
        t += when (state) {
            LiveSession.State.THINKING -> 2.6f
            LiveSession.State.SPEAKING -> 1.8f
            LiveSession.State.LISTENING -> 1.4f
            LiveSession.State.STOPPED -> 0.4f
            else -> 1.0f
        }
        val mood = AvatarState.moodFace(Prefs.jarvisMood)
        val expr = AvatarState.expressionFor(Prefs.jarvisMood, state.name, working)
        val main = when (state) {
            LiveSession.State.SPEAKING -> orange
            LiveSession.State.THINKING -> violet
            LiveSession.State.LISTENING -> cyan
            else -> Color.parseColor(mood.tint)
        }
        val dim = state == LiveSession.State.STOPPED && !working
        val a = if (dim) 140 else 255

        val cx = width / 2f
        val cy = height / 2f
        val r = min(width, height) / 2f * 0.92f
        val headR = r * 0.62f

        // Breathing: gentle scale around the centre (idle + always-on life).
        val breath = 1f + 0.018f * sin(t * 0.06f).toFloat()
        val bob = if (expr == AvatarState.AvatarExpression.THINKING) sin(t * 0.05f).toFloat() * r * 0.02f else 0f
        c.save()
        c.scale(breath, breath, cx, cy)
        c.translate(0f, bob)

        // Outer glow + glass orb.
        fill.shader = RadialGradient(cx, cy, r, intArrayOf(Color.WHITE, main, Color.TRANSPARENT), floatArrayOf(0f, 0.3f, 1f), Shader.TileMode.CLAMP)
        fill.alpha = (a * 0.55f).toInt(); c.drawCircle(cx, cy, r, fill); fill.shader = null
        stroke.color = Color.parseColor("#FFFFFF"); stroke.alpha = (a * 0.35f).toInt(); stroke.strokeWidth = r * 0.02f
        c.drawCircle(cx, cy, r * 0.94f, stroke)
        // Rotating arcs (liquid-glass ring, like the old orb).
        arc(c, cx, cy, r * 0.82f, t * 1.1f, 120f, main, r * 0.035f, a)
        arc(c, cx, cy, r * 0.82f, -t * 0.7f + 180f, 70f, orange, r * 0.025f, a)

        // Head: glass dome.
        fill.shader = RadialGradient(cx, cy - headR * 0.25f, headR * 1.4f, intArrayOf(Color.parseColor("#EAF6FF"), main, Color.TRANSPARENT), floatArrayOf(0f, 0.55f, 1f), Shader.TileMode.CLAMP)
        fill.alpha = a; c.drawCircle(cx, cy, headR, fill); fill.shader = null
        stroke.color = Color.WHITE; stroke.alpha = (a * 0.5f).toInt(); stroke.strokeWidth = r * 0.015f
        c.drawCircle(cx, cy, headR, stroke)

        // Antenna (robot cue) + glowing tip.
        val antTop = cy - headR - r * 0.16f
        stroke.color = main; stroke.alpha = a; stroke.strokeWidth = r * 0.025f
        c.drawLine(cx, cy - headR * 0.92f, cx, antTop + r * 0.05f, stroke)
        fill.color = if (expr == AvatarState.AvatarExpression.SPEAKING) orange else main
        fill.alpha = a
        c.drawCircle(cx, antTop, r * 0.045f * (1f + level * 0.6f), fill)

        // Ear discs (robot cue).
        fill.color = main; fill.alpha = (a * 0.8f).toInt()
        c.drawCircle(cx - headR * 1.02f, cy, r * 0.05f, fill)
        c.drawCircle(cx + headR * 1.02f, cy, r * 0.05f, fill)

        // Face geometry.
        val eyeY = cy - headR * 0.12f
        val eyeDX = headR * 0.36f
        val eyeR = headR * 0.13f
        val mouthY = cy + headR * 0.34f
        val now = SystemClock.uptimeMillis()
        val blinking = (now % 3400L) < 140L && expr != AvatarState.AvatarExpression.HAPPY
        val lookX = if (expr == AvatarState.AvatarExpression.THINKING) sin(t * 0.12f).toFloat() * eyeR * 0.45f else 0f

        // Brows (mood tilt).
        val browLift = mood.browRaise * eyeR * 0.5f
        stroke.color = dark.color; stroke.alpha = a; stroke.strokeWidth = r * 0.022f
        c.drawLine(cx - eyeDX - eyeR, eyeY - eyeR * 1.7f - browLift, cx - eyeDX + eyeR, eyeY - eyeR * 1.7f + browLift * 0.4f, stroke)
        c.drawLine(cx + eyeDX - eyeR, eyeY - eyeR * 1.7f + browLift * 0.4f, cx + eyeDX + eyeR, eyeY - eyeR * 1.7f - browLift, stroke)

        // Eyes.
        drawEye(c, cx - eyeDX, eyeY, eyeR, lookX, expr, mood, a, blinking)
        drawEye(c, cx + eyeDX, eyeY, eyeR, lookX, expr, mood, a, blinking)

        // Blush (caring / playful moods).
        if (mood.blush) {
            fill.color = pink; fill.alpha = (a * 0.35f).toInt()
            c.drawCircle(cx - eyeDX - eyeR * 0.4f, eyeY + eyeR * 1.6f, eyeR * 0.55f, fill)
            c.drawCircle(cx + eyeDX + eyeR * 0.4f, eyeY + eyeR * 1.6f, eyeR * 0.55f, fill)
        }

        // Mouth.
        drawMouth(c, cx, mouthY, headR, expr, mood, a)

        // Listening ripple ring.
        if (expr == AvatarState.AvatarExpression.LISTENING) {
            val ripple = (t * 0.02f) % 1f
            stroke.color = cyan; stroke.alpha = ((1f - ripple) * a * 0.6f).toInt(); stroke.strokeWidth = r * 0.015f
            c.drawCircle(cx, cy, headR * (1.05f + ripple * 0.35f), stroke)
        }

        // Working sparkles.
        if (expr == AvatarState.AvatarExpression.WORKING) {
            for (i in 0 until 4) {
                val ang = Math.toRadians((i * 90.0 + t * 2.0))
                val sx = cx + (headR * 1.25f * cos(ang)).toFloat()
                val sy = cy + (headR * 1.25f * sin(ang)).toFloat()
                val s = r * 0.03f * (1f + 0.4f * sin(t * 0.2f + i).toFloat())
                stroke.color = gold; stroke.alpha = a; stroke.strokeWidth = r * 0.015f
                c.drawLine(sx - s, sy, sx + s, sy, stroke)
                c.drawLine(sx, sy - s, sx, sy + s, stroke)
            }
        }

        c.restore()
        postInvalidateOnAnimation()
    }

    private fun drawEye(c: Canvas, x: Float, y: Float, r: Float, lookX: Float, expr: AvatarState.AvatarExpression, mood: AvatarState.MoodFace, a: Int, blinking: Boolean) {
        if (blinking) {
            stroke.color = dark.color; stroke.alpha = a; stroke.strokeWidth = r * 0.22f
            c.drawLine(x - r, y, x + r, y, stroke)
            return
        }
        when (expr) {
            AvatarState.AvatarExpression.HAPPY -> {
                // Happy ^ ^ arcs.
                stroke.color = dark.color; stroke.alpha = a; stroke.strokeWidth = r * 0.28f
                rect.set(x - r, y - r * 0.4f, x + r, y + r * 0.9f)
                c.drawArc(rect, 200f, 140f, false, stroke)
            }
            AvatarState.AvatarExpression.LISTENING -> {
                fill.color = dark.color; fill.alpha = a
                c.drawCircle(x + lookX, y, r * 1.05f, fill)
                fill.color = Color.WHITE; fill.alpha = a
                c.drawCircle(x + lookX + r * 0.35f, y - r * 0.35f, r * 0.3f, fill)
            }
            else -> {
                // Oval eye + pupil (mood shape: focused = narrower, half-closed = lid line).
                val hScale = when (mood.eyeShape) {
                    AvatarState.EyeShape.FOCUSED -> 0.62f
                    AvatarState.EyeShape.HALF_CLOSED -> 0.5f
                    else -> 0.95f
                }
                fill.color = Color.WHITE; fill.alpha = a
                rect.set(x - r, y - r * hScale, x + r, y + r * hScale)
                c.drawOval(rect, fill)
                fill.color = dark.color; fill.alpha = a
                c.drawCircle(x + lookX, y, r * 0.52f, fill)
                fill.color = Color.WHITE; fill.alpha = a
                c.drawCircle(x + lookX + r * 0.18f, y - r * 0.18f, r * 0.16f, fill)
            }
        }
    }

    private fun drawMouth(c: Canvas, cx: Float, y: Float, headR: Float, expr: AvatarState.AvatarExpression, mood: AvatarState.MoodFace, a: Int) {
        val w = headR * 0.34f
        stroke.color = dark.color; stroke.alpha = a; stroke.strokeWidth = headR * 0.045f
        when (expr) {
            AvatarState.AvatarExpression.SPEAKING -> {
                // Mouth opens/closes with the voice level (Jarvis voice).
                val open = headR * 0.03f + level * headR * 0.22f + 0.02f * headR * sin(t * 0.9f).toFloat()
                fill.color = dark.color; fill.alpha = a
                rect.set(cx - w * 0.7f, y - open, cx + w * 0.7f, y + open)
                c.drawOval(rect, fill)
            }
            AvatarState.AvatarExpression.HAPPY -> {
                fill.color = dark.color; fill.alpha = a
                rect.set(cx - w, y - headR * 0.06f, cx + w, y + headR * 0.34f)
                c.drawArc(rect, 0f, 180f, true, fill)
            }
            AvatarState.AvatarExpression.LISTENING -> {
                fill.color = dark.color; fill.alpha = a
                c.drawCircle(cx, y, headR * 0.07f, fill)
            }
            AvatarState.AvatarExpression.THINKING, AvatarState.AvatarExpression.WORKING -> {
                c.drawLine(cx - w * 0.6f, y, cx + w * 0.6f, y, stroke)
            }
            AvatarState.AvatarExpression.IDLE -> {
                when (mood.mouthShape) {
                    AvatarState.MouthShape.SMIRK -> {
                        rect.set(cx - w, y - headR * 0.1f, cx + w, y + headR * 0.22f)
                        c.drawArc(rect, 200f, 140f, false, stroke)
                    }
                    AvatarState.MouthShape.FLAT -> c.drawLine(cx - w * 0.6f, y, cx + w * 0.6f, y, stroke)
                    else -> {
                        rect.set(cx - w, y - headR * 0.12f, cx + w, y + headR * 0.26f)
                        c.drawArc(rect, 15f, 150f, false, stroke)
                    }
                }
            }
        }
    }

    private fun arc(c: Canvas, cx: Float, cy: Float, rr: Float, start: Float, sweep: Float, color: Int, w: Float, a: Int) {
        rect.set(cx - rr, cy - rr, cx + rr, cy + rr)
        glow.color = color; glow.alpha = (a * 0.6f).toInt(); glow.strokeWidth = w * 1.8f
        c.drawArc(rect, start, sweep, false, glow)
        stroke.color = color; stroke.alpha = a; stroke.strokeWidth = w
        c.drawArc(rect, start, sweep, false, stroke)
    }
}
