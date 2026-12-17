package ai.fd.thinklet.app.agent.data.camera.recording

import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.MediaFormat
import android.util.Log

/** 符号化された音声の出力先(録画のあいだだけ使う)。 */
interface AudioSink {
    fun onAudioFormat(format: MediaFormat)

    fun onAudio(sample: EncodedSample)
}

/**
 * AAC-LC のエンコーダー(16kHz / モノ / 64kbps)。会話のマイクと共有した PCM(`SharedMicSource` の分け取り)を、
 * 取り込んだ時刻つきで受け、符号化したサンプルを、同じ時刻の基準で `sink` に渡す。
 * 入力の口が空いていないとき(符号化が追いつかないとき)は、そのフレームを捨てる(マイクのスレッドを止めない)。
 */
class AudioEncoder(private val sink: AudioSink) {
    private val codec: MediaCodec = MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_AUDIO_AAC)
    @Volatile private var running = true
    private val thread: Thread
    private var dropped = 0

    init {
        val format =
            MediaFormat.createAudioFormat(MediaFormat.MIMETYPE_AUDIO_AAC, SAMPLE_RATE, CHANNELS)
                .apply {
                    setInteger(
                        MediaFormat.KEY_AAC_PROFILE,
                        MediaCodecInfo.CodecProfileLevel.AACObjectLC,
                    )
                    setInteger(MediaFormat.KEY_BIT_RATE, BIT_RATE)
                    setInteger(MediaFormat.KEY_MAX_INPUT_SIZE, MAX_INPUT_BYTES)
                }
        codec.configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
        codec.start()
        thread = Thread(::drain, "agent-audio-encoder").also { it.start() }
        Log.i(TAG, "audio encoder started")
    }

    /** マイクのスレッドから呼ぶ。`captureTimeUs` は、このフレームの最初のサンプルを取り込んだ時刻。 */
    fun queue(pcm: ByteArray, captureTimeUs: Long) {
        if (!running) return
        try {
            val index = codec.dequeueInputBuffer(INPUT_TIMEOUT_US)
            if (index < 0) {
                if (++dropped == 1) Log.w(TAG, "audio frame dropped (encoder is behind)")
                return
            }
            val buffer = codec.getInputBuffer(index) ?: return
            buffer.clear()
            buffer.put(pcm, 0, minOf(pcm.size, buffer.capacity()))
            codec.queueInputBuffer(index, 0, minOf(pcm.size, buffer.capacity()), captureTimeUs, 0)
        } catch (e: Exception) {
            Log.w(TAG, "audio frame dropped: ${e.javaClass.simpleName}")
        }
    }

    /** 残りを符号化し切って、止める。 */
    fun stop() {
        if (!running) return
        try {
            val index = codec.dequeueInputBuffer(INPUT_TIMEOUT_US)
            if (index >= 0)
                codec.queueInputBuffer(index, 0, 0, 0L, MediaCodec.BUFFER_FLAG_END_OF_STREAM)
        } catch (e: Exception) {
            Log.w(TAG, "audio end-of-stream failed: ${e.javaClass.simpleName}")
        }
        thread.join(JOIN_TIMEOUT_MS) // 出力の末尾(EOS)を受けて、取り出しが終わる
        running = false
        runCatching { codec.stop() }
        runCatching { codec.release() }
        Log.i(TAG, "audio encoder released (dropped=$dropped)")
    }

    private fun drain() {
        val info = MediaCodec.BufferInfo()
        try {
            while (running) {
                val index = codec.dequeueOutputBuffer(info, DEQUEUE_TIMEOUT_US)
                when {
                    index == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED ->
                        sink.onAudioFormat(codec.outputFormat)
                    index >= 0 -> {
                        val buffer = codec.getOutputBuffer(index)
                        val isConfig = info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0
                        if (buffer != null && info.size > 0 && !isConfig) {
                            buffer.position(info.offset)
                            buffer.limit(info.offset + info.size)
                            val bytes = ByteArray(info.size).also { buffer.get(it) }
                            sink.onAudio(
                                EncodedSample(bytes, info.presentationTimeUs, keyFrame = true)
                            )
                        }
                        codec.releaseOutputBuffer(index, false)
                        if (info.flags and MediaCodec.BUFFER_FLAG_END_OF_STREAM != 0) return
                    }
                }
            }
        } catch (e: Exception) {
            Log.w(TAG, "audio encoder stopped: ${e.javaClass.simpleName}")
        }
    }

    companion object {
        private const val TAG = "AgentAudioEnc"
        const val SAMPLE_RATE = 16_000
        private const val CHANNELS = 1
        private const val BIT_RATE = 64_000
        private const val MAX_INPUT_BYTES = 16_384
        private const val INPUT_TIMEOUT_US = 5_000L
        private const val DEQUEUE_TIMEOUT_US = 10_000L
        private const val JOIN_TIMEOUT_MS = 1_500L
    }
}
