package ai.fd.thinklet.app.agent.data.led

import ai.fd.thinklet.sdk.led.LedClient
import android.content.Context
import android.util.Log

/**
 * カメラ LED の点灯・消灯(THINKLET SDK の `LedClient`)。点灯・消灯・500ms 間隔の切り替えとも、実機で動作を確認した。 失敗しても、カメラの動作は止めない。
 */
class LedController(context: Context) {
    private val client = LedClient(context.applicationContext)

    fun setCameraLed(on: Boolean) {
        try {
            client.updateCameraLed(on)
        } catch (e: Exception) {
            Log.w(TAG, "could not update the camera LED on=$on: ${e.javaClass.simpleName}")
        }
    }

    private companion object {
        const val TAG = "AgentLed"
    }
}
