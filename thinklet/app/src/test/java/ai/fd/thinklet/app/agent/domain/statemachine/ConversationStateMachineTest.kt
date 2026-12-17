package ai.fd.thinklet.app.agent.domain.statemachine

import ai.fd.thinklet.app.agent.domain.model.ConversationState
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Connecting
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Disconnected
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Listening
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Speaking
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Standby
import ai.fd.thinklet.app.agent.domain.model.ConversationState.Thinking
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.ArmStartTimeout
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.CancelStartTimeout
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.FlushPlayback
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.PlayCue
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.SendInterrupt
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.SendStart
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.SendStop
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.Speak
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.StartCapture
import ai.fd.thinklet.app.agent.domain.statemachine.Effect.StopCapture
import ai.fd.thinklet.app.agent.domain.statemachine.Event.AgentStateChanged
import ai.fd.thinklet.app.agent.domain.statemachine.Event.CaptureFailed
import ai.fd.thinklet.app.agent.domain.statemachine.Event.CenterLongPress
import ai.fd.thinklet.app.agent.domain.statemachine.Event.CenterSinglePress
import ai.fd.thinklet.app.agent.domain.statemachine.Event.ConnectionLost
import ai.fd.thinklet.app.agent.domain.statemachine.Event.ConnectionReady
import ai.fd.thinklet.app.agent.domain.statemachine.Event.ConversationEnded
import ai.fd.thinklet.app.agent.domain.statemachine.Event.ConversationStarted
import ai.fd.thinklet.app.agent.domain.statemachine.Event.ServerError
import ai.fd.thinklet.app.agent.domain.statemachine.Event.StartTimedOut
import org.junit.Assert.assertEquals
import org.junit.Test

class ConversationStateMachineTest {
    private fun step(state: ConversationState, event: Event) =
        ConversationStateMachine.reduce(state, event)

    private fun assertStep(
        state: ConversationState,
        event: Event,
        expectedState: ConversationState,
        vararg effects: Effect,
    ) {
        val result = step(state, event)
        assertEquals("$state + $event の次の状態", expectedState, result.state)
        assertEquals("$state + $event の操作", effects.toList(), result.effects)
    }

    private val inConversation = listOf(Listening, Thinking, Speaking)

    // ---- 接続 ----

    @Test
    fun `接続できたら Standby になる`() {
        assertStep(Disconnected, ConnectionReady, Standby)
    }

    @Test
    fun `すでに Standby のときの ConnectionReady は何もしない`() {
        assertStep(Standby, ConnectionReady, Standby)
    }

    // ---- 会話の開始 ----

    @Test
    fun `Standby で center 単押しすると start を送って、Connecting で started を待つ`() {
        assertStep(Standby, CenterSinglePress, Connecting, SendStart, ArmStartTimeout)
    }

    @Test
    fun `started を受けるまでマイクを動かさず、受けたら Listening でマイクを開始する`() {
        assertStep(
            Connecting,
            ConversationStarted,
            Listening,
            CancelStartTimeout,
            StartCapture,
            PlayCue(Cue.ConversationStart),
        )
    }

    @Test
    fun `started が来ないまま時間切れになったら stop を送って Standby へ戻り、失敗の音を鳴らす`() {
        assertStep(Connecting, StartTimedOut, Standby, SendStop, PlayCue(Cue.Failure))
    }

    @Test
    fun `開始に失敗(live_unavailable)したら Standby へ戻り、失敗の音を鳴らす`() {
        assertStep(
            Connecting,
            ServerError(code = "live_unavailable", fatal = false),
            Standby,
            CancelStartTimeout,
            PlayCue(Cue.Failure),
        )
    }

    @Test
    fun `busy を受けたら、stop を送らずに Standby へ戻り、使用中の音と音声案内を出す`() {
        val result = step(Connecting, ServerError(code = "busy", fatal = false))
        assertEquals(Standby, result.state)
        assertEquals(
            listOf(CancelStartTimeout, PlayCue(Cue.Busy), Speak(VoicePhrase.Busy)),
            result.effects,
        )
        assertEquals("busy の後に ended は来ないので、stop は送らない", false, SendStop in result.effects)
        assertEquals("マイクは動かさない", false, StartCapture in result.effects)
    }

