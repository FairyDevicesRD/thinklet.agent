package ai.fd.thinklet.app.agent.data.ws

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.Flow

/** サーバーとの常時接続。`AgentWebSocketClient` が実装する(テストでは偽物に差し替える)。 */
interface AgentConnection {
    val events: Flow<ConnectionEvent>

    fun start(scope: CoroutineScope)

    fun stop()

    /** 設定が変わった。いまの接続を切って、新しい設定で、つなぎ直す。 */
    fun reconnect()

    fun sendText(text: String): Boolean

    fun sendMicAudio(pcm: ByteArray): Boolean

    /** 映像ストリームの1フレーム(`0x03`)。送信バッファが詰まっていたら、捨てる(false)。 */
    fun sendVideoFrame(jpeg: ByteArray): Boolean

    /** スナップショット(`0x04`)。 */
    fun sendSnapshot(jpeg: ByteArray): Boolean
}
