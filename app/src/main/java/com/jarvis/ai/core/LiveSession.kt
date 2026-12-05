package com.jarvis.ai.core

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.util.Base64
import android.util.Log
import com.jarvis.ai.service.JarvisAccessibilityService
import com.jarvis.ai.service.ScreenCapture
import com.jarvis.ai.tools.LiveErrorPolicy
import com.jarvis.ai.tools.ToolDefs
import com.jarvis.ai.tools.ToolExecutor
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.sqrt

/**
 * Real-time, human-like voice conversation using the Gemini Live API (native audio).
 * The microphone stays open the whole time: just talk, no button presses. Supports interruptions,
 * all phone-control tools and optional live screen sharing.
 */
class LiveSession(private val ctx: Context, private val listener: Listener) {

    interface Listener {
        fun onState(state: State) {}
        fun onUserText(text: String) {}
        fun onModelText(text: String) {}
        fun onLevel(level: Float) {}
        fun onError(msg: String) {}
    }

    enum class State { CONNECTING, LISTENING, SPEAKING, THINKING, STOPPED }

    companion object {
        private const val TAG = "JarvisLive"
        private const val WS = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
        private const val IN_RATE = 16000
        private const val OUT_RATE = 24000
    }

    // v1.9.0: scope is a var — stop() must NOT cancel it forever, otherwise a
    // restarted session can never launch its mic job again (mic "turns off"
    // after one stop/start cycle and never comes back).
    private var scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val tools = ToolExecutor(ctx)
    private var ws: WebSocket? = null
    @Volatile private var ready = false
    @Volatile var running = false
        private set
    @Volatile private var muted = false
    /** v1.9.4 AudioGate: mute flag is readable now (was write-only, dead code). */
    val isMuted get() = muted
    /** v1.9.10: socket-ready flag, readable for the service dead-socket guard. */
    val isReady get() = ready
    /** v1.9.4 dead-session guard: last user speech / model audio / session start. */
    @Volatile var lastUserSpeechAt = 0L
    @Volatile var startedAt = 0L
    /** v1.9.10 THINKING-HANG fix: last time ANY message arrived from the
     * server (transcription, audio, setup, error). A socket that goes
     * quiet WITHOUT onFailure/onClosed leaves ready=true while the mic
     * streams into the void — this timestamp is how we catch it. */
    @Volatile var lastServerMsgAt = 0L
    /** v1.9.10: last time the mic actually heard voice (RMS above the
     * noise floor). Unlike lastUserSpeechAt (server transcription), this
     * is known even when the socket is dead — the mic still hears you. */
    @Volatile var lastMicVoiceAt = 0L
    val lastModelAudioAt get() = lastAudioAt
    private var resumeHandle: String? = null
    private var micJob: Job? = null
    private var screenJob: Job? = null
    private var record: AudioRecord? = null
    private var track: AudioTrack? = null
    private val userBuf = StringBuilder()
    private val modelBuf = StringBuilder()
    @Volatile private var lastAudioAt = 0L
    /** v1.9.0: last time the mic loop successfully read audio — the service
     * watchdog restarts the mic when this goes stale while running. */
    @Volatile var micTickAt = 0L
    /** v1.9.0: generation counter — only the newest mic job may read the recorder. */
    @Volatile private var micGen = 0
    /** v1.9.0: reconnect backoff attempt (reset on setupComplete). */
    private var reconnectAttempt = 0

    fun start() {
        if (running) return
        if (Prefs.apiKey.isBlank()) { listener.onError("Settings-এ Gemini API key দিন"); return }
        // v1.9.0: a stopped session's scope is dead — rebuild it so the mic
        // job can launch again (old bug: restart after stop never recorded).
        if (scope.coroutineContext[Job]?.isActive != true) scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        running = true
        reconnectAttempt = 0
        // v1.9.4 AudioGate: persisted mute survives rotation / restart.
        muted = Prefs.liveMuted
        startedAt = System.currentTimeMillis()
        lastUserSpeechAt = 0L
        lastAudioAt = 0L
        // v1.9.10: reset the dead-socket timestamps for the new session.
        lastServerMsgAt = 0L
        lastMicVoiceAt = 0L
        initPlayer()
        connect()
    }

    fun stop() {
        running = false; ready = false
        micJob?.cancel(); screenJob?.cancel()
        runCatching { record?.stop() }; runCatching { record?.release() }; record = null
        runCatching { track?.stop() }; runCatching { track?.release() }; track = null
        runCatching { ws?.close(1000, "bye") }; ws = null
        flushTranscripts()
        listener.onState(State.STOPPED)
        // v1.9.0: do NOT scope.cancel() here — the scope is recreated in
        // start() when needed; cancelling it made restart-after-stop silent.
    }

