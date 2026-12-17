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
import ai.fd.thinklet.app.agent.data.ws.AudioDown
import ai.fd.thinklet.app.agent.data.ws.ConnectionEvent
import ai.fd.thinklet.app.agent.data.ws.EndReason
import ai.fd.thinklet.app.agent.data.ws.ServerMessage
import ai.fd.thinklet.app.agent.data.ws.VideoLimits
import ai.fd.thinklet.app.agent.domain.demo.SpeakerRole
import ai.fd.thinklet.app.agent.domain.demo.ToolLogEntry
import ai.fd.thinklet.app.agent.domain.model.ConversationState
import ai.fd.thinklet.app.agent.domain.statemachine.Cue
import ai.fd.thinklet.app.agent.domain.statemachine.VoicePhrase
import ai.fd.thinklet.app.agent.domain.tool.AgentTool
import ai.fd.thinklet.app.agent.domain.tool.ToolRegistry
import ai.fd.thinklet.app.agent.domain.tool.ToolResult
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.receiveAsFlow
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeConnection : AgentConnection {
    val inbox = Channel<ConnectionEvent>(Channel.UNLIMITED)
    override val events: Flow<ConnectionEvent> = inbox.receiveAsFlow()
    val sentTexts = mutableListOf<String>()
    val sentAudio = mutableListOf<ByteArray>()
    var started = false

    override fun start(scope: CoroutineScope) {
        started = true
    }

    override fun stop() {
        started = false
    }

    var reconnectCount = 0

    override fun reconnect() {
        reconnectCount++
    }

    /** 送った順(テキストは type、スナップショットは "snapshot")。 */
    val order = mutableListOf<String>()

    override fun sendText(text: String): Boolean {
        sentTexts += text
        order += Regex("\"type\":\"([^\"]+)\"").find(text)!!.groupValues[1]
        return true
    }

    override fun sendMicAudio(pcm: ByteArray): Boolean {
        sentAudio += pcm
        return true
    }

    val sentVideo = mutableListOf<ByteArray>()
    val sentSnapshots = mutableListOf<ByteArray>()

    override fun sendVideoFrame(jpeg: ByteArray): Boolean {
        sentVideo += jpeg
        return true
    }

    override fun sendSnapshot(jpeg: ByteArray): Boolean {
        sentSnapshots += jpeg
        order += "snapshot"
        return true
    }

    fun types(): List<String> =
        sentTexts.map { Regex("\"type\":\"([^\"]+)\"").find(it)!!.groupValues[1] }
}

private class FakeMic : MicSource {
    var running = false
    var startCount = 0
    var canStart = true
    private var onFrame: ((ByteArray) -> Unit)? = null
    private var onError: (() -> Unit)? = null

    override fun start(onFrame: (ByteArray) -> Unit, onError: () -> Unit): Boolean {
        if (!canStart) return false
        running = true
        startCount++
        this.onFrame = onFrame
        this.onError = onError
        return true
    }

    override fun stop() {
        running = false
        onFrame = null
        onError = null
    }

    fun emit(pcm: ByteArray) {
        onFrame?.invoke(pcm)
    }

    fun fail() {
        onError?.invoke()
    }
}

private class FakePlayback : AudioPlayback {
    val written = mutableListOf<ByteArray>()
    var flushCount = 0
    var releaseCount = 0
    var failNextFlush = false

    override fun write(pcm: ByteArray) {
        written += pcm
    }

    override fun flush() {
        flushCount++
        if (failNextFlush) {
            failNextFlush = false
            throw IllegalStateException("flush failed")
        }
    }

    override fun release() {
        releaseCount++
    }
}

private class FakeSession : AudioSessionControl {
    var entered = 0
    var exited = 0

    override fun enter() {
        entered++
    }

    override fun exit() {
        exited++
    }
}

private class FakeVideo : VideoStreamPort {
    var running = false
    var startCount = 0
    private var onFrame: ((ByteArray) -> Unit)? = null

    override fun start(onFrame: (ByteArray) -> Unit) {
        running = true
        startCount++
        this.onFrame = onFrame
    }

    override fun stop() {
        running = false
        onFrame = null
    }

    fun emit(jpeg: ByteArray) {
        onFrame?.invoke(jpeg)
    }
}

private class FakeDemo : DemoSink {
    val events = mutableListOf<String>()
    val transcripts = mutableListOf<Triple<Int, SpeakerRole, String>>()
    val toolLog = mutableListOf<ToolLogEntry>()
    val frames = mutableListOf<ByteArray>()

    override fun onConversationStarted() {
        events += "started"
    }

    override fun onTranscript(turnId: Int, role: SpeakerRole, text: String) {
        transcripts += Triple(turnId, role, text)
    }

