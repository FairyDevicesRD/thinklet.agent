package ai.fd.thinklet.app.agent.data.device

import ai.fd.thinklet.app.agent.domain.repository.AppLauncher
import ai.fd.thinklet.app.agent.domain.repository.BatteryInfo
import ai.fd.thinklet.app.agent.domain.repository.DeviceStatusRepository
import ai.fd.thinklet.app.agent.domain.repository.VolumeRepository
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import android.os.BatteryManager
import android.util.Log

/** 通話の系統(`STREAM_VOICE_CALL`)の音量。エージェントの声は、この系統で鳴る。 THINKLET では、段階は 1〜5。0% を指定しても、最小の段階(1)になる。 */
class AndroidVolumeRepository(private val audioManager: AudioManager) : VolumeRepository {
    private val stream = AudioManager.STREAM_VOICE_CALL

    override fun getLevel(): Int =
        VolumeMath.percentOf(
            audioManager.getStreamVolume(stream),
            audioManager.getStreamMaxVolume(stream),
        )

    override fun setLevel(percent: Int): Int {
        val index = VolumeMath.indexFor(percent, audioManager.getStreamMaxVolume(stream))
        audioManager.setStreamVolume(stream, index, 0)
        return getLevel()
    }

    override fun step(up: Boolean): Int {
        audioManager.adjustStreamVolume(
            stream,
            if (up) AudioManager.ADJUST_RAISE else AudioManager.ADJUST_LOWER,
            0,
        )
        return getLevel()
    }
}

class AndroidDeviceStatusRepository(private val context: Context) : DeviceStatusRepository {
    override fun battery(): BatteryInfo {
        val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val status = intent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
        val charging =
            status == BatteryManager.BATTERY_STATUS_CHARGING ||
                status == BatteryManager.BATTERY_STATUS_FULL
        val percent = if (level < 0 || scale <= 0) null else level * 100 / scale
        return BatteryInfo(percent = percent, charging = charging)
    }
}

/** 他の THINKLET アプリの起動(許可リストのパッケージ名とクラス名は、THINKLET の各アプリの公開情報)。 */
class AndroidAppLauncher(
    private val context: Context,
    /** 起動を許すアプリの名前(設定の `launch_apps`)。設定が変わると、次の呼び出しから変わる。 */
    private val enabledApps: () -> List<String>,
) : AppLauncher {
    private val apps =
        mapOf(
            "proximitychecker" to
                ComponentName(
                    "ai.fd.thinklet.app.proximitychecker",
                    "ai.fd.thinklet.app.proximitychecker.MainActivity",
                ),
            "soundcompass" to
                ComponentName(
                    "ai.fd.thinklet.app.soundcompass",
                    "ai.fd.thinklet.app.soundcompass.MainActivity",
                ),
            "camerarecorder" to
                ComponentName(
                    "ai.fd.thinklet.app.camerarecorder",
                    "ai.fd.thinklet.app.camerarecorder.MainActivity",
                ),
        )

    override val allowedApps: List<String>
        get() = enabledApps().filter { it in apps }

    override fun launch(app: String): Boolean {
        if (app !in allowedApps) return false
        val component = apps[app] ?: return false
        return try {
            context.startActivity(
                Intent().setComponent(component).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            )
            true
        } catch (e: Exception) {
            Log.w("AgentLauncher", "could not launch $app: ${e.javaClass.simpleName}")
            false
        }
    }
}
