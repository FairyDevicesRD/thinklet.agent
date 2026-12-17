package ai.fd.thinklet.app.agent.data.ws

import android.util.Log
import java.util.UUID
import kotlin.coroutines.coroutineContext
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString

data class ConnectionConfig(val url: String, val deviceId: String, val deviceToken: String)

sealed interface ConnectionEvent {
    /** `hello.ack` を受けた(= Standby になれる)。 */
    data class Ready(val ack: ServerMessage.HelloAck) : ConnectionEvent

    data class Message(val message: ServerMessage) : ConnectionEvent

    /** エージェントの発話音声(`0x02` のペイロード)。 */
    class AgentAudio(val pcm: ByteArray) : ConnectionEvent

    /** 接続が切れた(または、接続できなかった)。`authFailed` は、認証の失敗(HTTP 401 / close 4001)。 */
    data class Lost(
        val code: Int?,
        val reason: String?,
        val authFailed: Boolean,
        /** この接続で、`hello.ack` まで受けていた(= 接続できていたのに切れた)。false なら、接続できなかった。 */
        val wasReady: Boolean = true,
    ) : ConnectionEvent
}

/**
 * サーバーとの WebSocket(常時接続)。切れたら、指数バックオフで再接続する(`protocol/01-protocol.md` §1)。 接続のたびに、最初に `hello`
 * を送る。送信は OkHttp の1本のキューに直列化される(順序が保たれる)。 ログに、音声・映像の内容は出さない。
 */
