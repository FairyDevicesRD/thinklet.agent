package ai.fd.thinklet.app.agent.data.camera.recording

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.os.Bundle
import android.util.Log
import android.util.Size
import android.view.Surface

/** 符号化された1フレーム(または1サンプル)。時刻は、マイクロ秒。 */
class EncodedSample(val data: ByteArray, val ptsUs: Long, val keyFrame: Boolean)

/** 符号化された映像の出力先(録画のあいだだけ付く)。 */
interface VideoSink {
    fun onVideoFormat(format: MediaFormat)

    fun onVideo(sample: EncodedSample)
}

/**
 * H.264(Baseline、既存の録画と同じ)のエンコーダー。入力は Surface(CameraX の `Preview` の出力を渡す)。
 * カメラをバインドしているあいだ、動かしっぱなしにして、録画していないあいだは、出力を捨てる (消費者のいない Surface によるバッファ詰まりを避ける)。録画の開始で `sink`
 * を付け、同期フレームを要求する。
 */
class VideoEncoder(val size: Size) {
    private val codec: MediaCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC)
    val inputSurface: Surface
    @Volatile private var sink: VideoSink? = null
    @Volatile private var outputFormat: MediaFormat? = null
    @Volatile private var running = true
    private val thread: Thread

    init {
        val format =
            MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, size.width, size.height)
                .apply {
                    setInteger(
                        MediaFormat.KEY_COLOR_FORMAT,
                        MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface,
                    )
                    setInteger(MediaFormat.KEY_BIT_RATE, BIT_RATE)
                    setInteger(MediaFormat.KEY_FRAME_RATE, FRAME_RATE)
                    setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, I_FRAME_INTERVAL_SECONDS)
                }
        codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        inputSurface = codec.createInputSurface()
        codec.start()
        thread = Thread(::drain, "agent-video-encoder").also { it.start() }
        Log.i(TAG, "video encoder started ${size.width}x${size.height}")
    }

    /** 録画の開始。同期フレームを要求し、最初のキーフレームから、`sink` に渡す(`sink` の側で、キーフレームを待つ)。 */
    fun attach(sink: VideoSink) {
        this.sink = sink
        outputFormat?.let(sink::onVideoFormat)
        runCatching {
                codec.setParameters(
                    Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) }
                )
            }
            .onFailure { Log.w(TAG, "sync frame request failed: ${it.javaClass.simpleName}") }
    }

    fun detach() {
        sink = null
    }

    fun release() {
        if (!running) return
        running = false
        sink = null
        thread.join(JOIN_TIMEOUT_MS)
        runCatching { codec.stop() }
        runCatching { codec.release() }
        runCatching { inputSurface.release() }
        Log.i(TAG, "video encoder released")
    }

    private fun drain() {
        val info = MediaCodec.BufferInfo()
        var frames = 0L
        try {
            while (running) {
                val index = codec.dequeueOutputBuffer(info, DEQUEUE_TIMEOUT_US)
                when {
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED -> {
                        val format = codec.outputFormat
                        outputFormat = format
                        sink?.onVideoFormat(format)
                    }
                    index >= 0 -> {
                        val buffer = codec.getOutputBuffer(index)
                        val isConfig = info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0
                        if (buffer != null && info.size > 0 && !isConfig) {
                            if (frames == 0L)
                                Log.i(
                                    TAG,
                                    "first video frame pts=${info.presentationTimeUs}us boottime=${android.os.SystemClock.elapsedRealtimeNanos() / 1000}us monotonic=${System.nanoTime() / 1000}us",
                                )
                            frames++
                            val current = sink
                            if (current != null) {
                                buffer.position(info.offset)
                                buffer.limit(info.offset + info.size)
                                val bytes = ByteArray(info.size).also { buffer.get(it) }
                                current.onVideo(
                                    EncodedSample(
                                        bytes,
                                        info.presentationTimeUs,
                                        info.flags and MediaCodec.BUFFER_FLAG_KEY_FRAME != 0,
                                    )
                                )
                            }
                        }
                        codec.releaseOutputBuffer(index, false)
                    }
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "video encoder stopped: ${e.javaClass.simpleName}")
        }
        Log.i(TAG, "video encoder frames=$frames")
    }

    companion object {
        private const val TAG = "AgentVideoEnc"
        /** 既存の録画(CameraX の SD)と同じ。 */
        const val BIT_RATE = 2_000_000
        const val FRAME_RATE = 30
        const val I_FRAME_INTERVAL_SECONDS = 1
        private const val DEQUEUE_TIMEOUT_US = 10_000L
        private const val JOIN_TIMEOUT_MS = 1_000L
    }
}
