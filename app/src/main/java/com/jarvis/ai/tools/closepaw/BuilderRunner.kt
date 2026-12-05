package com.jarvis.ai.tools.closepaw

import android.content.Context
import com.jarvis.ai.core.BackgroundWorker
import com.jarvis.ai.core.GeminiChat
import com.jarvis.ai.tools.BuildErrorClassifier
import com.jarvis.ai.tools.ToolExecutor
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.File

/**
 * BuilderRunner — the autonomous project builder ("Commander" builder
 * mode, 2026-11-18). The user describes a project → the agents plan
 * it, write the code, build it, test it (fix up to MAX_FIXES times)
 * and deliver the finished file/APK/EXE — all in BACKGROUND mode
 * (nothing shows on the screen), and NOTHING about it appears in
 * Settings (no rows, no status there).
 *
 * Project files live in the agent's own storage
 * (agent_storage/projects/<slug>/); the finished deliverable is
 * copied to Downloads/Gallery when it is a file, with a short spoken
 * + text report (the tool result IS the report). Builds reuse the
 * EXISTING build tools only (make_web_app, python_run, build_exe,
 * build_ios, gradle_build, software_build via the paired PC) — no new
 * build infra invented. An APK build needs the paired PC or a GitHub
 * repo + token; when neither is available the runner says so plainly
 * instead of faking a build.
 *
 * HONEST LIMIT: the runner writes code and drives the existing build
 * tools — it does not compile Android/iOS on the phone itself (no
 * on-device Gradle/Xcode), and it never hot-swaps its own running code.
 */
