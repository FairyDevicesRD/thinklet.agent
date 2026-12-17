package ai.fd.thinklet.app.agent.domain.statemachine

import ai.fd.thinklet.app.agent.domain.model.ConversationState
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Connecting
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Disconnected
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Listening
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Speaking
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Standby
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Thinking

/** サーバーの `state`(`protocol/01-protocol.md` §3.4)。 */
enum class AgentPhase {
    Listening,
    Thinking,
    Speaking,
}

enum class EndedReason {
    IdleTimeout,
    Error,
    ClientRequest,
    Preempted,
}

/** 装着者への通知音。 */
enum class Cue {
    ConversationStart,
    ConversationEnd,
    Failure,
    Disconnected,

    /** カメラを使うツール(撮影、録画)を実行した。他のデバイスからの操作でも鳴らす。 */
    CameraAction,

    /** 切断の後に、再接続できた(音声案内のとき)。 */
    Reconnected,

    /** 同じグループの別のデバイスが会話中で、会話を始められなかった(`error(busy)`)。 */
    Busy,
}

sealed interface Event {
    data object CenterSinglePress : Event

    data object CenterLongPress : Event

    data object ConnectionReady : Event

    data object ConnectionLost : Event

    data object ConversationStarted : Event

    data object StartTimedOut : Event

    data class AgentStateChanged(val phase: AgentPhase) : Event

    data class ConversationEnded(val reason: EndedReason) : Event

    data class ServerError(val code: String, val fatal: Boolean) : Event

    /** マイクを始められなかった、または、会話の途中で読み取りが止まった。 */
    data object CaptureFailed : Event
}

/** 状態機械が、呼び出し側に依頼する操作。実行は呼び出し側(`AgentService`)が行う。 */
sealed interface Effect {
    data object SendStart : Effect

    data object SendStop : Effect

    data object SendInterrupt : Effect

    data object StartCapture : Effect

    data object StopCapture : Effect

    data object FlushPlayback : Effect

    data object ArmStartTimeout : Effect

    data object CancelStartTimeout : Effect

    data class PlayCue(val cue: Cue) : Effect

    /** 音声案内を話す(会話の外でだけ話す。実行する側が確認する)。 */
    data class Speak(val phrase: VoicePhrase) : Effect
}

data class Transition(val state: ConversationState, val effects: List<Effect> = emptyList())

/**
 * 会話の状態機械。副作用を持たない純粋な関数。
 * - マイクは、`conversation.started` を受けるまで動かさない(`StartCapture` は、Connecting → Listening でだけ出る)。
 * - `Thinking` は表示用。マイクの開閉などの動作は `Speaking` / `Listening` にだけ依存させる。
 */
object ConversationStateMachine {
    /** 開始に失敗したと見なすサーバーのエラー(Connecting 中に届いたら、Standby へ戻る)。 */
    private val startFailureCodes = setOf("live_unavailable", "unsupported", "internal")

    /** 開始の拒否(`error(busy)`。`protocol/01-protocol.md` §3.2、§7.3)。 */
    private const val CODE_BUSY = "busy"

