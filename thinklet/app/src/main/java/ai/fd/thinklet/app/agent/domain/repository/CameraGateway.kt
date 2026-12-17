package ai.fd.thinklet.app.agent.domain.repository

data class SavedFile(val path: String, val bytes: Long)

/** `audio`: 録画に音声が入る(マイクを取れた)。 */
data class RecordingStart(val path: String, val audio: Boolean)

/** `audio`: ファイルに音声のトラックを書いた。 */
data class RecordingResult(
    val path: String,
    val durationMs: Long,
    val bytes: Long,
    val audio: Boolean = false,
)

/** カメラの操作。実装は、サービスのライフサイクルに結びつけた CameraX(`data/camera`)。失敗は例外で表す。 */
interface CameraGateway {
    /** 高解像度の JPEG を1枚撮る(長辺は `hello.ack.video.snapshot_max_edge` 以下)。 */
    suspend fun takeSnapshot(): ByteArray

    /** 写真を撮って、端末に保存する。 */
    suspend fun takePhoto(): SavedFile

    /** 録画(映像と、マイクの音声)を始めて、保存先を返す。すでに録画中なら例外。 */
    suspend fun startRecording(): RecordingStart

    /** 録画を止める。録画中でなければ例外。 */
    suspend fun stopRecording(): RecordingResult
}

/** スナップショットを、バイナリフレーム `0x04` で送る。送れたら true(未接続なら false)。 */
fun interface SnapshotSender {
    fun sendSnapshot(jpeg: ByteArray): Boolean
}
