package ai.fd.thinklet.app.agent.data.ws

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

/** `protocol/examples/` の golden JSON を使って、メッセージの組み立てと解析の往復を確認する。 */
class ProtocolMessagesTest {
    private val json = Json

    private fun golden(dir: String, name: String): String =
        File(System.getProperty("protocol.dir"), "examples/$dir/$name.json").readText()

    private fun tree(text: String): JsonElement = json.parseToJsonElement(text)

    // ---- client → server: 組み立てた JSON が golden と一致する ----

    @Test
    fun `hello は golden と一致する`() {
        val actual =
            ClientMessages.hello(
                deviceId = "thinklet-001",
                appVersion = "0.1.0",
                maxEdge = 1280,
                tools =
                    listOf(
                        ToolDefinition(
                            name = "set_volume",
                            description = "端末の音量を0〜100%で設定する",
                            remote = true,
                            parameters =
                                tree(
                                        """{"type":"object","properties":{"level":{"type":"integer","minimum":0,"maximum":100}},"required":["level"]}"""
                                    )
                                    .jsonObject,
                        ),
                        ToolDefinition(
                            name = "take_snapshot",
                            description = "カメラで1枚撮影して、AIに見せる",
                            remote = false,
                            parameters = tree("""{"type":"object","properties":{}}""").jsonObject,
                        ),
                    ),
            )
        assertEquals(tree(golden("valid", "hello-thinklet")), tree(actual))
    }

    @Test
    fun `hello の duplex は half にも切り替えられる`() {
        val actual =
            tree(
                    ClientMessages.hello(
                        "thinklet-001",
                        "0.1.0",
                        1280,
                        emptyList(),
                        duplex = Duplex.Half,
                    )
                )
                .jsonObject
        assertEquals("half", actual["capabilities"]!!.jsonObject["duplex"]!!.toString().trim('"'))
    }

    @Test
    fun `conversation start は golden と一致する`() {
        assertEquals(
            tree(golden("valid", "conversation.start-default")),
            tree(ClientMessages.conversationStart()),
        )
        assertEquals(
            tree(golden("valid", "conversation.start-half")),
            tree(ClientMessages.conversationStart(ConversationMode.HalfDuplex)),
        )
    }

    @Test
    fun `conversation stop と interrupt は golden と一致する`() {
        assertEquals(
            tree(golden("valid", "conversation.stop-default")),
            tree(ClientMessages.conversationStop()),
        )
        assertEquals(tree(golden("valid", "interrupt-default")), tree(ClientMessages.interrupt()))
    }

    @Test
    fun `tool_result は golden と一致する`() {
        val ok = ClientMessages.toolResultOk("c-123", buildJsonObject { put("level", 30) })
        assertEquals(tree(golden("valid", "tool_result-ok")), tree(ok))
        assertEquals(
            tree(golden("valid", "tool_result-error")),
            tree(ClientMessages.toolResultError("c-123", "camera busy")),
        )
    }

    // ---- server → client: golden を解析できる ----

    @Test
    fun `hello ack を解析できる`() {
        val message =
            ServerMessageParser.parse(golden("valid", "hello.ack-thinklet"))
                as ServerMessage.HelloAck
        assertEquals("s-abc", message.sessionId)
        assertEquals(
            AudioDown(codec = "pcm16", sampleRate = 24000, channels = 1, frameMs = null),
            message.audioDown,
        )
        assertEquals(
            VideoLimits(fps = 1, maxEdge = 640, snapshotMaxEdge = 1280, jpegQuality = 70),
            message.video,
        )
        assertEquals(15000L, message.toolTimeoutMs)
        assertEquals(120000L, message.conversationIdleTimeoutMs)
    }

    @Test
    fun `hello ack の video は省略できる`() {
        val message =
            ServerMessageParser.parse(golden("valid", "hello.ack-esp32")) as ServerMessage.HelloAck
        assertEquals(null, message.video)
        assertEquals("opus", message.audioDown.codec)
        assertEquals(60, message.audioDown.frameMs)
    }

    @Test
    fun `conversation started と state を解析できる`() {
        assertEquals(
            ServerMessage.ConversationStarted("half_duplex"),
            ServerMessageParser.parse(golden("valid", "conversation.started-half")),
        )
        assertEquals(
            ServerMessage.State(AgentState.Listening),
            ServerMessageParser.parse(golden("valid", "state-listening")),
        )
        assertEquals(
            ServerMessage.State(AgentState.Thinking),
            ServerMessageParser.parse(golden("valid", "state-thinking")),
        )
        assertEquals(
            ServerMessage.State(AgentState.Speaking),
            ServerMessageParser.parse(golden("valid", "state-speaking")),
        )
    }

    @Test
    fun `transcript を解析できる`() {
        assertEquals(
            ServerMessage.Transcript(
                turnId = 1,
                role = TranscriptRole.Agent,
                text = "はい、下げます",
                final = false,
            ),
            ServerMessageParser.parse(golden("valid", "transcript-agent")),
        )
        val user =
            ServerMessageParser.parse(golden("valid", "transcript-user"))
                as ServerMessage.Transcript
        assertEquals(TranscriptRole.User, user.role)
    }

    @Test
    fun `tool_call は origin の有無を区別する`() {
        val local =
            ServerMessageParser.parse(golden("valid", "tool_call-local")) as ServerMessage.ToolCall
        assertEquals("set_volume", local.name)
        assertEquals(null, local.origin)
        val remote =
            ServerMessageParser.parse(golden("valid", "tool_call-remote")) as ServerMessage.ToolCall
        assertEquals("c-124", remote.callId)
        assertEquals(ToolOrigin(deviceId = "thinklet-001", name = "シンクレット"), remote.origin)
        assertEquals(30, remote.args["level"].toString().toInt())
    }

