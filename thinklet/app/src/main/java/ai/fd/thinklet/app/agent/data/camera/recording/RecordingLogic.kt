package ai.fd.thinklet.app.agent.data.camera.recording

/**
 * 録画の時刻の合わせ方。映像のフレームも、音声のサンプルも、同じ時計(`CLOCK_BOOTTIME`、マイクロ秒)の時刻で届く。 録画の 0
 * 秒は、最初に書く映像のキーフレームの時刻。それより前の音声は捨て、あとの音声は、同じ時計で並べる。 映像と音声は、別のスレッドから呼ばれる。
 */
class RecordingTimeline {
    @Volatile private var originUs: Long? = null

    /** 映像のフレームの、録画の中の時刻。最初のキーフレームより前のフレームは null(書かない)。 */
    fun videoTime(ptsUs: Long, keyFrame: Boolean): Long? {
        val origin = originUs ?: if (keyFrame) ptsUs.also { originUs = it } else return null
        return maxOf(0L, ptsUs - origin)
    }

    /** 音声のサンプルの、録画の中の時刻。映像の 0 秒が決まる前、または、それより前のサンプルは null(捨てる)。 */
    fun audioTime(ptsUs: Long): Long? {
        val origin = originUs ?: return null
        return if (ptsUs < origin) null else ptsUs - origin
    }
}

/** トラックごとの時刻を、戻らないようにする(`MediaMuxer` は、時刻が戻るサンプルを嫌う)。 */
class MonotonicTrack {
    private var last = Long.MIN_VALUE

    fun next(ptsUs: Long): Long {
        if (ptsUs > last) last = ptsUs
        return last
    }
}

/** 録画の上限(止め忘れ、接続断のあいだに、端末の容量を使い切らない)。 */
class RecordingLimits(private val maxDurationUs: Long, private val maxBytes: Long) {
    fun exceeded(timeUs: Long, bytesSoFar: Long): Boolean =
        timeUs >= maxDurationUs || bytesSoFar >= maxBytes
}

/**
 * 書き始めの待ち合わせ。`MediaMuxer` は、映像と音声のフォーマットが揃うまで `start` できない。それまでに届いたサンプルを、 ためておき、`open`
 * で、届いた順に書き出す。`close` のあとは、捨てる。ためる数に上限があり、超えたら、古いほうを捨てる。
 */
class MuxerGate<T>(
    private val maxPending: Int = DEFAULT_MAX_PENDING,
    private val emit: (T) -> Unit,
) {
    private val pending = ArrayDeque<T>()
    private var opened = false
    private var closed = false

    @Synchronized
    fun offer(item: T) {
        if (closed) return
        if (opened) {
            emit(item)
            return
        }
        pending.addLast(item)
        while (pending.size > maxPending) pending.removeFirst()
    }

    @Synchronized
    fun open() {
        if (opened || closed) return
        opened = true
        while (pending.isNotEmpty()) emit(pending.removeFirst())
    }

    @Synchronized
    fun close() {
        closed = true
        pending.clear()
    }

    private companion object {
        const val DEFAULT_MAX_PENDING = 512
    }
}

/** PCM16(リトルエンディアン)の音量を、整数の倍率で上げる。範囲を超えたら頭打ち。元の配列は変えない。 */
object PcmGain {
    fun apply(pcm: ByteArray, gain: Int): ByteArray {
        val out = pcm.copyOf()
        var i = 0
        while (i + 1 < out.size) {
            val sample = (out[i].toInt() and 0xFF) or (out[i + 1].toInt() shl 8) // 符号つき 16 ビット
            val amplified =
                (sample * gain).coerceIn(Short.MIN_VALUE.toInt(), Short.MAX_VALUE.toInt())
            out[i] = (amplified and 0xFF).toByte()
            out[i + 1] = ((amplified shr 8) and 0xFF).toByte()
            i += 2
        }
        return out
    }
}
