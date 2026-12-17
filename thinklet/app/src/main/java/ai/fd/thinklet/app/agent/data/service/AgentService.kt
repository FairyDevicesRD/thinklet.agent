package ai.fd.thinklet.app.agent.data.service

import ai.fd.thinklet.app.agent.data.camera.CameraXController
import ai.fd.thinklet.app.agent.data.config.ConfigFileWatcher
import ai.fd.thinklet.app.agent.data.config.ConfigStore
import ai.fd.thinklet.app.agent.data.ws.AgentConnection
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.ServiceInfo
import android.util.Log
import androidx.core.app.ServiceCompat
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import dagger.hilt.android.AndroidEntryPoint
import javax.inject.Inject
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** 接続・状態機械・音声を保持するフォアグラウンドサービス。 通知は装着者に見えないので、状態の通知手段としては頼らない。 */
@AndroidEntryPoint
class AgentService : LifecycleService() {
    @Inject lateinit var controller: AgentController

    @Inject lateinit var camera: CameraXController

    @Inject lateinit var configStore: ConfigStore

    @Inject lateinit var connection: AgentConnection

    private var configWatcher: ConfigFileWatcher? = null
    private val powerLocks by lazy { PowerLocks(this) }

    private val cleanupScope = CoroutineScope(SupervisorJob() + Dispatchers.Default)

    override fun onCreate() {
        super.onCreate()
        startForegroundNow()
        powerLocks.acquire()
        camera.attach(this)
        controller.start(lifecycleScope)
        // agent_config.json の変更(adb push)を見つけて、接続を張り直す
        getExternalFilesDir(null)?.let { dir ->
            configWatcher =
                ConfigFileWatcher(dir) {
                        if (configStore.reload()) {
                            Log.i(
                                TAG,
                                "config changed; reconnecting (server=${configStore.config.value.serverUrl})",
                            )
                            connection.reconnect()
                        }
                    }
                    .also { it.start() }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        return START_STICKY
    }

    override fun onDestroy() {
        configWatcher?.stop()
        controller.stop()
        powerLocks.release()
        // 録画中なら止めて、カメラを解放する。メインスレッドを塞がないよう、別のコルーチンで行う
        cleanupScope.launch { camera.detach(this@AgentService) }
        super.onDestroy()
    }

    private fun startForegroundNow() {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "THINKLET Agent", NotificationManager.IMPORTANCE_LOW)
        )
        val notification =
            Notification.Builder(this, CHANNEL_ID)
                .setContentTitle("THINKLET Agent")
                .setSmallIcon(android.R.drawable.ic_btn_speak_now)
                .setOngoing(true)
                .build()
        ServiceCompat.startForeground(
            this,
            NOTIFICATION_ID,
            notification,
            ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE or
                ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA,
        )
    }

    private companion object {
        const val TAG = "AgentService"
        const val CHANNEL_ID = "agent"
        const val NOTIFICATION_ID = 1
    }
}