    fun setMuted(m: Boolean) { muted = m }

    /** v1.3.2: switch voice (multi-voice). Re-sends setup with the new voice if connected. */
    fun changeVoice(name: String) {
        Prefs.voice = name
        if (running && ws != null) send(setupMessage())
    }

    /** Send typed text into the live conversation.
     * v1.9.10 THINKING-HANG fix: returns false when the socket is not
     * ready — the caller (MainActivity) must NOT drop the message
     * silently then; it falls back to the text path so the user ALWAYS
     * gets an answer. (Old code returned Unit and the text vanished.) */
    fun sendText(text: String): Boolean {
        if (!ready || !running) return false
        Memory.add("user", text, "voice"); listener.onUserText(text)
        send(JSONObject().put("realtimeInput", JSONObject().put("text", text)))
        return true
    }

    /** v1.9.10: true when the socket is dead-quiet — the mic heard the
     * user speak but the server has sent nothing since that speech. */
    fun isSocketDead(nowMs: Long = System.currentTimeMillis()): Boolean =
        com.jarvis.ai.tools.StallGuard.isLiveSocketDead(lastMicVoiceAt, lastServerMsgAt, nowMs)

    /** v1.9.10: drop the dead socket and reconnect fast (backoff reset). */
    fun restartSocket() {
        if (!running) return
        reconnectAttempt = 0
        reconnect()
    }

