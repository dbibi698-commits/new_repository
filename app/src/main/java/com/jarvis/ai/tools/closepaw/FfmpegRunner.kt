package com.jarvis.ai.tools.closepaw

import android.content.Context
import java.io.File

/**
 * FfmpegRunner — executes the ffmpeg binary for background video edits.
 *
 * The binary is a BUILD-TIME asset, not code: a static arm64 build
 * (johnvansickle.com static release) packaged under assets/ffmpeg/
 * (stored uncompressed, zip -0) and copied on first use to the
 * app-private dir, chmod +x. Until the binary ships, [locate] returns
 * null and every edit reports plainly "ffmpeg binary nei" — never a
 * fake edit. No shell is ever used: argv goes to ProcessBuilder as a
 * list (see BackgroundEditor.validateArgs).
 */
class FfmpegRunner(private val ctx: Context) {

    companion object {
        const val ASSET_PATH = "ffmpeg/ffmpeg"
        const val BIN_NAME = "ffmpeg"
        const val TIMEOUT_MS = 300_000L
    }

    /** Finds the binary: app-private copy first, else copies it from assets. Null when not shipped. */
    fun locate(): File? {
        val target = File(ctx.filesDir, BIN_NAME)
        if (target.exists() && target.canExecute()) return target
        return runCatching {
            ctx.assets.open(ASSET_PATH).use { input ->
                File(ctx.filesDir, BIN_NAME).outputStream().use { out -> input.copyTo(out) }
            }
            target.setExecutable(true)
            if (target.exists() && target.canExecute()) target else null
        }.getOrNull()
    }

    data class RunResult(val exitCode: Int, val outputTail: String)

    /** Runs ffmpeg with the given argv (binary path first). Returns null when the binary is missing. */
    fun run(argv: List<String>): RunResult? {
        val bin = locate() ?: return null
        if (!BackgroundEditor.validateArgs(argv) || argv.isEmpty()) return RunResult(-1, "Invalid ffmpeg args.")
        val full = listOf(bin.absolutePath) + argv.drop(1)
        return runCatching {
            val proc = ProcessBuilder(full)
                .redirectErrorStream(true)
                .start()
            val finished = proc.waitFor(TIMEOUT_MS, java.util.concurrent.TimeUnit.MILLISECONDS)
            if (!finished) {
                proc.destroyForcibly()
                return RunResult(-1, "ffmpeg timed out after ${TIMEOUT_MS / 1000}s.")
            }
            val out = proc.inputStream.bufferedReader().readText().takeLast(2000)
            RunResult(proc.exitValue(), out)
        }.getOrNull()
    }
}
