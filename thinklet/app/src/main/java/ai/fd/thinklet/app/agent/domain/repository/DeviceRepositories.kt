package ai.fd.thinklet.app.agent.domain.repository

/** 音量。アプリの音(エージェントの声、効果音、音声案内)は、すべて通話の系統で鳴らすので、その系統を操作する。 */
interface VolumeRepository {
    /** 現在の音量(0〜100 %)。 */
    fun getLevel(): Int

    /** 音量を設定して、実際に設定された値(0〜100 %)を返す。端末の段階に丸められる。 */
    fun setLevel(percent: Int): Int

    /** 1段階上げ下げして、新しい値(0〜100 %)を返す。 */
    fun step(up: Boolean): Int
}

/** `percent` は、電池残量(0〜100)。分からないとき(起動直後など)は null。 */
data class BatteryInfo(val percent: Int?, val charging: Boolean)

interface DeviceStatusRepository {
    fun battery(): BatteryInfo
}

/** 他の THINKLET アプリの起動。許可リストのアプリだけ起動できる。 */
interface AppLauncher {
    val allowedApps: List<String>

    /** 起動を要求できたら true。 */
    fun launch(app: String): Boolean
}
