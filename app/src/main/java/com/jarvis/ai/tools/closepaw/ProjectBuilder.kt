package com.jarvis.ai.tools.closepaw

/**
 * ProjectBuilder — the autonomous project builder (the "Commander"
 * builder mode, user 2026-11-18, now a full in-app builder).
 *
 * Like ChatGPT's coding agents: the user describes a project → the
 * agents plan it, write the code, build it, test it, fix it (max 3
 * fixes, driven by BuildErrorClassifier diagnoses), and deliver the
 * finished file / APK / EXE — all in BACKGROUND mode (nothing shows
 * on the screen) and NOTHING about it appears in Settings.
 *
 * Project files live in the agent's own storage
 * (agent_storage/projects/<slug>/); the finished deliverable is
 * copied to Downloads/Gallery and handed to the user with a short
 * spoken + text report (the tool result IS the report — chat speaks it).
 *
 * This module is the pure plan/manifest layer. [BuilderRunner] (Android)
 * executes the phases with the real tools (save_file, gradle_build,
 * build_apk, build_exe, make_web_app, python_run) and the real
 * BuildErrorClassifier. Reuses Commander.planFor for the step list —
 * the Commander already plans software builds this way.
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object ProjectBuilder {

    enum class ProjectKind {
        ANDROID_APK, WINDOWS_EXE, WEBSITE, PYTHON_SCRIPT, IOS_APP, OTHER_FILE
    }

    /** Phases of one autonomous build. FIX loops at most 3 times, then stops and reports. */
    enum class Phase { PLAN, SCAFFOLD, WRITE, BUILD, TEST, FIX, DELIVER }

    const val MAX_FIXES = 3

    /** Routes a brief to a project kind by keyword (same routing as Commander). */
    fun kindFor(brief: String): ProjectKind {
        val low = brief.lowercase()
        return when {
            low.contains("apk") || low.contains("android app") || low.contains("android") -> ProjectKind.ANDROID_APK
            low.contains(".exe") || low.contains("windows") || low.contains("exe") -> ProjectKind.WINDOWS_EXE
            low.contains("ios") || low.contains("iphone") -> ProjectKind.IOS_APP
            low.contains("website") || low.contains("web app") || low.contains("html") || low.contains("webpage") -> ProjectKind.WEBSITE
            low.contains("python") || low.contains(".py") -> ProjectKind.PYTHON_SCRIPT
            else -> ProjectKind.OTHER_FILE
        }
    }

    /** The tool that builds this kind (existing tools — no new build infra invented). */
    fun buildToolFor(kind: ProjectKind): String = when (kind) {
        ProjectKind.ANDROID_APK -> "gradle_build"
        ProjectKind.WINDOWS_EXE -> "build_exe"
        ProjectKind.WEBSITE -> "make_web_app"
        ProjectKind.PYTHON_SCRIPT -> "python_run"
        ProjectKind.IOS_APP -> "build_ios"
        ProjectKind.OTHER_FILE -> "save_file"
    }

    /** Scaffold file list per kind (relative paths under the project dir). */
    fun scaffoldFiles(kind: ProjectKind, appName: String): List<String> {
        val slug = slugify(appName)
        return when (kind) {
            ProjectKind.ANDROID_APK -> listOf(
                "app/build.gradle.kts",
                "app/src/main/AndroidManifest.xml",
                "app/src/main/java/com/example/$slug/MainActivity.kt"
            )
            ProjectKind.WINDOWS_EXE -> listOf("main.py", "run.bat", "README.txt")
            ProjectKind.WEBSITE -> listOf("index.html", "style.css", "app.js")
            ProjectKind.PYTHON_SCRIPT -> listOf("main.py", "README.txt")
            ProjectKind.IOS_APP -> listOf("README.txt")
            ProjectKind.OTHER_FILE -> listOf("output.txt")
        }
    }

    /** URL-safe slug for the project dir + deliverable name. */
    fun slugify(name: String): String {
        val s = name.lowercase().trim().replace(Regex("[^a-z0-9]+"), "-").trim('-')
        return s.ifBlank { "project" }.take(40)
    }

    /** Deliverable file name for the finished build. */
    fun deliverableName(kind: ProjectKind, appName: String): String {
        val slug = slugify(appName)
        return when (kind) {
            ProjectKind.ANDROID_APK -> "$slug.apk"
            ProjectKind.WINDOWS_EXE -> "$slug-Setup.exe"
            ProjectKind.WEBSITE -> "$slug.zip"
            ProjectKind.PYTHON_SCRIPT -> "main.py"
            ProjectKind.IOS_APP -> "$slug.ipa"
            ProjectKind.OTHER_FILE -> "output.txt"
        }
    }

    /** The phase list for a build (FIX only runs when BUILD/TEST fails). */
    fun phasesFor(kind: ProjectKind): List<Phase> =
        listOf(Phase.PLAN, Phase.SCAFFOLD, Phase.WRITE, Phase.BUILD, Phase.TEST, Phase.DELIVER)

    /** Plain-words phase report line (spoken + text). */
    fun phaseReport(phase: Phase, detail: String): String = when (phase) {
        Phase.PLAN -> "Plan korlam: $detail"
        Phase.SCAFFOLD -> "Project sajalam: $detail"
        Phase.WRITE -> "Code likhlam: $detail"
        Phase.BUILD -> "Build korchi: $detail"
        Phase.TEST -> "Test korchi: $detail"
        Phase.FIX -> "Fix korchi ($detail)"
        Phase.DELIVER -> "Deliver korlam: $detail"
    }
}
