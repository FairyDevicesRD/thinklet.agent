package ai.fd.thinklet.app.agent.data.audio

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.util.Log
import java.util.concurrent.LinkedBlockingQueue

/**
 * `AudioTrack`(24kHz / mono / PCM16、ストリームモード)。用途は `USAGE_VOICE_COMMUNICATION`。
 * 書き込みは専用のスレッドで行う(呼び出し側をブロックしない)。`flush()` で、再生キューを即座に破棄する。
 */
class AudioTrackPlayback : AudioPlayback {
    private class Chunk(val generation: Int, val pcm: ByteArray)

    private val queue = LinkedBlockingQueue<Chunk>()
    private var track: AudioTrack? = null
    private var thread: Thread? = null

    /** `flush()` のたびに進める。取り出し済みで、書き込み途中のチャンクも、世代が違えば捨てる。 */
    @Volatile private var generation = 0

    /**
     * 世代の確認と `AudioTrack.write` を、`flush` の `pause`・`flush`・`play` と同じロックで行う。 そうしないと、確認の直後に `flush`
     * が終わり、そのあとの `write` が、古い音を再生バッファに入れる(割り込み後に、古い発話が再開する)。
     */
    private val trackLock = Any()

    @Synchronized
    override fun write(pcm: ByteArray) {
        ensureStarted()
        queue.add(Chunk(generation, pcm))
    }

    @Synchronized
    override fun flush() {
        synchronized(trackLock) {
            generation++
            queue.clear()
            track?.let {
                runCatching {
                    it.pause()
                    it.flush()
                    it.play()
                }
            }
        }
    }

    @Synchronized
    override fun release() {
        generation++
        queue.clear()
        thread?.interrupt()
        thread = null
        synchronized(trackLock) {
            track?.let {
                runCatching { it.stop() }
                it.release()
            }
            track = null
        }
    }

    private fun ensureStarted() {
        if (track != null) return
        val minBuffer =
            AudioTrack.getMinBufferSize(
                SAMPLE_RATE,
                AudioFormat.CHANNEL_OUT_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
            )
        val created =
            AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setSampleRate(SAMPLE_RATE)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build()
                )
                .setBufferSizeInBytes(minBuffer * 2)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build()
        created.play()
        track = created
        thread = Thread({ writeLoop(created) }, "agent-playback").also { it.start() }
        Log.i(TAG, "playback start")
    }

    private fun writeLoop(target: AudioTrack) {
        try {
            while (true) {
                val chunk = queue.take()
                var offset = 0
                while (offset < chunk.pcm.size) {
                    // ロックの中では、ブロックしない書き込みだけをする(`flush` を待たせない)。入りきらなければ、待って、世代を見直す
                    val written =
                        synchronized(trackLock) {
                            if (chunk.generation != generation) return@synchronized -1
                            target.write(
                                chunk.pcm,
                                offset,
                                chunk.pcm.size - offset,
                                AudioTrack.WRITE_NON_BLOCKING,
                            )
                        }
                    if (written < 0) break
                    if (written == 0) Thread.sleep(FULL_BUFFER_WAIT_MS) else offset += written
                }
            }
        } catch (_: InterruptedException) {
            // release()
        }
    }

    private companion object {
        const val TAG = "AgentPlayback"
        const val SAMPLE_RATE = 24_000
        const val FULL_BUFFER_WAIT_MS = 5L
    }
}