    override fun onToolExecuted(entry: ToolLogEntry) {
        toolLog += entry
    }

    override fun onFrame(jpeg: ByteArray) {
        frames += jpeg
    }

    override fun onCameraStopped() {
        events += "camera_stopped"
    }
}

private class FakeVoice : VoicePrompter {
    val spoken = mutableListOf<VoicePhrase>()
    var stopCount = 0

    /** 呼ばれた順("stop" と、話した案内)。 */
    val order = mutableListOf<String>()

    override fun speak(phrase: VoicePhrase) {
        spoken += phrase
        order += "speak:$phrase"
    }

    override fun stop() {
        stopCount++
        order += "stop"
    }
}

private class FakeCues : CuePlayer {
    val played = mutableListOf<Cue>()

    /** `playAndAwait` が、鳴り終わるまでにかかる時間(仮想時間)。 */
    var awaitMs = 0L

    override fun play(cue: Cue) {
        played += cue
    }

    override suspend fun playAndAwait(cue: Cue) {
        played += cue
        delay(awaitMs)
    }
}

private class FakeTool(
    override val name: String,
    private val delayMs: Long = 0,
    override val remote: Boolean = true,
) : AgentTool {
    override val usesCamera: Boolean = name.startsWith("camera")
    override val description = "fake"
    override val parametersSchema = buildJsonObject { put("type", "object") }
    var calls = 0

    /** 実行の瞬間に、呼び出される(通知音が、実行の前に鳴っていることの確認に使う)。 */
    var onExecute: (() -> Unit)? = null

    override suspend fun execute(args: JsonObject): ToolResult {
        calls++
        onExecute?.invoke()
        if (delayMs > 0) delay(delayMs)
        return ToolResult.Ok(buildJsonObject { put("done", name) })
    }
}

@OptIn(ExperimentalCoroutinesApi::class)
class AgentControllerTest {
    private class Rig(scope: TestScope) {
        val connection = FakeConnection()
        val mic = FakeMic()
        val playback = FakePlayback()
        val session = FakeSession()
        val cues = FakeCues()
        val video = FakeVideo()
        val voice = FakeVoice()
        val demo = FakeDemo()
        val videoSettings = VideoSettings()
        val quick = FakeTool("quick")
        val slow = FakeTool("slow", delayMs = 20_000)
        val localOnly = FakeTool("local_only", remote = false)
        val camera = FakeTool("camera_tool")

        // take_snapshot のように、実行の中でスナップショットを送ってから、結果を返すツール
        val snapshotLike =
            object : AgentTool {
                override val name = "snapshot_like"
                override val description = "fake"
                override val remote = false
                override val parametersSchema = buildJsonObject { put("type", "object") }

                override suspend fun execute(args: JsonObject): ToolResult {
                    connection.sendSnapshot(byteArrayOf(1, 2, 3))
                    return ToolResult.Ok(buildJsonObject { put("bytes", 3) })
                }
            }
        val controller =
            AgentController(
                connection,
                mic,
                playback,
                session,
                cues,
                ToolRegistry(listOf(quick, slow, localOnly, camera, snapshotLike)),
                video,
                videoSettings,
                voice,
                demo,
            )

        init {
            controller.start(scope.backgroundScope)
        }

        fun receive(event: ConnectionEvent) {
            connection.inbox.trySend(event)
        }

        fun receive(message: ServerMessage) = receive(ConnectionEvent.Message(message))
    }

    private val ack =
        ServerMessage.HelloAck("s-1", AudioDown("pcm16", 24000, 1, null), null, 15000, 120000)

    private fun TestScope.rig(): Rig = Rig(this)

    /** Standby まで進める */
    private fun TestScope.standbyRig(): Rig {
        val rig = rig()
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        return rig
    }

