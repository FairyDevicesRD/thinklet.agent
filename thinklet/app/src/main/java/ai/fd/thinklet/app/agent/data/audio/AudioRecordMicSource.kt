package ai.fd.thinklet.app.agent.data.audio

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTimestamp
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.SystemClock
import android.util.Log
import androidx.core.content.ContextCompat

/**
 * `AudioRecord`(16kHz / mono / PCM16)。ソースは `VOICE_COMMUNICATION` で、AEC と NS を有効にする (実機で
 * 確認した設定。通話モード `MODE_IN_COMMUNICATION` と組み合わせる)。40ms(1280バイト)ごとに渡す。 音声の内容は、ログに出さない。
 */
class AudioRecordMicSource(private val context: Context) : TimedMicSource {
    private var record: AudioRecord? = null
    private var aec: AcousticEchoCanceler? = null
    private var noiseSuppressor: NoiseSuppressor? = null
    private var thread: Thread? = null

    @Volatile private var running = false
    private val audioTimestamp = AudioTimestamp()

    override fun start(onFrame: (ByteArray) -> Unit, onError: () -> Unit): Boolean =
        startTimed({ pcm, _ -> onFrame(pcm) }, onError)

    override fun startTimed(onFrame: (ByteArray, Long) -> Unit, onError: () -> Unit): Boolean {
        if (running) return true
        if (
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) !=
                PackageManager.PERMISSION_GRANTED
        ) {
            Log.e(TAG, "RECORD_AUDIO is not granted (adb shell pm grant ...)")
            return false
        }
        val minBuffer =
            AudioRecord.getMinBufferSize(
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
            )
        val created =
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                maxOf(minBuffer, FRAME_BYTES * BUFFER_FRAMES), // 約 1 秒(符号化や送信で読み取りが遅れても、取りこぼさない)
            )
        if (created.state != AudioRecord.STATE_INITIALIZED) {
            Log.e(TAG, "AudioRecord was not initialized")
            created.release()
            return false
        }
        if (AcousticEchoCanceler.isAvailable())
            aec = AcousticEchoCanceler.create(created.audioSessionId)?.also { it.enabled = true }
        if (NoiseSuppressor.isAvailable())
            noiseSuppressor =
                NoiseSuppressor.create(created.audioSessionId)?.also { it.enabled = true }
        Log.i(TAG, "capture start aec=${aec != null} ns=${noiseSuppressor != null}")
        record = created
        created.startRecording()
        if (created.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
            Log.e(TAG, "AudioRecord did not start recording (microphone in use?)")
            aec?.release()
            noiseSuppressor?.release()
            aec = null
            noiseSuppressor = null
            created.release()
            record = null
            return false
        }
        running = true
        thread = Thread({ readLoop(created, onFrame, onError) }, "agent-mic").also { it.start() }
        return true
    }

    private fun readLoop(
        source: AudioRecord,
        onFrame: (ByteArray, Long) -> Unit,
        onError: () -> Unit,
    ) {
        var framesRead = 0L
        while (running) {
            val buffer = ByteArray(FRAME_BYTES)
            var filled = 0
            while (running && filled < FRAME_BYTES) {
                val read = source.read(buffer, filled, FRAME_BYTES - filled)
                if (read <= 0) {
                    if (running) {
                        Log.w(TAG, "read returned $read")
                        onError()
                    }
                    return
                }
                filled += read
            }
            if (running && filled == FRAME_BYTES) {
                onFrame(buffer, frameStartUs(source, framesRead))
                framesRead += FRAME_BYTES / BYTES_PER_SAMPLE
            }
        }
    }

    /**
     * フレームの最初のサンプルを取り込んだ時刻(`CLOCK_BOOTTIME`)。`AudioRecord` が、いまのサンプル位置と時刻の対応を
     * 教えてくれる(`getTimestamp`)ので、そこから、このフレームの位置まで、サンプル数で計算する。取れないあいだは、 読み終えた時刻から、フレームの長さを引く。
     */
    private fun frameStartUs(source: AudioRecord, firstSamplePosition: Long): Long {
        val timestamp = audioTimestamp
        if (
            source.getTimestamp(timestamp, AudioTimestamp.TIMEBASE_BOOTTIME) == AudioRecord.SUCCESS
        ) {
            val samplesFromReference = firstSamplePosition - timestamp.framePosition
            return (timestamp.nanoTime + samplesFromReference * NANOS_PER_SECOND / SAMPLE_RATE) /
                NANOS_PER_MICRO
        }
        return SystemClock.elapsedRealtimeNanos() / NANOS_PER_MICRO - FRAME_MS * MICROS_PER_MILLI
    }

    override fun stop() {
        if (!running) return
        running = false
        thread?.join(JOIN_TIMEOUT_MS)
        thread = null
        aec?.release()
        noiseSuppressor?.release()
        aec = null
        noiseSuppressor = null
        record?.let {
            runCatching { it.stop() }
            it.release()
        }
        record = null
        Log.i(TAG, "capture stop")
    }

    private companion object {
        const val TAG = "AgentMic"
        const val SAMPLE_RATE = 16_000
        const val BYTES_PER_SAMPLE = 2
        const val BUFFER_FRAMES = 25
        const val FRAME_MS = 40L
        const val FRAME_BYTES = SAMPLE_RATE / 25 * BYTES_PER_SAMPLE // 40ms、PCM16
        const val NANOS_PER_SECOND = 1_000_000_000L
        const val NANOS_PER_MICRO = 1_000L
        const val MICROS_PER_MILLI = 1_000L
        const val JOIN_TIMEOUT_MS = 500L
    }
}