    fun reduce(state: ConversationState, event: Event): Transition =
        when (event) {
            Event.ConnectionReady ->
                if (state == Disconnected) Transition(Standby) else Transition(state)

            Event.ConnectionLost -> disconnect(state)

            Event.CenterSinglePress ->
                when (state) {
                    Standby ->
                        Transition(Connecting, listOf(Effect.SendStart, Effect.ArmStartTimeout))
                    Listening,
                    Thinking,
                    Speaking ->
                        Transition(state, listOf(Effect.SendInterrupt, Effect.FlushPlayback))
                    Connecting,
                    Disconnected -> Transition(state)
                }

            Event.CenterLongPress ->
                when (state) {
                    Connecting ->
                        Transition(Standby, listOf(Effect.CancelStartTimeout, Effect.SendStop))
                    Listening,
                    Thinking,
                    Speaking ->
                        Transition(
                            Standby,
                            // マイクを先に止めてから stop を送る(stop の後に、マイクのフレームが出ないように)
                            listOf(
                                Effect.StopCapture,
                                Effect.SendStop,
                                Effect.FlushPlayback,
                                Effect.PlayCue(Cue.ConversationEnd),
                            ),
                        )
                    Standby,
                    Disconnected -> Transition(state)
                }

            Event.ConversationStarted ->
                when (state) {
                    Connecting ->
                        Transition(
                            Listening,
                            listOf(
                                Effect.CancelStartTimeout,
                                Effect.StartCapture,
                                Effect.PlayCue(Cue.ConversationStart),
                            ),
                        )
                    else -> Transition(state)
                }

            Event.StartTimedOut ->
                when (state) {
                    Connecting ->
                        Transition(Standby, listOf(Effect.SendStop, Effect.PlayCue(Cue.Failure)))
                    else -> Transition(state) // 古いタイマー
                }

            is Event.AgentStateChanged ->
                when (state) {
                    Listening,
                    Thinking,
                    Speaking ->
                        Transition(
                            when (event.phase) {
                                AgentPhase.Listening -> Listening
                                AgentPhase.Thinking -> Thinking
                                AgentPhase.Speaking -> Speaking
                            }
                        )
                    else -> Transition(state)
                }

            is Event.ConversationEnded ->
                when {
                    // 自分の stop への確認。stop の直後に start した場合に、新しい会話を壊さないよう、常に無視する
                    event.reason == EndedReason.ClientRequest -> Transition(state)
                    state == Connecting ->
                        Transition(
                            Standby,
                            listOf(Effect.CancelStartTimeout, Effect.PlayCue(Cue.Failure)),
                        )
                    state == Listening || state == Thinking || state == Speaking ->
                        Transition(
                            Standby,
                            listOf(
                                Effect.StopCapture,
                                Effect.FlushPlayback,
                                Effect.PlayCue(
                                    if (event.reason == EndedReason.Error) Cue.Failure
                                    else Cue.ConversationEnd
                                ),
                            ),
                        )
                    else -> Transition(state)
                }

            Event.CaptureFailed ->
                when (state) {
                    Listening,
                    Thinking,
                    Speaking ->
                        Transition(
                            Standby,
                            listOf(
                                Effect.StopCapture,
                                Effect.SendStop,
                                Effect.FlushPlayback,
                                Effect.PlayCue(Cue.Failure),
                            ),
                        )
                    else -> Transition(state)
                }

            is Event.ServerError ->
                when {
                    event.fatal -> disconnect(state)
                    // busy は、conversation.start の拒否。started も ended も来ないので、stop
                    // は送らない(開始のタイマーだけ止める)。
                    // 会話中や待機中に届いても(古い応答など)、何もしない
                    state == Connecting && event.code == CODE_BUSY ->
                        Transition(
                            Standby,
                            listOf(
                                Effect.CancelStartTimeout,
                                Effect.PlayCue(Cue.Busy),
                                Effect.Speak(VoicePhrase.Busy),
                            ),
                        )
                    state == Connecting && event.code in startFailureCodes ->
                        Transition(
                            Standby,
                            listOf(Effect.CancelStartTimeout, Effect.PlayCue(Cue.Failure)),
                        )
                    else -> Transition(state)
                }
        }

    /** 切断(または fatal なエラー)。会話中なら、すぐ会話を終える。再接続は、この外側(接続の層)が行う。 */
    private fun disconnect(state: ConversationState): Transition =
        when (state) {
            Connecting ->
                Transition(
                    Disconnected,
                    listOf(Effect.CancelStartTimeout, Effect.PlayCue(Cue.Disconnected)),
                )
            Listening,
            Thinking,
            Speaking ->
                Transition(
                    Disconnected,
                    listOf(
                        Effect.StopCapture,
                        Effect.FlushPlayback,
                        Effect.PlayCue(Cue.Disconnected),
                    ),
                )
            Standby,
            Disconnected -> Transition(Disconnected)
        }
}