class AgentWebSocketClient(
    private val okHttpClient: OkHttpClient,
    /** 接続のたびに読む(設定ファイルの変更を、次の接続に反映する)。 */
    private val config: () -> ConnectionConfig,
    /** `hello` を、この接続の設定(`Device-Id` ヘッダと同じもの)から作る。`device.id` が、ヘッダと一致するように。 */
    private val helloProvider: (ConnectionConfig) -> String,
    private val backoff: ReconnectBackoff = ReconnectBackoff(),
) : AgentConnection {
    private val eventChannel = Channel<ConnectionEvent>(Channel.UNLIMITED)
    override val events: Flow<ConnectionEvent> = eventChannel.receiveAsFlow()

    private val clientId = UUID.randomUUID().toString()

    @Volatile private var socket: WebSocket? = null

    /** いま試している WebSocket。`socket` は `onOpen` で入るので、確立する前(TCP 接続、Upgrade の応答待ち)は、こちらで切る。 */
    @Volatile private var attempt: WebSocket? = null

    @Volatile private var stopped = true

    /** いまの接続の試行で、`hello.ack` を受けたか。 */
    @Volatile private var attemptReady = false
    private var job: Job? = null

    override fun start(scope: CoroutineScope) {
        stop()
        stopped = false
        job = scope.launch { connectionLoop() }
    }

    override fun stop() {
        stopped = true
        job?.cancel()
        job = null
        socket?.close(NORMAL_CLOSURE, "client stop")
        socket = null
        attempt?.cancel()
        attempt = null
    }

    override fun reconnect() {
        backoff.reset()
        // close のハンドシェイクを待たず、すぐ切る(上流だけ切れていると、ハンドシェイクが終わらず、新しい設定に移れない)
        socket?.cancel()
        attempt?.cancel() // 確立する前の試行(旧サーバーが Upgrade に答えないとき)も、待たずに切る
    }

    override fun sendText(text: String): Boolean = socket?.send(text) ?: false

    /** マイク音声(`0x01`)。捨てない。 */
    override fun sendMicAudio(pcm: ByteArray): Boolean = sendBinary(BinaryFrames.micAudio(pcm))

    /** 映像ストリームの1フレーム(`0x03`)。送信バッファが詰まっていたら、捨てる(false)。 */
    override fun sendVideoFrame(jpeg: ByteArray): Boolean {
        val current = socket ?: return false
        if (current.queueSize() > MAX_VIDEO_QUEUE_BYTES) return false
        return current.send(BinaryFrames.videoFrame(jpeg).toByteString())
    }

    /** スナップショット(`0x04`)。 */
    override fun sendSnapshot(jpeg: ByteArray): Boolean = sendBinary(BinaryFrames.snapshot(jpeg))

    private fun sendBinary(frame: ByteArray): Boolean = socket?.send(frame.toByteString()) ?: false

    private suspend fun connectionLoop() {
        while (coroutineContext.isActive && !stopped) {
            val closed = CompletableDeferred<ConnectionEvent.Lost>()
            attemptReady = false
            val current = config()
            val request =
                try {
                    Request.Builder()
                        .url(current.url)
                        .header("Authorization", "Bearer ${current.deviceToken}")
                        .header("Device-Id", current.deviceId)
                        .header("Protocol-Version", ClientMessages.PROTOCOL_VERSION.toString())
                        .header("Client-Id", clientId)
                        .build()
                } catch (e: IllegalArgumentException) {
                    // 使えない設定(不正な URL、ヘッダに入れられない文字)。落ちずに、接続できなかったものとして扱い、設定が直るのを待つ
                    Log.e(TAG, "invalid connection config (url or header): ${e.message}")
                    eventChannel.trySend(
                        ConnectionEvent.Lost(
                            code = null,
                            reason = "invalid config",
                            authFailed = false,
                            wasReady = false,
                        )
                    )
                    val wait = backoff.nextDelayMs()
                    delay(wait)
                    continue
                }
            Log.i(TAG, "connecting url=${current.url} device=${current.deviceId}")
            val webSocket = okHttpClient.newWebSocket(request, Listener(closed, current))
            attempt = webSocket
            try {
                val lost = closed.await()
                socket = null
                if (!stopped) eventChannel.trySend(lost)
            } finally {
                webSocket.cancel()
                socket = null
                attempt = null
            }
            if (stopped) break
            val wait = backoff.nextDelayMs()
            Log.i(TAG, "reconnect in ${wait}ms")
            delay(wait)
        }
    }

    private inner class Listener(
        private val closed: CompletableDeferred<ConnectionEvent.Lost>,
        private val attemptConfig: ConnectionConfig,
    ) : WebSocketListener() {
        override fun onOpen(webSocket: WebSocket, response: Response) {
            // hello を、他の何よりも先に送る
            webSocket.send(helloProvider(attemptConfig))
            socket = webSocket
        }

        override fun onMessage(webSocket: WebSocket, text: String) {
            val message =
                try {
                    ServerMessageParser.parse(text)
                } catch (e: ProtocolException) {
                    Log.w(TAG, "ignore invalid message: ${e.message}")
                    return
                }
            when (message) {
                is ServerMessage.HelloAck -> {
                    attemptReady = true
                    backoff.reset()
                    Log.i(TAG, "ready session_id=${message.sessionId}")
                    eventChannel.trySend(ConnectionEvent.Ready(message))
                }
                is ServerMessage.Unknown -> Log.w(TAG, "ignore unknown type: ${message.type}")
                else -> eventChannel.trySend(ConnectionEvent.Message(message))
            }
        }

        override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
            val pcm = BinaryFrames.parseAgentAudio(bytes.toByteArray()) ?: return
            eventChannel.trySend(ConnectionEvent.AgentAudio(pcm))
        }

        override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
            webSocket.close(code, reason)
        }

        override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
            Log.i(TAG, "closed code=$code reason=$reason")
            closed.complete(
                ConnectionEvent.Lost(
                    code,
                    reason,
                    authFailed = code == CLOSE_AUTH_FAILED,
                    wasReady = attemptReady,
                )
            )
        }

        override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
            val httpCode = response?.code
            Log.w(TAG, "failure http=$httpCode error=${t.javaClass.simpleName}: ${t.message}")
            closed.complete(
                ConnectionEvent.Lost(
                    httpCode,
                    t.message,
                    authFailed = httpCode == HTTP_UNAUTHORIZED,
                    wasReady = attemptReady,
                )
            )
        }
    }

    private companion object {
        const val TAG = "AgentWebSocket"
        const val NORMAL_CLOSURE = 1000
        const val CLOSE_AUTH_FAILED = 4001
        const val HTTP_UNAUTHORIZED = 401
        const val MAX_VIDEO_QUEUE_BYTES = 512L * 1024
    }
}
