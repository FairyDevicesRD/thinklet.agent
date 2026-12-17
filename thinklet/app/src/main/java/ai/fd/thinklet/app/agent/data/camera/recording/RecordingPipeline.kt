package ai.fd.thinklet.app.agent.data.camera.recording

import ai.fd.thinklet.app.agent.data.audio.RecordingMic
import android.media.MediaCodec
import android.media.MediaFormat
import android.media.MediaMuxer
import android.os.SystemClock
import android.util.Log
import java.io.File
import java.nio.ByteBuffer

/** 録画が、停止の操作以外で終わった理由。 */
enum class RecordingEnd {
    LimitReached,
    WriteFailed,
}

class RecordingStats(val durationMs: Long, val bytes: Long, val audio: Boolean)

/**
 * 1 回の録画。動かしっぱなしの映像エンコーダーの出力と、会話と共有しているマイクの PCM(AAC に符号化)を、 同じ時計(`CLOCK_BOOTTIME`)の時刻で、1 つの
 * mp4(`MediaMuxer`)に、直接書く。後から合成しない。 録画の 0 秒は、最初に書く映像のキーフレーム。映像の向きは `rotationDegrees`。
 *
 * 書き込みは、1 つのロック(`lock`)の下で行う(映像と音声は、別のスレッドから届く。`MuxerGate` は、いつも `lock` の中で呼ぶ)。`MediaMuxer`
 * は、映像と音声のフォーマットが 揃ってから開始する。音声のフォーマットが来なければ(マイクが取れない、データが来ない)、映像だけで始める。
 */
