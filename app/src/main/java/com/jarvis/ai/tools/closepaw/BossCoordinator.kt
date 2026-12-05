package com.jarvis.ai.tools.closepaw

/**
 * BossCoordinator — the Boss/Main coordinator for multi-agent
 * multitasking (the "Commander" builder mode, user 2026-11-18).
 *
 * Honest shape of "parallel" on ONE phone: there is ONE screen and
 * ONE foreground app, so only ONE worker may drive the screen at a
 * time. Everything else runs in parallel for real: background workers
 * (downloads, API uploads, ffmpeg edits, file work, scheduling) are
 * I/O-bound and run concurrently on separate threads. The Boss:
 *  - fans a job out into subtasks,
 *  - gives the single SCREEN slot to at most one subtask,
 *  - runs up to [MAX_BACKGROUND_WORKERS] background subtasks at once,
 *  - aggregates progress and reports once, when all subtasks finish.
 *
 * The Boss itself is the Commander pattern already in the app
 * (core/Commander.kt: plans, routes, steps) — this module is the
 * runtime slot/progress bookkeeping for it, in pure Kotlin.
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object BossCoordinator {

    /** One worker drives the screen at a time. */
    const val MAX_SCREEN_WORKERS = 1

    /** Background workers run concurrently (I/O-bound: download/upload/edit). */
    const val MAX_BACKGROUND_WORKERS = 3

    enum class Slot { SCREEN, BACKGROUND }

    data class Subtask(
        val id: String,
        val title: String,
        val slot: Slot,
        val mode: AgentMode = if (slot == Slot.SCREEN) AgentMode.VISIBLE_TAP else AgentMode.BACKGROUND
    )

    enum class SubtaskStatus { QUEUED, RUNNING, DONE, FAILED }

    /**
     * Fans a job's subtasks out to slots. Screen subtasks are serialised
     * (first screen subtask runs, the rest wait); background subtasks
     * run up to [MAX_BACKGROUND_WORKERS] at once. Returns the run order:
     * list of waves; each wave runs concurrently.
     */
    fun planWaves(subtasks: List<Subtask>): List<List<Subtask>> {
        if (subtasks.isEmpty()) return emptyList()
        val waves = ArrayList<List<Subtask>>()
        val screen = subtasks.filter { it.slot == Slot.SCREEN }
        val bg = subtasks.filter { it.slot == Slot.BACKGROUND }
        var bgIndex = 0
        var screenIndex = 0
        // First wave: first screen subtask + first background batch.
        while (screenIndex < screen.size || bgIndex < bg.size) {
            val wave = ArrayList<Subtask>()
            if (screenIndex < screen.size) {
                wave.add(screen[screenIndex])
                screenIndex++
            }
            while (bgIndex < bg.size && wave.count { it.slot == Slot.BACKGROUND } < MAX_BACKGROUND_WORKERS) {
                wave.add(bg[bgIndex])
                bgIndex++
            }
            if (wave.isEmpty()) break
            waves.add(wave)
        }
        return waves
    }

    /** Progress aggregation across workers: "2/5 done, 1 failed, 2 running". */
    fun progressText(statuses: Map<String, SubtaskStatus>): String {
        val done = statuses.values.count { it == SubtaskStatus.DONE }
        val failed = statuses.values.count { it == SubtaskStatus.FAILED }
        val running = statuses.values.count { it == SubtaskStatus.RUNNING }
        val total = statuses.size
        return "$done/$total sesh" +
            (if (failed > 0) ", $failed fail" else "") +
            (if (running > 0) ", $running cholche" else "")
    }

    /** Splits a chain/workflow into screen vs background subtasks by step kind. */
    fun splitChain(steps: List<WorkflowChain.Step>): List<Subtask> {
        return steps.mapIndexed { i, step ->
            val slot = if (step.needsScreen) Slot.SCREEN else Slot.BACKGROUND
            Subtask(id = "s$i", title = step.describe(), slot = slot)
        }
    }
}
