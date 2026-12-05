package com.jarvis.ai.tools.closepaw

import android.content.Context
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.tools.ToolExecutor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

/**
 * BackgroundRunner — BACKGROUND mode: work that happens with NOTHING
 * on the screen. No Accessibility reads, no taps, no screenshots.
 *
 * What runs here: downloads (HTTP → agent storage), API uploads
 * (YouTube via token; Instagram gated — no token in this app),
 * video editing (ffmpeg binary when shipped, else a plain message),
 * file work + scheduling (existing screen-free tools), send-to-Gallery.
 *
 * What does NOT run here: anything that needs the screen. If a step
 * needs a tap / a login page / a CAPTCHA, the job STOPS with a plain
 * message: "ei step-er jonno screen lagbe — 'screen-e tap kore koro' bolo".
 *
 * Jobs run one at a time, in queue order. The queue is in-memory:
 * a force-stop drops queued (not yet started) jobs — say so plainly
 * in the result; started work already saved to agent storage survives.
 */
class BackgroundRunner(
    private val ctx: Context,
    private val tools: ToolExecutor
) {
    private val storage = AgentStorage(ctx)
    private val uploader = BackgroundUploader()
    private val ffmpeg = FfmpegRunner(ctx)
    private val queue = ArrayDeque<String>()

    data class BackgroundResult(
        val success: Boolean,
        val summary: String,
        val savedFile: File? = null,
        val needsScreen: Boolean = false
    )

    /** Queue a background job (runs in order, one at a time). */
    fun enqueue(task: String) {
        if (task.isNotBlank()) queue.addLast(task.trim())
    }

    fun pendingCount(): Int = queue.size

    /** Runs every queued job in order. */
    suspend fun runQueued(onProgress: (String) -> Unit = {}): List<BackgroundResult> {
        val out = ArrayList<BackgroundResult>()
        while (queue.isNotEmpty()) {
            out.add(runBackground(queue.removeFirst(), onProgress))
        }
        return out
    }

    /** Screen-free tools the background runner may call (no GUI, no taps). */
    private val SCREEN_FREE_TOOLS = setOf(
        "save_file", "read_file", "list_files", "edit_file",
        "schedule_task", "drive_download", "sync_download"
    )

    /**
     * Runs ONE background job. Never touches the screen or Accessibility.
     * Job language (Bangla/English, same as chat):
     *  - "download <url>" → saves to agent storage
     *  - "upload <file> youtube|instagram [title]" → API upload
     *  - "edit <file> trim/captions/music/speed ..." → ffmpeg edit
     *  - "gallery-te pathao <file>" → copy stored file to Gallery
     *  - anything else → screen-free tools only; screen needed → stop plainly
     */
    suspend fun runBackground(task: String, onProgress: (String) -> Unit = {}): BackgroundResult =
        withContext(Dispatchers.IO) {
            val text = task.trim()
            if (text.isEmpty()) return@withContext BackgroundResult(false, "Khali kaj dilam na — ki korte hobe bolo.")
            onProgress("Background-e korchi — screen-e kichu dekhabe na.")
            val low = text.lowercase()

            // 1. Download → agent storage.
            val url = Regex("https?://\\S+").find(text)?.value
            if (low.contains("download") && url != null) {
                val name = url.substringAfterLast('/').substringBefore('?').ifBlank { "download" }
                val f = storage.downloadUrl(url, name)
                return@withContext if (f != null) {
                    BackgroundResult(true, "Download hoye gelo — agent storage-e rakhlam: ${f.name} (${f.length() / 1024} KB). Gallery-te chaile bolo.", savedFile = f)
                } else {
                    BackgroundResult(false, "Download holo na — link-ta check koro, ba net thik ache kina dekho.")
                }
            }

            // 2. Send a stored file to the Gallery.
            if (low.contains("gallery") && (low.contains("pathao") || low.contains("send") || low.contains("copy"))) {
                val f = findStoredFile(text)
                    ?: return@withContext BackgroundResult(false, "File-ta agent storage-e pelam na — naam-ta thik kore bolo.")
                val kind = if (f.name.endsWith(".mp4", true) || f.name.endsWith(".mov", true)) "video"
                    else if (f.name.endsWith(".jpg", true) || f.name.endsWith(".png", true) || f.name.endsWith(".webp", true)) "image" else "file"
                val uri = storage.copyToGallery(f, kind)
                return@withContext if (uri != null) {
                    BackgroundResult(true, "Gallery-te pathiye dilam: ${f.name}.", savedFile = f)
                } else {
                    BackgroundResult(false, "Gallery-te copy korte parlam na — storage permission check koro.")
                }
            }

            // 3. Upload a stored video (YouTube real, Instagram gated).
            if (low.contains("upload") || low.contains("post")) {
                val f = findStoredFile(text)
                if (f != null) {
                    val title = text.substringAfter("upload", "").trim().ifBlank { f.nameWithoutExtension }
                    return@withContext if (low.contains("instagram")) {
                        val r = uploader.uploadInstagram(f, title)
                        BackgroundResult(r.success, r.message, needsScreen = false)
                    } else {
                        val r = uploader.uploadYoutube(f, title, "", emptyList())
                        BackgroundResult(r.success, r.message, needsScreen = r.notConnected)
                    }
                }
                // No file named → this upload needs the screen (pick a video in-app).
                return@withContext BackgroundResult(
                    false,
                    "Upload-er jonno file-ta pelam na. Agent storage-e file-er naam bolo, ba screen-e tap kore koro.",
                    needsScreen = true
                )
            }

            // 4. Edit a stored video (ffmpeg when shipped).
            if (low.contains("edit") || low.contains("trim") || low.contains("caption")) {
                val f = findStoredFile(text)
                    ?: return@withContext BackgroundResult(false, "Edit korar file-ta agent storage-e pelam na.", needsScreen = true)
                val bin = ffmpeg.locate()
                    ?: return@withContext BackgroundResult(
                        false,
                        "Background edit korte ffmpeg binary lagbe — ei build-e ffmpeg nei. Visible mode-e editor app diye koro, ba PC relay use koro."
                    )
                val outName = "edited_" + System.currentTimeMillis() + ".mp4"
                val outFile = File(storage.dir, outName)
                val job = BackgroundEditor.EditJob(input = f.absolutePath, output = outFile.absolutePath)
                val argv = BackgroundEditor.buildArgv(bin.absolutePath, job)
                    ?: return@withContext BackgroundResult(false, "Edit command-ta banate parlam na.")
                val res = ffmpeg.run(argv)
                return@withContext if (res != null && res.exitCode == 0 && outFile.exists()) {
                    BackgroundResult(true, "Edit hoye gelo — agent storage-e rakhlam: $outName. Gallery-te chaile bolo.", savedFile = outFile)
                } else {
                    BackgroundResult(false, "Edit holo na (ffmpeg exit ${res?.exitCode ?: "?"}).")
                }
            }

            // 5. Screen-free tools only (file work, scheduling, Drive).
            val toolName = when {
                low.startsWith("save") || low.contains("save_file") -> "save_file"
                low.startsWith("read") || low.contains("read_file") -> "read_file"
                low.contains("list") && low.contains("file") -> "list_files"
                low.contains("remind") || low.contains("schedule") -> "schedule_task"
                else -> null
            }
            if (toolName != null && toolName in SCREEN_FREE_TOOLS) {
                val args = JSONObject().put("text", text).put("time", text)
                val r = tools.run(toolName, args)
                val ok = r.data.optBoolean("ok", false)
                return@withContext BackgroundResult(ok, r.data.optString("result", r.data.optString("error", "")))
            }

            // 6. Anything else needs the screen.
            BackgroundResult(
                false,
                "Ei kaj-ta background-e hobe na — screen lagbe. \"Screen-e tap kore koro\" bolo, ami screen-e kore debo.",
                needsScreen = true
            )
        }

    /**
     * Runs a whole cross-app chain in the background, step by step.
     * Stops plainly at the first step that fails or needs the screen —
     * the steps already done stay done. A DOWNLOAD→UPLOAD reuse of
     * someone else's video is refused unless the chain step carries
     * permissionChecked (CC / explicit permission).
     */
    suspend fun runChain(chain: WorkflowChain.Chain, onProgress: (String) -> Unit = {}): List<BackgroundResult> =
        withContext(Dispatchers.IO) {
            val out = ArrayList<BackgroundResult>()
            var currentFile: File? = null
            var caption = ""
            val reusedExternal = chain.steps.any {
                it.kind == WorkflowChain.StepKind.DOWNLOAD &&
                    (it.arg.contains("youtube.com", true) || it.arg.contains("youtu.be", true) ||
                        it.arg.contains("instagram.com", true))
            }
            for (step in chain.steps) {
                val r = runChainStep(step, currentFile, caption, reusedExternal)
                out.add(r)
                if (r.savedFile != null) currentFile = r.savedFile
                if (step.kind == WorkflowChain.StepKind.CAPTION && r.success) {
                    caption = r.summary.substringAfter("Caption: ", "").ifBlank { caption }
                }
                onProgress("${out.count { it.success }}/${chain.steps.size} step sesh")
                if (!r.success) break
            }
            out
        }

    /** Runs several screen-free jobs concurrently (I/O-bound only — never GUI work). */
    suspend fun runParallel(tasks: List<String>, onProgress: (String) -> Unit = {}): List<BackgroundResult> =
        withContext(Dispatchers.IO) {
            val deferred = tasks.map { t -> async { runBackground(t, onProgress) } }
            deferred.awaitAll()
        }

    private suspend fun runChainStep(
        step: WorkflowChain.Step,
        currentFile: File?,
        caption: String,
        reusedExternal: Boolean
    ): BackgroundResult {
        if (step.needsScreen) {
            return BackgroundResult(
                false,
                "Ei step-ta background-e hobe na — screen lagbe: ${step.describe()}. 'Screen-e tap kore koro' bolo.",
                needsScreen = true
            )
        }
        return when (step.kind) {
            WorkflowChain.StepKind.SEARCH -> {
                val r = tools.run("google_search", JSONObject().put("query", step.arg))
                if (r.data.optBoolean("ok", false)) BackgroundResult(true, "Search holo: ${step.arg}.")
                else BackgroundResult(false, "Search holo na — net/Gemini check koro.")
            }
            WorkflowChain.StepKind.DOWNLOAD -> {
                val url = Regex("https?://\\S+").find(step.arg)?.value
                    ?: return BackgroundResult(false, "Download-er link pelam na: ${step.arg}.")
                val name = url.substringAfterLast('/').substringBefore('?').ifBlank { "download" }
                val f = storage.downloadUrl(url, name)
                if (f != null) BackgroundResult(true, "Download hoye gelo: ${f.name}.", savedFile = f)
                else BackgroundResult(false, "Download holo na — link-ta check koro.")
            }
            WorkflowChain.StepKind.EDIT -> {
                val input = currentFile ?: findStoredFile(step.arg)
                    ?: return BackgroundResult(false, "Edit korar file pelam na — age download koro.")
                val ffmpegPath = ffmpeg.locate()
                    ?: return BackgroundResult(false, "ffmpeg binary nei — edit background-e hobe na. Visible mode-e CapCut/VN diye koro, ba PC relay koro.")
                val outName = input.nameWithoutExtension + "-edited.mp4"
                val job = BackgroundEditor.EditJob(
                    input = input.absolutePath,
                    output = File(storage.dir, outName).absolutePath,
                    captions = if (step.arg.contains("caption", true)) listOf(
                        BackgroundEditor.Caption(step.arg.substringAfter("caption", "").trim().ifBlank { "JARVIS NOVA" }, 1, 4)
                    ) else emptyList()
                )
                val argv = BackgroundEditor.buildArgv(ffmpegPath.absolutePath, job)
                    ?: return BackgroundResult(false, "Edit-er argument banate parlam na.")
                val res = ffmpeg.run(argv)
                if (res != null && res.exitCode == 0) {
                    val outFile = File(job.output)
                    BackgroundResult(true, "Edit hoye gelo: ${outFile.name}.", savedFile = outFile)
                } else {
                    val err = res?.outputTail?.takeLast(300)?.ifBlank { "ffmpeg error" } ?: "ffmpeg error"
                    BackgroundResult(false, "Edit holo na — $err.")
                }
            }
            WorkflowChain.StepKind.CAPTION -> {
                val text = GeminiChat.quick(
                    "Write ONE short catchy caption (max 2 lines) for this video, in the user's language: ${step.arg}",
                    "You are JARVIS. Answer with the caption only."
                ) ?: return BackgroundResult(false, "Caption likhte parlam na — Gemini uttor dilo na.")
                storage.saveBytes("caption.txt", text.toByteArray())
                BackgroundResult(true, "Caption: $text")
            }
            WorkflowChain.StepKind.UPLOAD -> {
                if (reusedExternal && !step.permissionChecked) {
                    return BackgroundResult(
                        false,
                        "Upload korlam na — ei video-ta onner (YouTube/Instagram theke download). Permission na thakle re-upload korbo na; Creative Commons / explicit permission thakle bolo, tarpor upload korbo."
                    )
                }
                val file = currentFile ?: findStoredFile(step.arg)
                    ?: return BackgroundResult(false, "Upload korar file pelam na — age download/edit koro.")
                val site = if (step.arg.contains("instagram", true)) "instagram" else "youtube"
                val title = caption.ifBlank { file.nameWithoutExtension }
                val res = if (site == "instagram") uploader.uploadInstagram(file, title)
                else uploader.uploadYoutube(file, title, caption, emptyList())
                if (res.success) BackgroundResult(true, "Upload hoye gelo: ${res.watchUrl ?: res.message}", savedFile = file)
                else BackgroundResult(false, res.message, needsScreen = res.notConnected)
            }
            WorkflowChain.StepKind.GALLERY -> {
                val file = currentFile ?: findStoredFile(step.arg)
                    ?: return BackgroundResult(false, "Gallery-te pathanor file pelam na.")
                val kind = if (file.name.endsWith(".mp4", true) || file.name.endsWith(".mov", true)) "video"
                    else if (file.name.endsWith(".jpg", true) || file.name.endsWith(".png", true)) "image" else "file"
                val uri = storage.copyToGallery(file, kind)
                if (uri != null) BackgroundResult(true, "Gallery-te pathiye dilam: ${file.name}.", savedFile = file)
                else BackgroundResult(false, "Gallery-te copy korte parlam na.")
            }
            WorkflowChain.StepKind.SCHEDULE -> {
                val r = tools.run("schedule_task", JSONObject().put("text", step.arg).put("time", step.arg))
                if (r.data.optBoolean("ok", false)) BackgroundResult(true, "Schedule kore dilam: ${step.arg}.")
                else BackgroundResult(false, "Schedule korte parlam na — time-ta thik kore bolo.")
            }
            WorkflowChain.StepKind.OTHER -> {
                val r = runBackground(step.arg)
                if (r.success) r else BackgroundResult(false, r.summary, needsScreen = r.needsScreen)
            }
        }
    }

    /** Finds a stored file by (partial) name from the task text. */
    private fun findStoredFile(text: String): File? {
        val files = storage.list()
        if (files.isEmpty()) return null
        val low = text.lowercase()
        // Prefer an explicit filename mentioned in the text.
        for (f in files) {
            if (low.contains(f.name.lowercase())) return f
        }
        // Single video file in storage → assume it.
        val videos = files.filter { it.name.endsWith(".mp4", true) || it.name.endsWith(".mov", true) }
        if (videos.size == 1 && (low.contains("video") || low.contains("upload") || low.contains("edit"))) return videos[0]
        return null
    }
}