    // ------------------------------------------------------------------ connection
    private fun connect() {
        listener.onState(State.CONNECTING)
        val req = Request.Builder().url("$WS?key=${Prefs.apiKey}").build()
        ws = GeminiChat.http.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) { lastServerMsgAt = System.currentTimeMillis(); webSocket.send(setupMessage().toString()) }
            override fun onMessage(webSocket: WebSocket, text: String) = handle(text)
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) = handle(bytes.utf8())
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                Log.w(TAG, "ws failure", t); ready = false; lastServerMsgAt = System.currentTimeMillis()
                // v1.9.11 BUG G: a kill mid-turn used to lose everything heard
                // so far — save it before doing anything else.
                flushTranscripts()
                if (!running) return
                // v1.9.11 BUG C: an auth failure (401/403 — bad/expired key)
                // is NOT a network flap — reconnecting forever never fixes
                // it. Say plainly that the key is the problem, and stop.
                if (!LiveErrorPolicy.shouldReconnect(response?.code)) {
                    running = false
                    listener.onError(LiveErrorPolicy.authErrorMessage(response?.code)
                        ?: "Live connection failed (${response?.code ?: "?"}) — abar try koro.")
                    listener.onState(State.STOPPED)
                    return
                }
                listener.onError("Connection lost, reconnecting…"); reconnect()
            }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                ready = false; lastServerMsgAt = System.currentTimeMillis()
                if (code != 1000 && reason.isNotBlank()) listener.onError("Live closed: $reason")
                if (running) reconnect()
            }
        })
    }

    private fun reconnect() {
        micJob?.cancel(); screenJob?.cancel()
        // v1.9.4 AudioGate: reconnect ONLY while the session is still running —
        // a stopped session must never come back to life and talk by itself.
        if (!running) return
        // v1.9.0: close the dead socket first (leaked sockets piled up), and
        // back off exponentially so a network flap does not hammer the API.
        runCatching { ws?.close(1000, "reconnect") }; ws = null
        val attempt = ++reconnectAttempt
        val delayMs = minOf(1200L shl minOf(attempt - 1, 4), 30_000L)
        scope.launch { delay(delayMs); if (running) connect() }
    }

    private fun setupMessage(): JSONObject {
        val speech = JSONObject().put("voiceConfig", JSONObject().put("prebuiltVoiceConfig", JSONObject().put("voiceName", Prefs.voice)))
        when (Prefs.language) { "bn" -> speech.put("languageCode", "bn-IN"); "hi" -> speech.put("languageCode", "hi-IN"); "en" -> speech.put("languageCode", "en-IN") }
        val setup = JSONObject()
            .put("model", "models/${Prefs.liveModel}")
            .put("generationConfig", JSONObject().put("responseModalities", JSONArray().put("AUDIO")).put("speechConfig", speech))
            .put("systemInstruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", Persona.systemPrompt(true)))))
            .put("tools", JSONArray().put(JSONObject().put("functionDeclarations", ToolDefs.declarations)))
            .put("inputAudioTranscription", JSONObject())
            .put("outputAudioTranscription", JSONObject())
            .put("contextWindowCompression", JSONObject().put("slidingWindow", JSONObject()))
            .put("sessionResumption", JSONObject().apply { resumeHandle?.let { put("handle", it) } })
        return JSONObject().put("setup", setup)
    }

    private fun send(o: JSONObject) { ws?.send(o.toString()) }

    // ------------------------------------------------------------------ server messages
    private fun handle(raw: String) {
        // v1.9.10: ANY server message proves the socket is alive.
        lastServerMsgAt = System.currentTimeMillis()
        // v1.9.11 BUG C: a server-side setup rejection arrives as a JSON
        // {"error": ...} message — the old code dropped it silently and
        // the mic streamed into the void while the UI said LISTENING.
        LiveErrorPolicy.parseServerError(raw)?.let { (code, msg) ->
            listener.onError(LiveErrorPolicy.serverErrorText(code, msg))
            return
        }
        val m = runCatching { JSONObject(raw) }.getOrNull() ?: return
        if (m.has("setupComplete")) {
            ready = true
            reconnectAttempt = 0
            listener.onState(State.LISTENING)
            startMic()
            if (Prefs.liveScreenShare) startScreenStream()
            return
        }
        m.optJSONObject("sessionResumptionUpdate")?.let { u -> if (u.optBoolean("resumable")) u.optString("newHandle").takeIf { it.isNotEmpty() }?.let { resumeHandle = it } }
        m.optJSONObject("goAway")?.let { /* server will close soon; reconnect handled in onClosed */ }
        m.optJSONObject("toolCall")?.let { handleToolCall(it); return }
        val sc = m.optJSONObject("serverContent") ?: return

        sc.optJSONObject("inputTranscription")?.optString("text")?.let { if (it.isNotEmpty()) { userBuf.append(it); lastUserSpeechAt = System.currentTimeMillis(); listener.onUserText(userBuf.toString()) } }
        sc.optJSONObject("outputTranscription")?.optString("text")?.let { if (it.isNotEmpty()) { modelBuf.append(it); listener.onModelText(modelBuf.toString()) } }

        if (sc.optBoolean("interrupted")) { track?.pause(); track?.flush(); track?.play(); listener.onState(State.LISTENING) }

        sc.optJSONObject("modelTurn")?.optJSONArray("parts")?.let { parts ->
            for (i in 0 until parts.length()) {
                val d = parts.getJSONObject(i).optJSONObject("inlineData") ?: continue
                if (d.optString("mimeType").startsWith("audio")) {
                    val pcm = Base64.decode(d.getString("data"), Base64.DEFAULT)
                    // v1.9.4 AudioGate: muted / stopped session-er audio kokhono
                    // speaker-e jabe na — mic OFF thakle NO sound at all.
                    if (running && !muted) {
                        listener.onState(State.SPEAKING); lastAudioAt = System.currentTimeMillis()
                        track?.write(pcm, 0, pcm.size)
                    }
                }
            }
        }
        if (sc.optBoolean("turnComplete")) {
            flushTranscripts()
            scope.launch { delay(600); if (System.currentTimeMillis() - lastAudioAt > 500) listener.onState(State.LISTENING) }
        }
    }

    /** v1.9.11 BUG G: public so a mid-turn kill (onFailure / stop) can
     * save what was already heard instead of losing the whole turn. */
    fun flushTranscripts() {
        if (userBuf.isNotBlank()) Memory.add("user", userBuf.toString(), "voice")
        if (modelBuf.isNotBlank()) Memory.add("assistant", modelBuf.toString(), "voice")
        userBuf.clear(); modelBuf.clear()
    }

    private fun handleToolCall(tc: JSONObject) {
        val calls = tc.optJSONArray("functionCalls") ?: return
        listener.onState(State.THINKING)
        scope.launch {
            val responses = JSONArray()
            var image: ByteArray? = null
            for (i in 0 until calls.length()) {
                val c = calls.getJSONObject(i)
                val r = tools.run(c.getString("name"), c.optJSONObject("args") ?: JSONObject())
                if (r.imageJpeg != null) image = r.imageJpeg
                responses.put(JSONObject().put("id", c.optString("id")).put("name", c.getString("name")).put("response", r.data))
                // v1.9.11 BUG G: save the turn so far after every tool call —
                // a kill mid-turn loses nothing already heard.
                flushTranscripts()
            }
            // Show the screenshot to the model as a video frame so it can "see" the screen.
            image?.let { sendFrame(it) }
            send(JSONObject().put("toolResponse", JSONObject().put("functionResponses", responses)))
        }
    }

    // ------------------------------------------------------------------ audio
    private fun initPlayer() {
        val min = AudioTrack.getMinBufferSize(OUT_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(OUT_RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setBufferSizeInBytes(maxOf(min * 4, OUT_RATE * 2)).setTransferMode(AudioTrack.MODE_STREAM).build()
        track?.play()
    }

    /** v1.9.0: restart only the mic (used by the service watchdog when the
     * mic loop goes quiet while the session is still running). */
    fun restartMic() { if (running && ready) startMic() }

    @SuppressLint("MissingPermission")
    private fun startMic() {
        micJob?.cancel()
        val gen = ++micGen
        micJob = scope.launch {
            val chunk = IN_RATE / 25 * 2 // 40 ms of 16-bit audio
            // v1.9.0: ALWAYS rebuild the recorder — reusing a dead/error
            // AudioRecord across reconnects was the silent mic killer: its
            // read() returns ERROR_DEAD_OBJECT forever and no audio flows,
            // while the UI still says LISTENING.
            var rec = createRecorder(chunk) ?: run { listener.onError("Microphone permission needed"); return@launch }
            var failures = 0
            val buf = ByteArray(chunk)
            while (isActive && running && gen == micGen) {
                val n = runCatching { rec.read(buf, 0, buf.size) }.getOrDefault(AudioRecord.ERROR_INVALID_OPERATION)
                if (n <= 0) {
                    // ERROR_DEAD_OBJECT / ERROR_INVALID_OPERATION: the mic died
                    // (backgrounded, device revoked it, reconnect raced) — rebuild it.
                    failures++
                    if (failures > 5) { listener.onError("Microphone bondho hoye geche — abar chalu korchi"); break }
                    delay(300)
                    runCatching { rec.stop() }; runCatching { rec.release() }
                    rec = createRecorder(chunk) ?: break
                    failures = 0
                    continue
                }
                failures = 0
                micTickAt = System.currentTimeMillis()
                val level = rms(buf, n)
                // v1.9.10: the mic heard real voice — stamp it even if the
                // socket is dead (the server may never transcribe it).
                if (level > 0.15f) lastMicVoiceAt = System.currentTimeMillis()
                listener.onLevel(level)
                if (!ready || muted) continue
                send(JSONObject().put("realtimeInput", JSONObject().put("audio",
                    JSONObject().put("mimeType", "audio/pcm;rate=$IN_RATE").put("data", Base64.encodeToString(buf, 0, n, Base64.NO_WRAP)))))
            }
            // Only the current generation owns the recorder — an old job that
            // was cancelled mid-read must not release the new one.
            if (gen == micGen) { runCatching { rec.stop() }; runCatching { rec.release() }; if (record === rec) record = null }
        }
    }

    /** Build + start a fresh AudioRecord, or null when it cannot start. */
    private fun createRecorder(chunk: Int): AudioRecord? {
        val min = AudioRecord.getMinBufferSize(IN_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, IN_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, chunk * 4))
        if (r.state != AudioRecord.STATE_INITIALIZED) { runCatching { r.release() }; return null }
        if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(r.audioSessionId)?.enabled = true
        if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(r.audioSessionId)?.enabled = true
        runCatching { r.startRecording() }
        if (r.recordingState != AudioRecord.RECORDSTATE_RECORDING) { runCatching { r.release() }; return null }
        record = r
        micTickAt = System.currentTimeMillis()
        return r
    }

    private fun rms(b: ByteArray, n: Int): Float {
        var sum = 0.0; var i = 0
        while (i + 1 < n) { val s = (b[i].toInt() and 0xff) or (b[i + 1].toInt() shl 8); sum += s.toShort().toDouble() * s.toShort(); i += 2 }
        return (sqrt(sum / (n / 2)) / 6000.0).toFloat().coerceIn(0f, 1f)
    }

    // ------------------------------------------------------------------ screen
    private fun startScreenStream() {
        screenJob?.cancel()
        screenJob = scope.launch {
            while (isActive && running) {
                val jpg = if (ScreenCapture.active) ScreenCapture.latestJpeg(768) else JarvisAccessibilityService.instance?.screenshotJpeg(768)
                if (jpg != null && ready) sendFrame(jpg)
                delay(1500)
            }
        }
    }

    fun setScreenShare(on: Boolean) { Prefs.liveScreenShare = on; if (on && ready) startScreenStream() else screenJob?.cancel() }

    private fun sendFrame(jpg: ByteArray) {
        send(JSONObject().put("realtimeInput", JSONObject().put("video",
            JSONObject().put("mimeType", "image/jpeg").put("data", Base64.encodeToString(jpg, Base64.NO_WRAP)))))
    }
}