class RecordingPipeline(
    private val file: File,
    private val videoEncoder: VideoEncoder,
    private val rotationDegrees: Int,
    private val mic: RecordingMic?,
    private val limits: RecordingLimits,
    private val onEnded: (RecordingEnd) -> Unit,
) : VideoSink, AudioSink {
    private val lock = Any()
    private val muxer = MediaMuxer(file.path, MediaMuxer.OutputFormat.MUXER_OUTPUT_MPEG_4)
    private val timeline = RecordingTimeline()
    private val videoTrackClock = MonotonicTrack()
    private val audioTrackClock = MonotonicTrack()
    private val gate = MuxerGate<Written> { write(it) }
    private var videoTrack = -1
    private var audioTrack = -1
    private var audioEncoder: AudioEncoder? = null
    private var tapStarted = false
    private var muxerStarted = false
    private var finished = false
    private var bytes = 0L
    private var lastVideoTimeUs = 0L
    private var audioSamples = 0L
    private var videoSamples = 0L
    private var audioSampleSeen = false
    private var startedAtMs = 0L
    private var endedReported = false

    private class Written(val track: Int, val timeUs: Long, val sample: EncodedSample)

    /** 録画を始める。マイクを取れたら true(音声が入る)。 */
    fun start(): Boolean =
        try {
            startInternal()
        } catch (e: Exception) {
            // 始められなかった: マイクとエンコーダーとファイルを手放す
            if (tapStarted) mic?.stopTap()
            audioEncoder?.stop()
            videoEncoder.detach()
            runCatching { muxer.release() }
            throw e
        }

    private fun startInternal(): Boolean {
        muxer.setOrientationHint(rotationDegrees)
        startedAtMs = SystemClock.elapsedRealtime()
        if (mic != null) {
            val encoder = AudioEncoder(this)
            tapStarted =
                mic.startTap(
                    onFrame = { pcm, captureTimeUs ->
                        encoder.queue(PcmGain.apply(pcm, AUDIO_GAIN), captureTimeUs)
                    },
                    onError = {
                        Log.w(TAG, "microphone stopped; the recording continues without audio")
                    },
                )
            if (tapStarted) audioEncoder = encoder else encoder.stop()
        }
        if (!tapStarted) synchronized(lock) { startMuxerIfReady(audioExpected = false) }
        videoEncoder.attach(this)
        Log.i(TAG, "recording started: ${file.name} audio=$tapStarted rotation=$rotationDegrees")
        return tapStarted
    }

    /** 停止の操作、または、上限で呼ぶ。残りを書き切って、ファイルを閉じる。 */
    fun stop(): RecordingStats {
        videoEncoder.detach()
        if (tapStarted) mic?.stopTap()
        audioEncoder?.stop() // 符号化の残りを、`onAudio` で受け切る
        synchronized(lock) {
            // 音声を待ったまま止まったとき、ためた映像を捨てない。先に muxer を始めて書き出してから、閉じる
            // (`finished` を立てたあとは、`startMuxerIfReady` も `write` も何もしない)
            if (!muxerStarted) startMuxerIfReady(audioExpected = false)
            gate.close()
            finished = true
            try {
                if (muxerStarted && videoSamples > 0) muxer.stop()
            } catch (e: Exception) {
                Log.w(TAG, "muxer stop failed: ${e.javaClass.simpleName}")
                throw IllegalStateException("recording could not be finalized")
            } finally {
                runCatching { muxer.release() }
            }
            if (videoSamples == 0L) throw IllegalStateException("recording has no video frames")
        }
        val durationMs = lastVideoTimeUs / 1000
        Log.i(
            TAG,
            "recording stopped: ${file.name} ${durationMs}ms bytes=$bytes audioSamples=$audioSamples",
        )
        return RecordingStats(durationMs, bytes, audio = audioSamples > 0)
    }

    override fun onVideoFormat(format: MediaFormat) {
        synchronized(lock) {
            if (videoTrack >= 0 || finished) return
            videoTrack = muxer.addTrack(format)
            startMuxerIfReady(audioExpected = tapStarted)
        }
    }

    override fun onAudioFormat(format: MediaFormat) {
        synchronized(lock) {
            if (audioTrack >= 0 || finished || muxerStarted) return // 映像だけで始めたあとの、遅れた音声は付けない
            audioTrack = muxer.addTrack(format)
            startMuxerIfReady(audioExpected = tapStarted)
        }
    }

    override fun onVideo(sample: EncodedSample) {
        val timeUs = timeline.videoTime(sample.ptsUs, sample.keyFrame) ?: return
        synchronized(lock) { gate.offer(Written(VIDEO, videoTrackClock.next(timeUs), sample)) }
        // 音声のフォーマットが、いつまでも来ないときは、映像だけで始める
        if (
            tapStarted &&
                !muxerStarted &&
                SystemClock.elapsedRealtime() - startedAtMs > AUDIO_FORMAT_WAIT_MS
        ) {
            synchronized(lock) { startMuxerIfReady(audioExpected = false) }
        }
    }

    override fun onAudio(sample: EncodedSample) {
        val timeUs = timeline.audioTime(sample.ptsUs - AUDIO_DELAY_COMPENSATION_US) ?: return
        synchronized(lock) {
            gate.offer(Written(AUDIO, audioTrackClock.next(timeUs), sample))
            // 書けるサンプルが 1 つも無い音声トラックがあると、`MediaMuxer.stop()` が失敗する(映像ごと失う)。最初のサンプルが来てから始める
            audioSampleSeen = true
            startMuxerIfReady(audioExpected = tapStarted)
        }
    }

    /** `lock` の中で呼ぶ。必要なトラックが揃ったら、muxer を始めて、ためたサンプルを書く。 */
    private fun startMuxerIfReady(audioExpected: Boolean) {
        if (muxerStarted || finished || videoTrack < 0) return
        if (audioExpected && (audioTrack < 0 || !audioSampleSeen)) return
        muxer.start()
        muxerStarted = true
        gate.open()
    }

    private fun write(item: Written) {
        synchronized(lock) {
            if (finished || !muxerStarted) return
            val track = if (item.track == VIDEO) videoTrack else audioTrack
            if (track < 0) return // 音声を待たずに始めたあとの、音声のサンプル
            val info =
                MediaCodec.BufferInfo().apply {
                    set(
                        0,
                        item.sample.data.size,
                        item.timeUs,
                        if (item.sample.keyFrame) MediaCodec.BUFFER_FLAG_KEY_FRAME else 0,
                    )
                }
            try {
                muxer.writeSampleData(track, ByteBuffer.wrap(item.sample.data), info)
            } catch (e: Exception) {
                Log.w(TAG, "write failed: ${e.javaClass.simpleName}")
                reportEnd(RecordingEnd.WriteFailed)
                return
            }
            bytes += item.sample.data.size
            if (item.track == VIDEO) {
                lastVideoTimeUs = item.timeUs
                videoSamples++
            } else {
                audioSamples++
            }
            if (limits.exceeded(lastVideoTimeUs, bytes)) reportEnd(RecordingEnd.LimitReached)
        }
    }

    /** 上限・書き込みの失敗。書き込みのスレッドからは、後始末を、別のスレッドに任せる(`onEnded` は 1 回だけ)。 */
    private fun reportEnd(reason: RecordingEnd) {
        if (endedReported) return
        endedReported = true
        Thread { onEnded(reason) }.start()
    }

    private companion object {
        const val TAG = "AgentRecording"
        const val VIDEO = 0
        const val AUDIO = 1
        const val AUDIO_FORMAT_WAIT_MS = 1_500L

        /**
         * 会話用のマイク(`VOICE_COMMUNICATION` + AEC・NS)は、小さい(CameraX の通常のマイクより約 18dB 小さい)ので、録画の音声だけ、上げる。
         */
        const val AUDIO_GAIN = 4

        /** マイクの取り込みの時刻と、映像のカメラの時刻の、固定の遅れの差(実機で測って決める。0 は、補正なし)。 */
        const val AUDIO_DELAY_COMPENSATION_US = 0L
    }
}
