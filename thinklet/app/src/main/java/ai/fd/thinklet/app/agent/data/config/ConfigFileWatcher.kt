package ai.fd.thinklet.app.agent.data.config

import android.os.FileObserver
import android.util.Log
import java.io.File

/**
 * `agent_config.json` の変更(`adb push` での置き換え、削除)を見つけて、`onChanged` を呼ぶ。
 * 書き込みは、小さなファイルでも、複数のイベントに分かれるので、`CLOSE_WRITE` / `MOVED_TO` / `DELETE` のときだけ呼ぶ。
 */
class ConfigFileWatcher(private val directory: File, private val onChanged: () -> Unit) {
    private var observer: FileObserver? = null

    fun start() {
        if (observer != null) return
        directory.mkdirs()
        @Suppress("DEPRECATION")
        val created =
            object : FileObserver(directory.path, CLOSE_WRITE or MOVED_TO or DELETE or CREATE) {
                override fun onEvent(event: Int, path: String?) {
                    if (path != AgentConfig.FILE_NAME) return
                    Log.i(TAG, "agent_config.json changed (event=$event)")
                    onChanged()
                }
            }
        created.startWatching()
        observer = created
    }

    fun stop() {
        observer?.stopWatching()
        observer = null
    }

    private companion object {
        const val TAG = "AgentConfig"
    }
}
