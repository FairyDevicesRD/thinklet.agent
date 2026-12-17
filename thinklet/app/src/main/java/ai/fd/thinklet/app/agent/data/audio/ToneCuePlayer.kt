package ai.fd.thinklet.app.agent.data.audio

import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.os.SystemClock
import android.util.Log
import java.util.concurrent.Executors
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull

/**
 * 通知音を鳴らす(`ToneSynth` の波形を、`AudioTrack` で再生する)。エージェントの声と同じ通話の系統で鳴らす
 * (音量も、同じ系統)。再生は専用のスレッドで、順に行う(呼び出し側をブロックしない)。
 */
class ToneCuePlayer(private val audioManager: AudioManager) : CuePlayer {
    private val executor = Executors.newSingleThreadExecutor()

    override fun play(cue: Cue) {
        enqueue(cue)
    }

    /** 前に積まれた音があれば、それが鳴り終わってから鳴らし、鳴り終わるまで待つ。上限を過ぎたら、待つのをやめる(撮影は止めない)。 */
    override suspend fun playAndAwait(cue: Cue) {
        val done = enqueue(cue)
        if (withTimeoutOrNull(AWAIT_MAX_MS) { done.await() } == null)
            Log.w(TAG, "cue $cue did not finish in ${AWAIT_MAX_MS}ms")
    }

    private fun enqueue(cue: Cue): CompletableDeferred<Unit> {
        Log.i(TAG, "cue=$cue")
        val done = CompletableDeferred<Unit>()
        executor.execute {
            try {
                playWithVolumeFloor(cue)
            } catch (e: Exception) {
                Log.w(TAG, "could not play the cue $cue: ${e.javaClass.simpleName}")
            } finally {
                done.complete(Unit)
            }
        }
        return done
    }

    /** カメラの通知音は、音量が下限より低いとき、鳴らすあいだだけ下限まで上げて、鳴らした後に戻す(`CueVolume`)。 */
    private fun playWithVolumeFloor(cue: Cue) {
        val stream = AudioManager.STREAM_VOICE_CALL
        val previous = audioManager.getStreamVolume(stream)
        val raised = CueVolume.raisedIndex(cue, previous, audioManager.getStreamMaxVolume(stream))
        if (raised != null) audioManager.setStreamVolume(stream, raised, 0)
        try {
            play(ToneSynth.render(cue))
        } finally {
            // 鳴らしている間に、別の操作で音量が変えられていたら、戻さない
            if (raised != null && audioManager.getStreamVolume(stream) == raised)
                audioManager.setStreamVolume(stream, previous, 0)
        }
    }

    private fun play(pcm: ShortArray) {
        val bytes = pcm.size * 2
        val track =
            AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setSampleRate(ToneSynth.SAMPLE_RATE)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build()
                )
                .setBufferSizeInBytes(bytes)
                .setTransferMode(AudioTrack.MODE_STATIC)
                .build()
        try {
            track.write(pcm, 0, pcm.size)
            track.play()
            // 実際に鳴り終わる(再生位置が最後に届く)まで待つ。出力の起動に時間がかかっても、末尾を切らない。
            // 次の通知音と重ならないよう、上限つきで待つ
            val deadline =
                SystemClock.elapsedRealtime() +
                    pcm.size * 1000L / ToneSynth.SAMPLE_RATE +
                    MAX_START_DELAY_MS
            while (
                track.playbackHeadPosition < pcm.size && SystemClock.elapsedRealtime() < deadline
            ) Thread.sleep(POLL_MS)
            Thread.sleep(TAIL_MS)
        } finally {
            track.release()
        }
    }

    private companion object {
        const val TAG = "AgentCue"
        const val TAIL_MS = 30L
        const val POLL_MS = 10L
        const val MAX_START_DELAY_MS = 500L

        /** 前の音の待ち、出力の起動、音の長さ(150ms)を含めた、完了待ちの上限。 */
        const val AWAIT_MAX_MS = 1500L
    }
}
