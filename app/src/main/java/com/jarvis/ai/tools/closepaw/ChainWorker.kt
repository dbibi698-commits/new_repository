package com.jarvis.ai.tools.closepaw

import android.content.Context
import com.jarvis.ai.core.BackgroundWorker
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.tools.ToolExecutor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

/**
 * ChainWorker — executes a cross-app WorkflowChain in the background
 * (search → download → edit → caption → upload → gallery) and reports
 * when done. Nothing shows on the screen.
 *
 * A step that needs the screen (in-app flow, file picker) STOPS the
 * chain plainly at that step — the steps already done stay done, and
 * the report says exactly what is left. A DOWNLOAD→UPLOAD reuse of
 * someone else's video is REFUSED unless the chain carries
 * permissionChecked (Creative Commons / explicit permission) — the
 * file stays in agent storage, nothing is uploaded.
 *
 * Scheduled chains fire from AutoTaskExecutor (synchronous), so the
 * entry point here is blocking ([runChainNow]); the work itself runs
 * on Dispatchers.IO via BackgroundRunner.
 */
class ChainWorker(private val ctx: Context) {

    private val tools = ToolExecutor(ctx)
    private val runner = BackgroundRunner(ctx, tools)

    /** Blocking entry for the synchronous scheduler. Notifies on completion. */
    fun runChainNow(chain: WorkflowChain.Chain): String = runBlocking {
        val results = runner.runChain(chain)
        val done = results.count { it.success }
        val summary = buildString {
            append("Chain: $done/${results.size} step sesh.\n")
            results.forEach { append("- ").append(it.summary).append('\n') }
        }.trimEnd()
        BackgroundWorker.notifyDone(ctx, "JARVIS NOVA — chain sesh", summary)
        summary
    }

    /** Convenience: parse + run a raw chain command (used by tests / callers without a parsed chain). */
    fun runChainText(text: String): String {
        val chain = WorkflowChain.parse(text)
            ?: return "Ekta step-er kaj — chain na. 'agent_task' diye koro."
        return runChainNow(chain)
    }
}
