package ai.fd.thinklet.app.agent.data.service

import ai.fd.thinklet.app.agent.data.audio.AudioPlayback
import ai.fd.thinklet.app.agent.data.audio.AudioSessionControl
import ai.fd.thinklet.app.agent.data.audio.CuePlayer
import ai.fd.thinklet.app.agent.data.audio.MicSource
import ai.fd.thinklet.app.agent.data.camera.VideoSettings
import ai.fd.thinklet.app.agent.data.camera.VideoStreamPort
import ai.fd.thinklet.app.agent.data.demo.DemoSink
import ai.fd.thinklet.app.agent.data.tts.VoicePrompter
import ai.fd.thinklet.app.agent.data.ws.AgentConnection
import ai.fd.thinklet.app.agent.data.ws.AgentState
import ai.fd.thinklet.app.agent.data.ws.ClientMessages
import ai.fd.thinklet.app.agent.data.ws.ConnectionEvent
import ai.fd.thinklet.app.agent.data.ws.EndReason
import ai.fd.thinklet.app.agent.data.ws.ServerMessage
import ai.fd.thinklet.app.agent.data.ws.TranscriptRole
import ai.fd.thinklet.app.agent.domain.demo.SpeakerRole
import ai.fd.thinklet.app.agent.domain.demo.ToolLogFormatter
import ai.fd.thinklet.app.agent.domain.model.ConversationState
import ai.fd.thinklet.app.agent.domain.statemachine.AgentPhase
import ai.fd.thinklet.app.agent.domain.statemachine.Announcement
import ai.fd.thinklet.app.agent.domain.statemachine.ConnectionAnnouncer
import ai.fd.thinklet.app.agent.domain.statemachine.ConversationStateMachine
import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import ai.fd.thinklet.app.agent.domain.statemachine.Effect
import ai.fd.thinklet.app.agent.domain.statemachine.EndedReason
import ai.fd.thinklet.app.agent.domain.statemachine.Event
import ai.fd.thinklet.app.agent.domain.statemachine.VoicePhrase
import ai.fd.thinklet.app.agent.domain.tool.ToolRegistry
import ai.fd.thinklet.app.agent.domain.tool.ToolResult
import android.util.Log
import java.util.concurrent.ConcurrentHashMap
import kotlin.coroutines.CoroutineContext
import kotlin.coroutines.EmptyCoroutineContext
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * 会話の制御。状態機械(`ConversationStateMachine`)が決めた操作(`Effect`)を、接続・マイク・再生に対して実行する。
 *
 * すべてのイベント(ボタン、サーバーからの通知、タイマー)は、1本のキューに入れて、1つのコルーチンで順に処理する (順序が保たれ、状態への書き込みが競合しない)。
 */
