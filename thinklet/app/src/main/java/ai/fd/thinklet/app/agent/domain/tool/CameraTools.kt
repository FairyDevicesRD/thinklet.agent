package ai.fd.thinklet.app.agent.domain.tool

import ai.fd.thinklet.app.agent.domain.repository.CameraGateway
import ai.fd.thinklet.app.agent.domain.repository.SnapshotSender
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

private val noArguments: JsonObject = buildJsonObject {
    put("type", "object")
    put("properties", JsonObject(emptyMap()))
}

/**
 * 高解像度の1枚を撮って、AI に見せる。JPEG を `0x04` で送った**後に**、`tool_result` を返す(`protocol/01-protocol.md` §5.3)。
 * 会話中の映像の送信と一体なので、他のデバイスからは呼べない。
 */
class TakeSnapshotTool(private val camera: CameraGateway, private val sender: SnapshotSender) :
    AgentTool {
    override val name = "take_snapshot"
    override val description = "カメラで1枚撮影して、AIに見せる"
    override val remote = false
    override val parametersSchema: JsonObject = noArguments

    override suspend fun execute(args: JsonObject): ToolResult {
        val jpeg = camera.takeSnapshot()
        if (!sender.sendSnapshot(jpeg))
            return ToolResult.Error("could not send the snapshot (not connected)")
        return ToolResult.Ok(buildJsonObject { put("bytes", jpeg.size) })
    }
}

class TakePhotoTool(private val camera: CameraGateway) : AgentTool {
    override val usesCamera = true
    override val name = "take_photo"
    override val description = "写真を撮って、端末に保存する"
    override val remote = true
    override val parametersSchema: JsonObject = noArguments

    override suspend fun execute(args: JsonObject): ToolResult {
        val saved = camera.takePhoto()
        return ToolResult.Ok(
            buildJsonObject {
                put("path", saved.path)
                put("bytes", saved.bytes)
            }
        )
    }
}

class StartRecordingTool(private val camera: CameraGateway) : AgentTool {
    override val usesCamera = true
    override val name = "start_recording"
    override val description = "録画を始める"
    override val remote = true
    override val parametersSchema: JsonObject = noArguments

    override suspend fun execute(args: JsonObject): ToolResult {
        val started = camera.startRecording()
        return ToolResult.Ok(
            buildJsonObject {
                put("recording", true)
                put("path", started.path)
                put("audio", started.audio)
            }
        )
    }
}

class StopRecordingTool(private val camera: CameraGateway) : AgentTool {
    override val usesCamera = true
    override val name = "stop_recording"
    override val description = "録画を止める"
    override val remote = true
    override val parametersSchema: JsonObject = noArguments

    override suspend fun execute(args: JsonObject): ToolResult {
        val result = camera.stopRecording()
        return ToolResult.Ok(
            buildJsonObject {
                put("recording", false)
                put("path", result.path)
                put("duration_sec", (result.durationMs / 1000).toInt())
                put("bytes", result.bytes)
                put("audio", result.audio)
            }
        )
    }
}