    @Test
    fun `使用中の音は、失敗・切断の音と違う`() {
        assertEquals(false, Cue.Busy == Cue.Failure || Cue.Busy == Cue.Disconnected)
    }

    @Test
    fun `Connecting 以外で届いた busy は、何もしない`() {
        for (state in ConversationState.entries - Connecting) {
            assertStep(state, ServerError(code = "busy", fatal = false), state)
        }
    }

    @Test
    fun `未知の code の fatal でないエラーは、開始待ちのまま、何もしない(タイマーも止めない)`() {
        assertStep(Connecting, ServerError(code = "some_future_code", fatal = false), Connecting)
    }

    @Test
    fun `Connecting 中の center 長押しは、開始を取り消す`() {
        assertStep(Connecting, CenterLongPress, Standby, CancelStartTimeout, SendStop)
    }

    @Test
    fun `Connecting 中の center 単押しは無視する`() {
        assertStep(Connecting, CenterSinglePress, Connecting)
    }

    // ---- 会話中のボタン ----

    @Test
    fun `会話中の center 単押しは interrupt を送り、ローカルの再生キューも破棄する`() {
        for (state in inConversation) {
            assertStep(state, CenterSinglePress, state, SendInterrupt, FlushPlayback)
        }
    }

    @Test
    fun `会話中の center 長押しは stop を送り、マイクを止めて Standby へ戻る`() {
        for (state in inConversation) {
            // マイクを先に止めてから stop を送る(stop の後に 0x01 が出ないように)
            assertStep(
                state,
                CenterLongPress,
                Standby,
                StopCapture,
                SendStop,
                FlushPlayback,
                PlayCue(Cue.ConversationEnd),
            )
        }
    }

    @Test
    fun `マイクが失敗したら、マイクを止めて stop を送り、失敗の音を鳴らして Standby へ戻る`() {
        for (state in inConversation) {
            assertStep(
                state,
                CaptureFailed,
                Standby,
                StopCapture,
                SendStop,
                FlushPlayback,
                PlayCue(Cue.Failure),
            )
        }
    }

    @Test
    fun `会話の外でのマイクの失敗は無視する`() {
        for (state in listOf(Disconnected, Standby, Connecting)) {
            assertStep(state, CaptureFailed, state)
        }
    }

    @Test
    fun `Standby の center 長押しは何もしない`() {
        assertStep(Standby, CenterLongPress, Standby)
    }

    @Test
    fun `切断中のボタンは何もしない`() {
        assertStep(Disconnected, CenterSinglePress, Disconnected)
        assertStep(Disconnected, CenterLongPress, Disconnected)
    }

    // ---- サーバーの state ----

    @Test
    fun `会話中はサーバーの state に従う`() {
        assertStep(Listening, AgentStateChanged(AgentPhase.Thinking), Thinking)
        assertStep(Thinking, AgentStateChanged(AgentPhase.Speaking), Speaking)
        assertStep(Speaking, AgentStateChanged(AgentPhase.Listening), Listening)
        assertStep(Listening, AgentStateChanged(AgentPhase.Speaking), Speaking) // thinking は省略されうる
    }

    @Test
    fun `会話の外で届いた state は無視する`() {
        assertStep(Standby, AgentStateChanged(AgentPhase.Speaking), Standby)
        assertStep(Connecting, AgentStateChanged(AgentPhase.Speaking), Connecting)
        assertStep(Disconnected, AgentStateChanged(AgentPhase.Listening), Disconnected)
    }

    // ---- 会話の終了 ----

    @Test
    fun `サーバーが会話を終えたら、マイクを止めて Standby へ戻る`() {
        for (state in inConversation) {
            for (reason in listOf(EndedReason.IdleTimeout, EndedReason.Preempted)) {
                assertStep(
                    state,
                    ConversationEnded(reason),
                    Standby,
                    StopCapture,
                    FlushPlayback,
                    PlayCue(Cue.ConversationEnd),
                )
            }
        }
    }

