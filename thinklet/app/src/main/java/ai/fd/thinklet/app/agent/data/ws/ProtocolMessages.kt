package ai.fd.thinklet.app.agent.data.ws

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject

/** プロトコル(`protocol/01-protocol.md`)に反するメッセージを受けたときの例外。 */
class ProtocolException(message: String) : Exception(message)

enum class Duplex(val wire: String) {
    Full("full"),
    Half("half"),
}

enum class ConversationMode(val wire: String) {
    Open("open"),
    HalfDuplex("half_duplex"),
}

enum class AgentState {
    Listening,
    Thinking,
    Speaking,
}

enum class TranscriptRole {
    User,
    Agent,
}

enum class EndReason {
    IdleTimeout,
    Error,
    ClientRequest,
    Preempted,
}

data class ToolDefinition(
    val name: String,
    val description: String,
    val remote: Boolean,
    val parameters: JsonObject,
)

data class AudioDown(val codec: String, val sampleRate: Int, val channels: Int, val frameMs: Int?)

/** `fps` は、ストリームのときだけ意味がある(スキーマで任意)。 */
data class VideoLimits(
    val fps: Int?,
    val maxEdge: Int,
    val snapshotMaxEdge: Int,
    val jpegQuality: Int,
)

/** `name`(呼び名)は、スキーマで任意。 */
data class ToolOrigin(val deviceId: String, val name: String?)

/** サーバー → クライアントのテキストメッセージ(`protocol/01-protocol.md` §3.2)。 */
sealed interface ServerMessage {
    data class HelloAck(
        val sessionId: String,
        val audioDown: AudioDown,
        val video: VideoLimits?,
        val toolTimeoutMs: Long,
        val conversationIdleTimeoutMs: Long,
    ) : ServerMessage

    data class ConversationStarted(val mode: String) : ServerMessage

    data class State(val state: AgentState) : ServerMessage

    data class Transcript(
        val turnId: Int,
        val role: TranscriptRole,
        val text: String,
        val final: Boolean,
    ) : ServerMessage

    data object AudioFlush : ServerMessage

    data class ToolCall(
        val callId: String,
        val name: String,
        val args: JsonObject,
        val origin: ToolOrigin?,
    ) : ServerMessage

    data class Error(val code: String, val message: String, val fatal: Boolean) : ServerMessage

    data class ConversationEnded(val reason: EndReason) : ServerMessage

    /** 未知の `type`。前方互換のため、無視してログに残す。 */
    data class Unknown(val type: String) : ServerMessage
}

object ServerMessageParser {
    private val json = Json

    fun parse(text: String): ServerMessage {
        val root =
            try {
                json.parseToJsonElement(text).jsonObject
            } catch (e: Exception) {
                throw ProtocolException("invalid JSON: ${e.message}")
            }
        val type = root.string("type")
        return when (type) {
            "hello.ack" -> parseHelloAck(root)
            "conversation.started" -> ServerMessage.ConversationStarted(root.string("mode"))
            "state" ->
                ServerMessage.State(
                    when (val state = root.string("state")) {
                        "listening" -> AgentState.Listening
                        "thinking" -> AgentState.Thinking
                        "speaking" -> AgentState.Speaking
                        else -> throw ProtocolException("unknown state: $state")
                    }
                )
            "transcript" ->
                ServerMessage.Transcript(
                    turnId = root.int("turn_id"),
                    role =
                        when (val role = root.string("role")) {
                            "user" -> TranscriptRole.User
                            "agent" -> TranscriptRole.Agent
                            else -> throw ProtocolException("unknown role: $role")
                        },
                    text = root.string("text"),
                    final = root.boolean("final"),
                )
            "audio.flush" -> ServerMessage.AudioFlush
            "tool_call" ->
                ServerMessage.ToolCall(
                    callId = root.string("call_id"),
                    name = root.string("name"),
                    args = (root["args"] as? JsonObject) ?: JsonObject(emptyMap()),
                    origin =
                        (root["origin"] as? JsonObject)?.let {
                            ToolOrigin(it.string("device_id"), it.optionalString("name"))
                        },
                )
            "error" ->
                ServerMessage.Error(
                    code = root.string("code"),
                    message = root.string("message"),
                    fatal = root.optionalBoolean("fatal") ?: false,
                )
            "conversation.ended" ->
                ServerMessage.ConversationEnded(
                    when (val reason = root.string("reason")) {
                        "idle_timeout" -> EndReason.IdleTimeout
                        "error" -> EndReason.Error
                        "client_request" -> EndReason.ClientRequest
                        "preempted" -> EndReason.Preempted
                        else -> throw ProtocolException("unknown reason: $reason")
                    }
                )
            else -> ServerMessage.Unknown(type)
        }
    }

    private fun parseHelloAck(root: JsonObject): ServerMessage.HelloAck {
        val audioDown = root.obj("audio_down")
        val video = root["video"] as? JsonObject
        return ServerMessage.HelloAck(
            sessionId = root.string("session_id"),
            audioDown =
                AudioDown(
                    codec = audioDown.string("codec"),
                    sampleRate = audioDown.int("sample_rate"),
                    channels = audioDown.int("channels"),
                    frameMs = audioDown["frame_ms"]?.jsonPrimitive?.intOrNull,
                ),
            video =
                video?.let {
                    VideoLimits(
                        fps = it.optionalInt("fps"),
                        maxEdge = it.int("max_edge"),
                        snapshotMaxEdge = it.int("snapshot_max_edge"),
                        jpegQuality = it.int("jpeg_quality"),
                    )
                },
            toolTimeoutMs = root.long("tool_timeout_ms"),
            conversationIdleTimeoutMs = root.long("conversation_idle_timeout_ms"),
        )
    }

