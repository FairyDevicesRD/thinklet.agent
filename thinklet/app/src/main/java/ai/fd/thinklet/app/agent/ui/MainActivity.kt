package ai.fd.thinklet.app.agent.ui

import ai.fd.thinklet.app.agent.data.config.ConfigStore
import ai.fd.thinklet.app.agent.data.demo.DemoStore
import ai.fd.thinklet.app.agent.data.service.AgentController
import ai.fd.thinklet.app.agent.data.service.AgentService
import ai.fd.thinklet.app.agent.domain.demo.ConfigSummary
import ai.fd.thinklet.app.agent.ui.button.ButtonIntents
import ai.fd.thinklet.app.agent.ui.button.ButtonPress
import ai.fd.thinklet.app.agent.ui.button.CenterKeyDetector
import ai.fd.thinklet.app.agent.ui.demo.DemoScreen
import android.content.Intent
import android.os.Bundle
import android.view.KeyEvent
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.runtime.getValue
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import dagger.hilt.android.AndroidEntryPoint
import javax.inject.Inject

/**
 * ボタン入力の受け口。
 * - 候補A(アプリが前面): center(`KEYCODE_CAMERA`)の単押しと長押しを、自分で判定する。音量キーは消費しない(OS が音量を変える)。
 * - 候補B(ランチャーが前面): `key_config.json` の `launch-app` が、`onNewIntent` を呼ぶ(`singleTask`)。
 */
@AndroidEntryPoint
class MainActivity : ComponentActivity() {
    @Inject lateinit var controller: AgentController

    @Inject lateinit var demoStore: DemoStore

    @Inject lateinit var configStore: ConfigStore

    private val centerKey by lazy {
        CenterKeyDetector(
            onSingle = controller::onCenterSinglePress,
            onLong = controller::onCenterLongPress,
        )
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        startForegroundService(Intent(this, AgentService::class.java))
        // Activity の再生成(savedInstanceState あり)では、最後のボタンの Intent を、もう一度実行しない
        if (savedInstanceState == null) handleButtonIntent(intent)
        // scrcpy で見せるあいだ、画面を消灯させない(画面は付加情報。装着時は、画面なしで動く)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContent {
            // 画面が前面でないときは、収集と、フレームのデコードを止める
            val state by controller.state.collectAsStateWithLifecycle()
            val demoState by demoStore.state.collectAsStateWithLifecycle()
            val config by configStore.config.collectAsStateWithLifecycle()
            val configError by configStore.error.collectAsStateWithLifecycle()
            DemoScreen(
                state = state,
                demo = demoState,
                config = ConfigSummary(config.serverUrl, config.deviceId, config.deviceToken),
                configError = configError,
            )
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleButtonIntent(intent)
    }

    private fun handleButtonIntent(intent: Intent?) {
        when (ButtonIntents.toPress(intent?.action)) {
            ButtonPress.Single -> controller.onCenterSinglePress()
            ButtonPress.Long -> controller.onCenterLongPress()
            null -> Unit
        }
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode != KeyEvent.KEYCODE_CAMERA) return super.onKeyDown(keyCode, event)
        if (event.repeatCount == 0) event.startTracking()
        centerKey.onKeyDown(event.repeatCount)
        return true
    }

    override fun onKeyLongPress(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode != KeyEvent.KEYCODE_CAMERA) return super.onKeyLongPress(keyCode, event)
        centerKey.onLongPress()
        return true
    }

    override fun onKeyUp(keyCode: Int, event: KeyEvent): Boolean {
        if (keyCode != KeyEvent.KEYCODE_CAMERA) return super.onKeyUp(keyCode, event)
        centerKey.onKeyUp(event.isCanceled)
        return true
    }
}