    @Test
    fun `エラーによる終了は、失敗の音を鳴らす`() {
        assertStep(
            Speaking,
            ConversationEnded(EndedReason.Error),
            Standby,
            StopCapture,
            FlushPlayback,
            PlayCue(Cue.Failure),
        )
    }

    @Test
    fun `すでに Standby のときの終了通知は何もしない(冪等)`() {
        assertStep(Standby, ConversationEnded(EndedReason.IdleTimeout), Standby)
    }

    @Test
    fun `client_request の終了は、自分の stop への確認なので、常に無視する`() {
        // stop → すぐ start した直後に、前の stop の確認が届いても、新しい会話を壊さない
        assertStep(Standby, ConversationEnded(EndedReason.ClientRequest), Standby)
        assertStep(Connecting, ConversationEnded(EndedReason.ClientRequest), Connecting)
        assertStep(Listening, ConversationEnded(EndedReason.ClientRequest), Listening)
    }

    @Test
    fun `Connecting 中に会話が終わったら(他のデバイスが割り込んだなど)、Standby へ戻り、失敗の音を鳴らす`() {
        // 装着者は center を押したのに、開始音が鳴らないままでは、ボタンが効かなかったように見える
        for (reason in listOf(EndedReason.Preempted, EndedReason.IdleTimeout, EndedReason.Error)) {
            assertStep(
                Connecting,
                ConversationEnded(reason),
                Standby,
                CancelStartTimeout,
                PlayCue(Cue.Failure),
            )
        }
    }

    // ---- 切断 ----

    @Test
    fun `会話中に切断したら、すぐ会話を終えて Disconnected になる`() {
        for (state in inConversation) {
            assertStep(
                state,
                ConnectionLost,
                Disconnected,
                StopCapture,
                FlushPlayback,
                PlayCue(Cue.Disconnected),
            )
        }
    }

    @Test
    fun `Connecting 中に切断したら、タイマーを止めて Disconnected になる`() {
        assertStep(
            Connecting,
            ConnectionLost,
            Disconnected,
            CancelStartTimeout,
            PlayCue(Cue.Disconnected),
        )
    }

    @Test
    fun `Standby で切断しても、音は鳴らさない(音は再接続の層が決める)`() {
        assertStep(Standby, ConnectionLost, Disconnected)
        assertStep(Disconnected, ConnectionLost, Disconnected)
    }

    @Test
    fun `会話中の fatal なエラーは、切断の前でも会話を終える`() {
        assertStep(
            Speaking,
            ServerError(code = "internal", fatal = true),
            Disconnected,
            StopCapture,
            FlushPlayback,
            PlayCue(Cue.Disconnected),
        )
    }

    @Test
    fun `会話中の fatal でないエラーは、状態を変えない`() {
        assertStep(Listening, ServerError(code = "tool_timeout", fatal = false), Listening)
    }

    // ---- 全体の性質 ----

    @Test
    fun `マイクは、会話中の状態のときだけ動いている`() {
        // すべての状態とイベントの組み合わせで、StartCapture は Listening になる遷移でだけ出る
        val states = ConversationState.entries
        val events =
            listOf(
                CenterSinglePress,
                CenterLongPress,
                ConnectionReady,
                ConnectionLost,
                ConversationStarted,
                StartTimedOut,
                AgentStateChanged(AgentPhase.Listening),
                AgentStateChanged(AgentPhase.Speaking),
                AgentStateChanged(AgentPhase.Thinking),
                ConversationEnded(EndedReason.IdleTimeout),
                ConversationEnded(EndedReason.Error),
                ConversationEnded(EndedReason.ClientRequest),
                CaptureFailed,
                ServerError("live_unavailable", false),
                ServerError("internal", true),
                ServerError("busy", false),
            )
        for (state in states) {
            for (event in events) {
                val result = step(state, event)
                if (StartCapture in result.effects) {
                    assertEquals("$state + $event", Connecting, state)
                    assertEquals("$state + $event", ConversationStarted, event)
                    assertEquals(Listening, result.state)
                }
            }
        }
    }

    @Test
    fun `Connecting のとき、started 以外では StartCapture を出さない`() {
        assertEquals(false, StartCapture in step(Standby, CenterSinglePress).effects)
    }
}
