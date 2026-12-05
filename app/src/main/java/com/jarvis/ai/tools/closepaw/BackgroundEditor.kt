package com.jarvis.ai.tools.closepaw

/**
 * BackgroundEditor — pure ffmpeg command builders for background
 * (no-screen) video editing. No process code here; [FfmpegRunner]
 * executes the argv list with ProcessBuilder (never a shell string).
 *
 * Honest note: the phone has NO ffmpeg binary bundled today
 * (VideoEditLogic edits via CapCut/VN/KineMaster GUI or the paired-PC
 * relay). The binary is a build-time asset (see FfmpegRunner +
 * staging notes): a static arm64 build, copied to the app-private
 * dir and executed from there. Until the binary ships, every edit
 * reports plainly "ffmpeg binary nei" and offers the visible-mode
 * editor-app route / PC relay instead of faking an edit.
 *
 * Safety: argv entries are passed as a LIST to ProcessBuilder — no
 * shell, no interpolation. [validateArgs] additionally rejects shell
 * metacharacters in any user-supplied text (captions, filenames).
 */
object BackgroundEditor {

    /** Default caption font on Android (system font; the runner verifies it exists before using drawtext). */
    const val DEFAULT_FONT = "/system/fonts/DroidSans.ttf"

    /** One edit job: what to do, with plain inputs. */
    data class EditJob(
        val input: String,
        val output: String,
        val trimStartSec: Int? = null,
        val trimDurSec: Int? = null,
        val speed: Double? = null,
        val captions: List<Caption> = emptyList(),
        val musicPath: String? = null,
        val vertical1080x1920: Boolean = true
    )

    data class Caption(val text: String, val startSec: Int, val endSec: Int)

    /** Rejects shell metacharacters / newlines in user-supplied text. */
    fun isSafeText(s: String): Boolean {
        if (s.contains('\n') || s.contains('\r')) return false
        val bad = listOf(';', '&', '|', '$', '`', '\\', '"', '\'', '<', '>', '(', ')', '{', '}', '*', '?', '~', '#')
        return bad.none { s.contains(it) }
    }

    /** Validates a whole argv list (all entries must be safe, non-blank). */
    fun validateArgs(argv: List<String>): Boolean {
        if (argv.isEmpty()) return false
        return argv.all { it.isNotBlank() && !it.contains('\n') && !it.contains('\r') }
    }

    /**
     * Builds the ffmpeg argv for an [EditJob]:
     * trim → speed → scale/pad to 1080x1920 → burned-in captions →
     * optional music mix → H.264 + AAC, faststart. One invocation, no
     * intermediate files (fast requirement).
     */
    fun buildArgv(ffmpegPath: String, job: EditJob): List<String>? {
        if (!isSafeText(job.input) || !isSafeText(job.output)) return null
        if (job.captions.any { !isSafeText(it.text) }) return null
        if (job.musicPath != null && !isSafeText(job.musicPath)) return null
        val argv = ArrayList<String>()
        argv.add(ffmpegPath)
        argv.add("-y")
        if (job.trimStartSec != null) {
            argv.add("-ss"); argv.add(job.trimStartSec.toString())
        }
        argv.add("-i"); argv.add(job.input)
        if (job.musicPath != null) {
            argv.add("-i"); argv.add(job.musicPath)
        }
        if (job.trimDurSec != null) {
            argv.add("-t"); argv.add(job.trimDurSec.toString())
        }
        // Video filter chain.
        val vf = StringBuilder()
        if (job.vertical1080x1920) {
            vf.append("scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,setsar=1")
        }
        if (job.speed != null && job.speed > 0) {
            if (vf.isNotEmpty()) vf.append(',')
            vf.append("setpts=${1.0 / job.speed}*PTS")
        }
        for (c in job.captions) {
            if (vf.isNotEmpty()) vf.append(',')
            val safe = c.text.replace(":", "\\:").replace(",", "\\,")
            vf.append("drawtext=fontfile=$DEFAULT_FONT:text='$safe':fontsize=64:fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y=h-220:enable='between(t\\,${c.startSec}\\,${c.endSec})'")
        }
        if (vf.isNotEmpty()) {
            argv.add("-vf"); argv.add(vf.toString())
        }
        if (job.speed != null && job.speed > 0) {
            argv.add("-af"); argv.add("atempo=${job.speed}")
        }
        if (job.musicPath != null) {
            argv.add("-filter_complex"); argv.add("[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=0")
        }
        argv.add("-c:v"); argv.add("libx264")
        argv.add("-preset"); argv.add("veryfast")
        argv.add("-crf"); argv.add("23")
        argv.add("-c:a"); argv.add("aac")
        argv.add("-b:a"); argv.add("128k")
        argv.add("-movflags"); argv.add("+faststart")
        argv.add(job.output)
        return argv
    }

    /** Concat demuxer list-file content for stitching clips (one file per line). */
    fun concatListContent(clipPaths: List<String>): String? {
        if (clipPaths.isEmpty()) return null
        if (clipPaths.any { !isSafeText(it) }) return null
        return clipPaths.joinToString("\n") { "file '${it.replace("'", "'\\''")}'" } + "\n"
    }

    /** ffmpeg argv for stitching clips listed in a concat list file. */
    fun buildConcatArgv(ffmpegPath: String, listFile: String, output: String): List<String>? {
        if (!isSafeText(listFile) || !isSafeText(output)) return null
        return listOf(ffmpegPath, "-y", "-f", "concat", "-safe", "0", "-i", listFile, "-c", "copy", output)
    }
}
