package com.jarvis.ai.tools.closepaw

import android.content.ContentValues
import android.content.Context
import android.net.Uri
import android.provider.MediaStore
import java.io.File
import java.io.FileInputStream
import java.io.FileOutputStream

/**
 * AgentStorage — the agent's OWN private storage.
 *
 * Downloaded / edited videos and files live in the app-private
 * directory (filesDir/agent_storage/) — invisible to other apps and
 * to the Gallery until the user asks. When the user asks, [copyToGallery]
 * copies a file into the Gallery via MediaStore (same IS_PENDING
 * pattern as VideoMaker): images → Pictures/JarvisAI, videos →
 * Movies/JarvisAI, other files → Download/JarvisAI.
 *
 * Limits: 2 GB total cap (oldest files evicted first); single file
 * cap 500 MB. Nothing here touches the screen or Accessibility.
 */
class AgentStorage(private val ctx: Context) {

    companion object {
        const val DIR_NAME = "agent_storage"
        const val MAX_TOTAL_BYTES = 2L * 1024 * 1024 * 1024
        const val MAX_FILE_BYTES = 500L * 1024 * 1024
    }

    val dir: File
        get() = File(ctx.filesDir, DIR_NAME).apply { if (!exists()) mkdirs() }

    /** Sanitised file name (no path traversal, no separators). */
    fun safeName(name: String): String {
        val base = File(name).name.trim().ifBlank { "file" }
        return base.replace(Regex("[^A-Za-z0-9._\\-]"), "_").take(120)
    }

    /** Appends one line to a file in agent storage (creates it if missing). Used for append-only logs. */
    fun appendLine(name: String, line: String): Boolean {
        return runCatching {
            val f = File(dir, safeName(name))
            f.appendText(line + "\n")
            evictIfNeeded(0)
            true
        }.getOrDefault(false)
    }

    /** Saves bytes under [name] (sanitised). Returns the file, or null on failure / oversize. */
    fun saveBytes(name: String, bytes: ByteArray): File? {
        if (bytes.size.toLong() > MAX_FILE_BYTES) return null
        return runCatching {
            evictIfNeeded(bytes.size.toLong())
            val f = File(dir, safeName(name))
            FileOutputStream(f).use { it.write(bytes) }
            f
        }.getOrNull()
    }

    /** Downloads a URL straight into storage (streamed, no full buffering). Returns the file, or null. */
    fun downloadUrl(url: String, name: String): File? {
        return runCatching {
            val conn = (java.net.URL(url).openConnection() as java.net.HttpURLConnection).apply {
                connectTimeout = 30_000
                readTimeout = 120_000
                setRequestProperty("User-Agent", "JARVIS-NOVA/1.0")
            }
            if (conn.responseCode !in 200..299) return null
            val total = conn.contentLengthLong
            if (total > MAX_FILE_BYTES) return null
            evictIfNeeded(total.coerceAtLeast(0))
            val f = File(dir, safeName(name))
            conn.inputStream.use { input ->
                FileOutputStream(f).use { out -> input.copyTo(out) }
            }
            conn.disconnect()
            f
        }.getOrNull()
    }

    fun list(): List<File> = dir.listFiles()?.sortedByDescending { it.lastModified() } ?: emptyList()

    fun totalBytes(): Long = list().sumOf { it.length() }

    fun delete(name: String): Boolean = File(dir, safeName(name)).delete()

    /** Evicts oldest files until [needed] bytes fit under the cap. */
    fun evictIfNeeded(needed: Long) {
        var total = totalBytes()
        if (total + needed <= MAX_TOTAL_BYTES) return
        for (f in list().sortedBy { it.lastModified() }) {
            if (total + needed <= MAX_TOTAL_BYTES) break
            total -= f.length()
            f.delete()
        }
    }

    /**
     * Copies a stored file into the user's Gallery (MediaStore).
     * [kind]: "image" | "video" | anything else → Download.
     * Returns the content Uri, or null on failure.
     */
    fun copyToGallery(file: File, kind: String): Uri? {
        if (!file.exists()) return null
        val name = file.name
        val mime = when (kind.lowercase()) {
            "image" -> when (name.substringAfterLast('.', "").lowercase()) {
                "png" -> "image/png"
                "webp" -> "image/webp"
                else -> "image/jpeg"
            }
            "video" -> "video/mp4"
            else -> "application/octet-stream"
        }
        val (collection, relPath) = when (kind.lowercase()) {
            "image" -> MediaStore.Images.Media.EXTERNAL_CONTENT_URI to "Pictures/JarvisAI"
            "video" -> MediaStore.Video.Media.EXTERNAL_CONTENT_URI to "Movies/JarvisAI"
            else -> MediaStore.Downloads.EXTERNAL_CONTENT_URI to "Download/JarvisAI"
        }
        return runCatching {
            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, name)
                put(MediaStore.MediaColumns.MIME_TYPE, mime)
                put(MediaStore.MediaColumns.RELATIVE_PATH, relPath)
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            val uri = ctx.contentResolver.insert(collection, values) ?: return null
            ctx.contentResolver.openOutputStream(uri)?.use { out ->
                FileInputStream(file).use { input -> input.copyTo(out) }
            }
            ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }.let {
                ctx.contentResolver.update(uri, it, null, null)
            }
            uri
        }.getOrNull()
    }
}
