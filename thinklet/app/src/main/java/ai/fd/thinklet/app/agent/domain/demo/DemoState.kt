package ai.fd.thinklet.app.agent.domain.demo

enum class SpeakerRole {
    User,
    Agent,
}

/** AI に送った最新の映像フレーム。`sequence` で、更新を判定する。 */
class FrameImage(val bytes: ByteArray, val sequence: Long)

data class ToolLogEntry(val text: String, val ok: Boolean)

/**
 * デモ表示(scrcpy で見せる画面)の、会話に関わる内容。副作用を持たない。 状態(待機中・聞いています…)は `ConversationState` から、設定の要約は
 * `ConfigSummary` から作る。
 */
data class DemoState(
    val userText: String = "",
    val agentText: String = "",
    val turnId: Int = 0,
    val toolLog: List<ToolLogEntry> = emptyList(),
    val frame: FrameImage? = null,
    private val frameCounter: Long = 0,
) {
    /**
     * 字幕。`text` は、そのターンの先頭からの累積なので、**受信するたびに、表示を置き換える**(追記しない)。 新しい `turn_id`
     * が来たら、前のターンの表示を消して切り替える。古い `turn_id` の遅れた字幕は、無視する (`protocol/01-protocol.md` §3.2)。
     */
    fun withTranscript(turnId: Int, role: SpeakerRole, text: String): DemoState {
        if (turnId < this.turnId) return this
        val base =
            if (turnId > this.turnId) copy(userText = "", agentText = "", turnId = turnId) else this
        return when (role) {
            SpeakerRole.User -> base.copy(userText = text)
            SpeakerRole.Agent -> base.copy(agentText = text)
        }
    }

    /** 新しい会話を始めた。字幕と、前の会話のフレームを消す(ツールログは、履歴として残す)。 */
    fun forNewConversation(): DemoState =
        copy(userText = "", agentText = "", turnId = 0, frame = null)

    fun withToolLog(entry: ToolLogEntry): DemoState =
        copy(toolLog = (listOf(entry) + toolLog).take(MAX_TOOL_LOG))

    fun withFrame(jpeg: ByteArray): DemoState =
        copy(frame = FrameImage(jpeg, frameCounter + 1), frameCounter = frameCounter + 1)

    /** カメラが動いていないとき(待機中)は、送信フレームを表示しない(消灯、プライバシー)。 */
    fun withoutFrame(): DemoState = copy(frame = null)

    companion object {
        const val MAX_TOOL_LOG = 6
    }
}

/** ツールの実行を、観客に読める日本語にする。他のデバイスから呼ばれたものは、呼び出し元の呼び名を付ける。 */
object ToolLogFormatter {
    fun format(
        tool: String,
        origin: String?,
        ok: Boolean,
        level: Int? = null,
        detail: String? = null,
    ): ToolLogEntry {
        val text =
            when {
                origin != null && ok -> "${origin}から${remoteAction(tool)}を受けました"
                origin != null -> "${origin}からの${remoteAction(tool)}に失敗しました${detailSuffix(detail)}"
                ok -> localSuccess(tool, level, detail)
                else -> localFailure(tool) + detailSuffix(detail)
            }
        return ToolLogEntry(text, ok)
    }

    private fun detailSuffix(detail: String?) = if (detail.isNullOrBlank()) "" else "($detail)"

    private fun remoteAction(tool: String) =
        when (tool) {
            "start_recording" -> "録画開始"
            "stop_recording" -> "録画停止"
            "take_photo" -> "写真撮影"
            "set_volume",
            "volume_up",
            "volume_down" -> "音量の変更"
            "get_device_status" -> "端末状態の確認"
            "launch_app" -> "アプリの起動"
            else -> "$tool の実行"
        }

    private fun localSuccess(tool: String, level: Int?, detail: String?) =
        when (tool) {
            "set_volume" -> if (level != null) "音量を${level}%にしました" else "音量を変えました"
            "volume_up" -> if (level != null) "音量を${level}%に上げました" else "音量を上げました"
            "volume_down" -> if (level != null) "音量を${level}%に下げました" else "音量を下げました"
            "start_recording" -> "録画を始めました"
            "stop_recording" -> "録画を止めました"
            "take_photo" -> "写真を撮りました"
            "take_snapshot" -> "撮影して、AIに見せました"
            "get_device_status" -> "端末の状態を調べました"
            "launch_app" -> "${detail ?: "アプリ"} を起動しました"
            else -> "$tool を実行しました"
        }

    private fun localFailure(tool: String) =
        when (tool) {
            "set_volume",
            "volume_up",
            "volume_down" -> "音量を変えられませんでした"
            "start_recording" -> "録画を始められませんでした"
            "stop_recording" -> "録画を止められませんでした"
            "take_photo" -> "写真を撮れませんでした"
            "take_snapshot" -> "撮影できませんでした"
            "get_device_status" -> "端末の状態を調べられませんでした"
            "launch_app" -> "アプリを起動できませんでした"
            else -> "$tool に失敗しました"
        }
}

/** 設定の要約(デモ表示用)。トークンは、中身を持たず、マスクした文字だけを持つ。 */
class ConfigSummary(val serverUrl: String, val deviceId: String, token: String) {
    val tokenMasked: String = maskToken(token)

    override fun toString(): String =
        "ConfigSummary(serverUrl=$serverUrl, deviceId=$deviceId, token=$tokenMasked)"

    companion object {
        fun maskToken(token: String): String = if (token.isEmpty()) "(未設定)" else "••••••••"
    }
}

/** デモ表示の「状態」(大きく、色分けして出す)。表示名と、色の意味(トーン)。色そのものは、画面(`ui/demo`)が決める。 */
class DemoStatus private constructor(val label: String, val tone: Tone) {
    enum class Tone {
        Idle,
        Pending,
        Listening,
        Thinking,
        Speaking,
        Error,
    }

    companion object {
        fun of(state: ai.fd.thinklet.app.agent.domain.model.ConversationState): DemoStatus =
            when (state) {
                ai.fd.thinklet.app.agent.domain.model.ConversationState.Disconnected ->
                    DemoStatus("未接続", Tone.Error)
                ai.fd.thinklet.app.agent.domain.model.ConversationState.Standby ->
                    DemoStatus("待機中", Tone.Idle)
                ai.fd.thinklet.app.agent.domain.model.ConversationState.Connecting ->
                    DemoStatus("開始しています", Tone.Pending)
                ai.fd.thinklet.app.agent.domain.model.ConversationState.Listening ->
                    DemoStatus("聞いています", Tone.Listening)
                ai.fd.thinklet.app.agent.domain.model.ConversationState.Thinking ->
                    DemoStatus("考え中", Tone.Thinking)
                ai.fd.thinklet.app.agent.domain.model.ConversationState.Speaking ->
                    DemoStatus("話しています", Tone.Speaking)
            }
    }
}

/** 字幕の表示用の整形。 */
object DemoText {
    /** 長い字幕は、省略記号をつけて、**最新の末尾**を見せる。`text` は、そのターンの先頭からの累積なので、 先頭を残すと、話が進んでも、画面が変わらなく見える。 */
    fun tail(text: String, maxChars: Int): String =
        if (text.length <= maxChars) text else "…" + text.takeLast(maxChars - 1)
}