    /** 会話中(Listening)まで進める */
    private fun TestScope.listeningRig(): Rig {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.ConversationStarted("open"))
        runCurrent()
        return rig
    }

    @Test
    fun `接続して hello ack を受けたら Standby になる`() = runTest {
        val rig = rig()
        assertTrue(rig.connection.started)
        assertEquals(ConversationState.Disconnected, rig.controller.state.value)
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
    }

    @Test
    fun `Standby で center 単押しすると conversation start を送るが、マイクはまだ動かさない`() = runTest {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        assertEquals(ConversationState.Connecting, rig.controller.state.value)
        assertEquals(listOf("conversation.start"), rig.connection.types())
        assertFalse(rig.mic.running)
        assertEquals(0, rig.session.entered)
    }

    @Test
    fun `started を受けたら Listening になり、マイクを開始して、音を鳴らす`() = runTest {
        val rig = listeningRig()
        assertEquals(ConversationState.Listening, rig.controller.state.value)
        assertTrue(rig.mic.running)
        assertEquals(1, rig.session.entered)
        assertEquals(listOf(Cue.ConversationStart), rig.cues.played)
    }

    @Test
    fun `マイクのフレームは、会話中だけサーバーへ送る`() = runTest {
        val rig = standbyRig()
        rig.mic.emit(byteArrayOf(9)) // 会話の外では、マイクは動いていない
        assertEquals(0, rig.connection.sentAudio.size)
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.ConversationStarted("open"))
        runCurrent()
        rig.mic.emit(byteArrayOf(1, 2))
        assertEquals(1, rig.connection.sentAudio.size)
        assertArrayEquals(byteArrayOf(1, 2), rig.connection.sentAudio[0])
    }

    @Test
    fun `映像は、started を受けてから送り始め、会話が終わったら止める`() = runTest {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        assertFalse("started の前は、カメラを動かさない", rig.video.running)
        rig.receive(ServerMessage.ConversationStarted("open"))
        runCurrent()
        assertTrue(rig.video.running)
        rig.video.emit(byteArrayOf(7, 7))
        assertEquals(1, rig.connection.sentVideo.size)
        assertArrayEquals(byteArrayOf(7, 7), rig.connection.sentVideo[0])
        rig.controller.onCenterLongPress()
        runCurrent()
        assertFalse(rig.video.running)
        rig.video.emit(byteArrayOf(8)) // 止めた後のフレームは届かない
        assertEquals(1, rig.connection.sentVideo.size)
    }

    @Test
    fun `サーバーが会話を終えたり、切断したりしたときも、映像を止める`() = runTest {
        val ended = listeningRig()
        ended.receive(ServerMessage.ConversationEnded(EndReason.IdleTimeout))
        runCurrent()
        assertFalse(ended.video.running)
        val lost = listeningRig()
        lost.receive(ConnectionEvent.Lost(1006, "x", false))
        runCurrent()
        assertFalse(lost.video.running)
    }

    @Test
    fun `hello ack の video の上限を、映像の設定に反映する`() = runTest {
        val rig = rig()
        val ackWithVideo =
            ack.copy(
                video = VideoLimits(fps = 2, maxEdge = 480, snapshotMaxEdge = 960, jpegQuality = 50)
            )
        rig.receive(ConnectionEvent.Ready(ackWithVideo))
        runCurrent()
        assertEquals(2, rig.videoSettings.limits.fps)
        assertEquals(480, rig.videoSettings.streamMaxEdge)
        assertEquals(960, rig.videoSettings.snapshotMaxEdge)
    }

    @Test
    fun `サーバーの state に従い、Speaking のあいだに届いた音声を再生する`() = runTest {
        val rig = listeningRig()
        rig.receive(ServerMessage.State(AgentState.Speaking))
        runCurrent()
        assertEquals(ConversationState.Speaking, rig.controller.state.value)
        rig.receive(ConnectionEvent.AgentAudio(byteArrayOf(5, 6)))
        runCurrent()
        assertEquals(1, rig.playback.written.size)
        rig.receive(ServerMessage.State(AgentState.Listening))
        runCurrent()
        assertEquals(ConversationState.Listening, rig.controller.state.value)
    }

    @Test
    fun `会話の外で届いた音声は再生しない`() = runTest {
        val rig = standbyRig()
        rig.receive(ConnectionEvent.AgentAudio(byteArrayOf(5, 6)))
        runCurrent()
        assertEquals(0, rig.playback.written.size)
    }

    @Test
    fun `会話中の center 単押しは interrupt を送り、再生キューを破棄する`() = runTest {
        val rig = listeningRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        assertEquals("interrupt", rig.connection.types().last())
        assertEquals(1, rig.playback.flushCount)
        assertEquals(ConversationState.Listening, rig.controller.state.value)
    }

    @Test
    fun `audio flush を受けたら、再生キューを破棄する`() = runTest {
        val rig = listeningRig()
        rig.receive(ServerMessage.AudioFlush)
        runCurrent()
        assertEquals(1, rig.playback.flushCount)
    }

    @Test
    fun `会話中の center 長押しは stop を送り、マイクを止めて Standby へ戻る`() = runTest {
        val rig = listeningRig()
        rig.controller.onCenterLongPress()
        runCurrent()
        assertEquals("conversation.stop", rig.connection.types().last())
        assertFalse(rig.mic.running)
        assertEquals(1, rig.session.exited)
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertEquals(Cue.ConversationEnd, rig.cues.played.last())
    }

    @Test
    fun `サーバーが会話を終えたら、マイクを止めて Standby へ戻る`() = runTest {
        val rig = listeningRig()
        rig.receive(ServerMessage.ConversationEnded(EndReason.IdleTimeout))
        runCurrent()
        assertFalse(rig.mic.running)
        assertEquals(ConversationState.Standby, rig.controller.state.value)
    }

    @Test
    fun `started が10秒来なければ stop を送って Standby へ戻る`() = runTest {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        advanceTimeBy(AgentController.START_TIMEOUT_MS - 1)
        runCurrent()
        assertEquals(ConversationState.Connecting, rig.controller.state.value)
        advanceTimeBy(2)
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertEquals("conversation.stop", rig.connection.types().last())
        assertEquals(Cue.Failure, rig.cues.played.last())
        assertFalse(rig.mic.running)
    }

    @Test
    fun `busy を受けたら、stop を送らずに Standby へ戻り、マイクと映像は動かさず、使用中を知らせる`() = runTest {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.Error("busy", "busy", false))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertEquals(listOf("conversation.start"), rig.connection.types())
        assertFalse(rig.mic.running)
        assertFalse(rig.video.running)
        assertEquals(0, rig.session.entered)
        assertTrue(rig.connection.sentAudio.isEmpty())
        assertEquals(Cue.Busy, rig.cues.played.last())
        assertEquals(listOf(VoicePhrase.Busy), rig.voice.spoken)
    }

    @Test
    fun `busy の後は、開始待ちのタイマーが残らない(10秒後に stop も失敗の音も出ない)`() = runTest {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.Error("busy", "busy", false))
        runCurrent()
        advanceTimeBy(AgentController.START_TIMEOUT_MS * 2)
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertEquals(listOf("conversation.start"), rig.connection.types())
        assertEquals(listOf(Cue.Busy), rig.cues.played)
    }

    @Test
    fun `busy の後に、もう一度 conversation start を送って、会話を始められる`() = runTest {
        val rig = standbyRig()
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.Error("busy", "busy", false))
        runCurrent()
        rig.controller.onCenterSinglePress()
        runCurrent()
        assertEquals(ConversationState.Connecting, rig.controller.state.value)
        rig.receive(ServerMessage.ConversationStarted("open"))
        runCurrent()
        assertEquals(ConversationState.Listening, rig.controller.state.value)
        assertEquals(listOf("conversation.start", "conversation.start"), rig.connection.types())
        assertTrue(rig.mic.running)
    }

    @Test
    fun `started を受けたら、開始のタイマーは止まる`() = runTest {
        val rig = listeningRig()
        advanceTimeBy(AgentController.START_TIMEOUT_MS * 2)
        runCurrent()
        assertEquals(ConversationState.Listening, rig.controller.state.value)
        assertEquals(listOf("conversation.start"), rig.connection.types())
    }

    @Test
    fun `会話中に切断したら、マイクを止めて Disconnected になる`() = runTest {
        val rig = listeningRig()
        rig.receive(ConnectionEvent.Lost(code = 1006, reason = "x", authFailed = false))
        runCurrent()
        assertFalse(rig.mic.running)
        assertEquals(ConversationState.Disconnected, rig.controller.state.value)
    }

    @Test
    fun `再接続できたら、また Standby から会話を始められる`() = runTest {
        val rig = listeningRig()
        rig.receive(ConnectionEvent.Lost(1006, "x", false))
        runCurrent()
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        rig.controller.onCenterSinglePress()
        runCurrent()
        assertEquals(ConversationState.Connecting, rig.controller.state.value)
    }

    @Test
    fun `マイクを始められなければ、会話を終える`() = runTest {
        val rig = standbyRig()
        rig.mic.canStart = false
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.ConversationStarted("open"))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertEquals("conversation.stop", rig.connection.types().last())
        assertEquals(Cue.Failure, rig.cues.played.last())
    }

    @Test
    fun `マイクが会話の途中で失敗したら、会話を終える`() = runTest {
        val rig = listeningRig()
        rig.mic.fail()
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertFalse(rig.mic.running)
        assertEquals("conversation.stop", rig.connection.types().last())
        assertEquals(Cue.Failure, rig.cues.played.last())
    }

    @Test
    fun `長押しでは、stop を送る前にマイクを止める`() = runTest {
        val rig = listeningRig()
        rig.controller.onCenterLongPress()
        runCurrent()
        rig.mic.emit(byteArrayOf(1)) // 止めた後のフレームは届かない
        assertEquals(0, rig.connection.sentAudio.count { it.contentEquals(byteArrayOf(1)) })
    }

    @Test
    fun `処理中に例外が出ても、後続のイベントを処理し続ける`() = runTest {
        val rig = listeningRig()
        rig.playback.failNextFlush = true
        rig.controller.onCenterSinglePress() // interrupt → flush が例外
        runCurrent()
        rig.receive(ServerMessage.State(AgentState.Speaking))
        runCurrent()
        assertEquals(ConversationState.Speaking, rig.controller.state.value)
    }

    @Test
    fun `stop したら Disconnected に戻り、再び start して Standby から使える`() = runTest {
        val rig = listeningRig()
        rig.controller.stop()
        assertEquals(ConversationState.Disconnected, rig.controller.state.value)
        assertEquals(1, rig.playback.releaseCount)
        rig.controller.start(backgroundScope)
        assertTrue(rig.connection.started)
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
    }

    private fun toolCall(id: String, name: String) =
        ServerMessage.ToolCall(id, name, JsonObject(emptyMap()), null)

    @Test
    fun `待機中でも tool_call を実行して、tool_result を返す`() = runTest {
        val rig = standbyRig()
        rig.receive(toolCall("c-1", "quick"))
        runCurrent()
        val result = rig.connection.sentTexts.last()
        assertTrue(result.contains("\"type\":\"tool_result\""))
        assertTrue(result.contains("\"call_id\":\"c-1\""))
        assertTrue(result.contains("\"ok\":true"))
        assertTrue(result.contains("\"done\":\"quick\""))
        assertEquals(1, rig.quick.calls)
    }

    @Test
    fun `他のデバイス(origin 付き)からの remote でないツールの呼び出しは、実行せずに拒否する`() = runTest {
        val rig = standbyRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", "アトム")
        rig.receive(ServerMessage.ToolCall("c-9", "local_only", JsonObject(emptyMap()), origin))
        runCurrent()
        val result = rig.connection.sentTexts.last()
        assertTrue(result.contains("\"call_id\":\"c-9\""))
        assertTrue(result.contains("\"ok\":false"))
        assertEquals(0, rig.localOnly.calls)
        // 自分の会話(origin なし)からは実行できる
        rig.receive(ServerMessage.ToolCall("c-10", "local_only", JsonObject(emptyMap()), null))
        runCurrent()
        assertEquals(1, rig.localOnly.calls)
    }

    @Test
    fun `stop したら、実行中のツールを止めて、結果は送らない`() = runTest {
        val rig = standbyRig()
        rig.receive(toolCall("c-5", "slow"))
        runCurrent()
        rig.controller.stop()
        advanceTimeBy(30_000)
        runCurrent()
        assertEquals(0, rig.connection.sentTexts.count { it.contains("tool_result") })
    }

    @Test
    fun `カメラを使うツールは、他のデバイスからの呼び出しでも、通知音を鳴らす`() = runTest {
        val rig = standbyRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", null)
        rig.receive(ServerMessage.ToolCall("c-20", "camera_tool", JsonObject(emptyMap()), origin))
        runCurrent()
        assertEquals(listOf(Cue.CameraAction), rig.cues.played)
        assertEquals(1, rig.camera.calls)
    }

    @Test
    fun `自分の会話(origin なし)から呼ばれたカメラのツールも、通知音を鳴らす`() = runTest {
        val rig = standbyRig()
        rig.receive(ServerMessage.ToolCall("c-24", "camera_tool", JsonObject(emptyMap()), null))
        runCurrent()
        assertEquals(listOf(Cue.CameraAction), rig.cues.played)
    }

    @Test
    fun `通知音は、カメラのツールを実行する前に鳴らす(気づかれずに撮影が始まらない)`() = runTest {
        val rig = standbyRig()
        var cuesAtExecution: List<Cue>? = null
        rig.camera.onExecute = { cuesAtExecution = rig.cues.played.toList() }
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", "アトム")
        rig.receive(ServerMessage.ToolCall("c-25", "camera_tool", JsonObject(emptyMap()), origin))
        runCurrent()
        assertEquals(listOf(Cue.CameraAction), cuesAtExecution)
    }

    @Test
    fun `カメラのツールは、通知音が鳴り終わってから実行する(鳴り終わる前に撮影しない)`() = runTest {
        val rig = standbyRig()
        rig.cues.awaitMs = 300
        rig.receive(ServerMessage.ToolCall("c-26", "camera_tool", JsonObject(emptyMap()), null))
        runCurrent()
        assertEquals("鳴っている間は、まだ実行しない", 0, rig.camera.calls)
        advanceTimeBy(301)
        runCurrent()
        assertEquals(1, rig.camera.calls)
    }

    @Test
    fun `会話中に届いた origin 付きの tool_call も、実行して結果を返す`() = runTest {
        val rig = listeningRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", "アトム")
        rig.receive(ServerMessage.ToolCall("c-26", "quick", JsonObject(emptyMap()), origin))
        runCurrent()
        assertTrue(rig.connection.sentTexts.last().contains("\"call_id\":\"c-26\""))
        assertTrue(rig.connection.sentTexts.last().contains("\"ok\":true"))
        assertEquals(ConversationState.Listening, rig.controller.state.value)
    }

    @Test
    fun `他のデバイスに割り込まれて会話が終わっても(preempted)、待機に戻り、後続の tool_call を実行する`() = runTest {
        val rig = listeningRig()
        rig.receive(ServerMessage.ConversationEnded(EndReason.Preempted))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        assertFalse(rig.mic.running)
        assertFalse(rig.video.running)
        assertEquals("終了の音(失敗の音ではない)", Cue.ConversationEnd, rig.cues.played.last())
        // 以前の stop への確認(client_request)が、あとから届いても、無視する
        rig.receive(ServerMessage.ConversationEnded(EndReason.ClientRequest))
        runCurrent()
        assertEquals(ConversationState.Standby, rig.controller.state.value)
        // 待機中でも、他のデバイスからの呼び出しを実行する
        rig.receive(
            ServerMessage.ToolCall(
                "c-27",
                "quick",
                JsonObject(emptyMap()),
                ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", null),
            )
        )
        runCurrent()
        assertTrue(rig.connection.sentTexts.last().contains("\"ok\":true"))
    }

    // ---- デモ表示(scrcpy)への通知 ----

    @Test
    fun `字幕を、受信するたびにデモ表示へ渡す`() = runTest {
        val rig = listeningRig()
        rig.receive(
            ServerMessage.Transcript(
                1,
                ai.fd.thinklet.app.agent.data.ws.TranscriptRole.User,
                "音量を下げて",
                final = true,
            )
        )
        rig.receive(
            ServerMessage.Transcript(
                1,
                ai.fd.thinklet.app.agent.data.ws.TranscriptRole.Agent,
                "下げ",
                final = false,
            )
        )
        rig.receive(
            ServerMessage.Transcript(
                1,
                ai.fd.thinklet.app.agent.data.ws.TranscriptRole.Agent,
                "下げました",
                final = true,
            )
        )
        runCurrent()
        assertEquals(
            listOf(
                Triple(1, SpeakerRole.User, "音量を下げて"),
                Triple(1, SpeakerRole.Agent, "下げ"),
                Triple(1, SpeakerRole.Agent, "下げました"),
            ),
            rig.demo.transcripts,
        )
    }

    @Test
    fun `会話を始めたら、デモ表示に新しい会話を知らせる`() = runTest {
        val rig = listeningRig()
        assertEquals(listOf("started"), rig.demo.events)
    }

    @Test
    fun `送ったフレームを、デモ表示へ渡し、会話が終わったら、カメラの停止を知らせる`() = runTest {
        val rig = listeningRig()
        rig.video.emit(byteArrayOf(5, 5))
        assertEquals(1, rig.demo.frames.size)
        assertArrayEquals(byteArrayOf(5, 5), rig.demo.frames[0])
        rig.controller.onCenterLongPress()
        runCurrent()
        assertEquals("camera_stopped", rig.demo.events.last())
    }

    @Test
    fun `ツールの実行を、日本語のログとしてデモ表示へ渡す(自分の会話)`() = runTest {
        val rig = standbyRig()
        rig.receive(ServerMessage.ToolCall("c-40", "quick", JsonObject(emptyMap()), null))
        runCurrent()
        assertEquals(listOf(ToolLogEntry("quick を実行しました", ok = true)), rig.demo.toolLog)
    }

    @Test
    fun `他のデバイスから呼ばれたツールは、呼び名つきでログに出す`() = runTest {
        val rig = standbyRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", "アトム")
        rig.receive(ServerMessage.ToolCall("c-41", "camera_tool", JsonObject(emptyMap()), origin))
        runCurrent()
        assertEquals("アトムからcamera_tool の実行を受けました", rig.demo.toolLog.single().text)
    }

    @Test
    fun `呼び名が無い他のデバイスは、デバイスIDで表す`() = runTest {
        val rig = standbyRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", null)
        rig.receive(ServerMessage.ToolCall("c-42", "camera_tool", JsonObject(emptyMap()), origin))
        runCurrent()
        assertTrue(rig.demo.toolLog.single().text.startsWith("esp32-001から"))
    }

    @Test
    fun `失敗したツールは、失敗として、理由つきでログに出す`() = runTest {
        val rig = standbyRig()
        rig.receive(ServerMessage.ToolCall("c-43", "nope", JsonObject(emptyMap()), null))
        runCurrent()
        val entry = rig.demo.toolLog.single()
        assertFalse(entry.ok)
        assertTrue(entry.text.contains("unknown tool"))
    }

    // ---- 音声案内(会話の外で、接続の問題を話す) ----

    private val grace = AgentController.ANNOUNCE_GRACE_MS

    @Test
    fun `待機中に切れて、猶予のあいだに直らなければ、切断の音と音声案内`() = runTest {
        val rig = standbyRig()
        rig.receive(ConnectionEvent.Lost(1006, "x", authFailed = false, wasReady = true))
        runCurrent()
        assertEquals(ConversationState.Disconnected, rig.controller.state.value)
        advanceTimeBy(grace - 1)
        runCurrent()
        assertEquals("猶予のあいだは、話さない", emptyList<VoicePhrase>(), rig.voice.spoken)
        advanceTimeBy(2)
        runCurrent()
        assertEquals(listOf(VoicePhrase.Disconnected), rig.voice.spoken)
        assertEquals(listOf(Cue.Disconnected), rig.cues.played)
    }

    @Test
    fun `猶予のあいだに直った(瞬断)なら、何も話さない`() = runTest {
        val rig = standbyRig()
        rig.receive(
            ConnectionEvent.Lost(
                1011,
                "keepalive ping timeout",
                authFailed = false,
                wasReady = true,
            )
        )
        runCurrent()
        advanceTimeBy(1_000)
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        advanceTimeBy(grace * 3)
        runCurrent()
        assertEquals(emptyList<VoicePhrase>(), rig.voice.spoken)
        assertEquals(emptyList<Cue>(), rig.cues.played)
    }

    @Test
    fun `話した後に直ったら、接続しましたと知らせる`() = runTest {
        val rig = standbyRig()
        rig.receive(ConnectionEvent.Lost(1006, "x", authFailed = false, wasReady = true))
        runCurrent()
        advanceTimeBy(grace + 1)
        runCurrent()
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        assertEquals(listOf(VoicePhrase.Disconnected, VoicePhrase.Reconnected), rig.voice.spoken)
        assertEquals(Cue.Reconnected, rig.cues.played.last())
    }

    @Test
    fun `猶予の直後に直った(サーバーの再起動など)ときは、話している途中の切断の案内を止めてから、接続しましたと話す`() = runTest {
        val rig = standbyRig()
        rig.receive(ConnectionEvent.Lost(1012, "", authFailed = false, wasReady = true))
        runCurrent()
        advanceTimeBy(grace + 1)
        runCurrent()
        rig.voice.order.clear()
        rig.receive(ConnectionEvent.Ready(ack)) // 切断の案内を話し始めた直後に、直る
        runCurrent()
        assertEquals(listOf("stop", "speak:${VoicePhrase.Reconnected}"), rig.voice.order)
    }

    @Test
    fun `起動して最初の接続では、知らせない`() = runTest {
        val rig = standbyRig()
        assertEquals(emptyList<VoicePhrase>(), rig.voice.spoken)
        assertEquals(emptyList<Cue>(), rig.cues.played)
    }

    @Test
    fun `サーバーに繋がらない(再試行が続く)ときは、1回だけ話す`() = runTest {
        val rig = rig() // 起動直後で、まだ接続できていない
        repeat(4) {
            rig.receive(
                ConnectionEvent.Lost(
                    null,
                    "Failed to connect",
                    authFailed = false,
                    wasReady = false,
                )
            )
            runCurrent()
            advanceTimeBy(grace + 1)
            runCurrent()
        }
        assertEquals(listOf(VoicePhrase.ConnectFailed), rig.voice.spoken)
    }

    @Test
    fun `認証に失敗したら、設定を確認する音声案内`() = runTest {
        val rig = rig()
        rig.receive(ConnectionEvent.Lost(401, "Unauthorized", authFailed = true, wasReady = false))
        runCurrent()
        advanceTimeBy(grace + 1)
        runCurrent()
        assertEquals(listOf(VoicePhrase.AuthFailed), rig.voice.spoken)
        assertEquals(listOf(Cue.Failure), rig.cues.played)
    }

    @Test
    fun `会話中に切れたら、状態機械が切断の音を鳴らし、猶予の後に音声案内だけ話す(音は二重に鳴らさない)`() = runTest {
        val rig = listeningRig()
        rig.cues.played.clear()
        rig.receive(ConnectionEvent.Lost(1006, "x", authFailed = false, wasReady = true))
        runCurrent()
        assertEquals(listOf(Cue.Disconnected), rig.cues.played)
        advanceTimeBy(grace + 1)
        runCurrent()
        assertEquals(listOf(VoicePhrase.Disconnected), rig.voice.spoken)
        assertEquals(listOf(Cue.Disconnected), rig.cues.played)
    }

    @Test
    fun `会話を始めるとき、話している途中や、順番待ちの音声案内を止める(エージェントの声やマイクと重ならない)`() = runTest {
        val rig = standbyRig()
        assertEquals(0, rig.voice.stopCount)
        rig.controller.onCenterSinglePress()
        runCurrent()
        assertEquals(1, rig.voice.stopCount)
    }

    @Test
    fun `stop したら、音声案内も止める`() = runTest {
        val rig = standbyRig()
        rig.controller.stop()
        assertTrue(rig.voice.stopCount >= 1)
    }

    @Test
    fun `stop → start したあとの切断も、話す(前の猶予の状態を引きずらない)`() = runTest {
        val rig = standbyRig()
        rig.receive(ConnectionEvent.Lost(1006, "x", authFailed = false, wasReady = true)) // 猶予の途中で
        runCurrent()
        rig.controller.stop()
        rig.controller.start(backgroundScope)
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        rig.receive(ConnectionEvent.Lost(1006, "x", authFailed = false, wasReady = true))
        runCurrent()
        advanceTimeBy(grace + 1)
        runCurrent()
        assertEquals(listOf(VoicePhrase.Disconnected), rig.voice.spoken)
    }

    @Test
    fun `会話中は、音声案内を話さない`() = runTest {
        // 切断の猶予のあいだに再接続して、会話を始めた場合など、会話中に話す時刻が来ても話さない
        val rig = standbyRig()
        rig.receive(ConnectionEvent.Lost(1006, "x", authFailed = false, wasReady = true))
        runCurrent()
        advanceTimeBy(grace - 100)
        rig.receive(ConnectionEvent.Ready(ack))
        runCurrent()
        rig.controller.onCenterSinglePress()
        runCurrent()
        rig.receive(ServerMessage.ConversationStarted("open"))
        runCurrent()
        advanceTimeBy(grace * 2)
        runCurrent()
        assertEquals(emptyList<VoicePhrase>(), rig.voice.spoken)
    }

    @Test
    fun `カメラを使わないツールは、他のデバイスからの呼び出しでも、無音`() = runTest {
        val rig = standbyRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", "アトム")
        rig.receive(ServerMessage.ToolCall("c-21", "quick", JsonObject(emptyMap()), origin))
        runCurrent()
        assertEquals(emptyList<Cue>(), rig.cues.played)
    }

    @Test
    fun `拒否されたツール(remote でない)や、知らないツールでは、通知音を鳴らさない`() = runTest {
        val rig = standbyRig()
        val origin = ai.fd.thinklet.app.agent.data.ws.ToolOrigin("esp32-001", null)
        rig.receive(ServerMessage.ToolCall("c-22", "local_only", JsonObject(emptyMap()), origin))
        rig.receive(ServerMessage.ToolCall("c-23", "nope", JsonObject(emptyMap()), origin))
        runCurrent()
        assertEquals(emptyList<Cue>(), rig.cues.played)
    }

    @Test
    fun `スナップショットは、tool_result より先に送る(0x04 の後に tool_result)`() = runTest {
        val rig = standbyRig()
        rig.receive(toolCall("c-30", "snapshot_like"))
        runCurrent()
        assertEquals(
            listOf("snapshot", "tool_result"),
            rig.connection.order.filter { it == "snapshot" || it == "tool_result" },
        )
    }

    @Test
    fun `知らないツールは、ok が false の tool_result を返す`() = runTest {
        val rig = standbyRig()
        rig.receive(toolCall("c-2", "nope"))
        runCurrent()
        val result = rig.connection.sentTexts.last()
        assertTrue(result.contains("\"call_id\":\"c-2\""))
        assertTrue(result.contains("\"ok\":false"))
        assertTrue(result.contains("unknown tool"))
    }

    @Test
    fun `遅いツールの実行中も、他のイベントを処理し続ける`() = runTest {
        val rig = listeningRig()
        rig.receive(toolCall("c-3", "slow"))
        runCurrent()
        rig.receive(ServerMessage.State(AgentState.Speaking))
        runCurrent()
        assertEquals(ConversationState.Speaking, rig.controller.state.value)
        assertEquals(0, rig.connection.sentTexts.count { it.contains("tool_result") })
    }

    @Test
    fun `ツールが tool_timeout_ms の手前までに終わらなければ、タイムアウトのエラーを返す`() = runTest {
        val rig = standbyRig() // hello.ack の tool_timeout_ms は 15000
        rig.receive(toolCall("c-4", "slow"))
        runCurrent()
        advanceTimeBy(AgentController.TOOL_TIMEOUT_MARGIN_MS.let { 15_000 - it } + 1)
        runCurrent()
        val result = rig.connection.sentTexts.last()
        assertTrue(result.contains("\"call_id\":\"c-4\""))
        assertTrue(result.contains("\"ok\":false"))
        assertTrue(result.contains("timeout"))
    }

    @Test
    fun `stop したら、接続とマイクを止める`() = runTest {
        val rig = listeningRig()
        rig.controller.stop()
        assertFalse(rig.connection.started)
        assertFalse(rig.mic.running)
    }
}
