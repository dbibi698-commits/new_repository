package com.jarvis.ai.tools.closepaw

/**
 * BackgroundUpload — pure request builders for background (no-screen)
 * video uploads via API tokens. No network code here; the Android
 * [BackgroundUploader] executes these with HttpURLConnection.
 *
 * YOUTUBE (real in this app): the phone app already holds a YouTube
 * OAuth access token ([com.jarvis.ai.core.Prefs.youtubeToken], used for
 * like/comment in ToolExecutor) — the resumable-upload protocol below
 * uses the same Bearer token. Steps: POST init (resumable session URL)
 * → PUT chunks with Content-Range → final chunk returns the video id.
 * Uploads are private by default unless the caller passes "public".
 *
 * INSTAGRAM (protocol ready, token NOT in this app): the Graph API flow
 * is container-create → poll status FINISHED → publish. It needs a
 * long-lived Instagram user token + IG business account id — NEITHER
 * exists in the JARVIS phone app (no Instagram token is stored in
 * Prefs; the Editz Agents tokens live in Render env vars for the
 * Editz APK only and must NOT be copied here). [BackgroundUploader]
 * therefore reports "Instagram connect kora nei" plainly and falls
 * back to the visible-mode browser/manual upload. The builders below
 * exist so the flow works the moment a token is connected — never
 * with a fake or borrowed token.
 *
 * No Android imports: compiles on the plain JVM harness.
 */
object BackgroundUpload {

    // ---------- YouTube resumable upload ----------

    data class YtInit(val url: String, val bodyJson: String, val contentType: String = "application/json; charset=UTF-8")

    /** Step 1: create the resumable session. Caller POSTs [YtInit.bodyJson] to [YtInit.url] with the Bearer token + X-Upload-Content-Length/Type headers. */
    fun youtubeResumableInit(
        title: String,
        description: String,
        tags: List<String>,
        privacyStatus: String = "private"
    ): YtInit {
        val safeTitle = title.trim().take(100).ifBlank { "JARVIS NOVA upload" }
        val safeDesc = description.trim().take(5000)
        val tagJson = tags.take(15).joinToString(",") { ScreenVision.jsonStr(it.trim()) }
        val body = StringBuilder()
        body.append("{\"snippet\":{\"title\":").append(ScreenVision.jsonStr(safeTitle))
        body.append(",\"description\":").append(ScreenVision.jsonStr(safeDesc))
        body.append(",\"tags\":[").append(tagJson).append("]")
        body.append(",\"categoryId\":\"22\"")
        body.append("},\"status\":{\"privacyStatus\":").append(ScreenVision.jsonStr(privacyStatus))
        body.append(",\"selfDeclaredMadeForKids\":false}}")
        return YtInit(
            url = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
            bodyJson = body.toString()
        )
    }

    /** Content-Range header for one chunk: bytes start-end/total. */
    fun youtubeChunkRange(start: Long, endInclusive: Long, total: Long): String =
        "bytes $start-$endInclusive/$total"

    /** Step 3: parse the final chunk's response — the video id, or null. */
    fun youtubeVideoIdFromResponse(json: String?): String? {
        if (json.isNullOrBlank()) return null
        return VisionGrounding.extractString(json, "id")
    }

    fun youtubeWatchUrl(videoId: String): String = "https://www.youtube.com/watch?v=$videoId"

    // ---------- Instagram Graph API (builders only — no token in this app) ----------

    data class IgContainer(val url: String, val body: String)
    data class IgPublish(val url: String, val body: String)

    /** Step 1: create the media container. videoUrl must be a public URL (the bot serves it, or a hosted link). */
    fun instagramContainerCreate(igUserId: String, videoUrl: String, caption: String): IgContainer {
        val params = "video_url=" + urlEncode(videoUrl) +
            "&caption=" + urlEncode(caption.trim().take(2200)) +
            "&media_type=VIDEO"
        return IgContainer(
            url = "https://graph.facebook.com/v21.0/$igUserId/media",
            body = params
        )
    }

    /** Step 2: poll the container until status_code is FINISHED. */
    fun instagramContainerStatusUrl(containerId: String): String =
        "https://graph.facebook.com/v21.0/$containerId?fields=status_code,status"

    fun instagramStatusFromResponse(json: String?): String? {
        if (json.isNullOrBlank()) return null
        return VisionGrounding.extractString(json, "status_code")
    }

    /** Step 3: publish the finished container. */
    fun instagramPublish(igUserId: String, containerId: String): IgPublish {
        return IgPublish(
            url = "https://graph.facebook.com/v21.0/$igUserId/media_publish",
            body = "creation_id=" + urlEncode(containerId)
        )
    }

    fun instagramMediaIdFromResponse(json: String?): String? {
        if (json.isNullOrBlank()) return null
        return VisionGrounding.extractString(json, "id")
    }

    private fun urlEncode(s: String): String = try {
        java.net.URLEncoder.encode(s, "UTF-8")
    } catch (e: Exception) {
        s
    }
}
