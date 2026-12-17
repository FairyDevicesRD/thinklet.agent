package ai.fd.thinklet.app.agent.data.demo

import ai.fd.thinklet.app.agent.domain.demo.DemoState
import ai.fd.thinklet.app.agent.domain.demo.SpeakerRole
import ai.fd.thinklet.app.agent.domain.demo.ToolLogEntry
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/** デモ表示への通知(`AgentController` が呼ぶ)。デモ表示がなくても、動作は成立する(画面は付加情報)。 */
interface DemoSink {
    fun onConversationStarted()

    fun onTranscript(turnId: Int, role: SpeakerRole, text: String)

    fun onToolExecuted(entry: ToolLogEntry)

    fun onFrame(jpeg: ByteArray)

    fun onCameraStopped()
}

/** デモ表示の会話に関わる内容を保持する。画面(`ui/demo`)が、`state` を購読する。 */
class DemoStore : DemoSink {
    private val _state = MutableStateFlow(DemoState())
    val state: StateFlow<DemoState> = _state

    override fun onConversationStarted() = _state.update { it.forNewConversation() }

    override fun onTranscript(turnId: Int, role: SpeakerRole, text: String) =
        _state.update { it.withTranscript(turnId, role, text) }

    override fun onToolExecuted(entry: ToolLogEntry) = _state.update { it.withToolLog(entry) }

    override fun onFrame(jpeg: ByteArray) = _state.update { it.withFrame(jpeg) }

    override fun onCameraStopped() = _state.update { it.withoutFrame() }
}
