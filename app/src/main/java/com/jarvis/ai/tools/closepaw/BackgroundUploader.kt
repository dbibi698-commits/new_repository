package com.jarvis.ai.tools.closepaw

import com.jarvis.ai.core.Prefs
import java.io.BufferedReader
import java.io.File
import java.io.FileInputStream
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/**
 * BackgroundUploader — background (no-screen) video uploads via API.
 *
 * YOUTUBE: REAL — the app already holds a YouTube OAuth access token
 * (Prefs.youtubeToken, used for like/comment). Resumable upload:
 * init → PUT chunks (256 KB) → video id. A 401 means the token
 * expired — the result says so plainly (reconnect YouTube), never a
 * fake success.
 *
 * INSTAGRAM: NOT connected in this app — no Instagram token is stored
 * in Prefs (the Editz Agents tokens live in Render env vars for the
 * Editz APK only and must NOT be copied here). Uploads to Instagram
 * return [UploadResult.NOT_CONNECTED] with a plain message, and the
 * caller falls back to the visible-mode manual/browser upload.
 * The protocol builders in [BackgroundUpload] stay ready for the day
 * a token is connected.
 */
class BackgroundUploader {

    data class UploadResult(
        val success: Boolean,
        val message: String,
        val videoId: String? = null,
        val watchUrl: String? = null,
        val needsReconnect: Boolean = false,
        val notConnected: Boolean = false
    )

    companion object {
        const val CHUNK_BYTES = 256 * 1024
        const val YT_NOT_CONNECTED =
            "YouTube connect kora nei — YouTube token pai ni. YouTube connect kore tarpor abar bolo, ba visible mode-e browser diye upload koro."
        const val YT_EXPIRED =
            "YouTube token expire hoye geche — YouTube abar connect koro, tarpor upload korbo."
        const val IG_NOT_CONNECTED =
            "Instagram API-te connect kora nei — ei app-e Instagram token nei. Instagram-e upload korte visible mode-e (browser/manual) koro, ba token connect koro."
    }

    /** Uploads a stored video file to YouTube (resumable upload). */
    fun uploadYoutube(
        file: File,
        title: String,
        description: String,
        tags: List<String>,
        privacyStatus: String = "private"
    ): UploadResult {
        val token = Prefs.youtubeToken
        if (token.isBlank()) return UploadResult(false, YT_NOT_CONNECTED, notConnected = true)
        if (!file.exists()) return UploadResult(false, "File pelam na: ${file.name}.")
        return runCatching {
            val init = BackgroundUpload.youtubeResumableInit(title, description, tags, privacyStatus)
            val sessionUrl = openSession(init, file.length(), token) ?: return UploadResult(false, "YouTube upload session khulte parlam na — network ba token check koro.")
            val videoId = putChunks(sessionUrl, file, token) ?: return UploadResult(false, "YouTube-e upload sesh holo na — network check kore abar bolo.")
            UploadResult(
                true,
                "YouTube-e upload hoye geche: ${BackgroundUpload.youtubeWatchUrl(videoId)}",
                videoId = videoId,
                watchUrl = BackgroundUpload.youtubeWatchUrl(videoId)
            )
        }.getOrElse { e ->
            UploadResult(false, "YouTube upload-e problem: ${e.message ?: "unknown error"}.")
        }
    }

    /** Instagram upload — gated: no token in this app, so it always reports not-connected (never fakes it). */
    fun uploadInstagram(file: File, caption: String): UploadResult {
        // No Instagram token exists in this app (see class doc). Protocol
        // builders live in BackgroundUpload for when one is connected.
        return UploadResult(false, IG_NOT_CONNECTED, notConnected = true)
    }

    private fun openSession(init: BackgroundUpload.YtInit, fileLen: Long, token: String): String? {
        val conn = (URL(init.url).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            connectTimeout = 30_000
            readTimeout = 30_000
            doOutput = true
            setRequestProperty("Authorization", "Bearer $token")
            setRequestProperty("Content-Type", init.contentType)
            setRequestProperty("X-Upload-Content-Length", fileLen.toString())
            setRequestProperty("X-Upload-Content-Type", "video/*")
        }
        OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { it.write(init.bodyJson) }
        val code = conn.responseCode
        if (code == 401) throw UploadAuthException()
        if (code !in 200..299) return null
        val loc = conn.getHeaderField("Location")
        conn.disconnect()
        return loc
    }

    private fun putChunks(sessionUrl: String, file: File, token: String): String? {
        val total = file.length()
        var start = 0L
        val buf = ByteArray(CHUNK_BYTES)
        FileInputStream(file).use { input ->
            while (start < total) {
                val read = input.read(buf)
                if (read <= 0) break
                val end = start + read - 1
                val conn = (URL(sessionUrl).openConnection() as HttpURLConnection).apply {
                    requestMethod = "PUT"
                    connectTimeout = 30_000
                    readTimeout = 120_000
                    doOutput = true
                    setRequestProperty("Authorization", "Bearer $token")
                    setRequestProperty("Content-Type", "video/*")
                    setRequestProperty("Content-Length", read.toString())
                    setRequestProperty("Content-Range", BackgroundUpload.youtubeChunkRange(start, end, total))
                }
                conn.outputStream.use { it.write(buf, 0, read) }
                val code = conn.responseCode
                if (code == 401) throw UploadAuthException()
                val body = BufferedReader(InputStreamReader(
                    if (code in 200..299) conn.inputStream else conn.errorStream, Charsets.UTF_8
                )).use { it.readText() }
                conn.disconnect()
                if (code in 200..299) {
                    return BackgroundUpload.youtubeVideoIdFromResponse(body)
                        ?: JSONObject(body).optJSONObject("snippet")?.let { null }
                }
                if (code != 308) return null // 308 = resume incomplete, keep going
                start = end + 1
            }
        }
        return null
    }

    private class UploadAuthException : Exception("YouTube token expired (401).")
}