class AgentController(
    private val connection: AgentConnection,
    private val mic: MicSource,
    private val playback: AudioPlayback,
    private val audioSession: AudioSessionControl,
    private val cues: CuePlayer,
    private val tools: ToolRegistry,
    private val videoStream: VideoStreamPort,
    private val videoSettings: VideoSettings,
    private val voice: VoicePrompter,
    private val demo: DemoSink,
    /** ツールを実行するコンテキスト。本番は、メインスレッドを塞がないよう、`Dispatchers.Default` を渡す。 */
    private val toolContext: CoroutineContext = EmptyCoroutineContext,
) {
    private val _state = MutableStateFlow(ConversationState.Disconnected)
    val state: StateFlow<ConversationState> = _state

    private val inbox = Channel<Event>(Channel.UNLIMITED)
    private var scope: CoroutineScope? = null
    private var loops: List<Job> = emptyList()
    private var startTimeout: Job? = null
    private var capturing = false
    private var toolTimeoutMs = DEFAULT_TOOL_TIMEOUT_MS
    private val toolJobs = ConcurrentHashMap.newKeySet<Job>()
    private val announcer = ConnectionAnnouncer()
    private var announceJob: Job? = null

    fun start(scope: CoroutineScope) {
        if (this.scope != null) stop() // サービスの再生成で、二重に動かさない
        this.scope = scope
        loops =
            listOf(
                scope.launch { for (event in inbox) guarded("event=$event") { handle(event) } },
                scope.launch {
                    connection.events.collect {
                        guarded("connection event") { onConnectionEvent(it) }
                    }
                },
            )
        connection.start(scope)
    }

    fun stop() {
        connection.stop()
        loops.forEach { it.cancel() }
        loops = emptyList()
        startTimeout?.cancel()
        startTimeout = null
        toolJobs.forEach { it.cancel() }
        toolJobs.clear()
        announceJob?.cancel()
        announceJob = null
        announcer.reset()
        voice.stop()
        stopCapture()
        videoStream.stop()
        playback.release()
        _state.value = ConversationState.Disconnected
        scope = null
    }

    /** 1件の処理が例外で失敗しても、後続のイベントを処理し続ける(処理のコルーチンを止めない)。 */
    private inline fun guarded(what: String, block: () -> Unit) {
        try {
            block()
        } catch (e: Exception) {
            Log.e(TAG, "failed to handle $what", e)
        }
    }

    fun onCenterSinglePress() {
        inbox.trySend(Event.CenterSinglePress)
    }

    fun onCenterLongPress() {
        inbox.trySend(Event.CenterLongPress)
    }

    private fun handle(event: Event) {
        // ボタンの押下は、状態が変わらなくても(会話中の短押し = 割り込み)、ログに残す(通しの確認で、突き合わせるため)
        if (event == Event.CenterSinglePress || event == Event.CenterLongPress) {
            Log.i(TAG, "button $event (state=${_state.value})")
        }
        val transition = ConversationStateMachine.reduce(_state.value, event)
        if (transition.state != _state.value) {
            Log.i(TAG, "state ${_state.value} -> ${transition.state} (event=$event)")
        }
        _state.value = transition.state
        transition.effects.forEach(::run)
    }

    private fun run(effect: Effect) {
        when (effect) {
            Effect.SendStart -> {
                // 会話を始めるとき、話している途中や、順番待ちの音声案内を止める
                voice.stop()
                connection.sendText(ClientMessages.conversationStart())
            }
            Effect.SendStop -> connection.sendText(ClientMessages.conversationStop())
            Effect.SendInterrupt -> {
                Log.i(TAG, "interrupt sent")
                connection.sendText(ClientMessages.interrupt())
            }
            Effect.StartCapture -> startCapture()
            Effect.StopCapture -> stopCapture()
            Effect.FlushPlayback -> playback.flush()
            Effect.ArmStartTimeout -> {
                startTimeout?.cancel()
                startTimeout =
                    scope?.launch {
                        delay(START_TIMEOUT_MS)
                        inbox.trySend(Event.StartTimedOut)
                    }
            }
            Effect.CancelStartTimeout -> startTimeout?.cancel()
            is Effect.PlayCue -> cues.play(effect.cue)
            // 状態機械は、状態を先に更新してから Effect を返すので、ここでは会話の外(Standby)のはず。念のため確認する
            is Effect.Speak ->
                if (!_state.value.inConversation && _state.value != ConversationState.Connecting)
                    voice.speak(effect.phrase)
        }
    }

    /**
     * 待機中でも、会話中でも、`tool_call` を実行して `tool_result` を返す。他のイベントを止めないよう、別のコルーチンで実行する。 `tool_timeout_ms`
     * の手前でタイムアウトにして、サーバーより先に、エラーを返す。
     */
    private fun handleToolCall(call: ServerMessage.ToolCall) {
        val job =
            scope?.launch(toolContext) {
                val timeout =
                    (toolTimeoutMs - TOOL_TIMEOUT_MARGIN_MS).coerceAtLeast(MIN_TOOL_TIMEOUT_MS)
                Log.i(
                    TAG,
                    "tool_call call_id=${call.callId} name=${call.name} origin=${call.origin?.deviceId}",
                )
                // 他のデバイスからでも、カメラを使うツールは、通知音で知らせる(拒否される呼び出しでは、鳴らさない)。
                // 鳴り終わってから実行する(先に鳴らし始めるだけでは、前の音が残っているとき、撮影のあとに鳴る)
                val tool = tools.find(call.name)
                if (tool != null && tool.usesCamera && (call.origin == null || tool.remote))
                    cues.playAndAwait(Cue.CameraAction)
                val result =
                    tools.execute(call.name, call.args, timeout, fromRemote = call.origin != null)
                demo.onToolExecuted(toolLogEntry(call, result))
                val response =
                    when (result) {
                        is ToolResult.Ok -> ClientMessages.toolResultOk(call.callId, result.result)
                        is ToolResult.Error ->
                            ClientMessages.toolResultError(call.callId, result.message)
                    }
                val sent = connection.sendText(response)
                Log.i(
                    TAG,
                    "tool_result call_id=${call.callId} ok=${result is ToolResult.Ok} sent=$sent",
                )
                if (!sent) Log.w(TAG, "tool_result dropped (not connected) call_id=${call.callId}")
            } ?: return
        toolJobs += job
        job.invokeOnCompletion { toolJobs -= job }
    }

    /** デモ表示のツールログ。他のデバイスから呼ばれたものは、呼び名(無ければデバイスID)を付ける。 */
    private fun toolLogEntry(call: ServerMessage.ToolCall, result: ToolResult) =
        ToolLogFormatter.format(
            tool = call.name,
            origin = call.origin?.let { it.name ?: it.deviceId },
            ok = result is ToolResult.Ok,
            level = (result as? ToolResult.Ok)?.result?.get("level")?.jsonPrimitive?.intOrNull,
            detail =
                when (result) {
                    is ToolResult.Ok -> result.result["launched"]?.jsonPrimitive?.contentOrNull
                    is ToolResult.Error -> result.message
                },
        )

    /** 効果音と音声案内を、続けて鳴らす。音声案内は、会話の外でだけ話す(エージェントの声やマイクと重ならないように)。 */
    private fun announce(announcement: Announcement) {
        announcement.cue?.let(cues::play)
        val state = _state.value
        if (state.inConversation || state == ConversationState.Connecting) return
        // 「接続しました」の前に、話している途中や、順番待ちの「通信が切れました」を止める(続けて2つ話さない)
        if (announcement.phrase == VoicePhrase.Reconnected) voice.stop()
        voice.speak(announcement.phrase)
    }

    private fun startCapture() {
        audioSession.enter()
        capturing = true
        demo.onConversationStarted()
        videoStream.start { jpeg ->
            connection.sendVideoFrame(jpeg)
            demo.onFrame(jpeg)
        }
        val started =
            mic.start(
                onFrame = { pcm -> connection.sendMicAudio(pcm) },
                onError = { inbox.trySend(Event.CaptureFailed) },
            )
        if (!started) {
            Log.e(TAG, "microphone could not be started; ending the conversation")
            inbox.trySend(Event.CaptureFailed)
        }
    }

    private fun stopCapture() {
        if (!capturing) return
        mic.stop()
        videoStream.stop()
        demo.onCameraStopped()
        audioSession.exit()
        capturing = false
    }

    private fun onConnectionEvent(event: ConnectionEvent) {
        when (event) {
            is ConnectionEvent.Ready -> {
                toolTimeoutMs = event.ack.toolTimeoutMs
                videoSettings.update(event.ack.video)
                inbox.trySend(Event.ConnectionReady)
                announceJob?.cancel()
                announcer.onReady()?.let(::announce)
            }
            is ConnectionEvent.Lost -> {
                // 会話中・開始待ちの切断は、状態機械が切断の音を鳴らす(二重に鳴らさない)
                val cueAlreadyPlayed =
                    _state.value.inConversation || _state.value == ConversationState.Connecting
                inbox.trySend(Event.ConnectionLost)
                announcer.onLost(event.authFailed, event.wasReady, cueAlreadyPlayed)?.let { kind ->
                    announceJob?.cancel()
                    announceJob =
                        scope?.launch {
                            // 瞬断(数秒で直る)では、話さない
                            delay(ANNOUNCE_GRACE_MS)
                            announcer.confirm(kind)?.let(::announce)
                        }
                }
            }
            is ConnectionEvent.AgentAudio ->
                if (_state.value.inConversation) playback.write(event.pcm)
            is ConnectionEvent.Message -> onServerMessage(event.message)
        }
    }

    private fun onServerMessage(message: ServerMessage) {
        when (message) {
            is ServerMessage.ConversationStarted -> inbox.trySend(Event.ConversationStarted)
            is ServerMessage.State ->
                inbox.trySend(
                    Event.AgentStateChanged(
                        when (message.state) {
                            AgentState.Listening -> AgentPhase.Listening
                            AgentState.Thinking -> AgentPhase.Thinking
                            AgentState.Speaking -> AgentPhase.Speaking
                        }
                    )
                )
            is ServerMessage.ConversationEnded ->
                inbox.trySend(
                    Event.ConversationEnded(
                        when (message.reason) {
                            EndReason.IdleTimeout -> EndedReason.IdleTimeout
                            EndReason.Error -> EndedReason.Error
                            EndReason.ClientRequest -> EndedReason.ClientRequest
                            EndReason.Preempted -> EndedReason.Preempted
                        }
                    )
                )
            is ServerMessage.Error -> {
                // message はサーバーの文言(内容は音声・映像ではない)。code と fatal だけを出す
                Log.w(
                    TAG,
                    "server error code=${message.code} fatal=${message.fatal} state=${_state.value}",
                )
                inbox.trySend(Event.ServerError(message.code, message.fatal))
            }
            ServerMessage.AudioFlush -> {
                Log.i(TAG, "audio.flush received")
                playback.flush()
            }
            is ServerMessage.ToolCall -> handleToolCall(message)
            // 字幕は、デモ表示で使う
            is ServerMessage.Transcript ->
                demo.onTranscript(
                    message.turnId,
                    if (message.role == TranscriptRole.User) SpeakerRole.User
                    else SpeakerRole.Agent,
                    message.text,
                )
            is ServerMessage.HelloAck,
            is ServerMessage.Unknown -> Unit
        }
    }

    companion object {
        private const val TAG = "AgentController"

        /** `conversation.start` を送ってから `conversation.started` を待つ時間。 */
        const val START_TIMEOUT_MS = 10_000L

        /** 接続の問題を話すまでの猶予。これより短い瞬断(keepalive の切断からの再接続、サーバーの再起動 3〜5 秒)では、鳴らさない・話さない。 */
        const val ANNOUNCE_GRACE_MS = 5_000L

        /** `hello.ack` の前に `tool_call` が来た場合の、既定のツールのタイムアウト(プロトコルの例の値)。 */
        private const val DEFAULT_TOOL_TIMEOUT_MS = 15_000L

        /** サーバーのタイムアウトより、これだけ早く打ち切って、エラーを返す。 */
        const val TOOL_TIMEOUT_MARGIN_MS = 1_000L
        private const val MIN_TOOL_TIMEOUT_MS = 1_000L
    }
}