    @Test
    fun `error と conversation ended と audio flush を解析できる`() {
        assertEquals(
            ServerMessage.Error("bad_request", "device id mismatch", fatal = true),
            ServerMessageParser.parse(golden("valid", "error-fatal")),
        )
        val nonFatal =
            ServerMessageParser.parse(golden("valid", "error-nonfatal")) as ServerMessage.Error
        assertEquals(false, nonFatal.fatal)
        assertEquals(
            ServerMessage.ConversationEnded(EndReason.ClientRequest),
            ServerMessageParser.parse(golden("valid", "conversation.ended-client")),
        )
        assertEquals(
            ServerMessage.ConversationEnded(EndReason.Preempted),
            ServerMessageParser.parse(golden("valid", "conversation.ended-preempted")),
        )
        assertEquals(
            ServerMessage.AudioFlush,
            ServerMessageParser.parse(golden("valid", "audio.flush-default")),
        )
    }

    @Test
    fun `error の busy(fatal でない)を解析できる`() {
        val busy = ServerMessageParser.parse(golden("valid", "error-busy")) as ServerMessage.Error
        assertEquals("busy", busy.code)
        assertEquals(false, busy.fatal)
    }

    @Test
    fun `未知の error code も解析でき(前方互換)、状態機械が fatal かどうかで扱う`() {
        // invalid/error-unknown-code.json は、スキーマ上は不正だが、クライアントは捨てずに受け取る(`protocol/01-protocol.md`
        // §3.2: fatal でなければログのみ)
        val unknown =
            ServerMessageParser.parse(golden("invalid", "error-unknown-code"))
                as ServerMessage.Error
        assertEquals("not_a_code", unknown.code)
        assertEquals(false, unknown.fatal)
    }

    // ---- スキーマで任意の項目が無くても、メッセージを捨てない ----

    @Test
    fun `tool_call の origin は、name が無くてもよい(必須は device_id だけ)`() {
        val message =
            ServerMessageParser.parse(
                """{"type":"tool_call","call_id":"c-1","name":"set_volume","args":{},"origin":{"device_id":"esp32-001"}}"""
            ) as ServerMessage.ToolCall
        assertEquals(ToolOrigin(deviceId = "esp32-001", name = null), message.origin)
    }

    @Test
    fun `tool_call の origin に device_id が無ければ、不正`() {
        try {
            ServerMessageParser.parse(
                """{"type":"tool_call","call_id":"c-1","name":"x","args":{},"origin":{"name":"アトム"}}"""
            )
            fail()
        } catch (expected: ProtocolException) {
            // ok
        }
    }

    @Test
    fun `error の fatal は、無ければ false`() {
        val message =
            ServerMessageParser.parse("""{"type":"error","code":"internal","message":"x"}""")
                as ServerMessage.Error
        assertEquals(false, message.fatal)
    }

    @Test
    fun `hello ack の video は、fps が無くてもよい`() {
        val message =
            ServerMessageParser.parse(
                """{"type":"hello.ack","session_id":"s","audio_down":{"codec":"pcm16","sample_rate":24000,"channels":1},
               "video":{"max_edge":640,"snapshot_max_edge":1280,"jpeg_quality":70},
               "tool_timeout_ms":15000,"conversation_idle_timeout_ms":120000}"""
            ) as ServerMessage.HelloAck
        assertEquals(null, message.video!!.fps)
        assertEquals(640, message.video!!.maxEdge)
    }

    @Test
    fun `未知の type は Unknown として返す(前方互換)`() {
        val message = ServerMessageParser.parse("""{"type":"announce","text":"x"}""")
        assertEquals(ServerMessage.Unknown("announce"), message)
    }

    // ---- invalid: 解析で拒否される ----

    @Test
    fun `invalid の golden は、サーバーのメッセージとして拒否される`() {
        // クライアントが受け取る type のものだけが対象(hello / conversation.start / tool_result は、クライアントが送る側)
        val rejected =
            listOf(
                "conversation.ended-unknown-reason",
                "hello.ack-without-session_id",
                "state-standby",
                "transcript-without-turn_id",
            )
        for (name in rejected) {
            try {
                ServerMessageParser.parse(golden("invalid", name))
                fail("$name は拒否されるべき")
            } catch (expected: ProtocolException) {
                assertTrue(expected.message!!.isNotEmpty())
            }
        }
    }

    @Test
    fun `JSON として壊れたテキストは ProtocolException`() {
        try {
            ServerMessageParser.parse("{not json")
            fail()
        } catch (expected: ProtocolException) {
            // ok
        }
    }

    // ---- バイナリフレーム ----

    @Test
    fun `マイク音声の先頭に 0x01 を付ける`() {
        val frame = BinaryFrames.micAudio(byteArrayOf(1, 2, 3))
        assertEquals(listOf<Byte>(0x01, 1, 2, 3), frame.toList())
    }

    @Test
    fun `映像とスナップショットの先頭バイト`() {
        assertEquals(0x03.toByte(), BinaryFrames.videoFrame(byteArrayOf(9))[0])
        assertEquals(0x04.toByte(), BinaryFrames.snapshot(byteArrayOf(9))[0])
    }

    @Test
    fun `エージェント音声の 0x02 を取り出す`() {
        val payload = BinaryFrames.parseAgentAudio(byteArrayOf(0x02, 10, 20))
        assertEquals(listOf<Byte>(10, 20), payload!!.toList())
    }

    @Test
    fun `0x02 以外や空のフレームは音声として扱わない`() {
        assertEquals(null, BinaryFrames.parseAgentAudio(byteArrayOf(0x01, 1)))
        assertEquals(null, BinaryFrames.parseAgentAudio(byteArrayOf()))
    }
}