class BuilderRunner(
    private val ctx: Context,
    private val tools: ToolExecutor
) {
    private val storage = AgentStorage(ctx)

    data class BuildResult(
        val success: Boolean,
        val summary: String,
        val deliverable: File? = null
    )

    suspend fun buildProject(
        brief: String,
        kindArg: String = "",
        onProgress: (String) -> Unit = {}
    ): BuildResult = withContext(Dispatchers.IO) {
        val text = brief.trim()
        if (text.isEmpty()) return@withContext BuildResult(false, "Ki banabo bolo — brief-ta khali.")
        if (com.jarvis.ai.core.Prefs.apiKey.isBlank()) {
            return@withContext BuildResult(false, ClosePawLimits.NO_API_KEY)
        }
        val kind = when (kindArg.trim().lowercase()) {
            "android_apk", "apk", "android" -> ProjectBuilder.ProjectKind.ANDROID_APK
            "windows_exe", "exe", "windows" -> ProjectBuilder.ProjectKind.WINDOWS_EXE
            "website", "web", "webapp" -> ProjectBuilder.ProjectKind.WEBSITE
            "python_script", "python", "py" -> ProjectBuilder.ProjectKind.PYTHON_SCRIPT
            "ios_app", "ios" -> ProjectBuilder.ProjectKind.IOS_APP
            else -> ProjectBuilder.kindFor(text)
        }
        val appName = ProjectBuilder.slugify(text.split(Regex("\\s+")).take(3).joinToString(" "))
            .ifBlank { "my-project" }
        val dir = "projects/${ProjectBuilder.slugify(appName)}"
        onProgress(ProjectBuilder.phaseReport(ProjectBuilder.Phase.PLAN, appName))

        // PLAN: short plan from Gemini, saved in the project dir.
        val plan = GeminiChat.quick(
            "Plan this small project in 5-8 short bullet lines (files, main feature, how to test): $text",
            "You are JARVIS, a project planner. Short bullets only."
        ) ?: "Plan: $text"
        storage.saveBytes("$dir/PLAN.md", plan.toByteArray())

        // SCAFFOLD + WRITE: one Gemini call per scaffold file.
        val files = ProjectBuilder.scaffoldFiles(kind, appName)
        val written = LinkedHashMap<String, String>()
        for (f in files) {
            onProgress(ProjectBuilder.phaseReport(ProjectBuilder.Phase.WRITE, f))
            val content = GeminiChat.quick(
                "Write the COMPLETE content of file '$f' for this project: $text. " +
                    "Plan:\n$plan\nReply with the file content only, no markdown fences, no explanation.",
                "You are JARVIS, a senior developer. Complete file content only."
            )
            if (!content.isNullOrBlank()) {
                written[f] = content
                storage.saveBytes("$dir/$f", content.toByteArray())
            }
        }
        if (written.isEmpty()) {
            return@withContext BuildResult(false, "Code likhte parlam na — Gemini uttor dilo na. Abar bolo.")
        }

        // BUILD + TEST + FIX (max 3 fixes): drive the existing build tool.
        var lastError = ""
        var buildOk = false
        var buildMsg = ""
        var fixes = 0
        while (fixes <= ProjectBuilder.MAX_FIXES) {
            onProgress(ProjectBuilder.phaseReport(ProjectBuilder.Phase.BUILD, appName))
            val r = runBuildTool(kind, appName, text, written)
            buildOk = r.first
            buildMsg = r.second
            if (buildOk) break
            lastError = buildMsg
            if (fixes >= ProjectBuilder.MAX_FIXES) break
            fixes++
            onProgress(ProjectBuilder.phaseReport(ProjectBuilder.Phase.FIX, "fix $fixes/${ProjectBuilder.MAX_FIXES}"))
            val diagnosis = BuildErrorClassifier.diagnose(buildMsg)
            val mainFile = files.firstOrNull() ?: break
            val fixed = GeminiChat.quick(
                "This file failed to build. Error: $buildMsg\nDiagnosis: $diagnosis\n" +
                    "Rewrite the COMPLETE file '$mainFile' fixed. Reply with the file content only, no markdown fences.",
                "You are JARVIS, a senior developer. Complete fixed file content only."
            )
            if (fixed.isNullOrBlank()) break
            written[mainFile] = fixed
            storage.saveBytes("$dir/$mainFile", fixed.toByteArray())
        }

        if (!buildOk) {
            val summary = "Project-ta build holo na ($fixes bar fix koreo): $lastError"
            BackgroundWorker.notifyDone(ctx, "JARVIS NOVA — project build holo na", summary)
            return@withContext BuildResult(false, summary)
        }

        // DELIVER: copy the main deliverable file to Downloads/Gallery when it is a file.
        val deliverableName = ProjectBuilder.deliverableName(kind, appName)
        val deliverable = deliverFile(kind, dir, written, appName, deliverableName)
        val summary = buildString {
            append("Project sesh: $appName ($kind).\n")
            append(buildMsg)
            if (deliverable != null) append("\nDeliverable: ${deliverable.name} — Downloads/JarvisAI-te rakhlam.")
            append("\nFiles: agent storage projects/${ProjectBuilder.slugify(appName)}/")
        }
        BackgroundWorker.notifyDone(ctx, "JARVIS NOVA — project ready", summary)
        BuildResult(true, summary, deliverable)
    }

    /** Drives the existing build tool for this kind; returns (ok, message). */
    private suspend fun runBuildTool(
        kind: ProjectBuilder.ProjectKind,
        appName: String,
        brief: String,
        written: Map<String, String>
    ): Pair<Boolean, String> {
        val tool = ProjectBuilder.buildToolFor(kind)
        val args = JSONObject()
        when (kind) {
            ProjectBuilder.ProjectKind.WEBSITE -> {
                args.put("app_name", appName)
                args.put("html", written.entries.firstOrNull { it.key.endsWith(".html") }?.value ?: "")
                args.put("css", written.entries.firstOrNull { it.key.endsWith(".css") }?.value ?: "")
                args.put("js", written.entries.firstOrNull { it.key.endsWith(".js") }?.value ?: "")
                if (args.optString("html").isBlank()) return false to "Website-er index.html khali — likhte parlam na."
            }
            ProjectBuilder.ProjectKind.PYTHON_SCRIPT -> {
                args.put("code", written.entries.firstOrNull { it.key.endsWith(".py") }?.value ?: "")
                if (args.optString("code").isBlank()) return false to "Python code khali — likhte parlam na."
            }
            ProjectBuilder.ProjectKind.WINDOWS_EXE -> {
                args.put("app_name", appName)
                args.put("message", brief)
            }
            ProjectBuilder.ProjectKind.ANDROID_APK -> {
                // Big Android build goes to the paired PC (Mark-LVII) — the
                // phone has no on-device Gradle. PC off → the runner says so.
                val r = tools.run("software_build", JSONObject().put("spec", brief).put("kind", "apk"))
                val ok = r.data.optBoolean("ok", false)
                return ok to r.data.optString("result", r.data.optString("error", "PC build-er uttor pelam na."))
            }
            ProjectBuilder.ProjectKind.IOS_APP -> {
                args.put("app_name", appName)
            }
            ProjectBuilder.ProjectKind.OTHER_FILE -> {
                return true to "File lekha hoye gelo (build-er dorkar nei)."
            }
        }
        val r = tools.run(tool, args)
        val ok = r.data.optBoolean("ok", false)
        return ok to r.data.optString("result", r.data.optString("error", "Build tool-er uttor pelam na."))
    }

    /** Copies the deliverable to Downloads/Gallery when it is a plain file. */
    private fun deliverFile(
        kind: ProjectBuilder.ProjectKind,
        dir: String,
        written: Map<String, String>,
        appName: String,
        deliverableName: String
    ): File? {
        return when (kind) {
            ProjectBuilder.ProjectKind.WEBSITE,
            ProjectBuilder.ProjectKind.PYTHON_SCRIPT,
            ProjectBuilder.ProjectKind.OTHER_FILE -> {
                val main = written.entries.firstOrNull { it.key.endsWith(".html") || it.key.endsWith(".py") || it.key.endsWith(".txt") }
                    ?: return null
                val src = File(storage.dir, "$dir/${main.key}")
                if (!src.exists()) return null
                val uri = storage.copyToGallery(src, "file")
                if (uri != null) src else null
            }
            else -> null // APK/EXE/IPA arrive via their build tool's own delivery (link/install offer).
        }
    }
}
