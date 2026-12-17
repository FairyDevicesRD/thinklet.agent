package ai.fd.thinklet.app.agent.data.device

import kotlin.math.roundToInt

/** 音量の割合(0〜100 %)と、端末の段階(`AudioManager` のインデックス)の変換。 */
object VolumeMath {
    /** `getStreamMinVolume` が API 28 以降なので、最小の段階は 1 に固定する(通話の系統の最小は 1)。 */
    private const val MIN_INDEX = 1

    /** 割合を段階に丸める(0 % を指定しても、最小の段階 1 になる)。 */
    fun indexFor(percent: Int, max: Int): Int {
        check(max >= MIN_INDEX) { "stream has no volume range: max=$max" }
        return (percent * max / 100.0).roundToInt().coerceIn(MIN_INDEX, max)
    }

    fun percentOf(index: Int, max: Int): Int =
        if (max <= 0) 0 else (index * 100.0 / max).roundToInt()
}
