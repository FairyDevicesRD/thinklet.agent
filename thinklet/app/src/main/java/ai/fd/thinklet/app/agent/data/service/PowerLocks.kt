package ai.fd.thinklet.app.agent.data.service

import android.content.Context
import android.net.wifi.WifiManager
import android.os.PowerManager
import android.util.Log

/**
 * サービスが動いているあいだ、Wi-Fi の省電力と CPU のスリープを止める。 常時接続の WebSocket が、サーバーの ping(20秒間隔)に応答できず、`keepalive
 * ping timeout` で切られる 問題(待機中に約 2 時間で 1 回、実機で観測した)への対策。画面のない首掛けの端末を、デモのあいだ、
 * 安定して待機させるための設計。バッテリーは消費するので、サービスの終了で、必ず手放す。
 */
class PowerLocks(context: Context) {
    private val appContext = context.applicationContext
    private var wifiLock: WifiManager.WifiLock? = null
    private var wakeLock: PowerManager.WakeLock? = null

    // WIFI_MODE_FULL_HIGH_PERF は、API 29 で非推奨(THINKLET は API 27 なので、この指定が正しい)。
    // 無期限のウェイクロックは、サービスの終了(onDestroy)で必ず手放す
    @Suppress("DEPRECATION")
    @Synchronized
    fun acquire() {
        if (wifiLock != null) return
        try {
            wifiLock =
                appContext
                    .getSystemService(WifiManager::class.java)
                    .createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "thinkletagent:wifi")
                    .apply {
                        setReferenceCounted(false)
                        acquire()
                    }
            wakeLock =
                appContext
                    .getSystemService(PowerManager::class.java)
                    .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "thinkletagent:cpu")
                    .apply {
                        setReferenceCounted(false)
                        acquire()
                    }
            Log.i(TAG, "power locks acquired")
        } catch (e: Exception) {
            Log.w(TAG, "could not acquire the power locks: ${e.javaClass.simpleName}")
        }
    }

    @Synchronized
    fun release() {
        runCatching { wifiLock?.takeIf { it.isHeld }?.release() }
        runCatching { wakeLock?.takeIf { it.isHeld }?.release() }
        wifiLock = null
        wakeLock = null
        Log.i(TAG, "power locks released")
    }

    private companion object {
        const val TAG = "AgentPower"
    }
}
