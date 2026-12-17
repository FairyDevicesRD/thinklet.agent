package ai.fd.thinklet.app.agent.data.audio

import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import kotlin.math.PI
import kotlin.math.sin

/** 通知音の波形(PCM16、モノラル)を作る。純粋な関数。音の種類ごとの周波数と長さは、`render` で決める。 */
object ToneSynth {
    const val SAMPLE_RATE = 24_000

    private const val AMPLITUDE = 0.45 // 最大振幅の割合。エージェントの声より、大きくなりすぎないように
    private const val FADE_MS = 8 // 始めと終わりを滑らかにする(プチッというノイズを避ける)

    fun render(cue: Cue): ShortArray =
        when (cue) {
            // 上昇音
            Cue.ConversationStart -> tone(660.0, 90) + tone(880.0, 130)
            // 下降音
            Cue.ConversationEnd -> tone(880.0, 90) + tone(660.0, 130)
            // 警告音(低い音の2連)
            Cue.Failure -> tone(330.0, 160) + silence(60) + tone(330.0, 160)
            // 下降音の連続(通信が切れた)
            Cue.Disconnected ->
                tone(660.0, 110) + silence(40) + tone(520.0, 110) + silence(40) + tone(400.0, 160)
            // カメラを使った(撮影・録画)。他の音と区別できる、高く短い1音
            Cue.CameraAction -> tone(1175.0, 150)
            // 再接続できた。短い通知音
            Cue.Reconnected -> tone(784.0, 80) + silence(30) + tone(988.0, 110)
            // ほかの端末が使用中。中くらいの高さの短い2連(低い警告音の Failure、下降する Disconnected と区別する)
            Cue.Busy -> tone(587.0, 80) + silence(70) + tone(587.0, 80)
        }

    fun tone(frequencyHz: Double, durationMs: Int): ShortArray {
        val samples = SAMPLE_RATE * durationMs / 1000
        val fade = (SAMPLE_RATE * FADE_MS / 1000).coerceAtMost(samples / 2)
        return ShortArray(samples) { i ->
            val envelope =
                when {
                    i < fade -> i.toDouble() / fade
                    i >= samples - fade -> (samples - 1 - i).toDouble() / fade
                    else -> 1.0
                }
            (sin(2 * PI * frequencyHz * i / SAMPLE_RATE) * envelope * AMPLITUDE * Short.MAX_VALUE)
                .toInt()
                .toShort()
        }
    }

    fun silence(durationMs: Int): ShortArray = ShortArray(SAMPLE_RATE * durationMs / 1000)

    private operator fun ShortArray.plus(other: ShortArray): ShortArray {
        val result = ShortArray(size + other.size)
        System.arraycopy(this, 0, result, 0, size)
        System.arraycopy(other, 0, result, size, other.size)
        return result
    }
}