    private fun JsonObject.field(name: String): JsonElement =
        this[name]?.takeUnless { it is JsonNull } ?: throw ProtocolException("missing field: $name")

    private fun JsonObject.string(name: String): String =
        (field(name) as? JsonPrimitive)?.takeIf { it.isString }?.content
            ?: throw ProtocolException("field is not a string: $name")

    private fun JsonObject.int(name: String): Int =
        (field(name) as? JsonPrimitive)?.intOrNull
            ?: throw ProtocolException("field is not an integer: $name")

    private fun JsonObject.long(name: String): Long =
        (field(name) as? JsonPrimitive)?.longOrNull
            ?: throw ProtocolException("field is not an integer: $name")

    private fun JsonObject.boolean(name: String): Boolean =
        (field(name) as? JsonPrimitive)?.booleanOrNull
            ?: throw ProtocolException("field is not a boolean: $name")

    private fun JsonObject.optionalString(name: String): String? =
        (this[name] as? JsonPrimitive)?.takeIf { it.isString }?.content

    private fun JsonObject.optionalBoolean(name: String): Boolean? =
        (this[name] as? JsonPrimitive)?.booleanOrNull

    private fun JsonObject.optionalInt(name: String): Int? =
        (this[name] as? JsonPrimitive)?.intOrNull

    private fun JsonObject.obj(name: String): JsonObject =
        field(name) as? JsonObject ?: throw ProtocolException("field is not an object: $name")
}

/** クライアント → サーバーのテキストメッセージの組み立て(`protocol/01-protocol.md` §3.1)。 */
object ClientMessages {
    const val PROTOCOL_VERSION = 1

    fun hello(
        deviceId: String,
        appVersion: String,
        maxEdge: Int,
        tools: List<ToolDefinition>,
        duplex: Duplex = Duplex.Full,
        sampleRate: Int = 16000,
    ): String =
        buildJsonObject {
                put("type", "hello")
                put("protocol_version", PROTOCOL_VERSION)
                putJsonObject("device") {
                    put("id", deviceId)
                    put("type", "thinklet")
                    put("model", "THINKLET")
                    put("app_version", appVersion)
                }
                putJsonObject("audio") {
                    put("codec", "pcm16")
                    put("sample_rate", sampleRate)
                    put("channels", 1)
                }
                putJsonObject("capabilities") {
                    put("video", "stream")
                    put("duplex", duplex.wire)
                    putJsonObject("camera") { put("max_edge", maxEdge) }
                }
                putJsonArray("tools") {
                    for (tool in tools) {
                        add(
                            buildJsonObject {
                                put("name", tool.name)
                                put("description", tool.description)
                                put("remote", tool.remote)
                                put("parameters", tool.parameters)
                            }
                        )
                    }
                }
            }
            .toString()

    fun conversationStart(mode: ConversationMode? = null): String =
        buildJsonObject {
                put("type", "conversation.start")
                if (mode != null) put("mode", mode.wire)
            }
            .toString()

    fun conversationStop(): String = buildJsonObject { put("type", "conversation.stop") }.toString()

    fun interrupt(): String = buildJsonObject { put("type", "interrupt") }.toString()

    fun toolResultOk(callId: String, result: JsonElement): String =
        buildJsonObject {
                put("type", "tool_result")
                put("call_id", callId)
                put("ok", true)
                put("result", result)
            }
            .toString()

    fun toolResultError(callId: String, error: String): String =
        buildJsonObject {
                put("type", "tool_result")
                put("call_id", callId)
                put("ok", false)
                put("error", error)
            }
            .toString()
}

/** バイナリフレーム(`protocol/01-protocol.md` §2)。先頭1バイトが種別。 */
object BinaryFrames {
    private const val MIC_AUDIO: Byte = 0x01
    private const val AGENT_AUDIO: Byte = 0x02
    private const val VIDEO_FRAME: Byte = 0x03
    private const val SNAPSHOT: Byte = 0x04

    fun micAudio(pcm: ByteArray): ByteArray = withType(MIC_AUDIO, pcm)

    fun videoFrame(jpeg: ByteArray): ByteArray = withType(VIDEO_FRAME, jpeg)

    fun snapshot(jpeg: ByteArray): ByteArray = withType(SNAPSHOT, jpeg)

    /** `0x02`(エージェント発話)のペイロードを返す。それ以外の種別や空のフレームは null。 */
    fun parseAgentAudio(frame: ByteArray): ByteArray? =
        if (frame.isNotEmpty() && frame[0] == AGENT_AUDIO) frame.copyOfRange(1, frame.size)
        else null

    private fun withType(type: Byte, payload: ByteArray): ByteArray {
        val frame = ByteArray(payload.size + 1)
        frame[0] = type
        System.arraycopy(payload, 0, frame, 1, payload.size)
        return frame
    }
}
