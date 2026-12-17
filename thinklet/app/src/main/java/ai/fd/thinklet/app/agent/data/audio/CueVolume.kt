package ai.fd.thinklet.app.agent.data.audio

import ai.fd.thinklet.app.agent.domain.statemachine.Cue

/**
 * 通知音の音量の下限。カメラを使った通知(撮影・録画)は、装着者に気づいてもらうための安全の機能なので、 音量が低くても(他のデバイスから `set_volume`
 * で最小にされた後でも)、聞こえるように、一時的に下限まで上げる。 それ以外の通知音は、装着者が決めた音量に従う。
 */
object CueVolume {
    /** 下限の割合(最大の 3/5。THINKLET の通話の系統(最大 5)なら、段階 3)。 */
    private const val FLOOR_NUMERATOR = 3
    private const val FLOOR_DENOMINATOR = 5

    /** 通知音を鳴らすあいだ、音量を上げる段階。上げる必要がなければ null。 */
    fun raisedIndex(cue: Cue, current: Int, max: Int): Int? {
        if (cue != Cue.CameraAction || max <= 0) return null
        val floor = (max * FLOOR_NUMERATOR + FLOOR_DENOMINATOR - 1) / FLOOR_DENOMINATOR // 切り上げ
        return if (current < floor) floor else null
    }
}
